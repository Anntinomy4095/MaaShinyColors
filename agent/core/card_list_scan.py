"""Self-scrolling read-only scan of the home アイドル一覧 (P / S tabs) for the resources page (pure; no Maa import).

The user asked that Maa itself scrolls the S and P card lists so the resources tab can read every owned card
. This module is the decision core; ``card_scan_actions`` binds it to the ``SC.CardScan.*`` Pipeline
(all nodes ``enabled: false`` until the action-table entries exist and a supervised run passed).

Flow per tab (``tabs`` option, default support then produce)::

    tab not selected      -> tap_tab (once; a second failure stops)
    list not at the top   -> scroll up until the scrollbar thumb is at the top or the content stops moving
    scan                  -> read every tile on the frame, scroll down one step, measure the content shift
                             against the previous frame (>= one tile row of overlap required), repeat until the
                             scrollbar thumb is at the bottom or the content no longer moves
    next tab / leave      -> ``leave`` (the Pipeline taps back to the idol portal, then back home)

Every decision is bound to one frame and bounded: ``max_scrolls_per_tab``, ``max_frames``, ``max_holds`` (frames that
need a re-capture, e.g. tiles still loading). The scan never changes the sort or the filter: an active filter
(「絞り込みON」) stops the scan (cards would be hidden), any readable sort key/direction is accepted but must stay the
same for the whole tab (a change mid-scan stops). ``required_order`` can demand a specific order; a mismatch stops
instead of re-sorting (the 並び替え dialog has no action-table entries).

Geometry is measured on native 1280x720 frames of the home アイドル一覧 (third demo recording -02/-03 and
``owned-levels-20261007/idol-list-lv-001.png``):

- title OCR 「アイドル一覧」 at [44..48, 11..18, 158..164, 37..47] (OCR often reads 「アイドルー覧」);
- left tabs: selected label pink (RGB 230-255/40-140/110-200): プロデュースアイドル 967 px in (28,184,150,62),
  サポートアイドル 874 px in (28,270,150,62), every other tab 0 px; a modal dialog dims all to 0;
- 絞り込み [790..793,111,98..100,29..30] (「絞り込みON」 [772,111,144,32] when active), sort [997..1020,111..114,..]
  (デフォルト / Lv順 / 加入順), direction [1153..1157,110,76..80,33..34] (▼降順 / ▲昇順);
- grid: 7 columns x 138 px from x 267, rows 154 px, tiles 108 px, viewport y 170..680 (``card_inventory``);
- scrollbar: dark track (RGB ~119/110/122) at x 1239..1243, y 169..697; the thumb is a white gap ~43 px long
  (top position y 191 = list top, bottom edge y 675 = list end on -02 #48); while the list loads the whole track
  is white (-02 #19/#54).

The scroll step is not known yet (the recordings hold no wheel events and their frames are seconds apart, so
consecutive frames never overlap): the content shift is measured on every step. A down step outside
[154, 356] px (one row .. viewport - one row; only the step that reaches the list end may be shorter) stops the tab as
``overlap_lost`` (partial result, ``complete=False``). Each step's dy / overlap / thumb / at_bottom is kept in the tab
summary (``shifts``) for the supervised calibration run.
"""
from __future__ import annotations

import bisect
import collections
import dataclasses
import hashlib
import re
import time
import unicodedata
from typing import Any, Callable, Iterable, Mapping

CANVAS = (1280, 720)
TITLE_ROI = (40, 8, 220, 52)
TITLE_PATTERN = re.compile(r"アイドル.?覧")
TAB_TEXT_ROI = {
    "fes": (28, 100, 150, 62), "produce": (28, 184, 150, 62), "support": (28, 270, 150, 62),
    "produce_room": (28, 356, 150, 62), "support_room": (28, 442, 150, 62), "knowhow": (28, 528, 150, 62),
}
SCAN_TABS = ("support", "produce")
TAB_SELECTED_MIN = 500
TAB_UNSELECTED_MAX = 40
PINK_LOWER = (230, 40, 110)
PINK_UPPER = (255, 140, 200)
FILTER_BOX = (760, 104, 176, 52)
SORT_BOX = (960, 104, 180, 52)
DIRECTION_BOX = (1144, 104, 104, 52)
SORT_KEYS = ("デフォルト", "Lv順", "特訓回数順", "加入順", "リリース順", "楽曲適性", "パフォーマンス適性", "環境適性",
             "Vocal順", "Dance順", "Visual順", "メンタル順", "思い出アピールLv順", "アイドル順", "ユニット順")
DIRECTIONS = {"降順": "desc", "昇順": "asc"}
ARROWS = "▼▲▽△↓↑"
FILTER_OFF = "絞り込み"

SCROLLBAR_X = (1239, 1244)
TRACK_Y = (150, 700)
TRACK_ENDS = ((160, 180), (688, 702))
TRACK_DARK_MAX = 170          # mean V of the track; the thumb and the panel are ~255
THUMB_TOP_AT_TOP = 194        # measured 191 at the list top
THUMB_BOTTOM_AT_END = 672     # measured 675 at the list end
VIEWPORT = (170, 680)
STRIP_X = (267, 1203, 3)
ROW_PITCH = 154
MIN_OVERLAP = 154             # one full tile row must be visible before and after a step
VIEWPORT_HEIGHT = VIEWPORT[1] - VIEWPORT[0]
# Accepted displacement of one down step in the scan phase (calibration 9a): at least one
# row (a smaller notch is not guessed at; only the last step that reaches the end of the list may be shorter) and at
# most viewport - one row, so that a full row stays visible in both frames. ``content_shift`` never matches beyond it.
STEP_MIN_PX = ROW_PITCH
STEP_MAX_PX = VIEWPORT_HEIGHT - MIN_OVERLAP
SHIFT_MATCH_MAX = 12.0        # mean abs grey difference of the overlap (same frame ~0-1; live 2026-10-08 fading thumbnails up to ~8.5; unrelated ~22-35)
SHIFT_STILL_MAX = 2           # |dy| <= this is "did not move"
DEFAULT_MAX_SCROLLS = 30
DEFAULT_MAX_FRAMES = 150
DEFAULT_MAX_HOLDS = 4
# 2026-10-24: the wheel nodes wait 1 s instead of 5 s (that only respected the old host limit of 12 inputs per action and
# minute; it is 30 now). The list coasts after a wheel: a capture is read only once the content has not moved since the
# previous capture (best shift |dy| <= SHIFT_STILL_MAX within +-SETTLE_SEARCH px; fading thumbnails still match), with
# at most SETTLE_FRAMES_MAX captures per wheel (``settle`` decisions: no input, a short re-capture). The session also
# keeps the wheel under the host limit: at most PACE[0] wheels in PACE[1] s.
SETTLE_SEARCH = 12
SETTLE_FRAMES_MAX = 6
PACE = (56, 61.0)
FIRST_ROW_LEAD = 14


def list_has_tiles(image_rgb) -> bool:
    """True when row 1 tile 0 holds non-blank art (distinguishes a <=1-page list without scrollbar from loading/empty)."""
    import numpy as np

    rgb = _asarray(image_rgb)
    patch = rgb[184:292, 267:375]
    if not patch.size:
        return False
    non_white = float((patch.min(axis=2) < 230).mean())
    return float(patch.std()) > 18.0 and non_white > 0.15


def list_still(prev_strip, cur_strip) -> bool:
    """True when the viewport content did not move between two consecutive captures."""
    import numpy as np

    height = prev_strip.shape[0]
    best = (float("inf"), None)
    for dy in range(-SETTLE_SEARCH, SETTLE_SEARCH + 1):
        if dy >= 0:
            diff = float(np.abs(prev_strip[dy:] - cur_strip[:height - dy]).mean())
        else:
            diff = float(np.abs(prev_strip[:height + dy] - cur_strip[-dy:]).mean())
        if diff < best[0]:
            best = (diff, dy)
    return best[0] <= SHIFT_MATCH_MAX and abs(best[1]) <= SHIFT_STILL_MAX


def card_thumbnails_loading(image_rgb) -> bool:
    """Recognise the grey avatar placeholders, independently of card identity (native 2026-10-09 first page)."""
    import numpy as np

    rgb = _asarray(image_rgb)
    placeholders = 0
    for column in range(7):
        x = 267 + column * 138
        patch = rgb[201:261, x + 20:x + 88].astype(float)
        luminance = patch.mean(axis=2)
        grey = float((np.ptp(patch, axis=2) < 4).mean())
        avatar_bands = float(((abs(luminance - 195) < 10) | (abs(luminance - 240) < 10)).mean())
        if grey >= 0.98 and avatar_bands >= 0.85 and 10 < float(luminance.std()) < 30:
            placeholders += 1
    return placeholders >= 2


# ---- frame readers --------------------------------------------------------------------------------------------
def _asarray(image_rgb):
    import numpy as np

    image = np.asarray(image_rgb)
    if image.ndim != 3 or image.shape[2] < 3 or (image.shape[1], image.shape[0]) != CANVAS:
        raise ValueError(f"画面必须是 1280×720 RGB，实际 {getattr(image, 'shape', None)}")
    return image[:, :, :3]


def pink_count(image_rgb, roi) -> int:
    import numpy as np

    x, y, w, h = roi
    region = _asarray(image_rgb)[y:y + h, x:x + w].astype(int)
    return int(((region >= PINK_LOWER) & (region <= PINK_UPPER)).all(axis=2).sum())


