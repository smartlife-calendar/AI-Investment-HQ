#!/usr/bin/env python3
"""
zh-humanizer — 去 AI 味自動修正
Based on @nanbingxyz/zh-humanizer skill rules.
Applies to HTML article content.
"""
import re


# AI 高頻詞替換表
AI_WORDS = {
    '矩陣': '評估表',
    '賦能': '幫助',
    '閉環': '完整流程',
    '抓手': '切入點',
    '底層邏輯': '基本原理',
    '範式': '模式',
    '協同': '配合',
    '沉淀': '累積',
    '勢能': '潛力',
    '生態': '體系',  # only replace when not part of "生態系" etc
}

# 填充短語 — 直接刪除
FILLER_PHRASES = [
    '事實上，',
    '事實上',
    '值得注意的是，',
    '值得注意的是',
    '總體來說，',
    '總體來說',
    '可以看出，',
    '可以看出',
    '不難發現，',
    '不難發現',
    '需要注意的是，',
    '需要注意的是',
]

# 空洞結尾
HOLLOW_ENDINGS = [
    '未來可期',
    '值得期待',
    '拭目以待',
    '讓我們拭目以待',
]

# 意義膨脹詞
INFLATED_WORDS = [
    '標志性',
    '里程碑式',
    '重大意義',
    '深遠影響',
    '劃時代',
    '顛覆性',
]

# 偽深度動詞
PSEUDO_DEPTH = {
    '提升了能力': '改善了',
    '促進了發展': '帶動了',
    '推動了進程': '加速了',
}

# 廣告語氣詞
AD_WORDS = ['卓越', '頂級', '一站式', '全方位', '極致體驗']


def humanize_html(html: str, verbose: bool = False) -> tuple:
    """
    Apply zh-humanizer rules to HTML content.
    Returns (modified_html, changes_list).
    """
    changes = []
    original = html

    # R6: AI 高頻詞
    for word, replacement in AI_WORDS.items():
        if word in html:
            # Don't replace inside HTML tags or class names
            count = html.count(word)
            html = html.replace(word, replacement)
            changes.append(f'R6 AI高頻詞: 「{word}」→「{replacement}」({count}處)')

    # R19: 填充短語
    for phrase in FILLER_PHRASES:
        if phrase in html:
            html = html.replace(phrase, '')
            changes.append(f'R19 填充短語: 「{phrase}」→刪除')

    # R21: 空洞結尾
    for phrase in HOLLOW_ENDINGS:
        if phrase in html:
            html = html.replace(phrase, '')
            changes.append(f'R21 空洞結尾: 「{phrase}」→刪除')

    # R1: 意義膨脹
    for word in INFLATED_WORDS:
        if word in html:
            html = html.replace(word, '')
            changes.append(f'R1 意義膨脹: 「{word}」→刪除')

    # R4: 廣告語氣
    for word in AD_WORDS:
        if word in html:
            changes.append(f'R4 廣告語氣: 「{word}」(需人工替換)')

    # R3: 偽深度動詞
    for phrase, replacement in PSEUDO_DEPTH.items():
        if phrase in html:
            html = html.replace(phrase, replacement)
            changes.append(f'R3 偽深度動詞: 「{phrase}」→「{replacement}」')

    # R11: 破折號統計 (不自動修，只報告)
    dash_count = html.count('——')
    if dash_count > 3:
        changes.append(f'R11 破折號: {dash_count}處 (建議<3)')

    # R12: 加粗統計
    bold_count = len(re.findall(r'<strong>', html))
    text_len = len(re.sub(r'<[^>]+>', '', html))
    bold_ratio = bold_count / max(text_len / 500, 1)  # per 500 chars
    if bold_ratio > 3:
        changes.append(f'R12 加粗: {bold_count}處, 密度{bold_ratio:.1f}/500字 (建議<3)')

    # R15: Emoji 統計 (decorative only)
    decorative_emojis = re.findall(r'[📋💡📊🏁📡📝📦💰🎯🔑💫🌟⭐🚀🎉]', html)
    if len(decorative_emojis) > 3:
        changes.append(f'R15 裝飾性Emoji: {len(decorative_emojis)}個 (建議<3)')

    # R2: 虛假權威
    for phrase in ['專家認為', '業內普遍認為', '有研究表明']:
        if phrase in html:
            changes.append(f'R2 虛假權威: 「{phrase}」(需人工修正: 標明來源或刪除)')

    # R16: 聊天語殘留
    for phrase in ['好問題', '希望這能幫到你', '這是個好問題']:
        if phrase in html:
            html = html.replace(phrase, '')
            changes.append(f'R16 聊天語: 「{phrase}」→刪除')

    # R18: 過度討好
    for phrase in ['你說得太對了', '非常棒的問題', '這個觀點很有洞見']:
        if phrase in html:
            html = html.replace(phrase, '')
            changes.append(f'R18 討好語: 「{phrase}」→刪除')

    return html, changes


def humanize_file(filepath: str, dry_run: bool = False) -> list:
    """Humanize an HTML file in-place. Returns list of changes."""
    with open(filepath) as f:
        html = f.read()

    new_html, changes = humanize_html(html)

    if changes and not dry_run:
        with open(filepath, 'w') as f:
            f.write(new_html)

    return changes


if __name__ == '__main__':
    import sys
    if len(sys.argv) < 2:
        print('Usage: python3 zh_humanizer.py <file.html> [--dry-run]')
        sys.exit(1)

    filepath = sys.argv[1]
    dry_run = '--dry-run' in sys.argv

    changes = humanize_file(filepath, dry_run=dry_run)
    if changes:
        print(f'{"[DRY RUN] " if dry_run else ""}zh-humanizer: {len(changes)} 項修正')
        for c in changes:
            print(f'  {c}')
    else:
        print('zh-humanizer: 無 AI 痕跡 ✅')
