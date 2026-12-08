#!/usr/bin/env python3
"""
Fetch fundamental data for ALL Taiwan stocks from official sources:
1. TWSE BWIBBU_d → PE/PB/殖利率 (1,082 上市)
2. TWSE OpenData t187ap05_L → 月營收 (1,082 上市)
3. FinMind → PE/PB/月營收 for TPEx stocks not in TWSE

Output: tw/data/tw_fundamentals.json
"""
import json, requests, time, os, base64
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor

API = "https://api.github.com/repos/smartlife-calendar/AI-Investment-HQ"
GH_TOKEN = os.environ.get("GH_TOKEN", "")
HEADERS = {"Authorization": f"token {GH_TOKEN}", "Accept": "application/vnd.github.v3+json"}

TW_TZ = timezone(timedelta(hours=8))


def fetch_twse_pe_pb():
    """Fetch PE/PB/殖利率 for all TWSE listed stocks."""
    now = datetime.now(TW_TZ)
    date_str = now.strftime("%Y%m%d")
    
    url = f"https://www.twse.com.tw/rwd/zh/afterTrading/BWIBBU_d?date={date_str}&selectType=ALL&response=json"
    r = requests.get(url, timeout=15)
    data = r.json()
    
    if data.get("stat") != "OK" or not data.get("data"):
        # Try yesterday
        yesterday = (now - timedelta(days=1)).strftime("%Y%m%d")
        url = f"https://www.twse.com.tw/rwd/zh/afterTrading/BWIBBU_d?date={yesterday}&selectType=ALL&response=json"
        r = requests.get(url, timeout=15)
        data = r.json()
    
    results = {}
    for row in data.get("data", []):
        # Fields: 證券代號, 證券名稱, 收盤價, 殖利率(%), 股利年度, 本益比, 股價淨值比, 財報年/季
        code = row[0].strip()
        try:
            pe = float(row[5]) if row[5] not in ('-', '', ' ') else None
        except:
            pe = None
        try:
            pb = float(row[6]) if row[6] not in ('-', '', ' ') else None
        except:
            pb = None
        try:
            div_yield = float(row[3]) if row[3] not in ('-', '', ' ') else None
        except:
            div_yield = None
        
        results[code] = {
            "pe": pe,
            "pb": pb,
            "div_yield": div_yield,
            "source": "TWSE"
        }
    
    print(f"TWSE PE/PB: {len(results)} stocks (PE: {sum(1 for v in results.values() if v['pe'])}, PB: {sum(1 for v in results.values() if v['pb'])})")
    return results


def fetch_twse_revenue():
    """Fetch monthly revenue for all TWSE listed stocks."""
    url = "https://openapi.twse.com.tw/v1/opendata/t187ap05_L"
    r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
    data = r.json()
    
    results = {}
    for row in data:
        code = row["公司代號"].strip()
        try:
            rev = int(row.get("營業收入-當月營收", "0").replace(",", "")) * 1000  # thousands → actual
        except:
            rev = 0
        try:
            rev_prev = int(row.get("營業收入-上月營收", "0").replace(",", "")) * 1000
        except:
            rev_prev = 0
        try:
            rev_yoy_pct = float(row.get("營業收入-去年同月增減(%)", "0"))
        except:
            rev_yoy_pct = 0
        try:
            rev_mom_pct = float(row.get("營業收入-上月比較增減(%)", "0"))
        except:
            rev_mom_pct = 0
        try:
            cum_rev = int(row.get("累計營業收入-當月累計營收", "0").replace(",", "")) * 1000
        except:
            cum_rev = 0
        try:
            cum_rev_prev = int(row.get("累計營業收入-去年累計營收", "0").replace(",", "")) * 1000
        except:
            cum_rev_prev = 0
        try:
            cum_yoy_pct = float(row.get("累計營業收入-前期比較增減(%)", "0"))
        except:
            cum_yoy_pct = 0
        
        period = row.get("資料年月", "")  # e.g. "11506"
        
        results[code] = {
            "revenue": rev,
            "rev_prev_month": rev_prev,
            "rev_yoy_pct": round(rev_yoy_pct, 1),
            "rev_mom_pct": round(rev_mom_pct, 1),
            "cum_revenue": cum_rev,
            "cum_yoy_pct": round(cum_yoy_pct, 1),
            "period": period,
            "industry": row.get("產業別", ""),
        }
    
    print(f"TWSE Revenue: {len(results)} stocks")
    return results


