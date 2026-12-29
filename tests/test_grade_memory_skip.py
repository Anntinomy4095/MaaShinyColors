"""2026-12-03 Grade/rehearsal live with a 思い出アピール, sampled by the host (read-only, the user played):
``dev_assets/private/captures-20261203-064719Z`` (94 frames, ``index.jsonl`` with elapsed times and the user's clicks).

Frame classes (elapsed s): TURN 3..10 turn screens 001-105 (judge/target, APPEAL bar, Appeal Start / skill / Link /
rival 「Memory Appeal」 cut-ins all keep the TURN label and pause); TURN 6 memory: target stage 036, Good/Bad film 039
(film tap 42.5 s), arrow screen 040, panels leaving 041, **memory cut-in 042 (full-screen card art) and 043 (blur)**,
stage performance 044-048 (TURN + pause, no スキル履歴), TURN 7 at 052 (13.3 s after the film tap, no user tap);
TURN 10 last timing 104.0 s -> performance 098-105 -> Now Loading 106 -> LIVE REPORT (rehearsal) 107-110 -> OK ->
Loading 113 -> Fes main 116-134 -> (user's back) home with ミッション達成 135/137 -> event page / ミッション達成累積報酬 142.

The tests are offline (replay controller refuses every click) and skip without the private frames / Maa runtime.
"""
import datetime as dt
import json
import shutil
import unittest
from pathlib import Path

from agent.core import fes_live_policy as pol
from agent.core import grade_task as gt
from agent.core import task_common as tc
from tests.private_frames import needs_frames

ROOT = Path(__file__).resolve().parent.parent
PRIVATE = ROOT / "dev_assets/private"
CAPTURE = PRIVATE / "captures-20261203-064719Z"
ISSUE2_WHITE = PRIVATE / "work/issues/20261203-issue2/x/failures/20261203T042740755786Z.png"
MEMORY_1022 = PRIVATE / "grade-live-memory-20261022-frames"
FILM_1022 = PRIVATE / "grade-live-film-20261022"
NOW = dt.datetime(2026, 12, 3, 6, 47, tzinfo=dt.timezone.utc)


def have_maa():
    try:
        from tests.maa_probe import maa_ready
        return maa_ready()
    except Exception:
        return False


def capture(n):
    return CAPTURE / f"frame-{n:06d}.png"


def elapsed():
    """frame number -> elapsed seconds of the capture."""
    out = {}
    for line in (CAPTURE / "index.jsonl").read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        if item.get("file"):
            out[int(item["file"][6:12])] = float(item["elapsed_s"])
    return out


class _Harness:
    """Runs the real ``GradeRuntime`` (Agent live steps + real Maa recognition) on recorded frames: per frame one
    ``SC.Grade.Live.Loop`` round — the watch step first, then the loop's click nodes in order until the first hit."""
    _probe = None

    def __init__(self, root, mode="rehearsal"):
        from maa.custom_recognition import CustomRecognition

        from agent.core import grade_custom
        from tests.maa_probe import NodeProbe
        from tests.test_task_launcher import pipeline_nodes

        self.time = [0.0]
        rt = grade_custom.GradeRuntime(log_root=root, now=lambda: NOW, sample_root=root / "samples",
                                       clock=lambda: self.time[0])
        rt.run = gt.GradeRun(gt.GradeConfig(live_play=True, mode=mode), rt.log)
        rt.run.phase, rt.run.intent = "awaiting_result", {
            "difficulty": "Hard", "rights_before": None, "stage": gt.TAKEOVER_STAGE, "resumed": True,
            "takeover": True, "rights_observed": None}
        rt._start_watch(rt.run, "grade-after-takeover", 0)
        rt.run.saver = tc.FrameSaver("x", root / "samples", lambda: NOW, 0)
        self.rt, self.hits = rt, []
        nodes = pipeline_nodes()
        self.loop = [n.replace("[JumpBack]", "") for n in nodes["SC.Grade.Live.Loop"]["next"]
                     if n.startswith("[JumpBack]")]
        harness = self

        class Live(CustomRecognition):
            def analyze(self, context, argv):
                param = argv.custom_recognition_param
                param = json.loads(param) if isinstance(param, str) else (param or {})
                hit = harness.rt.live(context, argv.image, param)
                return CustomRecognition.AnalyzeResult(box=(0, 0, 1, 1), detail="") if hit else None

        class Round(CustomRecognition):
            def analyze(self, context, argv):
                if harness.rt.watch(context, argv.image, {}):
                    harness.hits.append("finished")
                else:
                    for name in harness.loop:
                        detail = context.run_recognition(name, argv.image)
                        if detail is not None and detail.hit:
                            harness.hits.append(name)
                            break
                    else:
                        harness.hits.append(None)
                return CustomRecognition.AnalyzeResult(box=(0, 0, 1, 1), detail="")

        if _Harness._probe is None:
            _Harness._probe = NodeProbe()
        self.probe = _Harness._probe
        resource = self.probe.resource()
        resource.register_custom_recognition("SC.Grade.Live", Live())
        resource.register_custom_recognition("SC.Test.GradeRound", Round())
        enable = {name: {"enabled": True} for name in self.loop}
        self.override = {"SC.Test.Start": {"recognition": "DirectHit", "next": ["SC.Test.Round"]},
                         "SC.Test.Round": {"recognition": "Custom", "custom_recognition": "SC.Test.GradeRound"},
                         **enable}

    def play(self, frames):
        """``frames``: [(path, time)]; returns the node that hit per frame (None, a click node, or "finished")."""
        out = []
        for path, t in frames:
            self.time[0] = t
            self.hits.clear()
            self.probe.run(path, self.override)
            out.append(self.hits[-1] if self.hits else None)
            if out[-1] == "finished":
                break
        return out

    def events(self):
        return [e for e in self.rt.log.events()]


