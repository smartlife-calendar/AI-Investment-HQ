#!/usr/bin/env python3
"""
influence_scorer.py - Data-driven influence evaluation
Measures influence by ACTUAL market impact, not subjective judgment.

Scoring dimensions:
1. News Volume (新聞量) — How often are they in the news?
2. Market Reaction (市場反應) — When they speak, do prices move?
3. Sector Breadth (影響廣度) — How many sectors/tickers affected?
4. Persistence (持續性) — Does the impact last or fade in hours?

Output: influence_scores.json with ranked figures + recommended review frequency
"""
import json, os, time
from datetime import datetime, timedelta
from collections import Counter

try:
    import requests
    import yfinance as yf
    from xml.etree import ElementTree
except ImportError:
    pass

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, '..', 'data')

def load_config():
    path = os.path.join(DATA_DIR, 'tracking_config.json')
    with open(path) as f:
        return json.load(f)

def measure_news_volume(search_term, days=7):
    """Count news articles mentioning this person/topic."""
    try:
        url = f'https://news.google.com/rss/search?q="{search_term.replace(" ", "+")}"+when:{days}d&hl=en-US&gl=US&ceid=US:en'
        resp = requests.get(url, timeout=10)
        if resp.status_code != 200:
            return 0
        root = ElementTree.fromstring(resp.content)
        return len(root.findall('.//item'))
    except Exception:
        return 0

def measure_market_reaction(tickers, days=5):
    """Measure average absolute price movement of associated tickers."""
    if not tickers:
        return 0
    
    total_move = 0
    count = 0
    
    for ticker in tickers[:5]:
        try:
            stock = yf.Ticker(ticker)
            hist = stock.history(period=f'{days}d')
            if hist is not None and len(hist) >= 2:
                # Average daily absolute % change
                returns = hist['Close'].pct_change().abs().mean()
                total_move += float(returns)
                count += 1
        except Exception:
            continue
        time.sleep(0.3)
    
    return (total_move / count * 100) if count > 0 else 0  # As percentage

def score_figure(fig, news_volume, market_reaction):
    """Calculate composite influence score (0-100)."""
    # News Volume Score (0-30)
    # 0-5 articles = low, 50+ = max
    news_score = min(30, news_volume * 0.6)
    
    # Market Reaction Score (0-30)
    # Avg daily move: 0.5% = normal, 2%+ = high impact
    reaction_score = min(30, market_reaction * 15)
    
    # Sector Breadth Score (0-20)
    primary = len(fig.get('primary_tickers', []))
    secondary = len(fig.get('secondary_tickers', []))
    themes = len(fig.get('themes', []))
    breadth_score = min(20, (primary * 4 + secondary * 2 + themes * 3))
    
    # Role Weight (0-20)
    role_weights = {
        '美國總統': 20, '聯準會主席': 20, '財政部長': 18,
        '商務部長': 15, 'CEO': 10, '基金經理': 8,
    }
    role_score = 0
    for role in fig.get('current_roles', []):
        for key, weight in role_weights.items():
            if key in role:
                role_score = max(role_score, weight)
                break
        if 'CEO' in role:
            role_score = max(role_score, 10)
    
    total = news_score + reaction_score + breadth_score + role_score
    return {
        'total': round(min(100, total), 1),
        'news_volume': round(news_score, 1),
        'market_reaction': round(reaction_score, 1),
        'breadth': round(breadth_score, 1),
        'role_weight': round(role_score, 1),
    }

def determine_review_frequency(scores, news_heat_data):
    """Determine how often we should review based on event velocity."""
    # Calculate event velocity (events per day)
    total_news = sum(s.get('raw_news_volume', 0) for s in scores.values())
    avg_daily = total_news / 7  # Based on 7-day lookback
    
    # Count high-severity findings from recent days
    archive_dir = os.path.join(DATA_DIR, 'findings_archive')
    high_count = 0
    if os.path.exists(archive_dir):
        for fname in os.listdir(archive_dir):
            try:
                with open(os.path.join(archive_dir, fname)) as f:
                    data = json.load(f)
                high_count += sum(1 for f in data.get('findings', []) if f.get('severity') == 'high')
            except Exception:
                pass
    
    # Decision matrix
    if avg_daily > 200 or high_count > 10:
        return {
            'frequency': 'weekly',
            'interval_days': 7,
            'reason': f'高事件密度（日均 {avg_daily:.0f} 則新聞，{high_count} 個重大發現）',
            'model': 'claude-sonnet-4-20250514',
        }
    elif avg_daily > 80 or high_count > 5:
        return {
            'frequency': 'biweekly',
            'interval_days': 14,
            'reason': f'中等事件密度（日均 {avg_daily:.0f} 則新聞，{high_count} 個重大發現）',
            'model': 'claude-sonnet-4-20250514',
        }
    else:
        return {
            'frequency': 'monthly',
            'interval_days': 30,
            'reason': f'正常事件密度（日均 {avg_daily:.0f} 則新聞，{high_count} 個重大發現）',
            'model': 'claude-sonnet-4-20250514',
        }

