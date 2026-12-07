#!/usr/bin/env python3
"""🏦 法人籌碼線 — Taiwan institutional flow signals via volume/price proxy."""
from .base import BaseReporter
import yfinance as yf
import time

class TWInstitutionalReporter(BaseReporter):
    def __init__(self):
        super().__init__('tw_institutional', '🏦', '台股法人')
        self.tw_stocks = {
            '2330.TW': '台積電',
            '2317.TW': '鴻海',
            '2454.TW': '聯發科',
            '3711.TW': '日月光投控',
            '2308.TW': '台達電',
        }
        self.currency = 'TWD=X'

    def _fetch(self, ticker):
        try:
            hist = yf.Ticker(ticker).history(period='10d')
            if len(hist) < 5:
                return None
            last_close = hist['Close'].iloc[-1]
            prev_close = hist['Close'].iloc[-2]
            pct = (last_close - prev_close) / prev_close * 100
            vol_last = hist['Volume'].iloc[-1]
            vol_avg = hist['Volume'].iloc[:-1].mean()
            vol_ratio = vol_last / vol_avg if vol_avg > 0 else 1.0
            # 5-day trend
            trend_pct = (hist['Close'].iloc[-1] - hist['Close'].iloc[-5]) / hist['Close'].iloc[-5] * 100
            time.sleep(0.4)
            return {
                'close': round(last_close, 1),
                'pct': round(pct, 2),
                'vol_ratio': round(vol_ratio, 1),
                'trend_5d': round(trend_pct, 2),
            }
        except Exception:
            return None

    def run(self):
        results = {}
        for ticker, name in self.tw_stocks.items():
            r = self._fetch(ticker)
            if r:
                results[ticker] = (name, r)

        # USD/TWD for foreign flow proxy
        twd_pct = None
        try:
            hist = yf.Ticker(self.currency).history(period='5d')
            if len(hist) >= 2:
                last = hist['Close'].iloc[-1]
                prev = hist['Close'].iloc[-2]
                twd_pct = round((last - prev) / prev * 100, 3)
        except Exception:
            pass

        # Count stocks with high volume + down movement (foreign selling signal)
        high_vol_down = [(t, name, d) for t, (name, d) in results.items()
                         if d['pct'] < -1.5 and d['vol_ratio'] > 1.5]
        high_vol_up = [(t, name, d) for t, (name, d) in results.items()
                       if d['pct'] > 1.5 and d['vol_ratio'] > 1.5]

        # Individual big movers with volume
        for ticker, (name, d) in results.items():
            if abs(d['pct']) > 2.5:
                direction = '上漲' if d['pct'] > 0 else '下跌'
                vol_note = f'（成交量 {d["vol_ratio"]:.1f}x 均量）' if d['vol_ratio'] > 1.5 else ''
                self.add_finding(
                    f'[法人] {name}（{ticker}）{direction} {d["pct"]:+.1f}%{vol_note}',
                    f'{name} {direction} {d["pct"]:+.1f}%，成交量為均量 {d["vol_ratio"]:.1f} 倍，現價 NT${d["close"]:.1f}',
                    severity='medium' if abs(d['pct']) < 4 else 'high',
                    data={'ticker': ticker, **d}
                )

        # Foreign selling pressure signal
        if len(high_vol_down) >= 3:
            tickers_str = ', '.join(f'{name}({t})' for t, name, _ in high_vol_down)
            avg_pct = sum(d['pct'] for _, _, d in high_vol_down) / len(high_vol_down)
            self.add_finding(
                f'[法人] 外資賣壓訊號 — {len(high_vol_down)}檔大型台股放量下跌',
                f'{tickers_str} 同步放量下跌（平均 {avg_pct:+.1f}%）。'
                f'大型股同步放量下跌通常為外資賣出訊號。'
                f'交叉驗證: 若USD/TWD同步升值(新台幣貶)，外資匯出壓力確認',
                severity='high',
                data={
                    'stocks_down': [(t, d['pct'], d['vol_ratio']) for t, _, d in high_vol_down],
                    'twd_pct': twd_pct,
                    'signal': 'foreign_selling',
                    'cross_ref': 'taiwan_currency'
                }
            )
        elif len(high_vol_down) >= 2:
            tickers_str = ', '.join(f'{name}({t})' for t, name, _ in high_vol_down)
            self.add_finding(
                f'[法人] 疑似外資減碼 — {len(high_vol_down)}檔放量下跌',
                f'{tickers_str} 放量下跌，法人動向值得關注',
                severity='medium',
                data={'stocks_down': [(t, d['pct'], d['vol_ratio']) for t, _, d in high_vol_down]}
            )

        # Foreign buying signal
        if len(high_vol_up) >= 3:
            tickers_str = ', '.join(f'{name}({t})' for t, name, _ in high_vol_up)
            avg_pct = sum(d['pct'] for _, _, d in high_vol_up) / len(high_vol_up)
            self.add_finding(
                f'[法人] 外資買盤訊號 — {len(high_vol_up)}檔大型台股放量上漲',
                f'{tickers_str} 同步放量上漲（平均 {avg_pct:+.1f}%）。'
                f'交叉驗證: 若USD/TWD下跌(新台幣升值)，外資匯入確認',
                severity='medium',
                data={
                    'stocks_up': [(t, d['pct'], d['vol_ratio']) for t, _, d in high_vol_up],
                    'twd_pct': twd_pct,
                    'signal': 'foreign_buying',
                }
            )

        # Currency cross-reference
        if twd_pct is not None and abs(twd_pct) > 0.3:
            direction = '貶值' if twd_pct > 0 else '升值'
            if twd_pct > 0.3 and len(high_vol_down) >= 2:
                self.add_finding(
                    f'[法人] 外資撤資信號加強 — 新台幣貶值+大股放量跌',
                    f'USD/TWD {twd_pct:+.3f}%（新台幣{direction}）+ {len(high_vol_down)}檔大型股放量下跌。'
                    f'兩項訊號同步出現，外資撤資信號強烈',
                    severity='high',
                    data={'twd_pct': twd_pct, 'down_count': len(high_vol_down)}
                )
            elif twd_pct is not None:
                self.add_finding(
                    f'[法人] 新台幣{direction} USD/TWD {twd_pct:+.3f}%',
                    f'新台幣{direction}，可能影響外資持股成本與匯出意願',
                    severity='low',
                    data={'twd_pct': twd_pct}
                )

        # 5-day trend — sustained weakness
        sustained_weak = [(t, name, d) for t, (name, d) in results.items() if d['trend_5d'] < -5]
        if len(sustained_weak) >= 3:
            self.add_finding(
                f'[法人] 台股主力籌碼5日持續流出',
                f'{len(sustained_weak)} 檔大型股5日累計跌幅均超過5%: ' +
                ', '.join(f'{name} {d["trend_5d"]:+.1f}%' for _, name, d in sustained_weak),
                severity='high',
                data={'sustained_weak': [(t, d['trend_5d']) for t, _, d in sustained_weak]}
            )
