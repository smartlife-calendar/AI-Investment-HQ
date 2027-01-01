# Finding System — 路 B 架構

## 設計原則

1. **Finding 是觀點的最小單位**：一個 finding = 一個可追蹤、可結算的判斷
2. **每個 finding 必須回答三個問題**：發生了什麼（signal）、為什麼（attribution）、所以呢（action）
3. **Finding 有生命週期**：open → confirmed / dismissed → closed
4. **每個節點都有 fallback**：任何一步失敗都不能讓系統停止

---

## 架構總覽

```
market_snapshot.json (Stage 1)
        │
        ▼
  ┌─ Node 1: DETECT ──────────────────────────┐
  │  誰漲跌 >2%？哪個門檻被觸發？             │
  │  Input: market_snapshot + scenarios          │
  │  Output: raw_signals[]                       │
  │  Failure mode: 無 (純數學比較)               │
  └────────────────────────────────────────────┘
        │
        ▼
  ┌─ Node 2: ATTRIBUTE ───────────────────────┐
  │  為什麼？從三個來源找原因                   │
  │  2a. Google News RSS → 新聞標題+連結         │
  │  2b. supply_chain_db → 傳導鏈               │
  │  2c. macro_context → 非價格確認              │
  │  Failure mode: 新聞搜不到 / API 失敗         │
  │  Fallback: 標記 attribution="price_only"     │
  └────────────────────────────────────────────┘
        │
        ▼
  ┌─ Node 3: CONTRADICT ─────────────────────┐
  │  找矛盾：哪些信號互相衝突？               │
  │  例：MU跌 但 HBM合約價firm = 矛盾          │
  │  例：SPY跌 但 VIX<20 = 機械賣壓非恐慌       │
  │  Failure mode: 無 (純邏輯比對)               │
  │  Fallback: contradictions=[] (沒有不報)       │
  └────────────────────────────────────────────┘
        │
        ▼
  ┌─ Node 4: STRUCTURE ──────────────────────┐
  │  組合成 structured finding                  │
  │  寫入 findings_db.json                       │
  │  Failure mode: 無 (JSON 寫入)                │
  └────────────────────────────────────────────┘
        │
        ▼
  ┌─ Node 5: LIFECYCLE ──────────────────────┐
  │  更新已存在的 findings                      │
  │  檢查 close_condition 是否觸發              │
  │  追加新 evidence 到 evidence trail           │
  │  Failure mode: 無 (純規則比對)               │
  └────────────────────────────────────────────┘
```

---

## 各節點詳細設計 + 失敗防護

### Node 1: DETECT

**功能**：從 market_snapshot.json 找出需要解釋的異常

**觸發條件**（任一即觸發）：
| 條件 | 門檻 | 例子 |
|------|-------|------|
| 個股日漲跌 | \|change_pct\| ≥ 2% | AXTI -5.14% |
| 量能異常 | vol_ratio ≥ 1.5 或 ≤ 0.3 | AXTI 1.02x（正常，不觸發） |
| 指數破線 | SPY vs 200MA 方向變化 | SPY -1.48% below 200MA |
| VIX 跳升 | VIX change ≥ 10% | VIX +5.17%（不觸發） |
| 劇本門檻觸發 | scenario settlement rule | MU $680.03 觸 $680 停損 |
| 連續下跌 | 同方向 ≥ 3 天 | SPY 4 連跌 |

**失敗模式**：
- ❌ `market_snapshot.json 不存在` → **防護**: Stage 1 cron 失敗時不跑 Stage 3，報錯
- ❌ `數據過期（非今天）` → **防護**: 比較 snapshot.date vs 今天，>1 天則 skip + alert
- ✅ 其他情況不會失敗（純數學比較）

**程式碼邏輯**：
```python
def detect(snapshot, scenarios):
    signals = []
    for ticker, data in snapshot['tracked'].items():
        if abs(data['change_pct']) >= 2.0:
            signals.append({
                'type': 'price_move',
                'ticker': ticker,
                'change_pct': data['change_pct'],
                'close': data['close'],
                'vol_ratio': data.get('vol_ratio')
            })
    # VIX spike
    vix = snapshot.get('vix', {})
    if abs(vix.get('change_pct', 0)) >= 10:
        signals.append({'type': 'vix_spike', 'ticker': 'VIX', ...})
    # Scenario thresholds (from Stage 2 settlement results)
    # Consecutive moves (from SPC history)
    return signals
```

