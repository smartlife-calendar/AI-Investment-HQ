# StockIQ Pipeline v2：可重複執行的成長架構

## 設計原則

1. **數據只有一個源頭**：同一數字不會出現在兩個地方
2. **規則能做的不用 Claude**：結算、日期、填數、排版全自動
3. **Claude 只做判斷**：2000 token 分析段，不寫整篇文章
4. **每個產出都可稽核**：21 檔就列 21 檔，推估就標方法
5. **錯了就結算**：劇本命中率是護城河，不是負擔

---

## 系統總覽

```
每日 02:00 UTC
┌──────────────────────────────────────────────────────┐
│  Stage 1: COLLECT（數據收集）                         │
│  update_market_data.py                                │
│  輸入: yfinance + FRED                                │
│  輸出: 6 個 JSON                                      │
│  QA: 數據完整性 + 時效性                              │
│  耗時: ~30s  |  成本: $0  |  失敗率: <5%              │
└──────────────────────┬───────────────────────────────┘
                       ▼
每日 02:05 UTC
┌──────────────────────────────────────────────────────┐
│  Stage 2: SETTLE（劇本結算）                          │
│  scenario_engine.py                                   │
│  輸入: scenarios.json + market_data                    │
│  輸出: settlement_html + updated scenarios.json       │
│  QA: 機率加總 = 100%，門檻有數字                      │
│  耗時: ~5s   |  成本: $0  |  失敗率: ~0%              │
└──────────────────────┬───────────────────────────────┘
                       ▼
每日 02:10 UTC
┌──────────────────────────────────────────────────────┐
│  Stage 3: ATTRIBUTE（歸因組裝）                       │
│  attribution_engine.py                                │
│  輸入: market_data + supply_chain_db + news + factdb  │
│  輸出: attribution_html（每個 mover 的歸因段）        │
│  QA: >2% mover 必有歸因或「待查」                     │
│  耗時: ~30s  |  成本: $0  |  失敗率: <5%              │
└──────────────────────┬───────────────────────────────┘
                       ▼
每日 02:15 UTC
┌──────────────────────────────────────────────────────┐
│  Stage 4: ANALYZE（Claude 判斷）                      │
│  analyze.py                                           │
│  輸入: 結構化摘要 ~1500 token                         │
│  輸出: 分析判斷段 ~2000 token                         │
│  QA: 不超過 2500 token，不含數字（數字由模板填）      │
│  耗時: ~30s  |  成本: ~$0.02  |  失敗率: <10%         │
└──────────────────────┬───────────────────────────────┘
                       ▼
每日 02:20 UTC
┌──────────────────────────────────────────────────────┐
│  Stage 5: ASSEMBLE（文章組裝）                        │
│  article_assembler.py                                 │
│  輸入: settlement + attribution + analysis + charts   │
│  輸出: 完整 HTML                                      │
│  QA: 26 項檢查（見下方）                              │
│  耗時: ~10s  |  成本: $0  |  失敗率: ~0%              │
└──────────────────────┬───────────────────────────────┘
                       ▼
每日 02:25 UTC
┌──────────────────────────────────────────────────────┐
│  Stage 6: PUBLISH（發佈）                             │
│  QA ≥ 70 → 發佈                                      │
│  QA 60-69 → 發佈但標「待審」                          │
│  QA < 60 → 存 draft，通知人工                         │
│  耗時: ~15s  |  成本: $0                              │
└──────────────────────────────────────────────────────┘

總耗時: ~2 分鐘（現在 ~5 分鐘常超時）
總成本: ~$0.02/篇（現在 ~$0.10/篇）
預估成功率: >90%（現在 ~40%）
```

---

## Stage 1: COLLECT — 數據收集

### 腳本: `scripts/update_market_data.py`

#### 輸出檔案