def fetch_finmind_pe(code):
    """Fetch PE/PB from FinMind for a single TPEx stock."""
    try:
        r = requests.get(
            f"https://api.finmindtrade.com/api/v4/data?dataset=TaiwanStockPER&data_id={code}&start_date=2026-08-01",
            timeout=10
        )
        d = r.json()
        rows = d.get("data", [])
        if rows:
            latest = rows[-1]
            return {
                "pe": latest.get("PER"),
                "pb": latest.get("PBR"),
                "div_yield": latest.get("dividend_yield"),
                "source": "FinMind"
            }
    except:
        pass
    return None


def fetch_finmind_revenue(code):
    """Fetch monthly revenue from FinMind for a single stock."""
    try:
        r = requests.get(
            f"https://api.finmindtrade.com/api/v4/data?dataset=TaiwanStockMonthRevenue&data_id={code}&start_date=2026-01-01",
            timeout=10
        )
        d = r.json()
        rows = d.get("data", [])
        if len(rows) >= 2:
            latest = rows[-1]
            prev = rows[-2]
            rev = latest["revenue"]
            prev_rev = prev["revenue"]
            mom = round((rev / prev_rev - 1) * 100, 1) if prev_rev else 0
            
            # YoY: find same month last year
            target_month = latest["revenue_month"]
            target_year = latest["revenue_year"] - 1
            yoy_rev = None
            for r in rows:
                if r["revenue_month"] == target_month and r["revenue_year"] == target_year:
                    yoy_rev = r["revenue"]
                    break
            yoy = round((rev / yoy_rev - 1) * 100, 1) if yoy_rev else None
            
            return {
                "revenue": rev,
                "rev_prev_month": prev_rev,
                "rev_yoy_pct": yoy,
                "rev_mom_pct": mom,
                "period": f"{latest['revenue_year']}/{latest['revenue_month']}",
            }
    except:
        pass
    return None


def compute_revenue_signals(rev_data):
    """Compute revenue-based signals."""
    signals = {}
    for code, d in rev_data.items():
        yoy = d.get("rev_yoy_pct") or 0
        mom = d.get("rev_mom_pct") or 0
        
        score = 0
        tags = []
        
        # YoY growth scoring
        if yoy > 50:
            score += 3
            tags.append("🔥營收爆發")
        elif yoy > 20:
            score += 2
            tags.append("📈營收高成長")
        elif yoy > 0:
            score += 1
        elif yoy < -20:
            score -= 2
            tags.append("⚠️營收衰退")
        elif yoy < 0:
            score -= 1
        
        # MoM momentum
        if mom > 15:
            score += 1
            tags.append("月增強勁")
        elif mom < -15:
            score -= 1
        
        signals[code] = {
            "rev_score": score,
            "rev_tags": tags,
        }
    
    return signals


