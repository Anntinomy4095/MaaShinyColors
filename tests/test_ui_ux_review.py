"""2026-10-13 新人/老玩家 UX review: player texts for W.I.N.G. stops, the 「消耗：…」 line
that replaced the daily confirmation, the not-ready pre-check and the first-run guide."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "ui"


def run_node(body):
    result = subprocess.run(["node", "--input-type=module", "-e", body], cwd=ROOT, capture_output=True, text=True,
                            encoding="utf-8", timeout=30)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class UxReviewJsTests(unittest.TestCase):
    def test_paste_applies_latest_backup(self):
        out = run_node("""
import './tests/fixtures/ui/fake_dom.mjs';
import {readFileSync} from 'node:fs';
const schema = JSON.parse(readFileSync('ui/fixtures/schema.json', 'utf8'));
const B = await import('./ui/components/settings-backup.js');
const create = document.createElement;
document.createElement = tag => Object.assign(create(tag), {showModal(){}, close(){}, remove(){}});
const seen = [];
const dialog = B.openSettingsBackupDialog({schema}, {importSettings: p => seen.push(p.prefs.theme)});
const tree = node => [node, ...node.childNodes.flatMap(tree)];
const get = pred => tree(dialog).find(pred);
get(n => n.tagName === 'BUTTON' && n.textContent === '导入').listeners.click[0]();
const paste = theme => get(n => n.tagName === 'TEXTAREA').listeners.input[0]({target: {value: JSON.stringify({
  schema_version: 1, tasks: [], prefs: {theme}})}});
paste('light');
paste('dark');
await get(n => n.dataset?.focusKey === 'backup-apply').listeners.click[0]();
console.log(JSON.stringify(seen));
""")
        self.assertEqual(out, ['dark'])

    def test_backup_keeps_only_requested_cards_and_reports_save_failure(self):
        out = run_node("""
import {readFileSync} from 'node:fs';
const schema = JSON.parse(readFileSync('ui/fixtures/schema.json', 'utf8'));
const B = await import('./ui/components/settings-backup.js');
const app = readFileSync('ui/app.js', 'utf8');
const block = app.slice(app.indexOf('importSettings: async'), app.indexOf('    retrySave:'));
const original = {p:['1010010010'], s:[]};
const owned_cards = {p:[], s:['2050170010'], details:{'2050170010':{level:30}}};
const run = async (includeOwned, ok) => {
  const data = B.buildExportPayload({profile:{tasks:[]}, prefs:{owned_cards}}, {includeOwned});
  const parsed = B.parseImportPayload(JSON.stringify(data), schema);
  const state = {run:{}, profile:{}, prefs:{owned_cards: original}, plans:[{name:"old"}], activePlan:"old"};
  let saved = state.plans;
  const savePlanStore = plans => { saved = plans; return true; };
  parsed.plans = [{name:"new"}];
  const store = {get:()=>state, set:patch=>Object.assign(state,patch)};
  const notices = [];
  const document = {documentElement:{}}, place = p=>p, applyAppearance = ()=>{}, persist = async()=>ok;
  const toast = (message, kind) => notices.push(kind), flushPlan = ()=>true;
  await eval('({' + block + '})').importSettings(parsed);
  return [state.prefs.owned_cards, notices.includes('success'), saved[0].name, state.activePlan];
};
console.log(JSON.stringify([await run(true,true), await run(false,true), await run(true,false)]));
""")
        self.assertEqual(out, [[{'p': [], 's': ['2050170010'], 'details': {'2050170010': {'level': 30}}}, True, 'new', None],
                               [{'p': ['1010010010'], 's': []}, True, 'new', None],
                               [{'p': ['1010010010'], 's': []}, False, 'old', 'old']])

    def test_damaged_backup_cannot_clear_local_plans_or_owned_cards(self):
        out = run_node("""
