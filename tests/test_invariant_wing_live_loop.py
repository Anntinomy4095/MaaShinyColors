"""Invariant: a W.I.N.G. Live always ends, whatever a frame shows and whichever tap is lost.

A small model of the game's Live screen answers the taps of the real navigator, in the real call order (round ->
decide -> act). Faults: lost taps, a tap on another card that only lowers the raised one, unread labels / trends /
tooltips / turn counters, for one frame or for the whole Live. The Auto button is only legal with every card down."""
from __future__ import annotations

import random
import unittest

from agent.core import produce_config as pc
from agent.core import wing_nav as nav

ATTRS = ("Vo", "Da", "Vi")
SIG = {i: [20 + 25 * i] * 72 for i in range(9)}


class LiveGame:
    def __init__(self, seed: int, *, lost=0.0, deselect=0.0, noise=0.0, blind=()):
        self.rng = random.Random(seed)
        self.lost, self.deselect, self.noise, self.blind = lost, deselect, noise, set(blind)
        self.deck = [{"sig": SIG[i], "attribute": ATTRS[i % 3], "multiplier": 1.5 + 0.5 * (i % 5), "name": f"card {i}"}
                     for i in range(9)]
        self.trend = self.rng.sample((1, 2, 3), 3)
        self.last_turn = self.rng.randint(3, 6)
        self.turn, self.raised, self.auto, self.busy, self.phase = 0, None, False, 0, None
        self.left: set[str] = set()
        self.taps: list[str] = []
        self._deal()

    def _deal(self):
        self.turn += 1
        self.hand = self.rng.sample(self.deck, 3)
        self.raised, self.phase = None, "select_card"
        if self.turn > 2 and len(self.left) < 2 and self.rng.random() < 0.4:
            self.left.add(self.rng.choice([a for a in ATTRS if a not in self.left]))

    @property
    def over(self):
        return self.turn > self.last_turn

    def tick(self):
        """One poll: animations run on, the game's own Auto plays."""
        if self.busy:
            self.busy -= 1
            if not self.busy:
                self._deal()
        elif self.auto:
            self.busy = 3

    def _unread(self, part):
        return part in self.blind or self.rng.random() < self.noise

    def readings(self):
        if self.busy or self._unread("phase"):
            return {"live_phase": None, "auto": "ON" if self.auto else "OFF", "live_state": {"judges": []},
                    "selected_card": None, "hand_sigs": [None] * 3, "tooltip": None}
        judges = [{"attribute": a, "trend_rank": None if self._unread("trend") else t, "left": a in self.left}
                  for a, t in zip(ATTRS, self.trend)]
        options = [{"id": f"card{i}", "attribute": c["attribute"]} for i, c in enumerate(self.hand, 1)
                   if not self._unread("label")]
        raised = None if self._unread("raised") else self.raised
        tip = None
        if self.raised and self.phase == "select_judge" and not self._unread("tooltip"):
            card = self.hand[self.raised - 1]
            tip = {"name": card["name"], "multiplier": card["multiplier"], "attribute": card["attribute"],
                   "appeal": 1300, "buff": 20}
        state = {"turn": None if self._unread("turn") else self.turn, "judges": judges, "options": options,
                 "memory_gauge": 30, "mental": 500, "mental_max": 550, "our_stars": None, "rival_stars": None}
        return {"live_phase": self.phase, "auto": "ON" if self.auto else "OFF", "live_state": state,
                "selected_card": raised, "tooltip": tip,
                "hand_sigs": [None if i == self.raised else c["sig"] for i, c in enumerate(self.hand, 1)]}

    def tap(self, intent):
        if intent == "live_auto" and self.raised is not None:
            raise AssertionError("Auto tapped with a raised card")
        if self.busy or self.auto or self.rng.random() < self.lost:
            return
        kind, _, index = intent.rpartition("_")
        if kind == "live_card" and self.phase in ("select_card", "select_judge"):
            slot = int(index)
            if self.raised is None:
                self.raised = slot
            elif self.raised == slot or self.rng.random() < self.deselect:
                self.raised = None
            else:
                self.raised = slot
            self.phase = "select_judge" if self.raised else "select_card"
        elif kind == "live_judge" and self.phase == "select_judge":
            if ATTRS[int(index) - 1] not in self.left:
                self.phase = "timing"
        elif intent == "live_appeal_timing" and self.phase == "timing":
            self.raised, self.busy = None, 4
        elif intent == "live_auto" and self.phase == "select_card":
            self.auto = True


def play(game: LiveGame, limit: int = 2500, style: str = "first"):
    """-> ("over" | stop reason, rounds). The order of calls is the Pipeline's: round, decide, act or hold."""
    raw = pc.default_config("true_end")
    raw["manual"]["audition_style"] = style
    config = pc.ProduceConfig.from_dict(raw)
    rt = nav.WingNavRuntime(nav.RunMemory.from_produce_config(config), options=nav.RunOptions(input_enabled=True),
                           params=pc.wing_params(config))
    rt.begin()
    for rounds in range(limit):
        if game.over:
            return "over", rounds
        if not rt.active_for("Live"):
            return rt.finished, rounds
        decision = rt.decide("Live", game.readings())
        if decision.action == "click":
            ok, why = rt.act("Live", decision)
            if not ok:
                return why, rounds
            game.taps.append(decision.intent)
            game.tap(decision.intent)
        elif decision.action == "wait":
            if not rt.active_for("Live", True):
                return rt.finished, rounds
        else:
            return decision.reason, rounds
        game.tick()
    raise AssertionError(f"still in the Live after {limit} rounds: {decision}")


class LiveLoopTests(unittest.TestCase):
    def test_a_readable_live_is_played_to_the_end(self):
        for seed in range(40):
            with self.subTest(seed=seed):
                self.assertEqual(play(LiveGame(seed))[0], "over")

    def test_single_bad_frames_and_lost_taps_do_not_stop_it(self):
        for seed in range(60):
            with self.subTest(seed=seed):
                self.assertEqual(play(LiveGame(seed, lost=0.05, deselect=0.3, noise=0.03))[0], "over")
                balanced = LiveGame(seed, lost=0.05, deselect=0.3, noise=0.03)
                self.assertEqual(play(balanced, style="attribute")[0], "over")

    def test_the_players_target_choice_changes_the_judges_attacked(self):
        """The 出牌目标 option was only logged until 2026-12-30: the same Lives must be played differently."""
        judges = {}
        for style in pc.AUDITION_STYLES:
            for seed in range(20):
                game = LiveGame(seed)
                self.assertEqual(play(game, style=style)[0], "over")
                judges.setdefault(style, []).append([t for t in game.taps if t.startswith("live_judge_")])
        self.assertNotEqual(judges["first"], judges["attribute"])

    def test_a_part_that_never_reads_is_played_around(self):
        for part in ("label", "tooltip", "trend", "turn"):
            for seed in range(12):
                with self.subTest(part=part, seed=seed):
                    self.assertEqual(play(LiveGame(seed, blind=(part,)))[0], "over")

    def test_an_unreadable_live_stops_with_a_reason(self):
        # With the raised card unread the Auto button may not be used either (a card is up).
        for part, reason in (("phase", "live_phase_unread"), ("raised", "live_selected_card_unread")):
            with self.subTest(part=part):
                result, rounds = play(LiveGame(1, blind=(part,)))
                self.assertEqual(result, reason)
                self.assertLess(rounds, 200)


if __name__ == "__main__":
    unittest.main()
