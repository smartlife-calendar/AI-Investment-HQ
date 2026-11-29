#!/usr/bin/env python3
"""
contradiction_detector.py - Find stories nobody else sees

Core thesis: When different data sources DISAGREE about the same stock,
that disagreement IS the story. And if nobody's written about it yet,
we have an exclusive.

Three types of contradictions:
1. INTRA-STOCK: Same stock, different dimensions disagree
   (short 27% + analyst target +159% + CDS 1314bps)
2. INTRA-SECTOR: Same sector, different stocks diverge
   (OKLO short 23% vs CEG no short — why?)
3. CROSS-MARKET: Different markets disagree about same theme
   (equity says bullish + credit says bearish = someone is wrong)

Output: Original analysis articles that nobody else has written.
"""
import json, os, time
from datetime import datetime
from collections import defaultdict

try:
    import requests
    import yfinance as yf
    from xml.etree import ElementTree
except ImportError:
    pass

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, '..', 'data')

def load_json(name):
    path = os.path.join(DATA_DIR, name)
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return None

def check_novelty(query):
    """Check if anyone has written about this."""
    try:
        url = f'https://news.google.com/rss/search?q={query.replace(" ", "+")}+when:30d&hl=en-US&gl=US&ceid=US:en'
        resp = requests.get(url, timeout=10)
        if resp.status_code != 200:
            return -1
        root = ElementTree.fromstring(resp.content)
        return len(root.findall('.//item'))
    except Exception:
        return -1

# ═══════════════════════════════════════════════
# TYPE 1: INTRA-STOCK CONTRADICTIONS
# ═══════════════════════════════════════════════

