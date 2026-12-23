"""Offline replay of both Fes recovery dialogs through the production OCR reader."""
import unittest
from unittest.mock import Mock, patch

import numpy as np

from agent.core import fes_recovery as fr
from agent.core.task_custom import Vision
from tests.maa_probe import MODEL, maa_ready, rgb

SAMPLES = "dev_assets/private/captures-20261223-063826Z/frame-{:06d}.png"
TWO_DIGIT = "dev_assets/private/fes-ticket-20261224/{}.png"
ROUTES = (
    ("match", 5, 0, 1004, (219, 223, 224, 227, 228)),
    ("match", 1, 5, 1214, (230, 231, 233, 235, 237)),
    ("grade", 5, 0, 1003, (263, 266, 267, 269, 270)),
)


class RecoveryTests(unittest.TestCase):
    def test_preview_counts_tickets_not_points(self):
        from agent.core import fes_allocation as fa
        for name, options, count in (
                ("MatchSkip", dict(match_mode="fixed", match_count=6, match_recovery=True, match_recovery_cap=2), 2),
                ("MatchSkip", dict(match_recovery=True), 1),
                ("GradeFes", dict(grade_bulk=5, grade_runs=1, grade_recovery=True), 1)):
            plan = fa.plan(fa.Allocation(order=(name,), **options), (0, 20), fa.TicketPolicy(True, 3))
            self.assertEqual(plan.recovery, {name: count})
            self.assertFalse(plan.warnings)
            if name == "MatchSkip":
                self.assertEqual(plan.match, options.get("match_count", 1))

    def test_ticket_limit_is_shared_across_tasks_and_grants_are_independent(self):
        from agent.core import grade_task as gt, match_task as mt
        from tools.run_tasks import task_runtimes

        authority = Mock()
        authority.can_spend.side_effect = lambda action: action != "fes-recovery-use"
        sessions = task_runtimes(None, authority)
        grade, match = sessions["grade"], sessions["match"]
        match.run = mt.MatchRun(mt.MatchConfig(count_mode="fixed", count=6, use_recovery_tickets=True,
                                             recovery_cap=2), match.log)
        grade.run = gt.GradeRun(gt.GradeConfig(bulk=True, use_recovery_tickets=True, recovery_cap=2), grade.log)
        self.assertFalse(match.prepare_ticket((0, 20)))
        authority.can_spend.side_effect = None
        authority.can_spend.return_value = True
        self.assertTrue(match.prepare_ticket((0, 20)))
        self.assertEqual(match.recovery.ticket, 5)
        self.assertTrue(match.prepare_ticket((5, 20)))
        self.assertEqual(match.recovery.ticket, 1)
        self.assertFalse(match.prepare_ticket((6, 20)))
        match.ticket_usage["match"] = 2
        self.assertFalse(match.prepare_ticket((0, 20)))
        self.assertTrue(grade.prepare_ticket((0, 20)))
        self.assertEqual(grade.recovery.ticket, 5)
        grade.ticket_usage["grade"] = 1
        self.assertFalse(grade.prepare_ticket((0, 20)))

    def test_all_mode_only_tops_up_one_when_empty(self):
        from agent.core import match_custom as mc, match_task as mt
        runtime = mc.MatchRuntime(authority=Mock())
        for balance, reserve, enabled, expected in ((0, 0, True, True), (1, 0, True, False),
                                                   (0, 1, True, False), (0, 0, False, False)):
            runtime.run = mt.MatchRun(mt.MatchConfig(count_mode="all", rights_reserve=reserve,
                                                     use_recovery_tickets=enabled), runtime.log)
            self.assertEqual(runtime.prepare_ticket((balance, 20)), expected)
            if expected:
                self.assertEqual(runtime.recovery.ticket, 1)

    def test_only_supported_integer_tickets_and_rights(self):
        for ticket, before in ((True, 0), (0, 0), (2, 0), (1, False), (1, -1), (1, 20), (5, 16)):
            with self.subTest(ticket=ticket, before=before), self.assertRaises(ValueError):
                fr.Recovery(ticket, before)
        self.assertEqual(fr.Recovery(5, 15).after, 20)

    def setUp(self):
        self.frame = np.full((720, 1280, 3), 255, dtype=np.uint8)
        self.frame[:, [247, 1033]] = 100
        self.vision = Mock()

    def colour(self, target):
        x, y, w, h = fr.TARGETS[target]
        self.frame[y:y+h, x:x+w] = (160, 40, 250)

    def test_no_ticket_never_uses_other_column(self):
        self.colour("plus1")
        self.vision.text.side_effect = ["スキップ", "フェス参加権回復", "回復する", *fr.LABELS.values()]
        self.vision.number.side_effect = ["0/20", "0", "400", "400", "0", "0", "0"]
        recovery = fr.Recovery(5, 0)
        self.assertEqual(recovery.step(self.vision, self.frame), "stop")
        self.assertEqual(recovery.reason, "recovery_no_stock")

    def test_match_requires_empty_skip_and_same_available_rights(self):
        for quantity, rights in (("1/5", "5/20"), ("0/4", "5/20"), ("0/5", "6/20")):
            self.vision.text.side_effect = ["スキップ", "参加権回復", "参加権消費数", quantity]
            self.vision.number.side_effect = [quantity, rights]
            self.assertFalse(fr.match_entry(self.vision, self.frame, 5))

    def test_return_accepts_one_regenerated_right_only(self):
        for shown, action, after in ((9, "done", 9), (10, "done", 10), (11, "wait", 9), (8, "wait", 9)):
            recovery = fr.Recovery(1, 8)
            recovery.phase = "return"
            with self.subTest(shown=shown), patch.object(fr, "match_entry", lambda v, i, n: n == shown):
                self.assertEqual(recovery.step(self.vision, self.frame), action)
                self.assertEqual(recovery.after, after)
        recovery = fr.Recovery(5, 15)
        recovery.phase = "return"
        with patch.object(fr, "match_entry", return_value=False) as check:
            recovery.step(self.vision, self.frame)
        self.assertEqual([c.args[2] for c in check.call_args_list], [20])

    def test_confirmation_requires_exact_ticket_one_item_rights_and_enabled_use(self):
        self.colour("use")
        for label, old, new, before, after in (
                (1, "10", "9", "0", "5(+5)"), (5, "11", "10", "0", "5(+5)"),
                (5, "10", "8", "0", "5(+5)"), (5, "10", "9", "1", "6(+5)"),
                (5, "10", "9", "0", "1(+1)"), (5, "10", "9", "0", None),
                (5, "10", "9", "0", "5(+5)")):
            if (label, old, new, before, after) == (5, "10", "9", "0", "5(+5)"):
                self.frame.fill(150)  # disabled button
            recovery = fr.Recovery(5, 0)
            recovery.phase, recovery.stock = "confirm", 10
            self.vision.text.side_effect = ["スキップ", "使用確認", "以下のアイテムを使用して参加権を回復しますか?",
                                            fr.LABELS[label], "使う"]
            self.vision.number.side_effect = [old, new, before, after]
            self.assertEqual(recovery.step(self.vision, self.frame), "stop")
            self.assertFalse(recovery.uncertain)

    def test_missing_result_is_terminal_and_never_retries_use(self):
        recovery = fr.Recovery(5, 0)
        recovery.phase, recovery.uncertain, recovery.stock = "result", True, 10
        self.vision.text.return_value = "スキップ"
        for _ in range(fr.MAX_WAIT_FRAMES):
            self.assertEqual(recovery.step(self.vision, self.frame), "wait")
        for _ in range(2):
            self.assertEqual(recovery.step(self.vision, self.frame), "stop")
        self.assertTrue(recovery.uncertain)
        self.assertFalse(recovery.verified)

    def test_geometry_change_stops_before_reading(self):
        self.assertEqual(fr.Recovery(1, 0).step(self.vision, self.frame[:719]), "stop")
        self.vision.text.assert_not_called()


