"""2026-11-28 user: an explicit training card is found through 絞り込み by its idol; Maa scrolls the popup itself (the
wheel step differs per machine). Rules on the live popup samples, plus a real Maa offline replay up to the tick."""
import datetime as dt
import json
import shutil
import unittest
from pathlib import Path
from unittest import mock

from agent.core import training_filter as tf
from agent.core import training_select as ts
from tests import maa_probe
from tests.training_list_frames import FILTER_ON
from tools import run_tasks as launcher

ROOT = Path(__file__).resolve().parents[1]
S = 'dev_assets/private/training-tickets-20261127/'
LIST = S + 'list-still-115314305921Z.png'
POPUP_TOP = S + 'list-filter-popup.png'
POPUP_IDOLS = S + 'filter-idol-section.png'
YUIKA_SSR = '2040070010'      # 【等身大のレイニーデイ】三峰結華: not on the LIST frame


def items(*pairs):
    return [{'text': t, 'box': list(b)} for t, b in pairs]


IDOL_ROW = items(('真乃', (336, 219, 48, 31)), ('恋鐘', (337, 336, 48, 30)), ('結華', (843, 337, 48, 27)),
                 ('夏葉', (1013, 454, 47, 27)))


def blank():
    import numpy as np
    return np.full((720, 1280, 3), 230, dtype=np.uint8)


def ticked(box):
    img = blank()
    x, y, w, h = box
    img[y + 10:y + 22, x + 8:x + 32] = (240, 80, 160)
    return img


