"""2026-11-27 user: Training uses the chosen ticket (Bronze/Silver/Gold) x count. Real Maa offline replay of the live
samples (鈴木羽那 Lv1, top layout; every dialog was cancelled, nothing spent)."""
import datetime as dt
import json
import shutil
import unittest
from pathlib import Path

from agent.core import training_task as tt
from tests import maa_probe
from tests import test_daily_b5_tasks as b5
from tools import run_tasks as launcher

ROOT = Path(__file__).resolve().parents[1]
S = 'dev_assets/private/training-tickets-20261127/'
LIST = S + 'list-still-115314305921Z.png'
ZERO = S + 'detail-top-zero.png'
SILVER1, SILVER2, GOLD1, MIXED = (S + f'detail-{n}.png' for n in ('silver1', 'silver2', 'gold1', 'silver2-gold1'))
C_SILVER1, C_SILVER2, C_GOLD1, C_MIXED = (S + f'confirm-{n}.png' for n in ('silver1', 'silver2', 'gold1', 'silver2-gold1'))
HANA = '鈴木羽那'


class TicketRulesTests(unittest.TestCase):
    def test_config_accepts_bronze_silver_gold_and_counts_1_to_10(self):
        for ticket in ('basic_bronze', 'silver', 'gold'):
            for quantity in (1, 2, 10):
                config = tt.TrainingConfig.from_params({'ticket': ticket, 'quantity': quantity})
                self.assertEqual((config.ticket, config.quantity), (ticket, quantity))
        for bad in ({'ticket': 'platinum'}, {'ticket': 'lv50'}, {'quantity': 0}, {'quantity': 11}, {'quantity': '2'}):
            with self.assertRaises(ValueError):
                tt.TrainingConfig.from_params(bad)

    def test_rows_by_layout_and_hidden_rows(self):
        self.assertEqual([tt.ticket_row(t, 'top') for t in ('basic_bronze', 'silver', 'gold')], [0, 1, 2])
        self.assertEqual([tt.ticket_row(t, 'lv50') for t in ('basic_bronze', 'silver', 'gold')], [1, 2, None])

    def test_preview_binds_count_other_rows_and_exp(self):
        config = tt.TrainingConfig.from_params({'ticket': 'silver', 'quantity': 2})
        base = {'inventory': 11655, 'level': 1, 'remaining_exp': 50}
        ok = {'inventory': 11655, 'level': 1, 'exp_gain': 500, 'layout': 'top'}
        self.assertEqual(tt.preview_reasons(config, base, ok, {0: 0, 1: 2, 2: 0}), [])
        self.assertIn('other_ticket_selected', tt.preview_reasons(config, base, dict(ok, exp_gain=1500), {0: 0, 1: 2, 2: 1}))
        self.assertEqual(tt.preview_reasons(config, base, dict(ok, exp_gain=250), {0: 0, 1: 1, 2: 0}),
                         ['count_1_not_2', 'exp_gain_250'])
        self.assertEqual(tt.after_reasons(base, {'inventory': 11653, 'level': 6, 'remaining_exp': 50}, 2), [])
        self.assertEqual(tt.after_reasons(base, {'inventory': 11654, 'level': 6, 'remaining_exp': 50}, 2),
                         ['inventory_not_minus_2'])


@unittest.skipUnless(maa_probe.maa_ready(LIST, ZERO, SILVER1, SILVER2, GOLD1, MIXED, C_SILVER1, C_SILVER2, C_GOLD1, C_MIXED),
                     '需要 2026-11-27 训练券原生截图、Maa与私有模板包')