@unittest.skipUnless(CAPTURE.is_dir() and (CAPTURE / "index.jsonl").is_file() and have_maa(),
                     "需要 2026-12-03 回忆アピール采样帧与 Maa 运行时")
class MemorySkipReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = elapsed()

    def setUp(self):
        self.root = PRIVATE / "run_logs" / ("_unittest_memskip_" + self.id().rsplit(".", 1)[-1])
        shutil.rmtree(self.root, ignore_errors=True)
        self.addCleanup(shutil.rmtree, self.root, True)

    def cutin_frames(self, paths):
        """Agent cut-in guard (``SC.Grade.Live.CutIn.Guard``) on each frame, stage-independent part."""
        harness = _Harness(self.root)
        live = harness.rt._live()
        result = {}
        from maa.custom_recognition import CustomRecognition

        class Probe(CustomRecognition):
            def analyze(self, context, argv):
                harness.rt.context_for_live = context
                result[current] = harness.rt.is_cutin(live, argv.image)
                return CustomRecognition.AnalyzeResult(box=(0, 0, 1, 1), detail="")

        harness.probe.resource().register_custom_recognition("SC.Test.CutInProbe", Probe())
        override = {"SC.Test.Start": {"recognition": "DirectHit", "next": ["SC.Test.Probe"]},
                    "SC.Test.Probe": {"recognition": "Custom", "custom_recognition": "SC.Test.CutInProbe"}}
        for current in paths:
            harness.probe.run(current, override)
        return result

    @needs_frames("captures-20261203-064719Z/frame-000005.png")
    def test_cutin_guard_matches_only_the_memory_cutin_on_every_live_frame(self):
        live_frames = sorted(n for n in self.t if n <= 113)               # ライブ開始 .. LIVE REPORT OK / Loading
        result = self.cutin_frames([capture(n) for n in live_frames])
        self.assertEqual(sorted(int(p.name[6:12]) for p, hit in result.items() if hit), [42, 43])
        # Earlier samples: the 10-22 TURN 6/6 memory live (arrow screen, Appeal Start, report, NEW RECORD) and the
        # film video (Ready, scrolling strip, 「miss」 dissolve) never match; the issue #2 white frame does. The live-end
        # black silhouette (088) and white flash (091) also have no HUD: a memory appeal on the last turn may get its
        # skip taps there (neutral point, blank on the LIVE REPORT that follows).
        extra = [p for p in sorted(MEMORY_1022.glob("frame-*.png")) if p.name < "frame-098.png"]  # 098: Fes main
        extra += sorted(FILM_1022.glob("frame-*.png"))
        if ISSUE2_WHITE.is_file():
            extra.append(ISSUE2_WHITE)
        result = self.cutin_frames(extra)
        hits = sorted(f"{p.parent.name}/{p.name}" for p, hit in result.items() if hit)
        expected = [f"{MEMORY_1022.name}/frame-088.png", f"{MEMORY_1022.name}/frame-091.png"]
        if ISSUE2_WHITE.is_file():
            expected.append(f"failures/{ISSUE2_WHITE.name}")
        self.assertEqual(hits, sorted(expected))

    @needs_frames("captures-20261203-064719Z/frame-000039.png")
    def test_film_cutin_skip_then_next_turn(self):
        """TURN 6/10: memory -> judge Da already tapped; the film is tapped once, the cut-in gets one skip tap per fresh
        frame (042, 043), the performance (TURN + pause) ends the skipping, TURN 7 is played straight from the film."""
        harness = _Harness(self.root)
        live = harness.rt._live()
        live.seen, live.turn, live.judge_target, live.max_turns = True, 6, "Da", 10
        live.plan = pol.Decision("memory", None, "Da", {"memory": "replay"}, ("memory:replay",))
        live.turns.append({"turn": 6, "kind": "memory", "slot": None, "plan": "Da", "target": "Da"})
        harness.time[0] = 39.6                                             # the user's judge tap
        harness.rt._commit(live, "judge_tapped")
        t = self.t
        frames = [(capture(39), t[39]), (capture(39), t[39] + 0.6), (capture(39), t[39] + 1.2)]
        frames += [(capture(n), t[n] + d) for n in (40, 41, 42, 43, 44, 45, 46, 47, 48) for d in (0.0, 0.5)]
        frames += [(capture(52), t[52]), (capture(52), t[52] + 0.5)]
        hits = harness.play(frames)
        clicks = [h for h in hits if h not in (None, "finished")]
        self.assertEqual(clicks[:3], ["SC.Grade.Live.MemoryFilm", "SC.Grade.Live.MemorySkip", "SC.Grade.Live.MemorySkip"])
        # 042 first screenshot; 043 arrives 0.98 s later (< 1 s spacing): its second screenshot. Nothing on the arrow
        # screen 040 (shown < 2 s, no memory_go tap), nothing once the stage performance (TURN + pause) shows at 044.
        skips = [frames[i][0].name for i, h in enumerate(hits) if h == "SC.Grade.Live.MemorySkip"]
        self.assertEqual(skips, ["frame-000042.png", "frame-000043.png"])
        self.assertEqual(hits[frames.index((capture(43), t[43] + 0.5))], "SC.Grade.Live.MemorySkip")
        self.assertNotIn("finished", hits)
        self.assertTrue(live.skip_done)
        self.assertEqual(live.skip_taps, 2)
        self.assertEqual((live.turn, live.stage), (7, "card_tapped"))     # TURN 7 decided on the stable 052 frames
        self.assertTrue(clicks[-1].startswith(("SC.Grade.Live.Card", "SC.Grade.Live.Memory")), clicks[-1])
        events = harness.events()
        self.assertEqual([e["event"] for e in events][:3], ["live_memory_film", "live_memory_skip", "live_memory_skip"])
        self.assertEqual([e["tap"] for e in events if e["event"] == "live_memory_skip"], [1, 2])
        self.assertIsNone(harness.rt.run.outcome)

    def _after_report_loading(self):
        """TURN 10/10 timing tapped: performance, Loading, LIVE REPORT (rehearsal) -> one OK, Loading, Fes main."""
        harness = _Harness(self.root)
        live = harness.rt._live()
        live.seen, live.turn, live.max_turns = True, 10, 10
        live.plan = pol.Decision("card", 3, "Vo", {}, ("replay",))
        live.turns.append({"turn": 10, "kind": "card", "slot": 3, "plan": "Vo", "target": "Vo"})
        harness.time[0] = 104.04                                           # the user's timing tap
        live.active_since = 100.0
        harness.rt._commit(live, "timing_tapped")
        t = self.t
        frames = [(capture(n), t[n] + d) for n in (98, 99, 100, 101, 102, 103, 104, 105, 106, 107, 108, 109)
                  for d in (0.0, 0.5)]
        # 所持マニー counts up until 109 (18,187,032 -> 18,187,762): stable 3 s from 117.3 s, OK at ~120.5 s (user: 120.0 s)
        frames += [(capture(110), t[110] + d) for d in (0.0, 1.0, 2.0, 2.5)]
        hits = harness.play(frames)
        self.assertEqual([h for h in hits if h not in (None, "SC.Grade.Live.AfterReport")], ["SC.Grade.Live.Report.Ok"], hits)
        self.assertIsNone(harness.rt.run.outcome)
        report = [e for e in harness.events() if e["event"] == "live_report"]
        self.assertEqual(len(report), 1)
        self.assertEqual((report[0]["score"], report[0]["money"]), (73066, 730))
        # The OK took effect: Loading 113, then Fes main 116-134 with the bottom-right 「Now Loading」 icon still over
        # ユニット編成 / 参加 (18 s). The shared Busy loading anchor recognises it: the Loop waits (no click), the run is not finished and the loading time does not eat the after-report bound.
        base = harness.time[0]
        more = harness.play([(capture(n), t[n] - t[110] + base) for n in (113, 116, 117, 119, 121, 122, 124, 133, 134)])
        self.assertEqual(set(more), {"SC.Grade.Live.AfterReport"}, more)   # Loop node; its next is SC.Loading.Wait
        for n in (116, 119, 124, 134):
            self.assertTrue(harness.probe.hits(capture(n), "SC.Loading.Present"), n)
            self.assertTrue(harness.probe.hits(capture(n), "SC.Common.Anchor.Loading.Busy"), n)
        self.assertFalse(harness.probe.hits(MEMORY_1022 / "frame-098.png", "SC.Loading.Present"))   # Fes main, no icon
        self.assertIsNone(harness.rt.run.outcome)
        self.assertLess(harness.time[0] - live.report_tapped_at, gt.LIVE_AFTER_REPORT_SECONDS)
        self.assertEqual(live.skip_taps, 0)
        return harness, live

    @needs_frames("captures-20261203-064719Z/frame-000098.png")
    def test_turn_10_ends_on_its_own_and_the_rehearsal_report_is_closed_once(self):
        harness, live = self._after_report_loading()
        self.assertIsNone(harness.rt.run.outcome)

    @needs_frames("captures-20261203-064719Z/frame-000098.png")
    def test_now_loading_on_fes_main_is_waited_out_without_a_fixed_delay(self):
        """Loading icon on Fes main: the run keeps waiting past the old 60 s/20 s bounds (up to LOADING_CAP_SECONDS) and
        gives up only after the cap; there is no minimum delay."""
        harness, live = self._after_report_loading()
        run = harness.rt.run
        start = harness.time[0]
        far = [(capture(134), start + d) for d in (30, 60, 85)]  # > LIVE_AFTER_REPORT_SECONDS / STATIC_SECONDS of loading
        hits = harness.play(far)
        self.assertNotIn("finished", hits)
        self.assertIsNone(run.outcome)
        over = harness.play([(capture(134), start + gt.LOADING_CAP_SECONDS + 5)])
        self.assertEqual(over, ["finished"])
        self.assertEqual(run.outcome, "played_reported")
        self.assertTrue(any(e.get("reason") == "loading_timeout" for e in harness.events()))

    @needs_frames("captures-20261203-064719Z/frame-000098.png")
    def test_loading_gone_fes_main_continues_without_a_rights_drop(self):
        """Fes main without the icon (the rights counter still reads the old value): played, expected rights recorded."""
        harness, live = self._after_report_loading()
        run = harness.rt.run
        run.intent.update({"resumed": False, "takeover": False, "rights_before": [3, 7]})
        frame = MEMORY_1022 / "frame-098.png"                              # Fes main without the icon
        if not frame.is_file():
            self.skipTest("需要 10-22 Fes 主页帧")
        before = (3, 7)
        harness.time[0] += 30
        hits = harness.play([(capture(134), harness.time[0]), (frame, harness.time[0] + 1)])
        self.assertEqual(hits[-1], "finished")
        self.assertEqual(run.outcome, "played")
        expected = [before[0] - run.config.cost, before[1]]
        self.assertEqual(run.batch_results[-1]["rights_after"], expected)
        self.assertFalse(any(e.get("reason") == "fes_main_rights_not_decremented" for e in harness.events()))


if __name__ == "__main__":
    unittest.main()
