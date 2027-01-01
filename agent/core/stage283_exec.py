"""283 Stage supervised executor: the offline planner drives one run through ``SC.Stage283.*`` (Python decides, the
Pipeline clicks), following the W.I.N.G. pattern of agent/core/wing_custom.py.

- ``SC.Stage283.Nav.Loop`` lists every ``SC.Stage283.Click.<slot>`` node, then ``Hold`` (wait) and ``Halted`` (stop).
  Each Click node is ``And[SC.Stage283.Pick.<slot>, <native guard>]`` with the slot's fixed table rect. The first Pick
  of a capture computes the round ONCE on that frame (worker readers -> ``read_targets`` -> ``stage283_auto.plan``)
  and hits only for the slot the planner's target box contains; the native OCR/colour guard then has to pass on the
  same frame before Maa clicks (the launcher's frame guard binds the tap to that capture).
- The planner's ``memory`` is committed for wait/pause rounds at once and for an act only when its Pick approved the
  tap, so a tap that never ran (guard refused, decision too slow) is re-decided on a fresh frame and nothing claims it.
- Dynamic targets (hand cards, 心得 offers, the 習得 pill) use grids of narrow fixed slots: the host accepts dynamic
  points only for its own short list (PipelineInput.TargetRefusal). A slot is used only when its whole rect lies inside
  the planner's box; otherwise the run stops (``geometry:<action>``).
- Stops: any planner ``pause`` (``done:*`` ends the task as finished), a click proven not sent, a decision too slow too
  often, a click node that never runs, unknown screens (the planner's ``stuck:``), the Pipeline's lost/uncertain paths.
  Nothing is retried after an uncertain result; the プロデュース開始 spend is admitted only with the launcher's spend
  flag, a frame-bound grant and a durable ledger intent written before the tap.
- Navigation: from the game's home screen the run taps 「283ステージ」 itself (recorded 2026-12-02); from other pages
  the launcher's entry goes home first through the shared ``SC.Common.GoHome`` (known popups/back buttons only).

Input authority never comes from Pipeline parameters: ``Stage283Executor(input_enabled=..., allow_start_spend=...)`` is
set by the launcher (tools/run_tasks.py ``Stage283Auto``); the AgentServer session keeps both False.
"""
from __future__ import annotations

import collections
import copy
import dataclasses
import hashlib
import json
import logging
import sys
import time
import uuid
from pathlib import Path

from agent.core import ocr_memo
from agent.core import stage283_auto as auto
from agent.core import stage283_auto_read as ar
from agent.core.stage283_insight_icons import CENTRE_X, PITCH
from agent.core.stage283_read import CHARGE_HEIGHT, CHARGE_WIDTH, CHARGE_X, CHARGE_Y

LOGGER = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[2]
PRIVATE = ROOT / "dev_assets" / "private"
APPROVER = "SC.Stage283.Decide"
TASK = "Stage283Auto"
SPEND_ACTION = "stage283-produce-start"
FAMILY, START_FAMILY, TEAM_FAMILY = "stage283", "stage283-start", "stage283-team"
NODE_PREFIX = "SC.Stage283."
CLICK_PREFIX = NODE_PREFIX + "Click."
PICK_PREFIX = NODE_PREFIX + "Pick."
GUARD_PREFIX = NODE_PREFIX + "Guard."
SPEND_LEDGER = PRIVATE / "stage283-spend-ledger.json"
EVIDENCE_DIR = PRIVATE / "stage283" / "auto-runs"

# Frame permit (agent.core.frame_permit.MAX_AGE_S = 5 s from the capture): an act decided later than this after the
# capture is dropped and re-decided on a fresh frame (same margin as wing_custom.DECISION_STALE_S).
DECISION_STALE_S = 3.5
MAX_STALE = 6                # consecutive dropped acts -> decision_too_slow
MAX_UNRUN = 5                # the same act decided again without its Click node running -> click_unavailable
MAX_NAV_TAPS = 5             # home -> 283ステージ at the start, after a run, or after error reloads
NAV_BUDGET_S = 30.0          # home 283ステージ tap -> the 283ステージ page (12-02: 2.2 s incl. Now Loading)
DIGEST_ROUND_S = 1.0        # without a capture counter (offline only) identical frames count again after this
LOG_LIMIT = 4000
LOG_TAIL = 60
# Executor defaults on top of stage283_auto.DEFAULT_OPTIONS: a new run per launch at most; waiting is safe, and the
# 12-18 recording shows a 143.5 s Now Loading between weeks, so the idle stop waits 180 s instead of 45 s.
RUN_DEFAULTS = {"runs": 1, "idle_pause_s": 180.0}
OPTION_KEYS = {"unit_slot", "main_attr", "goal", "style", "role_target", "new_run", "allow_unsampled", "idle_pause_s", "pause_at_stage",
               "stage_route", "stage_event", "end_groups", "team_source", "owned_cards", "team_version", "team_members", "allow_team_edit",
               "team_only", "p_card", "team_pick"}

# ---------------------------------------------------------------- slots (table actions + Click nodes)

CARD_SLOT = {"x": range(160, 1001, 8), "y": 455, "w": 12, "h": 36}          # inside lowered (y 449-529) and raised (416-496)
OFFER_SLOT = {"x": range(912, 1197, 12), "dy": 7, "w": 24, "h": 30}         # inside [left+10, cy-20, 50, 45]
LEARN_SLOT = {"x": range(876, 1217, 24), "dy": 6, "w": 64, "h": 22}         # inside [left-25, cy+30, 130, 34]
HOME_STAGE283_RECT = [880, 620, 80, 60]   # home bar 「283ステージ」 (label 864-953 x 635-673 on five homes 12-02..12-18)
HOME_LABEL_BOX = (856, 630, 958, 678)     # (x0, y0, x1, y1) only_rec line 「283ステ…」


def _kebab(name: str) -> str:
    out = []
    for i, ch in enumerate(name.replace(".", "-")):
        if ch.isupper() and i and name.replace(".", "-")[i - 1] not in "-":
            out.append("-")
        out.append(ch.lower())
    return "".join(out)


@dataclasses.dataclass(frozen=True)
class Slot:
    name: str        # e.g. "Battle.Card.X160"
    action: str      # planner action (stage283_auto) or a navigation action
    rect: tuple      # (x, y, w, h) canvas rect = the table action rect = the Click node target
    guard: str       # native guard node name suffix (SC.Stage283.Guard.<guard>)
    consuming: bool = False
    wheel: int | None = None
    enabled: bool = True
    team_edit: bool = False
    drag_to: tuple | None = None     # (x, y, w, h) where a Swipe from ``rect`` ends (SC.PipelineDrag.v1)

    @property
    def id(self) -> str:
        return SPEND_ACTION if self.consuming else "stage283-" + _kebab(self.name)

    @property
    def node(self) -> str:
        return CLICK_PREFIX + self.name

    @property
    def pick(self) -> str:
        return PICK_PREFIX + self.name

    @property
    def family(self) -> str:
        if self.consuming:
            return START_FAMILY
        if self.team_edit:
            return TEAM_FAMILY
        return FAMILY


def _xywh(box) -> tuple:
    return tuple(ar.xywh(box))


