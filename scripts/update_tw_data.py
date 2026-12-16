#!/usr/bin/env python3
"""StockIQ Taiwan — 台股數據收集 (TWSE + TPEx + Yahoo Finance)"""

import os, json, time, base64, urllib.request, math, pandas as pd
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor

TW_TZ = timezone(timedelta(hours=8))
GH_TOKEN = os.environ.get("GH_TOKEN", "")
if not GH_TOKEN:
    _gt = '/data/.openclaw/secrets/gh_token'
    if os.path.exists(_gt):
        with open(_gt) as _gf:
            GH_TOKEN = _gf.read().strip()
API = "https://api.github.com/repos/smartlife-calendar/AI-Investment-HQ"
GH_HEADERS = {"Authorization": f"token {GH_TOKEN}", "Accept": "application/vnd.github.v3+json"}

def gh_put(path, content, msg):
    """Push file to gh-pages branch."""
    try:
        r = urllib.request.urlopen(urllib.request.Request(
            f"{API}/contents/{path}?ref=gh-pages", headers=GH_HEADERS), timeout=10)
        sha = json.loads(r.read())["sha"]
    except: sha = None
    payload = {"message": msg, "content": base64.b64encode(content.encode()).decode(), "branch": "gh-pages"}
    if sha: payload["sha"] = sha
    req = urllib.request.Request(f"{API}/contents/{path}",
        data=json.dumps(payload).encode(),
        headers={**GH_HEADERS, "Content-Type": "application/json"}, method="PUT")
    r = json.loads(urllib.request.urlopen(req, timeout=30).read())
    return r.get("commit", {}).get("sha", "?")[:7]


# ── TWSE API ──
def fetch_twse_prices():
    """上市股票日行情 — 全市場一次抓。使用 rwd API（更新較快）。"""
    url = "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?response=json&type=ALLBUT0999"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 StockIQ/1.0"})
    resp = urllib.request.urlopen(req, timeout=15)
    data = json.loads(resp.read())
    
    if data.get("stat") != "OK":
        # Fallback to OpenAPI
        print("  ⚠️ rwd API failed, falling back to OpenAPI")
        url2 = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
        req2 = urllib.request.Request(url2, headers={"User-Agent": "Mozilla/5.0 StockIQ/1.0"})
        resp2 = urllib.request.urlopen(req2, timeout=15)
        return json.loads(resp2.read()), None
    
    # Parse rwd format into OpenAPI-compatible format
    results = []
    twse_date = data.get("date", "")
    for table in data.get("tables", []):
        for row in table.get("data", []):
            if not isinstance(row, list) or len(row) < 10:
                continue
            code = row[0].strip()
            if not code or len(code) != 4 or not code.isdigit():
                continue
            # Extract change sign from HTML tag
            change_sign = ""
            if "color:green" in str(row[9]):
                change_sign = "-"
            change_val = row[10].strip().replace(",", "") if len(row) > 10 else "0"
            try:
                change_num = float(change_val)
                if change_sign == "-":
                    change_num = -change_num
            except:
                change_num = 0
            
            close_str = row[8].strip().replace(",", "") if row[8].strip() != "--" else "0"
            vol_str = row[2].strip().replace(",", "") if row[2].strip() != "--" else "0"
            
            results.append({
                "Code": code,
                "Name": row[1].strip(),
                "ClosingPrice": close_str,
                "Change": str(change_num),
                "TradeVolume": vol_str,
            })
    
    print(f"  rwd date: {twse_date}, {len(results)} stocks")
    return results, twse_date

def _fetch_with_retry(url, retries=3, timeout=15):
    """Fetch URL with retry for transient network errors."""
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
                "Accept": "application/json",
            })
            resp = urllib.request.urlopen(req, timeout=timeout)
            return json.loads(resp.read())
        except Exception as e:
            print(f"  ⚠️ attempt {attempt+1}/{retries} failed: {e}")
            if attempt < retries - 1:
                time.sleep(3 * (attempt + 1))
    raise Exception(f"All {retries} attempts failed for {url}")

def fetch_twse_per():
    """PER/PBR/殖利率 — 全市場。"""
    return _fetch_with_retry("https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL")

def fetch_twse_institutional(date_str):
    """三大法人買賣超 — 指定日期 YYYYMMDD。"""
    url = f"https://www.twse.com.tw/rwd/zh/fund/T86?response=json&date={date_str}&selectType=ALL"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 StockIQ/1.0"})
    resp = urllib.request.urlopen(req, timeout=15)
    data = json.loads(resp.read())
    if data.get("stat") != "OK":
        return []
    fields = data.get("fields", [])
    rows = data.get("data", [])
    results = {}
    for row in rows:
        code = row[0].strip()
        if not code or len(code) != 4 or not code.isdigit():
            continue
        def parse_int(s):
            try: return int(s.replace(",", ""))
            except: return 0
        results[code] = {
            "foreign_buy": parse_int(row[2]),
            "foreign_sell": parse_int(row[3]),
            "foreign_net": parse_int(row[4]),
            "trust_buy": parse_int(row[8]),
            "trust_sell": parse_int(row[9]),
            "trust_net": parse_int(row[10]),
            "dealer_net": parse_int(row[11]),
            "total_net": parse_int(row[18]) if len(row) > 18 else 0,
        }
    return results

def fetch_twse_margin(date_str):
    """融資融券 — 指定日期。"""
    url = f"https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?response=json&date={date_str}&selectType=ALL"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 StockIQ/1.0"})
    resp = urllib.request.urlopen(req, timeout=15)
    data = json.loads(resp.read())
    if data.get("stat") != "OK":
        return {}
    results = {}
    for table in data.get("tables", []):
        for row in table.get("data", []):
            code = row[0].strip() if row else ""
            if not code or len(code) != 4 or not code.isdigit():
                continue
            def parse_int(s):
                try: return int(s.replace(",", ""))
                except: return 0
            results[code] = {
                "margin_buy": parse_int(row[2]) if len(row) > 2 else 0,
                "margin_sell": parse_int(row[3]) if len(row) > 3 else 0,
                "margin_balance": parse_int(row[5]) if len(row) > 5 else 0,
                "short_sell": parse_int(row[7]) if len(row) > 7 else 0,
                "short_balance": parse_int(row[11]) if len(row) > 11 else 0,
            }
    return results

def fetch_tpex_prices():
    """櫃買股票行情（with retry for Cloudflare 520）。"""
    url = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes"
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
                "Accept": "application/json",
            })
            resp = urllib.request.urlopen(req, timeout=20)
            return json.loads(resp.read())
        except Exception as e:
            print(f"  TPEx attempt {attempt+1}/3 failed: {e}")
            if attempt < 2:
                time.sleep(5 * (attempt + 1))
    print("  ⚠️ TPEx 全部失敗，只用上市數據")
    return []

def fetch_twse_company_info():
    """上市公司基本資料 — 含產業別。"""
    url = "https://openapi.twse.com.tw/v1/opendata/t187ap03_L"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 StockIQ/1.0"})
    resp = urllib.request.urlopen(req, timeout=15)
    return json.loads(resp.read())


# ── Yahoo Finance Deep Scan ──
def fetch_yahoo_deep(sym):
    """Fetch ROE/FCF/quarterly from Yahoo Finance."""
    import yfinance as yf
    try:
        t = yf.Ticker(sym)
        info = t.info
        result = {
            "symbol": sym.replace(".TW", "").replace(".TWO", ""),
            "roe": info.get("returnOnEquity"),
            "roa": info.get("returnOnAssets"),
            "fcf": info.get("freeCashflow"),
            "ocf": info.get("operatingCashflow"),
            "fwd_pe": info.get("forwardPE"),
            "peg": info.get("pegRatio"),
            "beta": info.get("beta"),
            "rev_growth": info.get("revenueGrowth"),
            "earn_growth": info.get("earningsGrowth"),
            "gross_margin": info.get("grossMargins"),
            "op_margin": info.get("operatingMargins"),
            "profit_margin": info.get("profitMargins"),
            "debt_equity": info.get("debtToEquity"),
            "current_ratio": info.get("currentRatio"),
            "target_price": info.get("targetMeanPrice"),
            "n_analysts": info.get("numberOfAnalystOpinions", 0),
            "recommendation": info.get("recommendationMean"),
            "mcap_b": round(info.get("marketCap", 0) / 1e9, 1) if info.get("marketCap") else None,
            "eps": info.get("trailingEps"),
            "fwd_eps": info.get("forwardEps"),
            "sector": info.get("sector", ""),
            "industry": info.get("industry", ""),
            "short_ratio": info.get("shortRatio"),
            "inst_pct": info.get("heldPercentInstitutions"),
            "insider_pct": info.get("heldPercentInsiders"),
        }
        # DSO & DIO from quarterly data
        try:
            bs = t.quarterly_balance_sheet
            inc = t.quarterly_financials
            if bs is not None and inc is not None and len(bs.columns) >= 2:
                dso_list, dio_list = [], []
                for i in range(min(4, len(bs.columns))):
                    d = bs.columns[i]
                    ar = bs.loc["Accounts Receivable", d] if "Accounts Receivable" in bs.index else None
                    inv = bs.loc["Inventory", d] if "Inventory" in bs.index else None
                    rev = inc.loc["Total Revenue", d] if "Total Revenue" in inc.index else None
                    cogs = inc.loc["Cost Of Revenue", d] if "Cost Of Revenue" in inc.index else None
                    if ar and rev and rev > 0:
                        dso_list.append(round(float(ar) / (float(rev) / 90), 1))
                    if inv and cogs and cogs > 0:
                        dio_list.append(round(float(inv) / (float(cogs) / 90), 1))
                if dso_list:
                    result["dso"] = dso_list[0]  # latest quarter
                    if len(dso_list) >= 2:
                        result["dso_prev"] = dso_list[1]  # previous quarter
                if dio_list:
                    result["dio"] = dio_list[0]
                    if len(dio_list) >= 2:
                        result["dio_prev"] = dio_list[1]
                # Quarterly gross margin + trend
                gm_list = []
                for i in range(min(4, len(inc.columns))):
                    d = inc.columns[i]
                    rev = inc.loc["Total Revenue", d] if "Total Revenue" in inc.index else None
                    cogs = inc.loc["Cost Of Revenue", d] if "Cost Of Revenue" in inc.index else None
                    if rev and cogs and float(rev) > 0:
                        gm_list.append(round((float(rev) - float(cogs)) / float(rev) * 100, 1))
                if gm_list:
                    result["gm_q"] = gm_list  # [latest, prev, ...]
        except:
            pass
        return result
    except:
        return {"symbol": sym.replace(".TW", "").replace(".TWO", "")}


# ── Cyclical Industry Detection ──
# These industries have earnings cycles where low PE = peak earnings = most expensive
CYCLICAL_INDUSTRIES = {
    "營建", "建材營造",           # 交屋潮週期
    "航運", "航運業",             # 運價週期
    "鋼鐵",                     # 原物料價格週期
    "玻璃", "玻璃陶瓷",          # 原物料週期
    "造紙",                     # 紙漿價格週期
    "橡膠",                     # 原物料週期
    "汽車",                     # 庫存週期
    "塑膠",                     # 石化價格週期
    "化工",                     # 化學品價格週期
    "水泥",                     # 營建連動
    "光電",                     # 面板報價週期
    "紡織",                     # 訂單週期
    "油電", "油電燃氣",          # 能源價格週期
}

def is_cyclical(industry, sector):
    """Check if a stock belongs to a cyclical industry."""
    for name in [industry, sector]:
        if name and name in CYCLICAL_INDUSTRIES:
            return True
    return False

def cyclical_adjustment(score, reasons, risk_notes, data, industry):
    """
    Adjust scoring for cyclical stocks:
    - PE/PEG bonus cancelled (low PE at peak = trap)
    - Revenue YoY bonus capped (one-time surge ≠ growth)
    - High inventory days penalty increased
    - Add P/B as primary valuation
    """
    adj = 0
    
    # 1. Cancel PE-based bonuses — for cyclicals, low PE often means peak earnings
    pe = data.get("pe")
    if pe and 0 < pe < 10:
        adj -= 2  # Offset the PE bonus that was already given
        risk_notes.append(f"⚠️週期股PE{pe:.1f}(盈利頂峰陷阱)")
    
    # 2. Cap revenue YoY bonus — one-time delivery/price spike
    yahoo = data.get("yahoo", {})
    rev_growth = yahoo.get("rev_growth")
    if rev_growth and rev_growth > 1.0:  # >100% YoY
        adj -= 1  # Offset excessive growth bonus
        risk_notes.append(f"⚠️週期性營收暴增(非持續)")
    
    # 3. Increase inventory penalty
    dio = yahoo.get("dio")
    if dio and dio > 200:
        adj -= 2
        risk_notes.append(f"⚠️庫存天數{dio:.0f}天(週期頂部)")
    elif dio and dio > 100:
        adj -= 1
    
    # 4. ROE spike penalty — cyclical ROE spikes are not sustainable
    roe = yahoo.get("roe")
    if roe and roe > 0.3:  # >30% ROE in cyclical = likely peak
        adj -= 1
        risk_notes.append("⚠️週期股高ROE(可能不持續)")
    
    # 5. Label it
    reasons.append(f"📊週期性產業({industry})")
    
    return score + adj

# ── Signal Generation ──
INDUSTRY_MAP = {
    "01": "水泥", "02": "食品", "03": "塑膠", "04": "紡織", "05": "電機",
    "06": "電纜", "08": "玻璃", "09": "造紙", "10": "鋼鐵", "11": "橡膠",
    "12": "汽車", "14": "營建", "15": "航運", "16": "觀光", "17": "金融",
    "18": "貿易", "20": "其他", "21": "化工", "22": "生技", "23": "油電",
    "24": "半導體", "25": "電腦週邊", "26": "光電", "27": "通信網路",
    "28": "電子零組件", "29": "電子通路", "30": "資訊服務", "31": "其他電子",
    "32": "文創", "35": "綠能", "36": "數位雲端",
    "37": "運動休閒", "38": "居家生活", "91": "存託憑證",
}

