"""Fixed labels on gift, login-reward, announcement and item screens."""

import re

from agent.core.immersive_ui_labels import Label, in_region, joined_label, labels


PAGE_TITLE = (42, 10, 244, 66)
GIFT_TABS = {
    "未受け取り": "未领取", "未受Iけ取り": "未领取", "未受lけ取り": "未领取",
    "受け取り済": "已领取", "受力取り済": "已领取",
}
ITEM_TICKETS = {
    "ブロンズトレーニングチケット": "铜级训练券", "シルバートレーニングチケット": "银级训练券",
    "ゴールドトレーニングチケット": "金级训练券", "プラチナトレーニングチケット": "白金训练券",
    "Lv.50トレーニングチケット": "Lv.50训练券",
    "ガシャチケット": "招募券", "SSR確定ガシャチケット": "SSR必得招募券",
    "トレーニングチケット": "训练券", "スキップチケット": "跳过券",
    "フェスエントリーチケット": "Fes参加券", "フェスエントリーチケット5": "Fes参加券5",
    "コンティニューチケット": "续关券",
}
ITEM_NAMES = {
    **ITEM_TICKETS,
    "フェザージュエル": "羽翼宝石", "マニー": "金币", "プロデュースアイテム": "育成道具",
    "283プロのタオル": "283事务所毛巾", "2019ハロウィンのおかし": "2019万圣节糖果",
    "ダンス応用知識本": "舞蹈应用知识书", "ボーカル応用知識本": "声乐应用知识书",
    "ビジュアル応用知識本": "视觉应用知识书", "リカバリーソーダ30": "恢复汽水30",
    "リカバリーソーダ60": "恢复汽水60", "リカバリーソーダ100": "恢复汽水100",
    "ヒントが書かれた手紙": "写有提示的信",
    "「サマーアイドル2020」スポーツドリンク": "「夏日偶像2020」运动饮料",
    "283プロのキーホルダー": "283事务所钥匙扣", "283プロのTシャツ": "283事务所T恤",
    "ハーフアニバーサリーケーキ": "半周年蛋糕", "ハーフアニバーサリーケ-キ": "半周年蛋糕",
    "ネココのぬいぐるみ": "猫猫玩偶", "トモモのぬいぐるみ": "托莫莫玩偶", "クリスマスブーツ": "圣诞靴",
    "1stLIVETシャツ": "第1场演出T恤", "Lv.50チケット": "Lv.50训练券",
    "EXスキルチケット": "Ex技能券", "SR以上確定ガシャチケット": "SR及以上必得招募券",
    "283プロのキーホルダ": "283事务所钥匙扣", "オリジナルスーツ": "定制西装",
    "初心のバッジ": "初心徽章", "2ndseason劇場ムビチケカード": "第二季电影预售票卡",
    "6.5アニバーサリーケーキ": "6.5周年蛋糕", "ブライダル特集’24年6月号": "婚礼特辑 2024年6月号",
    "【ほわっとスマイル】櫻木真乃のピース": "【温柔笑容】樱木真乃碎片",
    "【きみと巡り行く】櫻木真乃のピース": "【与你同行】樱木真乃碎片",
    "【柔らかな微笑み】風野灯織のピース": "【柔和微笑】风野灯织碎片",
    "【金色の元気いっぱいガール】八宮めぐるのピース": "【活力金发少女】八宫巡碎片",
    "【金色の元気いっぱいガール】ハ宮めぐるのピース": "【活力金发少女】八宫巡碎片",
    "親愛のお守り": "亲爱护身符", "秘密のメモ帳": "秘密笔记本", "流行雑誌": "流行杂志",
    "リカバリーソーダ1/4": "恢复汽水1/4", "ヒーリングタルト": "恢复水果挞",
    "アルバムの鍵": "相册钥匙", "はづきさんシール": "叶月贴纸", "プロデューサースキル": "制作人技能",
    "S-SSRアイドル確定ガシャチケット": "S-SSR必得招募券",
    "初心者ミッション10連ガシャチケット": "新手任务10连招募券",
    "初心者ミッションS-SRアイドル確定ガシャチケット": "新手任务S-SR必得招募券",
    "初心者ミッションSSR20%Pアイドル確定ガシャチケット": "新手任务SSR20%P偶像招募券",
}
GIFT_QUANTITY = re.compile(r"(.+?)[×xXメ](\d+(?:,\d{3})*)")
ANNIVERSARY_TICKET = re.compile(r"(\d+(?:\.\d+)?)thAnniversary特別(\d+)連ガシ[ャヤ]チケッ[ト卜]")
ANNIVERSARY_GIFT = re.compile(r"「(\d+(?:\.\d+)?)thAnniversary特別ログインボーナス第(\d+)弾」(\d+)日目のプレゼントです。?")
HALLOWEEN_GIFT = re.compile(r"「ハロウィン特別ログインボーナス」(\d+)日目のプレゼントです。?")
EXPIRY = re.compile(r"(\d{4}/\d{1,2}/\d{1,2})(\d{2}:\d{2})まで")
DRAW_TICKET = re.compile(r"(\d+)連ガシャチケット")
RANK_TICKET = re.compile(r"(SR|SSR)以上確定Plusガシャチケット\((\d+/\d+)\)")
TRAINING_IDOL = re.compile(r"(SR|SSR)特訓はづきさん\((プロデュース|サポート)\)")
IDOL_LETTER = re.compile(r"(?:(\d+)thAnniversary)?アイドルからの手紙\((銀|銅)\)?")
P_CUP = re.compile(r"【['’](\d{2})(\d{1,2})月Pカップ】(.+)")
SPEC_SSR_TICKET = re.compile(r"(Vocal|Dance|Visual)特化S-SR以上確定チケ(?:ット)?")
TREND_MAGAZINE = re.compile(r"(Vocal|Dance|Visual)流行雑誌(?:\((\d+)冊入り\))?")


