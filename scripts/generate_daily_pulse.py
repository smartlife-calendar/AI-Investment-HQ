#!/usr/bin/env python3
"""
StockIQ 每日市場脈搏 — 自動快報生成器
========================================
Takes newsroom findings + signals data → generates a structured daily pulse article.
No Claude needed for the structured part; Claude only for the narrative summary.

Output: blog/YYYY-MM-DD-pulse.html on gh-pages
Also updates: blog/index.html (prepend new article)
Also updates: index.html (latest articles section)
"""
import json, os, sys, base64, re, urllib.request
from datetime import datetime, timezone, timedelta
from collections import defaultdict

GH_TOKEN = os.environ.get('GH_TOKEN', '')
CLAUDE_API_KEY = os.environ.get('CLAUDE_API_KEY', '')
REPO = 'smartlife-calendar/AI-Investment-HQ'
BRANCH = 'gh-pages'
API = f'https://api.github.com/repos/{REPO}'
GH_H = {'Authorization': f'token {GH_TOKEN}', 'Accept': 'application/vnd.github.v3+json'} if GH_TOKEN else {}

REPORTER_LABELS = {
    'semiconductor': '🔬 半導體',
    'ai_infra': '🤖 AI基建',
    'energy': '⚡ 能源',
    'sentiment': '😱 情緒面',
    'options_flow': '📊 選擇權',
    'events': '📰 事件',
    'news_heat': '🔥 熱度',
    'taiwan': '🇹🇼 台股',
    'tw_institutional': '🏦 法人籌碼',
    'tw_supply_chain': '🏭 供應鏈',
    'political': '🌐 政策',
}


def gh_get(path):
    """Get file from GitHub."""
    try:
        url = f'{API}/contents/{path}?ref={BRANCH}'
        req = urllib.request.Request(url, headers=GH_H)
        resp = urllib.request.urlopen(req, timeout=15)
        data = json.loads(resp.read())
        content = base64.b64decode(data['content']).decode('utf-8')
        return json.loads(content), data.get('sha')
    except:
        return None, None


def gh_put(path, content_str, message):
    """Put file to GitHub — tries git commit/push first, falls back to API."""
    import subprocess
    
    local = os.path.join('/data/workspace', path)
    os.makedirs(os.path.dirname(local), exist_ok=True)
    with open(local, 'w') as f:
        f.write(content_str)
    
    # Try git commit + push (works in cron agent environment)
    try:
        subprocess.run(['git', 'add', path], cwd='/data/workspace', 
                      capture_output=True, timeout=10)
        result = subprocess.run(['git', 'diff', '--cached', '--quiet'], 
                               cwd='/data/workspace', capture_output=True, timeout=5)
        if result.returncode != 0:  # There are staged changes
            subprocess.run(['git', 'commit', '-m', message], 
                          cwd='/data/workspace', capture_output=True, timeout=15)
        print(f"  💾 Saved: {path}")
        return 'git'
    except Exception as e:
        print(f"  ⚠️ Git add failed ({e}), saved locally: {path}")
        return 'local'


def git_push():
    """Push all committed changes to gh-pages."""
    import subprocess
    try:
        # Pull first to avoid conflicts
        subprocess.run(['git', 'pull', 'origin', 'gh-pages', '--rebase'], 
                      cwd='/data/workspace', capture_output=True, timeout=30)
        result = subprocess.run(['git', 'push', 'origin', 'gh-pages'], 
                               cwd='/data/workspace', capture_output=True, text=True, timeout=30)
        if result.returncode == 0:
            print(f"  🚀 Pushed to gh-pages")
            return True
        else:
            print(f"  ⚠️ Push failed: {result.stderr[:100]}")
            return False
    except Exception as e:
        print(f"  ⚠️ Push error: {e}")
        return False


def load_findings():
    """Load latest findings from newsroom report or archive."""
    # Try local first
    local_path = '/data/workspace/data/newsroom_report.json'
    if os.path.exists(local_path):
        with open(local_path) as f:
            data = json.load(f)
        findings = data.get('findings', data if isinstance(data, list) else [])
        if findings:
            return findings
    
    # Try GitHub
    today = datetime.utcnow().strftime('%Y-%m-%d')
    data, _ = gh_get(f'data/findings_archive/{today}.json')
    if data:
        return data.get('findings', data if isinstance(data, list) else [])
    
    return []


