"""Reviewed labels for fixed game layouts on the 1280×720 canvas."""

import re

from agent.core.immersive_common_text import labelled_common_scene
from agent.core.immersive_desk_text import labelled_desk_scene
from agent.core.immersive_fallback import fallback_labels, normalize_ocr_typos
from agent.core.immersive_event_text import labelled_event_scene
from agent.core.immersive_fes_text import labelled_fes_scene
from agent.core.immersive_help_text import generic_help_labels
from agent.core.immersive_menu_text import labelled_menu_scene
from agent.core.immersive_missions import mission_text
from agent.core.immersive_produce_text import labelled_produce_scene
from agent.core.immersive_stage_effects import stage_effect_labels
from agent.core.immersive_stage_text import battle_underlay, labelled_stage_scene
from agent.core.immersive_ui_labels import Label, in_region as _in_region, joined_label as _joined_label, labels as _labels


# Regions are bounds (left, top, right, bottom). A label must start and be
# centred inside its region. The actual OCR box controls what is repainted.
PAGE_TITLE = (45, 15, 235, 61)
MISSION_TABS = (22, 85, 185, 576)
MISSION_ROWS = (387, 107, 1024, 572)
ROW_ACTIONS = (1048, 112, 1212, 570)
RECEIPT_TITLE = (400, 124, 848, 181)
RECEIPT_BODY = (464, 197, 844, 247)

TAB_LABELS = {
    "デイリー": "日常",
    "ウィークリー": "周常", "ウィークリ": "周常", "ウイークリー": "周常", "ウイークリ": "周常",
    "フェス": "Fes",
    "ノーマル": "普通", "一マル": "普通",
    "スペシャル": "特别", "スペシヤル": "特别",
    "イベント": "活动",
}

HOME_SHORTCUTS = {
    "お知らせ": "公告", "プレゼント": "礼物", "プレセント": "礼物",
    "ショップ": "商店", "ショッブ": "商店", "メニュー": "菜单", "メニュ": "菜单", "ノニユ": "菜单",
    "ミッション": "任务", "ミッシコン": "任务",
}
HOME_NAV = {
    "ガシャ": "招募", "アイドル": "偶像", "Pデスク・ミニゲーム": "办公桌・小游戏",
    "Pデスクミニゲーム": "办公桌・小游戏", "営業": "营业", "283ステージ": "283舞台", "283ステ": "283舞台",
    "プロデュース": "育成", "プロデュス": "育成", "プロデユス": "育成",
    "フェス": "Fes", "フエス": "Fes", "プロデュース中": "育成中",
}

RECEIPT_TITLES = {
    "ミッション報酬一括受け取り": "批量领取任务奖励",
    "ミッション報酬ー括受け取り": "批量领取任务奖励",
    "ミッション報酬受け取り": "领取任务奖励",
}
RECEIPT_MESSAGE = {"以下の報酬を受け取りました": "已领取以下奖励"}
REMAINING = re.compile(r"あと(?:(\d{1,3})日)?(?:(\d{1,2})時間)?(?:(\d{1,2})分)?")
REWARD = re.compile(r"(トレーニングチケット|フェザージュエル|マニー)[×xXメ](\d{1,3}(?:,\d{3})*|\d+)")
REWARD_LABELS = {"トレーニングチケット": "训练券", "フェザージュエル": "羽翼宝石", "マニー": "金币"}
MISSION_CLOCK = re.compile(r"あと(\d{1,2}):(\d{2})")

SHOP_TABS = {
    "プレミアム": "特惠", "衣装": "服装", "イベント": "活动", "マニー": "金币",
    "ピース": "碎片", "ビース": "碎片", "はづきさん": "叶月", "リサイクル": "回收",
    "283パス": "283通行证", "シャイニー": "闪耀", "シャイニ": "闪耀", "パス": "通行证",
}
SHOP_CATEGORIES = {
    "ALL": "全部", "ガシャチケット": "招募券", "がシャチケット": "招募券", "ガシャチケッ": "招募券",
    "プロデュースアイテム": "育成道具", "プロデュースアイケム": "育成道具",
    "加デュースアイ行ム": "育成道具", "トレーニングチケット": "训练券", "回復アイテム": "恢复道具",
    "その他": "其他",
}
TICKETS = {
    "ブロンズトレーニングチケット": "铜级训练券",
    "シルバートレーニングチケット": "银级训练券",
    "ゴールドトレーニングチケット": "金级训练券",
    "プラチナトレーニングチケット": "白金训练券",
}
SHOP_ITEMS = {**TICKETS, "スキップチケット": "跳过券", "ヒーリングフルーツタルト": "恢复水果挞",
              "イルミネーションスターズのタオル": "illumination STARS毛巾"}