class FilterRuleTests(unittest.TestCase):
    def test_given_name_from_the_card_name(self):
        self.assertEqual(tf.given_name('【等身大のレイニーデイ】三峰結華'), '結華')
        self.assertEqual(tf.given_name('【Rec. Room】鈴木羽那'), '羽那')
        self.assertEqual(tf.given_name('【x】浅倉透'), '透')
        self.assertIsNone(tf.given_name('【x】七草はづき'))

    def test_checkbox_left_of_the_name_and_edges(self):
        self.assertEqual(tf.checkbox_for(IDOL_ROW, '結華'), ('found', (758, 330, 40, 40)))
        self.assertEqual(tf.checkbox_for(IDOL_ROW, '羽那'), ('absent', None))
        self.assertEqual(tf.checkbox_for(items(('結華', (843, 552, 48, 27))), '結華')[0], 'bottom')
        self.assertEqual(tf.checkbox_for(items(('結華', (843, 95, 48, 27))), '結華')[0], 'top')
        self.assertEqual(tf.checkbox_for(IDOL_ROW + IDOL_ROW[2:3], '結華'), ('ambiguous', None))
        self.assertEqual(tf.click_box((758, 330, 40, 40)), (770, 342, 16, 16))

    def test_list_filter_text(self):
        self.assertIs(tf.filter_active('絞り込み'), False)
        self.assertIs(tf.filter_active('絞り込みON'), True)
        self.assertIsNone(tf.filter_active(''))
        self.assertEqual(ts.parse_order('Lv順', '▼降順', '絞り込みON')[1], ['filter_active:絞り込みON'])
        self.assertEqual(ts.parse_order('Lv順', '▼降順', '絞り込みON', allow_filter=True)[1], [])

    def test_seek_tick_apply_and_restore(self):
        plan = tf.FilterPlan('結華')
        self.assertEqual(plan.observe_popup(542, items(('ライブスキル', (190, 448, 144, 27))), blank()).kind, 'scroll')
        step = plan.observe_popup(542, IDOL_ROW, blank())
        self.assertEqual((step.kind, step.action, step.box), ('tick', 'training-filter-idol', (770, 342, 16, 16)))
        self.assertEqual(plan.observe_popup(542, IDOL_ROW, blank()).kind, 'hold')    # not pink yet
        step = plan.observe_popup(34, IDOL_ROW, ticked((758, 330, 40, 40)))
        self.assertEqual((step.kind, step.action, plan.filtered), ('apply', 'training-filter-apply', 34))
        self.assertEqual(plan.observe_list('絞り込みON').kind, 'done')
        self.assertTrue(plan.request_restore())
        self.assertEqual(plan.observe_list('絞り込みON').kind, 'open')
        self.assertEqual(plan.observe_popup(34, [], blank()).action, 'training-filter-reset')
        self.assertEqual(plan.observe_popup(542, [], blank()).action, 'training-filter-apply')
        self.assertEqual(plan.observe_list('絞り込み').kind, 'done')
        self.assertEqual(plan.phase, 'restored')

    def test_stale_filter_is_reset_first_and_the_count_must_drop(self):
        plan = tf.FilterPlan('結華', stale=True)
        self.assertEqual(plan.observe_popup(12, [], blank()).action, 'training-filter-reset')
        self.assertEqual(plan.observe_popup(542, IDOL_ROW, blank()).kind, 'tick')
        for _ in range(tf.MAX_HOLDS):
            self.assertEqual(plan.observe_popup(542, IDOL_ROW, ticked((758, 330, 40, 40))).kind, 'hold')
        step = plan.observe_popup(542, IDOL_ROW, ticked((758, 330, 40, 40)))
        self.assertEqual((step.kind, plan.phase), ('cancel', 'failed'))

    def test_a_step_whose_click_never_ran_is_sent_once_more(self):
        on = ticked((758, 330, 40, 40))
        plan = tf.FilterPlan('結華')
        plan.observe_popup(542, IDOL_ROW, blank())
        kinds = [plan.observe_popup(542, IDOL_ROW, blank()).kind for _ in range(tf.MAX_HOLDS + 1)]
        self.assertEqual(kinds, ['hold', 'hold', 'hold', 'tick', 'hold', 'hold', 'cancel'])
        plan = tf.FilterPlan('結華')
        plan.observe_popup(542, IDOL_ROW, blank())
        self.assertEqual(plan.observe_popup(34, IDOL_ROW, on).kind, 'apply')
        kinds = [plan.observe_popup(34, IDOL_ROW, on).kind for _ in range(tf.MAX_HOLDS + 1)]
        self.assertEqual(kinds, ['hold', 'hold', 'hold', 'apply', 'hold', 'hold', 'cancel'])

    def test_list_end_turns_up_once_then_gives_up(self):
        plan = tf.FilterPlan('羽那')
        page = items(('アイドル', (189, 117, 101, 32)))
        self.assertEqual(plan.observe_popup(542, page, blank()).direction, 'down')
        for _ in range(tf.STALL_RESENDS):          # 2026-11-28: an unmoved wheel is sent again first
            self.assertEqual(plan.observe_popup(542, page, blank()).direction, 'down')
        self.assertEqual(plan.observe_popup(542, page, blank()).direction, 'up')
        for _ in range(tf.STALL_RESENDS):
            self.assertEqual(plan.observe_popup(542, page, blank()).direction, 'up')
        self.assertEqual(plan.observe_popup(542, page, blank()).kind, 'cancel')
        self.assertEqual(plan.reason, 'idol_not_found')

    def test_an_already_ticked_idol_or_changed_count_cancels(self):
        plan = tf.FilterPlan('結華')
        self.assertEqual(plan.observe_popup(542, IDOL_ROW, ticked((758, 330, 40, 40))).kind, 'cancel')
        plan = tf.FilterPlan('結華')
        plan.observe_popup(542, [], blank())
        self.assertEqual(plan.observe_popup(500, IDOL_ROW, blank()).kind, 'cancel')


