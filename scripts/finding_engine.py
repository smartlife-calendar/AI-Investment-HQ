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

# ─── State Machine ───
# Allowed transitions:
#   open → watching → triggered → closed
#                   ↘ invalidated → closed
#   open → expired (age > max_age_days)
VALID_TRANSITIONS = {
    'open': ['watching', 'triggered', 'invalidated', 'expired'],
    'watching': ['triggered', 'invalidated', 'expired'],
    'triggered': ['closed'],
    'invalidated': ['closed'],
    'expired': ['closed'],
}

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
    
    # ─── Layer 1: Physical quantity ───
    sc = attribution.get('supply_chain') or {}
    physical = None
    if sc:
        pd = sc.get('player_data', {})
        # Extract any physical quantity (capacity, contract price, etc.)
        for k, v in pd.items():
            if isinstance(v, (int, float, str)) and k not in ('source', 'last_verified'):
                physical = {
                    'metric': k,
                    'value': v,
                    'period': sc.get('last_verified', ''),
                    'source': sc.get('source', ''),
                    'url': None
                }
                break  # Take first physical quantity found
    
    # If no physical quantity, quality cannot be 'full'
    quality = attribution['quality']
    missing_data = []
    if not physical:
        missing_data.append(f'{ticker} 無物理量（產能/合約/交期）')
        if quality == 'full':
            quality = 'partial'  # Downgrade: no physical = not full
    if not attribution.get('supply_chain'):
        missing_data.append(f'{ticker} 不在供應鏈資料庫')
    if quality == 'price_only':
        missing_data.append('無新聞來源')
    
    # ─── Layer 5: Time layer — review date ───
    try:
        created = datetime.strptime(date_str, '%Y-%m-%d')
        # Review in 7 trading days (~10 calendar days)
        review_date = (created + timedelta(days=10)).strftime('%Y-%m-%d')
    except ValueError:
        review_date = date_str
    
    # ─── Build direction ───
    chg = signal.get('change_pct') or 0
    direction = signal.get('direction')
    if not direction:
        direction = 'short' if chg < 0 else 'long' if chg > 0 else 'neutral'
    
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
            'direction': direction
        },
        
        # Layer 1: Physical quantity (mandatory field)
        'physical': physical,  # None = price_only downgrade
        
        'attribution': {
            'quality': quality,
            'news': attribution.get('news', []),
            'supply_chain': {
                'sector': sc.get('sector'),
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
            'confidence_pct': None,  # Layer 2: numeric for calibration
            'missing_data': missing_data
        },
        
        # Layer 3: Position sizing (template, Claude/user fills)
        'position': {
            'action': None,  # stop_loss / add / reduce / hold
            'finding_id': make_finding_id(date_str, ticker, seq),
            'ticker': ticker,
            'trigger_price': signal.get('close'),
            'position_pct': None,  # % of portfolio
            'max_loss_pct': None,  # max drawdown %
            'max_loss_usd': None,  # max loss in $
            'note': None
        },
        
        'action': {
            'portfolio_impact': None,  # Claude fills in Stage 4
            'stop_loss': None,
            'next_catalyst': None
        },
        
        'lifecycle': {
            'close_conditions': close_conditions,
            # Layer 5: Time layer
            'review_date': review_date,
            'max_age_days': MAX_FINDING_AGE_DAYS,
            'extend_count': 0,
            'extend_history': [],
            'evidence_trail': [
                {
                    'date': date_str,
                    'event': 'created',
                    'price': signal.get('close'),
                    'note': f'{ticker} {chg:+.2f}% → {signal.get("type")}'
                }
            ]
        },
        
        # Layer 4: Falsification (per-finding, scenarios aggregate these)
        'falsification': {
            'conditions': close_conditions,  # reuse close conditions as falsification
            'note': None  # Human-written: "什麼證據出現就認錯"
        },
        
        'close_report': None  # Layer 2+4: filled on close
    }


# ═══════════════════════════════════════
# Node 5: LIFECYCLE
# ═══════════════════════════════════════

