#!/usr/bin/env python3
"""
Narrative Manager — manage ongoing market narratives as markdown files.
Narratives track market storylines over time (e.g., "AI CapEx supercycle", "Taiwan risk premium").
"""
import json
import os
import re
from datetime import datetime

ACTIVE_DIR = '/data/workspace/narratives/active'
RESOLVED_DIR = '/data/workspace/narratives/resolved'
NEWSROOM_REPORT = '/data/workspace/data/newsroom_report.json'

# Narrative templates: keyword match → narrative slug/title
NARRATIVE_PATTERNS = [
    (['NVDA', 'GPU', 'AI加速器', 'Blackwell', 'AI晶片'],
     'ai-gpu-supercycle', '🚀 AI GPU超週期敘事'),
    (['TSMC', '台積電', '台灣', 'taiwan', '2330.TW'],
     'tsmc-bellwether', '🇹🇼 台積電全球晶圓代工領頭羊'),
    (['export controls', '出口管制', 'sanctions', '制裁', 'China ban'],
     'us-china-tech-decoupling', '🔒 美中科技脫鉤'),
    (['tariff', '關稅', 'trade war', '貿易戰'],
     'tariff-trade-war', '⚖️ 關稅貿易戰'),
    (['VIX', '恐慌', 'term_structure_inverted', '波動率'],
     'volatility-regime', '😱 波動率政權轉換'),
    (['CEG', 'VST', 'nuclear', '核電', 'data center power'],
     'ai-power-demand', '⚡ AI電力需求爆發'),
    (['DELL', 'SMCI', 'CapEx', '伺服器', 'server build'],
     'ai-capex-cycle', '🏗️ AI CapEx建設週期'),
    (['Fed', '聯準會', 'rate cut', 'FOMC', 'interest rate'],
     'fed-pivot', '🏦 聯準會政策轉向'),
    (['外資', 'foreign selling', '法人賣超', 'twd_pct'],
     'taiwan-foreign-outflow', '💸 台股外資流出'),
    (['upstream_strong_downstream_weak', '台積電大跌', 'supply chain divergence'],
     'supply-chain-shift', '🏭 供應鏈結構轉移'),
]


def slugify(text):
    return re.sub(r'[^\w-]', '', text.lower().replace(' ', '-'))


def load_narrative(path):
    """Load a narrative markdown file, return dict with metadata."""
    try:
        with open(path, 'r') as f:
            content = f.read()
        # Extract metadata from frontmatter
        meta = {}
        fm_match = re.search(r'^---\n(.*?)\n---', content, re.DOTALL)
        if fm_match:
            for line in fm_match.group(1).split('\n'):
                if ':' in line:
                    k, v = line.split(':', 1)
                    meta[k.strip()] = v.strip()
        meta['_content'] = content
        meta['_path'] = path
        return meta
    except Exception:
        return None


