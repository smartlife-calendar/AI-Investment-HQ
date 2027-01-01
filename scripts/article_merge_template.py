#!/usr/bin/env python3
"""
Merged Article Template — v1 主幹 + v2 零件

Architecture: FINDING_SPEC v1.0 (2027-01-01)
  1. Finding = 最小單位 (ID + 方向 + 門檻 + 失效 + 歸因 + 來源)
  2. Tracking = 狀態機 (open→watching→triggered→closed)
  3. Scenario = Finding 聚合 (機率追溯到 Finding 觸發比例)
  4. Close = 結案報告 (預測/實際/誤差)

Output: 固定五段
  Section 1: Finding 結算表 (狀態轉換一覽)
  Section 2: 矛盾信號 (C 編號)
  Section 3: 新 Finding 清單 (ID + 門檻 + 來源)
  Section 4: 劇本聚合 (機率 + 追溯)
  Section 5: SOP 行動 (停損對應 Finding ID)

Validation: 4 gates (數量/算術/方向/渲染)
"""

import json
import os
import re
import sys
from datetime import datetime

# Allow importing finding_engine from same directory
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from finding_engine import render_settlement_section, aggregate_scenario_probability

WORKSPACE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(WORKSPACE, 'data')

WEEKDAY_ZH = ['一', '二', '三', '四', '五', '六', '日']

def load_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default if default is not None else {}


# ═══════════════════════════════════════
# v2 零件：矛盾框架 SVG
# ═══════════════════════════════════════

def render_contradiction_badges(contradictions):
    """Inline badges for contradictions — goes after settlement, before story."""
    if not contradictions:
        return ''
    
    html = '<div style="margin:18px 0">\n'
    html += '<p style="font-size:13px;font-weight:700;color:#92400e;margin-bottom:8px">⚡ 矛盾信號</p>\n'
    for c in contradictions:
        html += f'<div class="qt-box qt-spc" style="padding:10px 14px;margin:6px 0">\n'
        html += f'<span class="qt-label">{c["id"]}</span> {c["label"]}<br>\n'
        html += f'<span style="font-size:12px;color:#78716c">→ {c["implication"]}</span>\n'
        html += '</div>\n'
    html += '</div>\n'
    return html


# ═══════════════════════════════════════
# v2 零件：Finding ID 標籤
# ═══════════════════════════════════════

def render_finding_tag(finding_id, quality):
    """Small inline tag: [F-2026-12-31-MU-002 🟢]"""
    badge = {'full': '🟢', 'partial': '🟡', 'news_only': '🟠', 'price_only': '🔴'}
    b = badge.get(quality, '⚪')
    return f'<span style="font-size:10px;color:#94a3b8;background:#f1f5f9;padding:1px 6px;border-radius:4px;margin-left:6px">{finding_id} {b}</span>'


# ═══════════════════════════════════════
# v2 零件：熱力圖 (逐檔量比)
# ═══════════════════════════════════════

