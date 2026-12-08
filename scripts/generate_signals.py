#!/usr/bin/env python3
"""
StockIQ Trading Signal Generator v3
Generates actionable buy/sell/hold signals with market regime awareness.

Signal Logic:
  1. Market Regime Filter (SPY vs 20MA/50MA + VIX)
  2. Accumulation Score + Phase
  3. Alpha Framework (narrative, valuation, positioning)
  4. Stop-loss & target tracking
  
Output: data/signals.json → displayed on website
"""
import os, sys, json, base64, urllib.request
from datetime import datetime, timedelta, timezone
from collections import defaultdict

sys.path.insert(0, os.path.dirname(__file__))

GH_TOKEN = os.environ.get("GH_TOKEN", "")
REPO = "smartlife-calendar/AI-Investment-HQ"
GH_HEADERS = {"Authorization": f"token {GH_TOKEN}", "Accept": "application/vnd.github.v3+json"}
API = f"https://api.github.com/repos/{REPO}"
TW_TZ = timezone(timedelta(hours=8))


def gh_get_json(path):
    try:
        url = f"{API}/contents/{path}?ref=gh-pages"
        req = urllib.request.Request(url, headers=GH_HEADERS)
        d = json.loads(urllib.request.urlopen(req, timeout=15).read())
        return json.loads(base64.b64decode(d["content"]).decode())
    except:
        return None


def gh_put_json(path, data, msg):
    content = json.dumps(data, ensure_ascii=False)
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


def get_market_regime():
    """Determine market regime from SPY technicals."""
    import yfinance as yf
    
    spy = yf.download("SPY", period="90d", progress=False)
    closes = spy['Close'].dropna()
    
    latest = closes.iloc[-1].item()
    ma20 = closes.rolling(20).mean().iloc[-1].item()
    ma50 = closes.rolling(50).mean().iloc[-1].item()
    
    # 5-day momentum
    mom_5d = (latest / closes.iloc[-6].item() - 1) * 100 if len(closes) > 5 else 0
    
    # VIX
    vix_val = 20.0
    try:
        vix = yf.download("^VIX", period="5d", progress=False)
        vix_val = vix['Close'].iloc[-1].item()
    except:
        pass
    
    # Regime classification
    if latest > ma20 and latest > ma50 and ma20 > ma50:
        regime = "STRONG_BULL"
        position_size = 1.0
        new_entries = True
    elif latest > ma20 and latest > ma50:
        regime = "BULL"
        position_size = 0.8
        new_entries = True
    elif latest > ma50:
        regime = "NEUTRAL"
        position_size = 0.5
        new_entries = True  # but selective
    elif latest > ma50 * 0.97:  # within 3% of 50MA
        regime = "CAUTION"
        position_size = 0.3
        new_entries = True  # graduated: allow but high threshold (buy_score >= 70)
    else:
        regime = "BEAR"
        position_size = 0.0
        new_entries = False
    
    # VIX override
    if vix_val > 30:
        position_size = min(position_size, 0.2)
        new_entries = False
    elif vix_val > 25:
        position_size = min(position_size, 0.5)
    
    return {
        "spy_price": round(latest, 2),
        "spy_ma20": round(ma20, 2),
        "spy_ma50": round(ma50, 2),
        "spy_above_ma20": latest > ma20,
        "spy_above_ma50": latest > ma50,
        "spy_mom_5d": round(mom_5d, 2),
        "vix": round(vix_val, 1),
        "regime": regime,
        "regime_zh": {
            "STRONG_BULL": "🟢 強勢多頭",
            "BULL": "🟢 多頭",
            "NEUTRAL": "🟡 中性",
            "CAUTION": "🟠 警戒",
            "BEAR": "🔴 防守",
        }.get(regime, regime),
        "position_size": position_size,
        "allow_new_entries": new_entries,
        "action_note": {
            "STRONG_BULL": "積極做多，加碼強勢股",
            "BULL": "正常做多，跟隨趨勢",
            "NEUTRAL": "精選個股，控制倉位",
            "CAUTION": "停止新建倉，持倉設停損",
            "BEAR": "全面防守，現金為王，等待反轉",
        }.get(regime, ""),
    }


def _build_peer_rankings(alpha_stocks, earnings_data):
    """Build peer comparison rankings by industry + thematic groups."""
    # Merge data: earnings_data is the primary source for ROE/industry/PB
    # alpha_stocks may not have these fields until next full data run
    all_syms = set(list(alpha_stocks.keys()) + list(earnings_data.keys()))
    
    # Group stocks by industry
    industry_peers = {}
    for sym in all_syms:
        er = earnings_data.get(sym, {})
        al = alpha_stocks.get(sym, {})
        ind = er.get("industry") or al.get("industry", "")
        if not ind: continue
        if ind not in industry_peers:
            industry_peers[ind] = []
        industry_peers[ind].append({
            "sym": sym,
            "roe": er.get("roe") or al.get("roe"),
            "fwd_pe": er.get("fwd_pe") or al.get("fwd_pe"),
            "pb": er.get("pb") or al.get("pb"),
            "rev_growth": er.get("rev_growth"),
            "gross_margin": er.get("gross_margin"),
        })
    
    # Thematic groups (cross-industry)
    THEMATIC = {
        "AI基礎設施": ["NVDA","AVGO","MRVL","ANET","CIEN","LITE","COHR","AAOI","SMCI"],
        "AI軟體": ["PLTR","SNOW","DDOG","CRM","MSFT","GOOGL","META","SOUN","BBAI"],
        "電動車": ["TSLA","RIVN","NIO","LCID","JOBY","ACHR"],
        "網路安全": ["CRWD","PANW","ZS","FTNT","S","OKTA","TENB","QLYS"],
        "量子運算": ["IONQ","RGTI","QUBT","QBTS","ARQQ"],
    }
    
    rankings = {}  # sym -> {industry_rank, industry_total, thematic, peer_value_rank}
    
    for ind, peers in industry_peers.items():
        if len(peers) < 3:
            continue
        
        # Ensure all peers are in rankings (even without ROE/PB)
        for p in peers:
            if p["sym"] not in rankings:
                rankings[p["sym"]] = {}
            rankings[p["sym"]]["industry"] = ind
        
        # Rank by ROE efficiency (ROE/PB)
        valid = [p for p in peers if p.get("roe") and p.get("pb") and p["pb"] > 0 and p["roe"] > 0]
        valid.sort(key=lambda x: -(x["roe"] / x["pb"]))
        for rank, p in enumerate(valid, 1):
            rankings[p["sym"]]["industry_rank"] = rank
            rankings[p["sym"]]["industry_total"] = len(valid)
            rankings[p["sym"]]["roe_eff"] = round(p["roe"] / p["pb"], 2)
        
        # Industry trend: average revenue growth
        growths = [p["rev_growth"] for p in peers if p.get("rev_growth") is not None]
        if growths:
            avg_growth = sum(growths) / len(growths)
            positive_pct = sum(1 for g in growths if g > 0) / len(growths)
            if avg_growth > 30 and positive_pct > 0.7:
                trend = "strong_growth"
            elif avg_growth > 15 and positive_pct > 0.5:
                trend = "growth"
            elif avg_growth > 0:
                trend = "moderate"
            else:
                trend = "stagnant"
            for p in peers:
                rankings[p["sym"]]["industry_trend"] = trend
                rankings[p["sym"]]["industry_avg_growth"] = round(avg_growth, 1)
    
    # Thematic rankings
    for theme, syms in THEMATIC.items():
        for sym in syms:
            if sym in rankings:
                rankings[sym]["thematic"] = theme
    
    return rankings


