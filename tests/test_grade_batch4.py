"""Batch 4 (2026-10-08, offline): Grade Fes page flow additions.

- Chosen Fes unit (2026-11-29, replaces the evaluation-number binding): option Grade编队 = 当前编队 / ユニット1–20;
  the flow is tested in tests/test_grade_unit_choice.py.
- フェスリハーサル difficulty dialog: a recognition-only guard; the formal Grade difficulty guard never holds on it and
  rehearsal uses separate consuming difficulty nodes after the 2026-10-11 live sample.
"""
import json
import shutil
import unittest
from pathlib import Path

from agent.core import grade_task as gt
from tools import run_tasks as launcher
from tests.test_daily_b5_tasks import (DIFF, DIFF_MONEY2X, DIFF_PULSE, FESMAIN, FESMENU, GRADE_ACTIONS, GRADE_CHAIN,
                                       HOME, MODE, NOW, P, REHEARSAL, TENSION, UNIT, frames_present)
from tests.test_task_launcher import HAVE_MAA, TABLE, pipeline_nodes, private_ready

ROOT = Path(__file__).resolve().parent.parent
PRIVATE = ROOT / "dev_assets/private"
REHEARSAL_FRAMES = [P + f"manual-capture-kept-20261002/shop-grade/{i:03d}.png" for i in (56, 58, 59, 60, 61, 62, 63)]
GRADE_DIFF_MANUAL = P + "manual-capture-kept-20261002/shop-grade/066.png"


class UnitChoiceRuleTests(unittest.TestCase):
    def test_config_accepts_current_unit_or_one_to_twenty(self):
        self.assertEqual(gt.GradeConfig.from_params({}).unit, 0)
        self.assertEqual(gt.GradeConfig.from_params({"unit": 10}).unit, 10)
        self.assertEqual(gt.GradeConfig.from_params({"unit": 11}).unit, 11)
        self.assertEqual(gt.GradeConfig.from_params({"unit": 20}).unit, 20)
        self.assertEqual(gt.GradeConfig.from_params({"unit_score": "21801"}).unit, 0)  # removed 2026-11-29, still loads
        for bad in (21, -1, "3", None, True):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                gt.GradeConfig.from_params({"unit": bad})

    def test_unit_edit_reading(self):
        self.assertEqual(gt.parse_unit_edit("G10/20"), 10)  # an icon glyph precedes the number
        self.assertEqual(gt.parse_unit_edit("9/20"), 9)
        self.assertEqual(gt.parse_unit_edit(" 11 /20"), 11)
        for unreadable in (None, "Group", "21/20", "9/10", "111/20"):
            self.assertIsNone(gt.parse_unit_edit(unreadable))
        notice = gt.ONE_RIGHT + gt.NO_RETURN
        # The unit page checks themselves are unchanged (TensionDecided / ライブ開始 re-checks never touch the unit).
        self.assertEqual(gt.unit_reasons(gt.GradeConfig(unit=3), "参加ユニット(Normal)", notice, (20, 20), None), [])

    def test_pipeline_option_and_python_defaults_agree(self):
        nodes = pipeline_nodes()
        self.assertEqual(nodes["SC.Grade.Config.Unit"]["attach"], {"unit": 0})
        self.assertIn("SC.Grade.Config.Unit", nodes["SC.Grade.Entry"]["custom_action_param"]["config_nodes"])
        tasks = json.loads((ROOT / "assets/tasks/grade_fes.json").read_text(encoding="utf-8"))
        option = tasks["option"]["Grade编队"]
        self.assertEqual(option["type"], "select")
        self.assertEqual(option["default_case"], "当前编队")
        self.assertEqual([c["name"] for c in option["cases"]], ["当前编队"] + [f"ユニット{n}" for n in range(1, 21)])
        for number, case in enumerate(option["cases"]):
            self.assertEqual(case["pipeline_override"], {"SC.Grade.Config.Unit": {"attach": {"unit": number}}})
        self.assertIn("Grade编队", tasks["task"][0]["option"])
        self.assertNotIn("Grade参加ユニット", tasks["option"])
        self.assertNotIn("Grade参加ユニット", tasks["task"][0]["option"])

    def test_rehearsal_guard_is_recognition_only(self):
        nodes = pipeline_nodes()
        guard = nodes["SC.Grade.Rehearsal.Difficulty.Guard"]
        self.assertNotIn("action", guard)
        self.assertFalse(any("SC.Grade.Rehearsal.Difficulty.Guard" in json.dumps(node.get("next", []))
                             for node in nodes.values()))
        self.assertNotIn("SC.Grade.Anchor.Rehearsal.Title", nodes["SC.Grade.Difficulty.Guard"]["all_of"])


def batch4_frames_present():
    return frames_present() and all((ROOT / f).is_file() for f in REHEARSAL_FRAMES + [GRADE_DIFF_MANUAL])


