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
from agent.core import match_reader as mr, match_task as mt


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


# Match header reuse leaves all resource readings fresh
class SkipHeaderCacheTests(unittest.TestCase):
    def test_only_equal_successful_header_pixels_are_reused(self):
        calls = []
        result = ["エリア1ステージ1"]
        def number(*args, **kwargs):
            calls.append((args[1:], kwargs))
            return result[0]
        cache = mr.SkipHeaderCache()
        vision = cache.bind(SimpleNamespace(number=number))
        image = np.zeros((720, 1280, 3), np.uint8)
        crop = (70, 200, 300, 28)
        read = lambda frame=image, box=crop: vision.number(frame, box, "light", mt.HEADER_PATTERN.pattern)
        self.assertIsNotNone(mt.parse_header(read()))
        self.assertEqual(read(image.copy()), result[0])
        self.assertEqual(len(calls), 1)
        image[200, 70, 0] = 1
        read()
        self.assertEqual(len(calls), 2)
        read(box=(71, 200, 300, 28))
        self.assertEqual(len(calls), 3)
        result[0] = None
        image[200, 70, 0] = 2
        read(); read()
        self.assertEqual(len(calls), 5)
        self.assertLessEqual(len(cache.entries), 16)

    def test_counts_cost_rights_parameters_and_new_run_are_not_reused(self):
        calls = []
        def number(*args, **kwargs):
            calls.append(1)
            return "エリア1ステージ1"
        source = SimpleNamespace(number=number, text=lambda *a: "1/20", hit=lambda *a: True)
        cache = mr.SkipHeaderCache()
        image = np.zeros((720, 1280, 3), np.uint8)
        crop = (70, 200, 300, 28)
        for _ in range(2):
            vision = cache.bind(source)
            vision.number(image, crop, "light", r"[0-9]{1,2}", unanimous=True)
            vision.number(image, crop, "light", mt.RIGHTS_PATTERN)
        self.assertEqual(len(calls), 4)
        vision.number(image, crop, "light", mt.HEADER_PATTERN.pattern)
        vision.number(image, crop, "light", mt.HEADER_PATTERN.pattern, cutoff=127)
        self.assertEqual(len(calls), 6)
        self.assertTrue(vision.hit("guard", image))
        self.assertEqual(vision.text(image, crop), "1/20")
        mr.SkipHeaderCache().bind(source).number(image, crop, "light", mt.HEADER_PATTERN.pattern)
        self.assertEqual(len(calls), 7)

    def test_cache_is_bounded_and_reset_at_new_task(self):
        from unittest.mock import Mock
        from agent.core.match_custom import MatchRuntime
        source = SimpleNamespace(number=lambda *a, **kw: "エリア1ステージ1")
        image = np.zeros((720, 1280, 3), np.uint8)
        runtime = MatchRuntime(vision=lambda context: source)
        cache = runtime._header_cache
        for x in range(18):
            cache.bind(source).number(image, (x, 200, 300, 28), "light", mt.HEADER_PATTERN.pattern)
        self.assertEqual(len(cache.entries), 16)
        run = mt.MatchRun(mt.MatchConfig(sample_only=True), Mock())
        runtime.started(run)
        self.assertIsNot(runtime._header_cache, cache)
        self.assertEqual(runtime._header_cache.entries, {})
