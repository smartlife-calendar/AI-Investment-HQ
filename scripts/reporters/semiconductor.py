#!/usr/bin/env python3
"""🔬 半導體線 — tracks chip industry signals."""
from .base import BaseReporter
import yfinance as yf

class SemiconductorReporter(BaseReporter):
    def __init__(self):
        super().__init__('semiconductor', '🔬', '半導體')
        self.tickers = {
            'NVDA': 'GPU/AI晶片', 'AMD': 'CPU/GPU', 'INTC': 'CPU/代工',
            'AVGO': '網通晶片', 'QCOM': '手機晶片', 'TXN': '類比晶片',
            'MRVL': '資料中心', 'MU': '記憶體', 'SNDK': 'NAND Flash',
            'AMAT': '半導體設備', 'LRCX': '蝕刻設備', 'ASML': '光刻機',
            'TSM': '晶圓代工', 'ARM': 'IP授權',
        }
    
    def run(self):
        import time
        for ticker, desc in self.tickers.items():
            try:
                t = yf.Ticker(ticker)
                hist = t.history(period='5d')
                if len(hist) >= 2:
                    last_close = hist['Close'].iloc[-1]
                    prev_close = hist['Close'].iloc[-2]
                    pct = (last_close - prev_close) / prev_close * 100
                    vol_avg = hist['Volume'].mean()
                    vol_last = hist['Volume'].iloc[-1]
                    
                    # Significant move
                    if abs(pct) > 3:
                        severity = 'high' if abs(pct) > 5 else 'medium'
                        direction = '大漲' if pct > 0 else '大跌'
                        self.add_finding(
                            f'{ticker} {direction} {pct:+.1f}%',
                            f'{desc} {ticker} 單日{direction} {pct:+.1f}%，收盤 ${last_close:.2f}',
                            severity=severity,
                            data={'ticker': ticker, 'pct_change': round(pct, 2), 'close': round(last_close, 2)}
                        )
                    
                    # Volume spike
                    if vol_last > vol_avg * 2 and vol_avg > 0:
                        self.add_finding(
                            f'{ticker} 成交量異常放大',
                            f'{desc} {ticker} 成交量為5日均量的 {vol_last/vol_avg:.1f} 倍',
                            severity='medium',
                            data={'ticker': ticker, 'vol_ratio': round(vol_last/vol_avg, 1)}
                        )
                time.sleep(0.3)
            except Exception as e:
                continue
