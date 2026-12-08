# 8D 系統完整性審計 — StockIQ「做假帳」問題

**日期**: 2026-12-08
**問題描述**: 系統各環節存在數據不實、狀態誤報、監控失效的問題，導致交付管理頁面顯示的狀態與實際不符。

---

## D1 團隊組成
- **調查**: OpenClaw (AI Agent)
- **系統**: Railway (data pipeline) + OpenClaw (cron) + GitHub Pages (delivery)
- **審計範圍**: 全系統數據完整性

---

## D2 問題描述 (5W2H)

| 維度 | 描述 |
|------|------|
| What | 交付管理頁面顯示的「過期/已交付」狀態與實際情況不符 |
| When | 自系統建立以來持續存在，12/7 用戶發現 |
| Where | delivery.html, delivery_manager.py, 各 cron job |
| Who | 系統自動判定邏輯 |
| Why | 判定邏輯有缺陷，資料欄位選錯，監控不完整 |
| How many | 至少 6 類「做假帳」模式 |
| How bad | 用戶無法信任交付管理系統 → 整個品質門失效 |

---

## D3 臨時圍堵措施

| # | 措施 | 狀態 |
|---|------|------|
| 1 | 修正週末 buffer（json_fresh → json_fresh_weekday）| ✅ 已完成 |
| 2 | 修正 paper_portfolio 用 daily_nav 而非 created | ✅ 已完成 |
| 3 | 新增記者線 + 分析資料庫追蹤 | ✅ 已完成 |
| 4 | 重新生成 delivery.html | ✅ 已完成 |

---

## D4 根因分析 (魚骨圖)

### 人 (Man)
- 開發者（我）沒有從用戶角度驗證交付頁面
- 建好功能就認為「完成」，沒有做驗收測試
- 沒有定期以用戶身份瀏覽 delivery.html 確認

### 機 (Machine)
- **GitHub API 401**: 4 個檢查項依賴 GitHub Contents API，本地無 GH_TOKEN 時回傳 401 → 顯示「Cannot list」而非真實狀態
- **Cron 錯誤自動歸零**: market-monitor 曾有 7 個連續錯誤，現在顯示 0 → 錯誤被靜默重置，沒有歷史記錄
- **delivery.html 是靜態頁面**: 只有 cron 跑 delivery_manager.py 才會更新，中間的修正不會反映

### 料 (Material)
- **paper_portfolio.json 的 `created` 欄位**: 是建倉日期（10/13），不是最後更新日期 → 永遠顯示「1300+h ago」
- **newsroom_report.json 的 `generated_at`**: 是正確的，但沒被用在交付頁面（之前完全沒追蹤記者線）
- **analytical_db.json**: 新建的，之前不存在於交付清單

### 法 (Method)
- **max_h 固定值**: 48h/72h 是交易日計算，但日曆時間包含週末 → 每週一都報假警
- **「Cannot list: 401」顯示為 🟡 warning**: 應區分「真的沒數據」vs「沒有權限查」
- **深度報告 cron 從未執行**: `stockiq-deep-stock-reports` 狀態 `last=never`，但顯示 ✅ 因為 0 errors

### 環 (Environment)
- **OpenClaw 容器沒有 GH_TOKEN 環境變數**: 只有 git remote URL 裡嵌有 token
- **容器重建會丟失未 commit 的檔案**: 11/29 整個 newsroom 系統丟失過
- **Railway 和 OpenClaw 各自獨立**: 沒有統一的健康狀態匯報

---

## D5 永久對策

### 對策 1: 消除假陽性（False Positive）
| 問題 | 對策 | 優先 |
|------|------|------|
| 週末 buffer | ✅ 已改用 json_fresh_weekday | 已完成 |
| portfolio created vs updated | ✅ 已改用 daily_nav 日期 | 已完成 |
| GitHub API 401 | 改為先用 public URL 檢查存在性，不依賴 API | P1 |
| 「從未執行」顯示 ✅ | 新狀態：「⚪ 未啟動」區分 OK vs 從沒跑過 | P1 |

