#!/usr/bin/env python3
"""🔥 熱度線 — News density as contrarian signal."""
from .base import BaseReporter
import re
from html import unescape

class NewsHeatReporter(BaseReporter):
    def __init__(self):
        super().__init__('news_heat', '🔥', '新聞熱度')
        self.topics = [
            ('stock market crash', '崩盤'),
            ('stock market rally bull', '牛市'),
            ('recession economy', '衰退'),
            ('AI artificial intelligence stocks', 'AI概念股'),
            ('bitcoin crypto', '加密貨幣'),
            ('inflation CPI', '通膨'),
            ('China economy trade', '中國經濟'),
            ('earnings season results', '財報季'),
        ]
    
    def run(self):
        import time
        for query, label in self.topics:
            try:
                url = f'https://news.google.com/rss/search?q={query.replace(" ","+")}&hl=en-US&gl=US&ceid=US:en'
                r = self.safe_get(url, timeout=10)
                if r and r.status_code == 200:
                    titles = re.findall(r'<title><!\[CDATA\[(.*?)\]\]></title>', r.text)
                    if not titles:
                        titles = re.findall(r'<title>(.*?)</title>', r.text)
                    
                    count = len(titles) - 1  # Skip feed title
                    
                    # High density = potential contrarian signal
                    if count > 15:
                        self.add_finding(
                            f'🔥 {label} 新聞熱度極高 ({count}篇)',
                            f'「{query}」相關新聞密度極高，可能為反向訊號。當所有人都在討論同一件事時，市場往往已 price in。',
                            severity='medium',
                            data={'topic': label, 'count': count, 'query': query}
                        )
                time.sleep(1)
            except:
                continue
