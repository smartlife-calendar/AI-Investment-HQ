#!/usr/bin/env python3
"""
StockIQ 每日市場脈搏 — 敘事型日報生成器 v2
=============================================
核心轉變: 數據報表 → 有觀點的分析短文

流程:
1. 讀 newsroom findings（含異常偵探的「為什麼」）
2. 挑出 1-2 個最重要的故事
3. 用 Claude 寫成 500-800 字的分析短文
4. 沒有 Claude 就用結構化模板（也是敘事，不是列表）

Output: blog/YYYY-MM-DD-pulse.html
"""
import json, os, sys, base64, re, urllib.request, subprocess
from datetime import datetime, timezone, timedelta
from collections import defaultdict

CLAUDE_API_KEY = os.environ.get('CLAUDE_API_KEY', '')
REPO = 'smartlife-calendar/AI-Investment-HQ'
BRANCH = 'gh-pages'
DATA_DIR = '/data/workspace/data'

# StockIQ 品牌用語
BANNED_WORDS = ['大人', '韭菜', '了尾仔', '蘇媽', '老黃', '三爺', '沃大人',
                '咪小', '首先', '值得注意', '引發關注', '不容忽視']


def gh_put(path, content_str, message):
    """Save file and git add."""
    local = os.path.join('/data/workspace', path)
    os.makedirs(os.path.dirname(local), exist_ok=True)
    with open(local, 'w') as f:
        f.write(content_str)
    try:
        subprocess.run(['git', 'add', path], cwd='/data/workspace',
                      capture_output=True, timeout=10)
        print(f"  💾 Saved: {path}")
    except Exception as e:
        print(f"  ⚠️ Git add failed ({e})")


def git_push(message):
    """Commit and push all staged changes."""
    try:
        # Commit
        result = subprocess.run(
            ['git', 'diff', '--cached', '--quiet'],
            cwd='/data/workspace', capture_output=True, timeout=5)
        if result.returncode == 0:
            print("  ℹ️ Nothing to commit")
            return True
        subprocess.run(['git', 'commit', '-m', message],
                      cwd='/data/workspace', capture_output=True, timeout=15)
        # Pull + push
        subprocess.run(['git', 'pull', 'origin', 'gh-pages', '--rebase'],
                      cwd='/data/workspace', capture_output=True, timeout=30)
        result = subprocess.run(['git', 'push', 'origin', 'gh-pages'],
                               cwd='/data/workspace', capture_output=True, text=True, timeout=30)
        if result.returncode == 0:
            print("  🚀 Pushed to gh-pages")
            return True
        else:
            print(f"  ⚠️ Push failed: {result.stderr[:100]}")
            return False
    except Exception as e:
        print(f"  ⚠️ Push error: {e}")
        return False


def load_findings():
    """Load findings from newsroom report."""
    local_path = os.path.join(DATA_DIR, 'newsroom_report.json')
    if os.path.exists(local_path):
        with open(local_path) as f:
            data = json.load(f)
        return data.get('findings', data if isinstance(data, list) else [])
    return []


def load_signals():
    """Load US and TW signals."""
    us, tw = None, None
    for url, label in [
        ('https://stockiq.tw/data/signals.json', 'us'),
        ('https://stockiq.tw/tw/data/tw_signals.json', 'tw'),
    ]:
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'StockIQ-Pulse'})
            data = json.loads(urllib.request.urlopen(req, timeout=10).read())
            if label == 'us': us = data
            else: tw = data
        except:
            pass
    return us, tw


def pick_stories(findings):
    """Pick 1-3 best stories from findings for the narrative."""
    high = [f for f in findings if f.get('severity') == 'high']
    
    # Prioritize anomaly detective findings (they have "why")
    anomalies = [f for f in high if f.get('reporter') == 'anomaly_detective']
    others = [f for f in high if f.get('reporter') != 'anomaly_detective']
    
    stories = anomalies[:2] + others[:3]
    
    if not stories:
        # Fallback to medium severity
        stories = sorted(findings, key=lambda x: {'high': 0, 'medium': 1, 'low': 2}.get(x.get('severity', 'low'), 2))[:3]
    
    return stories[:3]


