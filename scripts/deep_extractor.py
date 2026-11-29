#!/usr/bin/env python3
"""
deep_extractor.py - Extract structured facts from long-form articles

Unlike fact_extractor.py (headlines only), this handles FULL ARTICLES:
- Buy-side research reports
- Analyst deep dives  
- Financial news long reads
- Earnings call transcripts

Extracts multi-dimensional facts with TIME FACTOR:

Fact Schema:
{
    "type": "credit_risk" | "insider_move" | "funding_event" | "guidance" | 
            "regulatory" | "supply_chain" | "macro_signal" | "deal" | 
            "analyst_call" | "political" | "institutional_flow",
    "tickers": ["CRWV", "NVDA"],
    "date": "2026-11-25",           # When the fact occurred
    "extracted_from_date": "2026-11-29",  # When we read it
    "decay_type": "slow" | "fast" | "structural",  # How quickly it becomes stale
    "time_horizon": "1w" | "1m" | "1q" | "1y",     # When it matters most
    "trigger_date": "2027-02-15",   # Future date when this becomes critical
    "confidence": 0.9,              # How sure are we about this fact
    "source_type": "buy_side" | "sell_side" | "sec_filing" | "news" | "earnings",
    "source_credibility": "high" | "medium" | "low",
    "quantified": { ... },          # Numbers extracted
    "tags": ["cds", "leverage", "liquidity"],
    "related_facts": ["id1", "id2"],
    "narrative": "crwv_credit_crisis",  # Which story does this belong to
}

Time Decay Types:
- fast: News headline, sentiment (stale in 1-3 days)
- slow: Earnings data, guidance (stale in 1 quarter)
- structural: M&A, regulation, credit structure (stale in 1+ year)
"""
import json, os, re
from datetime import datetime

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, '..', 'data')
FACTDB_PATH = os.path.join(DATA_DIR, 'factdb.json')

def load_factdb():
    if os.path.exists(FACTDB_PATH):
        with open(FACTDB_PATH) as f:
            return json.load(f)
    return {'facts': [], 'last_updated': None, 'stats': {}}

def save_factdb(db):
    db['last_updated'] = datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ')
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
    for existing in db['facts'][-300:]:
        if (existing.get('type') == fact.get('type') and
            set(existing.get('tickers', [])) == set(fact.get('tickers', [])) and
            existing.get('quantified', {}).get('key_metric') == fact.get('quantified', {}).get('key_metric')):
            return False
    fact['id'] = f"deep_{len(db['facts'])}_{datetime.utcnow().strftime('%H%M%S')}"
    fact['extracted_at'] = datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ')
    db['facts'].append(fact)
    return True


# ═══════════════════════════════════════════════
# ARTICLE EXTRACTORS
# ═══════════════════════════════════════════════