def _load_seasonality():
    """Load pre-computed seasonality + ATR data."""
    try:
        path = os.path.join(os.path.dirname(__file__), "seasonality_cache.json")
        with open(path) as f:
            return json.load(f).get("stocks", {})
    except:
        return {}


def _get_current_quarter():
    """Return current calendar quarter (1-4)."""
    return (datetime.now(TW_TZ).month - 1) // 3 + 1


def _calc_atr_stop(sym, seasonality_data):
    """Calculate ATR-based stop-loss percentage.
    
    Strategy: 
    - daily_vol > 2.5%: use ATR×2 (high volatility needs room)
    - daily_vol <= 2.5%: use fixed -5% (low vol, -5% is meaningful)
    - Floor: -5%, Cap: -20% (never risk more than 20%)
    """
    sdata = seasonality_data.get(sym, {})
    atr_pct = sdata.get("atr_stop_pct", 5.0)
    daily_vol = sdata.get("daily_vol", 1.5)
    
    if daily_vol > 2.5:
        # High volatility: use ATR-based stop
        stop_pct = max(5.0, min(atr_pct, 20.0))  # floor 5%, cap 20%
    else:
        # Low volatility: fixed -5% is fine
        stop_pct = 5.0
    
    return round(stop_pct, 1)


def generate_signals(market, accumulation, alpha_data, macro_risk=None):
    """Generate actionable signals for each stock."""
    signals = []
    
    acc_stocks = {s["symbol"]: s for s in (accumulation.get("stocks") or [])}
    acc_bears = {s["symbol"]: s for s in (accumulation.get("bearish") or [])}
    alpha_stocks = alpha_data.get("stocks", {}) if alpha_data else {}
    
    # Load seasonality + ATR data
    seasonality_data = _load_seasonality()
    current_q = _get_current_quarter()
    
    # Sector momentum (20d lookback, monthly rebalance)
    # Backtest: top2 sectors → +53.2% vs SPY +34.6% (2yr alpha +18.6%)
    sector_momentum = None
    try:
        from sector_momentum import compute_sector_momentum, get_stock_sector_score, SECTOR_ETFS
        sector_momentum = compute_sector_momentum()
        top_secs = [SECTOR_ETFS.get(s, s) for s in sector_momentum.get("top_sectors", [])]
        print(f"  📊 板塊動量: {sector_momentum.get('regime_zh','?')} | Top: {', '.join(top_secs)}")
    except Exception as e:
        print(f"  ⚠️ 板塊動量載入失敗: {e}")
        get_stock_sector_score = None
    
    # Macro risk overlay
    macro_score = 0
    regional_exposed = {}  # sym → [alert details]
    if macro_risk:
        macro_score = macro_risk.get("total_score", 0)
        for alert in macro_risk.get("regional_alerts", []):
            for sym in alert.get("exposed_stocks", []):
                if sym not in regional_exposed:
                    regional_exposed[sym] = []
                regional_exposed[sym].append(alert)
    
    # Load earnings data for peer comparison
    earnings_data = {}
    try:
        resp = urllib.request.urlopen(urllib.request.Request(
            f"{API}/contents/data/earnings_roe.json?ref=gh-pages",
            headers=GH_HEADERS), timeout=10)
        import base64
        d = json.loads(resp.read())
        earnings_data = json.loads(base64.b64decode(d["content"]).decode()).get("stocks", {})
    except:
        pass
    
    # Build peer rankings
    peer_rankings = _build_peer_rankings(alpha_stocks, earnings_data)
    
    # Load previous signals for stop-loss tracking
    prev_signals = gh_get_json("data/signals.json")
    prev_positions = {}
    if prev_signals:
        for s in prev_signals.get("signals", []):
            if s.get("action") in ("BUY", "HOLD", "SCALE_IN"):
                prev_positions[s["symbol"]] = s
    
    # Process ALL tracked stocks (not just those with signals)
    scan_list = accumulation.get("scan_list", [])
    all_symbols = set(list(acc_stocks.keys()) + list(acc_bears.keys()) + scan_list + list(alpha_stocks.keys()))
    
    for sym in sorted(all_symbols):
        acc = acc_stocks.get(sym) or acc_bears.get(sym) or {}
        alpha = alpha_stocks.get(sym, {})
        
        score = acc.get("score", 0)
        phase = acc.get("phase", 0)
        direction = acc.get("direction", "")
        change_1m = acc.get("change_1m", 0) or 0
        change_1d = acc.get("change_1d", 0) or 0
        price = acc.get("price", 0)
        
        # Alpha data
        cls = alpha.get("classification", "")
        narrative = (alpha.get("narrative") or {}).get("verdict", "")
        alpha_info = alpha.get("alpha", {})
        val = alpha.get("valuation", {})
        positioning = (alpha.get("positioning") or {}).get("verdict", "")
        
        fwd_pe = alpha_info.get("forward_pe", 0)
        composite_upside = val.get("composite_upside", 0)
        target_mean = val.get("analyst", 0) or alpha_info.get("target_mean", 0)
        pe_signal = alpha_info.get("pe_signal")
        er = alpha.get("expected_return", 0) or 0
        
        # ══════════════════════════════════════
        # Signal Logic
        # ══════════════════════════════════════
        
        action = None
        confidence = 0  # 0-100
        reasons = []
        risk_notes = []
        entry_price = None
        stop_loss = None
        target_price = None
        t1_price = None
        t2_price = None
        trailing_stop = None
        peak = price
        
        # Apply regional risk to ALL stocks (not just buy candidates)
        if sym in regional_exposed:
            for alert in regional_exposed[sym]:
                risk_notes.append(f"{alert['region']}風險({alert['etf']} {alert['change']:+.0f}%)")
        
        # ── SELL / EXIT signals ──
        if direction == "bearish" and score >= 7:
            action = "SELL"
            confidence = min(40 + score * 5, 80)
            reasons.append(f"空頭吸籌 score={score}")
            if narrative == "broken":
                confidence += 10
                reasons.append("基本面崩壞")
            if composite_upside and composite_upside < -20:
                confidence += 5
                reasons.append(f"高估 {composite_upside:.0f}%")
        
        elif direction == "bullish" and cls == "type1_exit":
            action = "SELL"
            confidence = 60
            reasons.append("Alpha框架判定出場")
            if narrative == "broken":
                reasons.append("基本面崩壞")
        
        # ── Check stop-loss for existing positions ──
        elif sym in prev_positions:
            prev = prev_positions[sym]
            prev_entry = prev.get("entry_price", price)
            prev_peak = prev.get("peak", prev_entry)
            if prev_entry and price:
                ret = (price / prev_entry - 1) * 100
                peak = max(prev_peak or prev_entry, price)
                ret_from_peak = (price / peak - 1) * 100 if peak else 0
                
                t1_price = round(prev_entry * 1.15, 2)
                t2_price = round(prev_entry * 1.25, 2)
                
                # ATR-based stop loss (hybrid: high vol uses ATR, low vol uses -5%)
                stop_pct = _calc_atr_stop(sym, seasonality_data)
                stop_loss_price = round(prev_entry * (1 - stop_pct / 100), 2)
                
                if ret <= -stop_pct:
                    action = "STOP_LOSS"
                    confidence = 90
                    reasons.append(f"觸發停損 ({ret:+.1f}% from entry ${prev_entry:.1f})")
                    if stop_pct != 5.0:
                        reasons.append(f"ATR動態停損 -{stop_pct:.0f}%")
                # Past T2: trailing stop -20% from peak
                elif price >= t2_price or (prev_peak and prev_peak >= t2_price):
                    trailing_stop = round(peak * 0.80, 2)
                    if price <= trailing_stop:
                        action = "TAKE_PROFIT"
                        confidence = 85
                        reasons.append(f"T2追蹤停利 ({ret:+.1f}%, 高點回落{ret_from_peak:+.1f}%)")
                        reasons.append(f"峰值${peak:.1f} → 停利${trailing_stop:.1f}")
                    else:
                        action = "HOLD"
                        confidence = 60
                        reasons.append(f"持倉中 ({ret:+.1f}%), 已過T2")
                        reasons.append(f"峰值${peak:.1f}, 追蹤停利${trailing_stop:.1f}")
                        stop_loss = trailing_stop
                        target_price = None  # let it run
                # T1 level: sell half
                elif ret >= 15:
                    action = "TAKE_PROFIT"
                    confidence = 70
                    reasons.append(f"達T1停利 ({ret:+.1f}%)")
                    risk_notes.append("賣出一半，剩餘持有至T2(+25%)")
                    trailing_stop = round(peak * 0.80, 2) if peak >= t2_price else None
                else:
                    # Check if Alpha says reduce/exit — override HOLD
                    if cls == "type1_exit":
                        action = "SELL"
                        confidence = 70
                        reasons.append(f"持倉中 ({ret:+.1f}%)，但Alpha建議出場")
                        if narrative == "broken":
                            reasons.append("基本面崩壞")
                        stop_loss = stop_loss_price
                    elif cls == "type2_reduce":
                        action = "REDUCE"
                        confidence = 55
                        reasons.append(f"持倉中 ({ret:+.1f}%)，Alpha建議減碼")
                        if composite_upside and composite_upside < -15:
                            reasons.append(f"高估{composite_upside:.0f}%")
                        if narrative == "weakening":
                            reasons.append("基本面轉弱")
                        stop_loss = stop_loss_price
                        risk_notes.append("建議減倉至半倉或以下")
                    else:
                        action = "HOLD"
                        confidence = 50
                        reasons.append(f"持倉中 ({ret:+.1f}%)")
                        stop_loss = stop_loss_price
                        target_price = t1_price
        
        # ── BUY signals ──
        elif direction == "bullish" and score >= 7:
            # ⚠️ Classification gate: Alpha framework overrides accumulation
            # type2_reduce or type1_exit should NEVER trigger BUY/SCALE_IN
            if cls in ("type1_exit",):
                action = "AVOID"
                confidence = 40
                reasons.append(f"吸籌 score={score}，但Alpha框架判定出場")
                risk_notes.append("⚠️ 吸籌與基本面矛盾 — 以基本面為準")
            elif cls == "type2_reduce":
                action = "MONITOR"
                confidence = 35
                reasons.append(f"吸籌 score={score}，但Alpha框架建議減碼")
                risk_notes.append("⚠️ 機構可能在做短線或對沖，不建議跟進")
                if composite_upside and composite_upside < -15:
                    risk_notes.append(f"高估{composite_upside:.0f}%")
                if narrative == "weakening":
                    risk_notes.append("基本面轉弱中")
            elif not market.get("allow_new_entries"):
                action = "WAIT"
                confidence = 40
                reasons.append(f"吸籌 score={score}，但大盤{market.get('regime_zh','弱勢')}，暫不進場")
                risk_notes.append("等 SPY 站回20日均線再考慮")
            else:
                # Score the opportunity
                buy_score = 0
                
                # Accumulation quality
                if score >= 8: buy_score += 30
                elif score >= 7: buy_score += 20
                
                if phase >= 3: buy_score += 15
                elif phase >= 2: buy_score += 10
                
                # Narrative
                if narrative == "intact": buy_score += 15
                elif narrative == "weakening": buy_score -= 5
                elif narrative == "broken": buy_score -= 20
                
                # Valuation
                if composite_upside and composite_upside > 10: buy_score += 15
                elif composite_upside and composite_upside > 0: buy_score += 5
                elif composite_upside and composite_upside < -15: buy_score -= 15
                
                # Positioning
                if positioning == "accumulating": buy_score += 10
                elif positioning == "hedged": buy_score -= 5
                elif positioning == "distributing": buy_score -= 15
                
                # Expected return
                if er > 5: buy_score += 10
                elif er > 0: buy_score += 5
                elif er < -5: buy_score -= 10
                
                # ROE quality filter — using ROE/PB efficiency ratio
                # ROE/PB auto-normalizes across industries:
                # High ROE/PB = market underpricing the ROE → undervalued
                # Low ROE/PB = market overpricing the ROE → overvalued
                # This avoids the sector/industry median problem entirely
                roe = alpha_info.get("roe")
                pb = alpha_info.get("pb")
                
                if roe is not None and pb and pb > 0 and roe > 0:
                    roe_eff = roe / pb  # ROE efficiency
                    if roe_eff > 5:  # 🔥 Market severely underpricing ROE
                        buy_score += 12
                        reasons.append(f"ROE效率={roe_eff:.1f}（ROE={roe:.0f}% P/B={pb:.1f}）🔥低估")
                    elif roe_eff > 3:
                        buy_score += 8
                        reasons.append(f"ROE效率={roe_eff:.1f}（ROE={roe:.0f}%）")
                    elif roe_eff > 1.5:
                        buy_score += 3
                    elif roe_eff < 0.5:
                        buy_score -= 8
                        risk_notes.append(f"ROE效率={roe_eff:.2f}（ROE={roe:.0f}% P/B={pb:.0f}x 偏貴）")
                    elif roe_eff < 1:
                        buy_score -= 3
                elif roe is not None and roe < 0:
                    buy_score -= 10
                    risk_notes.append(f"ROE={roe:.0f}%（虧損）")
                
                # Pricing power: gross margin trend from earnings data
                er_info = earnings_data.get(sym, {})
                gm = er_info.get("gross_margin")
                rev_g = er_info.get("rev_growth")
                if gm and rev_g:
                    # High margin + high growth = pricing power
                    if gm > 60 and rev_g > 20:
                        buy_score += 8
                        reasons.append(f"定價權強（毛利{gm:.0f}%+成長{rev_g:+.0f}%）")
                    elif gm > 50 and rev_g > 15:
                        buy_score += 4
                    # Low margin + high growth = competing on price (risky)
                    elif gm < 20 and rev_g > 30:
                        risk_notes.append(f"毛利僅{gm:.0f}%（以價搶量）")
                
                # ── Financial Health ──
                fcf = alpha_info.get("fcf")
                ocf = alpha_info.get("ocf")
                de = alpha_info.get("debt_equity")
                cr = alpha_info.get("current_ratio")
                net_cash = alpha_info.get("net_cash_b")
                
                # Free cash flow: most reliable profitability indicator
                if fcf is not None:
                    if fcf > 0:
                        # FCF yield = FCF / Market Cap
                        mcap_b = (price * (alpha_info.get("inst_pct", 50) / 100 * 100)) if price else None  # rough
                        if fcf > 5:  # >$5B FCF = cash machine
                            buy_score += 5
                        elif fcf > 1:
                            buy_score += 2
                    elif fcf < -1:
                        buy_score -= 5
                        risk_notes.append(f"FCF=${fcf:.1f}B（燒錢中）")
                
                # Debt risk
                if de is not None:
                    if de > 200:  # Debt > 2x equity
                        buy_score -= 5
                        risk_notes.append(f"負債權益比{de:.0f}%（高槓桿）")
                    elif de > 100:
                        buy_score -= 2
                
                # Liquidity crisis risk
                if cr is not None and cr < 1.0:
                    buy_score -= 5
                    risk_notes.append(f"流動比{cr:.1f}（短期償債風險）")
                
                # Net cash position
                if net_cash is not None and net_cash > 10:
                    buy_score += 3
                    reasons.append(f"淨現金${net_cash:.0f}B")
                
                # ── Insider/Institutional signals ──
                insider = alpha_info.get("insider_pct")
                inst = alpha_info.get("inst_pct")
                short_pct = alpha_info.get("short_pct")
                
                if insider and insider > 10:
                    buy_score += 3  # High insider ownership = aligned interests
                
                if short_pct and short_pct > 15:
                    risk_notes.append(f"空頭{short_pct:.0f}%（高空頭壓力）")
                    buy_score -= 3
                
                # Beta: position sizing hint
                beta = alpha_info.get("beta")
                if beta and beta > 2.5:
                    risk_notes.append(f"Beta={beta:.1f}（高波動）")
                
                # Momentum (don't chase)
                if change_1m and change_1m > 20:
                    buy_score -= 10
                    risk_notes.append(f"1月已漲{change_1m:.0f}%，追高風險")
                elif change_1m and -5 < change_1m < 5:
                    buy_score += 5  # Pullback entry is better
                
                # ── Seasonality ──
                season = seasonality_data.get(sym, {})
                if season.get("has_pattern"):
                    q_key = str(current_q)
                    q_avg = season["avg"].get(q_key, 0)
                    q_win = season["win"].get(q_key, 50)
                    
                    # Boost if current quarter is historically strong
                    if q_avg > 15 and q_win >= 70:
                        buy_score += 8
                        reasons.append(f"🗓️ Q{current_q}季節性強勢（歷史+{q_avg:.0f}% 勝率{q_win}%）")
                    elif q_avg > 10 and q_win >= 60:
                        buy_score += 5
                        reasons.append(f"🗓️ Q{current_q}季節性偏多（+{q_avg:.0f}%）")
                    # Penalize if current quarter is historically weak
                    elif q_avg < -8 and q_win <= 35:
                        buy_score -= 8
                        risk_notes.append(f"🗓️ Q{current_q}季節性弱勢（歷史{q_avg:.0f}% 勝率{q_win}%）")
                    elif q_avg < -5 and q_win <= 40:
                        buy_score -= 5
                        risk_notes.append(f"🗓️ Q{current_q}季節性偏弱（{q_avg:.0f}%）")
                
                # ── Options Flow ──
                positioning = alpha.get("positioning", {})
                pc_vol = positioning.get("pc_ratio_vol")
                pc_oi = positioning.get("pc_ratio_oi")
                iv_skew_val = positioning.get("iv_skew")
                max_pain_val = positioning.get("max_pain")
                opt_dte = positioning.get("options_dte")
                
                if pc_oi is not None:
                    if pc_oi > 1.5:
                        buy_score -= 5
                        risk_notes.append(f"🔻 Put/Call OI={pc_oi:.1f}（避險情緒重）")
                    elif pc_oi > 1.2:
                        buy_score -= 2
                        risk_notes.append(f"Put/Call OI={pc_oi:.1f}（偏空）")
                    elif pc_oi < 0.4:
                        risk_notes.append(f"⚠️ Put/Call OI={pc_oi:.1f}（過度樂觀）")
                        buy_score -= 3  # Contrarian: too bullish is dangerous
                    elif pc_oi < 0.7:
                        buy_score += 3  # Healthy bullish
                
                if iv_skew_val is not None:
                    if iv_skew_val > 5:
                        buy_score -= 5
                        risk_notes.append(f"🔻 IV Skew={iv_skew_val:+.1f}（Put遠貴於Call，恐慌避險）")
                    elif iv_skew_val > 3:
                        buy_score -= 2
                    elif iv_skew_val < -3:
                        buy_score += 3
                        reasons.append(f"📈 IV Skew={iv_skew_val:+.1f}（Call偏貴，看漲情緒）")
                
                # Max Pain proximity warning (options expiry week)
                if max_pain_val and price and opt_dte is not None and opt_dte <= 5:
                    mp_dist = (price / max_pain_val - 1) * 100
                    if abs(mp_dist) < 3:
                        risk_notes.append(f"📌 選擇權到期週 Max Pain=${max_pain_val:.0f}（距{mp_dist:+.1f}%）")
                    elif mp_dist > 10:
                        risk_notes.append(f"⚠️ 價格遠高於Max Pain ${max_pain_val:.0f}（+{mp_dist:.0f}%），到期週回調壓力")
                        buy_score -= 3
                
                # ── Macro Risk Overlay ──
                if macro_score <= -6:
                    buy_score -= 15
                    risk_notes.append("總經高風險環境")
                elif macro_score <= -3:
                    buy_score -= 8
                    risk_notes.append("總經警戒")
                elif macro_score >= 3:
                    buy_score += 5
                
                # Regional risk exposure
                if sym in regional_exposed:
                    for alert in regional_exposed[sym]:
                        buy_score -= 5
                        risk_notes.append(f"{alert['region']}風險({alert['etf']} {alert['change']:+.0f}%)")
                
                # High beta penalty in risky macro
                if macro_score < -3 and alpha_info.get("beta") and alpha_info["beta"] > 1.5:
                    buy_score -= 5
                    risk_notes.append(f"高Beta({alpha_info['beta']:.1f})×總經風險")
                
                # ── Sector Momentum (backtest alpha +18.6% over 2 years) ──
                if sector_momentum and get_stock_sector_score:
                    try:
                        sect_adj, sect_reason = get_stock_sector_score(sym, sector_momentum)
                        if sect_adj != 0:
                            # Scale: +3 max from sector = +15 buy_score
                            buy_score += sect_adj * 5
                            if sect_reason:
                                if sect_adj > 0:
                                    reasons.append(sect_reason)
                                else:
                                    risk_notes.append(sect_reason)
                    except:
                        pass
                
                confidence = max(min(buy_score, 95), 10)
                
                # Graduated regime threshold (v3 backtest: score7=-1.6%, score8+=+2.0%)
                # Raised default from 50→60 to filter out weak 7-score signals
                regime_name = market.get("regime", "NEUTRAL")
                buy_min = 60  # default: needs score8+ OR score7 with strong fundamentals
                if regime_name == "CAUTION":
                    buy_min = 75  # only highest-conviction in CAUTION
                elif regime_name == "BEAR":
                    buy_min = 85  # almost nothing passes in BEAR
                elif regime_name == "STRONG_BULL":
                    buy_min = 55  # relax slightly in strong bull
                elif regime_name == "BULL":
                    buy_min = 58  # slight relaxation
                
                if buy_score >= buy_min:
                    action = "BUY"
                    reasons.append(f"強力買入 — score={score} P{phase}")
                    if narrative == "intact": reasons.append("基本面完好")
                    if composite_upside and composite_upside > 0: reasons.append(f"低估{composite_upside:+.0f}%")
                    if positioning == "accumulating": reasons.append("機構吸籌")
                elif buy_score >= 30:
                    action = "SCALE_IN"
                    reasons.append(f"分批進場 — score={score} P{phase}")
                    if narrative == "weakening": reasons.append("⚠️ 基本面轉弱")
                    if composite_upside and composite_upside < 0: reasons.append(f"估值偏高{composite_upside:.0f}%")
                else:
                    action = "WATCH"
                    reasons.append(f"觀望 — 量能OK但品質不足")
                    if narrative in ("weakening", "broken"): reasons.append(f"基本面{narrative}")
                    if composite_upside and composite_upside < -15: reasons.append(f"嚴重高估{composite_upside:.0f}%")
                
                # Set levels — OPTIMIZED based on backtest
                # Pullback entry (-2%) is the #1 optimization: 75% win rate vs 67%
                if action in ("BUY", "SCALE_IN"):
                    entry_price = round(price * 0.98, 2)  # Limit buy 2% below (pullback entry)
                    
                    # ATR-based stop (hybrid: high vol → ATR, low vol → fixed -5%)
                    stop_pct = _calc_atr_stop(sym, seasonality_data)
                    stop_loss = round(entry_price * (1 - stop_pct / 100), 2)
                    
                    t1_price = round(entry_price * 1.15, 2)  # +15% T1: sell half
                    t2_price = round(entry_price * 1.25, 2)  # +25% T2: switch to -20% trailing
                    if target_mean and target_mean > price:
                        target_price = round(target_mean, 2)
                    else:
                        target_price = t1_price
                    
                    # Dynamic trailing stop: after T2, use peak * 0.80
                    peak = price
                    trailing_stop = round(peak * 0.80, 2) if price >= t2_price else None
                    
                    # Risk/reward note
                    if stop_loss and target_price and entry_price:
                        risk = abs(entry_price - stop_loss)
                        reward = abs(target_price - entry_price)
                        rr = reward / risk if risk > 0 else 0
                        risk_notes.append(f"風險報酬比 1:{rr:.1f}")
                        if stop_pct != 5.0:
                            risk_notes.append(f"ATR停損 -{stop_pct:.0f}%（日波動{seasonality_data.get(sym,{}).get('daily_vol',0):.1f}%）")
        
        # ── Low score or no accumulation signal ──
        elif direction == "bullish" and score < 7 and score > 0:
            action = "MONITOR"
            confidence = 20
            reasons.append(f"吸籌初期 score={score}")
            if narrative == "intact":
                reasons.append("基本面良好")
            if composite_upside and composite_upside > 10:
                reasons.append(f"低估{composite_upside:+.0f}%")
        
        # ── No accumulation signal at all ──
        if not action and alpha:
            # Give a status based purely on alpha framework
            if cls == "type4_accumulate":
                action = "WATCH"
                confidence = 35
                reasons.append("Alpha框架建議吸納")
                if composite_upside and composite_upside > 10:
                    reasons.append(f"低估{composite_upside:+.0f}%")
            elif cls == "type3_hold":
                action = "NEUTRAL"
                confidence = 30
                reasons.append("Alpha框架建議持有")
            elif cls == "type2_reduce":
                action = "REDUCE"
                confidence = 30
                reasons.append("Alpha框架建議減碼")
                # Still provide stop-loss in case user holds this stock
                if price:
                    stop_pct = _calc_atr_stop(sym, seasonality_data)
                    stop_loss = round(price * (1 - stop_pct / 100), 2)
                    risk_notes.append(f"若持有，停損${stop_loss}")
                if composite_upside and composite_upside < -15:
                    reasons.append(f"高估{composite_upside:.0f}%")
            elif cls == "type1_exit":
                action = "AVOID"
                confidence = 40
                reasons.append("Alpha框架建議迴避")
                if narrative == "broken":
                    reasons.append("基本面崩壞")
            else:
                action = "NEUTRAL"
                confidence = 20
                reasons.append("無明顯訊號")
            
            # Add valuation context
            if pe_signal:
                risk_notes.append(pe_signal)
            
            price = alpha.get("price", 0)
        
        if not action:
            continue
        
        # Position sizing based on market regime
        size_pct = market.get("position_size", 0.5) * 100
        if confidence >= 70:
            size_label = f"正常倉位 ({size_pct:.0f}%)"
        elif confidence >= 50:
            size_label = f"半倉 ({size_pct*0.5:.0f}%)"
        else:
            size_label = f"輕倉 ({size_pct*0.3:.0f}%)"
        
        if action in ("SELL", "STOP_LOSS"):
            size_label = "全部出場"
        elif action == "TAKE_PROFIT":
            size_label = "賣出一半"
        
        signal = {
            "symbol": sym,
            "action": action,
            "action_zh": {
                "BUY": "🟢 買入",
                "SCALE_IN": "🟡 分批買",
                "HOLD": "📦 持有",
                "WATCH": "👀 觀望",
                "WAIT": "⏳ 等待",
                "SELL": "🔴 賣出",
                "STOP_LOSS": "🚨 停損",
                "TAKE_PROFIT": "💰 停利",
                "MONITOR": "📋 追蹤",
                "NEUTRAL": "⚪ 中性",
                "REDUCE": "🟠 減碼",
                "AVOID": "⛔ 迴避",
            }.get(action, action),
            "confidence": confidence,
            "reasons": reasons,
            "risk_notes": risk_notes,
            "score": score,
            "phase": phase,
            "price": round(price, 2) if price else None,
            "entry_price": entry_price,
            "stop_loss": stop_loss,
            "target_price": target_price,
            "analyst_target": round(val.get("analyst", 0), 2) if val.get("analyst") else None,
            "fair_value": round(val.get("composite", 0), 2) if val.get("composite") else None,
            "t1_price": t1_price,
            "t2_price": t2_price,
            "trailing_stop": trailing_stop,
            "peak": round(peak, 2) if peak else None,
            "size": size_label,
            "classification": cls,
            "narrative": narrative,
            "pe_signal": pe_signal,
            "sector": val.get("sector", ""),
            "fundamentals": {
                "fcf_b": alpha_info.get("fcf"),
                "debt_equity": alpha_info.get("debt_equity"),
                "current_ratio": alpha_info.get("current_ratio"),
                "net_cash_b": alpha_info.get("net_cash_b"),
                "beta": alpha_info.get("beta"),
                "insider_pct": alpha_info.get("insider_pct"),
                "inst_pct": alpha_info.get("inst_pct"),
                "short_pct": alpha_info.get("short_pct"),
                "op_margin": alpha_info.get("op_margin"),
                "div_yield": alpha_info.get("div_yield"),
            } if alpha_info else {},
        }
        
        # Add options data
        pos_data = alpha.get("positioning", {})
        if pos_data and any(pos_data.get(k) is not None for k in ["pc_ratio_oi", "iv_skew", "max_pain"]):
            signal["options"] = {
                "pc_ratio_vol": pos_data.get("pc_ratio_vol"),
                "pc_ratio_oi": pos_data.get("pc_ratio_oi"),
                "iv_skew": pos_data.get("iv_skew"),
                "max_pain": pos_data.get("max_pain"),
                "expiry": pos_data.get("options_expiry"),
                "dte": pos_data.get("options_dte"),
            }
        
        # Add seasonality data
        season = seasonality_data.get(sym, {})
        if season:
            signal["seasonality"] = {
                "current_q": current_q,
                "q_avg": season["avg"].get(str(current_q), 0),
                "q_win": season["win"].get(str(current_q), 50),
                "best_q": season.get("best_q"),
                "worst_q": season.get("worst_q"),
                "has_pattern": season.get("has_pattern", False),
                "atr_stop_pct": season.get("atr_stop_pct", 5.0),
                "daily_vol": season.get("daily_vol", 0),
            }
        
        # Add peer comparison data
        peer = peer_rankings.get(sym, {})
        if peer:
            signal["peer"] = {
                "industry": peer.get("industry", ""),
                "rank": peer.get("industry_rank"),
                "total": peer.get("industry_total"),
                "roe_eff": peer.get("roe_eff"),
                "trend": peer.get("industry_trend"),
                "avg_growth": peer.get("industry_avg_growth"),
            }
            if peer.get("thematic"):
                signal["peer"]["thematic"] = peer["thematic"]
            
            # Boost/penalty based on peer position
            if peer.get("industry_rank") and peer.get("industry_total"):
                rank_pct = peer["industry_rank"] / peer["industry_total"]
                if rank_pct <= 0.25:  # Top quartile in industry
                    reasons.append(f"同業排名{peer['industry_rank']}/{peer['industry_total']}（{peer['industry']}）")
            if peer.get("industry_trend") == "strong_growth":
                reasons.append(f"產業強勢成長（均+{peer.get('industry_avg_growth',0):.0f}%）")
        
        signals.append(signal)
    
    # ── Short Candidate Detection ──
    # Filter: REDUCE stocks with high beta + small cap = best short candidates
    for sig in signals:
        sig["short_candidate"] = False
        sig["short_score"] = 0
        sig["short_reasons"] = []
        
        if sig["action"] not in ("REDUCE", "AVOID"):
            continue
        
        # Get mcap/beta from earnings_roe data (alpha.json doesn't have these yet)
        roe_info_short = earnings_data.get(sig["symbol"], {})
        mcap = roe_info_short.get("mcap_b", 0) or 0
        
        fund = sig.get("fundamentals", {})
        beta = fund.get("beta") or roe_info_short.get("beta") or 1.0
        short_pct = fund.get("short_pct") or 0
        fcf_b = fund.get("fcf_b")
        debt_eq = fund.get("debt_equity")
        op_margin = fund.get("op_margin") or roe_info_short.get("op_margin")
        narrative = sig.get("narrative", "")
        cls = sig.get("classification", "")
        
        s_score = 0
        s_reasons = []
        
        # Core filter: high beta + small cap
        if beta > 1.5:
            s_score += 3
            s_reasons.append(f"高Beta({beta:.1f})")
        if beta > 2.5:
            s_score += 2
        
        if mcap < 10:
            s_score += 3
            s_reasons.append(f"微型股(${mcap:.0f}B)")
        elif mcap < 50:
            s_score += 2
            s_reasons.append(f"小型股(${mcap:.0f}B)")
        
        # Fundamental weakness
        if fcf_b is not None and fcf_b < 0:
            s_score += 2
            s_reasons.append("FCF為負（燒錢）")
        
        if op_margin is not None and op_margin < 0:
            s_score += 2
            s_reasons.append(f"營業虧損({op_margin:.0f}%)")
        
        if debt_eq is not None and debt_eq > 200:
            s_score += 1
            s_reasons.append("高負債")
        
        # Narrative broken
        if narrative == "broken":
            s_score += 2
            s_reasons.append("基本面崩壞")
        elif narrative == "weakening":
            s_score += 1
        
        # Alpha framework bearish
        if cls == "type1_exit":
            s_score += 2
            s_reasons.append("Alpha出場訊號")
        elif cls == "type2_reduce":
            s_score += 1
        
        # Already heavily shorted (squeeze risk → reduce score)
        if short_pct > 20:
            s_score -= 2
            s_reasons.append(f"⚠️ 空頭擁擠({short_pct:.0f}%)，軋空風險")
        elif short_pct > 10:
            s_score -= 1
            s_reasons.append(f"空頭{short_pct:.0f}%")
        
        # Macro risk amplifier
        if macro_risk:
            m_score = macro_risk.get("total_score", 0)
            if m_score <= -6:
                s_score += 2
                s_reasons.append("總經高風險環境")
            elif m_score <= -3:
                s_score += 1
        
        # Mark as short candidate if score >= 5
        if s_score >= 5:
            sig["short_candidate"] = True
            sig["short_score"] = s_score
            sig["short_reasons"] = s_reasons
    
    # Sort: actionable first (BUY/SELL/STOP_LOSS), then by confidence
    action_priority = {"STOP_LOSS": 0, "SELL": 1, "TAKE_PROFIT": 2, "BUY": 3, "SCALE_IN": 4, "HOLD": 5, "WAIT": 6, "WATCH": 7, "MONITOR": 8, "REDUCE": 9, "AVOID": 10, "NEUTRAL": 11}
    signals.sort(key=lambda s: (action_priority.get(s["action"], 9), -s["confidence"]))
    
    return signals


