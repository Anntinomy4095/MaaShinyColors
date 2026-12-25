"""W.I.N.G. / Halo / 283 Stage as rows of the 任务 list and 定时: the ticked rows run in list order, each
Produce row as a run of its own (ui/components/own-runs.js); saved entries start their own choice of rows while the program is
open (ui/components/schedule.js). Offline: the page logic and runChain of app.js with a fake bridge; nothing starts a real run
or touches the game."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRELUDE = """
import './tests/fixtures/ui/fake_dom.mjs';
globalThis.HTMLElement ||= class {}; globalThis.customElements ||= { define() {}, get() { return null; } }; globalThis.window ||= {}; globalThis.requestAnimationFrame ||= () => {};
import { readFileSync } from 'node:fs';
const C = await import('./ui/components/schedule.js');
const L = await import('./ui/components/own-runs.js');
const S = await import('./ui/components/store.js');
const D = await import('./ui/components/display.js');
const schema = JSON.parse(readFileSync('ui/fixtures/schema.json', 'utf8'));
const annotations = JSON.parse(readFileSync('ui/annotations.json', 'utf8'));
const profile = S.applyTaskPlacement(S.sanitizeProfile(schema, { schema_version: 1 }, 'daily'), D.taskPlacement(annotations, schema));
const key = (n, k) => n?.dataset?.focusKey === k ? n : (n?.childNodes || []).reduce((a, c) => a || key(c, k), null);
const at = (h, m = 0, s = 0) => new Date(2026, 11, 25, h, m, s).getTime();
const HOUR = 3600e3, ALL = [1, 2, 3, 4, 5, 6, 7];          // 2026-12-25 is a Friday (周五)
const entry = (id, time, more = {}) => C.entriesOf({ schedule: [{ id, on: true, time, days: ALL, tasks: ['Shop'], since: 1, ...more }] })[0];
// the page with exactly these rows ticked, in this order; `own` = the 局数 of the Produce rows
const list = (names, { runs = {}, option = {}, removed = null, ...more } = {}) => ({ schema, annotations, prefs: {}, runs: [], run: { active: false }, taskStatus: {}, expanded: [],
  profile: { ...profile, removed_tasks: removed || profile.removed_tasks.filter((n) => !names.includes(n)),
    tasks: [...names.map((n) => profile.tasks.find((t) => t.name === n)), ...profile.tasks.filter((t) => !names.includes(t.name))].map((t) => ({ ...t, enabled: names.includes(t.name),
      option: { ...t.option, ...(runs[t.name] ? { 培育局数: String(runs[t.name]) } : {}), ...(t.name === 'AutoProduce' ? option : {}) } })) }, ...more });
const ticked = (s) => s && s.profile.tasks.filter((t) => t.enabled).map((t) => t.name);
// one look every `step` ms; app.js notes a start before it runs, a miss when it is given up
const run = (entries, from, to, { log = {}, busy = () => null, clicks = () => 0, step = 5000, onStart = () => {} } = {}) => {
  let memory = null; const acts = [];
  for (let now = from; now <= to; now += step) {
    const out = C.scheduleStep(memory, { entries, log, now, busy: (e) => busy(now, e), clicks: clicks(now) });
    memory = out.memory;
    const clock = new Date(now).toTimeString().slice(0, 8);
    for (const m of out.missed) { acts.push(['missed', m.entry.id, clock, m.reason]); log[m.entry.id] = { ...log[m.entry.id], done: m.at }; }
    if (out.act) acts.push([out.act, out.start?.entry.id ?? null, clock]);
    if (out.act === 'start') { log[out.start.entry.id] = { ...log[out.start.entry.id], done: out.start.at }; onStart(now, out.start.entry); }
  }
  return acts;
};
"""


@unittest.skipUnless(shutil.which("node"), "node not installed")
class ScheduleTests(unittest.TestCase):
    def run_node(self, body):
        result = subprocess.run(["node", "--input-type=module", "-e", PRELUDE + body], cwd=ROOT, capture_output=True,
                                text=True, encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_starts_once_a_day_after_a_countdown(self):
        out = self.run_node("""
