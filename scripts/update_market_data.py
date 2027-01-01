#!/usr/bin/env python3
"""
Stage 1: COLLECT — 市場數據自動收集
Pipeline v2 的數據層，純 Python + API，不用 Claude。

每日 02:00 UTC 由 cron 執行。
輸出 6 個 JSON，供後續 Stage 使用 + 首頁 widget 顯示。

Usage:
    python3 scripts/update_market_data.py [--date YYYY-MM-DD]
"""

import json
import os
import sys
import traceback
from datetime import datetime, timedelta, timezone

# ── Config ──────────────────────────────────────────

WORKSPACE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(WORKSPACE, 'data')

TRACKED_TICKERS = [
    'SPY', 'QQQ',
    'NVDA', 'AMD', 'AVGO', 'AMAT', 'LRCX', 'ASML',
    'DELL', 'SMCI', 'MU', 'COHR', 'AAOI', 'AXTI',
    'TSM', 'CEG', 'VST', 'META', 'AMZN', 'MSFT', 'CRM'
]

MACRO_TICKERS = ['^TNX', '^IRX', 'HYG', 'LQD', 'DX-Y.NYB']
VIX_TICKER = '^VIX'

# How many days of history to keep for SPC charts
SPC_HISTORY_DAYS = 10

# ── Helpers ─────────────────────────────────────────

def load_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default if default is not None else {}

def save_json(path, data):
    with open(path, 'w') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print(f'  💾 {os.path.basename(path)} ({os.path.getsize(path):,} bytes)')

def get_weekday_zh(dt):
    """Return Chinese weekday string."""
    days = ['一', '二', '三', '四', '五', '六', '日']
    return days[dt.weekday()]

# ── Stage 1a: Market Snapshot ───────────────────────