def detect_intrastock(facts):
    """Find stocks where different data dimensions disagree."""
    
    # Build per-ticker dimension map
    ticker_data = defaultdict(lambda: {
        'bearish': [], 'bullish': [], 'neutral': [],
        'dimensions': set()
    })
    
    for fact in facts:
        for ticker in fact.get('tickers', []):
            ftype = fact.get('type', '')
            
            # Classify direction
            if ftype == 'short_interest':
                pct = fact.get('short_pct_float', 0)
                if pct > 15:
                    ticker_data[ticker]['bearish'].append({
                        'dim': '做空',
                        'value': f'{pct}% float shorted',
                        'source': 'Yahoo Finance',
                        'weight': min(1.0, pct / 30),
                    })
                    ticker_data[ticker]['dimensions'].add('short_interest')
                    
            elif ftype == 'analyst_consensus':
                upside = fact.get('upside_pct', 0)
                rec = fact.get('recommendation', '')
                if upside > 30:
                    ticker_data[ticker]['bullish'].append({
                        'dim': '分析師目標價',
                        'value': f'+{upside:.0f}% upside, {rec}',
                        'source': 'Yahoo Finance (analyst consensus)',
                        'weight': min(1.0, upside / 100),
                    })
                    ticker_data[ticker]['dimensions'].add('analyst_target')
                elif upside < -10:
                    ticker_data[ticker]['bearish'].append({
                        'dim': '分析師目標價',
                        'value': f'{upside:.0f}% downside',
                        'source': 'Yahoo Finance',
                        'weight': min(1.0, abs(upside) / 50),
                    })
                    ticker_data[ticker]['dimensions'].add('analyst_target')
                    
            elif ftype == 'credit_risk':
                cds = fact.get('quantified', {}).get('value', 0)
                if cds > 500:
                    ticker_data[ticker]['bearish'].append({
                        'dim': '信用市場(CDS)',
                        'value': f'CDS {cds} bps — 困境區間',
                        'source': 'S&P/Reuters',
                        'weight': min(1.0, cds / 1500),
                    })
                    ticker_data[ticker]['dimensions'].add('credit')
                elif fact.get('quantified', {}).get('key_metric') == 'leverage_ratio':
                    lev = fact['quantified']['value']
                    if lev > 10:
                        ticker_data[ticker]['bearish'].append({
                            'dim': '財務槓桿',
                            'value': f'{lev}x leverage',
                            'source': 'SEC 10-Q XBRL',
                            'weight': min(1.0, lev / 40),
                        })
                        ticker_data[ticker]['dimensions'].add('leverage')
                        
            elif ftype == 'insider_trade':
                action = fact.get('action', '')
                if action == 'buy':
                    ticker_data[ticker]['bullish'].append({
                        'dim': '內部人交易',
                        'value': 'Insider buying',
                        'source': 'SEC Form 4',
                        'weight': 0.7,
                    })
                    ticker_data[ticker]['dimensions'].add('insider')
                elif action == 'sell':
                    ticker_data[ticker]['bearish'].append({
                        'dim': '內部人交易',
                        'value': 'Insider selling',
                        'source': 'SEC Form 4',
                        'weight': 0.5,
                    })
                    ticker_data[ticker]['dimensions'].add('insider')
                    
            elif ftype == 'guidance':
                ticker_data[ticker]['bullish'].append({
                    'dim': '公司指引',
                    'value': fact.get('summary_zh', 'Guidance raised'),
                    'source': 'Earnings call',
                    'weight': 0.6,
                })
                ticker_data[ticker]['dimensions'].add('guidance')
                
            elif ftype == 'buyback':
                ticker_data[ticker]['bullish'].append({
                    'dim': '回購',
                    'value': fact.get('summary_zh', 'Share buyback'),
                    'source': 'Company announcement',
                    'weight': 0.5,
                })
                ticker_data[ticker]['dimensions'].add('buyback')
                
            elif ftype in ('funding_event', 'deal'):
                tags = fact.get('tags', [])
                if any(t in tags for t in ['convertible', 'atm', 'desperate_funding', 'failed_auction']):
                    ticker_data[ticker]['bearish'].append({
                        'dim': '資金動態',
                        'value': fact.get('summary_zh', ''),
                        'source': fact.get('source', ''),
                        'weight': 0.6,
                    })
                    ticker_data[ticker]['dimensions'].add('funding')
                    
            elif ftype == 'institutional_flow':
                tags = fact.get('tags', [])
                if 'vulture' in tags or 'deleveraging' in tags:
                    ticker_data[ticker]['bearish'].append({
                        'dim': '機構動向',
                        'value': fact.get('summary_zh', ''),
                        'source': fact.get('source_type', ''),
                        'weight': 0.7,
                    })
                    ticker_data[ticker]['dimensions'].add('institutional')
    
    # Find contradictions
    contradictions = []
    
    for ticker, data in ticker_data.items():
        bearish = data['bearish']
        bullish = data['bullish']
        dims = data['dimensions']
        
        if len(bearish) >= 1 and len(bullish) >= 1 and len(dims) >= 2:
            # Calculate contradiction intensity
            bear_weight = sum(b['weight'] for b in bearish) / len(bearish)
            bull_weight = sum(b['weight'] for b in bullish) / len(bullish)
            intensity = min(bear_weight, bull_weight) * len(dims)
            
            contradictions.append({
                'type': 'intra_stock',
                'ticker': ticker,
                'intensity': round(intensity, 2),
                'bearish_dims': len(bearish),
                'bullish_dims': len(bullish),
                'total_dims': len(dims),
                'bearish': bearish,
                'bullish': bullish,
                'dimensions': list(dims),
            })
    
    contradictions.sort(key=lambda x: -x['intensity'])
    return contradictions


# ═══════════════════════════════════════════════
# TYPE 2: INTRA-SECTOR CONTRADICTIONS
# ═══════════════════════════════════════════════

SECTORS = {
    'ai_gpu': {
        'zh': 'AI/GPU',
        'tickers': ['NVDA', 'AMD', 'AVGO', 'MRVL', 'TSM'],
    },
    'ai_infra': {
        'zh': 'AI基建/伺服器',
        'tickers': ['CRWV', 'SMCI', 'DELL', 'HPE', 'VRT'],
    },
    'nuclear': {
        'zh': '核能',
        'tickers': ['OKLO', 'SMR', 'CEG', 'VST'],
    },
    'memory': {
        'zh': '記憶體',
        'tickers': ['MU', 'WDC'],
    },
    'semi_equip': {
        'zh': '半導體設備',
        'tickers': ['ASML', 'AMAT', 'LRCX', 'KLAC'],
    },
    'cloud': {
        'zh': '雲端/AI平台',
        'tickers': ['MSFT', 'GOOG', 'AMZN', 'META', 'ORCL'],
    },
}