# Map INDUSTRY_MAP short names → TWSE official BFIAMU sector names (used in sector flow)
INDUSTRY_TO_SECTOR = {
    "水泥": "水泥", "食品": "食品", "塑膠": "塑膠",
    "紡織": "紡織纖維", "電機": "電機機械", "電纜": "電器電纜",
    "玻璃": "玻璃陶瓷", "造紙": "造紙", "鋼鐵": "鋼鐵", "橡膠": "橡膠", "汽車": "汽車",
    "半導體": "半導體", "電腦週邊": "電腦及週邊設備", "光電": "光電",
    "通信網路": "通信網路", "電子零組件": "電子零組件", "電子通路": "電子通路",
    "資訊服務": "資訊服務", "其他電子": "其他電子", "營建": "建材營造",
    "航運": "航運業", "觀光": "觀光餐旅", "金融": "金融保險",
    "貿易": "貿易百貨", "油電": "油電燃氣", "其他": "其他",
    "化工": "化學", "生技": "生技醫療",
    "綠能": "綠能環保", "數位雲端": "數位雲端", "文創": "其他",
    # Full names also map to themselves
    "紡織纖維": "紡織纖維", "電機機械": "電機機械", "電器電纜": "電器電纜",
    "化學": "化學", "生技醫療": "生技醫療", "玻璃陶瓷": "玻璃陶瓷",
    "電腦及週邊設備": "電腦及週邊設備", "建材營造": "建材營造",
    "航運業": "航運業", "觀光餐旅": "觀光餐旅", "金融保險": "金融保險",
    "貿易百貨": "貿易百貨", "油電燃氣": "油電燃氣",
    "綠能環保": "綠能環保", "運動休閒": "運動休閒", "居家生活": "居家生活",
}


def generate_tw_signals(stocks_data, market_regime=None):
    """Generate signals for Taiwan stocks based on institutional flows + fundamentals."""
    signals = []
    regime = (market_regime or {}).get("regime", "NEUTRAL")
    allow_new = (market_regime or {}).get("allow_new_entries", True)
    
    for code, data in stocks_data.items():
        score = 0
        reasons = []
        risk_notes = []
        
        # 1. Institutional flow signals
        inst = data.get("institutional", {})
        foreign_net = inst.get("foreign_net", 0)
        trust_net = inst.get("trust_net", 0)
        total_net = inst.get("total_net", 0)
        
        # Normalize by volume
        volume = data.get("volume", 0)
        if volume > 0:
            flow_ratio = total_net / volume
            if flow_ratio > 0.1:
                score += 3
                reasons.append(f"法人大買({flow_ratio*100:.0f}%成交量)")
            elif flow_ratio > 0.03:
                score += 1
                reasons.append("法人買超")
            elif flow_ratio < -0.1:
                score -= 3
                reasons.append(f"法人大賣({abs(flow_ratio)*100:.0f}%成交量)")
            elif flow_ratio < -0.03:
                score -= 1
                reasons.append("法人賣超")
            
            if foreign_net > 0 and trust_net > 0:
                score += 2
                reasons.append("外資+投信同買")
            elif foreign_net < 0 and trust_net < 0:
                score -= 2
                reasons.append("外資+投信同賣")
        
        # 2. Valuation
        pe = data.get("pe")
        pb = data.get("pb")
        div_yield = data.get("div_yield")
        
        if pe and pe > 0:
            if pe < 10:
                score += 1
                reasons.append(f"低PE({pe:.1f})")
            elif pe > 40:
                score -= 1
                risk_notes.append(f"高PE({pe:.1f})")
        
        if pb and pb > 0:
            if pb < 1:
                score += 1
                reasons.append(f"股價<淨值(PB={pb:.2f})")
        
        if div_yield and div_yield > 5:
            score += 1
            reasons.append(f"高殖利率({div_yield:.1f}%)")
        
        # 3. Margin trading risk
        margin = data.get("margin", {})
        margin_balance = margin.get("margin_balance", 0)
        if margin_balance > 50000:  # High margin balance
            risk_notes.append(f"融資餘額{margin_balance:,}張")
        
        # 4. Yahoo fundamentals — ROE÷P/B efficiency (same as US site)
        yahoo = data.get("yahoo", {})
        roe = yahoo.get("roe")
        pb = data.get("pb") or yahoo.get("pb")
        
        if roe is not None and pb and pb > 0 and roe > 0:
            roe_eff = roe / pb
            if roe_eff > 5:
                score += 3
                reasons.append(f"ROE效率極高({roe*100:.0f}%÷{pb:.1f}={roe_eff:.1f})")
            elif roe_eff > 3:
                score += 2
                reasons.append(f"高ROE效率({roe*100:.0f}%÷{pb:.1f}={roe_eff:.1f})")
            elif roe_eff > 1.5:
                score += 1
                reasons.append(f"ROE效率佳({roe*100:.0f}%÷{pb:.1f})")
            elif roe_eff < 0.5:
                score -= 2
                risk_notes.append(f"ROE效率低({roe*100:.0f}%÷{pb:.1f}={roe_eff:.1f})")
        elif roe is not None:
            if roe > 0.25:
                score += 2
                reasons.append(f"高ROE({roe*100:.0f}%)")
            elif roe < 0:
                score -= 2
                risk_notes.append(f"ROE為負({roe*100:.0f}%)")
        
        fcf = yahoo.get("fcf")
        if fcf is not None:
            if fcf < 0:
                risk_notes.append("FCF為負")
        
        rev_growth = yahoo.get("rev_growth")
        if rev_growth is not None:
            if rev_growth > 0.3:
                score += 1
                reasons.append(f"營收成長{rev_growth*100:.0f}%")
            elif rev_growth < -0.1:
                score -= 1
                risk_notes.append(f"營收衰退{rev_growth*100:.0f}%")
        
        # 5. Institutional trend (consecutive buy/sell, weekly/monthly)
        trend = data.get("inst_trend", {})
        if trend:
            cb = trend.get("consecutive_buy", 0)
            cs = trend.get("consecutive_sell", 0)
            wf = trend.get("week_foreign", 0)
            mf = trend.get("month_foreign", 0)
            
            if cb >= 5:
                score += 2
                reasons.append(f"外資連買{cb}日")
            elif cb >= 3:
                score += 1
                reasons.append(f"外資連買{cb}日")
            
            if cs >= 5:
                score -= 2
                reasons.append(f"外資連賣{cs}日")
            elif cs >= 3:
                score -= 1
                reasons.append(f"外資連賣{cs}日")
            
            # Trust consecutive
            tcb = trend.get("trust_consec_buy", 0)
            tcs = trend.get("trust_consec_sell", 0)
            if tcb >= 5:
                score += 1
                reasons.append(f"投信連買{tcb}日")
            elif tcb >= 3:
                reasons.append(f"投信連買{tcb}日")
            if tcs >= 5:
                score -= 1
                reasons.append(f"投信連賣{tcs}日")
            elif tcs >= 3:
                reasons.append(f"投信連賣{tcs}日")
            
            # Weekly/monthly momentum
            if wf > 0 and mf > 0:
                reasons.append(f"周月外資淨買")
            elif wf < 0 and mf < 0:
                risk_notes.append(f"周月外資淨賣")
        
        # 6. 籌碼集中度 (chip concentration)
        # High foreign% + institutional buying trend = concentrated
        # High margin balance + institutional selling = dispersed
        foreign_pct = data.get("foreign_pct", 0) or 0
        inst_pct_val = yahoo.get("inst_pct", 0) or 0
        margin_bal = (data.get("margin", {}).get("margin_balance", 0) or 0)
        volume_val = data.get("volume", 0) or 1
        
        # Concentration score
        chip_score = 0
        chip_label = ""
        if foreign_pct > 50: chip_score += 2
        elif foreign_pct > 30: chip_score += 1
        if inst_pct_val > 0.5: chip_score += 2
        elif inst_pct_val > 0.3: chip_score += 1
        if trend:
            cb = trend.get("consecutive_buy", 0)
            cs_val = trend.get("consecutive_sell", 0)
            mf_val = trend.get("month_foreign", 0)
            if cb >= 5 and mf_val > 0: chip_score += 2  # sustained buying
            elif cb >= 3: chip_score += 1
            if cs_val >= 5 and mf_val < 0: chip_score -= 2  # sustained selling
            elif cs_val >= 3: chip_score -= 1
        # margin as retail proxy
        if margin_bal > 50000: chip_score -= 1  # lots of retail leverage
        
        if chip_score >= 4: chip_label = "🔴籌碼極集中"
        elif chip_score >= 2: chip_label = "🟠籌碼集中"
        elif chip_score >= 0: chip_label = "⚪一般"
        else: chip_label = "🟢籌碼分散"
        
        # 6b. Cyclical industry adjustment
        sig_industry = data.get("industry", "") or ""
        sig_sector = data.get("sector", "") or ""
        if is_cyclical(sig_industry, sig_sector):
            score = cyclical_adjustment(score, reasons, risk_notes, data, sig_industry or sig_sector)
        
        # Determine action
        price = data.get("price", 0)
        change = data.get("change", 0)
        
        # Graduated regime filter — thresholds from backtest results:
        # 5-6分 stocks lose money even in STRONG_BULL (-1.03%)
        # 7分+ profitable in ALL regimes (+2.87~+3.83%)
        buy_threshold = 7  # default: only high-conviction
        if regime == "STRONG_BULL":
            buy_threshold = 7  # backtest: 5-6分虧, 7分+賺
        elif regime == "BULL":
            buy_threshold = 6
        elif regime == "NEUTRAL":
            buy_threshold = 5  # backtest: 5分在NEUTRAL也賺+3.45%
        elif regime == "CAUTION":
            buy_threshold = 6  # light filter
        elif regime == "BEAR":
            buy_threshold = 8  # only strongest
        
        if score >= buy_threshold:
            action = "BUY"
            action_zh = "🟢 買入"
            if regime in ("CAUTION", "BEAR"):
                risk_notes.append(f"大盤{(market_regime or {}).get('regime_zh','弱勢')}，建議降低倉位")
        elif score >= 5 and buy_threshold > 5:
            action = "WATCH"
            action_zh = "👀 觀望"
            if regime in ("CAUTION", "BEAR"):
                risk_notes.append(f"大盤{(market_regime or {}).get('regime_zh','弱勢')}，門檻提高至{buy_threshold}分")
            elif regime in ("STRONG_BULL", "BULL"):
                risk_notes.append(f"分數未達{buy_threshold}分門檻(回測5-6分報酬為負)")
        elif score >= 3:
            action = "WATCH"
            action_zh = "👀 觀望"
        elif score >= 1:
            action = "NEUTRAL"
            action_zh = "⚪ 中性"
        elif score >= -2:
            action = "REDUCE"
            action_zh = "🟠 減碼"
        else:
            action = "AVOID"
            action_zh = "⛔ 迴避"
        
        # 7. Liquidity filter
        volume_shares = data.get("volume", 0)  # in shares
        if volume_shares < 100:
            score -= 2
            risk_notes.append("⚠️成交量極低(<100張)")
        elif volume_shares < 500:
            score -= 1
            risk_notes.append("成交量偏低(<500張)")
        
        # Re-evaluate action after liquidity adjustment
        if score >= buy_threshold:
            action = "BUY"
            action_zh = "🟢 買入"
            if regime in ("CAUTION", "BEAR"):
                risk_notes.append(f"大盤{(market_regime or {}).get('regime_zh','弱勢')}，建議降低倉位")
        elif score >= 5 and buy_threshold > 5:
            action = "WATCH"
            action_zh = "👀 觀望"
        elif score >= 3:
            action = "WATCH"
            action_zh = "👀 觀望"
        elif score >= 1:
            action = "NEUTRAL"
            action_zh = "⚪ 中性"
        elif score >= -2:
            action = "REDUCE"
            action_zh = "🟠 減碼"
        else:
            action = "AVOID"
            action_zh = "⛔ 迴避"
        
        signals.append({
            "code": code,
            "name": data.get("name", ""),
            "price": price,
            "change": change,
            "volume": volume_shares,
            "action": action,
            "action_zh": action_zh,
            "score": score,
            "reasons": reasons,
            "risk_notes": risk_notes,
            "pe": pe,
            "pb": pb,
            "div_yield": div_yield,
            "industry": data.get("industry_name", ""),
            "sector": INDUSTRY_TO_SECTOR.get(data.get("industry_name", ""), data.get("industry_name", "")),
            "market": data.get("market", "上市"),
            "foreign_pct": data.get("foreign_pct"),
            "chip": chip_label,
            "institutional": {
                "foreign_net": foreign_net,
                "trust_net": trust_net,
                "total_net": total_net,
            },
            "yahoo": {k: v for k, v in yahoo.items() if v is not None} if yahoo else {},
            "inst_trend": ({
                "cb": trend.get("consecutive_buy", 0),
                "cs": trend.get("consecutive_sell", 0),
                "tcb": trend.get("trust_consec_buy", 0),
                "tcs": trend.get("trust_consec_sell", 0),
                "wf": trend.get("week_foreign", 0),
                "wt": trend.get("week_trust", 0),
                "mf": trend.get("month_foreign", 0),
                "mt": trend.get("month_trust", 0),
            } if (trend.get("consecutive_buy", 0) >= 2 or trend.get("consecutive_sell", 0) >= 2
                  or trend.get("trust_consec_buy", 0) >= 2 or trend.get("trust_consec_sell", 0) >= 2
                  or abs(trend.get("week_foreign", 0)) > 100000 or abs(trend.get("month_foreign", 0)) > 500000) 
            else {}) if trend else {},
        })
    
    signals.sort(key=lambda s: -s["score"])
    return signals




