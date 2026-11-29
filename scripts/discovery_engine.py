#!/usr/bin/env python3
"""
discovery_engine.py - The core intelligence logic

This is NOT about tracking known things.
This is about DISCOVERING unknown patterns before the market does.

The discovery loop:
1. DETECT anomaly (price, volume, correlation break, flow divergence)
2. INVESTIGATE why (what changed? who's involved? what event?)
3. CHECK novelty (is the market/news already aware? or are we early?)
4. POSITION (if early: what to buy/sell, how long to watch, what confirms/invalidates)
5. TRACK (monitor the thesis until resolved)

Key principle: The most valuable discoveries are things the market HASN'T priced in yet.
If everyone's already talking about it → it's priced in → low alpha.
If nobody's talking about it but the data shows it → high alpha opportunity.
"""
import json, os, time
from datetime import datetime, timedelta

try:
    import requests
    import yfinance as yf
    import numpy as np
    from xml.etree import ElementTree
except ImportError:
    pass

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, '..', 'data')
DISCOVERIES_DIR = os.path.join(DATA_DIR, 'discoveries')

def load_json(name):
    path = os.path.join(DATA_DIR, name)
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return None

# ═══════════════════════════════════════════════
# STEP 1: DETECT — Find anomalies nobody asked about
# ═══════════════════════════════════════════════

def detect_correlation_breaks():
    """Find pairs that normally move together but suddenly diverge.
    When correlated stocks diverge, one of them is WRONG.
    That's where the opportunity is."""
    
    # Pairs that should be correlated
    CORRELATED_PAIRS = [
        # GPU ecosystem
        ('NVDA', 'AMD', 'GPU 雙雄'),
        ('NVDA', 'TSM', 'GPU 設計 vs 代工'),
        ('NVDA', 'SMCI', 'GPU vs GPU伺服器'),
        ('NVDA', 'VRT', 'GPU vs 散熱'),
        ('AVGO', 'MRVL', 'ASIC 雙雄'),
        # Server chain
        ('SMCI', 'DELL', '伺服器品牌'),
        ('DELL', 'HPE', '企業伺服器'),
        # Semis
        ('ASML', 'LRCX', '半導體設備'),
        ('AMAT', 'KLAC', '半導體設備'),
        ('MU', 'WDC', '記憶體'),
        # Indices
        ('SPY', 'QQQ', '大盤 vs 科技'),
        ('QQQ', 'IWM', '科技 vs 小型股'),
        ('SPY', 'EEM', '美股 vs 新興市場'),
        # Energy
        ('CEG', 'VST', '核能/電力'),
        # Macro
        ('TLT', 'GLD', '公債 vs 黃金'),
        # TW
        ('2330.TW', '2317.TW', '台積電 vs 鴻海'),
        ('2382.TW', '6669.TW', '廣達 vs 緯穎'),
    ]
    
    anomalies = []
    
    for t1, t2, label in CORRELATED_PAIRS:
        try:
            s1 = yf.Ticker(t1).history(period='1mo')
            s2 = yf.Ticker(t2).history(period='1mo')
            
            if s1 is None or s2 is None or len(s1) < 10 or len(s2) < 10:
                continue
            
            # Align dates
            common = s1.index.intersection(s2.index)
            if len(common) < 10:
                continue
            
            r1 = s1.loc[common, 'Close'].pct_change().dropna()
            r2 = s2.loc[common, 'Close'].pct_change().dropna()
            
            if len(r1) < 5:
                continue
            
            # 20-day correlation
            full_corr = float(np.corrcoef(r1.values, r2.values)[0, 1])
            
            # Recent 5-day returns
            ret1_5d = float((s1['Close'].iloc[-1] / s1['Close'].iloc[-6] - 1)) if len(s1) >= 6 else 0
            ret2_5d = float((s2['Close'].iloc[-1] / s2['Close'].iloc[-6] - 1)) if len(s2) >= 6 else 0
            
            divergence = abs(ret1_5d - ret2_5d)
            
            # Flag if normally correlated (>0.5) but recently diverging (>5%)
            if full_corr > 0.4 and divergence > 0.05:
                leader = t1 if ret1_5d > ret2_5d else t2
                lagger = t2 if leader == t1 else t1
                leader_ret = max(ret1_5d, ret2_5d)
                lagger_ret = min(ret1_5d, ret2_5d)
                
                anomalies.append({
                    'type': 'correlation_break',
                    'pair': [t1, t2],
                    'label': label,
                    'correlation': round(full_corr, 3),
                    'divergence_pct': round(divergence * 100, 1),
                    'leader': leader,
                    'leader_ret': round(leader_ret * 100, 1),
                    'lagger': lagger,
                    'lagger_ret': round(lagger_ret * 100, 1),
                    'hypothesis': f'{lagger} 落後 {leader} — 要嘛追上（買 {lagger}），要嘛 {leader} 回來（賣 {leader}）',
                })
            
            time.sleep(0.3)
        except Exception:
            continue
    
    return anomalies

