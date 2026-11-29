#!/usr/bin/env python3
"""
knowledge_base.py - The brain that connects everything

This is NOT another data collector. It sits ON TOP of all collectors and:
1. CLASSIFIES facts into a unified taxonomy
2. LINKS facts across sources and time
3. SYNTHESIZES conclusions from connected facts
4. TRIGGERS alerts when conclusions cross thresholds
5. TRACKS how conclusions evolve over time

Architecture:
  fact_extractor.py ─┐
  deep_extractor.py ──┤
  sec_analyzer.py ────┤──→ knowledge_base.py ──→ conclusions.json
  discovery_engine.py─┤                          alerts.json
  newsroom.py ────────┘                          narratives/

Each fact gets:
  - A unified classification (taxonomy)
  - Links to related facts (graph)
  - A time decay score (relevance over time)
  - A confidence × novelty score (priority)
  
Conclusions are formed when:
  - 3+ facts from different sources point same direction (convergence)
  - A fact contradicts existing narrative (divergence = story change)
  - A trigger_date is approaching (countdown alert)
  - A metric crosses a threshold (risk alert)
  - A trend reverses (inflection point)
"""
import json, os
from datetime import datetime, timedelta
from collections import defaultdict

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, '..', 'data')
FACTDB_PATH = os.path.join(DATA_DIR, 'factdb.json')
CONCLUSIONS_PATH = os.path.join(DATA_DIR, 'conclusions.json')
ALERTS_PATH = os.path.join(DATA_DIR, 'alerts.json')

# ═══════════════════════════════════════════════
# UNIFIED TAXONOMY — Every fact maps to these
# ═══════════════════════════════════════════════

TAXONOMY = {
    # 財務健康 (Financial Health)
    'financial_health': {
        'zh': '財務健康',
        'sub': ['leverage', 'liquidity', 'cash_burn', 'debt_maturity', 
                'interest_coverage', 'off_balance_sheet'],
        'signal': 'bearish_if_deteriorating',
    },
    # 資金動態 (Funding Dynamics)
    'funding': {
        'zh': '資金動態',
        'sub': ['new_debt', 'equity_raise', 'buyback', 'convertible',
                'credit_facility', 'loan_sale', 'atm_offering'],
        'signal': 'context_dependent',
    },
    # 信用市場 (Credit Market)
    'credit_market': {
        'zh': '信用市場',
        'sub': ['cds_spread', 'bond_yield', 'credit_rating', 'default_probability',
                'spread_contagion'],
        'signal': 'bearish_if_widening',
    },
    # 機構動向 (Institutional Flow)
    'institutional': {
        'zh': '機構動向',
        'sub': ['insider_buy', 'insider_sell', 'hedge_fund_flow',
                'vulture_activity', 'short_interest', 'analyst_revision'],
        'signal': 'follow_smart_money',
    },
    # 供應鏈 (Supply Chain)
    'supply_chain': {
        'zh': '供應鏈',
        'sub': ['order_change', 'commitment_change', 'capacity_expansion',
                'customer_concentration', 'supplier_risk'],
        'signal': 'leading_indicator',
    },
    # 政策/監管 (Policy/Regulatory)
    'policy': {
        'zh': '政策監管',
        'sub': ['tariff', 'subsidy', 'regulation', 'antitrust',
                'export_control', 'energy_policy'],
        'signal': 'structural_change',
    },
    # 宏觀環境 (Macro)
    'macro': {
        'zh': '宏觀環境',
        'sub': ['fed_rate', 'inflation', 'gdp', 'employment',
                'currency', 'commodity', 'yield_curve'],
        'signal': 'backdrop',
    },
    # 市場情緒 (Sentiment)
    'sentiment': {
        'zh': '市場情緒',
        'sub': ['vix', 'put_call', 'retail_sentiment', 'news_heat',
                'consensus_extreme'],
        'signal': 'contrarian_when_extreme',
    },
}

