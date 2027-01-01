"""283 Stage auto run: click targets proven on one frame (read-only; no capture, no input).

``read_targets(frame, read, state)`` looks at the 1280x720 RGB frame the worker already classified (``state`` is the
worker's per-frame state: screen, battle, session, ...) and returns the page, the buttons that are visibly there
with positive evidence (an OCR text anchor in a fixed box, a selection colour) and the few numbers the planner needs
(experience, mental, offer costs). A button that is not proven on this frame is simply absent; the planner
(agent/core/stage283_auto.py) never taps an absent button. Boxes were measured on the 2026-12-18 recording
 and are returned as [x, y, w, h] canvas boxes.
"""
from __future__ import annotations

import re
import unicodedata

import numpy as np

CANVAS = (1280, 720)
TEXT_SCORE = 0.8

# (x0, y0, x1, y1)
BOX_HEADER = (66, 14, 300, 56)
BOX_LOADING = (830, 655, 1140, 708)        # 「Now Loading」 bottom right
BOX_TOP_EXP = (905, 22, 1050, 55)          # ゲームTOP experience
BOX_TOP_MENTAL = (1100, 25, 1250, 55)      # ゲームTOP mental n/500
BOX_BOARD_TITLE = (285, 98, 520, 150)
BOX_BOARD_LEFT = (320, 525, 500, 585)      # スキップ / ステージ開始
BOX_BOARD_RIGHT = (530, 525, 715, 585)     # 自主練へ / ステージ効果変更
BOX_REROLL_TEXT = (540, 526, 712, 556)     # 「ステージ効果変更」 line; the button's EXP cost below (100, +50 per reroll, 12-19)
BOX_REROLL_COST = (592, 554, 700, 584)
BOX_BOARD_CENTRE = (430, 525, 610, 585)    # レッスン開始 / 予定を開始
LESSON_TABS = {"Vo": (270, 405, 445, 505), "Da": (445, 405, 610, 505), "Vi": (615, 405, 785, 505)}
LESSON_TICKS = {attr: (box[2] - 45, 410, box[2], 450) for attr, box in LESSON_TABS.items()}   # ✓ on the top right corner
PLAN_CARDS = {"add": (222, 160, 372, 390), "delete": (378, 160, 528, 390), "eigyo": (534, 160, 686, 390),
              "rest": (690, 160, 842, 390)}
PLAN_TICKS = {key: (box[2] - 30, 172, box[2] + 8, 210) for key, box in PLAN_CARDS.items()}
PLAN_LABELS = {"add": (230, 330, 365, 370), "delete": (385, 330, 520, 370), "eigyo": (540, 330, 680, 370),
               "rest": (697, 330, 835, 370)}