def _slots() -> tuple:
    s = []
    add = lambda name, action, rect, guard, consuming=False: s.append(Slot(name, action, tuple(rect), guard, consuming))
    add("Battle.Confirm", "confirm", _xywh(ar.BOX_CONFIRM), "Confirm")
    add("Battle.Zone", "zone_confirm", _xywh(ar.BOX_ZONE), "Zone")
    add("Battle.Change", "change", _xywh(ar.BOX_CHANGE), "Change")
    for x in CARD_SLOT["x"]:
        add(f"Battle.Card.X{x}", "tap_card", (x, CARD_SLOT["y"], CARD_SLOT["w"], CARD_SLOT["h"]), "Battle")
    for slot in range(1, 5):
        x, y, w, h = auto.support_target(slot)
        add(f"Battle.Support{slot}", "open_support", (x + 6, y + 4, w - 12, h - 8), f"SupportReady{slot}")
    for attr, box in ar.LESSON_TABS.items():
        add(f"Board.Lesson{attr}", "choose_attr", _xywh((box[0] + 10, box[1] + 20, box[2] - 10, box[3] - 10)), "BoardLesson")
    add("Board.LessonStart", "start_lesson", _xywh(ar.BOX_BOARD_CENTRE), "LessonStart")
    card = ar.PLAN_CARDS["eigyo"]
    add("Board.PlanEigyo", "choose_plan", _xywh((card[0] + 15, card[1] + 30, card[2] - 15, card[3] - 20)), "BoardPlan")
    add_card = ar.PLAN_CARDS["add"]
    add("Board.PlanAdd", "choose_plan", _xywh((add_card[0] + 15, add_card[1] + 30, add_card[2] - 15, add_card[3] - 20)), "BoardPlan")
    del_card = ar.PLAN_CARDS["delete"]
    add("Board.PlanDelete", "choose_plan", _xywh((del_card[0] + 15, del_card[1] + 30, del_card[2] - 15, del_card[3] - 20)), "BoardPlan")
    rest = ar.PLAN_CARDS["rest"]
    add("Board.PlanRest", "choose_plan", _xywh((rest[0] + 15, rest[1] + 30, rest[2] - 15, rest[3] - 20)), "BoardPlan")
    add("Board.PlanStart", "start_plan", _xywh(ar.BOX_BOARD_CENTRE), "PlanStart")
    add("Board.JishurenEnter", "enter_jishuren", _xywh(ar.BOX_BOARD_RIGHT), "JishurenEnter")
    add("Board.StageStart", "start_stage", _xywh(ar.BOX_BOARD_LEFT), "StageStart")
    for i, card in enumerate(ar.EIGYO_CARDS, 1):
        add(f"Eigyo.Card{i}", "choose_eigyo", _xywh((card[0] + 20, card[1] + 120, card[2] - 20, card[3] - 140)), "Eigyo")
    add("Eigyo.Go", "start_eigyo", _xywh(ar.BOX_EIGYO_GO), "EigyoGo")
    for row, cy in enumerate(ar.OFFER_ROWS_Y, 1):
        for x in OFFER_SLOT["x"]:
            add(f"Jishuren.Offer.R{row}X{x}", "select_offer", (x, cy - 20 + OFFER_SLOT["dy"], OFFER_SLOT["w"], OFFER_SLOT["h"]),
                "Jishuren")
    for row, cy in enumerate(ar.OFFER_ROWS_Y, 1):
        for x in LEARN_SLOT["x"]:
            add(f"Jishuren.Learn.R{row}X{x}", "learn", (x, cy + 30 + LEARN_SLOT["dy"], LEARN_SLOT["w"], LEARN_SLOT["h"]),
                "Learn")
    add("Jishuren.Reload", "reload", _xywh((ar.BOX_RELOAD[0], ar.BOX_RELOAD[1], ar.BOX_RELOAD[2], ar.BOX_RELOAD_COST[3])),
        "Reload")
    add("Jishuren.Quit", "quit_jishuren", _xywh(ar.BOX_JISHUREN_QUIT), "Jishuren")
    for index in range(ar.OWNED_MAX):
        cx, dy = ar.owned_centre(index), ar.owned_dy(index)
        add(f"Jishuren.Owned{index + 1}", "select_owned", (cx - 20, 225 + dy, 40, 40), "Jishuren")
        add(f"Jishuren.Forget{index + 1}", "forget", (cx - 40, 282 + dy, 80, 22), f"Forget{index + 1}")
    # Dialog buttons follow the title band (top 211 for 習得 / 自主練, 134 for 使用確認 on 12-18; 201-220 / 119-149 fit).
    add("Popup.LearnedClose", "close_popup", (575, 425, 130, 36), "PopupLearned")
    add("Popup.InsightClose", "close_popup", (575, 464, 130, 36), "PopupInsight")
    add("Popup.SupportClose", "close_popup", _xywh(ar.BOX_SUPPORT_CLOSE), "PopupSupport")
    add("Popup.SupportFire", "fire_skill", _xywh(ar.BOX_SUPPORT_FIRE), "PopupSupportFire")
    add("Popup.EigyoClose", "close_popup", _xywh(ar.BOX_POPUP_CLOSE_LOW), "PopupEigyoResult")
    add("Popup.TipClose", "close_popup", (565, 578, 150, 45), "PopupTip")
    add("Popup.ExtraEigyoSkip", "close_popup", (465, 555, 140, 45), "PopupExtraEigyo")
    add("Popup.RestOk", "confirm_rest", (685, 425, 125, 36), "PopupRest")
    add("Popup.ResumeProduce", "resume_produce", (775, 615, 140, 45), "PopupResume")
    add("Popup.ExtraEigyoGo", "extra_eigyo", (675, 555, 145, 45), "PopupExtraEigyoGo")
    add("Popup.ErrorReload", "error_reload", (575, 496, 130, 44), "PopupErrorReload")
    add("Popup.JishurenOk", "confirm_quit", (685, 425, 125, 36), "PopupJishurenQuit")
    add("Popup.CardPlanOk", "confirm_card_plan", (680, 470, 130, 40), "PopupCardPlan")
    add("Popup.StaminaStart", "start_produce", (675, 505, 145, 40), "Stamina", True)
    add("Result.Ok", "result_ok", _xywh(ar.BOX_RESULT_OK), "Result")
    add("Board.EffectReroll", "reroll_effect", (550, 532, 160, 48), "EffectReroll")
    add("End.Birth", "end_birth", (1100, 640, 140, 45), "EndOverall")
    add("End.Ok", "end_ok", (1105, 645, 140, 45), "EndBirth")
    add("Entry.Produce", "entry_produce", _xywh(ar.BOX_PRODUCE_CARD), "ProduceTop")
    add("Entry.Next", "entry_next", _xywh(ar.BOX_NEXT), "StageSelect")
    add("Entry.StagePageNext", "stage_page", _xywh(ar.BOX_STAGE_PAGE_NEXT), "StagePage")
    add("Entry.StagePagePrev", "stage_page", _xywh(ar.BOX_STAGE_PAGE_PREV), "StagePage")
    for slot in range(1, 11):
        add(f"Entry.Unit{slot}", "choose_unit", _xywh(ar.unit_tab(slot)), f"UnitTab{slot}")
    add("Entry.UnitDecide", "decide_unit", _xywh(ar.BOX_NEXT), "UnitDecide")
    add("Entry.RouteDecide", "decide_route", _xywh(ar.BOX_ROUTE_DECIDE), "Route")
    for index, box in enumerate(ar.ROUTE_TABS, 1):
        add(f"Entry.Route{index}", "choose_route", _xywh(box), f"RouteTab{index}")
    for row, (y0, y1) in enumerate(ar.ROUTE_CELL_Y):
        for col, (x0, x1) in enumerate(ar.ROUTE_CELL_X):
            add(f"Entry.RouteCell{col + 1}S{row + 1}", "route_cell", (x0 + 60, y0 + 16, x1 - x0 - 120, y1 - y0 - 32), "Route")
    # 心得 bar 「スライドで順番を変更」: a drag to the left inserts. Places are half pitches around the bar centre, so odd and
    # even counts have their own; only pairs of the same count parity exist.
    half = lambda k: int(round(CENTRE_X + k * PITCH / 2))  # noqa: E731
    for a in range(-(auto.ORDER_MAX - 1), auto.ORDER_MAX):
        for b in range(-(auto.ORDER_MAX - 1), a, 1):
            if (a - b) % 2 == 0:
                s.append(Slot(f"Order.F{a + auto.ORDER_MAX}T{b + auto.ORDER_MAX}", "drag_insight", (half(a) - 12, 50, 24, 24),
                              "Battle", drag_to=(half(b) - 8, 54, 16, 16)))
    for group in (1, 2, 3):
        add(f"End.Group{group}", "toggle_group", _xywh(ar.END_GROUP_CHECKS[group]), f"EndGroup{group}")
    for row, y0 in enumerate(ar.CARD_PICK_Y):
        for col, x0 in enumerate(ar.CARD_PICK_X):
            idx = row * 5 + col + 1
            add(f"CardPick.Slot{idx}", "pick_card", (x0 + 18, y0 + 36, 90, 100), "CardPick")
    add("CardPick.Confirm", "confirm_card_pick", (650, 632, 180, 48), "CardPickConfirm")
    add("CardPick.Cancel", "cancel_card_pick", (450, 632, 140, 48), "CardPickCancel")
    add("Nav.HomeStage283", "nav_home_stage283", HOME_STAGE283_RECT, "HomeStage283")
    # 283 Stage auto-team actions (72, non-consuming). Opened by the user on 2026-12-23; a run sends them only with
    # team_source=auto (task_action_ids).
    from agent.core import wing_team_edit as _wte
    tadd = lambda name, action, rect, guard, wheel=None: s.append(
        Slot(name, action, tuple(rect), guard, consuming=False, wheel=wheel, team_edit=True))
    tadd("Team.SlotP", "team_open_slot", _xywh(ar.BOX_SLOT_P), "UnitSlot")
    for s_name, s_box in ar.BOX_SLOT_S.items():
        tadd(f"Team.Slot{s_name}", "team_open_slot", _xywh(s_box), "UnitSlot")
    for phase, (_, _, rows) in _wte.PHASES.items():
        ph_tag = phase.upper()
        for r in range(1, rows + 1):
            for c in range(1, _wte.GRID_COLS + 1):
                tadd(f"Team.Tile.{ph_tag}R{r}C{c}", "team_pick_card", _wte.tile_rect(r, c, phase), "TeamPicker")
    tadd("Team.ScrollDown", "team_scroll_down", _wte.SCROLL_RECT, "TeamPicker", wheel=-60)
    tadd("Team.ScrollUp", "team_scroll_up", _wte.SCROLL_RECT, "TeamPicker", wheel=60)
    # 絞り込み popup: the training list's rects (training_filter); the tick is the checkbox beside the OCR'd name.
    from agent.core import training_filter as _tf
    tadd("Team.FilterOpen", "team_filter_open", (826, 110, 86, 26), "TeamPicker")
    tadd("Team.FilterTick", "team_filter_tick", _tf.TICK_RECT, "PopupTeamFilter")
    tadd("Team.FilterDown", "team_filter_down", (1060, 300, 30, 40), "PopupTeamFilter", wheel=-120)
    tadd("Team.FilterUp", "team_filter_up", (1060, 300, 30, 40), "PopupTeamFilter", wheel=120)
    tadd("Team.FilterApply", "team_filter_apply", (770, 604, 96, 40), "PopupTeamFilter")
    tadd("Team.FilterReset", "team_filter_reset", (586, 606, 110, 36), "PopupTeamFilter")
    tadd("Team.FilterCancel", "team_filter_cancel", (404, 606, 115, 36), "PopupTeamFilter")
    tadd("Team.ReplaceOk", "team_confirm_replace", (680, 470, 130, 40), "PopupTeamReplace")
    tadd("Team.Back", "team_back", _xywh(ar.BOX_PICKER_BACK), "TeamPicker")
    return tuple(s)


SLOTS = _slots()
STAGE283_DIALOG_TITLES = frozenset({"追加営業", "サポートアイドル詳細", "習得", "忘れる", "自主練", "プロデュース再開", "休憩確認", "エラー", "フォトカード追加確認", "フォトカード削除確認"})   # titles that exist only inside a run
BY_ID = {slot.id: slot for slot in SLOTS}
BY_ACTION = collections.defaultdict(list)
for _slot in SLOTS:
    BY_ACTION[_slot.action].append(_slot)
BY_ACTION = dict(BY_ACTION)
DYNAMIC = "team_filter_tick"          # taps the checkbox found on the frame, inside the slot rect
# Nav.Loop tries its 370+ click nodes in order, a Python call each (~1 s a round). The groups of the screen just read go first.
SCREEN_GROUPS = {"battle_lesson": ("Battle",), "battle_stage": ("Battle",), "week_board": ("Board",),
                 "jishuren": ("Jishuren",), "result": ("Result", "End"), "entry": ("Entry",),
                 "formation": ("Entry", "Team"), "team_picker": ("Team",), "card_pick": ("CardPick",),
                 "popup": ("Popup", "Team")}


LOOP_NODES = ("Nav.Loop", "Hold", "After")   # a wait or a settled tap decides on its next capture, without a detour


def loop_order(screen=None) -> list[str]:
    """Nav.Loop's ``next``: waiting first (one matching node per frame), then the clicks, the likely groups in front."""
    likely = SCREEN_GROUPS.get(screen, ())
    clicks = sorted(SLOTS, key=lambda s: s.name.split(".")[0] not in likely)
    return [NODE_PREFIX + "Hold", NODE_PREFIX + "Halted", *(s.node for s in clicks)]


def inside(rect, box) -> bool:
    x, y, w, h = rect
    bx, by, bw, bh = box
    return bx <= x and by <= y and x + w <= bx + bw and y + h <= by + bh


def choose_slot(action: str, box, end=None) -> Slot | None:
    """The slot of ``action`` whose whole rect lies inside the planner's target ``box`` (nearest centre), else None."""
    if not (isinstance(box, (list, tuple)) and len(box) == 4):
        return None
    if action == DYNAMIC:
        slot = BY_ACTION[action][0]
        return slot if inside(box, slot.rect) else None
    fits = [slot for slot in BY_ACTION.get(action, ()) if inside(slot.rect, box)
            and (slot.drag_to is None or end is not None and inside(slot.drag_to, end))]
    if not fits:
        return None
    cx, cy = box[0] + box[2] / 2, box[1] + box[3] / 2
    return min(fits, key=lambda s: (abs(s.rect[0] + s.rect[2] / 2 - cx) + abs(s.rect[1] + s.rect[3] / 2 - cy), s.name))


def task_action_ids(allow_spend=(), allow_team_edit: bool = False) -> frozenset:
    """Table action ids a Stage283Auto run may send: enabled non-consuming slots, team slots only with
    ``allow_team_edit=True``, and the consuming start only when it is in ``allow_spend``."""
    return frozenset(
        s.id for s in SLOTS
        if (not s.consuming or s.id in allow_spend)
        and (not s.team_edit or allow_team_edit)
    )


# ---------------------------------------------------------------- native guards (Pipeline)

def _ocr(roi, expected, only_rec=True, threshold=0.5):
    x0, y0, x1, y1 = roi
    node = {"recognition": "OCR", "roi": [x0, y0, x1 - x0, y1 - y0], "expected": list(expected), "threshold": threshold}
    if only_rec:
        node["only_rec"] = True
    return node


def _color(roi, lower, upper, count):
    x0, y0, x1, y1 = roi
    return {"recognition": "ColorMatch", "roi": [x0, y0, x1 - x0, y1 - y0], "lower": list(lower), "upper": list(upper),
            "count": count, "method": 4, "connected": False}


PINK = ((191, 0, 131), (255, 139, 214))       # stage283_screen._pink
BLUE = ((0, 0, 171), (119, 255, 255))         # stricter than stage283_screen._blue (B > 150, R < 120, B - R > 50)
RED = ((180, 0, 60), (255, 129, 189))          # a full charge counter (stage283_read._charge_digit_crops)
ORANGE = ((226, 111, 0), (255, 199, 119))     # stage283_auto_read.learn_button


