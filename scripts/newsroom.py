#!/usr/bin/env python3
"""
StockIQ 編輯部 — 自動化市場情報系統
====================================
Runs all beat reporters, collects findings, generates newsroom_report.json.
Findings are archived daily to data/findings_archive/YYYY-MM-DD.json.
"""
import json, os, sys, time, traceback
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def run_newsroom():
    """Run all reporters and collect findings."""
    print(f"📰 StockIQ 編輯部開始運作 — {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}")
    
    all_findings = []
    reporter_status = {}
    
    # Import and run each reporter
    reporters = []
    
    try:
        from reporters.semiconductor import SemiconductorReporter
        reporters.append(SemiconductorReporter())
    except Exception as e:
        print(f"  ⚠️ 半導體線載入失敗: {e}")
    
    try:
        from reporters.sentiment import SentimentReporter
        reporters.append(SentimentReporter())
    except Exception as e:
        print(f"  ⚠️ 情緒線載入失敗: {e}")
    
    try:
        from reporters.events import EventsReporter
        reporters.append(EventsReporter())
    except Exception as e:
        print(f"  ⚠️ 事件線載入失敗: {e}")
    
    try:
        from reporters.news_heat import NewsHeatReporter
        reporters.append(NewsHeatReporter())
    except Exception as e:
        print(f"  ⚠️ 熱度線載入失敗: {e}")
    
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
            print(f"  {reporter.emoji} {reporter.beat}: {len(findings)} findings ({elapsed:.1f}s)")
        except Exception as e:
            elapsed = time.time() - t0
            reporter_status[reporter.name] = {
                'status': 'error',
                'error': str(e)[:100],
                'elapsed': round(elapsed, 1),
            }
            print(f"  ❌ {reporter.beat}: {e}")
    
    # Sort findings by severity
    severity_order = {'high': 0, 'medium': 1, 'low': 2}
    all_findings.sort(key=lambda f: severity_order.get(f.get('severity', 'low'), 2))
    
    # Build report
    report = {
        'generated_at': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        'reporter_count': len(reporters),
        'total_findings': len(all_findings),
        'high_severity': sum(1 for f in all_findings if f.get('severity') == 'high'),
        'reporters': reporter_status,
        'findings': all_findings,
    }
    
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
    print(f"  記者: {len(reporters)}")
    print(f"  發現: {len(all_findings)} (🔴{report['high_severity']} high)")
    print(f"  存檔: data/newsroom_report.json + findings_archive/{date_str}.json")
    
    return report


if __name__ == '__main__':
    run_newsroom()