def _item_name(word):
    word = word.replace("チケッ卜", "チケット").replace("アイド儿", "アイドル")
    if word in ITEM_NAMES:
        return ITEM_NAMES[word]
    if match := ANNIVERSARY_TICKET.fullmatch(word):
        anniversary, draws = match.groups()
        return f"{anniversary}周年特别{draws}连招募券"
    if match := DRAW_TICKET.fullmatch(word):
        return f"{match[1]}连招募券"
    if match := RANK_TICKET.fullmatch(word):
        return f"{match[1]}及以上必得Plus招募券（{match[2]}）"
    if match := TRAINING_IDOL.fullmatch(word):
        kind = "育成" if match[2] == "プロデュース" else "支援"
        return f"{match[1]}特训叶月（{kind}）"
    if match := IDOL_LETTER.fullmatch(word):
        prefix = f"{match[1]}周年" if match[1] else ""
        metal = "银" if match[2] == "銀" else "铜"
        return f"{prefix}偶像来信（{metal}）"
    if match := P_CUP.fullmatch(word):
        prefix = f"【{match[1]}年{match[2]}月P杯】"
        if gift := re.fullmatch(r"アイドルからのプレゼント(\d+)", match[3]):
            return f"{prefix}偶像的礼物{gift[1]}"
        if call := re.fullmatch(r"([一-龥]{1,4})からの電話\(お礼\)\((銀|銅)\)", match[3]):
            metal = "银" if call[2] == "銀" else "铜"
            return f"{prefix}{call[1]}的致谢电话（{metal}）"
    if match := SPEC_SSR_TICKET.fullmatch(word):
        return f"{match[1]}特化S-SR及以上必得券"
    if match := TREND_MAGAZINE.fullmatch(word):
        return f"{match[1]}流行杂志" + (f"（{match[2]}册装）" if match[2] else "")
    return None


def _gift_name(word):
    if match := GIFT_QUANTITY.fullmatch(word):
        item, quantity = match.groups()
        if name := _item_name(item):
            return f"{name} ×{quantity}"
    return None


