"""Fixed help, network error and story controls shared by several screens."""

import re

from agent.core.immersive_ui_labels import Label, in_region, labels


def _network_error(readings):
    heading = labels(readings, (397, 182, 552, 236), {"エラー": "错误"}, "left")
    if not heading:
        return []
    actions = labels(readings, (444, 438, 833, 504), {
        "再読み込み": "重新加载", "タイトルへ": "返回标题",
    }, control="action")
    message = labels(readings, (411, 273, 880, 320), {
        "通信中にエラーが発生しました。": "网络连接出错。",
    })
    if not message or {label.text for label in actions} != {"重新加载", "返回标题"}:
        return []
    retry = labels(readings, (409, 310, 873, 350), {
        "時間をおいてもう一度お試しください": "请稍后再试。",
        "時間をおいてもう一度お試しください。": "请稍后再试。",
    }, control="action")
    note = labels(readings, (376, 349, 914, 411), {
        "※再読み込みしてもバンダイナムココイン、フェザージュエル": "※重新加载不会重复扣除",
        "決済処理が多重に行われることはありません。": "万代南梦宫币或羽翼宝石。",
    })
    return heading + message + retry + (note if len(note) == 2 else []) + actions


def _first_help_page(readings):
    heading = labels(readings, (174, 67, 615, 129), {
        "ショップについて": "商店介绍", "トレーニングについて": "训练介绍",
    }, "left", "help_title")
    close = labels(readings, (567, 558, 717, 634), {"閉じる": "关闭"}, control="action")
    if len(heading) != 1 or not close:
        return "", []
    if heading[0].text == "商店介绍":
        body = labels(readings, (288, 145, 1000, 204), {
            "ショップには豊富なラインナップのアイテムがあります": "商店提供各类道具供你选购",
        }, control="action")
        return ("shop_help", heading + body + close) if body else ("", [])
    body = labels(readings, (184, 145, 1090, 204), {
        "「トレーニングチケット」を使って、サポートアイドルを強化しましょう": "使用训练券强化支援偶像",
    }, control="action")
    if not body:
        return "", []
    details = labels(readings, (182, 215, 1082, 262), {
        "トレチケを使ってレベルアップ": "使用训练券升级", "基礎能力がアップ": "提升基础能力",
    }, control="action")
    mental = {word for box, word in readings if in_region(box, (956, 386, 1066, 489))}
    if {"メン", "タル"} <= mental or "メンタル" in mental:
        # The lower line's OCR box overlaps the gold UP badge.
        details.append(Label((977, 405, 70, 77), "精神", control="action"))
    return "training_help", heading + body + details + close


def labelled_common_scene(readings, image):
    error = _network_error(readings)
    if error:
        return "network_error", error
    scene, help_page = _first_help_page(readings)
    if scene:
        return scene, help_page
    log = labels(readings, (1169, 422, 1264, 499), {"ログ": "记录"}, control="action")
    hide = labels(readings, (1169, 510, 1264, 592), {"非表示": "隐藏"}, control="action")
    if log and hide:
        speed = []
        for box, word in readings:
            if in_region(box, (1065, 619, 1164, 660)) and (match := re.fullmatch(r"早送り[×x](\d+)", word)):
                speed.append(Label(box, f"快进×{match[1]}", control="action"))
        return "story_controls", log + hide + speed
    return "", []
