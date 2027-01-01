#!/usr/bin/env python3
"""
Stage 4+5: ANALYZE + ASSEMBLE — 文章組裝引擎
Stage 4: Claude 填 interpretation + action (2000 tokens max)
Stage 5: Template assembles structured HTML

Usage:
    python3 scripts/article_assembler.py [--date YYYY-MM-DD] [--no-claude]

Reads: data/findings_db.json, data/settlement.html, data/market_snapshot.json, data/macro_context.json, data/scenarios.json
Writes: blog/YYYY-MM-DD-pulse.html, blog/articles.json
"""

import json
import os
import sys
import re
from datetime import datetime, timezone

WORKSPACE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(WORKSPACE, 'data')
BLOG_DIR = os.path.join(WORKSPACE, 'blog')

WEEKDAY_ZH = ['一', '二', '三', '四', '五', '六', '日']

def load_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default if default is not None else {}

def save_json(path, data):
    with open(path, 'w') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


# ═══════════════════════════════════════
# Stage 4: ANALYZE — Claude interpretation
# ═══════════════════════════════════════

def build_claude_prompt(findings, contradictions_global, snapshot, macro, scenarios):
    """Build a focused prompt for Claude. Max input ~1500 tokens."""
    date_str = snapshot.get('date', '')
    spy = snapshot.get('tracked', {}).get('SPY', {})
    vix = snapshot.get('vix', {})
    
    # Top findings summary
    findings_text = []
    for f in findings[:6]:  # Max 6 findings
        ticker = f['signal']['ticker']
        chg = f['signal'].get('change_pct', 0)
        quality = f['attribution']['quality']
        news_titles = [n['title'][:60] for n in f['attribution'].get('news', [])[:2]]
        sc = f['attribution'].get('supply_chain')
        sc_text = f" | 供應鏈: {sc['sector']}" if sc and sc.get('sector') else ""
        findings_text.append(f"- {ticker} {chg:+.1f}% ${f['signal'].get('close',0):.0f} [{quality}]{sc_text}")
        for nt in news_titles:
            findings_text.append(f"  新聞: {nt}")
    
    # Contradictions
    contra_text = []
    for c in contradictions_global:
        contra_text.append(f"- {c['id']}: {c['label']} → {c['implication']}")
    
    # Scenario summary
    scenario_text = []
    for s in (scenarios or {}).get('active', []):
        scenario_text.append(f"- {s['id']} {s['label']} ({s['probability']}%)")
    
    # Macro summary
    macro_items = []
    if macro:
        macro_items.append(f"10Y: {macro.get('us_10y_yield', '?')}% (+{macro.get('us_10y_yield_1w_chg', 0):.2f})")
        macro_items.append(f"HY: {macro.get('hy_spread_signal', '?')}")
        macro_items.append(f"DXY: {macro.get('dxy', '?')} (+{macro.get('dxy_1w_chg', 0):.1f})")
        macro_items.append(f"breadth: {macro.get('breadth_signal', '?')}")
    
    prompt = f"""你是 StockIQ 分析師。用繁體中文回答。

日期: {date_str}
SPY: ${spy.get('close', 0):.2f} ({spy.get('change_pct', 0):+.2f}%) | 200MA: ${spy.get('sma200', 0):.2f} ({spy.get('vs_sma200_pct', 0):+.2f}%)
VIX: {vix.get('close', 0):.2f} ({vix.get('change_pct', 0):+.2f}%)
Macro: {' | '.join(macro_items)}

Findings:
{chr(10).join(findings_text)}

矛盾信號:
{chr(10).join(contra_text) if contra_text else '(無)'}

劇本:
{chr(10).join(scenario_text)}

請回答（JSON 格式）：
1. title: 文章標題（20字內，含數字，不含「震盪」「波動」等廢詞）
2. subtitle: 副標（30字內）
3. opening: 開場白（2句話，先講最重要的矛盾，再講數據）
4. interpretations: 對每個 finding ticker 給出 our_view（1句）和 confidence（high/medium/low）
5. contradiction_analysis: 對每個矛盾的深入分析（2-3句）
6. portfolio_actions: P1/P2 建議（具體停損/加碼條件）
7. closing: 結尾（1句話，明天要看什麼）

規則：
- 不要寫日期（模板會填）
- 不要寫數字（模板從 data 填）
- 只寫判斷和觀點
- 矛盾 > 共識（矛盾更有價值）
- 回答限 800 字以內"""

    return prompt