def build_story_context(stories, findings, us_signals, tw_signals):
    """Build context string for Claude to write the narrative."""
    # Group remaining findings as background
    all_beats = defaultdict(list)
    for f in findings:
        all_beats[f.get('beat', '其他')].append(f.get('title', ''))
    
    beats_summary = '\n'.join(
        f"  {beat}: {', '.join(titles[:3])}"
        for beat, titles in all_beats.items()
    )
    
    # Signal stats
    signal_stats = ''
    if us_signals:
        sigs = us_signals.get('signals', [])
        buys = [s for s in sigs if s.get('action') == 'BUY' and s.get('score', 0) >= 70]
        sells = [s for s in sigs if s.get('action') == 'SELL']
        if buys:
            top_buys = sorted(buys, key=lambda x: x.get('score', 0), reverse=True)[:5]
            signal_stats += f"美股 BUY 訊號 {len(buys)} 支 (top: {', '.join(s['symbol']+' '+str(s.get('score',0)) for s in top_buys)})\n"
        if sells:
            signal_stats += f"美股 SELL 訊號 {len(sells)} 支\n"
    
    return {
        'stories': stories,
        'beats_summary': beats_summary,
        'signal_stats': signal_stats,
        'total_findings': len(findings),
        'high_count': sum(1 for f in findings if f.get('severity') == 'high'),
    }


def generate_narrative(context, model='claude-sonnet-4-5-20241022'):
    """Use Claude to write a narrative article from the story context."""
    if not CLAUDE_API_KEY:
        return None
    
    stories_text = ''
    for i, s in enumerate(context['stories'], 1):
        stories_text += f"\n--- 故事 {i} ---\n"
        stories_text += f"標題: {s.get('title', '')}\n"
        stories_text += f"詳情: {s.get('detail', '')}\n"
        data = s.get('data', {})
        if data.get('reason_headlines'):
            stories_text += f"新聞佐證: {'; '.join(data['reason_headlines'][:3])}\n"
        if data.get('reason_theme'):
            stories_text += f"主題: {data['reason_theme']}\n"
        if data.get('ticker'):
            stories_text += f"標的: {data['ticker']} 漲跌 {data.get('change', 0):+.1f}% (超額 {data.get('excess', 0):+.1f}%)\n"
    
    # Load brand style guide
    banned = BANNED_WORDS
    try:
        with open(os.path.join(DATA_DIR, 'article_style_guide.json')) as f:
            style = json.load(f)
        banned = style.get('banned_phrases', banned)
    except:
        pass

    prompt = f"""你是 StockIQ 研究團隊的分析師。請根據以下今日市場情報，寫一篇 500-800 字的市場分析短文。

=== 今日重要故事 ===
{stories_text}

=== 情報背景 ===
{context['beats_summary']}

{context['signal_stats']}
共 {context['total_findings']} 條情報，{context['high_count']} 條重要。

=== 寫作要求 ===

1. **結構**: 
   - 開頭: 一句話點出今天最重要的事（要有觀點）
   - 中段: 為什麼發生 → 數據佐證 → 有沒有矛盾
   - 收尾: 該關注什麼（驗證窗口、下一個觀察點）

2. **風格**:
   - 像在跟一個懂股票的朋友聊天，不是寫研究報告
   - 冷靜但有觀點，可以質疑市場共識
   - 用 StockIQ 詞彙: 供應鏈溫度、訊號強度(🔴強/🟡中/🟢弱)、信心等級(📊已驗證/🔍待驗證/💭推測)、驗證窗口、數據矛盾、交叉印證
   - 段落短（2-4 句），用 <p> 包每段
   - 重要數字用 <strong> 標記

3. **禁止**:
   - 不要用: {', '.join(banned[:15])}
   - 不要列清單式的 "半導體: xxx, AI: yyy"
   - 不要寫 "今日大盤..." 這種流水帳開頭
   - 不要用「首先/其次/再者/最後」

4. **格式**: 純 HTML 段落（<p><h2><strong> 只用這些），不要加 DOCTYPE 或 head
5. **語言**: 繁體中文
6. **長度**: 500-800 字（含標籤）"""

    try:
        import requests as req_lib
        headers = {
            'x-api-key': CLAUDE_API_KEY,
            'content-type': 'application/json',
            'anthropic-version': '2023-06-01',
        }
        payload = {
            'model': model,
            'max_tokens': 2000,
            'messages': [{'role': 'user', 'content': prompt}],
        }
        r = req_lib.post('https://api.anthropic.com/v1/messages',
                        headers=headers, json=payload, timeout=60)
        if r.status_code == 200:
            text = r.json()['content'][0]['text'].strip()
            # Strip markdown code fences if present
            text = re.sub(r'^```html?\s*', '', text)
            text = re.sub(r'\s*```$', '', text)
            # Verify no banned words leaked through
            for word in banned[:10]:
                if word in text:
                    text = text.replace(word, '')
            return text
        else:
            print(f"  ⚠️ Claude API {r.status_code}: {r.text[:100]}")
    except Exception as e:
        print(f"  ⚠️ Claude error: {e}")
    return None


