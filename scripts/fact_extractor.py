#!/usr/bin/env python3
"""
fact_extractor.py - Extract structured facts from unstructured news/filings

The problem: We read 500+ articles/day but store NOTHING.
Every headline is seen once and forgotten.

The solution: Extract specific, queryable facts and store them.
Then cross-reference facts to find patterns humans miss.

Fact types:
- insider_trade: CEO/CFO buys/sells shares
- buyback: Company announces share repurchase  
- guidance: Company gives forward guidance
- analyst_revision: Analyst upgrades/downgrades or changes price target
- deal: M&A, partnership, contract
- policy: Government policy, regulation, tariff
- executive_move: CEO/CFO hire/fire/resign
- product: Product launch, recall, FDA approval
- legal: Lawsuit, investigation, settlement
- macro: Fed rate, CPI, GDP, jobs data

Each fact is:
- Timestamped (when did we learn this?)
- Sourced (where did we get it?)  
- Ticker-tagged (what stocks does it affect?)
- Categorized (what type of fact?)
- Quantified (numbers extracted when possible)
- Linked (what other facts does it relate to?)
"""
import json, os, re, time
from datetime import datetime, timedelta

try:
    import requests
    from xml.etree import ElementTree
except ImportError:
    pass

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, '..', 'data')
FACTDB_PATH = os.path.join(DATA_DIR, 'factdb.json')

# ═══════════════════════════════════════════════
# FACT DATABASE
# ═══════════════════════════════════════════════

def load_factdb():
    if os.path.exists(FACTDB_PATH):
        with open(FACTDB_PATH) as f:
            return json.load(f)
    return {'facts': [], 'last_updated': None, 'stats': {}}

def save_factdb(db):
    db['last_updated'] = datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ')
    
    # Update stats
    types = {}
    tickers = {}
    for fact in db['facts']:
        t = fact.get('type', 'unknown')
        types[t] = types.get(t, 0) + 1
        for ticker in fact.get('tickers', []):
            tickers[ticker] = tickers.get(ticker, 0) + 1
    
    db['stats'] = {
        'total_facts': len(db['facts']),
        'by_type': types,
        'top_tickers': dict(sorted(tickers.items(), key=lambda x: -x[1])[:20]),
    }
    
    with open(FACTDB_PATH, 'w') as f:
        json.dump(db, f, indent=2, ensure_ascii=False, default=str)

def add_fact(db, fact):
    """Add a fact, deduplicating by content hash."""
    # Simple dedup: same type + same tickers + same day + similar headline
    for existing in db['facts'][-200:]:  # Check last 200 only for speed
        if (existing.get('type') == fact.get('type') and
            existing.get('tickers') == fact.get('tickers') and
            existing.get('date') == fact.get('date') and
            _similar(existing.get('headline', ''), fact.get('headline', ''))):
            return False  # Duplicate
    
    fact['id'] = f"{fact.get('date', 'unknown')}_{len(db['facts'])}"
    fact['extracted_at'] = datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ')
    db['facts'].append(fact)
    return True

def _similar(a, b):
    """Quick similarity check — same first 50 chars."""
    return a[:50].lower() == b[:50].lower() if a and b else False

# ═══════════════════════════════════════════════
# EXTRACTORS — Each source type has its own extractor
# ═══════════════════════════════════════════════