def guard_nodes() -> dict:
    """Native guard nodes (SC.Stage283.Guard.*). Leaves are OCR/ColorMatch on the same fixed boxes read_targets uses."""
    g = {}
    leaf = {}

    def put(name, node):
        leaf[name] = node

    def both(name, *parts):
        g[name] = {"recognition": "And", "all_of": [GUARD_PREFIX + p for p in parts]}

    put("Is.BattleKind", _ocr((30, 2, 150, 38), ["^(レッスン|ステージ)$"]))
    put("Is.ConfirmText", _ocr(ar.BOX_CONFIRM, ["確定|碓定"]))
    put("Is.ConfirmPink", _color((460, 625, 660, 690), *PINK, 3900))
    put("Is.ChangeText", _ocr(ar.BOX_CHANGE, ["変更|变更"]))
    put("Is.ChangeBlue", _color((705, 630, 905, 690), *BLUE, 1500))
    put("Is.ZoneText", _ocr(ar.BOX_ZONE_TEXT, ["ゾーン"]))
    for slot, x in enumerate(CHARGE_X, 1):
        put(f"Is.SupportReady{slot}", _color((x, CHARGE_Y, x + CHARGE_WIDTH, CHARGE_Y + CHARGE_HEIGHT), *RED, 15))
    put("Is.DialogSupport", _ocr((450, 95, 830, 140), ["^サポ.トアイドル詳細$"]))
    put("Is.SupportClose", _ocr(ar.BOX_SUPPORT_CLOSE, ["閉じる"]))
    put("Is.SupportFire", _ocr(ar.BOX_SUPPORT_FIRE, ["スキル発動"]))
    put("Is.SupportFirePink", _color(ar.BOX_SUPPORT_FIRE, *PINK, 3500))
    put("Is.BoardLesson", _ocr(ar.BOX_BOARD_TITLE, ["^レッスン"]))
    put("Is.BoardPlan", _ocr(ar.BOX_BOARD_TITLE, ["^予定を選択"]))
    put("Is.BoardJishuren", _ocr(ar.BOX_BOARD_TITLE, ["^自主練"]))
    put("Is.BoardStage", _ocr(ar.BOX_BOARD_TITLE, ["^ステ.ジ"]))
    put("Is.LessonStart", _ocr(ar.BOX_BOARD_CENTRE, ["レッスン開始"]))
    put("Is.PlanStart", _ocr(ar.BOX_BOARD_CENTRE, ["予定を開始"]))
    put("Is.JishurenEnter", _ocr(ar.BOX_BOARD_RIGHT, ["自主練へ"]))
    put("Is.StageStart", _ocr(ar.BOX_BOARD_LEFT, ["ステ.ジ開始"]))
    put("Is.EigyoTitle", _ocr(ar.BOX_EIGYO_TITLE, ["営業を決め"]))
    put("Is.EigyoGo", _ocr(ar.BOX_EIGYO_GO, ["営業へ"]))
    put("Is.JishurenQuit", _ocr(ar.BOX_JISHUREN_QUIT, ["自主練をやめる"]))
    put("Is.Reload", _ocr(ar.BOX_RELOAD, ["ロード"]))
    for index in range(ar.OWNED_MAX):
        put(f"Is.Forget{index + 1}", _ocr(ar.forget_label_box(index), ["忘れる"]))
        put(f"Is.ForgetBlue{index + 1}", _color(ar.forget_pill_box(index), *BLUE, 1500))
    put("Is.LearnOrange", _color((860, 220, 1280, 560), *ORANGE, 1500))
    put("Is.DialogLearned", _ocr((450, 200, 830, 280), ["^習得$", "^忘れる$"]))   # 習得 / 忘れる: same 閉じる dialog
    put("Is.DialogClose", _ocr((555, 410, 725, 478), ["閉じる"]))
    put("Is.DialogInsight", _ocr((450, 175, 830, 240), ["^心得詳細$"]))
    put("Is.InsightClose", _ocr(ar.BOX_INSIGHT_CLOSE, ["閉じる"]))
    put("Is.DialogJishuren", _ocr((450, 200, 830, 280), ["^自主練$"]))
    put("Is.DialogOk", _ocr((665, 410, 830, 478), ["^OK$"]))
    put("Is.EigyoResultClose", _ocr(ar.BOX_POPUP_CLOSE_LOW, ["閉じる"]))
    put("Is.TipTitle", _ocr(ar.BOX_TIP_TITLE, ["\\S{3}"], threshold=0.5))
    put("Is.TipClose", _ocr(ar.BOX_TIP_CLOSE, ["閉じる"]))
    put("Is.ExtraEigyoTitle", _ocr(ar.BOX_EXTRA_EIGYO_TITLE, ["追加営業"]))
    put("Is.ExtraEigyoSkip", _ocr(ar.BOX_EXTRA_EIGYO_SKIP, ["見送"]))
    put("Is.DialogRest", _ocr((450, 200, 830, 280), ["^休憩確認$"]))
    put("Is.ResumeTitle", _ocr(ar.BOX_RESUME_TITLE, ["プロデュース再開"]))
    put("Is.ResumeGo", _ocr(ar.BOX_RESUME_GO, ["^再開$"]))
    put("Is.ResumeGoPink", _color(ar.BOX_RESUME_GO, *PINK, 3000))
    put("Is.ExtraEigyoGo", _ocr(ar.BOX_EXTRA_EIGYO_GO, ["追加営業"]))
    put("Is.ErrorTitle", _ocr(ar.BOX_ERROR_TITLE, ["エラー"]))
    put("Is.ErrorReload", _ocr(ar.BOX_ERROR_RELOAD, ["再読み込み"]))
    put("Is.ErrorReloadPink", _color(ar.BOX_ERROR_RELOAD, *PINK, 2500))
    put("Is.DialogCardPlan", _ocr((400, 160, 880, 236), ["フォトカード(追加|削除)確認"]))
    put("Is.DialogCardPlanOk", _ocr((665, 460, 830, 518), ["^OK$"]))
    put("Is.DialogCardPlanOkPink", _color((655, 450, 840, 530), *PINK, 3500))
    put("Is.DialogConfirm", _ocr((450, 160, 830, 236), ["^確認$"]))
    put("Is.DialogSameIdol", _ocr(ar.BOX_TEAM_CONFIRM_BODY, ["同[一ー]のアイドルが外れて"]))
    put("Is.StaminaTitle", _ocr((450, 120, 830, 205), ["^使用確認$"]))
    put("Is.StaminaButtonText", _ocr((655, 490, 840, 560), ["^プロ"]))
    put("Is.StaminaButtonPink", _color((655, 490, 840, 560), *PINK, 3800))
    put("Is.ResultOk", _ocr(ar.BOX_RESULT_OK, ["^OK$"]))
    put("Is.EffectReroll", _ocr(ar.BOX_REROLL_TEXT, ["効果変更"]))
    put("Is.EndBirthButton", _ocr(ar.BOX_END_BIRTH_TOP, ["ステ.ジアイドル"]))
    put("Is.EndBirthPink", _color(ar.BOX_END_BIRTH, *PINK, 4000))
    put("Is.EndTitle", _ocr(ar.BOX_END_TITLE, ["ステ.ジアイドル誕生"]))
    put("Is.EndOk", _ocr(ar.BOX_END_OK, ["[Oo][Kk]"]))
    put("Is.EndOkPink", _color(ar.BOX_END_OK, *PINK, 4000))
    put("Is.ProduceTop", _ocr(ar.BOX_PRODUCE_ANCHOR, ["ステ.ジアイドルを育成"]))
    put("Is.StageSelectHeader", _ocr(ar.BOX_HEADER, ["^ステ.ジ選択"]))
    put("Is.StagePage", _ocr(ar.BOX_STAGE_PAGE, ["^[1-9] ?/ ?[2-9]$"]))
    put("Is.Next", _ocr(ar.BOX_NEXT, ["次"]))
    put("Is.NextPink", _color(ar.BOX_NEXT, *PINK, 2400))
    put("Is.UnitCrumbs", _ocr((300, 8, 980, 60), ["ステ.ジ選択"], threshold=0.4))
    put("Is.Decide", _ocr(ar.BOX_NEXT, ["決定|决定"]))
    for slot in range(1, 11):
        put(f"Is.UnitTab{slot}", _ocr(ar.unit_tab(slot), [f"^ユ.ット{slot}$"]))
    put("Is.RouteTitle", _ocr(ar.BOX_ROUTE_TITLE, ["内容選択"], threshold=0.4))
    put("Is.RouteDecide", _ocr(ar.BOX_ROUTE_DECIDE, ["決定|决定"]))
    put("Is.RouteDecidePink", _color(ar.BOX_ROUTE_DECIDE, *PINK, 3300))
    for index, box in enumerate(ar.ROUTE_TABS, 1):
        put(f"Is.RouteTab{index}", _ocr(box, [f"SELECT\\s*{index}"], threshold=0.4))
    for group, pill in ar.END_GROUP_PILLS.items():
        put(f"Is.EndGroup{group}", _ocr(pill, [f"グル.プ{group}"], threshold=0.4))
    put("Is.CardPickTitle", _ocr(ar.BOX_CARD_PICK_TITLE_1, ["フォトライブラリー|フォトカード"], threshold=0.5))
    put("Is.CardPickConfirmPink", _color(ar.BOX_CARD_PICK_CONFIRM, *PINK, 3500))
    put("Is.CardPickCancel", _ocr(ar.BOX_CARD_PICK_CANCEL, ["キャンセル"]))
    put("Is.HomeStage283", _ocr(HOME_LABEL_BOX, ["^283ステ"]))
    put("Is.FilterTitle", _ocr(ar.BOX_FILTER_TITLE, ["絞り込み"], threshold=0.5))
    put("Is.FilterApplyPink", _color((740, 590, 896, 660), *PINK, 3500))
    put("Is.TeamPickerTitle", _ocr(ar.BOX_PICKER_TITLE, ["(プロデュース|サポート|サボート)アイドル編成"], threshold=0.5))
    g["Battle"] = {"recognition": "And", "all_of": [GUARD_PREFIX + "Is.BattleKind"]}
    both("Confirm", "Is.BattleKind", "Is.ConfirmText", "Is.ConfirmPink")
    both("Zone", "Is.BattleKind", "Is.ZoneText")
    both("Change", "Is.BattleKind", "Is.ChangeText", "Is.ChangeBlue")
    for slot in range(1, 5):
        both(f"SupportReady{slot}", "Is.BattleKind", f"Is.SupportReady{slot}")
    both("PopupSupport", "Is.DialogSupport", "Is.SupportClose")
    both("PopupSupportFire", "Is.DialogSupport", "Is.SupportFire", "Is.SupportFirePink")
    both("BoardLesson", "Is.BoardLesson")
    both("LessonStart", "Is.BoardLesson", "Is.LessonStart")
    both("BoardPlan", "Is.BoardPlan")
    both("PlanStart", "Is.BoardPlan", "Is.PlanStart")
    both("JishurenEnter", "Is.BoardJishuren", "Is.JishurenEnter")
    both("StageStart", "Is.BoardStage", "Is.StageStart")
    both("EffectReroll", "Is.BoardStage", "Is.EffectReroll")
    both("Eigyo", "Is.EigyoTitle")
    both("EigyoGo", "Is.EigyoTitle", "Is.EigyoGo")
    both("Jishuren", "Is.JishurenQuit")
    both("Learn", "Is.JishurenQuit", "Is.LearnOrange")
    both("Reload", "Is.JishurenQuit", "Is.Reload")
    for index in range(1, ar.OWNED_MAX + 1):
        both(f"Forget{index}", "Is.JishurenQuit", f"Is.Forget{index}", f"Is.ForgetBlue{index}")
    both("PopupLearned", "Is.DialogLearned", "Is.DialogClose")
    both("PopupInsight", "Is.DialogInsight", "Is.InsightClose")
    both("PopupJishurenQuit", "Is.DialogJishuren", "Is.DialogOk")
    both("PopupEigyoResult", "Is.EigyoResultClose")
    both("PopupTip", "Is.TipTitle", "Is.TipClose")
    both("EndOverall", "Is.EndBirthButton", "Is.EndBirthPink")
    both("EndBirth", "Is.EndTitle", "Is.EndOk", "Is.EndOkPink")
    both("PopupExtraEigyo", "Is.ExtraEigyoTitle", "Is.ExtraEigyoSkip")
    both("PopupRest", "Is.DialogRest", "Is.DialogOk")
    both("PopupResume", "Is.ResumeTitle", "Is.ResumeGo", "Is.ResumeGoPink")
    both("PopupExtraEigyoGo", "Is.ExtraEigyoTitle", "Is.ExtraEigyoGo")
    both("PopupErrorReload", "Is.ErrorTitle", "Is.ErrorReload", "Is.ErrorReloadPink")
    both("PopupCardPlan", "Is.DialogCardPlan", "Is.DialogCardPlanOk", "Is.DialogCardPlanOkPink")
    both("PopupTeamReplace", "Is.DialogConfirm", "Is.DialogSameIdol", "Is.DialogCardPlanOk", "Is.DialogCardPlanOkPink")
    both("PopupTeamFilter", "Is.FilterTitle", "Is.FilterApplyPink")
    both("Stamina", "Is.StaminaTitle", "Is.StaminaButtonText", "Is.StaminaButtonPink")
    both("Result", "Is.ResultOk")
    both("ProduceTop", "Is.ProduceTop")
    both("StageSelect", "Is.StageSelectHeader", "Is.Next", "Is.NextPink")
    both("StagePage", "Is.StageSelectHeader", "Is.StagePage", "Is.NextPink")
    both("UnitDecide", "Is.UnitCrumbs", "Is.Decide", "Is.NextPink")
    both("UnitSlot", "Is.UnitCrumbs")
    both("TeamPicker", "Is.TeamPickerTitle")
    for slot in range(1, 11):
        both(f"UnitTab{slot}", "Is.UnitCrumbs", f"Is.UnitTab{slot}")
    both("Route", "Is.RouteTitle", "Is.RouteDecide", "Is.RouteDecidePink")
    for index in range(1, len(ar.ROUTE_TABS) + 1):
        both(f"RouteTab{index}", "Is.RouteTitle", f"Is.RouteTab{index}")
    for group in ar.END_GROUP_PILLS:
        both(f"EndGroup{group}", "Is.EndTitle", "Is.EndOkPink", f"Is.EndGroup{group}")
    both("CardPick", "Is.CardPickTitle")
    both("CardPickConfirm", "Is.CardPickTitle", "Is.CardPickConfirmPink")
    both("CardPickCancel", "Is.CardPickTitle", "Is.CardPickCancel")
    g["HomeStage283"] = {"recognition": "And", "all_of": ["SC.Common.Home.Guard", GUARD_PREFIX + "Is.HomeStage283"]}
    out = {GUARD_PREFIX + k: v for k, v in leaf.items()}
    out.update({GUARD_PREFIX + k: v for k, v in g.items()})
    return out