ITEM_QUANTITY = re.compile(r"\((\d{1,3})個入り\)")
EXPIRY = re.compile(r"(\d{4}/\d{1,2}/\d{1,2})(\d{2}:\d{2})まで")
SHOP_LIMITS = {
    "交換上限/日": "每日限兑", "交换上限/日": "每日限兑",
    "交換上限/月": "每月限兑", "交换上限/月": "每月限兑",
}
SHOP_BALANCES = {"所持マニー": "持有金币", "アイテム所持数": "道具持有量"}
BUSINESS_LOCATIONS = {
    "雑誌インタビュー": "杂志采访", "未選択": "未选择",
    "モチベーションボーナス-": "干劲加成 -", "モチベーションボーナスー": "干劲加成 -",
    "モチベージョンボーナスー": "干劲加成 -",
}


def _remaining(text):
    match = REMAINING.fullmatch(text)
    if match and any(match.groups()):
        return "剩" + "".join(value + unit for value, unit in zip(match.groups(), ("天", "小时", "分")) if value)
    return None


def _task_labels(readings, region):
    result = []
    for box, word in readings:
        if not _in_region(box, region):
            continue
        target = mission_text(word)
        if target:
            result.append(Label(box, target, "left"))
    return result


def _mission_contents(readings):
    labels = _task_labels(readings, MISSION_ROWS)
    labels += _labels(readings, (403, 123, 482, 568), {"達成度": "进度", "達成慶": "进度"}, control="pill")
    labels += _labels(readings, (798, 123, 862, 568), {"期限": "截止", "期眼": "截止"}, control="pill")
    labels += _labels(readings, ROW_ACTIONS, {"受け取る": "领取", "詳細": "详情"}, control="action")
    labels += _labels(readings, (956, 567, 1150, 606), {"ミッション達成数": "已完成任务"}, "left")
    labels += _labels(readings, (1108, 632, 1254, 691), {"一括受取": "一键领取", "括受取": "一键领取"}, control="bulk_action")
    labels += _labels(readings, (280, 628, 1000, 693), {
        "最大100件一度に受け取ることが可能です。": "每次最多领取100项奖励。",
        "最大100件一度に受け取ることが司能です。": "每次最多领取100项奖励。",
        "達成済みのミッションは未達成のミッションの下部に表示されます。": "已完成任务排在未完成任务下方。",
        "達成湾みのミッションは未達成のミッションの下部に表示されます。": "已完成任务排在未完成任务下方。",
    }, "left")
    labels += _labels(readings, (390, 116, 1169, 190), {
        "購入可能!": "可购买！", "次回購入でGET!": "下次购买可得！",
    }, control="action")
    labels += _labels(readings, (522, 162, 625, 192), {"購入回数": "购买次数"}, control="pill")
    pass_offer = _labels(readings, (355, 113, 905, 160), {
        "シャイニーパスでさらに毎日100ジュエルGET!!": "闪耀通行证每天额外领取100宝石",
    })
    if pass_offer:
        labels.append(Label((364, 119, 505, 41), pass_offer[0].text, control="pass_offer"))
        for box, word in readings:
            if _in_region(box, (630, 157, 713, 198)) and (count := re.fullmatch(r"(\d+)回", word)):
                labels.append(Label(box, f"{count[1]}次"))
            if _in_region(box, (986, 141, 1187, 167)) and word == "SSR10%ガシャチケ":
                labels.append(Label((box[0], 148, box[2], 21), "SSR 10%招募券", "left", "item_title"))
            if _in_region(box, (986, 167, 1187, 197)) and (amount := re.fullmatch(r"ット×(\d+)", word)):
                labels.append(Label(box, f"×{amount[1]}", "left", "item_title"))
    for box, text in readings:
        if not (_in_region(box, MISSION_TABS) or _in_region(box, (864, 112, 1017, 570))):
            continue
        remaining = _remaining(text)
        if remaining:
            labels.append(Label(box, remaining, control="sidebar_timer") if box[0] < 200 else Label(box, remaining, "left"))
    return labels


