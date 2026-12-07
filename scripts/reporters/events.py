#!/usr/bin/env python3
"""📰 事件線 — Google News RSS headlines."""
from .base import BaseReporter
import re
from html import unescape

class EventsReporter(BaseReporter):
    def __init__(self):
        super().__init__('events', '📰', '事件')
        self.topics = [
            ('semiconductor chip', '半導體'),
            ('NVIDIA AMD Intel', 'AI晶片'),
            ('Federal Reserve FOMC rate', '聯準會'),
            ('tariff trade war', '關稅貿易'),
            ('Taiwan TSMC', '台灣半導體'),
            ('oil energy crude', '能源'),
        ]
    
    def run(self):
        import time
        for query, label in self.topics:
            try:
                url = f'https://news.google.com/rss/search?q={query.replace(" ","+")}&hl=en-US&gl=US&ceid=US:en'
                r = self.safe_get(url, timeout=10)
                if r and r.status_code == 200:
                    # Parse RSS
                    titles = re.findall(r'<title><!\[CDATA\[(.*?)\]\]></title>', r.text)
                    if not titles:
                        titles = re.findall(r'<title>(.*?)</title>', r.text)
                    
                    # Skip first (feed title) and get latest 5
                    headlines = [unescape(t) for t in titles[1:6]]
                    
                    if headlines:
                        self.add_finding(
                            f'{label} 最新動態',
                            '\n'.join(f'• {h}' for h in headlines),
                            severity='low',
                            category=label,
                            data={'headlines': headlines, 'query': query}
                        )
                time.sleep(1)  # Rate limit Google News
            except:
                continue
