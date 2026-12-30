#!/usr/bin/env python3
"""
StockIQ Monthly Report Generator
Generates comprehensive monthly performance report.
Runs on 1st of each month via cron.
"""

import json
import requests
import datetime
import os
import sys
import base64

GH_TOKEN = os.environ.get('GH_TOKEN', '')
if not GH_TOKEN:
    _gh_key_path = '/data/.openclaw/secrets/gh_token'
    if os.path.exists(_gh_key_path):
        with open(_gh_key_path) as _f:
            GH_TOKEN = _f.read().strip()
REPO = 'smartlife-calendar/AI-Investment-HQ'
BRANCH = 'gh-pages'
HEADERS = {'Authorization': f'token {GH_TOKEN}'}

PAPER_URL = f'https://raw.githubusercontent.com/{REPO}/{BRANCH}/data/paper_portfolio.json'
TW_PAPER_URL = f'https://raw.githubusercontent.com/{REPO}/{BRANCH}/tw/data/paper_portfolio.json'

def fetch_json(url):
    try:
        r = requests.get(f"{url}?t={int(datetime.datetime.now().timestamp())}", timeout=30)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print(f"Error: {e}")
        return None

def upload_to_github(path, content, message):
    api_url = f"https://api.github.com/repos/{REPO}/contents/{path}"
    encoded = base64.b64encode(content.encode('utf-8')).decode('utf-8')
    
    r = requests.get(api_url, headers=HEADERS, params={'ref': BRANCH})
    sha = r.json().get('sha') if r.status_code == 200 else None
    
    payload = {'message': message, 'content': encoded, 'branch': BRANCH}
    if sha:
        payload['sha'] = sha
    
    r = requests.put(api_url, headers=HEADERS, json=payload)
    return r.status_code in (200, 201)

