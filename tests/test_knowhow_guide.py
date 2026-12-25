"""ノウハウ page guidance (2026-10-26 user: 新建 was hard to find, 完成标准 read as jargon, 添加条目 / 目标条目 needed
explanations; then: only the in-game effect and the source tag, no guide copy, shorter lists, tabs in the order of use,
no 「?」 on the tabs): template tiles with what they hold, a template kept as a Target in one tap from 带书, plain 完成条件
options, effect text from the read book details, step marks on the tabs, and OCR-misread 名义 snapped to the 283 roster.
Node + tests/fixtures/ui/fake_dom.mjs; no browser, no game input."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "ui" / "components"
NODE = shutil.which("node")


def run_node(body, data=None):
    script = ("import './tests/fixtures/ui/fake_dom.mjs';"
              "globalThis.HTMLElement ||= class {}; globalThis.customElements ||= { define() {}, get() { return null; } };"
              "const d = await import('./ui/components/knowhow-data.js');"
              "const r = await import('./ui/components/knowhow-rules.js');"
              "const p = await import('./ui/components/knowhow-plan.js');"
              "const { makePage } = await import('./tests/fixtures/ui/knowhow_ctx.mjs');"
              "const { goalsPage, goalView } = await import('./ui/components/knowhow-goals.js');"
              "const { bringPage } = await import('./ui/components/knowhow-bring.js');"
              "const tiles = (page) => page.all('goal-tpl');"
              "const data = JSON.parse(process.argv[1]);" + body)
    result = subprocess.run([NODE, "--input-type=module", "-e", script, json.dumps(data, ensure_ascii=False)],
                            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


@unittest.skipUnless(NODE, "node is required")
class TargetCreationTests(unittest.TestCase):
    BOOK = {"fingerprint": "b1", "title": "【A】福丸小糸", "idol": "福丸小糸", "stats": {"vo": 1, "da": 1, "vi": 1, "me": 1},
            "rows": [{"name": "思い出(ノウハウ)+", "level": 3}, {"name": "Vocal上限+", "level": 5}], "knowhow_count": 2, "eval_value": 900}

    def test_template_on_bring_is_unsaved_until_one_tap_keeps_it(self):
        # 带书 shows a template's route without a saved Target; 「存为目标」 is the only thing that writes one
        out = run_node(
            "const page = makePage(bringPage, { books: [data], idols: ['櫻木真乃'] });\n"
            "const before = { targets: page.plan.targets.length, saved: page.saved.length, keep: page.key('kh-goal-keep')?.textContent, edit: Boolean(page.key('kh-goal-edit')) };\n"
            "page.click('kh-goal-keep');\n"
            "console.log(JSON.stringify({ before, targets: page.plan.targets.map((t) => [t.id, t.source]), active: page.plan.active,\n"
            "  keep: Boolean(page.key('kh-goal-keep')), edit: Boolean(page.key('kh-goal-edit')) }));", self.BOOK)
        self.assertEqual(out["before"], {"targets": 0, "saved": 0, "keep": "存为目标", "edit": False})
        self.assertEqual(len(out["targets"]), 1)
        self.assertTrue(out["targets"][0][1].startswith("template:"))
        self.assertEqual(out["active"], out["targets"][0][0])
        self.assertEqual([out["keep"], out["edit"]], [False, True])

    def test_the_team_can_be_read_from_the_game_screen(self):
        out = run_node(
            "const page = makePage(bringPage, { books: [data], idols: ['櫻木真乃'], readTeam: async () => ['櫻木真乃', '風野灯織', '八宮めぐる', '', '', ''] });\n"
            "const seats = () => page.all('seat').map((n) => n.getAttribute('title'));\n"
            "const before = seats(); page.click('kh-team-read'); const busy = page.key('kh-team-read').getAttribute('aria-busy');\n"
            "await new Promise((r) => setImmediate(r));\n"
            "const read = seats(); const from = page.text().includes('游戏画面'); page.click('kh-team-reset');\n"
            "const none = makePage(bringPage, { books: [data], idols: ['櫻木真乃'] });\n"
            "console.log(JSON.stringify({ before, busy, read, from, after: seats(), none: Boolean(none.key('kh-team-read')) }));", self.BOOK)
        self.assertEqual(out["busy"], "true")
        self.assertEqual(out["read"][1:], ["風野灯織", "八宮めぐる", "未读取", "未读取", "未读取"])
        self.assertTrue(out["from"])
        self.assertEqual(out["after"], out["before"])
        self.assertFalse(out["none"])                     # an old host has no such command: no button

    def test_templates_open_behind_new_once_a_target_exists(self):
        out = run_node(
            "const t = p.targetFromTemplate('base');\n"
            "const page = makePage(goalsPage, { plan: { ...p.upsertTarget(p.migratePlan(null, []), t), active: t.id } });\n"
            "const closed = tiles(page).length; const label = page.key('kh-new-open').textContent;\n"
            "page.click('kh-new-open'); const open = tiles(page).map((x) => x.textContent); const cancel = page.key('kh-new-close').getAttribute('aria-label');\n"
            "page.click('kh-pick-base'); const again = page.plan.targets.length;\n"
            "page.click('kh-new-open'); page.click('kh-pick-center');\n"
            "console.log(JSON.stringify({ closed, label, open, cancel, again, after: tiles(page).length,\n"
            "  names: page.plan.targets.map((x) => x.source), active: page.plan.targets.find((x) => x.id === page.plan.active).source }));")
        self.assertEqual(out["closed"], 0)
        self.assertEqual(out["label"], "+ 新建目标")
        self.assertEqual(len(out["open"]), 10)                # 9 templates + 空白
        self.assertEqual(out["cancel"], "取消")
        self.assertEqual(out["again"], 1)                     # a template that is already a Target is switched to, not doubled
        self.assertEqual(out["after"], 0)
        self.assertEqual(out["names"], ["template:base", "template:center"])
        self.assertEqual(out["active"], "template:center")

    def test_no_target_offers_labelled_template_tiles(self):
        out = run_node(
            "const page = makePage(goalsPage);\n"
            "const cards = tiles(page).map((x) => x.textContent); const text = page.text();\n"
            "page.click('kh-pick-base');\n"
            "console.log(JSON.stringify({ cards, text, saved: page.plan.targets.map((t) => t.source), active: page.plan.active === page.plan.targets[0].id }));")
        self.assertIn("选择模板", out["text"])
        self.assertEqual(len(out["cards"]), 10)
        self.assertTrue(any(re.fullmatch(r"通用底本(通用|S\.T\.E\.P\.|say \"Halo\") · \d+ 条", c) for c in out["cards"]), out["cards"])   # what each holds
        self.assertTrue(any(re.fullmatch(r"S\.T\.E\.P\. 素材.* · \d+ 条", c) for c in out["cards"]), out["cards"])
        self.assertEqual(out["cards"][-1], "空白自行添加条目")
        self.assertEqual(out["saved"], ["template:base"])
        self.assertTrue(out["active"])

    def test_blank_target_opens_with_its_settings_and_the_recommended_entries(self):
        out = run_node(
            "const page = makePage(goalsPage); page.click('kh-pick-custom');\n"
            "const open = [Boolean(page.key('kh-target-name')), Boolean(page.key('kh-search'))];\n"
            "const first = page.nodes().find((n) => n.dataset?.focusKey?.startsWith('kh-rec-')).dataset.focusKey; page.click(first);\n"
            "const items = page.plan.targets[0].items; page.click('kh-item-0'); page.click(`kh-role-0-preferred`);\n"
            "console.log(JSON.stringify({ open, first, item: items[0].name, count: items.length, role: page.plan.targets[0].items[0].role }));")
        self.assertEqual(out["open"], [True, True])
        self.assertEqual([out["first"], out["count"]], ["kh-rec-" + out["item"], 1])
        self.assertEqual(out["role"], "preferred")            # tap an entry, change its priority in place


@unittest.skipUnless(NODE, "node is required")
class PlainWordingTests(unittest.TestCase):
    def test_role_and_strategy_labels_cover_every_choice(self):
        out = run_node(
            "console.log(JSON.stringify({ roles: r.ROLES, short: r.ROLE_SHORT, tip: r.ROLE_TIP, strat: r.STRATEGIES, label: r.STRATEGY_LABEL }));")
        self.assertEqual(set(out["short"]), set(out["roles"]))
        self.assertEqual(set(out["tip"]), set(out["roles"]))
        self.assertEqual(out["label"], {"quick": "必需的都有", "balanced": "必需和优先都有", "optimized": "都有且到理想 Lv"})
        self.assertEqual(set(out["label"]), set(out["strat"]))

    def test_entry_source_tags(self):
        out = run_node(
            "const src = (n) => r.parseEntry(n).source;\n"
            "console.log(JSON.stringify(['スタートダッシュ', '歌姫(G.R.A.D.)', 'ファンの声援(W.I.N.G.)', 'なにか未知'].map((n) => p.entrySource(n, src))));")
        self.assertEqual(out, ["G.R.A.D.", "G.R.A.D.", "W.I.N.G.", None])   # nothing invented

    def test_effect_is_the_most_frequent_in_game_reading(self):
        rows = [
            [{"name": "スタートダッシュ", "level": 3, "effect": "アピール値最大10%UP[経過ターンが短いほど効果UP]"}],
            [{"name": "スタートダッシュ", "level": 5, "effect": "アピール値最大10%UP[経過ターンが短いほど効果UP]"}],
            [{"name": "スタートダッシュ", "level": 2, "effect": "アビール値最大10%UP[経過ターンが短いほど里IP]"}],
            [{"name": "歌姫(G.R.A.D.)", "level": 4, "effect": "Vocalが2000以上のときVocalアピール値UP"}],
            [{"name": "メンタリスト", "level": 1, "effect": "当"}, {"name": "交換数UP(Leader)", "level": 1, "effect": "あいうえ"},
             {"name": "交換数UP(Leader)", "level": 2, "effect": "交換数+1回"}],
            *[[{"name": "Center適正◎", "level": 3, "effect": "フエスユニット編成時、Centerに設定した際"}]] * 3,   # first line only
            *[[{"name": "Center適正◎", "level": 4, "effect": "フェスユニット編成時、Centerに設定した際の基礎ポジションポーナスを+10%"}]] * 2,
            *[[{"name": "スタートダッシュ", "level": 4, "effect": "アピール値最大10%UP[経過ターンが短いほど効果UP]Vocal上限+"}]] * 2]
        books = [{"fingerprint": f"b{i}", "idol": "浅倉透", "rows": r} for i, r in enumerate(rows)]
        out = run_node(
            "const ix = d.effectIndex(data);\n"
            "console.log(JSON.stringify([d.effectFor(ix, { name: 'スタートダッシュ', match: 'exact' }), d.effectFor(ix, { name: '歌姫(', match: 'prefix' }),\n"
            "  d.effectFor(ix, { name: 'メンタリスト', match: 'prefix' }), d.effectFor(ix, { name: '交換数UP(Leader)', match: 'prefix' }),\n"
            "  d.effectFor(ix, { name: 'Leader適正', match: 'prefix' }), d.effectFor(ix, { name: 'Center適正◎', match: 'exact' })]));", books)
        self.assertEqual(out[0], "アピール値最大10%UP[経過ターンが短いほど効果UP]")   # clean beats noisy and a bled next-row name
        self.assertEqual(out[1], "Vocalが2000以上のときVocalアピール値UP")           # prefix entry: a matching read name
        self.assertIsNone(out[2])                                                     # a 1-char fragment is not an effect
        self.assertIsNone(out[3])                                                     # two different single readings: unsure
        self.assertIsNone(out[4])
        self.assertEqual(out[5], "フェスユニット編成時、Centerに設定した際の基礎ポジションボーナスを+10%")   # complete beats first line

    def test_single_and_double_ring_are_separate_items(self):
        out = run_node(
            "const t = p.targetFromTemplate('center');\n"
            "const ringed = (list) => list.filter((i) => /適正|オールラウンダー/.test(i.name)).map((i) => [i.name, i.match, i.group || null, i.role]);\n"
            "const old = { id: 'o', name: 'old', items: [{ name: 'Leader適正', match: 'prefix', role: 'required', min_level: 3, ideal_level: 5 },\n"
            "  { name: '適正', match: 'contains', role: 'optional', min_level: 1, ideal_level: 5 }, { name: 'オールラウンダー◎', match: 'exact', role: 'preferred', min_level: 1, ideal_level: 5 },\n"
            "  { name: 'オールラウンダー', match: 'prefix', role: 'preferred', min_level: 1, ideal_level: 5 }] };\n"
            "const plan = p.migratePlan({ version: 1, targets: [old], active: 'o' });\n"
            "const rec = p.RECOMMENDED_ITEMS.find((g) => g.key === 'attr').items.map((i) => i.name);\n"
            "console.log(JSON.stringify({ center: ringed(t.items), migrated: plan.targets[0].items.map((i) => [i.name, i.match, i.group || null, i.min_level]), rec }));")
        self.assertEqual(out["center"], [["Center適正◎", "exact", "Center適正", "required"], ["Center適正◯", "exact", "Center適正", "required"],
                                         ["オールラウンダー◎", "exact", "オールラウンダー", "preferred"], ["オールラウンダー◯", "exact", "オールラウンダー", "preferred"]])
        self.assertEqual(out["migrated"], [["Leader適正◎", "exact", "Leader適正", 3], ["Leader適正◯", "exact", "Leader適正", 3],
                                           ["適正", "contains", None, 1],                  # any aptitude stays as it was
                                           ["オールラウンダー◎", "exact", None, 1],          # already its own item: not doubled
                                           ["オールラウンダー◯", "exact", "オールラウンダー", 1]])
        self.assertEqual(out["rec"][:6], ["Vocal適正◎", "Vocal適正◯", "Dance適正◎", "Dance適正◯", "Visual適正◎", "Visual適正◯"])

    def test_no_guide_copy_in_entry_texts(self):
        for name in ("knowhow-panel.js", "knowhow-plan.js", "knowhow-workflow.js", "knowhow-library.js", "knowhow-goals.js", "knowhow-bring.js"):
            text = (UI / name).read_text(encoding="utf-8")
            for phrase in ("也是 S.T.E.P.", "常用", "推荐者", "评价分歧", "几乎任何"):
                self.assertNotIn(phrase, text, (name, phrase))

    def test_no_jargon_left_in_the_page(self):
        for name in ("knowhow-panel.js", "knowhow-workflow.js", "knowhow-rules.js", "knowhow-library.js", "knowhow-goals.js", "knowhow-bring.js"):
            text = (UI / name).read_text(encoding="utf-8")
            code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("//"))
            self.assertNotRegex(code, r'"[^"\n]*完成标准[^"\n]*"', name)
            self.assertNotIn('"达标"', text)                    # n/m on 带书, not a verdict word


@unittest.skipUnless(NODE, "node is required")
class IdolSnapTests(unittest.TestCase):
    def test_ocr_misreads_snap_to_the_roster_only_when_unique(self):
        out = run_node("console.log(JSON.stringify(data.map((n) => d.snapIdol(n))));",
                       ["篤冬優子", "幽谷鼎子", "斑鳩ル力", "黛冬優子", " 浅倉透 ", "ＡＢＣ", "", None, "透"])
        self.assertEqual(out[:5], ["黛冬優子", "幽谷霧子", "斑鳩ルカ", "黛冬優子", "浅倉透"])
        self.assertEqual(out[5], "ABC")                       # far from every name: kept as read
        self.assertIsNone(out[6])
        self.assertIsNone(out[7])
        self.assertEqual(out[8], "透")                         # a short fragment is never stretched into a name

    def test_a_stored_look_alike_name_is_shown_right_in_the_book_and_its_title(self):
        books = [{"fingerprint": f"b{i}", "title": f"【ギンコ・ビローバ】{name}", "idol": name, "rows": []}
                 for i, name in enumerate(("樋ロ円香", "大崎甘花", "謎の人"))] + [{"fingerprint": "g", "title": "283プロのノウハウブック"}]
        out = run_node("console.log(JSON.stringify(d.cleanBooks({ books: data }).map((b) => [b.idol, b.title, b.fingerprint])));", books)
        self.assertEqual(out, [["樋口円香", "【ギンコ・ビローバ】樋口円香", "b0"], ["大崎甘花", "【ギンコ・ビローバ】大崎甘花", "b1"],
                               ["謎の人", "【ギンコ・ビローバ】謎の人", "b2"], [None, "283プロのノウハウブック", "g"]])

    def test_unknown_idol_is_not_reported_bringable(self):
        out = run_node(
            "const v = await import('./ui/components/knowhow-views.js');\n"
            "const team = { verified: true, idols: ['浅倉透'], slots: [] };\n"
            "console.log(JSON.stringify([v.bookUsability({ idol: '樋口円香' }, team), v.bookUsability({ idol: '浅倉透' }, team),\n"
            "  v.bookUsability({ idol: '謎の人' }, team)]));")
        self.assertEqual(out, ["ok", "blocked", "unknown"])


class PanelGuideStaticTests(unittest.TestCase):
    def test_tabs_follow_the_order_of_use_with_step_marks(self):
        panel = (UI / "knowhow-panel.js").read_text(encoding="utf-8")
        subpages = re.search(r"export const SUBPAGES = \[(.+?)\];", panel).group(1)
        self.assertEqual(re.findall(r'\["(\w+)", "', subpages), ["library", "goals", "bring"])
        tabs = panel[panel.index("  tabs(ctx) {"):panel.index("  render() {")]
        self.assertIn('read && saved ? {} : { library: read ? "✓" : "1", goals: saved ? "✓" : "2", bring: "3" }', tabs)
        self.assertIn('counts = { library: libraryTotal(ctx.data, ctx.books), goals: ctx.plan.targets.length }', tabs)   # 书库 N = 全部 N
        render = panel[panel.index("  render() {"):panel.index("  capture() {")]
        self.assertLess(render.index("this.tabs(ctx)"), render.index("this.notices(ctx)"))   # tabs first, reminders, page
        self.assertLess(render.index("this.notices(ctx)"), render.index(", body)"))
        for gone in ("helpTip", "guideStrip", "PAGE_HELP"):
            self.assertNotIn(gone, panel)


if __name__ == "__main__":
    unittest.main()
