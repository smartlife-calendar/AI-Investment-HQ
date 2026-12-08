#!/usr/bin/env python3
"""
StockIQ Backtest v3 — Rolling Performance Tracker
Reads signal history from GitHub, computes actual forward returns.
Includes ATR-based stop-loss simulation and market-cap filters.
Outputs: data/backtest.json (pushed to gh-pages)
"""
import os, json, base64, urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor

GH_TOKEN = os.environ.get("GH_TOKEN", "")
REPO = "smartlife-calendar/AI-Investment-HQ"
API = f"https://api.github.com/repos/{REPO}"
GH_HEADERS = {"Authorization": f"token {GH_TOKEN}", "Accept": "application/vnd.github.v3+json"}

# ── Config ──
MIN_MCAP_B = 2.0          # Skip stocks < $2B market cap
STOP_LOSS_PCT = -0.08     # -8% stop loss (simplified ATR proxy)
HOLD_PERIODS = [5, 10, 20]
LOOKBACK_DAYS = 90


def gh_get_json(path, branch="gh-pages"):
    """Fetch JSON file from GitHub."""
    try:
        url = f"{API}/contents/{path}?ref={branch}"
        req = urllib.request.Request(url, headers=GH_HEADERS)
        d = json.loads(urllib.request.urlopen(req, timeout=15).read())
        return json.loads(base64.b64decode(d["content"]).decode())
    except:
        return None


def gh_put(path, content_str, msg, branch="gh-pages"):
    """Push JSON to GitHub."""
    encoded = base64.b64encode(content_str.encode()).decode()
    sha = None
    try:
        url = f"{API}/contents/{path}?ref={branch}"
        req = urllib.request.Request(url, headers=GH_HEADERS)
        d = json.loads(urllib.request.urlopen(req, timeout=10).read())
        sha = d.get("sha")
    except: pass
    payload = {"message": msg, "content": encoded, "branch": branch}
    if sha: payload["sha"] = sha
    req = urllib.request.Request(f"{API}/contents/{path}", data=json.dumps(payload).encode(),
        headers={**GH_HEADERS, "Content-Type": "application/json"}, method="PUT")
    r = json.loads(urllib.request.urlopen(req, timeout=30).read())
    return r.get("commit", {}).get("sha", "?")[:7]


def fetch_signal_history():
    """Get signal snapshots from recent signals.json commits."""
    # Get current signals
    current = gh_get_json("data/signals.json")
    if not current:
        print("❌ Cannot fetch signals.json")
        return [], {}
    
    # Get historical commits for signals.json
    url = f"{API}/commits?path=data/signals.json&sha=gh-pages&per_page=60"
    req = urllib.request.Request(url, headers=GH_HEADERS)
    commits = json.loads(urllib.request.urlopen(req, timeout=15).read())
    
    print(f"  Found {len(commits)} signal snapshots")
    return current, commits


def fetch_prices_batch(symbols, days_back=120):
    """Fetch price history for multiple symbols using yfinance-like Yahoo API."""
    import time
    headers = {"User-Agent": "Mozilla/5.0"}
    price_data = {}
    
    def fetch_one(sym):
        try:
            url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
                   f"?range={days_back}d&interval=1d")
            req = urllib.request.Request(url, headers=headers)
            d = json.loads(urllib.request.urlopen(req, timeout=8).read())
            r = d["chart"]["result"][0]
            ts = r["timestamp"]
            closes = r["indicators"]["quote"][0]["close"]
            tw = timezone(timedelta(hours=-4))  # EST
            prices = {}
            for i, t in enumerate(ts):
                if closes[i] is None: continue
                dt = datetime.fromtimestamp(t, tz=timezone.utc)
                date_str = dt.strftime("%Y-%m-%d")
                prices[date_str] = closes[i]
            price_data[sym] = prices
        except:
            pass
    
    # Batch with rate limiting
    batch_size = 10
    for i in range(0, len(symbols), batch_size):
        batch = symbols[i:i+batch_size]
        with ThreadPoolExecutor(max_workers=6) as pool:
            pool.map(fetch_one, batch)
        if i + batch_size < len(symbols):
            time.sleep(0.5)
    
    return price_data


