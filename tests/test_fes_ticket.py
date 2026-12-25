"""Recovery tickets before Match / Grade (agent.core.fes_ticket): amounts, dialog checks, one press, verified result."""
from __future__ import annotations

import tempfile
import types
import unittest
from pathlib import Path

import numpy as np

from agent.core import fes_ticket as ft
from agent.core import grade_task as gt
from agent.core import match_task as mt
from agent.core import task_common as tc
from agent.core.resource_bundles import PRIVATE_NATIVE_BUNDLE
from tools import run_tasks as launcher

ROOT = Path(__file__).resolve().parents[1]
FRAMES = ROOT / "dev_assets" / "private" / "fes-ticket-20261224"
IMAGE = np.zeros((720, 1280, 3), np.uint8)


def match_config(**fields):
    return mt.MatchConfig.from_params({"use_recovery_tickets": True, "play": "off", "sample_only": False, **fields})


def grade_config(**fields):
    return gt.GradeConfig.from_params({"use_recovery_tickets": True, **fields})


class AmountTests(unittest.TestCase):
    def need(self, config, current, cap=1, task="match", left=None):
        return ft.tickets_needed(task, config, (current, 20), cap, left)

    def test_fixed_count_uses_only_the_shortfall_up_to_the_cap(self):
        config = match_config(count=9, count_mode="fixed")
        self.assertEqual([self.need(config, n, 3) for n in (10, 9, 8, 7, 5, 0)], [0, 0, 1, 2, 3, 3])
        self.assertEqual(self.need(match_config(count=9, count_mode="fixed", rights_reserve=1), 9, 3), 1)

    def test_use_all_takes_tickets_only_when_nothing_is_left(self):
        config = match_config(count_mode="all")
        self.assertEqual([self.need(config, n, 2) for n in (0, 1, 8)], [2, 0, 0])

    def test_match_never_uses_tickets_to_build_up_the_reserve(self):
        for mode in ("all", "fixed"):
            config = match_config(count=9, count_mode=mode, rights_reserve=3)
            self.assertEqual([self.need(config, n, 3) for n in (0, 2, 3)], [0, 0, 3], mode)

    def test_grade_takes_tickets_only_for_a_run_they_make_possible(self):
        config = grade_config()
        self.assertEqual(self.need(config, 0, 1, "grade", 1), 1)
        self.assertEqual(self.need(config, 1, 1, "grade", 1), 0)
        self.assertEqual(self.need(config, 0, 1, "grade", 0), 0)       # today's runs are done
        bulk = grade_config(bulk_count=5)
        self.assertEqual(self.need(bulk, 3, 1, "grade", 1), 0)         # 4 rights still cannot start a 5-right play
        self.assertEqual(self.need(bulk, 3, 3, "grade", 1), 2)


class FakeVision:
    def __init__(self, page):
        self.page = page

    def hit(self, node, image):
        return node == self.page.get("node")

    def text(self, image, box, threshold=0.8):
        return next((self.page.get(k) for boxes in (ft.BOXES, ft.CONFIRM_BOXES, ft.RESULT_BOXES) for k, b in boxes.items()
                     if b == tuple(box) and k in self.page), None)

    def number(self, image, crop, kind, pattern):
        return self.page.get("main_rights")


class Authority:
    def __init__(self, refusal=None, outcome="sent"):
        self.refusal, self.outcome, self.granted = refusal, outcome, []

    def can_spend(self, action):
        return action == ft.SPEND_ACTION

    def authorize(self, action, image, approver):
        self.granted.append((action, approver))
        return self.refusal

    def last_outcome(self, action):
        return self.outcome


