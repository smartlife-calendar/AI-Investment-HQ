# StockIQ Pipeline 架構 v2

## 現狀診斷

### 痛點清單

| # | 痛點 | 症狀 | 根因 |
|---|------|------|------|
| P1 | **Cron 持續失敗** | daily-pulse 5天連錯、market-monitor 13錯 | Claude API 寫8000 token長文常截斷/超時 |
| P2 | **數據不同步** | 首頁同時顯示「熊市警告」+「循環性牛市」 | market_context / market_regime / portfolio 沒有自動更新，散落在不同手動流程 |
| P3 | **劇本斷裂** | 每篇文章不知道前一天劇本是什麼 | 沒有 scenarios.json，靠 Claude 從前文 HTML 反推（常失敗） |
| P4 | **歸因停在情緒層** | 「CXMT解禁→MU跌」缺物理量 | 沒有供應鏈資料庫（產能/合約價/訂單簿） |
| P5 | **缺非價格確認** | SPY 破200MA但沒看利率/信用/廣度 | pipeline 只餵價格數據給 Claude |
| P6 | **新聞空殼** | newsroom findings 沒 ticker、沒數據 | reporters 只回標題級資訊，沒有結構化輸出 |
| P7 | **FMEA 假精確** | RPN 280 vs 245 無實質差異 | S/O/D 評分靠直覺，無歷史基準 |
| P8 | **機率無錨** | 45%→多少算合理？沒有依據 | 沒有追蹤歷史命中率 |

---

## 新架構：四層分離

```
┌─────────────────────────────────────────────────────┐
│                    Layer 4: 發佈層                    │
│   wrap_html() + QA + git push                        │
│   改善: 不變，但 QA 加入非價格確認檢查               │
└────────────────────────┬────────────────────────────┘
                         │
┌────────────────────────▼────────────────────────────┐
│                    Layer 3: 敘事層                    │
│   Claude 只寫分析判斷段（~2000 token）               │
│   改善: P1(截斷) P7(FMEA) P8(機率)                  │
└────────────────────────┬────────────────────────────┘
                         │
┌────────────────────────▼────────────────────────────┐
│                    Layer 2: 結構層                    │
│   模板引擎：劇本結算 + 漲跌表 + FMEA + SOP          │
│   改善: P3(劇本斷裂) P4(歸因) P6(新聞)              │
└────────────────────────┬────────────────────────────┘
                         │
┌────────────────────────▼────────────────────────────┐
│                    Layer 1: 數據層                    │
│   純 Python + API，不用 Claude                       │
│   改善: P2(不同步) P5(非價格確認)                    │
└─────────────────────────────────────────────────────┘
```

---

## Layer 1: 數據層（純規則，不用 Claude）

### 解決痛點
- **P2**: 首頁 widget 數據不同步
- **P5**: 缺非價格確認變數

### 新增腳本: `scripts/update_market_data.py`

**Cron**: 每天 02:00 UTC（美股收盤後30分鐘）
**耗時**: ~30秒（純 API 呼叫）
**成本**: $0（yfinance + FRED 免費）

```
輸入:
  yfinance: SPY, QQQ, VIX, ^TNX, 21檔追蹤標的
  FRED API: HY credit spread (BAMLH0A0HYM2), 
            10Y-2Y spread (T10Y2Y)
  yfinance: NYSE advance/decline (^ADR)

輸出:
  data/market_context.json    ← 現有，自動更新
  data/market_regime.json     ← 現有，自動判定體制
  data/macro_context.json     ← 新增
  data/paper_portfolio.json   ← 現有，NAV 自動更新
  data/paper_portfolio_2.json ← 現有，價格自動更新
```

#### `macro_context.json` 結構（新增）
```json
{
  "date": "2027-01-01",
  "us_10y_yield": 4.52,
  "us_10y_2y_spread": 0.33,
  "hy_credit_spread": 3.12,
  "hy_spread_3m_avg": 2.98,
  "hy_spread_signal": "widening",
  "nyse_adv_dec_ratio": 0.42,
  "nyse_breadth_signal": "weak",
  "dxy": 108.2,
  "interpretation": {
    "rates": "利率持平，未確認股市壓力來自貨幣緊縮",
    "credit": "信用利差擴大 +14bp，企業債市場開始定價風險",
    "breadth": "漲跌比 0.42，廣度確認下跌非個股事件"
  }
}
```