def extract_crwv_articles():
    """Extract facts from the CRWV buy-side articles we have on file."""
    facts = []
    today = datetime.utcnow().strftime('%Y-%m-%d')
    
    # ── CRWV Credit Risk Facts ──
    
    facts.append({
        'type': 'credit_risk',
        'tickers': ['CRWV'],
        'date': '2026-11-25',
        'extracted_from_date': today,
        'decay_type': 'slow',
        'time_horizon': '1q',
        'trigger_date': '2027-02-15',
        'confidence': 0.95,
        'source_type': 'buy_side',
        'source_credibility': 'high',
        'quantified': {
            'key_metric': 'cds_5y_bps',
            'value': 1314,
            'unit': 'bps',
            'previous': 1232.6,
            'change': '+81.4 bps',
            'context': '歷史天價，困境區間',
        },
        'tags': ['cds', 'credit', 'distressed'],
        'narrative': 'crwv_credit_crisis',
        'summary_zh': 'CRWV 5年期CDS升至1,314 bps歷史天價，困境區間',
    })
    
    facts.append({
        'type': 'credit_risk',
        'tickers': ['CRWV'],
        'date': '2026-09-30',
        'extracted_from_date': today,
        'decay_type': 'structural',
        'time_horizon': '1y',
        'trigger_date': '2027-06-30',
        'confidence': 0.99,
        'source_type': 'sec_filing',
        'source_credibility': 'high',
        'quantified': {
            'key_metric': 'leverage_ratio',
            'value': 34,
            'unit': 'x',
            'context': '有形資產槓桿，與2008雷曼倒閉前水準相當(30-35x)',
            'total_assets': 91481000000,
            'total_liabilities': 87456000000,
            'equity': 4025000000,
            'tangible_equity': 2691000000,
            'goodwill': 1101000000,
            'intangibles': 233000000,
        },
        'tags': ['leverage', 'balance_sheet', 'lehman_comparison'],
        'narrative': 'crwv_credit_crisis',
        'summary_zh': 'CRWV有形資產槓桿34倍，與2008雷曼倒閉前水準相當',
    })
    
    facts.append({
        'type': 'credit_risk',
        'tickers': ['CRWV'],
        'date': '2026-09-30',
        'extracted_from_date': today,
        'decay_type': 'slow',
        'time_horizon': '1q',
        'trigger_date': '2027-03-31',
        'confidence': 0.95,
        'source_type': 'sec_filing',
        'source_credibility': 'high',
        'quantified': {
            'key_metric': 'liquidity_ratio',
            'value': 0.44,
            'unit': 'x',
            'current_assets': 10806000000,
            'current_liabilities': 24389000000,
            'funding_gap': -13583000000,
            'free_cash': 4122000000,
            'restricted_cash': 2282000000,
            'quarterly_debt_service': 2890000000,
        },
        'tags': ['liquidity', 'cash_burn', 'funding_gap'],
        'narrative': 'crwv_credit_crisis',
        'summary_zh': 'CRWV流動比率0.44x，每季還本付息29億，可用現金僅41億',
    })
    
    facts.append({
        'type': 'credit_risk',
        'tickers': ['CRWV'],
        'date': '2026-11-25',
        'extracted_from_date': today,
        'decay_type': 'structural',
        'time_horizon': '1y',
        'trigger_date': '2027-06-30',
        'confidence': 0.9,
        'source_type': 'buy_side',
        'source_credibility': 'high',
        'quantified': {
            'key_metric': 'external_funding_gap_2027',
            'value': 30000000000,
            'unit': 'USD',
            'quarterly_need': 7500000000,
            'unsecured_gap': 6000000000,
            'total_capex_2027': 37500000000,
            'debt_maturing_2027': 11000000000,
            'interest_2027': 4200000000,
        },
        'tags': ['funding_gap', '2027_crisis', 'refinancing'],
        'narrative': 'crwv_credit_crisis',
        'summary_zh': 'CRWV 2027年外部融資缺口300億美元，每季需籌75億',
    })
    
    facts.append({
        'type': 'credit_risk',
        'tickers': ['CRWV'],
        'date': '2026-09-30',
        'extracted_from_date': today,
        'decay_type': 'structural',
        'time_horizon': '1y',
        'confidence': 0.95,
        'source_type': 'sec_filing',
        'source_credibility': 'high',
        'quantified': {
            'key_metric': 'off_balance_sheet_liability',
            'value': 35500000000,
            'unit': 'USD',
            'context': '已簽約未開工營業租賃承諾，租期近18年，交屋後強制轉列負債',
        },
        'tags': ['off_balance_sheet', 'lease_commitment', 'hidden_liability'],
        'narrative': 'crwv_credit_crisis',
        'summary_zh': 'CRWV有355億表外負債（已簽約營業租賃），交屋後變剛性負債',
    })
    
    facts.append({
        'type': 'credit_risk',
        'tickers': ['CRWV'],
        'date': '2026-11-25',
        'extracted_from_date': today,
        'decay_type': 'slow',
        'time_horizon': '1q',
        'confidence': 0.85,
        'source_type': 'buy_side',
        'source_credibility': 'high',
        'quantified': {
            'key_metric': 'unsecured_yield',
            'value': 0.18,
            'unit': 'yield',
            'context': '無擔保債殖利率18%，地下錢莊等級',
        },
        'tags': ['yield', 'distressed', 'junk'],
        'narrative': 'crwv_credit_crisis',
        'summary_zh': 'CRWV無擔保債殖利率飆至18%，擔保貸款7-7.5%',
    })
    
    # ── CRWV Critical Dates (Time Matrix) ──
    
    facts.append({
        'type': 'funding_event',
        'tickers': ['CRWV'],
        'date': '2026-11-29',
        'extracted_from_date': today,
        'decay_type': 'structural',
        'time_horizon': '1q',
        'trigger_date': '2027-02-15',
        'confidence': 0.85,
        'source_type': 'buy_side',
        'source_credibility': 'high',
        'quantified': {
            'key_metric': 'q1_prepayment_collection',
            'value': 9000000000,
            'unit': 'USD',
            'context': '90億客戶預付款驗收期，主要來自OpenAI等',
            'risk': 'OpenAI自身年燒250億，Q2單季虧123億',
        },
        'tags': ['deadline', 'prepayment', 'openai_risk'],
        'narrative': 'crwv_credit_crisis',
        'summary_zh': '2027 Q1生死關：90億預付款能否到帳，OpenAI自身難保',
    })
    
    facts.append({
        'type': 'funding_event',
        'tickers': ['CRWV'],
        'date': '2026-11-29',
        'extracted_from_date': today,
        'decay_type': 'structural',
        'time_horizon': '1q',
        'trigger_date': '2027-06-30',
        'confidence': 0.9,
        'source_type': 'sec_filing',
        'source_credibility': 'high',
        'quantified': {
            'key_metric': 'credit_facility_expiry',
            'value': 8500000000,
            'unit': 'USD',
            'context': '85億融資額度2027年6月Q2終止提款承諾',
        },
        'tags': ['deadline', 'credit_facility', 'q2_crisis'],
        'narrative': 'crwv_credit_crisis',
        'summary_zh': '2027 Q2魔王關：85億融資額度到期，銀行可能開第一槍',
    })
    
    # ── NVDA Related Facts ──
    
    facts.append({
        'type': 'supply_chain',
        'tickers': ['NVDA', 'CRWV'],
        'date': '2026-11-20',
        'extracted_from_date': today,
        'decay_type': 'slow',
        'time_horizon': '1q',
        'confidence': 0.9,
        'source_type': 'sec_filing',
        'source_credibility': 'high',
        'quantified': {
            'key_metric': 'neocloud_support_commitment',
            'value': 32000000000,
            'unit': 'USD',
            'previous': 36000000000,
            'change': '-4B (down from 36B)',
            'condition': '必須先自籌蓋好機房通過驗收，NVDA兜底才生效',
        },
        'tags': ['nvda_commitment', 'neocloud', 'conditional'],
        'narrative': 'crwv_credit_crisis',
        'summary_zh': 'NVDA對Neocloud支援從360億縮至320億，且設前提條件',
    })
    
    facts.append({
        'type': 'institutional_flow',
        'tickers': ['NVDA', 'AMD', 'AVGO', 'TSM'],
        'date': '2026-10-15',
        'extracted_from_date': today,
        'decay_type': 'slow',
        'time_horizon': '1q',
        'confidence': 0.85,
        'source_type': 'buy_side',
        'source_credibility': 'high',
        'quantified': {
            'key_metric': 'hedge_fund_deleveraging',
            'value': 7.8,
            'unit': 'pct_exposure_cut',
            'context': '對沖基金單月砍7.8%總曝險，2016年以來最大去槓桿',
            'detail': '5個交易日清光2025年初以來全球AI買超部位，砍多:放空=3.5:1',
        },
        'tags': ['deleveraging', 'hedge_fund', 'risk_off', 'ai_selloff'],
        'narrative': 'ai_institutional_exodus',
        'summary_zh': '對沖基金10月砍7.8%曝險（2016最大），5天清光AI部位',
    })
    
    # ── CRWV Deal/Funding Facts ──
    
    facts.append({
        'type': 'deal',
        'tickers': ['CRWV', 'META'],
        'date': '2026-11-25',
        'extracted_from_date': today,
        'decay_type': 'slow',
        'time_horizon': '1q',
        'confidence': 0.9,
        'source_type': 'news',
        'source_credibility': 'high',
        'quantified': {
            'key_metric': 'meta_secured_loan',
            'value': 4500000000,
            'unit': 'USD',
            'rate': '7-7.5%',
            'arrangers': 'Morgan Stanley, MUFG',
            'collateral': 'Meta合約 + Georgia Dalton資料中心GPU',
            'expected_rating': '投資級（靠Meta信用）',
        },
        'tags': ['secured_loan', 'meta_guarantee', 'new_funding'],
        'narrative': 'crwv_credit_crisis',
        'summary_zh': 'CRWV 45億Meta擔保貸款：MS/MUFG安排，7-7.5%，靠Meta信用',
    })
    
    facts.append({
        'type': 'deal',
        'tickers': ['CRWV'],
        'date': '2026-11-19',
        'extracted_from_date': today,
        'decay_type': 'fast',
        'time_horizon': '1m',
        'confidence': 0.85,
        'source_type': 'buy_side',
        'source_credibility': 'high',
        'quantified': {
            'key_metric': 'ing_loan_sale_failed',
            'value': 500000000,
            'unit': 'USD',
            'context': 'ING 5億資料中心貸款拍賣流標，無人接手',
        },
        'tags': ['loan_sale', 'failed_auction', 'liquidity_crisis'],
        'narrative': 'crwv_credit_crisis',
        'summary_zh': 'ING 5億資料中心貸款拍賣流標 — 信貸市場信號',
    })
    
    facts.append({
        'type': 'funding_event',
        'tickers': ['CRWV'],
        'date': '2026-11-15',
        'extracted_from_date': today,
        'decay_type': 'slow',
        'time_horizon': '1q',
        'confidence': 0.9,
        'source_type': 'sec_filing',
        'source_credibility': 'high',
        'quantified': {
            'key_metric': 'convertible_bond_issuance',
            'value': 4200000000,
            'unit': 'USD',
            'context': '財報後隔天發行可轉債42億，典型爛貨公司行為',
            'atm_shares': 35000000,
        },
        'tags': ['convertible', 'dilution', 'atm', 'desperate_funding'],
        'narrative': 'crwv_credit_crisis',
        'summary_zh': 'CRWV財報後隔天增發42億可轉債+3500萬股ATM計畫',
    })
    
    # ── Oracle CDS Facts ──
    
    facts.append({
        'type': 'credit_risk',
        'tickers': ['ORCL'],
        'date': '2026-11-25',
        'extracted_from_date': today,
        'decay_type': 'slow',
        'time_horizon': '1q',
        'confidence': 0.95,
        'source_type': 'news',
        'source_credibility': 'high',
        'quantified': {
            'key_metric': 'cds_5y_bps',
            'value': 356,
            'unit': 'bps',
            'trend': '1年前<80 → 7月215 → 10月288 → 11/25 356',
            'sp_rating': 'BBB-',
            'moodys_rating': 'Baa2 (negative outlook)',
        },
        'tags': ['cds', 'downgrade_risk', 'investment_grade_edge'],
        'narrative': 'ai_credit_repricing',
        'summary_zh': 'Oracle CDS升至356bps，S&P BBB-（投資級最低），再降就是垃圾級',
    })
    
    # ── Broader AI Credit Facts ──
    
    facts.append({
        'type': 'credit_risk',
        'tickers': ['NVDA', 'META', '9984.T'],
        'date': '2026-11-25',
        'extracted_from_date': today,
        'decay_type': 'slow',
        'time_horizon': '1q',
        'confidence': 0.9,
        'source_type': 'news',
        'source_credibility': 'high',
        'quantified': {
            'key_metric': 'ai_cds_contagion',
            'nvidia_cds': 129,
            'meta_cds': 112,
            'softbank_cds': 501,
            'context': '連好客戶CDS也在升，因為開始替弱付款方擔保',
            'total_rated_ai_debt': 2200000000000,
            'rating_implied_default': 0.05,
            'cds_implied_default': 0.13,
        },
        'tags': ['contagion', 'systemic', 'ai_credit_bubble'],
        'narrative': 'ai_credit_repricing',
        'summary_zh': '2.2兆AI債務：評等隱含違約率5%，CDS隱含13%（BB+等級）',
    })
    
    # ── Vulture Fund Activity ──
    
    facts.append({
        'type': 'institutional_flow',
        'tickers': ['CRWV'],
        'date': '2026-11-25',
        'extracted_from_date': today,
        'decay_type': 'slow',
        'time_horizon': '1q',
        'confidence': 0.8,
        'source_type': 'buy_side',
        'source_credibility': 'high',
        'quantified': {
            'key_metric': 'vulture_fund_activity',
            'strategy': '買CDS+可轉債+放空正股，狙擊2027上半年再融資缺口',
        },
        'tags': ['vulture', 'short_attack', 'cds_arb'],
        'narrative': 'crwv_credit_crisis',
        'summary_zh': '禿鷹基金大舉進場：CDS+可轉債+放空正股套利，賭明年出事',
    })
    
    # ── Michael Burry Signal ──
    
    facts.append({
        'type': 'analyst_call',
        'tickers': ['CRWV', 'ORCL'],
        'date': '2026-11-20',
        'extracted_from_date': today,
        'decay_type': 'slow',
        'time_horizon': '1q',
        'confidence': 0.85,
        'source_type': 'news',
        'source_credibility': 'high',
        'quantified': {
            'key_metric': 'burry_signal',
            'action': '轉貼Mark to Swap研究報告',
            'thesis': '資料中心=附了建築的債券，用CDS而非評等定價',
        },
        'tags': ['burry', 'big_short', 'mark_to_swap'],
        'narrative': 'ai_credit_repricing',
        'summary_zh': 'Michael Burry轉貼Mark to Swap報告：用CDS定價AI基建',
    })
    
    # ── Banking/Credit Market Facts ──
    
    facts.append({
        'type': 'macro_signal',
        'tickers': ['XLF', 'TLT'],
        'date': '2026-11-25',
        'extracted_from_date': today,
        'decay_type': 'slow',
        'time_horizon': '1q',
        'confidence': 0.8,
        'source_type': 'buy_side',
        'source_credibility': 'high',
        'quantified': {
            'key_metric': 'bank_lending_freeze',
            'context': '多家大型銀行對資料中心放款額度已見頂，即使Google/Anthropic擔保也不願增加曝險',
            'hy_spread': 3.20,
            'hy_spread_prev': 3.48,
            'stress_concentrated': 'CCC等級',
        },
        'tags': ['bank_freeze', 'lending_tightening', 'credit_cycle'],
        'narrative': 'ai_credit_repricing',
        'summary_zh': '銀行對AI基建放款額度見頂，即使科技巨頭擔保也不願增加',
    })
    
    # ── Oracle Specific ──
    
    facts.append({
        'type': 'funding_event',
        'tickers': ['ORCL'],
        'date': '2026-11-04',
        'extracted_from_date': today,
        'decay_type': 'slow',
        'time_horizon': '1y',
        'confidence': 0.9,
        'source_type': 'sec_filing',
        'source_credibility': 'high',
        'quantified': {
            'key_metric': 'oracle_fundraise',
            'value': 19900000000,
            'unit': 'USD',
            'context': '股票+公司債籌資199億，未來12個月資金自給',
            'commitment': '管理層承諾FY2030前不再對外募集成長資金',
        },
        'tags': ['fundraise', 'self_funding_pledge'],
        'narrative': 'ai_credit_repricing',
        'summary_zh': 'Oracle完成199億籌資，承諾FY2030前不再募資（能否兌現？）',
    })
    
    return facts


