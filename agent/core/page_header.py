"""Stateless single-frame cached OCR classifier for Enza's top-left page headers and modal title hints."""
from __future__ import annotations

from collections import OrderedDict
import hashlib
import json
import re
import threading

import numpy as np
from maa.custom_recognition import CustomRecognition

from agent.core import task_common as tc

DEFAULT_ROI = (30, 8, 410, 56)
MODAL_TITLE_ROI = (320, 85, 640, 195)
DEFAULT_THRESHOLD = 0.5
OCR_RAW_THRESHOLD = 0.3
CACHE_SIZE = 8
MAX_TITLE_HINT_LEN = 24
_LETTER_RE = re.compile(r"[A-Za-z\u3040-\u30ff\u4e00-\u9fff]")
_RATIO_RE = re.compile(r"^\d+\s*/\s*\d+$")
_NOISE_TITLES = frozenset({"NEW", "NEW!", "NEW!!", "CLEAR", "OK", "CLOSE", "SKIP", "LOG", "HIDE"})


def _parse_params(raw):
    if isinstance(raw, dict):
        data = raw
    elif isinstance(raw, str) and raw.strip():
        try:
            data = json.loads(raw)
        except ValueError:
            return [], DEFAULT_ROI, DEFAULT_THRESHOLD
    else:
        return [], DEFAULT_ROI, DEFAULT_THRESHOLD
    if not isinstance(data, dict):
        return [], DEFAULT_ROI, DEFAULT_THRESHOLD
    raw_expected = data.get("expected")
    if isinstance(raw_expected, str):
        expected = [raw_expected] if raw_expected else []
    elif isinstance(raw_expected, list):
        expected = [p for p in raw_expected if isinstance(p, str) and p]
    else:
        expected = []
    roi = DEFAULT_ROI
    raw_roi = data.get("roi")
    if isinstance(raw_roi, (list, tuple)) and len(raw_roi) == 4 and all(isinstance(v, (int, float)) for v in raw_roi):
        roi = tuple(int(v) for v in raw_roi)
    raw_threshold = data.get("threshold", DEFAULT_THRESHOLD)
    threshold = float(raw_threshold) if isinstance(raw_threshold, (int, float)) else DEFAULT_THRESHOLD
    return expected, roi, threshold


def _clamp_roi(image, roi):
    height, width = image.shape[:2]
    x, y, w, h = roi
    x0 = max(0, min(width, int(x)))
    y0 = max(0, min(height, int(y)))
    x1 = max(x0, min(width, int(x) + max(0, int(w))))
    y1 = max(y0, min(height, int(y) + max(0, int(h))))
    return (x0, y0, x1 - x0, y1 - y0)


def _extract_candidates(detail):
    results = getattr(detail, "all_results", None) or [] if detail is not None else []
    rows = []
    for item in results:
        raw_text = getattr(item, "text", None)
        box = list(getattr(item, "box", None) or ())
        score = float(getattr(item, "score", 0.0) or 0.0)
        if not isinstance(raw_text, str) or len(box) != 4:
            continue
        text = tc.normalize_text(raw_text)
        if not text:
            continue
        rows.append((text, score, [int(v) for v in box]))
    if not rows:
        return []
    rows.sort(key=lambda r: (r[2][1] + r[2][3] / 2.0, r[2][0]))
    lines = []
    for row in rows:
        cy = row[2][1] + row[2][3] / 2.0
        if lines and abs(lines[-1][0] - cy) <= 14:
            lines[-1][1].append(row)
        else:
            lines.append([cy, [row]])
    candidates = list(rows)
    seen = {(t, tuple(b)) for t, _, b in candidates}
    for _, line_rows in lines:
        if len(line_rows) <= 1:
            continue
        ordered = sorted(line_rows, key=lambda r: r[2][0])
        joined = "".join(r[0] for r in ordered)
        min_score = min(r[1] for r in ordered)
        x0 = min(r[2][0] for r in ordered)
        y0 = min(r[2][1] for r in ordered)
        x1 = max(r[2][0] + r[2][2] for r in ordered)
        y1 = max(r[2][1] + r[2][3] for r in ordered)
        union_box = [x0, y0, x1 - x0, y1 - y0]
        if (joined, tuple(union_box)) not in seen:
            candidates.append((joined, min_score, union_box))
            seen.add((joined, tuple(union_box)))
    return candidates


