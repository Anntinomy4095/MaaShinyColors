"""Reuse OCR results for unchanged pixels (2026-12-23, user: 所有任务都偏慢).

Most of a task loop's time was OCR of text that had not changed: every poll read the same dialog rows, names and
counts again (Match 0.8 s, the Business error area 0.36 s). The recogniser is deterministic, so a crop whose bytes,
area and settings equal an earlier one gives the same text; any changed pixel is read again. Results are kept per
Maa tasker and never written to disk. An OCR that Maa did not run is not remembered.
"""
from __future__ import annotations

from collections import OrderedDict
import dataclasses
import hashlib
import threading

LIMIT = 768


class Memo:
    def __init__(self, limit=LIMIT):
        self.limit, self.lock, self.items = limit, threading.Lock(), OrderedDict()
        self.hits = self.misses = 0

    def get(self, key):
        with self.lock:
            value = self.items.get(key)
            if value is None:
                self.misses += 1
                return None
            self.items.move_to_end(key)
            self.hits += 1
            return value

    def put(self, key, value):
        with self.lock:
            self.items[key] = value
            self.items.move_to_end(key)
            while len(self.items) > self.limit:
                self.items.popitem(last=False)


MEMO = Memo()


def _key(context, param, image):
    from maa.tasker import Tasker

    tasker = getattr(context, "tasker", None)
    if not isinstance(tasker, Tasker):   # test doubles answer from a script, not from pixels
        return None
    x, y, width, height = (int(v) for v in param.roi)
    if x < 0 or y < 0 or width <= 0 or height <= 0 or y + height > image.shape[0] or x + width > image.shape[1]:
        return None                      # Maa gives such areas another meaning (whole picture, from the far edge)
    crop = image[y:y + height, x:x + width]
    return (int(tasker._handle), repr(sorted(dataclasses.asdict(param).items())), crop.shape, str(crop.dtype),
            hashlib.blake2b(crop.tobytes(), digest_size=16).digest())


def results(context, param, image) -> list:
    """``all_results`` of ``run_recognition_direct(OCR, param, image)``; [] when nothing was read."""
    from maa.pipeline import JRecognitionType

    key = _key(context, param, image)
    if key is not None:
        known = MEMO.get(key)
        if known is not None:
            return list(known)
    detail = context.run_recognition_direct(JRecognitionType.OCR, param, image)
    if detail is None:
        return []
    found = tuple(getattr(detail, "all_results", None) or ())
    if key is not None:
        MEMO.put(key, found)
    return list(found)
