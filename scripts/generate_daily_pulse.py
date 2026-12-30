#!/usr/bin/env python3
"""
StockIQ 每日市場脈搏 — v3 品質工程日報
=======================================
核心改動 (v2→v3):
  - FMEA + 投資人行動成對出現
  - 內嵌 SVG 圖表 (供應鏈/VIX SPC/RPN)
  - 自動矛盾偵測
  - followup_tracker 整合
  - 品質閘門 (10項檢查)
  - 標題從矛盾生成

Output: blog/YYYY-MM-DD-pulse.html
"""
import json, os, sys, re, urllib.request, subprocess, math
from datetime import datetime, timezone, timedelta
from collections import defaultdict

CLAUDE_API_KEY = os.environ.get('CLAUDE_API_KEY', '')
if not CLAUDE_API_KEY:
    _key_path = '/data/.openclaw/secrets/claude_api_key'
    if os.path.exists(_key_path):
        with open(_key_path) as _f:
            CLAUDE_API_KEY = _f.read().strip()

REPO = 'smartlife-calendar/AI-Investment-HQ'
BRANCH = 'gh-pages'
DATA_DIR = '/data/workspace/data'

import calendar as cal_module  # for options expiration detection

BANNED_WORDS = ['大人', '韭菜', '了尾仔', '蘇媽', '老黃', '三爺', '沃大人',
                '咪小', '首先', '值得注意', '引發關注', '不容忽視',
                '建議買入', '建議賣出', '強烈推薦', '必買', '必賣', '保證獲利', '穩賺不賠']

# Supply chain layer definitions
SUPPLY_CHAIN_LAYERS = [
    {'name': '晶片設計', 'tickers': ['NVDA', 'AMD', 'AVGO', 'QCOM', 'ARM']},
    {'name': '代工/設備', 'tickers': ['TSM', 'AMAT', 'LRCX', 'ASML', 'KLAC']},
    {'name': '記憶體', 'tickers': ['MU', 'SNDK', 'WDC']},
    {'name': '伺服器', 'tickers': ['DELL', 'SMCI', 'HPE']},
    {'name': '雲端/應用', 'tickers': ['MSFT', 'META', 'GOOG', 'AMZN', 'CRM']},
]


# ============================================================
# Utility functions (kept from v2)
# ============================================================

def gh_put(path, content_str, message):
    local = os.path.join('/data/workspace', path)
    os.makedirs(os.path.dirname(local), exist_ok=True)
    with open(local, 'w') as f:
        f.write(content_str)
    try:
        subprocess.run(['git', 'add', path], cwd='/data/workspace',
                      capture_output=True, timeout=10)
        print(f"  💾 Saved: {path}")
    except Exception as e:
        print(f"  ⚠️ Git add failed ({e})")


def git_push(message):
    try:
        result = subprocess.run(['git', 'diff', '--cached', '--quiet'],
                               cwd='/data/workspace', capture_output=True, timeout=5)
        if result.returncode == 0:
            print("  ℹ️ Nothing to commit")
            return True
        subprocess.run(['git', 'commit', '-m', message],
                      cwd='/data/workspace', capture_output=True, timeout=15)
        subprocess.run(['git', 'pull', 'origin', 'gh-pages', '--rebase'],
                      cwd='/data/workspace', capture_output=True, timeout=30)
        result = subprocess.run(['git', 'push', 'origin', 'gh-pages'],
                               cwd='/data/workspace', capture_output=True, text=True, timeout=30)
        if result.returncode == 0:
            print("  🚀 Pushed to gh-pages")
            return True
        else:
            print(f"  ⚠️ Push failed: {result.stderr[:100]}")
            return False
    except Exception as e:
        print(f"  ⚠️ Push error: {e}")
        return False


# ============================================================
# Series continuity — cross-day consistency
# ============================================================

def load_previous_article_context():
    """Load yesterday's article to maintain series consistency."""
    today = datetime.utcnow()
    context = {
        'vix_yesterday': None,
        'checkpoints': [],      # key dates/events mentioned as upcoming
        'ticker_count': None,   # how many stocks were tracked
        'title': None,
    }
    
    # Try yesterday, then day before (skip weekends)
    for days_back in [1, 2, 3]:
        prev_date = (today - timedelta(days=days_back)).strftime('%Y-%m-%d')
        prev_path = f'/data/workspace/blog/{prev_date}-pulse.html'
        if os.path.exists(prev_path):
            try:
                with open(prev_path) as f:
                    html = f.read()
                text = re.sub(r'<[^>]+>', ' ', html)
                
                # Extract VIX value — must be near VIX keyword with plausible range (10-80)
                vix_matches = re.findall(r'VIX\s*(?:收盤|收在|回落|降到|升至|站在|來到|仍在|仍高於|為)?\s*(\d{1,2}\.\d)', text)
                if not vix_matches:
                    # Also try "VIX XX.X" standalone 
                    vix_matches = re.findall(r'VIX\s+(\d{1,2}\.\d)', text)
                # Filter to plausible VIX range (10-80)
                vix_matches = [v for v in vix_matches if 10 <= float(v) <= 80]
                if vix_matches:
                    context['vix_yesterday'] = vix_matches[-1]  # last mentioned = closing
                
                # Extract key dates mentioned as upcoming (12/XX format)
                date_mentions = re.findall(r'(\d{1,2}/\d{1,2})[^<]*?(財報|央行|會議|到期|公布|PCE|CPI|FOMC|升息)', text)
                # Deduplicate checkpoints
                seen = set()
                checkpoints = []
                for d in date_mentions:
                    key = f'{d[0]} {d[1]}'
                    if key not in seen:
                        seen.add(key)
                        checkpoints.append(key)
                context['checkpoints'] = checkpoints[:5]
                
                # Extract ticker count from "X 檔" pattern
                count_match = re.search(r'(\d+)\s*檔', text)
                if count_match:
                    context['ticker_count'] = int(count_match.group(1))
                
                # Extract title
                title_match = re.search(r'<title>([^<]+)</title>', html)
                if title_match:
                    context['title'] = title_match.group(1)
                
                context['prev_date'] = prev_date
                print(f'  📎 Loaded previous article: {prev_date}')
                if context['vix_yesterday']:
                    print(f'     VIX yesterday: {context["vix_yesterday"]}')
                if context['checkpoints']:
                    print(f'     Checkpoints to follow up: {context["checkpoints"]}')
                break
            except Exception as e:
                print(f'  ⚠️ Error loading {prev_path}: {e}')
    
    return context


def detect_options_expiration(date_str):
    """Detect if today is options expiration (3rd Friday) or quad witching."""
    try:
        dt = datetime.strptime(date_str, '%Y-%m-%d')
        # 3rd Friday of the month
        first_day = dt.replace(day=1)
        # Find first Friday
        days_to_friday = (4 - first_day.weekday()) % 7
        first_friday = first_day + timedelta(days=days_to_friday)
        third_friday = first_friday + timedelta(weeks=2)
        
        is_opex = dt.date() == third_friday.date()
        # Quad witching: 3rd Friday of Mar, Jun, Sep, Dec
        is_quad = is_opex and dt.month in [3, 6, 9, 12]
        
        if is_quad:
            return 'quad_witching'  # 四巫日
        elif is_opex:
            return 'monthly_opex'
        return None
    except:
        return None


def filter_stale_tracker_nodes(nodes, today_str):
    """Remove tracker nodes whose dates have already passed."""
    filtered = []
    for n in nodes:
        deadline = n.get('deadline', '9999-12-31')
        if deadline >= today_str:
            filtered.append(n)
        else:
            # Keep recently passed (within 2 days) for follow-up
            try:
                dl = datetime.strptime(deadline, '%Y-%m-%d')
                td = datetime.strptime(today_str, '%Y-%m-%d')
                if (td - dl).days <= 2:
                    n['_status_note'] = '已發生，待回訪結果'
                    filtered.append(n)
            except:
                pass
    return filtered


# ============================================================
# Data loaders
# ============================================================

def load_findings():
    local_path = os.path.join(DATA_DIR, 'newsroom_report.json')
    if os.path.exists(local_path):
        with open(local_path) as f:
            data = json.load(f)
        return data.get('findings', data if isinstance(data, list) else [])
    return []


def load_signals():
    us, tw = None, None
    for url, label in [
        ('https://stockiq.tw/data/signals.json', 'us'),
        ('https://stockiq.tw/tw/data/tw_signals.json', 'tw'),
    ]:
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'StockIQ-Pulse'})
            data = json.loads(urllib.request.urlopen(req, timeout=10).read())
            if label == 'us': us = data
            else: tw = data
        except:
            pass
    return us, tw


def load_followup_tracker():
    path = os.path.join(DATA_DIR, 'followup_tracker.json')
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return {}


def load_fmea_with_actions():
    path = os.path.join(DATA_DIR, 'supply_chain_viz.json')
    if os.path.exists(path):
        with open(path) as f:
            data = json.load(f)
        return data.get('fmea', [])
    return []


def load_quality_tools():
    db_path = os.path.join(DATA_DIR, 'analytical_db.json')
    if not os.path.exists(db_path):
        return {}, '', {}
    try:
        with open(db_path) as f:
            db = json.load(f)
        m = db.get('modules', {})
        
        # SPC data (structured) — normalize keys to lowercase
        spc_data = {}
        spc = m.get('spc_baselines', {}).get('indicators', {})
        if isinstance(spc, dict):
            for key, ind in spc.items():
                if isinstance(ind, dict) and ind.get('current') is not None:
                    spc_data[key.lower()] = ind
        
        # FMEA from analytical_db
        fmea_items = m.get('fmea_registry', {}).get('risk_items', [])
        
        # Build text summary
        parts = []
        if spc_data:
            spc_lines = []
            for key, ind in spc_data.items():
                status = ind.get('status', '')
                interp = ind.get('interpretation', {}).get(status, '')
                spc_lines.append(f"  {ind.get('name', key)}: 當前={ind['current']}, 中心線={ind.get('center_line')}, UCL={ind.get('ucl')}, 狀態={interp}")
            parts.append("SPC 管制圖:\n" + '\n'.join(spc_lines))
        
        if fmea_items:
            top = sorted(fmea_items, key=lambda x: x.get('RPN', 0), reverse=True)[:5]
            fmea_lines = [f"  {r.get('ticker','')} RPN={r.get('RPN',0)} (S{r.get('S',0)}×O{r.get('O',0)}×D{r.get('D',0)}): {r.get('failure_mode','')} | 查核: {r.get('next_checkpoint','')}"
                         for r in top]
            parts.append("FMEA 風險矩陣 (Top 5):\n" + '\n'.join(fmea_lines))
        
        # BCG
        bcg = m.get('bcg_matrix', {}).get('matrix', {})
        bcg_data = {}
        if bcg:
            for cat_key in ['stars', 'cash_cows', 'question_marks', 'dogs']:
                cat = bcg.get(cat_key, {})
                tickers = cat.get('tickers', [])
                if tickers:
                    bcg_data[cat_key] = {'label': cat.get('label', cat_key), 'tickers': tickers}
        
        # Value Chain
        vc = m.get('value_chain', {}).get('chains', {})
        if isinstance(vc, dict):
            for chain_name, chain in list(vc.items())[:1]:
                links = chain.get('links', [])
                vc_lines = [f"  {l.get('stage','')}: {', '.join(l.get('players',[]))} GM={l.get('gross_margin','')} 風險={l.get('vulnerability','')}" for l in links]
                parts.append(f"價值鏈 ({chain.get('name','')}):\n" + '\n'.join(vc_lines))
        
        return spc_data, '\n\n'.join(parts), bcg_data
    except Exception as e:
        return {}, f'(品質工具載入失敗: {e})', {}


# ============================================================
# Contradiction detection
# ============================================================