def _run_ocr_candidates(context, image, roi):
    from maa.pipeline import JOCR, JRecognitionType

    param = JOCR(expected=[".+"], roi=tuple(roi), threshold=OCR_RAW_THRESHOLD)
    detail = context.run_recognition_direct(JRecognitionType.OCR, param, image)
    return _extract_candidates(detail)


def _sanitize_title_hint(text):
    if not isinstance(text, str):
        return None
    cleaned = re.sub(r"[\x00-\x1f\x7f\\/]+", "", tc.normalize_text(text)).strip()
    if len(cleaned) < 2 or len(cleaned) > MAX_TITLE_HINT_LEN:
        return None
    stripped = cleaned
    for tok in _NOISE_TITLES:
        stripped = re.sub(re.escape(tok), "", stripped, flags=re.IGNORECASE)
    if not stripped or not _LETTER_RE.search(stripped):
        return None
    return cleaned


def read_title_hint(context, image, rois=(DEFAULT_ROI, MODAL_TITLE_ROI)):
    """Read-only title probe for failure diagnosis: checks top-left header then modal title band."""
    if context is None or image is None or getattr(image, "ndim", 0) < 2 or getattr(image, "size", 0) == 0:
        return None
    for roi in rois:
        bounded = _clamp_roi(image, roi)
        if bounded[2] <= 0 or bounded[3] <= 0:
            continue
        try:
            candidates = _run_ocr_candidates(context, image, bounded)
        except Exception:
            continue
        for text, score, _ in sorted(candidates, key=lambda c: (-score_weight(c), -len(c[0]), -c[1])):
            if score < 0.45:
                continue
            if _RATIO_RE.match(text):
                continue
            hint = _sanitize_title_hint(text)
            if hint is not None:
                return hint
    return None


def score_weight(candidate):
    text = candidate[0]
    if text.upper() in _NOISE_TITLES or _RATIO_RE.match(text):
        return -1
    if any(tok in text.upper() for tok in _NOISE_TITLES) and len(text) <= 12:
        return 0
    return 1


class PageHeaderRecognition(CustomRecognition):
    """Cached OCR matcher for page header titles; evaluates OCR at most once per (frame header crop, ROI)."""

    def __init__(self, cache_size=CACHE_SIZE):
        super().__init__()
        self._cache_size = max(1, int(cache_size))
        self._lock = threading.Lock()
        self._cache = OrderedDict()

    def _get_candidates(self, context, image, roi):
        bounded = _clamp_roi(image, roi)
        if bounded[2] <= 0 or bounded[3] <= 0:
            return [], False
        x, y, w, h = bounded
        crop = np.ascontiguousarray(image[y:y + h, x:x + w])
        digest = hashlib.blake2b(crop.tobytes(), digest_size=16).digest()
        key = (bounded, digest)
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                self._cache.move_to_end(key)
                return cached, True
        candidates = _run_ocr_candidates(context, image, bounded)
        with self._lock:
            self._cache[key] = candidates
            self._cache.move_to_end(key)
            while len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        return candidates, False

    def analyze(self, context, argv):
        image = getattr(argv, "image", None)
        if image is None or getattr(image, "ndim", 0) < 2 or getattr(image, "size", 0) == 0:
            return None
        expected, roi, threshold = _parse_params(getattr(argv, "custom_recognition_param", None))
        if not expected:
            return None
        candidates, was_cached = self._get_candidates(context, image, roi)
        for pattern in expected:
            try:
                regex = re.compile(pattern)
            except re.error:
                continue
            for text, score, box in candidates:
                if score >= threshold and regex.search(text):
                    detail = json.dumps({"text": text, "score": round(score, 4), "cached": was_cached},
                                        ensure_ascii=False)
                    return CustomRecognition.AnalyzeResult(box=tuple(box), detail=detail)
        return None
