"""SP learning order (W.I.N.G. run of 2026-12-31): P-card petal, room below the cap, strong lines, unread labels."""
import dataclasses
import unittest

from agent.core import wing_nav as nav, wing_sp as sp, wing_skill_panel as wsp, wing_sp_view as view
from agent.core.wing_sp_catalog import bind_sp_catalog, load_sp_catalog
from tests.test_wing_sp_catalog import card, raw
from tests import test_wing_sp_runtime_routes as routes

N = sp.SPNode
P = "1049990010"


class ExtraEffectSkillTests(unittest.TestCase):
    """「Vo3.5倍アピール/リアクション回避率30%UP…」: the converter cannot interpret the extra effect."""

    def test_text_of_a_live_skill_gives_its_strongest_appeal(self):
        for text, want in (("Vo3.5倍アピール/リアクション回避率30%UP[1ターン]", (("Vo",), 3.5)),
                           ("Vocal3倍アピール/Visual2倍アピール/注目度50%UP", (("Vo",), 3.0)),
                           ("全観客にDa2倍アピール/Da最大2.5倍アピール[注目度が高い程効果UP]", (("Da",), 2.625)),
                           ("Visual最大5倍アピール[メンタルが少ないほど効果UP]", (("Vi",), 1.8)),
                           ("Vocal&Visual2.5倍アピール", (("Vo", "Vi"), 2.5)),
                           ("Excellent2倍アピール", ((), 2.0)), ("Vocal3.5倍アピ", (("Vo",), 3.5))):
            with self.subTest(text=text):
                got = wsp.classify_skill("技能", text)
                self.assertEqual((got["kind"], got["attributes"], got["multiplier"]), ("live_skill", *want))

    def petal(self):
        """P card: first node = such a Live skill, then a +150 cap."""
        c, r = card(P), raw(P)
        c["kind"] = "P"
        c["panels"][0].update(kind="unknown", effects={}, unsupported=["active not interpretable"])
        c["panels"][1].update(kind="cap", effects={"Vo": 50})
        c["panels"][2].update(kind="cap", effects={"Vo": 150})
        for panel, title, desc in zip(r["cardPanels"], ("ギンコ・ビローバ", "Vocal上限UP", "Vocal上限UP"),
                                      ("Vo3.5倍アピール/リアクション回避率30%UP[1ターン]", "Vocal上限＋50", "Vocal上限＋150")):
            panel.update(skillTitle=title, skillDesc=desc)
        return load_sp_catalog({"P": P, "S": [], "guest": None}, {P: {"limit_break": 3}}, cards={P: c}, raw_cards={P: r})

    def test_learned_first_node_opens_the_p_petal(self):
        catalog = self.petal()
        root = catalog["cards"][P]["nodes"]["scdb-11"]
        self.assertEqual((root["kind"], root["multiplier"]), ("live_skill", 3.5))
        here = wsp.slot_intent((1, -2))
        slots = {here: {"slot": [1, -2], "petal": "top_right", "cost": 0, "state": "learned"}}
        known = {here: {"name": "ギンコ・ビローバ", "kind": "live_skill", "attributes": ["Vo"], "value": 3.5,
                        "multiplier": 3.5, "cost": 10, "state": "learned"}}
        bound = bind_sp_catalog(catalog, slots, known, petal_cards={"top_right": P}, learned={here})
        self.assertEqual(bound["screen_map"][f"catalog:{P}:scdb-11"], here)
        self.assertEqual(bound["graph"][f"catalog:{P}:scdb-21"]["requires"], ())
        self.assertEqual(bound["graph"][f"catalog:{P}:scdb-31"]["cost"], 50)

    def test_a_node_without_a_kind_is_matched_by_its_name(self):
        catalog = self.petal()
        catalog["cards"][P]["nodes"]["scdb-11"].update(kind=None, value=None, multiplier=None, attributes=())
        here = wsp.slot_intent((1, -2))
        slots = {here: {"slot": [1, -2], "petal": "top_right", "cost": 0, "state": "learned"}}
        known = {here: {"name": "ギンコ・ビローバ", "kind": "live_skill", "value": 3.5, "state": "learned"}}
        bound = bind_sp_catalog(catalog, slots, known, petal_cards={"top_right": P}, learned={here})
        self.assertIn(f"catalog:{P}:scdb-11", bound["screen_map"])


