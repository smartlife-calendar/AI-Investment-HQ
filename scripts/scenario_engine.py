#!/usr/bin/env python3
"""
Stage 2: SETTLE — 劇本結算引擎
純規則比對，不用 Claude。

Usage:
    python3 scripts/scenario_engine.py
    
Reads: data/scenarios.json + data/market_snapshot.json
Writes: data/scenarios.json (updated) + data/scenarios_history.json + data/settlement.html
"""

import json
import os
import sys
from datetime import datetime, timezone

WORKSPACE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(WORKSPACE, 'data')

def load_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default if default is not None else {}

def save_json(path, data):
    with open(path, 'w') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

def get_metric(snapshot, metric_name):
    """Extract a metric value from market_snapshot."""
    tracked = snapshot.get('tracked', {})
    vix = snapshot.get('vix', {})
    
    if metric_name == 'spy_close':
        return tracked.get('SPY', {}).get('close')
    elif metric_name == 'qqq_close':
        return tracked.get('QQQ', {}).get('close')
    elif metric_name == 'vix_close':
        return vix.get('close')
    elif metric_name == 'mu_close':
        return tracked.get('MU', {}).get('close')
    elif metric_name == 'spy_vol_ratio':
        return tracked.get('SPY', {}).get('vol_ratio')
    elif metric_name == 'spy_vs_200ma':
        return tracked.get('SPY', {}).get('vs_sma200_pct')
    elif metric_name.endswith('_close'):
        ticker = metric_name.replace('_close', '').upper()
        return tracked.get(ticker, {}).get('close')
    elif metric_name.endswith('_vol_ratio'):
        ticker = metric_name.replace('_vol_ratio', '').upper()
        return tracked.get(ticker, {}).get('vol_ratio')
    
    return None

def evaluate_rule(snapshot, rule):
    """Evaluate a single settlement rule against market data."""
    metric_name = rule.get('metric', '')
    op = rule.get('op', '')
    value = rule.get('value')
    
    # Special composite metrics
    if metric_name == 'spy_down_with_volume':
        conditions = rule.get('conditions', {})
        spy_close = get_metric(snapshot, 'spy_close')
        spy_vol = get_metric(snapshot, 'spy_vol_ratio')
        if spy_close is None or spy_vol is None:
            return False, None, None
        price_below = spy_close < conditions.get('spy_close_below', 0)
        vol_above = spy_vol > conditions.get('vol_ratio_above', 0)
        return price_below and vol_above, spy_close, f"SPY ${spy_close:.2f}, vol {spy_vol:.2f}x"
    
    actual = get_metric(snapshot, metric_name)
    if actual is None:
        return False, None, f"{metric_name} unavailable"
    
    if op == '>':
        triggered = actual > value
    elif op == '<':
        triggered = actual < value
    elif op == '>=':
        triggered = actual >= value
    elif op == '<=':
        triggered = actual <= value
    elif op == '==':
        triggered = actual == value
    else:
        triggered = False
    
    return triggered, actual, f"{metric_name}={actual}"

def settle(scenarios, snapshot):
    """Run settlement for all active scenarios."""
    results = []
    date_str = snapshot.get('date', 'unknown')
    
    for scenario in scenarios.get('active', []):
        scenario_results = []
        prob_changed = False
        new_prob = scenario['probability']
        
        for rule in scenario.get('settlement_rules', []):
            triggered, actual, detail = evaluate_rule(snapshot, rule)
            
            result = {
                'scenario_id': scenario['id'],
                'scenario_label': scenario['label'],
                'rule_label': rule.get('label', ''),
                'threshold': rule.get('value'),
                'actual': actual,
                'detail': detail,
                'triggered': triggered,
            }
            
            if triggered:
                action = rule.get('result', 'no_change')
                target = rule.get('target_prob', scenario['probability'])
                result['action'] = action
                result['new_prob'] = target
                
                # Only apply most impactful change
                if action == 'upgrade' and target > new_prob:
                    new_prob = target
                    prob_changed = True
                elif action == 'downgrade' and target < new_prob:
                    new_prob = target
                    prob_changed = True
            else:
                result['action'] = 'no_change'
            
            scenario_results.append(result)
        
        # Handle consecutive day rules
        for rule in scenario.get('settlement_rules', []):
            if 'consecutive_days' in rule:
                triggered, _, _ = evaluate_rule(snapshot, rule)
                if triggered:
                    rule['consecutive_count'] = rule.get('consecutive_count', 0) + 1
                    if rule['consecutive_count'] >= rule['consecutive_days']:
                        new_prob = rule.get('target_prob', new_prob)
                        prob_changed = True
                else:
                    rule['consecutive_count'] = 0
        
        # Update probability
        if prob_changed:
            scenario['prev_probability'] = scenario['probability']
            scenario['probability'] = new_prob
        
        results.append({
            'scenario': scenario,
            'rules': scenario_results,
            'prob_changed': prob_changed,
            'old_prob': scenario.get('prev_probability', scenario['probability']),
            'new_prob': new_prob
        })
    
    # Budget check
    total = sum(s['probability'] for s in scenarios.get('active', []))
    scenarios['probability_budget']['allocated'] = total
    scenarios['probability_budget']['unallocated'] = 100 - total
    
    return results