def _gift_box(readings, image):
    header = labels(readings, PAGE_TITLE, {"プレゼント": "礼物"}, "left")
    tabs = labels(readings, (24, 97, 186, 260), GIFT_TABS, control="action")
    if not header or len({label.text for label in tabs}) < 2:
        return "", []

    modal_title = {
        "プレゼント一括受け取り": "一键领取礼物", "プレゼントー括受け取り": "一键领取礼物",
        "プレゼント受け取り": "领取礼物", "プレゼント受取": "领取礼物",
    }
    confirm = labels(readings, (370, 204, 825, 268), modal_title, "left")
    if confirm:
        prompt = labels(readings, (475, 288, 813, 403), {
            "プレゼントを新しいものから": "从最新的礼物开始领取",
            "100件まで受け取ります。": "最多领取100件。",
            "よろしいですか?": "确定吗？",
        })
        buttons = labels(readings, (451, 418, 823, 488), {"キャンセル": "取消", "OK": "确定"}, control="action")
        if prompt and len({label.text for label in buttons}) == 2:
            return "gift_confirm", confirm + prompt + buttons

    receipt = labels(readings, (375, 124, 827, 182), modal_title, "left")
    message = labels(readings, (443, 196, 879, 249), {
        "以下のプレゼントを受け取りました": "已领取以下礼物", "以下のプレゼントを受け取りました。": "已领取以下礼物。",
    })
    if receipt and message:
        received = [Label(box, name) for box, word in readings if in_region(box, (410, 269, 888, 489)) and (name := _gift_name(word))]
        buttons = labels(readings, (570, 498, 709, 584), {"OK": "确定", "閉じる": "关闭"}, control="action")
        return "gift_receipt", receipt + message + received + buttons

    if min(image.getpixel((305, 39))) < 220:
        return "", []
    output = header + tabs
    output += labels(readings, (1031, 110, 1208, 578), {"受け取る": "领取"}, control="action")
    output += labels(readings, (490, 314, 1000, 381), {
        "受け取れるプレゼントはありません": "没有可领取的礼物",
        "受け取ったプレゼントはありません": "没有已领取的礼物",
    })
    output += labels(readings, (387, 187, 790, 658), {
        "獲得日時": "获得时间", "受取期限": "领取期限", "受取日時": "领取时间",
    }, control="pill")
    output += labels(readings, (785, 187, 1040, 656), {"期限なし": "无期限"}, "left")
    output += labels(readings, (981, 567, 1219, 706), {
        "未受取プレゼント": "未领取礼物", "受取済プレゼント": "已领取礼物",
    }, "left")
    output += labels(readings, (1104, 626, 1268, 707), {"一括受取": "一键领取", "括受取": "一键领取"}, control="bulk_action")
    output += labels(readings, (279, 628, 1029, 703), {
        "期限が切れたプレゼントは自動的に削除されます。": "过期礼物将自动删除。",
        "また、一度に受け取れるプレゼントは100件までです。": "每次最多领取100件礼物。",
        "また、ー度に受け取れるプレゼントは100件までです。": "每次最多领取100件礼物。",
    }, "left")
    output += labels(readings, (382, 116, 1032, 608), {
        "ログインボーナスのプレゼントです": "登录奖励",
        "スタンプカードによる報酬です": "集章卡奖励",
        "メンテナンス協力のお礼です": "维护补偿",
        "ミッション達成報酬です": "任务达成奖励", "キャンペーンのプレゼントです": "活动奖励",
    }, "left")
    for box, word in readings:
        if in_region(box, (382, 102, 1033, 572)) and (name := _gift_name(word)):
            output.append(Label(box, name, "left"))
        elif in_region(box, (382, 118, 1040, 606)) and (match := ANNIVERSARY_GIFT.fullmatch(word)):
            anniversary, part, day = match.groups()
            output.append(Label(box, f"{anniversary}周年特别登录奖励第{part}期 · 第{day}天", "left"))
        elif in_region(box, (382, 118, 1040, 606)) and (match := HALLOWEEN_GIFT.fullmatch(word)):
            output.append(Label(box, f"万圣节特别登录奖励 · 第{match[1]}天", "left"))
        elif in_region(box, (790, 182, 1043, 653)) and (match := EXPIRY.fullmatch(word)):
            date, clock = match.groups()
            output.append(Label(box, f"{date} {clock}前", "left"))
    return "gift_box", output