class StepTests(unittest.TestCase):
    def setUp(self):
        (tc.PRIVATE / "tests").mkdir(parents=True, exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=tc.PRIVATE / "tests")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.reports = []

    def start(self, config=None, authority=None):
        config = config or match_config(count=9, count_mode="fixed")
        run = mt.MatchRun(config, None)
        owner = types.SimpleNamespace(run=run, report=lambda: self.reports.append(run.outcome))
        self.page, self.authority = {}, authority or Authority()
        self.seq = 0

        def seq():
            self.seq += 1
            return self.seq

        self.rt = ft.FesTicketRuntime(None, self.authority, match=owner, grade=None, log_root=self.root,
                                      sample_root=self.root, vision=lambda context: FakeVision(self.page),
                                      capture_seq=seq)
        started = self.rt.state(None, IMAGE, {"is": "start", "task": "match"})
        return run, started

    def show(self, **page):
        self.page.clear()
        self.page.update(page)

    def dialog(self, count, owned=1213, rights=8, name="フェスエントリーチケット", after=None):
        self.show(node="SC.FesTicket.Dialog.Guard", name=name, count=str(count), owned=f"{owned:,}",
                  after=f"{owned - count if after is None else after:,}", rights=f"{rights + count}/20+0")

    def confirm(self, before=8, tickets=1, owned=1213, name="フェスエントリーチケット", page="Confirm"):
        self.show(node=f"SC.FesTicket.{page}.Guard", name=name, owned=f"{owned:,}", after=f"{owned - tickets:,}",
                  before=str(before), then=f"{before + tickets}(+{tickets})")

    def review(self):
        self.to_dialog()
        self.dialog(1)
        self.assertTrue(self.rt.plan(None, IMAGE, {"step": "review"}))

    def to_dialog(self):
        self.show(node="SC.Nav.MatchMain.Guard", main_rights="8/20")
        self.assertTrue(self.rt.plan(None, IMAGE, {"step": "open_skip"}))
        self.assertTrue(self.rt.plan(None, IMAGE, {"step": "open_dialog"}))

    def plus(self):
        return self.rt.plan(None, IMAGE, {"step": "plus"})

    def use(self):
        return self.rt.check(None, IMAGE, {})

    def test_one_ticket_is_pressed_once_and_the_rights_prove_it(self):
        run, started = self.start()
        self.assertTrue(started)
        self.assertFalse(self.rt.state(None, IMAGE, {"is": "start", "task": "match"}))    # once per task run
        self.to_dialog()
        self.dialog(0)
        self.assertTrue(self.plus())
        self.assertFalse(self.rt.plan(None, IMAGE, {"step": "review"}))
        self.dialog(1)
        self.assertFalse(self.plus() or self.use())
        self.assertTrue(self.rt.plan(None, IMAGE, {"step": "review"}))
        self.confirm()
        self.assertEqual([self.use(), self.use(), self.use()], [False, True, False])      # two frames, one press
        self.assertEqual(self.authority.granted, [("fes-ticket-use", "SC.FesTicket.Check")])
        self.assertFalse(self.rt.used(None, IMAGE, {}))          # 使用確認 is still open
        self.confirm(page="Result", tickets=2)
        self.assertFalse(self.rt.used(None, IMAGE, {}))          # not the use that was confirmed
        self.confirm(page="Result")
        self.assertTrue(self.rt.used(None, IMAGE, {}))
        self.assertTrue(self.rt.plan(None, IMAGE, {"step": "result_close"}))
        self.show(node="SC.Nav.MatchSkip.Guard")
        self.assertTrue(self.rt.plan(None, IMAGE, {"step": "skip_cancel"}))
        self.show(node="SC.Nav.MatchMain.Guard", main_rights="9/20")
        self.assertFalse(self.rt.observe(None, IMAGE, {}))
        self.assertTrue(self.rt.state(None, IMAGE, {"is": "done", "task": "match"}))
        self.assertFalse(run.finished)
        self.assertIn("recovery_tickets_1_rights_8->9", run.notes)

    def test_match_and_grade_share_the_three_tickets_of_a_run(self):
        config = match_config(count=20, count_mode="fixed", recovery_cap=3)
        self.start(config)
        for used, need in ((0, 3), (1, 2), (2, 1), (3, 0)):
            self.rt.used_total = used
            self.assertEqual(self.rt._decide((8, 20), "test"), need)
        self.start()
        self.review()
        self.assertEqual(self.rt.used_total, 0)
        self.confirm()
        self.use(), self.use()
        self.assertEqual(self.rt.used_total, 1)

    def test_unproven_rights_end_the_task_and_nothing_is_pressed_again(self):
        run, _ = self.start()
        self.review()
        self.confirm()
        self.use(), self.use()
        self.show(node="SC.Nav.MatchMain.Guard", main_rights="8/20")
        self.assertTrue(self.rt.used(None, IMAGE, {}))
        for _ in range(ft.MAX_VERIFY_FRAMES + 1):
            self.rt.observe(None, IMAGE, {})
        self.assertEqual((run.outcome, run.succeeded, self.reports), ("recovery_uncertain", False, ["recovery_uncertain"]))
        self.assertTrue(self.rt.state(None, IMAGE, {"is": "failed"}))
        self.assertFalse(self.rt.give_up(None, {}))
        self.confirm()
        self.assertFalse(self.use())

    def test_a_stated_result_is_enough_when_the_counter_stays_unread(self):
        run, _ = self.start()
        self.review()
        self.confirm()
        self.use(), self.use()
        self.confirm(page="Result")
        self.assertTrue(self.rt.used(None, IMAGE, {}))
        self.assertTrue(self.rt.give_up(None, {}))
        self.assertTrue(self.rt.state(None, IMAGE, {"is": "done", "task": "match"}))
        self.assertFalse(run.finished)

    def test_a_different_first_ticket_is_never_used(self):
        run, _ = self.start()
        self.to_dialog()
        self.dialog(1, name="フェスエントリーチケット5")
        for _ in range(ft.MAX_UNREAD + 1):
            self.assertFalse(self.plus() or self.use())
        self.assertTrue(self.rt.plan(None, IMAGE, {"step": "dialog_cancel"}))
        self.show(node="SC.Nav.MatchMain.Guard")
        self.rt.observe(None, IMAGE, {})
        self.assertTrue(self.rt.state(None, IMAGE, {"is": "done", "task": "match"}))     # the task goes on
        self.assertIn("recovery_ticket_skipped:ticket_not_first", run.notes)
        self.assertEqual(self.authority.granted, [])

    def test_values_that_do_not_fit_each_other_are_not_accepted(self):
        self.start()
        self.to_dialog()
        self.dialog(1, after=1213)
        self.assertFalse(self.rt.plan(None, IMAGE, {"step": "review"}))
        self.dialog(1)
        self.assertTrue(self.rt.plan(None, IMAGE, {"step": "review"}))
        for page in ({"tickets": 2}, {"before": 5}, {"name": "フェスエントリーチケット5"}):
            self.confirm(**page)
            self.assertFalse(self.use() or self.use(), page)
        self.assertFalse(self.use())
        self.assertEqual(self.authority.granted, [])
        self.assertTrue(self.rt.plan(None, IMAGE, {"step": "confirm_cancel"}))
        self.assertTrue(self.rt.plan(None, IMAGE, {"step": "dialog_cancel"}))

    def test_a_click_that_never_left_is_not_a_spend(self):
        run, _ = self.start(authority=Authority(outcome="denied"))
        self.review()
        self.confirm()
        self.use(), self.use()
        self.assertTrue(self.rt.give_up(None, {}))
        self.assertFalse(run.finished)
        self.assertEqual(self.rt.used_total, 0)

    def test_enough_rights_and_a_switched_off_option_open_nothing(self):
        run, _ = self.start(match_config(count=8, count_mode="fixed"))
        self.show(node="SC.Nav.MatchMain.Guard", main_rights="8/20")
        self.assertFalse(self.rt.plan(None, IMAGE, {"step": "open_skip"}))
        self.assertTrue(self.rt.state(None, IMAGE, {"is": "done", "task": "match"}))
        self.assertFalse(self.start(mt.MatchConfig.from_params({"count": 9, "sample_only": False}))[1])


