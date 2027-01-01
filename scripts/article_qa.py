#!/usr/bin/env python3
"""
StockIQ 文章品質保證 (QA) — 自動化審稿
========================================
基於 Muse 多次審稿的回饋建立的檢查清單。
每篇文章發布前必須通過所有檢查。

用法:
    python3 article_qa.py <article.html>
    python3 article_qa.py --narrative <narrative_body.html>
"""
import re, sys, json, os
from datetime import datetime, timedelta


class ArticleQA:
    """文章品質保證檢查器"""
    
    def __init__(self, html, title='', findings=None):
        self.html = html
        self.text = re.sub(r'<[^>]*>', ' ', html)  # strip tags for text analysis
        self.title = title or self._extract_title()
        self.findings = findings or []
        self.results = []
        self.score = 100
    
    def _extract_title(self):
        m = re.search(r'<h[12][^>]*>(.*?)</h[12]>', self.html)
        return re.sub(r'<[^>]*>', '', m.group(1)) if m else ''
    
    def _fail(self, category, issue, deduct=10, suggestion=''):
        self.results.append({
            'status': '❌',
            'category': category,
            'issue': issue,
            'suggestion': suggestion,
            'deduct': deduct,
        })
        self.score -= deduct
    
    def _warn(self, category, issue, deduct=5, suggestion=''):
        self.results.append({
            'status': '⚠️',
            'category': category,
            'issue': issue,
            'suggestion': suggestion,
            'deduct': deduct,
        })
        self.score -= deduct
    
    def _pass(self, category, detail=''):
        self.results.append({
            'status': '✅',
            'category': category,
            'issue': detail,
            'deduct': 0,
        })
    
    # ========================================
    # 1. 標題承諾兌現
    # ========================================
    def check_title_delivers(self):
        """標題問的問題，文中是否有回答"""
        # Detect question patterns in title
        question_markers = ['還是', '？', '嗎', '為什麼', '是否']
        has_question = any(m in self.title for m in question_markers)
        
        if has_question:
            # Check if answer exists in body
            # Look for conclusion/judgment patterns
            answer_patterns = [
                r'答案[：是]',
                r'結論[：是]',
                r'判斷[：是]',
                r'不是.*而是',
                r'是.*不是',
                r'原因[是在]',
                r'因為',
            ]
            has_answer = any(re.search(p, self.text) for p in answer_patterns)
            
            if not has_answer:
                self._fail('標題兌現', 
                    f'標題「{self.title[:40]}」包含問題但文中沒有明確回答',
                    deduct=15,
                    suggestion='在核心判斷段直接回答標題的問題')
            else:
                self._pass('標題兌現', '標題問題有在文中回答')
        else:
            self._pass('標題兌現', '標題非問句式')
    
    # ========================================
    # 2. 證據鏈完整性
    # ========================================
    def check_evidence_chain(self):
        """證據鏈是否包含必要數據"""
        
        # 2a. 個股漲跌幅 (至少 8 個)
        ticker_changes = re.findall(r'[A-Z]{2,5}\s*[+-]?\d+\.?\d*%', self.text)
        if len(ticker_changes) < 8:
            self._fail('證據鏈', 
                f'只有 {len(ticker_changes)} 個標的漲跌幅，需至少 8 個',
                deduct=10,
                suggestion='補上 10 個主要標的的個別漲跌幅')
        else:
            self._pass('證據鏈', f'{len(ticker_changes)} 個標的有漲跌數據')
        
        # 2b. VIX 變化量 (不只是水位)
        has_vix = 'VIX' in self.text or 'vix' in self.text.lower()
        vix_change = bool(re.search(r'VIX.*[+-]\d+\.?\d*', self.text) or 
                         re.search(r'VIX.*從.*到|VIX.*→', self.text))
        if not has_vix:
            self._fail('證據鏈', 'VIX 完全未提及', deduct=10)
        elif not vix_change:
            self._fail('證據鏈', 
                'VIX 只有水位沒有變化量',
                deduct=10,
                suggestion='加上 VIX 從 X 到 Y (+Z)，讀者要知道方向不只是位置')
        else:
            self._pass('證據鏈', 'VIX 有水位和變化量')
        
        # 2c. 成交量 (hard fail — 沒量能無法判斷真假訊號)
        volume_keywords = ['量能', '成交量', '均量', 'volume', '量比', '量放大', '量縮', '成交額']
        has_volume = any(k in self.text for k in volume_keywords)
        if not has_volume:
            self._fail('證據鏈', 
                '沒有成交量數據 — 無法區分有量跌 vs 無量跌',
                deduct=10,
                suggestion='加上成交量 vs 20日均量比，這是判斷真假訊號的關鍵')
        else:
            self._pass('證據鏈', '有成交量分析')
        
        # 2d. Breadth / dispersion (hard fail — 沒分散度無法判斷系統性 vs 輪動)
        dispersion_keywords = ['分散', '相關性', '全面', '輪動', '領跌', '逆漲', '漲跌比', 'breadth']
        has_dispersion = any(k in self.text for k in dispersion_keywords)
        if not has_dispersion:
            self._fail('證據鏈',
                '沒有分散度/breadth 分析 — 無法判斷系統性 vs 板塊輪動',
                deduct=10,
                suggestion='說明是全面下殺(系統性)還是板塊輪動(分散)，用漲跌比或標準差')
        else:
            self._pass('證據鏈', '有分散度分析')
    
    # ========================================
    # 3. 觸發 vs 結構分離
    # ========================================
    def check_trigger_vs_structural(self):
        """今天的觸發因子和長期結構風險是否有區分"""
        has_fmea = 'FMEA' in self.text or 'RPN' in self.text or 'qt-fmea' in self.html
        
        if has_fmea:
            # Check if there's a clear section for "today's trigger"
            trigger_keywords = ['今天', '觸發', '導火線', '直接原因', '盤中', '開盤']
            structural_keywords = ['結構', '長期', '中期風險', '風險矩陣']
            
            has_trigger_section = any(k in self.text for k in trigger_keywords)
            has_structural_section = any(k in self.text for k in structural_keywords)
            
            if has_trigger_section and has_structural_section:
                self._pass('觸發/結構分離', '有區分短期觸發和長期結構風險')
            elif not has_trigger_section:
                self._warn('觸發/結構分離',
                    'FMEA 存在但沒有明確的「今天為什麼」段落',
                    suggestion='先回答今天的觸發因子，再帶入 FMEA 長期風險')
            else:
                self._pass('觸發/結構分離')
    
    # ========================================
    # 4. 行動建議合理性
    # ========================================
    def check_action_items(self):
        """行動建議是否有前提條件"""
        # Find specific numbers in action items
        action_sections = re.findall(r'qt-action.*?</div>', self.html, re.DOTALL)
        
        # Check for overly specific instructions without premises
        directive_patterns = [
            r'倉位.*?(\d+)%',
            r'減碼.*?(\d+)%', 
            r'加碼.*?(\d+)%',
            r'配置.*?(\d+)%',
        ]
        
        for section in action_sections:
            section_text = re.sub(r'<[^>]*>', '', section)
            for pattern in directive_patterns:
                matches = re.findall(pattern, section_text)
                for m in matches:
                    # Check if there's a premise (如果/若/當/視)
                    premise_keywords = ['如果', '若', '當', '視', '根據', '取決於']
                    context_start = max(0, section_text.find(m) - 50)
                    context = section_text[context_start:section_text.find(m) + 20]
                    has_premise = any(k in context for k in premise_keywords)
                    
                    if not has_premise:
                        self._warn('行動建議',
                            f'「{context.strip()[:40]}」有具體數字但沒前提條件',
                            deduct=3,
                            suggestion='加上「如果...」或「視個人風險承受度」等前提')
        
        # Check has disclaimer
        if '非個別投資建議' in self.text or '不構成投資建議' in self.text or '免責' in self.text:
            self._pass('免責聲明', '有免責聲明')
        else:
            self._fail('免責聲明', '沒有免責聲明', deduct=10)
    
    # ========================================
    # 5. 日期正確性
    # ========================================
    def check_dates(self):
        """檢查文中日期是否為交易日"""
        import calendar
        
        # Find dates in format YYYY-MM-DD or MM/DD
        dates_full = re.findall(r'2026-(\d{2})-(\d{2})', self.text)
        dates_short = re.findall(r'(\d{1,2})/(\d{1,2})', self.text)
        
        weekend_dates = []
        for m, d in dates_full:
            try:
                dt = datetime(2026, int(m), int(d))
                if dt.weekday() >= 5:  # Saturday=5, Sunday=6
                    weekend_dates.append(f'2026-{m}-{d} ({calendar.day_name[dt.weekday()]})')
            except:
                pass
        
        # Find timezone conversion contexts to exclude
        tz_dates = set()
        for tz_m in re.finditer(r'(?:台北|東京|台灣時間)\s*(\d{1,2})/(\d{1,2})', self.text):
            tz_dates.add((tz_m.group(1), tz_m.group(2)))
        # Also exclude dates in source citations (報導, 來源)
        for src_m in re.finditer(r'(?:報導|來源)[^，。]*?(\d{1,2})/(\d{1,2})', self.text):
            tz_dates.add((src_m.group(1), src_m.group(2)))
        
        # Detect year from article
        year_match_wd = re.search(r'(202[0-9])-\d{2}-\d{2}', self.html)
        base_year = int(year_match_wd.group(1)) if year_match_wd else datetime.now().year
        base_month = int(year_match_wd.group(0).split('-')[1]) if year_match_wd else 1
        
        for m, d in dates_short:
            try:
                mi, di = int(m), int(d)
                if 1 <= mi <= 12 and 1 <= di <= 31:
                    if (m, d) in tz_dates or (str(mi), str(di)) in tz_dates:
                        continue  # Skip timezone conversions and source dates
                    # Year inference
                    check_year = base_year
                    if base_month <= 2 and mi >= 11:
                        check_year = base_year - 1  # Article Jan, ref Dec → prev year
                    elif base_month >= 11 and mi <= 2:
                        check_year = base_year + 1  # Article Dec, ref Jan → next year
                    dt = datetime(check_year, mi, di)
                    if dt.weekday() >= 5:
                        weekend_dates.append(f'{m}/{d} ({calendar.day_name[dt.weekday()]})')
            except:
                pass
        
        if weekend_dates:
            self._fail('日期', 
                f'週末日期出現在文中: {", ".join(weekend_dates[:3])}',
                deduct=5,
                suggestion='改為最近的交易日')
        else:
            self._pass('日期', '日期都是交易日')
        
        # Check weekday labels match actual day
        weekday_map = {'一': 0, '二': 1, '三': 2, '四': 3, '五': 4, '六': 5, '日': 6}
        weekday_labels = re.findall(r'(\d{1,2})/(\d{1,2})\s*[（(](?:週|星期)?([一二三四五六日])[）)]', self.text)
        
        # Detect year from article date (look for YYYY-MM-DD or YYYY pattern)
        year_match = re.search(r'(202[0-9])-\d{2}-\d{2}', self.html)
        year = int(year_match.group(1)) if year_match else datetime.now().year
        
        wrong_days = []
        for m, d, day_char in weekday_labels:
            try:
                # Year inference: the article date gives us context
                check_year = year
                if year_match:
                    article_month = int(year_match.group(0).split('-')[1])
                    ref_month = int(m)
                    # If article is Jan and ref is Dec → previous year
                    if article_month <= 2 and ref_month >= 11:
                        check_year = year - 1
                    # If article is Dec and ref is Jan → next year
                    elif article_month >= 11 and ref_month <= 2:
                        check_year = year + 1
                dt = datetime(check_year, int(m), int(d))
                expected = dt.weekday()
                actual = weekday_map.get(day_char, -1)
                if actual != expected:
                    expected_char = [k for k,v in weekday_map.items() if v == expected][0]
                    wrong_days.append(f'{m}/{d} 寫週{day_char}，實際週{expected_char}')
            except:
                pass
        if wrong_days:
            self._fail('日期',
                f'星期標錯: {"; ".join(wrong_days[:3])}',
                deduct=10,
                suggestion='先查日曆確認星期幾再寫')
    
    # ========================================
    # 6. 新聞時效性
    # ========================================
    def check_news_freshness(self):
        """檢查引用的新聞是否標明日期"""
        # Check for news references without dates
        old_date_patterns = re.findall(r'(?:11|10|9)月\s*\d{1,2}\s*日', self.text)
        if old_date_patterns:
            self._warn('新聞時效',
                f'引用了較舊的新聞 ({", ".join(old_date_patterns[:3])})',
                suggestion='標明是歷史背景，區分於今天的觸發因子')
        else:
            self._pass('新聞時效', '未發現明顯舊聞引用')
    
    # ========================================
    # 7. 品質工具
    # ========================================
    def check_quality_tools(self):
        """品質工具是否存在且有效"""
        tools = {
            'SPC': 'qt-spc' in self.html or 'SPC' in self.text,
            'FMEA': 'qt-fmea' in self.html or 'FMEA' in self.text,
            'Action': 'qt-action' in self.html,
        }
        
        present = sum(1 for v in tools.values() if v)
        if present < 2:
            self._warn('品質工具', f'只有 {present}/3 種品質工具')
        else:
            self._pass('品質工具', f'{present}/3 種品質工具')
        
        # FMEA must pair with action
        fmea_count = len(re.findall(r'qt-fmea', self.html))
        action_count = len(re.findall(r'qt-action', self.html))
        if fmea_count > 0 and action_count < fmea_count:
            self._warn('FMEA配對', 
                f'FMEA {fmea_count} 個但 action 只有 {action_count} 個',
                suggestion='每個 FMEA 後面跟一個投資人行動')
    
    # ========================================
    # 8. 信心等級
    # ========================================
    def check_confidence(self):
        if 'confidence' in self.html or '信心等級' in self.text:
            self._pass('信心等級', '有信心等級')
        else:
            self._warn('信心等級', '缺少信心等級', deduct=5)
    
    # ========================================
    # 9. 文章長度
    # ========================================
    def check_length(self):
        char_count = len(self.text.strip())
        if char_count < 800:
            self._fail('長度', f'只有 {char_count} 字，太短', deduct=10)
        elif char_count > 5000:
            self._warn('長度', f'{char_count} 字可能太長', deduct=3)
        else:
            self._pass('長度', f'{char_count} 字')
    
    # ========================================
    # 10. 禁用詞
    # ========================================
    def check_banned_words(self):
        banned = ['大人', '韭菜', '蘇媽', '老黃', '值得注意', '引發關注', 
                  '不容忽視', '建議買入', '建議賣出', '強烈推薦', '給你的備註']
        found = [w for w in banned if w in self.text]
        if found:
            self._fail('禁用詞', f'包含禁用詞: {", ".join(found)}')
        else:
            self._pass('禁用詞', '無禁用詞')
    
    # ========================================
    # 11. 標題 vs 內文一致性
    # ========================================
    def check_title_consistency(self):
        """標題敘述是否與內文事實矛盾"""
        title_lower = self.title.lower()
        
        # Detect claim patterns in title
        bullish_title = any(w in self.title for w in ['反彈', '大漲', '噴出', '飆', '翻多'])
        
        if bullish_title:
            # Check if the stocks implied in title actually went up
            # Extract ticker mentions from title
            title_tickers = re.findall(r'([A-Z]{2,5})', self.title)
            for ticker in title_tickers:
                # Find this ticker's change in body
                pattern = rf'{ticker}\s*[^+\-\d]*?(-\d+\.?\d*%)'
                neg_match = re.search(pattern, self.text)
                if neg_match:
                    self._fail('標題一致',
                        f'標題暗示上漲但 {ticker} 實際 {neg_match.group(1)}',
                        deduct=15,
                        suggestion='標題不能跟內文事實矛盾，讀者會覺得被騙')
                    return
        
        self._pass('標題一致', '標題與內文方向一致')
    
    # ========================================
    # 11.5 標題主角必須有數據
    # ========================================
    def check_title_tickers_have_data(self):
        """標題提到的股票在內文必須有漲跌幅"""
        title_tickers = re.findall(r'\b([A-Z]{2,5})\b', self.title)
        # Exclude common non-ticker words
        exclude = {'VIX', 'SPY', 'QQQ', 'ETF', 'SPC', 'FMEA', 'BCG', 'RPN', 'AI', 'AMD'}
        # AMD is actually a ticker, keep it
        exclude.discard('AMD')
        tickers = [t for t in title_tickers if t not in exclude or t == 'AMD']
        
        missing = []
        for ticker in tickers:
            # Check if body has this ticker with a percentage
            has_pct = re.search(rf'{ticker}[^<]{{0,40}}[+-]?\d+\.?\d*\s*%', self.text)
            if not has_pct:
                # Also check reversed: percentage then ticker
                has_pct = re.search(rf'[+-]?\d+\.?\d*\s*%[^<]{{0,40}}{ticker}', self.text)
            if not has_pct:
                missing.append(ticker)
        
        if missing:
            self._fail('標題數據',
                f'標題提到 {", ".join(missing)} 但內文沒有漲跌幅',
                deduct=10,
                suggestion=f'讀者點進來找 {", ".join(missing)} 的數據，找不到就走了')
        elif tickers:
            self._pass('標題數據', f'標題主角 {", ".join(tickers)} 都有數據')
    
    # ========================================
    # 12. SPY vs S&P 500 指數混淆
    # ========================================
    def check_spy_index_confusion(self):
        """SPY 價格 (~700) 和 S&P 500 指數 (~6900) 不能混用"""
        # SPY is ~$697, S&P 500 index is ~6,900
        spy_mentions = re.findall(r'SPY\s*\$\s*([\d,]+\.?\d+)', self.text)
        for val in spy_mentions:
            try:
                num = float(val.replace(',', ''))
            except (ValueError, AttributeError):
                continue
            if num > 2000:  # This is S&P 500 index, not SPY ETF
                self._fail('SPY混淆',
                    f'SPY 後面接 {val}，這是 S&P 500 指數點位不是 SPY 價格',
                    deduct=15,
                    suggestion='SPY ~$697 是 ETF 價格，S&P 500 ~6,900 是指數。不要混用')
                return
        self._pass('SPY混淆', 'SPY/S&P 500 使用正確')
    
    # ========================================
    # 13. 系統自言自語洩漏
    # ========================================
    def check_system_leak(self):
        """系統內部校正語不該出現在文章裡"""
        leak_patterns = [
            (r'來源日期不一致', '查證結果不該直接印出來'),
            (r'系統.*校正', '系統內部語言'),
            (r'相差剛好.*等於日變動', '內部校正說明'),
            (r'應是.*的差異', '推測語句不該面對讀者'),
            (r'給你的備註', '內部備註洩漏'),
            (r'待驗證.*查證', '內部待辦'),
            (r'我沒有收到', 'Claude 對話回覆洩漏'),
            (r'無法補段落', 'Claude 對話回覆洩漏'),
            (r'請把完整原文', 'Claude 對話回覆洩漏'),
            (r'沒有原文就硬寫', 'Claude 對話回覆洩漏'),
            (r'收到後我會', 'Claude 對話回覆洩漏'),
            (r'純 HTML.*不加.*標記', 'Claude prompt 洩漏'),
            (r'修正後標題[：:]', '編輯過程洩漏'),
            (r'原始標題[：:]', '編輯過程洩漏'),
            (r'編輯註[：:]', '內部編輯註洩漏'),
            (r'核心判斷[：:]\s*\[', '內部標記洩漏（方括號）'),
            (r'發佈前請', '內部備忘洩漏'),
            (r'請與資料源核對', '內部流程洩漏'),
        ]
        
        # Also check for HTML comments (should never appear in published article)
        html_comments = re.findall(r'<!--.*?-->', self.html, re.DOTALL)
        for comment in html_comments:
            if '編輯' in comment or '註' in comment or '新增' in comment or 'TODO' in comment.upper():
                self._fail('系統洩漏',
                    f'HTML 註解洩漏：{comment[:50]}',
                    deduct=10,
                    suggestion='發佈版本不應包含 HTML 編輯註解')
        for pattern, reason in leak_patterns:
            if re.search(pattern, self.text):
                self._fail('系統洩漏',
                    f'「{re.search(pattern, self.text).group()[:30]}」— {reason}',
                    deduct=10,
                    suggestion='查證完寫一個確定的數字，不要把過程印出來')
                return
        self._pass('系統洩漏', '無系統內部語言洩漏')
    
    # ========================================
    # (13.2) StockIQ 判斷
    # ========================================
    def check_verdict(self):
        """文章必須有明確的分析立場"""
        has_verdict_box = 'qt-verdict' in self.html
        has_verdict_text = bool(re.search(r'我們認為|StockIQ 判斷|判斷[：:]', self.text))
        
        # Check for cop-out phrases
        copout_phrases = ['待觀察', '可能漲也可能跌', '有待驗證', '尚無法判斷']
        has_copout = any(p in self.text for p in copout_phrases)
        
        if has_verdict_box or has_verdict_text:
            if has_copout and not has_verdict_text:
                self._warn('判斷立場',
                    '有判斷框但結論是迴避語（待觀察/可能漲也可能跌）',
                    deduct=5,
                    suggestion='「我們認為 X，因為 Y」才是判斷')
            else:
                self._pass('判斷立場', '有明確的分析立場')
        else:
            self._fail('判斷立場',
                '缺少 StockIQ 判斷段 — 讀者不知道你怎麼看',
                deduct=10,
                suggestion='加 <div class="qt-box qt-verdict"> 段，寫「我們認為…因為…」')
    
    # ========================================
    # (13.3) 時區標籤
    # ========================================
    def check_timezone_labels(self):
        """美股和台股事件混在一起時必須標時區"""
        has_us = bool(re.search(r'(NVDA|AMD|AAPL|MSFT|SPY|QQQ|MU|SMCI|DELL|VIX)', self.text))
        has_tw = bool(re.search(r'(台[股積]|加權|日月光|聯發科|\d{4}\.TW)', self.text))
        has_earnings = bool(re.search(r'(財報|earnings)', self.text))
        
        if has_us and has_tw:
            has_tz = bool(re.search(r'(美東|台北|EST|TST|盤後.*清晨|台灣時間|當地時間)', self.text))
            if not has_tz:
                self._warn('時區',
                    '美股和台股事件混合但沒有時區標籤',
                    deduct=5,
                    suggestion='美股事件寫「美東 X/X 盤後（台北 X/X+1 清晨）」')
            else:
                self._pass('時區', '有時區標籤')
        elif has_earnings:
            has_tz = bool(re.search(r'(美東|盤後|盤前|台北|清晨)', self.text))
            if not has_tz:
                self._warn('時區', '財報事件沒標盤前/盤後時點', deduct=5)
            else:
                self._pass('時區', '財報有時點標籤')
        else:
            self._pass('時區', '(單一市場，跳過)')

    # ========================================
    # (13.4) FMEA 來源
    # ========================================
    def check_fmea_sources(self):
        """FMEA 裡的數字必須有來源"""
        # Find FMEA content between qt-fmea and its closing div
        fmea_match = re.search(r'class="qt-box qt-fmea">(.*?)</div>\s*(?:<div class="qt-box(?! qt-fmea)|<div class="scenario|<h[23])', self.html, re.DOTALL)
        if not fmea_match:
            # Try simpler match
            fmea_match = re.search(r'qt-fmea[^>]*>(.{100,}?)</div>', self.html, re.DOTALL)
        if not fmea_match:
            return  # completeness check handles missing FMEA
        
        fmea_text = fmea_match.group(1)
        # Check if numbers in FMEA have sources
        has_numbers = bool(re.search(r'(\$\d+[BMK]|\d+%|RPN)', fmea_text))
        has_sources = bool(re.search(r'(來源|報導|根據|Source|<small>)', fmea_text))
        has_rpn_breakdown = bool(re.search(r'[×xX✕]\s*\d|嚴重度.*發生度.*偵測度|S.*O.*D\s*=', fmea_text))
        
        issues = []
        if has_numbers and not has_sources:
            issues.append('FMEA 數字沒有來源')
        if 'RPN' in fmea_text and not has_rpn_breakdown:
            issues.append('RPN 沒拆 S×O×D')
        
        if issues:
            self._warn('FMEA來源',
                '; '.join(issues),
                deduct=5,
                suggestion='FMEA 裡的每個數字都要標來源和日期，RPN 要拆成 嚴重度×發生度×偵測度')
        else:
            self._pass('FMEA來源', 'FMEA 數字有來源')
    
    # ========================================
    # (13.5) 文章完整度
    # ========================================
    def check_completeness(self):
        """文章必須有完整結構: FMEA + 劇本 + SOP"""
        missing = []
        if 'qt-fmea' not in self.html and 'FMEA' not in self.text:
            missing.append('FMEA 風險矩陣')
        if 'scenario-box' not in self.html and '劇本' not in self.text:
            missing.append('劇本 A/B')
        if '關鍵節點' not in self.text and '近期' not in self.text:
            missing.append('近期關鍵節點')
        
        if missing:
            self._fail('完整度',
                f'缺少: {", ".join(missing)}',
                deduct=15,
                suggestion='文章必須有 FMEA + 劇本 A/B + 近期關鍵節點，讀者才有理由收藏和回訪')
        else:
            self._pass('完整度', 'FMEA + 劇本 + 節點齊全')
    
    # ========================================
    # 14. 同股數字一致性
    # ========================================
    def check_number_consistency(self):
        """同一個股票在文中不能有兩個不同的漲跌幅"""
        import re
        # Find all ticker + percentage pairs (must be close together, within 20 chars)
        pairs = re.findall(r'([A-Z]{2,5}|[\d]{4}\.TW|日月光|台積電|聯發科)\s{0,3}[^+\-\d%]{0,15}?([+-]\d+\.?\d*)%', self.text)
        
        ticker_pcts = {}
        for ticker, pct in pairs:
            pct_f = float(pct)
            if ticker not in ticker_pcts:
                ticker_pcts[ticker] = set()
            ticker_pcts[ticker].add(pct_f)
        
        conflicts = []
        for ticker, pcts in ticker_pcts.items():
            if len(pcts) > 1:
                # Allow small rounding differences (0.1%)
                sorted_pcts = sorted(pcts)
                if sorted_pcts[-1] - sorted_pcts[0] > 0.15:
                    pct_strs = [f'{p:+.1f}%' for p in sorted(pcts)]
                    conflicts.append(f'{ticker}: {" vs ".join(pct_strs)}')
        
        if conflicts:
            self._fail('數字一致',
                f'同股不同數字: {"; ".join(conflicts[:3])}',
                deduct=10,
                suggestion='同一個股票在全文只能有一個漲跌幅數字')
        else:
            self._pass('數字一致', '同股數字一致')
    
    # ========================================
    # 14.5 算術驗證
    # ========================================
    def check_arithmetic(self):
        """驗證文中自算的比率、倍數、百分比是否正確"""
        import re
        errors = []

        # Pattern: X 億的 RPO 大約是年營收的 N.N 倍（以年化 $YYY 億計）
        ratio_patterns = [
            # "X 是 Y 的 N.N 倍"
            r'(\d+\.?\d*)\s*億[^。]*?是[^。]*?(\d+\.?\d*)\s*億[^。]*?(\d+\.?\d*)\s*倍',
            # "X / Y = N.N"  
            r'(\d+\.?\d*)\s*÷\s*(\d+\.?\d*)\s*=\s*(\d+\.?\d*)',
        ]
        for pat in ratio_patterns:
            for m in re.finditer(pat, self.text):
                try:
                    a, b, claimed = float(m.group(1)), float(m.group(2)), float(m.group(3))
                    if b > 0:
                        actual = a / b
                        if abs(actual - claimed) / max(claimed, 0.01) > 0.15:  # >15% off
                            errors.append(f'{a}÷{b}={actual:.2f}，文中寫 {claimed}')
                except:
                    pass

        # Pattern: "X × 2 = Y" or "X 乘 2 = Y"
        mult_patterns = [
            r'(\d+\.?\d*)\s*[×x]\s*(\d+\.?\d*)\s*=\s*(\d+\.?\d*)',
        ]
        for pat in mult_patterns:
            for m in re.finditer(pat, self.text):
                try:
                    a, b, claimed = float(m.group(1)), float(m.group(2)), float(m.group(3))
                    actual = a * b
                    if abs(actual - claimed) / max(claimed, 0.01) > 0.05:
                        errors.append(f'{a}×{b}={actual:.1f}，文中寫 {claimed}')
                except:
                    pass

        if errors:
            self._fail('算術驗證',
                f'算術錯誤: {"; ".join(errors[:3])}',
                deduct=15,
                suggestion='所有自算比率發佈前過一次驗算：倍數、百分比、年化')
        else:
            self._pass('算術驗證', '(未偵測到算術錯誤)')

    # ========================================
    # 14.6 結尾完整性 (截斷偵測)
    # ========================================
    def check_ending_integrity(self):
        """結尾不能截斷：免責聲明必須在最後，FMEA 不能排在免責後面"""
        # Check for truncation: last 200 chars should contain closing tags or disclaimer
        last_500 = self.text[-500:] if len(self.text) > 500 else self.text
        last_html_500 = self.html[-500:] if len(self.html) > 500 else self.html
        
        issues = []
        
        # 1. Check if article ends mid-sentence (truncation)
        stripped = self.text.rstrip()
        if stripped and stripped[-1] not in '。！？」）>】':
            # Check if it looks like a cut-off
            if not stripped.endswith('免責聲明') and not stripped.endswith('投資建議'):
                # Allow if it ends with a complete HTML tag
                if not re.search(r'</\w+>\s*$', self.html.rstrip()):
                    issues.append('文章可能截斷（最後一個字不是句號/問號）')
        
        # 2. Check substantial content after disclaimer (wrong order)
        # Allow quality tools (SPC/FMEA/信心卡) in a compact footer after disclaimer
        disclaimer_pos = self.text.find('免責')
        if disclaimer_pos > 0:
            after_disclaimer = self.text[disclaimer_pos:]
            # Only flag if there's a full narrative section (h2/h3 with paragraphs) after disclaimer
            if re.search(r'今天的故事|劇本結算|市場概覽', after_disclaimer):
                issues.append('敘事段落排在免責聲明之後（順序錯誤）')
        
        # 3. Check if table is cut off (row without closing tag)
        if re.search(r'<tr[^>]*>[^<]*$', last_html_500):
            issues.append('表格最後一行可能截斷')
        
        # 4. Check for unclosed SVG tags (truncated charts)
        svg_opens = len(re.findall(r'<svg\b', self.html))
        svg_closes = len(re.findall(r'</svg>', self.html))
        if svg_opens > svg_closes:
            issues.append(f'SVG 未關閉（開 {svg_opens} 個，關 {svg_closes} 個）→ 圖表截斷')
        
        # 5. Check for unclosed tags that indicate mid-content truncation
        for tag in ['table', 'div', 'article']:
            opens = len(re.findall(rf'<{tag}\b', self.html))
            closes = len(re.findall(rf'</{tag}>', self.html))
            if opens > closes + 1:  # allow 1 mismatch for edge cases
                issues.append(f'<{tag}> 未關閉（開 {opens}，關 {closes}）')
        
        if issues:
            self._fail('結尾完整',
                f'{"; ".join(issues)}',
                deduct=15,
                suggestion='發佈前掃描最後 200 字：免責聲明在最後、表格完整、無截斷')
        else:
            self._pass('結尾完整', '結尾完整')

    # ========================================
    # 14.7 數據凍結偵測
    # ========================================
    def check_data_freshness(self):
        """VIX 等關鍵讀數如果跟前一篇完全相同，可能是數據沒更新"""
        try:
            # Load previous article
            blog_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'blog')
            articles_path = os.path.join(blog_dir, 'articles.json')
            with open(articles_path) as f:
                articles = json.load(f)
            
            # Find previous pulse article
            pulse_articles = [a for a in articles if a.get('type') == 'pulse']
            if len(pulse_articles) < 2:
                self._pass('數據新鮮', '(前文不足，跳過)')
                return
            
            prev_file = pulse_articles[1].get('file', '')
            prev_path = os.path.join(blog_dir, prev_file)
            if not os.path.exists(prev_path):
                self._pass('數據新鮮', '(前文不存在，跳過)')
                return
            
            with open(prev_path) as f:
                prev_text = re.sub(r'<[^>]+>', ' ', f.read())
            
            # Extract VIX values from both
            def extract_vix(text):
                matches = re.findall(r'VIX\s*[：:=]?\s*(\d+\.?\d+)', text)
                return set(matches)
            
            current_vix = extract_vix(self.text)
            prev_vix = extract_vix(prev_text)
            
            frozen = current_vix & prev_vix
            if frozen and len(frozen) > 0:
                self._warn('數據新鮮',
                    f'VIX {", ".join(frozen)} 跟前一篇完全相同，數據可能沒更新',
                    deduct=10,
                    suggestion='跨日相同的讀數要確認是真的還沒變，還是數據源沒刷新')
            else:
                self._pass('數據新鮮', 'VIX 讀數已更新')
        except Exception:
            self._pass('數據新鮮', '(檢查跳過)')

    # ========================================
    # 14.8 標題主角數據檢查
    # ========================================
    def check_title_hero_has_evidence(self):
        """標題主角的關鍵數據必須在文中出現，行動項引用的數據也必須在文中"""
        # Extract action items
        action_text = ''
        for m in re.finditer(r'(?:行動|建議|操作)[^：:]*[：:]([^<]{10,200})', self.text):
            action_text += m.group(1) + ' '
        
        if not action_text:
            self._pass('行動數據', '(無行動項)')
            return
        
        # Find tickers mentioned in actions with "量能" or similar
        action_tickers = re.findall(r'([A-Z]{2,5})\s*(?:量能|成交量|volume)', action_text)
        
        missing = []
        for ticker in action_tickers:
            # Check if volume data for this ticker exists in the article body
            vol_pattern = rf'{ticker}\s[^。]{{0,50}}(?:倍|量|volume|成交)'
            if not re.search(vol_pattern, self.text):
                missing.append(ticker)
        
        if missing:
            self._warn('行動數據',
                f'行動項叫讀者盯 {", ".join(missing)} 量能，但文中沒給量能數據',
                deduct=5,
                suggestion='自己沒提供的數據不要叫讀者盯')
        else:
            self._pass('行動數據', '行動項引用的數據在文中都有')

    # ========================================
    # 15. 標題重複檢查
    # ========================================
    def check_title_uniqueness(self):
        """標題不能跟最近文章重複"""
        try:
            articles_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'blog', 'articles.json')
            with open(articles_path) as f:
                articles = json.load(f)
            
            # Get recent titles (excluding current)
            recent_titles = []
            for a in articles:
                t = a.get('title', '')
                if t and t != self.title:
                    recent_titles.append(t)
            
            # Check if current title is too similar to any recent one
            # Simple: check if first 10 chars match
            title_prefix = self.title[:10]
            for rt in recent_titles[:5]:  # check last 5
                if rt[:10] == title_prefix:
                    self._warn('標題重複',
                        f'標題開頭跟「{rt[:30]}…」雷同',
                        deduct=5,
                        suggestion='連續幾天的標題主詞應該不同，避免讀者以為重複發文')
                    return
            self._pass('標題重複', '標題跟近期文章不重複')
        except:
            self._pass('標題重複', '(跳過)')
    
    # ========================================
    # v2 Merge Validation (4 hard error checks)
    # ========================================
    
    def check_vix_calculation(self):
        """#QA-V2-01: VIX 漲幅口徑必須統一。
        如果頁首寫 VIX +X%，內文也寫 VIX 漲幅，兩者必須一致。
        日漲跌 vs 多日漲跌必須標明期間。"""
        import re
        # Only match VIX followed closely by a percentage (within 30 chars, no other tickers)
        vix_pcts = re.findall(r'VIX\s+\d+\.?\d*[^%]{0,10}([+-]\d+\.?\d*)%', self.html)
        if len(vix_pcts) >= 2:
            values = [float(v) for v in vix_pcts]
            # Check if there are contradicting values (different by >2pp)
            for i in range(len(values)):
                for j in range(i+1, len(values)):
                    if abs(values[i] - values[j]) > 2.0:
                        self._fail('VIX口徑不一致', f'VIX 漲幅出現 {values[i]}% 和 {values[j]}%，差異 >{abs(values[i]-values[j]):.1f}pp', deduct=15, suggestion='統一為日漲跌或週漲跌，並標明期間（日/週）')
                        return
        self._pass('VIX口徑', 'VIX 漲幅一致')
    
    def check_finding_count_match(self):
        """#QA-V2-02: Findings 宣稱數量必須跟內文列出的數量一致。"""
        import re
        # Look for "Findings: N" in pipeline badge
        badge_match = re.search(r'Findings:\s*(\d+)', self.html)
        if badge_match:
            claimed = int(badge_match.group(1))
            # Count actual finding sections (F-YYYY-MM-DD-TICKER-NNN)
            actual_ids = re.findall(r'F-\d{4}-\d{2}-\d{2}-\w+-\d{3}', self.html)
            unique_ids = len(set(actual_ids))
            if unique_ids > 0 and abs(claimed - unique_ids) > 0:
                self._fail('Finding數量不符', f'Pipeline badge 宣稱 {claimed} findings，內文只列 {unique_ids} 個', deduct=10, suggestion='移除 MARKET 等非個股 finding，或修正 badge 數字')
                return
        self._pass('Finding數量', '數量一致')
    
    def check_zero_values(self):
        """#QA-V2-03: 不能出現 +0.0% 量比 0.00x 這種缺失值偽裝成數據。"""
        import re
        # Check for suspicious zero patterns
        zero_patterns = [
            (r'[A-Z]{2,5}\s+\+0\.0%\s+→\s+\$\d', 'ticker +0.0% 缺漲跌數據'),
            (r'量比:\s*0\.00x', '量比 0.00x 缺成交量數據'),
            (r'\$0\.00[^0-9]', '價格 $0.00 缺收盤價'),
        ]
        for pattern, msg in zero_patterns:
            if re.search(pattern, self.html):
                self._fail('零值偽裝', f'偵測到 {msg} — 缺失值應攔截不應顯示', deduct=15, suggestion='signal type 非 price_move 時不顯示漲跌%和量比')
                return
        self._pass('零值檢查', '無缺失值偽裝')
    
    def check_scenario_direction(self):
        """#QA-V2-04: 劇本名稱方向必須跟門檻條件一致。
        例：「反彈」劇本的升級門檻應該是偏多條件，不是偏空。"""
        import re
        # Find scenario boxes — check that bullish scenarios have at least one upward threshold
        scenarios = re.findall(r'(反彈|回升|多頭|牛市).*?門檻[：:](.*?)(?:</p>|$)', self.html, re.DOTALL)
        for label, threshold in scenarios:
            has_up = '站回' in threshold or '收在' in threshold or '突破' in threshold
            if not has_up:
                self._fail('劇本方向矛盾', f'「{label}」劇本缺少向上門檻（{threshold[:40]}）', deduct=10, suggestion='反彈劇本的升級門檻應包含向上條件')
                return
        
        # Check that bearish scenarios have at least one downward threshold
        scenarios_bear = re.findall(r'(修正|下跌|空頭|熊市).*?門檻[：:](.*?)(?:</p>|$)', self.html, re.DOTALL)
        for label, threshold in scenarios_bear:
            has_down = '跌破' in threshold or '突破' in threshold  # VIX 突破 is bearish
            if not has_down:
                self._fail('劇本方向矛盾', f'「{label}」劇本缺少向下門檻（{threshold[:40]}）', deduct=10, suggestion='修正劇本的升級門檻應包含向下條件')
                return
        
        self._pass('劇本方向', '名稱與門檻方向一致')
    
    # ========================================
    # Run all checks
    # ========================================
    def run(self, article_type='pulse'):
        """Run QA checks appropriate for article type.
        
        Types:
          pulse  — daily market pulse (default, full checks)
          deep   — deep research article (thesis-focused)
          weekly — weekly/monthly report (performance-focused)
        """
        if article_type == 'deep':
            return self._run_deep()
        elif article_type == 'weekly':
            return self._run_weekly()
        else:
            return self._run_pulse()
    
    def _run_pulse(self):
        """Full pulse article QA (29 checks)."""
        self.check_title_delivers()
        self.check_title_consistency()
        self.check_title_tickers_have_data()
        self.check_title_uniqueness()
        self.check_spy_index_confusion()
        self.check_system_leak()
        self.check_verdict()
        self.check_timezone_labels()
        self.check_fmea_sources()
        self.check_completeness()
        self.check_number_consistency()
        self.check_arithmetic()
        self.check_ending_integrity()
        self.check_data_freshness()
        self.check_title_hero_has_evidence()
        self.check_evidence_chain()
        self.check_trigger_vs_structural()
        self.check_action_items()
        self.check_dates()
        self.check_news_freshness()
        self.check_quality_tools()
        self.check_confidence()
        self.check_length()
        self.check_banned_words()
        self.check_vix_calculation()
        self.check_finding_count_match()
        self.check_zero_values()
        self.check_scenario_direction()
        
        self.score = max(0, self.score)
        return self.score, self.results
    
    def _run_deep(self):
        """Deep research article QA (12 checks)."""
        # Thesis & conclusion
        has_thesis = bool(re.search(r'論[點題]|結論|thesis|主張|核心觀點', self.text))
        if has_thesis:
            self._pass('論點', '有明確論點/結論')
        else:
            self._fail('論點', '缺少明確論點或結論', deduct=15, 
                       suggestion='深度研究需要有核心論點和結論段落')
        
        has_conclusion = bool(re.search(r'結論|總結|結語|takeaway|bottom line', self.text, re.IGNORECASE))
        if has_conclusion:
            self._pass('結論', '有結論段落')
        else:
            self._fail('結論', '缺少結論段落', deduct=10)
        
        # Data sources
        source_count = len(re.findall(r'來源|source|SEC|EDGAR|財報|earnings|10-K|10-Q', self.text, re.IGNORECASE))
        if source_count >= 3:
            self._pass('來源', f'{source_count} 個來源標註')
        elif source_count >= 1:
            self._fail('來源', f'只有 {source_count} 個來源標註', deduct=5, 
                       suggestion='每個關鍵數據應標註來源')
        else:
            self._fail('來源', '無來源標註', deduct=15)
        
        # Quality tools (at least 1)
        tools = 0
        if 'FMEA' in self.text: tools += 1
        if 'SPC' in self.text or '管制圖' in self.text: tools += 1
        if 'BCG' in self.text or '矩陣' in self.text: tools += 1
        if 'Value Chain' in self.text or '價值鏈' in self.text: tools += 1
        if tools >= 1:
            self._pass('品質工具', f'{tools} 種品質工具')
        else:
            self._fail('品質工具', '無品質工具', deduct=10,
                       suggestion='深度文至少用一種品質工具（FMEA/SPC/BCG/Value Chain）')
        
        # Common checks
        self.check_system_leak()
        self.check_banned_words()
        self.check_number_consistency()
        self.check_ending_integrity()
        self.check_dates()
        
        # Length: 5000-15000 chars
        if len(self.text) < 3000:
            self._fail('長度', f'{len(self.text)} 字太短', deduct=10)
        elif len(self.text) > 20000:
            self._fail('長度', f'{len(self.text)} 字太長', deduct=3)
        else:
            self._pass('長度', f'{len(self.text)} 字')
        
        # Title
        self.check_title_delivers()
        
        self.score = max(0, self.score)
        return self.score, self.results
    
    def _run_weekly(self):
        """Weekly/monthly report QA (10 checks)."""
        # Performance data
        has_perf = bool(re.search(r'績效|報酬|漲跌|NAV|淨值|回報|return', self.text))
        if has_perf:
            self._pass('績效', '有績效數據')
        else:
            self._fail('績效', '缺少績效數據', deduct=15)
        
        # Portfolio update
        has_portfolio = bool(re.search(r'持倉|部位|portfolio|買入|賣出|加碼|減碼', self.text))
        if has_portfolio:
            self._pass('持倉', '有持倉更新')
        else:
            self._fail('持倉', '缺少持倉更新', deduct=10)
        
        # Outlook
        has_outlook = bool(re.search(r'展望|下週|下月|預期|outlook|劇本|scenario', self.text))
        if has_outlook:
            self._pass('展望', '有展望/劇本')
        else:
            self._fail('展望', '缺少下期展望', deduct=10)
        
        # Common checks
        self.check_system_leak()
        self.check_banned_words()
        self.check_number_consistency()
        self.check_ending_integrity()
        self.check_dates()
        self.check_title_delivers()
        
        self.score = max(0, self.score)
        return self.score, self.results
    
    def report(self):
        score, results = self.run()
        
        print(f'\n{"="*50}')
        print(f'📋 文章品質報告')
        print(f'{"="*50}')
        print(f'標題: {self.title[:50]}')
        print(f'分數: {score}/100')
        print(f'{"="*50}')
        
        for r in results:
            status = r['status']
            cat = r['category']
            issue = r['issue']
            line = f'{status} [{cat}] {issue}'
            if r.get('suggestion'):
                line += f'\n   💡 {r["suggestion"]}'
            print(line)
        
        print(f'\n{"="*50}')
        grade = '🟢 發布' if score >= 80 else '🟡 修改後發布' if score >= 60 else '🔴 重寫'
        print(f'總分: {score}/100 → {grade}')
        print(f'{"="*50}\n')
        
        return score


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='StockIQ Article QA')
    parser.add_argument('path', help='Path to article HTML')
    parser.add_argument('--type', '-t', choices=['pulse', 'deep', 'weekly'], default=None,
                       help='Article type (auto-detected if not specified)')
    args = parser.parse_args()
    
    with open(args.path) as f:
        html = f.read()
    
    # Auto-detect type from filename if not specified
    article_type = args.type
    if not article_type:
        fname = args.path.lower()
        if 'weekly' in fname or 'monthly' in fname:
            article_type = 'weekly'
        elif 'deep' in fname or 'capex' in fname or 'ceg' in fname or 'csp' in fname or 'ai-app' in fname:
            article_type = 'deep'
        else:
            article_type = 'pulse'
    
    qa = ArticleQA(html)
    score, results = qa.run(article_type)
    
    print(f'\n{"="*50}')
    print(f'📋 文章品質報告 [{article_type}]')
    print(f'{"="*50}')
    print(f'標題: {qa.title[:50]}')
    print(f'分數: {score}/100')
    print(f'{"="*50}')
    
    for r in results:
        line = f'{r["status"]} [{r["category"]}] {r["issue"]}'
        if r.get('suggestion'):
            line += f'\n   💡 {r["suggestion"]}'
        print(line)
    
    grade = '🟢 發布' if score >= 80 else '🟡 修改後發布' if score >= 60 else '🔴 重寫'
    print(f'\n總分: {score}/100 → {grade}')
    sys.exit(0 if score >= 60 else 1)