PLAN_TEXT = {"add": "フォトカード追加", "delete": "フォトカード削除", "eigyo": "営業", "rest": "休憩"}
# 営業 selection page
BOX_EIGYO_TITLE = (60, 40, 800, 95)
EIGYO_CARDS = ((50, 95, 420, 610), (435, 95, 800, 610), (815, 95, 1180, 610))
EIGYO_FRAMES = tuple((x, 260, x + 8, 570) for x in (48, 430, 812))   # left line of the pink frame, outside the artwork
EIGYO_NAMES = ((60, 140, 410, 180), (440, 140, 790, 180), (830, 140, 1170, 180))
EIGYO_COST_X = ((270, 335), (655, 720), (1035, 1100))   # 消費メンタル / 獲得経験 values
EIGYO_COST_Y, EIGYO_EXP_Y = (500, 535), (540, 575)
BOX_EIGYO_GO = (625, 630, 805, 690)
# 自主練
BOX_JISHUREN_EXP = (1140, 18, 1255, 62)
BOX_JISHUREN_QUIT = (20, 625, 205, 700)
BOX_RELOAD = (1070, 625, 1250, 670)
BOX_RELOAD_COST = (1090, 665, 1230, 695)
OFFER_ROWS_Y = (200, 345, 490)             # ★ / ★★ / ★★★ rows (ball centres)
OFFER_X = (905, 1235)
OFFER_W_PLAIN, OFFER_W_SELECTED = (70, 82), (84, 95)   # the selected card carries a check mark on its right
# battle buttons
BOX_CONFIRM = (465, 628, 655, 688)
BOX_CHANGE = (710, 632, 900, 688)
BOX_ZONE = (222, 630, 398, 688)
BOX_ZONE_TEXT = (226, 634, 335, 664)   # 「ゾーン1.5倍」 line only (the whole button read 「一15倍2000」, live 12-19)
# result / entry / formation / dialogs
BOX_RESULT_OK = (1110, 645, 1240, 695)
# Run end (live 2026-12-19): 総合評価 → pink 「ステージアイドル誕生」 → 誕生 page (グループ1-3, 実績, OK) → 283ステージ top
BOX_END_BIRTH = (1075, 625, 1260, 702)
BOX_END_BIRTH_TOP = (1080, 630, 1255, 668)   # first line of the two-line button
BOX_END_TITLE = (60, 14, 330, 60)
BOX_END_OK = (1085, 630, 1265, 705)
BOX_NEXT = (1100, 640, 1260, 690)          # ステージ選択 次へ, ユニット編成 決定
# ステージ選択 with an event stage (live 2027-01-01): 「1 / 2」, 「期間限定イベント」 over the card, its text and the white arrows,
# which swing ~10 px (right 925-988, left mirrored at 283-343, y 315-395)
BOX_STAGE_PAGE = (322, 95, 425, 125)
BOX_STAGE_LIMITED = (740, 110, 912, 135)
BOX_STAGE_EVENT_TEXT = (343, 505, 690, 534)   # 「心得『繋がる心』を習得した状態で」
BOX_STAGE_PLAIN_TEXT = (343, 518, 700, 546)   # 「自分だけのステージアイドルを育成！」
BOX_STAGE_PAGE_NEXT = (945, 335, 975, 375)
BOX_STAGE_PAGE_PREV = (300, 335, 330, 375)
BOX_SLOT_P = (26, 413, 101, 488)             # 283 ユニット編成 P card entry (S01 captures-20261221-111312Z)
BOX_SLOT_S = {                               # 283 ユニット編成 S1..S4 card entries (S02 captures-20261221-111312Z)
    "S1": (604, 220, 683, 299),
    "S2": (604, 321, 683, 400),
    "S3": (604, 422, 683, 501),
    "S4": (604, 523, 683, 602),
}
BOX_PICKER_TITLE = (50, 10, 420, 62)         # プロデュースアイドル編成 / サポートアイドル編成
BOX_PICKER_BACK = (26, 636, 92, 690)         # picker back arrow (S01/S02 (59, 663))
BOX_PICKER_FILTER = (760, 105, 925, 155)     # 絞り込み / 絞り込みON
# 絞り込み popup (captures-20261221-111312Z frames 105-148; same popup as training_filter)
from agent.core.stage283_screen import BOX_FILTER_TITLE  # noqa: E402
BOX_FILTER_COUNT = (1062, 42, 1126, 82)
BOX_FILTER_CONTENT = (160, 112, 1110, 578)
BOX_PICKER_SORT = (970, 105, 1130, 155)      # 並び替え
BOX_TEAM_CONFIRM_OK = (665, 460, 830, 518)      # 同一アイドル 確認 OK (S07 frame 139, band 169-229)
BOX_TEAM_CONFIRM_BODY = (360, 310, 920, 345)    # 「ユニット内の同一のアイドルが外れてしまいますが」
BOX_PICKER_SCROLL = (270, 430, 400, 470)     # wheel scroll rect inside idol_list grid
BOX_PRODUCE_ANCHOR = (190, 455, 590, 495)  # 283ステージ: 「ステージアイドルを育成します！」 under the プロデュース card
BOX_PRODUCE_CARD = (200, 250, 580, 450)
UNIT_TAB_X0, UNIT_TAB_STEP, UNIT_TAB_W, UNIT_TAB_Y = 20.0, 112.2, 110, (85, 125)
BOX_ROUTE_TITLE = (140, 30, 1140, 85)      # ステージ内容選択
ROUTE_TABS = ((350, 105, 580, 160), (600, 105, 830, 160), (860, 105, 1090, 160))
BOX_ROUTE_DECIDE = (655, 605, 840, 665)
ROUTE_CELL_X = ((361, 567), (614, 820), (871, 1077))      # effect cells, one column per SELECT (12-18 recording, t=10 s)
ROUTE_CELL_Y = ((184, 245), (257, 319), (330, 392), (403, 465))   # シーズン1-4
BOX_ROUTE_DETAIL = (295, 522, 1115, 566)   # 効果詳細 of the outlined cell
# 誕生 page (live 2026-12-19): グループ1-3 pills with a checkbox on the right of each (unchecked: pale grey-blue)
END_GROUP_PILLS = {1: (425, 18, 570, 76), 2: (574, 18, 720, 76), 3: (723, 18, 868, 76)}
END_GROUP_CHECKS = {1: (519, 28, 562, 72), 2: (668, 28, 712, 72), 3: (817, 28, 860, 72)}
BOX_TIP_TITLE = (330, 95, 1130, 165)   # one-time tip in a speech bubble, e.g. 「メンタルが0になった時は……」 (12-19)
BOX_TIP_CLOSE = (545, 570, 735, 628)
BOX_INSIGHT_CLOSE = (555, 452, 725, 512)      # 心得詳細 閉じる (12-18 recording, t=1040 s)
BOX_POPUP_CLOSE_LOW = (545, 615, 735, 690)  # untitled result popup (営業) 閉じる
BOX_SUPPORT_CLOSE = (450, 542, 612, 600)     # サポートアイドル詳細 閉じる (440-625 x 536-607) and スキル発動 (658-834), 2026-12-02
BOX_SUPPORT_FIRE = (665, 542, 828, 600)
BOX_RESUME_TITLE = (440, 30, 840, 80)        # 「プロデュース再開」 on the 283ステージ page with a run in progress (live 2026-12-19)
BOX_RESUME_GO = (755, 605, 935, 668)         # 再開 (pink, right); 終了 / キャンセル are never tapped
BOX_EXTRA_EIGYO_TITLE = (420, 95, 860, 170)   # 「追加営業が発生！」 after the 営業 result (live 2026-12-19)
BOX_EXTRA_EIGYO_SKIP = (445, 545, 625, 612)   # 見送る (left)
BOX_EXTRA_EIGYO_GO = (655, 545, 840, 612)     # 追加営業へ (right, pink); in-run メンタル only
BOX_ERROR_TITLE = (390, 155, 620, 215)        # white エラー dialog title (live 2026-12-20)
BOX_ERROR_RELOAD = (555, 470, 725, 548)       # middle pink 再読み込み button (bbox 559..739 x 491..545)
# card_pick (フォトカード追加 / 削除; measured on captures-20261202-105152Z/frame-000261/290/295)
CARD_PICK_X = (258, 415, 573, 730, 888)
CARD_PICK_Y = (140, 342)
CARD_PICK_W, CARD_PICK_H = 127, 177
BOX_CARD_PICK_TITLE_1 = (240, 10, 1040, 72)
BOX_CARD_PICK_TITLE_2 = (300, 64, 980, 126)
BOX_CARD_PICK_CANCEL = (432, 622, 610, 692)
BOX_CARD_PICK_CONFIRM = (632, 622, 855, 692)
BOX_CARD_PICK_CONFIRM_LABEL = (642, 632, 775, 682)


