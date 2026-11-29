#!/usr/bin/env python3
"""
macro_monitor.py - Phase 2: Macro indicators monitoring
Tracks VIX term structure, yield curve, DXY, credit spreads, Fear & Greed proxies.
"""
import json, os, sys, time
from datetime import datetime, timedelta

try:
    import yfinance as yf
    import numpy as np
except ImportError:
    print("ERROR: requires yfinance, numpy")
    sys.exit(1)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_PATH = os.path.join(SCRIPT_DIR, '..', 'data', 'macro_indicators.json')
HISTORY_PATH = os.path.join(SCRIPT_DIR, '..', 'data', 'macro_history.json')

# Tickers to track
MACRO_TICKERS = {
    # VIX Term Structure
    '^VIX': {'name': 'VIX', 'name_zh': '恐慌指數', 'category': 'volatility'},
    '^VIX3M': {'name': 'VIX 3-Month', 'name_zh': 'VIX 3個月', 'category': 'volatility'},
    '^VIX6M': {'name': 'VIX 6-Month', 'name_zh': 'VIX 6個月', 'category': 'volatility'},
    
    # Yield Curve
    '^IRX': {'name': '3-Month T-Bill', 'name_zh': '3個月國庫券', 'category': 'rates'},
    '^FVX': {'name': '5-Year Treasury', 'name_zh': '5年期公債', 'category': 'rates'},
    '^TNX': {'name': '10-Year Treasury', 'name_zh': '10年期公債', 'category': 'rates'},
    '^TYX': {'name': '30-Year Treasury', 'name_zh': '30年期公債', 'category': 'rates'},
    
    # Dollar
    'DX-Y.NYB': {'name': 'US Dollar Index', 'name_zh': '美元指數', 'category': 'currency'},
    
    # Credit Spreads (via ETF proxies)
    'HYG': {'name': 'High Yield Corporate Bond ETF', 'name_zh': '高收益債ETF', 'category': 'credit'},
    'LQD': {'name': 'Investment Grade Bond ETF', 'name_zh': '投資等級債ETF', 'category': 'credit'},
    'TLT': {'name': '20+ Year Treasury ETF', 'name_zh': '長期公債ETF', 'category': 'credit'},
    
    # Commodities
    'GC=F': {'name': 'Gold Futures', 'name_zh': '黃金期貨', 'category': 'commodity'},
    'CL=F': {'name': 'Crude Oil WTI', 'name_zh': '原油WTI', 'category': 'commodity'},
    'HG=F': {'name': 'Copper Futures', 'name_zh': '銅期貨', 'category': 'commodity'},
    
    # Market Breadth Proxies
    'RSP': {'name': 'Equal Weight S&P 500', 'name_zh': '等權重標普500', 'category': 'breadth'},
    'IWM': {'name': 'Russell 2000', 'name_zh': '羅素2000小型股', 'category': 'breadth'},
    'XLK': {'name': 'Tech Sector ETF', 'name_zh': '科技板塊ETF', 'category': 'sector'},
    'XLF': {'name': 'Financial Sector ETF', 'name_zh': '金融板塊ETF', 'category': 'sector'},
    'XLE': {'name': 'Energy Sector ETF', 'name_zh': '能源板塊ETF', 'category': 'sector'},
    'XLV': {'name': 'Healthcare Sector ETF', 'name_zh': '醫療板塊ETF', 'category': 'sector'},
    'XLU': {'name': 'Utilities Sector ETF', 'name_zh': '公用事業ETF', 'category': 'sector'},
    'XLRE': {'name': 'Real Estate Sector ETF', 'name_zh': '房地產ETF', 'category': 'sector'},
    
    # Put/Call Proxy
    'SQQQ': {'name': 'ProShares UltraPro Short QQQ', 'name_zh': '三倍做空納指', 'category': 'sentiment'},
}

def fetch_data(ticker, period='30d'):
    """Fetch price data for a ticker."""
    try:
        stock = yf.Ticker(ticker)
        df = stock.history(period=period)
        if df is None or len(df) < 1:
            return None
        return df
    except Exception as e:
        print(f"  ERROR {ticker}: {e}")
        return None

