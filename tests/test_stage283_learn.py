"""283 Stage 心得 hints (agent/core/stage283_learn.py): panel details and the 自主練 verdict, from the runtime catalogue."""
import unittest

from agent.core.stage283_effects import load_catalog
from agent.core.stage283_learn import active_family, family_tokens, insight_choices, insight_details, insight_rank, learn_advice


class Stage283LearnTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_catalog()

    def test_full_set_comparison_and_resonance_eligibility(self):
        run = {"insights": ["センスの急成長", "ポジション：太陽と新星", "２８３の絆",
                            "ブレないテクニック", "重要な一歩目"], "insight_count": 5}
        replace = learn_advice("アピールテクニック", run, self.catalog)
        self.assertEqual(replace["replace"], "ブレないテクニック")
        self.assertGreater(replace["gain"], 5)
        unity = learn_advice("完璧な統一感", run, self.catalog)
        self.assertEqual(unity["replace"], "重要な一歩目")
        self.assertGreater(unity["gain"], 5)
        self.assertEqual(learn_advice("ふたつの共鳴", run, self.catalog)["verdict"], "skip")
        run["insights"][1] = None
        self.assertNotIn("replace", learn_advice("アピールテクニック", run, self.catalog))

    def test_details(self):
        rows = {r["name"]: r for r in insight_details(["センスの芽生え", "ポジション：太陽と新星", "謎"], self.catalog)}
        self.assertEqual(rows["センスの芽生え"], {"name": "センスの芽生え", "zh": "感性萌芽", "stars": 1, "kind": "sense",
                                                "short": "感性+4"})
        self.assertEqual(rows["ポジション：太陽と新星"]["kind"], "special")
        self.assertIn("同位置", rows["ポジション：太陽と新星"]["short"])
        self.assertEqual(rows["謎"], {"name": "謎", "zh": None, "stars": None, "kind": None, "short": None})

    def test_choices_cover_catalogue_for_picking(self):
        rows = insight_choices(self.catalog)
        self.assertEqual(len(rows), len(self.catalog["insights"]))
        self.assertEqual([r["stars"] for r in rows], sorted((r["stars"] for r in rows), reverse=True))   # ★3 first
        # a pick without a Chinese entry is an English title or kanji only, readable as is (no kana left)
        import re
        self.assertEqual([r["name"] for r in rows if not r["zh"] and re.search(r"[\u3040-\u30ff]", r["name"])], [])

    def test_effect_lines_carry_conditions(self):
        rows = {r["name"]: r["short"] for r in insight_details(
            ["輝くワントーン", "猛烈なアピール", "ファーストテイク", "ふたつの共鳴", "アピールテクニック"], self.catalog)}
        self.assertEqual(rows["輝くワントーン"], "含同花时 技巧+100")
        self.assertEqual(rows["猛烈なアピール"], "确定次数+3 · 换牌次数-5")
        self.assertEqual(rows["ファーストテイク"], "换牌用完时 感性+10")
        self.assertEqual(rows["ふたつの共鳴"], "感性×（☆2心得数×0.5）")
        self.assertEqual(rows["アピールテクニック"], "每张计分数字牌 技巧+40")

    def test_effect_lines_name_the_cards_and_put_unconditional_effects_first(self):
        rows = {r["name"]: r["short"] for r in insight_details(
            ["憧れの背中", "秘蔵写真", "くじけない気持ち", "控えめポテンシャル"], self.catalog)}
        self.assertEqual(rows["憧れの背中"], "每张未出的Q 技巧+12 · 每张未出的K 感性+13")
        self.assertEqual(rows["秘蔵写真"], "技巧+30 · 每张未出的字母牌 经验+20")
        self.assertEqual(rows["くじけない気持ち"], "本段每受 1 点精神伤害 技巧+1")
        self.assertEqual(rows["控えめポテンシャル"], "经验≤400时 感性+15")
        self.assertEqual([r["name"] for r in insight_choices(self.catalog) if not r["short"]], [])

    def test_verdicts(self):
        session = {"insights": ["センスの芽生え"], "insight_count": 1}
        verdict = lambda name, **kw: learn_advice(name, session | kw, self.catalog)["verdict"]
        self.assertEqual(verdict("重要な一歩目"), "good")       # retrigger: flush core
        self.assertEqual(verdict("繋がる心"), "good")            # flush with 4 cards
        self.assertEqual(verdict("ポジション：ステラ"), "good")  # position-set sense
        self.assertEqual(verdict("思い出の数々"), "good")        # number-card sense
        self.assertEqual(verdict("輝くワントーン"), "good")      # flush bonus
        self.assertEqual(verdict("慎重な選択"), "skip")          # caps submitted cards
        self.assertEqual(verdict("センスの芽生え"), "skip")      # already held
        self.assertEqual(verdict("日課のトレーニング"), "ok")
        self.assertEqual(verdict("猛烈なアピール"), "skip")      # -5 exchanges breaks Flush
        self.assertEqual(verdict("クイックアピール"), "ok")      # anti-flush multiplier demoted
        self.assertEqual(verdict("分景"), "ok")                  # anti-flush multiplier demoted
        self.assertEqual(verdict("溢れるアイディア"), "skip")    # -1 confirm
        self.assertEqual(verdict("重要な一歩目", insight_count=5), "full")
        self.assertIsNone(learn_advice(None, session, self.catalog))
        self.assertIsNone(learn_advice("謎", session, self.catalog))

    def test_insight_rank_tiers_and_family_synergy(self):
        by_name = {item["name_ja"]: item for item in self.catalog["insights"]}
        self.assertEqual(insight_rank(by_name["ダブルアピール"]), (7, True))
        self.assertEqual(insight_rank(by_name["完璧な統一感"]), (6, True))
        self.assertEqual(insight_rank(by_name["背水の陣"]), (6, True))
        self.assertEqual(insight_rank(by_name["ポジション：星と月"]), (6, False))
        self.assertEqual(insight_rank(by_name["アピールテクニック"]), (5, False))
        self.assertEqual(insight_rank(by_name["アンコール"]), (5, True))
        self.assertEqual(insight_rank(by_name["思い出の数々"]), (4, False))
        self.assertEqual(insight_rank(by_name["思い出の数々"], ["ダブルアピール"]), (5, False))
        self.assertEqual(insight_rank(by_name["カーテンコールの奇跡"]), (4, True))
        self.assertEqual(insight_rank(by_name["重要な一歩目"]), (4, True))
        self.assertEqual(insight_rank(by_name["残光"]), (4, True))
        self.assertEqual(insight_rank(by_name["２８３の絆"]), (3, False))
        self.assertEqual(insight_rank(by_name["センスの急成長"]), (2, False))
        self.assertEqual(insight_rank(by_name["クイックアピール"]), (1, False))
        self.assertEqual(insight_rank(by_name["猛烈なアピール"]), (0, False))
        self.assertEqual(insight_rank(by_name["慎重な選択"]), (0, False))
        # Position-merge family commitment: SL blocks ON and boosts SL pieces.
        sl_held = ["ポジション：星と月"]
        self.assertEqual(active_family(sl_held), "SL")
        self.assertEqual(insight_rank(by_name["ポジション：ステラ"], sl_held), (6, False))
        self.assertEqual(insight_rank(by_name["溢れる星と月"], sl_held), (6, True))
        self.assertEqual(insight_rank(by_name["ポジション：太陽と新星"], sl_held), (0, False))
        self.assertEqual(insight_rank(by_name["ポジション：ノヴァ"], sl_held), (0, False))
        conflict = learn_advice("ポジション：太陽と新星", {"insights": sl_held, "insight_count": 1}, self.catalog)
        self.assertEqual((conflict["verdict"], conflict["tier"], conflict["rank"]), ("skip", "skip", 0))
        tokens = family_tokens(sl_held, {"slots": {"S": {"idols": ["月岡恋鐘", "恋鐘"]}, "L": {"idols": ["雛菜"]},
                                                   "O": {"idols": ["霧子"]}, "N": {"idols": ["美琴"]}}})
        self.assertIn("ステラ", tokens)
        self.assertIn("雛菜", tokens)
        self.assertNotIn("霧子", tokens)

    def test_deck_aware_portfolio_models_bonus_synergy_and_thinning(self):
        from agent.core import stage283_value as val

        held = ("ポジション：星と月", "思い出の数々", "アピールテクニック", "ポジション：ステラ", "重要な一歩目")
        p_base = val.portfolio(held, season=3)
        self.assertIsNotNone(p_base)
        # Dropping ポジション：星と月 hurts significantly compared to dropping 重要な一歩目.
        g_double = dict(val.gains(held, "ダブルアピール", full=True, season=3))
        self.assertGreater(g_double[4], g_double[0])
        self.assertGreater(g_double[4], 50.0)
        # ボーナスシナジー & 過去からのエール evaluate cleanly (never None) when deck telemetry is supplied.
        g_bonus_low = dict(val.gains(held, "ボーナスシナジー", full=True, deck={"deleted": 0, "bonus_cards": 2}, season=3))
        g_bonus_high = dict(val.gains(held, "ボーナスシナジー", full=True, deck={"deleted": 0, "bonus_cards": 8}, season=3))
        self.assertGreater(max(g_bonus_high.values()), max(g_bonus_low.values()))
        g_yell = dict(val.gains(held, "過去からのエール", full=True, deck={"deleted": 3, "bonus_cards": 4}, season=3))
        self.assertTrue(len(g_yell) == 5)
        # Unmodelled count drops to 1/79 (only ふたつの共鳴 with 0 ★2 insights).
        none_names = [i["name_ja"] for i in self.catalog["insights"] if val.portfolio((i["name_ja"],)) is None]
        self.assertEqual(none_names, ["ふたつの共鳴"])

    def test_situational_insights_have_a_matching_sample_and_bonus_threshold(self):
        from agent.core import stage283_value as val

        base = val.portfolio(())
        for name in ("くじけない気持ち", "シナジー共鳴"):
            self.assertGreater(val.portfolio((name,)), base, name)
        self.assertGreater(val.portfolio(("経験の証",), deck={"added": [{}, {}]}), val.portfolio(("経験の証",)))
        name = "ボーナスシナジー"
        for n, verdict in ((0, "skip"), (7, "skip"), (8, "good")):
            self.assertEqual(learn_advice(name, {"deck": {"bonus_cards": n}}, self.catalog)["verdict"], verdict)

    def test_verified_zero_bonus_cards_are_not_replaced_by_late_run_baseline(self):
        from agent.core import stage283_value as val

        names = ("ボーナスシナジー",)
        zero = val.portfolio(names, deck={"bonus_cards": 0}, season=3)
        four = val.portfolio(names, deck={"bonus_cards": 4}, season=3)
        # Its multiplier needs eight cards, but zero must still reach the rules unchanged.
        from unittest.mock import patch
        val._portfolio_cached.cache_clear()
        with patch.object(val.effects, "rule_options", wraps=val.effects.rule_options) as options:
            val.portfolio(names, deck={"bonus_cards": 0}, season=3)
        self.assertTrue(options.call_args_list)
        self.assertTrue(all(c.kwargs["battle"]["library_cards_with_bonus"] == 0
                            for c in options.call_args_list))
        self.assertLess(zero, val.portfolio(names, deck={"bonus_cards": 8}, season=3))
        self.assertEqual(val.portfolio(names, season=3), four)

    def test_library_shortfall_accounts_for_added_cards(self):
        from agent.core import stage283_value as val

        names = ("過去からのエール",)
        base = val.portfolio(names, deck={"deleted": 0})
        # Three removals after three additions leave the original library size.
        restored = val.portfolio(names, deck={"deleted": 3, "added": [{}, {}, {}]})
        reduced = val.portfolio(names, deck={"deleted": 3, "added": [{}, {}]})
        self.assertEqual(restored, base)
        self.assertGreater(reduced, base)

    def test_empty_slot_does_not_recommend_a_negative_sample_gain(self):
        from unittest.mock import patch

        run = {"insights": [], "insight_count": 0}
        with patch("agent.core.stage283_value.gains", return_value=[(None, -12.5)]):
            advice = learn_advice("センスの急成長", run, self.catalog)
        self.assertEqual(advice["verdict"], "skip")
        self.assertEqual(advice["gain"], -12.5)


if __name__ == "__main__":
    unittest.main()
