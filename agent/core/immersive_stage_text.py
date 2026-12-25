"""283 Stage A.X.E.8 screens. Only use fixed captions after layout recognition."""

import re

from agent.core.immersive_dictionary import ALL_IDOL_NAMES
from agent.core.immersive_stage_effects import HANDS, achievement_name, stage_rule_text
from agent.core.immersive_stage_show_text import labelled_stage_show_scene
from agent.core.immersive_ui_labels import Label, in_region, joined_label, labels


TITLE = (42, 7, 450, 70)
SCREEN = (8, 2, 1276, 712)
TIPS = {
    "ゾーンを使用して、レッスンやステージを成功に導きましょう~": "利用专注状态，让课程和舞台演出顺利达标吧！",
    "ゾーンはプロデュース中に1度だけ使用できます": "每次育成只能使用一次专注状态",
    "メンタルが下がる代わりに、": "消耗精神值，", "パフォーマンスptが大きく上昇!": "大幅提高表现分！",
    "ここぞという場面での大きなアピールに活用しましょう!": "在关键时刻使用，一举拿下高分！",
    "タップ": "点击", "確定する": "确定", "成功目標をめざしましょう!": "努力达到目标分数吧！",
    "累計パフォーマンスptが成功目標を超えれば": "累计表现分达到目标，",
    "レッスンはクリアとなります": "课程就通过了", "レッスン成功": "课程成功",
    "毎ターン「指導」でメンタルが減っていきます": "每回合的指导都会消耗精神值",
    "メンタルが0になると育成が終了してしまいます": "精神值降到0时，育成结束",
    "自主練でアイドルの心得を習得しましょう♪": "通过自主练习习得偶像心得吧！",
    "心得を習得すると、特別な効果でアイドルのレッスンやステージを有利に進めることができます":
        "习得心得后，可借助特殊效果让偶像在课程和舞台上表现得更好",
    "テクニックやセンスを加えるなど心得には様々な種類があります": "心得有多种效果，例如提高技巧或感性",
    "ステージに失敗した時は......": "舞台演出失败时……",
    "成功目標に達せず、ステージが失敗するとそこで育成が終了してしまいます": "未达目标分数时，演出失败，育成随之结束",
    "得意ジャンルのタイミングをはかってみましょう": "把握擅长属性出现的时机",
    "ステージでは基礎能力のボーナスが加わるので、": "舞台上有基础能力加成，",
    "得意ジャンルの時を狙いましょう": "请在擅长的属性回合出牌",
    "心得やサポートアイドルの": "善用心得和支援偶像的", "ステージスキルを利用しましょう": "舞台技能",
    "スキル発動!": "发动技能！", "ステージを成功させましょよ": "让舞台演出成功吧！",
    "ステージを成功させましょう♪": "让舞台演出成功吧！",
    "各シ盛ズンの最後にはステージが開催されます": "每季末都有舞台演出",
    "各シーズンの最後にはステージが開催されます": "每季末都有舞台演出",
    "そのシーズンでの育成の成果を発揮しましょう": "展现本季的育成成果吧！",
    "そのシーズンでの育成の成果を発揮しましょう!": "展现本季的育成成果吧！",
    "ステージはレッスンと違う部分がありますよ〜": "舞台演出和课程有些不同哦～",
    "ステージではパフォーマンスptの獲得に": "舞台演出的表现分", "基礎能力のボーナスが加わります": "会获得基础能力加成",
    "加わる基礎能力は毎ターンの有効ジャンルで": "每回合的有效属性决定", "切り替わっていきます": "哪项基础能力提供加成",
    "ステージはレッスンと異なりメンタルは減少しません。※ステージ効果やスキル効果などで減る場合はあります":
        "舞台演出本身不消耗精神值，但舞台效果和技能等仍可能使精神值减少。",
    "Vocalのターンでは": "歌唱回合中", "Vocalの基礎能力ボーナス": "歌唱基础能力", "が加わります": "提供加成",
    "テクニック": "技巧", "センス": "感性", "ツーペア": "两对",
    "目標には成功目標と大成功目標の2段階の目標があります": "目标分为成功和大成功两档",
    "ステージを成功させるためには成功目標に達する必要があります": "达到成功目标即可通过舞台",
    "達成できなかった場合、育成終了となります": "未达目标时育成结束",
    "ステージ効果は経験を使用して変更できます!": "消耗经验可更换舞台效果！",
    "アイドルのパフォーマンスに影響します!": "会影响偶像的表现！",
    "ステージごとに様々なステージ効果が発生します": "不同舞台有不同的舞台效果",
    "ステージ効果": "舞台效果", "ステージ効果変更": "更换舞台效果",
}


