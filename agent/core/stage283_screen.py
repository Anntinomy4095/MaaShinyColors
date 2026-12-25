"""283ステージ screen classifier (read-only).

``classify(frame)`` is the original colour/geometry prototype over one 1280x720 RGB frame (numpy array, shape
(720, 1280, 3)). ``detect(frame, read)`` adds positive text anchors read from fixed boxes (the top-left header pill,
the battle's レッスン/ステージ label, the card-pick title, a dialog title) through a ``read(crop_rgb)`` line
recogniser, and returns the protocol screen, a confidence and whether the frame is inside 283 Stage. Every unclear
frame is ``unknown``. Nothing here triggers input: there are no click nodes or action-table entries for it.
Measured on the 2026-12-02 captures (S1 + S2).
"""
from __future__ import annotations

import numpy as np

SCREENS = ("battle_lesson", "battle_stage", "week_board", "jishuren", "card_pick", "result", "formation",
           "team_picker", "insight_list", "entry", "popup", "unknown")

# (x0, y0, x1, y1) on the 1280x720 canvas.
ROI_CONFIRM = (460, 625, 660, 690)      # 確定する (pink, 残N)
ROI_CHANGE = (705, 630, 905, 690)       # 変更する (blue, 残N)
ROI_BOARD = (60, 110, 840, 600)         # ゲームTOP whiteboard
ROI_NOTEBOOK = (780, 90, 1250, 580)     # 自主練 心得習得 notebook (cream)
ROI_BACKDROP = (230, 170, 930, 380)     # 3D backdrop above the hand: bright in lesson, dark in stage
ROI_ADD_BTN = (640, 625, 850, 690)      # 追加する 0/2 (card pick)
ROI_START_BTN = (320, 515, 620, 595)    # レッスン開始 / 予定を開始 / ステージ開始 on the whiteboard
ROI_RESULT_PAPER = (60, 190, 740, 420)  # 結果 score sheet
ROI_RESULT_OK = (1090, 640, 1250, 700)


def _crop(frame: np.ndarray, box: tuple) -> np.ndarray:
    x0, y0, x1, y1 = box
    return frame[y0:y1, x0:x1].reshape(-1, 3).astype(np.int16)


def _frac(px: np.ndarray, mask: np.ndarray) -> float:
    return float(mask.mean()) if len(px) else 0.0


def _pink(px: np.ndarray) -> float:
    return _frac(px, (px[:, 0] > 190) & (px[:, 1] < 140) & (px[:, 2] > 130) & (px[:, 2] < 215))


def _blue(px: np.ndarray) -> float:
    return _frac(px, (px[:, 2] > 150) & (px[:, 0] < 120) & (px[:, 2] - px[:, 0] > 50))


def _white(px: np.ndarray) -> float:
    return _frac(px, px.min(axis=1) > 225)


def _cream(px: np.ndarray) -> float:
    return _frac(px, (px[:, 0] > 225) & (px[:, 1] > 205) & (px[:, 2] < 215) & (px[:, 0] - px[:, 2] > 18))


def _dark_magenta(px: np.ndarray) -> float:
    """Dimmed pink button (card pick 追加する 0/2 is drawn at about 128,57,104)."""
    return _frac(px, (px[:, 0] > 100) & (px[:, 0] < 175) & (px[:, 1] < 90) & (px[:, 2] > 80) & (px[:, 2] < 150))