def make_close_report(finding, date_str, condition_label):
    """Generate the mandatory 3-line close report."""
    ticker = finding['signal']['ticker']
    created = finding['created_at']
    original_price = finding['signal'].get('close')
    original_chg = finding['signal'].get('change_pct', 0)
    direction = finding['signal'].get('direction', 'short' if original_chg < 0 else 'long')
    
    # Line 1: What was predicted
    predicted = f"{finding['id']}: {ticker} {direction}"
    for cc in finding['lifecycle'].get('close_conditions', []):
        if cc.get('type') == 'price_below':
            predicted += f" 跌破 ${cc['value']}"
            break
        elif cc.get('type') == 'price_above':
            predicted += f" 站回 ${cc['value']}"
            break
    
    # Line 2: What actually happened
    trail = finding['lifecycle'].get('evidence_trail', [])
    last_price = None
    for e in reversed(trail):
        if e.get('price'):
            last_price = e['price']
            break
    actual = f"{date_str}: {ticker} "
    if last_price:
        actual += f"${last_price}"
    actual += f" ({condition_label})"
    
    # Line 3: Error attribution
    age = days_between(created, date_str)
    direction_correct = (direction == 'short' and last_price and original_price and last_price < original_price) or \
                       (direction == 'long' and last_price and original_price and last_price > original_price)
    
    if direction_correct:
        error_attr = f"方向正確，持續 {age} 天"
    else:
        error_attr = f"方向錯誤（預測 {direction}，實際反向），持續 {age} 天"
    
    mag_error = None
    if last_price and original_price and original_price > 0:
        mag_error = round((last_price - original_price) / original_price * 100, 2)
    
    return {
        'closed_date': date_str,
        'predicted': predicted,
        'actual': actual,
        'error_attribution': error_attr,
        'hit': direction_correct,
        'direction_correct': direction_correct,
        'magnitude_error_pct': mag_error,
        'age_days': age
    }


def transition_state(finding, new_status, date_str, note=''):
    """Transition a finding to a new state, validating the transition."""
    old_status = finding['status']
    valid = VALID_TRANSITIONS.get(old_status, [])
    if new_status not in valid:
        return False  # Invalid transition, skip silently
    
    finding['status'] = new_status
    finding['updated_at'] = date_str
    finding['lifecycle']['evidence_trail'].append({
        'date': date_str,
        'event': f'state:{old_status}→{new_status}',
        'note': note
    })
    return True


