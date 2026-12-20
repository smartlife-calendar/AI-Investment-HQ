#!/usr/bin/env python3
"""
generate_tracking_page.py — Generate public tracking dashboard from followup_tracker.json
Outputs: tracking.html (deployed to site root)
"""
import json, os, sys
from datetime import datetime, timedelta

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, '..', 'data')
OUTPUT_PATH = os.path.join(SCRIPT_DIR, '..', 'tracking.html')

def load_tracker():
    path = os.path.join(DATA_DIR, 'followup_tracker.json')
    if not os.path.exists(path):
        return []
    with open(path) as f:
        data = json.load(f)
    if isinstance(data, dict):
        return data.get('nodes', data.get('items', []))
    return data if isinstance(data, list) else []

def status_badge(status):
    colors = {
        'open': ('#fef3c7', '#92400e', '🟡 待查'),
        'pending': ('#fef3c7', '#92400e', '🟡 待驗證'),
        'verified': ('#f0fdf4', '#166534', '✅ 已驗證'),
        'resolved': ('#f0fdf4', '#166534', '✅ 已結案'),
        'critical': ('#fef2f2', '#991b1b', '🔴 緊急'),
        'follow_up': ('#fff7ed', '#9a3412', '🟠 追蹤中'),
        'closed': ('#f1f5f9', '#475569', '⚫ 關閉'),
    }
    bg, color, label = colors.get(status, ('#f1f5f9', '#475569', status))
    return f'<span style="background:{bg};color:{color};padding:2px 8px;border-radius:4px;font-size:12px;font-weight:600">{label}</span>'

def generate_html(items):
    today = datetime.utcnow().strftime('%Y-%m-%d')
    
    # Separate by status
    active = [i for i in items if i.get('status') not in ('resolved', 'closed')]
    resolved = [i for i in items if i.get('status') in ('resolved', 'closed')]
    
    # Sort: critical first, then by deadline
    def sort_key(item):
        priority_order = {'critical': 0, 'open': 1, 'follow_up': 1, 'pending': 2, 'verified': 3}
        p = priority_order.get(item.get('status', ''), 5)
        d = item.get('deadline', item.get('next_check', '9999-99-99'))
        return (p, d)
    active.sort(key=sort_key)

    rows_html = ''
    for item in active:
        ticker = item.get('ticker', '—')
        topic = item.get('topic', item.get('what_to_track', item.get('metric', '—')))
        status = item.get('status', 'open')
        deadline = item.get('deadline', item.get('next_check', '—'))
        source = item.get('source', item.get('source_article', '—'))
        what = item.get('what_to_watch', item.get('what_to_track', '—'))
        
        # Highlight overdue
        overdue = ''
        if deadline and deadline != '—' and deadline < today and status not in ('resolved', 'closed'):
            overdue = ' style="background:#fef2f2"'
        
        rows_html += f'''<tr{overdue}>
<td><strong>{ticker}</strong></td>
<td>{topic[:60]}</td>
<td>{status_badge(status)}</td>
<td>{deadline}</td>
<td style="font-size:12px">{what[:100]}</td>
<td style="font-size:11px;color:#6b7280">{source}</td>
</tr>
'''

    resolved_html = ''
    if resolved:
        resolved_html = '<h2 style="margin-top:30px">已結案</h2><table>'
        resolved_html += '<tr><th>標的</th><th>主題</th><th>結果</th><th>結案日</th></tr>'
        for item in resolved:
            ticker = item.get('ticker', '—')
            topic = item.get('topic', item.get('what_to_track', '—'))
            result = item.get('resolution', item.get('cause', '—'))
            closed = item.get('closed_date', item.get('resolved_date', '—'))
            resolved_html += f'<tr><td>{ticker}</td><td>{topic[:60]}</td><td>{result[:80]}</td><td>{closed}</td></tr>'
        resolved_html += '</table>'

    html = f'''<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>StockIQ 追蹤清單 — 我們在追什麼、查到了什麼</title>
<style>
body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;max-width:900px;margin:0 auto;padding:20px;color:#1a1a1a;line-height:1.6;background:#fafafa}}
h1{{font-size:1.4em;color:#1e1b4b;border-bottom:3px solid #6366f1;padding-bottom:8px}}
h2{{font-size:1.1em;color:#1e1b4b;margin-top:24px}}
.meta{{color:#6b7280;font-size:13px;margin-bottom:16px}}
.stats{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:16px 0}}
.stat{{background:white;border:1px solid #e2e8f0;border-radius:8px;padding:12px;text-align:center}}
.stat .num{{font-size:22px;font-weight:700}}.stat .label{{font-size:11px;color:#6b7280}}
table{{width:100%;border-collapse:collapse;margin:12px 0;font-size:13px}}
th{{background:#1e1b4b;color:white;padding:8px 10px;text-align:left;font-size:12px}}
td{{padding:8px 10px;border-bottom:1px solid #e2e8f0;vertical-align:top}}
tr:nth-child(even){{background:#f8fafc}}
.note{{background:#f1f5f9;border-radius:8px;padding:12px;font-size:12px;color:#475569;margin-top:20px}}
a{{color:#4f46e5;text-decoration:none}}
</style>
</head>
<body>

<h1>📋 追蹤清單</h1>
<div class="meta">最後更新：{today} ｜ 這份清單記錄我們在深度文章中發現但尚未查證完成的異常，以及後續需要追蹤的事件。</div>

<div class="stats">
<div class="stat"><div class="num" style="color:#dc2626">{sum(1 for i in active if i.get('status')=='critical')}</div><div class="label">🔴 緊急</div></div>
<div class="stat"><div class="num" style="color:#d97706">{sum(1 for i in active if i.get('status') in ('open','pending','follow_up'))}</div><div class="label">🟡 待查/追蹤</div></div>
<div class="stat"><div class="num" style="color:#16a34a">{sum(1 for i in active if i.get('status')=='verified')}</div><div class="label">✅ 已驗證</div></div>
<div class="stat"><div class="num" style="color:#475569">{len(resolved)}</div><div class="label">⚫ 已結案</div></div>
</div>

<h2>進行中</h2>
<table>
<tr><th>標的</th><th>主題</th><th>狀態</th><th>期限</th><th>追蹤什麼</th><th>來源</th></tr>
{rows_html}
</table>

{resolved_html}

<div class="note">
<strong>這份清單的意義：</strong>我們寫文章時發現的異常，不一定當下就能查到原因。誠實的做法是標記出來、持續追蹤、在後續報告中更新結果。每篇深度文章底部都有該篇的追蹤項目連結。
<br><br>
<a href="/blog/index.html">← 回到文章列表</a> ｜ <a href="/">回首頁</a>
</div>

</body>
</html>'''
    return html

def main():
    items = load_tracker()
    if not items:
        print("⚠️ No tracking items found")
        return
    
    html = generate_html(items)
    with open(OUTPUT_PATH, 'w') as f:
        f.write(html)
    print(f"✅ Generated {OUTPUT_PATH} ({len(items)} items)")

if __name__ == '__main__':
    main()
