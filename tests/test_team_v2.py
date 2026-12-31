"""Contracts for the isolated recommender. Fixtures are invented, never account data."""
from dataclasses import replace
from functools import lru_cache
import os
import unittest
from unittest.mock import patch

from agent.core.team_slot_rules import eligible, identity
from agent.core.true_end.growth import GrowthConfig
from agent.core.true_end.models import Ownership
from agent.core.true_end.optimizer import SearchConfig
from agent.core.true_end.team_v2 import search
from tests.true_end_fixtures import card, growth_input
from agent.core.true_end.team_v2_exact import TopK
from agent.core.true_end.team_v2_features import TeamScore, rank_measures


P = ("p-first", "p-next")
S = ("s-one", "s-two", "s-three", "s-four")
HAZUKI = "2040910020"
AKANE = "2048040010"


@lru_cache
def _box():
    cards = {cid: card(cid, kind="P") for cid in P}
    cards.update({cid: card(cid, mastery=10 + i) for i, cid in enumerate(S)})
    cards[HAZUKI] = card(HAZUKI, idol="七草はづき", multiplier=20)
    cards[AKANE] = card(AKANE, idol="黒川あかね", multiplier=15)
    owned = {k: Ownership(k, 4, 80) for k in cards}
    growth = GrowthConfig.from_dict(growth_input())
    cfg = SearchConfig(strategies=("VO", "DA"), candidate_per_role=3, evaluate_top=3, sensitivity=False)
    return cards, owned, growth, cfg


class TeamV2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards, cls.owned, cls.growth, cls.cfg = _box()
        cls.result = search(cls.cards, cls.owned, P, growth=cls.growth, config=cls.cfg, exact_limit=4)

    def test_all_p_probed_and_conflicting_guest_slots_never_leak(self):
        self.assertEqual(self.result["search"]["p_probed"], len(P))
        self.assertLessEqual(self.result["search"]["exact_evaluations"], 4)
        for team in (self.result["recommendation"], *self.result["alternatives"]):
            self.assertIn(team["p_card"], P)
            self.assertEqual(set(team["active"]), set(S))
            self.assertIn(team["guest"], (HAZUKI, AKANE))
            ids = [team["p_card"], *team["active"], team["guest"]]
            self.assertEqual(len({identity(self.cards[k]) for k in ids}), 6)
            self.assertTrue(eligible(self.cards[team["guest"]], "guest"))
            self.assertTrue(all(eligible(self.cards[k], "active") for k in team["active"]))

    def test_fixed_p_and_inventory_boundary(self):
        reduced = {k: own for k, own in self.owned.items() if k != HAZUKI}
        result = search(self.cards, reduced, (P[0],), growth=self.growth, config=self.cfg, exact_limit=2)
        self.assertEqual(result["recommendation"]["p_card"], P[0])
        self.assertEqual(result["recommendation"]["guest"], AKANE)
        self.assertNotIn(HAZUKI, result["recommendation"]["active"])
        self.assertEqual(result["input_budget"], 0)

    def test_auto_attribute_of_a_fixed_p_equals_the_best_single_one(self):
        # A small shared shortlist must not lose the better colour
        from dataclasses import replace
        rating = lambda strategies, limit: search(  # noqa: E731
            self.cards, self.owned, (P[0],), growth=self.growth, config=replace(self.cfg, strategies=strategies),
            exact_limit=limit)["recommendation"]
        alone = {s: rating((s,), 2)["ProxyTERating"] for s in ("VO", "DA", "VI")}
        got = rating(("DA", "VI", "VO"), 2)
        self.assertEqual(got["ProxyTERating"], max(alone.values()))
        self.assertEqual(alone[got["strategy"]["strategy"].split("_")[0]], got["ProxyTERating"])

    def test_four_distinct_starters_still_required(self):
        reduced = {k: own for k, own in self.owned.items() if k != S[3]}
        result = search(self.cards, reduced, P, growth=self.growth, config=self.cfg)
        self.assertEqual(result["status"], "BLOCKED_DATA")
        self.assertIsNone(result["recommendation"])

    def test_fixed_p_can_build_when_no_indexed_core_fits(self):
        invalid = {"active": ["missing-1", "missing-2", "missing-3", S[0]], "guest": HAZUKI}
        with patch("os.environ", {**os.environ, "MAA_TEAM_EXHAUSTIVE": ""}):
            result = search(self.cards, self.owned, (P[0],), growth=self.growth, config=self.cfg,
                            exact_limit=4, cores={"Vo": [invalid], "Da": [invalid]})
        self.assertEqual(result["recommendation"]["p_card"], P[0])
        self.assertEqual(set(result["recommendation"]["active"]), set(S))
        self.assertFalse(result["search"]["optimal"])

    def test_auto_p_recovers_candidates_missing_all_indexed_cores(self):
        invalid = {"active": ["missing-1", "missing-2", "missing-3", S[0]], "guest": HAZUKI}
        result = search(self.cards, self.owned, P, growth=self.growth, config=self.cfg,
                        exact_limit=4, exhaustive=False, cores={"Vo": [invalid], "Da": [invalid]})
        self.assertEqual(result["search"]["p_probed"], len(P))
        self.assertIn(result["recommendation"]["p_card"], P)

    def test_win_can_use_a_p_without_true_end(self):
        cards = {**self.cards, P[0]: replace(self.cards[P[0]], te_eligible=False)}
        true_end = search(cards, self.owned, (P[0],), growth=self.growth, config=self.cfg, exact_limit=1)
        win = search(cards, self.owned, (P[0],), growth=self.growth,
                     config=self.cfg, exact_limit=1, goal="win")
        self.assertIsNone(true_end["recommendation"])
        self.assertEqual(win["recommendation"]["p_card"], P[0])
        self.assertEqual(win["recommendation"]["goal"], "win")

    def test_does_not_claim_unsupported_modes_or_probability(self):
        self.assertIsNone(self.result["true_end_probability"])
        with self.assertRaises(ValueError):
            search(self.cards, self.owned, P, growth=self.growth,
                   config=replace(self.cfg, strategies=("VO_DA",)))
        with self.assertRaises(ValueError):
            search(self.cards, self.owned, P, growth=self.growth, config=self.cfg, goal="halo")