| 檔案 | 內容 | 更新頻率 | 消費者 |
|------|------|----------|--------|
| `data/market_snapshot.json` | SPY/QQQ/VIX/21檔收盤+漲跌+量能 | 每日 | Stage 2,3,5 |
| `data/macro_context.json` | 10Y yield/信用利差/廣度/DXY | 每日 | Stage 3,4 |
| `data/market_regime.json` | 體制判定(bull/correction/bear) | 每日 | 首頁 widget |
| `data/market_context.json` | SPY vs 200MA/VIX/恐懼指數 | 每日 | 首頁 widget |
| `data/paper_portfolio.json` | P1 NAV + 持倉價格 | 每日 | 首頁 widget |
| `data/paper_portfolio_2.json` | P2 觀察清單價格 | 每日 | 首頁 widget |

#### `market_snapshot.json` 結構

```json
{
  "date": "2027-01-04",
  "generated_at": "2027-01-04T02:01:00Z",
  "index": {
    "SPY": {"close": 723.41, "change_pct": -0.85, "volume": 35200000, "vol_ratio": 1.08, "sma200": 734.29, "vs_sma200_pct": -1.48},
    "QQQ": {"close": 662.52, "change_pct": -1.06, "volume": 28100000, "vol_ratio": 0.95},
    "VIX": {"close": 17.69, "change_pct": 13.48, "prev_close": 15.59}
  },
  "tracked": {
    "NVDA": {"close": 135.20, "change_pct": -1.31, "volume": 42000000, "vol_ratio": 0.85},
    "MU":   {"close": 680.03, "change_pct": -2.60, "volume": 18000000, "vol_ratio": 1.20}
  },
  "big_movers": ["MU", "AXTI", "AAOI", "VST", "COHR"],
  "up_count": 0,
  "down_count": 21,
  "total_tracked": 21
}
```

#### `macro_context.json` 結構

```json
{
  "date": "2027-01-04",
  "us_10y_yield": 4.52,
  "us_10y_yield_1w_chg": 0.08,
  "us_2y_yield": 4.19,
  "us_10y_2y_spread": 0.33,
  "hy_credit_spread": 3.12,
  "hy_spread_1w_chg": 0.14,
  "hy_spread_signal": "widening_slow",
  "nyse_adv_dec_ratio": 0.42,
  "nyse_breadth_5d_avg": 0.55,
  "breadth_signal": "weak",
  "dxy": 108.2,
  "dxy_1w_chg": 0.5,
  "confirmation_matrix": {
    "spy_down_confirmed_by": ["breadth_weak", "hy_widening"],
    "spy_down_not_confirmed_by": ["vix_below_20", "rates_stable"],
    "interpretation": "價格下跌有廣度和信用確認，但波動率和利率不配合 → 機械賣壓可能性高於基本面重定價"
  }
}
```

#### Stage 1 QA

| 檢查項 | 條件 | 動作 |
|--------|------|------|
| 數據時效 | snapshot.date = 今天 | ❌ → retry 10min×3 |
| SPY 有值 | spy.close > 0 | ❌ → abort |
| 21 檔完整 | tracked 數量 = 21 | ⚠️ → 缺少的標「數據缺失」 |
| 量能合理 | 0.1 < vol_ratio < 5.0 | ⚠️ → 異常值標記 |
| 利率有值 | 10y_yield > 0 | ⚠️ → 缺少時用前日值 |

---

## Stage 2: SETTLE — 劇本結算

### 腳本: `scripts/scenario_engine.py`

#### 核心邏輯（純規則，不用 Claude）

```python
def settle_scenarios(scenarios, market_data):
    """
    每個劇本有 settlement_rules:
    [
      {"metric": "spy_close", "op": "<", "value": 735, 
       "result": "downgrade", "target_prob": 15,
       "label": "SPY 跌破 $735 警戒線"}
    ]
    
    逐條比對 market_data → 觸發/未觸發 → 更新機率
    """
    results = []
    for scenario in scenarios['active']:
        for rule in scenario['settlement_rules']:
            actual = get_metric(market_data, rule['metric'])
            triggered = evaluate(actual, rule['op'], rule['value'])
            results.append({
                'scenario_id': scenario['id'],
                'rule': rule['label'],
                'threshold': rule['value'],
                'actual': actual,
                'triggered': triggered,
                'action': rule['result'] if triggered else 'no_change',
                'new_prob': rule['target_prob'] if triggered else scenario['probability']
            })
    
    # 機率預算檢查
    total = sum(s['probability'] for s in scenarios['active'])
    scenarios['probability_budget']['allocated'] = total
    scenarios['probability_budget']['unallocated'] = 100 - total
    
    return results
```

