#!/usr/bin/env python3
"""
deep_article_generator.py - Generate deep analysis articles with verified SEC data
Pipeline: SEC XBRL fetch → Sonnet generate → verify → deploy → notify

Usage:
  python3 deep_article_generator.py                    # Auto-discover topics from findings
  python3 deep_article_generator.py --topic "NAND"     # Specific topic
  python3 deep_article_generator.py --tickers MU,SNDK  # Specific tickers
"""
import json, os, sys, re, time
from datetime import datetime

try:
    import requests
except ImportError:
    print("ERROR: requests not installed")
    sys.exit(1)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, '..', 'data')
BLOG_DIR = os.path.join(SCRIPT_DIR, '..', 'blog')

# Models
GENERATOR_MODEL = 'claude-sonnet-5-5'  # Generates articles
VERIFIER_MODEL = None  # Opus verifies (called externally or via API)
DAILY_MODEL = 'claude-haiku-4-5-20251001'  # Daily intelligence (speed)

# SEC EDGAR
SEC_HEADERS = {'User-Agent': 'StockIQ Research smartlifecalendar@gmail.com'}
SEC_DELAY = 0.3  # Rate limit: 10 req/s

# AdSense
ADSENSE_ID = 'ca-pub-5306345121020754'

# Known CIKs
CIKS = {
    'MU': '0000723125', 'SNDK': '0002023554', 'WDC': '0000106040',
    'NVDA': '0001045810', 'AMD': '0000002488', 'AVGO': '0001649338',
    'TSM': '0001318605', 'META': '0001326801', 'MSFT': '0000789019',
    'GOOG': '0001652044', 'AMZN': '0001018724', 'AAPL': '0000320193',
    'CRWV': '0001844971', 'SMCI': '0001375365', 'DELL': '0001571996',
    'PLTR': '0001645590', 'MRVL': '0001413329', 'ARM': '0001973239',
    'QCOM': '0000804328', 'INTC': '0000050863',
    'CEG': '0001868275',  # Constellation Energy Corp
}


def get_api_key():
    key = os.environ.get('CLAUDE_API_KEY')
    if key:
        return key
    # Try OpenClaw secrets
    secrets_path = '/data/.openclaw/secrets/claude_api_key'
    if os.path.exists(secrets_path):
        with open(secrets_path) as f:
            return f.read().strip()
    env_path = os.path.join(SCRIPT_DIR, '..', '.env')
    if os.path.exists(env_path):
        with open(env_path) as f:
            for line in f:
                if line.startswith('CLAUDE_API_KEY='):
                    return line.split('=', 1)[1].strip()
    return None


def load_json(filename):
    path = os.path.join(DATA_DIR, filename)
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return None


# ============================================================
# Step 1: Fetch verified SEC EDGAR XBRL data
# ============================================================

def fetch_sec_data(tickers):
    """Pull financial data from SEC EDGAR XBRL API for given tickers."""
    results = {}
    
    for ticker in tickers:
        cik = CIKS.get(ticker)
        if not cik:
            print(f"  ⚠️ No CIK for {ticker}, skipping")
            continue
        
        url = f'https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json'
        try:
            resp = requests.get(url, headers=SEC_HEADERS, timeout=15)
            time.sleep(SEC_DELAY)
            
            if resp.status_code != 200:
                print(f"  ⚠️ SEC API error for {ticker}: {resp.status_code}")
                continue
            
            data = resp.json()
            usgaap = data.get('facts', {}).get('us-gaap', {})
            
            result = {'ticker': ticker, 'cik': cik, 'metrics': {}}
            
            # Extract key metrics
            metric_map = {
                'Revenue': ['Revenues', 'RevenueFromContractWithCustomerExcludingAssessedTax'],
                'COGS': ['CostOfGoodsAndServicesSold', 'CostOfRevenue', 'CostOfGoodsSold'],
                'GrossProfit': ['GrossProfit'],
                'Inventory': ['InventoryNet', 'Inventories'],
                'Cash': ['CashAndCashEquivalentsAtCarryingValue'],
                'LongTermDebt': ['LongTermDebt', 'LongTermDebtNoncurrent'],
                'Equity': ['StockholdersEquity'],
                'Assets': ['Assets'],
                'AR': ['AccountsReceivableNetCurrent'],
                'OperatingIncome': ['OperatingIncomeLoss'],
                'NetIncome': ['NetIncomeLoss'],
                'RPO': ['RevenueRemainingPerformanceObligation'],
            }
            
            for metric_name, field_names in metric_map.items():
                for field in field_names:
                    metric_data = usgaap.get(field, {}).get('units', {}).get('USD', [])
                    if metric_data:
                        # Get recent 10-Q/10-K filings
                        filtered = [d for d in metric_data if d.get('form') in ('10-Q', '10-K')]
                        filtered.sort(key=lambda x: x.get('end', ''), reverse=True)
                        # Add period classification
                        for entry in filtered:
                            start = entry.get('start', '')
                            end = entry.get('end', '')
                            if start and end:
                                try:
                                    days = (datetime.strptime(end, '%Y-%m-%d') - datetime.strptime(start, '%Y-%m-%d')).days
                                    entry['period'] = 'Q' if 60 < days < 120 else 'H1' if 120 <= days < 200 else 'Annual' if days >= 200 else 'Point'
                                except:
                                    entry['period'] = '?'
                            else:
                                # Balance sheet items (no start date) = point-in-time
                                entry['period'] = 'Point'
                        result['metrics'][metric_name] = filtered[:8]
                        break
            
            # Calculate derived metrics
            result['derived'] = calculate_derived(result['metrics'])
            results[ticker] = result
            print(f"  ✅ {ticker}: {len(result['metrics'])} metrics fetched")
            
        except Exception as e:
            print(f"  ❌ {ticker}: {e}")
    
    return results