def generate_settlement_html(results, snapshot):
    """Generate HTML for the settlement section."""
    date_str = snapshot.get('date', '')
    lines = [f'<h3>劇本結算（{date_str}）</h3>\n']
    
    for r in results:
        s = r['scenario']
        label = s['label']
        prob = s['probability']
        old_prob = r['old_prob']
        
        # Status icon
        status = '✅' if r['prob_changed'] else '➖'
        
        lines.append(f'<p><strong>{status} {s["id"]}（{label}，{old_prob}%')
        if r['prob_changed']:
            direction = '↑' if prob > old_prob else '↓'
            lines.append(f'→{prob}%{direction}')
        lines.append(f'）</strong>')
        
        # Rule details
        for rule in r['rules']:
            icon = '✓' if rule['triggered'] else '✗'
            lines.append(f'<br>　{icon} {rule["rule_label"]}')
            if rule.get('actual') is not None:
                lines.append(f'（實際: {rule["detail"]}）')
        
        lines.append('</p>\n')
    
    # Budget
    budget = results[0]['scenario'].get('probability_budget') if results else None
    # Get from scenarios directly
    
    return ''.join(lines)

def generate_settlement_svg(results):
    """Generate SVG comparison chart for settlement."""
    if not results:
        return ''
    
    width = 440
    row_h = 32
    n = len(results)
    height = 20 + n * row_h + 40
    
    svg = f'<div style="text-align:center;margin:16px 0">\n'
    svg += f'<svg viewBox="0 0 {width} {height}" style="width:100%;max-width:{width}px;font-family:-apple-system,sans-serif">\n'
    svg += f'<rect width="{width}" height="{height}" fill="#fafbfd" rx="8"/>\n'
    svg += f'<text x="{width//2}" y="14" text-anchor="middle" font-size="10" font-weight="700" fill="#1e293b">劇本結算對帳</text>\n'
    
    # Headers
    y = 30
    svg += f'<text x="20" y="{y}" font-size="8" font-weight="700" fill="#374151">劇本</text>\n'
    svg += f'<text x="180" y="{y}" font-size="8" font-weight="700" fill="#374151">前</text>\n'
    svg += f'<text x="220" y="{y}" font-size="8" font-weight="700" fill="#374151">→</text>\n'
    svg += f'<text x="260" y="{y}" font-size="8" font-weight="700" fill="#374151">後</text>\n'
    svg += f'<text x="320" y="{y}" font-size="8" font-weight="700" fill="#374151">觸發</text>\n'
    svg += f'<line x1="10" y1="{y+4}" x2="{width-10}" y2="{y+4}" stroke="#e2e8f0" stroke-width="1"/>\n'
    
    for i, r in enumerate(results):
        y = 48 + i * row_h
        s = r['scenario']
        old_p = r['old_prob']
        new_p = s['probability']
        changed = r['prob_changed']
        
        # Label
        svg += f'<text x="20" y="{y}" font-size="9" fill="#374151">{s["id"][-1]} {s["label"][:12]}</text>\n'
        
        # Old prob
        svg += f'<text x="180" y="{y}" font-size="10" fill="#94a3b8">{old_p}%</text>\n'
        
        # Arrow
        if changed:
            color = '#dc2626' if new_p > old_p else '#16a34a'
            arrow = '↑' if new_p > old_p else '↓'
            svg += f'<text x="220" y="{y}" font-size="10" fill="{color}">{arrow}</text>\n'
            svg += f'<text x="260" y="{y}" font-size="10" font-weight="700" fill="{color}">{new_p}%</text>\n'
        else:
            svg += f'<text x="220" y="{y}" font-size="10" fill="#94a3b8">→</text>\n'
            svg += f'<text x="260" y="{y}" font-size="10" fill="#94a3b8">{new_p}%</text>\n'
        
        # Triggered count
        triggered = sum(1 for rule in r['rules'] if rule['triggered'])
        total = len(r['rules'])
        svg += f'<text x="320" y="{y}" font-size="9" fill="#374151">{triggered}/{total}</text>\n'
    
    # Budget line
    y = 48 + n * row_h + 10
    total_alloc = sum(r['scenario']['probability'] for r in results)
    svg += f'<text x="20" y="{y}" font-size="8" fill="#94a3b8">合計: {total_alloc}% + {100-total_alloc}% 未分配 = 100%</text>\n'
    
    svg += '</svg>\n</div>\n'
    return svg

