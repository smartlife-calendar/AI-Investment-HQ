#!/usr/bin/env python3
"""🤖 AI基建線 — AI infrastructure demand vs supply side tracker."""
from .base import BaseReporter
import yfinance as yf
import time

class AIInfraReporter(BaseReporter):
    def __init__(self):
        super().__init__('ai_infra', '🤖', 'AI基建')
        self.demand_side = {
            'MSFT': '微軟/Azure',
            'GOOG': 'Google/GCP',
            'META': 'Meta/AI研究',
            'AMZN': 'Amazon/AWS',
            'AAPL': '蘋果/Edge AI',
        }
        self.supply_side = {
            'DELL': 'Dell伺服器',
            'SMCI': 'SuperMicro機架',
            'CEG': 'Constellation能源/核電',
            'VST': 'Vistra能源/核電',
        }

    def _fetch_pct(self, ticker):
        """Return (last_close, pct_change, vol_ratio) or None."""
        try:
            hist = yf.Ticker(ticker).history(period='5d')
            if len(hist) < 2:
                return None
            last = hist['Close'].iloc[-1]
            prev = hist['Close'].iloc[-2]
            pct = (last - prev) / prev * 100
            vol_avg = hist['Volume'].mean()
            vol_last = hist['Volume'].iloc[-1]
            vol_ratio = vol_last / vol_avg if vol_avg > 0 else 1.0
            time.sleep(0.3)
            return last, round(pct, 2), round(vol_ratio, 1)
        except Exception:
            return None

    def run(self):
        demand_results = {}
        supply_results = {}

        for ticker, desc in self.demand_side.items():
            r = self._fetch_pct(ticker)
            if r:
                demand_results[ticker] = (desc, *r)

        for ticker, desc in self.supply_side.items():
            r = self._fetch_pct(ticker)
            if r:
                supply_results[ticker] = (desc, *r)

        # Individual big movers
        for ticker, (desc, close, pct, vol_r) in {**demand_results, **supply_results}.items():
            if abs(pct) > 3:
                severity = 'high' if abs(pct) > 5 else 'medium'
                side = '需求側' if ticker in self.demand_side else '供給側'
                direction = '大漲' if pct > 0 else '大跌'
                self.add_finding(
                    f'[AI基建] {ticker} {direction} {pct:+.1f}% ({side})',
                    f'{desc}（{side}）單日{direction} {pct:+.1f}%，收盤 ${close:.2f}',
                    severity=severity,
                    data={'ticker': ticker, 'pct_change': pct, 'close': close, 'side': side}
                )
            if vol_r > 2.0:
                self.add_finding(
                    f'[AI基建] {ticker} 成交量爆量 {vol_r:.1f}x',
                    f'{desc} 成交量為5日均量 {vol_r:.1f} 倍，法人動向值得關注',
                    severity='medium',
                    data={'ticker': ticker, 'vol_ratio': vol_r}
                )

        # Demand vs Supply divergence
        if demand_results and supply_results:
            demand_avg = sum(v[2] for v in demand_results.values()) / len(demand_results)
            supply_avg = sum(v[2] for v in supply_results.values()) / len(supply_results)
            divergence = supply_avg - demand_avg

            if abs(divergence) > 2.5:
                if divergence > 0:
                    self.add_finding(
                        f'[AI基建] 供給側強於需求側 (divergence {divergence:+.1f}%)',
                        f'供給側均漲 {supply_avg:+.1f}%，需求側均漲 {demand_avg:+.1f}%。'
                        f'伺服器建設速度超過AI應用採購，可能反映CapEx預期升溫',
                        severity='medium',
                        data={'demand_avg': round(demand_avg, 2), 'supply_avg': round(supply_avg, 2), 'divergence': round(divergence, 2)}
                    )
                else:
                    self.add_finding(
                        f'[AI基建] 需求側強於供給側 (divergence {divergence:+.1f}%)',
                        f'需求側均漲 {demand_avg:+.1f}%，供給側均漲 {supply_avg:+.1f}%。'
                        f'軟體/雲端需求強勁但硬體供應商走弱，可能預示CapEx放緩',
                        severity='medium',
                        data={'demand_avg': round(demand_avg, 2), 'supply_avg': round(supply_avg, 2), 'divergence': round(divergence, 2)}
                    )

        # CapEx proxy: DELL + SMCI as server build indicators
        capex_tickers = [t for t in ['DELL', 'SMCI'] if t in supply_results]
        if len(capex_tickers) == 2:
            dell_pct = supply_results['DELL'][2]
            smci_pct = supply_results['SMCI'][2]
            if dell_pct > 2 and smci_pct > 2:
                self.add_finding(
                    f'[AI基建] CapEx訊號: DELL+SMCI 同步上漲',
                    f'DELL {dell_pct:+.1f}%, SMCI {smci_pct:+.1f}%。伺服器建設需求可能升溫，'
                    f'交叉驗證: 若半導體線NVDA/AMAT同步強勢，AI基建週期確認',
                    severity='medium',
                    data={'DELL_pct': dell_pct, 'SMCI_pct': smci_pct, 'cross_ref_tickers': ['NVDA', 'AMAT']}
                )
            elif dell_pct < -2 and smci_pct < -2:
                self.add_finding(
                    f'[AI基建] CapEx訊號: DELL+SMCI 同步下跌',
                    f'DELL {dell_pct:+.1f}%, SMCI {smci_pct:+.1f}%。伺服器採購需求疑慮，'
                    f'交叉驗證: 若能源線CEG/VST也走弱，數據中心擴建放緩',
                    severity='medium',
                    data={'DELL_pct': dell_pct, 'SMCI_pct': smci_pct, 'cross_ref_tickers': ['CEG', 'VST']}
                )