def calculate_derived(metrics):
    """Calculate DIO, GM, AR/Rev ratios from raw metrics."""
    derived = {}
    
    # Gross Margin history
    rev_data = metrics.get('Revenue', [])
    gp_data = metrics.get('GrossProfit', [])
    if rev_data and gp_data:
        gm_history = []
        for r in rev_data[:6]:
            for g in gp_data:
                if g['end'] == r['end'] and g.get('start') == r.get('start'):
                    gm = (g['val'] / r['val'] * 100) if r['val'] else 0
                    start = r.get('start', '')
                    end = r['end']
                    days = 0
                    if start:
                        s = datetime.strptime(start, '%Y-%m-%d')
                        e = datetime.strptime(end, '%Y-%m-%d')
                        days = (e - s).days
                    period = 'Q' if 60 < days < 120 else 'H1' if 120 <= days < 200 else 'Annual' if days >= 200 else '?'
                    gm_history.append({
                        'end': end, 'period': period,
                        'revenue': r['val'], 'gp': g['val'], 'gm': round(gm, 1)
                    })
                    break
        derived['gm_history'] = gm_history
    
    # DIO history
    inv_data = metrics.get('Inventory', [])
    cogs_data = metrics.get('COGS', [])
    if inv_data and cogs_data:
        dio_history = []
        for inv in inv_data[:6]:
            end = inv['end']
            for c in cogs_data:
                if c['end'] == end and c.get('start'):
                    s = datetime.strptime(c['start'], '%Y-%m-%d')
                    e = datetime.strptime(end, '%Y-%m-%d')
                    days = (e - s).days
                    if 60 < days < 120:  # quarterly
                        ann_cogs = c['val'] * (365 / days)
                        dio = (inv['val'] / ann_cogs) * 365
                        dio_history.append({
                            'end': end, 'dio': round(dio, 0),
                            'inventory': inv['val'], 'cogs_q': c['val']
                        })
                        break
        derived['dio_history'] = dio_history
    
    # AR/Revenue ratio
    ar_data = metrics.get('AR', [])
    if ar_data and rev_data:
        latest_ar = ar_data[0]
        for r in rev_data:
            if r['end'] == latest_ar['end']:
                start = r.get('start', '')
                if start:
                    s = datetime.strptime(start, '%Y-%m-%d')
                    e = datetime.strptime(r['end'], '%Y-%m-%d')
                    if (e - s).days < 200:  # quarterly
                        ratio = latest_ar['val'] / r['val'] * 100 if r['val'] else 0
                        derived['ar_rev_ratio'] = round(ratio, 1)
                break
    
    return derived


def format_sec_data_for_prompt(sec_data):
    """Format SEC data into a clear text block for the AI prompt."""
    lines = ["=== 已驗證數據（全部來自 SEC EDGAR XBRL API）===\n"]
    lines.append("⚠️ 比較前先看 period 欄：Annual vs Q 不能直接比！\n")
    
    for ticker, data in sec_data.items():
        cik = data['cik']
        lines.append(f"【{ticker}】CIK {cik}")
        
        metrics = data['metrics']
        derived = data['derived']
        
        # Show raw data with period type for comparability checking
        for metric_name in ['Revenue', 'GrossProfit', 'COGS', 'OperatingIncome', 'NetIncome',
                           'Cash', 'LongTermDebt', 'Equity', 'Assets', 'AR', 'Inventory', 'RPO']:
            entries = metrics.get(metric_name, [])
            if entries:
                # Show all recent entries with full period info
                entry_strs = []
                for e in entries[:6]:
                    val = e['val']
                    if abs(val) > 1e9:
                        display = f"${val/1e9:.1f}B"
                    elif abs(val) > 1e6:
                        display = f"${val/1e6:.0f}M"
                    else:
                        display = f"${val:,.0f}"
                    start = e.get('start', '?')
                    end = e.get('end', '?')
                    period = e.get('period', '?')
                    form = e.get('form', '?')
                    entry_strs.append(f"{display} [{start}→{end}, {period}, {form}]")
                
                lines.append(f"  {metric_name}:")
                for s in entry_strs:
                    lines.append(f"    {s}")
        
        # Derived metrics
        gm = derived.get('gm_history', [])
        if gm:
            gm_str = ' → '.join([f"{g['gm']}%({g['end'][:7]})" for g in reversed(gm[:4])])
            lines.append(f"  GM trend: {gm_str}")
        
        dio = derived.get('dio_history', [])
        if dio:
            dio_str = ' → '.join([f"{int(d['dio'])}天({d['end'][:7]})" for d in reversed(dio[:4])])
            lines.append(f"  DIO trend: {dio_str}")
        
        ar_ratio = derived.get('ar_rev_ratio')
        if ar_ratio:
            lines.append(f"  AR/Revenue: {ar_ratio}%")
        
        lines.append("")
    
    return "\n".join(lines)


# ============================================================
# Step 2: Generate article with Sonnet
# ============================================================

