#!/usr/bin/env python3
"""
baseline_collector.py - Collect 90-day baselines for all tracked companies
Run daily to maintain fresh baselines for anomaly detection.
"""
import json, os, sys, time
from datetime import datetime, timedelta

try:
    import yfinance as yf
    import pandas as pd
    import numpy as np
except ImportError:
    print("ERROR: requires yfinance, pandas, numpy")
    sys.exit(1)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
GRAPH_PATH = os.path.join(SCRIPT_DIR, 'supply_chain_graph.json')
OUTPUT_PATH = os.path.join(SCRIPT_DIR, '..', 'data', 'baselines.json')

def load_tickers():
    """Extract all unique tickers from supply chain graph."""
    with open(GRAPH_PATH) as f:
        graph = json.load(f)
    
    tickers = set()
    for ticker, info in graph['companies'].items():
        # Skip ETFs for baseline (they're benchmarks, not stories)
        if info.get('cap_tier') == 'etf' and ticker not in ('SPY', 'QQQ'):
            continue
        tickers.add(ticker)
    
    return sorted(tickers)

def calc_baseline(ticker, retries=2):
    """Calculate baseline metrics for a single ticker."""
    for attempt in range(retries + 1):
        try:
            end = datetime.now()
            start = end - timedelta(days=120)  # extra buffer for trading days
            
            stock = yf.Ticker(ticker)
            df = stock.history(start=start.strftime('%Y-%m-%d'), end=end.strftime('%Y-%m-%d'))
            
            if df is None or len(df) < 20:
                return None
            
            # Use last 90 trading days max
            df = df.tail(90)
            close = df['Close']
            volume = df['Volume']
            high = df['High']
            low = df['Low']
            
            # Daily returns
            returns = close.pct_change().dropna()
            
            # Baselines
            result = {
                'last_close': round(float(close.iloc[-1]), 2),
                'last_date': str(df.index[-1].date()),
                'avg_volume_20d': int(volume.tail(20).mean()),
                'avg_volume_60d': int(volume.tail(60).mean()) if len(volume) >= 60 else int(volume.mean()),
                'volatility_20d': round(float(returns.tail(20).std()), 5),
                'volatility_60d': round(float(returns.tail(60).std()), 5) if len(returns) >= 60 else round(float(returns.std()), 5),
                'avg_daily_range_pct': round(float(((high - low) / close).tail(20).mean() * 100), 2),
                'price_sma20': round(float(close.tail(20).mean()), 2),
                'price_sma50': round(float(close.tail(50).mean()), 2) if len(close) >= 50 else None,
                'return_5d': round(float(close.iloc[-1] / close.iloc[-6] - 1), 4) if len(close) >= 6 else None,
                'return_20d': round(float(close.iloc[-1] / close.iloc[-21] - 1), 4) if len(close) >= 21 else None,
                'high_52w': round(float(close.max()), 2),
                'low_52w': round(float(close.min()), 2),
                'pct_from_high': round(float(close.iloc[-1] / close.max() - 1), 4),
            }
            
            # RSI 14
            if len(returns) >= 14:
                gains = returns.where(returns > 0, 0)
                losses = (-returns).where(returns < 0, 0)
                avg_gain = gains.tail(14).mean()
                avg_loss = losses.tail(14).mean()
                if avg_loss > 0:
                    rs = avg_gain / avg_loss
                    result['rsi_14'] = round(100 - (100 / (1 + rs)), 1)
                else:
                    result['rsi_14'] = 100.0
            
            return result
            
        except Exception as e:
            if attempt < retries:
                time.sleep(2)
                continue
            print(f"  ERROR {ticker}: {e}")
            return None

def collect_spy_returns():
    """Collect SPY returns for beta calculation reference."""
    try:
        spy = yf.Ticker('SPY')
        df = spy.history(period='120d')
        if df is not None and len(df) >= 20:
            returns = df['Close'].pct_change().dropna()
            return returns
    except:
        pass
    return None

def main():
    print(f"=== Baseline Collector ===")
    print(f"Time: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}")
    
    tickers = load_tickers()
    print(f"Collecting baselines for {len(tickers)} tickers...")
    
    # Collect SPY first for beta reference
    spy_returns = collect_spy_returns()
    
    baselines = {}
    errors = []
    
    for i, ticker in enumerate(tickers):
        print(f"  [{i+1}/{len(tickers)}] {ticker}...", end=' ', flush=True)
        
        result = calc_baseline(ticker)
        if result:
            # Calculate beta vs SPY
            if spy_returns is not None:
                try:
                    stock = yf.Ticker(ticker)
                    df = stock.history(period='90d')
                    if df is not None and len(df) >= 20:
                        stock_returns = df['Close'].pct_change().dropna()
                        # Align dates
                        common = stock_returns.index.intersection(spy_returns.index)
                        if len(common) >= 20:
                            sr = stock_returns.loc[common]
                            sp = spy_returns.loc[common]
                            cov = np.cov(sr, sp)
                            if cov[1][1] > 0:
                                result['beta_spy_60d'] = round(float(cov[0][1] / cov[1][1]), 2)
                except:
                    pass
            
            baselines[ticker] = result
            print(f"${result['last_close']} vol={result['avg_volume_20d']:,}")
        else:
            errors.append(ticker)
            print("FAILED")
        
        # Rate limiting
        if i % 5 == 4:
            time.sleep(1)
    
    # Save
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    output = {
        'generated_at': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        'total_tickers': len(tickers),
        'successful': len(baselines),
        'failed': errors,
        'baselines': baselines
    }
    
    with open(OUTPUT_PATH, 'w') as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    
    print(f"\n=== Done ===")
    print(f"Success: {len(baselines)}/{len(tickers)}")
    if errors:
        print(f"Failed: {', '.join(errors)}")
    print(f"Saved to: {OUTPUT_PATH}")

if __name__ == '__main__':
    main()