class RoomBelowTheCapTests(unittest.TestCase):
    HELD = [sp.LiveSkill("a", "Vo", 3.5), sp.LiveSkill("b", "Vo", 3.5), sp.LiveSkill("c", "Vo", 5.0),
            sp.LiveSkill("d", "Vo", 3.0)]

    def plan(self, nodes, points, stat, cap, *, held=(), preview=None, future=400, final=1600):
        return sp.plan_sp(nodes, sp=points, primary="Vo", stat=stat, cap=cap, skills=held, projected_stat=preview,
                          final_stat=final, future_sp=future)

    def line(self):
        """A 5x skill behind 90 SP of path: 140 SP."""
        return [N("s20", "cap_up", 20, 50.0, ("Vo",)), N("s30", "passive", 30, .12, ("Vo",), requires=("s20",)),
                N("s40", "live_skill", 40, 3.5, ("Vo",), requires=("s20", "s30")),
                N("s50", "live_skill", 50, 5.0, ("Vo",), requires=("s20", "s30", "s40"))]

    def test_at_the_cap_sp_is_not_kept_for_a_dearer_target(self):
        nodes = [N("p1", "passive", 40, 0.0, ()), N("p2", "passive", 40, 0.0, (), requires=("p1",)),
                 N("deep", "cap_up", 50, 250.0, ("Vo",), requires=("p1", "p2")), N("cap", "cap_up", 30, 25.0, ("Vo",))]
        for preview in (None, 1064, 1122):               # unknown, an audition, a lesson
            with self.subTest(preview=preview):
                plan = self.plan(nodes, 121, 1064, 1064, held=self.HELD, preview=preview)
                self.assertEqual([s.node_id for s in plan.steps], ["cap"])
        # a week of room left: wait for the +250
        waits = self.plan(nodes, 121, 990, 1064, held=self.HELD, preview=1040)
        self.assertEqual((waits.steps, waits.sp_left), ((), 121))

    def test_with_room_left_the_strong_skill_comes_before_caps(self):
        nodes = [*self.line(), N("p30", "cap_up", 30, 50.0, ("Vo",), source="p_card"),
                 N("p31", "cap_up", 30, 50.0, ("Vo",), source="p_card"),
                 N("p90", "cap_up", 90, 150.0, ("Vo",), source="p_card", requires=("p30", "p31"))]
        plan = self.plan(nodes, 160, 466, 576, preview=524)
        self.assertEqual([s.node_id for s in plan.steps], ["s20", "s30", "s40", "s50"])
        # close to the cap: caps first
        close = self.plan(nodes, 160, 560, 576, preview=618)
        self.assertEqual(close.steps[0].category, "cap_up")

    def test_strong_line_before_small_caps(self):
        """Twilight cards: +50 (40 SP) then +75 (50 SP) beat lone +25 nodes of ordinary cards per SP."""
        nodes = [N("n1", "cap_up", 20, 25.0, ("Vo",)), N("n2", "cap_up", 20, 25.0, ("Vo",)),
                 N("t40", "cap_up", 40, 50.0, ("Vo",)), N("t50", "cap_up", 50, 75.0, ("Vo", "Me"), requires=("t40",))]
        plan = self.plan(nodes, 173, 906, 906, held=self.HELD, preview=960)
        self.assertEqual([s.node_id for s in plan.steps][:2], ["t40", "t50"])

    def test_a_target_seen_on_screen_goes_before_an_equal_unseen_one(self):
        nodes = [N("catalog", "live_skill", 40, 5.0, ("Vo",), on_screen=False), N("seen", "live_skill", 40, 5.0, ("Vo",))]
        self.assertEqual(self.plan(nodes, 50, 466, 676).steps[0].node_id, "seen")