---

### Node 2: ATTRIBUTE

**功能**：為每個 signal 找原因，從三層找

**三層歸因**：

| 層 | 來源 | 找什麼 | 可靠度 |
|----|------|--------|--------|
| 2a | Google News RSS | 新聞標題+連結 | 中（可能無關） |
| 2b | supply_chain_db.json | 該 ticker 的傳導鏈 | 高（已驗證） |
| 2c | macro_context.json | 利率/信用/廣度 | 高（數據） |

**2a: 新聞搜尋**
```python
def fetch_news(ticker, max_results=5):
    """Google News RSS — 不需要 API key"""
    import urllib.request
    import xml.etree.ElementTree as ET
    url = f'https://news.google.com/rss/search?q={ticker}+stock&hl=en&gl=US&ceid=US:en'
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            tree = ET.fromstring(r.read())
        items = tree.findall('.//item')[:max_results]
        return [{'title': item.find('title').text,
                 'link': item.find('link').text,
                 'date': item.find('pubDate').text} for item in items]
    except Exception:
        return []  # fallback: 空列表，不阻塞
```

**失敗模式**：
- ❌ `Google News 被封/超時` → **Fallback**: `news=[]`, 標記 `attribution_quality="price_only"`
- ❌ `新聞跟股價無關（噪音）` → **防護**: 標題中必須含 ticker 或公司名，否則標 `relevance="low"`
- ❌ `假日/盤後無新聞` → **Fallback**: 同上，不阻塞

**2b: 傳導鏈查詢**
```python
def get_supply_chain(ticker, supply_chain_db):
    """從 supply_chain_db.json 找傳導鏈"""
    for sector_name, sector in supply_chain_db['sectors'].items():
        players = sector.get('players', {})
        if ticker in players:
            return {
                'sector': sector_name,
                'player_data': players[ticker],
                'market_data': sector.get('market_data', {}),
                'contract_prices': sector.get('contract_prices', {})
            }
    return None  # 不在 DB 中 → 不阻塞，標記 no_supply_chain
```

**失敗模式**：
- ❌ `ticker 不在 supply_chain_db` → **Fallback**: `supply_chain=null`, 標記待補
- ❌ `數據過期` → **防護**: 每條數據有 `last_verified`，超過 30 天標 `⚠️ 待更新`
- ✅ 不會崩潰（純 JSON 查詢）

**2c: 非價格確認**
```python
def get_macro_confirmation(macro_context, signal_type):
    """用利率/信用/廣度確認或否定價格信號"""
    confirmations = []
    contradictions = []
    
    # 例：大跌 + 信用利差擴大 = confirmed fundamental
    #     大跌 + 信用利差正常 = contradiction → 可能是機械賣壓
    hy_status = macro_context.get('hy_spread', {}).get('status')
    breadth = macro_context.get('breadth', {})
    
    if signal_type == 'broad_decline':
        if hy_status == 'widening':
            confirmations.append('信用利差擴大 → 確認基本面壓力')
        else:
            contradictions.append('信用利差正常 → 可能是機械賣壓非恐慌')
    
    return {'confirmations': confirmations, 'contradictions': contradictions}
```

**失敗模式**：
- ❌ `macro_context.json 缺欄位` → **Fallback**: `macro_confirmation=null`, 不阻塞
- ✅ 不會崩潰

---

### Node 3: CONTRADICT

**功能**：自動找矛盾。矛盾 = 文章最有價值的內容。

**矛盾偵測規則**（硬編碼，不靠 Claude）：

