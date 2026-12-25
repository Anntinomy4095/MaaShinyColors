"""Replay Match's latest-stage scan with the real recognizer and a controller that refuses all input."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]


def scan(context, frames, vision, coasting):
    from agent.core import match_custom, match_latest, match_task
    from tests.test_match_play import FakeLog

    runtime = match_custom.MatchRuntime(vision=vision)
    config = match_task.MatchConfig(stage="latest", count=1, count_mode="fixed", sample_only=False)
    run = runtime.run = match_task.MatchRun(config, FakeLog())
    run.phase, run.rights = "planning", (19, 20)
    run.planner = match_latest.SkipListLatestPlanner(config)
    actions = []
    for i, image in enumerate(frames):
        if i:
            # A wheel can show the previous page before the next settles. One backdrop pixel outside
            # the dialog changes so a cache of full screenshots cannot simulate a cheaper list read.
            first = (frames[i - 1] if coasting else image).copy()
            first[0, 0, 0] ^= 1
            for transition in ([first, image] if coasting else [first]):
                if runtime.decision(context, transition).kind != "wait" or not runtime.advance(context, {}):
                    raise RuntimeError("列表未停稳时产生了操作")
        decision = runtime.decision(context, image)
        actions.append(decision.kind)
        if not runtime.advance(context, {}):
            raise RuntimeError(f"第 {i + 1} 页识别失败，原因为 {decision.outcome}")
    result = (actions, len(run.planner.scan.stages), run.planner.target, decision.slot)
    if result != (["scroll_down"] * 3 + ["plus"], 15, (5, 15), 5):
        raise RuntimeError(f"选关结果与样本不符 {result}")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description="离线测量 Match 列表识别和选关，禁止发送输入")
    parser.add_argument("--repo", type=Path, default=ROOT, help="待测版本的工作树，需已配置 Maa 模型与模板")
    parser.add_argument("--fixtures", type=Path, default=ROOT, help="含 dev_assets/private 的截图工作树")
    parser.add_argument("--repeat", type=int, default=5, help="每种情形预热一次后的计时轮数")
    args = parser.parse_args(argv)
    if args.repeat < 1:
        parser.error("计时轮数至少为 1")
    sys.path.insert(0, str(args.repo.resolve()))
    from maa.custom_recognition import CustomRecognition
    from maa.define import LoggingLevelEnum
    from maa.tasker import Tasker
    from agent.core.task_custom import Vision
    from tests.maa_probe import NodeProbe
    from tests.test_match_observed import NATIVE_PAGES
    from tools.replay_screenshots import read_png

    paths = [args.fixtures.resolve() / name for name in NATIVE_PAGES]
    for path in paths:
        if not path.is_file():
            parser.error(f"缺少本机截图 {path.name}，请用 --fixtures 指定截图工作树")
    frames = [read_png(path) for path in paths]
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    counts = Counter()
    output = {}
    errors = []

    class CountingVision(Vision):
        def _rec_loose(self, *args, **kwargs):
            counts["variants"] += 1
            return super()._rec_loose(*args, **kwargs)

        def hit(self, *args, **kwargs):
            counts["guards"] += 1
            return super().hit(*args, **kwargs)

    class Benchmark(CustomRecognition):
        def analyze(self, context, argv):
            try:
                for i in range(args.repeat + 1):
                    for mode in ("settled", "coasting"):
                        counts.clear()
                        started = perf_counter()
                        result = scan(context, frames, CountingVision, mode == "coasting")
                        elapsed = perf_counter() - started
                        if i:
                            entry = output.setdefault(mode, {"result": result, "seconds": [], "calls": []})
                            entry["seconds"].append(round(elapsed, 4))
                            entry["calls"].append(dict(counts))
            except Exception as exc:
                errors.append(exc)
            return CustomRecognition.AnalyzeResult(box=(0, 0, 1, 1), detail="read_only")

    node = "SC.Test.MatchScanBench"
    probe = NodeProbe()
    if not probe.resource().register_custom_recognition(node, Benchmark()):
        raise RuntimeError("离线识别器注册失败")
    probe.run(paths[0], {"SC.Test.Start": {"next": [node]},
                         node: {"recognition": "Custom", "custom_recognition": node}})
    if errors:
        raise errors[0]
    if len(output) != 2 or any(len(row["seconds"]) != args.repeat for row in output.values()):
        raise RuntimeError("离线回放未完成")
    for row in output.values():
        row["median_seconds"] = median(row["seconds"])
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
