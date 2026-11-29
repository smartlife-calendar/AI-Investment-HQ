#!/usr/bin/env python3
"""
sec_analyzer.py - Extract structured financial data from SEC EDGAR XBRL API

This is the answer to "標題殺人" — don't rely on headlines, go to the SOURCE.
SEC XBRL gives us raw, structured, machine-readable financial data for FREE.

Flow:
1. Pull XBRL data for a company (all key metrics)
2. Calculate derived metrics (leverage, liquidity, burn rate)
3. Generate risk flags
4. Store as facts in factdb.json with time dimension
5. Compare against historical baselines

Key insight: 80% of what buy-side analysts know comes from these same public filings.
The remaining 20% is market color (CDS prices, insider chatter, deal flow).
We can get the 80% for free, then fill the 20% gap from news cross-referencing.
"""
import json, os, time
from datetime import datetime

try:
    import requests
except ImportError:
    pass

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, '..', 'data')
FACTDB_PATH = os.path.join(DATA_DIR, 'factdb.json')

HEADERS = {'User-Agent': 'StockIQ Research bot@stockiq.tw'}

# Companies to analyze (CIK → ticker mapping)
ANALYZE_TARGETS = {
    '0001769628': {'ticker': 'CRWV', 'name': 'CoreWeave'},
    '0001045810': {'ticker': 'NVDA', 'name': 'NVIDIA'},
    '0001318605': {'ticker': 'TSM', 'name': 'TSMC (ADR)'},
    '0000320193': {'ticker': 'AAPL', 'name': 'Apple'},
    '0000789019': {'ticker': 'MSFT', 'name': 'Microsoft'},
    '0001326801': {'ticker': 'META', 'name': 'Meta'},
    '0001652044': {'ticker': 'GOOG', 'name': 'Alphabet'},
    '0001018724': {'ticker': 'AMZN', 'name': 'Amazon'},
    '0001375365': {'ticker': 'SMCI', 'name': 'Super Micro'},
    '0001559720': {'ticker': 'AVGO', 'name': 'Broadcom'},
    '0001413329': {'ticker': 'MRVL', 'name': 'Marvell'},
    '0001571996': {'ticker': 'DELL', 'name': 'Dell'},
    '0000002488': {'ticker': 'AMD', 'name': 'AMD'},
    '0001341439': {'ticker': 'ORCL', 'name': 'Oracle'},
}

# XBRL concepts to pull
XBRL_CONCEPTS = {
    # Balance Sheet
    'Assets': '總資產',
    'Liabilities': '總負債',
    'StockholdersEquity': '股東權益',
    'StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest': '含少數股東權益',
    'AssetsCurrent': '流動資產',
    'LiabilitiesCurrent': '流動負債',
    'CashAndCashEquivalentsAtCarryingValue': '現金',
    'RestrictedCashAndCashEquivalents': '受限現金',
    'Goodwill': '商譽',
    'IntangibleAssetsNetExcludingGoodwill': '無形資產',
    'LongTermDebt': '長期債務',
    'DebtCurrent': '短期債務',
    
    # Income Statement
    'RevenueFromContractWithCustomerExcludingAssessedTax': '營收',
    'Revenues': '營收(alt)',
    'NetIncomeLoss': '淨利',
    'InterestExpense': '利息支出',
    'OperatingIncomeLoss': '營業利益',
    
    # Cash Flow
    'NetCashProvidedByUsedInOperatingActivities': '營業現金流',
    'NetCashProvidedByUsedInInvestingActivities': '投資現金流',
    'NetCashProvidedByUsedInFinancingActivities': '融資現金流',
    'PaymentsToAcquirePropertyPlantAndEquipment': '資本支出',
    
    # Shares
    'CommonStockSharesOutstanding': '流通股數',
    'WeightedAverageNumberOfShareOutstandingBasicAndDiluted': '加權平均股數',
}


def fetch_xbrl(cik, concept):
    """Fetch a single XBRL concept for a company."""
    url = f'https://data.sec.gov/api/xbrl/companyconcept/CIK{cik}/us-gaap/{concept}.json'
    try:
        resp = requests.get(url, headers=HEADERS, timeout=10)
        if resp.status_code != 200:
            return None
        data = resp.json()
        units = data.get('units', {})
        # Try USD first, then shares, then pure
        for unit_type in ['USD', 'shares', 'pure']:
            if unit_type in units:
                entries = units[unit_type]
                if entries:
                    return entries
        return None
    except Exception:
        return None


