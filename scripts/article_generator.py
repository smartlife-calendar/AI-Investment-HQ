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
if not CLAUDE_API_KEY:
    _key_path = '/data/.openclaw/secrets/claude_api_key'
    if os.path.exists(_key_path):
        with open(_key_path) as _f:
            CLAUDE_API_KEY = _f.read().strip()

GH_TOKEN = os.environ.get('GH_TOKEN', '')
if not GH_TOKEN:
    _gt = '/data/.openclaw/secrets/gh_token'
    if os.path.exists(_gt):
        with open(_gt) as _gf:
            GH_TOKEN = _gf.read().strip()
REPO = 'smartlife-calendar/AI-Investment-HQ'
BRANCH = 'gh-pages'


def generate_article(findings, model='claude-sonnet-5-5'):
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

    # Determine which analytical framework fits best
    finding_types = set()
    for f in (high + medium)[:15]:
        t = f.get('title', '')
        if any(k in t for k in ['暴跌', '崩', '延遲', '違規', '調查', '制裁']):
            finding_types.add('crisis')
        if any(k in t for k in ['供需', '庫存', '產能', '出貨', 'DIO']):
            finding_types.add('supply_demand')
        if any(k in t for k in ['輪動', '流入', '流出', '資金']):
            finding_types.add('rotation')
    
    # Pick framework instruction
    framework_instruction = ""
    if 'crisis' in finding_types:
        framework_instruction = """
═══ 分析框架：8D 事件拆解 ═══
用 8D 結構分析這個事件：
· D2 問題描述：用數據精確描述異常（什麼指標、偏離多少）
· D4 根因分析：用魚骨圖思維拆解（人/機/料/法/環 = 管理層/產能/供給/政策/總經）
· D5 對策：投資策略該怎麼調整
· D6 驗證指標：怎麼確認對策有效
同時做 FMEA：列出前 3 大風險的嚴重度(S)×發生度(O)×偵測度(D) = RPN"""
    elif 'supply_demand' in finding_types:
        framework_instruction = """
═══ 分析框架：DMAIC 供需拆解 ═══
· Define：要判斷的供需問題是什麼
· Measure：目前的物理事實數據（DIO、產能利用率、RPO）
· Analyze：用層別法分層看（別被整體平均數騙），找出數據矛盾
· Improve：供應鏈溫度判斷（偏熱/常溫/偏冷）+ 壓力傳導路徑
· Control：管制圖思維 — 哪些指標接近 UCL/LCL"""
    elif 'rotation' in finding_types:
        framework_instruction = """
═══ 分析框架：Pareto + 層別法 ═══
· 用 Pareto 法則：這波輪動的前 3 大推手是誰，占多少比重
· 用層別法：整體數字 vs 分層後的真相（例：費半漲但 NVDA 跌 = 分層才看得到）
· 用 BCG 矩陣思維：哪些是明星（高成長+高市佔）、哪些是問題兒童"""
    else:
        framework_instruction = """
═══ 分析框架：五力 + SWOT ═══
· 用波特五力快速掃描產業競爭結構
· 或用 SWOT 拆解核心標的的優劣勢與機會威脅
· 加上價值鏈分析：供應鏈每一環節誰賺最多、誰最脆弱"""

    prompt = f"""你是 StockIQ 研究室的分析師。你用品管工程師的腦袋拆解市場：追蹤供應鏈裡的物理事實，不猜市場情緒。

今日日期: {today}

市場情報發現（來自 11 條記者線的交叉掃描）:
{findings_text}
{framework_instruction}

═══ StockIQ 文章架構（嚴格遵守）═══

🎯 核心判斷：第一句話直接亮底牌。不是「市場震盪」，而是「資金正在從 X 流向 Y，因為 Z」

📐 判斷依據（用上面指定的分析框架拆解）：
   · 引用至少 2 條不同記者線的發現，串成因果鏈
   · 明確使用品管/商業分析工具的邏輯（魚骨圖拆因、Pareto 排序、管制圖判斷異常）
   · 不用寫出工具名稱，但要用工具的思維方式

⚡ 供應鏈傳導：這件事沿供應鏈怎麼傳。上游脈搏（製造端）→ 下游體溫（需求端）

🔍 數據矛盾：兩組數據打架的地方 = 真正的故事。用層別法分層看，別被平均數騙。
   標明：物理事實（出貨/庫存）vs 市場解讀（股價/情緒）

📊 信心等級：每個判斷標明
   · 📊已驗證（有 SEC/財報數據支持）
   · 🔍待驗證（有初步訊號但需更多數據）
   · 💭推測（邏輯合理但缺直接證據）

⚠️ 斷點（FMEA 思維）：列出前 2-3 大風險，以及觸發條件

🎯 追蹤清單（SPC 管制圖思維）：具體指標 + 正常範圍 + 什麼值代表異常 + 驗證窗口

═══ 語氣規則 ═══

· 冷靜但不冷漠，專業但說人話
· 像跟一個懂投資的朋友聊天
· 有觀點就敢講，但標明信心等級
· 用 StockIQ 自己的詞：訊號強度（🔴強/🟡中/🟢弱）、供應鏈溫度（偏熱/常溫/偏冷）、壓力傳導、驗證窗口
· 分析工具的思維要融入文章，但不用硬搬工具名稱（讀者不需要知道你在用 FMEA，他們只需要看到你有系統地拆解風險）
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
            resp_data = r.json()
            content = ''
            for block in resp_data.get('content', []):
                if isinstance(block, dict) and block.get('type') == 'text':
                    content += block.get('text', '')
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
    """Wrap article content in full HTML page with professional light theme."""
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
.wrap{{max-width:780px;margin:0 auto;padding:24px 16px}}
article{{background:white;padding:32px 28px;border-radius:10px;box-shadow:0 1px 4px rgba(0,0,0,.06)}}
h1{{font-size:24px;font-weight:900;color:#1a1a2e;line-height:1.4;margin:0 0 8px}}
.meta{{color:#6b7280;font-size:13px;margin:0 0 24px;padding:0 0 16px;border-bottom:1px solid #e5e7eb}}
h2{{font-size:19px;font-weight:800;color:#1e1b4b;margin:32px 0 12px;padding:0 0 6px;border-bottom:2px solid #e2e8f0}}
h3{{font-size:16px;font-weight:700;color:#334155;margin:20px 0 8px}}
p{{margin:0 0 14px;color:#374151}}
strong{{color:#1e1b4b}}
hr{{border:none;border-top:1px solid #e5e7eb;margin:28px 0}}
.table-wrap{{overflow-x:auto;-webkit-overflow-scrolling:touch;margin:16px -4px;border-radius:8px;border:1px solid #e2e8f0}}
table{{border-collapse:collapse;width:100%;min-width:400px;font-size:13px}}
th{{background:#f1f5f9;color:#1e293b;font-weight:700;padding:10px 12px;text-align:left;border-bottom:2px solid #e2e8f0;white-space:nowrap}}
td{{padding:10px 12px;border-bottom:1px solid #f1f5f9;vertical-align:top}}
blockquote{{border-left:3px solid #6366f1;padding:12px 16px;margin:16px 0;background:#f8fafc;color:#475569;border-radius:0 6px 6px 0}}
ul,ol{{margin:12px 0 12px 24px}}
li{{margin:4px 0;color:#374151}}
.disclaimer{{background:#f8fafc;border:1px solid #e5e7eb;padding:12px 16px;border-radius:8px;font-size:12px;margin:28px 0 0;color:#6b7280;text-align:center}}
.footer-nav{{text-align:center;padding:20px 0;font-size:13px}}
.footer-nav a{{color:#6366f1;margin:0 10px;text-decoration:none}}
@media(max-width:640px){{article{{padding:20px 16px}}h1{{font-size:20px}}.wrap{{padding:12px 8px}}}}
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
<div class="meta">StockIQ Research ｜ {date_str}</div>
{content}
<div class="disclaimer">⚠️ 本文由 StockIQ 研究團隊撰寫，僅供研究參考，不構成投資建議。</div>
</article>
<ins class="adsbygoogle" style="display:block;margin:20px 0" data-ad-client="ca-pub-5306345121020754" data-ad-slot="auto" data-ad-format="auto" data-full-width-responsive="true"></ins>
<script>(adsbygoogle = window.adsbygoogle || []).push({{}});</script>
<div class="footer-nav">
<a href="/blog/">← 更多分析</a><a href="/">數據工具</a><a href="/tw/">台股版</a>
</div>
</div>
</body>
</html>'''


def publish_article(html, filename):
    """Push article to gh-pages."""
    # Always save locally
    os.makedirs('/data/workspace/blog', exist_ok=True)
    with open(f'/data/workspace/blog/{filename}', 'w') as f:
        f.write(html)
    
    if not GH_TOKEN:
        # Git push fallback
        import subprocess
        try:
            subprocess.run(['git', 'add', f'blog/{filename}'],
                          cwd='/data/workspace', capture_output=True, timeout=10)
            subprocess.run(['git', 'commit', '-m', f'📝 Daily intelligence: {filename}'],
                          cwd='/data/workspace', capture_output=True, timeout=15)
            result = subprocess.run(['git', 'push', 'origin', 'gh-pages'],
                                   cwd='/data/workspace', capture_output=True, text=True, timeout=30)
            if result.returncode == 0:
                print(f"✅ Published (git push): blog/{filename}")
            else:
                print(f"⚠️ Git push failed: {result.stderr[:100]}")
        except Exception as e:
            print(f"⚠️ Git push error: {e}")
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