def save_narrative(path, slug, title, timeline_entries, status='active', first_seen=None, last_updated=None):
    """Save a narrative as a markdown file with frontmatter."""
    now = datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ')
    first_seen = first_seen or now
    last_updated = last_updated or now

    timeline_md = '\n'.join(
        f'- **{e["date"]}** [{e["reporter"]}] {e["finding"]}'
        for e in timeline_entries[-30:]  # keep last 30 entries
    )

    content = f"""---
slug: {slug}
title: {title}
status: {status}
first_seen: {first_seen}
last_updated: {last_updated}
entry_count: {len(timeline_entries)}
---

# {title}

> 狀態: {'🟢 活躍' if status == 'active' else '✅ 已解決'} | 首次發現: {first_seen[:10]} | 最後更新: {last_updated[:10]}

## 時間軸

{timeline_md if timeline_md else '（尚無記錄）'}

## 分析說明

此敘事由 StockIQ 自動追蹤。當相關發現連續出現時，敘事強度升高；
若連續5日無新發現，敘事自動標記為已解決並移至 resolved/。

---
*由 narrative_manager.py 自動生成*
"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(content)


def run_narrative_manager():
    """Main function: update narratives from latest newsroom findings."""
    print(f'📖 敘事管理器啟動 — {datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")}')

    os.makedirs(ACTIVE_DIR, exist_ok=True)
    os.makedirs(RESOLVED_DIR, exist_ok=True)

    # Load newsroom report
    if not os.path.exists(NEWSROOM_REPORT):
        print(f'  ⚠️ 找不到 {NEWSROOM_REPORT}，請先執行 newsroom.py')
        return

    with open(NEWSROOM_REPORT, 'r') as f:
        report = json.load(f)

    findings = report.get('findings', [])
    today = datetime.utcnow().strftime('%Y-%m-%d')
    now = datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ')

    # Match findings to narrative patterns
    narrative_hits = {}  # slug -> [(finding, pattern)]
    for finding in findings:
        text = (finding.get('title', '') + ' ' + finding.get('detail', '') +
                ' ' + json.dumps(finding.get('data', {}))).lower()
        for keywords, slug, title in NARRATIVE_PATTERNS:
            if any(kw.lower() in text for kw in keywords):
                if slug not in narrative_hits:
                    narrative_hits[slug] = {'title': title, 'findings': []}
                narrative_hits[slug]['findings'].append(finding)

    print(f'  📊 本次發現觸發敘事: {len(narrative_hits)} 個')

    # Update active narratives
    updated = []
    created = []
    for slug, info in narrative_hits.items():
        active_path = os.path.join(ACTIVE_DIR, f'{slug}.md')
        resolved_path = os.path.join(RESOLVED_DIR, f'{slug}.md')

        # Load existing or start fresh
        existing = load_narrative(active_path) or load_narrative(resolved_path)
        if existing:
            # Parse existing timeline
            content = existing.get('_content', '')
            timeline_lines = re.findall(r'- \*\*(.+?)\*\* \[(.+?)\] (.+)', content)
            timeline = [{'date': d, 'reporter': r, 'finding': f}
                        for d, r, f in timeline_lines]
            first_seen = existing.get('first_seen', now)
            # If was resolved, reactivate
            if os.path.exists(resolved_path) and not os.path.exists(active_path):
                print(f'  🔄 重新激活敘事: {info["title"]}')
        else:
            timeline = []
            first_seen = now
            created.append(slug)
            print(f'  🆕 新敘事: {info["title"]}')

        # Add new entries from findings
        for f in info['findings'][:5]:  # max 5 entries per run per narrative
            entry_text = f.get('title', '')[:100]
            timeline.append({
                'date': today,
                'reporter': f.get('reporter', 'unknown'),
                'finding': entry_text,
            })

        save_narrative(
            active_path, slug, info['title'], timeline,
            status='active', first_seen=first_seen, last_updated=now
        )
        updated.append(slug)

        # Clean up resolved if it was reactivated
        if os.path.exists(resolved_path):
            os.remove(resolved_path)

    # Check for narratives to resolve (no new findings for 5+ days)
    # We approximate by checking if the narrative wasn't in this run's hits
    resolved_count = 0
    if os.path.exists(ACTIVE_DIR):
        for fname in os.listdir(ACTIVE_DIR):
            if not fname.endswith('.md'):
                continue
            slug = fname.replace('.md', '')
            if slug not in narrative_hits:
                path = os.path.join(ACTIVE_DIR, fname)
                meta = load_narrative(path)
                if meta:
                    last_updated = meta.get('last_updated', now)
                    # If last updated more than 5 days ago, resolve
                    try:
                        lu = datetime.strptime(last_updated[:10], '%Y-%m-%d')
                        days_ago = (datetime.utcnow() - lu).days
                        if days_ago >= 5:
                            resolved_path = os.path.join(RESOLVED_DIR, fname)
                            content = meta.get('_content', '')
                            content = content.replace('status: active', 'status: resolved')
                            content = content.replace('🟢 活躍', '✅ 已解決')
                            with open(resolved_path, 'w') as f:
                                f.write(content)
                            os.remove(path)
                            resolved_count += 1
                            print(f'  ✅ 解決敘事: {slug} (超過5日無新發現)')
                    except Exception:
                        pass

    # Summary
    print(f'\n  📖 敘事管理摘要:')
    print(f'  新建: {len(created)} | 更新: {len(updated)} | 解決: {resolved_count}')
    active_narratives = [f for f in os.listdir(ACTIVE_DIR) if f.endswith('.md')] if os.path.exists(ACTIVE_DIR) else []
    print(f'  活躍敘事: {len(active_narratives)} 個')
    for f in sorted(active_narratives):
        print(f'    • {f.replace(".md", "")}')


if __name__ == '__main__':
    run_narrative_manager()
