"""In-game 「絞り込み → 登場種類」 filter automation for アイドル一覧 (CardScan). Pure rules, no Maa import.

Verified against 2026-12-08 native 1280x720 popup captures (captures-20261208-024611Z/frame-000028, 000056, 000111,
000137):
- The popup geometry (title, 該当するアイドル N, scrollable content, キャンセル/リセット/決定) is identical to
  ``agent/core/training_filter.py``.
- Both P and S tabs share the same 5-column checkbox layout under 「登場種類」:
  - Produce: キャスティング / トワイライツ / マイソングス / パラレル / 期間限定 / 通常ガシャ / コラボガシャ / 各種イベント / その他
  - Support: プレリュード / キャスティング / トワイライツ / パラレル / 期間限定 / 通常ガシャ / コラボガシャ / 各種イベント / その他
- Category labels x-start near (233, 413, 593, 773, 952); their checkbox centres sit 26 px left at
  (207, 387, 567, 747, 927), rows at header_y + 66 and header_y + 139.
- Same popup, P tab, 2027-01-02 frames (card-scan-20270101T143931Z/popup-006, 007): 「True End ミッション」 達成済み / 未達成 uses the
  same columns; 「コミュ（True End 除く）」 with its own 達成済み / 未達成 follows right below.
"""
from __future__ import annotations

import dataclasses
import re
import unicodedata
from typing import Iterable

from agent.core import training_filter as tf

POPUP_TITLE_BOX = tf.POPUP_TITLE_BOX
POPUP_COUNT_LABEL_BOX = tf.POPUP_COUNT_LABEL_BOX
POPUP_COUNT_BOX = tf.POPUP_COUNT_BOX
CONTENT = tf.CONTENT
PINK_TICKED = tf.PINK_TICKED
PINK_UNTICKED = tf.PINK_UNTICKED
TICK_RECT = (175, 108, 790, 460)
CHECK_SIZE = 44
CLICK_SIZE = 16
MAX_WHEELS = 25
MAX_HOLDS = tf.MAX_HOLDS
STALL_RESENDS = tf.STALL_RESENDS

LABEL_X_COLS = (233, 413, 593, 773, 952)
CHECK_CX_COLS = (207, 387, 567, 747, 927)
ROW1_DY = 66
ROW2_DY = 139

# Canonical category key -> (display_label_ja, OCR aliases that may appear inside the section band)
CATEGORIES: dict[str, tuple[str, tuple[str, ...]]] = {
    "prelude": ("プレリュードコレクション", ("プレリュード",)),
    "casting": ("キャスティングコレクション", ("キャスティング",)),
    "twilight": ("トワイライツコレクション", ("トワイライツ",)),
    "mysongs": ("マイソングスコレクション", ("マイソングス",)),
    "parallel": ("パラレルコレクション", ("パラレル",)),
    "limited": ("期間限定ガシャ", ("期間限定",)),
    "general": ("通常ガシャ", ("通常ガシャ",)),
    "collabo": ("コラボガシャ", ("コラボガシャ",)),
    "event": ("各種イベント", ("各種イベント", "各種", "イベント", "ベント")),
    "other": ("その他", ("その他",)),
}

# 「TrueEndミッション」 達成済み / 未達成 (P tab only, one section above 「コミュ（True End 除く）」): which owned P cards still miss their
# True End. Its own scan: never mixed with 登場種類 keys.
TE_OPEN = "te_open"
TE_OPTIONS = {TE_OPEN: "未達成"}

CATEGORY_KEYS = tuple(CATEGORIES)

TAB_CATEGORIES = {
    "produce": ("casting", "twilight", "mysongs", "parallel", "limited", "general", "collabo", "event", "other", TE_OPEN),
    "support": ("prelude", "casting", "twilight", "parallel", "limited", "general", "collabo", "event", "other"),
}

SECTION_HEADER = "登場種類"
NEXT_SECTION_HEADER = "アイドルの状態"
TE_SECTION_HEADER = "trueend"
TE_NEXT_SECTION_HEADER = "コミュ"


def _norm(text: str | None) -> str:
    return unicodedata.normalize("NFKC", re.sub(r"\s+", "", text or ""))


