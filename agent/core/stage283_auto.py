"""283 Stage full-auto planner: one pure step per frame. No I/O, no input.

``plan(state, session, strategy, options, memory)`` takes the worker's per-frame ``state`` (screen, battle, session,
advice, learn, ...) plus ``state["targets"]`` from agent/core/stage283_auto_read.read_targets, and returns one of

    {"kind": "act", "action": name, "targets": [[x, y, w, h]], "expect": {...}, "guard": {...}, "reason": str}
    {"kind": "wait", "reason": str}
    {"kind": "pause", "reason": str}

with ``"memory"`` added: the caller stores it and passes it back with the next frame. The executor taps the centre of
``targets[0]`` once and sends the next frame; the planner then checks ``expect`` before anything else. An expectation
that is contradicted or not met in time pauses the run for good (``memory["paused"]``), so an action whose result is
uncertain is never repeated. Acts need two identical consecutive frames (``stable``), no 「Now Loading」 and every
reading they use; whatever the readings do not positively support is ``wait`` and, past ``idle_pause_s``, ``pause``.
"""
from __future__ import annotations

import copy
import json
from typing import NamedTuple

from agent.core import stage283_effects as effects
from agent.core import stage283_policy as policy
from agent.core import stage283_roles as roles
from agent.core import stage283_stage_effects as stage_effects
from agent.core.stage283_learn import RANK_SETTLED, TIER_VALUE, active_family, family_tokens

CANVAS = (1280, 720)
FRAME_S = 0.5                       # assumed frame spacing when the state carries no time ("t", seconds)
STYLES = ("safe", "balanced", "bold")
ATTRS = ("Vo", "Da", "Vi")
# Strategy table. 均衡 is the best-yield plan plus the two live
# runs: concentrate one lesson genre, 営業 for EXP while mental allows, rest at ~200 (S3+ keeps ≥300 so the stage still has
# 200 for ゾーン), spend EXP on 心得 (reloads until something good shows), change toward flushes in stages, plan a no-draw
# stage hand as a whole and put ゾーン on its largest play. 稳妥 / 积极 move the same knobs a step either way.
MENTAL_REST = {"safe": 250, "balanced": 200, "bold": 150}   # rest when the cheapest 営業 would drop mental below this
ZONE_RESERVE = {"safe": 350, "balanced": 300, "bold": 250}  # the same line from S3 (stage needs 200 for ゾーン)
RELOADS = {"safe": 1, "balanced": 3, "bold": 5}             # 心得 reloads per 自主練 visit (EXP was left over)
LEARN_OK = {"safe": False, "balanced": False, "bold": False}  # stop burning S1 EXP on ok filler
LEARN_OK_FREE = {"safe": 9, "balanced": 9, "bold": 9}
EIGYO_MIN_COST = 10                # ミニライブ (12-18: 10 / 25 / 50 mental)
EXP_KEEP_AFTER_RELOAD = 300         # keep enough EXP for a core insight after reloading
EXP_KEEP_AFTER_REROLL_S1 = 150      # S1 reroll cushion; S2+ lethal effects may reroll down to 0
DEFAULT_OPTIONS = {
    "unit_slot": 1,                 # 编队槽 1–10
    "main_attr": "auto",            # 主属性 auto / Vo / Da / Vi
    "goal": "great",                # 目标 success / great
    "style": "balanced",            # 风格 safe / balanced / bold
    "role_target": "auto",          # 牌型偏好 auto / flush / full_house / straight
    "runs": 1,                      # new runs this session (the 使用確認 stamina consent)
    "new_run": True,                # start a run from the 283ステージ page when none is in progress
    "stamina_cost": 30,             # the only stamina change 使用確認 may show
    "allow_unsampled": True,        # play S3/S4 (unknown screens still stop on their own)
    "idle_pause_s": 45.0,           # waiting longer than this without progress pauses
    "pause_at_stage": False,        # sampling: stop on the stage board before 開始 (効果変更 is unsampled)
    "stage_route": 0,               # ステージ内容選択: 0 keeps the game's default, 1-3 picks SELECT 1-3, 4 the least risk
    "stage_event": False,           # ステージ選択: True takes the limited event stage while there is one
    "end_groups": [],               # ステージアイドル誕生: グループ 1-3 to tick before OK (none = untouched)
    "tap_burst": False,             # the host taps several hand cards of one frame in a row (set by the executor)
    "team_source": "unit",          # unit = keep current slots, auto = verify the executor's frozen team first
}
# seconds an action may take to show its expected result
BUDGET_S = {
    "tap_card": 3.0, "confirm": 25.0, "zone_confirm": 25.0, "change": 15.0,
    "select_offer": 4.0, "select_owned": 4.0, "forget": 8.0, "learn": 8.0, "reload": 8.0, "quit_jishuren": 6.0, "confirm_quit": 20.0,
    "close_popup": 8.0, "error_reload": 30.0, "choose_attr": 4.0, "start_lesson": 30.0, "choose_plan": 4.0, "start_plan": 20.0,
    "choose_eigyo": 4.0, "start_eigyo": 20.0, "extra_eigyo": 20.0, "resume_produce": 30.0, "confirm_rest": 20.0, "end_birth": 30.0, "reroll_effect": 10.0, "end_ok": 30.0, "enter_jishuren": 20.0, "start_stage": 30.0, "result_ok": 20.0,
    "choose_route": 4.0, "toggle_group": 5.0,
    "entry_produce": 20.0, "entry_next": 20.0, "stage_page": 20.0, "choose_unit": 4.0, "decide_unit": 20.0, "decide_route": 10.0,
    "start_produce": 60.0,
    "open_support": 8.0, "fire_skill": 20.0,
    "pick_card": 4.0, "confirm_card_pick": 20.0, "cancel_card_pick": 15.0, "confirm_card_plan": 15.0,
}
ROUTE_LEAST_RISK = 4
BATTLE = ("battle_lesson", "battle_stage")
# Optional looks and drags: one that shows nothing is given up and the run goes on.
SKIPPABLE = {"route_cell": 4.0, "drag_insight": 5.0, "open_support": 5.0, "fire_skill": 12.0}
MAX_TAP_MISSES = 4           # card taps per turn that raised another card or none: the hand is read again and re-planned
BURST_MAX = 8                # cards tapped in a row on one frame (webview_controller.TAP_SEQUENCE_MAX)
BURST_SETTLE_S = 1.5         # after such a row a still hand with another selection is corrected one card at a time
UNREAD_TAP_S = 12.0          # after a card tap the hand may stay unread this long (animation, a covered card)
MAX_SKILL_FAILS = 2          # taps on a skill without effect in one lesson or stage
MAX_ORDER_FAILS = 2          # drags without effect in one lesson or stage
ORDER_MAX = 6                # 心得 on the bar whose places are bound
# Free buttons whose first tap the game may swallow while an animation still runs (結果, live 2026-12-25): the same
# button is tapped again while the same page stands still. Never an action that spends or learns anything.
RETAP = {"result_ok", "end_birth", "close_popup", "stage_page"}
RETAP_AFTER_S = 4.0
RETAP_MAX = 4


