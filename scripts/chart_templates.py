#!/usr/bin/env python3
"""
StockIQ 圖表模板庫
==================
SVG 圖表模板，用於文章內嵌圖表。
品牌色: 深藍 #1e1b4b, 紫 #6366f1, 綠 #16a34a, 紅 #dc2626
"""


def scenario_matrix(bull_items, base_items, bear_items, title='情境矩陣'):
    """
    牛/基準/熊 三欄情境矩陣圖
    bull_items: [{'label': '...', 'detail': '...'}]
    """
    row_h = 32
    max_rows = max(len(bull_items), len(base_items), len(bear_items))
    h = 70 + max_rows * row_h + 20
    col_w = 200
    w = col_w * 3 + 40
    
    svg = f'<svg viewBox="0 0 {w} {h}" xmlns="http://www.w3.org/2000/svg" style="max-width:100%;font-family:-apple-system,sans-serif">'
    # Title
    svg += f'<text x="{w//2}" y="24" text-anchor="middle" font-size="14" font-weight="700" fill="#1e1b4b">{title}</text>'
    
    # Column headers
    headers = [
        ('🟢 劇本 A (牛)', '#16a34a', '#f0fdf4', '#dcfce7'),
        ('🟡 基準', '#92400e', '#fffbeb', '#fef3c7'),
        ('🔴 劇本 B (熊)', '#dc2626', '#fef2f2', '#fee2e2'),
    ]
    items_list = [bull_items, base_items, bear_items]
    
    for i, (header, color, bg, header_bg) in enumerate(headers):
        x = 10 + i * (col_w + 10)
        # Header
        svg += f'<rect x="{x}" y="38" width="{col_w}" height="28" rx="6" fill="{header_bg}"/>'
        svg += f'<text x="{x + col_w//2}" y="56" text-anchor="middle" font-size="11" font-weight="700" fill="{color}">{header}</text>'
        # Items
        for j, item in enumerate(items_list[i]):
            y = 74 + j * row_h
            label = item if isinstance(item, str) else item.get('label', '')
            svg += f'<rect x="{x}" y="{y}" width="{col_w}" height="{row_h - 4}" rx="4" fill="{bg}" stroke="{header_bg}" stroke-width="1"/>'
            # Truncate long text
            display = label[:22] + '…' if len(label) > 22 else label
            svg += f'<text x="{x + 8}" y="{y + row_h//2 + 1}" font-size="10" fill="#374151" dominant-baseline="middle">{display}</text>'
    
    svg += '</svg>'
    return f'<div style="margin:16px 0">{svg}</div>'


def comparison_table(rows, headers=None, title='數據比較'):
    """
    表格式比較圖
    rows: [{'label': '...', 'actual': '...', 'expected': '...', 'verdict': '✅'/'❌'/'🟡'}]
    headers: ['項目', '實際', '預期', '判定'] or custom
    """
    if not headers:
        headers = ['項目', '實際', '預期', '判定']
    
    col_count = len(headers)
    col_w = 150
    w = col_count * col_w + 20
    row_h = 30
    h = 50 + (len(rows) + 1) * row_h + 10
    
    svg = f'<svg viewBox="0 0 {w} {h}" xmlns="http://www.w3.org/2000/svg" style="max-width:100%;font-family:-apple-system,sans-serif">'
    svg += f'<text x="{w//2}" y="22" text-anchor="middle" font-size="13" font-weight="700" fill="#1e1b4b">{title}</text>'
    
    # Header row
    y = 36
    svg += f'<rect x="10" y="{y}" width="{w - 20}" height="{row_h}" rx="6" fill="#1e1b4b"/>'
    for i, h_text in enumerate(headers):
        x = 10 + i * col_w + col_w // 2
        svg += f'<text x="{x}" y="{y + row_h//2 + 1}" text-anchor="middle" font-size="11" font-weight="600" fill="white" dominant-baseline="middle">{h_text}</text>'
    
    # Data rows
    for j, row in enumerate(rows):
        y = 36 + (j + 1) * row_h
        bg = '#f8fafc' if j % 2 == 0 else 'white'
        svg += f'<rect x="10" y="{y}" width="{w - 20}" height="{row_h}" fill="{bg}"/>'
        
        values = []
        if isinstance(row, dict):
            values = [row.get('label', ''), row.get('actual', ''), row.get('expected', ''), row.get('verdict', '')]
        elif isinstance(row, (list, tuple)):
            values = list(row)
        
        for i, val in enumerate(values[:col_count]):
            x = 10 + i * col_w + col_w // 2
            color = '#374151'
            if isinstance(val, str):
                if val.startswith('+') or val in ('✅', '🟢'): color = '#16a34a'
                elif val.startswith('-') or val in ('❌', '🔴'): color = '#dc2626'
            display = str(val)[:18]
            svg += f'<text x="{x}" y="{y + row_h//2 + 1}" text-anchor="middle" font-size="10" fill="{color}" dominant-baseline="middle">{display}</text>'
    
    # Border
    total_h = (len(rows) + 1) * row_h
    svg += f'<rect x="10" y="36" width="{w - 20}" height="{total_h}" rx="6" fill="none" stroke="#e2e8f0"/>'
    
    svg += '</svg>'
    return f'<div style="margin:16px 0">{svg}</div>'


