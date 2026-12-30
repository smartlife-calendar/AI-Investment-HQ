#!/usr/bin/env python3
"""
Update earnings_roe.json with fresh upcoming earnings dates.
Runs weekly to keep the research page calendar current.
"""
import json, os, sys, time, base64, requests
from datetime import datetime, timedelta
import yfinance as yf

GH_TOKEN = os.environ.get('GH_TOKEN', '')
if not GH_TOKEN:
    _gh_key_path = '/data/.openclaw/secrets/gh_token'
    if os.path.exists(_gh_key_path):
        with open(_gh_key_path) as _f:
            GH_TOKEN = _f.read().strip()
REPO = 'smartlife-calendar/AI-Investment-HQ'
BRANCH = 'gh-pages'
HEADERS = {'Authorization': f'token {GH_TOKEN}'}

# Top 60 stocks to track earnings dates for
EARNINGS_TICKERS = [
    "AAPL","MSFT","NVDA","AMZN","GOOGL","META","TSLA","AVGO","JPM","LLY",
    "V","XOM","UNH","MA","JNJ","PG","HD","ABBV","WMT","BAC",
    "NFLX","CRM","CVX","ORCL","KO","PEP","ACN","MCD","COST","ADBE",
    "TMO","CSCO","ABT","DHR","TXN","QCOM","AMD","INTC","AMAT","MU",
    "LRCX","KLAC","MRVL","SNDK","PANW","CRWD","PLTR","CRM","SNOW","MDB",
    "LMT","NOC","BA","RTX","GD",
    "PYPL","SQ","COIN","SOFI","NU",
]

def get_earnings_dates():
    """Fetch next earnings date for tracked tickers."""
    upcoming = []
    today = datetime.now().strftime('%Y-%m-%d')
    
    for i, ticker in enumerate(EARNINGS_TICKERS):
        try:
            stock = yf.Ticker(ticker)
            cal = stock.calendar
            if cal is not None and not (hasattr(cal, 'empty') and cal.empty):
                if isinstance(cal, dict):
                    ed = cal.get('Earnings Date')
                    if ed:
                        date_str = str(ed[0])[:10] if isinstance(ed, list) else str(ed)[:10]
                        if date_str >= today:
                            upcoming.append({
                                'symbol': ticker,
                                'date': date_str,
                                'days': (datetime.strptime(date_str, '%Y-%m-%d') - datetime.now()).days
                            })
            time.sleep(0.3)
        except Exception as e:
            pass
        
        if (i + 1) % 20 == 0:
            print(f"  Checked {i+1}/{len(EARNINGS_TICKERS)}")
    
    upcoming.sort(key=lambda x: x['date'])
    return upcoming

def main():
    print(f"📅 Updating earnings calendar — {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    
    # Fetch current earnings_roe.json
    api_url = f"https://api.github.com/repos/{REPO}/contents/data/earnings_roe.json"
    r = requests.get(api_url, headers=HEADERS, params={'ref': BRANCH})
    if r.status_code != 200:
        print(f"❌ Failed to fetch earnings_roe.json: {r.status_code}")
        return False
    
    data = r.json()
    sha = data['sha']
    content = json.loads(base64.b64decode(data['content']).decode('utf-8'))
    
    # Update upcoming earnings
    upcoming = get_earnings_dates()
    print(f"  Found {len(upcoming)} upcoming earnings dates")
    
    content['upcoming_earnings'] = upcoming
    content['generated_at'] = datetime.now().strftime('%Y-%m-%dT%H:%M:%S+08:00')
    
    # Push
    encoded = base64.b64encode(json.dumps(content, ensure_ascii=False, indent=2).encode('utf-8')).decode('utf-8')
    payload = {
        'message': f'📅 Earnings calendar update — {len(upcoming)} upcoming',
        'content': encoded,
        'branch': BRANCH,
        'sha': sha,
    }
    r = requests.put(api_url, headers=HEADERS, json=payload)
    if r.status_code in (200, 201):
        print(f"✅ Earnings calendar updated: {len(upcoming)} upcoming dates")
        # Gate 1: Interlock
        try:
            from interlock import verify_json_fresh
            verify_json_fresh(
                f'https://raw.githubusercontent.com/{REPO}/{BRANCH}/data/earnings_roe.json',
                'generated_at', '財報日曆', max_age_hours=24,
                headers=HEADERS
            )
        except Exception:
            pass
        return True
    else:
        print(f"❌ Push failed: {r.status_code}")
        return False

if __name__ == '__main__':
    success = main()
    sys.exit(0 if success else 1)
