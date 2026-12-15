#!/usr/bin/env python3
"""
Triple signal detection for stocks:
- MACD crossover
- Bollinger Band expansion
- Price above rising moving average
All 3 together = triple signal (strong)
"""
import json
import os
from datetime import datetime

try:
    import yfinance as yf
    import numpy as np
except ImportError:
    yf = None
    np = None

DEFAULT_TICKERS = [
    'NVDA', 'AMD', 'TSM', 'MSFT', 'GOOG', 'AMZN', 'META',
    'DELL', 'SMCI', 'AMAT', 'LRCX', 'MU', 'AVGO', 'INTC',
]


def compute_macd(prices, fast=12, slow=26, signal=9):
    """Return (macd_line, signal_line) as lists."""
    if len(prices) < slow + signal:
        return None, None
    prices = list(prices)

    def ema(data, period):
        k = 2.0 / (period + 1)
        result = [data[0]]
        for p in data[1:]:
            result.append(p * k + result[-1] * (1 - k))
        return result

    ema_fast = ema(prices, fast)
    ema_slow = ema(prices, slow)
    macd_line = [f - s for f, s in zip(ema_fast, ema_slow)]
    signal_line = ema(macd_line, signal)
    return macd_line, signal_line


def compute_bollinger(prices, period=20, num_std=2):
    """Return (upper, middle, lower) as lists."""
    if len(prices) < period:
        return None, None, None
    prices = list(prices)
    middle = []
    upper = []
    lower = []
    for i in range(period - 1, len(prices)):
        window = prices[i - period + 1:i + 1]
        ma = sum(window) / period
        std = (sum((x - ma) ** 2 for x in window) / period) ** 0.5
        middle.append(ma)
        upper.append(ma + num_std * std)
        lower.append(ma - num_std * std)
    return upper, middle, lower


def analyze_ticker(ticker, period='3mo'):
    """
    Analyze a single ticker. Returns dict with signal info.
    Requires at least 2 bars after the signal (minimum +2 bar confirmation).
    """
    if yf is None:
        return {'ticker': ticker, 'error': 'yfinance not available'}
    try:
        import time
        hist = yf.Ticker(ticker).history(period=period)
        time.sleep(0.3)
        if len(hist) < 60:
            return {'ticker': ticker, 'error': 'insufficient data', 'bars': len(hist)}

        prices = hist['Close'].tolist()
        volumes = hist['Volume'].tolist()

        # --- MACD ---
        macd_line, signal_line = compute_macd(prices)
        macd_signal = False
        macd_crossover_bar = None
        if macd_line and signal_line:
            # Look for bullish crossover (MACD crosses above signal) confirmed 2+ bars ago
            min_offset = 3  # need at least 2 bars after crossover
            for i in range(len(macd_line) - min_offset - 1, max(len(macd_line) - 15, 0), -1):
                if i > 0:
                    # crossover: prev below, now above
                    if macd_line[i - 1] < signal_line[i - 1] and macd_line[i] > signal_line[i]:
                        bars_since = len(macd_line) - 1 - i
                        if bars_since >= 2:
                            macd_signal = True
                            macd_crossover_bar = bars_since
                            break

        # --- Bollinger Bands ---
        upper, middle, lower = compute_bollinger(prices)
        bb_signal = False
        bb_expansion = None
        if upper and lower and middle:
            # BB expansion: current width > 20-day average width
            current_width = upper[-1] - lower[-1]
            avg_width = sum(u - l for u, l in zip(upper[-20:], lower[-20:])) / min(20, len(upper))
            bb_expansion = current_width / avg_width if avg_width > 0 else 1.0
            # Bullish BB signal: price above middle band AND bands expanding
            if prices[-1] > middle[-1] and bb_expansion > 1.2:
                bb_signal = True

        # --- Rising Moving Average ---
        ma_signal = False
        ma_slope = None
        if len(prices) >= 25:
            ma20 = sum(prices[-20:]) / 20
            ma20_5d_ago = sum(prices[-25:-5]) / 20 if len(prices) >= 25 else None
            if ma20_5d_ago:
                ma_slope = (ma20 - ma20_5d_ago) / ma20_5d_ago * 100
                # Price above rising MA20
                if prices[-1] > ma20 and ma_slope > 0.3:
                    ma_signal = True

        # Determine signal strength
        signal_count = sum([macd_signal, bb_signal, ma_signal])
        if signal_count == 3:
            strength = 'triple'
        elif signal_count == 2:
            strength = 'double'
        elif signal_count == 1:
            strength = 'single'
        else:
            strength = 'none'

        return {
            'ticker': ticker,
            'as_of': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
            'last_price': round(prices[-1], 2),
            'signal_strength': strength,
            'signal_count': signal_count,
            'signals': {
                'macd_crossover': macd_signal,
                'macd_bars_since': macd_crossover_bar,
                'bollinger_expansion': bb_signal,
                'bb_width_ratio': round(bb_expansion, 2) if bb_expansion else None,
                'price_above_rising_ma': ma_signal,
                'ma20_slope_pct': round(ma_slope, 3) if ma_slope else None,
            },
            'bars_analyzed': len(prices),
        }

    except Exception as e:
        return {'ticker': ticker, 'error': str(e)[:100]}