def call_claude(prompt, api_key, max_tokens=2000):
    """Call Claude API for interpretation."""
    import urllib.request
    
    payload = json.dumps({
        "model": "claude-haiku-4-5-20251001",
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": prompt}]
    })
    
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=payload.encode(),
        headers={
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01"
        }
    )
    
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            result = json.loads(r.read())
        text = result['content'][0]['text']
        
        # Try to extract JSON from response
        # Look for JSON block
        json_match = re.search(r'\{[\s\S]*\}', text)
        if json_match:
            try:
                return json.loads(json_match.group())
            except json.JSONDecodeError:
                pass
        
        # Return raw text if no JSON found
        return {"raw_text": text, "parse_error": True}
    except Exception as e:
        return {"error": str(e)}


def generate_fallback_analysis(findings, contradictions, snapshot):
    """Fallback when Claude is unavailable."""
    spy = snapshot.get('tracked', {}).get('SPY', {})
    vix = snapshot.get('vix', {})
    
    # Auto-generate title from top mover
    top_movers = sorted(
        [f for f in findings if f['signal']['ticker'] not in ('MARKET', 'VIX')],
        key=lambda x: abs(x['signal'].get('change_pct') or 0),
        reverse=True
    )
    
    spy_chg = spy.get('change_pct', 0)
    spy_close = spy.get('close', 0)
    
    if top_movers:
        top = top_movers[0]
        title = f"SPY ${spy_close:.0f}（{spy_chg:+.1f}%）、{top['signal']['ticker']} {top['signal']['change_pct']:+.1f}%"
    else:
        title = f"SPY ${spy_close:.0f}（{spy_chg:+.1f}%）"
    
    interpretations = {}
    for f in findings:
        ticker = f['signal']['ticker']
        if ticker in ('MARKET',):
            continue
        chg = f['signal'].get('change_pct') or 0
        if chg < -3:
            interpretations[ticker] = {"our_view": "大幅下跌，需觀察後續是否止穩", "confidence": "low"}
        elif chg < -1:
            interpretations[ticker] = {"our_view": "修正中，關注支撐位", "confidence": "medium"}
        elif chg > 3:
            interpretations[ticker] = {"our_view": "強勢反彈，但需量能確認", "confidence": "medium"}
        else:
            interpretations[ticker] = {"our_view": "正常波動範圍", "confidence": "medium"}
    
    return {
        "title": title,
        "subtitle": "Finding Engine 自動生成",
        "opening": f"SPY 收在 ${spy_close:.2f}，VIX {vix.get('close', 0):.2f}。",
        "interpretations": interpretations,
        "contradiction_analysis": {c['id']: c['implication'] for c in contradictions},
        "portfolio_actions": "維持現有部位，等待更多數據確認。",
        "closing": "明天關注開盤量能。",
        "is_fallback": True
    }


# ═══════════════════════════════════════
# Stage 5: ASSEMBLE — HTML template
# ═══════════════════════════════════════

