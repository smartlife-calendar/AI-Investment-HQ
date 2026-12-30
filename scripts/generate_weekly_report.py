#!/usr/bin/env python3
"""
StockIQ Weekly Report Generator
Generates a blog-ready HTML weekly report from signals data.
Runs every Saturday via cron.
"""

import json
import requests
import datetime
import os
import sys

# --- Config ---
GH_TOKEN = os.environ.get('GH_TOKEN', '')
if not GH_TOKEN:
    _gh_key_path = '/data/.openclaw/secrets/gh_token'
    if os.path.exists(_gh_key_path):
        with open(_gh_key_path) as _f:
            GH_TOKEN = _f.read().strip()
REPO = 'smartlife-calendar/AI-Investment-HQ'
BRANCH = 'gh-pages'

SIGNALS_URL = f'https://raw.githubusercontent.com/{REPO}/{BRANCH}/data/signals.json'
TW_SIGNALS_URL = f'https://raw.githubusercontent.com/{REPO}/{BRANCH}/tw/data/tw_signals.json'
PAPER_URL = f'https://raw.githubusercontent.com/{REPO}/{BRANCH}/data/paper_portfolio.json'
TW_PAPER_URL = f'https://raw.githubusercontent.com/{REPO}/{BRANCH}/tw/data/paper_portfolio.json'

HEADERS = {'Authorization': f'token {GH_TOKEN}'}

def fetch_json(url):
    """Fetch JSON from URL with cache busting."""
    try:
        r = requests.get(f"{url}?t={int(datetime.datetime.now().timestamp())}", timeout=30)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print(f"Error fetching {url}: {e}")
        return None

def get_week_dates():
    """Get current week's date range (Mon-Fri)."""
    today = datetime.date.today()
    # Find this week's Monday
    monday = today - datetime.timedelta(days=today.weekday())
    friday = monday + datetime.timedelta(days=4)
    return monday, friday

def analyze_signals(signals):
    """Analyze US signals data."""
    if not signals:
        return {}
    
    stocks = signals.get('stocks', signals.get('signals', []))
    if isinstance(stocks, dict):
        stocks = list(stocks.values())
    
    buy_candidates = [s for s in stocks if isinstance(s, dict) and s.get('score', 0) >= 7]
    phase3 = [s for s in stocks if isinstance(s, dict) and s.get('phase', 0) >= 3]
    
    # Score distribution
    score_dist = {}
    for s in stocks:
        if isinstance(s, dict):
            score = s.get('score', 0)
            score_dist[score] = score_dist.get(score, 0) + 1
    
    return {
        'total': len(stocks),
        'buy_candidates': len(buy_candidates),
        'buy_list': buy_candidates[:10],
        'phase3_count': len(phase3),
        'score_distribution': score_dist,
    }

def analyze_paper_portfolio(portfolio):
    """Analyze paper trading portfolio."""
    if not portfolio:
        return {}
    
    positions = portfolio.get('positions', {})
    if isinstance(positions, dict):
        positions = [{'symbol': k, **v} for k, v in positions.items()]
    
    trades = portfolio.get('closed_trades', portfolio.get('trades', []))
    if isinstance(trades, dict):
        trades = [{'symbol': k, **v} for k, v in trades.items()]
    
    # Calculate NAV
    cash = portfolio.get('cash', 0)
    initial = portfolio.get('initial_capital', 30000)
    pos_value = sum(p.get('shares', 0) * p.get('current_price', p.get('entry_price', 0)) for p in positions)
    nav = cash + pos_value
    
    # Calculate return
    total_return = ((nav - initial) / initial * 100) if initial else 0
    
    # Win rate
    closed = [t for t in trades if t.get('action') in ('SELL', 'T1', 'T2', 'STOP')]
    wins = [t for t in closed if t.get('profit', t.get('pnl', 0)) > 0]
    win_rate = (len(wins) / len(closed) * 100) if closed else 0
    
    return {
        'nav': nav,
        'cash': cash,
        'total_return': total_return,
        'positions_count': len(positions),
        'positions': positions,
        'total_trades': len(trades),
        'win_rate': win_rate,
    }

