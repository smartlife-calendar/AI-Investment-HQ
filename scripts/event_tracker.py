#!/usr/bin/env python3
"""
Event → Hypothesis → Watchlist → Verification pipeline.
Loads high-severity events from the latest newsroom report and generates structured watchlists.
"""
import json
import os
from datetime import datetime, timedelta

NEWSROOM_REPORT = '/data/workspace/data/newsroom_report.json'
WATCHLIST_DIR = '/data/workspace/data/watchlists'

# Hypothesis templates keyed by keywords in the finding title/detail
HYPOTHESIS_TEMPLATES = [
    # (keywords, hypothesis_template, watch_tickers, verification_criteria)
    (['VIX', '恐慌', 'inverted', 'term_structure'],
     '市場短期波動率溢價升高，預期近期出現事件性衝擊',
     ['SPY', 'QQQ', 'TLT', 'GLD'],
     '觀察VIX是否在3個交易日內回落至20以下'),
    (['TSMC', '台積電', '大跌', '下跌'],
     '台積電下跌可能預示全球半導體需求疑慮或地緣政治風險升高',
     ['TSM', 'NVDA', 'AMD', 'AMAT', '2330.TW'],
     '觀察美股TSM ADR開盤是否同步走弱'),
    (['tariff', '關稅', 'sanctions', '制裁'],
     '貿易政策衝擊可能重塑供應鏈佈局，影響相關產業獲利',
     ['XLI', 'TSM', 'NVDA', 'AMD', 'AAPL'],
     '觀察受影響股票在新聞後5個交易日累計跌幅'),
    (['export controls', '出口管制', 'chip ban'],
     '晶片出口管制加強可能直接衝擊半導體公司中國收入',
     ['NVDA', 'AMD', 'AMAT', 'LRCX', 'MU'],
     '觀察公司是否在48小時內發表官方聲明或修正財測'),
    (['原油', 'oil', 'energy', '能源', 'NG=F', 'CL=F'],
     '能源價格上漲將推升半導體製造成本與數據中心電費',
     ['XLE', 'CEG', 'VST', 'NVDA', 'TSM'],
     '觀察半導體公司下季毛利率指引是否下調'),
    (['外資', '法人', 'foreign selling', '賣壓'],
     '外資持續賣出可能引發資金動能惡化，加速修正',
     ['2330.TW', '2317.TW', '2454.TW', 'TWD=X'],
     '觀察台股連續外資賣超金額與新台幣匯率走勢'),
    (['VIX期限結構倒掛', 'VIX > VIX3M'],
     '選擇權市場預期短期事件風險，機構可能正在對沖下行風險',
     ['SPY', 'QQQ', 'TLT', 'UVXY'],
     '觀察期限結構是否在5個交易日內恢復正斜率'),
    (['CapEx', 'DELL', 'SMCI', '伺服器', 'server'],
     'AI伺服器採購週期可能出現轉折，影響整個AI基建供應鏈',
     ['DELL', 'SMCI', 'NVDA', 'CEG', 'VST'],
     '觀察季度出貨量或訂單指引是否出現修正'),
    (['Fed', '聯準會', 'rate cut', 'rate hike', 'FOMC'],
     '聯準會政策轉向可能重塑市場流動性預期，影響成長股估值',
     ['QQQ', 'TLT', 'GLD', 'DX-Y.NYB'],
     '觀察10年期公債殖利率與QQQ相對強弱'),
    (['台海', 'Taiwan strait', 'military', '軍事'],
     '台海緊張局勢升高將直接衝擊台灣半導體供應鏈估值',
     ['TSM', '2330.TW', 'AMAT', 'LRCX', 'XSD'],
     '觀察台積電ADR與台股加權指數的跌幅與持續性'),
]


