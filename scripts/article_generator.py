#!/usr/bin/env python3
"""
Article Generator — 從記者發現生成 Blog 文章
=============================================
Reads newsroom_report.json, picks high-severity findings,
generates a blog article using Claude API.
"""
import json, os, sys, requests, base64, re
from datetime import datetime

CLAUDE_API_KEY = os.environ.get('CLAUDE_API_KEY', '')
GH_TOKEN = os.environ.get('GH_TOKEN', '')
REPO = 'smartlife-calendar/AI-Investment-HQ'
BRANCH = 'gh-pages'


def generate_article(findings, model='claude-sonnet-4-6'):
    """Generate a blog article from findings."""
    if not CLAUDE_API_KEY:
        print("❌ No CLAUDE_API_KEY")
        return None
    
    # Build prompt from findings
    high = [f for f in findings if f.get('severity') == 'high']
    medium = [f for f in findings if f.get('severity') == 'medium']
    
    if not high and not medium:
        print("ℹ️ No significant findings to write about")
        return None
    
    findings_text = ""
    for f in (high + medium)[:15]:
        findings_text += f"\n- [{f['severity'].upper()}] {f['emoji']} {f['title']}: {f['detail']}"
    
    today = datetime.utcnow().strftime('%Y-%m-%d')
    
    # Load style guide for banned phrases
    style_guide_path = os.path.join(os.path.dirname(__file__), '..', 'data', 'article_style_guide.json')
    banned_phrases = []
    try:
        with open(style_guide_path) as sg:
            guide = json.load(sg)
            banned_phrases = guide.get('stockiq_vocabulary', {}).get('banned_phrases', [])
    except:
        pass
    banned_str = '、'.join(f'「{p}」' for p in banned_phrases[:20]) if banned_phrases else ''

    prompt = f"""你是 StockIQ 研究室的分析師。你用品管工程師的腦袋拆解市場：追蹤供應鏈裡的物理事實，不猜市場情緒。

今日日期: {today}

市場情報發現（來自 11 條記者線的交叉掃描）:
{findings_text}

═══ StockIQ 文章架構（嚴格遵守）═══

🎯 核心判斷：第一句話直接亮底牌。不是「市場震盪」，而是「資金正在從 X 流向 Y，因為 Z」

📐 判斷依據：引用至少 2 條不同記者線的發現，串成因果鏈。
   例如：半導體線發現 AVGO 漲 + 能源線發現電力股走強 → 資金沒離開 AI 供應鏈，只是換了車廂

⚡ 供應鏈傳導：這件事沿供應鏈怎麼傳。上游脈搏（製造端）→ 下游體溫（需求端）

🔍 數據矛盾：兩組數據打架的地方 = 真正的故事。標明哪些是物理事實（出貨/庫存），哪些是市場解讀（股價/情緒）

📊 信心等級：每個判斷標明
   · 📊已驗證（有 SEC/財報數據支持）
   · 🔍待驗證（有初步訊號但需更多數據）
   · 💭推測（邏輯合理但缺直接證據）

⚠️ 斷點：什麼條件下這個判斷會錯。具體寫出來。

🎯 追蹤清單：具體指標 + 驗證窗口（幾天/幾週內哪個數據會給答案）

═══ 語氣規則 ═══

· 冷靜但不冷漠，專業但說人話
· 像跟一個懂投資的朋友聊天
· 有觀點就敢講，但標明信心等級
· 用 StockIQ 自己的詞：訊號強度（🔴強/🟡中/🟢弱）、供應鏈溫度（偏熱/常溫/偏冷）、壓力傳導、驗證窗口
· 1500-2500 字，繁體中文

═══ 禁止事項（違反任何一條 = 文章作廢）═══

絕對不能出現這些詞：{banned_str}
不要兩面討好 — 有觀點就要有立場
不要列數據不做判斷
不要用「首先/其次/最後」模板
不要模仿任何特定作者的語氣、綽號、或慣用語
StockIQ 有自己的聲音，不抄襲任何人

輸出純 HTML（不需要 DOCTYPE/head/body，只要文章內容的 HTML）。
用 h2, h3, p, ul/li, blockquote 等標籤。
不要用 markdown。"""

    headers = {
        'x-api-key': CLAUDE_API_KEY,
        'content-type': 'application/json',
        'anthropic-version': '2023-06-01',
    }
    
    payload = {
        'model': model,
        'max_tokens': 4096,
        'messages': [{'role': 'user', 'content': prompt}],
    }
    
    try:
        r = requests.post('https://api.anthropic.com/v1/messages', 
                         headers=headers, json=payload, timeout=120)
        if r.status_code == 200:
            content = r.json()['content'][0]['text']
            # Clean markdown fences if any
            content = re.sub(r'^```html\s*', '', content)
            content = re.sub(r'\s*```\s*$', '', content)
            return content
        else:
            print(f"❌ Claude API error: {r.status_code} {r.text[:200]}")
            return None
    except Exception as e:
        print(f"❌ Article generation failed: {e}")
        return None