def extract_from_text(text, source_meta=None):
    """Generic text extraction — pattern-based for any article.
    
    source_meta: {
        'source_type': 'buy_side',
        'source_credibility': 'high',
        'date': '2026-11-25',
    }
    """
    facts = []
    today = datetime.utcnow().strftime('%Y-%m-%d')
    meta = source_meta or {'source_type': 'news', 'source_credibility': 'medium', 'date': today}
    
    # Extract numbers with context
    # Pattern: "$X billion/million" near a ticker/company
    amount_patterns = [
        # Buyback
        (r'(?:buyback|repurchase|回購)\s*(?:of\s*)?\$?([\d,.]+)\s*(?:billion|B|億)', 'buyback'),
        # Revenue/guidance  
        (r'(?:revenue|營收|銷售)\s*(?:of|達|為)?\s*\$?([\d,.]+)\s*(?:billion|B|億)', 'guidance'),
        # CDS
        (r'CDS\s*(?:升到|at|to|reached?|hit)?\s*([\d,.]+)\s*(?:bps|基點)', 'credit_risk'),
        # Leverage
        (r'([\d.]+)\s*(?:倍|x|times)\s*(?:槓桿|leverage)', 'credit_risk'),
        # Funding gap
        (r'(?:缺口|gap|shortfall)\s*(?:of|達|為|高達)?\s*\$?([\d,.]+)\s*(?:billion|B|億)', 'funding_event'),
        # Short interest
        (r'(?:做空|short\s+interest|空單)\s*(?:比率|ratio)?\s*([\d.]+)%', 'short_interest'),
    ]
    
    for pattern, fact_type in amount_patterns:
        for match in re.finditer(pattern, text, re.IGNORECASE):
            # Find nearby tickers
            context_start = max(0, match.start() - 200)
            context_end = min(len(text), match.end() + 200)
            context = text[context_start:context_end]
            
            from fact_extractor import extract_tickers
            tickers = extract_tickers(context)
            
            if tickers:
                facts.append({
                    'type': fact_type,
                    'tickers': tickers[:3],
                    'date': meta['date'],
                    'extracted_from_date': today,
                    'source_type': meta['source_type'],
                    'source_credibility': meta['source_credibility'],
                    'quantified': {
                        'key_metric': fact_type,
                        'raw_value': match.group(1),
                        'context': context.strip()[:200],
                    },
                    'summary_zh': f'{", ".join(tickers[:3])} — {match.group(0).strip()[:80]}',
                })
    
    return facts


