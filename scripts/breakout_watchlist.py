#!/usr/bin/env python3
"""
StockIQ Daily Breakout Watchlist Generator
Identifies stocks in consolidation that may break out soon.
Generates price alerts for limit orders.

Output:
- data/watchlist.json on gh-pages (US stocks)
- Integrated into daily report
"""
import os, json, base64, urllib.request, time, math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor

GH_TOKEN = os.environ.get("GH_TOKEN", "")
REPO = "smartlife-calendar/AI-Investment-HQ"
API = f"https://api.github.com/repos/{REPO}"
GH_H = {"Authorization": f"token {GH_TOKEN}", "Accept": "application/vnd.github.v3+json"}
YF_H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

# Read SCAN_TICKERS from generate_signals.py
SCAN_TICKERS = []
try:
    with open("/data/workspace/scripts/update_data.py") as f:
        src = f.read()
    import re
    m = re.search(r'SCAN_TICKERS\s*=\s*\[([^\]]+)\]', src, re.DOTALL)
    if m:
        SCAN_TICKERS = re.findall(r'"([A-Z0-9.-]+)"', m.group(1))
except:
    pass

if not SCAN_TICKERS:
    SCAN_TICKERS = [
        "AAPL","MSFT","GOOGL","AMZN","NVDA","META","TSLA","AVGO","JPM","LLY",
        "V","MA","UNH","COST","HD","NFLX","ORCL","CRM","AMD","ADBE",
    ]


def fetch_history(sym):
    """Fetch 3-month daily data."""
    try:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=3mo&interval=1d"
        req = urllib.request.Request(url, headers=YF_H)
        d = json.loads(urllib.request.urlopen(req, timeout=8).read())
        r = d["chart"]["result"][0]
        ts = r["timestamp"]; q = r["indicators"]["quote"][0]
        meta = r.get("meta", {})
        days = []
        for i, t in enumerate(ts):
            c = q["close"][i]; v = q["volume"][i]
            h = q["high"][i]; lo = q["low"][i]
            if c is None or v is None: continue
            dt = datetime.fromtimestamp(t, tz=timezone.utc)
            days.append({"date": dt.strftime("%Y-%m-%d"), "close": c, "volume": v,
                         "high": h or c, "low": lo or c})
        return sym, days, meta
    except:
        return sym, [], {}


def analyze_stock(sym, days, meta):
    """Analyze a stock for consolidation / breakout setup."""
    if len(days) < 40:
        return None
    
    d = days[-1]
    price = d["close"]
    
    # === Bollinger Band Squeeze ===
    closes_20 = [days[-i-1]["close"] for i in range(20)]
    ma20 = sum(closes_20) / 20
    std20 = (sum((c - ma20)**2 for c in closes_20) / 20) ** 0.5
    bb_width = (std20 / ma20 * 100) if ma20 > 0 else 999
    
    # Historical BB width (40-day lookback)
    bb_history = []
    for j in range(20):
        c20 = [days[-(j+i+1)]["close"] for i in range(20)]
        m = sum(c20) / 20
        s = (sum((c - m)**2 for c in c20) / 20) ** 0.5
        bb_history.append(s / m * 100 if m > 0 else 0)
    
    avg_bb = sum(bb_history) / len(bb_history) if bb_history else bb_width
    bb_squeeze = bb_width / avg_bb if avg_bb > 0 else 1
    
    # === Volume Analysis ===
    vol_5d = sum(days[-i-1]["volume"] for i in range(5)) / 5
    vol_20d = sum(days[-i-1]["volume"] for i in range(20)) / 20
    vol_ratio = vol_5d / vol_20d if vol_20d > 0 else 1
    
    # === Trend ===
    ma50 = sum(days[-i-1]["close"] for i in range(min(50, len(days)))) / min(50, len(days))
    above_ma20 = price > ma20
    above_ma50 = price > ma50
    
    # === Range (20d high/low) ===
    high_20d = max(days[-i-1]["high"] for i in range(20))
    low_20d = min(days[-i-1]["low"] for i in range(20))
    range_pct = (high_20d - low_20d) / low_20d * 100
    
    # === Daily Volatility ===
    returns = []
    for j in range(1, min(21, len(days))):
        r = (days[-j]["close"] - days[-j-1]["close"]) / days[-j-1]["close"]
        returns.append(r)
    daily_vol = (sum(r**2 for r in returns) / len(returns)) ** 0.5 * 100 if returns else 0
    
    # === Momentum ===
    ret_5d = (price - days[-6]["close"]) / days[-6]["close"] * 100 if len(days) > 5 else 0
    ret_20d = (price - days[-21]["close"]) / days[-21]["close"] * 100 if len(days) > 20 else 0
    
    # === Consolidation Score (0-100) ===
    consol_score = 0
    
    # BB squeeze
    if bb_squeeze < 0.5: consol_score += 40
    elif bb_squeeze < 0.6: consol_score += 35
    elif bb_squeeze < 0.7: consol_score += 25
    elif bb_squeeze < 0.8: consol_score += 15
    elif bb_squeeze < 0.9: consol_score += 5
    
    # Volume dry-up
    if vol_ratio < 0.6: consol_score += 25
    elif vol_ratio < 0.7: consol_score += 20
    elif vol_ratio < 0.8: consol_score += 15
    elif vol_ratio < 0.9: consol_score += 8
    
    # Trend alignment
    if above_ma20 and above_ma50: consol_score += 20
    elif above_ma20: consol_score += 10
    
    # Not overextended
    if abs(ret_20d) < 5: consol_score += 15
    elif abs(ret_20d) < 10: consol_score += 5
    elif ret_20d > 20: consol_score -= 20  # Too extended
    
    if consol_score < 30:
        return None
    
    # === Price Levels ===
    # Breakout level = 20d high
    breakout = round(high_20d, 2)
    # Entry = current price (or -2% limit)
    entry = round(price * 0.98, 2)
    # Stop loss (ATR-proxy: 2x daily vol)
    stop_pct = max(5, min(20, daily_vol * 2 * 100))
    stop = round(entry * (1 - stop_pct / 100 / 100), 2)  # Fix: stop_pct is already %
    stop = round(entry * (1 - max(0.05, min(0.20, daily_vol * 2))), 2)
    # Targets
    t1 = round(entry * 1.15, 2)
    t2 = round(entry * 1.25, 2)
    
    status = "consolidating"
    if price >= high_20d * 0.98:
        status = "near_breakout"
    if price >= high_20d:
        status = "breaking_out"
    
    return {
        "symbol": sym,
        "price": round(price, 2),
        "status": status,
        "status_zh": {"consolidating": "🟡 盤整壓縮", "near_breakout": "🟠 接近突破", "breaking_out": "🔴 正在突破"}[status],
        "consol_score": consol_score,
        "bb_squeeze": round(bb_squeeze, 2),
        "bb_width": round(bb_width, 2),
        "vol_ratio": round(vol_ratio, 2),
        "daily_vol": round(daily_vol, 2),
        "ret_5d": round(ret_5d, 1),
        "ret_20d": round(ret_20d, 1),
        "range_20d": round(range_pct, 1),
        "above_ma20": above_ma20,
        "above_ma50": above_ma50,
        "levels": {
            "breakout": breakout,
            "entry": entry,
            "stop_loss": stop,
            "t1": t1,
            "t2": t2,
        },
    }


