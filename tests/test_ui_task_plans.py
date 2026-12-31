"""2026-12-03: day ticks (auto-untick / re-tick), Collabo as a plain checkbox + Home-banner event offer, weekdays (plans and
built-in presets), the weekly preset and the Collabo no-event skip. Offline; no host, no game."""
import datetime as dt
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from agent.core import collabo_task as ct
from agent.core import home_event, report_readings
from tools import ui_schema

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "ui"
PRELUDE = ("import './tests/fixtures/ui/fake_dom.mjs';"
           "globalThis.HTMLElement ||= class {}; globalThis.customElements ||= { define() {}, get() { return null; } };"
           "import { readFileSync } from 'node:fs';"
           "const schema = JSON.parse(readFileSync('ui/fixtures/schema.json', 'utf8'));"
           "const annotations = JSON.parse(readFileSync('ui/annotations.json', 'utf8'));")


def run_node(body):
    result = subprocess.run(["node", "--input-type=module", "-e", PRELUDE + body], cwd=ROOT, capture_output=True,
                            text=True, encoding="utf-8", timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class DayTickTests(unittest.TestCase):
    SETUP = ("const T = await import('./ui/components/day-ticks.js');"
             "const S = await import('./ui/components/store.js');"
             "const P = await import('./ui/components/plans.js');"
             "const base = S.profileFromPreset(schema, 'daily');"
             "const on = (p, n) => p.tasks.find((t) => t.name === n).enabled;"
             "const run = (id, at, tasks, mode = 'supervised_daily') => ({ id, started_at: at, mode, tasks: tasks.map(([name, status]) => ({ name, status })) });")

    def test_done_task_is_unticked_failed_one_stays_and_runs_are_handled_once(self):
        out = run_node(self.SETUP +
            "const day = '2026-12-03';"
            "const runs = [run('r1', '2026-12-03T09:00:00+09:00', [['Shop', 'succeeded'], ['Training', 'failed'], ['MatchSkip', 'uncertain']]),"
            "  run('r0', '2026-12-02T09:00:00+09:00', [['Business', 'succeeded']]), run('r2', '2026-12-03T10:00:00+09:00', [['MissionStatus', 'succeeded']], 'read_only')];"
            "const a = T.untickDone(base, runs, day, T.emptyTicks(), null);"
            "const again = { ...a.profile, tasks: a.profile.tasks.map((t) => (t.name === 'Shop' ? { ...t, enabled: true } : t)) };"
            "const b = T.untickDone(again, runs, day, a.ticks, null);"
            "console.log(JSON.stringify({ shop: on(a.profile, 'Shop'), training: on(a.profile, 'Training'), match: on(a.profile, 'MatchSkip'), business: on(a.profile, 'Business'),"
            "  status: on(a.profile, 'MissionStatus'), entries: a.ticks.entries, changed: a.changed, ticked: on(b.profile, 'Shop'), bChanged: b.changed }));")
        self.assertFalse(out["shop"])
        self.assertTrue(out["training"] and out["match"])                       # failed / uncertain stay ticked
        self.assertTrue(out["business"])                                         # yesterday's success does not count
        self.assertTrue(out["status"])                                           # a read-only run did not do the task
        self.assertEqual(out["entries"], [{"plan": None, "name": "Shop"}])
        self.assertTrue(out["changed"])
        self.assertTrue(out["ticked"] and not out["bChanged"])                   # ticked again by the user: the same run does not untick it again

    def test_reasoned_skip_counts_as_done_other_skips_do_not(self):
        out = run_node(self.SETUP +
            "const D = await import('./ui/components/daily-panel.js');"
            "const r = { id: 'r1', started_at: '2026-12-03T09:00:00+09:00', mode: 'supervised_daily', tasks: ["
            "  { name: 'MatchSkip', status: 'skipped', reason: 'rights_used_up' }, { name: 'Shop', status: 'skipped', reason: 'nothing_to_do' },"
            "  { name: 'Training', status: 'skipped', reason: '未开始' }] };"
            "const a = T.untickDone(base, [r], '2026-12-03', T.emptyTicks(), null);"
            "const today = D.liveTodayStatuses([r], '2026-12-03');"
            "console.log(JSON.stringify({ match: on(a.profile, 'MatchSkip'), shop: on(a.profile, 'Shop'), training: on(a.profile, 'Training'),"
            "  marks: ['MatchSkip', 'Shop', 'Training'].map((n) => D.todayMark(today[n])) }));")
        self.assertFalse(out["match"] or out["shop"])
        self.assertTrue(out["training"])                                         # a skip without a reason is not a result
        self.assertEqual(out["marks"], ["done", "done", None])

    def test_restore_all_tasks_of_inactive_plan(self):
        out = run_node(self.SETUP + """
const runs = [run('r1', '2026-12-03T09:00:00+09:00', [['Shop', 'succeeded'], ['Training', 'succeeded']])];
const a = T.untickDone(base, runs, '2026-12-03', T.emptyTicks(), 'A');
const planned = P.upsertPlan([], a.profile, 'A').plans;
const manual = T.forgetTicks(a.ticks, ['Training'], 'B');
const back = (ticks) => T.retickForDay(planned, a.profile, 'B', ticks, '2026-12-04');
const enabled = p => ['Shop','Training'].map(name => on(p, name));
console.log(JSON.stringify([enabled(back(a.ticks).plans[0]), enabled(back(manual).plans[0]), enabled(back(manual).profile)]));
""")
        self.assertEqual(out, [[True, True], [True, True], [False, False]])

    def test_bad_dates_do_not_break_day_changes_or_statuses(self):
        out = run_node(self.SETUP + """
const D = await import('./ui/components/daily-panel.js');
const runs = [run('late', '2026-12-03T09:30:00Z', [['Training','failed']]),
  run('bad', 'invalid', [['Shop','succeeded']]),
  run('early', '2026-12-03T10:00:00+09:00', [['Training','succeeded']])];
const day = '2026-12-03';
const a = T.untickDone(base, runs, day, T.emptyTicks());
const progress = D.dailyPlanProgress({runs}, new Date('2026-12-03T10:00:00Z'));
console.log(JSON.stringify([on(a.profile, 'Shop'), D.liveTodayStatuses(runs, day), progress.statuses]));
""")
        self.assertEqual(out, [True, {'Training': 'failed'}, {'Training': 'failed'}])

    def test_next_day_reticks_only_what_the_auto_untick_took(self):
        out = run_node(self.SETUP +
            "const runs = [run('r1', '2026-12-03T09:00:00+09:00', [['Shop', 'succeeded'], ['Training', 'succeeded']])];"
            "const profile = { ...base, tasks: base.tasks.map((t) => (t.name === 'Business' ? { ...t, enabled: false } : t)) };"   # the user's own untick
            "const { plans } = P.upsertPlan([], profile, '我的');"
            "const a = T.untickDone(profile, runs, '2026-12-03', T.emptyTicks(), '我的');"
            "const planned = P.upsertPlan(plans, a.profile, '我的').plans;"
            "const manual = T.forgetTicks(a.ticks, ['Training']);"                                                             # the user unticked Training by hand
            "const next = T.retickForDay(planned, a.profile, '我的', manual, '2026-12-04');"
            "const same = T.retickForDay(planned, a.profile, '我的', manual, '2026-12-03');"
            "const stored = (n) => next.plans[0].tasks.find((t) => t.name === n).enabled;"
            "console.log(JSON.stringify({ afterUntick: [on(a.profile, 'Shop'), on(a.profile, 'Training')], shop: on(next.profile, 'Shop'), training: on(next.profile, 'Training'),"
            "  business: on(next.profile, 'Business'), storedShop: stored('Shop'), storedTraining: stored('Training'), cleared: next.ticks.entries.length, day: next.ticks.day, sameDay: same.changed }));")
        self.assertEqual(out["afterUntick"], [False, False])
        self.assertTrue(out["shop"] and out["storedShop"])                       # ticked again, in the live profile and in the stored plan
        self.assertFalse(out["training"] or out["storedTraining"])               # a manual untick is never undone
        self.assertFalse(out["business"])
        self.assertEqual((out["cleared"], out["day"], out["sameDay"]), (0, "2026-12-04", False))

@unittest.skipUnless(shutil.which("node"), "node not installed")
class CollaboCheckboxAndEventTests(unittest.TestCase):
    def test_collabo_is_an_ordinary_task_in_the_add_list_not_ticked_by_default(self):
        out = run_node(
            "const S = await import('./ui/components/store.js');"
            "const profile = S.profileFromPreset(schema, 'daily');"
            "const added = S.addTaskToPlan(schema, profile, 'CollaboFes');"
            "const task = schema.tasks.find((t) => t.name === 'CollaboFes');"
            "const old = S.sanitizeProfile(schema, { ...added, tasks: added.tasks.map((t) => (t.name === 'CollaboFes' ? { ...t, option: { ...t.option, 'Collabo有活动时': '总是' } } : t)) }, 'daily');"
            "console.log(JSON.stringify({ addable: S.addableTasks(schema, profile).includes('CollaboFes'), inPlan: S.inPlan(profile, 'CollaboFes'),"
            "  enabledAfterAdd: added.tasks.find((t) => t.name === 'CollaboFes').enabled, options: task.options, annotation: annotations.tasks?.CollaboFes ?? null,"
            "  oldKey: Object.keys(old.tasks.find((t) => t.name === 'CollaboFes').option) }));")
        self.assertTrue(out["addable"])
        self.assertFalse(out["inPlan"])
        self.assertTrue(out["enabledAfterAdd"])
        self.assertNotIn("Collabo有活动时", out["options"])
        self.assertNotIn("Collabo有活动时", out["oldKey"])                           # an older saved profile drops the retired option
        self.assertNotIn("event_option", json.dumps(out["annotation"] or {}))

    def test_event_offer_adds_or_ticks_once_and_only_for_today(self):
        out = run_node(
            "const S = await import('./ui/components/store.js');"
            "const R = await import('./ui/components/passive-readings.js');"
            "const day = '2026-12-03';"
            "const data = { readings: { 'event.collabo': { value: { seen: true }, observed_at: '2026-12-03T10:00:00+09:00' } } };"
            "const events = R.passiveEvents(data);"
            "const profile = S.profileFromPreset(schema, 'daily');"
            "const ticked = S.addTaskToPlan(schema, profile, 'CollaboFes');"
            "const unticked = { ...ticked, tasks: ticked.tasks.map((t) => (t.name === 'CollaboFes' ? { ...t, enabled: false } : t)) };"
            "const stale = R.passiveEvents({ readings: { 'event.collabo': { value: { seen: true }, observed_at: '2026-12-02T10:00:00+09:00' } } });"
            "const unseen = R.passiveEvents({ readings: { 'event.collabo': { value: { seen: false }, observed_at: '2026-12-03T10:00:00+09:00' } } });"
            "console.log(JSON.stringify({ add: R.eventOffer(events, profile, schema, {}, day), tick: R.eventOffer(events, unticked, schema, {}, day),"
            "  already: R.eventOffer(events, ticked, schema, {}, day), done: R.eventOffer(events, profile, schema, { CollaboFes: 'succeeded' }, day),"
            "  stale: R.eventOffer(stale, profile, schema, {}, day), unseen: R.eventOffer(unseen, profile, schema, {}, day) }));")
        self.assertEqual((out["add"]["task"], out["add"]["action"], out["add"]["text"]), ("CollaboFes", "add", "コラボフェス开催中"))
        self.assertEqual(out["tick"]["action"], "tick")
        for key in ("already", "done", "stale", "unseen"):
            self.assertIsNone(out[key], key)
        app = (UI / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("eventToast", app)                                         # 2026-12-03: a 待处理 line on 主页, no toast
        self.assertNotIn("EVENT_NOTICE_KEY", app)
        home = (UI / "components" / "home-panel.js").read_text(encoding="utf-8")
        self.assertIn("eventOffer(passiveEventHints()", home)
        self.assertIn('item.event.action === "add" ? "添加" : "勾选"', (UI / "components" / "notice-card.js").read_text(encoding="utf-8"))
        self.assertIn("key: `event:${offer.task}`", home)                          # × closes it for the game day (closeNotes / openNotes)

    def test_home_banner_signal_is_positive_only(self):
        def rows(text, score=0.8):
            return [(text, score, (1000, 430, 200, 40))]

        def boom(image, roi):
            raise RuntimeError("ocr failed")

        self.assertTrue(home_event.collabo_banner(rows("COLLABOFE")))
        self.assertTrue(home_event.collabo_banner(rows("PASS+0")))
        self.assertTrue(home_event.collabo_banner(rows("COLLABOFE", 0.45)))
        self.assertFalse(home_event.collabo_banner(rows("MASTERSFES")))             # the MASTERS FES page of the rotating banner
        self.assertFalse(home_event.collabo_banner(rows("COLLABOFE", 0.2)))
        self.assertEqual(home_event.read(None, lambda image, roi: rows("COLLABO FES")), {"collabo": True})
        self.assertIsNone(home_event.read(None, lambda image, roi: rows("MASTERS FES")))
        self.assertIsNone(home_event.read(None, boom))
        self.assertEqual(report_readings.resources({"event": {"collabo": True}}), [("event.collabo", {"seen": True}, None)])
        self.assertEqual(report_readings.resources({"event": {"collabo": False}}), [])


@unittest.skipUnless(shutil.which("node"), "node not installed")
class WeekdayAndPresetTests(unittest.TestCase):
    def test_labels_compact_text_and_new_plan_dialog_has_weekdays(self):
        out = run_node(
            "const P = await import('./ui/components/plans.js');"
            "console.log(JSON.stringify({ labels: P.DAY_LABELS, a: P.daysText([1, 2, 3, 4, 5]), b: P.daysText([6, 7]), c: P.daysText([1, 3, 4]), d: P.daysText([]) }));")
        self.assertEqual(out["labels"], ["周一", "周二", "周三", "周四", "周五", "周六", "周日"])
        self.assertEqual((out["a"], out["b"], out["c"], out["d"]), ("周一–周五", "周六 周日", "周一 周三 周四", ""))
        plans = (UI / "components" / "plans.js").read_text(encoding="utf-8")
        dialog = plans[plans.index("export function openPlanDialog"):]
        self.assertIn("on.create(input.value, [...days])", dialog)                 # name and weekdays in the same dialog
        self.assertNotIn("plan-day-owner", dialog)                                  # weekdays overlap: no previous-owner hint
        self.assertIn("createPlan: (rawName, days = [])", (UI / "app.js").read_text(encoding="utf-8"))

    SETUP = ("const P = await import('./ui/components/plans.js');"
             "const S = await import('./ui/components/store.js');"
             "const base = S.profileFromPreset(schema, 'daily');"
             "const g = (iso) => S.gameDay(new Date(iso));"
             "const sunday = g('2026-12-06T10:00:00+09:00'), monday = g('2026-12-07T10:00:00+09:00'), tuesday = g('2026-12-08T10:00:00+09:00');")

    def test_weekdays_overlap_newest_wins_and_default_is_daily_all_week(self):
        out = run_node(self.SETUP +
            "const d = P.DEFAULT_PRESET_DAYS;"
            "let plans = P.upsertPlan(P.upsertPlan([], base, 'A', 1000).plans, base, 'B', 2000).plans;"
            "let w = { plans, presetDays: d, presetSince: {} };"
            "w = P.setWeekday(w.plans, w.presetDays, { kind: 'plan', name: 'A' }, 1, true, w.presetSince, 3000);"
            "w = P.setWeekday(w.plans, w.presetDays, { kind: 'plan', name: 'B' }, 1, true, w.presetSince, 3000);"
            "w = P.setWeekday(w.plans, w.presetDays, { kind: 'preset', name: 'weekly' }, 1, true, w.presetSince, 4000);"
            "w = P.setWeekday(w.plans, w.presetDays, { kind: 'preset', name: 'weekly' }, 7, true, w.presetSince, 9000);"   # since stays the first assignment
            "const t = (day) => P.targetForDay(w.plans, w.presetDays, day, w.presetSince);"
            "const mondayWith = (extra) => P.targetForDay(w.plans.concat(extra), w.presetDays, monday, w.presetSince);"
            "console.log(JSON.stringify({ d, presetDays: w.presetDays, since: w.presetSince, planDays: w.plans.map((p) => p.days),"
            "  sunday: t(sunday), monday: t(monday), tuesday: t(tuesday),"
            "  newerPlan: mondayWith([{ name: 'C', days: [1], created_at: 5000 }]), olderPlan: mondayWith([{ name: 'C', days: [1], created_at: 3500 }]) }));")
        self.assertEqual(out["d"], {"daily": [1, 2, 3, 4, 5, 6, 7], "weekly": [6]})              # 周常 defaults to 周六
        self.assertEqual(out["presetDays"], {"daily": [1, 2, 3, 4, 5, 6, 7], "weekly": [1, 6, 7]})   # nobody loses a day
        self.assertEqual(out["since"], {"weekly": 4000})
        self.assertEqual(out["planDays"], [[1], [1]])
        self.assertEqual(out["monday"], {"kind": "preset", "name": "weekly"})                    # assigned after both plans
        self.assertEqual(out["newerPlan"], {"kind": "plan", "name": "C"})                         # a newer plan beats the preset
        self.assertEqual(out["olderPlan"], {"kind": "preset", "name": "weekly"})
        self.assertEqual(out["sunday"], {"kind": "preset", "name": "weekly"})
        self.assertEqual(out["tuesday"], {"kind": "preset", "name": "daily"})                     # daily is the fallback

    def test_weekly_preset_defaults_to_saturday_and_names_and_hiding_are_per_device(self):
        out = run_node(self.SETUP +
            "const saturday = g('2026-12-05T10:00:00+09:00');"
            "const names = P.cleanPresetNames({ weekly: ' 每周 ', daily: '', bad: 'a/b' });"
            "const presets = schema.presets;"
            "const shown = P.visiblePresets(presets, names, ['weekly']).map((p) => p.name);"
            "const all = P.visiblePresets(presets, names, []).map((p) => [p.name, p.shown]);"
            "const plans = P.upsertPlan([], base, '我的', 1000).plans;"
            "console.log(JSON.stringify({ sat: P.targetForDay([], P.DEFAULT_PRESET_DAYS, saturday), mon: P.targetForDay([], P.DEFAULT_PRESET_DAYS, monday),"
            "  names, shown, all, hidden: P.cleanHiddenPresets(['weekly', 'daily', 'weekly', 3]),"
            "  rename: P.renamePreset({}, presets, plans, 'weekly', '每周').names, reset: P.renamePreset({ weekly: 'X' }, presets, plans, 'weekly', '  ').names,"
            "  clash: P.renamePreset({}, presets, plans, 'weekly', '我的').error, clash2: P.renamePreset({}, presets, plans, 'weekly', P.visiblePresets(presets)[0].shown).error }));")
        self.assertEqual(out["sat"], {"kind": "preset", "name": "weekly"})
        self.assertEqual(out["mon"], {"kind": "preset", "name": "daily"})
        self.assertEqual(out["names"], {"weekly": "每周"})
        self.assertNotIn("weekly", out["shown"])
        self.assertIn(["weekly", "每周"], out["all"])
        self.assertEqual(out["hidden"], ["weekly"])                                                # 日常 can never be hidden
        self.assertEqual(out["rename"], {"weekly": "每周"})
        self.assertEqual(out["reset"], {})
        self.assertIsNotNone(out["clash"] and out["clash2"])

    def test_daily_is_lowest_priority_and_the_fallback_even_when_cleared(self):
        out = run_node(self.SETUP +
            "const plans = P.upsertPlan([], base, 'A', 1000).plans.map((p) => ({ ...p, days: [1] }));"
            "const cleared = P.setWeekday(plans, P.DEFAULT_PRESET_DAYS, { kind: 'preset', name: 'daily' }, 1, false, {});"
            "let none = { plans, presetDays: P.DEFAULT_PRESET_DAYS, presetSince: {} };"
            "for (const d of [1, 2, 3, 4, 5, 6, 7]) none = P.setWeekday(none.plans, none.presetDays, { kind: 'preset', name: 'daily' }, d, false, none.presetSince);"
            "console.log(JSON.stringify({ mondayWithDaily: P.targetForDay(plans, P.DEFAULT_PRESET_DAYS, monday), tuesdayPlan: P.targetForDay(plans, P.DEFAULT_PRESET_DAYS, tuesday),"
            "  mondayCleared: P.targetForDay(cleared.plans, cleared.presetDays, monday), allCleared: none.presetDays, tuesdayNothing: P.targetForDay(none.plans, none.presetDays, tuesday), fallback: P.FALLBACK_PRESET }));")
        self.assertEqual(out["mondayWithDaily"], {"kind": "plan", "name": "A"})                   # a plan beats daily on a shared day
        self.assertEqual(out["tuesdayPlan"], {"kind": "preset", "name": "daily"})                 # the plan's day ended: back to daily
        self.assertEqual(out["mondayCleared"], {"kind": "plan", "name": "A"})
        self.assertEqual(out["allCleared"], {"weekly": [6]})                                                   # allowed
        self.assertEqual(out["tuesdayNothing"], {"kind": "preset", "name": "daily"})              # still lands on daily
        self.assertEqual(out["fallback"], "daily")

    def test_legacy_plans_without_timestamps_rank_by_list_order(self):
        out = run_node(self.SETUP +
            "const raw = ['X', 'Y', 'Z'].map((name) => ({ name, preset: 'daily', tasks: [], days: [1] }));"
            "const plans = P.cleanPlans(raw);"
            "const stamped = P.cleanPlans([...raw.slice(0, 2), { ...raw[2], created_at: 1 }]);"
            "console.log(JSON.stringify({ at: plans.map((p) => p.created_at), days: plans.map((p) => p.days), monday: P.targetForDay(plans, {}, monday),"
            "  mondayWithPreset: P.targetForDay(plans, { weekly: [1] }, monday, { weekly: 1700000000000 }), stamped: P.targetForDay(stamped, {}, monday) }));")
        self.assertEqual(out["at"], [1, 2, 3])
        self.assertEqual(out["days"], [[1], [1], [1]])                                            # overlapping days survive loading
        self.assertEqual(out["monday"], {"kind": "plan", "name": "Z"})                            # the last in the list is the newest
        self.assertEqual(out["mondayWithPreset"], {"kind": "preset", "name": "weekly"})
        self.assertEqual(out["stamped"], {"kind": "plan", "name": "Y"})

    def test_weekly_preset_has_startup_and_weekly_auto_produce_only(self):
        schema = ui_schema.export_schema()
        weekly = next(p for p in schema["presets"] if p["name"] == "weekly")
        self.assertEqual(weekly["label"], "周常")
        self.assertEqual([(t["name"], t.get("enabled", True)) for t in weekly["task"]], [("Startup", True), ("WeeklyProduce", True)])
        out = run_node(
            "const S = await import('./ui/components/store.js');"
            "const p = S.profileFromPreset(schema, 'weekly');"
            "console.log(JSON.stringify({ on: p.tasks.filter((t) => t.enabled).map((t) => t.name), first: p.tasks.slice(0, 2).map((t) => t.name),"
            "  removed: p.removed_tasks.includes('CollaboFes') && p.removed_tasks.includes('Shop') }));")
        self.assertEqual(out["on"], ["Startup", "WeeklyProduce"])
        self.assertEqual(out["first"], ["Startup", "WeeklyProduce"])
        self.assertTrue(out["removed"])


class CollaboNoEventTests(unittest.TestCase):
    class Log:
        def append(self, record):
            pass

    def play(self, **params):
        return ct.CollaboPlay(ct.CollaboConfig.from_params(params), self.Log(), None, lambda: dt.datetime(2026, 12, 3))

    def test_event_only_turns_a_missing_banner_into_a_quiet_end(self):
        quiet = self.play(event_only=True)
        quiet._absent("banner_pages_exhausted")
        self.assertEqual((quiet.outcome, quiet.phase), ("no_event", "ended"))
        loud = self.play()
        loud._absent("banner_pages_exhausted")
        self.assertEqual(loud.outcome, "collabo_banner_not_found")
        with self.assertRaises(Exception):
            ct.CollaboConfig.from_params({"event_only": "yes"})

    def test_after_a_played_live_a_missing_banner_stays_a_failure(self):
        play = self.play(event_only=True)
        play.lives.append({"n": 1})
        play._absent("other_event_pages")
        self.assertEqual(play.outcome, "collabo_banner_not_found")

    def test_the_task_always_skips_quietly_without_an_event_option(self):
        task = json.loads((ROOT / "assets" / "tasks" / "collabo_fes.json").read_text(encoding="utf-8"))
        self.assertNotIn("Collabo有活动时", task["option"])
        pipeline = json.loads((ROOT / "assets" / "resource" / "base" / "pipeline" / "collabo.json").read_text(encoding="utf-8"))
        self.assertIn("SC.Collabo.Config.EventOnly", pipeline["SC.Collabo.Entry"]["custom_action_param"]["config_nodes"])
        self.assertTrue(pipeline["SC.Collabo.Config.EventOnly"]["attach"]["event_only"])


# Beta UI regressions: explicit read-only mode, reconciled outcomes and failed plan writes


@unittest.skipUnless(shutil.which("node"), "node not installed")
class BetaUiReviewTests(unittest.TestCase):
    def run_js(self, body):
        setup = """
import './tests/fixtures/ui/fake_dom.mjs';
globalThis.HTMLElement ||= class {};
globalThis.customElements ||= { define() {}, get() { return null; } };
globalThis.window ||= {};
import { readFileSync } from 'node:fs';
const app = readFileSync('ui/app.js', 'utf8');
"""
        result = subprocess.run(["node", "--input-type=module", "-e", setup + body],
                                cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_wing_and_single_wing_keep_explicit_developer_run_mode(self):
        data = self.run_js("""
const D = await import('./ui/components/display.js');
const S = await import('./ui/components/store.js');
const schema = JSON.parse(readFileSync('ui/fixtures/schema.json','utf8'));
const annotations = JSON.parse(readFileSync('ui/annotations.json','utf8'));
const profile = S.addTaskToPlan(schema, S.profileFromPreset(schema,'daily'), 'AutoProduce');
const base = {schema, annotations, profile, prefs:{developer:true}, run:{active:false}, taskStatus:{}};
// 2026-10-13: W.I.N.G. starts from the 「Produce」 tab (startRun(WING_TASK) -> wingRun) and its run bar is wingRunBar.
const section = app.slice(app.indexOf('      const profile = s.profile;'), app.indexOf('      const config = profileToRunConfig'));
const resolve = new Function('s','wingRun','wingOnly','devRunMode','scheduled',section + 'return {mode,wing};');
const out = [];
for (const runMode of ['read_only','offline_replay','supervised_daily']) {
  const selected = D.singleTaskState({...base,runMode},'AutoProduce');
  out.push({runMode,...resolve(selected,true,D.wingOnly,D.devRunMode,false), summary:D.wingRunBar(selected)});
}
console.log(JSON.stringify(out));
""")
        self.assertEqual([row["mode"] for row in data], ["read_only", "offline_replay", "supervised_wing"])
        self.assertEqual([row["wing"] for row in data], [False, False, True])
        self.assertNotIn("实机", data[0]["summary"]["main"])
        self.assertEqual(data[0]["summary"]["devRun"], "read_only")
        self.assertEqual(data[1]["summary"]["devRun"], "offline_replay")
        self.assertIsNone(data[2]["summary"]["devRun"])            # 2026-10-24: the live run bar names the goal, not 「实机」
        self.assertTrue(data[2]["summary"]["main"].startswith("W.I.N.G."))

    def test_record_outcome_overrides_successful_task_rows_and_preserves_takeover(self):
        data = self.run_js("""
const {runOutcome} = await import('./ui/components/daily-panel.js');
const {STATUS} = await import('./ui/components/common.js');
const tasks = [{name:'Training',status:'succeeded'}];
const values = ['uncertain','failed','refused','stopped','succeeded',undefined,'unknown']
  .map(outcome=>runOutcome({outcome,tasks}));
const takeover = runOutcome({outcome:'stopped',tasks:[{status:'takeover'},{status:'skipped'}]});
console.log(JSON.stringify({values,takeover,stopped:STATUS.stopped}));
""")
        self.assertEqual(data["values"], ["uncertain", "failed", "guard_refused", "stopped", "succeeded", "succeeded", "succeeded"])
        self.assertEqual(data["takeover"], "takeover")
        self.assertEqual(data["stopped"]["label"], "已停止")

    def test_plan_storage_failure_keeps_state_and_returns_dialog_error(self):
        data = self.run_js("""
const P = await import('./ui/components/plans.js');
const S = await import('./ui/components/store.js');
const schema = JSON.parse(readFileSync('ui/fixtures/schema.json','utf8'));
const original = {plans:[], presetDays:{}, activePlan:null, profile:S.profileFromPreset(schema,'daily')};
let state = original;
const messages = [];
const store = {get:()=>state,set:patch=>state={...state,...patch}};
const source = app.slice(app.indexOf('createPlan: (rawName, days = []) =>') + 'createPlan: '.length,app.indexOf('    renamePlan:')).trim().replace(/,$/,'');
const save = new Function('store','upsertPlan','savePlanStore','toast','flushPlan','settleDay','return (' + source + ')')
  (store,P.upsertPlan,P.savePlanStore,(text)=>messages.push(text),()=>true,()=>{},P.setWeekday);
window.localStorage = {setItem(){throw new Error('quota exceeded');}};
const failed = save('每日');
const unchanged = state === original;
const failedStore = P.savePlanStore([],null);
let written = null;
window.localStorage = {setItem(key,value){written={key,value:JSON.parse(value)};}};
const saved = save('每日');
console.log(JSON.stringify({failed,unchanged,failedStore,messages,savedName:saved.name,
  active:state.activePlan,written}));
""")
        self.assertIn("保存失败", data["failed"]["error"])
        self.assertTrue(data["unchanged"])
        self.assertFalse(data["failedStore"])
        self.assertIn("保存失败", data["messages"][0])
        self.assertEqual(data["messages"][1], "已新建方案「每日」")
        self.assertEqual(data["savedName"], "每日")
        self.assertEqual(data["active"], "每日")
        self.assertEqual(data["written"]["value"]["active"], "每日")


@unittest.skipUnless(shutil.which("node"), "node not installed")
class LedgerFoldTests(unittest.TestCase):
    def test_records_older_than_a_day_fold_and_all_can_be_checked_at_once(self):
        out = run_node(
            "const R = await import('./ui/components/resource-panel.js');"
            "const now = Date.parse('2026-12-03T12:00:00+09:00');"
            "const rows = [{ ts: '2026-12-03T09:00:00+09:00', task: 'Shop' }, { ts: '2026-12-02T09:00:00+09:00', task: 'Training' },"
            "  { ts: '2026-11-20T09:00:00+09:00', task: 'MatchSkip' }, { task: 'Business' }];"
            "const s = R.splitLedger(rows, now);"
            "console.log(JSON.stringify({ recent: s.recent.map((r) => r.task), older: s.older.map((r) => r.task) }));")
        self.assertEqual(out["recent"], ["Shop", "Business"])                       # a record without a readable time is not folded away
        self.assertEqual(out["older"], ["Training", "MatchSkip"])
        panel = (UI / "components" / "resource-panel.js").read_text(encoding="utf-8")
        for needle in ("`更早 ${older.length} 条`", "全部已核对", "actions.ackLedgerMany(flagged.map(ledgerKey))", "openConfirm("):
            self.assertIn(needle, panel, needle)
        self.assertIn("ackLedgerMany: (keys)", (UI / "app.js").read_text(encoding="utf-8"))