class NativeTicketReplayTests(unittest.TestCase):
    def setUp(self):
        self.root = ROOT / 'dev_assets/private/run_logs' / ('_unittest_tickets_' + self.id().rsplit('.', 1)[-1])
        shutil.rmtree(self.root, ignore_errors=True)
        self.addCleanup(shutil.rmtree, self.root, True)

    def replay(self, ticket, quantity, frames):
        task = {'name': 'Training', 'option': {'训练券': ticket, '训练数量': str(quantity)}}
        summary = launcher.run({'preset': None, 'tasks': [task], 'task_timeout_s': 30, 'allow_spend': ['training-start']},
            offline_steps=[(ROOT / f, 'click') for f in frames], simulate_input=True,
            policy={'live_input_enabled': False}, summary_path=False, save_diagnostics=False,
            task_options={'training': {'log_root': self.root, 'now': lambda: dt.datetime(2026, 11, 27, tzinfo=dt.timezone.utc)}})
        result, = summary['tasks']
        report, = [r for r in result['reports'] if r['kind'] == 'training']
        log = self.root / 'training-2026-11-27.jsonl'
        events = [json.loads(line) for line in log.read_text(encoding='utf-8').splitlines()] if log.exists() else []
        return result, report, events

    def test_silver_x2_taps_the_silver_row_twice_and_starts_with_the_bound_intent(self):
        result, report, events = self.replay('シルバートレーニングチケット', 2, [LIST, ZERO, SILVER1, SILVER2, C_SILVER2])
        self.assertEqual(result['simulated_actions'][:5], ['training-list-slot-r1c1', 'training-bronze-plus',
                                                           'training-bronze-plus', 'training-submit', 'training-start'],
                         report)
        self.assertEqual(result['simulated_spends'], [['training-start', 'sent']])
        intent, = [e for e in events if e['event'] == 'intent']
        self.assertEqual((intent['ticket'], intent['quantity'], intent['inventory'], intent['ticket_layout']),
                         ('silver', 2, 11655, 'top'))
        self.assertIn(HANA, intent['card'])

    def test_silver_x1_confirms_its_low_score_count(self):
        # 2026-11-28 live: this dialog's 「x1」 reads exactly but at 0.928; the first live run cancelled on it.
        result, report, events = self.replay('シルバートレーニングチケット', 1, [LIST, ZERO, SILVER1, C_SILVER1])
        self.assertEqual(result['simulated_actions'][:4], ['training-list-slot-r1c1', 'training-bronze-plus',
                                                           'training-submit', 'training-start'], report)
        intent, = [e for e in events if e['event'] == 'intent']
        self.assertEqual((intent['ticket'], intent['quantity']), ('silver', 1))

    def test_gold_x1_taps_the_third_row(self):
        result, report, events = self.replay('ゴールドトレーニングチケット', 1, [LIST, ZERO, GOLD1, C_GOLD1])
        self.assertEqual(result['simulated_actions'][:4], ['training-list-slot-r1c1', 'training-ticket-plus-row3',
                                                           'training-submit', 'training-start'], report)
        intent, = [e for e in events if e['event'] == 'intent']
        self.assertEqual((intent['ticket'], intent['quantity'], intent['inventory']), ('gold', 1, 4926))

    def test_two_materials_in_the_dialog_are_cancelled_never_started(self):
        result, report, events = self.replay('シルバートレーニングチケット', 2, [LIST, ZERO, SILVER1, SILVER2, C_MIXED, SILVER2])
        self.assertNotIn('training-start', result['simulated_actions'], report)
        self.assertIn('training-confirm-cancel', result['simulated_actions'], report)
        self.assertEqual(result['simulated_spends'], [])
        self.assertEqual(report['outcome'], 'confirm_mismatch')
        self.assertFalse([e for e in events if e['event'] == 'intent'])

    def test_a_preview_with_another_ticket_added_never_opens_the_dialog(self):
        result, report, _ = self.replay('シルバートレーニングチケット', 2,
                                         [LIST, ZERO, SILVER1, MIXED, LIST, b5.IDOL, b5.HOME])
        self.assertNotIn('training-submit', result['simulated_actions'], report)
        self.assertEqual(report['outcome'], 'baseline_mismatch')

    def test_confirm_icon_templates_tell_the_tickets_apart(self):
        probe = maa_probe.NodeProbe()
        for frame, yes in ((C_SILVER1, 'Silver'), (C_SILVER2, 'Silver'), (C_GOLD1, 'Gold')):
            for name in ('Bronze', 'Silver', 'Gold'):
                self.assertEqual(probe.hits(frame, f'SC.Training.Anchor.Confirm.{name}Ticket'), name == yes, (frame, name))
        for name in ('Bronze', 'Silver', 'Gold'):
            self.assertFalse(probe.hits(C_MIXED, f'SC.Training.Anchor.Confirm.{name}Ticket'), name)
        self.assertTrue(probe.hits(SILVER2, 'SC.Training.Selected.Guard'))
        self.assertTrue(probe.hits(ZERO, 'SC.Training.Detail.Top.Guard'))


if __name__ == '__main__':
    unittest.main()