def generate_svg_heatmap(findings):
    """Generate sector heatmap SVG from findings."""
    if not findings:
        return ''
    
    # Filter to price_move findings
    movers = [f for f in findings if f['signal']['type'] == 'price_move' 
              and f['signal']['ticker'] not in ('MARKET',)]
    if not movers:
        return ''
    
    # Sort by change
    movers.sort(key=lambda x: x['signal'].get('change_pct', 0))
    
    n = len(movers)
    cols = min(n, 5)
    rows = (n + cols - 1) // cols
    cell_w = 88
    cell_h = 48
    gap = 4
    width = cols * (cell_w + gap) + gap
    height = rows * (cell_h + gap) + gap + 20
    
    svg = f'<div style="text-align:center;margin:16px 0">\n'
    svg += f'<svg viewBox="0 0 {width} {height}" style="width:100%;max-width:{width}px;font-family:-apple-system,sans-serif">\n'
    svg += f'<rect width="{width}" height="{height}" fill="#fafbfd" rx="8"/>\n'
    svg += f'<text x="{width//2}" y="14" text-anchor="middle" font-size="10" font-weight="700" fill="#1e293b">個股漲跌熱力圖</text>\n'
    
    for i, f in enumerate(movers):
        col = i % cols
        row = i // cols
        x = gap + col * (cell_w + gap)
        y = 20 + gap + row * (cell_h + gap)
        
        chg = f['signal'].get('change_pct', 0)
        ticker = f['signal']['ticker']
        
        # Color based on change
        if chg <= -5:
            fill = '#991b1b'
            text_color = 'white'
        elif chg <= -3:
            fill = '#dc2626'
            text_color = 'white'
        elif chg <= -1:
            fill = '#f87171'
            text_color = 'white'
        elif chg < 1:
            fill = '#e5e7eb'
            text_color = '#374151'
        elif chg < 3:
            fill = '#4ade80'
            text_color = '#166534'
        else:
            fill = '#16a34a'
            text_color = 'white'
        
        svg += f'<rect x="{x}" y="{y}" width="{cell_w}" height="{cell_h}" fill="{fill}" rx="6"/>\n'
        svg += f'<text x="{x + cell_w//2}" y="{y + 20}" text-anchor="middle" font-size="11" font-weight="700" fill="{text_color}">{ticker}</text>\n'
        svg += f'<text x="{x + cell_w//2}" y="{y + 36}" text-anchor="middle" font-size="10" fill="{text_color}">{chg:+.1f}%</text>\n'
    
    svg += '</svg>\n</div>\n'
    return svg


def generate_contradiction_svg(contradictions):
    """Generate SVG showing contradictions."""
    if not contradictions:
        return ''
    
    width = 440
    row_h = 56
    n = len(contradictions)
    height = 20 + n * row_h + 10
    
    svg = f'<div style="text-align:center;margin:16px 0">\n'
    svg += f'<svg viewBox="0 0 {width} {height}" style="width:100%;max-width:{width}px;font-family:-apple-system,sans-serif">\n'
    svg += f'<rect width="{width}" height="{height}" fill="#fefce8" rx="8"/>\n'
    svg += f'<text x="{width//2}" y="14" text-anchor="middle" font-size="10" font-weight="700" fill="#92400e">⚡ 矛盾信號</text>\n'
    
    for i, c in enumerate(contradictions):
        y = 30 + i * row_h
        svg += f'<text x="20" y="{y}" font-size="11" font-weight="700" fill="#92400e">{c["id"]}: {c["label"][:35]}</text>\n'
        svg += f'<text x="20" y="{y + 18}" font-size="10" fill="#78716c">→ {c["implication"][:50]}</text>\n'
        if i < n - 1:
            svg += f'<line x1="20" y1="{y + 30}" x2="{width-20}" y2="{y + 30}" stroke="#fde68a" stroke-width="1"/>\n'
    
    svg += '</svg>\n</div>\n'
    return svg


def generate_settlement_svg(scenarios):
    """Generate scenario settlement SVG."""
    active = scenarios.get('active', [])
    if not active:
        return ''
    
    width = 440
    row_h = 32
    n = len(active)
    height = 20 + n * row_h + 30
    
    svg = f'<div style="text-align:center;margin:16px 0">\n'
    svg += f'<svg viewBox="0 0 {width} {height}" style="width:100%;max-width:{width}px;font-family:-apple-system,sans-serif">\n'
    svg += f'<rect width="{width}" height="{height}" fill="#eef2ff" rx="8"/>\n'
    svg += f'<text x="{width//2}" y="14" text-anchor="middle" font-size="10" font-weight="700" fill="#4f46e5">劇本機率</text>\n'
    
    for i, s in enumerate(active):
        y = 34 + i * row_h
        prob = s['probability']
        bar_w = int(prob * 3)  # max 300px for 100%
        
        color = '#16a34a' if '反彈' in s['label'] else '#dc2626' if '修正' in s['label'] else '#f59e0b'
        
        svg += f'<text x="20" y="{y}" font-size="10" fill="#374151">{s["id"][-1]} {s["label"][:15]}</text>\n'
        svg += f'<rect x="160" y="{y-10}" width="{bar_w}" height="14" fill="{color}" rx="3"/>\n'
        svg += f'<text x="{165 + bar_w}" y="{y}" font-size="10" font-weight="700" fill="#374151">{prob}%</text>\n'
    
    # Budget
    total = sum(s['probability'] for s in active)
    y = 34 + n * row_h + 10
    svg += f'<text x="20" y="{y}" font-size="8" fill="#94a3b8">合計 {total}% + {100-total}% 未分配</text>\n'
    
    svg += '</svg>\n</div>\n'
    return svg