#### `scenarios.json` 結構

```json
{
  "active_date": "2027-01-01",
  "source_article": "2027-01-01-pulse.html",
  "active": [
    {
      "id": "2027W01-A",
      "label": "年末稅損賣壓結束反彈",
      "probability": 20,
      "prev_probability": 15,
      "created_date": "2027-01-01",
      "settlement_rules": [
        {
          "metric": "spy_close",
          "op": ">",
          "value": 734,
          "consecutive_days": 2,
          "result": "upgrade",
          "target_prob": 40,
          "label": "SPY 連 2 天收在 $734+ (200MA 上方)"
        },
        {
          "metric": "spy_close_and_volume",
          "op": "down_with_volume",
          "value": {"price": 723, "vol_ratio": 1.2},
          "result": "downgrade",
          "target_prob": 5,
          "label": "SPY 跌破 $723 且量能 >1.2x"
        }
      ],
      "physical_basis": "VIX 17.69 < 25 恐慌線；年末稅損賣壓到期",
      "non_price_check": "信用利差未擴大 → 支持機械賣壓假說",
      "action_if_triggered": {
        "upgrade": "SPY ETF 可恢復正常倉位",
        "downgrade": "出場觀望"
      }
    }
  ],
  "probability_budget": {
    "allocated": 85,
    "unallocated": 15,
    "unallocated_reason": "地緣事件、突發政策"
  }
}
```

#### `scenarios_history.json` — 命中率累積

```json
{
  "history": [
    {
      "id": "2026W52-A",
      "label": "板塊輪動1月回歸",
      "initial_prob": 50,
      "final_prob": 15,
      "outcome": "failed",
      "outcome_date": "2026-12-31",
      "settled_by": "SPY 破 200MA",
      "days_to_settle": 3
    }
  ],
  "calibration": {
    "total_settled": 0,
    "high_prob_hit_rate": null,
    "mid_prob_hit_rate": null,
    "low_prob_hit_rate": null,
    "last_calibration_date": null,
    "note": "需累積 30+ 個已結算劇本才有統計意義"
  },
  "calibration_rules": {
    "high_prob": ">= 50%",
    "mid_prob": "25-49%",
    "low_prob": "< 25%",
    "ideal_high_hit_rate": "50-70%",
    "ideal_mid_hit_rate": "25-49%",
    "ideal_low_hit_rate": "< 25%",
    "recalibration_trigger": "任一區間偏離理想值 >15pp"
  }
}
```

#### Stage 2 QA

| 檢查項 | 條件 | 動作 |
|--------|------|------|
| 機率加總 | allocated + unallocated = 100 | ❌ → 自動修正並標記 |
| 每個劇本有門檻 | settlement_rules ≥ 1 | ❌ → 不生成新劇本段 |
| 門檻有具體數字 | value is number | ❌ → 拒絕模糊條件 |
| 結算有結果 | 每條 rule 有 triggered/not | ✅ → 自動生成結算 HTML |
| 前文劇本全結算 | active 中無過期劇本 | ⚠️ → 過期劇本強制結算為「未驗證」|

---

## Stage 3: ATTRIBUTE — 歸因組裝

### 腳本: `scripts/attribution_engine.py`

#### 歸因三層（必須全到，缺的標明）

