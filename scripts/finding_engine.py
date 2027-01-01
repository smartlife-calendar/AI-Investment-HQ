#!/usr/bin/env python3
"""
Stage 3: FINDINGS — 發現引擎
從 market_snapshot 偵測異常 → 歸因 → 找矛盾 → 結構化 finding → 生命週期管理

Usage:
    python3 scripts/finding_engine.py

Reads: data/market_snapshot.json, data/macro_context.json, data/supply_chain_db.json, data/scenarios.json
Writes: data/findings_db.json
"""

import json
import os
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

WORKSPACE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(WORKSPACE, 'data')

# ─── Thresholds ───
PRICE_MOVE_THRESHOLD = 2.0      # |change_pct| >= 2%
VOL_SPIKE_THRESHOLD = 1.5       # vol_ratio >= 1.5x
VOL_DRY_THRESHOLD = 0.3         # vol_ratio <= 0.3x
VIX_SPIKE_THRESHOLD = 10.0      # VIX change >= 10%
CONSECUTIVE_DAYS_THRESHOLD = 3   # same direction >= 3 days
MAX_FINDING_AGE_DAYS = 14        # default max age

# ─── Helpers ───

def load_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default if default is not None else {}

def save_json(path, data):
    with open(path, 'w') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

def days_between(date_str_a, date_str_b):
    try:
        a = datetime.strptime(date_str_a, '%Y-%m-%d')
        b = datetime.strptime(date_str_b, '%Y-%m-%d')
        return abs((b - a).days)
    except (ValueError, TypeError):
        return 0

def make_finding_id(date_str, ticker, seq):
    return f"F-{date_str}-{ticker}-{seq:03d}"


# ═══════════════════════════════════════
# Node 1: DETECT
# ═══════════════════════════════════════

def detect_signals(snapshot, scenarios=None):
    """Find anomalies in market data that need explanation."""
    signals = []
    date_str = snapshot.get('date', '')
    
    # 1a. Price moves > threshold
    for ticker, data in snapshot.get('tracked', {}).items():
        chg = data.get('change_pct', 0)
        if abs(chg) >= PRICE_MOVE_THRESHOLD:
            sig = {
                'type': 'price_move',
                'ticker': ticker,
                'change_pct': round(chg, 2),
                'close': data.get('close'),
                'vol_ratio': data.get('vol_ratio'),
                'direction': 'up' if chg > 0 else 'down'
            }
            # Flag if volume is unusual
            vol = data.get('vol_ratio', 1.0)
            if vol >= VOL_SPIKE_THRESHOLD:
                sig['vol_note'] = 'volume_spike'
            elif vol <= VOL_DRY_THRESHOLD:
                sig['vol_note'] = 'volume_dry'
            elif vol < 0.6:
                sig['vol_note'] = 'low_volume'
            signals.append(sig)
    
    # 1b. VIX spike
    vix = snapshot.get('vix', {})
    vix_chg = vix.get('change_pct', 0)
    if abs(vix_chg) >= VIX_SPIKE_THRESHOLD:
        signals.append({
            'type': 'vix_spike',
            'ticker': 'VIX',
            'change_pct': round(vix_chg, 2),
            'close': vix.get('close'),
            'direction': 'up' if vix_chg > 0 else 'down'
        })
    
    # 1c. SPY vs 200MA breach
    spy = snapshot.get('tracked', {}).get('SPY', {})
    vs_200 = spy.get('vs_sma200_pct')
    if vs_200 is not None:
        # Check if recently crossed (we flag if within -2% to -0.5% zone)
        if -3.0 < vs_200 < -0.5:
            signals.append({
                'type': 'sma200_breach',
                'ticker': 'SPY',
                'close': spy.get('close'),
                'sma200': spy.get('sma200'),
                'vs_sma200_pct': vs_200,
                'change_pct': spy.get('change_pct', 0),
                'vol_ratio': spy.get('vol_ratio'),
                'direction': 'below'
            })
    
    # 1d. Broad market decline (>80% of tracked stocks down)
    tracked = snapshot.get('tracked', {})
    down_count = sum(1 for t in tracked.values() if t.get('change_pct', 0) < 0)
    total = len(tracked)
    if total > 0 and down_count / total >= 0.8:
        signals.append({
            'type': 'broad_decline',
            'ticker': 'MARKET',
            'down_ratio': round(down_count / total, 2),
            'down_count': down_count,
            'total': total
        })
    
    # 1e. Scenario threshold touches (from scenarios.json)
    if scenarios:
        for scenario in scenarios.get('active', []):
            for rule in scenario.get('settlement_rules', []):
                # Already evaluated by Stage 2, but we flag close calls
                # (within 5% of threshold)
                pass  # Stage 2 handles this
    
    return signals