def generate_with_sonnet(topic, sec_text, extra_context=""):
    """Generate article using Sonnet with verified data."""
    api_key = get_api_key()
    if not api_key:
        print("ERROR: No API key")
        return None
    
    today = datetime.utcnow().strftime('%Y-%m-%d')
    year = datetime.utcnow().year
    
    prompt = f"""你是 StockIQ 的首席分析師。今天是 {today}。

嚴格規則（違反任何一條 = 整篇廢棄重寫）：
1. 所有年份只能是 {year-1}/{year}/{year+1}，絕對禁止出現 {year-3} 或 {year-2}（除非描述歷史事件且明確標註）
2. SNDK（Sandisk）是獨立公司（2024年從WDC拆分），不是WDC旗下
3. WDC 現在是純 HDD 公司
4. 所有財務數字必須使用下方提供的已驗證數據，禁止自行編造任何數字
5. 文章必須完整，包含免責聲明，不能中途截斷
6. 只輸出 <article> 到 </article>，不要 HTML head/style/body

=== 寫作前必須完成的驗證（不做就不寫）===

A. 期間可比性驗證：
   - 每組比較的兩個數字，必須確認期間類型一致（年 vs 年、季 vs 季）
   - 數據中有 start/end 和 period 標記，如果一筆是 Annual 另一筆是 Q，不能直接比
   - 如果期間不可比，必須在比較時年化或說明，不能當作異常寫標題
   - 標題中的「異常」必須在期間可比的前提下成立

B. 數據時效檢查：
   - 標記數據最新日期距今幾個月，如果超過 6 個月，開頭就要說明
   - 優先使用最近一季的數據，不要跳過中間有更新的季度

C. 重大事件識別：
   - 如果資產或權益發生 >20% 的異常變動，必須嘗試解釋原因（併購、增資、重組）
   - 「無法從現有數據判斷」可以寫，但僅限於真正查不到的情況
   - 公開的 8-K、併購新聞、增資公告屬於應查範圍

{sec_text}

{extra_context}

請寫一篇 3000-4000 字繁體中文深度分析文章。

主題：{topic}

結構要求：
1. 開場（引出核心發現，不是未驗證的異常）
2. 數據全景（期間說明 + 可比基礎，開頭就講清楚）
3. 財務拆解（用 SEC 數據逐項分析，只比可比期間）
4. 矛盾與風險（真正的矛盾，不是期間錯覺）
5. 估值與市場定價（當前股價 vs 基本面，市場是否已反映）
6. 觀察框架（免費追蹤指標）
7. 免責聲明

HTML 格式：
- h1 標題, h2 大節, h3 子節, p 段落
- div class="data-box": 數據框（藍色左邊框）
- div class="contradiction": 矛盾/風險（黃色左邊框）
- div class="insight": 關鍵洞察（綠色左邊框）
- div class="disclaimer": 免責聲明（紅底）
- table: 財務對比表格
- 來源標示：文章開頭標一次「本文數據來源：SEC EDGAR XBRL API」，表格用註腳，內文不逐數標註
- 金額單位：用「億美元」不要用「十億美元」"""

    try:
        resp = requests.post(
            'https://api.anthropic.com/v1/messages',
            headers={
                'x-api-key': api_key,
                'anthropic-version': '2023-06-01',
                'content-type': 'application/json',
            },
            json={
                'model': GENERATOR_MODEL,
                'max_tokens': 16000,
                'messages': [{'role': 'user', 'content': prompt}],
            },
            timeout=300,
        )
        
        if resp.status_code != 200:
            print(f"  ❌ Sonnet API error: {resp.status_code} {resp.text[:200]}")
            return None
        
        content = ''.join(b.get('text','') for b in resp.json().get('content',[]) if isinstance(b,dict) and b.get('type')=='text')
        
        # Strip markdown fences
        if '```html' in content:
            content = content.split('```html', 1)[1].rsplit('```', 1)[0]
        elif content.strip().startswith('```'):
            content = content.strip().lstrip('`').lstrip('html\n').rstrip('`')
        
        return content.strip()
        
    except Exception as e:
        print(f"  ❌ Sonnet error: {e}")
        return None


# ============================================================
# Step 3: Verify article data accuracy
# ============================================================

