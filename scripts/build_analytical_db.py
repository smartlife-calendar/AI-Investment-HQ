#!/usr/bin/env python3
"""
StockIQ 分析資料庫建構器
========================
用品管+商業分析框架，把手上的原始數據轉成可操作的分析資料庫。

產出：data/analytical_db.json
包含：
  1. SPC 管制圖基線 — 關鍵指標的中心線/UCL/LCL
  2. FMEA 風險清冊 — 追蹤標的的風險優先數
  3. 五力快照 — 各產業的競爭結構評分
  4. 供應鏈價值圖 — 每環節利潤分配
  5. 分層基線 — 板塊/個股的正常範圍
"""

import json, os, sys, math
from datetime import datetime

DATA_DIR = os.path.join(os.path.dirname(__file__), '..', 'data')
SCRIPTS_DIR = os.path.dirname(__file__)


def load_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except:
        return {}


def build_spc_baselines():
    """SPC 管制圖基線 — 定義關鍵指標的正常範圍"""
    
    # Market regime indicators with historical norms
    spc = {
        "description": "SPC管制圖基線：超出UCL/LCL = 異常訊號，需啟動8D分析",
        "updated_at": datetime.utcnow().isoformat() + 'Z',
        "indicators": {
            "VIX": {
                "name": "恐慌指數",
                "center_line": 20.0,
                "ucl": 35.0,
                "lcl": 12.0,
                "current": None,
                "status": "unknown",
                "interpretation": {
                    "above_ucl": "🔴 極度恐慌 — 市場定價系統性風險",
                    "above_center": "🟡 偏高 — 避險需求上升",
                    "normal": "🟢 正常範圍",
                    "below_lcl": "🟡 過度自滿 — 反向指標"
                },
                "trend_rule": "連續5日同方向 = 趨勢確認"
            },
            "US10Y": {
                "name": "10年期美債殖利率",
                "center_line": 4.5,
                "ucl": 5.5,
                "lcl": 3.5,
                "current": None,
                "status": "unknown",
                "interpretation": {
                    "above_ucl": "🔴 資金成本過高 — 壓縮成長股估值",
                    "above_center": "🟡 偏緊 — 利率敏感股承壓",
                    "normal": "🟢 可控範圍",
                    "below_lcl": "🟡 避險/衰退定價"
                }
            },
            "HY_spread": {
                "name": "高收益債利差",
                "center_line": 350,
                "ucl": 500,
                "lcl": 250,
                "unit": "bps",
                "current": None,
                "status": "unknown",
                "interpretation": {
                    "above_ucl": "🔴 信用壓力 — 企業違約風險上升",
                    "above_center": "🟡 偏寬 — 資金開始挑剔",
                    "normal": "🟢 信用市場健康",
                    "below_lcl": "🟡 過度樂觀/泡沫訊號"
                }
            },
            "DXY": {
                "name": "美元指數",
                "center_line": 104,
                "ucl": 112,
                "lcl": 98,
                "current": None,
                "status": "unknown",
                "interpretation": {
                    "above_ucl": "🔴 美元過強 — 新興市場+出口股承壓",
                    "normal": "🟢 正常波動",
                    "below_lcl": "🟡 美元走弱 — 商品+新興市場受益"
                }
            },
            "OIL_BRENT": {
                "name": "布蘭特原油",
                "center_line": 85,
                "ucl": 100,
                "lcl": 70,
                "unit": "USD/barrel",
                "current": None,
                "status": "unknown",
                "interpretation": {
                    "above_ucl": "🔴 能源通膨風險 — 聯準會被迫升息",
                    "normal": "🟢 可控",
                    "below_lcl": "🟢 通膨壓力減輕 — 降息空間打開"
                }
            },
            "SOXX_SPY_ratio": {
                "name": "費半/標普比值",
                "center_line": 0.19,
                "ucl": 0.22,
                "lcl": 0.15,
                "current": None,
                "status": "unknown",
                "interpretation": {
                    "above_ucl": "🟡 半導體過熱 — 均值回歸風險",
                    "normal": "🟢 正常範圍",
                    "below_lcl": "🟡 半導體超賣 — 可能是買點"
                }
            }
        }
    }
    
    # Try to fill current values from signals
    signals = load_json(os.path.join(DATA_DIR, 'signals.json'))
    regime = signals.get('market_regime', {})
    if regime.get('vix'):
        spc['indicators']['VIX']['current'] = regime['vix']
        v = regime['vix']
        if v > 35: spc['indicators']['VIX']['status'] = 'above_ucl'
        elif v > 20: spc['indicators']['VIX']['status'] = 'above_center'
        elif v < 12: spc['indicators']['VIX']['status'] = 'below_lcl'
        else: spc['indicators']['VIX']['status'] = 'normal'
    
    return spc