#### 體制自動判定規則
```python
if spy_vs_200ma > 2:
    regime = "strong_bull"
elif spy_vs_200ma > 0:
    regime = "bull" 
elif spy_vs_200ma > -3 and vix < 25:
    regime = "correction"
elif spy_vs_200ma > -3 and vix >= 25:
    regime = "technical_bear"
elif credit_spread_widening and breadth_weak:
    regime = "fundamental_bear"
else:
    regime = "caution"
```

---

## Layer 2: 結構層（模板引擎，不用 Claude）

### 解決痛點
- **P3**: 劇本斷裂（scenarios.json 提供連續性）
- **P4**: 歸因停在情緒層（supply_chain_db 提供物理量）
- **P6**: 新聞空殼（結構化新聞匹配）

### 2a. 劇本引擎 — `scripts/scenario_engine.py`

**解決**: 每篇文章不知道前一天劇本

```
輸入: 
  data/scenarios.json          ← 當前活躍劇本+門檻
  data/market_context.json     ← 今日收盤
  data/scenarios_history.json  ← 歷史命中率

輸出:
  data/scenarios.json (更新後)
  settlement_html (結算段 HTML)
  new_scenarios_html (新劇本段 HTML)
```

#### `scenarios.json` 結構（新增）
```json
{
  "active_date": "2027-01-01",
  "source_article": "2027-01-01-pulse.html",
  "scenarios": [
    {
      "id": "2027W01-A",
      "label": "年末稅損賣壓結束反彈",
      "probability": 20,
      "thresholds": {
        "upgrade": {"condition": "SPY > 734 連2天", "target_prob": 40},
        "downgrade": {"condition": "SPY 量能>1.2x 且繼續跌", "target_prob": 5}
      },
      "settlement_rules": [
        {"metric": "spy_close", "operator": ">", "value": 734, "consecutive_days": 2, "result": "upgrade"},
        {"metric": "spy_close_with_volume", "operator": "<", "value": 723, "volume_threshold": 1.2, "result": "downgrade"}
      ],
      "status": "active",
      "physical_basis": "VIX 17.69 < 25 恐慌線；年末稅損賣壓結束可能反彈"
    }
  ],
  "probability_budget": {
    "allocated": 85,
    "unallocated": 15,
    "unallocated_reason": "地緣事件、突發政策"
  }
}
```

#### 結算邏輯（純規則，不用 Claude）
```python
for scenario in active_scenarios:
    for rule in scenario['settlement_rules']:
        metric_value = market_data[rule['metric']]
        if evaluate(metric_value, rule['operator'], rule['value']):
            scenario['probability'] = rule['target_prob']
            scenario['status'] = rule['result']
            log_settlement(scenario, metric_value)
```

### 2b. 供應鏈資料庫 — `data/supply_chain_db.json`

**解決**: 歸因缺物理量

```json
{
  "last_updated": "2027-01-01",
  "sectors": {
    "memory": {
      "players": {
        "MU": {
          "revenue_breakdown": {"DRAM": 0.65, "NAND": 0.10, "HBM": 0.25},
          "hbm_market_share": 0.25,
          "source": "FY2027 Q1 earnings call 12/17",
          "last_verified": "2026-12-17"
        },
        "CXMT": {
          "dram_capacity_kwpm": 120,
          "global_dram_share_pct": 5,
          "hbm_capable": false,
          "source": "TrendForce 2026/12 report",
          "last_verified": "2026-12-15"
        }
      },
      "contract_prices": {
        "ddr5_8gb": {"price": 2.85, "trend": "flat", "source": "TrendForce Q1 forecast"},
        "hbm3e_8hi": {"price": null, "trend": "firm", "source": "估計，合約價未公開", "verified": false}
      }
    },
    "equipment": {
      "wfe_forecast": {
        "2027": {"value_bn": 105, "yoy_pct": 5, "source": "SEMI Nov 2026"},
        "2028": {"value_bn": 110, "yoy_pct": 5, "source": "SEMI Nov 2026"}
      },
      "players": {
        "ASML": {"backlog_bn": 39, "source": "Q3 2026 earnings", "last_verified": "2026-10-16"},
        "LRCX": {"backlog_bn": null, "source": "需補", "last_verified": null},
        "AMAT": {"backlog_bn": null, "source": "需補", "last_verified": null}
      }
    }
  },
  "update_rules": "財報季後手動更新。每個數字必須標 source + last_verified。null = 資料缺失，文章中標「待查」。"
}
```

