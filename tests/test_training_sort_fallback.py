"""2026-12-03 live Training failure (ui-20261203-204256-c5565e) and the user's sort fallbacks.

Live: selected 白瀬咲耶 (2040060090) was not on the first list page; the 絞り込み plan was decided inside the
SC.Training.Filter.Open recognition after a 6.5 s card pass, the input permit (5 s) refused the stale frame
(frame_stale_before_permit), List.Hold did not hold (the frame's decision was filter_open) and SC.Nav.BackOne left
the list; the second entry ran out of Idol.Open hits -> timeout / unknown_or_unhandled_screen.

When the first page has no trainable (default) / selected (explicit) card, re-sort デフォルト▼ ->
リリース順 -> 加入順 -> Lv▲ and check the first page after each; default mode trains the first trainable card; a
selected card still not found stops (no other card, no ticket)."""
import datetime as dt
import shutil
import unittest
from unittest import mock

from agent.core import training_select as ts
from agent.core import training_task as tt
from tests import maa_probe
from tests import test_training_select as tsel
from tests.test_training_select import HAVE_RUNTIME, KEY_TABLE, LIVE, ROOT, view

FAIL_HOME = 'dev_assets/private/run_logs/diagnostics/failures/20261203T094539051118Z.png'
POPUP_OPTIONS = LIVE + '15-training-sort-options.png'

ORDERS = {1: ("Lv順", "▼降順", "絞り込み"), 2: ("デフォルト", "▼降順", "絞り込み"), 5: ("Lv順", "▲昇順", "絞り込み"),
          6: ("デフォルト", "▲昇順", "絞り込み"), 7: ("リリース順", "▼降順", "絞り込み"),
          8: ("加入順", "▼降順", "絞り込み"), 9: ("ほげ順", "▼降順", "絞り込み")}


class LadderRuleTests(unittest.TestCase):
    def test_ladder_order_and_known_keys(self):
        self.assertEqual([k for k, _ in ts.SORT_LADDER], ["デフォルト", "リリース順", "加入順", "Lv順"])
        self.assertEqual(dict(ts.SORT_LADDER)["デフォルト"], "desc")
        self.assertEqual(dict(ts.SORT_LADDER)["Lv順"], "asc")
        self.assertTrue(all(k in ts.SORT_KEYS for k, _ in ts.SORT_LADDER))


@unittest.skipUnless(maa_probe.maa_ready(POPUP_OPTIONS), '需要 2026-10-11 並び替え 弹窗原生截图与 Maa')
class NativeLadderCellTests(unittest.TestCase):
    def test_every_ladder_key_binds_to_one_verified_cell(self):
        popup = ts.parse_sort_popup(maa_probe.ocr_items(POPUP_OPTIONS))
        cells = {key: ts.sort_key_action(popup, key) for key, _ in ts.SORT_LADDER}
        self.assertEqual(cells, {"デフォルト": "training-sort-key-r1c1", "リリース順": "training-sort-key-r3c3",
                                 "加入順": "training-sort-key-r3c2", "Lv順": "training-sort-key-r1c2"})