def build_fmea_registry():
    """FMEA 風險清冊 — 關鍵標的的失效模式分析"""
    
    fmea = {
        "description": "FMEA風險清冊：RPN = 嚴重度(S) × 發生度(O) × 偵測度(D)，1-10分，越高越要優先處理",
        "updated_at": datetime.utcnow().isoformat() + 'Z',
        "risk_items": []
    }
    
    # Build from known risks + newsroom findings
    known_risks = [
        # NVDA risks
        {"ticker": "NVDA", "sector": "AI晶片", 
         "failure_mode": "10-Q遲交/財報重編",
         "effect": "股價暴跌、主動基金停買、ESG降評觸發被動賣壓",
         "cause": "內控重大缺失 + CEO治理問題",
         "S": 8, "O": 7, "D": 3,
         "current_status": "active",
         "detection_method": "SEC EDGAR 監控",
         "next_checkpoint": "12/9 10-Q 補交期限"},
        
        {"ticker": "NVDA", "sector": "AI晶片",
         "failure_mode": "出口管制擴大（台灣線+合規審查8週）",
         "effect": "Q4認列延遲、海外雲端客戶出貨放慢",
         "cause": "走私調查 + 國會壓力 + 台灣受管制產品出貨",
         "S": 9, "O": 5, "D": 4,
         "current_status": "active",
         "detection_method": "Commerce Dept公告 + 客戶財報",
         "next_checkpoint": "2027/Q1 財報季"},
        
        {"ticker": "NVDA", "sector": "AI晶片",
         "failure_mode": "信用評等調降（S&P AA→AA-或更低）",
         "effect": "1180億客戶擔保成本上升 → CRWV/ORCL等受波及",
         "cause": "治理缺失 + SEC調查",
         "S": 7, "O": 7, "D": 2,
         "current_status": "active",
         "detection_method": "S&P/Moody's公告",
         "next_checkpoint": "2027/02下旬（90天觀察期）"},
        
        # ORCL / AI infra risks
        {"ticker": "ORCL", "sector": "雲端基建",
         "failure_mode": "OpenAI營收落後 → 甲骨文合約收入不確定性",
         "effect": "CDS擴大、股價承壓",
         "cause": "模型商燒錢速度>收入成長速度",
         "S": 7, "O": 5, "D": 5,
         "current_status": "monitoring",
         "detection_method": "OpenAI營收報導 + ORCL CDS追蹤",
         "next_checkpoint": "ORCL下季財報"},
        
        # Memory sector
        {"ticker": "MU", "sector": "記憶體",
         "failure_mode": "NAND/HBM供需反轉",
         "effect": "ASP下跌 → 毛利率壓縮",
         "cause": "產能擴張過快 or 需求端放緩",
         "S": 8, "O": 3, "D": 5,
         "current_status": "monitoring",
         "detection_method": "TrendForce價格 + DIO趨勢 + 客戶RPO",
         "next_checkpoint": "MU 12/17 Q1財報"},
        
        # Macro
        {"ticker": "_MACRO", "sector": "總經",
         "failure_mode": "油價站上100美元",
         "effect": "通膨黏著 → 聯準會被迫再升息 → 股債同跌",
         "cause": "中東衝突升級 / OPEC減產",
         "S": 9, "O": 4, "D": 3,
         "current_status": "monitoring",
         "detection_method": "Brent價格 + 柴油裂解價差",
         "next_checkpoint": "OPEC下次會議"},
        
        {"ticker": "_MACRO", "sector": "總經",
         "failure_mode": "AI投資驟停（模型商營收持續落後）",
         "effect": "hyperscaler砍CapEx → 整條AI供應鏈營收下修",
         "cause": "企業AI導入率低於預期 / 資金成本過高",
         "S": 9, "O": 3, "D": 6,
         "current_status": "monitoring",
         "detection_method": "hyperscaler財報CapEx指引 + 模型商營收",
         "next_checkpoint": "2027/Q1 財報季"},
        
        # Taiwan
        {"ticker": "2330.TW", "sector": "半導體製造",
         "failure_mode": "美國301提案對台灣加徵15%關稅",
         "effect": "伺服器代工廠利潤壓縮 + 訂單轉移壓力",
         "cause": "台灣成美國第三大貿易逆差來源",
         "S": 7, "O": 4, "D": 3,
         "current_status": "pending",
         "detection_method": "USTR公告 + 聽證會",
         "next_checkpoint": "2027/01/05 書面意見截止 + 01/25 聽證會"},
        
        # Trade/IOR
        {"ticker": "_TRADE", "sector": "跨境貿易",
         "failure_mode": "IOR新規導致通關延遲+合規成本上升",
         "effect": "跨境電商衝擊、亞洲出口商利潤壓縮",
         "cause": "美國收緊進口商資格認定",
         "S": 6, "O": 8, "D": 2,
         "current_status": "confirmed",
         "detection_method": "CBP執法數據 + 電商財報",
         "next_checkpoint": "2027/01/05 新規生效"},
    ]
    
    for r in known_risks:
        r['RPN'] = r['S'] * r['O'] * r['D']
    
    # Sort by RPN descending
    known_risks.sort(key=lambda x: -x['RPN'])
    fmea['risk_items'] = known_risks
    
    return fmea


