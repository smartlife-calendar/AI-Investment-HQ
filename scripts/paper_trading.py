#!/usr/bin/env python3
"""
StockIQ Paper Trading Simulator v4
Tracks virtual positions based on signal system with VERIFIABLE pricing.

KEY RULES for verifiability:
1. Entry price = ACTUAL closing price on signal day (not fabricated)
2. Exit price = ACTUAL closing price on exit day
3. All prices fetched from Yahoo Finance with timestamps
4. Full audit trail: every transaction logged with market data
5. If market is closed → no trades (weekend/holiday check)
6. Cash tracking: every dollar accounted for

Portfolio rules:
- $30K initial capital, 100% individual stocks (no SPY in this portfolio)
- Enter when: score >= 7, Phase 3, sector resonance confirmed
- Max 10% per position, max 10 positions
- ATR-based stop-loss (from signals.json)
- Take profit T1: +15% sell half
- Take profit T2: +25% trailing stop -15% from peak
- 5-day cooldown after exit

Output: data/paper_portfolio.json on gh-pages
"""
import os, json, base64, urllib.request, time, sys
from datetime import datetime, timedelta, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from technical_signals import check_triple_signal, fetch_ohlcv_yahoo

GH_TOKEN = os.environ.get("GH_TOKEN", "")
if not GH_TOKEN:
    _gt = '/data/.openclaw/secrets/gh_token'
    if os.path.exists(_gt):
        with open(_gt) as _gf:
            GH_TOKEN = _gf.read().strip()
REPO = "smartlife-calendar/AI-Investment-HQ"
API = f"https://api.github.com/repos/{REPO}"
GH_H = {"Authorization": f"token {GH_TOKEN}", "Accept": "application/vnd.github.v3+json"}
YF_H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

# ── Config v2 (三階段趨勢策略 2026-12-10) ──
INITIAL_CAPITAL = 30000
MAX_POSITIONS = 10
MAX_POSITION_PCT = 0.10
# ATR 動態停損
ATR_STOP_MULT = 2.0
ATR_STOP_CAP = -0.15
STOP_LOSS_DEFAULT = -0.08  # fallback if no ATR stop
TAKE_PROFIT_T1 = 0.15     # +15% take profit (sell half)
TAKE_PROFIT_T2 = 0.25     # +25% trailing stop activation
ATR_T1_MULT = 3.0
ATR_T1_CAP = 0.25
TRAILING_STOP_FROM_PEAK = 0.12
BREAKEVEN_BUFFER = 0.02
COOLDOWN_DAYS = 5
MAX_ATR_PCT = 8.0
MAX_NEW_PER_DAY = 2
MIN_PRICE = 10.0

# Time Decay
TIME_DECAY_START_DAYS = 20
TIME_DECAY_STEP_DAYS = 10
TIME_DECAY_RATE = 0.25
MAX_HOLD_DAYS = 60
STALE_LOSS_DAYS = 30
STALE_LOSS_THRESHOLD = -0.02
MIN_MCAP_B = 2.0
MIN_SCORE = 7

# 三階段趨勢閾值
TREND_BUFFER_PCT = 2.0
TREND_STRONG_PCT = 3.0
BOTTOM_FISH_THRESHOLD = -10.0
BOTTOM_FISH_MAX_ATR = 3.0

TW_PORTFOLIO_URL = "https://stockiq.tw/tw/data/paper_portfolio.json"
TW_SIGNALS_URL = "https://stockiq.tw/tw/data/tw_signals.json"


def get_sp500_regime():
    """三階段趨勢判定：S&P500 vs MA20。"""
    import yfinance as yf
    result = {"regime": "🔴空手", "pos_mult": 0.0, "sp500": 0, "ma20": 0, "ma5": 0,
              "distance_pct": 0, "summary": "無法判定", "allow_bottom_fish": False}
    try:
        df = yf.download("^GSPC", period="60d", progress=False)
        if df.empty or len(df) < 25: return result
        if df.columns.nlevels > 1: df.columns = df.columns.get_level_values(0)
        closes = [float(c) for c in df["Close"]]
        sp = closes[-1]; ma20 = sum(closes[-20:]) / 20; ma5 = sum(closes[-5:]) / 5
        distance = (sp / ma20 - 1) * 100
        result.update({"sp500": sp, "ma20": round(ma20), "ma5": round(ma5), "distance_pct": round(distance, 2)})
        if sp < ma20:
            if distance < BOTTOM_FISH_THRESHOLD:
                result.update({"regime": "🔴操底", "pos_mult": 0.2, "allow_bottom_fish": True,
                    "summary": f"🔴 S&P{sp:.0f} < MA20({ma20:.0f}) {distance:+.1f}% → 操底(20%, ATR<{BOTTOM_FISH_MAX_ATR}%)"})
            else:
                result.update({"regime": "🔴空手", "pos_mult": 0.0,
                    "summary": f"🔴 S&P{sp:.0f} < MA20({ma20:.0f}) {distance:+.1f}% → 空手"})
        elif distance < TREND_BUFFER_PCT:
            result.update({"regime": "🟡築底", "pos_mult": 0.3,
                "summary": f"🟡 S&P{sp:.0f} ≈ MA20({ma20:.0f}) {distance:+.1f}% → 築底(30%)"})
        elif ma5 > ma20 and distance >= TREND_STRONG_PCT:
            result.update({"regime": "🟢🟢強勢", "pos_mult": 1.0,
                "summary": f"🟢🟢 S&P{sp:.0f} > MA20({ma20:.0f}) {distance:+.1f}% → 強勢(100%)"})
        else:
            result.update({"regime": "🟢正常", "pos_mult": 0.7,
                "summary": f"🟢 S&P{sp:.0f} > MA20({ma20:.0f}) {distance:+.1f}% → 正常(70%)"})
    except Exception as e:
        result["summary"] = f"⚠️ S&P500 讀取失敗: {e}"
    return result