# ═══════════════════════════════════════
# Node 2: ATTRIBUTE
# ═══════════════════════════════════════

def fetch_news(ticker, max_results=3):
    """Fetch news from Google News RSS. No API key needed."""
    # Map tickers to search terms
    TICKER_NAMES = {
        'MU': 'Micron', 'NVDA': 'Nvidia', 'AMD': 'AMD',
        'AVGO': 'Broadcom', 'ASML': 'ASML', 'LRCX': 'Lam Research',
        'AMAT': 'Applied Materials', 'TSM': 'TSMC',
        'DELL': 'Dell', 'SMCI': 'Super Micro',
        'COHR': 'Coherent', 'AAOI': 'Applied Optoelectronics',
        'AXTI': 'AXT', 'META': 'Meta', 'AMZN': 'Amazon',
        'MSFT': 'Microsoft', 'CRM': 'Salesforce',
        'CEG': 'Constellation Energy', 'VST': 'Vistra',
        'SPY': 'S&P 500', 'QQQ': 'Nasdaq', 'VIX': 'VIX volatility'
    }
    
    search_term = TICKER_NAMES.get(ticker, ticker)
    url = f'https://news.google.com/rss/search?q={search_term}+stock&hl=en&gl=US&ceid=US:en'
    
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=10) as r:
            tree = ET.fromstring(r.read())
        items = tree.findall('.//item')[:max_results]
        results = []
        for item in items:
            title = item.find('title')
            link = item.find('link')
            pub = item.find('pubDate')
            if title is not None:
                results.append({
                    'title': title.text or '',
                    'link': link.text if link is not None else '',
                    'date': pub.text if pub is not None else ''
                })
        return results
    except Exception as e:
        return []  # Fallback: empty, don't block


def get_supply_chain(ticker, supply_chain_db):
    """Find transmission chain from supply_chain_db."""
    if not supply_chain_db or 'sectors' not in supply_chain_db:
        return None
    
    for sector_name, sector in supply_chain_db['sectors'].items():
        players = sector.get('players', {})
        if ticker in players:
            player = players[ticker]
            return {
                'sector': sector_name,
                'player_data': {k: v for k, v in player.items() 
                               if k not in ('source', 'last_verified')},
                'source': player.get('source', ''),
                'last_verified': player.get('last_verified', ''),
                'market_data': sector.get('market_data', {}),
                'contract_prices': sector.get('contract_prices', {})
            }
    return None