# ── Cross-Market Linkage ──
CROSS_MARKET_MAP = {
    # US stock → [Taiwan stocks affected]
    "NVDA": [
        {"code": "2330", "relation": "最大客戶→供應商", "strength": "strong"},
        {"code": "2454", "relation": "AI晶片競合", "strength": "medium"},
        {"code": "3443", "relation": "IP設計→先進製程", "strength": "medium"},
        {"code": "3661", "relation": "ASIC設計", "strength": "medium"},
        {"code": "2379", "relation": "網路晶片", "strength": "weak"},
    ],
    "AMD": [
        {"code": "2330", "relation": "晶圓代工客戶", "strength": "strong"},
        {"code": "2303", "relation": "成熟製程供應", "strength": "medium"},
    ],
    "AAPL": [
        {"code": "2317", "relation": "iPhone組裝", "strength": "strong"},
        {"code": "3711", "relation": "封測供應鏈", "strength": "medium"},
        {"code": "2454", "relation": "手機晶片", "strength": "medium"},
    ],
    "MSFT": [
        {"code": "2382", "relation": "AI伺服器代工", "strength": "strong"},
        {"code": "3231", "relation": "AI伺服器代工", "strength": "strong"},
        {"code": "2356", "relation": "伺服器代工", "strength": "medium"},
    ],
    "GOOGL": [
        {"code": "2382", "relation": "雲端伺服器", "strength": "strong"},
        {"code": "3231", "relation": "雲端伺服器", "strength": "medium"},
    ],
    "META": [
        {"code": "2382", "relation": "AI伺服器", "strength": "strong"},
        {"code": "3231", "relation": "AI伺服器", "strength": "medium"},
    ],
    "MU": [
        {"code": "2330", "relation": "HBM先進封裝CoWoS", "strength": "strong"},
    ],
    "ASML": [
        {"code": "2330", "relation": "光刻機→晶圓代工", "strength": "strong"},
    ],
    "ANET": [
        {"code": "4977", "relation": "光通訊供應鏈", "strength": "medium"},
        {"code": "3081", "relation": "光通訊元件", "strength": "medium"},
    ],
    "AVGO": [
        {"code": "2330", "relation": "晶圓代工客戶", "strength": "medium"},
    ],
    "QCOM": [
        {"code": "2454", "relation": "手機晶片競爭", "strength": "medium"},
    ],
    "TSLA": [
        {"code": "2317", "relation": "EV供應鏈", "strength": "medium"},
    ],
}

# Index: SOX → semiconductor group
SOX_AFFECTED = ["2330", "2303", "2454", "3711", "3034", "2379", "3443", "3661", "6488"]


def fetch_us_overnight():
    """Fetch US market overnight moves for cross-market signals."""
    import yfinance as yf
    
    results = {}
    
    # Key US stocks
    us_tickers = list(CROSS_MARKET_MAP.keys()) + ["TSM", "^SOX"]
    
    for sym in us_tickers:
        try:
            ticker_sym = sym if not sym.startswith("^") else sym
            t = yf.Ticker(ticker_sym)
            hist = t.history(period="5d")
            if len(hist) >= 2:
                prev = float(hist['Close'].iloc[-2])
                last = float(hist['Close'].iloc[-1])
                if prev > 0 and not (math.isnan(prev) or math.isnan(last)):
                    change_pct = (last - prev) / prev * 100
                    results[sym.replace("^", "")] = {
                        "price": round(last, 2),
                        "change_pct": round(change_pct, 2),
                    }
        except:
            pass
    
    return results


def generate_cross_market_signals(us_data, tw_stocks):
    """Generate cross-market linkage signals."""
    cross_signals = []
    
    for us_sym, us_info in us_data.items():
        change = us_info.get("change_pct", 0)
        if abs(change) < 1:  # Only flag significant moves
            continue
        
        affected = CROSS_MARKET_MAP.get(us_sym, [])
        for link in affected:
            tw_code = link["code"]
            if tw_code not in tw_stocks:
                continue
            
            direction = "利多" if change > 0 else "利空"
            severity = "強" if abs(change) > 3 else "中" if abs(change) > 1.5 else "弱"
            
            cross_signals.append({
                "us_stock": us_sym,
                "us_change": change,
                "tw_code": tw_code,
                "tw_name": tw_stocks[tw_code].get("name", ""),
                "relation": link["relation"],
                "strength": link["strength"],
                "direction": direction,
                "severity": severity,
                "note": f"{us_sym} {change:+.1f}% → {tw_stocks[tw_code].get('name','')} {direction}（{link['relation']}）",
            })
    
    # SOX index
    sox = us_data.get("SOX", {})
    sox_change = sox.get("change_pct", 0)
    if abs(sox_change) > 1:
        direction = "利多" if sox_change > 0 else "利空"
        for code in SOX_AFFECTED:
            if code in tw_stocks:
                cross_signals.append({
                    "us_stock": "SOX費半",
                    "us_change": sox_change,
                    "tw_code": code,
                    "tw_name": tw_stocks[code].get("name", ""),
                    "relation": "費半指數連動",
                    "strength": "medium",
                    "direction": direction,
                    "severity": "強" if abs(sox_change) > 3 else "中",
                    "note": f"費半 {sox_change:+.1f}% → {tw_stocks[code].get('name','')} {direction}",
                })
    
    # TSM ADR vs 2330
    tsm = us_data.get("TSM", {})
    tsm_change = tsm.get("change_pct", 0)
    if abs(tsm_change) > 0.5 and "2330" in tw_stocks:
        cross_signals.append({
            "us_stock": "TSM(ADR)",
            "us_change": tsm_change,
            "tw_code": "2330",
            "tw_name": "台積電",
            "relation": "ADR→台股價格",
            "strength": "strong",
            "direction": "利多" if tsm_change > 0 else "利空",
            "severity": "強",
            "note": f"台積電ADR {tsm_change:+.1f}% → 今日台股台積電可能跟進",
        })
    
    return cross_signals


def compute_price_levels(code, market="上市"):
    """Compute entry/stop-loss/target price levels using 20MA, support/resistance."""
    import yfinance as yf
    suffix = ".TWO" if market == "櫃買" else ".TW"
    try:
        t = yf.Ticker(f"{code}{suffix}")
        hist = t.history(period="6mo")
        if len(hist) < 20:
            return None
        
        close = hist['Close']
        high = hist['High']
        low = hist['Low']
        volume = hist['Volume']
        
        current = float(close.iloc[-1])
        
        # 20MA and 60MA
        ma20 = float(close.rolling(20).mean().iloc[-1])
        ma60 = float(close.rolling(60).mean().iloc[-1]) if len(close) >= 60 else ma20
        
        # ATR (14-day average true range)
        tr_list = []
        for i in range(1, min(15, len(hist))):
            h = float(high.iloc[i])
            l = float(low.iloc[i])
            pc = float(close.iloc[i-1])
            tr = max(h - l, abs(h - pc), abs(l - pc))
            tr_list.append(tr)
        atr = sum(tr_list) / len(tr_list) if tr_list else current * 0.03
        
        # Support: recent lows (last 20 days)
        recent_low = float(low.iloc[-20:].min())
        
        # Resistance: recent highs (last 60 days)
        recent_high = float(high.iloc[-60:].max()) if len(high) >= 60 else float(high.max())
        
        # 52-week high/low
        w52_high = float(high.max())
        w52_low = float(low.min())
        
        # Entry price: near 20MA or current support
        entry = round(max(ma20, recent_low * 1.02), 1)
        if entry > current * 1.05:  # If 20MA is too far above current, use current
            entry = round(current, 1)
        elif entry < current * 0.95:  # If current is >5% above 20MA (already broken out)
            # Use midpoint: don't chase at current, but don't wait for full pullback either
            entry = round(current * 0.97, 1)  # Suggest entry on slight -3% pullback
        
        # Stop loss: -8% from entry or below support (台股10%漲跌幅, use 8% as stop)
        stop_loss = round(entry * 0.92, 1)
        stop_pct = round((stop_loss - entry) / entry * 100, 1)
        
        # Target 1: recent resistance or +15%
        target1 = round(min(recent_high, entry * 1.15), 1)
        if target1 <= entry * 1.03:  # Target too close (<3%), use +10%
            target1 = round(entry * 1.10, 1)
        target1_pct = round((target1 - entry) / entry * 100, 1)
        
        # Target 2: 52-week high or +25%
        target2 = round(min(w52_high, entry * 1.25), 1)
        if target2 <= target1 * 1.05:  # T2 must be ≥5% above T1
            target2 = round(target1 * 1.10, 1)
        target2_pct = round((target2 - entry) / entry * 100, 1)
        
        # Risk/Reward ratio
        risk = abs(entry - stop_loss)
        reward = target1 - entry
        rr_ratio = round(reward / risk, 2) if risk > 0 else 0
        
                # Trailing stop: after T2, use peak * 0.80 (-20% from high)
        # Track peak (highest since entry) — initialized to current price
        peak = current
        trailing_stop = round(peak * 0.80, 1) if current >= target2 else None
        
        return {
            "entry": entry,
            "stop_loss": stop_loss,
            "stop_pct": stop_pct,
            "target1": target1,
            "target1_pct": target1_pct,
            "target2": target2,
            "target2_pct": target2_pct,
            "trailing_stop": trailing_stop,
            "peak": round(peak, 1),
            "rr_ratio": rr_ratio,
            "ma20": round(ma20, 1),
            "ma60": round(ma60, 1),
            "atr": round(atr, 1),
            "support": round(recent_low, 1),
            "resistance": round(recent_high, 1),
            "w52_high": round(w52_high, 1),
            "w52_low": round(w52_low, 1),
        }
    except:
        return None





def scan_tw_accumulation(stocks):
    """Scan for accumulation/distribution patterns using institutional flows + price/volume."""
    import yfinance as yf
    
    results = {"bullish": [], "bearish": []}
    
    for code, data in stocks.items():
        if data.get("volume", 0) < 100000:  # Skip low volume
            continue
        
        inst = data.get("institutional", {})
        foreign_net = inst.get("foreign_net", 0)
        trust_net = inst.get("trust_net", 0)
        total_net = inst.get("total_net", 0)
        volume = data.get("volume", 1)
        price = data.get("price", 0)
        change = data.get("change", 0)
        margin = data.get("margin", {})
        
        # Skip if no institutional data
        if not inst:
            continue
        
        flow_ratio = total_net / volume if volume > 0 else 0
        change_pct = (change / (price - change) * 100) if price > change and price > 0 else 0
        
        # Bullish accumulation signals
        bull_score = 0
        bull_reasons = []
        
        # Foreign + trust both buying = strong signal
        if foreign_net > 0 and trust_net > 0:
            bull_score += 3
            bull_reasons.append("外資投信同買")
        elif foreign_net > 0:
            bull_score += 1
            bull_reasons.append("外資買超")
        
        # Large institutional flow
        if flow_ratio > 0.2:
            bull_score += 3
            bull_reasons.append(f"法人買超佔成交{flow_ratio*100:.0f}%")
        elif flow_ratio > 0.1:
            bull_score += 2
            bull_reasons.append(f"法人買超佔成交{flow_ratio*100:.0f}%")
        elif flow_ratio > 0.03:
            bull_score += 1
        
        # Price action confirms
        if change_pct > 2:
            bull_score += 1
            bull_reasons.append(f"漲{change_pct:.1f}%")
        
        # Margin reduction (retail deleveraging while institutions buy = smart money)
        margin_sell = margin.get("margin_sell", 0)
        margin_buy = margin.get("margin_buy", 0)
        if margin_sell > margin_buy * 1.5 and bull_score >= 2:
            bull_score += 1
            bull_reasons.append("融資減 散戶退場")
        
        # Short covering
        short_balance = margin.get("short_balance", 0)
        if short_balance > 5000:
            bull_reasons.append(f"融券{short_balance:,}張")
        
        if bull_score >= 3:
            yahoo = data.get("yahoo", {})
            results["bullish"].append({
                "code": code,
                "name": data.get("name", ""),
                "price": price,
                "change": change,
                "change_pct": round(change_pct, 1),
                "score": bull_score,
                "reasons": bull_reasons,
                "foreign_net": foreign_net,
                "trust_net": trust_net,
                "total_net": total_net,
                "flow_ratio": round(flow_ratio * 100, 1),
                "pe": data.get("pe"),
                "pb": data.get("pb"),
                "div_yield": data.get("div_yield"),
                "industry": data.get("industry_name", ""),
            "sector": INDUSTRY_TO_SECTOR.get(data.get("industry_name", ""), data.get("industry_name", "")),
                "roe": yahoo.get("roe"),
                "margin_balance": margin.get("margin_balance"),
            })
        
        # Bearish distribution signals
        bear_score = 0
        bear_reasons = []
        
        if foreign_net < 0 and trust_net < 0:
            bear_score += 3
            bear_reasons.append("外資投信同賣")
        elif foreign_net < 0:
            bear_score += 1
            bear_reasons.append("外資賣超")
        
        if flow_ratio < -0.2:
            bear_score += 3
            bear_reasons.append(f"法人賣超佔成交{abs(flow_ratio)*100:.0f}%")
        elif flow_ratio < -0.1:
            bear_score += 2
            bear_reasons.append(f"法人賣超佔成交{abs(flow_ratio)*100:.0f}%")
        elif flow_ratio < -0.03:
            bear_score += 1
        
        if change_pct < -2:
            bear_score += 1
            bear_reasons.append(f"跌{change_pct:.1f}%")
        
        # Margin increase (retail leverage up while institutions sell = trap)
        if margin_buy > margin_sell * 1.5 and bear_score >= 2:
            bear_score += 1
            bear_reasons.append("融資增 散戶追高")
        
        if bear_score >= 3:
            results["bearish"].append({
                "code": code,
                "name": data.get("name", ""),
                "price": price,
                "change": change,
                "change_pct": round(change_pct, 1),
                "score": bear_score,
                "reasons": bear_reasons,
                "foreign_net": foreign_net,
                "trust_net": trust_net,
                "total_net": total_net,
                "flow_ratio": round(flow_ratio * 100, 1),
                "pe": data.get("pe"),
                "industry": data.get("industry_name", ""),
            "sector": INDUSTRY_TO_SECTOR.get(data.get("industry_name", ""), data.get("industry_name", "")),
                "margin_balance": margin.get("margin_balance"),
            })
    
    results["bullish"].sort(key=lambda x: -x["score"])
    results["bearish"].sort(key=lambda x: -x["score"])
    
    return results


