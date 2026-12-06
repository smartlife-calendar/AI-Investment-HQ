#!/usr/bin/env python3
"""Generate delivery.html from delivery_status.json."""
import json, os, sys, requests, base64
from datetime import datetime

GH_TOKEN = os.environ.get('GH_TOKEN', '')
REPO = 'smartlife-calendar/AI-Investment-HQ'
HEADERS = {'Authorization': f'token {GH_TOKEN}'}

def main():
    with open('/data/workspace/data/delivery_status.json') as f:
        status = json.load(f)
    
    # Same HTML generation as above but reads from status file
    # (keeping it simple - just update the JSON data endpoint)
    
    # Push status JSON so the page can read it client-side
    api_url = f"https://api.github.com/repos/{REPO}/contents/data/delivery_status.json"
    r = requests.get(api_url, headers=HEADERS, params={'ref': 'gh-pages'})
    sha = r.json().get('sha') if r.status_code == 200 else None
    
    encoded = base64.b64encode(json.dumps(status, indent=2, ensure_ascii=False).encode('utf-8')).decode('utf-8')
    payload = {
        'message': f"📋 Delivery status update {status['timestamp'][:10]}",
        'content': encoded,
        'branch': 'gh-pages',
    }
    if sha:
        payload['sha'] = sha
    
    r = requests.put(api_url, headers=HEADERS, json=payload)
    print(f"delivery_status.json push: {r.status_code}")

if __name__ == '__main__':
    main()