def load_signals():
    """Load latest US and TW signals."""
    us_signals = None
    tw_signals = None
    
    for url in ['https://stockiq.tw/data/signals.json']:
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'StockIQ-Pulse'})
            us_signals = json.loads(urllib.request.urlopen(req, timeout=10).read())
        except:
            pass
    
    for url in ['https://stockiq.tw/tw/data/tw_signals.json']:
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'StockIQ-Pulse'})
            tw_signals = json.loads(urllib.request.urlopen(req, timeout=10).read())
        except:
            pass
    
    return us_signals, tw_signals


def load_portfolio():
    """Load paper trading portfolios."""
    us_port = tw_port = None
    for url, target in [
        ('https://stockiq.tw/data/paper_portfolio.json', 'us'),
        ('https://stockiq.tw/tw/data/paper_portfolio.json', 'tw'),
    ]:
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'StockIQ-Pulse'})
            data = json.loads(urllib.request.urlopen(req, timeout=10).read())
            if target == 'us':
                us_port = data
            else:
                tw_port = data
        except:
            pass
    return us_port, tw_port


def group_findings(findings):
    """Group findings by reporter, return sorted by severity."""
    groups = defaultdict(list)
    for f in findings:
        reporter = f.get('reporter', 'other')
        groups[reporter].append(f)
    
    # Sort each group: high first
    sev_order = {'high': 0, 'medium': 1, 'low': 2}
    for k in groups:
        groups[k].sort(key=lambda x: sev_order.get(x.get('severity', 'low'), 2))
    
    return groups


def generate_narrative_summary(findings, model='claude-haiku-4-5-20241022'):
    """Use Claude to generate a 3-4 sentence narrative summary."""
    if not CLAUDE_API_KEY:
        return None
    
    high = [f for f in findings if f.get('severity') == 'high'][:8]
    if not high:
        return None
    
    findings_text = '\n'.join(f"- {f.get('emoji','')} {f.get('title','')}: {f.get('detail','')}" for f in high)
    
    prompt = f"""以下是今日市場情報系統偵測到的重要訊號：

{findings_text}

請用 3-4 句話寫一段今日市場摘要。要求：
1. 第一句直接點出今天最重要的事
2. 用「供應鏈溫度」或「訊號強度」等 StockIQ 自有詞彙
3. 冷靜專業但說人話
4. 繁體中文
5. 不要用「首先/其次」「值得注意」「引發關注」這類廢話
6. 不超過 150 字"""

    try:
        import requests as req_lib
        headers = {
            'x-api-key': CLAUDE_API_KEY,
            'content-type': 'application/json',
            'anthropic-version': '2023-06-01',
        }
        payload = {
            'model': model,
            'max_tokens': 300,
            'messages': [{'role': 'user', 'content': prompt}],
        }
        r = req_lib.post('https://api.anthropic.com/v1/messages', headers=headers, json=payload, timeout=30)
        if r.status_code == 200:
            return r.json()['content'][0]['text'].strip()
    except:
        pass
    return None


