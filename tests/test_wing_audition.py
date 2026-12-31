from __future__ import annotations

import unittest

from agent.core import wing_audition as wa

HP = 75_000          # THE LEGEND (Middle) judge interest


def judges(ranks=None, remaining=None, **per):
    ranks = ranks or {"Vo": 2, "Da": 3, "Vi": 1}
    remaining = remaining or {}
    out = []
    for attr in wa.ATTRIBUTES:
        extra = per.get(attr, {})
        out.append(wa.JudgeView(attr, ranks[attr], remaining.get(attr, 1.0), HP, **extra))
    return tuple(out)


def state(stats=None, options=None, **kw):
    stats = stats or {"Vo": 1200, "Da": 300, "Vi": 250, "Me": 500}
    options = options if options is not None else (wa.AppealOption("c1", "Vo", 2.5), wa.AppealOption("c2", "Vo", 1.5))
    base = dict(turn=1, judges=judges(), options=options, stats=stats, memory_gauge=30, memory_level=3,
                mental=500, mental_max=500, need_first=True)
    base.update(kw)
    return wa.LiveState(**base)


class DegradeTest(unittest.TestCase):
    def test_from_dict_ignores_unknown_and_bad_values(self):
        s = wa.LiveState.from_dict({
            "turn": "x", "mystery": 1, "memory_gauge": "abc", "mental": None,
            "judges": [{"attribute": "Vo", "trend_rank": 1, "remaining": "45%"},
                       {"attribute": "Da", "trend_rank": 9, "remaining": 2},
                       {"attribute": "Vi", "remaining": None, "colour": "pink"}, {"attribute": "??"}],
            "options": [{"id": "c1", "attribute": "Vo", "multiplier": 2.5}, {"attribute": "Vo"}],
            "stats": {"Vo": "1200", "Me": -3}})
        self.assertIsNone(s.turn)
        self.assertEqual(3, len(s.judges))
        self.assertIsNone(s.judges[0].remaining)     # "45%" is not a fraction in [0, 1]
        self.assertIsNone(s.judges[1].trend_rank)
        self.assertEqual(1, len(s.options))
        self.assertIsNone(s.stats["Me"])
        d = wa.decide(s)
        self.assertEqual("low", d.confidence)
        self.assertIn("turn", d.unknown)
        self.assertIn("memory_gauge_unknown", d.unknown)
        self.assertIn("judge_remaining", d.unknown)
        self.assertEqual("skill", d.action)

    def test_param_override_rejects_unknown(self):
        with self.assertRaises(ValueError):
            wa.decide(state(), {"no_such_param": 1})


class WinEstimateTest(unittest.TestCase):
    def ctx(self, **kw):
        base = dict(primary="Vo", stats={"Vo": 1200, "Me": 500}, recommended={"Vo": 450, "Me": 450},
                    trend={"Vo": 1, "Da": 2, "Vi": 3}, memory_level=3)
        base.update(kw)
        return wa.AuditionContext(**base)

    def test_strong_trend1_is_likely_first(self):
        est = wa.audition_win_estimate(self.ctx())
        self.assertGreater(est["p_first"], 0.9)
        self.assertGreaterEqual(est["p_pass"], est["p_first"])

    def test_need_first_pass_equals_first(self):
        est = wa.audition_win_estimate(self.ctx(need_first=True))
        self.assertEqual(est["p_first"], est["p_pass"])

    def test_weaker_and_trend3_lower(self):
        strong = wa.audition_win_estimate(self.ctx())["p_first"]
        weak = wa.audition_win_estimate(self.ctx(stats={"Vo": 400, "Me": 500}, trend={"Vo": 3, "Da": 1, "Vi": 2}))
        self.assertLess(weak["p_first"], strong)

    def test_low_mental_penalised(self):
        ok = wa.audition_win_estimate(self.ctx())["p_first"]
        low = wa.audition_win_estimate(self.ctx(stats={"Vo": 1200, "Me": 100}))["p_first"]
        self.assertLess(low, ok)

    def test_unknown_inputs(self):
        est = wa.audition_win_estimate(self.ctx(recommended={}, trend=None, memory_level=None))
        self.assertIsNone(est["p_first"])
        self.assertIn("recommended_primary", est["unknown"])
        est = wa.audition_win_estimate(self.ctx(stats={}))
        self.assertIsNone(est["p_first"])

    def test_context_from_wing_duck_typed(self):
        class S:
            stats = {"Vo": 900, "Me": 400}
            trend = {"Vo": 2, "Da": 1, "Vi": 3}
            memory_level = 2

        class A:
            recommended = {"Vo": 450, "Me": 450}

        est = wa.audition_win_estimate(wa.context_from_wing(S(), A(), "Vo"))
        self.assertIsNotNone(est["p_first"])


