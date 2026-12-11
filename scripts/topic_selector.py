#!/usr/bin/env python3
"""
StockIQ 題材篩選器 — 自動化選題邏輯

從 newsroom findings 中選出當天最值得寫的故事。
規則寫死，不靠 LLM 判斷「什麼重要」。

輸出: topic_selection.json
"""

import json, os, sys
from datetime import datetime, timezone
from collections import Counter, defaultdict

def load_findings(path="data/newsroom_report.json"):
    with open(path) as f:
        return json.load(f)

def select_topic(report):
    findings = report.get('findings', [])
    xr = report.get('cross_reference_summary', {})
    
    # ═══════════════════════════════════════
    # Step 1: 建立事實清單
    # ═══════════════════════════════════════
    
    # 所有 ticker 的漲跌
    ticker_changes = {}
    for f in findings:
        data = f.get('data', {})
        ticker = data.get('ticker', data.get('symbol', ''))
        chg = data.get('change_pct', data.get('pct_change'))
        if ticker and chg is not None:
            try:
                ticker_changes[ticker] = float(chg)
            except: pass
    
    # 高嚴重度 findings
    high_sev = [f for f in findings if f.get('severity') in ['high', 'critical']]
    
    # 記者覆蓋密度
    ticker_reporters = defaultdict(set)
    for f in findings:
        data = f.get('data', {})
        ticker = data.get('ticker', data.get('symbol', ''))
        if ticker:
            ticker_reporters[ticker].add(f.get('reporter', ''))
    
    # 交叉印證
    confirmed = set(xr.get('confirmed_tickers', []))
    contradictions = xr.get('contradictions', [])
    
    # VIX
    vix = None
    vix_change = None
    for f in findings:
        data = f.get('data', {})
        if 'vix' in data:
            vix = data['vix']
        if 'vix_pct' in data:
            vix_change = data['vix_pct']
    
    # ═══════════════════════════════════════
    # Step 2: 篩選規則（優先順序）
    # ═══════════════════════════════════════
    
    candidates = []
    
    # Rule 1: 政策衝擊（Fed/關稅/管制）
    policy_findings = [f for f in findings 
                       if f.get('reporter') in ['political', 'events']
                       and any(kw in f.get('title','') for kw in 
                              ['升息','降息','利率','關稅','制裁','管制','出口','禁令'])]
    if policy_findings:
        candidates.append({
            'type': 'policy_shock',
            'priority': 1,
            'title_seed': '政策衝擊',
            'evidence': [f.get('title','') for f in policy_findings],
            'reason': f'{len(policy_findings)} 條政策線同時動'
        })
    
    # Rule 2: 數據矛盾（昨漲今跌 / 板塊分歧）
    if isinstance(contradictions, int):
        contradictions = [] if contradictions == 0 else [f'{contradictions} contradictions']
    if contradictions and len(contradictions) > 0:
        candidates.append({
            'type': 'contradiction',
            'priority': 2,
            'title_seed': '數據矛盾',
            'evidence': contradictions,
            'reason': f'{len(contradictions)} 條矛盾'
        })
    
    # Rule 3: VIX 劇變（>15% 單日變化）
    if vix_change and abs(vix_change) > 15:
        direction = '暴漲' if vix_change > 0 else '暴跌'
        candidates.append({
            'type': 'vix_spike',
            'priority': 3,
            'title_seed': f'VIX {direction}',
            'evidence': [f'VIX {vix} ({vix_change:+.1f}%)'],
            'reason': f'VIX 單日變化 {abs(vix_change):.1f}% 超過 15% 閾值'
        })
    
    # Rule 4: 供應鏈連鎖反應（3+層同向大動）
    # Group changes by supply chain layer
    layer_map = {
        'NVDA': 1, 'AMD': 1, 'INTC': 1, 'ARM': 1, 'AVGO': 1,
        'TSM': 2, 'AMAT': 2, 'LRCX': 2, 'ASML': 2,
        'MU': 3, 'SNDK': 3,
        'DELL': 4, 'SMCI': 4,
        'MSFT': 5, 'GOOG': 5, 'AMZN': 5, 'META': 5,
    }
    layer_avg = defaultdict(list)
    for t, c in ticker_changes.items():
        if t in layer_map:
            layer_avg[layer_map[t]].append(c)
    
    layers_moving = {}
    for layer, changes in layer_avg.items():
        avg = sum(changes) / len(changes)
        if abs(avg) > 2:
            layers_moving[layer] = avg
    
    if len(layers_moving) >= 3:
        direction = '全面跌' if all(v < 0 for v in layers_moving.values()) else \
                    '全面漲' if all(v > 0 for v in layers_moving.values()) else '分歧'
        candidates.append({
            'type': 'chain_reaction',
            'priority': 4,
            'title_seed': f'供應鏈{direction}',
            'evidence': [f'L{k}: {v:+.1f}%' for k,v in sorted(layers_moving.items())],
            'reason': f'{len(layers_moving)} 層供應鏈同時大動'
        })
    
    # Rule 5: 交叉印證密集標的（5+線）
    dense_tickers = [(t, len(r)) for t, r in ticker_reporters.items() if len(r) >= 4]
    if dense_tickers:
        dense_tickers.sort(key=lambda x: -x[1])
        candidates.append({
            'type': 'dense_crossref',
            'priority': 5,
            'title_seed': f'{dense_tickers[0][0]} 被 {dense_tickers[0][1]} 條線標記',
            'evidence': [f'{t}: {n}線' for t, n in dense_tickers[:3]],
            'reason': '高密度交叉印證'
        })
    
    # Rule 6: 異常個股（>15% 單日）
    outliers = [(t, c) for t, c in ticker_changes.items() 
                if abs(c) > 15 and t in layer_map]
    if outliers:
        candidates.append({
            'type': 'outlier',
            'priority': 6,
            'title_seed': f'{outliers[0][0]} 異常 {outliers[0][1]:+.1f}%',
            'evidence': [f'{t}: {c:+.1f}%' for t, c in outliers],
            'reason': '個股異常波動 >15%'
        })
    
    # Rule 7: 台股先行指標（台股大跌 > 3%）
    tw_findings = [f for f in findings 
                   if f.get('reporter','').startswith('tw') or f.get('reporter') == 'taiwan']
    tw_big_moves = [f for f in tw_findings 
                    if abs(f.get('data',{}).get('change_pct', 0) or 0) > 3]
    if tw_big_moves:
        candidates.append({
            'type': 'tw_leading',
            'priority': 7,
            'title_seed': '台股先行反映',
            'evidence': [f.get('title','') for f in tw_big_moves[:5]],
            'reason': f'{len(tw_big_moves)} 支台股供應鏈大動'
        })
    
    # ═══════════════════════════════════════
    # Step 3: 排序 + 組合
    # ═══════════════════════════════════════
    
    candidates.sort(key=lambda x: x['priority'])
    
    # 不寫的規則（排除清單）
    SKIP_TICKERS = set()  # 已報過的 ticker（從歷史載入）
    history_path = 'data/topic_history.json'
    if os.path.exists(history_path):
        with open(history_path) as f:
            history = json.load(f)
        # 24小時內報過的 ticker
        now = datetime.now(timezone.utc).timestamp()
        for h in history:
            if now - h.get('timestamp', 0) < 86400:
                SKIP_TICKERS.update(h.get('tickers', []))
    
    # Filter out already-reported outliers
    candidates = [c for c in candidates 
                  if c['type'] != 'outlier' 
                  or not all(t in SKIP_TICKERS for t, _ in 
                            [(e.split(':')[0], None) for e in c['evidence']])]
    
    # ═══════════════════════════════════════
    # Step 4: 產出選題
    # ═══════════════════════════════════════
    
    if not candidates:
        return {
            'selected': None,
            'reason': '今天沒有符合閾值的題材',
            'fallback': 'summary',  # 寫簡短摘要
            'all_candidates': []
        }
    
    # Main topic = highest priority
    main = candidates[0]
    
    # Secondary = 可以織進文章的其他線索
    secondary = candidates[1:4]
    
    # 組合標題建議
    if len(candidates) >= 2:
        title_suggestion = f"{main['title_seed']} + {candidates[1]['title_seed']}"
    else:
        title_suggestion = main['title_seed']
    
    result = {
        'selected': main,
        'secondary': secondary,
        'title_suggestion': title_suggestion,
        'total_candidates': len(candidates),
        'skip_tickers': list(SKIP_TICKERS),
        'vix': vix,
        'vix_change': vix_change,
        'layers_moving': {str(k): v for k, v in layers_moving.items()},
        'timestamp': datetime.now(timezone.utc).isoformat(),
        'all_candidates': candidates
    }
    
    return result


