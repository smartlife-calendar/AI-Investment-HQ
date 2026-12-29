# HEARTBEAT.md — System Health Monitor

## 1. Cron Health Check
Check cron job error counts:
```python
import json
with open('/data/.openclaw/cron/jobs.json') as f:
    data = json.load(f)
alerts = []
for j in data['jobs']:
    if not j['enabled']:
        continue
    errors = j.get('state', {}).get('consecutiveErrors', 0)
    if errors >= 3:
        alerts.append(f"🔴 {j['name']}: {errors} consecutive errors")
    elif errors >= 1:
        alerts.append(f"🟡 {j['name']}: {errors} error(s)")
if alerts:
    REPORT('\n'.join(alerts))
```

## 2. Content Delivery Verification
Verify key URLs return 200 and data is fresh:
- `https://stockiq.tw/data/signals.json` → check `date` field is within 48h (weekday) or 96h (weekend)
- `https://stockiq.tw/tw/data/tw_signals.json` → same
- `https://stockiq.tw/data/earnings_roe.json` → `generated_at` within 7 days
- `https://stockiq.tw/reports/index.html` → 200
- `https://stockiq.tw/tw/reports/index.html` → 200
- `https://stockiq.tw/blog/index.html` → 200

If any data is stale or URL is down → alert user.

## 3. Report Delivery Tracker
Check that scheduled reports were actually delivered:
- **Weekly report** (Saturday): `blog/YYYY-MM-DD-weekly-report.html` exists for most recent Saturday
- **Deep stock reports** (Saturday): check `reports/index.html` modified within 7 days
- **Monthly report** (1st): check `blog/YYYY-MM-monthly-report.html` exists on 2nd+

If a report is missing → alert user with what's missing and offer to generate.

## 4. 追蹤清單過期檢查
Check `data/followup_tracker.json` for overdue items:
```python
import json
from datetime import datetime
today = datetime.utcnow().strftime('%Y-%m-%d')
with open('data/followup_tracker.json') as f:
    data = json.load(f)
items = data.get('nodes', data.get('items', data)) if isinstance(data, dict) else data
overdue = []
for item in items:
    if not isinstance(item, dict):
        continue
    status = item.get('status', '')
    if status in ('resolved', 'closed'):
        continue
    deadline = item.get('deadline', '')
    if deadline and deadline < today:
        overdue.append(f"⏰ {item.get('id','?')} {item.get('ticker','?')}: {item.get('topic', item.get('what_to_track','?'))[:50]} (期限 {deadline})")
if overdue:
    REPORT('追蹤清單有過期項目:\n' + '\n'.join(overdue))
```

When overdue items found:
- Search for latest news/data on each overdue item
- Update `followup_tracker.json` with findings
- If resolved → mark `status: resolved`, add `resolution` and `closed_date`
- If still open → update `deadline` to next logical check date
- Regenerate `tracking.html` after any changes

## 5. Pulse QA Alert Check
Check if `data/pulse_alert.json` exists:
```python
import json, os
alert_path = 'data/pulse_alert.json'
if os.path.exists(alert_path):
    with open(alert_path) as f:
        alert = json.load(f)
    REPORT(alert['message'])
```
If alert exists → notify user with score + draft path. After user reviews, delete the alert file.

## 6. DO NOT
- Do NOT run pipeline scripts locally
- Do NOT run full data collection
- Do NOT generate health alerts for non-critical items during night (23:00-08:00 UTC)