def analyze_company(cik, info):
    """Full analysis of one company from XBRL data."""
    ticker = info['ticker']
    name = info['name']
    
    print(f"\n{'─'*50}")
    print(f"📋 {name} ({ticker}) — CIK {cik}")
    print(f"{'─'*50}")
    
    data = {}
    for concept, label in XBRL_CONCEPTS.items():
        entries = fetch_xbrl(cik, concept)
        if entries:
            # Get latest quarterly data
            latest = entries[-1]
            data[concept] = {
                'value': latest.get('val', 0),
                'date': latest.get('end', ''),
                'form': latest.get('form', ''),
            }
            # Also get historical for trend
            quarterly = [e for e in entries if e.get('form') in ('10-Q', '10-K')]
            data[f'{concept}_history'] = quarterly[-8:] if quarterly else []
        time.sleep(0.12)  # SEC rate limit: 10 req/s
    
    if not data:
        print("  ⚠️ No XBRL data available")
        return None
    
    # Calculate derived metrics
    metrics = {}
    
    # Basic
    assets = data.get('Assets', {}).get('value', 0)
    liabilities = data.get('Liabilities', {}).get('value', 0)
    equity = data.get('StockholdersEquity', {}).get('value') or \
             data.get('StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest', {}).get('value', 0)
    cash = data.get('CashAndCashEquivalentsAtCarryingValue', {}).get('value', 0)
    restricted = data.get('RestrictedCashAndCashEquivalents', {}).get('value', 0)
    goodwill = data.get('Goodwill', {}).get('value', 0)
    intangibles = data.get('IntangibleAssetsNetExcludingGoodwill', {}).get('value', 0)
    current_assets = data.get('AssetsCurrent', {}).get('value', 0)
    current_liabilities = data.get('LiabilitiesCurrent', {}).get('value', 0)
    revenue = data.get('RevenueFromContractWithCustomerExcludingAssessedTax', {}).get('value') or \
              data.get('Revenues', {}).get('value', 0)
    net_income = data.get('NetIncomeLoss', {}).get('value', 0)
    interest = data.get('InterestExpense', {}).get('value', 0)
    op_cashflow = data.get('NetCashProvidedByUsedInOperatingActivities', {}).get('value', 0)
    capex = data.get('PaymentsToAcquirePropertyPlantAndEquipment', {}).get('value', 0)
    
    latest_date = data.get('Assets', {}).get('date', '?')
    
    # Tangible equity
    tangible_equity = equity - goodwill - intangibles
    
    # Leverage
    if tangible_equity > 0:
        leverage = assets / tangible_equity
    elif equity > 0:
        leverage = assets / equity
    else:
        leverage = float('inf')
    
    # Liquidity ratio
    liquidity = current_assets / current_liabilities if current_liabilities > 0 else 0
    
    # Free cash
    free_cash = cash - restricted
    
    # Interest coverage
    op_income = data.get('OperatingIncomeLoss', {}).get('value', 0)
    interest_coverage = op_income / interest if interest > 0 else float('inf')
    
    # Free cash flow
    fcf = op_cashflow - capex
    
    metrics = {
        'date': latest_date,
        'assets': assets,
        'liabilities': liabilities,
        'equity': equity,
        'tangible_equity': tangible_equity,
        'cash': cash,
        'restricted_cash': restricted,
        'free_cash': free_cash,
        'leverage': leverage,
        'liquidity_ratio': liquidity,
        'revenue': revenue,
        'net_income': net_income,
        'interest_expense': interest,
        'interest_coverage': interest_coverage,
        'fcf': fcf,
        'goodwill': goodwill,
        'intangibles': intangibles,
    }
    
    # Print summary
    print(f"  Date: {latest_date}")
    if assets > 0:
        print(f"  Assets: ${assets/1e9:.1f}B | Liabilities: ${liabilities/1e9:.1f}B | Equity: ${equity/1e9:.1f}B")
        print(f"  Cash: ${cash/1e9:.1f}B (restricted: ${restricted/1e9:.1f}B, free: ${free_cash/1e9:.1f}B)")
        if leverage != float('inf') and leverage > 0:
            print(f"  Leverage: {leverage:.1f}x (tangible equity: ${tangible_equity/1e9:.1f}B)")
        if liquidity > 0:
            print(f"  Liquidity: {liquidity:.2f}x (current: ${current_assets/1e9:.1f}B / ${current_liabilities/1e9:.1f}B)")
        if revenue > 0:
            print(f"  Revenue: ${revenue/1e9:.1f}B | Net Income: ${net_income/1e9:.1f}B")
        if interest > 0:
            print(f"  Interest: ${interest/1e9:.1f}B | Coverage: {interest_coverage:.1f}x")
        if fcf != 0:
            print(f"  FCF: ${fcf/1e9:.1f}B")
    
    # Generate risk flags
    flags = []
    
    if leverage > 20:
        flags.append(('🔴', f'極高槓桿 {leverage:.0f}x（危險區）'))
    elif leverage > 10:
        flags.append(('🟡', f'高槓桿 {leverage:.0f}x'))
    
    if 0 < liquidity < 0.5:
        flags.append(('🔴', f'流動性危機：流動比率 {liquidity:.2f}x（<0.5x）'))
    elif 0 < liquidity < 1.0:
        flags.append(('🟡', f'流動性偏低：流動比率 {liquidity:.2f}x'))
    
    if interest_coverage < 1 and interest > 0:
        flags.append(('🔴', f'利息覆蓋不足 {interest_coverage:.1f}x（營業利益付不起利息）'))
    elif interest_coverage < 2 and interest > 0:
        flags.append(('🟡', f'利息覆蓋偏低 {interest_coverage:.1f}x'))
    
    if fcf < 0 and abs(fcf) > cash:
        flags.append(('🔴', f'現金燒盡風險：FCF ${fcf/1e9:.1f}B vs Cash ${cash/1e9:.1f}B'))
    elif fcf < 0:
        quarters_left = cash / abs(fcf) if fcf != 0 else float('inf')
        flags.append(('🟡', f'現金流為負：每季燒 ${abs(fcf)/1e9:.1f}B，現金撐 {quarters_left:.1f} 季'))
    
    if goodwill / assets > 0.3 if assets > 0 else False:
        flags.append(('🟡', f'商譽佔總資產 {goodwill/assets*100:.0f}%（減值風險）'))
    
    if flags:
        print(f"\n  ⚠️ 風險標記:")
        for emoji, msg in flags:
            print(f"    {emoji} {msg}")
    else:
        print(f"\n  ✅ 無重大風險標記")
    
    # Asset growth trend
    asset_history = data.get('Assets_history', [])
    if len(asset_history) >= 2:
        growth_entries = []
        for i in range(1, len(asset_history)):
            prev_val = asset_history[i-1].get('val', 0)
            curr_val = asset_history[i].get('val', 0)
            if prev_val > 0:
                growth = (curr_val / prev_val - 1) * 100
                growth_entries.append((asset_history[i].get('end', ''), growth))
        
        if growth_entries:
            print(f"\n  📈 資產增長趨勢:")
            for date, g in growth_entries[-4:]:
                emoji = '🔺' if g > 20 else '▲' if g > 0 else '▼'
                print(f"    {emoji} {date}: {g:+.1f}%")
    
    return {'ticker': ticker, 'metrics': metrics, 'flags': flags, 'raw': data}