def save_history(selection, path='data/topic_history.json'):
    """Save selection to history for dedup."""
    history = []
    if os.path.exists(path):
        with open(path) as f:
            history = json.load(f)
    
    # Extract tickers from selection
    tickers = set()
    for c in selection.get('all_candidates', []):
        for e in c.get('evidence', []):
            if ':' in e:
                tickers.add(e.split(':')[0].strip())
    
    history.append({
        'date': datetime.now(timezone.utc).strftime('%Y-%m-%d'),
        'timestamp': datetime.now(timezone.utc).timestamp(),
        'type': selection.get('selected', {}).get('type', 'none'),
        'title': selection.get('title_suggestion', ''),
        'tickers': list(tickers)
    })
    
    # Keep last 30 days
    cutoff = datetime.now(timezone.utc).timestamp() - 30 * 86400
    history = [h for h in history if h.get('timestamp', 0) > cutoff]
    
    with open(path, 'w') as f:
        json.dump(history, f, ensure_ascii=False, indent=2)


if __name__ == '__main__':
    report = load_findings()
    selection = select_topic(report)
    
    print(f"\n{'='*50}")
    print(f"📰 題材篩選結果")
    print(f"{'='*50}\n")
    
    if selection['selected']:
        main = selection['selected']
        print(f"主題: [{main['type']}] {main['title_seed']}")
        print(f"優先序: {main['priority']}")
        print(f"原因: {main['reason']}")
        print(f"證據:")
        for e in main['evidence']:
            print(f"  • {e}")
        
        if selection['secondary']:
            print(f"\n次要線索:")
            for s in selection['secondary']:
                print(f"  [{s['type']}] {s['title_seed']} — {s['reason']}")
        
        print(f"\n標題建議: {selection['title_suggestion']}")
        print(f"VIX: {selection['vix']} ({selection['vix_change']:+.1f}%)" if selection['vix_change'] else "")
        print(f"供應鏈層: {selection['layers_moving']}")
    else:
        print("今天沒有突破閾值的題材 → fallback summary")
    
    # Save
    out_path = 'data/topic_selection.json'
    with open(out_path, 'w') as f:
        json.dump(selection, f, ensure_ascii=False, indent=2)
    print(f"\n✅ Saved to {out_path}")
    
    save_history(selection)
    print(f"✅ History updated")
