#!/usr/bin/env python3
"""
Google Trends keyword monitor via pytrends.
Tracks keywords from supply_chain_graph.json and detects search volume spikes.
"""
import json
import os
import time
from datetime import datetime

GRAPH_PATH = '/data/workspace/scripts/supply_chain_graph.json'
OUTPUT_PATH = '/data/workspace/data/keyword_trends.json'

# Fallback keywords if graph not available
FALLBACK_KEYWORDS = [
    'NVIDIA GPU', 'TSMC', 'AI chip', 'semiconductor shortage',
    'ChatGPT', 'data center', 'tariff chip', 'Taiwan semiconductor',
    'NVDA stock', 'AMD GPU',
]


def load_keywords_from_graph(graph_path=GRAPH_PATH):
    """Extract keywords from supply_chain_graph.json."""
    keywords = set()
    try:
        with open(graph_path, 'r') as f:
            graph = json.load(f)
        companies = graph.get('companies', {})
        for ticker, data in companies.items():
            kws = data.get('keywords', [])
            for kw in kws:
                # Filter: use English keywords under 100 chars, skip pure Chinese
                if kw and len(kw) < 80 and any(c.isascii() and c.isalpha() for c in kw):
                    keywords.add(kw)
        print(f'  📚 從供應鏈圖載入 {len(keywords)} 個關鍵字')
    except Exception as e:
        print(f'  ⚠️ 無法載入圖: {e}')
    return list(keywords) if keywords else FALLBACK_KEYWORDS


def check_trends_batch(keywords_batch, timeframe='now 7-d'):
    """Fetch Google Trends for a batch of up to 5 keywords."""
    try:
        from pytrends.request import TrendReq
        pt = TrendReq(hl='en-US', tz=0, timeout=(5, 15), retries=2, backoff_factor=1.5)
        pt.build_payload(keywords_batch, timeframe=timeframe, geo='')
        df = pt.interest_over_time()
        time.sleep(2)  # Rate limit respect
        if df is None or df.empty:
            return {}
        result = {}
        for kw in keywords_batch:
            if kw in df.columns:
                vals = df[kw].tolist()
                if vals:
                    latest = vals[-1]
                    avg = sum(vals) / len(vals) if vals else 0
                    peak = max(vals)
                    spike_ratio = latest / avg if avg > 0 else 1.0
                    result[kw] = {
                        'latest': latest,
                        'avg_7d': round(avg, 1),
                        'peak_7d': peak,
                        'spike_ratio': round(spike_ratio, 2),
                        'is_spike': spike_ratio > 1.8 and latest > 20,
                        'trend': 'rising' if len(vals) > 3 and vals[-1] > vals[-4] else 'falling',
                    }
        return result
    except Exception as e:
        return {'_error': str(e)[:100]}


def run_keyword_monitor(max_keywords=30):
    """Main function: load keywords, check trends, save results."""
    print(f'🔍 關鍵字監控啟動 — {datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")}')

    # Load keywords
    all_keywords = load_keywords_from_graph()
    # Prioritize shorter, more searchable keywords
    all_keywords = sorted(set(all_keywords), key=len)[:max_keywords]
    print(f'  🎯 分析關鍵字: {len(all_keywords)} 個')

    # Check if pytrends available
    try:
        from pytrends.request import TrendReq
        has_pytrends = True
    except ImportError:
        has_pytrends = False
        print('  ⚠️ pytrends 未安裝，使用模擬模式')

    all_trends = {}
    spikes = []
    errors = []

    if has_pytrends:
        # Process in batches of 5 (pytrends limit)
        batch_size = 5
        for i in range(0, len(all_keywords), batch_size):
            batch = all_keywords[i:i + batch_size]
            print(f'  📊 批次 {i//batch_size + 1}: {batch}')
            result = check_trends_batch(batch)
            if '_error' in result:
                errors.append({'batch': batch, 'error': result['_error']})
                print(f'    ⚠️ 錯誤: {result["_error"][:60]}')
                time.sleep(3)  # Extra delay on error
                continue
            all_trends.update(result)
            # Find spikes
            for kw, data in result.items():
                if data.get('is_spike'):
                    spikes.append({
                        'keyword': kw,
                        'spike_ratio': data['spike_ratio'],
                        'latest': data['latest'],
                        'avg': data['avg_7d'],
                    })
                    print(f'    🔥 訊號: "{kw}" 搜尋量爆增 {data["spike_ratio"]:.1f}x (最新:{data["latest"]}, 均:{data["avg_7d"]})')
            time.sleep(2)  # Rate limit: 2s between batches
    else:
        # Simulated mode — record keywords but no data
        for kw in all_keywords:
            all_trends[kw] = {'note': 'pytrends not available', 'keyword': kw}

    # Build output
    output = {
        'generated_at': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        'keywords_checked': len(all_keywords),
        'spikes_detected': len(spikes),
        'errors': len(errors),
        'top_spikes': sorted(spikes, key=lambda x: x['spike_ratio'], reverse=True)[:10],
        'trends': all_trends,
        'keywords_analyzed': all_keywords,
    }

    # Save
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    with open(OUTPUT_PATH, 'w') as f:
        json.dump(output, f, indent=2, ensure_ascii=False)

    print(f'\n  💾 趨勢資料存至: {OUTPUT_PATH}')
    print(f'  🔥 訊號: {len(spikes)} 個搜尋量爆增 | ⚠️ 錯誤: {len(errors)} 批次')

    if spikes:
        print('  🔥 熱門搜尋:')
        for s in spikes[:5]:
            print(f'    • "{s["keyword"]}": {s["spike_ratio"]:.1f}x 均量')

    return output


if __name__ == '__main__':
    run_keyword_monitor()