def match_hypothesis(finding):
    """Match a finding to the best hypothesis template."""
    text = (finding.get('title', '') + ' ' + finding.get('detail', '')).lower()
    best_match = None
    best_count = 0
    for keywords, hypo, tickers, criteria in HYPOTHESIS_TEMPLATES:
        count = sum(1 for kw in keywords if kw.lower() in text)
        if count > best_count:
            best_count = count
            best_match = (hypo, tickers, criteria)
    if best_match:
        return best_match
    # Generic fallback
    return (
        f'市場異常事件需進一步觀察: {finding.get("title", "未知事件")}',
        finding.get('data', {}).get('cross_ref_tickers', []) or
        finding.get('data', {}).get('affected_tickers', []) or ['SPY'],
        '觀察相關標的在事件後3-5個交易日的走勢',
    )


def run_event_tracker():
    """Main pipeline: load findings → generate hypotheses → save watchlist."""
    print(f'📋 事件追蹤器啟動 — {datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")}')

    # Load latest newsroom report
    if not os.path.exists(NEWSROOM_REPORT):
        print(f'  ⚠️ 找不到 {NEWSROOM_REPORT}，請先執行 newsroom.py')
        return None

    with open(NEWSROOM_REPORT, 'r') as f:
        report = json.load(f)

    # Filter high-severity findings
    high_findings = [f for f in report.get('findings', []) if f.get('severity') == 'high']
    print(f'  📊 高嚴重度事件: {len(high_findings)} / {report.get("total_findings", 0)} 總發現')

    if not high_findings:
        print('  ✅ 無高嚴重度事件，無需建立觀察清單')
        return {'events': [], 'watchlist': []}

    # Generate hypotheses and watchlist
    events = []
    all_watch_tickers = set()
    for finding in high_findings:
        hypothesis, watch_tickers, criteria = match_hypothesis(finding)
        all_watch_tickers.update(watch_tickers)
        event_entry = {
            'event_id': f"{finding.get('reporter', 'unknown')}_{len(events)+1:02d}",
            'timestamp': finding.get('timestamp', datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ')),
            'title': finding.get('title', ''),
            'reporter': finding.get('reporter', ''),
            'beat': finding.get('beat', ''),
            'severity': finding.get('severity', 'high'),
            'hypothesis': hypothesis,
            'watch_tickers': watch_tickers,
            'verification_criteria': criteria,
            'status': 'watching',
            'original_finding': {
                'detail': finding.get('detail', ''),
                'data': finding.get('data', {}),
            },
        }
        events.append(event_entry)
        print(f'  🎯 事件: {finding.get("title", "")[:60]}')
        print(f'     假設: {hypothesis[:70]}')
        print(f'     觀察: {", ".join(watch_tickers[:5])}')

    # Build watchlist output
    date_str = datetime.utcnow().strftime('%Y-%m-%d')
    expire_date = (datetime.utcnow() + timedelta(days=5)).strftime('%Y-%m-%d')

    watchlist = {
        'generated_at': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        'based_on_report': report.get('generated_at', ''),
        'event_count': len(events),
        'watch_ticker_count': len(all_watch_tickers),
        'expires': expire_date,
        'events': events,
        'consolidated_watchlist': sorted(all_watch_tickers),
        'summary': (
            f'共 {len(events)} 個高風險事件，涉及 {len(all_watch_tickers)} 個觀察標的。'
            f'建議持續追蹤至 {expire_date}。'
        ),
    }

    # Save
    os.makedirs(WATCHLIST_DIR, exist_ok=True)
    output_path = os.path.join(WATCHLIST_DIR, f'{date_str}.json')
    with open(output_path, 'w') as f:
        json.dump(watchlist, f, indent=2, ensure_ascii=False)

    print(f'\n  💾 觀察清單已存: {output_path}')
    print(f'  📌 合併觀察標的: {", ".join(sorted(all_watch_tickers)[:10])}{"..." if len(all_watch_tickers) > 10 else ""}')

    return watchlist


if __name__ == '__main__':
    run_event_tracker()