def build_five_forces():
    """波特五力分析 — 關鍵產業的競爭結構快照"""
    
    five_forces = {
        "description": "波特五力分析：1=很弱 5=很強。分數越高=該力量對產業利潤的壓力越大",
        "updated_at": datetime.utcnow().isoformat() + 'Z',
        "industries": {
            "AI_GPU": {
                "name": "AI 加速器（GPU/ASIC）",
                "supplier_power": {"score": 4, "reason": "台積電獨佔先進製程，HBM僅三家供應商，CoWoS產能瓶頸"},
                "buyer_power": {"score": 2, "reason": "hyperscaler搶產能，需求遠大於供給，買方暫時沒議價力"},
                "new_entrants": {"score": 3, "reason": "ASIC客製晶片威脅上升（GOOG TPU, AMZN Trainium, 博通設計）"},
                "substitutes": {"score": 2, "reason": "CPU推論(AMD EPYC)部分場景可替代，但訓練仍無替代"},
                "rivalry": {"score": 3, "reason": "NVDA壟斷但AMD MI450追趕中，INTC進ASIC市場"},
                "net_assessment": "供應商議價力是最大瓶頸，買方弱=定價權在供應端，產業利潤率極高但高度集中"
            },
            "memory": {
                "name": "記憶體（DRAM/NAND/HBM）",
                "supplier_power": {"score": 2, "reason": "設備商(ASML/AMAT/LRCX)議價力中等，但不直接影響ASP"},
                "buyer_power": {"score": 3, "reason": "AI伺服器需求強但PC端疲軟，買方分兩層"},
                "new_entrants": {"score": 2, "reason": "YMTC在NAND有影響，但HBM進入門檻極高（僅SK/Samsung/MU）"},
                "substitutes": {"score": 1, "reason": "目前無替代品"},
                "rivalry": {"score": 4, "reason": "三寡頭但歷史上容易打價格戰，NAND供過於求風險"},
                "net_assessment": "週期性強，當前供不應求但Q1後需觀察ASP走勢，HBM是利潤核心"
            },
            "cloud_infra": {
                "name": "雲端基礎建設",
                "supplier_power": {"score": 3, "reason": "晶片+電力+土地都有瓶頸"},
                "buyer_power": {"score": 3, "reason": "企業客戶可選AWS/Azure/GCP，議價力中等"},
                "new_entrants": {"score": 1, "reason": "資本密集，規模經濟壁壘極高"},
                "substitutes": {"score": 2, "reason": "On-premise私有雲有回流趨勢但占比低"},
                "rivalry": {"score": 4, "reason": "四大hyperscaler激烈競爭+AI燒錢軍備賽"},
                "net_assessment": "規模玩家的遊戲，AI CapEx回報率是關鍵問題，能自己發電的有優勢"
            },
            "cybersecurity": {
                "name": "資安軟體平台",
                "supplier_power": {"score": 1, "reason": "軟體為主，不依賴單一供應商"},
                "buyer_power": {"score": 2, "reason": "資安是剛性支出，企業不敢砍"},
                "new_entrants": {"score": 2, "reason": "新創不斷但平台整併趨勢明確，大者恆大"},
                "substitutes": {"score": 1, "reason": "AI代理增加資安需求而非替代"},
                "rivalry": {"score": 3, "reason": "CRWD+PANW平台化整併，中型廠被擠壓"},
                "net_assessment": "產業結構最好的細分板塊之一：剛性需求+高轉換成本+平台整併=贏家通吃"
            },
            "energy_power": {
                "name": "電力/能源基建",
                "supplier_power": {"score": 3, "reason": "設備交期長（變壓器2-3年），勞工短缺"},
                "buyer_power": {"score": 2, "reason": "資料中心急需電力，買方議價力弱"},
                "new_entrants": {"score": 2, "reason": "監管+資本密集+許可證時間長"},
                "substitutes": {"score": 3, "reason": "核能vs天然氣vs再生能源互相替代"},
                "rivalry": {"score": 2, "reason": "區域性壟斷，受監管保護"},
                "net_assessment": "AI帶動的電力需求是確定性最高的長期趨勢，訂單已延伸到2027+"
            },
            "tw_server_odm": {
                "name": "台灣伺服器代工",
                "supplier_power": {"score": 5, "reason": "晶片由NVDA/AMD控制，載板/記憶體缺貨"},
                "buyer_power": {"score": 4, "reason": "hyperscaler集中度高，前4大客戶占營收80%+"},
                "new_entrants": {"score": 2, "reason": "技術門檻+客戶關係壁壘"},
                "substitutes": {"score": 2, "reason": "白牌/自研替代有限"},
                "rivalry": {"score": 4, "reason": "廣達/緯創/緯穎/英業達殺價競爭"},
                "net_assessment": "營收暴增但利潤率只有3-7%，夾在上下游之間，最脆弱的一環"
            }
        }
    }
    
    return five_forces