def build_fallback_narrative(stories, context):
    """Build a structured narrative without Claude — still tells a story, not a list."""
    parts = []
    
    if stories:
        s = stories[0]
        ticker = s.get('data', {}).get('ticker', '')
        change = s.get('data', {}).get('change', 0)
        excess = s.get('data', {}).get('excess', 0)
        theme = s.get('data', {}).get('reason_theme', '')
        headlines = s.get('data', {}).get('reason_headlines', [])
        
        direction = '大漲' if change > 0 else '大跌'
        
        parts.append(f'<p><strong>{ticker}</strong> 昨日{direction} <strong>{change:+.1f}%</strong>，')
        if excess:
            parts.append(f'超出板塊平均 <strong>{excess:+.1f}%</strong>。')
        
        if theme:
            parts.append(f'異常偵探研判主題為<strong>{theme}</strong>。</p>')
        else:
            parts.append('</p>')
        
        if headlines:
            parts.append('<p>相關新聞佐證：</p>')
            parts.append('<ul>')
            for h in headlines[:3]:
                parts.append(f'<li>{h}</li>')
            parts.append('</ul>')
        
        detail = s.get('detail', '')
        if detail and len(detail) > 20:
            # Clean up detail text
            detail = detail.replace('\n', ' ').strip()
            parts.append(f'<p>{detail}</p>')
    
    # Add secondary stories briefly
    if len(stories) > 1:
        parts.append('<h2>其他值得關注</h2>')
        for s in stories[1:3]:
            title = s.get('title', '')
            detail = s.get('detail', '').split('\n')[0][:100]
            parts.append(f'<p><strong>{title}</strong> — {detail}</p>')
    
    # Signal summary (brief)
    if context['signal_stats']:
        parts.append(f'<h2>訊號概覽</h2>')
        parts.append(f'<p>{context["signal_stats"].strip()}</p>')
    
    return '\n'.join(parts)


def wrap_html(date_str, title, body_html, stats):
    """Wrap narrative body in full HTML page."""
    weekdays = ['週一', '週二', '週三', '週四', '週五', '週六', '週日']
    try:
        dt = datetime.strptime(date_str, '%Y-%m-%d')
        weekday = weekdays[dt.weekday()]
    except:
        weekday = ''

    return f'''<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title} — StockIQ</title>
<meta name="description" content="{title}">
<link rel="canonical" href="https://stockiq.tw/blog/{date_str}-pulse.html">
<meta property="og:title" content="{title}">
<meta property="og:type" content="article">
<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-5306345121020754" crossorigin="anonymous"></script>
<script type="application/ld+json">
{{
  "@context": "https://schema.org",
  "@type": "Article",
  "headline": "{title}",
  "datePublished": "{date_str}",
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
ul{{margin:8px 0 14px 20px}}
li{{margin:4px 0;color:#374151;font-size:14px}}
blockquote{{border-left:3px solid #6366f1;padding:10px 16px;margin:14px 0;background:#f8fafc;color:#475569;border-radius:0 6px 6px 0;font-size:14px}}
.stats-bar{{display:flex;gap:12px;flex-wrap:wrap;margin:0 0 16px;font-size:12px;color:#6b7280}}
.stats-bar span{{background:#f1f5f9;padding:3px 10px;border-radius:12px}}
.disclaimer{{background:#f8fafc;border:1px solid #e5e7eb;padding:12px;border-radius:8px;font-size:12px;margin:24px 0 0;color:#6b7280;text-align:center}}
.footer-nav{{text-align:center;padding:20px 0;font-size:13px}}
.footer-nav a{{color:#6366f1;margin:0 10px;text-decoration:none}}
.table-wrap{{overflow-x:auto;margin:12px 0}}
table{{border-collapse:collapse;width:100%;font-size:13px}}
th{{background:#f1f5f9;padding:8px 10px;text-align:left;font-weight:700;color:#1e293b}}
td{{padding:8px 10px;border-bottom:1px solid #f1f5f9}}
@media(max-width:640px){{article{{padding:20px 16px}}h1{{font-size:19px}}.wrap{{padding:12px 8px}}}}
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
<div class="wrap">
<article>
<h1>{title}</h1>
<div class="meta">StockIQ Research ｜ {date_str} {weekday}</div>
<div class="stats-bar">
<span>🔴 {stats['high']} 重要訊號</span>
<span>📋 {stats['total']} 條情報</span>
<span>🕐 {datetime.utcnow().strftime("%H:%M")} UTC</span>
</div>

{body_html}

<div class="disclaimer">⚠️ 本文由 StockIQ 情報系統自動生成，僅供研究參考，不構成投資建議。<br>
數據來源：Yahoo Finance、SEC EDGAR、Google News RSS。<a href="/blog/">更多分析 →</a></div>
</article>

<ins class="adsbygoogle" style="display:block;margin:20px 0" data-ad-client="ca-pub-5306345121020754" data-ad-slot="auto" data-ad-format="auto" data-full-width-responsive="true"></ins>
<script>(adsbygoogle = window.adsbygoogle || []).push({{}});</script>

<div class="footer-nav">
<a href="/blog/">← 更多分析</a><a href="/">數據工具</a><a href="/tw/">台股版</a>
</div>
</div>
</body>
</html>'''