| 規則 ID | 條件 A | 條件 B | 矛盾含義 |
|---------|--------|--------|----------|
| C01 | SPY 跌 >1% | VIX < 20 | 機械賣壓，非恐慌性拋售 |
| C02 | MU 跌 >2% | HBM 合約價 firm | 短期超賣 or 市場未反映供應鏈 |
| C03 | 設備股全跌 | WFE 年預估上調 | 估值修正非需求轉折 |
| C04 | SPY 破 200MA | 信用利差正常 | 技術面破線但基本面未惡化 |
| C05 | 個股跌 >5% | 量縮 (vol<0.5x) | 流動性差導致價格失真 |
| C06 | capex 上調 | 營收成長放緩 | 4:1 槓桿比風險升高 |
| C07 | 多頭佈局增加 | 價格下跌 | 機構逢低佈局 or 散戶接刀 |
| C08 | breadth very_weak | VIX < 18 | 廣度收縮但市場不緊張 |

```python
def find_contradictions(signals, macro, supply_chain_db):
    rules = [
        {
            'id': 'C01',
            'check': lambda: any(s['ticker']=='SPY' and s['change_pct']<-1 for s in signals)
                     and macro.get('vix',{}).get('close',99) < 20,
            'label': '機械賣壓非恐慌：SPY跌但VIX<20',
            'implication': '不需恐慌拋售，可能是稅損/再平衡'
        },
        # ... more rules
    ]
    return [r for r in rules if r['check']()]
```

**失敗模式**：
- ✅ 不會失敗（純邏輯）
- ⚠️ 但可能漏掉矛盾 → **改進**: 每月 review rule 覆蓋率，缺什麼加什麼

---

### Node 4: STRUCTURE — Finding 格式

```json
{
  "id": "F-2027-01-01-MU-001",
  "created_at": "2027-01-01",
  "updated_at": "2027-01-01",
  "status": "open",
  
  "signal": {
    "ticker": "MU",
    "type": "price_break",
    "value": "$680.03 觸停損線 $680",
    "change_pct": -2.61,
    "vol_ratio": 0.73
  },
  
  "attribution": {
    "quality": "full",
    "news": [
      {
        "title": "Micron stock falls as HBM demand guidance disappoints",
        "source": "Reuters",
        "date": "2026-12-31",
        "relevance": "high"
      }
    ],
    "supply_chain": {
      "sector": "memory",
      "transmission": "HBM 合約價 firm → 但 Q2 guidance below → 市場 reprice",
      "physical_quantities": {
        "hbm_share": "25%",
        "gross_margin": "84.6%",
        "forward_pe": 3.43
      },
      "data_freshness": "2026-12-17 (Q1 earnings)"
    },
    "macro_confirmation": {
      "confirmations": ["廣度 0/21 very_weak → 全面賣壓確認"],
      "contradictions": ["信用利差正常 → 非信用事件"]
    }
  },
  
  "contradictions_found": [
    {
      "rule": "C02",
      "label": "MU跌但HBM合約價firm",
      "implication": "短期超賣 or 市場定價Q2風險而非HBM供需"
    }
  ],
  
  "interpretation": {
    "our_view": "Q2 guidance 引發的估值修正，非 HBM 需求轉折",
    "confidence": "medium",
    "confidence_basis": "有基本面數據支持(margin+PE)，但缺 Q2 具體數字",
    "missing_data": ["Q2 HBM 出貨量預估", "CXMT 實際產能爬坡時程"]
  },
  
  "action": {
    "portfolio_impact": "P1 持倉無 MU；P2 觀察清單 MU 設 hold_off",
    "stop_loss": "$680 已觸，跌破 $670 確認下行",
    "next_catalyst": "1/4 開盤價 — 確認年末稅損結束反彈 or 續跌"
  },
  
  "lifecycle": {
    "close_condition": "MU >$700 連 2 天 OR MU <$660 確認下行",
    "next_check": "2027-01-02",
    "max_age_days": 14,
    "evidence_trail": [
      {
        "date": "2027-01-01",
        "event": "created",
        "note": "12/31 收盤 $680.03，觸及 $680 停損線"
      }
    ]
  }
}
```

**失敗模式**：
- ✅ JSON 格式固定，不會失敗
- ⚠️ `interpretation` 可能需要 Claude → **防護**: 如果 Claude 不可用，留空不填，標記 `interpretation=null`

---

### Node 5: LIFECYCLE — Finding 生命週期管理

**狀態轉換**：
```
open ──→ confirmed ──→ closed (判斷正確)
  │          │
  │          └──→ closed (部分正確，紀錄偏差)
  │
  └──→ dismissed ──→ closed (判斷錯誤，紀錄原因)
  │
  └──→ expired ──→ closed (超過 max_age_days 未結算)
```

