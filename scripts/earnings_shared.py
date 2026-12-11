#!/usr/bin/env python3
"""
Earnings report shared module - extracted from update_data.py
Contains SCAN_TICKERS and generate_earnings_report()
"""
import json
import yfinance as yf
from datetime import datetime, timezone, timedelta

SCAN_TICKERS = [
    # S&P 500 Top 50 (by market cap)
    "AAPL","MSFT","NVDA","AMZN","GOOGL","META","TSLA","AVGO","JPM","LLY",
    "V","XOM","UNH","MA","JNJ","PG","HD","ABBV","WMT","BAC",
    "NFLX","CRM","CVX","ORCL","KO","PEP","ACN","MCD","COST","ADBE",
    "TMO","CSCO","ABT","LIN","NKE","DHR","AMGN","TXN","NEE","PM",
    "BMY","RTX","UNP","HON","COP","QCOM","INTU","MS","GS","PLTR",
    # Nasdaq 100 additions
    "AMD","LRCX","KLAC","MRVL","CDNS","SNPS","FTNT","PANW","CRWD","DDOG",
    "ZS","OKTA","NET","SNOW","MDB","MNST","PCAR","PAYX","FAST","ODFL",
    "CSGP","VRSK","IDXX","WDAY","PYPL","EBAY","TEAM","TTD","DOCU","ZM",
    "ABNB","DASH","RIVN","LCID","HOOD","MSTR","COIN","INTC","AMAT","MU",
    # Semis / Storage
    "ON","WOLF","SWKS","MCHP","STM","ASML","TER","ARM","SMCI","BTDR","SNDK","WDC","STX","NXPI","TSM",
    # Space/Defense
    "RDW","RKLB","ASTS","SATL","LUNR","ACHR","JOBY","LMT","NOC","GD","BA",
    # Quantum
    "IONQ","RGTI","QUBT","QBTS","ARQQ",
    # Crypto/Web3
    "MARA","RIOT","CLSK","SQ","CIFR","BTBT","SOUN","BBAI",
    # Biotech
    "RXRX","HIMS","CRSP","BEAM","EDIT","PACB","MRNA","BNTX","NVAX","BFLY",
    # EV/Energy
    "NIO","FSLR","ENPH","PLUG","BLNK","CHPT","SEDG","CRNC",
    # Cybersecurity
    "S","TENB","QLYS","CYBR",
    # Social/SaaS
    "RBLX","LYFT","PINS","SNAP","U",
    # Fintech/Bank
    "BABA","FISV","GRAB","MELI","NU","OSCR","SOFI","TWLO","BMNR","CHYM","CRCG",
    # AI/Cloud additions
    "ALAB","ASAN","CRDO","FIG","HPE","IBM","NOW","PATH","RBRK","RDDT","RZLV","SHOP","TEM","WRD",
    # Semi additions
    "ACMR","ETN","LITE","NVT","NVTS","PENG","RMBS","VECO","VRT",
    # Space additions
    "DXYZ","LAES","PL","QSI","SIDU","SPCX","WKEY","XOVR",
    # Robotics/Industrial
    "HSAI","ISRG","SERV","SONY","SRFM",
    # Healthcare
    "TMDX",
    # Energy/Metals/Nuclear
    "ALB","BE","BKR","CCJ","EOSE","EQT","FCX","FTAI","GEV","IREN","LAC","LEU","MP","NBIS","OKLO","SLB","SMR",
    # Consumer/Life
    "CAVA","CELH","DUOL","ONON","SE","VITL",
    # Defense/Army
    "AVAV","BYRN","DPRO","KOPN","KTOS","LPTH","ONDS","PDYN","RCAT","UMAC",
    # Optical/Connectivity/Edge
    "AAOI","AEHR","AXTI","CIEN","COHR","CRWV","GLW","HIMX","NOK","SIVE",
    "CTM","GFS","LIDR","LWLG","POET",
    # Semi Equipment/Mini
    "AEIS","ASX","FORM","ICHR","MKSI","MOD","MXL","ONTO","OUST","SMTC","TTMI","UCTT","VIAV",
    # Biotech additions
    "VRTX","IOVA","OCUL","NUVB",
    # Consumer/Industrial additions
    "BYND","F","RACE","UPWK","OPEN","RIG","WING",
    # Other
    "AAL","AMPG","APLD","BZAI","EVLV","INFQ","ONMD","QNT","SIRI","UNHG","VSAT",
    # ETFs
    "SOXX","ARKK","WCLD","BOTZ","UFO","ICLN","XLK","XLF","XLE",
]