# Known ticker patterns for extraction
TICKER_MAP = {
    # Major US
    'apple': 'AAPL', 'microsoft': 'MSFT', 'google': 'GOOG', 'alphabet': 'GOOG',
    'amazon': 'AMZN', 'meta': 'META', 'facebook': 'META', 'nvidia': 'NVDA',
    'tesla': 'TSLA', 'amd': 'AMD', 'intel': 'INTC', 'broadcom': 'AVGO',
    'tsmc': 'TSM', 'taiwan semiconductor': 'TSM', 'marvell': 'MRVL',
    'super micro': 'SMCI', 'supermicro': 'SMCI', 'dell': 'DELL',
    'micron': 'MU', 'qualcomm': 'QCOM', 'arm': 'ARM',
    'palantir': 'PLTR', 'snowflake': 'SNOW', 'salesforce': 'CRM',
    'coreweave': 'CRWV', 'vertiv': 'VRT', 'asml': 'ASML',
    'applied materials': 'AMAT', 'lam research': 'LRCX', 'kla': 'KLAC',
    'constellation energy': 'CEG', 'vistra': 'VST', 'oklo': 'OKLO',
    'softbank': '9984.T', 'foxconn': '2317.TW', 'hon hai': '2317.TW',
    # TW
    '台積電': '2330.TW', '鴻海': '2317.TW', '廣達': '2382.TW',
    '緯穎': '6669.TW', '台達電': '2308.TW', '聯發科': '2454.TW',
    '世芯': '3661.TW', '日月光': '3711.TW',
}

def extract_tickers(text):
    """Extract ticker symbols from text."""
    found = set()
    text_lower = text.lower()
    
    # Check known names
    for name, ticker in TICKER_MAP.items():
        if name in text_lower:
            found.add(ticker)
    
    # Check explicit ticker mentions ($NVDA, NVDA)
    for match in re.findall(r'\$?([A-Z]{2,5})(?:\s|,|\.|\)|$)', text):
        if match in ('CEO', 'CFO', 'COO', 'CTO', 'IPO', 'ETF', 'SEC', 'FDA', 'GDP', 
                     'CPI', 'THE', 'FOR', 'AND', 'ARE', 'NOT', 'BUT', 'ALL', 'CAN',
                     'HAS', 'HAD', 'WAS', 'DID', 'GET', 'GOT', 'NEW', 'NOW', 'OLD',
                     'BIG', 'TOP', 'LOW', 'HIGH', 'JUST', 'SAYS', 'MORE', 'THAN',
                     'WILL', 'THAT', 'THIS', 'FROM', 'WITH', 'HAVE', 'BEEN', 'WHAT',
                     'WHEN', 'HOW', 'WHY', 'WHO', 'ITS', 'RSS', 'API', 'AI', 'US'):
            continue
        found.add(match)
    
    return list(found)

# Pattern matchers for different fact types
INSIDER_PATTERNS = [
    (r'(?:CEO|CFO|CTO|COO|director|insider|officer|executive)\s+(?:buys?|purchases?|acquires?)\s+([\d,.]+(?:K|M|B)?)\s*(?:shares?|stock)', 'buy'),
    (r'(?:CEO|CFO|CTO|COO|director|insider|officer|executive)\s+(?:sells?|dumps?|unloads?)\s+([\d,.]+(?:K|M|B)?)\s*(?:shares?|stock)', 'sell'),
    (r'insider\s+(?:buying|purchasing|accumulating)', 'buy'),
    (r'insider\s+(?:selling|dumping|unloading)', 'sell'),
    (r'(?:buys?|purchases?)\s+([\d,.]+(?:K|M|B)?)\s*(?:shares?|worth)', 'buy'),
]

BUYBACK_PATTERNS = [
    (r'(?:buyback|repurchase|share\s+repurchase)\s+(?:of\s+)?\$?([\d,.]+(?:\s*(?:billion|million|B|M)))', 'amount'),
    (r'\$?([\d,.]+)\s*(?:billion|B)\s+(?:buyback|repurchase|share\s+repurchase)', 'amount'),
    (r'(?:authorized?|announced?|plans?)\s+.*?\$?([\d,.]+)\s*(?:billion|million|B|M)\s+(?:in\s+)?(?:stock\s+)?(?:buyback|repurchase)', 'amount'),
]

GUIDANCE_PATTERNS = [
    (r'(?:guidance|outlook|expects?|forecasts?|projects?).*?(?:revenue|sales|earnings|EPS).*?\$?([\d,.]+)', 'metric'),
    (r'(?:revenue|sales|earnings|EPS)\s+(?:guidance|outlook).*?\$?([\d,.]+)', 'metric'),
    (r'(?:raises?|lowers?|cuts?|maintains?|reaffirms?)\s+(?:guidance|outlook|forecast)', 'direction'),
]