const nine = () => [entry('a', '09:00')];
console.log(JSON.stringify({ day: run(nine(), at(8, 59), at(23, 59), { step: 30000 }), off: run([entry('a', '09:00', { on: false })], at(8, 59), at(9, 5)),
  nothing: run([entry('a', '09:00', { tasks: [] })], at(8, 59), at(9, 5)),
  weekend: run([entry('a', '09:00', { days: [6, 7] })], at(8, 59), at(9, 5)),
  two_days: run(nine(), at(8, 59), at(8, 59) + 26 * HOUR, { step: 60000 }).filter((a) => a[0] === 'start').length,
  skipped: run(nine(), at(8, 59), at(12), { step: 30000, log: { a: { skip: at(9) } } }) }));
""")
        self.assertEqual(out["day"], [["countdown", "a", "09:00:00"], ["start", "a", "09:00:30"]])
        self.assertEqual((out["off"], out["nothing"], out["weekend"], out["skipped"]), ([], [], [], []))
        self.assertEqual(out["two_days"], 2)

    def test_catches_up_the_same_day_but_not_before_it_was_set(self):
        out = self.run_node("""
console.log(JSON.stringify({ opened_late: run([entry('a', '09:00')], at(14), at(14, 1)).map((a) => a[0]),
  set_later: run([entry('a', '09:00', { since: at(13) })], at(14), at(14, 1)),
  next_day: run([entry('a', '09:00')], at(1) + 24 * HOUR, at(1, 1) + 24 * HOUR),
  over_midnight: run([entry('a', '23:30')], at(1) + 24 * HOUR, at(1, 1) + 24 * HOUR).map((a) => a[0]) }));
""")
        self.assertEqual(out["opened_late"], ["countdown", "start"])
        self.assertEqual((out["set_later"], out["next_day"]), ([], []))
        self.assertEqual(out["over_midnight"], ["countdown", "start"])     # 23:30 keeps at least three hours

    def test_waits_queues_and_gives_up_when_the_day_is_over(self):
        out = self.run_node("""
let until = 0;                       // the first run takes 40 minutes
const both = [entry('a', '09:00'), entry('b', '09:10')], one = (more) => [entry('a', '09:00', more)];
console.log(JSON.stringify({
  queue: run(both, at(8, 59), at(11), { busy: (t) => t < until ? '任务运行中' : null, onStart: (t, e) => { if (e.id === 'a') until = t + 40 * 60000; } }),
  given_up: run(one(), at(23), at(1) + 24 * HOUR, { step: 60000, busy: () => '桌面已锁定' }),
  blocked_one: run(both, at(9, 15), at(9, 16), { busy: (t, e) => e.id === 'a' ? '未选择 P 偶像' : null }),
  played: run(one(), at(8, 59), at(12), { clicks: (t) => Math.floor(Math.min(t, at(9, 5)) / 60000) }),
  clicked_in_countdown: run(one(), at(8, 59), at(12), { clicks: (t) => t >= at(9, 0, 10) ? 1 : 0 }).map((a) => a[0]) }));
""")
        self.assertEqual(out["queue"], [["countdown", "a", "09:00:00"], ["start", "a", "09:00:30"],
                                        ["countdown", "b", "09:40:30"], ["start", "b", "09:41:00"]])
        self.assertEqual(out["given_up"], [["missed", "a", "00:01:00", "桌面已锁定"]])
        self.assertEqual([a[:2] for a in out["blocked_one"]], [["countdown", "b"], ["start", "b"]])
        self.assertEqual(out["played"], [["countdown", "a", "09:08:00"], ["start", "a", "09:08:30"]])
        self.assertEqual(out["clicked_in_countdown"], ["countdown", "hold", "countdown", "start"])

    def test_next_start_and_its_text(self):
        out = self.run_node("""
const now = at(12), a = entry('a', '09:00'), b = entry('b', '14:00', { days: [6, 7], tasks: ['Stage283Run', 'WingRun'] }), page = list(['WingRun', 'Training', 'Stage283Run']);
const next = (list, log = {}) => { const n = C.nextOf(list, log, now); return n && [n.entry.id, C.whenText(n.at, now), C.entryLabel(page, n.entry)]; };
const done = { a: { done: at(9) } }, skip = { ...done, b: { skip: at(14) + 24 * HOUR } };
console.log(JSON.stringify({ tomorrow: next([a, b], done), weekend: next([b]), after_skip: next([b], skip), none: next([entry('a', '09:00', { on: false })]),
  days: [ALL, [1, 2, 3, 4, 5], [6, 7], [1, 3], []].map(C.daysLabel),
  last: [C.lastResult({ last: { at: at(9), outcome: 'succeeded' } }, now).text, C.lastResult({ last: { at: at(9), outcome: 'running' } }, now, false).text, C.lastResult(null, now)] }));
