"""SP panel binding and cap lines (live 2026-11-28, user: 「需要一个个点panel查看」「上限从20的点到尽头50的加100上限」).

The run spent 15 inspect taps on 5 petals: each read had to name one card on its own, cards bound to other petals stayed
candidates, and the cheapest (ring-2 「Vocal上限UP」) nodes were tapped first. Cap paths were clamped to the projected
overflow, so lone +20 nodes out-ranked the +100 end of a line.
"""
from __future__ import annotations

import unittest

from agent.core import wing_sp as sp
from agent.core.wing_sp_catalog import bind_sp_catalog, inspect_score, team_petals


def node(name, row, cost=30):
    return {"name": name, "kind": "cap_up", "attributes": ("Vo",), "value": None, "cost": cost,
            "position": {"row": row, "column": 1}, "unlocked_lb": True}


def catalog(cards):
    return {"cards": {cid: {"nodes": {f"p{i}": n for i, n in enumerate(nodes)}, "topology": {}}
                      for cid, nodes in cards.items()}}


CARDS = catalog({
    "P": [node("Pskill", 1)],
    "A": [node("Vocal上限UP", 1), node("Vocal50%UP", 3), node("askill", 4)],
    "B": [node("Vocal上限UP", 1), node("Vocal50%UP", 3), node("bskill", 4)],
    "C": [node("Vocal上限UP", 1), node("Vocal100%UP", 3), node("cskill", 4)],
    "D": [node("Vocal上限UP", 1), node("Vocal100%UP", 3), node("dskill", 4)],
    "E": [node("Vocal上限UP", 1), node("Vocal120%UP", 3), node("eskill", 4)],
})


def read(intent, petal, name):
    return {intent: {"petal": petal, "cost": 30, "slot": [0, 0]}}, {intent: {"name": name, "kind": "cap_up",
                                                                         "attributes": ("Vo",)}}


def merge(*reads):
    slots, known = {}, {}
    for s, k in reads:
        slots.update(s)
        known.update(k)
    return slots, known


class BindingTests(unittest.TestCase):
    def test_reads_of_one_petal_intersect(self):
        slots, known = merge(read("r1", "right", "Vocal上限UP"), read("r2", "right", "Vocal50%UP"))
        bound = bind_sp_catalog(CARDS, slots, known, petal_cards={"top_right": "P", "left": "B"})
        self.assertEqual(bound["bindings"]["right"], "A")      # {A,B,C,D,E} ∩ {A,B}, B bound to left

    def test_ambiguous_petal_reports_its_candidates(self):
        slots, known = merge(read("r1", "right", "Vocal50%UP"))
        bound = bind_sp_catalog(CARDS, slots, known, petal_cards={"top_right": "P"})
        self.assertNotIn("right", bound["bindings"])
        self.assertEqual(bound["petal_candidates"]["right"], ["A", "B"])

    def test_last_petal_takes_the_last_card(self):
        slots, known = merge(read("r1", "right", "askill"), read("r2", "bottom_right", "bskill"),
                             read("r3", "bottom_left", "cskill"), read("r4", "left", "dskill"))
        bound = bind_sp_catalog(CARDS, slots, known, petal_cards={"top_right": "P"})
        self.assertEqual(bound["bindings"], {"top_right": "P", "right": "A", "bottom_right": "B",
                                             "bottom_left": "C", "left": "D", "top_left": "E"})

    def test_outer_ring_tells_cards_apart_better(self):
        cands = ["A", "B", "C", "D", "E"]
        self.assertEqual(inspect_score(CARDS, cands, 2), 5.0)                 # ring 2: every card 「Vocal上限UP」
        self.assertLess(inspect_score(CARDS, cands, 5), inspect_score(CARDS, cands, 4))
        self.assertLess(inspect_score(CARDS, cands, 4), inspect_score(CARDS, cands, 2))