ANALYST_PATTERNS = [
    (r'(?:upgrades?|downgrades?|initiates?|raises?\s+(?:price\s+)?target)', 'action'),
    (r'price\s+target\s+(?:to|at|of)\s+\$?([\d,.]+)', 'target'),
    (r'(?:overweight|underweight|outperform|underperform|buy|sell|hold|neutral)\s+(?:rating|recommendation)', 'rating'),
]

DEAL_PATTERNS = [
    (r'(?:acquires?|merges?\s+with|buys?|purchases?)\s+(\w+(?:\s+\w+)?)\s+(?:for|in)\s+\$?([\d,.]+(?:\s*(?:billion|million|B|M)))', 'acquisition'),
    (r'(?:merger|acquisition|takeover|deal)\s+(?:with|of)\s+(\w+)', 'deal'),
    (r'(?:partnership|contract|agreement|deal)\s+(?:with|from)\s+(\w+)', 'partnership'),
    (r'\$?([\d,.]+)\s*(?:billion|million|B|M)\s+(?:deal|contract|order|agreement)', 'contract'),
]

POLICY_PATTERNS = [
    (r'(?:tariff|duty|duties)\s+(?:on|of|at)\s+(\d+)%', 'tariff'),
    (r'(\d+)%\s+(?:tariff|duty)', 'tariff'),
    (r'(?:sanctions?|ban|restrict|embargo)\s+(?:on|against)\s+(\w+)', 'sanction'),
    (r'(?:subsidy|subsidies|incentive|tax\s+credit)\s+(?:of|worth)?\s*\$?([\d,.]+(?:\s*(?:billion|million|B|M)))', 'subsidy'),
]

MACRO_PATTERNS = [
    (r'(?:fed|federal\s+reserve)\s+(?:raises?|cuts?|holds?|maintains?)\s+(?:rates?|interest)', 'fed_rate'),
    (r'(?:CPI|inflation)\s+(?:at|rose?|fell?|came\s+in\s+at)\s+([\d.]+)%', 'cpi'),
    (r'(?:GDP|growth)\s+(?:at|of|grew?)\s+([\d.]+)%', 'gdp'),
    (r'(?:unemployment|jobless|payrolls?|jobs?)\s+.*?([\d,.]+(?:K|M)?)', 'jobs'),
]

def classify_headline(headline):
    """Classify a headline into fact type and extract key data."""
    hl = headline.lower() if headline else ''
    
    # Try each pattern category
    for pattern, action in INSIDER_PATTERNS:
        m = re.search(pattern, hl, re.IGNORECASE)
        if m:
            return {'type': 'insider_trade', 'action': action, 'detail': m.group(0)}
    
    for pattern, field in BUYBACK_PATTERNS:
        m = re.search(pattern, hl, re.IGNORECASE)
        if m:
            return {'type': 'buyback', 'amount_raw': m.group(1), 'detail': m.group(0)}
    
    for pattern, field in GUIDANCE_PATTERNS:
        m = re.search(pattern, hl, re.IGNORECASE)
        if m:
            return {'type': 'guidance', 'detail': m.group(0)}
    
    for pattern, field in ANALYST_PATTERNS:
        m = re.search(pattern, hl, re.IGNORECASE)
        if m:
            return {'type': 'analyst_revision', 'detail': m.group(0)}
    
    for pattern, field in DEAL_PATTERNS:
        m = re.search(pattern, hl, re.IGNORECASE)
        if m:
            return {'type': 'deal', 'deal_type': field, 'detail': m.group(0)}
    
    for pattern, field in POLICY_PATTERNS:
        m = re.search(pattern, hl, re.IGNORECASE)
        if m:
            return {'type': 'policy', 'policy_type': field, 'detail': m.group(0)}
    
    for pattern, field in MACRO_PATTERNS:
        m = re.search(pattern, hl, re.IGNORECASE)
        if m:
            return {'type': 'macro', 'macro_type': field, 'detail': m.group(0)}
    
    # Check for earnings-related
    if any(w in hl for w in ['earnings', 'quarterly', 'q1', 'q2', 'q3', 'q4', 'revenue', 'profit', 'loss', 'eps']):
        return {'type': 'earnings', 'detail': headline[:100]}
    
    # Check for executive moves
    if any(w in hl for w in ['resign', 'appoint', 'hire', 'fired', 'step down', 'retire', 'new ceo', 'new cfo']):
        return {'type': 'executive_move', 'detail': headline[:100]}
    
    return {'type': 'general', 'detail': headline[:100]}


