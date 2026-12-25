#!/usr/bin/env python3
"""Offline replay of the 283 Stage executor's decide path on recorded frames (no controller, no input).

Every frame goes through ``Stage283Executor.decide`` (worker readers + ``read_targets`` + ``stage283_auto.plan``) with
the real Maa OCR; for each decided tap the replay checks that the chosen slot lies inside the planner's target, then
evaluates the slot's native guard (``SC.Stage283.Guard.*`` from the shipped Pipeline) on the SAME frame with Maa and
approves the tap through ``pick`` like the Pipeline would. Recorded frames do not react to taps, so the planner memory
is replayed open-loop (pending / paused / idle cleared every frame, as tests/test_stage283_auto.py does).

Frames: a folder of ``t<seconds>.jpg`` (12-18 audit) or a capture folder with ``index.jsonl`` (``elapsed_s``).
Output: one JSON line per frame (``--out``) and a summary on stdout. Private data stays under dev_assets/private or
the caller's scratch folder; nothing is written into the repository.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def frames(folder: Path, lo: float, hi: float):
    index = folder / "index.jsonl"
    if index.is_file():
        for line in index.read_text(encoding="utf-8").splitlines():
            entry = json.loads(line)
            name, t = entry.get("file"), entry.get("elapsed_s")
            if name and isinstance(t, (int, float)) and lo <= t <= hi and (folder / name).is_file():
                yield float(t), folder / name
        return
    for path in sorted(folder.glob("t*.jpg"), key=lambda p: float(p.stem[1:])):
        t = float(path.stem[1:])
        if lo <= t <= hi:
            yield t, path


class Maa:
    """Shipped resource bundles + OCR model on a screenshot-only controller (input refused)."""

    def __init__(self):
        from maa.controller import CustomController
        from maa.define import LoggingLevelEnum
        from maa.resource import Resource
        from maa.tasker import Tasker

        from agent.core.resource_bundles import bundle_paths, ocr_model_dir

        class ScreenshotOnly(CustomController):
            attempts = 0

            def connect(self): return True
            def request_uuid(self): return "SC.Offline.Stage283Replay"
            def screencap(self): return None

            def deny(self, *args):
                self.attempts += 1
                return False
            start_app = stop_app = click = swipe = touch_down = touch_move = touch_up = deny
            click_key = input_text = key_down = key_up = scroll = relative_move = deny

            def shell(self, *args):
                self.attempts += 1
                return None

        Tasker.set_stdout_level(LoggingLevelEnum.Off)
        self.controller = ScreenshotOnly()
        assert self.controller.post_connection().wait().succeeded
        self.resource = Resource()
        for bundle in bundle_paths():
            assert self.resource.post_bundle(bundle).wait().succeeded, bundle
        model = ocr_model_dir()
        if model is not None:
            assert self.resource.post_ocr_model(model).wait().succeeded
        self.tasker = Tasker()
        assert self.tasker.bind(self.resource, self.controller) and self.tasker.inited
        self.tasker.set_save_draw(False)

    def line(self, crop_rgb):
        import numpy as np
        from maa.pipeline import JOCR, JRecognitionType

        bgr = np.ascontiguousarray(crop_rgb[:, :, ::-1])
        h, w = bgr.shape[:2]
        if h < 2 or w < 2:
            return []
        param = JOCR(expected=["^.*$"], roi=[0, 0, w, h], threshold=0.0, only_rec=True)
        detail = self.tasker.post_recognition(JRecognitionType.OCR, param, bgr).wait().get()
        if not detail or len(detail.nodes) != 1 or detail.nodes[0].recognition is None:
            return []
        return [(r.text, float(r.score)) for r in detail.nodes[0].recognition.all_results]

    def node_hits(self, node: str, bgr) -> bool:
        from maa.pipeline import JAnd, JRecognitionType

        detail = self.tasker.post_recognition(JRecognitionType.And, JAnd(all_of=[node]), bgr).wait().get()
        return bool(detail and detail.nodes and detail.nodes[0].recognition is not None
                    and detail.nodes[0].recognition.hit)


class ReplayAuthority:
    """Approves the one-shot spend and reports every approved tap as sent (no controller exists)."""

    def __init__(self):
        self.grants, self.n = [], 0

    def authorize(self, action, image, approver):
        self.grants.append(action)
        return None

    def click_mark(self):
        self.n += 1
        return self.n

    def clicks_since(self, mark):
        return "sent"


def main(argv=None) -> int:
    import numpy as np
    from PIL import Image

    from agent.core import stage283_exec as ex
    from agent.core.stage283_session import SessionStore

    parser = argparse.ArgumentParser(description="283 Stage 执行器离线回放（不发送输入）")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--from", dest="lo", type=float, default=0.0)
    parser.add_argument("--to", dest="hi", type=float, default=1e9)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--option", default="{}", help="Stage283Auto 选项 JSON")
    args = parser.parse_args(argv)

    maa = Maa()
    worker = ex.load_watcher_module()
    read = worker.CachedReader(maa.line)
    clock = {"t": 0.0}
    seq = {"n": 0}
    store = Path(tempfile.mkdtemp(prefix="s283-exec-")) / "session.json"
    authority = ReplayAuthority()
    executor = ex.Stage283Executor(None, authority, input_enabled=True, allow_start_spend=True,
                                   clock=lambda: clock["t"], capture_seq=lambda: seq["n"], store_path=store, read=read)
    executor.begin({"options": json.loads(args.option)})
    out = open(args.out, "w", encoding="utf-8") if args.out else None
    timings, acts, guard_fail, pauses, mismatch = [], {}, [], {}, []
    for t, path in frames(args.folder, args.lo, args.hi):
        rgb = np.asarray(Image.open(path).convert("RGB"))
        bgr = np.ascontiguousarray(rgb[:, :, ::-1])
        clock["t"], seq["n"] = t, seq["n"] + 1
        started = time.perf_counter()
        rnd = executor.decide(bgr, None)
        seconds = time.perf_counter() - started
        timings.append(seconds)
        rec = {"t": t, "file": path.name, "kind": rnd.kind, "action": rnd.decision.get("action"),
               "reason": rnd.decision.get("reason"), "seconds": round(seconds, 3), **rnd.state}
        if rnd.kind == "act":
            slot, box = rnd.slot, rnd.decision["targets"][0]
            rec.update(slot=slot.name, rect=list(slot.rect), target=box)
            if not ex.inside(slot.rect, box) or slot.action != rnd.decision["action"]:
                mismatch.append((t, slot.name, box))
            guard = maa.node_hits(ex.GUARD_PREFIX + slot.guard, bgr)
            rec["guard"] = guard
            acts[slot.action] = acts.get(slot.action, 0) + 1
            if guard:
                sent = executor.pick(None, bgr, slot.id)
                rec["sent"] = list(sent) if sent else None
                executor.settle_act()
                if sent:   # as if verified: dialogs that depend on the previous step (使用確認 after 決定) stay reachable
                    executor.memory["last_done"] = {"action": slot.action, "t": t}
            else:
                guard_fail.append((t, slot.name))
        elif rnd.kind == "pause":
            pauses[rnd.decision["reason"]] = pauses.get(rnd.decision["reason"], 0) + 1
        # open loop: the recorded frames never answer our taps
        executor.memory.update(pending=None, paused=None, idle_since=None)
        if not executor.active:
            executor.active, executor.finished, executor.reason = True, None, None
        executor.nav = None
        if out:
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
    timings.sort()
    summary = {"frames": len(timings), "acts": acts, "guard_failed": guard_fail[:40], "guard_failed_n": len(guard_fail),
               "slot_mismatch": mismatch, "pauses": pauses, "input_attempts": maa.controller.attempts,
               "decide_s": {"median": round(statistics.median(timings), 3) if timings else None,
                            "p95": round(timings[int(len(timings) * 0.95)], 3) if timings else None,
                            "max": round(timings[-1], 3) if timings else None}}
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0 if not mismatch else 1


if __name__ == "__main__":
    raise SystemExit(main())
