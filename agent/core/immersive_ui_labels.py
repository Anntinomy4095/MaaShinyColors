"""Geometry and labels shared by the fixed game layouts."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Label:
    box: tuple[int, int, int, int]
    text: str
    align: str = "center"
    control: str = ""


def in_region(box, region):
    """Require the upper left and centre to be inside (left, top, right, bottom)."""
    x, y, w, h = box
    left, top, right, bottom = region
    return left <= x <= x + w / 2 < right and top <= y <= y + h / 2 < bottom


def labels(readings, region, table, align="center", control=""):
    return [Label(box, table[text], align, control) for box, text in readings if text in table and in_region(box, region)]


def joined_label(boxes, text, control="action"):
    left = min(x for x, y, w, h in boxes)
    top = min(y for x, y, w, h in boxes)
    right = max(x + w for x, y, w, h in boxes)
    bottom = max(y + h for x, y, w, h in boxes)
    return Label((left, top, right - left, bottom - top), text, control=control)