""")
        self.assertEqual(out["tomorrow"], ["a", "明天 09:00", "商店"])
        self.assertEqual(out["weekend"], ["b", "明天 14:00", "W.I.N.G.、283 Stage"])
        self.assertEqual(out["after_skip"][1], "周日 14:00")
        self.assertIsNone(out["none"])
        self.assertEqual(out["days"], ["每天", "工作日", "周末", "周一、三", "未选星期"])
        self.assertEqual(out["last"], ["09:00 完成", "09:00 已开始", None])

    def test_an_entry_runs_its_own_tasks_again_on_the_same_day(self):
        # user 2026-12-25: a task that is already done today still runs at the set time; only what finished after that
        # time (the start had to wait, or the program was opened later) is not repeated
        out = self.run_node("""
const now = new Date(at(12)), day = S.gameDay(now), rec = (name, status) => ({ started_at: now.toISOString(), finished_at: now.toISOString(), tasks: [{ name, status }] });
const all = ['Shop', 'WingRun', 'Training'], e = entry('a', '09:00', { tasks: ['Training', 'WingRun', 'Shop'] });
const names = (runs, more = {}) => C.entryNames({ ...list(all), runs, ...more }, e, at(9), now);
const early = { started_at: new Date(at(8)).toISOString(), finished_at: new Date(at(8, 30)).toISOString(), tasks: all.map((name) => ({ name, status: 'succeeded' })) };
const base = list(['Shop'], { removed: ['Startup', 'Training'] });
console.log(JSON.stringify({ all: names([]), early: names([early]), done: names([rec('Shop', 'succeeded')]), unsure: names([rec('Training', 'uncertain')]),
  checked: names([rec('Training', 'uncertain')], { acks: { day, tasks: ['Training'] } }), produce_again: names([], { ownRuns: [rec('WingRun', 'succeeded')] }),
  only_startup: C.entryNames(list(all), entry('b', '09:00', { tasks: ['Startup'] }), at(9), now),
  run: ticked(C.scheduledState(L.withNames(base, ['Training']), { reads: false })),
  moved: L.withNames({ ...base, presetEdits: { daily: { tasks: [{ name: 'Training', option: { 训练数量: '3' } }], removed_tasks: [] } } }, ['Training']).profile.tasks.find((t) => t.name === 'Training').option.训练数量,
  removed: C.scheduledState(L.withNames(base, ['Training'])).profile.removed_tasks }));
""")
        self.assertEqual(out["all"], ["Shop", "WingRun", "Training"])        # in list order
        self.assertEqual(out["early"], out["all"])
        self.assertEqual(out["done"], ["WingRun", "Training"])
        self.assertEqual(out["unsure"], ["Shop", "WingRun"])
        self.assertEqual(out["checked"], out["all"])
        self.assertEqual(out["produce_again"], out["all"])
        self.assertEqual(out["only_startup"], [])
        self.assertEqual(sorted(out["run"]), ["Startup", "Training"])
        self.assertEqual(out["moved"], "3")                                 # settings of the 方案 that has the task
        self.assertEqual(out["removed"], [])

    def test_a_start_with_nothing_left_says_why(self):
        # 2026-12-25 live: 22:10 came, nothing was left to run, and nothing was shown
        out = self.run_node("""
const now = new Date(at(12)), rec = (name, status) => ({ started_at: now.toISOString(), finished_at: now.toISOString(), tasks: [{ name, status }] });
const idle = (tasks, runs) => { const s = { ...list(['Shop', 'Training']), runs }, e = entry('a', '09:00', { tasks });
  return [C.entryNames(s, e, at(9), now).length, C.idleResult(s, e, at(9), now)]; };
