#!/usr/bin/env python3
"""📊 選擇權線 — options flow signals via VIX term structure and proxy indicators."""
from .base import BaseReporter
import yfinance as yf
import time

class OptionsFlowReporter(BaseReporter):
    def __init__(self):
        super().__init__('options_flow', '📊', '選擇權')

    def _fetch_close(self, ticker, period='5d'):
        try:
            hist = yf.Ticker(ticker).history(period=period)
            if len(hist) < 1:
                return None, None
            last = hist['Close'].iloc[-1]
            prev = hist['Close'].iloc[-2] if len(hist) >= 2 else None
            time.sleep(0.3)
            return round(last, 2), round(prev, 2) if prev else None
        except Exception:
            return None, None

    def run(self):
        findings_added = set()  # dedup

        # VIX vs VIX3M term structure
        vix_now, vix_prev = self._fetch_close('^VIX')
        vix3m_now, _ = self._fetch_close('^VIX3M')

        if vix_now and vix3m_now:
            spread = vix_now - vix3m_now
            if spread > 2:
                key = 'vix_inverted'
                if key not in findings_added:
                    findings_added.add(key)
                    self.add_finding(
                        f'[選擇權] VIX期限結構倒掛 VIX={vix_now:.1f} > VIX3M={vix3m_now:.1f} (+{spread:.1f})',
                        f'VIX({vix_now:.1f}) 高於 VIX3M({vix3m_now:.1f})，期限結構倒掛。'
                        f'市場預期短期波動高於中期，通常發生在事件風險前（財報/政策/地緣）。'
                        f'交叉驗證: 若政治線有高嚴重度事件，倒掛有基本面支撐',
                        severity='high',
                        data={
                            'vix': vix_now, 'vix3m': vix3m_now, 'spread': round(spread, 2),
                            'signal': 'term_structure_inverted',
                            'cross_ref': 'political_events'
                        }
                    )
            elif spread < -3:
                key = 'vix_steep'
                if key not in findings_added:
                    findings_added.add(key)
                    self.add_finding(
                        f'[選擇權] VIX期限結構正斜率陡峭 VIX={vix_now:.1f} << VIX3M={vix3m_now:.1f} ({spread:.1f})',
                        f'近月VIX({vix_now:.1f}) 遠低於VIX3M({vix3m_now:.1f})，市場當前平靜但中期風險溢價高。'
                        f'可能有已知的中期不確定因素（選舉、政策、財報季）',
                        severity='medium',
                        data={'vix': vix_now, 'vix3m': vix3m_now, 'spread': round(spread, 2)}
                    )
            else:
                self.add_finding(
                    f'[選擇權] VIX期限結構正常 VIX={vix_now:.1f}, VIX3M={vix3m_now:.1f}',
                    f'期限結構正斜率（差距 {spread:+.1f}），市場恐慌情緒無短期異常',
                    severity='low',
                    data={'vix': vix_now, 'vix3m': vix3m_now, 'spread': round(spread, 2)}
                )

        # VIX trend
        if vix_now and vix_prev:
            vix_pct = (vix_now - vix_prev) / vix_prev * 100
            if abs(vix_pct) > 10 and 'vix_move' not in findings_added:
                findings_added.add('vix_move')
                direction = '急升' if vix_pct > 0 else '急降'
                self.add_finding(
                    f'[選擇權] VIX {direction} {vix_pct:+.1f}% — 波動率劇變',
                    f'VIX從 {vix_prev:.1f} 漲至 {vix_now:.1f}（{vix_pct:+.1f}%）。'
                    f'波動率急升通常伴隨大量買入保護性Put，機構避險需求急增',
                    severity='high' if abs(vix_pct) > 15 else 'medium',
                    data={'vix': vix_now, 'vix_prev': vix_prev, 'vix_pct': round(vix_pct, 1)}
                )

        # SPY vs UVXY proxy for put/call pressure
        spy_now, spy_prev = self._fetch_close('SPY')
        uvxy_now, uvxy_prev = self._fetch_close('UVXY')

        if spy_now and spy_prev and uvxy_now and uvxy_prev:
            spy_pct = (spy_now - spy_prev) / spy_prev * 100
            uvxy_pct = (uvxy_now - uvxy_prev) / uvxy_prev * 100

            # UVXY up + SPY down = hedging panic
            if uvxy_pct > 10 and spy_pct < -1 and 'hedge_panic' not in findings_added:
                findings_added.add('hedge_panic')
                self.add_finding(
                    f'[選擇權] 避險需求激增: UVXY +{uvxy_pct:.1f}%, SPY {spy_pct:+.1f}%',
                    f'波動率多頭產品UVXY大漲 {uvxy_pct:+.1f}%，SPY同跌 {spy_pct:+.1f}%。'
                    f'機構大量買入下行保護，Put/Call比率可能偏高。'
                    f'交叉驗證: 若情緒線VIX同步高位，市場恐慌確認',
                    severity='high',
                    data={
                        'uvxy_pct': round(uvxy_pct, 1), 'spy_pct': round(spy_pct, 1),
                        'signal': 'hedging_panic', 'cross_ref': 'sentiment_vix'
                    }
                )
            # UVXY down + SPY up = complacency
            elif uvxy_pct < -10 and spy_pct > 1 and 'complacency' not in findings_added:
                findings_added.add('complacency')
                self.add_finding(
                    f'[選擇權] 市場自滿: UVXY {uvxy_pct:.1f}%, SPY +{spy_pct:.1f}%',
                    f'波動率大幅回落，市場情緒極度樂觀。歷史上此狀態常為頂部前兆。'
                    f'注意VIX是否跌破14（過度自滿警戒線）',
                    severity='medium',
                    data={'uvxy_pct': round(uvxy_pct, 1), 'spy_pct': round(spy_pct, 1)}
                )

        # Absolute VIX levels
        if vix_now:
            if vix_now > 30 and 'vix_extreme' not in findings_added:
                findings_added.add('vix_extreme')
                self.add_finding(
                    f'[選擇權] VIX極度恐慌區 {vix_now:.1f}',
                    f'VIX超過30，進入歷史性恐慌區間。逆向操作者可能視為買入機會，'
                    f'但須等待VIX峰值回落確認',
                    severity='high',
                    data={'vix': vix_now}
                )
            elif vix_now < 13 and 'vix_low' not in findings_added:
                findings_added.add('vix_low')
                self.add_finding(
                    f'[選擇權] VIX極低位 {vix_now:.1f} — 市場過度自滿',
                    f'VIX低於13，期權保護成本極低，市場幾乎無防禦。'
                    f'歷史上此區間常見於市場頂部前3-6個月',
                    severity='medium',
                    data={'vix': vix_now}
                )