#### 歸因模板（自動生成，不用 Claude）
```python
def build_attribution(ticker, price_change, supply_chain_db, news):
    """
    MU -2.6% → 自動查:
    1. supply_chain_db → CXMT 產能 12萬片/月 (全球DRAM 5%)
    2. supply_chain_db → MU HBM 營收佔 25%, CXMT 不做 HBM
    3. news → CXMT 解禁(Reuters 12/28), Apple 採購(未確認)
    4. 結論: 壓力來自估值壓縮而非訂單流失
    
    如果 supply_chain_db 缺數據 → 標「物理量待查」
    如果 news 沒找到 → 標「原因待查」
    """
```

### 2c. 結構化新聞匹配 — 改造 `fetch_news_headlines()`

**解決**: 新聞空殼

```
現在: Google News RSS → 標題列表 → 塞給 Claude
改成: Google News RSS → 結構化匹配 → 歸因模板

規則:
  每個 |change| > 2% 的標的:
    1. 搜新聞 → 找到 → 標「新聞確認: [來源] [標題]」
    2. 搜新聞 → 沒找到 → 標「⚠️ 原因待查」
    3. 新聞 vs 數據矛盾 → 標「❌ 新聞說X但數據顯示Y」
    4. 新聞 + supply_chain_db → 組合歸因
```

### 2d. 文章結構模板 — `scripts/article_template.py`

**解決**: Claude 寫整篇 → 改成模板+填空

```
文章結構 (固定):
  1. 劇本結算    ← scenario_engine 自動生成
  2. 核心判斷    ← 模板 + 數據填入
  3. 漲跌圖 SVG  ← svg_performance_bars 自動生成
  4. 個股歸因    ← supply_chain_db + news 自動生成
  5. VIX SPC 圖  ← svg_vix_spc 自動生成
  6. 非價格確認  ← macro_context.json 自動填入 [新增]
  7. FMEA 表     ← fmea 模板自動生成
  8. RPN 圖 SVG  ← svg_rpn_bars 自動生成
  9. [分析判斷]  ← Claude 寫 (~2000 token) [唯一用 Claude 的地方]
  10. 新劇本     ← scenario_engine 自動生成
  11. 投資人SOP  ← 模板自動生成
  12. 時間軸 SVG ← 自動生成
  13. 免責聲明   ← 固定文字

Claude 只負責第 9 段:
  輸入: 結構化數據摘要 (~1500 token)
  輸出: 分析判斷 (~2000 token)
  → 截斷風險極低
  → 不需要記住前文（結算段已自動處理）
```

---

## Layer 3: 敘事層（Claude 精簡使用）

### 解決痛點
- **P1**: 截斷/超時（8000→2000 token）
- **P7**: FMEA 假精確
- **P8**: 機率無錨

### Claude Prompt 精簡化

```
現在: 
  給 Claude 3000 token 上下文
  要求寫 8000 token 完整文章
  → 截斷率 ~40%, 超時率 ~30%

改成:
  給 Claude 1500 token 結構化摘要:
    - 今日數據（5行）
    - 非價格確認（3行）
    - 供應鏈物理量（5行）
    - 歷史基準（3行）
  要求寫 2000 token 分析判斷段:
    - 核心矛盾是什麼
    - 傳導鏈判斷
    - 信心等級 + 理由
  → 預估截斷率 <5%, 超時率 <10%
```

### FMEA 改制

```
現在: S=8 O=7 D=5 RPN=280 ← 假精確
改成: 
  嚴重度: 高/中/低 (3檔)
  發生率: 高/中/低 (3檔)  
  偵測度: 高/中/低 (3檔)
  排序: 高高高 > 高高中 > ... (定性排序)
  呈現: 只標「最高風險」「次高」「監控中」
  
  或者保留數字但:
  → 來源標註: S=8 (歷史上SPY破200MA平均跌幅8.3%)
  → O=7 (過去20次中14次持續下跌)
  → 有錨的數字 vs 沒錨的數字
```

### 機率校準

