"""Training list 絞り込み by idol ("指定偶像的时候可以使用筛选 ... maa需要能够自己滑"). Pure rules, no Maa.

Live samples (dev_assets/private/training-tickets-20261127/list-filter-popup.png, filter-idol-section.png): the popup
「絞り込み」 shows 「該当するアイドル N」 at the top right and a long scroll list (サポートスキル → ライブスキル → … → アイドル
grouped by unit, five idols per row with a checkbox left of each given name). Unticked boxes are grey; a ticked box (the
「未習得のサポートスキルも含む」 sample) has a pink tick (~13 % of the box). The wheel step differs between machines (user
2026-11-28), so nothing relies on a scroll position: after every wheel the idol's given name is found by OCR and its
checkbox is the box left of that name (name x - 65, same row).

Flow (explicit card only):
    open      tap 絞り込み on the list (target not on the first settled screen, or a filter left on the list)
    reset     only when the list showed a filter: リセット first (any earlier filter, Maa's or the user's)
    seek      find the given name; else one wheel (down, then up once at the end); unchanged content = list end
    tick      tap the checkbox (dynamic target inside the training-filter-idol rect)
    verify    the box is pink and the count dropped (0 < N < before) -> 決定; else キャンセル and stop
    applied   the list reads a filter label: the search runs on the filtered list
    restore   after the task concludes: 絞り込み -> リセット (count back to the total) -> 決定 -> 「絞り込み」
"""
from __future__ import annotations

import dataclasses
import re
import unicodedata

FILTER_OFF = "絞り込み"
# Given names as the popup prints them. The full DB name ends with exactly one of them.
IDOL_NAMES = ("真乃", "灯織", "めぐる", "恋鐘", "摩美々", "咲耶", "結華", "霧子", "果穂", "智代子", "樹里", "凛世", "夏葉",
              "甘奈", "甜花", "千雪", "あさひ", "冬優子", "愛依", "透", "円香", "小糸", "雛菜", "にちか", "美琴", "ルカ",
              "羽那", "はるき")
POPUP_TITLE_BOX = (190, 40, 140, 44)        # 「絞り込み」 popup title
POPUP_COUNT_LABEL_BOX = (826, 44, 176, 36)  # 「該当するアイドル」
POPUP_COUNT_BOX = (1030, 44, 90, 36)        # N (pink digits)
CONTENT = (160, 100, 950, 472)              # scrolling part: header rule y ~100 .. button row y ~572
CHECK_OFFSET_X = 65                         # checkbox centre = name box x - 65 (names x ~337/505/675/843/1012)
CHECK_SIZE = 40
CLICK_SIZE = 16
TICK_RECT = (240, 108, 740, 458)            # training-filter-idol: every checkbox centre the rules may return
PINK_TICKED, PINK_UNTICKED = 0.05, 0.01
MAX_WHEELS = 40                             # popup wheel steps while seeking the idol (both directions)
MAX_HOLDS = 6
RESTORE_MAX_S = 60                          # restore (back to list, reset, apply) after the conclusion

OPEN_ACTION = "training-filter-open"
SCROLL_ACTIONS = {"down": "training-filter-scroll-down", "up": "training-filter-scroll-up"}
TICK_ACTION = "training-filter-idol"
APPLY_ACTION = "training-filter-apply"
RESET_ACTION = "training-filter-reset"
CANCEL_ACTION = "training-filter-cancel"
# Phases in which the popup belongs to this run and still needs an answer. The phase moves when a step is decided, not
# when its click is sent, so 「applying」/「restoring」 (決定 decided) belong here too (2026-12-24 live: they did not, the
# 決定 node was gated off on the very frame that chose it and the next frame cancelled the popup).
POPUP_PHASES = frozenset({"open_requested", "resetting_stale", "seek", "ticked", "applying",
                          "restore_requested", "restore_resetting", "restoring"})
RESEND_HOLDS = 3           # popup frames before an unseen tick / 決定 is sent again (once), after a fresh check
ACTIONS = (OPEN_ACTION, *SCROLL_ACTIONS.values(), TICK_ACTION, APPLY_ACTION, RESET_ACTION, CANCEL_ACTION)


STALL_RESENDS = 2          # a wheel that left the same names: sent again before it counts as the list end


def _norm(text):
    return unicodedata.normalize("NFKC", re.sub(r"\s+", "", text or ""))


def given_name(full_name):
    """The popup label of the idol of ``full_name`` (「鈴木羽那」 -> 「羽那」); None when no single label fits."""
    name = _norm(full_name)
    fits = [g for g in IDOL_NAMES if name.endswith(_norm(g))]
    longest = max(fits, key=len, default=None)
    return longest if longest is not None and sum(len(g) == len(longest) for g in fits) == 1 else None


