#!/usr/bin/env python3
"""
StockIQ Delivery Manager v3 — 報表交付管理系統
===============================================
Gate 2: 系統審計 — 每天 01:00 TW 自動跑
輸出: data/delivery_status.json + push delivery.html
"""

import json, os, sys, requests, base64, re
from datetime import datetime, timedelta
from collections import defaultdict

GH_TOKEN = os.environ.get('GH_TOKEN', '')
if not GH_TOKEN:
    _gt = '/data/.openclaw/secrets/gh_token'
    if os.path.exists(_gt):
        with open(_gt) as _gf:
            GH_TOKEN = _gf.read().strip()
REPO = 'smartlife-calendar/AI-Investment-HQ'
BRANCH = 'gh-pages'
HEADERS = {'Authorization': f'token {GH_TOKEN}'}
RAW = f'https://raw.githubusercontent.com/{REPO}/{BRANCH}'
SITE = 'https://stockiq.tw'
API = f'https://api.github.com/repos/{REPO}'

# =====================================================
# 完整報表清單 + 驗證方法
# =====================================================
DELIVERIES = {
    # === 每日（Railway）===
    'signals_us': {
        'name': '美股訊號 + 模擬交易', 'producer': 'Railway',
        'schedule': '10:00', 'freq': 'daily',
        'checks': [
            {'type': 'json_fresh_weekday', 'url': f'{RAW}/data/signals.json', 'field': 'generated_at', 'max_h': 48},
            {'type': 'paper_portfolio_fresh', 'url': f'{RAW}/data/paper_portfolio.json', 'max_h': 48},
        ],
        'desc': 'signals.json, paper_portfolio.json',
    },
    'signals_tw': {
        'name': '台股訊號', 'producer': 'Railway',
        'schedule': '15:00', 'freq': 'daily',
        'checks': [
            {'type': 'json_fresh_weekday', 'url': f'{RAW}/tw/data/tw_signals.json', 'field': 'generated_at', 'max_h': 72},
        ],
        'desc': 'tw_signals.json',
    },
    'daily_report': {
        'name': '每日報告', 'producer': 'Railway',
        'schedule': '10:00', 'freq': 'daily',
        'checks': [
            {'type': 'url_dated', 'pattern': f'{SITE}/daily/{{date}}.html'},
        ],
        'desc': 'daily/YYYY-MM-DD.html',
    },
    'sector_flow': {
        'name': '板塊資金流', 'producer': 'Railway',
        'schedule': '10:00', 'freq': 'daily',
        'checks': [
            {'type': 'url_dated', 'pattern': f'{SITE}/data/sector-flow-{{date}}.json'},
        ],
        'desc': 'sector-flow-YYYY-MM-DD.json',
    },
    'market_intelligence': {
        'name': '市場情報', 'producer': 'OpenClaw',
        'schedule': '06:00', 'freq': 'daily',
        'checks': [
            {'type': 'json_fresh_weekday', 'url': f'{RAW}/data/newsroom_report.json', 'field': 'generated_at', 'max_h': 48},
        ],
        'desc': 'newsroom_report.json + 11線記者',
    },
    'newsroom_reporters': {
        'name': '記者線掃描', 'producer': 'OpenClaw',
        'schedule': '06:00', 'freq': 'daily',
        'checks': [
            {'type': 'newsroom_reporters'},
        ],
        'desc': '11線記者發現數 + 交叉驗證',
    },
    'analytical_db': {
        'name': '分析資料庫', 'producer': 'OpenClaw',
        'schedule': '06:00', 'freq': 'daily',
        'checks': [
            {'type': 'json_fresh_weekday', 'url': f'{RAW}/data/analytical_db.json', 'field': 'generated_at', 'max_h': 48},
        ],
        'desc': 'SPC管制圖 + FMEA風險 + 五力 + SWOT + BCG',
    },

    # === 每週（OpenClaw）===
    'weekly_report': {
        'name': '週報', 'producer': 'OpenClaw',
        'schedule': '週六 22:00', 'freq': 'weekly',
        'checks': [
            {'type': 'weekly_blog', 'pattern': 'blog/{sat}-weekly-report.html'},
        ],
        'desc': 'blog/YYYY-MM-DD-weekly-report.html',
    },
    'deep_article': {
        'name': '深度文章', 'producer': 'OpenClaw',
        'schedule': '週日 00:00', 'freq': 'weekly',
        'checks': [
            {'type': 'blog_new_this_week_public'},
        ],
        'desc': 'blog/ 產業分析文章',
    },
    'deep_report_us': {
        'name': '美股深度個股報告', 'producer': 'OpenClaw',
        'schedule': '週六 18:00', 'freq': 'weekly',
        'checks': [
            {'type': 'reports_index_public', 'url': f'{SITE}/reports/index.html'},
        ],
        'desc': 'reports/ 深度分析',
    },
    'deep_report_tw': {
        'name': '台股深度個股報告', 'producer': 'OpenClaw',
        'schedule': '週六 18:00', 'freq': 'weekly',
        'checks': [
            {'type': 'reports_index_public', 'url': f'{SITE}/tw/reports/index.html'},
        ],
        'desc': 'tw/reports/ 深度分析',
    },
    'earnings_calendar': {
        'name': '財報日曆', 'producer': 'OpenClaw',
        'schedule': '週六 18:00', 'freq': 'weekly',
        'checks': [
            {'type': 'json_fresh', 'url': f'{RAW}/data/earnings_roe.json', 'field': 'generated_at', 'max_h': 192},
        ],
        'desc': 'earnings_roe.json',
    },
    'earnings_reports': {
        'name': '財報解讀', 'producer': 'OpenClaw',
        'schedule': '週六 18:00', 'freq': 'weekly',
        'checks': [
            {'type': 'earnings_roe_coverage'},
        ],
        'desc': 'earnings/ Q3+Q4 覆蓋率',
    },

    # === 每月（OpenClaw）===
    'monthly_report': {
        'name': '月報', 'producer': 'OpenClaw',
        'schedule': '每月1日 14:00', 'freq': 'monthly',
        'checks': [
            {'type': 'monthly_blog', 'pattern': 'blog/{ym}-monthly-report.html'},
        ],
        'desc': 'blog/YYYY-MM-monthly-report.html',
    },
    'supply_demand': {
        'name': '供需追蹤', 'producer': 'OpenClaw',
        'schedule': '每月1日 18:00', 'freq': 'monthly',
        'checks': [
            {'type': 'supply_demand_check'},
        ],
        'desc': 'supply_demand_tracker.json',
    },
}


