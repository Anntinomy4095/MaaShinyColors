"""Grade Fes unit choice (2026-11-29, replaces the evaluation-number binding).

参加ユニット -> 「フェスユニット編成」 -> verify the tab page -> select and verify 「N/20」 -> ← -> 参加ユニット.
当前编队 (unit 0) never opens the page. The new tap actions start disabled.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from agent.core import grade_task as gt
from agent.core import pipeline_actions as pa
from agent.core.grade_custom import GradeRuntime
from tests.test_task_launcher import HAVE_MAA, pipeline_nodes

ROOT = Path(__file__).resolve().parents[1]
FRAME_DIR = ROOT / "dev_assets/private/grade-unit-20261129"
UNIT10, UNIT9, FES_TOP = (FRAME_DIR / n for n in ("fes-unit-hensei-unit10.png", "fes-unit-hensei-unit9.png",
                                                       "fes-top-after-unit9.png"))
UNIT_PAGE = ROOT / "dev_assets/private/grade-run-07c-normal-frames/frame-024.png"
LIVE_DIR = ROOT / "dev_assets/private/wing_samples/2026-11-28"
PAGE_TWO = LIVE_DIR / "20261128T161856045520Z-r02c30-after.png"
UNIT20 = LIVE_DIR / "20261128T161911092414Z-r02c27-after.png"
RENAMED_UNIT11 = LIVE_DIR / "20261128T162009840368Z-r02c01-after.png"
PAGE_ACTIONS = {"SC.Grade.UnitEdit.PagePrev": "grade-unit-edit-page-prev",
                "SC.Grade.UnitEdit.PageNext": "grade-unit-edit-page-next"}
NEW_ACTIONS = ("grade-unit-edit-open", *PAGE_ACTIONS.values(), *(f"grade-unit-edit-tab-{n}" for n in range(1, 11)))


class PipelineContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.nodes = pipeline_nodes()
        cls.table = pa.default_table()

    def test_new_actions_start_disabled_and_bind_one_grade_node_each(self):
        for action_id in NEW_ACTIONS:
            action = self.table.get(action_id)
            self.assertEqual((action.family, action.consuming, action.enabled), ("grade-fes", False, False), action_id)
            self.assertEqual(len(action.nodes), 1, action_id)
        self.assertEqual(self.table.get("grade-unit-edit-open").nodes, ("SC.Grade.Unit.EditOpen",))
        for node, action_id in PAGE_ACTIONS.items():
            self.assertEqual(self.table.get(action_id).nodes, (node,))
        for n in range(1, 11):
            self.assertEqual(self.table.get(f"grade-unit-edit-tab-{n}").nodes, (f"SC.Grade.UnitEdit.Tab{n}",))

    def test_back_reuses_the_enabled_nav_back_action(self):
        back = self.table.get("nav-back")
        self.assertTrue(back.enabled)
        self.assertIn("SC.Grade.UnitEdit.Back", back.nodes)
        self.assertEqual(self.nodes["SC.Grade.UnitEdit.Back"]["target"], list(back.rect))

    def test_click_targets_lie_inside_their_action_rects(self):
        pairs = {"SC.Grade.Unit.EditOpen": "grade-unit-edit-open", **PAGE_ACTIONS,
                 **{f"SC.Grade.UnitEdit.Tab{n}": f"grade-unit-edit-tab-{n}" for n in range(1, 11)}}
        for node, action_id in pairs.items():
            target, rect = self.nodes[node]["target"], self.table.get(action_id).rect
            self.assertEqual(target, list(rect), node)
            self.assertFalse(self.nodes[node]["enabled"], node)
            self.assertEqual(self.nodes[node]["action"], "Click")
            self.assertIn("SC.Grade.Abort", self.nodes[node]["on_error"])

    def test_every_tap_node_needs_the_page_guard_and_its_own_check(self):
        guard = {"SC.Grade.Unit.EditOpen": "SC.Grade.Unit.Guard"}
        for node in [*guard, *PAGE_ACTIONS, *(f"SC.Grade.UnitEdit.Tab{n}" for n in range(1, 11)), "SC.Grade.UnitEdit.Back"]:
            first, second = self.nodes[node]["all_of"]
            self.assertEqual(first, guard.get(node, "SC.Grade.UnitEdit.Guard"))
            self.assertTrue(second.startswith("SC.Grade.Check.UnitEdit."), node)
            param = self.nodes[second]["custom_recognition_param"]
            self.assertEqual(param["stage"], "unit_edit")
        self.assertEqual(self.nodes["SC.Grade.Check.UnitEdit.Tab4"]["custom_recognition_param"],
                         {"stage": "unit_edit", "want": "tab", "n": 4})
        self.assertEqual(self.nodes["SC.Grade.UnitEdit.Guard"]["all_of"],
                         ["SC.Grade.Anchor.UnitEdit.Title", "SC.Common.Anchor.FesMain.Back", "SC.Common.Color.BackUndimmed"])

    def test_main_order_confirm_then_open_read_taps_then_wait_and_back(self):
        order = self.nodes["SC.Grade.Main"]["next"]
        names = ["[JumpBack]SC.Grade.Unit.Confirm", "[JumpBack]SC.Grade.Unit.EditOpen", "[JumpBack]SC.Grade.UnitEdit.Read",
                 *(f"[JumpBack]{node}" for node in PAGE_ACTIONS),
                 *(f"[JumpBack]SC.Grade.UnitEdit.Tab{n}" for n in range(1, 11)), "[JumpBack]SC.Grade.UnitEdit.Back",
                 "[JumpBack]SC.Grade.Unit.Wait", "[JumpBack]SC.Grade.Unit.Back"]
        indexes = [order.index(name) for name in names]
        self.assertEqual(indexes, sorted(indexes))
        self.assertNotIn("action", self.nodes["SC.Grade.UnitEdit.Read"])


class RuntimeFlowTests(unittest.TestCase):
    def runtime(self, unit, enabled=True):
        directory = tempfile.TemporaryDirectory(dir=ROOT / "dev_assets/private")
        self.addCleanup(directory.cleanup)
        runtime = GradeRuntime(log_root=directory.name)
        runtime.run = gt.GradeRun(gt.GradeConfig(unit=unit), runtime.log)
        runtime.run.phase, runtime.run.rights = "difficulty_tapped", (18, 20)
        runtime.authority = Mock(can_spend=Mock(return_value=True), authorize=Mock(return_value=None))
        runtime.rights = Mock(return_value=("18/20", (18, 20)))
        runtime.unit_edit_enabled = Mock(return_value=enabled)
        self.page = {"shown": "9/20", "first_tab": "ユニット1"}
        unit_texts = ["参加ユニット(Normal)", gt.NO_RETURN + gt.ONE_RIGHT]

        def text(image, box, *args):
            if list(box) == gt.UNIT_EDIT_BOXES["shown"]:
                return self.page["shown"]
            if list(box) == gt.UNIT_EDIT_BOXES["first_tab"]:
                return self.page["first_tab"]
            return unit_texts[0] if list(box) == gt.TEXT_BOXES["unit_title"] else unit_texts[1]

        runtime.vision = lambda context: Mock(text=text)
        return runtime

    def show(self, number):
        self.page["shown"] = f"G{number}/20"

    def edit(self, runtime, want, **params):
        return runtime.check_unit_edit(None, object(), {"stage": "unit_edit", "want": want, **params})

    def open_page(self, runtime):
        self.assertFalse(runtime.check_unit(None, object()))   # 参加ユニット: arms the 編成 tap, no テンション決定
        self.assertTrue(self.edit(runtime, "open"))
        self.assertEqual(runtime.run.unit_edit, "open_sent")

    def test_current_unit_grants_tension_without_touching_the_unit_page(self):
        runtime = self.runtime(0)
        self.assertTrue(runtime.check_unit(None, object()))
        self.assertEqual(runtime.run.phase, "tension_tapped")
        self.assertIsNone(runtime.run.unit_edit)
        self.assertFalse(self.edit(runtime, "open"))
        runtime.unit_edit_enabled.assert_not_called()

    def test_same_unit_is_confirmed_and_left_without_a_tab_tap(self):
        runtime = self.runtime(9)
        self.open_page(runtime)
        self.assertFalse(runtime.run.unit_open_ok)
        self.assertFalse(self.edit(runtime, "open"))           # one open tap only
        self.show(9)
        self.assertFalse(runtime.check_unit_edit(None, object(), {"stage": "unit_edit", "want": "read"}))
        self.assertFalse(self.edit(runtime, "tab", n=9))
        self.assertTrue(self.edit(runtime, "back"))
        self.assertEqual((runtime.run.unit_edit, runtime.run.unit_edit_taps["tab"]), ("back_sent", 0))
        runtime.authority.authorize.assert_not_called()
        # back on 参加ユニット: confirmed, and only now the テンション決定 grant
        self.assertTrue(runtime.check_unit(None, object()))
        self.assertEqual((runtime.run.unit_edit, runtime.run.phase), ("done", "tension_tapped"))
        runtime.authority.authorize.assert_called_once()

    def test_other_unit_taps_its_tab_once_then_confirms_and_returns(self):
        runtime = self.runtime(9)
        self.open_page(runtime)
        self.show(10)
        self.assertFalse(runtime.unit_edit_read(None, object()))
        self.assertEqual(runtime.run.unit_edit_next, ("tab", 9))
        self.assertFalse(self.edit(runtime, "tab", n=10))      # a different tab node is never taken
        self.assertTrue(self.edit(runtime, "tab", n=9))
        self.assertFalse(self.edit(runtime, "tab", n=9))       # the decision is consumed
        self.show(9)
        self.assertFalse(runtime.unit_edit_read(None, object()))
        self.assertEqual(runtime.run.unit_edit_next, ("back",))
        self.assertTrue(self.edit(runtime, "back"))
        self.assertTrue(runtime.check_unit(None, object()))
        self.assertEqual(runtime.run.unit_edit_taps["tab"], 1)
        self.assertEqual(runtime.run.unit_shown_before, 10)
        self.assertEqual(runtime.run.phase, "tension_tapped")

    def test_mismatch_after_the_tap_stops_without_a_second_tap(self):
        runtime = self.runtime(9)
        self.open_page(runtime)
        self.show(10)
        runtime.unit_edit_read(None, object())
        self.assertTrue(self.edit(runtime, "tab", n=9))
        for _ in range(gt.UNIT_EDIT_SETTLE_FRAMES):
            self.assertTrue(runtime.unit_edit_read(None, object()))   # waits for the page, no tap decided
            self.assertIsNone(runtime.run.unit_edit_next)
        self.assertTrue(runtime.unit_edit_read(None, object()))
        self.assertEqual(runtime.run.outcome, "unit_choice_failed")
        self.assertIn("unit_edit_mismatch:shown_10_wanted_9", runtime.run.notes)
        self.assertEqual(runtime.run.unit_edit_taps["tab"], 1)
        runtime.authority.authorize.assert_not_called()

    def test_pages_forward_then_selects_unit_twenty_using_the_last_tab(self):
        runtime = self.runtime(20)
        self.open_page(runtime)
        self.assertFalse(runtime.unit_edit_read(None, object()))
        self.assertFalse(self.edit(runtime, "tab", n=10))
        self.assertFalse(self.edit(runtime, "page", direction="prev"))
        self.assertTrue(self.edit(runtime, "page", direction="next"))
        self.assertTrue(runtime.unit_edit_read(None, object()))
        self.assertFalse(self.edit(runtime, "tab", n=10))
        self.page["first_tab"] = "ユニット11"   # flipping need not change the selected unit
        self.assertFalse(runtime.unit_edit_read(None, object()))
        self.assertTrue(self.edit(runtime, "tab", n=10))
        self.show(20)
        self.assertFalse(runtime.unit_edit_read(None, object()))
        self.assertTrue(self.edit(runtime, "back"))
        runtime.authority.authorize.assert_not_called()
        self.assertTrue(runtime.check_unit(None, object()))

    def test_pages_back_even_if_the_selected_unit_is_on_page_one(self):
        runtime = self.runtime(2)
        self.open_page(runtime)
        self.page["first_tab"] = "ユニット11"
        self.assertFalse(runtime.unit_edit_read(None, object()))
        self.assertTrue(self.edit(runtime, "page", direction="prev"))
        self.page["first_tab"] = "ユニット1"
        self.assertFalse(runtime.unit_edit_read(None, object()))
        self.assertTrue(self.edit(runtime, "tab", n=2))

    def test_page_that_does_not_change_stops_after_one_tap(self):
        runtime = self.runtime(11)
        self.open_page(runtime)
        self.assertFalse(runtime.unit_edit_read(None, object()))
        self.assertTrue(self.edit(runtime, "page", direction="next"))
        for _ in range(gt.UNIT_EDIT_SETTLE_FRAMES + 1):
            self.assertTrue(runtime.unit_edit_read(None, object()))
            self.assertFalse(self.edit(runtime, "tab", n=1))
            self.assertFalse(self.edit(runtime, "page", direction="next"))
        self.assertEqual(runtime.run.outcome, "unit_choice_failed")
        self.assertIn("unit_edit_page_no_effect", runtime.run.notes)
        runtime.authority.authorize.assert_not_called()

    def test_unreadable_page_does_not_guess_from_the_selected_unit(self):
        runtime = self.runtime(11)
        self.open_page(runtime)
        self.page["first_tab"] = "ユニット"
        for _ in range(gt.UNIT_EDIT_SETTLE_FRAMES + 1):
            self.assertTrue(runtime.unit_edit_read(None, object()))
            self.assertIsNone(runtime.run.unit_edit_next)
        self.assertIn("unit_edit_page_unreadable", runtime.run.notes)

    def test_unreadable_page_waits_a_bounded_time_then_stops(self):
        runtime = self.runtime(9)
        self.open_page(runtime)
        self.page = {"shown": "Group"}
        for _ in range(gt.MAX_UNREADABLE_FRAMES):
            self.assertTrue(runtime.unit_edit_read(None, object()))
            self.assertFalse(runtime.run.finished)
        self.assertTrue(runtime.unit_edit_read(None, object()))
        self.assertEqual(runtime.run.outcome, "unit_choice_failed")
        self.assertIn("unit_edit_unreadable", runtime.run.notes)
        self.assertFalse(self.edit(runtime, "back"))

    def test_edit_page_that_this_run_did_not_open_stops(self):
        runtime = self.runtime(9)
        self.assertTrue(runtime.unit_edit_read(None, object()))
        self.assertEqual(runtime.run.outcome, "unit_choice_failed")
        runtime = self.runtime(0)   # current unit: never meant to be here, but also never decides taps
        self.assertFalse(runtime.unit_edit_read(None, object()))

    def test_back_that_does_nothing_stops(self):
        runtime = self.runtime(9)
        self.open_page(runtime)
        self.show(9)
        runtime.unit_edit_read(None, object())
        self.assertTrue(self.edit(runtime, "back"))
        for _ in range(gt.UNIT_EDIT_SETTLE_FRAMES):
            self.assertTrue(runtime.unit_edit_read(None, object()))
            self.assertFalse(runtime.run.finished)
        self.assertTrue(runtime.unit_edit_read(None, object()))
        self.assertEqual(runtime.run.outcome, "unit_choice_failed")
        self.assertFalse(self.edit(runtime, "back"))

    def test_open_without_effect_goes_back_through_the_existing_cancel_path(self):
        runtime = self.runtime(9)
        self.open_page(runtime)
        for _ in range(gt.UNIT_EDIT_SETTLE_FRAMES):
            self.assertFalse(runtime.check_unit(None, object()))
            self.assertFalse(runtime.extra_state("unit_cancel", None, None, {}))
        self.assertFalse(runtime.check_unit(None, object()))
        self.assertTrue(runtime.extra_state("unit_cancel", None, None, {}))
        self.assertEqual(runtime.run.outcome, "unit_choice_failed")
        runtime.authority.authorize.assert_not_called()

    def test_disabled_actions_stop_before_any_tap(self):
        runtime = self.runtime(9, enabled=False)
        self.assertFalse(runtime.check_unit(None, object()))
        self.assertFalse(self.edit(runtime, "open"))
        self.assertTrue(runtime.extra_state("unit_cancel", None, None, {}))
        self.assertEqual(runtime.run.outcome, "unit_choice_not_enabled")
        runtime.authority.authorize.assert_not_called()

    def test_real_table_has_the_actions_disabled_today(self):
        table = pa.default_table()
        self.assertEqual(set(GradeRuntime.UNIT_EDIT_ACTIONS), {"nav-back", *NEW_ACTIONS})
        self.assertTrue(table.get("nav-back").enabled)
        self.assertFalse(GradeRuntime.unit_edit_enabled(self.runtime(9)))


def frames_present():
    return all(f.is_file() for f in (UNIT10, UNIT9, FES_TOP, UNIT_PAGE))


@unittest.skipUnless(HAVE_MAA and frames_present(), "需要 MaaFramework、OCR 模型与 2026-11-29 的私有编队页帧")
class FrameReplayTests(unittest.TestCase):
    def test_reading_and_page_guard_on_the_live_frames(self):
        from maa.custom_action import CustomAction
        from agent.core import task_custom
        from agent.core.task_actions import ReportSink
        from tools import run_tasks as launcher
        from tools.replay_screenshots import read_png

        expected = {UNIT10: (10, True, False, 0), UNIT9: (9, True, False, 0),
                    FES_TOP: (None, False, False, None), UNIT_PAGE: (None, False, True, None)}
        # The live page flip leaves unit 10 selected until its replacement is actually tapped.
        observed_on_page_two = {PAGE_TWO: 10, UNIT20: 20, RENAMED_UNIT11: 11}
        expected.update({f: (unit, True, False, 1) for f, unit in observed_on_page_two.items() if f.is_file()})
        images = {f: read_png(f) for f in expected}
        seen = {}

        class Probe(CustomAction):
            def run(self, context, argv):
                vision = task_custom.Vision(context)
                for frame, image in images.items():
                    shown = vision.text(image, gt.UNIT_EDIT_BOXES["shown"])
                    edit_guard = vision.hit("SC.Grade.UnitEdit.Guard", image)
                    page = gt.parse_unit_page(vision.text(image, gt.UNIT_EDIT_BOXES["first_tab"])) if edit_guard else None
                    seen[frame] = (gt.parse_unit_edit(shown), edit_guard, vision.hit("SC.Grade.Unit.Guard", image), page)
                return True

        scenario = launcher.ReplayScenario(list(images.values())[:1], ["click"], allow_input=False)
        tasker = launcher.build_tasker(launcher.create_replay_controller(scenario), ReportSink(), save_diagnostics=False)
        resource = tasker._sc_keepalive[0]
        self.assertTrue(resource.register_custom_action("SC.Test.Probe", Probe()))
        tasker.post_task("SC.Test.Probe.Entry", {"SC.Test.Probe.Entry": {
            "recognition": "DirectHit", "action": "Custom", "custom_action": "SC.Test.Probe"}}).wait()
        self.assertEqual(seen, expected)


if __name__ == "__main__":
    unittest.main()