def get_macro_confirmation(macro, signal):
    """Check non-price indicators to confirm/contradict a price signal."""
    if not macro:
        return None
    
    confirmations = []
    contradictions = []
    
    direction = signal.get('direction', 'down')
    
    # Breadth (flat field: breadth_signal)
    breadth_label = macro.get('breadth_signal', macro.get('breadth', {}).get('label', ''))
    if direction == 'down':
        if breadth_label in ('very_weak', 'weak'):
            confirmations.append(f'廣度 {breadth_label} → 全面賣壓確認')
        elif breadth_label in ('strong', 'very_strong'):
            contradictions.append(f'廣度 {breadth_label} → 個股事件非大盤')
    
    # HY spread (flat field: hy_spread_signal)
    hy_status = macro.get('hy_spread_signal', macro.get('hy_spread', {}).get('status', ''))
    if direction == 'down':
        if 'widening' in hy_status:
            confirmations.append('信用利差擴大 → 基本面壓力確認')
        elif 'tightening' in hy_status or 'stable' in hy_status:
            contradictions.append('信用利差正常 → 非信用事件')
    
    # 10Y yield (flat field: us_10y_yield_1w_chg)
    chg = macro.get('us_10y_yield_1w_chg', 0)
    if not isinstance(chg, (int, float)):
        chg = 0
    if direction == 'down' and chg > 0.1:
        confirmations.append(f'10Y 殖利率 +{chg:.2f} → 利率壓力確認')
    
    # DXY (flat field: dxy_1w_chg)
    dxy_chg = macro.get('dxy_1w_chg', 0)
    if not isinstance(dxy_chg, (int, float)):
        dxy_chg = 0
    if direction == 'down' and dxy_chg > 1.0:
        confirmations.append(f'DXY +{dxy_chg:.1f} → 強美元壓力')
    
    return {
        'confirmations': confirmations,
        'contradictions': contradictions
    }


def attribute_signal(signal, supply_chain_db, macro):
    """Full attribution for a single signal."""
    ticker = signal.get('ticker', '')
    
    # 2a. News
    news = []
    if ticker not in ('MARKET', 'VIX'):
        news = fetch_news(ticker)
    elif ticker == 'MARKET':
        news = fetch_news('SPY')
    
    # 2b. Supply chain
    supply_chain = None
    if ticker not in ('MARKET', 'VIX', 'SPY', 'QQQ'):
        supply_chain = get_supply_chain(ticker, supply_chain_db)
    
    # 2c. Macro confirmation
    macro_confirm = get_macro_confirmation(macro, signal)
    
    # Determine attribution quality
    has_news = len(news) > 0
    has_sc = supply_chain is not None
    has_macro = macro_confirm is not None and (
        macro_confirm.get('confirmations') or macro_confirm.get('contradictions'))
    
    if has_news and has_sc and has_macro:
        quality = 'full'
    elif has_news and (has_sc or has_macro):
        quality = 'partial'
    elif has_news:
        quality = 'news_only'
    else:
        quality = 'price_only'
    
    return {
        'quality': quality,
        'news': news,
        'supply_chain': supply_chain,
        'macro_confirmation': macro_confirm
    }


# ═══════════════════════════════════════
# Node 3: CONTRADICT
# ═══════════════════════════════════════