class UnreadLabelTests(unittest.TestCase):
    """The small view missed the label of an open node that the default view of the same visit had read."""

    def hidden_route(self, **kw):
        return routes.RuntimeRoutesTests().hidden_route(**kw)

    def small(self, slots):
        return {"sp": 60, "panel": {"canonical": True, "view": "small", "slots": slots}, "skill_info": None,
                "skill_text": None}

    def test_label_read_in_the_default_view_stays_a_target(self):
        rt, cap, action = self.hidden_route(lb=1, small=True)
        self.assertEqual(action.reason, "sp_zoom_out_session")
        other = wsp.slot_intent((2, -3))
        rt.memory.sp_session["skipped"] = [wsp.slot_intent((-2, 1))]
        picked = rt.decide("Review", self.small({other: {"slot": [2, -3], "petal": "top_right", "cost": 30,
                                                         "state": "unreachable"}}))
        self.assertEqual((picked.intent, picked.reason), (view.action_intent((2, 1)), "sp_select"))

    def test_node_from_the_card_data_is_tapped_at_its_place_and_checked(self):
        rt, cap, _ = self.hidden_route(lb=1, small=True)
        root = wsp.slot_intent((-2, 1))
        rt.memory.sp_session.update(wide_slots={}, catalog={}, slots_seen={})
        picked = rt.decide("Review", self.small({}))
        self.assertEqual((picked.intent, picked.reason), (view.action_intent((-2, 1)), "sp_select"))
        bar = {**self.small({}), "skill_info": {"cost": 10, "state": "learnable"}}
        wrong = rt.decide("Review", {**bar, "skill_text": {"name": "Vocal50%UP", "kind": "passive"}})
        self.assertNotEqual(wrong.intent, "skill_learn")          # another node: nothing is learnt
        rt, cap, _ = self.hidden_route(lb=1, small=True)
        rt.memory.sp_session.update(wide_slots={}, catalog={}, slots_seen={})
        rt.decide("Review", self.small({}))
        learn = rt.decide("Review", {**bar, "skill_text": {"name": "Vocal上限UP", "kind": "cap_up", "value": 25,
                                                          "attributes": ["Vo"]}})
        self.assertEqual((learn.intent, rt.memory.sp_session["learning"]["intent"]), ("skill_learn", root))


class CapBehindAWeakSkillTests(unittest.TestCase):
    """The game takes one of the four held skills for a fifth: a big cap behind a 2.5x skill is worth the weakest."""
    HELD = RoomBelowTheCapTests.HELD

    def nodes(self, raise_):
        return [N("w20", "live_skill", 20, 2.5, ("Vo",)), N("w30", "cap_up", 30, raise_, ("Vo",), requires=("w20",))]

    def plan(self, raise_, stat=1000):
        return sp.plan_sp(self.nodes(raise_), sp=60, primary="Vo", stat=stat, cap=1000, skills=self.HELD,
                          projected_stat=stat, final_stat=1500, future_sp=200)

    def test_the_weakest_skill_is_given_up_for_a_big_cap(self):
        plan = self.plan(100.0)
        self.assertEqual([(s.node_id, s.forget, s.reason) for s in plan.steps][0], ("w20", "d", sp.TRADE_REASON))
        self.assertEqual(plan.steps[1].node_id, "w30")
        self.assertEqual(sorted(k.multiplier for k in plan.skills_after), [2.5, 3.5, 3.5, 5.0])

    def test_not_for_a_small_cap_or_far_from_the_cap(self):
        self.assertEqual(self.plan(25.0).steps, ())
        self.assertEqual(self.plan(100.0, stat=600).steps, ())

    def test_the_forget_page_accepts_the_planned_trade_only(self):
        rows = [{"row": i, "name": n, "attributes": ("Vo",), "multiplier": m}
                for i, (n, m) in enumerate((("a", 3.5), ("b", 3.5), ("c", 5.0), ("d", 3.0)), 1)]
        self.assertIsNone(wsp.choose_forget(rows, 2.5, "Vo", new_attributes=("Vo",))["row"])
        self.assertEqual(wsp.choose_forget(rows, 2.5, "Vo", new_attributes=("Vo",), trade=True)["row"], 4)
        unread = [dict(rows[0], multiplier=None), *rows[1:]]
        self.assertIsNone(wsp.choose_forget(unread, 2.5, "Vo", new_attributes=("Vo",), trade=True)["row"])