def xywh(box) -> list[int]:
    x0, y0, x1, y1 = box
    return [int(x0), int(y0), int(x1 - x0), int(y1 - y0)]


def norm(text: str) -> str:
    """NFKC without spaces; OCR look-alikes folded (决→決, 体→休, 效→効, 一/－→ー)."""
    text = "".join(unicodedata.normalize("NFKC", text or "").split())
    return text.translate(str.maketrans({"决": "決", "体": "休", "效": "効", "一": "ー", "-": "ー", "−": "ー"}))


def _crop(frame, box):
    x0, y0, x1, y1 = box
    return np.ascontiguousarray(frame[y0:y1, x0:x1])


def text(read, frame, box, min_score: float = TEXT_SCORE) -> str:
    """The one line in ``box`` (normalised), or '' unless exactly one line is read with ``min_score``."""
    lines = [(t, s) for t, s in read(_crop(frame, box)) if t and t.strip()]
    if len(lines) != 1 or lines[0][1] < min_score:
        return ""
    return norm(lines[0][0])


def number(read, frame, box, min_score: float = 0.9) -> int | None:
    value = text(read, frame, box, min_score)
    return int(value.replace(",", "")) if re.fullmatch(r"[0-9][0-9,]*", value) else None


def pink(frame, box) -> float:
    px = _crop(frame, box).reshape(-1, 3).astype(np.int16)
    return float(((px[:, 0] > 200) & (px[:, 1] < 120) & (px[:, 2] > 110)).mean()) if len(px) else 0.0


def chosen_one(frame, marks: dict, least: float = 0.2):
    """The key whose mark box (tick or frame line, never the label or the artwork) is pink; None unless exactly one is.
    Pink share there: 0.31-1.0 chosen, 0-0.01 otherwise. The label 「Vo.」 itself is pink (issue 20261231-173438)."""
    found = [key for key, box in marks.items() if pink(frame, box) >= least]
    return found[0] if len(found) == 1 else None


def blue(frame, box) -> float:
    px = _crop(frame, box).reshape(-1, 3).astype(np.int16)
    return float(((px[:, 2] > 150) & (px[:, 0] < 140) & (px[:, 2] - px[:, 0] > 50)).mean()) if len(px) else 0.0


def loading(frame, read) -> bool:
    return "Loading" in text(read, frame, BOX_LOADING, 0.6)


def _button(read, frame, box, *words, min_score: float = 0.6) -> list[int] | None:
    seen = text(read, frame, box, min_score)
    return xywh(box) if seen and any(word in seen for word in words) else None


def _top_bar(read, frame) -> tuple[int | None, int | None]:
    exp = number(read, frame, BOX_TOP_EXP)
    mental = text(read, frame, BOX_TOP_MENTAL, 0.9)
    match = re.fullmatch(r"([0-9]{1,4})/([0-9]{2,4})", mental)
    value = int(match[1]) if match and int(match[1]) <= int(match[2]) else None
    return exp, value


# ---------------------------------------------------------------- per page

def _week_board(frame, read, out: dict) -> None:
    title = text(read, frame, BOX_BOARD_TITLE)
    out["exp"], out["mental"] = _top_bar(read, frame)
    buttons = out["buttons"]
    if title.startswith("レッスン"):
        out["page"] = "board_lesson"
        # The positions are fixed: the title and one tick are enough, an unread label does not hold the page.
        selected = chosen_one(frame, LESSON_TICKS)
        if selected or all(text(read, frame, (box[0] + 5, box[1] + 25, box[2] - 5, box[3] - 5), 0.6).lower()
                           .startswith(attr.lower()) for attr, box in LESSON_TABS.items()):
            for attr, box in LESSON_TABS.items():
                buttons["tab_" + attr] = xywh((box[0] + 10, box[1] + 20, box[2] - 10, box[3] - 10))
            out["selected"] = selected
        start = _button(read, frame, BOX_BOARD_CENTRE, "レッスン開始")
        if start:
            buttons["start"] = start
    elif title.startswith("予定を選択"):
        out["page"] = "board_plan"
        selected = chosen_one(frame, PLAN_TICKS)
        if selected or all(PLAN_TEXT[key] in text(read, frame, PLAN_LABELS[key], 0.6) for key in PLAN_CARDS):
            for key, box in PLAN_CARDS.items():
                buttons["plan_" + key] = xywh((box[0] + 15, box[1] + 30, box[2] - 15, box[3] - 20))
            out["selected"] = selected
        start = _button(read, frame, BOX_BOARD_CENTRE, "予定を開始")
        if start:
            buttons["start"] = start
    elif title.startswith("自主練"):
        out["page"] = "board_jishuren"
        for name, box, word in (("skip", BOX_BOARD_LEFT, "スキップ"), ("enter", BOX_BOARD_RIGHT, "自主練へ")):
            found = _button(read, frame, box, word)
            if found:
                buttons[name] = found
    elif title.startswith("ステージ"):
        out["page"] = "board_stage"
        start = _button(read, frame, BOX_BOARD_LEFT, "ステージ開始")
        if start:
            buttons["start"] = start
        if "効果変更" in text(read, frame, BOX_REROLL_TEXT, 0.6):
            buttons["reroll"] = xywh(BOX_BOARD_RIGHT)
            out["reroll_cost"] = number(read, frame, BOX_REROLL_COST)


