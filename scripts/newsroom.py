#!/usr/bin/env python3
"""
StockIQ 編輯部 — 自動化市場情報系統
====================================
Runs all 11 beat reporters, collects findings, cross-references them,
generates newsroom_report.json. Findings are archived daily.
"""
import json, os, sys, time, traceback
from datetime import datetime
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def cross_reference_findings(all_findings):
    """
    Cross-reference pass over all findings:
    1. Group by ticker — same ticker in multiple reporters = higher confidence
    2. Detect contradictions — one reporter bullish, another bearish for same ticker
    3. Add cross_references field to relevant findings
    Returns (enriched_findings, cross_ref_summary)
    """
    # Build ticker → findings index
    ticker_index = defaultdict(list)
    for i, f in enumerate(all_findings):
        # Extract tickers from data field
        data = f.get('data', {})
        tickers = set()

        # Direct ticker field
        if 'ticker' in data:
            tickers.add(data['ticker'])
        # List fields
        for field in ('cross_ref_tickers', 'affected_tickers', 'watch_tickers',
                      'downstream_customers', 'tickers'):
            for t in (data.get(field) or []):
                if t:
                    tickers.add(t)
        # Also check finding title for known tickers
        title = f.get('title', '')
        for t in ['NVDA', 'AMD', 'TSM', 'TSMC', 'MSFT', 'GOOG', 'META', 'AMZN', 'AAPL',
                  'DELL', 'SMCI', 'CEG', 'VST', 'XLE', 'VIX', '2330.TW', '2317.TW',
                  'AMAT', 'LRCX', 'MU', 'AVGO', 'INTC', 'QCOM', 'MRVL', 'SPY', 'QQQ']:
            if t in title:
                tickers.add(t)

        for ticker in tickers:
            ticker_index[ticker].append(i)

        # Store tickers in finding for reference
        all_findings[i] = dict(f)
        all_findings[i]['_matched_tickers'] = list(tickers)

    # Cross-reference: for each finding, find related findings via shared tickers
    cross_ref_summary = []
    confirmed_tickers = []

    for ticker, indices in ticker_index.items():
        if len(indices) < 2:
            continue

        # Gather signals for this ticker
        signals = []
        for i in indices:
            f = all_findings[i]
            # Determine direction from title/data
            title_lower = (f.get('title', '') + f.get('detail', '')).lower()
            is_bullish = any(w in title_lower for w in ['大漲', '上漲', '強', 'up', 'rise', 'bull', '買盤'])
            is_bearish = any(w in title_lower for w in ['大跌', '下跌', '弱', 'down', 'fall', 'bear', '賣壓', '跌'])
            direction = 'bullish' if is_bullish else ('bearish' if is_bearish else 'neutral')
            signals.append({'index': i, 'reporter': f.get('reporter', ''), 'direction': direction})

        # Detect contradictions
        directions = set(s['direction'] for s in signals if s['direction'] != 'neutral')
        is_contradiction = 'bullish' in directions and 'bearish' in directions

        # Add cross_references to each involved finding
        related_reporters = list(set(s['reporter'] for s in signals))
        for s in signals:
            i = s['index']
            existing_xrefs = all_findings[i].get('cross_references', [])
            xref = {
                'ticker': ticker,
                'appears_in': related_reporters,
                'reporter_count': len(signals),
                'confidence': 'high' if len(signals) >= 3 else 'medium',
                'is_contradiction': is_contradiction,
            }
            if xref not in existing_xrefs:
                existing_xrefs.append(xref)
            all_findings[i]['cross_references'] = existing_xrefs

            # Bump severity for high-confidence corroborated findings
            if len(signals) >= 3 and all_findings[i].get('severity') == 'medium':
                all_findings[i]['severity'] = 'high'
                all_findings[i]['severity_note'] = f'升級: {ticker} 在 {len(signals)} 個記者中同時出現'

        summary_entry = {
            'ticker': ticker,
            'reporter_count': len(signals),
            'reporters': related_reporters,
            'is_contradiction': is_contradiction,
            'confidence': 'high' if len(signals) >= 3 else 'medium',
        }
        cross_ref_summary.append(summary_entry)

        if is_contradiction:
            print(f'  ⚡ 矛盾訊號: {ticker} — {" vs ".join(related_reporters)}')
        elif len(signals) >= 2:
            confirmed_tickers.append(ticker)

    return all_findings, cross_ref_summary, confirmed_tickers