def parse_count(text: str | None) -> int | None:
    return tf.parse_count(text)


def pink_ratio(rgb, box: tuple[int, int, int, int]) -> float:
    return tf.pink_ratio(rgb, box)


def click_box(box: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    x, y, w, h = box
    return (x + w // 2 - CLICK_SIZE // 2, y + h // 2 - CLICK_SIZE // 2, CLICK_SIZE, CLICK_SIZE)


def normalize_categories(keys: Iterable[str] | None) -> tuple[str, ...]:
    if not keys:
        return ()
    keys = list(keys)
    if any(k in TE_OPTIONS for k in keys):
        if len(set(keys)) != 1:
            raise ValueError("True End 筛选不能与登場種類同时使用")
        return (keys[0],)
    seen, out = set(), []
    for k in keys:
        if not isinstance(k, str) or k not in CATEGORIES:
            raise ValueError(f"未知的筛选分类: {k!r}")
        if k not in seen:
            seen.add(k)
            out.append(k)
    order = {k: i for i, k in enumerate(CATEGORIES)}
    out.sort(key=order.__getitem__)
    return tuple(out)


def _match_category(text: str) -> str | None:
    norm = _norm(text)
    if not norm:
        return None
    for key, (_, aliases) in CATEGORIES.items():
        if any(_norm(alias) in norm for alias in aliases):
            return key
    return None


def locate_te_section(items: list[dict]) -> tuple[str, dict[str, tuple[int, int, int, int]]]:
    """Same answers as ``locate_section_and_boxes`` for the True End section. 「コミュ（True End 除く）」 right below also names
    True End, so a header with コミュ or 除く is the next section, and the option must sit between the two."""
    headers = [(int(i["box"][1]), _norm(i.get("text")).lower()) for i in items if "trueend" in _norm(i.get("text")).lower()]
    own = [y for y, text in headers if _norm(TE_NEXT_SECTION_HEADER) not in text and "除" not in text]
    below = [y for y, text in headers if y not in own]
    if len(own) != 1:
        return ("need_scroll_up", {}) if below and not own else ("not_found", {})
    top = own[0]
    bottom = min((y for y in below if y > top), default=CONTENT[1] + CONTENT[3])
    boxes: dict[str, tuple[int, int, int, int]] = {}
    for key, label in TE_OPTIONS.items():
        hits = [i["box"] for i in items if _norm(i.get("text")) == _norm(label) and top + 20 <= int(i["box"][1]) < bottom]
        if len(hits) != 1:
            continue
        x, y, _w, h = hits[0]
        col = min(range(len(LABEL_X_COLS)), key=lambda idx: abs(x - LABEL_X_COLS[idx]))
        if abs(x - LABEL_X_COLS[col]) > 50:
            continue
        box = (CHECK_CX_COLS[col] - CHECK_SIZE // 2, int(y + h / 2) - CHECK_SIZE // 2, CHECK_SIZE, CHECK_SIZE)
        tx, ty, tw, th = TICK_RECT
        if tx <= box[0] and box[0] + box[2] <= tx + tw and ty <= box[1] and box[1] + box[3] <= ty + th:
            boxes[key] = box
    return ("ready", boxes) if boxes else ("need_scroll_up" if top < 110 else "need_scroll_down", {})


def locate_section_and_boxes(items: list[dict]) -> tuple[str, dict[str, tuple[int, int, int, int]]]:
    """Find 「登場種類」 and map visible category keys -> checkbox (x, y, w, h).

    Returns ``("ready", boxes)``, ``("need_scroll_down", {})``, ``("need_scroll_up", {})``, or ``("not_found", {})``.
    """
    hdr = next((i for i in items if _norm(SECTION_HEADER) in _norm(i.get("text"))), None)
    if hdr is None:
        return "not_found", {}
    hdr_y = int(hdr["box"][1])
    if hdr_y > 350:
        return "need_scroll_down", {}
    if hdr_y < 140:
        return "need_scroll_up", {}
    next_hdr = next((i for i in items if int(i["box"][1]) > hdr_y + 40
                     and _norm(NEXT_SECTION_HEADER) in _norm(i.get("text"))), None)
    band_top = hdr_y + 20
    band_bottom = int(next_hdr["box"][1]) - 6 if next_hdr is not None else min(CONTENT[1] + CONTENT[3], hdr_y + 185)
    boxes: dict[str, tuple[int, int, int, int]] = {}
    for item in items:
        x, y, _w, _h = item["box"]
        if not (band_top <= y <= band_bottom):
            continue
        key = _match_category(item.get("text", ""))
        if key is None or key in boxes:
            continue
        col = min(range(len(LABEL_X_COLS)), key=lambda idx: abs(x - LABEL_X_COLS[idx]))
        if abs(x - LABEL_X_COLS[col]) > 50:
            continue
        cx = CHECK_CX_COLS[col]
        cy = hdr_y + (ROW1_DY if y - hdr_y < 85 else ROW2_DY)
        box = (cx - CHECK_SIZE // 2, cy - CHECK_SIZE // 2, CHECK_SIZE, CHECK_SIZE)
        tx, ty, tw, th = TICK_RECT
        if tx <= box[0] and box[0] + box[2] <= tx + tw and ty <= box[1] and box[1] + box[3] <= ty + th:
            boxes[key] = box
    return ("ready", boxes) if boxes else ("need_scroll_down", {})


@dataclasses.dataclass(frozen=True)
class FilterStep:
    kind: str            # open | scroll | tick | reset | apply | cancel | hold | done | stop
    reason: str = ""
    box: tuple[int, int, int, int] | None = None
    direction: str | None = None


class CardScanFilterPlan:
    """Per-tab filter setup and restore state machine for アイドル一覧 「登場種類」."""

    def __init__(self, wanted_keys: Iterable[str], stale: bool = False):
        self.wanted = normalize_categories(wanted_keys)
        if not self.wanted:
            raise ValueError("wanted_keys 不能为空")
        self.locate = locate_te_section if self.wanted[0] in TE_OPTIONS else locate_section_and_boxes
        self.stale = bool(stale)
        self.phase = "open_requested"
        self.total: int | None = None
        self.filtered: int | None = None
        self.zero_matches: bool = False
        self.wheels = 0
        self.direction = "down"
        self.flipped = False
        self.holds = 0
        self.stalls = 0
        self.last_sig: tuple | None = None
        self.last_ticked: str | None = None
        self.retried_tick: bool = False
        self.ticked_keys: set[str] = set()
        self.reason: str | None = None

    @property
    def is_ready(self) -> bool:
        return self.phase in ("applied", "zero_done", "restored")

    @property
    def leaves_filter(self) -> bool:
        return self.phase in ("resetting_stale", "applying", "applied",
                              "restore_open", "restore_reset", "restore_apply")

    @property
    def needs_restore(self) -> bool:
        return self.phase == "applied"

    def request_restore(self) -> FilterStep:
        self.phase = "restore_open"
        self.holds = 0
        return FilterStep("open", "filter_restore_open")

    def _hold(self, reason: str, fail_reason: str | None = None) -> FilterStep:
        self.holds += 1
        if self.holds > MAX_HOLDS:
            self.phase = "failed"
            self.reason = fail_reason or f"{reason}_hold_budget"
            return FilterStep("stop", self.reason)
        return FilterStep("hold", reason)

    def _fail(self, reason: str, step_kind: str = "cancel") -> FilterStep:
        self.phase = "failed"
        self.reason = reason
        return FilterStep(step_kind, reason)

    def observe_list(self, filter_text: str | None) -> FilterStep:
        active = tf.filter_active(filter_text)
        if active is None:
            return self._hold("filter_label_unreadable", "filter_setup_failed")
        self.holds = 0
        if self.phase == "open_requested":
            self.stale = active
            return FilterStep("open", "filter_setup_open")
        if self.phase == "applying":
            if active:
                self.phase = "applied"
                return FilterStep("done", "filter_applied")
            return self._hold("filter_not_yet_on", "filter_setup_failed")
        if self.phase == "restore_open":
            if not active:
                self.phase = "restored"
                return FilterStep("done", "filter_already_off")
            return FilterStep("open", "filter_restore_open")
        if self.phase == "restore_apply":
            if not active:
                self.phase = "restored"
                return FilterStep("done", "filter_restored")
            return self._hold("filter_not_yet_off", "filter_restore_failed")
        return FilterStep("done", "filter_noop")

    def observe_popup(self, rgb, items: list[dict], count_text: str | None) -> FilterStep:
        count = parse_count(count_text)
        if count is not None and self.total is None and not self.stale:
            self.total = count

        if self.phase == "restore_open":
            self.phase = "restore_reset"
            self.holds = 0
            return FilterStep("reset", "filter_restore_reset")
        if self.phase == "restore_reset":
            self.phase = "restore_apply"
            self.holds = 0
            return FilterStep("apply", "filter_restore_apply")
        if self.phase == "restore_apply":
            return FilterStep("apply", "filter_restore_apply")

        if self.phase == "open_requested":
            if self.stale:
                self.phase = "resetting_stale"
                self.holds = 0
                return FilterStep("reset", "filter_reset_stale")
            self.phase = "seek_section"
            self.holds = 0

        elif self.phase == "resetting_stale":
            self.stale = False
            self.total = count
            self.phase = "seek_section"
            self.holds = 0

        if self.phase == "seek_section":
            status, boxes = self.locate(items)
            if status == "ready" and all(k in boxes for k in self.wanted):
                self.phase = "ticking"
                self.holds = 0
            else:
                self.wheels += 1
                if self.wheels > MAX_WHEELS:
                    return self._fail("filter_section_not_found")
                sig = tuple((_norm(i.get("text")), int(i["box"][1]) // 20) for i in items[:12])
                if sig == self.last_sig:
                    self.stalls += 1
                    if self.stalls > STALL_RESENDS:
                        if not self.flipped:
                            self.direction = "up" if self.direction == "down" else "down"
                            self.flipped = True
                            self.stalls = 0
                        elif status == "ready" and boxes:
                            self.phase = "ticking"
                            self.holds = 0
                        else:
                            return self._fail("filter_section_not_found")
                else:
                    self.stalls = 0
                    self.last_sig = sig
                    if status == "need_scroll_up":
                        self.direction = "up"
                    elif status in ("need_scroll_down", "ready"):
                        self.direction = "down"
                if self.phase == "seek_section":
                    return FilterStep("scroll", "filter_seek_section", direction=self.direction)

        if self.phase == "ticking":
            status, boxes = self.locate(items)
            if status != "ready":
                self.phase = "seek_section"
                return FilterStep("scroll", "filter_reseek_section", direction="down")
            if self.last_ticked is not None and self.last_ticked in boxes:
                if pink_ratio(rgb, boxes[self.last_ticked]) >= PINK_TICKED:
                    self.ticked_keys.add(self.last_ticked)
                    self.last_ticked = None
                    self.retried_tick = False
                elif not self.retried_tick:
                    self.retried_tick = True
                    return FilterStep("tick", f"retry:{self.last_ticked}", box=click_box(boxes[self.last_ticked]))
                else:
                    return self._fail(f"filter_tick_no_effect:{self.last_ticked}")
            missing = [k for k in self.wanted if k not in boxes]
            for k in self.wanted:
                box = boxes.get(k)
                if box is None:
                    continue
                if pink_ratio(rgb, box) >= PINK_TICKED:
                    self.ticked_keys.add(k)
                    continue
                self.last_ticked = k
                self.retried_tick = False
                return FilterStep("tick", f"tick:{k}", box=click_box(box))
            if missing:
                return self._fail(f"filter_option_missing:{','.join(missing)}")
            if count is None:
                return self._hold("filter_count_unreadable", "filter_setup_failed")
            self.filtered = count
            if count == 0:
                self.zero_matches = True
                self.phase = "zero_reset"
                return FilterStep("reset", "filter_zero_matches_reset")
            self.phase = "applying"
            return FilterStep("apply", "filter_apply")

        if self.phase == "zero_reset":
            self.phase = "zero_close"
            return FilterStep("cancel", "filter_zero_matches_close")

        return FilterStep("cancel", "filter_unexpected_phase")