def parse_date(s):
    """Parse various date formats."""
    clean = s.replace('+08:00','').replace('+00:00','').replace('Z','').strip()
    tz_offset = 8 if '+08:00' in s else 0
    try:
        if 'T' in clean:
            dt = datetime.strptime(clean[:19], '%Y-%m-%dT%H:%M:%S')
        else:
            dt = datetime.strptime(clean[:10], '%Y-%m-%d')
        return dt - timedelta(hours=tz_offset)
    except:
        return None


def last_weekday(ref=None):
    """Most recent weekday (for daily checks)."""
    d = ref or datetime.utcnow()
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.strftime('%Y-%m-%d')


def last_saturday(ref=None):
    """Most recent Saturday."""
    d = ref or datetime.utcnow()
    while d.weekday() != 5:
        d -= timedelta(days=1)
    return d.strftime('%Y-%m-%d')


def run_check(check):
    """Run a single check, return (status, detail)."""
    t = check['type']

    if t == 'json_fresh_weekday':
        # Same as json_fresh but adds weekend buffer
        # If today is Mon, last data was Fri → 48h base + 48h weekend = 96h OK
        try:
            r = requests.get(check['url'], timeout=15,
                           headers=HEADERS if 'api.github' in check['url'] else {})
            if r.status_code != 200:
                return 'critical', f'HTTP {r.status_code}'
            data = r.json()
            val = data.get(check['field'], '')
            if not val:
                return 'warning', f'No {check["field"]} field'
            dt = parse_date(str(val))
            if not dt:
                return 'warning', f'Cannot parse: {val}'
            age_h = (datetime.utcnow() - dt).total_seconds() / 3600
            # Add weekend buffer: count weekend days between data date and now
            max_h = check['max_h']
            d = dt
            while d < datetime.utcnow():
                if d.weekday() >= 5:  # Sat or Sun
                    max_h += 24
                d += timedelta(days=1)
            if age_h > max_h:
                return 'warning', f'{val} ({age_h:.0f}h ago, max={max_h:.0f}h)'
            return 'ok', f'{val} ({age_h:.0f}h ago)'
        except Exception as e:
            return 'critical', str(e)[:60]

    elif t == 'paper_portfolio_fresh':
        # Paper portfolio uses daily_nav last entry date, not 'created'
        try:
            r = requests.get(check['url'], timeout=15)
            if r.status_code != 200:
                return 'critical', f'HTTP {r.status_code}'
            data = r.json()
            nav = data.get('daily_nav', [])
            if isinstance(nav, list) and nav:
                last_date = nav[-1].get('date', '')
                if last_date:
                    dt = datetime.strptime(last_date, '%Y-%m-%d')
                    age_h = (datetime.utcnow() - dt).total_seconds() / 3600
                    max_h = check['max_h']
                    d = dt
                    while d < datetime.utcnow():
                        if d.weekday() >= 5:
                            max_h += 24
                        d += timedelta(days=1)
                    nav_val = nav[-1].get('nav', 0)
                    ret = nav[-1].get('return_pct', 0)
                    if age_h > max_h:
                        return 'warning', f'NAV ${nav_val:,.0f} ({ret:+.1f}%) @ {last_date} ({age_h:.0f}h ago)'
                    return 'ok', f'NAV ${nav_val:,.0f} ({ret:+.1f}%) @ {last_date}'
            return 'warning', 'No daily_nav data'
        except Exception as e:
            return 'warning', str(e)[:60]

    elif t == 'newsroom_reporters':
        # Check newsroom_report.json for reporter details
        try:
            r = requests.get(f'{RAW}/data/newsroom_report.json', timeout=15)
            if r.status_code != 200:
                return 'warning', f'HTTP {r.status_code}'
            data = r.json()
            reporter_count = data.get('reporter_count', 0)
            total_findings = data.get('total_findings', 0)
            high_severity = data.get('high_severity', 0)
            # Cross-references
            xrefs = sum(1 for f in data.get('findings', []) if f.get('cross_references'))
            # Reporter breakdown
            reporters = data.get('reporters', {})
            ok_reporters = sum(1 for r in reporters.values() if isinstance(r, dict) and r.get('status') == 'ok')
            err_reporters = reporter_count - ok_reporters
            
            if err_reporters > 0:
                return 'warning', f'{ok_reporters}/{reporter_count}線正常, {total_findings}發現, {xrefs}交叉驗證, {err_reporters}線異常'
            if total_findings == 0:
                return 'warning', f'{reporter_count}線跑完但0發現'
            return 'ok', f'{reporter_count}線, {total_findings}發現(🔴{high_severity}), {xrefs}交叉驗證'
        except Exception as e:
            return 'warning', str(e)[:60]

    elif t == 'json_fresh':
        try:
            r = requests.get(check['url'], timeout=15, 
                           headers=HEADERS if 'api.github' in check['url'] else {})
            if r.status_code != 200:
                return 'critical', f'HTTP {r.status_code}'
            data = r.json()
            val = data.get(check['field'], '')
            if not val:
                return 'warning', f'No {check["field"]} field'
            dt = parse_date(str(val))
            if not dt:
                return 'warning', f'Cannot parse: {val}'
            age_h = (datetime.utcnow() - dt).total_seconds() / 3600
            if age_h > check['max_h']:
                return 'warning', f'{val} ({age_h:.0f}h ago, max={check["max_h"]}h)'
            return 'ok', f'{val} ({age_h:.0f}h ago)'
        except Exception as e:
            return 'critical', str(e)[:60]

    elif t == 'url_dated':
        date = last_weekday()
        url = check['pattern'].format(date=date)
        try:
            r = requests.get(url, timeout=10)
            if r.status_code == 200:
                return 'ok', f'URL OK ({date})'
            # Try yesterday
            date2 = last_weekday(datetime.utcnow() - timedelta(days=1))
            url2 = check['pattern'].format(date=date2)
            r2 = requests.get(url2, timeout=10)
            if r2.status_code == 200:
                return 'ok', f'URL OK ({date2})'
            return 'critical', f'{date} not found'
        except Exception as e:
            return 'critical', str(e)[:60]

    elif t == 'weekly_blog':
        # Weekly report uses FRIDAY date (end of trading week)
        now = datetime.utcnow()
        # Find the most recent Friday
        d = now
        while d.weekday() != 4:  # 4 = Friday
            d -= timedelta(days=1)
        fri = d.strftime('%Y-%m-%d')
        path = check['pattern'].format(sat=fri)
        url = f'{SITE}/{path}'
        try:
            r = requests.get(url, timeout=10)
            if r.status_code == 200:
                return 'ok', f'{path} exists'
            # Try previous Friday
            prev_fri = (d - timedelta(days=7)).strftime('%Y-%m-%d')
            path2 = check['pattern'].format(sat=prev_fri)
            r2 = requests.get(f'{SITE}/{path2}', timeout=10)
            if r2.status_code == 200:
                return 'warning', f'Latest is {prev_fri} (this week missing)'
            return 'critical', f'{path} missing'
        except Exception as e:
            return 'critical', str(e)[:60]

    elif t == 'monthly_blog':
        # 月報排程：每月1日生成上月的月報
        # 例: 12月月報在 1/1 生成，所以 12/2-12/31 之間不算過期
        now = datetime.utcnow()
        ym = now.strftime('%Y-%m')
        path = check['pattern'].format(ym=ym)
        url = f'{SITE}/{path}'
        try:
            r = requests.get(url, timeout=10)
            if r.status_code == 200:
                return 'ok', f'{ym} 已發布'
            # 本月月報排 下月1日才生成 → 顯示「排定」而非「過期」
            # 只檢查上個月的月報是否存在
            prev = (now.replace(day=1) - timedelta(days=1))
            prev_ym = prev.strftime('%Y-%m')
            path2 = check['pattern'].format(ym=prev_ym)
            r2 = requests.get(f'{SITE}/{path2}', timeout=10)
            if r2.status_code == 200:
                next_due = f'{now.year if now.month < 12 else now.year+1}-{(now.month%12)+1:02d}-01'
                return 'ok', f'{prev_ym} 已交付，{ym} 月報排定 {next_due} 生成'
            # 上個月月報也沒有 → 才是真的有問題
            if now.day > 3:
                return 'warning', f'{prev_ym} 月報缺失'
            return 'ok', f'{prev_ym} 月報生成中 (day {now.day})'
        except Exception as e:
            return 'critical', str(e)[:60]

    elif t == 'blog_new_this_week_public':
        # Scrape public blog/index.html for recent articles (no API needed)
        try:
            r = requests.get(f'{SITE}/blog/index.html', timeout=10)
            if r.status_code != 200:
                return 'critical', f'blog/index.html HTTP {r.status_code}'
            week_ago = (datetime.utcnow() - timedelta(days=7)).strftime('%Y-%m-%d')
            # Find dated article links in HTML
            dates = re.findall(r'(\d{4}-\d{2}-\d{2})', r.text)
            recent = set(d for d in dates if d >= week_ago)
            # Exclude weekly reports
            all_articles = set(dates)
            if recent:
                return 'ok', f'{len(recent)} dates this week (latest {max(recent)})'
            if all_articles:
                return 'warning', f'No articles this week (latest {max(all_articles)})'
            return 'warning', 'No dated articles found in index'
        except Exception as e:
            return 'warning', str(e)[:60]

    elif t == 'reports_index_public':
        # Check public reports/index.html for recent dates (no API needed)
        try:
            r = requests.get(check['url'], timeout=10)
            if r.status_code != 200:
                return 'critical', f'HTTP {r.status_code}'
            week_ago = (datetime.utcnow() - timedelta(days=7)).strftime('%Y-%m-%d')
            dates = re.findall(r'(\d{4}-\d{2}-\d{2})', r.text)
            if not dates:
                return 'warning', 'No dated reports found in index'
            latest = max(dates)
            recent = [d for d in dates if d >= week_ago]
            age_days = (datetime.utcnow() - datetime.strptime(latest, '%Y-%m-%d')).days
            if recent:
                return 'ok', f'Latest: {latest} ({age_days}d ago, {len(set(recent))} dates this week)'
            if age_days <= 14:
                return 'ok', f'Latest: {latest} ({age_days}d ago)'
            return 'warning', f'Latest: {latest} ({age_days}d ago)'
        except Exception as e:
            return 'warning', str(e)[:60]

    elif t == 'earnings_roe_coverage':
        # Use earnings_roe.json (already fetched for calendar) to check coverage
        try:
            r = requests.get(f'{RAW}/data/earnings_roe.json', timeout=10)
            if r.status_code != 200:
                return 'warning', f'HTTP {r.status_code}'
            data = r.json()
            # Count entries by quarter
            q_counts = defaultdict(int)
            entries = data if isinstance(data, list) else data.get('data', data.get('earnings', []))
            if isinstance(entries, dict):
                # Sometimes it's {ticker: {...}} format
                total = len(entries)
                generated = data.get('generated_at', '')
                return 'ok', f'{total} tickers tracked, generated {generated[:10]}'
            for e in entries:
                q = e.get('quarter', e.get('fiscal_quarter', ''))
                if q:
                    q_counts[q] += 1
            if q_counts:
                detail = ', '.join(f'{q}:{n}' for q, n in sorted(q_counts.items(), reverse=True)[:4])
                return 'ok', detail
            return 'ok', f'{len(entries)} entries'
        except Exception as e:
            return 'warning', str(e)[:60]

    elif t == 'supply_demand_check':
        try:
            # Check history file for latest date
            r = requests.get(f'{RAW}/data/supply_demand_trend.json', timeout=15)
            if r.status_code == 200:
                data = r.json()
                if isinstance(data, list) and data:
                    latest = max(e.get('date','') for e in data if 'date' in e)
                    if latest:
                        age = (datetime.utcnow() - datetime.strptime(latest, '%Y-%m-%d')).days
                        if age <= 35:
                            return 'ok', f'Latest: {latest} ({age}d ago)'
                        return 'warning', f'Latest: {latest} ({age}d ago, stale)'
                elif isinstance(data, dict):
                    dates = [k for k in data.keys() if re.match(r'\d{4}-\d{2}-\d{2}', k)]
                    if dates:
                        latest = max(dates)
                        age = (datetime.utcnow() - datetime.strptime(latest, '%Y-%m-%d')).days
                        if age <= 35:
                            return 'ok', f'Latest: {latest} ({age}d ago)'
                        return 'warning', f'Latest: {latest} ({age}d ago)'
            # Fallback: check the main file exists
            r2 = requests.get(f'{RAW}/data/supply_demand_tracker.json', timeout=10)
            if r2.status_code == 200:
                return 'ok', 'File exists (no date tracking)'
            return 'warning', 'File not found'
        except Exception as e:
            return 'warning', str(e)[:60]

    return 'unknown', 'No check defined'


