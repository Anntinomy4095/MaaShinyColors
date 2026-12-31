"""2026-12-02: Very Hard (4-button rehearsal page, Hard fallback elsewhere) and まとめて消費 (五倍消耗) as an option.

Offline replay of the four private frames in dev_assets/private/grade-unit-20261129/ (1280x720): layout detection, label
and prompt readings, the checkbox state, the Pipeline page guards, the one-tap toggle plan and the spend decision."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from agent.core import fes_allocation as fa
from agent.core import grade_task as gt
from agent.core import task_common as tc
from agent.core.grade_custom import GradeRuntime
from tests.maa_probe import NodeProbe, maa_ready, ocr_items, rgb

ROOT = Path(__file__).resolve().parents[1]
DIR = "dev_assets/private/grade-unit-20261129/"
REH_OFF, REH_ON = DIR + "rehearsal-4btn-unticked.png", DIR + "rehearsal-4btn-bulk5.png"
GRADE_OFF, GRADE_ON = DIR + "grade-3btn-unticked.png", DIR + "grade-3btn-bulk5.png"
REH_THREE_ON = "dev_assets/private/issue2dec18/frame.png"
FRAMES = (REH_OFF, REH_ON, GRADE_OFF, GRADE_ON)


class FrameVision:
    """Vision stand-in: text of a fixed box from the real OCR of a frame (rows whose centre lies in the box)."""

    def __init__(self, frame):
        self.items = ocr_items(frame)

    def text(self, image, box, threshold=0.8):
        x, y, w, h = box
        rows = [i for i in self.items if x <= i["box"][0] + i["box"][2] / 2 <= x + w and y <= i["box"][1] + i["box"][3] / 2 <= y + h
                and i["score"] >= 0.5]
        text = "".join(i["text"] for i in sorted(rows, key=lambda i: i["box"][0]))
        return tc.normalize_text(text) or None


def bgr(frame):
    return rgb(frame)[:, :, ::-1].copy()


def config(**params):
    return gt.GradeConfig.from_params(params)


class ConfigTests(unittest.TestCase):
    def test_bulk_is_an_on_off_option_costing_five(self):
        self.assertEqual((config().bulk, config().cost, config().bulk_count), (False, 1, 1))
        on = config(bulk=True)
        self.assertEqual((on.bulk, on.cost, on.bulk_count), (True, 5, 5))
        with self.assertRaises(ValueError):
            config(bulk="yes")

    def test_old_bulk_count_values_map_to_off_except_five(self):
        for count in (1, 2, 3, 4):
            self.assertFalse(config(bulk_count=count).bulk, count)
        self.assertTrue(config(bulk_count=5).bulk)
        with self.assertRaises(ValueError):
            config(bulk_count=6)

    def test_very_hard_only_stays_in_rehearsal(self):
        self.assertEqual(config(difficulty="Very Hard", mode="rehearsal").difficulty, "Very Hard")
        self.assertEqual(config(difficulty="Very Hard").difficulty, "Hard")      # formal Grade: no such button
        self.assertEqual(gt.rehearsal_difficulty("Very Hard", 4), "Very Hard")
        self.assertEqual(gt.rehearsal_difficulty("Very Hard", 3), "Hard")        # fallback, not an error
        self.assertEqual(gt.rehearsal_difficulty("Normal", 4), "Normal")

    def test_spend_actions_cover_both_rehearsal_layouts(self):
        vh = config(difficulty="Very Hard", mode="rehearsal")
        self.assertEqual(vh.spend_actions, {"grade-rehearsal-hard", "grade-rehearsal4-very-hard"})
        self.assertEqual(config(difficulty="Easy", mode="rehearsal").spend_actions, {"grade-rehearsal-easy", "grade-rehearsal4-easy"})
        self.assertEqual(config().spend_actions, {gt.SPEND_ACTION})

    def test_three_button_hard_excludes_background_text(self):
        # Issue #2: fixed-box OCR also read "TTO" at x=805..818 (score 0.963).
        x, y, w, h = gt.REHEARSAL_BUTTON_BOXES["Hard"]
        self.assertGreaterEqual(x, 818)
        self.assertTrue(x <= 843 and x + w >= 1035 and y <= 254 and y + h >= 343)
        self.assertIsNone(gt.parse_rehearsal_button("TTOHard"))

    def test_parsers(self):
        self.assertEqual(gt.parse_rehearsal_button(" Very Hard "), "Very Hard")
        self.assertEqual(gt.parse_rehearsal_button("VeryHard"), "Very Hard")
        self.assertIsNone(gt.parse_rehearsal_button("Very"))
        self.assertEqual(gt.prompt_cost("フェス参加権を5消費します"), 5)
        self.assertEqual(gt.prompt_cost("フェス参加権を 1 消費します"), 1)
        self.assertIsNone(gt.prompt_cost("フェス参加権を7消費します"))

    def test_difficulty_reasons_follow_the_bulk_setting(self):
        off, on = config(mode="rehearsal"), config(mode="rehearsal", bulk=True)
        title = gt.REHEARSAL_DIFFICULTY_TITLE + "化中!"      # the OCR row continues into the event banner
        args = ("Normal", title, gt.ONE_RIGHT, (6, 20), (6, 20))
        self.assertEqual(gt.difficulty_reasons(off, *args, button_label="Normal", layout=4, checkbox="off"), [])
        self.assertEqual(gt.difficulty_reasons(on, "Normal", title, gt.FIVE_RIGHTS, (6, 20), (6, 20), button_label="Normal",
                                               layout=4, checkbox="on"), [])
        self.assertEqual(gt.difficulty_reasons(on, *args, button_label="Normal", layout=4, checkbox="off"),
                         ["prompt_not_five_rights", "bulk_box_mismatch"])
        self.assertEqual(gt.difficulty_reasons(off, "Normal", title, gt.FIVE_RIGHTS, (6, 20), (6, 20), button_label="Normal",
                                               layout=4, checkbox="on"), ["prompt_not_one_right", "bulk_box_mismatch"])
        self.assertEqual(gt.difficulty_reasons(off, "Normal", title, gt.ONE_RIGHT, (6, 20), (6, 20), button_label="Normal",
                                               layout=4, checkbox=None), ["bulk_box_mismatch"])

    def test_costs_scale_the_right_thresholds(self):
        state = gt.LogState()
        self.assertEqual(gt.rights_reasons(config(bulk=True), state, (4, 20)), ["rights_below_reserve"])
        self.assertEqual(gt.rights_reasons(config(bulk=True), state, (5, 20)), [])
        self.assertEqual(gt.rights_reasons(config(bulk=True, rights_reserve=3), state, (7, 20)), ["rights_below_reserve"])
        self.assertEqual(gt.cost_text(config(bulk=True)), gt.FIVE_RIGHTS)

    def test_planner_counts_five_rights_per_play(self):
        policy = {"fes_tickets": {"enabled": False, "max_per_run": 0}}

        def plan(runs, rights, reserve=0, mode="grade"):
            grade = config(runs_per_day=runs, bulk=True, rights_reserve=reserve, mode=mode, live_play=True)
            return fa.plan(fa.Allocation.from_configs(None, grade, order=("GradeFes",)), (rights, 20), policy)

        self.assertEqual((plan(4, 20).status, plan(4, 20).total), ("ok", 20))
        self.assertIn("over_allocated", plan(5, 20).warnings)
        self.assertIn("over_allocated", plan(3, 14).warnings)
        self.assertIn("over_allocated", plan(3, 20, reserve=6).warnings)
        self.assertEqual(plan(3, 20, reserve=5).status, "ok")
        self.assertEqual(plan(2, 10, mode="rehearsal").total, 10)
        self.assertEqual(plan(2, 10, mode="rehearsal").rehearsal, 2)


@unittest.skipUnless(maa_ready(*FRAMES), "需要本地 2026-12-02 难度页画面")
class FrameReplayTests(unittest.TestCase):
    def test_layout_labels_prompt_and_checkbox_of_the_four_frames(self):
        expected = {REH_OFF: (4, "off", gt.ONE_RIGHT), REH_ON: (4, "on", gt.FIVE_RIGHTS),
                    GRADE_OFF: (3, "off", gt.ONE_RIGHT), GRADE_ON: (3, "on", gt.FIVE_RIGHTS)}
        for frame, (layout, box, prompt) in expected.items():
            with self.subTest(frame=frame):
                vision, image = FrameVision(frame), bgr(frame)
                self.assertEqual(gt.rehearsal_layout(vision.text(image, gt.REHEARSAL_BUTTON_BOXES_4["Very Hard"])), layout)
                self.assertEqual(gt.checkbox_state(image), box)
                self.assertEqual(vision.text(image, gt.TEXT_BOXES["difficulty_prompt"]), prompt)
                self.assertEqual(gt.prompt_cost(vision.text(image, gt.TEXT_BOXES["difficulty_prompt"])), 5 if box == "on" else 1)
        vision = FrameVision(REH_OFF)
        for name, box in gt.REHEARSAL_BUTTON_BOXES_4.items():
            self.assertEqual(gt.parse_rehearsal_button(vision.text(None, box)), name, name)
        title = FrameVision(REH_ON).text(None, gt.TEXT_BOXES["difficulty_title"])
        self.assertTrue(title.startswith(gt.REHEARSAL_DIFFICULTY_TITLE), title)
        self.assertTrue(FrameVision(GRADE_ON).text(None, gt.TEXT_BOXES["difficulty_title"]).startswith(gt.DIFFICULTY_TITLE))

    def test_page_guards_hold_with_either_box_state_and_either_prompt(self):
        probe = NodeProbe()
        for frame in (REH_OFF, REH_ON):
            self.assertTrue(probe.hits(frame, "SC.Grade.Rehearsal.Difficulty.Guard"), frame)
            self.assertFalse(probe.hits(frame, "SC.Grade.Difficulty.Guard"), frame)
            self.assertTrue(probe.hits(frame, "SC.Grade.Difficulty.AnyGuard"), frame)
        for frame in (GRADE_OFF, GRADE_ON):
            self.assertTrue(probe.hits(frame, "SC.Grade.Difficulty.Guard"), frame)
            self.assertFalse(probe.hits(frame, "SC.Grade.Rehearsal.Difficulty.Guard"), frame)
            self.assertTrue(probe.hits(frame, "SC.Grade.Difficulty.AnyGuard"), frame)

    def runtime(self, frame, **params):
        directory = tempfile.TemporaryDirectory(dir=ROOT / "dev_assets/private")
        self.addCleanup(directory.cleanup)
        runtime = GradeRuntime(log_root=directory.name)
        runtime.run = gt.GradeRun(config(**params), runtime.log)
        runtime.run.phase = "mode_tapped"
        vision = FrameVision(frame)
        runtime.vision = lambda context: vision
        return runtime

    def spend_runtime(self, frame, rights, **params):
        runtime = self.runtime(frame, **params)
        runtime.run.rights = rights
        runtime.rights = lambda *args: (f"{rights[0]}/{rights[1]}", rights)
        runtime.authority = Mock(can_spend=Mock(return_value=True), authorize=Mock(return_value=None))
        return runtime

    @unittest.skipUnless(maa_ready(REH_THREE_ON), "需要 issue #2 三档彩排失败帧")
    def test_three_button_bulk_hard_with_background_text(self):
        # Full-frame detection misses the extra fragment. Run OCR on the actual crops.
        def text(image, box, threshold=0.8):
            rows = ocr_items(REH_THREE_ON, box)
            return tc.normalize_text("".join(r["text"] for r in rows if r["score"] >= threshold))

        image = bgr(REH_THREE_ON)
        self.assertTrue(NodeProbe().hits(REH_THREE_ON, "SC.Grade.Rehearsal.Difficulty.Guard"))
        runtime = self.spend_runtime(REH_THREE_ON, (20, 20), mode="rehearsal", difficulty="Hard", bulk=True)
        runtime.vision = lambda context: Mock(other_texts=None, text=text)
        self.assertTrue(runtime.check_rehearsal(None, image, {"difficulty": "Hard", "layout": 3}))
        runtime.authority.authorize.assert_called_once_with("grade-rehearsal-hard", image, "SC.Grade.Check.RehearsalHard")
        self.assertEqual(runtime.run.intent["cost"], 5)

    def test_very_hard_is_tapped_on_the_four_button_page_and_only_there(self):
        image = bgr(REH_OFF)
        runtime = self.spend_runtime(REH_OFF, (4, 20), mode="rehearsal", difficulty="Very Hard")
        # the 3-button nodes (Hard fallback) and the other 4-button nodes do not match this page
        for node in ({"difficulty": "Hard", "layout": 3}, {"difficulty": "Hard", "layout": 4}, {"difficulty": "Easy", "layout": 4}):
            self.assertFalse(runtime.check_rehearsal(None, image, node), node)
        runtime.authority.authorize.assert_not_called()
        self.assertTrue(runtime.check_rehearsal(None, image, {"difficulty": "Very Hard", "layout": 4}))
        runtime.authority.authorize.assert_called_once_with("grade-rehearsal4-very-hard", image, "SC.Grade.Check.Rehearsal4VeryHard")
        self.assertEqual(runtime.run.intent["rights_before"], [4, 20])
        self.assertEqual((runtime.run.intent["layout"], runtime.run.intent["cost"], runtime.run.intent["bulk"]), (4, 1, False))

    def test_other_difficulties_use_their_own_four_button_node(self):
        image = bgr(REH_OFF)
        for diff in ("Easy", "Normal", "Hard"):
            runtime = self.spend_runtime(REH_OFF, (4, 20), mode="rehearsal", difficulty=diff)
            self.assertTrue(runtime.check_rehearsal(None, image, {"difficulty": diff, "layout": 4}), diff)
            runtime.authority.authorize.assert_called_once_with(
                "grade-rehearsal4-" + diff.lower(), image, "SC.Grade.Check.Rehearsal4" + diff)

    def test_very_hard_falls_back_to_hard_on_a_three_button_page(self):
        # the formal 3-button frame has no Very Hard label: simulate the rehearsal title/labels of the 3-button layout
        runtime = self.spend_runtime(GRADE_OFF, (10, 20), mode="rehearsal", difficulty="Very Hard")
        texts = {"title": gt.REHEARSAL_DIFFICULTY_TITLE, "prompt": gt.ONE_RIGHT}
        boxes3 = gt.REHEARSAL_BUTTON_BOXES

        def text(image, box, threshold=0.8):
            return {tuple(gt.TEXT_BOXES["difficulty_title"]): texts["title"], tuple(gt.TEXT_BOXES["difficulty_prompt"]): texts["prompt"],
                    tuple(boxes3["Hard"]): "Hard"}.get(tuple(box))

        runtime.vision = lambda context: Mock(other_texts=None, text=text)
        image = bgr(GRADE_OFF)    # box state off
        self.assertFalse(runtime.check_rehearsal(None, image, {"difficulty": "Hard", "layout": 4}))
        self.assertTrue(runtime.check_rehearsal(None, image, {"difficulty": "Hard", "layout": 3}))
        runtime.authority.authorize.assert_called_once_with("grade-rehearsal-hard", image, "SC.Grade.Check.RehearsalHard")
        self.assertIn({"fallback": "very_hard_to_hard"}, runtime.run.decisions)

    def test_bulk_on_requires_the_ticked_box_and_the_five_prompt(self):
        runtime = self.spend_runtime(REH_ON, (5, 20), mode="rehearsal", difficulty="Normal", bulk=True)
        image = bgr(REH_ON)
        self.assertTrue(runtime.check_rehearsal(None, image, {"difficulty": "Normal", "layout": 4}))
        self.assertEqual((runtime.run.intent["cost"], runtime.run.intent["bulk"]), (5, True))
        # a ticked page with the box setting off, or the unticked page with it on, never spends
        for frame, rights, bulk in ((REH_ON, (5, 20), False), (REH_OFF, (4, 20), True)):
            rt = self.spend_runtime(frame, rights, mode="rehearsal", difficulty="Normal", bulk=bulk)
            rt.run.unreadable = gt.MAX_UNREADABLE_FRAMES
            self.assertFalse(rt.check_rehearsal(None, bgr(frame), {"difficulty": "Normal", "layout": 4}))
            rt.authority.authorize.assert_not_called()
            self.assertEqual(rt.run.outcome, "difficulty_mismatch")
            self.assertIn("bulk_box_mismatch", rt.run.decisions[-1]["reasons"])

    def test_formal_difficulty_checks_box_state_and_prompt_too(self):
        for frame, rights, bulk, ok in ((GRADE_OFF, (10, 20), False, True), (GRADE_ON, (10, 20), True, True),
                                        (GRADE_ON, (10, 20), False, False), (GRADE_OFF, (10, 20), True, False)):
            with self.subTest(frame=frame, bulk=bulk):
                runtime = self.spend_runtime(frame, rights, bulk=bulk, difficulty="Hard")
                runtime.run.unreadable = gt.MAX_UNREADABLE_FRAMES
                runtime.run.live_play = True
                result = runtime.plan(None, bgr(frame), {"step": "difficulty", "difficulty": "Hard"})
                self.assertEqual(result, ok)
                if ok:
                    self.assertEqual(runtime.run.phase, "difficulty_tapped")
                else:
                    self.assertEqual(runtime.run.outcome, "difficulty_mismatch")

    def test_toggle_is_tapped_once_and_only_when_the_state_differs(self):
        cases = ((GRADE_OFF, False, False), (GRADE_OFF, True, True), (GRADE_ON, True, False), (GRADE_ON, False, True),
                 (REH_OFF, True, True), (REH_ON, False, True), (REH_ON, True, False))
        for frame, bulk, tap in cases:
            with self.subTest(frame=frame, bulk=bulk):
                rights = (10, 20)
                runtime = self.spend_runtime(frame, rights, bulk=bulk, mode="rehearsal" if "reh" in frame else "grade")
                runtime.bulk_toggle_enabled = lambda: True
                self.assertEqual(runtime.plan(None, bgr(frame), {"step": "bulk"}), tap)
                self.assertEqual(runtime.run.bulk_taps, 1 if tap else 0)
                if tap:   # no second tap while the box still reads the old state; it fails after the settle frames
                    for _ in range(gt.BULK_TOGGLE_SETTLE_FRAMES):
                        self.assertFalse(runtime.plan(None, bgr(frame), {"step": "bulk"}))
                        self.assertFalse(runtime.run.finished)
                    self.assertFalse(runtime.plan(None, bgr(frame), {"step": "bulk"}))
                    self.assertEqual(runtime.run.outcome, "bulk_toggle_failed")

    def test_toggle_waits_for_enablement_and_five_rights(self):
        runtime = self.spend_runtime(GRADE_OFF, (10, 20), bulk=True)
        runtime.bulk_toggle_enabled = lambda: False
        self.assertFalse(runtime.plan(None, bgr(GRADE_OFF), {"step": "bulk"}))   # a disabled toggle action never taps
        self.assertEqual(runtime.run.outcome, "bulk_toggle_not_enabled")
        self.assertEqual(runtime.run.bulk_taps, 0)
        short = self.spend_runtime(GRADE_OFF, (4, 20), bulk=True)
        short.bulk_toggle_enabled = lambda: True
        self.assertFalse(short.plan(None, bgr(GRADE_OFF), {"step": "bulk"}))     # fewer than 5 rights: never ticked
        self.assertEqual(short.run.outcome, "skipped_rights")
        self.assertEqual(short.run.bulk_taps, 0)

    def test_unreadable_box_is_retried_then_stops(self):
        runtime = self.spend_runtime(GRADE_OFF, (10, 20), bulk=True)
        runtime.bulk_toggle_enabled = lambda: True
        blank = bgr(GRADE_OFF) * 0
        for _ in range(gt.MAX_UNREADABLE_FRAMES):
            self.assertFalse(runtime.plan(None, blank, {"step": "bulk"}))
            self.assertFalse(runtime.run.finished)
        self.assertFalse(runtime.plan(None, blank, {"step": "bulk"}))
        self.assertEqual(runtime.run.outcome, "difficulty_mismatch")


class PipelineWiringTests(unittest.TestCase):
    def test_new_nodes_actions_and_enabled_state(self):
        nodes = json.loads((ROOT / "assets/resource/base/pipeline/grade.json").read_text(encoding="utf-8"))
        actions = {a["id"]: a for a in json.loads((ROOT / "assets/input/pipeline_actions.json").read_text(encoding="utf-8"))["actions"]}
        self.assertEqual(nodes["SC.Grade.Config.Bulk"]["attach"], {"bulk": False})
        # no other config node may attach ``bulk`` (a later node once overrode the option with a fixed False)
        entry = nodes["SC.Grade.Entry"]["custom_action_param"]["config_nodes"]
        self.assertEqual([n for n in entry if "bulk" in nodes[n].get("attach", {})], ["SC.Grade.Config.Bulk"])
        loop = nodes["SC.Grade.Main"]["next"]
        for name in ("Bulk.Toggle", "Rehearsal4.Easy", "Rehearsal4.Normal", "Rehearsal4.Hard", "Rehearsal4.VeryHard"):
            self.assertIn("[JumpBack]SC.Grade." + name, loop)
            self.assertIs(nodes["SC.Grade." + name]["enabled"], False)
            self.assertIn("SC.Grade.Abort" if name == "Bulk.Toggle" else "SC.Grade.SpendError", nodes["SC.Grade." + name]["on_error"])
        self.assertLess(loop.index("[JumpBack]SC.Grade.Bulk.Toggle"), loop.index("[JumpBack]SC.Grade.Rehearsal.Easy"))
        self.assertLess(loop.index("[JumpBack]SC.Grade.Bulk.Toggle"), loop.index("[JumpBack]SC.Grade.Difficulty.Easy"))
        for diff in ("easy", "normal", "hard", "very-hard"):
            action = actions["grade-rehearsal4-" + diff]
            # live 2026-12-02 (work/live/20261202-grade-bulk): bulk toggle + rehearsal4-hard, rights 13 -> 8; enabled
            self.assertEqual((action["consuming"], action["enabled"]), (True, True))
            node = "SC.Grade.Rehearsal4." + "".join(w.capitalize() for w in diff.split("-"))
            self.assertEqual(action["nodes"], [node])
            self.assertEqual(nodes[node]["target"][:2], [action["rect"][0], action["rect"][1]])
            self.assertEqual(nodes[node]["all_of"][1], gt.REHEARSAL_APPROVERS_4[diff.replace("-", " ").title()])
        toggle = actions["grade-bulk-toggle"]
        self.assertEqual((toggle["consuming"], toggle["enabled"], toggle["nodes"]), (False, True, ["SC.Grade.Bulk.Toggle"]))
        # the guards no longer require the unticked template or the single-digit prompt
        for guard in ("SC.Grade.Difficulty.Guard", "SC.Grade.Rehearsal.Difficulty.Guard"):
            text = json.dumps(nodes[guard])
            self.assertNotIn("CheckboxOff", text)
            self.assertNotIn("PromptDigit", text)
            self.assertNotIn("BulkLabel", text)
        # the three-button actions that were enabled before stay enabled
        for action_id in ("grade-rehearsal-easy", "grade-rehearsal-normal", "grade-rehearsal-hard"):
            self.assertTrue(actions[action_id]["enabled"])


if __name__ == "__main__":
    unittest.main()