def find_contradictions(signals, snapshot, macro, supply_chain_db):
    """Find signals that contradict each other. The most valuable content."""
    contradictions = []
    
    vix = snapshot.get('vix', {})
    spy = snapshot.get('tracked', {}).get('SPY', {})
    
    # C01: SPY drops but VIX < 20
    spy_down = any(s['ticker'] == 'SPY' and s.get('change_pct', 0) < -1 for s in signals)
    has_broad = any(s['type'] == 'broad_decline' for s in signals)
    vix_close = vix.get('close', 99)
    
    if (spy_down or has_broad) and vix_close < 20:
        contradictions.append({
            'id': 'C01',
            'label': f'SPY 跌但 VIX {vix_close:.1f} < 20',
            'implication': '機械賣壓（稅損/再平衡），非恐慌性拋售',
            'signals': ['broad_decline', 'vix_normal']
        })
    
    # C02: Memory stock drops but HBM contract prices firm
    memory_sc = supply_chain_db.get('sectors', {}).get('memory', {})
    hbm_prices = memory_sc.get('contract_prices', {}).get('hbm3e_8hi', {})
    hbm_trend = hbm_prices.get('trend', '')
    
    mu_signal = next((s for s in signals if s['ticker'] == 'MU'), None)
    if mu_signal and hbm_trend == 'firm':
        contradictions.append({
            'id': 'C02',
            'label': f'MU {mu_signal["change_pct"]:+.1f}% 但 HBM 合約價 firm',
            'implication': '短期超賣 or 市場定價 Q2 風險而非 HBM 供需轉折',
            'signals': ['mu_decline', 'hbm_firm']
        })
    
    # C03: Equipment stocks all drop but WFE forecast up
    equip_tickers = ['ASML', 'AMAT', 'LRCX']
    equip_signals = [s for s in signals if s['ticker'] in equip_tickers]
    equip_sc = supply_chain_db.get('sectors', {}).get('equipment', {})
    wfe = equip_sc.get('wfe_forecast', {})
    wfe_yoy = wfe.get('2027_yoy_pct', 0)
    
    if len(equip_signals) >= 2 and wfe_yoy > 0:
        contradictions.append({
            'id': 'C03',
            'label': f'{len(equip_signals)} 檔設備股下跌但 WFE 預估 +{wfe_yoy}%',
            'implication': '估值修正非需求轉折；看 1 月 earnings 驗證',
            'signals': [f'{s["ticker"]}_{s["change_pct"]:+.1f}' for s in equip_signals]
        })
    
    # C04: SPY below 200MA but credit spread normal
    spy_vs = spy.get('vs_sma200_pct')
    hy_status = (macro or {}).get('hy_spread_signal', (macro or {}).get('hy_spread', {}).get('status', '') if isinstance((macro or {}).get('hy_spread'), dict) else '')
    
    if spy_vs is not None and spy_vs < -1 and 'tightening' in hy_status or 'stable' in hy_status:
        contradictions.append({
            'id': 'C04',
            'label': f'SPY 在 200MA 下方 {spy_vs:+.1f}% 但信用利差正常',
            'implication': '技術面破線但基本面未惡化；可能是假跌破',
            'signals': ['sma200_breach', 'credit_normal']
        })
    
    # C05: Stock drops >5% on low volume
    for s in signals:
        if s.get('change_pct', 0) < -5 and s.get('vol_ratio', 1) < 0.5:
            contradictions.append({
                'id': 'C05',
                'label': f'{s["ticker"]} 跌 {s["change_pct"]:+.1f}% 但量縮 {s["vol_ratio"]:.2f}x',
                'implication': '流動性差導致價格失真，非基本面驅動',
                'signals': [f'{s["ticker"]}_big_drop', 'low_volume']
            })
    
    # C08: Breadth very_weak but VIX < 18
    breadth_label = (macro or {}).get('breadth', {}).get('label', '')
    if breadth_label == 'very_weak' and vix_close < 18:
        contradictions.append({
            'id': 'C08',
            'label': f'廣度 very_weak (全面下跌) 但 VIX {vix_close:.1f} < 18',
            'implication': '市場廣度收縮但波動不升 → 有序修正非恐慌',
            'signals': ['breadth_weak', 'vix_calm']
        })
    
    return contradictions


# ═══════════════════════════════════════
# Node 4: STRUCTURE
# ═══════════════════════════════════════