_ACH_CONDITION_PILLS = {"獲得条件", "得条件", "猫得条件", "预得条件", "得染件", "猫湿名件"}
_ACH_BADGE_TYPOS = {
    "スーバーアイドル": "スーパーアイドル", "トッブアイドル": "トップアイドル",
    "クアドラフル・ロッ": "クアドラプル・ロック", "ひと色の音腊": "ひと色の音階",
    "駆け出レアイドル": "駆け出しアイドル", "健原体": "健康体",
    "ワンカラー・セッシ": "ワンカラー・セッション",
    "満員のコール&レス": "満員のコール&レスポンス", "漂ラのコール&レス": "満員のコール&レスポンス",
    "満のコール&レス": "満員のコール&レスポンス", "满のコール&レス": "満員のコール&レスポンス",
    "ボラツコール&レス": "満員のコール&レスポンス", "満身創痍": "満身創痍",
}
_ACH_IDOL_FIRST = {
    "真乃": "真乃", "灯織": "灯织", "めぐる": "巡",
    "恋鐘": "恋钟", "摩美々": "摩美美", "咲耶": "咲耶", "結華": "结华", "霧子": "雾子",
    "果穂": "果穗", "智代子": "智代子", "樹里": "树里", "凛世": "凛世", "夏葉": "夏叶",
    "甘奈": "甘奈", "甜花": "甜花", "千雪": "千雪",
    "あさひ": "朝日", "冬優子": "冬优子", "愛依": "爱依",
    "透": "透", "円香": "圆香", "小糸": "小糸", "雛菜": "雏菜",
    "にちか": "日花", "美琴": "美琴",
    "ルカ": "路加", "羽那": "羽那", "はるき": "春树",
    "はづき": "叶月",
}


def _clean_ach_cond(text):
    for wrong, right in (
        ("自練で", "自主練で"), ("つ回", "2回"), ("向以上", "回以上"), ("O以上", "0以上"),
        ("フラッシノュ", "フラッシュ"), ("フラッシシュ", "フラッシュ"), ("ス上レー", "ストレー"),
        ("ステジ", "ステージ"),
        ("3ステージの", "283ステージの"), ("83ステージの", "283ステージの"), ("2283ステージの", "283ステージの"),
        ("83ス", "283ス"), ("ク以ステージスキ", "クティブステージスキ"), ("は動の", "羽那の"),
        ("ダメーシ", "ダメージ"), ("1ース中に", "ース中に"), ("プロデュニスを", "プロデュースを"),
        ("プ足ごた", "確定した"), ("曰土棵C", "自主練で"), ("首得したに凹数かつ", "習得した回数が"),
        ("ソスpt", "ンスpt"), ("パフォマ", "パフォーマ"), ("ーマンス", "ーマンス"),
        ("持までに", "終了時までに"), ("了時までに", "終了時までに"),
        ("フラッシュの成立数が5回以上", "フラッシュの成立数が5回以上"),
        ("ステージ1回での獲得パフォーマ", "ステージ1回での獲得パフォーマ"),
    ):
        text = text.replace(wrong, right)
    text = re.sub(r"(?<!フ)ァイブカード", "ファイブカード", text)
    text = re.sub(r"フラッシ(?!ュ)", "フラッシュ", text)
    text = text.replace("終了終了", "終了").replace("2283", "283").replace("283283", "283")
    text = re.sub(r"(\d)00,\s*000", r"\100,000", text)
    text = text.replace("～", "~").replace("−", "-").replace(" ", "")
    return text