def run_analysis(targets=None):
    """Analyze specified companies or all defaults."""
    if targets is None:
        # Default: high-risk + key positions
        targets = ['0001769628', '0001341439', '0001375365']  # CRWV, ORCL, SMCI
    
    print(f"{'='*60}")
    print(f"📊 SEC XBRL 財務深度分析")
    print(f"{'='*60}")
    print(f"Time: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}")
    print(f"Source: SEC EDGAR XBRL API (免費、公開、結構化)")
    
    results = {}
    for cik in targets:
        if cik in ANALYZE_TARGETS:
            result = analyze_company(cik, ANALYZE_TARGETS[cik])
            if result:
                results[result['ticker']] = result
    
    # Save results
    output_path = os.path.join(DATA_DIR, 'sec_analysis.json')
    
    # Convert to serializable
    serializable = {}
    for ticker, result in results.items():
        serializable[ticker] = {
            'metrics': {k: v for k, v in result['metrics'].items() 
                       if not isinstance(v, float) or v != float('inf')},
            'flags': [(e, m) for e, m in result['flags']],
            'analyzed_at': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        }
    
    with open(output_path, 'w') as f:
        json.dump(serializable, f, indent=2, ensure_ascii=False, default=str)
    
    print(f"\n\n{'='*60}")
    print(f"💾 結果儲存至 {output_path}")
    
    return results


if __name__ == '__main__':
    run_analysis()
