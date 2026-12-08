#!/usr/bin/env python3
"""Recalculate seasonality + ATR data. Runs quarterly (Jan/Apr/Jul/Oct).
Generates seasonality_cache.json used by generate_signals.py."""
import json, re, os
import yfinance as yf
import numpy as np
from collections import defaultdict

def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))

    # Extract SCAN_TICKERS
    with open(os.path.join(script_dir, "update_data.py")) as f:
        content = f.read()
    m = re.search(r'SCAN_TICKERS\s*=\s*\[([\s\S]*?)\]', content)
    tickers = re.findall(r'"([A-Z]{1,6})"', m.group(1))
    print(f"🗓️ Recalculating seasonality for {len(tickers)} stocks")

    seasonality = {}
    count = 0

    for sym in tickers:
        try:
            t = yf.Ticker(sym)
            hist = t.history(period="5y")
            if len(hist) < 400:
                continue

            # Quarterly returns (for seasonality)
            monthly = hist.groupby([hist.index.year, hist.index.month]).agg(
                open=('Close', 'first'), close=('Close', 'last')
            )
            monthly['ret'] = (monthly['close'] / monthly['open'] - 1) * 100

            years = sorted(set(hist.index.year))
            q_data = defaultdict(list)

            for yr in years:
                for q, months in enumerate([(1,2,3),(4,5,6),(7,8,9),(10,11,12)], 1):
                    qr = 0
                    has = 0
                    for m_num in months:
                        try:
                            qr += monthly.loc[(yr, m_num), 'ret']
                            has += 1
                        except:
                            pass
                    if has >= 2:
                        q_data[q].append(qr)

            if not all(len(q_data[q]) >= 3 for q in [1,2,3,4]):
                continue

            avgs = {str(q): float(round(np.mean(q_data[q]), 1)) for q in [1,2,3,4]}
            wins = {str(q): int(round(sum(1 for r in q_data[q] if r > 0) / len(q_data[q]) * 100)) for q in [1,2,3,4]}
            n_years = {str(q): len(q_data[q]) for q in [1,2,3,4]}

            best_q = max(avgs, key=avgs.get)
            worst_q = min(avgs, key=avgs.get)
            has_pattern = bool((avgs[best_q] > 10 and wins[best_q] >= 60) or (avgs[worst_q] < -5 and wins[worst_q] <= 40))

            # Current ATR (last 14 days)
            closes = hist['Close'].values
            highs = hist['High'].values
            lows = hist['Low'].values
            tr = []
            for i in range(1, len(closes)):
                tr.append(max(highs[i]-lows[i], abs(highs[i]-closes[i-1]), abs(lows[i]-closes[i-1])))
            current_atr = float(np.mean(tr[-14:]))
            current_atr_pct = float((current_atr * 2 / closes[-1]) * 100)

            # 8-quarter ATR average
            hist_yq = hist.copy()
            hist_yq['yq'] = hist_yq.index.to_period('Q')
            quarters = sorted(hist_yq['yq'].unique())
            q_atrs = []
            q_vols = []
            for q in quarters[-8:]:
                qdata = hist_yq[hist_yq['yq'] == q]
                if len(qdata) < 20:
                    continue
                c = qdata['Close'].values
                h = qdata['High'].values
                l = qdata['Low'].values
                q_tr = []
                for i in range(1, len(c)):
                    q_tr.append(max(h[i]-l[i], abs(h[i]-c[i-1]), abs(l[i]-c[i-1])))
                if q_tr:
                    q_atrs.append(float((np.mean(q_tr[-14:]) * 2 / c[-1]) * 100))
                    q_vols.append(float(np.mean(np.abs(np.diff(c)/c[:-1])) * 100))

            avg_atr_pct = float(np.mean(q_atrs)) if q_atrs else current_atr_pct
            avg_daily_vol = float(np.mean(q_vols)) if q_vols else 0

            # Blended: (current + 8Q avg) / 2
            blended_atr = float(round((current_atr_pct + avg_atr_pct) / 2, 1))
            blended_vol = float(round(avg_daily_vol, 2))

            seasonality[sym] = {
                "avg": avgs, "win": wins, "n": n_years,
                "best_q": int(best_q), "worst_q": int(worst_q),
                "has_pattern": has_pattern,
                "atr_stop_pct": blended_atr,
                "atr_current": float(round(current_atr_pct, 1)),
                "atr_8q_avg": float(round(avg_atr_pct, 1)),
                "daily_vol": blended_vol,
            }

            count += 1
            if count % 30 == 0:
                print(f"  {count}/{len(tickers)} done")

        except Exception:
            pass

    cache_path = os.path.join(script_dir, "seasonality_cache.json")
    with open(cache_path, "w") as f:
        json.dump({
            "generated": __import__('datetime').date.today().isoformat(),
            "method": "blended: (current_ATR + 8Q_avg_ATR) / 2",
            "stocks": seasonality,
        }, f)

    patterns = sum(1 for s in seasonality.values() if s['has_pattern'])
    print(f"\n✅ {len(seasonality)} stocks, {patterns} with seasonal patterns")


if __name__ == "__main__":
    main()