def collect_market_snapshot(target_date=None):
    """Collect price data for all tracked tickers."""
    import yfinance as yf
    
    print('📊 Stage 1a: Market Snapshot')
    
    all_tickers = TRACKED_TICKERS + [VIX_TICKER]
    
    # Download 5 days of data to get previous close and volume average
    data = yf.download(all_tickers, period='25d', progress=False)
    
    if data.empty:
        raise ValueError('yfinance returned empty data')
    
    # Get the latest trading day
    latest_date = data.index[-1]
    if target_date:
        # Find the closest trading day
        target_dt = datetime.strptime(target_date, '%Y-%m-%d')
        for d in reversed(data.index):
            if d.date() <= target_dt.date():
                latest_date = d
                break
    
    date_str = latest_date.strftime('%Y-%m-%d')
    print(f'  📅 Trading date: {date_str} ({get_weekday_zh(latest_date)})')
    
    # Build snapshot
    snapshot = {
        'date': date_str,
        'weekday': get_weekday_zh(latest_date),
        'generated_at': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'index': {},
        'tracked': {},
        'vix': {},
        'big_movers': [],
        'up_count': 0,
        'down_count': 0,
        'flat_count': 0,
        'total_tracked': len(TRACKED_TICKERS),
        'spc_history': {}
    }
    
    # Process each ticker
    for ticker in all_tickers:
        try:
            col_key = ticker
            close_series = data['Close'][col_key].dropna()
            volume_series = data['Volume'][col_key].dropna() if col_key != VIX_TICKER else None
            
            if len(close_series) < 2:
                continue
            
            # Find latest and previous
            latest_idx = close_series.index.get_loc(latest_date) if latest_date in close_series.index else -1
            if latest_idx == -1:
                # Use the last available
                latest_idx = len(close_series) - 1
                
            close = float(close_series.iloc[latest_idx])
            prev_close = float(close_series.iloc[latest_idx - 1]) if latest_idx > 0 else close
            change_pct = round((close - prev_close) / prev_close * 100, 2) if prev_close else 0
            
            entry = {
                'close': round(close, 2),
                'prev_close': round(prev_close, 2),
                'change_pct': change_pct,
            }
            
            # Volume data (not for VIX)
            if volume_series is not None and len(volume_series) > 5:
                vol_latest = float(volume_series.iloc[latest_idx]) if latest_idx < len(volume_series) else 0
                vol_20d_avg = float(volume_series.iloc[max(0,latest_idx-20):latest_idx].mean())
                vol_ratio = round(vol_latest / vol_20d_avg, 2) if vol_20d_avg > 0 else 1.0
                entry['volume'] = int(vol_latest)
                entry['vol_20d_avg'] = int(vol_20d_avg)
                entry['vol_ratio'] = vol_ratio
            
            # SMA200 for SPY — need separate long download
            if ticker == 'SPY':
                try:
                    spy_long = yf.download('SPY', period='250d', progress=False)
                    spy_closes = spy_long['Close']
                    if hasattr(spy_closes, 'columns'):
                        spy_closes = spy_closes.iloc[:, 0]
                    spy_closes = spy_closes.dropna()
                    if len(spy_closes) >= 200:
                        sma200 = float(spy_closes.iloc[-200:].mean())
                    else:
                        sma200 = float(spy_closes.mean())
                    entry['sma200'] = round(sma200, 2)
                    entry['vs_sma200_pct'] = round((close - sma200) / sma200 * 100, 2)
                    print(f'  📏 SPY 200MA: ${sma200:.2f} (vs: {entry["vs_sma200_pct"]:+.2f}%)')
                except Exception as e:
                    # Fallback to existing value
                    existing_mc = load_json(os.path.join(DATA_DIR, 'market_context.json'))
                    if existing_mc.get('spy_200sma'):
                        entry['sma200'] = existing_mc['spy_200sma']
                        entry['vs_sma200_pct'] = round((close - existing_mc['spy_200sma']) / existing_mc['spy_200sma'] * 100, 2)
                    print(f'  ⚠️ SPY 200MA fetch failed: {e}, using fallback')
            
            # Categorize
            if ticker == VIX_TICKER:
                snapshot['vix'] = entry
            elif ticker in ('SPY', 'QQQ'):
                snapshot['index'][ticker] = entry
                if ticker != 'SPY':  # SPY counted in tracked
                    pass
            
            if ticker in TRACKED_TICKERS:
                snapshot['tracked'][ticker] = entry
                if change_pct > 0.05:
                    snapshot['up_count'] += 1
                elif change_pct < -0.05:
                    snapshot['down_count'] += 1
                else:
                    snapshot['flat_count'] += 1
                    
        except Exception as e:
            print(f'  ⚠️ {ticker}: {e}')
    
    # Big movers (|change| > 2%)
    movers = []
    for ticker, info in snapshot['tracked'].items():
        if abs(info.get('change_pct', 0)) > 2.0:
            movers.append((ticker, info['change_pct']))
    movers.sort(key=lambda x: abs(x[1]), reverse=True)
    snapshot['big_movers'] = [m[0] for m in movers]
    
    # SPC history (VIX last N trading days)
    vix_series = data['Close'][VIX_TICKER].dropna()
    spc_points = []
    for i in range(max(0, len(vix_series) - SPC_HISTORY_DAYS), len(vix_series)):
        spc_points.append({
            'date': vix_series.index[i].strftime('%Y-%m-%d'),
            'value': round(float(vix_series.iloc[i]), 2)
        })
    snapshot['spc_history']['vix'] = spc_points
    
    # Streak detection for SPY
    spy_series = data['Close']['SPY'].dropna()
    streak = 0
    streak_prices = []
    for i in range(len(spy_series) - 1, 0, -1):
        if spy_series.iloc[i] < spy_series.iloc[i-1]:
            streak += 1
            streak_prices.insert(0, round(float(spy_series.iloc[i]), 2))
        else:
            break
    if streak > 0:
        snapshot['spy_streak'] = {
            'direction': 'down',
            'days': streak,
            'prices': streak_prices
        }
    
    save_json(os.path.join(DATA_DIR, 'market_snapshot.json'), snapshot)
    
    print(f'  📈 {snapshot["up_count"]} up, {snapshot["down_count"]} down, {snapshot["flat_count"]} flat')
    print(f'  🔥 Big movers: {snapshot["big_movers"][:5]}')
    
    return snapshot

# ── Stage 1b: Macro Context ────────────────────────