def extract_change(finding):
    """Extract % change from finding data or title."""
    d = finding.get('data', {})
    c = d.get('change')
    if c is not None and c != 0:
        return c
    # Parse from title: "AMD 大漲 +3.1%" or "NVDA -5.5%"
    title = finding.get('title', '') + ' ' + finding.get('detail', '')
    m = re.search(r'[+-]?\d+\.?\d*%', title)
    if m:
        try:
            val = float(m.group().replace('%', ''))
            if '跌' in title or '下跌' in title:
                val = -abs(val)
            return val
        except:
            pass
    return 0


def detect_contradictions(findings, spc_data):
    """Find the most interesting data contradictions."""
    contradictions = []
    
    # Extract ticker changes
    ticker_changes = {}
    for f in findings:
        d = f.get('data', {})
        t = d.get('ticker', '')
        c = extract_change(f)
        if t and c:
            ticker_changes[t] = c
    
    # 1. Same layer moving in opposite directions
    for layer in SUPPLY_CHAIN_LAYERS:
        changes = {t: ticker_changes[t] for t in layer['tickers'] if t in ticker_changes}
        if len(changes) >= 2:
            pos = {t: c for t, c in changes.items() if c > 1}
            neg = {t: c for t, c in changes.items() if c < -1}
            if pos and neg:
                best_pos = max(pos, key=pos.get)
                best_neg = min(neg, key=neg.get)
                contradictions.append({
                    'type': 'same_layer_diverge',
                    'desc': f"{layer['name']}層分歧：{best_pos} {pos[best_pos]:+.1f}% vs {best_neg} {neg[best_neg]:+.1f}%",
                    'score': abs(pos[best_pos]) + abs(neg[best_neg]),
                    'tickers': [best_pos, best_neg],
                    'layer': layer['name'],
                })
    
    # 2. Stocks up but VIX also up (fear + greed coexist)
    vix = spc_data.get('vix', {})
    vix_current = vix.get('current', 0) if isinstance(vix, dict) else 0
    vix_center = vix.get('center_line', 20) if isinstance(vix, dict) else 20
    if vix_current and vix_current > vix_center:
        up_stocks = [(t, c) for t, c in ticker_changes.items() if c > 2]
        if up_stocks:
            best = max(up_stocks, key=lambda x: x[1])
            contradictions.append({
                'type': 'stocks_up_vix_up',
                'desc': f"{best[0]} {best[1]:+.1f}% 但 VIX {vix_current} (>{vix_center} 中心線)",
                'score': best[1] + (vix_current - vix_center),
                'tickers': [best[0]],
            })
    
    # 3. Cross-layer: upstream up but downstream down (or reverse)
    for i in range(len(SUPPLY_CHAIN_LAYERS) - 1):
        up_layer = SUPPLY_CHAIN_LAYERS[i]
        down_layer = SUPPLY_CHAIN_LAYERS[i + 1]
        up_changes = [ticker_changes.get(t, 0) for t in up_layer['tickers'] if t in ticker_changes]
        down_changes = [ticker_changes.get(t, 0) for t in down_layer['tickers'] if t in ticker_changes]
        if up_changes and down_changes:
            up_avg = sum(up_changes) / len(up_changes)
            down_avg = sum(down_changes) / len(down_changes)
            if (up_avg > 1 and down_avg < -1) or (up_avg < -1 and down_avg > 1):
                contradictions.append({
                    'type': 'cross_layer',
                    'desc': f"上游{up_layer['name']} avg {up_avg:+.1f}% vs 下游{down_layer['name']} avg {down_avg:+.1f}%",
                    'score': abs(up_avg - down_avg),
                    'tickers': [],
                })
    
    # 4. Sector-wide move (all in same direction = not contradiction but chain reaction)
    all_changes = list(ticker_changes.values())
    if all_changes:
        pos_count = sum(1 for c in all_changes if c > 0.5)
        neg_count = sum(1 for c in all_changes if c < -0.5)
        total = len(all_changes)
        if pos_count > total * 0.8:
            contradictions.append({
                'type': 'uniform_up',
                'desc': f"全面反彈 ({pos_count}/{total} 標的上漲) — 誰在買？為什麼？",
                'score': 5,
                'tickers': [],
            })
        elif neg_count > total * 0.8:
            contradictions.append({
                'type': 'uniform_down',
                'desc': f"全面下跌 ({neg_count}/{total} 標的下跌) — 恐慌性拋售還是重定價？",
                'score': 5,
                'tickers': [],
            })
    
    return sorted(contradictions, key=lambda x: x['score'], reverse=True)


# ============================================================
# SVG chart generators
# ============================================================

def svg_supply_chain_heatmap(findings):
    """5-layer supply chain heatmap. Falls back to yfinance for missing tickers."""
    ticker_changes = {}
    ticker_prices = {}
    
    # 1. Extract from findings first
    for f in findings:
        d = f.get('data', {})
        t = d.get('ticker', '')
        if t:
            change = d.get('change') or d.get('change_pct') or extract_change(f)
            if change:
                ticker_changes[t] = change
            if d.get('price'):
                ticker_prices[t] = d.get('price')
    
    # 2. Find missing supply chain tickers
    all_sc_tickers = []
    for layer in SUPPLY_CHAIN_LAYERS:
        all_sc_tickers.extend(layer['tickers'])
    missing = [t for t in all_sc_tickers if t not in ticker_changes]
    
    # 3. Fetch missing from yfinance (batch)
    if missing:
        try:
            import yfinance as yf
            tickers_str = ' '.join(missing)
            data = yf.download(tickers_str, period='2d', progress=False, threads=True)
            if 'Close' in data.columns or hasattr(data.columns, 'levels'):
                for t in missing:
                    try:
                        if len(missing) == 1:
                            closes = data['Close'].dropna()
                        else:
                            closes = data['Close'][t].dropna()
                        if len(closes) >= 2:
                            prev, last = closes.iloc[-2], closes.iloc[-1]
                            change = (last - prev) / prev * 100
                            ticker_changes[t] = round(change, 1)
                            ticker_prices[t] = round(last, 2)
                    except:
                        pass
        except Exception as e:
            print(f'  ⚠️ yfinance fallback failed: {e}')
    
    if not ticker_changes:
        return ''
    
    box_w, box_h, gap = 130, 140, 10
    total_w = len(SUPPLY_CHAIN_LAYERS) * (box_w + gap) - gap + 20
    svg = f'<div class="chart-container"><div class="chart-title">🔗 供應鏈漲跌熱力圖</div>\n'
    svg += f'<svg viewBox="0 0 {total_w} {box_h + 30}" style="width:100%;max-width:{total_w}px">\n'
    
    for i, layer in enumerate(SUPPLY_CHAIN_LAYERS):
        x = 10 + i * (box_w + gap)
        changes = [(t, ticker_changes.get(t, 0)) for t in layer['tickers'] if t in ticker_changes]
        avg_change = sum(c for _, c in changes) / len(changes) if changes else 0
        
        # Color based on avg change
        if avg_change > 0:
            r, g, b = 22, 163, 74  # green
            opacity = min(0.15 + abs(avg_change) * 0.08, 0.9)
        elif avg_change < 0:
            r, g, b = 220, 38, 38  # red
            opacity = min(0.15 + abs(avg_change) * 0.08, 0.9)
        else:
            r, g, b = 148, 163, 184  # gray
            opacity = 0.3
        
        # Layer box
        svg += f'  <rect x="{x}" y="0" width="{box_w}" height="{box_h}" rx="8" fill="rgba({r},{g},{b},{opacity})" stroke="rgba({r},{g},{b},0.5)" stroke-width="1.5"/>\n'
        svg += f'  <text x="{x + box_w//2}" y="18" text-anchor="middle" font-size="11" font-weight="700" fill="#1e293b">{layer["name"]}</text>\n'
        svg += f'  <text x="{x + box_w//2}" y="32" text-anchor="middle" font-size="10" fill="#64748b">avg {avg_change:+.1f}%</text>\n'
        
        # Individual tickers
        for j, (ticker, change) in enumerate(changes[:4]):
            ty = 48 + j * 22
            color = '#16a34a' if change > 0 else '#dc2626' if change < 0 else '#64748b'
            svg += f'  <text x="{x + 8}" y="{ty}" font-size="10" font-weight="600" fill="#1e293b">{ticker}</text>\n'
            svg += f'  <text x="{x + box_w - 8}" y="{ty}" text-anchor="end" font-size="10" font-weight="700" fill="{color}">{change:+.1f}%</text>\n'
        
        # Arrow to next layer
        if i < len(SUPPLY_CHAIN_LAYERS) - 1:
            ax = x + box_w + 2
            svg += f'  <line x1="{ax}" y1="{box_h//2}" x2="{ax + gap - 4}" y2="{box_h//2}" stroke="#94a3b8" stroke-width="1.5" marker-end="url(#arrow)"/>\n'
    
    svg += '  <defs><marker id="arrow" viewBox="0 0 6 6" refX="5" refY="3" markerWidth="6" markerHeight="6" orient="auto"><path d="M0,0 L6,3 L0,6Z" fill="#94a3b8"/></marker></defs>\n'
    svg += '</svg></div>\n'
    return svg


def svg_vix_spc(spc_data):
    """VIX SPC control chart."""
    vix = spc_data.get('vix', {})
    if not isinstance(vix, dict) or not vix.get('current'):
        return ''
    
    current = vix['current']
    center = vix.get('center_line', 20)
    ucl = vix.get('ucl', 35)
    lcl = vix.get('lcl', 10)
    
    w, h = 400, 100
    # Scale: map lcl..ucl+10 to 0..h
    max_val = ucl + 10
    min_val = max(lcl - 5, 0)
    scale = lambda v: h - (v - min_val) / (max_val - min_val) * h
    
    svg = '<div class="chart-container"><div class="chart-title">📊 VIX SPC 管制圖</div>\n'
    svg += f'<svg viewBox="0 0 {w} {h + 20}" style="width:100%;max-width:{w}px">\n'
    
    # Zones
    green_top = scale(center)
    yellow_top = scale(ucl * 0.75 + center * 0.25)
    red_top = scale(ucl)
    
    svg += f'  <rect x="40" y="{red_top}" width="{w-60}" height="{green_top - red_top}" fill="rgba(254,243,199,0.4)" rx="2"/>\n'
    svg += f'  <rect x="40" y="0" width="{w-60}" height="{red_top}" fill="rgba(254,226,226,0.4)" rx="2"/>\n'
    svg += f'  <rect x="40" y="{green_top}" width="{w-60}" height="{h - green_top}" fill="rgba(240,253,244,0.4)" rx="2"/>\n'
    
    # Lines
    for val, label, color, dash in [
        (ucl, f'UCL={ucl}', '#dc2626', '4,2'),
        (center, f'CL={center}', '#2563eb', ''),
        (lcl, f'LCL={lcl}', '#16a34a', '4,2'),
    ]:
        y = scale(val)
        sd = f' stroke-dasharray="{dash}"' if dash else ''
        svg += f'  <line x1="40" y1="{y:.0f}" x2="{w-20}" y2="{y:.0f}" stroke="{color}" stroke-width="1"{sd}/>\n'
        svg += f'  <text x="38" y="{y:.0f}" text-anchor="end" font-size="9" fill="{color}">{label}</text>\n'
    
    # Current value dot
    cy = scale(current)
    dot_color = '#dc2626' if current > ucl else '#f59e0b' if current > center else '#16a34a'
    svg += f'  <circle cx="{w//2}" cy="{cy:.0f}" r="6" fill="{dot_color}" stroke="white" stroke-width="2"/>\n'
    svg += f'  <text x="{w//2 + 12}" y="{cy + 4:.0f}" font-size="12" font-weight="700" fill="{dot_color}">{current}</text>\n'
    
    # Status label
    if current > ucl:
        status = '🔴 超出管制線'
    elif current > center:
        pct = (current - center) / (ucl - center) * 100
        status = f'🟡 偏高 ({pct:.0f}% toward UCL)'
    else:
        status = '🟢 管制內'
    svg += f'  <text x="{w//2}" y="{h + 15}" text-anchor="middle" font-size="11" fill="#374151">{status}</text>\n'
    
    svg += '</svg></div>\n'
    return svg


