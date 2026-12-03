import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from tools import stage283_support_replay as replay


def charge_frame():
    # Synthetic counter regions with separate cyan digits and grey slash/total.
    image = np.full((720, 1280, 3), 212, dtype=np.uint8)
    for x in replay.CHARGE_X:
        image[669:683, x + 15:x + 21] = (255, 167, 0)
        for row in range(5, 19):
            col = x + 34 - (row - 5) // 2
            image[replay.CHARGE_Y + row, col:col + 2] = (70, 70, 70)
        image[670:683, x + 41:x + 48] = (70, 70, 70)
    return image


class Stage283SupportReplayTests(unittest.TestCase):
    def test_independent_digit_reads_keep_the_four_slot_order(self):
        readings = iter(["6", "7", "0", "8", "3", "10", "1", "14"])

        got = replay.read_charge_counters(charge_frame(), lambda _: [(next(readings), 0.99)])

        self.assertEqual(got, {
            "S": {"current": 6, "target": 7},
            "L": {"current": 0, "target": 8},
            "O": {"current": 3, "target": 10},
            "N": {"current": 1, "target": 14},
        })

    def test_missing_slash_does_not_guess_where_total_starts(self):
        image = charge_frame()
        x = replay.CHARGE_X[1]
        image[665:686, x + 26:x + 37] = 212

        got = replay.read_charge_counters(image, lambda _: [("7", 0.99)])

        self.assertIsNone(got["L"])
        self.assertIsNotNone(got["S"])

    def test_rejects_impossible_low_confidence_and_non_numeric_counts(self):
        readings = iter([("8", 0.99), ("7", 0.99), ("0", 0.90), ("8", 0.99),
                         ("I", 1.0), ("10", 0.99), ("0", 0.99), ("0", 0.99)])

        got = replay.read_charge_counters(charge_frame(), lambda _: [next(readings)])

        self.assertEqual(got, dict.fromkeys(replay.POSITIONS))

    def test_unrecognized_screen_does_not_call_digit_reader(self):
        recognizer = Mock()
        recognizer.recognize.return_value = {"results": [{"text": "ユニット編成", "score": 1.0}]}
        with patch.object(replay, "read_png", return_value=charge_frame()):
            got = replay._read_frame(Path("fixture.png"), recognizer)

        self.assertEqual(got, {"frame": "fixture.png", "status": "screen_unrecognized"})
        recognizer.tasker.post_recognition.assert_not_called()