def gh_put(path, data_str, msg, branch="gh-pages"):
    sha = None
    try:
        req = urllib.request.Request(f"{API}/contents/{path}?ref={branch}", headers=GH_H)
        d = json.loads(urllib.request.urlopen(req, timeout=10).read())
        sha = d.get("sha")
    except: pass
    encoded = base64.b64encode(data_str.encode()).decode()
    payload = {"message": msg, "content": encoded, "branch": branch}
    if sha: payload["sha"] = sha
    req = urllib.request.Request(f"{API}/contents/{path}", data=json.dumps(payload).encode(),
        headers={**GH_H, "Content-Type": "application/json"}, method="PUT")
    r = json.loads(urllib.request.urlopen(req, timeout=30).read())
    return r.get("commit", {}).get("sha", "?")[:7]


def run():
    now = datetime.now(timezone(timedelta(hours=8)))
    print(f"🎯 Breakout Watchlist — {now.strftime('%Y/%m/%d %H:%M')}")
    print(f"   Scanning {len(SCAN_TICKERS)} tickers\n")
    
    # Fetch data
    all_data = {}
    all_meta = {}
    for i in range(0, len(SCAN_TICKERS), 10):
        batch = SCAN_TICKERS[i:i+10]
        with ThreadPoolExecutor(6) as pool:
            results = list(pool.map(fetch_history, batch))
        for sym, days, meta in results:
            if days and len(days) > 40:
                all_data[sym] = days
                all_meta[sym] = meta
        pct = min(100, (i+10)/len(SCAN_TICKERS)*100)
        print(f"  [{pct:.0f}%] {len(all_data)} loaded")
        if i + 10 < len(SCAN_TICKERS):
            time.sleep(0.5)
    
    print(f"\n  ✅ {len(all_data)} stocks analyzed")
    
    # Analyze
    watchlist = []
    for sym, days in all_data.items():
        result = analyze_stock(sym, days, all_meta.get(sym, {}))
        if result:
            watchlist.append(result)
    
    # Sort by consolidation score
    watchlist.sort(key=lambda x: x["consol_score"], reverse=True)
    
    # Categorize
    breaking = [w for w in watchlist if w["status"] == "breaking_out"]
    near = [w for w in watchlist if w["status"] == "near_breakout"]
    consolidating = [w for w in watchlist if w["status"] == "consolidating"]
    
    print(f"\n  🔴 正在突破: {len(breaking)}")
    for w in breaking[:5]:
        print(f"    {w['symbol']:6s} ${w['price']:>8.2f} score={w['consol_score']} BB={w['bb_squeeze']:.2f} vol={w['vol_ratio']:.2f}")
    
    print(f"\n  🟠 接近突破: {len(near)}")
    for w in near[:10]:
        print(f"    {w['symbol']:6s} ${w['price']:>8.2f} score={w['consol_score']} BB={w['bb_squeeze']:.2f} breakout=${w['levels']['breakout']}")
    
    print(f"\n  🟡 盤整壓縮 (Top 10): {len(consolidating)} total")
    for w in consolidating[:10]:
        print(f"    {w['symbol']:6s} ${w['price']:>8.2f} score={w['consol_score']} BB={w['bb_squeeze']:.2f} vol={w['vol_ratio']:.2f}")
    
    # Build output
    output = {
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "total_scanned": len(all_data),
        "total_watchlist": len(watchlist),
        "breaking_out": breaking,
        "near_breakout": near[:20],
        "consolidating": consolidating[:30],
        "summary": {
            "breaking": len(breaking),
            "near": len(near),
            "consolidating": len(consolidating),
        },
    }
    
    # Push
    sha = gh_put("data/watchlist.json",
                  json.dumps(output, ensure_ascii=False, indent=2),
                  f"Watchlist {now.strftime('%Y/%m/%d')}: {len(breaking)} breaking, {len(near)} near")
    print(f"\n✅ → {sha}")
    return output


if __name__ == "__main__":
    run()
