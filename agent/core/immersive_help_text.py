"""Shared Help index and article text, including scrollable W.I.N.G. guides."""

import re

from agent.core.immersive_produce_text import SCENARIO_HELP
from agent.core.immersive_shared_terms import SHARED_TERMS
from agent.core.immersive_stage_text import TIPS
from agent.core.immersive_ui_labels import Label, in_region, labels


TOPICS = {
    "ヘルプ": "帮助", "へルプ": "帮助", "ヘルプ一覧": "帮助目录",
    "プロデュース": "育成", "プロデュースの流れ": "育成流程", "シーズンとW.I.N.G.": "赛季与 W.I.N.G.",
    "プロデュースモード": "育成模式", "フェスアイドル誕生": "演出偶像诞生", "ユニット編成": "队伍编成",
    "プロデュースアイテム準備": "准备育成道具", "プロデュースでできること": "育成中可以做的事",
    "プロデュース内のステータス": "育成中的各项属性", "基礎能力": "基础能力",
    "レッスン・お仕事": "课程与工作", "オーディション": "试镜", "レッスン": "课程", "お仕事": "工作",
    "シーズン": "赛季", "アイドルランク": "偶像等级", "メンタル": "精神", "思い出アピール": "回忆表现",
    "ライブスキル": "演出技能", "パッシブスキル": "被动技能", "スキルパネル": "技能面板",
    "アイドル": "偶像", "プロデュースアイドル": "育成偶像", "フェスアイドル": "演出偶像",
    "サポートアイドル": "支援偶像", "トレーニング": "训练", "特訓": "特训", "ノウハウブック": "技能书",
    "フェス": "演出", "グレードフェス": "排位演出", "フェスリハーサル": "演出彩排",
    "マッチライブ": "匹配演出", "MATCHLIVE": "匹配演出", "283ステージ": "283舞台",
    "ステージアイドル": "舞台偶像", "自主練": "自主练习", "フォトカード": "照片卡", "役": "牌型",
    "営業": "营业", "ミッション": "任务", "デイリーミッション": "日常任务", "ウィークリーミッション": "周常任务",
    "ホーム": "首页", "メニュー": "菜单", "イベント": "活动", "ショップ": "商店", "アイテム": "道具",
    "ガシャ": "招募", "プレゼント": "礼物", "プレゼントボックス": "礼物箱", "アルバム": "相册",
    "プロフィール": "个人资料", "オプション": "选项", "その他": "其他", "よくある質問": "常见问题",
    "遊び方": "玩法介绍", "基本操作": "基本操作", "注意事項": "注意事项", "報酬": "奖励",
    "283ステージショー": "283舞台秀", "ステージ効果": "舞台效果", "心得": "心得",
    "大富豪": "大富豪", "アイドルプロフィール": "偶像个人资料", "プロデューサーデスク": "P办公桌",
    "フォトライブラリー": "照片库", "ゾーン": "专注状态",
    'say"Halo"': 'say"Halo"', 'プロデュース(say"Halo")': '育成（say"Halo"）',
}
BODY = {
    **SCENARIO_HELP, **TIPS,
    "プロデュースに持ち込むアイテムを設定できます。": "可以设置育成时携带的道具。",
    "プロデュースアイテムには、持っているだけで効果のあるタイプと、使用することで効果を発揮するタイプの2":
        "育成道具分为2种，一种携带后自动生效，另一种需主动使用。",
    "種類があり、どちらも育成を有利に進められます。": "两种都能为育成提供帮助。",
    "プロデュースモードによって審査員やライバルの強さが変化します。": "评委和对手的强度随育成模式而变化。",
    "『W.I.N.G.』編には3つのプロデュースモードがあり、モードごとに難易度や報酬が増加します":
        "W.I.N.G. 篇有3种育成模式，难度越高，奖励越丰厚。",
    "Exスキルドロップ率": "Ex 技能掉落率", "ノウハウ発現率": "技能出现概率",
    "ビギナー": "新手", "ミドル": "中级", "マスター": "大师", "なし": "无", "あり": "有",
    "オーディションに合格すると、多くのファンを獲得できます": "通过试镜可获得大量粉丝",
    "オーディションに合格": "通过试镜", "TV出演して": "出演电视节目", "多くのファンをGET": "获得大量粉丝",
    "ファンが一定人数に到達すると": "粉丝数达到一定人数后", "アイドルランクアップ": "偶像等级提升",
    "シーズン期間内に目標のアイドルランクに到達できないと": "如果本赛季未达到目标偶像等级，",
    "プロデュースが途中で終了してしまいます": "育成将提前结束",
    "推奨能力値を確認して、参加するオーディションを見極めましょう": "请参考推荐能力值选择要参加的试镜",
    "オーディションに合格できる可能性が低い場合": "通过试镜的可能性较低",
    "オーディションに合格できる可能性が高い場合": "通过试镜的可能性较高",
    "特に「メンタル」が低いとライブ中に途中リタイアしやすくなるので注意しましょう": "精神值过低时容易在演出中途退场，请特别注意。",
    "育てたアイドルの能力値と推奨能力値を確認して、オーディションに参加することができます。": "可对照偶像当前能力值和推荐能力值，决定是否参加试镜。",
    "オーディションに合格すると基礎能力や多くのファンを獲得できます。": "通过试镜可提升基础能力并获得大量粉丝。",
    "また、オーディション前に、オーディションコミュが発生します。": "试镜开始前会触发试镜对话。",
    "アイドルが満足する回答を選択すると、アイドルのテンションが増加します。": "选择让偶像满意的回答可以提升情绪。",
}
ALIASES = {
    "オーティツョン合相": "オーディションに合格", "オーテャィンョン合格": "オーディションに合格",
    "Exスキルドロップ串": "Exスキルドロップ率", "ビギナ一": "ビギナー", "Dミドル": "ミドル",
    "多くのファンをGT": "多くのファンをGET", "アイドルランクアッフ": "アイドルランクアップ",
    "ファンが一定人数に到達ずると": "ファンが一定人数に到達すると",
}