# ---------------------------------------------------------------- user-facing text (运行中)

ACTION_TEXT = {
    "tap_card": "选牌", "confirm": "出牌", "zone_confirm": "Zone 出牌", "change": "换牌", "open_support": "看支援技能", "fire_skill": "发动支援技能",
    "select_offer": "看心得", "select_owned": "看已有心得", "forget": "卖出心得", "learn": "习得心得", "reload": "刷新心得", "quit_jishuren": "结束自主練",
    "confirm_quit": "结束自主練", "close_popup": "关闭弹窗", "error_reload": "错误重载", "choose_attr": "选课程", "start_lesson": "上课",
    "choose_plan": "选营业", "start_plan": "开始予定", "choose_eigyo": "选营业档", "start_eigyo": "去营业", "extra_eigyo": "追加营业", "resume_produce": "继续培育", "confirm_rest": "确认休息", "end_birth": "诞生舞台偶像", "reroll_effect": "换舞台效果", "end_ok": "结算确认",
    "enter_jishuren": "进入自主練", "start_stage": "上台", "result_ok": "看结果", "entry_produce": "进入プロデュース",
    "entry_next": "选舞台", "stage_page": "翻到另一个舞台", "choose_unit": "选编队", "decide_unit": "确定编队", "decide_route": "确定路线",
    "choose_route": "选路线", "route_cell": "看路线效果", "drag_insight": "调整心得顺序", "toggle_group": "选分组",
    "start_produce": "开始一局（体力 −30）", "nav_home_stage283": "打开 283ステージ",
    "pick_card": "选照片卡", "confirm_card_pick": "确认选牌", "cancel_card_pick": "取消选牌", "confirm_card_plan": "确认卡片日程",
    "team_open_slot": "打开编队槽位", "team_pick_card": "选择编队卡",
    "team_scroll_down": "选卡列表下滚", "team_scroll_up": "选卡列表上滚", "team_back": "返回编队页", "team_confirm_replace": "确认换下同一偶像",
    "team_filter_open": "打开筛选", "team_filter_tick": "勾选偶像", "team_filter_down": "筛选下滚", "team_filter_up": "筛选上滚",
    "team_filter_apply": "应用筛选", "team_filter_reset": "重置筛选", "team_filter_cancel": "取消筛选",
}
SCREEN_TEXT = {"battle_lesson": "课程", "battle_stage": "舞台", "week_board": "白板", "jishuren": "自主練",
               "result": "结果", "popup": "弹窗", "entry": "入口", "formation": "编队",
               "team_picker": "选卡", "card_pick": "选牌"}
STOP_TEXT = (
    ("done:run_end", "本局结束"), ("done:runs", "已达本次局数"), ("done:team_ready", "编队完成，未开局"), ("sample:", "采样暂停"), ("no_sample:rest", "精神不足需休息（未采样）"),
    ("no_sample:season3_4", "第 3 季起未采样"), ("no_policy:card_pick", "选牌页（无策略）"),
    ("unexpected:insight_list", "心得一览（计划外）"), ("unexpected:unit_detail", "ユニット詳細（计划外）"),
    ("uncertain:start_produce", "开局结果不确定"), ("start_spend_uncertain", "上次开局结果未确认"),
    ("spend_not_allowed", "未允许消耗体力开局"), ("stamina:", "体力确认框不符"), ("no_change:", "点击后画面未变化"),
    ("stuck:", "画面长时间无进展"), ("geometry:", "按钮位置不符"),
    ("stage:score_impossible", "心得出牌上限低于舞台得分要求，无法自动刷新，已暂停"),
    ("advice:no_legal_play", "没有可确认的牌组，换牌次数已用完"),
    ("advice:rank_sum", "所选牌的点数合计超过上限"),
    ("advice:too_many_cards", "选牌数量超过上限"),
    ("advice:blocked_card", "所选牌中有无法选择的牌"),
    ("advice:", "出牌建议不可用"), ("error_reload:", "错误重载次数已达上限"),
    ("eigyo:", "营业档位低于精神线"), ("click_not_sent", "点击未发出"), ("click_unavailable", "点击守卫未通过"),
    ("click_unconfirmed", "点击未确认"), ("decision_too_slow", "识别过慢"), ("lost", "画面未识别"),
    ("uncertain", "点击结果不确定"), ("spend_grant_refused", "消耗授权被拒"), ("spend_ledger", "消耗记录不可写"),
    ("decide_error", "识别出错"), ("begin:team_edit_not_ready", "自动编队未启用"),
    ("team_edit_plan_rejected", "没有可用的推荐编队"), ("team_edit_preview_changed", "卡组或推荐已更新，请刷新预览"),
    ("team_edit_wrong_unit", "换卡期间编队页签变化"), ("team_edit_unexpected_change", "换卡结果与预期不符"),
    ("team_edit_card_not_found", "推荐卡不在 283 选卡列表，已从推荐中排除，请重新开始"), ("team_edit_tile_not_enabled", "该选卡位置尚未验证"),
    ("team_edit_confirm_dialog", "换卡可能移除其他队员"), ("team_edit_confirm_timeout", "换下同一偶像的确认框未关闭"), ("team_edit_filter_open", "选卡筛选未关闭"),
    ("team_edit_open_no_change", "未能打开选卡页"), ("team_edit_no_change", "未能确认换卡结果"),
    ("team_edit_pick_timeout", "选卡后未返回编队页"), ("team_edit_wrong_picker", "选卡页类型不符"),
    ("team_edit_tile_ambiguous", "目标卡出现多次"), ("team_edit_badge_mismatch", "目标卡在队状态不符"),
    ("team_edit_scan_incomplete", "列表有未识别的卡牌"), ("team_edit_picker_unread", "选卡列表未能识别"),
    ("team_edit_scroll_overlap_lost", "滚动后可能跳过卡牌"), ("team_edit_scroll_stalled", "选卡列表未移动"),
    ("team_edit_scroll_unsettled", "选卡列表未稳定"), ("team_edit_scroll_budget", "已达选卡翻页上限"),
    ("team_edit_observation_timeout", "编队画面未稳定"), ("team_edit_lost_page", "换卡期间离开编队页"),
    ("team_edit_not_allowed", "自动编队动作未放行"), ("team_edit_", "自动编队暂停"),
    ("begin:team_rejected", "无法生成 283 推荐编队"), ("begin", "启动参数无效"), ("not_home", "不在首页或 283ステージ"), ("team_only", "仅编队，已停止"),
    ("target_outside_canvas", "目标越界"), ("input_disabled", "未开启输入"), ("stop", "已停止"),
)


def stop_text(reason) -> str:
    reason = str(reason or "stop")
    for prefix, text in STOP_TEXT:
        if reason.startswith(prefix):
            return text
    return reason[:40]


def step_text(state: dict | None, label: str) -> str:
    session = (state or {}).get("session") or {}
    season, week = session.get("season"), session.get("week")
    where = f"S{season} W{week}" if isinstance(season, int) and isinstance(week, int) else (
        f"S{season}" if isinstance(season, int) else None)
    return " · ".join(p for p in ("283 Stage", where, label) if p)


# ---------------------------------------------------------------- readers

def load_watcher_module():
    """tools/stage283_watch_worker without its sys.path side effect (it prepends tools/ for its own CLI)."""
    saved = list(sys.path)
    try:
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from tools import stage283_watch_worker as worker
    finally:
        sys.path[:] = saved
    return worker


class ContextOcr:
    """One-line OCR of a crop through the current Maa context (``run_recognition_direct``; no capture, no node)."""

    def __init__(self):
        self.context = None

    def __call__(self, crop_rgb):
        import numpy as np
        from maa.pipeline import JOCR

        if self.context is None:
            return []
        bgr = np.ascontiguousarray(crop_rgb[:, :, ::-1])
        height, width = bgr.shape[:2]
        if height < 2 or width < 2:
            return []
        param = JOCR(expected=["^.*$"], roi=(0, 0, width, height), threshold=0.0, only_rec=True)
        results = ocr_memo.results(self.context, param, bgr)
        return [(r.text, float(r.score)) for r in results if getattr(r, "text", None)]

    def items(self, frame_rgb, box):
        """Located text of ``box`` (x0, y0, x1, y1): [{"text", "box"}], frame coordinates."""
        import numpy as np
        from maa.pipeline import JOCR

        if self.context is None:
            return []
        x0, y0, x1, y1 = box
        param = JOCR(expected=["^.*$"], roi=(x0, y0, x1 - x0, y1 - y0), threshold=0.5)
        results = ocr_memo.results(self.context, param, np.ascontiguousarray(frame_rgb[:, :, ::-1]))
        return [{"text": r.text, "box": tuple(r.box)} for r in results if getattr(r, "text", None)]


# ---------------------------------------------------------------- 自动编队 (offline preparation only)

def prepare_auto_team(owned_cards, main_attr="auto", *, cards=None, manifest_path=None, unit_slot=1,
                      p_card=None, role_target="auto", skill_tags=None, bonuses=None, current_cards=None, pick=None) -> dict:
    """Unified 283 team recommendation (delegates to ``stage283_team.prepare``; pure planning, no input)."""
    from agent.core import stage283_team as team_mod

    return team_mod.prepare(
        owned_cards,
        main_attr=main_attr,
        unit_slot=unit_slot,
        p_card=p_card,
        role_target=role_target,
        skill_tags=skill_tags,
        bonuses=bonuses,
        cards=cards,
        manifest_path=manifest_path,
        current_cards=current_cards,
        pick=pick,
    )


def read_formation_slots(frame_rgb, index=None):
    """The five cards of a 283 ユニット編成 frame ({slot: {card_id, status, ...}}), for offline / future verification."""
    from agent.core.wing_unit_check import read_unit_cards

    return read_unit_cards(frame_rgb, index, layout="stage283_formation")


def home_stage283(frame_rgb, read) -> bool:
    """The home bar's 「283ステージ」 label (only_rec crop; reads 「283ステ…」)."""
    return ar.text(read, frame_rgb, HOME_LABEL_BOX, 0.6).startswith("283ステ")


# ---------------------------------------------------------------- executor

@dataclasses.dataclass
class Round:
    key: object
    kind: str                    # act / wait / pause / stale
    decision: dict
    slot: Slot | None
    memory: dict                 # planner memory after this frame (committed on wait/pause, or when the act is approved)
    started: float
    seconds: float
    state: dict
    digest: str | None = None
    committed: bool = False


