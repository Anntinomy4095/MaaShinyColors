"""agent/core/ocr_memo: same pixels are read once; changed pixels, areas or settings are read again."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from maa.pipeline import JOCR
from maa.tasker import Tasker

from agent.core import ocr_memo


class FakeTasker(Tasker):
    def __init__(self, handle):
        self._handle = handle

    def __del__(self):
        pass


class Context:
    def __init__(self, handle=1, tasker=True):
        self.tasker = FakeTasker(handle) if tasker else None
        self.calls = 0
        self.answer = [SimpleNamespace(text="A", score=0.9, box=(0, 0, 4, 4))]

    def run_recognition_direct(self, kind, param, image):
        self.calls += 1
        return None if self.answer is None else SimpleNamespace(all_results=list(self.answer), hit=bool(self.answer))


class MemoTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(ocr_memo, "MEMO", ocr_memo.Memo(limit=3))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.image = np.zeros((40, 60, 3), np.uint8)

    def param(self, roi=(10, 10, 20, 10), **kw):
        return JOCR(expected=[".+"], roi=roi, threshold=0.3, **kw)

    def test_only_the_area_decides(self):
        c = Context()
        first = ocr_memo.results(c, self.param(), self.image)
        other = self.image.copy()
        other[0, 0] = 255   # outside the area
        self.assertEqual([r.text for r in ocr_memo.results(c, self.param(), other)], [r.text for r in first])
        self.assertEqual(c.calls, 1)
        other[10, 10] = 1   # one pixel inside
        ocr_memo.results(c, self.param(), other)
        self.assertEqual(c.calls, 2)

    def test_settings_area_and_tasker_are_separate(self):
        c = Context()
        ocr_memo.results(c, self.param(), self.image)
        ocr_memo.results(c, self.param(only_rec=True), self.image)
        ocr_memo.results(c, self.param(roi=(11, 10, 20, 10)), self.image)
        self.assertEqual(c.calls, 3)
        d = Context(handle=2)
        ocr_memo.results(d, self.param(), self.image)
        self.assertEqual(d.calls, 1)

    def test_empty_reading_is_kept_but_a_failed_call_is_not(self):
        c = Context()
        c.answer = []
        self.assertEqual(ocr_memo.results(c, self.param(), self.image), [])
        ocr_memo.results(c, self.param(), self.image)
        self.assertEqual(c.calls, 1)
        c = Context(handle=3)
        c.answer = None
        ocr_memo.results(c, self.param(), self.image)
        ocr_memo.results(c, self.param(), self.image)
        self.assertEqual(c.calls, 2)

    def test_doubles_and_special_areas_are_never_kept(self):
        for context, roi in ((Context(tasker=False), (10, 10, 20, 10)), (Context(), (0, 0, 0, 0)), (Context(), (-20, 0, 10, 10))):
            ocr_memo.results(context, self.param(roi=roi), self.image)
            ocr_memo.results(context, self.param(roi=roi), self.image)
            self.assertEqual(context.calls, 2)

    def test_callers_cannot_change_a_kept_reading_and_the_store_is_bounded(self):
        c = Context()
        ocr_memo.results(c, self.param(), self.image).clear()
        self.assertEqual(len(ocr_memo.results(c, self.param(), self.image)), 1)
        for x in range(6):
            ocr_memo.results(c, self.param(roi=(x, 0, 5, 5)), self.image)
        self.assertEqual(len(ocr_memo.MEMO.items), 3)


if __name__ == "__main__":
    unittest.main()