def render_heatmap(findings, snapshot=None):
    """Compact heatmap with vol ratios — shows ALL tracked stocks."""
    # Build from snapshot (all 21 stocks) if available, otherwise from findings
    movers = []
    if snapshot and snapshot.get('tracked'):
        for ticker, data in snapshot['tracked'].items():
            if ticker in ('SPY', 'QQQ', 'VIX'):
                continue  # Market-level, not individual stocks
            # Find matching finding for quality info
            quality = 'none'
            for f in findings:
                if f['signal']['ticker'] == ticker:
                    quality = f['attribution']['quality']
                    break
            movers.append({
                'signal': {
                    'ticker': ticker,
                    'change_pct': data.get('change_pct') or 0,
                    'vol_ratio': data.get('vol_ratio') or 0,
                    'close': data.get('close')
                },
                'attribution': {'quality': quality}
            })
    else:
        movers = [f for f in findings 
                  if f['signal']['type'] == 'price_move'
                  and f['signal']['ticker'] not in ('MARKET',)
                  and f['signal'].get('close')]
    
    if not movers:
        return ''
    
    movers.sort(key=lambda x: x['signal'].get('change_pct') or 0)
    
    n = len(movers)
    cols = min(n, 5)
    rows = (n + cols - 1) // cols
    cell_w = 88
    cell_h = 56
    gap = 4
    width = cols * (cell_w + gap) + gap
    height = rows * (cell_h + gap) + gap + 20
    
    svg = f'<div style="text-align:center;margin:16px 0">\n'
    svg += f'<svg viewBox="0 0 {width} {height}" style="width:100%;max-width:{width}px;font-family:-apple-system,sans-serif">\n'
    svg += f'<rect width="{width}" height="{height}" fill="#fafbfd" rx="8"/>\n'
    svg += f'<text x="{width//2}" y="14" text-anchor="middle" font-size="10" font-weight="700" fill="#1e293b">個股漲跌 + 量比</text>\n'
    
    for i, f in enumerate(movers):
        col = i % cols
        row = i // cols
        x = gap + col * (cell_w + gap)
        y = 20 + gap + row * (cell_h + gap)
        
        chg = f['signal'].get('change_pct') or 0
        ticker = f['signal']['ticker']
        vol = f['signal'].get('vol_ratio') or 0
        quality = f['attribution']['quality']
        
        # Color
        if chg <= -5: fill, tc = '#991b1b', 'white'
        elif chg <= -3: fill, tc = '#dc2626', 'white'
        elif chg <= -1: fill, tc = '#f87171', 'white'
        elif chg < 1: fill, tc = '#e5e7eb', '#374151'
        elif chg < 3: fill, tc = '#4ade80', '#166534'
        else: fill, tc = '#16a34a', 'white'
        
        # Quality dot
        qdot = {'full': '#22c55e', 'partial': '#eab308', 'news_only': '#f97316', 'price_only': '#ef4444'}
        
        svg += f'<rect x="{x}" y="{y}" width="{cell_w}" height="{cell_h}" fill="{fill}" rx="6"/>\n'
        svg += f'<text x="{x + cell_w//2}" y="{y + 16}" text-anchor="middle" font-size="11" font-weight="700" fill="{tc}">{ticker}</text>\n'
        svg += f'<text x="{x + cell_w//2}" y="{y + 30}" text-anchor="middle" font-size="10" fill="{tc}">{chg:+.1f}%</text>\n'
        svg += f'<text x="{x + cell_w//2}" y="{y + 43}" text-anchor="middle" font-size="9" fill="{tc}" opacity="0.8">vol {vol:.2f}x</text>\n'
        svg += f'<circle cx="{x + cell_w - 8}" cy="{y + 8}" r="3" fill="{qdot.get(quality, "#94a3b8")}"/>\n'
    
    svg += '</svg>\n</div>\n'
    return svg


# ═══════════════════════════════════════
# Inject v2 components into v1 HTML
# ═══════════════════════════════════════