def _topic(word):
    if word in TOPICS:
        return TOPICS[word]
    match = re.fullmatch(r'プロデュース\((W\.I\.N\.G\.|S\.T\.E\.P\.|G\.R\.A\.D\.|LandingPoint|say"Halo")\)', word)
    if match:
        return f"育成（{match[1]}）"
    match = re.fullmatch(r"(.+?)(について|とは[?]?)([0-9]*)", word)
    if match:
        subject = TOPICS.get(match[1]) or SHARED_TERMS.get(match[1])
        if subject:
            return subject + "介绍" + match[3]


def generic_help_labels(readings) -> list[Label]:
    """Localize visible rows only. A Help tile in the menu is not an index."""
    headings, rows, body = [], [], []
    for box, word in readings:
        word = ALIASES.get(word, word).replace("『W.IN.G.』", "『W.I.N.G.』")
        if word.isascii() or box[3] < 12:
            continue
        topic = _topic(word)
        if topic and in_region(box, (28, 5, 916, 118)) and box[0] < 250:
            headings.append(Label(box, topic, "left"))
        elif topic and in_region(box, (250, 97, 1190, 686)):
            rows.append(Label(box, topic, "left"))
        if word in BODY and in_region(box, (30, 104, 1245, 580)):
            x, y, w, h = box
            art = word == "オーディションに合格" and h < 28 and w < 160
            control = "action" if art else "help_line" if w >= 100 and h < 35 else ""
            body.append(Label(box, BODY[word], "left" if x < 100 else "center", control))
        if word == "プロデュ-スアイテム锁" and in_region(box, (375, 120, 550, 165)):
            body.append(Label((403, 134, 117, 15), "准备育成道具", control="help_line"))
    nav = labels(readings, (60, 545, 1215, 698), {
        "閉じる": "关闭", "閉しる": "关闭", "戻る": "返回", "次へ": "下一页", "前へ": "上一页",
        "一覧に戻る": "返回目录", "ヘルプ一覧へ": "返回帮助目录",
    }, control="action")
    index = [h for h in headings if h.text in ("帮助", "帮助目录")]
    if index and not body:
        return index + rows + nav
    if headings and (any(len(line.text) >= 6 for line in body)
                     or (nav and body)):
        return headings + body + nav
    # Inset titles require mode-specific foreground checks.
    articles = [h for h in headings if h.box[0] < 150 and h.text.endswith("介绍")]
    if articles and nav:
        return articles + nav
    return []
