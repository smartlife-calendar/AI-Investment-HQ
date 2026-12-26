#!/usr/bin/env python3
"""💰 AI買單線 — AI infrastructure capex vs revenue reality tracker.

Tracks: Hyperscaler capex signals, ASIC migration, AI revenue gap,
market displacement evidence.

Key tickers: MSFT, GOOG, AMZN, META (capex), NVDA (revenue concentration),
AVGO (ASIC beneficiary), CRM/NOW/WDAY (enterprise AI adoption)
"""
from .base import BaseReporter
import yfinance as yf
import time
import re
import json
import os


class AICapexReporter(BaseReporter):
    def __init__(self):
        super().__init__('ai_capex', '💰', 'AI買單/Capex')

        # Hyperscaler capex signals
        self.hyperscalers = {
            'MSFT': 'Microsoft (Azure AI, Maia)',
            'GOOG': 'Google/Alphabet (TPU, Cloud AI)',
            'AMZN': 'Amazon (AWS, Trainium)',
            'META': 'Meta (AI ads, GPU heavy)',
        }

        # ASIC migration beneficiaries/losers
        self.asic_chain = {
            'NVDA': '(GPU壟斷 → 被ASIC侵蝕?)',
            'AVGO': '(ASIC設計龍頭 → 受益者)',
            'MRVL': '(networking/ASIC)',
        }

        # AI adoption proxies (enterprise)
        self.enterprise_ai = {
            'CRM': 'Salesforce (Agentforce)',
            'NOW': 'ServiceNow (AI workflow)',
            'WDAY': 'Workday (HR AI)',
        }

        # BPO/displacement proxies
        self.displacement = {
            'ACN': 'Accenture (consulting/BPO)',
            'INFY': 'Infosys (India IT outsourcing)',
            'WIT': 'Wipro (India IT outsourcing)',
        }

    def _fetch_price(self, ticker):
        try:
            hist = yf.Ticker(ticker).history(period='5d')
            if len(hist) < 2:
                return None
            from datetime import datetime
            latest = hist.index[-1]
            days = (datetime.now(latest.tzinfo) - latest).days if latest.tzinfo else (datetime.now() - latest.to_pydatetime()).days
            if days > 3:
                return None
            last = float(hist['Close'].iloc[-1])
            prev = float(hist['Close'].iloc[-2])
            pct = (last - prev) / prev * 100
            time.sleep(0.3)
            return {'price': round(last, 2), 'change_pct': round(pct, 2)}
        except:
            return None

    def _scan_capex_news(self):
        """Scan for capex-related news signals."""
        findings = []
        keywords = [
            'hyperscaler+capex+AI+2027',
            'AI+infrastructure+spending+slowdown+OR+accelerate',
            'Anthropic+custom+chip+ASIC',
            'AI+revenue+gap+OR+bubble',
            'AI+replacing+jobs+BPO+call+center',
        ]
        for kw in keywords:
            try:
                url = f'https://news.google.com/rss/search?q={kw}&hl=en&gl=US&ceid=US:en'
                r = self.safe_get(url)
                if r and r.status_code == 200:
                    titles = re.findall(r'<title>(.*?)</title>', r.text)
                    for title in titles[1:3]:
                        tl = title.lower()
                        # Classify signal
                        if any(w in tl for w in ['slowdown', 'cut', 'delay', 'put off', 'pause', 'bubble', 'gap']):
                            findings.append(('bearish', title))
                        elif any(w in tl for w in ['accelerat', 'ramp', 'surge', 'record', 'trillion']):
                            findings.append(('bullish', title))
                        elif any(w in tl for w in ['custom chip', 'asic', 'trainium', 'tpu', 'maia']):
                            findings.append(('asic_shift', title))
                        elif any(w in tl for w in ['replac', 'automat', 'shrink', 'displac']):
                            findings.append(('displacement', title))
            except:
                pass
        return findings

    def run(self):
        # 1. Hyperscaler price moves
        hyper_moves = {}
        for t, desc in self.hyperscalers.items():
            data = self._fetch_price(t)
            if data:
                hyper_moves[t] = data

        # Hyperscaler consensus direction
        if len(hyper_moves) >= 3:
            avg_chg = sum(d['change_pct'] for d in hyper_moves.values()) / len(hyper_moves)
            if abs(avg_chg) > 1.5:
                direction = '齊漲' if avg_chg > 0 else '齊跌'
                self.add_finding(
                    f'[AI買單] 四大Hyperscaler{direction} avg {avg_chg:+.1f}%',
                    f'MSFT/GOOG/AMZN/META 平均 {avg_chg:+.1f}% — '
                    + ', '.join(f'{t} {d["change_pct"]:+.1f}%' for t, d in hyper_moves.items()),
                    severity='medium' if abs(avg_chg) < 3 else 'high',
                    data=hyper_moves,
                )

        # 2. NVDA vs AVGO divergence (GPU vs ASIC)
        nvda = self._fetch_price('NVDA')
        avgo = self._fetch_price('AVGO')
        if nvda and avgo:
            gap = avgo['change_pct'] - nvda['change_pct']
            if abs(gap) > 3:
                if gap > 0:
                    signal = 'ASIC勝GPU：AVGO跑贏NVDA'
                else:
                    signal = 'GPU勝ASIC：NVDA跑贏AVGO'
                self.add_finding(
                    f'[AI買單] {signal} {abs(gap):.1f}pp',
                    f'NVDA {nvda["change_pct"]:+.1f}% vs AVGO {avgo["change_pct"]:+.1f}%，'
                    f'差距 {abs(gap):.1f}pp — ASIC替代趨勢信號',
                    severity='medium',
                    data={'nvda': nvda, 'avgo': avgo, 'gap': gap},
                )

        # 3. BPO displacement check
        bpo_moves = {}
        for t, desc in self.displacement.items():
            data = self._fetch_price(t)
            if data:
                bpo_moves[t] = data
                if data['change_pct'] < -3:
                    self.add_finding(
                        f'[AI買單] BPO股 {t} 下跌 {data["change_pct"]:+.1f}%',
                        f'{desc} 下跌 — AI替代BPO/外包的信號?',
                        severity='medium',
                        data=data,
                    )

        # 4. Enterprise AI adoption check
        for t, desc in self.enterprise_ai.items():
            data = self._fetch_price(t)
            if data and abs(data['change_pct']) > 3:
                direction = '上漲' if data['change_pct'] > 0 else '下跌'
                self.add_finding(
                    f'[AI買單] 企業AI {t} {direction} {data["change_pct"]:+.1f}%',
                    f'{desc} — 企業AI採用率的代理指標',
                    severity='medium',
                    data=data,
                )

        # 5. News scan
        news = self._scan_capex_news()
        for signal_type, headline in news:
            if signal_type == 'bearish':
                self.add_finding(
                    f'[AI買單] ⚠️ 減速信號：{headline[:55]}',
                    headline,
                    severity='medium',
                    category='AI capex 減速',
                )
            elif signal_type == 'asic_shift':
                self.add_finding(
                    f'[AI買單] 🔄 ASIC轉移：{headline[:55]}',
                    headline,
                    severity='medium',
                    category='ASIC替代',
                )
            elif signal_type == 'displacement':
                self.add_finding(
                    f'[AI買單] 📉 替代信號：{headline[:55]}',
                    headline,
                    severity='low',
                    category='AI市場替代',
                )

        # 6. Load tracker for context
        tracker_path = os.path.join(os.path.dirname(__file__), '..', '..', 'data', 'ai_capex_tracker.json')
        try:
            with open(tracker_path) as f:
                tracker = json.load(f)
            gap = tracker.get('ai_revenue_reality', {}).get('net_gap', 0)
            displacement = tracker.get('displacement_tracker', {}).get('total_displacement_est', 0)
            self.add_finding(
                f'[AI買單] 框架更新：AI淨缺口~${abs(gap)}B/年，替代規模~${displacement}B/年',
                f'AI投入${tracker["ai_revenue_reality"]["total_ai_input_est"]}B vs '
                f'淨產出${tracker["ai_revenue_reality"]["total_ai_output_est"] - 360}B '
                f'(扣NVDA賣鏟子)。'
                f'市場替代~${displacement}B/年。槓桿比 {400/max(displacement,1):.1f}:1',
                severity='low',
                data={'gap': gap, 'displacement': displacement},
            )
        except Exception:
            pass