REMEDIATION = {
    'daily_report': '檢查 Railway stockiq-data-cron → Cron Runs 是否有紫色圓點(失敗)。如持續失敗，檢查 Variables 的 RUN_MODE=cron 是否存在。',
    'sector_flow': '同 daily_report — 由 Railway collect_sector_flow.py 負責。',
    'signals_us': '檢查 Railway cron 是否正常執行。如 cron 正常但 signals 未更新，檢查 update_data.py 是否有錯誤。',
    'signals_tw': '台股訊號由 Railway 生成。確認 Railway cron 和 TW 相關步驟正常。',
    'weekly_report': 'OpenClaw cron stockiq-weekly-report 負責。檢查 /data/.openclaw/cron/jobs.json 的 consecutiveErrors。',
    'deep_article': 'OpenClaw cron stockiq-weekly-deep-article 負責。可手動執行 article_generator.py。',
    'deep_report_us': 'OpenClaw cron stockiq-deep-stock-reports 負責。可手動執行 generate_stock_report.py。',
    'deep_report_tw': '同 deep_report_us，執行 generate_tw_stock_report.py。',
    'monthly_report': 'OpenClaw cron stockiq-monthly-report 負責（每月1日）。可手動執行 generate_monthly_report.py。',
}

def _get_remediation(key, producer):
    """Get remediation action for a failed delivery."""
    if key in REMEDIATION:
        return REMEDIATION[key]
    if producer == 'Railway':
        return '檢查 Railway dashboard → stockiq-data-cron → Cron Runs 和 Deploy Logs。'
    return '檢查 OpenClaw cron 狀態 (/data/.openclaw/cron/jobs.json)。'


