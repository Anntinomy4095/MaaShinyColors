"""283 Stage full-auto planner (agent/core/stage283_auto.py): synthetic steps plus an offline replay.

The replay runs the worker's classifier, readers, session and advice plus the target reader and the planner over a
sampled range of the private 2026-12-02 recording (and, when STAGE283_AUDIT_FRAMES names a folder of tNNNNN.N.jpg
frames, over a sample of the 2026-12-18 run). It skips cleanly when the frames or the local OCR model are missing.
No input is sent anywhere.
"""
from __future__ import annotations

import copy
import os
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from agent.core import stage283_auto as auto
from agent.core import stage283_policy as policy

ROOT = Path(__file__).resolve().parents[1]


def card(i, position="S", rank=10, selected=False):
    left = 195 + int(85.57 * i)
    return {"index": i, "position": position, "rank": rank, "selectable": True, "selected": selected, "marks": [],
            "box": [left, (386 if selected else 419), 85 if i < 7 else 128, 178]}


def battle_state(selected=(), advice=None, turn=1, confirm=5, change=3, zone="available", buttons=None, t=0.0,
                 count=8, screen="battle_lesson"):
    hand = [card(i, "SLON"[i % 4], i + 2, i in selected) for i in range(count)]
    if advice is None:
        advice = {"kind": "play", "cards": [0, 2], "zone": False, "role": "pair", "expected": 100, "alternatives": []}
    if buttons is None:
        buttons = {"confirm": [465, 628, 190, 60], "change": [710, 632, 190, 56], "zone": [222, 630, 176, 58]}
    return {"screen": screen, "t": t, "battle": {"turn": turn, "confirm_left": confirm, "change_left": change,
                                                 "zone": zone, "mental": 400, "hand": hand},
            "session": {"insights": [], "stage_rules": {}}, "advice": advice,
            "targets": {"page": "battle", "loading": False, "buttons": buttons}}


def step(state, memory=None, options=None):
    decision = auto.plan(state, None, None, options, memory)
    return decision, decision.pop("memory")


def settle(state, memory=None, options=None):
    """Two identical frames: the second may act."""
    first, memory = step(state, memory, options)
    later = dict(state, t=state.get("t", 0.0) + 0.5) if "t" in state else state
    return step(later, memory, options)


