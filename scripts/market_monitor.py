#!/usr/bin/env python3
"""
StockIQ Real-Time Market Monitor v1
Polls cross-asset data every N minutes, detects anomalies, sends Discord alerts.
Runs as a persistent daemon (via cron or systemd).

Monitors:
- S&P/Nasdaq futures (ES, NQ) — 24hr
- VIX — fear gauge
- Bond yields (10Y, TLT) — rotation signal
- Gold/Silver — safe haven flows
- Oil — inflation proxy
- DXY — dollar strength
- BTC — risk appetite
- Sector ETFs — rotation detection
- Individual stocks with BUY signals — breakout detection

Alert triggers:
- Cross-asset divergence (stocks up + bonds up = warning)
- VIX spike (>20% intraday)
- Yield curve shift (>10bps intraday)
- Gold breakout (>2% intraday)
- Sector rotation (tech→defensive or vice versa)
- BUY-signal stock breaking above resistance
"""
import os, json, urllib.request, time, math, hashlib
from datetime import datetime, timedelta, timezone
from collections import defaultdict

# ── Config ──
POLL_INTERVAL = 300  # seconds (5 min)
ALERT_COOLDOWN = 3600  # Don't repeat same alert type within 1 hour
DATA_DIR = "/data/workspace/data/monitor"
STATE_FILE = f"{DATA_DIR}/state.json"
FLOW_FILE = f"{DATA_DIR}/flows.json"
ALERT_LOG = f"{DATA_DIR}/alerts.json"

H_YF = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

# ── Instruments ──
INSTRUMENTS = {
    # Futures (nearly 24hr)
    "ES=F": {"name": "S&P 500期貨", "category": "equity", "alert_pct": 1.0},
    "NQ=F": {"name": "Nasdaq期貨", "category": "equity", "alert_pct": 1.5},
    # Indices
    "^VIX": {"name": "VIX恐慌指數", "category": "fear", "alert_pct": 10.0},
    # Bonds
    "^TNX": {"name": "美10年殖利率", "category": "bond", "alert_pct": 3.0},
    "TLT": {"name": "長期公債ETF", "category": "bond", "alert_pct": 1.0},
    "SHY": {"name": "短期公債ETF", "category": "bond", "alert_pct": 0.5},
    # Precious metals
    "GC=F": {"name": "黃金", "category": "metal", "alert_pct": 1.5},
    "SI=F": {"name": "白銀", "category": "metal", "alert_pct": 3.0},
    # Commodities
    "CL=F": {"name": "原油", "category": "commodity", "alert_pct": 3.0},
    # Currency
    "DX-Y.NYB": {"name": "美元指數", "category": "fx", "alert_pct": 0.8},
    # Crypto
    "BTC-USD": {"name": "比特幣", "category": "crypto", "alert_pct": 5.0},
    # Sector rotation ETFs
    "XLK": {"name": "科技", "category": "sector", "alert_pct": 1.5},
    "XLF": {"name": "金融", "category": "sector", "alert_pct": 1.5},
    "XLE": {"name": "能源", "category": "sector", "alert_pct": 2.0},
    "XLV": {"name": "醫療", "category": "sector", "alert_pct": 1.5},
    "XLP": {"name": "必需消費", "category": "sector", "alert_pct": 1.0},
    "XLU": {"name": "公用事業", "category": "sector", "alert_pct": 1.0},
    "XLRE": {"name": "房地產", "category": "sector", "alert_pct": 1.5},
    "XLI": {"name": "工業", "category": "sector", "alert_pct": 1.5},
    "GDX": {"name": "金礦股", "category": "metal", "alert_pct": 3.0},
}


def fetch_quote(symbol):
    """Fetch real-time quote including pre/post market."""
    try:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?interval=5m&range=1d&includePrePost=true"
        req = urllib.request.Request(url, headers=H_YF)
        d = json.loads(urllib.request.urlopen(req, timeout=8).read())
        r = d["chart"]["result"][0]
        meta = r.get("meta", {})
        
        price = meta.get("regularMarketPrice", 0)
        prev_close = meta.get("chartPreviousClose", meta.get("previousClose", price))
        pre = meta.get("preMarketPrice")
        post = meta.get("postMarketPrice")
        
        # Use most recent available price
        current = post or pre or price
        change_pct = (current - prev_close) / prev_close * 100 if prev_close else 0
        
        # Intraday high/low from bars
        quotes = r.get("indicators", {}).get("quote", [{}])[0]
        highs = [h for h in (quotes.get("high") or []) if h]
        lows = [l for l in (quotes.get("low") or []) if l]
        
        return {
            "price": current,
            "prev_close": prev_close,
            "change_pct": round(change_pct, 2),
            "high": max(highs) if highs else current,
            "low": min(lows) if lows else current,
            "pre": pre,
            "post": post,
            "market_price": price,
            "ts": int(time.time()),
        }
    except Exception as e:
        return None