def offers(frame) -> list[dict]:
    """自主練 心得 offers, rows top to bottom and left to right: [{index, row, box, selected}]."""
    found = []
    x_lo, x_hi = OFFER_X
    for row, cy in enumerate(OFFER_ROWS_Y):
        band = frame[cy - 30:cy + 28, x_lo:x_hi].astype(np.int16)
        background = (band.min(axis=2) > 225) & ((band.max(axis=2) - band.min(axis=2)) < 16)
        columns = np.flatnonzero((~background).mean(axis=0) > 0.2)
        runs = []
        for x in columns:
            if runs and x - runs[-1][1] <= 12:
                runs[-1][1] = x
            else:
                runs.append([x, x])
        for start, end in runs:
            width = end - start
            plain = OFFER_W_PLAIN[0] <= width <= OFFER_W_PLAIN[1]
            selected = OFFER_W_SELECTED[0] <= width <= OFFER_W_SELECTED[1]
            if not (plain or selected) or x_lo + end >= x_hi - 2:
                continue
            # The selected card is drawn slightly larger with a check mark; its run centre still matches the card.
            left = x_lo + int(round((start + end) / 2)) - 38
            found.append({"row": row, "box": [left, cy - 32, 77, 87], "selected": bool(selected)})
    for index, item in enumerate(found):
        item["index"] = index
    return found


def learn_button(frame, read, offer: dict) -> tuple[list[int] | None, int | None]:
    """The 習得する pill under the selected offer: (box while it is orange, cost). With full slots the pill is greyed
    out but still shows the cost (12-18 recording, live 2026-12-20)."""
    left, top = offer["box"][0], offer["box"][1]
    pill = (max(0, left - 25), top + 62, min(1279, left + 105), top + 118)
    label = text(read, frame, (pill[0], pill[1], pill[2], pill[1] + 32), 0.8)
    if "習得" not in label:
        return None, None
    px = _crop(frame, pill).reshape(-1, 3).astype(np.int16)
    orange = ((px[:, 0] > 225) & (px[:, 1] > 110) & (px[:, 1] < 200) & (px[:, 2] < 120)).mean() if len(px) else 0
    cost = number(read, frame, (pill[0] + 15, pill[1] + 28, pill[2] - 15, pill[3] - 4))
    return (xywh((pill[0], pill[1], pill[2], pill[1] + 34)) if orange >= 0.25 else None), cost


OWNED_X0, OWNED_STEP = 95, 112.4   # 所持心得 card centres, left-aligned (12-18 recording, 12-20 live)
OWNED_COLS, OWNED_ROW_STEP = 5, 158
OWNED_MAX = 6    # the event stage gives one 心得 more: 6/6, the sixth on a second row (live 2027-01-02)
LOCKED_MAX = 170    # label of a card that cannot be forgotten (dimmed, 「Ev.」, 【忘れる】不可): 124, others >= 247


def owned_centre(index: int) -> int:
    return int(round(OWNED_X0 + OWNED_STEP * (index % OWNED_COLS)))


