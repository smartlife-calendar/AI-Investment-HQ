#!/usr/bin/env python3
"""
StockIQ Delivery Manager — 報表交付管理系統
===========================================

三個角色：
1. Producer (生產者) — 生成資料/報告的 cron job
2. QA (品質檢查) — 驗證資料正確性和新鮮度
3. Delivery Manager (交付管理) — 確認報告準時交付，彙整未交清單

每日由 heartbeat 或獨立 cron 呼叫。
輸出: data/delivery_status.json（交付狀態看板）
"""

import json
import os
import sys
import requests
import base64
from datetime import datetime, timedelta

GH_TOKEN = os.environ.get('GH_TOKEN', '')
REPO = 'smartlife-calendar/AI-Investment-HQ'
BRANCH = 'gh-pages'
HEADERS = {'Authorization': f'token {GH_TOKEN}'}

# =====================================================
# 報表交付時間表（所有時間 UTC）
# =====================================================
DELIVERY_SCHEDULE = {
    # === Railway 負責（數據層）===
    'signals_us': {
        'name': '美股訊號',
        'producer': 'Railway',
        'schedule': 'Tue-Sat 02:00 UTC',
        'frequency': 'daily_weekday',
        'verify_url': 'https://raw.githubusercontent.com/{repo}/{branch}/data/signals.json',
        'freshness_field': 'date',
        'max_age_hours': 48,
    },
    'signals_tw': {
        'name': '台股訊號',
        'producer': 'Railway',
        'schedule': 'Mon-Fri 07:00 UTC',
        'frequency': 'daily_weekday',
        'verify_url': 'https://raw.githubusercontent.com/{repo}/{branch}/tw/data/tw_signals.json',
        'freshness_field': 'date',
        'max_age_hours': 48,
    },
    'daily_report': {
        'name': '每日報告',
        'producer': 'Railway',
        'schedule': 'Tue-Sat 02:00 UTC',
        'frequency': 'daily_weekday',
        'verify_url': 'https://stockiq.tw/daily/{date}.html',
        'max_age_hours': 48,
    },
    'paper_trading_us': {
        'name': '美股模擬交易',
        'producer': 'Railway',
        'schedule': 'Tue-Sat 02:00 UTC',
        'frequency': 'daily_weekday',
        'verify_url': 'https://raw.githubusercontent.com/{repo}/{branch}/data/paper_portfolio.json',
        'freshness_field': None,
        'max_age_hours': 48,
    },
    'sector_flow': {
        'name': '板塊資金流',
        'producer': 'Railway',
        'schedule': 'Tue-Sat 02:00 UTC',
        'frequency': 'daily_weekday',
        'verify_url': 'https://stockiq.tw/data/sector-flow-{date}.json',
        'max_age_hours': 48,
    },

    # === OpenClaw 負責（報告層）===
    'weekly_report': {
        'name': '週報',
        'producer': 'OpenClaw',
        'schedule': 'Sat 14:00 UTC',
        'frequency': 'weekly_sat',
        'verify_pattern': 'blog/{date}-weekly-report.html',
        'max_age_hours': 168,  # 7 days
    },
    'deep_article': {
        'name': '深度文章',
        'producer': 'OpenClaw',
        'schedule': 'Sat 16:00 UTC',
        'frequency': 'weekly_sat',
        'verify_url': None,  # Checked by blog index
        'max_age_hours': 168,
    },
    'deep_report_us': {
        'name': '美股深度個股報告',
        'producer': 'OpenClaw',
        'schedule': 'Sat 10:00 UTC',
        'frequency': 'weekly_sat',
        'verify_url': 'https://stockiq.tw/reports/index.html',
        'max_age_hours': 168,
    },
    'deep_report_tw': {
        'name': '台股深度個股報告',
        'producer': 'OpenClaw',
        'schedule': 'Sat 10:00 UTC',
        'frequency': 'weekly_sat',
        'verify_url': 'https://stockiq.tw/tw/reports/index.html',
        'max_age_hours': 168,
    },
    'earnings_calendar': {
        'name': '財報日曆',
        'producer': 'OpenClaw',
        'schedule': 'Sat 10:00 UTC',
        'frequency': 'weekly_sat',
        'verify_url': 'https://raw.githubusercontent.com/{repo}/{branch}/data/earnings_roe.json',
        'freshness_field': 'generated_at',
        'max_age_hours': 168,
    },
    'monthly_report': {
        'name': '月報',
        'producer': 'OpenClaw',
        'schedule': '1st 06:00 UTC',
        'frequency': 'monthly',
        'max_age_hours': 744,  # ~31 days
    },
    'supply_demand': {
        'name': '供需追蹤',
        'producer': 'OpenClaw',
        'schedule': '1st 10:00 UTC',
        'frequency': 'monthly',
        'max_age_hours': 744,
    },
    'market_intelligence': {
        'name': '市場情報',
        'producer': 'OpenClaw',
        'schedule': 'Mon-Fri 22:00 UTC',
        'frequency': 'daily_weekday',
        'verify_url': 'https://raw.githubusercontent.com/{repo}/{branch}/data/newsroom_report.json',
        'freshness_field': 'generated_at',
        'max_age_hours': 48,
    },
}