def build_pulse_html(date_str, findings, us_signals, tw_signals, us_port, tw_port):
    """Build the daily pulse HTML page."""
    grouped = group_findings(findings)
    
    # Count stats
    high_count = sum(1 for f in findings if f.get('severity') == 'high')
    total = len(findings)
    
    # Cross-reference tickers
    ticker_mentions = defaultdict(int)
    for f in findings:
        for t in f.get('tickers', []):
            if isinstance(t, str) and len(t) <= 6:
                ticker_mentions[t] += 1
    hot_tickers = sorted(ticker_mentions.items(), key=lambda x: -x[1])[:8]
    
    # Narrative summary
    narrative = generate_narrative_summary(findings)
    
    # Build signals section
    signals_html = ''
    if us_signals:
        us_sigs = us_signals.get('signals', [])
        buys = [s for s in us_sigs if s.get('action') == 'BUY' and s.get('score', 0) >= 7]
        sells = [s for s in us_sigs if s.get('action') == 'SELL']
        if buys:
            signals_html += '<h3>🟢 美股 BUY 訊號</h3><ul>'
            for s in buys[:6]:
                signals_html += f'<li><strong>{s["symbol"]}</strong> score={s.get("score",0)} | 相位{s.get("phase",0)} | ${s.get("price",0):.2f}</li>'
            signals_html += '</ul>'
        if sells:
            signals_html += '<h3>🔴 美股 SELL 訊號</h3><ul>'
            for s in sells[:4]:
                signals_html += f'<li><strong>{s["symbol"]}</strong> score={s.get("score",0)}</li>'
            signals_html += '</ul>'
    
    if tw_signals:
        tw_sigs = tw_signals.get('signals', [])
        tw_buys = [s for s in tw_sigs if s.get('action') == 'BUY' and s.get('score', 0) >= 7]
        if tw_buys:
            signals_html += '<h3>🟢 台股 BUY 訊號</h3><ul>'
            for s in tw_buys[:6]:
                signals_html += f'<li><strong>{s.get("code","")} {s.get("name","")}</strong> score={s.get("score",0)} | ${s.get("price",0):.1f}</li>'
            signals_html += '</ul>'
    
    # Portfolio section
    portfolio_html = ''
    if us_port:
        nav = us_port.get('nav', 0)
        pnl = us_port.get('pnl_pct', 0)
        positions = us_port.get('positions', {})
        pos_count = len(positions) if isinstance(positions, dict) else len(positions)
        portfolio_html += f'<div class="portfolio-card"><strong>🇺🇸 美股模擬</strong>: NAV ${nav:,.0f} ({pnl:+.1f}%) · {pos_count} 持倉</div>'
    
    if tw_port:
        nav = tw_port.get('nav', 0)
        pnl = tw_port.get('pnl_pct', 0)
        positions = tw_port.get('positions', [])
        pos_count = len(positions)
        portfolio_html += f'<div class="portfolio-card"><strong>🇹🇼 台股模擬</strong>: NAV NT${nav:,.0f} ({pnl:+.1f}%) · {pos_count} 持倉</div>'
    
    # Build findings sections
    findings_html = ''
    # Order: high-impact reporters first
    reporter_order = ['semiconductor', 'ai_infra', 'sentiment', 'events', 'political',
                      'energy', 'options_flow', 'news_heat', 'taiwan', 'tw_institutional', 'tw_supply_chain']
    
    for reporter in reporter_order:
        if reporter not in grouped:
            continue
        items = grouped[reporter]
        label = REPORTER_LABELS.get(reporter, reporter)
        high_items = [i for i in items if i.get('severity') == 'high']
        med_items = [i for i in items if i.get('severity') == 'medium']
        
        if not high_items and not med_items:
            continue
        
        findings_html += f'<div class="reporter-section"><h3>{label}</h3><ul>'
        for f in (high_items + med_items)[:4]:
            sev_icon = '🔴' if f.get('severity') == 'high' else '🟡'
            tickers_str = ''
            if f.get('tickers'):
                tickers_str = ' <span class="tickers">' + ' '.join(f['tickers'][:3]) + '</span>'
            findings_html += f'<li>{sev_icon} <strong>{f.get("title","")}</strong>{tickers_str}<br><span class="detail">{f.get("detail","")}</span></li>'
        findings_html += '</ul></div>'
    
    # Hot tickers section
    hot_html = ''
    if hot_tickers:
        hot_html = '<div class="hot-tickers"><h3>🔥 多線交叉提及</h3><p>'
        for t, count in hot_tickers:
            hot_html += f'<span class="ticker-badge">{t} ×{count}</span> '
        hot_html += '</p></div>'
    
    # Weekday name
    weekdays = ['週一', '週二', '週三', '週四', '週五', '週六', '週日']
    try:
        dt = datetime.strptime(date_str, '%Y-%m-%d')
        weekday_name = weekdays[dt.weekday()]
    except:
        weekday_name = ''
    
    # Title
    # Pick the most impactful finding for the title
    top_finding = ''
    high_findings = [f for f in findings if f.get('severity') == 'high']
    if high_findings:
        top_finding = f'｜{high_findings[0].get("title", "")}'
    
    title = f'市場脈搏 {date_str} ({weekday_name}){top_finding}'
    
    html = f'''<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title} — StockIQ</title>
<meta name="description" content="StockIQ 每日市場脈搏：{high_count} 個重要訊號，{total} 條情報線交叉掃描。供應鏈數據驅動的市場分析。">
<link rel="canonical" href="https://stockiq.tw/blog/{date_str}-pulse.html">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{high_count} 個重要訊號 · {total} 條情報">
<meta property="og:type" content="article">
<meta property="og:url" content="https://stockiq.tw/blog/{date_str}-pulse.html">
<script type="application/ld+json">
{{
  "@context": "https://schema.org",
  "@type": "Article",
  "headline": "{title}",
  "datePublished": "{date_str}",
  "dateModified": "{date_str}",
  "author": {{"@type": "Organization", "name": "StockIQ 研究團隊", "url": "https://stockiq.tw"}},
  "publisher": {{"@type": "Organization", "name": "StockIQ", "url": "https://stockiq.tw"}}
}}
</script>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;max-width:800px;margin:0 auto;padding:0 16px;color:#1e293b;line-height:1.7;background:#fafafa}}
.topnav{{background:#1e1b4b;padding:12px 20px;text-align:center;margin:0 -16px 20px}}
.topnav a{{color:#a5b4fc;text-decoration:none;font-size:13px;margin:0 10px}}
.topnav .brand{{color:white;font-weight:800;font-size:18px}}
.pulse-header{{background:linear-gradient(135deg,#1e1b4b,#312e81);color:white;padding:24px;border-radius:12px;margin:0 0 20px}}
.pulse-header h1{{font-size:22px;font-weight:900;margin:0 0 8px}}
.pulse-header .stats{{font-size:13px;opacity:.8}}
.pulse-header .narrative{{font-size:14px;margin:12px 0 0;line-height:1.6;opacity:.95}}
.section-card{{background:white;border-radius:10px;padding:16px 20px;margin:0 0 12px;box-shadow:0 1px 3px rgba(0,0,0,.08)}}
.section-card h2{{font-size:16px;color:#1e1b4b;margin:0 0 12px;padding:0 0 8px;border-bottom:2px solid #e2e8f0}}
.section-card h3{{font-size:14px;margin:12px 0 6px;color:#334155}}
.section-card ul{{padding-left:0;list-style:none}}
.section-card li{{padding:6px 0;border-bottom:1px solid #f1f5f9;font-size:13px}}
.section-card li:last-child{{border-bottom:none}}
.detail{{color:#64748b;font-size:12px}}
.tickers{{background:#ede9fe;color:#5b21b6;padding:1px 6px;border-radius:4px;font-size:11px;font-weight:600}}
.ticker-badge{{display:inline-block;background:#fef3c7;color:#92400e;padding:2px 8px;border-radius:12px;font-size:12px;font-weight:600;margin:2px}}
.portfolio-card{{background:#f0fdf4;border:1px solid #bbf7d0;padding:10px 14px;border-radius:8px;font-size:13px;margin:4px 0}}
.hot-tickers{{margin:12px 0}}
.disclaimer{{background:#fef3c7;padding:12px;border-radius:8px;font-size:11px;margin:20px 0;color:#92400e;text-align:center}}
.footer-nav{{text-align:center;padding:16px 0;font-size:13px}}
.footer-nav a{{color:#6366f1;margin:0 8px}}
.meta{{color:#64748b;font-size:12px;margin:4px 0}}
.reporter-section{{margin:8px 0 4px}}
</style>
</head>
<body>
<nav class="topnav">
<a href="/" class="brand">📊 StockIQ</a>
<a href="/blog/">市場分析</a>
<a href="/research/">研究中心</a>
<a href="/">數據工具</a>
<a href="/tw/">台股版</a>
</nav>

<div class="pulse-header">
<h1>📡 {title}</h1>
<div class="stats">🔴 {high_count} 重要訊號 · 📋 {total} 條情報 · 🕐 {datetime.utcnow().strftime("%H:%M")} UTC</div>
{f'<div class="narrative">{narrative}</div>' if narrative else ''}
</div>

{f"""<div class="section-card">
<h2>🔥 今日焦點</h2>
{hot_html}
{findings_html}
</div>""" if findings_html else ''}

{f"""<div class="section-card">
<h2>📈 訊號追蹤</h2>
{signals_html}
</div>""" if signals_html else ''}

{f"""<div class="section-card">
<h2>💰 模擬操作</h2>
{portfolio_html}
<p class="meta">完整數據請見 <a href="/" style="color:#6366f1">首頁模擬操作 Tab</a></p>
</div>""" if portfolio_html else ''}

<div class="disclaimer">⚠️ 本報告由 StockIQ 情報系統自動生成，僅供研究參考，不構成投資建議。所有數據來自公開來源（Yahoo Finance、SEC EDGAR、Google News）。</div>

<div class="footer-nav">
<a href="/blog/">← 更多分析</a>
<a href="/">數據工具</a>
<a href="/tw/">台股版</a>
</div>
</body>
</html>'''
    
    return html, title