def owned_dy(index: int) -> int:
    return OWNED_ROW_STEP * (index // OWNED_COLS)


def owned_card_box(index: int) -> tuple:
    cx, dy = owned_centre(index), owned_dy(index)
    return (cx - 40, 200 + dy, cx + 40, 300 + dy)


def forget_pill_box(index: int) -> tuple:
    """The blue 忘れる pill (label over the refund) under a selected owned 心得."""
    cx, dy = owned_centre(index), owned_dy(index)
    return (cx - 62, 278 + dy, cx + 62, 330 + dy)


def forget_label_box(index: int) -> tuple:
    cx, dy = owned_centre(index), owned_dy(index)
    return (cx - 55, 278 + dy, cx + 55, 305 + dy)


def locked_owned(frame) -> list[int]:
    """Held 心得 the game does not let go (the one an event stage starts with). A dimmed page names none."""
    out = []
    for i in range(OWNED_MAX):
        cx, dy = owned_centre(i), owned_dy(i)
        label = _crop(frame, (cx - 12, 283 + dy, cx + 38, 298 + dy))
        if label.size and np.percentile(label.max(axis=2), 90) < LOCKED_MAX:
            out.append(i)
    return out if len(out) < 3 else []


def _pill_blue(frame, box) -> float:
    px = _crop(frame, box).reshape(-1, 3).astype(np.int16)
    return float(((px[:, 2] > 200) & (px[:, 0] < 120) & (px[:, 2] - px[:, 0] > 90)).mean()) if len(px) else 0.0


def selected_owned(frame, read) -> int | None:
    chosen = [i for i in range(OWNED_MAX) if _pill_blue(frame, forget_pill_box(i)) >= 0.3
              and "忘れる" in text(read, frame, forget_label_box(i), 0.8)]
    return chosen[0] if len(chosen) == 1 else None


def _owned(frame, read, out: dict) -> None:
    """The selected owned 心得 (its 忘れる pill and refund); unselected cards show the refund on their label."""
    out["owned_locked"] = locked_owned(frame)
    index = out["owned_selected"] = selected_owned(frame, read)
    if index is not None:
        cx, dy = owned_centre(index), owned_dy(index)
        out["buttons"]["forget"] = xywh(forget_pill_box(index))
        out["forget_refund"] = number(read, frame, (cx - 40, 303 + dy, cx + 40, 326 + dy), 0.8)


def _jishuren(frame, read, out: dict) -> None:
    out["page"] = "jishuren"
    out["exp"] = number(read, frame, BOX_JISHUREN_EXP, 0.8)
    buttons = out["buttons"]
    quit_ = _button(read, frame, BOX_JISHUREN_QUIT, "自主練をやめる")
    if quit_:
        buttons["quit"] = quit_
    reload_ = _button(read, frame, BOX_RELOAD, "ロード")   # OCR may drop the リ (live 2026-12-20)
    if reload_:
        buttons["reload"] = xywh((BOX_RELOAD[0], BOX_RELOAD[1], BOX_RELOAD[2], BOX_RELOAD_COST[3]))
        out["reload_cost"] = number(read, frame, BOX_RELOAD_COST)
    items = offers(frame)
    selected = [item for item in items if item["selected"]]
    if len(selected) > 1:
        items = []   # two check marks cannot both be true: no offers rather than a guess
    for item in items:
        item["cost"] = None
        if item["selected"]:
            box, cost = learn_button(frame, read, item)
            if box:
                buttons["learn"] = box
            item["cost"] = cost
        else:
            left, top = item["box"][0], item["box"][1]
            item["cost"] = number(read, frame, (left + 22, top + 66, left + 77, top + 87), 0.8)
    out["offers"] = items
    _owned(frame, read, out)


def _popup(frame, read, out: dict) -> None:
    from agent.core import stage283_read as reader

    out["page"] = "popup"
    if "プロデュース再開" in text(read, frame, BOX_RESUME_TITLE, 0.6):
        out["title"] = "プロデュース再開"
        go = _button(read, frame, BOX_RESUME_GO, "再開")
        if go:
            out["buttons"]["resume"] = go
        return
    band = reader.dialog_title_band(frame)
    title = norm(reader.read_dialog_title(frame, read) or "") if band else ""
    out["title"] = title or None
    buttons = out["buttons"]
    if title.startswith("絞り込") or band is None and text(read, frame, BOX_FILTER_TITLE, 0.6).startswith("絞り込"):
        out.update(title="絞り込み", filter_count=number(read, frame, BOX_FILTER_COUNT, 0.8))
        return
    if band is None:
        if "エラー" in text(read, frame, BOX_ERROR_TITLE, 0.6):
            out["title"] = "エラー"
            reload_btn = _button(read, frame, BOX_ERROR_RELOAD, "再読み込み")
            if reload_btn and pink(frame, BOX_ERROR_RELOAD) >= 0.25:
                buttons["reload"] = reload_btn
            return
        if "追加営業" in text(read, frame, BOX_EXTRA_EIGYO_TITLE, 0.5):
            out["title"] = "追加営業"
            skip = _button(read, frame, BOX_EXTRA_EIGYO_SKIP, "見送る", "見送")
            if skip:
                buttons["skip"] = skip
            go = _button(read, frame, BOX_EXTRA_EIGYO_GO, "追加営業")
            if go:
                buttons["go"] = go
            return
        tip = _button(read, frame, BOX_TIP_CLOSE, "閉じる")
        if tip:
            out["title"] = norm(text(read, frame, BOX_TIP_TITLE, 0.5)) or None
            out["tip"] = True
            buttons["close"] = tip
            return
        close = _button(read, frame, BOX_POPUP_CLOSE_LOW, "閉じる")
        if close:
            buttons["close"] = close
            out["work_report"] = (text(read, frame, (320, 8, 849, 90), 0.6) == "WORKREPORT"
                                  and text(read, frame, (610, 458, 735, 510), 0.6) == "メンタル"
                                  and text(read, frame, (610, 510, 735, 565), 0.6) == "経験")
        return
    top = band[0]
    if title == "使用確認":
        out["body"] = text(read, frame, (380, top + 111, 900, top + 156), 0.8)
        before = number(read, frame, (580, top + 216, 660, top + 256), 0.95)
        after = number(read, frame, (720, top + 216, 800, top + 256), 0.95)
        out["stamina"] = {"before": before, "after": after}
        start = (655, top + 356, 840, top + 426)
        if pink(frame, start) >= 0.3 and text(read, frame, start, 0.6).startswith("プロ"):
            buttons["start"] = xywh(start)
        return
    if title in ("フォトカード追加確認", "フォトカード削除確認"):
        line1 = text(read, frame, (360, top + 120, 920, top + 158), 0.7)
        line2 = text(read, frame, (360, top + 158, 920, top + 195), 0.7)
        out["body"] = " ".join(s for s in (line1, line2) if s)
        ok_box = (665, top + 292, 830, top + 350)
        if pink(frame, ok_box) >= 0.25:
            found = _button(read, frame, ok_box, "OK")
            if found:
                buttons["ok"] = found
        cancel = _button(read, frame, (435, top + 280, 630, top + 362), "キャンセル")
        if cancel:
            buttons["cancel"] = cancel
        return
    if title == "サポートアイドル詳細":      # opened by a tap on a portrait of the battle
        close = _button(read, frame, BOX_SUPPORT_CLOSE, "閉じる")
        if close:
            buttons["close"] = close
        out["support"] = reader.read_support_detail(frame, read)
        if (out["support"] or {}).get("ready") and pink(frame, BOX_SUPPORT_FIRE) >= 0.3:
            fire = _button(read, frame, BOX_SUPPORT_FIRE, "スキル発動")
            if fire:
                buttons["fire"] = fire
        return
    if title == "心得詳細":      # opened by a tap on a 心得 of the battle bar
        close = _button(read, frame, BOX_INSIGHT_CLOSE, "閉じる")
        if close:
            buttons["close"] = close
        return
    out["body"] = text(read, frame, (450, top + 89, 830, top + 149), 0.8)
    if title == "確認" and not re.search(r"同[一ー]のアイドル", out["body"]):
        wide_body = text(read, frame, (360, top + 80, 920, top + 190), 0.6)
        if re.search(r"同[一ー]のアイドル", wide_body):
            out["body"] = wide_body
    for name, box, word in (("close", (555, top + 205, 725, top + 260), "閉じる"),
                            ("ok", (665, top + 205, 830, top + 260), "OK"),
                            ("cancel", (450, top + 205, 615, top + 260), "キャンセル")):
        found = _button(read, frame, box, word)
        if found:
            buttons[name] = found
    if title == "確認" and "cancel" not in buttons:
        cancel_low = _button(read, frame, (430, 455, 625, 525), "キャンセル")
        if cancel_low:
            buttons["cancel"] = cancel_low
        if "ok" not in buttons and pink(frame, BOX_TEAM_CONFIRM_OK) >= 0.25:
            ok_low = _button(read, frame, BOX_TEAM_CONFIRM_OK, "OK")
            if ok_low:
                buttons["ok"] = ok_low


def read_stage_select(frame, read) -> dict:
    """The stage card in the middle of ステージ選択: ``page`` (shown, all) when a counter is there, ``kind`` "event" (a limited
    event stage) / "normal" / None (unread), and the 心得 name its text says the run starts with (as read)."""
    page = re.fullmatch(r"([1-9])/([1-9])", text(read, frame, BOX_STAGE_PAGE, 0.6).replace(" ", ""))
    page = (int(page[1]), int(page[2])) if page and int(page[1]) <= int(page[2]) else None
    line = text(read, frame, BOX_STAGE_EVENT_TEXT, 0.6)
    named = re.search(r"心得.?[『「]+(.+?)[』」]+を?習得", line)
    if "習得した状態" in line or "期間限定" in text(read, frame, BOX_STAGE_LIMITED, 0.6):
        kind = "event"
    else:
        kind = "normal" if "ステージアイドル" in text(read, frame, BOX_STAGE_PLAIN_TEXT, 0.6) else None
    return {"page": page, "kind": kind, "insight": named[1] if named and kind == "event" else None}


def _entry(frame, read, out: dict) -> None:
    header = text(read, frame, BOX_HEADER)
    buttons = out["buttons"]
    if header.startswith("283ステージ"):
        out["page"] = "produce_top"
        if "ステージアイドルを育成" in text(read, frame, BOX_PRODUCE_ANCHOR):
            buttons["produce"] = xywh(BOX_PRODUCE_CARD)
    elif header.startswith("ステージ選択"):
        out["page"] = "stage_select"
        found = _button(read, frame, BOX_NEXT, "次")
        if found and pink(frame, BOX_NEXT) >= 0.3:
            buttons["next"] = found
        out["stage"] = read_stage_select(frame, read)
        shown, pages = out["stage"]["page"] or (1, 1)
        if shown < pages:
            buttons["stage_page_next"] = xywh(BOX_STAGE_PAGE_NEXT)
        if shown > 1:
            buttons["stage_page_prev"] = xywh(BOX_STAGE_PAGE_PREV)


def unit_tab(slot: int) -> tuple:
    x0 = UNIT_TAB_X0 + UNIT_TAB_STEP * (slot - 1)
    return (int(round(x0)), UNIT_TAB_Y[0], int(round(x0)) + UNIT_TAB_W, UNIT_TAB_Y[1])


def _formation(frame, read, out: dict) -> None:
    out["page"] = "unit_select"
    buttons = out["buttons"]
    tabs = {}
    for slot in range(1, 11):
        box = unit_tab(slot)
        if text(read, frame, box, 0.8) == f"ユニット{slot}":
            tabs[slot] = box
    if len(tabs) == 10:
        for slot, box in tabs.items():
            buttons[f"unit_{slot}"] = xywh(box)
        chosen = [slot for slot, box in tabs.items() if pink(frame, box) >= 0.3]
        out["selected"] = chosen[0] if len(chosen) == 1 else None
    found = _button(read, frame, BOX_NEXT, "決定")
    if found and pink(frame, BOX_NEXT) >= 0.3:
        buttons["decide"] = found
    buttons["slot_P"] = xywh(BOX_SLOT_P)
    for s_name, s_box in BOX_SLOT_S.items():
        buttons[f"slot_{s_name}"] = xywh(s_box)


def _team_picker(frame, read, out: dict) -> None:
    out["page"] = "team_picker"
    title = text(read, frame, BOX_PICKER_TITLE, 0.7)
    if "プロデュースアイドル編成" in title:
        out["picker_kind"] = "produce"
    elif "サポートアイドル編成" in title or "サボートアイドル編成" in title:
        out["picker_kind"] = "support"
    else:
        out["picker_kind"] = None
    flt = text(read, frame, BOX_PICKER_FILTER, 0.5)
    out["picker_filter_on"] = "ON" in flt.upper() or "オン" in flt
    out["buttons"]["back"] = xywh(BOX_PICKER_BACK)


def _group_checked(frame, box) -> bool:
    """A checked グループ box is filled with colour; an unchecked one is pale grey-blue (saturation ~22, none above 40)."""
    inner = _crop(frame, (box[0] + 5, box[1] + 5, box[2] - 5, box[3] - 5)).astype(np.int16)
    if not inner.size:
        return False
    saturation = inner.max(axis=2) - inner.min(axis=2)
    return bool((saturation > 60).mean() >= 0.20)


def _unknown(frame, read, out: dict) -> None:
    buttons = out["buttons"]
    if "営業を決め" in text(read, frame, BOX_EIGYO_TITLE):
        out["page"] = "eigyo_select"
        cards = []
        for index, (card, name_box, (cx0, cx1)) in enumerate(zip(EIGYO_CARDS, EIGYO_NAMES, EIGYO_COST_X)):
            name = text(read, frame, name_box, 0.8)
            cost = number(read, frame, (cx0, EIGYO_COST_Y[0], cx1, EIGYO_COST_Y[1]))
            exp = number(read, frame, (cx0, EIGYO_EXP_Y[0], cx1, EIGYO_EXP_Y[1]))
            cards.append({"index": index, "name": name or None, "cost": cost, "exp": exp,
                          "box": xywh((card[0] + 20, card[1] + 120, card[2] - 20, card[3] - 140)),
                          "selected": pink(frame, EIGYO_FRAMES[index]) >= 0.2})
        out["eigyo"] = cards
        out["selected"] = chosen_one(frame, dict(enumerate(EIGYO_FRAMES)))
        out["exp"], out["mental"] = _top_bar(read, frame)
        found = _button(read, frame, BOX_EIGYO_GO, "営業へ")
        if found:
            buttons["go"] = found
        return
    if "内容選択" in text(read, frame, BOX_ROUTE_TITLE, 0.6):
        out["page"] = "stage_route"
        chosen = [index for index, box in enumerate(ROUTE_TABS) if pink(frame, (box[2] - 65, box[1] + 5, box[2] - 10, box[3] - 5)) >= 0.03]
        out["selected"] = chosen[0] if len(chosen) == 1 else None
        names = [text(read, frame, box, 0.5) for box in ROUTE_TABS]
        if all(name == f"SELECT{index}" for index, name in enumerate(names, 1)):
            for index, box in enumerate(ROUTE_TABS, 1):
                buttons[f"route_{index}"] = xywh(box)
        cells = []
        for row, (y0, y1) in enumerate(ROUTE_CELL_Y):
            for col, (x0, x1) in enumerate(ROUTE_CELL_X):
                cells.append({"col": col, "row": row, "box": xywh((x0 + 10, y0 + 8, x1 - 10, y1 - 8)),
                              "random": "ランダム" in text(read, frame, (x0 + 40, y0 + 8, x1 - 40, y1 - 8), 0.7),
                              "selected": pink(frame, (x0 + 20, y0 - 3, x1 - 20, y0 + 2)) >= 0.3})
        out["route_cells"] = cells
        out["route_detail"] = text(read, frame, BOX_ROUTE_DETAIL, 0.7) or None
        found = _button(read, frame, BOX_ROUTE_DECIDE, "決定")
        if found and pink(frame, BOX_ROUTE_DECIDE) >= 0.3:
            buttons["decide"] = found
        return
    if "ステージアイドル誕生" in text(read, frame, BOX_END_TITLE, 0.6):
        out["page"] = "run_end"
        checked = {}
        for group, pill in END_GROUP_PILLS.items():
            if re.search(rf"グル.プ{group}", text(read, frame, pill, 0.5)):
                buttons[f"group_{group}"] = xywh(END_GROUP_CHECKS[group])
                checked[str(group)] = _group_checked(frame, END_GROUP_CHECKS[group])
        if checked:
            out["groups_checked"] = checked
        found = _button(read, frame, BOX_END_OK, "OK", "ok", "Ok")
        if found and pink(frame, BOX_END_OK) >= 0.3:
            buttons["ok"] = found
        return
    seen = text(read, frame, BOX_END_BIRTH_TOP, 0.6)
    if re.search(r"ステ.ジアイドル", seen) and pink(frame, BOX_END_BIRTH) >= 0.3:
        out["page"] = "run_overall"
        buttons["birth"] = xywh(BOX_END_BIRTH)


def _card_pick_bonus(label: str) -> str | None:
    if not label:
        return None
    if "再発動" in label:
        return "retrigger"
    if "センス" in label:
        return "sense"
    if "テクニック" in label:
        return "technique"
    if "経験" in label:
        return "exp"
    if "×" in label or "倍" in label or re.search(r"[xX]\s*[0-9]", label):
        return "mul"
    if "ダブル" in label or "ワイルド" in label:
        return "special"
    return None


def _card_pick_selected(frame: np.ndarray, x0: int, y0: int) -> bool:
    """Top-right 「選択中」 bright pink pill: unselected <= 0.006, selected >= 0.204 (frames 261/290/295)."""
    px = _crop(frame, (x0 + 52, y0, x0 + CARD_PICK_W, y0 + 32)).reshape(-1, 3).astype(np.int16)
    if not len(px):
        return False
    return float(((px[:, 0] > 210) & (px[:, 1] < 110) & (px[:, 2] > 110)).mean()) >= 0.10


def _card_pick(frame: np.ndarray, read, out: dict) -> None:
    from agent.core import stage283_read as sr

    out["page"] = "card_pick"
    out["mental"] = _top_bar(read, frame)[1]
    t1 = text(read, frame, BOX_CARD_PICK_TITLE_1, 0.6)
    t2 = text(read, frame, BOX_CARD_PICK_TITLE_2, 0.6)
    confirm_label = text(read, frame, BOX_CARD_PICK_CONFIRM_LABEL, 0.6)
    confirm_all = text(read, frame, BOX_CARD_PICK_CONFIRM, 0.6)
    if "加える" in t1 or "追加" in confirm_label or "追加" in confirm_all:
        mode = "add"
    elif "削除" in t1 or "削除" in confirm_label or "削除" in confirm_all:
        mode = "delete"
    else:
        mode = None
    match = re.search(r"([1-9])枚まで", t2) or re.search(r"/([1-9])", confirm_all)
    max_select = int(match[1]) if match else None
    cards = []
    for row, y0 in enumerate(CARD_PICK_Y):
        for col, x0 in enumerate(CARD_PICK_X):
            index = row * 5 + col
            position, rank = sr.read_pick_face(frame, read, x0, y0)
            pill = text(read, frame, (x0 + 4, y0 + 136, x0 + 84, y0 + 172), 0.55)
            bonus = _card_pick_bonus(pill)
            cards.append({"index": index, "position": position, "rank": rank, "bonus": bonus,
                          "selected": _card_pick_selected(frame, x0, y0),
                          "box": [x0 + 18, y0 + 36, 90, 100]})
    out["mode"] = mode
    out["max_select"] = max_select
    out["cards"] = cards
    buttons = out["buttons"]
    if "キャンセル" in text(read, frame, BOX_CARD_PICK_CANCEL, 0.6):
        buttons["cancel"] = xywh(BOX_CARD_PICK_CANCEL)
    if pink(frame, BOX_CARD_PICK_CONFIRM) >= 0.25 and (
            "追加" in confirm_label or "削除" in confirm_label
            or "追加" in confirm_all or "削除" in confirm_all):
        buttons["confirm"] = xywh(BOX_CARD_PICK_CONFIRM)


def read_targets(frame: np.ndarray, read, state: dict) -> dict:
    """Page, proven buttons and planner numbers for one classified frame."""
    from agent.core import stage283_screen as screens

    out = {"page": None, "loading": False, "buttons": {}}
    screen = (state or {}).get("screen")
    if frame is None or frame.shape[:2] != (CANVAS[1], CANVAS[0]):
        return out
    out["loading"] = loading(frame, read)
    if screen in ("battle_lesson", "battle_stage"):
        out["page"] = "battle"
        f = screens.features(frame)
        if f["confirm_pink"] > 0.3:
            out["buttons"]["confirm"] = xywh(BOX_CONFIRM)
        if f["change_blue"] > 0.15:
            out["buttons"]["change"] = xywh(BOX_CHANGE)
        battle = (state or {}).get("battle") or {}
        if battle.get("zone") == "available":
            out["buttons"]["zone"] = xywh(BOX_ZONE)
    elif screen == "week_board":
        _week_board(frame, read, out)
    elif screen == "jishuren":
        _jishuren(frame, read, out)
    elif screen == "popup":
        _popup(frame, read, out)
    elif screen == "result":
        found = _button(read, frame, BOX_RESULT_OK, "OK")
        out["page"] = "result"
        if found:
            out["buttons"]["ok"] = found
    elif screen == "entry":
        _entry(frame, read, out)
    elif screen == "formation":
        crumbs = text(read, frame, screens.BOX_TOP_CENTER, 0.6)
        if re.search(r"ステ.ジ選択", crumbs):
            _formation(frame, read, out)
        else:
            out["page"] = "unit_detail"
    elif screen == "team_picker":
        _team_picker(frame, read, out)
    elif screen == "card_pick":
        _card_pick(frame, read, out)
    elif screen == "insight_list":
        out["page"] = "insight_list"
    elif screen == "unknown":
        _unknown(frame, read, out)
    return out
