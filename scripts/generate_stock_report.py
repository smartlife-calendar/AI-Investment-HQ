#!/usr/bin/env python3
"""
StockIQ Deep Stock Report Generator v1
Uses Claude Haiku to generate in-depth stock analysis reports
similar to professional analyst notes.

For each BUY/SCALE_IN stock:
- Investment thesis with narrative
- Catalyst timeline
- Entry plan with R/R ratio
- Peer comparison
- Risk factors
- Moat analysis

Output: data/stock_reports.json + individual HTML reports in reports/
Runs: Weekly (Saturday) after signals + alpha + earnings data

Cost: ~$0.02/stock with Haiku → ~$1/week for 50 stocks
"""
import os, sys, json, base64, urllib.request, time, math, re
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

# ═══════════════════════════════════════════
# GitHub helpers
# ═══════════════════════════════════════════

def gh_get_json(path, branch="gh-pages"):
    url = f"{API}/contents/{path}?ref={branch}"
    req = urllib.request.Request(url, headers=GH_HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            resp = json.loads(r.read())
            return json.loads(base64.b64decode(resp["content"]).decode("utf-8"))
    except Exception as e:
        print(f"  ⚠️ Failed to get {path}: {e}")
        return None


def gh_batch_push(files, msg, branch="gh-pages"):
    """Push multiple files in a single commit using Git Trees API."""
    # Get current commit SHA
    ref_url = f"{API}/git/refs/heads/{branch}"
    req = urllib.request.Request(ref_url, headers=GH_HEADERS)
    with urllib.request.urlopen(req, timeout=10) as r:
        commit_sha = json.loads(r.read())["object"]["sha"]

    # Get base tree
    commit_url = f"{API}/git/commits/{commit_sha}"
    req = urllib.request.Request(commit_url, headers=GH_HEADERS)
    with urllib.request.urlopen(req, timeout=10) as r:
        base_tree = json.loads(r.read())["tree"]["sha"]

    # Create blobs for each file
    tree_items = []
    for path, content in files.items():
        blob_data = json.dumps({"content": content, "encoding": "utf-8"}).encode()
        req = urllib.request.Request(
            f"{API}/git/blobs",
            data=blob_data,
            headers={**GH_HEADERS, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            blob_sha = json.loads(r.read())["sha"]
        tree_items.append({"path": path, "mode": "100644", "type": "blob", "sha": blob_sha})

    # Create tree
    tree_data = json.dumps({"base_tree": base_tree, "tree": tree_items}).encode()
    req = urllib.request.Request(
        f"{API}/git/trees",
        data=tree_data,
        headers={**GH_HEADERS, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        new_tree = json.loads(r.read())["sha"]

    # Create commit
    commit_data = json.dumps({
        "message": msg,
        "tree": new_tree,
        "parents": [commit_sha],
    }).encode()
    req = urllib.request.Request(
        f"{API}/git/commits",
        data=commit_data,
        headers={**GH_HEADERS, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        new_commit = json.loads(r.read())["sha"]

    # Update ref
    ref_data = json.dumps({"sha": new_commit}).encode()
    req = urllib.request.Request(
        ref_url,
        data=ref_data,
        headers={**GH_HEADERS, "Content-Type": "application/json"},
        method="PATCH",
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        pass

    return new_commit[:7]


# ═══════════════════════════════════════════
# Claude API
# ═══════════════════════════════════════════

def call_claude(prompt, system="", max_tokens=4000):
    """Call Claude Haiku for stock analysis."""
    if not ANTHROPIC_KEY:
        return None

    messages = [{"role": "user", "content": prompt}]
    payload = {
        "model": "claude-haiku-4-5-20251001",
        "max_tokens": max_tokens,
        "messages": messages,
    }
    if system:
        payload["system"] = system

    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=data,
        headers={
            "x-api-key": ANTHROPIC_KEY,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            resp = json.loads(r.read())
            return resp["content"][0]["text"]
    except Exception as e:
        print(f"    Claude error: {e}")
        return None


# ═══════════════════════════════════════════
# Data Collection
# ═══════════════════════════════════════════

def collect_stock_data(ticker, signals, alpha, earnings, news, moat, accumulation):
    """Collect all available data for a single stock."""
    data = {"ticker": ticker}

    # Signal data (PRIMARY source — has prices, fundamentals, classification)
    sig = next((s for s in signals if (s.get("ticker") or s.get("symbol")) == ticker), None)
    if sig:
        fund = sig.get("fundamentals", {})
        data["signal"] = {
            "action": sig.get("action", ""),
            "score": sig.get("score", 0),
            "buy_score": sig.get("buy_score", 0),
            "sell_score": sig.get("sell_score", 0),
            "reasons": sig.get("reasons", []),
            "risk_notes": sig.get("risk_notes", []),
            "stop_loss": sig.get("stop_loss"),
            "target": sig.get("target_price"),
            "entry": sig.get("entry_price"),
            "price": sig.get("price"),
            "t1_price": sig.get("t1_price"),
            "t2_price": sig.get("t2_price"),
            "analyst_target": sig.get("analyst_target"),
            "fair_value": sig.get("fair_value"),
            "sector": sig.get("sector", ""),
            "industry": fund.get("industry", sig.get("industry", "")),
            "classification": sig.get("classification", ""),
            "narrative": sig.get("narrative", ""),
            "pe_signal": sig.get("pe_signal", ""),
            "size": sig.get("size", ""),
        }
        # Fundamentals from signal
        data["fundamentals"] = {
            "beta": fund.get("beta"),
            "op_margin": fund.get("op_margin"),
            "fcf_b": fund.get("fcf_b"),
            "de_ratio": fund.get("debt_equity"),
            "inst_pct": fund.get("inst_pct"),
            "short_pct": fund.get("short_pct"),
            "insider_pct": fund.get("insider_pct"),
            "div_yield": fund.get("div_yield"),
        }
        # Options from signal
        opts = sig.get("options", {})
        if opts:
            data["options"] = {
                "pc_ratio_vol": opts.get("pc_ratio_vol"),
                "pc_ratio_oi": opts.get("pc_ratio_oi"),
                "iv_skew": opts.get("iv_skew"),
                "max_pain": opts.get("max_pain"),
                "expiry": opts.get("expiry"),
                "dte": opts.get("dte"),
            }

    # Alpha data (may be empty, fallback)
    alpha_stock = alpha.get(ticker, {})
    if alpha_stock:
        data["alpha"] = {
            "fwd_pe": alpha_stock.get("fwd_pe"),
            "peg": alpha_stock.get("peg"),
            "growth": alpha_stock.get("growth"),
            "roe": alpha_stock.get("roe"),
            "rev_growth": alpha_stock.get("rev_growth"),
            "analyst_rec": alpha_stock.get("rec"),
            "analyst_count": alpha_stock.get("n_analysts"),
        }

    # Earnings data
    earn_stock = earnings.get(ticker, {})
    if earn_stock:
        data["earnings"] = {
            "roe": earn_stock.get("roe"),
            "pb": earn_stock.get("pb"),
            "eps": earn_stock.get("eps"),
            "revenue": earn_stock.get("revenue"),
            "gross_margin": earn_stock.get("gross_margin"),
            "mcap": earn_stock.get("mcap"),
            "industry": earn_stock.get("industry", ""),
            "next_earnings": earn_stock.get("next_earnings"),
            "fwd_pe": earn_stock.get("fwd_pe"),
            "peg": earn_stock.get("peg"),
            "growth": earn_stock.get("growth"),
        }

    # News
    news_stock = news.get(ticker, {})
    if news_stock:
        articles = news_stock.get("articles", [])[:5]
        data["news"] = [{"title": a.get("title", ""), "date": a.get("date", "")} for a in articles]

    # Moat
    moat_stock = moat.get(ticker, {})
    if moat_stock:
        data["moat"] = {
            "classification": moat_stock.get("classification", ""),
            "score": moat_stock.get("score", 0),
            "factors": moat_stock.get("factors", []),
        }

    # Accumulation
    acc_stock = next((s for s in accumulation if s.get("symbol") == ticker), None)
    if acc_stock:
        data["accumulation"] = {
            "score": acc_stock.get("score", 0),
            "phase": acc_stock.get("phase", 0),
            "consecutive_days": acc_stock.get("consecutive_days", 0),
        }

    # Peer stocks (same sector)
    if sig:
        sector = sig.get("sector", "")
        peers = [s.get("ticker") or s.get("symbol") for s in signals if s.get("sector") == sector and s.get("ticker") or s.get("symbol") != ticker][:8]
        data["peers"] = peers

    return data


# ═══════════════════════════════════════════
# Report Generation
# ═══════════════════════════════════════════

def generate_report(stock_data):
    """Generate deep analysis report using Claude."""
    ticker = stock_data["ticker"]
    sig = stock_data.get("signal", {})
    alpha = stock_data.get("alpha", {})
    earn = stock_data.get("earnings", {})
    moat_info = stock_data.get("moat", {})
    acc = stock_data.get("accumulation", {})
    news_items = stock_data.get("news", [])
    peers = stock_data.get("peers", [])

    # Build context for Claude
    fund = stock_data.get("fundamentals", {})
    opts = stock_data.get("options", {})
    
    context_parts = [f"Stock: {ticker}"]
    context_parts.append(f"Sector: {sig.get('sector', '?')}, Industry: {sig.get('industry', '?')}")
    context_parts.append(f"Signal: {sig.get('action', '?')} (score: {sig.get('score', '?')})")
    context_parts.append(f"Classification: {sig.get('classification', '?')}, Narrative: {sig.get('narrative', '?')}")
    context_parts.append(f"PE Signal: {sig.get('pe_signal', '?')}")
    context_parts.append(f"Buy reasons: {', '.join(sig.get('reasons', []))}")
    context_parts.append(f"Risk notes: {', '.join(sig.get('risk_notes', []))}")
    
    context_parts.append(f"\nPrice Data:")
    context_parts.append(f"  Current Price: ${sig.get('price', '?')}")
    context_parts.append(f"  Entry Price: ${sig.get('entry', '?')}")
    context_parts.append(f"  Stop Loss: ${sig.get('stop_loss', '?')}")
    context_parts.append(f"  Target T1: ${sig.get('t1_price', '?')}")
    context_parts.append(f"  Target T2: ${sig.get('t2_price', '?')}")
    context_parts.append(f"  Analyst Target: ${sig.get('analyst_target', '?')}")
    context_parts.append(f"  Fair Value: ${sig.get('fair_value', '?')}")
    context_parts.append(f"  Position Size: {sig.get('size', '?')}")
    
    context_parts.append(f"\nFundamentals:")
    context_parts.append(f"  Beta: {fund.get('beta', '?')}")
    context_parts.append(f"  Op Margin: {fund.get('op_margin', '?')}%")
    context_parts.append(f"  FCF: ${fund.get('fcf_b', '?')}B")
    context_parts.append(f"  D/E: {fund.get('de_ratio', '?')}%")
    context_parts.append(f"  Short%: {fund.get('short_pct', '?')}%")
    context_parts.append(f"  Inst%: {fund.get('inst_pct', '?')}%")
    
    if opts:
        context_parts.append(f"\nOptions:")
        context_parts.append(f"  P/C Ratio (Vol): {opts.get('pc_ratio_vol', '?')}")
        context_parts.append(f"  P/C Ratio (OI): {opts.get('pc_ratio_oi', '?')}")
        context_parts.append(f"  IV Skew: {opts.get('iv_skew', '?')}")
        context_parts.append(f"  Max Pain: ${opts.get('max_pain', '?')}")
        context_parts.append(f"  Expiry: {opts.get('expiry', '?')} ({opts.get('dte', '?')} DTE)")

    if alpha:
        context_parts.append(f"\nAlpha Framework:")
        context_parts.append(f"  Forward PE: {alpha.get('fwd_pe', '?')}")
        context_parts.append(f"  PEG: {alpha.get('peg', '?')}")
        context_parts.append(f"  Growth: {alpha.get('growth', '?')}%")
        context_parts.append(f"  ROE: {alpha.get('roe', '?')}%")
        context_parts.append(f"  Rev Growth: {alpha.get('rev_growth', '?')}%")

    if earn:
        context_parts.append(f"\nEarnings:")
        context_parts.append(f"  EPS: ${earn.get('eps', '?')}")
        context_parts.append(f"  Revenue: ${earn.get('revenue', '?')}B")
        context_parts.append(f"  Gross Margin: {earn.get('gross_margin', '?')}%")
        context_parts.append(f"  Market Cap: ${earn.get('mcap', '?')}B")
        context_parts.append(f"  Next Earnings: {earn.get('next_earnings', '?')}")

    if moat_info:
        context_parts.append(f"\nMoat: {moat_info.get('classification', '?')} (score: {moat_info.get('score', 0)})")
        if moat_info.get("factors"):
            context_parts.append(f"  Factors: {', '.join(moat_info['factors'][:5])}")

    if acc:
        context_parts.append(f"\nAccumulation: score={acc.get('score', 0)}/10, phase={acc.get('phase', 0)}, streak={acc.get('consecutive_days', 0)} days")

    if news_items:
        context_parts.append(f"\nRecent News:")
        for n in news_items[:3]:
            context_parts.append(f"  - {n['title']} ({n.get('date', '')[:10]})")

    if peers:
        context_parts.append(f"\nSector Peers: {', '.join(peers)}")

    context = "\n".join(context_parts)

    system_prompt = """你是一位專業的股票分析師，為台灣投資者撰寫深度個股分析報告。
現在日期是 {today}。所有催化劑日期必須在今天之後。
你的風格：
- 用繁體中文寫作
- 數據驅動，不空泛
- 清楚說明投資邏輯，包括為什麼現在是好時機
- 給出具體的進場計畫（進場價、停損、目標價、報酬風險比）
- 對比同板塊競爭者
- 誠實指出風險
- 用 JSON 格式回覆"""

    prompt = f"""根據以下數據，為 {ticker} 生成深度分析報告。

{context}

請用以下 JSON 格式回覆（所有文字用繁體中文）：
{{
  "ticker": "{ticker}",
  "title": "一句話標題（吸引人的分析觀點）",
  "rating": "強力買進 / 波段做多 / 觀望 / 減碼",
  "thesis": "2-3段投資論點（為什麼看好/看空，公司在做什麼，成長動力是什麼）",
  "catalysts": [
    {{"event": "事件名稱", "date": "預計日期或時間段", "impact": "對股價的影響分析"}}
  ],
  "entry_plan": {{
    "entry_price": "具體美元價位，例如 $262~264（必須是數字，不要用百分比）",
    "stop_loss": "具體美元停損價位，例如 $246（必須是數字）",
    "target_1": "具體第一目標價，例如 $300（必須是數字）",
    "target_2": "具體樂觀目標價，例如 $330（必須是數字）",
    "rr_ratio": "報酬風險比，例如 1:2.2",
    "position_size": "建議倉位比例，例如 5%"
  }},
  "peer_comparison": "與同板塊競爭者的比較分析（估值、成長性、催化劑差異）",
  "moat_analysis": "護城河分析（競爭優勢、市場地位、技術壁壘）",
  "risks": ["風險因素1", "風險因素2", "風險因素3"],
  "conclusion": "一段總結"
}}

重要：只回覆 JSON，不要加任何其他文字。"""

    from datetime import datetime as _dt
    _today = _dt.now(TW_TZ).strftime("%Y年%m月%d日")
    system_prompt = system_prompt.replace("{today}", _today)
    response = call_claude(prompt, system_prompt, max_tokens=3000)
    if not response:
        return None

    # Parse JSON from response
    try:
        # Try to extract JSON from response
        json_match = re.search(r'\{[\s\S]*\}', response)
        if json_match:
            report = json.loads(json_match.group())
            report["generated_at"] = datetime.now(TW_TZ).strftime("%Y-%m-%dT%H:%M:%S+08:00")
            return report
    except json.JSONDecodeError as e:
        print(f"    JSON parse error for {ticker}: {e}")
        # Try fixing common issues
        try:
            cleaned = response.strip()
            if cleaned.startswith("```"):
                cleaned = re.sub(r'^```json?\s*', '', cleaned)
                cleaned = re.sub(r'\s*```$', '', cleaned)
            report = json.loads(cleaned)
            return report
        except:
            pass

    return None


def generate_report_html(report, stock_data):
    """Generate HTML page for individual stock report."""
    ticker = report["ticker"]
    sig = stock_data.get("signal", {})
    alpha = stock_data.get("alpha", {})
    earn = stock_data.get("earnings", {})
    fund = stock_data.get("fundamentals", {})
    opts = stock_data.get("options", {})
    entry = report.get("entry_plan", {})
    catalysts = report.get("catalysts", [])
    risks = report.get("risks", [])

    # Helper to display value or dash
    def v(val, suffix="", prefix=""):
        if val is None or val == "" or val == "?":
            return "—"
        return f"{prefix}{val}{suffix}"

    rating_colors = {
        "強力買進": "#16a34a",
        "波段做多": "#2563eb",
        "觀望": "#f59e0b",
        "減碼": "#dc2626",
    }
    rating = report.get("rating", "觀望")
    rc = rating_colors.get(rating, "#64748b")

    now = datetime.now(TW_TZ)

    html = f"""<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>{ticker} 深度分析 — StockIQ</title>
<meta name="description" content="{report.get('title','')} — StockIQ AI 深度個股分析">
<meta name="robots" content="index,follow">
<link rel="canonical" href="https://stockiq.tw/reports/{ticker.lower()}.html">
<style>
*{{margin:0;padding:0;box-sizing:border-box}}
body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#f8fafc;color:#1e293b;line-height:1.7}}
.container{{max-width:800px;margin:0 auto;padding:16px}}
.header{{background:linear-gradient(135deg,#0f172a,#1e3a5f);color:white;padding:32px 24px;border-radius:16px;margin-bottom:20px}}
.header h1{{font-size:24px;font-weight:900;margin-bottom:8px}}
.header .subtitle{{font-size:14px;color:#94a3b8}}
.badge{{display:inline-block;padding:4px 14px;border-radius:20px;font-size:13px;font-weight:700;background:{rc};color:white;margin:12px 0}}
.card{{background:white;border-radius:12px;padding:20px;margin-bottom:16px;border:1px solid #e2e8f0;box-shadow:0 1px 3px rgba(0,0,0,0.06)}}
.card h2{{font-size:16px;font-weight:800;margin-bottom:12px;color:#1e293b}}
.card h3{{font-size:14px;font-weight:700;margin:12px 0 6px;color:#374151}}
.card p{{font-size:13px;color:#475569;margin-bottom:8px}}
.metrics{{display:grid;grid-template-columns:repeat(auto-fill,minmax(120px,1fr));gap:10px;margin:12px 0}}
.metric{{background:#f8fafc;border-radius:8px;padding:10px;text-align:center;border:1px solid #e2e8f0}}
.metric-val{{font-size:18px;font-weight:900;color:#1e293b}}
.metric-label{{font-size:10px;color:#64748b;margin-top:2px}}
.catalyst{{padding:10px 14px;background:#f0f9ff;border-left:3px solid #3b82f6;border-radius:0 8px 8px 0;margin-bottom:8px}}
.catalyst .date{{font-size:11px;color:#2563eb;font-weight:700}}
.catalyst .event{{font-size:13px;font-weight:600;color:#1e293b}}
.catalyst .impact{{font-size:12px;color:#475569;margin-top:4px}}
.entry-grid{{display:grid;grid-template-columns:1fr 1fr;gap:10px}}
.entry-item{{background:#f8fafc;border-radius:8px;padding:12px;border:1px solid #e2e8f0}}
.entry-label{{font-size:10px;color:#64748b;text-transform:uppercase;font-weight:700}}
.entry-val{{font-size:16px;font-weight:800;margin-top:4px}}
.risk-item{{padding:8px 12px;background:#fef2f2;border-radius:8px;margin-bottom:6px;font-size:12px;color:#991b1b}}
.conclusion{{background:linear-gradient(135deg,#f0fdf4,#dcfce7);border:1px solid #bbf7d0;border-radius:12px;padding:20px}}
.conclusion p{{font-size:14px;color:#166534;font-weight:500}}
.nav{{display:flex;justify-content:space-between;align-items:center;margin-bottom:16px}}
.nav a{{color:#4f46e5;text-decoration:none;font-size:13px;font-weight:600}}
.footer{{text-align:center;padding:24px;font-size:11px;color:#94a3b8}}
.disclaimer{{background:#fffbeb;border:1px solid #fde68a;border-radius:8px;padding:12px;font-size:11px;color:#92400e;margin-top:16px}}
</style>
</head>
<body>
<div class="container">
<div style="background:linear-gradient(90deg,#f59e0b,#d97706);text-align:center;padding:8px 16px;border-radius:8px;margin-bottom:12px">
    <a href="https://buymeacoffee.com/SmartLifeCalendar" target="_blank" style="color:white;text-decoration:none;font-weight:600;font-size:13px">☕ Support StockIQ — <span style="text-decoration:underline">Buy Me a Coffee</span> · 請我喝杯咖啡</a>
</div>
<div class="nav">
    <a href="/">← 返回總覽</a>
    <a href="/reports/">所有報告</a>
</div>

<div class="header">
    <div style="font-size:12px;color:#94a3b8">📅 生成時間：{now.strftime('%Y/%m/%d %H:%M')} (台灣時間) · AI 深度分析 · 每週六自動更新</div>
    <h1>{ticker} — {report.get('title', '')}</h1>
    <div class="subtitle">{sig.get('sector', '')} · {sig.get('industry', '')}</div>
    <div class="badge">{rating}</div>
</div>

<div class="card">
    <h2>📊 關鍵指標</h2>
    <div class="metrics">
        <div class="metric"><div class="metric-val" style="color:#2563eb">${v(sig.get('price'))}</div><div class="metric-label">現價</div></div>
        <div class="metric"><div class="metric-val" style="color:#16a34a">${v(sig.get('analyst_target'))}</div><div class="metric-label">分析師目標</div></div>
        <div class="metric"><div class="metric-val" style="color:#7c3aed">${v(sig.get('fair_value'))}</div><div class="metric-label">合理價值</div></div>
        <div class="metric"><div class="metric-val">{v(earn.get('fwd_pe', alpha.get('fwd_pe')))}</div><div class="metric-label">Forward P/E</div></div>
        <div class="metric"><div class="metric-val">{v(earn.get('peg', alpha.get('peg')))}</div><div class="metric-label">PEG</div></div>
        <div class="metric"><div class="metric-val">{v(fund.get('op_margin'), '%')}</div><div class="metric-label">營業利益率</div></div>
        <div class="metric"><div class="metric-val">{v(earn.get('gross_margin'), '%')}</div><div class="metric-label">毛利率</div></div>
        <div class="metric"><div class="metric-val">{v(earn.get('roe', alpha.get('roe')), '%')}</div><div class="metric-label">ROE</div></div>
        <div class="metric"><div class="metric-val">{v(fund.get('beta'))}</div><div class="metric-label">Beta</div></div>
        <div class="metric"><div class="metric-val">{v(fund.get('short_pct'), '%')}</div><div class="metric-label">做空比例</div></div>
        <div class="metric"><div class="metric-val">{v(fund.get('fcf_b'), 'B', '$')}</div><div class="metric-label">自由現金流</div></div>
        <div class="metric"><div class="metric-val">{v(fund.get('de_ratio'), '%')}</div><div class="metric-label">負債比</div></div>
    </div>
</div>

<div class="card" style="background:linear-gradient(135deg,#eff6ff,#dbeafe);border-color:#93c5fd">
    <h2>🎯 價位總覽</h2>
    <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:center">
        <div style="background:#dc2626;color:white;border-radius:8px;padding:8px 14px;text-align:center;min-width:80px">
            <div style="font-size:10px;opacity:0.8">停損</div>
            <div style="font-size:16px;font-weight:900">${v(sig.get('stop_loss'))}</div>
        </div>
        <div style="font-size:18px;color:#94a3b8">→</div>
        <div style="background:#f59e0b;color:white;border-radius:8px;padding:8px 14px;text-align:center;min-width:80px">
            <div style="font-size:10px;opacity:0.8">進場</div>
            <div style="font-size:16px;font-weight:900">${v(sig.get('entry'))}</div>
        </div>
        <div style="font-size:18px;color:#94a3b8">→</div>
        <div style="background:#2563eb;color:white;border-radius:8px;padding:8px 14px;text-align:center;min-width:80px">
            <div style="font-size:10px;opacity:0.8">現價</div>
            <div style="font-size:16px;font-weight:900">${v(sig.get('price'))}</div>
        </div>
        <div style="font-size:18px;color:#94a3b8">→</div>
        <div style="background:#16a34a;color:white;border-radius:8px;padding:8px 14px;text-align:center;min-width:80px">
            <div style="font-size:10px;opacity:0.8">目標T1</div>
            <div style="font-size:16px;font-weight:900">${v(sig.get('t1_price'))}</div>
        </div>
        <div style="font-size:18px;color:#94a3b8">→</div>
        <div style="background:#7c3aed;color:white;border-radius:8px;padding:8px 14px;text-align:center;min-width:80px">
            <div style="font-size:10px;opacity:0.8">目標T2</div>
            <div style="font-size:16px;font-weight:900">${v(sig.get('t2_price'))}</div>
        </div>
    </div>
</div>

<div class="card">
    <h2>💡 投資論點</h2>
    <p>{report.get('thesis', '').replace(chr(10), '<br>')}</p>
</div>

<div class="card">
    <h2>⚡ 催化劑時間軸</h2>
    {''.join(f'<div class="catalyst"><div class="date">{c.get("date", "")}</div><div class="event">{c.get("event", "")}</div><div class="impact">{c.get("impact", "")}</div></div>' for c in catalysts)}
</div>

<div class="card">
    <h2>🎯 進場計畫</h2>
    <div class="entry-grid">
        <div class="entry-item"><div class="entry-label">進場價位</div><div class="entry-val" style="color:#16a34a">{entry.get('entry_price', '—')}</div></div>
        <div class="entry-item"><div class="entry-label">停損</div><div class="entry-val" style="color:#dc2626">{entry.get('stop_loss', '—')}</div></div>
        <div class="entry-item"><div class="entry-label">目標價 T1</div><div class="entry-val" style="color:#2563eb">{entry.get('target_1', '—')}</div></div>
        <div class="entry-item"><div class="entry-label">樂觀目標 T2</div><div class="entry-val" style="color:#7c3aed">{entry.get('target_2', '—')}</div></div>
    </div>
    <div style="margin-top:10px;display:flex;gap:12px">
        <div style="background:#f0fdf4;border-radius:8px;padding:8px 14px;flex:1;text-align:center">
            <div style="font-size:10px;color:#64748b">報酬風險比</div>
            <div style="font-size:18px;font-weight:900;color:#16a34a">{entry.get('rr_ratio', '—')}</div>
        </div>
        <div style="background:#f8fafc;border-radius:8px;padding:8px 14px;flex:1;text-align:center">
            <div style="font-size:10px;color:#64748b">建議倉位</div>
            <div style="font-size:18px;font-weight:900;color:#1e293b">{entry.get('position_size', '—')}</div>
        </div>
    </div>
</div>

<div class="card">
    <h2>🏰 護城河分析</h2>
    <p>{report.get('moat_analysis', '')}</p>
</div>

<div class="card">
    <h2>🔄 同業比較</h2>
    <p>{report.get('peer_comparison', '')}</p>
</div>

<div class="card">
    <h2>⚠️ 風險因素</h2>
    {''.join(f'<div class="risk-item">• {r}</div>' for r in risks)}
</div>

<div class="conclusion">
    <h2 style="font-size:15px;font-weight:800;color:#166534;margin-bottom:8px">📝 結論</h2>
    <p>{report.get('conclusion', '')}</p>
</div>

<div class="disclaimer">
    ⚠️ 本報告由 AI 自動生成，僅供參考，不構成投資建議。投資有風險，請自行評估。
    數據來源：Yahoo Finance、EDGAR。分析模型：Claude Haiku。
</div>

<div class="footer">
    <div style="text-align:center;margin:16px 0">
    <a href="https://buymeacoffee.com/SmartLifeCalendar" target="_blank" style="display:inline-block;background:linear-gradient(135deg,#f59e0b,#d97706);color:white;padding:14px 40px;border-radius:24px;font-size:15px;font-weight:700;text-decoration:none;box-shadow:0 4px 12px rgba(245,158,11,0.4)">☕ 覺得有用？請我喝杯咖啡 · Buy Me a Coffee</a>
    </div>
    <p>© 2026 StockIQ.tw — AI 美股多框架分析平台</p>
    <p style="margin-top:4px"><a href="/" style="color:#4f46e5;text-decoration:none">返回首頁</a> · <a href="mailto:smartlifecalendar@gmail.com" style="color:#4f46e5;text-decoration:none">📧 聯絡我們</a></p>
</div>
</div>
</body>
</html>"""

    return html


def generate_index_html(reports_meta):
    """Generate reports index page with date-organized layout."""
    now = datetime.now(TW_TZ)
    date_str = now.strftime('%Y-%m-%d')
    
    # Group reports by date
    from collections import defaultdict as _dd
    by_date = _dd(list)
    for r in reports_meta:
        d = r.get("generated_date", date_str)
        by_date[d].append(r)
    
    sections = ""
    for date in sorted(by_date.keys(), reverse=True):
        reports = sorted(by_date[date], key=lambda x: x.get("score", 0), reverse=True)
        sections += f'''<div style="margin-bottom:24px">
<div style="display:flex;align-items:center;gap:8px;margin-bottom:10px">
<div style="font-size:15px;font-weight:800;color:#1e293b">📅 {date}</div>
<span style="font-size:11px;color:#64748b;background:#f1f5f9;padding:2px 8px;border-radius:10px">{len(reports)} 份報告</span>
</div>'''
        for r in reports:
            rc = {"強力買進": "#16a34a", "波段做多": "#2563eb", "觀望": "#f59e0b", "減碼": "#dc2626"}.get(r.get("rating", ""), "#64748b")
            sections += f'''<a href="/reports/{r["ticker"].lower()}.html" style="text-decoration:none;color:inherit;display:block;margin-bottom:8px">
<div style="background:white;border-radius:12px;padding:14px 16px;border:1px solid #e2e8f0;transition:transform 0.2s;cursor:pointer;display:flex;justify-content:space-between;align-items:center" onmouseover="this.style.transform='translateY(-2px)';this.style.boxShadow='0 4px 12px rgba(0,0,0,0.08)'" onmouseout="this.style.transform=\'\';this.style.boxShadow=\'\'">
<div style="flex:1">
<div style="display:flex;align-items:center;gap:8px">
<strong style="font-size:15px">{r["ticker"]}</strong>
<span style="background:{rc};color:white;font-size:10px;font-weight:700;padding:2px 8px;border-radius:10px">{r.get("rating","")}</span>
<span style="font-size:11px;color:#94a3b8">{r.get("sector","")} · {r.get("industry","")}</span>
</div>
<div style="font-size:12px;color:#374151;margin-top:4px">{r.get("title","")}</div>
</div>
<div style="text-align:right;margin-left:12px">
<div style="font-size:14px;font-weight:800;color:#1e293b">Score {r.get("score",0)}</div>
</div>
</div></a>'''
        sections += "</div>"
    
    html = f'''<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>AI 深度個股分析 — StockIQ</title>
<meta name="description" content="AI 生成的深度個股分析報告，涵蓋投資論點、催化劑、進場計畫、護城河分析">
<link rel="canonical" href="https://stockiq.tw/reports/">
<style>*{{{{margin:0;padding:0;box-sizing:border-box}}}}body{{{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#f8fafc;color:#1e293b}}}}</style>
</head>
<body>
<div style="max-width:800px;margin:0 auto;padding:16px">
<a href="/" style="color:#4f46e5;text-decoration:none;font-size:13px">← 返回總覽</a>
<h1 style="font-size:22px;font-weight:900;margin:12px 0 4px">🔬 AI 深度個股分析</h1>
<p style="font-size:13px;color:#64748b;margin-bottom:4px">每週六自動生成 · 針對 BUY/SCALE_IN 訊號股票</p>
<p style="font-size:11px;color:#94a3b8;margin-bottom:16px">共 {len(reports_meta)} 份報告 · 按發布日期排列</p>
{sections}
<div style="text-align:center;padding:24px;font-size:11px;color:#94a3b8">
⚠️ AI 生成報告僅供參考，不構成投資建議<br><a href="https://buymeacoffee.com/SmartLifeCalendar" target="_blank" style="color:#f59e0b;text-decoration:none;font-weight:700"></div>
<div style="text-align:center;margin:12px 0">
<a href="https://buymeacoffee.com/SmartLifeCalendar" target="_blank" style="display:inline-block;background:linear-gradient(135deg,#f59e0b,#d97706);color:white;padding:12px 32px;border-radius:24px;font-size:15px;font-weight:700;text-decoration:none;box-shadow:0 4px 12px rgba(245,158,11,0.4)">☕ 覺得有用？請我喝杯咖啡</a>
</div>
<div style="font-size:10px;color:#94a3b8;text-align:center">© 2026 StockIQ.tw</div>
</div></body></html>'''
    return html


# ═══════════════════════════════════════════
# Main
# ═══════════════════════════════════════════

def update_research_index(count):
    import requests, base64, re
    """Update US deep count in research/index.html."""
    import base64, re
    api_url = f"https://api.github.com/repos/{REPO}/contents/research/index.html"
    r = requests.get(api_url, headers=GH_HEADERS, params={'ref': BRANCH})
    if r.status_code != 200:
        print(f"⚠️ Could not fetch research index: {r.status_code}")
        return
    data = r.json()
    sha = data['sha']
    html = base64.b64decode(data['content']).decode('utf-8')
    
    old = re.search(r'>(\d+)</div>.*?美股深度', html, re.DOTALL)
    if old and int(old.group(1)) != count:
        html = html.replace(f'>{old.group(1)}</div>', f'>{count}</div>', 1)
        encoded = base64.b64encode(html.encode('utf-8')).decode('utf-8')
        payload = {'message': f'Research: US deep count → {count}', 'content': encoded, 'branch': BRANCH, 'sha': sha}
        r = requests.put(api_url, headers=GH_HEADERS, json=payload)
        if r.status_code in (200, 201):
            print(f"✅ Research index: US deep = {count}")
        else:
            print(f"⚠️ Research index update failed: {r.status_code}")


def run():
    print("=" * 60)
    print(f"StockIQ Deep Stock Report — {datetime.now(TW_TZ).strftime('%Y-%m-%d %H:%M')}")
    print("=" * 60)

    if not ANTHROPIC_KEY:
        print("❌ No ANTHROPIC_API_KEY set. Cannot generate reports.")
        return

    # Load all data
    print("\n[1] Loading data...")
    signals_data = gh_get_json("data/signals.json") or {}
    alpha_data = gh_get_json("data/alpha.json") or {}
    earnings_data = gh_get_json("data/earnings_roe.json") or {}
    news_data = gh_get_json("data/stock_news.json") or {}
    moat_data = gh_get_json("data/moat_data.json") or {}
    acc_data = gh_get_json("data/accumulation.json") or {}

    signals = signals_data.get("signals", [])
    alpha_stocks = alpha_data.get("stocks", {})
    earnings_stocks = earnings_data.get("stocks", {})
    news_stocks = news_data.get("stocks", {})
    moat_stocks = moat_data.get("stocks", {})
    acc_stocks = acc_data.get("stocks", [])

    print(f"  Signals: {len(signals)}, Alpha: {len(alpha_stocks)}, Earnings: {len(earnings_stocks)}")

    # Filter: BUY and SCALE_IN only
    buy_signals = [s for s in signals if s.get("action") in ("BUY", "SCALE_IN")]
    print(f"  BUY/SCALE_IN: {len(buy_signals)} stocks")

    if not buy_signals:
        print("  No BUY/SCALE_IN signals. Skipping report generation.")
        return

    # Limit to top 50 by score
    buy_signals.sort(key=lambda s: s.get("score", 0), reverse=True)
    buy_signals = buy_signals[:50]
    print(f"  Generating reports for top {len(buy_signals)} stocks")

    # Generate reports
    print("\n[2] Generating reports...")
    reports = []
    files_to_push = {}
    reports_meta = []

    for i, sig in enumerate(buy_signals):
        ticker = sig.get("ticker") or sig.get("symbol") or sig.get("symbol")
        print(f"  [{i+1}/{len(buy_signals)}] {ticker}...", end=" ", flush=True)

        stock_data = collect_stock_data(
            ticker, signals, alpha_stocks, earnings_stocks,
            news_stocks, moat_stocks, acc_stocks
        )

        report = generate_report(stock_data)
        if report:
            reports.append(report)

            # Generate HTML
            html = generate_report_html(report, stock_data)
            report_date = datetime.now(TW_TZ).strftime("%Y-%m-%d")
            files_to_push[f"reports/{ticker.lower()}.html"] = html  # Latest
            files_to_push[f"reports/{ticker.lower()}-{report_date}.html"] = html  # Archive by date

            # Meta for index
            reports_meta.append({
                "ticker": ticker,
                "title": report.get("title", ""),
                "rating": report.get("rating", ""),
                "score": sig.get("score", 0),
                "sector": sig.get("sector", ""),
                "industry": sig.get("industry", ""),
                "generated_date": datetime.now(TW_TZ).strftime("%Y-%m-%d"),
                "generated_at": report.get("generated_at", ""),
            })

            print(f"✅ {report.get('rating', '?')}")
        else:
            print("❌")

        # Rate limit: 1 request per 1.5 seconds
        time.sleep(1.5)

    print(f"\n  Generated {len(reports)} reports")

    if not reports:
        print("  No reports generated. Exiting.")
        return

    # Generate index
    print("\n[3] Building index page...")
    index_html = generate_index_html(reports_meta)
    files_to_push["reports/index.html"] = index_html

    # JSON summary
    summary = {
        "generated_at": datetime.now(TW_TZ).strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "total_reports": len(reports),
        "reports": reports,
        "meta": reports_meta,
    }
    files_to_push["data/stock_reports.json"] = json.dumps(summary, ensure_ascii=False, default=str)

    # Push all
    print(f"\n[4] Pushing {len(files_to_push)} files...")
    try:
        sha = gh_batch_push(files_to_push, f"Deep stock reports: {len(reports)} stocks")
        print(f"  ✅ Commit: {sha}")
    except Exception as e:
        print(f"  ❌ Push failed: {e}")
        # Fallback: push JSON only
        try:
            from update_data import gh_put as single_push
            single_push("data/stock_reports.json", json.dumps(summary, ensure_ascii=False), "Stock reports update")
            print("  ✅ Fallback: pushed JSON only")
        except:
            print("  ❌ Fallback also failed")

    print(f"\n✅ Done — {len(reports)} reports at stockiq.tw/reports/")
    update_research_index(len(reports))
    # Gate 1: Interlock verification
    try:
        from interlock import verify_url
        verify_url('https://stockiq.tw/reports/index.html', '美股深度報告')
    except Exception:
        pass


if __name__ == "__main__":
    run()