**每日更新流程**：
```python
def update_findings(findings_db, snapshot):
    for finding in findings_db['active']:
        ticker = finding['signal']['ticker']
        current = snapshot['tracked'].get(ticker, {})
        
        # 1. 追加 evidence
        finding['lifecycle']['evidence_trail'].append({
            'date': snapshot['date'],
            'event': 'daily_update',
            'price': current.get('close'),
            'change': current.get('change_pct')
        })
        
        # 2. 檢查 close_condition
        if check_close_condition(finding, current):
            finding['status'] = 'confirmed'
            finding['lifecycle']['closed_date'] = snapshot['date']
        
        # 3. 檢查過期
        age = days_between(finding['created_at'], snapshot['date'])
        if age > finding['lifecycle']['max_age_days']:
            finding['status'] = 'expired'
            finding['lifecycle']['closed_date'] = snapshot['date']
            finding['lifecycle']['evidence_trail'].append({
                'date': snapshot['date'],
                'event': 'expired',
                'note': f'超過 {finding["lifecycle"]["max_age_days"]} 天未觸發結算條件'
            })
    
    # 4. 移動 closed findings 到 archive
    closed = [f for f in findings_db['active'] if f['status'] != 'open']
    findings_db['archive'].extend(closed)
    findings_db['active'] = [f for f in findings_db['active'] if f['status'] == 'open']
    
    return findings_db
```

**失敗模式**：
- ❌ `findings_db.json 被改壞` → **防護**: 寫入前 validate schema，失敗則不寫 + alert
- ❌ `close_condition 解析失敗` → **防護**: close_condition 是結構化的（ticker + op + value），不是自由文字
- ✅ 其他不會失敗

---

## 失敗防護總結

| Node | 可能失敗 | Fallback | 系統是否停止 |
|------|----------|----------|-------------|
| 1. DETECT | snapshot 不存在 | 不跑，alert | ⛔ 停 |
| 1. DETECT | snapshot 過期 | skip + alert | ⛔ 停 |
| 2a. News | Google RSS 超時 | news=[], 標記 price_only | ✅ 繼續 |
| 2b. Supply Chain | ticker 不在 DB | supply_chain=null | ✅ 繼續 |
| 2c. Macro | 欄位缺失 | macro_confirmation=null | ✅ 繼續 |
| 3. Contradict | — | contradictions=[] | ✅ 繼續 |
| 4. Structure | — | — | ✅ 繼續 |
| 5. Lifecycle | DB 格式錯 | validate + skip | ✅ 繼續 |

**關鍵設計**: 只有「沒有 snapshot」才會停止系統。其他所有失敗都降級但不停止。

---

## 與現有 Pipeline 的整合

```
02:00 UTC  Stage 1: COLLECT  (update_market_data.py)
02:01 UTC  Stage 2: SETTLE   (scenario_engine.py)
02:02 UTC  Stage 3: FINDINGS (finding_engine.py)  ← 新
             Node 1: detect signals
             Node 2: attribute causes
             Node 3: find contradictions
             Node 4: create new findings
             Node 5: update existing findings
02:03 UTC  Stage 4: ANALYZE  (Claude, 2000 tokens)
             Input: findings_db.json (active findings only)
             Output: interpretation + our_view for each finding
02:05 UTC  Stage 5: ASSEMBLE (article_template.py)
             Input: all above → 固定 16 段結構
02:06 UTC  Stage 6: QA + PUBLISH
```

---

## close_condition 結構化格式

不用自由文字，改用可自動驗證的結構：

```json
{
  "close_conditions": [
    {
      "type": "price_above",
      "ticker": "MU",
      "value": 700,
      "consecutive_days": 2,
      "result": "confirmed",
      "label": "MU >$700 連 2 天 → 反彈確認"
    },
    {
      "type": "price_below",
      "ticker": "MU",
      "value": 660,
      "consecutive_days": 1,
      "result": "dismissed",
      "label": "MU <$660 → 下行確認，原判斷太樂觀"
    }
  ]
}
```

這樣 Node 5 的 `check_close_condition` 就是純數學比較，不會失敗。
