# Finding System Specification v1.0

> 定稿日：2027-01-01  
> 來源：使用者 09:07 UTC 架構宣言

## 四個原則

### 1. Finding 是最小單位
- 每個判斷一個 ID：`F-{日期}-{標的}-{序號}`
- 必填欄位：
  - `direction`: long / short / neutral
  - `threshold`: 觸發門檻（結構化，非自由文字）
  - `invalidation`: 失效條件（結構化）
  - `attribution_quality`: full / partial / news_only / price_only
  - `sources[]`: 每條來源含 type + name + date + url
- 文章只是 Finding 的渲染，數據先行，文字後生

### 2. Tracking 是狀態機
```
open → watching → triggered → closed
                ↘ invalidated → closed
```
- 每天結算 = 跑狀態轉換
- 門檻到了自動變色
- 不靠作者記憶
- v1 結算表 = 手動版狀態機輸出，標準化後由程式生成

### 3. Scenario 是 Finding 的聚合
- 劇本機率 = 底下 Finding 觸發比例的加權
- 機率變動必須追溯到具體 Finding 狀態變化
- 追溯不到 = 假精確，禁止出稿

### 4. Close 必須有結案報告
每個 Finding 關閉時寫三行：
1. **預測什麼**：`F-2026-12-31-MU-002: MU 跌破 $680 觸發停損`
2. **實際什麼**：`1/4 MU 開 $675.20，跌破 $680`
3. **誤差歸因**：`觸發正確，時間延遲 1 天（預期 12/31 觸發，實際 1/4）`

累積 = 命中率 + 校準曲線 = 付費價值核心資產

## 標準化輸出規格（每篇固定五段）

### Section 1: 昨日 Finding 結算表
- 狀態轉換一覽（哪些 open→triggered, watching→invalidated）
- 每條：ID + 門檻 + 昨日實際值 + 新狀態
- SVG 或 table 渲染

### Section 2: 今日矛盾信號
- C 編號（C01, C02, ...）
- 矛盾描述：A 暗示 X，但 B 顯示 Y
- 推論：所以可能是 Z

### Section 3: 新 Finding 清單
- ID + 方向 + 門檻 + 失效條件
- 歸因品質標籤 (🟢🟡🔴)
- 來源逐條列出

### Section 4: 劇本聚合
- 每個劇本的機率 + 追溯到哪些 Finding
- 機率變動：上期 → 本期 + 變動原因（= 哪個 Finding 變了）
- 機率預算檢查（加總 ≤ 100%）

### Section 5: SOP 行動
- 停損價位對應 Finding ID
- 加碼/減碼條件對應 Finding ID
- FMEA RPN 排序（來源可追溯）

## 驗證層四道閘（不過不出稿）

| 閘 | 規則 | 扣分 |
|---|---|---|
| G1 數量核對 | badge 宣稱 = 內文列出 | 10 |
| G2 算術核對 | 漲幅 = (close - prev) / prev × 100 | 15 |
| G3 方向核對 | 劇本名 ↔ 門檻同向 | 10 |
| G4 渲染核對 | 無程式碼外洩、無 HTML 破損 | 15 |

## Finding JSON Schema

```json
{
  "id": "F-2026-12-31-MU-002",
  "ticker": "MU",
  "date": "2026-12-31",
  "status": "open",
  "direction": "short",
  "signal": {
    "type": "price_move",
    "close": 680.03,
    "change_pct": -2.6,
    "vol_ratio": 0.73
  },
  "threshold": {
    "trigger": {"type": "price_below", "value": 680, "consecutive_days": 1},
    "invalidate": {"type": "price_above", "value": 700, "consecutive_days": 2}
  },
  "attribution": {
    "quality": "full",
    "news": [
      {"title": "...", "source": "Google News", "date": "2026-12-31", "url": "..."}
    ],
    "supply_chain": {
      "field": "CXMT 擴產 vs HBM 合約價",
      "period": "2026-Q3",
      "source": "TrendForce 2026-11 report",
      "value": "HBM contract +5% QoQ"
    },
    "macro": {
      "field": "hy_spread_signal",
      "value": "normal",
      "source": "FRED BAMLH0A0HYM2"
    }
  },
  "contradictions": ["C01", "C02"],
  "evidence_trail": [
    {"date": "2026-12-31", "event": "opened", "note": "MU -2.6% to $680.03"}
  ],
  "close_report": null
}
```

## Close Report Schema

```json
{
  "closed_date": "2027-01-04",
  "predicted": "MU 跌破 $680 觸發停損",
  "actual": "1/4 MU 開 $675.20，跌破 $680",
  "error_attribution": "觸發正確，時間延遲 1 天",
  "hit": true,
  "direction_correct": true,
  "magnitude_error_pct": null
}
```

## 付費價值推導

```
Finding 累積 → Close Report 累積 → 命中率
                                  → 校準曲線（預測20%觸發，實際18%觸發 = 校準良好）
                                  → 誤差分佈（平均延遲幾天？方向錯幾次？）
                                  → 可公開展示 = 信任 = 付費轉換
```

開始累積的第一天：2027-01-01
30 篇結算無誤 → 可定價
