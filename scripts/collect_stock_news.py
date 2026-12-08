#!/usr/bin/env python3
"""
StockIQ Per-Stock News Intelligence v1
Scans Yahoo Finance RSS for ALL tracked stocks.
Links news to hypothesis pivots for thesis validation.
Flags potential kill conditions.

Runs daily as part of cron pipeline.
Output: data/stock_news.json on gh-pages
"""
import os, sys, json, base64, urllib.request, re, time
from xml.etree import ElementTree as ET
from datetime import datetime, timedelta, timezone
from collections import defaultdict

GH_TOKEN = os.environ.get("GH_TOKEN", "")
REPO = "smartlife-calendar/AI-Investment-HQ"
GH_HEADERS = {"Authorization": f"token {GH_TOKEN}", "Accept": "application/vnd.github.v3+json"}
API = f"https://api.github.com/repos/{REPO}"
TW_TZ = timezone(timedelta(hours=8))

# ═══════════════════════════════════════════
# Pivot keywords — news mentioning these affect thesis
# ═══════════════════════════════════════════
PIVOT_KEYWORDS = {
    "ai_capex": {
        "keywords": ["capex", "capital expenditure", "data center spending", "ai spending",
                      "gpu order", "infrastructure investment", "ai infrastructure",
                      "capex cut", "spending slowdown", "overbuilt", "overcapacity",
                      "ai bubble", "ai winter", "capex plateau", "spending peak",
                      "gpu delivery", "lead time", "infrastructure saturation"],
        "label": "AI資本支出",
        "impact": "影響AI供應鏈（NVDA, AVGO, AMD, MU...）",
    },
    "memory_price": {
        "keywords": ["dram price", "nand price", "memory price", "hbm price",
                      "dram contract", "nand contract", "memory downturn", "memory upturn",
                      "dram spot", "nand spot"],
        "label": "記憶體價格",
        "impact": "影響記憶體股（MU, SNDK, WDC, STX）",
    },
    "rate_cut": {
        "keywords": ["rate cut", "fed cut", "interest rate", "federal reserve",
                      "rate hike", "rate hold", "fomc", "powell"],
        "label": "利率政策",
        "impact": "影響全市場估值，尤其成長股",
    },
    "earnings_miss": {
        "keywords": ["misses estimate", "missed expectations", "earnings miss",
                      "disappointing quarter", "revenue miss", "guidance cut",
                      "lowers guidance", "warns", "downgrade"],
        "label": "財報失望",
        "impact": "個股利空",
        "sentiment": "negative",
    },
    "earnings_beat": {
        "keywords": ["beats estimate", "beat expectations", "earnings beat",
                      "strong quarter", "raises guidance", "upgrade",
                      "blowout quarter", "record revenue"],
        "label": "財報利多",
        "impact": "個股利多",
        "sentiment": "positive",
    },
    "analyst_action": {
        "keywords": ["price target", "upgrades", "downgrades", "initiates coverage",
                      "overweight", "underweight", "buy rating", "sell rating",
                      "doubles down", "cuts target"],
        "label": "分析師動態",
        "impact": "影響短期股價",
    },
    "supply_chain": {
        "keywords": ["supply shortage", "supply chain", "production cut",
                      "fab capacity", "foundry", "yield rate", "chip shortage",
                      "inventory buildup", "oversupply"],
        "label": "供應鏈",
        "impact": "影響半導體/製造業",
    },
    "geopolitical": {
        "keywords": ["tariff", "sanctions", "trade war", "china ban", "export control",
                      "taiwan strait", "korea tension", "geopolit"],
        "label": "地緣政治",
        "impact": "影響跨國企業/半導體",
    },
    "ceo_change": {
        "keywords": ["ceo resign", "ceo change", "new ceo", "ceo step",
                      "management change", "leadership transition"],
        "label": "管理層變動",
        "impact": "影響公司方向",
    },
    "fda": {
        "keywords": ["fda approv", "fda reject", "clinical trial", "phase 3",
                      "drug approval", "pipeline"],
        "label": "FDA/藥物",
        "impact": "影響生技股",
    },
    "buyback_dividend": {
        "keywords": ["buyback", "share repurchase", "dividend", "capital return",
                      "stock split"],
        "label": "股東回報",
        "impact": "正面訊號",
        "sentiment": "positive",
    },
    "short_squeeze": {
        "keywords": ["short squeeze", "short interest", "most shorted",
                      "short seller", "citron", "hindenburg"],
        "label": "空頭/軋空",
        "impact": "高波動風險",
    },
}

# Sentiment keywords for quick classification
NEGATIVE_WORDS = ["crash", "plunge", "tumble", "selloff", "sell-off", "downgrade",
                   "warning", "miss", "decline", "drop", "fall", "risk", "concern",
                   "lawsuit", "investigate", "fraud", "bankruptcy", "default",
                   "worst", "fear", "collapse", "trouble", "problem"]
