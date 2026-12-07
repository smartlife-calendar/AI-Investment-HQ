#!/usr/bin/env python3
"""🇹🇼 台股線 — Taiwan market tracker."""
from .base import BaseReporter
import yfinance as yf
import time

class TaiwanReporter(BaseReporter):
    def __init__(self):
        super().__init__('taiwan', '🇹🇼', '台股')
        self.tw_stocks = {
            '^TWII': '台灣加權指數',
            '2330.TW': 'TSMC台積電',
            '2317.TW': '鴻海',
            '2454.TW': '聯發科',
        }
        self.currency = 'TWD=X'  # USD/TWD

    def _fetch(self, ticker):
        try:
            hist = yf.Ticker(ticker).history(period='5d')
            if len(hist) < 2:
                return None
            last = hist['Close'].iloc[-1]
            prev = hist['Close'].iloc[-2]
            pct = (last - prev) / prev * 100
            vol_avg = hist['Volume'].mean() if ticker != '^TWII' else None
            vol_last = hist['Volume'].iloc[-1] if ticker != '^TWII' else None
            vol_ratio = (vol_last / vol_avg) if vol_avg and vol_avg > 0 else None
            time.sleep(0.4)
            return round(last, 2), round(pct, 2), round(vol_ratio, 1) if vol_ratio else None
        except Exception:
            return None

    def run(self):
        results = {}
        for ticker, desc in self.tw_stocks.items():
            r = self._fetch(ticker)
            if r:
                results[ticker] = (desc, *r)

        # USD/TWD currency
        twd_data = None
        try:
            hist = yf.Ticker(self.currency).history(period='5d')
            if len(hist) >= 2:
                last = hist['Close'].iloc[-1]
                prev = hist['Close'].iloc[-2]
                pct = (last - prev) / prev * 100
                twd_data = (round(last, 3), round(pct, 3))
        except Exception:
            pass

        # TWII index
        if '^TWII' in results:
            desc, close, pct, _ = results['^TWII']
            if abs(pct) > 1.5:
                severity = 'high' if abs(pct) > 3 else 'medium'
                direction = '大漲' if pct > 0 else '大跌'
                self.add_finding(
                    f'[台股] 台灣加權指數 {direction} {pct:+.1f}%',
                    f'台灣加權指數{direction} {pct:+.1f}%，收 {close:.0f} 點',
                    severity=severity,
                    data={'ticker': '^TWII', 'pct_change': pct, 'close': close}
                )

        # TSMC as global semiconductor bellwether
        if '2330.TW' in results:
            desc, close, pct, vol_r = results['2330.TW']
            if abs(pct) > 2:
                severity = 'high' if abs(pct) > 4 else 'medium'
                direction = '上漲' if pct > 0 else '下跌'
                self.add_finding(
                    f'[台股] TSMC 台積電 {direction} {pct:+.1f}% — 全球半導體風向標',
                    f'台積電{direction} {pct:+.1f}%，收 NT${close:.0f}。'
                    f'台積電走勢通常領先美股半導體板塊6-12小時。'
                    f'交叉驗證: 若半導體線NVDA/AMD同向，趨勢確認',
                    severity=severity,
                    data={'ticker': '2330.TW', 'pct_change': pct, 'close': close,
                          'cross_ref_tickers': ['NVDA', 'AMD', 'TSM']}
                )
            if vol_r and vol_r > 1.8:
                self.add_finding(
                    f'[台股] 台積電成交量放大 {vol_r:.1f}x',
                    f'台積電成交量為均量 {vol_r:.1f} 倍，外資籌碼動向值得關注',
                    severity='medium',
                    data={'ticker': '2330.TW', 'vol_ratio': vol_r}
                )

        # Other TW stocks
        for ticker in ['2317.TW', '2454.TW']:
            if ticker in results:
                desc, close, pct, vol_r = results[ticker]
                if abs(pct) > 3:
                    direction = '上漲' if pct > 0 else '下跌'
                    self.add_finding(
                        f'[台股] {desc} {direction} {pct:+.1f}%',
                        f'{desc}（{ticker}）{direction} {pct:+.1f}%，收 NT${close:.0f}',
                        severity='medium',
                        data={'ticker': ticker, 'pct_change': pct, 'close': close}
                    )

        # Currency impact
        if twd_data:
            usd_twd, twd_pct = twd_data
            if abs(twd_pct) > 0.3:
                direction = '升值' if twd_pct < 0 else '貶值'
                impact = '不利台灣出口競爭力' if twd_pct < 0 else '有利台灣出口商獲利'
                self.add_finding(
                    f'[台股] 新台幣{direction} USD/TWD={usd_twd:.3f}',
                    f'美元兌新台幣 {usd_twd:.3f}（{twd_pct:+.3f}%），新台幣{direction}，{impact}。'
                    f'交叉驗證: 若DXY(美元指數)同步走強，外資匯出壓力加大',
                    severity='low',
                    data={'usd_twd': usd_twd, 'twd_pct': twd_pct, 'cross_ref': 'DXY'}
                )

        # TW market vs semiconductor cross-reference hint
        if '2330.TW' in results:
            tsmc_pct = results['2330.TW'][2]
            if tsmc_pct < -3:
                self.add_finding(
                    f'[台股] 台積電大跌警示 — 注意美股半導體開盤',
                    f'台積電跌 {tsmc_pct:+.1f}%，美股半導體（TSM/NVDA/AMD）開盤可能承壓。'
                    f'歷史上台積電ADR(TSM)與台股2330.TW高度相關',
                    severity='high',
                    data={'tsmc_tw_pct': tsmc_pct, 'watch_tickers': ['TSM', 'NVDA', 'AMD', 'AMAT']}
                )
