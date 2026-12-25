"""Reviewed event dialogs, illustrated guides, reward tracks and event rankings."""

import re

from agent.core.immersive_ui_labels import Label, in_region, labels


def _event_dialog(readings):
    title = labels(readings, (396, 227, 864, 294), {
        "イベント累計報酬獲得": "活动累计奖励", "イベント累計ファン数報酬獲得": "活动累计粉丝奖励",
    }, "left")
    body = labels(readings, (392, 312, 888, 382), {
        "イベント累計報酬が受け取れます": "可以领取活动累计奖励了",
        "イベント累計ファン数報酬が受け取れます": "可以领取活动累计粉丝奖励了",
    })
    ok = labels(readings, (575, 393, 715, 465), {"OK": "确定"}, control="action")
    if title and body and ok:
        return "event_notice", title + body + ok

    title = labels(readings, (398, 74, 829, 197), {
        "累計ファン数達成報酬": "累计粉丝奖励", "ミッション達成累積報酬": "累计完成任务奖励",
    }, "left")
    sent = labels(readings, (365, 159, 915, 278), {
        f"以下のアイテムがプレゼント{box}に送られました": "以下道具已送至礼物箱" for box in ("BOX", "B0X")
    })
    ok = labels(readings, (575, 481, 715, 621), {"OK": "确定"}, control="action")
    if title and sent and ok:
        items = {"トラブル守り": "防失误护符", "ヒーリングフルーツタルト": "恢复水果挞",
                 "ゴールドトレーニングチケット": "金级训练券", "シルバートレーニングチケット": "银级训练券",
                 "ブロンズトレーニングチケット": "铜级训练券", "フェザージュエル": "羽翼宝石"}
        for box, text in readings:
            if in_region(box, (493, 257, 891, 481)) and (m := re.fullmatch(r"(.+)[x×X](\d+)", text)):
                if m[1] in items:
                    sent.append(Label(box, f"{items[m[1]]} ×{m[2]}", "left"))
        return "event_receipt", title + sent + ok

    play = labels(readings, (396, 192, 806, 263), {"シナリオ再生確認": "确认播放剧情"}, "left")
    actions = labels(readings, (433, 422, 849, 501), {"キャンセル": "取消", "再生する": "播放"}, control="action")
    if play and len(actions) == 2:
        prompt = labels(readings, (380, 268, 881, 417), {
            "オープニング": "序章", "照らされる": "沐浴在光中", "を再生しますか?": "要播放这段剧情吗？",
        })
        return "event_play_confirm", play + prompt + actions
    return "", []


def _event_help(readings):
    title = labels(readings, (179, 64, 902, 136), {
        "今回のシナリオイベントについて": "本期剧情活动", "プロデューサーズカップについて": "制作人杯玩法",
    }, "left", "help_title")
    close = labels(readings, (554, 558, 722, 631), {"閉じる": "关闭"}, control="action")
    if not title or not close:
        return "", []
    body = labels(readings, (91, 152, 854, 535), {
        "いくっものステージと今を重ねていくたびに": "每一次登台，每一个此刻，",
        "いくつものステージと今を重ねていくたびに": "每一次登台，每一个此刻，",
        "ふたりは『シーズ』になっていく": "都让两人更像真正的「SHHis」。",
        "シーズの当たり前は輝き続け、": "SHHis 的日常依旧闪耀，",
        "その眩しさに目をくらませる暇もない": "两人却连为之目眩的片刻都没有。",
        "瞳が目指すもの、": "循着目光所向，", "突き動かされるものに従って": "听从内心的驱使，",
        "ふたりは進む、進み続ける": "两人向前走去，脚步不停。",
        "各アイドルごとに獲得ファン数をランキングで競う": "每位偶像按新增粉丝数单独排名",
        "「プロデューサーズカップ」が開催!": "「制作人杯」正式开赛！",
        "ランキング入賞で様々な報酬をGET!": "进入榜单即可获得多种奖励！",
        "さらに、ランキング上位入賞で「イベント限定称号」獲得!": "名列前茅还可获得活动限定称号！",
        "開催期間": "活动时间",
    }, control="action")
    return "event_help", title + body + close


