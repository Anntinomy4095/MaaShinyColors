"""283 Stage positional assignment, minimal-edit path planner, and edit state machine (pure, no Maa, no I/O).

Separates "who is in the team" (``stage283_team.py``) from "which slot S1..S4 each S card sits in" and how to
reach that formation safely without unverified removals or swaps.

Positions (283 ユニット編成): P, S1 (ステラ), S2 (ルーナ), S3 (ソール), S4 (ノヴァ). No guest slot.
W.I.N.G.'s ``assign_s`` / ``next_slot`` treat S as an unordered set and include guest rules; this module keeps
strict positional semantics for 283 Stage while reusing pure helpers (``card_inventory.idol_of``,
``wing_team_edit.find_tile``).
"""
from __future__ import annotations

import collections
import re
import itertools
from typing import Any, Mapping, Sequence

from agent.core.card_inventory import idol_of

S_SLOTS = ("S1", "S2", "S3", "S4")
SLOTS = ("P", *S_SLOTS)
MAX_BFS_DEPTH = 5
MAX_SCROLLS = 70                 # 60 px wheel = one row; 413 S cards are 59 rows
SAME_IDOL = re.compile(r"同[一ー]のアイドル")   # 確認 dialog: the other card of the same idol leaves the unit
MAX_WAIT_FRAMES = 8
BLANK_WAITS = 2       # a slot that still reads empty after this many waits is empty, not loading


def _card_id(reading: Any) -> str | None:
    """Accepted card ID from either a raw string ID or a ``read_unit_cards`` slot reading."""
    if isinstance(reading, str) and len(reading) == 10 and reading.isdigit():
        return reading
    if isinstance(reading, Mapping):
        if not reading.get("blank") and reading.get("status") == "accepted" and isinstance(reading.get("card_id"), str):
            return reading["card_id"]
    return None


def _is_blank(reading: Any) -> bool:
    return isinstance(reading, Mapping) and bool(reading.get("blank"))


def _slots_map(cards: Mapping[str, Any] | None) -> tuple[dict[str, str | None], list[str], list[str]]:
    """Return ``(accepted_map, unread_slots, blank_slots)`` for P and S1..S4."""
    accepted: dict[str, str | None] = {}
    unread: list[str] = []
    blank: list[str] = []
    src = cards or {}
    for s in SLOTS:
        val = src.get(s)
        cid = _card_id(val)
        if cid is not None:
            accepted[s] = cid
        elif _is_blank(val):
            accepted[s] = None
            blank.append(s)
        else:
            accepted[s] = None
            unread.append(s)
    return accepted, unread, blank


