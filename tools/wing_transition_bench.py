#!/usr/bin/env python3
"""Measure Wing's post-action or read-only wait cadence with an in-memory Maa controller."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
ACTION = "SC.Wing.Click.Hub.hub_schedule"
FIXTURE_ACTION = "SC.Bench.Click"
CONFIRMED = "SC.Bench.Confirmed"


def settings(repo, wait_screen=None):
    pipelines = repo / "assets/resource/base"
    defaults = json.loads((pipelines / "default_pipeline.json").read_text(encoding="utf-8"))["Default"]
    name = "SC.Wing.On." + wait_screen if wait_screen else ACTION
    node = json.loads((pipelines / "pipeline/wing.json").read_text(encoding="utf-8"))[name]
    if wait_screen and node["action"] != "DoNothing":
        raise ValueError(f"只接受只读等待节点：{name}")
    fields = ("pre_delay", "post_delay") if wait_screen else ("rate_limit", "post_delay")
    return {field: node.get(field, defaults[field]) for field in fields}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, default=ROOT)
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--wait-screen", help="测指定的只读等待画面，例如 Loading")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat 必须大于 0")

    import numpy as np
    from maa.controller import CustomController
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker

    before = np.zeros((720, 1280, 3), np.uint8)
    after = np.full_like(before, 255)

    class Screen(CustomController):
        def __init__(self):
            super().__init__()
            self.delay = None
            self.started = None
            self.clicks = 0
            self.polls = 0

        def connect(self):
            return True

        def request_uuid(self):
            return "SC.Bench.Transition"

        def click(self, x, y):
            self.clicks += 1
            self.started = perf_counter()
            return True

        def touch_down(self, contact, x, y, pressure):
            return True

        def touch_up(self, contact):
            return self.click(0, 0)

        def screencap(self):
            if self.started is None:
                if args.wait_screen:
                    self.started = perf_counter()
                return before
            self.polls += 1
            return after if self.delay is not None and perf_counter() - self.started >= self.delay else before

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    configs = {name: settings(repo, args.wait_screen) for name, repo in (("baseline", args.baseline), ("candidate", args.candidate))}
    for name, config in configs.items():
        print(json.dumps({"variant": name, **config}), flush=True)
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "pipeline"
        path.mkdir()
        spec = {
            FIXTURE_ACTION: {"recognition": "DirectHit", "action": "Click", "target": [40, 40, 1, 1],
                             "next": [CONFIRMED], "pre_delay": 0, "timeout": 1700, **configs["baseline"]},
            CONFIRMED: {"recognition": "ColorMatch", "roi": [0, 0, 10, 10], "method": 4,
                        "lower": [250, 250, 250], "upper": [255, 255, 255], "count": 10,
                        "action": "DoNothing", "pre_delay": 0, "post_delay": 0},
        }
        if args.wait_screen:
            spec[FIXTURE_ACTION].update(action="DoNothing", next=[CONFIRMED, FIXTURE_ACTION])
        (path / "bench.json").write_text(json.dumps(spec), encoding="utf-8")
        resource = Resource()
        screen = Screen()
        tasker = Tasker()
        if not (resource.post_bundle(Path(tmp)).wait().succeeded and screen.set_screenshot_use_raw_size(True)
                and screen.post_connection().wait().succeeded and tasker.bind(resource, screen)):
            raise RuntimeError("离线 Maa 回放初始化失败")
        delays = (120, 350, 550, 850) if args.wait_screen else (120, 350, 550, 850, None)
        for delay in delays:
            observed = {name: [] for name in configs}
            for i in range(args.repeat):
                for name in (list(configs) if i % 2 == 0 else reversed(configs)):
                    screen.started, screen.clicks, screen.polls = None, 0, 0
                    screen.delay = delay / 1000 if delay is not None else None
                    job = tasker.post_task(FIXTURE_ACTION, {FIXTURE_ACTION: configs[name]}).wait()
                    if screen.clicks != (0 if args.wait_screen else 1) or job.succeeded != (delay is not None):
                        raise RuntimeError(f"模拟动作的确认或停止结果异常：{delay} / {name}")
                    observed[name].append((round((perf_counter() - screen.started) * 1000), screen.polls))
            print(json.dumps({"change_ms": delay, "samples_ms_and_polls": observed,
                              "median_ms": {k: median(t for t, _ in values) for k, values in observed.items()}}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
