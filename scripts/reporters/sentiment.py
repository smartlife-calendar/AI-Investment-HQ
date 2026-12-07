#!/usr/bin/env python3
"""😱 情緒線 — VIX, Fear & Greed, yield curve."""
from .base import BaseReporter
import yfinance as yf

class SentimentReporter(BaseReporter):
    def __init__(self):
        super().__init__('sentiment', '😱', '市場情緒')
    
    def run(self):
        # VIX analysis
        try:
            vix = yf.Ticker('^VIX')
            hist = vix.history(period='5d')
            if len(hist) >= 2:
                current = hist['Close'].iloc[-1]
                prev = hist['Close'].iloc[-2]
                change = current - prev
                pct = change / prev * 100
                
                # VIX direction matters more than absolute level
                if current > 25:
                    self.add_finding(
                        f'VIX 高位警戒 {current:.1f}',
                        f'VIX 在 {current:.1f}，市場恐慌情緒升高。日變動 {change:+.1f} ({pct:+.1f}%)',
                        severity='high',
                        data={'vix': round(current, 1), 'change': round(change, 1)}
                    )
                elif abs(pct) > 10:
                    direction = '急升' if pct > 0 else '急降'
                    self.add_finding(
                        f'VIX {direction} {pct:+.1f}%',
                        f'VIX 從 {prev:.1f} → {current:.1f}，{direction}顯示市場情緒劇變',
                        severity='high' if abs(pct) > 15 else 'medium',
                        data={'vix': round(current, 1), 'pct': round(pct, 1)}
                    )
                elif current < 14:
                    self.add_finding(
                        f'VIX 極低 {current:.1f} — 市場過度樂觀',
                        f'VIX 低於 14 通常暗示市場過度自滿，注意反轉風險',
                        severity='medium',
                        data={'vix': round(current, 1)}
                    )
        except:
            pass
        
        # Yield curve (10Y-2Y spread)
        try:
            tnx = yf.Ticker('^TNX').history(period='1d')  # 10Y
            twy = yf.Ticker('^IRX').history(period='1d')  # 3M (proxy)
            if len(tnx) > 0 and len(twy) > 0:
                y10 = tnx['Close'].iloc[-1]
                y3m = twy['Close'].iloc[-1]
                spread = y10 - y3m
                if spread < 0:
                    self.add_finding(
                        f'殖利率曲線倒掛 {spread:.2f}%',
                        f'10Y ({y10:.2f}%) - 3M ({y3m:.2f}%) = {spread:.2f}%，倒掛持續暗示經濟衰退風險',
                        severity='high',
                        data={'spread': round(spread, 2), 'y10': round(y10, 2)}
                    )
        except:
            pass

        # DXY (US Dollar Index)
        try:
            dxy = yf.Ticker('DX-Y.NYB')
            hist = dxy.history(period='5d')
            if len(hist) >= 2:
                current = hist['Close'].iloc[-1]
                prev = hist['Close'].iloc[-2]
                pct = (current - prev) / prev * 100
                if abs(pct) > 0.5:
                    direction = '走強' if pct > 0 else '走弱'
                    self.add_finding(
                        f'美元指數{direction} DXY {current:.1f}',
                        f'美元指數 {direction} {pct:+.1f}%，影響新興市場與大宗商品',
                        severity='medium',
                        data={'dxy': round(current, 1), 'pct': round(pct, 1)}
                    )
        except:
            pass