def main():
    now = datetime.now(TW_TZ)
    print(f"📡 StockIQ Signal Generator — {now.strftime('%Y-%m-%d %H:%M')}")
    
    # 1. Market regime
    print("\n=== Market Regime ===")
    market = get_market_regime()
    print(f"  Regime: {market['regime_zh']}")
    print(f"  SPY: {market['spy_price']} (20MA={market['spy_ma20']}, 50MA={market['spy_ma50']})")
    print(f"  VIX: {market['vix']}")
    print(f"  New entries: {'✅' if market['allow_new_entries'] else '❌'}")
    print(f"  Action: {market['action_note']}")
    
    # 2. Load data
    print("\n=== Loading Data ===")
    accumulation = gh_get_json("data/accumulation.json")
    alpha = gh_get_json("data/alpha.json")
    print(f"  Accumulation: {len(accumulation.get('stocks', []))} bullish, {len(accumulation.get('bearish', []))} bearish")
    print(f"  Alpha: {len(alpha.get('stocks', {}))} stocks")
    
    # 2.5 Macro risk
    print("\n=== Macro Risk ===")
    macro_risk = None
    try:
        macro_json = gh_get_json("data/macro_risk.json")
        if macro_json and macro_json.get("total_score") is not None:
            macro_risk = macro_json
            print(f"  {macro_json.get('verdict', '?')} (score: {macro_json.get('total_score', '?')})")
            for alert in macro_json.get("regional_alerts", []):
                print(f"  ⚠️ {alert['region']}: {alert['etf']} {alert['change']:+.1f}% → 影響 {','.join(alert['exposed_stocks'])}")
        else:
            print("  No macro risk data (will generate on next update_data run)")
    except:
        print("  No macro risk data available")
    
    # 2.6 Sector momentum
    sector_momentum = None
    try:
        from sector_momentum import compute_sector_momentum, SECTOR_ETFS
        sector_momentum = compute_sector_momentum()
        if sector_momentum:
            top_secs = [SECTOR_ETFS.get(s, s) for s in sector_momentum.get("top_sectors", [])]
            print(f"  📊 板塊動量: {sector_momentum.get('regime_zh','?')} | Top: {', '.join(top_secs)}")
    except Exception as e:
        print(f"  ⚠️ 板塊動量載入失敗: {e}")
        sector_momentum = None
    
    # 3. Generate signals
    print("\n=== Generating Signals ===")
    signals = generate_signals(market, accumulation, alpha, macro_risk=macro_risk)
    
    # 4. Summary
    action_counts = defaultdict(int)
    for s in signals:
        action_counts[s["action"]] += 1
    
    print(f"\n  Total signals: {len(signals)}")
    for action, count in sorted(action_counts.items()):
        print(f"    {action}: {count}")
    
    # 5. Print top signals
    print("\n=== Top Signals ===")
    for s in signals[:15]:
        reasons_str = " | ".join(s["reasons"][:2])
        levels = ""
        if s.get("entry_price"):
            levels = f" 進場≤${s['entry_price']}"
        if s.get("stop_loss"):
            levels += f" 停損${s['stop_loss']}"
        if s.get("target_price"):
            levels += f" 目標${s['target_price']}"
        print(f"  {s['action_zh']} {s['symbol']:6} ({s['confidence']}%) {reasons_str}{levels}")
    
    # 5.5 Print short candidates
    short_cands = [s for s in signals if s.get("short_candidate")]
    if short_cands:
        short_cands_sorted = sorted(short_cands, key=lambda x: -x["short_score"])
        print(f"\n=== Short Candidates ({len(short_cands)}) ===")
        for s in short_cands_sorted[:10]:
            reasons = " | ".join(s["short_reasons"][:3])
            print(f"  🩳 {s['symbol']:6} (score={s['short_score']}) {reasons}")
    
    # 6. Build output
    output = {
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "market_regime": market,
        "sector_momentum": {
            "rankings": sector_momentum.get("rankings", []) if sector_momentum else [],
            "top_sectors": sector_momentum.get("top_sectors", []) if sector_momentum else [],
            "regime": sector_momentum.get("regime_zh", "?") if sector_momentum else "?",
        },
        "macro_risk": {
            "score": macro_risk.get("total_score", 0) if macro_risk else None,
            "verdict": macro_risk.get("verdict", "") if macro_risk else None,
            "action": macro_risk.get("action", "") if macro_risk else None,
            "signals": macro_risk.get("risk_signals", []) if macro_risk else [],
            "regional_alerts": macro_risk.get("regional_alerts", []) if macro_risk else [],
        } if macro_risk else None,
        "signals": signals,
        "summary": {
            "total": len(signals),
            "by_action": dict(action_counts),
            "top_buys": [s["symbol"] for s in signals if s["action"] == "BUY"][:5],
            "stop_losses": [s["symbol"] for s in signals if s["action"] == "STOP_LOSS"],
            "sells": [s["symbol"] for s in signals if s["action"] == "SELL"],
            "short_candidates": sorted(
                [{"symbol": s["symbol"], "score": s["short_score"], "reasons": s["short_reasons"]}
                 for s in signals if s.get("short_candidate")],
                key=lambda x: -x["score"]
            ),
        },
        "trading_rules": {
            "stop_loss": "混合停損：低波動股-5% / 高波動股ATR×2（上限-20%）",
            "take_profit": "T1 +15% sell half → T2 +25% switch to -20% trailing from peak",
            "position_size": f"{market['position_size']*100:.0f}% of normal",
            "market_filter": f"SPY {'above' if market['spy_above_ma20'] else 'below'} 20MA",
            "entry_method": "Limit buy 2% below signal price",
            "seasonality": f"Q{_get_current_quarter()} seasonality applied",
        },
    }
    
    # 7. Push
    commit = gh_put_json("data/signals.json", output, f"Trading signals {now.strftime('%Y/%m/%d')}")
    print(f"\n✅ signals.json → {commit}")
    
    return output


if __name__ == "__main__":
    main()