@unittest.skipUnless(HAVE_MAA and batch4_frames_present(), "需要 MaaFramework v5.12.3、私有模板包、OCR 模型与 Grade 实机帧")
class GradeBatch4ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not private_ready():
            raise unittest.SkipTest("私有回放数据不完整")

    def setUp(self):
        self.root = PRIVATE / "run_logs" / ("_unittest_grade_b4_" + self.id().rsplit(".", 1)[-1])
        shutil.rmtree(self.root, ignore_errors=True)
        self.addCleanup(shutil.rmtree, self.root, True)

    def run_grade(self, frames, option=None, spend=("grade-tension-confirm",)):
        config = {"preset": None, "tasks": [{"name": "GradeFes", "option": option or {}}]}
        if spend:
            config["allow_spend"] = list(spend)
        options = {"grade": {"log_root": self.root, "now": lambda: NOW, "sample_root": self.root / "samples"}}
        summary = launcher.run(config, offline_steps=[(ROOT / f, "click") for f in frames], simulate_input=True,
                               policy={"live_input_enabled": False}, summary_path=False, save_diagnostics=False,
                               task_options=options)
        task, = summary["tasks"]
        report, = [r for r in task["reports"] if r["kind"] == "grade"]
        return task, report

    def unit_decision(self, report):
        return [d for d in report["decisions"] if d.get("stage") == "Unit"][0]

    def test_current_unit_run_never_opens_the_unit_page(self):
        task, report = self.run_grade(GRADE_CHAIN + [TENSION, HOME])
        self.assertEqual(task["simulated_actions"], GRADE_ACTIONS)
        unit = self.unit_decision(report)
        self.assertEqual((unit["unit"], unit["reasons"]), (None, []))
        self.assertFalse(any(a.startswith("grade-unit-edit") for a in task["simulated_actions"]))

    def test_rehearsal_and_grade_difficulty_guards_never_overlap(self):
        from maa.custom_action import CustomAction
        from agent.core.task_actions import ReportSink
        from tools.replay_screenshots import read_png

        grade_frames = [DIFF, DIFF_MONEY2X, DIFF_PULSE, GRADE_DIFF_MANUAL]
        others = [HOME, FESMENU, FESMAIN, MODE, UNIT, TENSION]
        frames = REHEARSAL_FRAMES + grade_frames + others
        want = {"SC.Grade.Rehearsal.Difficulty.Guard": set(REHEARSAL_FRAMES),
                "SC.Grade.Difficulty.Guard": {DIFF, DIFF_MONEY2X, DIFF_PULSE}}
        images = [read_png(ROOT / f) for f in frames]
        found = {}

        class Probe(CustomAction):
            def run(self, context, argv):
                for frame, image in zip(frames, images):
                    for guard in want:
                        detail = context.run_recognition(guard, image)
                        if detail is not None and detail.hit:
                            found.setdefault(guard, set()).add(frame)
                return True

        scenario = launcher.ReplayScenario(images[:1], ["click"], allow_input=False)
        tasker = launcher.build_tasker(launcher.create_replay_controller(scenario), ReportSink(), save_diagnostics=False)
        resource = tasker._sc_keepalive[0]
        self.assertTrue(resource.register_custom_action("SC.Test.Probe", Probe()))
        tasker.post_task("SC.Test.Probe.Entry", {"SC.Test.Probe.Entry": {
            "recognition": "DirectHit", "action": "Custom", "custom_action": "SC.Test.Probe"}}).wait()
        self.assertEqual(found.get("SC.Grade.Rehearsal.Difficulty.Guard", set()), want["SC.Grade.Rehearsal.Difficulty.Guard"])
        # The manual 066 Grade dialog is at a prompt-bubble phase outside the bright-bubble color guard; what matters
        # here is that no rehearsal frame is ever taken for the Grade difficulty dialog.
        self.assertFalse(found.get("SC.Grade.Difficulty.Guard", set()) & set(REHEARSAL_FRAMES))
        self.assertTrue(want["SC.Grade.Difficulty.Guard"] <= found.get("SC.Grade.Difficulty.Guard", set()))

    def test_rehearsal_uses_consuming_nodes_separate_from_formal_difficulty(self):
        nodes = pipeline_nodes()
        for difficulty in gt.FORMAL_DIFFICULTIES:
            formal = nodes["SC.Grade.Difficulty." + difficulty]
            rehearsal = nodes["SC.Grade.Rehearsal." + difficulty]
            self.assertIn("SC.Grade.Difficulty.Guard", formal["all_of"])
            self.assertNotIn("SC.Grade.Rehearsal.Difficulty.Guard", formal["all_of"])
            self.assertIn("SC.Grade.Rehearsal.Difficulty.Guard", rehearsal["all_of"])
            self.assertEqual(rehearsal["next"], ["SC.Grade.Live.Loop"])
            self.assertEqual(rehearsal["on_error"], ["SC.Grade.SpendError"])


if __name__ == "__main__":
    unittest.main()
