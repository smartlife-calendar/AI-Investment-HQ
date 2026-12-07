#!/usr/bin/env python3
"""🏛 政治線 — political/policy event tracker via Google News RSS."""
from .base import BaseReporter
import re
import time
from html import unescape

class PoliticalReporter(BaseReporter):
    def __init__(self):
        super().__init__('political', '🏛', '政治政策')
        # (query, label, affected_tickers, affected_sector)
        self.topics = [
            ('tariff import duty trade', '關稅政策', ['XLI', 'XRT', 'TSM', '2330.TW'], '製造業/零售'),
            ('sanctions China technology', '對中制裁', ['NVDA', 'AMD', 'AMAT', 'LRCX', 'ASML'], '半導體出口'),
            ('export controls chip semiconductor', '晶片出口管制', ['NVDA', 'AMD', 'MU', 'AMAT'], '半導體'),
            ('Federal Reserve rate cut interest', '聯準會利率', ['SPY', 'QQQ', 'TLT', 'GLD'], '宏觀/利率'),
            ('Treasury Bessent fiscal policy', '財政部貝森特', ['TLT', 'DXY', 'GLD'], '財政/美元'),
            ('Taiwan strait China military', '台海情勢', ['TSM', '2330.TW', 'AMAT', 'XSD'], '台灣半導體'),
            ('AI regulation artificial intelligence policy', 'AI監管', ['NVDA', 'MSFT', 'GOOG', 'META'], 'AI科技'),
        ]

    def _parse_rss(self, text):
        titles = re.findall(r'<title><!\[CDATA\[(.*?)\]\]></title>', text)
        if not titles:
            titles = re.findall(r'<title>(.*?)</title>', text)
        return [unescape(t) for t in titles[1:5]]  # skip feed title, get top 4

    def run(self):
        for query, label, affected_tickers, sector in self.topics:
            try:
                url = f'https://news.google.com/rss/search?q={query.replace(" ", "+")}&hl=en-US&gl=US&ceid=US:en'
                r = self.safe_get(url, timeout=12)
                if not r or r.status_code != 200:
                    time.sleep(1)
                    continue

                headlines = self._parse_rss(r.text)
                if not headlines:
                    time.sleep(1)
                    continue

                # Determine severity based on keywords in headlines
                high_alert_words = ['emergency', 'crisis', 'ban', 'sanctions', 'invasion',
                                     'blockade', 'escalat', 'collapse', 'emergency', '緊急']
                is_high = any(w.lower() in h.lower() for h in headlines for w in high_alert_words)
                severity = 'high' if is_high else 'low'

                tickers_note = ''
                if affected_tickers:
                    tickers_note = f'\n📌 關注標的: {", ".join(affected_tickers[:5])}'

                self.add_finding(
                    f'[政治] {label}動態',
                    '\n'.join(f'• {h}' for h in headlines) + tickers_note,
                    severity=severity,
                    category=label,
                    data={
                        'headlines': headlines,
                        'query': query,
                        'affected_tickers': affected_tickers,
                        'sector': sector,
                        'cross_ref_tickers': affected_tickers,
                    }
                )
                time.sleep(1.5)
            except Exception:
                time.sleep(1)
                continue

        # Bessent-specific tracking (key figure for USD/bonds)
        try:
            url = 'https://news.google.com/rss/search?q=Scott+Bessent+Treasury&hl=en-US&gl=US&ceid=US:en'
            r = self.safe_get(url, timeout=12)
            if r and r.status_code == 200:
                headlines = self._parse_rss(r.text)
                if headlines:
                    self.add_finding(
                        '[政治] 貝森特(Bessent)財政部長動態',
                        '\n'.join(f'• {h}' for h in headlines) +
                        '\n📌 關注標的: TLT(長債), DXY(美元), GLD(黃金)',
                        severity='medium',
                        category='財政政策',
                        data={
                            'headlines': headlines,
                            'figure': 'Scott Bessent',
                            'cross_ref_tickers': ['TLT', 'GLD', 'DX-Y.NYB'],
                        }
                    )
        except Exception:
            pass
