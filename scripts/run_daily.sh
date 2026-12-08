#!/bin/bash
# StockIQ US+TW daily pipeline
# Restored from git history + updated for RUN_MODE
cd "$(dirname "$0")/.."

ERRORS=""

echo "=== Preflight Check ==="
python3 scripts/preflight_check.py || { echo "❌ Preflight failed"; exit 1; }

echo "=== Step 1: update_data.py ==="
python3 scripts/update_data.py || ERRORS="${ERRORS}❌ update_data.py\n"

echo "=== Step 2: update_briefing.py ==="
python3 scripts/update_briefing.py || ERRORS="${ERRORS}⚠️ update_briefing.py\n"

echo "=== Step 3: update_smartdata.py ==="
python3 scripts/update_smartdata.py || echo "⚠️ update_smartdata.py (non-critical)"

echo "=== Step 4: generate_signal_map.py ==="
python3 scripts/generate_signal_map.py || echo "⚠️ generate_signal_map.py (non-critical)"

echo "=== Step 5: generate_signals.py ==="
python3 scripts/generate_signals.py || ERRORS="${ERRORS}❌ generate_signals.py\n"

echo "=== Step 6: collect_stock_news.py ==="
python3 scripts/collect_stock_news.py || echo "⚠️ collect_stock_news.py (non-critical)"

echo "=== Step 7: collect_sector_flow.py ==="
python3 scripts/collect_sector_flow.py --daily --summary --push || echo "⚠️ collect_sector_flow.py (non-critical)"

echo "=== Step 8: record_signals.py ==="
python3 scripts/record_signals.py || echo "⚠️ record_signals.py (non-critical)"

echo "=== Step 9: paper_trading.py ==="
python3 scripts/paper_trading.py || echo "⚠️ paper_trading.py (non-critical)"

echo "=== Step 10: event_calendar.py ==="
python3 scripts/event_calendar.py || echo "⚠️ event_calendar.py (non-critical)"

echo "=== Step 11: market_monitor.py ==="
python3 scripts/market_monitor.py || echo "⚠️ market_monitor.py (non-critical)"

echo "=== Step 12: TW — update_tw_data.py ==="
python3 scripts/update_tw_data.py || ERRORS="${ERRORS}⚠️ update_tw_data.py\n"

echo "=== Step 13: TW — paper_trading_tw.py ==="
python3 scripts/paper_trading_tw.py || echo "⚠️ paper_trading_tw.py (non-critical)"

# Saturday-only tasks
DOW=$(date -u +%u)
if [ "$DOW" = "6" ]; then
    echo "=== Saturday: breakout_watchlist.py ==="
    python3 scripts/breakout_watchlist.py || echo "⚠️ breakout_watchlist.py"
    
    echo "=== Saturday: update_backtest.py ==="
    python3 scripts/update_backtest.py || echo "⚠️ update_backtest.py"
else
    echo "=== Weekday: discover_tickers.py ==="
    python3 scripts/discover_tickers.py || echo "⚠️ discover_tickers.py"
fi

# Sync main←gh-pages
echo "=== Sync main←gh-pages ==="
python3 -c "
import json, base64, urllib.request, os
GH_TOKEN = os.environ.get('GH_TOKEN', '')
REPO = 'smartlife-calendar/AI-Investment-HQ'
H = {'Authorization': f'token {GH_TOKEN}', 'Accept': 'application/vnd.github.v3+json', 'Content-Type': 'application/json'}
with urllib.request.urlopen(urllib.request.Request(f'https://api.github.com/repos/{REPO}/contents/index.html?ref=gh-pages', headers=H)) as r:
    d = json.loads(r.read()); content = d['content']
for path in ['index.html', 'frontend/index.html']:
    try:
        with urllib.request.urlopen(urllib.request.Request(f'https://api.github.com/repos/{REPO}/contents/{path}?ref=main', headers=H)) as r:
            sha = json.loads(r.read())['sha']
    except: sha = None
    payload = {'message': 'Sync main←gh-pages (auto)', 'content': content, 'branch': 'main'}
    if sha: payload['sha'] = sha
    urllib.request.urlopen(urllib.request.Request(f'https://api.github.com/repos/{REPO}/contents/{path}', data=json.dumps(payload).encode(), headers=H, method='PUT'), timeout=30)
print('✅ main synced from gh-pages')
" 2>&1 || echo "⚠️ main sync failed (non-critical)"

# Validate + auto-fix NaN
echo "=== Validate live data ==="
for f in signals.json alpha.json accumulation.json; do
    LIVE=$(curl -sf "https://stockiq.tw/data/${f}?t=$(date +%s)" 2>/dev/null)
    if [ -n "$LIVE" ] && echo "$LIVE" | grep -q "NaN"; then
        echo "⚠️ ${f} has NaN — fixing..."
        python3 scripts/fix_nan.py "data/${f}" 2>&1
    fi
done

if [ -n "$ERRORS" ]; then
    echo "=== ⚠️ Errors ==="
    echo -e "$ERRORS"
    HEARTBEAT_STATUS="warn"
else
    echo "=== ✅ All done ==="
    HEARTBEAT_STATUS="ok"
fi

# Railway Heartbeat — 寫一個 JSON 到 gh-pages，GitHub Actions 檢查它
echo "=== Railway Heartbeat ==="
python3 -c "
import json, base64, urllib.request, os
from datetime import datetime, timezone
GH_TOKEN = os.environ.get('GH_TOKEN', '')
if not GH_TOKEN:
    print('⚠️ No GH_TOKEN, skip heartbeat')
    exit(0)
REPO = 'smartlife-calendar/AI-Investment-HQ'
H = {'Authorization': f'token {GH_TOKEN}', 'Accept': 'application/vnd.github.v3+json', 'Content-Type': 'application/json'}
heartbeat = {
    'timestamp': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
    'status': '${HEARTBEAT_STATUS}',
    'errors': '''${ERRORS}'''.strip() if '${HEARTBEAT_STATUS}' == 'warn' else '',
    'pipeline_version': 'run_daily.sh v2',
}
content = base64.b64encode(json.dumps(heartbeat, indent=2).encode()).decode()
# Get SHA
try:
    req = urllib.request.Request(f'https://api.github.com/repos/{REPO}/contents/data/railway_heartbeat.json?ref=gh-pages', headers=H)
    sha = json.loads(urllib.request.urlopen(req).read()).get('sha')
except: sha = None
payload = {'message': '💓 Railway heartbeat', 'content': content, 'branch': 'gh-pages'}
if sha: payload['sha'] = sha
try:
    urllib.request.urlopen(urllib.request.Request(f'https://api.github.com/repos/{REPO}/contents/data/railway_heartbeat.json', data=json.dumps(payload).encode(), headers=H, method='PUT'), timeout=30)
    print('✅ Heartbeat sent')
except Exception as e:
    print(f'⚠️ Heartbeat failed: {e}')
" 2>&1