def check_url(url, timeout=10):
    """Check if URL returns 200."""
    try:
        r = requests.get(url, timeout=timeout, headers={'User-Agent': 'StockIQ-DeliveryManager'})
        return r.status_code == 200, r
    except:
        return False, None


def check_freshness(url, field, max_hours):
    """Check if JSON data at URL is fresh enough."""
    try:
        full_url = url.format(repo=REPO, branch=BRANCH)
        r = requests.get(f"{full_url}?t={int(datetime.now().timestamp())}", 
                        timeout=15, headers=HEADERS if 'api.github' in full_url else {})
        if r.status_code != 200:
            return 'error', f'HTTP {r.status_code}'
        
        data = r.json()
        date_str = data.get(field, '')
        if not date_str:
            return 'unknown', 'No date field'
        
        # Parse date
        # Parse ISO-ish dates
        try:
            # Strip timezone suffix for parsing
            clean = date_str.replace('+08:00', '').replace('+00:00', '').replace('Z', '').replace(' UTC', '').strip()
            if 'T' in clean:
                dt = datetime.strptime(clean[:19], '%Y-%m-%dT%H:%M:%S')
            else:
                dt = datetime.strptime(clean[:10], '%Y-%m-%d')
            # Adjust for TZ offset
            if '+08:00' in date_str:
                dt = dt - timedelta(hours=8)
            age_hours = (datetime.utcnow() - dt).total_seconds() / 3600
            if age_hours > max_hours:
                return 'stale', f'{date_str} ({age_hours:.0f}h ago, max={max_hours}h)'
            else:
                return 'fresh', f'{date_str} ({age_hours:.0f}h ago)'
        except Exception as e:
            return 'unknown', f'Cannot parse: {date_str} ({e})'
    except Exception as e:
        return 'error', str(e)


def check_cron_health():
    """Check OpenClaw cron job error counts."""
    try:
        with open('/data/.openclaw/cron/jobs.json') as f:
            data = json.load(f)
        
        results = {}
        for j in data['jobs']:
            if not j['enabled']:
                continue
            state = j.get('state', {})
            errors = state.get('consecutiveErrors', 0)
            last_status = state.get('lastStatus', 'never')
            last_ms = state.get('lastRunAtMs')
            last_dt = datetime.utcfromtimestamp(last_ms/1000).strftime('%Y-%m-%d %H:%M') if last_ms else 'never'
            
            if errors >= 5:
                status = 'critical'
            elif errors >= 2:
                status = 'warning'
            elif last_status == 'error':
                status = 'warning'
            else:
                status = 'ok'
            
            results[j['name']] = {
                'status': status,
                'errors': errors,
                'lastRun': last_dt,
                'lastStatus': last_status,
            }
        return results
    except Exception as e:
        return {'error': str(e)}


def get_expected_date(frequency):
    """Get the most recent expected delivery date."""
    now = datetime.utcnow()
    
    if frequency == 'daily_weekday':
        # Most recent weekday
        d = now
        while d.weekday() >= 5:  # Skip weekend
            d -= timedelta(days=1)
        return d.strftime('%Y-%m-%d')
    
    elif frequency == 'weekly_sat':
        # Weekly report uses Friday date (end of week)
        d = now
        while d.weekday() != 4:  # Friday
            d -= timedelta(days=1)
        return d.strftime('%Y-%m-%d')
    
    elif frequency == 'monthly':
        return f"{now.year}-{now.month:02d}-01"
    
    return now.strftime('%Y-%m-%d')