def svg_rpn_bars(fmea_items):
    """Horizontal bar chart of top FMEA RPN scores."""
    if not fmea_items:
        return ''
    
    top = sorted(fmea_items, key=lambda x: x.get('rpn', x.get('RPN', 0)), reverse=True)[:5]
    if not top:
        return ''
    
    max_rpn = max(f.get('rpn', f.get('RPN', 0)) for f in top)
    if max_rpn == 0:
        return ''
    
    bar_h, gap = 30, 6
    w = 500
    h = len(top) * (bar_h + gap) + 10
    
    svg = '<div class="chart-container"><div class="chart-title">⚠️ FMEA 風險優先數 (RPN)</div>\n'
    svg += f'<svg viewBox="0 0 {w} {h}" style="width:100%;max-width:{w}px">\n'
    
    for i, item in enumerate(top):
        rpn = item.get('rpn', item.get('RPN', 0))
        name = item.get('id', item.get('ticker', ''))
        desc = item.get('failure_mode', item.get('name', ''))[:25]
        y = i * (bar_h + gap)
        bar_w = rpn / max_rpn * (w - 160)
        
        if rpn > 200:
            color = '#dc2626'
        elif rpn > 150:
            color = '#f97316'
        elif rpn > 100:
            color = '#eab308'
        else:
            color = '#94a3b8'
        
        svg += f'  <rect x="120" y="{y}" width="{bar_w:.0f}" height="{bar_h}" rx="4" fill="{color}" opacity="0.8"/>\n'
        svg += f'  <text x="115" y="{y + bar_h//2 + 4}" text-anchor="end" font-size="10" font-weight="600" fill="#1e293b">{name}</text>\n'
        svg += f'  <text x="{122 + bar_w:.0f}" y="{y + bar_h//2 + 4}" font-size="10" font-weight="700" fill="white"> {rpn}</text>\n'
        svg += f'  <text x="120" y="{y + bar_h + 1}" font-size="8" fill="#64748b">{desc}</text>\n' if i == 0 else ''
    
    svg += '</svg></div>\n'
    return svg


def svg_performance_bars(findings):
    """Performance comparison bars — sorted negative then positive, gradient fills, clean layout."""
    ticker_data = {}
    for f in findings:
        d = f.get('data', {})
        t = d.get('ticker', '')
        c = extract_change(f)
        p = d.get('price', 0)
        if t and c:
            if t not in ticker_data or abs(c) > abs(ticker_data[t]['change']):
                ticker_data[t] = {'change': c, 'price': p}
    
    if not ticker_data:
        return ''
    
    # Split and sort: biggest drop first, then biggest gain
    neg = sorted([(t, d) for t, d in ticker_data.items() if d['change'] < -1.5],
                 key=lambda x: x[1]['change'])[:10]
    pos = sorted([(t, d) for t, d in ticker_data.items() if d['change'] > 1.5],
                 key=lambda x: x[1]['change'], reverse=True)[:8]
    sorted_tickers = neg + pos
    
    if not sorted_tickers:
        return ''
    
    max_abs = max(abs(d['change']) for _, d in sorted_tickers)
    if max_abs == 0:
        return ''
    
    bar_h, gap = 28, 3
    w = 480
    mid_x = 200
    bar_max = 220
    h = len(sorted_tickers) * (bar_h + gap) + 20
    
    svg = '<div style="margin:20px 0">\n'
    svg += '<div style="font-size:14px;font-weight:700;color:#1e293b;margin-bottom:12px">📊 主要標的漲跌幅</div>\n'
    svg += f'<svg viewBox="0 0 {w} {h}" style="width:100%;max-width:{w}px;font-family:-apple-system,BlinkMacSystemFont,sans-serif">\n'
    svg += '  <defs>\n'
    svg += '    <linearGradient id="gRed" x1="0" y1="0" x2="1" y2="0"><stop offset="0%" stop-color="#fca5a5"/><stop offset="100%" stop-color="#ef4444"/></linearGradient>\n'
    svg += '    <linearGradient id="gGreen" x1="0" y1="0" x2="1" y2="0"><stop offset="0%" stop-color="#22c55e"/><stop offset="100%" stop-color="#86efac"/></linearGradient>\n'
    svg += '  </defs>\n'
    svg += f'  <line x1="{mid_x}" y1="0" x2="{mid_x}" y2="{h}" stroke="#e2e8f0" stroke-width="1"/>\n'
    
    for i, (ticker, data) in enumerate(sorted_tickers):
        y = 10 + i * (bar_h + gap)
        change = data['change']
        bar_w = abs(change) / max_abs * bar_max
        
        if change < 0:
            bx = mid_x - bar_w
            grad = 'url(#gRed)'
            label_x = bx - 6
            label_anchor = 'end'
            label_color = '#dc2626'
            ticker_x = mid_x + 8
            ticker_anchor = 'start'
        else:
            bx = mid_x
            grad = 'url(#gGreen)'
            label_x = mid_x + bar_w + 6
            label_anchor = 'start'
            label_color = '#16a34a'
            ticker_x = mid_x - 8
            ticker_anchor = 'end'
        
        svg += f'  <rect x="{bx:.0f}" y="{y}" width="{bar_w:.0f}" height="{bar_h - 1}" rx="4" fill="{grad}" opacity="0.85"/>\n'
        svg += f'  <text x="{ticker_x}" y="{y + bar_h//2 + 1}" text-anchor="{ticker_anchor}" font-size="12" font-weight="600" fill="#374151" dominant-baseline="middle">{ticker}</text>\n'
        svg += f'  <text x="{label_x:.0f}" y="{y + bar_h//2 + 1}" text-anchor="{label_anchor}" font-size="11" font-weight="700" fill="{label_color}" dominant-baseline="middle">{change:+.1f}%</text>\n'
    
    svg += '</svg></div>\n'
    return svg


# ============================================================
# Story selection & context building
# ============================================================

def pick_stories(findings):
    high = [f for f in findings if f.get('severity') == 'high']
    anomalies = [f for f in high if f.get('reporter') == 'anomaly_detective']
    others = [f for f in high if f.get('reporter') != 'anomaly_detective']
    stories = anomalies[:2] + others[:3]
    if not stories:
        stories = sorted(findings, key=lambda x: {'high': 0, 'medium': 1, 'low': 2}.get(x.get('severity', 'low'), 2))[:3]
    return stories[:3]


def build_story_context(stories, findings, us_signals, tw_signals):
    all_beats = defaultdict(list)
    for f in findings:
        all_beats[f.get('beat', '其他')].append(f.get('title', ''))
    
    beats_summary = '\n'.join(
        f"  {beat}: {', '.join(titles[:3])}"
        for beat, titles in all_beats.items()
    )
    
    signal_stats = ''
    if us_signals:
        sigs = us_signals.get('signals', [])
        buys = [s for s in sigs if s.get('action') == 'BUY' and s.get('score', 0) >= 70]
        sells = [s for s in sigs if s.get('action') == 'SELL']
        if buys:
            top_buys = sorted(buys, key=lambda x: x.get('score', 0), reverse=True)[:5]
            signal_stats += f"美股 BUY 訊號 {len(buys)} 支 (top: {', '.join(s['symbol']+' '+str(s.get('score',0)) for s in top_buys)})\n"
        if sells:
            signal_stats += f"美股 SELL 訊號 {len(sells)} 支\n"
    
    return {
        'stories': stories,
        'beats_summary': beats_summary,
        'signal_stats': signal_stats,
        'total_findings': len(findings),
        'high_count': sum(1 for f in findings if f.get('severity') == 'high'),
    }


# ============================================================
# Title generation
# ============================================================

def generate_title(stories, contradictions, findings):
    """Generate a title that captures the STORY, not just the biggest mover."""
    
    # Priority 1: Contradiction
    if contradictions:
        c = contradictions[0]
        if c['type'] == 'stocks_up_vix_up':
            # Dynamic title - never repeat the same template
            return c['desc']  # Already has "TICKER +X% 但 VIX Y (>Z 中心線)"
        elif c['type'] == 'same_layer_diverge':
            return f"{c['layer']}層分歧：{c['desc']}"
        elif c['type'] == 'cross_layer':
            return f"供應鏈上下游反向：{c['desc']}"
        elif c['type'] == 'uniform_up':
            return f"全面反彈 — 技術反彈還是資金重定價？"
        elif c['type'] == 'uniform_down':
            return f"全面下跌 — 恐慌性拋售還是系統性重定價？"
        return c['desc']
    
    # Priority 2: Policy shock keywords
    policy_keywords = ['Fed', 'FOMC', '關稅', '出口管制', '升息', '降息']
    for f in findings:
        title = f.get('title', '') + f.get('detail', '')
        for kw in policy_keywords:
            if kw in title:
                return f.get('title', '')[:40]
    
    # Priority 3: Biggest mover with context
    if stories:
        s = stories[0]
        d = s.get('data', {})
        ticker = d.get('ticker', '')
        change = d.get('change', 0)
        theme = d.get('reason_theme', '')
        if ticker and change:
            direction = '漲' if change > 0 else '跌'
            if theme:
                return f"{ticker} {direction}{abs(change):.1f}% — {theme}的背後邏輯"
            return f"{ticker} {direction}{abs(change):.1f}% — 供應鏈品質工程解讀"
    
    today = datetime.utcnow().strftime('%Y-%m-%d')
    return f'{today} 市場品質工程分析'


# ============================================================
# Claude narrative generation (v3 prompt)
# ============================================================

def fetch_news_headlines(big_movers=None):
    """Fetch today's financial news from Google News RSS for cross-referencing with findings.
    
    Args:
        big_movers: list of ticker strings with |change| > 2% to search individually
    """
    import urllib.request
    import xml.etree.ElementTree as ET
    import time

    # General market queries
    queries = [
        'stock market today',
        'NVDA AMD semiconductor',
        'AI technology stocks',
        'Federal Reserve economy',
    ]
    
    # Add per-ticker queries for big movers
    ticker_to_name = {
        'MU': 'Micron', 'NVDA': 'Nvidia', 'AMD': 'AMD', 'AVGO': 'Broadcom',
        'AMAT': 'Applied Materials', 'LRCX': 'Lam Research', 'ASML': 'ASML',
        'DELL': 'Dell', 'SMCI': 'Super Micro', 'TSM': 'TSMC',
        'META': 'Meta', 'AMZN': 'Amazon', 'MSFT': 'Microsoft', 'CRM': 'Salesforce',
        'CEG': 'Constellation Energy', 'VST': 'Vistra', 'AAOI': 'AAOI',
        'AXTI': 'AXT', 'COHR': 'Coherent', 'AAPL': 'Apple', 'GOOG': 'Google',
    }
    
    if big_movers:
        for ticker in big_movers[:5]:  # limit to top 5 movers
            name = ticker_to_name.get(ticker, ticker)
            queries.append(f'{ticker} {name} stock')
    
    headlines = []
    seen = set()

    for i, q in enumerate(queries):
        try:
            url = f'https://news.google.com/rss/search?q={q.replace(" ","+")}&hl=en-US&gl=US&ceid=US:en'
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=10) as resp:
                root = ET.fromstring(resp.read())
            
            max_items = 5 if i >= len(queries) - len(big_movers or []) else 3
            for item in root.findall('.//item')[:max_items]:
                title = item.findtext('title', '').strip()
                link = item.findtext('link', '').strip()
                source_el = item.find('source')
                source = source_el.text if source_el is not None else ''
                pubdate = item.findtext('pubDate', '')
                if title and title.lower() not in seen:
                    seen.add(title.lower())
                    headlines.append({
                        'title': title, 'url': link,
                        'source': source, 'date': pubdate[:16] if pubdate else '',
                        'query': q
                    })
            # Rate limit: small delay between requests
            if i < len(queries) - 1:
                time.sleep(0.3)
        except Exception:
            continue

    return headlines[:25]