def get_mcap(sym, headers={"User-Agent": "Mozilla/5.0"}):
    """Quick market cap check."""
    try:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=1d&interval=1d"
        req = urllib.request.Request(url, headers=headers)
        d = json.loads(urllib.request.urlopen(req, timeout=5).read())
        meta = d["chart"]["result"][0]["meta"]
        # Approximate mcap from price * typical shares
        return None  # We'll use earnings_roe.json instead
    except:
        return None


def run():
    now_tw = datetime.now(timezone(timedelta(hours=8)))
    print(f"📊 Backtest v3 — {now_tw.strftime('%Y/%m/%d %H:%M')}")
    
    # 1. Get current signals + alpha data
    print("\n1. Loading signal data...")
    signals_data = gh_get_json("data/signals.json")
    alpha_data = gh_get_json("data/alpha.json")
    earnings_data = gh_get_json("data/earnings_roe.json")
    
    if not signals_data:
        print("❌ No signals data")
        return
    
    signals = signals_data.get("signals", [])
    regime = signals_data.get("market_regime", {})
    print(f"  Signals: {len(signals)}, Regime: {regime.get('regime', '?')}")
    
    # 2. Build entry list from BUY/SCALE_IN signals
    # Look at current + historical signal states
    print("\n2. Identifying entry signals...")
    
    # Current BUY/SCALE_IN
    buy_signals = [s for s in signals if s.get("action") in ("BUY", "SCALE_IN")]
    print(f"  Current BUY/SCALE_IN: {len(buy_signals)}")
    
    # Build mcap filter from earnings data
    mcap_map = {}
    if earnings_data:
        for sym, info in earnings_data.items():
            if isinstance(info, dict):
                mc = info.get("market_cap")
                if mc:
                    mcap_map[sym] = mc / 1e9  # to billions
    
    # 3. Get all stocks that have been in BUY in the last 90 days
    # We need to look at the signals.json git history
    print("\n3. Fetching historical signals...")
    url = f"{API}/commits?path=data/signals.json&sha=gh-pages&per_page=60"
    req = urllib.request.Request(url, headers=GH_HEADERS)
    try:
        commits = json.loads(urllib.request.urlopen(req, timeout=15).read())
    except:
        commits = []
    print(f"  {len(commits)} historical snapshots")
    
    # Sample every ~3rd commit to reduce API calls
    sampled = commits[::3][:20]  # Max 20 snapshots
    
    # Track when stocks entered BUY
    entry_signals = {}  # key: symbol, value: {entry_date, entry_price, score, ...}
    
    for i, commit in enumerate(sampled):
        date = commit["commit"]["committer"]["date"][:10]
        sha = commit["sha"]
        
        try:
            blob_url = f"{API}/contents/data/signals.json?ref={sha}"
            req = urllib.request.Request(blob_url, headers=GH_HEADERS)
            d = json.loads(urllib.request.urlopen(req, timeout=15).read())
            hist_signals = json.loads(base64.b64decode(d["content"]).decode())
            
            for s in hist_signals.get("signals", []):
                sym = s.get("symbol", "")
                action = s.get("action", "")
                if action in ("BUY", "SCALE_IN") and sym not in entry_signals:
                    # First time we see this as BUY
                    mcap = mcap_map.get(sym, 999)
                    if mcap < MIN_MCAP_B:
                        continue  # Skip small caps
                    
                    entry_signals[sym] = {
                        "symbol": sym,
                        "entry_date": date,
                        "entry_price": s.get("price", 0),
                        "score": s.get("score", 0),
                        "action": action,
                        "mcap_b": round(mcap, 1),
                    }
            
            print(f"  [{i+1}/{len(sampled)}] {date}: {len(entry_signals)} entries so far")
        except Exception as e:
            print(f"  [{i+1}] {date}: error {e}")
            continue
    
    print(f"\n  Total entry signals: {len(entry_signals)}")
    
    if not entry_signals:
        # Push empty result
        result = {
            "generated_at": now_tw.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
            "results": {"5d": _empty(), "10d": _empty(), "20d": _empty()},
            "alerts": [{"level": "warn", "msg": "No entry signals found in last 90 days"}],
            "status": "⚠️ NO DATA",
        }
        sha = gh_put("data/backtest.json", json.dumps(result, ensure_ascii=False, indent=2),
                      f"Backtest v3 {now_tw.strftime('%Y/%m/%d')} (no data)")
        print(f"\n✅ → {sha}")
        return
    
    # 4. Fetch price data for all entry symbols
    print("\n4. Fetching price history...")
    syms = list(entry_signals.keys())
    price_data = fetch_prices_batch(syms, days_back=LOOKBACK_DAYS + 30)
    print(f"  Got prices for {len(price_data)}/{len(syms)} symbols")
    
    # 5. Compute forward returns with stop-loss
    print("\n5. Computing forward returns...")
    
    all_results = {p: [] for p in HOLD_PERIODS}
    
    for sym, entry in entry_signals.items():
        if sym not in price_data:
            continue
        
        prices = price_data[sym]
        entry_date = entry["entry_date"]
        entry_price = entry["entry_price"]
        
        if not entry_price or entry_price <= 0:
            continue
        
        # Get sorted dates after entry
        all_dates = sorted(prices.keys())
        try:
            entry_idx = next(i for i, d in enumerate(all_dates) if d >= entry_date)
        except StopIteration:
            continue
        
        future_dates = all_dates[entry_idx:]
        if len(future_dates) < 2:
            continue
        
        # Use actual price on entry date if available
        actual_entry = prices.get(entry_date, entry_price)
        
        for hold_days in HOLD_PERIODS:
            if len(future_dates) <= hold_days:
                continue
            
            # Simulate with stop-loss
            exit_price = None
            exit_date = None
            exit_reason = "hold"
            stopped_out = False
            
            for j in range(1, min(hold_days + 1, len(future_dates))):
                day_price = prices.get(future_dates[j])
                if day_price is None:
                    continue
                
                day_return = (day_price - actual_entry) / actual_entry
                
                # Check stop-loss
                if day_return <= STOP_LOSS_PCT:
                    exit_price = day_price
                    exit_date = future_dates[j]
                    exit_reason = "stop_loss"
                    stopped_out = True
                    break
            
            if not stopped_out:
                # Hold to end of period
                target_idx = min(entry_idx + hold_days, len(all_dates) - 1)
                exit_price = prices.get(all_dates[target_idx])
                exit_date = all_dates[target_idx]
            
            if exit_price and actual_entry:
                ret = (exit_price - actual_entry) / actual_entry * 100
                all_results[hold_days].append({
                    "symbol": sym,
                    "entry_date": entry_date,
                    "exit_date": exit_date,
                    "entry_price": round(actual_entry, 2),
                    "exit_price": round(exit_price, 2),
                    "return_pct": round(ret, 2),
                    "score": entry["score"],
                    "exit_reason": exit_reason,
                    "mcap_b": entry.get("mcap_b"),
                })
    
    # 6. Compute statistics
    print("\n6. Computing statistics...")
    
    results_summary = {}
    for period in HOLD_PERIODS:
        trades = all_results[period]
        key = f"{period}d"
        
        if not trades:
            results_summary[key] = _empty()
            continue
        
        returns = [t["return_pct"] for t in trades]
        wins = [r for r in returns if r > 0]
        losses = [r for r in returns if r <= 0]
        stopped = [t for t in trades if t["exit_reason"] == "stop_loss"]
        
        avg_ret = sum(returns) / len(returns)
        win_rate = len(wins) / len(returns) * 100
        
        # Sort for best/worst
        trades_sorted = sorted(trades, key=lambda t: t["return_pct"])
        
        results_summary[key] = {
            "n": len(trades),
            "avg_return": round(avg_ret, 2),
            "median_return": round(sorted(returns)[len(returns)//2], 2),
            "win_rate": round(win_rate, 1),
            "avg_win": round(sum(wins)/len(wins), 2) if wins else 0,
            "avg_loss": round(sum(losses)/len(losses), 2) if losses else 0,
            "stopped_out": len(stopped),
            "stop_rate": round(len(stopped)/len(trades)*100, 1),
            "best": {
                "symbol": trades_sorted[-1]["symbol"],
                "entry": trades_sorted[-1]["entry_date"],
                "return_pct": trades_sorted[-1]["return_pct"],
                "score": trades_sorted[-1]["score"],
            },
            "worst": {
                "symbol": trades_sorted[0]["symbol"],
                "entry": trades_sorted[0]["entry_date"],
                "return_pct": trades_sorted[0]["return_pct"],
                "score": trades_sorted[0]["score"],
            },
        }
        
        # Print summary
        print(f"\n  {key}: n={len(trades)} avg={avg_ret:+.2f}% win={win_rate:.0f}% "
              f"stopped={len(stopped)} ({len(stopped)/len(trades)*100:.0f}%)")
        print(f"    Best: {trades_sorted[-1]['symbol']} +{trades_sorted[-1]['return_pct']:.1f}%")
        print(f"    Worst: {trades_sorted[0]['symbol']} {trades_sorted[0]['return_pct']:.1f}%")
    
    # 7. Generate alerts
    alerts = []
    targets = {"5d": (0.5, 50), "10d": (1.0, 50), "20d": (1.5, 50)}
    status = "✅ OK"
    
    for key, (target_ret, target_wr) in targets.items():
        r = results_summary.get(key, {})
        n = r.get("n", 0)
        if n < 5:
            alerts.append({"level": "info", "msg": f"{key}: 樣本不足 ({n} 筆)"})
            continue
        
        avg = r.get("avg_return", 0)
        wr = r.get("win_rate", 0)
        
        if avg < target_ret:
            alerts.append({"level": "warn", "msg": f"⚠️ {key} avg return {avg:.2f}% < target +{target_ret}%"})
            status = "⚠️ BELOW TARGET"
        if wr < target_wr:
            alerts.append({"level": "warn", "msg": f"⚠️ {key} win rate {wr:.1f}% < target {target_wr}%"})
            status = "⚠️ BELOW TARGET"
    
    # 8. Score breakdown (how do different score levels perform?)
    score_breakdown = {}
    for period in [5, 10]:
        key = f"{period}d"
        trades = all_results[period]
        by_score = defaultdict(list)
        for t in trades:
            by_score[t["score"]].append(t["return_pct"])
        
        breakdown = {}
        for score in sorted(by_score.keys()):
            rets = by_score[score]
            breakdown[str(score)] = {
                "n": len(rets),
                "avg": round(sum(rets)/len(rets), 2),
                "win_rate": round(len([r for r in rets if r > 0])/len(rets)*100, 1),
            }
        score_breakdown[key] = breakdown
    
    # 9. Recent trades (last 10)
    recent = sorted(
        [t for t in all_results[5] if t.get("exit_date")],
        key=lambda t: t["exit_date"],
        reverse=True
    )[:10]
    
    # 10. Build output (compatible with website JS format)
    output = {
        "generated_at": now_tw.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "algorithm": "v3_rolling_with_stoploss",
        "entry_criteria": f"BUY/SCALE_IN, mcap≥${MIN_MCAP_B}B, stop_loss={STOP_LOSS_PCT*100:.0f}%",
        "signal_count": len(entry_signals),
        "symbols_analyzed": len(price_data),
        "market_regime": regime.get("regime", "?"),
        "targets": {k: {"avg_return": v[0], "win_rate": v[1]} for k, v in targets.items()},
        "results": results_summary,
        "score_breakdown": score_breakdown,
        "recent_trades": recent,
        "alerts": alerts,
        "status": status,
    }
    
    # Push
    sha = gh_put("data/backtest.json",
                  json.dumps(output, ensure_ascii=False, indent=2),
                  f"Backtest v3 {now_tw.strftime('%Y/%m/%d')} | "
                  + " | ".join(f"{k}: {v.get('avg_return',0):+.1f}% w{v.get('win_rate',0):.0f}%"
                               for k, v in results_summary.items() if v.get('n', 0) > 0))
    print(f"\n✅ → {sha}")


def _empty():
    return {"n": 0, "avg_return": 0, "median_return": 0, "win_rate": 0,
            "avg_win": 0, "avg_loss": 0, "stopped_out": 0, "stop_rate": 0,
            "best": None, "worst": None}


if __name__ == "__main__":
    run()