def filter_active(text):
    """True / False / None (unreadable) for the list's filter button text."""
    text = _norm(text)
    if not text:
        return None
    return text != _norm(FILTER_OFF)


def checkbox_for(items, given):
    """(status, box) of ``given``'s checkbox from OCR items [{"text","box"}] of the popup content.

    found: exactly one exact name and its checkbox lies fully inside the content; top/bottom: the name is at that
    content edge (wheel toward it); absent; ambiguous (two labels)."""
    want = _norm(given)
    hits = [i for i in items if _norm(i.get("text")) == want]
    if not hits:
        return "absent", None
    if len(hits) > 1:
        return "ambiguous", None
    x, y, w, h = hits[0]["box"]
    cx, cy = x - CHECK_OFFSET_X, y + h // 2
    box = (cx - CHECK_SIZE // 2, cy - CHECK_SIZE // 2, CHECK_SIZE, CHECK_SIZE)
    tx, ty, tw, th = TICK_RECT
    if box[1] < ty:
        return "top", box
    if box[1] + box[3] > ty + th:
        return "bottom", box
    if box[0] < tx or box[0] + box[2] > tx + tw:
        return "ambiguous", None
    return "found", box


def click_box(box):
    """Centre part of a checkbox box: the tap stays inside the box and inside TICK_RECT."""
    x, y, w, h = box
    return (x + w // 2 - CLICK_SIZE // 2, y + h // 2 - CLICK_SIZE // 2, CLICK_SIZE, CLICK_SIZE)


def pink_ratio(rgb, box):
    """Share of tick-pink pixels in ``box`` of an RGB array (ticked ~0.13, unticked 0.0). ``rgb`` may also be a
    callable box -> share (the W.I.N.G. picker filter passes the reader's precomputed shares)."""
    import numpy as np

    if callable(rgb):
        return float(rgb(box))

    x, y, w, h = box
    c = np.asarray(rgb)[y:y + h, x:x + w].astype(int)
    if not c.size:
        return 0.0
    r, g, b = c[..., 0], c[..., 1], c[..., 2]
    return float(((r > 200) & (g < 140) & (b > 120) & (r - g > 80)).mean())


def parse_count(text):
    digits = re.sub(r"\D", "", _norm(text))
    return int(digits) if digits and len(digits) <= 4 else None


@dataclasses.dataclass(frozen=True)
class Step:
    kind: str            # open | reset | scroll | tick | apply | cancel | hold | done | stop
    reason: str = ""
    box: tuple | None = None
    direction: str | None = None

    @property
    def action(self):
        return {"open": OPEN_ACTION, "reset": RESET_ACTION, "tick": TICK_ACTION, "apply": APPLY_ACTION,
                "cancel": CANCEL_ACTION}.get(self.kind) or (SCROLL_ACTIONS.get(self.direction) if self.kind == "scroll" else None)

    def to_dict(self):
        return {k: (list(v) if isinstance(v, tuple) else v) for k, v in dataclasses.asdict(self).items() if v}


class FilterPlan:
    """Per-run popup state. ``observe_popup`` once per popup frame; ``observe_list`` on the list after 決定.

    phase: open_requested -> (resetting_stale) -> seek -> ticked -> applying -> applied
           -> restore_requested -> restore_resetting -> restoring -> restored; failed / cancelled end it."""

    def __init__(self, given, stale=False):
        self.given = given
        self.stale = stale       # the list already showed a filter: リセット before seeking
        self.phase = "open_requested"
        self.total = None        # 該当するアイドル without conditions
        self.filtered = None
        self.wheels = 0
        self.direction = "down"
        self.holds = 0
        self.last_items = None
        self.box = None
        self.reason = None

    def to_dict(self):
        return {"given": self.given, "phase": self.phase, "total": self.total, "filtered": self.filtered,
                "wheels": self.wheels, "direction": self.direction, "reason": self.reason}

    @property
    def restore_pending(self):
        return self.phase in ("restore_requested", "restore_resetting", "restoring")

    @property
    def leaves_filter(self):
        """The list may still be filtered by this run (restore not done)."""
        return self.phase in ("applying", "applied", "restore_requested", "restore_resetting", "restoring", "restore_failed")

    def _hold(self, reason, fail="cancel"):
        self.holds += 1
        if self.holds > MAX_HOLDS:
            return self._end(fail, reason + "_hold_budget")
        return Step("hold", reason)

    def _end(self, kind, reason):
        self.reason = reason
        if self.phase in ("restore_requested", "restore_resetting", "restoring"):
            self.phase = "restore_failed"
        else:
            self.phase = "failed"
        return Step(kind, reason)

    def observe_popup(self, count, items, rgb):
        phase = self.phase
        if phase == "open_requested" and self.stale:
            self.phase, self.holds = "resetting_stale", 0
            return Step("reset", "stale_filter")
        if phase in ("open_requested", "resetting_stale", "seek"):
            if count is None or count <= 0:
                return self._hold(f"count_unreadable:{count}")
            if self.total is None or phase == "resetting_stale":
                self.total = count
            elif count != self.total:
                return self._end("cancel", f"count_changed:{self.total}->{count}")
            self.phase, self.holds = "seek", 0
            return self._seek(items, rgb)
        if phase == "ticked":
            ratio = pink_ratio(rgb, self.box)
            if ratio <= PINK_UNTICKED and count == self.total and self.holds == RESEND_HOLDS:
                self.holds += 1
                return Step("tick", "tick_resend", click_box(self.box))
            if ratio < PINK_TICKED or count is None or not 0 < count < self.total:
                return self._hold(f"tick_unverified:{ratio:.3f}:{count}")
            self.filtered, self.phase, self.holds = count, "applying", 0
            return Step("apply", f"count {self.total}->{count}")
        if phase in ("applying", "restoring"):
            # 決定 was decided but the popup is still shown: it is closing, or the click never ran.
            want = self.filtered if phase == "applying" else self.total
            if self.holds == RESEND_HOLDS and count is not None and count == want:
                self.holds += 1
                return Step("apply", "apply_resend")
            return self._hold(f"popup_still_open:{phase}")
        if phase == "restore_requested":
            self.phase, self.holds = "restore_resetting", 0
            return Step("reset", "restore")
        if phase == "restore_resetting":
            if count is None or count <= 0 or (self.total is not None and count != self.total):
                return self._hold(f"reset_unverified:{count}", fail="cancel")
            self.phase, self.holds = "restoring", 0
            return Step("apply", "restore")
        return self._end("cancel", "popup_unexpected:" + phase)

    def _seek(self, items, rgb):
        status, box = checkbox_for(items, self.given)
        if status == "ambiguous":
            return self._end("cancel", "idol_label_ambiguous")
        if status == "found":
            ratio = pink_ratio(rgb, box)
            if ratio > PINK_UNTICKED:
                return self._end("cancel", f"idol_already_ticked:{ratio:.3f}")
            self.box, self.phase = box, "ticked"
            return Step("tick", "idol_found", click_box(box))
        if status in ("top", "bottom"):
            self.direction = "up" if status == "top" else "down"
        else:
            names = tuple(sorted(_norm(i.get("text")) for i in items))
            if self.last_items is not None and names == self.last_items:
                # 2026-11-28 fallback: the wheel may not have taken; the same wheel again before this counts as the end
                self.stalls = getattr(self, "stalls", 0) + 1
                if self.stalls <= STALL_RESENDS:
                    if self.wheels >= MAX_WHEELS:
                        return self._end("cancel", "idol_not_found_within_budget")
                    self.wheels += 1
                    return Step("scroll", f"scroll_resend_{self.stalls}", direction=self.direction)
                self.stalls = 0
                if self.direction == "up":
                    return self._end("cancel", "idol_not_found")
                self.direction = "up"       # popup opened below the idol section: search back up once
            else:
                self.stalls = 0
            self.last_items = names
        if self.wheels >= MAX_WHEELS:
            return self._end("cancel", "idol_not_found_within_budget")
        self.wheels += 1
        return Step("scroll", "seek_idol" if status == "absent" else "idol_at_edge", direction=self.direction)

    def observe_list(self, filter_text):
        """On the list after 決定 (applying / restoring). done, hold, or stop."""
        active = filter_active(filter_text)
        if self.phase == "applying":
            if active:
                self.phase, self.holds = "applied", 0
                return Step("done", "filter_on")
            return self._hold(f"filter_not_on:{_norm(filter_text)}", fail="stop")
        if self.phase == "restoring":
            if active is False:
                self.phase, self.holds = "restored", 0
                return Step("done", "filter_off")
            return self._hold(f"filter_not_off:{_norm(filter_text)}", fail="stop")
        if self.phase == "restore_requested":
            return Step("open", "restore")
        return Step("done", self.phase)

    def verified_idol_only(self, filter_text):
        """The first post-apply list can rely on the fresh filter this run applied from an unfiltered list."""
        return (not self.stale and self.phase == "applied" and self.box is not None
                and self.filtered is not None and self.total is not None and 0 < self.filtered < self.total
                and _norm(filter_text).casefold() == "絞り込みon")

    def give_up(self, reason):
        """The filter cannot be used in this run; the list search goes on without it."""
        self.phase, self.reason = "failed", reason

    def request_restore(self):
        """After the task concluded: True when the list must be reset (Maa's filter may be on)."""
        if self.phase in ("applying", "applied"):
            self.phase, self.holds = "restore_requested", 0
        return self.phase == "restore_requested"