def _translate_ach_cond(raw):
    text = _clean_ach_cond(raw)
    if m := re.search(r"([ァ-ヶー・]+)の成立数が(\d+)(?:回以上|以上)?", text):
        hand_raw = m[1]
        if hand_raw == "ストレートフラッシュ" or hand_raw.endswith("トフラッシュ"):
            hand_raw = "ストレートフラッシュ"
        elif hand_raw.endswith("シュファイブ"):
            hand_raw = "フラッシュファイブ"
        elif hand_raw.endswith("ッシュハウス"):
            hand_raw = "フラッシュハウス"
        if hand := HANDS.get(hand_raw):
            return f"{hand}达成{m[2]}次以上"
    if m := re.search(r"確定した回数が(\d+)(?:~(\d+)|回?(以上|以下))?", text):
        if m[2]:
            return f"通关前确定次数为{m[1]}~{m[2]}次"
        return f"通关前确定次数{m[1]}次{m[3] or '以下'}"
    if "獲得した経験が" in text:
        for prefix, zh in (
            ("4,50", "4,500以上"), ("4,00", "4,000~4,499"), ("3,50", "3,500~3,999"),
            ("3,00", "3,000~3,499"), ("2,60", "2,600~2,999"), ("0~2,", "0~2,599"),
        ):
            if prefix in text:
                return f"育成结束累计经验{zh}"
    if "自主練で心得を習得した回数が" in text:
        if "21" in text:
            return "自主练习习得心得21次以上"
        if "11" in text:
            return "自主练习习得心得11~20次"
        if "5未満" in text or text.endswith("5"):
            return "自主练习习得心得不足5次" if "未満" in text else "自主练习习得心得5~10次"
    if "パフォーマンスpt" in text or "ンスpt" in text:
        kind = "单场舞台" if "ステージ" in text else "单节课程"
        if m := re.search(r"(\d[\d,]*)[~～](\d[\d,]*)", text):
            hi = "99,999" if m[1] == "50,000" and m[2] == "9,999" else m[2]
            return f"{kind}表现分{m[1]}~{hi}"
        if m := re.search(r"(\d[\d,]*)以上", text):
            return f"{kind}表现分{m[1]}以上"
    if "メンタルダメージ" in text or "ダメージ" in text:
        if m := re.search(r"(\d+)[~～](\d+)", text):
            return f"育成累计受到精神伤害{m[1]}~{m[2]}"
        if m := re.search(r"(\d+)(以上|未満)", text):
            return f"育成累计受到精神伤害{m[1]}以上" if m[2] == "以上" else f"育成累计受到精神伤害不足{m[1]}"
    if m := re.search(r"(.+?)のアクティブステージスキ", text):
        idol_raw = m[1]
        if idol := _ACH_IDOL_FIRST.get(idol_raw):
            return f"{idol}主动舞台技能发动2次以上"
    if "発動回数が2回以上" in text:
        return "主动舞台技能发动2次以上"
    return None


def _achievement_cells(readings):
    from agent.core.immersive_fallback import _split_translation_n

    out = []
    for x0, x1 in ((340, 665), (880, 1205)):
        items = sorted(
            ((b, t) for b, t in readings if in_region(b, (x0, 210, x1, 695)) and t not in _ACH_CONDITION_PILLS
             and len(t) >= 1 and not re.fullmatch(r"[・,.;:!?]+", t)),
            key=lambda item: (item[0][1], item[0][0]),
        )
        if not items:
            continue
        clusters = [[items[0]]]
        for item in items[1:]:
            prev_bottom = max(b[1] + b[3] for b, _ in clusters[-1])
            cell_top = clusters[-1][0][0][1]
            if item[0][1] - prev_bottom > 22 or item[0][1] - cell_top > 56:
                clusters.append([item])
            else:
                clusters[-1].append(item)
        for cell in clusters:
            ordered = sorted(cell, key=lambda item: (round(item[0][1] / 14), item[0][0]))
            combined = "".join(t for _, t in ordered)
            target = _translate_ach_cond(combined)
            if not target:
                continue
            # Group boxes on the same visual row so wrapped 2-line cells split cleanly.
            row_groups = [[ordered[0][0]]]
            for b, _ in ordered[1:]:
                if abs(b[1] - row_groups[-1][0][1]) <= 10:
                    row_groups[-1].append(b)
                else:
                    row_groups.append([b])
            if len(row_groups) == 1:
                out.append(joined_label(row_groups[0], target, control="help_line"))
            elif len(row_groups) in (2, 3):
                line_boxes = [
                    (min(b[0] for b in g), min(b[1] for b in g),
                     max(b[0] + b[2] for b in g) - min(b[0] for b in g),
                     max(b[1] + b[3] for b in g) - min(b[1] for b in g))
                    for g in row_groups
                ]
                parts = _split_translation_n(target, [b[2] for b in line_boxes])
                if parts and all(parts):
                    for lb, part in zip(line_boxes, parts):
                        out.append(Label(lb, part, "left", "help_line"))
                else:
                    out.append(joined_label([b for b, _ in ordered], target, control="help_line"))
            else:
                out.append(joined_label([b for b, _ in ordered], target, control="help_line"))
    return out


