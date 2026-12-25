"""Card library controls and truthful partial results; offline DOM stand-in only."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRELUDE = (
    "import './tests/fixtures/ui/fake_dom.mjs';"
    "const m = await import('./ui/components/card-library.js');"
    "const find = (n,k) => n?.dataset?.focusKey === k ? n : (n?.childNodes||[]).reduce((a,c)=>a||find(c,k),null);"
    "const data = JSON.parse(process.argv[1]);"
)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class CardLibraryUiTests(unittest.TestCase):
    def run_node(self, body, data=None):
        result = subprocess.run(["node", "--input-type=module", "-e", PRELUDE + body, json.dumps(data)],
                                cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_first_use_is_one_explicit_click_even_without_game(self):
        out = self.run_node(
            "let updates=0; const host={connected:false,card_library:{supported:true,state:'idle'}};"
            "const view=m.cardLibraryView({host},{cardLibraryUpdate:()=>updates++});"
            "const btn=find(view,'card-library-update'); const before=updates;"
            "btn.listeners.click[0](); console.log(JSON.stringify({before,updates,disabled:btn.getAttribute('disabled'),text:view.textContent,title:btn.getAttribute('title')}));")
        self.assertEqual(out["before"], 0)
        self.assertEqual(out["updates"], 1)
        self.assertIsNone(out["disabled"])
        self.assertNotIn("卡牌数据", out["text"])   # UI round 2: title lives on parent fold header
        self.assertIn("未下载", out["text"])
        self.assertNotIn("卡图", out["text"])
        self.assertIn("下载卡牌数据与图片", out["title"])   # 2026-10-24: the explanation is the button tooltip
        self.assertIn("约 35 分钟", out["title"])
        self.assertNotIn("持有卡", out["text"])

    def test_card_details_status_for_auto_produce(self):
        # 2026-11-23 (user): 自动挖矿 needs the details; a remaining-time estimate while they download
        out = self.run_node(
            "const fresh=m.cardDetailsStatus({card_library:{supported:true,state:'idle'}});"
            "const busy=m.cardDetailsStatus({card_library:{supported:true,state:'running',phase:'cards',updated_cards:400,total_cards:1522}});"
            "const done=m.cardDetailsStatus({card_library:{supported:true,state:'done',last:{cards_complete:true,local_cards:1522}}});"
            "console.log(JSON.stringify({fresh,busy,done}));")
        self.assertEqual((out["fresh"]["ready"], out["fresh"]["minutes"]), (False, 30))
        self.assertEqual((out["busy"]["ready"], out["busy"]["minutes"]), (False, 22))      # 1122 left x 1.15 s (2026-12-15)
        self.assertTrue(out["done"]["ready"])

    def test_wing_banner_shows_until_details_are_complete(self):
        script = ("import './tests/fixtures/ui/fake_dom.mjs';"
                  "globalThis.HTMLElement ||= class {}; globalThis.customElements ||= { define() {}, get() { return null; } };"
                  "const w = await import('./ui/components/wing-panel.js');"
                  "let clicks=0; const a={cardLibraryUpdate:()=>clicks++};"
                  "const miss=w.cardDetailsBanner({host:{card_library:{supported:true,state:'idle'}}},a);"
                  "const find=(n,k)=>n?.dataset?.focusKey===k?n:(n?.childNodes||[]).reduce((x,c)=>x||find(c,k),null);"
                  "find(miss,'wing-library-download').listeners.click[0]();"
                  "const busy=w.cardDetailsBanner({host:{card_library:{supported:true,state:'running',phase:'cards',updated_cards:10,total_cards:100}}},a);"
                  "const done=w.cardDetailsBanner({host:{card_library:{supported:true,state:'done',last:{cards_complete:true,local_cards:5}}}},a);"
                  "console.log(JSON.stringify({miss:miss.textContent,missTitle:miss.getAttribute('title'),clicks,busy:busy.textContent,done:done===null,"
                  "busyButton:!!find(busy,'wing-library-download')}));")
        result = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT, capture_output=True, text=True,
                                encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertIn("缺少卡牌数据", out["miss"])
        self.assertIn("Produce 需要卡牌数据", out["missTitle"])
        self.assertEqual(out["clicks"], 1)
        self.assertIn("10/100", out["busy"])
        self.assertFalse(out["busyButton"])
        self.assertTrue(out["done"])

    def test_progress_can_be_paused_without_second_start(self):
        # 2026-12-15: 暂停 instead of 停止; no second start button while it runs
        out = self.run_node(
            "let pauses=0; const host={card_library:{supported:true,state:'running',phase:'cards',updated_cards:100,total_cards:1471}};"
            "const view=m.cardLibraryView({host},{cardLibraryPause:()=>pauses++});"
            "find(view,'card-library-pause').listeners.click[0]();"
            "console.log(JSON.stringify({pauses,update:!!find(view,'card-library-update'),text:view.textContent}));")
        self.assertEqual(out["pauses"], 1)
        self.assertFalse(out["update"])
        self.assertIn("100/1471", out["text"])

    CARD = ("const view=m.cardLibraryView({host:data.host,policy:data.policy},{cardLibraryResume:()=>0});"
            "const bars={};const walk=(n)=>{if(n?.dataset?.bar)bars[n.dataset.bar]={text:n.textContent,done:n.getAttribute('class').includes('is-complete')};(n?.childNodes||[]).forEach(walk)};walk(view);"
            "console.log(JSON.stringify({kind:view.dataset.state,text:view.textContent,bars,summary:m.cardLibrarySummary(m.cardLibraryModel(data.host)),"
            "scan:!!find(view,'card-library-scan'),"
            "pause:!!find(view,'card-library-pause'),resume:!!find(view,'card-library-resume'),update:find(view,'card-library-update')?.textContent||null}));")

    def card(self, host, policy=None):
        return self.run_node(self.CARD, {"host": {"card_library": host}, "policy": policy})

    def test_state_downloading_art_shows_two_bars_without_hint(self):
        out = self.card({"supported": True, "state": "running", "phase": "icons", "icons_ready": False, "updated_icons": 300,
                         "total_icons": 1538, "owned_known": False, "eta_s": 2000})
        self.assertEqual(out["kind"], "downloading")
        self.assertIn("下载中 · 剩余约 33 分钟", out["text"])
        self.assertIn("300/1538", out["bars"]["icons"]["text"])
        self.assertFalse(out["bars"]["icons"]["done"])
        self.assertIn("卡牌资料", out["text"])
        self.assertTrue(out["pause"])
        self.assertFalse(out["scan"])
        self.assertNotIn("扫描", out["text"])

    def test_state_art_done_data_downloading_shows_scan_hint(self):
        out = self.card({"supported": True, "state": "running", "phase": "rest", "icons_ready": True, "updated_icons": 1538,
                         "total_icons": 1538, "owned_known": False, "rest_done": 340, "rest_total": 1538, "eta_s": 1400},
                        {"card_scan_ready": True})
        self.assertTrue(out["bars"]["icons"]["done"])
        self.assertIn("✓", out["bars"]["icons"]["text"])
        self.assertIn("340/1538", out["bars"]["data"]["text"])
        self.assertIn("卡图已就绪，可扫描持有卡", out["text"])
        self.assertTrue(out["scan"])
        self.assertNotIn("持有卡资料", out["text"])
        self.assertIn("%", out["summary"])

    def test_state_catalogue_check_has_no_bars(self):
        out = self.card({"supported": True, "state": "running", "phase": "catalog"})
        self.assertIn("检查卡牌列表…", out["text"])
        self.assertEqual(out["bars"], {})

    def test_catalog_icons_and_items_show_current_progress_even_after_a_completed_run(self):
        host = {"supported": True, "state": "running",
                "last": {"cards_complete": True, "local_cards": 1538, "catalog_cards": 1538}}
        catalog = self.card({**host, "phase": "catalog", "catalog_done": 7, "catalog_total": 33})
        self.assertIn("卡牌目录 7/33", catalog["text"])
        self.assertEqual(catalog["summary"], "卡牌目录 7/33")
        icons = self.card({**host, "phase": "icons", "total_icons": 1546, "updated_icons": 1539,
                           "rest_total": 1546, "rest_done": 1546, "total_cards": 0})
        self.assertIn("1539/1546", icons["bars"]["icons"]["text"])
        self.assertNotIn("100%", icons["summary"])
        self.assertNotIn("data", icons["bars"])
        items = self.card({**host, "phase": "items", "items_done": 5, "items_total": 11, "icons_ready": True})
        self.assertIn("道具图标 5/11", items["text"])
        self.assertEqual(items["summary"], "道具图标 5/11")
        self.assertTrue(items["scan"])
        self.assertTrue(items["pause"])

    def test_local_pack_has_images_without_online_report(self):
        out = self.card({"supported": True, "state": "idle", "icons_ready": True})
        self.assertIn("卡图已安装", out["text"])
        self.assertEqual(out["summary"], "卡图已安装")
        self.assertEqual(out["update"], "更新")
        self.assertNotIn("已是最新", out["text"])

    def test_item_failures_identified_separately_from_card_images(self):
        out = self.card({"state": "done", "last": {"status": "unchanged", "cards_complete": True,
                         "local_cards": 1546, "items_failed": 2}})
        self.assertIn("2 个道具图标未下载", out["text"])
        self.assertNotIn("已是最新", out["text"])

    def test_state_busy_source_keeps_its_line(self):
        out = self.card({"supported": True, "state": "running", "phase": "cards", "retry_in": 30, "updated_cards": 10, "total_cards": 100})
        self.assertIn("数据源繁忙，稍后自动继续", out["text"])

    def test_state_paused_shows_saved_progress_and_resume(self):
        out = self.card({"supported": True, "state": "paused", "resumable": True, "last": {
            "cards_complete": False, "local_cards": 500, "catalog_cards": 1000, "icons_present": 1000, "icons_total": 1000,
            "owned_ready": False, "owned_total": 0}})
        self.assertEqual(out["kind"], "paused")
        self.assertIn("已暂停 · 进度已保存", out["text"])
        self.assertIn("500/1000", out["bars"]["data"]["text"])
        self.assertIn("1000/1000", out["bars"]["icons"]["text"])
        self.assertTrue(out["resume"])
        self.assertEqual(out["summary"], "已暂停")

    def test_state_network_error_offers_resume_with_progress_kept(self):
        host = {"card_library": {"supported": True, "state": "failed", "error": "network", "resumable": True,
                                 "last": {"cards_complete": False, "failed_phase": "catalog", "local_cards": 500, "catalog_cards": 1538,
                                          "icons_present": 1538, "icons_total": 1538, "owned_known": True,
                                          "owned_ready": True, "owned_total": 300, "resumable": True}}}
        out = self.run_node(
            "let resumes=0; const view=m.cardLibraryView({host:data.host},{cardLibraryResume:()=>resumes++});"
            "find(view,'card-library-resume').listeners.click[0]();"
            "console.log(JSON.stringify({resumes,text:view.textContent}));", {"host": host})
        self.assertEqual(out["resumes"], 1)
        self.assertIn("网络中断 · 进度已保存", out["text"])
        self.assertIn("卡牌目录", out["text"])
        self.assertIn("卡图", out["text"])

    def test_interrupted_check_keeps_a_complete_library(self):
        last = {"cards_complete": True, "status": "stopped", "failed_phase": "catalog", "local_cards": 1546,
                "catalog_cards": 1546, "latest_release": "2026-12-20", "resumable": True}
        for state, error, head, button in (("failed", "network", "网络中断", "重试"), ("failed", "stalled", "下载停滞", "重试"),
                                           ("paused", None, "已暂停", "更新"), ("stopped", None, "已停止", "更新")):
            with self.subTest(state=state, error=error):
                out = self.card({"supported": True, "state": state, "error": error, "resumable": True, "last": last})
                self.assertIn(head, out["text"])
                self.assertIn("1546 张 · 截至 12-20", out["text"])
                self.assertNotIn("等待中", out["text"])
                self.assertEqual((out["bars"], out["update"]), ({}, button))
        icons = self.card({"supported": True, "state": "failed", "error": "network", "resumable": True,
                           "last": {**last, "failed_phase": "icons", "icons_total": 1546, "icons_present": 1540}})
        self.assertIn("1540/1546", icons["bars"]["icons"]["text"])
        self.assertNotIn("data", icons["bars"])
        self.assertTrue(icons["resume"])

    def test_state_update_checking_then_new_cards(self):
        last = {"cards_complete": True, "local_cards": 1538, "catalog_cards": 1538, "latest_release": "2026-12-08"}
        checking = self.card({"supported": True, "state": "running", "phase": "catalog", "last": last})
        self.assertIn("检查更新…", checking["text"])
        self.assertEqual(checking["kind"], "checking")
        self.assertEqual(checking["summary"], "检查更新…")
        new = self.card({"supported": True, "state": "running", "phase": "cards", "updated_cards": 3, "total_cards": 12,
                         "rest_done": 1541, "rest_total": 1550,
                         "icons_ready": True, "last": last})
        self.assertIn("3/12", new["bars"]["data"]["text"])
        self.assertNotIn("icons", new["bars"])       # an update counts only the new cards
        self.assertFalse(new["scan"])
        self.assertTrue(new["pause"])

    def test_slow_check_names_its_step_and_attempt(self):
        base = {"supported": True, "state": "running", "phase": "catalog",
                "last": {"cards_complete": True, "local_cards": 1538, "catalog_cards": 1538}}
        for fields, expected in (({"step": "connect"}, "连接数据源"),
                                 ({"step": "connect", "attempt": 2, "attempts": 3}, "连接数据源 · 第 2/3 次"),
                                 ({"step": "verify", "verify_done": 800, "verify_total": 1548}, "核对本地资料 800/1548"),
                                 ({"step": "connect", "retry_in": 2, "retry_kind": "network"}, "连接失败，2 秒后重试"),
                                 ({"step": "publish"}, "同步卡图"),
                                 ({"step": "directory", "catalog_done": 1, "catalog_total": 2}, "卡牌目录 1/2")):
            with self.subTest(expected=expected):
                self.assertIn(expected, self.card({**base, **fields})["text"])
        wiki = self.card({**base, "phase": "rest", "step": "prepare", "total_cards": 8})
        self.assertIn("整理卡牌资料", wiki["text"])

    def test_update_summary_names_the_step_and_never_falls_back(self):
        # 2026-12-24 live update of 2 cards: 「99% · 不到 1 分钟」 became 「0% · 不到 1 分钟」 at the next step
        host = {"supported": True, "state": "running", "total_cards": 2, "rest_done": 1546, "rest_total": 1548, "eta_s": 2,
                "last": {"cards_complete": True, "local_cards": 1546, "catalog_cards": 1546}}
        steps = [({"phase": "icons", "step": "icons", "updated_icons": 1546, "total_icons": 1548}, "卡图 1546/1548"),
                 ({"phase": "icons", "step": "build", "updated_icons": 1548, "total_icons": 1548}, "生成卡图列表"),
                 ({"phase": "rest", "step": "prepare", "icons_ready": True}, "整理卡牌资料"),
                 ({"phase": "rest", "step": "details", "icons_ready": True, "updated_cards": 1}, "卡牌资料 1/2"),
                 ({"phase": "rest", "step": "publish", "icons_ready": True, "updated_cards": 2}, "同步卡图")]
        for fields, expected in steps:
            with self.subTest(expected=expected):
                out = self.card({**host, **fields})
                self.assertEqual(out["summary"], expected)
                self.assertIn("更新中", out["text"])
                self.assertNotIn("%", out["text"] + out["summary"])
                self.assertNotIn("分钟", out["text"] + out["summary"])
        many = self.card({**host, "phase": "rest", "step": "details", "total_cards": 200, "updated_cards": 20, "eta_s": 207})
        self.assertIn("更新中 · 剩余约 3 分钟", many["text"])
        retry = self.card({**host, "phase": "rest", "step": "details", "retry_in": 5, "retry_kind": "network"})
        self.assertEqual(retry["summary"], "连接失败，5 秒后重试")

    def test_first_download_keeps_its_percent_and_drops_the_last_minute(self):
        host = {"supported": True, "state": "running", "phase": "rest", "icons_ready": True, "updated_icons": 1000, "total_icons": 1000,
                "rest_total": 1000}
        self.assertEqual(self.card({**host, "rest_done": 400, "eta_s": 690})["summary"], "50% · 剩余约 12 分钟")
        self.assertEqual(self.card({**host, "rest_done": 990, "eta_s": 12})["summary"], "99%")

    def test_known_todo_is_shown_before_any_update(self):
        last = {"cards_complete": True, "status": "unchanged", "local_cards": 1546, "catalog_cards": 1546, "latest_release": "2026-12-20"}
        host = {"supported": True, "state": "idle", "last": last, "todo": {"new": 2, "changed": 0, "details": 0, "icons": 1}}
        out = self.card(host)
        self.assertIn("待更新：2 张新卡、1 张缺图", out["text"])
        self.assertIn("1546 张 · 截至 12-20", out["text"])
        self.assertEqual((out["update"], out["summary"]), ("更新", "本地 1546 张 · 待更新：2 张新卡、1 张缺图"))
        done = self.card({**host, "state": "done", "todo": {"new": 0, "changed": 0, "details": 0, "icons": 0}})
        self.assertIn("已是最新", done["text"])
        self.assertNotIn("待更新", done["text"])

    def test_state_up_to_date_and_done(self):
        last = {"cards_complete": True, "status": "unchanged", "local_cards": 1538, "catalog_cards": 1538,
                "latest_release": "2026-12-08", "checked_at": "2026-12-15T00:00:00Z"}
        up = self.card({"supported": True, "state": "done", "last": last})
        self.assertIn("已是最新", up["text"])
        self.assertIn("1538 张 · 截至 12-08", up["text"])
        self.assertEqual(up["update"], "更新")
        self.assertEqual(up["bars"], {})
        done = self.card({"supported": True, "state": "idle", "last": last})
        self.assertIn("1538 张 · 截至 12-08", done["text"])
        self.assertNotIn("已是最新", done["text"])
        self.assertEqual(done["update"], "更新")
        added = self.card({"supported": True, "state": "done", "last": {**last, "status": "updated", "added_cards": 12, "changed_cards": 1}})
        self.assertIn("新增 12 张 · 更新 1 张", added["text"])

    def test_no_owned_details_step_anywhere(self):
        source = (ROOT / "ui/components/card-library.js").read_text(encoding="utf-8")
        self.assertNotIn("持有卡资料", source)
        self.assertNotIn("cl-step", source)

    def test_partial_card_download_never_claims_latest(self):
        out = self.card({"supported": True, "state": "partial", "last": {"cards_complete": False, "local_cards": 100,
                         "catalog_cards": 1471, "updated_cards": 100, "remaining_cards": 1371}})
        self.assertNotIn("最新", out["text"])
        self.assertTrue(out["resume"])

    def test_cards_the_source_could_not_serve_are_named_not_paused(self):
        last = {"cards_complete": False, "local_cards": 1470, "catalog_cards": 1471, "updated_cards": 3}
        out = self.card({"supported": True, "state": "partial", "last": {**last, "remaining_cards": 1, "skipped_cards": 1}})
        self.assertIn("1 张明细未取得", out["text"])
        self.assertIn("1470", out["text"])
        self.assertNotIn("进度已保存", out["text"])
        self.assertNotIn("最新", out["text"])
        more = self.card({"supported": True, "state": "partial", "last": {**last, "remaining_cards": 40, "skipped_cards": 1}})
        self.assertIn("进度已保存", more["text"])

    def test_missing_images_do_not_hide_successful_card_update(self):
        out = self.card({"state": "partial", "supported": True, "last": {"cards_complete": True, "status": "stopped",
                         "local_cards": 1471, "added_cards": 4, "changed_cards": 0, "icons_failed": 1}})
        self.assertIn("1 张图片未下载", out["text"])
        self.assertIn("1471", out["text"])

    def test_owned_details_make_produce_ready_before_the_rest(self):
        out = self.run_node(
            "const busy=m.cardDetailsStatus({card_library:{supported:true,state:'running',phase:'owned',owned_known:true,owned_done:50,owned_total:300}});"
            "const ready=m.cardDetailsStatus({card_library:{supported:true,state:'running',phase:'rest',owned_known:true,owned_ready:true,owned_done:300,owned_total:300}});"
            "console.log(JSON.stringify({busy,ready}));")
        self.assertEqual((out["busy"]["ready"], out["busy"]["updated"], out["busy"]["total"], out["busy"]["minutes"]), (False, 50, 300, 5))
        self.assertEqual(out["busy"]["phase"], "cards")
        self.assertTrue(out["ready"]["ready"])

    def test_recent_result_has_one_update_action(self):
        out = self.run_node(
            "let calls=0;const view=m.cardLibraryView({host:data},{cardLibraryUpdate:()=>calls++});"
            "find(view,'card-library-update').listeners.click[0]();"
            "console.log(JSON.stringify({calls,text:view.textContent}));",
            {"card_library": {"supported": True, "state": "done",
                              "last": {"status": "unchanged", "cards_complete": True,
                                       "local_cards": 1546, "catalog_check": "recent"}}})
        self.assertEqual(out["calls"], 1)
        self.assertNotIn("完整核对", out["text"])
        self.assertIn("未发现新卡", out["text"])
        self.assertNotIn("已是最新", out["text"])

    def test_protocol_uses_empty_params_and_refreshes_the_active_list(self):
        protocol = json.loads((ROOT / "ui/protocol.json").read_text(encoding="utf-8"))
        for command in ("cards.library.update", "cards.library.stop", "cards.library.pause", "cards.library.resume"):
            self.assertFalse(protocol["commands"][command]["params"]["additionalProperties"])
            self.assertEqual(protocol["commands"][command]["params"]["properties"], {})
        app = (ROOT / "ui/app.js").read_text(encoding="utf-8")
        self.assertIn('bridge.request("cards.library.update", {})', app)
        self.assertIn('bridge.request("cards.library.pause", {})', app)
        self.assertIn('bridge.request("cards.library.resume", {})', app)
        self.assertIn('loadGameAssets({ force: true })', app)
        self.assertIn('libraryAfter > libraryBefore', app)

    def test_updated_manifest_is_visible_without_restarting(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / "components").mkdir()
            (base / "game-assets").mkdir()
            (base / "package.json").write_text('{"type":"module"}', encoding="utf-8")
            for name in ("game-assets.js", "dom.js", "icons.js", "glyphs.js"):
                shutil.copy2(ROOT / "ui/components" / name, base / "components" / name)
            module = json.dumps((base / "components/game-assets.js").as_uri())
            target = json.dumps(str(base / "game-assets/manifest.js"))
            script = (
                f"const m=await import({module});const {{writeFileSync}}=await import('node:fs');"
                f"const write=(id)=>writeFileSync({target},'export default '+JSON.stringify({{cards:[{{id,rarity:'SSR',thumbnail_missing:true,src:null}}]}}));"
                "Date.now=()=>123;write('2040010010');const a=await m.loadGameAssets();"
                "write('2040010020');const b=await m.loadGameAssets();const c=await m.loadGameAssets({force:true});"
                "write('2040010030');const d=await m.loadGameAssets({force:true});"
                "console.log(JSON.stringify([a,b,c,d].map(x=>x.cards[0].id)));"
            )
            result = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT,
                                    capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), ["2040010010", "2040010010", "2040010020", "2040010030"])


if __name__ == "__main__":
    unittest.main()