def generate_html(us_analysis, tw_analysis, us_paper, tw_paper, monday, friday):
    """Generate blog-ready HTML report."""
    
    date_str = friday.strftime('%Y-%m-%d')
    week_range = f"{monday.strftime('%m/%d')} - {friday.strftime('%m/%d')}"
    title = f"StockIQ 週報 — {week_range}"
    
    # US Buy candidates table
    us_buy_rows = ""
    for s in us_analysis.get('buy_list', []):
        symbol = s.get('symbol', s.get('ticker', ''))
        score = s.get('score', 0)
        phase = s.get('phase', 0)
        price = s.get('price', s.get('close', 0))
        us_buy_rows += f"<tr><td>{symbol}</td><td>{score}</td><td>{phase}</td><td>${price:,.2f}</td></tr>\n"
    
    # US Paper positions
    us_positions_rows = ""
    positions_list = us_paper.get('positions', [])
    if isinstance(positions_list, dict):
        positions_list = [{'symbol': k, **v} for k, v in positions_list.items()]
    for p in positions_list[:10]:
        symbol = p.get('symbol', p.get('ticker', ''))
        entry = p.get('entry_price', p.get('avg_cost', 0))
        current = p.get('current_price', p.get('last_price', entry))
        pnl_pct = ((current - entry) / entry * 100) if entry else 0
        color = '#16a34a' if pnl_pct >= 0 else '#dc2626'
        us_positions_rows += f"<tr><td>{symbol}</td><td>${entry:,.2f}</td><td>${current:,.2f}</td><td style='color:{color}'>{pnl_pct:+.1f}%</td></tr>\n"
    
    html = f"""<!DOCTYPE html>
<html lang="zh-TW">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{title} | StockIQ</title>
    <meta name="description" content="StockIQ {week_range} 週報：美股信號分析、模擬交易績效、板塊資金流向完整回顧。">
    <link rel="canonical" href="https://stockiq.tw/blog/{date_str}-weekly-report.html">
    <meta property="og:title" content="{title}">
    <meta property="og:description" content="StockIQ {week_range} 週報：美股信號分析、模擬交易績效、板塊資金流向完整回顧。">
    <meta property="og:url" content="https://stockiq.tw/blog/{date_str}-weekly-report.html">
    <meta property="og:type" content="article">
    <link rel="icon" href="/favicon.png">
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #f8fafc; color: #1e293b; line-height: 1.8; }}
        .nav {{ background: #1e1b4b; padding: 12px 20px; text-align: center; }}
        .nav a {{ color: #a5b4fc; text-decoration: none; font-size: 13px; margin: 0 12px; }}
        .nav a:hover {{ color: white; }}
        .nav .brand {{ color: white; font-weight: 800; font-size: 18px; margin-right: 20px; }}
        .container {{ max-width: 800px; margin: 0 auto; padding: 40px 20px; }}
        h1 {{ font-size: 28px; font-weight: 900; color: #1e1b4b; margin-bottom: 8px; }}
        h2 {{ font-size: 20px; font-weight: 800; color: #1e1b4b; margin: 32px 0 12px; border-left: 4px solid #4f46e5; padding-left: 12px; }}
        p {{ margin-bottom: 16px; color: #475569; font-size: 15px; }}
        .meta {{ font-size: 13px; color: #94a3b8; margin-bottom: 24px; }}
        .stat-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 12px; margin: 20px 0; }}
        .stat-card {{ background: white; border-radius: 10px; padding: 16px; text-align: center; border: 1px solid #e2e8f0; }}
        .stat-card .num {{ font-size: 24px; font-weight: 900; color: #4f46e5; }}
        .stat-card .label {{ font-size: 11px; color: #64748b; margin-top: 4px; }}
        table {{ width: 100%; border-collapse: collapse; margin: 16px 0; font-size: 14px; }}
        th {{ background: #f1f5f9; padding: 8px 12px; text-align: left; font-weight: 700; border-bottom: 2px solid #e2e8f0; }}
        td {{ padding: 8px 12px; border-bottom: 1px solid #f1f5f9; }}
        tr:hover {{ background: #fafafa; }}
        .disclaimer {{ background: #fef3c7; border: 1px solid #fcd34d; border-radius: 8px; padding: 16px; margin: 24px 0; font-size: 13px; color: #92400e; }}
        .cta {{ background: linear-gradient(135deg, #4f46e5, #7c3aed); color: white; text-decoration: none; padding: 12px 28px; border-radius: 8px; font-weight: 700; display: inline-block; margin: 16px 0; }}
        .cta:hover {{ opacity: 0.9; }}
        footer {{ text-align: center; padding: 40px 20px; color: #94a3b8; font-size: 12px; border-top: 1px solid #e2e8f0; margin-top: 48px; }}
        footer a {{ color: #f59e0b; text-decoration: none; font-weight: 700; }}
        @media (max-width: 600px) {{ h1 {{ font-size: 22px; }} .stat-grid {{ grid-template-columns: repeat(2, 1fr); }} }}
    </style>
    <script type="application/ld+json">
    {{
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": "{title}",
        "datePublished": "{date_str}",
        "author": {{ "@type": "Organization", "name": "StockIQ" }},
        "publisher": {{ "@type": "Organization", "name": "StockIQ", "url": "https://stockiq.tw" }}
    }}
    </script>
</head>
<body>
    <nav class="nav">
        <a href="/" class="brand">📊 StockIQ</a>
        <a href="/">美股</a>
        <a href="/tw/">台股</a>
        <a href="/blog/">Blog</a>
        <a href="/about.html">關於</a>
    </nav>
    <div class="container">
        <p class="meta">📅 {date_str} · StockIQ 週報</p>
        <h1>📊 {title}</h1>
        
        <h2>🇺🇸 美股信號總覽</h2>
        <div class="stat-grid">
            <div class="stat-card">
                <div class="num">{us_analysis.get('total', 0)}</div>
                <div class="label">掃描股票數</div>
            </div>
            <div class="stat-card">
                <div class="num">{us_analysis.get('buy_candidates', 0)}</div>
                <div class="label">買入候選 (≥7分)</div>
            </div>
            <div class="stat-card">
                <div class="num">{us_analysis.get('phase3_count', 0)}</div>
                <div class="label">Phase 3+ 股票</div>
            </div>
        </div>
        
        {"<h2>🎯 本週買入候選</h2><table><tr><th>股票</th><th>分數</th><th>Phase</th><th>價格</th></tr>" + us_buy_rows + "</table>" if us_buy_rows else ""}
        
        <h2>💼 模擬交易績效</h2>
        <div class="stat-grid">
            <div class="stat-card">
                <div class="num" style="color: {'#16a34a' if us_paper.get('total_return', 0) >= 0 else '#dc2626'}">{us_paper.get('total_return', 0):+.1f}%</div>
                <div class="label">總報酬率</div>
            </div>
            <div class="stat-card">
                <div class="num">${us_paper.get('nav', 0):,.0f}</div>
                <div class="label">淨值</div>
            </div>
            <div class="stat-card">
                <div class="num">{us_paper.get('win_rate', 0):.0f}%</div>
                <div class="label">勝率</div>
            </div>
            <div class="stat-card">
                <div class="num">{us_paper.get('positions_count', 0)}</div>
                <div class="label">持倉數</div>
            </div>
        </div>
        
        {"<h2>📈 當前持倉</h2><table><tr><th>股票</th><th>成本</th><th>現價</th><th>損益</th></tr>" + us_positions_rows + "</table>" if us_positions_rows else ""}
        
        <div class="disclaimer">
            ⚠️ <strong>免責聲明</strong>：本報告僅為模擬交易紀錄與教育用途，不構成投資建議。所有交易均為紙上模擬，不涉及真實資金。投資有風險，請獨立判斷。
        </div>
        
        <p>想看即時信號和完整分析？</p>
        <a href="/" class="cta">前往 StockIQ 主站 →</a>
        
        <p style="margin-top: 32px; font-size: 13px; color: #94a3b8;">
            更多文章：<a href="/blog/" style="color: #6366f1;">StockIQ Blog</a> · 
            <a href="/blog/{date_str}-weekly-report.html" style="color: #6366f1;">分享本文</a>
        </p>
    </div>
    <footer>
        <p>StockIQ — AI 量化選股平台 · <a href="https://buymeacoffee.com/SmartLifeCalendar">☕ 支持我們</a></p>
        <p>© 2026 StockIQ. All rights reserved.</p>
    </footer>
</body>
</html>"""
    
    return html, date_str