def update_articles_json(date_str, title, filename, article_type='pulse'):
    """Update articles.json manifest."""
    articles_path = '/data/workspace/blog/articles.json'
    try:
        with open(articles_path) as f:
            articles = json.load(f)
    except:
        try:
            url = f'https://raw.githubusercontent.com/{REPO}/{BRANCH}/blog/articles.json'
            req = urllib.request.Request(url, headers={'User-Agent': 'StockIQ'})
            articles = json.loads(urllib.request.urlopen(req, timeout=10).read().decode())
        except:
            articles = []
    
    articles = [a for a in articles if a.get('file') != filename]
    articles.insert(0, {
        'file': filename,
        'title': title,
        'date': date_str,
        'type': article_type,
        'highlights': title.split('：')[-1][:40] if '：' in title else '',
    })
    articles = articles[:20]
    
    gh_put('blog/articles.json', json.dumps(articles, ensure_ascii=False, indent=2),
           f'articles.json: {date_str}')


def main():
    today = datetime.utcnow().strftime('%Y-%m-%d')
    print(f'📡 Generating daily pulse for {today}...')
    
    findings = load_findings()
    if not findings:
        print('  ❌ No findings available')
        return
    
    us_signals, tw_signals = load_signals()
    
    # Pick stories
    stories = pick_stories(findings)
    context = build_story_context(stories, findings, us_signals, tw_signals)
    
    print(f'  📋 {len(findings)} findings, {context["high_count"]} high, {len(stories)} stories')
    
    # Generate narrative
    narrative = generate_narrative(context)
    if narrative:
        print(f'  ✍️ Claude narrative: {len(narrative)} chars')
        body_html = narrative
    else:
        print(f'  📝 Using structured fallback (no Claude API key)')
        body_html = build_fallback_narrative(stories, context)
    
    # Build title from lead story
    if stories:
        lead = stories[0]
        ticker = lead.get('data', {}).get('ticker', '')
        change = lead.get('data', {}).get('change', 0)
        theme = lead.get('data', {}).get('reason_theme', '')
        lead_title = lead.get('title', '')
        
        if ticker and change:
            direction = '漲' if change > 0 else '跌'
            title = f'{ticker} {direction}{abs(change):.1f}%'
            if theme:
                title += f' — {theme}背後的訊號'
            else:
                title += f' — 異常背後的故事'
        elif lead_title:
            title = lead_title
        else:
            title = f'{today} 市場分析'
    else:
        title = f'{today} 市場脈搏'
    
    stats = {'high': context['high_count'], 'total': context['total_findings']}
    html = wrap_html(today, title, body_html, stats)
    filename = f'{today}-pulse.html'
    
    gh_put(f'blog/{filename}', html, f'📡 {title}')
    update_articles_json(today, title, filename, 'pulse')
    git_push(f'📡 市場脈搏 {today}: {title}')
    
    print(f'  🏁 Done! → blog/{filename}')


if __name__ == '__main__':
    main()
