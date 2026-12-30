#!/usr/bin/env python3
"""Generate delivery.html from delivery_status.json."""
import json, os, sys, subprocess

def main():
    status_path = '/data/workspace/data/delivery_status.json'
    if not os.path.exists(status_path):
        print("❌ No delivery_status.json found")
        return
    
    # delivery_manager.py already saves the files locally
    # This script just ensures they get pushed
    GH_TOKEN = os.environ.get('GH_TOKEN', '')
if not GH_TOKEN:
    _gh_key_path = '/data/.openclaw/secrets/gh_token'
    if os.path.exists(_gh_key_path):
        with open(_gh_key_path) as _f:
            GH_TOKEN = _f.read().strip()
    
    if GH_TOKEN:
        import requests, base64
        REPO = 'smartlife-calendar/AI-Investment-HQ'
        HEADERS = {'Authorization': f'token {GH_TOKEN}'}
        
        with open(status_path) as f:
            status = json.load(f)
        
        api_url = f"https://api.github.com/repos/{REPO}/contents/data/delivery_status.json"
        r = requests.get(api_url, headers=HEADERS, params={'ref': 'gh-pages'})
        sha = r.json().get('sha') if r.status_code == 200 else None
        
        encoded = base64.b64encode(json.dumps(status, indent=2, ensure_ascii=False).encode('utf-8')).decode('utf-8')
        payload = {
            'message': f"📋 Delivery status update {status.get('timestamp','')[:10]}",
            'content': encoded,
            'branch': 'gh-pages',
        }
        if sha:
            payload['sha'] = sha
        
        r = requests.put(api_url, headers=HEADERS, json=payload)
        print(f"delivery_status.json push (API): {r.status_code}")
    else:
        # Git push fallback
        try:
            subprocess.run(['git', 'add', 'data/delivery_status.json'],
                          cwd='/data/workspace', capture_output=True, timeout=10)
            result = subprocess.run(['git', 'diff', '--cached', '--quiet'],
                                   cwd='/data/workspace', capture_output=True, timeout=5)
            if result.returncode == 0:
                print("ℹ️ Nothing to commit")
                return
            subprocess.run(['git', 'commit', '-m', '📋 Delivery status update'],
                          cwd='/data/workspace', capture_output=True, timeout=15)
            result = subprocess.run(['git', 'push', 'origin', 'gh-pages'],
                                   cwd='/data/workspace', capture_output=True, text=True, timeout=30)
            if result.returncode == 0:
                print("✅ Pushed via git")
            else:
                print(f"⚠️ Git push failed: {result.stderr[:100]}")
        except Exception as e:
            print(f"⚠️ Git push error: {e}")

if __name__ == '__main__':
    main()