def analyze_vix_structure(data):
    """Analyze VIX term structure."""
    vix = data.get('^VIX')
    vix3m = data.get('^VIX3M')
    
    result = {'status': 'unknown', 'signal': 'neutral'}
    
    if vix and vix3m:
        ratio = vix / vix3m
        result['vix'] = round(vix, 2)
        result['vix3m'] = round(vix3m, 2)
        result['ratio'] = round(ratio, 3)
        
        if ratio > 1.0:
            result['status'] = 'inverted'
            result['status_zh'] = '倒掛 ⚠️ 短期恐慌高於長期'
            result['signal'] = 'fear'
        elif ratio > 0.9:
            result['status'] = 'flat'
            result['status_zh'] = '平坦 — 市場緊張'
            result['signal'] = 'cautious'
        else:
            result['status'] = 'contango'
            result['status_zh'] = '正常正價差 — 市場穩定'
            result['signal'] = 'calm'
        
        # VIX level assessment
        if vix > 30:
            result['level'] = 'extreme_fear'
            result['level_zh'] = '極度恐慌'
        elif vix > 20:
            result['level'] = 'elevated'
            result['level_zh'] = '偏高'
        elif vix > 15:
            result['level'] = 'normal'
            result['level_zh'] = '正常'
        else:
            result['level'] = 'complacent'
            result['level_zh'] = '自滿（小心反轉）'
    
    return result

def analyze_yield_curve(data):
    """Analyze yield curve shape."""
    t3m = data.get('^IRX')
    t5y = data.get('^FVX')
    t10y = data.get('^TNX')
    t30y = data.get('^TYX')
    
    result = {'status': 'unknown'}
    
    if t10y is not None:
        result['10y'] = round(t10y, 3)
    if t3m is not None and t10y is not None:
        spread_3m10y = t10y - t3m
        result['spread_3m10y'] = round(spread_3m10y, 3)
        result['spread_3m10y_zh'] = f"{'正' if spread_3m10y > 0 else '負'}利差 {spread_3m10y:.3f}%"
    if t5y is not None and t10y is not None:
        spread_5y10y = t10y - t5y
        result['spread_5y10y'] = round(spread_5y10y, 3)
    if t10y is not None and t30y is not None:
        spread_10y30y = t30y - t10y
        result['spread_10y30y'] = round(spread_10y30y, 3)
    
    # Curve shape assessment
    if t3m is not None and t10y is not None:
        if t10y - t3m < -0.5:
            result['status'] = 'deeply_inverted'
            result['status_zh'] = '深度倒掛 🔴 衰退警訊'
            result['signal'] = 'recession_warning'
        elif t10y - t3m < 0:
            result['status'] = 'inverted'
            result['status_zh'] = '倒掛 ⚠️'
            result['signal'] = 'cautious'
        elif t10y - t3m < 0.5:
            result['status'] = 'flat'
            result['status_zh'] = '平坦'
            result['signal'] = 'neutral'
        else:
            result['status'] = 'normal'
            result['status_zh'] = '正常正斜率'
            result['signal'] = 'growth'
    
    if t3m is not None:
        result['3m'] = round(t3m, 3)
    if t5y is not None:
        result['5y'] = round(t5y, 3)
    if t30y is not None:
        result['30y'] = round(t30y, 3)
    
    return result

def analyze_credit(data, history):
    """Analyze credit conditions via ETF spreads."""
    hyg = data.get('HYG')
    lqd = data.get('LQD')
    tlt = data.get('TLT')
    
    result = {'status': 'unknown'}
    
    if hyg and lqd:
        # HYG/LQD ratio as credit spread proxy
        ratio = hyg / lqd
        result['hyg'] = round(hyg, 2)
        result['lqd'] = round(lqd, 2)
        result['hyg_lqd_ratio'] = round(ratio, 4)
        
        # Compare to recent history
        if history:
            recent_ratios = [h.get('credit', {}).get('hyg_lqd_ratio', ratio) for h in history[-20:] if h.get('credit')]
            if recent_ratios:
                avg_ratio = np.mean(recent_ratios)
                if ratio < avg_ratio * 0.98:
                    result['status'] = 'widening'
                    result['status_zh'] = '信用利差擴大 ⚠️ 風險偏好下降'
                    result['signal'] = 'risk_off'
                elif ratio > avg_ratio * 1.02:
                    result['status'] = 'tightening'
                    result['status_zh'] = '信用利差收窄 — 風險偏好上升'
                    result['signal'] = 'risk_on'
                else:
                    result['status'] = 'stable'
                    result['status_zh'] = '穩定'
                    result['signal'] = 'neutral'
    
    if tlt:
        result['tlt'] = round(tlt, 2)
    
    return result

def analyze_dollar(data, history):
    """Analyze USD strength."""
    dxy = data.get('DX-Y.NYB')
    result = {'status': 'unknown'}
    
    if dxy:
        result['value'] = round(dxy, 2)
        
        if history:
            recent = [h.get('dollar', {}).get('value', dxy) for h in history[-20:] if h.get('dollar')]
            if recent:
                avg = np.mean(recent)
                change = (dxy - avg) / avg
                result['change_vs_20d'] = round(change, 4)
                
                if change > 0.02:
                    result['status'] = 'strengthening'
                    result['status_zh'] = '美元走強 — 新興市場壓力'
                elif change < -0.02:
                    result['status'] = 'weakening'
                    result['status_zh'] = '美元走弱 — 風險資產利好'
                else:
                    result['status'] = 'stable'
                    result['status_zh'] = '穩定'
    
    return result

