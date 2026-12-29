#!/usr/bin/env python3
"""
StockIQ Taiwan Deep Stock Report Generator v1
Uses Claude Haiku for in-depth analysis of TWSE-listed stocks.
Output: tw/reports/*.html + tw/data/stock_reports.json
Runs: Weekly (Saturday) after TW signals
"""
import os, sys, json, base64, urllib.request, time, re
from datetime import datetime, timedelta, timezone
from collections import defaultdict

sys.path.insert(0, os.path.dirname(__file__))

GH_TOKEN = os.environ.get("GH_TOKEN", "")
if not GH_TOKEN:
    _gt = '/data/.openclaw/secrets/gh_token'
    if os.path.exists(_gt):
        with open(_gt) as _gf:
            GH_TOKEN = _gf.read().strip()
ANTHROPIC_KEY = os.environ.get("CLAUDE_API_KEY") or os.environ.get("ANTHROPIC_API_KEY", "")
if not ANTHROPIC_KEY:
    _kp = '/data/.openclaw/secrets/claude_api_key'
    if os.path.exists(_kp):
        with open(_kp) as _kf:
            ANTHROPIC_KEY = _kf.read().strip()
REPO = "smartlife-calendar/AI-Investment-HQ"
GH_HEADERS = {"Authorization": f"token {GH_TOKEN}", "Accept": "application/vnd.github.v3+json"}
API = f"https://api.github.com/repos/{REPO}"
TW_TZ = timezone(timedelta(hours=8))