def run_newsroom():
    """Run all reporters and collect findings."""
    print(f"📰 StockIQ 編輯部開始運作 — {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}")
    print(f"   11線記者 | 交叉驗證 | 敘事管理")
    print()

    all_findings = []
    reporter_status = {}

    # ── All 11 reporters ──
    reporter_specs = [
        ('reporters.semiconductor', 'SemiconductorReporter', '半導體線'),
        ('reporters.sentiment',     'SentimentReporter',     '情緒線'),
        ('reporters.events',        'EventsReporter',        '事件線'),
        ('reporters.news_heat',     'NewsHeatReporter',      '新聞熱度線'),
        ('reporters.ai_infra',      'AIInfraReporter',       'AI基建線'),
        ('reporters.energy',        'EnergyReporter',        '能源線'),
        ('reporters.taiwan',        'TaiwanReporter',        '台股線'),
        ('reporters.political',     'PoliticalReporter',     '政治線'),
        ('reporters.options_flow',  'OptionsFlowReporter',   '選擇權線'),
        ('reporters.tw_institutional','TWInstitutionalReporter','法人籌碼線'),
        ('reporters.tw_supply_chain','TWSupplyChainReporter', '供應鏈線'),
        ('reporters.anomaly_detective','AnomalyDetective',   '異常偵探'),
        ('reporters.datacenter',     'DatacenterReporter',  'Datacenter/AI應用線'),
        ('reporters.optical',        'OpticalReporter',     '光互連/CPO線'),
        ('reporters.ai_capex',       'AICapexReporter',     'AI買單/Capex線'),
    ]

    reporters = []
    for module_path, class_name, label in reporter_specs:
        try:
            import importlib
            mod = importlib.import_module(module_path)
            cls = getattr(mod, class_name)
            reporters.append(cls())
        except Exception as e:
            print(f"  ⚠️ {label} 載入失敗: {e}")

    print(f"  ✅ 載入 {len(reporters)}/{len(reporter_specs)} 個記者\n")

    # Run all reporters
    for reporter in reporters:
        t0 = time.time()
        try:
            reporter.run()
            findings = reporter.get_findings()
            all_findings.extend(findings)
            elapsed = time.time() - t0
            reporter_status[reporter.name] = {
                'status': 'ok',
                'findings': len(findings),
                'elapsed': round(elapsed, 1),
            }
            high_count = sum(1 for f in findings if f.get('severity') == 'high')
            print(f"  {reporter.emoji} {reporter.beat}: {len(findings)} findings"
                  f"{f' (🔴{high_count})' if high_count else ''} ({elapsed:.1f}s)")
        except Exception as e:
            elapsed = time.time() - t0
            reporter_status[reporter.name] = {
                'status': 'error',
                'error': str(e)[:100],
                'elapsed': round(elapsed, 1),
            }
            print(f"  ❌ {reporter.beat}: {e}")

    print(f"\n  🔗 執行交叉驗證...")
    # Cross-reference pass
    all_findings, cross_ref_summary, confirmed_tickers = cross_reference_findings(all_findings)

    # Contradictions
    contradictions = [c for c in cross_ref_summary if c['is_contradiction']]
    corroborations = [c for c in cross_ref_summary if not c['is_contradiction'] and c['reporter_count'] >= 2]

    if corroborations:
        print(f"  ✅ 多線確認: {', '.join(c['ticker'] for c in corroborations[:8])}")
    if contradictions:
        print(f"  ⚡ 矛盾訊號: {', '.join(c['ticker'] for c in contradictions[:5])}")

    # Sort findings by severity
    severity_order = {'high': 0, 'medium': 1, 'low': 2}
    all_findings.sort(key=lambda f: severity_order.get(f.get('severity', 'low'), 2))

    # Remove internal _matched_tickers field from output
    for f in all_findings:
        f.pop('_matched_tickers', None)

    # Build report
    report = {
        'generated_at': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        'reporter_count': len(reporters),
        'total_findings': len(all_findings),
        'high_severity': sum(1 for f in all_findings if f.get('severity') == 'high'),
        'cross_reference_summary': {
            'corroborations': len(corroborations),
            'contradictions': len(contradictions),
            'confirmed_tickers': confirmed_tickers[:20],
            'contradiction_tickers': [c['ticker'] for c in contradictions],
        },
        'reporters': reporter_status,
        'findings': all_findings,
    }

    # ── Price verification: cross-check with yfinance ──
    print(f"\n  🔍 價格交叉驗證 (yfinance)...")
    try:
        import yfinance as yf
        import warnings
        warnings.filterwarnings("ignore")
        
        # Collect unique tickers from findings
        supply_chain_tickers = [
            'SPY','QQQ','NVDA','AMD','INTC','ARM','AVGO','TSM','AMAT','LRCX','ASML',
            'MU','SNDK','DELL','SMCI','MSFT','GOOG','AMZN','META','^VIX'
        ]
        # Retry logic: if latest data is stale, wait and retry (up to 3 times)
        from datetime import timedelta
        import calendar as _cal
        
        def _expected_trading_date():
            """Get the most recent trading day before now."""
            now = datetime.utcnow()
            d = now - timedelta(hours=6)  # adjust for market close at 21:00 UTC
            while d.weekday() >= 5:  # skip weekends
                d -= timedelta(days=1)
            return d.strftime('%Y-%m-%d')
        
        expected_date = _expected_trading_date()
        data = None
        latest_date = 'unknown'
        
        for attempt in range(3):
            data = yf.download(supply_chain_tickers, period='5d', progress=False)
            close = data['Close']
            latest_date = str(close.index[-1])[:10] if len(close) > 0 else 'unknown'
            
            if latest_date >= expected_date:
                print(f'  ✅ 數據日期: {latest_date} (attempt {attempt+1})')
                break
            else:
                print(f'  ⚠️ 數據過期: {latest_date}，預期 {expected_date} (attempt {attempt+1}/3)')
                if attempt < 2:
                    print(f'  ⏳ 等待 10 分鐘後重試...')
                    import time as _time
                    _time.sleep(600)
        
        if latest_date < expected_date:
            print(f'  🔴 3 次重試後數據仍過期 ({latest_date})，停止生成，通知主 session')
            raise RuntimeError(f'yfinance 數據過期: {latest_date}，預期 {expected_date}。請人工確認後重跑。')
        
        close = data['Close']
        
        verified = {}
        for t in supply_chain_tickers:
            col = t
            try:
                vals = close[col].dropna()
                if len(vals) >= 2:
                    price = float(vals.iloc[-1])
                    prev = float(vals.iloc[-2])
                    chg = round((price/prev - 1) * 100, 2)
                    verified[t.replace('^','')] = {
                        'price': round(price, 2),
                        'prev': round(prev, 2),
                        'change_pct': chg,
                        'date': latest_date
                    }
            except: pass
        
        # Inject verified prices into findings
        corrections = 0
        for f in all_findings:
            fd = f.get('data', {})
            ticker = fd.get('ticker', fd.get('symbol', ''))
            if ticker in verified:
                v = verified[ticker]
                old_chg = fd.get('change_pct', fd.get('pct_change'))
                if old_chg is not None:
                    try:
                        if abs(float(old_chg) - v['change_pct']) > 1.0:
                            corrections += 1
                            fd['change_pct_unverified'] = old_chg
                    except: pass
                fd['change_pct'] = v['change_pct']
                fd['price'] = v['price']
                fd['price_verified'] = True
        
        # Store verified prices in report
        report['verified_prices'] = verified
        print(f"  ✅ {len(verified)} 支驗證完成, {corrections} 修正")
    except Exception as e:
        print(f"  ⚠️ 價格驗證失敗: {e}")

    # Save locally
    os.makedirs('/data/workspace/data', exist_ok=True)
    with open('/data/workspace/data/newsroom_report.json', 'w') as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    # Archive daily
    date_str = datetime.utcnow().strftime('%Y-%m-%d')
    archive_dir = '/data/workspace/data/findings_archive'
    os.makedirs(archive_dir, exist_ok=True)
    with open(f'{archive_dir}/{date_str}.json', 'w') as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    # Summary
    print(f"\n📊 編輯部報告完成:")
    print(f"  記者: {len(reporters)}/11")
    print(f"  發現: {len(all_findings)} 則 (🔴{report['high_severity']} high)")
    print(f"  交叉驗證: {len(corroborations)} 多線確認 / {len(contradictions)} 矛盾訊號")
    print(f"  高信度標的: {', '.join(confirmed_tickers[:8]) if confirmed_tickers else '無'}")
    print(f"  存檔: data/newsroom_report.json + findings_archive/{date_str}.json")

    return report


if __name__ == '__main__':
    run_newsroom()