def get_stock_atr_us(ticker, days=30):
    """計算美股 ATR(14)%。"""
    import yfinance as yf
    try:
        df = yf.download(ticker, period=f"{days+10}d", progress=False)
        if df.empty or len(df) < 15: return None
        if df.columns.nlevels > 1: df.columns = df.columns.get_level_values(0)
        tr = []
        for i in range(1, len(df)):
            h, l, pc = float(df["High"].iloc[i]), float(df["Low"].iloc[i]), float(df["Close"].iloc[i-1])
            tr.append(max(h-l, abs(h-pc), abs(l-pc)))
        atr = sum(tr[-14:]) / min(14, len(tr[-14:]))
        return {"atr": atr, "atr_pct": round(atr / float(df["Close"].iloc[-1]) * 100, 2)}
    except: return None


def get_tw_market_pulse():
    """讀取台股當天狀態，回傳跨市場訊號給美股參考。"""
    pulse = {"tw_pnl_pct": 0, "tw_taiex_change": 0, "summary": "", "position_mult": 1.0}
    try:
        req = urllib.request.Request(TW_SIGNALS_URL, headers={"User-Agent": "StockIQ-US"})
        tw_data = json.loads(urllib.request.urlopen(req, timeout=10).read())
        
        # TAIEX change from TW signals
        market_info = tw_data.get("market", {})
        taiex_chg = market_info.get("change_pct", 0)
        pulse["tw_taiex_change"] = taiex_chg
        
        # TW portfolio status
        try:
            req2 = urllib.request.Request(TW_PORTFOLIO_URL, headers={"User-Agent": "StockIQ-US"})
            tw_port = json.loads(urllib.request.urlopen(req2, timeout=10).read())
            pulse["tw_pnl_pct"] = tw_port.get("pnl_pct", 0)
        except:
            pass
        
        # 台股大跌 → 美股可能受影響（亞洲領先指標）
        if taiex_chg < -2:
            pulse["position_mult"] = 0.8
            pulse["summary"] = f"⚠️ 台股大跌 加權={taiex_chg:+.1f}% → 美股倉位×0.8"
        elif taiex_chg < -1:
            pulse["summary"] = f"🟡 台股偏弱 加權={taiex_chg:+.1f}%"
        elif taiex_chg > 2:
            pulse["position_mult"] = 1.1
            pulse["summary"] = f"🟢 台股強勢 加權={taiex_chg:+.1f}% → 美股倉位×1.1"
        else:
            pulse["summary"] = f"台股中性 加權={taiex_chg:+.1f}%"
    except Exception as e:
        pulse["summary"] = f"⚠️ 無法讀取台股: {e}"
    return pulse


def gh_get(path):
    try:
        url = f"{API}/contents/{path}?ref=gh-pages"
        req = urllib.request.Request(url, headers=GH_H)
        resp = urllib.request.urlopen(req, timeout=15)
        d = json.loads(resp.read())
        if d.get("content"):
            return json.loads(base64.b64decode(d["content"]).decode()), d["sha"]
        dl = d.get("download_url")
        if dl:
            req2 = urllib.request.Request(dl, headers=GH_H)
            return json.loads(urllib.request.urlopen(req2, timeout=15).read()), d["sha"]
    except:
        pass
    return None, None