def features(frame: np.ndarray) -> dict:
    if frame.shape[:2] != (720, 1280):
        raise ValueError("expected a 1280x720 frame, got %r" % (frame.shape,))
    backdrop = _crop(frame, ROI_BACKDROP)
    return {
        "backdrop_blue": float(backdrop[:, 2].mean() - backdrop[:, 0].mean()),
        "start_pink": _pink(_crop(frame, ROI_START_BTN)),
        "add_dark_magenta": _dark_magenta(_crop(frame, ROI_ADD_BTN)),
        "confirm_pink": _pink(_crop(frame, ROI_CONFIRM)),
        "change_blue": _blue(_crop(frame, ROI_CHANGE)),
        "backdrop_luma": float(backdrop.mean()),
        "board_white": _white(_crop(frame, ROI_BOARD)),
        "notebook_cream": _cream(_crop(frame, ROI_NOTEBOOK)),
        "add_pink": _pink(_crop(frame, ROI_ADD_BTN)),
        "result_white": _white(_crop(frame, ROI_RESULT_PAPER)),
        "result_ok_dark_pink": _frac(_crop(frame, ROI_RESULT_OK),
                                     (_crop(frame, ROI_RESULT_OK)[:, 0] > 90)
                                     & (_crop(frame, ROI_RESULT_OK)[:, 1] < 70)
                                     & (_crop(frame, ROI_RESULT_OK)[:, 2] > 60)),
    }


def classify(frame: np.ndarray) -> str:
    """Coarse screen name for one frame; ``unknown`` when no rule matches cleanly."""
    if dimmed(frame):
        return "unknown"
    f = features(frame)
    if f["confirm_pink"] > 0.3 and f["change_blue"] > 0.15:
        return "battle_stage" if f["backdrop_blue"] > 5 else "battle_lesson"
    if f["result_ok_dark_pink"] > 0.2 and f["result_white"] > 0.4:
        return "result"
    if f["notebook_cream"] > 0.06 and f["board_white"] < 0.45:
        return "jishuren"
    if f["add_dark_magenta"] > 0.3 and f["board_white"] < 0.3:
        return "card_pick"
    if f["board_white"] > 0.3 and f["start_pink"] > 0.1:
        return "week_board"
    return "unknown"


# ---------------------------------------------------------------- detect(): colour + positive text anchors

from dataclasses import dataclass  # noqa: E402
import re  # noqa: E402
import unicodedata  # noqa: E402

BOX_HEADER = (66, 14, 300, 56)       # header pill text (ゲームTOP, 自主練, 結果, ユニット編成, ...)
BOX_FILTER_TITLE = (560, 36, 720, 90)
BOX_PICKER_TITLE = (50, 10, 420, 62) # プロデュースアイドル編成 / サポートアイドル編成 (283 & W.I.N.G. picker header)
BOX_TOP_CENTER = (300, 8, 980, 60)   # breadcrumb (ステージ選択 ユニット編成) or the card-pick title
BOX_BATTLE_KIND = (30, 2, 150, 38)   # レッスン / ステージ above TURN n
ROI_DIM_PROBE = (20, 5, 300, 85)     # always has pure-white UI text unless a dialog dims the screen

HEADER_SCREENS = (
    ("ゲームTOP", "week_board", True),
    ("自主練", "jishuren", True),
    ("結果", "result", True),
    ("心得一覧", "insight_list", True),
    ("283ステージ", "entry", True),
    ("ステージ選択", "entry", True),
    ("ステージアイドル", "unknown", True),   # 一覧 / 誕生
    ("獲得実績", "unknown", True),
    ("ユニット詳細", "formation", None),     # in-run unit details; also exists elsewhere
)
DIALOG_SCREENS = {"所持心得": "insight_list"}
STAGE283_DIALOGS = ("所持心得", "心得詳細", "サポートアイドル詳細", "フォトカード追加確認", "フォトカード削除確認",
                    "自主練")


@dataclass(frozen=True)
class Detection:
    screen: str
    confidence: float
    in_stage283: bool | None  # None: no evidence either way (the worker keeps the previous value briefly)
    kind: str | None = None   # battle: "lesson" / "stage"; formation: "unit_select" / "unit_detail"
    title: str | None = None  # popup: the dialog title that was read


def _norm(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).split())