POSITIVE_WORDS = ["surge", "soar", "rally", "upgrade", "beat", "record",
                   "growth", "strong", "bullish", "breakout", "opportunity",
                   "outperform", "best", "boost", "gain", "profit"]


def gh_get_json(path):
    try:
        url = f"{API}/contents/{path}?ref=gh-pages"
        req = urllib.request.Request(url, headers=GH_HEADERS)
        d = json.loads(urllib.request.urlopen(req, timeout=15).read())
        if d.get("size", 0) > 100000:
            blob = urllib.request.Request(f"{API}/git/blobs/{d['sha']}", headers=GH_HEADERS)
            return json.loads(base64.b64decode(json.loads(urllib.request.urlopen(blob, timeout=30).read())['content']).decode())
        return json.loads(base64.b64decode(d["content"]).decode())
    except:
        return None


def gh_put_json(path, data, msg):
    content = json.dumps(data, ensure_ascii=False, default=str)
    encoded = base64.b64encode(content.encode()).decode()
    sha = None
    try:
        url = f"{API}/contents/{path}?ref=gh-pages"
        req = urllib.request.Request(url, headers=GH_HEADERS)
        d = json.loads(urllib.request.urlopen(req, timeout=10).read())
        sha = d.get("sha")
    except:
        pass
    payload = {"message": msg, "content": encoded, "branch": "gh-pages"}
    if sha:
        payload["sha"] = sha
    req = urllib.request.Request(
        f"{API}/contents/{path}",
        data=json.dumps(payload).encode(),
        headers={**GH_HEADERS, "Content-Type": "application/json"},
        method="PUT")
    r = json.loads(urllib.request.urlopen(req, timeout=30).read())
    return r.get("commit", {}).get("sha", "?")[:7]


