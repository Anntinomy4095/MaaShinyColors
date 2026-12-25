"""283 Stage Show screens: how-to guide, lobby, ranking, record modal, and home member."""

import re

from agent.core.immersive_stage_effects import HANDS
from agent.core.immersive_ui_labels import Label, in_region, labels


_TITLE = (42, 7, 450, 70)
_PERIOD_DATE = re.compile(r"(\d{2}/\d{2})\s*(\d{2}:\d{2})まで")
_RANK = re.compile(r"([1-9][0-9]{0,2}(?:,[0-9]{3})*|[1-9][0-9]*)位")
_COUNT_CARDS = re.compile(r"(\d{1,3})枚")
_RATE_HOUR = re.compile(r"([0-9]{1,3}(?:,[0-9]{3})*)/時間")

HOWTO_TITLES = {
    "ショーの遊び方": "舞台秀玩法",
    "メンバーの編成": "成员编队",
    "シーズンと報酬": "赛季与奖励",
    "ショースキルと心得": "舞台秀技能与心得",
}
HOWTO_COPY = {
    # Page 1
    "ショーで勝って、ショーランキングの順位を上げよう": "在舞台秀中获胜，提升舞台秀排名！",
    "上の順位のライバルを": "选择排名更高的对手",
    "選んでショーに挑戦!": "挑战舞台秀！",
    "ステージごとのスコア勝負!": "逐舞台比拼分数！",
    "2ステージ先取で勝利する": "先赢2个舞台即获胜",
    "順位が入れ替わる!": "双方名次互换！",
    # Page 2
    "チャレンジメンバーとホームメンバーを編成しよう": "编成挑战成员与主场成员",
    "チャレンジメンバー": "挑战成员",
    "自分が挑戦するときに出場!": "主动挑战时出战！",
    "ホームメンバー": "主场成员",
    "挑戦されたときに出場!": "被他人挑战时出战！",
    # Page 3
    "順位を上げて、維持報酬とシーズン報酬を手に入れよう": "提升排名，领取维持奖励与赛季奖励",
    "順位に応じて1時間ごとに": "按排名每小时累积",
    "ショーコインがたまる!": "舞台秀硬币！",
    "シーズン終了時の順位で": "按赛季结束时的排名",
    "シーズン報酬がもらえる!": "发放赛季奖励！",
    "準備期間で": "准备期",
    "次のシーズンに備えよう!": "迎接下一赛季！",
    # Page 4
    "ステージアイドルは、283ステージショー専用のショースキルを持っています": "舞台偶像拥有283舞台秀专用的舞台秀技能",
    "ステージアイドルはさまざまな": "舞台偶像持有多种",
    "ショースキルを所持しています": "舞台秀技能",
    "条件を満たすと": "满足条件后",
    "ショー中に自動で発動!": "在舞台秀中自动发动！",
    "心得は283ステージと": "心得与283舞台",
    "同じように発動!": "一样照常发动！",
    "一部の心得は発動しません": "部分心得不会发动",
}


def _period_labels(readings, region=(365, 8, 700, 68)):
    out = []
    for box, word in readings:
        if not in_region(box, region):
            continue
        if word == "シーズン":
            out.append(Label(box, "赛季", control="item_title"))
        elif word == "期間":
            out.append(Label(box, "时间", control="item_title"))
        elif word == "まで":
            out.append(Label(box, "止", control="item_title"))
        elif m := _PERIOD_DATE.fullmatch(word):
            out.append(Label(box, f"{m[1]} {m[2]}前", control="item_title"))
    return out


def _howto(readings):
    title = labels(readings, (160, 65, 520, 130), HOWTO_TITLES, "left", "action")
    if not title:
        return "", []
    out = list(title) + _period_labels(readings)
    out += labels(readings, (120, 138, 1180, 292), HOWTO_COPY, control="item_title")
    out += labels(readings, (900, 488, 1160, 535), HOWTO_COPY, control="item_title")
    out += labels(readings, (390, 555, 890, 650), {"次へ": "下一页", "戻る": "返回", "閉じる": "关闭"}, control="action")
    return "stage283_show_howto", out


def _record_modal(readings):
    title = labels(readings, (520, 200, 760, 320), {"ショー記録": "舞台秀记录"}, control="action")
    empty = labels(readings, (470, 315, 810, 380), {"ショー記録がありません": "暂无舞台秀记录"}, control="item_title")
    if not (title and empty):
        return "", []
    close = labels(readings, (520, 440, 760, 540), {"閉じる": "关闭"}, control="action")
    return "stage283_show_record", title + empty + close