# ═══════════════════════════════════════════════
# SOURCE: SEC EDGAR Form 4 (Insider Trading)
# ═══════════════════════════════════════════════

SEC_CIKS = {
    '1045810': 'NVDA', '1318605': 'TSM', '2488': 'AMD',
    '1326801': 'META', '789019': 'MSFT', '1652044': 'GOOG',
    '1018724': 'AMZN', '1844971': 'CRWV', '1375365': 'SMCI',
    '320193': 'AAPL', '1067983': 'BRK-B', '1559720': 'AVGO',
    '1413329': 'MRVL', '1571996': 'DELL', '1645590': 'PLTR',
}

def extract_sec_form4():
    """Extract insider trading facts from SEC EDGAR Form 4 filings."""
    facts = []
    
    try:
        url = 'https://efts.sec.gov/LATEST/search-index?q=%22form+4%22&dateRange=custom&startdt=2026-11-22&enddt=2026-11-29&forms=4'
        # Use RSS feed instead
        url = 'https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=4&dateb=&owner=include&count=40&search_text=&output=atom'
        resp = requests.get(url, timeout=15, headers={
            'User-Agent': 'StockIQ Research bot@stockiq.tw',
            'Accept': 'application/atom+xml',
        })
        
        if resp.status_code != 200:
            print(f"  SEC Form 4 RSS: HTTP {resp.status_code}")
            return facts
        
        root = ElementTree.fromstring(resp.content)
        ns = {'atom': 'http://www.w3.org/2005/Atom'}
        
        for entry in root.findall('.//atom:entry', ns)[:30]:
            title = entry.find('atom:title', ns)
            updated = entry.find('atom:updated', ns)
            summary = entry.find('atom:summary', ns)
            
            if title is None:
                continue
            
            title_text = title.text or ''
            
            # Extract company and person from title
            # Format: "4 - Company Name (0001234567) (Filer)"
            match = re.match(r'4\s*-\s*(.+?)\s*\((\d+)\)', title_text)
            if not match:
                continue
            
            company = match.group(1).strip()
            cik = match.group(2)
            
            ticker = SEC_CIKS.get(cik, None)
            if not ticker:
                # Try to find ticker from company name
                tickers = extract_tickers(company)
                ticker = tickers[0] if tickers else None
            
            if not ticker:
                continue
            
            fact = {
                'type': 'insider_trade',
                'tickers': [ticker],
                'company': company,
                'cik': cik,
                'headline': title_text[:200],
                'date': updated.text[:10] if updated is not None and updated.text else datetime.utcnow().strftime('%Y-%m-%d'),
                'source': 'sec_edgar_form4',
            }
            facts.append(fact)
        
        time.sleep(0.3)
        
    except Exception as e:
        print(f"  SEC Form 4 error: {e}")
    
    return facts

# ═══════════════════════════════════════════════
# SOURCE: Google News (General facts)
# ═══════════════════════════════════════════════

