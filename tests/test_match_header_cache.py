"""Match header reuse leaves all resource readings fresh."""
import unittest
from types import SimpleNamespace
import numpy as np
from agent.core import match_reader as mr, match_task as mt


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
