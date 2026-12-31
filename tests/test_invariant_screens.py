"""Invariant: the same W.I.N.G. page read a few pixels off, or with its texts in another order, is still the same page.

Whole-frame OCR of the private demo recordings (texts and boxes only, no pixels); skipped where they are absent."""
from __future__ import annotations

import collections
import json
import random
import unittest

from agent.core import wing_screen as wsc
from tests.private_frames import PRIVATE

SOURCES = [p for p in (PRIVATE / f"wing-demo{n}-analysis/ocr.jsonl" for n in ("", "2", "4")) if p.is_file()]
PER_SCREEN = 12
SLIDING = {"ScheduleBusy"}      # a card still sliding in: a few pixels later the page has settled
SHIFTS = ((3, 0), (-3, 0), (0, 3), (0, -3))


def frame(texts) -> wsc.Frame:
    return wsc.Frame([(t, tuple(b)) for t, b in texts])


@unittest.skipUnless(SOURCES, "private W.I.N.G. recordings not present")
class ScreenStabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.classifier = wsc.ScreenClassifier()
        pages = collections.defaultdict(list)
        for path in SOURCES:
            for line in path.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                texts = [(t[0], t[-1]) for t in row["texts"] if t[0]]
                screen = cls.classifier.classify(frame(texts)).screen
                if screen and screen not in SLIDING:
                    pages[screen].append((f"{path.parent.name}:{row.get('seq')}", texts))
        cls.pages = {screen: random.Random(1).sample(rows, min(PER_SCREEN, len(rows))) for screen, rows in pages.items()}

    def test_recordings_cover_the_run(self):
        self.assertGreater(len(self.pages), 30)

    def test_a_small_shift_is_the_same_page(self):
        lost = []
        for screen, rows in self.pages.items():
            for name, texts in rows:
                for dx, dy in SHIFTS:
                    moved = [(t, (b[0] + dx, b[1] + dy, b[2], b[3])) for t, b in texts]
                    got = self.classifier.classify(frame(moved)).screen
                    if got != screen:
                        lost.append((screen, got, name, dx, dy))
        self.assertEqual(lost, [])

    def test_the_order_of_the_texts_does_not_matter(self):
        rng = random.Random(2)
        for screen, rows in self.pages.items():
            for name, texts in rows:
                mixed = rng.sample(texts, len(texts))
                self.assertEqual(self.classifier.classify(frame(mixed)).screen, screen, name)


if __name__ == "__main__":
    unittest.main()
