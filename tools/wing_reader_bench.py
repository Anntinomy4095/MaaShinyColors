#!/usr/bin/env python3
"""Benchmark the Produce readers on labelled screenshots, without a game or device."""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
from statistics import median
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
READING_SCREENS = {"Hub", "Schedule", "AuditionTab", "AuditionLocked", "Review", "Live"}
DEMO_CLIPS = ((652, 684), (1080, 1091), (1796, 1809), (1896, 1910), (2224, 2227))


def clip(value):
    parts = value.split(":")
    if len(parts) != 2 or not all(p.isdecimal() for p in parts) or int(parts[0]) > int(parts[1]):
        raise argparse.ArgumentTypeError("片段格式为 起始帧:结束帧")
    return tuple(map(int, parts))


def fingerprint(rows):
    payload = json.dumps(rows, sort_keys=True, separators=(",", ":"), default=lambda o: o.tolist())
    return sha256(payload.encode()).hexdigest()


class OfflineContext:
    """Expose the production direct recognition call through a screenshot-only Maa tasker."""

    def __init__(self, recognizer):
        self.recognizer = recognizer
        self.calls = 0

    def run_recognition_direct(self, kind, param, image):
        self.calls += 1
        detail = self.recognizer.tasker.post_recognition(kind, param, image).wait().get()
        return detail.nodes[0].recognition if detail and detail.nodes else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=ROOT, help="要加载的源码工作树")
    parser.add_argument("--fixtures", type=Path, required=True, help="含 dev_assets/private 的资料工作树")
    parser.add_argument("--labels", type=Path, default=ROOT / "tools/wing_demo2_labels.json")
    parser.add_argument("--clip", type=clip, action="append", help="保留的录影片段，可重复填写")
    parser.add_argument("--mode", choices=("ocr", "schedule"), default="ocr",
                        help="原生 OCR 读屏，或用保存的文字框测课程页计算")
    parser.add_argument("--repeat", type=int, default=2)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat 必须大于 0")

    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    sys.path.insert(0, str(args.repo.resolve()))
    import numpy as np

    from agent.core import wing_custom, wing_nav, wing_screen
    from tools import replay_ocr, wing_demo_replay

    wing_demo_replay.ROOT = args.fixtures.resolve()
    labels = wing_demo_replay.load_labels(args.labels)
    clips = args.clip or DEMO_CLIPS
    samples = []
    context = None
    for _, doc in wing_demo_replay.segment_docs(labels):
        for row in wing_demo_replay.load_samples(doc):
            seq = row["seq"]
            screen = doc["labels"].get(str(seq), "").split("|")[0]
            if args.mode == "schedule":
                if screen != "Schedule" or (args.clip and not any(lo <= seq <= hi for lo, hi in clips)):
                    continue
            elif screen not in READING_SCREENS or not any(lo <= seq <= hi for lo, hi in clips):
                continue
            samples.append((screen, row))
    if not samples:
        parser.error("指定范围没有符合的标注帧")
    if args.mode == "schedule" and not args.clip:
        count = min(24, len(samples))
        samples = [samples[i * (len(samples) - 1) // max(1, count - 1)] for i in range(count)]

    frames = []
    inputs = []
    for screen, row in samples:
        pixels = wing_demo_replay.load_rgb(row["file"])
        inputs.append((row["seq"], screen, sha256(pixels.tobytes()).hexdigest(), row["texts"]))
        if args.mode == "ocr":
            image = np.ascontiguousarray(pixels[:, :, ::-1])
            frames.append((screen, wing_custom.frame_of(image), wing_custom._digest(image)))
        else:
            frames.append((screen, wing_screen.Frame(row["texts"], _image=pixels), None))
    nodes = wing_screen.load_nodes()
    if args.mode == "ocr":
        context = OfflineContext(replay_ocr.MaaOcrRecognizer(
            args.fixtures.resolve() / "dev_assets/private/models/ppocr_v6_small"))

    def readers(items):
        session = wing_custom.WingSession()
        saved_texts = wing_screen.BoxBackend()
        return [
            wing_screen.read_screen(screen, wing_screen.Evaluator(
                nodes, session.backend(context, digest) if context is not None else saved_texts), frame)
            for screen, frame, digest in items
        ]

    readers(frames[:1])
    times, calls, reading_hashes, decision_hashes = [], [], set(), set()
    for _ in range(args.repeat):
        if context is not None:
            context.calls = 0
        start = perf_counter()
        outputs = readers(frames)
        times.append(perf_counter() - start)
        calls.append(context.calls if context is not None else 0)
        reading_hashes.add(fingerprint(outputs))
        decisions = [wing_nav.WingNavRuntime().decide(screen, reading).to_dict()
                     for (screen, _, _), reading in zip(frames, outputs)]
        decision_hashes.add(fingerprint(decisions))
    if context is not None and context.recognizer.input_attempts:
        raise RuntimeError("离线控制器收到了输入请求")
    if len(reading_hashes) != 1 or len(decision_hashes) != 1:
        raise RuntimeError("相同输入产生不同的读数或决策")
    print(json.dumps({"mode": args.mode, "frames": len(frames), "screens": Counter(s for s, _, _ in frames),
                      "input_sha256": fingerprint(inputs), "readings_sha256": reading_hashes.pop(),
                      "decisions_sha256": decision_hashes.pop(), "ocr_calls": calls,
                      "seconds": [round(t, 6) for t in times], "median_seconds": round(median(times), 6)},
                     sort_keys=True), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