def extract_news_facts(topics=None):
    """Extract structured facts from Google News headlines."""
    if topics is None:
        topics = [
            'stock buyback billion 2026',
            'insider buying shares CEO',
            'earnings guidance raises forecast',
            'analyst upgrade downgrade price target',
            'merger acquisition deal billion',
            'tariff trade policy',
            'federal reserve rate',
            'short squeeze short interest',
        ]
    
    facts = []
    seen_headlines = set()
    
    for topic in topics:
        try:
            url = f'https://news.google.com/rss/search?q={topic.replace(" ", "+")}+when:3d&hl=en-US&gl=US&ceid=US:en'
            resp = requests.get(url, timeout=10)
            if resp.status_code != 200:
                continue
            
            root = ElementTree.fromstring(resp.content)
            
            for item in root.findall('.//item')[:10]:
                title_el = item.find('title')
                pubdate_el = item.find('pubDate')
                
                if title_el is None or not title_el.text:
                    continue
                
                headline = title_el.text.strip()
                
                # Dedup by headline
                if headline[:60] in seen_headlines:
                    continue
                seen_headlines.add(headline[:60])
                
                # Classify
                classification = classify_headline(headline)
                if classification['type'] == 'general':
                    continue  # Skip unclassifiable headlines
                
                # Extract tickers
                tickers = extract_tickers(headline)
                if not tickers:
                    continue  # Skip if no ticker found
                
                # Parse date
                date = datetime.utcnow().strftime('%Y-%m-%d')
                if pubdate_el is not None and pubdate_el.text:
                    try:
                        from email.utils import parsedate_to_datetime
                        dt = parsedate_to_datetime(pubdate_el.text)
                        date = dt.strftime('%Y-%m-%d')
                    except Exception:
                        pass
                
                fact = {
                    'type': classification['type'],
                    'tickers': tickers,
                    'headline': headline[:200],
                    'detail': classification.get('detail', ''),
                    'date': date,
                    'source': 'google_news',
                    'search_topic': topic,
                }
                
                # Add extra fields based on type
                if classification['type'] == 'insider_trade':
                    fact['action'] = classification.get('action', 'unknown')
                elif classification['type'] == 'buyback':
                    fact['amount_raw'] = classification.get('amount_raw', '')
                elif classification['type'] == 'analyst_revision':
                    fact['detail'] = classification.get('detail', '')
                elif classification['type'] == 'policy':
                    fact['policy_type'] = classification.get('policy_type', '')
                
                facts.append(fact)
            
            time.sleep(0.5)
            
        except Exception as e:
            print(f"  News extraction error ({topic[:30]}): {e}")
            continue
    
    return facts

# ═══════════════════════════════════════════════
# SOURCE: Yahoo Finance (Short Interest + Estimates)
# ═══════════════════════════════════════════════

def extract_short_interest(tickers):
    """Extract short interest data from Yahoo Finance."""
    import yfinance as yf
    
    facts = []
    today = datetime.utcnow().strftime('%Y-%m-%d')
    
    for ticker in tickers:
        try:
            stock = yf.Ticker(ticker)
            info = stock.info
            
            if not info:
                continue
            
            short_pct = info.get('shortPercentOfFloat')
            short_ratio = info.get('shortRatio')  # Days to cover
            shares_short = info.get('sharesShort')
            
            if short_pct is not None and short_pct > 0.05:  # >5% float shorted
                severity = 'high' if short_pct > 0.2 else 'medium' if short_pct > 0.1 else 'low'
                
                fact = {
                    'type': 'short_interest',
                    'tickers': [ticker],
                    'short_pct_float': round(short_pct * 100, 1),
                    'short_ratio_days': round(short_ratio, 1) if short_ratio else None,
                    'shares_short': shares_short,
                    'severity': severity,
                    'date': today,
                    'source': 'yahoo_finance',
                    'headline': f'{ticker} short interest {short_pct*100:.1f}% of float, {short_ratio:.1f} days to cover' if short_ratio else f'{ticker} short interest {short_pct*100:.1f}% of float',
                }
                facts.append(fact)
            
            # Earnings estimates
            recommendations = info.get('recommendationKey', '')
            target_mean = info.get('targetMeanPrice')
            current_price = info.get('currentPrice') or info.get('regularMarketPrice')
            
            if target_mean and current_price and current_price > 0:
                upside = (target_mean / current_price - 1) * 100
                if abs(upside) > 15:  # Significant gap
                    fact = {
                        'type': 'analyst_consensus',
                        'tickers': [ticker],
                        'target_mean': round(target_mean, 2),
                        'current_price': round(current_price, 2),
                        'upside_pct': round(upside, 1),
                        'recommendation': recommendations,
                        'num_analysts': info.get('numberOfAnalystOpinions'),
                        'date': today,
                        'source': 'yahoo_finance',
                        'headline': f'{ticker} analyst target ${target_mean:.0f} vs current ${current_price:.0f} ({upside:+.1f}%)',
                    }
                    facts.append(fact)
            
            time.sleep(0.3)
            
        except Exception as e:
            continue
    
    return facts