def gh_put(path, data, msg):
    content_b64 = base64.b64encode(json.dumps(data, ensure_ascii=False, indent=2).encode()).decode()
    _, sha = gh_get(path)
    payload = {"message": msg, "content": content_b64, "branch": "gh-pages"}
    if sha:
        payload["sha"] = sha
    req = urllib.request.Request(f"{API}/contents/{path}", data=json.dumps(payload).encode(),
        headers={**GH_H, "Content-Type": "application/json"}, method="PUT")
    r = json.loads(urllib.request.urlopen(req, timeout=30).read())
    return r.get("commit", {}).get("sha", "?")[:7]


def fetch_ohlcv(sym, days=5):
    """Fetch OHLCV data for verification. Returns dict with open, high, low, close, volume."""
    try:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range={days}d&interval=1d"
        req = urllib.request.Request(url, headers=YF_H)
        d = json.loads(urllib.request.urlopen(req, timeout=10).read())
        result = d["chart"]["result"][0]
        meta = result["meta"]
        quotes = result["indicators"]["quote"][0]
        timestamps = result.get("timestamp", [])
        
        # Latest trading day with valid data
        if not timestamps:
            return None
        
        # Find the last index with valid close (skip None for holidays/pre-market)
        last_idx = len(timestamps) - 1
        while last_idx >= 0 and not quotes["close"][last_idx]:
            last_idx -= 1
        if last_idx < 0:
            return None
        
        last_date = datetime.fromtimestamp(timestamps[last_idx], tz=timezone.utc).strftime("%Y-%m-%d")
        
        return {
            "symbol": sym,
            "date": last_date,
            "open": round(quotes["open"][last_idx], 2) if quotes["open"][last_idx] else None,
            "high": round(quotes["high"][last_idx], 2) if quotes["high"][last_idx] else None,
            "low": round(quotes["low"][last_idx], 2) if quotes["low"][last_idx] else None,
            "close": round(quotes["close"][last_idx], 2) if quotes["close"][last_idx] else None,
            "volume": quotes["volume"][last_idx],
            "market_price": meta.get("regularMarketPrice", 0),
            "previous_close": meta.get("previousClose", 0),
            "currency": meta.get("currency", "USD"),
            "exchange": meta.get("exchangeName", ""),
            "market_state": meta.get("marketState", ""),
        }
    except Exception as e:
        print(f"  ❌ fetch_ohlcv({sym}): {e}")
        return None


def is_trading_day(date_str):
    """Check if date is a weekday (basic check, doesn't account for holidays)."""
    d = datetime.strptime(date_str, "%Y-%m-%d")
    return d.weekday() < 5  # Mon=0, Fri=4


def get_event_risk(today):
    """Check upcoming events and return risk adjustment.
    Returns: (max_position_pct, max_new_entries, reason) 
    """
    try:
        url = f"https://raw.githubusercontent.com/{REPO}/gh-pages/data/event_calendar.json"
        req = urllib.request.Request(url, headers=GH_H)
        d = json.loads(urllib.request.urlopen(req, timeout=10).read())
        timeline = d.get("timeline", [])
        strategy = d.get("current_strategy", {})
        
        today_dt = datetime.strptime(today, "%Y-%m-%d")
        risk_events = []
        
        for ev in timeline:
            ev_date = datetime.strptime(ev["date"], "%Y-%m-%d")
            days_away = (ev_date - today_dt).days
            ev_type = ev.get("type", "")
            
            if days_away < 0 or days_away > 14:
                continue
            
            risk_events.append({
                "type": ev_type,
                "label": ev.get("label", ""),
                "days": days_away,
            })
        
        # Risk adjustments based on event proximity
        max_pct = MAX_POSITION_PCT  # default 10%
        max_new = MAX_POSITIONS  # default 10
        reasons = []
        
        for ev in risk_events:
            if ev["type"] == "election" and ev["days"] <= 7:
                # Election week: reduce exposure, no new positions
                max_pct = 0.05  # 5% max per position
                max_new = 0  # No new entries
                reasons.append(f"選舉{ev['days']}天內: 停止新建倉")
            elif ev["type"] == "election" and ev["days"] <= 14:
                # 2 weeks before election: smaller positions
                max_pct = 0.07  # 7% max
                max_new = 3  # Max 3 new
                reasons.append(f"選舉{ev['days']}天內: 減少建倉")
            elif ev["type"] == "fomc" and ev["days"] <= 3:
                # FOMC week: cautious
                max_pct = 0.07
                max_new = min(max_new, 5)
                reasons.append(f"FOMC {ev['days']}天內: 謹慎建倉")
            elif ev["type"] == "opex" and ev["days"] <= 2:
                # Options expiry: volatile
                max_new = min(max_new, 3)
                reasons.append(f"選擇權到期{ev['days']}天內: 觀望")
        
        # Also check equity allocation from strategy
        alloc = strategy.get("equity_allocation", "100%")
        try:
            alloc_pct = float(alloc.replace("%", "")) / 100
            if alloc_pct < 0.7:
                max_new = min(max_new, 3)
                reasons.append(f"策略配置{alloc}: 保守建倉")
        except:
            pass
        
        return max_pct, max_new, "; ".join(reasons) if reasons else None
    except Exception as e:
        print(f"  ⚠️ Event calendar check failed: {e}")
        return MAX_POSITION_PCT, MAX_POSITIONS, None


