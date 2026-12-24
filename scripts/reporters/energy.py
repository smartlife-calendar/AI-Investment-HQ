#!/usr/bin/env python3
"""⚡ 能源線 — energy sector tracker with fab/data center cost pressure signals."""
from .base import BaseReporter
import yfinance as yf
import time

class EnergyReporter(BaseReporter):
    def __init__(self):
        super().__init__('energy', '⚡', '能源')
        self.energy_etfs = {'XLE': '能源ETF', 'XOM': '埃克森美孝', 'CVX': '雪佛龍'}
        self.nuclear = {'CEG': 'Constellation核電', 'VST': 'Vistra核電'}
        self.renewables = {'NEE': 'NextEra再生能源'}
        self.commodities = {'CL=F': '原油期貨', 'NG=F': '天然氣期貨'}

    def _fetch(self, ticker):
        try:
            hist = yf.Ticker(ticker).history(period='5d')
            if len(hist) < 2:
                return None
            # Validate data freshness — skip if latest data is >2 days old
            from datetime import datetime
            latest_date = hist.index[-1]
            days_old = (datetime.now(latest_date.tzinfo) - latest_date).days if latest_date.tzinfo else (datetime.now() - latest_date.to_pydatetime()).days
            if days_old > 2:
                return None
            last = hist['Close'].iloc[-1]
            prev = hist['Close'].iloc[-2]
            pct = (last - prev) / prev * 100
            time.sleep(0.3)
            return round(last, 2), round(pct, 2)
        except Exception:
            return None

    def run(self):
        results = {}

        all_tickers = {**self.energy_etfs, **self.nuclear, **self.renewables, **self.commodities}
        for ticker, desc in all_tickers.items():
            r = self._fetch(ticker)
            if r:
                results[ticker] = (desc, *r)

        # Individual big movers
        for ticker, (desc, close, pct) in results.items():
            if abs(pct) > 3:
                severity = 'high' if abs(pct) > 5 else 'medium'
                direction = '大漲' if pct > 0 else '大跌'
                self.add_finding(
                    f'[能源] {ticker} {direction} {pct:+.1f}%',
                    f'{desc} {direction} {pct:+.1f}%，現價 ${close:.2f}',
                    severity=severity,
                    data={'ticker': ticker, 'pct_change': pct, 'close': close}
                )

        # Crude oil cost pressure signal
        if 'CL=F' in results:
            oil_pct = results['CL=F'][2]
            if oil_pct > 3:
                self.add_finding(
                    f'[能源] 原油急漲 {oil_pct:+.1f}% — 晶圓廠成本壓力',
                    f'原油上漲 {oil_pct:+.1f}%。化學品、物流、電力成本全面上升，'
                    f'交叉驗證: 若半導體線毛利警告，能源成本是推手之一',
                    severity='medium',
                    data={'oil_pct': oil_pct, 'cross_ref': 'semiconductor_cost_pressure'}
                )
            elif oil_pct < -3:
                self.add_finding(
                    f'[能源] 原油急跌 {oil_pct:+.1f}% — 製造成本緩解',
                    f'原油下跌 {oil_pct:+.1f}%，半導體製造成本有望緩解',
                    severity='low',
                    data={'oil_pct': oil_pct}
                )

        # Natural gas → data center electricity cost
        if 'NG=F' in results:
            ng_pct = results['NG=F'][2]
            if ng_pct > 5:
                self.add_finding(
                    f'[能源] 天然氣急漲 {ng_pct:+.1f}% — 數據中心電費壓力',
                    f'天然氣上漲 {ng_pct:+.1f}%，AI數據中心電力成本上升。'
                    f'交叉驗證: AI基建線DELL/SMCI若走弱，電費壓力為潛在原因',
                    severity='medium',
                    data={'ng_pct': ng_pct, 'cross_ref_tickers': ['DELL', 'SMCI', 'CEG', 'VST']}
                )

        # Nuclear vs fossil divergence
        nuclear_tickers = [t for t in ['CEG', 'VST'] if t in results]
        fossil_tickers = [t for t in ['XOM', 'CVX'] if t in results]
        if nuclear_tickers and fossil_tickers:
            nuclear_avg = sum(results[t][2] for t in nuclear_tickers) / len(nuclear_tickers)
            fossil_avg = sum(results[t][2] for t in fossil_tickers) / len(fossil_tickers)
            diff = nuclear_avg - fossil_avg
            if diff > 3:
                self.add_finding(
                    f'[能源] 核電強於化石燃料 ({diff:+.1f}%差距)',
                    f'核電(CEG/VST)均漲 {nuclear_avg:+.1f}%，化石燃料均漲 {fossil_avg:+.1f}%。'
                    f'AI數據中心清潔能源簽約需求推升核電溢價',
                    severity='medium',
                    data={'nuclear_avg': round(nuclear_avg, 2), 'fossil_avg': round(fossil_avg, 2)}
                )
            elif diff < -3:
                self.add_finding(
                    f'[能源] 化石燃料強於核電 ({-diff:+.1f}%差距)',
                    f'化石燃料均漲 {fossil_avg:+.1f}%，核電均漲 {nuclear_avg:+.1f}%。'
                    f'傳統能源需求重燃，可能與地緣政治或冬季需求有關',
                    severity='low',
                    data={'nuclear_avg': round(nuclear_avg, 2), 'fossil_avg': round(fossil_avg, 2)}
                )

        # XLE broad energy ETF as macro signal
        if 'XLE' in results:
            xle_pct = results['XLE'][2]
            if abs(xle_pct) > 2:
                direction = '走強' if xle_pct > 0 else '走弱'
                self.add_finding(
                    f'[能源] XLE能源ETF {direction} {xle_pct:+.1f}%',
                    f'能源板塊整體{direction}。若同步原油上漲，通膨預期升溫；'
                    f'若與油價背離，可能反映能源企業獲利或政策預期變化',
                    severity='low',
                    data={'xle_pct': xle_pct}
                )