def _line(read, frame: np.ndarray, box, min_score: float = 0.8) -> str:
    x0, y0, x1, y1 = box
    lines = [(t, s) for t, s in read(np.ascontiguousarray(frame[y0:y1, x0:x1])) if t and t.strip()]
    if len(lines) != 1 or lines[0][1] < min_score:
        return ""
    return _norm(lines[0][0])


def dimmed(frame: np.ndarray) -> bool:
    """A dialog's translucent veil: the top-left UI text is grey instead of white, yet the frame is not black."""
    x0, y0, x1, y1 = ROI_DIM_PROBE
    level = float(np.percentile(frame[y0:y1, x0:x1].min(axis=2), 99.5))
    return 60 <= level <= 225


def detect(frame: np.ndarray, read=None, dialog_title=None) -> Detection:
    """Protocol screen for one frame. ``read`` recognises one cropped text line; without it only colours are used.

    ``dialog_title(frame)`` returns a centred dialog's title text (the worker passes the reader-based one).
    """
    f = features(frame)
    if read is None:
        name = classify(frame)
        return Detection(name, 0.6 if name != "unknown" else 0.0, True if name != "unknown" else None)
    if dimmed(frame):
        title = _norm(dialog_title(frame) or "") if dialog_title else ""
        if title in DIALOG_SCREENS:
            return Detection(DIALOG_SCREENS[title], 0.9, True, title=title)
        return Detection("popup", 0.8, True if title in STAGE283_DIALOGS else None, title=title or None)
    buttons = f["confirm_pink"] > 0.3 and f["change_blue"] > 0.15
    if buttons:
        kind = _line(read, frame, BOX_BATTLE_KIND)
        if kind in ("レッスン", "ステージ"):
            return Detection("battle_lesson" if kind == "レッスン" else "battle_stage", 0.95, True,
                             "lesson" if kind == "レッスン" else "stage")
    header = _line(read, frame, BOX_HEADER)
    for prefix, screen, inside in HEADER_SCREENS:
        if header.startswith(prefix):
            agree = {"week_board": f["board_white"] > 0.3, "jishuren": f["notebook_cream"] > 0.06,
                     "result": f["result_white"] > 0.4}.get(screen, True)
            return Detection(screen, 0.95 if agree else 0.8, inside,
                             "unit_detail" if screen == "formation" else None)
    if header.startswith("ユニット編成"):
        crumbs = _line(read, frame, BOX_TOP_CENTER, 0.6)
        if re.search(r"ステ.ジ選択", crumbs):
            return Detection("formation", 0.95, True, "unit_select")
        return Detection("unknown", 0.0, None)
    picker_title = _line(read, frame, BOX_PICKER_TITLE, 0.7)
    if "プロデュースアイドル編成" in picker_title:
        return Detection("team_picker", 0.95, True, "produce")
    if "サポートアイドル編成" in picker_title or "サボートアイドル編成" in picker_title:
        return Detection("team_picker", 0.95, True, "support")
    if not buttons:
        kind = _line(read, frame, BOX_BATTLE_KIND)
        if kind in ("レッスン", "ステージ"):  # animation frames hide the buttons
            return Detection("battle_lesson" if kind == "レッスン" else "battle_stage", 0.8, True,
                             "lesson" if kind == "レッスン" else "stage")
    title = _line(read, frame, BOX_TOP_CENTER, 0.8)
    if not title:
        title = _line(read, frame, (240, 10, 1040, 72), 0.8)
    if "ライブラリーに加える" in title or "ライブラリーから削除" in title or re.search(r"フォトカードを.*選択", title):
        return Detection("card_pick", 0.95 if f["add_dark_magenta"] > 0.3 or f["add_pink"] > 0.3 else 0.85, True)
    if _line(read, frame, BOX_FILTER_TITLE, 0.6).startswith("絞り込"):   # covers the page, so ``dimmed`` misses it
        return Detection("popup", 0.9, True, title="絞り込み")
    return Detection("unknown", 0.0, None if header == "" else False)