def collect_macro_context(snapshot):
    """Collect macro indicators: rates, credit, breadth."""
    print('📊 Stage 1b: Macro Context')
    
    import yfinance as yf
    
    macro = {
        'date': snapshot['date'],
        'generated_at': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
    }
    
    try:
        # 10Y yield
        tnx = yf.download('^TNX', period='10d', progress=False)
        if not tnx.empty:
            close_col = tnx['Close']
            if hasattr(close_col, 'columns'):
                close_col = close_col.iloc[:, 0]
            latest = float(close_col.dropna().iloc[-1])
            prev_week = float(close_col.dropna().iloc[-5]) if len(close_col.dropna()) >= 5 else latest
            macro['us_10y_yield'] = round(latest, 2)
            macro['us_10y_yield_1w_chg'] = round(latest - prev_week, 2)
            print(f'  10Y: {latest:.2f}% (1w chg: {latest - prev_week:+.2f})')
    except Exception as e:
        print(f'  ⚠️ 10Y yield: {e}')
        macro['us_10y_yield'] = None
    
    try:
        # 2Y yield for spread
        irx = yf.download('^IRX', period='10d', progress=False)
        if not irx.empty:
            close_col = irx['Close']
            if hasattr(close_col, 'columns'):
                close_col = close_col.iloc[:, 0]
            us_2y = float(close_col.dropna().iloc[-1])
            macro['us_2y_yield'] = round(us_2y, 2)
            if macro.get('us_10y_yield'):
                macro['us_10y_2y_spread'] = round(macro['us_10y_yield'] - us_2y, 2)
                print(f'  2Y: {us_2y:.2f}% | 10Y-2Y spread: {macro["us_10y_2y_spread"]:.2f}%')
    except Exception as e:
        print(f'  ⚠️ 2Y yield: {e}')
    
    try:
        # HY credit spread proxy: HYG vs LQD spread
        hy_data = yf.download(['HYG', 'LQD'], period='25d', progress=False)
        if not hy_data.empty:
            hyg = hy_data['Close']['HYG'].dropna()
            lqd = hy_data['Close']['LQD'].dropna()
            if len(hyg) > 5 and len(lqd) > 5:
                # Use yield proxy: lower price = higher yield
                # HYG/LQD ratio as spread proxy
                ratio_latest = float(hyg.iloc[-1] / lqd.iloc[-1])
                ratio_prev_week = float(hyg.iloc[-5] / lqd.iloc[-5])
                ratio_3m_avg = float((hyg / lqd).iloc[-60:].mean()) if len(hyg) > 60 else ratio_latest
                
                macro['hy_lqd_ratio'] = round(ratio_latest, 4)
                macro['hy_lqd_ratio_1w_chg'] = round(ratio_latest - ratio_prev_week, 4)
                
                # Interpretation
                if ratio_latest < ratio_prev_week:
                    macro['hy_spread_signal'] = 'widening'
                    print(f'  HY spread: widening (HYG underperforming LQD)')
                else:
                    macro['hy_spread_signal'] = 'stable'
                    print(f'  HY spread: stable/tightening')
    except Exception as e:
        print(f'  ⚠️ HY credit: {e}')
    
    try:
        # DXY (Dollar Index)
        dxy = yf.download('DX-Y.NYB', period='10d', progress=False)
        if not dxy.empty:
            close_col = dxy['Close']
            if hasattr(close_col, 'columns'):
                close_col = close_col.iloc[:, 0]
            dxy_val = float(close_col.dropna().iloc[-1])
            dxy_prev = float(close_col.dropna().iloc[-5]) if len(close_col.dropna()) >= 5 else dxy_val
            macro['dxy'] = round(dxy_val, 2)
            macro['dxy_1w_chg'] = round(dxy_val - dxy_prev, 2)
            print(f'  DXY: {dxy_val:.2f} (1w chg: {dxy_val - dxy_prev:+.2f})')
    except Exception as e:
        print(f'  ⚠️ DXY: {e}')
    
    # Breadth: use tracked stocks as proxy
    up = snapshot.get('up_count', 0)
    down = snapshot.get('down_count', 0)
    total = up + down
    if total > 0:
        adv_dec = round(up / total, 2)
        macro['tracked_adv_dec_ratio'] = adv_dec
        if adv_dec < 0.3:
            macro['breadth_signal'] = 'very_weak'
        elif adv_dec < 0.5:
            macro['breadth_signal'] = 'weak'
        elif adv_dec > 0.7:
            macro['breadth_signal'] = 'strong'
        else:
            macro['breadth_signal'] = 'neutral'
        print(f'  Breadth: {up}/{total} = {adv_dec:.2f} ({macro["breadth_signal"]})')
    
    # Confirmation matrix
    spy_data = snapshot.get('tracked', {}).get('SPY', {})
    vix_data = snapshot.get('vix', {})
    spy_down = spy_data.get('change_pct', 0) < -0.3
    
    confirmed_by = []
    not_confirmed_by = []
    
    if macro.get('breadth_signal') in ('weak', 'very_weak'):
        confirmed_by.append('breadth_weak')
    else:
        not_confirmed_by.append('breadth_ok')
    
    if macro.get('hy_spread_signal') == 'widening':
        confirmed_by.append('hy_widening')
    else:
        not_confirmed_by.append('hy_stable')
    
    if vix_data.get('close', 0) > 20:
        confirmed_by.append('vix_elevated')
    else:
        not_confirmed_by.append('vix_below_20')
    
    if macro.get('us_10y_yield_1w_chg', 0) > 0.1:
        confirmed_by.append('rates_rising')
    else:
        not_confirmed_by.append('rates_stable')
    
    macro['confirmation_matrix'] = {
        'spy_signal': 'down' if spy_down else 'up_or_flat',
        'confirmed_by': confirmed_by,
        'not_confirmed_by': not_confirmed_by,
        'confirmation_count': len(confirmed_by),
        'total_checks': len(confirmed_by) + len(not_confirmed_by),
    }
    
    # Interpretation
    n_confirmed = len(confirmed_by)
    n_total = len(confirmed_by) + len(not_confirmed_by)
    if spy_down:
        if n_confirmed >= 3:
            macro['confirmation_matrix']['interpretation'] = f'價格下跌有 {n_confirmed}/{n_total} 項確認 → 基本面壓力可能性高'
        elif n_confirmed >= 2:
            macro['confirmation_matrix']['interpretation'] = f'價格下跌有 {n_confirmed}/{n_total} 項確認 → 混合信號，機械賣壓與基本面壓力並存'
        else:
            macro['confirmation_matrix']['interpretation'] = f'價格下跌僅 {n_confirmed}/{n_total} 項確認 → 機械賣壓可能性高於基本面重定價'
    
    save_json(os.path.join(DATA_DIR, 'macro_context.json'), macro)
    return macro