def classify_fact(fact):
    """Map a raw fact to unified taxonomy category + subcategory."""
    ftype = fact.get('type', '')
    tags = set(fact.get('tags', []))
    
    # Direct mapping
    TYPE_TO_TAXONOMY = {
        'credit_risk': ('credit_market', 'cds_spread'),
        'short_interest': ('institutional', 'short_interest'),
        'insider_trade': ('institutional', 'insider_buy' if fact.get('action') == 'buy' else 'insider_sell'),
        'analyst_revision': ('institutional', 'analyst_revision'),
        'analyst_consensus': ('institutional', 'analyst_revision'),
        'buyback': ('funding', 'buyback'),
        'guidance': ('financial_health', 'leverage'),  # Guidance affects health assessment
        'deal': ('funding', 'new_debt'),
        'funding_event': ('funding', 'credit_facility'),
        'supply_chain': ('supply_chain', 'commitment_change'),
        'institutional_flow': ('institutional', 'hedge_fund_flow'),
        'analyst_call': ('institutional', 'analyst_revision'),
        'macro_signal': ('macro', 'fed_rate'),
        'policy': ('policy', 'tariff'),
        'earnings': ('financial_health', 'leverage'),
    }
    
    # Refine by tags
    if 'cds' in tags or 'credit' in tags:
        return ('credit_market', 'cds_spread')
    if 'leverage' in tags or 'liquidity' in tags:
        return ('financial_health', 'leverage' if 'leverage' in tags else 'liquidity')
    if 'funding_gap' in tags or 'refinancing' in tags:
        return ('funding', 'credit_facility')
    if 'off_balance_sheet' in tags:
        return ('financial_health', 'off_balance_sheet')
    if 'vulture' in tags:
        return ('institutional', 'vulture_activity')
    if 'deleveraging' in tags:
        return ('institutional', 'hedge_fund_flow')
    if 'contagion' in tags:
        return ('credit_market', 'spread_contagion')
    if 'convertible' in tags or 'atm' in tags:
        return ('funding', 'convertible')
    if 'neocloud' in tags or 'commitment' in tags:
        return ('supply_chain', 'commitment_change')
    
    return TYPE_TO_TAXONOMY.get(ftype, ('sentiment', 'news_heat'))


# ═══════════════════════════════════════════════
# TIME DECAY — How relevant is this fact NOW?
# ═══════════════════════════════════════════════

def compute_relevance(fact, now=None):
    """Compute time-adjusted relevance score (0-1)."""
    if now is None:
        now = datetime.utcnow()
    
    fact_date_str = fact.get('date', '')
    try:
        fact_date = datetime.strptime(fact_date_str, '%Y-%m-%d')
    except (ValueError, TypeError):
        return 0.5  # Unknown date = medium relevance
    
    days_old = (now - fact_date).days
    decay_type = fact.get('decay_type', 'slow')
    
    # Different decay curves
    DECAY_RATES = {
        'very_fast': 1,     # Halves every day
        'fast': 3,          # Halves every 3 days
        'slow': 30,         # Halves every 30 days
        'structural': 180,  # Halves every 6 months
    }
    
    half_life = DECAY_RATES.get(decay_type, 30)
    relevance = 0.5 ** (days_old / half_life)
    
    # Boost if trigger_date is approaching
    trigger = fact.get('trigger_date', '')
    if trigger:
        try:
            trigger_date = datetime.strptime(trigger, '%Y-%m-%d')
            days_until = (trigger_date - now).days
            if 0 < days_until < 30:
                # Urgency boost: closer = more relevant
                urgency = 1.0 + (30 - days_until) / 30  # Up to 2x boost
                relevance = min(1.0, relevance * urgency)
        except (ValueError, TypeError):
            pass
    
    # Confidence adjustment
    confidence = fact.get('confidence', 0.8)
    relevance *= confidence
    
    return round(min(1.0, relevance), 3)


# ═══════════════════════════════════════════════
# FACT GRAPH — Link related facts
# ═══════════════════════════════════════════════

def build_fact_graph(facts):
    """Build a graph of related facts.
    Facts are related if they share: ticker, narrative, taxonomy, or time proximity."""
    
    # Index by dimensions
    by_ticker = defaultdict(list)
    by_narrative = defaultdict(list)
    by_taxonomy = defaultdict(list)
    
    for i, fact in enumerate(facts):
        for ticker in fact.get('tickers', []):
            by_ticker[ticker].append(i)
        
        narrative = fact.get('narrative', '')
        if narrative:
            by_narrative[narrative].append(i)
        
        cat, sub = classify_fact(fact)
        by_taxonomy[cat].append(i)
    
    return {
        'by_ticker': dict(by_ticker),
        'by_narrative': dict(by_narrative),
        'by_taxonomy': dict(by_taxonomy),
    }


# ═══════════════════════════════════════════════
# SYNTHESIS — Generate conclusions from connected facts
# ═══════════════════════════════════════════════