class BattleTests(unittest.TestCase):
    def test_linked_limits_and_blocked_sibling_from_policy_to_input(self):
        state = battle_state(screen="battle_stage", change=0)
        session = state["session"]
        session["insights"] = ["慎重な選択"]
        session["stage_rules"]["effect_text"] = "選んだフォトカードと同ランクのフォトカードが強制的に選択される"
        battle = state["battle"]
        battle["multiplier"] = {"attr": "Vo", "value": 2}
        for i, card in enumerate(battle["hand"]):
            card["rank"] = 9 if i < 4 else 8
        state["advice"] = policy.advise(state, session)
        self.assertIsNone(state["advice"])
        self.assertEqual(settle(state)[0]["reason"], "advice:no_legal_play")
        state["advice"] = {"kind": "play", "cards": [1, 2, 3]}
        self.assertEqual(settle(state)[0]["reason"], "advice:too_many_cards")
        battle["hand"][0]["selectable"] = False
        state["advice"] = policy.advise(state, session)
        self.assertEqual(state["advice"]["cards"], [1, 2, 3])
        tap, memory = settle(state)
        self.assertEqual(tap["expect"]["index"], 1)
        for i in (1, 2, 3):
            battle["hand"][i]["selected"] = True
        self.assertEqual(settle(state, memory)[0]["action"], "confirm")

    def test_new_limit_invalidates_queued_taps_and_confirmation(self):
        state = battle_state(screen="battle_stage")
        _, memory = settle(state)
        state["session"]["stage_rules"]["effect_text"] = "選んだフォトカードの合計ランクが5以下でないと確定できない"
        state["battle"]["hand"][0]["selected"] = True
        state["t"] = 1
        self.assertEqual(settle(state, memory)[0]["reason"], "advice:rank_sum")
        state["battle"]["hand"][2]["selected"] = True
        self.assertEqual(settle(state)[0]["reason"], "advice:rank_sum")

    def test_linked_rank_single_tap_then_confirm(self):
        def frame(selected=()):
            s = battle_state(selected, screen="battle_stage", advice={"kind": "play", "cards": [0]})
            s["session"]["stage_rules"]["effect_text"] = "選んだフォトカードと同ランクのフォトカードが強制的に選択される"
            s["battle"]["hand"][1]["rank"] = s["battle"]["hand"][0]["rank"]
            return s
        tap, mem = settle(frame())
        self.assertEqual(tap["action"], "tap_card")
        self.assertNotIn("batch", tap["expect"])
        finish, _ = settle(frame([0, 1]), mem)
        self.assertEqual(finish["action"], "confirm")

    def test_linked_pair_observed_at_takeover_without_stage_title(self):
        def frame(selected):
            s = battle_state(selected, screen="battle_stage", advice={"kind": "play", "cards": [0]})
            s["battle"]["hand"][1]["rank"] = s["battle"]["hand"][0]["rank"]
            return s
        _, mem = settle(frame([]))
        decision, _ = settle(frame([0, 1]), mem)
        self.assertEqual(decision["action"], "confirm")

    def test_manual_pair_does_not_establish_linkage(self):
        def frame(selected):
            s = battle_state(selected, screen="battle_stage", advice={"kind": "play", "cards": [0, 1]})
            s["battle"]["hand"][1]["rank"] = s["battle"]["hand"][0]["rank"]
            return s
        _, mem = settle(frame([]))
        _, mem = step(frame([0]), mem)
        decision, mem = settle(frame([0, 1]), mem)
        self.assertEqual(decision["action"], "confirm")
        self.assertFalse(mem["linked_rank"])

    def test_unexpected_link_does_not_loop(self):
        def frame(selected):
            return battle_state(selected, screen="battle_stage", advice={"kind": "play", "cards": [0]})
        first, mem = settle(frame([]))
        second, mem = settle(frame([0, 1]), mem)
        self.assertEqual([first["expect"]["index"], second["expect"]["index"]], [0, 1])
        decision, _ = settle(frame([]), mem)
        self.assertEqual(decision["reason"], "advice:selection_cycle")

    def test_new_advice_invalidates_a_still_tappable_batch_target(self):
        _, memory = settle(battle_state())
        next_hand = battle_state(selected=(0,), advice={"kind": "play", "cards": [0, 4]}, t=1)
        result, memory = step(next_hand, memory)
        self.assertEqual((result["kind"], memory["pending"]), ("wait", None))
        result, _ = step(next_hand, memory)
        self.assertEqual(result["expect"]["index"], 4)

    def test_role_locked_mid_stage_takeover_continues_with_a_legal_play(self):
        state = battle_state(screen="battle_stage", turn=2, confirm=4)
        state["session"]["stage_rules"]["effect_text"] = "このレッスン・ステージでは、1種類の役しか得点されない"
        state["advice"].update(expected=None, zone=False)
        decision, memory = settle(state)
        self.assertEqual(decision["action"], "tap_card")
        self.assertIsNone(memory["paused"])
        # Known history belongs to the running executor; it may continue.
        known = auto.new_memory()
        known["stage_roles"] = ["pair"]
        self.assertEqual(settle(state, known)[0]["action"], "tap_card")
        # A change at TURN 1, an ordinary stage and an ordinary lesson retain their existing behavior.
        first = copy.deepcopy(state)
        first["battle"].update(turn=1, change_left=1)
        self.assertEqual(settle(first)[0]["action"], "tap_card")
        normal = copy.deepcopy(state)
        normal["session"]["stage_rules"] = {}
        self.assertEqual(settle(normal)[0]["action"], "tap_card")
        lesson = copy.deepcopy(state)
        lesson["screen"] = "battle_lesson"
        self.assertEqual(settle(lesson)[0]["action"], "tap_card")

    def test_only_positive_actual_score_on_the_next_turn_confirms_the_role(self):
        for before, after, turn, confirmed in ((100, 200, 3, True), (100, 100, 3, False),
                                                (None, 200, 3, False), (100, 200, 4, False)):
            with self.subTest(before=before, after=after, turn=turn):
                state = battle_state(screen="battle_stage", turn=2, confirm=4, selected=(0, 2))
                state["session"]["stage_rules"]["effect_text"] = "1種類の役しか得点されない"
                state["battle"]["target"] = {"current": before}
                state["advice"]["expected"] = None
                decision, memory = settle(state)
                self.assertEqual(decision["action"], "confirm")
                self.assertFalse(memory.get("stage_roles"))
                following = copy.deepcopy(state)
                following["t"] = 2
                following["battle"].update(turn=turn, confirm_left=3, target={"current": after})
                _, memory = step(following, memory)
                self.assertEqual(memory.get("stage_roles") or [], ["pair"] if confirmed else [])

    def test_role_survives_an_intervening_tip_and_late_score_but_not_the_next_week(self):
        state = battle_state(screen="battle_stage", turn=2, confirm=4, selected=(0, 2))
        state["session"]["stage_rules"]["effect_text"] = "1種類の役しか得点されない"
        state["battle"]["target"] = {"current": 100}
        _, memory = settle(state)
        tip = {"screen": "popup", "targets": {"tip": True, "buttons": {}}, "t": 2}
        _, memory = step(tip, memory)
        self.assertIsNone(memory["pending"])
        state["battle"].update(turn=3, confirm_left=3)
        state["t"] = 3
        _, memory = step(state, memory)
        self.assertFalse(memory.get("stage_zero_roles"))
        state["battle"]["target"]["current"] = 200
        decision, memory = step(state, memory)
        self.assertEqual((decision["kind"], memory["stage_roles"]), ("wait", ["pair"]))
        _, memory = step({"screen": "week_board", "t": 5}, memory)
        self.assertFalse(memory.get("stage_roles"))
        self.assertFalse(memory.get("role_check"))

    def test_verified_zero_reconsiders_the_role_without_guessing_a_lock(self):
        state = battle_state(screen="battle_stage", turn=2, confirm=4, selected=(0, 2))
        state["session"]["stage_rules"]["effect_text"] = "1種類の役しか得点されない"
        state["battle"]["target"] = {"current": 100}
        _, memory = settle(state)
        state["battle"].update(turn=3, confirm_left=3)
        state["t"] = 2
        _, memory = step(state, memory)
        decision, memory = step(state, memory)
        self.assertEqual((decision["kind"], memory["stage_zero_roles"]), ("wait", ["pair"]))
        self.assertFalse(memory.get("stage_roles"))
        _, memory = step({"screen": "result", "t": 5}, memory)
        self.assertFalse(memory.get("stage_zero_roles"))

    def test_a_swallowed_result_ok_is_tapped_again_then_pauses(self):
        at = lambda t: {"screen": "result", "t": float(t), "targets": {"page": "result", "buttons": {"ok": [1078, 630, 160, 50]}}}
        decision, memory = settle(at(0))
        self.assertEqual(decision["action"], "result_ok")
        taps, t = 1, 0.5
        while decision["kind"] != "pause" and t < 90:
            t += 0.5
            decision, memory = step(at(t), memory)
            taps += decision.get("action") == "result_ok" and decision["kind"] == "act"
        self.assertEqual((taps, decision["reason"]), (1 + auto.RETAP_MAX, "no_change:result_ok"))
        decision, memory = settle(at(0))
        _, memory = step(at(5), memory)
        decision, memory = step({"screen": "week_board", "t": 6.0, "targets": {"page": "board_lesson"}}, memory)
        self.assertIsNone(memory["pending"])

    def test_first_frame_waits_then_raises_advised_cards_then_confirms(self):
        state = battle_state()
        decision, memory = step(state)
        self.assertEqual((decision["kind"], decision["reason"]), ("wait", "unstable"))
        decision, memory = step(dict(state, t=0.5), memory)
        self.assertEqual((decision["kind"], decision["action"]), ("act", "tap_card"))
        self.assertEqual(decision["expect"]["index"], 0)
        self.assertTrue(decision["expect"]["selected"])
        x, y, w, h = decision["targets"][0]
        box = state["battle"]["hand"][0]["box"]
        self.assertTrue(box[0] <= x and x + w <= box[0] + box[2] and box[1] <= y)
        self.assertEqual([item["expect"]["index"] for item in decision["expect"]["batch"]], [2])
        # the queued tap goes out on the next capture without waiting for the frame to settle
        raised = battle_state(selected=(0,), t=1.0)
        decision, memory = step(raised, memory)
        self.assertEqual((decision["action"], decision["expect"]["index"]), ("tap_card", 2))
        self.assertNotIn("batch", decision["expect"])
        both = battle_state(selected=(0, 2), t=2.0)
        decision, memory = settle(both, memory)
        self.assertEqual((decision["action"], decision["targets"][0]), ("confirm", [465, 628, 190, 60]))
        self.assertEqual(decision["expect"], {"turn": 1, "confirm_left": 5})
        # scoring animation (no hand) is a wait; the next TURN verifies the confirm
        decision, memory = step({"screen": "popup", "t": 4.0, "targets": {"page": "popup", "buttons": {}}}, memory)
        self.assertEqual((decision["kind"], decision["reason"]), ("wait", "verify:confirm"))
        decision, memory = step(battle_state(turn=2, confirm=4, t=6.0, advice={"kind": "play", "cards": [1], "zone": False}), memory)
        self.assertIsNone(memory["pending"])
        self.assertEqual(memory["last_done"]["action"], "confirm")

    BURST = {"tap_burst": True}

    def test_a_row_of_cards_is_tapped_on_one_frame_and_checked_together(self):
        tap, memory = settle(battle_state(selected=(5,)), options=self.BURST)
        self.assertEqual([(c["index"], c["selected"]) for c in tap["expect"]["burst"]], [(5, False), (0, True), (2, True)])
        self.assertEqual(tap["targets"][0], tap["expect"]["burst"][0]["target"])
        self.assertNotIn("batch", tap["expect"])
        decision, memory = step(battle_state(selected=(0,), t=1.0), memory, self.BURST)      # still moving
        self.assertEqual(decision["reason"], "verify:tap_card")
        decision, memory = settle(battle_state(selected=(0, 2), t=1.5), memory, self.BURST)
        self.assertEqual(decision["action"], "confirm")

    def test_a_card_missed_by_the_row_is_put_right_one_at_a_time(self):
        state = battle_state(advice={"kind": "play", "cards": [0, 2, 3]})
        _, memory = settle(state, options=self.BURST)
        for t in (1.0, 2.0, 3.0):                       # one tap of the three was not taken
            left = battle_state(selected=(0,), t=t, advice=state["advice"])
            decision, memory = step(left, memory, self.BURST)
        self.assertEqual(decision["reason"], "replan:tap_card")
        decision, memory = step(dict(left, t=3.5), memory, self.BURST)
        self.assertEqual((decision["expect"]["index"], "burst" in decision["expect"]), (2, False))
        self.assertEqual([item["expect"]["index"] for item in decision["expect"]["batch"]], [3])
        done = battle_state(selected=(0, 2, 3), t=5.0, advice=state["advice"])
        decision, memory = settle(dict(done, t=6.0), step(battle_state(selected=(0, 2), t=5.0, advice=state["advice"]), memory, self.BURST)[1],
                                  self.BURST)
        self.assertEqual(decision["action"], "confirm")
        self.assertNotIn("blocked_cards", memory)

    def test_a_row_moving_a_linked_pair_finds_the_link(self):
        """The stage title was not read: both cards of one rank move with one tap, so the row undoes itself."""
        def frame(selected, t):
            s = battle_state(selected, screen="battle_stage", advice={"kind": "play", "cards": [0, 1]}, t=t)
            s["battle"]["hand"][1]["rank"] = s["battle"]["hand"][0]["rank"]
            return s
        tap, memory = settle(frame((), 0.0), options=self.BURST)
        self.assertEqual(len(tap["expect"]["burst"]), 2)
        for t in (1.5, 2.2, 3.0):
            decision, memory = step(frame((), t), memory, self.BURST)
        self.assertEqual(decision["reason"], "replan:tap_card")
        decision, memory = step(frame((), 3.5), memory, self.BURST)
        self.assertEqual(decision["expect"]["index"], 0)
        decision, memory = settle(frame((0, 1), 5.0), memory, self.BURST)
        self.assertEqual(decision["action"], "confirm")

    def test_a_row_of_taps_on_a_hand_that_stays_unread_pauses(self):
        _, memory = settle(battle_state(), options=self.BURST)
        covered = {"screen": "unknown", "t": 8.0, "targets": {"page": None, "buttons": {}}}
        decision, memory = step(covered, memory, self.BURST)
        self.assertEqual(decision["reason"], "verify:tap_card")
        decision, _ = step(dict(covered, t=14.0), memory, self.BURST)
        self.assertEqual((decision["kind"], decision["reason"]), ("pause", "no_change:tap_card"))

    def test_linked_ranks_and_a_single_card_are_never_tapped_in_a_row(self):
        linked = battle_state(screen="battle_stage", advice={"kind": "play", "cards": [0, 1]})
        linked["session"]["stage_rules"]["effect_text"] = "選んだフォトカードと同ランクのフォトカードが強制的に選択される"
        for state in (linked, battle_state(advice={"kind": "play", "cards": [3]})):
            self.assertNotIn("burst", settle(state, options=self.BURST)[0]["expect"])

    def test_stray_raised_card_is_lowered_first(self):
        decision, _ = settle(battle_state(selected=(5,)))
        self.assertEqual((decision["action"], decision["expect"]["index"], decision["expect"]["selected"]),
                         ("tap_card", 5, False))

    def test_a_tap_on_the_wrong_card_is_put_right(self):
        """Live 2026-12-25: the tap for card 9 raised card 10 of a 20-card hand and the run stopped."""
        _, memory = settle(battle_state())              # the play wants cards 0 and 2
        wrong = battle_state(selected=(1,), t=4.0)
        decision, memory = step(wrong, memory)
        self.assertEqual((decision["kind"], decision["reason"]), ("wait", "replan:tap_card"))
        decision, memory = step(dict(wrong, t=5.0), memory)
        self.assertEqual((decision["action"], decision["expect"]["index"], decision["expect"]["selected"]), ("tap_card", 1, False))

    def test_an_unread_hand_after_a_tap_gets_more_time(self):
        _, memory = settle(battle_state())
        blind = battle_state(t=5.0)
        blind["battle"]["hand"] = None
        decision, memory = step(blind, memory)
        self.assertEqual((decision["kind"], decision["reason"]), ("wait", "verify:tap_card"))
        seen, _ = step(battle_state(selected=(0,), t=6.0), memory)
        self.assertNotEqual(seen["kind"], "pause")
        late, _ = step(dict(blind, t=14.0), memory)
        self.assertEqual((late["kind"], late["reason"]), ("pause", "no_change:tap_card"))

    def test_taps_without_effect_pause_after_a_bounded_number(self):
        state = battle_state()
        decision, memory = settle(state)
        self.assertEqual(decision["action"], "tap_card")
        decision, memory = step(dict(state, t=0.9), memory)
        self.assertEqual(decision["reason"], "verify:tap_card")
        self.assertEqual(memory["acts"], 1)
        t = 1.0
        while decision["kind"] != "pause" and t < 60:
            decision, memory = step(dict(state, t=t), memory)
            t += 0.5
        self.assertEqual((decision["kind"], decision["reason"]), ("pause", "no_change:tap_card"))
        self.assertEqual(memory["acts"], 1 + auto.MAX_TAP_MISSES)
        # a perfect frame later still pauses
        decision, memory = settle(battle_state(t=90.0), memory)
        self.assertEqual((decision["kind"], decision["reason"]), ("pause", "no_change:tap_card"))

    def test_tip_after_confirm_counts_as_scored_and_is_closed(self):
        decision, memory = settle(battle_state(selected=(0, 2)))
        self.assertEqual(decision["action"], "confirm")
        tip = {"screen": "popup", "t": 3.0, "targets": {"page": "popup", "title": "メンタルが0になった時は......", "tip": True,
                                                        "buttons": {"close": [545, 570, 190, 58]}}}
        decision, memory = settle(tip, memory)
        self.assertEqual(memory["last_done"]["action"], "confirm")
        self.assertEqual((decision["action"], decision["targets"][0]), ("close_popup", [545, 570, 190, 58]))

    def test_run_end_births_the_idol_presses_ok_and_counts_a_taken_over_run(self):
        overall = {"screen": "unknown", "t": 1.0, "targets": {"page": "run_overall", "buttons": {"birth": [1075, 625, 185, 77]}}}
        decision, memory = settle(overall)
        self.assertEqual(decision["action"], "end_birth")
        birth = {"screen": "unknown", "t": 3.0, "targets": {"page": "run_end", "buttons": {"ok": [1085, 630, 180, 75]}}}
        decision, memory = settle(birth, memory)
        self.assertEqual(memory["last_done"]["action"], "end_birth")
        self.assertEqual(decision["action"], "end_ok")
        top = {"screen": "entry", "t": 6.0, "targets": {"page": "produce_top", "buttons": {"produce": [100, 200, 300, 200]}}}
        decision, memory = settle(top, memory)
        self.assertEqual(memory["last_done"]["action"], "end_ok")
        self.assertEqual((decision["kind"], decision["reason"]), ("pause", "done:runs"))

    def test_stage_board_rerolls_a_bad_effect_with_spare_exp_then_starts(self):
        def board(effect, exp, cost, t):
            return {"screen": "week_board", "t": t,
                    "session": {"season": 1, "week": 7, "stage_rules": {"effect_text": effect}},
                    "targets": {"page": "board_stage", "exp": exp, "reroll_cost": cost,
                                "buttons": {"start": [320, 525, 180, 60], "reroll": [530, 525, 185, 60]}}}
        decision, memory = settle(board("最初の手札が、裏向きで配られる", 700, 100, 1.0))
        self.assertEqual(decision["action"], "reroll_effect")
        decision, memory = settle(board("すべての霧子を含むフォトカードにデバフがかかる", 600, 150, 3.0), memory)
        self.assertEqual(memory["last_done"]["action"], "reroll_effect")
        self.assertEqual(decision["action"], "start_stage")
        # not below the EXP reserve
        decision, _ = settle(board("最初の手札が、裏向きで配られる", 240, 100, 1.0))
        self.assertEqual(decision["action"], "start_stage")

    def test_new_turn_supersedes_the_queue_and_plans_from_the_new_hand(self):
        decision, memory = settle(battle_state())
        new_turn = battle_state(turn=2, confirm=4, t=1.0, advice={"kind": "play", "cards": [4]})
        decision, memory = step(new_turn, memory)
        self.assertEqual(decision["reason"], "unstable")
        self.assertIsNone(memory["pending"])
        decision, memory = step(dict(new_turn, t=1.5), memory)
        self.assertEqual((decision["action"], decision["expect"]["index"]), ("tap_card", 4))

    def test_transient_incomplete_read_does_not_pause_or_send_a_stale_tap(self):
        for patch in ({"count": 7}, {"turn": None}, {"confirm": None}):
            _, memory = settle(battle_state())
            decision, memory = step(battle_state(selected=(0,), t=1.0, **patch), memory)
            self.assertEqual((decision["kind"], memory["acts"]), ("wait", 1))
            decision, memory = step(battle_state(selected=(0,), t=1.5), memory)
            self.assertEqual((decision["action"], decision["expect"]["index"]), ("tap_card", 2))

    def test_changed_or_already_selected_queue_target_is_not_toggled(self):
        for patch in ({"selected": True}, {"selectable": False}, {"rank": 11}, {"box": [300, 420, 85, 178]}):
            _, memory = settle(battle_state())
            raised = battle_state(selected=(0,), t=1.0)
            raised["battle"]["hand"][2].update(patch)
            decision, memory = step(raised, memory)
            self.assertEqual((decision["kind"], memory["pending"], memory["acts"]), ("wait", None, 1))

    def test_confirm_that_never_advances_pauses(self):
        state = battle_state(selected=(0, 2))
        decision, memory = settle(state)
        self.assertEqual(decision["action"], "confirm")
        decision, memory = step(dict(state, t=10.0), memory)
        self.assertEqual(decision["kind"], "wait")
        decision, memory = step(dict(state, t=30.0), memory)
        self.assertEqual((decision["kind"], decision["reason"]), ("pause", "no_change:confirm"))

    def test_zone_confirm_uses_the_zone_button_only_when_advised_and_shown(self):
        advice = {"kind": "play", "cards": [0, 2], "zone": True, "alternatives": []}
        decision, _ = settle(battle_state(selected=(0, 2), advice=advice))
        self.assertEqual((decision["action"], decision["targets"][0]), ("zone_confirm", [222, 630, 176, 58]))
        buttons = {"confirm": [465, 628, 190, 60]}
        decision, _ = settle(battle_state(selected=(0, 2), advice=advice, buttons=buttons))
        self.assertEqual((decision["kind"], decision["reason"]), ("wait", "button:zone"))

    def test_change_raises_discards_then_presses_change_and_verifies_the_counter(self):
        advice = {"kind": "change", "cards": [1, 3], "zone": False, "alternatives": [{"cards": [0, 2]}]}
        decision, memory = settle(battle_state(advice=advice))
        self.assertEqual(decision["expect"]["index"], 1)
        state = battle_state(selected=(1, 3), advice=advice, t=5.0)
        decision, memory = settle(state)
        self.assertEqual(decision["action"], "change")
        decision, memory = step(battle_state(change=2, t=7.0, advice=advice), memory)
        self.assertEqual(memory["last_done"]["action"], "change")
        # 「Now Loading」 covers the 変更 button
        loading = copy.deepcopy(state)
        loading["targets"]["loading"] = True
        decision, _ = settle(loading)
        self.assertEqual(decision["reason"], "loading")

    def test_twenty_card_hand_plays_instead_of_changing(self):
        advice = {"kind": "change", "cards": [1, 3], "zone": False, "alternatives": [{"cards": [4, 6]}]}
        decision, _ = settle(battle_state(advice=advice, count=20))
        self.assertEqual((decision["action"], decision["expect"]["index"]), ("tap_card", 4))

    def test_incomplete_readings_wait_then_pause(self):
        state = battle_state(advice=None)
        state["advice"] = None
        decision, memory = settle(state)
        self.assertEqual(decision["reason"], "readings:advice")
        decision, memory = step(dict(state, t=60.0), memory)
        self.assertEqual((decision["kind"], decision["reason"]), ("pause", "stuck:readings:advice"))

    def test_targets_outside_the_canvas_pause(self):
        decision, _ = settle(battle_state(selected=(0, 2), buttons={"confirm": [1200, 700, 190, 60]}))
        self.assertEqual((decision["kind"], decision["reason"]), ("pause", "target_outside_canvas:confirm"))