class FilterRuntimeTests(unittest.TestCase):
    def setUp(self):
        from agent.core import training_custom as custom
        from agent.core import training_task as tt

        self.runtime = custom.TrainingRuntime()
        self.runtime.run = tt.TrainingRun(tt.TrainingConfig(card_id=YUIKA_SSR), mock.Mock())

    def test_planned_open_is_not_a_sent_click(self):
        run = self.runtime.run
        run.filter_plan = tf.FilterPlan('結華')
        for _ in range(tf.MAX_HOLDS + 2):
            decision, action = self.runtime._filter_step({'filter': '絞り込み'}, object(), None, None)
            self.assertEqual((decision.kind, action), ('filter_open', tf.OPEN_ACTION))
        self.assertFalse(run.finished)
        self.assertEqual(run.filter_plan.holds, 0)
        self.assertTrue(self.runtime.list_step(None, None, {'want': 'filter_open_sent'}))
        for _ in range(tf.MAX_HOLDS):
            decision, action = self.runtime._filter_step({'filter': '絞り込み'}, object(), None, None)
            self.assertEqual((decision.kind, action), ('hold', None))
        # 2026-12-24: the list reads 「絞り込み」 (no filter): the search goes on through all cards instead of stopping
        self.assertIsNone(self.runtime._filter_step({'filter': '絞り込み'}, object(), None, None))
        self.assertEqual((run.finished, run.filter_plan.phase, run.filter_plan.reason),
                         (False, 'failed', 'popup_not_shown:open_requested'))

    def test_a_filter_that_did_not_take_continues_without_it(self):
        run = self.runtime.run
        plan = run.filter_plan = tf.FilterPlan('結華')
        plan.phase = 'applying'
        for _ in range(tf.MAX_HOLDS):
            self.assertEqual(self.runtime._filter_step({'filter': '絞り込み'}, object(), None, None)[0].kind, 'hold')
        self.assertIsNone(self.runtime._filter_step({'filter': '絞り込み'}, object(), None, None))
        self.assertEqual((run.finished, plan.phase), (False, 'failed'))
        # the given-up filter shows up on the list later: リセット and filter again, once
        decision, action = self.runtime._filter_step({'filter': '絞り込みON'}, object(), None, None)
        self.assertEqual((decision.kind, action, run.filter_plan.stale), ('filter_open', tf.OPEN_ACTION, True))
        run.filter_plan.give_up('x')
        self.assertEqual(self.runtime._filter_step({'filter': '絞り込みON'}, object(), None, None)[0].kind, 'stop')
        self.assertEqual(run.outcome, 'list_filter_active')

    def test_a_failed_filter_input_gives_the_filter_up_once(self):
        run = self.runtime.run
        run.filter_plan = tf.FilterPlan('結華')
        self.assertTrue(self.runtime.filter_error(None, {'node': 'n'}))
        self.assertEqual((run.finished, run.filter_plan.phase), (False, 'failed'))
        self.assertFalse(self.runtime.filter_error(None, {'node': 'n'}))
        self.assertEqual(run.outcome, 'list_input_unverified')

    def test_the_popup_gate_stays_open_for_the_step_decided_on_this_frame(self):
        # 2026-12-24 live: deciding 決定 moved the phase to 「applying」, which closed the gate of the 決定 node itself.
        plan = self.runtime.run.filter_plan = tf.FilterPlan('結華')
        gate = lambda: self.runtime.extra_state('filter_popup_active', None, None, {})
        for count, page, kind in ((542, blank(), 'tick'), (34, ticked((758, 330, 40, 40)), 'apply')):
            self.assertEqual(plan.observe_popup(count, IDOL_ROW, page).kind, kind)
            self.assertTrue(gate(), plan.phase)
        plan.observe_list('絞り込みON')
        self.assertFalse(gate())
        plan.request_restore()
        for count, kind in ((34, 'reset'), (542, 'apply')):
            self.assertEqual(plan.observe_popup(count, [], blank()).kind, kind)
            self.assertTrue(gate(), plan.phase)

    def test_each_hold_requires_a_new_observation_even_on_an_identical_frame(self):
        run = self.runtime.run
        for reason in ('list_settling', 'order_unreadable', 'filter_popup_pending', 'filter_settling'):
            with self.subTest(reason=reason):
                run.list_frame = ('same-frame', ts.Decision('hold', reason), None)
                self.assertTrue(self.runtime.list_step(None, None, {'want': 'hold'}))
                self.assertIsNone(run.list_frame)

    def test_unsent_open_uses_fresh_list_text_without_matching_all_cards_again(self):
        self.runtime.run.filter_plan = tf.FilterPlan('結華')
        with mock.patch.object(self.runtime, 'read_order', return_value=(
                {'filter': '絞り込み'}, ts.ListOrder('level', 'desc'), [])), \
                mock.patch.object(self.runtime, 'card_index', side_effect=AssertionError('repeated card pass')):
            decision, action = self.runtime._list_decision(None, None)
        self.assertEqual((decision.kind, action), ('filter_open', tf.OPEN_ACTION))

    def test_open_confirmation_follows_the_click_and_keeps_its_screen_guard(self):
        nodes = json.loads((ROOT / 'assets/resource/base/pipeline/training.json').read_text(encoding='utf-8'))
        opened = nodes['SC.Training.Filter.Opened']
        self.assertEqual(nodes['SC.Training.Filter.Open']['next'], ['SC.Training.Filter.Opened'])
        self.assertEqual(nodes['SC.Training.Filter.Open']['all_of'][0], 'SC.Training.List.Guard')
        self.assertEqual(opened['custom_recognition_param'], {'want': 'filter_open_sent'})
        self.assertEqual(opened['next'], ['SC.Training.Filter.After'])


