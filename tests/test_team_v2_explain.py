"""v2 explanations, the engine switch and the learn-plan hand-off. Invented fixtures only; no private data or input."""
from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from agent.core import auto_team, produce_config as pc, wing_sp, wing_team_edit as wte  # noqa: E402
from agent.core.team_slot_rules import guest_only, identity  # noqa: E402
from agent.core.true_end.growth import GrowthConfig  # noqa: E402
from agent.core.true_end.models import Ownership, Panel, extract_card_features  # noqa: E402
from agent.core.true_end.team_v2 import search  # noqa: E402
from agent.core.true_end.team_v2_explain import explain, metric_text  # noqa: E402
from agent.core.true_end.team_v2_features import compile_card, compile_route  # noqa: E402
from agent.core.true_end.optimizer import SearchConfig  # noqa: E402
from true_end_fixtures import card, growth_input  # noqa: E402

HAZUKI = "2040910020"


def vector(c, cfg, primary="Vo"):
    return compile_card(extract_card_features(c, Ownership(c.card_id, 4, 80)), primary, cfg)


class ExplainTests(unittest.TestCase):
    """A small box: one S card supplies far more SP than its replacements, so it must lead the reasons."""

    @classmethod
    def setUpClass(cls):
        cls.cfg = GrowthConfig.from_dict(growth_input())
        cls.route = compile_route(cls.cfg, "Vo")
        cls.p = vector(card("p", kind="P", idol="idol-001"), cls.cfg)
        strong = card("s-sp", idol="idol-002", sp=60, mastery=10)
        weak = [card(f"s-{i}", idol=f"idol-0{i}", sp=4, mastery=8) for i in range(10, 13)]
        spare = [card(f"r-{i}", idol=f"idol-0{i}", sp=2, mastery=6) for i in range(20, 23)]
        gap = card("s-gap", idol="idol-030", sp=4, mastery=8)
        gap = replace(gap, panels=(*gap.panels, Panel("odd", "passive", 20, 0, ("root",), True,
                                                      {"attribute": "Vo"}, unsupported=("mechanic not modeled: x",))))
        cls.cards = {c.card_id: vector(c, cls.cfg) for c in (strong, *weak, *spare, gap)}
        cls.active = (cls.cards["s-sp"], cls.cards["s-10"], cls.cards["s-11"], cls.cards["s-gap"])
        cls.guest = cls.cards["s-12"]
        pool = tuple(cls.cards.values())
        cls.idols = {k: identity(v.feature) for k, v in {**cls.cards, "p": cls.p}.items()}
        cls.result = explain(cls.p, cls.active, cls.guest, cls.route, cls.idols, pool, pool)

    def test_counterfactual_reason_sign_and_order(self):
        reasons = [r for r in self.result["reasons"] if r["kind"] == "card"]
        self.assertTrue(reasons)
        self.assertEqual(reasons[0]["cards"], ["s-sp"])
        self.assertGreater(reasons[0]["score_delta"], 0)
        self.assertGreater(reasons[0]["delta"], 0)
        self.assertIn(reasons[0]["metric"], ("sp_early", "sp_final", "s_live_early", "s_live", "cap", "hand_early"))
        deltas = [r["score_delta"] for r in reasons]
        self.assertEqual(deltas, sorted(deltas, reverse=True))
        for r in reasons:
            self.assertEqual(set(r) >= {"kind", "cards", "metric", "delta", "unit", "week", "text_zh"}, True)
            self.assertNotIn("。", r["text_zh"])
            self.assertTrue(r["text_zh"].startswith(self.cards[r["cards"][0]].feature.card.idol))
            self.assertNotIn(r["replacement"], {v.feature.card.card_id for v in (*self.active, self.guest)})

    def test_reasons_use_distinct_families_and_every_support_has_a_role(self):
        from agent.core.true_end.team_v2_explain import FAMILY
        cards = [r for r in self.result["reasons"] if r["kind"] == "card"]
        families = [FAMILY[r["metric"]] for r in cards]
        self.assertEqual(len(families), len(set(families)))
        self.assertEqual(len({r["cards"][0] for r in cards}), len(cards))
        roles = self.result["roles"]
        self.assertEqual([r["slot"] for r in roles], ["S1", "S2", "S3", "S4", "Guest"])
        self.assertTrue(all(r["role_zh"] for r in roles))
        self.assertEqual(roles[0]["card"], "s-sp")
        self.assertNotEqual(roles[0]["role_zh"], "可替换")

    def test_alternatives_differ_by_one_or_two_legal_cards(self):
        alts = self.result["alternatives"]
        self.assertTrue(1 <= len(alts) <= 3)
        main = {v.feature.card.card_id for v in (*self.active, self.guest)}
        for alt in alts:
            members = {*alt["team"]["active"], alt["team"]["guest"]}
            self.assertEqual(set(alt["swap"]["out"]), main - members)
            self.assertEqual(set(alt["swap"]["in"]), members - main)
            self.assertTrue(1 <= len(alt["swap"]["in"]) <= 2)
            self.assertEqual(len({self.idols[k] for k in (alt["team"]["p_card"], *members)}), 6)
            self.assertIn("得分", alt["text_zh"])
            self.assertIn(" → ", alt["text_zh"])
            for entry in (*alt["gains"], *alt["losses"]):
                self.assertEqual(set(entry), {"metric", "delta", "unit"})
            self.assertTrue(all(g["delta"] > 0 for g in alt["gains"]) and all(x["delta"] < 0 for x in alt["losses"]))

    def test_data_gap_is_reported_and_scored_as_zero(self):
        gaps = {row["card"]: row for row in self.result["data_gaps"]}
        self.assertIn("s-gap", gaps)
        panel = [g for g in gaps["s-gap"]["gaps"] if g["kind"] == "panel"]
        self.assertEqual(panel[0]["id"], "odd")
        self.assertEqual(panel[0]["scored_as"], "zero")
        self.assertEqual(gaps["s-gap"]["text_zh"], f"idol-030 · 未解析 {len(gaps['s-gap']['gaps'])} 项（按 0 计）")
        self.assertEqual(len(gaps["s-gap"]["items_zh"]), len(gaps["s-gap"]["gaps"]))
        self.assertIn("被动面板 odd（20 SP）", gaps["s-gap"]["items_zh"])

    def test_learn_plan_and_risk_shape(self):
        plan = self.result["learn_plan"]
        self.assertTrue(plan)
        self.assertEqual([x["order"] for x in plan], list(range(1, len(plan) + 1)))
        self.assertTrue(all(x["week_by"] in (22, 32) for x in plan))
        self.assertTrue(any(x["kind"] == "live_skill" and x["target"] for x in plan))
        risk = self.result["risk"]
        self.assertTrue(risk is None or {"kind", "metric", "value", "text_zh"} <= set(risk))

    def test_label_texts_are_plain(self):
        self.assertEqual(metric_text("sp_early", 140.2, "Da", 22), "SP +140（第 22 周前）")
        self.assertEqual(metric_text("opening_early", -.036, "Vi", 22), "起手 Vi 手牌 −3.6%（第 22 周前）")
        self.assertEqual(metric_text("passive", -.012, "Vo", 22), "决赛被动 −1.2%")