def interpret_earnings(symbol):
    """Interpret a stock's earnings data from yfinance. Returns dict with key metrics."""
    import yfinance as yf_ie
    t = yf_ie.Ticker(symbol)
    info = t.info or {}
    
    result = {
        'symbol': symbol,
        'price': info.get('currentPrice') or info.get('regularMarketPrice', '?'),
        'mcap_b': round(info.get('marketCap', 0) / 1e9, 1) if info.get('marketCap') else '?',
        'fwd_pe': info.get('forwardPE'),
        'peg': info.get('pegRatio', '?'),
        'rev_growth_yoy': round(info.get('revenueGrowth', 0) * 100, 1) if info.get('revenueGrowth') else '?',
        'recommendation': info.get('recommendationKey', '?'),
        'n_analysts': info.get('numberOfAnalystOpinions', '?'),
        'target_mean': info.get('targetMeanPrice'),
        'verdict': '',
        'findings': [],
        'risk_flags': [],
        'rev_quarterly': [],
        'gm_quarterly': [],
        'gm_change_2q': 0,
        'capex_quarterly': [],
        'capex_qoq': None,
    }
    
    # Get quarterly financials
    try:
        qf = t.quarterly_financials
        if qf is not None and not qf.empty:
            rev_cols = qf.columns[:8]
            for col in reversed(list(rev_cols)):
                rev = qf.loc['Total Revenue', col] if 'Total Revenue' in qf.index else None
                if rev:
                    result['rev_quarterly'].append({"val_b": round(rev / 1e9, 2)})
            
            # Gross margin
            for col in reversed(list(rev_cols)):
                rev = qf.loc['Total Revenue', col] if 'Total Revenue' in qf.index else None
                gp = qf.loc['Gross Profit', col] if 'Gross Profit' in qf.index else None
                if rev and gp and rev > 0:
                    result['gm_quarterly'].append({"val": round(gp / rev * 100, 1)})
            
            if len(result['gm_quarterly']) >= 2:
                result['gm_change_2q'] = result['gm_quarterly'][-1]['val'] - result['gm_quarterly'][-2]['val']
    except:
        pass
    
    # Get cash flow for capex
    try:
        qcf = t.quarterly_cashflow
        if qcf is not None and not qcf.empty:
            capex_row = 'Capital Expenditure' if 'Capital Expenditure' in qcf.index else None
            if capex_row:
                for col in reversed(list(qcf.columns[:8])):
                    val = qcf.loc[capex_row, col]
                    import math
                    if val and not (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
                        result["capex_quarterly"].append({"val_b": round(abs(val) / 1e9, 2)})
                
                if len(result['capex_quarterly']) >= 2 and result['capex_quarterly'][-2]['val_b'] > 0:
                    result['capex_qoq'] = (result['capex_quarterly'][-1]['val_b'] / result['capex_quarterly'][-2]['val_b'] - 1) * 100
    except:
        pass
    
    # Generate findings and risk flags
    rev_g = info.get('revenueGrowth', 0)
    earn_g = info.get('earningsGrowth', 0)
    gm = info.get('grossMargins', 0)
    om = info.get('operatingMargins', 0)
    
    if rev_g and rev_g > 0.2:
        result['findings'].append(f'營收年增 {rev_g*100:.0f}% — 高成長')
    if earn_g and earn_g > 0.3:
        result['findings'].append(f'盈餘年增 {earn_g*100:.0f}%')
    if gm and gm > 0.6:
        result['findings'].append(f'毛利率 {gm*100:.1f}% — 高毛利')
    if info.get('returnOnEquity') and info['returnOnEquity'] > 0.2:
        result['findings'].append(f'ROE {info["returnOnEquity"]*100:.0f}%')
    
    if rev_g and rev_g < -0.05:
        result['risk_flags'].append(f'營收年減 {abs(rev_g)*100:.0f}%')
    if om and om < 0:
        result['risk_flags'].append(f'營業利益率為負 {om*100:.1f}%')
    if info.get('debtToEquity') and info['debtToEquity'] > 200:
        result['risk_flags'].append(f'負債比偏高 {info["debtToEquity"]:.0f}%')
    if info.get('forwardPE') and info['forwardPE'] > 60:
        result['risk_flags'].append(f'FwdPE {info["forwardPE"]:.0f}x — 估值偏高')
    
    # Verdict
    good = len(result['findings'])
    bad = len(result['risk_flags'])
    if good > bad:
        result['verdict'] = '📈 正面'
    elif bad > good:
        result['verdict'] = '📉 警示'
    else:
        result['verdict'] = '📊 中性'
    
    return result


def generate_earnings_report(symbol, quarter_label=None):
    """Generate a full earnings report HTML page for a stock, including correlation analysis."""
    import yfinance as yf_er
    from datetime import date
    
    t = yf_er.Ticker(symbol)
    info = t.info
    
    # Get the interpretation
    interp = interpret_earnings(symbol)
    
    # Build correlation impact
    corr = globals().get('EARNINGS_CORRELATION', {}).get(symbol, {})
    corr_analysis = []
    
    # Determine if earnings were good/bad/neutral
    good_signals = len(interp.get("findings", []))
    bad_signals = len(interp.get("risk_flags", []))
    
    if good_signals > bad_signals:
        sentiment = "positive"
        sentiment_zh = "正面"
    elif bad_signals > good_signals:
        sentiment = "negative"
        sentiment_zh = "負面"
    else:
        sentiment = "neutral"
        sentiment_zh = "中性"
    
    # Analyze correlated stocks
    for rel_type, label_zh in [("same", "同產業"), ("up", "上游供應商"), ("down", "下游客戶"), ("capex", "CapEx受益"), ("cust", "客戶")]:
        related = corr.get(rel_type, [])
        for rel_sym in related:
            try:
                rel_t = yf_er.Ticker(rel_sym)
                rel_info = rel_t.info
                
                impact = ""
                if sentiment == "positive":
                    if rel_type == "same":
                        impact = f"同產業需求確認，{rel_sym}可能跟漲"
                    elif rel_type == "down":
                        impact = f"下游訂單可能增加"
                    elif rel_type == "up":
                        impact = f"上游供應鏈受益"
                    elif rel_type == "capex":
                        impact = f"CapEx增加→{rel_sym}訂單增"
                    elif rel_type == "cust":
                        impact = f"客戶需求強勁→佐證成長持續"
                elif sentiment == "negative":
                    if rel_type == "same":
                        impact = f"產業需求可能轉弱"
                    elif rel_type == "down":
                        impact = f"下游可能減少訂單"
                    elif rel_type == "up":
                        impact = f"上游供應鏈恐受衝擊"
                
                corr_analysis.append({
                    "symbol": rel_sym,
                    "relation": label_zh,
                    "price": rel_info.get("currentPrice"),
                    "fwd_pe": round(rel_info.get("forwardPE", 0), 1) if rel_info.get("forwardPE") else None,
                    "rev_growth": round(rel_info.get("revenueGrowth", 0) * 100, 1) if rel_info.get("revenueGrowth") else None,
                    "impact": impact,
                })
            except:
                corr_analysis.append({"symbol": rel_sym, "relation": label_zh, "impact": "數據取得失敗"})
    
    # Determine quarter label
    if not quarter_label:
        mrq = info.get("mostRecentQuarter")
        if mrq:
            from datetime import datetime as dt
            d = dt.fromtimestamp(mrq)
            quarter_label = f"{d.year}Q{(d.month-1)//3+1}"
        else:
            quarter_label = f"{date.today().year}Q{(date.today().month-1)//3+1}"
    
    # Generate HTML
    tw_now = datetime.now(timezone(timedelta(hours=8)))
    
    # Build filename for canonical
    _ql = quarter_label.lower().replace(" ", "-").replace("'", "")
    _fn = f"{symbol.lower()}-{_ql}"
    html = f"""<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<meta name="robots" content="index, follow">
<meta name="description" content="{symbol} {quarter_label} 財報分析：營收、毛利率、EPS、供應鏈連動解讀 — StockIQ">
<link rel="canonical" href="https://stockiq.tw/earnings/{_fn}.html">
<title>{symbol} {quarter_label} 財報解讀 — StockIQ</title>
<style>
body {{ font-family: -apple-system, BlinkMacSystemFont, sans-serif; max-width: 800px; margin: 0 auto; padding: 16px; background: #f8fafc; color: #1e293b; }}
.header {{ background: linear-gradient(135deg, #1e40af, #7c3aed); color: white; padding: 20px; border-radius: 12px; margin-bottom: 16px; }}
.card {{ background: white; border-radius: 10px; padding: 16px; margin-bottom: 12px; box-shadow: 0 1px 3px rgba(0,0,0,0.1); }}
.metric {{ display: inline-block; background: #f1f5f9; padding: 4px 10px; border-radius: 6px; margin: 2px; font-size: 13px; }}
.positive {{ color: #16a34a; }} .negative {{ color: #dc2626; }} .neutral {{ color: #64748b; }}
.corr-card {{ display: grid; grid-template-columns: 80px 1fr; gap: 8px; padding: 8px; background: #fefce8; border-radius: 6px; margin: 4px 0; font-size: 13px; }}
.trend-chart {{ display: flex; align-items: flex-end; gap: 2px; height: 60px; margin: 8px 0; }}
.trend-bar {{ background: #6366f1; border-radius: 2px 2px 0 0; min-width: 30px; text-align: center; font-size: 9px; color: white; }}
table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
th {{ background: #f1f5f9; padding: 6px; text-align: left; }}
td {{ padding: 6px; border-bottom: 1px solid #e2e8f0; }}
a {{ color: #6366f1; text-decoration: none; }}
</style>
</head>
<body>
<div style="background:linear-gradient(90deg,#f59e0b,#d97706);text-align:center;padding:8px 16px;border-radius:8px;margin-bottom:12px">
    <a href="https://buymeacoffee.com/SmartLifeCalendar" target="_blank" style="color:white;text-decoration:none;font-weight:600;font-size:13px">☕ Support StockIQ — <span style="text-decoration:underline">Buy Me a Coffee</span> · 請我喝杯咖啡</a>
</div>
<div style="margin-bottom:8px"><a href="../">← StockIQ</a> · <a href="index.html">財報總覽</a></div>
<div class="header">
    <div style="font-size:28px;font-weight:700">{symbol} {quarter_label}</div>
    <div style="font-size:16px;opacity:0.9">{interp.get('verdict', '')} · ${interp.get('price', '?')} · 市值${interp.get('mcap_b', '?')}B</div>
    <div style="font-size:12px;margin-top:4px">生成時間: {tw_now.strftime('%Y/%m/%d %H:%M')} TW · {corr.get('logic', '')}</div>
</div>

<div class="card">
    <h3 style="margin:0 0 8px">📊 關鍵指標</h3>
    <span class="metric">FwdPE: {round(interp['fwd_pe'],1) if interp.get('fwd_pe') else '?'}</span>
    <span class="metric">PEG: {interp.get('peg', '?')}</span>
    <span class="metric">營收成長: {interp.get('rev_growth_yoy', '?')}%</span>
    <span class="metric">推薦: {interp.get('recommendation', '?')}</span>
    <span class="metric">分析師: {interp.get('n_analysts', '?')}人</span>
    <span class="metric">目標價: ${round(interp['target_mean']) if interp.get('target_mean') else '?'}</span>
</div>
"""
    
    # Revenue chart
    rev_q = interp.get("rev_quarterly", [])
    if rev_q:
        max_rev = max(r["val_b"] for r in rev_q) or 1
        html += '<div class="card"><h3 style="margin:0 0 8px">📈 季度營收趨勢</h3><div class="trend-chart">'
        for r in rev_q:
            h = max(int(r["val_b"] / max_rev * 55), 5)
            html += f'<div class="trend-bar" style="height:{h}px"><div style="margin-top:-16px;color:#1e293b;font-size:10px">${r["val_b"]:.1f}B</div></div>'
        html += '</div><div style="display:flex;gap:2px;font-size:9px;color:#94a3b8">'
        for r in rev_q:
            html += f'<div style="min-width:30px;text-align:center">{r["date"][5:7]}</div>'
        html += '</div></div>'
    
    # Margin chart
    gm_q = interp.get("gm_quarterly", [])
    if gm_q:
        html += '<div class="card"><h3 style="margin:0 0 8px">💰 毛利率趨勢</h3><div class="trend-chart">'
        for g in gm_q:
            h = max(int(g["val"] / 100 * 55), 5)
            c = '#16a34a' if g == gm_q[-1] and interp.get("gm_change_2q", 0) > 0 else '#6366f1'
            html += f'<div class="trend-bar" style="height:{h}px;background:{c}"><div style="margin-top:-16px;color:#1e293b;font-size:10px">{g["val"]:.0f}%</div></div>'
        html += '</div></div>'
    
    # Findings
    findings = interp.get("findings", [])
    risks = interp.get("risk_flags", [])
    if findings or risks:
        html += '<div class="card"><h3 style="margin:0 0 8px">🔍 自動分析</h3>'
        for f in findings:
            html += f'<div class="positive" style="margin:4px 0">✅ {f}</div>'
        for r in risks:
            html += f'<div class="negative" style="margin:4px 0">⚠️ {r}</div>'
        html += '</div>'
    
    # CapEx detail
    capex_q = interp.get("capex_quarterly", [])
    if capex_q:
        html += '<div class="card"><h3 style="margin:0 0 8px">🏗️ 資本支出趨勢</h3><div class="trend-chart">'
        max_capex = max(r["val_b"] for r in capex_q) or 1
        for c in capex_q:
            h = max(int(c["val_b"] / max_capex * 55), 5)
            html += f'<div class="trend-bar" style="height:{h}px;background:#f59e0b"><div style="margin-top:-16px;color:#1e293b;font-size:10px">${c["val_b"]:.1f}B</div></div>'
        html += '</div>'
        if interp.get("capex_qoq"):
            html += f'<div style="font-size:12px;color:#92400e">QoQ: {interp["capex_qoq"]:+.0f}%</div>'
        html += '</div>'
    
    # ── Moat / Competitive Advantage Section ──
    try:
        moat_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "moat_cache.json")
        if not os.path.exists(moat_path):
            # Try loading from GitHub
            _mr = requests.get(f"{API}/contents/data/moat_data.json?ref=gh-pages",
                             headers={"Authorization": f"token {GH_TOKEN}", "Accept": "application/vnd.github.v3+json"}, timeout=10)
            if _mr.status_code == 200:
                import base64 as _b64
                _moat_all = json.loads(_b64.b64decode(_mr.json()["content"]).decode())
                with open(moat_path, "w") as _mf:
                    json.dump(_moat_all, _mf)
        else:
            with open(moat_path) as _mf:
                _moat_all = json.load(_mf)

        _moat = _moat_all.get("stocks", {}).get(symbol, {})
        if _moat and _moat.get("moat_score", 0) > 0:
            grade_color = {"wide": "#16a34a", "narrow": "#6366f1", "emerging": "#f59e0b"}.get(_moat["moat_grade"], "#94a3b8")
            html += f'<div class="card" style="border-left:4px solid {grade_color}">'
            html += f'<h3 style="margin:0 0 8px">🏰 護城河分析</h3>'
            html += f'<div style="font-size:16px;font-weight:700;color:{grade_color}">{_moat["moat_grade_zh"]}</div>'
            if _moat.get("moat_type_zh"):
                html += f'<div style="font-size:13px;color:#64748b;margin:4px 0">類型: {_moat["moat_type_zh"]}</div>'
            # Key metrics
            metrics_html = []
            if _moat.get("rpo_b"):
                metrics_html.append(f'<span class="metric">RPO: ${_moat["rpo_b"]}B</span>')
            if _moat.get("contract_liability_b"):
                metrics_html.append(f'<span class="metric">客戶預付: ${_moat["contract_liability_b"]}B</span>')
            if _moat.get("purchase_obligation_b"):
                metrics_html.append(f'<span class="metric">採購義務: ${_moat["purchase_obligation_b"]}B</span>')
            if _moat.get("rd_expense_b"):
                metrics_html.append(f'<span class="metric">R&D: ${_moat["rd_expense_b"]}B</span>')
            if metrics_html:
                html += '<div style="margin:6px 0">' + ' '.join(metrics_html) + '</div>'
            # Details
            if _moat.get("details"):
                html += '<div style="font-size:12px;margin-top:6px">'
                for d in _moat["details"]:
                    html += f'<div style="margin:2px 0;color:#334155">• {d}</div>'
                html += '</div>'
            html += '</div>'
    except Exception:
        pass  # Moat data optional

    # ── Tech Shift Section ──
    try:
        _ts_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tech_shifts.json")
        if os.path.exists(_ts_path):
            with open(_ts_path) as _tf:
                _tech = json.load(_tf)
            _relevant_shifts = []
            for shift in _tech.get("shifts", []):
                all_stocks = shift.get("winners", []) + shift.get("losers", []) + shift.get("neutral_beneficiary", []) + shift.get("potential_losers", [])
                if symbol in all_stocks:
                    role = "winner" if symbol in shift.get("winners", []) else \
                           "loser" if symbol in shift.get("losers", []) else \
                           "potential_loser" if symbol in shift.get("potential_losers", []) else "beneficiary"
                    _relevant_shifts.append((shift, role))

            if _relevant_shifts:
                html += '<div class="card"><h3 style="margin:0 0 8px">🔄 科技轉換影響</h3>'
                for shift, role in _relevant_shifts:
                    role_colors = {"winner": "#16a34a", "loser": "#dc2626", "potential_loser": "#f59e0b", "beneficiary": "#6366f1"}
                    role_labels = {"winner": "🟢 受益者", "loser": "🔴 受衝擊", "potential_loser": "🟡 潛在風險", "beneficiary": "🔵 間接受益"}
                    rc = role_colors.get(role, "#64748b")
                    rl = role_labels.get(role, "")
                    stage = shift.get("stage_zh", "")
                    html += f'<div style="background:#f8fafc;padding:8px;border-radius:6px;margin:4px 0;border-left:3px solid {rc}">'
                    html += f'<div style="font-weight:600;font-size:14px">{shift["name"]} <span style="font-size:11px;color:{rc}">{rl}</span></div>'
                    html += f'<div style="font-size:11px;color:#64748b">階段: {stage} · {shift.get("catalyst", "")}</div>'
                    if shift.get("winners"):
                        html += f'<div style="font-size:11px;margin-top:4px">受益股: {", ".join(shift["winners"])}</div>'
                    if shift.get("notes"):
                        html += f'<div style="font-size:11px;color:#475569;margin-top:2px">{shift["notes"]}</div>'
                    html += '</div>'
                html += '</div>'
    except Exception:
        pass  # Tech shift data optional

    # Correlation analysis
    if corr_analysis:
        html += f'''<div class="card">
    <h3 style="margin:0 0 8px">🔗 關聯公司影響分析</h3>
    <div style="font-size:12px;color:#64748b;margin-bottom:8px">{symbol} 財報{sentiment_zh} → 對以下公司的預期影響</div>
    <table>
    <tr><th>股票</th><th>關係</th><th>股價</th><th>FwdPE</th><th>營收成長</th><th>影響判斷</th></tr>'''
        for c in corr_analysis:
            impact_color = '#16a34a' if '受益' in c.get('impact','') or '增' in c.get('impact','') or '跟漲' in c.get('impact','') else '#dc2626' if '衝擊' in c.get('impact','') or '轉弱' in c.get('impact','') else '#64748b'
            html += f'''<tr>
            <td><b>{c["symbol"]}</b></td>
            <td>{c.get("relation","")}</td>
            <td>${c.get("price","?")}</td>
            <td>{c.get("fwd_pe","?")}</td>
            <td>{c.get("rev_growth","?")}%</td>
            <td style="color:{impact_color}">{c.get("impact","")}</td>
            </tr>'''
        html += '</table></div>'
    
    html += f'''
<div style="text-align:center;margin:16px 0">
    <a href="https://buymeacoffee.com/SmartLifeCalendar" target="_blank" style="display:inline-block;background:linear-gradient(135deg,#f59e0b,#d97706);color:white;padding:14px 40px;border-radius:24px;font-size:15px;font-weight:700;text-decoration:none;box-shadow:0 4px 12px rgba(245,158,11,0.4)">☕ 覺得有用？請我喝杯咖啡 · Buy Me a Coffee</a>
</div>
<div style="text-align:center;padding:20px;font-size:11px;color:#94a3b8">
StockIQ 自動財報解讀 · 僅供參考，非投資建議 · <a href="https://stockiq.tw">stockiq.tw</a> · <a href="mailto:smartlifecalendar@gmail.com">📧 聯絡</a>
</div>
</body></html>'''
    
    return html, quarter_label, interp