def render_physical_table(supply_chain_db):
    """Render physical quantity reference table from supply_chain_db."""
    if not supply_chain_db or not supply_chain_db.get('sectors'):
        return ''
    
    rows = []
    
    # Extract from memory sector
    mem = supply_chain_db.get('sectors', {}).get('memory', {})
    if isinstance(mem, dict):
        md = mem.get('market_data', {})
        if md.get('global_dram_capacity_kwpm'):
            rows.append(('DRAM 全球月產能', f'{md["global_dram_capacity_kwpm"]:,}K wpm',
                        md.get('source', ''), md.get('last_verified', '')))
        
        players = mem.get('players', {})
        if isinstance(players, dict):
            cxmt = players.get('CXMT', {})
            if isinstance(cxmt, dict) and cxmt.get('dram_capacity_kwpm'):
                cap = cxmt['dram_capacity_kwpm']
                share = cxmt.get('global_dram_share_pct')
                if not share and md.get('global_dram_capacity_kwpm'):
                    share = round(cap / md['global_dram_capacity_kwpm'] * 100, 0)
                val = f'{cap}K wpm'
                if share:
                    val += f' (全球 {int(share)}%)'
                rows.append(('CXMT 月產能', val, cxmt.get('source', ''), cxmt.get('last_verified', '')))
            
            mu = players.get('MU', {})
            if isinstance(mu, dict):
                if mu.get('hbm_market_share_pct'):
                    rows.append(('MU HBM 市佔', f'{mu["hbm_market_share_pct"]}%',
                                mu.get('source', ''), mu.get('last_verified', '')))
                if mu.get('revenue_quarterly_bn'):
                    rows.append(('MU 季營收', f'${mu["revenue_quarterly_bn"]}B',
                                mu.get('source', ''), mu.get('last_verified', '')))
                if mu.get('gross_margin_pct'):
                    rows.append(('MU 毛利率', f'{mu["gross_margin_pct"]}%',
                                mu.get('source', ''), mu.get('last_verified', '')))
        
        # Contract prices
        cp = mem.get('contract_prices', {})
        if isinstance(cp, dict):
            ddr5 = cp.get('ddr5_8gb', {})
            if isinstance(ddr5, dict) and ddr5.get('price_usd'):
                rows.append(('DDR5 8Gb 合約價', f'${ddr5["price_usd"]} ({ddr5.get("trend","?")})',
                            ddr5.get('source', ''), ''))
            hbm = cp.get('hbm3e_8hi', {})
            if isinstance(hbm, dict):
                est = hbm.get('estimate', {})
                if est.get('range_usd'):
                    rows.append(('HBM3e 合約價', f'<em>${est["range_usd"]}</em> (推估)',
                                '封裝+良率推算', f'⚠️ {est.get("confidence","low")}信心'))
    
    if not rows:
        return ''
    
    html = '<div style="background:#fffbeb;border:1px solid #fcd34d;border-radius:8px;padding:12px 16px;margin:14px 0">\n'
    html += '<p style="font-size:13px;font-weight:700;color:#92400e;margin:0 0 6px">📐 物理量參照（非價格數據）</p>\n'
    html += '<table style="width:100%;border-collapse:collapse;font-size:11px">\n'
    html += '<tr style="background:#fef3c7"><th style="padding:4px 6px;text-align:left">指標</th>'
    html += '<th style="padding:4px 6px">數值</th><th style="padding:4px 6px">來源</th>'
    html += '<th style="padding:4px 6px">驗證日</th></tr>\n'
    
    for metric, value, source, verified in rows:
        html += f'<tr><td style="padding:4px 6px;border-top:1px solid #fcd34d">{metric}</td>'
        html += f'<td style="padding:4px 6px;border-top:1px solid #fcd34d;text-align:center">{value}</td>'
        html += f'<td style="padding:4px 6px;border-top:1px solid #fcd34d">{source}</td>'
        html += f'<td style="padding:4px 6px;border-top:1px solid #fcd34d">{verified}</td></tr>\n'
    
    html += '</table>\n'
    html += '<p style="font-size:10px;color:#b45309;margin:6px 0 0">⚠️ <em>斜體</em>為推估值。</p>\n'
    html += '</div>\n'
    return html