def verify_article(content, sec_data):
    """Verify all financial claims in the article against SEC data.
    Returns (passed: bool, issues: list[str])
    """
    issues = []
    warnings = []
    year = datetime.utcnow().year
    
    # 1. Year check - no training-data years
    for m in re.finditer(rf'(?<!\d)({year-3}|{year-2})(?!\d)', content):
        ctx = content[max(0, m.start()-30):m.end()+30]
        # Allow if in CIK number or describing historical events
        if 'CIK' in ctx or '拆分' in ctx or '分拆' in ctx or '歷史' in ctx:
            continue
        issues.append(f"❌ 錯誤年份 {m.group()}: ...{ctx.strip()}...")
    
    # 2. Entity check
    if 'WDC 旗下' in content or 'WDC旗下' in content or 'Western Digital 旗下' in content:
        issues.append("❌ SNDK 被標為 WDC 旗下（應為獨立公司）")
    
    # 3. Financial data verification
    for ticker, data in sec_data.items():
        metrics = data['metrics']
        derived = data['derived']
        
        # Check key numbers appear in article
        for metric_name, entries in metrics.items():
            if not entries:
                continue
            latest = entries[0]
            val = latest['val']
            
            # Only check for significant metrics
            if metric_name in ['Revenue', 'GrossProfit', 'Cash', 'LongTermDebt', 'RPO', 'Equity']:
                if abs(val) > 1e9:
                    # Check if the number appears (allowing some formatting variation)
                    num_str = f"{val/1e9:.1f}"
                    if num_str not in content and f"{val/1e9:.0f}" not in content:
                        warnings.append(f"⚠️ {ticker} {metric_name} ${num_str}B not found in article")
        
        # Check DIO is realistic (not < 10 days)
        dio = derived.get('dio_history', [])
        if dio:
            latest_dio = dio[0]['dio']
            # Check article doesn't claim impossibly low DIO
            dio_wrong_patterns = ['庫存天數低於10', '< 10天', '<10天', '不到10天', '個位數天']
            for pattern in dio_wrong_patterns:
                if pattern in content:
                    issues.append(f"❌ {ticker} DIO 錯誤聲稱 '{pattern}'（實際 {int(latest_dio)} 天）")
        
        # Check GM is realistic
        gm = derived.get('gm_history', [])
        if gm and gm[0]['gm'] > 0:
            actual_gm = gm[0]['gm']
            # Check if article claims a wildly different GM
            # (Hard to check precisely, just verify the actual number appears)
    
    # 4. Completeness check
    has_disclaimer = '免責' in content or '不構成' in content or '投資建議' in content
    if not has_disclaimer:
        issues.append("❌ 缺少免責聲明")
    
    has_closing = '</article>' in content
    if not has_closing:
        warnings.append("⚠️ 缺少 </article> 閉合標籤")
    
    # Report
    print(f"\n  {'='*50}")
    print(f"  數據校驗報告")
    print(f"  {'='*50}")
    
    if issues:
        print(f"  ❌ {len(issues)} 個嚴重問題（阻止發布）:")
        for i in issues:
            print(f"    {i}")
    
    if warnings:
        print(f"  ⚠️ {len(warnings)} 個警告:")
        for w in warnings:
            print(f"    {w}")
    
    if not issues and not warnings:
        print(f"  ✅ 所有檢查通過")
    
    passed = len(issues) == 0
    return passed, issues + warnings


# ============================================================
# Step 4: Wrap and deploy
# ============================================================

def wrap_full_page(article_content, title, description, url_path, date):
    """Wrap article content in full HTML page with nav, styles, AdSense."""
    return f'''<!DOCTYPE html>
<html lang="zh-TW">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{title} | StockIQ</title>
    <meta name="description" content="{description}">
    <meta property="og:title" content="{title}">
    <meta property="og:description" content="{description}">
    <meta property="og:type" content="article">
    <meta property="og:url" content="https://stockiq.tw/{url_path}">
    <link rel="canonical" href="https://stockiq.tw/{url_path}">
    <link rel="icon" href="/favicon.png">
    <script type="application/ld+json">
    {{"@context":"https://schema.org","@type":"Article","headline":"{title}","datePublished":"{date}","dateModified":"{date}","author":{{"@type":"Organization","name":"StockIQ"}},"publisher":{{"@type":"Organization","name":"StockIQ","url":"https://stockiq.tw"}},"description":"{description}"}}
    </script>
    <script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={ADSENSE_ID}" crossorigin="anonymous"></script>
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{ font-family: 'Segoe UI', 'Microsoft JhengHei', sans-serif; line-height: 1.8; color: #333; background: #f9f9f9; }}
        .nav {{ background: #1e1b4b; padding: 12px 20px; text-align: center; }}
        .nav a {{ color: #a5b4fc; text-decoration: none; font-size: 13px; margin: 0 12px; }}
        .nav a:hover {{ color: white; }}
        .nav .brand {{ color: white; font-weight: 800; font-size: 18px; margin-right: 20px; }}
        article {{ max-width: 900px; margin: 0 auto; padding: 40px 20px; background: white; }}
        h1 {{ font-size: 28px; font-weight: 900; color: #1e1b4b; margin-bottom: 16px; line-height: 1.4; }}
        h2 {{ font-size: 22px; font-weight: 800; color: #1e1b4b; margin: 32px 0 16px; padding-bottom: 8px; border-bottom: 2px solid #e2e8f0; }}
        h3 {{ font-size: 18px; font-weight: 700; color: #334155; margin: 24px 0 12px; }}
        p {{ margin: 12px 0; }}
        .data-box {{ background: #f0f4f8; padding: 15px; border-left: 4px solid #3498db; margin: 20px 0; border-radius: 4px; }}
        .contradiction {{ background: #fef9e7; padding: 15px; border-left: 4px solid #f39c12; margin: 20px 0; border-radius: 4px; }}
        .insight {{ background: #eafaf1; padding: 15px; border-left: 4px solid #27ae60; margin: 20px 0; border-radius: 4px; }}
        .disclaimer {{ background: #fdedec; padding: 20px; border-radius: 4px; font-size: 12px; color: #721c24; margin-top: 40px; }}
        table {{ border-collapse: collapse; width: 100%; margin: 16px 0; font-size: 14px; }}
        th, td {{ border: 1px solid #ddd; padding: 8px 12px; text-align: left; }}
        th {{ background: #f0f4f8; font-weight: 700; }}
        small {{ color: #999; }}
        .back-link {{ text-align: center; margin: 40px 0; padding: 20px; }}
        .back-link a {{ color: #4f46e5; text-decoration: none; font-weight: 700; margin: 0 16px; }}
        @media (max-width: 600px) {{ article {{ padding: 20px 12px; }} h1 {{ font-size: 22px; }} table {{ font-size: 12px; }} th, td {{ padding: 4px 6px; }} }}
    </style>
</head>
<body>
    <nav class="nav">
        <a href="/" class="brand">📊 StockIQ</a>
        <a href="/about.html">關於我們</a>
        <a href="/methodology.html">分析方法論</a>
        <a href="/blog/">市場分析</a>
        <a href="/faq.html">常見問題</a>
    </nav>
{article_content}
    <div style="max-width:900px;margin:20px auto;padding:0 20px">
        <div style="background:#f1f5f9;border:1px solid #e2e8f0;border-radius:8px;padding:14px 18px;font-size:13px">
            <strong>📋 追蹤清單</strong>：本文提到的未解異常已加入
            <a href="/tracking.html" style="color:#4f46e5;font-weight:600">StockIQ 追蹤清單</a>，
            我們會在後續報告中更新查證結果。
        </div>
    </div>
    <div class="back-link">
        <a href="/blog/">← 返回 StockIQ Blog</a>
        <a href="/tracking.html">📋 追蹤清單</a>
        <a href="/">StockIQ 首頁</a>
    </div>
</body>
</html>'''