def update_existing_findings(findings_db, snapshot):
    """Update active findings with new data, check close conditions.
    
    State machine: open → watching → triggered → closed
                                   ↘ invalidated → closed
    """
    date_str = snapshot.get('date', '')
    transitions = []  # Track all transitions for settlement output
    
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
            
            met = False
            if c_type == 'price_above' and current_price > c_value:
                met = True
            elif c_type == 'price_below' and current_price < c_value:
                met = True
            
            if met:
                condition['consecutive_count'] = condition.get('consecutive_count', 0) + 1
                required = condition.get('consecutive_days', 1)
                
                if condition['consecutive_count'] == 1 and finding['status'] == 'open':
                    # First day meeting condition → watching
                    transition_state(finding, 'watching', date_str,
                                   f'{condition["label"]} (1/{required} 天)')
                    transitions.append({
                        'id': finding['id'], 'ticker': ticker,
                        'from': 'open', 'to': 'watching',
                        'note': condition['label'],
                        'price': current_price
                    })
                
                if condition['consecutive_count'] >= required:
                    # Enough consecutive days → triggered or invalidated
                    result = condition.get('result', 'triggered')
                    old = finding['status']
                    transition_state(finding, result, date_str, condition['label'])
                    finding['lifecycle']['closed_date'] = date_str
                    
                    # Generate close report
                    finding['close_report'] = make_close_report(
                        finding, date_str, condition['label'])
                    
                    transitions.append({
                        'id': finding['id'], 'ticker': ticker,
                        'from': old, 'to': result,
                        'note': condition['label'],
                        'price': current_price,
                        'close_report': finding['close_report']
                    })
            else:
                # Reset consecutive count
                condition['consecutive_count'] = 0
                # If was watching, go back to open
                if finding['status'] == 'watching':
                    transition_state(finding, 'open', date_str, 
                                   f'條件未持續，回到 open')
        
        # 3. Check review_date (Layer 5: Time)
        review_date = finding.get('lifecycle', {}).get('review_date', '')
        extend_count = finding.get('lifecycle', {}).get('extend_count', 0)
        
        if review_date and date_str >= review_date and finding['status'] in ('open', 'watching'):
            if extend_count >= 2:
                # 3rd time → forced close
                old = finding['status']
                transition_state(finding, 'expired', date_str,
                               f'review_date 到期第 {extend_count + 1} 次，強制結案')
                finding['lifecycle']['closed_date'] = date_str
                finding['close_report'] = make_close_report(
                    finding, date_str, f'review_date 到期 {extend_count + 1} 次，強制結案')
                transitions.append({
                    'id': finding['id'], 'ticker': ticker,
                    'from': old, 'to': 'expired',
                    'note': f'review_date 到期（第 {extend_count + 1} 次），強制結案',
                    'close_report': finding['close_report']
                })
            else:
                # Auto-extend by 7 days, record
                new_review = (datetime.strptime(review_date, '%Y-%m-%d') + timedelta(days=7)).strftime('%Y-%m-%d')
                finding['lifecycle']['review_date'] = new_review
                finding['lifecycle']['extend_count'] = extend_count + 1
                finding['lifecycle'].setdefault('extend_history', []).append({
                    'date': date_str,
                    'old_review': review_date,
                    'new_review': new_review,
                    'reason': f'自動展延（第 {extend_count + 1} 次），待人工確認'
                })
                finding['lifecycle']['evidence_trail'].append({
                    'date': date_str,
                    'event': f'extend:{extend_count + 1}',
                    'note': f'review_date {review_date}→{new_review}'
                })
                transitions.append({
                    'id': finding['id'], 'ticker': ticker,
                    'from': finding['status'], 'to': finding['status'],
                    'note': f'review 展延 → {new_review}（第 {extend_count + 1} 次）',
                    'price': current_price
                })
        
        # 4. Check max age expiry (hard limit)
        age = days_between(finding['created_at'], date_str)
        if age > finding['lifecycle']['max_age_days'] and finding['status'] in ('open', 'watching'):
            old = finding['status']
            transition_state(finding, 'expired', date_str,
                           f'超過 {finding["lifecycle"]["max_age_days"]} 天')
            finding['lifecycle']['closed_date'] = date_str
            finding['close_report'] = make_close_report(
                finding, date_str, f'超過 {finding["lifecycle"]["max_age_days"]} 天未結算')
            transitions.append({
                'id': finding['id'], 'ticker': ticker,
                'from': old, 'to': 'expired',
                'note': f'超過 {finding["lifecycle"]["max_age_days"]} 天',
                'close_report': finding['close_report']
            })
    
    # 4. Move closed/triggered/invalidated/expired to archive
    terminal = ('triggered', 'invalidated', 'expired', 'confirmed', 'dismissed')
    still_active = []
    for f in findings_db.get('active', []):
        if f['status'] in terminal:
            findings_db.setdefault('archive', []).append(f)
        else:
            still_active.append(f)
    findings_db['active'] = still_active
    
    # 5. Store transitions for settlement rendering
    findings_db['last_transitions'] = transitions
    
    # 6. Update cumulative stats + calibration (Layer 2)
    archive = findings_db.get('archive', [])
    with_report = [f for f in archive if f.get('close_report')]
    hits = sum(1 for f in with_report if f['close_report'].get('hit'))
    
    # Calibration buckets: group by confidence_pct
    buckets = {'0-20': [0, 0], '20-40': [0, 0], '40-60': [0, 0], 
               '60-80': [0, 0], '80-100': [0, 0]}
    for f in with_report:
        conf = f.get('interpretation', {}).get('confidence_pct')
        if conf is None:
            continue
        if conf < 20: bucket = '0-20'
        elif conf < 40: bucket = '20-40'
        elif conf < 60: bucket = '40-60'
        elif conf < 80: bucket = '60-80'
        else: bucket = '80-100'
        buckets[bucket][0] += 1  # predicted
        if f['close_report'].get('hit'):
            buckets[bucket][1] += 1  # actual hit
    
    calibration = {}
    for k, (predicted, actual) in buckets.items():
        calibration[k] = {
            'predicted': predicted,
            'actual_hit': actual,
            'rate': round(actual / predicted * 100, 1) if predicted > 0 else None
        }
    
    # Physical quantity coverage
    active_with_physical = sum(1 for f in findings_db['active'] if f.get('physical'))
    total_active = len(findings_db['active'])
    
    findings_db.setdefault('stats', {}).update({
        'hit_rate': {
            'total_closed': len(with_report),
            'hits': hits,
            'rate': round(hits / len(with_report) * 100, 1) if with_report else None,
            'last_updated': date_str
        },
        'calibration': calibration,
        'physical_coverage': {
            'with_physical': active_with_physical,
            'total': total_active,
            'rate': round(active_with_physical / total_active * 100, 1) if total_active > 0 else None
        }
    })
    
    return findings_db


# ═══════════════════════════════════════
# Main
# ═══════════════════════════════════════

