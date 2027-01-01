"""CardScan candidate evaluation is read-only until a guarded step / hold acknowledges it."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from agent.core import card_list_scan as cs
from agent.core import card_scan_actions as csa
from tests import card_scan_frames as F
from tests.maa_probe import maa_ready

ROOT = Path(__file__).resolve().parents[1]
WANTS = ({"want": "tap_tab", "tab": "support"}, {"want": "tap_tab", "tab": "produce"},
         {"want": "scroll", "direction": "down"}, {"want": "scroll", "direction": "up"},
         {"want": "hold"}, {"want": "exit"})


def _frame(tab="support"):
    rgb = np.random.default_rng(19).integers(0, 220, (720, 1280, 3), dtype=np.uint8)
    for roi in cs.TAB_TEXT_ROI.values():
        x, y, w, h = roi
        rgb[y:y+h, x:x+w] = 0
    x, y, w, h = cs.TAB_TEXT_ROI[tab]
    rgb[y:y+h, x:x+w] = (240, 90, 150)
    return np.ascontiguousarray(rgb[:, :, ::-1])


class CandidateStepTests(unittest.TestCase):
    def runtime(self, decision):
        runtime = csa.CardScanRuntime(save_frames=False, write_import=False)
        session = Mock(frames=0, final=None)

        def observe(frame):
            session.frames += 1
            return decision

        session.observe.side_effect = observe
        runtime.session = session
        return runtime

    def test_repeated_candidates_and_background_animation_observe_once(self):
        rt = self.runtime(cs.Decision("scroll", "scan", direction="down"))
        image = _frame()
        for _ in range(3):
            for want in WANTS:
                image[700, 1000, 0] += 1       # animated pixel outside the selected tab / list content
                self.assertEqual(rt.want(None, image, want), want == WANTS[2])
        self.assertEqual(rt.session.frames, 1)
        rt.session.observe.assert_called_once()

    def test_ack_allows_an_identical_frame_to_be_observed_again(self):
        rt = self.runtime(cs.Decision("hold", "list_loading"))
        image = _frame()
        self.assertTrue(rt.want(None, image, WANTS[4]))
        self.assertTrue(rt.want(None, image, WANTS[4]))
        self.assertEqual(rt.session.frames, 1)
        self.assertTrue(rt.advance(None, {}))
        self.assertTrue(rt.want(None, image, WANTS[4]))
        self.assertEqual(rt.session.frames, 2)

    def test_selected_tab_change_never_authorizes_cached_input(self):
        for decision, want in ((cs.Decision("scroll", "scan", direction="down"), WANTS[2]),
                               (cs.Decision("tap_tab", "next_tab", tab="produce"), WANTS[1]),
                               (cs.Decision("leave", "all_tabs_scanned"), WANTS[5])):
            with self.subTest(kind=decision.kind):
                rt = self.runtime(decision)
                self.assertTrue(rt.want(None, _frame("support"), want))
                self.assertFalse(rt.want(None, _frame("produce"), want))
                self.assertEqual(rt.session.frames, 1)

    def test_non_input_ack_registration_and_unstarted_runtime(self):
        rt = csa.CardScanRuntime(save_frames=False)
        self.assertFalse(rt.advance(None, {}))
        _, actions = csa.card_scan_registrations(rt)
        self.assertIsInstance(actions["SC.CardScan.Advance"], csa.CardScanAdvance)

    def test_missing_card_icons_stop_with_their_own_reason(self):
        # 2026-11-22 new install: no ui/game-assets/manifest.json -> "card_library_missing", not a bare abort
        from agent.core import card_inventory as ci
        rt = csa.CardScanRuntime(save_frames=False, write_import=False)
        reports = []
        rt.sink = type("Sink", (), {"add": lambda _self, kind, payload: reports.append(payload)})()
        context = type("Ctx", (), {"get_node_data": lambda _self, name: {}})()
        with patch.object(ci.CardIndex, "from_assets", side_effect=FileNotFoundError("manifest.json")):
            self.assertFalse(rt.begin(context, {"config_nodes": []}))
        self.assertFalse(rt.stop(None, {"reason": "abort"}))
        self.assertEqual([r["outcome"] for r in reports], ["stopped:card_library_missing"])

    def session_runtime(self):
        texts = {cs.TITLE_ROI: "アイドル一覧", cs.SORT_BOX: "デフォルト",
                 cs.DIRECTION_BOX: "降順", cs.FILTER_BOX: "絞り込み"}
        rt = csa.CardScanRuntime(save_frames=False, write_import=False)
        rt.session = cs.ScanSession(cs.ScanOptions(tabs=("support",)), lambda frame, name: [],
                                    lambda rgb, roi: texts[roi])
        return rt

    def test_no_real_scroll_does_not_record_a_shift_or_false_bottom(self):
        rt = self.session_runtime()
        image = _frame()
        with patch.object(cs, "read_scrollbar", return_value=cs.Scrollbar("ok", 191, 234)):
            for want in WANTS * 3:
                image[700, 1000, 0] += 1
                rt.want(None, image, want)
        self.assertEqual(rt.session.frames, 1)
        self.assertEqual(rt.session.tabs[0].scrolls, 1)
        self.assertEqual(rt.session.tabs[0].shifts, [])
        self.assertFalse(rt.session.tabs[0].complete)
        self.assertIsNone(rt.session.final)

    def test_scroll_loading_hold_ack_retains_pending_real_movement(self):
        rt = self.session_runtime()
        before = _frame()
        after = before.copy()
        after[170:372, 257:1231] = before[478:680, 257:1231]
        # The full 308 px displacement retains 202 px of real overlap.
        with patch.object(cs, "read_scrollbar", return_value=cs.Scrollbar("ok", 191, 234)):
            self.assertTrue(rt.want(None, before, WANTS[2]))
        rt.advance(None, {})
        with patch.object(cs, "read_scrollbar", return_value=cs.Scrollbar("loading")):
            for want in WANTS * 2:
                rt.want(None, after, want)          # first capture after the wheel: settle (not yet proven still)
            self.assertEqual(rt.cache[1].kind, "settle")
            rt.advance(None, {})
            for want in WANTS * 2:
                rt.want(None, after, want)          # still, but the track is loading
        self.assertEqual((rt.session.frames, rt.session.holds), (3, 1))
        self.assertEqual(rt.session.pending, ("scroll", "down"))
        rt.advance(None, {})
        with patch.object(cs, "read_scrollbar", return_value=cs.Scrollbar("ok", 280, 323)):
            self.assertTrue(rt.want(None, after, WANTS[2]))
        self.assertEqual(rt.session.frames, 4)
        self.assertEqual([s["dy"] for s in rt.session.tabs[0].shifts], [308])
        self.assertIsNone(rt.session.final)

    def test_detail_want_and_read_detail_wiring(self):
        class FakeMeta:
            meta = {"2040010020": {"title": "お揃いスナップ", "idol": "櫻木真乃", "rarity": "SSR"}}

        rt = csa.CardScanRuntime(save_frames=False, write_import=False, card_index=FakeMeta())
        ctx = Mock()
        ctx.get_node_data.return_value = {"attach": {}}
        rt.begin(ctx, {"config_nodes": []})
        fake_tile = {"slot": "r1c1", "box": [267, 170, 108, 108], "abs_slot": [0, 0], "card_id": None,
                     "status": "rejected", "candidate": "2040010020", "alternatives": [], "stars": {"status": "accepted", "count": 4}}
        rt.session.read_text = lambda _rgb, roi: (
            "サポートアイドル詳細" if tuple(roi) == (40, 8, 320, 52)
            else "【お揃いスナップ】櫻木真乃" if tuple(roi) == (36, 84, 600, 52)
            else "Lv.80/80" if tuple(roi) == (280, 490, 160, 60) else None
        )
        rt.session.pending_detail = {
            "tab": "support", "abs_slot": (0, 0), "slot_id": "b1c1", "action_id": "card-scan-tile-b1c1",
            "box": [267, 170, 108, 108], "strip": np.zeros((10, 10, 3), dtype=np.uint8),
            "candidates": ["2040010020"], "record": fake_tile,
        }
        rt.cache = ("support", cs.Decision("tap_tile", "detail_check", tab="support", slot_id="b1c1"))
        img = _frame("support")
        self.assertTrue(rt.want(ctx, img, {"want": "tap_tile"}))
        self.assertTrue(rt.want(ctx, img, {"want": "tap_tile", "slot": "b1c1"}))
        self.assertFalse(rt.want(ctx, img, {"want": "tap_tile", "slot": "b1c2"}))
        self.assertTrue(rt.want(ctx, img, {"want": "read_detail"}))
        self.assertFalse(rt.want(ctx, img, {"want": "detail_back"}))
        self.assertTrue(rt.read_detail(ctx, {}))
        self.assertFalse(rt.want(ctx, img, {"want": "read_detail"}))
        self.assertTrue(rt.want(ctx, img, {"want": "detail_back"}))
        self.assertEqual(rt.session.result()["cards"]["2040010020"]["level"], 80)


class PipelineStepContractTests(unittest.TestCase):
    def test_only_completed_list_steps_acknowledge_observations(self):
        nodes = json.loads((ROOT / "assets/resource/base/pipeline/card_scan.json").read_text(encoding="utf-8"))
        predecessors = {name for name, node in nodes.items() if "SC.CardScan.Advance" in node.get("next", [])}
        self.assertEqual(predecessors, {"SC.CardScan.List.Settled", "SC.CardScan.List.SupportSettled",
                                        "SC.CardScan.List.ProduceSettled", "SC.CardScan.List.Hold",
                                        "SC.CardScan.List.Settle", "SC.CardScan.Filter.Settled",
                                        "SC.CardScan.Filter.Hold"})
        ack = nodes["SC.CardScan.Advance"]
        self.assertEqual((ack["recognition"], ack["action"], ack["custom_action"]),
                         ("DirectHit", "Custom", "SC.CardScan.Advance"))
        self.assertEqual(ack["on_error"], ["SC.CardScan.Abort"])
        for name in predecessors:
            self.assertEqual(nodes[name]["on_error"], ["SC.CardScan.Abort"])
        for name in ("SC.CardScan.List.ScrollDown", "SC.CardScan.List.ScrollDownFast", "SC.CardScan.List.ScrollUp"):
            self.assertEqual(nodes[name]["max_hit"], 2 * 120)
        self.assertEqual(nodes["SC.CardScan.Config"]["attach"]["max_scrolls_per_tab"], 120)


@unittest.skipUnless(F.present() and maa_ready(), "需要 MaaFramework 与原生列表回放帧")
class PipelineStepReplayTests(unittest.TestCase):
    def test_maa_candidate_chain_hold_then_one_scroll(self):
        from maa.tasker import Tasker
        from tools import run_tasks as launcher
        from tests.test_card_list_scan import EXISTING, PROPOSED, _test_table
        from tests.maa_probe import NodeProbe

        virtual = F.VirtualList(F.S_TOP, F.S_ROWS)
        loaded, after = virtual.render(0), virtual.render(308)
        loading = loaded.copy()
        loading.paste((255, 255, 255), (1239, 160, 1244, 702))
        images = [np.ascontiguousarray(np.asarray(im)[:, :, ::-1]) for im in (loading, loaded, after)]
        scenario = launcher.ReplayScenario(images, ["click"] * 3, allow_input=True, table=_test_table(),
                                           actions={"idol-list-scroll-down", "idol-list-scroll-up",
                                                    "idol-list-tab-support", "idol-list-tab-produce"})
        rt = CandidateStepTests().session_runtime()
        rt.session.options = cs.ScanOptions(tabs=("support",), max_scrolls_per_tab=1)
        completed = []
        original_advance = rt.advance

        def advance(context, p):
            completed.append(rt.cache[1].kind)
            if len(completed) == 1:      # simulated asynchronous thumbnail/track loading after the completed Hold
                scenario.index = 1
                scenario.captures_here = 0
            return original_advance(context, p)

        rt.advance = advance
        resource = NodeProbe.resource()
        recos, actions = csa.card_scan_registrations(rt)
        for name, obj in recos.items():
            self.assertTrue(resource.register_custom_recognition(name, obj))
        for name, obj in actions.items():
            self.assertTrue(resource.register_custom_action(name, obj))
        controller = launcher.create_replay_controller(scenario)
        self.assertTrue(controller.set_screenshot_use_raw_size(True))
        self.assertTrue(controller.post_connection().wait().succeeded)
        tasker = Tasker()
        self.assertTrue(tasker.bind(resource, controller))
        # Page recognition has its own native replay tests; isolate the shipped candidate/action/JumpBack wiring.
        override = {
            "SC.Test.Start": {"recognition": "DirectHit", "next": ["SC.CardScan.Main"]},
            "SC.Test.End": {"recognition": "Custom", "custom_recognition": "SC.CardScan.Want",
                            "custom_recognition_param": {"is": "finished"}},
            "SC.CardScan.Main": {"next": ["SC.Test.End"] + ["[JumpBack]SC.CardScan.List." + name
                                   for name in ("Settle", "TapSupport", "TapProduce", "ScrollDown", "ScrollUp", "Hold")]},
            "SC.CardScan.List.Guard": {"recognition": "DirectHit"},
            "SC.CardScan.Color.ScanTab": {"recognition": "DirectHit"},
            "SC.CardScan.List.Settled": {"recognition": "DirectHit"},
            "SC.CardScan.List.Hold": {"post_delay": 0},
            "SC.CardScan.List.Settle": {"post_delay": 0},
        }
        for name in ("TapSupport", "TapProduce", "ScrollDown", "ScrollUp"):
            override["SC.CardScan.List." + name] = {"enabled": True, "post_delay": 0}
        job = tasker.post_task("SC.Test.Start", override).wait()
        self.assertTrue(job.succeeded)
        self.assertEqual(scenario.actions, ["idol-list-scroll-down"])
        self.assertEqual(scenario.refused, [])
        self.assertEqual(completed, ["hold", "scroll", "settle"])   # the wheel's first capture proves nothing yet
        self.assertEqual((rt.session.frames, rt.session.tabs[0].scrolls), (4, 1))
        self.assertEqual([s["dy"] for s in rt.session.tabs[0].shifts], [308])
        self.assertEqual(rt.session.final.reason, "scroll_budget_exhausted")


class StopRecordTests(unittest.TestCase):
    def test_abort_after_partial_records_reason_and_swallowed_errors(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            rt = csa.CardScanRuntime(run_dir=tmp, save_frames=False, write_import=False)
            session = Mock(frames=3, final=None, records=[{"x": 1}])
            session.result.return_value = {"complete": False, "outcome": None, "cards": {}, "tabs": []}
            rt.session = session
            rt.note_error("want", RuntimeError("boom"))
            rt.stop(None, {"reason": "abort"})
            self.assertEqual(rt.outcome, "stopped:abort")      # not the silent "partial:None"
            self.assertEqual(rt.result["stop_reason"], "abort")
            self.assertIn("RuntimeError: boom", rt.result["errors"][0])
            report = rt.sink.drain()[-1]
            self.assertEqual(report["errors"], rt.result["errors"])


class PartialResumeAndMergeTests(unittest.TestCase):
    def test_latest_partial_matches_scope_and_supersedes_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p1 = root / "card-scan-20261208T010000Z-partial.json"
            p1.write_text(json.dumps({
                "complete": False, "scan_id": "s1",
                "scope": {"tabs": ["support"], "categories": ["limited"], "stop_below_ssr": True},
                "tab_checkpoints": {"support": {"complete": False, "max_row": 2}},
                "cards": {"2040010010": {}},
            }), encoding="utf-8")
            # Different scope is ignored when asking for produce
            self.assertIsNone(csa.latest_partial(root, {"tabs": ["produce"], "categories": [], "stop_below_ssr": False}))
            found = csa.latest_partial(root, {"tabs": ["support"], "categories": ["limited"], "stop_below_ssr": True})
            self.assertIsNotNone(found)
            self.assertEqual(found["scan_id"], "s1")
            # ... but not a True End read (its own one-minute scan), which is never resumed either
            te = {"tabs": ["produce"], "categories": ["te_open"], "stop_below_ssr": False}
            (root / "card-scan-20261208T011000Z.json").write_text(json.dumps({"complete": True, "scope": te}), encoding="utf-8")
            (root / "card-scan-20261208T012000Z-partial.json").write_text(json.dumps({
                "complete": False, "scan_id": "s2", "scope": te, "tab_checkpoints": {"produce": {}}, "cards": {"1040010010": {}}}), encoding="utf-8")
            self.assertEqual(csa.latest_partial(root)["scan_id"], "s1")
            self.assertIsNone(csa.latest_partial(root, te))
            # Any newer complete scan (even with another scope) supersedes older partials
            c1 = root / "card-scan-20261208T020000Z.json"
            c1.write_text(json.dumps({
                "complete": True,
                "scope": {"tabs": ["produce"], "categories": ["twilight"], "stop_below_ssr": False},
            }), encoding="utf-8")
            self.assertIsNone(csa.latest_partial(root, {"tabs": ["support"], "categories": ["limited"], "stop_below_ssr": True}))

    def test_partial_merge_preserves_other_tabs_and_flush_on_task_end(self):
        old_owned = {
            "version": 1, "cards": {"1040010010": {"level": None, "limit_break": 4}},
            "details": {"1040010010": {"limit_break": 4, "stars": 4}},
        }
        new_owned = {
            "version": 1, "cards": {"2040010010": {"level": 80, "limit_break": 4}},
            "details": {"2040010010": {"level": 80, "limit_break": 4}},
        }
        merged_owned = csa._merge_owned_payload(old_owned, new_owned)
        self.assertIn("1040010010", merged_owned["cards"])
        self.assertIn("2040010010", merged_owned["cards"])
        merged_inv = csa._merge_inventory_payload(
            {"cards": [{"id": "1040010010", "confidence": 0.99}]},
            {"cards": [{"id": "2040010010", "confidence": 0.99}]},
        )
        self.assertEqual([c["id"] for c in merged_inv["cards"]], ["1040010010", "2040010010"])

        with tempfile.TemporaryDirectory() as tmp:
            rt = csa.CardScanRuntime(run_dir=tmp, save_frames=False, write_import=False)
            session = Mock(frames=2, final=None, records=[{"tab": "support", "abs_slot": [0, 0]}],
                           tabs=[Mock(scrolls=1, resumed=False)])
            session.result.return_value = {"complete": False, "outcome": None, "cards": {"c1": {}}, "tabs": []}
            rt.session = session
            rt.flush_on_task_end(control_reason="stop_flag")
            self.assertEqual(rt.outcome, "stopped:stop_flag")
            self.assertTrue(list(Path(tmp).glob("card-scan-*-partial.json")))

    def _finish(self, tmp, categories, result):
        """finish() with both UI modules redirected to ``tmp``; returns what it wrote as the card inventory."""
        from unittest.mock import patch
        from tools import card_inventory_scan, owned_levels_scan

        out = {"inv": Path(tmp) / "inventory-scan.js", "own": Path(tmp) / "owned-levels.js"}
        def writer(key):
            return lambda data, out_file=None: out[key].write_text(f"export default {json.dumps(data)};\n", encoding="utf-8")
        rt = csa.CardScanRuntime(run_dir=tmp, save_frames=False, write_import=True)
        rt.options = csa.cs.ScanOptions(tabs=("produce",), categories=categories)
        session = Mock(frames=2, final=None, records=[], tabs=[Mock(scrolls=1, resumed=False, complete=True)])
        session.result.return_value = {"outcome": "all_tabs_scanned", "candidates": {}, "conflicts": [], "details": {}, "rejected_tiles": 0, **result}
        rt.session, rt.run_name = session, "card-scan-20270102T000000Z"
        with patch.object(card_inventory_scan, "OUT_FILE", out["inv"]), patch.object(owned_levels_scan, "OUT_FILE", out["own"]), \
                patch.object(card_inventory_scan, "write_module", writer("inv")), patch.object(owned_levels_scan, "write_module", writer("own")):
            rt.finish(None, {})
            self.dropped = csa.drop_true_end("1040030050"), csa.drop_true_end("1040030050")
        return csa._read_js_export(out["inv"])

    def test_true_end_list_is_written_kept_by_other_scans_and_loses_an_achieved_card(self):
        card = {"confidence": 0.99, "frames": 2}
        tab = {"tab": "produce", "complete": True, "expected_count": 2, "accepted": 2}
        with tempfile.TemporaryDirectory() as tmp:
            data = self._finish(tmp, ("te_open",), {"complete": True, "tabs": [tab], "cards": {"1040030050": card, "1040030140": card}})
            self.assertEqual(self.dropped, (True, False))                      # a run reached 1040030050's True End
            self.assertEqual((data["true_end"]["open"], data["true_end"]["count"]), (["1040030140"], 1))
            stamp = data["true_end"]["generated_at"]
            # an ordinary scan and an unfinished True End read keep the last answer
            data = self._finish(tmp, ("limited",), {"complete": True, "tabs": [tab], "cards": {"1040040020": card}})
            self.assertEqual((data["true_end"]["open"], data["true_end"]["generated_at"]), (["1040030140"], stamp))
            data = self._finish(tmp, ("te_open",), {"complete": False, "tabs": [tab], "cards": {"1040040020": card}})
            self.assertEqual(data["true_end"]["open"], ["1040030140"])
            # none left: an empty list is an answer
            data = self._finish(tmp, ("te_open",), {"complete": True, "tabs": [{**tab, "expected_count": 0}], "cards": {}})
            self.assertEqual((data["true_end"]["open"], data["true_end"]["count"]), ([], 0))
            self.assertGreaterEqual(len(data["cards"]), 3)

    def test_periodic_checkpoint_written_every_5_scrolls_and_cleaned_on_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = csa.CardScanRuntime(run_dir=tmp, save_frames=False, write_import=False)
            tab = Mock(scrolls=5, resumed=False, complete=False)
            session = Mock(frames=6, final=None, records=[{"tab": "support", "abs_slot": [0, 0]}], tabs=[tab])
            session.result.return_value = {"complete": False, "outcome": None, "cards": {"c1": {}}, "tabs": []}
            rt.session = session
            rt.run_name = "card-scan-20261208T120000Z"
            self.assertTrue(rt.advance(None, {}))
            partial_file = Path(tmp) / "card-scan-20261208T120000Z-partial.json"
            self.assertTrue(partial_file.is_file())
            session.result.return_value = {"complete": True, "outcome": "all_tabs_scanned", "cards": {"c1": {}},
                                           "candidates": {"c2": {}}, "rejected_tiles": 1, "tabs": []}
            rt.finish(None, {})
            self.assertFalse(partial_file.exists())
            self.assertTrue((Path(tmp) / "card-scan-20261208T120000Z.json").is_file())
            report = rt.sink.drain()[-1]
            self.assertEqual(report["cards"], 1)
            self.assertEqual(report["unconfirmed"], 2)

    def test_want_filter_popup_sets_dynamic_tick_box(self):
        rt = csa.CardScanRuntime(save_frames=False, write_import=False)
        rt.readers = Mock()
        rt.readers.popup_ocr.return_value = []
        rt.readers.text.return_value = "10"
        step = Mock(kind="tick", box=(190, 210, 44, 44), direction=None)
        rt.session = Mock()
        rt.session.observe_popup.return_value = step
        rec = csa.CardScanWant(rt)
        bgr = np.zeros((720, 1280, 3), dtype=np.uint8)
        argv = Mock(custom_recognition_param=json.dumps({"want": "filter_popup", "kind": "tick"}),
                    image=bgr, roi=(0, 0, 100, 100))
        res = rec.analyze(Mock(), argv)
        self.assertIsNotNone(res)
        self.assertEqual(tuple(res.box), (190, 210, 44, 44))

    def test_supervised_only_plan_forwards_all_card_scan_options(self):
        from tools import run_tasks

        plan = run_tasks.supervised_only_plan({
            "name": "CardScan",
            "option": {
                "tabs": ["produce"], "categories": ["limited", "twilight"],
                "stop_below_ssr": True, "fast_scroll": False,
                "scan_id": "scan1", "resume_record": "latest",
            },
        })
        attach = plan.pipeline_override["SC.CardScan.Config"]["attach"]
        self.assertEqual(attach["tabs"], ["produce"])
        self.assertEqual(attach["categories"], ["twilight", "limited"])
        self.assertIs(attach["stop_below_ssr"], True)
        self.assertIs(attach["fast_scroll"], False)
        self.assertEqual(attach["scan_id"], "scan1")
        self.assertEqual(attach["resume_record"], "latest")

    def test_context_readers_text_sorts_wrapped_lines_row_by_row(self):
        import numpy as np

        ocr = lambda _bgr, _roi: [
            {"text": "Lv順", "box": (960, 130, 50, 20), "score": 0.9},
            {"text": "思い出アピール", "box": (980, 108, 120, 20), "score": 0.9},
        ]
        readers = csa.ContextReaders(None, None)
        readers._ocr = ocr
        img = np.zeros((720, 1280, 3), dtype=np.uint8)
        self.assertEqual(readers.text(img, (960, 104, 180, 52)), "思い出アピールLv順")


if __name__ == "__main__":
    unittest.main()