def render_new_findings_section(findings):
    """Section 3: New Finding list with ID, threshold, invalidation, sources."""
    stock_findings = [f for f in findings
                     if f['signal']['ticker'] not in ('MARKET',)
                     and f['signal']['type'] not in ('broad_decline', 'sma200_breach')]
    if not stock_findings:
        return ''
    
    html = '<div style="margin:18px 0">\n'
    html += '<h3 style="font-size:14px;font-weight:800;color:#1e1b4b;margin-bottom:8px">🔍 Finding 追蹤清單</h3>\n'
    
    for f in stock_findings:
        ticker = f['signal']['ticker']
        fid = f['id']
        chg = f['signal'].get('change_pct') or 0
        close = f['signal'].get('close')
        quality = f['attribution']['quality']
        badge = {'full': '🟢', 'partial': '🟡', 'news_only': '🟠', 'price_only': '🔴'}.get(quality, '⚪')
        status = f.get('status', 'open')
        
        html += f'<div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 14px;margin:6px 0;font-size:12px">\n'
        html += f'<div style="display:flex;justify-content:space-between;align-items:center">\n'
        html += f'<span style="font-weight:700;color:#1e293b">{fid} {badge}</span>\n'
        html += f'<span style="color:#64748b">{status}</span>\n'
        html += f'</div>\n'
        html += f'<p style="margin:4px 0;color:#374151">{ticker} {chg:+.1f}%'
        if close:
            html += f' → ${close}'
        html += '</p>\n'
        
        # Thresholds
        for cc in f.get('lifecycle', {}).get('close_conditions', []):
            html += f'<p style="margin:2px 0;font-size:11px;color:#6b7280">→ {cc.get("label", "")}</p>\n'
        
        # Sources (full titles, no truncation)
        news = f.get('attribution', {}).get('news', [])
        sc = f.get('attribution', {}).get('supply_chain')
        if news:
            html += f'<p style="margin:2px 0;font-size:10px;color:#94a3b8">新聞: '
            for j, n in enumerate(news[:3]):
                title = n.get('title', '').strip()
                url = n.get('url', '')
                if url:
                    html += f'<a href="{url}" style="color:#94a3b8">{title}</a>'
                else:
                    html += title
                if j < min(2, len(news) - 1):
                    html += ' ｜ '
            html += '</p>\n'
        if sc and sc.get('source'):
            html += f'<p style="margin:2px 0;font-size:10px;color:#94a3b8">供應鏈: {sc["source"]}</p>\n'
        
        html += '</div>\n'
    
    html += '</div>\n'
    return html


def render_opener(claude_judgment, scenarios, snapshot):
    """三行開頭：結論、門檻、結算。新讀者三行決定去留。"""
    conclusion = claude_judgment.get('one_liner', '') if claude_judgment else ''
    
    # Tomorrow's threshold — most critical from highest-probability scenario
    threshold = ''
    sorted_sc = sorted(
        (scenarios.get('active', scenarios.get('scenarios', []))),
        key=lambda s: s.get('probability', 0),
        reverse=True
    )
    if sorted_sc:
        top = sorted_sc[0]
        rules = top.get('settlement_rules', [])
        # Pick the first upgrade rule as the key threshold
        for rule in rules:
            if rule.get('result') == 'upgrade':
                threshold = rule.get('label', '')
                break
        if not threshold and rules:
            threshold = rules[0].get('label', '')
    
    # Settlement record
    stats = {}
    try:
        fdb = load_json(os.path.join(DATA_DIR, 'findings_db.json'), {})
        stats = fdb.get('stats', {}).get('hit_rate', {})
    except:
        pass
    
    total = stats.get('total_closed', 0)
    hits = stats.get('hits', 0)
    rate = stats.get('rate')
    
    if total > 0:
        settlement_line = f'結算紀錄：{hits}/{total} 命中'
        if total < 30:
            settlement_line += f'（小樣本，累積中）'
        if rate is not None:
            settlement_line += f' = {rate}%'
    else:
        settlement_line = '結算紀錄：累積中（2027-01-01 起追蹤）'
    
    if not conclusion and not threshold:
        return ''
    
    html = '<div style="background:#f0f9ff;border-left:4px solid #0284c7;padding:12px 16px;margin:10px 0 16px;border-radius:0 8px 8px 0">\n'
    if conclusion:
        html += f'<p style="margin:0 0 4px;font-size:14px;font-weight:700;color:#0c4a6e">{conclusion}</p>\n'
    if threshold:
        html += f'<p style="margin:0 0 4px;font-size:12px;color:#0369a1">📌 明天看：{threshold}</p>\n'
    html += f'<p style="margin:0;font-size:11px;color:#64748b">📊 {settlement_line}</p>\n'
    html += '</div>\n'
    return html