```
Layer A: 價格現象（自動，從 market_snapshot）
  MU -2.6%, 量能 1.2x
  
Layer B: 新聞觸發（自動，從 Google News RSS + newsroom）
  Reuters 12/28: CXMT 移出五角大廈清單
  24/7 Wall St. 12/29: Apple 考慮採購 CXMT 晶片（未確認）

Layer C: 物理量傳導（從 supply_chain_db，缺失標「待查」）
  CXMT DRAM 產能: 12萬片/月 (全球 ~5%)  [TrendForce 2026/12]
  CXMT 做 HBM: ❌ → 對 MU HBM 業務無直接競爭
  MU 營收: DRAM 65% / HBM 25% / NAND 10%  [FY27 Q1 call]
  HBM 合約價: ⚠️ 待查（未公開，推估持平）
  → 結論: 壓力來自估值壓縮而非訂單流失

Layer D: 非價格確認（從 macro_context）
  信用利差: +14bp → 確認風險定價
  廣度: 0.42 → 確認非個股事件
  利率: 持平 → 不確認貨幣緊縮壓力
  → 矛盾: VIX 17.69 不配合 → 機械賣壓可能性 > 基本面重定價
```

#### `supply_chain_db.json` — 物理量資料庫

```json
{
  "last_updated": "2027-01-01",
  "update_schedule": "財報季後手動更新，每月 TrendForce 報告後更新合約價",
  "rules": {
    "every_number_needs": ["value", "source", "last_verified"],
    "null_means": "文章中標「⚠️ 待查」",
    "estimate_means": "文章中標「推估: [方法]，誤差 ±X%」"
  },
  "sectors": {
    "memory": {
      "market_data": {
        "global_dram_capacity_kwpm": 1500,
        "global_nand_capacity_kwpm": 800,
        "source": "TrendForce 2026/12",
        "last_verified": "2026-12-15"
      },
      "players": {
        "MU": {
          "revenue_breakdown_pct": {"DRAM": 65, "HBM": 25, "NAND": 10},
          "hbm_market_share_pct": 25,
          "gross_margin_pct": 84.6,
          "quarterly_revenue_bn": 63.6,
          "revenue_growth_yoy_pct": 366,
          "source": "FY2027 Q1 earnings 12/17",
          "last_verified": "2026-12-17"
        },
        "CXMT": {
          "dram_capacity_kwpm": 120,
          "global_dram_share_pct": 5,
          "hbm_capable": false,
          "pentagon_delisted": "2026-12-28",
          "apple_procurement": {"status": "unconfirmed", "source": "24/7 Wall St. 12/29"},
          "source": "TrendForce 2026/12 + Reuters 12/28",
          "last_verified": "2026-12-28"
        }
      },
      "contract_prices": {
        "ddr5_8gb": {"price_usd": 2.85, "trend": "flat", "forecast": "Q1 decline expected", "source": "TrendForce"},
        "hbm3e_8hi": {"price_usd": null, "trend": "firm", "note": "合約價未公開", "estimate": {"method": "封裝成本+良率推估", "range": "$15-20/unit", "confidence": "low"}}
      }
    },
    "equipment": {
      "wfe_forecast": {
        "2027_bn": 105, "2027_yoy_pct": 5,
        "2028_bn": 110, "2028_yoy_pct": 5,
        "source": "SEMI Nov 2026"
      },
      "players": {
        "ASML": {"backlog_bn": 39, "source": "Q3 2026 earnings", "last_verified": "2026-10-16"},
        "LRCX": {"backlog_bn": null, "source": "需補", "last_verified": null},
        "AMAT": {"backlog_bn": null, "source": "需補", "last_verified": null}
      }
    }
  },
  "capex_tracker": {
    "last_updated": "2027-01-01",
    "hyperscalers": {
      "MSFT": [
        {"quarter": "FY27-Q1", "guided_bn": 15.8, "actual_bn": null, "earnings_date": "2027-01-28", "vs_prev_qoq": "+12%", "commentary": "Azure capacity constrained", "source": "FY26 Q4 call"}
      ],
      "GOOGL": [
        {"quarter": "CY26-Q4", "guided_bn": 13.0, "actual_bn": null, "earnings_date": "2027-02-04", "commentary": "AI infra investment sustained", "source": "CY26 Q3 call"}
      ],
      "META": [
        {"quarter": "CY26-Q4", "guided_bn": 10.5, "actual_bn": null, "earnings_date": "2027-01-29", "vs_prev_qoq": "+8%", "source": "CY26 Q3 call"}
      ],
      "AMZN": [
        {"quarter": "CY26-Q4", "guided_bn": 16.0, "actual_bn": null, "earnings_date": "2027-02-06", "source": "CY26 Q3 call"}
      ]
    },
    "summary": {
      "total_guided_q4_bn": 55.3,
      "trend": "acceleration",
      "consensus_risk": "revenue growth不足以支撐capex增速 → 4:1槓桿比",
      "next_update": "2027-01-28 (MSFT earnings)"
    }
  }
}
```