const done = idle(['Shop', 'Training'], [rec('Shop', 'succeeded'), rec('Training', 'succeeded')]);
console.log(JSON.stringify({ done, unsure: idle(['Shop', 'Training'], [rec('Shop', 'succeeded'), rec('Training', 'uncertain')]),
  none: idle(['Startup'], []), text: C.lastResult({ last: { at: at(9), ...done[1] } }, at(12)).text }));
""")
        self.assertEqual(out["done"], [0, {"outcome": "done", "reason": None}])
        self.assertEqual(out["unsure"], [0, {"outcome": "refused", "reason": "训练结果待核对"}])
        self.assertEqual(out["none"], [0, {"outcome": "refused", "reason": "没有可运行的任务"}])
        self.assertEqual(out["text"], "09:00 已完成，未重复运行")
        app = (ROOT / "ui/app.js").read_text(encoding="utf-8")
        self.assertIn("已完成，未重复运行`", app[app.index("const clockStep"):app.index("setInterval(clockStep")])

    def test_a_developer_task_never_joins_a_live_run(self):
        # 周常检查 in a saved entry refused the whole run
        out = self.run_node("""
const names = ['PresentClaim', 'Shop', 'WeeklyCheck'], e = entry('a', '09:00', { tasks: names }), now = new Date(at(9));
const s = (runMode) => ({ ...list(names), prefs: { developer: true }, runMode });
const view = (x) => ({ entry: C.entryNames(x, e, at(9), now), offered: C.scheduleTasks(x).includes('WeeklyCheck'), label: C.entryLabel(x, e),
  start: ticked(D.dailyRunState(x)), only: ticked(D.singleTaskState(x, 'WeeklyCheck')) });
console.log(JSON.stringify({ live: view(s('supervised_daily')), read: view(s('read_only')) }));
""")
        live, read = out["live"], out["read"]
        for view in (live, read):   # a timed start is live, whatever run mode 开始 uses
            self.assertEqual(view["entry"], ["PresentClaim", "Shop"])
            self.assertFalse(view["offered"])
            self.assertEqual(view["label"], "礼物箱、商店")
        self.assertNotIn("WeeklyCheck", live["start"])
        self.assertIsNone(live["only"])
        self.assertIn("WeeklyCheck", read["start"])
        self.assertEqual(read["only"], ["WeeklyCheck"])

    def test_home_runs_chosen_tasks_again(self):
        out = self.run_node("""
const H = await import('./ui/components/home-panel.js');
const now = new Date(at(12)), stamp = new Date(at(10)).toISOString();
const runs = [{ id: 'r', mode: 'supervised_daily', started_at: stamp, finished_at: stamp, outcome: 'succeeded', tasks: ['Shop', 'Training'].map((name) => ({ name, status: 'succeeded' })) }];
const home = (names) => { const m = H.todayModel({ ...list(names), runs, bridgeKind: 'mock' }, now); return [m.state, m.done, m.total]; };
console.log(JSON.stringify({ off: home([]), again: home(['Shop']) }));
""")
        self.assertEqual(out["off"], ["done", 2, 2])        # all unticked by themselves: 「再次运行」
        self.assertEqual(out["again"][0], "ready")          # ticked again: 「开始日常」
        app = (ROOT / "ui/app.js").read_text(encoding="utf-8")
        self.assertIn("openRerun(store.get(), (names) => actions.startAll(names))", app)   # same checks as 开始

    def test_the_rows_run_in_list_order(self):
        out = self.run_node("""
const mixed = list(['Startup', 'Shop', 'Stage283Run', 'Training', 'WingRun'], { runs: { Stage283Run: 2 } });
const plan = L.ownRunState(mixed, { kind: 'wing', runs: 3 }).profile.tasks.filter((t) => t.enabled).map((t) => [t.name, t.option.Produce次数, t.option.Produce剧本]);
const late = (names) => D.startBlockers(list(names, { option: { Produce报酬后OK: 'No' } })).filter((x) => x.errors.some((e) => e.startsWith('后面'))).map((x) => x.name);
const when = new Date(at(12)).toISOString(), own = L.addOwnRun([], 'WingRun', { startedAt: when, outcome: 'succeeded' });
const ticks = await import('./ui/components/day-ticks.js');
const page = { ...mixed, ownRuns: own };
console.log(JSON.stringify({ legs: L.runLegs(mixed), plan, late: [late(['WingRun', 'Shop']), late(['Shop', 'WingRun'])], daily: ticked(D.dailyRunState(mixed, { reads: false })),
  config: S.profileToRunConfig(schema, mixed.profile).tasks.map((t) => t.name).filter(L.isOwnRun),
  offered: schema.tasks.map((t) => t.name).filter((n) => L.isOwnRun(n) && profile.removed_tasks.includes(n)),
  after: ticked({ profile: ticks.untickDone(page.profile, L.dayRuns(page), S.gameDay(new Date(at(12))), ticks.emptyTicks()).profile }) }));
