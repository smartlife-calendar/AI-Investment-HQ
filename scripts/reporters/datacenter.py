#!/usr/bin/env python3
"""🏗️ Datacenter 線 — tracks datacenter buildout, power, and AI application revenue."""
from .base import BaseReporter
import re, json, os

class DatacenterReporter(BaseReporter):
    def __init__(self):
        super().__init__('datacenter', '🏗️', 'Datacenter/AI應用')
        
        # Datacenter-related stocks
        self.dc_tickers = {
            'CEG': '核電(Constellation)', 'VST': '電力(Vistra)',
            'EQIX': 'Datacenter REIT', 'DLR': 'Datacenter REIT',
            'VRT': '冷卻/電力管理(Vertiv)',
        }
        
        # AI application stocks  
        self.ai_app_tickers = {
            'CRM': 'Salesforce(AI Agent)', 'NOW': 'ServiceNow(AI)',
            'PLTR': 'Palantir(AI平台)', 'SNOW': 'Snowflake(AI數據)',
            'DDOG': 'Datadog(監控)',
        }
        
        # News search terms
        self.dc_queries = [
            'datacenter capex hyperscaler construction 2027',
            'datacenter power nuclear energy AI demand GW',
            'AI revenue OpenAI Anthropic enterprise adoption',
            'agentic AI SaaS disruption enterprise',
            'neocloud CoreWeave Lambda GPU cloud',
        ]
    
    def run(self):
        import yfinance as yf
        import warnings
        warnings.filterwarnings("ignore")
        
        # ── Part 1: Datacenter Infrastructure Stocks ──
        all_tickers = {**self.dc_tickers, **self.ai_app_tickers}
        ticker_list = list(all_tickers.keys())
        
        try:
            data = yf.download(ticker_list, period='5d', progress=False)
            close = data['Close']
            
            dc_moves = []
            ai_moves = []
            
            for ticker, desc in all_tickers.items():
                try:
                    vals = close[ticker].dropna()
                    if len(vals) >= 2:
                        price = float(vals.iloc[-1])
                        prev = float(vals.iloc[-2])
                        chg = round((price/prev - 1) * 100, 2)
                        vol_data = data['Volume'][ticker].dropna()
                        vol_ratio = float(vol_data.iloc[-1] / vol_data.mean()) if len(vol_data) >= 2 else 1.0
                        
                        entry = {
                            'ticker': ticker, 'desc': desc,
                            'price': round(price, 2), 'change_pct': chg,
                            'vol_ratio': round(vol_ratio, 1)
                        }
                        
                        if ticker in self.dc_tickers:
                            dc_moves.append(entry)
                        else:
                            ai_moves.append(entry)
                except:
                    pass
            
            # Datacenter infra summary
            if dc_moves:
                dc_avg = sum(m['change_pct'] for m in dc_moves) / len(dc_moves)
                big_dc = [m for m in dc_moves if abs(m['change_pct']) > 3]
                
                self.add_finding(
                    title=f'[Datacenter] 基建股平均 {dc_avg:+.1f}%',
                    detail=self._format_moves(dc_moves),
                    severity='high' if abs(dc_avg) > 3 else 'medium',
                    data={
                        'sector': 'datacenter_infra',
                        'avg_change': dc_avg,
                        'stocks': dc_moves,
                        'ticker': dc_moves[0]['ticker'] if dc_moves else '',
                        'change_pct': dc_avg
                    }
                )
                
                # Individual big movers
                for m in big_dc:
                    self.add_finding(
                        title=f'[Datacenter] {m["ticker"]}({m["desc"]}) {m["change_pct"]:+.1f}%',
                        detail=f'價格 ${m["price"]}, 量比 {m["vol_ratio"]}x',
                        severity='high' if abs(m['change_pct']) > 5 else 'medium',
                        data={'ticker': m['ticker'], 'change_pct': m['change_pct'], 
                              'price': m['price'], 'sector': 'datacenter'}
                    )
            
            # AI app summary
            if ai_moves:
                ai_avg = sum(m['change_pct'] for m in ai_moves) / len(ai_moves)
                big_ai = [m for m in ai_moves if abs(m['change_pct']) > 3]
                
                self.add_finding(
                    title=f'[AI應用] 軟體股平均 {ai_avg:+.1f}%',
                    detail=self._format_moves(ai_moves),
                    severity='high' if abs(ai_avg) > 3 else 'medium',
                    data={
                        'sector': 'ai_application',
                        'avg_change': ai_avg,
                        'stocks': ai_moves,
                        'ticker': ai_moves[0]['ticker'] if ai_moves else '',
                        'change_pct': ai_avg
                    }
                )
                
                for m in big_ai:
                    self.add_finding(
                        title=f'[AI應用] {m["ticker"]}({m["desc"]}) {m["change_pct"]:+.1f}%',
                        detail=f'價格 ${m["price"]}, 量比 {m["vol_ratio"]}x',
                        severity='high' if abs(m['change_pct']) > 5 else 'medium',
                        data={'ticker': m['ticker'], 'change_pct': m['change_pct'],
                              'price': m['price'], 'sector': 'ai_app'}
                    )
        except Exception as e:
            self.add_finding(
                title='[Datacenter] 股價數據獲取失敗',
                detail=str(e),
                severity='low'
            )
        
        # ── Part 2: News Intelligence ──
        self._scan_news()
        
        # ── Part 3: Load & update datacenter tracker ──
        self._update_tracker(dc_moves if 'dc_moves' in dir() else [], 
                            ai_moves if 'ai_moves' in dir() else [])
    
    def _format_moves(self, moves):
        lines = []
        for m in sorted(moves, key=lambda x: x['change_pct']):
            arrow = '🟢' if m['change_pct'] > 0 else '🔴'
            lines.append(f"{arrow} {m['ticker']}({m['desc']}) {m['change_pct']:+.1f}% ${m['price']}")
        return '\n'.join(lines)
    
    def _scan_news(self):
        """Scan Google News RSS for datacenter/AI app headlines."""
        import urllib.request
        
        categories = {
            'datacenter capex hyperscaler 2027 billion': 'capex',
            'datacenter power nuclear GW AI demand': 'power',
            'OpenAI Anthropic revenue billion ARR 2026': 'ai_revenue',
            'agentic AI enterprise SaaS disruption': 'ai_agent',
            'sovereign AI datacenter Saudi Japan Malaysia': 'global_dc',
        }
        
        all_headlines = []
        for query, cat in categories.items():
            try:
                url = f"https://news.google.com/rss/search?q={query.replace(' ','+')}&hl=en-US&gl=US&ceid=US:en"
                req = urllib.request.Request(url, headers={'User-Agent': 'StockIQ/1.0'})
                resp = urllib.request.urlopen(req, timeout=8)
                xml = resp.read().decode('utf-8', errors='ignore')
                titles = re.findall(r'<title>(.*?)</title>', xml)[1:4]
                
                for t in titles:
                    t = t.replace('&amp;', '&').replace('&#39;', "'")
                    all_headlines.append({'title': t, 'category': cat})
            except:
                pass
        
        # Group by category and report
        capex_news = [h for h in all_headlines if h['category'] == 'capex']
        power_news = [h for h in all_headlines if h['category'] == 'power']
        ai_news = [h for h in all_headlines if h['category'] in ['ai_revenue', 'ai_agent']]
        global_news = [h for h in all_headlines if h['category'] == 'global_dc']
        
        if capex_news:
            self.add_finding(
                title='[Datacenter] CapEx/建設最新動態',
                detail='• ' + '\n• '.join(h['title'] for h in capex_news),
                severity='medium',
                data={'headlines': capex_news, 'category': 'capex'}
            )
        
        if power_news:
            self.add_finding(
                title='[Datacenter] 電力/能源供應動態',
                detail='• ' + '\n• '.join(h['title'] for h in power_news),
                severity='medium',
                data={'headlines': power_news, 'category': 'power'}
            )
        
        if ai_news:
            self.add_finding(
                title='[AI應用] 營收/採用動態',
                detail='• ' + '\n• '.join(h['title'] for h in ai_news),
                severity='medium',
                data={'headlines': ai_news, 'category': 'ai_app'}
            )
        
        if global_news:
            self.add_finding(
                title='[Datacenter] 全球擴張動態',
                detail='• ' + '\n• '.join(h['title'] for h in global_news),
                severity='low',
                data={'headlines': global_news, 'category': 'global_dc'}
            )
    
    def _update_tracker(self, dc_moves, ai_moves):
        """Update the datacenter tracker with latest price data."""
        tracker_path = '/data/workspace/data/datacenter_tracker.json'
        try:
            if os.path.exists(tracker_path):
                with open(tracker_path) as f:
                    tracker = json.load(f)
            else:
                tracker = {}
            
            from datetime import datetime
            tracker['last_price_update'] = datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ')
            tracker['latest_dc_stocks'] = dc_moves
            tracker['latest_ai_stocks'] = ai_moves
            
            with open(tracker_path, 'w') as f:
                json.dump(tracker, f, ensure_ascii=False, indent=2)
        except:
            pass