def generate_monthly_html(us_paper, tw_paper, year, month):
    month_str = f"{year}-{month:02d}"
    title = f"StockIQ {year}年{month}月 績效報告"
    
    # US Portfolio stats
    us_nav = us_paper.get('nav', us_paper.get('total_value', 30000)) if us_paper else 30000
    us_initial = us_paper.get('initial_capital', 30000) if us_paper else 30000
    us_return = ((us_nav - us_initial) / us_initial * 100) if us_initial else 0
    us_positions = us_paper.get('positions', {}) if us_paper else {}
    if isinstance(us_positions, dict):
        us_positions = [{'symbol': k, **v} for k, v in us_positions.items()]
    us_trades = us_paper.get('closed_trades', us_paper.get('trades', [])) if us_paper else []
    if isinstance(us_trades, dict):
        us_trades = [{'symbol': k, **v} for k, v in us_trades.items()]
    us_cash = us_paper.get('cash', 0) if us_paper else 0
    
    # Win rate
    closed = [t for t in us_trades if t.get('action') in ('SELL', 'T1', 'T2', 'STOP')]
    wins = [t for t in closed if t.get('profit', t.get('pnl', 0)) > 0]
    win_rate = (len(wins) / len(closed) * 100) if closed else 0
    
    # TW Portfolio stats
    tw_nav = tw_paper.get('nav', tw_paper.get('total_value', 1000000)) if tw_paper else 1000000
    tw_initial = tw_paper.get('initial_capital', 1000000) if tw_paper else 1000000
    tw_return = ((tw_nav - tw_initial) / tw_initial * 100) if tw_initial else 0
    
    # Positions table
    pos_rows = ""
    for p in us_positions:
        sym = p.get('symbol', p.get('ticker', ''))
        entry = p.get('entry_price', p.get('avg_cost', 0))
        current = p.get('current_price', p.get('last_price', entry))
        shares = p.get('shares', p.get('quantity', 0))
        pnl = (current - entry) * shares if entry else 0
        pnl_pct = ((current - entry) / entry * 100) if entry else 0
        color = '#16a34a' if pnl >= 0 else '#dc2626'
        pos_rows += f"<tr><td><strong>{sym}</strong></td><td>{shares}</td><td>${entry:,.2f}</td><td>${current:,.2f}</td><td style='color:{color}'>${pnl:+,.0f} ({pnl_pct:+.1f}%)</td></tr>\n"
    
    # Trades table
    trade_rows = ""
    for t in us_trades[-15:]:  # Last 15 trades
        action = t.get('action', '')
        sym = t.get('symbol', t.get('ticker', ''))
        price = t.get('price', 0)
        date = t.get('date', '')
        profit = t.get('profit', t.get('pnl', ''))
        profit_str = f"${profit:+,.0f}" if isinstance(profit, (int, float)) else str(profit)
        trade_rows += f"<tr><td>{date}</td><td>{action}</td><td>{sym}</td><td>${price:,.2f}</td><td>{profit_str}</td></tr>\n"
    
    html = f"""<!DOCTYPE html>
<html lang="zh-TW">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{title} | StockIQ</title>
    <meta name="description" content="StockIQ {month_str} 月度績效報告：美股模擬交易報酬率 {us_return:+.1f}%，台股報酬率 {tw_return:+.1f}%。完整持倉與交易紀錄。">
    <link rel="canonical" href="https://stockiq.tw/blog/{month_str}-monthly-report.html">
    <meta property="og:title" content="{title}">
    <meta property="og:type" content="article">
    <link rel="icon" href="/favicon.png">
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #f8fafc; color: #1e293b; line-height: 1.8; }}
        .nav {{ background: #1e1b4b; padding: 12px 20px; text-align: center; }}
        .nav a {{ color: #a5b4fc; text-decoration: none; font-size: 13px; margin: 0 12px; }}
        .nav .brand {{ color: white; font-weight: 800; font-size: 18px; margin-right: 20px; }}
        .container {{ max-width: 800px; margin: 0 auto; padding: 40px 20px; }}
        h1 {{ font-size: 28px; font-weight: 900; color: #1e1b4b; margin-bottom: 8px; }}
        h2 {{ font-size: 20px; font-weight: 800; color: #1e1b4b; margin: 32px 0 12px; border-left: 4px solid #4f46e5; padding-left: 12px; }}
        p {{ margin-bottom: 16px; color: #475569; font-size: 15px; }}
        .meta {{ font-size: 13px; color: #94a3b8; margin-bottom: 24px; }}
        .hero-stats {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 16px; margin: 24px 0; }}
        .hero-stat {{ background: white; border-radius: 12px; padding: 20px; text-align: center; border: 1px solid #e2e8f0; box-shadow: 0 1px 3px rgba(0,0,0,0.05); }}
        .hero-stat .num {{ font-size: 28px; font-weight: 900; }}
        .hero-stat .label {{ font-size: 12px; color: #64748b; margin-top: 4px; }}
        .green {{ color: #16a34a; }}
        .red {{ color: #dc2626; }}
        table {{ width: 100%; border-collapse: collapse; margin: 16px 0; font-size: 13px; }}
        th {{ background: #f1f5f9; padding: 8px 10px; text-align: left; font-weight: 700; border-bottom: 2px solid #e2e8f0; }}
        td {{ padding: 8px 10px; border-bottom: 1px solid #f1f5f9; }}
        .disclaimer {{ background: #fef3c7; border: 1px solid #fcd34d; border-radius: 8px; padding: 16px; margin: 24px 0; font-size: 13px; color: #92400e; }}
        .cta {{ background: linear-gradient(135deg, #4f46e5, #7c3aed); color: white; text-decoration: none; padding: 12px 28px; border-radius: 8px; font-weight: 700; display: inline-block; margin: 16px 0; }}
        footer {{ text-align: center; padding: 40px 20px; color: #94a3b8; font-size: 12px; border-top: 1px solid #e2e8f0; margin-top: 48px; }}
        footer a {{ color: #f59e0b; text-decoration: none; font-weight: 700; }}
    </style>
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
        <p class="meta">📅 {month_str} · StockIQ 月度報告</p>
        <h1>📊 {title}</h1>
        <p>以下是 StockIQ 量化信號系統在 {year} 年 {month} 月的完整模擬交易績效。所有交易均為紙上模擬，每筆交易都可從歷史數據驗證。</p>
        
        <h2>🇺🇸 美股模擬組合</h2>
        <div class="hero-stats">
            <div class="hero-stat">
                <div class="num {'green' if us_return >= 0 else 'red'}">{us_return:+.1f}%</div>
                <div class="label">累計報酬率</div>
            </div>
            <div class="hero-stat">
                <div class="num">${us_nav:,.0f}</div>
                <div class="label">淨資產價值</div>
            </div>
            <div class="hero-stat">
                <div class="num">{win_rate:.0f}%</div>
                <div class="label">交易勝率</div>
            </div>
            <div class="hero-stat">
                <div class="num">{len(us_positions)}</div>
                <div class="label">持倉數量</div>
            </div>
        </div>
        
        <h2>📈 當前持倉明細</h2>
        <table>
            <tr><th>股票</th><th>股數</th><th>成本</th><th>現價</th><th>損益</th></tr>
            {pos_rows if pos_rows else "<tr><td colspan='5' style='text-align:center;color:#94a3b8'>目前無持倉</td></tr>"}
        </table>
        
        <h2>📋 近期交易紀錄</h2>
        <table>
            <tr><th>日期</th><th>動作</th><th>股票</th><th>價格</th><th>損益</th></tr>
            {trade_rows if trade_rows else "<tr><td colspan='5' style='text-align:center;color:#94a3b8'>本月無交易</td></tr>"}
        </table>
        
        <h2>🇹🇼 台股模擬組合</h2>
        <div class="hero-stats">
            <div class="hero-stat">
                <div class="num {'green' if tw_return >= 0 else 'red'}">{tw_return:+.1f}%</div>
                <div class="label">累計報酬率</div>
            </div>
            <div class="hero-stat">
                <div class="num">NT${tw_nav:,.0f}</div>
                <div class="label">淨資產價值</div>
            </div>
        </div>
        
        <div class="disclaimer">
            ⚠️ <strong>免責聲明</strong>：本報告僅為模擬交易紀錄與教育用途，不構成投資建議。所有交易均為紙上模擬，不涉及真實資金。過去績效不代表未來表現。投資有風險，請獨立判斷。
        </div>
        
        <a href="/" class="cta">前往 StockIQ 查看即時信號 →</a>
        
        <p style="margin-top: 24px;">
            <a href="/blog/" style="color: #6366f1;">← 更多文章</a>
        </p>
    </div>
    <footer>
        <p>StockIQ — AI 量化選股平台 · <a href="https://buymeacoffee.com/SmartLifeCalendar">☕ 支持我們</a></p>
    </footer>
</body>
</html>"""
    
    return html

def main():
    today = datetime.date.today()
    # Report for last month
    if today.day <= 5:
        report_date = today.replace(day=1) - datetime.timedelta(days=1)
    else:
        report_date = today
    
    year = report_date.year
    month = report_date.month
    month_str = f"{year}-{month:02d}"
    
    print(f"📊 Generating monthly report for {month_str}...")
    
    us_paper = fetch_json(PAPER_URL)
    tw_paper = fetch_json(TW_PAPER_URL)
    
    html = generate_monthly_html(us_paper, tw_paper, year, month)
    
    path = f"blog/{month_str}-monthly-report.html"
    success = upload_to_github(path, html, f"📊 Monthly report {month_str}")
    
    if success:
        print(f"✅ Published: https://stockiq.tw/blog/{month_str}-monthly-report.html")
    
    return success

if __name__ == '__main__':
    sys.exit(0 if main() else 1)