def _score(value=80.0, mental=300.0):
    return TeamScore(value, 100.0, 1.0, 0.0, 0, 500.0, 0.0, sp_final=200.0,
                     hand_early=5000.0, hand_final=8000.0, mental_final=mental)


class ExactRankingTests(unittest.TestCase):
    def test_partition_keeps_equal_numeric_rank_for_card_id_tiebreak(self):
        score = _score()
        late_id = ("p", "Vo", ("s1", "s2", "s3", "s4"), "guest-z")
        early_id = ("p", "Vo", ("s1", "s2", "s3", "s4"), "guest-a")
        parent = TopK(1)
        parent.offer(score, late_id, late_id)
        worker = TopK(1, parent.floor)
        worker.offer(score, early_id, early_id)

        for _, key, team in worker.ranked():
            parent.offer(score, key, team)

        self.assertEqual(parent.ranked()[0][1], early_id)

    def test_bound_keeps_a_higher_primary_bin_even_with_a_worse_margin(self):
        score = _score()
        floor = rank_measures(score.score, score)
        top = TopK(1, floor)

        # A rank of 80.000001 is ahead of 80.000000, even though the raw difference can be below 1e-6.
        self.assertFalse(top.prunable((floor[0] + 0.6e-6, floor[1] - 1, floor[2], floor[3])))
        # Inside the same primary bin, it is safe to decide using the margin.
        self.assertTrue(top.prunable((floor[0] + 0.1e-6, floor[1] - 1, floor[2], floor[3])))
        self.assertFalse(top.prunable(floor))

    def test_worker_drops_a_lower_rounded_primary_even_with_a_better_margin(self):
        score = _score()
        top = TopK(1, rank_measures(score.score, score))
        top.offer(_score(80.0 - 0.6e-6, mental=310.0), ("p", "Vo", (), "guest"), object())
        self.assertEqual(top.ranked(), [])
