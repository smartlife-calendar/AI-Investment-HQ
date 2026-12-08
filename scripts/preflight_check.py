#!/usr/bin/env python3
"""
StockIQ Preflight Check — 在 data pipeline 前跑的健康檢查
如果環境有問題，立即失敗並報錯（不要等 24h 超時才知道）
"""
import os, sys, json, urllib.request
from datetime import datetime, timezone

def check():
    errors = []
    warnings = []
    
    # 1. 確認 RUN_MODE
    run_mode = os.environ.get('RUN_MODE', '')
    if run_mode != 'cron':
        errors.append(f"RUN_MODE={run_mode!r}, expected 'cron'. 可能跑錯服務了！")
    
    # 2. 確認 GH_TOKEN
    gh_token = os.environ.get('GH_TOKEN', '')
    if not gh_token:
        errors.append("GH_TOKEN 未設定 → 無法推送數據到 GitHub")
    else:
        # Test token validity
        try:
            req = urllib.request.Request(
                "https://api.github.com/repos/smartlife-calendar/AI-Investment-HQ",
                headers={"Authorization": f"token {gh_token}", "User-Agent": "StockIQ"}
            )
            resp = urllib.request.urlopen(req, timeout=10)
            if resp.status != 200:
                errors.append(f"GH_TOKEN 無效: HTTP {resp.status}")
        except Exception as e:
            errors.append(f"GH_TOKEN 驗證失敗: {e}")
    
    # 3. 確認關鍵腳本存在
    scripts = [
        'scripts/update_data.py',
        'scripts/paper_trading.py', 
        'scripts/collect_sector_flow.py',
        'scripts/update_briefing.py',
    ]
    for s in scripts:
        if not os.path.exists(s):
            errors.append(f"腳本不存在: {s}")
    
    # 4. 確認 Python 套件
    try:
        import yfinance
    except ImportError:
        errors.append("yfinance 未安裝")
    
    try:
        import requests
    except ImportError:
        errors.append("requests 未安裝")
    
    # 5. 確認不是週末（避免空跑）
    now = datetime.now(timezone.utc)
    if now.weekday() >= 5:  # Sat/Sun
        warnings.append(f"今天是{['Mon','Tue','Wed','Thu','Fri','Sat','Sun'][now.weekday()]}，市場休市")
    
    # 6. 確認 Yahoo Finance 可用
    try:
        req = urllib.request.Request(
            "https://query1.finance.yahoo.com/v8/finance/chart/AAPL?range=1d&interval=1d",
            headers={"User-Agent": "Mozilla/5.0"}
        )
        resp = urllib.request.urlopen(req, timeout=10)
        if resp.status != 200:
            warnings.append(f"Yahoo Finance API: HTTP {resp.status}")
    except Exception as e:
        warnings.append(f"Yahoo Finance API 不可用: {e}")
    
    # Report
    print(f"{'='*50}")
    print(f"StockIQ Preflight Check — {now.strftime('%Y-%m-%d %H:%M UTC')}")
    print(f"{'='*50}")
    
    if errors:
        print(f"\n🔴 ERRORS ({len(errors)}):")
        for e in errors:
            print(f"  ❌ {e}")
        print(f"\n⛔ Preflight FAILED — data pipeline 不會啟動")
        sys.exit(1)
    
    if warnings:
        print(f"\n🟡 WARNINGS ({len(warnings)}):")
        for w in warnings:
            print(f"  ⚠️ {w}")
    
    print(f"\n✅ Preflight PASSED — 環境正常，開始跑 data pipeline")
    print(f"  RUN_MODE={run_mode}")
    print(f"  GH_TOKEN={'***' + gh_token[-4:] if gh_token else 'MISSING'}")
    print(f"  Scripts: {len(scripts)} found")
    sys.exit(0)

if __name__ == '__main__':
    check()