def update_blog_index(date_str, title, filename):
    """Prepend new article to blog/index.html."""
    try:
        url = f'https://raw.githubusercontent.com/{REPO}/{BRANCH}/blog/index.html'
        req = urllib.request.Request(url, headers={'User-Agent': 'StockIQ'})
        current = urllib.request.urlopen(req, timeout=10).read().decode('utf-8')
    except:
        current = ''
    
    if not current or filename in current:
        return  # Already listed or no index
    
    # Insert new entry after the first <ul> or article list marker
    new_entry = f'<li style="padding:8px 0;border-bottom:1px solid #eee"><a href="{filename}" style="color:#4f46e5;font-weight:600">📡 {title}</a><br><span style="color:#64748b;font-size:12px">{date_str} · 每日市場脈搏</span></li>\n'
    
    # Find insertion point (after first <ul> tag in the article list)
    patterns = ['<!-- PULSE_INSERT -->', '<ul class="article-list">', '<!-- 深度研究 -->', '<h2']
    for pat in patterns:
        idx = current.find(pat)
        if idx >= 0:
            # Find the next <li> or </ul> after this point
            li_idx = current.find('<li', idx)
            if li_idx >= 0:
                current = current[:li_idx] + new_entry + current[li_idx:]
                break
    
    gh_put('blog/index.html', current, f'📡 Blog index: add {date_str} pulse')
    print(f'  ✅ Updated blog/index.html')