def analyze_breadth(data):
    """Analyze market breadth."""
    result = {'status': 'unknown'}
    
    spy_ret = data.get('SPY_ret')
    rsp_ret = data.get('RSP_ret')
    iwm_ret = data.get('IWM_ret')
    
    if spy_ret is not None and rsp_ret is not None:
        divergence = spy_ret - rsp_ret
        result['spy_5d'] = round(spy_ret, 4)
        result['rsp_5d'] = round(rsp_ret, 4)
        result['divergence'] = round(divergence, 4)
        
        if divergence > 0.02:
            result['status'] = 'narrow_leadership'
            result['status_zh'] = '窄幅領導 ⚠️ 只有大型股在漲'
        elif divergence < -0.02:
            result['status'] = 'broad_participation'
            result['status_zh'] = '廣泛參與 — 中小型股補漲'
        else:
            result['status'] = 'balanced'
            result['status_zh'] = '均衡'
    
    if iwm_ret is not None:
        result['iwm_5d'] = round(iwm_ret, 4)
    
    return result

def analyze_commodities(data):
    """Analyze commodity signals."""
    gold = data.get('GC=F')
    oil = data.get('CL=F')
    copper = data.get('HG=F')
    
    result = {}
    if gold: result['gold'] = round(gold, 2)
    if oil: result['oil'] = round(oil, 2)
    if copper: result['copper'] = round(copper, 4)
    
    # Gold/Copper ratio as risk indicator
    if gold and copper and copper > 0:
        gc_ratio = gold / (copper * 1000)  # normalize
        result['gold_copper_ratio'] = round(gc_ratio, 2)
        # High ratio = risk-off, low ratio = risk-on
    
    return result

def analyze_sectors(data):
    """Analyze sector rotation."""
    sectors = {
        'XLK': '科技', 'XLF': '金融', 'XLE': '能源',
        'XLV': '醫療', 'XLU': '公用事業', 'XLRE': '房地產'
    }
    
    result = {'sectors': []}
    for ticker, name_zh in sectors.items():
        ret_key = f'{ticker}_ret'
        if ret_key in data and data[ret_key] is not None:
            result['sectors'].append({
                'ticker': ticker,
                'name_zh': name_zh,
                'return_5d': round(data[ret_key], 4)
            })
    
    result['sectors'].sort(key=lambda x: x['return_5d'], reverse=True)
    
    if result['sectors']:
        best = result['sectors'][0]
        worst = result['sectors'][-1]
        result['rotation_zh'] = f"資金流向：{best['name_zh']}(+{best['return_5d']*100:.1f}%) ← → {worst['name_zh']}({worst['return_5d']*100:.1f}%)"
    
    return result

def generate_market_regime(vix_analysis, yield_analysis, credit_analysis, breadth_analysis):
    """Determine overall market regime."""
    signals = []
    
    # Collect signals
    vix_signal = vix_analysis.get('signal', 'neutral')
    yield_signal = yield_analysis.get('signal', 'neutral')
    credit_signal = credit_analysis.get('signal', 'neutral')
    breadth_status = breadth_analysis.get('status', 'unknown')
    
    # Scoring
    score = 0  # positive = risk-on, negative = risk-off
    
    if vix_signal == 'calm': score += 1
    elif vix_signal == 'fear': score -= 2
    elif vix_signal == 'cautious': score -= 1
    
    if yield_signal == 'growth': score += 1
    elif yield_signal == 'recession_warning': score -= 2
    elif yield_signal == 'cautious': score -= 1
    
    if credit_signal == 'risk_on': score += 1
    elif credit_signal == 'risk_off': score -= 1
    
    if breadth_status == 'broad_participation': score += 1
    elif breadth_status == 'narrow_leadership': score -= 1
    
    # Determine regime
    if score >= 3:
        regime = 'strong_bull'
        regime_zh = '🟢 強勢多頭 — 全面風險偏好'
    elif score >= 1:
        regime = 'mild_bull'
        regime_zh = '🟢 溫和多頭 — 偏樂觀'
    elif score >= -1:
        regime = 'neutral'
        regime_zh = '🟡 中性 — 觀望'
    elif score >= -3:
        regime = 'mild_bear'
        regime_zh = '🟠 偏空 — 防禦為主'
    else:
        regime = 'strong_bear'
        regime_zh = '🔴 強勢空頭 — 避險模式'
    
    # Contradictions (most interesting!)
    contradictions = []
    if vix_signal == 'calm' and yield_signal == 'recession_warning':
        contradictions.append('VIX 自滿但殖利率曲線倒掛 — 市場忽視衰退風險？')
    if credit_signal == 'risk_off' and vix_signal == 'calm':
        contradictions.append('信用市場緊張但 VIX 低迷 — 債市比股市先嗅到風險')
    if breadth_status == 'narrow_leadership' and vix_signal == 'calm':
        contradictions.append('大盤漲但參與度低 — 只有少數大型股在撐')
    if vix_signal == 'fear' and credit_signal == 'risk_on':
        contradictions.append('VIX 恐慌但信用市場穩定 — 可能是短期過度反應')
    
    return {
        'regime': regime,
        'regime_zh': regime_zh,
        'score': score,
        'contradictions': contradictions,
        'signals': {
            'vix': vix_signal,
            'yield_curve': yield_signal,
            'credit': credit_signal,
            'breadth': breadth_status
        }
    }

