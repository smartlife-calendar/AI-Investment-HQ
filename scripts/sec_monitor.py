#!/usr/bin/env python3
"""
sec_monitor.py - Phase 2: SEC EDGAR monitoring
Tracks Form 4 (insider trading) and 8-K (material events) filings.
"""
import json, os, sys, time, re
from datetime import datetime, timedelta

try:
    import requests
except ImportError:
    print("ERROR: requires requests")
    sys.exit(1)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
GRAPH_PATH = os.path.join(SCRIPT_DIR, 'supply_chain_graph.json')
OUTPUT_PATH = os.path.join(SCRIPT_DIR, '..', 'data', 'sec_filings.json')
CIK_CACHE_PATH = os.path.join(SCRIPT_DIR, '..', 'data', 'cik_cache.json')

HEADERS = {
    'User-Agent': 'StockIQ Research bot@stockiq.tw',
    'Accept': 'application/json'
}

# SEC EDGAR rate limit: 10 req/s, we use 0.15s delay
RATE_LIMIT_DELAY = 0.15

def load_graph():
    with open(GRAPH_PATH) as f:
        return json.load(f)

def load_cik_cache():
    if os.path.exists(CIK_CACHE_PATH):
        try:
            with open(CIK_CACHE_PATH) as f:
                return json.load(f)
        except:
            pass
    return {}

def save_cik_cache(cache):
    os.makedirs(os.path.dirname(CIK_CACHE_PATH), exist_ok=True)
    with open(CIK_CACHE_PATH, 'w') as f:
        json.dump(cache, f, indent=2)

