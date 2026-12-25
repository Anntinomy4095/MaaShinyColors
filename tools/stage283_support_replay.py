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

from agent.core.stage283_read import (  # noqa: E402 - shared with the watch worker
    CHARGE_THRESHOLD as THRESHOLD, CHARGE_X, CHARGE_Y, DIGITS, POSITIONS,
    read_charge_counters,
)

SCREEN_REGION = [13, 0, 160, 86]
SCREEN_NAMES = {"レッスン": "lesson", "ステージ": "stage"}
DEFAULT_MODEL = ROOT / "dev_assets" / "private" / "models" / "ppocr_v6_small"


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