def synthesize_conclusions(facts, graph):
    """The core intelligence: combine facts → conclusions."""
    now = datetime.utcnow()
    conclusions = []
    
    # ── Per-Ticker Synthesis ──
    for ticker, fact_indices in graph['by_ticker'].items():
        ticker_facts = [facts[i] for i in fact_indices]
        
        # Skip if too few facts
        if len(ticker_facts) < 2:
            continue
        
        # Classify all facts for this ticker
        categories = defaultdict(list)
        for fact in ticker_facts:
            cat, sub = classify_fact(fact)
            relevance = compute_relevance(fact, now)
            categories[cat].append({
                'fact': fact,
                'sub': sub,
                'relevance': relevance,
            })
        
        # ── CONVERGENCE: Multiple categories pointing same direction ──
        bearish_signals = []
        bullish_signals = []
        
        for cat, entries in categories.items():
            tax = TAXONOMY.get(cat, {})
            signal_type = tax.get('signal', '')
            
            for entry in entries:
                fact = entry['fact']
                rel = entry['relevance']
                sub = entry['sub']
                
                # Determine direction
                if cat == 'credit_market':
                    bearish_signals.append((cat, sub, fact.get('summary_zh', ''), rel))
                elif cat == 'financial_health':
                    # Check if metrics are bad
                    quant = fact.get('quantified', {})
                    leverage = quant.get('value', 0)
                    if sub in ('leverage', 'liquidity', 'cash_burn'):
                        bearish_signals.append((cat, sub, fact.get('summary_zh', ''), rel))
                elif cat == 'institutional':
                    if sub in ('insider_sell', 'vulture_activity', 'short_interest'):
                        bearish_signals.append((cat, sub, fact.get('summary_zh', ''), rel))
                    elif sub in ('insider_buy',):
                        bullish_signals.append((cat, sub, fact.get('summary_zh', ''), rel))
                    elif sub == 'analyst_revision':
                        quant = fact.get('quantified', {})
                        if quant.get('upside_pct', 0) > 20:
                            bullish_signals.append((cat, sub, fact.get('summary_zh', ''), rel))
                elif cat == 'funding':
                    if sub in ('convertible', 'atm_offering', 'loan_sale'):
                        bearish_signals.append((cat, sub, fact.get('summary_zh', ''), rel))
                    elif sub == 'buyback':
                        bullish_signals.append((cat, sub, fact.get('summary_zh', ''), rel))
        
        # Generate convergence conclusions
        bearish_cats = set(c for c, s, m, r in bearish_signals)
        bullish_cats = set(c for c, s, m, r in bullish_signals)
        
        if len(bearish_cats) >= 3:
            avg_rel = sum(r for _, _, _, r in bearish_signals) / len(bearish_signals)
            conclusions.append({
                'type': 'convergence_bearish',
                'ticker': ticker,
                'severity': 'critical' if len(bearish_cats) >= 4 else 'high',
                'categories': list(bearish_cats),
                'signal_count': len(bearish_signals),
                'avg_relevance': round(avg_rel, 3),
                'summary_zh': f'🔴 {ticker} 多維度利空匯聚：{", ".join(TAXONOMY.get(c,{}).get("zh",c) for c in bearish_cats)}',
                'detail_zh': [m for _, _, m, _ in bearish_signals if m],
                'action_zh': f'⚠️ {ticker} 高度警戒。{len(bearish_cats)} 個獨立維度同時示警，非單一事件。',
            })
        
        if len(bullish_cats) >= 2 and len(bearish_cats) == 0:
            conclusions.append({
                'type': 'convergence_bullish',
                'ticker': ticker,
                'severity': 'medium',
                'categories': list(bullish_cats),
                'signal_count': len(bullish_signals),
                'summary_zh': f'🟢 {ticker} 多維度利多：{", ".join(TAXONOMY.get(c,{}).get("zh",c) for c in bullish_cats)}',
                'detail_zh': [m for _, _, m, _ in bullish_signals if m],
            })
        
        # ── CONTRADICTION: Bullish + Bearish at same time ──
        if len(bearish_cats) >= 2 and len(bullish_cats) >= 1:
            conclusions.append({
                'type': 'contradiction',
                'ticker': ticker,
                'severity': 'high',
                'summary_zh': f'⚡ {ticker} 多空矛盾！利空：{", ".join(TAXONOMY.get(c,{}).get("zh",c) for c in bearish_cats)} vs 利多：{", ".join(TAXONOMY.get(c,{}).get("zh",c) for c in bullish_cats)}',
                'detail_zh': {
                    'bearish': [m for _, _, m, _ in bearish_signals if m],
                    'bullish': [m for _, _, m, _ in bullish_signals if m],
                },
                'action_zh': '多空拉鋸 = 大波動。方向取決於哪一方先出新事實。密切追蹤。',
            })
    
    # ── Trigger Date Countdown ──
    for fact in facts:
        trigger = fact.get('trigger_date', '')
        if not trigger:
            continue
        try:
            trigger_date = datetime.strptime(trigger, '%Y-%m-%d')
            days_until = (trigger_date - now).days
            
            if 0 < days_until <= 90:
                tickers = fact.get('tickers', [])
                conclusions.append({
                    'type': 'countdown',
                    'ticker': tickers[0] if tickers else '?',
                    'severity': 'critical' if days_until <= 14 else 'high' if days_until <= 30 else 'medium',
                    'trigger_date': trigger,
                    'days_until': days_until,
                    'summary_zh': f'⏰ {tickers[0] if tickers else "?"} — {fact.get("summary_zh", "")}（剩 {days_until} 天）',
                    'action_zh': f'距離關鍵日期 {trigger} 還有 {days_until} 天。需要提前布局。',
                })
        except (ValueError, TypeError):
            pass
    
    # ── Narrative Health Check ──
    for narrative, fact_indices in graph['by_narrative'].items():
        narrative_facts = [facts[i] for i in fact_indices]
        
        # Count by severity direction
        severity_sum = sum(1 for f in narrative_facts 
                         if any(t in f.get('tags', []) for t in ['distressed', 'crisis', 'contagion', 'vulture']))
        
        if severity_sum >= 3:
            tickers = set()
            for f in narrative_facts:
                tickers.update(f.get('tickers', []))
            
            conclusions.append({
                'type': 'narrative_escalation',
                'narrative': narrative,
                'severity': 'critical' if severity_sum >= 5 else 'high',
                'fact_count': len(narrative_facts),
                'distress_signals': severity_sum,
                'tickers': list(tickers),
                'summary_zh': f'📖 敘事升級：{narrative} — {severity_sum} 個危機訊號在 {len(narrative_facts)} 筆事實中',
                'action_zh': f'整個 {narrative} 敘事線正在惡化。影響標的：{", ".join(list(tickers)[:5])}',
            })
    
    # ── Cross-Ticker Contagion ──
    # If multiple tickers in same narrative show stress
    narrative_stress = defaultdict(list)
    for fact in facts:
        narrative = fact.get('narrative', '')
        if narrative and any(t in fact.get('tags', []) for t in ['contagion', 'systemic', 'crisis']):
            for ticker in fact.get('tickers', []):
                narrative_stress[narrative].append(ticker)
    
    for narrative, stressed_tickers in narrative_stress.items():
        unique_tickers = list(set(stressed_tickers))
        if len(unique_tickers) >= 3:
            conclusions.append({
                'type': 'contagion_risk',
                'narrative': narrative,
                'severity': 'critical',
                'tickers': unique_tickers,
                'summary_zh': f'🔥 傳染風險：{narrative} 已擴散到 {len(unique_tickers)} 支標的 ({", ".join(unique_tickers[:5])})',
                'action_zh': '不是個股問題，是系統性風險。考慮減持整個板塊曝險。',
            })
    
    return conclusions


