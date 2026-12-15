"""Unit tests for ``agent.core.page_header`` (single-frame OCR header caching & title hint fallback)."""
from concurrent.futures import ThreadPoolExecutor
import json
import sys
from types import SimpleNamespace
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.core import page_header as ph


class _FakeContext:
    def __init__(self, responses):
        self.responses = dict(responses)
        self.calls = []

    def run_recognition_direct(self, rec_type, param, image):
        roi = tuple(param.roi)
        key = (roi, int(image[roi[1], roi[0], 0]))
        self.calls.append((rec_type, roi))
        rows = self.responses.get(key, [])
        return SimpleNamespace(all_results=[SimpleNamespace(text=t, score=s, box=b) for t, s, b in rows])


class PageHeaderTests(unittest.TestCase):
    def _arg(self, image, expected, roi=None, threshold=None):
        param = {"expected": expected}
        if roi is not None:
            param["roi"] = roi
        if threshold is not None:
            param["threshold"] = threshold
        return SimpleNamespace(image=image, custom_recognition_param=json.dumps(param))

    def test_caches_header_ocr_once_per_frame_across_many_pages(self):
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        ctx = _FakeContext({(ph.DEFAULT_ROI, 0): [("営業", 0.99, [46, 18, 60, 36])]})
        rec = ph.PageHeaderRecognition()

        for pat in ["^ミッション$", "^ショップ$", "^フェス$", "^アイドル$", "^マッチライブ$"] * 3:
            self.assertIsNone(rec.analyze(ctx, self._arg(image, [pat])))
        hit = rec.analyze(ctx, self._arg(image, ["^営業$"]))
        self.assertIsNotNone(hit)
        self.assertEqual(tuple(hit.box), (46, 18, 60, 36))
        detail = json.loads(hit.detail)
        self.assertEqual((detail["text"], detail["cached"]), ("営業", True))
        self.assertEqual(len(ctx.calls), 1)

        # Changing pixels inside header ROI invalidates and re-runs OCR once.
        image2 = image.copy()
        image2[ph.DEFAULT_ROI[1], ph.DEFAULT_ROI[0], 0] = 7
        ctx.responses[(ph.DEFAULT_ROI, 7)] = [("ショップ", 0.97, [44, 18, 82, 38])]
        hit2 = rec.analyze(ctx, self._arg(image2, ["^ショップ$"]))
        self.assertIsNotNone(hit2)
        self.assertEqual(len(ctx.calls), 2)

    def test_joins_split_tokens_on_same_line_and_handles_concurrent_calls(self):
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        ctx = _FakeContext({
            (ph.DEFAULT_ROI, 0): [
                ("プロデュース", 0.92, [38, 18, 120, 32]),
                ("アイテム準備", 0.90, [162, 19, 140, 32]),
            ]
        })
        rec = ph.PageHeaderRecognition()

        def probe(pat):
            return rec.analyze(ctx, self._arg(image, [pat])) is not None

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(probe, ["^プロデュースアイテム準備$"] * 8))
        self.assertTrue(all(results))
        self.assertEqual(len(ctx.calls), 1)

    def test_read_title_hint_prefers_valid_header_and_falls_back_to_modal(self):
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        ctx = _FakeContext({
            (ph.DEFAULT_ROI, 0): [("NEW!!", 0.99, [40, 18, 60, 20]), ("20/20", 0.99, [100, 18, 60, 20])],
            (ph.MODAL_TITLE_ROI, 0): [("イベント/詳細\\x\n", 0.88, [450, 120, 200, 36])],
        })
        self.assertEqual(ph.read_title_hint(ctx, image), "イベント詳細x")


if __name__ == "__main__":
    unittest.main()