def jishuren_state(offers, learn=None, exp=1200, count=0, slots=5, buttons=None, reload_cost=50, t=0.0):
    base = {"quit": [20, 625, 185, 75], "reload": [1070, 625, 180, 70]}
    if any(o["selected"] for o in offers):
        base["learn"] = [935, 230, 130, 34]
    base.update(buttons or {})
    items = [dict(o, index=i, row=i // 3, box=[960 + 100 * (i % 3), 168 + 145 * (i // 3), 77, 87]) for i, o in enumerate(offers)]
    return {"screen": "jishuren", "t": t, "session": {"insight_count": count, "insight_max": slots, "insights": []},
            "learn": learn, "targets": {"page": "jishuren", "loading": False, "buttons": base, "exp": exp,
                                        "reload_cost": reload_cost, "offers": items}}


class StageEffectTests(unittest.TestCase):
    @staticmethod
    def board(effect="最初の手札が、裏向きで配られる", exp=1000, cost=100, season=1, week=8, t=0):
        # The persisted session may still contain the preceding stage's effect. Only the fresh observation is used.
        return {"screen": "week_board", "t": t,
                "session": {"season": season, "week": week, "stage_rules": {"effect_text": "旧:裏向き"}},
                "_auto_stage_rules": {"effect_text": effect} if effect is not None else None,
                "_auto_stage_id": [season, week],
                "targets": {"page": "board_stage", "exp": exp, "reroll_cost": cost,
                            "buttons": {"start": [320, 525, 180, 60], "reroll": [530, 525, 185, 60]}}}

    def test_first_stage_and_each_season_have_exp_governed_rerolls(self):
        memory = {}
        for cost in (100, 150, 200, 250):
            decision = auto.plan_board(self.board(exp=1000, cost=cost), auto.options_of({}), memory)
            self.assertEqual(decision["action"], "reroll_effect")
        self.assertEqual(memory["rerolls"], 4)
        # S1 stops once exp - cost drops below EXP_KEEP_AFTER_REROLL_S1 (150).
        self.assertEqual(auto.plan_board(self.board(exp=399, cost=250), auto.options_of({}), memory)["action"], "start_stage")
        self.assertEqual(auto.plan_board(self.board(season=2, exp=400, cost=400), auto.options_of({}), memory)["action"], "reroll_effect")
        self.assertEqual((memory["reroll_stage"], memory["rerolls"]), ([2, 8], 1))

    def test_missing_or_good_fresh_effect_never_uses_the_old_bad_one(self):
        for effect in (None, "すべての霧子を含むフォトカードにデバフがかかる"):
            memory = {}
            actions = [auto.plan_board(self.board(effect=effect), auto.options_of({}), memory).get("action")
                       for _ in range(6)]
            self.assertNotIn("reroll_effect", actions)

    def test_only_read_sampled_prices_and_sufficient_exp_can_reroll(self):
        for exp, cost in ((None, 100), (249, 100), (1000, None), (1000, 0), (1000, -100), (5000, 3050), (1000, 125)):
            self.assertNotEqual(auto.plan_board(self.board(exp=exp, cost=cost), auto.options_of({}), {}).get("action"),
                                "reroll_effect")
        # S2+ accepts higher scaled reroll prices (up to 3000, multiples of 50) when EXP suffices.
        self.assertEqual(auto.plan_board(self.board(season=2, exp=1000, cost=900), auto.options_of({}), {})["action"], "reroll_effect")
        # S3 (300) and S4 (400) reroll prices are now accepted when affordable.
        self.assertEqual(auto.plan_board(self.board(exp=450, cost=300), auto.options_of({}), {})["action"], "reroll_effect")
        self.assertEqual(auto.plan_board(self.board(exp=250), auto.options_of({}), {})["action"], "reroll_effect")
        self.assertEqual(auto.plan_board(self.board(season=None), auto.options_of({}), {})["kind"], "wait")

    def test_stage_effect_risk_and_s4_reroll_policy(self):
        from agent.core import stage283_read as sr

        self.assertEqual(sr.stage_rules_from_text("確定できる枚数-1")["confirm_max"], 4)
        self.assertEqual(sr.stage_rules_from_text("5枚のフォトカードを確定しなければ、パフォーマンスptには反映されません")["confirm_exact"], 5)

        sl = {"insights": ["ポジション：星と月", "思い出の数々", "アピールテクニック", "ポジション：ステラ", "ダブルアピール"]}
        self.assertEqual(auto.stage_effect_risk("手札や心得の順番を入れ替えることができない", 4, sl), 0)
        self.assertEqual(auto.stage_effect_risk("確定した時、手札からランダムなフォトカードを2枚使用済みにする", 4, sl), 1)
        self.assertEqual(auto.stage_effect_risk("5枚のフォトカードを確定しなければ、パフォーマンスptには反映されません", 4, sl), 1)
        self.assertEqual(auto.stage_effect_risk("5枚のフォトカードを確定しなければ、パフォーマンスptには反映されません", 4, {"insights": ["慎重な選択"]}), 4)
        self.assertEqual(auto.stage_effect_risk("毎ターンランダムに1枚のフォトカードが選択できなくなる", 4, sl), 2)
        self.assertEqual(auto.stage_effect_risk("すべての心得を裏返して、シャッフルする", 4, sl), 3)
        self.assertEqual(auto.stage_effect_risk("すべての心得を裏返して、シャッフルする", 4, {"insights": []}), 0)
        self.assertEqual(auto.stage_effect_risk("すべての心得を裏返して、シャッフルする", 4, {"insights": ["アピールテクニック"]}), 0)
        self.assertEqual(auto.stage_effect_risk("2ターン目以降の各ターン、1枚の心得の効果が無効になる", 4, sl), 2)
        self.assertEqual(auto.stage_effect_risk("フォトカードの補充時、裏向きで配られる（変更、スキルによる追加は対象外）", 4, sl), 2)
        self.assertEqual(auto.stage_effect_risk("最初の手札が、裏向きで配られる", 4, sl), 4)
        # Insight-aware exemptions.
        self.assertEqual(auto.stage_effect_risk("変更回数が0でスタートする", 3, {"insights": ["背水の陣"]}), 0)
        self.assertEqual(auto.stage_effect_risk("変更回数が0でスタートする", 3, sl), 4)
        self.assertEqual(auto.stage_effect_risk("確定できる枚数-1", 2, {"insights": ["繋がる心"]}), 1)
        self.assertEqual(auto.stage_effect_risk("確定できる枚数-1", 2, sl), 4)
        # For a moderate effect, keep enough for a second reroll at the next observed price step.
        self.assertFalse(auto.effect_is_bad("毎ターンランダムに1枚のフォトカードが選択できなくなる", sl, season=4, exp=560, cost=400))
        self.assertFalse(auto.effect_is_bad("毎ターンランダムに1枚のフォトカードが選択できなくなる", sl, season=4, exp=800, cost=400))
        self.assertTrue(auto.effect_is_bad("毎ターンランダムに1枚のフォトカードが選択できなくなる", sl, season=4, exp=850, cost=400))
        # High-EXP mental safety keeps メンタルダメージ.
        self.assertEqual(auto.stage_effect_risk("毎ターンメンタルダメージが30発生する", 3, sl, mental=400), 0)
        self.assertEqual(auto.stage_effect_risk("毎ターンメンタルダメージが30発生する", 3, sl, mental=260), 3)

    def test_score_conflict_rerolls_or_stops_and_rechecks_new_effect(self):
        def board(effect, exp, cost, t=0):
            state = self.board(effect, exp=exp, cost=cost, season=3, t=t)
            state["session"]["insights"] = ["慎重な選択"]
            return state

        bad = "５枚 のフォトカードを確定しなければ、パフォーマンスptには反映されません"
        act, memory = settle(board(bad, 650, 300))
        self.assertEqual(act["action"], "reroll_effect")
        self.assertIn("心得最多出 3 张", act["reason"])
        # Same effect after a verified spend. Use the final 350, then stop on an unaffordable conflict.
        act, memory = settle(board(bad, 350, 350, 2), memory)
        self.assertEqual(act["action"], "reroll_effect")
        stop, _ = settle(board(bad, 0, 400, 4), memory)
        self.assertEqual((stop["kind"], stop["reason"]), ("pause", "stage:score_impossible"))
        good, _ = settle(board("確定できる枚数-1", 0, 400, 4), memory)
        self.assertEqual(good["action"], "start_stage")
        for cost in (None, 125):
            self.assertEqual(settle(board(bad, 900, cost))[0]["kind"], "pause")
        missing = board(bad, 900, 300)
        del missing["targets"]["buttons"]["reroll"]
        self.assertEqual(settle(missing)[0]["kind"], "pause")

    def test_insights_must_settle_and_forgotten_cap_does_not_stop_entry(self):
        state = self.board("ちょうど5枚", season=3, exp=100, cost=300)
        _, memory = step(state)
        state["session"].update(insights=["慎重な選択"], insight_count=1)
        self.assertEqual(step(dict(state, t=1), memory)[0]["reason"], "unstable")
        state["session"]["insight_count"] = 0
        self.assertEqual(settle(state)[0]["action"], "start_stage")

    def test_insight_combinations_change_reroll_priority(self):
        cases = [
            ("確定できる枚数-1", ["慎重な選択"], 0),
            ("確定できる枚数-2", ["繋がる心"], 4),
            ("5枚のフォトカードを確定しなければ", ["クイックアピール"], 3),
            ("毎ターン引くフォトカードは3枚になる", ["慎重な選択"], 1),
            ("毎ターン引くフォトカードは3枚になる", [], 3),
            ("変更回数が0でスタートする", ["背水の陣", "好奇心旺盛"], 3),
            ("変更回数が0でスタートする", ["背水の陣", "Grow to Glow"], 3),
            ("すべてのアルファベットカードにデバフがかかる", ["撮影OK!"], 3),
            ("すべてのアルファベットカードにデバフがかかる", ["アピールテクニック"], 0),
            ("引くフォトカードが可能な限り別々のランクになる", ["分景"], 4),
            ("引くフォトカードが可能な限り別々のランクになる", ["一対一"], 3),
            ("手札からランダムなフォトカードを2枚使用済みにする", ["憧れの背中"], 3),
            ("初期手札数-1", ["自慢の引き出し"], 1),
            ("初期手札数-1", ["ストイックスタート"], 3),
            ("選んだフォトカードと同ランクのフォトカードが強制的に選択される", ["慎重な選択"], 4),
            ("フォトカードの補充時、裏向きで配られる", ["猛烈なアピール"], 4),
            ("毎ターンランダムに1枚のフォトカードが選択できなくなる", ["猛烈なアピール"], 3),
        ]
        for text, names, level in cases:
            with self.subTest(effect=text, insights=names):
                self.assertEqual(auto.stage_effect_risk(text, session={"insights": names}), level)

    def test_last_affordable_reroll_is_reserved_for_higher_risk(self):
        effect = "フォトカードの補充時、裏向きで配られる"
        frame = self.board(effect, season=4, exp=400, cost=400)
        self.assertEqual(settle(frame)[0]["action"], "start_stage")
        frame["session"]["insights"] = ["猛烈なアピール"]
        self.assertEqual(settle(frame)[0]["action"], "reroll_effect")
        self.assertFalse(auto.effect_is_bad("初期手札数-1", season=3, exp=600, cost=300))
        self.assertTrue(auto.effect_is_bad("初期手札数-1", season=3, exp=650, cost=300))

    def test_forced_random_card_is_never_lowered(self):
        hand = [
            {"index": 0, "position": "S", "rank": 9, "selected": True, "selectable": True, "box": [195, 386, 86, 178]},
            {"index": 1, "position": "S", "rank": 8, "selected": False, "selectable": True, "box": [281, 419, 86, 178]},
        ]
        state = {
            "screen": "battle_stage",
            "session": {"stage_rules": {"effect_text": "手札からランダムにフォトカードが1枚、強制的に選ばれる"}},
            "battle": {"turn": 1, "confirm_left": 5, "change_left": 2, "hand": hand},
            "advice": {"kind": "play", "cards": [1], "role": "high_card", "expected": 100},
            "targets": {"page": "battle", "buttons": {"confirm": [465, 628, 190, 60]}},
        }
        memory = auto.new_memory()
        decision = auto.plan_battle(state, auto.options_of({}), memory)
        # Must raise index 1 directly instead of trying to lower forced index 0.
        self.assertEqual((decision["action"], decision["expect"]["index"], decision["expect"]["selected"]), ("tap_card", 1, True))
        self.assertEqual(memory["forced_cards"], [0])

        # Late pre-selection appearing on frame 2 updates forced_cards instead of lowering it.
        memory2 = auto.new_memory()
        early = dict(state, battle=dict(state["battle"], hand=[dict(hand[0], selected=False), hand[1]]))
        auto.plan_battle(early, auto.options_of({}), memory2)
        self.assertEqual(memory2["forced_cards"], [])
        auto.plan_battle(state, auto.options_of({}), memory2)
        self.assertEqual(memory2["forced_cards"], [0])

    def test_unread_unselectable_card_marked_blocked_after_two_raise_misses(self):
        hand = [
            {"index": 0, "position": "S", "rank": 9, "selected": False, "selectable": True, "box": [195, 419, 86, 178]},
            {"index": 1, "position": "S", "rank": 8, "selected": False, "selectable": True, "box": [281, 419, 86, 178]},
        ]
        state = {"screen": "battle_stage", "battle": {"turn": 1, "confirm_left": 5, "change_left": 1, "hand": hand},
                 "targets": {"page": "battle", "buttons": {}}}
        pending = {"action": "tap_card", "expect": {"screen": "battle_stage", "turn": 1, "confirm_left": 5,
                                                     "count": 2, "index": 0, "selected": True}}
        memory = auto.new_memory()
        self.assertTrue(auto._tap_missed(pending, state, memory))
        self.assertNotIn("blocked_cards", memory)
        self.assertTrue(auto._tap_missed(pending, state, memory))
        self.assertEqual(memory["blocked_cards"], [0])
        self.assertEqual(memory["blocked_turn"], ["battle_stage", None, None, 1, 5, 1, 2])
        self.assertEqual(memory["tap_misses"]["count"], 2)
        state["battle"]["change_left"] = 0
        state["battle"]["hand"][0]["rank"] = 13
        state["advice"] = {"kind": "play", "cards": [0]}
        self.assertEqual(auto.plan_battle(state, auto.options_of({}), memory)["action"], "tap_card")
        self.assertNotIn("blocked_cards", memory)
        self.assertNotIn("tap_misses", memory)

    def test_active_skill_limit_stops_opening_support_after_cap(self):
        memory = auto.new_memory()
        memory["skills_fired"] = 2
        state = {
            "screen": "battle_stage",
            "session": {"stage_rules": {"effect_text": "アクティブステージスキルが2回までしか使用できない"}},
            "advice": {"skill": {"action": "fire", "slot": 1, "tag": "+センス", "amount": 2}},
            "targets": {"loading": False},
        }
        self.assertIsNone(auto._plan_skill(state, memory, {}))
        memory["skills_fired"] = 1
        self.assertEqual(auto._plan_skill(state, memory, {})["action"], "open_support")

    def test_a_changed_effect_without_confirmed_exp_spend_is_not_repeated(self):
        decision, memory = settle(self.board())
        self.assertEqual(decision["action"], "reroll_effect")
        for frame in (self.board(t=1), self.board(effect="裏向きの別効果", t=2), self.board(effect=None, exp=900, t=3)):
            decision, memory = step(frame, memory)
            self.assertEqual((decision["kind"], decision["reason"]), ("wait", "verify:reroll_effect"))
            self.assertEqual(memory["rerolls"], 1)
        decision, memory = step(self.board(t=12), memory)
        self.assertEqual((decision["kind"], decision["reason"]), ("pause", "no_change:reroll_effect"))
        decision, _ = step(self.board(exp=900, t=13), memory)
        self.assertEqual(decision["kind"], "pause")

    def test_same_effect_is_confirmed_only_with_exact_exp_change_on_the_same_stage(self):
        decision, memory = settle(self.board())
        pending = memory["pending"]
        self.assertEqual(auto.verify(pending, self.board(exp=900)), "ok")
        self.assertEqual(auto.verify(pending, self.board(exp=899)), "fail")
        self.assertEqual(auto.verify(pending, self.board(exp=900, season=2)), "fail")
        self.assertEqual(auto.verify(pending, self.board(exp=900, season=None)), "wait")

    def test_price_and_effect_must_be_stable_before_the_spend(self):
        decision, memory = step(self.board())
        decision, memory = step(self.board(cost=150, t=1), memory)
        self.assertEqual(decision["reason"], "unstable")
        decision, memory = step(self.board(cost=150, effect="裏向きの別効果", t=2), memory)
        self.assertEqual(decision["reason"], "unstable")
        decision, _ = step(self.board(cost=150, effect="裏向きの別効果", t=3), memory)
        self.assertEqual(decision["action"], "reroll_effect")


class JishurenTests(unittest.TestCase):
    def test_inspects_every_offer_learns_the_good_one_and_quits(self):
        offers = [{"selected": True, "cost": 500}, {"selected": False, "cost": 300}]
        decision, memory = settle(jishuren_state(offers, {"name": "A", "verdict": "skip"}))
        self.assertEqual((decision["action"], decision["expect"]["index"]), ("select_offer", 1))
        offers = [{"selected": False, "cost": 500}, {"selected": True, "cost": 300}]
        state = jishuren_state(offers, {"name": "B", "verdict": "good"}, t=1.0)
        decision, memory = step(state, memory)
        decision, memory = step(dict(state, t=1.5), memory)
        self.assertEqual((decision["action"], decision["expect"]), ("learn", {"count": 0, "exp": 1200}))
        popup = {"screen": "popup", "t": 2.0, "targets": {"page": "popup", "title": "習得", "body": "心得を習得しました",
                                                           "buttons": {"close": [555, 416, 170, 55]}}}
        decision, memory = step(popup, memory)
        decision, memory = step(dict(popup, t=2.5), memory)
        self.assertEqual(decision["action"], "close_popup")
        after = jishuren_state([{"selected": False, "cost": 500}], None, exp=900, count=1, t=3.0)
        decision, memory = step(after, memory)
        decision, memory = step(dict(after, t=3.5), memory)
        self.assertEqual((decision["action"], decision["expect"]["index"]), ("select_offer", 0))
        again = jishuren_state([{"selected": True, "cost": 500}], {"name": "A", "verdict": "skip"}, exp=900, count=1, t=4.0)
        decision, memory = step(again, memory)
        decision, memory = step(dict(again, t=4.5), memory)
        # balanced: up to three reloads while 150 exp would remain
        self.assertEqual(decision["action"], "reload")
        self.assertEqual(memory["visit"]["reloads"], 1)
        shown = jishuren_state([{"selected": True, "cost": 500}], {"name": "A", "verdict": "skip"}, exp=180, count=1, t=5.0)
        decision, memory = step(shown, memory)
        self.assertEqual(memory["last_done"]["action"], "reload")
        decision, memory = step(dict(shown, t=5.5), memory)
        self.assertEqual((decision["action"], decision["reason"]), ("quit_jishuren", "无可学心得"))
        confirm = {"screen": "popup", "t": 6.0, "targets": {"page": "popup", "title": "自主練", "body": "自主練を終了してよろしいですか?",
                                                             "buttons": {"ok": [665, 416, 165, 55], "cancel": [450, 416, 165, 55]}}}
        decision, memory = step(confirm, memory)
        decision, memory = step(dict(confirm, t=6.5), memory)
        self.assertEqual((decision["action"], decision["targets"][0]), ("confirm_quit", [665, 416, 165, 55]))

    def test_safe_style_reloads_once_and_full_slots_quit(self):
        state = jishuren_state([{"selected": True, "cost": 300}], {"name": "A", "verdict": "ok"})
        decision, memory = settle(state, options={"style": "safe"})
        self.assertEqual(decision["action"], "reload")
        self.assertEqual(memory["visit"]["reloads"], 1)

    def test_full_slots_forget_the_weakest_owned_for_a_better_offer(self):
        # Full 5/5: the good offer (400) is affordable only with the refund of the weakest owned 心得 (12-18 recording:
        # 忘れる refunds at once, then 「心得を忘れました」 閉じる).
        full = lambda t, **kw: jishuren_state([{"selected": False, "cost": 400}], exp=300, count=5, t=t, **kw)
        offer = jishuren_state([{"selected": True, "cost": 400}], {"name": "B", "verdict": "full", "tier": "good"},
                               exp=300, count=5)
        decision, memory = settle(offer)
        self.assertEqual((decision["action"], decision["expect"]), ("select_owned", {"index": 0}))
        t = 1.0
        for index in range(5):
            state = full(t, learn={"name": f"O{index}", "verdict": "skip", "tier": "ok" if index == 2 else "good"})
            state["targets"].update(owned_selected=index, forget_refund=100)
            state["targets"]["buttons"]["forget"] = [33 + 112 * index, 278, 124, 52]
            decision, memory = settle(state, memory)
            t += 1.0
        self.assertEqual((decision["action"], decision["reason"]), ("select_owned", "select O2 to forget"))
        state = full(t, learn={"name": "O2", "verdict": "skip", "tier": "ok"})
        state["targets"].update(owned_selected=2, forget_refund=100)
        state["targets"]["buttons"]["forget"] = [257, 278, 124, 52]
        decision, memory = settle(state, memory)
        t += 1.0
        self.assertEqual((decision["action"], decision["reason"]), ("forget", "forget O2 (ok, +100) for B (good)"))
        self.assertEqual(decision["expect"], {"count": 5, "exp": 300})
        popup = {"screen": "popup", "t": t, "targets": {"page": "popup", "title": "忘れる", "body": "心得を忘れました",
                                                         "buttons": {"close": [555, 415, 170, 55]}}}
        decision, memory = settle(popup, memory)
        self.assertEqual((decision["action"], decision["reason"]), ("close_popup", "close 忘れる"))
        decision, memory = settle(jishuren_state([{"selected": False, "cost": 400}], exp=400, count=4, t=t + 1), memory)
        self.assertEqual((decision["action"], decision["expect"]["index"]), ("select_offer", 0))
        chosen = jishuren_state([{"selected": True, "cost": 400}], {"name": "B", "verdict": "good", "tier": "good"},
                                exp=400, count=4, t=t + 2)
        decision, memory = settle(chosen, memory)
        self.assertEqual((decision["action"], decision["reason"]), ("learn", "learn B (good) for 400"))

    def play_visit(self, offers, owned, exp, season=1, order=None, options=None):
        """A small 自主練: every planned tap is applied to it. Returns the actions as (action, name)."""
        offers, owned, taps = list(offers), list(owned), []
        shown = list(order or owned)            # what the run's record says about the held 心得
        price = {name: cost for cost, names in auto._PRICES.items() for name in names.split()}
        picked, held, memory, popup, reloads = None, None, None, None, 0
        for t in range(120):
            if popup:
                state = {"screen": "popup", "targets": {"page": "popup", "title": popup, "body": "心得を習得しました 忘れました",
                                                        "buttons": {"close": [555, 416, 170, 55]}}}
            else:
                state = jishuren_state([{"selected": i == picked, "cost": price[n]} for i, n in enumerate(offers)],
                                       exp=exp, count=len(owned), reload_cost=5000)
                state["session"].update(insights=list(shown), season=season)
                name = offers[picked] if picked is not None else owned[held] if held is not None else None
                if name:
                    state["learn"] = auto._rate(name, state["session"], {}, 5)
                if held is not None:
                    state["targets"].update(owned_selected=held, forget_refund=price[owned[held]] // 4)
                    state["targets"]["buttons"]["forget"] = [33 + 112 * held, 278, 124, 52]
            decision, memory = settle(dict(state, t=float(t)), memory, options)
            self.assertEqual(decision["kind"], "act", decision)
            action, expect = decision["action"], decision["expect"]
            if action == "close_popup":
                popup = None
                continue
            taps.append((action, offers[expect["index"]] if action == "select_offer"
                         else owned[expect["index"]] if action == "select_owned" else decision["reason"]))
            if action == "select_offer":
                picked, held = expect["index"], None
            elif action == "select_owned":
                picked, held = None, expect["index"]
            elif action == "learn":
                exp -= price[offers[picked]]
                owned.append(offers[picked])
                shown.append(offers.pop(picked))
                picked, popup = None, "習得"
            elif action == "forget":
                exp += price[owned[held]] // 4
                shown.remove(owned.pop(held))
                held, popup = None, "忘れる"
            else:
                return taps
        self.fail(taps)

    def test_learning_does_not_read_the_remaining_offers_again(self):
        taps = self.play_visit(["アピールテクニック", "ポジション：ステラ", "ポジション：星と月", "好奇心旺盛"], [], 1200)
        looks = [name for action, name in taps if action == "select_offer"]
        self.assertGreaterEqual(sum(action == "learn" for action, _ in taps), 2)
        # each of the four once, then only the one about to be learned
        self.assertLessEqual(len(looks), 4 + sum(action == "learn" for action, _ in taps))
        self.assertEqual(len(set(looks[:4])), 4)

    def test_full_set_replaces_without_reading_all_held_ones(self):
        owned = ["ポジション：星と月", "ポジション：ステラ", "ブレないテクニック", "アピールテクニック", "好奇心旺盛"]
        taps = self.play_visit(["ダブルアピール", "三重奏のシンクロ"], owned, 700)
        self.assertEqual(sum(action == "forget" for action, _ in taps), 1, taps)
        forget = next(i for i, (action, _) in enumerate(taps) if action == "forget")
        self.assertEqual(sum(action == "select_owned" for action, _ in taps), 1, taps)   # only the one given up
        self.assertIn(taps[forget - 1][1], taps[forget][1])
        self.assertIn(("learn", "learn ダブルアピール (good) for 600"), taps)

    def test_a_different_real_order_is_noticed_before_forgetting(self):
        owned = ["ポジション：星と月", "ポジション：ステラ", "ブレないテクニック", "アピールテクニック", "好奇心旺盛"]
        taps = self.play_visit(["ダブルアピール"], owned, 700, order=list(reversed(owned)))
        for before, (action, text) in zip(taps, taps[1:]):
            if action == "forget":
                self.assertEqual(before[0], "select_owned")
                self.assertIn(before[1], text)           # what is given up is what was just read

    def test_an_offer_out_of_reach_is_not_read(self):
        taps = self.play_visit(["ダブルアピール", "ブレないテクニック"], [], 250)
        self.assertNotIn(("select_offer", "ダブルアピール"), taps)

    def test_a_reload_inspects_the_new_offers_in_the_same_places(self):
        decision, memory = settle(jishuren_state([{"selected": True, "cost": 300}], {"name": "A", "verdict": "skip"}))
        self.assertEqual(decision["action"], "reload")
        decision, memory = settle(jishuren_state([{"selected": False, "cost": 300}], exp=1150, t=2.0), memory)
        self.assertEqual((decision["action"], decision["reason"]), ("select_offer", "inspect offer 0"))

    def test_full_slots_keep_an_all_good_set_and_never_forget_unknown_ones(self):
        offer = jishuren_state([{"selected": True, "cost": 300}], {"name": "B", "verdict": "full", "tier": "good"}, count=5)
        decision, memory = settle(offer)
        for index in range(5):
            state = jishuren_state([{"selected": False, "cost": 300}], {"name": f"O{index}", "verdict": "skip",
                                   "tier": "good"} if index else None, count=5, t=1.0 + index)
            state["targets"].update(owned_selected=index, forget_refund=100)
            decision, memory = settle(state, memory)
        self.assertEqual(memory["visit"]["owned"]["0"]["tier"], "unknown")
        self.assertEqual((decision["action"], decision["reason"]), ("quit_jishuren", "保留现有搭配"))
        # Nothing worth more than an "ok" slot: no 心得 is inspected and the visit reloads or quits as before.
        decision, _ = settle(jishuren_state([{"selected": True, "cost": 300}], {"name": "C", "verdict": "full", "tier": "skip"},
                                            count=5))
        self.assertEqual(decision["action"], "reload")

    def test_full_low_rank_good_set_upgrades_and_reloads_until_multiplier(self):
        # Run 2b-like 5/5 set: all verdict="good", but low-rank flat/merge without any multiplier insight.
        owned_info = [
            ("センスの急成長", 2, False),
            ("ポジション：太陽と新星", 4, False),
            ("２８３の絆", 3, False),
            ("ブレないテクニック", 2, False),
            ("重要な一歩目", 3, False),
        ]
        # A multiplier alone does not improve this set enough to justify forgetting a synergy.
        offer = jishuren_state([{"selected": True, "cost": 400}],
                               {"name": "完璧な統一感", "verdict": "full", "tier": "good", "rank": 5, "multiply": True},
                               exp=400, count=5)
        decision, memory = settle(offer)
        t = 1.0
        for index, (name, rank, mul) in enumerate(owned_info):
            st = jishuren_state([{"selected": False, "cost": 400}],
                                {"name": name, "verdict": "skip", "tier": "good", "rank": rank, "multiply": mul},
                                exp=400, count=5, t=t)
            st["targets"].update(owned_selected=index, forget_refund=100)
            st["targets"]["buttons"]["forget"] = [33 + 112 * index, 278, 124, 52]
            decision, memory = settle(st, memory)
            t += 1.0
        self.assertEqual(decision["action"], "forget")
        self.assertIn("重要な一歩目", decision["reason"])
        # Even at the same tier, a number-card synergy can improve the whole set.
        offer_weak = jishuren_state([{"selected": True, "cost": 300}],
                                    {"name": "アピールテクニック", "verdict": "full", "tier": "good", "rank": 2, "multiply": False},
                                    exp=400, count=5)
        decision, memory = settle(offer_weak)
        t = 1.0
        for index, (name, rank, mul) in enumerate(owned_info):
            st = jishuren_state([{"selected": False, "cost": 300}],
                                {"name": name, "verdict": "skip", "tier": "good", "rank": rank, "multiply": mul},
                                exp=400, count=5, t=t)
            st["targets"].update(owned_selected=index, forget_refund=100)
            decision, memory = settle(st, memory)
            t += 1.0
        self.assertEqual((decision["action"], decision["expect"]["index"]), ("select_owned", 3))

    def test_open_slot_prefers_strategic_rank_over_flat_sample_gain(self):
        # Offer 0 has higher raw sample gain (+235%, rank 3), offer 1 is core engine (rank 7, +32%).
        offers = [{"selected": False, "cost": 300}, {"selected": False, "cost": 400}]
        state = jishuren_state(offers, exp=500, count=0, t=0.0)
        decision, memory = settle(state)
        self.assertEqual((decision["action"], decision["expect"]["index"]), ("select_offer", 0))
        state0 = jishuren_state([{"selected": True, "cost": 300}, {"selected": False, "cost": 400}],
                                {"name": "天性のセンス", "verdict": "good", "tier": "good", "rank": 3, "gain": 235.2},
                                exp=500, count=0, t=1.0)
        decision, memory = settle(state0, memory)
        self.assertEqual((decision["action"], decision["expect"]["index"]), ("select_offer", 1))
        state1 = jishuren_state([{"selected": False, "cost": 300}, {"selected": True, "cost": 400}],
                                {"name": "ダブルアピール", "verdict": "good", "tier": "good", "rank": 7, "gain": 31.8},
                                exp=500, count=0, t=2.0)
        decision, memory = settle(state1, memory)
        self.assertEqual(decision["action"], "learn")
        self.assertIn("ダブルアピール", decision["reason"])

    def test_higher_tier_cannot_overrule_a_known_loss(self):
        from unittest.mock import patch
        visit = {"owned": {"0": {"tier": "ok", "rank": 1, "name": "A", "refund": 150}},
                 "verdicts": {"0": {"tier": "good", "rank": 6, "verdict": "full", "name": "B", "cost": 400}}}
        targets = {"owned_selected": 0, "buttons": {"forget": [130, 270, 126, 52]}}
        with patch("agent.core.stage283_value.gains", return_value=[(0, -22.0)]):
            self.assertIsNone(auto._plan_replace(targets, visit, 1, 300, {}))
        self.assertNotIn("reserved_offer", visit)

    def test_full_slot_core_engine_upgrades_filler_even_with_modest_gain(self):
        owned_info = [
            ("ポジション：星と月", 6, False),
            ("アピールテクニック", 5, False),
            ("ポジション：ステラ", 6, False),
            ("天性のセンス", 3, False),
            ("自慢の引き出し", 3, False),
        ]
        offer = jishuren_state([{"selected": True, "cost": 400}],
                               {"name": "完璧な統一感", "verdict": "full", "tier": "good", "rank": 6, "multiply": True},
                               exp=400, count=5, t=0.0)
        decision, memory = settle(offer)
        t = 1.0
        for index, (name, rank, mul) in enumerate(owned_info):
            st = jishuren_state([{"selected": False, "cost": 400}],
                                {"name": name, "verdict": "skip", "tier": "good", "rank": rank, "multiply": mul},
                                exp=400, count=5, t=t)
            st["targets"].update(owned_selected=index, forget_refund=100)
            st["targets"]["buttons"]["forget"] = [33 + 112 * index, 278, 124, 52]
            decision, memory = settle(st, memory)
            t += 1.0
        self.assertEqual(decision["action"], "forget")
        self.assertIn("自慢の引き出し", decision["reason"])
        # Case C: 5 slots all rank >= RANK_SETTLED (5) with a multiplier -> settles cleanly.
        strong_info = [
            ("ダブルアピール", 7, True),
            ("完璧な統一感", 6, True),
            ("ポジション：星と月", 6, False),
            ("ポジション：ステラ", 6, False),
            ("アピールテクニック", 5, False),
        ]
        offer_weak = jishuren_state([{"selected": True, "cost": 300}],
                                    {"name": "アピールテクニック", "verdict": "full", "tier": "good", "rank": 2, "multiply": False},
                                    exp=400, count=5)
        decision, memory = settle(offer_weak)
        t = 1.0
        for index, (name, rank, mul) in enumerate(strong_info):
            st = jishuren_state([{"selected": False, "cost": 300}],
                                {"name": name, "verdict": "skip", "tier": "good", "rank": rank, "multiply": mul},
                                exp=400, count=5, t=t)
            st["targets"].update(owned_selected=index, forget_refund=100)
            decision, memory = settle(st, memory)
            t += 1.0
        self.assertEqual((decision["action"], decision["reason"]), ("quit_jishuren", "保留现有搭配"))

    def test_full_slot_reload_floor_protects_exp_and_delete_coevolution(self):
        # Full 5 slots with max_refund=100, exp=400, reload_cost=200 -> 400-200+100=300 < 400 -> quit instead of burning EXP.
        owned_info = [
            ("ポジション：星と月", 6, False),
            ("アピールテクニック", 5, False),
            ("天性のセンス", 3, False),
            ("自慢の引き出し", 3, False),
            ("思い出の数々", 4, False),
        ]
        offer = jishuren_state([{"selected": True, "cost": 300}],
                               {"name": "弱点の克服", "verdict": "skip", "tier": "skip", "rank": 0, "multiply": False},
                               exp=400, count=5, t=0.0)
        offer["targets"]["reload_cost"] = 200
        memory = auto.new_memory()
        memory["visit"] = {
            "reloads": 0,
            "lineup": [[0, 910]],
            "owned_count": 5,
            "verdicts": {"0": {"verdict": "skip", "tier": "skip", "rank": 0, "multiply": False, "name": "弱点の克服", "cost": 300}},
            "owned": {str(i): {"name": name, "tier": "good", "rank": rank, "multiply": mul, "refund": 100}
                      for i, (name, rank, mul) in enumerate(owned_info)},
        }
        decision = auto.plan_jishuren(offer, auto.options_of({}), memory)
        self.assertEqual(decision["action"], "quit_jishuren")

        # Co-evolution: board_plan schedules フォトカード削除 when holding 溢れる星と月.
        bp = board("board_plan", {"plan_eigyo": [260, 220, 180, 90], "plan_add": [260, 320, 180, 90],
                                  "plan_delete": [260, 420, 180, 90], "start": [430, 525, 180, 60]}, "eigyo")
        bp["targets"].update(mental=380, exp=500)
        bp["session"].update(season=2, insight_count=5, insights=["ポジション：星と月", "溢れる星と月"])
        decision, _ = settle(bp)
        self.assertEqual((decision["action"], decision["expect"]["selected"]), ("choose_plan", "delete"))

        # card_pick_score synergies: ボーナスシナジー boosts bonus cards; 残光 boosts 4..8; もっとリトライ！ flips letters.
        base_s = {"insights": ["ポジション：星と月", "ボーナスシナジー"], "season": 3}
        self.assertGreater(
            auto.card_pick_score({"position": "S", "rank": 6, "bonus": "exp"}, base_s, "add"),
            auto.card_pick_score({"position": "S", "rank": 6, "bonus": None}, base_s, "add"),
        )
        ag_s = {"insights": ["ポジション：星と月", "残光"], "season": 3}
        self.assertGreater(
            auto.card_pick_score({"position": "S", "rank": 6, "bonus": None}, ag_s, "add"),
            auto.card_pick_score({"position": "S", "rank": 10, "bonus": None}, ag_s, "add"),
        )
        self.assertLess(auto.card_pick_score({"position": "O", "rank": 6, "bonus": None}, ag_s, "delete"), 0)
        rt_s = {"insights": ["ポジション：星と月", "もっとリトライ！"], "season": 3}
        self.assertGreater(auto.card_pick_score({"position": "S", "rank": 12, "bonus": None}, rt_s, "add"), 50)

    def test_open_slots_prefer_higher_rank_good_offer(self):
        offers = [{"selected": True, "cost": 200}, {"selected": False, "cost": 400}]
        decision, memory = settle(jishuren_state(offers, {"name": "センスの急成長", "verdict": "good", "tier": "good", "rank": 2, "multiply": False}, exp=600, count=0))
        self.assertEqual((decision["action"], decision["expect"]["index"]), ("select_offer", 1))
        offers2 = [{"selected": False, "cost": 200}, {"selected": True, "cost": 400}]
        st = jishuren_state(offers2, {"name": "完璧な統一感", "verdict": "good", "tier": "good", "rank": 5, "multiply": True}, exp=600, count=0, t=1.0)
        decision, memory = settle(st, memory)
        self.assertEqual((decision["action"], decision["reason"]), ("learn", "learn 完璧な統一感 (good) for 400"))

    def test_unaffordable_good_offer_is_not_learned_and_unknown_names_are_skipped(self):
        decision, _ = settle(jishuren_state([{"selected": True, "cost": 500}], {"name": "A", "verdict": "good"}, exp=180))
        self.assertEqual(decision["action"], "quit_jishuren")
        decision, _ = settle(jishuren_state([{"selected": True, "cost": 300}], None, exp=2000))
        self.assertEqual(decision["action"], "reload")

    def test_unknown_price_does_not_crowd_out_an_affordable_offer(self):
        first = jishuren_state([{"selected": True, "cost": None}, {"selected": False, "cost": 300}],
                               {"name": "A", "verdict": "good", "rank": 7}, exp=400)
        _, memory = settle(first)
        second = jishuren_state([{"selected": False, "cost": None}, {"selected": True, "cost": 300}],
                                {"name": "B", "verdict": "good", "rank": 4}, exp=400, t=2)
        decision, _ = settle(second, memory)
        self.assertEqual((decision["action"], decision["reason"]), ("learn", "learn B (good) for 300"))

    def test_verdicts_survive_the_selected_card_drawing_a_few_px_wider(self):
        first = jishuren_state([{"selected": True, "cost": 500}, {"selected": False, "cost": 300}], {"name": "A", "verdict": "skip"})
        decision, memory = settle(first)
        second = jishuren_state([{"selected": False, "cost": 500}, {"selected": True, "cost": 300}], {"name": "B", "verdict": "skip"},
                                exp=180, t=2.0)
        second["targets"]["offers"][0]["box"][0] += 3
        decision, memory = settle(second, memory)
        self.assertEqual(set(memory["visit"]["verdicts"]), {"0", "1"})
        self.assertEqual(decision["action"], "quit_jishuren")

    def test_quit_confirmation_needs_our_own_quit(self):
        confirm = {"screen": "popup", "targets": {"page": "popup", "title": "自主練", "body": "自主練を終了してよろしいですか?",
                                                   "buttons": {"ok": [665, 416, 165, 55]}}}
        decision, _ = settle(confirm)
        self.assertEqual((decision["kind"], decision["reason"]), ("wait", "popup:自主練"))


def board(page, buttons, selected=None, mental=470, season=1, loading=False):
    return {"screen": "week_board", "session": {"season": season, "week": 1, "multipliers": {}, "lessons": {}},
            "targets": {"page": page, "loading": loading, "buttons": buttons, "selected": selected, "mental": mental,
                        "exp": 400}}


TABS = {"tab_Vo": [280, 425, 155, 70], "tab_Da": [455, 425, 145, 70], "tab_Vi": [625, 425, 150, 70],
        "start": [430, 525, 180, 60]}
PLANS = {"plan_add": [237, 190, 120, 180], "plan_delete": [393, 190, 120, 180], "plan_eigyo": [549, 190, 122, 180],
         "plan_rest": [705, 190, 122, 180], "start": [430, 525, 180, 60]}


class BoardAndEntryTests(unittest.TestCase):
    def test_known_work_report_can_be_taken_over(self):
        popup = {"screen": "popup", "targets": {"page": "popup", "buttons": {"close": [545, 615, 190, 75]}}}
        pending = {"action": "start_plan", "expect": {}}
        self.assertEqual(auto.verify(pending, popup), "wait")
        self.assertIsNone(auto.plan_popup(popup, {}, {}))
        popup["targets"]["work_report"] = True
        self.assertEqual(auto.verify(pending, popup), "ok")
        self.assertEqual(auto.plan_popup(popup, {}, {})["action"], "close_popup")

    def test_returning_board_must_advance_before_next_action(self):
        for action, page in [("confirm_quit", "board_jishuren"), ("start_eigyo", "board_plan")]:
            pending = {"action": action, "expect": {}}
            self.assertEqual(auto.verify(pending, board(page, {})), "wait")
            self.assertEqual(auto.verify(pending, board("board_stage", {}, loading=True)), "wait")
            self.assertEqual(auto.verify(pending, board("board_stage", {})), "ok")
        report = {"screen": "popup", "targets": {"page": "popup", "buttons": {"close": [545, 615, 190, 75]}}}
        self.assertEqual(auto.verify(pending, report), "ok")
        mem = auto.new_memory()
        mem["pending"] = dict(pending, t0=0)
        _, mem = step(board("board_plan", PLANS, "eigyo"), mem)
        waiting, mem = step(board("board_plan", PLANS, "eigyo"), mem)
        self.assertEqual(waiting["kind"], "wait")
        decision, _ = settle(report, mem)
        self.assertEqual(decision["action"], "close_popup")

    def test_lesson_genre_follows_main_attribute(self):
        decision, _ = settle(board("board_lesson", TABS, "Vo"), options={"main_attr": "Da"})
        self.assertEqual((decision["action"], decision["targets"][0]), ("choose_attr", TABS["tab_Da"]))
        decision, _ = settle(board("board_lesson", TABS, "Da"), options={"main_attr": "Da"})
        self.assertEqual(decision["action"], "start_lesson")
        decision, _ = settle(board("board_lesson", TABS, "Vi"))   # 自动 without evidence keeps the game's choice
        self.assertEqual(decision["action"], "start_lesson")
        decision, _ = settle(board("board_lesson", TABS, "Vo", loading=True))
        self.assertEqual(decision["reason"], "loading")

    def test_plan_week_eigyo_above_the_rest_line_rest_below_it(self):
        decision, _ = settle(board("board_plan", PLANS, "add", mental=470))
        self.assertEqual((decision["action"], decision["targets"][0]), ("choose_plan", PLANS["plan_eigyo"]))
        decision, _ = settle(board("board_plan", PLANS, "eigyo", mental=210), options={"style": "safe"})
        self.assertEqual((decision["action"], decision["targets"][0]), ("choose_plan", PLANS["plan_rest"]))
        decision, _ = settle(board("board_plan", PLANS, "rest", mental=210), options={"style": "safe"})
        self.assertEqual((decision["action"], decision["expect"]), ("start_plan", {"plan": "rest"}))
        decision, _ = settle(board("board_plan", PLANS, "eigyo", mental=210))
        self.assertEqual(decision["action"], "start_plan")

    def test_eigyo_takes_the_most_experience_that_keeps_mental_above_the_line(self):
        cards = [{"index": 0, "name": "ミニライブ", "cost": 10, "exp": 200, "box": [70, 215, 330, 255], "selected": True},
                 {"index": 1, "name": "TV出演", "cost": 25, "exp": 300, "box": [455, 215, 325, 255], "selected": False},
                 {"index": 2, "name": "雑誌インタビュー", "cost": 50, "exp": 400, "box": [835, 215, 325, 255], "selected": False}]
        state = {"screen": "unknown", "targets": {"page": "eigyo_select", "loading": False, "eigyo": cards, "selected": 0,
                                                   "mental": 240, "buttons": {"go": [625, 630, 180, 60]}}}
        decision, _ = settle(state)
        self.assertEqual((decision["action"], decision["expect"]["selected"]), ("choose_eigyo", 1))
        state["targets"]["mental"] = 470
        decision, _ = settle(state)
        self.assertEqual(decision["expect"]["selected"], 2)

    def test_season_three_plays_by_default_and_card_pick_waits_without_cards(self):
        decision, _ = settle(board("board_lesson", TABS, "Vo", season=3))   # S3/S4 play by default
        self.assertEqual(decision["action"], "start_lesson")
        decision, _ = settle(board("board_lesson", TABS, "Vo", season=3), options={"allow_unsampled": False})
        self.assertEqual(decision["reason"], "no_sample:season3_4")
        decision, _ = settle({"screen": "card_pick", "targets": {"page": "card_pick", "buttons": {}}})
        self.assertEqual((decision["kind"], decision["reason"]), ("wait", "readings:card_pick"))

    def test_photo_pick_recognises_rank_retrigger_and_retained_cards(self):
        def score(rank, name, mode="add"):
            return auto.card_pick_score({"position": "S", "rank": rank}, {"insights": [name]}, mode)
        self.assertGreater(score(8, "残光"), score(9, "残光"))
        self.assertGreater(score(2, "２８３の絆"), score(10, "２８３の絆"))
        self.assertLess(score(13, "憧れの背中", "delete"), score(11, "憧れの背中", "delete"))

    def test_card_pick_add_selects_in_family_bonus_numbers_then_confirms(self):
        def cp_card(i, pos, rank, bonus=None, selected=False):
            return {"index": i, "position": pos, "rank": rank, "bonus": bonus, "selected": selected,
                    "box": [276 + (i % 5) * 157, 176 + (i // 5) * 202, 90, 100]}
        cards = [
            cp_card(0, "S", 6, "exp"), cp_card(1, "S", 5), cp_card(2, "L", 6, "exp"),
            cp_card(3, "O", 12, "technique"), cp_card(4, "O", 9),
            cp_card(5, "O", 8), cp_card(6, "O", 4), cp_card(7, "N", 12),
            cp_card(8, "N", 9, "sense"), cp_card(9, "N", 8, "sense"),
        ]
        state = {"screen": "card_pick", "session": {"season": 2, "insights": ["ポジション：星と月"]},
                 "targets": {"page": "card_pick", "mode": "add", "max_select": 2, "cards": cards,
                             "buttons": {"cancel": [432, 622, 178, 70]}}}
        decision, mem = settle(state)
        self.assertEqual((decision["action"], decision["expect"]), ("pick_card", {"index": 0, "selected": True}))
        cards[0]["selected"] = True
        decision, mem = step(state, mem)  # verifies pick 0 (stable=1 -> wait unstable)
        decision, mem = step(state, mem)  # stable=2 -> pick 2
        self.assertEqual((decision["action"], decision["expect"]), ("pick_card", {"index": 2, "selected": True}))
        cards[2]["selected"] = True
        state["targets"]["buttons"]["confirm"] = [632, 622, 223, 70]
        decision, mem = step(state, mem)  # verifies pick 2 (stable=1 -> wait unstable)
        decision, mem = step(state, mem)  # stable=2 -> confirm
        self.assertEqual(decision["action"], "confirm_card_pick")

    def test_card_pick_delete_removes_plain_off_family_and_letter_cards(self):
        def cp_card(i, pos, rank, bonus=None, selected=False):
            return {"index": i, "position": pos, "rank": rank, "bonus": bonus, "selected": selected,
                    "box": [276 + (i % 5) * 157, 176 + (i // 5) * 202, 90, 100]}
        cards = [
            cp_card(0, "S", 6, "exp"), cp_card(1, "S", 5), cp_card(2, "L", 6),
            cp_card(3, "O", 12), cp_card(4, "O", 9),
            cp_card(5, "O", 8), cp_card(6, "O", 4), cp_card(7, "N", 12, "retrigger"),
            cp_card(8, "N", 9), cp_card(9, "N", 8),
        ]
        state = {"screen": "card_pick", "session": {"season": 2, "insights": ["ポジション：星と月"]},
                 "targets": {"page": "card_pick", "mode": "delete", "max_select": 2, "cards": cards,
                             "buttons": {"cancel": [432, 622, 178, 70], "confirm": [632, 622, 223, 70]}}}
        decision, mem = settle(state)
        self.assertEqual(decision["action"], "pick_card")
        # O12 (off-family face card: +80) beats O4 (off-family low: +65) and N12+retrigger (protected: -60)
        self.assertEqual(decision["expect"]["index"], 3)
        cards[3]["selected"] = True
        decision, mem = step(state, mem)  # verifies pick 3 (stable=1 -> wait unstable)
        decision, mem = step(state, mem)  # stable=2 -> pick 6
        self.assertEqual((decision["action"], decision["expect"]["index"]), ("pick_card", 6))

    def test_board_plan_schedules_card_add_once_per_season_when_family_locked(self):
        plan_btns = {"plan_add": [237, 190, 120, 180], "plan_delete": [393, 190, 120, 180],
                     "plan_eigyo": [549, 190, 122, 180], "plan_rest": [705, 190, 122, 180],
                     "start": [430, 525, 180, 60]}
        st = board("board_plan", plan_btns, "eigyo", season=2, mental=400)
        st["targets"]["exp"] = 700
        st["session"].update(insights=["ポジション：星と月"], insight_count=4)
        decision, mem = settle(st)
        self.assertEqual((decision["action"], decision["expect"]["selected"]), ("choose_plan", "add"))
        st["targets"]["selected"] = "add"
        decision, mem = settle(st, mem)
        self.assertEqual((decision["action"], decision["expect"]["plan"], mem["card_add_season"]), ("start_plan", "add", 2))
        # Second visit in same season returns to eigyo (after start_plan completed)
        st2 = board("board_plan", plan_btns, "eigyo", season=2, mental=400)
        st2["targets"]["exp"] = 700
        st2["session"].update(insights=["ポジション：星と月"], insight_count=4)
        mem["pending"] = None
        mem["stable"] = 0
        mem["last_sig"] = None
        decision2, _ = settle(st2, mem)
        self.assertEqual(decision2["action"], "start_plan")
        self.assertNotEqual(decision2["expect"].get("plan"), "add")

    def test_cards_are_added_in_the_only_free_week_before_the_last_stage(self):
        def plan(week=1, exp=700, count=4, mental=400, **memory):
            st = board("board_plan", PLANS, "eigyo", season=4, mental=mental)
            st["targets"]["exp"] = exp
            st["session"].update(week=week, insights=["ポジション：星と月"], insight_count=count)
            return auto.plan_board(st, auto.options_of({}), memory)
        self.assertEqual(plan()["expect"]["selected"], "add")
        for other in (plan(week=2), plan(week=None), plan(exp=599), plan(count=3), plan(card_add_season=4)):
            self.assertEqual((other["action"], other["expect"].get("plan")), ("start_plan", None))    # 営業
        self.assertEqual(plan(mental=100)["expect"]["selected"], "rest")

    def test_entry_reaches_the_stamina_dialog_only_through_our_own_steps(self):
        units = {f"unit_{n}": [20 + 112 * (n - 1), 85, 110, 40] for n in range(1, 11)}
        units["decide"] = [1100, 640, 160, 50]
        decision, memory = settle({"screen": "formation", "targets": {"page": "unit_select", "buttons": units, "selected": 1}},
                                  options={"unit_slot": 3})
        self.assertEqual((decision["action"], decision["targets"][0]), ("choose_unit", units["unit_3"]))
        route = {"screen": "unknown", "targets": {"page": "stage_route", "buttons": {"decide": [655, 605, 185, 60]}, "selected": 0}}
        decision, memory = settle(route)
        self.assertEqual(decision["action"], "decide_route")
        dialog = {"screen": "popup", "targets": {"page": "popup", "title": "使用確認",
                                                  "body": "スタミナを消費してプロデュースを開始しますか?",
                                                  "stamina": {"before": 300, "after": 270},
                                                  "buttons": {"start": [655, 490, 185, 70]}}}
        decision, memory = step(dialog, memory)
        decision, memory = step(dialog, memory)
        self.assertEqual((decision["action"], memory["runs_started"]), ("start_produce", 1))
        decision, memory = step({"screen": "popup", "targets": {"page": "popup", "buttons": {}}, "t": 70.0}, memory)
        self.assertEqual((decision["kind"], decision["reason"]), ("pause", "uncertain:start_produce"))
        wrong = copy.deepcopy(dialog)
        wrong["targets"]["stamina"]["after"] = 250
        memory = auto.new_memory()
        memory["last_done"] = {"action": "decide_route"}
        decision, _ = settle(wrong, memory)
        self.assertEqual(decision["reason"], "stamina:amount")
        decision, _ = settle(dialog)   # not opened by our 決定
        self.assertEqual(decision["reason"], "stamina:unexpected_dialog")
        memory["runs_started"] = 1
        decision, _ = settle(dialog, memory)
        self.assertEqual(decision["reason"], "done:runs")

    ROUTES = {(0, 0): "変更回数が0でスタートする", (1, 0): "確定回数-1", (0, 1): "20枚のフォトカードを手札にし、それ以降フォトライブラリーから引くことはできない",
              (2, 1): "初期手札数-2", (1, 2): "20枚のフォトカードを手札にし、それ以降フォトライブラリーから引くことはできない",
              (2, 2): "毎ターン、ステラから得られるテクニックが減少"}

    def play_routes(self, effects, dead=(), option=4):
        """Taps on ステージ内容選択 until 決定; ``dead`` cells never get the outline."""
        chosen, outlined, memory, taps = 0, (0, 3), None, []
        t = 0.0
        while t < 200:
            t += 1.0
            cells = [{"col": c, "row": r, "box": [371 + 253 * c, 192 + 73 * r, 186, 45], "random": (c, r) not in effects,
                      "selected": (c, r) == outlined} for r in range(4) for c in range(3)]
            state = {"screen": "unknown", "t": t, "session": {},
                     "targets": {"page": "stage_route", "selected": chosen, "route_cells": cells,
                                 "route_detail": effects.get(outlined, "ステージ開始時に公開されます"),
                                 "buttons": {"decide": [655, 605, 185, 60], **{f"route_{i}": [350 + 250 * (i - 1), 105, 230, 55]
                                                                                for i in (1, 2, 3)}}}}
            decision, memory = step(state, memory, {"stage_route": option})
            self.assertNotEqual(decision["kind"], "pause", decision)
            if decision["kind"] != "act":
                continue
            taps.append(decision["reason"])
            if decision["action"] == "route_cell":
                cell = tuple(decision["expect"]["cell"])
                outlined = outlined if cell in dead else cell
            elif decision["action"] == "choose_route":
                chosen = decision["expect"]["selected"]
            else:
                self.assertEqual(decision["action"], "decide_route")
                return chosen, taps
        self.fail(taps)

    def test_least_risk_route_reads_every_shown_effect_once(self):
        chosen, taps = self.play_routes(self.ROUTES)
        self.assertEqual((chosen, len(taps)), (2, len(self.ROUTES) + 2))
        # the game's own route is kept without a look unless asked, and when every season is ランダム
        self.assertEqual((self.play_routes(self.ROUTES, option=0)[0], len(self.play_routes(self.ROUTES, option=0)[1])), (0, 1))
        self.assertEqual(self.play_routes({}), (0, [self.play_routes({})[1][0]]))

    def test_a_route_cell_that_never_answers_does_not_stop_the_run(self):
        chosen, taps = self.play_routes(self.ROUTES, dead={(0, 0), (2, 1)})
        self.assertEqual(sum("シーズン" in tap for tap in taps), len(self.ROUTES))
        self.assertIn(chosen, (0, 1, 2))

    def test_insight_order_is_dragged_step_by_step_and_given_up(self):
        def state(order, t, page=None):
            out = battle_state(t=t)
            out["battle"].update(insight_order_read=True)
            out["session"].update(insights=list(order), insight_order={"recommended": ["C", "A", "D", "B"],
                                                                      "changed": order != ["C", "A", "D", "B"], "fixed": False})
            return out
        order, memory, moves, t = ["A", "B", "C", "D"], None, [], 0.0
        while t < 60:
            t += 1.0
            decision, memory = step(state(order, t), memory)
            if decision["kind"] == "act":
                if decision["action"] != "drag_insight":
                    break
                moves.append((decision["expect"]["name"], decision["expect"]["to"]))
                order.insert(decision["expect"]["to"], order.pop(decision["expect"]["from"]))
        self.assertEqual((order, moves, decision["action"]), (["C", "A", "D", "B"], [("C", 0), ("D", 2)], "tap_card"))
        # nothing moves: two tries, then the cards are played
        memory, drags, t = None, 0, 0.0
        while t < 60:
            t += 1.0
            decision, memory = step(state(["A", "B", "C", "D"], t), memory)
            if decision.get("action") == "tap_card":
                break
            drags += decision.get("action") == "drag_insight"
        self.assertEqual((drags, decision["action"]), (auto.MAX_ORDER_FAILS, "tap_card"))
        self.assertEqual(settle(state(["A", "B", "C", "D"], 0.0))[0]["action"], "drag_insight")      # no switch

    def test_unknown_and_unrecognised_popups_never_act(self):
        for state in ({"screen": "unknown", "targets": {"page": None, "buttons": {}}},
                      {"screen": "popup", "targets": {"page": "popup", "title": "ユニット詳細", "buttons": {"close": [555, 416, 170, 55]}}},
                      {"screen": "popup", "targets": {"page": "popup", "title": None, "buttons": {"close": [545, 615, 190, 75]}}}):
            decision, memory = settle(state)
            self.assertEqual(decision["kind"], "wait")
            decision, _ = step(dict(state, t=100.0), dict(memory, frame=0))
            self.assertEqual(decision["kind"], "pause")

    def test_error_popup_reloads_non_spending_pending_up_to_limit(self):
        err = {"screen": "popup", "t": 1.0,
               "targets": {"page": "popup", "title": "エラー", "buttons": {"reload": [555, 470, 170, 78]}}}
        memory = auto.new_memory()
        memory["pending"] = {"action": "confirm", "expect": {"turn": 3, "confirm_left": 3}, "t0": 0.0}
        decision, memory = step(err, memory)
        self.assertIsNone(memory["pending"])
        self.assertEqual(decision["kind"], "wait")  # waits for two stable frames
        decision, memory = step(dict(err, t=1.5), memory)
        self.assertEqual((decision["kind"], decision["action"]), ("act", "error_reload"))
        self.assertEqual(memory["error_reloads"], 1)
        # Once popup clears, error_reload is verified OK.
        cleared = {"screen": "battle_stage", "t": 3.0, "targets": {"page": "battle", "buttons": {}}}
        self.assertEqual(auto.verify(memory["pending"], cleared), "ok")
        decision, memory = step(cleared, memory)
        self.assertIsNone(memory["pending"])
        # Repeat reloads cap at MAX_ERROR_RELOADS.
        for n in range(2, auto.MAX_ERROR_RELOADS + 1):
            t_base = n * 10.0
            decision, memory = settle(dict(err, t=t_base), memory)
            self.assertEqual((decision["kind"], decision["action"]), ("act", "error_reload"))
            self.assertEqual(memory["error_reloads"], n)
            decision, memory = step(dict(cleared, t=t_base + 2.0), memory)
            self.assertIsNone(memory["pending"])
        decision, memory = settle(dict(err, t=40.0), memory)
        self.assertEqual((decision["kind"], decision["reason"]), ("pause", "error_reload:limit"))

    def test_error_popup_never_reloads_after_uncertain_start_produce(self):
        err = {"screen": "popup", "t": 100.0,
               "targets": {"page": "popup", "title": "エラー", "buttons": {"reload": [555, 470, 170, 78]}}}
        memory = auto.new_memory()
        memory["pending"] = {"action": "start_produce", "expect": {}, "t0": 0.0}
        decision, memory = step(err, memory)
        self.assertEqual((decision["kind"], decision["reason"]), ("pause", "uncertain:start_produce"))
        self.assertEqual(memory.get("error_reloads", 0), 0)

    def test_unit_main_attr_and_suit_debuff_reroll(self):
        # main_attr prefers the formation's highest 補正値 when set to auto.
        b = board("board_lesson", TABS, "Da")
        b["session"]["unit"] = {
            "main_attr": "Vo",
            "mental_supports": 3,
            "slots": {
                "S": {"idols": ["月岡恋鐘", "恋鐘"], "tag": "メンタル", "bonus": {"Vo": 16, "Da": 4, "Vi": 4}},
                "L": {"idols": ["市川雛菜", "雛菜"], "tag": "メンタル", "bonus": {"Vo": 16, "Da": 4, "Vi": 4}},
                "O": {"idols": ["幽谷霧子", "霧子"], "tag": "メンタル", "bonus": {"Vo": 12, "Da": 3, "Vi": 3}},
                "N": {"idols": ["緋田美琴", "美琴"], "tag": "+センス", "bonus": {"Vo": 12, "Da": 3, "Vi": 3}},
            },
            "total_bonus": {"Vo": 68, "Da": 20, "Vi": 20},
        }
        decision, _ = settle(b)
        self.assertEqual((decision["action"], decision["targets"][0]), ("choose_attr", TABS["tab_Vo"]))
        # Dynamic rest floor with >= 3 mental supports in S1–S2 drops from 200 to 150.
        self.assertEqual(auto.rest_floor(auto.options_of({}), 1, b["session"]), 150)
        self.assertEqual(auto.rest_floor(auto.options_of({}), 3, b["session"]), 300)
        # Active SL family triggers reroll on 雛菜/ルーナ debuff, NOT on 霧子 debuff.
        sl_session = {"insights": ["ポジション：星と月"], "unit": b["session"]["unit"]}
        self.assertTrue(auto.effect_is_bad("すべての雛菜を含むフォトカードにデバフがかかる", sl_session))
        self.assertTrue(auto.effect_is_bad("ルーナから得られるテクニックが減少していく", sl_session))
        self.assertFalse(auto.effect_is_bad("すべての霧子を含むフォトカードにデバフがかかる", sl_session))
        self.assertTrue(auto.effect_is_bad("引くフォトカードが可能な限り別々のポジションになる", sl_session))

    def test_card_plan_confirm_dialog_and_wide_title_band(self):
        import numpy as np
        from agent.core import stage283_exec as ex, stage283_read as sr

        frame = np.full((720, 1280, 3), 240, dtype=np.uint8)
        frame[168:228, 336:944] = (154, 192, 234)
        # Simulate a long 9–10 char white title dropping blue fraction in the text rows to ~0.48.
        frame[188:214, 480:678] = (255, 255, 255)
        self.assertEqual(sr.dialog_title_band(frame), (168, 228))

        for title, body in (("フォトカード追加確認", "フォトライブラリーにフォトカードを追加できます フォトカードを追加しますか?"),
                            ("フォトカード削除確認", "フォトカードを削除しますか?")):
            dlg = {"screen": "popup", "t": 10.0,
                   "targets": {"page": "popup", "title": title, "body": body,
                               "buttons": {"ok": [665, 460, 165, 58], "cancel": [435, 448, 195, 82]}}}
            decision, memory = settle(dlg)
            self.assertEqual((decision["kind"], decision["action"]), ("act", "confirm_card_plan"))
            slot = ex.choose_slot(decision["action"], decision["targets"][0])
            self.assertIsNotNone(slot)
            self.assertEqual(slot.id, "stage283-popup-card-plan-ok")
            decision, memory = step(dict(dlg, t=12.0), memory)
            self.assertEqual((decision["kind"], decision["reason"]), ("wait", "verify:confirm_card_plan"))
            decision, memory = step({"screen": "card_pick", "t": 13.0, "targets": {"page": "card_pick"}}, memory)
            self.assertIsNone(memory["pending"])

    def test_unselectable_overlay_requires_dark_desaturated_body_and_ocr(self):
        import numpy as np
        from agent.core import stage283_read as sr

        frame = np.full((720, 1280, 3), 240, dtype=np.uint8)
        frame[420 + 45:420 + 115, 452 + 4:452 + 84] = (88, 88, 88)
        self.assertTrue(sr._unselectable_overlay(frame, lambda _: [("選択不", 0.99)], 452, 420, 103.0, 86))
        self.assertFalse(sr._unselectable_overlay(frame, lambda _: [("選択不", 0.99)], 452, 420, 240.0, 86))
        self.assertFalse(sr._unselectable_overlay(frame, lambda _: [("美", 0.2)], 452, 420, 103.0, 86))

    def test_options_are_validated(self):
        self.assertEqual(auto.options_of({"unit_slot": 11, "style": "x", "main_attr": "Vi", "runs": 9})["unit_slot"], 1)
        opts = auto.options_of({"unit_slot": 10, "style": "bold", "main_attr": "Vi", "goal": "success",
                                "stage_route": 2, "end_groups": [3, 1, 3, 9], "team_source": "auto"})
        self.assertEqual((opts["unit_slot"], opts["style"], opts["main_attr"], opts["goal"], opts["runs"]),
                         (10, "bold", "Vi", "success", 1))
        self.assertEqual((opts["stage_route"], opts["end_groups"], opts["team_source"]), (2, [1, 3], "auto"))
        bad = auto.options_of({"stage_route": 5, "end_groups": "1", "team_source": "invalid"})
        self.assertEqual((bad["stage_route"], bad["end_groups"], bad["team_source"]), (0, [], "unit"))

    def test_stage_route_selection_and_default(self):
        route = {"screen": "unknown", "t": 1.0,
                 "targets": {"page": "stage_route", "selected": 0,
                             "buttons": {"decide": [655, 605, 185, 60],
                                         "route_1": [350, 105, 230, 55],
                                         "route_2": [600, 105, 230, 55],
                                         "route_3": [860, 105, 230, 55]}}}
        decision, _ = settle(route, options={"stage_route": 0})
        self.assertEqual(decision["action"], "decide_route")
        decision, memory = settle(route, options={"stage_route": 2})
        self.assertEqual((decision["kind"], decision["action"]), ("act", "choose_route"))
        self.assertEqual(decision["expect"], {"page": "stage_route", "selected": 1})
        picked = {"screen": "unknown", "t": 2.0,
                  "targets": {"page": "stage_route", "selected": 1, "buttons": route["targets"]["buttons"]}}
        decision, memory = step(picked, memory, options={"stage_route": 2})
        self.assertEqual(decision["kind"], "wait")
        decision, _ = step(dict(picked, t=2.5), memory, options={"stage_route": 2})
        self.assertEqual(decision["action"], "decide_route")

    def test_run_end_ticks_requested_groups_before_ok(self):
        def end_state(checked, t):
            return {"screen": "unknown", "t": t,
                    "targets": {"page": "run_end", "groups_checked": dict(checked),
                                "buttons": {"ok": [1085, 630, 180, 75],
                                            "group_1": [519, 28, 43, 44],
                                            "group_2": [668, 28, 44, 44],
                                            "group_3": [817, 28, 43, 44]}}}
        decision, _ = settle(end_state({"1": False, "2": False, "3": False}, 1.0), options={"end_groups": []})
        self.assertEqual(decision["action"], "end_ok")

        decision, memory = settle(end_state({"1": False, "2": False, "3": False}, 1.0), options={"end_groups": [1, 3]})
        self.assertEqual((decision["action"], decision["expect"]), ("toggle_group", {"group": 1, "checked": True}))
        decision, memory = step(end_state({"1": True, "2": False, "3": False}, 2.0), memory, options={"end_groups": [1, 3]})
        self.assertIsNone(memory["pending"])
        decision, memory = step(end_state({"1": True, "2": False, "3": False}, 2.5), memory, options={"end_groups": [1, 3]})
        self.assertEqual((decision["action"], decision["expect"]), ("toggle_group", {"group": 3, "checked": True}))
        decision, memory = step(end_state({"1": True, "2": False, "3": True}, 3.5), memory, options={"end_groups": [1, 3]})
        self.assertIsNone(memory["pending"])
        decision, _ = step(end_state({"1": True, "2": False, "3": True}, 4.0), memory, options={"end_groups": [1, 3]})
        self.assertEqual(decision["action"], "end_ok")

    def test_run_end_real_frame_groups_detected(self):
        end_frame = ROOT / "dev_assets" / "private" / "stage283" / "auto-runs" / "20261219T211504-05bb2b5a8f2e-stuck_button_end_ok.png"
        model = private_dir("models/ppocr_v6_small")
        if not end_frame.is_file() or model is None or not (model / "rec.onnx").is_file():
            self.skipTest("private run_end frame or OCR model not available")
        import numpy as np
        from PIL import Image
        from agent.core import stage283_auto_read as ar, stage283_exec as ex
        sys.path.insert(0, str(ROOT / "tools"))
        from tools import stage283_watch_worker as worker

        read = worker.CachedReader(worker.maa_line_reader(model))
        with Image.open(end_frame) as im:
            frame = np.asarray(im.convert("RGB"))
        targets = ar.read_targets(frame, read, {"screen": "unknown"})
        self.assertEqual(targets["page"], "run_end")
        self.assertEqual(targets["groups_checked"], {"1": False, "2": False, "3": False})
        decision, _ = settle({"screen": "unknown", "t": 1.0, "targets": targets}, options={"end_groups": [2]})
        self.assertEqual((decision["kind"], decision["action"]), ("act", "toggle_group"))
        slot = ex.choose_slot(decision["action"], decision["targets"][0])
        self.assertIsNotNone(slot)
        self.assertEqual(slot.id, "stage283-end-group2")


class StageSelectTests(unittest.TestCase):
    """ステージ選択 with a limited event stage next to the ordinary one."""

    def turn(self, kinds, shown, event, limit=12):
        """Play the page with ``kinds[n-1]`` the stage on page n until 次へ; the pages visited."""
        memory, t, pages = None, 0.0, [shown]
        for _ in range(limit * 3):
            t += 1.0
            buttons = {"next": [1100, 640, 160, 50]}
            if shown < len(kinds):
                buttons["stage_page_next"] = [945, 335, 30, 40]
            if shown > 1:
                buttons["stage_page_prev"] = [300, 335, 30, 40]
            page = (shown, len(kinds)) if len(kinds) > 1 else None
            state = {"screen": "entry", "t": t, "session": {},
                     "targets": {"page": "stage_select", "buttons": buttons,
                                 "stage": {"page": page, "kind": kinds[shown - 1], "insight": None}}}
            decision, memory = step(state, memory, {"stage_event": event})
            if decision["kind"] != "act":
                continue
            if decision["action"] == "entry_next":
                return pages
            self.assertEqual(decision["action"], "stage_page")
            shown = decision["expect"]["shown"]
            pages.append(shown)
        self.fail(pages)

    def test_the_wanted_stage_is_turned_to_from_either_page(self):
        two = ["normal", "event"]
        self.assertEqual(self.turn(two, 1, True), [1, 2])
        self.assertEqual(self.turn(two, 2, True), [2])
        self.assertEqual(self.turn(two, 1, False), [1])
        self.assertEqual(self.turn(two, 2, False), [2, 1])      # the game keeps the stage of the last run
        self.assertEqual(self.turn(["normal", "event", "normal"], 1, True), [1, 2])

    def test_without_an_event_stage_the_ordinary_one_is_taken(self):
        self.assertEqual(self.turn(["normal"], 1, True), [1])
        self.assertEqual(self.turn(["normal", "normal"], 1, True)[-1:], [2])

    def test_an_unread_page_does_not_start_the_other_stage(self):
        for stage, event in (({"page": (1, 2), "kind": None}, False), ({"page": None, "kind": "event"}, False)):
            state = {"screen": "entry", "session": {}, "targets": {
                "page": "stage_select", "buttons": {"next": [1100, 640, 160, 50]}, "stage": stage}}
            memory = None
            for i in range(12):
                decision, memory = step(dict(state, t=float(i)), memory, {"stage_event": event})
                self.assertEqual(decision["kind"], "wait", (stage, i))

    def test_the_real_pages(self):
        folder, model = ROOT / "dev_assets" / "private" / "stage283" / "stage-select", private_dir("models/ppocr_v6_small")
        if not (folder / "event.png").is_file() or model is None or not (model / "rec.onnx").is_file():
            self.skipTest("private ステージ選択 frames or OCR model not available")
        import tempfile

        import numpy as np
        from PIL import Image
        from agent.core import stage283_auto_read as ar, stage283_effects, stage283_exec as ex
        from agent.core.stage283_session import SessionStore
        sys.path.insert(0, str(ROOT / "tools"))
        from tools import stage283_watch_worker as worker

        read = worker.CachedReader(worker.maa_line_reader(model))
        want = {"plain": ((1, 2), "normal", None), "event": ((2, 2), "event", "繋がる心")}
        with tempfile.TemporaryDirectory() as tmp:
            watcher = worker.Watcher(read, SessionStore(Path(tmp) / "session.json"), stage283_effects.load_catalog())
            for name in ("plain", "event", "unit", "plain", "unit"):
                with Image.open(folder / f"{name}.png") as im:
                    frame = np.asarray(im.convert("RGB"))
                state = watcher.state(frame)
                targets = ar.read_targets(frame, read, state)
                if name == "unit":      # the run starts with the 心得 of the stage chosen before
                    self.assertEqual(state["session"]["insights"], started)
                    continue
                stage = targets["stage"]
                self.assertEqual((stage["page"], stage["kind"]), want[name][:2])
                started = [want[name][2]] if want[name][2] else []
                for event in (False, True):
                    decision, _ = settle(dict(state, targets=targets, t=1.0), options={"stage_event": event})
                    self.assertEqual(decision["action"], "entry_next" if event == (name == "event") else "stage_page")
                    self.assertIsNotNone(ex.choose_slot(decision["action"], decision["targets"][0]))


class SixInsightTests(unittest.TestCase):
    """The event stage starts with a 心得 that cannot be forgotten and has six slots (live 2027-01-02)."""

    def test_the_locked_one_is_never_opened_or_forgotten(self):
        def first_look(locked):
            # Names unread after a resume: the held cards are looked at one by one.
            offer = jishuren_state([{"selected": True, "cost": 400}],
                                   {"name": "複雑なテクニック", "verdict": "full", "tier": "good", "rank": 7, "multiply": True},
                                   exp=500, count=6, slots=6)
            offer["targets"]["owned_locked"] = locked
            decision, _ = settle(offer)
            return decision["action"], decision["expect"].get("index")

        self.assertEqual(first_look([]), ("select_owned", 0))
        self.assertEqual(first_look([0]), ("select_owned", 1))

    def test_native_page_of_six(self):
        folder = ROOT / "dev_assets" / "private" / "stage283" / "six-insights"
        model = private_dir("models/ppocr_v6_small")
        if not (folder / "sixth.png").is_file() or model is None or not (model / "rec.onnx").is_file():
            self.skipTest("private 自主練 frames or OCR model not available")
        import numpy as np
        from PIL import Image
        from agent.core import stage283_auto_read as ar, stage283_exec as ex, stage283_read
        from tools import stage283_watch_worker as worker

        read = worker.CachedReader(worker.maa_line_reader(model))
        for name, selected in (("locked", None), ("sixth", 5)):
            with Image.open(folder / f"{name}.png") as im:
                frame = np.asarray(im.convert("RGB"))
            got = stage283_read.read_jishuren(frame, read)
            self.assertEqual((got["insight_count"], got["insight_max"]), (6, 6))
            targets = ar.read_targets(frame, read, {"screen": "jishuren"})
            self.assertEqual((targets["owned_locked"], targets["owned_selected"]), ([0], selected))
        self.assertEqual(targets["forget_refund"], 100)
        self.assertEqual(ex.choose_slot("forget", targets["buttons"]["forget"]).name, "Jishuren.Forget6")
        self.assertEqual(ex.choose_slot("select_owned", auto.owned_target(5)).name, "Jishuren.Owned6")


class SelectionMarkTests(unittest.TestCase):
    """The chosen lesson / plan / 営業 is read from its tick or frame line. Labels and artwork may be pink themselves."""

    PINK = (240, 60, 130)

    def page(self, texts, painted):
        import numpy as np
        from agent.core import stage283_auto_read as ar

        frame = np.full((720, 1280, 3), 235, np.uint8)
        for x0, y0, x1, y1 in painted:
            frame[y0:y1, x0:x1] = self.PINK
        with mock.patch.object(ar, "text", lambda _read, _frame, box, *_a, **_k: texts.get(tuple(box), "")):
            return ar.read_targets(frame, lambda _crop: [], {"screen": texts["screen"]})

    def test_a_pink_label_is_not_the_chosen_lesson(self):
        from agent.core import stage283_auto_read as ar

        texts = {"screen": "week_board", ar.BOX_BOARD_TITLE: "レッスン", ar.BOX_BOARD_CENTRE: "レッスン開始",
                 **{(b[0] + 5, b[1] + 25, b[2] - 5, b[3] - 5): a + "." for a, b in ar.LESSON_TABS.items()}}
        labels = [(b[0] + 50, b[1] + 40, b[0] + 120, b[1] + 70) for b in ar.LESSON_TABS.values()]
        for attr, box in ar.LESSON_TICKS.items():
            targets = self.page(texts, [*labels, box])
            self.assertEqual(targets["selected"], attr)
            decision, _ = settle({"screen": "week_board", "t": 1.0, "targets": targets}, options={"main_attr": attr})
            self.assertEqual(decision["action"], "start_lesson", attr)
        self.assertIsNone(self.page(texts, labels)["selected"])                    # no tick yet: nothing is chosen
        unread = {k: v for k, v in texts.items() if v != "Vi."}                     # one label unread: the tick is enough
        self.assertEqual(self.page(unread, [ar.LESSON_TICKS["Da"]])["selected"], "Da")
        self.assertNotIn("tab_Da", self.page(unread, [])["buttons"])

    def test_pink_artwork_is_not_the_chosen_plan_or_eigyo(self):
        from agent.core import stage283_auto_read as ar

        plans = {"screen": "week_board", ar.BOX_BOARD_TITLE: "予定を選択",
                 **{ar.PLAN_LABELS[k]: ar.PLAN_TEXT[k] for k in ar.PLAN_CARDS}}
        art = [(b[0] + 20, 220, b[2] - 20, 320) for b in ar.PLAN_CARDS.values()]
        for key, box in ar.PLAN_TICKS.items():
            self.assertEqual(self.page(plans, [*art, box])["selected"], key)
        art = [(b[0] + 30, 190, b[2] - 30, 470) for b in ar.EIGYO_CARDS]           # the idol is drawn on every card
        for index, box in enumerate(ar.EIGYO_FRAMES):
            targets = self.page({"screen": "unknown", ar.BOX_EIGYO_TITLE: "営業を決めましょう"}, [*art, box])
            self.assertEqual((targets["selected"], [c["selected"] for c in targets["eigyo"]]), (index, [i == index for i in range(3)]))

    def test_the_marks_on_real_pages(self):
        import numpy as np
        from PIL import Image
        from agent.core import stage283_auto_read as ar

        run = ROOT / "dev_assets" / "private" / "work" / "live023-1231" / "s283" / "frames"
        issue = ROOT / "dev_assets" / "private" / "issue-frames" / "20261231-173438"
        eigyo = dict(enumerate(ar.EIGYO_FRAMES))
        cases = [(issue / "lesson-da.png", ar.LESSON_TICKS, "Da"), (run / "102227-483.png", ar.LESSON_TICKS, "Vo"),
                 (run / "102523-953.png", ar.PLAN_TICKS, "add"), (run / "103533-526.png", ar.PLAN_TICKS, "delete"),
                 (run / "102525-922.png", ar.PLAN_TICKS, "eigyo"), (run / "103220-006.png", ar.PLAN_TICKS, "rest"),
                 (run / "102531-491.png", eigyo, 0), (run / "102535-386.png", eigyo, 2)]
        cases = [c for c in cases if c[0].is_file()]
        if not cases:
            self.skipTest("private 283 Stage frames are not available")
        for path, marks, expected in cases:
            with Image.open(path) as image:
                self.assertEqual(ar.chosen_one(np.asarray(image.convert("RGB")), marks), expected, path.name)


# ---------------------------------------------------------------- offline replay

RECORDING = "captures-20261202-105152Z"
RANGES = ((170, 262), (1090, 1180))   # S1 first lesson (+ card pick) and the S2 stage
AUDIT_SAMPLE = ((31.0, 160.0), (340.0, 520.0))   # 12-18: entry→S1 lessons/自主練, S1 stage + result


def private_dir(name: str) -> Path | None:
    for base in (ROOT, *ROOT.parents):
        candidate = base / "dev_assets" / "private" / name
        if candidate.exists():
            return candidate
    return None


def wanted_cards(state) -> set | None:
    advice = state.get("advice")
    if not advice:
        return None
    hand = (state.get("battle") or {}).get("hand") or []
    rules = (state.get("session") or {}).get("stage_rules") or {}
    if advice["kind"] == "change" and policy.no_draw(len(hand), rules.get("effect_text")):
        return set((advice.get("alternatives") or [{}])[0].get("cards") or ())
    return set(advice["cards"])


class Stage283AutoReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frames_dir = private_dir(RECORDING)
        model = private_dir("models/ppocr_v6_small")
        if cls.frames_dir is None or model is None or not (model / "rec.onnx").is_file():
            raise unittest.SkipTest("private 283 Stage recording or the local OCR model is not available")
        try:
            sys.path.insert(0, str(ROOT / "tools"))
            from tools import stage283_watch_worker as worker
            cls.worker = worker
            cls.read = worker.CachedReader(worker.maa_line_reader(model))
        except Exception as error:  # noqa: BLE001 - MaaFramework missing on this machine
            raise unittest.SkipTest(f"Maa OCR unavailable: {error}")

    def replay(self, frames):
        import numpy as np
        from PIL import Image

        from agent.core import stage283_effects
        from agent.core.stage283_auto_read import read_targets
        from agent.core.stage283_session import SessionStore

        records = []
        with tempfile.TemporaryDirectory() as folder:
            watcher = self.worker.Watcher(self.read, SessionStore(Path(folder) / "session.json"),
                                          stage283_effects.load_catalog())
            memory = auto.new_memory()
            for t, path in frames:
                with Image.open(path) as image:
                    frame = np.asarray(image.convert("RGB"))
                state = watcher.state(frame)
                state["targets"] = read_targets(frame, self.read, state)
                state["t"] = t
                # Open loop: the recording shows the player's own actions, so nothing is pending between frames.
                decision = auto.plan(state, None, None, None, dict(memory, pending=None, paused=None, idle_since=None))
                memory = decision.pop("memory")
                records.append((t, state, decision, memory["stable"]))
        return records

    def check(self, records, label):
        acts, waits = Counter(), Counter()
        for t, state, decision, stable in records:
            if decision["kind"] != "act":
                waits[decision["kind"] + ":" + decision["reason"].split(":")[0]] += 1
                continue
            acts[decision["action"]] += 1
            where = f"{label} t={t}"
            self.assertGreaterEqual(stable, 2, where)
            self.assertTrue(decision.get("guard"), where)
            self.assertTrue(decision["targets"] and all(auto.in_canvas(box) for box in decision["targets"]), where)
            screen = state["screen"]
            if screen in ("popup", "unknown"):
                self.assertIn(decision["action"], ("close_popup", "confirm_quit", "start_produce", "choose_eigyo",
                                                   "start_eigyo", "decide_route"), where)
                self.assertIsNotNone(state["targets"].get("page"), where)
            self.assertFalse(state["targets"].get("loading") and screen not in auto.BATTLE, where)
            if screen in auto.BATTLE:
                hand = state["battle"]["hand"]
                want = wanted_cards(state)
                self.assertIsNotNone(want, where)
                if decision["action"] == "tap_card":
                    index = decision["expect"]["index"]
                    self.assertNotEqual(bool(hand[index]["selected"]), index in want, where)
                    x, y, w, h = decision["targets"][0]
                    left, top, width, _ = hand[index]["box"]
                    self.assertTrue(left <= x and x + w <= left + max(width, 20) and top <= y, where)
                else:
                    self.assertEqual({c["index"] for c in hand if c["selected"]}, want, where)
                    self.assertIn(decision["action"], ("confirm", "zone_confirm", "change"), where)
        print(f"283 auto replay {label}: frames {len(records)} acts {dict(acts)} other {dict(waits)}", file=sys.stderr)
        return acts

    def test_recorded_battle_frames(self):
        frames = []
        for lo, hi in RANGES:
            for number in range(lo, hi + 1):
                path = self.frames_dir / ("frame-%06d.png" % number)
                if path.exists():
                    frames.append((number * 0.5, path))
        if len(frames) < 100:
            self.skipTest("缺少截图：captures-20261202-105152Z 的战斗连续帧")
        acts = self.check(self.replay(frames), "12-02")
        self.assertGreater(acts["tap_card"] + acts["confirm"] + acts["change"], 0)

    def test_audit_run_sample(self):
        folder = os.environ.get("STAGE283_AUDIT_FRAMES")
        if not folder or not Path(folder).is_dir():
            self.skipTest("set STAGE283_AUDIT_FRAMES to the 2026-12-18 tNNNNN.N.jpg frames to replay them")
        frames = []
        for path in sorted(Path(folder).glob("t*.jpg"), key=lambda p: float(p.stem[1:])):
            t = float(path.stem[1:])
            if any(lo <= t <= hi for lo, hi in AUDIT_SAMPLE):
                frames.append((t, path))
        acts = self.check(self.replay(frames), "12-18")
        self.assertGreater(sum(acts.values()), 0)


if __name__ == "__main__":
    unittest.main()
