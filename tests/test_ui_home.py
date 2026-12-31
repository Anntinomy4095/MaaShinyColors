"""主页 first tab, 日志 merged into 任务, per-card gaps in the 自动编队 proposal.

Static checks of the tab whitelist / panel wiring plus node tests of the pure helpers (reset time, attention items,
run outcomes, card-gap cleaning). Offline: no host, no game, no input.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "ui"


def read(path):
    return (UI / path).read_text(encoding="utf-8")


def run_node(script, *args):
    result = subprocess.run(["node", "--input-type=module", "-e", script, *args], cwd=ROOT, capture_output=True,
                            text=True, encoding="utf-8", timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class HomeHelpersJsTests(unittest.TestCase):
    def test_gacha_reminder_only_for_a_free_read_of_today(self):
        out = run_node(
            "import { gachaReminder, passiveGacha } from './ui/components/passive-readings.js';"
            "const entry = (value, at) => ({ readings: { 'gacha.home': { value, observed_at: at } } });"
            "const at = '2026-10-12T01:00:00+00:00';"   # 10:00 JST
            "const free = passiveGacha(entry({ state: 'free', kind: 'free_daily' }, at));"
            "const now = new Date('2026-10-12T03:00:00Z');"
            "console.log(JSON.stringify({"
            " today: gachaReminder(free, now),"
            " ten: gachaReminder(passiveGacha(entry({ state: 'free', kind: 'free_ten' }, at)), now)?.tag,"
            " nextDay: gachaReminder(free, new Date('2026-10-12T20:30:00Z')),"   # 05:30 JST next day: new game day
            " plain: gachaReminder(passiveGacha(entry({ state: 'no_tag', kind: null }, at)), now),"
            " unread: passiveGacha(entry({ state: 'unread', kind: null }, at)),"
            " badKind: passiveGacha(entry({ state: 'free', kind: 'paid' }, at)),"
            " none: [gachaReminder(null, now), passiveGacha(null), passiveGacha({ readings: {} })] }));")
        self.assertEqual(out["today"]["tag"], "1日1回無料")
        self.assertEqual(out["ten"], "無料10連")
        self.assertIsNone(out["nextDay"])
        self.assertIsNone(out["plain"])
        self.assertIsNone(out["unread"])
        self.assertIsNone(out["badKind"])
        self.assertEqual(out["none"], [None, None, None])

    def test_week_progress_from_mission_readings(self):
        """2026-10-23: 「本周与进度」 reads the weekly/daily mission pages; only this week's / today's reads count."""
        weekly_rows = [{"title": "フェスアイドルを誕生させよう", "status": "incomplete", "progress": [0, 1]},
                       {"title": "フェスアイドルを3人誕生させよう", "status": "incomplete", "progress": [1, 3]}]
        daily_rows = [{"title": "マニーショップで買い物をしよう", "status": "claimable", "progress": [1, 1]},
                      {"title": "サポートアイドルをトレーニングしよう", "status": "claimed", "progress": [1, 1]},
                      {"title": "デイリーミッションを全てクリアしよう", "status": "incomplete", "progress": None}]
        out = run_node(
            "import { passiveMissions, weeklyProduceFromMissions, dailyMissionSummary, weekCycle, weeklyProduceNudge } from './ui/components/passive-readings.js';"
            "const [weekly, daily] = JSON.parse(process.argv[1]);"
            "const snap = (at, w = weekly) => ({ readings: { 'missions.mission_weekly': { value: { rows: w, rows_visible_only: true }, observed_at: at },"
            " 'missions.mission_daily': { value: { rows: daily, rows_visible_only: true }, observed_at: at } } });"
            "const at = '2026-10-22T13:29:42+00:00';"                 # Thu 22:29 JST
            "const now = new Date('2026-10-23T03:00:00Z');"           # Fri 12:00 JST, same week, next game day
            "const pages = passiveMissions(snap(at));"
            "const claimed = passiveMissions(snap(at, [{ title: 'フェスアイドルを3人誕生させよう', status: 'claimed', progress: null }]));"
            "const unknown = passiveMissions(snap(at, [{ title: 'フェスアイドルを3人誕生させよう', status: 'unknown', progress: null }]));"
            "console.log(JSON.stringify({"
            " cycles: [weekCycle(new Date('2026-10-24T19:59:00Z')), weekCycle(new Date('2026-10-24T20:00:00Z'))],"  # Sun 04:59 / 05:00 JST
            " week: weeklyProduceFromMissions(pages.weekly, now),"
            " nextWeek: weeklyProduceFromMissions(pages.weekly, new Date('2026-10-25T20:00:00Z')),"
            " claimed: weeklyProduceFromMissions(claimed.weekly, now)?.done,"
            " unknown: weeklyProduceFromMissions(unknown.weekly, now),"
            " sameDay: dailyMissionSummary(pages.daily, new Date('2026-10-22T14:00:00Z')),"
            " nextDay: dailyMissionSummary(pages.daily, now),"
            " nudge: [weeklyProduceNudge({ done: 1, target: 3 }, now),"                                  # Fri
            "  weeklyProduceNudge({ done: 1, target: 3 }, new Date('2026-10-24T19:00:00Z')),"          # Sun 04:00 JST = Sat game day
            "  weeklyProduceNudge({ done: 3, target: 3 }, new Date('2026-10-24T03:00:00Z')),"
            "  weeklyProduceNudge({ done: null, target: 3 }, now),"
            "  weeklyProduceNudge({ done: 1, target: 3 }, new Date('2026-10-22T03:00:00Z'))],"         # Thu
            " junk: passiveMissions({ readings: { 'missions.mission_weekly': { value: { rows: 'x' }, observed_at: at } } }) }));",
            json.dumps([weekly_rows, daily_rows], ensure_ascii=False))
        self.assertEqual(out["cycles"], ["W-2026-10-18", "W-2026-10-25"])
        self.assertEqual((out["week"]["done"], out["week"]["target"]), (1, 3))
        self.assertIsNone(out["nextWeek"])
        self.assertEqual(out["claimed"], 3)
        self.assertIsNone(out["unknown"])
        self.assertEqual({k: out["sameDay"][k] for k in ("done", "total", "claimable")}, {"done": 2, "total": 3, "claimable": 1})
        self.assertIsNone(out["nextDay"])
        self.assertIsNone(out["junk"]["weekly"])
        self.assertEqual(out["nudge"], ["本周培育周常还差 2 次（周日 05:00 刷新）"] * 2 + [None, None, None])
        home = read("components/home-panel.js")  # the tiles use these reads; a configured trusted count still wins
        self.assertIn("weeklyProduceFromMissions(pages?.weekly, now)", home)
        self.assertIn("dailyMissionSummary(pages?.daily, now)", home)
        self.assertIn("weeklyMissionSummary(pages?.weekly, now)", home)
        self.assertIn("done: trusted ?? read?.done ?? null", home)
        for cell in ('fact("daily", "日常"', 'fact("weekly", "周常"', 'fact("business",'):   # 0.2 定稿: 资源与进度
            self.assertIn(cell, home)

    def test_week_counters_and_business_remaining_time(self):
        out = run_node(
            "import { passiveMissions, dailyMissionSummary, weeklyMissionSummary, passiveBusiness, businessSummary } from './ui/components/passive-readings.js';"
            "const at = '2026-10-22T10:00:00+00:00';"
            "const now = new Date('2026-10-22T10:15:00Z');"
            "const m = passiveMissions({ readings: {"
            " 'missions.mission_daily': { value: { counter: [1, 5], rows: [{ title: 'x', status: 'claimable', progress: [1, 1] }], rows_visible_only: true }, observed_at: at },"
            " 'missions.mission_weekly': { value: { counter: [6, 6], rows: [{ title: 'y', status: 'claimed', progress: [5, 5] }], rows_visible_only: true }, observed_at: at }"
            "} });"
            "const running = businessSummary(passiveBusiness({ readings: { 'business.status': { value: { state: 'running', remaining_s: 3600, duration_s: 43200, ends_at: '2026-10-22T11:00:00+00:00' }, observed_at: at } } }), now);"
            "const done = businessSummary(passiveBusiness({ readings: { 'business.status': { value: { state: 'running', ends_at: '2026-10-22T10:10:00+00:00' }, observed_at: at } } }), now);"
            "const tea = businessSummary(passiveBusiness({ readings: { 'business.status': { value: { state: 'tea_time', ends_at: '2026-10-22T12:00:00+00:00' }, observed_at: at } } }), now);"
            "const empty = businessSummary(passiveBusiness({ readings: { 'business.status': { value: { state: 'empty' }, observed_at: at } } }), now);"
            "const bad = passiveBusiness({ readings: { 'business.status': { value: { state: 'unknown' }, observed_at: at } } });"
            "console.log(JSON.stringify({ d: dailyMissionSummary(m.daily, now), w: weeklyMissionSummary(m.weekly, now),"
            " running, done, tea, empty, bad }));")
        self.assertEqual((out["d"]["done"], out["d"]["total"], out["d"]["claimable"], out["d"]["visibleOnly"]), (1, 5, 1, False))
        self.assertEqual((out["w"]["done"], out["w"]["total"], out["w"]["claimable"], out["w"]["visibleOnly"]), (6, 6, 0, False))
        self.assertEqual(out["running"]["text"], "45分")
        self.assertEqual(out["done"]["text"], "已完成")
        self.assertEqual(out["tea"]["text"], "茶歇 1时45分")
        self.assertEqual(out["empty"]["text"], "未派遣")
        self.assertIsNone(out["bad"])

    def test_next_rollover_is_jst_0500(self):
        out = run_node(
            "import { nextRollover, untilText } from './ui/components/daily-panel.js';"
            "const r = (s) => nextRollover(new Date(s)).toISOString();"
            "console.log(JSON.stringify({ before: r('2026-10-07T04:59:00+09:00'), at: r('2026-10-07T05:00:00+09:00'),"
            " after: r('2026-10-07T23:00:00+09:00'), sydney: r('2026-10-07T10:00:00+11:00'),"
            " text: untilText(new Date('2026-10-07T01:48:00+09:00'), new Date('2026-10-07T05:00:00+09:00')) }));")
        self.assertEqual(out["before"], "2026-10-06T20:00:00.000Z")
        self.assertEqual(out["at"], "2026-10-07T20:00:00.000Z")
        self.assertEqual(out["after"], "2026-10-07T20:00:00.000Z")
        self.assertEqual(out["sydney"], "2026-10-07T20:00:00.000Z")
        self.assertEqual(out["text"], "3 小时 12 分")

    def test_attention_items_and_run_outcome(self):
        script = (
            "import { readFileSync } from 'node:fs';"
            "import { profileFromPreset } from './ui/components/store.js';"
            "import { attentionItems, runOutcome } from './ui/components/daily-panel.js';"
            "const schema = JSON.parse(readFileSync('ui/fixtures/schema.json', 'utf8'));"
            "const annotations = JSON.parse(readFileSync('ui/annotations.json', 'utf8'));"
            "const demo = JSON.parse(readFileSync('ui/fixtures/demo-state.json', 'utf8'));"
            "const base = { schema, annotations, profile: profileFromPreset(schema, 'daily'), prefs: {}, run: { active: false } };"
            "const busy = { ...base, host: demo.host, runs: demo.runs, ledger: demo.ledger,"
            "  taskStatus: { Shop: { status: 'guard_refused', reason: null }, Startup: { status: 'succeeded' } } };"
            "const calm = { ...base, host: { connected: true }, runs: [], ledger: [], taskStatus: {} };"
            "const off = { ...calm, host: { connected: false } };"
            "console.log(JSON.stringify({ busy: attentionItems(busy, '2026-10-04'), calm: attentionItems(calm, '2026-10-04'),"
            " off: attentionItems(off, '2026-10-04'), outcome: runOutcome(demo.runs[0]) }));")
        out = run_node(script)
        keys = [i["key"] for i in out["busy"]]
        self.assertEqual(keys, ["task:Shop", "run:MatchSkip", "feedback", "ledger", "host"])  # demo host: game input off
        self.assertEqual([i.get("tab") for i in out["busy"]], ["tasks", "tasks", None, "resources", None])
        self.assertIn("MaaShinyColors.exe", out["busy"][4]["text"])
        self.assertNotIn(".cmd", out["busy"][4]["text"])
        self.assertIn("未执行", out["busy"][0]["text"])
        self.assertIn("2 条消耗记录待核对", out["busy"][3]["text"])
        # After an error, the line opens 设置 → 更新与关于; UI conciseness pass:
        # the text is just 「部分任务出错」, the 「去导出」 button carries the path.
        self.assertEqual(out["busy"][2]["text"], "部分任务出错")
        self.assertEqual(out["busy"][2]["section"], ["settings", "settings-about"])
        self.assertEqual(out["calm"], [])
        self.assertEqual(out["off"], [{"key": "host", "tone": "danger", "text": "游戏窗口未连接"}])
        self.assertEqual(out["outcome"], "uncertain")

    def test_outcomes_and_feedback_visible_on_cascade_failures(self):
        script = (
            "import { readFileSync } from 'node:fs';"
            "import { profileFromPreset } from './ui/components/store.js';"
            "import { attentionItems } from './ui/components/daily-panel.js';"
            "import { outcomeText, TRAINING_OUTCOME_TEXT } from './ui/components/outcomes.js';"
            "const schema = JSON.parse(readFileSync('ui/fixtures/schema.json', 'utf8'));"
            "const annotations = JSON.parse(readFileSync('ui/annotations.json', 'utf8'));"
            "const base = { schema, annotations, profile: profileFromPreset(schema, 'daily'), prefs: {}, run: { active: false }, host: { connected: true }, runs: [], ledger: [] };"
            "const cascade = { ...base, taskStatus: { Shop: { status: 'failed' }, Training: { status: 'failed' }, GradeFes: { status: 'failed' }, Business: { status: 'failed' } } };"
            "console.log(JSON.stringify({ trained: TRAINING_OUTCOME_TEXT.trained,"
            " noEvent: outcomeText('no_event', 'CollaboFes'),"
            " row1: outcomeText('row1_empty', 'WeeklyProduce'),"
            " autoTeam: outcomeText('auto_team:no_p', 'WeeklyProduce'),"
            " cascadeStartup: outcomeText('cascade_stop:startup_failed', 'Shop'),"
            " cascadeMaint: outcomeText('cascade_stop:maintenance', 'Training'),"
            " keys: attentionItems(cascade, '2026-12-15').slice(0, 3).map((i) => i.key) }));"
        )
        out = run_node(script)
        self.assertEqual(out["trained"], "已完成训练")
        self.assertIn("Collabo", out["noEvent"])
        self.assertIn("オート1", out["row1"])
        self.assertIn("自动编队", out["autoTeam"])
        self.assertIn("启动未进入首页", out["cascadeStartup"])
        self.assertIn("游戏维护中", out["cascadeMaint"])
        self.assertIn("feedback", out["keys"])

    def test_closed_notes_stay_hidden_until_their_text_changes(self):
        # 「通知需要换成可以清除关闭的」
        script = (
            "import { noteKey, openNotes, loadAcks, saveAcks } from './ui/components/acks.js';"
            "const items = [{ key: 'task:Wing', text: 'W.I.N.G.：失败' }, { key: 'ledger', text: '1 条消耗记录待核对' }];"
            "const state = { acks: { day: '2026-10-27', tasks: [], ledger: [], notes: [noteKey(items[1])] } };"
            "const changed = [items[0], { key: 'ledger', text: '2 条消耗记录待核对' }];"
            "const store = {}; globalThis.localStorage = { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = v; } };"
            "saveAcks(state.acks); const back = loadAcks(new Date('2026-10-27T03:00:00Z'));"
            "console.log(JSON.stringify({ today: openNotes(state, items, '2026-10-27').map((i) => i.key),"
            " changed: openNotes(state, changed, '2026-10-27').map((i) => i.text), tomorrow: openNotes(state, items, '2026-10-28').length,"
            " kept: back.notes }));")
        out = run_node(script)
        self.assertEqual(out["today"], ["task:Wing"])
        self.assertEqual(out["changed"], ["W.I.N.G.：失败", "2 条消耗记录待核对"])
        self.assertEqual(out["tomorrow"], 2)
        self.assertEqual(out["kept"], ["ledger|1 条消耗记录待核对"])

    def test_card_gaps_are_cleaned_and_summarised(self):
        rows = [
            {"id": "2040010010", "kind": "S", "name": "【a】x", "source": "merged:snapshot-1", "ownership": "ASSUMED_LB4_CAP",
             "ready": {"active": False, "guest": True}, "unknown": {"active": ["owned_live_skills"], "guest": []},
             "unresolved": {"active": ["levels.80 (unresolved)"], "guest": []}, "assumed": ["lb4_cap"], "rejected": "x"},
            {"id": "1040010010", "kind": "P", "name": "p", "source": "db:s", "ownership": "OWNED", "ready": {"p": False},
             "unknown": {"p": ["te_eligible", "<script>"]}, "unresolved": {"p": []}, "assumed": []},
            {"id": "2059990010", "kind": "S", "source": "missing", "ready": {}, "unknown": {}, "unresolved": {}},
            {"id": "bad", "kind": "S"},
        ]
        script = (
            "import { cleanProposal, gapSummary } from './ui/components/team-proposal.js';"
            "const data = { version: 1, card_gaps: JSON.parse(process.argv[1]), assume: { lb4_cap: true, other: true },"
            " gap_counts: { cards: 3, missing: 1, ready_active: 0, ready_guest: 1, ready_p: 0, with_unresolved: 1,"
            " top_unknown: { te_eligible: 1, '<b>': 2 } } };"
            "const c = cleanProposal(data);"
            "console.log(JSON.stringify({ rows: c.cardGaps, counts: c.gapCounts, assume: c.assume,"
            " text: c.cardGaps.map(gapSummary) }));")
        out = run_node(script, json.dumps(rows, ensure_ascii=False))
        self.assertEqual([r["id"] for r in out["rows"]], ["2040010010", "1040010010", "2059990010"])
        self.assertEqual(out["rows"][1]["unknown"]["p"], ["te_eligible"])
        self.assertEqual(out["assume"], {"lb4_cap": True})
        self.assertEqual(out["counts"]["top"], [["te_eligible", 1]])
        self.assertEqual(out["text"][0], "Active 未知 owned_live_skills；冲突 levels.80 (unresolved) · Guest 就绪")
        self.assertEqual(out["text"][1], "P 未知 te_eligible")
        self.assertEqual(out["text"][2], "本地卡库没有这张卡")


@unittest.skipUnless(shutil.which("node"), "node not installed")
class LevelScanJsTests(unittest.TestCase):
    """Recognised Lv/凸 readings: validation, frame date and stale marking."""

    SCAN = {"version": 1, "generated_at": "2026-10-07T07:08:06+1100", "cards": {
        "2040010010": {"level": 80, "limit_break": 4, "confidence": 0.9, "frame": "owned-levels-20261007/idol-list-lv-001.png", "frames": 1},
        "2040020010": {"level": 70, "limit_break": 3, "confidence": 0.8, "frame": "wing-demo3-20261006-1643-02/frame-000008.png", "frames": 1},
        "2040030010": {"level": 60, "limit_break": 2, "frame": "owned-levels-20261007/idol-list-lv-001.png"},
        "2040040010": {"level": 55, "limit_break": 1, "frame": "owned-levels-20261007/idol-list-lv-001.png"},
        "1040010010": {"level": 99, "limit_break": 4, "frame": "owned-levels-20261007/idol-list-lv-001.png"},
        "2049990010": {"level": 50, "limit_break": 2, "frame": "owned-levels-20261007/idol-list-lv-001.png"},
        "2040050010": {"level": 0, "limit_break": 9, "frame": "../evil"},
        "bad": {"level": 10}}}

    def run_scan(self):
        script = (
            "import { cleanLevelScan, frameDate } from './ui/components/team-levels-import.js';"
            "const scan = JSON.parse(process.argv[1]);"
            "const clean = cleanLevelScan(scan);"
            "console.log(JSON.stringify({ clean,"
            " dates: [frameDate('wing-demo3-20261006-1643-02/f.png'), frameDate('owned-levels-20261007/x.png'), frameDate('x.png')] }));")
        return run_node(script, json.dumps(self.SCAN))

    def test_scan_is_cleaned_with_dates_and_stale_flags(self):
        out = self.run_scan()
        cards = {c["id"]: c for c in out["clean"]["cards"]}
        self.assertEqual(set(cards), {"2040010010", "2040020010", "2040030010", "2040040010", "1040010010", "2049990010"})
        self.assertEqual(out["dates"], ["2026-10-06", "2026-10-07", ""])
        self.assertFalse(cards["2040010010"]["stale"])
        self.assertTrue(cards["2040020010"]["stale"])                 # 10-06 recording, older than the 10-07 scan
        self.assertIsNone(cards["1040010010"]["level"])               # P cards have no level
        self.assertEqual(cards["2040010010"]["frame"], "owned-levels-20261007/idol-list-lv-001.png")


class FlickerTests(unittest.TestCase):
    """2026-10-08: a 1 s status tick (frame age only) must not rebuild the panel or close the 实机未就绪 checklist."""

    def test_host_change_classifies_volatile_ticks(self):
        script = (
            "globalThis.HTMLElement ||= class {}; globalThis.customElements ||= { define() {}, get() { return null; } };"
            "const { hostChange } = await import('./ui/components/header.js');"
            "const a = { connected: true, frame_age_ms: 100, capture_seq: 1 };"
            "const tick = { ...a, frame_age_ms: 900, capture_seq: 2 };"
            "console.log(JSON.stringify([hostChange(a, { ...a }), hostChange(a, tick), hostChange(a, { ...a, host_guard_reason: 'x' }),"
            " hostChange(a, { ...a, clicks_this_run: 1, run_window: 2 }),"
            " hostChange(undefined, { connected: false })]));")
        self.assertEqual(run_node(script), ["same", "tick", "change", "tick", "change"])

    def test_click_counters_are_ticks(self):
        """Per-run click counters change during tasks without rebuilding the page each second."""
        script = (
            "globalThis.HTMLElement ||= class {}; globalThis.customElements ||= { define() {}, get() { return null; } };"
            "const { hostChange } = await import('./ui/components/header.js');"
            "const a = { connected: true, clicks_this_run: 3, run_window: 1 };"
            "const tick = { ...a, clicks_this_run: 4, run_window: 2 };"
            "console.log(JSON.stringify([hostChange(a, tick), hostChange(a, { ...a, connected: false })]));")
        self.assertEqual(run_node(script), ["tick", "change"])
        self.assertNotIn('state.host?.video?.active === true', read("app.js"))


# 主页「本周」and 生日, the shared notice rows and the one-open folds: pure helpers, run in node. Offline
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