def run_audit():
    """Full delivery audit."""
    now = datetime.utcnow()
    print(f"{'='*60}")
    print(f"StockIQ 報表交付審計 — {now.strftime('%Y-%m-%d %H:%M UTC')}")
    print(f"{'='*60}")

    summary = {'ok': 0, 'warning': 0, 'critical': 0}
    results = {'timestamp': now.strftime('%Y-%m-%dT%H:%M:%SZ'), 'deliveries': {}, 'summary': summary}

    # Group by frequency for display
    groups = {'daily': [], 'weekly': [], 'monthly': []}
    
    for key, spec in DELIVERIES.items():
        checks = spec.get('checks', [])
        
        # Run all checks for this delivery
        worst = 'ok'
        details = []
        for c in checks:
            status, detail = run_check(c)
            details.append(detail)
            if status == 'critical' and worst != 'critical':
                worst = 'critical'
            elif status == 'warning' and worst == 'ok':
                worst = 'warning'
        
        detail_str = ' | '.join(details)
        
        results['deliveries'][key] = {
            'name': spec['name'],
            'producer': spec['producer'],
            'schedule': spec['schedule'],
            'status': worst,
            'detail': detail_str,
            'desc': spec.get('desc', ''),
        }
        summary[worst] = summary.get(worst, 0) + 1
        
        icon = {'ok': '✅', 'warning': '🟡', 'critical': '🔴'}.get(worst, '❓')
        print(f"  {icon} {spec['name']:20s} [{spec['producer']:8s}] {worst:8s} — {detail_str}")
        
        groups[spec['freq']].append(key)

    # Cron health
    print(f"\n📋 Cron 健康狀態:")
    cron_health = check_cron_health()
    results['cron_health'] = cron_health
    for name, info in cron_health.items():
        icon = {'ok': '✅', 'warning': '⚠️', 'critical': '🔴'}.get(info['status'], '❓')
        err_str = f" ({info['errors']}err)" if info['errors'] > 0 else ""
        print(f"  {icon} {name:40s} last={info['lastRun']}{err_str}")

    # Interlock log (Gate 1)
    print(f"\n🔒 Interlock 記錄 (Gate 1):")
    try:
        with open('/data/workspace/data/interlock_log.json') as f:
            ilog = json.load(f)
        cutoff = (now - timedelta(hours=24)).strftime('%Y-%m-%dT%H:%M:%SZ')
        recent = [e for e in ilog.get('entries', []) if e.get('timestamp', '') > cutoff]
        passes = sum(1 for e in recent if e['status'] == 'pass')
        fails = sum(1 for e in recent if e['status'] == 'FAIL')
        results['interlock'] = {'pass': passes, 'fail': fails}
        if fails > 0:
            print(f"  ⚠️ {fails} FAIL in last 24h")
        else:
            print(f"  ✅ {passes} checks passed")
    except FileNotFoundError:
        print("  ℹ️ No interlock log yet")
        results['interlock'] = {'pass': 0, 'fail': 0}

    # Summary
    s = results['summary']
    print(f"\n總結: ✅{s['ok']} 🟡{s['warning']} 🔴{s['critical']}")

    # Save
    os.makedirs('/data/workspace/data', exist_ok=True)
    with open('/data/workspace/data/delivery_status.json', 'w') as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    print(f"\n💾 Saved to data/delivery_status.json")

    # Generate and push delivery.html
    try:
        push_delivery_page(results)
    except Exception as e:
        print(f"⚠️ Could not push delivery.html: {e}")

    # Alert summary with remediation
    if s['critical'] > 0:
        print(f"\n🚨 未交項目及處置建議:")
        for k, v in results['deliveries'].items():
            if v['status'] == 'critical':
                producer = v.get('producer', '')
                action = _get_remediation(k, producer)
                print(f"  🔴 {v['name']}: {v['detail']}")
                print(f"     → 處置: {action}")
                v['remediation'] = action

    return results