def detect_intrasector(facts):
    """Find sectors where stocks in the same group diverge."""
    
    # Build per-ticker metrics
    ticker_metrics = {}
    for fact in facts:
        for ticker in fact.get('tickers', []):
            if ticker not in ticker_metrics:
                ticker_metrics[ticker] = {}
            
            if fact['type'] == 'short_interest':
                ticker_metrics[ticker]['short_pct'] = fact.get('short_pct_float', 0)
            elif fact['type'] == 'analyst_consensus':
                ticker_metrics[ticker]['upside_pct'] = fact.get('upside_pct', 0)
                ticker_metrics[ticker]['recommendation'] = fact.get('recommendation', '')
            elif fact['type'] == 'credit_risk':
                cds = fact.get('quantified', {}).get('value', 0)
                if fact.get('quantified', {}).get('key_metric') == 'cds_5y_bps':
                    ticker_metrics[ticker]['cds'] = cds
    
    contradictions = []
    
    for sector_key, sector in SECTORS.items():
        tickers_in_sector = [t for t in sector['tickers'] if t in ticker_metrics]
        
        if len(tickers_in_sector) < 2:
            continue
        
        # Compare key metrics within sector
        shorts = {t: ticker_metrics[t].get('short_pct', 0) for t in tickers_in_sector}
        upsides = {t: ticker_metrics[t].get('upside_pct', 0) for t in tickers_in_sector}
        
        # Find outliers — who's most shorted? who has biggest upside gap?
        if shorts:
            max_short = max(shorts.items(), key=lambda x: x[1])
            min_short = min(shorts.items(), key=lambda x: x[1])
            
            if max_short[1] > 10 and max_short[1] - min_short[1] > 10:
                contradictions.append({
                    'type': 'intra_sector',
                    'sector': sector['zh'],
                    'sector_key': sector_key,
                    'metric': 'short_interest',
                    'outlier': max_short[0],
                    'outlier_value': max_short[1],
                    'baseline': min_short[0],
                    'baseline_value': min_short[1],
                    'spread': max_short[1] - min_short[1],
                    'all_values': shorts,
                    'question_zh': f'為什麼同是{sector["zh"]}，{max_short[0]} 被做空 {max_short[1]}% 而 {min_short[0]} 只有 {min_short[1]}%？',
                })
        
        if upsides:
            max_up = max(upsides.items(), key=lambda x: x[1])
            min_up = min(upsides.items(), key=lambda x: x[1])
            
            if max_up[1] - min_up[1] > 50:
                contradictions.append({
                    'type': 'intra_sector',
                    'sector': sector['zh'],
                    'sector_key': sector_key,
                    'metric': 'analyst_upside',
                    'outlier': max_up[0],
                    'outlier_value': max_up[1],
                    'baseline': min_up[0],
                    'baseline_value': min_up[1],
                    'spread': max_up[1] - min_up[1],
                    'all_values': upsides,
                    'question_zh': f'{sector["zh"]}板塊：分析師最看好 {max_up[0]}(+{max_up[1]:.0f}%)，最不看好 {min_up[0]}(+{min_up[1]:.0f}%) — 分歧 {max_up[1]-min_up[1]:.0f}%',
                })
    
    return contradictions


# ═══════════════════════════════════════════════
# TYPE 3: CROSS-MARKET CONTRADICTIONS
# ═══════════════════════════════════════════════