def create_finding(signal, attribution, contradictions, date_str, seq):
    """Create a structured finding."""
    ticker = signal.get('ticker', 'UNKNOWN')
    
    # Build close conditions (structured, not free text)
    close_conditions = []
    close_price = signal.get('close')
    if close_price and ticker not in ('MARKET', 'VIX'):
        chg = signal.get('change_pct', 0)
        if chg < 0:
            # Recovery condition
            recovery_price = round(close_price * 1.03, 2)
            close_conditions.append({
                'type': 'price_above',
                'ticker': ticker,
                'value': recovery_price,
                'consecutive_days': 2,
                'consecutive_count': 0,
                'result': 'confirmed',
                'label': f'{ticker} >${recovery_price} 連 2 天 → 反彈確認'
            })
            # Continuation condition
            cont_price = round(close_price * 0.97, 2)
            close_conditions.append({
                'type': 'price_below',
                'ticker': ticker,
                'value': cont_price,
                'consecutive_days': 1,
                'consecutive_count': 0,
                'result': 'dismissed',
                'label': f'{ticker} <${cont_price} → 下行確認'
            })
        else:
            # Pullback condition
            pullback_price = round(close_price * 0.97, 2)
            close_conditions.append({
                'type': 'price_below',
                'ticker': ticker,
                'value': pullback_price,
                'consecutive_days': 2,
                'consecutive_count': 0,
                'result': 'dismissed',
                'label': f'{ticker} <${pullback_price} 連 2 天 → 反轉確認'
            })
    
    # Build interpretation placeholder (Claude fills in Stage 4)
    missing_data = []
    if not attribution.get('supply_chain'):
        missing_data.append(f'{ticker} 不在供應鏈資料庫')
    if attribution['quality'] == 'price_only':
        missing_data.append('無新聞來源')
    
    sc = attribution.get('supply_chain') or {}
    physical = {}
    if sc:
        pd = sc.get('player_data', {})
        for k, v in pd.items():
            if isinstance(v, (int, float, str)) and k not in ('source', 'last_verified'):
                physical[k] = v
    
    return {
        'id': make_finding_id(date_str, ticker, seq),
        'created_at': date_str,
        'updated_at': date_str,
        'status': 'open',
        
        'signal': {
            'ticker': ticker,
            'type': signal.get('type', 'unknown'),
            'change_pct': signal.get('change_pct'),
            'close': signal.get('close'),
            'vol_ratio': signal.get('vol_ratio'),
            'vol_note': signal.get('vol_note'),
            'direction': signal.get('direction')
        },
        
        'attribution': {
            'quality': attribution['quality'],
            'news': attribution.get('news', []),
            'supply_chain': {
                'sector': sc.get('sector'),
                'physical_quantities': physical,
                'source': sc.get('source', ''),
                'last_verified': sc.get('last_verified', '')
            } if sc else None,
            'macro_confirmation': attribution.get('macro_confirmation')
        },
        
        'contradictions': [c for c in contradictions 
                          if ticker in str(c.get('signals', []))
                          or c.get('id') in ('C01', 'C04', 'C08')],
        
        'interpretation': {
            'our_view': None,  # Claude fills in Stage 4
            'confidence': None,
            'missing_data': missing_data
        },
        
        'action': {
            'portfolio_impact': None,  # Claude fills in Stage 4
            'stop_loss': None,
            'next_catalyst': None
        },
        
        'lifecycle': {
            'close_conditions': close_conditions,
            'next_check': date_str,  # will be set to next trading day
            'max_age_days': MAX_FINDING_AGE_DAYS,
            'evidence_trail': [
                {
                    'date': date_str,
                    'event': 'created',
                    'price': signal.get('close'),
                    'note': f'{ticker} {signal.get("change_pct", 0):+.2f}% → {signal.get("type")}'
                }
            ]
        }
    }


# ═══════════════════════════════════════
# Node 5: LIFECYCLE
# ═══════════════════════════════════════