#### 歸因模板輸出

```html
<!-- 自動生成，不用 Claude -->
<h3>MU -2.6%：估值壓縮而非訂單流失</h3>
<p><strong>價格：</strong>MU $680.03(-2.6%)，量能 1.2x（正常偏高）。</p>
<p><strong>觸發：</strong>CXMT 12/28 移出五角大廈清單(Reuters)，Apple 採購傳聞(⚠️ 未確認)。</p>
<p><strong>傳導：</strong>CXMT DRAM 產能 12萬片/月（全球 5%），不做 HBM。MU 營收 HBM 佔 25%（FY27 Q1），CXMT 無法直接競爭。HBM 合約價 ⚠️ 待查（推估持平，方法：封裝成本+良率，誤差 ±20%）。壓力來源：forward PE 3.43 vs 歷史均值 12 → 市場在消化 Q2 guidance 失望，非新訂單衝擊。</p>
<p><strong>非價格確認：</strong>信用利差 +14bp ✓ | 廣度 0.42 ✓ | 利率持平 ✗ | VIX 17.69 不配合 ✗ → 2/4 確認，偏向機械賣壓。</p>
```

#### Stage 3 QA

| 檢查項 | 條件 | 動作 |
|--------|------|------|
| 大 mover 有歸因 | \|change\| > 2% 的標的都有 | ❌ → 缺的標「原因待查」|
| 歸因有物理量 | Layer C 不為空 | ⚠️ → 缺的標「物理量待查」|
| 物理量有 source | 每個數字有 source + date | ❌ → 拒絕無來源數字 |
| 非價格確認 | Layer D 不為空 | ⚠️ → 缺的標「非價格確認待補」|
| 新聞有日期 | 每則新聞有具體日期 | ⚠️ → 無日期的降低權重 |
| 推估有方法 | estimate 有 method + range | ❌ → 不允許無方法推估 |

---

## Stage 4: ANALYZE — Claude 判斷

### 腳本: `scripts/analyze.py`

#### Claude 輸入（結構化摘要，~1500 token）

```
=== 市場快照 ===
SPY $723.41(-0.8%), 200MA $734.29, 下方1.5%
VIX 17.69(+13.5%), 連6天低位後跳升
21檔: 0漲21跌, 量能1.08x

=== 非價格確認 ===
信用利差 +14bp (擴大) → 確認風險
廣度 0.42 → 確認非個股
利率持平 → 不確認緊縮
→ 2/4 確認，偏向機械賣壓

=== 劇本結算摘要 ===
A(反彈20%): SPY 未站回734 → 維持
B(修正擴散40%): MU $680.03 觸停損 → 邊緣
C(全面降溫30%→45%): 設備D3✓ VIX>17✓ → 全觸發

=== 物理量摘要 ===
MU: HBM 25%營收, CXMT不做HBM, 合約價推估持平
設備: ASML backlog $39B (10月), WFE +5% YoY
Capex: 4家hyperscaler Q4 guided $55.3B (+10% QoQ)

=== 要求 ===
寫分析判斷段（~2000字），回答：
1. 今天最重要的矛盾是什麼？
2. 傳導鏈判斷：機械賣壓 or 基本面重定價？證據？
3. 信心等級（高/中/低）+ 一句話理由
不要重複數字（模板已填），只寫判斷和推理。
```

#### Claude 輸出約束