# ── Stage 1c: Market Regime ─────────────────────────

def update_market_regime(snapshot, macro):
    """Auto-determine market regime based on rules."""
    print('📊 Stage 1c: Market Regime')
    
    spy = snapshot.get('tracked', {}).get('SPY', {})
    vix = snapshot.get('vix', {})
    
    spy_close = spy.get('close', 0)
    sma200 = spy.get('sma200', 0)
    vs_200 = spy.get('vs_sma200_pct', 0)
    vix_close = vix.get('close', 0)
    hy_signal = macro.get('hy_spread_signal', 'stable')
    breadth = macro.get('breadth_signal', 'neutral')
    
    # Regime rules
    if vs_200 > 5:
        regime = 'strong_bull'
        regime_zh = '強勢牛市'
    elif vs_200 > 2:
        regime = 'bull'
        regime_zh = '牛市'
    elif vs_200 > 0:
        regime = 'cautious_bull'
        regime_zh = '牛市觀望'
    elif vs_200 > -3 and vix_close < 25:
        regime = 'correction'
        regime_zh = '修正'
    elif vs_200 > -3 and vix_close >= 25:
        regime = 'technical_bear'
        regime_zh = '技術面熊市'
    elif hy_signal == 'widening' and breadth in ('weak', 'very_weak'):
        regime = 'fundamental_bear'
        regime_zh = '基本面熊市'
    else:
        regime = 'caution'
        regime_zh = '警戒'
    
    # Load existing for change tracking
    existing = load_json(os.path.join(DATA_DIR, 'market_regime.json'))
    prev_regime = existing.get('current_assessment', {}).get('regime', 'unknown')
    
    regime_data = {
        'current_assessment': {
            'date': snapshot['date'],
            'regime': regime,
            'regime_zh': regime_zh,
            'confidence': 'high' if abs(vs_200) > 3 or vix_close > 25 else 'medium',
            'data': {
                'spy_close': spy_close,
                'spy_200ma': sma200,
                'spy_vs_200ma_pct': vs_200,
                'vix': vix_close,
            },
            'summary': f'SPY ${spy_close} vs 200MA ${sma200} ({vs_200:+.1f}%), VIX {vix_close}',
        }
    }
    
    if prev_regime != regime:
        regime_data['current_assessment']['change_from_last'] = {
            'previous_regime': prev_regime,
            'trigger': f'SPY vs 200MA: {vs_200:+.1f}%, VIX: {vix_close}'
        }
        print(f'  ⚠️ Regime change: {prev_regime} → {regime}')
    
    # Preserve history if exists
    if 'history' in existing:
        regime_data['history'] = existing['history']
    
    save_json(os.path.join(DATA_DIR, 'market_regime.json'), regime_data)
    print(f'  🏷️ Regime: {regime_zh} ({regime})')
    
    return regime_data