def get_cik(ticker, cache):
    """Get CIK number for a ticker from SEC EDGAR."""
    # Skip non-US tickers
    if '.TW' in ticker or ticker.startswith('^'):
        return None
    
    if ticker in cache:
        return cache[ticker]
    
    try:
        # Use SEC company tickers JSON
        url = 'https://www.sec.gov/files/company_tickers.json'
        resp = requests.get(url, headers=HEADERS, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            for key, company in data.items():
                t = company.get('ticker', '').upper()
                cik = str(company.get('cik_str', ''))
                if t == ticker.upper():
                    cache[ticker] = cik
                    return cik
        time.sleep(RATE_LIMIT_DELAY)
    except Exception as e:
        print(f"  CIK lookup error for {ticker}: {e}")
    
    cache[ticker] = None
    return None

def get_recent_filings(cik, filing_type='4', days=7):
    """Get recent filings for a CIK."""
    if not cik:
        return []
    
    try:
        # Pad CIK to 10 digits
        cik_padded = cik.zfill(10)
        url = f'https://data.sec.gov/submissions/CIK{cik_padded}.json'
        
        resp = requests.get(url, headers=HEADERS, timeout=10)
        time.sleep(RATE_LIMIT_DELAY)
        
        if resp.status_code != 200:
            return []
        
        data = resp.json()
        recent = data.get('filings', {}).get('recent', {})
        
        forms = recent.get('form', [])
        dates = recent.get('filingDate', [])
        descriptions = recent.get('primaryDocDescription', [])
        accessions = recent.get('accessionNumber', [])
        
        cutoff = (datetime.utcnow() - timedelta(days=days)).strftime('%Y-%m-%d')
        
        filings = []
        for i in range(min(len(forms), len(dates))):
            if dates[i] >= cutoff:
                form = forms[i]
                if filing_type == 'all' or form == filing_type or form.startswith(filing_type):
                    filings.append({
                        'form': form,
                        'date': dates[i],
                        'description': descriptions[i] if i < len(descriptions) else '',
                        'accession': accessions[i] if i < len(accessions) else '',
                        'url': f'https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type={form}&dateb=&owner=include&count=10'
                    })
        
        return filings
        
    except Exception as e:
        print(f"  Filing fetch error for CIK {cik}: {e}")
        return []

def analyze_form4(filings, ticker, company_name):
    """Analyze Form 4 insider trading filings."""
    if not filings:
        return None
    
    count = len(filings)
    recent_dates = [f['date'] for f in filings]
    
    result = {
        'ticker': ticker,
        'company': company_name,
        'form4_count_7d': count,
        'dates': recent_dates,
        'severity': 'low'
    }
    
    # Multiple Form 4s in short period = interesting
    if count >= 5:
        result['severity'] = 'high'
        result['signal_zh'] = f'🔴 {ticker} 7天內 {count} 筆 insider 交易 — 高管密集買賣'
    elif count >= 3:
        result['severity'] = 'medium'
        result['signal_zh'] = f'🟡 {ticker} 7天內 {count} 筆 insider 交易'
    else:
        result['signal_zh'] = f'{ticker} {count} 筆 insider 交易'
    
    return result

def analyze_8k(filings, ticker, company_name):
    """Analyze 8-K material event filings."""
    if not filings:
        return None
    
    results = []
    for f in filings:
        desc = f.get('description', '').lower()
        
        # Classify 8-K by content
        severity = 'medium'
        category = 'other'
        
        if any(w in desc for w in ['ceo', 'cfo', 'officer', 'director', 'departure', 'appointment']):
            category = 'management_change'
            severity = 'high'
        elif any(w in desc for w in ['merger', 'acquisition', 'agreement', 'definitive']):
            category = 'ma'
            severity = 'high'
        elif any(w in desc for w in ['credit', 'loan', 'facility', 'amendment', 'covenant']):
            category = 'credit'
            severity = 'high'
        elif any(w in desc for w in ['result', 'financial', 'earnings', 'revenue']):
            category = 'earnings'
            severity = 'medium'
        elif any(w in desc for w in ['offering', 'securities', 'registration']):
            category = 'offering'
            severity = 'medium'
        
        results.append({
            'ticker': ticker,
            'company': company_name,
            'date': f['date'],
            'form': f['form'],
            'description': f.get('description', 'N/A'),
            'category': category,
            'severity': severity,
            'url': f.get('url', '')
        })
    
    return results

def main():
    print(f"=== SEC EDGAR Monitor ===")
    print(f"Time: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}")
    
    graph = load_graph()
    cik_cache = load_cik_cache()
    
    # Get US-listed tickers only
    us_tickers = []
    for ticker, info in graph['companies'].items():
        if '.TW' not in ticker and not ticker.startswith('^') and info.get('cap_tier') != 'etf':
            us_tickers.append((ticker, info.get('name', ticker)))
    
    print(f"Monitoring {len(us_tickers)} US-listed companies...")
    
    # First pass: resolve CIKs
    print("\nResolving CIKs...")
    ciks = {}
    for ticker, name in us_tickers:
        cik = get_cik(ticker, cik_cache)
        if cik:
            ciks[ticker] = cik
    
    save_cik_cache(cik_cache)
    print(f"  Resolved {len(ciks)} CIKs")
    
    # Second pass: check filings
    all_form4 = []
    all_8k = []
    
    print("\nScanning filings (last 7 days)...")
    for ticker, name in us_tickers:
        cik = ciks.get(ticker)
        if not cik:
            continue
        
        print(f"  [{ticker}]...", end=' ', flush=True)
        
        # Get Form 4s
        form4s = get_recent_filings(cik, '4', days=7)
        if form4s:
            analysis = analyze_form4(form4s, ticker, name)
            if analysis:
                all_form4.append(analysis)
                if analysis['severity'] in ('high', 'medium'):
                    print(f"Form4:{len(form4s)}", end=' ')
        
        # Get 8-Ks
        eightks = get_recent_filings(cik, '8-K', days=7)
        if eightks:
            analyses = analyze_8k(eightks, ticker, name)
            if analyses:
                all_8k.extend(analyses)
                high_8k = [a for a in analyses if a['severity'] == 'high']
                if high_8k:
                    print(f"8-K:{len(eightks)}(🔴{len(high_8k)})", end=' ')
                else:
                    print(f"8-K:{len(eightks)}", end=' ')
        
        print()
        time.sleep(RATE_LIMIT_DELAY)
    
    # Sort by severity
    all_form4.sort(key=lambda x: {'high': 0, 'medium': 1, 'low': 2}.get(x['severity'], 3))
    all_8k.sort(key=lambda x: {'high': 0, 'medium': 1, 'low': 2}.get(x['severity'], 3))
    
    # Compile output
    output = {
        'generated_at': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        'scan_period_days': 7,
        'companies_scanned': len(ciks),
        'form4': {
            'total': len(all_form4),
            'high_severity': sum(1 for f in all_form4 if f['severity'] == 'high'),
            'filings': all_form4
        },
        'form8k': {
            'total': len(all_8k),
            'high_severity': sum(1 for f in all_8k if f['severity'] == 'high'),
            'categories': {},
            'filings': all_8k
        }
    }
    
    # Categorize 8-Ks
    for f in all_8k:
        cat = f.get('category', 'other')
        output['form8k']['categories'][cat] = output['form8k']['categories'].get(cat, 0) + 1
    
    # Save
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    with open(OUTPUT_PATH, 'w') as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    
    # Print summary
    print(f"\n=== Results ===")
    print(f"Form 4 insider trading: {len(all_form4)} companies with filings")
    if all_form4:
        for f in all_form4[:5]:
            emoji = '🔴' if f['severity'] == 'high' else '🟡' if f['severity'] == 'medium' else '⚪'
            print(f"  {emoji} {f['signal_zh']}")
    
    print(f"\n8-K material events: {len(all_8k)} filings")
    if all_8k:
        for f in all_8k[:5]:
            emoji = '🔴' if f['severity'] == 'high' else '🟡'
            print(f"  {emoji} {f['ticker']} ({f['date']}) — {f['category']}: {f['description'][:60]}")
    
    print(f"\nSaved to: {OUTPUT_PATH}")

if __name__ == '__main__':
    main()
