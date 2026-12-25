#!/usr/bin/env python3
"""Measure offline card-list recognition in this checkout or a supplied baseline checkout."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
from statistics import median
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def measure(operation, repeat):
    timings = []
    fingerprints = set()
    for _ in range(repeat):
        start = perf_counter()
        result = operation()
        timings.append(perf_counter() - start)
        fingerprints.add(digest(result))
    if len(fingerprints) != 1:
        raise RuntimeError("同一输入的输出在重复运行中发生变化")
    return {"seconds": [round(t, 6) for t in timings], "median_seconds": round(median(timings), 6),
            "output_sha256": fingerprints.pop()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=ROOT, help="要加载的工作树，可指向基线")
    parser.add_argument("--assets", type=Path, help="含 manifest.json 与 cards/ 的目录")
    parser.add_argument("--scan", type=Path, action="append", default=[], help="原生扫描帧目录，可重复指定")
    parser.add_argument("--frames", type=int, default=12, help="每段扫描均匀取样的帧数")
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--ocr-model", type=Path, help="另做全量扫描回放时使用的 Maa 模型目录")
    parser.add_argument("--replay-only", action="store_true", help="只做全量回放")
    args = parser.parse_args()
    if args.repeat < 1 or args.frames < 1:
        parser.error("--repeat 与 --frames 必须大于 0")
    if bool(args.scan) != bool(args.assets) or (args.ocr_model and not args.scan):
        parser.error("原生回放须同时提供 --scan 和 --assets")
    if args.replay_only and not args.ocr_model:
        parser.error("--replay-only 需要 --ocr-model")

    # Set before importing NumPy, matching the host's scan process.
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    sys.path.insert(0, str(args.repo.resolve()))
    import numpy as np
    from PIL import Image, __version__ as pillow_version

    from agent.core import card_inventory as ci, card_list_scan as cs, owned_levels as ol
    from tools.card_scan_replay import read_plan, replay, run_record, summary

    frames = []
    if args.assets:
        index = ci.CardIndex.from_assets(args.assets)
        if not args.replay_only:
            for folder in args.scan:
                plan = read_plan(run_record(folder))
                count = min(args.frames, len(plan))
                if not count:
                    parser.error(f"扫描记录没有可读帧：{folder.name}")
                for i in range(count):
                    frame_no, _, offset = plan[i * (len(plan) - 1) // max(1, count - 1)]
                    with Image.open(folder / f"frame-{frame_no:03d}.png") as image:
                        hint = cs.VIEWPORT[0] + ((cs.FIRST_ROW_LEAD - offset) % cs.ROW_PITCH)
                        frames.append((image.convert("RGB"), hint))
    else:
        from tests.test_card_inventory import frame_with, synthetic_refs

        refs = synthetic_refs()
        index = ci.CardIndex(list(refs), list(refs.values()))
        for offset in (170, 184, 213, 249, 323):
            frame, _ = frame_with(refs, offset=offset, blank=("r2c4",))
            frames.append((frame, offset))

    catalog = sha256(digest((index.ids, index.meta)).encode())
    for matrix in (index.coarse, index.fine, index.edge):
        catalog.update(matrix.tobytes())
    print(json.dumps({"python": platform.python_version(), "numpy": np.__version__, "pillow": pillow_version,
                      "openblas_threads": 1, "references": len(index.ids), "reference_sha256": catalog.hexdigest()}),
          flush=True)
    if frames:
        warm_frame, warm_hint = frames[0]
        ci.recognise(warm_frame, index, badge_retry=True, y_hint=warm_hint)
        corpus = digest([(sha256(frame.tobytes()).hexdigest(), hint) for frame, hint in frames])
        for name in ("full-grid", "scroll-hint"):
            def recognise_frames():
                return [ci.recognise(frame, index, badge_retry=True, y_hint=hint if name == "scroll-hint" else None)
                        for frame, hint in frames]

            result = measure(recognise_frames, args.repeat)
            print(json.dumps({"workload": name, "frames": len(frames), "frame_sha256": corpus, **result}), flush=True)

    if args.ocr_model:
        ocr = ol.maa_ocr(args.ocr_model)
        for folder in args.scan:
            plan = read_plan(run_record(folder))
            if not plan:
                parser.error(f"扫描记录没有可读帧：{folder.name}")
            corpus = digest([(number, tab, offset, sha256((folder / f"frame-{number:03d}.png").read_bytes()).hexdigest())
                             for number, tab, offset in plan])
            result = None

            def replay_scan():
                nonlocal result
                result = replay(folder, index=index, ocr=ocr, use_cache=False)
                return result

            timing = measure(replay_scan, args.repeat)
            print(json.dumps({"workload": "scanner-replay", "scan": folder.name, "frames": len(plan),
                              "frame_sha256": corpus, "summary": summary(result), **timing}, ensure_ascii=False),
                  flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