def calc_next_run(expr):
    """Calculate next run time from cron expression (simple parser)."""
    try:
        parts = expr.split()
        if len(parts) != 5:
            return '—'
        minute, hour, dom, mon, dow = parts
        now = datetime.utcnow()
        
        # Simple cases
        if dom == '*' and mon == '*':
            h = int(hour) if hour != '*' else now.hour
            m = int(minute) if minute != '*' else 0
            
            if dow != '*':
                # Specific days of week
                target_days = []
                for d in dow.replace('1-5','1,2,3,4,5').replace('2-6','2,3,4,5,6').split(','):
                    target_days.append(int(d))
                
                candidate = now.replace(hour=h, minute=m, second=0, microsecond=0)
                for offset in range(8):
                    test = candidate + timedelta(days=offset)
                    # cron: 0=Sun, 1=Mon... but Python: 0=Mon
                    cron_dow = (test.weekday() + 1) % 7
                    if cron_dow in target_days and test > now:
                        return (test + timedelta(hours=8)).strftime('%m/%d %H:%M TW')
            else:
                # Every day or */interval
                if '/' in minute:
                    return f'每{minute.split("/")[1]}分'
                candidate = now.replace(hour=h, minute=m, second=0, microsecond=0)
                if candidate <= now:
                    candidate += timedelta(days=1)
                return (candidate + timedelta(hours=8)).strftime('%m/%d %H:%M TW')
        
        elif dom != '*':
            # Monthly (e.g., 1st)
            days = [int(d) for d in dom.split(',')]
            h = int(hour); m = int(minute)
            for month_offset in range(3):
                test_month = now.month + month_offset
                test_year = now.year + (test_month - 1) // 12
                test_month = ((test_month - 1) % 12) + 1
                for d in days:
                    try:
                        candidate = datetime(test_year, test_month, d, h, m)
                        if candidate > now:
                            return (candidate + timedelta(hours=8)).strftime('%m/%d %H:%M TW')
                    except ValueError:
                        pass
        
        return '—'
    except:
        return '—'


