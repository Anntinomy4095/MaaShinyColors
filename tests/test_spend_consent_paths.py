"""2026-12-15 over-defensive audit (issue #2): ticking a task is its spend consent (勾选即同意).

Every task with a spend option must reach the run config with its grant, whichever panel path ticked it: a manual tick,
添加任务 after a removal, 撤销, a 我的方案 switch, a 预设 override, the weekday plan, the next game day's automatic
re-tick, and a reloaded / migrated profile (including a "No" an older panel saved). The JS store (run.start spend_flags)
and the Python mirror (``ui_schema.profile_to_run_config`` allow_spend) are both checked. Offline; no host, no game.
"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import run_tasks, ui_schema  # noqa: E402

UI = ROOT / "ui"
# AutoProduce runs from its own 「Produce」 tab (its daily row is unticked by placement); checked separately below.
DAILY_SPEND_TASKS = sorted(set(ui_schema.SPEND_OPTIONS) - {"AutoProduce"})
PATHS = ("manual", "old_panel_no", "add_after_remove", "undo_remove", "plan_switch", "preset_override", "weekday",
         "retick_next_day", "reload_migrated")

SCRIPT = r"""
import './tests/fixtures/ui/fake_dom.mjs';
globalThis.HTMLElement ||= class {}; globalThis.customElements ||= { define() {}, get() { return null; } };
import { readFileSync } from 'node:fs';
const schema = JSON.parse(readFileSync('ui/fixtures/schema.json', 'utf8'));
const annotations = JSON.parse(readFileSync('ui/annotations.json', 'utf8'));
const S = await import('./ui/components/store.js');
const P = await import('./ui/components/plans.js');
const T = await import('./ui/components/day-ticks.js');
const D = await import('./ui/components/display.js');
const consent = D.consentOptions(annotations);
const placement = D.taskPlacement(annotations, schema);
const place = (p) => S.applyConsent(S.applyTaskPlacement(p, placement), consent);
const update = (p, mutate) => {   // app.js updateProfile
  const tasks = p.tasks.map((t) => ({ ...t, option: { ...t.option } })); mutate(tasks);
  return S.applyConsent({ ...p, tasks }, consent);
};
const names = JSON.parse(process.argv[1]);
const out = {};
for (const name of names) {
  const key = schema.tasks.find((t) => t.name === name).ui.spend_option.key;
  const only = (p, on) => ({ ...p, tasks: p.tasks.map((t) => ({ ...t, enabled: t.name === name ? on : false })) });
  const base = only(S.profileFromPreset(schema, null), true);
  const oldNo = (p, on = true) => ({ ...p, tasks: p.tasks.map((t) => (t.name === name ? { ...t, enabled: on, option: { ...t.option, [key]: 'No' } } : t)) });
  const r = {};
  // manual: untick then tick through updateProfile
  const unticked = update(base, (ts) => { ts.find((t) => t.name === name).enabled = false; });
  r.manual = update(unticked, (ts) => { ts.find((t) => t.name === name).enabled = true; });
  // an older panel stored "No" next to the tick (pre-12-15 applyConsent / developer-mode switch)
  r.old_panel_no = oldNo(base);
  // 添加任务 after a removal: addTaskToPlan keeps the old options (no applyConsent on this path)
  const removed = S.removeTaskFromPlan(oldNo(base, false), name);
  r.add_after_remove = S.addTaskToPlan(schema, removed.profile, name);
  r.undo_remove = S.restoreTaskToPlan(S.removeTaskFromPlan(oldNo(base), name).profile, S.removeTaskFromPlan(oldNo(base), name).undo);
  // 我的方案 saved with the stale "No"
  const plan = P.snapshotOf(oldNo(base), '我的', 1, [6], 1);
  r.plan_switch = place(P.profileFromPlan(schema, plan));
  r.preset_override = place(P.profileFromPresetEdit(schema, 'daily', { tasks: plan.tasks, removed_tasks: [] }, null));
  // weekday: 2026-12-19 is a Saturday; the plan claims it
  const target = P.targetForDay([plan], {}, '2026-12-19');
  r.weekday = target.kind === 'plan' ? place(P.profileFromPlan(schema, [plan].find((p) => p.name === target.name))) : null;
  // auto-untick after today's success, re-tick the next game day
  const runs = [{ id: 'r1', started_at: '2026-12-15T09:00:00+09:00', mode: 'supervised_daily', tasks: [{ name, status: 'succeeded' }] }];
  const done = T.untickDone(oldNo(base), runs, '2026-12-15', T.emptyTicks(), null);
  const doneProfile = update(done.profile, () => {});   // a later edit runs applyConsent over the unticked task
  r.retick_next_day = T.retickForDay([], doneProfile, null, done.ticks, '2026-12-16', consent).profile;
  // reload: a stored profile with the stale "No" and legacy keys
  const stored = { ...oldNo(base), schema_version: S.PROFILE_VERSION };
  r.reload_migrated = place(S.sanitizeProfile(schema, stored, 'daily'));
  out[name] = Object.fromEntries(Object.entries(r).map(([path, p]) => [path, p && {
    enabled: p.tasks.find((t) => t.name === name).enabled, flags: S.profileSpendFlags(schema, p),
    spendOn: D.spendOn({ schema }, schema.tasks.find((t) => t.name === name), p.tasks.find((t) => t.name === name)),
    profile: { schema_version: 1, preset: p.preset ?? null, tasks: p.tasks, removed_tasks: p.removed_tasks || [] } }]));
}
console.log(JSON.stringify(out));
"""


class SpendOptionShapeTests(unittest.TestCase):
    """Every spend option is a fixed-on, hidden UI-only switch: the tick is the consent. Exceptions need a reason."""

    def test_every_spend_option_is_fixed_on_unless_documented(self):
        annotations = json.loads((UI / "annotations.json").read_text(encoding="utf-8"))
        for task, spend in ui_schema.SPEND_OPTIONS.items():
            if task in ui_schema.SPEND_OPTION_EXCEPTIONS:
                self.assertTrue(str(ui_schema.SPEND_OPTION_EXCEPTIONS[task]).strip(), task)
                continue
            meta = ui_schema.UI_ONLY_OPTIONS.get(spend["key"])
            self.assertIsNotNone(meta, f"{task}: spend option must be UI-only")
            self.assertEqual((spend["when"], meta["default_case"], tuple(meta.get("cases", ()))), ("Yes", "Yes", ("Yes",)),
                             f"{task}: spend option {spend['key']} must be fixed on (勾选即同意)")
            self.assertTrue(annotations["options"][spend["key"]].get("hidden"), f"{task}: {spend['key']} must be hidden")
        schema = ui_schema.export_schema()
        for task in schema["tasks"]:
            spend = task["ui"]["spend_option"]
            if spend and task["name"] not in ui_schema.SPEND_OPTION_EXCEPTIONS:
                self.assertEqual([c["name"] for c in schema["options"][spend["key"]]["cases"]], ["Yes"], task["name"])

    def test_stale_no_still_consents_in_python(self):
        schema = ui_schema.export_schema()
        for task, spend in ui_schema.SPEND_OPTIONS.items():
            profile = {"schema_version": 1, "tasks": [{"name": task, "enabled": True, "option": {spend["key"]: "No"}}]}
            flag = next(t["ui"]["spend_flag"] for t in schema["tasks"] if t["name"] == task)
            self.assertIn(flag, ui_schema.spend_flags_for_profile(schema, profile), task)
            self.assertTrue(ui_schema.profile_to_run_config(schema, profile).get("allow_spend"), task)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TickPathTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        result = subprocess.run(["node", "--input-type=module", "-e", SCRIPT, json.dumps(DAILY_SPEND_TASKS)], cwd=ROOT,
                                capture_output=True, text=True, encoding="utf-8", timeout=120)
        if result.returncode != 0:
            raise AssertionError(result.stderr)
        cls.out = json.loads(result.stdout)
        cls.schema = ui_schema.export_schema()

    def test_every_tick_path_reaches_the_run_with_its_grant(self):
        for task in DAILY_SPEND_TASKS:
            flag = next(t["ui"]["spend_flag"] for t in self.schema["tasks"] if t["name"] == task)
            for path in PATHS:
                with self.subTest(task=task, path=path):
                    got = self.out[task][path]
                    self.assertIsNotNone(got)
                    self.assertTrue(got["enabled"], "task should be ticked")
                    self.assertEqual(got["flags"], [flag])                     # run.start spend_flags (page)
                    self.assertTrue(got["spendOn"])                            # the row's 消耗 badge agrees
                    profile = got["profile"]
                    self.assertEqual(ui_schema.spend_flags_for_profile(self.schema, profile), [flag])
                    config = ui_schema.profile_to_run_config(self.schema, profile)
                    self.assertIn(run_tasks.SPEND_FLAGS[flag], config.get("allow_spend", []))
                    run_tasks.plan_tasks(run_tasks.load_interface(), config)


if __name__ == "__main__":
    unittest.main()