def _mission_scene(readings, image):
    header = _labels(readings, PAGE_TITLE, {"ミッション": "任务"}, "left")
    tabs = _labels(readings, MISSION_TABS, TAB_LABELS, control="sidebar")
    if not header:
        return "", []
    help_title = _labels(readings, (171, 68, 704, 118), {"デイリーミッションについて": "关于日常任务"}, "left")
    help_close = _labels(readings, (570, 550, 713, 624), {"閉じる": "关闭"}, control="action")
    if help_title and help_close:
        body = _labels(readings, (125, 141, 1160, 544), {
            "デイリーミッションは、1日ごとに挑戦できるミッションです": "日常任务每天都可挑战",
            "デイリーミッションを達成": "完成日常任务",
            "★報酬を獲得★": "★获得奖励★",
            "デイリーミッションを全て達成すると「フェザージュエル」が合計で300個獲得できます":
                "完成全部日常任务，共可获得300枚羽翼宝石",
        })
        return "mission_help", help_title + body + help_close
    if len(tabs) < 2:
        return "", []
    claim_title = _labels(readings, (395, 202, 820, 262), RECEIPT_TITLES, "left")
    claim_prompt = _labels(readings, (461, 292, 839, 407), {
        "ミッション報酬を新しいものから": "从最新的任务奖励开始",
        "100件まで受け取ります。": "最多领取100项。",
        "100件まで受け取ります": "最多领取100项。",
        "よろしいですか?": "确认领取吗？",
    })
    claim_buttons = _labels(readings, (460, 421, 806, 481), {"OK": "确定", "キャンセル": "取消"}, control="action")
    if claim_title and len(claim_prompt) >= 2 and {label.text for label in claim_buttons} == {"确定", "取消"}:
        return "mission_confirm", claim_title + claim_prompt + claim_buttons
    receipt = _labels(readings, RECEIPT_TITLE, RECEIPT_TITLES, "left")
    message = _labels(readings, RECEIPT_BODY, RECEIPT_MESSAGE)
    if receipt and message:
        for box, text in readings:
            if _in_region(box, (405, 279, 870, 451)) and (match := REWARD.fullmatch(text)):
                item, count = match.groups()
                message.append(Label(box, f"{REWARD_LABELS[item]} ×{count}"))
        confirm = _labels(readings, (570, 504, 712, 569), {"OK": "确定"}, control="action")
        return "mission_receipt", receipt + message + confirm
    # The blank part of the white title field is shaded by a modal.
    if min(image.getpixel((305, 39))) >= 220:
        return "mission", header + tabs + _mission_contents(readings)
    return "", []


def _home_scene(readings):
    shortcuts = _labels(readings, (20, 99, 103, 456), HOME_SHORTCUTS, control="shortcut")
    bottom = _labels(readings, (397, 628, 1238, 704), HOME_NAV, control="home_nav")
    if len(shortcuts) < 2 or len(bottom) < 2:
        return "", []
    title = _labels(readings, (398, 79, 684, 136), {"ミッション達成": "任务达成"}, "left")
    completed = _labels(readings, (374, 148, 929, 214), {
        "以下のミッションを達成しました": "已完成以下任务",
        "以下のミッションを達成しました。": "已完成以下任务",
        "ミッションページで以下の報酬を受け取りましょう。": "请到任务页领取以下奖励。",
    }, "left")
    buttons = _labels(readings, (477, 545, 836, 609), {
        "OK": "确定", "ミッションへ": "前往任务",
    }, control="action")
    if title and completed and len(buttons) == 2:
        tasks = _task_labels(readings, (382, 236, 890, 509))
        return "mission_completed", title + completed + tasks + buttons

    bottom += _labels(readings, (989, 502, 1269, 638), {
        "オート": "自动",
        "信頼度↑": "信赖度↑", "信頼度": "信赖度", "獲得マニー": "获得金币",
        "はづきさん出現合": "叶月出现率", "はづきさん出現率": "叶月出现率", "はづきさん出現": "叶月出现",
    }, control="action")
    bottom += _labels(readings, (396, 605, 618, 664), {
        "1日1回無料": "每天免费1次", "超成功発生中": "超成功活动中", "超成功発生中!": "超成功活动中",
    }, control="action")
    bottom += _labels(readings, (755, 617, 853, 669), {"完了まで": "营业剩余"}, control="action")
    for box, word in readings:
        if _in_region(box, (755, 638, 855, 670)) and (match := MISSION_CLOCK.fullmatch(word)):
            minutes, seconds = match.groups()
            bottom.append(Label(box, f"{minutes}:{seconds}", control="action"))
    bottom += _labels(readings, (966, 513, 1269, 580), {
        "マッチライブ": "匹配演出", "グレード&リハ": "排位・彩排",
    }, control="action")
    return "home", shortcuts + bottom