def collect_tw_news():
    """Collect Taiwan financial news from Chinese sources."""
    import xml.etree.ElementTree as ET
    
    all_news = []
    
    # 1. 鉅亨網 API (best quality)
    categories = {
        "tw_stock": "台股",
        "intl": "國際",
        "wd": "期貨",
    }
    for cat, label in categories.items():
        try:
            url = f"https://news.cnyes.com/api/v3/news/category/{cat}?page=1&limit=15"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 StockIQ/1.0"})
            resp = urllib.request.urlopen(req, timeout=8)
            data = json.loads(resp.read())
            items = data.get("items", {}).get("data", [])
            for item in items:
                all_news.append({
                    "title": item.get("title", ""),
                    "summary": item.get("summary", "")[:150],
                    "source": f"鉅亨網-{label}",
                    "url": f"https://news.cnyes.com/news/id/{item.get('newsId', '')}",
                    "time": item.get("publishAt", 0),
                })
        except:
            pass
    
    # 2. Yahoo台灣財經 RSS
    try:
        url = "https://tw.stock.yahoo.com/rss?category=tw-market"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 StockIQ/1.0"})
        resp = urllib.request.urlopen(req, timeout=8)
        import xml.etree.ElementTree as ET
        root = ET.fromstring(resp.read())
        for item in root.findall('.//item')[:20]:
            title = item.find('title')
            link = item.find('link')
            desc = item.find('description')
            all_news.append({
                "title": title.text if title is not None and title.text else "",
                "summary": (desc.text[:150] if desc is not None and desc.text else ""),
                "source": "Yahoo台灣",
                "url": link.text if link is not None and link.text else "",
                "time": 0,
            })
    except:
        pass
    
    # Filter: stock-related keywords
    stock_keywords = [
        "台積電", "鴻海", "聯發科", "廣達", "緯創", "半導體", "AI",
        "外資", "投信", "法人", "ETF", "台股", "加權",
        "營收", "財報", "獲利", "EPS", "股利", "殖利率",
        "漲停", "跌停", "成交量", "融資", "融券",
        "美股", "費半", "NVIDIA", "台幣", "匯率",
        "升息", "降息", "聯準會", "Fed",
    ]
    
    # Categorize
    categorized = {
        "市場動態": [],
        "個股焦點": [],
        "國際連動": [],
        "法人動向": [],
    }
    
    for n in all_news:
        title = n["title"]
        if any(k in title for k in ["外資", "投信", "法人", "買超", "賣超", "ETF"]):
            categorized["法人動向"].append(n)
        elif any(k in title for k in ["美股", "費半", "Fed", "聯準會", "匯率", "美元", "國際"]):
            categorized["國際連動"].append(n)
        elif any(k in title for k in ["台積電", "鴻海", "聯發科", "廣達", "緯創", "營收", "EPS", "財報"]):
            categorized["個股焦點"].append(n)
        else:
            categorized["市場動態"].append(n)
    
    # Limit per category
    for cat in categorized:
        categorized[cat] = categorized[cat][:10]
    
    total = sum(len(v) for v in categorized.values())
    return {
        "generated_at": datetime.now(TW_TZ).strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "total": total,
        "categories": categorized,
    }




def generate_tw_signal_map(signals):
    """Generate an SVG signal map (score vs institutional flow) for Taiwan stocks."""
    # Filter stocks with institutional data
    data_points = []
    for s in signals:
        inst = s.get("institutional", {})
        flow = inst.get("total_net", 0)
        volume = s.get("volume", 0) if "volume" in s else 0
        score = s.get("score", 0)
        # Normalize flow as percentage of some baseline
        flow_pct = (inst.get("foreign_net", 0) + inst.get("trust_net", 0)) / 1000  # in thousands
        data_points.append({
            "code": s["code"],
            "name": s.get("name", "")[:4],
            "score": score,
            "flow_k": flow_pct,
            "action": s.get("action", ""),
            "price": s.get("price", 0),
        })
    
    if not data_points:
        return ""
    
    # SVG dimensions
    W, H = 800, 500
    PAD = 60
    
    # Axis ranges
    max_flow = max(abs(d["flow_k"]) for d in data_points) or 1
    max_score = max(abs(d["score"]) for d in data_points) or 1
    
    def x(flow): return PAD + (flow + max_flow) / (2 * max_flow) * (W - 2*PAD)
    def y(score): return H - PAD - (score + max_score) / (2 * max_score) * (H - 2*PAD)
    
    colors = {
        "BUY": "#16a34a", "WATCH": "#eab308", "NEUTRAL": "#94a3b8",
        "REDUCE": "#f59e0b", "AVOID": "#dc2626"
    }
    
    svg = f'<svg viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg" style="width:100%;max-width:800px;background:#fafafa;border-radius:12px">\n'
    
    # Grid lines
    svg += f'<line x1="{PAD}" y1="{y(0)}" x2="{W-PAD}" y2="{y(0)}" stroke="#e2e8f0" stroke-width="1" stroke-dasharray="4"/>\n'
    svg += f'<line x1="{x(0)}" y1="{PAD}" x2="{x(0)}" y2="{H-PAD}" stroke="#e2e8f0" stroke-width="1" stroke-dasharray="4"/>\n'
    
    # Quadrant labels
    svg += f'<text x="{W-PAD-5}" y="{PAD+15}" fill="#16a34a" font-size="11" text-anchor="end" font-weight="700">法人買+高分 🟢</text>\n'
    svg += f'<text x="{PAD+5}" y="{PAD+15}" fill="#f59e0b" font-size="11" font-weight="700">法人賣+高分 ⚠️</text>\n'
    svg += f'<text x="{W-PAD-5}" y="{H-PAD-5}" fill="#7c3aed" font-size="11" text-anchor="end" font-weight="700">法人買+低分 👀</text>\n'
    svg += f'<text x="{PAD+5}" y="{H-PAD-5}" fill="#dc2626" font-size="11" font-weight="700">法人賣+低分 🔴</text>\n'
    
    # Axis labels
    svg += f'<text x="{W/2}" y="{H-10}" fill="#64748b" font-size="12" text-anchor="middle">← 法人賣超 | 法人買超 → (千股)</text>\n'
    svg += f'<text x="15" y="{H/2}" fill="#64748b" font-size="12" text-anchor="middle" transform="rotate(-90,15,{H/2})">分數 →</text>\n'
    
    # Plot points (top stocks only to avoid clutter)
    top_points = sorted(data_points, key=lambda d: abs(d["score"]) + abs(d["flow_k"]/max_flow*10), reverse=True)[:60]
    
    for d in top_points:
        cx, cy = x(d["flow_k"]), y(d["score"])
        color = colors.get(d["action"], "#94a3b8")
        r = 4 + min(abs(d["score"]), 6)
        svg += f'<circle cx="{cx:.0f}" cy="{cy:.0f}" r="{r}" fill="{color}" opacity="0.6"/>\n'
        # Label for high-score stocks
        if abs(d["score"]) >= 6 or abs(d["flow_k"]) > max_flow * 0.5:
            svg += f'<text x="{cx:.0f}" y="{cy-r-2:.0f}" fill="#1e293b" font-size="9" text-anchor="middle" font-weight="600">{d["code"]}</text>\n'
    
    svg += '</svg>'
    return svg


def fetch_inst_history(n_days=20):
    """Fetch N trading days of institutional buy/sell data for trend analysis."""
    import time as _time
    results = {}  # {date_str: {code: {foreign, trust}}}
    d = datetime.now()
    fetched = 0
    attempts = 0
    while fetched < n_days and attempts < n_days + 15:
        d -= timedelta(days=1)
        attempts += 1
        if d.weekday() >= 5:  # Skip weekends
            continue
        date_str = d.strftime("%Y%m%d")
        url = f"https://www.twse.com.tw/rwd/zh/fund/T86?date={date_str}&selectType=ALLBUT0999&response=json"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            resp = urllib.request.urlopen(req, timeout=10)
            data = json.loads(resp.read())
            if data.get("stat") == "OK" and data.get("data"):
                day_data = {}
                for row in data["data"]:
                    code = row[0].strip()
                    foreign = int(row[4].replace(",", ""))
                    trust = int(row[10].replace(",", ""))
                    day_data[code] = {"foreign": foreign, "trust": trust}
                results[date_str] = day_data
                fetched += 1
        except Exception as e:
            pass
        _time.sleep(0.3)  # Rate limit
    return results


def compute_inst_trends(stocks_data, inst_history):
    """Compute daily/weekly/monthly institutional trends for each stock.
    
    Returns: {code: {
        consecutive_buy: N (days foreign net buy in a row),
        consecutive_sell: N,
        week_foreign: sum of 5 days foreign net,
        week_trust: sum of 5 days trust net,
        month_foreign: sum of 20 days foreign net,
        month_trust: sum of 20 days trust net,
        trend_label: '連買N日' / '連賣N日' / ''
    }}
    """
    # Sort dates ascending
    dates = sorted(inst_history.keys())
    trends = {}
    
    all_codes = set()
    for day_data in inst_history.values():
        all_codes.update(day_data.keys())
    
    for code in all_codes:
        # Get daily series
        daily_foreign = []
        daily_trust = []
        for dt in dates:
            dd = inst_history[dt].get(code, {})
            daily_foreign.append(dd.get("foreign", 0))
            daily_trust.append(dd.get("trust", 0))
        
        # Foreign consecutive buy/sell (from most recent)
        consec_buy = 0
        consec_sell = 0
        for val in reversed(daily_foreign):
            if val > 0:
                consec_buy += 1
            else:
                break
        if consec_buy == 0:
            for val in reversed(daily_foreign):
                if val < 0:
                    consec_sell += 1
                else:
                    break
        
        # Trust consecutive buy/sell
        trust_consec_buy = 0
        trust_consec_sell = 0
        for val in reversed(daily_trust):
            if val > 0:
                trust_consec_buy += 1
            else:
                break
        if trust_consec_buy == 0:
            for val in reversed(daily_trust):
                if val < 0:
                    trust_consec_sell += 1
                else:
                    break
        
        # Weekly (last 5 trading days)
        week_f = sum(daily_foreign[-5:]) if len(daily_foreign) >= 5 else sum(daily_foreign)
        week_t = sum(daily_trust[-5:]) if len(daily_trust) >= 5 else sum(daily_trust)
        
        # Monthly (last 20 trading days)
        month_f = sum(daily_foreign[-20:])
        month_t = sum(daily_trust[-20:])
        
        trends[code] = {
            "consecutive_buy": consec_buy,
            "consecutive_sell": consec_sell,
            "trust_consec_buy": trust_consec_buy,
            "trust_consec_sell": trust_consec_sell,
            "week_foreign": week_f,
            "week_trust": week_t,
            "month_foreign": month_f,
            "month_trust": month_t,
        }
    
    return trends


def fetch_foreign_ownership():
    """Fetch 外資持股比率 from TWSE."""
    # datetime already imported at module level
    tw_now = datetime.now(TW_TZ)
    
    for delta in range(0, 5):
        check_date = tw_now - timedelta(days=delta)
        date_str = check_date.strftime("%Y%m%d")
        url = f"https://www.twse.com.tw/rwd/zh/fund/MI_QFIIS?date={date_str}&selectType=ALLBUT0999&response=json"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            resp = urllib.request.urlopen(req, timeout=10)
            data = json.loads(resp.read())
            if data.get("stat") == "OK" and data.get("data"):
                result = {}
                for row in data["data"]:
                    code = row[0].strip()
                    if len(code) == 4 and code.isdigit():
                        try:
                            foreign_pct = float(row[7])
                            result[code] = foreign_pct
                        except (ValueError, IndexError):
                            pass
                return result
        except Exception:
            pass
    return {}


def compute_tw_market_regime():
    """Compute Taiwan market regime using TAIEX (^TWII) and 0050.TW."""
    import yfinance as yf
    
    regime = {
        "regime": "NEUTRAL",
        "regime_zh": "⚪ 中性",
        "action_note": "",
        "position_size": 0.5,
        "allow_new_entries": True,
    }
    
    try:
        # Use ^TWII for TAIEX
        taiex = yf.Ticker("^TWII")
        hist = taiex.history(period="6mo")
        if len(hist) < 50:
            return regime
        
        price = hist['Close'].iloc[-1]
        ma5 = hist['Close'].rolling(5).mean().iloc[-1]
        ma20 = hist['Close'].rolling(20).mean().iloc[-1]
        ma50 = hist['Close'].rolling(50).mean().iloc[-1]
        
        # Volume trend
        vol_5 = hist['Volume'].tail(5).mean()
        vol_20 = hist['Volume'].tail(20).mean()
        vol_ratio = vol_5 / vol_20 if vol_20 > 0 else 1
        
        # 5-day change
        price_5d_ago = hist['Close'].iloc[-6] if len(hist) >= 6 else price
        change_5d = (price - price_5d_ago) / price_5d_ago * 100
        
        # VIX (global fear)
        vix_t = yf.Ticker("^VIX")
        vix = vix_t.history(period="5d")['Close'].iloc[-1]
        
        above_ma20 = bool(price > ma20)
        above_ma50 = bool(price > ma50)
        ma20_above_50 = bool(ma20 > ma50)
        
        regime["taiex"] = round(price, 0)
        regime["ma20"] = round(ma20, 0)
        regime["ma50"] = round(ma50, 0)
        regime["vix"] = round(vix, 1)
        regime["change_5d"] = round(change_5d, 2)
        regime["vol_ratio"] = round(vol_ratio, 2)
        
        # Regime classification
        if above_ma20 and above_ma50 and ma20_above_50:
            regime["regime"] = "STRONG_BULL"
            regime["regime_zh"] = "🟢 強勢多頭"
            regime["action_note"] = "加權指數站穩均線之上，積極做多強勢股"
            regime["position_size"] = 1.0
        elif above_ma20 and above_ma50:
            regime["regime"] = "BULL"
            regime["regime_zh"] = "🟢 多頭"
            regime["action_note"] = "趨勢偏多，可順勢操作"
            regime["position_size"] = 0.8
        elif above_ma50:
            regime["regime"] = "NEUTRAL"
            regime["regime_zh"] = "🟡 中性"
            regime["action_note"] = "指數在季線之上但跌破月線，觀望為主"
            regime["position_size"] = 0.5
        elif price > ma50 * 0.97:  # within 3% of 50MA
            regime["regime"] = "CAUTION"
            regime["regime_zh"] = "🟠 警戒"
            regime["action_note"] = "接近季線支撐，不建議新建倉，持股設好停損"
            regime["position_size"] = 0.3
            regime["allow_new_entries"] = False
        else:
            regime["regime"] = "BEAR"
            regime["regime_zh"] = "🔴 空頭"
            regime["action_note"] = "跌破季線，空手觀望或只做防禦型"
            regime["position_size"] = 0.0
            regime["allow_new_entries"] = False
        
        # VIX override
        if vix > 30:
            regime["regime"] = "BEAR"
            regime["regime_zh"] = "🔴 恐慌"
            regime["action_note"] = "VIX > 30 全球恐慌，停止一切操作"
            regime["position_size"] = 0.0
            regime["allow_new_entries"] = False
        
        # Additional context
        regime["above_ma20"] = above_ma20
        regime["above_ma50"] = above_ma50
        
        print(f"  加權指數: {price:.0f} 20MA:{ma20:.0f} 50MA:{ma50:.0f} → {regime['regime_zh']}")
        
    except Exception as e:
        print(f"  ⚠️ Market regime error: {e}")
    
    return regime


