"""2026-10-26 角色扮演评审的低影响收尾项：主页新手步骤与措辞、选卡器空状态与标签、
礼物箱结果说明、点击区与拖动手柄、设置首次展开项、资源图标「不使用」与读数中文、训练卡未校准/不在持有卡牌、
编队核对预览与估算标记、剧本芯片「未开放」、停止提示。Node + tests/fixtures/ui/fake_dom.mjs；无浏览器、无游戏输入。"""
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
    "const all = (node, out = []) => { for (const c of node.childNodes || []) { if (c.tagName) { out.push(c); all(c, out); } } return out; };"
)


def read(path):
    return (UI / path).read_text(encoding="utf-8")


def run_node(body, *args):
    result = subprocess.run(["node", "--input-type=module", "-e", PRELUDE + body, *args], cwd=ROOT, capture_output=True,
                            text=True, encoding="utf-8", timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class HomeFollowupTests(unittest.TestCase):
    def test_home_has_no_first_run_card_and_reminds_about_missing_card_data(self):
        # 2026-12-24 (user): the spotlight guide teaches; 主页 shows 今日日常 from the first start
        home = read("components/home-panel.js")
        self.assertNotIn("firstRun", home)
        self.assertNotIn("首次使用", home)
        out = run_node(
            "const { cardDataNotice, todayModel } = await import('./ui/components/home-panel.js');"
            "const { noticeRow } = await import('./ui/components/notice-card.js');"
            "const lib = (card_library) => ({ card_library }); const tabs = [];"
            "const missing = cardDataNotice(lib({ supported: true, state: 'idle' }));"
            "const row = noticeRow(missing, { setTab: (t) => tabs.push(t) }); row.action.onclick();"
            "console.log(JSON.stringify({ missing, kind: row.kind, label: row.action.label, tabs,"
            " busy: cardDataNotice(lib({ supported: true, state: 'running', phase: 'cards', updated_cards: 400, total_cards: 1522 })),"
            " ready: cardDataNotice(lib({ supported: true, state: 'done', last: { cards_complete: true, local_cards: 1522 } })),"
            " unsupported: cardDataNotice(lib({ supported: false })) }));")
        self.assertEqual((out["kind"], out["label"], out["tabs"]), ("卡牌", "去下载", ["resources"]))
        self.assertIn("需要卡牌数据", out["missing"]["text"])
        self.assertEqual(out["busy"]["text"], "卡牌数据下载中")      # constant text: a closed notice stays closed while it downloads
        self.assertIsNone(out["ready"])
        self.assertIsNone(out["unsupported"])

    def test_reset_countdown_says_refresh_and_last_run_names_where_it_stopped(self):
        out = run_node(
            "const { resetText, stoppedAt } = await import('./ui/components/daily-panel.js');"
            "const t = (name, status) => ({ name, status });"
            "console.log(JSON.stringify({"
            " text: resetText(new Date('2026-10-07T01:48:00+09:00'), new Date('2026-10-07T05:00:00+09:00'), 5),"
            " uncertain: stoppedAt({ tasks: [t('Startup', 'succeeded'), t('Shop', 'uncertain'), t('Training', 'pending')] }),"
            " stopped: stoppedAt({ outcome: 'stopped', tasks: [t('Startup', 'succeeded'), t('Shop', 'skipped'), { name: 'Training' }] }),"
            " takeover: stoppedAt({ outcome: 'stopped', tasks: [t('Startup', 'succeeded'), t('Business', 'takeover')] }),"
            " refused: stoppedAt({ outcome: 'refused', tasks: [t('Startup', 'succeeded'), t('Shop', 'guard_refused')] }),"
            " strings: stoppedAt({ outcome: 'stopped', tasks: ['Startup', 'Shop'] }),"
            " ok: stoppedAt({ outcome: 'succeeded', tasks: [t('Startup', 'succeeded')] }),"
            " skippedOnly: stoppedAt({ tasks: [t('Startup', 'skipped')] }), none: stoppedAt(null) }));")
        self.assertEqual(out["text"], "3 小时 12 分")                                # clock glyph + countdown; the reset time is the tooltip
        self.assertNotIn("重置", out["text"])                       # 「重置」 is the 任务 tab's restore-the-plan button
        self.assertEqual(out["uncertain"], {"name": "Shop", "status": "uncertain"})
        self.assertEqual(out["stopped"], {"name": "Training", "status": "pending"})   # never started: the run stopped before it
        self.assertEqual(out["takeover"], {"name": "Business", "status": "takeover"})
        self.assertEqual(out["refused"], {"name": "Shop", "status": "guard_refused"})
        self.assertEqual(out["strings"], {"name": "Startup", "status": "pending"})
        self.assertIsNone(out["ok"])
        self.assertIsNone(out["skippedOnly"])
        self.assertIsNone(out["none"])
        home = read("components/home-panel.js")
        self.assertIn("resetText(now, next)", home)
        self.assertNotIn("重置 ${", home)
        self.assertIn('stopped ? "stopped"', home)   # The task icons show where it stopped, no extra line
        self.assertIn("刷新时间：", home)
        passive = read("components/passive-readings.js")
        self.assertIn("（周日 05:00 刷新）", passive)

    def test_repeated_placeholders_are_quiet(self):
        home = read("components/home-panel.js")
        # unread values show 「—」 and say 未读取 in the tooltip only; only a finished task gets the tick
        self.assertEqual(home.count("尚未读取"), 0)
        for tip in ("`${c.label}：未读取`", "`${label}：未读取`"):
            self.assertIn(tip, home)
        self.assertIn('c.mark === "d" ? tick() : null', home)

    def test_stop_buttons_say_when_they_stop(self):
        for page in ("task-panel.js", "wing-panel.js", "live-panel.js"):
            self.assertIn("当前步骤结束后停下", read(f"components/{page}"), page)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class PickerFollowupTests(unittest.TestCase):
    def test_training_card_warnings_and_flag(self):
        out = run_node(
            "const T = await import('./ui/components/team-picker.js');"
            "const keys = (v, o) => T.trainingCardWarnings(v, o).map((w) => w.key);"
            "const entry = T.cardEntry({ id: '2040010010', idol: '月岡 恋鐘', title: 'A', rarity: 'SR', specialty: 'Vocal' }, { flag: '标签', flagTip: 'tip' });"
            "console.log(JSON.stringify({"
            " none: keys('', { owned: [] }),"
            " ok: keys('2050170010', { owned: ['2050170010'] }),"
            " left: keys('2050170010', { owned: ['2040010010'] }),"
            " emptyOwned: keys('2040010010', { owned: [] }),"
            " filters: T.cardFilters([{ id: '2040010010', rarity: 'SSR', idol: '月岡 恋鐘', specialty: 'Vocal' }]).map((f) => f.label),"
            " flag: entry.flag, tipHasFlag: entry.tip.includes('tip'), tags: entry.tags }));")
        self.assertEqual(out["none"], [])
        self.assertEqual(out["ok"], [])
        self.assertEqual(out["left"], ["unowned"])
        self.assertEqual(out["emptyOwned"], [])                  # an empty 持有卡牌 has its own 「去扫描」 hint
        self.assertEqual(out["filters"], ["稀有度", "偶像", "特长"])
        self.assertEqual((out["flag"], out["tipHasFlag"]), ("标签", True))

    def test_empty_card_list_points_into_the_app_and_filters_are_labelled(self):
        picker = read("components/team-picker.js")
        self.assertNotIn("tools/", picker)
        self.assertNotIn(".py", picker)                          # no command lines in the player view
        self.assertIn("缺少卡牌数据：在「资源 → 卡牌数据」下载", picker)
        self.assertIn("去资源页下载", picker)
        self.assertIn("goResources", picker)
        self.assertIn("filters: all.length ? cardFilters(all) : []", picker)   # no empty filter rows without a card list
        grid = read("components/card-picker.js")
        self.assertIn('class: "card-filter-label", text: f.label', grid)       # each filter row names itself
        self.assertIn("gridNote", grid)
        self.assertIn("card-tag is-flag", grid)
        css = read("styles/team.css")
        self.assertIn(".card-filter-label", css)
        self.assertIn(".card-tag.is-flag", css)
        field = read("components/team-field.js")
        self.assertEqual(field.count("goResources: goResources()"), 2)         # S and replaceV2 inside the field
        # 2026-12-19: the P picker (opened by the 培育 summary card) and the owned-cards editor are module functions
        self.assertEqual(field.count('goResources: actions?.setTab ? () => actions.setTab("resources") : null'), 2)

    def test_training_row_flags_a_card_that_left_the_owned_list(self):
        panel = read("components/task-panel.js")
        self.assertIn('if (warning.key === "unowned") out.push(', panel)       # under the row, never blocks 开始


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TeamFollowupTests(unittest.TestCase):
    def test_verify_text_and_estimate_tag(self):
        out = run_node(
            "const F = await import('./ui/components/team-field.js');"
            "const P = await import('./ui/components/team-proposal.js');"
            "const snap = { unit: 7, read_at: '2026-10-24T20:00:00+09:00' };"
            "console.log(JSON.stringify({"
            " on: F.verifyText(snap), off: F.verifyText(snap, { check: false }), undated: F.verifyText({ unit: 3, read_at: '' }),"
            " plain: P.estimateTag({ status: 'ok' }), none: P.estimateTag(null),"
            " lb4: P.estimateTag({ status: 'needs_confirmation', assume: { lb4_cap: true } }),"
            " both: P.estimateTag({ status: 'needs_confirmation', assume: { lb4_cap: true, p_te_eligible: true } }),"
            " bare: P.estimateTag({ status: 'needs_confirmation', assume: {} }) }));")
        self.assertEqual(out["on"], "P + S1–S4 + Guest · 编队 7 · 10-24 读取")
        self.assertEqual(out["off"], "本次只核对 P · 编队 7 · 10-24 读取")
        self.assertEqual(out["undated"], "P + S1–S4 + Guest · 编队 3 · 已读取")
        self.assertIsNone(out["plain"])
        self.assertIsNone(out["none"])
        self.assertEqual(out["lb4"], "估算 · 未填凸数按 4 凸")
        self.assertEqual(out["both"], "估算 · 未填凸数按 4 凸 · TE 资格按有")
        self.assertEqual(out["bare"], "估算")

    def test_recommendation_row_shows_the_estimate_and_links_to_the_level_import(self):
        snap = {"version": 1, "unit": 1, "p_card": "1040010010", "s_cards": ["2010010010", "2020020010", "2030030010", "2060060010"],
                "guest": "2070070010", "read_at": "2026-10-10T20:00:00+11:00"}
        rec = {"version": 1, "status": "needs_confirmation", "primary": "Vo", "requested_p_card": snap["p_card"], "requested_primary": "auto",
               "assume": {"lb4_cap": True},
               "proposal": {"p_card": snap["p_card"], "s_cards": ["2010010020", "2020020020", "2030030020", "2060060020"], "guest": "2070070020"}}
        script = (
            "import { teamField } from './ui/components/team-field.js';"
            "import { setTeamSnapshot } from './ui/components/team-snapshot.js';"
            "import { setTeamProposal } from './ui/components/team-proposal.js';"
            "import { readFileSync } from 'node:fs';"
            "const schema = JSON.parse(readFileSync('ui/fixtures/schema.json', 'utf8'));"
            "const annotations = JSON.parse(readFileSync('ui/annotations.json', 'utf8'));"
            "const [snap, rec] = [JSON.parse(process.argv[1]), JSON.parse(process.argv[2])];"
            "const task = schema.tasks.find((t) => t.name === 'AutoProduce');"
            "const keys = task.options.filter((k) => annotations.options[k]?.group === 'Produce编队');"
            "const pp = rec.proposal;"
            "const owned = { p: [snap.p_card], s: [...snap.s_cards, snap.guest, ...pp.s_cards, pp.guest] };"
            "setTeamSnapshot(snap); setTeamProposal(rec);"
            "const tabs = [];"
            "const render = async (option, actions) => {"
            "  const state = { schema, annotations, bridgeKind: 'mock', prefs: { owned_cards: owned }, profile: { tasks: [{ name: 'AutoProduce', enabled: true, option }] } };"
            "  const field = teamField({ state, group: 'Produce编队', keys, values: option, disabled: false, onChange: () => {}, focusKey: 'k', actions });"
            "  await Promise.resolve();"
            "  return { text: field.textContent, buttons: all(field).filter((e) => e.tagName === 'BUTTON') };"
            "};"
            "const rec1 = await render({ ProduceP卡: snap.p_card, Produce编队方式: '自动编队', Produce编队槽位: 'unit6' }, { setTab: (t) => tabs.push(t) });"
            "const link = rec1.buttons.find((b) => b.getAttribute('aria-label') === '去资源页填写 Lv/凸');"
            "link?.listeners.click[0]();"
            "const bare = await render({ ProduceP卡: snap.p_card, Produce编队方式: '自动编队', Produce编队槽位: 'unit6' }, {});"
            "console.log(JSON.stringify({ text: rec1.text, linked: Boolean(link), tabs, bareHasLink: bare.buttons.some((b) => /Lv\\/凸/.test(b.getAttribute('aria-label') || b.textContent)) }));")
        result = subprocess.run(["node", "--input-type=module", "-e", PRELUDE + script, json.dumps(snap), json.dumps(rec)], cwd=ROOT,
                                capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertIn("推荐编队", out["text"])
        self.assertIn("估算 · 未填凸数按 4 凸", out["text"])       # visible on the row, not only in the tooltip
        self.assertTrue(out["linked"])
        self.assertEqual(out["tabs"], ["resources"])              # the import itself lives on 资源 → 持有卡牌
        self.assertFalse(out["bareHasLink"])                      # no navigation available: no dead link

    def test_scenario_chips_say_unavailable(self):
        panel = read("components/wing-panel.js")
        self.assertIn('h("span", { class: "produce-rail-soon", text: "未开放" })', panel)
        self.assertIn("produce-rail-seg", panel)
        self.assertIn("produce-rail-more", panel)
        self.assertIn(".produce-rail-soon", read("styles/wing-panel.css"))


class AnnotationFollowupTests(unittest.TestCase):
    def test_gift_box_has_one_user_case_and_no_note(self):
        # 2026-10-27 user: 有东西就直接点一键领取 没有就跳过 -- no scope choice left, nothing to explain.
        annotations = json.loads(read("annotations.json"))["options"]["プレゼント领取"]
        schema = json.loads(read("fixtures/schema.json"))["options"]["プレゼント领取"]
        self.assertEqual([c["name"] for c in schema["cases"]], ["关闭", "开启"])
        self.assertEqual((schema["default_case"], annotations["dev_cases"]), ("开启", ["关闭"]))
        self.assertNotIn("keep_cases", annotations)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_kept_note_picks_the_note_of_the_current_case(self):
        out = run_node(
            "const { keptNote } = await import('./ui/components/option-field.js');"
            "const { readFileSync } = await import('node:fs');"
            "const note = JSON.parse(readFileSync('ui/annotations.json', 'utf8')).options['Produce报酬后OK'];"
            "console.log(JSON.stringify([keptNote(note, 'No'), keptNote(note, 'Other') ?? null]));")
        self.assertIn("由你处理后按 OK", out[0])
        self.assertIsNone(out[1])


class SettingsAndCssFollowupTests(unittest.TestCase):
    def test_settings_first_visit_opens_the_live_group(self):
        panel = read("components/settings-panel.js")
        self.assertRegex(panel, r'key: "settings-look", title: "外观与窗口", defaultOpen: false')
        # the wide section list starts on 外观 (the 游戏操作 group was removed 2026-12-18)
        self.assertIn('defaultKey: "settings-look"', panel)
        common = read("components/common.js")
        self.assertIn("items.find((fold) => fold.dataset.fold === defaultKey)", common)
        self.assertLess(common.index("fold.dataset.fold === saved"), common.index("fold.dataset.fold === defaultKey"))   # a saved pick wins

    def test_hit_areas_grip_and_drawer_css(self):
        css = read("styles/app.css")
        self.assertRegex(css, r"\.task-head \.checkbox::before \{[^}]*inset: -12px -4px")        # the 16 px box gets a larger target
        self.assertRegex(css, r"\.task-head \.icon-btn::before \{[^}]*inset: -8px -3px")
        self.assertRegex(read("styles/page.css"), r"\.todo-close::before \{[^}]*inset: -5px")
        self.assertRegex(css, r"\.grip, \.grip:disabled \{[^}]*opacity: \.4;")                    # faint at rest, not invisible
        self.assertNotRegex(css, r"\.grip, \.grip:disabled \{[^}]*opacity: 0;")
        self.assertIn(".task-row:hover .grip:not(:disabled), .grip:focus-visible { opacity: 1; }", css)
        wide = read("styles/wide.css")
        self.assertRegex(wide, r":has\(> \.task-md\) \{[^}]*min-height: min\(120px, 18vh\)")
        self.assertNotIn("@media", wide)                            # wide.css has no media queries (tiers come from layout-mode.js)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class ResourceFollowupTests(unittest.TestCase):
    def test_only_unavailable_items_carry_the_never_used_mark(self):
        out = run_node(
            "const m = await import('./ui/components/resource-panel.js');"
            "const state = { annotations: {}, runReadings: [], readings: [] };"
            "const rows = m.holdingRows(state, m.cleanItemScan(null));"
            "const by = Object.fromEntries(rows.map((r) => [r.id, r]));"
            "const order = m.tileOrder(rows).map((r) => r.id);"
            "const tile = m.holdingTile(by.stamina_drink);"
            "const ticket = m.holdingTile(by.fes_ticket);"
            "console.log(JSON.stringify({ flags: Object.fromEntries(rows.map((r) => [r.id, r.indicatorOnly])), order,"
            " drink: tile.textContent, drinkClass: tile.attributes.class, drinkTitle: tile.attributes.title, ticket: ticket.textContent,"
            " bronze: m.holdingTile(by.bronze_ticket).attributes.class, detail: m.holdingDetail(by.fes_ticket) }));")
        flags = out["flags"]
        for item in ("stamina_drink", "jewel"):
            self.assertTrue(flags[item], item)
        for item in ("bronze_ticket", "skip_ticket", "money", "fes", "stamina", "fes_ticket"):
            self.assertFalse(flags[item], item)                       # the counters and spendable tickets are not marked
        self.assertTrue({"stamina_drink", "jewel"} <= set(out["order"][-3:]))   # never-used items sort last
        # UI conciseness pass: no 「（不使用）」 name suffix; the tile is muted (is-indicator) and the
        # title / detail line says 不使用
        self.assertNotIn("不使用", out["drink"])
        self.assertNotIn("不使用", out["ticket"])
        self.assertIn("フェスエントリーチケット", out["ticket"])
        self.assertIn("不使用", out["drinkTitle"])
        self.assertIn("is-indicator", out["drinkClass"])
        self.assertNotIn("is-indicator", out["bronze"])
        self.assertNotIn("不使用", out["detail"])
        # the policy list and the counters' icons stay as the user asked on 2026-10-08b (体力 → リカバリーソーダ, 参加权 → エントリーチケット)
        self.assertIn('stamina: "stamina_drink", fes: "fes_ticket"', read("components/resource-panel.js"))

    def test_run_readings_are_chinese_and_stale_daily_readings_agree_with_home(self):
        out = run_node(
            "const m = await import('./ui/components/resource-panel.js');"
            "const facts = m.readingFacts({ status: 'succeeded', count: 3, ok: true, price: 100, counter: [3, 7], mystery_key: 5, log_state: 'zzz_unknown',"
            " outcome: 'skipped', observations: [{ money: 1 }], items: {} });"
            "const now = Date.parse('2026-10-26T12:00:00+09:00');"
            "const state = { readings: ["
            " { key: 'missions', label: '任务达成', value: 3, max: 7, observed_at: '2026-10-04T08:12:31+10:00' },"
            " { key: 'mission_progress', label: '任务达成', value: 1, max: 7, observed_at: '2026-10-26T07:00:00+09:00' },"
            " { key: 'business', label: '营业', value: 1, observed_at: '2026-10-04T08:12:31+10:00' },"
            " { key: 'money', item: 'money', label: 'マニー', value: 5, observed_at: '2026-10-04T08:12:31+10:00' }] };"
            "console.log(JSON.stringify({ facts, empty: m.readingFacts({ observations: [], items: {} }),"
            " visible: m.visibleExtraReadings(state, now).map((r) => r.key),"
            " nextDay: m.visibleExtraReadings(state, Date.parse('2026-10-27T12:00:00+09:00')).map((r) => r.key) }));")
        self.assertEqual(out["facts"], "状态 成功 · 数量 3 · 正常 是 · 价格 100 · 计数 3/7 · 结果 跳过")
        self.assertIsNone(re.search(r"[A-Za-z_]{3,}", out["facts"]))   # no English field names
        self.assertEqual(out["empty"], "无数值")
        # 任务达成 counts only on the day it was read (主页 shows 「—」 for an older one): the 22-day-old reading is hidden here too
        self.assertEqual(out["visible"], ["mission_progress", "business"])
        self.assertEqual(out["nextDay"], ["business"])


if __name__ == "__main__":
    unittest.main()