def cross_reference_news_findings(headlines, findings):
    """Find contradictions between news narratives and actual price action."""
    if not headlines or not findings:
        return ''

    # Extract tickers mentioned in news
    news_tickers = set()
    ticker_pattern = re.compile(r'\b([A-Z]{2,5})\b')
    for h in headlines:
        matches = ticker_pattern.findall(h['title'])
        for m in matches:
            if m not in ('CEO', 'IPO', 'ETF', 'GDP', 'CPI', 'PCE', 'SEC', 'NYSE',
                         'FED', 'THE', 'FOR', 'AND', 'ARE', 'BUT', 'NOT', 'ALL',
                         'HAS', 'ITS', 'NEW', 'NOW', 'OUT', 'TOP', 'WAR', 'BIG',
                         'HOW', 'WHY', 'CAN', 'MAY', 'SAY', 'VOO', 'CBS', 'NBC'):
                news_tickers.add(m)

    # Build findings lookup
    findings_by_ticker = {}
    for f in findings:
        t = f.get('ticker', '') or f.get('symbol', '')
        if t:
            findings_by_ticker[t.replace('^', '')] = f

    # Build cross-reference text
    lines = []
    news_text = '\n'.join(f'  - {h["title"]}' for h in headlines[:8])
    lines.append(f'=== 今日新聞標題（用於矛盾偵測）===\n{news_text}')

    # Find tickers in both news and findings
    overlap = news_tickers & set(findings_by_ticker.keys())
    if overlap:
        lines.append('\n=== 新聞提及 × 記者發現 交叉 ===')
        for t in sorted(overlap):
            f = findings_by_ticker[t]
            chg = f.get('change_pct') or f.get('change') or 0
            sev = f.get('severity', '')
            lines.append(f'  {t}: 新聞有提到 / 實際 {chg:+.1f}% / 嚴重度 {sev}')

    # Tickers in findings but NOT in news (potential blind spots)
    high_findings = [f for f in findings
                     if (f.get('severity') in ('high', 'critical'))
                     and (f.get('ticker') or f.get('symbol', ''))
                     and (f.get('ticker', f.get('symbol', '')).replace('^', '') not in news_tickers)]
    if high_findings:
        lines.append('\n=== 記者發現但新聞沒報（盲區）===')
        for f in high_findings[:5]:
            t = f.get('ticker', '') or f.get('symbol', '')
            chg = f.get('change_pct') or f.get('change') or 0
            lines.append(f'  {t}: {chg:+.1f}% {f.get("title", f.get("summary",""))[:50]}')

    return '\n'.join(lines)


def fetch_volume_context(findings):
    """Fetch volume data for key tickers — gives Claude real numbers to cite"""
    try:
        import yfinance as yf
    except ImportError:
        return ''
    
    # Key tickers to check volume
    key_tickers = ['SPY', 'QQQ', 'NVDA', 'AMD', 'SMCI', 'AAPL', 'MSFT']
    # Also add top movers from findings
    for f in findings[:10]:
        ticker = f.get('ticker', '') or f.get('symbol', '')
        if ticker and ticker not in key_tickers and '.' not in ticker:
            key_tickers.append(ticker)
    key_tickers = key_tickers[:12]  # cap at 12
    
    lines = []
    try:
        data = yf.download(key_tickers, period='25d', group_by='ticker', progress=False)
        for ticker in key_tickers:
            try:
                if len(key_tickers) == 1:
                    vol_series = data['Volume']
                else:
                    vol_series = data[ticker]['Volume']
                vol_series = vol_series.dropna()
                if len(vol_series) < 2:
                    continue
                today_vol = float(vol_series.iloc[-1])
                avg_20 = float(vol_series.iloc[-21:-1].mean()) if len(vol_series) >= 21 else float(vol_series.iloc[:-1].mean())
                ratio = today_vol / avg_20 if avg_20 > 0 else 0
                label = '🔴放量' if ratio > 1.5 else '🟡正常' if ratio > 0.8 else '🔵縮量'
                lines.append(f'{ticker}: {today_vol/1e6:.1f}M vs 20日均量 {avg_20/1e6:.1f}M = {ratio:.1f}x {label}')
            except:
                continue
    except:
        pass
    
    if not lines:
        return ''
    
    # Also compute breadth
    up_count = sum(1 for f in findings if (f.get('change_pct') or f.get('change') or 0) > 0)
    down_count = sum(1 for f in findings if (f.get('change_pct') or f.get('change') or 0) < 0)
    total = up_count + down_count
    
    result = '=== 成交量數據（今日 vs 20日均量）===\n' + '\n'.join(lines)
    if total > 0:
        result += f'\n\n=== 漲跌廣度 ===\n漲: {up_count} 跌: {down_count} (共{total}檔) 漲跌比={up_count}/{down_count}'
    return result


def _make_calendar_ref():
    """Generate 14-day calendar reference for Claude prompt"""
    today = datetime.now()
    weekday_names = ['一', '二', '三', '四', '五', '六', '日']
    parts = []
    for i in range(-2, 12):
        d = today + timedelta(days=i)
        wd = weekday_names[d.weekday()]
        parts.append(f'{d.month}/{d.day}（{wd}）')
    return ' '.join(parts)

def _build_series_context(prev_ctx, today_str):
    """Build series continuity section for Claude prompt."""
    parts = []
    if not prev_ctx:
        return ''
    
    parts.append('=== 系列一致性（跨日連續性）===')
    
    # VIX cross-day
    if prev_ctx.get('vix_yesterday'):
        parts.append(f'昨天文章的 VIX 收盤值: {prev_ctx["vix_yesterday"]}')
        parts.append(f'今天提到 VIX 時，必須從這個數字開始，例如「VIX 從 {prev_ctx["vix_yesterday"]} 降到 X.X」')
        parts.append(f'如果數據源給了不同的數字，用數據源的但要解釋差異')
    
    # Yesterday's checkpoints to follow up
    if prev_ctx.get('checkpoints'):
        try:
            today_dt = datetime.strptime(today_str, '%Y-%m-%d')
        except:
            today_dt = datetime.utcnow()
        
        past = []
        future = []
        for cp in prev_ctx['checkpoints']:
            # Extract date from checkpoint
            date_match = re.match(r'(\d{1,2})/(\d{1,2})', cp)
            if date_match:
                try:
                    m, d = int(date_match.group(1)), int(date_match.group(2))
                    cp_dt = datetime(today_dt.year, m, d)
                    if cp_dt.date() <= today_dt.date():
                        past.append(cp)
                    else:
                        future.append(cp)
                except:
                    future.append(cp)
            else:
                future.append(cp)
        
        if past:
            parts.append(f'\n昨天提到但已發生的事件（必須回訪結果）:')
            for cp in past:
                parts.append(f'  - {cp} → 結果如何？寫一句交代')
            parts.append(f'回訪放在開頭或矛盾分析段，不要忽略')
        if future:
            parts.append(f'\n昨天提到的未來事件（仍待觀察，可帶入今天的關鍵節點）:')
            for cp in future:
                parts.append(f'  - {cp}')
    
    # Ticker count change
    if prev_ctx.get('ticker_count'):
        parts.append(f'\n昨天追蹤 {prev_ctx["ticker_count"]} 檔。如果今天追蹤數量不同，必須說明原因')
        parts.append(f'例如：「今天聚焦 13 檔核心持股（vs 昨天 {prev_ctx["ticker_count"]} 檔全覽）」')
    
    # Options expiration
    opex = detect_options_expiration(today_str)
    if opex:
        label = '四巫日' if opex == 'quad_witching' else '月度選擇權到期日'
        parts.append(f'\n⚠️ 今天是{label}！')
        parts.append(f'成交量會因到期部位調整而放大，不能直接當買盤/賣盤解讀')
        parts.append(f'必須在開頭就提醒，不要埋到後面才說「量能訊號要打折」')
    
    # Yesterday is options expiration (data we're writing about)
    # The article date might be for yesterday's trading data
    prev_trading = prev_ctx.get('prev_date', '')
    if prev_trading:
        opex_prev = detect_options_expiration(prev_trading)
        if opex_prev:
            label = '四巫日' if opex_prev == 'quad_witching' else '月度選擇權到期日'
            parts.append(f'\n⚠️ 昨天 ({prev_trading}) 是{label}！')
            parts.append(f'昨天的成交量因到期部位調整而放大，分析量能時必須在開頭提醒讀者')
    
    if len(parts) > 1:
        return '\n'.join(parts)
    return ''


