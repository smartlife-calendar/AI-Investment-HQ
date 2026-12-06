#!/usr/bin/env python3
"""
supply_demand_tracker.py - Universal SEC XBRL Supply/Demand Proxy Tracker
v2: Continuous scoring + contradiction detection + historical archive

Pulls quarterly financial data and computes supply-demand health signals.
Works for any company with SEC filings. Adapts metrics based on data availability.

Output:
  - data/supply_demand_tracker.json        (latest snapshot)
  - data/supply_demand_history/YYYY-MM-DD.json  (archived for trend)
  - Console: sector dashboard with scores, contradictions, verdicts

Usage:
  python3 supply_demand_tracker.py                    # Track all configured sectors
  python3 supply_demand_tracker.py --sector memory    # Specific sector
  python3 supply_demand_tracker.py --tickers MU,SNDK  # Specific tickers
  python3 supply_demand_tracker.py --history           # Show score trend
"""
import json, os, sys, time, argparse, math
from datetime import datetime

try:
    import requests
except ImportError:
    print("ERROR: requests not installed")
    sys.exit(1)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, '..', 'data')
HISTORY_DIR = os.path.join(DATA_DIR, 'supply_demand_history')

SEC_HEADERS = {'User-Agent': 'StockIQ Research smartlifecalendar@gmail.com'}
SEC_DELAY = 0.3

# ============================================================
# CIK Registry
# ============================================================
CIKS = {
    # Memory / Storage
    'MU': '0000723125', 'SNDK': '0002023554', 'WDC': '0000106040',
    # Semiconductor
    'NVDA': '0001045810', 'AMD': '0000002488', 'INTC': '0000050863',
    'AVGO': '0001730168', 'QCOM': '0000804328', 'MRVL': '0001413329',
    'TSM': '0001046179', 'ARM': '0001973239',  # TSM CIK was Tesla, fixed to TSMC
    # Semicon Equipment
    'ASML': '0000937966', 'AMAT': '0000006951', 'LRCX': '0000707549',
    # Cloud / AI Infra
    'MSFT': '0000789019', 'GOOG': '0001652044', 'META': '0001326801',
    'AMZN': '0001018724', 'AAPL': '0000320193',
    # AI / Software
    'CRWV': '0001844971', 'PLTR': '0001645590',
    # Server / Hardware
    'DELL': '0001571996', 'SMCI': '0001375365',
    # Energy / Nuclear
    'CEG': '0001868275', 'VST': '0001692819',
}

# ============================================================
# Sector Definitions
# ============================================================
SECTORS = {
    # ── AI 供應鏈（按終端用途分） ──
    'ai_compute': {
        'name': 'AI 運算',
        'supply_tickers': ['NVDA', 'AMD', 'AVGO'],  # AVGO = Google TPU ASIC design partner
        'demand_tickers': ['MSFT', 'GOOG', 'META', 'AMZN'],
        'description': 'GPU + Custom ASIC（NVDA/AMD=GPU, AVGO=CSP自研晶片設計夥伴/Google TPU）',
    },
    'ai_networking': {
        'name': 'AI 網通',
        'supply_tickers': ['AVGO', 'MRVL'],
        'demand_tickers': ['MSFT', 'GOOG', 'META', 'AMZN'],
        'description': '資料中心網路交換器/光通訊/Custom ASIC',
    },
    'ai_server': {
        'name': 'AI 伺服器',
        'supply_tickers': ['DELL', 'SMCI'],
        'demand_tickers': ['MSFT', 'GOOG', 'META', 'AMZN'],
        'description': 'AI 整機組裝/散熱/電源/機櫃',
    },
    'memory': {
        'name': '記憶體/存儲',
        'supply_tickers': ['MU', 'SNDK'],
        'demand_tickers': ['MSFT', 'GOOG', 'META', 'AMZN'],
        'description': 'NAND/DRAM/HBM（不含WDC，拆分後WDC=HDD, SNDK=NAND）',
    },
    # ── 上游 ──
    'semicon_equip': {
        'name': '半導體設備',
        'supply_tickers': ['ASML', 'AMAT', 'LRCX'],
        'demand_tickers': ['MU', 'SNDK', 'INTC', 'TSM'],
        'description': '光刻機/蝕刻/沉積 — 擴產的前置指標',
    },
    # ── 非AI 半導體 ──
    'mobile_consumer': {
        'name': '手機/消費',
        'supply_tickers': ['QCOM'],
        'demand_tickers': ['AAPL'],
        'description': '手機SoC/RF/WiFi — 消費電子週期',
    },
    'traditional_compute': {
        'name': '傳統運算',
        'supply_tickers': ['INTC', 'AMD'],
        'demand_tickers': ['DELL'],
        'description': 'x86 CPU/伺服器/PC — 成熟市場（AMD含GPU營收）',
    },
}