def selected_tab(image_rgb) -> str | None:
    """The one left tab whose label is pink; None when none or several are (dialog, loading, other page)."""
    counts = {name: pink_count(image_rgb, roi) for name, roi in TAB_TEXT_ROI.items()}
    selected = [n for n, c in counts.items() if c >= TAB_SELECTED_MIN]
    if len(selected) != 1 or any(c > TAB_UNSELECTED_MAX for n, c in counts.items() if n != selected[0]):
        return None
    return selected[0]


@dataclasses.dataclass(frozen=True)
class Scrollbar:
    status: str                    # ok | loading | absent
    thumb_top: int | None = None
    thumb_bottom: int | None = None

    @property
    def at_top(self):
        return self.status == "ok" and self.thumb_top <= THUMB_TOP_AT_TOP

    @property
    def at_bottom(self):
        return self.status == "ok" and self.thumb_bottom >= THUMB_BOTTOM_AT_END

    def to_dict(self):
        return dataclasses.asdict(self) | {"at_top": self.at_top, "at_bottom": self.at_bottom}


def read_scrollbar(image_rgb) -> Scrollbar:
    import numpy as np

    image = _asarray(image_rgb)
    x0, x1 = SCROLLBAR_X
    y0, y1 = TRACK_Y
    column = image[y0:y1, x0:x1].astype(float).mean(axis=(1, 2))
    dark = np.nonzero(column < TRACK_DARK_MAX)[0]
    if len(dark) == 0:
        return Scrollbar("absent")
    top, bottom = int(dark.min()), int(dark.max())
    # the list's track spans y 169..697 (measured); anything else is another page or another list
    if not (TRACK_ENDS[0][0] <= top + y0 <= TRACK_ENDS[0][1] and TRACK_ENDS[1][0] <= bottom + y0 <= TRACK_ENDS[1][1]):
        return Scrollbar("absent")
    gaps = np.nonzero(column[top:bottom + 1] >= TRACK_DARK_MAX)[0]
    if len(gaps) == 0:
        return Scrollbar("absent")
    runs, start, prev = [], gaps[0], gaps[0]
    for g in gaps[1:]:
        if g != prev + 1:
            runs.append((start, prev))
            start = g
        prev = g
    runs.append((start, prev))
    s, e = max(runs, key=lambda r: r[1] - r[0])
    thumb_top, thumb_bottom = int(s + top + y0), int(e + top + y0)
    # The whole track is white: the list is (re)loading. A filtered list of a page and a half has a thumb of 314 px
    # (live 2027-01-02, y 191..504): length alone made it "loading", then "fits on the screen".
    if thumb_top <= THUMB_TOP_AT_TOP and thumb_bottom >= THUMB_BOTTOM_AT_END:
        return Scrollbar("loading", thumb_top, thumb_bottom)
    return Scrollbar("ok", thumb_top, thumb_bottom)


MAX_INPUT_REFUSALS = 3     # host refusals of a non-consuming wheel/tab per scan before it stops
# Fallbacks instead of a stop (「许多任务仅仅不确定就中断而且无法继续…需要兜底」):
STILL_RETRIES = 2          # a down wheel that did not move the list (not at the end): the same wheel again, then the tab
                           # ends as content_stuck (incomplete), never as a complete list (before: content_stopped)
RECOVER_UP_STEPS = 2       # overlap lost: up wheels that try to find a remembered position again
MAX_RECOVERIES = 4         # overlap losses per tab that are recovered; the next one ends the tab incomplete
HISTORY = 6                # remembered (offset, strip) positions per tab for the recovery


def content_strip(image_rgb):
    """Grey viewport strip used for the shift measurement (columns subsampled)."""
    import numpy as np

    image = _asarray(image_rgb).astype(np.float32)
    grey = image @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    x0, x1, step = STRIP_X
    return grey[VIEWPORT[0]:VIEWPORT[1], x0:x1:step]


def content_shift(prev_strip, cur_strip, direction: str) -> tuple[int | None, float]:
    """(dy, score): content moved up by ``dy`` px (down-scroll > 0, up-scroll < 0) with at least ``MIN_OVERLAP`` px of
    overlap, or (None, best score) when no shift in the scroll direction matches."""
    import numpy as np

    height = prev_strip.shape[0]
    limit = height - MIN_OVERLAP
    sign = 1 if direction in ("down", "down_fast") else -1
    best = (float("inf"), None)
    for step in range(0, limit + 1):
        dy = sign * step
        if dy >= 0:
            diff = float(np.abs(prev_strip[dy:] - cur_strip[:height - dy]).mean())
        else:
            diff = float(np.abs(prev_strip[:height + dy] - cur_strip[-dy:]).mean())
        if diff < best[0]:
            best = (diff, dy)
    score, dy = best
    if score > SHIFT_MATCH_MAX:
        return None, round(score, 2)
    return dy, round(score, 2)


def _clean(text):
    if not isinstance(text, str):
        return None
    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).strip(ARROWS)
    return re.sub(r"(?i)^lv", "Lv", text) or None


@dataclasses.dataclass(frozen=True)
class ListOrder:
    key: str            # one of SORT_KEYS (native text)
    direction: str      # desc | asc

    def to_dict(self):
        return dataclasses.asdict(self)


def parse_order(sort_text, direction_text, filter_text, *, allow_filter: bool = False) -> tuple[ListOrder | None, list[str]]:
    """Any readable known sort; by default the filter must be the plain 「絞り込み」 label (「絞り込みON」 -> filter_active)."""
    reasons = []
    sort, direction, flt = _clean(sort_text), _clean(direction_text), _clean(filter_text)
    if flt is None:
        reasons.append("filter_unreadable")
    elif flt != FILTER_OFF and not allow_filter:
        reasons.append("filter_active:" + flt)
    if sort is None:
        reasons.append("sort_unreadable")
    elif sort not in SORT_KEYS:
        reasons.append("sort_unknown:" + sort)
    if direction is None:
        reasons.append("direction_unreadable")
    elif direction not in DIRECTIONS:
        reasons.append("direction_unknown:" + direction)
    if reasons:
        return None, reasons
    return ListOrder(sort, DIRECTIONS[direction]), []