def detect_crossmarket(facts):
    """Find contradictions between equity, credit, and macro signals."""
    
    contradictions = []
    
    # Build signal maps
    equity_signals = {}  # ticker → bullish/bearish based on analyst + guidance
    credit_signals = {}  # ticker → bullish/bearish based on CDS + yield
    flow_signals = {}    # ticker → bullish/bearish based on institutional + short
    
    for fact in facts:
        for ticker in fact.get('tickers', []):
            if fact['type'] == 'analyst_consensus':
                upside = fact.get('upside_pct', 0)
                equity_signals[ticker] = {
                    'direction': 'bullish' if upside > 20 else 'bearish' if upside < -10 else 'neutral',
                    'value': f'+{upside:.0f}%',
                    'source': 'analyst consensus',
                }
            elif fact['type'] == 'guidance':
                equity_signals[ticker] = {
                    'direction': 'bullish',
                    'value': fact.get('summary_zh', ''),
                    'source': 'company guidance',
                }
            elif fact['type'] == 'credit_risk':
                cds = fact.get('quantified', {}).get('value', 0)
                km = fact.get('quantified', {}).get('key_metric', '')
                if km == 'cds_5y_bps' and cds > 300:
                    credit_signals[ticker] = {
                        'direction': 'bearish',
                        'value': f'CDS {cds} bps',
                        'source': 'credit market',
                    }
                elif 'yield' in km and cds > 0.1:
                    credit_signals[ticker] = {
                        'direction': 'bearish',
                        'value': f'yield {cds*100:.0f}%' if cds < 1 else str(cds),
                        'source': 'bond market',
                    }
            elif fact['type'] == 'short_interest':
                pct = fact.get('short_pct_float', 0)
                if pct > 10:
                    flow_signals[ticker] = {
                        'direction': 'bearish',
                        'value': f'{pct}% shorted',
                        'source': 'short interest data',
                    }
            elif fact['type'] == 'institutional_flow':
                tags = fact.get('tags', [])
                if 'vulture' in tags or 'deleveraging' in tags:
                    flow_signals[ticker] = {
                        'direction': 'bearish',
                        'value': fact.get('summary_zh', ''),
                        'source': 'institutional flow',
                    }
    
    # Find tickers where equity says X but credit/flow says opposite
    all_tickers = set(equity_signals) | set(credit_signals) | set(flow_signals)
    
    for ticker in all_tickers:
        eq = equity_signals.get(ticker, {})
        cr = credit_signals.get(ticker, {})
        fl = flow_signals.get(ticker, {})
        
        markets = []
        if eq: markets.append(('股票市場(分析師)', eq))
        if cr: markets.append(('信用市場(CDS/債券)', cr))
        if fl: markets.append(('籌碼面(做空/機構)', fl))
        
        if len(markets) < 2:
            continue
        
        directions = set(m[1]['direction'] for m in markets if m[1].get('direction') != 'neutral')
        
        if 'bullish' in directions and 'bearish' in directions:
            bullish_markets = [(n, s) for n, s in markets if s['direction'] == 'bullish']
            bearish_markets = [(n, s) for n, s in markets if s['direction'] == 'bearish']
            
            contradictions.append({
                'type': 'cross_market',
                'ticker': ticker,
                'bullish': [{
                    'market': n,
                    'value': s['value'],
                    'source': s['source'],
                } for n, s in bullish_markets],
                'bearish': [{
                    'market': n,
                    'value': s['value'],
                    'source': s['source'],
                } for n, s in bearish_markets],
                'question_zh': f'{ticker}：{" + ".join(n for n,_ in bullish_markets)} 看多 vs {" + ".join(n for n,_ in bearish_markets)} 看空 — 誰會先投降？',
            })
    
    return contradictions


# ═══════════════════════════════════════════════
# GENERATE ORIGINAL ANALYSIS
# ═══════════════════════════════════════════════

def generate_analysis(all_contradictions):
    """Turn contradictions into publishable original analysis."""
    analyses = []
    
    for c in all_contradictions:
        ticker = c.get('ticker', c.get('outlier', '?'))
        ctype = c['type']
        
        # Build search query for novelty check
        if ctype == 'intra_stock':
            query = f'{ticker} short interest analyst target contradiction'
        elif ctype == 'intra_sector':
            query = f'{c["sector"]} {c["outlier"]} vs {c["baseline"]} diverge'
        elif ctype == 'cross_market':
            query = f'{ticker} equity credit divergence contradiction'
        else:
            query = f'{ticker} market contradiction'
        
        novelty_count = check_novelty(query)
        time.sleep(0.5)
        
        is_novel = novelty_count == 0
        novelty_zh = '🟢 獨家（0 篇相關報導）' if novelty_count == 0 else \
                     f'🟡 少量（{novelty_count} 篇）' if novelty_count < 5 else \
                     f'🟠 已有報導（{novelty_count} 篇）'
        
        analysis = {
            **c,
            'novelty_count': novelty_count,
            'novelty_zh': novelty_zh,
            'is_original': is_novel,
            'publishable': is_novel or novelty_count < 5,
        }
        
        analyses.append(analysis)
    
    # Sort: most original first
    analyses.sort(key=lambda a: (0 if a['is_original'] else 1, -a.get('intensity', 0)))
    
    return analyses


