"""设置 → 存储: UI side of host commands storage.status / storage.clean / storage.auto. Node + fake DOM; no
browser, no game input, nothing deleted. Until the host reports status.update.storage the section says 「需更新程序」."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "ui"

PRELUDE = ("import './tests/fixtures/ui/fake_dom.mjs';"
           "globalThis.HTMLElement ||= class {}; globalThis.customElements ||= { define() {} };"
           "const m = await import('./ui/components/storage.js');"
           "const MB = 1024 * 1024;"
           "const cat = (key, bytes, cleanable) => ({ key, bytes, files: 3, cleanable_bytes: cleanable, cleanable_files: cleanable ? 2 : 0 });"
           "const oldAt = Date.now() - 3 * 86400000;"
           "const kind = (key, bytes, cleanable, files = 3) => ({ key, bytes, files, cleanable_bytes: cleanable, cleanable_files: cleanable ? 2 : 0, oldest: new Date(oldAt).toISOString() });"
           "const host = (extra = {}) => ({ storage: { state: 'idle', categories: [cat('samples', 300 * MB, 300 * MB), cat('videos', 2048 * MB, 2048 * MB),"
           " cat('logs', 5 * MB, 0), cat('cache', 4096, 4096)], kinds: [kind('failures', 20 * MB, 20 * MB), kind('diag', 200 * MB, 200 * MB),"
           " kind('manual', 80 * MB, 80 * MB), kind('scanframes', 0, 0, 0), kind('logs', 5 * MB, 0), kind('videos', 2048 * MB, 2048 * MB), kind('cache', 4096, 4096)], other_bytes: 40 * MB, total_bytes: 2393 * MB, auto: { enabled: false, days: 14 }, blocker: null, last: null, ...extra } });"
           "const find = (node, pred, out = []) => { for (const c of node.childNodes || []) { if (pred(c)) out.push(c); find(c, pred, out); } return out; };"
           "const byKey = (node, key) => find(node, (c) => c.dataset?.focusKey === key)[0];")


@unittest.skipUnless(shutil.which("node"), "node not installed")
class StorageUiTests(unittest.TestCase):
    def run_node(self, body):
        result = subprocess.run(["node", "--input-type=module", "-e", PRELUDE + body], cwd=ROOT, capture_output=True, text=True,
                                encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_model_summary_and_old_host(self):
        out = self.run_node(
            "console.log(JSON.stringify({ old: m.storageModel({}), oldSummary: m.storageSummary(m.storageModel({})),"
            " summary: m.storageSummary(m.storageModel(host())),"
            " auto: m.storageSummary(m.storageModel(host({ auto: { enabled: true, days: 7 } }))),"
            " scanning: m.storageSummary(m.storageModel({ storage: { state: 'scanning', categories: null, auto: {} } })),"
            " dflt: m.storageModel({ storage: { categories: [], kinds: [] } }).auto.enabled,"
            " last: m.lastText({ op: 'clean', ok: true, freed_bytes: 35 * MB, files: 120, failed: 0 }),"
            " prune: m.lastText({ op: 'prune', ok: false, freed_bytes: MB, files: 4, failed: 1 }) }));")
        self.assertFalse(out["old"]["supported"])
        self.assertEqual(out["oldSummary"], "需更新程序")
        # UI conciseness pass: the fold head names only the non-default 「自动清理关」
        self.assertEqual(out["summary"], "2.3 GB · 自动清理关")
        self.assertEqual(out["auto"], "2.3 GB")
        self.assertEqual(out["scanning"], "计算中…")
        self.assertTrue(out["dflt"])                               # 2026-12-03: 自动清理 is on unless the host says off
        self.assertEqual(out["last"], "上次清理：释放 35 MB（120 个文件）")
        self.assertIn("1 个未能删除", out["prune"])

    def test_cap_row_kind_rows_and_clean_all(self):
        """空间清理: one row per kind with its own 清理 and 全部清理 over every kind; no cap choice any more."""
        out = self.run_node(
            "globalThis.document.createElement = ((orig) => (tag) => { const el = orig(tag); if (tag === 'dialog') { el.showModal = () => {}; el.close = () => {}; el.remove = () => {}; } return el; })(globalThis.document.createElement);"
            "const calls = []; const actions = { storageStatus() {}, storageClean: (k) => calls.push(['clean', k]),"
            " storageAuto: (e, d, c) => calls.push(['auto', e, d, c]) };"
            "const view = m.storageView({ host: host({ cap_mb: 500 }), run: {} }, actions);"
            "const rowKeys = find(view, (c) => c.dataset?.storage).map((c) => c.dataset.storage);"
            "const row = (k) => find(view, (c) => c.dataset?.storage === k)[0];"
            "byKey(view, 'storage-clean-all').listeners.click[0]();"
            "const dialog = document.body.childNodes.at(-1);"
            "find(dialog, (n) => n.dataset?.storageConfirm === 'all')[0].listeners.click[0]();"
            "byKey(view, 'storage-clean-failures').listeners.click[0]();"
            "find(document.body.childNodes.at(-1), (n) => n.dataset?.storageConfirm === 'failures')[0].listeners.click[0]();"
            "const model = m.storageModel(host({ cap_mb: 500 }));"
            "const empty = m.storageModel({ storage: { ...host().storage, kinds: host().storage.kinds.map((k) => k.key === 'videos' ? kind('videos', 0, 0, 0) : k) } });"
            "const emptyView = m.storageView({ host: { storage: { ...host().storage, kinds: empty.kinds.map((k) => ({ key: k.key, bytes: k.bytes, files: k.files, cleanable_bytes: k.cleanable, cleanable_files: k.cleanableFiles })) } }, run: {} }, actions);"
            "console.log(JSON.stringify({ rowKeys, capRow: Boolean(byKey(view, 'storage-cap-0')),"
            " calls, all: m.allKinds(model).bytes / MB, dialog: dialog.textContent, failures: row('failures').textContent,"
            " failuresTitle: row('failures').getAttribute('title'),"
            " scan: row('scanframes').textContent,"
            " scanDis: byKey(view, 'storage-clean-scanframes').getAttribute('disabled') !== null,"
            " emptyKeys: find(emptyView, (c) => c.dataset?.storage).map((c) => c.dataset.storage) }));")
        self.assertEqual(out["rowKeys"], ["failures", "diag", "manual", "scanframes", "logs", "videos", "cache", "other"])
        self.assertNotIn("videos", out["emptyKeys"])                # no recorder folder -> no 录像 row
        self.assertFalse(out["capRow"])
        self.assertAlmostEqual(out["all"], 2353, places=1)
        self.assertEqual(out["calls"], [["clean", "all"], ["clean", "failures"]])
        self.assertIn("清理全部", out["dialog"])
        self.assertIn("删除后不能恢复", out["dialog"])            # UI conciseness pass 2026-12-16: what is kept is the tooltip
        self.assertIn("失败截图", out["failures"])
        self.assertNotIn("3 个文件 · 最早 3 天前", out["failures"])
        self.assertIn("3 个文件 · 最早 3 天前", out["failuresTitle"])
        self.assertIn("20 MB", out["failures"])
        self.assertTrue(out["scanDis"])                             # nothing cleanable

    def test_view_buttons_blockers_and_actions(self):
        out = self.run_node(
            "const calls = [];"
            "const actions = { storageStatus: (r) => calls.push(['status', r]), storageClean: (k) => calls.push(['clean', k]),"
            " storageAuto: (e, d) => calls.push(['auto', e, d]) };"
            "const view = m.storageView({ host: host(), run: {} }, actions);"
            "const dis = (key, v = view) => byKey(v, key)?.getAttribute('disabled') !== null;"
            "byKey(view, 'storage-auto').listeners.click[0]();"
            "byKey(view, 'storage-refresh').listeners.click[0]();"
            "const running = m.storageView({ host: host(), run: { active: true } }, actions);"
            "const recording = m.storageView({ host: host({ blocker: 'video_active' }), run: {} }, actions);"
            "const scanning = m.storageView({ host: { storage: { state: 'scanning', categories: null, auto: {} } }, run: {} }, actions);"
            "const old = m.storageView({ host: {}, run: {} }, actions);"
            "console.log(JSON.stringify({ text: view.textContent, calls,"
            " samples: dis('storage-clean-diag'), logs: dis('storage-clean-logs'),"
            " running: dis('storage-clean-diag', running), allRunning: dis('storage-clean-all', running), all: dis('storage-clean-all'),"
            " recording: recording.textContent, recDis: dis('storage-clean-videos', recording),"
            " scanning: scanning.textContent, scanDis: dis('storage-clean-videos', scanning), old: old.textContent }));")
        # UI conciseness pass: the switch name is just 自动清理 (details in its tooltip)
        for label in ("失败截图", "诊断样本", "手动采样", "录像", "运行记录", "全部清理", "其他", "自动清理", "200 MB", "2.0 GB"):
            self.assertIn(label, out["text"])
        self.assertIn(["status", False], out["calls"])          # opening the section asks the host (throttled in app.js)
        self.assertIn(["auto", True, 7], out["calls"])          # the switch sends the fixed 7-day compat value
        self.assertIn(["status", True], out["calls"])
        self.assertFalse(out["samples"])
        self.assertTrue(out["logs"])                              # nothing cleanable (recent logs are kept)
        self.assertTrue(out["running"] and out["allRunning"])
        self.assertFalse(out["all"])
        self.assertIn("正在录像", out["recording"])
        self.assertTrue(out["recDis"])
        self.assertIn("计算中…", out["scanning"])
        self.assertTrue(out["scanDis"])
        self.assertIn("需更新程序", out["old"])

    def test_auto_clean_switch_is_a_plain_toggle(self):
        # 2026-12-03: one switch, default on, no confirmation, no retention days
        out = self.run_node(
            "const calls = []; const actions = { storageStatus() {}, storageAuto: (e, d) => calls.push(['auto', e, d]) };"
            "const on = m.storageView({ host: host({ auto: { enabled: true } }), run: {} }, actions);"
            "const off = m.storageView({ host: host({ auto: { enabled: false } }), run: {} }, actions);"
            "byKey(on, 'storage-auto').listeners.click[0](); byKey(off, 'storage-auto').listeners.click[0]();"
            "console.log(JSON.stringify({ calls, days: Boolean(byKey(on, 'storage-days-7')), text: on.textContent }));")
        self.assertEqual(out["calls"], [["auto", False, 7], ["auto", True, 7]])
        self.assertFalse(out["days"])
        self.assertIn("自动清理", out["text"])
        self.assertNotIn("自动清理（", out["text"])          # UI conciseness pass 2026-12-16: no bracketed explanation

    def test_confirm_dialog_states_what_and_size(self):
        out = self.run_node(
            "globalThis.document.createElement = ((orig) => (tag) => { const el = orig(tag); if (tag === 'dialog') { el.showModal = () => {}; el.close = () => {}; el.remove = () => {}; } return el; })(globalThis.document.createElement);"
            "const calls = [];"
            "const c = m.storageModel(host()).kinds[5];"
            "const dialog = m.openStorageConfirm(c, { onConfirm: () => calls.push('confirm') });"
            "const cancel = find(dialog, (n) => n.dataset?.storageCancel)[0]; cancel.listeners.click[0]();"
            "const before = calls.length;"
            "const ok = find(dialog, (n) => n.dataset?.storageConfirm === 'videos')[0]; ok.listeners.click[0]();"
            "console.log(JSON.stringify({ text: dialog.textContent, before, calls }));")
        self.assertIn("清理录像", out["text"])
        self.assertIn("录像文件（MP4） · 2 个文件", out["text"])
        # UI conciseness pass: object + core consequence in one line; what is kept moved to the tooltip
        self.assertNotIn("任务、设置和登录不受影响", out["text"])
        self.assertIn("约 2.0 GB", out["text"])
        self.assertIn("删除后不能恢复", out["text"])
        self.assertEqual(out["before"], 0)
        self.assertEqual(out["calls"], ["confirm"])

    def test_hand_cache_row_cleans_like_the_others(self):
        out = self.run_node(
            "const calls = []; const view = m.storageView({ host: host(), run: {} }, { storageStatus() {}, storageClean: (k) => calls.push(k) });"
            "const row = find(view, (n) => n.dataset?.storage === 'cache')[0];"
            "console.log(JSON.stringify({ text: row.textContent, disabled: byKey(view, 'storage-clean-cache').disabled ?? null }));")
        self.assertIn("手牌识别", out["text"])
        self.assertIn("4 KB", out["text"])
        self.assertIsNone(out["disabled"])

    def test_settings_panel_uses_storage_and_app_sends_protocol_commands(self):
        panel = (UI / "components" / "settings-panel.js").read_text(encoding="utf-8")
        self.assertIn('key: "settings-data", title: "数据与存储"', panel)
        self.assertIn("storageView(state, actions)", panel)
        app = (UI / "app.js").read_text(encoding="utf-8")
        self.assertIn('bridge.request("storage.clean", { category, confirmed: true })', app)
        self.assertIn('bridge.request("storage.auto", { enabled: Boolean(enabled), days })', app)
        protocol = json.loads((UI / "protocol.json").read_text(encoding="utf-8"))
        clean = protocol["commands"]["storage.clean"]["params"]
        self.assertEqual(clean["properties"]["confirmed"], {"const": True})
        self.assertEqual(clean["properties"]["category"]["enum"],
                         ["samples", "videos", "logs", "cache", "diagnostics", "failures", "diag", "manual", "scanframes", "all"])
        self.assertNotIn("cap_mb", protocol["commands"]["storage.auto"]["params"]["properties"])
        self.assertEqual(protocol["commands"]["storage.auto"]["params"]["properties"]["days"]["enum"], [7, 14, 30])
        self.assertIn("storage", protocol["events"]["status.update"]["data"]["properties"])
        mirror = (UI / "protocol.js").read_text(encoding="utf-8")
        self.assertIn('"storage.clean"', mirror)
        bridge = (UI / "components" / "bridge.js").read_text(encoding="utf-8")
        self.assertIn('case "storage.clean":', bridge)   # the preview never deletes


    def test_knowhow_reset_requires_confirm_and_is_disabled_while_scanning(self):
        out = self.run_node(
            "globalThis.document.createElement = ((orig) => (tag) => { const el = orig(tag); if (tag === 'dialog') { el.showModal = () => {}; el.close = () => {}; el.remove = () => {}; } return el; })(globalThis.document.createElement);"
            "const calls = []; const actions = { knowhowReset: () => calls.push('reset') };"
            "const view = m.storageView({ host: host({ knowhow_reset: true }), run: {} }, actions);"
            "byKey(view, 'knowhow-reset').listeners.click[0]();"
            "const before = calls.length; const dialog = document.body.childNodes.at(-1);"
            "find(dialog, (n) => n.textContent === '备份并清空' && n.listeners?.click)[0].listeners.click[0]();"
            "const scanning = m.storageView({ host: host({ knowhow_reset: true, blocker: 'knowhow_scan_active' }), run: {} }, actions);"
            "const previous = m.storageView({ host: host(), run: {} }, actions);"
            "console.log(JSON.stringify({ before, calls, blocked: byKey(scanning, 'knowhow-reset').getAttribute('disabled') !== null, previous: Boolean(byKey(previous, 'knowhow-reset')) }));")
        self.assertEqual(out["before"], 0)
        self.assertEqual(out["calls"], ["reset"])
        self.assertTrue(out["blocked"])
        self.assertFalse(out["previous"])

    def test_startup_update_arrives_before_card_check_and_is_shown_once(self):
        out = self.run_node(
            "const { startupNotice } = await import('./ui/components/support-settings.js');"
            "const check = { id: 'boot-a', recognition: 'ready', cards: 'checking' };"
            "const app = { state: 'done', channel: 'stable', latest: 'v0.1.8', newer: true };"
            "const notice = (startup_check, update, seen, channel = 'stable') => startupNotice({ startup_check, support: { update } }, channel, seen);"
            "const first = notice(check, app);"
            "const cards = notice({ ...check, cards: 'update_available' }, app, first.seen);"
            "console.log(JSON.stringify({ checking: notice(check, { state: 'checking' }), first, cards,"
            " repeated: notice({ ...check, cards: 'update_available' }, app, cards.seen),"
            " anotherBoot: notice({ ...check, id: 'boot-b' }, app, cards.seen),"
            " otherChannel: notice(check, app, undefined, 'beta'),"
            " current: notice(check, { ...app, newer: false }),"
            " offline: notice({ ...check, cards: 'unavailable' }, { state: 'failed' }),"
            " missing: notice({ ...check, recognition: 'missing', cards: 'missing' }, { state: 'checking' }),"
            " counted: startupNotice({ startup_check: { ...check, cards: 'update_available' }, card_library: { todo: { new: 2, changed: 1 } } }, 'stable'),"
            " simultaneous: notice({ ...check, cards: 'update_available' }, app) }));")
        self.assertIsNone(out["checking"])
        self.assertEqual(out["first"]["messages"], ["发现新版本 v0.1.8"])
        self.assertEqual(out["first"]["target"], "update")
        self.assertEqual(out["cards"]["messages"], ["卡牌数据可更新"])
        self.assertEqual(out["cards"]["target"], "cards")
        self.assertEqual(out["counted"]["messages"], ["卡牌数据待更新：2 张新卡、1 张有变动"])
        self.assertIsNone(out["repeated"])
        self.assertEqual(out["anotherBoot"]["messages"], ["发现新版本 v0.1.8"])
        self.assertIsNone(out["otherChannel"])
        self.assertIsNone(out["current"])
        self.assertIsNone(out["offline"])
        self.assertEqual(out["missing"]["messages"], ["缺少游戏识别资源", "缺少卡牌数据"])
        self.assertEqual(out["simultaneous"]["messages"], ["发现新版本 v0.1.8", "卡牌数据可更新"])


# 设置 → 更新: 下载更新 / 重启并更新. Text and buttons from status.update.support (node, fake DOM)
def node(body):
    script = ("import './tests/fixtures/ui/fake_dom.mjs';"
              "globalThis.HTMLElement ||= class {}; globalThis.customElements ||= { define() {}, get() { return null; } };"
              "const m = await import('./ui/components/support-settings.js');" + body)
    result = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT, capture_output=True, text=True,
                            encoding="utf-8", timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


VIEW = """
const view = (support, running = false) => {
  const calls = [];
  const state = { supportInfo: { repo: "o/r", version: "0.1.1" }, prefs: {}, schema: {}, bridgeKind: "host",
    run: { active: running }, host: { support } };
  const el = m.updateView(state, { support: (op) => calls.push(op), setPref() {} });
  const found = [];
  const walk = (node) => { for (const c of node.childNodes || []) { if (c.tagName === "BUTTON") found.push(c); walk(c); } };
  walk(el);
  const buttons = found.map((b) => ({ text: b.textContent,
    disabled: b.disabled === true || (b.attributes && "disabled" in b.attributes && b.attributes.disabled !== "false") }));
  return { text: el.textContent, buttons };
};
"""


class UpdateViewTests(unittest.TestCase):
    def test_states(self):
        out = node(VIEW + """console.log(JSON.stringify({
  newer: view({ package: true, update: { state: "done", latest: "v0.1.2", newer: true } }),
  source: view({ package: false, update: { state: "done", latest: "v0.1.2", newer: true } }),
  downloading: view({ package: true, update: { state: "downloading", latest: "v0.1.2", bytes: 50, total: 200 } }),
  ready: view({ package: true, update: { state: "ready", latest: "v0.1.2", files: 12 } }),
  readyRunning: view({ package: true, update: { state: "ready", latest: "v0.1.2", files: 12 } }, true),
  failed: view({ package: true, update: { state: "download_failed", reason: "digest" } }),
  applied: view({ package: true, update: { state: "idle" }, last_apply: { ok: true, version: "0.1.2" } }),
  restored: view({ package: true, update: { state: "idle" }, last_apply: { ok: false, version: "0.1.2", message: "x" } }),
}));""")
        labels = lambda v: [b["text"] for b in v["buttons"]]  # noqa: E731
        self.assertIn("下载更新", labels(out["newer"]))
        self.assertNotIn("下载更新", labels(out["source"]))          # source checkout: no launcher, no download
        self.assertIn("正在下载 v0.1.2 25%", out["downloading"]["text"])
        self.assertNotIn("下载更新", labels(out["downloading"]))
        self.assertIn("重启并更新", labels(out["ready"]))
        self.assertIn("12 个文件", out["ready"]["text"])
        restart = next(b for b in out["readyRunning"]["buttons"] if b["text"] == "重启并更新")
        self.assertTrue(restart["disabled"])                          # never while a task runs
        self.assertIn("文件校验失败", out["failed"]["text"])
        self.assertIn("下载更新", labels(out["failed"]))                # retry after a failed download
        self.assertIn("已更新到 0.1.2", out["applied"]["text"])
        self.assertIn("已恢复原版本", out["restored"]["text"])
