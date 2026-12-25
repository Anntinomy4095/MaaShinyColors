"""283 Stage hands, effect estimates and local advisory output."""
from decimal import Decimal
from io import StringIO
import unittest
from unittest.mock import patch

from agent.core.stage283_score import Rules, best_plays, flush_draws, parse_hand, score_selection
from tools import stage283_advisor


class HandTests(unittest.TestCase):
    def best(self, hand, **rules):
        return best_plays(parse_hand(hand), Rules(**rules), limit=1)[0]

    def test_ace_is_high_for_points_and_can_complete_either_end_of_a_straight(self):
        low = self.best("SA L2 O3 N4 S5")
        high = self.best("S10 LJ OQ NK SA")
        wrap = self.best("SQ LK OA N2 S3")
        self.assertEqual((low.role, low.technique, low.points), ("straight", 95, 380))
        self.assertEqual((high.role, high.technique), ("straight", 121))
        self.assertEqual(wrap.role, "high_card")

    def test_merging_positions_changes_the_role_and_per_card_position_bonuses(self):
        cards = "S2 L5 S7 L9 S10 N10"
        ordinary = self.best(cards)
        merged = self.best(cards, merge=("SL",), number_technique=40, number_sense=Decimal(3),
                           position_sense=(("S", Decimal(4)),), stage_multiplier=Decimal(5))
        self.assertEqual(ordinary.role, "pair")
        self.assertEqual((merged.selected, merged.role, merged.technique, merged.sense, merged.points),
                         ((1, 2, 3, 4, 5), "flush", 313, 39, 61035))

    def test_better_ranked_role_wins_within_a_selection_before_scoring(self):
        cards = "O2 N2 SA L7 O8"
        rules = {"position_sense": (("S", Decimal(50)),)}
        free = self.best(cards, **rules)
        forced = self.best(cards, confirm_min=5, **rules)
        self.assertEqual(free.role, "high_card")  # Playing the pair overrides the stronger ace.
        self.assertEqual(forced.role, "pair")
        self.assertGreater(free.points, forced.points)

    def test_only_role_members_score_when_five_selected_are_required(self):
        play = self.best("S5 L5 OQ NQ S7", confirm_min=5)
        self.assertEqual((play.selected, play.scoring, play.role, play.technique),
                         ((1, 2, 3, 4, 5), (1, 2, 3, 4), "two_pair", 70))

    def test_duplicate_cards_after_additions_and_technique_cap(self):
        hand = self.best("S8 L8 S8 L8 S8", merge=("SL",), technique=900)
        self.assertEqual((hand.role, hand.technique, hand.points), ("flush_five", 999, 15984))

    def test_unavailable_cards_keep_their_slot_but_are_never_suggested(self):
        hand = parse_hand("S2 L5 !S7 L9 S10 N10")
        self.assertEqual(flush_draws(hand, Rules(merge=("SL",))), [(1, 2, 4, 5)])
        self.assertTrue(all(3 not in play.selected for play in best_plays(hand, Rules(merge=("SL",)))))
        self.assertEqual(best_plays(hand, Rules(confirm_min=5, confirm_max=5), limit=0), [])
        with self.assertRaises(ValueError):
            parse_hand("S2 ?")

    def test_known_settlement_panel_values_multiply_exactly(self):
        with patch("sys.stdout", new_callable=StringIO) as output:
            self.assertEqual(stage283_advisor.main(["--preview", "20", "8", "--multiplier", "5", "--target", "900"]), 0)
        self.assertIn("20 × 8 × 5 = 800 pt", output.getvalue())
        self.assertIn("成功目标还差 100 pt", output.getvalue())

    def test_first_lesson_capture_full_house_and_zone(self):
        # Dec 2 first lesson (frames 230–244): 10, 10, 10, 6, 6, base 90 + 42, sense 4, final 792.
        with patch("sys.stdout", new_callable=StringIO) as output:
            stage283_advisor.main(["--hand", "S10 L10 O10 S6 N6", "--zone", "--target", "600"])
        self.assertIn("132 × 4 × 1 × 1.5 = 792 pt", output.getvalue())

    def test_advisor_distinguishes_five_required_from_a_four_card_limit(self):
        with patch("sys.stdout", new_callable=StringIO) as output:
            self.assertEqual(stage283_advisor.main(["--hand", "S2 S3 S4", "--require-five", "--max-cards", "4"]), 0)
        self.assertIn("小于舞台所需的 5 张", output.getvalue())

    @unittest.skipUnless(stage283_advisor.INSIGHT_CATALOG.is_file(), "需要 283 Stage 心得目录")
    def test_catalog_insights_stack_photo_and_insight_retriggers(self):
        with patch("sys.stdout", new_callable=StringIO) as output:
            stage283_advisor.main([
                "--hand", "S2+t20 S4r L6+s4 L7 S9", "--multiplier", "5",
                "--insight", "ポジション：星と月", "--insight", "アピールテクニック",
                "--insight", "思い出の数々", "--insight", "ダブルアピール", "--insight", "完璧な統一感",
            ])
        # Each non-retrigger photo scores twice from Double Appeal. S4r scores four times.
        self.assertIn("664 × 72 × 5 = 239,040 pt", output.getvalue())

    @unittest.skipUnless(stage283_advisor.INSIGHT_CATALOG.is_file(), "需要 283 Stage 心得目录")
    def test_wiki_historical_flush_example(self):
        with patch("sys.stdout", new_callable=StringIO) as output:
            stage283_advisor.main([
                "--hand", "NA+s6 N7 N5 O7 L5w", "--require-five", "--technique", "54", "--multiplier", "4",
                "--insight", "ポジション：太陽と新星", "--insight", "主役はみんな！", "--insight", "もっとリトライ！",
                "--insight", "リズムカウント", "--insight", "アピールテクニック",
            ])
        self.assertIn("同花  524 × 46 × 4 = 96,416 pt", output.getvalue())

    def test_double_card_counts_logical_ranks_without_creating_a_sixth_slot(self):
        six = self.best("S2/3 L4 O5 N6 S7", confirm_min=5)
        self.assertEqual((six.selected, six.role, six.technique, six.points),
                         ((1, 2, 3, 4, 5), "six_straight", 227, 2270))
        single_rank = self.best("S7/A S7 S7 S9 S9")
        self.assertEqual((single_rank.role, single_rank.technique), ("flush_house", 339))

    def test_wildcard_can_form_flush_without_changing_rank_or_getting_position_bonus(self):
        play = self.best("S2 S4 S6 S8 L10w", position_sense=(("S", Decimal(4)),))
        self.assertEqual((play.role, play.technique, play.sense, play.points), ("flush", 110, 20, 2200))

    def test_photo_multiplier_uses_sense_at_its_place_in_the_hand(self):
        last = self.best("S2+s4 S4 S6 S8 S10x1.4")
        first = self.best("S10x1.4 S2+s4 S4 S6 S8")
        self.assertEqual((last.points, first.points), (1232, 1056))

    @unittest.skipUnless(stage283_advisor.INSIGHT_CATALOG.is_file(), "需要 283 Stage 心得目录")
    def test_turn_insight_multiplication_uses_input_order(self):
        add = "天性のセンス"
        multiply = "完璧な統一感"
        for left, right, expected in ((add, multiply, "1,980"), (multiply, add, "1,540")):
            with self.subTest(left=left, right=right), patch("sys.stdout", new_callable=StringIO) as output:
                stage283_advisor.main(["--hand", "S2 S4 S6 S8 S10", "--insight", left, "--insight", right])
                self.assertIn(f"= {expected} pt", output.getvalue())

    @unittest.skipUnless(stage283_advisor.INSIGHT_CATALOG.is_file(), "需要 283 Stage 心得目录")
    def test_insight_can_score_all_submitted_cards_without_changing_role(self):
        with patch("sys.stdout", new_callable=StringIO) as output:
            stage283_advisor.main(["--hand", "S5 L5 O7+t20", "--insight", "フィルムに焼き付く一瞬"])
        self.assertIn("一对  57 × 2 × 1 = 114 pt", output.getvalue())

    @unittest.skipUnless(stage283_advisor.INSIGHT_CATALOG.is_file(), "需要 283 Stage 心得目录")
    def test_insight_can_change_role_size_and_match_roles_contained_in_a_flush(self):
        with patch("sys.stdout", new_callable=StringIO) as output:
            stage283_advisor.main([
                "--hand", "S2 S2 S4 S6", "--insight", "繋がる心", "--insight", "一対一"
            ])
        self.assertIn("同花  154 × 4 × 1 = 616 pt", output.getvalue())

    @unittest.skipUnless(stage283_advisor.INSIGHT_CATALOG.is_file(), "需要 283 Stage 心得目录")
    def test_insight_requires_current_turn_state_and_rejects_unsupported_scoring(self):
        for insight, expected in (("背水の陣", "--changes-left"), ("アンコール", "暂无法估算")):
            with self.subTest(insight=insight), patch("sys.stderr", new_callable=StringIO) as error:
                with self.assertRaises(SystemExit) as stopped:
                    stage283_advisor.main(["--hand", "S5 L5", "--insight", insight])
                self.assertEqual(stopped.exception.code, 2)
                self.assertIn(expected, error.getvalue())

    def test_counter_boundaries_event_order_and_gap_straight(self):
        from agent.core import stage283_effects as ef, stage283_score as sc
        def play(text, names, **battle):
            opts, missing = ef.rule_options(names, battle=battle, confirm_left=2)
            self.assertFalse(missing)
            cards = parse_hand(text)
            return sc.score_selection(cards, tuple(range(1, len(cards) + 1)), Rules(**opts))
        high = ["経験の証", "控えめポテンシャル", "ミニマリスト"]
        self.assertEqual(play("S2", high, draw_pile_count=30, experience=400).points, (12 + 90) * 26)
        self.assertEqual(play("S2", high, draw_pile_count=31, experience=401).points, 12 + 93)
        self.assertEqual(ef.rule_options(high, strict=False)[1], high)
        self.assertEqual(play("S2r L2", ["シンメトリー", "SOL!LOQUY"]).points, (20 + 6 + 100) * 10)
        self.assertEqual(play("S2 L4 N6 S8 O10", ["間を埋めるアドリブ"]).role, "straight")
        self.assertNotEqual(play("S2 L4 N7 S8 O10", ["間を埋めるアドリブ"]).role, "straight")
        self.assertEqual(play("S2 S4 S6 S8 S10", ["間を埋めるアドリブ"]).role, "flush")
        self.assertEqual(play("S2 L2", ["アンコール"], turn=1, scored_roles=["pair"]).points, 48)
        self.assertEqual(play("S2 L2", ["アンコール"], turn=2, scored_roles=["pair"]).points, Decimal("67.2"))
        facts = dict(segment_mental_damage=12, library_shortfall=3, library_cards_with_bonus=9)
        self.assertEqual(play("S2", ["くじけない気持ち"], **facts).technique, 24)
        self.assertEqual(play("S2", ["ふたつの共鳴", "アンコール"], turn=1).points, 6)
        self.assertEqual(play("S2", ["ふたつの共鳴", "アンコール", "シンメトリー",
                                      "重要な一歩目", "カーテンコールの奇跡"], turn=1).points, 232)

    def test_twenty_card_retention_and_confirm_cli(self):
        from agent.core import stage283_score as sc, stage283_effects as ef
        hand = parse_hand("SA SK LK NK SQ LQ O10 S10 N8 S7 L7 N7 S6 L6 O5 S4 L4 O4 N4 S2")
        names = ["センスの急成長", "ポジション：太陽と新星", "２８３の絆", "ブレないテクニック", "重要な一歩目"]
        rules = Rules(stage_multiplier=Decimal(6), **ef.rule_options(names)[0])
        for slots, expected in [((16, 17, 18, 19), 35100), ((2, 3, 4, 5, 6), 29040)]:
            self.assertEqual(sc.score_selection(hand, slots, rules).points, expected)
            hand = tuple(c for i, c in enumerate(hand, 1) if i not in slots)
        with patch("sys.stdout", new=StringIO()) as out:
            stage283_advisor.main(["--hand", "S2", "--confirms-left", "1", "--insight", "カーテンコールの奇跡",
                                   "--insight", "経験の証", "--draw-pile-count", "2"])
        self.assertIn("36", out.getvalue())

    def test_newly_modelled_retained_and_conditional_insights(self):
        from decimal import Decimal
        from agent.core import stage283_effects as ef
        from agent.core.stage283_score import score_selection

        # ２８３の絆: +6 sense per retained 2/8/3 card
        opts, um = ef.rule_options(["２８３の絆"], strict=False)
        self.assertEqual(um, [])
        hand = parse_hand("S10 L10 O2 N8 S3")
        play = score_selection(hand, (1, 2), Rules(**opts))
        self.assertEqual((play.role, play.sense), ("pair", Decimal(20)))  # base 2 + 3*6

        # シンメトリー: +50 technique per scoring card matching the previous scoring card's rank
        opts, um = ef.rule_options(["シンメトリー"], strict=False)
        self.assertEqual(um, [])
        play = score_selection(parse_hand("S5 L5 O5"), (1, 2, 3), Rules(**opts))
        self.assertEqual((play.role, play.technique), ("three_kind", 60 + 15 + 100))

        # カーテンコールの奇跡: ×2 only on last turn
        opts_last, um = ef.rule_options(["カーテンコールの奇跡"], confirm_left=1, strict=False)
        opts_early, _ = ef.rule_options(["カーテンコールの奇跡"], confirm_left=3, strict=False)
        self.assertEqual(um, [])
        base_pair = score_selection(parse_hand("S5 L5"), (1, 2), Rules(**opts_early))
        last_pair = score_selection(parse_hand("S5 L5"), (1, 2), Rules(**opts_last))
        self.assertEqual(last_pair.sense, base_pair.sense * 2)

        # フルポジション: ×1.8 when scoring cards cover S/L/O/N
        opts, um = ef.rule_options(["フルポジション"], strict=False)
        self.assertEqual(um, [])
        p_yes = score_selection(parse_hand("S2 L3 O4 N5 S6"), (1, 2, 3, 4, 5), Rules(**opts))
        p_no = score_selection(parse_hand("S2 S3 O4 N5 S6"), (1, 2, 3, 4, 5), Rules(**opts))
        self.assertEqual(p_yes.sense, Decimal("7.2"))
        self.assertEqual(p_no.sense, Decimal(4))

        # 溢れる星と月: ×1.8 when all retained cards are S/L (non-empty)
        opts, um = ef.rule_options(["溢れる星と月"], strict=False)
        self.assertEqual(um, [])
        r_yes = score_selection(parse_hand("O5 N5 S2 L3"), (1, 2), Rules(**opts))
        r_no = score_selection(parse_hand("O5 N5 S2 O3"), (1, 2), Rules(**opts))
        self.assertEqual(r_yes.sense, Decimal("3.6"))
        self.assertEqual(r_no.sense, Decimal(2))

        # ふたつの共鳴: sense × (☆2 owned count × 0.5)
        opts, um = ef.rule_options(["ふたつの共鳴", "重要な一歩目", "２８３の絆"], owned_count=3, strict=False)
        self.assertEqual(um, [])
        self.assertEqual([e for e in opts["turn_effects"] if e.op == "multiply_sense"][0].value, Decimal("1.0"))
        opts3, um3 = ef.rule_options(["ふたつの共鳴", "重要な一歩目", "２８３の絆", "シンメトリー"], owned_count=4, strict=False)
        self.assertEqual(um3, [])
        self.assertEqual([e for e in opts3["turn_effects"] if e.op == "multiply_sense"][0].value, Decimal("1.5"))
        _, um_zero = ef.rule_options(["ふたつの共鳴"], owned_count=1, strict=False)
        self.assertEqual(um_zero, ["ふたつの共鳴"])
        _, um_incomplete = ef.rule_options(["ふたつの共鳴"], owned_count=3, strict=False)
        self.assertEqual(um_incomplete, ["ふたつの共鳴"])

    def test_forced_slots_and_same_rank_linked_constraints(self):
        hand = parse_hand("S9 L9 O5 N4 S2")
        # forced_slots requires slot 5 (S2) in every legal play.
        self.assertIsNone(score_selection(hand, (1, 2), Rules(forced_slots=(5,))))
        forced_best = best_plays(hand, Rules(forced_slots=(5,)), limit=1)[0]
        self.assertIn(5, forced_best.selected)
        # same_rank_linked forbids picking only one of the two 9s (slots 1 and 2).
        self.assertIsNone(score_selection(hand, (1, 3), Rules(same_rank_linked=True)))
        linked = score_selection(hand, (1, 2), Rules(same_rank_linked=True))
        self.assertIsNotNone(linked)
        self.assertEqual(linked.role, "pair")
        linked_best = best_plays(hand, Rules(same_rank_linked=True), limit=3)
        self.assertTrue(all((1 in p.selected) == (2 in p.selected) for p in linked_best))


if __name__ == "__main__":
    unittest.main()