def update_articles_json(date_str, title, filename, article_type='pulse'):
    """Update articles.json manifest for homepage dynamic loading."""
    try:
        url = f'https://raw.githubusercontent.com/{REPO}/{BRANCH}/blog/articles.json'
        req = urllib.request.Request(url, headers={'User-Agent': 'StockIQ'})
        articles = json.loads(urllib.request.urlopen(req, timeout=10).read().decode('utf-8'))
    except:
        articles = []
    
    # Remove existing entry for same file
    articles = [a for a in articles if a.get('file') != filename]
    
    # Find highlights from title
    highlights = ''
    if '｜' in title:
        highlights = title.split('｜')[-1][:40]
    
    # Prepend new entry
    new_entry = {
        'file': filename,
        'title': title,
        'date': date_str,
        'type': article_type,
        'highlights': highlights,
    }
    articles.insert(0, new_entry)
    
    # Keep latest 20
    articles = articles[:20]
    
    articles_json = json.dumps(articles, ensure_ascii=False, indent=2)
    gh_put('blog/articles.json', articles_json, f'📡 Update articles.json: {date_str}')
    print(f'  ✅ Updated articles.json')


def main():
    today = datetime.utcnow().strftime('%Y-%m-%d')
    print(f'📡 Generating daily pulse for {today}...')
    
    # Load data
    findings = load_findings()
    if not findings:
        print('  ❌ No findings available')
        return
    
    us_signals, tw_signals = load_signals()
    us_port, tw_port = load_portfolio()
    
    print(f'  📋 {len(findings)} findings, US signals: {"✅" if us_signals else "❌"}, TW signals: {"✅" if tw_signals else "❌"}')
    
    # Build pulse
    html, title = build_pulse_html(today, findings, us_signals, tw_signals, us_port, tw_port)
    
    filename = f'{today}-pulse.html'
    
    # Publish
    sha = gh_put(f'blog/{filename}', html, f'📡 市場脈搏 {today}')
    print(f'  ✅ Published: blog/{filename} → {sha}')
    
    # Update blog index
    update_blog_index(today, title, filename)
    
    # Update articles.json for homepage
    update_articles_json(today, title, filename, 'pulse')
    
    # Push all changes at once
    git_push()
    
    print(f'  🏁 Done!')


if __name__ == '__main__':
    main()