def build_value_chain():
    """AI供應鏈價值圖 — 每環節利潤分配"""
    
    chain = {
        "description": "供應鏈價值圖：誰賺最多、誰最脆弱、利潤如何分配",
        "updated_at": datetime.utcnow().isoformat() + 'Z',
        "chains": {
            "AI_server": {
                "name": "AI 伺服器供應鏈",
                "links": [
                    {"stage": "晶片設計", "players": ["NVDA", "AMD", "INTC"], "gross_margin": "60-75%", "value_capture": "最高", "vulnerability": "出口管制+治理風險"},
                    {"stage": "晶圓製造", "players": ["TSM"], "gross_margin": "55%", "value_capture": "高", "vulnerability": "地緣政治（台海）"},
                    {"stage": "記憶體", "players": ["MU", "SK Hynix", "Samsung"], "gross_margin": "30-50%", "value_capture": "中", "vulnerability": "週期性+產能過剩風險"},
                    {"stage": "封測/CoWoS", "players": ["TSM", "ASE", "AMKR"], "gross_margin": "25-35%", "value_capture": "中", "vulnerability": "產能瓶頸"},
                    {"stage": "載板/被動元件", "players": ["Ibiden", "Shinko", "南電"], "gross_margin": "20-30%", "value_capture": "中低", "vulnerability": "供給不足+擴產慢"},
                    {"stage": "伺服器組裝", "players": ["廣達", "緯創", "緯穎", "DELL", "SMCI"], "gross_margin": "3-7%", "value_capture": "最低", "vulnerability": "上下游擠壓+IOR新規"},
                    {"stage": "雲端部署", "players": ["MSFT", "GOOG", "AMZN", "META"], "gross_margin": "60%+", "value_capture": "最高", "vulnerability": "AI CapEx回報率未驗證"}
                ],
                "bottlenecks": ["CoWoS封裝產能", "HBM供給", "ABF載板", "電力"],
                "key_insight": "微笑曲線：設計端和部署端拿走大部分利潤，中間製造/組裝利潤最薄"
            },
            "energy_for_AI": {
                "name": "AI 電力供應鏈",
                "links": [
                    {"stage": "發電設備", "players": ["GEV", "BE"], "gross_margin": "25-30%", "value_capture": "中高"},
                    {"stage": "輸配電設備", "players": ["ETN", "PWR"], "gross_margin": "30-35%", "value_capture": "高", "vulnerability": "交期長"},
                    {"stage": "電力供應", "players": ["CEG", "VST", "NEE"], "gross_margin": "受監管", "value_capture": "穩定"},
                    {"stage": "資料中心用電", "players": ["hyperscalers"], "gross_margin": "N/A", "value_capture": "成本項"}
                ],
                "key_insight": "資料中心須自付輸電+發電成本（川普簽HR.2347），設備商訂單延伸到2027+"
            }
        }
    }
    
    return chain