def _login_reward(readings):
    skip = labels(readings, (1163, 41, 1279, 94), {"SKIP": "跳过"}, control="action")
    title = labels(readings, (377, 132, 733, 198), {"報酬受け取り": "领取奖励"}, "left")
    body = labels(readings, (456, 217, 874, 267), {"以下の報酬を受け取りました": "已领取以下奖励"})
    ok = labels(readings, (568, 487, 718, 551), {"OK": "确定"}, control="action")
    if not (skip and title and body and ok):
        return "", []
    entries = [(box, text) for box, text in readings if in_region(box, (495, 310, 884, 452))]
    rewards = [Label(box, name, "left") for box, text in entries if (name := _gift_name(text))]
    for first, text in entries:
        if not text.endswith("チケッ"):
            continue
        tails = [(box, word) for box, word in entries if 13 <= box[1] - first[1] <= 37 and abs(box[0] - first[0]) <= 22
                 and word.startswith(("ト", "卜"))]
        if len(tails) == 1 and (name := _gift_name(text + tails[0][1])):
            rewards.append(joined_label([first, tails[0][0]], name, "item_title"))
    return "login_reward", title + body + rewards + ok


def _announcements(readings, image):
    header = labels(readings, PAGE_TITLE, {"お知らせ": "公告"}, "left")
    tabs = labels(readings, (24, 86, 192, 474), {
        "トピックス": "资讯", "開催情報": "活动资讯", "メンテナンス": "维护公告", "不具合情報": "问题公告",
    }, control="news_tab")
    if not header or len({label.text for label in tabs}) < 2 or min(image.getpixel((305, 39))) < 220:
        return "", []
    tabs += labels(readings, (604, 89, 914, 153), {"コンテンツ情報": "内容资讯", "開催中のトピックス": "正在进行的活动"})
    for box, word in readings:
        if not in_region(box, (790, 20, 1241, 66)):
            continue
        if word == "ピックアップコンテンツ":
            tabs.append(Label((833, 28, 207, 33), "精选内容", control="news_tab"))
        elif word == "お問い合わせ":
            tabs.append(Label((1104, 28, 119, 33), "联系客服", control="news_tab"))
    content_parts = [(box, word) for box, word in readings if in_region(box, (24, 402, 169, 472)) and word in ("コンテンツ", "情報")]
    if {word for _, word in content_parts} == {"コンテンツ", "情報"} and len(content_parts) == 2:
        tabs.append(joined_label([box for box, _ in content_parts], "内容资讯", "news_tab"))
    else:
        tabs += labels(readings, (24, 395, 169, 475), {"コンテンツ情報": "内容资讯"}, control="news_tab")
    return "announcements", header + tabs