def update_existing_findings(findings_db, snapshot):
    """Update active findings with new data, check close conditions."""
    date_str = snapshot.get('date', '')
    closed_findings = []
    
    for finding in findings_db.get('active', []):
        ticker = finding['signal']['ticker']
        current = snapshot.get('tracked', {}).get(ticker, {})
        
        if not current and ticker not in ('MARKET', 'VIX'):
            continue
        
        current_price = current.get('close') if current else None
        
        # 1. Append evidence
        finding['lifecycle']['evidence_trail'].append({
            'date': date_str,
            'event': 'daily_update',
            'price': current_price,
            'change': current.get('change_pct')
        })
        finding['updated_at'] = date_str
        
        # 2. Check close conditions
        for condition in finding['lifecycle'].get('close_conditions', []):
            if current_price is None:
                continue
            
            c_type = condition.get('type')
            c_value = condition.get('value')
            
            triggered = False
            if c_type == 'price_above' and current_price > c_value:
                triggered = True
            elif c_type == 'price_below' and current_price < c_value:
                triggered = True
            
            if triggered:
                # Check consecutive days
                if 'consecutive_days' in condition:
                    condition['consecutive_count'] = condition.get('consecutive_count', 0) + 1
                    if condition['consecutive_count'] >= condition['consecutive_days']:
                        finding['status'] = condition['result']
                        finding['lifecycle']['closed_date'] = date_str
                        finding['lifecycle']['evidence_trail'].append({
                            'date': date_str,
                            'event': 'closed',
                            'note': condition['label']
                        })
                else:
                    finding['status'] = condition['result']
                    finding['lifecycle']['closed_date'] = date_str
                    finding['lifecycle']['evidence_trail'].append({
                        'date': date_str,
                        'event': 'closed',
                        'note': condition['label']
                    })
            else:
                # Reset consecutive count
                if 'consecutive_days' in condition:
                    condition['consecutive_count'] = 0
        
        # 3. Check expiry
        age = days_between(finding['created_at'], date_str)
        if age > finding['lifecycle']['max_age_days'] and finding['status'] == 'open':
            finding['status'] = 'expired'
            finding['lifecycle']['closed_date'] = date_str
            finding['lifecycle']['evidence_trail'].append({
                'date': date_str,
                'event': 'expired',
                'note': f'超過 {finding["lifecycle"]["max_age_days"]} 天未結算'
            })
    
    # 4. Move closed to archive
    still_open = []
    for f in findings_db.get('active', []):
        if f['status'] == 'open':
            still_open.append(f)
        else:
            findings_db.setdefault('archive', []).append(f)
    findings_db['active'] = still_open
    
    return findings_db


# ═══════════════════════════════════════
# Main
# ═══════════════════════════════════════

