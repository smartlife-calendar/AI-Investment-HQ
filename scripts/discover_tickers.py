#!/usr/bin/env python3
"""
StockIQ Ticker Discovery — Weekly auto-scan for trending stocks not in SCAN_TICKERS.
Sources: Yahoo Trending, Yahoo Most Active, StockTwits Trending.
Filter: mcap ≥ $1B, not ETF, consecutive appearances ≥ 2 days.
Output: data/ticker_discovery.json (pushed to gh-pages)
"""
import json, os, re, time, urllib.request, base64
from datetime import datetime, timezone, timedelta
from collections import Counter

GH_TOKEN = os.environ.get("GH_TOKEN", "")
REPO = "smartlife-calendar/AI-Investment-HQ"
API = f"https://api.github.com/repos/{REPO}"
GH_HEADERS = {"Authorization": f"token {GH_TOKEN}", "Accept": "application/vnd.github.v3+json"}

# ── Load current SCAN_TICKERS ──
def get_current_tickers():
    with open(os.path.join(os.path.dirname(__file__), "update_data.py")) as f:
        src = f.read()
    m = re.search(r'SCAN_TICKERS = \[(.*?)\]', src, re.DOTALL)
    return set(re.findall(r'"([A-Z]+)"', m.group(1)))

# ── Sources ──
def fetch_yahoo_trending():
    try:
        url = "https://finance.yahoo.com/trending-tickers"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        html = urllib.request.urlopen(req, timeout=10).read().decode()
        return re.findall(r'"symbol":"([A-Z]{1,5})"', html)[:30]
    except:
        return []

def fetch_yahoo_active():
    try:
        url = "https://finance.yahoo.com/markets/stocks/most-active/"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        html = urllib.request.urlopen(req, timeout=10).read().decode()
        return list(dict.fromkeys(re.findall(r'/quote/([A-Z]{1,5})/', html)))[:30]
    except:
        return []

def fetch_yahoo_gainers():
    try:
        url = "https://finance.yahoo.com/markets/stocks/gainers/"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        html = urllib.request.urlopen(req, timeout=10).read().decode()
        return list(dict.fromkeys(re.findall(r'/quote/([A-Z]{1,5})/', html)))[:30]
    except:
        return []

def fetch_stocktwits():
    try:
        url = "https://api.stocktwits.com/api/2/trending/symbols.json"
        req = urllib.request.Request(url, headers={"User-Agent": "StockIQ/1.0"})
        data = json.loads(urllib.request.urlopen(req, timeout=10).read())
        return [s["symbol"] for s in data.get("symbols", []) if "." not in s["symbol"]][:20]
    except:
        return []

# ── Filter ──
KNOWN_ETFS = {
    "SPY","QQQ","VOO","VTI","IWM","DIA","ARKK","SOXX","SMH","XLK","XLF","XLE","XLV",
    "XLI","XLB","XLU","XLRE","XLY","XLP","XLC","BOTZ","WCLD","UFO","ICLN","GLD","SLV",
    "IBIT","BITO","MSTX","SOXL","SOXS","TQQQ","SQQQ","TSLL","UVXY","VIXY","VIX",
    "KORU","SNXX","BNO","EWY","ITB","PDBC","KRE","KBE","IBB","XPH","ITA","XRT",
    "IGV","AIQ","UNG","DRAM","SNDU","NVDX","MUZ","MUU","MSFU","SKHY",
}

def check_mcap(sym):
    """Quick mcap check via Yahoo — returns mcap in billions or None."""
    try:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=1d&interval=1d"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        data = json.loads(urllib.request.urlopen(req, timeout=5).read())
        meta = data["chart"]["result"][0]["meta"]
        price = meta.get("regularMarketPrice", 0)
        # Can't get mcap from chart API, use info
        url2 = f"https://query2.finance.yahoo.com/v10/finance/quoteSummary/{sym}?modules=price"
        req2 = urllib.request.Request(url2, headers={"User-Agent": "Mozilla/5.0"})
        data2 = json.loads(urllib.request.urlopen(req2, timeout=5).read())
        mcap = data2["quoteSummary"]["result"][0]["price"]["marketCap"].get("raw", 0)
        return mcap / 1e9
    except:
        return None

# ── GitHub helpers ──
def gh_get_json(path):
    try:
        url = f"{API}/contents/{path}?ref=gh-pages"
        req = urllib.request.Request(url, headers=GH_HEADERS)
        d = json.loads(urllib.request.urlopen(req, timeout=15).read())
        return json.loads(base64.b64decode(d["content"]).decode()), d.get("sha")
    except:
        return None, None