def _announcement_detail(readings):
    close = labels(readings, (550, 600, 748, 692), {"閉じる": "关闭"}, control="action")
    category = labels(readings, (820, 15, 978, 71), {
        "楽曲情報": "歌曲资讯", "開催情報": "活动资讯", "メンテナンス": "维护公告",
        "不具合情報": "问题公告", "お知らせ": "公告", "コンテンツ情報": "内容资讯",
    }, control="pill")
    issued = any(in_region(box, (980, 15, 1220, 72)) and re.fullmatch(r"\d{4}/\d\d/\d\d\d\d:\d\d", text)
                 for box, text in readings)
    if not (close and category and issued):
        return "", []
    body = labels(readings, (55, 12, 1215, 588), {
        "リリースのお知らせ": "发行公告", "発売情報": "发售信息", "CD情報": "CD信息",
        "いつも「アイドルマスターシャイニーカラーズ」をご利用いただき誠にありがとうございます。":
            "感谢您一直以来对《偶像大师 闪耀色彩》的支持。",
        "音楽配信情報をお知らせします。": "以下是音乐上线信息。",
        "アルストロメリア、コメティックが歌う": "由 ALSTROEMERIA 和 CoMETIK 演唱的",
        "アーティスト:アルストロメリア×コメティック": "演唱：ALSTROEMERIA × CoMETIK",
    }, "left")
    for box, text in readings:
        if not in_region(box, (55, 84, 1215, 588)):
            continue
        if date := re.fullmatch(r"発売日:(\d{4}/\d{1,2}/\d{1,2})", text):
            body.append(Label(box, f"发行日期：{date[1]}", "left"))
        elif code := re.fullmatch(r"品番:([A-Z]+-\d+)", text):
            body.append(Label(box, f"编号：{code[1]}", "left"))
        elif price := re.fullmatch(r"価格:([\d,]+)円\((\d+)%税込\)/([\d,]+)円\(税[抜拔]\)", text):
            body.append(Label(box, f"售价：{price[1]}日元（含税{price[2]}%）/ {price[3]}日元（未税）", "left"))
        elif text.startswith("タイトル:THEIDOLM@STER"):
            # Replace the field name only. The original album typography remains intact.
            x, y, _, h = box
            body.append(Label((x, y, 96, h), "专辑名称", "left"))
        elif release := re.fullmatch(r"「THEIDOLM@STERSHINYCOLORS“円環-Haloaround-”\d+」が、(\d+)月(\d+)日にリリースとなりました!", text):
            x, y, w, h = box
            if w > 950:
                body.append(Label((x + w - 350, y, 350, h), f"已于{release[1]}月{release[2]}日发行！", "left"))
    return "announcement_detail", category + body + close


def _select_present(readings):
    title = any(in_region(box, (310, 58, 948, 191)) and text == "セレクトプレゼント" for box, text in readings)
    if title:
        for box, text in readings:
            if in_region(box, (345, 598, 982, 687)) and text == "プレゼントを貰いたい子を選択してください":
                x, y, w, h = box
                return "select_present", [Label((x, y - 2, w, h + 4), "请选择你想收到谁的礼物", control="action")]
    return "", []