def timeline_chart(events, title='關鍵事件時間軸'):
    """
    水平時間軸圖
    events: [{'date': '12/18', 'label': 'MU 財報', 'importance': 'high'/'medium'/'low'}]
    """
    w = 640
    h = 120
    margin = 60
    usable = w - 2 * margin
    n = len(events)
    if n == 0:
        return ''
    
    svg = f'<svg viewBox="0 0 {w} {h}" xmlns="http://www.w3.org/2000/svg" style="max-width:100%;font-family:-apple-system,sans-serif">'
    svg += f'<text x="{w//2}" y="20" text-anchor="middle" font-size="13" font-weight="700" fill="#1e1b4b">{title}</text>'
    
    # Main line
    svg += f'<line x1="{margin}" y1="55" x2="{w - margin}" y2="55" stroke="#c7d2fe" stroke-width="3" stroke-linecap="round"/>'
    
    colors = {'high': '#dc2626', 'medium': '#6366f1', 'low': '#94a3b8'}
    
    for i, evt in enumerate(events):
        x = margin + (usable * i // max(n - 1, 1)) if n > 1 else w // 2
        color = colors.get(evt.get('importance', 'medium'), '#6366f1')
        r = 7 if evt.get('importance') == 'high' else 5
        
        # Dot
        svg += f'<circle cx="{x}" cy="55" r="{r}" fill="{color}"/>'
        # Star for high importance
        if evt.get('importance') == 'high':
            svg += f'<text x="{x}" y="58" text-anchor="middle" font-size="10" fill="white" dominant-baseline="middle">★</text>'
        
        # Date above
        svg += f'<text x="{x}" y="40" text-anchor="middle" font-size="10" font-weight="600" fill="#374151">{evt.get("date", "")}</text>'
        # Label below (alternate up/down for overlap)
        y_label = 78 if i % 2 == 0 else 95
        label = evt.get('label', '')[:20]
        svg += f'<text x="{x}" y="{y_label}" text-anchor="middle" font-size="9" fill="#6b7280">{label}</text>'
    
    svg += '</svg>'
    return f'<div style="margin:16px 0">{svg}</div>'


def week_summary_bars(data, title='本週漲跌幅'):
    """
    橫條圖 — 本週各標的漲跌幅
    data: [{'ticker': 'NVDA', 'change': +11.8, 'label': 'AI 晶片'}]
    """
    w = 500
    bar_h = 24
    gap = 4
    margin_left = 80
    margin_right = 60
    h = 40 + len(data) * (bar_h + gap) + 10
    
    max_abs = max(abs(d['change']) for d in data) if data else 1
    bar_area = w - margin_left - margin_right
    
    svg = f'<svg viewBox="0 0 {w} {h}" xmlns="http://www.w3.org/2000/svg" style="max-width:100%;font-family:-apple-system,sans-serif">'
    svg += f'<text x="{w//2}" y="22" text-anchor="middle" font-size="13" font-weight="700" fill="#1e1b4b">{title}</text>'
    
    # Zero line
    zero_x = margin_left + bar_area // 2
    svg += f'<line x1="{zero_x}" y1="34" x2="{zero_x}" y2="{h - 5}" stroke="#e2e8f0" stroke-width="1" stroke-dasharray="3,3"/>'
    
    for i, d in enumerate(data):
        y = 38 + i * (bar_h + gap)
        change = d['change']
        bar_w = abs(change) / max_abs * (bar_area // 2 - 10)
        
        color = '#16a34a' if change >= 0 else '#dc2626'
        grad_id = f'g{i}'
        
        if change >= 0:
            x_start = zero_x
            svg += f'<rect x="{x_start}" y="{y}" width="{bar_w}" height="{bar_h}" rx="3" fill="{color}" opacity="0.8"/>'
        else:
            x_start = zero_x - bar_w
            svg += f'<rect x="{x_start}" y="{y}" width="{bar_w}" height="{bar_h}" rx="3" fill="{color}" opacity="0.8"/>'
        
        # Ticker label
        svg += f'<text x="{margin_left - 5}" y="{y + bar_h//2 + 1}" text-anchor="end" font-size="11" font-weight="600" fill="#374151" dominant-baseline="middle">{d["ticker"]}</text>'
        
        # Change % label
        sign = '+' if change >= 0 else ''
        label_x = (x_start + bar_w + 5) if change >= 0 else (x_start - 5)
        anchor = 'start' if change >= 0 else 'end'
        svg += f'<text x="{label_x}" y="{y + bar_h//2 + 1}" text-anchor="{anchor}" font-size="10" font-weight="700" fill="{color}" dominant-baseline="middle">{sign}{change:.1f}%</text>'
    
    svg += '</svg>'
    return f'<div style="margin:16px 0">{svg}</div>'


# Test
if __name__ == '__main__':
    print("=== Scenario Matrix ===")
    print(scenario_matrix(
        ['VIX 回 20 以下', 'MU 財報正面', 'SPY 站 200MA'],
        ['VIX 20-25 震盪', '量能持平', '板塊輪動'],
        ['VIX 再破 25', 'MU guidance 下修', 'SPY 破 6900'],
        title='12/19 週報情境矩陣'
    )[:200])
    
    print("\n=== Comparison Table ===")
    print(comparison_table([
        {'label': 'SPY', 'actual': '-1.1%', 'expected': '持平', 'verdict': '❌'},
        {'label': 'VIX', 'actual': '24.6', 'expected': '<20', 'verdict': '❌'},
        {'label': 'NVDA', 'actual': '+11.8%', 'expected': '反彈', 'verdict': '✅'},
    ], title='本週數據 vs 預期')[:200])
    
    print("\n=== Timeline ===")
    print(timeline_chart([
        {'date': '12/18', 'label': 'MU 財報', 'importance': 'high'},
        {'date': '12/18', 'label': 'BOJ', 'importance': 'medium'},
        {'date': '12/23', 'label': '核心 PCE', 'importance': 'high'},
    ])[:200])
    
    print("\n✅ All templates working")