def assemble_article(analysis, findings, contradictions, snapshot, macro, scenarios, settlement_html=''):
    """Assemble the final HTML article from structured data."""
    date_str = snapshot.get('date', '')
    
    # Parse date for weekday
    try:
        dt = datetime.strptime(date_str, '%Y-%m-%d')
        weekday = WEEKDAY_ZH[dt.weekday()]
        date_display = f'{date_str}（{weekday}）'
        pub_date = (dt + __import__('datetime').timedelta(days=1)).strftime('%Y-%m-%d')
    except:
        date_display = date_str
        pub_date = date_str
    
    spy = snapshot.get('tracked', {}).get('SPY', {})
    vix = snapshot.get('vix', {})
    
    title = analysis.get('title', f'SPY ${spy.get("close",0):.0f}')
    subtitle = analysis.get('subtitle', '')
    opening = analysis.get('opening', '')
    closing = analysis.get('closing', '')
    
    # SVGs
    heatmap_svg = generate_svg_heatmap(findings)
    contradiction_svg = generate_contradiction_svg(contradictions)
    scenario_svg = generate_settlement_svg(scenarios)
    
    # Build finding sections
    finding_sections = []
    raw_interps = analysis.get('interpretations', {})
    # Normalize: could be list of dicts or dict
    interpretations = {}
    if isinstance(raw_interps, dict):
        interpretations = raw_interps
    elif isinstance(raw_interps, list):
        for item in raw_interps:
            if isinstance(item, dict) and 'ticker' in item:
                interpretations[item['ticker']] = item
            elif isinstance(item, dict):
                # Try to find ticker key
                for k, v in item.items():
                    if isinstance(v, dict):
                        interpretations[k] = v
    
    for f in findings:
        ticker = f['signal']['ticker']
        # Skip non-individual-stock findings (MARKET, broad_decline, sma200_breach for SPY)
        if ticker in ('MARKET',):
            continue
        if f['signal']['type'] in ('broad_decline',):
            continue
        # For SPY sma200_breach, don't show as finding section (it's in market overview)
        if ticker == 'SPY' and f['signal']['type'] == 'sma200_breach':
            continue
        
        chg = f['signal'].get('change_pct') or 0
        close = f['signal'].get('close') or 0
        vol = f['signal'].get('vol_ratio') or 0
        quality = f['attribution']['quality']
        
        # Validate: don't render if critical data missing
        if close == 0 or (chg == 0 and f['signal']['type'] == 'price_move'):
            continue
        
        # News
        news_html = ''
        for n in f['attribution'].get('news', [])[:2]:
            news_html += f'<li>{n["title"][:80]}</li>\n'
        
        # Supply chain
        sc_html = ''
        sc = f['attribution'].get('supply_chain')
        if sc and sc.get('physical_quantities'):
            pq = sc['physical_quantities']
            items = [f'{k}: {v}' for k, v in list(pq.items())[:4]]
            sc_html = f'<br>📦 供應鏈（{sc.get("sector", "?")}）：{" | ".join(items)}'
            if sc.get('last_verified'):
                sc_html += f' <span style="color:#94a3b8;font-size:11px">（驗證: {sc["last_verified"]}）</span>'
        
        # Macro
        macro_html = ''
        mc = f['attribution'].get('macro_confirmation')
        if mc:
            for c in mc.get('confirmations', []):
                macro_html += f'<br>✓ {c}'
            for c in mc.get('contradictions', []):
                macro_html += f'<br>✗ {c}'
        
        # Interpretation
        interp = interpretations.get(ticker, {})
        view = interp.get('our_view', '')
        conf = interp.get('confidence', '')
        
        # Quality badge
        q_badge = {'full': '🟢 完整歸因', 'partial': '🟡 部分歸因', 'news_only': '🟠 僅新聞', 'price_only': '🔴 僅價格'}
        
        section = f"""<h2>{ticker} {chg:+.1f}% → ${close:.2f}</h2>
<div class="stats-bar">
<span>{q_badge.get(quality, quality)}</span>
<span>量比: {vol:.2f}x</span>
<span>Finding: {f['id']}</span>
</div>"""
        
        if news_html:
            section += f'<p><strong>📰 新聞歸因：</strong></p>\n<ul>\n{news_html}</ul>\n'
        
        if sc_html:
            section += f'<p>{sc_html}</p>\n'
        
        if macro_html:
            section += f'<p><strong>📊 非價格確認：</strong>{macro_html}</p>\n'
        
        if view:
            section += f'<blockquote><strong>我們的觀點：</strong>{view}（信心: {conf}）</blockquote>\n'
        
        finding_sections.append(section)
    
    # Contradiction analysis
    raw_contra = analysis.get('contradiction_analysis', {})
    contra_analysis = {}
    if isinstance(raw_contra, dict):
        contra_analysis = raw_contra
    elif isinstance(raw_contra, list):
        for item in raw_contra:
            if isinstance(item, dict):
                cid = item.get('id', item.get('rule', ''))
                contra_analysis[cid] = item.get('analysis', item.get('detail', str(item)))
    contra_sections = ''
    for c in contradictions:
        detail = contra_analysis.get(c['id'], c['implication'])
        contra_sections += f"""<div class="qt-box qt-spc">
<span class="qt-label">⚡ {c['id']}: {c['label']}</span>
<p style="margin-top:6px;font-size:14px">{detail}</p>
</div>\n"""
    
    # Portfolio actions
    portfolio_html = ''
    pa = analysis.get('portfolio_actions', '')
    if pa:
        portfolio_html = f"""<div class="qt-box qt-action">
<span class="qt-label">📋 投資人行動</span>
<p style="margin-top:6px;font-size:14px">{pa}</p>
</div>"""
    
    # Macro summary box
    macro_box = ''
    if macro:
        cm = macro.get('confirmation_matrix', {})
        confirmed = cm.get('confirmed_by', [])
        not_confirmed = cm.get('not_confirmed_by', [])
        interp_text = cm.get('interpretation', '')
        
        macro_box = f"""<div class="qt-box qt-fmea">
<span class="qt-label">📡 宏觀確認矩陣</span>
<p style="margin-top:6px;font-size:13px">
✓ 確認: {', '.join(confirmed) if confirmed else '無'}<br>
✗ 未確認: {', '.join(not_confirmed) if not_confirmed else '無'}<br>
<strong>{interp_text}</strong>
</p>
</div>"""
    
    # Scenario section
    scenario_section = ''
    for s in scenarios.get('active', []):
        s_class = 'bull' if '反彈' in s['label'] else 'bear'
        scenario_section += f"""<div class="scenario-box {s_class}">
<span class="s-label">{s['id']} {s['label']}（{s['probability']}%）</span>
<p>門檻：{'; '.join(r['label'] for r in s.get('settlement_rules', [])[:2])}</p>
<p style="font-size:12px;color:#94a3b8">物理基礎：{s.get('physical_basis', '—')}</p>
</div>\n"""
    
    # Assemble full HTML
    tracked_count = len(snapshot.get('tracked', {}))
    up = sum(1 for t in snapshot.get('tracked', {}).values() if t.get('change_pct', 0) > 0)
    down = sum(1 for t in snapshot.get('tracked', {}).values() if t.get('change_pct', 0) < 0)
    
    html = f"""<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title} — StockIQ</title>
<meta name="description" content="{title}">
<link rel="canonical" href="https://stockiq.tw/blog/{pub_date}-pulse.html">
<meta property="og:title" content="{title}">
<meta property="og:type" content="article">
<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-5306345121020754" crossorigin="anonymous"></script>
<script type="application/ld+json">
{{
  "@context": "https://schema.org",
  "@type": "Article",
  "headline": "{title}",
  "datePublished": "{pub_date}",
  "author": {{"@type": "Organization", "name": "StockIQ Research"}},
  "publisher": {{"@type": "Organization", "name": "StockIQ", "url": "https://stockiq.tw"}}
}}
</script>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:"Noto Sans TC","PingFang TC",-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;background:#f8f9fa;color:#1a1a2e;line-height:1.8;font-size:16px}}
.topnav{{background:#1e1b4b;padding:12px 20px;text-align:center}}
.topnav a{{color:#c7d2fe;text-decoration:none;font-size:13px;margin:0 10px}}
.topnav .brand{{color:white;font-weight:800;font-size:17px}}
.wrap{{max-width:720px;margin:0 auto;padding:24px 16px}}
article{{background:white;padding:32px 28px;border-radius:10px;box-shadow:0 1px 4px rgba(0,0,0,.06)}}
h1{{font-size:22px;font-weight:900;color:#1a1a2e;line-height:1.4;margin:0 0 8px}}
.meta{{color:#6b7280;font-size:13px;margin:0 0 20px;padding:0 0 14px;border-bottom:1px solid #e5e7eb}}
h2{{font-size:17px;font-weight:800;color:#1e1b4b;margin:28px 0 10px}}
p{{margin:0 0 14px;color:#374151}}
strong{{color:#1e1b4b}}
ul,ol{{margin:8px 0 14px 20px}}
li{{margin:4px 0;color:#374151;font-size:14px}}
blockquote{{border-left:3px solid #6366f1;padding:10px 16px;margin:14px 0;background:#f8fafc;color:#475569;border-radius:0 6px 6px 0;font-size:14px}}
.stats-bar{{display:flex;gap:12px;flex-wrap:wrap;margin:0 0 16px;font-size:12px;color:#6b7280}}
.stats-bar span{{background:#f1f5f9;padding:3px 10px;border-radius:12px}}
.disclaimer{{background:#f8fafc;border:1px solid #e5e7eb;padding:12px;border-radius:8px;font-size:12px;margin:24px 0 0;color:#6b7280;text-align:center}}
.footer-nav{{text-align:center;padding:20px 0;font-size:13px}}
.footer-nav a{{color:#6366f1;margin:0 10px;text-decoration:none}}
.qt-box{{border-radius:10px;padding:14px 18px;margin:14px 0;font-size:13px}}
.qt-spc{{background:#fef3c7;border:1px solid #fcd34d}}
.qt-spc .qt-label{{color:#92400e;font-weight:700}}
.qt-fmea{{background:#fee2e2;border:1px solid #fca5a5}}
.qt-fmea .qt-label{{color:#991b1b;font-weight:700}}
.qt-action{{background:#f0fdf4;border:1px solid #86efac}}
.qt-action .qt-label{{color:#166534;font-weight:700}}
.qt-verdict{{background:#eef2ff;border:2px solid #6366f1}}
.qt-verdict .qt-label{{color:#4f46e5;font-weight:800;font-size:14px}}
.scenario-box{{background:#f9fafb;border:1px solid #e5e7eb;border-radius:10px;padding:14px 18px;margin:10px 0}}
.scenario-box .s-label{{font-size:12px;font-weight:700;border-radius:4px;padding:2px 8px;display:inline-block;margin-bottom:6px}}
.scenario-box.bull .s-label{{background:#f0fdf4;color:#16a34a}}
.scenario-box.bear .s-label{{background:#fef2f2;color:#dc2626}}
.scenario-box p{{font-size:13px;margin:4px 0;color:#4b5563}}
.confidence{{background:#eef2ff;border:1px solid #c7d2fe;border-radius:10px;padding:14px 18px;margin-top:20px}}
.confidence .c-row{{display:flex;gap:8px;align-items:baseline;margin:3px 0;font-size:13px}}
.confidence .c-label{{color:#64748b;min-width:80px}}.confidence .c-val{{font-weight:600;color:#1e293b}}
.pipeline-badge{{background:#f0fdf4;border:1px solid #86efac;border-radius:8px;padding:8px 12px;font-size:11px;color:#166534;margin:20px 0;text-align:center}}
@media(max-width:640px){{article{{padding:20px 16px}}h1{{font-size:19px}}.wrap{{padding:12px 8px}}}}
</style>
</head>
<body>
<nav class="topnav">
<a href="/" class="brand">📊 StockIQ</a>
<a href="/blog/">市場脈搏</a>
<a href="/research/">研究中心</a>
</nav>
<div class="wrap">
<article>
<h1>{title}</h1>
<p class="meta">{date_display} 美股收盤 ｜ SPY ${spy.get('close',0):.2f}（{spy.get('change_pct',0):+.2f}%）｜ VIX {vix.get('close',0):.2f}（{vix.get('change_pct',0):+.2f}%）｜ {up}↑ {down}↓</p>

<p>{opening}</p>

{heatmap_svg}

<h2>📊 市場概覽</h2>
<p>SPY 收在 ${spy.get('close',0):.2f}，距 200 日均線 ${spy.get('sma200',0):.2f} 差距 {spy.get('vs_sma200_pct',0):+.2f}%。VIX {vix.get('close',0):.2f}（{vix.get('change_pct',0):+.2f}%）。追蹤 {tracked_count} 檔中 {down} 檔下跌。</p>

{macro_box}

<h2>⚡ 矛盾信號（本日最重要）</h2>
{contra_sections if contra_sections else '<p>今日無顯著矛盾信號。</p>'}
{contradiction_svg}

<h2>🔍 個股 Findings</h2>
{''.join(finding_sections)}

<h2>🎯 劇本追蹤</h2>
{scenario_section}
{scenario_svg}

{portfolio_html}

<div class="qt-box qt-verdict">
<span class="qt-label">🔮 明日觀察</span>
<p style="margin-top:6px;font-size:14px">{closing}</p>
</div>

<div class="pipeline-badge">
🤖 Pipeline v2 自動生成 ｜ Stage 1→2→3→4→5 ｜ 個股 Findings: {sum(1 for f in findings if f['signal']['ticker'] not in ('MARKET',) and f['signal']['type'] not in ('broad_decline', 'sma200_breach'))} ｜ 矛盾: {len(contradictions)} ｜ 歸因品質: {sum(1 for f in findings if f['attribution']['quality'] in ('full','partial'))}/{len(findings)}
</div>

<div class="disclaimer">
⚠️ 本文由 StockIQ Pipeline v2 自動生成，不構成投資建議。所有數據來自公開市場資料。<br>
Finding ID 可供查詢追蹤紀錄。矛盾分析僅供參考。
</div>
</article>
</div>
<div class="footer-nav">
<a href="/blog/">← 所有文章</a>
<a href="/">首頁</a>
</div>
</body>
</html>"""
    
    return html, title, pub_date