class ScopeTests(unittest.TestCase):
    def test_the_ticket_action_is_allowed_only_with_the_switch_of_that_task(self):
        for task, option in (("MatchSkip", "Match回复券"), ("GradeFes", "Grade回复券")):
            on = launcher.item_spend_actions({"name": task, "option": {option: "Yes"}})
            off = launcher.item_spend_actions({"name": task, "option": {option: "No"}})
            self.assertEqual((ft.SPEND_ACTION in on, ft.SPEND_ACTION in off), (True, False), task)
        config = {"preset": None, "allow_spend": [ft.SPEND_ACTION], "tasks": [
            {"name": "GradeFes", "option": {"Grade回复券": "Yes"}}, {"name": "MatchSkip", "option": {"Match回复券": "Yes"}}]}
        self.assertEqual(launcher.spend_grant_limits(config)[ft.SPEND_ACTION], 2)

    def test_only_one_node_uses_the_consuming_action(self):
        from agent.core.pipeline_actions import default_table

        action = default_table().get(ft.SPEND_ACTION)
        self.assertEqual((action.consuming, action.nodes), (True, ("SC.FesTicket.Confirm.Use",)))


@unittest.skipUnless(PRIVATE_NATIVE_BUNDLE.is_dir() and (FRAMES / "ticket-1.png").is_file(), "需要私有模板包与回复券实帧")
class NativeReplayTests(unittest.TestCase):
    def replay(self, names, count="9"):
        from tools.replay_screenshots import read_png

        images = [read_png(FRAMES / f"{n}.png") for n in names]
        config = {"preset": None, "tasks": [{"name": "MatchSkip", "option": {
            "Match推进": "只跳过", "Match次数": count, "Match回复券": "Yes"}}],
            "allow_spend": ["fes-ticket-use"], "task_timeout_s": 60}
        summary = launcher.run(config, offline_images=(images, ["click"] * len(images)), simulate_input=True,
                               policy={"live_input_enabled": False}, summary_path=False, save_diagnostics=False)
        task, = summary["tasks"]
        return summary, task

    def test_home_to_one_ticket_on_the_live_frames(self):
        _, task = self.replay(["home-8", "fes-menu", "match-main-8", "skip-8", "ticket-0", "ticket-1", "confirm-1",
                               "result-1", "skip-after", "match-main-8"])
        clicks = [n.removeprefix("SC.FesTicket.") for n in task["node_trace"] if n in launcher.click_node_actions()]
        self.assertEqual(clicks[:9], ["OpenFes", "Menu.Match", "Main.OpenSkip", "Skip.OpenDialog", "Dialog.Plus",
                                      "Dialog.Review", "Confirm.Use", "Result.Close", "Skip.Cancel"])
        notes = task["reports"][0].get("notes", []) if task["reports"] else []
        self.assertNotIn("result_not_observed", notes)   # the stand-in last frame still reads 8/20

    def test_enough_rights_read_on_home_skip_the_whole_step(self):
        _, task = self.replay(["home-8", "fes-menu", "match-main-8"], count="8")
        trace = [n for n in task["node_trace"] if n.startswith("SC.FesTicket.")]
        self.assertEqual(trace, ["SC.FesTicket.Start", "SC.FesTicket.Main", "SC.FesTicket.Done.Match"])


if __name__ == "__main__":
    unittest.main()