def upload_to_github(path, content, message):
    """Upload file to GitHub gh-pages branch."""
    api_url = f"https://api.github.com/repos/{REPO}/contents/{path}"
    
    import base64
    encoded = base64.b64encode(content.encode('utf-8')).decode('utf-8')
    
    # Check if file exists
    r = requests.get(api_url, headers=HEADERS, params={'ref': BRANCH})
    sha = r.json().get('sha') if r.status_code == 200 else None
    
    payload = {
        'message': message,
        'content': encoded,
        'branch': BRANCH,
    }
    if sha:
        payload['sha'] = sha
    
    r = requests.put(api_url, headers=HEADERS, json=payload)
    if r.status_code in (200, 201):
        print(f"✅ Uploaded {path}")
        return True
    else:
        print(f"❌ Failed to upload {path}: {r.status_code} {r.text[:200]}")
        return False


def update_blog_index_with_report(date_str):
    """Auto-update blog/index.html to include this weekly report."""
    import base64, re
    
    api_url = f"https://api.github.com/repos/{REPO}/contents/blog/index.html"
    
    # Fetch current index
    r = requests.get(api_url, headers=HEADERS, params={'ref': BRANCH})
    if r.status_code != 200:
        print(f"⚠️ Could not update blog index: {r.status_code}")
        return
    
    data = r.json()
    sha = data['sha']
    idx_content = base64.b64decode(data['content']).decode('utf-8')
    
    # Skip if already listed
    slug = f"{date_str}-weekly-report"
    if slug in idx_content:
        print(f"ℹ️ Weekly report already in blog index")
        return
    
    # Format date
    parts = date_str.split('-')
    display_date = f"{parts[0]}年{int(parts[1])}月{int(parts[2])}日"
    
    new_card = f"""
        <a class="post-card" href="/blog/{slug}.html">
            <div class="date">{display_date}</div>
            <h2>StockIQ 週報 {date_str}</h2>
            <p class="excerpt">本週市場回顧、訊號績效追蹤、板塊資金流向分析。</p>
            <div class="tags"><span class="tag">週報</span></div>
            <div class="read-more">閱讀全文 →</div>
        </a>
"""
    
    # Insert after market section title
    anchor = 'id="market"'
    pos = idx_content.find(anchor)
    if pos < 0:
        # Fallback: insert after 時事分析 section title
        anchor = '📰 時事分析'
        pos = idx_content.find(anchor)
    if pos < 0:
        print("⚠️ Could not find market section in blog index")
        return
    
    end_div = idx_content.find('</div>', pos)
    if end_div < 0:
        return
    insert_pos = end_div + len('</div>')
    
    updated = idx_content[:insert_pos] + '\n' + new_card + idx_content[insert_pos:]
    
    # Update count
    count_match = re.search(r'<a href="#market">([^<]*)<span class="count">(\d+)</span>', updated)
    if count_match:
        old_count = int(count_match.group(2))
        updated = updated.replace(
            f'href="#market">{count_match.group(1)}<span class="count">{old_count}</span>',
            f'href="#market">{count_match.group(1)}<span class="count">{old_count + 1}</span>',
            1
        )
    
    encoded = base64.b64encode(updated.encode('utf-8')).decode('utf-8')
    payload = {
        'message': f'Blog index: auto-add weekly report {date_str}',
        'content': encoded,
        'branch': BRANCH,
        'sha': sha,
    }
    r = requests.put(api_url, headers=HEADERS, json=payload)
    if r.status_code in (200, 201):
        print(f"✅ Blog index auto-updated with weekly report {date_str}")
    else:
        print(f"⚠️ Blog index update failed: {r.status_code}")