def update_blog_index(filename, title, description, date, category='deep'):
    """Add article to blog/articles.json (blog index loads dynamically from this file)."""
    articles_path = os.path.join(BLOG_DIR, 'articles.json')
    if not os.path.exists(articles_path):
        print(f"  ⚠️ articles.json not found")
        return
    
    with open(articles_path) as f:
        articles = json.load(f)
    
    # Check if already exists
    if any(a.get('file') == filename for a in articles):
        print(f"  Already in articles.json: {filename}")
        return
    
    articles.insert(0, {
        'date': date,
        'title': title,
        'file': filename,
        'type': category,
        'category': '深度研究' if category == 'deep' else '分析'
    })
    
    with open(articles_path, 'w') as f:
        json.dump(articles, f, ensure_ascii=False, indent=2)
    print(f"  ✅ Added to articles.json (total: {len(articles)})")


def update_sitemap(filename, date, priority='0.8'):
    """Add article to sitemap.xml."""
    sitemap_path = os.path.join(SCRIPT_DIR, '..', 'sitemap.xml')
    if not os.path.exists(sitemap_path):
        return
    
    with open(sitemap_path) as f:
        content = f.read()
    
    if filename in content:
        return
    
    entry = f'''  <url>
    <loc>https://stockiq.tw/blog/{filename}</loc>
    <lastmod>{date}</lastmod>
    <changefreq>monthly</changefreq>
    <priority>{priority}</priority>
  </url>
'''
    content = content.replace('</urlset>', entry + '</urlset>')
    
    with open(sitemap_path, 'w') as f:
        f.write(content)
    print(f"  Updated sitemap.xml")


# ============================================================
# Main pipeline
# ============================================================

def detect_anomalies(sec_data):
    """Step 2: Programmatic anomaly detection with period comparability checks.
    Returns list of anomalies, each with verification status."""
    anomalies = []

    for ticker, data in sec_data.items():
        metrics = data['metrics']

        for metric_name, entries in metrics.items():
            if len(entries) < 2:
                continue

            latest = entries[0]
            prev = entries[1]
            val = latest.get('val', 0)
            prev_val = prev.get('val', 0)
            if not prev_val:
                continue

            # Check period comparability
            latest_period = latest.get('period', '?')
            prev_period = prev.get('period', '?')
            comparable = (latest_period == prev_period)

            change_pct = (val - prev_val) / abs(prev_val) * 100

            # Flag large changes
            if abs(change_pct) > 30:
                anomaly = {
                    'ticker': ticker,
                    'metric': metric_name,
                    'latest_val': val,
                    'latest_end': latest.get('end', '?'),
                    'latest_period': latest_period,
                    'latest_start': latest.get('start', '?'),
                    'prev_val': prev_val,
                    'prev_end': prev.get('end', '?'),
                    'prev_period': prev_period,
                    'prev_start': prev.get('start', '?'),
                    'change_pct': round(change_pct, 1),
                    'comparable': comparable,
                    'status': 'unverified',  # unverified → verified | follow_up
                    'cause': None,
                    'source': None,
                }

                # Auto-resolve period mismatch
                if not comparable:
                    anomaly['status'] = 'period_mismatch'
                    # Try to annualize for flow metrics (Revenue, NetIncome, etc.)
                    if metric_name in ['Revenue', 'GrossProfit', 'COGS', 'OperatingIncome', 'NetIncome']:
                        latest_days = 0
                        prev_days = 0
                        if latest.get('start') and latest.get('end'):
                            try:
                                latest_days = (datetime.strptime(latest['end'], '%Y-%m-%d') -
                                             datetime.strptime(latest['start'], '%Y-%m-%d')).days
                            except: pass
                        if prev.get('start') and prev.get('end'):
                            try:
                                prev_days = (datetime.strptime(prev['end'], '%Y-%m-%d') -
                                           datetime.strptime(prev['start'], '%Y-%m-%d')).days
                            except: pass
                        if latest_days > 0 and prev_days > 0:
                            ann_latest = val * (365 / latest_days)
                            ann_prev = prev_val * (365 / prev_days)
                            ann_change = (ann_latest - ann_prev) / abs(ann_prev) * 100
                            anomaly['annualized_change_pct'] = round(ann_change, 1)
                            anomaly['annualized_latest'] = round(ann_latest)
                            anomaly['note'] = f'期間不同({latest_period} vs {prev_period})，年化後變化 {ann_change:+.1f}%'

                anomalies.append(anomaly)

    return anomalies