# ============================================================
# Revenue field resolution (companies use different field names)
# ============================================================
REVENUE_FIELDS = [
    'RevenueFromContractWithCustomerExcludingAssessedTax',
    'Revenues',
    'SalesRevenueNet',
    'RevenueFromContractWithCustomerIncludingAssessedTax',
]

COGS_FIELDS = [
    'CostOfGoodsAndServicesSold',
    'CostOfRevenue',
    'CostOfGoodsSold',
]

CAPEX_FIELDS = [
    'PaymentsToAcquirePropertyPlantAndEquipment',
    'PaymentsForCapitalImprovements',
]


# ============================================================
# Continuous scoring functions (0-100 scale)
# ============================================================

def score_gm(gm_latest, gm_trend):
    """
    GM scoring: combines absolute level + trend direction.
    Score 0-100: 50=neutral, >50=seller's market, <50=buyer's market
    
    Absolute: >70% = very strong pricing (semiconductor/software)
              40-70% = healthy
              <40% = commodity / competition
    Trend:    >+10pp = rapidly gaining pricing power
              -10pp = rapidly losing
    """
    if gm_latest is None:
        return None
    
    # Absolute component (0-50 scale, mapped to 25-75)
    abs_score = min(max((gm_latest - 20) / 60 * 50, 0), 50)  # 20%→0, 80%→50
    
    # Trend component (-25 to +25)
    trend_score = 0
    if gm_trend is not None:
        trend_score = min(max(gm_trend / 20 * 25, -25), 25)  # ±20pp → ±25
    
    return round(min(max(abs_score + trend_score, 0), 100), 1)


def score_dio(dio_latest, dio_trend, sector='default'):
    """
    DIO scoring: INVERTED — high DIO = oversupply = low score.
    Score 0-100: >50=supply tight (low inventory), <50=oversupply
    
    Semiconductor norms: 80-130 days normal
    General norms: 30-60 days normal
    """
    if dio_latest is None:
        return None
    
    # Sector-specific norms
    if sector in ('memory', 'semiconductor', 'semicon_equip'):
        normal = 110  # semiconductor: higher DIO is normal
        range_half = 60  # ±60 days from normal
    else:
        normal = 45
        range_half = 30
    
    # Absolute: how far from normal (inverted — lower DIO = higher score)
    deviation = dio_latest - normal
    abs_score = 50 - (deviation / range_half * 25)  # At normal=50, ±range→25/75
    
    # Trend component: DIO increasing = bad (-), decreasing = good (+)
    trend_score = 0
    if dio_trend is not None:
        trend_score = min(max(-dio_trend / 40 * 25, -25), 25)  # +40d → -25, -40d → +25
    
    return round(min(max(abs_score + trend_score, 0), 100), 1)


def score_rpo(rpo_rev_ratio, rpo_growth=None):
    """
    RPO/Rev scoring: order backlog depth.
    Score 0-100: >50=orders piling up (demand > supply), <50=normal/declining
    
    >8x = extreme backlog
    4-8x = strong backlog
    1-4x = healthy
    <1x = no backlog
    """
    if rpo_rev_ratio is None:
        return None
    
    # Log scale to handle extreme values (8x vs 80x)
    if rpo_rev_ratio <= 0:
        base = 10
    else:
        base = min(10 + math.log2(max(rpo_rev_ratio, 0.1) + 1) * 15, 85)
    
    # Growth bonus
    growth_bonus = 0
    if rpo_growth is not None:
        growth_bonus = min(max(rpo_growth / 100 * 15, -15), 15)
    
    return round(min(max(base + growth_bonus, 0), 100), 1)


def score_revenue_growth(rev_qoq):
    """
    Revenue QoQ scoring.
    Score 0-100: >50=growing, <50=declining
    
    >+50% = explosive
    +10-50% = strong growth
    0-10% = moderate
    <0% = declining
    """
    if rev_qoq is None:
        return None
    
    score = 50 + min(max(rev_qoq / 2, -40), 40)  # ±80% QoQ → 10-90
    return round(min(max(score, 0), 100), 1)