class StrongSkillAgainstACapTests(unittest.TestCase):
    """At the cap a 4.5x skill for a 2.5x slot is worth several times a deep +50 per SP; caps used to win every time."""
    HELD = (sp.LiveSkill("a", "Vo", 3.0), sp.LiveSkill("b", "Vo", 4.0), sp.LiveSkill("c", "Vo", 2.8),
            sp.LiveSkill("d", "Vo", 2.5))

    def plan(self, skill, raise_, **params):
        nodes = [N("skill", "live_skill", 140, skill, ("Vo",)), N("cap", "cap_up", 140, raise_, ("Vo",))]
        return sp.plan_sp(nodes, sp=140, primary="Vo", stat=1000, cap=1000, skills=self.HELD, projected_stat=1000,
                          final_stat=1500, future_sp=200, params={**sp.DEFAULT_SP_PARAMS, **params})

    def test_the_much_stronger_skill_goes_first(self):
        self.assertEqual([s.node_id for s in self.plan(5.5, 50.0).steps], ["skill"])

    def test_a_small_gain_leaves_the_cap_first(self):
        self.assertEqual([s.node_id for s in self.plan(3.0, 50.0).steps], ["cap"])
        self.assertEqual([s.node_id for s in self.plan(5.5, 200.0).steps], ["cap"])

    def test_caps_first_setting_is_kept(self):
        order = ("p_card", "cap", *(t for t in sp.TIERS if t not in ("p_card", "cap")))
        self.assertEqual([s.node_id for s in self.plan(5.5, 50.0, tier_order=order).steps], ["cap"])


class SharedSkillNameTests(unittest.TestCase):
    """The same skill on two cards is learnt once: the line that opens the other card's cap is the cheaper one."""

    def test_the_line_with_the_shared_skill_is_taken(self):
        held = (sp.LiveSkill("a", "Vo", 3.5), sp.LiveSkill("b", "Vo", 3.5), sp.LiveSkill("c", "Vo", 5.0),
                sp.LiveSkill("d", "Vo", 1.0))
        nodes = [N("s1", "live_skill", 30, 2.5, ("Vo",), skill_identity="appeal4"),
                 N("s1cap", "cap_up", 60, 70.0, ("Vo",), requires=("s1",)),
                 N("s2", "live_skill", 30, 2.5, ("Vo",), skill_identity="appeal4"),
                 N("s2cap", "cap_up", 60, 70.0, ("Vo",), requires=("s2",)),
                 N("lone", "live_skill", 30, 2.5, ("Vo",), skill_identity="other"),
                 N("lonecap", "cap_up", 60, 75.0, ("Vo",), requires=("lone",))]
        def first(**params):
            plan = sp.plan_sp(nodes, sp=90, primary="Vo", stat=1000, cap=1000, skills=held, projected_stat=1000,
                              final_stat=1500, future_sp=200,
                              params={**sp.DEFAULT_SP_PARAMS, "skill_over_cap_ratio": None, **params})
            return [s.node_id for s in plan.steps]
        self.assertIn(first(), (["s1", "s1cap"], ["s2", "s2cap"]))
        self.assertEqual(first(shared_skill_saving=0), ["lone", "lonecap"])


