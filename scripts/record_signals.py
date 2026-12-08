#!/usr/bin/env python3
"""
Record daily BUY/SCALE_IN signals for performance tracking.
Appends to data/signal_record.json on gh-pages.
"""
import os, json, base64, urllib.request
from datetime import datetime, timedelta, timezone

GH_TOKEN = os.environ.get("GH_TOKEN", "")
REPO = "smartlife-calendar/AI-Investment-HQ"
API = f"https://api.github.com/repos/{REPO}"
H = {"Authorization": f"token {GH_TOKEN}", "Accept": "application/vnd.github.v3+json"}

def gh_get(path):
    try:
        req = urllib.request.Request(f"{API}/contents/{path}?ref=gh-pages", headers=H)
        d = json.loads(urllib.request.urlopen(req, timeout=15).read())
        return json.loads(base64.b64decode(d["content"]).decode()), d["sha"]
    except:
        return None, None

def gh_put(path, data, msg):
    encoded = base64.b64encode(json.dumps(data, ensure_ascii=False, indent=2).encode()).decode()
    _, sha = gh_get(path)
    payload = {"message": msg, "content": encoded, "branch": "gh-pages"}
    if sha: payload["sha"] = sha
    req = urllib.request.Request(f"{API}/contents/{path}", data=json.dumps(payload).encode(),
        headers={**H, "Content-Type": "application/json"}, method="PUT")
    r = json.loads(urllib.request.urlopen(req, timeout=30).read())
    return r.get("commit", {}).get("sha", "?")[:7]

def run():
    now = datetime.now(timezone(timedelta(hours=8)))
    today = now.strftime("%Y-%m-%d")
    print(f"📝 Recording signals — {today}")
    
    # Get current signals
    signals, _ = gh_get("data/signals.json")
    if not signals:
        print("❌ Cannot fetch signals.json")
        return
    
    regime = signals.get("market_regime", {}).get("regime", "?")
    buys = [s for s in signals.get("signals", []) if s.get("action") in ("BUY", "SCALE_IN")]
    
    print(f"  Regime: {regime}, BUY/SCALE_IN: {len(buys)}")
    
    # Get existing record
    record, _ = gh_get("data/signal_record.json")
    if not record:
        record = {"entries": [], "metadata": {"created": today, "description": "每日訊號記錄（真實數據）"}}
    
    # Check if today already recorded
    existing_dates = set(e["date"] for e in record["entries"])
    if today in existing_dates:
        print(f"  Already recorded for {today}")
        return
    
    # Add today's signals
    for s in buys:
        record["entries"].append({
            "date": today,
            "symbol": s.get("symbol"),
            "action": s.get("action"),
            "score": s.get("score", 0),
            "price": s.get("price", 0),
            "regime": regime,
            "confidence": s.get("confidence", 0),
        })
    
    record["metadata"]["last_updated"] = today
    record["metadata"]["total_entries"] = len(record["entries"])
    
    # Keep only last 6 months
    cutoff = (now - timedelta(days=180)).strftime("%Y-%m-%d")
    record["entries"] = [e for e in record["entries"] if e["date"] >= cutoff]
    
    sha = gh_put("data/signal_record.json", record, f"Signal record {today}: {len(buys)} entries")
    print(f"  ✅ → {sha} ({len(record['entries'])} total entries)")

if __name__ == "__main__":
    run()