def _achievements(readings):
    title = labels(readings, (380, 50, 740, 130), {"実績獲得状況": "成就获取情况"}, control="action")
    if not title:
        return "", []
    toggle = labels(readings, (740, 145, 960, 210), {"所持のみ表示": "仅显示已获得"}, control="action")
    pills = [Label(b, "获得条件", control="pill") for b, t in readings
             if t in _ACH_CONDITION_PILLS and (in_region(b, (280, 210, 362, 690)) or in_region(b, (820, 210, 902, 690)))]
    if not (toggle or len(pills) >= 2):
        return "", []
    out = list(title) + toggle + pills
    out += labels(readings, (420, 590, 860, 705), {"閉じる": "关闭"}, control="action")
    for b, t in readings:
        if in_region(b, (280, 210, 665, 690)) or in_region(b, (820, 210, 1205, 690)):
            if zh := achievement_name(t):
                out.append(Label(b, zh, "left", "item_title"))
        if in_region(b, (165, 210, 285, 690)) or in_region(b, (705, 210, 825, 690)):
            norm = _ACH_BADGE_TYPOS.get(t, t)
            if zh := achievement_name(norm):
                out.append(Label(b, zh, control="pill"))
    out += _achievement_cells(readings)
    return "stage283_achievements", out


def _hands_dialog(readings):
    title = labels(readings, (500, 35, 780, 110), {"役一覧": "牌型一览"}, control="action")
    close = labels(readings, (404, 559, 872, 660), {"閉じる": "关闭"}, control="action")
    if not (title and close):
        return "", []
    body = labels(readings, (150, 90, 1150, 640), {**HANDS, "テクニック": "技巧", "センス": "感性"}, control="item_title")
    return "stage283_hands", title + body + close


def _insights_list(readings):
    title = labels(readings, TITLE, {"心得一覧": "心得一览"}, "left", "action")
    if not title:
        return "", []
    out = list(title)
    out += labels(readings, (40, 80, 1240, 700), {"特殊": "特殊"}, control="pill")
    return "stage283_insights_list", out


def _bg_custom(readings):
    title = labels(readings, TITLE, {"背景カスタム": "自定义背景"}, "left", "action")
    sel = labels(readings, (30, 105, 310, 175), {"選択中の背景設定": "当前背景设置"}, "left", "action")
    if not (title or sel):
        return "", []
    out = list(title) + sel
    out += labels(readings, (30, 130, 1240, 690), {
        "初期設定の背景": "默认背景", "初期設定": "默认设置", "設定中": "使用中",
        "レッスン背景": "课程背景", "ステージ背景": "舞台背景",
    }, control="action")
    for b, t in readings:
        if in_region(b, (30, 130, 1240, 690)) and (m := re.fullmatch(r"背景「(.+?)\(([^()]+)\)」", t)):
            if idol := ALL_IDOL_NAMES.get(m[1]):
                out.append(Label(b, f"背景「{idol}（{m[2]}）」", "left", "item_title"))
    return "stage283_bg_custom", out


