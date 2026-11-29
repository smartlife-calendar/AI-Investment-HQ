#!/usr/bin/env python3
"""Generate tracking overview page for stockiq.tw/tracking.html"""
import json, os
from datetime import datetime

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, '..', 'data')

def load_json(name):
    path = os.path.join(DATA_DIR, name)
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return None

def generate():
    config = load_json('tracking_config.json')
    scores = load_json('influence_scores.json')
    
    if not config or not scores:
        print("Missing data files")
        return
    
    today = datetime.utcnow().strftime('%Y-%m-%d')
    freq = scores.get('review_frequency', {})
    ranked = scores.get('ranked_figures', [])
    
    # Build figure cards
    figure_cards = ""
    for i, fig in enumerate(ranked, 1):
        s = fig['score']
        total = s['total']
        
        if total >= 60:
            border_color = '#dc2626'
            level = '極高'
            bg = '#fef2f2'
        elif total >= 30:
            border_color = '#f59e0b'
            level = '中等'
            bg = '#fffbeb'
        else:
            border_color = '#94a3b8'
            level = '觀察'
            bg = '#f8fafc'
        
        roles = ', '.join(fig.get('roles', []))
        
        # Score bars
        bars = ""
        for label, key, max_val, color in [
            ('新聞量', 'news_volume', 30, '#3b82f6'),
            ('市場反應', 'market_reaction', 30, '#ef4444'),
            ('影響廣度', 'breadth', 20, '#10b981'),
            ('角色權重', 'role_weight', 20, '#8b5cf6'),
        ]:
            val = s.get(key, 0)
            pct = min(100, val / max_val * 100)
            bars += f'''<div style="display:flex;align-items:center;gap:8px;margin:3px 0">
                <span style="width:60px;font-size:11px;color:#64748b;text-align:right">{label}</span>
                <div style="flex:1;background:#e2e8f0;height:8px;border-radius:4px;overflow:hidden">
                    <div style="width:{pct:.0f}%;height:100%;background:{color};border-radius:4px"></div>
                </div>
                <span style="width:30px;font-size:11px;color:#64748b">{val:.0f}</span>
            </div>'''
        
        figure_cards += f'''
        <div style="background:{bg};border:1px solid {border_color};border-left:4px solid {border_color};border-radius:8px;padding:16px;margin:12px 0">
            <div style="display:flex;justify-content:space-between;align-items:center">
                <div>
                    <span style="font-size:20px;font-weight:800;color:#1e293b">{i}.</span>
                    <span style="font-size:16px;font-weight:700;color:#1e293b;margin-left:4px">{fig['zh']}</span>
                    <span style="font-size:12px;color:#64748b;margin-left:8px">{fig['name']}</span>
                </div>
                <div style="text-align:right">
                    <div style="font-size:24px;font-weight:900;color:{border_color}">{total:.0f}</div>
                    <div style="font-size:11px;color:{border_color}">{level}</div>
                </div>
            </div>
            <div style="font-size:13px;color:#475569;margin:8px 0">{roles}</div>
            <div style="margin-top:8px">{bars}</div>
        </div>'''
    
    # Build policy section
    policies = config.get('policy_themes', {})
    active_policies = {k: v for k, v in policies.items() if v.get('status') == 'active'}
    
    policy_cards = ""
    for key, pol in active_policies.items():
        tickers = (pol.get('beneficiaries', []) + pol.get('at_risk', []) + 
                  pol.get('affected', []) + pol.get('rate_sensitive', []))[:6]
        ticker_str = ', '.join(tickers) if tickers else '—'
        
        policy_cards += f'''
        <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:12px;margin:8px 0">
            <div style="font-weight:600;color:#1e293b">{pol.get('zh', key)}</div>
            <div style="font-size:13px;color:#475569;margin:4px 0">{pol.get('current_situation', '')}</div>
            <div style="font-size:12px;color:#94a3b8">標的：{ticker_str}</div>
        </div>'''
    
    # Build watchlist section
    watchlist_dir = os.path.join(DATA_DIR, 'watchlists')
    watchlist_cards = ""
    if os.path.exists(watchlist_dir):
        for fname in sorted(os.listdir(watchlist_dir), reverse=True):
            if not fname.endswith('.json'):
                continue
            with open(os.path.join(watchlist_dir, fname)) as f:
                wl = json.load(f)
            
            status = wl.get('status', '?')
            emoji = '🟢' if status == 'active' else '✅'
            ticker_count = len(wl.get('tickers', {}))
            themes = ', '.join(wl.get('themes_zh', []))
            
            watchlist_cards += f'''
            <div style="background:#f0fdf4;border:1px solid #bbf7d0;border-radius:8px;padding:12px;margin:8px 0">
                <div style="font-weight:600;color:#1e293b">{emoji} {wl.get('event', '')}</div>
                <div style="font-size:13px;color:#475569;margin:4px 0">
                    主題：{themes} · {ticker_count} 支標的 · 驗證期限：{wl.get('verify_by', '?')}
                </div>
                <div style="font-size:12px;color:#64748b">假設：{wl.get('hypothesis', '')[:80]}</div>
            </div>'''
    
    html = f'''<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>追蹤總覽 — StockIQ 市場情報部</title>
<meta name="description" content="StockIQ 市場情報追蹤總覽：關鍵人物影響力排名、政策主題、事件觀察清單。數據驅動的追蹤優先級。">
<link rel="canonical" href="https://stockiq.tw/tracking.html">
<style>
*{{margin:0;padding:0;box-sizing:border-box}}
body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#fff;color:#1e293b;line-height:1.6;max-width:900px;margin:0 auto;padding:20px}}
h1{{font-size:24px;font-weight:900;margin-bottom:4px}}
h2{{font-size:18px;font-weight:800;margin:28px 0 12px;padding-bottom:8px;border-bottom:2px solid #e2e8f0}}
.nav{{display:flex;gap:12px;margin-bottom:20px;flex-wrap:wrap;font-size:14px}}
.nav a{{color:#2563eb;text-decoration:none}}
.meta{{font-size:13px;color:#94a3b8;margin-bottom:16px}}
.review-box{{background:linear-gradient(135deg,#eff6ff,#f0fdf4);border:1px solid #bfdbfe;border-radius:12px;padding:16px;margin:16px 0}}
.method{{background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:16px;margin:16px 0;font-size:13px}}
footer{{text-align:center;padding:20px 0;font-size:12px;color:#94a3b8;border-top:1px solid #e2e8f0;margin-top:40px}}
</style>
</head>
<body>
<nav class="nav">
    <a href="/">← StockIQ</a>
    <a href="/intelligence.html">📡 情報雷達</a>
    <a href="/blog/">Blog</a>
</nav>

<h1>🎯 追蹤總覽</h1>
<div class="meta">更新於 {today} · 下次檢討 {config.get('_meta', {}).get('next_review', '?')} · 建議頻率：{freq.get('frequency', '?')}（{freq.get('reason', '')}）</div>

<div class="review-box">
    <strong>📊 影響力評估方法</strong>
    <p style="font-size:13px;color:#475569;margin-top:4px">
        每個人物/機構的影響力分數（0-100）由四個維度計算：
        <strong>新聞量</strong>（過去7天被報導次數）· 
        <strong>市場反應</strong>（相關標的的平均日波動率）· 
        <strong>影響廣度</strong>（影響多少支股票和主題）· 
        <strong>角色權重</strong>（職位本身的制度性影響力）。
        分數 ≥60 為極高影響力，30-59 為中等，&lt;30 為觀察。
    </p>
    <p style="font-size:13px;color:#475569;margin-top:4px">
        <strong>檢討頻率</strong>自動根據事件密度調整：高密度（日均 200+ 新聞）→ 每週；中密度 → 每兩週；正常 → 每月。
    </p>
</div>

<h2>👤 關鍵人物影響力排名</h2>
{figure_cards}

<h2>📋 政策主題追蹤</h2>
{policy_cards}

<h2>🔭 事件觀察清單</h2>
{watchlist_cards if watchlist_cards else '<p style="color:#94a3b8">目前無活躍觀察清單</p>'}

<div class="method">
    <strong>🔄 系統運作方式</strong><br>
    <strong>每日</strong>（Haiku）：11 位專線記者根據此設定蒐集數據、產出文章<br>
    <strong>每兩週</strong>（Sonnet）：戰略檢討 — 重新評估誰重要、什麼該追蹤<br>
    <strong>即時</strong>：你可以隨時修改 tracking_config.json 調整追蹤目標
</div>

<footer>
    <p>© 2026 StockIQ · <a href="/blog/" style="color:#2563eb">Blog</a> · <a href="/intelligence.html" style="color:#2563eb">情報雷達</a></p>
</footer>
</body>
</html>'''
    
    output = os.path.join(SCRIPT_DIR, '..', 'tracking.html')
    with open(output, 'w') as f:
        f.write(html)
    print(f"Generated tracking.html ({len(html)} bytes)")

if __name__ == '__main__':
    generate()