def _shop_scene(readings, image):
    title = _labels(readings, PAGE_TITLE, {"ショップ": "商店"}, "left")
    if not title:
        return "", []
    tabs = _labels(readings, (33, 79, 1246, 139), SHOP_TABS, control="action")
    if len(tabs) < 2:
        return "", []
    shiny_tab = [label for label in tabs if label.box[0] >= 1133]
    if len(shiny_tab) == 2 and {label.text for label in shiny_tab} == {"闪耀", "通行证"}:
        tabs = [label for label in tabs if label not in shiny_tab]
        tabs.append(_joined_label([label.box for label in shiny_tab], "闪耀通行证"))
    confirm = _labels(readings, (394, 29, 574, 88), {"交換確認": "确认兑换"}, "left")
    explanation = [box for box, word in readings
                   if word == "を消費して以下のアイテムと交換しますか?" and _in_region(box, (402, 146, 889, 197))]
    currency = [box for box, word in readings if word == "マニー" and _in_region(box, (591, 120, 705, 157))]
    confirm_buttons = _labels(readings, (451, 590, 831, 657), {
        "キャンセル": "取消", "交換する": "兑换",
    }, control="action")
    if confirm and len(explanation) == 1 and len(currency) == 1 and len(confirm_buttons) == 2:
        prompt = [Label(currency[0], "消耗金币"), Label(explanation[0], "兑换以下道具吗？")]
        item = _labels(readings, (505, 230, 799, 277), SHOP_ITEMS, "left")
        fields = _labels(readings, (415, 339, 576, 539), {
            **SHOP_LIMITS, **SHOP_BALANCES, "交換数": "数量", "交换数": "数量", "必要マニー": "所需金币",
        }, control="pill")
        return "shop_confirm", confirm + prompt + item + fields + confirm_buttons
    result = _labels(readings, (393, 162, 577, 215), {"交換結果": "兑换结果"}, "left")
    close = _labels(readings, (576, 462, 714, 524), {"閉じる": "关闭"}, control="action")
    if result and close:
        result_body = {f"{name}と交換しました": f"已兑换{label}" for name, label in SHOP_ITEMS.items()}
        description = _labels(readings, (450, 244, 857, 293), result_body)
        fields = _labels(readings, (414, 332, 570, 418), SHOP_BALANCES, "left")
        return "shop_result", result + description + fields + close
    if min(image.getpixel((305, 39))) < 220:
        return "", []
    labels = title + tabs + _labels(readings, (94, 153, 1080, 204), SHOP_CATEGORIES, control="action")
    labels += _labels(readings, (45, 214, 1232, 328), {**SHOP_ITEMS, "本日限定": "今日限定"}, control="action")
    labels += _labels(readings, (50, 498, 1238, 551), SHOP_LIMITS, control="pill")
    towels = [box for box, word in readings if word == "イルミネーションスターズ" and _in_region(box, (45, 250, 1232, 310))]
    towel_suffixes = [box for box, word in readings if word == "のタオル" and _in_region(box, (45, 274, 1232, 334))]
    for title_box in towels:
        x, y, w, _ = title_box
        suffix = [box for box in towel_suffixes if 12 <= box[1] - y <= 33 and x <= box[0] < x + w]
        if len(suffix) == 1:
            labels.append(_joined_label([title_box, suffix[0]], SHOP_ITEMS["イルミネーションスターズのタオル"], "item_title"))
    for box, word in readings:
        quantity = ITEM_QUANTITY.fullmatch(word)
        if quantity and _in_region(box, (49, 285, 1234, 331)):
            labels.append(Label(box, f"（{quantity[1]}个装）"))
    premium = _labels(readings, (765, 157, 1235, 205), {
        "特定商取引法に基づく表示": "特定商业交易法相关说明",
        "資金決済法に基づく表示": "资金结算法相关说明",
    }, control="action")
    if premium:
        labels += premium + _labels(readings, (464, 17, 1055, 59), {
            "有償": "付费", "無償": "免费",
        }, control="pill")
        labels += _labels(readings, (55, 248, 1249, 608), {
            "詳細": "详情", "購入上限": "购买上限", "有償限定": "仅限付费宝石",
            "残商品数": "剩余商品数", "商品を選ふ": "选择商品", "商品を選ぶ": "选择商品",
        }, control="action")
        for box, word in readings:
            if _in_region(box, (80, 221, 1245, 257)) and (expiry := EXPIRY.fullmatch(word)):
                date, time = expiry.groups()
                labels.append(Label(box, f"{date} {time}前", control="action"))
    return "shop", labels


