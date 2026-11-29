"""ノウハウ page views (ui/components/knowhow-views.js): team usability, Halo picks, STEP trio, grid location honesty,
search recipe, 整理复核 facts, produce-end comparison, coverage map and scan status. Offline, synthetic data only."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "ui"
NODE = shutil.which("node")


def run_node(body, data=None):
    script = ("const data = JSON.parse(process.argv[1]);\n"
              "const base = 'file:///' + process.cwd().replace(/\\\\/g, '/') + '/';\n"
              "const d = await import(new URL('ui/components/knowhow-data.js', base));\n"
              "const v = await import(new URL('ui/components/knowhow-views.js', base));\n"
              "const fx = (await import(new URL('ui/fixtures/knowhow-demo.js', base))).default;\n"
              "const books = d.cleanBooks(fx); const pending = d.cleanBooks({ books: fx.pending_books });\n"
              + body)
    result = subprocess.run([NODE, "--input-type=module", "-e", script, json.dumps(data, ensure_ascii=False)],
                            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


def bk(title, idol, rows, ev=None, count=1, total=None, **extra):
    return {"fingerprint": f"b-{title}", "title": title, "idol": idol, "stats": {"vo": 1, "da": 1, "vi": 1, "me": 1},
            "rows": [{"name": n, "level": lv} for n, lv in rows], "knowhow_count": len(rows) if total is None else total,
            "eval_value": ev, "count": count, **extra}


@unittest.skipUnless(NODE, "node not installed")
class KnowhowViewTests(unittest.TestCase):
    def test_library_reload_follows_completed_runs_and_scans_only(self):
        out = run_node(
            "const state = {runs:[{id:'wing-1'}],host:{knowhow_scan:{finished_seq:2,frames:10}}};"
            "const key = d.knowhowReloadKey(state);"
            "console.log(JSON.stringify({key,"
            " tick:d.knowhowReloadKey({...state,host:{knowhow_scan:{finished_seq:2,frames:20}}}),"
            " finish:d.knowhowReloadKey({...state,runs:[{id:'wing-2'}]}),"
            " scan:d.knowhowReloadKey({...state,host:{knowhow_scan:{finished_seq:3}}}),"
            " legacy:d.knowhowReloadKey({...state,runs:[{run_id:'wing-1'}]}),"
            " synced:d.knowhowReloadKey({...state,host:{...state.host,game_assets:{seq:1,modules:{'knowhow.js':1}}}}),"
            " other:d.knowhowReloadKey({...state,host:{...state.host,game_assets:{seq:1,modules:{'owned-levels.js':1}}}})}));")
        self.assertNotEqual(out["synced"], out["key"])     # the host copied a newer knowhow.js (command-line scan)
        self.assertEqual(out["other"], out["key"])
        self.assertEqual(out["tick"], out["key"])
        self.assertNotEqual(out["finish"], out["key"])
        self.assertNotEqual(out["scan"], out["key"])
        self.assertEqual(out["legacy"], out["key"])

    def test_usability_tristate_and_general_book(self):
        out = run_node(
            "const team = v.teamFromSlots([{slot:'P',label:'P',id:'1',idol:'浅倉透'},{slot:'S1',label:'S1',id:'2',idol:'樋口円香'}]);\n"
            "const half = v.teamFromSlots([{slot:'P',label:'P',id:'1',idol:'浅倉透'},{slot:'S1',label:'S1',id:'2',idol:null}]);\n"
            "const b = (idol, title) => ({ idol, title, rows: [] });\n"
            "console.log(JSON.stringify([team.verified, half.verified, half.unresolved,\n"
            " v.bookUsability(b('樋口円香'), team), v.bookUsability(b('福丸小糸'), team), v.bookUsability(b(null, '【x】?'), team),\n"
            " v.bookUsability(b(null, '283プロのノウハウブック'), null), v.bookUsability(b('福丸小糸'), half),\n"
            " v.bookUsability(b('浅倉透'), half), v.bookUsability(b('福丸小糸'), null), v.teamFromIdols([]).verified]));")
        self.assertEqual(out, [True, False, ["S1"], "blocked", "ok", "unknown", "ok", "unknown", "blocked", "unknown", False])

    def test_halo_picks_exclude_team_and_follow_matcher_order(self):
        out = run_node(
            "const team = v.teamFromDemo(fx.demo_team); const r = v.haloPicks(books, v.templateList('both'), team);\n"
            "console.log(JSON.stringify({ picks: r.picks.map((p) => [p.book.idol, p.usability, p.hits.length]),\n"
            " blocked: [...new Set(r.blocked.map((b) => b.idol))].sort(), missing: r.missing.map((m) => m.name),\n"
            " none: v.haloPicks(books, v.templateList('both'), null).picks.map((p) => p.usability),\n"
            " noneHits: v.haloPicks(books, v.templateList('both'), null).picks.map((p) => p.hits.length) }));")
        self.assertEqual(len(out["picks"]), 3)
        self.assertTrue(all(u == "ok" for _, u, _ in out["picks"]))
        team = {"浅倉透", "杜野凛世", "月岡恋鐘", "芹沢あさひ", "黛冬優子", "白瀬咲耶"}
        self.assertEqual(set(out["blocked"]), team)
        self.assertFalse({idol for idol, _, _ in out["picks"]} & team)
        self.assertEqual([h for _, _, h in out["picks"]], sorted([h for _, _, h in out["picks"]], reverse=True))
        self.assertIn("アピールUP(思い出低)", out["missing"])
        # Without a team only the 283 book can be 可带; idol books stay 需确认 (never assumed usable).
        self.assertTrue(set(out["none"]) <= {"ok", "unknown"})
        # 2026-10-24: an unverified team does not rank the 283 book above stronger 需确认 books; the matcher order holds
        self.assertEqual(out["noneHits"], sorted(out["noneHits"], reverse=True))

    def test_step_trio_coverage_and_copies(self):
        data = {"books": [bk("a", "A", [("X", 5)]), bk("b", "B", [("Y", 3)], count=2), bk("c", "C", [("Z", 1)]),
                          bk("t", "T", [("X", 6), ("Y", 6), ("Z", 6)])],
                "wanted": [{"name": "X", "purpose": "step", "min_level": 5}, {"name": "Y", "purpose": "step"},
                           {"name": "Z", "purpose": "step", "min_level": 2}, {"name": "W", "purpose": "halo"}]}
        out = run_node(
            "const bs = d.cleanBooks({ books: data.books }); const team = v.teamFromIdols(['T']);\n"
            "const r = v.stepTrio(bs, data.wanted, team);\n"
            "console.log(JSON.stringify({ slots: r.slots.map((s) => s && s.book.title), covered: r.covered.map((i) => i.name),\n"
            " gaps: r.gaps.map((i) => i.name), items: r.items.map((i) => i.name), blocked: r.blocked.map((b) => b.title) }));", data)
        self.assertEqual(out["items"], ["X", "Y", "Z"])
        self.assertEqual(sorted(t for t in out["slots"] if t), ["a", "b", "b"])  # identical copies may fill two slots
        self.assertEqual(out["covered"], ["X", "Y"])
        self.assertEqual(out["gaps"], ["Z"])  # Z Lv1 < min 2 and the only higher holder is a team idol
        self.assertEqual(out["blocked"], ["t"])

    def test_grid_location_exact_only_with_proven_grid(self):
        values = [1020, 1000, 1000] + [900 - i for i in range(16)]           # 19 tiles of a scanned 評価値 grid
        data = {"books": [bk("h", "A", [("X", 1)], ev=1020), bk("t1", "B", [("X", 1)], ev=1000), bk("t2", "C", [("Y", 1)], ev=1000),
                          bk("n", "D", [("X", 1)], ev=None), bk("f15", "E", [("Q", 4)], ev=885), bk("z", "F", [("Q", 1)], ev=777)],
                "proven": {"owned_total": 19, "grid": {"complete": True, "values": values, "owned_total": 19}},
                "short": {"owned_total": 20, "grid": {"complete": True, "values": values, "owned_total": 20}},
                "flagged": {"owned_total": 19, "grid": {"complete": False, "values": values, "owned_total": 19}}}
        out = run_node(
            "const bs = d.cleanBooks({ books: data.books }); const by = Object.fromEntries(bs.map((b) => [b.title, b]));\n"
            "const s = (k) => d.cleanScan(data[k]);\n"
            "console.log(JSON.stringify([v.gridLocation(by.h, bs, { owned_total: 19 }), v.gridLocation(by.h, bs, s('short')),\n"
            " v.gridLocation(by.t1, bs, s('flagged')), v.gridLocation(by.f15, [], s('proven')),\n"
            " v.gridLocation(by.h, bs, s('proven'), 1), v.gridLocation(by.n, bs, s('proven')), v.gridLocation(by.z, bs, s('proven')),\n"
            " s('short').grid.complete, s('proven').grid.complete]));", data)
        self.assertTrue(out[0]["approx"])  # no grid record: the old 「all read books have a value」 rule no longer suffices
        self.assertIn("1020 附近", out[0]["text"])
        self.assertNotRegex(out[0]["text"], r"第\d+页")
        self.assertTrue(out[1]["approx"])  # 19 recorded values but 所持数 20: not proven (cleanScan drops complete)
        self.assertIn("19/20", out[1]["why"])
        self.assertTrue(out[2]["approx"])  # the scan itself flagged the grid partial
        self.assertEqual(out[3]["text"], "第2页 第1行 第4列")  # counted on the grid values, not on the read books
        self.assertTrue(out[3]["exact"])
        self.assertIn("1–2列", out[4]["text"])  # one book received after the scan may push it back by one
        self.assertIn("扫描后新增 1 本", out[4]["notes"][0])
        self.assertTrue(out[5]["approx"])  # 評価値 not read for this book
        self.assertTrue(out[6]["approx"])  # value not in the scanned grid (changed since)
        self.assertEqual(out[7:], [False, True])
        ties = run_node("const bs = d.cleanBooks({ books: data.books });\n"
                        "console.log(JSON.stringify(v.gridLocation(bs[1], bs, d.cleanScan(data.proven))));", data)
        self.assertEqual(ties["text"], "第1页 第1行 第2–3列")
        self.assertFalse(ties["exact"])
        self.assertIn("同分顺序未知", ties["notes"][0])

    def test_load_reads_pending_books_and_grid_from_the_data_module(self):
        out = run_node(
            "const loaded = await d.loadKnowhowData({ demo: true }); const x = await v.loadExtras({ demo: true });\n"
            "const real = await v.loadExtras({ demo: false });\n"
            "console.log(JSON.stringify({ pending: loaded.pending.length, grid: loaded.scan.grid.complete, n: loaded.scan.grid.values.length,\n"
            " team: Boolean(x.demoTeam), pendingInExtras: 'pending' in x, real }));")
        self.assertEqual(out, {"pending": 2, "grid": True, "n": 39, "team": True, "pendingInExtras": False,
                               "real": {"demoTeam": None}})

    def test_scan_review_data_is_optional_and_only_keeps_observed_fields(self):
        rows = [
            {"grid_index": 179, "sort": "ノウハウ評価値順", "reason": "detail_title_unstable", "title": "【10個、光】浅倉透",
             "cover_name": "透", "eval_value": 880, "knowhow_count": 7, "fingerprint": "ignore", "rows": [{"name": "ignore", "level": 5}]},
            {"grid_index": 0, "sort": None, "reason": "detail_rows_missing", "title": " ", "eval_value": "999", "knowhow_count": 30},
            {"grid_index": -1, "sort": "獲得順", "reason": "detail_title_unstable"},
            {"grid_index": 2, "sort": "獲得順", "reason": 42},
        ]
        result = run_node("console.log(JSON.stringify([d.cleanScan({}).review, d.cleanScan({ review: data }).review]));", rows)
        self.assertEqual(result, [[], [
            {k: v for k, v in rows[0].items() if k not in ("fingerprint", "rows")},
            {"grid_index": 0, "sort": "", "reason": "detail_rows_missing", "title": None, "cover_name": None,
             "eval_value": None, "knowhow_count": None},
        ]])

    def test_search_recipe_does_not_claim_name_search(self):
        out = run_node(
            "const b = books.find((x) => x.title === '【示例7】樋口円香'); const loc = v.gridLocation(b, books, fx.scan, 0);\n"
            "const hits = v.haloPicks(books, v.templateList('both'), v.teamFromDemo(fx.demo_team)).picks[0].hits;\n"
            "console.log(JSON.stringify(v.searchRecipe(b, loc, hits)));")
        self.assertIn("ノウハウ評価値順，▼降順", out)
        self.assertIn("アイドル：樋口円香", out)
        self.assertIn("类别 → 效果组", out)
        self.assertIn("打开后核对四项能力", out)
        self.assertNotIn("不会替你点击", out)
        self.assertNotRegex(out, r"詳細検索[^\n]*选「")

    def test_review_facts_are_facts_not_sale_advice(self):
        data = {"books": [bk("a", "A", [("X", 2), ("Y", 1)]), bk("b", "A", [("X", 3), ("Y", 1), ("Z", 1)]),
                          bk("c", "A", [("X", 1)], protected=True), bk("d", "A", [("X", 1)], marked=True),
                          bk("e", "A", [("X", 1)], total=3), bk("f", "A", [("W", 1)]), bk("g", "B", [("Q", 1)], count=2),
                          bk("h", "C", [("X", 1)])],
                "wanted": [{"name": "W"}]}
        out = run_node(
            "const bs = d.cleanBooks({ books: data.books }); const r = v.reviewFacts(bs, data.wanted);\n"
            "console.log(JSON.stringify({ facts: r.facts.map((f) => [f.book.title, f.by.map((b) => b.title), f.copies]),\n"
            " excluded: r.excluded, note: v.REVIEW_NOTE }));", data)
        self.assertEqual(out["facts"], [["a", ["b"], 0], ["g", [], 1]])
        self.assertEqual(out["excluded"], {"protected": 1, "marked": 1, "incomplete": 1, "wanted": 1})
        self.assertEqual(out["note"], "是否出售由你决定，Maa 不会出售")

    def test_pending_notes_compare_with_library(self):
        out = run_node("console.log(JSON.stringify(v.pendingNotes(pending, books, v.templateList('both'))"
                       ".map((p) => [p.notes.map((n) => [n.text, n.wanted]), p.notHigher])));")
        self.assertEqual(out[0][0][0], ["Dance上限++ Lv5，书库最高 Lv4", True])
        self.assertEqual(out[1], [[], 3])

    def test_wanted_hits_need_the_min_level_and_summary_counts_protected_new_books(self):
        data = {"books": [bk("A", "灯織", [("Vocal上限+", 5), ("Dance上限+", 2)])],
                "pending": [bk("B", "めぐる", [("Vocal上限+", 3)], protected=True, first_seen="2026-10-11T22:00:00"),
                            bk("C", "真乃", [("Dance上限+", 4)], protected=False)]}
        wanted = [{"name": "Vocal上限+", "min_level": 4}, {"name": "Dance上限+", "min_level": 4}]
        out = run_node("const books2 = d.cleanBooks({ books: data.books }); const pend = d.cleanBooks({ books: data.pending });"
                       "console.log(JSON.stringify({ hits: d.wantedHits(books2[0], data.wanted).map((m) => [m.name, m.level]),"
                       " low: d.wantedHits(pend[0], data.wanted), seen: pend.map((b) => b.seen), prot: pend.map((b) => b.protected),"
                       " sum: d.knowhowSummary({ books: books2, pending: pend }, data.wanted) }));",
                       {**data, "wanted": wanted})
        self.assertEqual(out["hits"], [["Vocal上限+", 5]])
        self.assertEqual(out["low"], [])                       # Lv3 < min Lv4: not a hit
        self.assertEqual(out["seen"], ["2026-10-11T22:00:00", None])
        self.assertEqual(out["prot"], [True, False])
        self.assertEqual(out["sum"], {"books": 1, "pending": 2, "wantedBooks": 2, "pendingWanted": 1, "pendingProtected": 1})

    def test_coverage_map_and_scan_status(self):
        out = run_node(
            "const m = v.coverageMap(books, v.templateList('both'));\n"
            "const row = m.rows.find((r) => r.item.name === 'パーフェクトリィ');\n"
            "console.log(JSON.stringify({ first: m.idols[0], gap: m.rows.find((r) => r.item.name === 'アピールUP(思い出低)').met,\n"
            " cell: row.cells['樋口円香'].level, status: v.scanStatus(books, fx.scan, pending.length),\n"
            " unknown: v.scanStatus(books, null).text, full: v.scanStatus(books.filter((b) => b.complete), { owned_total: 32 }) }));")
        self.assertEqual(out["gap"], 0)
        self.assertEqual(out["cell"], 5)
        self.assertEqual(out["status"]["text"], "已读 33/39 本详情，结果仅覆盖已读部分")
        self.assertTrue(out["status"]["partial"])
        self.assertIn("所持总数未读取", out["unknown"])
        self.assertFalse(out["full"]["partial"])

    def test_library_query_and_sort(self):
        out = run_node(
            "const w = v.templateList('both'); const t = (rows) => rows.map((r) => r.book.title);\n"
            "console.log(JSON.stringify({ lv: t(v.libraryRows(books, w, { query: 'Lv4 Dance上限' })),\n"
            " joined: t(v.libraryRows(books, w, { query: 'lv4dance上限 樋口' })), idol: t(v.libraryRows(books, w, { query: '円香' })).length,\n"
            " ev: v.libraryRows(books, w, { sort: 'eval' }).map((r) => r.book.eval_value).slice(0, 3),\n"
            " parsed: v.parseQuery('Lv5 Vocal上限') }));")
        self.assertEqual(out["joined"], ["【示例7】樋口円香"])
        self.assertIn("【示例7】樋口円香", out["lv"])
        self.assertEqual(out["idol"], 4)
        self.assertEqual(out["ev"], [1020, 1010, 1010])
        self.assertEqual(out["parsed"], [{"level": 5, "text": "vocal上限"}])

    def test_library_filters_and_facets(self):
        # 2026-10-13 书库: status chips, idol, one ノウハウ at ≥ Lv; facets list idols and ノウハウ names with counts.
        data = [bk("A", "樋口円香", [("Vocal上限UP", 5), ("思い出+", 3)], protected=True, complete=True),
                bk("B", "福丸小糸", [("Vocal上限UP", 2)], complete=True),
                bk("C", "福丸小糸", [("思い出+", 5)], complete=False)]
        out = run_node(
            "const bs = d.cleanBooks({ books: data }); const rows = v.libraryRows(bs, []);\n"
            "const t = (o) => v.filterLibrary(rows, o).map((r) => r.book.title).sort();\n"
            "console.log(JSON.stringify({ prot: t({ status: 'protected' }), idol: t({ idol: '福丸小糸' }),\n"
            " lv: t({ entry: 'Vocal上限UP', minLevel: 3 }), all: t({}), facets: v.libraryFacets(bs) }));", data)
        self.assertEqual(out["prot"], ["A"])
        self.assertEqual(out["idol"], ["B", "C"])
        self.assertEqual(out["lv"], ["A"])
        self.assertEqual(out["all"], ["A", "B", "C"])
        self.assertEqual(out["facets"]["idols"], [["樋口円香", 1], ["福丸小糸", 2]])
        self.assertEqual(sorted(out["facets"]["entries"]), [["Vocal上限UP", 2], ["思い出+", 2]])

    def test_templates_are_labelled_and_sanitised(self):
        out = run_node("console.log(JSON.stringify([v.templateList('halo'), v.templateList('step'), v.templateList('both')]));")
        halo, step, both = out
        self.assertTrue(all(i["purpose"] == "halo" for i in halo))
        self.assertTrue(all(i["purpose"] == "step" for i in step))
        self.assertEqual(len(both), len(halo) + len(step) - 2)  # 思い出(ノウハウ) and エキシビションマッチ merged to "any"
        self.assertEqual({i["name"] for i in both if i["purpose"] == "any"}, {"思い出(ノウハウ)", "エキシビションマッチ"})


class KnowhowPanelStaticTests(unittest.TestCase):
    def test_panel_never_sells_and_keeps_future_options_disabled(self):
        panel = (UI / "components" / "knowhow-panel.js").read_text(encoding="utf-8")
        views = (UI / "components" / "knowhow-views.js").read_text(encoding="utf-8")
        self.assertNotIn("SELL_TITLE", panel)
        self.assertNotIn("sell_candidates", panel)
        self.assertNotIn("extras.pending", panel)    # pending books come from the real data module, not the fixture path
        self.assertNotIn("fixtures/knowhow-demo.js", views[views.index("export async function loadExtras"):].split("if (!demo)")[0])
        self.assertIn("this.scanControl()", panel)            # 「扫描ノウハウ」 (knowhow-scan.js)
        self.assertNotIn("kh-k4", panel)    # 2026-10-24: no disabled 打マーク option (Maa never marks books)
        self.assertIn("RECOMMENDED_ITEMS", panel)          # 添加条目 = the researched recommended entries
        flow = (UI / "components" / "knowhow-workflow.js").read_text(encoding="utf-8")
        for text in (panel, flow):
            self.assertNotIn("selectEl(", text)               # 2026-10-24: pills and the inline book picker, no dropdowns
        self.assertIn("REVIEW_NOTE", panel)
        for text in (panel, views):
            for forbidden in ("bridge.request", ".request(", "startRun", "setOption", "run.start", "allow_spend"):
                self.assertNotIn(forbidden, text)
        # setTab = navigation only (编队未设置 → Produce page)
        self.assertEqual(set(re.findall(r"actions\??\.(\w+)", panel)), {"setPref", "setTab", "knowhowScanStart", "knowhowScanStop"})
        self.assertNotRegex(views, r"\bdocument\.|\bwindow\.")  # pure module


if __name__ == "__main__":
    unittest.main()


class KnowhowCompactViewTests(unittest.TestCase):
    def test_group_collapse_and_short_names(self):
        books = [bk("A", "樋口円香", [("思い出(ノウハウ)+", 5), ("歌姫", 3)], ev=900),
                 dict(bk("A", "樋口円香", [("歌姫", 3), ("思い出(ノウハウ)+", 5)], ev=900, count=2), fingerprint="b-A2"),
                 bk("B", "福丸小糸", [("歌姫", 1)]),
                 bk("C", "福丸小糸", [("歌姫", 2)], total=3)]
        out = run_node(
            "const bs = d.cleanBooks({ books: data });\n"
            "const rows = v.collapseIdentical(bs.map((book) => ({ book })));\n"
            "const cls = (b) => (b.title === 'A' ? 'completed' : b.title === 'B' ? 'one' : 'zzz');\n"
            "const groups = v.groupLibrary(rows, cls);\n"
            "console.log(JSON.stringify({ copies: rows.map((r) => r.copies), groups: groups.map((g) => [g.key, g.kinds, g.copies]),\n"
            "  open: v.defaultOpenGroup(groups), openMain: v.defaultOpenGroup(groups, 'b-B'),\n"
            "  names: [v.shortName('思い出(ノウハウ)+'), v.shortName('歌姫(G.R.A.D.)'), v.shortName('エキシビションマッチ強化アピール'), v.shortName('アピールUP(思い出高)'), v.shortName('アピールUP(思い出低)')] }));",
            books)
        self.assertEqual(out["copies"], [3, 1, 1])  # identical content collapses ×N; incomplete books never merge
        self.assertEqual(out["groups"], [["completed", 1, 3], ["one", 1, 1], ["other", 1, 1]])
        self.assertEqual(out["open"], "completed")
        self.assertEqual(out["openMain"], "one")
        self.assertEqual(out["names"][:2], ["思い出+", "歌姫"])
        self.assertEqual(out["names"][3:], ["アピUP(高)", "アピUP(低)"])   # high / low stay apart when shortened
        self.assertTrue(out["names"][2].startswith("エキシビ") and out["names"][2].endswith("…"))

    def test_duplicates_chip_counts_copy_records_and_recent_sort(self):
        # 2026-11-28 书库: 「重复」 = rows standing for >= 2 physical books (same record ×N or identical content under
        # another fingerprint); chip counts are physical books; each copy lists what tells it apart (only fields that differ).
        books = [bk("A", "樋口円香", [("歌姫", 3)], ev=900, protected=True, first_seen="2026-10-12T00:00:00Z"),
                 dict(bk("A", "樋口円香", [("歌姫", 3)], ev=900, protected=False, first_seen="2026-11-27T00:00:00Z"), fingerprint="b-A2"),
                 bk("B", "福丸小糸", [("歌姫", 1)], ev=950, count=2, protected=False, first_seen="2026-11-01T00:00:00Z"),
                 bk("C", "福丸小糸", [("歌姫", 2)], ev=980, protected=False)]
        out = run_node(
            "const bs = d.cleanBooks({ books: data }).map((b) => ({ ...b, complete: true }));\n"
            "const rows = v.libraryRows(bs, []);\n"
            "const dupes = v.libraryList(rows, { status: 'dupes' });\n"
            "const a = dupes.find((r) => r.book.title === 'A');\n"
            "console.log(JSON.stringify({ dupes: dupes.map((r) => [r.book.title, r.copies]).sort(),\n"
            "  all: v.libraryList(rows, {}).length, counts: v.statusCounts(rows, new Map([['b-C', { copies: 1 }]])),\n"
            "  rec: v.copyRecords(a), single: v.copyRecords(dupes.find((r) => r.book.title === 'B')).records.map((r) => r.count),\n"
            "  recent: v.libraryRows(bs, [], { sort: 'new' }).map((r) => r.book.fingerprint),\n"
            "  keys: v.LIBRARY_STATUS.map(([k]) => k) }));", books)
        self.assertEqual(out["dupes"], [["A", 2], ["B", 2]])
        self.assertEqual(out["all"], 3)
        self.assertEqual(out["counts"], {"all": 5, "wanted": 0, "sell": 1, "dupes": 4, "protected": 1, "unprotected": 4, "incomplete": 0})
        self.assertEqual(out["rec"]["differs"], ["protected"])      # same 評価値 and stats: only 保護 tells them apart
        self.assertEqual(out["rec"]["copies"], 2)
        self.assertEqual(out["rec"]["protected"], 1)
        self.assertEqual([r["seen"][:10] for r in out["rec"]["records"]], ["2026-10-12", "2026-11-27"])
        self.assertEqual(out["single"], [2])                         # one record ×2 stays one line
        self.assertEqual(out["recent"], ["b-A2", "b-B", "b-A", "b-C"])   # newest first, unread time last
        self.assertNotIn("source", out["keys"])
        self.assertIn("dupes", out["keys"])

    def test_compare_model_aligns_entries_and_marks_the_best(self):
        # 2026-11-28 书本对比: one column per book, rows aligned by entry name (head first), missing = null.
        books = [bk("A", "樋口円香", [("思い出+", 3), ("VocalUP", 2)], ev=900),
                 bk("B", "福丸小糸", [("思い出+", 5), ("歌姫", 1)], ev=950)]
        out = run_node(
            "const m = v.compareModel(d.cleanBooks({ books: data }));\n"
            "console.log(JSON.stringify({ ev: m.stats[0], entries: m.entries.map((e) => [e.label, e.values, e.best, e.same, e.shared]) }));", books)
        self.assertEqual(out["ev"]["values"], [900, 950])
        self.assertEqual(out["ev"]["best"], 950)
        self.assertEqual(out["entries"], [["VocalUP", [2, None], 2, False, False],      # head entry first
                                          ["思い出+", [3, 5], 5, False, True],
                                          ["歌姫", [None, 1], 1, False, False]])

    def test_entry_filter_and_catalog_groups(self):
        # 词条 filter: books with all / any ticked entries at >= min Lv; the catalogue groups every obtainable entry by the
        # scenario that gives it (knowhow-sources.js; several scenarios = 通用) and counts the books holding it.
        books = [bk("A", "樋口円香", [("パーフェクトリィ", 3), ("WING優勝", 1)], ev=900),
                 bk("B", "福丸小糸", [("パーフェクトリィ", 5)], ev=950),
                 bk("C", "浅倉透", [("WING優勝", 2)], ev=990)]
        out = run_node(
            "const bs = d.cleanBooks({ books: data }); const rows = v.libraryRows(bs, [], { sort: 'eval' });\n"
            "const t = (picks, o) => v.entryFilter(rows, picks, o).map((r) => r.book.title);\n"
            "const cat = v.entryCatalog(bs); const where = (n) => cat.find((g) => g.entries.some((e) => e.name === n));\n"
            "const count = (n) => where(n).entries.find((e) => e.name === n).count;\n"
            "console.log(JSON.stringify({ all: t(['パーフェクトリィ', 'WING優勝'], {}), any: t(['パーフェクトリィ', 'WING優勝'], { mode: 'any' }),\n"
            "  lv: t(['パーフェクトリィ'], { minLevel: 4 }), none: t([], {}).length,\n"
            "  hit: v.entryFilter(rows, ['WING優勝'], {})[0].hits[0],\n"
            "  groups: [where('パーフェクトリィ').key, where('WING優勝').key, where('思い出(ノウハウ)++').key, where('施設効率相談').key],\n"
            "  counts: [count('パーフェクトリィ'), count('施設効率相談')] }));", books)
        self.assertEqual(out["all"], ["A"])
        self.assertEqual(out["any"], ["C", "B", "A"])                  # library sort kept
        self.assertEqual(out["lv"], ["B"])
        self.assertEqual(out["none"], 3)                               # no ticks = no filter
        self.assertEqual(out["hit"], {"name": "WING優勝", "level": 2})  # the ticked entry leads the row's chips
        self.assertEqual(out["groups"], ["GRAD", "WING", "common", "HALO"])
        self.assertEqual(out["counts"], [2, 0])                        # obtainable but not in the library: 0

    def test_manual_edit_replaces_an_unfinished_record_until_a_scan_reads_it(self):
        books = [bk("A", "樋口円香", [("思い出+", None)], ev=900, total=3, complete=False),
                 bk("B", "福丸小糸", [("歌姫", 2)], ev=950)]
        out = run_node(
            "const p = await import(new URL('ui/components/knowhow-plan.js', base));\n"
            "const bs = d.cleanBooks({ books: data }); const a = bs[0];\n"
            "const plan = p.editBook(p.migratePlan(null, []), a, { idol: '樋口円香', rows: [{ name: '思い出+', level: 4 }, { name: '歌姫', level: 1 }] });\n"
            "const saved = p.migratePlan(JSON.parse(JSON.stringify(plan)), []);\n"
            "const merged = p.mergeBooks(bs, saved);\n"
            "const read = p.mergeBooks([{ ...a, fingerprint: 'b-A', complete: true }, bs[1]], saved);\n"
            "const again = p.editBook(saved, merged.find((b) => b.replaces), { rows: [{ name: '思い出+', level: 5 }] });\n"
            "console.log(JSON.stringify({ fps: merged.map((b) => b.fingerprint), edit: merged.find((b) => b.replaces),\n"
            "  read: read.map((b) => b.fingerprint), again: again.userBooks.length }));", books)
        self.assertEqual(out["fps"], ["b-B", "u-e-b-A"])                 # the edit stands in for the unfinished record
        self.assertEqual(out["edit"]["replaces"], "b-A")
        self.assertEqual(out["edit"]["eval_value"], 900)                 # 評価値 kept: location still works
        self.assertTrue(out["edit"]["complete"])
        self.assertEqual(out["read"], ["b-A", "b-B"])                    # a full read wins, the edit is ignored
        self.assertEqual(out["again"], 1)                                # editing the edit overwrites it

    def test_manual_edit_rows_come_from_the_catalogue(self):
        out = run_node(
            "const names = new Set(['歌姫', 'パーフェクトリィ']);\n"
            "const c = (rows) => v.checkEdit({ rows }, names);\n"
            "console.log(JSON.stringify([c([{ name: '歌姫', level: 3 }, { name: '', level: null }]), c([{ name: '歌姫x', level: 3 }]),\n"
            "  c([{ name: '歌姫', level: null }]), c([])]));")
        ok, typed, nolv, empty = out
        self.assertEqual(ok, {"rows": [{"name": "歌姫", "level": 3}], "errors": []})   # an untouched new row is dropped
        self.assertEqual(typed["errors"], ["有条目不在词条列表里"])
        self.assertEqual(nolv["errors"], ["有一行没有选 Lv"])
        self.assertEqual(empty["errors"], ["至少一条"])
        panel = (UI / "components" / "knowhow-panel.js").read_text(encoding="utf-8")
        edit = panel[panel.index("  editTable(book, ctx) {"):panel.index("  /**\n   * 条目相同")]
        self.assertNotIn("textarea", edit)                     # no free text: entries and 名义 are picked
        self.assertNotIn('type: "text"', edit)

    def test_library_has_no_book_source_filter(self):
        # 2026-11-28 (user): a book's origin scenario is not recorded; an entry tag (「WING優勝」) says nothing about the book.
        panel = (UI / "components" / "knowhow-panel.js").read_text(encoding="utf-8")
        self.assertNotIn("来源剧本", panel)
        self.assertNotIn("view.src", panel)
        self.assertNotIn("kh-lib-src", panel)
        # 书本对比 is a view of 书库 (not inside 整理复核); the 新获得 notice closes per viewer and comes back for new books
        self.assertIn('const LIB_MODES = [["list", "全部书"], ["compare", "书本对比"]];', panel)
        self.assertNotIn("compareTool", panel[panel.index("  reviewSection("):])
        self.assertIn("saveLocal(PENDING_HIDDEN_KEY, data.pending.map((b) => b.fingerprint))", panel)
        self.assertIn("data.pending.some((b) => !hidden.includes(b.fingerprint))", panel)
        # 重新读取 only opens the existing 读取书库 confirmation (no new host message)
        self.assertIn('openKnowhowScanConfirm({ mode: "scan", onConfirm: (mode) => actions.knowhowScanStart?.(mode) }) }, "重新读取")', panel)

    def test_auto_step_book_entries(self):
        books = [{"title": "【ポシェットの中には】 福丸小糸", "stats": {"vo": 110, "da": 30, "vi": 30, "me": 40}, "eval_value": 1010},
                 {"title": "【A】x", "stats": {"vo": 1, "da": 1, "vi": 1}, "eval_value": 10},
                 {"title": "【A】x", "stats": {"vo": 1, "da": 1, "vi": 1, "me": 1}, "eval_value": None},
                 {"title": "a/b", "stats": {"vo": 1, "da": 1, "vi": 1, "me": 1}, "eval_value": 10},
                 {"title": "【ＡＢ】x", "stats": {"vo": 1, "da": 1, "vi": 1, "me": 2001}, "eval_value": 10}]
        out = run_node("console.log(JSON.stringify(data.map(v.autoStepBook)));", books)
        # prefs.auto_step_books (Weekly Produce 带书「ノウハウ页指定」): title NFKC without spaces, all of Vo/Da/Vi/Me/評価値 read
        self.assertEqual(out[0], {"title": "【ポシェットの中には】福丸小糸", "vo": 110, "da": 30, "vi": 30, "me": 40, "eval": 1010})
        self.assertEqual(out[1:], [None, None, None, None])
        panel = (UI / "components" / "knowhow-panel.js").read_text(encoding="utf-8")
        self.assertIn('actions.setPref("auto_step_books", entries)', panel)
        self.assertIn('"设为 Auto 带书"', panel)
        self.assertIn("loc.position > PER_PAGE", panel)   # Auto only looks at the picker's first screen

    def test_library_can_set_halo_book_without_a_target_and_distinguish_copies(self):
        first = bk("【A】福丸小糸", "福丸小糸", [("Dance上限UP", 5)], ev=880)
        second = {**first, "fingerprint": "b-copy", "stats": {**first["stats"], "da": 2}}
        out = run_node("""
