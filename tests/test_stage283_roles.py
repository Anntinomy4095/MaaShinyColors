"""Adaptive 283 Stage role strategy tests.

Reproduces every reference case in docs/research/STAGE283_ROLE_CASES_20261221.json, verifies direct-play
and exchange decisions across auto / flush / full_house / straight, construction synergy, fast-scorer
exact equivalence, and decision latency. Pure offline, zero game input.
"""
from __future__ import annotations

import json
import statistics
import time
import unittest
from decimal import Decimal
from pathlib import Path

from agent.core import stage283_auto as auto
from agent.core import stage283_effects as effects
from agent.core import stage283_learn as learn
from agent.core import stage283_policy as policy
from agent.core import stage283_roles as roles
from agent.core import stage283_score as score
from agent.core import stage283_value as val
from agent.core.stage283_session import empty_session, record_card_pick

ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = ROOT / "docs" / "research" / "STAGE283_ROLE_CASES_20261221.json"


def _proto_hand(text: str) -> list[dict]:
    cards = score.parse_hand(text)
    return [
        {"index": i, "position": c.position, "rank": c.rank, "selectable": not c.blocked,
         "selected": False, "marks": (["x"] if c.debuffed else []), "box": [100 * i, 387, 86, 178]}
        for i, c in enumerate(cards)
    ]


def _battle_state(text: str, *, screen: str = "battle_stage", turn: int = 5, confirm_left: int = 1,
                  change_left: int = 0, mental: int = 500, zone: str = "used", multiplier: int = 1,
                  target: dict | None = None) -> dict:
    return {
        "screen": screen,
        "battle": {
            "turn": turn, "confirm_left": confirm_left, "change_left": change_left,
            "mental": mental, "zone": zone,
            "multiplier": {"attr": "Vo", "value": multiplier},
            "target": target,
            "hand": _proto_hand(text),
        },
    }


