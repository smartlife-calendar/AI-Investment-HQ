#!/usr/bin/env python3
"""
🔍 異常偵探 — Anomaly Detective
=================================
1. 找出股價異常（vs 板塊/大盤）
2. 自動搜新聞找原因
3. 組合成「為什麼」的故事

核心邏輯: 異常先行，新聞後補
"""
from .base import BaseReporter
import re, json, os
from html import unescape

DATA_DIR = '/data/workspace/data'


class AnomalyDetective(BaseReporter):
    def __init__(self):
        super().__init__('anomaly_detective', '🔍', '異常偵探')

    def run(self):
        import time
        # Step 1: Load signals and find anomalies
        anomalies = self._find_anomalies()
        if not anomalies:
            return

        # Step 2: For each anomaly, search news for WHY
        for a in anomalies[:5]:  # max 5 to stay within rate limits
            reason = self._search_reason(a)
            time.sleep(1.5)  # Google News rate limit

            severity = 'high' if abs(a['excess']) >= 5 else 'medium'
            
            direction = '大漲' if a['change'] > 0 else '大跌'
            vs_sector = f"vs 板塊 {a['sector_change']:+.1f}%" if a.get('sector_change') is not None else ''
            
            detail_parts = [
                f"{a['ticker']} {direction} {a['change']:+.1f}% (超額 {a['excess']:+.1f}% {vs_sector})",
                f"成交量: {a['volume_ratio']:.1f}x 均量" if a.get('volume_ratio') else '',
                '',
            ]
            
            if reason['headlines']:
                detail_parts.append('📰 可能原因:')
                for h in reason['headlines'][:3]:
                    detail_parts.append(f'  • {h}')
                if reason['theme']:
                    detail_parts.append(f'\n🏷️ 主題: {reason["theme"]}')
            else:
                detail_parts.append('⚠️ 未找到明確新聞，可能是:')
                detail_parts.append('  • 內部人交易 / 機構調倉')
                detail_parts.append('  • 板塊資金輪動')
                detail_parts.append('  • 技術面突破觸發量化買盤')

            self.add_finding(
                f'{a["ticker"]} 異常{direction} {a["change"]:+.1f}%',
                '\n'.join(p for p in detail_parts if p is not None),
                severity=severity,
                category='價格異常',
                data={
                    'ticker': a['ticker'],
                    'change': a['change'],
                    'excess': a['excess'],
                    'volume_ratio': a.get('volume_ratio'),
                    'reason_headlines': reason['headlines'],
                    'reason_theme': reason['theme'],
                    'reason_query': reason.get('query', ''),
                }
            )

    def _find_anomalies(self):
        """Find stocks with abnormal moves vs sector/market using yfinance."""
        import warnings
        warnings.filterwarnings("ignore")
        
        signals_path = os.path.join(DATA_DIR, 'signals.json')
        if not os.path.exists(signals_path):
            return []

        with open(signals_path) as f:
            signals = json.load(f)

        stocks = signals.get('signals', signals if isinstance(signals, list) else [])
        if not stocks:
            return []

        # Get high-score and actioned tickers
        tickers_to_check = set()
        ticker_meta = {}
        for s in stocks:
            sym = s.get('symbol', '')
            score = s.get('score', 0)
            action = s.get('action', '')
            if score >= 70 or action in ('BUY', 'SELL'):
                tickers_to_check.add(sym)
                ticker_meta[sym] = {'score': score, 'action': action}

        if not tickers_to_check:
            return []

        # Batch fetch recent prices from yfinance
        try:
            import yfinance as yf
            # Get SPY as market benchmark + top tickers
            check_list = list(tickers_to_check)[:30]  # Cap at 30 to stay fast
            all_syms = ['SPY'] + check_list
            
            from datetime import date, timedelta
            end = date.today()
            start = end - timedelta(days=7)
            
            df = yf.download(all_syms, start=str(start), end=str(end), progress=False, threads=True)
            if df.empty:
                return []
            
            # Get close prices
            close = df['Close'] if 'Close' in df.columns else df.xs('Close', axis=1, level=0) if df.columns.nlevels > 1 else None
            if close is None or len(close) < 2:
                return []
            
            volume = df['Volume'] if 'Volume' in df.columns else df.xs('Volume', axis=1, level=0) if df.columns.nlevels > 1 else None
            
            # Calculate daily changes (last day)
            daily_chg = {}
            vol_ratios = {}
            for sym in all_syms:
                try:
                    col = close[sym] if sym in close.columns else close.get(sym)
                    if col is None:
                        continue
                    vals = col.dropna()
                    if len(vals) >= 2:
                        daily_chg[sym] = (vals.iloc[-1] / vals.iloc[-2] - 1) * 100
                    if volume is not None and sym in volume.columns:
                        v = volume[sym].dropna()
                        if len(v) >= 5:
                            last_vol = v.iloc[-1]
                            avg_vol = v.iloc[-5:-1].mean()
                            if avg_vol > 0:
                                vol_ratios[sym] = last_vol / avg_vol
                except:
                    continue
            
            if not daily_chg:
                return []
            
            market_chg = daily_chg.get('SPY', 0)
            
        except Exception as e:
            print(f"  ⚠️ yfinance fetch failed: {e}")
            return []

        anomalies = []
        for sym in check_list:
            if sym not in daily_chg:
                continue
            chg = daily_chg[sym]
            excess = chg - market_chg
            vol_ratio = vol_ratios.get(sym)
            meta = ticker_meta.get(sym, {})
            score = meta.get('score', 0)

            is_anomaly = (
                abs(excess) >= 5
                or (abs(excess) >= 3 and vol_ratio and vol_ratio >= 1.5)
                or (score >= 80 and abs(chg) >= 4)
            )

            if is_anomaly:
                anomalies.append({
                    'ticker': sym,
                    'change': round(chg, 1),
                    'excess': round(excess, 1),
                    'score': score,
                    'volume_ratio': round(vol_ratio, 1) if vol_ratio else None,
                    'sector_change': None,
                })

        anomalies.sort(key=lambda x: abs(x['excess']), reverse=True)
        return anomalies

    def _search_reason(self, anomaly):
        """Search Google News for why this stock moved."""
        ticker = anomaly['ticker']
        
        # Build targeted search queries
        keywords = [
            f'{ticker} buyback OR repurchase',
            f'{ticker} earnings OR revenue OR guidance',
            f'{ticker} FDA OR approval OR trial',
            f'{ticker} upgrade OR downgrade OR analyst',
            f'{ticker} merger OR acquisition OR deal',
            f'{ticker} dividend OR split',
        ]
        
        # Pick most relevant queries based on direction
        if anomaly['change'] > 0:
            queries = [
                f'{ticker} buyback OR upgrade OR beat OR approval OR deal',
                f'{ticker}',
            ]
        else:
            queries = [
                f'{ticker} downgrade OR miss OR recall OR lawsuit OR warning',
                f'{ticker}',
            ]

        all_headlines = []
        for query in queries:
            headlines = self._google_news_search(query)
            all_headlines.extend(headlines)
            if headlines:
                break  # Got results, don't need fallback

        # Deduplicate
        seen = set()
        unique = []
        for h in all_headlines:
            key = h[:40].lower()
            if key not in seen:
                seen.add(key)
                unique.append(h)

        # Try to identify theme
        theme = self._identify_theme(unique, anomaly)

        return {
            'headlines': unique[:5],
            'theme': theme,
            'query': queries[0] if queries else '',
        }

    def _google_news_search(self, query):
        """Search Google News RSS and return headlines."""
        import urllib.parse
        encoded = urllib.parse.quote(query)
        url = f'https://news.google.com/rss/search?q={encoded}&hl=en-US&gl=US&ceid=US:en'
        
        r = self.safe_get(url, timeout=10)
        if not r or r.status_code != 200:
            return []

        titles = re.findall(r'<title><!\[CDATA\[(.*?)\]\]></title>', r.text)
        if not titles:
            titles = re.findall(r'<title>(.*?)</title>', r.text)

        # Skip feed title and generic titles, get latest 5
        results = []
        for t in titles[1:8]:
            t = unescape(t)
            # Skip generic Google titles
            if t.lower() in ('google news', 'google 新聞', ''):
                continue
            results.append(t)
            if len(results) >= 5:
                break
        return results

    def _identify_theme(self, headlines, anomaly):
        """Identify the main theme from headlines."""
        # Only use headlines that mention the ticker or company
        ticker = anomaly.get('ticker', '').lower()
        relevant = [h for h in headlines if ticker in h.lower()]
        text = ' '.join(relevant if relevant else headlines[:2]).lower()
        
        themes = {
            '回購/庫藏股': ['buyback', 'repurchase', 'share repurchase'],
            '財報/營收': ['earnings', 'revenue', 'quarterly', 'q1', 'q2', 'q3', 'q4', 'beat', 'miss', 'guidance'],
            '分析師評級': ['upgrade', 'downgrade', 'price target', 'analyst', 'rating'],
            '併購/交易': ['merger', 'acquisition', 'acquire', 'deal', 'takeover', 'bid'],
            'FDA/醫藥': ['fda', 'approval', 'trial', 'drug', 'phase'],
            '股利/分割': ['dividend', 'split', 'special dividend'],
            '法律/監管': ['lawsuit', 'sec', 'investigation', 'subpoena', 'fine'],
            '產品/技術': ['launch', 'release', 'product', 'ai', 'chip', 'technology'],
            '管理層變動': ['ceo', 'cfo', 'resign', 'appoint', 'hire'],
        }

        scores = {}
        for theme, keywords in themes.items():
            score = sum(1 for kw in keywords if kw in text)
            if score > 0:
                scores[theme] = score

        if scores:
            return max(scores, key=scores.get)
        return None
