#!/usr/bin/env python3
"""Read four support-skill charge counters from recorded 283 Stage PNGs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

try:
    from tools.replay_ocr import MaaOcrRecognizer, ROOT, read_png
except ModuleNotFoundError:
    from replay_ocr import MaaOcrRecognizer, ROOT, read_png

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.core.task_common import resize_numeric


POSITIONS = ("S", "L", "O", "N")
CHARGE_X = (964, 1042, 1118, 1196)
CHARGE_Y = 665
CHARGE_WIDTH, CHARGE_HEIGHT = 60, 21
SCREEN_REGION = [13, 0, 160, 86]
SCREEN_NAMES = {"レッスン": "lesson", "ステージ": "stage"}
DIGITS = r"[0-9]{1,2}"
THRESHOLD = 0.95
DEFAULT_MODEL = ROOT / "dev_assets" / "private" / "models" / "ppocr_v6_small"


def _digit_crop(mask):
    import numpy as np

    rows, columns = np.nonzero(mask)
    if len(rows) < 10:
        return None
    ink = mask[rows.min():rows.max() + 1, columns.min():columns.max() + 1]
    pixels = np.where(ink, 0, 255).astype(np.uint8)
    padded = np.pad(resize_numeric(pixels), 6, constant_values=255)
    return np.ascontiguousarray(np.repeat(padded[:, :, None], 3, axis=2))


def _charge_digit_crops(patch):
    import numpy as np

    blue, green, red = patch.transpose(2, 0, 1)
    current_mask = (blue > 160) & (green > 100) & (red < 90)
    dark = (patch.max(axis=2) - patch.min(axis=2) < 45) & (patch.max(axis=2) < 162)
    columns = np.flatnonzero(dark.any(axis=0))
    gaps = np.flatnonzero(np.diff(columns) > 1)
    if not len(gaps):
        return None, None
    # The slash is the first separate group of grey columns. Validate its slope
    # before excluding it, so a joined slash or occluded total cannot turn into a guess.
    slash_right = columns[gaps[0]]
    slash = dark[:, :slash_right + 1]
    slash_rows, slash_columns = np.nonzero(slash)
    upper = slash_columns[slash_rows < 10]
    lower = slash_columns[slash_rows >= 10]
    if not len(upper) or not len(lower) or float(np.median(upper) - np.median(lower)) < 2:
        return None, None
    target_mask = dark[:, slash_right + 1:]
    return _digit_crop(current_mask), _digit_crop(target_mask)


def _accepted_integer(recognize_digits, pixels):
    if pixels is None:
        return None
    results = recognize_digits(pixels)
    if len(results) != 1:
        return None
    text, score = results[0]
    return int(text) if score >= THRESHOLD and re.fullmatch(DIGITS, text) else None


def read_charge_counters(image, recognize_digits):
    """Read displayed values only. None means the slot was unreadable."""
    if image.shape != (720, 1280, 3):
        raise ValueError("充能读取仅支持 1280×720 BGR 画面")
    charge = {}
    for position, x in zip(POSITIONS, CHARGE_X):
        patch = image[CHARGE_Y:CHARGE_Y + CHARGE_HEIGHT, x:x + CHARGE_WIDTH]
        current_pixels, target_pixels = _charge_digit_crops(patch)
        current = _accepted_integer(recognize_digits, current_pixels)
        target = _accepted_integer(recognize_digits, target_pixels)
        charge[position] = (
            {"current": current, "target": target}
            if current is not None and target is not None and 0 <= current <= target and target > 0
            else None
        )
    return charge


def _recognize_digits(recognizer, pixels):
    from maa.pipeline import JOCR, JRecognitionType

    height, width = pixels.shape[:2]
    param = JOCR(expected=[f"^{DIGITS}$"], roi=[0, 0, width, height],
                 threshold=THRESHOLD, only_rec=True)
    detail = recognizer.tasker.post_recognition(JRecognitionType.OCR, param, pixels).wait().get()
    if not detail or len(detail.nodes) != 1:
        return []
    result = detail.nodes[0].recognition
    return [] if result is None else [(item.text, item.score) for item in result.all_results]


def _read_frame(path, recognizer):
    image = read_png(path)
    labels = recognizer.recognize({
        "expected": "^.+$", "roi": SCREEN_REGION, "threshold": THRESHOLD,
    }, image)["results"]
    visible = {item["text"] for item in labels if item["score"] >= THRESHOLD}
    screen_types = visible.intersection(SCREEN_NAMES)
    turns = {int(match[1]) for label in visible if (match := re.fullmatch(r"TURN\s*([1-9][0-9]?)", label))}
    if len(screen_types) != 1 or len(turns) != 1:
        return {"frame": path.name, "status": "screen_unrecognized"}
    charges = read_charge_counters(image, lambda pixels: _recognize_digits(recognizer, pixels))
    return {"frame": path.name, "screen": SCREEN_NAMES[screen_types.pop()], "turn": turns.pop(),
            "status": "complete" if all(charges.values()) else "charge_unreadable", "charge": charges}


def main(argv=None):
    parser = argparse.ArgumentParser(description="从 283 Stage 录像截图读取四个支援位置的充能数字")
    parser.add_argument("frames", nargs="+", type=Path, metavar="截图")
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL, help="Maa OCR 模型目录，默认使用本机 PP-OCRv6 small")
    args = parser.parse_args(argv)
    try:
        recognizer = MaaOcrRecognizer(args.model)
        reports = [_read_frame(path, recognizer) for path in args.frames]
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps({"input_attempts": recognizer.input_attempts, "frames": reports}, indent=2))
    return 0 if all(report["status"] == "complete" for report in reports) else 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
