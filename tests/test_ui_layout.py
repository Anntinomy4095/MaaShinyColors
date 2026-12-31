"""2026-10-25 (user): a wider panel switches to the 双栏 layout instead of stretching buttons; 设置 → 外观 → 布局 offers
自动 / 单栏 / 双栏 (per device). 2026-10-26 工作台: tab rail, section list + section, and a 运行 column from 1200 px.
ui/components/layout-mode.js + ui/styles/wide.css."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "ui"


def run_node(script):
    result = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT, capture_output=True, text=True,
                            encoding="utf-8", timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class LayoutModeTests(unittest.TestCase):
    def test_modes_and_thresholds(self):
        out = run_node(
            "const L = await import('./ui/components/layout-mode.js');"
            "const A = await import('./ui/components/appearance-settings.js');"
            "const cases = [['auto', 719], ['auto', 720], ['single', 2000], ['double', 639], ['double', 640], ['bogus', 900]];"
            "console.log(JSON.stringify({ wide: cases.map(([m, w]) => L.isWide(m, w)), labels: L.LAYOUTS.map(([, t]) => t),"
            " mode: L.layoutMode('pc'), summary: [A.appearanceSummary({}, 'right'), A.appearanceSummary({}, 'right', 'double')] }));")
        self.assertEqual(out["wide"], [False, True, False, False, True, True])
        self.assertEqual(out["labels"], ["自动", "单栏", "双栏"])
        self.assertEqual(out["mode"], "auto")                 # unknown values fall back to 自动
        self.assertEqual(out["summary"], ["", "双栏"])   # UI conciseness pass 2026-12-16: defaults (跟随系统) are not named

    def test_tiers(self):
        out = run_node(
            "const L = await import('./ui/components/layout-mode.js');"
            "const cases = [['auto', 719], ['auto', 720], ['auto', 1199], ['auto', 1200], ['single', 1600], ['double', 700]];"
            "console.log(JSON.stringify({ tiers: cases.map(([m, w]) => L.wideTier(m, w)), min: L.ASIDE_MIN }));")
        self.assertEqual(out["tiers"], [None, "md", "md", "aside", None, "md"])
        self.assertEqual(out["min"], 1200)

    def test_log_visibility_and_filters(self):
        out = run_node(
            "globalThis.HTMLElement = class {}; globalThis.customElements = { define() {}, get() {} };"
            "const L = await import('./ui/components/log-panel.js');"
            "const logs = ['info', 'warn', 'error', 'debug'].map((level, i) => ({ level, text: level, task: i % 2 ? 'Shop' : null }));"
            "const f = (filter, prefs = {}) => L.filterLogs(L.visibleLogs({ logs, prefs }), filter).map((l) => l.level);"
            "console.log(JSON.stringify({ shown: [[null, false], [null, true], ['md', true], ['aside', true]].map(([wide, logDrawer]) => L.logsShown({ wide, logDrawer })),"
            " closed: L.logsShown({ wide: 'aside', logDocked: false, logDrawer: true }), all: f({}), issues: f({ level: 'issues' }),"
            " dev: f({}, { developer: true }), task: f({ task: 'Shop' }) }));")
        self.assertEqual(out["shown"], [False, True, True, True])
        self.assertFalse(out["closed"])
        self.assertEqual(out["all"], ["info", "warn", "error"])      # 调试 lines only with 开发者选项
        self.assertEqual(out["issues"], ["warn", "error"])
        self.assertEqual(out["dev"], ["info", "warn", "error", "debug"])
        self.assertEqual(out["task"], ["warn"])

    def test_log_rows_read_as_results(self):
        """The host's lines fold into one row per task; clicks, nodes and codes never reach the player."""
        lines = [
            (0, "info", None, "run", "开始日常，2 个任务"), (1, "info", "Shop", "task_start", "开始"),
            (2, "info", "Shop", "click", "点击 shop-offer-open-1：sent"), (3, "warn", "Shop", "node", "SC.Shop.X 未通过"),
            (81, "info", "Shop", "task_end", "结束：成功"), (82, "info", "MatchSkip", "task_start", "开始"),
            (90, "error", "MatchSkip", "task_end", "结束：失败（nothing_to_do）"), (91, "warn", "MatchSkip", "task_reason", "原因：有不确定的结果"),
            (92, "info", "Startup", "task_start", "开始"), (93, "error", None, "run", "运行结束：有任务失败"), (94, "info", "Shop", "task_start", "开始")]
        logs = [{"ts": f"2026-12-24T10:{t // 60:02d}:{t % 60:02d}+11:00", "level": lv, "task": task, "kind": kind, "text": text} for t, lv, task, kind, text in lines]
        out = run_node("const R = await import('./ui/components/log-rows.js'); const logs = " + json.dumps(logs, ensure_ascii=False) + ";"
                       "const rows = R.logRows(logs);"
                       "console.log(JSON.stringify({ rows: rows.map((r) => [r.task, r.status ?? null, r.text, r.took || '']), dev: R.logRows(logs, { dev: true }).length,"
                       " live: R.logRows(logs.slice(0, 2)).map((r) => r.status ?? null), node: R.logLevel(logs[3]) }));")
        self.assertEqual(out["rows"], [
            [None, None, "开始日常，2 个任务", ""], ["Shop", "succeeded", "", "1 分 20 秒"],
            ["MatchSkip", "uncertain", "有不确定的结果", "8 秒"], ["Startup", None, "", ""],
            [None, None, "运行结束：有任务失败", ""], ["Shop", "running", "", ""]])
        self.assertEqual(out["dev"], 8)
        self.assertEqual(out["live"], [None, "running"])
        self.assertEqual(out["node"], "debug")


@unittest.skipUnless(shutil.which("node"), "node not installed")
class PanelSideTests(unittest.TestCase):
    """2026-10-25 (user): the game window and the control UI can be separated — 面板位置「独立窗口」."""

    def test_detached_side(self):
        out = run_node(
            "const A = await import('./ui/components/appearance-settings.js');"
            "console.log(JSON.stringify({ labels: A.PANEL_SIDES.map(([, t]) => t),"
            " sides: ['right', 'left', 'detached', 'bogus', undefined].map((s) => A.panelSide(s)),"
            " parsed: A.windowLayout({ window_layout: { panel_side: 'detached', supported: true } }),"
            " insets: [5, 99, -3, 'x', undefined].map((top_inset) => A.windowLayout({ window_layout: { top_inset } }).inset),"
            " summary: A.appearanceSummary({}, 'detached') }));")
        self.assertEqual(out["labels"], ["右侧", "左侧", "独立窗口"])
        self.assertEqual(out["sides"], ["right", "left", "detached", "right", "right"])
        self.assertEqual(out["parsed"], {"side": "detached", "supported": True, "inset": 0})
        self.assertEqual(out["insets"], [5, 12, 0, 0, 0])   # px the docked panel starts below the window's top
        self.assertEqual(out["summary"], "独立窗口")   # UI conciseness pass 2026-12-16

if __name__ == "__main__":
    unittest.main()