def fetch_ticker_news(sym, max_retries=2):
    """Fetch news for a single ticker from Yahoo Finance RSS."""
    url = f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={sym}&region=US&lang=en-US"
    for attempt in range(max_retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            resp = urllib.request.urlopen(req, timeout=10)
            root = ET.fromstring(resp.read())
            items = root.findall(".//item")
            articles = []
            for item in items:
                title = (item.find("title").text or "").strip()
                link = (item.find("link").text or "").strip()
                pubdate = item.find("pubDate")
                date_str = pubdate.text if pubdate is not None else ""
                desc = item.find("description")
                description = (desc.text or "").strip() if desc is not None else ""
                
                articles.append({
                    "title": title,
                    "link": link,
                    "date": date_str,
                    "description": description[:200],
                })
            return articles
        except Exception as e:
            if attempt < max_retries - 1:
                time.sleep(2)
            else:
                return []


def analyze_article(article, sym, hypotheses):
    """Analyze a news article for pivot relevance and sentiment."""
    title = article.get("title", "").lower()
    desc = article.get("description", "").lower()
    text = f"{title} {desc}"
    
    # Detect pivot keywords
    pivots_hit = []
    for pivot_id, pivot in PIVOT_KEYWORDS.items():
        for kw in pivot["keywords"]:
            if kw.lower() in text:
                pivots_hit.append({
                    "id": pivot_id,
                    "label": pivot["label"],
                    "keyword": kw,
                    "sentiment": pivot.get("sentiment", "neutral"),
                })
                break
    
    # Quick sentiment
    neg = sum(1 for w in NEGATIVE_WORDS if w in text)
    pos = sum(1 for w in POSITIVE_WORDS if w in text)
    if neg > pos + 1:
        sentiment = "negative"
    elif pos > neg + 1:
        sentiment = "positive"
    else:
        sentiment = "neutral"
    
    # Check if it hits any kill conditions from hypothesis
    kill_match = False
    hyp = hypotheses.get(sym, {})
    for kill in hyp.get("kill_conditions", []):
        kill_lower = kill.lower()
        # Simple keyword overlap check
        kill_words = [w for w in re.findall(r'[\w]+', kill_lower) if len(w) > 3]
        matches = sum(1 for w in kill_words if w in text)
        if matches >= 2:
            kill_match = True
            break
    
    return {
        "pivots": pivots_hit,
        "sentiment": sentiment,
        "kill_match": kill_match,
        "neg_score": neg,
        "pos_score": pos,
    }


def main():
    now = datetime.now(TW_TZ)
    print(f"📰 Stock News Intelligence — {now.strftime('%Y-%m-%d %H:%M')}")
    
    # Load hypothesis for pivot matching
    hyp_data = gh_get_json("data/hypotheses.json") or {}
    hypotheses = hyp_data.get("stocks", {})
    print(f"  Hypotheses: {len(hypotheses)}")
    
    # Load signals to know which stocks to prioritize
    signals = gh_get_json("data/signals.json") or {}
    sig_map = {s["symbol"]: s for s in signals.get("signals", [])}
    
    # All tracked stocks
    all_tickers = sorted(sig_map.keys())
    print(f"  Scanning {len(all_tickers)} stocks...")
    
    results = {}
    alerts = []  # High-priority news
    pivot_hits = defaultdict(list)  # pivot_id → [articles]
    
    scanned = 0
    errors = 0
    total_articles = 0
    
    for sym in all_tickers:
        articles = fetch_ticker_news(sym)
        if not articles:
            errors += 1
            continue
        
        scanned += 1
        
        # Only keep articles from last 7 days
        recent = []
        for a in articles:
            try:
                # Parse RSS date format: "Sat, 08 Aug 2026 12:00:00 +0000"
                date_str = a.get("date", "")
                if date_str:
                    # Simple check: if year matches current year and month is recent
                    parts = date_str.split()
                    if len(parts) >= 4:
                        day = int(parts[1])
                        month_str = parts[2]
                        months = {"Jan":1,"Feb":2,"Mar":3,"Apr":4,"May":5,"Jun":6,
                                  "Jul":7,"Aug":8,"Sep":9,"Oct":10,"Nov":11,"Dec":12}
                        month = months.get(month_str, 0)
                        year = int(parts[3])
                        article_date = datetime(year, month, day, tzinfo=timezone.utc)
                        if (now - article_date).days <= 7:
                            recent.append(a)
            except:
                recent.append(a)  # Keep if can't parse date
        
        if not recent:
            continue
        
        # Analyze each article
        stock_news = []
        for a in recent[:10]:  # Max 10 per stock
            analysis = analyze_article(a, sym, hypotheses)
            
            entry = {
                "title": a["title"],
                "link": a["link"],
                "date": a.get("date", "")[:25],
                "sentiment": analysis["sentiment"],
            }
            
            if analysis["pivots"]:
                entry["pivots"] = [p["label"] for p in analysis["pivots"]]
                for p in analysis["pivots"]:
                    pivot_hits[p["id"]].append({"symbol": sym, "title": a["title"][:60]})
            
            if analysis["kill_match"]:
                entry["kill_alert"] = True
                alerts.append({
                    "symbol": sym,
                    "title": a["title"],
                    "link": a["link"],
                    "reason": "可能觸發推翻條件",
                    "signal": sig_map.get(sym, {}).get("action", "?"),
                })
            
            if analysis["sentiment"] == "negative" and sig_map.get(sym, {}).get("action") in ("BUY", "SCALE_IN", "WATCH"):
                alerts.append({
                    "symbol": sym,
                    "title": a["title"],
                    "link": a["link"],
                    "reason": "買入信號但有利空新聞",
                    "signal": sig_map.get(sym, {}).get("action", "?"),
                })
            
            stock_news.append(entry)
            total_articles += 1
        
        if stock_news:
            # Summarize sentiment
            sentiments = [n["sentiment"] for n in stock_news]
            neg_count = sentiments.count("negative")
            pos_count = sentiments.count("positive")
            
            results[sym] = {
                "articles": stock_news,
                "count": len(stock_news),
                "sentiment_summary": "偏空" if neg_count > pos_count + 1 else "偏多" if pos_count > neg_count + 1 else "中性",
                "negative_count": neg_count,
                "positive_count": pos_count,
            }
        
        # Rate limit: ~5 per second
        if scanned % 5 == 0:
            time.sleep(1)
        
        if scanned % 30 == 0:
            print(f"  [{scanned}/{len(all_tickers)}] articles={total_articles} alerts={len(alerts)}")
    
    print(f"\n  ✅ Scanned: {scanned}/{len(all_tickers)}, Errors: {errors}")
    print(f"  Total articles: {total_articles}")
    print(f"  Stocks with news: {len(results)}")
    print(f"  Alerts: {len(alerts)}")
    
    # Pivot summary
    print(f"\n=== Pivot Keyword Hits ===")
    for pid, hits in sorted(pivot_hits.items(), key=lambda x: -len(x[1])):
        label = PIVOT_KEYWORDS[pid]["label"]
        print(f"  {label}: {len(hits)} mentions")
        for h in hits[:3]:
            print(f"    {h['symbol']}: {h['title']}")
    
    # Alerts
    if alerts:
        print(f"\n=== ⚠️ Alerts ===")
        for a in alerts[:10]:
            print(f"  {a['symbol']} ({a['signal']}): {a['reason']}")
            print(f"    {a['title'][:70]}")
    
    # Build output
    output = {
        "generated_at": now.isoformat(),
        "scanned": scanned,
        "total_articles": total_articles,
        "stocks": results,
        "alerts": alerts[:30],
        "pivot_summary": {
            pid: {
                "label": PIVOT_KEYWORDS[pid]["label"],
                "count": len(hits),
                "stocks": list(set(h["symbol"] for h in hits)),
            }
            for pid, hits in pivot_hits.items()
        },
    }
    
    commit = gh_put_json("data/stock_news.json", output, f"Stock news {now.strftime('%m/%d')} ({scanned} stocks)")
    print(f"\n✅ stock_news.json → {commit}")


if __name__ == "__main__":
    main()