def score_capex_growth(capex_growth):
    """
    CapEx growth scoring (demand-side: are buyers investing?).
    Score 0-100: >50=expanding, <50=contracting
    """
    if capex_growth is None:
        return None
    
    score = 50 + min(max(capex_growth / 3, -40), 40)  # ±120% → 10-90
    return round(min(max(score, 0), 100), 1)


def score_dso(dso):
    """
    DSO scoring: collection health (INVERTED — high DSO = risk).
    Score 0-100: >50=healthy collection, <50=slow collection
    
    <30 days = excellent
    30-60 = normal
    60-90 = slow
    >90 = risky
    """
    if dso is None:
        return None
    
    score = max(100 - dso * (50 / 60), 0)  # 0d→100, 60d→50, 120d→0
    return round(min(max(score, 0), 100), 1)


def score_financial_health(cash, debt):
    """
    Cash/Debt scoring: balance sheet strength.
    Score 0-100: >50=strong, <50=leveraged
    """
    if cash is None:
        return 50  # neutral if unknown
    
    if debt is None or debt == 0:
        return min(80 + (cash / 1e10 * 5) if cash else 50, 100)  # no debt = great
    
    ratio = cash / debt
    if ratio > 3:
        return 90
    elif ratio > 1:
        return 60 + (ratio - 1) * 15
    else:
        return max(20 + ratio * 40, 0)
    

# ============================================================
# Contradiction detection
# ============================================================

def detect_contradictions(signals, ticker):
    """Find contradictory signals that deserve attention."""
    contradictions = []
    
    gm_trend = signals.get('gm_trend', 0)
    dio_trend = signals.get('dio_trend', 0)
    rpo_ratio = signals.get('rpo_rev_ratio')
    rev_qoq = signals.get('rev_growth_qoq')
    dso = signals.get('dso')
    dio = signals.get('dio_latest')
    gm = signals.get('gm_latest')
    
    # 1. RPO high + DIO increasing = "orders piling but inventory too"
    if rpo_ratio and rpo_ratio > 4 and dio_trend and dio_trend > 15:
        contradictions.append({
            'type': 'RPO↑_DIO↑',
            'severity': 'high',
            'title': f'{ticker}: 訂單積壓深 (RPO {rpo_ratio}x) 但庫存也在增加 (DIO +{int(dio_trend)}天)',
            'interpretation': '可能在備料等高端產品（正面），也可能消費端賣不動（負面）。需觀察 GM 是否維持。',
            'watch': 'GM 下季是否下滑 → 若 GM 維持/上升 = 備料策略；GM 下降 = 滯銷',
        })
    
    # 2. GM increasing + Revenue declining = "selling less but at higher margin"
    if gm_trend and gm_trend > 5 and rev_qoq is not None and rev_qoq < -5:
        contradictions.append({
            'type': 'GM↑_Rev↓',
            'severity': 'medium',
            'title': f'{ticker}: 毛利率上升 (+{gm_trend}pp) 但營收下滑 ({rev_qoq}%)',
            'interpretation': '可能在砍低毛利產品線（健康瘦身），也可能需求萎縮只剩高端客戶。',
            'watch': 'RPO 和 Revenue 趨勢 → 若 RPO 穩定 = 策略性調整；RPO 下降 = 需求問題',
        })
    
    # 3. Revenue booming + DSO spiking = "selling a lot but not collecting"
    if rev_qoq is not None and rev_qoq > 20 and dso is not None and dso > 70:
        contradictions.append({
            'type': 'Rev↑_DSO↑',
            'severity': 'medium',
            'title': f'{ticker}: 營收爆發 (QoQ +{rev_qoq}%) 但收款天數偏長 (DSO {int(dso)}天)',
            'interpretation': '快速成長期常見（新客戶、大單分期）。但需確認不是品質問題（客戶不付款）。',
            'watch': 'AR/Revenue 比率趨勢 → 若穩定 = 正常；持續惡化 = 收款風險',
        })
    
    # 4. DIO very high + GM very high = "expensive inventory sitting"
    if dio and dio > 140 and gm and gm > 70:
        contradictions.append({
            'type': 'DIO_high_GM_high',
            'severity': 'medium',
            'title': f'{ticker}: 庫存天數極高 ({int(dio)}天) 但毛利率也極高 ({gm}%)',
            'interpretation': '高端產品庫存週期本來較長（正常），或是正在囤積原料等漲價。',
            'watch': '下季 DIO 是否開始下降 → 若下降 = 庫存消化中；繼續上升 = 風險',
        })
    
    # 5. CapEx declining + RPO increasing = "not investing but orders coming"
    capex_g = signals.get('capex_growth')
    if capex_g is not None and capex_g < -10 and rpo_ratio and rpo_ratio > 2:
        contradictions.append({
            'type': 'CapEx↓_RPO↑',
            'severity': 'high',
            'title': f'{ticker}: 資本支出縮減 ({capex_g}%) 但訂單仍在積壓 (RPO {rpo_ratio}x)',
            'interpretation': '可能是產能已到極限不需新投資，也可能是財務困難無法擴產。',
            'watch': 'Cash/Debt 比率 + 下季 CapEx → 若現金充裕 = 策略性；現金緊張 = 風險',
        })
    
    return contradictions


