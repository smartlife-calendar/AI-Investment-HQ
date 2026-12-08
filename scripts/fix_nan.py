#!/usr/bin/env python3
"""Fix NaN/Infinity in a JSON file on gh-pages."""
import sys, os, json, base64, urllib.request

GH_TOKEN = os.environ.get("GH_TOKEN", "")
REPO = "smartlife-calendar/AI-Investment-HQ"
H = {"Authorization": f"token {GH_TOKEN}", "Accept": "application/vnd.github.v3+json", "Content-Type": "application/json"}

def fix(path):
    # Read raw content
    url = f"https://raw.githubusercontent.com/{REPO}/gh-pages/{path}"
    with urllib.request.urlopen(urllib.request.Request(url, headers={"Authorization": f"token {GH_TOKEN}"}), timeout=15) as r:
        raw = r.read().decode()
    
    if "NaN" not in raw and "Infinity" not in raw:
        print(f"  ✅ {path} is clean")
        return
    
    fixed = raw.replace("NaN", "null").replace("-Infinity", "null").replace("Infinity", "null")
    json.loads(fixed)  # validate
    
    # Get SHA
    url2 = f"https://api.github.com/repos/{REPO}/contents/{path}?ref=gh-pages"
    with urllib.request.urlopen(urllib.request.Request(url2, headers=H)) as r:
        sha = json.loads(r.read())["sha"]
    
    payload = {"message": f"Auto-fix NaN in {path}", "content": base64.b64encode(fixed.encode()).decode(), "branch": "gh-pages", "sha": sha}
    urllib.request.urlopen(urllib.request.Request(
        f"https://api.github.com/repos/{REPO}/contents/{path}",
        data=json.dumps(payload).encode(), headers=H, method="PUT"), timeout=15)
    print(f"  ✅ {path} NaN fixed")

if __name__ == "__main__":
    fix(sys.argv[1])
