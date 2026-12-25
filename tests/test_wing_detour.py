"""A stray tap must not end a W.I.N.G. run: a page or dialog the run did not ask for is left by its own
exit (← / キャンセル / 閉じる) and the run goes on from the page then shown (agent/core/wing_nav.py ``_detour``)."""
from __future__ import annotations

import unittest
from pathlib import Path

from agent.core import pipeline_actions as pa
from agent.core import wing_nav as nav
from agent.core import wing_screen as wsc

ROOT = Path(__file__).resolve().parents[1]
CANCEL = [443, 471, 40, 14]
HUB = {"season": 1, "weeks_left": 5}


def runtime(**options):
    rt = nav.WingNavRuntime(options=nav.RunOptions(input_enabled=True, **{"mode": "attach", **options}))
    rt.begin()
    return rt


class DetourTests(unittest.TestCase):
    def assertExit(self, decision, intent):
        self.assertEqual((decision.action, decision.intent, decision.reason), ("click", intent, "detour"))

    def test_stray_pages_are_left_and_the_run_goes_on(self):
        for screen, readings, intent in (("AbandonDialog", {"dismiss": CANCEL, "abandon_hold_hint": True,
                                                            "abandon_button": True}, "dialog_dismiss"),
                                         ("Options", {}, "options_back"),
                                         ("UnitEditDialog", {"dismiss": CANCEL}, "dialog_dismiss"),
                                         ("TeamFilter", {}, "picker_filter_cancel"),
                                         ("PickerSort", {}, "picker_sort_apply"),
                                         ("IdolPicker", {}, "unit_back")):
            with self.subTest(screen):
                rt = runtime()
                first = rt.decide("Hub", HUB)
                self.assertExit(rt.decide(screen, readings), intent)
                self.assertEqual(rt.decide("Hub", HUB).intent, first.intent)

    def test_dismiss_taps_the_label_box(self):
        d = runtime().decide("AbandonDialog", {"dismiss": CANCEL})
        self.assertEqual(list(d.target), CANCEL)
        (x, y, w, h), _ = nav.TARGETS["dialog_dismiss"]
        self.assertTrue(x <= CANCEL[0] and CANCEL[0] + CANCEL[2] <= x + w and y <= CANCEL[1])
        self.assertLessEqual(x + w, 773)                             # 諦める (label x >= 773) stays outside

    def test_limit_per_week_then_the_own_reason(self):
        rt = runtime()
        rt.decide("Hub", HUB)
        for _ in range(nav.DETOUR_LIMIT):
            self.assertExit(rt.decide("AbandonDialog", {"dismiss": CANCEL}), "dialog_dismiss")
        self.assertEqual(rt.decide("AbandonDialog", {"dismiss": CANCEL}).reason, "abandon_dialog_not_automated")
        rt = runtime()
        for week in (5, 4, 3):
            rt.decide("Hub", {"season": 1, "weeks_left": week})
            for _ in range(nav.DETOUR_LIMIT):
                self.assertExit(rt.decide("AbandonDialog", {"dismiss": CANCEL}), "dialog_dismiss")

    def test_unknown_page_must_stay_first(self):
        for screen, readings, intent in (("UnknownPage", {}, "page_return"),
                                         ("UnknownDialog", {"dismiss": CANCEL}, "dialog_dismiss")):
            with self.subTest(screen):
                rt = runtime()
                for _ in range(nav.UNKNOWN_FRAMES - 1):
                    self.assertEqual(rt.decide(screen, readings).action, "wait")
                rt.decide("Hub", HUB)                                    # a transition: counted afresh
                for _ in range(nav.UNKNOWN_FRAMES - 1):
                    self.assertEqual(rt.decide(screen, readings).action, "wait")
                self.assertExit(rt.decide(screen, readings), intent)

    def test_nothing_is_tapped_while_a_spend_is_unproven(self):
        rt = runtime(mode="start", from_home=True)
        rt.memory.start_attempted = rt._spend_unproven = True
        for _ in range(3 * nav.UNKNOWN_FRAMES):
            self.assertEqual(rt.decide("UnknownPage", {}).action, "wait")
        self.assertEqual(rt.decide("EventPage", {}).action, "stop")
        rt.decide("Hub", HUB)                                            # the Produce runs: spend proven
        self.assertExit(rt.decide("EventPage", {}), "page_return")

    def test_home_during_a_run_opens_the_produce_again(self):
        rt = runtime(from_home=True)
        rt.decide("Hub", HUB)
        home = {"home_produce_label": True, "home_produce_resume_label": True}
        for _ in range(2):
            self.assertExit(rt.decide("EventPage", {}), "page_return")
            self.assertEqual(rt.decide("Home", home).intent, "home_produce_resume")
            rt.decide("Hub", HUB)

    def test_expected_screens(self):
        rt = runtime()
        rt._last_intent = ("Hub", "hub_schedule")
        self.assertTrue(nav.DETOUR_SCREENS <= rt.expect_screens(("Schedule",)))
        for intent in nav.NO_DETOUR_INTENTS:
            rt._last_intent = ("AbandonDialog", intent)
            self.assertEqual(rt.expect_screens(("FesBirth",)), {"FesBirth"}, intent)
        self.assertLessEqual(set(nav.CONSUMING_INTENTS) | {"giveup_hold", "fes_birth_ok"}, nav.NO_DETOUR_INTENTS)
        rt._last_intent = ("AbandonDialog", "dialog_dismiss")
        self.assertIn("Hub", rt.expect_screens(()))
        self.assertNotIn("AbandonDialog", rt.expect_screens(()))

    def test_unknown_rules_rank_last(self):
        self.assertEqual(tuple(r.screen for r in nav.SCREENS[-2:]), nav.UNKNOWN_SCREENS)

    def test_dynamic_nodes_and_table(self):
        row = pa.default_table().get("wing-dialog-dismiss")
        self.assertEqual((tuple(row.rect), row.enabled), nav.TARGETS["dialog_dismiss"])
        nodes = wsc.load_nodes()
        names = [n for n in nodes if n.startswith("SC.Wing.Click.") and n.endswith(".dialog_dismiss")]
        self.assertEqual(len(names), 6)
        for name in names:
            self.assertTrue(pa.is_match_row_target(name, nodes[name], "wing-dialog-dismiss"), name)