def run_scoring():
    """Score all active figures and determine review frequency."""
    config = load_config()
    figures = config.get('key_figures', {})
    active = {k: v for k, v in figures.items() if v.get('status') == 'active'}
    
    print(f"Scoring {len(active)} active figures...")
    
    scores = {}
    for key, fig in active.items():
        name = fig.get('name', key)
        search = fig.get('search_terms', [name])[0]
        tickers = fig.get('primary_tickers', []) + fig.get('secondary_tickers', [])
        
        print(f"  {fig.get('zh', name)}...", end=' ', flush=True)
        
        news_vol = measure_news_volume(search)
        mkt_react = measure_market_reaction(fig.get('primary_tickers', []))
        score = score_figure(fig, news_vol, mkt_react)
        score['raw_news_volume'] = news_vol
        score['raw_market_reaction'] = round(mkt_react, 3)
        
        scores[key] = score
        
        level = '🔴' if score['total'] >= 60 else '🟡' if score['total'] >= 30 else '⚪'
        print(f"{level} {score['total']} (news={news_vol}, react={mkt_react:.2f}%)")
        
        time.sleep(0.5)
    
    # Determine review frequency
    freq = determine_review_frequency(scores, {})
    
    # Rank by influence
    ranked = sorted(scores.items(), key=lambda x: x[1]['total'], reverse=True)
    
    # Save results
    result = {
        'generated_at': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        'review_frequency': freq,
        'ranked_figures': [
            {
                'key': key,
                'name': active[key].get('name', key),
                'zh': active[key].get('zh', key),
                'roles': active[key].get('current_roles', []),
                'score': score,
            }
            for key, score in ranked
        ],
        'recommendations': {
            'top_tier': [k for k, s in ranked if s['total'] >= 60],
            'mid_tier': [k for k, s in ranked if 30 <= s['total'] < 60],
            'low_tier': [k for k, s in ranked if s['total'] < 30],
            'consider_deactivate': [k for k, s in ranked if s['total'] < 15],
        }
    }
    
    output_path = os.path.join(DATA_DIR, 'influence_scores.json')
    with open(output_path, 'w') as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    
    # Update config with recommended review schedule
    config['_meta']['recommended_review'] = freq
    next_review = (datetime.utcnow() + timedelta(days=freq['interval_days'])).strftime('%Y-%m-%d')
    config['_meta']['next_review'] = next_review
    
    with open(os.path.join(DATA_DIR, 'tracking_config.json'), 'w') as f:
        json.dump(config, f, indent=2, ensure_ascii=False)
    
    return result

def main():
    print(f"{'='*60}")
    print(f"📊 StockIQ 影響力評估")
    print(f"{'='*60}")
    
    result = run_scoring()
    
    if result:
        freq = result['review_frequency']
        print(f"\n{'='*60}")
        print(f"📋 影響力排名")
        print(f"{'='*60}")
        
        for i, fig in enumerate(result['ranked_figures'], 1):
            s = fig['score']
            level = '🔴' if s['total'] >= 60 else '🟡' if s['total'] >= 30 else '⚪'
            roles = ', '.join(fig.get('roles', []))
            print(f"  {i}. {level} {fig['zh']}（{roles}）— {s['total']} 分")
            print(f"     新聞量={s['news_volume']:.0f} 市場反應={s['market_reaction']:.0f} "
                  f"廣度={s['breadth']:.0f} 角色={s['role_weight']:.0f}")
        
        print(f"\n📅 建議檢討頻率: {freq['frequency']}（每 {freq['interval_days']} 天）")
        print(f"   原因: {freq['reason']}")
        print(f"   使用模型: {freq['model']}")
        
        recs = result['recommendations']
        if recs.get('consider_deactivate'):
            names = [result['ranked_figures'][i]['zh'] for i, (k, s) 
                    in enumerate(sorted(result['ranked_figures'], key=lambda x: x['score']['total']))
                    if k in recs['consider_deactivate']]
            print(f"\n⚠️ 考慮停用（影響力 <15）: {', '.join(str(x) for x in recs['consider_deactivate'])}")

if __name__ == '__main__':
    main()