def _dialog(readings):
    for finder in (_hands_dialog, _achievements, _insights_list, _bg_custom):
        scene, found = finder(readings)
        if scene:
            return scene, found
    library = labels(readings, (64, 581, 237, 682), {"アルファベット": "字母牌", "ナンバー": "数字牌"}, control="item_title")
    counts = labels(readings, (1120, 77, 1250, 133), {"各枚数": "各牌数"}, control="item_title")
    if len(library) == 1 and counts:
        # OCR may split アルファベット at its small ァ; join the pieces on that tab.
        parts = [(b, t) for b, t in readings if in_region(b, (64, 581, 237, 625)) and t in ("アル", "ファベット", "アルフ", "アベット")]
        if len(parts) == 2 and "".join(t for _, t in sorted(parts)) in ("アルファベット", "アルフアベット"):
            library.append(joined_label([b for b, _ in parts], "字母牌", control="item_title"))
    if len(library) == 2 and counts:
        for box, text in readings:
            if in_region(box, (57, 154, 135, 576)) and (m := re.fullmatch(r"(\d+)枚", text)):
                library.append(Label(box, m[1] + "张", control="item_title"))
        return "stage283_library", library + counts + labels(readings, (558, 580, 743, 683), {"閉じる": "关闭"}, control="action")
    detail = labels(readings, (467, 167, 820, 248), {"心得詳細": "心得详情"}, control="action")
    close = labels(readings, (524, 440, 774, 526), {"閉じる": "关闭"}, control="action")
    if detail and close:
        return "stage283_insight", detail + close
    guide = labels(readings, (314, 94, 1123, 169), TIPS, control="action")
    buttons = labels(readings, (404, 559, 872, 644), {"次へ": "下一页", "閉じる": "关闭", "戻る": "返回"}, control="action")
    if guide and buttons:
        body = labels(readings, (80, 192, 1201, 549), TIPS, control="action")
        if any(in_region(b, (780, 360, 1132, 392)) and t.replace("すベて", "すべて").startswith("すべてのアルファベットカードが裏向きで配られ")
               for b, t in readings):
            body += [Label((789, 370, 341, 21), "所有字母牌均背面朝上发放", "left", "stage_rule"),
                     Label((790, 392, 20, 19), "", control="stage_rule")]
        return "stage283_help", guide + buttons + body
    remove = labels(readings, (381, 155, 921, 239), {
        "フォトカード削除確認": "确认移除照片卡", "フォトカード追加確認": "确认添加照片卡",
    }, control="action")
    actions = labels(readings, (427, 444, 871, 539), {"キャンセル": "取消", "OK": "确定"}, control="action")
    if remove and len(actions) == 2:
        text = labels(readings, (338, 253, 955, 437), {
            "フォトライブラリーからフォトカードを削除できます": "可从照片库中移除照片卡",
            "フォトカードを削除しますか?": "要移除照片卡吗？", "フォトカードを追加しますか?": "要添加照片卡吗？",
            "フォトカード削除を実行すると、他の予定は実行できません": "移除照片卡后，无法执行其他日程",
            "フォトカード追加を実行すると、他の予定は実行できません": "添加照片卡后，无法执行其他日程",
        })
        return "stage283_photo_confirm", remove + text + actions
    return "", []