# ============================================================
# Data fetching (unchanged from v1)
# ============================================================

def fetch_company_data(ticker):
    """Fetch all relevant financial data for a company from SEC EDGAR."""
    cik = CIKS.get(ticker)
    if not cik:
        return None
    
    url = f'https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json'
    try:
        resp = requests.get(url, headers=SEC_HEADERS, timeout=15)
        time.sleep(SEC_DELAY)
        if resp.status_code != 200:
            return None
        
        data = resp.json()
        usgaap = data.get('facts', {}).get('us-gaap', {})
        # Fallback to ifrs-full for non-US companies (TSM, etc.)
        if not usgaap:
            usgaap = data.get('facts', {}).get('ifrs-full', {})
        
        result = {'ticker': ticker, 'cik': cik, 'name': data.get('entityName', ticker)}
        
        def get_recent(field_names, n=8):
            for field in field_names:
                field_data = usgaap.get(field, {}).get('units', {})
                # Try USD first, then EUR (for ASML etc), then any
                for currency in ['USD', 'EUR']:
                    entries = field_data.get(currency, [])
                    filtered = [d for d in entries if d.get('form') in ('10-Q', '10-K', '20-F') and d.get('end', '') > '2024']
                    if filtered:
                        filtered.sort(key=lambda x: x.get('end', ''), reverse=True)
                        return filtered[:n]
            return []
        
        def get_quarterly(entries):
            quarterly = []
            for e in entries:
                start = e.get('start', '')
                end = e.get('end', '')
                if start:
                    try:
                        s = datetime.strptime(start, '%Y-%m-%d')
                        en = datetime.strptime(end, '%Y-%m-%d')
                        days = (en - s).days
                        if 60 < days < 200:
                            e['_days'] = days
                            quarterly.append(e)
                    except:
                        pass
            return quarterly
        
        result['revenue'] = get_quarterly(get_recent(REVENUE_FIELDS))
        result['cogs'] = get_quarterly(get_recent(COGS_FIELDS))
        result['gross_profit'] = get_quarterly(get_recent(['GrossProfit']))
        result['inventory'] = get_recent(['InventoryNet', 'Inventories'])
        result['rpo'] = get_recent(['RevenueRemainingPerformanceObligation'])
        result['capex'] = get_quarterly(get_recent(CAPEX_FIELDS))
        result['cash'] = get_recent(['CashAndCashEquivalentsAtCarryingValue'])
        result['debt'] = get_recent(['LongTermDebt', 'LongTermDebtNoncurrent'])
        result['ar'] = get_recent(['AccountsReceivableNetCurrent'])
        result['equity'] = get_recent(['StockholdersEquity'])
        result['operating_income'] = get_quarterly(get_recent(['OperatingIncomeLoss']))
        result['rnd'] = get_quarterly(get_recent(['ResearchAndDevelopmentExpense']))
        
        return result
        
    except Exception as e:
        print(f"  ❌ {ticker}: {e}")
        return None


# ============================================================
# Compute raw signals (unchanged)
# ============================================================