def main():
    print("📊 Generating StockIQ Weekly Report...")
    
    monday, friday = get_week_dates()
    print(f"Week: {monday} - {friday}")
    
    # Fetch data
    us_signals = fetch_json(SIGNALS_URL)
    tw_signals = fetch_json(TW_SIGNALS_URL)
    us_paper = fetch_json(PAPER_URL)
    tw_paper = fetch_json(TW_PAPER_URL)
    
    # Analyze
    us_analysis = analyze_signals(us_signals) if us_signals else {}
    tw_analysis = analyze_signals(tw_signals) if tw_signals else {}
    us_paper_analysis = analyze_paper_portfolio(us_paper) if us_paper else {}
    tw_paper_analysis = analyze_paper_portfolio(tw_paper) if tw_paper else {}
    
    # Generate HTML
    html, date_str = generate_html(us_analysis, tw_analysis, us_paper_analysis, tw_paper_analysis, monday, friday)
    
    # Upload
    path = f"blog/{date_str}-weekly-report.html"
    success = upload_to_github(path, html, f"📊 Weekly report {date_str}")
    
    if success:
        print(f"✅ Weekly report published: https://stockiq.tw/blog/{date_str}-weekly-report.html")
        update_blog_index_with_report(date_str)
        # Gate 1: Interlock verification
        try:
            from interlock import verify_url
            verify_url(f'https://stockiq.tw/blog/{date_str}-weekly-report.html', '週報')
        except Exception:
            pass
    
    return success

if __name__ == '__main__':
    success = main()
    sys.exit(0 if success else 1)