""")
        self.assertEqual(out["legs"], [{"kind": "daily", "names": ["Startup", "Shop"]}, {"name": "Stage283Run", "kind": "stage283", "runs": 2},
                                       {"kind": "daily", "names": ["Training"]}, {"name": "WingRun", "kind": "wing", "runs": 1}])
        self.assertEqual(out["plan"], [["AutoProduce", "3", "W.I.N.G."]])
        self.assertEqual(out["late"], [["WingRun"], []])
        self.assertEqual(out["daily"], ["Startup", "Shop", "Training"])
        self.assertEqual(out["config"], [])                                 # never part of a daily run config
        self.assertEqual(out["offered"], ["WingRun", "HaloRun", "Stage283Run"])     # 「添加任务」
        self.assertEqual(out["after"], ["Startup", "Shop", "Stage283Run", "Training"])   # unticked once done, like the others

    def chain(self, call, outcomes, after_run="none", refuse=None):
        """runChain of app.js with fake starts: what was started, in order, and how it ended."""
        app = (ROOT / "ui/app.js").read_text(encoding="utf-8")
        source = app[app.index("  /** A Produce row: running"):app.index("  const actions = {\n")]
        return self.run_node(f"""
const outcomes = {json.dumps(outcomes)}, refuse = {json.dumps(refuse)}, started = [], queues = [], bg = [], OWN_RUNS_KEY = 'x', WING_TASK = 'AutoProduce';
const {{ addOwnRun, legNames, namesText, runLegs, withNames }} = L, saveLocal = () => true, stage283Model = () => ({{ inside: false }});
const bridge = {{ request: async (name, p) => {{ bg.push([p.after_run, started.length]); }} }};
class Store extends EventTarget {{ s = {{ ...list(['Startup', 'Shop', 'WingRun', 'Training', 'Stage283Run'], {{ runs: {{ Stage283Run: 2 }} }}), run: {{ id: null }}, ownRuns: [], host: {{ window_background: {{ after_run: {json.dumps(after_run)} }} }} }};
  get() {{ return this.s; }} set(x) {{ this.s = {{ ...this.s, ...x }}; this.dispatchEvent(new Event('change')); }} }}
const store = new Store();
const begin = async (name) => {{ if (name === refuse) return '游戏窗口未连接'; started.push(name); queues.push(store.get().runQueue); const id = String(started.length);
  store.set({{ run: {{ id }} }}); setTimeout(() => store.set({{ run: {{ id: null }}, runs: [{{ id, outcome: outcomes[name] || 'succeeded', tasks: [{{ name: 'Shop', status: 'skipped' }}] }}, ...store.get().runs] }}), 5); return null; }};
