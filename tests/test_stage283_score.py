"""283 Stage hands, effect estimates and local advisory output."""
from decimal import Decimal
from io import StringIO
import unittest
from unittest.mock import patch

from agent.core.stage283_score import Rules, best_plays, flush_draws, parse_hand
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


if __name__ == "__main__":
    unittest.main()