class UnitOrderTests(unittest.TestCase):
    """The petals run clockwise from P (top_right): S1, S2, S3, S4, guest (top_left)."""
    TEAM = {"P": "P", "S": ["A", "B", "C", "D"], "guest": "E"}

    def test_team_petals_clockwise(self):
        self.assertEqual(team_petals(self.TEAM), {"top_right": "P", "right": "A", "bottom_right": "B",
                                                  "bottom_left": "C", "left": "D", "top_left": "E"})
        self.assertEqual(team_petals({"P": "P", "S": ["A"], "guest": "E"}), {})

    def test_unit_order_binds_without_reads(self):
        order = team_petals(self.TEAM)
        bound = bind_sp_catalog(CARDS, {}, {}, petal_cards=order, assumed=tuple(order))
        self.assertEqual((bound["bindings"], bound["petal_conflict"]), (order, []))

    def test_contradicting_read_falls_back_to_reading(self):
        order = team_petals(self.TEAM)
        slots, known = merge(read("r1", "right", "bskill"))          # B's skill on S1's petal
        bound = bind_sp_catalog(CARDS, slots, known, petal_cards=order, assumed=tuple(p for p in order if p != "top_right"))
        self.assertEqual(bound["petal_conflict"][0]["petal"], "right")
        self.assertEqual(bound["bindings"], {"top_right": "P", "right": "B"})


class WholeRunPlanTests(unittest.TestCase):
    def nodes(self):
        return [sp.SPNode("l20", "cap_up", 20, 20.0, ("Vo",)),
                sp.SPNode("l30", "cap_up", 30, 25.0, ("Vo",), requires=("l20",)),
                sp.SPNode("l40", "cap_up", 40, 30.0, ("Vo",), requires=("l20", "l30")),
                sp.SPNode("l50", "cap_up", 50, 100.0, ("Vo",), requires=("l20", "l30", "l40"))]

    def test_schedule_covers_the_run_and_steps_follow_it(self):
        plan = sp.plan_sp(self.nodes(), sp=60, primary="Vo", stat=800, cap=900, final_stat=1100, future_sp=200)
        self.assertEqual([s.node_id for s in plan.schedule], ["l20", "l30", "l40", "l50"])
        self.assertIn("whole_run_plan", plan.reasons)
        self.assertEqual([s.node_id for s in plan.steps], [s.node_id for s in plan.schedule][:len(plan.steps)])

    def test_last_chance_has_no_schedule(self):
        plan = sp.plan_sp(self.nodes(), sp=60, primary="Vo", stat=800, cap=900, final_stat=1100, future_sp=0)
        self.assertEqual(plan.schedule, ())


class CapLineTests(unittest.TestCase):
    def test_line_to_the_plus_100_beats_lone_small_caps(self):
        nodes = [sp.SPNode("a20", "cap_up", 20, 20.0, ("Vo",)), sp.SPNode("b20", "cap_up", 20, 20.0, ("Vo",)),
                 sp.SPNode("l20", "cap_up", 20, 20.0, ("Vo",)),
                 sp.SPNode("l30", "cap_up", 30, 25.0, ("Vo",), requires=("l20",)),
                 sp.SPNode("l40", "cap_up", 40, 30.0, ("Vo",), requires=("l20", "l30")),
                 sp.SPNode("l50", "cap_up", 50, 100.0, ("Vo",), requires=("l20", "l30", "l40"))]
        # overflow of only 60: clamped to it, every path was worth <= 60 and the lone +20s won per SP
        plan = sp.plan_sp(nodes, sp=140, primary="Vo", stat=800, cap=900, final_stat=960)
        self.assertEqual({s.node_id for s in plan.steps}, {"l20", "l30", "l40", "l50"})

    def test_no_overflow_no_cap(self):
        nodes = [sp.SPNode("l20", "cap_up", 20, 20.0, ("Vo",))]
        plan = sp.plan_sp(nodes, sp=140, primary="Vo", stat=780, cap=900, final_stat=790)   # +100 margin still under the cap
        self.assertEqual(plan.steps, [] if isinstance(plan.steps, list) else ())