class DismissBoxTests(unittest.TestCase):
    def test_only_one_cancel_or_close_label(self):
        texts = [("諦める", (780, 465, 76, 26)), ("ホームに戻る", (580, 465, 120, 26)), ("キャンセル", (410, 465, 106, 26))]
        x, y, w, h = wsc.dismiss_box(texts)
        self.assertTrue(410 <= x and x + w <= 516 and 465 <= y and y + h <= 491)
        self.assertIsNone(wsc.dismiss_box(texts[:2]))
        self.assertIsNone(wsc.dismiss_box(texts + [("キャンセル", (410, 565, 106, 26))]))
        self.assertIsNone(wsc.dismiss_box([("終了", (600, 465, 60, 26)), ("決定", (780, 465, 60, 26))]))
        self.assertIsNotNone(wsc.dismiss_box([("閉じる", (610, 565, 76, 26))]))


FAILURES = ROOT / "dev_assets/private/run_logs/diagnostics/failures"
STRAY = [FAILURES / f"20261224T{t}Z.png" for t in ("062929318010", "063021427105", "063111893795")]


@unittest.skipUnless(all(p.is_file() for p in STRAY), "private stray-tap frames not present")
class RecordedStrayDialogTests(unittest.TestCase):
    """The 「ホームに戻る・諦める」 dialogs a skip tap opened on 2026-12-24 (the run stopped there)."""

    def test_cancel_is_read_inside_its_button(self):
        import tests.test_wing_picker_filter as recorded
        recorded.RecordedPopupTests.setUpClass()
        reader = recorded.RecordedPopupTests("test_filter_to_the_card")
        for path in STRAY:
            with self.subTest(path.name):
                screen, readings = reader.observe(path)[:2]
                self.assertEqual(screen, "AbandonDialog")
                d = runtime().decide(screen, readings)
                self.assertEqual(d.intent, "dialog_dismiss")
                x, y, w, h = d.target
                self.assertTrue(381 <= x and x + w <= 545 and 440 <= y and y + h <= 517, d.target)


if __name__ == "__main__":
    unittest.main()