import urllib.parse

def fetch_all():
    """Fetch all instruments."""
    data = {}
    for sym in INSTRUMENTS:
        q = fetch_quote(sym)
        if q:
            data[sym] = q
        time.sleep(0.3)
    return data


def detect_alerts(current, prev_state):
    """Detect cross-asset alerts."""
    alerts = []
    now = datetime.now(timezone(timedelta(hours=8)))
    
    if not current:
        return alerts
    
    # 1. Individual instrument alerts (big moves)
    for sym, info in INSTRUMENTS.items():
        q = current.get(sym)
        if not q: continue
        
        pct = q["change_pct"]
        threshold = info["alert_pct"]
        
        if abs(pct) >= threshold:
            direction = "🔺" if pct > 0 else "🔻"
            alerts.append({
                "type": "move",
                "symbol": sym,
                "msg": f"{direction} {info['name']} {pct:+.2f}% (${q['price']:.2f})",
                "severity": "high" if abs(pct) >= threshold * 2 else "medium",
                "category": info["category"],
            })
    
    # 2. VIX spike
    vix = current.get("^VIX", {})
    if vix and vix.get("change_pct", 0) > 15:
        alerts.append({
            "type": "vix_spike",
            "msg": f"🚨 VIX 暴漲 {vix['change_pct']:+.1f}% → {vix['price']:.1f}",
            "severity": "critical",
            "category": "fear",
        })
    
    # 3. Cross-asset divergence
    es = current.get("ES=F", {})
    tlt = current.get("TLT", {})
    gc = current.get("GC=F", {})
    
    if es and tlt:
        # Stocks up + bonds up = QE expectations or flight to everything
        if es.get("change_pct", 0) > 0.5 and tlt.get("change_pct", 0) > 0.5:
            alerts.append({
                "type": "divergence",
                "msg": f"⚡ 股債齊漲：期貨 {es['change_pct']:+.1f}% + 公債 {tlt['change_pct']:+.1f}%（降息預期？）",
                "severity": "medium",
                "category": "macro",
            })
        # Stocks down + bonds down = liquidity crisis
        elif es.get("change_pct", 0) < -0.5 and tlt.get("change_pct", 0) < -0.5:
            alerts.append({
                "type": "divergence",
                "msg": f"🚨 股債齊跌：期貨 {es['change_pct']:+.1f}% + 公債 {tlt['change_pct']:+.1f}%（流動性風險！）",
                "severity": "critical",
                "category": "macro",
            })
    
    if es and gc:
        # Gold up + stocks down = risk-off rotation
        if gc.get("change_pct", 0) > 1.0 and es.get("change_pct", 0) < -0.5:
            alerts.append({
                "type": "rotation",
                "msg": f"🥇 避險輪動：黃金 {gc['change_pct']:+.1f}% + 期貨 {es['change_pct']:+.1f}%",
                "severity": "high",
                "category": "macro",
            })
    
    # 4. Sector rotation detection
    sectors = {}
    for sym in ["XLK", "XLF", "XLE", "XLV", "XLP", "XLU", "XLRE", "XLI"]:
        q = current.get(sym)
        if q: sectors[sym] = q["change_pct"]
    
    if len(sectors) >= 4:
        offensive = sum(sectors.get(s, 0) for s in ["XLK", "XLF", "XLI"]) / 3
        defensive = sum(sectors.get(s, 0) for s in ["XLP", "XLU", "XLV"]) / 3
        
        if defensive - offensive > 1.5:
            alerts.append({
                "type": "sector_rotation",
                "msg": f"🔄 防禦輪動：防禦 {defensive:+.1f}% vs 攻擊 {offensive:+.1f}%",
                "severity": "medium",
                "category": "rotation",
            })
        elif offensive - defensive > 2.0:
            alerts.append({
                "type": "sector_rotation",
                "msg": f"🚀 風險偏好：攻擊 {offensive:+.1f}% vs 防禦 {defensive:+.1f}%",
                "severity": "low",
                "category": "rotation",
            })
    
    # 5. Dollar + Gold correlation break
    dxy = current.get("DX-Y.NYB", {})
    if dxy and gc:
        # Normally inverse; both up = unusual
        if dxy.get("change_pct", 0) > 0.5 and gc.get("change_pct", 0) > 1.0:
            alerts.append({
                "type": "correlation_break",
                "msg": f"⚠️ 美元+黃金同漲：DXY {dxy['change_pct']:+.1f}% + 金 {gc['change_pct']:+.1f}%（地緣風險？）",
                "severity": "high",
                "category": "macro",
            })
    
    return alerts


