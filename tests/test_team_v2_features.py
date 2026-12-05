"""Synthetic v2 shortlist cases. No private captures, card library or live input."""
from dataclasses import replace
import unittest

from agent.core.true_end.growth import GrowthConfig
from agent.core.true_end.models import LiveSkill, Ownership, Panel, SupportSkill, extract_card_features
from agent.core.true_end.team_v2_features import compile_card, compile_route, score_team
from tests.true_end_fixtures import card


def bare(cid, *, kind="S", unit=None, own=2.5, buff=False):
    c = card(cid, kind=kind)
    attack = LiveSkill(cid + "-owned", {"Vo": own}, buff_attribute="Vo" if buff else None,
                       buff_amount=.2 if buff else 0, buff_turns=3 if buff else 0)
    return replace(c, unit=unit, panels=(), events=(), support_skills=(), owned_live_skills=(attack,))


def node(key, kind, effects, *, cost=20, lb=0, parents=(), unsupported=()):
    return Panel(key, kind, cost, lb, parents, True, effects, unsupported=unsupported)


def vector(c, cfg, *, lb=4, level=80):
    return compile_card(extract_card_features(c, Ownership(c.card_id, lb, level)), "Vo", cfg)


class TeamV2FeaturesTests(unittest.TestCase):
    def setUp(self):
        self.cfg = GrowthConfig(starting_stats={"Vo": 50, "Da": 50, "Vi": 50, "Me": 100})
        self.p = bare("p", kind="P", unit="first")
        self.s = tuple(bare("s" + str(i), unit="first" if i == 0 else "second") for i in range(4))
        self.g = bare("g", unit="third")

    def rating(self, *, p=None, s=None, g=None, cfg=None, goal="true_end"):
        cfg = cfg or self.cfg
        return score_team(vector(p or self.p, cfg), tuple(vector(c, cfg) for c in s or self.s),
                          vector(g or self.g, cfg), compile_route(cfg, "Vo", goal=goal))

    def test_guest_owned_live_never_enters_deck_but_its_panel_can(self):
        bigger = replace(self.g, owned_live_skills=(LiveSkill("guest-only-owned", {"Vo": 14}),))
        self.assertEqual(self.rating(g=bigger), self.rating())
        learned = node("g-learn", "live", {"id": "guest-supplied", "components": {"Vo": 4}})
        result = self.rating(g=replace(bigger, panels=(learned,)))
        self.assertIn("guest-supplied", result.learned)
        self.assertNotIn("guest-only-owned", result.learned)
        self.assertGreater(result.score, self.rating().score)

    def test_training_slot_activation_depends_on_owned_level(self):
        trained = SupportSkill("sp-on-lesson", "mastery_sp", {80: 21}, room="Vo")
        c = replace(self.g, support_skills=(trained,), levels={**self.g.levels, 70: self.g.levels[80]})
        p = vector(self.p, self.cfg)
        active = tuple(vector(s, self.cfg) for s in self.s)
        route = compile_route(self.cfg, "Vo")
        high = score_team(p, active, vector(c, self.cfg), route)
        low = score_team(p, active, vector(c, self.cfg, level=70), route)
        self.assertGreater(high.sp_early, low.sp_early)

    def test_unit_mastery_has_value_only_for_matching_participants(self):
        mastery = SupportSkill("same-room-sp", "unit_mastery_sp", {1: 30})
        same = replace(self.g, unit="first", support_skills=(mastery,))
        off = replace(same, unit="third")
        result = self.rating(g=same)
        self.assertGreater(result.sp_early, self.rating(g=off).sp_early)
        self.assertEqual(self.rating(g=off).active_unit_mastery, 0)
        self.assertGreater(result.active_unit_mastery, 0)

    def test_sp_and_limit_break_gate_real_panel_paths(self):
        locked = node("locked", "live", {"id": "strong", "components": {"Vo": 5}}, cost=70, lb=2, parents=("bridge",))
        bridge = node("bridge", "cap", {"Vo": 80}, cost=40)
        cfg = replace(self.cfg, actions=({"action": "rest"},) * 32, starting_sp=109)
        c = replace(self.g, panels=(locked, bridge))
        self.assertNotIn("strong", self.rating(g=c, cfg=cfg).learned)
        enabled = replace(cfg, starting_sp=110)
        self.assertIn("strong", self.rating(g=c, cfg=enabled).learned)
        route = compile_route(enabled, "Vo")
        low = score_team(vector(self.p, enabled), tuple(vector(s, enabled) for s in self.s),
                         vector(c, enabled, lb=1), route)
        self.assertNotIn("strong", low.learned)

    def test_unused_cap_does_not_consume_the_sp_for_an_appeal(self):
        cap = node("unused-cap", "cap", {"Vo": 600}, cost=20)
        skill = node("useful-skill", "live", {"id": "new-appeal", "components": {"Vo": 3}}, cost=70)
        cfg = replace(self.cfg, actions=({"action": "rest"},) * 32, starting_sp=70)
        g = replace(self.g, panels=(cap, skill))
        self.assertIn("new-appeal", self.rating(g=g, cfg=cfg).learned)

    def test_guest_is_excluded_from_stage_unit_count(self):
        clause = "編成アイドルの所属ユニットが3種類以上の場合"
        passive = node("three-factions", "passive", {"buffs": {"Vo": 1.4}, "condition": clause,
                                                    "probability": .30, "max_activations": 1},
                       unsupported=(f"passive requires battle interpreter: Vocal140%UP / [条件:{clause}] [確率:30%] [最大:1回]",))
        g = replace(self.g, panels=(passive,))
        self.assertEqual(self.rating(g=g).passive, 0)
        self.assertGreater(self.rating(g=g, s=(*self.s[:3], replace(self.s[3], unit="third"))).passive, 0)

    def test_same_buff_producers_must_be_effective_combat_moves(self):
        clause = "VocalUPが2個以上付与されている場合"
        passive = node("two-stacks", "passive", {"buffs": {"Vo": 3}, "condition": clause,
                                                 "probability": .50, "max_activations": 2},
                       unsupported=(f"passive requires battle interpreter: Vocal300%UP / [条件:{clause}] [確率:50%] [最大:2回]",))
        g = replace(bare("g", buff=True), panels=(passive,))
        one = (bare("s0", buff=True), *self.s[1:])
        two = (*one[:1], bare("s1", buff=True), *one[2:])
        self.assertEqual(self.rating(g=g, s=one).passive, 0)
        self.assertGreater(self.rating(g=g, s=two).passive, 0)

    def test_modeled_and_unmodeled_passives_are_distinct(self):
        def passive(condition):
            return node("cond", "passive", {"buffs": {"Vo": 9}, "condition": condition, "probability": 1,
                                            "max_activations": 5},
                        unsupported=(f"passive requires battle interpreter: Vocal900%UP / [条件:{condition}] [確率:100%] [最大:5回]",))
        result = self.rating(g=replace(self.g, panels=(passive("スター3以上"),)))
        self.assertEqual(result.passive, 0)
        self.assertGreater(result.unknown, self.rating().unknown)
        # 2026-12-05: a Fes-only condition (Leader position) is no W.I.N.G. data gap
        fes = self.rating(g=replace(self.g, panels=(passive("Leaderポジション担当に編成している場合"),)))
        self.assertEqual(fes.passive, 0)
        self.assertEqual(fes.unknown, self.rating().unknown)

    def test_opening_probability_respects_off_attribute_draws(self):
        cards = tuple(replace(s, owned_live_skills=(LiveSkill(s.card_id, {"Da": 3}),)) for s in self.s)
        result = self.rating(s=cards)
        self.assertAlmostEqual(result.useful_opening, 3 / 8)


if __name__ == "__main__":
    unittest.main()
