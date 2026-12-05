import unittest

from agent.core.true_end.team_v2_exact import TopK
from agent.core.true_end.team_v2_features import TeamScore, rank_measures


def _score(value=80.0, mental=300.0):
    return TeamScore(value, 100.0, 1.0, 0.0, 0, 500.0, 0.0, sp_final=200.0,
                     hand_early=5000.0, hand_final=8000.0, mental_final=mental)


class ExactRankingTests(unittest.TestCase):
    def test_partition_keeps_equal_numeric_rank_for_card_id_tiebreak(self):
        score = _score()
        late_id = ("p", "Vo", ("s1", "s2", "s3", "s4"), "guest-z")
        early_id = ("p", "Vo", ("s1", "s2", "s3", "s4"), "guest-a")
        parent = TopK(1)
        parent.offer(score, late_id, late_id)
        worker = TopK(1, parent.floor)
        worker.offer(score, early_id, early_id)

        for _, key, team in worker.ranked():
            parent.offer(score, key, team)

        self.assertEqual(parent.ranked()[0][1], early_id)

    def test_bound_keeps_a_higher_primary_bin_even_with_a_worse_margin(self):
        score = _score()
        floor = rank_measures(score.score, score)
        top = TopK(1, floor)

        # A rank of 80.000001 is ahead of 80.000000, even though the raw difference can be below 1e-6.
        self.assertFalse(top.prunable((floor[0] + 0.6e-6, floor[1] - 1, floor[2], floor[3])))
        # Inside the same primary bin, it is safe to decide using the margin.
        self.assertTrue(top.prunable((floor[0] + 0.1e-6, floor[1] - 1, floor[2], floor[3])))
        self.assertFalse(top.prunable(floor))

    def test_worker_drops_a_lower_rounded_primary_even_with_a_better_margin(self):
        score = _score()
        top = TopK(1, rank_measures(score.score, score))
        top.offer(_score(80.0 - 0.6e-6, mental=310.0), ("p", "Vo", (), "guest"), object())
        self.assertEqual(top.ranked(), [])


if __name__ == "__main__":
    unittest.main()