import {readFileSync} from 'node:fs';
import {parseImportPayload} from './ui/components/settings-backup.js';
const schema = JSON.parse(readFileSync('ui/fixtures/schema.json', 'utf8'));
const base = {schema_version:1, tasks:[], removed_tasks:[]};
const corrupt = [{plans:'bad'}, {plans:[{name:'broken'}]}, {prefs:{owned_cards:{}}}, {prefs:{owned_cards:{details:[]}}}];
console.log(JSON.stringify(corrupt.map(fields=>parseImportPayload(JSON.stringify({...base,...fields}), schema).ok)));
""")
        self.assertEqual(out, [False] * 4)

    def test_wing_stop_codes_have_player_text(self):
        out = run_node(
            "const O = await import('./ui/components/outcomes.js');"
            "console.log(JSON.stringify({ keys: Object.keys(O.WING_OUTCOME_TEXT),"
            " mini: O.outcomeText('minigame_not_automated', 'AutoProduce'), other: O.outcomeText('brand_new_stop', 'AutoProduce'),"
            " shop: O.outcomeText('brand_new_stop', 'Shop'), common: O.outcomeText('wait_stalled', 'AutoProduce') }));")
        source = (ROOT / "agent/core/wing_nav.py").read_text(encoding="utf-8")
        for code in out["keys"]:
            self.assertIn(f'"{code}"', source, code)
        self.assertIn("大富豪", out["mini"])
        self.assertIn("brand_new_stop", out["other"])
        self.assertIn("W.I.N.G. 已停止", out["other"])
        self.assertEqual(out["shop"], "brand_new_stop")
        self.assertIn("画面长时间未变化", out["common"])

    def test_task_settings_name_the_cost_and_the_cap(self):
        # 2026-10-26 (user): no daily confirmation dialog; each spending task shows 「消耗：…」 with its cap instead.
        out = run_node(
            "import { readFileSync } from 'node:fs';"
            "const D = await import('./ui/components/display.js');"
            "const state = { schema: JSON.parse(readFileSync('ui/fixtures/schema.json', 'utf8')),"
            " annotations: JSON.parse(readFileSync('ui/annotations.json', 'utf8')) };"
            "const entry = (name, option = {}) => ({ name, enabled: true, option });"
            "console.log(JSON.stringify({ training: D.costLine(state, 'Training', entry('Training')),"
            " grade: D.costLine(state, 'GradeFes', entry('GradeFes')), match: D.costLine(state, 'MatchSkip', entry('MatchSkip')),"
            " produce: D.costLine(state, 'AutoProduce', entry('AutoProduce')),"
            " shop: D.costLine(state, 'Shop', entry('Shop', { '商店跳过券': 'Yes', '商店金训练券': 'Yes' })),"
            " none: D.costLine(state, 'Mission', entry('Mission')),"
            " brief: Object.fromEntries([['Shop', { '商店跳过券': 'Yes', '商店金训练券': 'Yes' }], ['Training', {}], ['MatchSkip', {}],"
            "  ['GradeFes', { 'Grade五倍消耗': 'Yes' }], ['CollaboFes', {}]].map(([n, o]) => [n, D.costBrief(state, n, entry(n, o), n === 'Shop' ? '今日限定 2 件 · 保留 10万'"
            "  : n === 'Training' ? 'S 卡未选 · 铜 · ×1' : n === 'MatchSkip' ? '最新 · 全部' : n === 'GradeFes' ? 'Grade Fes · Normal · 五倍消耗 · ×1' : 'Vocal · 全部')])) }));")
        self.assertTrue(all(out[k].startswith("消耗：") for k in ("training", "grade", "match", "produce", "shop")), out)
        self.assertIn("/天", out["training"])
        self.assertIn("Fes 参加权 1 个/局", out["grade"])
        self.assertIn("保留 0", out["match"])
        self.assertNotIn("不用回复券", out["grade"])
        self.assertNotIn("不用回复券", out["match"])
        self.assertIn("体力 30/局 · 每次 1 局", out["produce"])   # 2026-10-26 连跑: 「局数」 1 (default)
        self.assertIn("今日限定 2 件", out["shop"])
        self.assertIsNone(out["none"])
        # UI conciseness pass: the expanded settings repeat only what the row's task-sub does not say; the
        # resource always stays (the full line above is the tooltip)
        self.assertEqual(out["brief"], {"Shop": "消耗：マニー", "Training": "消耗：铜训练券", "MatchSkip": "消耗：Fes 参加权",
                                        "GradeFes": "消耗：Fes 参加权 5 个/局", "CollaboFes": "消耗：コラボフェスパス 1/局 · 最多 6 局"})

    def test_wing_stop_text_follows_the_code_text(self):
        # #12: the host passes "code：detail.text" from the wing report (UiTaskResult.WingReason).
        out = run_node(
            "const O = await import('./ui/components/outcomes.js');"
            "console.log(JSON.stringify({ text: O.outcomeText('produce_settings_stale：体力回復演出 改过', 'AutoProduce'),"
            " detail: O.outcomeText('click_unavailable:home_minigame_menu', 'AutoProduce') }));")
        self.assertTrue(out["text"].startswith("Produce 设置可能改过"))
        self.assertTrue(out["text"].endswith("（体力回復演出 改过）"))
        self.assertIn("大富豪", out["detail"])

    def test_missing_recognition_resources_block_the_start(self):
        # #4: host status recognition_ready=false -> start pre-check and 待处理 say so; old hosts (no field) do not.
        out = run_node(
            "import './tests/fixtures/ui/fake_dom.mjs';"
            "globalThis.HTMLElement ||= class {}; globalThis.customElements ||= { define() {} };"
            "const T = await import('./ui/components/daily-panel.js');"
            "const host = (extra) => ({ connected: true, pipeline_input_enabled: true, ...extra });"
            "const policy = { live_input_enabled: true, risk_reference_resolvable: true };"
            "const missing = { host: host({ recognition_ready: false }), policy };"
            "console.log(JSON.stringify({ missing: T.liveProblems(missing),"
            " ready: T.liveProblems({ host: host({ recognition_ready: true }), policy }),"
            " old: T.liveProblems({ host: host({}), policy }),"
            " start: T.liveStartProblems(missing), mock: T.liveStartProblems({ ...missing, bridgeKind: 'mock' }),"
            " dev: T.liveStartProblems(missing, 'read_only') }));")
        self.assertEqual(out["missing"], ["识别资源缺失：重新解压完整安装包"])
        self.assertEqual(out["ready"], [])
        self.assertEqual(out["old"], [])
        # 2026-10-26: the 开始 buttons are disabled with this reason; the preview and developer runs need no game input
        self.assertEqual(out["start"], out["missing"])
        self.assertEqual((out["mock"], out["dev"]), ([], []))


class UxReviewSourceTests(unittest.TestCase):
    def test_start_checks_live_problems_before_the_confirmation(self):
        app = (UI / "app.js").read_text(encoding="utf-8")
        start = app.index("startRun: async")
        check = app.index("liveProblems(s, { start: true })", start)
        # no dialog (W.I.N.G. since 2026-10-13, daily since 2026-10-26): the check still comes before the consent and the save
        self.assertLess(check, app.index("request.confirmed = true;", start))
        self.assertLess(check, app.index("await persist()", start))
        self.assertNotIn("openDailyRunConfirm", app)
        panel = (UI / "components/daily-panel.js").read_text(encoding="utf-8")
        self.assertIn("export function liveProblems(", panel)
        self.assertIn("export function liveStartProblems(", panel)
        self.assertIn("INPUT_OFF_TEXT", panel)
        for page in ("task-panel.js", "wing-panel.js", "home-panel.js"):   # every 开始 is disabled with the reason
            self.assertIn("liveStartProblems(", (UI / "components" / page).read_text(encoding="utf-8"), page)
        settings = (UI / "components/settings-panel.js").read_text(encoding="utf-8")
        self.assertNotIn("liveProblems(", settings)   # 设置's 游戏操作 group was removed

    def test_home_first_run_guide_and_history_details(self):
        home = (UI / "components/home-panel.js").read_text(encoding="utf-8")
        self.assertNotIn("firstRunSteps", home)   # 2026-12-24: the spotlight guide replaced the first-run card
        self.assertNotIn("首次教程", home)
        self.assertIn("export function cardDataNotice(", home)
        log = (UI / "components/log-panel.js").read_text(encoding="utf-8")
        self.assertIn("history-tasks", log)
        self.assertIn("dev_assets/private/ui/runs/", log)

    def test_recording_folder_entry_is_removed_and_player_guide_remains(self):
        support = (UI / "components/support-settings.js").read_text(encoding="utf-8")
        self.assertIn('actions.support?.("open_guide")', support)
        protocol = json.loads((UI / "protocol.json").read_text(encoding="utf-8"))
        ops = protocol["commands"]["app.support"]["params"]["properties"]["op"]["enum"]
        self.assertNotIn("open_videos", ops)
        self.assertIn("open_guide", ops)
        host = (ROOT / "browser_host/Ui/UiSupport.cs").read_text(encoding="utf-8")
        self.assertNotIn('case "open_videos":', host)
        self.assertIn('Path.Combine(_root, "README.md")', host)

    def test_settings_backup_sanitises_and_toggles_owned(self):
        out = run_node("""