@unittest.skipUnless(HAVE_RUNTIME, "需要 maa Python 包")
class LadderRuntimeTests(unittest.TestCase):
    TEXTS = ORDERS
    NAMES = tsel.RuntimeTests.NAMES
    start = tsel.RuntimeTests.start
    step = tsel.RuntimeTests.step

    def setUp(self):
        tsel.RuntimeTests.setUp(self)
        self.runtime._table, self.runtime._levels = KEY_TABLE, {}
        default_views = self.views_default = {}

        def fake_default(pil, index, require_top=True):
            return default_views[pil.getpixel((0, 0))[2]]

        patcher = mock.patch.object(ts, "locate_default", fake_default)
        patcher.start()
        self.addCleanup(patcher.stop)

    def start_default(self):
        self.runtime.run = tt.TrainingRun(tt.TrainingConfig(), self.runtime.log)
        return self.runtime.run

    def ask(self, marker, **p):
        """The answer of one input node on a settled frame (settle holds are taken like List.Hold would)."""
        for _ in range(tt.MAX_SETTLE_HOLDS + 2):
            if self.step(marker, **p):
                return True
            current = self.runtime.run.list_frame
            if current is None or current[1].kind != "hold" or self.runtime.run.finished:
                return False
            self.assertTrue(self.step(marker, want="hold"))
        return False

    def start_explicit(self):
        """Explicit card whose 絞り込み found nothing usable (idol not found): the list search continues."""
        from agent.core import training_filter as tf

        run = self.start()
        run.filter_plan = tf.FilterPlan("あさひ")
        run.filter_plan.phase, run.filter_plan.reason = "failed", "idol_not_found"
        return run

    def sort_open(self, marker):
        return self.ask(marker, want="sort_open", node=ts.SORT_OPEN_NODE)

    def applied(self):
        self.runtime.run.sort_key_phase = "applied"      # popup pick/apply: NativeSortPopupTests + cell test above

    def test_default_mode_walks_the_ladder_and_toggles_the_direction_once_per_step(self):
        run = self.start_default()
        for marker in (1, 2, 5, 6, 7, 8):
            self.views_default[marker] = view("absent", f"d{marker}")
        self.assertTrue(self.sort_open(1))                    # Lv▼ all grey on the first page
        self.assertEqual(run.sort_key_want, "デフォルト")
        self.applied()
        self.assertTrue(self.ask(6, want="sort"))             # デフォルト▲ -> ▼ (one toggle)
        self.assertTrue(self.step(6, want="sort_sent"))
        self.assertTrue(self.sort_open(2))                    # デフォルト▼ still nothing -> リリース順
        self.assertEqual(run.sort_key_want, "リリース順")
        self.applied()
        self.assertTrue(self.sort_open(7))
        self.assertEqual(run.sort_key_want, "加入順")
        self.applied()
        self.assertTrue(self.sort_open(8))
        self.assertEqual(run.sort_key_want, "Lv順")
        self.applied()
        self.assertFalse(self.sort_open(5))                   # every step used: the older default fallbacks
        self.assertTrue(any(d.get("ladder", {}).get("exhausted") for d in run.decisions))
        self.assertEqual(run.sort_key_changes, 4)

    def test_default_mode_opens_the_first_trainable_card_after_a_re_sort(self):
        run = self.start_default()
        self.views_default.update({1: view("absent", "a"), 2: view("found", "b", slot="r1c1")})
        self.assertTrue(self.sort_open(1))
        self.applied()
        self.assertFalse(self.ask(2, want="sort_open", node=ts.SORT_OPEN_NODE))
        self.assertEqual(run.list_frame[1].kind, "open")
        self.assertEqual(run.list_frame[1].slot, "r1c1")
        self.assertFalse(run.finished)

    def test_a_seen_order_is_skipped(self):
        run = self.start_default()
        for marker in (2, 5, 7, 8):
            self.views_default[marker] = view("absent", f"d{marker}")
        self.assertTrue(self.sort_open(8))                    # the user's 加入順▼
        self.applied()
        self.assertTrue(self.sort_open(2))
        self.applied()
        self.assertTrue(self.sort_open(7))
        self.assertEqual(run.sort_key_want, "Lv順")           # 加入順 was the first page already

    def test_selected_card_not_found_after_every_sort_stops_without_another_card(self):
        run = self.start_explicit()
        self.views = {m: view("absent", f"e{m}") for m in (1, 2, 5, 7, 8)}
        self.assertTrue(self.ask(1, want="sort"))             # the card's own plan first: Lv順 ▲ (level unknown)
        self.assertTrue(self.step(1, want="sort_sent"))
        for marker, key in ((5, "デフォルト"), (2, "リリース順"), (7, "加入順")):
            self.assertTrue(self.sort_open(marker), key)
            self.assertEqual(run.sort_key_want, key)
            self.applied()
        self.assertFalse(self.ask(8, want="open", action="training-select-card"))   # Lv▲ was seen: no 4th step
        self.assertEqual(run.outcome, "target_not_visible")
        self.assertIn("sort_fallbacks_exhausted", run.notes)
        self.assertEqual(run.sort_key_changes, 3)

    def test_selected_card_found_after_a_re_sort_opens_it(self):
        run = self.start_explicit()
        self.views = {1: view("absent", "a"), 5: view("absent", "c"), 2: view("found", "b")}
        self.assertTrue(self.ask(1, want="sort"))
        self.assertTrue(self.step(1, want="sort_sent"))
        self.assertTrue(self.sort_open(5))
        self.applied()
        self.assertTrue(self.ask(2, want="open", action="training-select-card"))
        self.assertFalse(run.finished)

    def test_default_mode_unclassifiable_first_page_re_sorts(self):
        run = self.start_default()
        look = ts.TileCheck("r1c1", (281, 198, 80, 76), 0.0, None, None, None, "lookalike", ("tile_unclassified:r1c1",))
        self.views_default[1] = ts.ListView("ambiguous", 184, (), (look,), 21, "u", look.reasons)
        self.assertTrue(self.sort_open(1))
        self.assertEqual((run.sort_key_want, run.finished), ("デフォルト", False))

    def test_an_unknown_sort_key_re_sorts_instead_of_stopping(self):
        run = self.start_default()
        self.assertTrue(self.step(9, want="sort_open", node=ts.SORT_OPEN_NODE))
        self.assertEqual((run.sort_key_want, run.finished), ("デフォルト", False))
        run.sort_key_phase = "done"
        run.list_frame = None
        self.assertFalse(self.step(9, want="sort_open", node=ts.SORT_OPEN_NODE))   # once only
        self.assertEqual(run.outcome, "list_sort_unknown")

    # -- the 2026-12-03 live failure: a slow decision and an input that did not run
    def test_a_slow_decision_is_carried_to_the_next_list_frame(self):
        from agent.core import training_custom

        run = self.start()
        self.views = {2: view("found", "b")}
        with mock.patch.object(training_custom, "SLOW_DECISION_S", -1.0):
            self.assertFalse(self.step(2, want="open", action="training-select-card"))    # settling
            self.assertTrue(self.step(2, want="hold"))
            self.assertFalse(self.step(2, want="open", action="training-select-card"))
            self.assertEqual(run.list_frame[1].reason, "decision_slow")
            self.assertTrue(self.step(2, want="hold"))        # List.Hold, not SC.Nav.BackOne
            calls = len(self.locates)
            self.assertTrue(self.step(2, want="open", action="training-select-card"))
            self.assertEqual(len(self.locates), calls)        # the carried decision, no second card pass
        self.assertFalse(run.finished)

    def test_an_input_decision_that_did_not_run_is_waited_on_boundedly(self):
        from agent.core import training_custom

        run = self.start()
        self.views = {2: view("found", "b")}
        for _ in range(training_custom.MAX_UNSENT_HOLDS):
            self.assertFalse(self.ask(2, want="scroll", direction="down"))
            self.assertEqual(run.list_frame[1].kind, "open")
            self.assertTrue(self.step(2, want="hold"))
        self.assertFalse(self.ask(2, want="scroll", direction="down"))
        self.assertFalse(self.step(2, want="hold"))
        self.assertEqual(run.outcome, "list_input_unverified")