class CapJumpTests(unittest.TestCase):
    """With strong skills a cap may go first; weak skills keep the Live skill first."""

    def plan(self, held, new_mult):
        skills = [sp.LiveSkill(f"h{i}", "Vo", held) for i in range(4)]
        nodes = [sp.SPNode("live", "live_skill", 50, new_mult, ("Vo",), source="s_main"),
                 sp.SPNode("cap", "cap_up", 50, 100.0, ("Vo",))]
        return sp.plan_sp(nodes, sp=50, primary="Vo", stat=1600, cap=1600, skills=skills, final_stat=1850,
                          params={"caps_first_near_cap": False})

    def test_weak_skills_learn_the_skill(self):
        # +1.0x × 1600 = 32/SP against 100 kept × 8 = 16/SP
        self.assertEqual([s.node_id for s in self.plan(2.0, 3.0).steps], ["live"])

    def test_strong_skills_take_the_cap(self):
        # +0.4x × 1600 = 12.8/SP against 100 × 12 = 24/SP (>= 1.5 × 12.8)
        self.assertEqual([s.node_id for s in self.plan(3.0, 3.4).steps], ["cap"])

    def test_jump_off(self):
        skills = [sp.LiveSkill(f"h{i}", "Vo", 3.0) for i in range(4)]
        nodes = [sp.SPNode("live", "live_skill", 50, 3.4, ("Vo",), source="s_main"),
                 sp.SPNode("cap", "cap_up", 50, 100.0, ("Vo",))]
        plan = sp.plan_sp(nodes, sp=50, primary="Vo", stat=1600, cap=1600, skills=skills, final_stat=1850,
                          params={"caps_first_near_cap": False, "cap_jump_ratio": None})
        self.assertEqual([s.node_id for s in plan.steps], ["live"])


if __name__ == "__main__":
    unittest.main()