@unittest.skipUnless(maa_probe.maa_ready(LIST, POPUP_TOP, POPUP_IDOLS), '需要 2026-11-27 筛选弹窗原生截图、Maa与私有模板包')
class NativeFilterTests(unittest.TestCase):
    def test_samples(self):
        for frame in (POPUP_TOP, POPUP_IDOLS):
            self.assertTrue(maa_probe.NodeProbe().hits(frame, 'SC.Training.Filter.Guard'), frame)
        self.assertFalse(maa_probe.NodeProbe().hits(LIST, 'SC.Training.Filter.Guard'))
        found = tf.checkbox_for(maa_probe.ocr_items(POPUP_IDOLS, tf.CONTENT), '結華')
        self.assertEqual(found, ('found', (758, 330, 40, 40)))
        self.assertEqual(tf.pink_ratio(maa_probe.rgb(POPUP_IDOLS), found[1]), 0.0)
        self.assertGreater(tf.pink_ratio(maa_probe.rgb(POPUP_TOP), (176, 152, 40, 40)), tf.PINK_TICKED)

    def test_replay_opens_the_filter_scrolls_and_ticks_the_idol(self):
        root = ROOT / 'dev_assets/private/run_logs/_unittest_training_filter'
        shutil.rmtree(root, ignore_errors=True)
        self.addCleanup(shutil.rmtree, root, True)
        task = {'name': 'Training', 'option': {'训练卡': YUIKA_SSR}}
        summary = launcher.run({'preset': None, 'tasks': [task], 'task_timeout_s': 30},
            offline_steps=[(ROOT / f, 'click') for f in (LIST, POPUP_TOP, POPUP_IDOLS)], simulate_input=True,
            policy={'live_input_enabled': False}, summary_path=False, save_diagnostics=False,
            task_options={'training': {'log_root': root, 'now': lambda: dt.datetime(2026, 11, 28, tzinfo=dt.timezone.utc)}})
        result, = summary['tasks']
        self.assertEqual(result['simulated_actions'][:3],
                         ['training-filter-open', 'training-filter-scroll-down', 'training-filter-idol'], result)

    def replay_filter(self, after):
        from PIL import Image

        folder = 'dev_assets/private/run_logs/_unittest_training_filter_apply/'
        root = ROOT / folder
        shutil.rmtree(root, ignore_errors=True)
        self.addCleanup(shutil.rmtree, root, True)
        root.mkdir(parents=True)
        # the ticked popup: the pink tick of the other native sample on 結華's box, count 542 -> 42
        page = Image.open(ROOT / POPUP_IDOLS).convert('RGB')
        page.paste(Image.open(ROOT / POPUP_TOP).convert('RGB').crop((176, 152, 216, 192)), (758, 330))
        page.paste(page.getpixel((1052, 60)), (1056, 44, 1079, 80))
        page.save(root / 'ticked.png')
        frames = (LIST, POPUP_TOP, POPUP_IDOLS, folder + 'ticked.png', after)
        summary = launcher.run({'preset': None, 'tasks': [{'name': 'Training', 'option': {'训练卡': YUIKA_SSR}}],
                                'task_timeout_s': 90},
            offline_steps=[(ROOT / f, 'click') for f in frames], simulate_input=True,
            policy={'live_input_enabled': False}, summary_path=False, save_diagnostics=False,
            task_options={'training': {'log_root': root, 'now': lambda: dt.datetime(2026, 12, 24, tzinfo=dt.timezone.utc)}})
        result, = summary['tasks']
        self.assertEqual(result['simulated_spends'], [])
        return result

    def test_replay_confirms_the_ticked_idol(self):
        if not maa_probe.maa_ready(FILTER_ON):
            self.skipTest('需要筛选开启的回放帧')
        result = self.replay_filter(FILTER_ON)
        self.assertEqual(result['simulated_actions'][:4], ['training-filter-open', 'training-filter-scroll-down',
                                                           'training-filter-idol', 'training-filter-apply'], result)

    def test_replay_searches_all_cards_when_the_filter_did_not_take(self):
        from agent.core.training_custom import TrainingRuntime

        root = ROOT / 'dev_assets/private/run_logs/_unittest_training_filter_off'
        shutil.rmtree(root, ignore_errors=True)
        self.addCleanup(shutil.rmtree, root, True)
        plan, original = tf.FilterPlan('結華'), TrainingRuntime.started
        plan.phase = 'applying'          # 決定 was tapped; the list still reads 「絞り込み」

        def started(runtime, run):
            original(runtime, run)
            run.filter_plan, run.filter_open_sent = plan, True

        with mock.patch.object(TrainingRuntime, 'started', started):
            summary = launcher.run({'preset': None, 'tasks': [{'name': 'Training', 'option': {'训练卡': YUIKA_SSR}}],
                                    'task_timeout_s': 90},
                offline_steps=[(ROOT / LIST, 'click'), (ROOT / LIST, 'click')], simulate_input=True,
                policy={'live_input_enabled': False}, summary_path=False, save_diagnostics=False,
                task_options={'training': {'log_root': root,
                                           'now': lambda: dt.datetime(2026, 12, 24, tzinfo=dt.timezone.utc)}})
        result, = summary['tasks']
        self.assertEqual((plan.phase, plan.reason[:13]), ('failed', 'filter_not_on'), result)
        self.assertIn(result['simulated_actions'][0], ('training-list-direction-toggle', 'training-list-sort-open',
                                                       'training-list-scroll-down'), result)
        self.assertEqual(result['simulated_spends'], [])

    def test_finished_training_leaves_the_list_after_filter_restore(self):
        from agent.core.training_custom import TrainingRuntime
        from tests.test_daily_b5_tasks import HOME, IDOL

        if not maa_probe.maa_ready(FILTER_ON, HOME, IDOL):
            self.skipTest('需要筛选开启、アイドル和首页的回放帧')

        # Four captures include task entry. The filter-on frame must still be observed by the main loop.
        cases = (
            ('restoring', [(FILTER_ON, 4), (LIST, 'click')], 'restored', range(1, 5)),
            ('restore_failed', [(FILTER_ON, 'click')], 'restore_failed', (0,)),
        )
        for phase, list_frames, expected, allowed_holds in cases:
            with self.subTest(phase=phase):
                filter_plan = tf.FilterPlan('結華')
                filter_plan.phase = phase

                def started(_runtime, run):
                    run.filter_plan = filter_plan
                    run.finish('trained')

                frames = list_frames + [(IDOL, 'click'), (HOME, 'click')]
                with mock.patch.object(TrainingRuntime, 'started', started):
                    summary = launcher.run({'preset': None, 'tasks': [{'name': 'Training'}], 'task_timeout_s': 30},
                        offline_steps=[(ROOT / frame, advance) for frame, advance in frames], simulate_input=True,
                        policy={'live_input_enabled': False}, summary_path=False, save_diagnostics=False)

                result, = summary['tasks']
                self.assertEqual(result['status'], 'succeeded', result)
                self.assertEqual(result['simulated_actions'], ['nav-back', 'nav-back'])
                self.assertEqual(result['simulated_spends'], [])
                self.assertEqual(filter_plan.phase, expected)
                trace = result['node_trace']
                self.assertIn('SC.Training.Leave', trace)
                self.assertEqual(trace[-1], 'SC.Training.FinishClean')
                self.assertIn(trace.count('SC.Training.List.Hold'), allowed_holds, trace)


if __name__ == '__main__':
    unittest.main()