await import('./tests/fixtures/ui/fake_dom.mjs');
const createElement = document.createElement;
document.createElement = (tag) => Object.assign(createElement(tag), { style: {} });
globalThis.HTMLElement = class {};
const registry = new Map();
globalThis.customElements = { define: (key, cls) => registry.set(key, cls) };
await import('./ui/components/knowhow-panel.js');
const panel = new (registry.get('sc-knowhow-panel'))();
const chosen = [];
const state = { prefs: {} };
panel._data = { state, actions: { setPref(key, value) {
  chosen.push([key, value]);
  const { title, ...fields } = value[0];
  state.prefs[key] = [{ ...fields, title }];
} } };
panel.compareList = () => [];
panel.locate = () => ({ approx: true, text: '評価値 880' });
panel.go = (patch) => { panel.nextView = patch; };
const entries = d.cleanBooks({ books: data });
const [one, two] = entries;
const ctx = { team: {}, wanted: [], ws: { books: entries, plan: { runs: [] } } };
const nodes = (root) => [root, ...root.childNodes.flatMap(nodes)];
const button = (root, key) => nodes(root).find((n) => n.dataset?.focusKey === key);
const click = (node) => (node.listeners.click || []).forEach((fn) => fn());
const single = panel.sheetRow({ book: one, hits: [] }, ctx);
const available = button(panel.bookDetail(one, [], ctx), `kh-halo-book-${one.fingerprint}`);
click(available);
const pair = v.copyRecords({ book: one, same: [two] });
const picker = button(panel.bookDetail(one, [], ctx, pair), `kh-halo-book-${two.fingerprint}`);
click(picker);
const summary = panel.haloBookSelection();
click(button(summary, 'kh-halo-library'));
const missing = panel.haloBookButton({ ...one, eval_value: null });
click(missing);
console.log(JSON.stringify({ chosen, selected: [panel.isHaloBook(one), panel.isHaloBook(two)],
  idleTag: single.textContent.includes('Halo 带书'),
  activeTag: panel.sheetRow({ book: one, same: [two], hits: [] }, ctx).textContent.includes('Halo 带书'),
  summary: summary.textContent, nextView: panel.nextView,
  disabled: missing.getAttribute('disabled'), reason: missing.getAttribute('title') }));