# ── Stage 1d: Market Context (Widget) ───────────────

def update_market_context(snapshot, macro):
    """Update market_context.json for homepage widget."""
    print('📊 Stage 1d: Market Context (Widget)')
    
    spy = snapshot.get('tracked', {}).get('SPY', {})
    vix = snapshot.get('vix', {})
    
    mc = load_json(os.path.join(DATA_DIR, 'market_context.json'))
    
    mc['spy_close'] = spy.get('close')
    mc['spy_200sma'] = spy.get('sma200', mc.get('spy_200sma'))
    mc['spy_vs_200sma'] = spy.get('vs_sma200_pct')
    mc['vix'] = vix.get('close')
    mc['last_updated'] = snapshot['date']
    
    save_json(os.path.join(DATA_DIR, 'market_context.json'), mc)

# ── Stage 1e: Portfolio Update ──────────────────────

def update_portfolios(snapshot):
    """Update portfolio NAVs with latest prices."""
    import yfinance as yf
    
    print('📊 Stage 1e: Portfolio Update')
    
    # P1
    p1_path = os.path.join(DATA_DIR, 'paper_portfolio.json')
    p1 = load_json(p1_path)
    
    if p1 and 'positions' in p1:
        # Collect tickers not in tracked list
        extra_tickers = [sym for sym in p1['positions'] if sym not in snapshot.get('tracked', {})]
        extra_prices = {}
        if extra_tickers:
            try:
                data = yf.download(extra_tickers, period='2d', progress=False)
                for t in extra_tickers:
                    try:
                        col = data['Close'][t] if len(extra_tickers) > 1 else data['Close']
                        price = float(col.dropna().iloc[-1])
                        extra_prices[t] = price
                    except Exception:
                        pass
                print(f'  📦 Extra tickers: {extra_prices}')
            except Exception as e:
                print(f'  ⚠️ Extra ticker fetch: {e}')
        
        total_val = 0
        for sym, pos in p1['positions'].items():
            # Check tracked first, then extra_prices
            price = None
            tracked = snapshot.get('tracked', {}).get(sym, {})
            if tracked.get('close'):
                price = tracked['close']
            elif sym in extra_prices:
                price = extra_prices[sym]
            
            if price:
                pos['current_price'] = round(price, 2)
                val = price * pos.get('shares', 0)
                total_val += val
                chg = (price - pos.get('entry_price', price)) / pos.get('entry_price', price) * 100
                pos['current_return'] = round(chg, 2)
        
        nav = p1.get('cash', 0) + total_val
        initial = p1.get('initial_capital', 30000)
        ret = (nav - initial) / initial * 100
        
        if 'stats' not in p1:
            p1['stats'] = {}
        p1['stats']['nav'] = round(nav, 2)
        p1['stats']['nav_return_pct'] = round(ret, 2)
        p1['stats']['positions_value'] = round(total_val, 2)
        p1['stats']['last_updated'] = snapshot['date']
        
        save_json(p1_path, p1)
        print(f'  P1 NAV: ${nav:,.2f} ({ret:+.1f}%)')
    
    # P1 watchlist
    if p1 and 'watchlist' in p1:
        wl = p1['watchlist']
        candidates = wl.get('candidates', [])
        for item in candidates:
            t = item.get('ticker', '')
            tracked = snapshot.get('tracked', {}).get(t, {})
            if tracked.get('close'):
                item['current_price'] = tracked['close']
        wl['scan_date'] = snapshot['date']
        save_json(p1_path, p1)
    
    # P2
    p2_path = os.path.join(DATA_DIR, 'paper_portfolio_2.json')
    p2 = load_json(p2_path)
    
    if p2 and 'watchlist' in p2:
        for key in ('technical_setups', 'event_driven'):
            for item in p2['watchlist'].get(key, []):
                t = item.get('ticker', '')
                tracked = snapshot.get('tracked', {}).get(t, {})
                if tracked.get('close'):
                    item['price'] = tracked['close']
        p2['watchlist']['scan_date'] = snapshot['date']
        save_json(p2_path, p2)
        print(f'  P2 watchlist updated')