def fetch_futures_institutional():
    """Fetch 三大法人期貨未平倉 from FinMind (free, no token needed)."""
    # datetime already imported at module level
    tw_now = datetime.now(TW_TZ)
    start = (tw_now - timedelta(days=40)).strftime("%Y-%m-%d")
    end = tw_now.strftime("%Y-%m-%d")
    
    url = f"https://api.finmindtrade.com/api/v4/data?dataset=TaiwanFuturesInstitutionalInvestors&data_id=TX&start_date={start}&end_date={end}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        resp = urllib.request.urlopen(req, timeout=10)
        data = json.loads(resp.read().decode())
        records = data.get("data", [])
        
        foreign = [r for r in records if r["institutional_investors"] == "外資"]
        trust = [r for r in records if r["institutional_investors"] == "投信"]
        
        if not foreign:
            return None
        
        latest = foreign[-1]
        long_oi = latest["long_open_interest_balance_volume"]
        short_oi = latest["short_open_interest_balance_volume"]
        net_short = short_oi - long_oi
        
        # Trend: compare with 5 days ago
        net_5d_ago = None
        if len(foreign) >= 6:
            f5 = foreign[-6]
            net_5d_ago = f5["short_open_interest_balance_volume"] - f5["long_open_interest_balance_volume"]
        
        # Trust (投信) — usually opposite direction
        trust_latest = trust[-1] if trust else None
        trust_net = None
        if trust_latest:
            trust_net = trust_latest["long_open_interest_balance_volume"] - trust_latest["short_open_interest_balance_volume"]
        
        # Compute weekly trend
        history = []
        for r in foreign[-20:]:
            ns = r["short_open_interest_balance_volume"] - r["long_open_interest_balance_volume"]
            history.append({"date": r["date"], "net_short": ns})
        
        result = {
            "date": latest["date"],
            "foreign_long": long_oi,
            "foreign_short": short_oi,
            "foreign_net_short": net_short,
            "foreign_net_short_5d_ago": net_5d_ago,
            "foreign_net_short_change_5d": net_short - net_5d_ago if net_5d_ago else None,
            "trust_net_long": trust_net,
            "history": history,
        }
        
        print(f"  外資淨空單: {net_short:,} 口 (多{long_oi:,} 空{short_oi:,})")
        if net_5d_ago:
            change = net_short - net_5d_ago
            print(f"  5日變化: {change:+,} 口 ({'增空' if change > 0 else '減空'})")
        
        return result
    except Exception as e:
        print(f"  ⚠️ Futures data error: {e}")
        return None


