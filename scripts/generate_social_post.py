#!/usr/bin/env python3
"""
Generate daily social media posts from signals data.
Output: data/social_post.json on gh-pages
Called after generate_signals.py in the daily pipeline.
"""
import json, base64, requests, os, datetime

GH_TOKEN = os.environ.get("GH_TOKEN", "")
HEADERS = {"Authorization": f"token {GH_TOKEN}", "Accept": "application/vnd.github.v3+json"}
API = "https://api.github.com/repos/smartlife-calendar/AI-Investment-HQ"


def load_gh(path):
    r = requests.get(f"{API}/contents/{path}?ref=gh-pages", headers=HEADERS, timeout=15)
    if r.status_code != 200:
        return None
    r2 = requests.get(f"{API}/git/blobs/{r.json()['sha']}", headers=HEADERS, timeout=15)
    return json.loads(base64.b64decode(r2.json()["content"]).decode())


def generate_us_post():
    signals = load_gh("data/signals.json")
    if not signals:
        return None

    sigs = signals.get("signals", [])
    regime = signals.get("market_regime", {})
    macro = signals.get("macro_risk", {})
    
    today = datetime.datetime.utcnow().strftime("%m/%d")
    
    # Count by action
    buys = [s for s in sigs if s.get("action") == "BUY"]
    sells = [s for s in sigs if s.get("action") == "SELL"]
    avoids = [s for s in sigs if s.get("action") == "AVOID"]
    
    # Top buys by score
    top_buys = sorted(buys, key=lambda x: x.get("score", 0), reverse=True)[:5]
    # Top sells
    top_sells = sorted(sells, key=lambda x: x.get("score", 0), reverse=True)[:3]
    
    # Regime info
    regime_zh = regime.get("regime_zh", "")
    macro_score = macro.get("score", 0) if isinstance(macro, dict) else 0
    
    # Build post
    lines = []
    lines.append(f"📊 美股 AI 訊號 {today}")
    lines.append("")
    
    if regime_zh:
        lines.append(f"大盤：{regime_zh}")
    
    lines.append(f"🟢 買入 {len(buys)} 支 | 🔴 賣出 {len(sells)} 支")
    lines.append("")
    
    if top_buys:
        lines.append("🔥 今日精選：")
        for s in top_buys:
            sym = s.get("symbol", s.get("ticker", ""))
            score = s.get("score", 0)
            price = s.get("price", 0)
            target = s.get("analyst_target")
            upside = ""
            if target and price:
                up = round((target / price - 1) * 100)
                upside = f" → 目標${target:.0f}({'+' if up > 0 else ''}{up}%)"
            lines.append(f"  ${sym} 評分{score} ${price:.0f}{upside}")
    
    lines.append("")
    
    if top_sells:
        lines.append("⚠️ 出貨警示：")
        for s in top_sells[:3]:
            sym = s.get("symbol", s.get("ticker", ""))
            lines.append(f"  ${sym}")
    
    lines.append("")
    lines.append("👉 完整分析：stockiq.tw")
    lines.append("")
    lines.append("#美股 #AI選股 #交易訊號 #StockIQ")
    
    return {
        "platform": "threads_x_dcard",
        "market": "US",
        "date": today,
        "text": "\n".join(lines),
        "generated_at": datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    }


def generate_tw_post():
    signals = load_gh("tw/data/tw_signals.json")
    if not signals:
        return None
    
    sigs = signals if isinstance(signals, list) else signals.get("signals", [])
    today = datetime.datetime.utcnow().strftime("%m/%d")
    
    buys = [s for s in sigs if isinstance(s, dict) and s.get("action") == "BUY"]
    sells = [s for s in sigs if isinstance(s, dict) and s.get("action") == "SELL"]
    avoids = [s for s in sigs if isinstance(s, dict) and s.get("action") == "AVOID"]
    
    top_buys = sorted(buys, key=lambda x: x.get("score", 0), reverse=True)[:5]
    
    lines = []
    lines.append(f"📊 台股 AI 訊號 {today}")
    lines.append("")
    lines.append(f"🟢 買入 {len(buys)} 支 | 🔴 迴避 {len(avoids)} 支")
    lines.append("")
    
    if top_buys:
        lines.append("🔥 今日精選：")
        for s in top_buys:
            code = s.get("code", s.get("symbol", ""))
            name = s.get("name", "")
            score = s.get("score", 0)
            price = s.get("price", 0)
            lines.append(f"  {code} {name} 評分{score} ${price}")
    
    lines.append("")
    lines.append("👉 完整分析：stockiq.tw/tw")
    lines.append("")
    lines.append("#台股 #AI選股 #法人買賣超 #籌碼分析 #StockIQ")
    
    return {
        "platform": "threads_x_dcard",
        "market": "TW",
        "date": today,
        "text": "\n".join(lines),
        "generated_at": datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    }


def push_to_gh(data, path):
    content = json.dumps(data, ensure_ascii=False, indent=2)
    r = requests.get(f"{API}/contents/{path}?ref=gh-pages", headers=HEADERS, timeout=10)
    body = {
        "message": f"social post {data.get('date', '')}",
        "content": base64.b64encode(content.encode()).decode(),
        "branch": "gh-pages"
    }
    if r.status_code == 200:
        body["sha"] = r.json()["sha"]
    r2 = requests.put(f"{API}/contents/{path}", headers=HEADERS, json=body, timeout=15)
    return r2.status_code in (200, 201)


def run():
    posts = []
    
    us = generate_us_post()
    if us:
        posts.append(us)
        print(f"US post ({len(us['text'])} chars):")
        print(us["text"])
    
    tw = generate_tw_post()
    if tw:
        posts.append(tw)
        print(f"\nTW post ({len(tw['text'])} chars):")
        print(tw["text"])
    
    if posts:
        combined = {
            "generated_at": datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
            "posts": posts
        }
        if push_to_gh(combined, "data/social_posts.json"):
            print("\n✅ Pushed to data/social_posts.json")
        else:
            print("\n❌ Failed to push")
    
    return posts


if __name__ == "__main__":
    run()