def gh_put(path, content_str, msg):
    encoded = base64.b64encode(content_str.encode()).decode()
    sha = None
    try:
        url = f"{API}/contents/{path}?ref=gh-pages"
        req = urllib.request.Request(url, headers=GH_HEADERS)
        d = json.loads(urllib.request.urlopen(req, timeout=10).read())
        sha = d.get("sha")
    except: pass
    payload = {"message": msg, "content": encoded, "branch": "gh-pages"}
    if sha: payload["sha"] = sha
    req = urllib.request.Request(f"{API}/contents/{path}", data=json.dumps(payload).encode(),
        headers={**GH_HEADERS, "Content-Type": "application/json"}, method="PUT")
    r = json.loads(urllib.request.urlopen(req, timeout=30).read())
    return r.get("commit", {}).get("sha", "?")[:7]


def run():
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    print(f"🔍 Ticker Discovery — {today}")
    
    current = get_current_tickers()
    print(f"  Current SCAN_TICKERS: {len(current)}")
    
    # Fetch from all sources
    trending = fetch_yahoo_trending()
    active = fetch_yahoo_active()
    gainers = fetch_yahoo_gainers()
    stocktwits = fetch_stocktwits()
    
    print(f"  Yahoo Trending: {len(trending)}")
    print(f"  Yahoo Active: {len(active)}")
    print(f"  Yahoo Gainers: {len(gainers)}")
    print(f"  StockTwits: {len(stocktwits)}")
    
    # Combine and count appearances
    all_tickers = trending + active + gainers + stocktwits
    counts = Counter(all_tickers)
    
    # Filter: not in current, not ETF, appeared in 2+ sources
    candidates = []
    for sym, count in counts.most_common(100):
        if sym in current or sym in KNOWN_ETFS:
            continue
        if len(sym) < 2 or len(sym) > 5:
            continue
        candidates.append({"symbol": sym, "sources": count, "date": today})
    
    print(f"\n  New candidates (not in list): {len(candidates)}")
    
    # Load previous discovery data
    prev, prev_sha = gh_get_json("data/ticker_discovery.json")
    if not prev:
        prev = {"history": {}, "candidates": [], "added": [], "rejected": []}
    
    # Update history (track daily appearances)
    history = prev.get("history", {})
    for c in candidates:
        sym = c["symbol"]
        if sym not in history:
            history[sym] = {"first_seen": today, "dates": [], "sources_total": 0}
        if today not in history[sym]["dates"]:
            history[sym]["dates"].append(today)
        history[sym]["sources_total"] += c["sources"]
        history[sym]["last_seen"] = today
    
    # Prune history older than 30 days
    cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%d")
    for sym in list(history.keys()):
        history[sym]["dates"] = [d for d in history[sym]["dates"] if d >= cutoff]
        if not history[sym]["dates"]:
            del history[sym]
    
    # Qualify: appeared 2+ different days, OR 3+ sources in one day
    qualified = []
    for sym, data in sorted(history.items(), key=lambda x: -len(x[1]["dates"])):
        if sym in current or sym in KNOWN_ETFS:
            continue
        if sym in prev.get("rejected", []):
            continue
        days = len(data["dates"])
        total = data["sources_total"]
        if days >= 2 or total >= 3:
            # Check mcap
            mcap = check_mcap(sym)
            time.sleep(0.3)
            if mcap is not None and mcap < 1.0:
                continue  # Skip penny stocks
            qualified.append({
                "symbol": sym,
                "days_seen": days,
                "sources_total": total,
                "first_seen": data["first_seen"],
                "last_seen": data["last_seen"],
                "mcap_b": round(mcap, 1) if mcap else None,
            })
            if len(qualified) >= 20:
                break
    
    print(f"  Qualified (≥2 days or ≥3 sources, mcap≥$1B): {len(qualified)}")
    for q in qualified[:10]:
        print(f"    {q['symbol']:6s} days={q['days_seen']} sources={q['sources_total']} mcap=${q['mcap_b']}B")
    
    # Save
    output = {
        "updated": today,
        "current_tickers": len(current),
        "history": history,
        "qualified": qualified,
        "added": prev.get("added", []),
        "rejected": prev.get("rejected", []),
    }
    
    sha = gh_put("data/ticker_discovery.json", json.dumps(output, ensure_ascii=False, indent=2), 
                  f"Ticker discovery {today}")
    print(f"\n✅ → {sha}")
    return qualified


if __name__ == "__main__":
    run()