def update_history(history, results, snapshot):
    """Update scenarios_history.json with settled scenarios."""
    # For now, just record — full settlement happens when scenarios expire
    # We track probability changes per day
    date_str = snapshot.get('date', '')
    
    for r in results:
        if r['prob_changed']:
            # Check if this scenario's final state should be recorded
            s = r['scenario']
            if s['probability'] <= 5:
                # Scenario effectively failed
                history['history'].append({
                    'id': s['id'],
                    'label': s['label'],
                    'initial_prob': r['old_prob'],
                    'final_prob': s['probability'],
                    'outcome': 'failed',
                    'outcome_date': date_str,
                    'settled_by': next((rule['rule_label'] for rule in r['rules'] if rule['triggered']), 'threshold crossed'),
                    'source_article': f'{date_str}-pulse.html'
                })
                history['calibration']['total_settled'] = len(history['history'])
    
    return history

def main():
    print('⚖️ Stage 2: SETTLE — Scenario Settlement')
    
    scenarios = load_json(os.path.join(DATA_DIR, 'scenarios.json'))
    snapshot = load_json(os.path.join(DATA_DIR, 'market_snapshot.json'))
    history = load_json(os.path.join(DATA_DIR, 'scenarios_history.json'), {'history': [], 'calibration': {}})
    
    if not scenarios.get('active'):
        print('  ⚠️ No active scenarios')
        return
    
    if not snapshot.get('date'):
        print('  ❌ No market snapshot')
        sys.exit(1)
    
    print(f'  📅 Settlement date: {snapshot["date"]}')
    print(f'  📋 Active scenarios: {len(scenarios["active"])}')
    
    # Run settlement
    results = settle(scenarios, snapshot)
    
    # Print results
    for r in results:
        s = r['scenario']
        old_p = r['old_prob'] or s['probability']
        status = '📈' if s['probability'] > old_p else '📉' if s['probability'] < old_p else '➖'
        triggered = sum(1 for rule in r['rules'] if rule['triggered'])
        print(f'  {status} {s["id"]} {s["label"]}: {r["old_prob"]}% → {s["probability"]}% ({triggered}/{len(r["rules"])} rules triggered)')
    
    # Budget
    total = sum(s['probability'] for s in scenarios['active'])
    print(f'  💰 Budget: {total}% allocated + {100-total}% unallocated')
    
    # Generate HTML
    html = generate_settlement_html(results, snapshot)
    svg = generate_settlement_svg(results)
    full_html = html + svg
    
    # Save outputs
    save_json(os.path.join(DATA_DIR, 'scenarios.json'), scenarios)
    
    history = update_history(history, results, snapshot)
    save_json(os.path.join(DATA_DIR, 'scenarios_history.json'), history)
    
    with open(os.path.join(DATA_DIR, 'settlement.html'), 'w') as f:
        f.write(full_html)
    print(f'  💾 settlement.html ({len(full_html)} bytes)')
    
    # QA
    if total > 100:
        print(f'  ❌ QA FAIL: probability sum {total}% > 100%')
        sys.exit(1)
    
    for s in scenarios['active']:
        if not s.get('settlement_rules'):
            print(f'  ⚠️ QA WARN: {s["id"]} has no settlement rules')
    
    print(f'  ✅ Stage 2 QA passed')

if __name__ == '__main__':
    main()