const actions = {{ startRun: (task, o = {{}}) => begin(o.scheduled === 'startup' ? 'startup' : task ? `${{o.scheduled.kind}}x${{o.scheduled.runs}}` : `${{o.scheduled}}:${{o.names}}${{o.reads ? '' : ' -'}}`), untickDoneToday() {{}}, startStage283: (o) => begin(`stage283x${{o.scheduled.runs}}`) }};
{source}
const end = await runChain({call});
console.log(JSON.stringify({{ started, queues, bg, end, done: store.get().ownRuns.map((r) => [r.tasks[0].name, r.tasks[0].status]), status: store.get().taskStatus, queue: store.get().runQueue }}));
""")

    def test_a_mixed_list_is_run_as_ordered(self):
        out = self.chain("{ names: ['Startup', 'Shop', 'WingRun', 'Training', 'Stage283Run'] }", {}, after_run="exit")
        self.assertEqual(out["started"], ["list:Startup,Shop -", "wingx1", "list:Training", "stage283x2"])
        self.assertEqual(out["done"], [["Stage283Run", "succeeded"], ["WingRun", "succeeded"]])
        self.assertEqual(out["bg"], [["none", 0], ["exit", 3]])     # 「运行结束后」 waits for the last run
        self.assertEqual((out["end"]["outcome"], out["queue"], out["status"]), ("succeeded", None, {}))   # a null status stopped the page from drawing
        self.assertEqual(out["queues"][2], {"left": 1, "next": ["Stage283Run"],
                                            "done": [{"name": "Shop", "status": "skipped"}, {"name": "WingRun", "status": "succeeded"}]})
        pair = self.chain("{ names: ['WingRun', 'Stage283Run'], scheduled: true }", {})
        self.assertEqual(pair["started"], ["startup", "wingx1", "startup", "stage283x2"])

    def test_a_failed_daily_task_goes_on_but_an_unfinished_produce_does_not(self):
        daily = self.chain("{ names: ['Shop', 'WingRun', 'Training', 'Stage283Run'], scheduled: true }", {"daily:Shop -": "failed", "wingx1": "uncertain"})
        self.assertEqual(daily["started"], ["daily:Shop -", "wingx1"])
        self.assertEqual((daily["end"]["outcome"], daily["end"]["at"], daily["end"]["rest"]), ("uncertain", "W.I.N.G.", "训练、283 Stage"))
        self.assertEqual(daily["done"], [["WingRun", "uncertain"]])
        stopped = self.chain("{ names: ['Shop', 'WingRun'] }", {"list:Shop": "stopped"})
        self.assertEqual((stopped["started"], stopped["end"]["outcome"]), (["list:Shop"], "stopped"))
        refused = self.chain("{ names: ['WingRun', 'Stage283Run'] }", {}, refuse="wingx1")
        self.assertEqual((refused["started"], refused["end"]["outcome"], refused["end"]["reason"]), (["startup"], "refused", "游戏窗口未连接"))

    def test_the_entry_saves_what_was_changed(self):
        out = self.run_node("""
const saved = [], actions = { setPref: (k, v) => saved.push([k, v]) };
const now = new Date(at(8)).toISOString();
const state = (prefs, more = {}) => ({ ...list(['Shop', 'WingRun', 'Training']), scheduleLog: {}, now, prefs, ...more });
const view = (more = {}) => C.scheduleSection(state({ schedule: [{ id: 'a', on: true, time: '09:00', days: ALL, tasks: ['Shop', 'Training'], since: 1, ...more }] }), actions);
globalThis.document.body ||= { append() {} };
const element = Object.getPrototypeOf(document.createElement('dialog')); for (const m of ['showModal', 'close', 'remove']) element[m] ||= () => {};
// the drums: twelve hours on, six fives of minutes on, past the end they go round
globalThis.matchMedia ||= () => ({ matches: true });
const { springStep } = await import('./ui/components/time-wheel.js');
const settle = (speed) => { let p = 0, v = speed, top = 0; const first = springStep(p, v, 3, .001)[0]; for (let i = 0; i < 60; i++) { [p, v] = springStep(p, v, 3, 1 / 60); top = Math.max(top, p); } return [Math.abs(p - 3) < .01, top <= 3.001, first > .009]; };
const wheel = (time, keys) => { const d = C.openScheduleTime(entry('a', time), (t) => saved.push(['time', t]));
  for (const [unit, name, n] of keys) for (let i = 0; i < n; i++) key(d, `schedule-time-${unit}`).listeners.keydown[0]({ key: name, preventDefault() {} });
  const shown = key(d, 'schedule-time-minute').childNodes[0].childNodes.length; key(d, 'schedule-time-ok').listeners.click[0](); return shown; };