def run_technical_signals(tickers=None, output_path=None):
    """Run triple signal detection for a list of tickers."""
    tickers = tickers or DEFAULT_TICKERS
    print(f'📈 技術訊號分析 — {len(tickers)} 個標的')

    results = {}
    triple_signals = []
    double_signals = []

    for ticker in tickers:
        r = analyze_ticker(ticker)
        results[ticker] = r
        strength = r.get('signal_strength', 'none')
        if strength == 'triple':
            triple_signals.append(ticker)
            print(f'  🔥 {ticker}: TRIPLE 訊號 (3/3) @ ${r.get("last_price", "?")}')
        elif strength == 'double':
            double_signals.append(ticker)
            print(f'  ✅ {ticker}: 雙重訊號 (2/3) @ ${r.get("last_price", "?")}')
        elif r.get('error'):
            print(f'  ⚠️ {ticker}: {r["error"]}')

    output = {
        'generated_at': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        'tickers_analyzed': len(tickers),
        'triple_signal_count': len(triple_signals),
        'double_signal_count': len(double_signals),
        'triple_signals': triple_signals,
        'double_signals': double_signals,
        'details': results,
    }

    if output_path:
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        with open(output_path, 'w') as f:
            json.dump(output, f, indent=2, ensure_ascii=False)
        print(f'  💾 存至: {output_path}')
    else:
        default_path = '/data/workspace/data/technical_signals.json'
        os.makedirs(os.path.dirname(default_path), exist_ok=True)
        with open(default_path, 'w') as f:
            json.dump(output, f, indent=2, ensure_ascii=False)
        print(f'  💾 存至: {default_path}')

    print(f'\n  📊 結果: {len(triple_signals)} triple / {len(double_signals)} double 訊號')
    if triple_signals:
        print(f'  🔥 Triple: {", ".join(triple_signals)}')
    if double_signals:
        print(f'  ✅ Double: {", ".join(double_signals)}')

    return output


if __name__ == '__main__':
    import sys
    tickers = sys.argv[1:] if len(sys.argv) > 1 else None
    run_technical_signals(tickers)


# ── Paper Trading Support Functions ──

def fetch_ohlcv_yahoo(ticker, days=90):
    """Fetch OHLCV data from Yahoo Finance. Returns (close, high, low, volume) arrays."""
    import yfinance as yf
    import warnings
    warnings.filterwarnings('ignore')
    
    df = yf.download(ticker, period=f'{days}d', progress=False)
    if df.empty:
        return [], [], [], []
    
    # Handle multi-level columns from yfinance
    if hasattr(df.columns, 'levels') and len(df.columns.levels) > 1:
        close = df['Close'][ticker].dropna().tolist() if ticker in df['Close'].columns else df['Close'].iloc[:, 0].dropna().tolist()
        high = df['High'][ticker].dropna().tolist() if ticker in df['High'].columns else df['High'].iloc[:, 0].dropna().tolist()
        low = df['Low'][ticker].dropna().tolist() if ticker in df['Low'].columns else df['Low'].iloc[:, 0].dropna().tolist()
        vol = df['Volume'][ticker].dropna().tolist() if ticker in df['Volume'].columns else df['Volume'].iloc[:, 0].dropna().tolist()
    else:
        close = df['Close'].dropna().tolist()
        high = df['High'].dropna().tolist()
        low = df['Low'].dropna().tolist()
        vol = df['Volume'].dropna().tolist()
    
    return close, high, low, vol


def check_triple_signal(close, high, low):
    """
    Check 3 technical conditions for paper trading entry boost:
    1. MACD cross (MACD line crosses above signal)
    2. Bollinger Band expanding (bandwidth increasing)
    3. Above rising 20MA (price > 20MA and 20MA slope positive)
    
    Returns dict with individual checks and total score_boost (0-3).
    """
    result = {
        "macd_cross": False,
        "bb_expanding": False,
        "above_rising_ma": False,
        "triple_signal": False,
        "score_boost": 0,
    }
    
    if len(close) < 35:
        return result
    
    # 1. MACD cross
    macd = compute_macd(close)
    if macd and len(macd['histogram']) >= 2:
        # MACD histogram turned positive in last 3 bars
        hist = macd['histogram']
        if any(hist[-i] > 0 and hist[-i-1] <= 0 for i in range(1, min(4, len(hist)))):
            result["macd_cross"] = True
    
    # 2. Bollinger Band expanding
    bb = compute_bollinger(close)
    if bb and len(bb['bandwidth']) >= 5:
        bw = bb['bandwidth']
        # Bandwidth increasing over last 3 bars
        if bw[-1] > bw[-2] > bw[-3]:
            result["bb_expanding"] = True
    
    # 3. Above rising 20MA
    if len(close) >= 20:
        ma20_now = sum(close[-20:]) / 20
        ma20_prev = sum(close[-21:-1]) / 20 if len(close) >= 21 else ma20_now
        if close[-1] > ma20_now and ma20_now > ma20_prev:
            result["above_rising_ma"] = True
    
    # Score
    boost = sum([result["macd_cross"], result["bb_expanding"], result["above_rising_ma"]])
    result["score_boost"] = boost
    result["triple_signal"] = boost == 3
    
    return result