def _training_scene(readings, image):
    selection = _labels(readings, (46, 15, 366, 61), {"トレーニングアイドル選択": "选择训练偶像"}, "left")
    list_controls = _labels(readings, (273, 96, 1245, 149), {
        "情報切替": "切换信息", "デフォルト(W.I.N.G.用)": "默认（W.I.N.G.用）",
        "絞り込み": "筛选", "デフォルト": "默认", "降順": "降序", "昇順": "升序",
    }, control="action")
    if selection and len(list_controls) >= 2 and min(image.getpixel((355, 40))) >= 220:
        side_tab = _labels(readings, (40, 93, 178, 166), {
            "サポート": "支援", "アイドル": "偶像", "サポートアイドル": "支援偶像",
        }, control="sidebar")
        return "training_list", selection + side_tab + list_controls
    title = _labels(readings, PAGE_TITLE, {"トレーニング": "训练"}, "left")
    if not title:
        return "", []
    confirm = _labels(readings, (400, 151, 705, 201), {"トレーニング確認": "确认训练"}, "left")
    confirm_body = _labels(readings, (445, 231, 844, 309), {
        "以下のチケットを使って、": "使用下方训练券",
        "アイドルをトレーニングしますか?": "训练这位偶像吗？",
    })
    cancel = _labels(readings, (460, 476, 644, 529), {"キャンセル": "取消"}, control="action")
    start_rows = [
        box for box, word in readings
        if word in ("トレーニング", "開始", "トレーニング開始")
        and _in_region(box, (654, 466, 829, 536))
    ]
    if confirm and confirm_body and cancel and start_rows:
        combined = [box for box in start_rows if box[3] <= 70]
        if combined:
            button = _joined_label(combined, "开始训练")
            bonus = _labels(readings, (662, 434, 814, 471), {"超成功発生中!": "超成功活动中！"}, control="action")
            return "training_confirm", confirm + confirm_body + cancel + [button] + bonus
    result = _labels(readings, (400, 171, 822, 226), {
        "トレーニング大成功": "训练大成功", "トレーニング超成功": "训练超成功",
        "トレーニング成功": "训练成功", "トレーニング結果": "训练结果",
    }, "left")
    close = _labels(readings, (577, 448, 713, 508), {"閉じる": "关闭"}, control="action")
    if result and close:
        return "training_result", result + close
    skills = _labels(readings, (36, 211, 351, 259), {"習得するサポートスキル": "可习得的支援技能"}, "left")
    if skills and min(image.getpixel((305, 39))) >= 220:
        labels = _labels(readings, (152, 163, 257, 201), {"獲得Exp": "获得经验"}, control="pill")
        labels += _labels(readings, (801, 126, 1180, 571), TICKETS, "left", "item_title")
        labels += _labels(readings, (43, 265, 516, 583), {
            "アイドルの絆": "偶像羁绊", "トラブルガード": "失误防护", "約束リカバー": "约定补救",
            "おやすみブースト": "休息加成", "体力サポート": "体力支援", "コンディションマスタリー": "状态精通",
        }, "left")
        skills_by_type = {"ボーカル": "歌唱", "ダンス": "舞蹈", "ビジュアル": "形象", "ラジオ": "广播",
                          "トーク": "谈话", "雑誌": "杂志", "ユニット": "组合"}
        for box, word in readings:
            if _in_region(box, (405, 129, 568, 175)) and (xp := re.fullmatch(r"あと([0-9,]+)", word)):
                labels.append(Label(box, f"还差{xp[1]}"))
            if _in_region(box, (43, 265, 516, 583)) and (skill := re.fullmatch(r"(.+)マスタリー(Vo|Da|Vi|Me|SP|体力)", word)):
                if skill[1] in skills_by_type:
                    labels.append(Label(box, f"{skills_by_type[skill[1]]}精通{skill[2]}", "left"))
        labels += _labels(readings, (911, 590, 1263, 689), {
            "超成功発生中!": "超成功活动中！", "クリア": "清空", "トレーニング": "训练",
        }, control="action")
        return "training_detail", title + skills + labels
    return "", []