def run():
    print(f"{'='*60}")
    print(f"📖 StockIQ 深度文章萃取")
    print(f"{'='*60}")
    
    db = load_factdb()
    initial = len(db['facts'])
    
    # Extract from known articles
    print("📋 萃取 CRWV/AI 信用危機文章...")
    crwv_facts = extract_crwv_articles()
    added = sum(1 for f in crwv_facts if add_fact(db, f))
    print(f"   → {len(crwv_facts)} 筆事實，新增 {added} 筆")
    
    save_factdb(db)
    
    total_new = len(db['facts']) - initial
    print(f"\n{'='*60}")
    print(f"📊 數據庫更新")
    print(f"{'='*60}")
    print(f"總事實: {len(db['facts'])}（本次新增 {total_new}）")
    
    # Show timeline of critical dates
    print(f"\n📅 關鍵時間線（trigger_dates）:")
    triggers = [(f['trigger_date'], f['tickers'], f['summary_zh']) 
                for f in db['facts'] if f.get('trigger_date')]
    for date, tickers, summary in sorted(triggers):
        print(f"  {date} | {','.join(tickers)} | {summary[:60]}")
    
    # Show by narrative
    narratives = {}
    for f in db['facts']:
        n = f.get('narrative', 'uncategorized')
        if n:
            narratives.setdefault(n, []).append(f)
    
    if narratives:
        print(f"\n📚 敘事線分類:")
        for n, facts in narratives.items():
            print(f"  📖 {n}: {len(facts)} 筆事實")

if __name__ == '__main__':
    run()