```
新增: data/scenarios_history.json

追蹤每個劇本的最終結果:
{
  "history": [
    {
      "id": "2026W52-A",
      "label": "板塊輪動1月回歸",
      "initial_prob": 50,
      "final_prob": 15,
      "outcome": "failed",
      "outcome_date": "2026-12-31",
      "reason": "SPY 破 200MA"
    }
  ],
  "calibration": {
    "total_scenarios": 12,
    "correct_direction": 7,
    "hit_rate": 0.58,
    "note": "高機率劇本(>50%)命中率 4/5=80%, 低機率劇本命中率 3/7=43%"
  }
}

→ 文章中寫:「基於過去12個劇本的校準(命中率58%)，
  本期修正擴散機率 45%，歷史上同類型情境實現率約 60%」
```

---

## Layer 4: 發佈層

### QA 新增檢查項

```python
# 現有
check_date_consistency()
check_number_consistency()  
check_fmea_after_disclaimer()

# 新增
check_macro_confirmation()    # 每個價格判斷必須有非價格確認
check_physical_quantities()   # 歸因段必須引用 supply_chain_db
check_scenario_settlement()   # 前文劇本必須結算
check_news_attribution()      # >2% mover 必須有新聞或標「待查」
check_probability_budget()    # 機率總和 = 100% (含殘差)
```

---

## 實施順序

| Phase | 內容 | 解決痛點 | 工時 | 依賴 |
|-------|------|----------|------|------|
| **1** | `update_market_data.py` + `macro_context.json` | P2, P5 | 1天 | 無 |
| **2** | `scenarios.json` + `scenario_engine.py` | P3, P8 | 2天 | Phase 1 |
| **3** | `supply_chain_db.json` + 歸因模板 | P4 | 1天 | 手動建資料 |
| **4** | `article_template.py` 改造 + Claude 精簡 | P1, P7 | 3天 | Phase 1-3 |
| **5** | 新聞結構化 + QA 新檢查 | P6 | 1天 | Phase 4 |

**Phase 1 今天可做**, 1/4 開盤前完成。

---

## 預期效果

| 指標 | 現在 | 目標 |
|------|------|------|
| Cron 成功率 | ~40% | >90% |
| QA 通過率 | ~30% | >80% |
| Claude token/篇 | ~12000 (in+out) | ~3500 |
| 劇本結算覆蓋率 | ~20% (手動才有) | 100% |
| 歸因有物理量 | 0% | >80% |
| 非價格確認 | 0% | 100% |
| 數據更新延遲 | 手動(0-48h) | 自動(<1h) |
| 文章生成時間 | ~5min (常超時) | ~90s |
| 物理量覆蓋率 | 0% | >80% (每篇≥1個) |
| 行動可執行度 | 「留意風險」 | 部位%+停損+加碼條件 |
| 樣本可稽核 | 21檔畫11檔 | 21檔全列 |

---

## 付費級前置條件（與架構對應）

| 前置條件 | 需要的模組 | Phase |
|----------|-----------|-------|
| 連續 30 篇結算無誤 | scenario_engine.py | 2 |
| 機率校準公開 | scenarios_history.json | 2 |
| 每篇≥1 物理量 | supply_chain_db.json | 3 |
| 行動框架可執行 | position_sizing (新增) | 4 |
| hyperscaler capex 對帳表 | capex_tracker.json (新增) | 3 |

### 新增: `data/capex_tracker.json`

逐季追蹤 12 家 hyperscaler 的 capex guidance vs 實際:

```json
{
  "last_updated": "2027-01-01",
  "hyperscalers": {
    "MSFT": {
      "quarters": [
        {
          "quarter": "FY2027-Q1",
          "guidance_capex_bn": 15.8,
          "actual_capex_bn": null,
          "earnings_date": "2027-01-28",
          "commentary": "Azure capacity constrained, guided acceleration",
          "source": "Q4 FY2026 earnings call",
          "vs_previous": "+12% QoQ guided"
        }
      ]
    }
  }
}
```

### 新增: position_sizing 模組

```python
def calculate_position(signal, portfolio_value, risk_budget_pct=2):
    """
    輸入: 信號強度、組合總值、風險預算
    輸出: 部位金額、股數、停損價、加碼條件
    
    規則:
    - 單一部位 ≤ 風險預算 (預設 2% of portfolio)
    - 停損距離決定部位大小 (ATR-based)
    - 加碼條件: 必須有新的確認信號
    - 總曝險 ≤ 80% of portfolio
    """
```