- **最大 2500 token**（超過截斷風險極低）
- **不含具體數字**（數字由模板層填入，避免前後不一致）
- **必須回答三個問題**（矛盾、傳導判斷、信心）
- **可以用的標記**: `[HIGH_CONFIDENCE]` `[LOW_CONFIDENCE]` `[CONTRADICTION]`

#### Stage 4 QA

| 檢查項 | 條件 | 動作 |
|--------|------|------|
| 長度 | 500-2500 token | ❌ → 太短重試，太長截斷 |
| 三個問題 | 矛盾+傳導+信心都有 | ❌ → 重試（最多 2 次）|
| 不含數字 | 不出現具體股價 | ⚠️ → 自動刪除（由模板填）|
| 不含日期/星期 | 日期由模板層處理 | ⚠️ → 自動刪除 |
| 不含停損建議 | 停損由 position_sizing 算 | ⚠️ → 移至 SOP 段 |

---

## Stage 5: ASSEMBLE — 文章組裝

### 腳本: `scripts/article_assembler.py`

#### 固定結構（順序不變）

```
1. [自動] 劇本結算              ← scenario_engine 輸出
2. [自動] 結算對帳表 SVG        ← scenario_engine 數據
3. [自動] 核心判斷（模板+數據）  ← market_snapshot 填入
4. [自動] 時間標註              ← calendar 自動查星期
5. [自動] 漲跌圖 SVG            ← market_snapshot（21 檔全列）
6. [自動] 個股歸因段            ← attribution_engine 輸出
7. [自動] VIX SPC 圖 SVG        ← market_snapshot 歷史數據
8. [自動] 非價格確認段          ← macro_context 填入
9. [Claude] 分析判斷段          ← analyze.py 輸出
10. [自動] FMEA 表              ← 模板（排序用，標「定性評估」）
11. [自動] FMEA RPN 圖 SVG     ← FMEA 數據
12. [自動] 投資人行動 SOP       ← 模板 + position_sizing
13. [自動] 新劇本段             ← scenario_engine 輸出
14. [自動] 時間軸 SVG           ← calendar 查事件
15. [自動] 信心等級             ← analyze.py 標記
16. [固定] 免責聲明
```

**Claude 只負責第 9 段**。其他全自動。

#### FMEA 改制

```
舊: S=8 O=7 D=5 RPN=280 ← 假精確
新: 
  嚴重度: 高(8-10)/中(4-7)/低(1-3) — 附歷史依據
  發生率: 高/中/低 — 附頻率統計
  偵測度: 高/中/低 — 附確認信號數
  
  呈現:
  | 風險 | 等級 | 依據 | 處置 |
  | SPY 連4日跌 | 🔴 最高 | 歷史上 SPY 破200MA: 50%假破 30%修正 20%熊市 | 不加碼 |
  | MU 觸停損 | 🔴 高 | 距$680停損 $0.03 | 破即執行 |
  
  排序保留，但不算 RPN 數字。
  每個「依據」必須是可查的歷史統計或數據。
```

#### Position Sizing 模組

```python
def calculate_position(ticker, signal, portfolio, atr_14d):
    """
    輸入:
      ticker: 標的
      signal: buy/sell/hold
      portfolio: {nav, cash, positions, risk_budget_pct}
      atr_14d: 14日平均真實波幅
    
    輸出:
      position_size_usd: 部位金額
      shares: 股數
      stop_loss: 停損價 (entry - 2×ATR)
      take_profit: 目標價
      add_condition: 加碼條件（必須有新確認信號）
      max_portfolio_pct: 佔組合比例上限
    
    規則:
      1. 單一部位風險 ≤ risk_budget_pct (預設 2%)
      2. stop_distance = 2 × ATR
      3. position_size = (nav × risk_budget_pct) / stop_distance
      4. 總曝險 ≤ 80% of nav
      5. 同類股 ≤ 30% (如全部半導體 ≤ 30%)
    """
```

#### 核心判斷模板