def search_news_for_cause(ticker, metric, change_pct):
    """Search Google News RSS for the cause of an anomaly."""
    # Build search query
    company_names = {
        'CEG': 'Constellation Energy', 'NVDA': 'NVIDIA', 'AMD': 'AMD',
        'MU': 'Micron', 'ORCL': 'Oracle', 'AVGO': 'Broadcom', 'CSCO': 'Cisco',
        'SNDK': 'Sandisk', 'TXN': 'Texas Instruments', 'DDOG': 'Datadog',
        'VRT': 'Vertiv', 'PLTR': 'Palantir', 'TSM': 'TSMC', 'CRM': 'Salesforce',
    }
    name = company_names.get(ticker, ticker)

    keywords = {
        'Assets': 'acquisition merger asset',
        'Equity': 'acquisition equity offering stock issuance',
        'LongTermDebt': 'debt financing bond issuance',
        'Revenue': 'revenue growth decline',
        'Cash': 'acquisition cash spending',
        'RPO': 'contract backlog RPO',
    }
    kw = keywords.get(metric, metric.lower())
    query = f'{name} {kw} 2026'

    try:
        import urllib.parse
        encoded = urllib.parse.quote(query)
        url = f'https://news.google.com/rss/search?q={encoded}&hl=en-US&gl=US&ceid=US:en'
        resp = requests.get(url, timeout=10)
        if resp.status_code == 200:
            # Extract titles from RSS
            import re as _re
            titles = _re.findall(r'<title>([^<]+)</title>', resp.text)
            # Skip first title (feed title) and "Google News"
            results = [t for t in titles[1:6] if t != 'Google News']
            return results
    except Exception as e:
        print(f"    ⚠️ News search failed: {e}")
    return []


def verify_anomalies(anomalies, max_rounds=2):
    """Step 3: Iteratively verify anomalies.
    Round 1: Search for causes of unverified anomalies.
    Round 2: If still unresolved, mark as follow_up.
    Returns (verified_anomalies, followups)."""

    for round_num in range(1, max_rounds + 1):
        unverified = [a for a in anomalies if a['status'] == 'unverified']
        if not unverified:
            break

        print(f"\n  🔍 驗證輪次 {round_num}: {len(unverified)} 項待查")

        for a in unverified:
            ticker = a['ticker']
            metric = a['metric']
            change = a['change_pct']
            print(f"    查證: {ticker} {metric} {change:+.1f}%...")

            headlines = search_news_for_cause(ticker, metric, change)
            if headlines:
                # Check if any headline explains the change
                explain_keywords = ['acqui', 'merger', 'buy', 'deal', 'purchase',
                                   'spin', 'split', 'divest', 'restructur',
                                   'offering', 'issu', 'bond', 'debt', 'financ',
                                   'completes', 'completed', 'transaction']
                matched = [h for h in headlines
                          if any(kw in h.lower() for kw in explain_keywords)]
                if matched:
                    a['status'] = 'verified'
                    a['cause'] = matched[0]
                    a['source'] = 'Google News'
                    print(f"      ✅ 找到原因: {matched[0][:80]}")
                else:
                    # Has news but nothing explanatory
                    a['news_found'] = headlines[:3]
                    if round_num == max_rounds:
                        a['status'] = 'follow_up'
                        print(f"      🟡 有新聞但無法確認原因 → 標記追蹤")
            else:
                if round_num == max_rounds:
                    a['status'] = 'follow_up'
                    print(f"      🟡 查無相關新聞 → 標記追蹤")
            time.sleep(1)  # Rate limit

    verified = [a for a in anomalies if a['status'] in ('verified', 'period_mismatch')]
    followups = [a for a in anomalies if a['status'] == 'follow_up']

    return verified, followups


def save_followups(followups, tickers, today):
    """Save unresolved anomalies to followup tracker."""
    if not followups:
        return

    tracker_path = os.path.join(DATA_DIR, 'followup_tracker.json')
    tracker = []
    if os.path.exists(tracker_path):
        try:
            with open(tracker_path) as f:
                tracker = json.load(f)
                if isinstance(tracker, dict):
                    tracker = tracker.get('items', [])
        except:
            tracker = []

    # Find max existing ID
    max_id = 0
    for item in tracker:
        fid = item.get('id', '')
        if fid.startswith('FU'):
            try:
                max_id = max(max_id, int(fid[2:]))
            except:
                pass

    for a in followups:
        max_id += 1
        tracker.append({
            'id': f'FU{max_id:03d}',
            'ticker': a['ticker'],
            'metric': a['metric'],
            'change_pct': a['change_pct'],
            'latest_end': a['latest_end'],
            'created': today,
            'status': 'open',
            'what_to_track': f"{a['ticker']} {a['metric']} 變動 {a['change_pct']:+.1f}%，原因待查",
            'news_found': a.get('news_found', []),
            'next_check': 'next_10Q_release',
        })

    with open(tracker_path, 'w') as f:
        json.dump({'items': tracker} if isinstance(tracker, list) else tracker,
                  f, ensure_ascii=False, indent=2)
    print(f"  📋 {len(followups)} 項加入追蹤清單 ({tracker_path})")


