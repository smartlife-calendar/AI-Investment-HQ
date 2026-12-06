#!/usr/bin/env python3
"""
Gate 1: Interlock — 生產後立即驗證
每個報告生成後呼叫 verify() 確認交付成功。
失敗會記錄到 data/interlock_log.json 供審計使用。
"""
import json, os, time, requests
from datetime import datetime

LOG_PATH = '/data/workspace/data/interlock_log.json'

def _load_log():
    try:
        with open(LOG_PATH) as f:
            return json.load(f)
    except:
        return {'entries': []}

def _save_log(log):
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    # Keep only last 100 entries
    log['entries'] = log['entries'][-100:]
    with open(LOG_PATH, 'w') as f:
        json.dump(log, f, indent=2, ensure_ascii=False)

def verify_url(url, name, timeout=15, retries=3):
    """Verify a URL returns 200. Retry with backoff."""
    for attempt in range(retries):
        try:
            r = requests.get(f"{url}?t={int(time.time())}", timeout=timeout)
            if r.status_code == 200:
                entry = {
                    'timestamp': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
                    'name': name,
                    'url': url,
                    'status': 'pass',
                    'http': 200,
                }
                log = _load_log()
                log['entries'].append(entry)
                _save_log(log)
                print(f"  🔒 Interlock PASS: {name} → 200")
                return True
            else:
                if attempt < retries - 1:
                    time.sleep(5 * (attempt + 1))
        except Exception as e:
            if attempt < retries - 1:
                time.sleep(5 * (attempt + 1))
    
    # Failed after retries
    entry = {
        'timestamp': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        'name': name,
        'url': url,
        'status': 'FAIL',
        'detail': f'Failed after {retries} attempts',
    }
    log = _load_log()
    log['entries'].append(entry)
    _save_log(log)
    print(f"  🔒 Interlock FAIL: {name} → not reachable after {retries} attempts")
    return False

def verify_json_fresh(url, date_field, name, max_age_hours=48, headers=None):
    """Verify JSON at URL has fresh data."""
    try:
        r = requests.get(f"{url}?t={int(time.time())}", timeout=15, headers=headers or {})
        if r.status_code != 200:
            _log_fail(name, f'HTTP {r.status_code}')
            return False
        
        data = r.json()
        date_str = data.get(date_field, '')
        if not date_str:
            _log_fail(name, f'No {date_field} field')
            return False
        
        # Parse
        clean = date_str.replace('+08:00','').replace('+00:00','').replace('Z','').strip()
        from datetime import timedelta
        dt = datetime.strptime(clean[:19], '%Y-%m-%dT%H:%M:%S')
        if '+08:00' in date_str:
            dt = dt - timedelta(hours=8)
        
        age = (datetime.utcnow() - dt).total_seconds() / 3600
        if age > max_age_hours:
            _log_fail(name, f'Stale: {age:.0f}h old (max {max_age_hours}h)')
            return False
        
        entry = {
            'timestamp': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
            'name': name,
            'status': 'pass',
            'data_age_hours': round(age, 1),
        }
        log = _load_log()
        log['entries'].append(entry)
        _save_log(log)
        print(f"  🔒 Interlock PASS: {name} → {age:.0f}h old")
        return True
    except Exception as e:
        _log_fail(name, str(e))
        return False

def _log_fail(name, detail):
    entry = {
        'timestamp': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        'name': name,
        'status': 'FAIL',
        'detail': detail,
    }
    log = _load_log()
    log['entries'].append(entry)
    _save_log(log)
    print(f"  🔒 Interlock FAIL: {name} → {detail}")
