#!/usr/bin/env python3
"""🔬 光互連線 — CPO/NPO/SiPh supply chain tracker.

Covers: optical interconnect, co-packaged optics, silicon photonics,
glass substrate progress, 800G/1.6T transceivers.

Key tickers: COHR, AAOI, AXTI, MRVL, LITE, GFS, AVGO, CSCO
TW: 蔚華科(3141.TW)
"""
from .base import BaseReporter
import yfinance as yf
import time
import re


class OpticalReporter(BaseReporter):
    def __init__(self):
        super().__init__('optical', '🔬', '光互連/CPO')

        # Core CPO supply chain
        self.us_tickers = {
            'COHR': ('Coherent', '光模組/SiPh/CPO龍頭'),
            'AAOI': ('Applied Optoelectronics', '800G光模組'),
            'AXTI': ('AXT', 'InP/GaAs晶圓基板'),
            'MRVL': ('Marvell', 'DSP/PAM4+收購Lumentum'),
            'LITE': ('Lumentum', '光模組→被Marvell收購'),
            'GFS': ('GlobalFoundries', 'SiPh代工'),
            'CSCO': ('Cisco', '交換機/網通設備'),
        }
        # 蔚華科 yfinance 拉不到，用新聞追蹤
        self.tw_tickers = {}

        # News keywords for CPO/optical
        self.keywords = [
            'co-packaged optics', 'CPO', 'silicon photonics', 'SiPh',
            'optical transceiver', '800G', '1.6T',
            'glass substrate', 'TGV', 'through glass via',
            'NPO near-packaged', 'optical interconnect',
            'InP laser', 'DSP PAM4',
        ]

    def _fetch_price(self, ticker):
        """Fetch latest price and change."""
        try:
            hist = yf.Ticker(ticker).history(period='5d')
            if len(hist) < 2:
                return None
            from datetime import datetime
            latest_date = hist.index[-1]
            days_old = (datetime.now(latest_date.tzinfo) - latest_date).days if latest_date.tzinfo else (datetime.now() - latest_date.to_pydatetime()).days
            if days_old > 3:
                return None
            last = float(hist['Close'].iloc[-1])
            prev = float(hist['Close'].iloc[-2])
            pct = (last - prev) / prev * 100
            vol = float(hist['Volume'].iloc[-1])
            avg_vol = float(hist['Volume'].iloc[:-1].tail(5).mean()) if len(hist) > 2 else vol
            time.sleep(0.3)
            return {
                'price': round(last, 2),
                'prev': round(prev, 2),
                'change_pct': round(pct, 2),
                'volume_ratio': round(vol / avg_vol, 1) if avg_vol > 0 else 0,
            }
        except Exception:
            return None

    def _scan_news(self):
        """Scan Google News for CPO/optical headlines."""
        findings = []
        for kw in ['co-packaged+optics+CPO', 'silicon+photonics+800G+1.6T',
                    'glass+substrate+semiconductor', 'optical+transceiver+AI+datacenter']:
            try:
                url = f'https://news.google.com/rss/search?q={kw}&hl=en&gl=US&ceid=US:en'
                r = self.safe_get(url)
                if r and r.status_code == 200:
                    titles = re.findall(r'<title>(.*?)</title>', r.text)
                    pub_dates = re.findall(r'<pubDate>(.*?)</pubDate>', r.text)
                    for i, title in enumerate(titles[1:5]):
                        # Check if recent (within 7 days)
                        findings.append(title)
            except Exception:
                pass
        return findings

    def run(self):
        """Run optical/CPO beat check."""
        # 1. Price movers
        all_tickers = {**self.us_tickers, **self.tw_tickers}
        movers = {}

        for ticker, (name, role) in all_tickers.items():
            data = self._fetch_price(ticker)
            if data:
                movers[ticker] = (name, role, data)
                # Big movers
                if abs(data['change_pct']) > 3:
                    severity = 'high' if abs(data['change_pct']) > 5 else 'medium'
                    direction = '上漲' if data['change_pct'] > 0 else '下跌'
                    self.add_finding(
                        f'[光互連] {name}（{ticker}）{direction} {data["change_pct"]:+.1f}%',
                        f'{name} ({role}) {direction} {data["change_pct"]:+.1f}%，'
                        f'現價 ${data["price"]}（前收 ${data["prev"]}），'
                        f'量能 {data["volume_ratio"]}x',
                        severity=severity,
                        data={'ticker': ticker, 'pct_change': data['change_pct'],
                              'price': data['price'], 'volume_ratio': data['volume_ratio']},
                    )

                # Volume spike (>2x without big price move)
                if data['volume_ratio'] > 2.0 and abs(data['change_pct']) < 3:
                    self.add_finding(
                        f'[光互連] {name}（{ticker}）量能異常 {data["volume_ratio"]}x',
                        f'{name} 量能 {data["volume_ratio"]}x 但漲跌僅 {data["change_pct"]:+.1f}%，'
                        f'可能有大單或籌碼異動',
                        severity='medium',
                        data={'ticker': ticker, 'volume_ratio': data['volume_ratio']},
                    )

        # 2. Supply chain divergence: upstream vs downstream
        upstream = []  # AXTI, GFS
        downstream = []  # COHR, AAOI, MRVL
        for t, (name, role, data) in movers.items():
            if t in ('AXTI', 'GFS'):
                upstream.append(data['change_pct'])
            elif t in ('COHR', 'AAOI', 'MRVL', 'LITE'):
                downstream.append(data['change_pct'])

        if upstream and downstream:
            up_avg = sum(upstream) / len(upstream)
            down_avg = sum(downstream) / len(downstream)
            gap = abs(up_avg - down_avg)
            if gap > 3:
                self.add_finding(
                    f'[光互連] 上下游分歧 {gap:.1f}pp：材料 {up_avg:+.1f}% vs 模組 {down_avg:+.1f}%',
                    f'InP基板/SiPh代工（{up_avg:+.1f}%）vs 光模組/DSP（{down_avg:+.1f}%），'
                    f'分歧 {gap:.1f}pp 可能暗示供需失衡',
                    severity='medium',
                    data={'upstream_avg': up_avg, 'downstream_avg': down_avg, 'gap': gap},
                )

        # 3. News scan
        news = self._scan_news()
        if news:
            # Look for keywords suggesting breakthroughs or issues
            for headline in news:
                hl = headline.lower()
                if any(kw in hl for kw in ['shortage', 'bottleneck', 'delay',
                                            'crack', 'yield', 'defect']):
                    self.add_finding(
                        f'[光互連] 新聞：{headline[:60]}',
                        headline,
                        severity='medium',
                        category='光互連新聞',
                    )
                elif any(kw in hl for kw in ['mass production', 'breakthrough',
                                              'ramp', 'qualification', 'volume']):
                    self.add_finding(
                        f'[光互連] 新聞：{headline[:60]}',
                        headline,
                        severity='medium',
                        category='光互連新聞',
                    )

        # 4. Summary if any data
        if movers:
            summary_parts = []
            for t in ['COHR', 'AAOI', 'MRVL', 'AXTI']:
                if t in movers:
                    name, role, data = movers[t]
                    summary_parts.append(f'{t} {data["change_pct"]:+.1f}%')
            if summary_parts:
                self.add_finding(
                    f'[光互連] CPO供應鏈：{", ".join(summary_parts)}',
                    f'光互連供應鏈日報：{", ".join(summary_parts)}',
                    severity='low',
                    data={t: movers[t][2] for t in ['COHR', 'AAOI', 'MRVL', 'AXTI'] if t in movers},
                )