@unittest.skipUnless(maa_ready(*(SAMPLES.format(i) for *_, frames in ROUTES for i in frames),
                               SAMPLES.format(215), SAMPLES.format(218)), "需要本地 Fes 恢复券实帧")
class RecoveryFrameTests(unittest.TestCase):
    def test_task_flow_grants_once_and_returns_to_the_correct_task(self):
        from agent.core import grade_task as gt, match_task as mt
        from tools.run_tasks import task_runtimes

        authority = Mock()
        authority.authorize.return_value = None
        sessions = task_runtimes(None, authority)
        match, grade = sessions["match"], sessions["grade"]
        match.run = mt.MatchRun(mt.MatchConfig(count_mode="fixed", count=6, use_recovery_tickets=True,
                                             recovery_cap=2), match.log)
        grade.run = gt.GradeRun(gt.GradeConfig(bulk=True, use_recovery_tickets=True), grade.log)
        for mode, ticket, before, stock, frames in ROUTES:
            runtime = sessions[mode]
            runtime._log = Mock(return_value=True)
            def check(step, i):
                return runtime.state(self, self.frame(i), {"is": "recovery", "step": step})
            if not before:
                self.assertTrue(runtime.prepare_ticket((0, 20)))
                self.assertTrue(check("begin", frames[0]))
            if mode == "match":
                self.assertTrue(check("entry", 228 if before else 215))
            for step, i in zip((f"plus{ticket}", "review", "use", "close", "done"), frames):
                self.assertTrue(check(step, i), (step, i))
                if step == "use":
                    self.assertFalse(check(step, i))
            self.assertEqual(runtime.run.rights, (before + ticket, 20))
        self.assertEqual(match.run.phase, "skip_opened")
        self.assertEqual(grade.run.phase, "joined")
        self.assertEqual(match.ticket_usage, {"grade": 1, "match": 2})
        self.assertEqual([c.args[0] for c in authority.authorize.call_args_list], ["fes-recovery-use"] * 3)

    @classmethod
    def setUpClass(cls):
        from tools.replay_ocr import MaaOcrRecognizer

        cls.reader = MaaOcrRecognizer(MODEL)

    def run_recognition_direct(self, kind, param, image):
        return self.reader.tasker.post_recognition(kind, param, image).wait().get().nodes[0].recognition

    @staticmethod
    def frame(i):
        return np.ascontiguousarray(rgb(SAMPLES.format(i))[:, :, ::-1])

    def test_full_recovery_paths_with_real_numeric_ocr(self):
        vision = Vision(self)
        self.assertTrue(fr.match_entry(vision, self.frame(215), 0))
        self.assertFalse(fr.match_entry(vision, self.frame(219), 0))
        for mode, ticket, before, stock, frames in ROUTES:
            recovery = fr.Recovery(ticket, before, mode)
            for i, action in zip(frames, (f"plus{ticket}", "review", "use", "close", "done")):
                with self.subTest(frame=i):
                    image = self.frame(i)
                    self.assertEqual(recovery.step(vision, image), action, recovery.reason)
                    self.assertEqual(recovery.stock, stock)
                    self.assertEqual(recovery.uncertain, action == "use")
                    self.assertEqual(recovery.verified, action in ("close", "done"))
                    if action != "done":
                        self.assertEqual(recovery.step(vision, image), "wait")
        self.assertEqual(self.reader.input_attempts, 0)

    @unittest.skipUnless(maa_ready(*(TWO_DIGIT.format(n) for n in ("skip-8", "skip-after"))), "需要本地 Fes 恢复券实帧")
    def test_two_digit_rights_after_a_ticket(self):
        vision = Vision(self)
        image = {n: np.ascontiguousarray(rgb(TWO_DIGIT.format(n))[:, :, ::-1]) for n in ("skip-8", "skip-after")}
        self.assertTrue(fr.match_entry(vision, image["skip-8"], 8))
        self.assertTrue(fr.match_entry(vision, image["skip-after"], 10))
        self.assertFalse(fr.match_entry(vision, image["skip-after"], 1))

    def test_animation_foreign_screen_and_wrong_result(self):
        vision = Vision(self)
        recovery = fr.Recovery(5, 0)
        for i in (218, 263):
            self.assertEqual(recovery.step(vision, self.frame(i)), "wait")
        for i in (219, 223, 224):
            recovery.step(vision, self.frame(i))
        self.assertTrue(recovery.uncertain)
        self.assertEqual(recovery.step(vision, self.frame(235)), "stop")
        self.assertTrue(recovery.uncertain)
        self.assertFalse(recovery.verified)
        self.assertEqual(self.reader.input_attempts, 0)