def check_cron_health():
    """Check OpenClaw cron job error counts + schedule info."""
    try:
        with open('/data/.openclaw/cron/jobs.json') as f:
            data = json.load(f)
        results = {}
        for j in data['jobs']:
            if not j['enabled']:
                continue
            state = j.get('state', {})
            errors = state.get('consecutiveErrors', 0)
            last_ms = state.get('lastRunAtMs')
            last_dt = datetime.utcfromtimestamp(last_ms/1000).strftime('%Y-%m-%d %H:%M') if last_ms else 'never'
            
            expr = j.get('schedule', {}).get('expr', '')
            next_run = calc_next_run(expr)
            
            # Distinguish "never ran" from "ok with 0 errors"
            if not last_ms:
                status = 'warning'  # Never ran = not OK
            elif errors >= 5:
                status = 'critical'
            elif errors >= 2:
                status = 'warning'
            else:
                status = 'ok'
            results[j['name']] = {
                'status': status, 
                'errors': errors, 
                'lastRun': last_dt,
                'schedule': expr,
                'nextRun': next_run,
            }
        return results
    except Exception as e:
        return {'error': {'status': 'critical', 'errors': 0, 'lastRun': str(e), 'schedule': '', 'nextRun': ''}}


def push_delivery_page(results):
    """Generate and push delivery.html with current status."""
    now_tw = datetime.utcnow() + timedelta(hours=8)
    s = results['summary']
    
    def status_badge(status):
        colors = {'ok': ('#dcfce7','#166534'), 'warning': ('#fef3c7','#92400e'), 'critical': ('#fef2f2','#dc2626')}
        bg, fg = colors.get(status, ('#f1f5f9','#64748b'))
        labels = {'ok': '✅ 已交付', 'warning': '🟡 待確認', 'critical': '🔴 未交'}
        label = labels.get(status, status)
        return f'<span style="display:inline-block;padding:2px 8px;border-radius:10px;font-size:11px;font-weight:600;background:{bg};color:{fg}">{label}</span>'
    
    def producer_badge(p):
        if p == 'Railway':
            return '<span style="background:#e0e7ff;color:#3730a3;padding:1px 6px;border-radius:8px;font-size:10px;font-weight:700">Railway</span>'
        return '<span style="background:#fce7f3;color:#9d174d;padding:1px 6px;border-radius:8px;font-size:10px;font-weight:700">OpenClaw</span>'

    def make_table(keys, title):
        rows = ''
        for k in keys:
            d = results['deliveries'].get(k, {})
            detail = d.get('detail', '')
            # For critical items, add remediation below detail
            remediation = d.get('remediation', '')
            if d.get('status') == 'critical' and remediation:
                detail += f'<br><span style="color:#dc2626;font-size:11px">🔧 {remediation}</span>'
            rows += f'''<tr>
<td>{d.get('name','')}</td>
<td style="font-family:monospace;font-size:12px;color:#64748b">{d.get('schedule','')}</td>
<td>{producer_badge(d.get('producer',''))}</td>
<td>{status_badge(d.get('status','unknown'))}</td>
<td style="font-size:12px;color:#64748b">{detail}</td>
</tr>'''
        return f'''<div class="section">
<h2>{title}</h2>
<table><tr><th>報表</th><th>時間(TW)</th><th>負責</th><th>狀態</th><th>詳情</th></tr>
{rows}</table></div>'''

    daily_keys = [k for k, v in DELIVERIES.items() if v['freq'] == 'daily']
    weekly_keys = [k for k, v in DELIVERIES.items() if v['freq'] == 'weekly']
    monthly_keys = [k for k, v in DELIVERIES.items() if v['freq'] == 'monthly']

    # Cron table
    cron_rows = ''
    for name, info in results.get('cron_health', {}).items():
        if isinstance(info, dict):
            cron_rows += f'''<tr>
<td>{name}</td>
<td style="font-family:monospace;font-size:11px;color:#64748b">{info.get('schedule','')}</td>
<td style="font-family:monospace;font-size:12px">{info.get('lastRun','')}</td>
<td style="font-family:monospace;font-size:12px;color:#3b82f6">{info.get('nextRun','')}</td>
<td>{status_badge(info.get('status',''))}</td>
<td style="font-size:12px;color:#64748b">{info.get('errors',0)} err</td>
</tr>'''

    html = f'''<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>報表交付計畫表 — StockIQ</title><link rel="icon" href="/favicon.png">
<style>
*{{margin:0;padding:0;box-sizing:border-box}}
body{{font-family:-apple-system,BlinkMacSystemFont,sans-serif;background:#f8fafc;color:#1e293b;line-height:1.6}}
.nav{{background:#1e1b4b;padding:12px 20px;text-align:center}}
.nav a{{color:#a5b4fc;text-decoration:none;font-size:13px;margin:0 12px}}
.nav .brand{{color:white;font-weight:800;font-size:18px;margin-right:20px}}
.container{{max-width:900px;margin:0 auto;padding:20px}}
h1{{font-size:24px;margin:20px 0 8px;color:#1e1b4b}}
.subtitle{{color:#64748b;font-size:14px;margin-bottom:20px}}
.section{{background:white;border-radius:12px;padding:20px;margin:16px 0;box-shadow:0 1px 3px rgba(0,0,0,0.08)}}
.section h2{{font-size:16px;font-weight:700;margin-bottom:12px;padding-bottom:8px;border-bottom:1px solid #e2e8f0}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
th{{text-align:left;padding:8px 10px;background:#f1f5f9;font-weight:600;color:#475569}}
td{{padding:8px 10px;border-bottom:1px solid #f1f5f9}}
.summary{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:16px 0}}
.sc{{text-align:center;padding:16px;border-radius:8px}}
.sc .num{{font-size:28px;font-weight:800}}
.sc .label{{font-size:12px;color:#64748b}}
.sc-ok{{background:#dcfce7}}.sc-ok .num{{color:#166534}}
.sc-warn{{background:#fef3c7}}.sc-warn .num{{color:#92400e}}
.sc-crit{{background:#fef2f2}}.sc-crit .num{{color:#dc2626}}
footer{{text-align:center;padding:30px 20px;color:#94a3b8;font-size:12px}}
@media(max-width:600px){{
    .summary{{grid-template-columns:repeat(3,1fr)}}
    table{{font-size:12px}}td,th{{padding:6px}}
}}
</style>
</head>
<body>
<nav class="nav">
<a href="/" class="brand">📊 StockIQ</a>
<a href="/research/">研究中心</a>
<a href="/intelligence.html">市場情報</a>
<a href="/blog/">市場分析</a>
<a href="/about.html">關於</a>
<a href="/delivery.html" style="color:white;font-weight:700">📋 交付管理</a>
</nav>
<div class="container">
<h1>📋 報表交付計畫表</h1>
<p class="subtitle">所有報表的預定時間、負責系統、交付狀態。每日 01:00 TW 自動更新。</p>

<div class="summary">
<div class="sc sc-ok"><div class="num">{s.get('ok',0)}</div><div class="label">✅ 準時交付</div></div>
<div class="sc sc-warn"><div class="num">{s.get('warning',0)}</div><div class="label">🟡 待確認</div></div>
<div class="sc sc-crit"><div class="num">{s.get('critical',0)}</div><div class="label">🔴 未交</div></div>
</div>

{make_table(daily_keys, '📅 每日報表（週一至週五）')}
{make_table(weekly_keys, '📅 每週報表（週六）')}
{make_table(monthly_keys, '📅 每月報表（每月 1 日）')}

<div class="section">
<h2>🔧 Cron 系統狀態</h2>
<table><tr><th>Job</th><th>排程</th><th>上次執行</th><th>下次預計</th><th>狀態</th><th>錯誤</th></tr>
{cron_rows}</table>
</div>

<p style="text-align:right;font-size:11px;color:#94a3b8;margin-top:8px">
最後更新: {now_tw.strftime('%Y-%m-%d %H:%M')} TW · 
<a href="/research/" style="color:#6366f1">研究中心</a> · 
<a href="/" style="color:#6366f1">首頁</a>
</p>
</div>
<footer>© 2026 StockIQ · 報表交付管理系統 v3</footer>
</body></html>'''

    # Push - try GH API first, fall back to git push
    for path, content in [
        ('delivery.html', html),
        ('data/delivery_status.json', json.dumps(results, indent=2, ensure_ascii=False)),
    ]:
        local = os.path.join('/data/workspace', path)
        os.makedirs(os.path.dirname(local), exist_ok=True)
        with open(local, 'w') as f:
            f.write(content)
    
    if GH_TOKEN:
        for path, content in [
            ('delivery.html', html),
            ('data/delivery_status.json', json.dumps(results, indent=2, ensure_ascii=False)),
        ]:
            api_url = f'{API}/contents/{path}'
            r = requests.get(api_url, headers=HEADERS, params={'ref': BRANCH})
            sha = r.json().get('sha') if r.status_code == 200 else None
            
            encoded = base64.b64encode(content.encode('utf-8')).decode('utf-8')
            payload = {'message': f'📋 Delivery audit {results["timestamp"][:10]}', 'content': encoded, 'branch': BRANCH}
            if sha:
                payload['sha'] = sha
            
            r = requests.put(api_url, headers=HEADERS, json=payload)
            if r.status_code in (200, 201):
                print(f"  ✅ Pushed {path} (API)")
            else:
                print(f"  ❌ Failed {path}: {r.status_code}")
    else:
        # Git push fallback
        import subprocess
        try:
            subprocess.run(['git', 'add', 'delivery.html', 'data/delivery_status.json'],
                          cwd='/data/workspace', capture_output=True, timeout=10)
            subprocess.run(['git', 'commit', '-m', f'📋 Delivery audit {results["timestamp"][:10]}'],
                          cwd='/data/workspace', capture_output=True, timeout=15)
            result = subprocess.run(['git', 'push', 'origin', 'gh-pages'],
                                   cwd='/data/workspace', capture_output=True, text=True, timeout=30)
            if result.returncode == 0:
                print("  ✅ Pushed via git")
            else:
                print(f"  ⚠️ Git push failed: {result.stderr[:100]}")
        except Exception as e:
            print(f"  ⚠️ Git push error: {e}")


if __name__ == '__main__':
    run_audit()
