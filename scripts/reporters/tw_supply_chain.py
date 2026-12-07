#!/usr/bin/env python3
"""🏭 供應鏈線 — supply chain signal tracker using graph + yfinance."""
from .base import BaseReporter
import json
import os
import yfinance as yf
import time

GRAPH_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'supply_chain_graph.json')

class TWSupplyChainReporter(BaseReporter):
    def __init__(self):
        super().__init__('tw_supply_chain', '🏭', '供應鏈')
        self.graph = self._load_graph()
        # Taiwan supply chain nodes
        self.tw_nodes = {
            '2330.TW': ('TSMC', 'upstream_foundry'),
            '2317.TW': ('Foxconn', 'downstream_assembly'),
            '3711.TW': ('ASE', 'packaging_test'),
            '2308.TW': ('Delta Electronics', 'power_supply'),
        }
        # US server supply chain
        self.server_chain = {
            'NVDA': ('NVIDIA', 'gpu_designer'),
            'DELL': ('Dell', 'server_oem'),
            'SMCI': ('SuperMicro', 'server_rack'),
        }

    def _load_graph(self):
        try:
            with open(GRAPH_PATH, 'r') as f:
                return json.load(f)
        except Exception:
            return {}

    def _fetch(self, ticker):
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
            return {'close': round(last, 2), 'pct': round(pct, 2), 'vol_ratio': round(vol_ratio, 1)}
        except Exception:
            return None

    def run(self):
        tw_results = {}
        server_results = {}

        for ticker, (name, role) in self.tw_nodes.items():
            r = self._fetch(ticker)
            if r:
                tw_results[ticker] = (name, role, r)

        for ticker, (name, role) in self.server_chain.items():
            r = self._fetch(ticker)
            if r:
                server_results[ticker] = (name, role, r)

        # Individual big movers
        all_results = {**tw_results, **server_results}
        for ticker, (name, role, d) in all_results.items():
            if abs(d['pct']) > 3:
                direction = '上漲' if d['pct'] > 0 else '下跌'
                self.add_finding(
                    f'[供應鏈] {name}（{ticker}）{direction} {d["pct"]:+.1f}%',
                    f'供應鏈節點 {name}（{role}）{direction} {d["pct"]:+.1f}%',
                    severity='medium',
                    data={'ticker': ticker, 'role': role, **d}
                )

        # Upstream vs downstream divergence (TSMC vs Foxconn)
        if '2330.TW' in tw_results and '2317.TW' in tw_results:
            tsmc_pct = tw_results['2330.TW'][2]['pct']
            fox_pct = tw_results['2317.TW'][2]['pct']
            divergence = tsmc_pct - fox_pct

            if abs(divergence) > 3:
                if tsmc_pct > fox_pct + 3:
                    self.add_finding(
                        f'[供應鏈] 上游強下游弱 — TSMC+{tsmc_pct:.1f}% vs 鴻海{fox_pct:+.1f}%',
                        f'晶圓代工(TSMC)走強但組裝(鴻海)走弱，分歧 {divergence:+.1f}%。'
                        f'可能暗示晶片需求旺但終端消費品需求疲弱（PC/手機/家電）。'
                        f'交叉驗證: 若AI基建線伺服器需求強，晶片需求由數據中心主導',
                        severity='medium',
                        data={
                            'tsmc_pct': tsmc_pct, 'foxconn_pct': fox_pct, 'divergence': round(divergence, 2),
                            'signal': 'upstream_strong_downstream_weak',
                            'cross_ref_tickers': ['DELL', 'SMCI', 'NVDA'],
                        }
                    )
                else:
                    self.add_finding(
                        f'[供應鏈] 下游強上游弱 — 鴻海+{fox_pct:.1f}% vs TSMC{tsmc_pct:+.1f}%',
                        f'組裝(鴻海)走強但晶圓代工(TSMC)走弱，分歧 {-divergence:+.1f}%。'
                        f'可能暗示終端組裝需求回溫但晶片先進製程需求尚未啟動',
                        severity='medium',
                        data={
                            'tsmc_pct': tsmc_pct, 'foxconn_pct': fox_pct, 'divergence': round(divergence, 2),
                            'signal': 'downstream_strong_upstream_weak',
                        }
                    )

        # Server supply chain correlation (NVDA + DELL + SMCI)
        if len(server_results) >= 2:
            server_pcts = [(name, d['pct']) for name, _, d in server_results.values()]
            avg_pct = sum(p for _, p in server_pcts) / len(server_pcts)
            all_same_direction = all(p > 1 for _, p in server_pcts) or all(p < -1 for _, p in server_pcts)

            if all_same_direction and abs(avg_pct) > 2:
                direction = '全線上漲' if avg_pct > 0 else '全線下跌'
                details = ', '.join(f'{n} {p:+.1f}%' for n, p in server_pcts)
                self.add_finding(
                    f'[供應鏈] 伺服器供應鏈{direction} (均 {avg_pct:+.1f}%)',
                    f'AI伺服器供應鏈同向: {details}。'
                    f'{"全線上漲反映AI基建投資週期確認" if avg_pct > 0 else "全線下跌可能預示CapEx凍結或需求疑慮"}。'
                    f'交叉驗證: 若台積電同步走{"強" if avg_pct > 0 else "弱"}，訂單週期趨勢確認',
                    severity='medium',
                    data={
                        'server_chain_pcts': dict(server_pcts),
                        'avg_pct': round(avg_pct, 2),
                        'signal': 'server_chain_aligned',
                        'cross_ref_tickers': ['2330.TW', 'TSM'],
                    }
                )
            elif not all_same_direction and len(server_results) == 3:
                # Contradiction within server chain
                details = ', '.join(f'{n} {p:+.1f}%' for n, p in server_pcts)
                self.add_finding(
                    f'[供應鏈] 伺服器供應鏈訊號分歧',
                    f'AI伺服器供應鏈走勢分歧: {details}。'
                    f'供應鏈內部不一致，可能反映個股特定事件而非整體週期',
                    severity='low',
                    data={'server_chain_pcts': dict(server_pcts)}
                )

        # ASE (packaging/test) as cycle indicator
        if '3711.TW' in tw_results:
            ase_pct = tw_results['3711.TW'][2]['pct']
            if abs(ase_pct) > 3:
                direction = '上漲' if ase_pct > 0 else '下跌'
                self.add_finding(
                    f'[供應鏈] 日月光(封測)異動 {ase_pct:+.1f}% — 後段供應鏈風向',
                    f'封裝測試(OSAT)先行指標ASE日月光{direction} {ase_pct:+.1f}%。'
                    f'封測訂單通常反映2-4週後晶圓出貨量',
                    severity='medium',
                    data={'ticker': '3711.TW', 'pct': ase_pct, 'role': 'packaging_test_indicator'}
                )

        # Cross-reference hint from graph
        if self.graph and '2330.TW' in tw_results:
            tsmc_pct = tw_results['2330.TW'][2]['pct']
            # Find TSMC's major customers from graph
            tsm_data = self.graph.get('companies', {}).get('TSM', {})
            if tsm_data and abs(tsmc_pct) > 3:
                customers = [c['t'] for c in tsm_data.get('customers', [])[:5]]
                if customers:
                    self.add_finding(
                        f'[供應鏈] 台積電大幅異動 — 關注下游客戶',
                        f'台積電 {tsmc_pct:+.1f}%。依供應鏈圖，主要客戶包括: {", ".join(customers)}。'
                        f'客戶需求變化或代工價格調整可能是觸發因素',
                        severity='low',
                        data={'tsmc_pct': tsmc_pct, 'downstream_customers': customers}
                    )
