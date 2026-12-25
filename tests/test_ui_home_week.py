"""主页「本周」and 生日, the shared notice rows and the one-open folds: pure helpers, run in node. Offline."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRELUDE = """
import './tests/fixtures/ui/fake_dom.mjs';
globalThis.HTMLElement ||= class {}; globalThis.customElements ||= { define() {}, get() { return null; } };
const W = await import('./ui/components/week-log.js');
const B = await import('./ui/components/idol-birthdays.js');
const N = await import('./ui/components/notice-card.js');
const C = await import('./ui/components/common.js');
const print = (x) => console.log(JSON.stringify(x));
"""


def node(body):
    result = subprocess.run(["node", "--input-type=module", "-e", PRELUDE + body], cwd=ROOT, capture_output=True, text=True,
                            encoding="utf-8", timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


@unittest.skipUnless(shutil.which("node"), "node is required")
class HomeWeekTests(unittest.TestCase):
    def test_week_starts_on_sunday_at_0500_jst(self):
        out = node("print([W.weekDates(new Date('2026-12-24T12:00:00+09:00')), W.weekDates(new Date('2026-12-20T04:59:00+09:00'))[0],"
                   " W.weekDates(new Date('2026-12-20T05:00:00+09:00'))[0]]);")
        self.assertEqual(out[0], [f"2026-12-{d}" for d in range(20, 27)])
        self.assertEqual(out[1:], ["2026-12-13", "2026-12-20"])

    def test_marks_keep_earlier_days_after_the_host_forgets_their_runs(self):
        out = node("""
const log = W.cleanWeekLog({ days: { '2026-12-21': 'd', '2026-12-22': 'w', bad: 'd', '2026-12-23': 'x' } });
const now = new Date('2026-12-24T12:00:00+09:00');
const open = W.weekMarks([], log, now), done = W.weekMarks([], log, now, 'd');
print({ open: open.marks, done: done.marks, saved: done.log.days });""")
        self.assertEqual(out["open"], ["-", "d", "w", "-", "n", "f", "f"])
        self.assertEqual(out["done"][4], "d")
        self.assertEqual(out["saved"], {"2026-12-21": "d", "2026-12-22": "w", "2026-12-24": "d"})

    def test_a_produce_is_counted_once_and_only_this_week(self):
        out = node("""
const now = new Date('2026-12-24T12:00:00+09:00'), old = new Date('2026-12-16T12:00:00+09:00');
let log = W.addProduced(W.cleanWeekLog(null), { key: 'a', idol: '樋口円香', rank: 'A' }, now);
log = W.addProduced(log, { key: 'a' }, now); log = W.addProduced(log, { key: 'b' }, old); log = W.addProduced(log, {}, now);
print([log.produced.length, W.producedThisWeek(log, now).map((p) => p.idol)]);""")
        self.assertEqual(out, [2, ["樋口円香"]])

    def test_every_idol_has_a_valid_birthday_and_the_next_one_wraps_the_year(self):
        out = node("""
print({ days: Object.values(B.BIRTHDAYS), eve: B.nextBirthday(new Date('2026-12-24T12:00:00+09:00')),
  end: B.nextBirthday(new Date('2026-12-31T12:00:00+09:00')), text: [0, 1, 5].map(B.daysLeft) });""")
        self.assertEqual(len(out["days"]), 28)
        self.assertIn("大崎甘奈", json.dumps(out["eve"], ensure_ascii=False))
        self.assertIn("大崎甜花", json.dumps(out["eve"], ensure_ascii=False))
        self.assertTrue(out["end"])
        self.assertEqual(out["text"], ["今天", "明天", "5 天后"])

    def test_notice_rows_carry_one_action(self):
        out = node("""
const went = [], actions = { setTab: (t) => went.push(['tab', t]), openTask: (t) => went.push(['task', t]), ackStatus: (a) => went.push(['ack', a]), addTask: (t) => went.push(['add', t]) };
const rows = [{ key: 'task:Shop', tone: 'danger', text: 'x', task: 'Shop' }, { key: 'run:1', tone: 'info', text: 'y', ack: 'r1' }, { key: 'cards', text: 'z', tab: 'resources' },
  { key: 'event:1', text: 'e', event: { task: 'Fes', action: 'add' } }, { key: 'plain', text: 'p' }].map((x) => N.noticeRow(x, actions));
rows.forEach((r) => r.action?.onclick());
N.noticeRow({ key: 'event:1', text: 'e', event: { task: 'Fes', action: 'add' } }, actions, true).action.onclick();
print({ kinds: rows.map((r) => r.kind), last: rows[4].action, went });""")
        self.assertEqual(out["kinds"][:2], ["失败", "核对"])
        self.assertEqual(out["kinds"][3], "活动")
        self.assertIsNone(out["last"])
        self.assertEqual(out["went"], [["task", "Shop"], ["ack", "r1"], ["tab", "resources"], ["add", "Fes"]])   # nothing during a run

    def test_only_the_first_open_fold_stays_open(self):
        out = node("""
const fold = (open) => { const el = document.createElement('details'); el.dataset.fold = 'x'; if (open) el.setAttribute('open', ''); return el; };
const folds = C.oneOpen([fold(false), fold(true), fold(true), document.createElement('p')], 'demo');
print(folds.map((f) => [f.getAttribute('open') !== null, f.getAttribute('name')]));""")
        self.assertEqual(out, [[False, "fold-demo"], [True, "fold-demo"], [False, "fold-demo"], [False, None]])


if __name__ == "__main__":
    unittest.main()