def _business_scene(readings, image):
    rewards = _labels(readings, (46, 22, 232, 82), {"獲得報酬": "获得奖励"}, "left")
    again = _labels(readings, (1095, 629, 1275, 704), {"再営業へ": "再次营业"}, control="action")
    if rewards and again:
        tab = _labels(readings, (28, 106, 196, 181), {"Exスキル": "EX技能"}, control="action")
        close = _labels(readings, (915, 629, 1056, 704), {"OK": "确定"}, control="action")
        if tab and close:
            fields = _labels(readings, (283, 156, 1136, 572), {
                "上限": "上限", "初期値": "初始值", "初期值": "初始值", "滞在率": "出现率",
                "ラジオ収録滞在率(極小)": "录制广播出现率（极小）",
            })
            stat_names = {"メンタル": "精神", "Vocal": "歌唱", "Dance": "舞蹈", "Visual": "表现"}
            for box, text in readings:
                if not _in_region(box, (370, 157, 1147, 562)):
                    continue
                if match := re.fullmatch(r"(メンタル|Vocal|Dance|Visual)(初期値|初期值|上限)\+([0-9]+)", text):
                    stat, effect, amount = match.groups()
                    fields.append(Label(box, f"{stat_names[stat]}{'上限' if effect == '上限' else '初始值'} +{amount}", "left"))
            return "business_rewards", rewards + tab + fields + again + close
    title = _labels(readings, PAGE_TITLE, {"営業": "营业"}, "left")
    talk = _labels(readings, (975, 23, 1174, 67), {
        "トークコミュ": "对话交流", "トーク/コミュ": "对话交流",
    }, control="action")
    if title and talk and min(image.getpixel((305, 39))) >= 220:
        # The recognizer can include part of the speech bubble in the word box.
        talk = [Label((1017, 30, 147, 31), "对话交流", control="action")]
        labels = _labels(readings, (128, 76, 1205, 119), BUSINESS_LOCATIONS, "left", "action")
        labels += _labels(readings, (128, 120, 1205, 155), BUSINESS_LOCATIONS, "left")
        labels += _labels(readings, (217, 495, 1181, 563), {
            "営業先選択": "选择营业项目", "営業完了": "完成营业", "営業中": "营业中",
        }, control="action")
        labels += _labels(readings, (214, 612, 1265, 692), {
            "お手製差し入れ": "手工慰问品", "差し入れ作成": "制作慰问品", "所持数": "持有数量",
            "スタミナ": "体力", "一括完了": "批量完成",
        }, control="action")
        labels += _labels(readings, (885, 625, 1059, 690), {"一括営業": "批量营业"})
        labels += _labels(readings, (695, 584, 1269, 618), {
            "営業は90日間完了しない場合、破棄されます。報酬や差し入れは返却されません。":
                "※营业90天未完成将作废，奖励和慰问品不退还。",
        }, "left", "fine_print")
        return "business", title + talk + labels
    report = _labels(readings, (372, 8, 930, 85), {"WORKREPORT": "营业报告", "WORK-REPORT": "营业报告"})
    summary = _labels(readings, (689, 119, 911, 217), {
        "総獲得Exp": "获得总经验", "総獲得ファン人数": "增加粉丝总数",
    }, "left")
    if report and len(summary) == 2:
        labels = _labels(readings, (195, 118, 520, 202), BUSINESS_LOCATIONS, "left")
        labels += _labels(readings, (155, 506, 1125, 555), {"詳細": "详情"}, control="action")
        labels += _labels(readings, (1120, 631, 1244, 698), {"次へ": "下一步"}, control="action")
        if any(_in_region(box, (418, 614, 876, 705)) and word.upper() == "TOUCHTONEXT" for box, word in readings):
            labels.append(Label((441, 631, 397, 64), "点击继续", control="report_next"))
        return "business_report", summary + labels
    return "", []


def _game_status(readings):
    error = _labels(readings, (383, 122, 583, 226), {"エラー": "错误"}, "left")
    buttons = _labels(readings, (410, 474, 876, 571), {
        "お問い合わせ": "联系支持", "タイトルへ": "返回标题画面", "再読み込み": "重新加载",
    }, control="action")
    if not error or len(buttons) < 2:
        return "", []
    body = _labels(readings, (375, 209, 929, 399), {
        "エラーが発生しました。": "发生错误。",
        "何度も発生する場合は": "如果反复发生，",
        "ゲーム内の「お知らせ」→「お問い合わせ」より": "请打开游戏内的「公告」→「联系支持」",
        "お問い合わせください。": "向客服咨询。",
    })
    for box, word in readings:
        if not _in_region(box, (390, 392, 911, 466)):
            continue
        if match := re.fullmatch(r"エラーコード:([0-9]{1,8})", word):
            body.append(Label(box, f"错误代码：{match[1]}"))
        elif match := re.fullmatch(r"お問い合わせID:([A-Za-z0-9-]{8,40})", word):
            body.append(Label(box, f"咨询编号：{match[1]}"))
    return "game_error", error + body + buttons