```html
<p><strong>核心判斷：</strong>SPY 收 <strong>${spy_close}(${spy_change}%)</strong>，
${streak_desc}，200MA $${sma200}（${vs_sma200_desc}）。
量能 ${spy_volume}M 是 20 日均量的 <strong>${vol_ratio}x</strong>。
VIX 從 ${vix_prev} ${vix_direction}至 <strong>${vix_close}(${vix_change}%)</strong>。
${tracked_total} 檔追蹤標的中 ${up_count} 檔收漲、${down_count} 檔收跌。</p>

<p><small>時間標註：美股為美東 ${trading_date}（${weekday_zh}）收盤
（台北 ${taipei_date} 清晨）。
${next_trading_note}。</small></p>

<p><small>追蹤樣本（${tracked_total} 檔）：${ticker_list}</small></p>
```

所有 `${}` 由 market_snapshot 填入。星期由 Python `calendar` 模組查。不會再寫錯。

#### Stage 5 QA（26 項）

**結構完整性（6 項）**

| # | 檢查項 | 扣分 | 說明 |
|---|--------|------|------|
| Q01 | 劇本結算段存在 | -15 | 有前文劇本就必須結算 |
| Q02 | 新劇本段存在 | -10 | 每篇必須有下期劇本 |
| Q03 | FMEA 在免責聲明之前 | -15 | 順序固定 |
| Q04 | 免責聲明存在 | -5 | 固定文字 |
| Q05 | SVG 圖 ≥ 3 張 | -5 | 漲跌+VIX+FMEA 最少 |
| Q06 | 分析判斷段存在 | -10 | Claude 輸出不能缺 |

**數據正確性（8 項）**

| # | 檢查項 | 扣分 | 說明 |
|---|--------|------|------|
| Q07 | 同股同數字 | -10 | 同一標的在全文中只有一個漲跌幅 |
| Q08 | SPY/S&P 500 不混淆 | -5 | ETF 價格 ≠ 指數點數 |
| Q09 | 星期正確 | -10 | 查 calendar 驗證，不信任文本 |
| Q10 | 日期在交易日 | -5 | 週末/假日不應出現為交易日 |
| Q11 | 算術正確 | -10 | (a-b)/b × 100 驗算 |
| Q12 | 200MA 一致 | -5 | 全文只有一個 200MA 值 |
| Q13 | VIX 一致 | -5 | 全文只有一個 VIX 收盤值 |
| Q14 | 樣本數一致 | -5 | 宣稱 21 檔就列 21 檔 |

**內容品質（6 項）**

| # | 檢查項 | 扣分 | 說明 |
|---|--------|------|------|
| Q15 | 大 mover 有歸因 | -10 | \|change\| > 2% 必須有歸因段 |
| Q16 | 歸因有物理量 | -5 | 至少一個歸因引用 supply_chain_db |
| Q17 | 非價格確認段 | -5 | macro_context 確認/不確認 |
| Q18 | 標題與內容一致 | -10 | 標題提到的標的在正文有數據 |
| Q19 | 禁詞檢查 | -3/次 | 「建議買入」等投顧用語 |
| Q20 | 長度合理 | -3 | 5000-15000 字 |

**機率/劇本（4 項）**

| # | 檢查項 | 扣分 | 說明 |
|---|--------|------|------|
| Q21 | 機率加總 = 100% | -10 | 含殘差 |
| Q22 | 每個劇本有門檻數字 | -10 | 不接受「留意」「關注」 |
| Q23 | 升級/降級條件具體 | -5 | 必須有 metric + operator + value |
| Q24 | 前後機率變動有交代 | -5 | 45%→20% 必須說明原因 |

**可執行性（2 項）**

| # | 檢查項 | 扣分 | 說明 |
|---|--------|------|------|
| Q25 | 停損價具體 | -5 | 持有建議必須附停損 |
| Q26 | 部位建議具體 | -3 | 有 position_sizing 就填，沒有標「需人工判斷」|

**評分門檻**

| 分數 | 動作 |
|------|------|
| ≥ 80 | 自動發佈 |
| 70-79 | 發佈，標「⚠️ 需校閱」 |
| 60-69 | 存 draft，通知人工 |
| < 60 | 存 draft，raise error |