class GuestOnlyTests(unittest.TestCase):
    def test_v2_never_starts_a_support_character(self):
        cfg = GrowthConfig.from_dict(growth_input())
        cards = {"p": card("p", kind="P", idol="idol-001")}
        cards.update({f"s{i}": card(f"s{i}", idol=f"idol-0{10 + i}", mastery=5) for i in range(5)})
        cards[HAZUKI] = card(HAZUKI, idol="七草はづき", sp=80, mastery=40, multiplier=30)
        owned = {k: Ownership(k, 4, 80) for k in cards}
        result = search(cards, owned, ("p",), growth=cfg, config=SearchConfig(strategies=("VO",), candidate_per_role=4,
                                                                              evaluate_top=2, sensitivity=False),
                        exact_limit=3, explain=True)
        for team in (result["recommendation"], *result["alternatives"]):
            self.assertNotIn(HAZUKI, team["active"])
        for alt in result["explanation"]["alternatives"]:
            self.assertNotIn(HAZUKI, alt["team"]["active"])

    def test_shared_rule_in_config_edit_and_auto(self):
        self.assertTrue(guest_only(HAZUKI) and guest_only("2048040010") and not guest_only("2040040090"))
        team = {**pc.DEFAULT_TEAM, "mode": "manual", "p_card": "1040010010",
                "s_cards": [HAZUKI, "2040020010", "2040030010", "2040040010"], "guest": "2040050010"}
        with self.assertRaises(ValueError):
            pc.validate_team(team)
        pc.validate_team({**team, "s_cards": ["2040060010", "2040020010", "2040030010", "2040040010"], "guest": HAZUKI})
        problems = wte.team_rule_problems({"P": "1040010010", "S1": HAZUKI, "S2": "2040020010", "S3": "2040030010",
                                           "S4": "2040040010", "guest": "2040050010"})
        self.assertIn("team_S1_guest_only", problems)
        rows = {"1040010010": {"kind": "P", "idol": "a"}, HAZUKI: {"kind": "S", "idol": "はづき"},
                "2048040010": {"kind": "S", "idol": "あかね"}}
        rows.update({f"20400{i}0010": {"kind": "S", "idol": f"i{i}"} for i in range(2, 6)})
        owned = {"p": ["1040010010"], "s": [HAZUKI, "2048040010", *(f"20400{i}0010" for i in range(2, 6))]}
        chosen = auto_team.choose(owned, rows)
        self.assertEqual(len(chosen["s_cards"]), 4)
        self.assertFalse(any(guest_only(c) for c in chosen["s_cards"]))
        self.assertTrue(guest_only(chosen["guest"]))