def _identify_scene(readings, image):
    """Return the confirmed layout name and the reviewed labels in this frame."""
    status, details = _game_status(readings)
    if status:
        return status, details
    for finder in (labelled_common_scene, labelled_event_scene, labelled_menu_scene, labelled_desk_scene,
                   _mission_scene, _shop_scene, _training_scene, _business_scene, labelled_stage_scene,
                   labelled_fes_scene, labelled_produce_scene):
        scene, labels = finder(readings, image)
        if scene:
            return scene, labels
    copyright = any(
        _in_region(box, (568, 669, 1280, 720)) and "BANDAINAMCOENTERTAINMENT" in word.upper()
        for box, word in readings
    )
    if copyright:
        start = _labels(readings, (440, 590, 850, 665), {"TOUCHTOSTART": "点击开始"}, control="action")
        if start:
            info = _labels(readings, (21, 51, 87, 82), {"INFO": "公告"}, control="shortcut")
            return "title_start", start + info
    return _home_scene(readings)


def _supplement(result, candidates, tolerance=0.15):
    # Dedicated labels may cover multiple OCR boxes or include hand-tuned margins.
    for label in candidates:
        x, y, w, h = label.box
        if not any(x < a + c and a < x + w and min(y + h, b + d) - max(y, b) > min(h, d) * tolerance
                   for a, b, c, d in (old.box for old in result)):
            result.append(label)


def _foreground_readings(readings, scene, result):
    # A task row under a dialog may still be legible. Require the task page
    # before translating either the claim button or its associated title.
    unconfirmed = [b[1] + b[3] / 2 for b, t in readings
                   if not scene and t == "受け取る" and _in_region(b, ROW_ACTIONS)]
    used = {label.box for label in result}
    for box, word in readings:
        if box in used:
            continue
        if scene == "mission" and not _in_region(box, MISSION_ROWS):
            continue
        if scene == "mission_completed" and not _in_region(box, (382, 236, 890, 509)):
            continue
        if box[0] >= MISSION_ROWS[0] and any(abs(box[1] + box[3] / 2 - y) < 40 for y in unconfirmed):
            continue
        if scene == "home" and _in_region(box, (0, 460, 352, 590)):
            continue  # The idol's speech bubble changes on every tap.
        if scene == "story_controls" and not (
            _in_region(box, (25, 455, 1150, 700)) or _in_region(box, (80, 85, 1200, 350))
        ):
            continue
        if scene == "shared_help" and not _in_region(box, (38, 10, 1225, 685)):
            continue
        if scene == "stage283_insight" and not _in_region(box, (320, 155, 960, 535)):
            continue
        if scene == "stage283_photo_confirm" and not _in_region(box, (325, 150, 960, 545)):
            continue
        if scene == "event_play_confirm" and not _in_region(box, (370, 185, 890, 505)):
            continue
        if scene == "idol_profile" and box[0] < 365:
            continue  # Leave the portrait calligraphy watermark on the left untouched.
        if scene == "stage283_hands" and not _in_region(box, (150, 40, 1160, 685)):
            continue
        if scene == "stage283_show_record" and not _in_region(box, (360, 180, 920, 540)):
            continue
        if scene == "stage283_show_howto" and box[3] <= 16 and 295 <= box[1] <= 490:
            continue  # Tiny embedded preview screenshot text.
        if scene == "stage283_show_ranking" and (box[0] >= 550 and box[0] <= 930 and box[1] >= 180):
            continue  # Player usernames and custom titles.
        if scene == "stage283_show_lobby" and (
            (_in_region(box, (520, 320, 1235, 435))) or (_in_region(box, (120, 175, 400, 240)))
        ):
            continue  # Player and rival usernames / custom titles.
        yield box, word


