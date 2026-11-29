#!/usr/bin/env python3
"""
story_discovery.py - Autonomous story/anomaly detection engine
Scans all tracked companies for anomalies, traces supply chain connections,
and generates story seeds for further analysis.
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
GRAPH_PATH = os.path.join(SCRIPT_DIR, 'supply_chain_graph.json')
BASELINE_PATH = os.path.join(SCRIPT_DIR, '..', 'data', 'baselines.json')
OUTPUT_PATH = os.path.join(SCRIPT_DIR, '..', 'data', 'story_seeds.json')
NARRATIVE_DIR = os.path.join(SCRIPT_DIR, '..', 'narratives', 'active')

def load_graph():
    with open(GRAPH_PATH) as f:
        return json.load(f)

def load_baselines():
    if not os.path.exists(BASELINE_PATH):
        print("WARNING: No baselines found. Run baseline_collector.py first.")
        return {}
    with open(BASELINE_PATH) as f:
        data = json.load(f)
    return data.get('baselines', {})

def get_related_tickers(graph, ticker):
    """Find all companies related to a ticker via supply chain."""
    related = set()
    company = graph['companies'].get(ticker, {})
    
    for rel_type in ['suppliers', 'customers', 'competitors', 'investees']:
        for rel in company.get(rel_type, []):
            related.add(rel['t'])
    
    # Also find companies that list this ticker as supplier/customer
    for t, info in graph['companies'].items():
        if t == ticker:
            continue
        for rel_type in ['suppliers', 'customers', 'competitors', 'investees']:
            for rel in info.get(rel_type, []):
                if rel['t'] == ticker:
                    related.add(t)
    
    return list(related)

def get_chain_membership(graph, ticker):
    """Find which supply chains this ticker belongs to."""
    chains = []
    for chain_id, chain in graph.get('chains', {}).items():
        for layer in chain.get('layers', []):
            if ticker in layer.get('tickers', []):
                chains.append({
                    'chain': chain_id,
                    'chain_name': chain.get('name_zh', chain.get('name', '')),
                    'layer': layer.get('name', ''),
                    'layer_name': layer.get('label_zh', '')
                })
    return chains

def detect_anomalies(ticker, baseline):
    """Detect price/volume anomalies for a single ticker."""
    anomalies = []
    
    try:
        stock = yf.Ticker(ticker)
        df = stock.history(period='5d')
        
        if df is None or len(df) < 1:
            return anomalies
        
        latest = df.iloc[-1]
        close = float(latest['Close'])
        volume = int(latest['Volume'])
        
        # Previous close for daily return
        if len(df) >= 2:
            prev_close = float(df.iloc[-2]['Close'])
            daily_return = (close - prev_close) / prev_close
        else:
            daily_return = 0
        
        vol_20d = baseline.get('volatility_20d', 0.02)
        avg_vol = baseline.get('avg_volume_20d', volume)
        
        # 1. Price anomaly: |daily return| > 2 * 20d volatility
        if vol_20d > 0 and abs(daily_return) > 2 * vol_20d:
            severity = 'high' if abs(daily_return) > 3 * vol_20d else 'medium'
            direction = '📈 暴漲' if daily_return > 0 else '📉 暴跌'
            anomalies.append({
                'type': 'price_anomaly',
                'severity': severity,
                'detail': f"{direction} {daily_return*100:+.1f}% (正常波動 ±{vol_20d*100:.1f}%)",
                'detail_en': f"{'Surge' if daily_return > 0 else 'Plunge'} {daily_return*100:+.1f}% vs normal ±{vol_20d*100:.1f}%",
                'value': round(daily_return, 4),
                'threshold': round(2 * vol_20d, 4)
            })
        
        # 2. Volume anomaly: volume > 2.5x 20d average
        if avg_vol > 0 and volume > 2.5 * avg_vol:
            ratio = volume / avg_vol
            severity = 'high' if ratio > 5 else 'medium'
            anomalies.append({
                'type': 'volume_anomaly',
                'severity': severity,
                'detail': f"成交量 {ratio:.1f}x 平均 ({volume:,} vs avg {avg_vol:,})",
                'detail_en': f"Volume {ratio:.1f}x average ({volume:,} vs avg {avg_vol:,})",
                'value': int(volume),
                'threshold': int(2.5 * avg_vol)
            })
        
        # 3. Multi-day momentum: 5d return > 3 * 20d volatility
        if len(df) >= 5 and vol_20d > 0:
            five_day_return = (close / float(df.iloc[0]['Close'])) - 1
            if abs(five_day_return) > 3 * vol_20d:
                severity = 'high' if abs(five_day_return) > 5 * vol_20d else 'medium'
                anomalies.append({
                    'type': 'momentum_anomaly',
                    'severity': severity,
                    'detail': f"5日累計 {five_day_return*100:+.1f}% (閾值 ±{3*vol_20d*100:.1f}%)",
                    'detail_en': f"5-day return {five_day_return*100:+.1f}% vs threshold ±{3*vol_20d*100:.1f}%",
                    'value': round(five_day_return, 4)
                })
        
        # 4. RSI extreme
        rsi = baseline.get('rsi_14')
        if rsi and (rsi > 80 or rsi < 20):
            severity = 'medium'
            anomalies.append({
                'type': 'rsi_extreme',
                'severity': severity,
                'detail': f"RSI {rsi} ({'超買' if rsi > 80 else '超賣'})",
                'detail_en': f"RSI {rsi} ({'overbought' if rsi > 80 else 'oversold'})",
                'value': rsi
            })
        
        # 5. Near 52-week extreme
        high_52w = baseline.get('high_52w')
        low_52w = baseline.get('low_52w')
        if high_52w and close > 0.97 * high_52w:
            anomalies.append({
                'type': 'near_52w_high',
                'severity': 'low',
                'detail': f"接近52週高點 ${high_52w} (現價 ${close:.2f})",
                'value': close
            })
        elif low_52w and close < 1.03 * low_52w:
            anomalies.append({
                'type': 'near_52w_low',
                'severity': 'medium',
                'detail': f"接近52週低點 ${low_52w} (現價 ${close:.2f})",
                'value': close
            })
        
        # Add current price info
        for a in anomalies:
            a['current_price'] = close
            a['current_volume'] = volume
        
        return anomalies
        
    except Exception as e:
        print(f"  ERROR scanning {ticker}: {e}")
        return anomalies

def check_contagion(graph, baselines, primary_ticker, primary_anomalies):
    """Check if related companies also show anomalies."""
    related = get_related_tickers(graph, primary_ticker)
    contagion = []
    
    for rel_ticker in related:
        if rel_ticker in baselines:
            rel_anomalies = detect_anomalies(rel_ticker, baselines[rel_ticker])
            if rel_anomalies:
                contagion.append({
                    'ticker': rel_ticker,
                    'name': graph['companies'].get(rel_ticker, {}).get('name', rel_ticker),
                    'anomalies': [a['type'] for a in rel_anomalies],
                    'detail': rel_anomalies[0]['detail']
                })
            time.sleep(0.3)
    
    return contagion

def match_keywords(graph, ticker, anomalies):
    """Find relevant keywords for context."""
    company = graph['companies'].get(ticker, {})
    matched = []
    
    # Company-specific keywords
    company_kw = company.get('keywords', [])
    risk_factors = company.get('risk_factors', [])
    
    # Check anomaly type against global keywords
    global_kw = graph.get('keywords_global', {})
    for anom in anomalies:
        atype = anom['type']
        if 'price' in atype or 'momentum' in atype:
            if anom.get('value', 0) < -0.05:
                matched.extend(global_kw.get('market_sentiment', [])[:3])
                matched.extend(global_kw.get('credit_risk', [])[:2])
        if 'volume' in atype:
            matched.extend(['異常交易', 'unusual activity'])
    
    return list(set(matched))

def generate_seed(graph, baselines, ticker, anomalies):
    """Generate a story seed from detected anomalies."""
    company = graph['companies'].get(ticker, {})
    chains = get_chain_membership(graph, ticker)
    
    # Determine overall severity
    severities = [a['severity'] for a in anomalies]
    if 'high' in severities:
        severity = 'high'
    elif 'medium' in severities:
        severity = 'medium'
    else:
        severity = 'low'
    
    # Build trigger description
    triggers = [a['detail'] for a in anomalies]
    trigger_zh = f"{ticker} ({company.get('name_zh', company.get('name', ''))}) — {'; '.join(triggers)}"
    
    # Get related tickers
    related = get_related_tickers(graph, ticker)
    
    # Suggested analysis
    suggestions = []
    for a in anomalies:
        if a['type'] == 'price_anomaly':
            if a['value'] < -0.03:
                suggestions.append("查新聞：為什麼大跌？")
                suggestions.append("查 SEC 8-K：有沒有重大事件？")
                suggestions.append(f"查關聯公司 {', '.join(related[:3])} 是否連動")
            else:
                suggestions.append("查新聞：什麼利多？")
                suggestions.append("查是否板塊輪動帶動")
        if a['type'] == 'volume_anomaly':
            suggestions.append("查 options flow：有沒有大單？")
            suggestions.append("查 Form 4：insider 有沒有交易？")
        if a['type'] == 'rsi_extreme':
            suggestions.append("評估技術面反轉訊號")
    
    if not suggestions:
        suggestions.append("持續觀察，確認是否為趨勢起點")
    
    seed = {
        'id': f"{datetime.utcnow().strftime('%Y-%m-%d')}-{ticker}",
        'timestamp': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        'primary_ticker': ticker,
        'company_name': company.get('name', ticker),
        'company_name_zh': company.get('name_zh', ''),
        'severity': severity,
        'anomalies': anomalies,
        'trigger_zh': trigger_zh,
        'chains': chains,
        'related_tickers': related[:10],
        'keywords_matched': match_keywords(graph, ticker, anomalies),
        'risk_factors': company.get('risk_factors', []),
        'suggested_analysis': suggestions
    }
    
    return seed

def main():
    print(f"=== Story Discovery Engine ===")
    print(f"Time: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}")
    
    graph = load_graph()
    baselines = load_baselines()
    
    if not baselines:
        print("No baselines available. Run baseline_collector.py first.")
        sys.exit(1)
    
    tickers = sorted(baselines.keys())
    print(f"Scanning {len(tickers)} tickers for anomalies...")
    
    all_seeds = []
    
    for i, ticker in enumerate(tickers):
        baseline = baselines[ticker]
        anomalies = detect_anomalies(ticker, baseline)
        
        if anomalies:
            # Only generate seeds for medium+ severity
            max_severity = max(a['severity'] for a in anomalies)
            if max_severity in ('high', 'medium'):
                seed = generate_seed(graph, baselines, ticker, anomalies)
                all_seeds.append(seed)
                print(f"  🔍 [{max_severity.upper()}] {seed['trigger_zh']}")
        
        # Rate limiting
        if i % 10 == 9:
            time.sleep(1)
    
    # Sort by severity
    severity_order = {'high': 0, 'medium': 1, 'low': 2}
    all_seeds.sort(key=lambda s: severity_order.get(s['severity'], 3))
    
    # Check contagion for high-severity seeds
    print(f"\nChecking contagion for {sum(1 for s in all_seeds if s['severity'] == 'high')} high-severity seeds...")
    for seed in all_seeds:
        if seed['severity'] == 'high':
            contagion = check_contagion(graph, baselines, seed['primary_ticker'], seed['anomalies'])
            seed['contagion'] = contagion
            if contagion:
                print(f"  ⚠️ {seed['primary_ticker']} contagion: {', '.join(c['ticker'] for c in contagion)}")
    
    # Save
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    output = {
        'generated_at': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        'total_scanned': len(tickers),
        'seeds_found': len(all_seeds),
        'high_severity': sum(1 for s in all_seeds if s['severity'] == 'high'),
        'medium_severity': sum(1 for s in all_seeds if s['severity'] == 'medium'),
        'seeds': all_seeds
    }
    
    with open(OUTPUT_PATH, 'w') as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    
    print(f"\n=== Results ===")
    print(f"Total seeds: {len(all_seeds)} (🔴 {output['high_severity']} high, 🟡 {output['medium_severity']} medium)")
    print(f"Saved to: {OUTPUT_PATH}")
    
    # Print summary for top stories
    if all_seeds:
        print(f"\n=== Top Stories ===")
        for seed in all_seeds[:10]:
            emoji = '🔴' if seed['severity'] == 'high' else '🟡'
            print(f"{emoji} {seed['trigger_zh']}")
            if seed.get('chains'):
                print(f"   產業鏈：{seed['chains'][0]['chain_name']} → {seed['chains'][0]['layer_name']}")
            if seed.get('related_tickers'):
                print(f"   關聯：{', '.join(seed['related_tickers'][:5])}")
            if seed.get('contagion'):
                print(f"   ⚠️ 連動異常：{', '.join(c['ticker'] for c in seed['contagion'])}")

if __name__ == '__main__':
    main()