import { readFileSync } from 'node:fs';
const schema = JSON.parse(readFileSync('ui/fixtures/schema.json', 'utf8'));
const B = await import('./ui/components/settings-backup.js');
const S = await import('./ui/components/store.js');
const prof = S.profileFromPreset(schema, 'daily');
const state = { profile: prof, prefs: { theme: 'dark', owned_cards: { p: ['1010010010'], s: [] } }, plans: [{ name: '测试方案', preset: 'daily', tasks: prof.tasks, removed_tasks: [] }] };
const full = B.buildExportPayload(state, { includeOwned: true });
const slim = B.buildExportPayload(state, { includeOwned: false });
const parsed = B.parseImportPayload(JSON.stringify(full), schema);
const bad = B.parseImportPayload('{"bad":true}', schema);
console.log(JSON.stringify({
  hasOwned: Boolean(full.profile.prefs.owned_cards),
  noOwned: !('owned_cards' in slim.profile.prefs),
  plans: parsed.plans?.map((p) => p.name),
  ok: parsed.ok,
  badOk: bad.ok,
  unknown: B.parseImportPayload(JSON.stringify({schema_version:1, removed_tasks:[], tasks:[
    {name:'constructor', option:{}}, {name:'Shop', enabled:true, option:{constructor:'abc'}}
  ]}), schema).profile.tasks.filter(t => t.enabled).map(t => [t.name, Object.hasOwn(t.option,'constructor')]),
  invalidCards: ['bad', {p:['2010010010']}, {s:['2010010010'], details:{'2010010010':{level:101}}}].map(owned_cards =>
    B.parseImportPayload(JSON.stringify({schema_version:1, tasks:[], prefs:{owned_cards}}), schema).ok),
  empty: B.parseImportPayload(JSON.stringify({version:1, profile:{}}), schema).ok,
}));
""")
        self.assertTrue(out["hasOwned"])
        self.assertTrue(out["noOwned"])
        self.assertTrue(out["ok"])
        self.assertEqual(out["plans"], ["测试方案"])
        self.assertFalse(out["badOk"])
        self.assertFalse(out["empty"])
        self.assertEqual(out["unknown"], [["Shop", False]])
        self.assertEqual(out["invalidCards"], [False, False, False])


if __name__ == "__main__":
    unittest.main()