def _event_page(readings, image):
    # The illustration remains visible behind several different foreground dialogs.
    if min(image.getpixel((38, 639))) < 190:
        return "", []
    play = labels(readings, (1104, 611, 1264, 669), {"プロデュス": "育成", "プロデュース": "育成"}, control="action")
    if not play:
        return "", []
    ranking = labels(readings, (390, 20, 743, 86), {
        "アイドルランキングー覧": "偶像排行榜", "アイドルランキング一覧": "偶像排行榜",
    }, "left", "action")
    if ranking and labels(readings, (50, 354, 252, 411), {"累計ファン数報酬": "累计粉丝奖励"}):
        body = labels(readings, (34, 202, 360, 495), {
            "開催期間": "活动时间", "報酬配布": "发放奖励", "次の報酬": "下个奖励",
            "累計ファン数報酬": "累计粉丝奖励", "詳細": "详情", "約束のトワレ": "约定淡香水",
            "お休み時間設定": "设置休息时间",
        }, control="action")
        body += labels(readings, (739, 26, 1257, 80), {
            f"※最新のランキング反映までに時{kanji}がかかる場合があります": "※排行榜更新可能有延迟" for kanji in ("間", "問")
        }, "left", "item_title")
        body += labels(readings, (144, 592, 466, 695), {
            "プロデュースや営業でファンを": "通过育成和营业", "集めてアイドル別ランキング": "积累粉丝，争取登上",
            "入賞を目指そう!": "偶像排行榜！",
        })
        for left, width, source, target in (
            (512, 105, "イベント", "活动详情"), (666, 99, "遊び方", "玩法"),
            (808, 115, "ランキング", "排名奖励"),
        ):
            if any(t == source and in_region(b, (left, 633, left + width, 690)) for b, t in readings):
                body.append(Label((left, 638, width, 52), target, control="event_tile"))
        body += labels(readings, (950, 604, 1076, 698), {
            "営業完了まで": "营业剩余", "営業": "营业",
        }, control="item_title")
        body += labels(readings, (405, 123, 1228, 516), {"圏外": "未上榜", "图外": "未上榜"})
        scene = "event_ranking"
    else:
        story = labels(readings, (51, 338, 218, 395), {"イベントコミュ": "活动剧情"}, control="action")
        reward = labels(readings, (872, 370, 1159, 425), {"達成数に応じて報酬GET": "按完成数领取奖励"}, control="action")
        if not story or not reward:
            return "", []
        body = story + reward + labels(readings, (16, 214, 327, 583), {
            "遊び方": "玩法", "報酬アイドル": "奖励偶像", "一覧": "一览", "オープニング": "序章",
            "照らされる": "沐浴在光中",
        }, control="action")
        if any(t == "覧" and in_region(b, (260, 343, 315, 392)) for b, t in readings):
            body.append(Label((249, 354, 57, 31), "一览", control="action"))
        body += labels(readings, (1162, 370, 1251, 426), {"詳細": "详情"}, control="action")
        body += [Label((826, 651, 73, 37), "活动商店", control="event_tile"),
                 Label((972, 651, 84, 37), "活动任务", control="event_tile")]
        for box, word in readings:
            if in_region(box, (850, 325, 1248, 376)) and (m := re.fullmatch(r"あとミッション(\d+)個達成で報酬GET!!", word)):
                body.append(Label(box, f"再完成{m[1]}个任务即可领奖！", control="action"))
            if in_region(box, (842, 486, 1264, 518)) and word == "5個達成10個達成15個達成20個達成32個達成38個達成":
                # Only replace the suffix, retaining every coloured milestone numeral.
                body.extend(Label((x, 496, 44, 19), "项达成", control="event_tile")
                            for x in (867, 935, 1002, 1072, 1140, 1210))
        scene = "event_story"
    for box, word in readings:
        if in_region(box, (18, 172, 362, 287)) and (m := re.fullmatch(r"(開催期限)?(\d{1,2}/\d{1,2})(\d\d:\d\d)(まで|から)", word)):
            prefix = "活动至 " if m[1] else ""
            suffix = "" if m[1] else ("止" if m[4] == "まで" else "起")
            area = (33, 182, 278, 28) if m[1] else box
            body.append(Label(area, f"{prefix}{m[2]} {m[3]}{suffix}", control="event_deadline" if m[1] else "item_title"))
        elif in_region(box, (140, 484, 336, 533)) and re.fullmatch(r"あと[\d,]+", word):
            body.append(Label((173, 500, 34, 23), "还差", control="item_title"))
        elif in_region(box, (949, 625, 1265, 718)) and (m := re.fullmatch(r"あと(\d\d:\d\d)", word)):
            body.append(Label((box[0], box[1], 33, box[3]), "剩", control="item_title"))
    return scene, ranking + body + play


def labelled_event_scene(readings, image):
    for finder in (_event_dialog, _event_help):
        scene, translated = finder(readings)
        if scene:
            return scene, translated
    return _event_page(readings, image)