def main():
    print('🔍 Stage 3: FINDINGS — Finding Engine')
    
    # Load inputs
    snapshot = load_json(os.path.join(DATA_DIR, 'market_snapshot.json'))
    macro = load_json(os.path.join(DATA_DIR, 'macro_context.json'))
    supply_chain = load_json(os.path.join(DATA_DIR, 'supply_chain_db.json'))
    scenarios = load_json(os.path.join(DATA_DIR, 'scenarios.json'))
    findings_db = load_json(os.path.join(DATA_DIR, 'findings_db.json'), 
                           {'active': [], 'archive': [], 'stats': {}})
    
    # Validate: snapshot must exist and be fresh
    if not snapshot.get('date'):
        print('  ❌ No market snapshot — Stage 1 must run first')
        sys.exit(1)
    
    date_str = snapshot['date']
    print(f'  📅 Date: {date_str}')
    
    # ─── Node 1: DETECT ───
    print('  🔎 Node 1: Detecting signals...')
    signals = detect_signals(snapshot, scenarios)
    print(f'     Found {len(signals)} signals:')
    for s in signals:
        extra = f' (vol: {s.get("vol_note", "normal")})' if s.get('vol_note') else ''
        if s['type'] == 'price_move':
            print(f'     • {s["ticker"]} {s["change_pct"]:+.2f}% → ${s["close"]}{extra}')
        elif s['type'] == 'broad_decline':
            print(f'     • MARKET {s["down_count"]}/{s["total"]} 下跌')
        elif s['type'] == 'sma200_breach':
            print(f'     • SPY 在 200MA 下方 {s["vs_sma200_pct"]:+.2f}%')
        else:
            print(f'     • {s["ticker"]} {s["type"]}')
    
    # ─── Node 2: ATTRIBUTE ───
    print('  📰 Node 2: Attributing causes...')
    attributions = {}
    for s in signals:
        ticker = s.get('ticker', 'UNKNOWN')
        if ticker in attributions:
            continue  # Don't fetch news twice for same ticker
        attr = attribute_signal(s, supply_chain, macro)
        attributions[ticker] = attr
        news_count = len(attr.get('news', []))
        sc_status = '✓' if attr.get('supply_chain') else '✗'
        macro_status = '✓' if attr.get('macro_confirmation') else '✗'
        print(f'     • {ticker}: {attr["quality"]} (news:{news_count}, sc:{sc_status}, macro:{macro_status})')
    
    # ─── Node 3: CONTRADICT ───
    print('  ⚡ Node 3: Finding contradictions...')
    contradictions = find_contradictions(signals, snapshot, macro, supply_chain)
    if contradictions:
        for c in contradictions:
            print(f'     • {c["id"]}: {c["label"]}')
            print(f'       → {c["implication"]}')
    else:
        print('     (no contradictions found)')
    
    # ─── Node 4: STRUCTURE ───
    print('  📝 Node 4: Creating findings...')
    
    # Check which tickers already have open findings
    existing_tickers = {f['signal']['ticker'] for f in findings_db.get('active', [])}
    
    seq = 1
    new_findings = []
    for s in signals:
        ticker = s.get('ticker', 'UNKNOWN')
        
        # Skip if already tracking this ticker (update happens in Node 5)
        if ticker in existing_tickers:
            print(f'     • {ticker}: already tracked, skip (will update in Node 5)')
            continue
        
        attr = attributions.get(ticker, {'quality': 'price_only', 'news': []})
        finding = create_finding(s, attr, contradictions, date_str, seq)
        new_findings.append(finding)
        seq += 1
        print(f'     • {finding["id"]}: {ticker} {s.get("change_pct",0):+.2f}% [{attr["quality"]}]')
    
    findings_db['active'].extend(new_findings)
    
    # ─── Node 5: LIFECYCLE ───
    print('  🔄 Node 5: Updating existing findings...')
    pre_count = len(findings_db['active'])
    findings_db = update_existing_findings(findings_db, snapshot)
    post_count = len(findings_db['active'])
    archived = pre_count - post_count + len(new_findings)
    if archived > 0:
        print(f'     Archived {archived} findings')
    print(f'     Active: {post_count}, Archive: {len(findings_db.get("archive", []))}')
    
    # ─── Update stats ───
    findings_db['stats'] = {
        'last_run': date_str,
        'total_created': len(findings_db.get('archive', [])) + len(findings_db['active']),
        'active_count': len(findings_db['active']),
        'archive_count': len(findings_db.get('archive', [])),
        'attribution_quality': {
            'full': sum(1 for f in findings_db['active'] if f['attribution']['quality'] == 'full'),
            'partial': sum(1 for f in findings_db['active'] if f['attribution']['quality'] == 'partial'),
            'news_only': sum(1 for f in findings_db['active'] if f['attribution']['quality'] == 'news_only'),
            'price_only': sum(1 for f in findings_db['active'] if f['attribution']['quality'] == 'price_only'),
        }
    }
    
    # Save
    save_json(os.path.join(DATA_DIR, 'findings_db.json'), findings_db)
    db_size = os.path.getsize(os.path.join(DATA_DIR, 'findings_db.json'))
    print(f'  💾 findings_db.json ({db_size:,} bytes)')
    
    # ─── QA ───
    print('  🔍 Stage 3 QA:')
    warnings = 0
    
    # QA1: Every >2% mover should have a finding
    big_movers = [s['ticker'] for s in signals if s['type'] == 'price_move']
    tracked_tickers = {f['signal']['ticker'] for f in findings_db['active']}
    untracked = [t for t in big_movers if t not in tracked_tickers]
    if untracked:
        print(f'     ⚠️ Big movers without findings: {untracked}')
        warnings += 1
    
    # QA2: No findings with quality=price_only for >3 days
    for f in findings_db['active']:
        if f['attribution']['quality'] == 'price_only':
            age = days_between(f['created_at'], date_str)
            if age > 3:
                print(f'     ⚠️ {f["id"]} is price_only for {age} days — needs attribution')
                warnings += 1
    
    # QA3: At least 1 contradiction should be found if >5 signals
    if len(signals) >= 5 and not contradictions:
        print(f'     ⚠️ {len(signals)} signals but 0 contradictions — review rules')
        warnings += 1
    
    if warnings == 0:
        print('     ✅ QA passed')
    else:
        print(f'     ⚠️ QA passed with {warnings} warnings')
    
    print(f'\n✅ Stage 3 complete. {len(new_findings)} new findings, {len(contradictions)} contradictions')


if __name__ == '__main__':
    main()