def generate_narrative(context, contradictions, fmea_items, tracker, spc_data, volume_text='', prev_context=None):
    if not CLAUDE_API_KEY:
        return None
    
    if prev_context is None:
        prev_context = {}
    
    stories_text = ''
    for i, s in enumerate(context['stories'], 1):
        stories_text += f"\n--- 故事 {i} ---\n"
        stories_text += f"標題: {s.get('title', '')}\n"
        stories_text += f"詳情: {s.get('detail', '')}\n"
        data = s.get('data', {})
        if data.get('reason_headlines'):
            stories_text += f"新聞佐證: {'; '.join(data['reason_headlines'][:3])}\n"
        if data.get('reason_theme'):
            stories_text += f"主題: {data['reason_theme']}\n"
        if data.get('ticker'):
            stories_text += f"標的: {data['ticker']} 漲跌 {data.get('change', 0):+.1f}%\n"
    
    # Contradictions
    contra_text = ''
    if contradictions:
        contra_text = '\n'.join(f"  矛盾{i+1}: {c['desc']}" for i, c in enumerate(contradictions[:3]))
    
    # FMEA with actions
    fmea_text = ''
    for item in sorted(fmea_items, key=lambda x: x.get('rpn', 0), reverse=True)[:5]:
        rpn = item.get('rpn', 0)
        fid = item.get('id', '')
        name = item.get('name', item.get('failure_mode', ''))
        action = item.get('recommended_action', {})
        fmea_text += f"\n  {fid} RPN={rpn} {name}\n"
        if action:
            fmea_text += f"    處置: {action.get('action', '')}\n"
            for d in action.get('detail', [])[:2]:
                fmea_text += f"    - {d}\n"
            if action.get('stop_loss'):
                fmea_text += f"    停損: {action['stop_loss']}\n"
            if action.get('hedge'):
                fmea_text += f"    對沖: {action['hedge']}\n"
    
    # Followup tracker — filter stale nodes
    tracker_text = ''
    today_str = datetime.utcnow().strftime('%Y-%m-%d')
    nodes = tracker.get('nodes', [])
    nodes = filter_stale_tracker_nodes(
        [n for n in nodes if n.get('status') != 'completed'], today_str)
    upcoming = sorted(nodes, key=lambda x: x.get('deadline', '9999'))[:5]
    if upcoming:
        tracker_text = '\n'.join(
            f"  {n['deadline']} {n['topic']} (priority={n.get('priority','')}) {n.get('_status_note', '')}"
            for n in upcoming
        )
    
    # SPC text
    spc_text = ''
    for key, ind in spc_data.items():
        if isinstance(ind, dict) and ind.get('current'):
            status = ind.get('status', '')
            interp = ind.get('interpretation', {}).get(status, '')
            spc_text += f"  {ind.get('name', key)}: {ind['current']} (CL={ind.get('center_line')}, UCL={ind.get('ucl')}) {interp}\n"
    
    _, qt_text, _ = load_quality_tools()

    prompt = f"""你是 StockIQ 的品管工程分析師。用品質工程思維拆解市場異常。

=== 今日故事 ===
{stories_text}

=== 數據矛盾（這是你的文章主軸）===
{contra_text if contra_text else '(自行從數據中找出矛盾)'}

=== FMEA 風險矩陣（含處置建議）===
{fmea_text}

=== 近期追蹤節點 ===
{tracker_text}

=== SPC 管制圖 ===
{spc_text}

=== 情報背景 ===
{context['beats_summary']}
{context['signal_stats']}
共 {context['total_findings']} 條情報，{context['high_count']} 條重要。

=== 成交量與廣度（必須引用！）===
{volume_text if volume_text else '(成交量數據未取得，請在文中標明此缺漏)'}

=== 新聞×數據矛盾偵測 ===
如果上方有「今日新聞標題」和「記者發現但新聞沒報（盲區）」，
這些是重要的矛盾線索：
- 新聞說漲但實際跌 → 為什麼？
- 記者發現異動但新聞沒報 → 市場還沒注意到的事
- 新聞的敘事 vs 實際價格走勢不一致 → 矛盾的核心
優先用這些矛盾作為文章主軸。

=== 品質工具數據 ===
{qt_text}

{_build_series_context(prev_context, today_str)}

=== 文章結構（嚴格按順序，每段必備）===

1. 核心判斷（1-3句，直接亮底牌。必須包含矛盾：「X 但是 Y」）
   必須包含三個數字：VIX 變化量（從X到Y）、成交量 vs 均量比、漲跌比或分散度

2. 📌 今天該做什麼（3條，放綠色框裡）
   用 <div class="qt-box qt-action"><div class="qt-label">📌 今天該做什麼</div><ol>...</ol></div>
   每條 = 動詞開頭 + 具體日期/條件

3. 矛盾分析（這是文章的核心。找出今天最大的矛盾，用因果鏈解釋為什麼矛盾）
   必須有量能數據（成交量 vs 20日均量，區分有量漲/無量漲）和分散度（幾漲幾跌）

4. 📍 StockIQ 判斷（必備！用紫色框，不能省略）
   用 <div class="qt-box qt-verdict"><div class="qt-label">📍 StockIQ 判斷</div>...</div>
   必須包含：
   - 一句結論（「我們認為 X，因為 Y」）→ 用 <p class="verdict-conclusion"> 包
   - 失效條件（「如果看到 Z，代表這個判斷錯了」）→ 用 <p class="verdict-fail"> 包
   - 驗證窗口（幾天/幾週內會知道對錯）
   ❌ 禁止：「待觀察」「可能漲也可能跌」「信心中低」→ 這些是迴避不是判斷

5. 品質工具分析（至少用 3 種工具，用 div class="qt-box qt-spc/qt-fmea/qt-bcg/qt-vc" 包裝）
   - SPC: 指標在管制圖的位置 + 趨勢
   - FMEA: 引用 RPN + 失效模式 + 查核點

5. 🎯 投資人行動（每個 FMEA 後面跟一個，用 div class="qt-box qt-action"）
   - 持有 X → 該怎麼做
   - <div class="stop">🛑 停損: 具體條件</div>
   - <div class="hedge">🛡️ 對沖: 具體方式</div>

6. 劇本（Bull + Bear，用 div class="scenario-box bull/bear"）
   <div class="scenario-box bull"><div class="s-label">劇本 A: ...</div><p>→ 條件1<br>→ 條件2</p></div>

7. 投資人 SOP（用 div class="qt-box qt-action"）
   - RPN 操作框架 (>200紅/150-200橙/100-150黃/<100灰)
   - 近期關鍵節點（從追蹤清單帶入具體日期）
   - 末尾: ⚠️ 免責聲明

8. 信心等級（用 div class="confidence"）
   <div class="confidence">
     <div class="c-row"><span class="c-label">信心等級</span><span class="c-val">🔍/📊/💭</span></div>
     (每個品質工具結論一行)
     <div class="c-row"><span class="c-label">驗證窗口</span><span class="c-val">X天 (事件)</span></div>
   </div>

=== 價格來源說明 ===
所有價格使用 **正規交易時段收盤價**（美東 16:00 ET），不含盤後/盤前/24小時交易價格。
yfinance history() 回傳的是正規時段數據。如果新聞提到盤後走勢，可以提及但要標明「盤後」。

=== 風格 ===
- 品管工程師跟懂股票的朋友解釋異常報告
- 段落短（2-4句），數字用 <strong>
- 一篇一主題，相關的放，不相關的不放
- 800-1500 字
- 純 HTML，不要 DOCTYPE/head

=== 因果鏈規則（最重要）===
- 每個 "A 導致 B" 必須有傳導機制（怎麼從 A 到 B？）
- 找不到傳導機制 = 兩件獨立的事，不要硬連
- 不要猜原因。如果不確定為什麼，寫 "原因待查證"
- 兩件事同時發生 ≠ 因果。要有來源。
- 新聞來源用 <small> 標籤引用

=== 個股新聞驗證規則（必須遵守）===
- 每檔漲跌幅 >2% 的個股，必須用上方新聞標題確認下跌/上漲的原因
- 如果新聞有提到該股票：引用新聞來源，說明市場共識是什麼
- 如果新聞沒有提到：標明「新聞未報導」，這本身就是一個盲區信號
- 禁止用純技術面（RSI/均線）解釋大跌——先查新聞有沒有基本面事件
- 對照組驗證：如果說「A 因為 X 而跌」，檢查同行業的 B 是否也跌。
  如果 B 沒跌，X 可能不是真正原因（例：MU 跌但 SNDK 沒跌 → 問題不在 NAND）

=== 發佈前檢查清單（違反任何一條 = 重寫）===
1. 標題承諾 = 內文事實：標題說「反彈」→ 文中必須有反彈數據。標題跟內文矛盾，讀者第一秒就走。
2. SPY (~$697) 是 ETF 價格，S&P 500 (~6,900) 是指數。兩個不能混用。關鍵價位（支撐/壓力）必須用同一個來源的當日收盤值，SPY 和 S&P 指數之間的換算比大約是 1:10（SPY $697 ≈ 指數 6,970）。如果你提到支撐 6,910 然後又說現價 6,900，6,900 < 6,910 意味支撐已破，不能說「還沒破」。
3. 日期和星期必須正確。日曆參考：{_make_calendar_ref()}
   寫錯星期幾 = 信任歸零。週末不是交易日。
4. 查證後寫結果，不寫過程：「12/17 和 12/18 兩個日期，以公司公告為準」是系統語。查完寫一個就好。
5. VIX 只留一個收盤值。兩個讀數之間的校正推理不該面對讀者。
6. 行動建議不寫具體 %：「減碼 50%」「倉位 20%」跟免責聲明矛盾。用「逐步」「適度」「在自己可承受範圍」。
7. 結尾不能截斷：每個段落、每個句子必須完整。逗號後面一定有下文。免責聲明必須在最後。FMEA/表格不能排在免責聲明之後。
8. 不要把「資料備註」或數據不一致說明印在文章裡。查完再發。
9. 時區：美股事件寫「美東 X/X 盤後（台北 X/X+1 清晨）」，台股事件寫「台北 X/X」。讀者在台灣，不能假設他們知道美東時間。
10. FMEA 數字要附來源和日期：CoreWeave 殖利率 → 標出報導來源和日期。CapEx 缺口 → 標出推算來源。RPN 拆 S×O×D 讓新讀者理解。
11. 關鍵節點和行動清單只列未來事件。今天是 {today_str}，已經過的日期不要列為待辦。如果是剛過的事件，改寫為「結果：XX」。
12. 標題提到的每支股票，內文必須有漲跌幅。標題寫 NVDA、AMD，讀者點進來找這兩支的數字，找不到就走。
13. 分散度 vs 族群分歧：「電力 +6.5% vs 設備 -3.2%」是兩個族群的方向分歧，不是分散度（dispersion）。分散度 = 個股漲跌的標準差。兩個詞不能混用。
14. 行動項叫讀者盯的數據，文中必須先給。叫人盯 VST 量能，前面就要有 VST 量能數字。自己沒提供的數據不要叫讀者盯。
15. 比較兩個族群時標明口徑：單檔最強 vs 單檔最弱（差距最大）、還是族群平均 vs 族群平均（差距較小）。挑極端會放大分歧感，兩種都給最誠實。
16. 均線等技術指標標明來源（Yahoo Finance），精確到分的數字給 ±0.5% 容忍帶。不要把 $0.07 的差距當成「剛好」或「沒站穩」的結論。連續 2-3 天站穩才算。
17. 劇本給機率就要給更新條件：什麼數據出來後調升/調降、調到多少。沒有更新條件的機率只是裝飾。
18. 回訪必須逐項結算：昨天給了劇本 A/B/C + 機率，今天每個劇本都要判「觸發/未觸發/失敗」，不能只講中的那個。昨天定的判準（價位、百分比門檻）今天要照用，不能換標準。「方向對但判準未觸發」≠「兌現」。
19. 台股用中文名：台達電不寫 Delta，聯發科不寫 MediaTek。代碼可以附，但名稱用讀者習慣的。
20. 推測 vs 數據要分開：「外資停損」是推測，「外資賣超 158 億」是數據。推測可以寫但要標明，不能跟數據混在一起讓讀者以為都是事實。

=== 禁止 ===
{', '.join(BANNED_WORDS)}
不要列清單式分類報表。不要流水帳。不要「首先/其次/再者」。
不要放任何內部備註、用戶原始訊息、截圖說明、資料備註。

=== 圖表標記 ===
在你覺得該放圖表的位置寫標記（我會自動替換成SVG圖表）：
  [CHART:performance] — 漲跌幅比較圖（放在開頭附近）
  [CHART:supply_chain] — 供應鏈熱力圖（放在供應鏈分析段）
  [CHART:vix] — VIX SPC管制圖（放在SPC分析段）
  [CHART:rpn] — FMEA RPN長條圖（放在FMEA段）
圖表要穿插在文章裡，不要集中放。每張圖放在最相關的分析段落旁邊。
不要只列數字不解釋因果。每個數字都要有「所以呢？」"""

    try:
        import requests as req_lib
        headers = {
            'x-api-key': CLAUDE_API_KEY,
            'content-type': 'application/json',
            'anthropic-version': '2023-06-01',
        }
        payload = {
            'model': 'claude-sonnet-5-5',
            'max_tokens': 8000,
            'messages': [{'role': 'user', 'content': prompt}],
        }
        r = req_lib.post('https://api.anthropic.com/v1/messages',
                        headers=headers, json=payload, timeout=90)
        if r.status_code == 200:
            resp_data = r.json()
            text = ''
            for block in resp_data.get('content', []):
                if isinstance(block, dict) and block.get('type') == 'text':
                    text += block.get('text', '')
            text = text.strip()
            stop = resp_data.get('stop_reason', '')
            if stop == 'max_tokens':
                print(f'  ⚠️ Claude hit max_tokens — article may be truncated')
            text = re.sub(r'^```html?\s*', '', text)
            text = re.sub(r'\s*```$', '', text)
            for word in BANNED_WORDS:
                if word in text:
                    text = text.replace(word, '')
            # Sanity check: must be HTML, not Claude's conversational response
            if not re.search(r'<(div|p|h[1-3]|ol|ul)\b', text):
                print(f'  ❌ Claude 回傳的不是 HTML，可能是對話回覆')
                print(f'    前 200 字: {text[:200]}')
                return None
            # Check for Claude refusal/meta-commentary
            refusal_markers = ['我沒有收到', '無法補段落', '請把完整原文', '原文:」後面是空白', '沒有原文就硬寫']
            if any(m in text for m in refusal_markers):
                print(f'  ❌ Claude 回傳的是拒絕/說明文字，不是文章')
                return None
            
            # Completeness check: must have FMEA + scenarios + SOP
            missing = []
            if 'qt-verdict' not in text and '我們認為' not in text: missing.append('StockIQ判斷')
            if 'qt-fmea' not in text and 'FMEA' not in text: missing.append('FMEA')
            if 'scenario-box' not in text and '劇本' not in text: missing.append('劇本')
            if '關鍵節點' not in text and 'SOP' not in text and '近期' not in text: missing.append('SOP')
            if 'confidence' not in text and '信心等級' not in text: missing.append('信心等級')
            if missing:
                print(f'  ⚠️ 文章缺少: {", ".join(missing)} — 要求補完')
                # Ask Claude to complete the missing sections
                complete_prompt = f"""以下文章缺少必要段落，請補上缺少的部分，然後回傳【完整文章】（包含原有內容+補上的部分）。

缺少: {', '.join(missing)}

原文:
{text}

請補上:
- FMEA 風險矩陣（引用 RPN + 查核點）+ 投資人行動
- 劇本 A（牛）和劇本 B（熊），各有 2-3 個查核條件
- 投資人 SOP（RPN 框架 + 近期關鍵節點日期+星期）
- 信心等級（分項打分）
- 不要重複已有的內容，插入在 SPC 後面、免責聲明前面
- 純 HTML，不要 ``` 標記"""
                try:
                    payload2 = {
                        'model': 'claude-sonnet-5-5',
                        'max_tokens': 6000,
                        'messages': [{'role': 'user', 'content': complete_prompt}],
                    }
                    r2 = req_lib.post('https://api.anthropic.com/v1/messages',
                                    headers=headers, json=payload2, timeout=90)
                    if r2.status_code == 200:
                        completed = ''
                        for block in r2.json().get('content', []):
                            if isinstance(block, dict) and block.get('type') == 'text':
                                completed += block.get('text', '')
                        completed = completed.strip()
                        completed = re.sub(r'^```html?\s*', '', completed)
                        completed = re.sub(r'\s*```$', '', completed)
                        # Must contain actual HTML structure AND no refusal markers
                        is_html = bool(re.search(r'<(div|p|h[1-3])\b', completed))
                        has_structure = ('qt-fmea' in completed or 'scenario-box' in completed) and is_html
                        has_refusal = any(m in completed for m in refusal_markers)
                        if has_structure and not has_refusal:
                            text = completed
                            print(f'  ✅ 補完成功')
                        else:
                            print(f'  ⚠️ 補完回應不合格 (html={is_html}, structure={has_structure}, refusal={has_refusal})')
                            print(f'    前 150 字: {completed[:150]}')
                except Exception as e2:
                    print(f'  ⚠️ 補完失敗: {e2}')
            return text
        else:
            print(f"  ⚠️ Claude API {r.status_code}: {r.text[:200]}")
    except Exception as e:
        print(f"  ⚠️ Claude error: {e}")
    return None