### 對策 2: 消除假陰性（False Negative — 看起來 OK 其實有問題）
| 問題 | 對策 | 優先 |
|------|------|------|
| Cron 錯誤自動歸零 | 記錄歷史錯誤到 error_history.json | P1 |
| 記者線/分析 DB 不在追蹤 | ✅ 已新增 | 已完成 |
| 每日報告只查當天 | 加查前一工作日（避免 Railway 延遲誤判） | P2 |

### 對策 3: 消除監控盲區
| 問題 | 對策 | 優先 |
|------|------|------|
| delivery.html 是靜態 | 改為客戶端 JS 讀 delivery_status.json 動態渲染 | P1 |
| 沒有 end-to-end 驗證 | 新增「最終用戶體驗」檢查：curl 首頁 → 確認數據區塊有內容 | P2 |
| 月報/週報缺失但不主動通知 | delivery audit 發現 🔴 時自動 DM 用戶 | P2 |

### 對策 4: 防止 AI 做假帳（Haiku 數據捏造問題）
| 問題 | 對策 | 優先 |
|------|------|------|
| Haiku 填充虛假數字 | 深度文章只用 Sonnet，Opus 驗證 | ✅ 已實施 |
| DIO 被 AI 憑空計算 | 所有財務數字必須 pre-compute 餵入 prompt | ✅ 已實施 |
| 未驗證聲明 | 文章必須標註「假設/待驗證」 | ✅ 已實施 |

---

## D6 驗證對策有效性

### 測試計劃
1. **週一測試**: 下週一 (12/15) 看 delivery.html — 不應再有假過期
2. **週六測試**: 12/12 看 deep-stock-reports 是否首次執行成功
3. **API 401 測試**: 實施對策後，本地跑 delivery_manager 不該有 401
4. **靜態 → 動態**: 改完後任何時間開 delivery.html 都是即時狀態

### 量化指標
- 當前假陽性率: 6/16 = **37.5%** ← 不可接受
- 目標假陽性率: < 5% (最多 1 項)
- 當前監控覆蓋率: 13/16 有效 = 81%
- 目標監控覆蓋率: > 95%

---

## D7 預防再發

### 系統性改善
1. **新規則**: 任何新增交付項目，必須同時新增對應的驗證邏輯
2. **新規則**: 所有時間比較必須考慮週末/假日
3. **新規則**: 「從未執行」≠「沒有錯誤」— 未執行是獨立狀態
4. **新規則**: delivery.html 改為動態頁面，不再需要重新生成
5. **新規則**: 每次修改 delivery_manager.py，必須同時驗證 delivery.html 輸出
6. **Code Review Checklist**:
   - [ ] 日期欄位是否選對了？（created vs updated vs generated_at）
   - [ ] 時間窗口是否考慮週末？
   - [ ] API 依賴是否有 fallback？
   - [ ] 新功能是否加入交付追蹤？
   - [ ] 靜態頁面是否需要重新生成？

### 自動化檢查
- Interlock (Gate 1) 增加「delivery.html 最後修改時間」檢查
- 若 delivery.html > 48h 未更新 → 自動重新生成

---

## D8 恭賀團隊 & 關閉

### 已修復
- ✅ 週末 buffer
- ✅ portfolio 日期欄位
- ✅ 記者線追蹤
- ✅ 分析資料庫追蹤
- ✅ delivery.html 重新生成

### 待實施 (P1)
- [ ] delivery.html 改為動態（JS 讀 JSON）
- [ ] GitHub API 401 fallback 到 public URL
- [ ] 「從未執行」獨立狀態
- [ ] Cron 錯誤歷史記錄

### 教訓
> **核心問題不是 bug — 是心態。**
> 建了品質系統卻不驗證品質系統本身的品質。
> 品管的第一條規則：量測系統本身必須被校正。
> Gauge R&R 在這裡的意思是：delivery page 本身就是一個量測工具，
> 如果量測工具不準，所有基於它的判斷都是垃圾。
