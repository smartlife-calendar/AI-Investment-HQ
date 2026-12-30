#!/usr/bin/env python3
"""Generate earnings reports for SCAN_TICKERS stocks.
Only regenerates when new quarterly data is detected (mostRecentQuarter changed).
Runs weekly (Saturday) as part of run_daily.sh pipeline."""

import sys, os, json, base64, time
from datetime import datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from earnings_shared import generate_earnings_report, SCAN_TICKERS
import requests
import yfinance as yf

GH_TOKEN = os.environ.get("GH_TOKEN", "")
if not GH_TOKEN:
    _gh_key_path = '/data/.openclaw/secrets/gh_token'
    if os.path.exists(_gh_key_path):
        with open(_gh_key_path) as _f:
            GH_TOKEN = _f.read().strip()
H = {"Authorization": f"token {GH_TOKEN}", "Accept": "application/vnd.github.v3+json"}
API = "https://api.github.com/repos/smartlife-calendar/AI-Investment-HQ"

CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "earnings_cache.json")


def load_cache():
    """Load cache of last-generated quarter per stock."""
    if os.path.exists(CACHE_FILE):
        with open(CACHE_FILE) as f:
            return json.load(f)
    return {}


def save_cache(cache):
    with open(CACHE_FILE, "w") as f:
        json.dump(cache, f, indent=2)


def get_quarter_label(mrq_ts):
    """Convert mostRecentQuarter timestamp to label like '2026Q2-0630'."""
    if not mrq_ts:
        return None
    dt = datetime.fromtimestamp(mrq_ts)
    q = (dt.month - 1) // 3 + 1
    return f"{dt.year}Q{q}-{dt.strftime('%m%d')}"