# ═══════════════════════════════════════════════
# CROSS-REFERENCING — Find patterns across facts
# ═══════════════════════════════════════════════

def cross_reference(db):
    """Find meaningful patterns by cross-referencing facts."""
    patterns = []
    
    # Group recent facts by ticker
    recent_cutoff = (datetime.utcnow() - timedelta(days=7)).strftime('%Y-%m-%d')
    ticker_facts = {}
    for fact in db['facts']:
        if fact.get('date', '') >= recent_cutoff:
            for ticker in fact.get('tickers', []):
                ticker_facts.setdefault(ticker, []).append(fact)
    
    for ticker, facts in ticker_facts.items():
        types = [f['type'] for f in facts]
        type_set = set(types)
        
        # Pattern: Insider buy + buyback = very bullish
        if 'insider_trade' in type_set and 'buyback' in type_set:
            insider_buys = [f for f in facts if f['type'] == 'insider_trade' and f.get('action') == 'buy']
            if insider_buys:
                patterns.append({
                    'pattern': 'insider_buy_plus_buyback',
                    'ticker': ticker,
                    'severity': 'high',
                    'description_zh': f'{ticker} 內部人買入 + 公司回購 = 極強看多訊號',
                    'facts': [f['id'] for f in facts if f['type'] in ('insider_trade', 'buyback')],
                })
        
        # Pattern: Analyst upgrade + insider buy = strong conviction
        if 'analyst_revision' in type_set and 'insider_trade' in type_set:
            patterns.append({
                'pattern': 'analyst_upgrade_insider_buy',
                'ticker': ticker,
                'severity': 'high',
                'description_zh': f'{ticker} 分析師升評 + 內部人買入 = 多方信心強',
                'facts': [f['id'] for f in facts if f['type'] in ('analyst_revision', 'insider_trade')],
            })
        
        # Pattern: High short interest + insider buy = squeeze candidate
        if 'short_interest' in type_set and 'insider_trade' in type_set:
            short_facts = [f for f in facts if f['type'] == 'short_interest']
            insider_buys = [f for f in facts if f['type'] == 'insider_trade' and f.get('action') == 'buy']
            if short_facts and insider_buys:
                patterns.append({
                    'pattern': 'short_squeeze_candidate',
                    'ticker': ticker,
                    'severity': 'high',
                    'description_zh': f'{ticker} 高做空比率 + 內部人買入 = 軋空候選',
                    'facts': [f['id'] for f in short_facts + insider_buys],
                })
        
        # Pattern: Guidance raise + analyst target gap = undervalued
        if 'guidance' in type_set and 'analyst_consensus' in type_set:
            consensus = [f for f in facts if f['type'] == 'analyst_consensus']
            for c in consensus:
                if c.get('upside_pct', 0) > 20:
                    patterns.append({
                        'pattern': 'guidance_plus_undervalued',
                        'ticker': ticker,
                        'severity': 'medium',
                        'description_zh': f'{ticker} 公司上修指引 + 分析師目標價高出 {c["upside_pct"]:.0f}%',
                        'facts': [f['id'] for f in facts if f['type'] in ('guidance', 'analyst_consensus')],
                    })
        
        # Pattern: Multiple fact types = something brewing
        if len(type_set) >= 3:
            patterns.append({
                'pattern': 'multi_signal_convergence',
                'ticker': ticker,
                'severity': 'medium',
                'description_zh': f'{ticker} 多重訊號匯聚（{", ".join(type_set)}）— 有事在發酵',
                'facts': [f['id'] for f in facts],
            })
    
    return patterns