def detect_volume_anomalies():
    """Find stocks with unusual volume but no corresponding news.
    Volume without news = someone knows something you don't."""
    
    baselines = load_json('baselines.json')
    if not baselines:
        return []
    
    anomalies = []
    bl = baselines.get('baselines', {})
    
    for ticker, data in bl.items():
        vol_20 = data.get('avg_volume_20d', 0)
        vol_60 = data.get('avg_volume_60d', 1)
        ret_5d = data.get('return_5d', 0)
        
        if not vol_60 or not vol_20:
            continue
        
        vol_ratio = vol_20 / vol_60
        
        # High volume + small price move = accumulation/distribution
        if vol_ratio > 1.8 and ret_5d is not None and abs(ret_5d) < 0.03:
            anomalies.append({
                'type': 'stealth_accumulation',
                'ticker': ticker,
                'volume_ratio': round(vol_ratio, 2),
                'price_change': round(ret_5d * 100, 1),
                'hypothesis': f'{ticker} 量增價不動 — 有人在悄悄吃貨（或出貨）。方向要看後續突破。',
            })
        
        # Sudden volume dry-up = calm before storm
        elif vol_ratio < 0.4 and vol_60 > 1000000:
            anomalies.append({
                'type': 'volume_dryup',
                'ticker': ticker,
                'volume_ratio': round(vol_ratio, 2),
                'hypothesis': f'{ticker} 成交量急縮至正常的 {vol_ratio:.0%}。暴風雨前的寧靜？大行情前常見量縮。',
            })
    
    return anomalies

def detect_cross_market_signals():
    """Find signals from adjacent markets that predict equity moves.
    Bond market, commodity market, forex often lead stocks."""
    
    signals = []
    
    pairs = [
        # What to check → What it predicts
        ('^TNX', 'TLT', '10Y殖利率', 'spy_direction', 
         '殖利率急升 → 成長股壓力；殖利率急降 → 成長股利多'),
        ('GC=F', 'GLD', '黃金', 'risk_sentiment',
         '黃金急漲 → 避險需求；黃金急跌 → 風險偏好上升'),
        ('DX-Y.NYB', 'UUP', '美元指數', 'em_impact',
         '美元急升 → 新興市場壓力、出口商利空；美元急跌 → 反向'),
        ('CL=F', 'USO', '原油', 'inflation_signal',
         '原油急漲 → 通膨壓力、運輸成本上升；急跌 → 通縮訊號'),
        ('HG=F', 'CPER', '銅', 'growth_signal',
         '銅（Dr. Copper）急漲 → 全球經濟回暖；急跌 → 衰退訊號'),
    ]
    
    for primary, proxy, name, signal_type, interpretation in pairs:
        try:
            ticker = yf.Ticker(proxy)
            hist = ticker.history(period='1mo')
            if hist is None or len(hist) < 10:
                continue
            
            ret_5d = float(hist['Close'].iloc[-1] / hist['Close'].iloc[-6] - 1) if len(hist) >= 6 else 0
            ret_20d = float(hist['Close'].iloc[-1] / hist['Close'].iloc[0] - 1)
            
            if abs(ret_5d) > 0.03:
                direction = '急漲' if ret_5d > 0 else '急跌'
                signals.append({
                    'type': 'cross_market',
                    'asset': name,
                    'ticker': proxy,
                    'ret_5d': round(ret_5d * 100, 1),
                    'ret_20d': round(ret_20d * 100, 1),
                    'signal_type': signal_type,
                    'interpretation': interpretation,
                    'hypothesis': f'{name}{direction} {abs(ret_5d)*100:.1f}% — {interpretation}',
                })
            
            time.sleep(0.3)
        except Exception:
            continue
    
    return signals