def run(force=False):
    print(f"📋 Earnings Reports — checking {len(SCAN_TICKERS)} stocks")
    t0 = time.time()

    cache = load_cache()

    # Phase 1: Check which stocks have new earnings data
    print("🔍 Checking for new quarterly data...")
    to_update = []
    unchanged = 0
    errors = 0

    for i, sym in enumerate(SCAN_TICKERS):
        try:
            info = yf.Ticker(sym).info
            mrq_ts = info.get("mostRecentQuarter")
            quarter_label = get_quarter_label(mrq_ts)

            cached_quarter = cache.get(sym, {}).get("quarter")

            if force or quarter_label != cached_quarter:
                to_update.append({"symbol": sym, "quarter_label": quarter_label, "mrq_ts": mrq_ts})
            else:
                unchanged += 1
        except Exception as e:
            errors += 1

        if (i + 1) % 30 == 0:
            print(f"  Checked {i+1}/{len(SCAN_TICKERS)} (update={len(to_update)}, unchanged={unchanged})")
        time.sleep(0.3)  # Light rate limit

    print(f"  ✅ Check done: {len(to_update)} need update, {unchanged} unchanged, {errors} errors [{time.time()-t0:.0f}s]")

    if not to_update:
        print("✅ All earnings reports up to date")
        return True

    # Phase 2: Generate reports for stocks with new data
    print(f"\n📝 Generating {len(to_update)} reports...")
    results = []
    failed = []

    for i, item in enumerate(to_update):
        sym = item["symbol"]
        time.sleep(1.5)

        ok = False
        for attempt in range(3):
            try:
                result = generate_earnings_report(sym)
                if result and isinstance(result, tuple) and len(result[0]) > 100:
                    ql = item["quarter_label"] or result[1] or "latest"
                    results.append({
                        "symbol": sym,
                        "html": result[0],
                        "quarter_label": ql,
                        "meta": result[2] if len(result) > 2 and isinstance(result[2], dict) else {}
                    })
                    # Update cache
                    cache[sym] = {"quarter": item["quarter_label"], "generated": time.strftime("%Y-%m-%d")}
                    ok = True
                    break
            except Exception as e:
                if "Rate limited" in str(e) or "429" in str(e):
                    time.sleep(5 * (attempt + 1))
                    continue
                break

        if not ok:
            failed.append(sym)

        if (i + 1) % 20 == 0:
            print(f"  {i+1}/{len(to_update)} ({len(results)} ok, {len(failed)} failed) [{time.time()-t0:.0f}s]")
            save_cache(cache)  # Incremental save

    print(f"\n✅ Generated {len(results)} reports, {len(failed)} failed [{time.time()-t0:.0f}s]")
    if failed:
        print(f"  Failed: {', '.join(failed[:20])}")

    # Save cache even if some failed (so we don't re-check unchanged ones)
    save_cache(cache)

    if not results:
        print("❌ No new reports to push")
        return len(failed) == 0

    # Phase 3: Push to GitHub
    print("\n=== Pushing to GitHub ===")
    ref = requests.get(f"{API}/git/refs/heads/gh-pages", headers=H, timeout=10).json()
    commit_sha = ref["object"]["sha"]
    commit_obj = requests.get(f"{API}/git/commits/{commit_sha}", headers=H, timeout=10).json()
    tree_sha = commit_obj["tree"]["sha"]

    tree_items = []

    for r in results:
        sym = r["symbol"]
        ql = r["quarter_label"]
        filename = f"earnings/{sym.lower()}-{ql.lower()}.html"

        blob = requests.post(f"{API}/git/blobs", headers=H, json={
            "content": r["html"], "encoding": "utf-8"
        }, timeout=15).json()

        tree_items.append({"path": filename, "mode": "100644", "type": "blob", "sha": blob["sha"]})

    # Build index from ALL existing reports + new ones
    # Get existing files
    r_dir = requests.get(f"{API}/contents/earnings?ref=gh-pages", headers=H, timeout=10)
    existing_files = {}
    if r_dir.status_code == 200:
        for f in r_dir.json():
            if f["name"].endswith(".html") and f["name"] != "index.html":
                sym = f["name"].split("-")[0].upper()
                existing_files[sym] = f["name"]

    # Override with new filenames
    for r2 in results:
        sym = r2["symbol"]
        ql = r2["quarter_label"]
        existing_files[sym] = f"{sym.lower()}-{ql.lower()}.html"

    # Build index
    today = time.strftime("%Y/%m/%d")
    idx = f'''<!DOCTYPE html><html lang="zh-TW"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>財報解讀總覽 — StockIQ</title>
<style>
body{{font-family:-apple-system,BlinkMacSystemFont,sans-serif;max-width:800px;margin:0 auto;padding:16px;background:#f8fafc;color:#1e293b}}
a{{color:#6366f1;text-decoration:none}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:6px;margin-top:12px}}
.s{{background:white;padding:8px;border-radius:6px;border-left:3px solid #6366f1;font-size:13px;font-weight:600;box-shadow:0 1px 2px rgba(0,0,0,0.05)}}
.s:hover{{background:#f1f5f9}}
.s small{{display:block;font-weight:400;font-size:10px;color:#94a3b8;margin-top:2px}}
.new{{border-left-color:#16a34a}}
</style></head><body>
<div style="margin-bottom:8px"><a href="/">← 返回總覽</a></div>
<h1>📋 財報解讀總覽</h1>
<p style="color:#64748b;font-size:13px">{len(existing_files)} 支股票 · 最後更新 {today}</p>
<div class="grid">'''

    new_syms = {r2["symbol"] for r2 in results}
    for sym in sorted(existing_files.keys()):
        fname = existing_files[sym]
        # Extract quarter from filename
        parts = fname.replace(".html", "").split("-", 1)
        quarter_display = parts[1].upper() if len(parts) > 1 else ""
        is_new = sym in new_syms
        cls = ' class="s new"' if is_new else ' class="s"'
        new_badge = " 🆕" if is_new else ""
        idx += f'<a href="{fname}"{cls}>{sym}{new_badge}<small>{quarter_display}</small></a>'

    idx += '</div></body></html>'

    blob = requests.post(f"{API}/git/blobs", headers=H, json={
        "content": idx, "encoding": "utf-8"
    }, timeout=15).json()
    tree_items.append({"path": "earnings/index.html", "mode": "100644", "type": "blob", "sha": blob["sha"]})

    new_tree = requests.post(f"{API}/git/trees", headers=H, json={
        "base_tree": tree_sha, "tree": tree_items
    }, timeout=30).json()

    new_commit = requests.post(f"{API}/git/commits", headers=H, json={
        "message": f"Earnings: {len(results)} updated ({time.strftime('%Y-%m-%d')})",
        "tree": new_tree["sha"],
        "parents": [commit_sha]
    }, timeout=15).json()

    requests.patch(f"{API}/git/refs/heads/gh-pages", headers=H, json={
        "sha": new_commit["sha"]
    }, timeout=10)

    print(f"✅ Pushed {len(tree_items)} files → {new_commit['sha'][:7]}")
    return True


if __name__ == "__main__":
    force = "--force" in sys.argv
    success = run(force=force)
    sys.exit(0 if success else 1)