# ═══════════════════════════════════════════════
# MAIN PIPELINE
# ═══════════════════════════════════════════════

# Key tickers to track for short interest / analyst data
TRACKED_TICKERS = [
    'NVDA', 'AMD', 'AVGO', 'MRVL', 'TSM', 'SMCI', 'VRT',
    'META', 'MSFT', 'GOOG', 'AMZN', 'AAPL', 'CRWV',
    'DELL', 'HPE', 'PLTR', 'ARM', 'QCOM',
    'CEG', 'VST', 'OKLO', 'SMR',
    'MU', 'WDC', 'ASML', 'AMAT', 'LRCX',
]

def run_extraction():
    print(f"{'='*60}")
    print(f"📦 StockIQ 事實萃取引擎")
    print(f"{'='*60}")
    print(f"Time: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}\n")
    
    db = load_factdb()
    initial_count = len(db['facts'])
    
    # Source 1: SEC Form 4 (Insider Trading)
    print("📋 Source 1: SEC Form 4 內部人交易...")
    sec_facts = extract_sec_form4()
    added = sum(1 for f in sec_facts if add_fact(db, f))
    print(f"   → 擷取 {len(sec_facts)} 筆，新增 {added} 筆")
    
    # Source 2: Google News (Structured extraction)
    print("📰 Source 2: Google News 新聞萃取...")
    news_facts = extract_news_facts()
    added = sum(1 for f in news_facts if add_fact(db, f))
    print(f"   → 擷取 {len(news_facts)} 筆，新增 {added} 筆")
    
    # Source 3: Yahoo Finance (Short Interest + Estimates)
    print("📊 Source 3: Yahoo Finance 做空/估值數據...")
    yf_facts = extract_short_interest(TRACKED_TICKERS)
    added = sum(1 for f in yf_facts if add_fact(db, f))
    print(f"   → 擷取 {len(yf_facts)} 筆，新增 {added} 筆")
    
    # Cross-reference
    print(f"\n🔗 交叉比對...")
    patterns = cross_reference(db)
    db['patterns'] = patterns
    
    # Save
    save_factdb(db)
    
    new_count = len(db['facts']) - initial_count
    
    print(f"\n{'='*60}")
    print(f"📊 事實數據庫統計")
    print(f"{'='*60}")
    print(f"總事實數: {len(db['facts'])}（本次新增 {new_count}）")
    
    if db['stats'].get('by_type'):
        print(f"\n分類統計:")
        for t, c in sorted(db['stats']['by_type'].items(), key=lambda x: -x[1]):
            emoji_map = {
                'insider_trade': '👤', 'buyback': '💰', 'guidance': '📢',
                'analyst_revision': '📊', 'analyst_consensus': '🎯',
                'deal': '🤝', 'policy': '🏛️', 'macro': '🌐',
                'short_interest': '📉', 'earnings': '💹',
                'executive_move': '👔', 'general': '📄',
            }
            print(f"  {emoji_map.get(t, '📌')} {t}: {c}")
    
    if db['stats'].get('top_tickers'):
        top5 = list(db['stats']['top_tickers'].items())[:10]
        print(f"\n最多被提及標的:")
        for ticker, count in top5:
            print(f"  {ticker}: {count} 筆事實")
    
    if patterns:
        print(f"\n🔗 發現 {len(patterns)} 個交叉模式:")
        for p in patterns:
            emoji = '🔴' if p['severity'] == 'high' else '🟡'
            print(f"  {emoji} {p['description_zh']}")
    
    return db

if __name__ == '__main__':
    run_extraction()
