"""Read-only Home 「営業」 button status hint. Never taps.

On the canonical 1280x720 Home frame:
- When at least one business slot is completed, a pink/red count badge sits at the top-right corner
  of the 「営業」 button (measured on ``business-native-20261003-frames/frame-001.png``: x=825..857, y=603..633,
  fill=0.366 in ``[840:872, 602:634]`` vs 0.000 on ``home-20261003-nobadge.png``).
- Otherwise, while jobs are running, the button reads 「完了まで あと H:MM」 in ``TIMER_ROI``.
Never guesses ``empty`` from the Home screen alone.
"""
from __future__ import annotations

from agent.core import business_task as bt

BADGE_ROI = (824, 602, 40, 34)
TIMER_ROI = (748, 624, 114, 48)
BADGE_FILL_POSITIVE = 0.12
MIN_OCR = 0.65


def _rgb_pixels(image, roi):
    x, y, w, h = roi
    if hasattr(image, "crop"):
        crop = image.convert("RGB").crop((x, y, x + w, y + h))
        return [list(crop.get_flattened_data())]
    region = image[y:y + h, x:x + w, :3]
    return [[(int(p[2]), int(p[1]), int(p[0])) for p in row] for row in region]


def badge_fill(image, roi=BADGE_ROI) -> float:
    """Fraction of pink/red completion-badge pixels at the top-right of the Home 「営業」 button."""
    total = hit = 0
    for row in _rgb_pixels(image, roi):
        for r, g, b in row:
            total += 1
            if r >= 200 and g <= 110 and 70 <= b <= 170 and r - g >= 110:
                hit += 1
    return hit / total if total else 0.0


def read(image, ocr=None, min_ocr: float = MIN_OCR):
    """Return ``{"state": "completed", "remaining_s": 0}`` or ``{"state": "running", "remaining_s": s}``, or None."""
    try:
        if badge_fill(image) >= BADGE_FILL_POSITIVE:
            return {"state": "completed", "remaining_s": 0}
        if ocr is None:
            return None
        rows = list(ocr(image, TIMER_ROI))
        texts = [text for text, score, *_ in rows if isinstance(text, str) and float(score) >= min_ocr]
        secs = bt.parse_remaining_seconds(texts)
        if secs is not None and secs >= 0:
            return {"state": "running", "remaining_s": int(secs)}
        return None
    except Exception:
        return None