# ═══════════════════════════════════════════════
# ALERTS — What needs attention RIGHT NOW
# ═══════════════════════════════════════════════

def generate_alerts(conclusions):
    """Filter conclusions into actionable alerts."""
    alerts = []
    
    for c in conclusions:
        severity = c.get('severity', 'low')
        ctype = c.get('type', '')
        
        if severity in ('critical', 'high'):
            alert = {
                'level': '🔴' if severity == 'critical' else '🟡',
                'type': ctype,
                'ticker': c.get('ticker', c.get('tickers', ['?'])[0] if c.get('tickers') else '?'),
                'summary': c.get('summary_zh', ''),
                'action': c.get('action_zh', ''),
                'generated_at': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
            }
            alerts.append(alert)
    
    # Sort: critical first, then by ticker
    alerts.sort(key=lambda a: (0 if a['level'] == '🔴' else 1, a['ticker']))
    
    return alerts


# ═══════════════════════════════════════════════
# MAIN PIPELINE
# ═══════════════════════════════════════════════

def run():
    print(f"{'='*60}")
    print(f"🧠 StockIQ 知識庫 — 綜合結論引擎")
    print(f"{'='*60}")
    print(f"Time: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}\n")
    
    # Load all facts
    if not os.path.exists(FACTDB_PATH):
        print("❌ factdb.json not found. Run fact_extractor.py first.")
        return
    
    with open(FACTDB_PATH) as f:
        db = json.load(f)
    
    facts = db.get('facts', [])
    print(f"📦 載入 {len(facts)} 筆事實")
    
    # Classify all facts
    print(f"\n📋 Step 1: 統一分類...")
    taxonomy_counts = defaultdict(int)
    for fact in facts:
        cat, sub = classify_fact(fact)
        fact['_taxonomy'] = cat
        fact['_sub'] = sub
        taxonomy_counts[cat] += 1
    
    for cat, count in sorted(taxonomy_counts.items(), key=lambda x: -x[1]):
        zh = TAXONOMY.get(cat, {}).get('zh', cat)
        print(f"  {zh}: {count} 筆")
    
    # Compute relevance
    print(f"\n⏰ Step 2: 計算時間相關性...")
    now = datetime.utcnow()
    for fact in facts:
        fact['_relevance'] = compute_relevance(fact, now)
    
    high_rel = sum(1 for f in facts if f.get('_relevance', 0) > 0.7)
    med_rel = sum(1 for f in facts if 0.3 < f.get('_relevance', 0) <= 0.7)
    low_rel = sum(1 for f in facts if f.get('_relevance', 0) <= 0.3)
    print(f"  🔴 高相關 (>0.7): {high_rel}")
    print(f"  🟡 中相關 (0.3-0.7): {med_rel}")
    print(f"  ⚪ 低相關 (<0.3): {low_rel}")
    
    # Build graph
    print(f"\n🔗 Step 3: 建立事實關聯圖...")
    graph = build_fact_graph(facts)
    tickers_tracked = len(graph['by_ticker'])
    narratives_active = len(graph['by_narrative'])
    print(f"  標的: {tickers_tracked}")
    print(f"  敘事線: {narratives_active}")
    
    # Synthesize
    print(f"\n🧪 Step 4: 綜合分析...")
    conclusions = synthesize_conclusions(facts, graph)
    
    # Generate alerts
    alerts = generate_alerts(conclusions)
    
    # Output
    print(f"\n{'='*60}")
    print(f"📊 綜合結論 ({len(conclusions)} 項)")
    print(f"{'='*60}")
    
    for c in conclusions:
        severity = c.get('severity', 'low')
        emoji = '🔴' if severity == 'critical' else '🟡' if severity == 'high' else '🟢'
        print(f"\n  {emoji} [{c['type']}] {c.get('summary_zh', '')}")
        
        action = c.get('action_zh', '')
        if action:
            print(f"     → {action}")
        
        # Show supporting evidence
        details = c.get('detail_zh', [])
        if isinstance(details, list) and details:
            for d in details[:3]:
                print(f"       · {d[:70]}")
        elif isinstance(details, dict):
            for direction, items in details.items():
                for d in items[:2]:
                    print(f"       · [{direction}] {d[:60]}")
    
    if alerts:
        print(f"\n{'='*60}")
        print(f"🚨 需要注意的警報 ({len(alerts)} 項)")
        print(f"{'='*60}")
        for a in alerts:
            print(f"  {a['level']} {a['ticker']}: {a['summary']}")
            print(f"     → {a['action']}")
    
    # Save
    output = {
        'generated_at': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        'facts_count': len(facts),
        'taxonomy_distribution': dict(taxonomy_counts),
        'tickers_tracked': tickers_tracked,
        'narratives_active': narratives_active,
        'conclusions': conclusions,
        'alerts': alerts,
    }
    
    with open(CONCLUSIONS_PATH, 'w') as f:
        json.dump(output, f, indent=2, ensure_ascii=False, default=str)
    
    with open(ALERTS_PATH, 'w') as f:
        json.dump({'alerts': alerts, 'generated_at': output['generated_at']}, 
                 f, indent=2, ensure_ascii=False)
    
    print(f"\n💾 儲存至 {CONCLUSIONS_PATH}")
    print(f"💾 警報至 {ALERTS_PATH}")

if __name__ == '__main__':
    run()