const picker = [wheel('09:00', [['hour', 'ArrowDown', 12], ['minute', 'ArrowDown', 6]]), wheel('23:55', [['hour', 'ArrowDown', 2], ['minute', 'ArrowDown', 1]]), wheel('09:07', [['minute', 'ArrowUp', 1]])];
const closed = key(view(), 'schedule-day-a-7');
key(view(), 'schedule-repeat-a-weekend').listeners.click[0](); key(view({ days: [1, 3] }), 'schedule-day-a-3').listeners.click[0]();
// the dialog offers every task, also those the list does not have
const open = () => C.openScheduleTasks(state({}), entry('a', '09:00', { tasks: ['Shop', 'Training'] }), (tasks) => saved.push(['tasks', tasks]));
let dialog = open(); for (const n of ['Shop', 'CollaboFes']) key(dialog, `schedule-pick-${n}`).listeners.change[0]({}); key(dialog, 'schedule-pick-ok').listeners.click[0]();
key(view(), 'schedule-add').listeners.click[0]();
const clean = saved.map(([k, v, w]) => k === 'schedule' ? [k, v.at(-1).time, v.at(-1).days.length, v.at(-1).tasks, v.at(-1).since > 1] : [k, v]);
console.log(JSON.stringify({ clean, picker, closed, spring: [settle(0), settle(10)], offered: C.scheduleTasks(state({})).length, all: schema.tasks.filter((t) => D.taskVisible(state({}), t.name) && D.taskInQueue(state({}), t.name)).length, chip: C.scheduleChip(state({ schedule: [entry('a', '09:00', { tasks: ['Shop', 'Training'] })] }), actions).textContent, none: C.scheduleChip(state({}), actions),
  fresh: [undefined, {}].map((prefs) => { const v = C.scheduleSection(state(prefs), actions); return [v.childNodes.length, v.textContent, C.entriesOf(prefs).length]; }) }));
""")
        self.assertEqual(out["clean"], [["time", "21:30"], ["time", "01:00"], ["time", "09:05"],
                                        ["schedule", "09:00", 2, ["Shop", "Training"], True],
                                        ["schedule", "09:00", 1, ["Shop", "Training"], True], ["tasks", ["Training", "CollaboFes"]],
                                        ["schedule", "10:00", 7, ["Shop", "WingRun", "Training"], True]])   # a new entry starts as the ticked rows
        self.assertIsNone(out["closed"])                        # single days only under 自选
        self.assertEqual(out["offered"], out["all"])
        self.assertEqual(out["picker"], [12, 12, 13])       # fives; a saved minute between them stays offered
        self.assertEqual(out["spring"], [[True, True, False], [True, True, True]])     # settles without swinging past, a let-go drum keeps its speed
        self.assertEqual(out["fresh"], [[1, "定时任务", 0]] * 2)     # a new installation has no entry
        self.assertEqual((out["chip"], out["none"]), ("09:00 商店 +1", None))

    def test_rows_look_like_the_other_tasks(self):
        out = self.run_node("""
const { TASK_ICONS, ICONS } = await import('./ui/components/task-icons.js'), { GLYPHS } = await import('./ui/components/glyphs.js'), A = await import('./ui/components/task-add.js');
const names = Object.keys(L.OWN_RUNS), rows = A.pickerRows(list([]));
console.log(JSON.stringify({ icons: names.map((n) => TASK_ICONS[n]), drawn: names.every((n) => GLYPHS[ICONS[TASK_ICONS[n]][0]]),
  offered: rows.filter((r) => names.includes(r.name)).map((r) => [r.label, r.added]), menu: A.rowMenuItems(list(names), { }, { name: 'HaloRun', index: 1, prev: 0, next: 2 }).length }));
""")
        self.assertEqual(len(set(out["icons"])), 3)
        self.assertTrue(out["drawn"])
        self.assertEqual(out["offered"], [["W.I.N.G.", False], ['say "Halo"', False], ["283 Stage", False]])
        self.assertEqual(out["menu"], 6)

    def test_the_clock_uses_the_same_starts_as_the_buttons(self):
        app = (ROOT / "ui/app.js").read_text(encoding="utf-8")
        clock = app[app.index("const runEntry"):app.index("setInterval(clockStep")]
        self.assertNotIn("run.start", clock)
        self.assertLess(clock.index("done: at"), clock.index("runChain("))     # noted before the start
        self.assertEqual(app.count('bridge.request("run.start"'), 2)           # startRun and startStage283


if __name__ == "__main__":
    unittest.main()