def assign_positions(current_cards: Mapping[str, Any] | None, target_p: str, target_s: Sequence[str], *,
                     position_scores: Mapping[str, Mapping[str, float]] | None = None,
                     hard_constraints: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Enumerate all 4! = 24 permutations of ``target_s`` across S1..S4.

    Priority:
      1. ``hard_constraints`` ({slot: card_id}, e.g. {"S1": card_a}) must be satisfied;
      2. sum of verified ``position_scores[slot][card_id]`` (0 when omitted);
      3. count of S slots already holding their exact target card (minimizes writes);
      4. deterministic tie-break (input order of ``target_s``, then lexical IDs).
    """
    target_p = str(target_p)
    s_list = [str(c) for c in target_s]
    if len(s_list) != 4 or len(set(s_list)) != 4:
        return {"status": "invalid", "reason": "requires_four_distinct_s_cards", "target_slots": {},
                "kept_slots": [], "changed_slots": [], "score": None, "feasible_count": 0, "best_perms": []}
    constraints = {str(k): str(v) for k, v in (hard_constraints or {}).items()}
    if "P" in constraints and constraints["P"] != target_p:
        return {"status": "unsatisfiable", "reason": "hard_constraint_p_mismatch", "target_slots": {},
                "kept_slots": [], "changed_slots": [], "score": None, "feasible_count": 0, "best_perms": []}
    cur, _, _ = _slots_map(current_cards)
    pos_scores = position_scores or {}
    order_rank = {cid: idx for idx, cid in enumerate(s_list)}

    candidates: list[tuple[tuple, dict[str, str], list[str], float]] = []
    feasible = 0
    for perm in itertools.permutations(s_list):
        slot_map = {"P": target_p, "S1": perm[0], "S2": perm[1], "S3": perm[2], "S4": perm[3]}
        if any(k in S_SLOTS and slot_map[k] != v for k, v in constraints.items()):
            continue
        feasible += 1
        p_score = float(sum((pos_scores.get(s) or {}).get(slot_map[s], 0.0) for s in S_SLOTS))
        kept = [s for s in SLOTS if cur.get(s) == slot_map[s]]
        kept_s = sum(1 for s in S_SLOTS if cur.get(s) == slot_map[s])
        # Maximize (p_score, kept_s); break ties deterministically by preferring input order then lexical ids.
        rank_key = (p_score, kept_s, tuple(-order_rank[c] for c in perm))
        candidates.append((rank_key, slot_map, kept, p_score))

    if not candidates:
        return {"status": "unsatisfiable", "reason": "no_permutation_satisfies_constraints", "target_slots": {},
                "kept_slots": [], "changed_slots": [], "score": None, "feasible_count": 0, "best_perms": []}

    best_score_kept = max((c[0][0], c[0][1]) for c in candidates)
    tied = [c for c in candidates if (c[0][0], c[0][1]) == best_score_kept]
    # Pick deterministic winner among tied optimal permutations.
    winner = max(tied, key=lambda c: c[0])
    _, best_map, kept, p_score = winner
    changed = [s for s in SLOTS if cur.get(s) != best_map[s]]
    # Put winner first in best_perms so plan_edits tries it before equal-score alternatives.
    best_perms = [best_map] + [c[1] for c in sorted(tied, key=lambda c: tuple(c[1][s] for s in S_SLOTS)) if c[1] != best_map]
    return {
        "status": "ok",
        "target_slots": best_map,
        "kept_slots": kept,
        "changed_slots": changed,
        "s_kept": best_score_kept[1],
        "score": p_score,
        "feasible_count": feasible,
        "best_perms": best_perms,
    }


def _bfs_edit_path(start: dict[str, str], target: dict[str, str], *, allow_s_swap: bool,
                   allow_replace: bool = False) -> list[dict[str, Any]] | None:
    """Shortest legal edit sequence from ``start`` to ``target`` (depth <= MAX_BFS_DEPTH).

    - Normal write: replaces one unfinished slot ``s`` with ``target[s]`` only if ``target[s]`` is not already in
      another slot and its idol does not clash with any other slot's current idol (no removal, no confirm dialog).
    - S-to-S swap (only when ``allow_s_swap=True``): tapping an already-in-unit S card while editing another S slot
      directly swaps the two S slots (verified in S07 captures-20261221-111312Z).
    - Same-idol replacement (``allow_replace``, tried only when no plain path exists): the game asks 確認
      「ユニット内の同一のアイドルが外れてしまいますが」 (S07 frame 139; W.I.N.G. team edit has the full OK flow) and empties the
      other slot. Used only when that slot is itself still to be filled, never on a finished one.
    """
    init = tuple(start[s] for s in SLOTS)
    goal = tuple(target[s] for s in SLOTS)
    if init == goal:
        return []
    queue: collections.deque[tuple[tuple[str, ...], list[dict[str, Any]]]] = collections.deque([(init, [])])
    seen = {init}
    slot_idx = {s: i for i, s in enumerate(SLOTS)}
    while queue:
        state, path = queue.popleft()
        if len(path) >= MAX_BFS_DEPTH:
            continue
        state_cards = list(state)
        state_idols = [idol_of(c) if c else None for c in state_cards]
        for s in SLOTS:
            i = slot_idx[s]
            want = target[s]
            if state_cards[i] == want:
                continue
            want_idol = idol_of(want)
            other_idx = [j for j in range(5) if j != i]
            # Check S-to-S direct swap first if allowed and want sits in another S slot.
            if s in S_SLOTS and want in state_cards:
                if allow_s_swap:
                    j = state_cards.index(want)
                    if SLOTS[j] in S_SLOTS:
                        nxt = list(state_cards)
                        nxt[i], nxt[j] = nxt[j], nxt[i]
                        nxt_t = tuple(nxt)
                        if nxt_t not in seen:
                            step = {"kind": "s_swap", "slot": s, "other": SLOTS[j],
                                    "from": state_cards[i], "to": want, "picker_kind": "support"}
                            if nxt_t == goal:
                                return path + [step]
                            seen.add(nxt_t)
                            queue.append((nxt_t, path + [step]))
                continue
            # Normal single-slot write: target card absent elsewhere and no idol clash in any other slot.
            clash = [j for j in other_idx if state_idols[j] == want_idol]
            if want in state_cards or clash and (not allow_replace or len(clash) > 1
                                                 or state_cards[clash[0]] == target[SLOTS[clash[0]]]):
                continue
            nxt = list(state_cards)
            nxt[i] = want
            if clash:
                nxt[clash[0]] = None
            nxt_t = tuple(nxt)
            if nxt_t not in seen:
                step = {"kind": "replace" if clash else "pick", "slot": s, "from": state_cards[i], "to": want,
                        "picker_kind": "produce" if s == "P" else "support"}
                if clash:
                    step["vacates"] = SLOTS[clash[0]]
                if nxt_t == goal:
                    return path + [step]
                seen.add(nxt_t)
                queue.append((nxt_t, path + [step]))
    return None


def plan_edits(current_cards: Mapping[str, Any] | None, target_slots: Mapping[str, str], *,
               allow_s_swap: bool = False, allow_replace: bool = True, allow_blank: bool = False,
               equal_targets: Sequence[Mapping[str, str]] | None = None) -> dict[str, Any]:
    """Find the shortest legal edit plan from ``current_cards`` to ``target_slots`` (or an equal-score alternative).

    Returns ``{"status": "matched" | "planned" | "blocked", ...}``. A removal is planned only where the
    same idol sits in a slot that is itself refilled later; never temp cards. ``allow_blank``: empty slots are filled.
    """
    cur, unread, blank = _slots_map(current_cards)
    if blank and not allow_blank:
        return {"status": "blocked", "reason": "slot_blank", "slots": blank, "steps": [], "edits": 0}
    if unread:
        return {"status": "blocked", "reason": "slot_unread", "slots": unread, "steps": [], "edits": 0}
    start = {s: cur[s] for s in SLOTS}
    candidates = [dict(t) for t in (equal_targets if equal_targets else (target_slots,))]
    if not candidates:
        return {"status": "blocked", "reason": "no_target_slots", "slots": [], "steps": [], "edits": 0}

    # Check if already matched against primary or any equal-score target.
    for cand in candidates:
        if all(start[s] == str(cand[s]) for s in SLOTS):
            return {"status": "matched", "target_slots": {s: str(cand[s]) for s in SLOTS}, "steps": [], "edits": 0}

    best_path: list[dict[str, Any]] | None = None
    best_target: dict[str, str] | None = None
    for replace in (False, True)[:1 + allow_replace]:
        for cand in candidates:
            norm_t = {s: str(cand[s]) for s in SLOTS}
            path = _bfs_edit_path(start, norm_t, allow_s_swap=allow_s_swap, allow_replace=replace)
            if path is not None and (best_path is None or len(path) < len(best_path)):
                best_path, best_target = path, norm_t
        if best_path is not None:
            break

    if best_path is not None and best_target is not None:
        return {"status": "planned", "target_slots": best_target, "steps": best_path, "edits": len(best_path)}

    # Explain the cyclic conflict cleanly (0 writes).
    primary = {s: str(candidates[0][s]) for s in SLOTS}
    conflicting = [s for s in SLOTS if start[s] != primary[s]]
    need_s_swap = any(primary[s] in [start[o] for o in S_SLOTS if o != s] for s in S_SLOTS if start[s] != primary[s])
    return {
        "status": "blocked",
        "reason": "cyclic_idol_conflict",
        "slots": conflicting,
        "missing_op": "s_swap" if (need_s_swap and not allow_s_swap) else "idol_swap",
        "steps": [],
        "edits": 0,
    }


def verify_final_slots(current_cards: Mapping[str, Any] | None, target_slots: Mapping[str, str]) -> dict[str, Any]:
    """Strict positional check across P and S1..S4 (never set equality)."""
    cur, unread, blank = _slots_map(current_cards)
    matched: list[str] = []
    mismatched: dict[str, dict[str, str | None]] = {}
    for s in SLOTS:
        want = str(target_slots[s])
        got = cur.get(s)
        if s in unread or s in blank:
            continue
        if got == want:
            matched.append(s)
        else:
            mismatched[s] = {"want": want, "got": got}
    ok = not unread and not blank and not mismatched and len(matched) == len(SLOTS)
    return {"ok": ok, "matched": matched, "mismatched": mismatched, "unread": unread, "blank": blank}


# ---------------------------------------------------------------- T4/T5 edit state machine

def new_edit_state() -> dict[str, Any]:
    return {
        "phase": "idle",          # idle | frozen | opening | picking | confirming | done | paused
        "target_slots": None,     # frozen {P, S1..S4}
        "steps": [],              # remaining planned steps
        "done_slots": [],
        "active_step": None,
        "before_cards": None,
        "scroll_count": 0,
        "wait_frames": 0,
        "edits_done": 0,
        "vacant": [],             # empty slots still to be filled (found empty, or emptied by a confirmed replacement)
    }


def _check_step_result(before: Mapping[str, str], after: Mapping[str, str], step: Mapping[str, Any]) -> tuple[bool, str]:
    slot = step["slot"]
    want = str(step["to"])
    if step.get("kind") == "s_swap":
        other = step["other"]
        expected = dict(before)
        expected[slot], expected[other] = before[other], before[slot]
    else:
        expected = dict(before)
        expected[slot] = want
        if step.get("vacates"):
            expected[step["vacates"]] = None
    diffs = {s: {"want": expected[s], "got": after.get(s)} for s in SLOTS if after.get(s) != expected[s]}
    if not diffs:
        return True, "ok"
    if after == dict(before):
        return False, "unchanged"
    return False, "unexpected_change"


def plan_team_step(obs: Mapping[str, Any], plan: Mapping[str, Any], edit_state: dict[str, Any], *,
                   allow_s_swap: bool = False, max_scrolls: int = MAX_SCROLLS,
                   verified_intents: frozenset[str] | None = None) -> dict[str, Any]:
    """Advance the 283 auto-team editor by one pure decision on observation ``obs``.

    Mutates ``edit_state`` in place and returns one decision dict:
      - ``{"action": "wait", "reason": ...}``
      - ``{"action": "open_slot", "slot": ..., "to": ..., "picker_kind": ..., "step": ...}``
      - ``{"action": "pick_card", "slot": ..., "card": ..., "row": ..., "col": ..., "phase": ..., "intent": ...}``
      - ``{"action": "scroll", "dir": "down", "slot": ..., "card": ...}``
      - ``{"action": "confirm_replace", "slot": ..., "card": ...}`` (OK of the same-idol 確認, planned step only)
      - ``{"action": "done", "target_slots": ..., "edits_done": ...}``
      - ``{"action": "pause", "reason": ..., ...}``
    """
    from agent.core.stage283_picker import counts_as_wait

    def wait(reason, timeout, **extra):
        edit_state["wait_frames"] += counts_as_wait(edit_state, obs.get("now"))
        if edit_state["wait_frames"] > MAX_WAIT_FRAMES:
            edit_state["phase"] = "paused"
            return {"action": "pause", "reason": timeout, **extra}
        return {"action": "wait", "reason": reason, **extra}

    if obs.get("loading") or (obs.get("dimmed") and obs.get("page") != "popup"):
        return wait("loading_or_overlay", "team_edit_loading_timeout")

    page = obs.get("page")
    if page == "popup":
        title = str(obs.get("popup_title") or "")
        if title == "絞り込み" and (edit_state.get("filter") or {}).get("phase") not in (None, "applied"):
            from agent.core.stage283_filter import popup_step
            got = popup_step(edit_state["filter"], obs.get("filter_count"), obs.get("filter_items") or [],
                             obs.get("now"))
            if got["kind"] == "hold":
                return wait(got["reason"], "team_edit_filter_open")
            edit_state["wait_frames"] = 0
            return {"action": "filter_" + got.pop("kind"), **got}
        same_idol = title == "確認" and SAME_IDOL.search(str(obs.get("popup_body") or ""))
        active = edit_state.get("active_step") or {}
        if same_idol and active.get("kind") == "replace":
            if edit_state.get("phase") == "confirming":
                return wait("confirm_closing", "team_edit_confirm_timeout", slot=active["slot"])
            if edit_state.get("phase") == "picking":
                if not obs.get("popup_ok"):
                    return wait("confirm_button_unread", "team_edit_confirm_timeout", slot=active["slot"])
                edit_state.update(phase="confirming", wait_frames=0)
                return {"action": "confirm_replace", "slot": active["slot"], "card": active["to"]}
        edit_state["phase"] = "paused"
        return {"action": "pause", "reason": "team_edit_confirm_dialog" if same_idol else "team_edit_popup",
                "title": title}

    if edit_state.get("phase") == "paused":
        return {"action": "pause", "reason": "team_edit_paused"}

    if page == "unit_select":
        if obs.get("unit_slot") is None:
            return wait("unit_tab_unread", "team_edit_tab_unread")
        want_unit = plan.get("unit_slot")
        if want_unit is not None and obs.get("unit_slot") != want_unit:
            edit_state["phase"] = "paused"
            return {"action": "pause", "reason": "team_edit_wrong_unit",
                    "want": want_unit, "got": obs.get("unit_slot")}
        cur_cards = obs.get("cards")
        cur_map, unread, blank = _slots_map(cur_cards)
        # The slot emptied by a confirmed same-idol replacement stays empty until its own step fills it.
        active = edit_state.get("active_step") or {}
        vacant = {*edit_state["vacant"], *([active.get("vacates")] if edit_state.get("phase") == "confirming" else [])}
        blank, unread = [s for s in blank if s not in vacant], [s for s in unread if s not in vacant]
        if blank and (edit_state.get("target_slots") or edit_state["wait_frames"] < BLANK_WAITS):
            return wait("unit_slot_blank", "team_edit_slot_blank", slots=blank)
        if unread:
            return wait("unit_slot_unread", "team_edit_slot_unread", slots=unread)
        now_str = dict(cur_map)

        # Verify post-pick return when a pick was just submitted.
        active = edit_state.get("active_step")
        if active is not None and edit_state.get("phase") in ("picking", "confirming"):
            before = edit_state.get("before_cards") or {}
            ok, verdict = _check_step_result(before, now_str, active)
            if not ok:
                if verdict == "unchanged":
                    return wait("verify_change", "team_edit_no_change", slot=active["slot"])
                edit_state["phase"] = "paused"
                return {"action": "pause", "reason": "team_edit_unexpected_change",
                        "slot": active["slot"], "before": before, "after": now_str}
            edit_state["edits_done"] = edit_state.get("edits_done", 0) + 1
            edit_state["done_slots"].append(active["slot"])
            if active.get("vacates"):
                edit_state["vacant"].append(active["vacates"])
            if active["slot"] in edit_state["vacant"]:
                edit_state["vacant"].remove(active["slot"])
            edit_state["active_step"] = None
            edit_state["before_cards"] = None
            edit_state["wait_frames"] = 0
            edit_state["phase"] = "frozen"

        if active is not None and edit_state["phase"] == "opening":
            if now_str != edit_state["before_cards"]:
                edit_state["phase"] = "paused"
                return {"action": "pause", "reason": "team_edit_unexpected_change"}
            return wait("opening_picker", "team_edit_open_no_change", slot=active["slot"])

        # First arrival on target unit: compute & freeze positional assignment once.
        if edit_state.get("target_slots") is None:
            if plan.get("status") != "ok" or plan.get("rule_problems"):
                edit_state["phase"] = "paused"
                return {"action": "pause", "reason": "team_edit_plan_rejected"}
            assigned = assign_positions(cur_cards, plan["p_card"], plan["s_cards"])
            if assigned["status"] != "ok":
                edit_state["phase"] = "paused"
                return {"action": "pause", "reason": assigned.get("reason") or "assign_failed"}
            planned = plan_edits(cur_cards, assigned["target_slots"],
                                 allow_s_swap=allow_s_swap, allow_blank=True, equal_targets=assigned["best_perms"])
            if planned["status"] == "blocked":
                edit_state["phase"] = "paused"
                return {"action": "pause", "reason": planned["reason"],
                        "slots": planned.get("slots", []), "missing_op": planned.get("missing_op")}
            edit_state["target_slots"] = dict(planned["target_slots"])
            edit_state["steps"] = list(planned["steps"])
            edit_state["vacant"] = list(blank)
            edit_state["phase"] = "frozen"

        target_slots = edit_state["target_slots"]
        check = verify_final_slots(cur_cards, target_slots)
        if check["ok"]:
            edit_state["phase"] = "done"
            return {"action": "done", "target_slots": dict(target_slots),
                    "edits_done": edit_state.get("edits_done", 0)}

        # Advance only the original shortest path. Don't re-edit a formation that unexpectedly changed.
        if not edit_state["steps"] or edit_state["phase"] == "done":
            edit_state["phase"] = "paused"
            return {"action": "pause", "reason": "team_edit_unexpected_change"}
        step = edit_state["steps"].pop(0)
        if now_str[step["slot"]] != step["from"] or step["slot"] in edit_state["done_slots"]:
            edit_state["phase"] = "paused"
            return {"action": "pause", "reason": "team_edit_unexpected_change"}
        edit_state["active_step"] = dict(step)
        edit_state["before_cards"] = dict(now_str)
        edit_state["wait_frames"] = 0
        edit_state["scroll_count"] = 0
        edit_state.pop("picker_visit", None)
        edit_state["phase"] = "opening"
        return {
            "action": "open_slot",
            "slot": step["slot"],
            "to": step["to"],
            "picker_kind": step["picker_kind"],
            "step": dict(step),
        }

    if page == "team_picker":
        active = edit_state.get("active_step")
        if active is None:
            edit_state["phase"] = "paused"
            return {"action": "pause", "reason": "team_edit_unexpected_picker"}
        if edit_state.get("phase") in ("picking", "confirming"):
            return wait("verify_pick", "team_edit_pick_timeout", slot=active["slot"])
        if obs.get("picker_kind") != active["picker_kind"]:
            edit_state["phase"] = "paused"
            return {"action": "pause", "reason": "team_edit_wrong_picker",
                    "want": active["picker_kind"], "got": obs.get("picker_kind")}
        flt = edit_state.get("filter")
        if flt and flt["phase"] in ("open", "applying"):
            shown = bool(obs.get("picker_filter_on"))
            if flt["phase"] == "applying" and shown:
                flt["phase"] = "applied"
            else:
                return wait("filter_" + flt["phase"], "team_edit_filter_open", slot=active["slot"])

        from agent.core.stage283_filter import names_of, new_filter
        from agent.core.stage283_picker import picker_step
        cards = [active["to"], *(s["to"] for s in edit_state["steps"] if s["picker_kind"] == active["picker_kind"])]
        edit_state["filter_want"] = names_of(cards) if obs.get("filter_ready") else None
        got = picker_step(obs, edit_state, active, verified_intents=verified_intents, max_scrolls=max_scrolls)
        if got["action"] == "filter_open":
            edit_state["filter"] = {**new_filter(edit_state["filter_want"], reset=got["reset"]),
                                    "kind": active["picker_kind"], "idol_codes": sorted({c[3:6] for c in cards})}
            edit_state["wait_frames"] = 0
        return got

    return wait("team_edit_wait_page", "team_edit_lost_page")