def load_history():
    """Load historical macro data for comparison."""
    if os.path.exists(HISTORY_PATH):
        try:
            with open(HISTORY_PATH) as f:
                return json.load(f)
        except:
            pass
    return []

def save_history(history, today_data):
    """Append today's data to history (keep 90 days)."""
    history.append({
        'date': datetime.utcnow().strftime('%Y-%m-%d'),
        'credit': today_data.get('credit', {}),
        'dollar': today_data.get('dollar', {}),
        'vix': today_data.get('vix', {}),
        'yield_curve': today_data.get('yield_curve', {}),
        'regime': today_data.get('regime', {})
    })
    # Keep last 90 entries
    history = history[-90:]
    with open(HISTORY_PATH, 'w') as f:
        json.dump(history, f, indent=2, ensure_ascii=False)

def main():
    print(f"=== Macro Monitor ===")
    print(f"Time: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}")
    
    history = load_history()
    
    # Fetch all macro data
    latest_prices = {}
    return_data = {}
    
    for ticker, info in MACRO_TICKERS.items():
        print(f"  Fetching {ticker} ({info['name_zh']})...", end=' ', flush=True)
        df = fetch_data(ticker, '30d')
        if df is not None and len(df) >= 1:
            latest_prices[ticker] = float(df['Close'].iloc[-1])
            if len(df) >= 5:
                return_data[f'{ticker}_ret'] = float(df['Close'].iloc[-1] / df['Close'].iloc[-5] - 1) if df['Close'].iloc[-5] > 0 else 0
            print(f"{latest_prices[ticker]:.2f}")
        else:
            print("FAILED")
        time.sleep(0.3)
    
    # Also get SPY for breadth comparison
    spy_df = fetch_data('SPY', '30d')
    if spy_df is not None and len(spy_df) >= 5:
        latest_prices['SPY'] = float(spy_df['Close'].iloc[-1])
        return_data['SPY_ret'] = float(spy_df['Close'].iloc[-1] / spy_df['Close'].iloc[-5] - 1)
    
    # Merge return data into latest_prices for analysis
    all_data = {**latest_prices, **return_data}
    
    # Run analyses
    print("\nAnalyzing...")
    vix_analysis = analyze_vix_structure(latest_prices)
    print(f"  VIX: {vix_analysis.get('status_zh', 'N/A')}")
    
    yield_analysis = analyze_yield_curve(latest_prices)
    print(f"  殖利率: {yield_analysis.get('status_zh', 'N/A')}")
    
    credit_analysis = analyze_credit(latest_prices, history)
    print(f"  信用: {credit_analysis.get('status_zh', 'N/A')}")
    
    dollar_analysis = analyze_dollar(latest_prices, history)
    print(f"  美元: {dollar_analysis.get('status_zh', 'N/A')}")
    
    breadth_analysis = analyze_breadth(all_data)
    print(f"  市場寬度: {breadth_analysis.get('status_zh', 'N/A')}")
    
    commodity_analysis = analyze_commodities(latest_prices)
    sector_analysis = analyze_sectors(all_data)
    print(f"  板塊: {sector_analysis.get('rotation_zh', 'N/A')}")
    
    regime = generate_market_regime(vix_analysis, yield_analysis, credit_analysis, breadth_analysis)
    print(f"\n  📊 市場環境: {regime['regime_zh']}")
    if regime['contradictions']:
        for c in regime['contradictions']:
            print(f"  ⚠️ 矛盾: {c}")
    
    # Compile output
    output = {
        'generated_at': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        'regime': regime,
        'vix': vix_analysis,
        'yield_curve': yield_analysis,
        'credit': credit_analysis,
        'dollar': dollar_analysis,
        'breadth': breadth_analysis,
        'commodities': commodity_analysis,
        'sectors': sector_analysis,
        'raw_prices': {k: round(v, 4) for k, v in latest_prices.items()}
    }
    
    # Save
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    with open(OUTPUT_PATH, 'w') as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    
    # Save to history
    save_history(history, output)
    
    print(f"\nSaved to: {OUTPUT_PATH}")
    print(f"History entries: {len(history) + 1}")

if __name__ == '__main__':
    main()