class LessonAtTheCapTests(unittest.TestCase):
    """2026-12-31 live: Vo 1064/1064 with 121-233 SP; the game shows no gain on a capped lesson, so three weeks of Vo
    lessons were taken without opening the panel."""

    def decide(self, sp_, stat=1064, preview=None, fans=100_000):
        from agent.core import wing_policy as wp
        from tests.test_wing_score import rooms
        from tests.test_wing_te_rules import run_state
        options = tuple(dataclasses.replace(o, preview=preview or {}, level=3) if o.id == "lesson_vo" else o
                        for o in rooms(vo=(40, 3)))
        return wp.decide(run_state(3, 3, fans, stat, sp=sp_, options=options, stamina=90, stat_caps={"Vo": 1064}),
                         "vo_score")

    def test_sp_is_spent_before_a_lesson_that_gains_nothing(self):
        for stat in (1064, 1070):                       # the cap also rises by itself: the read one can be behind
            self.assertEqual(self.decide(121, stat).rule, "primary_at_cap_spend_sp_first")

    def test_room_left_or_no_sp_keeps_the_week(self):
        self.assertNotEqual(self.decide(121, 900, {"Vo": 40}).kind, "spend_sp")
        self.assertNotEqual(self.decide(10).kind, "spend_sp")


class NodeChoiceTests(unittest.TestCase):
    def test_fifth_row_of_a_p_card_without_a_tap_target_is_left_out(self):
        runtime = nav.WingNavRuntime.__new__(nav.WingNavRuntime)
        runtime.memory = nav.RunMemory(strategy="vo_score", goal="true_end")
        entry = {"kind": "live_skill", "value": 4.5, "attributes": ["Vo"], "cost": 60, "name": "x++"}
        ids = ("catalog:1040280020:scdb-52", "catalog:1040280020:scdb-54")
        graph = {i: {"blocked": False, "requires": ()} for i in ids}
        nodes = runtime._sp_nodes(graph, {}, {i: entry for i in ids}, [], 200, True)
        self.assertEqual([n.id for n in nodes], [ids[1]])

    def test_strong_p_passives_come_with_the_live_skills_and_before_support_ones(self):
        """2026-12-31 live (a P card this strong gains far more than the S cards): 140 SP went to a support skill
        while the P card's 120 / 150 / 200 % passives waited for the leftover SP."""
        nodes = [N("p120", "passive", 50, 0.36, ("Vo",), source="p_card", turn_buff=0.29),
                 N("p200", "passive", 60, 0.70, ("Vo",), source="p_card", turn_buff=0.41),
                 N("s_cap", "cap_up", 40, 25, ("Vo",), source="s_other"),
                 N("s_skill", "live_skill", 100, 4.0, ("Vo",), requires=("s_cap",), source="s_other"),
                 N("weak", "passive", 40, 0.1, ("Vo",), source="s_other", turn_buff=0.05)]
        held = [sp.LiveSkill(f"h{i}", "Vo", 4.0) for i in range(4)]
        plan = sp.plan_sp(nodes, sp=110, primary="Vo", stat=600, cap=1000, skills=held, final_stat=1000, future_sp=300)
        self.assertEqual({s.node_id for s in plan.steps}, {"p120", "p200"})

    def test_off_attribute_p_skill_is_left_when_told_so(self):
        nodes = [N("vi", "live_skill", 20, 5.6, ("Vi",), source="p_card")]
        for allowed, want in ((True, ["vi"]), (False, [])):
            plan = sp.plan_sp(nodes, sp=60, primary="Vo", stat=400, cap=900, skills=(), final_stat=1500, future_sp=200,
                              params={"p_card_any_attribute": allowed})
            self.assertEqual([s.node_id for s in plan.steps], want)


if __name__ == "__main__":
    unittest.main()