---

## 成長機制

### 1. 數據累積（自動）

| 數據 | 累積方式 | 護城河效果 |
|------|----------|-----------|
| scenarios_history | 每日結算自動寫入 | 90 天後有命中率曲線 |
| supply_chain_db | 財報季手動更新 | 逐季對帳表越來越厚 |
| capex_tracker | 財報後手動更新 | 12 家 hyperscaler 逐季追蹤 |
| market_snapshot 歷史 | 每日自動存檔 | SPC 圖自動拉長 |
| article QA 分數 | 每日自動記錄 | 品質趨勢可視化 |

### 2. 校準改善（月度）

```
每月 1 日自動執行:
1. 計算上月劇本命中率
   - 高機率(≥50%)命中率 → 理想 50-70%
   - 中機率(25-49%)命中率 → 理想 25-49%
   - 低機率(<25%)命中率 → 理想 <25%
2. 偏離 >15pp → 觸發重校準通知
3. 更新 calibration_rules
4. 公開發佈校準報告（月報附錄）
```

### 3. 物理量深化（季度）

```
每季財報季後:
1. 更新 supply_chain_db 所有 players
2. 更新 capex_tracker 所有 hyperscalers
3. 比對 guided vs actual → 計算 guidance 準確率
4. 新增/移除追蹤標的
5. 更新 WFE 預估

財報間:
1. 月度 TrendForce 報告 → 合約價更新
2. 重大事件（如 CXMT 解禁）→ 即時更新
```

### 4. QA 演化（持續）

```
每 30 天:
1. 統計哪些 QA 項最常觸發
2. 觸發率 >50% → 該項的根因需要在模板層修
3. 觸發率 <5% → 考慮提高嚴格度
4. 新增 QA 項 → 來自用戶反饋的新問題類型

QA 分數目標:
  Month 1: 平均 65 (基線)
  Month 3: 平均 75
  Month 6: 平均 80+
```

---

## 免費 vs 付費分層（架構對應）

| 段落 | 免費版 | 付費版 |
|------|--------|--------|
| 劇本結算 | ✅ 方向 + 觸發/未觸發 | ✅ + 歷史命中率曲線 |
| 漲跌圖 | ✅ 前 10 檔 | ✅ 21 檔完整 + 原始數據下載 |
| 歸因 | ✅ 新聞觸發 | ✅ + 物理量傳導鏈 + 合約價 |
| 非價格確認 | ❌ | ✅ 利率/信用/廣度完整 |
| 分析判斷 | ✅ 結論 | ✅ + 推理過程 |
| FMEA | ✅ 排序 | ✅ + 歷史依據 |
| 行動 SOP | ✅ 方向 | ✅ + 部位%/停損/加碼 |
| 新劇本 | ✅ 方向 + 機率 | ✅ + 門檻數字 + 升降級條件 |
| 供應鏈對帳表 | ❌ | ✅ 週報附件 |
| Capex tracker | ❌ | ✅ 逐季更新 |
| 校準報告 | ❌ | ✅ 月報附件 |
| 原始數據 | ❌ | ✅ JSON 下載 |

---

## 實施里程碑

| 里程碑 | 目標 | 達成條件 | 預計日期 |
|--------|------|----------|----------|
| M1 數據層上線 | Widget 不再過時 | update_market_data cron 連續 7 天成功 | 1/4 |
| M2 劇本引擎上線 | 結算 100% 自動 | 連續 5 篇結算正確 | 1/8 |
| M3 歸因引擎上線 | 每篇有物理量 | 連續 5 篇 ≥1 物理量 | 1/12 |
| M4 模板化文章 | Cron >90% 成功 | 連續 10 篇 QA ≥ 70 | 1/18 |
| M5 校準公開 | 命中率可查 | 累積 30 個已結算劇本 | 2/15 |
| M6 付費測試 | 10 個 beta 讀者 | M1-M5 全達成 | 3/1 |
