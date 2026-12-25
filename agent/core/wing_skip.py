"""W.I.N.G. animation skip taps (「决策后快速点击几个区域跳过动画」, RunOptions.skip_taps).

After a sent decision tap the game plays transitions, cut-ins and commu; players tap through them. This module decides,
per fresh frame, whether one more tap action is sent and which one (``PLANS`` per decision tap):

- ``skip_tap``: three quick taps in the top-right corner (the commu SKIP button). Only where the Hub cannot come up during
  the burst: the first ``BURST_S`` after a lesson / rest decision, and on the way into a Live. The Hub has its 諦める icon
  right below that point (live 2026-12-24: the tail of a burst opened 「ホームに戻る・諦める」 after a morning choice).
- ``skip_one``: a single tap per frame on the commu text box, blank on the Hub and the schedule pages. Never on the way
  into a Live (the hand cards are there).
- The morning conversation has no SKIP button. Its 早送り toggle (bottom right) starts OFF every time: the ``ff_off`` cue
  hands the frame to the classifier, which turns it on (CommuFastForwardOff). It stays ON after the choice, so from then
  on ``skip_one`` is sent only while the frame shows ON (``needs="ff_on"``).

A tap needs an open window: opened by a tap in ``TRIGGERS`` that the controller history proves was sent, closed by any
classified page that waits for a decision, by the W.I.N.G. semi-final/final (the True End commu is evidence) and by the
plan's counts and ``WINDOW_S``. It yields to the classifier when an arrival cue shows, the picture stands still, or
every ``YIELD_S``.
"""
from __future__ import annotations

import dataclasses
import time

from agent.core import wing_speed as wspeed

INTENT = "skip_tap"
SINGLE = "skip_one"
INTENTS = (INTENT, SINGLE)
WINDOW_S = 12.0          # after the decision tap; a longer transition goes on with the normal polling
BURST_S = 2.5            # a lesson / rest animation runs at least this long before the next page
MAX_BURSTS = 14
MAX_SINGLES = 10
YIELD_S = 2.5            # at least one classification per this many seconds of tapping
PINK_BUTTON = (1094, 625, 167, 76)     # 決定 / OK / 次へ
HUB_GREEN = (1055, 648, 195, 50)       # Hub 流行確認
FF_TEXT = (1086, 662, 56, 20)          # 早送り×4 toggle: blue OFF / pink ON on white
CHOICE_MARKS = ((350, 300, 60, 40), (750, 190, 50, 35), (1145, 300, 50, 40))   # ✓ corners: pink, green, orange



@dataclasses.dataclass(frozen=True)
class Plan:
    """Tap actions after one decision tap: up to ``bursts`` x3 within ``burst_s``, then up to ``singles`` x1."""
    bursts: int = 0
    singles: int = 0
    burst_s: float = BURST_S
    needs: str | None = None      # cue the frame must show for a single tap


PRE_LIVE = Plan(bursts=MAX_BURSTS, burst_s=WINDOW_S)       # audition decided: OnAir / commu / Live, never the Hub
TALK = Plan(singles=6, needs="ff_on")                      # morning conversation
AFTER = Plan(singles=MAX_SINGLES)
# (screen, intent) taps followed by skippable animation. Results (ResultJudge/ResultList: 合格 is read), the Live, the
# はづき dialogue (its line is compared) and the end pages are not in it.
PLANS = {("Schedule", "schedule_decide"): Plan(bursts=2, singles=MAX_SINGLES),
         ("AuditionTab", "schedule_decide"): PRE_LIVE,
         ("Hub", "hub_rest"): Plan(bursts=1, singles=MAX_SINGLES),
         ("RestConfirm", "dialog_ok"): Plan(bursts=1, singles=MAX_SINGLES),
         **{("Choice", f"choice_{side}"): TALK for side in ("left", "center", "right")},
         ("CommuFastForwardOff", "commu_ff_toggle"): TALK,
         ("RankPyramid", "rank_next"): AFTER, ("WingQualified", "tap_textbox"): AFTER, ("RankUpCommu", "commu_ok"): AFTER,
         ("SeasonEndCommu", "commu_ok"): AFTER, ("PassCommu", "commu_ok"): AFTER, ("CommuSkip", "commu_skip"): AFTER,
         ("AffectionSurge", "event_cutin_next"): AFTER, ("MemoryLevelUp", "event_cutin_next"): AFTER,
         ("ReporterChoice", "reporter_refuse"): AFTER, ("ReporterCommu", "tap_textbox"): AFTER,
         ("NoticeNext", "rank_next"): AFTER}
TRIGGERS = {screen: tuple(i for s, i in PLANS if s == screen) for screen, _ in PLANS}
ARM_SCREENS = frozenset({"Hub", "Schedule", "AuditionTab"})
DISARM_SCREENS = frozenset({"HubSemiFinal", "HubFinal"})


def _share(image, box, test) -> float:
    x, y, w, h = box
    part = image[y:y + h, x:x + w].astype("int16")
    return float(test(part[..., 2], part[..., 1], part[..., 0]).mean())