def _setup(readings):
    title = labels(readings, TITLE, {
        "283ステージ": "283舞台", "ステージ選択": "选择舞台", "ユニット編成": "队伍编成",
        "ステージアイドルー覧": "舞台偶像一览", "ステージアイドル一覧": "舞台偶像一览", "ユニット詳細": "队伍详情",
    }, "left", "action")
    if not title:
        return "", []
    if title[0].text == "283舞台":
        fields = labels(readings, SCREEN, {
            "ステージアイドルを育成します!": "培养舞台偶像！", "背景カスタム": "自定义背景",
            "獲得実績一覧": "已获成就", "モノローグ": "独白",
            "ステージアイドルと共に": "与舞台偶像一起", "283ステージショーのランキング上位を目指そう!": "冲击283舞台秀排行榜前列！",
        }, control="action")
        if len(fields) >= 2:
            captions = {"培养舞台偶像！": (206, 449, 284, 36),
                        "与舞台偶像一起": (811, 435, 222, 26),
                        "冲击283舞台秀排行榜前列！": (702, 461, 440, 32)}
            fields = [Label(captions[f.text], f.text, control="stage_caption")
                      if f.text in captions else f for f in fields]
            if any(in_region(box, (99, 260, 427, 381)) and word in ("ププュース", "プロデュース")
                   for box, word in readings):
                fields.append(Label((111, 270, 311, 107), "育成", control="stage_logo"))
            if labels(readings, (1110, 611, 1231, 699), {"役": "牌型"}):
                fields.append(Label((1137, 640, 66, 34), "牌型", control="action"))
            fields += labels(readings, (129, 614, 293, 699), {
                "ステージ": "舞台", "アイドルー覧": "偶像一览", "アイドル一覧": "偶像一览",
            }, control="item_title")
            return "stage283_lobby", title + fields
    if title[0].text == "舞台偶像一览":
        fields = labels(readings, (278, 7, 1274, 639), {
            "一括保護": "批量保护", "一括移籍": "批量转籍", "グループ設定": "分组设置", "実績": "成就", "心得数": "心得数",
            "絞り込み": "筛选", "デフォルト": "默认", "降順": "降序", "昇順": "升序",
        }, control="action")
        side = labels(readings, (18, 78, 194, 636), {"すべて": "全部", **{f"グループ{i}": f"分组{i}" for i in range(1, 11)}}, control="action")
        if fields and side:
            return "stage283_idols", title + fields + side
    steps = labels(readings, (432, 9, 845, 64), {"ステージ選択": "选择舞台", "ユニット編成": "队伍编成"}, control="action")
    if title[0].text == "选择舞台" and len(steps) == 2:
        text = labels(readings, (301, 472, 1022, 591), {
            "アイドルをプロデュースし、": "作为制作人，", "自分だけのステージアイドルを育成!": "培养专属于你的舞台偶像！",
            "フォトカードと心得を組み合わせ、最高の輝きを引き出そう!": "搭配照片卡与心得，让偶像绽放最耀眼的光芒！",
        }, "left", "action")
        buttons = labels(readings, (128, 613, 1250, 704), {
            "ミッション": "任务", "イベント": "活动", "ショップ": "商店", "役": "牌型", "次へ": "下一步",
        }, control="item_title")
        return "stage283_select", title + steps + text + buttons
    if (title[0].text == "队伍编成" and len(steps) == 2) or (
        title[0].text == "队伍详情" and labels(readings, (511, 90, 778, 173), {"心得": "心得"})
    ):
        fields = labels(readings, (15, 76, 1269, 706), {
            "情報切替": "切换信息", "別ユニットからコピー": "从其他队伍复制", "おまかせ編成": "自动编成",
            "予定選択時の選択確認": "选择日程时确认", "コミュのスキップ": "跳过剧情", "決定": "确定",
            "補正値": "修正值", "補正值": "修正值", "デザイン変更": "更换设计", "衣装変更": "更换服装",
            "メンタル": "精神", "変更": "更换", "フォト": "照片", "ライブラリー": "库",
            "ステラ": "Stella", "ルーナ": "Luna", "ソール": "Sol", "ノヴァ": "Nova",
            **{f"ユニット{i}": f"队伍{i}" for i in range(1, 11)},
        }, control="item_title")
        # The 2-line start button: プロデュース (label above) and 開始 would overlap as separate captions.
        start = [b for b, t in readings if t == "プロデュース" and in_region(b, (640, 470, 860, 540))]
        word = [b for b, t in readings if t == "開始" and in_region(b, (690, 500, 810, 560))]
        if start and word:
            fields = [f for f in fields if f.box != start[0]]
            fields.append(joined_label([start[0], word[0]], "开始育成", control="action"))
        fields += labels(readings, (830, 6, 1258, 71), {
            "情報切替": "切换信息", "リーダーステージスキルは最大レベルの状態を": "队长舞台技能按满级",
            "リーダーステージスキルは最大レベルの状憩を": "队长舞台技能按满级", "表示しています": "显示",
        }, "left", "item_title")
        return "stage283_team" if steps else "stage283_team_detail", title + steps + fields
    return "", []


def _board_effect(readings):
    """The week board's ステージ効果 box: one sentence that may wrap onto a second line."""
    rows = sorted(((b, t) for b, t in readings if in_region(b, (330, 420, 830, 500)) and len(t) >= 2
                   and not re.fullmatch(r"[+×x0-9,.]+", t)), key=lambda r: r[0][1])
    if not rows or len(rows) > 3:
        return []
    target = stage_rule_text("".join(t for _, t in rows))
    if not target:
        return []
    if len(rows) == 1:
        box = rows[0][0]
        return [Label(box, target, "left", "" if box[2] > 365 or len(rows[0][1]) > 13 else "action")]
    from agent.core.immersive_fallback import _split_translation_n  # immersive_fallback imports this module

    parts = _split_translation_n(target, [b[2] for b, _ in rows])
    if not parts or not all(parts):
        return [joined_label([b for b, _ in rows], target, control="")]
    return [Label(box, part, "left", "help_line") for (box, _), part in zip(rows, parts)]