def build_sector_baselines():
    """分層基線 — 板塊級的正常範圍"""
    
    # Load baselines
    baselines_data = load_json(os.path.join(DATA_DIR, 'baselines.json'))
    baselines = baselines_data.get('baselines', {})
    
    # Define sector mapping
    sector_map = {
        "AI晶片": ["NVDA", "AMD", "AVGO", "QCOM", "MRVL", "INTC"],
        "記憶體": ["MU", "SNDK"],
        "半導體設備": ["AMAT", "LRCX", "ASML"],
        "雲端基建": ["MSFT", "GOOG", "AMZN", "META", "AAPL"],
        "AI伺服器": ["DELL", "SMCI"],
        "電力能源": ["CEG", "VST", "NEE", "GEV", "PWR", "ETN"],
        "資安": ["CRWD", "PANW", "ZS"],
        "台股AI鏈": ["2330.TW", "2317.TW", "2454.TW", "3711.TW", "2308.TW"]
    }
    
    sector_baselines = {
        "description": "板塊分層基線：用層別法拆解，不被整體平均數騙",
        "updated_at": datetime.utcnow().isoformat() + 'Z',
        "sectors": {}
    }
    
    for sector_name, tickers in sector_map.items():
        sector_data = {"tickers": [], "stats": {}}
        vols = []
        returns_5d = []
        returns_20d = []
        pct_from_highs = []
        
        for t in tickers:
            bl = baselines.get(t, {})
            if bl:
                sector_data["tickers"].append({
                    "ticker": t,
                    "last_close": bl.get("last_close"),
                    "volatility_20d": bl.get("volatility_20d"),
                    "return_5d": bl.get("return_5d"),
                    "return_20d": bl.get("return_20d"),
                    "pct_from_high": bl.get("pct_from_high"),
                    "rsi_14": bl.get("rsi_14")
                })
                if bl.get("volatility_20d"): vols.append(bl["volatility_20d"])
                if bl.get("return_5d") is not None: returns_5d.append(bl["return_5d"])
                if bl.get("return_20d") is not None: returns_20d.append(bl["return_20d"])
                if bl.get("pct_from_high") is not None: pct_from_highs.append(bl["pct_from_high"])
        
        # Calculate sector stats
        if vols:
            sector_data["stats"] = {
                "avg_volatility": round(sum(vols)/len(vols), 4),
                "avg_return_5d": round(sum(returns_5d)/len(returns_5d), 2) if returns_5d else None,
                "avg_return_20d": round(sum(returns_20d)/len(returns_20d), 2) if returns_20d else None,
                "avg_pct_from_high": round(sum(pct_from_highs)/len(pct_from_highs), 2) if pct_from_highs else None,
                "ticker_count": len(sector_data["tickers"])
            }
        
        sector_baselines["sectors"][sector_name] = sector_data
    
    return sector_baselines