# ═══════════════════════════════════════
# QA
# ═══════════════════════════════════════

def qa_check(html, findings, contradictions, analysis):
    """Run QA checks on the assembled article."""
    score = 100
    issues = []
    
    # Q1: Title length
    title = analysis.get('title', '')
    if len(title) > 50:
        score -= 5
        issues.append(f'標題太長 ({len(title)} 字)')
    
    # Q2: Must have findings
    if not findings:
        score -= 20
        issues.append('無 findings')
    
    # Q3: Must have contradictions (if >5 signals)
    if len(findings) >= 5 and not contradictions:
        score -= 10
        issues.append('5+ findings 但無矛盾分析')
    
    # Q4: Check for banned words
    banned = ['震盪', '波動加劇', '持續關注', '留意風險', '值得注意']
    for word in banned:
        if word in html:
            score -= 3
            issues.append(f'含禁用詞: {word}')
    
    # Q5: Check SPY price is in article
    if 'SPY' not in html:
        score -= 10
        issues.append('SPY 不在文章中')
    
    # Q6: Check for NaN or undefined
    if 'NaN' in html or 'undefined' in html or 'None' in html:
        score -= 15
        issues.append('含 NaN/undefined/None')
    
    # Q7: HTML validity (basic)
    if html.count('<h2>') != html.count('</h2>'):
        score -= 5
        issues.append('h2 標籤不配對')
    
    # Q8: File size check
    size_kb = len(html.encode()) / 1024
    if size_kb > 50:
        score -= 5
        issues.append(f'文件太大 ({size_kb:.1f}KB)')
    
    # Q9: Attribution quality
    full_partial = sum(1 for f in findings if f['attribution']['quality'] in ('full', 'partial'))
    if len(findings) > 0 and full_partial / len(findings) < 0.3:
        score -= 10
        issues.append(f'歸因品質低: {full_partial}/{len(findings)} 有來源')
    
    return max(0, score), issues


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--date', default=None, help='Override date')
    parser.add_argument('--no-claude', action='store_true', help='Skip Claude, use fallback')
    args = parser.parse_args()
    
    print('📝 Stage 4+5: ANALYZE + ASSEMBLE')
    
    # Load data
    snapshot = load_json(os.path.join(DATA_DIR, 'market_snapshot.json'))
    macro = load_json(os.path.join(DATA_DIR, 'macro_context.json'))
    scenarios = load_json(os.path.join(DATA_DIR, 'scenarios.json'))
    findings_db = load_json(os.path.join(DATA_DIR, 'findings_db.json'), {'active': []})
    
    if not snapshot.get('date'):
        print('  ❌ No market snapshot')
        sys.exit(1)
    
    date_str = args.date or snapshot['date']
    print(f'  📅 Date: {date_str}')
    
    findings = findings_db.get('active', [])
    print(f'  📋 Active findings: {len(findings)}')
    
    # Collect all contradictions from findings
    all_contradictions = []
    seen_ids = set()
    for f in findings:
        for c in f.get('contradictions', []):
            if c['id'] not in seen_ids:
                all_contradictions.append(c)
                seen_ids.add(c['id'])
    print(f'  ⚡ Contradictions: {len(all_contradictions)}')
    
    # Stage 4: Claude interpretation
    if args.no_claude:
        print('  ⏭️ Skipping Claude (--no-claude)')
        analysis = generate_fallback_analysis(findings, all_contradictions, snapshot)
    else:
        # Try Claude
        api_key_path = '/data/.openclaw/secrets/claude_api_key'
        try:
            with open(api_key_path) as f:
                api_key = f.read().strip()
        except FileNotFoundError:
            api_key = None
        
        if api_key:
            print('  🤖 Stage 4: Calling Claude for interpretation...')
            prompt = build_claude_prompt(findings, all_contradictions, snapshot, macro, scenarios)
            analysis = call_claude(prompt, api_key)
            
            if analysis.get('error') or analysis.get('parse_error'):
                print(f'  ⚠️ Claude failed: {analysis.get("error", "parse error")}')
                print('  ⏭️ Using fallback analysis')
                analysis = generate_fallback_analysis(findings, all_contradictions, snapshot)
            else:
                print(f'  ✅ Claude returned analysis')
                print(f'     Title: {analysis.get("title", "?")}')
        else:
            print('  ⚠️ No API key, using fallback')
            analysis = generate_fallback_analysis(findings, all_contradictions, snapshot)
    
    # Stage 5: Assemble HTML
    print('  📄 Stage 5: Assembling article...')
    html, title, pub_date = assemble_article(
        analysis, findings, all_contradictions, snapshot, macro, scenarios
    )
    
    # QA
    qa_score, qa_issues = qa_check(html, findings, all_contradictions, analysis)
    print(f'  🔍 QA Score: {qa_score}')
    for issue in qa_issues:
        print(f'     ⚠️ {issue}')
    
    if qa_score < 60:
        # Save as draft
        draft_path = os.path.join(DATA_DIR, f'draft_{pub_date}.html')
        with open(draft_path, 'w') as f:
            f.write(html)
        print(f'  ❌ QA < 60, saved as draft: {draft_path}')
        sys.exit(1)
    
    # Save
    output_path = os.path.join(BLOG_DIR, f'{pub_date}-pulse.html')
    with open(output_path, 'w') as f:
        f.write(html)
    size_kb = len(html.encode()) / 1024
    print(f'  💾 {output_path} ({size_kb:.1f}KB)')
    
    # Update articles.json (flat array format for homepage JS)
    articles_path = os.path.join(BLOG_DIR, 'articles.json')
    articles_raw = load_json(articles_path, [])
    # Handle both formats: flat array or {"articles": [...]}
    if isinstance(articles_raw, dict) and 'articles' in articles_raw:
        articles = articles_raw['articles']
    elif isinstance(articles_raw, list):
        articles = articles_raw
    else:
        articles = []
    
    # Remove existing entry for same file
    articles = [a for a in articles if a.get('file') != f'{pub_date}-pulse.html']
    
    articles.insert(0, {
        'date': pub_date,
        'title': title,
        'file': f'{pub_date}-pulse.html',
        'type': 'pulse',
        'qa_score': qa_score,
        'findings_count': len(findings),
        'contradictions_count': len(all_contradictions),
        'pipeline': 'v2'
    })
    
    save_json(articles_path, articles)  # Save as flat array
    print(f'  💾 articles.json updated')
    
    print(f'\n✅ Article published: {title}')
    print(f'   QA: {qa_score} | Findings: {len(findings)} | Contradictions: {len(all_contradictions)}')
    print(f'   File: {output_path}')


if __name__ == '__main__':
    main()