""", [first, second])
        self.assertEqual([key for key, _ in out["chosen"]], ["halo_book", "halo_book"])
        self.assertEqual([value[0]["da"] for _, value in out["chosen"]], [1, 2])
        self.assertEqual(out["selected"], [False, True])
        self.assertFalse(out["idleTag"])
        self.assertTrue(out["activeTag"])
        self.assertIn("【A】福丸小糸 · 評価値 880", out["summary"])
        self.assertEqual(out["nextView"], {"sub": "library", "libMode": "list"})
        self.assertEqual(out["disabled"], "")
        self.assertIn("評価値", out["reason"])

    def test_library_review_filter_lists_scan_hints_without_creating_trusted_books(self):
        book = bk("【A】福丸小糸", "福丸小糸", [("Dance上限UP", 5)], ev=900, total=3)
        review = [
            {"grid_index": 179, "sort": "ノウハウ評価値順", "reason": "detail_title_unstable", "title": "【10個、光】浅倉透",
             "cover_name": "透", "eval_value": 880, "knowhow_count": 7},
            {"grid_index": 0, "sort": "獲得順", "reason": "unknown_reason", "title": None, "cover_name": "透",
             "eval_value": None, "knowhow_count": None},
        ]
        out = run_node("""
await import('./tests/fixtures/ui/fake_dom.mjs');
const createElement = document.createElement;
document.createElement = (tag) => Object.assign(createElement(tag), { style: {} });
globalThis.HTMLElement = class {};
const registry = new Map();
globalThis.customElements = { define: (key, cls) => registry.set(key, cls) };
await import('./ui/components/knowhow-panel.js');
const panel = new (registry.get('sc-knowhow-panel'))();
panel._data = { state: { prefs: {} } };
panel.compareList = () => [];
panel.reviewSection = () => null;
const library = { books: d.cleanBooks({ books: [data.book] }), pending: [], scan: d.cleanScan({ review: data.review }), loaded: true };
const ctx = { data: library, wanted: [], ws: {} };
let page;
panel.render = () => { page = panel.libraryPage(ctx); };
const nodes = (root) => [root, ...root.childNodes.flatMap(nodes)];
const button = (key) => nodes(page).find((n) => n.dataset?.focusKey === key);
const list = () => nodes(page).find((n) => n.tagName === 'UL' && n.getAttribute('aria-label') === '需核对');
const click = (key) => (button(key).listeners.click || []).forEach((fn) => fn());
const hasPartialBook = () => Boolean(button('kh-row-' + data.book.fingerprint));
panel.render();
const before = { review: button('kh-st-review').textContent, incomplete: button('kh-st-incomplete').textContent, all: button('kh-st-all').textContent,
  hidesRecords: !list() };