def _five_cards(value) -> bool:
    return isinstance(value, list) and len(value) == 5 and all(
        isinstance(cid, str) and cid.isascii() and cid.isdigit() and len(cid) == 10 for cid in value)


def options_of(option) -> dict:
    """Validated run options (the launcher validates the same keys; unknown keys are refused)."""
    option = dict(option or {})
    unknown = sorted(set(option) - OPTION_KEYS)
    if unknown:
        raise ValueError(f"Stage283Auto 未知选项: {unknown}")
    checks = {"unit_slot": lambda v: type(v) is int and 1 <= v <= 10,
              "main_attr": lambda v: v in ("auto", *auto.ATTRS),
              "goal": lambda v: v in ("success", "great"),
              "role_target": lambda v: isinstance(v, str) and v in auto.roles.ROLE_TARGETS,
              "style": lambda v: v in auto.STYLES,
              "new_run": lambda v: type(v) is bool,
              "allow_unsampled": lambda v: type(v) is bool,
              "pause_at_stage": lambda v: type(v) is bool,
              "stage_route": lambda v: type(v) is int and 0 <= v <= auto.ROUTE_LEAST_RISK,
              "stage_event": lambda v: type(v) is bool,
              "end_groups": lambda v: (isinstance(v, list) and len(v) <= 3 and len(set(v)) == len(v)
                                       and all(type(x) is int and 1 <= x <= 3 for x in v)),
              "team_source": lambda v: v in ("unit", "auto"),
              "owned_cards": lambda v: v is None or isinstance(v, dict),
              "team_version": lambda v: v is None or (isinstance(v, str) and len(v) <= 64),
              "team_members": _five_cards,
              "team_pick": _five_cards,
              "p_card": lambda v: isinstance(v, str) and v.isascii() and v.isdigit() and len(v) == 10 and v[0] == "1",
              "allow_team_edit": lambda v: type(v) is bool,
              "team_only": lambda v: type(v) is bool,
              "idle_pause_s": lambda v: type(v) in (int, float) and 30 <= v <= 900}
    for key, value in option.items():
        if not checks[key](value):
            raise ValueError(f"Stage283Auto 选项 {key} 无效: {value!r}")
    if option.get("team_only") and not (option.get("team_source") == "auto" and option.get("allow_team_edit")):
        raise ValueError("Stage283Auto team_only 只用于自动编队")
    out = auto.options_of({**RUN_DEFAULTS, **{k: v for k, v in option.items() if k != "team_only"}})
    out["team_only"] = bool(option.get("team_only"))
    out["runs"] = 1
    for extra_key in ("owned_cards", "team_version", "team_members", "allow_team_edit", "p_card", "team_pick"):
        if extra_key in option:
            out[extra_key] = option[extra_key]
    return out


