"""「运行中」 live view (ui/components/live-panel.js)."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "ui"
NODE = shutil.which("node")


def run_node(body, data):
    script = ("import './tests/fixtures/ui/fake_dom.mjs';"
              "globalThis.HTMLElement ||= class { constructor() { this.childNodes = []; } replaceChildren(...x) { this.childNodes = x; } append(...x) { this.childNodes.push(...x); } };"
              "const _ce = new Map();"
              "globalThis.customElements ||= { define(n, c) { _ce.set(n, c); }, get(n) { return _ce.get(n) || null; } };"
              "const m = await import('./ui/components/live-panel.js');"
              "const data = JSON.parse(process.argv[1]);" + body)
    result = subprocess.run([NODE, "--input-type=module", "-e", script, json.dumps(data, ensure_ascii=False)],
                            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


def snapshot(**over):
    base = {"version": 1, "run_id": "r1", "state": "running", "tasks": [{"name": "Wing", "label": "W.I.N.G.", "state": "running", "text": "进行中"}],
            "current": "Wing", "step": "打开日程", "progress": {"done": 0, "total": 1}, "clicks": {"used": 3, "cap": 170},
            "elapsed_s": 75, "age_s": 1, "wing": {"season": 1, "weeks_left": 6, "stats": {"Vo": 150, "Da": "x"}, "sp": 60,
                                                   "decision": {"chosen": "Vo 课程（支援 3 人）", "options": [{"label": "A", "score": 1, "chosen": True}] * 9},
                                                   "events": [{"kind": "evil", "text": "t"}] * 20}}
    base.update(over)
    return base


S283 = {"season": 1, "week": 8, "screen": "battle_stage", "acts": 12,
        "insights": ["センスの芽生え", "", 5, "日課のトレーニング"],
        "battle": {"kind": "stage", "turn": 3, "confirm_left": 2, "change_left": 1, "mental": 186, "zone": "weird",
                   "gap": 1240, "tier": "great", "attr": "Vi", "multiplier": 4.5,
                   "hand": [{"rank": 1, "position": "S", "selected": True}, {"rank": None, "position": None, "hidden": True},
                            {"rank": 14, "position": "L"}],
                   "advice": {"kind": "play", "cards": [0, 2, 7], "role": "flush", "points": 1480, "zone": True, "plan_total": 900},
                   "alternatives": [{"kind": "play", "cards": [0], "role": "pair", "points": 620},
                                    {"kind": "change", "cards": [1, 2], "role": "change", "points": None},
                                    {"kind": "play", "cards": [2], "role": "high_card", "points": 10},
                                    {"kind": "play", "cards": [0, 2], "role": "two_pair", "points": 5},
                                    {"kind": "play", "cards": [9], "role": "pair", "points": 5}]}}


@unittest.skipUnless(NODE, "node not installed")
class LiveModelTests(unittest.TestCase):
    def test_banner_translates_team_step_from_older_host(self):
        out = run_node(
            "const state = { host: { run_live: data.raw }, activeTab: 'tasks' };"
            "const banner = m.liveBanner(state, {});"
            "console.log(JSON.stringify([banner.textContent, data.raw.step]));",
            {"raw": snapshot(step="核对参加ユニット · ユニット12")})
        self.assertIn("核对参赛编队 · 编队 12", out[0])
        self.assertEqual(out[1], "核对参加ユニット · ユニット12")

    def test_clean_live_validates_and_bounds(self):
        out = run_node("const c = m.cleanLive(data.raw); console.log(JSON.stringify({c, bad: m.cleanLive({version: 2}), none: m.cleanLive(null)}));",
                       {"raw": snapshot()})
        c = out["c"]
        self.assertIsNone(out["bad"])
        self.assertIsNone(out["none"])
        self.assertEqual(c["wing"]["stats"], {"Vo": 150})            # non-integer reading dropped, never guessed
        self.assertEqual(len(c["wing"]["decision"]["options"]), 4)
        self.assertEqual(len(c["wing"]["events"]), 12)
        self.assertEqual(c["wing"]["events"][0]["kind"], "info")     # unknown kinds are neutral
        fail = run_node("console.log(JSON.stringify(m.cleanLive(data.raw)));",
                        {"raw": snapshot(wing={"events": [{"kind": "fail", "text": "失败 Vo−8"}]})})
        self.assertEqual(fail["wing"]["events"][0]["kind"], "fail")      # a failed lesson
        self.assertEqual(c["clicks"], {"used": 3, "cap": 170})

    def test_running_stale_and_finished_windows(self):
        body = ("const r = (raw, run) => { const mo = m.liveModel({ host: { run_live: raw }, run: run || {}, taskStatus: {} });"
                " return mo ? [mo.state, mo.stale, m.liveRunning(mo)] : null; };"
                "console.log(JSON.stringify(data.cases.map(([raw, run]) => r(raw, run))));")
        cases = [[snapshot(), None], [snapshot(age_s=500), None], [snapshot(age_s=500), {"active": True, "id": "r1"}],
                 [snapshot(state="finished", age_s=60), None], [snapshot(state="finished", age_s=4000), None]]
        out = run_node(body, {"cases": cases})
        self.assertEqual(out[0], ["running", False, True])
        self.assertIsNone(out[1])                                     # a crashed run's old file: no takeover
        self.assertEqual(out[2], ["running", True, False])            # our own run: shown, marked stale, no takeover
        self.assertIsNone(out[3])                                     # a finished run: the tab hides again
        self.assertIsNone(out[4])

    def test_crashed_own_run_hides_immediately_and_derived_uses_outcome_text(self):
        body = ("import { outcomeText } from './ui/components/outcomes.js';"
                "const crashed = m.liveModel({ host: { run_live: data.raw }, run: { active: false, id: data.raw.run_id }, taskStatus: {} });"
                "const derived = m.liveModel({ host: {}, run: { active: true, id: 'd1', tasks: ['Shop'] },"
                " taskStatus: { Shop: { status: 'failed', reason: 'maintenance' } }, schema: { tasks: [] }, annotations: { tasks: { Shop: { name: '商店' } } } });"
                "console.log(JSON.stringify({ crashed, tip: derived?.tasks?.[0]?.text, mapped: outcomeText('maintenance', 'Shop') }));")
        out = run_node(body, {"raw": snapshot(run_id="r1", state="running", age_s=1)})
        self.assertIsNone(out["crashed"])
        self.assertEqual(out["tip"], out["mapped"])

    def test_derived_queue_without_run_live(self):
        body = ("const st = { host: {}, run: { active: true, id: 'u1', tasks: ['Shop', 'Training'] }, taskStatus: { Shop: { status: 'succeeded' }, Training: { status: 'running' } },"
                " schema: { tasks: [] }, annotations: { tasks: { Shop: { name: '商店' }, Training: { name: '训练' } } } };"
                "const mo = m.liveModel(st); console.log(JSON.stringify(mo));")
        mo = run_node(body, {})
        self.assertEqual([t["state"] for t in mo["tasks"]], ["done", "running"])
        self.assertEqual(mo["step"], "训练")
        self.assertEqual(mo["progress"], {"done": 1, "total": 2})

    def test_finished_segment_keeps_active_gui_run_visible(self):
        body = ("const st = { host: { run_live: data.raw }, run: { active: true, id: 'gui1', tasks: ['Wing'] },"
                " taskStatus: { Wing: { status: 'running' } }, schema: { tasks: [] }, annotations: { tasks: {} } };"
                "const running = m.liveModel(st); st.run.stopping = true; const stopping = m.liveModel(st);"
                "st.run.active = false; console.log(JSON.stringify({running, stopping, ended: m.liveModel(st)}));")
        out = run_node(body, {"raw": snapshot(state="finished")})
        self.assertTrue(out["running"]["derived"])
        self.assertEqual(out["running"]["state"], "running")
        self.assertEqual(out["running"]["current"], "Wing")
        self.assertEqual(out["stopping"]["state"], "stopping")
        self.assertIsNone(out["ended"])

    def test_live_key_ignores_clock_fields(self):
        body = ("const k = (raw) => m.liveKey({ host: { run_live: raw }, run: {}, taskStatus: {} });"
                "console.log(JSON.stringify([k(data.a) === k(data.b), k(data.a) === k(data.c)]));")
        out = run_node(body, {"a": snapshot(), "b": snapshot(elapsed_s=99, age_s=3, updated_at="x"), "c": snapshot(step="选择休息")})
        self.assertEqual(out, [True, False])

    def test_stage283_section_is_validated_and_shown_only_for_its_task(self):
        raw = snapshot(tasks=[{"name": "Stage283Auto", "label": "283 Stage", "state": "running", "text": "进行"}],
                       current="Stage283Auto", wing=None, stage283=S283)
        body = ("const c = m.cleanLive(data.raw);"
                "const shown = m.s283Page(m.liveModel({ host: { run_live: data.raw }, run: {}, taskStatus: {} }));"
                "const other = m.s283Page(m.cleanLive({ ...data.raw, current: 'Wing' }));"
                "const labels = [{kind: 'change', role: 'change'}, {kind: 'play', role: 'blind'}, {kind: 'play', role: 'full_house'},"
                " {kind: 'play', role: null}].map(m.s283PlayLabel);"
                "console.log(JSON.stringify({ s: c.stage283, shown, other, labels }));")
        out = run_node(body, {"raw": raw})
        s = out["s"]
        self.assertTrue(out["shown"])
        self.assertFalse(out["other"])                                         # only while Stage283Auto is the current task
        self.assertEqual(out["labels"], ["换牌", "盲出", "葫芦", "出牌"])
        self.assertEqual([i["name"] for i in s["insights"]], ["センスの芽生え", "日課のトレーニング"])
        b = s["battle"]
        self.assertEqual(len(b["hand"]), 3)
        self.assertEqual(b["hand"][1], {"rank": None, "position": None, "hidden": True, "selected": False})
        self.assertIsNone(b["hand"][2]["rank"])                                # 14 is not a rank
        self.assertEqual(b["advice"]["cards"], [0, 2])                          # out-of-hand index 7 dropped
        self.assertTrue(b["advice"]["zone"])
        self.assertEqual(b["advice"]["planTotal"], 900)
        self.assertEqual(len(b["alternatives"]), 3)                             # at most three
        self.assertIsNone(b["zone"])                                            # unknown zone state
        none = run_node("console.log(JSON.stringify(m.cleanLive(data.raw).stage283));", {"raw": snapshot()})
        self.assertIsNone(none)

    def test_stage283_twenty_card_hand_preserves_late_card_advice(self):
        battle = {"hand": [{"rank": i % 13 + 1, "position": "S"} for i in range(20)],
                  "advice": {"cards": [10, 11, 12, 13, 19], "role": "straight", "points": 100},
                  "alternatives": [{"cards": [18, 19], "role": "pair", "points": 50}]}
        out = run_node("const c = m.cleanLive(data.raw).stage283; console.log(JSON.stringify(c.battle));",
                       {"raw": snapshot(stage283={"battle": battle})})
        self.assertEqual(len(out["hand"]), 20)
        self.assertEqual(out["advice"]["cards"], [10, 11, 12, 13, 19])
        self.assertEqual(out["alternatives"][0]["cards"], [18, 19])

    def test_stage283_run_uses_the_shared_stage_page(self):
        enriched = {
            **S283,
            "insights": [{"name": "センスの芽生え", "zh": "感性萌芽", "stars": 1, "kind": "sense", "short": "感性+4"}, "日課のトレーニング"],
            "insight_max": 5, "insight_count": 2,
            "battle": {
                **S283["battle"], "turn_max": 5,
                "target": {"current": 2760, "success": 1500, "great": 4000, "gap": 1240, "tier": "great"},
                "hand": [{"rank": 1, "position": "S", "selected": True, "marks": ["+t20", "r"], "selectable": True},
                         {"rank": 9, "position": "L", "selected": False, "marks": ["x"], "selectable": False},
                         {"rank": None, "position": None, "hidden": True}],
                "advice": {"kind": "play", "cards": [0], "role": "high_card", "points": 1300, "zone": True, "plan_total": 300,
                           "terms": {"technique": 50, "sense": 6, "zone": 1.5}, "gains": {"センスの芽生え": 400},
                           "outlook": [{"turn": 3, "attr": "Vi", "value": 4.5, "known": True},
                                       {"turn": 4, "attr": None, "value": 3.5, "known": False}], "omitted": ["?"]},
                "alternatives": [{"kind": "change", "cards": [1, 2], "role": "change", "points": None}],
            },
        }
        body = (
            "const calls = [];"
            "const show = (raw, run = { active: true, id: 'r1', tasks: ['Stage283Auto'] }) => { const panel = new (customElements.get('sc-live-panel'))();"
            " panel.data = { state: { host: { run_live: raw }, run, taskStatus: {}, prefs: {}, logs: [], runs: [], logView: 'run' },"
            "  actions: { switchStage283ToSemi: () => calls.push('semi'), stopRun: () => calls.push('stop') } }; return panel.childNodes[0]; };"
            "const key = (n, k) => n?.dataset?.focusKey === k ? n : (n?.childNodes || []).reduce((a, x) => a || key(x, k), null);"
            "const all = (n, cls) => { const out = []; const walk = (x) => { for (const c of x.childNodes || []) { if ((c.attributes?.class || '').split(/\\s+/).includes(cls)) out.push(c); walk(c); } }; walk(n); return out; };"
            "const el = show(data.raw);"
            "for (const k of ['live-to-semi', 'live-stop']) key(el, k).listeners.click[0]();"
            "const off = show({ ...data.raw, step: '第1季 第8周 · 营业', stage283: { ...data.raw.stage283, battle: null, learn: data.learn, unit: data.unit } });"
            "const ended = show({ ...data.raw, state: 'starting', step: '准备', current: null, stage283: null }, { active: true, id: 'r1', stopping: true });"
            "console.log(JSON.stringify({ text: el.textContent, back: all(all(el, 'hand')[0], 'is-back').length, rest: all(all(el, 'hand')[0], 'is-off').length, pick: all(all(el, 'hand')[0], 'is-pick').map((c) => c.textContent),"
            "  gain: all(all(el, 'stage-perks')[0].childNodes[1], 'perk-gain').map((g) => g.textContent), tally: all(el, 'tally')[0].textContent, alts: all(el, 'alt').map((a) => a.textContent),"
            "  names: all(el, 'perk-name').map((n) => n.textContent), hero: all(el, 'live-hero').length, off: off.textContent, offCards: all(off, 'pcard').length,"
            "  ended: ended.textContent, endStop: key(ended, 'live-stop').textContent, calls }));"
        )
        raw = snapshot(tasks=[{"name": "Stage283Auto", "label": "283 Stage", "state": "running", "text": "进行"}],
                       current="Stage283Auto", wing=None, stage283=enriched)
        out = run_node(body, {"raw": raw,
                              "learn": {"name": "日課のトレーニング", "zh": "日常训练", "verdict": "good", "reason": "+120pt", "short": "技巧+30", "gain": 120},
                              "unit": {"total_bonus": {"Vo": 60, "Da": 20, "Vi": 20}, "main_attr": "Vo", "mental_supports": 1, "exp_supports": 0}})
        for word in ("运行中", "第1季 第8周", "舞台 · TURN 3/5", "1:15", "2,760+1,300", "可达大成功", "+300后续预计", "T4≈×3.5", "出牌策略"):
            self.assertIn(word, out["text"])
        self.assertEqual((out["back"], out["rest"], out["pick"], out["hero"]), (1, 1, ["A技20↻"], 0))
        self.assertEqual(out["names"], ["感性萌芽", "日課のトレーニング"])                 # no translation known: the game name
        self.assertEqual((out["gain"], out["tally"], out["alts"]), (["+400", ""], "技巧50×感性6×Vi4.5×Zone1.5=1,300", ["换牌"]))
        self.assertEqual(out["calls"], ["semi", "stop"])
        for word in ("营业", "建议习得", "日常训练"):
            self.assertIn(word, out["off"])
        self.assertNotIn("主修", out["off"])                                               # 编队加成 is not shown
        self.assertEqual(out["offCards"], 0)
        self.assertIn("准备", out["ended"])                                             # before the first frame: the same page
        self.assertEqual(out["endStop"], "停止中…")


class LiveWiringTests(unittest.TestCase):
    def test_app_header_and_bridge_wiring(self):
        app = (UI / "app.js").read_text(encoding="utf-8")
        self.assertIn('live: "sc-live-panel"', app)
        self.assertIn("liveBanner(state, actions)", app)
        self.assertIn('activeTab: "live", liveTakeover: "pending"', app)     # 开始 takes over at once
        self.assertIn("seen !== model.runId", app)                            # once per run, never pulls back
        header = (UI / "components" / "header.js").read_text(encoding="utf-8")
        self.assertIn('{ key: "live", label: "运行中", live: true }', header)
        self.assertIn("run_live: true", header)                               # volatile: refreshed in place
        bridge = (UI / "components" / "bridge.js").read_text(encoding="utf-8")
        self.assertIn("run_live", bridge)
        self.assertIn('params.get("live") !== "wing"', bridge)
        self.assertIn('params.get("live") === "s283"', bridge)                # preview: one synthetic 283 battle frame
        self.assertIn('params.get("live") === "s283"', app)

    def test_view_has_no_developer_jargon_and_only_the_existing_stop(self):
        js = (UI / "components" / "live-panel.js").read_text(encoding="utf-8")
        self.assertIn('actions.stopRun("cooperative")', js)
        self.assertNotRegex(js, r"bridge\.request|run\.start|spend")
        strings = " ".join(re.findall(r'"([^"\n]*[一-鿿][^"\n]*)"', js))
        for word in ("节点", "node", "intent", "SC.", "run_id"):
            self.assertNotIn(word, strings)
        css = (UI / "styles" / "live.css").read_text(encoding="utf-8")
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b")                      # tokens only

    def test_synthetic_fixture_has_no_private_data(self):
        for name in ("live-demo.js", "live-s283-demo.js"):
            text = (UI / "fixtures" / name).read_text(encoding="utf-8")
            for word in ("dev_assets", ".png", "token", "cookie", "Users", "SC."):
                self.assertNotIn(word, text)
            self.assertIn("made-up", text)


if __name__ == "__main__":
    unittest.main()