_BATTLE_MODE = (16, 0, 165, 39)
_BATTLE_METRICS = (946, 461, 1253, 509)
_HAND_WORDS = {"確定する", "変更する", "手札数", "ポジション", "数字", "目標まであと"}


def _battle_labels(readings, mode, metrics):
    hand = labels(readings, (14, 592, 939, 709), {
        "数字": "点数", "ポジション": "位置", "使用済み": "已使用", "確定する": "确定", "変更する": "换牌", "残": "剩",
    }, control="action")
    if any(t == "スライドで順番を変更" and in_region(b, (460, 116, 786, 169)) for b, t in readings):
        hand.append(Label((489, 131, 188, 25), "拖动调整顺序", control="stage_drag"))
    # The same two counters move left for the three-column Stage layout.
    metrics = [Label((m.box[0] + m.box[2] // 2 - 34, 478, 68, 24), m.text,
                     control="stage_metric") for m in metrics]
    hand += labels(readings, (934, 88, 1278, 469), {
        "目標まであと": "距目标还差", "未使用": "未使用", "累計": "累计", "倍速OFF": "原速", "P詳細": "P详情",
    }, control="item_title")
    return mode + hand + metrics


def battle_underlay(readings):
    """Labels for a battle screen seen through a dimming dialog: the mode caption plus any hand words."""
    mode = labels(readings, _BATTLE_MODE, {"レッスン": "课程", "ステージ": "舞台"}, control="action")
    metrics = labels(readings, _BATTLE_METRICS, {"テクニック": "技巧", "センス": "感性"}, control="item_title")
    if mode and (len(metrics) == 2 or len({t for _, t in readings} & _HAND_WORDS) >= 3):
        return _battle_labels(readings, mode, metrics)
    return []


def _game(readings):
    mode = labels(readings, _BATTLE_MODE, {"レッスン": "课程", "ステージ": "舞台"}, control="action")
    metrics = labels(readings, _BATTLE_METRICS, {"テクニック": "技巧", "センス": "感性"}, control="item_title")
    if mode and len(metrics) == 2:
        return "stage283_hand", _battle_labels(readings, mode, metrics)
    achievements = labels(readings, (985, 46, 1266, 583), {
        "実績": "成就", "新人アイドル": "新人偶像", "満身創痍": "遍体鳞伤",
        "勉強熱心": "勤学好问", "駆け上がる音階": "飞升的音阶",
    }, "left", "action")
    debut = labels(readings, (1046, 611, 1272, 708), {"ステージアイドル": "舞台偶像", "誕生": "诞生"}, control="action")
    if achievements and len(debut) == 2:
        return "stage283_debut", achievements + debut
    birth = labels(readings, TITLE, {"ステージアイドル誕生": "舞台偶像诞生"}, "left", "action")
    if birth and labels(readings, (530, 100, 650, 170), {"心得": "心得"}):
        # The idol's result sheet: skill lines under each support card use the effect vocabulary.
        return "stage283_birth", birth + labels(readings, (930, 630, 1010, 700), {"実績": "成就"}, control="action")
    result = labels(readings, TITLE, {"結果": "结果"}, control="action")
    rewards = labels(readings, (64, 197, 739, 421), {
        "基本報酬": "基础奖励", "残り変更数ボーナス": "剩余换牌奖励", "追加ボーナス": "额外加成",
        "獲得報酬": "获得奖励", "所持経験": "现有经验",
    }, control="pill")
    if result and len(rewards) >= 2:
        fields = labels(readings, SCREEN, {
            "成功目標:": "成功目标", "大成功目標:": "大成功目标", "次のLv.アップまで": "距升级还差", "次のランクまで": "距升阶还差",
            "補正値": "修正值", "レッスン": "课程", "ステージ": "舞台", "倍速OFF": "原速", "OK": "确定",
        }, control="item_title")
        for box, text in readings:
            if in_region(box, (98, 527, 408, 593)) and (m := re.fullmatch(r"スキル(Lv\.\d+/\d+)", text)):
                fields.append(Label(box, "技能" + m[1], control="pill"))
        return "stage283_result", result + rewards + fields
    practice = labels(readings, TITLE, {"自主練": "自主练习"}, control="action")
    skill = labels(readings, (34, 77, 1097, 172), {"所持心得": "已有心得", "心得習得": "学习心得", "所持数": "持有数"}, control="action")
    if practice and skill:
        actions = labels(readings, SCREEN, {
            "自主練をやめる": "结束自主练习", "所持心得はありません": "暂无心得", "習得する": "学习", "忘れる": "遗忘",
            "ユニット詳細": "队伍详情", "リロード": "刷新",
        }, control="action")
        # The small white photo-count tag needs the plain painter.
        tag = labels(readings, (380, 28, 470, 70), {"フォト": "照片"})
        return "stage283_practice", practice + skill + actions + tag
    board = labels(readings, TITLE, {"ゲームTOP": "育成主页"}, control="action")
    season = labels(readings, (21, 70, 224, 593), {
        "シーズン": "赛季", "目指せ!ステージ目標!": "舞台目标", "進行中...": "进行中…", "大成功!": "大成功！",
    }, control="item_title")
    if board and season:
        tasks = labels(readings, (216, 75, 1267, 618), {
            "レッスン": "课程", "ステージ": "舞台", "成功目標": "成功目标", "大成功目標": "大成功目标",
            "レッスン開始": "开始课程",
            "トップに戻る": "返回首页",
            "オプション": "设置", "ユニット詳細": "队伍详情", "諦める": "放弃育成", "倍速OFF": "原速",
            "予定を選択": "选择日程", "行動済み": "已行动", "予定を開始": "开始日程", "フォトカード追加": "添加照片卡",
            "フォトカード削除": "移除照片卡", "7ォトカード削除": "移除照片卡", "体憩": "休息", "休憩": "休息", "営業": "营业",
            "フォトライブラリーに新しいフォトカードを追加すること": "可以将新照片卡", "ができます": "加入照片库",
            "ステージ開始": "开始舞台", "ステージ効果変更": "更换舞台效果", "ステージ効果": "舞台效果",
        }, control="action")
        tasks += _board_effect(readings)
        tasks += labels(readings, (301, 149, 812, 201), {
            "レッスンのジャンルを選びましょう!": "请选择课程类型！",
            "通常とは異なるルールでステージに挑戦しよう": "尝试用特殊规则挑战舞台吧",
            "通常とは異なるルールでステージに挑戦しよう!": "尝试用特殊规则挑战舞台吧！",
        }, control="pill")
        tasks += labels(readings, (468, 301, 615, 384), {"ダメージ值": "损耗值", "ダメージ値": "损耗值", "報酬": "奖励"}, control="pill")
        tasks += labels(readings, (891, 655, 1161, 714), {"スライドで順番を変更": "拖动调整顺序"}, control="item_title")
        parts = {t for b, t in readings if in_region(b, (531, 514, 714, 555))}
        if {"ステー", "ジ効果変更"} <= parts:
            tasks.append(Label((544, 526, 155, 28), "更换舞台效果", control="action"))
        if any(t.text == "选择日程" for t in tasks) and not any(t.text == "营业" for t in tasks):
            if any(t.text == "移除照片卡" for t in tasks) and any(t.text == "休息" for t in tasks):
                tasks.append(Label((574, 333, 68, 35), "营业", control="action"))
        return "stage283_schedule", board + season + tasks
    photos = labels(readings, (212, 4, 1049, 118), {
        "フォトライブラリーに加えるフォトカードを": "选择要加入照片库的照片卡", "2枚まで選択してください": "最多选择2张",
        "フォトライブラリーから削除するフォトカードを": "选择要从照片库移除的照片卡",
    }, control="action")
    buttons = labels(readings, (401, 605, 953, 704), {"キャンセル": "取消", "追加する": "添加", "削除する": "移除"}, control="action")
    if photos and buttons:
        return "stage283_photos", photos + buttons + labels(readings, (75, 121, 1205, 598), {
            "経験": "经验", "選択中": "已选择", "追加で1枚獲得": "额外获得1张", "消費メンタル": "消耗精神值",
        }, control="item_title")
    return "", []


def labelled_stage_scene(readings, image):
    for finder in (_dialog, _setup, _game):
        scene, captions = finder(readings)
        if scene:
            return scene, captions
    return labelled_stage_show_scene(readings, image)