class ResumeContextTests(unittest.TestCase):
    """2026-11-28: a Produce started without owned-card data resumes once Lv/凸 are known; a real change still stops."""

    def test_filled_levels_are_not_a_change(self):
        from agent.core.wing_custom import context_changed
        team = {"P": "p", "S": ["a", "b", "c", "d"], "guest": "g"}
        saved = {"team": team, "difficulty": "middle", "levels": {}}
        now = {"team": team, "difficulty": "middle", "levels": {"a": {"level": 80, "limit_break": 4}}}
        self.assertFalse(context_changed(saved, now))
        self.assertTrue(context_changed({**now, "levels": {"a": {"level": 80, "limit_break": 3}}}, now))
        self.assertTrue(context_changed(saved, {**now, "difficulty": "hard"}))
        self.assertTrue(context_changed(saved, {**now, "team": {**team, "guest": "x"}}))

    def test_filled_empty_support_snapshot_is_not_a_change(self):
        from agent.core.wing_custom import context_changed
        saved = {"team": {"P": "p", "S": [], "guest": None}, "difficulty": "middle", "levels": {}}
        now = {"team": {"P": "p", "S": ["a", "b", "c", "d"], "guest": "g"}, "difficulty": "middle", "levels": {}}
        self.assertFalse(context_changed(saved, now))
        self.assertTrue(context_changed(saved, {**now, "team": {**now["team"], "P": "other"}}))
        self.assertTrue(context_changed(now, {**now, "team": {**now["team"], "S": ["a", "b", "c", "z"]}}))
        partial = {**saved, "team": {**saved["team"], "S": ["c"]}}
        self.assertFalse(context_changed(partial, now))
        self.assertTrue(context_changed(partial, {**now, "team": {**now["team"], "S": ["a", "b", "d", "z"]}}))
        self.assertFalse(context_changed(now, {**now, "team": {**now["team"], "S": ["d", "c", "b", "a"]}}))

    def test_restore_memory_allows_filled_snapshot_and_gates_when_unobserved(self):
        import json
        import tempfile
        from pathlib import Path
        from agent.core import produce_config as pc, wing_custom as wcu, wing_nav as nav
        p, s, g = "1030010010", ["2040170060", "2050250010", "2040200070", "2040260070"], "2040910010"
        context = {"team": {"P": p, "S": [s[1]], "guest": None}, "difficulty": "middle", "levels": {p: {"level": 60}}}
        saved_ident = {"p_card": p, "difficulty": "middle", "run_id": "r1", "source": "start", "scenario": "wing",
                       "verified_context": context}
        mem_data = {"produce": saved_ident, "wins": []}
        with tempfile.TemporaryDirectory() as tmp:
            mem_path = Path(tmp) / "memory.json"
            mem_path.write_text(json.dumps(mem_data), encoding="utf-8")
            cfg = pc.ProduceConfig.from_dict({**pc.default_config("true_end"), "difficulty": "middle",
                                               "team": {"mode": "manual", "p_card": p, "s_cards": s, "guest": g, "primary_stat": "Vo"}})
            sess = wcu.WingSession()
            rt = nav.WingNavRuntime.from_produce_config(cfg, options=nav.RunOptions(mode="attach", verify_resume=True))
            sess._restore_memory(rt, mem_path)
            self.assertTrue(rt._resume_team_needed())
            self.assertEqual(rt.memory.produce["verified_context"], context)
            self.assertEqual(rt.decide("Live").reason, "resume_team_unverified")
            self.assertEqual(rt.decide("Schedule").intent, "page_return")
            cards = {slot: {"status": "accepted", "card_id": card} for slot, card in
                     zip(("P", "S1", "S2", "S3", "S4", "guest"), (p, *s, g))}
            self.assertEqual(rt.decide("UnitCheck", {"unit_cards": cards}).intent, "page_return")
            self.assertFalse(rt._resume_team_needed())
            # When team_observed matches current team, verified_context completes immediately without rechecking UnitCheck.
            mem_path.write_text(json.dumps({**mem_data, "team_observed": {"P": p, "S": list(reversed(s)), "guest": g}}),
                                encoding="utf-8")
            rt2 = nav.WingNavRuntime.from_produce_config(cfg, options=nav.RunOptions(mode="attach", verify_resume=True))
            sess._restore_memory(rt2, mem_path)
            self.assertFalse(rt2._resume_team_needed())
            wrong_team = {"P": p, "S": s, "guest": "2040040090"}
            mem_path.write_text(json.dumps({**mem_data, "team_observed": wrong_team}), encoding="utf-8")
            rt3 = nav.WingNavRuntime.from_produce_config(cfg, options=nav.RunOptions(mode="attach", verify_resume=True))
            with self.assertRaisesRegex(ValueError, "已读编队与设置不一致"):
                sess._restore_memory(rt3, mem_path)

    def test_adopt_identity_records_observed_start_unit_cards(self):
        from agent.core import wing_nav as nav
        from agent.core import wing_skill_catalog, wing_team_profile
        from types import SimpleNamespace
        from unittest.mock import patch
        rt = nav.WingNavRuntime(nav.RunMemory(team_slots={"P": "1030010010", "S": [], "guest": None}, target_unit=5),
                                options=nav.RunOptions(mode="start"))
        unit_cards = {k: {"status": "accepted", "card_id": v} for k, v in (
            ("P", "1030010010"), ("S1", "2040170060"), ("S2", "2050250010"),
            ("S3", "2040200070"), ("S4", "2040260070"), ("guest", "2040910010"))}
        readings = {"unit_cards": unit_cards, "unit_index": 5}
        self.assertEqual(rt._decide_unit(readings).intent, "unit_next")
        profile = SimpleNamespace(supports={unit_cards["S1"]["card_id"]: object()})
        built = SimpleNamespace(profile=profile, complete=True, unknowns=[], sources={})
        with patch.object(wing_team_profile, "build_team_profile", return_value=built):
            rt.adopt_identity("start")
        self.assertIs(rt.policy_params["score_team"], profile)
        self.assertEqual(rt.memory.team_observed, {
            "P": "1030010010",
            "S": ["2040170060", "2050250010", "2040200070", "2040260070"],
            "guest": "2040910010",
        })
        with patch.object(wing_skill_catalog, "build_catalog", return_value={}) as catalog:
            rt._skill_catalog()
        self.assertEqual(catalog.call_args.args[0], tuple(c["card_id"] for c in unit_cards.values()))

        other_run = nav.WingNavRuntime(nav.RunMemory(team_slots=rt.memory.team_slots, target_unit=5), options=rt.options)
        self.assertEqual(other_run._decide_unit(readings).intent, "unit_next")
        partial = {**readings, "unit_cards": {"P": unit_cards["P"]}}
        self.assertEqual(other_run._decide_unit(partial).intent, "unit_next")
        other_run.adopt_identity("start")
        self.assertIsNone(other_run.memory.team_observed)