def arrival_cue(image) -> str | None:
    """Cheap colour cue of a page that waits for a decision, on a BGR 1280x720 frame (labelled demo frames:
    tests/test_wing_skip.py). None is no proof: ``SkipWindow`` also yields on a still picture and by time."""
    if _share(image, PINK_BUTTON,
              lambda r, g, b: (r > 225) & (g < 150) & (b > 110) & (b < 215) & (r - g > 90)) >= .14:
        return "button"
    if _share(image, HUB_GREEN, lambda r, g, b: (g > 150) & (g - r > 60) & (g - b > 60)) >= .3:
        return "hub"
    if ff_state(image) == "off":
        return "ff_off"
    pink, green, orange = CHOICE_MARKS
    marks = (_share(image, pink, lambda r, g, b: (r > 220) & (g < 170) & (r - g > 70) & (b > 110)) >= .5,
             _share(image, green, lambda r, g, b: (g > 130) & (g - r > 50) & (g - b > 15)) >= .5,
             _share(image, orange, lambda r, g, b: (r > 200) & (g > 110) & (b < 90) & (r - b > 120)) >= .5)
    return "choice" if sum(marks) >= 2 else None


def ff_state(image) -> str | None:
    """早送り×4 toggle of a conversation: "off" / "on"; None when the toggle is not shown (or fading)."""
    if _share(image, FF_TEXT, lambda r, g, b: (r > 210) & (g > 190) & (b > 210)) < .4:
        return None
    if _share(image, FF_TEXT, lambda r, g, b: (b > 200) & (b - r > 90) & (g > 90) & (g < 170)) >= .25:
        return "off"
    if .1 <= _share(image, FF_TEXT, lambda r, g, b: (r > 220) & (g < 110) & (b > 110) & (b < 200)) <= .5:
        return "on"
    return None


class SkipWindow:
    """The skip-tap decision between two decision taps of one run."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.armed = False       # a week page of this run was seen and the semi-final/final has not started
        self.pre_live = False    # an audition was decided and its Live has not been seen yet
        self._open = None

    def reset(self) -> None:
        self.armed, self.pre_live, self._open = False, False, None

    @property
    def is_open(self) -> bool:
        return self._open is not None

    def open(self, screen, intent) -> None:
        """A decision tap was approved (the caller closes it again when the tap was not sent)."""
        self._open = None
        plan = PLANS.get((screen, intent))
        if not self.armed or plan is None:
            return
        self.pre_live = self.pre_live or plan is PRE_LIVE
        now = self.clock()
        self._open = {"after": [screen, intent], "plan": PRE_LIVE if self.pre_live else plan, "since": now, "yielded": now,
                      "bursts": 0, "singles": 0, "view": None, "frame": None}

    def close(self) -> dict | None:
        """Ends the window; its log entry when taps were sent."""
        window, self._open = self._open, None
        if window is None or not window["bursts"] + window["singles"]:
            return None
        return {"event": "skip_taps", "after": window["after"], "bursts": window["bursts"], "singles": window["singles"],
                "seconds": round(self.clock() - window["since"], 2)}

    def observe(self, screen, kind) -> dict | None:
        """A classified screen: arms/disarms, and closes the window on every page that is not a pure transition."""
        if screen in ARM_SCREENS:
            self.armed = True
        elif screen in DISARM_SCREENS:
            self.armed = False
        if screen in ARM_SCREENS or screen in ("Live", "HubSemiFinal", "HubFinal"):
            self.pre_live = False
        return self.close() if screen is not None and kind != "wait" else None

    @property
    def active(self) -> bool:
        """The window is open and within its limits; once False it stays False until the next ``open``."""
        window = self._open
        if window is None:
            return False
        plan, elapsed = window["plan"], self.clock() - window["since"]
        return elapsed <= WINDOW_S and (window["singles"] < plan.singles
                                        or (window["bursts"] < plan.bursts and elapsed <= plan.burst_s))

    def wants_tap(self, image, want, key=None) -> bool:
        """Is ``want`` (``INTENTS``) the tap for this frame? One decision per frame: both click nodes ask in turn with
        the same frame ``key``; the same node asking again is a new pass on an unchanged picture."""
        if not self.active:
            return False
        seen = self._open["frame"]
        if seen is None or key is None or seen["key"] != key or want in seen["asked"]:
            seen = self._open["frame"] = {"key": key, "asked": set(), "tap": self._choose(image)}
        seen["asked"].add(want)
        if seen["tap"] != want:
            return False
        self._open["bursts" if want == INTENT else "singles"] += 1
        return True

    def _choose(self, image) -> str | None:
        window, now = self._open, self.clock()
        plan = window["plan"]
        view = wspeed.thumb(image)
        still = window["view"] is not None and wspeed.same_view(window["view"], view)
        window["view"] = view
        if view is None or still or now - window["yielded"] > YIELD_S or arrival_cue(image) is not None:
            window["yielded"] = now
            return None
        if window["bursts"] < plan.bursts and now - window["since"] <= plan.burst_s:
            return INTENT
        if window["singles"] < plan.singles and (plan.needs is None or ff_state(image) == plan.needs[3:]):
            return SINGLE
        return None
