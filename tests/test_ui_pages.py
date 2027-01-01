"""Page rework 2026-10-08: 主页, 任务 (+添加任务), W.I.N.G., ノウハウ, 设置.

Locks the summary-first / fold-card structure, the pure helpers behind it, the W.I.N.G. rename and that none of the
new controls writes, starts or sends anything on its own.
"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "ui"

STUBS = "globalThis.HTMLElement ||= class {}; globalThis.customElements ||= { define() {}, get() { return null; } };"


def run_node(script):
    result = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT, capture_output=True, text=True,
                            encoding="utf-8", timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout.strip().splitlines()[-1])


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TaskPageJsTests(unittest.TestCase):
    def test_wing_takeover_ack_is_bound_to_one_run(self):
        result = run_node(STUBS +
            "const { lastRunLine } = await import('./ui/components/wing-panel.js');"
            "const { saveAcks, loadAcks } = await import('./ui/components/acks.js');"
            "let stored; globalThis.localStorage = {setItem: (k,v)=>{stored=v}, getItem: ()=>stored};"
            "saveAcks({...loadAcks(), wingRun:'first'}); const acks = loadAcks();"
            "const run = {mode:'supervised_wing',started_at:'first',tasks:[{name:'AutoProduce',status:'failed'}]};"
            "console.log(JSON.stringify([acks.wingRun,lastRunLine({runs:[run],acks}, {})]));")
        self.assertEqual(result, ["first", None])

    def test_last_run_lines_render_orange_notice_and_route_stage283_home(self):
        out = run_node(STUBS +
            "class FakeNode {}; globalThis.Node = FakeNode;"
            "class FakeEl extends FakeNode {"
            "  constructor(tag) { super(); this.tagName = tag.toUpperCase(); this.dataset = {}; this.style = {}; this.children = []; this._attrs = {}; this._cls = new Set();"
            "    this.classList = { contains: (c) => this._cls.has(c), add: (...a) => a.forEach((c) => this._cls.add(c)), remove: (...a) => a.forEach((c) => this._cls.delete(c)) }; }"
            "  get className() { return [...this._cls].join(' '); }"
            "  set className(v) { this._cls.clear(); String(v || '').split(/\\s+/).filter(Boolean).forEach((c) => this._cls.add(c)); }"
            "  setAttribute(k, v) { this._attrs[k] = String(v); if (k === 'class') this.className = v; }"
            "  getAttribute(k) { return this._attrs[k] ?? null; }"
            "  append(...nodes) { this.children.push(...nodes.filter((n) => n != null && n !== false)); }"
            "  addEventListener() {} querySelector() { return null; }"
            "}"
            "const { h } = await import('./ui/components/dom.js');"
            "const makeEl = (tag) => new FakeEl(tag);"
            "globalThis.document = { createElement: makeEl, createElementNS: (_, t) => makeEl(t), createDocumentFragment: () => makeEl('#frag'), createTextNode: (t) => ({ nodeType: 3, textContent: String(t) }) };"
            "const { lastRunLine } = await import('./ui/components/wing-panel.js');"
            "const { lastStage283RunLine } = await import('./ui/components/stage283-auto.js');"
            "const { attentionItems } = await import('./ui/components/daily-panel.js');"
            "const { saveAcks, loadAcks } = await import('./ui/components/acks.js');"
            "let stored; globalThis.localStorage = { setItem: (k, v) => { stored = v; }, getItem: () => stored };"
            "saveAcks({ ...loadAcks(), s283Run: 'old' }); const acks = loadAcks();"
            "const wFail = { mode: 'supervised_wing', started_at: '2026-12-28T10:00:00Z', tasks: [{ name: 'AutoProduce', status: 'failed', reason: 'options_unsettled' }] };"
            "const wOk = { mode: 'supervised_wing', started_at: '2026-12-28T11:00:00Z', tasks: [{ name: 'AutoProduce', status: 'succeeded' }] };"
            "const sFail = { mode: 'supervised_stage283', started_at: 'new', tasks: [{ name: 'Stage283Auto', status: 'stopped', reason: 'user_stop' }] };"
            "const sAcked = { mode: 'supervised_stage283', started_at: 'old', tasks: [{ name: 'Stage283Auto', status: 'failed' }] };"
            "const sOk = { mode: 'supervised_stage283', started_at: 'ok', tasks: [{ name: 'Stage283Auto', status: 'succeeded' }] };"
            "const failEl = lastRunLine({ runs: [wFail], acks, run: { active: false } }, { dismissWingRun() {}, openLogs() {} });"
            "const okEl = lastRunLine({ runs: [wOk], acks, run: { active: false } }, {});"
            "const sFailEl = lastStage283RunLine({ runs: [sFail], acks }, { dismissS283Run() {}, openLogs() {} });"
            "const sAckedEl = lastStage283RunLine({ runs: [sAcked], acks }, {});"
            "const sOkEl = lastStage283RunLine({ runs: [sOk], acks }, {});"
            "const notes = attentionItems({ taskStatus: { Stage283Auto: { status: 'failed', reason: 'boom' } }, runs: [], acks, ledger: [], profile: { tasks: [] }, schema: { tasks: [] }, host: { connected: true } }, '2026-12-28');"
            "const sNote = notes.find((n) => n.key === 'task:Stage283Auto');"
            "console.log(JSON.stringify({"
            "  wFailNotice: failEl.classList.contains('wing-last-notice'),"
            "  wFailTodo: failEl.children[0].classList.contains('todo'),"
            "  wOkClass: okEl.className,"
            "  sFailNotice: sFailEl.classList.contains('s283a-last-notice'),"
            "  sFailTodo: sFailEl.children[0].classList.contains('todo'),"
            "  sAckedNull: sAckedEl === null,"
            "  sOkNull: sOkEl === null,"
            "  sTab: sNote?.tab || null,"
            "}));")
        self.assertEqual(out, {
            "wFailNotice": True, "wFailTodo": True, "wOkClass": "wing-last",
            "sFailNotice": True, "sFailTodo": True, "sAckedNull": True, "sOkNull": True,
            "sTab": "produce",
        })


    PRELUDE = (STUBS +
               "const m = await import('./ui/components/task-panel.js');"
               "const { readFileSync } = await import('node:fs');"
               "const { profileFromPreset } = await import('./ui/components/store.js');"
               "const schema = JSON.parse(readFileSync('ui/fixtures/schema.json', 'utf8'));"
               "const annotations = JSON.parse(readFileSync('ui/annotations.json', 'utf8'));"
               "const profile = profileFromPreset(schema, 'daily');"
               "const base = { schema, annotations, profile, prefs: {}, run: { active: false }, taskStatus: {}, expanded: [] };"
               "const task = (n) => schema.tasks.find((t) => t.name === n);"
               "const entry = (n) => profile.tasks.find((t) => t.name === n) || { name: n, enabled: true, option: {} };")

    def test_real_host_readiness_does_not_depend_on_preview_entry(self):
        out = run_node(self.PRELUDE +
                       "const ready={...base,policy:{live_input_enabled:true,risk_reference_resolvable:true},"
                       "host:{pipeline_input_enabled:true,host_guard_reason:null},liveEntry:{reopened:false}};"
                       "console.log(JSON.stringify({ready:m.liveConditions(ready),"
                       "blocked:m.liveConditions({...ready,host:{pipeline_input_enabled:false,host_guard_reason:'desktop_locked'}})}));")
        self.assertTrue(all(row["ok"] for row in out["ready"]))
        self.assertEqual([row["text"] for row in out["blocked"] if not row["ok"]],
                         ["宿主允许 Pipeline 输入", "宿主守卫无拒绝"])

    def test_row_summary_is_one_plain_line(self):
        out = run_node(self.PRELUDE +
                       "const shop = entry('Shop');"
                       "const changed = { ...shop, option: { ...shop.option, '商店跳过券': 'No' } };"
                       "console.log(JSON.stringify({ plain: m.rowSummary(base, task('Shop'), shop).text,"
                       " changed: m.rowSummary(base, task('Shop'), changed), startup: m.rowSummary(base, task('Startup'), entry('Startup')).text }));")
        # Consequential defaults stay visible when the task is folded; 商店 says how many goods and the
        # visible reserve, the tooltip keeps each good.
        self.assertEqual(out["plain"], "今日限定 2 件 · 保留 10万")
        self.assertEqual(out["startup"], "")                                         # 2026-10-28: no settings, no line
        self.assertEqual(out["changed"]["changed"], 1)
        self.assertEqual(out["changed"]["text"], "今日限定 1 件 · 保留 10万")
        self.assertIn("跳过券 10マニー：关", out["changed"]["title"])

    def test_mission_summary_shows_the_selected_claim_scope(self):
        out = run_node(self.PRELUDE +
                       "const claim = entry('MissionsClaim');"
                       "console.log(JSON.stringify({ both: m.rowSummary(base, task('MissionsClaim'), claim).text,"
                       " daily: m.rowSummary(base, task('MissionsClaim'), { ...claim, option: { ...claim.option,"
                       " '任务奖励领取': '开启（仅デイリー一括）' } }).text }));")
        self.assertIn("每日+周常", out["both"])
        self.assertIn("仅每日", out["daily"])

    def test_option_groups_follow_headings_or_common_spend_advanced(self):
        out = run_node(self.PRELUDE +
                       "const g = (n, s = base) => m.optionGroups(s, task(n), entry(n)).map((x) => [x.id, x.label, x.rows.length]);"
                       "const dev = { ...base, prefs: { developer: true } };"
                       "console.log(JSON.stringify({ shop: g('Shop'), training: g('Training'), match: g('MatchSkip'), wing: g('AutoProduce'),"
                       " wingDev: g('AutoProduce', dev), startup: g('Startup') }));")
        self.assertEqual(out["shop"], [])                                           # 2026-10-09: no budget option left
        # 2026-10-11 (UI audit #17): only W.I.N.G. (annotation headings) folds; every other task is one flat list
        self.assertEqual(out["training"], [])
        self.assertEqual(out["match"], [])
        # 2026-10-13 (user): no 「开始」 section (可开新局 is fixed to Yes and hidden, even for developers)
        self.assertEqual([x[1] for x in out["wing"]], ["培养目标", "P 偶像与编队", "行动与 SP", "试镜", "事件与道具", "收尾与结算"])
        self.assertEqual(out["wingDev"][-1][1], "高级")                             # developer-only heading
        self.assertNotIn("常用", [x[1] for x in out["wingDev"]])
        self.assertNotIn("开始", [x[1] for x in out["wingDev"]])
        self.assertEqual(out["startup"], [])                                        # nothing to group: plain list

    def test_limited_auditions_share_one_row_of_toggle_chips(self):
        out = run_node("await import('./tests/fixtures/ui/fake_dom.mjs');" + self.PRELUDE +
                       "const d = await import('./ui/components/display.js');"
                       "const { groupField } = await import('./ui/components/option-field.js');"
                       "const { groupSummary } = await import('./ui/components/card-picker.js');"
                       "const e = entry('AutoProduce'), G = '限定试镜';"
                       "const at = (now) => d.optionRows({ ...base, now }, task('AutoProduce'), e).filter((r) => r.group === G || (r.key || '').includes(G));"
                       "const rows = at('2027-01-02T12:00:00+09:00'), keys = rows[0].keys;"
                       "const values = Object.fromEntries(keys.map((k) => [k, schema.options[k].default_case]));"
                       "const off = Object.fromEntries(keys.map((k) => [k, 'No']));"
                       "const sent = [];"
                       "const field = groupField({ state: base, group: G, keys, values, disabled: false, focusKey: 'x', onChange: (c) => sent.push(c) });"
                       "const all = (n) => [n, ...n.childNodes.flatMap(all)];"
                       "const chips = all(field).filter((n) => n.classList?.contains('chip')), tap = (n) => [n.listeners.click].flat().forEach((f) => f({}));"
                       "tap(chips[2]); tap(chips[0]);"
                       "console.log(JSON.stringify({ rows: rows.length, keys, after: at('2027-01-20T12:00:00+09:00').length, sent,"
                       " pressed: chips.map((c) => c.getAttribute('aria-pressed')),"
                       " some: groupSummary(base, G, keys, values), none: groupSummary(base, G, keys, off) }));")
        self.assertEqual(out["rows"], 1)
        self.assertEqual(out["keys"], [f"Produce限定试镜S{n}" for n in range(1, 5)])
        self.assertEqual(out["after"], 0)                                           # the event is over: no row
        self.assertEqual(out["pressed"], ["true", "true", "false", "false"])
        self.assertEqual(out["sent"], [{"Produce限定试镜S3": "Yes"}, {"Produce限定试镜S1": "No"}])
        self.assertEqual((out["some"], out["none"]), ("S1、S2", "不打"))

    def test_attention_collects_results_and_blockers(self):
        out = run_node(self.PRELUDE +
                       "const s = { ...base, taskStatus: { Shop: { status: 'uncertain' }, Training: { status: 'succeeded' },"
                       " MatchSkip: { status: 'guard_refused' } } };"
                       "console.log(JSON.stringify(m.taskAttention(s)));")
        self.assertEqual([(i["key"], i["tone"], i["ack"]) for i in out], [("task:Shop", "uncertain", "Shop"), ("task:MatchSkip", "warning", None)])
        self.assertIn("商店", out[0]["text"])

@unittest.skipUnless(shutil.which("node"), "node not installed")
class WingPageJsTests(unittest.TestCase):
    def test_slot_helpers_and_score_headline(self):
        out = run_node(
            "import { slotLevelText, slotStars } from './ui/components/team-field.js';"
            "import { scoreCardHeadline, scoreCardItems } from './ui/components/wing-score-card.js';"
            "import { readFileSync } from 'node:fs';"
            "const demo = JSON.parse(readFileSync('ui/fixtures/demo-state.json', 'utf8'));"
            "const items = scoreCardItems({ produce: demo.produce });"
            "console.log(JSON.stringify({ s: slotLevelText('S', { level: 60, limit_break: 4 }), p: slotLevelText('P', { level: 60, limit_break: 2 }),"
            " none: slotLevelText('S', null), bad: slotStars(9), head: scoreCardHeadline(items[0].card), n: items.length }));")
        self.assertEqual(out["s"], "Lv60 · 4凸")
        self.assertEqual(out["p"], "2凸")                      # P cards have no Lv
        self.assertEqual(out["none"], "Lv/凸 未填写")           # unknown is said, never 0
        self.assertIsNone(out["bad"])
        self.assertEqual(out["head"], "选 课程 Vo（支援 3 人） · 56.2")  # demo regenerated 2026-10-25 (9c59d8e)
        self.assertEqual(out["n"], 2)


if __name__ == "__main__":
    unittest.main()