def run():
    print(f"{'='*60}")
    print(f"💡 StockIQ 矛盾偵測器 — 找到沒人寫過的故事")
    print(f"{'='*60}")
    print(f"Time: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}\n")
    
    db = load_json('factdb.json')
    if not db:
        print("❌ factdb.json not found")
        return
    
    facts = db.get('facts', [])
    print(f"📦 載入 {len(facts)} 筆事實\n")
    
    # Detect all three types
    print("🔍 Type 1: 個股多維矛盾...")
    intra_stock = detect_intrastock(facts)
    print(f"   → {len(intra_stock)} 個矛盾")
    
    print("🔍 Type 2: 板塊內部分歧...")
    intra_sector = detect_intrasector(facts)
    print(f"   → {len(intra_sector)} 個分歧")
    
    print("🔍 Type 3: 跨市場矛盾...")
    cross_market = detect_crossmarket(facts)
    print(f"   → {len(cross_market)} 個跨市場矛盾")
    
    all_contradictions = intra_stock + intra_sector + cross_market
    
    if not all_contradictions:
        print("\n✅ 無重大矛盾。市場觀點一致。")
        return
    
    # Check novelty
    print(f"\n📰 新穎度驗證（{len(all_contradictions)} 個發現）...")
    analyses = generate_analysis(all_contradictions)
    
    # Output
    originals = [a for a in analyses if a['is_original']]
    semi_originals = [a for a in analyses if not a['is_original'] and a['publishable']]
    
    print(f"\n{'='*60}")
    print(f"📊 結果")
    print(f"{'='*60}")
    print(f"🟢 獨家發現（0 篇報導）: {len(originals)}")
    print(f"🟡 半獨家（<5 篇）: {len(semi_originals)}")
    print(f"🟠 已有報導: {len(analyses) - len(originals) - len(semi_originals)}")
    
    for a in analyses:
        print(f"\n{'─'*50}")
        emoji = '🟢' if a['is_original'] else '🟡' if a['publishable'] else '🟠'
        print(f"{emoji} {a['novelty_zh']}")
        
        if a['type'] == 'intra_stock':
            print(f"📌 {a['ticker']} 多維矛盾（強度 {a['intensity']}）")
            print(f"   🔴 利空({a['bearish_dims']}維):")
            for b in a['bearish'][:3]:
                print(f"      · {b['dim']}: {b['value']}")
            print(f"   🟢 利多({a['bullish_dims']}維):")
            for b in a['bullish'][:3]:
                print(f"      · {b['dim']}: {b['value']}")
                
        elif a['type'] == 'intra_sector':
            print(f"📌 {a['sector']} 板塊分歧")
            print(f"   {a['question_zh']}")
            if a.get('all_values'):
                for t, v in sorted(a['all_values'].items(), key=lambda x: -x[1]):
                    bar = '█' * int(v / 5) if v > 0 else ''
                    print(f"      {t:6s}: {v:6.1f}% {bar}")
                    
        elif a['type'] == 'cross_market':
            print(f"📌 {a['ticker']} 跨市場矛盾")
            print(f"   {a['question_zh']}")
    
    # Save
    output = {
        'generated_at': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        'total_contradictions': len(analyses),
        'originals': len(originals),
        'analyses': analyses,
    }
    
    output_path = os.path.join(DATA_DIR, 'contradictions.json')
    with open(output_path, 'w') as f:
        json.dump(output, f, indent=2, ensure_ascii=False, default=str)
    
    print(f"\n💾 儲存至 {output_path}")

if __name__ == '__main__':
    run()
