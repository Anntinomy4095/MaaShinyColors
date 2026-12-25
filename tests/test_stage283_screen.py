"""Offline replay of the 283ステージ screen classifier on the user's private 2026-12-02 captures.

The frames live under dev_assets/private (never committed); the tests skip when they are missing.
"""
from __future__ import annotations

import unittest
from pathlib import Path

import numpy as np

from agent.core import stage283_screen as s

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

_DIRS = (
    Path(__file__).resolve().parents[1] / "dev_assets" / "private" / "captures-20261202-105152Z",
    Path(r"C:\Users\public\maa\dev_assets\private\captures-20261202-105152Z"),
)
FRAMES = next((d for d in _DIRS if d.is_dir()), None)

# Frame number -> screen, verified by eye on the 2026-12-02 captures.
EXPECTED = {
    144: "week_board", 425: "week_board", 1089: "week_board",
    179: "battle_lesson", 593: "battle_stage", 569: "battle_stage",
    261: "card_pick", 631: "result", 674: "jishuren", 1064: "jishuren",
}


class Stage283ScreenSyntheticTests(unittest.TestCase):
    def test_blank_frame_is_unknown(self):
        self.assertEqual(s.classify(np.zeros((720, 1280, 3), dtype=np.uint8)), "unknown")

    def test_rejects_wrong_size(self):
        with self.assertRaises(ValueError):
            s.classify(np.zeros((360, 640, 3), dtype=np.uint8))


def box_reader(texts):
    """Fake line reader: returns the text registered for a crop of that box's size."""
    sizes = {(y1 - y0, x1 - x0): text for (x0, y0, x1, y1), text in texts.items()}
    return lambda crop: [(sizes[crop.shape[:2]], 0.99)] if crop.shape[:2] in sizes else []


class Stage283DetectSyntheticTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((720, 1280, 3), dtype=np.uint8)

    def test_header_anchor_and_formation_breadcrumb(self):
        detection = s.detect(self.frame, box_reader({s.BOX_HEADER: "283ステージ"}))
        self.assertEqual((detection.screen, detection.in_stage283), ("entry", True))
        detection = s.detect(self.frame, box_reader({s.BOX_HEADER: "ユニット編成", s.BOX_TOP_CENTER: "ステ一ジ選択"}))
        self.assertEqual((detection.screen, detection.kind, detection.in_stage283), ("formation", "unit_select", True))
        detection = s.detect(self.frame, box_reader({s.BOX_HEADER: "ユニット編成"}))
        self.assertEqual((detection.screen, detection.in_stage283), ("unknown", None))

    def test_other_header_is_outside_and_blank_header_is_no_evidence(self):
        self.assertEqual(s.detect(self.frame, box_reader({s.BOX_HEADER: "ホーム"})).in_stage283, False)
        self.assertIsNone(s.detect(self.frame, box_reader({})).in_stage283)

    def test_dimmed_frame_uses_the_dialog_title(self):
        self.frame[5:85, 20:300] = 150  # grey text under a translucent veil
        self.assertTrue(s.dimmed(self.frame))
        detection = s.detect(self.frame, box_reader({}), lambda frame: "所持心得")
        self.assertEqual((detection.screen, detection.in_stage283), ("insight_list", True))
        detection = s.detect(self.frame, box_reader({}), lambda frame: "")
        self.assertEqual((detection.screen, detection.in_stage283), ("popup", None))


@unittest.skipIf(FRAMES is None or Image is None, "private 283ステージ captures not available")
class Stage283ScreenReplayTests(unittest.TestCase):
    def test_known_frames(self):
        for number, name in EXPECTED.items():
            path = FRAMES / ("frame-%06d.png" % number)
            if not path.exists():
                self.skipTest("missing %s" % path.name)
            frame = np.asarray(Image.open(path).convert("RGB"))
            with self.subTest(frame=number):
                self.assertEqual(s.classify(frame), name)


if __name__ == "__main__":
    unittest.main()