def render_trust_bar(findings_db):
    """固定信任欄：結算次數、命中率、校準、訂閱連結。每篇結尾，位置不變。"""
    stats = findings_db.get('stats', {}).get('hit_rate', {})
    total = stats.get('total_closed', 0)
    hits = stats.get('hits', 0)
    rate = stats.get('rate')
    
    active = len(findings_db.get('active', []))
    archive = len(findings_db.get('archive', []))
    
    html = '<div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:14px 18px;margin:20px 0">\n'
    html += '<p style="margin:0 0 6px;font-size:13px;font-weight:700;color:#334155">📊 StockIQ 追蹤紀錄</p>\n'
    
    html += '<div style="display:flex;gap:20px;flex-wrap:wrap;font-size:12px;color:#475569">\n'
    html += f'<span>追蹤中: {active} findings</span>\n'
    html += f'<span>已結案: {archive}</span>\n'
    
    if total > 0:
        sample_note = '（小樣本）' if total < 30 else ''
        html += f'<span>命中率: {hits}/{total}{sample_note}'
        if rate is not None:
            html += f' = {rate}%'
        html += '</span>\n'
    else:
        html += '<span>命中率: 累積中</span>\n'
    
    html += '</div>\n'
    
    # Calibration one-liner
    calibration = findings_db.get('stats', {}).get('calibration', {})
    if calibration:
        html += '<p style="margin:6px 0 0;font-size:11px;color:#64748b">校準: 數據累積中，需 ≥50 筆結案報告</p>\n'
    else:
        html += '<p style="margin:6px 0 0;font-size:11px;color:#64748b">校準曲線：累積中（目標 ≥50 close reports）</p>\n'
    
    html += '<p style="margin:4px 0 0;font-size:11px;color:#94a3b8">自 2027-01-01 起每日追蹤 ｜ 每個判斷有結案報告</p>\n'
    html += '</div>\n'
    return html


def inject_v2_into_v1(v1_html, findings_db, contradictions, snapshot=None):
    """Take a v1 article and inject v2 structured components.
    
    Injection points:
      S0: Three-line opener → after <h1> title, before everything
      S1: Settlement table → after opener
      S2: Contradictions → after settlement
      S3: New findings list → after contradictions
      S4: Physical quantity table → after findings list
      Trust bar → before disclaimer (fixed position every article)
    """
    html = v1_html
    
    findings = findings_db.get('active', [])
    
    # Section 1: Settlement table (state transitions)
    settlement_html = render_settlement_section(findings_db)
    
    # Section 2: Contradictions
    contra_html = render_contradiction_badges(contradictions)
    
    # Section 3: New findings list
    findings_list_html = render_new_findings_section(findings)
    
    # Physical quantity table (from supply_chain_db)
    # L1 is MANDATORY — errors in numbers should be fixed, not by deleting the table
    supply_chain_db = load_json(os.path.join(DATA_DIR, 'supply_chain_db.json'))
    physical_html = render_physical_table(supply_chain_db)
    if not physical_html:
        # Fallback: minimal physical table so L1 is never empty
        physical_html = '''<div style="background:#fffbeb;border:1px solid #fcd34d;border-radius:8px;padding:12px 16px;margin:14px 0">
<p style="font-size:13px;font-weight:700;color:#92400e;margin:0 0 6px">📐 物理量參照（非價格數據）</p>
<p style="font-size:11px;color:#b45309">⚠️ supply_chain_db.json 無結構化數據 — 請手動補充物理量</p>
</div>\n'''
    
    # S0: Three-line opener (after title, before everything)
    scenarios = load_json(os.path.join(DATA_DIR, 'scenarios.json'), {})
    claude_judgment = load_json(os.path.join(DATA_DIR, 'claude_judgment.json'))
    opener_html = render_opener(claude_judgment, scenarios, snapshot)
    
    # Find the story section
    story_marker = '<h3>今天的故事</h3>'
    
    # Insert opener + S1-S3 before the story
    combined_insert = ''
    if opener_html:
        combined_insert += opener_html
    if settlement_html:
        combined_insert += settlement_html
    if contra_html:
        combined_insert += contra_html
    if findings_list_html:
        combined_insert += findings_list_html
    if physical_html:
        combined_insert += physical_html
    
    if story_marker in html and combined_insert:
        html = html.replace(story_marker, combined_insert + story_marker)
    
    # 2. Inject heatmap AFTER the story section's first paragraph
    heatmap = render_heatmap(findings, snapshot)
    if heatmap:
        # Insert after the supply chain heatmap SVG if it exists, or after story h3
        if '</svg>' in html and story_marker in html:
            # Find the first </svg> after the story marker
            story_pos = html.find(story_marker)
            svg_end = html.find('</svg>', story_pos)
            if svg_end > 0:
                # Insert after the closing </div> of the SVG container
                div_end = html.find('</div>', svg_end)
                if div_end > 0:
                    insert_pos = div_end + len('</div>')
                    html = html[:insert_pos] + '\n' + heatmap + html[insert_pos:]
    
    # Finding IDs are shown in the Finding list section (S3) — no inline injection
    
    # Trust bar + pipeline badge before disclaimer
    disclaimer_marker = '<div class="disclaimer">'
    if disclaimer_marker in html:
        # Trust bar (fixed position every article)
        trust_html = render_trust_bar(findings_db)
        
        # Pipeline badge
        rendered = sum(1 for f in findings 
                      if f['signal']['ticker'] not in ('MARKET',)
                      and f['signal']['type'] not in ('broad_decline', 'sma200_breach'))
        
        badge = f"""<div class="pipeline-badge" style="background:#f0fdf4;border:1px solid #86efac;border-radius:8px;padding:8px 12px;font-size:11px;color:#166534;margin:20px 0;text-align:center">
🤖 Pipeline v2 結構化追蹤 ｜ 個股 Findings: {rendered} ｜ 矛盾: {len(contradictions)} ｜ 全部追蹤: {len(findings)} 檔
</div>\n"""
        html = html.replace(disclaimer_marker, trust_html + badge + disclaimer_marker)
    
    return html