class LearnPlanHandOffTests(unittest.TestCase):
    def nodes(self):
        return [wing_sp.SPNode("a", "live_skill", 30, 3.0, ("Vo",), source="s_other", name="アピールA"),
                wing_sp.SPNode("b", "live_skill", 30, 2.5, ("Vo",), source="s_other", name="アピールB")]

    def test_plan_absent_keeps_default_and_present_prefers_planned_skill(self):
        kwargs = dict(sp=30, primary="Vo", stat=300, cap=500)
        default = wing_sp.plan_sp(self.nodes(), **kwargs)
        same = wing_sp.plan_sp(self.nodes(), params={"learn_plan": []}, **kwargs)
        self.assertEqual(default, same)
        self.assertEqual(default.steps[0].node_id, "a")
        plan = [{"order": 1, "kind": "live_skill", "name": "アピールＢ", "target": True, "week_by": 22}]
        preferred = wing_sp.plan_sp(self.nodes(), params={"learn_plan": plan}, **kwargs)
        self.assertEqual(preferred.steps[0].node_id, "b")
        self.assertEqual(preferred.steps[0].tier, "main_skill")
        # A path-only entry (target False) does not steer the planner.
        path_only = wing_sp.plan_sp(self.nodes(), params={"learn_plan": [{**plan[0], "target": False}]}, **kwargs)
        self.assertEqual(path_only.steps[0].node_id, "a")

    def test_identity_match_wins_over_name(self):
        nodes = [replace(n, skill_identity=f"id-{n.id}", name="") for n in self.nodes()]
        ranks = wing_sp.learn_plan_ranks(nodes, [{"skill_identity": "id-b", "kind": "live_skill"}])
        self.assertEqual(ranks, {"b": 0})


class EngineSwitchTests(unittest.TestCase):
    def test_cli_output_schema_v2(self):
        from test_team_recommend import fixture_cards, fixture_map, owned, settings
        from tools import auto_team_propose as tool
        rec = {"cards": fixture_cards(), "id_map": fixture_map(), "settings": settings()}
        old = tool.propose(owned(), {}, "Vo", recommender=dict(rec), engine="old")
        self.assertEqual((old["version"], old["engine"]), (1, "true_end"))
        self.assertNotIn("reasons_v2", old)
        new = tool.propose(owned(), {}, "Vo", recommender=dict(rec))
        self.assertEqual((new["version"], new["engine"], new["reason"]), (2, "team_v2", "team_needs_confirmation"))
        for key in ("p_card", "s_cards", "guest"):
            self.assertIn(key, new["proposal"])
        for key in ("confidence", "reasons", "rejected_cards", "engine", "fallback_reason", "coverage", "needs_parsing",
                    "summary", "reasons_v2", "risk", "alternatives", "data_gaps", "learn_plan", "timing"):
            self.assertIn(key, new)
        self.assertTrue(all(isinstance(r, str) for r in new["reasons"]))
        self.assertTrue(set(new["timing"]) >= {"index_ms", "prepare_ms", "search_ms", "rerank_ms", "total_ms"})
        for r in new["reasons_v2"]:
            self.assertTrue(set(r) >= {"kind", "cards", "metric", "delta", "unit", "week", "text_zh"})
            self.assertTrue(all(c[:1] == "2" and len(c) == 10 for c in r["cards"]))   # wiki ids, not true_end keys
        for alt in new["alternatives"]:
            self.assertTrue({"id", "label", "proposal", "swap", "score_delta", "learn_plan", "text_zh"} <= set(alt))
            self.assertEqual(len(alt["proposal"]["s_cards"]), 4)
            for row in alt["learn_plan"]:
                self.assertTrue(row["card_id"][:1] in "12" and len(row["card_id"]) == 10)
        for row in new["learn_plan"]:
            self.assertTrue(row["card_id"][:1] in "12" and len(row["card_id"]) == 10)
        json.dumps(new, ensure_ascii=False)

    def test_data_root_env_moves_the_private_library(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            out = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); "
                                  "from agent.core import team_recommend as tr; print(tr.SCDB_ROOT)", str(ROOT)],
                                 env={**__import__("os").environ, "MAA_PRIVATE_ROOT": tmp}, capture_output=True,
                                 text=True, check=True)
            self.assertEqual(Path(out.stdout.strip()), Path(tmp).resolve() / "shinycolorsdb")
        source = (ROOT / "tools" / "auto_team_propose.py").read_text(encoding="utf-8")
        self.assertIn('"--data-root"', source)

    def test_engine_flag_and_host_setting(self):
        source = (ROOT / "tools" / "auto_team_propose.py").read_text(encoding="utf-8")
        self.assertIn('"--engine", choices=("old", "v2"), default="v2"', source)
        cs = (ROOT / "browser_host" / "Ui" / "UiTeamPropose.cs").read_text(encoding="utf-8")
        self.assertIn('"team_engine"', cs)
        # 2026-12-10 (227905c): the chosen engine is always passed, so 「old」 is no longer lost to the v2 default.
        self.assertIn('"--engine", engine', cs)
        protocol = json.loads((ROOT / "ui" / "protocol.json").read_text(encoding="utf-8"))
        self.assertEqual(protocol["commands"]["team.propose"]["params"]["properties"]["engine"]["enum"], ["old", "v2"])


if __name__ == "__main__":
    unittest.main()