def build_swot_templates():
    """SWOT 框架模板 — 關鍵標的"""
    
    swot = {
        "description": "SWOT + TOWS策略矩陣：SO(用優勢抓機會)/WO(改弱點抓機會)/ST(用優勢防威脅)/WT(改弱點防威脅)",
        "updated_at": datetime.utcnow().isoformat() + 'Z',
        "companies": {
            "NVDA": {
                "strengths": ["GPU訓練市佔90%+", "CUDA生態系鎖定", "Q3營收YoY+103%", "財測$1300億"],
                "weaknesses": ["CEO治理風險", "內控重大缺失", "單一客戶集中度高", "中國營收不透明"],
                "opportunities": ["推論市場擴大", "Blackwell架構升級週期", "企業AI導入加速"],
                "threats": ["出口管制擴大", "ASIC客製晶片替代", "SEC調查", "信評調降"],
                "tows": {
                    "SO": "用GPU壟斷+CUDA生態搶推論市場",
                    "WO": "治理改善後重建機構信心",
                    "ST": "技術壁壘對抗ASIC替代",
                    "WT": "治理問題+出口管制=最大風險交叉點"
                }
            },
            "AMD": {
                "strengths": ["CPU+GPU雙線市佔擴張", "2027營收成長80%+", "EPS YoY+120%", "供應鏈已鎖定"],
                "weaknesses": ["GPU毛利率低於CPU", "CoWoS產能只拿到一半", "對TSM依賴度高"],
                "opportunities": ["MI450搶GPU份額", "EPYC搶INTC份額", "半客製ASIC(Meta合作)", "AI Agent推動CPU需求"],
                "threats": ["AI泡沫風險", "記憶體/載板瓶頸", "Q4毛利率可能下滑", "301關稅提案"],
                "tows": {
                    "SO": "雙線成長+產能鎖定 = 2027最有攻擊力的半導體股",
                    "WO": "毛利率壓力→下半年改善，短期可接受",
                    "ST": "市佔擴張可部分抵銷AI泡沫衝擊",
                    "WT": "如果AI泡沫+毛利率同時惡化，回調幅度大"
                }
            },
            "TSM": {
                "strengths": ["先進製程獨佔", "客戶訂單沒變", "同時建19座廠", "CoWoS技術領先"],
                "weaknesses": ["地緣政治風險", "海外建廠成本高", "產能仍供不應求"],
                "opportunities": ["2nm量產", "CoWoS擴產", "海外廠分散風險"],
                "threats": ["台海地緣", "301提案15%關稅", "客戶自研晶片(ASIC)"],
                "tows": {
                    "SO": "技術獨佔+產能擴張 = AI基建的基石",
                    "ST": "海外廠+技術壁壘對抗地緣+關稅",
                    "WT": "地緣+關稅雙重壓力下的估值天花板"
                }
            }
        }
    }
    
    return swot