# ============================================================
# QA auto-fix loop
# ============================================================

def qa_auto_fix(body_html, title, max_retries=2):
    """Run QA, if < 90 feed failures to Claude for auto-fix, repeat."""
    from article_qa import ArticleQA
    
    for attempt in range(max_retries + 1):
        qa = ArticleQA(body_html, title=title)
        qa_score, qa_results = qa.run()
        
        label = f'(round {attempt+1})' if attempt > 0 else ''
        print(f'  📋 QA gate {label}: {qa_score}/100')
        
        failures = []
        for r in qa_results:
            if r['status'] == '❌':
                print(f'    ❌ [{r["category"]}] {r["issue"]}')
                failures.append(f'❌ {r["category"]}: {r["issue"]}' + 
                              (f' → {r["suggestion"]}' if r.get('suggestion') else ''))
            elif r['status'] == '⚠️':
                print(f'    ⚠️ [{r["category"]}] {r["issue"]}')
                if r.get('deduct', 0) >= 5:
                    failures.append(f'⚠️ {r["category"]}: {r["issue"]}' +
                                  (f' → {r["suggestion"]}' if r.get('suggestion') else ''))
        
        if qa_score >= 90 or not failures or attempt >= max_retries:
            if qa_score < 90 and attempt >= max_retries:
                print(f'  ⚠️ QA {qa_score}/100 after {max_retries} fix attempts — publishing with warnings')
            break
        
        if not CLAUDE_API_KEY:
            print(f'  ⚠️ No API key for auto-fix')
            break
        
        print(f'  🔧 Auto-fixing {len(failures)} issues...')
        
        fix_prompt = f"""以下是一篇已寫好的 StockIQ 市場分析文章。品質檢查發現了問題，請修正後回傳完整 HTML。

=== 目前標題 ===
{title}

=== 目前文章 HTML ===
{body_html}

=== QA 發現的問題（必須全部修正）===
{chr(10).join(failures)}

=== 修正規則 ===
1. 只修有問題的部分，不要改變文章結構和好的內容
2. 標題如果跟內文矛盾，改標題讓它跟內文一致
3. SPY (~$697) 是 ETF，S&P 500 (~6,900) 是指數，不能混用
4. 日期必須是交易日（週一到週五）
5. 系統內部語言（「來源日期不一致」「兩個讀數」「資料備註」）必須刪掉或改寫成讀者語言
6. 行動建議不寫具體 %，用「適度」「逐步」「在自己可承受範圍」
7. 每個句子必須完整，不能截斷
8. 回傳格式：第一行是修正後的標題（純文字），然後空一行，然後是完整 HTML body

不要加 ```html 標記。不要解釋修改了什麼。直接回傳。"""

        try:
            import requests as req_lib
            headers = {
                'x-api-key': CLAUDE_API_KEY,
                'content-type': 'application/json',
                'anthropic-version': '2023-06-01',
            }
            payload = {
                'model': 'claude-sonnet-5-5',
                'max_tokens': 6000,
                'messages': [{'role': 'user', 'content': fix_prompt}],
            }
            r = req_lib.post('https://api.anthropic.com/v1/messages',
                            headers=headers, json=payload, timeout=90)
            if r.status_code == 200:
                resp_data = r.json()
                fixed = ''
                for block in resp_data.get('content', []):
                    if isinstance(block, dict) and block.get('type') == 'text':
                        fixed += block.get('text', '')
                fixed = fixed.strip()
                fixed = re.sub(r'^```html?\s*', '', fixed)
                fixed = re.sub(r'\s*```$', '', fixed)
                
                # Parse: first line = title, then blank, then HTML
                lines = fixed.split('\n', 2)
                if len(lines) >= 3:
                    new_title = lines[0].strip()
                    new_body = lines[2].strip() if lines[2].strip() else fixed
                    # Sanity: new body should still have HTML tags
                    if '<div' in new_body or '<p' in new_body:
                        title = new_title
                        body_html = new_body
                        for word in BANNED_WORDS:
                            if word in body_html:
                                body_html = body_html.replace(word, '')
                        print(f'  ✅ Auto-fix applied, new title: {title[:50]}')
                    else:
                        print(f'  ⚠️ Auto-fix response has no HTML, skipping')
                        break
                else:
                    print(f'  ⚠️ Auto-fix response format unexpected, skipping')
                    break
            else:
                print(f'  ⚠️ Auto-fix API error: {r.status_code}')
                break
        except Exception as e:
            print(f'  ⚠️ Auto-fix error: {e}')
            break
    
    return qa_score, body_html, title


# ============================================================
# Fallback narrative (when Claude unavailable)
# ============================================================

def build_fallback_narrative(stories, context, contradictions, fmea_items, tracker, spc_data, findings):
    """Build a structured narrative WITHOUT Claude that still follows the SOP."""
    parts = []
    
    # 1. Core judgment with contradiction
    if contradictions:
        c = contradictions[0]
        parts.append(f'<p><strong>核心判斷：{c["desc"]}。這不是隨機波動 — 數據在告訴我們供應鏈的定價邏輯正在改變。</strong></p>')
    elif stories:
        s = stories[0]
        parts.append(f'<p><strong>核心判斷：{s.get("title", "")}。信心等級：🔍待驗證 — 需要更多數據確認。</strong></p>')
    
    # 2. Action items (from tracker)
    nodes = tracker.get('nodes', [])
    upcoming = sorted([n for n in nodes if n.get('status') != 'completed'],
                     key=lambda x: x.get('deadline', '9999'))[:3]
    
    parts.append('<div class="qt-box qt-action">')
    parts.append('<div class="qt-label">📌 今天該做什麼</div>')
    parts.append('<ol style="margin:8px 0 0;color:#374151;font-size:14px">')
    if upcoming:
        for n in upcoming[:3]:
            act = n.get('investor_action', {})
            pos = act.get('position', f"追蹤 {n['topic']}")
            parts.append(f'<li><strong>{n["deadline"]}</strong> {n["topic"]} — {pos}</li>')
    else:
        parts.append('<li>查看 FMEA 風險矩陣中即將到期的查核點</li>')
        parts.append('<li>觀察供應鏈各層漲跌是否有方向性一致</li>')
        parts.append('<li>確認 VIX 是否回到管制線以內</li>')
    parts.append('</ol></div>')
    
    # 3. Contradiction analysis
    if contradictions:
        parts.append('<h2>矛盾分析</h2>')
        for c in contradictions[:2]:
            parts.append(f'<p><strong>{c["desc"]}</strong></p>')
            if c['type'] == 'stocks_up_vix_up':
                parts.append('<p>股價上漲但恐慌指數沒降 — 代表這波反彈的資金不信任自己。可能是空頭回補或技術反彈，不是趨勢轉折。要確認需要看量能是否持續。</p>')
            elif c['type'] == 'same_layer_diverge':
                parts.append(f'<p>同一層的公司走勢分歧 — 市場在重新評估個股基本面，不是板塊性買賣。贏家和輸家的差異在哪？看毛利結構和客戶集中度。</p>')
            elif c['type'] == 'uniform_up':
                parts.append('<p>全面反彈但需要分辨是技術性反彈（超跌回彈）還是基本面改善。看成交量和 VIX 是否同步下降。</p>')
            elif c['type'] == 'uniform_down':
                parts.append('<p>全面下跌時要區分恐慌性拋售（VIX 飆升、相關性趨近 1）和理性重定價（個股跌幅與基本面相關）。</p>')
    
    # 4. Evidence chain with stories
    if stories:
        parts.append('<h2>證據鏈</h2>')
        for s in stories[:3]:
            title = s.get('title', '')
            detail = s.get('detail', '').replace('\n', ' ').strip()
            data = s.get('data', {})
            headlines = data.get('reason_headlines', [])
            ticker = data.get('ticker', '')
            change = data.get('change', 0)
            
            parts.append(f'<p><strong>{title}</strong></p>')
            if detail and len(detail) > 20:
                parts.append(f'<p>{detail[:400]}</p>')
            if headlines:
                parts.append(f'<p style="color:#64748b;font-size:13px">📰 {"; ".join(h for h in headlines[:2])}</p>')
    
    # 5. FMEA + Investor Actions (paired)
    if fmea_items:
        top_fmea = sorted(fmea_items, key=lambda x: x.get('rpn', 0), reverse=True)[:3]
        parts.append('<h2>風險矩陣 + 投資人行動</h2>')
        
        for item in top_fmea:
            rpn = item.get('rpn', 0)
            fid = item.get('id', '')
            name = item.get('name', item.get('failure_mode', ''))
            s_val = item.get('severity', item.get('S', 0))
            o_val = item.get('occurrence', item.get('O', 0))
            d_val = item.get('detection', item.get('D', 0))
            
            parts.append('<div class="qt-box qt-fmea">')
            parts.append(f'<div class="qt-label">⚠️ FMEA — {name}</div>')
            parts.append(f'<p>{fid} ｜ S={s_val} × O={o_val} × D={d_val} ｜ <strong>RPN={rpn}</strong></p>')
            parts.append('</div>')
            
            # Paired investor action
            action = item.get('recommended_action', {})
            if action:
                parts.append('<div class="qt-box qt-action">')
                parts.append(f'<div class="qt-label">🎯 投資人行動 — {action.get("action", "")}</div>')
                parts.append('<ul>')
                for d in action.get('detail', [])[:4]:
                    parts.append(f'<li>{d}</li>')
                parts.append('</ul>')
                if action.get('stop_loss'):
                    parts.append(f'<div class="stop">🛑 停損: {action["stop_loss"]}</div>')
                if action.get('hedge'):
                    parts.append(f'<div class="hedge">🛡️ 對沖: {action["hedge"]}</div>')
                parts.append('</div>')
    
    # 6. SPC
    if spc_data:
        vix = spc_data.get('vix', {})
        if isinstance(vix, dict) and vix.get('current'):
            parts.append('<div class="qt-box qt-spc">')
            parts.append('<div class="qt-label">📊 SPC 管制圖 — VIX 恐慌指數</div>')
            current = vix['current']
            center = vix.get('center_line', 20)
            ucl = vix.get('ucl', 35)
            pct = (current - center) / (ucl - center) * 100 if ucl != center else 0
            status = '🔴 超出管制線' if current > ucl else f'🟡 偏高 (UCL 的 {pct:.0f}%)' if current > center else '🟢 管制內'
            parts.append(f'<p>當前 <strong>{current}</strong> ｜ 中心線 {center} ｜ UCL {ucl} ｜ {status}</p>')
            parts.append('</div>')
    
    # 7. Scenarios
    parts.append('<h2>劇本</h2>')
    
    if stories:
        s = stories[0]
        ticker = s.get('data', {}).get('ticker', '市場')
        change = s.get('data', {}).get('change', 0)
        
        parts.append('<div class="scenario-box bull">')
        parts.append(f'<div class="s-label">劇本 A：反彈延續</div>')
        parts.append(f'<p>→ 後續數據確認基本面未惡化<br>')
        parts.append(f'→ VIX 回落至 {spc_data.get("vix", {}).get("center_line", 20) if isinstance(spc_data.get("vix"), dict) else 20} 以下<br>')
        parts.append(f'→ 成交量持續放大 → 趨勢確認</p>')
        parts.append('</div>')
        
        parts.append('<div class="scenario-box bear">')
        parts.append(f'<div class="s-label">劇本 B：技術反彈後續跌</div>')
        parts.append(f'<p>→ 反彈無量 → 空頭回補結束<br>')
        parts.append(f'→ FMEA 查核點驗證失敗 → 風險升高<br>')
        parts.append(f'→ VIX 再突破 → 新一輪拋壓</p>')
        parts.append('</div>')
    
    # 8. Investor SOP
    parts.append('<h2>投資人 SOP</h2>')
    parts.append('<div class="qt-box qt-action">')
    parts.append('<div class="qt-label">📋 根據 RPN 的操作框架</div>')
    parts.append('<ul>')
    parts.append('<li><strong>RPN &gt; 200（紅色）</strong>→ 減少該風險的集中曝險</li>')
    parts.append('<li><strong>RPN 150-200（橙色）</strong>→ 設定停損條件，理解風險但不必恐慌</li>')
    parts.append('<li><strong>RPN 100-150（黃色）</strong>→ 檢查持股敏感度，考慮分散</li>')
    parts.append('<li><strong>RPN &lt; 100（灰色）</strong>→ 長期觀察，保留現金</li>')
    parts.append('</ul></div>')
    
    if upcoming:
        parts.append('<div class="qt-box qt-action">')
        parts.append('<div class="qt-label">📋 近期關鍵節點</div>')
        parts.append('<ul>')
        for n in sorted([nn for nn in nodes if nn.get('status') != 'completed'],
                       key=lambda x: x.get('deadline', '9999'))[:5]:
            act = n.get('investor_action', {})
            bull = act.get('if_bull', '')
            bear = act.get('if_bear', '')
            line = f'<strong>{n["deadline"]} {n["topic"]}</strong>'
            if bull and bear:
                line += f' → Bull: {bull[:30]} / Bear: {bear[:30]}'
            parts.append(f'<li>{line}</li>')
        parts.append('</ul>')
        parts.append('<p style="margin-top:8px;font-size:12px;color:#64748b">⚠️ 以上為品質工程分析框架的應用，非個別投資建議。每個人的風險承受度、資金規模、持有成本不同。</p>')
        parts.append('</div>')
    
    # 9. Confidence card
    parts.append('<div class="confidence">')
    parts.append('<div class="c-row"><span class="c-label">信心等級</span><span class="c-val">🔍 待驗證</span></div>')
    if spc_data and isinstance(spc_data.get('vix'), dict):
        v = spc_data['vix']
        parts.append(f'<div class="c-row"><span class="c-label">SPC</span><span class="c-val">VIX {v.get("current", "?")} (CL={v.get("center_line", "?")}, UCL={v.get("ucl", "?")})</span></div>')
    if fmea_items:
        top = sorted(fmea_items, key=lambda x: x.get('rpn', 0), reverse=True)[0]
        parts.append(f'<div class="c-row"><span class="c-label">FMEA 最高</span><span class="c-val">{top.get("id", "")} RPN={top.get("rpn", 0)}</span></div>')
    if upcoming:
        n = upcoming[0]
        parts.append(f'<div class="c-row"><span class="c-label">驗證窗口</span><span class="c-val">{n["deadline"]} ({n["topic"]})</span></div>')
    parts.append('</div>')
    
    return '\n'.join(parts)