def generate_earnings_index(reports_meta):
    """Generate index page listing all earnings reports."""
    tw_now = datetime.now(timezone(timedelta(hours=8)))
    
    # Group by quarter
    by_quarter = defaultdict(list)
    for r in reports_meta:
        by_quarter[r["quarter"]].append(r)
    
    html = f"""<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>財報解讀總覽 — StockIQ</title>
<style>
body {{ font-family: -apple-system, BlinkMacSystemFont, sans-serif; max-width: 800px; margin: 0 auto; padding: 16px; background: #f8fafc; color: #1e293b; }}
.card {{ background: white; border-radius: 10px; padding: 16px; margin-bottom: 12px; box-shadow: 0 1px 3px rgba(0,0,0,0.1); }}
a {{ color: #6366f1; text-decoration: none; }}
.grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 8px; }}
.stock-card {{ background: #f8fafc; padding: 8px 12px; border-radius: 6px; border-left: 3px solid #6366f1; }}
</style>
</head>
<body>
<div style="background:linear-gradient(90deg,#f59e0b,#d97706);text-align:center;padding:8px 16px;border-radius:8px;margin-bottom:12px">
    <a href="https://buymeacoffee.com/SmartLifeCalendar" target="_blank" style="color:white;text-decoration:none;font-weight:600;font-size:13px">☕ Support StockIQ — <span style="text-decoration:underline">Buy Me a Coffee</span> · 請我喝杯咖啡</a>
</div>
<div style="margin-bottom:8px"><a href="../">← StockIQ</a></div>
<h1>📋 財報解讀總覽</h1>
<div style="color:#64748b;margin-bottom:16px">更新: {tw_now.strftime('%Y/%m/%d %H:%M')} TW</div>
"""
    
    for quarter in sorted(by_quarter.keys(), reverse=True):
        reports = by_quarter[quarter]
        html += f'<div class="card"><h2>{quarter}</h2><div class="grid">'
        for r in sorted(reports, key=lambda x: x.get("date", ""), reverse=True):
            verdict = r.get("verdict", "")
            color = '#16a34a' if '強勢' in verdict else '#dc2626' if '警戒' in verdict else '#f59e0b'
            html += f'''<a href="{r["filename"]}" class="stock-card" style="border-left-color:{color}">
                <div style="font-weight:600;font-size:14px">{r["symbol"]}</div>
                <div style="font-size:12px">{verdict}</div>
                <div style="font-size:11px;color:#64748b">{r.get("date", "")}</div>
            </a>'''
        html += '</div></div>'
    
    html += '</body></html>'
    return html