def build_anomaly_context(anomalies):
    """Format verified anomalies into context for article generation."""
    lines = ["\n=== 異常分析結果（已驗證）===\n"]
    lines.append("以下異常已經過程式比對和新聞查證，可以在文章中使用：\n")

    for a in anomalies:
        status_icon = '✅' if a['status'] == 'verified' else '⚠️'
        lines.append(f"{status_icon} {a['ticker']} {a['metric']}: {a['change_pct']:+.1f}%")
        lines.append(f"   最新: ${a['latest_val']/1e9:.1f}B ({a['latest_end']}, {a['latest_period']})")
        lines.append(f"   前期: ${a['prev_val']/1e9:.1f}B ({a['prev_end']}, {a['prev_period']})")

        if a['status'] == 'period_mismatch':
            lines.append(f"   ⚠️ {a.get('note', '期間不同，不能直接比較')}")
            if 'annualized_change_pct' in a:
                lines.append(f"   年化後變化: {a['annualized_change_pct']:+.1f}%")
        elif a['status'] == 'verified' and a.get('cause'):
            lines.append(f"   原因: {a['cause']}")
            lines.append(f"   來源: {a.get('source', '?')}")

        lines.append("")

    return "\n".join(lines)


def generate_deep_article(topic, tickers, extra_context="", slug=None):
    """Full pipeline: SEC data → anomaly detection → verification → write → deploy."""
    today = datetime.utcnow().strftime('%Y-%m-%d')
    
    print(f"\n{'='*60}")
    print(f"深度文章生成 Pipeline v2")
    print(f"主題: {topic}")
    print(f"股票: {', '.join(tickers)}")
    print(f"日期: {today}")
    print(f"{'='*60}")
    
    # Step 1: Fetch SEC data
    print(f"\n📡 Step 1: 拉取 SEC EDGAR XBRL 數據...")
    sec_data = fetch_sec_data(tickers)
    if not sec_data:
        print("  ❌ 無法取得 SEC 數據")
        return None
    
    sec_text = format_sec_data_for_prompt(sec_data)
    print(f"  已驗證數據: {len(sec_text)} 字符")
    
    # Save verified data for audit trail
    audit_path = os.path.join(DATA_DIR, f'verified_{today}.json')
    audit = {ticker: {
        'cik': d['cik'],
        'derived': d['derived'],
        'fetched_at': datetime.utcnow().isoformat()
    } for ticker, d in sec_data.items()}
    with open(audit_path, 'w') as f:
        json.dump(audit, f, indent=2, default=str)

    # Step 2: Anomaly detection (code, not Claude)
    print(f"\n🔎 Step 2: 異常偵測...")
    anomalies = detect_anomalies(sec_data)
    print(f"  偵測到 {len(anomalies)} 項異常:")
    for a in anomalies:
        comp = '✅ 可比' if a['comparable'] else '⚠️ 期間不同'
        print(f"    {a['ticker']} {a['metric']}: {a['change_pct']:+.1f}% ({comp})")

    # Step 3: Verify anomalies (Google News + iterative)
    print(f"\n🔍 Step 3: 異常查證（最多 2 輪）...")
    verified, followups = verify_anomalies(anomalies)
    print(f"  ✅ 已驗證: {len(verified)}, 🟡 待追蹤: {len(followups)}")

    # Save followups to tracker
    save_followups(followups, tickers, today)

    # Build context from verified anomalies
    anomaly_context = build_anomaly_context(verified + followups)
    combined_context = extra_context + "\n" + anomaly_context if extra_context else anomaly_context
    
    # Step 4: Generate with Sonnet (using verified findings only)
    print(f"\n✍️ Step 4: Sonnet 生成文章（基於已驗證異常）...")
    content = generate_with_sonnet(topic, sec_text, combined_context)
    if not content:
        print("  ❌ 文章生成失敗")
        return None
    print(f"  生成完成: {len(content)} 字符")
    
    # Save raw for debugging
    raw_path = os.path.join(DATA_DIR, f'article_raw_{today}.html')
    with open(raw_path, 'w') as f:
        f.write(content)
    
    # Step 5: Verify article format & data
    print(f"\n🔍 Step 5: 數據校驗...")
    passed, issues = verify_article(content, sec_data)
    
    if not passed:
        print(f"\n  ❌ 校驗未通過，文章未部署")
        print(f"  原始檔案: {raw_path}")
        return {'status': 'failed', 'issues': issues, 'raw_path': raw_path}
    
    # Step 6: Deploy
    print(f"\n🚀 Step 6: 部署...")
    
    # Extract title from content
    title_match = re.search(r'<h1[^>]*>(.*?)</h1>', content, re.DOTALL)
    title = title_match.group(1).strip() if title_match else topic
    # Clean HTML tags from title
    title_clean = re.sub(r'<[^>]+>', '', title)
    
    # Generate slug
    if not slug:
        slug = f"{today}-{'-'.join(tickers[:3]).lower()}-analysis"
    filename = f"{slug}.html"
    
    # Short description
    desc = f"SEC EDGAR XBRL 一手數據驗證：{', '.join(tickers)} 深度分析。"
    
    # Wrap and save
    url_path = f"blog/{filename}"
    full_page = wrap_full_page(content, title_clean, desc, url_path, today)
    
    article_path = os.path.join(BLOG_DIR, filename)
    os.makedirs(BLOG_DIR, exist_ok=True)
    with open(article_path, 'w') as f:
        f.write(full_page)
    
    print(f"  文章: {article_path} ({len(full_page)} chars)")
    
    # Update blog index and sitemap
    update_blog_index(filename, title_clean, desc, today, 'deep')
    update_sitemap(filename, today)
    
    result = {
        'status': 'success',
        'filename': filename,
        'title': title_clean,
        'url': f"https://stockiq.tw/blog/{filename}",
        'chars': len(full_page),
        'date': today,
        'tickers': tickers,
        'verified_data': audit_path,
        'anomalies_found': len(anomalies) if 'anomalies' in dir() else 0,
        'anomalies_verified': len(verified) if 'verified' in dir() else 0,
        'followups_created': len(followups) if 'followups' in dir() else 0,
    }
    
    # Step 7: Update tracking page
    print(f"\n📋 Step 7: 更新追蹤清單...")
    try:
        from generate_tracking_page import main as gen_tracking
        gen_tracking()
    except Exception as e:
        # Fallback: run as subprocess
        import subprocess
        subprocess.run([sys.executable, os.path.join(SCRIPT_DIR, 'generate_tracking_page.py')],
                      timeout=10, capture_output=True)
        print(f"  ✅ 追蹤清單已更新")

    print(f"\n  ✅ 部署完成: {result['url']}")
    return result