# ============================================================
# Quality gate
# ============================================================

def quality_gate(html_body):
    checks = {
        'has_core_judgment': '核心判斷' in html_body or ('<strong>' in html_body[:500] and ('但' in html_body[:500] or '矛盾' in html_body[:800])),
        'has_action_items': '今天該做什麼' in html_body or '📌' in html_body,
        'has_fmea': 'FMEA' in html_body or 'RPN' in html_body,
        'has_investor_action': '投資人行動' in html_body or '🎯' in html_body,
        'has_scenarios': '劇本' in html_body,
        'has_sop': '投資人 SOP' in html_body or 'RPN 的操作框架' in html_body or 'SOP' in html_body,
        'has_confidence': '信心等級' in html_body or '信心' in html_body,
        'has_disclaimer': '不構成投資建議' in html_body or '非個別投資建議' in html_body,
        'no_banned': not any(w in html_body for w in BANNED_WORDS[:10]),
        'min_length': len(html_body) > 2000,
    }
    score = sum(checks.values()) / len(checks) * 100
    failed = [k for k, v in checks.items() if not v]
    return score, failed


# ============================================================
# HTML wrapper
# ============================================================

def wrap_html(date_str, title, body_html, charts_html, stats):
    # Strip HTML comments (editorial notes should never reach published version)
    body_html = re.sub(r'<!--.*?-->', '', body_html, flags=re.DOTALL)
    
    # Strip editorial prefixes from title
    for prefix in ['修正後標題：', '修正後標題:', '原始標題：', '原始標題:']:
        if title.startswith(prefix):
            title = title[len(prefix):].strip()
    
    weekdays = ['週一', '週二', '週三', '週四', '週五', '週六', '週日']
    try:
        dt = datetime.strptime(date_str, '%Y-%m-%d')
        weekday = weekdays[dt.weekday()]
    except:
        weekday = ''

    return f'''<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title} — StockIQ</title>
<meta name="description" content="{title}">
<link rel="canonical" href="https://stockiq.tw/blog/{date_str}-pulse.html">
<meta property="og:title" content="{title}">
<meta property="og:type" content="article">
<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-5306345121020754" crossorigin="anonymous"></script>
<script type="application/ld+json">
{{
  "@context": "https://schema.org",
  "@type": "Article",
  "headline": "{title}",
  "datePublished": "{date_str}",
  "author": {{"@type": "Organization", "name": "StockIQ Research"}},
  "publisher": {{"@type": "Organization", "name": "StockIQ", "url": "https://stockiq.tw"}}
}}
</script>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:"Noto Sans TC","PingFang TC",-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;background:#f8f9fa;color:#1a1a2e;line-height:1.8;font-size:16px}}
.topnav{{background:#1e1b4b;padding:12px 20px;text-align:center}}
.topnav a{{color:#c7d2fe;text-decoration:none;font-size:13px;margin:0 10px}}
.topnav .brand{{color:white;font-weight:800;font-size:17px}}
.wrap{{max-width:720px;margin:0 auto;padding:24px 16px}}
article{{background:white;padding:32px 28px;border-radius:10px;box-shadow:0 1px 4px rgba(0,0,0,.06)}}
h1{{font-size:22px;font-weight:900;color:#1a1a2e;line-height:1.4;margin:0 0 8px}}
.meta{{color:#6b7280;font-size:13px;margin:0 0 20px;padding:0 0 14px;border-bottom:1px solid #e5e7eb}}
h2{{font-size:17px;font-weight:800;color:#1e1b4b;margin:28px 0 10px}}
p{{margin:0 0 14px;color:#374151}}
strong{{color:#1e1b4b}}
ul,ol{{margin:8px 0 14px 20px}}
li{{margin:4px 0;color:#374151;font-size:14px}}
blockquote{{border-left:3px solid #6366f1;padding:10px 16px;margin:14px 0;background:#f8fafc;color:#475569;border-radius:0 6px 6px 0;font-size:14px}}
.stats-bar{{display:flex;gap:12px;flex-wrap:wrap;margin:0 0 16px;font-size:12px;color:#6b7280}}
.stats-bar span{{background:#f1f5f9;padding:3px 10px;border-radius:12px}}
.disclaimer{{background:#f8fafc;border:1px solid #e5e7eb;padding:12px;border-radius:8px;font-size:12px;margin:24px 0 0;color:#6b7280;text-align:center}}
.footer-nav{{text-align:center;padding:20px 0;font-size:13px}}
.footer-nav a{{color:#6366f1;margin:0 10px;text-decoration:none}}
/* Chart styles */
.chart-container{{margin:16px 0;text-align:center}}
.chart-title{{font-size:13px;font-weight:700;color:#1e293b;margin-bottom:8px}}
/* Quality tool boxes */
.qt-box{{border-radius:10px;padding:14px 18px;margin:14px 0;font-size:13px}}
.qt-spc{{background:#fef3c7;border:1px solid #fcd34d}}
.qt-spc .qt-label{{color:#92400e;font-weight:700}}
.qt-fmea{{background:#fee2e2;border:1px solid #fca5a5}}
.qt-fmea .qt-label{{color:#991b1b;font-weight:700}}
.qt-action{{background:#f0fdf4;border:1px solid #86efac}}
.qt-action .qt-label{{color:#166534;font-weight:700}}
.qt-action ul{{margin:6px 0 0 16px;padding:0}}.qt-action li{{margin:4px 0;color:#374151}}
.qt-action .stop{{color:#dc2626;font-weight:600;margin-top:8px}}
.qt-action .hedge{{color:#2563eb;font-weight:600;margin-top:4px}}
.qt-verdict{{background:#eef2ff;border:2px solid #6366f1;position:relative}}
.qt-verdict .qt-label{{color:#4f46e5;font-weight:800;font-size:14px}}
.qt-verdict .verdict-conclusion{{font-size:16px;font-weight:700;color:#1e1b4b;margin:8px 0}}
.qt-verdict .verdict-fail{{font-size:12px;color:#6b7280;margin-top:6px;padding-top:6px;border-top:1px solid #c7d2fe}}
.qt-bcg{{background:#dbeafe;border:1px solid #93c5fd}}
.qt-bcg .qt-label{{color:#1e40af;font-weight:700}}
.qt-vc{{background:#f0fdf4;border:1px solid #86efac}}
.qt-vc .qt-label{{color:#166534;font-weight:700}}
/* Scenario boxes */
.scenario-box{{background:#f9fafb;border:1px solid #e5e7eb;border-radius:10px;padding:14px 18px;margin:10px 0}}
.scenario-box .s-label{{font-size:12px;font-weight:700;border-radius:4px;padding:2px 8px;display:inline-block;margin-bottom:6px}}
.scenario-box.bull .s-label{{background:#f0fdf4;color:#16a34a}}
.scenario-box.bear .s-label{{background:#fef2f2;color:#dc2626}}
.scenario-box p{{font-size:13px;margin:0;color:#4b5563}}
/* Confidence card */
.confidence{{background:#eef2ff;border:1px solid #c7d2fe;border-radius:10px;padding:14px 18px;margin-top:20px}}
.confidence .c-row{{display:flex;gap:8px;align-items:baseline;margin:3px 0;font-size:13px}}
.confidence .c-label{{color:#64748b;min-width:80px}}.confidence .c-val{{font-weight:600;color:#1e293b}}
@media(max-width:640px){{article{{padding:20px 16px}}h1{{font-size:19px}}.wrap{{padding:12px 8px}}}}
</style>
</head>
<body>
<nav class="topnav">
<a href="/" class="brand">📊 StockIQ</a>
<a href="/blog/">市場分析</a>
<a href="/research/">研究中心</a>
<a href="/">數據工具</a>
<a href="/tw/">台股版</a>
</nav>
<div class="wrap">
<article>
<h1>{title}</h1>
<div class="meta">StockIQ Research ｜ {date_str} {weekday}</div>
<div class="stats-bar">
<span>🔴 {stats['high']} 重要訊號</span>
<span>📋 {stats['total']} 條情報</span>
<span>🕐 {datetime.utcnow().strftime("%H:%M")} UTC</span>
</div>

{body_html}

<div class="disclaimer">⚠️ 本文由 StockIQ 情報系統自動生成，僅供研究參考，不構成投資建議。<br>
數據來源：Yahoo Finance、SEC EDGAR、Google News RSS。<a href="/blog/">更多分析 →</a></div>
</article>

<ins class="adsbygoogle" style="display:block;margin:20px 0" data-ad-client="ca-pub-5306345121020754" data-ad-slot="auto" data-ad-format="auto" data-full-width-responsive="true"></ins>
<script>(adsbygoogle = window.adsbygoogle || []).push({{}});</script>

<div class="footer-nav">
<a href="/blog/">← 更多分析</a><a href="/">數據工具</a><a href="/tw/">台股版</a>
</div>
</div>
</body>
</html>'''