def compute_signals(company_data):
    """Compute supply-demand health signals from raw data."""
    signals = {}
    d = company_data
    
    # 1. Gross Margin
    if d['revenue'] and d['gross_profit']:
        gm_history = []
        for r in d['revenue'][:6]:
            for g in d['gross_profit']:
                if g['end'] == r['end'] and g.get('start') == r.get('start'):
                    gm = (g['val'] / r['val'] * 100) if r['val'] else 0
                    gm_history.append({'end': r['end'], 'gm': round(gm, 1), 'rev': r['val']})
                    break
        if gm_history:
            signals['gm_latest'] = gm_history[0]['gm']
            if len(gm_history) >= 2:
                signals['gm_trend'] = round(gm_history[0]['gm'] - gm_history[-1]['gm'], 1)
            signals['gm_history'] = gm_history
    
    # 2. DIO
    if d['inventory'] and d['cogs']:
        dio_history = []
        for inv in d['inventory'][:6]:
            for c in d['cogs']:
                if c['end'] == inv['end'] and c.get('_days'):
                    ann_cogs = c['val'] * (365 / c['_days'])
                    dio = (inv['val'] / ann_cogs) * 365 if ann_cogs else 0
                    dio_history.append({'end': inv['end'], 'dio': round(dio, 0), 'inv': inv['val']})
                    break
        if dio_history:
            signals['dio_latest'] = dio_history[0]['dio']
            if len(dio_history) >= 2:
                signals['dio_trend'] = round(dio_history[0]['dio'] - dio_history[-1]['dio'], 0)
            signals['dio_history'] = dio_history
    
    # 3. RPO
    if d['rpo'] and d['revenue']:
        latest_rpo = d['rpo'][0]['val'] if d['rpo'] else 0
        latest_rev_q = d['revenue'][0]['val'] if d['revenue'] else 0
        if latest_rev_q:
            signals['rpo_rev_ratio'] = round(latest_rpo / latest_rev_q, 1)
            signals['rpo_latest'] = latest_rpo
        if len(d['rpo']) >= 2:
            old_rpo = d['rpo'][-1]['val']
            if old_rpo:
                signals['rpo_growth'] = round((latest_rpo / old_rpo - 1) * 100, 0)
    
    # 4. Revenue QoQ
    if d['revenue'] and len(d['revenue']) >= 2:
        curr = d['revenue'][0]
        curr_days = curr.get('_days', 90)
        for prev in d['revenue'][1:]:
            prev_days = prev.get('_days', 90)
            if abs(curr_days - prev_days) < 30:
                if prev['val']:
                    signals['rev_growth_qoq'] = round((curr['val'] / prev['val'] - 1) * 100, 1)
                break
    
    # 5. CapEx
    if d['capex'] and len(d['capex']) >= 2:
        curr_capex = d['capex'][0]['val']
        old_capex = d['capex'][-1]['val']
        if old_capex:
            signals['capex_growth'] = round((curr_capex / old_capex - 1) * 100, 0)
            signals['capex_latest'] = curr_capex
    
    # 6. DSO
    if d['ar'] and d['revenue']:
        latest_ar = d['ar'][0]['val']
        latest_rev_entry = d['revenue'][0]
        latest_rev = latest_rev_entry['val']
        q_days = latest_rev_entry.get('_days', 90)
        if latest_rev:
            signals['dso'] = round((latest_ar / latest_rev) * q_days, 0)
    
    # 7. Cash / Debt
    signals['cash_latest'] = d['cash'][0]['val'] if d['cash'] else 0
    signals['debt_latest'] = d['debt'][0]['val'] if d['debt'] else 0
    
    return signals


# ============================================================
# Compute composite scores (NEW — continuous 0-100)
# ============================================================

def compute_composite_scores(signals, sector_key='default'):
    """
    Compute 0-100 scores per dimension + weighted composite.
    
    Returns dict with:
      - dimension scores (0-100 each)
      - composite supply score (0-100)
      - composite demand score (0-100)
    """
    scores = {}
    
    # Individual dimension scores
    scores['gm'] = score_gm(signals.get('gm_latest'), signals.get('gm_trend'))
    scores['dio'] = score_dio(signals.get('dio_latest'), signals.get('dio_trend'), sector_key)
    scores['rpo'] = score_rpo(signals.get('rpo_rev_ratio'), signals.get('rpo_growth'))
    scores['revenue'] = score_revenue_growth(signals.get('rev_growth_qoq'))
    scores['capex'] = score_capex_growth(signals.get('capex_growth'))
    scores['dso'] = score_dso(signals.get('dso'))
    scores['health'] = score_financial_health(signals.get('cash_latest'), signals.get('debt_latest'))
    
    # Weighted composite for SUPPLY-side companies
    # RPO and GM weighted highest — most direct supply-demand indicators
    supply_weights = {'gm': 25, 'dio': 20, 'rpo': 30, 'revenue': 15, 'dso': 5, 'health': 5}
    
    weighted_sum = 0
    weight_total = 0
    for dim, weight in supply_weights.items():
        if scores.get(dim) is not None:
            weighted_sum += scores[dim] * weight
            weight_total += weight
    
    scores['composite'] = round(weighted_sum / weight_total, 1) if weight_total else None
    
    return scores