# ── Stage 1 QA ──────────────────────────────────────

def qa_stage1(snapshot, macro):
    """Validate Stage 1 outputs."""
    print('🔍 Stage 1 QA')
    
    issues = []
    
    # Data freshness
    today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    if snapshot.get('date') == today:
        print(f'  ⚠️ snapshot date = today ({today}), might be stale if pre-market')
    
    # SPY must exist
    spy = snapshot.get('tracked', {}).get('SPY', {})
    if not spy.get('close'):
        issues.append('❌ SPY close missing')
    
    # 21 tickers complete
    tracked_count = len(snapshot.get('tracked', {}))
    if tracked_count < len(TRACKED_TICKERS):
        missing = set(TRACKED_TICKERS) - set(snapshot.get('tracked', {}).keys())
        issues.append(f'⚠️ {len(missing)} tickers missing: {missing}')
    
    # VIX must exist
    if not snapshot.get('vix', {}).get('close'):
        issues.append('⚠️ VIX missing')
    
    # Volume ratios reasonable
    for ticker, info in snapshot.get('tracked', {}).items():
        vr = info.get('vol_ratio', 1.0)
        if vr > 5.0 or vr < 0.05:
            issues.append(f'⚠️ {ticker} vol_ratio={vr} (unusual)')
    
    # Macro has at least some data
    if not macro.get('us_10y_yield'):
        issues.append('⚠️ 10Y yield missing')
    
    for issue in issues:
        print(f'  {issue}')
    
    if any('❌' in i for i in issues):
        print('  🔴 Stage 1 QA FAILED — critical data missing')
        return False
    
    print(f'  ✅ Stage 1 QA passed ({len(issues)} warnings)')
    return True

# ── Main ────────────────────────────────────────────

def main():
    target_date = None
    if '--date' in sys.argv:
        idx = sys.argv.index('--date')
        if idx + 1 < len(sys.argv):
            target_date = sys.argv[idx + 1]
    
    print(f'🚀 Stage 1: COLLECT — {datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}')
    print(f'   Target: {target_date or "latest"}')
    
    try:
        # 1a. Market snapshot
        snapshot = collect_market_snapshot(target_date)
        
        # 1b. Macro context
        macro = collect_macro_context(snapshot)
        
        # 1c. Market regime
        update_market_regime(snapshot, macro)
        
        # 1d. Market context (widget)
        update_market_context(snapshot, macro)
        
        # 1e. Portfolio update
        update_portfolios(snapshot)
        
        # QA
        passed = qa_stage1(snapshot, macro)
        
        print(f'\n✅ Stage 1 complete. Date: {snapshot["date"]}')
        print(f'   SPY: ${snapshot["tracked"]["SPY"]["close"]} ({snapshot["tracked"]["SPY"]["change_pct"]:+.2f}%)')
        print(f'   VIX: {snapshot["vix"]["close"]} ({snapshot["vix"]["change_pct"]:+.2f}%)')
        print(f'   {snapshot["up_count"]}↑ {snapshot["down_count"]}↓ {snapshot["flat_count"]}→')
        
        if not passed:
            sys.exit(1)
            
    except Exception as e:
        print(f'\n❌ Stage 1 FAILED: {e}')
        traceback.print_exc()
        sys.exit(1)

if __name__ == '__main__':
    main()
