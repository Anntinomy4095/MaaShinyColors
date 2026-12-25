"""新手指引（ui/components/guide.js、guide-steps.js）：按安装情况与资源状态给出的步骤、说明卡位置、本机记录。
Node + tests/fixtures/ui/fake_dom.mjs；无浏览器、无游戏输入。"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "ui"
PRELUDE = (
    "import './tests/fixtures/ui/fake_dom.mjs';"
    "globalThis.HTMLElement ||= class {}; globalThis.customElements ||= { define() {}, get() { return null; } };"
    "const store = {}; globalThis.localStorage = { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } };"
    "globalThis.window ||= globalThis; window.localStorage = globalThis.localStorage;"
    "const S = await import('./ui/components/guide-steps.js'); const G = await import('./ui/components/guide.js');"
    "const { SETUPS } = await import('./ui/fixtures/setup-states.js');"
)


def read(path):
    return (UI / path).read_text(encoding="utf-8")


def run_node(body):
    result = subprocess.run(["node", "--input-type=module", "-e", PRELUDE + body], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class GuideTests(unittest.TestCase):
    def test_steps_follow_the_install_and_resource_state(self):
        out = run_node(
            "const keys = (kind, name) => S.guideSteps(kind, SETUPS[name]).map((s) => s.key);"
            "console.log(JSON.stringify({ missing: keys('fresh', 'missing'), ready: keys('fresh', 'ready'), busy: keys('fresh', 'downloading'),"
            " paused: keys('fresh', 'paused'), broken: keys('fresh', 'incomplete'), up: keys('upgrade', 'upgrade'), upMissing: keys('upgrade', 'upgrade-missing'),"
            " old: S.guideSteps('fresh', { connected: true }).map((s) => s.key) }));")
        self.assertEqual(out["missing"][:3], ["connect", "data", "today"])       # the download comes before everything that needs it
        self.assertLess(out["missing"].index("data"), out["missing"].index("cards"))
        self.assertLess(out["missing"].index("cards"), out["missing"].index("produce"))
        self.assertEqual((out["busy"], out["paused"]), (out["missing"], out["missing"]))
        self.assertNotIn("data", out["ready"])                                   # nothing to download
        self.assertNotIn("data", out["old"])                                     # this build cannot download it
        self.assertEqual(out["broken"], ["recognition", *out["missing"]])
        self.assertNotIn("connect", out["up"])                                   # an upgrade shows only what changed
        self.assertIn("data", out["upMissing"])
        self.assertLess(len(out["up"]), len(out["ready"]))

    def test_missing_card_data_explains_itself_and_offers_the_download(self):
        out = run_node(
            "const view = (name) => S.stepView(S.guideSteps('fresh', SETUPS.missing).find((s) => s.key === 'data'), { host: SETUPS[name] });"
            "const broken = S.stepView(S.guideSteps('fresh', SETUPS.incomplete)[0], { host: SETUPS.incomplete });"
            "console.log(JSON.stringify({ missing: view('missing'), busy: view('downloading'), paused: view('paused'), ready: view('ready'), broken }));")
        missing = out["missing"]
        self.assertEqual(missing["action"], {"label": "下载", "run": "cardLibraryUpdate"})
        self.assertIn("安装包未附带", missing["text"])                                              # what it is and why it is not here
        facts = dict(missing["facts"])
        for feature in ("扫描持有卡", "推荐编队", "Produce"):
            self.assertIn(feature, facts["需要"])
        self.assertIn("日常任务", facts["不影响"])
        self.assertEqual(out["paused"]["action"]["run"], "cardLibraryResume")
        self.assertIsNone(out["busy"]["action"])                                                 # under way: the button is 下一步 again
        self.assertIsNone(out["ready"]["action"])
        self.assertEqual(out["broken"]["action"]["run"], "openReleases")                         # not downloadable in the app
        self.assertIn("MaaShinyColors.zip", json.dumps(out["broken"]["facts"], ensure_ascii=False))

    def test_every_step_points_at_a_tab_and_an_element_the_pages_draw(self):
        steps = run_node("console.log(JSON.stringify(['fresh', 'upgrade'].flatMap((k) => S.guideSteps(k, SETUPS.incomplete)).map((s) => ({ key: s.key, tab: s.tab, at: s.at }))));")
        source = "\n".join(p.read_text(encoding="utf-8") for p in (UI / "components").glob("*.js") if not p.name.startswith("guide"))
        header = read("components/header.js")
        for step in steps:
            self.assertIn(f'key: "{step["tab"]}"', header, step["key"])
            for name in re.findall(r"\.([a-z][\w-]+)|='([\w-]+)'", " ".join(step["at"])):
                self.assertIn(name[0] or name[1], source, step["key"])

    def test_stop_step_draws_a_sample_run_without_touching_the_state(self):
        out = run_node(
            "const { liveModel } = await import('./ui/components/live-panel.js');"
            "const state = { run: { active: false }, host: { connected: true }, activeTab: 'live', schema: { tasks: [] } }, before = JSON.stringify(state);"
            "const shown = S.demoRun(state), model = liveModel(shown), step = S.guideSteps('fresh', SETUPS.ready).find((s) => s.demo);"
            "console.log(JSON.stringify({ same: JSON.stringify(state) === before, active: shown.run.active, state: model.state, done: model.progress, tab: step.tab, also: step.also,"
            " view: S.stepView(step, { host: {} }), others: S.guideSteps('fresh', SETUPS.ready).filter((s) => s.demo).length }));")
        self.assertTrue(out["same"])
        self.assertEqual((out["active"], out["state"], out["done"]), (True, "running", {"done": 2, "total": 5}))
        self.assertEqual((out["tab"], out["also"], out["others"]), ("live", [".app-header .btn-emergency"], 1))
        self.assertTrue(out["view"]["demo"])                                       # marked 示例画面 on the card
        self.assertEqual([name for name, _ in out["view"]["facts"]], ["停止", "紧急停止"])
        app = read("app.js")
        self.assertIn("const drawn = () => (guideDemo ? demoRun(store.get()) : store.get());", app)
        self.assertIn("if (!guideDemo && !visibleTabs(state)", app)               # the sample is never written into the store
        self.assertIn("leave: () => { guideDemo = false;", app)

    def test_task_settings_and_separate_window_are_taught(self):
        out = run_node(
            "const get = (host) => S.guideSteps('fresh', host).map((s) => s.key);"
            "const split = (side) => { const host = { window_layout: { supported: true, panel_side: side } }; return S.stepView(S.guideSteps('fresh', host).find((s) => s.key === 'split'), { host }).text; };"
            "console.log(JSON.stringify({ on: get({ window_layout: { supported: true, panel_side: 'right' } }), off: get({}), docked: split('right'), detached: split('detached'),"
            " open: S.guideSteps('fresh', {}).find((s) => s.key === 'detail').open }));")
        self.assertIn("split", out["on"])
        self.assertNotIn("split", out["off"])                     # hosts that cannot move the panel have no such button
        self.assertIn("拆分为独立窗口", out["docked"])
        self.assertIn("放回游戏窗口", out["detached"])
        self.assertEqual(out["open"], "Training")
        self.assertLess(out["on"].index("tasks"), out["on"].index("detail"))

    def test_card_stays_on_screen_clear_of_the_target_and_the_tabs(self):
        out = run_node(
            "const card = { w: 328, h: 130 }, cases = [[{ x: 6, y: 100, w: 388, h: 200 }, 400, 788, 96], [{ x: 258, y: 6, w: 60, h: 28 }, 400, 788, 96],"
            " [{ x: 6, y: 480, w: 388, h: 290 }, 400, 788, 96], [{ x: 18, y: 170, w: 350, h: 440 }, 1000, 700, 96], [{ x: 6, y: 100, w: 388, h: 440 }, 400, 560, 96]];"
            "console.log(JSON.stringify(cases.map(([hole, w, h, top]) => ({ hole, view: [w, h], top, at: G.placeCard(hole, card, { w, h }, top) }))));")
        self.assertEqual([c["at"]["side"] for c in out], ["below", "below", "above", "right", "inside"])
        for case in out:
            at, hole, (width, height) = case["at"], case["hole"], case["view"]
            self.assertGreaterEqual(at["x"], 12)
            self.assertLessEqual(at["x"] + 328, width - 12)
            self.assertGreaterEqual(at["y"], case["top"])
            self.assertLessEqual(at["y"] + 130, height - 12)
            if at["side"] != "inside":
                apart = (at["x"] >= hole["x"] + hole["w"] or at["x"] + 328 <= hole["x"] or at["y"] >= hole["y"] + hole["h"] or at["y"] + 130 <= hole["y"])
                self.assertTrue(apart, case)

    def test_install_kind_is_kept_until_the_guide_was_seen(self):
        out = run_node(
            "const first = G.savedKind(() => S.guideKind({ schema_version: 1 }, []));"
            "const again = G.savedKind(() => S.guideKind({ tasks: [{}] }, []));"   # closed half way; the profile was saved meanwhile
            "const seen = G.guideSeen(); store['sc-ui-guide'] = JSON.stringify({ version: G.GUIDE_VERSION, kind: 'fresh' });"
            "console.log(JSON.stringify({ first, again, seen, after: G.guideSeen(), runs: S.guideKind({}, [{}]), saved: S.guideKind({ tasks: [{}] }) }));")
        self.assertEqual(out, {"first": "fresh", "again": "fresh", "seen": False, "after": True, "runs": "upgrade", "saved": "upgrade"})

    def test_two_choices_and_no_app_button_is_pressed(self):
        guide, app = read("components/guide.js"), read("app.js")
        self.assertIn("跳过，我已完全理解", guide)
        self.assertIn("下一步", guide)
        self.assertIn("showModal()", guide)                       # the page behind takes no input
        self.assertNotRegex(guide, r"\.click\(\)|startRun|runStart")
        self.assertEqual(set(re.findall(r'run: "(\w+)"', read("components/guide-steps.js"))), {"openReleases", "cardLibraryUpdate", "cardLibraryResume"})
        self.assertIn("running() || context().tab !== steps[index].tab", guide)   # a run or a 283 takeover ends it
        self.assertIn("guideSeen()", app)
        self.assertIn('href="styles/guide.css"', read("index.html"))
        self.assertIn('"about-tour"', read("components/support-settings.js"))


if __name__ == "__main__":
    unittest.main()