def options_of(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    out = dict(DEFAULT_OPTIONS)
    if type(raw.get("unit_slot")) is int and 1 <= raw["unit_slot"] <= 10:
        out["unit_slot"] = raw["unit_slot"]
    if raw.get("main_attr") in ("auto", *ATTRS):
        out["main_attr"] = raw["main_attr"]
    if raw.get("goal") in policy.GOALS:
        out["goal"] = raw["goal"]
    if raw.get("style") in STYLES:
        out["style"] = raw["style"]
    if raw.get("role_target") in roles.ROLE_TARGETS:
        out["role_target"] = raw["role_target"]
    if type(raw.get("runs")) is int and 0 <= raw["runs"] <= 5:
        out["runs"] = raw["runs"]
    for key in ("new_run", "allow_unsampled", "pause_at_stage", "tap_burst", "stage_event"):
        if isinstance(raw.get(key), bool):
            out[key] = raw[key]
    if type(raw.get("stamina_cost")) is int and raw["stamina_cost"] > 0:
        out["stamina_cost"] = raw["stamina_cost"]
    if type(raw.get("stage_route")) is int and 0 <= raw["stage_route"] <= ROUTE_LEAST_RISK:
        out["stage_route"] = raw["stage_route"]
    if isinstance(raw.get("end_groups"), (list, tuple)):
        out["end_groups"] = sorted({g for g in raw["end_groups"] if type(g) is int and 1 <= g <= 3})
    if raw.get("team_source") in ("unit", "auto"):
        out["team_source"] = raw["team_source"]
    if isinstance(raw.get("idle_pause_s"), (int, float)) and raw["idle_pause_s"] > 0:
        out["idle_pause_s"] = float(raw["idle_pause_s"])
    return out


def new_memory() -> dict:
    return {"frame": 0, "last_sig": None, "stable": 0, "pending": None, "last_done": None, "paused": None,
            "idle_since": None, "visit": None, "runs_started": 0, "acts": 0}


# ---------------------------------------------------------------- helpers

def _now(state: dict, memory: dict) -> float:
    t = state.get("t")
    return float(t) if isinstance(t, (int, float)) else memory["frame"] * FRAME_S


def _targets(state: dict) -> dict:
    targets = state.get("targets")
    return targets if isinstance(targets, dict) else {"page": None, "loading": False, "buttons": {}}


def in_canvas(box) -> bool:
    return (isinstance(box, (list, tuple)) and len(box) == 4 and all(isinstance(v, int) for v in box)
            and box[2] > 0 and box[3] > 0 and box[0] >= 0 and box[1] >= 0
            and box[0] + box[2] <= CANVAS[0] and box[1] + box[3] <= CANVAS[1])


def _hand_sig(hand):
    return None if not hand else [(c.get("position"), c.get("rank"), bool(c.get("selected"))) for c in hand]


def _stage_effect(state: dict) -> str:
    rules = (state.get("_auto_stage_rules") if "_auto_stage_rules" in state else
             (state.get("session") or {}).get("stage_rules")) or {}
    return str(rules.get("effect_text") or "")


def _stage_id(state: dict) -> list:
    session = state.get("session") or {}
    return state.get("_auto_stage_id", [session.get("season"), session.get("week")])


def signature(state: dict) -> str:
    """What must stay identical over two frames before an act (animations and loading change it)."""
    battle = state.get("battle") or {}
    targets = _targets(state)
    session = state.get("session") or {}
    advice = state.get("advice") or {}
    data = [state.get("screen"), targets.get("page"), targets.get("loading"), sorted(targets.get("buttons") or {}),
            targets.get("selected"), targets.get("exp"), targets.get("mental"), targets.get("title"),
            [(o.get("box"), o.get("selected")) for o in targets.get("offers") or []], targets.get("owned_selected")]
    if state.get("screen") in BATTLE:
        data += [battle.get("turn"), battle.get("confirm_left"), battle.get("change_left"), battle.get("mental"),
                 (battle.get("target") or {}).get("current"),
                 _hand_sig(battle.get("hand")), advice.get("kind"), advice.get("cards"), advice.get("zone"),
                 [(s.get("charge"), s.get("charge_max")) for s in battle.get("supports") or ()]]
    if targets.get("support"):
        data += [targets["support"]]
    if state.get("screen") == "jishuren":
        data += [(state.get("learn") or {}).get("name"), session.get("insight_count"), session.get("insight_max"),
                 [o.get("cost") for o in targets.get("offers") or []], targets.get("forget_refund"), targets.get("reload_cost")]
    if targets.get("page") == "eigyo_select":
        data += [[(c.get("cost"), c.get("exp")) for c in targets.get("eigyo") or ()]]
    if targets.get("page") == "board_stage":
        data += [_stage_effect(state), _stage_id(state), targets.get("reroll_cost"),
                 session.get("insights"), session.get("insight_count")]
    if targets.get("page") == "run_end":
        data += [targets.get("groups_checked")]
    if targets.get("page") == "stage_select":
        data += [targets.get("stage")]
    if targets.get("page") == "stage_route":
        data += [targets.get("route_detail"), [bool(c.get("selected")) for c in targets.get("route_cells") or ()]]
    if state.get("screen") == "card_pick":
        data += [targets.get("mode"), targets.get("max_select"),
                 [(c.get("position"), c.get("rank"), c.get("bonus"), bool(c.get("selected")))
                  for c in targets.get("cards") or []]]
    return json.dumps(data, sort_keys=True, ensure_ascii=False, default=str)


def _act(action: str, box, expect: dict, guard: dict, reason: str) -> dict:
    return {"kind": "act", "action": action, "targets": [list(box)], "expect": expect, "guard": guard,
            "reason": reason}


def _wait(reason: str) -> dict:
    return {"kind": "wait", "reason": reason}


def _pause(reason: str) -> dict:
    return {"kind": "pause", "reason": reason}


def _tap_batch(taps: list, guard: dict) -> dict:
    """The first of a row of card taps; the rest ride in its ``expect`` and go out on the following captures."""
    (target, expect, reason), rest = taps[0], taps[1:]
    if rest:
        expect = dict(expect, batch=[{"target": t, "expect": e, "reason": r} for t, e, r in rest])
    return _act("tap_card", target, expect, guard, reason)


def _tap_burst(taps: list, guard: dict) -> dict:
    """Up to BURST_MAX cards tapped in a row on this one frame; the next frames must show all of them as planned."""
    taps = taps[:BURST_MAX]
    target, first, _ = taps[0]
    burst = [{"target": t, **{k: e[k] for k in ("index", "position", "rank", "selected")}} for t, e, _ in taps]
    expect = {k: v for k, v in first.items() if k != "selection_move"}   # one move per observed group only
    return _act("tap_card", target, dict(expect, burst=burst), guard, "; ".join(r for _, _, r in taps))


def _burst_missed(pending: dict, state: dict, memory: dict, now: float) -> bool:
    """The hand stands still in the same turn with another selection than the row of taps asked for (a tap the game did not
    take, or cards that move together). The rest of this turn is then tapped card by card."""
    expect, battle = pending["expect"], state.get("battle") or {}
    if (memory["stable"] < 2 or now - pending["t0"] < BURST_SETTLE_S + 0.3 * len(expect["burst"])
            or state.get("screen") != expect["screen"] or state.get("error") or _targets(state).get("loading")
            or battle.get("turn") != expect["turn"] or battle.get("confirm_left") != expect["confirm_left"]
            or len(battle.get("hand") or ()) != expect["count"]):
        return False
    memory["single_taps"] = expect["hand_key"]
    return True


def _next_in_batch(pending: dict, state: dict):
    """Use this capture for the next card immediately after the previous selection was observed."""
    batch = (pending.get("expect") or {}).get("batch") if pending and pending.get("action") == "tap_card" else None
    if not batch or state.get("error") or _targets(state).get("loading"):
        return None
    battle = state.get("battle") or {}
    expect = batch[0]["expect"]
    advice = state.get("advice") or {}
    if not advice.get("cards") or (expect["index"] in advice["cards"]) != expect["selected"]:
        return None  # new readings changed the recommendation during this sequence of raises
    hand = battle.get("hand") or []
    if (expect.get("hand_key") != policy.hand_key(state.get("screen"), battle, state.get("session") or {})
            or policy.selection_problem(state, advice.get("kind"), set(advice["cards"]))):
        return None
    if (state.get("screen") != expect["screen"] or battle.get("turn") != expect["turn"]
            or battle.get("confirm_left") != expect["confirm_left"] or len(hand) != expect["count"]):
        return None
    if "selection_move" in expect:
        if [i for i, c in enumerate(hand) if c.get("selected")] != expect["selection_move"][0]:
            return None  # another card moved as well; re-plan from the observed group
    card = hand[expect["index"]]
    if ((card.get("position"), card.get("rank")) != (expect["position"], expect["rank"])
            or card.get("selected") is None or bool(card["selected"]) == expect["selected"]
            or (expect["selected"] and not card.get("selectable", True))
            or card_target(card) != batch[0]["target"]):
        return None
    taps = [(item["target"], item["expect"], item["reason"]) for item in batch]
    return _tap_batch(taps, {"screen": expect["screen"], "turn": expect["turn"], "batch": len(batch)})


def card_target(card: dict) -> list[int] | None:
    """Tap box inside the visible strip of one hand card (box = [left, top, visible width, height])."""
    box = card.get("box")
    if not (isinstance(box, (list, tuple)) and len(box) == 4):
        return None
    left, top, width, _ = (int(v) for v in box)
    inner = max(8, min(width, 110) - 12)
    target = [left + 6, top + 30, inner, 80]
    return target if in_canvas(target) else None


# ---------------------------------------------------------------- verification

def verify(pending: dict, state: dict) -> str:
    """'ok' when the expected change is visible, 'fail' when the frame contradicts it, else 'wait'."""
    expect, action = pending["expect"], pending["action"]
    screen = state.get("screen")
    battle = state.get("battle") or {}
    targets = _targets(state)
    page = targets.get("page")
    if action == "tap_card":
        hand = battle.get("hand")
        if screen != expect["screen"] or not hand or state.get("error") or targets.get("loading"):
            return "wait"
        # A new turn with one fewer play supersedes the queue. A partial hand during a raise is transient.
        turn, left = battle.get("turn"), battle.get("confirm_left")
        if turn == expect["turn"] + 1 and left == expect["confirm_left"] - 1:
            return "ok"
        if turn != expect["turn"] or left != expect["confirm_left"] or len(hand) != expect["count"]:
            return "wait"
        for want in expect.get("burst") or (expect,):
            card = hand[want["index"]]
            if want["rank"] is not None and (card.get("position"), card.get("rank")) != (want["position"], want["rank"]):
                return "wait"     # a face-down card (rank None) may turn over when raised
            if card.get("selected") != want["selected"]:
                return "wait"
        return "ok"
    if action in ("confirm", "zone_confirm"):
        if screen in ("result", "week_board") or page in ("run_end", "run_overall") or targets.get("tip"):
            return "ok"     # a tip pops up only after the turn has been scored
        if screen in BATTLE:
            turn, left = battle.get("turn"), battle.get("confirm_left")
            if (turn is not None and turn > expect["turn"]) or (left is not None and left < expect["confirm_left"]):
                return "ok"
        return "wait"
    if action == "change":
        if screen not in BATTLE:
            return "wait"
        turn, left, change = battle.get("turn"), battle.get("confirm_left"), battle.get("change_left")
        if (turn is not None and turn != expect["turn"]) or (left is not None and left != expect["confirm_left"]):
            return "fail"
        return "ok" if change is not None and change < expect["change_left"] else "wait"
    if action == "select_offer":
        if page != "jishuren":
            return "wait"
        offers = targets.get("offers") or []
        if [o["box"][1] for o in offers] != expect["rows"] or len(offers) != expect["count"]:
            return "wait"
        chosen = [o["index"] for o in offers if o.get("selected")]
        return "ok" if chosen == [expect["index"]] else "wait"
    if action == "route_cell":
        chosen = [[c["col"], c["row"]] for c in targets.get("route_cells") or () if c.get("selected")]
        return "ok" if page == "stage_route" and chosen == [expect["cell"]] else "wait"
    if action == "drag_insight":
        if page == "popup" and targets.get("title") == "心得詳細":
            return "ok"     # it read as a tap; the dialog is closed next
        order = (state.get("session") or {}).get("insights") or []
        return "ok" if screen in BATTLE and expect["to"] < len(order) and order[expect["to"]] == expect["name"] else "wait"
    if action == "open_support":
        return "ok" if page == "popup" and targets.get("title") == SUPPORT_TITLE else "wait"
    if action == "fire_skill":
        slot = next((s for s in battle.get("supports") or () if s["slot"] == expect["slot"]), None)
        return "ok" if screen in BATTLE and slot and slot["charge"] < slot["charge_max"] else "wait"
    if action == "select_owned":
        return "ok" if page == "jishuren" and targets.get("owned_selected") == expect["index"] else "wait"
    if action == "forget":
        if page == "popup" and targets.get("title") == "忘れる":
            return "ok"
        count = (state.get("session") or {}).get("insight_count")
        return "ok" if page == "jishuren" and isinstance(count, int) and count < expect["count"] else "wait"
    if action == "learn":
        if page == "popup" and targets.get("title") == "習得":
            return "ok"
        count = (state.get("session") or {}).get("insight_count")
        if page == "jishuren" and isinstance(count, int) and count > expect["count"]:
            return "ok"
        return "wait"
    if action == "reload":
        exp = targets.get("exp")
        if page == "jishuren" and isinstance(exp, int) and exp < expect["exp"]:
            return "ok"
        return "wait"
    if action == "quit_jishuren":
        return "ok" if page == "popup" and targets.get("title") == "自主練" else "wait"
    if action == "close_popup":
        if page != "popup" and screen != "popup":
            return "ok"
        # A different dialog right after (live 2026-12-19: 営業 result → 追加営業が発生！) means this one closed.
        return "ok" if page == "popup" and targets.get("title") != expect.get("title", targets.get("title")) else "wait"
    if action == "error_reload":
        return "ok" if not (page == "popup" and targets.get("title") == "エラー") else "wait"
    if action == "entry_produce" and page == "popup" and targets.get("title") == "プロデュース再開":
        return "ok"   # a run in progress asks to resume first
    if action == "confirm_rest":
        return "wait" if page == "popup" and targets.get("title") == "休憩確認" else "ok"
    if action == "confirm_card_plan":
        return "wait" if page == "popup" and targets.get("title") == expect.get("title") else "ok"
    if action == "resume_produce":
        return "wait" if page == "popup" and targets.get("title") == "プロデュース再開" else "ok"
    if action == "extra_eigyo":
        return "wait" if page == "popup" and targets.get("title") == "追加営業" else "ok"
    if action == "reroll_effect":
        if page != "board_stage":
            return "wait"
        if _stage_id(state) != expect["stage"]:
            return "fail" if all(type(v) is int for v in _stage_id(state)) else "wait"
        exp = targets.get("exp")
        if type(exp) is not int or not _stage_effect(state):
            return "wait"
        if exp == expect["exp"] - expect["cost"]:
            return "ok"  # the same effect may be drawn again, but the exact EXP change must be observed
        return "fail" if exp != expect["exp"] else "wait"
    if action == "end_birth":
        return "ok" if page == "run_end" else "wait"
    if action == "end_ok":
        return "ok" if page not in ("run_end", "run_overall") and screen != "unknown" else "wait"
    if action in ("choose_attr", "choose_plan", "choose_eigyo", "choose_unit", "choose_route"):
        if page != expect["page"]:
            return "wait"
        return "ok" if targets.get("selected") == expect["selected"] else "wait"
    if action == "toggle_group":
        if page != "run_end":
            return "wait"
        return "ok" if (targets.get("groups_checked") or {}).get(str(expect["group"])) == expect["checked"] else "wait"
    if action in ("confirm_quit", "start_eigyo"):
        # The old board is visible again while the next week loads.
        if targets.get("loading") or state.get("error"):
            return "wait"
        if action == "start_eigyo" and screen == "popup":
            return "ok"
        old = "board_jishuren" if action == "confirm_quit" else "board_plan"
        boards = ("board_lesson", "board_jishuren", "board_stage", "board_plan")
        return "ok" if screen == "week_board" and page in boards and page != old else "wait"
    goal = {"start_lesson": ("battle_lesson",), "enter_jishuren": ("jishuren",),
            "start_stage": ("battle_stage",), "start_produce": ("week_board", "battle_lesson")}.get(action)
    if goal:
        return "ok" if screen in goal else "wait"
    if action == "entry_produce" and screen == "week_board":
        return "ok"   # a run in progress resumes at its board (taken over)
    if action == "start_plan" and expect.get("plan") in ("rest", "add", "delete"):
        return "ok" if screen == "card_pick" or page != "board_plan" else "wait"
    if action == "pick_card":
        if page != "card_pick":
            return "wait"
        cards = targets.get("cards") or []
        idx = expect["index"]
        if not 0 <= idx < len(cards):
            return "wait"
        return "ok" if bool(cards[idx].get("selected")) == expect["selected"] else "wait"
    if action in ("confirm_card_pick", "cancel_card_pick"):
        if targets.get("loading") or state.get("error"):
            return "wait"
        return "ok" if screen in ("week_board", "jishuren", "popup") else "wait"
    if action == "start_plan" and screen == "popup" and targets.get("work_report") and "close" in targets.get("buttons", {}):
        return "ok"
    if action == "stage_page":
        shown = (targets.get("stage") or {}).get("page")
        return "ok" if page == "stage_select" and shown and shown[0] == expect["shown"] else "wait"
    goal_page = {"start_plan": "eigyo_select", "entry_produce": "stage_select", "entry_next": "unit_select",
                 "decide_unit": "stage_route"}.get(action)
    if goal_page:
        return "ok" if page == goal_page else "wait"
    if action == "result_ok":
        return "ok" if screen != "result" and screen in ("week_board", "popup", "unknown", "battle_stage") else "wait"
    if action == "decide_route":
        return "ok" if page == "popup" and targets.get("title") == "使用確認" else "wait"
    return "fail"


# ---------------------------------------------------------------- battle

SUPPORT_TITLE = "サポートアイドル詳細"


def support_target(slot: int) -> list[int]:
    """Tap box on the portrait of S card 1-4 (centres 994 / 1072 / 1149 / 1227, recording 2026-12-02)."""
    return [(994, 1072, 1149, 1227)[slot - 1] - 26, 596, 52, 48]


def _plan_skill(state: dict, memory: dict, guard: dict) -> dict | None:
    """Open the portrait whose skill is due (or whose text is unknown); its dialog fires or closes."""
    skill = (state.get("advice") or {}).get("skill")
    if (not skill or _targets(state).get("loading")
            or memory.get("skill_fails", 0) >= MAX_SKILL_FAILS):
        return None
    if state.get("screen") == "battle_stage" and skill.get("action") != "look":
        import re
        effect_text = str(((state.get("session") or {}).get("stage_rules") or {}).get("effect_text") or "")
        if "アクティブステージスキル" in effect_text:
            m = re.search(r"(\d+)\s*回", effect_text)
            if m and memory.get("skills_fired", 0) >= int(m.group(1)):
                return None
    tried = memory.setdefault("skill_looks", [])
    if skill["action"] == "look":
        if skill["slot"] in tried:      # its dialog proved nothing: once per lesson or stage is enough
            return None
        tried.append(skill["slot"])
    memory["skill_open"] = dict(skill, sent=False)
    what = "read the skill" if skill["action"] == "look" else f"{skill['tag']} {skill['amount']}"
    return _act("open_support", support_target(skill["slot"]), {"slot": skill["slot"]}, guard, f"S{skill['slot']} {what}")


def _plan_order(state: dict, memory: dict, guard: dict) -> dict | None:
    """One 心得 to its recommended place, left to right (a drag inserts: the ones it passes move one place right)."""
    from agent.core.stage283_insight_icons import CENTRE_X, PITCH

    session = state.get("session") or {}
    order, names = session.get("insight_order") or {}, session.get("insights") or []
    want = order.get("recommended")
    if (not order.get("changed") or order.get("fixed") or not state["battle"].get("insight_order_read") or memory.get("order_fails", 0) >= MAX_ORDER_FAILS
            or not 2 <= len(names) <= ORDER_MAX or sorted(want or ()) != sorted(names) or len(set(names)) != len(names)
            or _targets(state).get("loading") or any(c.get("selected") for c in state["battle"].get("hand") or ())):
        return None
    to = next(i for i, name in enumerate(want) if names[i] != name)
    start = names.index(want[to])
    expect = {"name": want[to], "to": to, "from": start, "count": len(names)}
    box = lambda i: [int(round(CENTRE_X + (i - (len(names) - 1) / 2) * PITCH)) - 30, 30, 60, 66]  # noqa: E731
    return dict(_act("drag_insight", box(start), expect, guard, f"心得 {want[to]} {start + 1} → {to + 1}"), drag_to=box(to))


def _clear_hand(memory):
    for key in ("blocked_cards", "blocked_turn", "raise_misses", "tap_misses", "linked_rank",
                "selection_turn", "selection_moves", "forced_turn", "forced_cards"):
        memory.pop(key, None)


def plan_battle(state: dict, options: dict, memory: dict | None = None) -> dict:
    battle = state.get("battle") or {}
    advice = state.get("advice")
    buttons = _targets(state).get("buttons") or {}
    hand = battle.get("hand")
    turn, confirm_left, change_left = battle.get("turn"), battle.get("confirm_left"), battle.get("change_left")
    missing = [name for name, value in (("hand", hand), ("turn", turn), ("confirm_left", confirm_left),
                                        ("advice", advice)) if value is None]
    if missing == ["advice"] and policy.no_legal_play(state):
        return _pause("advice:no_legal_play")
    if missing:
        return _wait("readings:" + ",".join(missing))
    kind, want, zone = advice.get("kind"), set(advice.get("cards") or ()), bool(advice.get("zone"))
    rules = (state.get("session") or {}).get("stage_rules") or {}
    # Under FORCED_RANDOM, record cards the game pre-selected at turn start and never attempt to lower them.
    forced_set: set[int] = set()
    if memory is not None and state["screen"] == "battle_stage" and policy.FORCED_RANDOM in str(rules.get("effect_text") or ""):
        turn_key = policy.forced_key(battle, state["session"])
        detected_forced = list(battle.get("forced_cards") or [i for i, c in enumerate(hand) if c.get("selected")])
        if memory.get("forced_turn") != turn_key:
            memory["forced_turn"] = turn_key
            memory["forced_cards"] = detected_forced
        elif not memory.get("forced_cards") and detected_forced:
            memory["forced_cards"] = detected_forced
        forced_set = set(memory.get("forced_cards") or ())
    effect = rules.get("effect_text") if state["screen"] == "battle_stage" else None
    if kind == "change" and policy.no_draw(len(hand), effect):
        # Changing cannot refill a 20-card hand (no draws): play the best direct play instead (audit 2026-12-18).
        alternatives = advice.get("alternatives") or []
        if not alternatives:
            return _pause("advice:change_without_draws")
        advice = dict(advice, **alternatives[0], kind="play", zone=False)   # its role and points for the log / role lock
        kind, want, zone = "play", set(advice.get("cards") or ()), False
    if kind not in ("play", "change") or not want or any(not 0 <= i < len(hand) for i in want):
        return _wait("advice:incomplete")
    if kind == "change" and not (isinstance(change_left, int) and change_left > 0):
        return _wait("readings:change_left")
    key = policy.hand_key(state["screen"], battle, state.get("session") or {})
    linked = policy.is_rank_linked(effect or "") or bool(battle.get("linked_rank"))
    if memory is not None and state["screen"] == "battle_stage":
        if memory.get("selection_turn") != key:
            memory.update(selection_turn=key, selection_moves=[], linked_rank=False)
        # The stage title can be missed on takeover. A verified single raise
        # moving a second card of the same rank also establishes the rule.
        previous = memory["selection_moves"]
        if previous:
            before, index = previous[-1]
            rank = hand[index].get("rank")
            if index not in before and rank is not None and hand[index].get("selected") and any(
                    i != index and i not in before and c.get("selected") and c.get("rank") == rank
                    for i, c in enumerate(hand)):
                memory["linked_rank"] = True
        linked = linked or memory.get("linked_rank", False)
    want.update(forced_set)
    if linked:
        want = policy.expand_linked(hand, want)
    if memory is not None and memory.get("blocked_turn") not in (None, key):
        for field in ("blocked_cards", "blocked_turn", "raise_misses", "tap_misses"):
            memory.pop(field, None)
    problem = policy.selection_problem(state, kind, want, linked=linked, forced=forced_set)
    if problem:
        # A newly observed link changes the next watcher's input. A known rule cannot improve by waiting.
        if (linked and memory is not None and memory.get("linked_rank") and not battle.get("linked_rank")
                and not policy.is_rank_linked(effect or "")):
            return _wait("advice:linked_replan")
        return _pause("advice:" + problem)
    guard = {"screen": state["screen"], "turn": turn, "confirm_left": confirm_left, "hand": len(hand)}
    if memory is not None:
        drag = _plan_order(state, memory, guard)
        if drag is not None:
            return drag
        skill = _plan_skill(state, memory, guard)
        if skill is not None:
            return skill
    # Lower stray raised cards first (frees selection slots), never lowering forced-selected cards.
    order = [i for i, c in enumerate(hand) if c.get("selected") and i not in want and i not in forced_set]
    order += [i for i in sorted(want) if not hand[i].get("selected")]
    if order:
        if linked:
            # A single tap can move a whole rank. Re-read the group before choosing another.
            order = order[:1]
        selected = {i for i, c in enumerate(hand) if c.get("selected")}
        # Keep the planned order. The next capture verifies the previous selection and the next card
        # together so an unchanged hand needs no additional settle round between taps.
        taps = []
        for index in order:
            card = hand[index]
            target = card_target(card)
            if target is None:
                return _wait("readings:card_box")
            raise_ = not card.get("selected")
            expect = {"screen": state["screen"], "turn": turn, "confirm_left": confirm_left, "count": len(hand),
                      "index": index, "position": card.get("position"), "rank": card.get("rank"), "selected": raise_,
                      "hand_key": key}
            if memory is not None and state["screen"] == "battle_stage":
                move = [sorted(selected), index]
                if move in memory["selection_moves"]:
                    return _pause("advice:selection_cycle")
                expect["selection_move"] = move
                selected.symmetric_difference_update({index})
            taps.append((target, expect, f"{'raise' if raise_ else 'lower'} card {index} for {kind} {sorted(want)}"))
        if len(taps) > 1 and options.get("tap_burst") and (memory is None or memory.get("single_taps") != key):
            return _tap_burst(taps, guard)
        return _tap_batch(taps, guard)
    if kind == "change":
        if "change" not in buttons:
            return _wait("button:change")
        if _targets(state).get("loading"):
            return _wait("loading")   # 「Now Loading」 covers the 変更 button
        expect = {"turn": turn, "confirm_left": confirm_left, "change_left": change_left}
        return _act("change", buttons["change"], expect, guard, f"change {sorted(want)}")
    action, name = ("zone_confirm", "zone") if zone else ("confirm", "confirm")
    if name not in buttons:
        return _wait("button:" + name)
    expect = {"turn": turn, "confirm_left": confirm_left}
    decision = _act(action, buttons[name], expect, guard,
                    f"{advice.get('role')} {sorted(want)} expected {advice.get('expected')}")
    if (state.get("screen") == "battle_stage" and advice.get("role") in policy.ROLE_RANK
            and policy.ROLE_LOCK in str(rules.get("effect_text") or "")):
        decision["role"] = advice["role"]
        expect["score_before"] = dict(battle.get("target") or {})
    return decision


# ---------------------------------------------------------------- 自主練

# 自主練 prices by 心得 (runs of 12-18..12-25); 忘れる pays back a quarter (all 18 sampled refunds). A name not listed is
# looked at once when its refund decides something.
_PRICES = {
    200: "ブレないテクニック センスの芽生え",
    300: "輝くワントーン くじけない気持ち 三重奏のシンクロ 交錯するファンサービス 二重のアンサンブル 秘蔵写真 流れるようなモーション アピールテクニック",
    400: "ポジション：太陽と新星 輝きはシャイニー ポジション：ノヴァ ポジション：ステラ 思い出の数々 ミニマリスト ステップの魅せ方 ポジション：ルーナ "
         "ファーストテイク ポジション：星と月 ポジション：ソール 自慢の引き出し 好奇心旺盛 日課のトレーニング 重要な一歩目 シンメトリー 天性のセンス "
         "撮影OK！ ゆとりと調和 描くベストプラン",
    500: "センスの急成長 カーテンコールの奇跡 複雑なテクニック 猛烈なアピール アンコール ２８３の絆",
    600: "弱点の克服 ダブルアピール",
}
REFUNDS = {name: price // 4 for price, names in _PRICES.items() for name in names.split()}
REFUND_MIN, REFUND_MAX = 50, 150


def _rate(name, session: dict, options: dict, slots: int) -> dict | None:
    """The worker's 自主練 verdict for a 心得 whose name is already known; None when the catalogue lacks it."""
    from agent.core.stage283_effects import load_catalog
    from agent.core.stage283_learn import learn_advice

    seen = learn_advice(name, session, load_catalog(), slots=slots, strategy={"role_target": options.get("role_target", "auto")})
    return {key: seen.get(key) for key in ("verdict", "tier", "rank", "multiply", "gain", "name")} if seen else None


def _carry_verdicts(visit: dict, offers: list, learned: int | None, session: dict, options: dict, slots: int) -> dict:
    """Offers already looked at keep their names after 習得 / 忘れる (only the learned one leaves the row): rate them
    again for the new set instead of tapping each. One whose price does not match is looked at again."""
    old, out = visit.get("verdicts") or {}, {}
    for offer in offers:
        index = offer["index"]
        seen = old.get(str(index if learned is None or index < learned else index + 1))
        if not seen or type(seen.get("cost")) is not int or seen["cost"] != offer.get("cost"):
            continue
        rated = _rate(seen["name"], session, options, slots) if seen.get("name") else {"verdict": "unknown", "name": None}
        if rated:
            out[str(index)] = dict(rated, cost=seen["cost"])
    return out


def _known_owned(session: dict, count: int, options: dict, slots: int) -> dict:
    """Held 心得 from the run's own record, when it names every slot; {} keeps the slot-by-slot look."""
    names = session.get("insights") or []
    if len(names) != count or not all(isinstance(n, str) and n for n in names) or len(set(names)) != count:
        return {}
    out = {}
    for index, name in enumerate(names):
        rated = _rate(name, session, options, slots)
        if rated is None or rated.get("tier") not in TIER_VALUE:
            return {}
        out[str(index)] = {"name": name, "tier": rated["tier"], "rank": rated["rank"], "multiply": rated["multiply"],
                           "refund": REFUNDS.get(name), "seen": False}
    return out


def _can_matter(offer: dict, exp: int, count: int, slots: int, owned: dict) -> bool:
    """False for an offer too expensive to learn even with the best refund: it need not be looked at."""
    cost = offer.get("cost")
    if type(cost) is not int:
        return True
    if count < slots:
        return cost <= exp
    refunds = [o.get("refund") for o in owned.values()]
    return cost <= exp + (max(refunds) if len(refunds) >= count and None not in refunds else REFUND_MAX)


def plan_jishuren(state: dict, options: dict, memory: dict) -> dict:
    targets = _targets(state)
    buttons = targets.get("buttons") or {}
    offers = targets.get("offers")
    exp = targets.get("exp")
    session = state.get("session") or {}
    count, slots = session.get("insight_count"), session.get("insight_max")
    if "quit" not in buttons or offers is None or exp is None or not isinstance(count, int) or not isinstance(slots, int):
        return _wait("readings:jishuren")
    style = options["style"]
    rows = [o["box"][1] for o in offers]
    lineup = [[o["row"], o["box"][0]] for o in offers]
    visit = memory.get("visit")
    if not visit or visit.get("closed"):
        visit = {"reloads": 0, "lineup": lineup, "verdicts": {}}
    before, learned = visit.get("owned_count"), None
    if before is not None and count == before + 1:
        learned = visit.pop("learning", None)
    took_one = type(learned) is int and len(offers) == len(visit["lineup"]) - 1
    if not same_lineup(visit["lineup"], lineup):
        carried = _carry_verdicts(visit, offers, learned, session, options, slots) if took_one else {}
        visit.update(lineup=lineup, verdicts=carried, reserved_offer=None)   # reloaded: look at the new lineup again
    elif before is not None and before != count:
        # every gain depends on the current set
        visit["verdicts"] = _carry_verdicts(visit, offers, None, session, options, slots) if count == before - 1 else {}
        if count != before - 1:
            visit.pop("reserved_offer", None)
    if before != count:
        visit.update(owned_count=count, owned=_known_owned(session, count, options, slots) if count >= slots else {})
    for index in targets.get("owned_locked") or ():
        # The 心得 an event stage starts with cannot be forgotten: it has no 忘れる button to look for.
        known = session.get("insights") or []
        if index < count and (visit["owned"].get(str(index)) or {}).get("tier") != "unknown":
            old = visit["owned"].get(str(index)) or {}
            name = old.get("name") or (known[index] if len(known) > index else None)
            visit["owned"][str(index)] = {"name": name, "tier": "unknown", "rank": old.get("rank"),
                                          "multiply": old.get("multiply"), "refund": 0, "seen": True}
    memory["visit"] = visit
    guard = {"screen": "jishuren", "offers": len(offers), "exp": exp, "insights": [count, slots]}
    learn = state.get("learn")
    chosen = [o for o in offers if o.get("selected")]
    owned_selected = targets.get("owned_selected")
    if len(chosen) == 1 and owned_selected is None:
        # Two identical frames (stable) agree on the description; a name the catalogue lacks has no verdict and is
        # never learned.
        seen = learn if learn and learn.get("verdict") else {"verdict": "unknown", "name": None}
        visit["verdicts"][str(chosen[0]["index"])] = {"verdict": seen["verdict"], "tier": seen.get("tier"),
                                                      "rank": seen.get("rank"), "multiply": seen.get("multiply"), "gain": seen.get("gain"),
                                                      "name": seen.get("name"), "cost": chosen[0].get("cost"), "seen": True}
    if isinstance(owned_selected, int) and not chosen:
        # An owned 心得 the catalogue lacks is never forgotten.
        tier = learn.get("tier") if learn and learn.get("tier") in TIER_VALUE else "unknown"
        known = visit["owned"].get(str(owned_selected)) or {}
        if known.get("seen") is False and known.get("name") != (learn or {}).get("name"):
            visit["owned"] = {k: o for k, o in visit["owned"].items() if o.get("seen") is not False}   # the order differs
        visit["owned"][str(owned_selected)] = {"name": (learn or {}).get("name"), "tier": tier,
                                                "rank": (learn or {}).get("rank"),
                                                "multiply": (learn or {}).get("multiply"),
                                                "refund": targets.get("forget_refund"), "seen": True}
    quit_expect = {}
    reserved = visit.get("reserved_offer")
    if reserved and count < slots:
        # After forgetting, only the exact inspected offer at the same cost gets priority.
        index, name, cost = reserved
        if index < len(offers) and offers[index].get("cost") == cost and cost <= exp:
            if not offers[index].get("selected"):
                return _act("select_offer", _offer_target(offers[index]),
                            {"index": index, "rows": rows, "count": len(offers)}, guard, f"select {name} to learn")
            if (learn or {}).get("name") == name and _offer_tier(learn) in ("good", "ok"):
                if "learn" not in buttons:
                    return _wait("button:learn")
                visit["learning"] = index
                return _act("learn", buttons["learn"], {"count": count, "exp": exp}, guard,
                            f"learn {name} ({_offer_tier(learn)}) for {cost}")
        visit.pop("reserved_offer", None)
    for offer in offers:
        if str(offer["index"]) not in visit["verdicts"] and _can_matter(offer, exp, count, slots, visit["owned"]):
            return _act("select_offer", _offer_target(offer),
                        {"index": offer["index"], "rows": rows, "count": len(offers)}, guard,
                        f"inspect offer {offer['index']}")
    if count >= slots:
        decision = _plan_replace(targets, visit, count, exp, guard, session=session, options=options)
        if decision is not None:
            return decision
    free = slots - count
    season = session.get("season")
    ranked = []
    for index, seen in visit["verdicts"].items():
        verdict, cost = _offer_tier(seen), seen.get("cost")
        if type(cost) is not int or cost < 0 or cost > exp:
            continue
        if count < slots and verdict == "good":
            # An open slot builds the S4 engine: prioritize strategic tier first; within the same tier place
            # non-multiplier (+Tech/+Sense/merge) BEFORE pure multiply_sense so additives sit to the left of multipliers.
            defer_mul = int(bool(seen.get("multiply")) and free >= 2 and _offer_rank(seen) < 7)
            ranked.append((0, (-_offer_rank(seen), defer_mul, -(seen.get("gain") or 0)), cost, int(index)))
        elif count < slots and verdict == "ok":
            proven_gain = (seen.get("gain") or 0) >= 12.0 and free >= 2 and (exp - cost) >= 250
            if (LEARN_OK[style] and free >= LEARN_OK_FREE[style]) or proven_gain:
                ranked.append((1, (-(seen.get("gain") or 0), -_offer_rank(seen)), cost, int(index)))
    if ranked:
        index = min(ranked)[3]
        offer = offers[index]
        name, verdict = visit["verdicts"][str(index)]["name"], _offer_tier(visit["verdicts"][str(index)])
        if not offer.get("selected"):
            return _act("select_offer", _offer_target(offer), {"index": index, "rows": rows, "count": len(offers)},
                        guard, f"select {name} to learn")
        cost = offer.get("cost")
        if "learn" not in buttons or cost is None:
            return _wait("button:learn")
        if cost > exp:
            return _act("quit_jishuren", buttons["quit"], quit_expect, guard, "经验不足")
        visit["learning"] = index
        return _act("learn", buttons["learn"], {"count": count, "exp": exp}, guard, f"learn {name} ({verdict}) for {cost}")
    owned = visit.get("owned") or {}
    # Nothing left to upgrade (every slot is core-tier/unknown and at least one multiplies sense/retriggers, or all are unknown).
    settled = (count >= slots and len(owned) >= count
               and all(o["tier"] == "unknown" or _owned_rank(o) >= RANK_SETTLED for o in owned.values())
               and (any(_owned_is_mul(o) for o in owned.values())
                    or all(o["tier"] == "unknown" for o in owned.values())))
    reload_cost = targets.get("reload_cost")
    max_refund = max(((REFUND_MIN if o.get("seen") is False else 0) if o.get("refund") is None else o["refund"]
                      for o in owned.values() if o.get("tier") != "unknown"), default=0)
    if count < slots:
        min_after_reload = 300 if season == 1 else 400
        can_afford_upgrade = isinstance(reload_cost, int) and (exp - reload_cost) >= min_after_reload
        reload_cap = RELOADS[style]
    else:
        all_strong = (len(owned) >= count
                      and all(o["tier"] == "unknown" or _owned_rank(o) >= 4 for o in owned.values())
                      and any(_owned_is_mul(o) for o in owned.values()))
        target_price = 600 if all_strong else 400
        can_afford_upgrade = isinstance(reload_cost, int) and (exp - reload_cost + max_refund) >= target_price
        reload_cap = 1 if (all_strong and exp < 900) else RELOADS[style]
    if ("reload" in buttons and isinstance(reload_cost, int) and visit["reloads"] < reload_cap and not settled
            and can_afford_upgrade):
        visit["reloads"] += 1
        visit.update(verdicts={}, reserved_offer=None)   # a reload keeps the card positions: inspect the new offers again
        return _act("reload", buttons["reload"], {"exp": exp, "cost": reload_cost}, guard,
                    f"reload {visit['reloads']}/{reload_cap} for {reload_cost}")
    return _act("quit_jishuren", buttons["quit"], quit_expect, guard, "保留现有搭配" if count >= slots else "无可学心得")


def _offer_tier(seen: dict) -> str:
    """An offer's own worth: inspected while the slots were full it reads 「full」, its tier says what it is."""
    return seen.get("tier") or "unknown" if seen.get("verdict") == "full" else seen.get("verdict")


def _offer_rank(seen: dict) -> int:
    if isinstance(seen.get("rank"), int):
        return seen["rank"]
    return {"skip": 0, "ok": 1, "good": RANK_SETTLED}.get(_offer_tier(seen), 0)


def _owned_rank(item: dict) -> int:
    if item.get("tier") == "unknown":
        return 9
    if isinstance(item.get("rank"), int):
        return item["rank"]
    return {"skip": 0, "ok": 1, "good": RANK_SETTLED}.get(item.get("tier"), 9)


def _owned_is_mul(item: dict) -> bool:
    if isinstance(item.get("multiply"), bool):
        return item["multiply"]
    return item.get("tier") == "good" and not isinstance(item.get("rank"), int)


def _plan_replace(targets: dict, visit: dict, count: int, exp: int, guard: dict,
                  *, session: dict | None = None, options: dict | None = None) -> dict | None:
    """Compare each affordable replacement in slot order, falling back to tiers for incomplete evidence."""
    candidates = [(_offer_rank(seen), -seen["cost"], int(index)) for index, seen in visit["verdicts"].items()
                  if _offer_tier(seen) in ("good", "ok") and isinstance(seen.get("cost"), int)]
    if not candidates:
        return None
    owned = visit["owned"]
    for index in range(count):
        if str(index) not in owned:
            return _act("select_owned", owned_target(index), {"index": index}, guard, f"inspect owned 心得 {index}")
    from agent.core.stage283_effects import load_catalog, lookup, name_key
    from agent.core.stage283_learn import insight_rank
    from agent.core.stage283_value import MIN_UPGRADE, gains
    names = tuple(owned[str(i)].get("name") for i in range(count))
    deck = (session or {}).get("deck")
    season = (session or {}).get("season")
    role_target = (options or {}).get("role_target", "auto")
    role_session = dict(session or {}, insights=list(names)) if all(names) else session
    build_role = roles.resolve_build_role(role_session, role_target)
    eval_role = build_role or "mixed"
    catalog_lookup = None
    scored, fallback = [], []
    for rank, neg_cost, index in candidates:
        seen = visit["verdicts"][str(index)]
        if not seen.get("name") or seen["name"] in names:
            continue
        comparisons = dict(gains(names, seen["name"], full=True, deck=deck, season=season, role=eval_role)) if all(names) else {}
        for i in range(count):
            old = owned[str(i)]
            old_rank = _owned_rank(old)
            if build_role and old["tier"] != "unknown" and isinstance(old.get("name"), str):
                if catalog_lookup is None:
                    catalog_lookup = lookup(load_catalog())
                entry = catalog_lookup.get(name_key(old["name"]))
                if entry is not None:
                    old_rank = insight_rank(entry, [n for n in names if isinstance(n, str)],
                                            build_role=build_role, role_target=role_target)[0]
            refund = old.get("refund")
            if refund is None:
                # Unread: assume the best, the slot is selected (and its refund read) before 忘れる.
                refund = REFUND_MAX if old.get("seen") is False else 0
            if old["tier"] == "unknown" or -neg_cost > exp + refund:
                continue
            if old_rank >= RANK_SETTLED and rank < old_rank and comparisons.get(i, 0) < 20.0:
                continue
            if comparisons:
                if comparisons.get(i, 0) >= MIN_UPGRADE:
                    scored.append((comparisons[i], rank - old_rank, rank, neg_cost + refund, -i, index))
                # A nominally stronger tier cannot overrule a measured loss or an unscorable slot.
            elif rank > old_rank:
                fallback.append((rank - old_rank, rank, neg_cost + refund, -i, index))
    if not scored and not fallback:
        return None
    if scored:
        _, _, _, _, neg_slot, index = max(scored)
    else:
        _, _, _, neg_slot, index = max(fallback)
    worst = -neg_slot
    weak, offer = owned[str(worst)], visit["verdicts"][str(index)]
    refund = weak.get("refund") or 0
    buttons = targets.get("buttons") or {}
    if "seen" in weak and not offer.get("seen"):
        # Its name was carried over: read it once more before a held 心得 is given up for it.
        shown = next((o for o in targets.get("offers") or () if o["index"] == index), None)
        if shown is None:
            return _wait("readings:offer")
        return _act("select_offer", _offer_target(shown),
                    {"index": index, "rows": [o["box"][1] for o in targets["offers"]], "count": len(targets["offers"])},
                    guard, f"check {offer['name']}")
    if targets.get("owned_selected") != worst:
        return _act("select_owned", owned_target(worst), {"index": worst}, guard, f"select {weak['name']} to forget")
    if "forget" not in buttons:
        return _wait("button:forget")
    visit["reserved_offer"] = [index, offer["name"], offer["cost"]]
    return _act("forget", buttons["forget"], {"count": count, "exp": exp}, guard,
                f"forget {weak['name']} ({weak['tier']}, +{refund}) for {offer['name']} ({_offer_tier(offer)})")


def owned_target(index: int) -> list[int]:
    from agent.core.stage283_auto_read import owned_centre, owned_dy

    return [owned_centre(index) - 30, 215 + owned_dy(index), 60, 55]


def same_lineup(old, new, tolerance: int = 8) -> bool:
    return len(old) == len(new) and all(a[0] == b[0] and abs(a[1] - b[1]) <= tolerance for a, b in zip(old, new))


def _offer_target(offer: dict) -> list[int]:
    left, top, _, _ = offer["box"]
    return [left + 10, top + 12, 50, 45]


# ---------------------------------------------------------------- week board, 営業, popups, entry

ZONE_RESERVE_FROM_SEASON = 3


def rest_floor(options: dict, season, session: dict | None = None) -> int:
    """Mental line below which the week goes to 休憩. From S3 the stage needs ゾーン (200 mental, once per run; failing a
    stage ends the run), so the line rises to keep ≥ 210 for the stage (guides 2026-12-19).
    With ≥3 mental-recovery supports in S1–S2, rest later to run more 営業 for EXP."""
    floor = MENTAL_REST[options["style"]]
    in_late = isinstance(season, int) and season >= ZONE_RESERVE_FROM_SEASON
    if in_late:
        floor = max(floor, ZONE_RESERVE[options["style"]])
    elif ((session or {}).get("unit") or {}).get("mental_supports", 0) >= 3:
        floor = max(120, floor - 50)
    return floor


def main_attr(options: dict, session: dict, selected) -> str | None:
    """The lesson genre: the user's 主属性, or for 自动 the unit formation's highest 補正値, else the best known stage
    multiplier, else the game's current choice (both lessons of a season then serve one judge)."""
    if options["main_attr"] in ATTRS:
        return options["main_attr"]
    unit_attr = (session.get("unit") or {}).get("main_attr")
    if unit_attr in ATTRS:
        return unit_attr
    values = {k: v for k, v in (session.get("multipliers") or {}).items() if k in ATTRS}
    if values:
        return max(values, key=values.get)
    lessons = [v for _, v in sorted((session.get("lessons") or {}).items(), reverse=True) if v in ATTRS]
    if lessons:
        return max(lessons, key=lessons.count)
    return selected if selected in ATTRS else None


def plan_board(state: dict, options: dict, memory: dict | None = None) -> dict:
    memory = {} if memory is None else memory
    _clear_hand(memory)
    for key in ("order_fails", "skill_fails", "skill_looks", "skill_open", "skills_fired"):
        memory.pop(key, None)
    targets = _targets(state)
    buttons = targets.get("buttons") or {}
    session = state.get("session") or {}
    page = targets.get("page")
    season = session.get("season")
    if isinstance(season, int) and season >= 3 and not options["allow_unsampled"]:
        return _pause("no_sample:season3_4")
    guard = {"screen": "week_board", "page": page, "season": season, "week": session.get("week")}
    if page == "board_lesson":
        selected = targets.get("selected")
        attr = main_attr(options, session, selected)
        if attr is None or selected is None or f"tab_{attr}" not in buttons:
            return _wait("readings:lesson_tabs")
        if selected != attr:
            return _act("choose_attr", buttons[f"tab_{attr}"], {"page": page, "selected": attr}, guard, f"lesson {attr}")
        if "start" not in buttons:
            return _wait("button:start")
        return _act("start_lesson", buttons["start"], {}, guard, f"start {attr} lesson")
    if page == "board_plan":
        mental = targets.get("mental")
        if mental is None or targets.get("selected") is None or "plan_eigyo" not in buttons:
            return _wait("readings:plan")
        if mental - EIGYO_MIN_COST < rest_floor(options, season, session):
            # Not even the cheapest 営業 keeps mental on the line: 休憩 (live 2026-12-19, S2 W3 mental 190/500).
            if "plan_rest" not in buttons:
                return _wait("readings:plan_rest")
            if targets["selected"] != "rest":
                return _act("choose_plan", buttons["plan_rest"], {"page": page, "selected": "rest"}, guard,
                            f"休憩 (mental {mental})")
            return _act("start_plan", buttons["start"], {"plan": "rest"}, guard, "start 休憩") if "start" in buttons \
                else _wait("button:start")
        exp = targets.get("exp")
        held_insights = session.get("insights") or ()
        fam = active_family(held_insights)
        build_role = roles.resolve_build_role(session, options.get("role_target", "auto"))
        plan_tag = fam or build_role
        count = session.get("insight_count") or 0
        has_thin_synergy = any(n in held_insights for n in ("溢れる星と月", "眩い新星と太陽", "過去からのエール"))
        can_craft = (fam in ("SL", "ON") and count >= 4) or (build_role in ("full_house", "straight") and count >= 3)
        del_exp = 400 if (has_thin_synergy or build_role == "full_house") else 600
        add_exp = 500 if build_role == "full_house" else 600
        want_delete = (can_craft and isinstance(exp, int) and "plan_delete" in buttons
                       and isinstance(season, int) and memory.get("card_delete_season") != season
                       and (((has_thin_synergy or build_role in ("full_house", "straight")) and season in (2, 3) and exp >= del_exp)
                            or (season == 3 and memory.get("card_add_season") == season and exp >= 600)))
        if want_delete:
            if targets["selected"] != "delete":
                return _act("choose_plan", buttons["plan_delete"], {"page": page, "selected": "delete"}, guard,
                            f"フォトカード削除 ({plan_tag}, exp {exp})")
            if "start" not in buttons:
                return _wait("button:start")
            memory["card_delete_season"] = season
            return _act("start_plan", buttons["start"], {"plan": "delete"}, guard, "start フォトカード削除")
        want_add = (can_craft and isinstance(exp, int) and "plan_add" in buttons
                    and isinstance(season, int) and memory.get("card_add_season") != season
                    and ((season in (2, 3) and exp >= add_exp) or (season == 1 and exp >= 1000)
                         # the only free week before the last stage: rather two more cards than another 営業 (sim 2026-12-31)
                         or (season == 4 and session.get("week") == 1 and count >= 4 and exp >= 600)))
        if want_add:
            if targets["selected"] != "add":
                return _act("choose_plan", buttons["plan_add"], {"page": page, "selected": "add"}, guard,
                            f"フォトカード追加 ({plan_tag}, exp {exp})")
            if "start" not in buttons:
                return _wait("button:start")
            memory["card_add_season"] = season
            return _act("start_plan", buttons["start"], {"plan": "add"}, guard, "start フォトカード追加")
        if targets["selected"] != "eigyo":
            return _act("choose_plan", buttons["plan_eigyo"], {"page": page, "selected": "eigyo"}, guard,
                        f"営業 (mental {mental})")
        if "start" not in buttons:
            return _wait("button:start")
        return _act("start_plan", buttons["start"], {}, guard, "start 営業")
    if page == "board_jishuren":
        if "enter" not in buttons:
            return _wait("button:enter")
        return _act("enter_jishuren", buttons["enter"], {}, guard, "enter 自主練")
    if page == "board_stage":
        if "start" not in buttons:
            return _wait("button:start")
        if options.get("pause_at_stage"):
            return _pause("sample:stage_board")
        effect = _stage_effect(state)
        if not effect and memory.get("effect_waits", 0) < EFFECT_WAITS:
            # The effect decides a reroll; one missed read (live 12-20: started blind into 「合計ランクが30以下」) waits
            # a few frames, then the stage starts anyway.
            memory["effect_waits"] = memory.get("effect_waits", 0) + 1
            return _wait("readings:stage_effect")
        memory["effect_waits"] = 0
        exp, cost = targets.get("exp"), targets.get("reroll_cost")
        stage = _stage_id(state)
        rerolls = memory.get("rerolls", 0) if memory.get("reroll_stage") == stage else 0
        min_keep = EXP_KEEP_AFTER_REROLL_S1 if (len(stage) == 2 and stage[0] == 1) else 0
        valid_cost = type(cost) is int and 50 <= cost <= 3000 and cost % 50 == 0
        risk = _stage_risk(effect, session, targets.get("mental"), options.get("role_target"))
        reason = f"风险 {risk.level} · {risk.reason}"
        if ("reroll" in buttons and valid_cost and type(exp) is int and exp - cost >= min_keep
                and _should_reroll(risk.level, stage[0] if stage else season, exp, cost)):
            if not (len(stage) == 2 and all(type(v) is int for v in stage) and 1 <= stage[0] <= 4 and 1 <= stage[1] <= 9):
                return _wait("readings:stage_id")
            memory["reroll_stage"], memory["rerolls"] = list(stage), rerolls + 1
            return _act("reroll_effect", buttons["reroll"], {"exp": exp, "cost": cost, "effect": effect, "stage": stage}, guard,
                        f"刷新舞台效果 −{cost} 经验 · {reason} · {effect[:24]}")
        if risk.impossible:
            return _pause("stage:score_impossible")
        return _act("start_stage", buttons["start"], {}, guard, f"开始舞台 · {reason} · {effect[:24]}")
    return _wait("readings:board")


# Risk is shared with route selection. Only a proven scoring contradiction stops entry.
EFFECT_WAITS = 6


class StageRisk(NamedTuple):
    level: int
    reason: str
    impossible: bool = False


def _stage_risk(effect, session, mental, build_role):
    from agent.core.stage283_read import stage_rules_from_text

    text = stage_effects.normal(effect)
    if not text:
        return StageRisk(0, "未读到舞台效果")
    current = session or {}
    held = [n for n in current.get("insights") or () if isinstance(n, str) and n.strip()]
    count = current.get("insight_count")
    # As in the scorer, a dropped count with no known forgotten slot invalidates the old list.
    if type(count) is int and len(held) > count:
        held = []
    table = effects.lookup(effects.load_catalog()) if held else {}
    items = [table.get(effects.name_key(n)) for n in held]
    names = [item["name_ja"] for item in items if item]
    mods = [mod for item in items if item for mod in item["effects"]]
    unknown = (len(names) < len(current.get("insights") or ()) or (type(count) is int and count > len(held)))
    if build_role in (None, "auto") and current:
        build_role = roles.resolve_build_role(dict(current, insights=names), "auto")
    parsed = stage_effects.parse(text, current.get("unit"))
    sizes = stage_rules_from_text(text)
    exact, maximum = sizes["confirm_exact"], sizes["confirm_max"]
    cap = min((m["value"] for m in mods if m["op"] == "cap_submitted_cards"), default=5)
    size = next((m["value"] for m in mods if m["op"] == "set_role_size"), 5)
    if exact and exact > cap:
        return StageRisk(4, f"需出 {exact} 张才得分，心得最多出 {cap} 张", True)
    if parsed.kind == "forced" or "同ランク" in text:
        return StageRisk(4, "强制选牌可能超过张数上限" if cap < 5 else "强制选牌或同点联动")
    if parsed.kind == "rank_sum" or "30以下" in text:
        return StageRisk(4, "点数合计限制")
    if parsed.kind == "role_lock" or "1種類の役" in text:
        return StageRisk(4, "整场只能靠一种牌型得分")
    if parsed.kind == "average" or "平均値" in text:
        return StageRisk(4, "三属性平均计分")
    if maximum is not None or "確定できる枚数" in text:
        limit = maximum or 4
        if cap <= limit:
            return StageRisk(0, "心得已有更严的出牌上限")
        if limit >= size and build_role != "full_house" and "シナジー共鳴" not in names:
            return StageRisk(1, "仍能凑齐同花或顺子")
        return StageRisk(4, f"最多出 {limit} 张，难以组成目标牌型")
    if exact or "5枚のフォトカードを確定" in text:
        if "クイックアピール" in names and (exact or 5) > 3:
            return StageRisk(3, "规定张数使クイックアピール失效")
        return StageRisk(1, "可以满足规定张数")

    def delta(op):
        return sum(m["value"] for m in mods if m["op"] == op)

    exchanges = delta("change_exchange_limit")
    hand = delta("change_initial_hand_size")
    confirms = delta("change_confirm_limit")
    if "裏向き" in text:
        if parsed.hidden_draw == "refill":
            if exchanges < 0:
                return StageRisk(4, "补牌背面朝上，心得又减少换牌机会")
            return StageRisk(2, "仅补牌翻面，仍可换明牌")
        return StageRisk(4, "初始手牌或抽牌翻面")
    if "変更回数が0" in text:
        if "背水の陣" in names:
            if exchanges > 0 or "好奇心旺盛" in names:
                return StageRisk(3, "背水生效，但额外换牌或好奇心旺盛受限")
            return StageRisk(0, "零换牌触发背水の陣")
        return StageRisk(4, "无法换牌")
    if parsed.distinct == "rank":
        if build_role == "full_house":
            return StageRisk(4, "不同点数妨碍葫芦")
        pair_roles = {"pair", "two_pair", "three_kind", "four_kind", "full_house"}
        if any(pair_roles.intersection(m.get("when", {}).get("role_contains_any", ())) for m in mods):
            return StageRisk(3, "不同点数妨碍同点牌型心得")
        return StageRisk(0, "不依赖同点牌型")
    if parsed.distinct == "position":
        return (StageRisk(0, "不依赖同花") if build_role in ("full_house", "straight")
                else StageRisk(3, "不同位置妨碍同花"))
    if parsed.debuff_class:
        if any(m.get("per", {}).get("rank_class") == parsed.debuff_class and
               m["per"].get("unit") == "scoring_card" for m in mods):
            return StageRisk(3, "减益命中计分牌心得")
        return StageRisk(2 if build_role == "straight" else 0, "部分点数牌减益")
    if "デバフ" in text or parsed.kind == "decline":
        if any(t in text for t in family_tokens(names, current.get("unit"))):
            return StageRisk(3, "减益命中主力位置")
        return StageRisk(0, "未命中主力位置")
    if "メンタルダメージ" in text:
        return StageRisk(0 if type(mental) is int and mental >= 340 else 3, "每回合损失精神")
    if "確定回数" in text:
        return StageRisk(2 if confirms > 0 else 3, "确认次数减少")
    if "初期手札数" in text or parsed.kind == "unselectable":
        if hand < 0 or exchanges < 0:
            return StageRisk(3, "手牌受限，心得又减少手牌或换牌")
        return StageRisk(1 if hand > 0 and "初期手札数" in text else 2, "可选牌减少")
    if parsed.used_hand:
        if any((m.get("per", {}).get("unit") == "retained_card" and m["op"] != "gain_experience")
               or "all_retained_cards_match_positions" in m.get("when", {}) for m in mods):
            return StageRisk(3, "随机移除手牌，影响留牌心得")
        return StageRisk(1, "随机移除手牌")
    if parsed.draw_per_turn or "3枚になる" in text:
        if parsed.draw_per_turn and cap <= parsed.draw_per_turn:
            return StageRisk(1, "补牌数量足够覆盖出牌上限")
        return StageRisk(3, "每回合补牌受限")
    if parsed.shuffled or "シャッフル" in text or "裏返して" in text:
        if session is not None and not unknown and len(names) <= 1:
            return StageRisk(0, "无需调整心得顺序")
        return StageRisk(3, "心得顺序被打乱")
    if "無効になる" in text:
        if not unknown and session is not None and not names:
            return StageRisk(0, "没有可失效的心得")
        return StageRisk(2, "心得失效但目标分降低")
    return StageRisk(0, "未发现关键冲突")


def stage_effect_risk(effect: str, season: int | None = None, session: dict | None = None,
                      mental: int | None = None, *, build_role: str | None = None) -> int:
    return _stage_risk(effect, session, mental, build_role).level


def _should_reroll(level, season, exp, cost):
    if level != 2:
        return level >= 3
    if type(exp) is not int or type(cost) is not int:
        return True  # advisory callers only; plan_board requires a verified balance and price
    # Keep a way out if a moderate effect is replaced by a much worse one (+50 per redraw).
    reserve = cost + 50 + (EXP_KEEP_AFTER_REROLL_S1 if season == 1 else 0)
    return exp - cost >= max(reserve, 0 if season == 4 else 300)


def effect_is_bad(effect: str, session: dict | None = None, *, season: int | None = None,
                  mental: int | None = None, exp: int | None = None, cost: int | None = None,
                  build_role: str | None = None) -> bool:
    return _should_reroll(_stage_risk(effect, session, mental, build_role).level, season, exp, cost)


def plan_eigyo(state: dict, options: dict) -> dict:
    targets = _targets(state)
    buttons = targets.get("buttons") or {}
    cards = targets.get("eigyo") or []
    mental = targets.get("mental")
    if (len(cards) != 3 or mental is None or targets.get("selected") is None
            or any(c.get("cost") is None or c.get("exp") is None for c in cards)):
        return _wait("readings:eigyo")
    session = state.get("session") or {}
    floor = rest_floor(options, session.get("season"), session)
    usable = [c for c in cards if mental - c["cost"] >= floor]
    if not usable:
        return _pause("eigyo:no_option_above_rest_line")
    best = max(usable, key=lambda c: (c["exp"], -c["cost"]))
    guard = {"page": "eigyo_select", "mental": mental, "costs": [c["cost"] for c in cards]}
    if targets["selected"] != best["index"]:
        return _act("choose_eigyo", best["box"], {"page": "eigyo_select", "selected": best["index"]}, guard,
                    f"{best.get('name')} −{best['cost']} mental +{best['exp']} exp")
    if "go" not in buttons:
        return _wait("button:go")
    return _act("start_eigyo", buttons["go"], {}, guard, f"営業へ ({best.get('name')})")


def plan_popup(state: dict, options: dict, memory: dict) -> dict | None:
    """Recognised dialogs only; None means not recognised (the caller waits, then pauses)."""
    targets = _targets(state)
    buttons = targets.get("buttons") or {}
    title, body = targets.get("title"), targets.get("body") or ""
    last = (memory.get("last_done") or {}).get("action")
    guard = {"screen": "popup", "title": title, "after": last}
    if title == "心得詳細" and "close" in buttons:
        if last == "drag_insight":
            memory["order_fails"] = memory.get("order_fails", 0) + 1
        return _act("close_popup", buttons["close"], {"title": title}, guard, "close 心得詳細")
    if title == SUPPORT_TITLE and "close" in buttons:
        want, seen = memory.get("skill_open") or {}, targets.get("support") or {}
        if want.get("action") == "fire" and not want.get("sent"):
            want["sent"] = True
            if "fire" in buttons and seen.get("slot") == want["slot"] and (seen.get("skill") or {}).get("tag") == want["tag"]:
                return _act("fire_skill", buttons["fire"], {"slot": want["slot"]}, guard,
                            f"S{want['slot']} {want['tag']} {want['amount']}")
            memory["skill_fails"] = memory.get("skill_fails", 0) + 1
        return _act("close_popup", buttons["close"], {"title": title}, guard, f"close {title}")
    if title == "習得" and "close" in buttons and "習得しました" in body:
        return _act("close_popup", buttons["close"], {"title": title}, guard, "close 習得")
    if title == "忘れる" and "close" in buttons and "忘れ" in body:
        return _act("close_popup", buttons["close"], {"title": title}, guard, "close 忘れる")
    if title == "自主練" and "ok" in buttons and last == "quit_jishuren" and "終了" in body:
        if memory.get("visit"):
            memory["visit"]["closed"] = True
        return _act("confirm_quit", buttons["ok"], {}, guard, "end 自主練")
    if title == "休憩確認" and "ok" in buttons and "休ませ" in body:   # also when taken over on this dialog
        return _act("confirm_rest", buttons["ok"], {}, guard, "休憩 OK")
    if title == "フォトカード追加確認" and "ok" in buttons and "追加" in body:
        return _act("confirm_card_plan", buttons["ok"], {"title": title}, guard, "フォトカード追加確認 OK")
    if title == "フォトカード削除確認" and "ok" in buttons and "削除" in body:
        return _act("confirm_card_plan", buttons["ok"], {"title": title}, guard, "フォトカード削除確認 OK")
    if title == "プロデュース再開" and "resume" in buttons:
        return _act("resume_produce", buttons["resume"], {}, guard, "再開 (take over the run in progress)")
    if title == "追加営業":
        # 追加営業 costs only in-run メンタル for extra 経験 (take it); low mental is handled at the board.
        if "go" in buttons:
            return _act("extra_eigyo", buttons["go"], {}, guard, "追加営業へ")
        if "skip" in buttons:
            return _act("close_popup", buttons["skip"], {"title": title}, guard, "見送る 追加営業")
    if title is None and "close" in buttons and (targets.get("work_report") or last in (
            "start_eigyo", "extra_eigyo", "start_plan", "confirm_rest", "confirm_card_pick")):
        return _act("close_popup", buttons["close"], {"title": title}, guard, "close 営業 result")
    if targets.get("tip") and "close" in buttons:   # a one-time tip; it shows nothing to decide
        return _act("close_popup", buttons["close"], {"title": title}, guard, f"close tip {title}")
    if title == "エラー" and "reload" in buttons:
        reloads = memory.get("error_reloads", 0)
        if reloads >= MAX_ERROR_RELOADS:
            return _pause("error_reload:limit")
        memory["error_reloads"] = reloads + 1
        return _act("error_reload", buttons["reload"], {"title": title}, guard,
                    f"エラー 再読み込み ({reloads + 1}/{MAX_ERROR_RELOADS})")
    if title == "使用確認":
        return plan_stamina(state, options, memory, guard)
    return None


MAX_ERROR_RELOADS = 3


def plan_stamina(state: dict, options: dict, memory: dict, guard: dict) -> dict:
    """The only consumption: natural stamina for a new run (exception)."""
    targets = _targets(state)
    stamina = targets.get("stamina") or {}
    before, after = stamina.get("before"), stamina.get("after")
    body = targets.get("body") or ""
    if (memory.get("last_done") or {}).get("action") != "decide_route":
        return _pause("stamina:unexpected_dialog")
    if not options["new_run"] or memory["runs_started"] >= options["runs"]:
        return _pause("done:runs")
    if "スタミナ" not in body or "プロデュース" not in body:
        return _pause("stamina:dialog_text")
    if not (isinstance(before, int) and isinstance(after, int) and before - after == options["stamina_cost"] and after >= 0):
        return _pause("stamina:amount")
    if "start" not in (targets.get("buttons") or {}):
        return _wait("button:start")
    memory["runs_started"] += 1
    guard = dict(guard, stamina=[before, after])
    return _act("start_produce", targets["buttons"]["start"], {}, guard, f"スタミナ {before}→{after}")


# ---------------------------------------------------------------- card_pick (フォトカード追加 / 削除)

_SINGLE_POS_INSIGHT = {"ステラ": "S", "ルーナ": "L", "ソール": "O", "ノヴァ": "N"}
_ADD_BONUS_SCORE = {"retrigger": 50, "sense": 40, "mul": 35, "special": 35, "technique": 20}


def _family_positions(session: dict) -> tuple[str, ...]:
    insights = session.get("insights") or ()
    fam = active_family(insights)
    if fam == "SL":
        return ("S", "L")
    if fam == "ON":
        return ("O", "N")
    return ()


def _rank_synergy(rank, session):
    """Relative pick priority only. Match exact rank bonuses, retriggers and valuable retained cards."""
    from agent.core.stage283_effects import rule_options
    from agent.core.stage283_score import RANKS
    if type(rank) is not int or not 1 <= rank <= len(RANKS):
        return 0
    rules, _ = rule_options([n for n in session.get("insights") or () if n], strict=False)
    value = 0
    for effect in rules["card_effects"]:
        if effect.first:
            continue
        if effect.ranks and rank not in effect.ranks:
            continue
        if effect.rank_class == "number" and not 2 <= rank <= 10:
            continue
        if effect.rank_class == "alphabet" and 2 <= rank <= 10 and not rules.get("all_alphabet"):
            continue
        if effect.ranks or effect.rank_class:
            value += 30 if effect.op == "add_retriggers" else 15
    if any(rank in e.per_retained_ranks for e in rules["turn_effects"]):
        value += 30
    return value


def card_pick_score(card: dict, session: dict, mode: str, *, build_role: str | None = None) -> int:
    pos, rank, bonus = card.get("position"), card.get("rank"), card.get("bonus")
    fam_pos = _family_positions(session)
    if build_role is None:
        build_role = roles.resolve_build_role(session, "auto")
    season = session.get("season")
    held = [str(n) for n in (session.get("insights") or ()) if isinstance(n, str)]
    held_text = " ".join(held)
    has_bonus_syn = "ボーナスシナジー" in held
    has_thin_mul = any(n in held for n in ("溢れる星と月", "眩い新星と太陽"))
    has_afterglow = "残光" in held
    has_retry = "もっとリトライ！" in held
    has_full_pos = "フルポジション" in held
    is_num = isinstance(rank, int) and 2 <= rank <= 10
    fh_ranks = roles.target_ranks(session) if build_role == "full_house" else ()
    if mode == "add":
        score = 0
        if build_role == "full_house":
            if rank in fh_ranks:
                score += 60 - fh_ranks.index(rank) * 8
            elif is_num:
                score += 18 + rank
            else:
                score += 20 if has_retry else -25
            if has_full_pos and pos in ("S", "L", "O", "N"):
                added_pos = {c.get("position") for c in ((session.get("deck") or {}).get("added") or ()) if isinstance(c, dict)}
                if pos not in added_pos:
                    score += 15
        elif build_role == "straight":
            if is_num:
                score += 30 + (18 if 4 <= rank <= 10 else 6)
                if has_afterglow and 4 <= rank <= 8:
                    score += 16
            else:
                score += 20 if has_retry else -15
        else:
            if fam_pos:
                score += (50 + (20 if has_thin_mul else 0)) if pos in fam_pos else -20
            else:
                if pos and any(pos == p for kw, p in _SINGLE_POS_INSIGHT.items() if kw in held_text):
                    score += 35
            if is_num:
                score += 25 + rank
                if has_afterglow and 4 <= rank <= 8:
                    score += 20
            else:
                score += 25 if (has_retry and (not fam_pos or pos in fam_pos)) else -20
        if bonus in _ADD_BONUS_SCORE:
            score += _ADD_BONUS_SCORE[bonus]
        elif bonus == "exp":
            score += 4 if isinstance(season, int) and season >= 3 else 18
        if has_bonus_syn and bonus is not None:
            score += 35
        return score + _rank_synergy(rank, session)
    # delete mode: higher score = better candidate to remove
    if bonus is not None or _rank_synergy(rank, session) > 0:
        return -60
    if has_afterglow and isinstance(rank, int) and 4 <= rank <= 8:
        return -40
    score = 0
    if build_role == "full_house":
        if not is_num and not has_retry:
            return 60
        if rank in fh_ranks:
            return -50
        return 25 if is_num else 40
    if build_role == "straight":
        if not is_num and not has_retry:
            return 40
        if isinstance(rank, int) and 4 <= rank <= 10:
            return -30
        return 10
    if fam_pos:
        if pos not in fam_pos:
            score += 50 + (30 if has_thin_mul else 0)
            if isinstance(rank, int) and 2 <= rank <= 5:
                score += 15
        elif is_num:
            score -= 40
    if not is_num and not has_retry:
        score += 30
    return score


def plan_card_pick(state: dict, options: dict, memory: dict) -> dict:
    del memory
    targets = _targets(state)
    buttons = targets.get("buttons") or {}
    cards = targets.get("cards") or []
    mode, max_select = targets.get("mode"), targets.get("max_select")
    if (len(cards) != 10 or mode not in ("add", "delete") or not isinstance(max_select, int) or max_select < 1
            or any(c.get("position") is None or c.get("rank") is None or not in_canvas(c.get("box")) for c in cards)):
        return _wait("readings:card_pick")
    session = state.get("session") or {}
    build_role = roles.resolve_build_role(session, (options or {}).get("role_target", "auto"))
    scored = sorted(((card_pick_score(c, session, mode, build_role=build_role), -c["index"], c["index"]) for c in cards),
                    reverse=True)
    if mode == "add":
        if build_role == "full_house" and max_select == 2:
            from itertools import combinations
            score_map = {idx: sc for sc, _, idx in scored}
            best_pair = max(
                combinations(range(len(cards)), 2),
                key=lambda pair: (
                    score_map[pair[0]] + score_map[pair[1]]
                    + (35 if cards[pair[0]]["rank"] == cards[pair[1]]["rank"] and 2 <= cards[pair[0]]["rank"] <= 10 else 0),
                    -(pair[0] + pair[1]),
                ),
            )
            want = set(best_pair)
        else:
            want = {idx for _, _, idx in scored[:max_select]}
    else:
        positive = [idx for sc, _, idx in scored if sc > 0]
        if positive:
            want = set(positive[:max_select])
        elif "cancel" in buttons:
            return _act("cancel_card_pick", buttons["cancel"], {}, {"screen": "card_pick", "mode": mode},
                        "delete cancel (all cards kept)")
        else:
            want = {scored[0][2]}
    selected = {c["index"] for c in cards if c.get("selected")}
    guard = {"screen": "card_pick", "mode": mode, "max_select": max_select}
    unselect = sorted(selected - want)
    if unselect:
        idx = unselect[0]
        return _act("pick_card", cards[idx]["box"], {"index": idx, "selected": False}, guard,
                    f"unselect card {idx} ({cards[idx]['position']}{cards[idx]['rank']})")
    pick = sorted(want - selected)
    if pick:
        idx = pick[0]
        return _act("pick_card", cards[idx]["box"], {"index": idx, "selected": True}, guard,
                    f"{mode} card {idx} ({cards[idx]['position']}{cards[idx]['rank']}"
                    f"{'+' + cards[idx]['bonus'] if cards[idx].get('bonus') else ''})")
    if "confirm" not in buttons:
        return _wait("button:card_pick_confirm")
    picked = [{"position": cards[i]["position"], "rank": cards[i]["rank"], "bonus": cards[i].get("bonus")}
              for i in sorted(want)]
    return _act("confirm_card_pick", buttons["confirm"], {"mode": mode, "cards": picked}, guard,
                f"confirm {mode} {sorted(want)}")


def buttons_of(state: dict) -> dict:
    return _targets(state).get("buttons") or {}


def _look_at_routes(targets: dict, memory: dict, guard: dict) -> dict | None:
    """Outline every shown (not ランダム) effect once and keep its 効果詳細 sentence; None when all are known. A sentence that
    is not a known effect counts like a random one."""
    from agent.core.stage283_route import known

    route = memory.setdefault("route", {"cells": {}})
    route.setdefault("default", targets["selected"])
    cells = route["cells"]
    shown = [(f"{c['col']},{c['row']}", c) for c in targets.get("route_cells") or () if not c.get("random")]
    for key, cell in shown:
        if cell.get("selected") and key not in cells:
            cells[key] = known(targets.get("route_detail"))
    for key, cell in shown:
        if key not in cells and route.get("taps", 0) < 16:
            route["taps"] = route.get("taps", 0) + 1
            return _act("route_cell", cell["box"], {"cell": [cell["col"], cell["row"]]}, guard,
                        f"SELECT {cell['col'] + 1} シーズン{cell['row'] + 1}")
    return None


def _turn_stage_page(targets: dict, options: dict, memory: dict, guard: dict) -> dict | None:
    """ステージ選択 keeps the stage shown last, and a limited event stage has its own page: turn to the wanted one. None when the
    shown stage is the one to take (also when the wanted event stage is on no page: then the ordinary stage)."""
    stage = targets.get("stage") or {}
    page, kind, buttons = stage.get("page"), stage.get("kind"), targets.get("buttons") or {}
    if not page and (kind == "event" or options.get("stage_event")) and kind != ("event" if options.get("stage_event") else "normal"):
        memory["stage_unread"] = memory.get("stage_unread", 0) + 1
        if kind == "event" or memory["stage_unread"] <= 5:
            return _wait("readings:stage_page")     # a missed counter must not start the other stage
    if not page or page[1] == 1:
        return None                 # one stage only
    if kind is None:
        return _wait("readings:stage")
    seen = memory.setdefault("stage_pages", {})
    seen[str(page[0])] = kind
    event = options.get("stage_event") and (len(seen) < page[1] or "event" in seen.values())
    want = "event" if event else "normal"
    if kind == want:
        memory.pop("stage_pages", None)
        return None
    goal = next((int(n) for n, k in seen.items() if k == want), None)
    if goal is None:
        goal = next((n for n in range(page[1], 0, -1) if str(n) not in seen), None)
    if goal is None:
        return _wait("readings:stage")
    step, name = (1, "stage_page_next") if goal > page[0] else (-1, "stage_page_prev")
    if name not in buttons:
        return _wait("button:" + name)
    return _act("stage_page", buttons[name], {"shown": page[0] + step}, guard, f"{page[0] + step} / {page[1]}")


def plan_entry(state: dict, options: dict, memory: dict) -> dict:
    targets = _targets(state)
    buttons = targets.get("buttons") or {}
    page = targets.get("page")
    guard = {"screen": state.get("screen"), "page": page}
    if page == "produce_top":
        if not options["new_run"] or memory["runs_started"] >= options["runs"]:
            return _pause("done:runs")
        if "produce" not in buttons:
            return _wait("button:produce")
        return _act("entry_produce", buttons["produce"], {}, guard, "プロデュース")
    if page == "stage_select":
        turn = _turn_stage_page(targets, options, memory, guard)
        if turn is not None:
            return turn
        if "next" not in buttons:
            return _wait("button:next")
        return _act("entry_next", buttons["next"], {}, guard, "次へ")
    if page == "unit_select":
        slot = options["unit_slot"]
        if targets.get("selected") is None or f"unit_{slot}" not in buttons:
            return _wait("readings:unit_tabs")
        if targets["selected"] != slot:
            return _act("choose_unit", buttons[f"unit_{slot}"], {"page": page, "selected": slot}, guard, f"ユニット{slot}")
        if "decide" not in buttons:
            return _wait("button:decide")
        memory.pop("route", None)
        return _act("decide_unit", buttons["decide"], {}, guard, f"決定 ユニット{slot}")
    if page == "stage_route":
        if targets.get("selected") is None or "decide" not in buttons:
            return _wait("readings:stage_route")
        want_route = options.get("stage_route", 0)
        note = ""
        if want_route == ROUTE_LEAST_RISK:
            look = _look_at_routes(targets, memory, guard)
            if look is not None:
                return look
            from agent.core import stage283_route
            route = memory["route"]
            pick, risks = stage283_route.choose(route["cells"], route["default"], (state.get("session") or {}).get("unit"),
                                                options.get("role_target", "auto"))
            want_route, note = pick + 1, f" risk {risks}"
        if want_route in (1, 2, 3) and targets["selected"] != want_route - 1:
            if f"route_{want_route}" not in buttons:
                return _wait("readings:route_tabs")
            return _act("choose_route", buttons[f"route_{want_route}"], {"page": page, "selected": want_route - 1}, guard,
                        f"SELECT {want_route}{note}")
        return _act("decide_route", buttons["decide"], {}, guard, f"SELECT {targets['selected'] + 1}{note}")
    return _wait("readings:entry")


# ---------------------------------------------------------------- the step

def plan(state: dict, session: dict | None = None, strategy: dict | None = None, options: dict | None = None,
         memory: dict | None = None) -> dict:
    memory = copy.deepcopy(memory) if memory else new_memory()
    memory["frame"] += 1
    state = state or {}
    if session is not None and not state.get("session"):
        state = dict(state, session=session)
    options = options_of(options)
    if strategy:
        valid = policy.strategy_of(strategy)
        options.update(goal=valid["goal"], style=valid["style"], role_target=valid["role_target"])
    sig = signature(state)
    memory["stable"] = memory["stable"] + 1 if sig == memory["last_sig"] else 1
    memory["last_sig"] = sig
    decision = _step(state, options, memory)
    now = _now(state, memory)
    if decision["kind"] == "act":
        if not all(in_canvas(box) for box in decision["targets"]):
            decision = _pause("target_outside_canvas:" + decision["action"])
        else:
            memory["pending"] = {"action": decision["action"], "expect": decision["expect"], "t0": now}
            if decision.get("role"):
                memory["pending"]["role"] = decision["role"]
            if decision["action"] in RETAP:
                memory["pending"].update(view=_view(state), target=list(decision["targets"][0]),
                                         retaps=decision.get("retaps", 0))
            memory["acts"] += 1
            memory["idle_since"] = None
    if decision["kind"] == "wait":
        memory["idle_since"] = memory["idle_since"] if memory["idle_since"] is not None else now
        if now - memory["idle_since"] > options["idle_pause_s"] and not memory["pending"]:
            decision = _pause("stuck:" + decision["reason"])
    if decision["kind"] == "pause":
        memory["paused"] = memory["paused"] or decision["reason"]
    decision["memory"] = memory
    return decision


def _observe_role(state: dict, memory: dict) -> bool:
    """Follow one confirmed play through a tip or a delayed score. True asks for advice with the new history."""
    screen = state.get("screen")
    if screen in ("week_board", "battle_lesson", "result") or _targets(state).get("page") in ("run_end", "run_overall"):
        for key in ("role_check", "stage_roles", "stage_zero_roles"):
            memory.pop(key, None)
        return False
    check = memory.get("role_check")
    if not check or screen != "battle_stage" or state.get("error") or _targets(state).get("loading"):
        return False
    battle = state.get("battle") or {}
    turn = battle.get("turn")
    if type(turn) is int and turn > check["turn"] + 1:
        memory.pop("role_check")
        return False
    if turn != check["turn"] + 1 or battle.get("confirm_left") != check["confirm_left"] - 1:
        return False
    delta = policy.score_delta(check["score_before"], battle.get("target") or {})
    if delta:
        memory["stage_roles"] = [check["role"]]
        memory.pop("stage_zero_roles", None)
        memory.pop("role_check")
        return True
    if delta == 0 and check["turn"] > 1:
        # TURN can advance before the digits update. Do not infer a lock from a zero or a missing score.
        if check.get("unchanged") and memory["stable"] >= 2:
            tried = memory.setdefault("stage_zero_roles", [])
            if check["role"] not in tried:
                tried.append(check["role"])
                return True
        check["unchanged"] = True
    return False


def give_up(pending: dict, memory: dict) -> None:
    """One SKIPPABLE action that had no effect: a route cell counts as unread, a drag or a skill tap as failed."""
    if pending["action"] == "route_cell":
        memory.setdefault("route", {"cells": {}})["cells"][",".join(map(str, pending["expect"]["cell"]))] = None
    else:
        key = "order_fails" if pending["action"] == "drag_insight" else "skill_fails"
        memory[key] = memory.get(key, 0) + 1


def _tap_missed(pending: dict, state: dict, memory: dict) -> bool | None:
    """A card tap whose card did not move (it hit the neighbour, or nothing) while the hand is read in the same turn. True:
    plan again from the cards raised now, which costs nothing. False: too often this turn. None: the hand is not readable."""
    expect, battle = pending["expect"], state.get("battle") or {}
    if (state.get("screen") != expect["screen"] or state.get("error") or _targets(state).get("loading")
            or battle.get("turn") != expect["turn"] or battle.get("confirm_left") != expect["confirm_left"]
            or len(battle.get("hand") or ()) != expect["count"]):
        return None
    turn = policy.hand_key(expect["screen"], battle, state.get("session") or {})
    if expect.get("hand_key", turn) != turn:
        return None
    seen = memory.get("tap_misses") or {}
    count = seen["count"] + 1 if seen.get("turn") == turn else 1
    memory["tap_misses"] = {"turn": turn, "count": count}
    hand = battle.get("hand") or ()
    idx = expect.get("index")
    if expect.get("selected") is True and type(idx) is int and 0 <= idx < len(hand) and not hand[idx].get("selected"):
        rm = memory.get("raise_misses") or {}
        counts = dict(rm["counts"]) if rm.get("turn") == turn else {}
        counts[str(idx)] = counts.get(str(idx), 0) + 1
        memory["raise_misses"] = {"turn": turn, "counts": counts}
        if counts[str(idx)] >= 2:
            blocked = list(memory.get("blocked_cards") or ()) if memory.get("blocked_turn") == turn else []
            if idx not in blocked:
                blocked.append(idx)
                memory["blocked_turn"] = turn
                memory["blocked_cards"] = blocked
    return count <= MAX_TAP_MISSES


def _view(state: dict) -> list:
    targets = _targets(state)
    return [state.get("screen"), targets.get("page"), targets.get("title")]


def _may_retap(pending: dict, state: dict, memory: dict, now: float) -> bool:
    return (pending["action"] in RETAP and pending.get("retaps", RETAP_MAX) < RETAP_MAX
            and now - pending["t0"] >= RETAP_AFTER_S and memory["stable"] >= 2
            and not state.get("error") and not _targets(state).get("loading")
            and _view(state) == pending["view"]
            and any(list(box) == pending["target"] for box in buttons_of(state).values()))


def _step(state: dict, options: dict, memory: dict) -> dict:
    if memory["paused"]:
        return _pause(memory["paused"])
    now = _now(state, memory)
    pending = memory["pending"]
    if pending:
        t = _targets(state)
        if (pending["action"] != "start_produce"
                and t.get("page") == "popup" and t.get("title") == "エラー"
                and "reload" in (t.get("buttons") or {})):
            # Non-spending in-run error dialog: interrupt pending verification so plan_popup can reload cleanly.
            memory["pending"] = None
            pending = None
    if pending:
        result = verify(pending, state)
        if result == "fail":
            return _pause("no_change:" + pending["action"])
        skipped = False
        if result == "wait" and now - pending["t0"] > SKIPPABLE.get(pending["action"], float("inf")):
            give_up(pending, memory)
            result = "ok"
            skipped = True
        if result == "wait":
            if _may_retap(pending, state, memory, now):
                return dict(_act(pending["action"], pending["target"], pending["expect"], {"screen": state.get("screen")},
                                 "tap again"), retaps=pending["retaps"] + 1)
            if pending["expect"].get("burst"):
                if _burst_missed(pending, state, memory, now):
                    memory["pending"] = None
                    memory["idle_since"] = now
                    return _wait("replan:tap_card")
                if now - pending["t0"] > UNREAD_TAP_S:
                    return _pause("no_change:tap_card")
                return _wait("verify:tap_card")
            if now - pending["t0"] > BUDGET_S.get(pending["action"], 10.0):
                if pending["action"] != "tap_card":
                    return _pause(("uncertain:" if pending["action"] == "start_produce" else "no_change:") + pending["action"])
                again = _tap_missed(pending, state, memory)
                if again:
                    memory["pending"] = None
                    memory["idle_since"] = now
                    return _wait("replan:tap_card")
                if again is False or now - pending["t0"] > UNREAD_TAP_S:
                    return _pause("no_change:tap_card")
            return _wait("verify:" + pending["action"])
        memory["last_done"] = {"action": pending["action"], "t": now}
        if pending["action"] in ("change", "confirm", "zone_confirm"):
            _clear_hand(memory)
        if pending["action"] == "fire_skill" and not skipped:
            memory["skills_fired"] = memory.get("skills_fired", 0) + 1
        if pending["action"] == "tap_card" and "selection_move" in pending["expect"]:
            memory.setdefault("selection_moves", []).append(pending["expect"]["selection_move"])
        if pending["action"] == "confirm_card_pick":
            # A closeable tip may intervene. Defer recording until the schedule is visible.
            memory["pick_to_record"] = pending["expect"]
        memory["pending"] = None
        memory["idle_since"] = now
        queued = _next_in_batch(pending, state)
        if queued is not None:
            return queued
        if pending.get("role") and not memory.get("stage_roles"):
            memory.pop("role_check", None)
            if pending["expect"].get("score_before"):
                memory["role_check"] = dict(pending["expect"], role=pending["role"])
    if memory.get("pick_to_record") and state.get("screen") in ("week_board", "jishuren", "card_pick", "entry"):
        pick = memory.pop("pick_to_record")
        if state["screen"] in ("week_board", "jishuren") and pick.get("mode") in ("add", "delete"):
            from agent.core.stage283_session import record_card_pick
            deck = copy.deepcopy((state.get("session") or {}).get("deck"))
            holder = {"deck": deck} if deck is not None else {}
            updated = record_card_pick(holder, pick["mode"], pick.get("cards"))
            return dict(_wait("advice:deck_updated"), deck_update=updated)
    if state.get("error"):
        return _wait("worker:" + str(state["error"]))
    screen = state.get("screen")
    targets = _targets(state)
    page = targets.get("page")
    if _observe_role(state, memory):
        return _wait("advice:role_updated")
    if memory["stable"] < 2:
        return _wait("unstable")
    if targets.get("loading") and screen not in BATTLE:
        return _wait("loading")
    if screen in BATTLE:
        return plan_battle(state, options, memory)
    if screen == "jishuren":
        return plan_jishuren(state, options, memory)
    if screen == "week_board":
        return plan_board(state, options, memory)
    if screen == "result":
        if "ok" not in (targets.get("buttons") or {}):
            return _wait("button:ok")
        return _act("result_ok", targets["buttons"]["ok"], {}, {"screen": "result"}, "結果 OK")
    if screen == "popup":
        decided = plan_popup(state, options, memory)
        return decided or _wait("popup:" + str(targets.get("title")))
    if screen in ("entry", "formation") and page in ("produce_top", "stage_select", "unit_select"):
        return plan_entry(state, options, memory)
    if screen == "formation":
        return _pause("unexpected:unit_detail")
    if screen == "card_pick":
        return plan_card_pick(state, options, memory)
    if screen == "insight_list":
        return _pause("unexpected:insight_list")
    if page == "eigyo_select":
        return plan_eigyo(state, options)
    if page == "stage_route":
        return plan_entry(state, options, memory)
    if page == "run_overall":
        if "birth" not in buttons_of(state):
            return _wait("button:birth")
        return _act("end_birth", buttons_of(state)["birth"], {}, {"page": page}, "ステージアイドル誕生")
    if page == "run_end":
        if "ok" not in buttons_of(state):
            return _wait("button:end_ok")
        checked_map = _targets(state).get("groups_checked") or {}
        for group in options.get("end_groups") or ():
            if str(group) not in checked_map or f"group_{group}" not in buttons_of(state):
                return _wait(f"readings:end_group_{group}")
            if checked_map[str(group)] is not True:
                return _act("toggle_group", buttons_of(state)[f"group_{group}"], {"group": group, "checked": True},
                            {"page": page, "group": group}, f"グループ{group}")
        # A run taken over and finished counts as this launch's run (default 1 per launch).
        memory["runs_started"] = max(memory["runs_started"], 1)
        memory["runs_finished"] = memory.get("runs_finished", 0) + 1
        return _act("end_ok", buttons_of(state)["ok"], {}, {"page": page}, "誕生 OK")
    return _wait("unknown_screen")