def gh_get_json_raw(path):
    url = f"https://raw.githubusercontent.com/{REPO}/gh-pages/{path}"
    req = urllib.request.Request(url, headers={"Authorization": f"token {GH_TOKEN}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except Exception as e:
        print(f"  ⚠️ Failed to get {path}: {e}")
        return None


def gh_batch_push(files, msg, branch="gh-pages"):
    ref_url = f"{API}/git/refs/heads/{branch}"
    req = urllib.request.Request(ref_url, headers=GH_HEADERS)
    with urllib.request.urlopen(req, timeout=10) as r:
        commit_sha = json.loads(r.read())["object"]["sha"]
    
    commit_url = f"{API}/git/commits/{commit_sha}"
    req = urllib.request.Request(commit_url, headers=GH_HEADERS)
    with urllib.request.urlopen(req, timeout=10) as r:
        base_tree = json.loads(r.read())["tree"]["sha"]
    
    tree_items = []
    for path, content in files.items():
        blob_data = json.dumps({"content": content, "encoding": "utf-8"}).encode()
        req = urllib.request.Request(f"{API}/git/blobs", data=blob_data,
            headers={**GH_HEADERS, "Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=15) as r:
            blob_sha = json.loads(r.read())["sha"]
        tree_items.append({"path": path, "mode": "100644", "type": "blob", "sha": blob_sha})
    
    tree_data = json.dumps({"base_tree": base_tree, "tree": tree_items}).encode()
    req = urllib.request.Request(f"{API}/git/trees", data=tree_data,
        headers={**GH_HEADERS, "Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=15) as r:
        new_tree = json.loads(r.read())["sha"]
    
    commit_data = json.dumps({"message": msg, "tree": new_tree, "parents": [commit_sha]}).encode()
    req = urllib.request.Request(f"{API}/git/commits", data=commit_data,
        headers={**GH_HEADERS, "Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=15) as r:
        new_commit = json.loads(r.read())["sha"]
    
    ref_data = json.dumps({"sha": new_commit}).encode()
    req = urllib.request.Request(ref_url, data=ref_data,
        headers={**GH_HEADERS, "Content-Type": "application/json"}, method="PATCH")
    with urllib.request.urlopen(req, timeout=10):
        pass
    return new_commit[:7]


def call_claude(prompt, system="", max_tokens=3000):
    if not ANTHROPIC_KEY:
        return None
    payload = {"model": "claude-haiku-4-5-20251001", "max_tokens": max_tokens,
               "messages": [{"role": "user", "content": prompt}]}
    if system:
        payload["system"] = system
    data = json.dumps(payload).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=data,
        headers={"x-api-key": ANTHROPIC_KEY, "anthropic-version": "2023-06-01",
                 "Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())["content"][0]["text"]
    except Exception as e:
        print(f"    Claude error: {e}")
        return None


def generate_tw_report(sig):
    """Generate report for a TW stock signal."""
    code = sig.get("code", "")
    name = sig.get("name", "")
    today = datetime.now(TW_TZ).strftime("%Y年%m月%d日")
    
    inst = sig.get("institutional", {})
    yahoo = sig.get("yahoo", {})
    pl = sig.get("price_levels", {})
    
    context = f"""台股個股: {code} {name}
產業: {sig.get('industry', '?')} / 板塊: {sig.get('sector', '?')}
市場: {sig.get('market', '上市')}

價格數據:
  現價: ${sig.get('price', '?')} ({sig.get('change_pct', '?')}%)
  成交量: {sig.get('volume', '?')}
  外資持股: {sig.get('foreign_pct', '?')}%

訊號: {sig.get('action', '?')} (score: {sig.get('score', '?')})
買入理由: {', '.join(sig.get('reasons', []))}
風險: {', '.join(sig.get('risk_notes', []))}

估值:
  PE: {sig.get('pe', '?')}
  PB: {sig.get('pb', '?')}
  PEG: {sig.get('peg', '?')}
  殖利率: {sig.get('div_yield', '?')}%

基本面:
  營收YoY: {sig.get('revenue', {}).get('yoy', '?') if isinstance(sig.get('revenue'), dict) else sig.get('revenue', '?')}
  EPS: {sig.get('eps', '?')}
  毛利率: {sig.get('gm', '?')}%
  毛利率變化: {sig.get('gm_chg', '?')}
  營業利益率: {sig.get('oi_margin', '?')}%
  淨利率: {sig.get('ni_margin', '?')}%
  ROE效率: {sig.get('roe_efficiency', '?')}

法人動態:
  籌碼: {sig.get('chip', '?')}
  法人趨勢: {sig.get('inst_trend', '?')}
  外資淨買: {inst.get('foreign_net', '?') if inst else '?'}
  投信淨買: {inst.get('trust_net', '?') if inst else '?'}

技術面:
  均線: {sig.get('ma_status', '?')}

價位參考:
  進場: {pl.get('entry', '?') if pl else '?'}
  停損: {pl.get('stop', '?') if pl else '?'}
  目標T1: {pl.get('t1', '?') if pl else '?'}
  目標T2: {pl.get('t2', '?') if pl else '?'}"""

    system = f"""你是一位專業的台股分析師，為台灣投資者撰寫深度個股分析報告。
現在日期是 {today}。
風格：數據驅動、具體價位、誠實風險評估。
用繁體中文，回覆純 JSON。"""

    prompt = f"""{context}

請用以下 JSON 格式回覆：
{{
  "title": "一句話標題",
  "rating": "強力買進 / 波段做多 / 觀望 / 減碼",
  "thesis": "2-3段投資論點",
  "catalysts": [{{"event": "事件", "date": "時間", "impact": "影響"}}],
  "entry_plan": {{
    "entry_price": "具體價位如 $81.0~82.0",
    "stop_loss": "具體價位如 $75.0",
    "target_1": "具體價位",
    "target_2": "樂觀目標",
    "rr_ratio": "如 1:2.5",
    "position_size": "如 5%"
  }},
  "chip_analysis": "法人籌碼面分析",
  "risks": ["風險1", "風險2", "風險3"],
  "conclusion": "總結"
}}

只回覆 JSON。"""

    response = call_claude(prompt, system, max_tokens=2500)
    if not response:
        return None
    try:
        json_match = re.search(r'\{[\s\S]*\}', response)
        if json_match:
            report = json.loads(json_match.group())
            report["code"] = code
            report["name"] = name
            report["generated_at"] = datetime.now(TW_TZ).strftime("%Y-%m-%dT%H:%M:%S+08:00")
            return report
    except:
        pass
    return None


def generate_tw_report_html(report, sig):
    code = report["code"]
    name = report["name"]
    entry = report.get("entry_plan", {})
    catalysts = report.get("catalysts", [])
    risks = report.get("risks", [])
    now = datetime.now(TW_TZ)
    pl = sig.get("price_levels", {})
    
    rating = report.get("rating", "觀望")
    rc = {"強力買進": "#16a34a", "波段做多": "#2563eb", "觀望": "#f59e0b", "減碼": "#dc2626"}.get(rating, "#64748b")
    
    def v(val, s="", p=""):
        if val is None or val == "" or val == "?":
            return "—"
        return f"{p}{val}{s}"

    html = f"""<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">
<link rel="canonical" href="https://stockiq.tw/tw/reports/{code}.html">
<title>{code} {name} 深度分析 — StockIQ 台股</title>
<meta name="description" content="{report.get('title','')} — StockIQ AI 台股深度分析">
<style>
*{{margin:0;padding:0;box-sizing:border-box}}
body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#f8fafc;color:#1e293b;line-height:1.7}}
.c{{max-width:800px;margin:0 auto;padding:16px}}
.hd{{background:linear-gradient(135deg,#0f172a,#312e81);color:white;padding:28px 24px;border-radius:16px;margin-bottom:16px}}
.hd h1{{font-size:22px;font-weight:900;margin-bottom:6px}}
.badge{{display:inline-block;padding:4px 14px;border-radius:20px;font-size:13px;font-weight:700;background:{rc};color:white;margin:8px 0}}
.card{{background:white;border-radius:12px;padding:18px;margin-bottom:12px;border:1px solid #e2e8f0}}
.card h2{{font-size:15px;font-weight:800;margin-bottom:10px}}
.card p{{font-size:13px;color:#475569;margin-bottom:6px}}
.metrics{{display:grid;grid-template-columns:repeat(auto-fill,minmax(100px,1fr));gap:8px;margin:10px 0}}
.m{{background:#f8fafc;border-radius:8px;padding:8px;text-align:center;border:1px solid #e2e8f0}}
.m-v{{font-size:16px;font-weight:900;color:#1e293b}}
.m-l{{font-size:9px;color:#64748b;margin-top:2px}}
.cat{{padding:8px 12px;background:#f0f9ff;border-left:3px solid #3b82f6;border-radius:0 8px 8px 0;margin-bottom:6px}}
.cat .dt{{font-size:11px;color:#2563eb;font-weight:700}}
.cat .ev{{font-size:12px;font-weight:600;color:#1e293b}}
.cat .im{{font-size:11px;color:#475569;margin-top:2px}}
.eg{{display:grid;grid-template-columns:1fr 1fr;gap:8px}}
.ei{{background:#f8fafc;border-radius:8px;padding:10px;border:1px solid #e2e8f0}}
.el{{font-size:9px;color:#64748b;text-transform:uppercase;font-weight:700}}
.ev2{{font-size:15px;font-weight:800;margin-top:2px}}
.ri{{padding:6px 10px;background:#fef2f2;border-radius:6px;margin-bottom:4px;font-size:11px;color:#991b1b}}
.con{{background:linear-gradient(135deg,#f0fdf4,#dcfce7);border:1px solid #bbf7d0;border-radius:12px;padding:16px}}
.con p{{font-size:13px;color:#166534}}
</style>
</head>
<body>
<div class="c">
<div style="background:linear-gradient(90deg,#f59e0b,#d97706);text-align:center;padding:8px 16px;border-radius:8px;margin-bottom:12px">
    <a href="https://buymeacoffee.com/SmartLifeCalendar" target="_blank" style="color:white;text-decoration:none;font-weight:600;font-size:13px">☕ Support StockIQ — <span style="text-decoration:underline">Buy Me a Coffee</span> · 請我喝杯咖啡</a>
</div>
<div style="display:flex;justify-content:space-between;margin-bottom:12px">
    <a href="/tw/" style="color:#4f46e5;text-decoration:none;font-size:13px">← 返回台股總覽</a>
    <a href="/tw/reports/" style="color:#4f46e5;text-decoration:none;font-size:13px">所有報告</a>
</div>

<div class="hd">
    <div style="font-size:11px;color:#94a3b8">📅 {now.strftime('%Y/%m/%d %H:%M')} · AI 深度分析 · 每週六自動更新</div>
    <h1>{code} {name} — {report.get('title', '')}</h1>
    <div style="font-size:12px;color:#94a3b8">{sig.get('sector', '')} · {sig.get('industry', '')}</div>
    <div class="badge">{rating}</div>
</div>

<div class="card">
    <h2>📊 關鍵指標</h2>
    <div class="metrics">
        <div class="m"><div class="m-v" style="color:#2563eb">${v(sig.get('price'))}</div><div class="m-l">現價</div></div>
        <div class="m"><div class="m-v">{v(sig.get('pe'))}</div><div class="m-l">本益比</div></div>
        <div class="m"><div class="m-v">{v(sig.get('pb'))}</div><div class="m-l">股價淨值比</div></div>
        <div class="m"><div class="m-v">{v(sig.get('peg'))}</div><div class="m-l">PEG</div></div>
        <div class="m"><div class="m-v">{v(sig.get('div_yield'), '%')}</div><div class="m-l">殖利率</div></div>
        <div class="m"><div class="m-v">{v(sig.get('gm'), '%')}</div><div class="m-l">毛利率</div></div>
        <div class="m"><div class="m-v">{v(sig.get('oi_margin'), '%')}</div><div class="m-l">營益率</div></div>
        <div class="m"><div class="m-v">{v(sig.get('eps'))}</div><div class="m-l">EPS</div></div>
        <div class="m"><div class="m-v">{v(sig.get('foreign_pct'), '%')}</div><div class="m-l">外資持股</div></div>
        <div class="m"><div class="m-v">{v(sig.get('score'))}/10</div><div class="m-l">訊號分數</div></div>
    </div>
</div>

<div class="card" style="background:linear-gradient(135deg,#eff6ff,#dbeafe);border-color:#93c5fd">
    <h2>🎯 價位總覽</h2>
    <div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;justify-content:center">
        <div style="background:#dc2626;color:white;border-radius:8px;padding:6px 12px;text-align:center;min-width:70px">
            <div style="font-size:9px;opacity:0.8">停損</div>
            <div style="font-size:14px;font-weight:900">{v(pl.get('stop_loss') if pl else None, '', '$')}</div>
        </div>
        <div style="color:#94a3b8">→</div>
        <div style="background:#f59e0b;color:white;border-radius:8px;padding:6px 12px;text-align:center;min-width:70px">
            <div style="font-size:9px;opacity:0.8">進場</div>
            <div style="font-size:14px;font-weight:900">{v(pl.get('entry') if pl else None, '', '$')}</div>
        </div>
        <div style="color:#94a3b8">→</div>
        <div style="background:#2563eb;color:white;border-radius:8px;padding:6px 12px;text-align:center;min-width:70px">
            <div style="font-size:9px;opacity:0.8">現價</div>
            <div style="font-size:14px;font-weight:900">${v(sig.get('price'))}</div>
        </div>
        <div style="color:#94a3b8">→</div>
        <div style="background:#16a34a;color:white;border-radius:8px;padding:6px 12px;text-align:center;min-width:70px">
            <div style="font-size:9px;opacity:0.8">T1</div>
            <div style="font-size:14px;font-weight:900">{v(pl.get('target1') if pl else None, '', '$')}</div>
        </div>
        <div style="color:#94a3b8">→</div>
        <div style="background:#7c3aed;color:white;border-radius:8px;padding:6px 12px;text-align:center;min-width:70px">
            <div style="font-size:9px;opacity:0.8">T2</div>
            <div style="font-size:14px;font-weight:900">{v(pl.get('target2') if pl else None, '', '$')}</div>
        </div>
    </div>
</div>

<div class="card">
    <h2>💡 投資論點</h2>
    <p>{report.get('thesis', '').replace(chr(10), '<br>')}</p>
</div>

<div class="card">
    <h2>⚡ 催化劑</h2>
    {''.join(f'<div class="cat"><div class="dt">{c.get("date","")}</div><div class="ev">{c.get("event","")}</div><div class="im">{c.get("impact","")}</div></div>' for c in catalysts)}
</div>

<div class="card">
    <h2>🎯 進場計畫</h2>
    <div class="eg">
        <div class="ei"><div class="el">進場價</div><div class="ev2" style="color:#16a34a">{entry.get('entry_price','—')}</div></div>
        <div class="ei"><div class="el">停損</div><div class="ev2" style="color:#dc2626">{entry.get('stop_loss','—')}</div></div>
        <div class="ei"><div class="el">目標T1</div><div class="ev2" style="color:#2563eb">{entry.get('target_1','—')}</div></div>
        <div class="ei"><div class="el">樂觀T2</div><div class="ev2" style="color:#7c3aed">{entry.get('target_2','—')}</div></div>
    </div>
    <div style="display:flex;gap:8px;margin-top:8px">
        <div style="background:#f0fdf4;border-radius:8px;padding:6px 12px;flex:1;text-align:center">
            <div style="font-size:9px;color:#64748b">報酬風險比</div>
            <div style="font-size:16px;font-weight:900;color:#16a34a">{entry.get('rr_ratio','—')}</div>
        </div>
        <div style="background:#f8fafc;border-radius:8px;padding:6px 12px;flex:1;text-align:center">
            <div style="font-size:9px;color:#64748b">建議倉位</div>
            <div style="font-size:16px;font-weight:900">{entry.get('position_size','—')}</div>
        </div>
    </div>
</div>

<div class="card">
    <h2>🏦 法人籌碼分析</h2>
    <p>{report.get('chip_analysis', '')}</p>
</div>

<div class="card">
    <h2>⚠️ 風險</h2>
    {''.join(f'<div class="ri">• {r}</div>' for r in risks)}
</div>

<div class="con">
    <h2 style="font-size:14px;font-weight:800;color:#166534;margin-bottom:6px">📝 結論</h2>
    <p>{report.get('conclusion', '')}</p>
</div>

<div style="background:#fffbeb;border:1px solid #fde68a;border-radius:8px;padding:10px;font-size:10px;color:#92400e;margin-top:12px">
    ⚠️ 本報告由 AI 自動生成，僅供參考，不構成投資建議。數據來源：TWSE、Yahoo Finance。<br><a href="https://buymeacoffee.com/SmartLifeCalendar" target="_blank" style="color:#f59e0b;text-decoration:none;font-weight:700">☕ 覺得有用？請我喝杯咖啡</a>
</div>
<div style="text-align:center;margin:16px 0">
    <a href="https://buymeacoffee.com/SmartLifeCalendar" target="_blank" style="display:inline-block;background:linear-gradient(135deg,#f59e0b,#d97706);color:white;padding:14px 40px;border-radius:24px;font-size:15px;font-weight:700;text-decoration:none;box-shadow:0 4px 12px rgba(245,158,11,0.4)">☕ 覺得有用？請我喝杯咖啡 · Buy Me a Coffee</a>
</div>
<div style="text-align:center;padding:20px;font-size:11px;color:#94a3b8">
    © 2026 StockIQ.tw · <a href="/tw/" style="color:#4f46e5;text-decoration:none">返回台股</a> · <a href="mailto:smartlifecalendar@gmail.com" style="color:#4f46e5;text-decoration:none">📧 聯絡</a>
</div>
</div></body></html>"""
    return html


def generate_tw_index(reports_meta):
    now = datetime.now(TW_TZ)
    date_str = now.strftime('%Y-%m-%d')
    
    by_date = defaultdict(list)
    for r in reports_meta:
        by_date[r.get("generated_date", date_str)].append(r)
    
    sections = ""
    for date in sorted(by_date.keys(), reverse=True):
        reports = sorted(by_date[date], key=lambda x: x.get("score", 0), reverse=True)
        sections += f'<div style="margin-bottom:20px"><div style="font-size:14px;font-weight:800;margin-bottom:8px">📅 {date} <span style="font-size:11px;color:#64748b;background:#f1f5f9;padding:2px 8px;border-radius:10px">{len(reports)}份</span></div>'
        for r in reports:
            rc = {"強力買進":"#16a34a","波段做多":"#2563eb","觀望":"#f59e0b","減碼":"#dc2626"}.get(r.get("rating",""),"#64748b")
            sections += f'''<a href="/tw/reports/{r["code"]}.html" style="text-decoration:none;color:inherit;display:block;margin-bottom:6px">
<div style="background:white;border-radius:10px;padding:12px 14px;border:1px solid #e2e8f0;display:flex;justify-content:space-between;align-items:center;transition:transform 0.15s" onmouseover="this.style.transform='translateY(-2px)'" onmouseout="this.style.transform=''">
<div><strong>{r["code"]} {r["name"]}</strong> <span style="background:{rc};color:white;font-size:10px;font-weight:700;padding:2px 8px;border-radius:10px;margin-left:4px">{r.get("rating","")}</span>
<div style="font-size:12px;color:#374151;margin-top:2px">{r.get("title","")}</div>
<div style="font-size:10px;color:#94a3b8">{r.get("industry","")} · Score {r.get("score",0)}</div>
</div></div></a>'''
        sections += "</div>"
    
    return f'''<!DOCTYPE html><html lang="zh-TW"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>AI 台股深度分析 — StockIQ</title>
<style>*{{margin:0;padding:0;box-sizing:border-box}}body{{font-family:-apple-system,sans-serif;background:#f8fafc;color:#1e293b}}</style></head><body>
<div style="max-width:800px;margin:0 auto;padding:16px">
<a href="/tw/" style="color:#4f46e5;text-decoration:none;font-size:13px">← 返回台股總覽</a>
<h1 style="font-size:20px;font-weight:900;margin:12px 0 4px">🔬 AI 台股深度分析</h1>
<p style="font-size:12px;color:#64748b">每週六自動生成 · 共 {len(reports_meta)} 份報告 · 按日期排列</p>
<div style="margin-top:16px">{sections}</div>
<div style="text-align:center;padding:20px;font-size:11px;color:#94a3b8">⚠️ AI 生成僅供參考<br>© 2026 StockIQ.tw</div>
</div></body></html>'''


def run():
    print("=" * 60)
    print(f"StockIQ TW Deep Report — {datetime.now(TW_TZ).strftime('%Y-%m-%d %H:%M')}")
    print("=" * 60)
    
    if not ANTHROPIC_KEY:
        print("❌ No API key"); return
    
    print("\n[1] Loading TW signals...")
    sig_data = gh_get_json_raw("tw/data/tw_signals.json")
    if not sig_data:
        print("❌ Failed to load signals"); return
    
    signals = sig_data.get("signals", [])
    buy_signals = [s for s in signals if s.get("action") in ("BUY", "SCALE_IN")]
    buy_signals.sort(key=lambda s: s.get("score", 0), reverse=True)
    
    # Top 10 by score (balance coverage + time/cost)
    buy_signals = buy_signals[:8]
    print(f"  Total: {len(signals)}, BUY: {len(buy_signals)} (top 8)")
    
    print("\n[2] Generating reports...")
    reports = []
    files = {}
    meta = []
    date_str = datetime.now(TW_TZ).strftime("%Y-%m-%d")
    
    for i, sig in enumerate(buy_signals):
        code = sig.get("code", "")
        name = sig.get("name", "")
        print(f"  [{i+1}/{len(buy_signals)}] {code} {name}...", end=" ", flush=True)
        
        report = generate_tw_report(sig)
        if report:
            reports.append(report)
            html = generate_tw_report_html(report, sig)
            files[f"tw/reports/{code}.html"] = html
            files[f"tw/reports/{code}-{date_str}.html"] = html
            meta.append({
                "code": code, "name": name,
                "title": report.get("title", ""),
                "rating": report.get("rating", ""),
                "score": sig.get("score", 0),
                "industry": sig.get("industry", ""),
                "generated_date": date_str,
            })
            print(f"✅ {report.get('rating', '?')}")
        else:
            print("❌")
        time.sleep(1.5)
    
    print(f"\n  Generated {len(reports)} reports")
    if not reports:
        return
    
    print("\n[3] Building index...")
    files["tw/reports/index.html"] = generate_tw_index(meta)
    files["tw/data/stock_reports.json"] = json.dumps({
        "generated_at": datetime.now(TW_TZ).strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "total": len(reports), "reports": reports, "meta": meta,
    }, ensure_ascii=False, default=str)
    
    print(f"\n[4] Pushing {len(files)} files...")
    try:
        sha = gh_batch_push(files, f"TW deep reports: {len(reports)} stocks")
        print(f"  ✅ Commit: {sha}")
    except Exception as e:
        print(f"  ❌ Push failed: {e}")
    
    print(f"\n✅ Done — {len(reports)} reports at stockiq.tw/tw/reports/")
    update_research_index_tw(len(reports))
    # Gate 1: Interlock verification
    try:
        from interlock import verify_url
        verify_url('https://stockiq.tw/tw/reports/index.html', '台股深度報告')
    except Exception:
        pass


def update_research_index_tw(count):
    import requests, base64, re
    import requests, base64, re
    """Update TW deep count in research/index.html."""
    import base64, re
    api_url = f"https://api.github.com/repos/{REPO}/contents/research/index.html"
    r = requests.get(api_url, headers=GH_HEADERS, params={'ref': BRANCH})
    if r.status_code != 200:
        return
    data = r.json()
    sha = data['sha']
    html = base64.b64decode(data['content']).decode('utf-8')
    
    old = re.search(r'>(\d+)</div>.*?台股深度', html, re.DOTALL)
    if old and int(old.group(1)) != count:
        html = html.replace(f'>{old.group(1)}</div>', f'>{count}</div>', 1)
        encoded = base64.b64encode(html.encode('utf-8')).decode('utf-8')
        payload = {'message': f'Research: TW deep count → {count}', 'content': encoded, 'branch': BRANCH, 'sha': sha}
        r = requests.put(api_url, headers=GH_HEADERS, json=payload)
        if r.status_code in (200, 201):
            print(f"✅ Research index: TW deep = {count}")


if __name__ == "__main__":
    run()