def wrap_article(content, title, date_str):
    """Wrap article content in full HTML page."""
    slug = re.sub(r'[^\w\s-]', '', title.lower()).strip().replace(' ', '-')[:50]
    
    return f'''<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title} — StockIQ</title>
<meta name="description" content="{title} - StockIQ 研究團隊深度分析">
<link rel="canonical" href="https://stockiq.tw/blog/{date_str}-daily-intelligence.html">
<meta property="og:title" content="{title}">
<meta property="og:type" content="article">
<script type="application/ld+json">
{{
  "@context": "https://schema.org",
  "@type": "Article",
  "headline": "{title}",
  "datePublished": "{date_str}",
  "author": {{"@type": "Organization", "name": "StockIQ 研究團隊"}},
  "publisher": {{"@type": "Organization", "name": "StockIQ"}}
}}
</script>
<style>
body{{font-family:-apple-system,BlinkMacSystemFont,sans-serif;max-width:800px;margin:0 auto;padding:20px;color:#1e293b;line-height:1.8}}
.nav{{background:#1e1b4b;padding:12px 20px;text-align:center;margin:-20px -20px 20px}}
.nav a{{color:#a5b4fc;text-decoration:none;font-size:13px;margin:0 12px}}
.nav .brand{{color:white;font-weight:800;font-size:18px;margin-right:20px}}
h1{{font-size:24px;font-weight:900;margin:20px 0 8px}}
h2{{font-size:18px;margin:24px 0 8px;color:#1e1b4b}}
h3{{font-size:15px;margin:16px 0 6px}}
p{{margin:8px 0}}
blockquote{{border-left:4px solid #6366f1;padding:8px 16px;margin:12px 0;background:#f8fafc;color:#475569}}
ul,ol{{padding-left:24px}}
li{{margin:4px 0}}
.meta{{color:#64748b;font-size:13px}}
.disclaimer{{background:#fef3c7;padding:12px;border-radius:8px;font-size:12px;margin:20px 0;color:#92400e}}
</style>
</head>
<body>
<nav class="nav">
<a href="/" class="brand">📊 StockIQ</a>
<a href="/research/">研究中心</a>
<a href="/intelligence.html">市場情報</a>
<a href="/blog/">市場分析</a>
<a href="/about.html">關於</a>
</nav>
<h1>{title}</h1>
<p class="meta">📅 {date_str} · StockIQ 研究團隊</p>
{content}
<div class="disclaimer">⚠️ 本文由 StockIQ 研究團隊撰寫，僅供參考，不構成投資建議。投資有風險，請自行評估。</div>
<p style="text-align:center;margin:20px 0"><a href="/blog/" style="color:#6366f1">← 更多分析文章</a></p>
</body>
</html>'''


def publish_article(html, filename):
    """Push article to gh-pages."""
    if not GH_TOKEN:
        # Save locally only
        os.makedirs('/data/workspace/blog', exist_ok=True)
        with open(f'/data/workspace/blog/{filename}', 'w') as f:
            f.write(html)
        print(f"✅ Saved locally: blog/{filename}")
        return True
    
    headers = {'Authorization': f'token {GH_TOKEN}'}
    api_url = f'https://api.github.com/repos/{REPO}/contents/blog/{filename}'
    
    r = requests.get(api_url, headers=headers, params={'ref': BRANCH})
    sha = r.json().get('sha') if r.status_code == 200 else None
    
    encoded = base64.b64encode(html.encode('utf-8')).decode('utf-8')
    payload = {
        'message': f'📝 Daily intelligence: {filename}',
        'content': encoded,
        'branch': BRANCH,
    }
    if sha:
        payload['sha'] = sha
    
    r = requests.put(api_url, headers=headers, json=payload)
    if r.status_code in (200, 201):
        print(f"✅ Published: blog/{filename}")
        return True
    else:
        print(f"❌ Publish failed: {r.status_code}")
        return False


def main():
    """Generate article from latest newsroom report."""
    report_path = '/data/workspace/data/newsroom_report.json'
    
    if not os.path.exists(report_path):
        print("❌ No newsroom_report.json — run newsroom.py first")
        return
    
    with open(report_path) as f:
        report = json.load(f)
    
    findings = report.get('findings', [])
    if not findings:
        print("ℹ️ No findings to write about")
        return
    
    print(f"📝 Generating article from {len(findings)} findings...")
    
    # Generate article
    content = generate_article(findings)
    if not content:
        return
    
    # Extract title (first h2 or use default)
    title_match = re.search(r'<h2[^>]*>(.*?)</h2>', content)
    if title_match:
        title = re.sub(r'<[^>]+>', '', title_match.group(1))
    else:
        title = f"市場情報日報 — {datetime.utcnow().strftime('%Y-%m-%d')}"
    
    today = datetime.utcnow().strftime('%Y-%m-%d')
    filename = f'{today}-daily-intelligence.html'
    
    full_html = wrap_article(content, title, today)
    publish_article(full_html, filename)


if __name__ == '__main__':
    main()