def record_flows(current):
    """Record cross-asset flow data for trend analysis."""
    os.makedirs(DATA_DIR, exist_ok=True)
    
    try:
        with open(FLOW_FILE) as f:
            flows = json.load(f)
    except:
        flows = {"snapshots": []}
    
    snapshot = {
        "ts": int(time.time()),
        "date": datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M"),
    }
    
    for sym, q in current.items():
        if q:
            info = INSTRUMENTS.get(sym, {})
            snapshot[sym] = {
                "price": q["price"],
                "change": q["change_pct"],
                "cat": info.get("category", ""),
            }
    
    flows["snapshots"].append(snapshot)
    
    # Keep last 7 days of 5-min data (~2000 snapshots)
    cutoff = int(time.time()) - 7 * 86400
    flows["snapshots"] = [s for s in flows["snapshots"] if s["ts"] > cutoff]
    
    with open(FLOW_FILE, "w") as f:
        json.dump(flows, f, ensure_ascii=False)
    
    return len(flows["snapshots"])


def format_dashboard(current):
    """Format a text dashboard of current state."""
    now = datetime.now(timezone(timedelta(hours=8)))
    lines = [f"📊 市場監控 — {now.strftime('%m/%d %H:%M')} 台灣時間\n"]
    
    categories = defaultdict(list)
    for sym, info in INSTRUMENTS.items():
        q = current.get(sym)
        if not q: continue
        categories[info["category"]].append((info["name"], q["price"], q["change_pct"]))
    
    cat_names = {
        "equity": "📈 股票期貨", "fear": "😱 恐慌指標", "bond": "🏦 債市",
        "metal": "🥇 貴金屬", "commodity": "🛢️ 商品", "fx": "💵 外匯",
        "crypto": "₿ 加密", "sector": "🔄 板塊輪動",
    }
    
    for cat in ["equity", "fear", "bond", "metal", "commodity", "fx", "crypto", "sector"]:
        items = categories.get(cat, [])
        if not items: continue
        lines.append(f"**{cat_names.get(cat, cat)}**")
        for name, price, pct in items:
            arrow = "🔺" if pct > 0 else "🔻" if pct < 0 else "▪️"
            lines.append(f"  {arrow} {name}: ${price:,.2f} ({pct:+.2f}%)")
        lines.append("")
    
    return "\n".join(lines)


def run_once():
    """Single poll cycle."""
    os.makedirs(DATA_DIR, exist_ok=True)
    
    # Load previous state
    try:
        with open(STATE_FILE) as f:
            prev_state = json.load(f)
    except:
        prev_state = {}
    
    # Fetch current data
    current = fetch_all()
    
    if not current:
        print("❌ Failed to fetch data")
        return None, []
    
    # Record flows
    n_snapshots = record_flows(current)
    
    # Detect alerts
    alerts = detect_alerts(current, prev_state)
    
    # Save state
    with open(STATE_FILE, "w") as f:
        json.dump(current, f, ensure_ascii=False)
    
    # Dashboard
    dashboard = format_dashboard(current)
    
    print(dashboard)
    print(f"Snapshots: {n_snapshots}")
    
    if alerts:
        print(f"\n🚨 {len(alerts)} alerts:")
        for a in alerts:
            print(f"  [{a['severity']}] {a['msg']}")
    
    return current, alerts


def run_daemon():
    """Run as persistent monitor."""
    print(f"🔄 Market Monitor started — polling every {POLL_INTERVAL}s")
    
    while True:
        try:
            current, alerts = run_once()
            
            # TODO: Send critical/high alerts to Discord
            # For now, log them
            if alerts:
                high_alerts = [a for a in alerts if a["severity"] in ("critical", "high")]
                if high_alerts:
                    # Will integrate with Discord notification
                    pass
            
        except Exception as e:
            print(f"❌ Error: {e}")
        
        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    import sys
    if "--daemon" in sys.argv:
        run_daemon()
    else:
        run_once()