# Shared words also translate on these pages. Notices, rotating event art and lightly dimmed
# banners over a report (fes_report_ranking_notice) stay isolated.
_FALLBACK_SCENES = {
    "shared_help", "story_controls",
    "stage283_lobby", "stage283_select", "stage283_team", "stage283_team_detail",
    "stage283_idols", "stage283_library", "stage283_photos", "stage283_hand",
    "stage283_schedule", "stage283_practice", "stage283_result", "stage283_debut", "stage283_help",
    "stage283_birth",
    "stage283_achievements", "stage283_insights_list", "stage283_bg_custom",
    "stage283_show_lobby", "stage283_show_ranking", "stage283_show_home_member",
    "idol_profile", "minigame", "pdesk", "pdesk_level", "pdesk_shop",
    "beginner_mission", "wing_guide_mission", "true_end_training",
    "mission", "mission_completed", "business", "business_report",
    "item_inventory", "gift_box", "training_list", "training_detail",
    "produce_hub", "produce_growth", "produce_scenarios",
    "produce_unit_setup", "produce_item_setup", "produce_book_setup",
    "produce_book_picker", "produce_book_history", "produce_book_traits", "produce_book_intro",
    "produce_auto_policy", "produce_auto_schedule", "produce_team_edit", "produce_team_info",
    "wing_schedule", "wing_live", "idol_portal", "idol_list", "idol_fes_detail", "knowhow_shelf",
    "match_main", "match_stages", "match_live", "match_result", "match_touch",
    "fes_lobby", "fes_unit", "fes_live", "fes_mode", "fes_ranking",
}
# Dialogs and pages with dimmed rows: only lit text, so the shaded page behind stays untouched.
_FALLBACK_LIT_SCENES = {
    "home", "login_reward", "shop", "shop_confirm", "shop_result", "shop_help",
    "fes_difficulty", "fes_participation", "fes_report",
    "idol_filter", "knowhow_filter", "knowhow_filter_pick", "knowhow_mark", "knowhow_sort",
    "training_confirm", "training_result", "training_help",
    "business_rewards", "wing_rewards", "wing_hazuki_notice",
    "produce_start_confirm", "produce_growth_exit", "produce_team_leave",
    "match_help", "match_info", "match_stage_description",
    "match_skip", "match_skip_confirm", "match_skip_result", "match_loss_notice",
    "gift_confirm", "gift_receipt", "select_present",
    "event_help", "event_play_confirm", "mission_help",
    "stage283_insight", "stage283_photo_confirm",
    "stage283_hands", "stage283_show_howto", "stage283_show_record",
    "pdesk_help", "pdesk_shop_banner", "pdesk_level_receipt", "pdesk_level_confirm",
    "pdesk_status_up", "wing_guide_help",
}


# Dialogs that dim the 283 Stage battle screen: the box of the dialog; the battle UI outside it
# keeps its own labels even though the dimming leaves it below the lit-text threshold.
_DIALOG_OVER_BATTLE = {"stage283_insight": (315, 172, 965, 548)}


def _battle_underlay(readings, image, dialog):
    left, top, right, bottom = dialog
    outside = [(box, text) for box, text in readings
               if not (left <= box[0] + box[2] / 2 < right and top <= box[1] + box[3] / 2 < bottom)]
    labels = battle_underlay(outside)
    if not labels:
        return []
    scene = "stage283_hand"
    # Like the battle page itself: effect captions may sit over a button, fallback words must not overlap.
    labels = labels + stage_effect_labels(outside, image)
    _supplement(labels, fallback_labels(_foreground_readings(outside, scene, labels), image, scene))
    return [label for label in labels
            if not (left <= label.box[0] + label.box[2] / 2 < right and top <= label.box[1] + label.box[3] / 2 < bottom)]


def labelled_scene(readings, image):
    """Keep English logos and short labels as layout anchors without repainting them."""
    # Verified OCR misreads are fixed before layout recognition, so a misread counter cannot hide a page.
    readings = [(tuple(box), normalize_ocr_typos("".join(text.split()))) for box, text in readings]
    scene, result = _identify_scene(readings, image)
    if not scene:
        help_labels = generic_help_labels(readings)
        if help_labels:
            _supplement(result, help_labels)
            scene = "shared_help"
    if scene in {"stage283_hand", "stage283_insight", "stage283_practice", "stage283_result",
                 "stage283_team", "stage283_team_detail", "stage283_schedule", "stage283_birth",
                 "stage283_hands", "stage283_insights_list"}:
        used = {label.box for label in result}
        extra_effects = stage_effect_labels(readings, image, full_page=(scene == "stage283_insights_list"))
        result += [label for label in extra_effects if label.box not in used]
    if scene in _FALLBACK_SCENES or scene in _FALLBACK_LIT_SCENES or (
            not scene and not any(word == "お知らせ" and box[1] < 75 for box, word in readings)):
        remaining = _foreground_readings(readings, scene, result)
        # The idol result sheet stacks skill lines whose OCR boxes overlap by a third.
        _supplement(result, fallback_labels(remaining, image, scene, scene in _FALLBACK_LIT_SCENES),
                    0.4 if scene == "stage283_birth" else 0.15)
        if result and not scene:
            scene = "shared_ui"
    if scene in _DIALOG_OVER_BATTLE:
        used = {label.box for label in result}
        result += [label for label in _battle_underlay(readings, image, _DIALOG_OVER_BATTLE[scene])
                   if label.box not in used]
    english = {box for box, text in readings if text.isascii() and re.search("[A-Za-z]", text)
               and text.upper() not in {"TOUCHTOSTART", "TOUCHTONEXT"}}
    return scene, [label for label in result if label.box not in english]


def fixed_labels(readings, image):
    """Return both dedicated and layout-independent foreground translations."""
    return labelled_scene(readings, image)[1]