class SupportLimitTests(unittest.TestCase):
    def test_replacement_beyond_the_limit_is_allowed(self):
        """2026-11-28 live HubFinal: 4 held (basic 1.0x + 3 support), にゃん 3.5x forgets the 1.0x."""
        held = [sp.LiveSkill("ボーカルアピール", "Vo", 1.0), sp.LiveSkill("HoPPoPらびっつ", "Vo", 4.0),
                sp.LiveSkill("murmurmaid", "Vo", 2.8), sp.LiveSkill("かわいいひと", "Vo", 2.5)]
        nodes = [sp.SPNode("nyan", "live_skill", 40, 3.5, ("Vo",), source="s_main")]
        plan = sp.plan_sp(nodes, sp=121, primary="Vo", stat=978, cap=1000, skills=held, future_sp=0, last_chance=True,
                          params={"support_skill_names": ("HoPPoPらびっつ", "murmurmaid", "かわいいひと", "にゃんにゃんにゃ~ん♡")})
        self.assertEqual([(s.node_id, s.forget) for s in plan.steps], [("nyan", "ボーカルアピール")])

    def test_free_slot_respects_the_limit(self):
        held = [sp.LiveSkill("a", "Vo", 2.5), sp.LiveSkill("b", "Vo", 2.8)]
        nodes = [sp.SPNode("c", "live_skill", 40, 3.0, ("Vo",), source="s_main")]
        plan = sp.plan_sp(nodes, sp=100, primary="Vo", stat=500, cap=1000, skills=held, future_sp=0, last_chance=True,
                          params={"support_skill_names": ("a", "b", "c")})
        self.assertEqual(plan.steps, ())


class SlotPositionTests(unittest.TestCase):
    """2026-11-28 live (new machine): bound petals still need each slot tied to its panel; the info-bar reads of the
    10-25..11-28 runs give the rule (row = ring - 1, column = clockwise order in the ring)."""
    OBSERVED = {(-1, 4): (1, 1), (-2, 5): (2, 2), (-3, 6): (3, 3), (-4, 7): (4, 4), (1, 4): (1, 1), (-2, 1): (1, 1),
                (-3, 0): (2, 2), (-3, 2): (2, 1), (-4, 1): (3, 2), (-4, 3): (3, 1), (-5, 2): (4, 2), (-5, 4): (4, 1),
                (2, 1): (1, 1), (3, 0): (2, 1), (3, 2): (2, 2), (4, -1): (3, 1), (4, 1): (3, 2), (4, 3): (3, 3),
                (5, 0): (4, 2), (5, 4): (4, 4), (-1, -2): (1, 1), (-2, -3): (2, 1), (-1, -4): (2, 2), (-3, -4): (3, 1),
                (-2, -5): (3, 2), (1, -2): (1, 1)}

    def test_rule_matches_every_read_pair(self):
        from agent.core.wing_skill_panel import slot_position
        self.assertEqual({s: slot_position(s) for s in self.OBSERVED}, self.OBSERVED)

    def test_bound_petal_maps_slots_without_reads(self):
        cards = {"cards": {"A": {"nodes": {"scdb-11": node("Vocal上限UP", 1), "scdb-21": {**node("x", 2), "position": {"row": 2, "column": 1}},
                                           "scdb-22": {**node("y", 2), "position": {"row": 2, "column": 2}}},
                                 "topology": {}}}}
        slots = {"s11": {"slot": [2, 1], "petal": "right", "cost": 20, "state": "open"},
                 "s21": {"slot": [3, 0], "petal": "right", "cost": 30, "state": "unreachable"},
                 "s22": {"slot": [3, 2], "petal": "right", "cost": 30, "state": "unreachable"}}
        bound = bind_sp_catalog(cards, slots, {}, petal_cards={"right": "A"})
        self.assertEqual(bound["screen_map"], {"catalog:A:scdb-11": "s11", "catalog:A:scdb-21": "s21",
                                               "catalog:A:scdb-22": "s22"})
        # a read that contradicts the panel at that position leaves the slot unmatched
        bound = bind_sp_catalog(cards, slots, {"s21": {"name": "y", "kind": "cap_up", "attributes": ("Vo",)}},
                                petal_cards={"right": "A"})
        self.assertNotIn("catalog:A:scdb-21", bound["screen_map"])
