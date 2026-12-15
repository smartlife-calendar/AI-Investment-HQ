#!/usr/bin/env python3
"""
tracking_review.py - Monthly strategic review of tracking targets
Uses Claude (smart model) to review and recommend tracking changes.
Then hands off to daily Haiku (simple model) for data collection.

Architecture:
  Monthly (Opus/Sonnet): "What should we be watching? Who matters now?"
    → Updates tracking_config.json
    → Creates/retires watchlists
    → Adjusts theme graph
  
  Daily (Haiku): "Collect data for what Opus told us to watch"
    → Runs reporters with current config
    → Generates articles
    → Verifies hypotheses

This separation lets us:
  1. Keep daily costs low (Haiku)
  2. Get strategic depth monthly (smarter model)
  3. Adapt to changing reality automatically
"""
import json, os, sys
from datetime import datetime, timedelta

try:
    import requests
except ImportError:
    pass

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, '..', 'data')
CONFIG_PATH = os.path.join(DATA_DIR, 'tracking_config.json')

def get_api_key():
    key = os.environ.get('CLAUDE_API_KEY')
    if not key:
        _kp = '/data/.openclaw/secrets/claude_api_key'
        if os.path.exists(_kp):
            with open(_kp) as _kf:
                key = _kf.read().strip()
    if key:
        return key
    env_path = os.path.join(SCRIPT_DIR, '..', '.env')
    if os.path.exists(env_path):
        with open(env_path) as f:
            for line in f:
                if line.startswith('CLAUDE_API_KEY='):
                    return line.split('=', 1)[1].strip()
    return None

def load_current_state():
    """Load current tracking config + recent findings for context."""
    config = {}
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH) as f:
            config = json.load(f)
    
    # Load recent news heat data
    heat_dir = os.path.join(DATA_DIR, 'news_heat')
    recent_heat = {}
    if os.path.exists(heat_dir):
        files = sorted(os.listdir(heat_dir), reverse=True)[:7]
        for fname in files:
            with open(os.path.join(heat_dir, fname)) as f:
                recent_heat[fname.replace('.json', '')] = json.load(f)
    
    # Load recent findings
    archive_dir = os.path.join(DATA_DIR, 'findings_archive')
    recent_findings = {}
    if os.path.exists(archive_dir):
        files = sorted(os.listdir(archive_dir), reverse=True)[:7]
        for fname in files:
            with open(os.path.join(archive_dir, fname)) as f:
                recent_findings[fname.replace('.json', '')] = json.load(f)
    
    # Load watchlist results
    watchlist_dir = os.path.join(DATA_DIR, 'watchlists')
    watchlists = []
    if os.path.exists(watchlist_dir):
        for fname in os.listdir(watchlist_dir):
            if fname.endswith('.json'):
                with open(os.path.join(watchlist_dir, fname)) as f:
                    watchlists.append(json.load(f))
    
    return config, recent_heat, recent_findings, watchlists