def update_articles_json(date_str, title, filename, article_type='pulse'):
    articles_path = '/data/workspace/blog/articles.json'
    try:
        with open(articles_path) as f:
            articles = json.load(f)
    except:
        articles = []
    
    articles = [a for a in articles if a.get('file') != filename]
    articles.insert(0, {
        'file': filename,
        'title': title,
        'date': date_str,
        'type': article_type,
        'highlights': title.split('：')[-1][:40] if '：' in title else '',
    })
    articles = articles[:25]
    
    gh_put('blog/articles.json', json.dumps(articles, ensure_ascii=False, indent=2),
           f'articles.json: {date_str}')
    update_sitemap(date_str, filename)


def update_sitemap(date_str, filename):
    sitemap_path = '/data/workspace/sitemap.xml'
    try:
        with open(sitemap_path, 'r') as f:
            content = f.read()
        url = f'https://stockiq.tw/blog/{filename}'
        if url in content:
            return
        new_entry = f'  <url><loc>{url}</loc><lastmod>{date_str}</lastmod><changefreq>weekly</changefreq><priority>0.8</priority></url>'
        content = content.replace('</urlset>', new_entry + '\n</urlset>')
        with open(sitemap_path, 'w') as f:
            f.write(content)
    except:
        pass


# ============================================================
# Main
# ============================================================

def main():
    today = datetime.utcnow().strftime('%Y-%m-%d')
    print(f'📡 StockIQ Daily Pulse v3 — {today}')
    
    # Non-trading day guard (skip weekends unless --force)
    dt_today = datetime.strptime(today, '%Y-%m-%d')
    if dt_today.weekday() >= 5 and '--force' not in sys.argv:
        day_name = ['Mon','Tue','Wed','Thu','Fri','Sat','Sun'][dt_today.weekday()]
        print(f'  ⚠️ {today} is {day_name} — 非交易日，跳過生成')
        print(f'     (用 --force 強制生成)')
        return
    
    # Load all data sources
    findings = load_findings()
    if not findings:
        print('  ❌ No findings available')
        return
    
    us_signals, tw_signals = load_signals()
    fmea_items = load_fmea_with_actions()
    tracker = load_followup_tracker()
    spc_data, qt_text, bcg_data = load_quality_tools()
    
    print(f'  📋 {len(findings)} findings, FMEA={len(fmea_items)}, tracker={len(tracker.get("nodes", []))} nodes')
    
    # Pick stories and detect contradictions
    stories = pick_stories(findings)
    contradictions = detect_contradictions(findings, spc_data)
    context = build_story_context(stories, findings, us_signals, tw_signals)
    
    print(f'  🔍 {len(contradictions)} contradictions found')
    for c in contradictions[:3]:
        print(f'    → {c["desc"]}')
    
    # Identify big movers (|change| > 2%) for per-ticker news search
    big_movers = []
    for f in findings:
        chg = abs(f.get('change_pct') or f.get('change') or 0)
        ticker = (f.get('ticker') or f.get('symbol', '')).replace('^', '')
        if chg > 2.0 and ticker and ticker not in big_movers:
            big_movers.append(ticker)
    
    # Fetch news headlines for cross-referencing
    print(f'  📰 Fetching news headlines (big movers: {big_movers[:5]})...')
    try:
        news_headlines = fetch_news_headlines(big_movers=big_movers[:5])
        news_cross_ref = cross_reference_news_findings(news_headlines, findings)
        if news_headlines:
            print(f'  📰 {len(news_headlines)} headlines fetched')
            # Show per-ticker news found
            for ticker in big_movers[:5]:
                ticker_news = [h for h in news_headlines if ticker in h.get('query', '')]
                if ticker_news:
                    print(f'    {ticker}: {len(ticker_news)} articles')
                    for n in ticker_news[:2]:
                        print(f'      → {n["source"]}: {n["title"][:60]}')
        else:
            news_cross_ref = ''
    except Exception as e:
        print(f'  ⚠️ News fetch failed: {e}')
        news_cross_ref = ''

    # Fetch volume data for Claude
    print(f'  📊 Fetching volume data...')
    volume_text = fetch_volume_context(findings)
    if volume_text:
        vol_lines = [l for l in volume_text.split('\n') if l.strip() and not l.startswith('===')]
        print(f'  📊 Volume data: {len(vol_lines)} tickers')
    else:
        print(f'  ⚠️ No volume data available')

    # Append news cross-reference to volume text (both feed into Claude)
    if news_cross_ref:
        volume_text = (volume_text or '') + '\n\n' + news_cross_ref
    
    # Load previous article for series continuity
    prev_context = load_previous_article_context()
    
    # Generate SVG charts (for inline injection, not header dump)
    chart_chain = svg_supply_chain_heatmap(findings)
    chart_vix = svg_vix_spc(spc_data)
    chart_rpn = svg_rpn_bars(fmea_items)
    chart_perf = svg_performance_bars(findings)
    
    # Generate narrative
    narrative = generate_narrative(context, contradictions, fmea_items, tracker, spc_data, volume_text, prev_context)
    if narrative:
        print(f'  ✍️ Claude narrative: {len(narrative)} chars')
        body_html = narrative
    else:
        print(f'  📝 Fallback narrative (no Claude)')
        body_html = build_fallback_narrative(stories, context, contradictions, fmea_items, tracker, spc_data, findings)
    
    # Inject charts at relevant positions in body
    # If Claude placed [CHART:xxx] markers, replace them
    for marker, svg in [
        ('[CHART:supply_chain]', chart_chain),
        ('[CHART:vix]', chart_vix),
        ('[CHART:rpn]', chart_rpn),
        ('[CHART:performance]', chart_perf),
    ]:
        if svg:
            body_html = body_html.replace(marker, svg)
    
    # If no markers were placed, inject charts at logical points
    injected = sum(1 for s in [chart_chain, chart_vix, chart_rpn, chart_perf] if s and s in body_html)
    if injected == 0:
        # Inject performance chart after action items, supply chain after first h2
        inject_parts = []
        if chart_perf:
            inject_parts.append(chart_perf)
        if chart_chain:
            inject_parts.append(chart_chain)
        if inject_parts:
            # Insert after the first qt-action box
            insert_point = body_html.find('</div>', body_html.find('qt-action'))
            if insert_point > 0:
                insert_point = body_html.find('</div>', insert_point) + 6
                body_html = body_html[:insert_point] + '\n' + '\n'.join(inject_parts) + '\n' + body_html[insert_point:]
        # VIX and RPN charts at end before confidence
        end_charts = []
        if chart_vix:
            end_charts.append(chart_vix)
        if chart_rpn:
            end_charts.append(chart_rpn)
        if end_charts:
            conf_idx = body_html.find('class="confidence"')
            if conf_idx > 0:
                conf_div = body_html.rfind('<div', 0, conf_idx)
                if conf_div > 0:
                    body_html = body_html[:conf_div] + '\n'.join(end_charts) + '\n' + body_html[conf_div:]
    
    charts_html = ''  # Charts are now inline, not in header
    
    # Quality gate (basic checks)
    full_html = body_html
    score, failed = quality_gate(full_html)
    print(f'  📊 Basic quality gate: {score:.0f}/100')
    if failed:
        print(f'    ❌ Failed: {", ".join(failed)}')
    
    # Generate title
    title = generate_title(stories, contradictions, findings)
    
    # QA gate with auto-fix loop
    qa_score = 0
    try:
        from article_qa import ArticleQA
        qa_score, body_html, title = qa_auto_fix(body_html, title)
    except Exception as e:
        print(f'  ⚠️ QA check skipped: {e}')
    
    # zh-humanizer pass
    try:
        from zh_humanizer import humanize_html
        body_html, h_changes = humanize_html(body_html)
        if h_changes:
            print(f'  🧹 zh-humanizer: {len(h_changes)} 項修正')
            for c in h_changes[:5]:
                print(f'    {c}')
    except Exception as e:
        print(f'  ⚠️ zh-humanizer skipped: {e}')

    # Use the REAL QA score, not the basic gate
    final_score = qa_score if qa_score > 0 else score
    
    # Hard block: QA < 60 = do not publish
    if final_score < 60:
        print(f'  🚫 品質分數 {final_score:.0f}/100 < 60，不發佈。請人工檢查。')
        # Save draft for review
        draft_path = os.path.join('/data/workspace/data', f'draft_{today}.html')
        with open(draft_path, 'w') as f:
            f.write(body_html)
        print(f'  📝 草稿存在: {draft_path}')
        # Write alert for heartbeat/main session to pick up
        alert_path = os.path.join('/data/workspace/data', 'pulse_alert.json')
        import json as _json
        alert = {
            'date': today,
            'score': final_score,
            'draft': draft_path,
            'title': title,
            'message': f'🚫 {today} pulse QA {final_score:.0f}/100 < 60，草稿已存。請人工檢查: {draft_path}'
        }
        with open(alert_path, 'w') as f:
            _json.dump(alert, f, ensure_ascii=False, indent=2)
        # Also raise error so cron reports failure
        raise RuntimeError(f'QA {final_score:.0f}/100 < 60 — 草稿存於 {draft_path}，需人工檢查')
        return
    
    # Clean title: strip accidental prefixes
    for prefix in ['修正後標題：', '修正後標題:', '原始標題：', '原始標題:']:
        if title.startswith(prefix):
            title = title[len(prefix):].strip()
    
    stats = {'high': context['high_count'], 'total': context['total_findings']}
    html = wrap_html(today, title, body_html, charts_html, stats)
    filename = f'{today}-pulse.html'
    
    # Safety: don't overwrite existing article unless --force
    existing_path = os.path.join('/data/workspace/blog', filename)
    if os.path.exists(existing_path) and '--force' not in sys.argv:
        print(f'  ⚠️ {filename} 已存在，跳過覆蓋 (用 --force 強制)')
        return
    
    gh_put(f'blog/{filename}', html, f'📡 {title}')
    update_articles_json(today, title, filename, 'pulse')
    
    score_emoji = '✅' if final_score >= 80 else '⚠️' if final_score >= 60 else '🚫'
    git_push(f'📡 市場脈搏 {today}: {title} (QA: {final_score:.0f}/100 {score_emoji})')
    
    print(f'  🏁 Done! → blog/{filename} (QA: {final_score:.0f}/100 {score_emoji})')


if __name__ == '__main__':
    main()