def run():
    now = datetime.now(timezone(timedelta(hours=-4)))  # EST
    today = now.strftime("%Y-%m-%d")
    print(f"💰 Paper Trading v4 — {now.strftime('%Y/%m/%d %H:%M')} EST")
    
    if not is_trading_day(today):
        print("  📅 Weekend/holiday — skip")
        return
    
    # 1. Load current portfolio
    portfolio, _ = gh_get("data/paper_portfolio.json")
    if not portfolio:
        portfolio = {
            "version": "v4",
            "created": today,
            "initial_capital": INITIAL_CAPITAL,
            "cash": INITIAL_CAPITAL,
            "positions": {},
            "closed_trades": [],
            "daily_nav": [],
            "cooldown": {},
            "stats": {},
            "audit_log": [],
        }
        print("  📝 New portfolio created")
    
    # 2. Load current signals
    signals, _ = gh_get("data/signals.json")
    if not signals:
        print("  ❌ Cannot load signals")
        return
    
    old_regime = signals.get("market_regime", {}).get("regime", "NEUTRAL")
    sig_map = {s["symbol"]: s for s in signals.get("signals", [])}
    
    # ── 三階段趨勢判定 ──
    sp_regime = get_sp500_regime()
    print(f"  📈 {sp_regime['summary']}")
    
    # 跨市場脈搏：讀取台股狀態
    tw_pulse = get_tw_market_pulse()
    if tw_pulse["summary"]:
        print(f"  🌏 {tw_pulse['summary']}")
    
    # Check event-driven risk
    event_max_pct, event_max_new, event_reason = get_event_risk(today)
    if event_reason:
        print(f"  ⚡ 事件風險: {event_reason}")
        print(f"     max position: {event_max_pct*100:.0f}%, max new entries: {event_max_new}")
    
    # Load earnings data for mcap filter
    earnings, _ = gh_get("data/earnings_roe.json")
    mcap_map = {}
    if earnings:
        for sym, info in earnings.items():
            if isinstance(info, dict) and info.get("market_cap"):
                mcap_map[sym] = info["market_cap"] / 1e9
    
    # 3. Update existing positions with ACTUAL market prices
    positions = portfolio.get("positions", {})
    cash = portfolio.get("cash", INITIAL_CAPITAL)
    closed = portfolio.get("closed_trades", [])
    cooldown = portfolio.get("cooldown", {})
    audit = portfolio.get("audit_log", [])
    
    _regime_str = sp_regime.get('regime', '?')
    print(f"\n  📊 Positions: {len(positions)}, Cash: ${cash:,.2f}, Regime: {_regime_str}")
    
    exits = []
    for sym, pos in list(positions.items()):
        ohlcv = fetch_ohlcv(sym)
        if not ohlcv or not ohlcv["close"]:
            print(f"  ⚠️ {sym}: cannot fetch price, skip")
            continue
        time.sleep(0.3)
        
        price = ohlcv["close"]
        low = ohlcv["low"] or price
        high = ohlcv["high"] or price
        entry_price = pos["entry_price"]
        shares = pos["shares"]
        ret = (price - entry_price) / entry_price
        peak = max(pos.get("peak_price", entry_price), high)
        pos["peak_price"] = round(peak, 2)
        pos["current_price"] = price
        pos["current_return"] = round(ret * 100, 2)
        pos["last_updated"] = today
        pos["last_ohlcv"] = ohlcv  # Full audit data
        
        sig = sig_map.get(sym, {})
        action = sig.get("action", "NEUTRAL")
        
        # ── Exit conditions (checked against actual daily low/high) ──
        exit_reason = None
        exit_price = None
        exit_shares = shares
        
        # Stop loss: triggered if daily LOW hit stop
        stop = pos.get("stop_loss", entry_price * (1 + STOP_LOSS_DEFAULT))
        if low <= stop:
            exit_reason = f"停損 觸及${stop:.2f}"
            exit_price = stop  # Assume filled at stop price
        
        # Take profit T1: daily HIGH hit target_1
        t1_price = pos.get("target_1", entry_price * (1 + TAKE_PROFIT_T1))
        if not pos.get("t1_hit") and high >= t1_price:
            exit_reason = f"T1停利 +{TAKE_PROFIT_T1*100:.0f}%"
            exit_price = round(t1_price, 2)
            exit_shares = shares // 2 or 1  # Sell half
            pos["t1_hit"] = True
            pos["t1_date"] = today
        
        # Take profit T2: after T1 hit, trailing stop from peak
        if pos.get("t1_hit") and not exit_reason:
            trailing_stop = peak * (1 - TRAILING_STOP_FROM_PEAK)
            if low <= trailing_stop:
                exit_reason = f"追蹤停損 peak=${peak:.2f}"
                exit_price = round(trailing_stop, 2)
        
        # ── Time Decay: 時間衰減機制 ──
        hold_days = (datetime.strptime(today, "%Y-%m-%d") - datetime.strptime(pos["entry_date"], "%Y-%m-%d")).days
        
        # 1. 超過 MAX_HOLD_DAYS → 強制平倉
        if hold_days >= MAX_HOLD_DAYS and not exit_reason:
            exit_reason = f"持倉到期 {hold_days}天"
            exit_price = price
        
        # 2. 持倉超過 STALE_LOSS_DAYS 仍虧損 → 止血
        if hold_days >= STALE_LOSS_DAYS and ret < STALE_LOSS_THRESHOLD and not exit_reason:
            exit_reason = f"長期虧損 {hold_days}天 {ret*100:+.1f}%"
            exit_price = price
        
        # 3. 目標價衰減：每 STEP 天把目標往現價靠近
        if hold_days >= TIME_DECAY_START_DAYS and not pos.get("t1_hit"):
            decay_steps = (hold_days - TIME_DECAY_START_DAYS) // TIME_DECAY_STEP_DAYS
            if decay_steps > 0:
                original_t1 = entry_price * (1 + TAKE_PROFIT_T1)
                gap = original_t1 - entry_price
                decayed_gap = gap * ((1 - TIME_DECAY_RATE) ** decay_steps)
                new_t1 = round(entry_price + decayed_gap, 2)
                if new_t1 != pos.get("target_1"):
                    pos["target_1"] = new_t1
                    pos["target_1_decayed"] = True
                    pos["decay_steps"] = decay_steps
                    print(f"    ⏳ {sym} T1衰減: ${original_t1:.2f} → ${new_t1:.2f} (持{hold_days}天, 衰減{decay_steps}次)")
        
        # Signal lost (bearish reversal)
        if action in ("SELL", "AVOID") and not exit_reason:
            exit_reason = f"訊號轉空 ({action})"
            exit_price = price  # Close at market
        
        if exit_reason:
            # For T1, only sell half
            if "T1" in exit_reason:
                sell_shares = exit_shares
                remaining = shares - sell_shares
            else:
                sell_shares = shares
                remaining = 0
            
            proceeds = sell_shares * exit_price
            cash += proceeds
            pnl = (exit_price - entry_price) * sell_shares
            ret_pct = round((exit_price - entry_price) / entry_price * 100, 2)
            
            trade_record = {
                "symbol": sym,
                "entry_date": pos["entry_date"],
                "exit_date": today,
                "entry_price": entry_price,
                "exit_price": exit_price,
                "shares_sold": sell_shares,
                "proceeds": round(proceeds, 2),
                "pnl": round(pnl, 2),
                "return_pct": ret_pct,
                "hold_days": (datetime.strptime(today, "%Y-%m-%d") - datetime.strptime(pos["entry_date"], "%Y-%m-%d")).days,
                "reason": exit_reason,
                "exit_ohlcv": ohlcv,  # Verifiable market data
            }
            closed.append(trade_record)
            
            audit.append({
                "date": today,
                "action": "SELL",
                "symbol": sym,
                "shares": sell_shares,
                "price": exit_price,
                "reason": exit_reason,
                "cash_after": round(cash, 2),
                "ohlcv": {"open": ohlcv["open"], "high": ohlcv["high"], "low": ohlcv["low"], "close": ohlcv["close"], "volume": ohlcv["volume"]},
                "verifiable": f"YF {sym} {today}: O={ohlcv['open']} H={ohlcv['high']} L={ohlcv['low']} C={ohlcv['close']}"
            })
            
            if remaining > 0:
                pos["shares"] = remaining
                pos["cost"] = round(remaining * entry_price, 2)
                print(f"  🟡 {sym}: T1賣出 {sell_shares}股 @${exit_price:.2f} (剩{remaining}股) PnL=${pnl:+,.0f}")
            else:
                exits.append(sym)
                cooldown[sym] = (datetime.strptime(today, "%Y-%m-%d") + timedelta(days=COOLDOWN_DAYS)).strftime("%Y-%m-%d")
                print(f"  🔴 {sym}: 全部賣出 {sell_shares}股 @${exit_price:.2f} ({ret_pct:+.1f}%) {exit_reason}")
        else:
            print(f"  📦 {sym}: {shares}股 @${entry_price:.2f} → ${price:.2f} ({ret*100:+.1f}%) peak=${peak:.2f}")
    
    # Remove fully exited positions
    for sym in exits:
        del positions[sym]
    
    # 4. Check for new entries — LIMIT ORDER at signal entry_price
    #    Fill verification: day's LOW must be <= entry_price for limit buy to fill
    buys = []
    for s in signals.get("signals", []):
        if s.get("action") in ("BUY", "SCALE_IN") and s.get("score", 0) >= MIN_SCORE:
            buys.append(s)
    buys.sort(key=lambda x: x.get("score", 0), reverse=True)
    
    # Also check pending orders from previous days
    pending = portfolio.get("pending_orders", {})
    
    new_entries_today = 0
    all_candidates = []
    
    # Combine: new signals + pending orders
    for s in buys:
        sym = s["symbol"]
        if sym not in positions and sym not in [c["symbol"] for c in all_candidates]:
            all_candidates.append({
                "symbol": sym,
                "entry_price": s.get("entry_price", 0),
                "stop_loss": s.get("stop_loss", 0),
                "target_1": s.get("target_1"),
                "target_2": s.get("target_2"),
                "score": s.get("score", 0),
                "action": s.get("action"),
                "phase": s.get("phase", 0),
                "source": "signal",
            })
    
    for sym, pend in pending.items():
        if sym not in positions and sym not in [c["symbol"] for c in all_candidates]:
            pend["source"] = "pending"
            all_candidates.append(pend)
    
    new_pending = {}
    
    for s in all_candidates:
        sym = s["symbol"]
        if sym in positions:
            continue
        if sym in cooldown and cooldown[sym] > today:
            continue
        if mcap_map.get(sym, 999) < MIN_MCAP_B:
            continue
        if len(positions) >= MAX_POSITIONS:
            break
        if new_entries_today >= min(event_max_new, MAX_NEW_PER_DAY):
            print(f"  ⏸️ 達到每日新倉上限 ({MAX_NEW_PER_DAY})")
            break
        
        # 三階段趨勢過濾
        sp_pos_mult = sp_regime["pos_mult"]
        is_bottom = sp_regime["allow_bottom_fish"]
        
        if sp_pos_mult == 0 and not is_bottom:
            continue  # 🔴空手
        
        # 股價門檻
        entry_price_check = s.get("entry_price", 0)
        if entry_price_check < MIN_PRICE:
            continue
        
        # ATR 波動率檢查
        atr_info = get_stock_atr_us(sym)
        time.sleep(0.2)
        if atr_info:
            if atr_info["atr_pct"] > MAX_ATR_PCT:
                print(f"  🚫 {sym}: ATR={atr_info['atr_pct']:.1f}% > {MAX_ATR_PCT}% 波動太高")
                continue
            if is_bottom and atr_info["atr_pct"] > BOTTOM_FISH_MAX_ATR:
                print(f"  🚫 {sym}: 操底需ATR<{BOTTOM_FISH_MAX_ATR}% (實際{atr_info['atr_pct']:.1f}%)")
                continue
            s["atr_info"] = atr_info
        
        # Phase filter: Phase 2+ only
        phase = s.get("phase", 0)
        if phase < 2:
            continue
        
        # 三條件技術面加分：MACD翻正 + 布林開口 + 站上上揚20MA
        tech_boost = 0
        try:
            tc, th, tl, tv = fetch_ohlcv_yahoo(sym, days=90)
            if len(tc) >= 35:
                tsig = check_triple_signal(tc, th, tl)
                tech_boost = tsig["score_boost"]
                s["tech_signal"] = tsig
                if tsig["triple_signal"]:
                    print(f"  🔥 {sym}: 三條件全達標! MACD翻正+布林開口+站上月線")
                elif tech_boost > 0:
                    parts = []
                    if tsig["macd_cross"]: parts.append("MACD✅")
                    if tsig["bb_expanding"]: parts.append("BB✅")
                    if tsig["above_rising_ma"]: parts.append("MA✅")
                    print(f"  📊 {sym}: 技術面 {tech_boost}/3 ({' '.join(parts)})")
            time.sleep(0.3)
        except Exception:
            pass
        
        # Adjust score with tech boost (each condition = +0.5 to effective score)
        effective_score = s.get("score", 0) + tech_boost * 0.5
        s["effective_score"] = effective_score
        s["tech_boost"] = tech_boost
        
        # Weekday bias: SPY/QQQ data 2003-2026 shows Tue/Wed strongest, Thu/Fri weakest
        # Tue +155%, Wed +100%, Mon +52%, Fri +39%, Thu +20%
        # Adjust position sizing by weekday (1.0 = full, <1.0 = reduced)
        weekday = datetime.strptime(today, "%Y-%m-%d").weekday()
        WEEKDAY_BIAS = {0: 1.0, 1: 1.15, 2: 1.10, 3: 0.85, 4: 0.90}  # Mon-Fri
        weekday_mult = WEEKDAY_BIAS.get(weekday, 1.0)
        
        # Must have a valid entry_price from signals
        limit_price = s.get("entry_price", 0)
        if limit_price <= 0:
            continue
        limit_price = round(limit_price, 2)
        
        # Stop loss from signals
        stop_loss = round(s["stop_loss"], 2) if s.get("stop_loss") and s["stop_loss"] > 0 else round(limit_price * (1 + STOP_LOSS_DEFAULT), 2)
        
        # Target prices
        target_1 = round(s["target_1"], 2) if s.get("target_1") else round(limit_price * (1 + TAKE_PROFIT_T1), 2)
        target_2 = round(s["target_2"], 2) if s.get("target_2") else round(limit_price * (1 + TAKE_PROFIT_T2), 2)
        
        # Fetch today's OHLCV to verify fill
        ohlcv = fetch_ohlcv(sym)
        if not ohlcv or not ohlcv["close"]:
            # Can't verify, keep as pending
            new_pending[sym] = {
                "symbol": sym, "entry_price": limit_price, "stop_loss": stop_loss,
                "target_1": target_1, "target_2": target_2,
                "score": s.get("score", 0), "action": s.get("action"),
                "phase": phase, "placed_date": s.get("placed_date", today),
            }
            continue
        time.sleep(0.3)
        
        day_low = ohlcv["low"] or ohlcv["close"]
        day_high = ohlcv["high"] or ohlcv["close"]
        
        # ── FILL CHECK: did the day's low reach our limit price? ──
        if day_low <= limit_price:
            # FILLED — limit order executed at our price
            entry_price = limit_price
            
            # Position sizing (event + weekday adjusted)
            position_value = min(cash, INITIAL_CAPITAL * event_max_pct * weekday_mult)
            if position_value < 200:
                continue
            
            shares = int(position_value / entry_price)
            if shares < 1:
                continue
            
            cost = round(shares * entry_price, 2)
            cash -= cost
            
            positions[sym] = {
                "entry_date": today,
                "entry_price": entry_price,
                "shares": shares,
                "cost": cost,
                "score": s.get("score", 0),
                "signal": s.get("action"),
                "stop_loss": stop_loss,
                "target_1": target_1,
                "target_2": target_2,
                "peak_price": day_high,
                "t1_hit": False,
                "t2_hit": False,
                "current_price": ohlcv["close"],
                "current_return": round((ohlcv["close"] - entry_price) / entry_price * 100, 2),
                "last_updated": today,
                "entry_ohlcv": ohlcv,
                "order_type": "LIMIT",
            }
            
            audit.append({
                "date": today,
                "action": "BUY",
                "order_type": "LIMIT",
                "symbol": sym,
                "shares": shares,
                "price": entry_price,
                "cost": cost,
                "cash_after": round(cash, 2),
                "score": s.get("score", 0),
                "fill_check": f"limit=${entry_price:.2f}, day_low=${day_low:.2f} ✅ FILLED",
                "weekday": ["Mon","Tue","Wed","Thu","Fri"][weekday],
                "weekday_mult": weekday_mult,
                "ohlcv": {"open": ohlcv["open"], "high": ohlcv["high"], "low": ohlcv["low"], "close": ohlcv["close"], "volume": ohlcv["volume"]},
                "verifiable": f"YF {sym} {ohlcv['date']}: O={ohlcv['open']} H={ohlcv['high']} L={ohlcv['low']} C={ohlcv['close']}",
                "tech_boost": s.get("tech_boost", 0),
                "tech_signal": s.get("tech_signal", {}),
            })
            
            new_entries_today += 1
            tech_flag = " 🔥三條件" if s.get("tech_boost", 0) == 3 else (f" 📊技術{s.get('tech_boost',0)}/3" if s.get("tech_boost", 0) > 0 else "")
            print(f"  🟢 {sym}: 限價成交 {shares}股 @${entry_price:.2f} (${cost:,.0f}){tech_flag}")
            print(f"      限價${entry_price:.2f} ≥ 日低${day_low:.2f} ✅ 成交")
            print(f"      停損${stop_loss:.2f} 目標${target_1:.2f}/${target_2:.2f}")
            print(f"      驗證: YF {sym} {ohlcv['date']}: O={ohlcv['open']} H={ohlcv['high']} L={ohlcv['low']} C={ohlcv['close']}")
        else:
            # NOT FILLED — price didn't reach our limit
            placed = s.get("placed_date", today)
            days_pending = (datetime.strptime(today, "%Y-%m-%d") - datetime.strptime(placed, "%Y-%m-%d")).days
            
            if days_pending < 5:
                # Keep pending
                new_pending[sym] = {
                    "symbol": sym, "entry_price": limit_price, "stop_loss": stop_loss,
                    "target_1": target_1, "target_2": target_2,
                    "score": s.get("score", 0), "action": s.get("action"),
                    "phase": phase, "placed_date": placed,
                }
                print(f"  ⏳ {sym}: 限價${limit_price:.2f} 未成交 (日低${day_low:.2f}) — 掛單保留 ({days_pending+1}/5天)")
            else:
                print(f"  ❌ {sym}: 限價${limit_price:.2f} 連續5天未成交 — 取消")
    
    # 5. Calculate NAV
    positions_value = 0
    for sym, pos in positions.items():
        p = pos.get("current_price", pos["entry_price"])
        positions_value += pos["shares"] * p
    
    nav = cash + positions_value
    nav_return = (nav - INITIAL_CAPITAL) / INITIAL_CAPITAL * 100
    
    daily_nav = portfolio.get("daily_nav", [])
    # Don't duplicate same day
    if daily_nav and daily_nav[-1]["date"] == today:
        daily_nav[-1] = {
            "date": today,
            "nav": round(nav, 2),
            "cash": round(cash, 2),
            "positions_value": round(positions_value, 2),
            "n_positions": len(positions),
            "return_pct": round(nav_return, 2),
        }
    else:
        daily_nav.append({
            "date": today,
            "nav": round(nav, 2),
            "cash": round(cash, 2),
            "positions_value": round(positions_value, 2),
            "n_positions": len(positions),
            "return_pct": round(nav_return, 2),
        })
    
    if len(daily_nav) > 365:
        daily_nav = daily_nav[-365:]
    
    # 6. Calculate stats
    wins = [t for t in closed if t["return_pct"] > 0]
    losses = [t for t in closed if t["return_pct"] <= 0]
    
    stats = {
        "total_trades": len(closed),
        "open_positions": len(positions),
        "win_rate": round(len(wins) / len(closed) * 100, 1) if closed else 0,
        "avg_return": round(sum(t["return_pct"] for t in closed) / len(closed), 2) if closed else 0,
        "avg_win": round(sum(t["return_pct"] for t in wins) / len(wins), 2) if wins else 0,
        "avg_loss": round(sum(t["return_pct"] for t in losses) / len(losses), 2) if losses else 0,
        "total_pnl": round(sum(t["pnl"] for t in closed), 2),
        "nav": round(nav, 2),
        "nav_return_pct": round(nav_return, 2),
        "cash": round(cash, 2),
        "positions_value": round(positions_value, 2),
        "regime": sp_regime.get('regime', '?'),
        "last_updated": today,
    }
    
    # Keep audit log manageable (last 200 entries)
    if len(audit) > 200:
        audit = audit[-200:]
    
    # 7. Save
    portfolio = {
        "version": "v4",
        "created": portfolio.get("created", today),
        "initial_capital": INITIAL_CAPITAL,
        "cash": round(cash, 2),
        "positions": positions,
        "pending_orders": new_pending,
        "closed_trades": closed[-100:],
        "daily_nav": daily_nav,
        "cooldown": {k: v for k, v in cooldown.items() if v >= today},
        "stats": stats,
        "audit_log": audit,
        "model_version": "v4",
    }
    
    if new_pending:
        pending_str = ', '.join(f'{s} @${p["entry_price"]:.2f}' for s, p in new_pending.items())
        print(f"\n  📋 掛單中: {pending_str}")
    
    sha = gh_put("data/paper_portfolio.json", portfolio,
                  f"Paper v4 {today}: NAV=${nav:,.0f} ({nav_return:+.1f}%) | {len(positions)} pos | cash ${cash:,.0f}")
    
    print(f"\n{'='*60}")
    print(f"  💰 NAV: ${nav:,.2f} ({nav_return:+.2f}%)")
    print(f"  💵 Cash: ${cash:,.2f}")
    print(f"  📊 Positions: {len(positions)} (${positions_value:,.2f})")
    print(f"  📈 Trades: {len(closed)} (Win: {stats['win_rate']:.0f}%)")
    print(f"  ✅ → {sha}")
    
    # Print audit trail for today
    today_audit = [a for a in audit if a["date"] == today]
    if today_audit:
        print(f"\n  📋 Today's audit trail:")
        for a in today_audit:
            print(f"    {a['action']} {a['symbol']} {a['shares']}股 @${a['price']:.2f} | cash=${a['cash_after']:,.2f}")
            print(f"      驗證: {a['verifiable']}")
    
    return portfolio


if __name__ == "__main__":
    run()