def run():
    now = datetime.now(TW_TZ)
    print(f"=== Fetch TW Fundamentals {now.strftime('%Y-%m-%d %H:%M')} ===")
    
    # Step 1: TWSE PE/PB (all 1,082 listed stocks)
    pe_data = fetch_twse_pe_pb()
    
    # Step 2: TWSE Revenue (all 1,082 listed stocks)
    rev_data = fetch_twse_revenue()
    
    # Step 3: Find TPEx stocks missing from TWSE data
    # Load current signals to get all stock codes
    try:
        r = requests.get(f"{API}/contents/tw/data/tw_signals.json?ref=gh-pages", headers=HEADERS, timeout=15)
        r2 = requests.get(f"{API}/git/blobs/{r.json()['sha']}", headers=HEADERS, timeout=30)
        sig_data = json.loads(base64.b64decode(r2.json()["content"]).decode())
        all_codes = set(s.get("code", "") for s in sig_data.get("signals", []) if s.get("code"))
    except:
        all_codes = set()
    
    missing_pe = [c for c in all_codes if c not in pe_data and len(c) == 4]
    missing_rev = [c for c in all_codes if c not in rev_data and len(c) == 4]
    
    print(f"Missing PE for {len(missing_pe)} TPEx stocks")
    print(f"Missing Rev for {len(missing_rev)} TPEx stocks")
    
    # Fetch TPEx PE via FinMind (rate-limited, batch of 50 most important)
    if missing_pe:
        batch = missing_pe[:50]  # FinMind free tier has limits
        print(f"Fetching {len(batch)} TPEx PE from FinMind...")
        with ThreadPoolExecutor(max_workers=4) as ex:
            results = list(ex.map(fetch_finmind_pe, batch))
        for code, result in zip(batch, results):
            if result:
                pe_data[code] = result
        fetched = sum(1 for r in results if r)
        print(f"  Got {fetched}/{len(batch)}")
        time.sleep(1)
    
    # Fetch TPEx revenue via FinMind
    if missing_rev:
        batch = missing_rev[:50]
        print(f"Fetching {len(batch)} TPEx revenue from FinMind...")
        with ThreadPoolExecutor(max_workers=4) as ex:
            results = list(ex.map(fetch_finmind_revenue, batch))
        for code, result in zip(batch, results):
            if result:
                rev_data[code] = result
        fetched = sum(1 for r in results if r)
        print(f"  Got {fetched}/{len(batch)}")
    
    # Step 4: Compute revenue signals
    rev_signals = compute_revenue_signals(rev_data)
    
    # Step 5: Merge into output
    output = {
        "generated_at": now.isoformat(),
        "pe_pb": {},
        "revenue": {},
        "summary": {
            "total_pe": len(pe_data),
            "total_revenue": len(rev_data),
            "has_pe": sum(1 for v in pe_data.values() if v.get("pe")),
            "rev_growth_30pct": sum(1 for v in rev_data.values() if (v.get("rev_yoy_pct") or 0) > 30),
            "rev_decline_20pct": sum(1 for v in rev_data.values() if (v.get("rev_yoy_pct") or 0) < -20),
        }
    }
    
    for code in all_codes:
        if code in pe_data:
            output["pe_pb"][code] = pe_data[code]
        if code in rev_data:
            rev = rev_data[code].copy()
            sig = rev_signals.get(code, {})
            rev.update(sig)
            output["revenue"][code] = rev
    
    print(f"\nOutput: {len(output['pe_pb'])} PE/PB, {len(output['revenue'])} revenue")
    print(f"Summary: {output['summary']}")
    
    # Push to gh-pages
    content = json.dumps(output, ensure_ascii=False, allow_nan=False)
    r = requests.get(f"{API}/contents/tw/data/tw_fundamentals.json?ref=gh-pages", headers=HEADERS, timeout=10)
    body = {
        "message": f"tw fundamentals {now.strftime('%m/%d')}",
        "content": base64.b64encode(content.encode()).decode(),
        "branch": "gh-pages"
    }
    if r.status_code == 200:
        body["sha"] = r.json()["sha"]
    r2 = requests.put(f"{API}/contents/tw/data/tw_fundamentals.json", headers=HEADERS, json=body, timeout=30)
    if r2.status_code in (200, 201):
        print(f"✅ Pushed tw_fundamentals.json → {r2.json()['commit']['sha'][:7]}")
    else:
        print(f"❌ Push failed: {r2.status_code}")
    
    return output


if __name__ == "__main__":
    run()