def run_strategic_review():
    """Use Claude to do a strategic review of tracking targets."""
    api_key = get_api_key()
    if not api_key:
        print("No API key available for strategic review")
        return None
    
    config, recent_heat, recent_findings, watchlists = load_current_state()
    
    # Build context summary
    # Current figures
    figures_summary = []
    for key, fig in config.get('key_figures', {}).items():
        status = fig.get('status', '?')
        roles = ', '.join(fig.get('current_roles', []))
        figures_summary.append(f"  {fig.get('zh', key)} ({fig.get('name', '')}) — {roles} — status: {status}")
    
    # Current policies
    policies_summary = []
    for key, pol in config.get('policy_themes', {}).items():
        policies_summary.append(f"  {pol.get('zh', key)} — {pol.get('current_situation', '?')} — status: {pol.get('status', '?')}")
    
    # Recent heat trends
    heat_summary = []
    for date, data in sorted(recent_heat.items(), reverse=True)[:3]:
        topics = data.get('heat', {})
        for topic_key, topic_data in sorted(topics.items(), key=lambda x: x[1].get('articles', 0), reverse=True)[:3]:
            heat_summary.append(f"  {date}: {topic_data.get('topic_zh', topic_key)} — {topic_data.get('articles', 0)} articles ({topic_data.get('consensus', '?')})")
    
    # Recent high-severity findings
    high_findings = []
    for date, data in sorted(recent_findings.items(), reverse=True)[:5]:
        for f in data.get('findings', []):
            if f.get('severity') == 'high':
                high_findings.append(f"  {date}: {f.get('title_zh', '')}")
    
    # Watchlist results
    wl_summary = []
    for wl in watchlists:
        status = wl.get('status', '?')
        event = wl.get('event', '')[:50]
        conclusion = wl.get('verification', {}).get('conclusion')
        if conclusion:
            confirmed = '✅ 確認' if conclusion.get('hypothesis_confirmed') else '❌ 未確認'
            wl_summary.append(f"  {event} — {confirmed}")
        else:
            wl_summary.append(f"  {event} — 追蹤中")
    
    prompt = f"""你是 StockIQ 的總編輯，正在做月度戰略檢討。

## 目前追蹤的人物
{chr(10).join(figures_summary) if figures_summary else '（無）'}

## 目前追蹤的政策主題
{chr(10).join(policies_summary) if policies_summary else '（無）'}

## 近期新聞熱度趨勢
{chr(10).join(heat_summary[:10]) if heat_summary else '（無數據）'}

## 近期重大發現
{chr(10).join(high_findings[:10]) if high_findings else '（無）'}

## 觀察清單驗證結果
{chr(10).join(wl_summary) if wl_summary else '（無）'}

---

請根據以上資料，回答以下問題（用 JSON 格式）：

1. **人物調整**：哪些人物應該新增/移除/調整？
   - 有沒有新上任的重要官員需要追蹤？
   - 有沒有影響力下降的人物可以降級？
   - 有沒有近期特別活躍的投資人/CEO 值得新增？

2. **政策主題調整**：哪些政策主題應該新增/移除？
   - 有沒有新的立法/行政命令值得追蹤？
   - 有沒有已經過時的政策主題可以移除？

3. **主題知識圖調整**：event_tracker 的 THEME_GRAPH 需要更新嗎？
   - 有沒有新的投資主題？
   - 有沒有需要新增的 ticker？

4. **追蹤策略建議**：
   - 下個月最值得關注的 3 個事件/趨勢是什麼？
   - 有沒有被忽視但可能很重要的角落？

請用以下 JSON 格式回覆：
{{
  "figures_to_add": [
    {{"name": "...", "zh": "...", "roles": ["..."], "search_terms": ["..."], "primary_tickers": ["..."], "themes": ["..."], "why": "..."}}
  ],
  "figures_to_deactivate": ["key1", "key2"],
  "figures_to_update": {{
    "key": {{"field": "new_value"}}
  }},
  "policies_to_add": [
    {{"key": "...", "zh": "...", "keywords": ["..."], "tickers": ["..."], "situation": "..."}}
  ],
  "policies_to_remove": ["key1"],
  "themes_to_add": [
    {{"key": "...", "zh": "...", "primary": ["..."], "supply_chain": ["..."]}}
  ],
  "top3_watch_next_month": [
    {{"event": "...", "why": "...", "tickers": ["..."]}}
  ],
  "blind_spots": ["..."],
  "summary_zh": "一段話總結本月檢討結論"
}}"""
    
    try:
        resp = requests.post(
            'https://api.anthropic.com/v1/messages',
            headers={
                'x-api-key': api_key,
                'anthropic-version': '2023-06-01',
                'content-type': 'application/json'
            },
            json={
                'model': 'claude-sonnet-5-5',
                'max_tokens': 3000,
                'messages': [{'role': 'user', 'content': prompt}]
            },
            timeout=60
        )
        
        if resp.status_code == 200:
            data = resp.json()
            content = data.get('content', [{}])[0].get('text', '')
            return content
        else:
            print(f"API error: {resp.status_code}")
            return None
    except Exception as e:
        print(f"API error: {e}")
        return None