def compute_demand_composite(signals):
    """Compute demand-side composite from buyer company signals."""
    scores = {}
    scores['capex'] = score_capex_growth(signals.get('capex_growth'))
    scores['revenue'] = score_revenue_growth(signals.get('rev_growth_qoq'))
    
    vals = [v for v in [scores['capex'], scores['revenue']] if v is not None]
    scores['composite'] = round(sum(vals) / len(vals), 1) if vals else None
    
    return scores


# ============================================================
# Sector analysis (v2 — continuous scores + contradictions)
# ============================================================

def analyze_sector(sector_key):
    sector = SECTORS.get(sector_key)
    if not sector:
        print(f"Unknown sector: {sector_key}")
        return None
    
    print(f"\n{'='*70}")
    print(f"📊 {sector['name']} 供需分析 v2")
    print(f"   {sector['description']}")
    print(f"{'='*70}")
    
    all_tickers = list(set(sector['supply_tickers'] + sector['demand_tickers']))
    
    # Fetch
    print(f"\n📡 拉取 SEC EDGAR 數據 ({len(all_tickers)} 家公司)...")
    company_data = {}
    for ticker in all_tickers:
        data = fetch_company_data(ticker)
        if data:
            company_data[ticker] = data
            print(f"  ✅ {ticker} ({data['name'][:30]})")
        else:
            print(f"  ❌ {ticker}")
    
    # Compute
    all_signals = {}
    all_scores = {}
    all_contradictions = []
    
    for ticker, data in company_data.items():
        signals = compute_signals(data)
        all_signals[ticker] = signals
        
        if ticker in sector['supply_tickers']:
            scores = compute_composite_scores(signals, sector_key)
            all_scores[ticker] = scores
            contras = detect_contradictions(signals, ticker)
            all_contradictions.extend(contras)
        elif ticker in sector['demand_tickers']:
            scores = compute_demand_composite(signals)
            all_scores[ticker] = scores
    
    # ── Supply Dashboard ──
    print(f"\n{'─'*70}")
    print(f"供給方 Score Dashboard (0-100, >50=供不應求)")
    print(f"{'─'*70}")
    print(f"  {'Ticker':6s} {'GM':>6s} {'DIO':>6s} {'RPO':>6s} {'Rev':>6s} {'DSO':>6s} {'HP':>6s} │ {'綜合':>6s}")
    print(f"  {'':6s} {'定價權':>6s} {'庫存':>6s} {'訂單':>6s} {'成長':>6s} {'收款':>6s} {'財務':>6s} │ {'分數':>6s}")
    print(f"  {'─'*48}┼{'─'*8}")
    
    supply_composites = []
    for ticker in sector['supply_tickers']:
        sc = all_scores.get(ticker, {})
        gm_s = sc.get('gm', '-')
        dio_s = sc.get('dio', '-')
        rpo_s = sc.get('rpo', '-')
        rev_s = sc.get('revenue', '-')
        dso_s = sc.get('dso', '-')
        hp_s = sc.get('health', '-')
        comp = sc.get('composite', '-')
        
        if isinstance(comp, (int, float)):
            supply_composites.append(comp)
        
        def fmt(v):
            if isinstance(v, (int, float)):
                if v >= 65: return f"\033[32m{v:5.0f}\033[0m"  # green
                elif v <= 35: return f"\033[31m{v:5.0f}\033[0m"  # red
                else: return f"\033[33m{v:5.0f}\033[0m"  # yellow
            return f"{'—':>5s}"
        
        print(f"  {ticker:6s} {fmt(gm_s)} {fmt(dio_s)} {fmt(rpo_s)} {fmt(rev_s)} {fmt(dso_s)} {fmt(hp_s)} │ {fmt(comp)}")
    
    # Sector supply average
    avg_supply = round(sum(supply_composites) / len(supply_composites), 1) if supply_composites else None
    print(f"  {'─'*48}┼{'─'*8}")
    print(f"  {'平均':6s} {'':>6s} {'':>6s} {'':>6s} {'':>6s} {'':>6s} {'':>6s} │ {avg_supply if avg_supply else '—':>6}")
    
    # ── Demand Dashboard ──
    print(f"\n{'─'*70}")
    print(f"需求方 Score Dashboard (0-100, >50=擴張)")
    print(f"{'─'*70}")
    print(f"  {'Ticker':6s} {'CapEx':>8s} {'Rev':>8s} │ {'綜合':>8s}")
    
    demand_composites = []
    for ticker in sector['demand_tickers']:
        sc = all_scores.get(ticker, {})
        capex_s = sc.get('capex', '-')
        rev_s = sc.get('revenue', '-')
        comp = sc.get('composite', '-')
        
        if isinstance(comp, (int, float)):
            demand_composites.append(comp)
        
        def fmt2(v):
            if isinstance(v, (int, float)):
                return f"{v:7.0f}"
            return f"{'—':>7s}"
        
        print(f"  {ticker:6s} {fmt2(capex_s)} {fmt2(rev_s)} │ {fmt2(comp)}")
    
    avg_demand = round(sum(demand_composites) / len(demand_composites), 1) if demand_composites else None
    print(f"  {'平均':6s} {'':>8s} {'':>8s} │ {avg_demand if avg_demand else '—':>8}")
    
    # ── Contradictions ──
    if all_contradictions:
        print(f"\n{'─'*70}")
        print(f"⚡ 矛盾信號（需要人工判斷）")
        print(f"{'─'*70}")
        for c in all_contradictions:
            sev = {'high': '🔴', 'medium': '🟡', 'low': '🟢'}.get(c['severity'], '⚪')
            print(f"  {sev} {c['title']}")
            print(f"     解讀: {c['interpretation']}")
            print(f"     觀察: {c['watch']}")
            print()
    
    # ── Verdict ──
    print(f"\n{'─'*70}")
    print(f"供需綜合判斷")
    print(f"{'─'*70}")
    
    if avg_supply is not None:
        if avg_supply >= 65:
            verdict_supply = "🔴 供不應求（賣方強勢）"
        elif avg_supply >= 55:
            verdict_supply = "🟠 供需偏緊"
        elif avg_supply >= 45:
            verdict_supply = "🟡 供需平衡"
        elif avg_supply >= 35:
            verdict_supply = "🟢 供需偏鬆"
        else:
            verdict_supply = "💚 供過於求（買方市場）"
        
        bar_len = 40
        pos = int(avg_supply / 100 * bar_len)
        bar = '▓' * pos + '░' * (bar_len - pos)
        
        print(f"  供給面: {avg_supply}/100  {verdict_supply}")
        print(f"  [供過於求] {bar} [供不應求]")
    
    if avg_demand is not None:
        if avg_demand >= 60:
            verdict_demand = "📈 需求強勁擴張"
        elif avg_demand >= 50:
            verdict_demand = "📊 需求穩定成長"
        elif avg_demand >= 40:
            verdict_demand = "📉 需求放緩"
        else:
            verdict_demand = "⬇️ 需求收縮"
        
        bar_len = 40
        pos = int(avg_demand / 100 * bar_len)
        bar = '▓' * pos + '░' * (bar_len - pos)
        
        print(f"  需求面: {avg_demand}/100  {verdict_demand}")
        print(f"  [收縮]     {bar} [擴張]")
    
    # Build result
    result = {
        'sector': sector_key,
        'name': sector['name'],
        'timestamp': datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC'),
        'date': datetime.utcnow().strftime('%Y-%m-%d'),
        'supply_score': avg_supply,
        'demand_score': avg_demand,
        'company_scores': {},
        'contradictions': all_contradictions,
        'raw_signals': {},
    }
    
    for ticker in sector['supply_tickers']:
        sc = all_scores.get(ticker, {})
        sig = all_signals.get(ticker, {})
        # Remove non-serializable history lists
        clean_sig = {k: v for k, v in sig.items() if not k.endswith('_history')}
        result['company_scores'][ticker] = sc
        result['raw_signals'][ticker] = clean_sig
    
    for ticker in sector['demand_tickers']:
        sc = all_scores.get(ticker, {})
        sig = all_signals.get(ticker, {})
        clean_sig = {k: v for k, v in sig.items() if not k.endswith('_history')}
        result['company_scores'][ticker] = sc
        result['raw_signals'][ticker] = clean_sig
    
    return result