def detect_global_tariff_signals():
    """Track tariff impacts globally — NOT just China.
    Trump's tariffs affect EU, Canada, Mexico, Japan, Korea, Taiwan, etc."""
    
    # Country/region ETFs to monitor for tariff impact
    TARIFF_TARGETS = {
        'FXI': {'name': '中國', 'exposure': '對中關稅'},
        'EWJ': {'name': '日本', 'exposure': '汽車/鋼鐵關稅'},
        'EWG': {'name': '德國', 'exposure': '汽車/工業關稅'},
        'EWC': {'name': '加拿大', 'exposure': '能源/農業/鋁鋼關稅'},
        'EWW': {'name': '墨西哥', 'exposure': '汽車/製造業關稅'},
        'EWT': {'name': '台灣', 'exposure': '半導體/電子關稅'},
        'EWY': {'name': '韓國', 'exposure': '半導體/汽車/鋼鐵'},
        'VNM': {'name': '越南', 'exposure': '製造業轉移受益/關稅風險'},
        'INDA': {'name': '印度', 'exposure': '製造業轉移受益'},
        'EWU': {'name': '英國', 'exposure': '金融/製造業關稅'},
    }
    
    signals = []
    
    for etf, info in TARIFF_TARGETS.items():
        try:
            ticker = yf.Ticker(etf)
            hist = ticker.history(period='1mo')
            if hist is None or len(hist) < 6:
                continue
            
            ret_5d = float(hist['Close'].iloc[-1] / hist['Close'].iloc[-6] - 1)
            ret_20d = float(hist['Close'].iloc[-1] / hist['Close'].iloc[0] - 1)
            
            if abs(ret_5d) > 0.03:
                signals.append({
                    'type': 'tariff_impact',
                    'country': info['name'],
                    'etf': etf,
                    'exposure': info['exposure'],
                    'ret_5d': round(ret_5d * 100, 1),
                    'ret_20d': round(ret_20d * 100, 1),
                })
            
            time.sleep(0.3)
        except Exception:
            continue
    
    return signals

# ═══════════════════════════════════════════════
# STEP 1.5: INVESTIGATE — WHY did the anomaly happen?
# ═══════════════════════════════════════════════