class Stage283RoleCasesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
        cls.catalog = effects.load_catalog()

    def test_direct_play_reference_cases(self):
        direct = self.cases["direct"]
        hand = score.parse_hand(direct["hand"])
        base_held = direct["held"]
        role_keys = direct["scores_by_role"]
        for case in direct["cases"]:
            held = base_held + case["extra"]
            opts, missing = effects.rule_options(held, confirm_left=1, changes_left=0, owned_count=len(held), strict=False)
            self.assertEqual(missing, [])
            rules = score.Rules(**opts, stage_multiplier=Decimal(1))
            plays = score.best_plays(hand, rules, limit=None)
            by_role = {}
            for p in plays:
                if p.role not in by_role or p.points > by_role[p.role]:
                    by_role[p.role] = p.points
            got = [float(by_role[r]) for r in role_keys]
            self.assertEqual(got, [float(x) for x in case["scores"]], case)

    def test_single_exchange_reference_cases_and_policy_direction(self):
        ex = self.cases["single_exchange"]
        hand = score.parse_hand(ex["hand"])
        thresholds = ex["score_thresholds"]
        pool = roles.build_unknown_pool(hand)
        self.assertEqual(len(pool), ex["outcomes_per_slot"])
        for case in ex["cases"]:
            held = case["held"]
            opts, missing = effects.rule_options(held, confirm_left=1, changes_left=0, owned_count=len(held), strict=False)
            self.assertEqual(missing, [])
            rules = score.Rules(**opts, stage_multiplier=Decimal(1))
            stats = roles.single_exchange_stats(hand, rules, case["slot"], pool=pool, thresholds=thresholds)
            self.assertEqual(stats["outcomes"], ex["outcomes_per_slot"], case)
            self.assertEqual(stats["hits"], case["hits"], case)
            self.assertAlmostEqual(stats["mean"], case["mean"], places=2, msg=str(case))

        # Policy chooses dropping O5 (index 7) with 輝くワントーン, and L8 (index 4) with 流れるようなモーション!
        flush_sess = dict(empty_session(), insights=["輝くワントーン"], insight_count=1)
        straight_sess = dict(empty_session(), insights=["流れるようなモーション"], insight_count=1)
        st = _battle_state(ex["hand"], confirm_left=1, change_left=1, target={"tier": "success", "gap": 600})
        adv_flush = policy.advise(st, flush_sess, {"role_target": "auto"})
        adv_straight = policy.advise(st, straight_sess, {"role_target": "auto"})
        self.assertEqual(adv_flush["kind"], "change")
        self.assertIn(7, adv_flush["cards"])       # O5 dropped
        self.assertEqual(adv_straight["kind"], "change")
        self.assertIn(4, adv_straight["cards"])    # L8 dropped
        self.assertNotIn(7, adv_straight["cards"]) # O5 kept for 2-3-4-5 straight!

    def test_fast_scorer_matches_best_plays_exactly(self):
        hands = (
            "S2 S3 S4 S8 L8 N9 O9 O5",
            "S2 L2 O2 S4 L4 S3 S6 S9 N5",
            "SA SK SQ SJ S10 L2 O3 N4",
            "S7 L7 O7 N7 S2 L2 O5 N9",
            "S2 S4 S6 S8 S10 L3 O5 N7",
        )
        rule_sets = (
            score.Rules(),
            score.Rules(merge=("SL",)),
            score.Rules(number_technique=40, number_sense=3),
            score.Rules(straight_gap=1),
            score.Rules(flush_straight_size=4),
        )
        for text in hands:
            cards = score.parse_hand(text)
            for r in rule_sets:
                ref = score.best_plays(cards, r, limit=1)[0].points
                got = roles._best_hand_points(cards, r)
                self.assertEqual(got, ref, f"{text} {r}")

    def test_full_house_target_still_plays_winning_four_kind(self):
        sess = dict(empty_session(), insights=["シナジー共鳴"], insight_count=1)
        st = _battle_state("S9 L9 O9 N9 S5 L5 O2 N3", confirm_left=1, change_left=1,
                           target={"tier": "success", "gap": 1000})
        adv = policy.advise(st, sess, {"role_target": "full_house"})
        self.assertEqual(adv["kind"], "play")
        self.assertEqual(adv["role"], "four_kind")
        self.assertEqual(adv["reason_code"], "secure_success")
        # Non-matching strong role outscoring a full_house target reports better_other_role.
        st_str = _battle_state("S4 L5 O6 N7 S8 L2 OQ NK", confirm_left=2, change_left=0,
                               target={"tier": "success", "gap": 50000})
        adv_str = policy.advise(st_str, sess, {"role_target": "full_house"})
        self.assertEqual(adv_str["kind"], "play")
        self.assertEqual(adv_str["role"], "straight")
        self.assertEqual(adv_str["reason_code"], "better_other_role")

    def test_auto_role_resolution_stability_and_commitments(self):
        # Uncommitted on generic insights (never commits from noise).
        generic = dict(empty_session(), insights=["センスの芽生え", "アピールテクニック"], insight_count=2)
        self.assertIsNone(roles.resolve_build_role(generic, "auto"))

        # Shared single insight stays uncommitted.
        shared = dict(empty_session(), insights=["繋がる心"], insight_count=1)
        self.assertIsNone(roles.resolve_build_role(shared, "auto"))

        # S4 Flush team stays committed to flush even on a two-pair hand.
        flush_sess = dict(empty_session(), insights=["ポジション：星と月", "ポジション：ステラ", "アピールテクニック"],
                          insight_count=3)
        self.assertEqual(roles.resolve_build_role(flush_sess, "auto"), "flush")
        adv = policy.advise(_battle_state("S9 L9 O7 N7 S3 L4 O2 N5", confirm_left=3, change_left=1),
                            flush_sess, {"role_target": "auto"})
        self.assertEqual(adv["build_role"], "flush")

        # Full House synergy commits to full_house and adapts stage risk / board / card_pick.
        fh_sess = dict(empty_session(), season=2, insights=["シナジー共鳴", "フルポジション", "ゆとりと調和"],
                       insight_count=3)
        self.assertEqual(roles.resolve_build_role(fh_sess, "auto"), "full_house")
        self.assertEqual(auto.stage_effect_risk("手札が別々のランクになる", season=2, session=fh_sess), 4)
        self.assertEqual(auto.stage_effect_risk("手札が別々のポジションになる", season=2, session=fh_sess), 0)
        self.assertEqual(auto.stage_effect_risk("確定できる枚数-1", season=2, session={**fh_sess, "insights": ["シナジー共鳴", "繋がる心"]}), 4)
        self.assertEqual(auto.stage_effect_risk("手札が別々のランクになる", season=2, session=flush_sess), 0)
        self.assertEqual(auto.stage_effect_risk("手札が別々のポジションになる", season=2, session=flush_sess), 3)

        # Straight synergy commits to straight and handles gap-1 / non-wrapping windows.
        st_sess = dict(empty_session(), insights=["流れるようなモーション", "流麗メロディ", "間を埋めるアドリブ"],
                       insight_count=3)
        self.assertEqual(roles.resolve_build_role(st_sess, "auto"), "straight")
        self.assertEqual(auto.stage_effect_risk("手札が別々のポジションになる", season=2, session=st_sess), 0)
        # Windows never wrap K-A-2.
        wins = roles._straight_windows(5, 0)
        self.assertIn((1, 2, 3, 4, 5), wins)
        self.assertIn((1, 10, 11, 12, 13), wins)
        self.assertNotIn((1, 2, 11, 12, 13), wins)

        # Explicit user pin overrides auto.
        self.assertEqual(roles.resolve_build_role(flush_sess, "full_house"), "full_house")
        self.assertEqual(roles.resolve_build_role(fh_sess, "straight"), "straight")

    def test_full_house_board_plan_and_card_pick_concentration(self):
        fh_sess = dict(empty_session(), season=2, insights=["シナジー共鳴", "フルポジション", "ゆとりと調和"],
                       insight_count=3)
        record_card_pick(fh_sess, "add", [{"position": "S", "rank": 8, "bonus": None},
                                          {"position": "L", "rank": 8, "bonus": None}])
        self.assertEqual(roles.target_ranks(fh_sess)[0], 8)
        # Board schedules add for FH with exp >= 500 and delete with exp >= 400.
        board_state = {
            "screen": "week_board", "session": fh_sess,
            "targets": {"page": "board_plan", "mental": 400, "exp": 550, "selected": "eigyo",
                        "buttons": {"plan_eigyo": [1, 1, 10, 10], "plan_add": [2, 2, 10, 10],
                                    "plan_delete": [3, 3, 10, 10], "start": [4, 4, 10, 10]}},
        }
        decision = auto.plan_board(board_state, {"style": "balanced", "role_target": "auto"}, {})
        self.assertEqual(decision["action"], "choose_plan")
        self.assertEqual(decision["expect"]["selected"], "delete")
        # Pair concentration bonus in card_pick when max_select == 2.
        cards = [
            {"index": i, "position": p, "rank": r, "bonus": None, "selected": False, "box": [100 + i * 90, 250, 70, 90]}
            for i, (p, r) in enumerate([
                ("S", 13), ("L", 12), ("O", 8), ("N", 8), ("S", 3),
                ("L", 2), ("O", 11), ("N", 1), ("S", 6), ("L", 5),
            ])
        ]
        pick = auto.plan_card_pick(
            {"screen": "card_pick", "session": fh_sess,
             "targets": {"page": "card_pick", "mode": "add", "max_select": 2, "cards": cards,
                         "buttons": {"confirm": [500, 600, 120, 40]}}},
            {"role_target": "auto"}, {},
        )
        self.assertEqual(pick["action"], "pick_card")
        self.assertIn(pick["expect"]["index"], (2, 3))

    def test_deleted_cards_and_tracked_from_start_in_session(self):
        sess = empty_session()
        self.assertEqual(sess["deck"]["deleted_cards"], [])
        self.assertFalse(sess["deck"]["tracked_from_start"])
        record_card_pick(sess, "delete", [{"position": "O", "rank": 13, "bonus": None}])
        self.assertEqual(sess["deck"]["deleted"], 1)
        self.assertEqual(sess["deck"]["deleted_cards"], [{"position": "O", "rank": 13, "bonus": None}])
        pool_before = roles.build_unknown_pool(score.parse_hand("S2 S3 S4 S5 S6 S7 S8 S9"))
        pool_after = roles.build_unknown_pool(score.parse_hand("S2 S3 S4 S5 S6 S7 S8 S9"), sess["deck"])
        self.assertEqual(len(pool_before) - len(pool_after), 1)

    def test_learn_verdict_and_rank_are_archetype_aware(self):
        by_name = {item["name_ja"]: item for item in self.catalog["insights"]}
        # Full House values フルポジション / シナジー共鳴 / ゆとりと調和 / シンメトリー / SOL!LOQUY / 分景.
        self.assertEqual(learn.verdict(by_name["フルポジション"], build_role="full_house")[0], "good")
        self.assertEqual(learn.verdict(by_name["分景"], build_role="full_house")[0], "good")
        self.assertEqual(learn.insight_rank(by_name["シナジー共鳴"], build_role="full_house"), (6, True))
        self.assertEqual(learn.insight_rank(by_name["フルポジション"], build_role="full_house"), (6, True))
        self.assertEqual(learn.insight_rank(by_name["ゆとりと調和"], build_role="full_house"), (5, False))
        self.assertEqual(learn.insight_rank(by_name["シンメトリー"], build_role="full_house"), (5, False))
        # Straight values 流麗メロディ / 流れるようなモーション / 間を埋めるアドリブ.
        self.assertEqual(learn.verdict(by_name["間を埋めるアドリブ"], build_role="straight")[0], "good")
        self.assertEqual(learn.verdict(by_name["流麗メロディ"], build_role="straight")[0], "good")
        self.assertEqual(learn.insight_rank(by_name["流麗メロディ"], build_role="straight"), (6, True))
        self.assertEqual(learn.insight_rank(by_name["流れるようなモーション"], build_role="straight"), (5, False))
        self.assertEqual(learn.insight_rank(by_name["間を埋めるアドリブ"], build_role="straight"), (5, False))
        # Flush still rejects 間を埋めるアドリブ and keeps フルポジション downgraded.
        self.assertEqual(learn.verdict(by_name["間を埋めるアドリブ"], build_role="flush")[0], "skip")
        self.assertEqual(learn.verdict(by_name["フルポジション"], build_role="flush")[0], "ok")
        # Multi-archetype portfolio comparison works for all three banks.
        ps = val.role_portfolios(("シナジー共鳴", "フルポジション"))
        self.assertGreater(ps["full_house"], ps["flush"])
        self.assertGreater(ps["full_house"], ps["straight"])

    def test_exchange_latency_within_offline_budget(self):
        hands = (
            "S2 S3 S4 S8 L8 N9 O9 O5",
            "L2 L5 L9 LK S3 O7 N4 S8",
            "S9 L9 O7 N7 S3 L4 O2 N5",
            "S4 L5 O6 N7 L2 OQ NK S3",
        )
        sess = dict(empty_session(), insights=["アピールテクニック"], insight_count=1)
        times_ms = []
        for text in hands * 3:
            st = _battle_state(text, confirm_left=3, change_left=2, target={"tier": "success", "gap": 50000})
            t0 = time.perf_counter()
            policy.advise(st, sess, {"role_target": "auto"})
            times_ms.append((time.perf_counter() - t0) * 1000)
        times_ms.sort()
        p95 = times_ms[int(len(times_ms) * 0.95)]
        med = statistics.median(times_ms)
        self.assertLess(p95, 250.0, f"median={med:.1f}ms p95={p95:.1f}ms")


if __name__ == "__main__":
    unittest.main()