def run_audit():
    """Full delivery audit."""
    print(f"{'='*60}")
    print(f"StockIQ 報表交付審計 — {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}")
    print(f"{'='*60}")
    
    results = {
        'timestamp': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        'deliveries': {},
        'cron_health': {},
        'summary': {'ok': 0, 'warning': 0, 'critical': 0, 'unknown': 0},
    }
    
    # 1. Check cron health
    print("\n📋 Cron 健康狀態:")
    cron = check_cron_health()
    results['cron_health'] = cron
    for name, info in cron.items():
        if isinstance(info, dict):
            icon = {'ok': '✅', 'warning': '🟡', 'critical': '🔴'}.get(info['status'], '❓')
            err_str = f" ({info['errors']} errors)" if info['errors'] > 0 else ""
            print(f"  {icon} {name:40s} last={info['lastRun']}{err_str}")
    
    # 2. Check deliveries
    print("\n📦 報表交付狀態:")
    
    for key, spec in DELIVERY_SCHEDULE.items():
        status = 'unknown'
        detail = ''
        expected_date = get_expected_date(spec['frequency'])
        
        # Check by freshness
        if spec.get('verify_url') and spec.get('freshness_field'):
            status, detail = check_freshness(
                spec['verify_url'], spec['freshness_field'], spec['max_age_hours']
            )
        
        # Check by URL existence
        elif spec.get('verify_url'):
            url = spec['verify_url'].format(
                repo=REPO, branch=BRANCH, date=expected_date
            )
            ok, _ = check_url(url)
            if ok:
                status = 'delivered'
                detail = f'URL OK ({expected_date})'
            else:
                status = 'missing'
                detail = f'URL 404 ({url})'
        
        # Check by pattern
        elif spec.get('verify_pattern'):
            pattern = spec['verify_pattern'].format(date=expected_date)
            # Check via GitHub API
            api_url = f"https://api.github.com/repos/{REPO}/contents/{pattern}"
            try:
                r = requests.get(api_url, headers=HEADERS, params={'ref': BRANCH}, timeout=10)
                if r.status_code == 200:
                    status = 'delivered'
                    detail = f'{pattern} exists'
                else:
                    status = 'missing'
                    detail = f'{pattern} not found'
            except:
                status = 'error'
                detail = 'API error'
        
        # Map to severity
        if status in ('fresh', 'delivered'):
            severity = 'ok'
        elif status == 'stale':
            severity = 'warning'
        elif status == 'missing':
            severity = 'critical'
        else:
            severity = 'unknown'
        
        results['deliveries'][key] = {
            'name': spec['name'],
            'producer': spec['producer'],
            'status': status,
            'detail': detail,
            'severity': severity,
            'expected_date': expected_date,
        }
        results['summary'][severity] += 1
        
        icon = {'ok': '✅', 'warning': '🟡', 'critical': '🔴', 'unknown': '❓'}.get(severity, '❓')
        print(f"  {icon} {spec['name']:20s} [{spec['producer']:8s}] {status:10s} {detail}")
    
    # 3. Summary
    s = results['summary']
    print(f"\n{'='*60}")
    print(f"總結: ✅{s['ok']} 🟡{s['warning']} 🔴{s['critical']} ❓{s['unknown']}")
    
    if s['critical'] > 0:
        print("\n⚠️ 未交報表:")
        for key, d in results['deliveries'].items():
            if d['severity'] == 'critical':
                print(f"  🔴 {d['name']} ({d['producer']}) — {d['detail']}")
    
    if s['warning'] > 0:
        print("\n⚠️ 資料過期:")
        for key, d in results['deliveries'].items():
            if d['severity'] == 'warning':
                print(f"  🟡 {d['name']} ({d['producer']}) — {d['detail']}")
    
    # 4. Check interlock log (Gate 1 results)
    print("\n🔒 Interlock 記錄 (Gate 1):")
    try:
        with open('/data/workspace/data/interlock_log.json') as f:
            ilog = json.load(f)
        recent = [e for e in ilog.get('entries', []) 
                  if e.get('timestamp', '') > (datetime.utcnow() - timedelta(hours=24)).strftime('%Y-%m-%dT%H:%M:%SZ')]
        
        passes = sum(1 for e in recent if e['status'] == 'pass')
        fails = sum(1 for e in recent if e['status'] == 'FAIL')
        results['interlock'] = {'pass': passes, 'fail': fails, 'recent': recent[-5:]}
        
        if fails > 0:
            print(f"  ⚠️ {fails} FAIL in last 24h:")
            for e in recent:
                if e['status'] == 'FAIL':
                    print(f"    🔴 {e['name']}: {e.get('detail','')}")
        else:
            print(f"  ✅ {passes} checks passed in last 24h")
    except FileNotFoundError:
        print("  ℹ️ No interlock log yet")
        results['interlock'] = {'pass': 0, 'fail': 0, 'recent': []}

    # Save status
    status_path = '/data/workspace/data/delivery_status.json'
    os.makedirs(os.path.dirname(status_path), exist_ok=True)
    with open(status_path, 'w') as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    print(f"\n💾 Status saved to {status_path}")
    
    return results


if __name__ == '__main__':
    results = run_audit()
    
    # Exit code based on severity
    if results['summary']['critical'] > 0:
        sys.exit(2)
    elif results['summary']['warning'] > 0:
        sys.exit(1)
    else:
        sys.exit(0)


def update_delivery_page(results):
    """Regenerate delivery.html with latest status."""
    try:
        # Read the template from gh-pages
        api_url = f"https://api.github.com/repos/{REPO}/contents/delivery.html"
        r = requests.get(api_url, headers=HEADERS, params={'ref': BRANCH})
        sha = r.json().get('sha') if r.status_code == 200 else None
        
        # Quick update: just replace the summary numbers and status values
        # For now, regenerate the full page via generate_delivery_page.py
        import subprocess
        subprocess.run([
            sys.executable, '/data/workspace/scripts/generate_delivery_page.py'
        ], timeout=30, capture_output=True)
        print("✅ delivery.html updated")
    except Exception as e:
        print(f"⚠️ delivery.html update failed: {e}")