def _lobby_common(readings):
    out = list(_period_labels(readings))
    out += labels(readings, (860, 8, 1250, 70), {"ランキング": "排行榜", "ショップ": "商店"}, control="action")
    out += labels(readings, (30, 360, 455, 690), {
        "総ショー評価値": "总舞台秀评分", "総ショー評価值": "总舞台秀评分", "総ショ一評価値": "总舞台秀评分",
        "総ショ一評価值": "总舞台秀评分",
        "維持報酬": "维持奖励", "受取可能": "可领取", "受け取り": "领取", "受け取!": "领取",
        "残りショー回数": "剩余舞台秀次数", "増やす": "增加",
        "ショー記録": "舞台秀记录", "ホームメンバー": "主场成员", "ホームメンバ": "主场成员",
    }, control="action")
    out += labels(readings, (485, 105, 1225, 165), {
        "ショーに挑戦する相手を選択してください": "请选择要挑战的对手",
        "ライバルを更新": "刷新对手",
    }, control="action")
    out += labels(readings, (520, 492, 1235, 665), {
        "総ショー評価値": "总舞台秀评分", "総ショー評価值": "总舞台秀评分", "総ショ一評価値": "总舞台秀评分",
        "総ショ一評価值": "总舞台秀评分", "総ンョー評価値": "总舞台秀评分", "総ンョー評価值": "总舞台秀评分",
        "総フョ一評他値": "总舞台秀评分", "総フョ一評他值": "总舞台秀评分",
        "最多成立役": "最多达成牌型", "フォト枚数": "照片数", "フォ枚数": "照片数",
        **HANDS,
    }, control="item_title")
    for box, word in readings:
        if in_region(box, (300, 435, 450, 485)) and (m := _RATE_HOUR.fullmatch(word)):
            out.append(Label(box, f"{m[1]}/小时", control="item_title"))
        elif (in_region(box, (110, 72, 410, 162)) or in_region(box, (560, 180, 1220, 240))) and (m := _RANK.fullmatch(word)):
            out.append(Label(box, f"第{m[1]}名", control="item_title"))
        elif in_region(box, (650, 610, 1245, 665)) and (m := _COUNT_CARDS.fullmatch(word)):
            out.append(Label(box, f"{m[1]}张", control="item_title"))
    return out


def _lobby(readings):
    title = []
    for box, word in readings:
        if in_region(box, _TITLE) and word in ("283ステージショー", "283ステージショ", "283ステージショ-"):
            title.append(Label(box, "283舞台秀", "left", "action"))
            break
    prompt = labels(readings, (485, 105, 1020, 165), {"ショーに挑戦する相手を選択してください": "请选择要挑战的对手"})
    if not (title or (prompt and labels(readings, (30, 360, 220, 485), {"維持報酬": "维持奖励"}))):
        return "", []
    return "stage283_show_lobby", title + _lobby_common(readings)


def _ranking(readings):
    title = labels(readings, _TITLE, {"ショーランキング": "舞台秀排行"}, "left", "action")
    if not title:
        return "", []
    out = list(title)
    out += labels(readings, (15, 210, 200, 275), {"自分の順位へ": "定位我的排名"}, control="action")
    out += labels(readings, (275, 95, 470, 160), {"シーズン期間": "赛季时间"}, control="item_title")
    out += labels(readings, (660, 40, 1270, 90), {
        "※最新のランキング反映までに時間がかかる場合がございます": "※最新排名可能需要一段时间才能更新",
    }, "left", "fine_print")
    out += labels(readings, (925, 180, 1040, 695), {"最多役": "最多牌型", "枚数": "张数"}, control="item_title")
    for box, word in readings:
        if in_region(box, (1080, 195, 1185, 695)) and (m := _COUNT_CARDS.fullmatch(word)):
            out.append(Label(box, f"{m[1]}张", control="item_title"))
        # Skip giant decorative 1st/2nd/3rd stamps (h >= 85) and bare 位 next to oversized numerals.
        elif in_region(box, (240, 195, 480, 680)) and box[3] <= 70 and (m := _RANK.fullmatch(word)):
            out.append(Label(box, f"第{m[1]}名", control="item_title"))
    return "stage283_show_ranking", out


def _home_member(readings):
    heading = labels(readings, (130, 595, 440, 675), {"ホームメンバー": "主场成员"}, control="action")
    title = labels(readings, _TITLE, {"ホームメンバー": "主场成员", "チャレンジメンバー": "挑战成员"}, "left", "action")
    if not (heading or title):
        return "", []
    return "stage283_show_home_member", title + heading


def labelled_stage_show_scene(readings, image):
    """Identify and label 283 Stage Show screens while leaving player names/titles intact."""
    for finder in (_howto, _record_modal, _lobby, _ranking, _home_member):
        scene, out = finder(readings)
        if scene:
            return scene, out
    return "", []