@unittest.skipUnless(maa_probe.maa_ready(FAIL_HOME), '需要 2026-12-03 失败快照、Maa 与私有模板包')
class FailureReplayTests(unittest.TestCase):
    def test_slow_filter_decision_still_opens_the_filter_from_the_failure_home(self):
        """Native replay: the live failure frame (home, 超成功発生中) -> アイドル -> list without the card -> 絞り込み,
        with every list decision counted as slow (carried once)."""
        from agent.core import training_custom
        from tests.test_daily_b5_tasks import IDOL
        from tests.test_training_filter import LIST, POPUP_IDOLS, POPUP_TOP, YUIKA_SSR
        from tools import run_tasks as launcher

        if not maa_probe.maa_ready(IDOL, LIST, POPUP_TOP, POPUP_IDOLS):
            self.skipTest('需要アイドル页与 2026-11-27 筛选样本')
        root = ROOT / 'dev_assets/private/run_logs/_unittest_training_fallback'
        shutil.rmtree(root, ignore_errors=True)
        self.addCleanup(shutil.rmtree, root, True)
        frames = (FAIL_HOME, IDOL, LIST, POPUP_TOP, POPUP_IDOLS)
        with mock.patch.object(training_custom, "SLOW_DECISION_S", -1.0):
            summary = launcher.run({'preset': None, 'tasks': [{'name': 'Training', 'option': {'训练卡': YUIKA_SSR}}],
                                    'task_timeout_s': 60},
                offline_steps=[(ROOT / f, 'click') for f in frames], simulate_input=True,
                policy={'live_input_enabled': False}, summary_path=False, save_diagnostics=False,
                task_options={'training': {'log_root': root,
                                           'now': lambda: dt.datetime(2026, 12, 3, tzinfo=dt.timezone.utc)}})
        result, = summary['tasks']
        self.assertEqual(result['simulated_actions'][:5],
                         ['home-idol', 'idol-training', 'training-filter-open', 'training-filter-scroll-down',
                          'training-filter-idol'], result)
        self.assertNotIn('SC.Nav.BackOne', result['node_trace'][:result['node_trace'].index('SC.Training.Filter.Open')])
        self.assertEqual(result['simulated_spends'], [])


if __name__ == '__main__':
    unittest.main()