# ============================================================
# History management
# ============================================================

def save_with_history(all_results):
    """Save current snapshot + append to date-based history file."""
    os.makedirs(HISTORY_DIR, exist_ok=True)
    os.makedirs(DATA_DIR, exist_ok=True)
    
    today = datetime.utcnow().strftime('%Y-%m-%d')
    
    def clean(obj):
        if isinstance(obj, float):
            if obj != obj or obj == float('inf') or obj == float('-inf'):
                return None
        return obj
    
    # Save latest snapshot
    snapshot_path = os.path.join(DATA_DIR, 'supply_demand_tracker.json')
    with open(snapshot_path, 'w') as f:
        json.dump(all_results, f, indent=2, ensure_ascii=False, default=clean)
    
    # Save date-stamped archive
    history_path = os.path.join(HISTORY_DIR, f'{today}.json')
    with open(history_path, 'w') as f:
        json.dump(all_results, f, indent=2, ensure_ascii=False, default=clean)
    
    # Also update trend summary (compact scores over time)
    trend_path = os.path.join(DATA_DIR, 'supply_demand_trend.json')
    trend = {}
    if os.path.exists(trend_path):
        try:
            with open(trend_path) as f:
                trend = json.load(f)
        except:
            trend = {}
    
    for sector_key, result in all_results.items():
        if sector_key not in trend:
            trend[sector_key] = []
        
        entry = {
            'date': today,
            'supply': result.get('supply_score'),
            'demand': result.get('demand_score'),
            'contradictions': len(result.get('contradictions', [])),
        }
        
        # Add per-company composites
        for ticker, scores in result.get('company_scores', {}).items():
            comp = scores.get('composite')
            if comp is not None:
                entry[ticker] = comp
        
        # Avoid duplicates for same date
        trend[sector_key] = [e for e in trend[sector_key] if e.get('date') != today]
        trend[sector_key].append(entry)
        
        # Keep last 24 months of data
        trend[sector_key] = trend[sector_key][-24:]
    
    with open(trend_path, 'w') as f:
        json.dump(trend, f, indent=2, ensure_ascii=False, default=clean)
    
    print(f"\n📁 Snapshot: {snapshot_path}")
    print(f"📁 Archive:  {history_path}")
    print(f"📁 Trend:    {trend_path}")