class Stage283Executor:
    """One supervised 283 Stage run (one launcher task) or the input-less AgentServer session."""

    def __init__(self, sink=None, authority=None, *, input_enabled=False, allow_start_spend=False,
                 clock=time.monotonic, capture_seq=None, store_path=None, ledger=None, evidence_dir=None,
                 read=None, catalog=None, owned_cards=None):
        self.owned_cards = owned_cards
        if type(input_enabled) is not bool or type(allow_start_spend) is not bool:
            raise ValueError("输入/消费授权必须为布尔值")
        self.sink = sink
        self.authority = authority
        self.input_enabled = input_enabled
        self.allow_start_spend = allow_start_spend and input_enabled
        self.clock = clock
        self.capture_seq = capture_seq
        self.store_path = Path(store_path) if store_path else None
        self.evidence_dir = Path(evidence_dir) if evidence_dir else None
        self.ocr = ContextOcr()
        self._read = read                    # tests / offline replay: a ready line reader
        self._catalog = catalog
        from agent.core import wing_ledger as wl
        self.ledger = ledger if isinstance(ledger, wl.SpendLedger) else wl.SpendLedger(ledger)
        self.reset()

    # ---- lifecycle ----------------------------------------------------------------------------------------
    def reset(self):
        self.active = False
        self.finished = None
        self.reason = None
        self.reported = True
        self.options = options_of({})
        self.fixed_strategy = None
        self.memory = auto.new_memory()
        self.unit_sample = None
        self.round = None
        self.pending_act = None
        self.unrun = (None, 0)
        self.stale = 0
        self.acts = 0
        self.decisions = 0
        self.nav = None                  # {"t0": ...} after the home 283ステージ tap until the page shows
        self.nav_taps = 0
        self.order_for = None            # screen whose click groups lead Nav.Loop
        self.away = 0                    # consecutive entry frames that are neither 283 Stage nor home
        self.went_home = False
        self.log = collections.deque(maxlen=LOG_LIMIT)
        self.timings = []
        self.spend_key = None
        self.ledger_pending = []
        self.last_text = None
        self.last_image = None
        self.watcher = None
        self.run_id = uuid.uuid4().hex[:12]
        self.started_at = None

    def begin(self, params) -> bool:
        p = dict(params or {})
        unknown = sorted(set(p) - {"options"})
        if unknown:
            raise ValueError(f"SC.Stage283.Begin 未知参数: {unknown}")
        option = dict(p.get("options") or {})
        self.reset()
        self.options = options_of(option)
        supported = getattr(self.authority, "tap_sequence_supported", None)
        self.options["tap_burst"] = bool(callable(supported) and supported())
        self.auto_team_plan = None
        if self.options["team_source"] == "auto":
            plan = self.auto_team_plan = self._prepare_team()
            self._log("auto_team_plan", status=(plan or {}).get("status"), version=(plan or {}).get("version"),
                      expected=(plan or {}).get("expected"), notes=(plan or {}).get("notes"),
                      problems=(plan or {}).get("rule_problems"), reason=(plan or {}).get("reason"))
            if not self.options.get("allow_team_edit", False):
                LOGGER.warning("283 Stage auto team refused: %s", (plan or {}).get("status"))
                raise ValueError("team_edit_not_ready")
            from agent.core import stage283_team_edit as te
            self.memory["team_edit"] = te.new_edit_state()
        if "goal" in option or "style" in option or "role_target" in option:
            from agent.core.stage283_policy import strategy_of
            self.fixed_strategy = strategy_of({"goal": self.options["goal"], "style": self.options["style"],
                                               "role_target": self.options["role_target"]})
        self.watcher = self._make_watcher()
        try:
            self.ledger_pending = self.ledger.pending()
            ledger_error = None
        except Exception as exc:   # unreadable ledger: never spend on doubt
            self.ledger_pending, ledger_error = [{"key": "unreadable", "state": "uncertain"}], str(exc)
        self.active, self.reported = True, False
        self.started_at = self.clock()
        safe_options = {k: ({"p": len(v.get("p") or ()), "s": len(v.get("s") or ())} if k == "owned_cards" and isinstance(v, dict) else v)
                        for k, v in self.options.items() if k != "team_members"}
        self._log("begin", options=safe_options, input_enabled=self.input_enabled,
                  allow_start_spend=self.allow_start_spend, ledger_pending=[e.get("key") for e in self.ledger_pending],
                  ledger_error=ledger_error)
        self._live_hold(step_text(None, "准备"))
        return True

    def _make_watcher(self):
        worker = load_watcher_module()
        from agent.core import stage283_effects
        from agent.core.stage283_session import SessionStore

        read = self._read if self._read is not None else worker.CachedReader(self.ocr)
        catalog = self._catalog if self._catalog is not None else stage283_effects.load_catalog()
        store = SessionStore(self.store_path) if self.store_path else SessionStore()
        watcher = worker.Watcher(read, store, catalog)
        if self.fixed_strategy is not None:
            fixed = dict(self.fixed_strategy)
            watcher.strategy = lambda: dict(fixed)
        return watcher

    # ---- helpers ------------------------------------------------------------------------------------------
    def _log(self, event, **fields):
        entry = {"event": event, "t": round(self.clock() - (self.started_at or self.clock()), 2), **fields}
        self.log.append(json.loads(json.dumps(entry, ensure_ascii=False, default=str)))

    def _live(self):
        try:
            from agent.core import live_status
            return live_status.current()
        except Exception:
            return None

    def _live_hold(self, text):
        if text == self.last_text:
            return
        self.last_text = text
        live = self._live()
        if live is not None:
            try:
                live.hold(text)
            except Exception:
                pass

    def _live_section(self, **fields):
        live = self._live()
        if live is None or not hasattr(live, "stage283"):
            return
        try:
            live.stage283(lambda s: s.update(fields))
        except Exception:
            pass

    def _key(self, image):
        if self.capture_seq is not None:
            try:
                return ("capture", self.capture_seq())
            except Exception:
                pass
        return ("digest", _digest(image))

    def stop(self, reason, finished=False):
        if not self.active:
            return
        self.active = False
        self.reason = str(reason)
        self.finished = self.reason if finished else None
        self._log("finish" if finished else "stop", reason=self.reason)
        state = self.round.state if self.round else None
        self._live_hold(step_text(state, ("完成 · " if finished else "停止 · ") + stop_text(self.reason)))
        self._live_section(stop=self.reason, stop_text=stop_text(self.reason), finished=bool(finished))
        self._keep_evidence()

    def _keep_evidence(self):
        if self.evidence_dir is None or self.last_image is None or self.finished:
            return
        try:
            from PIL import Image
            self.evidence_dir.mkdir(parents=True, exist_ok=True)
            safe = "".join(c if c.isalnum() else "_" for c in (self.reason or "stop"))[:48]
            name = f"{time.strftime('%Y%m%dT%H%M%S')}-{self.run_id}-{safe}.png"
            Image.fromarray(self.last_image[:, :, ::-1]).save(self.evidence_dir / name)
            self._log("evidence", file=name)
        except Exception:
            LOGGER.exception("283 Stage evidence frame not written")

    def _keep_team_frame(self, image, action):
        """team_only runs keep the frame before every edit tap (picker positions, dialogs): private samples."""
        if self.evidence_dir is None:
            return
        try:
            from PIL import Image
            folder = self.evidence_dir / f"team-{self.run_id}"
            folder.mkdir(parents=True, exist_ok=True)
            Image.fromarray(image[:, :, ::-1]).save(folder / f"{self.acts:03d}-{action}.png")
        except Exception:
            LOGGER.exception("283 Stage team frame not written")

    # ---- the round ----------------------------------------------------------------------------------------
    def decide(self, image, context=None) -> Round:
        """The round of this capture: computed once (readers + planner), cached for the other nodes of the list."""
        key = self._key(image)
        if self.round is not None and self.round.key == key and (
                key[0] == "capture" or self.clock() - self.round.started < DIGEST_ROUND_S):
            return self.round
        prev = self.round
        if self.pending_act is not None and self._withdraw_unsent():
            prev.committed = False      # approved by its Pick, but the guard after it failed: nothing was tapped
        if prev is not None and prev.kind == "act" and not prev.committed:
            action = prev.decision["action"]
            count = self.unrun[1] + 1 if self.unrun[0] == action else 1
            self.unrun = (action, count)
            self._log("act_not_run", action=action, slot=prev.slot.name if prev.slot else None, count=count)
            if count >= MAX_UNRUN:
                self.stop("click_unavailable:" + action)
        started = self.clock()
        self.ocr.context = context
        self.last_image = image
        if not self.active:
            rnd = Round(key, "pause", {"kind": "pause", "reason": self.reason or "stop"}, None, self.memory, started, 0.0, {})
            self.round = rnd
            return rnd
        rnd = self._compute(key, image, started)
        self.round = rnd
        self.decisions += 1
        if rnd.kind in ("wait", "pause"):
            self.memory = rnd.memory
            rnd.committed = True
        if rnd.kind != "act":
            self.unrun = (None, 0)
        if rnd.kind == "pause":
            reason = rnd.decision["reason"]
            self.stop(reason, finished=reason.startswith("done:"))
        return rnd

    def _compute(self, key, image, started) -> Round:
        import numpy as np

        frame = np.ascontiguousarray(image[:, :, ::-1])
        state, decision = {}, None
        try:
            try:
                ctx = {"auto": True, "stage_roles": list(self.memory.get("stage_roles") or []),
                       "stage_zero_roles": list(self.memory.get("stage_zero_roles") or []),
                       "linked_rank": bool(self.memory.get("linked_rank")),
                       "selection_turn": self.memory.get("selection_turn"),
                       "blocked_turn": self.memory.get("blocked_turn"),
                       "blocked_cards": list(self.memory.get("blocked_cards") or [])}
                self.watcher.context = ctx
                state = self.watcher.state(frame)
            except Exception:  # noqa: BLE001 - same as the worker: a recognition bug is a wait, never a guess
                LOGGER.exception("283 Stage watcher failed")
                state = self.watcher._error("worker_error")
            state["targets"] = ar.read_targets(frame, self.watcher.read, state)
            state["t"] = started
            decision = self._team_edit_step(frame, state)
            if decision is None:
                decision = self._navigation(frame, state, started)
            if decision is None:
                decision = auto.plan(state, None, self.watcher.strategy(), self.options, self.memory)
            if self.options["team_source"] == "unit" and self.options.get("owned_cards"):
                self._observe_selected_unit(frame, state, decision)
            memory = decision.pop("memory")
            deck_update = decision.pop("deck_update", None)
            if deck_update is not None and not self.watcher.store.save_deck(state["session"], deck_update):
                self._log("deck_not_saved", reason="session_changed_or_unwritable")
        except Exception as exc:  # noqa: BLE001
            LOGGER.exception("283 Stage decision failed")
            decision, memory = {"kind": "pause", "reason": f"decide_error:{type(exc).__name__}"}, copy.deepcopy(self.memory)
        self._observe_ledger(state)
        kind, slot = decision["kind"], None
        if kind == "act":
            kind, slot, decision, memory = self._gate_act(state, decision, memory, started)
        seconds = round(self.clock() - started, 3)
        if kind == "pause":
            memory["paused"] = memory.get("paused") or decision["reason"]
        rnd = Round(key, kind, decision, slot, memory, started, seconds, _summary(state))
        self.timings.append(seconds)
        battle = state.get("battle") or {}
        target = battle.get("target") or {}
        score_info = {}
        if battle:
            score_info.update(tier=target.get("tier"), current=target.get("current"),
                              success=target.get("success"), great=target.get("great"))
        if decision.get("action") in ("confirm", "zone_confirm"):
            advice = state.get("advice") or {}
            score_info.update(expected=advice.get("expected"), multiplier=battle.get("multiplier"),
                              unmodelled=advice.get("unmodelled"), insights=(state.get("session") or {}).get("insights"),
                              submitted=[(c.get("position"), c.get("rank"), c.get("marks"))
                                         for c in battle.get("hand") or () if c.get("selected")])
        self._log("decide", kind=kind, action=decision.get("action"), reason=decision.get("reason"),
                  slot=slot.name if slot else None, target=(decision.get("targets") or [None])[0],
                  seconds=seconds, screen=state.get("screen"), page=(state.get("targets") or {}).get("page"),
                  stable=memory.get("stable"),
                  gap=target.get("gap"), turn=battle.get("turn"), **score_info)
        label = ACTION_TEXT.get(decision.get("action")) if kind == "act" else SCREEN_TEXT.get(state.get("screen"), "等待")
        if kind in ("act", "wait"):
            self._live_hold(step_text(state, label))
            session = state.get("session") or {}
            self._live_section(season=session.get("season"), week=session.get("week"), screen=state.get("screen"),
                               action=decision.get("action"), reason=decision.get("reason"), acts=self.acts,
                               role_target=self.options.get("role_target"),
                               build_role=session.get("build_role"),
                               insights=insight_view(session),
                               insight_max=session.get("insight_max"),
                               insight_count=session.get("insight_count"),
                               stage_effect=session.get("stage_effect"),
                               learn=learn_view(state),
                               unit=unit_view(session),
                               battle=battle_view(state))
        return rnd

    def _unit_evidence(self, frame, state, cards):
        from agent.core import stage283_team_observations as observations
        from agent.core.stage283_team_skills import read_skills

        unit = state.get("_auto_formation")
        skills = read_skills(frame, self.watcher.read) if not unit else None
        return observations.snapshot(cards, unit, state["targets"]["selected"], skills)

    def _save_unit_evidence(self, reading):
        if not reading or not (self.input_enabled or self.store_path):
            return
        from agent.core import stage283_team_observations as observations
        path = (self.store_path.with_name("team-observations.json") if self.store_path
                else observations.OBSERVATIONS)
        try:
            observations.remember(self.options.get("owned_cards", self.owned_cards), reading, path)
        except OSError as exc:
            self._log("team_observation_unavailable", error=type(exc).__name__)

    def _observe_selected_unit(self, frame, state, decision):
        """Use the existing navigation wait and confirmation frames. Never change a manual team decision."""
        previous, self.unit_sample = self.unit_sample, None
        t = state["targets"]
        if (t.get("page") != "unit_select" or t.get("selected") != self.options["unit_slot"]
                or t.get("loading") or state.get("error") or not (self.input_enabled or self.store_path)):
            return
        waiting = decision.get("reason") == "unstable"
        if not waiting and not (previous and decision.get("action") == "decide_unit"):
            return
        try:
            # Load the icon index on the mandatory wait, not in the time-sensitive action round.
            sample = self._unit_evidence(frame, state, read_formation_slots(frame))
            if waiting:
                self.unit_sample = sample
            elif previous == sample:
                self._save_unit_evidence(sample)
        except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
            self._log("team_observation_unavailable", error=type(exc).__name__)

    def _prepare_team(self):
        owned = self.options.get("owned_cards")
        if owned is None:
            owned = self.owned_cards
        if not owned:
            return {"status": "empty", "reason": "没有持有卡记录"}
        try:
            return prepare_auto_team(owned, self.options["main_attr"], unit_slot=self.options["unit_slot"],
                                     role_target=self.options["role_target"], p_card=self.options.get("p_card"),
                                     pick=self.options.get("team_pick"))
        except Exception as exc:  # Keep a failed recommendation local to new runs, never block resume.
            LOGGER.exception("283 Stage team recommendation failed")
            return {"status": "error", "reason": type(exc).__name__}

    def _remember_listing(self, step, edit):
        """A complete scan without the target: the game does not offer some owned cards in 283."""
        if not (self.input_enabled or self.store_path):
            return
        from agent.core import stage283_team_observations as observations

        path = (self.store_path.with_name("team-unlisted.json") if self.store_path else observations.UNLISTED)
        owned = self.options.get("owned_cards") or self.owned_cards
        try:
            missing = observations.remember_listing(
                owned, step["picker_kind"], step["seen"],
                [c for c in (edit.get("before_cards") or {}).values() if c], path, step.get("scope"))
        except (OSError, ValueError, TypeError) as exc:
            self._log("team_listing_unsaved", error=type(exc).__name__)
            return
        self._log("team_listing", kind=step["picker_kind"], card=step["card"], seen=len(step["seen"]),
                  unlisted=len(missing))

    def _team_edit_step(self, frame, state) -> dict | None:
        """Intercept new-run editing only. Never let an in-flight edit fall through to generic navigation."""
        if self.options["team_source"] != "auto":
            return None
        from agent.core import stage283_team_edit as te

        targets = state.get("targets") or {}
        page = targets.get("page")
        current = self.memory.get("team_edit") or {}
        active = current.get("active_step") is not None
        pending = self.memory.get("pending")
        if not active and page not in ("unit_select", "team_picker"):
            return None  # including resume and in-run prompts
        if not active and pending:
            if pending["action"] not in ("entry_next", "choose_unit") or auto.verify(pending, state) != "ok":
                return None  # regular verification, including waiting for decide_unit to take effect
        mem = self._observe_only(state)
        edit = mem.get("team_edit")
        plan = self.auto_team_plan or {}

        def stop(reason):
            return {"kind": "pause", "reason": reason, "memory": mem}

        if not edit or not self.options.get("allow_team_edit"):
            return stop("team_edit_not_allowed")
        if plan.get("status") != "ok" or plan.get("rule_problems"):
            return stop("team_edit_plan_rejected")
        if not current.get("target_slots"):
            members = [plan["p_card"], *plan["s_cards"]]
            if (self.options.get("team_version", plan["version"]) != plan["version"]
                    or self.options.get("team_members", members) != members):
                return stop("team_edit_preview_changed")
        if not active and page == "team_picker" and not edit.get("target_slots"):
            # A picker left open by an earlier stop. Leaving it changes nothing.
            back = (targets.get("buttons") or {}).get("back")
            if not back or targets.get("loading"):
                return {"kind": "wait", "reason": "team_edit_loading", "memory": mem}
            mem["acts"] += 1
            return {"kind": "act", "action": "team_back", "targets": [back], "expect": {"page": "unit_select"},
                    "guard": {"page": "team_picker"}, "reason": "返回编队页", "memory": mem}
        if not active and page == "unit_select" and targets.get("selected") != self.options["unit_slot"]:
            if edit.get("target_slots"):
                return stop("team_edit_wrong_unit")
            return None  # only an initial visit may switch tabs
        if pending:
            mem["last_done"] = {"action": pending["action"], "t": state["t"]}
            mem["pending"] = None

        # Keep one deadline across unread frames. A committed action starts a new observation interval.
        if mem["idle_since"] is None:
            mem["idle_since"] = state["t"]
        if state["t"] - mem["idle_since"] > self.options["idle_pause_s"]:
            return stop("team_edit_observation_timeout")

        def wait(reason):
            return {"kind": "wait", "reason": reason, "memory": mem}

        if targets.get("loading") or state.get("error") or page is None:
            edit.pop("observed", None)
            return wait("team_edit_loading")
        obs = {"now": state["t"], "page": page, "unit_slot": targets.get("selected"), "popup_title": targets.get("title"),
               "popup_body": targets.get("body"), "popup_ok": bool((targets.get("buttons") or {}).get("ok"))}
        evidence = None
        if page == "unit_select":
            if targets.get("selected") is None:
                edit.pop("observed", None)
                return wait("team_edit_read_tab")
            if targets["selected"] != self.options["unit_slot"]:
                return stop("team_edit_wrong_unit")
            obs["cards"] = read_formation_slots(frame)
            evidence = self._unit_evidence(frame, state, obs["cards"])
            identity = (page, targets["selected"], te._slots_map(obs["cards"]))
            previous = edit.get("reading")
            edit["reading"] = evidence
            if evidence != previous:
                evidence = None  # OCR disagreement must not hold up a verified team
        elif page == "team_picker":
            from agent.core.stage283_picker import read_picker
            if not active:
                return stop("team_edit_unexpected_picker")
            if edit["phase"] == "picking":
                # We already chose the card. No grid reads or second tap while the return is pending.
                identity = None
            else:
                obs.update(read_picker(frame, bool(targets.get("picker_filter_on"))), picker_kind=targets.get("picker_kind"),
                           picker_filter_on=bool(targets.get("picker_filter_on")),
                           filter_ready=True, settled=True)
                identity = (page, obs["picker_kind"], obs["picker_filter_on"], obs["picker_offset"],
                            obs["picker_thumb_top"], [(t.get("slot"), t.get("card_id"), t.get("status"),
                                                       t.get("in_unit")) for t in obs["picker_tiles"]])
        elif page == "popup" and obs["popup_title"] == "絞り込み":
            from agent.core import training_filter as tf
            half = tf.CHECK_SIZE // 2
            items = [{**i, "pink": tf.pink_ratio(frame, (max(0, i["box"][0] - tf.CHECK_OFFSET_X - half),
                                                         max(0, i["box"][1] + i["box"][3] // 2 - half),
                                                         tf.CHECK_SIZE, tf.CHECK_SIZE))}
                     for i in self.ocr.items(frame, ar.BOX_FILTER_CONTENT) if tf.given_name(i["text"])]
            obs.update(filter_count=targets.get("filter_count"), filter_items=items)
            identity = (page, "絞り込み", obs["filter_count"],
                        sorted((i["text"], i["box"][1] // 4, i["pink"] >= tf.PINK_TICKED) for i in items))
        elif page == "popup":
            identity = (page, obs["popup_title"], obs["popup_ok"])
        else:
            return stop("team_edit_lost_page")

        if identity is not None and edit.get("observed") != identity:
            edit["observed"] = identity
            return wait("team_edit_stabilizing")
        if page == "unit_select" and not edit.get("target_slots"):
            # Recheck once at the formation, after navigation and before committing to any edits.
            latest = self._prepare_team()
            if (latest.get("status") != "ok" or latest.get("version") != plan["version"]
                    or latest["expected"] != plan["expected"]):
                return stop("team_edit_preview_changed")
        step = te.plan_team_step(obs, plan, edit)
        act = step["action"]
        if act == "done":
            # Use the current raw frame, never a cached/overridden unit. The watcher already refreshed
            # session.unit. Don't remove it or mutate self.memory before a Pick actually commits.
            decision = auto.plan(state, None, self.watcher.strategy(), self.options, self.memory)
            decision["memory"]["team_edit"] = edit
            if decision.get("action") == "decide_unit":
                decision["memory"]["team_confirmed"] = True
                self._log("team_edit_done", edits_done=step["edits_done"], unit_slot=targets["selected"])
                self._save_unit_evidence(evidence)
            return decision
        if act == "wait":
            return wait(step["reason"])
        if act == "pause":
            if step.get("seen"):
                self._remember_listing(step, edit)
            return stop(step["reason"])
        edit.pop("observed", None)
        edit.pop("reading", None)
        mem["idle_since"] = None
        mem["acts"] += 1
        if act == "open_slot":
            btn = (targets.get("buttons") or {}).get(f"slot_{step['slot']}")
            if not btn:
                return stop("team_edit_slot_not_visible")
            return {"kind": "act", "action": "team_open_slot", "targets": [btn],
                    "expect": {"page": "team_picker"}, "guard": {"page": "unit_select", "slot": step["slot"]},
                    "reason": f"编辑 {step['slot']}", "memory": mem}
        if act == "pick_card":
            from agent.core import wing_team_edit as wte
            rect = list(wte.tile_rect(step["row"], step["col"], step["phase"]))
            return {"kind": "act", "action": "team_pick_card", "targets": [rect],
                    "expect": {"page": "unit_select"}, "guard": {"page": "team_picker", "card": step["card"]},
                    "reason": f"选择 {step['card']}", "memory": mem}
        if act.startswith("filter_"):
            name = {"filter_scroll": "filter_" + str(step.get("dir"))}.get(act, act)
            action = "team_" + name
            target = step["box"] if act == "filter_tick" else BY_ACTION[action][0].rect
            closes = act in ("filter_apply", "filter_cancel")
            return {"kind": "act", "action": action, "targets": [list(target)],
                    "expect": {"page": "team_picker" if closes else "popup"},
                    "guard": {"page": "team_picker" if act == "filter_open" else "popup"},
                    "reason": ACTION_TEXT[action] + (f" {step['idol']}" if step.get("idol") else ""), "memory": mem}
        if act == "confirm_replace":
            return {"kind": "act", "action": "team_confirm_replace", "targets": [targets["buttons"]["ok"]],
                    "expect": {"page": "unit_select"}, "guard": {"page": "popup", "card": step["card"]},
                    "reason": f"换下同一偶像 {step['slot']}", "memory": mem}
        if act == "scroll":
            from agent.core import wing_team_edit as wte
            scroll_action = "team_scroll_up" if step.get("dir") == "up" else "team_scroll_down"
            return {"kind": "act", "action": scroll_action, "targets": [list(wte.SCROLL_RECT)],
                    "expect": {"page": "team_picker"}, "guard": {"page": "team_picker", "dir": step["dir"]},
                    "reason": "翻页查找", "memory": mem}
        return stop("team_edit_unknown_step")

    def _navigation(self, frame, state, now) -> dict | None:
        """Home -> 283ステージ (read-only; nothing is spent). None: the planner decides this frame."""
        page = (state.get("targets") or {}).get("page")
        if self.nav is not None:
            if page == "produce_top" or state.get("in_stage283"):
                self._log("nav_done", seconds=round(now - self.nav["t0"], 2))
                self.nav = None
                return None
            if now - self.nav["t0"] > NAV_BUDGET_S:
                return {"kind": "pause", "reason": "no_change:nav_home_stage283", "memory": copy.deepcopy(self.memory)}
            return {"kind": "wait", "reason": "verify:nav_home_stage283", "memory": self._observe_only(state)}
        if state.get("in_stage283") or page is not None or state.get("screen") not in ("unknown", None):
            return None
        if (state.get("targets") or {}).get("loading"):
            return None
        if home_stage283(frame, self.watcher.read):
            if self.nav_taps >= MAX_NAV_TAPS:
                return {"kind": "pause", "reason": "stuck:home", "memory": copy.deepcopy(self.memory)}
            memory = self._observe_only(state)
            if memory["stable"] < 2:
                return {"kind": "wait", "reason": "unstable", "memory": memory}
            return {"kind": "act", "action": "nav_home_stage283", "targets": [list(HOME_STAGE283_RECT)],
                    "expect": {"page": "produce_top"}, "guard": {"screen": "home"}, "reason": "首页 283ステージ",
                    "memory": memory}
        return None

    def _observe_only(self, state) -> dict:
        """The planner memory after looking at this frame without deciding (frame count and two-frame stability)."""
        memory = copy.deepcopy(self.memory)
        memory["frame"] += 1
        sig = auto.signature(state) + ("|home" if state.get("screen") == "unknown" else "")
        memory["stable"] = memory["stable"] + 1 if sig == memory["last_sig"] else 1
        memory["last_sig"] = sig
        return memory

    def _gate_act(self, state, decision, memory, started):
        action = decision["action"]
        page = (state.get("targets") or {}).get("page")

        def pause(reason):
            return "pause", None, {"kind": "pause", "reason": reason}, memory

        slot = choose_slot(action, decision["targets"][0], decision.get("drag_to"))
        if slot is None or None in self._burst_slots(decision):
            return pause("geometry:" + action)
        if slot.team_edit and (not self.options.get("allow_team_edit") or self.options["team_source"] != "auto"):
            return pause("team_edit_not_allowed")
        if (self.options["team_source"] == "auto"
                and action in ("decide_unit", "route_cell", "choose_route", "decide_route", "start_produce")
                and not (memory.get("team_confirmed") and (memory.get("team_edit") or {}).get("phase") == "done")):
            return pause("team_edit_unverified")
        if self.options.get("team_only") and action in ("decide_unit", "route_cell", "choose_route", "decide_route", "start_produce"):
            return pause("done:team_ready" if action == "decide_unit" else "team_only")   # never leaves ユニット選択
        if action == "entry_next" and not self.allow_start_spend and not self.options.get("team_only"):
            return pause("spend_not_allowed:new_run")      # ステージ選択 proves no run in progress
        if action == "start_produce":
            if not self.allow_start_spend:
                return pause("spend_not_allowed:start_produce")
            if self.ledger_pending:
                return pause("start_spend_uncertain")
        if self.clock() - started > DECISION_STALE_S:
            self.stale += 1
            self._log("decision_stale", action=action, seconds=round(self.clock() - started, 3), count=self.stale)
            if self.stale > MAX_STALE:
                return pause("decision_too_slow")
            return "stale", slot, {"kind": "stale", "reason": "decision_too_slow", "action": action}, memory
        self.stale = 0
        return "act", slot, decision, memory

    @staticmethod
    def _burst_slots(decision) -> list:
        """The slots of the further cards tapped in a row with this one (None: outside every slot)."""
        burst = (decision.get("expect") or {}).get("burst") or ()
        return [choose_slot(decision["action"], item["target"]) for item in burst[1:]]

    def _observe_ledger(self, state):
        """Unresolved プロデュース開始 entries: an in-run screen confirms them; ステージ選択 (no run in progress) clears them."""
        if not (self.ledger_pending or self.spend_key):
            return
        screen, page = state.get("screen"), (state.get("targets") or {}).get("page")
        in_run = state.get("in_stage283") and screen in ("week_board", "battle_lesson", "battle_stage", "jishuren", "result")
        verdict = "confirmed" if in_run else ("rechecked" if page == "stage_select" else None)
        if verdict is None:
            return
        keys = [e.get("key") for e in self.ledger_pending if e.get("key") not in (None, "unreadable")]
        if self.spend_key and verdict == "confirmed":
            keys.append(self.spend_key)
        for key in keys:
            try:
                self.ledger.mark(key, verdict, f"observed:{screen}/{page}")
                self._log("spend_ledger", key=key, state=verdict)
            except Exception as exc:
                self._log("spend_ledger_error", key=key, error=str(exc))
        if verdict == "confirmed":
            self.spend_key = None
        self.ledger_pending = [e for e in self.ledger_pending if e.get("key") == "unreadable"]

    # ---- Pipeline hooks -----------------------------------------------------------------------------------
    def pick(self, context, image, slot_id):
        """``SC.Stage283.Decide``: the slot's table rect only for the decided, approved tap; else None."""
        if not self.active:
            return None
        rnd = self.decide(image, context)
        if rnd.kind != "act" or rnd.slot is None or rnd.slot.id != slot_id or rnd.committed or not self.active:
            return None
        if not self.input_enabled:
            self.stop("input_disabled")
            return None
        action = rnd.decision["action"]
        if rnd.slot.consuming:
            if self.authority is None:
                self.stop("spend_grant_refused:authority_missing")
                return None
            try:
                self.spend_key = self.ledger.record_intent(SPEND_ACTION, run_id=self.run_id, frame_sha=_digest(image),
                                                           detail={"stamina": rnd.decision.get("guard", {}).get("stamina")})
            except Exception as exc:
                self._log("spend_ledger_error", error=str(exc))
                self.stop("spend_ledger_unwritable")
                return None
            refusal = self.authority.authorize(SPEND_ACTION, image, APPROVER)
            self._log("spend_grant", action=SPEND_ACTION, refusal=refusal)
            if refusal:
                try:
                    self.ledger.mark(self.spend_key, "not_sent", "grant_refused")
                except Exception:
                    pass
                self.stop("spend_grant_refused:" + str(refusal))
                return None
        if rnd.slot.team_edit and self.options.get("team_only"):
            self._keep_team_frame(image, action)
        before = self.memory
        self.memory = rnd.memory
        rnd.committed = True
        self.acts += 1
        if action == "nav_home_stage283":
            self.nav = {"t0": self.clock()}
            self.nav_taps += 1
        then = [slot.id for slot in self._burst_slots(rnd.decision)]
        if then and (refusal := self.authority.stage_taps(rnd.slot.id, then)):
            self._log("tap_burst", refusal=refusal)     # only the first card goes out; the next frames put the rest right
        mark = getattr(self.authority, "click_mark", None)
        try:
            mark = mark() if callable(mark) else None
        except Exception:
            mark = None
        self.pending_act = {"action": action, "expect": rnd.decision.get("expect"), "slot": rnd.slot.name, "mark": mark, "consuming": rnd.slot.consuming,
                            "memory_before": before, "nav_before": (None if action == "nav_home_stage283" else self.nav)}
        self._log("act", action=action, slot=rnd.slot.name, rect=list(rnd.slot.rect),
                  target=rnd.decision["targets"][0], reason=rnd.decision.get("reason"))
        return tuple(rnd.decision["targets"][0]) if action == DYNAMIC else rnd.slot.rect

    def prefer_likely(self, context):
        """Reorder Nav.Loop for the next rounds: the click groups of the screen just read (or expected) come first."""
        rnd = self.round
        if context is None or rnd is None:
            return
        page = (rnd.decision.get("expect") or {}).get("page") if rnd.kind == "act" else None
        screen = {"unit_select": "formation"}.get(page, page)
        if screen not in SCREEN_GROUPS:
            screen = (rnd.state or {}).get("screen")
        if screen in SCREEN_GROUPS and screen != self.order_for:
            try:
                # every node that leads to the next decision (stage283_exec_build.LOOP_NODES)
                if all([context.override_next(NODE_PREFIX + name, loop_order(screen)) for name in LOOP_NODES]):
                    self.order_for = screen
            except Exception:  # noqa: BLE001 - speed only; the full list stays valid in any order
                LOGGER.exception("283 Stage loop order not applied")

    def _withdraw_unsent(self) -> bool:
        """At the next capture: an approved tap whose Click node never ran (its native guard or the frame guard failed
        after the Pick, so ``After`` never settled it). Proven unsent -> roll the planner memory back and return True;
        otherwise settle it as usual."""
        pending = self.pending_act
        since = getattr(self.authority, "clicks_since", None)
        outcome = None
        if pending["mark"] is not None and callable(since):
            try:
                outcome = since(pending["mark"])
            except Exception:
                outcome = None
        if outcome != "not_sent":
            self.settle_act()
            return False
        self.pending_act = None
        self.memory = pending["memory_before"]
        if pending["action"] in auto.SKIPPABLE:
            self.memory = copy.deepcopy(self.memory)
            auto.give_up(pending, self.memory)      # refused: optional, so it is not repeated for ever
        self.acts -= 1
        if pending["action"] == "nav_home_stage283":
            self.nav, self.nav_taps = pending["nav_before"], self.nav_taps - 1
        if pending["consuming"] and self.spend_key:
            try:
                self.ledger.mark(self.spend_key, "not_sent", "click_node_not_run")
            except Exception:
                pass
            self.spend_key = None
        self._log("act_withdrawn", action=pending["action"], slot=pending["slot"])
        return True

    def settle_act(self):
        """Resolve the approved tap against the controller history: ``not_sent`` stops (never re-sent)."""
        pending, self.pending_act = self.pending_act, None
        if pending is None:
            return None
        since = getattr(self.authority, "clicks_since", None)
        outcome = "unknown"
        if pending["mark"] is not None and callable(since):
            try:
                outcome = since(pending["mark"])
            except Exception:
                outcome = "unknown"
        self._log("act_result", action=pending["action"], sent=outcome)
        if pending["consuming"] and self.spend_key:
            try:
                if outcome in ("sent", "not_sent"):
                    self.ledger.mark(self.spend_key, outcome, "controller_history")
            except Exception:
                pass
        if outcome == "not_sent":
            self.stop("click_not_sent:" + pending["action"])
        else:
            self.unrun = (None, 0)
        return outcome

    def state(self, params, image, context=None) -> bool:
        want = (params or {}).get("want")
        if want == "after":
            self.settle_act()
            return True
        if want == "wait":
            if not self.active:
                return False
            return self.decide(image, context).kind in ("wait", "stale")
        if want == "halted":
            if self.active:
                self.decide(image, context)
            return not self.active
        if want == "in_stage283":
            return self._entry_view(image, context) == "stage283"
        if want == "away":
            view = self._entry_view(image, context)
            if view in ("stage283", "home"):
                self.away = 0
                return False
            self.away += 1
            if self.away < 3:
                return False
            if self.went_home:
                self.stop("not_home")
                return False
            self.went_home = True
            self._log("go_home", screen=view)
            self._live_hold(step_text(None, "回首页"))
            return True
        return False

    def _entry_view(self, image, context) -> str:
        """Entry check (no planner step): ``stage283`` / ``home`` / the classified screen."""
        import numpy as np

        if not self.active:
            return "stopped"
        self.ocr.context = context
        frame = np.ascontiguousarray(image[:, :, ::-1])
        try:
            state = self.watcher.state(frame)
            targets = ar.read_targets(frame, self.watcher.read, state)
        except Exception:  # noqa: BLE001
            return "unknown"
        if state.get("in_stage283") or targets.get("page") not in (None, "popup"):
            return "stage283"        # a dialog counts only inside 283 Stage (home popups go to SC.Popup.CloseKnown)
        if targets.get("page") == "popup" and (targets.get("title") in STAGE283_DIALOG_TITLES or targets.get("tip")):
            return "stage283"        # a run taken over on one of its own dialogs (live 2026-12-19: 追加営業)
        if home_stage283(frame, self.watcher.read):
            return "home"
        return str(state.get("screen") or "unknown")

    def stop_action(self, params) -> bool:
        if self.pending_act is not None:
            self.settle_act()
        reason = (params or {}).get("reason") or "stop"
        if self.active:
            mapped = {"clickUnconfirmed": "click_unconfirmed", "lost": "lost", "uncertain": "uncertain",
                      "begin": "begin", "halted": "stop"}.get(reason, reason)
            if mapped == "click_unconfirmed" and self.round is not None and self.round.decision.get("action"):
                mapped += ":" + self.round.decision["action"]
            self.stop(mapped)
        self.report()
        return self.finished is not None

    # ---- report -------------------------------------------------------------------------------------------
    def report(self):
        if self.reported:
            return
        self.reported = True
        outcome = self.finished or ("running" if self.active else (self.reason or "not_started"))
        timings = sorted(self.timings)
        safe_options = {k: ({"p": len(v.get("p") or ()), "s": len(v.get("s") or ())} if k == "owned_cards" and isinstance(v, dict) else v)
                        for k, v in self.options.items() if k != "team_members"}
        try:
            spend_open = bool(self.ledger.pending())
        except Exception:
            spend_open = True     # unreadable ledger: the start may be unconfirmed
        payload = {"spend_ledger": {"key": self.spend_key, "uncertain": spend_open},
                   "outcome": outcome, "finished": self.finished is not None, "reason": self.reason,
                   "stop_text": stop_text(self.reason) if self.reason else None, "acts": self.acts,
                   "decisions": self.decisions, "input_enabled": self.input_enabled,
                   "allow_start_spend": self.allow_start_spend, "options": safe_options,
                   "runs_started": self.memory.get("runs_started"), "spend_key": self.spend_key,
                   "decision_seconds": {"n": len(timings),
                                        "median": timings[len(timings) // 2] if timings else None,
                                        "p95": timings[int(len(timings) * 0.95)] if timings else None,
                                        "max": timings[-1] if timings else None},
                   "log": list(self.log)[-LOG_TAIL:]}
        if self.evidence_dir is not None:
            try:
                self.evidence_dir.mkdir(parents=True, exist_ok=True)
                name = f"{time.strftime('%Y%m%dT%H%M%S')}-{self.run_id}.jsonl"
                with open(self.evidence_dir / name, "w", encoding="utf-8") as fh:
                    for entry in self.log:
                        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
                payload["decision_log"] = name
            except OSError as exc:
                payload["decision_log_error"] = str(exc)
        if self.sink is not None:
            self.sink.add("stage283", json.loads(json.dumps(payload, ensure_ascii=False, default=str)))
            if self.finished is None:
                self.sink.add("fail", {"reason": "stage283:" + str(outcome)})
        LOGGER.info("283 Stage: %s", json.dumps({k: v for k, v in payload.items() if k != "log"},
                                                ensure_ascii=False, default=str)[:2000])


def _digest(image) -> str:
    import numpy as np
    if isinstance(image, np.ndarray):
        return hashlib.sha256(np.ascontiguousarray(image).data).hexdigest()
    return hashlib.sha256(bytes(image)).hexdigest()


def insight_view(session: dict) -> list[dict]:
    from agent.core.stage283_learn import zh_name

    details = {d["name"]: d for d in session.get("insight_details") or () if isinstance(d, dict) and d.get("name")}
    out = []
    for name in session.get("insights") or []:
        if not name:
            continue
        d = details.get(name) or {}
        out.append({"name": name, "zh": d.get("zh") or zh_name(name),
                    "stars": d.get("stars"), "kind": d.get("kind"), "short": d.get("short")})
        if len(out) >= 12:
            break
    return out


def learn_view(state: dict) -> dict | None:
    if state.get("screen") != "jishuren":
        return None
    raw = state.get("learn")
    if not isinstance(raw, dict) or not raw.get("name"):
        return None
    return {"name": raw.get("name"), "zh": raw.get("zh"), "verdict": raw.get("verdict"),
            "reason": raw.get("reason"), "short": raw.get("short"), "gain": raw.get("gain")}


def unit_view(session: dict) -> dict | None:
    raw = session.get("unit")
    if not isinstance(raw, dict) or not isinstance(raw.get("total_bonus"), dict):
        return None
    return {"total_bonus": dict(raw["total_bonus"]), "main_attr": raw.get("main_attr"),
            "p_tag": raw.get("p_tag"), "mental_supports": raw.get("mental_supports"),
            "exp_supports": raw.get("exp_supports")}


def battle_view(state: dict) -> dict | None:
    """Live-page view of a battle frame (like W.I.N.G.'s option list): the hand, the advised play and its alternatives."""
    if state.get("screen") not in ("battle_lesson", "battle_stage"):
        return None
    battle = state.get("battle") or {}
    advice = state.get("advice") or {}
    hand = [{"rank": card.get("rank"), "position": card.get("position"), "hidden": bool(card.get("hidden")),
             "selected": bool(card.get("selected")), "marks": list(card.get("marks") or []),
             "selectable": card.get("selectable", True) is not False}
            for card in battle.get("hand") or []]
    target = battle.get("target") or {}
    multiplier = battle.get("multiplier") or {}

    def option(item):
        return {"kind": item.get("kind", "play"), "cards": list(item.get("cards") or []), "role": item.get("role"),
                "points": item.get("expected", item.get("points"))}

    outlook = [{"turn": o.get("turn"), "attr": o.get("attr"), "value": o.get("value"), "known": bool(o.get("known"))}
               for o in advice.get("outlook") or () if isinstance(o, dict)][:6]
    omitted = [str(s) for s in advice.get("unmodelled") or () if isinstance(s, str) and not s.startswith("role_lock")][:8]
    return {
        "kind": "stage" if state["screen"] == "battle_stage" else "lesson",
        "turn": battle.get("turn"), "turn_max": battle.get("turn_max"),
        "confirm_left": battle.get("confirm_left"), "change_left": battle.get("change_left"),
        "mental": battle.get("mental"), "zone": battle.get("zone"), "gap": target.get("gap"), "tier": target.get("tier"),
        "target": {"current": target.get("current"), "success": target.get("success"), "great": target.get("great"),
                   "gap": target.get("gap"), "tier": target.get("tier")} if target else None,
        "attr": multiplier.get("attr"), "multiplier": multiplier.get("value"), "hand": hand,
        "advice": option(advice) | {"zone": bool(advice.get("zone")), "plan_total": advice.get("plan_total"),
                                    "role_target": advice.get("role_target"), "build_role": advice.get("build_role"),
                                    "aim_role": advice.get("aim_role"), "reason_code": advice.get("reason_code"),
                                    "outlook": outlook, "omitted": omitted,
                                    "terms": advice.get("terms"), "gains": advice.get("gains"),
                                    "skill": advice.get("skill")} if advice else None,
        "alternatives": [option(item) for item in advice.get("alternatives") or []][:3],
    }


def _summary(state: dict) -> dict:
    session = state.get("session") or {}
    return {"screen": state.get("screen"), "page": (state.get("targets") or {}).get("page"),
            "session": {"season": session.get("season"), "week": session.get("week")}}


def registrations(session: Stage283Executor):
    """({name: CustomRecognition}, {name: CustomAction}) bound to ``session`` (launcher / AgentServer / tests)."""
    from maa.custom_action import CustomAction
    from maa.custom_recognition import CustomRecognition

    from agent.core import task_common as tc

    class State(CustomRecognition):
        def analyze(self, context, argv):
            p = tc.params(argv.custom_recognition_param)
            ok = session.state(p, argv.image, context)
            if ok and p.get("want") in ("wait", "after"):
                session.prefer_likely(context)
            return CustomRecognition.AnalyzeResult(box=(0, 0, 1, 1), detail=p) if ok else None

    class Decide(CustomRecognition):
        def analyze(self, context, argv):
            p = tc.params(argv.custom_recognition_param)
            box = session.pick(context, argv.image, p.get("slot"))
            if box is None:
                return None
            return CustomRecognition.AnalyzeResult(box=tuple(box), detail={"slot": p.get("slot")})

    class Begin(CustomAction):
        def run(self, context, argv):
            try:
                return session.begin(tc.params(argv.custom_action_param))
            except (TypeError, ValueError, KeyError, OSError) as exc:
                LOGGER.error("SC.Stage283.Begin refused: %s", exc)
                session.active, session.reported, session.reason = False, False, f"begin:{exc}"
                session.report()
                return False

    class Stop(CustomAction):
        def run(self, context, argv):
            return session.stop_action(tc.params(argv.custom_action_param))

    return ({"SC.Stage283.State": State(), "SC.Stage283.Decide": Decide()},
            {"SC.Stage283.Begin": Begin(), "SC.Stage283.Stop": Stop()})