def run(quick=False):
    tw = datetime.now(TW_TZ)
    mode = " (快速模式)" if quick else ""
    print(f"🇹🇼 StockIQ Taiwan{mode} — {tw.strftime('%Y-%m-%d %H:%M')} 台灣時間")
    
    # ── Step 1: TWSE batch data ──
    print("\n=== TWSE 上市股票 ===")
    t0 = time.time()
    
    result = fetch_twse_prices()
    if isinstance(result, tuple):
        prices_raw, rwd_date = result
    else:
        prices_raw, rwd_date = result, None
    per_raw = fetch_twse_per()
    
    # Detect TWSE data date
    zero_change = sum(1 for s in prices_raw if str(s.get("Change", "0")).strip() in ("0", "0.0", "0.00", "0.0000"))
    total_stocks = len([s for s in prices_raw if s.get("Code", "").strip().isdigit() and len(s.get("Code", "").strip()) == 4])
    stale_pct = zero_change / total_stocks * 100 if total_stocks > 0 else 0
    twse_date_str = rwd_date if rwd_date else tw.strftime("%Y-%m-%d")
    if stale_pct > 80:
        print(f"  ⚠️ {zero_change}/{total_stocks} stocks have 0 change ({stale_pct:.0f}%) — likely stale/holiday data")
        twse_date_str = "stale"
    else:
        print(f"  ✅ {total_stocks} stocks, {zero_change} with 0 change ({stale_pct:.0f}%)")
    
    # Build lookup
    per_lookup = {}
    for p in per_raw:
        code = p.get("Code", "").strip()
        if code:
            pe_val = None
            try: pe_val = float(p.get("PEratio", ""))
            except: pass
            pb_val = None
            try: pb_val = float(p.get("PBratio", ""))
            except: pass
            dy_val = None
            try: dy_val = float(p.get("DividendYield", ""))
            except: pass
            per_lookup[code] = {"pe": pe_val, "pb": pb_val, "div_yield": dy_val}
    
    # Build stocks dict
    stocks = {}
    for s in prices_raw:
        code = s.get("Code", "").strip()
        if not code or len(code) != 4 or not code.isdigit():
            continue
        
        price = 0
        try: price = float(s.get("ClosingPrice", "0").replace(",", ""))
        except: pass
        change = 0
        try: change = float(s.get("Change", "0").replace(",", ""))
        except: pass
        volume = 0
        try: volume = int(s.get("TradeVolume", "0").replace(",", ""))
        except: pass
        
        if price <= 0:
            continue
        
        per_info = per_lookup.get(code, {})
        stocks[code] = {
            "name": s.get("Name", "").strip(),
            "price": price,
            "change": change,
            "volume": volume,
            "pe": per_info.get("pe"),
            "pb": per_info.get("pb"),
            "div_yield": per_info.get("div_yield"),
            "market": "上市",
        }
    
    print(f"  上市股票: {len(stocks)} 支 ({time.time()-t0:.1f}秒)")
    
    # TPEx (櫃買) skipped — APIs unreliable, user only wants 上市
    print("\n=== TPEx 櫃買 (已停用) ===")
    
    # ── Step 3: Institutional flows ──
    print("\n=== 三大法人 ===")
    t0 = time.time()
    
    # Try today, then previous trading days
    for delta in range(0, 5):
        check_date = tw - timedelta(days=delta)
        date_str = check_date.strftime("%Y%m%d")
        inst_data = fetch_twse_institutional(date_str)
        if inst_data:
            print(f"  日期: {date_str}, {len(inst_data)} 筆")
            break
    else:
        inst_data = {}
        print("  ⚠️ 無法取得法人資料")
    
    for code, inst in inst_data.items():
        if code in stocks:
            stocks[code]["institutional"] = inst
    
    # ── Step 4: Margin trading ──
    print("\n=== 融資融券 ===")
    for delta in range(0, 5):
        check_date = tw - timedelta(days=delta)
        date_str = check_date.strftime("%Y%m%d")
        margin_data = fetch_twse_margin(date_str)
        if margin_data:
            print(f"  日期: {date_str}, {len(margin_data)} 筆")
            break
    else:
        margin_data = {}
        print("  ⚠️ 無法取得融資融券資料")
    
    for code, margin in margin_data.items():
        if code in stocks:
            stocks[code]["margin"] = margin
    
    print(f"\n  ({time.time()-t0:.1f}秒)")
    
    # ── Step 5: Company info (industry) ──
    print("\n=== 產業分類 ===")
    t0 = time.time()
    try:
        company_info = fetch_twse_company_info()
        for c in company_info:
            code = c.get("公司代號", "").strip()
            ind = c.get("產業別", "")
            if code in stocks:
                stocks[code]["industry_code"] = ind
                stocks[code]["industry_name"] = INDUSTRY_MAP.get(ind, f"其他({ind})")
        print(f"  上市: {len(company_info)} 家 ({time.time()-t0:.1f}秒)")
    except Exception as e:
        print(f"  ⚠️ 上市: {e}")
    
    # TPEx company info (櫃買) — skipped
    
    # ── Step 6: Yahoo deep scan (rotating 250/run + cache) ──
    scan_limit = 100 if quick else 250
    print(f"\n=== Yahoo 深度掃描 (輪替{scan_limit}+快取) ===")
    t0 = time.time()
    
    # Load cache
    cache_path = os.path.join(os.path.dirname(__file__), "tw_yahoo_cache.json")
    yahoo_cache = {}
    try:
        with open(cache_path) as f:
            yahoo_cache = json.load(f)
    except:
        pass
    
    all_codes = list(stocks.keys())
    # Sort by: never scanned first, then oldest scan first
    now_ts = time.time()
    def _scan_priority(code):
        cached = yahoo_cache.get(code)
        if not cached:
            return 0  # never scanned = highest priority
        return cached.get("_ts", 0)  # oldest first
    all_codes.sort(key=_scan_priority)
    
    # Always include important stocks
    MUST_SCAN = ["8046", "3189", "6271", "3037", "2454", "2330", "3443", "3661", "2379", "6415"]
    scan_codes = []
    for code in MUST_SCAN:
        if code in stocks and code not in scan_codes:
            scan_codes.append(code)
    for code in all_codes:
        if code not in scan_codes:
            scan_codes.append(code)
        if len(scan_codes) >= scan_limit:
            break
    
    def _fetch_yahoo(code):
        return fetch_yahoo_deep(code + ".TW")
    
    with ThreadPoolExecutor(max_workers=6) as ex:
        yahoo_results = list(ex.map(_fetch_yahoo, scan_codes))
    
    yahoo_ok = 0
    for r in yahoo_results:
        sym = r.get("symbol", "")
        if r.get("roe") is not None or r.get("fcf") is not None or r.get("dso") is not None:
            yahoo_ok += 1
            r["_ts"] = now_ts
            yahoo_cache[sym] = r
    
    # Save cache
    try:
        with open(cache_path, "w") as f:
            json.dump(yahoo_cache, f, ensure_ascii=False)
    except:
        pass
    
    # Build lookup from cache (all cached data, not just this run)
    yahoo_lookup = {}
    stale_days = 7 * 86400  # cache valid for 7 days
    for code in stocks:
        cached = yahoo_cache.get(code)
        if cached and (now_ts - cached.get("_ts", 0)) < stale_days:
            yahoo_lookup[code] = cached
    
    cached_total = len(yahoo_lookup)
    print(f"  掃描 {len(scan_codes)} 支, 本次成功 {yahoo_ok}, 快取總計 {cached_total} ({time.time()-t0:.1f}秒)")
    
    for code in stocks:
        if code in yahoo_lookup:
            stocks[code]["yahoo"] = yahoo_lookup[code]
    
    # (old top_codes print removed — now printed in scan block above)
    
    # ── Step 6a: Foreign ownership % ──
    print("\n=== 外資持股比率 ===")
    t0 = time.time()
    foreign_own = fetch_foreign_ownership()
    print(f"  {len(foreign_own)} 支 ({time.time()-t0:.1f}秒)")
    for code, pct in foreign_own.items():
        if code in stocks:
            stocks[code]["foreign_pct"] = pct
    
    # ── Step 6b: Institutional trend (20 trading days) ──
    print("\n=== 法人趨勢 (20日) ===")
    t0 = time.time()
    inst_history = fetch_inst_history(20)
    print(f"  取得 {len(inst_history)} 個交易日 ({time.time()-t0:.1f}秒)")
    if inst_history:
        inst_trends = compute_inst_trends(stocks, inst_history)
        for code, trend in inst_trends.items():
            if code in stocks:
                stocks[code]["inst_trend"] = trend
        # Stats
        consec_buys = sum(1 for t in inst_trends.values() if t["consecutive_buy"] >= 3)
        consec_sells = sum(1 for t in inst_trends.values() if t["consecutive_sell"] >= 3)
        print(f"  外資連買≥3日: {consec_buys} 支, 連賣≥3日: {consec_sells} 支")
    
    # ── Step 6c: Futures institutional ──
    print("\n=== 期貨三大法人 ===")
    t0 = time.time()
    futures_data = fetch_futures_institutional()
    print(f"  ({time.time()-t0:.1f}秒)")
    
    # ── Step 6d: Market regime ──
    print("\n=== 大盤多空判定 ===")
    t0 = time.time()
    tw_regime = compute_tw_market_regime()
    print(f"  ({time.time()-t0:.1f}秒)")
    
    # ── Step 7: Generate signals ──
    print("\n=== 訊號生成 ===")
    signals = generate_tw_signals(stocks, tw_regime)
    
    # Track buy_since (how many days in BUY list) using signal_history
    try:
        history = gh_get_json("tw/data/signal_history.json") or {}
        today_str = tw.strftime("%Y-%m-%d")
        
        # Get previous BUY tracking
        prev_buy_dates = history.get("buy_tracker", {})  # {code: first_buy_date}
        
        # Update tracker - now stores {code: {date: first_buy_date, entry_price: price}}
        # Migration: old format was {code: date_string}
        for k, v in list(prev_buy_dates.items()):
            if isinstance(v, str):
                prev_buy_dates[k] = {"date": v, "entry_price": 0}
        
        current_buys = set()
        for s in signals:
            if s["action"] == "BUY":
                current_buys.add(s["code"])
                if s["code"] in prev_buy_dates:
                    # Calculate days since first buy
                    from datetime import datetime as _dt
                    first = _dt.strptime(prev_buy_dates[s["code"]]["date"], "%Y-%m-%d")
                    today = _dt.strptime(today_str, "%Y-%m-%d")
                    s["buy_since"] = max(1, (today - first).days + 1)
                    s["entry_price"] = prev_buy_dates[s["code"]].get("entry_price", s.get("price", 0))
                else:
                    prev_buy_dates[s["code"]] = {"date": today_str, "entry_price": s.get("price", 0)}
                    s["buy_since"] = 1
                    s["entry_price"] = s.get("price", 0)
        
        # Remove stocks no longer in BUY + cooldown tracking
        cooldown = history.get("cooldown", {})  # {code: {exit_date, reason, re_entry_date}}
        for code in list(prev_buy_dates.keys()):
            if code not in current_buys:
                # Record exit with cooldown
                exit_info = prev_buy_dates[code]
                entry_date = exit_info.get("date", "?") if isinstance(exit_info, dict) else exit_info
                cooldown[code] = {
                    "exit_date": today_str,
                    "entry_date": entry_date,
                    "re_entry_after": (datetime.strptime(today_str, "%Y-%m-%d") + timedelta(days=5)).strftime("%Y-%m-%d"),
                }
                del prev_buy_dates[code]
        
        # Clean expired cooldowns (older than 10 days)
        for code in list(cooldown.keys()):
            if cooldown[code].get("re_entry_after", "9999") < today_str:
                # Cooldown expired, stock can re-enter
                del cooldown[code]
        
        # Apply cooldown: block re-entry for stocks in cooldown
        for s in signals:
            if s["action"] == "BUY" and s["code"] in cooldown:
                cd = cooldown[s["code"]]
                re_entry = cd.get("re_entry_after", today_str)
                if today_str < re_entry:
                    s["action"] = "WATCH"
                    s["action_zh"] = "👀 觀望"
                    s["risk_notes"].append(f"🧊 冷卻期：{cd.get('exit_date','')}下車，{re_entry}後可重新進場")
                    # Don't add to current_buys
                    current_buys.discard(s["code"])
        
        history["cooldown"] = cooldown
        
        # Save today's snapshot (compact: only action + score per stock)
        daily_snap = {}
        for s in signals:
            if s["action"] in ("BUY", "WATCH", "REDUCE", "AVOID"):
                daily_snap[s["code"]] = {"a": s["action"], "s": s["score"]}
        
        # Keep last 60 trading days of snapshots
        snapshots = history.get("daily", {})
        snapshots[today_str] = daily_snap
        sorted_dates = sorted(snapshots.keys())
        if len(sorted_dates) > 60:
            for old_date in sorted_dates[:-60]:
                del snapshots[old_date]
        
        history["buy_tracker"] = prev_buy_dates
        history["daily"] = snapshots
        history["updated"] = today_str
        
        hist_json = json.dumps(history, ensure_ascii=False)
        gh_put("tw/data/signal_history.json", hist_json, f"Signal history {today_str}")
        print(f"  📅 Signal history: {len(current_buys)} BUY tracked, {len(snapshots)} daily snapshots")
        
        # ── Stale BUY Exit Logic ──
        # If a stock has been BUY for N days but price hasn't moved, downgrade
        stale_exits = 0
        for s in signals:
            if s["action"] != "BUY" or not s.get("buy_since"):
                continue
            days = s["buy_since"]
            code = s["code"]
            
            # Find entry price from signal_history daily snapshots
            entry_date = prev_buy_dates.get(code)
            if not entry_date:
                continue
            
            # Get entry-day price from snapshots or use current price as fallback
            entry_price = None
            if entry_date in snapshots:
                # We don't store price in snapshots, use price_levels if available
                pass
            
            # Use the stock's current price vs entry estimate
            # Entry estimate = price on first BUY date
            # We track this by looking at the stock's price field
            current_price = s.get("price", 0)
            entry_price = s.get("entry_price", 0) or current_price
            
            if days >= 10 and current_price > 0 and entry_price > 0:
                # Calculate actual return since entry
                ret_since_entry = (current_price - entry_price) / entry_price * 100
                
                first_snap = snapshots.get(entry_date, {}).get(code, {})
                first_score = first_snap.get("s", s["score"])
                rn = " ".join(s.get("risk_notes", []))
                
                should_exit = False
                exit_reason = ""
                
                # Rule 1: Losing money after 10+ days → stop loss
                if days >= 10 and ret_since_entry < -5:
                    should_exit = True
                    exit_reason = f"持有{days}天，報酬{ret_since_entry:+.1f}%（觸及停損）"
                
                # Rule 2: Flat (±2%) after 15+ days → no momentum
                elif days >= 15 and -2 < ret_since_entry < 2:
                    should_exit = True
                    exit_reason = f"持有{days}天，報酬{ret_since_entry:+.1f}%（無起色）"
                
                # Rule 3: Was winning but score declining → momentum fading
                elif days >= 15 and s["score"] < first_score and ret_since_entry < 5:
                    should_exit = True
                    exit_reason = f"持有{days}天，分數{first_score}→{s['score']}↓，報酬{ret_since_entry:+.1f}%"
                
                # Rule 4: Technical breakdown while holding
                elif days >= 10 and ("跌破均線" in rn or "空頭排列" in rn) and ret_since_entry < 3:
                    should_exit = True
                    exit_reason = f"持有{days}天，技術面轉弱，報酬{ret_since_entry:+.1f}%"
                
                # Rule 5: 25+ days force review
                elif days >= 25:
                    should_exit = True
                    exit_reason = f"持有{days}天，強制重新評估（報酬{ret_since_entry:+.1f}%）"
                
                # Add return info to all BUY stocks for display
                s["ret_since_entry"] = round(ret_since_entry, 1)
                
                if should_exit:
                    s["action"] = "WATCH"
                    s["action_zh"] = "👀 觀望"
                    s["risk_notes"].append(f"⏰ 下車建議：{exit_reason}")
                    stale_exits += 1
        
        if stale_exits:
            print(f"  ⏰ {stale_exits} 支 BUY 因持有過久/無起色降級為 WATCH")
    except Exception as e:
        print(f"  ⚠️ buy_since tracking failed: {e}")
    
    action_counts = {}
    for s in signals:
        a = s["action"]
        action_counts[a] = action_counts.get(a, 0) + 1
    
    print(f"  總計: {len(signals)} 支")
    for a, c in sorted(action_counts.items()):
        print(f"    {a}: {c}")
    
    # Top signals
    print("\n=== Top 10 ===")
    for s in signals[:10]:
        reasons_str = " | ".join(s["reasons"][:3])
        print(f"  {s['action_zh']} {s['code']} {s['name'][:6]:6} ${s['price']:>8.1f} ({s['score']:+d}) {reasons_str}")
    
    # ── Step 7a: Accumulation/Distribution scan ──
    # ── Step 7a2: MA status for all stocks ──
    print("\n=== 均線狀態 ===")
    t0 = time.time()
    try:
        import yfinance as yf
        # Batch download top stocks by score (limit to ~200 for speed)
        # Use market cap ranking (stable set) rather than score (changes daily)
        # Stocks with yahoo.mcap_b are already top ~200 by market cap from deep scan
        has_mcap = [s for s in signals if s.get("yahoo", {}).get("mcap_b")]
        no_mcap = [s for s in signals if not s.get("yahoo", {}).get("mcap_b")]
        # All listed stocks for MA analysis
        all_tickers = [f"{s['code']}.TW" for s in signals if s.get("market", "上市") == "上市"]
        if quick:
            # Quick mode: only top 200 by score for MA scan
            top_codes = set(s['code'] for s in sorted(signals, key=lambda x: abs(x.get('score', 0)), reverse=True)[:200])
            all_tickers = [t for t in all_tickers if t.replace('.TW', '') in top_codes]
            print(f"  ⚡ 快速模式: 只掃 {len(all_tickers)} 檔 (top 200 by score)")
        
        ma_status = {}
        # Download in batches of 50
        for batch_start in range(0, len(all_tickers), 50):
            batch = all_tickers[batch_start:batch_start+50]
            try:
                hist = yf.download(batch, period="2mo", progress=False, threads=True)
                if hist.empty:
                    continue
                close = hist.get("Close")
                if close is None:
                    continue
                for tk in batch:
                    try:
                        if isinstance(close, pd.DataFrame):
                            if tk not in close.columns:
                                continue
                            series = close[tk].dropna()
                        else:
                            series = close.dropna()
                        if len(series) < 20:
                            continue
                        price = float(series.iloc[-1])
                        ma5 = float(series.rolling(5).mean().iloc[-1])
                        ma20 = float(series.rolling(20).mean().iloc[-1])
                        code = tk.replace(".TW", "").replace(".TWO", "")
                        labels = []
                        # Price vs MA
                        # MA alignment (mutually exclusive)
                        if price > ma5 > ma20:
                            labels.append("多頭排列")
                        elif price < ma5 < ma20:
                            labels.append("空頭排列")
                        
                        if len(series) >= 21:
                            ma5_prev = float(series.rolling(5).mean().iloc[-2])
                            ma20_prev = float(series.rolling(20).mean().iloc[-2])
                            prev_price = float(series.iloc[-2])
                            
                            # MA crossover: only one of 突破/跌破
                            if ma5_prev <= ma20_prev and ma5 > ma20:
                                labels.append("5日突破20日▲")
                            elif ma5_prev >= ma20_prev and ma5 < ma20:
                                labels.append("5日跌破20日▼")
                            
                            # Price vs MA20: only if NOT contradicting crossover
                            has_bullish = any("▲" in l for l in labels)
                            has_bearish = any("▼" in l for l in labels)
                            if prev_price <= ma20 and price > ma20 and not has_bearish:
                                labels.append("站上20MA▲")
                            elif prev_price >= ma20 and price < ma20 and not has_bullish:
                                labels.append("跌破20MA▼")
                        if labels:
                            ma_status[code] = " ".join(labels)
                    except Exception:
                        pass
            except Exception as e2:
                print(f"  ⚠️ batch error: {e2}")
        
        # Apply to signals + adjust scores based on MA
        for s in signals:
            if s["code"] in ma_status:
                s["ma_status"] = ma_status[s["code"]]
                ma = ma_status[s["code"]]
                old_score = s["score"]
                if "多頭排列" in ma:
                    s["score"] += 1
                    s["reasons"].append("均線多頭排列")
                elif "空頭排列" in ma:
                    s["score"] -= 1
                    s["risk_notes"].append("均線空頭排列")
                if "站上20MA▲" in ma or "5日突破20日▲" in ma:
                    s["score"] += 1
                    s["reasons"].append("突破均線▲")
                elif "跌破20MA▼" in ma or "5日跌破20日▼" in ma:
                    s["score"] -= 1
                    s["risk_notes"].append("跌破均線▼")
                # Re-evaluate action if score changed
                if s["score"] != old_score:
                    ns = s["score"]
                    bt = {"STRONG_BULL":7,"BULL":6,"NEUTRAL":5,"CAUTION":6,"BEAR":8}.get(tw_regime.get("regime","NEUTRAL"), 5)
                    if ns >= bt: s["action"],s["action_zh"] = "BUY","🟢 買入"
                    elif ns >= 5: s["action"],s["action_zh"] = "WATCH","👀 觀望"
                    elif ns >= 3: s["action"],s["action_zh"] = "WATCH","👀 觀望"
                    elif ns >= 1: s["action"],s["action_zh"] = "NEUTRAL","⚪ 中性"
                    elif ns >= -2: s["action"],s["action_zh"] = "REDUCE","🟠 減碼"
                    else: s["action"],s["action_zh"] = "AVOID","⛔ 迴避"
        
        bullish_ma = sum(1 for v in ma_status.values() if "▲" in v)
        bearish_ma = sum(1 for v in ma_status.values() if "▼" in v)
        print(f"  {len(ma_status)} 支有均線訊號 (突破▲:{bullish_ma}, 跌破▼:{bearish_ma})")
    except Exception as e:
        print(f"  ⚠️ MA計算失敗: {e}")
    print(f"  ({time.time()-t0:.1f}秒)")

    print("\n=== 吸籌/出貨偵測 ===")
    t0 = time.time()
    accum_dist = scan_tw_accumulation(stocks)
    print(f"  吸籌: {len(accum_dist['bullish'])} 支")
    print(f"  出貨: {len(accum_dist['bearish'])} 支")
    for s in accum_dist["bullish"][:5]:
        print(f"    🟢 {s['code']} {s['name'][:6]} ({s['score']}) {' | '.join(s['reasons'][:3])}")
    print(f"  ({time.time()-t0:.1f}秒)")
    
    # ── Step 7b: Price levels for BUY/WATCH signals ──
    print("\n=== 價格區間 (BUY/WATCH) ===")
    t0 = time.time()
    price_targets = [s for s in signals if s["action"] in ("BUY", "WATCH")]
    if quick and len(price_targets) > 50:
        price_targets = sorted(price_targets, key=lambda x: abs(x.get('score', 0)), reverse=True)[:50]
        print(f"  ⚡ 快速模式: 只算 top 50 (共 {len(price_targets)} 支)")
    
    def _fetch_levels(sig):
        levels = compute_price_levels(sig["code"], sig.get("market", "上市"))
        return (sig["code"], levels)
    
    with ThreadPoolExecutor(max_workers=8) as ex:
        level_results = list(ex.map(_fetch_levels, price_targets))
    
    level_lookup = {code: lvl for code, lvl in level_results if lvl}
    for s in signals:
        if s["code"] in level_lookup:
            s["price_levels"] = level_lookup[s["code"]]
    
    print(f"  {len(level_lookup)}/{len(price_targets)} 支計算完成 ({time.time()-t0:.1f}秒)")
    
    # ── Step 7c: Financial news ──
    print("\n=== 財經新聞 ===")
    t0 = time.time()
    try:
        tw_news = collect_tw_news()
        print(f"  共 {tw_news['total']} 則新聞")
        for cat, items in tw_news["categories"].items():
            print(f"    {cat}: {len(items)}")
    except Exception as e:
        tw_news = {"total": 0, "categories": {}}
        print(f"  ⚠️ {e}")
    print(f"  ({time.time()-t0:.1f}秒)")
    
    # ── Step 8: Cross-market linkage ──
    print("\n=== 跨市場聯動 ===")
    t0 = time.time()
    try:
        us_data = fetch_us_overnight()
        cross_signals = generate_cross_market_signals(us_data, stocks)
        print(f"  美股數據: {len(us_data)} 支")
        print(f"  聯動訊號: {len(cross_signals)} 筆")
        for cs in cross_signals[:5]:
            print(f"    {cs['note']}")
        
        # Apply cross-market score adjustments
        for cs in cross_signals:
            code = cs["tw_code"]
            if code in stocks:
                if "cross_signals" not in stocks[code]:
                    stocks[code]["cross_signals"] = []
                stocks[code]["cross_signals"].append(cs)
    except Exception as e:
        us_data = {}
        cross_signals = []
        print(f"  ⚠️ {e}")
    
    print(f"  ({time.time()-t0:.1f}秒)")
    
    # ── Step 8b: Merge TWSE fundamentals (PE/PB/殖利率/月營收) ──
    print("\n=== TWSE 基本面數據 ===")
    try:
        from fetch_tw_fundamentals import fetch_twse_pe_pb, fetch_twse_revenue
        twse_pe = fetch_twse_pe_pb()
        twse_rev = fetch_twse_revenue()
        
        merged_pe = 0
        merged_rev = 0
        for s in signals:
            code = s.get("code", "")
            # Merge PE/PB (TWSE takes priority for stocks without Yahoo deep data)
            if code in twse_pe:
                pe_info = twse_pe[code]
                yahoo = s.get("yahoo", {})
                if not yahoo.get("pe") and pe_info.get("pe"):
                    if "yahoo" not in s:
                        s["yahoo"] = {}
                    s["yahoo"]["pe"] = pe_info["pe"]
                    merged_pe += 1
                if not yahoo.get("pb") and pe_info.get("pb"):
                    if "yahoo" not in s:
                        s["yahoo"] = {}
                    s["yahoo"]["pb"] = pe_info["pb"]
                # Always set TWSE PE/PB as authoritative
                s["twse_pe"] = pe_info.get("pe")
                s["twse_pb"] = pe_info.get("pb")
                s["div_yield"] = pe_info.get("div_yield")
            
            # Merge revenue
            if code in twse_rev:
                rev = twse_rev[code]
                s["revenue"] = {
                    "monthly": rev.get("revenue"),
                    "yoy_pct": rev.get("rev_yoy_pct"),
                    "mom_pct": rev.get("rev_mom_pct"),
                    "cum_yoy_pct": rev.get("cum_yoy_pct"),
                    "period": rev.get("period"),
                }
                merged_rev += 1
                
                # Revenue scoring bonus (cap at 999% to filter anomalies from near-zero base)
                yoy = rev.get("rev_yoy_pct") or 0
                if yoy > 999:
                    # Near-zero base → not meaningful signal, display capped
                    s["revenue"]["yoy_pct"] = 999
                    s["reasons"].append("營收YoY>999%(低基期)")
                elif yoy > 50:
                    s["score"] += 2
                    s["reasons"].append(f"🔥營收YoY+{yoy:.0f}%爆發")
                elif yoy > 20:
                    s["score"] += 1
                    s["reasons"].append(f"📈營收YoY+{yoy:.0f}%")
                elif yoy < -20:
                    s["score"] -= 1
                    s["reasons"].append(f"⚠️營收YoY{yoy:.0f}%衰退")
        
        # Re-sort by score after revenue adjustment
        signals.sort(key=lambda x: -x["score"])
        # Re-evaluate actions after score changes
        buy_min = tw_regime.get("buy_min", 5)
        for s in signals:
            old_action = s["action"]
            if s["score"] >= buy_min and old_action in ("WATCH", "NEUTRAL"):
                s["action"] = "BUY"
                s["action_zh"] = "🟢買入"
            elif s["score"] < buy_min and old_action == "BUY":
                s["action"] = "WATCH"
                s["action_zh"] = "👀觀望"
        
        # ── Derived metrics: ROE, PEG, revenue acceleration ──
        derived_roe = 0
        derived_peg = 0
        for s in signals:
            code = s.get("code", "")
            pe = s.get("twse_pe") or (s.get("yahoo", {}).get("pe"))
            pb = s.get("twse_pb") or (s.get("yahoo", {}).get("pb"))
            
            # ROE = PB / PE × 100 (derived from PE and PB)
            # Only if Yahoo didn't already provide ROE
            yahoo_roe = s.get("yahoo", {}).get("roe")
            if pe and pb and pe > 0 and not yahoo_roe:
                roe = round(pb / pe * 100, 1)
                if "yahoo" not in s:
                    s["yahoo"] = {}
                s["yahoo"]["roe"] = roe
                derived_roe += 1
                
                # ROE ÷ PB efficiency scoring (same as US system)
                roe_eff = roe / pb if pb > 0 else 0
                s["roe_efficiency"] = round(roe_eff, 1)
                if roe_eff > 5.0:
                    s["score"] += 1
                    s["reasons"].append(f"ROE效率{roe_eff:.1f}(優)")
                elif roe_eff < 0.5 and roe_eff > 0:
                    s["score"] -= 1
                    s["reasons"].append(f"ROE效率{roe_eff:.1f}(差)")
            elif yahoo_roe and pb and pb > 0:
                s["roe_efficiency"] = round(yahoo_roe / pb, 1)
            
            # EPS: Yahoo trailingEps → derive from Price/PE
            yahoo_eps = s.get("yahoo", {}).get("eps")
            if yahoo_eps:
                s["eps"] = round(yahoo_eps, 2)
            elif pe and pe > 0 and s.get("price"):
                s["eps"] = round(s["price"] / pe, 2)
            
            # Forward EPS from Yahoo
            fwd_eps = s.get("yahoo", {}).get("fwd_eps")
            if fwd_eps:
                s["fwd_eps"] = round(fwd_eps, 2)
            
            # DSO & DIO — 景氣/需求指標
            yahoo = s.get("yahoo", {})
            dso = yahoo.get("dso")
            dso_prev = yahoo.get("dso_prev")
            dio = yahoo.get("dio")
            dio_prev = yahoo.get("dio_prev")
            if dso is not None:
                s["dso"] = dso
                if dso_prev is not None and dso_prev > 0:
                    dso_chg = round(dso - dso_prev, 1)
                    dso_pct = round((dso - dso_prev) / dso_prev * 100, 0)
                    s["dso_chg"] = dso_chg
                    # DSO: only penalize deterioration (>30% increase), don't reward improvement
                    if dso_pct > 30 and dso_chg > 10:
                        s["score"] -= 1
                        s["reasons"].append(f"⚠️收現天數+{dso_chg:.0f}天(收帳惡化)")
            if dio is not None:
                s["dio"] = dio
                if dio_prev is not None and dio_prev > 0:
                    dio_chg = round(dio - dio_prev, 1)
                    dio_pct = round((dio - dio_prev) / dio_prev * 100, 0)
                    s["dio_chg"] = dio_chg
                    # DIO: only penalize buildup (>30% increase), don't reward reduction
                    if dio_pct > 30 and dio_chg > 15:
                        s["score"] -= 1
                        s["reasons"].append(f"⚠️售貨天數+{dio_chg:.0f}天(庫存堆積)")
            
            # 季度毛利率趨勢
            gm_q = yahoo.get("gm_q", [])
            if gm_q:
                s["gm"] = gm_q[0]  # latest quarter
                if len(gm_q) >= 2:
                    gm_chg = round(gm_q[0] - gm_q[1], 1)
                    s["gm_chg"] = gm_chg
                    # GM: only penalize compression (>5pp drop), expansion is info-only
                    if gm_chg < -5:
                        s["score"] -= 1
                        s["reasons"].append(f"⚠️毛利率{gm_chg}pp(壓縮)")
                if len(gm_q) >= 4:
                    s["gm_4q"] = gm_q  # all 4 quarters for trend display
            
            # PEG = PE / 營收YoY成長率 (近似)
            rev = s.get("revenue", {})
            rev_yoy = rev.get("yoy_pct")
            if pe and pe > 0 and rev_yoy and rev_yoy > 5:  # Only meaningful if growing >5%
                peg = round(pe / rev_yoy, 2)
                s["peg"] = peg
                derived_peg += 1
                
                if peg < 0.5:
                    s["score"] += 1
                    s["reasons"].append(f"PEG={peg:.1f}(極低估)")
                elif peg < 1.0:
                    s["reasons"].append(f"PEG={peg:.1f}(合理)")
                elif peg > 3.0:
                    s["reasons"].append(f"PEG={peg:.1f}(偏貴)")
            
            # Revenue acceleration: this month YoY vs cumulative YoY
            cum_yoy = rev.get("cum_yoy_pct")
            if rev_yoy is not None and cum_yoy is not None:
                accel = round(rev_yoy - cum_yoy, 1)
                s["rev_acceleration"] = accel
                if accel > 20:
                    s["reasons"].append("🚀營收加速中")
                elif accel < -20:
                    s["reasons"].append("📉營收減速中")
        
        # Final re-sort after all scoring
        signals.sort(key=lambda x: -x["score"])
        
        print(f"  PE/PB 補齊: {merged_pe}, 營收合併: {merged_rev}")
        print(f"  推算 ROE: {derived_roe}, 推算 PEG: {derived_peg}")
    except Exception as e:
        print(f"  ⚠️ TWSE基本面失敗: {e}")
        import traceback; traceback.print_exc()
    
    # ── Step 8c: TWSE 季報 (損益表 + 財務比率) ──
    print("\n=== TWSE 季報 ===")
    try:
        qcache_path = os.path.join(os.path.dirname(__file__), "tw_quarterly_cache.json")
        qcache = {}
        try:
            with open(qcache_path) as f:
                qcache = json.load(f)
        except:
            pass
        
        # Fetch latest filings
        inc_data = _fetch_with_retry("https://openapi.twse.com.tw/v1/opendata/t187ap14_L")
        rat_data = _fetch_with_retry("https://openapi.twse.com.tw/v1/opendata/t187ap17_L")
        
        new_count = 0
        if inc_data:
            for d in inc_data:
                code = d.get("公司代號", "").strip()
                if not code:
                    continue
                q_key = f"{d.get('年度','')}Q{d.get('季別','')}"
                eps_str = d.get("基本每股盈餘(元)", "")
                rev_str = d.get("營業收入", "")
                oi_str = d.get("營業利益", "")
                ni_str = d.get("稅後淨利", "")
                
                entry = qcache.get(code, {})
                entry["quarter"] = q_key
                try: entry["eps_q"] = float(eps_str)
                except: pass
                try: entry["revenue_k"] = float(rev_str)
                except: pass
                try: entry["op_income_k"] = float(oi_str)
                except: pass
                try: entry["net_income_k"] = float(ni_str)
                except: pass
                qcache[code] = entry
                new_count += 1
        
        if rat_data:
            for d in rat_data:
                code = d.get("公司代號", "").strip()
                if not code:
                    continue
                entry = qcache.get(code, {})
                gm = d.get("毛利率(%)(營業毛利)/(營業收入)", "")
                oi_r = d.get("營業利益率(%)(營業利益)/(營業收入)", "")
                ni_r = d.get("稅後純益率(%)(稅後純益)/(營業收入)", "")
                try: entry["gm_pct"] = float(gm)
                except: pass
                try: entry["oi_pct"] = float(oi_r)
                except: pass
                try: entry["ni_pct"] = float(ni_r)
                except: pass
                qcache[code] = entry
        
        # Save cache
        with open(qcache_path, "w") as f:
            json.dump(qcache, f, ensure_ascii=False)
        
        # Merge into signals
        q_merged = 0
        for s in signals:
            code = s.get("code", "")
            qd = qcache.get(code)
            if not qd:
                continue
            q_merged += 1
            if qd.get("eps_q") is not None and not s.get("eps"):
                s["eps"] = round(qd["eps_q"], 2)
            if qd.get("gm_pct") is not None and not s.get("gm"):
                s["gm"] = qd["gm_pct"]
            if qd.get("oi_pct") is not None:
                s["oi_margin"] = qd["oi_pct"]
            if qd.get("ni_pct") is not None:
                s["ni_margin"] = qd["ni_pct"]
            s["q_report"] = qd.get("quarter", "")
        
        print(f"  最新申報: {new_count} 家, 快取總計: {len(qcache)} 家, 合併: {q_merged} 家")
    except Exception as e:
        print(f"  ⚠️ TWSE季報失敗: {e}")
    
    # ── Step 8c-1: Sub-industry classification (32 categories) ──
    print("\n=== 子產業分類 ===")
    try:
        from tw_sector_map import classify_stock, MERGE_MAP
        # Load manual mapping
        sub_map_path = os.path.join(os.path.dirname(__file__), "tw_sub_industry.json")
        manual_map = {}
        try:
            with open(sub_map_path, "r") as f:
                manual_map = json.load(f)
        except:
            pass
        
        sub_counts = {}
        for s in signals:
            code = s.get("code", "")
            yahoo_ind = s.get("yahoo", {}).get("industry")
            twse_ind = s.get("industry", "")
            sub = classify_stock(code, manual_map, yahoo_ind, twse_ind)
            s["sub_industry"] = sub
            sub_counts[sub] = sub_counts.get(sub, 0) + 1
        
        print(f"  {len(sub_counts)} 個子產業")
        for k, v in sorted(sub_counts.items(), key=lambda x: -x[1])[:10]:
            print(f"    {k:<16} {v}支")
    except Exception as e:
        print(f"  ⚠️ 子產業分類失敗: {e}")
        import traceback; traceback.print_exc()
    
    # ── Step 8c-2: TWSE 官方產業指數 + 資金流向 ──
    print("\n=== TWSE 官方板塊資金流向 ===")
    sector_output = []
    try:
        # TWSE BFIAMU: official sector index with volume and daily change
        bfi_url = "https://www.twse.com.tw/rwd/zh/afterTrading/BFIAMU?response=json"
        bfi_req = urllib.request.Request(bfi_url, headers={"User-Agent": "Mozilla/5.0 StockIQ/1.0"})
        bfi_resp = urllib.request.urlopen(bfi_req, timeout=15)
        bfi_data = json.loads(bfi_resp.read())
        
        # Parse BFIAMU: sector name, volume, amount, trades, change
        bfi_sectors = {}
        for row in bfi_data.get("data", []):
            name = row[0].strip().replace("類指數", "").replace("指數", "")
            # Skip aggregate indices
            if name in ["電子", "化學生技醫療"]:
                continue
            try:
                amount = int(row[2].replace(",", ""))
                change_pts = float(row[4].replace(",", ""))
                bfi_sectors[name] = {"amount": amount, "change_pts": change_pts}
            except:
                pass
        
        # MI_5MINS_INDEX: today's sector closing index levels
        SECTOR_FIELDS = [
            (4, "水泥"), (5, "食品"), (6, "塑膠"), (7, "紡織纖維"),
            (8, "電機機械"), (9, "電器電纜"),
            (11, "化學"), (12, "生技醫療"), (13, "玻璃陶瓷"), (14, "造紙"),
            (15, "鋼鐵"), (16, "橡膠"), (17, "汽車"),
            (19, "半導體"), (20, "電腦及週邊設備"), (21, "光電"),
            (22, "通信網路"), (23, "電子零組件"), (24, "電子通路"),
            (25, "資訊服務"), (26, "其他電子"), (27, "建材營造"),
            (28, "航運業"), (29, "觀光餐旅"), (30, "金融保險"),
            (31, "貿易百貨"), (32, "油電燃氣"), (33, "其他"),
            (34, "綠能環保"), (35, "數位雲端"), (36, "運動休閒"),
            (37, "居家生活"),
        ]
        
        def _fetch_sector_indices(date_str):
            url = f"https://www.twse.com.tw/rwd/zh/TAIEX/MI_5MINS_INDEX?date={date_str}&response=json"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 StockIQ/1.0"})
            resp = urllib.request.urlopen(req, timeout=15)
            data = json.loads(resp.read())
            rows = data.get("data", [])
            if not rows:
                return None
            last = rows[-1]
            result = {}
            for idx, name in SECTOR_FIELDS:
                try:
                    result[name] = float(last[idx].replace(",", ""))
                except:
                    pass
            return result
        
        today_str = datetime.now().strftime("%Y%m%d")
        today_idx = _fetch_sector_indices(today_str)
        
        # 4W ago (try 3 dates)
        w4_idx = None
        for delta in [28, 29, 30]:
            d = (datetime.now() - timedelta(days=delta)).strftime("%Y%m%d")
            time.sleep(0.3)
            w4_idx = _fetch_sector_indices(d)
            if w4_idx:
                break
        
        # 52W ago (try 3 dates)
        w52_idx = None
        for delta in [364, 365, 366]:
            d = (datetime.now() - timedelta(days=delta)).strftime("%Y%m%d")
            time.sleep(0.3)
            w52_idx = _fetch_sector_indices(d)
            if w52_idx:
                break
        
        print(f"  官方指數: 今日={len(today_idx or {})} 4W={len(w4_idx or {})} 52W={len(w52_idx or {})}")
        
        # Map TWSE industry codes to official sector names
        # Use module-level INDUSTRY_TO_SECTOR
        
        # Group signals by TWSE industry
        sector_groups = {}
        for s in signals:
            code = s.get("code", "")
            price = s.get("price", 0) or 0
            volume = s.get("volume", 0) or 0
            change = s.get("change", 0) or 0
            prev_price = price - change if price else 0
            change_pct = round(change / prev_price * 100, 2) if prev_price > 0 else 0
            s["change_pct"] = change_pct
            
            ind = s.get("industry", "其他")
            sector = INDUSTRY_TO_SECTOR.get(ind, ind)
            
            inst = s.get("institutional", {})
            foreign_net = inst.get("foreign_net", 0) or 0
            trust_net = inst.get("trust_net", 0) or 0
            turnover = price * volume
            
            if sector not in sector_groups:
                sector_groups[sector] = {"foreign_net": 0, "trust_net": 0, "stocks": []}
            sg = sector_groups[sector]
            sg["foreign_net"] += foreign_net
            sg["trust_net"] += trust_net
            sg["stocks"].append({
                "code": code, "name": s.get("name", ""),
                "change_pct": change_pct, "turnover": turnover,
                "foreign_net": foreign_net, "score": s.get("score", 0),
                "action": s.get("action", ""),
            })
        
        # Build sector output using TWSE official data
        for sector_name, bfi in bfi_sectors.items():
            sg = sector_groups.get(sector_name, {"foreign_net": 0, "trust_net": 0, "stocks": []})
            stk_list = sg["stocks"]
            n = len(stk_list)
            
            # Official data
            amount_b = round(bfi["amount"] / 1e8, 0)  # 億
            change_pts = bfi["change_pts"]
            
            # Index-based % change and 4W/52W
            idx_today = (today_idx or {}).get(sector_name)
            idx_4w = (w4_idx or {}).get(sector_name)
            idx_52w = (w52_idx or {}).get(sector_name)
            
            change_pct = round(change_pts / (idx_today - change_pts) * 100, 2) if idx_today and idx_today != change_pts else 0
            w4_chg = round((idx_today / idx_4w - 1) * 100, 1) if idx_today and idx_4w else None
            w52_chg = round((idx_today / idx_52w - 1) * 100, 1) if idx_today and idx_52w else None
            
            up = sum(1 for s in stk_list if s["change_pct"] > 0)
            down = sum(1 for s in stk_list if s["change_pct"] < 0)
            
            # Relative strength within sector
            avg_chg = change_pct  # Use official index change as benchmark
            for s in stk_list:
                s["rs"] = round(s["change_pct"] - avg_chg, 2)
            
            strongest = sorted(stk_list, key=lambda x: -x["rs"])[:5]
            weakest = sorted(stk_list, key=lambda x: x["rs"])[:5]
            
            flow_label = "🟢流入" if change_pct > 0.5 else "🔴流出" if change_pct < -0.5 else "⚪持平"
            
            sector_output.append({
                "sector": sector_name,
                "n": n,
                "amount_b": amount_b,
                "turnover_m": amount_b * 100,  # For backward compat
                "change_pct": change_pct,
                "change_pts": change_pts,
                "flow_pct": change_pct,  # backward compat
                "flow_label": flow_label,
                "avg_change": change_pct,
                "up": up, "down": down, "flat": n - up - down,
                "foreign_net_k": round(sg["foreign_net"] / 1000, 0),
                "trust_net_k": round(sg["trust_net"] / 1000, 0),
                "w4_chg": w4_chg,
                "w52_chg": w52_chg,
                "strongest": [{"code": s["code"], "name": s["name"], "change": s["change_pct"], "rs": s["rs"]} for s in strongest],
                "weakest": [{"code": s["code"], "name": s["name"], "change": s["change_pct"], "rs": s["rs"]} for s in weakest],
            })
        
        # 櫃買 skipped — user only wants 上市
        
        sector_output.sort(key=lambda x: -x["amount_b"])
        print(f"  {len(sector_output)} 個官方板塊")
        for sf in sector_output[:10]:
            w4s = f" 4W:{sf['w4_chg']:+.1f}%" if sf.get('w4_chg') is not None else ""
            print(f"    {sf['sector']:<12} 成交{sf['amount_b']:.0f}億 {sf['flow_label']} {sf['change_pct']:+.1f}%{w4s} 外資{sf['foreign_net_k']:+.0f}K")
    except Exception as e:
        sector_output = []
        print(f"  ⚠️ 板塊資金流向失敗: {e}")
        import traceback; traceback.print_exc()
    
    # ── Step 9: Build output ──
    # Summary stats
    buy_count = sum(1 for s in signals if s["action"] == "BUY")
    watch_count = sum(1 for s in signals if s["action"] == "WATCH")
    avoid_count = sum(1 for s in signals if s["action"] == "AVOID")
    
    # Industry breakdown
    industry_stats = {}
    for s in signals:
        ind = s.get("industry", "未分類")
        if ind not in industry_stats:
            industry_stats[ind] = {"count": 0, "buy": 0, "avg_score": 0, "total_score": 0}
        industry_stats[ind]["count"] += 1
        industry_stats[ind]["total_score"] += s["score"]
        if s["action"] == "BUY":
            industry_stats[ind]["buy"] += 1
    for ind in industry_stats:
        c = industry_stats[ind]["count"]
        industry_stats[ind]["avg_score"] = round(industry_stats[ind]["total_score"] / c, 1) if c else 0
    
    # Foreign net top
    foreign_top_buy = sorted(
        [s for s in signals if s["institutional"]["foreign_net"] > 0],
        key=lambda x: -x["institutional"]["foreign_net"]
    )[:20]
    foreign_top_sell = sorted(
        [s for s in signals if s["institutional"]["foreign_net"] < 0],
        key=lambda x: x["institutional"]["foreign_net"]
    )[:20]
    
    # Integrate futures into regime
    if futures_data:
        tw_regime["futures"] = futures_data
        ns = futures_data.get("foreign_net_short", 0)
        ns_change = futures_data.get("foreign_net_short_change_5d", 0) or 0
        # Futures sentiment overlay
        if ns > 80000 and ns_change > 3000:
            tw_regime["action_note"] += "。外資期貨淨空單持續擴大，防禦優先"
            if tw_regime["position_size"] > 0.3:
                tw_regime["position_size"] = 0.3
        elif ns > 80000:
            tw_regime["action_note"] += f"。外資淨空{ns:,}口，注意下檔風險"
    
    output = {
        "generated_at": tw.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "twse_date": twse_date_str,
        "market_regime": tw_regime,
        "total_stocks": len(signals),
        "summary": {
            "by_action": action_counts,
            "buy": buy_count,
            "watch": watch_count,
            "avoid": avoid_count,
        },
        "industry_stats": dict(sorted(industry_stats.items(), key=lambda x: -x[1]["avg_score"])),
        "foreign_top_buy": [{"code": s["code"], "name": s["name"], "net": s["institutional"]["foreign_net"], "price": s["price"]} for s in foreign_top_buy],
        "foreign_top_sell": [{"code": s["code"], "name": s["name"], "net": s["institutional"]["foreign_net"], "price": s["price"]} for s in foreign_top_sell],
        "signal_map_svg": generate_tw_signal_map(signals),
        "sector_flows": sector_output[:50],  # Top 50 sectors by turnover
        "signals": signals,  # All stocks (sorted by score desc)
        "accumulation": {
            "bullish": accum_dist["bullish"][:50],
            "bearish": accum_dist["bearish"][:50],
        },
    }
    
    # Add cross-market data to output
    output["cross_market"] = {
        "us_overnight": {k: v for k, v in us_data.items() if abs(v.get("change_pct", 0)) > 0.5},
        "linkage_signals": cross_signals[:30],
    } if us_data else None
    
    output["news"] = tw_news if tw_news.get("total", 0) > 0 else None
    
    # ── Step 10: Push ──
    print("\n=== Push to GitHub ===")
    # Deep NaN/Inf sanitizer
    import math
    def _sanitize(obj):
        if isinstance(obj, float):
            if math.isnan(obj) or math.isinf(obj):
                return None
        elif isinstance(obj, dict):
            return {k: _sanitize(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [_sanitize(v) for v in obj]
        return obj
    output = _sanitize(output)
    # Serialize with NaN protection + validate before push
    tw_json = json.dumps(output, ensure_ascii=False, allow_nan=False, default=str)
    json.loads(tw_json)  # validate: if browser can't parse it, don't push it
    if "NaN" in tw_json or "Infinity" in tw_json:
        raise ValueError(f"❌ JSON contains NaN/Infinity — aborting push")
    # Always write locally first
    local_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "tw", "data", "tw_signals.json")
    os.makedirs(os.path.dirname(local_path), exist_ok=True)
    with open(local_path, "w") as f:
        f.write(tw_json)
    print(f"  ✅ Local: {local_path} ({len(tw_json)//1024}KB)")
    
    # Try GitHub API push, fall back to git push
    pushed = False
    if GH_TOKEN:
        try:
            sha = gh_put("tw/data/tw_signals.json", tw_json, f"TW signals {tw.strftime('%Y/%m/%d')}")
            print(f"  ✅ GitHub API: tw/data/tw_signals.json → {sha}")
            pushed = True
        except Exception as e:
            print(f"  ⚠️ GitHub API failed ({e}), trying git push")
    
    if not pushed:
        import subprocess
        try:
            subprocess.run(['git', 'add', 'tw/data/tw_signals.json'],
                          cwd=os.path.dirname(os.path.dirname(__file__)),
                          capture_output=True, timeout=10)
            subprocess.run(['git', 'commit', '-m', f'TW signals {tw.strftime("%Y/%m/%d")}'],
                          cwd=os.path.dirname(os.path.dirname(__file__)),
                          capture_output=True, timeout=15)
            result = subprocess.run(['git', 'push', 'origin', 'gh-pages'],
                                   cwd=os.path.dirname(os.path.dirname(__file__)),
                                   capture_output=True, text=True, timeout=30)
            if result.returncode == 0:
                print("  ✅ Pushed via git")
            else:
                print(f"  ⚠️ Git push failed: {result.stderr[:100]}")
        except Exception as e:
            print(f"  ⚠️ Git push error: {e}")
    
    return output


if __name__ == "__main__":
    import sys
    quick_mode = '--quick' in sys.argv or '-q' in sys.argv
    run(quick=quick_mode)