def render_settlement_section(findings_db):
    """Render Section 1: Yesterday's Finding Settlement Table.
    
    Returns HTML string showing all state transitions that happened.
    """
    transitions = findings_db.get('last_transitions', [])
    active = findings_db.get('active', [])
    hit_rate = findings_db.get('stats', {}).get('hit_rate', {})
    
    html = '<h3>📊 Finding 結算表</h3>\n'
    
    if not transitions:
        # No transitions — show current active status
        html += '<p style="font-size:13px;color:#6b7280">今日無狀態轉換。</p>\n'
    else:
        html += '<table style="width:100%;border-collapse:collapse;font-size:12px;margin:10px 0">\n'
        html += '<tr style="background:#f1f5f9"><th style="padding:6px;text-align:left">Finding ID</th>'
        html += '<th style="padding:6px">前狀態</th><th style="padding:6px">→</th>'
        html += '<th style="padding:6px">新狀態</th><th style="padding:6px">觸發條件</th>'
        html += '<th style="padding:6px">價格</th></tr>\n'
        
        status_color = {
            'open': '#3b82f6', 'watching': '#f59e0b', 'triggered': '#16a34a',
            'invalidated': '#ef4444', 'expired': '#94a3b8',
            'confirmed': '#16a34a', 'dismissed': '#ef4444'
        }
        
        for t in transitions:
            from_c = status_color.get(t['from'], '#374151')
            to_c = status_color.get(t['to'], '#374151')
            price = f"${t['price']}" if t.get('price') else ''
            html += f'<tr><td style="padding:6px;border-top:1px solid #e2e8f0">{t["id"]}</td>'
            html += f'<td style="padding:6px;border-top:1px solid #e2e8f0;text-align:center;color:{from_c}">{t["from"]}</td>'
            html += f'<td style="padding:6px;border-top:1px solid #e2e8f0;text-align:center">→</td>'
            html += f'<td style="padding:6px;border-top:1px solid #e2e8f0;text-align:center;font-weight:700;color:{to_c}">{t["to"]}</td>'
            html += f'<td style="padding:6px;border-top:1px solid #e2e8f0;font-size:11px">{t.get("note","")}</td>'
            html += f'<td style="padding:6px;border-top:1px solid #e2e8f0;text-align:right">{price}</td></tr>\n'
            
            # Close report row if triggered/invalidated
            cr = t.get('close_report')
            if cr:
                html += f'<tr style="background:#fefce8"><td colspan="6" style="padding:4px 6px;font-size:11px;color:#854d0e">'
                html += f'結案：{cr["predicted"]} → {cr["actual"]} → {cr["error_attribution"]}'
                html += f'</td></tr>\n'
        
        html += '</table>\n'
    
    # Active findings summary
    html += f'<p style="font-size:12px;color:#6b7280;margin-top:8px">'
    html += f'追蹤中: {len(active)} findings'
    if hit_rate.get('total_closed'):
        html += f' ｜ 歷史命中率: {hit_rate["hits"]}/{hit_rate["total_closed"]}'
        if hit_rate.get('rate') is not None:
            html += f' ({hit_rate["rate"]}%)'
    html += '</p>\n'
    
    return html


def aggregate_scenario_probability(scenarios, findings_db):
    """Trace scenario probability back to Finding trigger ratios.
    
    Returns updated scenarios with probability_trace showing which 
    Findings contributed to each probability change.
    """
    active = findings_db.get('active', [])
    transitions = findings_db.get('last_transitions', [])
    
    for scenario in scenarios.get('active', scenarios.get('scenarios', [])):
        scenario_id = scenario.get('id', '')
        tickers = scenario.get('tracked_tickers', [])
        conditions = scenario.get('conditions', [])
        
        # Find which Findings relate to this scenario
        related = []
        for f in active:
            ticker = f['signal']['ticker']
            if ticker in tickers or ticker in ('SPY', 'MARKET', 'VIX'):
                related.append({
                    'finding_id': f['id'],
                    'ticker': ticker,
                    'status': f['status'],
                    'direction': f['signal'].get('direction', ''),
                    'change_pct': f['signal'].get('change_pct')
                })
        
        # Find relevant transitions
        relevant_transitions = [t for t in transitions 
                               if t.get('ticker') in tickers 
                               or t.get('ticker') in ('SPY', 'MARKET', 'VIX')]
        
        scenario['probability_trace'] = {
            'related_findings': related,
            'transitions_today': relevant_transitions,
            'finding_count': len(related),
            'triggered_count': sum(1 for r in related if r['status'] in ('triggered', 'watching')),
            'note': f'機率追溯: {len(related)} findings 相關, {sum(1 for r in related if r["status"] in ("triggered", "watching"))} 已觸發/觀察中'
        }
    
    return scenarios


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