def show_history():
    """Display score trend over time."""
    trend_path = os.path.join(DATA_DIR, 'supply_demand_trend.json')
    if not os.path.exists(trend_path):
        print("No trend data yet. Run --all first.")
        return
    
    with open(trend_path) as f:
        trend = json.load(f)
    
    for sector_key, entries in trend.items():
        sector = SECTORS.get(sector_key, {})
        print(f"\n{'='*50}")
        print(f"📈 {sector.get('name', sector_key)} 趨勢")
        print(f"{'='*50}")
        print(f"  {'日期':12s} {'供給':>8s} {'需求':>8s} {'矛盾':>6s}")
        print(f"  {'─'*36}")
        for e in entries:
            s = e.get('supply', '—')
            d = e.get('demand', '—')
            c = e.get('contradictions', 0)
            s_str = f"{s}" if isinstance(s, (int, float)) else '—'
            d_str = f"{d}" if isinstance(d, (int, float)) else '—'
            print(f"  {e['date']:12s} {s_str:>8s} {d_str:>8s} {c:>6d}")


# ============================================================
# Main
# ============================================================

def main():
    parser = argparse.ArgumentParser(description='Supply-demand proxy tracker v2')
    parser.add_argument('--sector', help='Specific sector to analyze')
    parser.add_argument('--tickers', help='Comma-separated tickers')
    parser.add_argument('--all', action='store_true', help='Analyze all sectors')
    parser.add_argument('--history', action='store_true', help='Show score trend')
    args = parser.parse_args()
    
    os.makedirs(DATA_DIR, exist_ok=True)
    
    if args.history:
        show_history()
        return
    
    if args.all:
        all_results = {}
        for sector_key in SECTORS:
            result = analyze_sector(sector_key)
            if result:
                all_results[sector_key] = result
        save_with_history(all_results)
        
    elif args.sector:
        result = analyze_sector(args.sector)
        if result:
            save_with_history({args.sector: result})
    
    elif args.tickers:
        tickers = [t.strip() for t in args.tickers.split(',')]
        print(f"\n📡 Fetching {len(tickers)} tickers...")
        for ticker in tickers:
            data = fetch_company_data(ticker)
            if data:
                signals = compute_signals(data)
                scores = compute_composite_scores(signals)
                contras = detect_contradictions(signals, ticker)
                
                print(f"\n{ticker} ({data['name'][:40]}):")
                print(f"  GM: {scores.get('gm', '—')}/100  DIO: {scores.get('dio', '—')}/100  RPO: {scores.get('rpo', '—')}/100")
                print(f"  Rev: {scores.get('revenue', '—')}/100  DSO: {scores.get('dso', '—')}/100  Health: {scores.get('health', '—')}/100")
                print(f"  綜合: {scores.get('composite', '—')}/100")
                
                if contras:
                    print(f"  ⚡ 矛盾:")
                    for c in contras:
                        print(f"    {c['title']}")
            else:
                print(f"  ❌ {ticker}: No data")
    
    else:
        result = analyze_sector('memory')
        if result:
            save_with_history({'memory': result})


if __name__ == '__main__':
    main()