# ── Macro Risk Monitor ──
MACRO_RISK_TICKERS = {
    "rates": {"^TNX": "10Y殖利率", "^FVX": "5Y殖利率", "^TYX": "30Y殖利率", "^IRX": "13W利率"},
    "credit": {"HYG": "高收益債", "LQD": "投資等級債", "TLT": "長債"},
    "fear": {"^VIX": "VIX恐慌"},
    "fx": {"DX-Y.NYB": "美元指數", "GLD": "黃金", "BTC-USD": "比特幣"},
    "regional": {"EWY": "韓國", "EWJ": "日本", "FXI": "中國", "EEM": "新興市場", "EWT": "台灣", "EWG": "德國"},
    "rotation": {"XLU": "公用事業", "XLP": "必需消費", "XLY": "非必需消費", "XLK": "科技"},
    "commodity": {"USO": "原油", "UNG": "天然氣"},
    "us_index": {"^GSPC": "S&P500", "^RUT": "Russell2000"},
}

REGIONAL_SUPPLY_CHAIN = {
    "EWY": {"exposed": ["MU", "SNDK", "NVDA", "AMD"], "logic": "韓國=Samsung/SK Hynix，記憶體供應鏈"},
    "EWT": {"exposed": ["NVDA", "AMD", "AVGO", "QCOM", "AAPL", "ASML"], "logic": "台灣=TSMC，全球晶圓代工"},
    "FXI": {"exposed": ["AAPL", "TSLA", "NIO", "QCOM", "TXN"], "logic": "中國=製造+消費市場"},
    "EWJ": {"exposed": ["INTC", "TER", "AMAT"], "logic": "日本=半導體材料+設備"},
    "EWG": {"exposed": ["ASML"], "logic": "歐洲=ASML供應鏈"},
}