click('kh-st-review');
const reviewView = { rows: list().childNodes.map((row) => row.textContent), containsButton: nodes(list()).some((n) => n.tagName === 'BUTTON'),
  hidesBook: !hasPartialBook(), hidesBookSearch: !button('kh-lib-search') };
click('kh-st-incomplete');
const incompleteView = { holdsBook: hasPartialBook(), hidesRecords: !list(), hasBookSearch: Boolean(button('kh-lib-search')) };
const reviewOnly = panel.libraryPage({ ...ctx, data: { ...library, books: [] } });
library.scan = d.cleanScan({});
panel.render();
console.log(JSON.stringify({ before, reviewView, incompleteView, reviewOnly: reviewOnly.textContent, supportsOldExport: !button('kh-st-review') }));
""", {"book": book, "review": review})
        self.assertEqual(out["before"], {"review": "需核对2", "incomplete": "未读完1", "all": "全部1", "hidesRecords": True})
        reviews = out["reviewView"].pop("rows")
        self.assertEqual(out["reviewView"], {"containsButton": False, "hidesBook": True, "hidesBookSearch": True})
        for text in ("【10個、光】浅倉透", "扫描时第 180 格（ノウハウ評価値順）", "封面读到「透」", "評価値 880", "7 条词条", "书名识别不稳定"):
            self.assertIn(text, reviews[0])
        self.assertEqual(reviews[1], "书名未读到扫描时第 1 格（獲得順） · 封面读到「透」 · 详情未读完")
        self.assertEqual(out["incompleteView"], {"holdsBook": True, "hidesRecords": True, "hasBookSearch": True})
        self.assertIn("需核对 2", out["reviewOnly"])
        self.assertIn("【10個、光】浅倉透", out["reviewOnly"])
        self.assertTrue(out["supportsOldExport"])
