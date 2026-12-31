"""W.I.N.G. support-skill interpretation and W.I.N.G.-only data gaps. Invented fixtures; card texts are
the standard Japanese descriptions stored by the card library."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from agent.core.support_effects import (expected_event_probability, expected_trouble, room_placements,  # noqa: E402
                                        support_skill_expectation)
from agent.core.true_end import growth as G  # noqa: E402
from agent.core.true_end.models import ROOMS, Ownership, Panel, SupportSkill, extract_card_features  # noqa: E402
from agent.core.true_end.team_v2_exact import ExactStats, TeamBound, TopK, _Suffix, card_bound, exact_search  # noqa: E402
from agent.core.true_end.team_v2_explain import card_gaps  # noqa: E402
from agent.core.true_end.team_v2_features import compile_card, compile_route, rank_measures, score_team, wing_relevant  # noqa: E402
from true_end_fixtures import card, feature, growth_input  # noqa: E402
from agent.core.card_data_merge import role_readiness, merge_card

GUARD = "レッスンかお仕事を選択する時に6%の確率でトラブル率-5"


def skill(kind, text, levels=None, **extra):
    return SupportSkill.from_dict({"id": kind, "kind": kind, "levels": levels or {"10": 1, "40": 2},
                                   "unsupported": [text], **extra})


class TroubleGuardTests(unittest.TestCase):
    def test_text_gives_probability_and_points(self):
        got = support_skill_expectation(skill("trouble_guard", GUARD), 2.0, "S_R")
        self.assertAlmostEqual(got["activation_probability"], .06)
        self.assertAlmostEqual(got["trouble_reduction"], .05)
        self.assertIsNotNone(support_skill_expectation(skill("trouble_guard", GUARD.replace("6%", "<Lv*3>%")), 1.0, "S_R"))

    def test_mismatched_text_is_refused(self):
        self.assertIsNone(support_skill_expectation(skill("trouble_guard", GUARD.replace("6%", "9%")), 2.0, "S_R"))
        self.assertIsNone(support_skill_expectation(skill("trouble_guard", "トラブル率が下がる"), 2.0, "S_R"))

    def test_expected_trouble_combines_independent_guards(self):
        guard = {"activation_probability": .5, "trouble_reduction": .05}
        self.assertAlmostEqual(expected_trouble(.08, [guard]), .5 * .08 + .5 * .03)
        self.assertAlmostEqual(expected_trouble(.04, [guard, guard]), .25 * .04 + .5 * 0 + .25 * 0)

    def test_guard_is_resolved_in_features_and_raises_success(self):
        c = card("s-guard", extra=({"id": "guard", "kind": "trouble_guard", "levels": {"1": 2},
                                    "unsupported": [GUARD]},))
        f = extract_card_features(c, Ownership("s-guard", 4, 80))
        (s, amount), = [(s, a) for s, a in f.support_effects if s.kind == "trouble_guard"]
        self.assertEqual(s.unsupported, ())
        self.assertIsNotNone(support_skill_expectation(s, amount, c.rarity))
        self.assertFalse(any("trouble" in u for u in f.unsupported))


class RenamedPlaceholderTests(unittest.TestCase):
    def test_magazine_masteries_and_excellent_boost(self):
        cap = skill("unmodeled_tag_boost", "mechanic not modeled: 一緒に雑誌の撮影をするとVisual上限+8", {"50": 2, "75": 8})
        self.assertEqual((cap.kind, cap.attribute, cap.room, cap.unsupported), ("mastery_cap", "Vi", "magazine", ()))
        stat = skill("unmodeled_tag_boost", "mechanic not modeled: 一緒に雑誌の撮影をするとDance+10", {"1": 2, "70": 10})
        self.assertEqual((stat.kind, stat.attribute, stat.room), ("mastery_stat", "Da", "magazine"))
        stamina = skill("unmodeled_tag_stamina", "mechanic not modeled: 一緒に雑誌の撮影をすると体力30回復", {"75": 10})
        self.assertEqual((stamina.kind, stamina.room), ("mastery_stamina", "magazine"))
        exc = skill("unmodeled_excellent_mastery",
                    "mechanic not modeled: 一緒に行動してエクセレントが発生するとエクセレント効果+20%", {"65": 5, "75": 10})
        self.assertEqual((exc.kind, exc.room), ("excellent_boost", None))
        for kind in ("mastery_cap", "mastery_stat", "mastery_stamina", "excellent_boost"):
            self.assertIn(kind, G.SUPPORTED)

    def test_amount_disagreeing_with_ladder_stays_unmodeled(self):
        odd = skill("unmodeled_tag_boost", "mechanic not modeled: 一緒に雑誌の撮影をするとDance+9", {"1": 2, "70": 10})
        self.assertEqual(odd.kind, "unmodeled_tag_boost")
        self.assertTrue(odd.unsupported)


class WingScopeTests(unittest.TestCase):
    def features(self, *extra, level=80):
        return extract_card_features(card("s", extra=extra), Ownership("s", 4, level))

    def test_zero_value_locked_and_halo_only_are_no_gap(self):
        f = self.features({"id": "promise", "kind": "promise_recovery", "levels": {"1": 1},
                           "unsupported": ["「約束」を守れなかった場合に5%の確率でテンションが下がらない"]},
                          {"id": "book", "kind": "unmodeled_know_how_mastery", "levels": {"1": 1},
                           "unsupported": ["mechanic not modeled: ノウハウブック獲得時、ノウハウ発現確率がUP"]},
                          {"id": "late", "kind": "facility_mastery", "levels": {"90": 3},
                           "unsupported": ["スキル発動時に一緒に行動してトラブルが起きなかった場合、行動した場所がレベルアップ"]})
        self.assertEqual(f.unsupported, ())
        self.assertIn("promise_recovery", G.ZERO_VALUE_SUPPORT)

    def test_active_unmodelled_skill_is_still_a_gap(self):
        f = self.features({"id": "fac", "kind": "facility_mastery", "levels": {"1": 3},
                           "unsupported": ["スキル発動時に一緒に行動してトラブルが起きなかった場合、行動した場所がレベルアップ"]})
        self.assertTrue(f.unsupported)

    def test_fes_position_passive_is_not_a_wing_gap(self):
        cfg = G.GrowthConfig.from_dict(growth_input())
        fes = "passive requires battle interpreter: Vocal30%UP / [条件:Vocalポジション担当に編成している場合] [確率:20%] [最大:1回]"
        battle = "passive requires battle interpreter: Vocal30%UP / [条件:1位] [確率:20%] [最大:1回]"
        self.assertFalse(wing_relevant(fes))
        self.assertTrue(wing_relevant(battle))
        base = card("s")
        gaps = {}
        for name, text in (("fes", fes), ("battle", battle)):
            c = replace(base, panels=(*base.panels, Panel("odd", "passive", 20, 0, ("root",), True,
                                                          {"attribute": "Vo"}, unsupported=(text,))))
            vector = compile_card(extract_card_features(c, Ownership("s", 4, 80)), "Vo", cfg)
            gaps[name] = (vector.unknown, [g for g in card_gaps(vector, "S1", cfg) if g["kind"] == "panel"])
        self.assertLess(gaps["fes"][0], gaps["battle"][0])
        self.assertEqual(gaps["fes"][1], [])
        self.assertEqual(len(gaps["battle"][1]), 1)


class ModeledMasteryTests(unittest.TestCase):
    def test_stay_mastery_normalisation_and_room_placements(self):
        for text, room, levels in (
                ("ボーカルレッスン滞在率が大UP", "Vo", {"60": 2, "75": 3, "80": 5}),
                ("ダンスレッスン滞在率が中UP", "Da", {"50": 1, "65": 2, "75": 3}),
                ("ビジュアルレッスン滞在率が小UP", "Vi", {"75": 2}),
                ("ダンスレッスン滞在率がUP", "Da", {"60": 1, "70": 3}),
        ):
            parsed = skill("stay_mastery", text, levels, room=room)
            self.assertEqual((parsed.kind, parsed.room, parsed.unsupported), ("stay_mastery", room, ()))
        conflict = SupportSkill.from_dict({
            "id": "stay_mastery", "kind": "stay_mastery", "room": "Vi", "levels": {"80": 5},
            "unsupported": ["ビジュアルレッスン滞在率が大UP", "unresolved DB/Wiki ladder conflict; see merge.unresolved"],
        })
        self.assertTrue(conflict.unsupported)
        mismatch = skill("stay_mastery", "ボーカルレッスン滞在率が大UP", {"80": 5}, room="Da")
        self.assertTrue(mismatch.unsupported)

        vo_stay = skill("stay_mastery", "ボーカルレッスン滞在率が大UP", {"80": 5}, room="Vo")
        places = room_placements([(vo_stay, 5.0)], 1 / 6, ROOMS)
        self.assertAlmostEqual(sum(places.values()), 1.0)
        self.assertGreater(places["Vo"], 1 / 6)
        self.assertLess(places["Da"], 1 / 6)
        self.assertLess(places["radio"], 1 / 6)

    def test_tension_mastery_plus_and_probabilistic_refusal(self):
        sp = skill("unmodeled_tension_boost", "mechanic not modeled: テンション最高時に一緒に行動するとSP+12", {"10": 2, "75": 12})
        cap = skill("unmodeled_tension_boost", "mechanic not modeled: テンション最高時に一緒に行動するとVocal上限+4", {"80": 4})
        me = skill("unmodeled_tension_boost", "mechanic not modeled: テンション最高時に一緒に行動するとメンタル+10", {"80": 10})
        self.assertEqual((sp.kind, sp.attribute, sp.unsupported), ("tension_mastery_sp", None, ()))
        self.assertEqual((cap.kind, cap.attribute, cap.unsupported), ("tension_mastery_cap", "Vo", ()))
        self.assertEqual((me.kind, me.attribute, me.unsupported), ("tension_mastery_stat", "Me", ()))
        for kind in ("stay_mastery", "tension_mastery_sp", "tension_mastery_cap", "tension_mastery_stat", "event_boost"):
            self.assertIn(kind, G.SUPPORTED)

        prob = skill("unmodeled_tension_boost", "mechanic not modeled: テンション最高時に一緒に行動すると確率でSP+8", {"75": 8})
        odd = skill("unmodeled_tension_boost", "mechanic not modeled: テンション最高時に一緒に行動するとSP+12", {"75": 8})
        self.assertEqual(prob.kind, "unmodeled_tension_boost")
        self.assertTrue(prob.unsupported)
        self.assertTrue(odd.unsupported)

    def test_event_boost_normalisation_and_probability_curve(self):
        for mult, top in (("1.2", 2), ("1.4", 4), ("1.6", 6), ("2", 10)):
            eb = skill("unmodeled_event_boost",
                       f"mechanic not modeled: アイドルイベントとサポートイベントの発生率{mult}倍", {"75": top})
            self.assertEqual((eb.kind, eb.unsupported), ("event_boost", ()))
        bad = skill("unmodeled_event_boost",
                    "mechanic not modeled: アイドルイベントとサポートイベントの発生率1.6倍", {"75": 4})
        self.assertEqual(bad.kind, "unmodeled_event_boost")
        self.assertTrue(bad.unsupported)

        p0 = expected_event_probability(.75, 0.0)
        p2 = expected_event_probability(.75, 0.2)
        p6 = expected_event_probability(.75, 0.6)
        p12 = expected_event_probability(.75, 1.2)
        self.assertAlmostEqual(p0, .75)
        self.assertLess(p0, p2)
        self.assertLess(p2, p6)
        self.assertLess(p6, p12)
        self.assertLess(p12, 1.0)
        self.assertGreater(p6 - p0, p12 - p6)

    def test_growth_v2_and_exact_bound_handle_modeled_masteries(self):
        from itertools import combinations

        cfg = G.GrowthConfig.from_dict(growth_input(actions=["Vo"] * 32, rest_threshold=0))
        route = compile_route(cfg, "Vo")
        p = feature("p0", kind="P", idol="P0")
        base_s = [feature(f"base-{i}", idol=f"I{i}", mastery=8, sp=6, stamina=0) for i in range(4)]
        stay_base = feature("stay-base", idol="I10", mastery=8, sp=13, stamina=0)
        stay_on = feature("stay-on", idol="I10", mastery=8, sp=13, stamina=0, extra=(
            {"id": "stay", "kind": "stay_mastery", "room": "Vo", "levels": {"80": 5},
             "unsupported": ["ボーカルレッスン滞在率が大UP"]},))
        stay_off = feature("stay-off", idol="I11", mastery=8, sp=13, stamina=0, extra=(
            {"id": "stay", "kind": "stay_mastery", "room": "Da", "levels": {"80": 5},
             "unsupported": ["ダンスレッスン滞在率が大UP"]},))
        tension = feature("tension-plus", idol="I12", mastery=8, sp=6, stamina=0, extra=(
            {"id": "t-sp", "kind": "unmodeled_tension_boost", "levels": {"75": 12},
             "unsupported": ["mechanic not modeled: テンション最高時に一緒に行動するとSP+12"]},
            {"id": "t-cap", "kind": "unmodeled_tension_boost", "levels": {"80": 4},
             "unsupported": ["mechanic not modeled: テンション最高時に一緒に行動するとVocal上限+4"]},
            {"id": "t-me", "kind": "unmodeled_tension_boost", "levels": {"80": 10},
             "unsupported": ["mechanic not modeled: テンション最高時に一緒に行動するとメンタル+10"]},))
        ev = feature("ev-boost", idol="I13", mastery=8, sp=6, stamina=0, extra=(
            {"id": "eb", "kind": "unmodeled_event_boost", "levels": {"75": 6},
             "unsupported": ["mechanic not modeled: アイドルイベントとサポートイベントの発生率1.6倍"]},))
        guest = feature("g0", idol="G0", mastery=4, sp=4, stamina=0)

        g_base = G.estimate_team_growth(p, tuple(base_s), guest, "Vo", cfg, evaluate_sensitivity=False)
        g_stay_base = G.estimate_team_growth(p, (stay_base, *base_s[1:]), guest, "Vo", cfg, evaluate_sensitivity=False)
        g_stay_on = G.estimate_team_growth(p, (stay_on, *base_s[1:]), guest, "Vo", cfg, evaluate_sensitivity=False)
        g_stay_off = G.estimate_team_growth(p, (stay_off, *base_s[1:]), guest, "Vo", cfg, evaluate_sensitivity=False)
        g_tension = G.estimate_team_growth(p, (tension, *base_s[1:]), guest, "Vo", cfg, evaluate_sensitivity=False)
        g_ev = G.estimate_team_growth(p, (ev, *base_s[1:]), guest, "Vo", cfg, evaluate_sensitivity=False)

        self.assertGreater(g_stay_on.sp, g_stay_base.sp)
        self.assertGreater(g_stay_on.raw_stats["Vo"], g_stay_base.raw_stats["Vo"])
        self.assertLess(g_stay_off.sp, g_stay_base.sp)
        self.assertLess(g_stay_off.raw_stats["Vo"], g_stay_base.raw_stats["Vo"])
        self.assertGreater(g_tension.sp, g_base.sp)
        self.assertGreater(g_tension.caps["Vo"], g_base.caps["Vo"])
        self.assertGreater(g_tension.raw_stats["Me"], g_base.raw_stats["Me"])
        self.assertGreater(g_ev.sp, g_base.sp)
        self.assertGreater(g_ev.raw_stats["Vo"], g_base.raw_stats["Vo"])

        vp = compile_card(p, "Vo", cfg)
        v_base = [compile_card(x, "Vo", cfg) for x in base_s]
        v_stay_on = compile_card(stay_on, "Vo", cfg)
        v_stay_off = compile_card(stay_off, "Vo", cfg)
        v_tension = compile_card(tension, "Vo", cfg)
        v_ev = compile_card(ev, "Vo", cfg)
        vg = compile_card(guest, "Vo", cfg)

        s_base = score_team(vp, tuple(v_base), vg, route)
        s_stay_base = score_team(vp, (compile_card(stay_base, "Vo", cfg), *v_base[1:]), vg, route)
        s_stay_on = score_team(vp, (v_stay_on, *v_base[1:]), vg, route)
        s_stay_off = score_team(vp, (v_stay_off, *v_base[1:]), vg, route)
        s_tension = score_team(vp, (v_tension, *v_base[1:]), vg, route)
        s_ev = score_team(vp, (v_ev, *v_base[1:]), vg, route)

        self.assertGreater(s_stay_on.sp_final, s_stay_base.sp_final)
        self.assertLess(s_stay_off.sp_final, s_stay_base.sp_final)
        self.assertGreater(s_tension.sp_final, s_base.sp_final)
        self.assertGreater(s_tension.cap, s_base.cap)
        self.assertGreater(s_tension.mental_final, s_base.mental_final)
        self.assertGreater(s_ev.sp_final, s_base.sp_final)

        pool = [v_stay_on, v_stay_off, v_tension, v_ev, *v_base[:2]]
        idols = {v.feature.card.card_id: v.idol for v in (vp, *pool, vg)}
        bounds = {v.feature.card.card_id: card_bound(v, route, vp) for v in pool}
        tb = TeamBound(vp, route, bounds)
        ordered = sorted(pool, key=lambda v: (-v.priors("active")[-1], v.feature.card.card_id))
        gb = card_bound(vg, route, vp)
        gb = type(gb)(gb.me, gb.stat, gb.maint, gb.rate, gb.cap, gb.corr, gb.combat, 0.0, 0.0, gb.moves,
                      gb.pstat, gb.pcap, gb.passive, gb.unknown_active, gb.unknown_guest, gb.sp, gb.bond,
                      gb.eb, gb.ev_me, gb.ev_st, gb.ev_sp)
        suffix = _Suffix([bounds[v.feature.card.card_id] for v in ordered])
        brute = []
        for idx, v in enumerate(ordered):
            ub_partial = tb((bounds[v.feature.card.card_id],), gb, suffix, idx + 1, 3, 0)
            for rest in combinations(ordered[idx + 1:], 3):
                active = tuple(sorted((v, *rest), key=lambda c: c.feature.card.card_id))
                sc = score_team(vp, active, vg, route)
                rm = rank_measures(sc.score, sc)
                brute.append((rm, tuple(c.feature.card.card_id for c in active)))
                for b_val, a_val in zip(ub_partial, rm):
                    if abs(b_val - a_val) > 1e-6:
                        self.assertGreaterEqual(b_val, a_val)
                        break

        top = TopK(1)
        exact_search(vp, route, pool, [vg], idols, top, ExactStats())
        best_rm = max(brute, key=lambda x: x[0])
        self.assertEqual(top.ranked()[0][1][2], best_rm[1])


# The same proven effect must survive the DB card-type prefix and retain source conflicts
def skill_support_effects(kind, amount, *, probability=15, levels=None, extra=()):
    text = (f"レッスンかお仕事を選択する時に{probability}%の確率で体力消費量-{amount}%"
            if kind == "stamina_support" else f"「休む」を選択時に{probability}%の確率で体力回復量+{amount}")
    return SupportSkill.from_dict({"id": "fixture", "kind": kind, "levels": levels or {"1": 1, "70": 5},
                                   "unsupported": [text, *extra]})


class SupportEffectSourceTests(unittest.TestCase):
    def test_db_prefix_uses_the_same_effect_at_the_actual_unlocked_skill_level(self):
        for rarity, reduction, recovery in (("SSR", 50, 15), ("SR", 30, 10), ("R", 15, 5)):
            for kind, amount in (("stamina_support", reduction), ("rest_support", recovery)):
                entry = skill_support_effects(kind, amount)
                for unlocked in (0, 1, 5):
                    with self.subTest(rarity=rarity, kind=kind, unlocked=unlocked):
                        base = support_skill_expectation(entry, unlocked, rarity)
                        result = support_skill_expectation(entry, unlocked, "S_" + rarity)
                        self.assertEqual(result, base)
                        self.assertAlmostEqual(result["activation_probability"], unlocked * .03)

    def test_prefix_does_not_hide_conflicting_probability_or_effect_amount(self):
        for entry in (skill_support_effects("stamina_support", 30), skill_support_effects("stamina_support", 50, probability=12),
                      skill_support_effects("stamina_support", 50, extra=("unresolved DB/Wiki ladder",))):
            self.assertIsNone(support_skill_expectation(entry, 5, "S_SSR"))

    def test_explicit_wiki_formula_is_the_same_probability_without_evaluating_other_expressions(self):
        for kind, amount in (("stamina_support", 50), ("rest_support", 15)):
            literal, formula = skill_support_effects(kind, amount), skill_support_effects(kind, amount, probability="<Lv*3>")
            self.assertEqual(support_skill_expectation(formula, 1, "SSR"), support_skill_expectation(literal, 1, "S_SSR"))
        for expression in ("<Lv*4>", "<Lv+3>", "<Lv*3> extra"):
            self.assertIsNone(support_skill_expectation(skill_support_effects("stamina_support", 50, probability=expression), 5, "S_SSR"))

    def test_cached_ur_stamina_uses_the_actual_unlock_ladder(self):
        entry = skill_support_effects("stamina_support", 50, levels={"10": 3, "70": 5})
        for card_level, probability in ((1, 0), (10, .09), (69, .09), (70, .15), (90, .15)):
            rank = entry.amount(Ownership("fixture", 4, card_level))
            result = support_skill_expectation(entry, rank, "S_UR")
            self.assertAlmostEqual(result["activation_probability"], probability)
            self.assertAlmostEqual(result["expected_stamina_reduction"], probability * .5)
        self.assertIsNone(support_skill_expectation(skill_support_effects("rest_support", 15), 5, "S_UR"))
        self.assertIsNone(support_skill_expectation(skill_support_effects("stamina_support", 50, levels={"1": 4}), 4, "S_UR"))

    def test_data_gap_count_uses_the_same_known_mechanics_as_the_scorers(self):
        card = {"kind": "S", "rarity": "S_SSR", "support_skills": [
            {"id": "known", "kind": "stamina_support", "levels": {"1": 5},
             "unsupported": ["レッスンかお仕事を選択する時に15%の確率で体力消費量-50%"]},
            {"id": "conflict", "kind": "stamina_support", "levels": {"1": 5},
             "unsupported": ["unresolved DB/Wiki ladder"]},
            {"id": "unknown", "kind": "unknown", "levels": {"1": 1}, "unsupported": ["not modeled"]},
            # おやすみブースト is valued at zero: never a gap, whatever its text.
            {"id": "rest", "kind": "rest_support", "levels": {"1": 5}, "unsupported": ["unresolved DB/Wiki ladder"]},
        ]}
        self.assertEqual(role_readiness(card)["unmodeled_mechanics"], 2)

    def test_modeled_support_conflict_is_not_downgraded_because_its_source_description_is_preserved(self):
        source = {"card_id": "fixture", "name": "fixture", "kind": "S", "rarity": "S_SSR", "source_url": "synthetic://fixture",
                  "support_skills": [{"id": "rest", "kind": "stamina_support", "levels": {"5": 1},
                                      "unsupported": ["レッスンかお仕事を選択する時に3%の確率で体力消費量-50%"]}]}
        wiki = {**source, "support_skills": [{**source["support_skills"][0], "levels": {"60": 1}}]}
        result = merge_card(source, wiki)
        conflict = next(r for r in result["merge"]["unresolved"] if r["field"] == "support_skills.rest")
        self.assertTrue(conflict["critical"])
        self.assertEqual(result["readiness"]["unmodeled_mechanics"], 1)

    def test_other_card_types_remain_unknown(self):
        entry = skill_support_effects("stamina_support", 50)
        for rarity in (None, "P_SSR", "S_N", "S_S_SSR", "unknown"):
            self.assertIsNone(support_skill_expectation(entry, 5, rarity))