def investigate_divergence(discovery):
    """Before calling something an opportunity, find out WHY it diverged.
    If there's a specific catalyst (M&A, earnings, product), it's not an anomaly.
    
    Returns: enriched discovery with catalyst info and validity assessment."""
    
    if discovery['type'] != 'correlation_break':
        return discovery
    
    t1, t2 = discovery['pair']
    leader = discovery['leader']
    lagger = discovery['lagger']
    
    # Check news for BOTH stocks — look for divergence catalyst
    leader_news = _get_stock_headlines(leader, days=5)
    lagger_news = _get_stock_headlines(lagger, days=5)
    
    time.sleep(0.5)
    
    # Catalyst keywords that explain divergence (not an anomaly)
    CATALYST_KEYWORDS = {
        'merger': ['merger', 'acquire', 'acquisition', 'takeover', 'deal', 'merge', 'buy out', 'buyout'],
        'earnings': ['earnings', 'quarterly', 'revenue', 'beat', 'miss', 'guidance', 'outlook', 'forecast'],
        'product': ['launch', 'announce', 'new product', 'unveil', 'release', 'breakthrough'],
        'management': ['CEO', 'resign', 'appoint', 'hire', 'fired', 'step down', 'retire'],
        'regulatory': ['FDA', 'approval', 'ban', 'investigation', 'lawsuit', 'fine', 'settlement'],
        'upgrade_downgrade': ['upgrade', 'downgrade', 'price target', 'rating', 'analyst'],
        'restructure': ['layoff', 'restructur', 'spin off', 'split', 'divest'],
    }
    
    leader_catalysts = _find_catalysts(leader_news, CATALYST_KEYWORDS)
    lagger_catalysts = _find_catalysts(lagger_news, CATALYST_KEYWORDS)
    
    # Assess validity
    investigation = {
        'leader_news_count': len(leader_news),
        'lagger_news_count': len(lagger_news),
        'leader_catalysts': leader_catalysts,
        'lagger_catalysts': lagger_catalysts,
        'leader_headlines': leader_news[:3],
        'lagger_headlines': lagger_news[:3],
    }
    
    # Decision logic
    if leader_catalysts:
        # Leader has specific catalyst → divergence is EXPLAINED
        catalyst_types = ', '.join(leader_catalysts.keys())
        investigation['verdict'] = 'explained_leader'
        investigation['verdict_zh'] = f'{leader} 有獨立催化劑（{catalyst_types}）→ 分歧合理'
        investigation['is_opportunity'] = False
        investigation['reason'] = f'{leader} 因為 {catalyst_types} 而獨立上漲，{lagger} 沒必要跟上'
        discovery['validity'] = 'low'
        discovery['validity_zh'] = f'⚠️ 分歧有原因：{leader} 有 {catalyst_types}'
        
    elif lagger_catalysts:
        # Lagger has bad catalyst → it's falling for a reason
        catalyst_types = ', '.join(lagger_catalysts.keys())
        investigation['verdict'] = 'explained_lagger'
        investigation['verdict_zh'] = f'{lagger} 有利空催化劑（{catalyst_types}）→ 落後有原因'
        investigation['is_opportunity'] = False
        investigation['reason'] = f'{lagger} 因為 {catalyst_types} 而落後，不是被錯殺'
        discovery['validity'] = 'low'
        discovery['validity_zh'] = f'⚠️ 落後有原因：{lagger} 有 {catalyst_types}'
        
    elif len(leader_news) > 15 and len(lagger_news) < 5:
        # Leader getting lots of attention, lagger ignored → narrative divergence
        investigation['verdict'] = 'narrative_shift'
        investigation['verdict_zh'] = f'{leader} 正被熱議（{len(leader_news)}篇），{lagger} 被忽視（{len(lagger_news)}篇）'
        investigation['is_opportunity'] = True  # But need careful entry
        investigation['reason'] = f'敘事轉移中。{lagger} 可能被低估，但也可能是市場在重新定價關係'
        discovery['validity'] = 'medium'
        discovery['validity_zh'] = f'🟡 敘事轉移：{leader} 被熱議，{lagger} 被忽視 → 可能機會但要謹慎'
        
    else:
        # No specific catalyst found → genuine anomaly → potential opportunity
        investigation['verdict'] = 'unexplained'
        investigation['verdict_zh'] = '找不到分歧原因 → 可能是真正的錯價'
        investigation['is_opportunity'] = True
        investigation['reason'] = '沒有明顯催化劑解釋分歧，資金流向差異可能是暫時的'
        discovery['validity'] = 'high'
        discovery['validity_zh'] = '🟢 無催化劑解釋 → 真正的配對機會'
    
    discovery['investigation'] = investigation
    return discovery

def _get_stock_headlines(ticker, days=5):
    """Get recent headlines for a specific stock."""
    try:
        url = f'https://news.google.com/rss/search?q={ticker}+stock+when:{days}d&hl=en-US&gl=US&ceid=US:en'
        resp = requests.get(url, timeout=10)
        if resp.status_code != 200:
            return []
        root = ElementTree.fromstring(resp.content)
        headlines = []
        for item in root.findall('.//item'):
            title = item.find('title')
            if title is not None and title.text:
                headlines.append(title.text)
        return headlines
    except Exception:
        return []

