#!/usr/bin/env python3
"""Taiwan stock signal backtesting — retrospective performance check."""
import os, json, base64, requests, time
import yfinance as yf

GH_TOKEN = os.environ.get("GH_TOKEN", "")
HEADERS = {"Authorization": f"token {GH_TOKEN}", "Accept": "application/vnd.github.v3+json"}
API = "https://api.github.com/repos/smartlife-calendar/AI-Investment-HQ"

def get_signals():
    r = requests.get(f"{API}/contents/tw/data/tw_signals.json?ref=gh-pages", headers=HEADERS, timeout=15)
    sha = r.json()['sha']
    r2 = requests.get(f"{API}/git/blobs/{sha}", headers=HEADERS, timeout=15)
    return json.loads(base64.b64decode(r2.json()['content']).decode())

def check_perf(code, periods=[5, 10, 20]):
    for suffix in [".TW", ".TWO"]:
        try:
            t = yf.Ticker(f"{code}{suffix}")
            hist = t.history(period="3mo")
            if len(hist) >= max(periods) + 1:
                cur = hist['Close'].iloc[-1]
                return {f"{p}d": round((cur - hist['Close'].iloc[-(p+1)]) / hist['Close'].iloc[-(p+1)] * 100, 2) for p in periods}
        except:
            pass
    return None

def run():
    data = get_signals()
    sigs = data['signals']
    
    categories = {
        'BUY': [s for s in sigs if s['action'] == 'BUY'],
        'WATCH': [s for s in sigs if s['action'] == 'WATCH'],
        'NEUTRAL': [s for s in sigs if s['action'] == 'NEUTRAL'],
        'REDUCE': [s for s in sigs if s['action'] == 'REDUCE'],
        'AVOID': [s for s in sigs if s['action'] == 'AVOID'],
    }
    
    results = {}
    for cat, items in categories.items():
        sample = items[:30]
        perfs = []
        for s in sample:
            r = check_perf(s['code'])
            if r:
                perfs.append({**r, "code": s['code'], "name": s['name'][:4], "score": s['score']})
            if len(perfs) >= 20:
                break
        
        if perfs:
            summary = {}
            for p in ['5d', '10d', '20d']:
                vals = [r[p] for r in perfs if p in r]
                if vals:
                    summary[p] = {
                        "avg": round(sum(vals) / len(vals), 2),
                        "win_rate": round(sum(1 for v in vals if v > 0) / len(vals) * 100, 1),
                        "n": len(vals),
                        "best": max(vals),
                        "worst": min(vals),
                    }
            results[cat] = {"summary": summary, "stocks": perfs}
    
    # Benchmark
    try:
        taiex = yf.Ticker("^TWII")
        hist = taiex.history(period="3mo")
        if len(hist) >= 21:
            cur = hist['Close'].iloc[-1]
            benchmark = {f"{p}d": round((cur - hist['Close'].iloc[-(p+1)]) / hist['Close'].iloc[-(p+1)] * 100, 2) for p in [5, 10, 20]}
            results["benchmark"] = benchmark
    except:
        pass
    
    results["generated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ")
    
    # Push to GitHub
    out = json.dumps(results, ensure_ascii=False, separators=(',', ':'))
    r = requests.get(f"{API}/contents/tw/data/tw_backtest.json?ref=gh-pages", headers=HEADERS, timeout=10)
    sha = r.json().get("sha") if r.status_code == 200 else None
    body = {"message": "TW backtest update", "content": base64.b64encode(out.encode()).decode(), "branch": "gh-pages"}
    if sha:
        body["sha"] = sha
    r2 = requests.put(f"{API}/contents/tw/data/tw_backtest.json", headers=HEADERS, json=body, timeout=30)
    r2.raise_for_status()
    print(f"✅ tw/data/tw_backtest.json → {r2.json()['commit']['sha'][:7]}")
    
    # Print summary
    print("\n=== 台股訊號回測 ===\n")
    for cat in ['BUY', 'WATCH', 'NEUTRAL', 'REDUCE', 'AVOID']:
        if cat not in results:
            continue
        s = results[cat]['summary']
        line = f"{cat:<8}"
        for p in ['5d', '10d', '20d']:
            if p in s:
                d = s[p]
                line += f"  {p}: {d['avg']:+5.1f}% 勝{d['win_rate']:.0f}%"
        print(line)
    
    if 'benchmark' in results:
        b = results['benchmark']
        print(f"\n大盤      5d: {b.get('5d',0):+5.1f}%  10d: {b.get('10d',0):+5.1f}%  20d: {b.get('20d',0):+5.1f}%")

if __name__ == "__main__":
    run()