class GameAutoTest(unittest.TestCase):
    def test_false_when_first_matters(self):
        self.assertFalse(wa.should_use_game_auto()[0])
        self.assertFalse(wa.should_use_game_auto(need_first=True, estimate={"p_pass": 1.0}, user_opt_in=True)[0])

    def test_regular_audition_needs_opt_in_and_margin(self):
        self.assertFalse(wa.should_use_game_auto(need_first=False, estimate={"p_pass": 0.99})[0])
        self.assertFalse(wa.should_use_game_auto(need_first=False, estimate={"p_pass": 0.9}, user_opt_in=True)[0])
        self.assertFalse(wa.should_use_game_auto(need_first=False, estimate=None, user_opt_in=True)[0])
        self.assertTrue(wa.should_use_game_auto(need_first=False, estimate={"p_pass": 0.99}, user_opt_in=True)[0])


class NavAdapterTest(unittest.TestCase):
    """wing_nav resolves ``choose_audition`` / ``live_plan`` by name (SCORER_HOOKS); both are pure."""

    @staticmethod
    def memory(**kw):
        import types
        base = dict(pending="audition", pending_audition=100_000, audition_pages=0, live_mode=None)
        base.update(kw)
        return types.SimpleNamespace(**base)

    def test_choose_audition_pages_to_the_planned_reward(self):
        m = self.memory()
        self.assertEqual(wa.choose_audition({"reward": 100_000}, m)["action"], "schedule_decide")
        self.assertEqual(wa.choose_audition({"reward": 50_000}, m)["action"], "audition_next")
        self.assertEqual(wa.choose_audition({"reward": 50_000}, self.memory(audition_pages=wa.AUDITION_MAX_PAGES - 1))["reason"],
                         "planned_audition_not_found")
        self.assertEqual(wa.choose_audition({"reward": None}, m)["reason"], "audition_reward_unread")
        self.assertEqual(wa.choose_audition({"reward": 100_000, "locked": True}, m)["action"], "decline")
        self.assertEqual(wa.choose_audition({"reward": 100_000}, self.memory(pending=None))["action"], "decline")
        before = dict(vars(m))
        wa.choose_audition({"reward": 50_000}, m)
        self.assertEqual(vars(m), before)                       # pure: memory untouched

    def test_live_plan_auto_only_with_opt_in_and_safe_margin(self):
        safe = {"need_first": False, "estimate": {"p_pass": 0.99}, "auto": "OFF"}
        self.assertEqual(wa.live_plan(safe, self.memory(live_mode="game_auto"))["action"], "live_auto")
        self.assertEqual(wa.live_plan(dict(safe, auto="ON"), self.memory(live_mode="game_auto"))["action"], "wait")
        # no opt-in, or 1st place required (default), never turns Auto on
        self.assertNotEqual(wa.live_plan(safe, self.memory())["action"], "live_auto")
        final = wa.live_plan({"estimate": {"p_pass": 0.99}, "auto": "OFF"}, self.memory(live_mode="game_auto"))
        self.assertEqual((final["action"], final["auto_reason"]), ("stop", "first_place_required"))
        self.assertEqual(wa.live_plan({"auto": "ON"}, self.memory())["reason"], "game_auto_on_without_permission")

if __name__ == "__main__":
    unittest.main()