def _find_catalysts(headlines, keyword_map):
    """Find specific catalysts in headlines."""
    found = {}
    for headline in headlines:
        hl = headline.lower()
        for catalyst_type, keywords in keyword_map.items():
            if any(kw in hl for kw in keywords):
                if catalyst_type not in found:
                    found[catalyst_type] = []
                found[catalyst_type].append(headline[:80])
    return found


# ═══════════════════════════════════════════════
# STEP 2: CHECK NOVELTY — Is the market already aware?
# ═══════════════════════════════════════════════

def check_novelty(topic, tickers):
    """Check if our discovery is already in the news.
    If YES → priced in, low alpha
    If NO → we're early, high alpha potential"""
    
    try:
        url = f'https://news.google.com/rss/search?q={topic.replace(" ", "+")}+when:3d&hl=en-US&gl=US&ceid=US:en'
        resp = requests.get(url, timeout=10)
        if resp.status_code != 200:
            return {'articles': 0, 'novelty': 'unknown'}
        
        root = ElementTree.fromstring(resp.content)
        items = root.findall('.//item')
        article_count = len(items)
        
        if article_count == 0:
            return {
                'articles': 0,
                'novelty': 'very_high',
                'novelty_zh': '🟢 極高（市場未察覺）',
                'alpha_potential': 'high',
                'action': '可以布局，但需要設定明確的驗證條件和停損',
            }
        elif article_count < 5:
            return {
                'articles': article_count,
                'novelty': 'high',
                'novelty_zh': '🟡 高（少數人注意到）',
                'alpha_potential': 'medium',
                'action': '仍有先行者優勢，但要快',
            }
        elif article_count < 20:
            return {
                'articles': article_count,
                'novelty': 'medium',
                'novelty_zh': '🟠 中等（正在擴散中）',
                'alpha_potential': 'low',
                'action': '敘事正在形成中，可以跟但不要追高',
            }
        else:
            return {
                'articles': article_count,
                'novelty': 'low',
                'novelty_zh': '🔴 低（已被廣泛報導）',
                'alpha_potential': 'very_low',
                'action': '已 price in，不建議追。反向思考可能更有價值',
            }
    except Exception:
        return {'articles': -1, 'novelty': 'unknown'}

# ═══════════════════════════════════════════════
# STEP 3: POSITION — If early, how to act
# ═══════════════════════════════════════════════

def suggest_position(discovery, novelty):
    """Based on discovery type and novelty, suggest positioning."""
    
    dtype = discovery.get('type', '')
    novel = novelty.get('novelty', 'unknown')
    
    position = {
        'discovery_type': dtype,
        'novelty': novel,
    }
    
    if novel in ('very_high', 'high'):
        # We're early — opportunity exists
        if dtype == 'correlation_break':
            lagger = discovery.get('lagger', '')
            leader = discovery.get('leader', '')
            position.update({
                'strategy_zh': f'配對交易：買 {lagger}（落後者）/ 觀望 {leader}（領先者）',
                'entry': f'等 {lagger} 出現止跌訊號（如日線收紅、量增）',
                'exit': f'相關性回到正常（差距縮小到 2% 以內）或 {discovery.get("divergence_pct", 5)} 天後未收斂',
                'watch_days': min(discovery.get('divergence_pct', 5), 10),
                'risk': f'如果分歧是因為基本面改變（如 {lagger} 失去訂單），追上不會發生',
            })
        elif dtype == 'stealth_accumulation':
            ticker = discovery.get('ticker', '')
            position.update({
                'strategy_zh': f'觀察 {ticker} 突破方向 — 量增價不動通常是大行情前兆',
                'entry': f'{ticker} 突破近期高點（量確認）',
                'exit': '跌破近期低點 = 判斷錯誤',
                'watch_days': 5,
                'risk': '量增也可能是出貨（大戶拋售、散戶接盤）',
            })
        elif dtype == 'cross_market':
            position.update({
                'strategy_zh': f'跨市場套利：{discovery.get("asset", "")} 的變化尚未反映在股票上',
                'entry': '相關股票尚未反應時建倉',
                'exit': '股票跟上或訊號反轉',
                'watch_days': 3,
                'risk': '跨市場傳導有時延遲，有時不傳導',
            })
        elif dtype == 'tariff_impact':
            country = discovery.get('country', '')
            position.update({
                'strategy_zh': f'{country}相關標的可能被低估影響',
                'entry': '相關個股尚未反映國家ETF跌幅時',
                'exit': '消息明朗化或價格追上',
                'watch_days': 7,
                'risk': '關稅政策可能隨時改變（川普一條推文就可能反轉）',
            })
    else:
        position.update({
            'strategy_zh': '已被市場察覺，不建議追。等回調或找其他機會。',
            'entry': '不建議',
            'watch_days': 0,
        })
    
    return position

