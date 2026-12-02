"""Ordinary 283 Stage hands and local advisory output."""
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


if __name__ == "__main__":
    unittest.main()