def build_bcg_matrix():
    """BCG 矩陣 — 投資組合分類"""
    
    # Load signals for growth/score data
    signals = load_json(os.path.join(DATA_DIR, 'signals.json'))
    sigs = signals.get('signals', [])
    
    bcg = {
        "description": "BCG矩陣：按成長性和市場地位分類。明星(加碼)/金牛(收割)/問題兒童(觀察)/瘦狗(減碼)",
        "updated_at": datetime.utcnow().isoformat() + 'Z',
        "matrix": {
            "stars": {
                "label": "⭐ 明星（高成長+高市佔）",
                "action": "核心持倉，逢低加碼",
                "tickers": [
                    {"ticker": "AMD", "reason": "2027營收+80%, CPU+GPU雙線擴張"},
                    {"ticker": "AVGO", "reason": "ASIC+網通雙引擎, AI營收占比持續提升"},
                    {"ticker": "CRWD", "reason": "資安龍頭, ARR+27%加速成長, 併購ZS擴大護城河"},
                    {"ticker": "MU", "reason": "HBM供不應求, 2027產出75%已被鎖定"}
                ]
            },
            "cash_cows": {
                "label": "🐄 金牛（低成長+高市佔）",
                "action": "收割現金流，不追高",
                "tickers": [
                    {"ticker": "MSFT", "reason": "雲端+AI整合穩健但成長放緩"},
                    {"ticker": "AAPL", "reason": "生態系鎖定但硬體成長有限"},
                    {"ticker": "TSM", "reason": "技術獨佔但估值已反映，成長受產能限制"}
                ]
            },
            "question_marks": {
                "label": "❓ 問題兒童（高成長+低市佔/未驗證）",
                "action": "小倉位觀察，等驗證點",
                "tickers": [
                    {"ticker": "INTC", "reason": "ASIC 50億年化, 14A有潛力但獲利要等2028"},
                    {"ticker": "MRVL", "reason": "FY2028營收220億目標, 但稀釋風險"},
                    {"ticker": "SMCI", "reason": "AI伺服器成長快但治理問題+低毛利"}
                ]
            },
            "dogs": {
                "label": "🐕 瘦狗（高風險/結構性問題）",
                "action": "減碼或迴避",
                "tickers": [
                    {"ticker": "NVDA", "reason": "基本面強但治理+法律風險壓制估值, 目前不可投資"},
                    {"ticker": "ORCL", "reason": "高度依賴OpenAI合約, CDS擴大"}
                ]
            }
        },
        "note": "BCG分類會隨財報和事件動態調整。NVDA基本面沒問題，是治理風險把它暫時放到瘦狗。10-Q乾淨交出就可能回到明星。"
    }
    
    return bcg


def main():
    print("🔧 Building StockIQ Analytical Database...")
    
    db = {
        "version": "1.0",
        "generated_at": datetime.utcnow().isoformat() + 'Z',
        "description": "StockIQ 分析資料庫 — 品管×商業分析框架的系統化應用",
        "modules": {}
    }
    
    print("  📊 SPC 管制圖基線...")
    db["modules"]["spc_baselines"] = build_spc_baselines()
    
    print("  ⚠️ FMEA 風險清冊...")
    db["modules"]["fmea_registry"] = build_fmea_registry()
    
    print("  🏭 五力分析...")
    db["modules"]["five_forces"] = build_five_forces()
    
    print("  🔗 供應鏈價值圖...")
    db["modules"]["value_chain"] = build_value_chain()
    
    print("  📈 分層基線...")
    db["modules"]["sector_baselines"] = build_sector_baselines()
    
    print("  🎯 SWOT 分析...")
    db["modules"]["swot"] = build_swot_templates()
    
    print("  📦 BCG 矩陣...")
    db["modules"]["bcg_matrix"] = build_bcg_matrix()
    
    # Write out
    out_path = os.path.join(DATA_DIR, 'analytical_db.json')
    with open(out_path, 'w') as f:
        json.dump(db, f, ensure_ascii=False, indent=2, default=str)
    
    size = os.path.getsize(out_path)
    print(f"\n✅ Analytical DB built: {out_path} ({size:,} bytes)")
    
    # Summary
    fmea = db["modules"]["fmea_registry"]
    risks = fmea["risk_items"]
    print(f"\n📋 Summary:")
    print(f"  SPC indicators: {len(db['modules']['spc_baselines']['indicators'])}")
    print(f"  FMEA risks: {len(risks)} (top RPN: {risks[0]['ticker']} {risks[0]['failure_mode']} = {risks[0]['RPN']})")
    print(f"  Industries (5-forces): {len(db['modules']['five_forces']['industries'])}")
    print(f"  Value chains: {len(db['modules']['value_chain']['chains'])}")
    print(f"  Sector baselines: {len(db['modules']['sector_baselines']['sectors'])}")
    print(f"  SWOT companies: {len(db['modules']['swot']['companies'])}")
    print(f"  BCG categories: {len(db['modules']['bcg_matrix']['matrix'])}")


if __name__ == '__main__':
    main()