def apply_review(review_json):
    """Apply strategic review recommendations to tracking_config.json."""
    if not os.path.exists(CONFIG_PATH):
        return
    
    with open(CONFIG_PATH) as f:
        config = json.load(f)
    
    try:
        # Try to parse the review JSON
        # Strip markdown code fences if present
        review_text = review_json.strip()
        if review_text.startswith('```'):
            review_text = review_text.split('\n', 1)[1] if '\n' in review_text else review_text[3:]
        if review_text.endswith('```'):
            review_text = review_text[:-3]
        if review_text.startswith('json'):
            review_text = review_text[4:]
        
        review = json.loads(review_text.strip())
    except json.JSONDecodeError as e:
        print(f"Could not parse review JSON: {e}")
        # Save raw review for manual processing
        raw_path = os.path.join(DATA_DIR, f'review_raw_{datetime.utcnow().strftime("%Y-%m")}.txt')
        with open(raw_path, 'w') as f:
            f.write(review_json)
        print(f"Saved raw review to {raw_path}")
        return
    
    changes = []
    
    # Add new figures
    for fig in review.get('figures_to_add', []):
        key = fig.get('name', '').lower().replace(' ', '_').replace('.', '')
        if key and key not in config.get('key_figures', {}):
            config.setdefault('key_figures', {})[key] = {
                'name': fig.get('name', ''),
                'zh': fig.get('zh', ''),
                'current_roles': fig.get('roles', []),
                'search_terms': fig.get('search_terms', [fig.get('name', '')]),
                'primary_tickers': fig.get('primary_tickers', []),
                'secondary_tickers': [],
                'themes': fig.get('themes', []),
                'influence_level': 'high',
                'why_matters': fig.get('why', ''),
                'last_verified': datetime.utcnow().strftime('%Y-%m-%d'),
                'status': 'active',
                'added_by': 'strategic_review'
            }
            changes.append(f"新增人物: {fig.get('zh', fig.get('name', ''))}")
    
    # Deactivate figures
    for key in review.get('figures_to_deactivate', []):
        if key in config.get('key_figures', {}):
            config['key_figures'][key]['status'] = 'inactive'
            config['key_figures'][key]['inactive_reason'] = 'strategic_review_deactivated'
            changes.append(f"停用人物: {config['key_figures'][key].get('zh', key)}")
    
    # Add new policies
    for pol in review.get('policies_to_add', []):
        key = pol.get('key', '')
        if key and key not in config.get('policy_themes', {}):
            config.setdefault('policy_themes', {})[key] = {
                'zh': pol.get('zh', ''),
                'status': 'active',
                'current_situation': pol.get('situation', ''),
                'keywords': pol.get('keywords', []),
                'affected': pol.get('tickers', []),
                'last_verified': datetime.utcnow().strftime('%Y-%m-%d'),
                'added_by': 'strategic_review'
            }
            changes.append(f"新增政策: {pol.get('zh', key)}")
    
    # Update metadata
    today = datetime.utcnow().strftime('%Y-%m-%d')
    next_review = (datetime.utcnow() + timedelta(days=30)).strftime('%Y-%m-%d')
    config['_meta']['last_reviewed'] = today
    config['_meta']['next_review'] = next_review
    
    # Save review results
    config['_meta']['last_review_result'] = {
        'date': today,
        'changes': changes,
        'top3_watch': review.get('top3_watch_next_month', []),
        'blind_spots': review.get('blind_spots', []),
        'summary': review.get('summary_zh', ''),
    }
    
    # Save updated config
    with open(CONFIG_PATH, 'w') as f:
        json.dump(config, f, indent=2, ensure_ascii=False)
    
    return changes, review

def main():
    print(f"{'='*60}")
    print(f"🧠 StockIQ 月度戰略檢討")
    print(f"{'='*60}")
    print(f"Time: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}")
    print()
    
    print("📊 收集現有狀態...")
    config, heat, findings, watchlists = load_current_state()
    print(f"  人物: {len(config.get('key_figures', {}))} 位")
    print(f"  政策: {len(config.get('policy_themes', {}))} 個")
    print(f"  熱度資料: {len(heat)} 天")
    print(f"  發現存檔: {len(findings)} 天")
    print(f"  觀察清單: {len(watchlists)} 個")
    
    print("\n🧠 請求戰略分析（Claude Sonnet）...")
    review = run_strategic_review()
    
    if not review:
        print("❌ 無法取得戰略分析")
        return
    
    print("\n📝 套用建議...")
    result = apply_review(review)
    
    if result:
        changes, review_data = result
        print(f"\n{'='*60}")
        print(f"📋 檢討結果")
        print(f"{'='*60}")
        
        if changes:
            for c in changes:
                print(f"  ✏️ {c}")
        else:
            print("  ✅ 無需調整")
        
        top3 = review_data.get('top3_watch_next_month', [])
        if top3:
            print(f"\n🎯 下月重點關注:")
            for i, item in enumerate(top3, 1):
                print(f"  {i}. {item.get('event', '')} — {item.get('why', '')}")
        
        blind_spots = review_data.get('blind_spots', [])
        if blind_spots:
            print(f"\n⚠️ 盲點提醒:")
            for bs in blind_spots:
                print(f"  • {bs}")
        
        summary = review_data.get('summary_zh', '')
        if summary:
            print(f"\n📝 總結: {summary}")
    
    print(f"\n✅ 設定已更新: {CONFIG_PATH}")

if __name__ == '__main__':
    main()