def _menu(readings, image):
    header = labels(readings, (177, 48, 449, 108), {"メニュー": "菜单"}, "left")
    close = labels(readings, (557, 569, 738, 650), {"閉じる": "关闭"}, control="action")
    if not (header and close) or min(image.getpixel((476, 95))) < 220:
        return "", []
    tiles = labels(readings, (261, 153, 1096, 537), {
        "アイテム一覧": "道具一览", "アイテムー覧": "道具一览", "アルバム": "相册",
        "ホームユニット": "首页编队", "4コマ漫画": "四格漫画", "インフォメーション": "信息中心",
        "楽曲試聴・MV視聴": "歌曲试听与MV", "楽曲試聴·MV視聴": "歌曲试听与MV",
        "オプション": "选项", "プロフィール・名刺": "个人资料与名片", "ヘルプ": "帮助",
    }, control="action")
    if len({label.text for label in tiles}) < 2:
        return "", []
    if not any(label.text == "道具一览" for label in tiles):
        parts = [(box, word) for box, word in readings if in_region(box, (265, 157, 438, 211)) and word in ("アイテムー", "覧")]
        if len(parts) == 2 and {word for _, word in parts} == {"アイテムー", "覧"}:
            tiles.append(joined_label([box for box, _ in parts], "道具一览"))
    details = labels(readings, (188, 214, 1096, 506), {
        "アイテムの確認・使用ができます": "查看与使用道具", "アイドルとの思い出を振り返ります": "回顾与偶像的回忆",
        "ホームユニットを編成できます": "设置首页编队", "4コマ漫画が読めます": "阅读四格漫画",
        "楽曲やMVが確認できます": "查看歌曲和MV", "各種情報を確認できます": "查看各类信息",
        "システムの設定が行えます": "调整系统设置", "プロフィールの編集・確認ができます": "查看或编辑个人资料",
        "ゲームについて確認できます": "查看游戏说明",
    }, control="pill")
    # Use the full height of each caption strip. Small OCR boxes often cut
    # through the glyphs and leave the lower half of the Japanese text visible.
    strips = []
    for label in details:
        x, y, w, h = label.box
        cx = min((323, 638, 953), key=lambda center: abs(center - (x + w / 2)))
        strips.append(Label((cx - 131, y + h // 2 - 12, 262, 24), label.text, control="fine_print"))
    return "game_menu", header + tiles + strips + close


def _item_box(readings, image):
    header = labels(readings, PAGE_TITLE, {"アイテム一覧": "道具一览", "アイテムー覧": "道具一览", "アイテム-覧": "道具一览"}, "left")
    if not header:
        return "", []
    tabs = labels(readings, (20, 95, 188, 590), {
        "消費アイテム": "消耗道具", "プロデュースアイテム": "育成道具", "トレーニングチケット": "训练券",
        "特訓アイテム": "特训道具", "ガシャ関連アイテム": "招募道具", "記念アイテム": "纪念道具",
    }, control="action")
    if len({label.text for label in tabs}) < 2:
        return "", []
    if min(image.getpixel((305, 39))) < 220:
        return "", []

    for region, first, last, translated in (
        ((24, 178, 182, 250), "プロデュース", "アイテム", "育成道具"),
        ((24, 253, 182, 338), "トレーニング", "チケット", "训练券"),
        ((24, 419, 182, 504), "ガシャ関連", "アイテム", "招募道具"),
    ):
        if any(label.text == translated for label in tabs):
            continue
        parts = [(box, word) for box, word in readings if word in (first, last) and in_region(box, region)]
        if len(parts) == 2 and {word for _, word in parts} == {first, last}:
            tabs.append(joined_label([box for box, _ in parts], translated, "sidebar"))
        elif translated == "育成道具" and {label.text for label in tabs} >= {"消耗道具", "训练券", "特训道具"}:
            # The full-frame OCR misses this two-line tab on otherwise fully
            # identified native item layouts. Its known box excludes the border.
            tabs.append(Label((34, 187, 138, 51), translated, control="item_title"))

    output = header + tabs
    output += labels(readings, (281, 117, 1220, 675), {"所持数": "持有数"}, control="pill")
    output += labels(readings, (300, 116, 1221, 675), {
        "使う": "使用", "ガシャへ": "前往招募", "特訓へ": "前往特训", "トレーニングへ": "前往训练",
        "アイテム詳細": "道具详情",
    }, control="action")

    for left, right in ((266, 504), (508, 747), (752, 990), (995, 1233)):
        entries = [(box, text) for box, text in readings if in_region(box, (left, 119, right, 659))]
        for box, text in entries:
            if name := _item_name(text):
                output.append(Label(box, name, control="item_title"))
                continue
            if len(text) < 6:
                continue
            tails = [(other, suffix) for other, suffix in entries if 13 <= other[1] - box[1] <= 32 and _item_name(text + suffix)]
            if len(tails) == 1:
                tail, suffix = tails[0]
                output.append(joined_label([box, tail], _item_name(text + suffix), "item_title"))
    return "item_inventory", output


def labelled_menu_scene(readings, image):
    """Select a proven layout before translating any captions on it."""
    for read_scene in (_announcement_detail, _select_present):
        scene, result = read_scene(readings)
        if scene:
            return scene, result
    for read_scene in (_gift_box, _menu, _item_box, _announcements):
        scene, result = read_scene(readings, image)
        if scene:
            return scene, result
    return _login_reward(readings)