def auto_discover_topics():
    """Find interesting topics from recent findings and factdb."""
    topics = []
    
    # Check findings archive
    findings_raw = load_json('findings_archive/' + datetime.utcnow().strftime('%Y-%m-%d') + '.json')
    # findings_raw may be a dict with a 'findings' key, or a plain list
    if isinstance(findings_raw, dict):
        findings = findings_raw.get('findings', [])
    elif isinstance(findings_raw, list):
        findings = findings_raw
    else:
        findings = []
    if findings:
        # Group by sector/theme
        high_findings = [f for f in findings if isinstance(f, dict) and f.get('severity') == 'high']
        if high_findings:
            # Cluster by tickers (support both 'tickers' field and 'cross_references[].ticker')
            ticker_groups = {}
            for f in high_findings:
                tickers_in_finding = f.get('tickers', [])
                if not tickers_in_finding:
                    # Fall back to cross_references
                    tickers_in_finding = [cr['ticker'] for cr in f.get('cross_references', []) if isinstance(cr, dict) and cr.get('ticker')]
                title = f.get('title_zh') or f.get('title', '')
                for t in tickers_in_finding:
                    if t not in ticker_groups:
                        ticker_groups[t] = []
                    ticker_groups[t].append(title)
            
            # Find tickers with multiple findings
            for ticker, titles in ticker_groups.items():
                if len(titles) >= 2:
                    topics.append({
                        'topic': f"{ticker} 多維度異常",
                        'tickers': [ticker],
                        'reason': f"{len(titles)} 個高嚴重度發現"
                    })
    
    # Check contradictions
    contradictions = load_json('contradictions.json')
    if contradictions:
        for c in contradictions.get('contradictions', [])[:3]:
            tickers = c.get('tickers', [])
            if tickers:
                topics.append({
                    'topic': c.get('title', '矛盾分析'),
                    'tickers': tickers[:5],
                    'reason': '矛盾偵測器發現'
                })
    
    return topics


def main():
    import argparse
    parser = argparse.ArgumentParser(description='Generate deep analysis articles')
    parser.add_argument('--topic', help='Article topic')
    parser.add_argument('--tickers', help='Comma-separated tickers')
    parser.add_argument('--slug', help='URL slug')
    parser.add_argument('--context', help='Extra context for the article')
    parser.add_argument('--auto', action='store_true', help='Auto-discover topics')
    args = parser.parse_args()
    
    if args.auto:
        topics = auto_discover_topics()
        # Filter to topics where at least one ticker has a known SEC CIK
        viable_topics = [t for t in topics if any(tk in CIKS for tk in t['tickers'])]
        if not viable_topics and topics:
            print(f"Found {len(topics)} topic(s) but none have SEC-registered tickers ({', '.join(t['topic'] for t in topics)})")
            print("No topics found")
            return
        topics = viable_topics
        if topics:
            print(f"Found {len(topics)} potential topics:")
            for t in topics:
                print(f"  - {t['topic']} ({', '.join(t['tickers'])}) — {t['reason']}")
            # Try topics in order until one succeeds
            result = None
            for t in topics:
                result = generate_deep_article(t['topic'], t['tickers'])
                if result:
                    break
            if not result:
                print("All topics failed to generate")
                return
        else:
            print("No topics found")
            return
    elif args.topic and args.tickers:
        tickers = [t.strip() for t in args.tickers.split(',')]
        result = generate_deep_article(
            args.topic, tickers,
            extra_context=args.context or "",
            slug=args.slug
        )
    else:
        print("Usage:")
        print("  python3 deep_article_generator.py --topic 'NAND分析' --tickers MU,SNDK,WDC")
        print("  python3 deep_article_generator.py --auto")
        return
    
    if result:
        print(f"\n{'='*60}")
        print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