def collect_contradictions(findings_db):
    """Collect unique contradictions from all active findings."""
    contradictions = []
    seen = set()
    for f in findings_db.get('active', []):
        for c in f.get('contradictions', []):
            if c['id'] not in seen:
                contradictions.append(c)
                seen.add(c['id'])
    return contradictions


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('v1_html', help='Path to v1 article HTML')
    parser.add_argument('--output', '-o', help='Output path (default: overwrite)')
    args = parser.parse_args()
    
    print('🔀 Merging v1 + v2 components...')
    
    # Load v1
    with open(args.v1_html) as f:
        v1_html = f.read()
    print(f'  📄 v1: {args.v1_html} ({len(v1_html):,} bytes)')
    
    # Load v2 data
    findings_db = load_json(os.path.join(DATA_DIR, 'findings_db.json'), {'active': []})
    snapshot = load_json(os.path.join(DATA_DIR, 'market_snapshot.json'))
    contradictions = collect_contradictions(findings_db)
    
    tracked_count = len(snapshot.get('tracked', {})) if snapshot else 0
    print(f'  📋 Active findings: {len(findings_db.get("active", []))}')
    print(f'  📊 Tracked tickers: {tracked_count}')
    print(f'  ⚡ Contradictions: {len(contradictions)}')
    
    # Merge
    merged = inject_v2_into_v1(v1_html, findings_db, contradictions, snapshot)
    
    # Save
    output = args.output or args.v1_html
    with open(output, 'w') as f:
        f.write(merged)
    
    print(f'  💾 Merged: {output} ({len(merged):,} bytes)')
    print(f'  📊 Delta: +{len(merged) - len(v1_html):,} bytes')
    
    # Verify
    has_finding_id = 'F-20' in merged
    has_quality_badge = '🟢' in merged or '🟡' in merged or '🔴' in merged
    has_contradiction = '矛盾信號' in merged
    has_heatmap = '個股漲跌' in merged
    has_settlement = '結算' in merged
    has_fmea = 'FMEA' in merged
    has_action = '停損' in merged
    
    print(f'\n  ✅ v1 preserved: 結算={has_settlement} FMEA={has_fmea} 停損={has_action}')
    print(f'  ✅ v2 injected: Finding ID={has_finding_id} 品質標籤={has_quality_badge} 矛盾={has_contradiction} 熱力圖={has_heatmap}')


if __name__ == '__main__':
    main()