# ---- options / decisions ---------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class ScanOptions:
    tabs: tuple = SCAN_TABS
    max_scrolls_per_tab: int = DEFAULT_MAX_SCROLLS
    max_frames: int = DEFAULT_MAX_FRAMES
    max_holds: int = DEFAULT_MAX_HOLDS
    required_order: tuple | None = None      # e.g. ("Lv順", "desc"); None accepts any stable order
    detail_check: bool = False               # opt-in after supervised verification; disabled by default
    max_detail_checks: int = 20              # per scan: bounded tap + back pairs
    fast_scroll: bool = False                # adaptive -110 wheel after -60 step calibration
    stop_below_ssr: bool = False             # in デフォルト▼降順, finish tab once bottom row is all SR/R/N
    categories: tuple = ()                   # 登場種類 keys (in-game 絞り込み)
    scan_id: str | None = None
    resume_record: str | None = None

    @classmethod
    def from_params(cls, data: Mapping[str, Any] | None) -> "ScanOptions":
        from agent.core import card_scan_filter as cf

        data = dict(data or {})
        unknown = set(data) - {f.name for f in dataclasses.fields(cls)}
        if unknown:
            raise ValueError(f"卡牌扫描选项未知: {sorted(unknown)}")
        if "tabs" in data:
            data["tabs"] = tuple(data["tabs"])
        if "categories" in data:
            data["categories"] = cf.normalize_categories(data["categories"])
        if data.get("required_order") is not None:
            data["required_order"] = tuple(data["required_order"])
        options = cls(**data)
        if not options.tabs or len(set(options.tabs)) != len(options.tabs) or not set(options.tabs) <= set(SCAN_TABS):
            raise ValueError("tabs 须为 support/produce 的非空不重复列表")
        for bname in ("detail_check", "fast_scroll", "stop_below_ssr"):
            if type(getattr(options, bname)) is not bool:
                raise ValueError(f"{bname} 须为布尔值")
        if options.scan_id is not None and (not isinstance(options.scan_id, str)
                                            or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", options.scan_id)):
            raise ValueError("scan_id 无效")
        if options.resume_record not in (None, "latest", "none"):
            raise ValueError("resume_record 须为 latest 或 none")
        for name, high in (("max_scrolls_per_tab", 120), ("max_frames", 600), ("max_holds", 20),
                           ("max_detail_checks", 50)):
            value = getattr(options, name)
            if type(value) is not int or not 0 <= value <= high:
                raise ValueError(f"{name} 须为 0..{high} 的整数")
        if options.required_order is not None and (len(options.required_order) != 2
                                                   or options.required_order[0] not in SORT_KEYS
                                                   or options.required_order[1] not in DIRECTIONS.values()):
            raise ValueError("required_order 须为 (排序键, desc|asc)")
        return options


@dataclasses.dataclass(frozen=True)
class Decision:
    kind: str                     # tap_tab | scroll | tap_tile | filter_* | settle | hold | leave | stop
    reason: str
    tab: str | None = None
    direction: str | None = None
    notes: tuple = ()
    slot_id: str | None = None
    box: tuple | None = None

    def to_dict(self):
        return dataclasses.asdict(self) | {"notes": list(self.notes),
                                           "box": list(self.box) if self.box is not None else None}


@dataclasses.dataclass
class TabState:
    name: str
    phase: str = "enter"          # enter | seek_top | scan | done
    order: ListOrder | None = None
    tapped: bool = False
    scrolls: int = 0
    frames: int = 0
    offset: int = 0               # content px scrolled since the scan phase started
    complete: bool = False
    end_reason: str | None = None
    slots: dict = dataclasses.field(default_factory=dict)   # (abs_row, col) -> best record status
    shifts: list = dataclasses.field(default_factory=list)
    history: list = dataclasses.field(default_factory=list) # (offset, strip) of the last read positions (recovery)
    still_retries: int = 0
    recoveries: int = 0
    recover_steps: int = 0
    reseeked: bool = False
    steady_action: str | None = None
    steady_dy: int | None = None
    steady_hits: int = 0
    last_step_dy: dict = dataclasses.field(default_factory=dict)
    allow_fast_scroll: bool = True
    single_page: bool = False
    filter_cats: tuple = ()
    filter_plan: Any = None
    pending_end_reason: str | None = None
    expected_count: int | None = None
    resumed: bool = False
    resume_target_offset: int = 0
    resume_max_row: int = -1
    resume_anchors: dict = dataclasses.field(default_factory=dict)
    resume_order: tuple | None = None
    resume_verified: bool = False
    resume_disabled: bool = False
    saved_records: list = dataclasses.field(default_factory=list)
    row_anchors: dict = dataclasses.field(default_factory=dict)
    max_row: int = -1

    def summary(self):
        accepted = sum(1 for s in self.slots.values() if s == "accepted")
        return {"tab": self.name, "phase": self.phase, "complete": self.complete, "end_reason": self.end_reason,
                "order": None if self.order is None else self.order.to_dict(), "frames": self.frames,
                "scrolls": self.scrolls, "content_px": self.offset, "slots": len(self.slots),
                "slots_accepted": accepted, "slots_unresolved": len(self.slots) - accepted,
                "recoveries": self.recoveries, "reseeked": self.reseeked, "resumed": self.resumed,
                "expected_count": self.expected_count, "shifts": list(self.shifts)}


TileReader = Callable[[Any, str], list]     # (pil_frame, frame_name) -> owned_levels.read_frame records
TextReader = Callable[[Any, tuple], str | None]   # (rgb array, roi) -> text or None


def scan_scope(options: ScanOptions) -> dict:
    return {"tabs": list(options.tabs), "categories": list(options.categories),
            "stop_below_ssr": bool(options.stop_below_ssr)}


def _compact_record(rec: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(rec)
    if out.get("status") in OWNED:
        out.pop("alternatives", None)
    return out


class ScanSession:
    """One scan run. Call ``observe(frame)`` once per *new* capture; it returns the next Decision. After a ``scroll``
    or ``tap_tab`` decision the caller performs exactly that input (or nothing on ``hold``) and captures again."""

    def __init__(self, options: ScanOptions, read_tiles: TileReader, read_text: TextReader,
                 resume: Mapping[str, Any] | None = None):
        from agent.core import card_scan_filter as cf

        self.options = options
        self.read_tiles = read_tiles
        self.read_text = read_text
        self.tabs = [TabState(name) for name in options.tabs]
        self.index = 0
        self.records: list = []
        self.frames = 0
        self.holds = 0
        self.pending: tuple | None = None       # ("scroll", direction) | ("tap_tab", tab) | ("filter_*", ...)
        self.prev_strip = None
        self.final: Decision | None = None
        self.log: list = []
        self.settle_prev = None                 # content strip of the last capture after a wheel (list_still)
        self.settle_frames = 0
        self.settled = True                     # the capture after the last wheel was proven still
        self.settle = {"still": 0, "holds": 0, "pace_holds": 0}
        self.wheels: collections.deque = collections.deque()   # clock() of each wheel (PACE)
        self.clock: Callable[[], float] = time.monotonic
        self.unsure_scroll = False              # the last wheel was refused by the host: it may not have moved
        self.input_refusals = 0
        self.detail_checks = 0
        self.detail_checked_slots: set[tuple[str, tuple[int, int]]] = set()
        self.pending_detail: dict | None = None
        self.detail_read_done: bool = False
        self.last_frame_records: list[dict] = []
        self.resume_source: str | None = None
        self.resumed_slots = 0
        self.carried_records = 0

        for tab in self.tabs:
            if options.categories:
                tab.filter_cats = tuple(k for k in options.categories if k in cf.TAB_CATEGORIES[tab.name])
        if isinstance(resume, Mapping) and resume.get("scope") == scan_scope(options):
            self.resume_source = resume.get("scan_id")
            by_tab: dict[str, list] = collections.defaultdict(list)
            for rec in resume.get("records") or ():
                if isinstance(rec, Mapping) and rec.get("tab") in TAB_KIND:
                    by_tab[rec["tab"]].append(dict(rec))
            ckpts = resume.get("tab_checkpoints") or {}
            for tab in self.tabs:
                ckpt = ckpts.get(tab.name)
                if not isinstance(ckpt, Mapping):
                    continue
                tab.saved_records = by_tab.get(tab.name, [])
                if ckpt.get("complete") is True:
                    tab.complete = True
                    tab.end_reason = ckpt.get("end_reason") or "scrollbar_at_end"
                    tab.order = ListOrder(*ckpt["order"]) if ckpt.get("order") else None
                    tab.scrolls = int(ckpt.get("scrolls") or 0)
                    tab.offset = int(ckpt.get("max_offset") or 0)
                    tab.max_row = int(ckpt.get("max_row", -1))
                    tab.row_anchors = dict(ckpt.get("row_anchors") or {})
                    tab.resumed = True
                    tab.phase = "done"
                    for rec in tab.saved_records:
                        self.records.append(rec)
                        if rec.get("abs_slot"):
                            key = tuple(rec["abs_slot"])
                            if tab.slots.get(key) != "accepted":
                                tab.slots[key] = rec.get("status")
                            if rec.get("status") in OWNED:
                                self.resumed_slots += 1
                elif int(ckpt.get("max_offset") or 0) > 0 and isinstance(ckpt.get("row_anchors"), Mapping) and "0" in ckpt["row_anchors"]:
                    tab.resume_target_offset = int(ckpt["max_offset"])
                    tab.resume_max_row = int(ckpt.get("max_row", -1))
                    tab.resume_anchors = {int(k): list(v) for k, v in ckpt["row_anchors"].items() if str(k).isdigit()}
                    tab.resume_order = tuple(ckpt["order"]) if ckpt.get("order") else None
        self._skip_done_tabs()

    def _skip_done_tabs(self):
        while self.index < len(self.tabs):
            tab = self.tabs[self.index]
            if tab.phase == "done":
                self.index += 1
                continue
            if self.options.categories and not tab.filter_cats:
                tab.phase, tab.end_reason, tab.complete = "done", "filter_empty_for_tab", True
                self.index += 1
                continue
            break

    def input_refused(self) -> bool:
        """The host refused the last wheel/tab/tile input (live 2026-11-27: ``frame_changed_after_audit_no_retry`` after 71
        good wheels). The next fresh frame decides: unmoved -> the same step again; moved one normal step -> counted as
        that step (its overlap is checked as usual). Bounded; False = stop."""
        self.input_refusals += 1
        if self.input_refusals > MAX_INPUT_REFUSALS:
            self._decide(Decision("stop", "input_refused", notes=(f"refusals={self.input_refusals}",)))
            return False
        if self.pending_detail is not None:
            self.pending_detail = None
            self.detail_read_done = False
            self.pending = None
        elif self.pending is not None and self.pending[0] == "scroll":
            self.unsure_scroll = True
        elif self.pending is not None and self.pending[0] == "tap_tab" and self.tab is not None:
            self.tab.tapped = False             # not sent (or not shown): the tab may be tapped again
            self.pending = None
        elif self.pending is not None and str(self.pending[0]).startswith("filter_") and self.tab is not None and self.tab.filter_plan is not None:
            if self.pending[0] == "filter_tick":
                self.tab.filter_plan.last_ticked = None
                self.tab.filter_plan.retried_tick = False
            self.pending = None
        self.log.append({"frame": self.frames, "input_refused": self.input_refusals})
        return True

    # -- helpers
    @property
    def tab(self) -> TabState | None:
        return self.tabs[self.index] if self.index < len(self.tabs) else None

    def _decide(self, decision: Decision, **note):
        self.log.append({"frame": self.frames, "tab": None if self.tab is None else self.tab.name,
                         **decision.to_dict(), **note})
        if decision.kind in ("stop", "leave"):
            self.final = decision
        if decision.kind in ("scroll", "tap_tab") or decision.kind.startswith("filter_"):
            self.pending = (decision.kind, decision.direction or decision.tab)
        elif decision.kind == "tap_tile":
            self.pending = ("tap_tile", decision.slot_id)
        if decision.kind == "scroll":
            self.settled, self.settle_prev, self.settle_frames = False, None, 0
            self.wheels.append(self.clock())
        return decision

    def _settling(self, rgb):
        """After a wheel, before any OCR: a settle decision until the list is proven still, then the host pace."""
        if not self.settled:
            strip = content_strip(rgb)
            prev, self.settle_prev = self.settle_prev, strip
            self.settle_frames += 1
            tab = self.tab
            pending = self.pending
            # 1-frame settle fast path once this wheel action's steady displacement has been calibrated twice.
            if (prev is None and tab is not None and tab.phase in ("scan", "fast_skip")
                    and pending is not None and pending[0] == "scroll"
                    and tab.steady_action == pending[1] and tab.steady_hits >= 2
                    and tab.steady_dy is not None and self.prev_strip is not None
                    and self.prev_strip.shape == strip.shape):
                dy, score = content_shift(self.prev_strip, strip, pending[1])
                if dy is not None and score <= 5.0 and abs(dy - tab.steady_dy) <= 6:
                    self.settled, self.settle_prev = True, None
                    self.settle["still"] += 1
            if not self.settled:
                if prev is None or prev.shape != strip.shape or not list_still(prev, strip):
                    if self.settle_frames > SETTLE_FRAMES_MAX:
                        # still moving (animated tiles): read it anyway; the overlap check decides whether it fits
                        self.settled, self.settle_prev = True, None
                        self.log.append({"frame": self.frames, "settle": "not_still_read_anyway"})
                        return None
                    self.settle["holds"] += 1
                    return self._decide(Decision("settle", "list_moving"))
                self.settled, self.settle_prev = True, None
                self.settle["still"] += 1
        count, window = PACE
        now, sent = self.clock(), self.wheels
        while sent and now - sent[0] >= window:
            sent.popleft()
        if len(sent) >= count:
            self.settle["pace_holds"] += 1
            return self._decide(Decision("settle", "host_pace", notes=(f"wait={window - (now - sent[0]):.1f}s",)))
        return None

    def _hold(self, reason):
        self.holds += 1
        if self.holds > self.options.max_holds:
            return self._decide(Decision("stop", "hold_budget_exhausted", notes=(reason,)))
        return self._decide(Decision("hold", reason))

    def _next_tab(self, end_reason):
        tab = self.tab
        if tab.filter_plan is not None and tab.filter_plan.leaves_filter:
            tab.pending_end_reason = end_reason
            step = tab.filter_plan.request_restore()
            return self._decide(Decision("filter_open", step.reason))
        tab.phase, tab.end_reason = "done", end_reason
        tab.complete = end_reason in ("scrollbar_at_end", "content_stopped", "rarity_cutoff",
                                      "filter_zero_matches", "filter_empty_for_tab")
        self.index += 1
        self._skip_done_tabs()
        self.prev_strip = None
        if self.tab is None:
            return self._decide(Decision("leave", "all_tabs_scanned"))
        return None

    def observe_popup(self, rgb, items: list[dict], count_text: str | None):
        from agent.core import card_scan_filter as cf

        tab = self.tab
        if tab is None or tab.filter_plan is None:
            return cf.FilterStep("cancel", "no_filter_plan")
        step = tab.filter_plan.observe_popup(rgb, items, count_text)
        self.log.append({"frame": self.frames, "tab": tab.name, "filter_step": step.kind,
                         "reason": step.reason, "phase": tab.filter_plan.phase,
                         "filtered": tab.filter_plan.filtered})
        if step.kind == "scroll":
            self.wheels.append(self.clock())
        elif step.kind == "stop":
            self._decide(Decision("stop", step.reason))
        return step

    def _will_fast_scroll(self, tab: TabState) -> bool:
        return (self.options.fast_scroll and tab.allow_fast_scroll
                and ((tab.steady_action == "down_fast")
                     or (tab.steady_action == "down" and tab.steady_hits >= 2
                         and tab.steady_dy is not None and tab.steady_dy <= 175)))

    def _bottom_row_below_ssr(self, tab: TabState) -> bool:
        bottom_rows = [int(r["abs_slot"][0]) for r in self.last_frame_records
                       if not r.get("blank") and r.get("abs_slot")]
        if not bottom_rows:
            return False
        max_r = max(bottom_rows)
        row_records = [r for r in self.records
                       if r.get("tab") == tab.name and not r.get("blank")
                       and r.get("abs_slot") and int(r["abs_slot"][0]) == max_r]
        has_low_tier = False
        for r in row_records:
            rarity = str(r.get("rarity") or "").removeprefix("P_").removeprefix("S_")
            tier = r.get("frame_tier")
            if tier == "rainbow" or rarity in ("UR", "SSR"):
                return False
            if tier in ("gold", "silver") or rarity in ("SR", "R", "N"):
                has_low_tier = True
        return has_low_tier

    def _next_detail_tile(self, tab: TabState, strip, *, at_bottom: bool = False) -> Decision | None:
        """Next rejected/uncertain non-blank tile visible on this frame to inspect on its detail page, if any."""
        from agent.core import card_detail as cd

        if not self.options.detail_check or self.detail_checks >= self.options.max_detail_checks:
            return None
        defer_y = VIEWPORT[0] + ((2 * ROW_PITCH if self._will_fast_scroll(tab) else ROW_PITCH) + 10)
        for r in self.last_frame_records:
            if r.get("tab") != tab.name or r.get("blank") or r.get("status") != "rejected":
                continue
            if not at_bottom and not tab.single_page and r["box"][1] >= defer_y:
                continue
            abs_slot = tuple(r["abs_slot"])
            slot_key = (tab.name, abs_slot)
            if slot_key in self.detail_checked_slots or tab.slots.get(abs_slot) in OWNED:
                continue
            lead = TAB_KIND[tab.name]
            cands = list(dict.fromkeys([
                c for c in [r.get("candidate"), *(a.get("id") for a in r.get("alternatives") or () if isinstance(a, Mapping))]
                if isinstance(c, str) and c.startswith(lead)
            ]))
            if not cands:
                continue
            mapped = cd.tile_slot_for_box(r["box"])
            if mapped is None:
                continue
            self.detail_checks += 1
            self.detail_checked_slots.add(slot_key)
            self.detail_read_done = False
            self.pending_detail = {
                "tab": tab.name, "abs_slot": abs_slot, "slot_id": mapped[0], "action_id": mapped[1],
                "box": list(r["box"]), "strip": strip, "candidates": cands, "record": r,
            }
            return self._decide(
                Decision("tap_tile", "detail_check", tab=tab.name, slot_id=mapped[0]),
                abs_slot=list(abs_slot), candidates=cands[:5],
            )
        return None

    def _commit_detail_record(self, pd: Mapping[str, Any], card_id: str, reading_lv: int | None,
                              reading_lb: int | None, card_meta: Mapping[str, Any],
                              *, match_reason: str = "detail_verified") -> None:
        orig = pd["record"]
        stars = orig.get("stars") or {}
        stars_lb = stars.get("count") if stars.get("status") == "accepted" else None
        lb = reading_lb if reading_lb is not None else stars_lb
        lv = reading_lv if reading_lv is not None else (orig.get("level") if pd["tab"] == "support" else None)
        status = "accepted" if (lb is not None and (pd["tab"] == "produce" or lv is not None)) else "partial"
        record = {
            "frame": f"{pd['tab']}#detail-{self.detail_checks}", "tab": pd["tab"], "slot": orig["slot"],
            "box": list(orig["box"]), "abs_slot": list(pd["abs_slot"]), "card_id": card_id,
            "status": status, "match": "accepted", "match_reason": match_reason, "detail_verified": True,
            "rarity": card_meta.get("rarity") or orig.get("rarity"),
            "level": lv, "limit_break": lb, "confidence": 0.99, "stars": orig.get("stars"), "reasons": [],
        }
        self.records.append(record)
        tab = next((t for t in self.tabs if t.name == pd["tab"]), None)
        if tab is not None:
            tab.slots[pd["abs_slot"]] = status
            r_idx, c_idx = pd["abs_slot"]
            tab.row_anchors.setdefault(str(r_idx), [None] * GRID_COLS)[c_idx] = card_id
            if r_idx > tab.max_row:
                tab.max_row = r_idx

    def observe_detail(self, rgb, meta: Mapping[str, Mapping[str, Any]]) -> dict:
        """Read one open detail frame for ``pending_detail`` and record a confirmed reading when valid."""
        from agent.core import card_detail as cd

        if self.pending_detail is None:
            raise RuntimeError("no pending detail check")
        pd = self.pending_detail
        reading = cd.read_detail(rgb, self.read_text, meta, pd["tab"], pd["candidates"])
        self.detail_read_done = True
        if reading.status == "confirmed":
            self._commit_detail_record(
                pd, reading.card_id, reading.level, reading.limit_break,
                meta.get(reading.card_id) or {}, match_reason="detail_verified",
            )
        elif (reading.reason == "not_the_tapped_tile" and reading.card_id
              and reading.card_id.startswith(TAB_KIND[pd["tab"]])):
            taken = {r.get("card_id") for r in self.records if r.get("tab") == pd["tab"] and r.get("status") in OWNED}
            orig = pd["record"]
            orig_lv = orig.get("level") if pd["tab"] == "support" else None
            stars = orig.get("stars") or {}
            stars_lb = stars.get("count") if stars.get("status") == "accepted" else None
            lv_conflict = orig_lv is not None and reading.level is not None and orig_lv != reading.level
            lb_conflict = stars_lb is not None and reading.limit_break is not None and stars_lb != reading.limit_break
            same_idol = bool(orig.get("candidate")) and reading.card_id[3:6] == str(orig["candidate"])[3:6]
            lv_agree = orig_lv is not None and reading.level is not None and orig_lv == reading.level
            lb_agree = stars_lb is not None and reading.limit_break is not None and stars_lb == reading.limit_break
            if (reading.card_id not in taken and not lv_conflict and not lb_conflict
                    and (same_idol or lv_agree or lb_agree)):
                pd["deferred_detail"] = {
                    "card_id": reading.card_id, "level": reading.level, "limit_break": reading.limit_break,
                    "meta": dict(meta.get(reading.card_id) or {}),
                }
            else:
                pd["disproven_candidates"] = list(pd["candidates"])
        self.log.append({"frame": self.frames, "tab": pd["tab"], "detail_check": reading.to_dict(),
                         "abs_slot": list(pd["abs_slot"])})
        return reading.to_dict()

    # -- main entry
    def observe(self, frame) -> Decision:
        """``frame``: 1280x720 PIL image of the list (RGB)."""
        import numpy as np

        if self.final is not None:
            return self.final
        if self.tab is None:
            return self._decide(Decision("leave", "all_tabs_scanned"))
        self.frames += 1
        if self.frames > self.options.max_frames:
            return self._decide(Decision("stop", "frame_budget_exhausted"))
        rgb = np.asarray(frame.convert("RGB"))
        pending = self.pending     # retain the last movement while a loading frame asks for re-observation
        waiting = self._settling(rgb)
        if waiting is not None:
            return waiting
        title = self.read_text(rgb, TITLE_ROI)
        if not title or not TITLE_PATTERN.search(title):
            return self._hold("title_not_read")
        current_tab = selected_tab(rgb)
        bar = read_scrollbar(rgb)
        if current_tab is None:
            return self._hold("tab_unreadable")
        tab = self.tab
        if current_tab != tab.name:
            if bar.status == "loading" or card_thumbnails_loading(rgb):
                return self._hold("list_loading")
            if tab.tapped or pending is not None and pending[0] == "scroll":
                return self._decide(Decision("stop", "tab_switch_failed", notes=(current_tab,)))
            tab.tapped = True
            self.prev_strip = None
            return self._decide(Decision("tap_tab", "tab_not_selected", tab=tab.name))
        if card_thumbnails_loading(rgb):
            return self._hold("card_thumbnails_loading")
        filter_text = self.read_text(rgb, FILTER_BOX)
        if tab.filter_cats and tab.filter_plan is None:
            from agent.core import card_scan_filter as cf

            tab.filter_plan = cf.CardScanFilterPlan(tab.filter_cats)
        if tab.filter_plan is not None:
            if tab.filter_plan.phase == "failed":
                return self._decide(Decision("stop", tab.filter_plan.reason or "filter_setup_failed"))
            if tab.filter_plan.phase in ("open_requested", "applying", "restore_open", "restore_apply"):
                step = tab.filter_plan.observe_list(filter_text)
                if step.kind == "open":
                    return self._decide(Decision("filter_open", step.reason))
                if step.kind == "hold":
                    return self._hold(step.reason)
                if step.kind == "stop":
                    return self._decide(Decision("stop", step.reason))
                if step.kind == "done":
                    if tab.filter_plan.phase == "applied":
                        tab.expected_count = tab.filter_plan.filtered
                    elif tab.filter_plan.phase == "restored" and tab.pending_end_reason is not None:
                        end_reason, tab.pending_end_reason = tab.pending_end_reason, None
                        return self._finish_tab_or_restore(tab, end_reason)
            elif tab.filter_plan.phase == "zero_close":
                from agent.core import training_filter as tf

                if tf.filter_active(filter_text) is True:
                    step = tab.filter_plan.request_restore()
                    return self._decide(Decision("filter_open", step.reason))
                tab.filter_plan.phase = "zero_done"
                return self._finish_tab_or_restore(tab, "filter_zero_matches")
        if bar.status == "loading":
            if (tab.offset == 0 and tab.scrolls == 0 and not card_thumbnails_loading(rgb)
                    and list_has_tiles(rgb)):
                bar = Scrollbar("ok", THUMB_TOP_AT_TOP, THUMB_BOTTOM_AT_END)
                tab.single_page = True
            else:
                return self._hold("list_loading")
        allow_filter = bool(tab.filter_plan is not None and tab.filter_plan.phase == "applied")
        order, reasons = parse_order(self.read_text(rgb, SORT_BOX), self.read_text(rgb, DIRECTION_BOX),
                                     filter_text, allow_filter=allow_filter)
        if any(r.startswith("filter_active") for r in reasons):
            return self._decide(Decision("stop", "list_filter_active", notes=tuple(reasons)))
        if order is None:
            if all(r.endswith("_unreadable") for r in reasons):
                return self._hold("order_unreadable")
            return self._decide(Decision("stop", "list_sort_unknown", notes=tuple(reasons)))
        if tab.order is None:
            tab.order = order
            if tab.resume_order is not None and (order.key, order.direction) != tuple(tab.resume_order):
                tab.resume_disabled = True
                tab.resume_target_offset = 0
                tab.saved_records = []
                self.log.append({"frame": self.frames, "tab": tab.name, "resume_fallback": "resume_order_changed"})
            required = self.options.required_order
            if required is not None and (order.key, order.direction) != tuple(required):
                return self._decide(Decision("stop", "list_order_mismatch",
                                             notes=(f"{order.key}/{order.direction}", f"want {required[0]}/{required[1]}")))
        elif order != tab.order:
            return self._decide(Decision("stop", "list_order_changed", notes=(f"{tab.order.key}->{order.key}",)))
        if bar.status == "absent":
            return self._hold("scrollbar_unreadable")
        self.pending = None
        self.holds = 0
        tab.frames += 1
        strip = content_strip(rgb)
        if self.pending_detail is not None:
            pd = self.pending_detail
            self.pending_detail = None
            self.detail_read_done = False
            self.prev_strip = strip
            if not list_still(pd["strip"], strip):
                self.last_frame_records = []
                return self._lost(frame, tab, strip, bar, "detail_return_shifted")
            if pd.get("deferred_detail"):
                dd = pd["deferred_detail"]
                self._commit_detail_record(
                    pd, dd["card_id"], dd["level"], dd["limit_break"], dd["meta"],
                    match_reason="detail_verified_recovered",
                )
                self.log.append({"frame": self.frames, "tab": tab.name, "detail_recovered": dd["card_id"],
                                 "abs_slot": list(pd["abs_slot"])})
            elif pd.get("disproven_candidates"):
                disproven = set(pd["disproven_candidates"])
                target_slot = (pd["tab"], tuple(pd["abs_slot"]))
                for rec in self.records:
                    if _slot_key(rec) == target_slot:
                        rec["exclude"] = sorted(set(rec.get("exclude") or ()) | disproven)
                self.log.append({"frame": self.frames, "tab": tab.name,
                                 "detail_disproven": sorted(disproven), "abs_slot": list(pd["abs_slot"])})
            nxt = self._next_detail_tile(tab, strip, at_bottom=bar.at_bottom)
            if nxt is not None:
                return nxt
            if (self.options.stop_below_ssr and tab.order == ListOrder("デフォルト", "desc")
                    and self._bottom_row_below_ssr(tab)):
                return self._finish_tab_or_restore(tab, "rarity_cutoff")
            if bar.at_bottom:
                return self._finish_tab_or_restore(tab, "scrollbar_at_end")
            return self._scroll(tab, "down")
        if tab.phase == "recover":
            return self._on_recover(frame, tab, strip, bar)
        moved = None
        if pending is not None and pending[0] == "scroll" and self.prev_strip is not None:
            dy, score = content_shift(self.prev_strip, strip, pending[1])
            tab.shifts.append({"frame": self.frames, "direction": pending[1], "phase": tab.phase, "dy": dy,
                               "overlap_px": None if dy is None else VIEWPORT_HEIGHT - abs(dy), "score": score,
                               "thumb_top": bar.thumb_top, "thumb_bottom": bar.thumb_bottom,
                               "at_top": bar.at_top, "at_bottom": bar.at_bottom})
            if dy is None and tab.phase in ("scan", "fast_skip"):
                # A step without one full row of overlap could have skipped cards: find the position again.
                self.prev_strip = strip
                return self._lost(frame, tab, strip, bar, f"score={score}", was_fast=(pending[1] == "down_fast"))
            if (tab.phase == "scan" and pending[1] in ("down", "down_fast") and SHIFT_STILL_MAX < dy < STEP_MIN_PX
                    and not bar.at_bottom):
                # Shorter than one row (another machine's wheel notch, 2026-11-28): the overlap was measured, so the
                # step counts; the list just needs more wheels.
                self.log.append({"frame": self.frames, "tab": tab.name, "short_step": dy})
            moved = dy
        self.prev_strip = strip
        if tab.phase == "enter":
            tab.phase = "seek_top" if not bar.at_top else "scan"
        unsure, self.unsure_scroll = self.unsure_scroll, False
        if unsure and moved is not None and abs(moved) <= SHIFT_STILL_MAX:
            # the refused wheel did not move the list: take the same step again (it was never counted as a move)
            tab.scrolls -= 1
            if tab.phase == "seek_top" and not bar.at_top:
                return self._scroll(tab, "up")
            moved = None
        if tab.phase == "seek_top":
            if bar.at_top or (moved is not None and abs(moved) <= SHIFT_STILL_MAX):
                tab.phase, tab.offset = "scan", 0
            else:
                return self._scroll(tab, "up")
        # scan / fast_skip phase: account the step, read tiles (or skip if resuming), decide next step
        if moved is not None and pending[1] in ("down", "down_fast"):
            if abs(moved) <= SHIFT_STILL_MAX:
                if not bar.at_bottom and tab.still_retries < STILL_RETRIES:
                    tab.still_retries += 1           # the wheel did not take: the same step again (no re-read)
                    self.log.append({"frame": self.frames, "tab": tab.name, "still_retry": tab.still_retries})
                    return self._scroll(tab, "down")
                return self._finish_tab_or_restore(tab, "content_stopped" if bar.at_bottom else "content_stuck")
            tab.offset += moved
            tab.still_retries = 0
            if not bar.at_bottom:
                prev_dy = tab.last_step_dy.get(pending[1])
                tab.last_step_dy[pending[1]] = moved
                if prev_dy is not None and abs(moved - prev_dy) <= 4:
                    if tab.steady_action == pending[1]:
                        tab.steady_hits += 1
                    else:
                        tab.steady_action = pending[1]
                        tab.steady_hits = 2
                    tab.steady_dy = round((prev_dy + moved) / 2)
                elif tab.steady_action != pending[1]:
                    tab.steady_action, tab.steady_hits, tab.steady_dy = pending[1], 1, moved
        if tab.phase == "fast_skip":
            self._remember(tab, strip)
            if not bar.at_bottom and tab.offset < tab.resume_target_offset - ROW_PITCH:
                return self._scroll(tab, "down")
            tab.phase = "scan"
        was_frontier = (tab.resume_verified and not tab.resume_disabled and tab.resume_target_offset > 0
                        and tab.offset >= tab.resume_target_offset - ROW_PITCH)
        self.last_frame_records = self._read(frame, tab)
        if (tab.offset == 0 and tab.resume_target_offset > 0
                and not tab.resume_verified and not tab.resume_disabled):
            saved0 = tab.resume_anchors.get(0) or []
            cur0 = tab.row_anchors.get("0") or [None] * GRID_COLS
            expected = sum(1 for x in saved0 if x)
            matches = sum(1 for c in range(GRID_COLS) if c < len(saved0) and saved0[c] and cur0[c] == saved0[c])
            if expected > 0 and matches >= min(4, expected):
                tab.resume_verified = True
                tab.resumed = True
                self._apply_resume_carry(tab)
                self.log.append({"frame": self.frames, "tab": tab.name, "resume_verified": matches,
                                 "target_offset": tab.resume_target_offset})
                if not bar.at_bottom and tab.resume_target_offset > ROW_PITCH:
                    tab.phase = "fast_skip"
                    self._remember(tab, strip)
                    return self._scroll(tab, "down")
            else:
                tab.resume_disabled = True
                tab.resume_target_offset = 0
                tab.saved_records = []
                self.log.append({"frame": self.frames, "tab": tab.name, "resume_fallback": "anchor_mismatch"})
        elif was_frontier:
            self._verify_frontier_anchors(tab)
        self._remember(tab, strip)
        nxt = self._next_detail_tile(tab, strip, at_bottom=bar.at_bottom)
        if nxt is not None:
            return nxt
        if (self.options.stop_below_ssr and tab.order == ListOrder("デフォルト", "desc")
                and self._bottom_row_below_ssr(tab)):
            return self._finish_tab_or_restore(tab, "rarity_cutoff")
        if bar.at_bottom:
            return self._finish_tab_or_restore(tab, "scrollbar_at_end")
        return self._scroll(tab, "down")

    # -- fallbacks
    def _remember(self, tab, strip):
        tab.history.append((tab.offset, strip))
        del tab.history[:-HISTORY]

    def _lost(self, frame, tab, strip, bar, note, *, was_fast: bool = False):
        """Overlap lost: wheel up to a remembered position (its offset is known again), else re-read from the top once,
        else end this tab incomplete and go on with the next tab (never a stop of the whole scan)."""
        if was_fast:
            tab.allow_fast_scroll = False
            tab.steady_action, tab.steady_hits, tab.steady_dy = None, 0, None
        tab.recoveries += 1
        self.log.append({"frame": self.frames, "tab": tab.name, "overlap_lost": note, "recovery": tab.recoveries})
        if tab.recoveries > MAX_RECOVERIES:
            decision = self._next_tab("overlap_lost")
            return decision or self._continue_next_tab()
        tab.phase, tab.recover_steps = "recover", 0
        return self._on_recover(frame, tab, strip, bar)

    def _relocate(self, tab, strip):
        best = None
        for offset, old in reversed(tab.history):
            for direction in ("down", "up"):
                dy, score = content_shift(old, strip, direction)
                if dy is not None and (best is None or score < best[1]):
                    best = (offset + dy, score)
        return None if best is None else best[0]

    def _on_recover(self, frame, tab, strip, bar, fresh=True):
        self.prev_strip = strip
        found = self._relocate(tab, strip) if fresh else None
        if found is not None:
            tab.offset, tab.phase, tab.still_retries = found, "scan", 0
            self.log.append({"frame": self.frames, "tab": tab.name, "relocated": found})
            self._read(frame, tab)
            self._remember(tab, strip)
            if bar.at_bottom:
                decision = self._next_tab("scrollbar_at_end")
                return decision or self._continue_next_tab()
            return self._scroll(tab, "down")
        if tab.recover_steps < RECOVER_UP_STEPS and not bar.at_top:
            tab.recover_steps += 1
            return self._scroll(tab, "up")
        if not tab.reseeked:
            # rows read so far keep their keys: from the top the offsets start at 0 again
            tab.reseeked, tab.history = True, []
            self.log.append({"frame": self.frames, "tab": tab.name, "reseek_top": True})
            if bar.at_top:
                tab.phase, tab.offset = "scan", 0
                self._read(frame, tab)
                self._remember(tab, strip)
                return self._scroll(tab, "down")
            tab.phase = "seek_top"
            return self._scroll(tab, "up")
        decision = self._next_tab("overlap_lost")
        return decision or self._continue_next_tab()

    def _continue_next_tab(self):
        # Finishing a grid can use the whole frame lifetime. Check the selected
        # tab again after the checkpoint instead of clicking on the scan frame.
        self.pending = None
        return self._decide(Decision("settle", "recheck_next_tab"))

    def _scroll(self, tab, direction):
        if direction == "down" and tab.phase in ("scan", "fast_skip") and self._will_fast_scroll(tab):
            if tab.steady_action != "down_fast":
                tab.steady_action, tab.steady_hits, tab.steady_dy = None, 0, None
            direction = "down_fast"
        if tab.scrolls >= self.options.max_scrolls_per_tab:
            tab.end_reason = "scroll_budget_exhausted"
            return self._decide(Decision("stop", "scroll_budget_exhausted", notes=(tab.name,)))
        tab.scrolls += 1
        scroll_reason = "scan" if direction in ("down", "down_fast") else "seek_top"
        return self._decide(Decision("scroll", scroll_reason, direction=direction))

    def _read(self, frame, tab) -> list[dict]:
        name = f"{tab.name}#{tab.frames}"
        added = []
        supports_hints = (getattr(self.read_tiles, "supports_hints", False)
                          or getattr(getattr(self.read_tiles, "__self__", None), "supports_hints", False))
        if supports_hints:
            y_hint = VIEWPORT[0] + ((FIRST_ROW_LEAD - tab.offset) % ROW_PITCH)
            skip_box = lambda box: tab.slots.get((round((tab.offset + box[1] - VIEWPORT[0]) / ROW_PITCH),
                                                  round((box[0] - 267) / 138))) == "accepted"
            raw_records = self.read_tiles(frame, name, y_hint=y_hint, skip_box=skip_box)
        else:
            raw_records = self.read_tiles(frame, name)
        for record in raw_records:
            record = dict(record, tab=tab.name)
            col = int(record["slot"].split("c")[1]) - 1
            abs_row = round((tab.offset + record["box"][1] - VIEWPORT[0]) / ROW_PITCH)
            key = (abs_row, col)
            record["abs_slot"] = list(key)
            if tab.slots.get(key) != "accepted":
                tab.slots[key] = record["status"]
            if record.get("status") in OWNED and record.get("card_id"):
                tab.row_anchors.setdefault(str(abs_row), [None] * GRID_COLS)[col] = record["card_id"]
            if abs_row > tab.max_row:
                tab.max_row = abs_row
            self.records.append(record)
            added.append(record)
        return added

    def _finish_tab_or_restore(self, tab: TabState, end_reason: str) -> Decision:
        decision = self._next_tab(end_reason)
        return decision or self._continue_next_tab()

    def _apply_resume_carry(self, tab: TabState) -> None:
        existing_rows = {int(r["abs_slot"][0]) for r in self.records if r.get("tab") == tab.name and r.get("abs_slot")}
        for rec in tab.saved_records:
            slot = rec.get("abs_slot")
            if not slot or slot[0] < 1 or slot[0] in existing_rows:
                continue
            copy_rec = dict(rec, resumed_carrier=True)
            self.records.append(copy_rec)
            key = tuple(slot)
            if tab.slots.get(key) != "accepted":
                tab.slots[key] = copy_rec.get("status")
            if copy_rec.get("status") in OWNED and copy_rec.get("card_id"):
                tab.row_anchors.setdefault(str(slot[0]), [None] * GRID_COLS)[slot[1]] = copy_rec["card_id"]
            self.resumed_slots += 1

    def _drop_carried_from(self, tab: TabState, min_row: int) -> None:
        self.records = [r for r in self.records
                        if not (r.get("tab") == tab.name and r.get("resumed_carrier")
                                and r.get("abs_slot") and r["abs_slot"][0] >= min_row)]
        for k in [k for k in tab.slots if k[0] >= min_row]:
            del tab.slots[k]
        self.log.append({"frame": self.frames, "tab": tab.name, "resume_drop_from_row": min_row})

    def _verify_frontier_anchors(self, tab: TabState) -> None:
        rows_now: dict[int, list[str | None]] = {}
        for rec in self.last_frame_records:
            if rec.get("status") in OWNED and rec.get("card_id") and rec.get("abs_slot"):
                r, c = rec["abs_slot"]
                rows_now.setdefault(r, [None] * GRID_COLS)[c] = rec["card_id"]
        for r, cur in sorted(rows_now.items()):
            saved = tab.resume_anchors.get(r)
            if not saved:
                continue
            expected = sum(1 for x in saved if x)
            if expected == 0:
                continue
            matches = sum(1 for c in range(GRID_COLS) if c < len(saved) and saved[c] and cur[c] == saved[c])
            if matches < min(3, expected):
                self._drop_carried_from(tab, r)
                for rec in self.last_frame_records:
                    key = tuple(rec["abs_slot"])
                    if tab.slots.get(key) != "accepted":
                        tab.slots[key] = rec["status"]
                break

    # -- result
    def result(self) -> dict:
        from agent.core import owned_levels as ol

        all_records = list(self.records)
        tab_checkpoints = {}
        carried = 0
        for t in self.tabs:
            max_offset = t.offset
            max_row = t.max_row
            anchors = dict(t.row_anchors)
            if t.resume_verified and not t.complete and t.max_row < t.resume_max_row:
                present_slots = {tuple(r["abs_slot"]) for r in all_records if r.get("tab") == t.name and r.get("abs_slot")}
                for rec in t.saved_records:
                    slot = rec.get("abs_slot")
                    if slot and slot[0] > t.max_row and tuple(slot) not in present_slots:
                        all_records.append(dict(rec, resumed_carrier=True))
                        carried += 1
                max_offset = max(max_offset, t.resume_target_offset)
                max_row = max(max_row, t.resume_max_row)
                for r, row_ids in t.resume_anchors.items():
                    anchors.setdefault(str(r), row_ids)
            keep_rows = {"0", "1"}
            for key_str in list(anchors):
                r = int(key_str)
                if r % 5 == 0 or r >= max(0, max_row - 1):
                    keep_rows.add(key_str)
            compact_anchors = {k: anchors[k] for k in sorted(keep_rows & anchors.keys(), key=int)}
            tab_checkpoints[t.name] = {
                "complete": t.complete, "end_reason": t.end_reason,
                "order": None if t.order is None else [t.order.key, t.order.direction],
                "max_offset": max_offset, "max_row": max_row, "scrolls": t.scrolls,
                "expected_count": t.expected_count, "row_anchors": compact_anchors,
            }
        self.carried_records = carried
        orders = {t.name: (t.order.key, t.order.direction) for t in self.tabs if t.order is not None}
        out = scan_outcome(all_records, orders=orders)
        complete = all(t.complete for t in self.tabs)
        return {"version": 1, "complete": complete,
                "scan_id": self.options.scan_id, "resume_source": self.resume_source,
                "scope": scan_scope(self.options),
                "resumed_slots": self.resumed_slots, "carried_records": self.carried_records,
                "outcome": None if self.final is None else self.final.reason,
                "tabs": [t.summary() for t in self.tabs],
                "tab_checkpoints": tab_checkpoints,
                "frames": self.frames, "settle": dict(self.settle),
                "detail_checks": self.detail_checks,
                "cards": out["cards"], "conflicts": out["conflicts"], "rejected_tiles": sum(out["unread"].values()),
                "candidates": out["candidates"], "rejected_reads": out["rejected"], "unresolved": out["unresolved"],
                "details": ol.details_for_import(out),
                "records": [_compact_record(r) for r in all_records],
                "log": list(self.log)}


# 待确认 candidates (「reject了也不会显示未确认…没过再提示」: 353 P / 523 S owned, 336 / 454 read): a list
# slot that no frame read cleanly still names its best thumbnail match. Below the UI's auto-apply confidence (0.70), so
# the resource page lists it under 待确认 instead of dropping it; nothing confirmed is changed.
# 2026-12-05 (user: 全识别, never mis-identify a card the player does not own): an accepted art match is owned even
# when its Lv / 凸 stays unknown ("partial"), so 待确认 is left for art that is not decided. Scan-level rules, all
# independent of the account: a slot whose frames name different cards and a card named by several slots are demoted
# to 待确认 (「帧间不一致」/「重复」); empty slots ("blank") never produce a candidate; an ambiguous art match is decided
# by elimination only when exactly one frame-rarity-consistent candidate is left that is not read in another slot and
# that candidate clears the elimination floors against every remaining candidate.
CANDIDATE_MATCHED = 0.5       # the art matched, but the slot or the card is contested (frames / duplicate slots)
CANDIDATE_GUESS = 0.3         # the art match itself was below the thresholds: best guess
TAB_KIND = {"support": "2", "produce": "1"}
OWNED = ("accepted", "partial")
GRID_COLS = 7
# Elimination floors (art of the last remaining candidate, full library; DEFAULT_THRESHOLDS + a safety step).
ELIMINATION = {"min_score": 0.85, "min_fine": 0.70, "min_edge": 0.35, "min_margin": 0.06, "min_variant_margin": 0.02}
ELIMINATION_BAND = 0.06
ELIMINATION_REASONS = ("ambiguous_other_idol", "ambiguous_variant", "duplicate")
ELIMINATION_CONFIDENCE = 0.72
REASON_TEXT = {"duplicate": "重复", "frames_disagree": "帧间不一致"}


def _slot_key(record):
    return (record.get("tab"), tuple(record["abs_slot"])) if record.get("abs_slot") else None


def _tab_kind(record, cid):
    return isinstance(cid, str) and len(cid) == 10 and cid[0] == TAB_KIND.get(record.get("tab"), cid[0])


def _demote(record, reason, exclude=None):
    record["demoted_from"] = record.get("card_id")
    record["status"] = "rejected"
    record["reasons"] = list(record.get("reasons") or ()) + [f"slot:{reason}"]
    record["contest"] = reason
    record["exclude"] = sorted(set(record.get("exclude") or ()) | set(exclude or ()))
    record["card_id"] = None


def resolve_slots(records: list) -> dict:
    """Demote contested owned readings in place: a slot read as different cards in different frames (all of them), and
    a card read in several slots (all but the slot with the most / most confident frames). Returns {slot: reason}."""
    notes = {}
    by_slot = collections.defaultdict(list)
    for r in records:
        if r.get("status") in OWNED and _slot_key(r):
            by_slot[_slot_key(r)].append(r)
    for key, recs in list(by_slot.items()):
        verified = [r for r in recs if r.get("detail_verified")]
        vids = {r["card_id"] for r in verified}
        if len(vids) == 1:
            vcid = next(iter(vids))
            for r in recs:
                if r["card_id"] != vcid:
                    _demote(r, "frames_disagree")
            by_slot[key] = [r for r in recs if r.get("status") in OWNED]
            continue
        ids = {r["card_id"] for r in recs}
        if len(ids) > 1:
            for r in recs:
                _demote(r, "frames_disagree")
            notes[key] = "frames_disagree"
    slots_of = collections.defaultdict(dict)
    for key, recs in by_slot.items():
        owned = [r for r in recs if r.get("status") in OWNED]
        if owned:
            slots_of[owned[0]["card_id"]][key] = owned
    for cid, slots in slots_of.items():
        if len(slots) < 2:
            continue
        best = max(slots, key=lambda k: (any(r.get("detail_verified") for r in slots[k]),
                                         len(slots[k]), max(r.get("confidence") or 0.0 for r in slots[k]), k))
        for key, recs in slots.items():
            if key != best:
                for r in recs:
                    _demote(r, "duplicate", exclude=[cid])
                    r["duplicate_of"] = [best[0], list(best[1])]
                notes[key] = "duplicate"
    return notes


def validate_levels(records: list, orders: Mapping[str, tuple] | None) -> None:
    """Provisional (tolerant OCR) levels stay only when the tab is sorted by Lv and the value fits between the nearest
    confidently read neighbours (desc: previous >= v >= next; asc: previous <= v <= next; at least one neighbour)."""
    orders = orders or {}
    for tab in {r.get("tab") for r in records}:
        order = orders.get(tab)
        recs = [r for r in records if r.get("tab") == tab and r.get("abs_slot")]
        firm = collections.defaultdict(collections.Counter)
        for r in recs:
            if r.get("status") in OWNED and r.get("level") is not None and not r.get("level_provisional"):
                firm[r["abs_slot"][0] * GRID_COLS + r["abs_slot"][1]][r["level"]] += 1
        known = sorted((pos, cnt.most_common(1)[0][0]) for pos, cnt in firm.items() if len(cnt) == 1)
        positions = [p for p, _ in known]
        for r in recs:
            if not r.get("level_provisional") or r.get("level") is None:
                continue
            ok = False
            if order is not None and order[0] == "Lv順":
                pos = r["abs_slot"][0] * GRID_COLS + r["abs_slot"][1]
                i = bisect.bisect_left(positions, pos)
                prev = known[i - 1][1] if i > 0 else None
                nxt = None
                for j in range(i, len(known)):
                    if known[j][0] != pos:
                        nxt = known[j][1]
                        break
                if prev is not None or nxt is not None:
                    lo, hi = (nxt, prev) if order[1] == "desc" else (prev, nxt)
                    ok = (lo is None or r["level"] >= lo) and (hi is None or r["level"] <= hi)
            if not ok:
                r["level"], r["level_provisional"] = None, False
                r["reasons"] = list(r.get("reasons") or ()) + ["level:tolerant_not_in_order"]
                if r.get("status") == "accepted":
                    r["status"] = "partial"


def _eliminate(record, taken):
    """The one candidate left for an ambiguous tile once the cards read in other slots are removed, else None.
    Candidates are the tile's alternatives of the tab's kind whose rarity fits the observed frame; the ambiguity band
    (fine score within ``ELIMINATION_BAND`` of the best) must be one idol (the art names the idol, only the variant is
    open), and the remaining candidate must clear the floors against every remaining alternative."""
    if record.get("frame_tier") is None:
        return None                               # the rarity frame is part of the evidence: unknown frame, no decision
    exclude = set(record.get("exclude") or ())
    alts = [a for a in record.get("alternatives") or () if _tab_kind(record, a["id"])]
    if not alts:
        return None
    band = [a for a in alts if a["fine"] >= alts[0]["fine"] - ELIMINATION_BAND]
    if len({a["id"][3:6] for a in band}) != 1:
        return None
    remaining = [a for a in alts if a["id"] not in taken and a["id"] not in exclude]
    if not remaining or remaining[0] not in band:
        return None
    top = remaining[0]
    if top["score"] < ELIMINATION["min_score"] or top["fine"] < ELIMINATION["min_fine"] or top["edge"] < ELIMINATION["min_edge"]:
        return None
    for other in remaining[1:]:
        gap = ELIMINATION["min_margin"] if other["id"][3:6] != top["id"][3:6] else ELIMINATION["min_variant_margin"]
        if top["fine"] - other["fine"] < gap:
            return None
    return top


def eliminate(records: list, merged: Mapping[str, Any]) -> list:
    """Decide ambiguous slots by elimination (module comment); repeated while a decision frees another slot."""
    decided = []
    taken = set(merged.get("cards") or {})
    for _ in range(4):
        owned_slots = {_slot_key(r) for r in records if r.get("status") in OWNED and _slot_key(r)}
        by_slot = collections.defaultdict(list)
        for r in records:
            key = _slot_key(r)
            if key and key not in owned_slots and r.get("status") == "rejected" and not r.get("blank"):
                by_slot[key].append(r)
        progress = False
        for key, recs in sorted(by_slot.items(), key=str):
            if not any((r.get("contest") or r.get("match_reason")) in ELIMINATION_REASONS for r in recs):
                continue
            if any(r.get("contest") == "frames_disagree" for r in recs):
                continue
            picks = {}
            for r in recs:
                if (r.get("contest") or r.get("match_reason")) not in ELIMINATION_REASONS:
                    continue
                top = _eliminate(r, taken)
                picks[id(r)] = top["id"] if top else None
            chosen = {v for v in picks.values() if v}
            if len(chosen) != 1:
                continue
            cid = chosen.pop()
            for r in recs:
                if picks.get(id(r)) == cid:
                    r.update(card_id=cid, status="partial", confidence=ELIMINATION_CONFIDENCE, eliminated=True)
                    if r.get("stars", {}).get("status") == "accepted":
                        r["limit_break"] = r["stars"]["count"]
                    else:
                        r.setdefault("limit_break", None)
                    r["reasons"] = list(r.get("reasons") or ()) + ["tile:decided_by_elimination"]
            taken.add(cid)
            decided.append((key, cid))
            progress = True
        if not progress:
            break
    return decided


def unresolved_candidates(records: Iterable[Mapping[str, Any]], merged: Mapping[str, Any]) -> tuple[dict, int]:
    """({card_id: {confidence, frames, frame, slot, reason, candidates?}}, list slots left without any card). One
    candidate per slot without an owned reading (blank slots excluded): its best tile (matched art first, then the
    highest match score), or for a contested slot its best alternative not read elsewhere. A candidate already read
    elsewhere in the scan, or named by two slots, is not offered (one of the guesses is wrong)."""
    records = list(records)
    owned = {_slot_key(r) for r in records if r.get("status") in OWNED and _slot_key(r)}
    taken = set(merged.get("cards") or {})
    best: dict = {}
    contest: dict = {}
    for r in records:
        key = _slot_key(r)
        if key is None or key in owned or r.get("blank") or r.get("status") == "blank":
            continue
        if r.get("contest"):
            contest[key] = r["contest"]
        cid = r.get("card_id") or r.get("demoted_from") or r.get("candidate")
        if cid in taken or cid in set(r.get("exclude") or ()):
            alts = [a["id"] for a in r.get("alternatives") or () if a["id"] not in taken
                    and a["id"] not in set(r.get("exclude") or ()) and _tab_kind(r, a["id"])]
            cid = alts[0] if alts else None
        if not _tab_kind(r, cid):
            best.setdefault(key, None)
            continue
        matched = r.get("match") == "accepted" or r.get("match_reason") == "masked_gate"
        rank = (matched, float((r.get("match_signals") or {}).get("score") or 0.0))
        if best.get(key) is None or rank > best[key][0]:
            best[key] = (rank, r, cid)
    named = collections.Counter(v[2] for v in best.values() if v is not None)
    out, unread = {}, 0
    for key, value in best.items():
        if value is None or named[value[2]] > 1:
            unread += 1
            continue
        (matched, _score), r, cid = value
        if cid in out:
            continue
        frames = sum(1 for x in records if _slot_key(x) == key)
        reason = ";".join(r.get("reasons") or ())[:120]
        if key in contest:
            reason = REASON_TEXT[contest[key]] + (f"：与 r{r['duplicate_of'][1][0] + 1}c{r['duplicate_of'][1][1] + 1} 同卡"
                                                  if r.get("duplicate_of") else "") + ";" + reason
        alts = [a["id"] for a in r.get("alternatives") or () if a["id"] not in taken and _tab_kind(r, a["id"])][:4]
        out[cid] = {"confidence": CANDIDATE_MATCHED if matched or key in contest else CANDIDATE_GUESS, "frames": frames,
                    "frame": r.get("frame"), "slot": list(key[1]), "tab": key[0], "reason": reason[:160],
                    "candidates": alts}
    return dict(sorted(out.items())), unread


def scan_outcome(records: Iterable[Mapping[str, Any]], index=None, orders: Mapping[str, tuple] | None = None) -> dict:
    """Merged cards, conflicts, 待确认 candidates, per-tab unread slot counts and the per-slot open list of one scan's
    tile records (records are copied; the scan-level rules above are applied in order)."""
    from agent.core import owned_levels as ol

    records = [dict(r) for r in records]
    validate_levels(records, orders)
    notes = resolve_slots(records)
    merged = ol.merge_readings(records)
    decided = eliminate(records, merged)
    if decided:
        merged = ol.merge_readings(records)
    candidates, _ = unresolved_candidates(records, merged)
    unread = {}
    for tab in TAB_KIND:
        _, unread[tab] = unresolved_candidates([r for r in records if r.get("tab") == tab], merged)
    unresolved = [{"card_id": cid, **c} for cid, c in candidates.items()]
    return {"cards": merged["cards"], "conflicts": merged["conflicts"], "candidates": candidates, "unread": unread,
            "rejected": merged["rejected"], "unresolved": unresolved, "contested": {f"{k[0]}:{k[1]}": v for k, v in notes.items()},
            "eliminated": [{"tab": k[0], "slot": list(k[1]), "card_id": c} for k, c in decided], "records": records}


def import_payloads(result: Mapping[str, Any], generated_at: str) -> dict:
    """Reviewed-import payloads (never the profile): ``owned_levels`` (owned-levels.js shape) and ``inventory``
    (inventory-scan.js shape). Both carry ``complete`` so the UI can say whether the whole list was covered."""
    cards = result["cards"]
    note = ("Self-scrolling アイドル一覧 scan (SC.CardScan); suggestions for review only. complete=false means a tab "
            "stopped before the end of its list.")
    owned = {"version": 1, "generated_by": "agent/core/card_list_scan.py", "generated_at": generated_at, "note": note,
             "complete": result["complete"], "tabs": result["tabs"], "frames": [],
             "cards": cards, "conflicts": result["conflicts"], "rejected_tiles": result["rejected_tiles"],
             "rejected_reasons": {}, "details": result["details"]}
    inventory = {"version": 1, "generated_by": "agent/core/card_list_scan.py", "generated_at": generated_at,
                 "layout": "idol_list", "complete": result["complete"], "frames": [],
                 "cards": [{"id": cid, "score": None, "verify": card.get("confidence"), "confidence": card.get("confidence"),
                            "frames": card.get("frames", 1)}
                           for cid, card in sorted(cards.items())]
                 # 待确认: tiles never read cleanly, offered with low confidence for the user to confirm
                 + [{"id": cid, "score": None, "verify": c["confidence"], "confidence": c["confidence"], "frames": c["frames"],
                     "unconfirmed": True, "reason": c["reason"]}
                    for cid, c in sorted((result.get("candidates") or {}).items()) if cid not in cards],
                 "rejected_tiles": result["rejected_tiles"]}
    return {"owned_levels": owned, "inventory": inventory}


def frame_digest(image_rgb) -> str:
    import numpy as np

    return hashlib.sha256(np.ascontiguousarray(_asarray(image_rgb)).tobytes()).hexdigest()