# ═══════════════════════════════════════════════
# ORCHESTRATOR — Run full discovery pipeline
# ═══════════════════════════════════════════════

def run_discovery():
    """Run the full discovery pipeline."""
    print(f"{'='*60}")
    print(f"🔍 StockIQ 發現引擎")
    print(f"{'='*60}")
    print(f"Time: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}\n")
    
    all_discoveries = []
    
    # Phase 1: Detect anomalies
    print("📡 Phase 1: 偵測異常...")
    
    print("  🔗 相關性斷裂...", flush=True)
    corr_breaks = detect_correlation_breaks()
    print(f"     → {len(corr_breaks)} 組分歧")
    
    print("  📊 量能異常...", flush=True)
    vol_anomalies = detect_volume_anomalies()
    print(f"     → {len(vol_anomalies)} 支異常")
    
    print("  🌍 跨市場訊號...", flush=True)
    cross_signals = detect_cross_market_signals()
    print(f"     → {len(cross_signals)} 個訊號")
    
    print("  🏳️ 全球關稅影響...", flush=True)
    tariff_signals = detect_global_tariff_signals()
    print(f"     → {len(tariff_signals)} 個國家異動")
    
    raw_discoveries = corr_breaks + vol_anomalies + cross_signals + tariff_signals
    
    if not raw_discoveries:
        print("\n✅ 無重大異常。市場正常運作。")
        return []
    
    # Phase 1.5: Investigate WHY — filter false positives
    print(f"\n🔎 Phase 1.5: 調查分歧原因...")
    investigated = []
    for disc in raw_discoveries:
        if disc['type'] == 'correlation_break':
            disc = investigate_divergence(disc)
            validity = disc.get('validity', '?')
            emoji = '🟢' if validity == 'high' else '🟡' if validity == 'medium' else '⚠️'
            print(f"  {emoji} {disc['pair'][0]} vs {disc['pair'][1]}: {disc.get('validity_zh', '')}")
            investigated.append(disc)
        else:
            investigated.append(disc)
    
    raw_discoveries = investigated
    
    # Phase 2: Check novelty for valid discoveries
    # Skip novelty check for low-validity discoveries
    valid_discoveries = [d for d in raw_discoveries 
                        if d.get('validity', 'high') in ('high', 'medium') 
                        or d.get('type') != 'correlation_break']
    invalid_discoveries = [d for d in raw_discoveries 
                          if d.get('validity') == 'low']
    
    if invalid_discoveries:
        print(f"  ⏭️ 跳過 {len(invalid_discoveries)} 個有催化劑解釋的分歧")
    
    print(f"\n📰 Phase 2: 新穎度檢查（{len(valid_discoveries)} 個有效發現）...")
    
    for disc in valid_discoveries:
        # Build search topic for novelty check
        if disc['type'] == 'correlation_break':
            topic = f"{disc['leader']} {disc['lagger']} diverge"
            tickers = disc['pair']
        elif disc['type'] == 'stealth_accumulation':
            topic = f"{disc['ticker']} unusual volume"
            tickers = [disc['ticker']]
        elif disc['type'] == 'cross_market':
            topic = f"{disc['asset']} stock market impact"
            tickers = [disc['ticker']]
        elif disc['type'] == 'tariff_impact':
            topic = f"{disc['country']} tariff stock market"
            tickers = [disc['etf']]
        else:
            topic = str(disc)
            tickers = []
        
        novelty = check_novelty(topic, tickers)
        time.sleep(0.5)
        
        # Phase 3: Position suggestion
        position = suggest_position(disc, novelty)
        
        disc['novelty'] = novelty
        disc['position'] = position
        
        emoji = {'very_high': '🟢', 'high': '🟡', 'medium': '🟠', 'low': '🔴'}.get(
            novelty.get('novelty', ''), '❓')
        
        print(f"  {emoji} {disc.get('hypothesis', disc.get('type', ''))[:60]}")
        print(f"     新穎度：{novelty.get('novelty_zh', '?')} | {position.get('strategy_zh', '')[:50]}")
        
        all_discoveries.append(disc)
    
    # Add invalid discoveries at the end (for record keeping, not action)
    for disc in invalid_discoveries:
        disc['novelty'] = {'novelty': 'n/a', 'novelty_zh': '— 分歧有原因，不適用'}
        disc['position'] = {'strategy_zh': disc.get('validity_zh', '不建議操作'), 'watch_days': 0}
        all_discoveries.append(disc)
    
    # Sort by novelty (most novel first)
    novelty_order = {'very_high': 0, 'high': 1, 'medium': 2, 'low': 3, 'unknown': 4}
    all_discoveries.sort(key=lambda d: novelty_order.get(d.get('novelty', {}).get('novelty', ''), 5))
    
    # Save discoveries
    os.makedirs(DISCOVERIES_DIR, exist_ok=True)
    today = datetime.utcnow().strftime('%Y-%m-%d')
    output = {
        'generated_at': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        'total_discoveries': len(all_discoveries),
        'by_novelty': {
            'very_high': sum(1 for d in all_discoveries if d.get('novelty', {}).get('novelty') == 'very_high'),
            'high': sum(1 for d in all_discoveries if d.get('novelty', {}).get('novelty') == 'high'),
            'medium': sum(1 for d in all_discoveries if d.get('novelty', {}).get('novelty') == 'medium'),
            'low': sum(1 for d in all_discoveries if d.get('novelty', {}).get('novelty') == 'low'),
        },
        'discoveries': all_discoveries,
    }
    
    output_path = os.path.join(DISCOVERIES_DIR, f'{today}.json')
    with open(output_path, 'w') as f:
        json.dump(output, f, indent=2, ensure_ascii=False, default=str)
    
    # Summary
    print(f"\n{'='*60}")
    print(f"📊 發現總結")
    print(f"{'='*60}")
    print(f"總發現: {len(all_discoveries)}")
    print(f"  🟢 極高新穎度（市場未察覺）: {output['by_novelty']['very_high']}")
    print(f"  🟡 高新穎度（少數人知道）: {output['by_novelty']['high']}")
    print(f"  🟠 中等（正在擴散）: {output['by_novelty']['medium']}")
    print(f"  🔴 低（已廣泛報導）: {output['by_novelty']['low']}")
    
    # Highlight actionable discoveries
    actionable = [d for d in all_discoveries 
                  if d.get('novelty', {}).get('novelty') in ('very_high', 'high')]
    
    if actionable:
        print(f"\n🎯 可操作發現（新穎度高）:")
        for d in actionable[:5]:
            print(f"  → {d.get('hypothesis', '')[:70]}")
            pos = d.get('position', {})
            print(f"    策略: {pos.get('strategy_zh', '')[:60]}")
            print(f"    觀察: {pos.get('watch_days', '?')} 天")
    
    return all_discoveries

if __name__ == '__main__':
    run_discovery()
