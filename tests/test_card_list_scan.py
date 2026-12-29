"""Self-scrolling アイドル一覧 scan (agent/core/card_list_scan.py, card_scan_actions.py, pipeline/card_scan.json).

Offline only. Native frames: third demo recording -02/-03 (idol list P/S, filter ON, 並び替え dialog, loading),
the 2026-10-07 Lv順 frame, idol portal and home. Closed-loop runs use ``tests/card_scan_frames.VirtualList`` (native
tile rows stacked into one list, see that module) because the recording's frames never overlap.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from agent.core import card_list_scan as cs
from tests import card_scan_frames as F
from tests.maa_probe import MODEL, NodeProbe, maa_ready

ROOT = Path(__file__).resolve().parents[1]
PIPELINE = ROOT / "assets/resource/base/pipeline/card_scan.json"
PROPOSED = {   # native geometry in the catalog (enabled 2026-10-08 for the supervised CardScan entry only)
    "idol-portal-list": ([830, 456, 170, 44], 0, ["SC.CardScan.Portal.OpenList", "SC.KnowhowScan.Portal.OpenList"]),
    "idol-list-tab-produce": ([30, 184, 140, 44], 0, ["SC.CardScan.List.TapProduce"]),
    "idol-list-tab-support": ([26, 296, 72, 36], 0, ["SC.CardScan.List.TapSupport"]),
    "idol-list-scroll-down": ([270, 430, 130, 40], -60, ["SC.CardScan.List.ScrollDown"]),
    "idol-list-scroll-down-fast": ([270, 430, 130, 40], -110, ["SC.CardScan.List.ScrollDownFast"]),
    "idol-list-scroll-up": ([420, 430, 130, 40], 60, ["SC.CardScan.List.ScrollUp"]),
    "card-scan-filter-open": ([826, 110, 86, 26], 0, ["SC.CardScan.Filter.Open"]),
    "card-scan-filter-scroll-down": ([1060, 300, 30, 40], -240, ["SC.CardScan.Filter.ScrollDown"]),
    "card-scan-filter-scroll-up": ([1060, 300, 30, 40], 120, ["SC.CardScan.Filter.ScrollUp"]),
    "card-scan-filter-tick": ([175, 108, 790, 460], 0, ["SC.CardScan.Filter.Tick"]),
    "card-scan-filter-apply": ([770, 604, 96, 40], 0, ["SC.CardScan.Filter.Apply"]),
    "card-scan-filter-reset": ([586, 606, 110, 36], 0, ["SC.CardScan.Filter.Reset"]),
    "card-scan-filter-cancel": ([404, 606, 115, 36], 0, ["SC.CardScan.Filter.Cancel"]),
}
REFUSABLE = {"SC.CardScan.List.ScrollDown", "SC.CardScan.List.ScrollDownFast", "SC.CardScan.List.ScrollUp",
             "SC.CardScan.List.TapSupport", "SC.CardScan.List.TapProduce",
             "SC.CardScan.Filter.Open", "SC.CardScan.Filter.ScrollDown", "SC.CardScan.Filter.ScrollUp",
             "SC.CardScan.Filter.Tick", "SC.CardScan.Filter.Apply", "SC.CardScan.Filter.Reset",
             "SC.CardScan.Filter.Cancel",
             *(f"SC.CardScan.List.TapTile.B{b}C{c}" for b in range(1, 10) for c in range(1, 8))}
EXISTING = {"home-idol": ["SC.CardScan.Home.OpenIdol"],
            "nav-back": ["SC.CardScan.List.Back", "SC.CardScan.Portal.Back", "SC.CardScan.Detail.Back"]}


def ocr_reader():
    from tools.replay_ocr import MaaOcrRecognizer

    recognizer = MaaOcrRecognizer(MODEL)

    def read_text(rgb, roi):
        bgr = np.ascontiguousarray(rgb[:, :, ::-1])
        result = recognizer.recognize({"name": "SC.Test.Text", "roi": list(roi), "expected": "^.*$", "threshold": 0.0}, bgr)
        assert recognizer.input_attempts == 0
        return "".join(i["text"] for i in sorted(result["results"], key=lambda i: i["box"][0])) or None
    return read_text


def run(device, options, read_tiles, read_text, limit=80):
    session = cs.ScanSession(options, read_tiles, read_text)
    decisions = []
    for _ in range(limit):
        decision = session.observe(device.frame())
        decisions.append(decision)
        if decision.kind in ("stop", "leave"):
            break
        device.apply(decision)
    return session, decisions


class PureRuleTests(unittest.TestCase):
    def test_order_parse(self):
        self.assertEqual(cs.parse_order("加入順", "▲昇順", "絞り込み"), (cs.ListOrder("加入順", "asc"), []))
        self.assertEqual(cs.parse_order("lv順", "▼降順", "絞り込み")[0], cs.ListOrder("Lv順", "desc"))
        self.assertEqual(cs.parse_order("デフォルト", "▼降順", "絞り込みON")[1], ["filter_active:絞り込みON"])
        self.assertEqual(cs.parse_order("謎順", "▼降順", "絞り込み")[1], ["sort_unknown:謎順"])
        self.assertEqual(cs.parse_order(None, None, None)[1],
                         ["filter_unreadable", "sort_unreadable", "direction_unreadable"])

    def test_options(self):
        self.assertEqual(cs.ScanOptions.from_params({}), cs.ScanOptions())
        self.assertEqual(cs.ScanOptions.from_params({"tabs": ["produce"], "required_order": ["Lv順", "desc"]}).tabs,
                         ("produce",))
        for bad in ({"tabs": []}, {"tabs": ["fes"]}, {"tabs": ["support", "support"]}, {"max_scrolls_per_tab": 121},
                    {"max_frames": -1}, {"required_order": ["謎", "desc"]}, {"x": 1}):
            with self.subTest(bad), self.assertRaises(ValueError):
                cs.ScanOptions.from_params(bad)

    def test_shift_on_synthetic_strip(self):
        rng = np.random.default_rng(1)
        tall = rng.integers(0, 255, (1200, 312)).astype(np.float32)
        prev, cur = tall[0:510], tall[200:710]
        self.assertEqual(cs.content_shift(prev, cur, "down")[0], 200)
        self.assertEqual(cs.content_shift(cur, prev, "up")[0], -200)
        self.assertEqual(cs.content_shift(prev, prev, "down")[0], 0)
        self.assertIsNone(cs.content_shift(prev, tall[400:910], "down")[0])     # 110 px overlap < one row
        self.assertIsNone(cs.content_shift(prev, cur, "up")[0])                 # wrong direction never matches


@unittest.skipUnless(F.present(), "需要第三次录制的一覧原生帧与首页/アイドル页帧")
class CandidateTests(unittest.TestCase):
    """待确认: slots never read cleanly are offered with low confidence, never auto-applied."""

    @staticmethod
    def rec(slot, status, cid=None, candidate=None, match="rejected", score=0.8, tab="support", reasons=("tile:verify_failed",)):
        return {"tab": tab, "abs_slot": list(slot), "status": status, "card_id": cid, "candidate": candidate, "match": match,
                "match_signals": {"score": score}, "frame": "f", "slot": "r1c1", "reasons": list(reasons)}

    def test_unread_slots_become_low_confidence_candidates(self):
        records = [
            self.rec((0, 1), "accepted", "2040010010", match="accepted"),
            self.rec((0, 1), "rejected", None, "2040099999"),                       # same slot read cleanly elsewhere
            self.rec((0, 2), "rejected", "2040020010", match="accepted", reasons=("level:low_score",)),
            self.rec((0, 2), "rejected", None, "2040030010", score=0.95),           # matched art wins over a guess
            self.rec((0, 3), "rejected", None, "2040040010", score=0.7),
            self.rec((0, 4), "rejected", None, "2040010010"),                       # already owned elsewhere: wrong guess
            self.rec((0, 5), "rejected", None, "2040050010"),
            self.rec((0, 6), "rejected", None, "2040050010"),                       # two slots, one card: no offer
            self.rec((0, 7), "rejected", None, "1040010010"),                       # P id on the S tab
            self.rec((1, 1), "rejected", None, "1040020010", tab="produce"),
        ]
        merged = {"cards": {"2040010010": {}}, "conflicts": {"2040060010": [[1, 0], [2, 0]]}}
        out, unread = cs.unresolved_candidates(records, merged)
        # 2026-12-05: frames that disagree on a value no longer drop the card (merge keeps it with the value unknown)
        self.assertEqual({k: v["confidence"] for k, v in out.items()},
                         {"2040020010": cs.CANDIDATE_MATCHED, "2040040010": cs.CANDIDATE_GUESS,
                          "1040020010": cs.CANDIDATE_GUESS})
        self.assertEqual(unread, 4)
        payload = cs.import_payloads({"cards": {"2040010010": {"confidence": 0.9, "frames": 2}}, "complete": True, "tabs": [],
                                      "conflicts": {}, "rejected_tiles": unread, "details": {}, "candidates": out}, "t")
        rows = {c["id"]: c for c in payload["inventory"]["cards"]}
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(r.get("unconfirmed") and r["confidence"] < 0.7 for k, r in rows.items() if k != "2040010010"))


@unittest.skipUnless(F.present(), "需要一覧原生帧与首页/アイドル页帧")
class NativeReaderTests(unittest.TestCase):
    def test_loading_after_a_wheel_keeps_the_measured_position(self):
        virtual = F.VirtualList(F.S_TOP, F.S_ROWS)
        before, after = virtual.render(0), virtual.render(2 * F.PITCH)
        loading = after.copy()
        loading.paste((255, 255, 255), (1239, 160, 1244, 702))
        texts = {cs.TITLE_ROI: "アイドル一覧", cs.SORT_BOX: "デフォルト",
                 cs.DIRECTION_BOX: "降順", cs.FILTER_BOX: "絞り込み"}
        session = cs.ScanSession(cs.ScanOptions(tabs=("support",)), lambda frame, name: [],
                                 lambda rgb, roi: texts[roi])
        self.assertEqual(session.observe(before).kind, "scroll")
        self.assertEqual(session.observe(loading).kind, "settle")      # 2026-10-24: first capture after a wheel
        self.assertEqual(session.observe(loading).kind, "hold")        # still, but the list is loading
        self.assertEqual(session.observe(after).kind, "scroll")
        tab, = session.result()["tabs"]
        self.assertEqual((tab["content_px"], tab["scrolls"], tab["frames"]), (308, 2, 2))
        self.assertEqual([shift["dy"] for shift in tab["shifts"]], [308])

    def test_list_still_and_host_pace(self):
        """2026-10-24: after a wheel the list is read once it no longer moves; at most 28 wheels per 61 s."""
        virtual = F.VirtualList(F.S_TOP, F.S_ROWS)
        strip = lambda px: cs.content_strip(np.asarray(virtual.render(px)))  # noqa: E731
        self.assertTrue(cs.list_still(strip(150), strip(150)))
        self.assertTrue(cs.list_still(strip(150), strip(151)))             # sub-pixel settling counts as still
        self.assertFalse(cs.list_still(strip(150), strip(170)))            # still coasting
        session = cs.ScanSession(cs.ScanOptions(tabs=("support",)), lambda frame, name: [], lambda rgb, roi: None)
        now = [100.0]
        session.clock = lambda: now[0]
        session.wheels.extend([50.0] * cs.PACE[0])
        blank = np.zeros((720, 1280, 3), dtype=np.uint8)
        decision = session._settling(blank)
        self.assertEqual((decision.kind, decision.reason), ("settle", "host_pace"))
        now[0] = 111.5
        self.assertIsNone(session._settling(blank))
        self.assertEqual(session.settle["pace_holds"], 1)

    def test_tabs_and_scrollbar(self):
        cases = {F.S_TOP: ("support", "ok", True, False), F.P_MID: ("produce", "ok", False, False),
                 F.P_END: ("produce", "ok", False, True), F.LV_DESC: ("support", "ok", False, False),
                 F.S_LOADING: ("support", "loading", False, False), F.P_ASC: ("produce", "ok", True, False)}
        for frame, (tab, status, top, bottom) in cases.items():
            with self.subTest(frame=frame):
                image = F.load(frame)
                bar = cs.read_scrollbar(image)
                self.assertEqual((cs.selected_tab(image), bar.status, bar.at_top, bar.at_bottom), (tab, status, top, bottom))
        self.assertIsNone(cs.selected_tab(F.load(F.SORT_DIALOG)))     # modal dialog dims every tab
        self.assertIsNone(cs.selected_tab(F.load(F.PORTAL)))
        self.assertEqual(cs.read_scrollbar(F.load(F.HOME)).status, "absent")

    def test_recorded_frames_never_overlap_but_rendered_steps_do(self):
        a, b = cs.content_strip(F.load(F.S_TOP)), cs.content_strip(F.load(F.S_ROWS[1][0]))
        self.assertIsNone(cs.content_shift(a, b, "down")[0])
        virtual = F.VirtualList(F.S_TOP, F.S_ROWS)
        s0, s1 = (cs.content_strip(np.asarray(virtual.render(v))) for v in (0, 2 * F.PITCH))
        self.assertEqual(cs.content_shift(s0, s1, "down"), (2 * F.PITCH, 0.0))


@unittest.skipUnless(F.present() and maa_ready(), "需要 MaaFramework、OCR 模型与一覧原生帧")
class StopReplayTests(unittest.TestCase):
    """Stops and holds on native frames; tile reading is not needed here (no tiles are read before the stop)."""

    @classmethod
    def setUpClass(cls):
        cls.read_text = staticmethod(ocr_reader())

    def scan(self, device, **options):
        return run(device, cs.ScanOptions(**options), lambda frame, name: [], self.read_text)

    def test_filter_on_stops_without_input(self):
        device = F.ScriptedList([F.S_FILTER_ON])
        session, decisions = self.scan(device, tabs=("support",))
        self.assertEqual((decisions[-1].kind, decisions[-1].reason, device.inputs), ("stop", "list_filter_active", []))

    def test_required_order_mismatch_stops_and_never_resorts(self):
        device = F.ScriptedList([F.P_ASC])
        session, decisions = self.scan(device, tabs=("produce",), required_order=("Lv順", "desc"))
        self.assertEqual((decisions[-1].reason, device.inputs), ("list_order_mismatch", []))
        self.assertEqual(session.tabs[0].order, cs.ListOrder("加入順", "asc"))

    def test_recorded_scroll_without_overlap_ends_the_tab_incomplete(self):
        # 2026-11-28 fallback: the lost position is searched (up wheels, then once from the top); a list that never
        # matches ends this tab incomplete instead of stopping the whole scan
        device = F.ScriptedList([F.S_TOP, F.S_ROWS[1][0]])
        session, decisions = self.scan(device, tabs=("support",))
        self.assertEqual(decisions[-1].reason, "all_tabs_scanned")
        tab = session.result()["tabs"][0]
        self.assertIn(tab["end_reason"], ("overlap_lost", "content_stuck"))     # a frozen recording never moves
        self.assertFalse(tab["complete"])
        self.assertTrue(tab["reseeked"])
        self.assertFalse(session.result()["complete"])

    def test_a_wheel_that_did_not_take_is_sent_again(self):
        normal = F.FakeList({"support": F.VirtualList(F.S_TOP, F.S_ROWS)}, "support")
        base, _ = self.scan(normal, tabs=("support",))
        device = F.FakeList({"support": F.VirtualList(F.S_TOP, F.S_ROWS)}, "support", script={1: 0})
        session, decisions = self.scan(device, tabs=("support",))
        tab = session.result()["tabs"][0]
        self.assertEqual((decisions[-1].reason, tab["end_reason"], tab["complete"]), ("all_tabs_scanned", "scrollbar_at_end", True))
        self.assertEqual(len(device.inputs), len(normal.inputs) + 1)
        self.assertEqual(tab["content_px"], base.result()["tabs"][0]["content_px"])

    def test_a_list_that_never_moves_again_is_not_complete(self):
        virtual = F.VirtualList(F.S_TOP, F.S_ROWS)
        device = F.FakeList({"support": virtual}, "support", script={i: 0 for i in range(1, 9)})
        session, decisions = self.scan(device, tabs=("support",))
        tab = session.result()["tabs"][0]
        self.assertEqual((tab["end_reason"], tab["complete"]), ("content_stuck", False))
        self.assertEqual(device.inputs, [("scroll", "down")] * (2 + cs.STILL_RETRIES))

    def test_a_short_wheel_notch_still_reads_the_whole_list(self):
        device = F.FakeList({"support": F.VirtualList(F.S_TOP, F.S_ROWS)}, "support", step=100)
        session, decisions = self.scan(device, tabs=("support",))
        tab = session.result()["tabs"][0]
        self.assertEqual((decisions[-1].reason, tab["end_reason"], tab["complete"]), ("all_tabs_scanned", "scrollbar_at_end", True))

    def test_a_step_too_far_is_relocated_from_a_remembered_position(self):
        normal = F.FakeList({"support": F.VirtualList(F.S_TOP, F.S_ROWS)}, "support")
        base, _ = self.scan(normal, tabs=("support",))
        device = F.FakeList({"support": F.VirtualList(F.S_TOP, F.S_ROWS)}, "support", script={1: 400})
        session, decisions = self.scan(device, tabs=("support",))
        tab = session.result()["tabs"][0]
        self.assertEqual((decisions[-1].reason, tab["end_reason"], tab["complete"]), ("all_tabs_scanned", "scrollbar_at_end", True))
        self.assertIn(("scroll", "up"), device.inputs)
        self.assertEqual(tab["recoveries"], 1)
        self.assertTrue(any("relocated" in e for e in session.log))
        self.assertEqual(tab["content_px"], base.result()["tabs"][0]["content_px"])

    def test_order_change_mid_scan_stops(self):
        virtual = F.VirtualList(F.S_TOP, F.S_ROWS)
        device = F.ScriptedList([F.S_TOP, F.LV_DESC])
        device.frames[0] = virtual.render(0)
        session, decisions = self.scan(device, tabs=("support",))
        self.assertEqual(decisions[-1].reason, "list_order_changed")

    def test_loading_and_dialog_hold_then_stop_within_budget(self):
        for frame in (F.S_LOADING, F.SORT_DIALOG):
            with self.subTest(frame=frame):
                device = F.ScriptedList([frame])
                session, decisions = self.scan(device, tabs=("support",), max_holds=2)
                self.assertEqual([d.kind for d in decisions], ["hold", "hold", "stop"])
                self.assertEqual((decisions[-1].reason, device.inputs), ("hold_budget_exhausted", []))

    def test_last_grid_read_does_not_authorize_a_tab_click(self):
        lists = {"support": F.VirtualList(F.S_TOP, F.S_ROWS), "produce": F.VirtualList(F.P_MID, F.P_ROWS)}
        device = F.FakeList(lists, "support")
        _, decisions = self.scan(device, tabs=("support", "produce"))
        at = next(i for i, d in enumerate(decisions) if d.reason == "recheck_next_tab")
        self.assertEqual(decisions[at].kind, "settle")
        self.assertEqual((decisions[at + 1].kind, decisions[at + 1].tab), ("tap_tab", "produce"))

    def test_tab_tap_that_does_not_switch_stops(self):
        lists = {"support": F.VirtualList(F.S_TOP, F.S_ROWS), "produce": F.VirtualList(F.P_MID, F.P_ROWS)}
        device = F.FakeList(lists, "produce", tap_works=False)
        session, decisions = self.scan(device, tabs=("support",))
        self.assertEqual(device.inputs, [("tap_tab", "support")])
        self.assertEqual(decisions[-1].reason, "tab_switch_failed")

    def test_calibration_step_band(self):
        """One down notch may move up to 356 px (viewport - one row); farther loses the overlap (2026-11-28: the recovery
        wheels up, which a one-wheel budget refuses). A shorter notch counts: its overlap is measured."""
        cases = {100: ("scroll_budget_exhausted", None), 400: ("scroll_budget_exhausted", "score="),
                 200: ("scroll_budget_exhausted", None)}           # 100: a short step counts (another wheel notch)
        for step, (reason, note) in cases.items():
            with self.subTest(step=step):
                device = F.FakeList({"support": F.VirtualList(F.S_TOP, F.S_ROWS)}, "support", step=step)
                session, decisions = self.scan(device, tabs=("support",), max_scrolls_per_tab=1)
                self.assertEqual(device.inputs, [("scroll", "down")])
                self.assertEqual((decisions[-1].kind, decisions[-1].reason), ("stop", reason))
                if note:
                    lost = [e["overlap_lost"] for e in session.log if "overlap_lost" in e]
                    self.assertTrue(lost and lost[0].startswith(note), lost)
                shift, = session.result()["tabs"][0]["shifts"]
                self.assertEqual(set(shift), {"frame", "direction", "phase", "dy", "overlap_px", "score",
                                              "thumb_top", "thumb_bottom", "at_top", "at_bottom"})
                self.assertEqual((shift["frame"], shift["direction"], shift["phase"]), (3, "down", "scan"))  # + settle
                self.assertEqual(shift["dy"], None if step == 400 else step)
                self.assertEqual(shift["overlap_px"], None if step == 400 else 510 - step)
                self.assertFalse(shift["at_bottom"])
                self.assertFalse(session.result()["complete"])

    def test_short_last_step_at_the_list_end_is_accepted(self):
        virtual = F.VirtualList(F.S_TOP, F.S_ROWS)
        step = next(s for s in range(cs.STEP_MAX_PX, cs.STEP_MIN_PX, -1)
                    if cs.SHIFT_STILL_MAX < virtual.max_scroll % s < cs.STEP_MIN_PX)
        device = F.FakeList({"support": virtual}, "support", step=step)
        session, decisions = self.scan(device, tabs=("support",))
        self.assertLess(shifts_last := virtual.max_scroll % step, cs.STEP_MIN_PX)
        shifts = session.result()["tabs"][0]["shifts"]
        self.assertEqual(decisions[-1].reason, "all_tabs_scanned")
        self.assertEqual(shifts[-1]["dy"], shifts_last)
        self.assertTrue(shifts[-1]["at_bottom"])
        self.assertTrue(all(cs.STEP_MIN_PX <= s["dy"] <= cs.STEP_MAX_PX for s in shifts[:-1]))
        self.assertTrue(session.result()["complete"])

    def test_scroll_budget(self):
        device = F.FakeList({"support": F.VirtualList(F.S_TOP, F.S_ROWS)}, "support")
        session, decisions = self.scan(device, tabs=("support",), max_scrolls_per_tab=2)
        self.assertEqual(device.inputs, [("scroll", "down")] * 2)
        self.assertEqual(decisions[-1].reason, "scroll_budget_exhausted")
        self.assertFalse(session.result()["complete"])


@unittest.skipUnless(F.present() and maa_ready(), "需要 MaaFramework、OCR 模型、卡面参考与一覧原生帧")
class ClosedLoopScanTests(unittest.TestCase):
    """Both tabs, starting mid-list on the wrong tab, with real tile/Lv/star reading (Maa OCR)."""

    @classmethod
    def setUpClass(cls):
        from agent.core import card_inventory as ci
        from agent.core import owned_levels as ol

        index, ocr = ci.CardIndex.from_assets(), ol.maa_ocr(MODEL)
        cls.lists = {"support": F.VirtualList(F.S_TOP, F.S_ROWS), "produce": F.VirtualList(F.P_MID, F.P_ROWS)}
        cls.device = F.FakeList(cls.lists, "produce", start_scroll=500)
        cls.session, cls.decisions = run(cls.device, cs.ScanOptions(),
                                         lambda frame, name: ol.read_frame(frame, index, ocr, frame_name=name),
                                         ocr_reader())
        cls.result = cls.session.result()

    def test_input_sequence_and_completion(self):
        self.assertEqual(self.device.inputs, [("tap_tab", "support")] + [("scroll", "down")] * 5
                         + [("tap_tab", "produce")] + [("scroll", "down")] * 4)
        self.assertEqual(self.decisions[-1].reason, "all_tabs_scanned")
        tabs = {t["tab"]: t for t in self.result["tabs"]}
        self.assertTrue(self.result["complete"])
        self.assertEqual((tabs["support"]["end_reason"], tabs["produce"]["end_reason"]),
                         ("scrollbar_at_end", "scrollbar_at_end"))
        self.assertEqual(tabs["support"]["slots"], 7 * self.lists["support"].rows)
        self.assertEqual(tabs["produce"]["slots"], 7 * self.lists["produce"].rows)
        self.assertTrue(all(s["score"] == 0.0 for t in tabs.values() for s in t["shifts"]))
        self.assertEqual({t["order"]["key"] for t in tabs.values()}, {"デフォルト"})

    def test_a_refused_wheel_is_reobserved_not_lost(self):
        """Live 2026-11-27: the host refused the 72nd wheel (frame changed after the audit, nothing sent). Unmoved: the
        same step again; sent after all (moved one step): counted as that step. Both complete with every card."""
        from agent.core import card_inventory as ci
        from agent.core import owned_levels as ol

        index, ocr = ci.CardIndex.from_assets(), ol.maa_ocr(MODEL)
        read_tiles = lambda frame, name: ol.read_frame(frame, index, ocr, frame_name=name)   # noqa: E731
        for moved_anyway in (False, True):
            lists = {"support": F.VirtualList(F.S_TOP, F.S_ROWS)}
            device = F.FakeList(lists, "support")
            session, refused = cs.ScanSession(cs.ScanOptions(tabs=("support",)), read_tiles, ocr_reader()), False
            for _ in range(60):
                decision = session.observe(device.frame())
                if decision.kind in ("stop", "leave"):
                    break
                if decision.kind == "scroll" and not refused and len(device.inputs) == 2:
                    refused = True
                    if moved_anyway:
                        device.apply(decision)
                    self.assertTrue(session.input_refused())
                    continue
                device.apply(decision)
            result = session.result()
            self.assertTrue(refused)
            self.assertEqual(decision.reason, "all_tabs_scanned", moved_anyway)
            self.assertTrue(result["complete"], moved_anyway)
            self.assertEqual(result["tabs"][0]["slots"], 7 * lists["support"].rows, moved_anyway)

    def test_input_refusals_are_bounded(self):
        session = cs.ScanSession(cs.ScanOptions(tabs=("support",)), lambda frame, name: [], lambda rgb, roi: None)
        self.assertTrue(all(session.input_refused() for _ in range(cs.MAX_INPUT_REFUSALS)))
        self.assertFalse(session.input_refused())
        self.assertEqual((session.final.kind, session.final.reason), ("stop", "input_refused"))

    def test_cards_are_deduplicated_and_shaped_for_the_reviewed_import(self):
        cards, details = self.result["cards"], self.result["details"]
        self.assertGreaterEqual(len(cards), 100)
        self.assertEqual(self.result["conflicts"], {})
        self.assertLessEqual(set(details), set(cards))          # a card with no value read has no details entry
        accepted = [r for r in self.session.records if r["status"] in ("accepted", "partial")]
        self.assertGreater(len(accepted), len(cards))          # overlapping rows were read more than once
        for cid, entry in details.items():
            if cid.startswith("1"):
                self.assertNotIn("level", entry, cid)
            elif "level" not in entry:                          # owned, Lv unknown (2026-12-05: never dropped)
                self.assertIn("level", cards[cid]["unknown"], cid)
        payloads = cs.import_payloads(self.result, "2026-10-07T00:00:00+00:00")
        self.assertEqual(payloads["owned_levels"]["details"], details)
        self.assertTrue(payloads["inventory"]["complete"])
        clean = [c for c in payloads["inventory"]["cards"] if not c.get("unconfirmed")]
        self.assertEqual(len(clean), len(cards))
        for c in payloads["inventory"]["cards"]:
            if c.get("unconfirmed"):                       # 待确认: below the UI's auto-apply confidence
                self.assertLess(c["confidence"], 0.7)


def _test_table():
    from agent.core.pipeline_actions import parse_table

    data = json.loads((ROOT / "assets/input/pipeline_actions.json").read_text(encoding="utf-8"))
    for action in data["actions"]:
        if action["id"] in PROPOSED:
            action["enabled"] = True  # local screenshot simulation only
    return parse_table(json.dumps(data, ensure_ascii=False).encode("utf-8"))


@unittest.skipUnless(F.present() and maa_ready(), "需要 MaaFramework、私有模板包、OCR 模型与原生帧")
class PipelineReplayTests(unittest.TestCase):
    """Shipped card_scan.json run by Maa on native/native-derived frames; catalog enabled only in a test copy."""

    @classmethod
    def setUpClass(cls):
        cls.probe = NodeProbe()

    def test_guards_on_native_frames(self):
        hits = {
            "SC.CardScan.List.Guard": ((F.S_TOP, F.P_MID, F.P_END, F.LV_DESC, F.S_FILTER_ON, F.P_ASC),
                                       (F.PORTAL, F.HOME, F.SORT_DIALOG)),
            "SC.CardScan.Anchor.Portal.ListEntry": ((F.PORTAL, F.PORTAL_FROM_LIST), (F.HOME, F.S_TOP)),
            "SC.Nav.IdolPortal.Guard": ((F.PORTAL, F.PORTAL_FROM_LIST), (F.S_TOP, F.HOME)),
            "SC.CardScan.HomeClean": ((F.HOME,), ()),
        }
        for node, (positive, negative) in hits.items():
            for frame in positive:
                with self.subTest(node=node, frame=frame):
                    self.assertTrue(self.probe.hits(frame, node))
            for frame in negative:
                with self.subTest(node=node, frame=frame, expect=False):
                    self.assertFalse(self.probe.hits(frame, node))

    def test_post_action_guards_distinguish_target_tab_and_wrong_pages(self):
        cases = {
            "SC.CardScan.Portal.Settled": (F.PORTAL, F.S_TOP),
            "SC.CardScan.List.Settled": (F.S_TOP, F.PORTAL),
            "SC.CardScan.List.SupportSettled": (F.S_TOP, F.P_MID),
            "SC.CardScan.List.ProduceSettled": (F.P_MID, F.S_TOP),
            "SC.CardScan.Home.Settled": (F.HOME, F.PORTAL),
        }
        for node, (good, bad) in cases.items():
            with self.subTest(node=node):
                self.assertTrue(self.probe.hits(good, node))
                self.assertFalse(self.probe.hits(bad, node))

    def test_full_chain_with_proposed_actions(self):
        self._full_chain(refuse_wheel=None)

    def test_full_chain_survives_a_refused_wheel(self):
        """Live 2026-11-27: one wheel refused by the host (not sent). The Pipeline's on_error re-observes and the scan
        takes the same step again, then completes with the same inputs plus nothing skipped."""
        self._full_chain(refuse_wheel=2)

    def _full_chain(self, refuse_wheel):
        from maa.tasker import Tasker
        from PIL import Image

        from agent.core import card_scan_actions as csa
        from tools import run_tasks as launcher

        with tempfile.TemporaryDirectory() as tmp:
            runtime = csa.CardScanRuntime(sink=_Sink(), run_dir=Path(tmp), write_import=False)
            recognitions, actions = csa.card_scan_registrations(runtime)
            resource = NodeProbe.fresh_resource()   # bundles, OCR and SC.Common.PageHeader (0.1.14 page anchors)
            for name, obj in recognitions.items():
                self.assertTrue(resource.register_custom_recognition(name, obj))
            for name, obj in actions.items():
                self.assertTrue(resource.register_custom_action(name, obj))
            virtual = F.VirtualList(F.S_TOP, F.S_ROWS)
            steps = [F.HOME, F.PORTAL]
            images = [F.load(F.HOME), F.load(F.PORTAL)]
            scroll = 0
            while True:
                images.append(np.asarray(virtual.render(scroll)))
                if scroll >= virtual.max_scroll:
                    break
                scroll = min(scroll + 2 * F.PITCH, virtual.max_scroll)
            images += [F.load(F.PORTAL_FROM_LIST), F.load(F.HOME)]
            images = [np.ascontiguousarray(i[:, :, ::-1]) for i in images]        # BGR like read_png
            del steps
            scenario = launcher.ReplayScenario(images, ["click"] * len(images), allow_input=True, table=_test_table(),
                                               actions=set(PROPOSED) | set(EXISTING))
            if refuse_wheel is not None:
                real, wheels = scenario._input, []

                def refusing(x, y, drag=None):
                    hits = [h.id for h in scenario.table.actions if h.contains((int(x), int(y)))]
                    if "idol-list-scroll-down" in hits:
                        wheels.append(1)
                        if len(wheels) == refuse_wheel:
                            if scenario.frame_binding is not None:
                                scenario.frame_permits.take()     # the host consumed the permit, sent nothing
                            scenario.refused.append((int(x), int(y)))
                            return False
                    return real(x, y, drag)
                scenario._input = refusing
            from agent.core.pipeline_frame_guard import install
            frame_binding = install(resource, scenario)
            controller = launcher.create_replay_controller(scenario)
            self.assertTrue(controller.set_screenshot_use_raw_size(True) and controller.post_connection().wait().succeeded)
            tasker = Tasker()
            self.assertTrue(tasker.bind(resource, controller))
            frame_binding.attach(tasker)
            override = _enabled_override({"tabs": ["support"], "detail_check": False})
            job = tasker.post_task("SC.CardScan.Entry", override).wait()
            del frame_binding
            self.assertTrue(job.succeeded, runtime.outcome)
            scroll_steps = len(images) - 5
            self.assertEqual(scenario.actions, ["home-idol", "idol-portal-list"] + ["idol-list-scroll-down"] * scroll_steps
                             + ["nav-back", "nav-back"])
            self.assertEqual(len(scenario.refused), 0 if refuse_wheel is None else 1)
            self.assertEqual(runtime.outcome, "scanned")
            session = runtime.session
            self.assertEqual(session.input_refusals, 0 if refuse_wheel is None else 1)
            if refuse_wheel is None:
                # 1st & 2nd wheels settle in 2 frames to calibrate steady_dy; subsequent matching scrolls settle in 1 frame.
                self.assertEqual(session.frames, scroll_steps + 1 + min(2, scroll_steps))
                self.assertEqual(session.settle["still"], scroll_steps)
            self.assertEqual(session.holds, 0)
            self.assertTrue(runtime.result["complete"])
            self.assertEqual(len(list(Path(tmp).glob("card-scan-*.json"))), 1)
            del Image


class _Sink:
    def __init__(self):
        self.items = []

    def add(self, kind, payload):
        self.items.append((kind, payload))


def _enabled_override(config):
    nodes = json.loads(PIPELINE.read_text(encoding="utf-8"))
    override = {}
    for name, node in nodes.items():
        patch = {"enabled": True} if "enabled" in node else {}
        if patch:
            override[name] = patch
    for name in ("SC.CardScan.List.ScrollDown", "SC.CardScan.List.ScrollUp"):
        override[name]["post_delay"] = 300   # replay frames never animate; the shipped 5 s pacing is for the host
    override["SC.CardScan.Config"] = {"attach": config}
    return override


class PipelineContractTests(unittest.TestCase):
    def setUp(self):
        self.nodes = json.loads(PIPELINE.read_text(encoding="utf-8"))

    def test_click_nodes_stay_disabled_and_the_flow_is_runnable(self):
        # 2026-10-08: the non-input flow is enabled; every Click node stays disabled in the JSON and only the supervised
        # CardScan entry of tools/run_tasks.py enables them (by action id). Scroll steps wait 1 s; the session proves the
        # list still and paces to the host's 30/min (2026-10-24; 5 s was for the old 12/min).
        for name, node in self.nodes.items():
            self.assertTrue(name.startswith("SC.CardScan."), name)
            self.assertNotIn(node.get("action", "DoNothing"), ("LongPress", "Swipe", "MultiSwipe", "Scroll",
                                                               "InputText", "ClickKey"), name)
            if node.get("action") == "Click":
                self.assertIs(node.get("enabled"), False, name)
            else:
                self.assertNotIn("enabled", node, name)
        for name in ("SC.CardScan.List.ScrollDown", "SC.CardScan.List.ScrollDownFast", "SC.CardScan.List.ScrollUp"):
            self.assertEqual(self.nodes[name]["post_delay"], 450)
        settle = self.nodes["SC.CardScan.List.Settle"]
        self.assertEqual((settle["all_of"], settle["next"], settle["post_delay"]),
                         (["SC.CardScan.List.Guard", "SC.CardScan.Want.Settle"], ["SC.CardScan.Advance"], 200))
        detail_settled = self.nodes["SC.CardScan.Detail.Settled"]
        self.assertEqual((detail_settled["recognition"], detail_settled["all_of"], detail_settled["next"]),
                         ("And", ["SC.CardScan.Detail.Guard"], ["SC.CardScan.Detail.Read"]))
        self.assertEqual(self.nodes["SC.CardScan.List.TapTile.B1C1"]["all_of"],
                         ["SC.CardScan.Want.TapTile.B1C1", "SC.CardScan.List.Guard"])

    def test_clicks_bind_native_rects_with_guards_and_error_paths(self):
        from agent.core.pipeline_actions import default_table

        table = default_table()
        bound = table.node_actions(include_disabled=True)
        clicks = {name: node for name, node in self.nodes.items() if node.get("action") == "Click"}
        # An action may also bind SC.KnowhowScan.* nodes (shared idol-portal-list); this test covers the CardScan nodes only.
        wanted = {n: a for a, (_, _, nodes) in PROPOSED.items() for n in nodes if n.startswith("SC.CardScan.")}
        wanted.update({n: a for a, nodes in EXISTING.items() for n in nodes})
        wanted.update({f"SC.CardScan.List.TapTile.B{b}C{c}": f"card-scan-tile-b{b}c{c}"
                       for b in range(1, 10) for c in range(1, 8)})
        self.assertEqual({n: bound[n] for n in clicks}, wanted)
        for name, node in clicks.items():
            if name == "SC.CardScan.Filter.Tick":
                self.assertIs(node["target"], True)
            else:
                self.assertEqual(node["target"], list(table.get(bound[name]).rect), name)
            # 2026-11-27: a refused list input is re-observed (bounded) instead of ending the scan
            self.assertEqual(node["on_error"], ["SC.CardScan.List.InputRefused"] if name in REFUSABLE
                             else ["SC.CardScan.Abort"], name)
            self.assertEqual(len(node["next"]), 1)
            successor = self.nodes[node["next"][0]]
            self.assertIn(successor["recognition"], ("And", "Or"))
            self.assertEqual(successor["on_error"], ["SC.CardScan.Abort"])
            self.assertEqual(node["recognition"], "And", name)
            self.assertTrue(any(g.endswith("Guard") or g.startswith("SC.Common.Anchor") for g in node["all_of"]), name)
            self.assertTrue(any(g.startswith("SC.CardScan.Want.") or g.startswith("SC.CardScan.State.")
                                for g in node["all_of"]), name)
        main = self.nodes["SC.CardScan.Main"]
        self.assertEqual(main["on_error"], ["SC.CardScan.Abort"])

    def test_not_in_tasks_or_policy(self):
        for path in ("assets/interface.json", "project_policy.json"):
            self.assertNotIn("SC.CardScan", (ROOT / path).read_text(encoding="utf-8"), path)
        for path in (ROOT / "assets/tasks").glob("*.json"):
            self.assertNotIn("SC.CardScan", path.read_text(encoding="utf-8"), path.name)

    def test_native_rects_match_the_catalog_and_are_free_of_other_rects(self):
        table = json.loads((ROOT / "assets/input/pipeline_actions.json").read_text(encoding="utf-8"))
        by_id = {a["id"]: a for a in table["actions"]}
        for action_id, (rect, wheel, nodes) in PROPOSED.items():
            self.assertEqual((by_id[action_id]["rect"], by_id[action_id].get("wheel", 0), by_id[action_id]["nodes"]),
                             (rect, wheel, nodes))
            self.assertIs(by_id[action_id]["enabled"], True)
            self.assertIs(by_id[action_id]["consuming"], False)
            x, y, w, h = rect
            for action in table["actions"]:
                if action["id"] == action_id:
                    continue
                ax, ay, aw, ah = action["rect"]
                overlap = x < ax + aw and ax < x + w and y < ay + ah and ay < y + h
                with self.subTest(action_id=action_id, other=action["id"]):
                    # Version 2 tables allow overlap only between disjoint exact node bindings (e.g. home-present on the
                    # home screen vs the list's プロデュース tab); the controller resolves by node, never by point alone.
                    self.assertFalse(overlap and not (table["version"] == 2 and set(nodes).isdisjoint(action["nodes"])))

    def test_default_launcher_cannot_enable_the_scan_or_plan_it(self):
        from agent.core.webview_controller import FAMILIES
        from tools import run_tasks

        for mode in (run_tasks.OFFLINE_SIMULATED, run_tasks.LIVE_INPUT):
            for families in (["card-scan", "nav", "training-bronze"], sorted(FAMILIES)):
                overrides = run_tasks.mode_override(mode, families=families)
                self.assertEqual([n for n in overrides if n.startswith("SC.CardScan.")], [])
        interface = run_tasks.load_interface()
        self.assertNotIn("CardScan", interface.tasks)
        for config in ({"tasks": ["CardScan"]}, {"preset": None, "tasks": ["CardScan"]}):
            with self.subTest(config=config), self.assertRaisesRegex(ValueError, "未知任务"):
                run_tasks.plan_tasks(interface, config)

    def test_save_frames_defaults_off_and_opt_in_saves_pngs(self):
        import types
        from agent.core import card_scan_actions as csa

        class DummyCtx:
            def __init__(self, attach):
                self._attach = attach

            def get_node_data(self, _name):
                return {"attach": self._attach}

            def run_recognition_direct(self, *_args):
                return None

        with tempfile.TemporaryDirectory() as tmp:
            rt = csa.CardScanRuntime(sink=_Sink(), run_dir=Path(tmp), card_index=object(), write_import=False)
            self.assertTrue(rt.begin(DummyCtx({}), {"config_nodes": ["SC.CardScan.Config"]}))
            self.assertIsNone(rt.frame_dir)
            rt.session.observe = lambda _frame: cs.Decision("hold", "test")
            rt.decision(DummyCtx({}), np.zeros((720, 1280, 3), dtype=np.uint8))
            self.assertEqual(list(Path(tmp).rglob("frame-*.png")), [])

            rt2 = csa.CardScanRuntime(sink=_Sink(), run_dir=Path(tmp), card_index=object(), write_import=False)
            self.assertTrue(rt2.begin(DummyCtx({"save_frames": True}), {"config_nodes": ["SC.CardScan.Config"]}))
            self.assertIsNotNone(rt2.frame_dir)
            rt2.session.observe = lambda _frame: (setattr(rt2.session, "frames", 1), cs.Decision("hold", "test"))[1]
            rt2.decision(DummyCtx({"save_frames": True}), np.zeros((720, 1280, 3), dtype=np.uint8))
            self.assertEqual(len(list(rt2.frame_dir.glob("frame-*.png"))), 1)


class DetailCheckScanTests(unittest.TestCase):
    def _list_frame(self, tab="support"):
        from PIL import Image
        arr = np.full((720, 1280, 3), 240, dtype=np.uint8)
        rng = np.random.default_rng(7)
        arr[170:680, 267:1203] = rng.integers(80, 230, (510, 936, 3), dtype=np.uint8)
        arr[169:697, 1239:1244] = 80
        arr[191:471, 1239:1244] = 250              # at_top=True thumb <= 300px tall
        y = 270 if tab == "support" else 184
        arr[y:y + 62, 28:178] = (245, 90, 150)
        return Image.fromarray(arr)

    def _tile(self, slot="r1c1", box=(267, 170, 108, 108), status="rejected", card_id=None,
              candidate="2040010020", alternatives=None, star_count=3):
        return {
            "slot": slot, "box": list(box), "card_id": card_id, "status": status,
            "match": "accepted" if status != "rejected" else "rejected", "match_reason": "ambiguous_other_idol",
            "verify": 0.9, "candidate": candidate,
            "alternatives": alternatives or [{"id": "2040020020", "score": 0.91}],
            "match_signals": {"score": 0.92}, "stars": {"status": "accepted", "count": star_count},
            "level": None, "reasons": ["tile:ambiguous_other_idol"],
        }

    def test_detail_check_resolves_uncertain_support_and_produce_cards(self):
        from agent.core import card_detail as cd

        meta = {
            "2040010020": {"title": "お揃いスナップ", "idol": "櫻木真乃", "rarity": "SSR"},
            "2040020020": {"title": "お揃いスナップ", "idol": "風野灯織", "rarity": "SSR"},
            "1040010020": {"title": "お揃いスナップ", "idol": "櫻木真乃", "rarity": "SSR"},
        }
        detail_texts = {}
        def read_text(_rgb, roi):
            r = tuple(roi)
            if r == cd.TITLE_ROI:
                return detail_texts["title"]
            if r == cd.NAME_ROI:
                return detail_texts["name"]
            if r == cd.LEVEL_ROI:
                return detail_texts["level"]
            if r == cs.TITLE_ROI:
                return "アイドル一覧"
            if r == cs.SORT_BOX:
                return "デフォルト"
            if r == cs.DIRECTION_BOX:
                return "▼降順"
            if r == cs.FILTER_BOX:
                return "絞り込み"
            return None

        tiles = [
            self._tile("r1c1", (267, 170, 108, 108), status="rejected", candidate="2040010020"),
            self._tile("r1c2", (405, 170, 108, 108), status="rejected", candidate="2040020020",
                       alternatives=[{"id": "2040010020", "score": 0.89}]),
        ]
        opts = cs.ScanOptions.from_params({"tabs": ["support"], "detail_check": True, "max_detail_checks": 5})
        session = cs.ScanSession(opts, lambda _f, _n: tiles, read_text)
        list_img = self._list_frame("support")
        d1 = session.observe(list_img)
        self.assertEqual((d1.kind, d1.slot_id), ("tap_tile", "b1c1"))
        detail_texts.update(title="サポートアイドル詳細", name="【お揃いスナップ】櫻木真乃", level="Lv.80/80")
        res1 = session.observe_detail(np.zeros((720, 1280, 3), dtype=np.uint8), meta)
        self.assertEqual((res1["status"], res1["card_id"], res1["level"], res1["limit_break"]),
                         ("confirmed", "2040010020", 80, 4))
        d2 = session.observe(list_img)
        self.assertEqual((d2.kind, d2.slot_id), ("tap_tile", "b1c2"))
        detail_texts.update(title="サポートアイドル詳細", name="【お揃いスナップ】八宮めぐる", level="Lv.80/80")
        res2 = session.observe_detail(np.zeros((720, 1280, 3), dtype=np.uint8), meta)
        self.assertEqual(res2["status"], "uncertain")
        d3 = session.observe(list_img)
        self.assertEqual((d3.kind, d3.direction), ("scroll", "down"))
        out = session.result()
        self.assertEqual(out["detail_checks"], 2)
        self.assertIn("2040010020", out["cards"])
        self.assertNotIn("2040020020", out["cards"])
        self.assertIn("2040020020", out["candidates"])

        # Produce detail check preserves star-derived limit_break and clears level.
        ptiles = [self._tile("r1c1", (267, 170, 108, 108), status="rejected", candidate="1040010020",
                             alternatives=[{"id": "1040020020", "score": 0.9}], star_count=3)]
        psession = cs.ScanSession(cs.ScanOptions.from_params({"tabs": ["produce"], "detail_check": True}),
                                  lambda _f, _n: ptiles, read_text)
        dp = psession.observe(self._list_frame("produce"))
        self.assertEqual((dp.kind, dp.slot_id), ("tap_tile", "b1c1"))
        detail_texts.update(title="プロデュースアイドル詳細", name="【お揃いスナップ】櫻木真乃", level="")
        pres = psession.observe_detail(np.zeros((720, 1280, 3), dtype=np.uint8), meta)
        self.assertEqual((pres["status"], pres["card_id"], pres["level"], pres["limit_break"]),
                         ("confirmed", "1040010020", None, None))
        psession.observe(self._list_frame("produce"))
        pout = psession.result()
        self.assertEqual(pout["cards"]["1040010020"]["limit_break"], 3)
        self.assertIsNone(pout["cards"]["1040010020"]["level"])

    def test_detail_check_recovers_wrong_tier_sr_and_excludes_disproven_guesses(self):
        from PIL import Image
        from agent.core import card_detail as cd

        meta = {
            "2030040120": {"title": "月中谷咲華", "idol": "月岡恋鐘", "rarity": "SR"},
            "2040040020": {"title": "これ、なんの話～？", "idol": "月岡恋鐘", "rarity": "SSR"},
        }
        detail_texts = {}

        def read_text(_rgb, roi):
            r = tuple(roi)
            if r == cd.TITLE_ROI:
                return detail_texts["title"]
            if r == cd.NAME_ROI:
                return detail_texts["name"]
            if r == cd.LEVEL_ROI:
                return detail_texts["level"]
            if r == cs.TITLE_ROI:
                return "アイドル一覧"
            if r == cs.SORT_BOX:
                return "デフォルト"
            if r == cs.DIRECTION_BOX:
                return "▼降順"
            if r == cs.FILTER_BOX:
                return "絞り込み"
            return None

        def low_tile(candidate="2040040020", star_count=0, level=1):
            t = self._tile("r1c1", (267, 170, 108, 108), status="rejected", candidate=candidate,
                           alternatives=[{"id": "2040040020", "score": 0.7, "fine": 0.57, "edge": 0.19}],
                           star_count=star_count)
            t["match_reason"] = "low_score"
            t["reasons"] = ["tile:low_score"]
            t["level"] = level
            t["frame_tier"] = "rainbow"
            return t

        # Case 1: Frame tier excluded SR 2030040120, but detail page confirms it (same idol + matching Lv/凸).
        opts = cs.ScanOptions.from_params({"tabs": ["support"], "detail_check": True, "max_detail_checks": 5})
        list_img = self._list_frame("support")
        session = cs.ScanSession(opts, lambda _f, _n: [low_tile()], read_text)
        d1 = session.observe(list_img)
        self.assertEqual((d1.kind, d1.slot_id), ("tap_tile", "b1c1"))
        detail_texts.update(title="サポートアイドル詳細", name="【月中谷 咲華】月岡恋鐘", level="Lv.1/50")
        res1 = session.observe_detail(np.zeros((720, 1280, 3), dtype=np.uint8), meta)
        self.assertEqual((res1["status"], res1["reason"], res1["card_id"]),
                         ("uncertain", "not_the_tapped_tile", "2030040120"))
        # Before returning to a still list frame, the deferred record is not committed yet.
        self.assertNotIn("2030040120", session.result()["cards"])
        d2 = session.observe(list_img)
        self.assertEqual((d2.kind, d2.direction), ("scroll", "down"))
        out = session.result()
        self.assertIn("2030040120", out["cards"])
        self.assertEqual((out["cards"]["2030040120"]["level"], out["cards"]["2030040120"]["limit_break"]), (1, 0))
        self.assertEqual(out["records"][-1]["rarity"], "SR")
        self.assertEqual(out["records"][-1]["match_reason"], "detail_verified_recovered")
        self.assertNotIn("2040040020", out["cards"])
        self.assertNotIn("2040040020", out["candidates"])

        # Case 2: If detail returns to a shifted list frame (list_still == False), deferred recovery is NOT committed.
        session_shift = cs.ScanSession(opts, lambda _f, _n: [low_tile()], read_text)
        session_shift.observe(list_img)
        session_shift.observe_detail(np.zeros((720, 1280, 3), dtype=np.uint8), meta)
        shifted_arr = np.array(list_img)
        shifted_arr[170:680, 267:1203] = 120
        d_shift = session_shift.observe(Image.fromarray(shifted_arr))
        self.assertEqual((d_shift.kind, d_shift.direction), ("scroll", "down"))
        self.assertEqual(session_shift.tabs[0].recoveries, 1)
        self.assertNotIn("2030040120", session_shift.result()["cards"])

        # Case 3: Detail Lv conflicts with tile Lv -> cannot confirm, but disproven SSR guess is excluded from 待确认.
        session_conflict = cs.ScanSession(opts, lambda _f, _n: [low_tile(level=70, star_count=4)], read_text)
        session_conflict.observe(list_img)
        detail_texts.update(title="サポートアイドル詳細", name="【月中谷 咲華】月岡恋鐘", level="Lv.1/50")
        session_conflict.observe_detail(np.zeros((720, 1280, 3), dtype=np.uint8), meta)
        session_conflict.observe(list_img)
        out_conflict = session_conflict.result()
        self.assertNotIn("2030040120", out_conflict["cards"])
        self.assertNotIn("2040040020", out_conflict["candidates"])
        self.assertEqual(out_conflict["rejected_tiles"], 1)


class NewFeaturesUnitTests(unittest.TestCase):
    def _synth_frame(self, tab="support", rows_offset=0, seed=10, loading_bar=False, at_top=True, at_bottom=False,
                     populated_row0=True):
        from PIL import Image

        arr = np.full((720, 1280, 3), 245, dtype=np.uint8)
        if populated_row0:
            for r in range(3):
                y0 = 170 + r * 148
                for c in range(cs.GRID_COLS):
                    x0 = 267 + c * 138
                    row_id = rows_offset + r
                    val = ((row_id * 37 + c * 19 + seed) % 150) + 40
                    arr[y0:y0 + 108, x0:x0 + 108] = (val, (val * 2) % 200 + 30, (val * 3) % 200 + 30)
                    # Add clear edge contrast so tile0_std is high and content_shift matches cleanly
                    arr[y0 + 20:y0 + 40, x0 + 20:x0 + 80] = 20
        if loading_bar:
            arr[169:697, 1239:1244] = 250
            arr[169:171, 1239:1244] = 80
            arr[695:697, 1239:1244] = 80
        else:
            arr[169:697, 1239:1244] = 80
            top = 191 if at_top else (520 if at_bottom else 300)
            bot = 682 if at_bottom else (top + 140)
            arr[top:bot, 1239:1244] = 250
        ty = 270 if tab == "support" else 184
        arr[ty:ty + 62, 28:178] = (245, 90, 150)
        return Image.fromarray(arr)

    def _base_text(self, _rgb, roi):
        r = tuple(roi)
        if r == cs.TITLE_ROI:
            return "アイドル一覧"
        if r == cs.SORT_BOX:
            return "デフォルト"
        if r == cs.DIRECTION_BOX:
            return "▼降順"
        if r == cs.FILTER_BOX:
            return "絞り込み"
        return None

    def _scrolling_canvas(self, tab="support", rows_count=14, seed=123):
        from PIL import Image

        tall = np.full((rows_count * 148 + 300, 1280, 3), 245, dtype=np.uint8)
        rng = np.random.default_rng(seed)
        for r in range(rows_count):
            y0 = 170 + r * 148
            for c in range(cs.GRID_COLS):
                x0 = 267 + c * 138
                tall[y0:y0 + 108, x0:x0 + 108] = rng.integers(30, 210, (108, 108, 3), dtype=np.uint8)

        def crop(scroll_y):
            arr = np.full((720, 1280, 3), 245, dtype=np.uint8)
            arr[162:699, 240:1220] = tall[162 + scroll_y:699 + scroll_y, 240:1220]
            arr[169:697, 1239:1244] = 80
            arr[191 + (scroll_y // 8):331 + (scroll_y // 8), 1239:1244] = 250
            ty = 270 if tab == "support" else 184
            arr[ty:ty + 62, 28:178] = (245, 90, 150)
            return Image.fromarray(arr)

        return crop

    def _row_tiles(self, prefix, rows_offset, tier="rainbow", rarity="SSR"):
        out = []
        for c in range(cs.GRID_COLS):
            cid = f"{prefix}{rows_offset:03d}{c}"
            x0 = 267 + c * 138
            out.append({
                "frame": f"test#{rows_offset}",
                "slot": f"r1c{c + 1}", "box": [x0, 170, 108, 108], "card_id": cid, "status": "accepted",
                "match": "accepted", "match_reason": "hash", "verify": 0.99, "frame_tier": tier, "rarity": rarity,
                "level": 80 if prefix == "2" else None, "limit_break": 4, "confidence": 0.99,
                "stars": {"status": "accepted", "count": 4}, "reasons": [],
            })
        return out

    def test_single_tab_produce_and_stop_below_ssr(self):
        tiers = [("rainbow", "SSR"), ("gold", "SR")]
        call = [0]

        def tiles_fn(_img, _name):
            idx = call[0]
            call[0] += 1
            tier, rarity = tiers[min(idx, 1)]
            return self._row_tiles("1", idx, tier=tier, rarity=rarity)

        crop = self._scrolling_canvas("produce")
        opts = cs.ScanOptions.from_params({"tabs": ["produce"], "stop_below_ssr": True, "detail_check": False})
        session = cs.ScanSession(opts, tiles_fn, self._base_text)
        # First frame has P selected at top with SSR row -> asks for scroll down
        d1 = session.observe(crop(0))
        self.assertEqual((d1.kind, d1.direction), ("scroll", "down"))
        # Next frame (shifted down 148 px) settles -> reads SR row -> stops P tab with rarity_cutoff
        f2 = crop(148)
        self.assertEqual(session.observe(f2).kind, "settle")
        d2 = session.observe(f2)
        self.assertEqual((d2.kind, d2.reason), ("leave", "all_tabs_scanned"))
        res = session.result()
        self.assertEqual([t["tab"] for t in res["tabs"]], ["produce"])
        self.assertTrue(res["tabs"][0]["complete"])
        self.assertEqual(res["tabs"][0]["end_reason"], "rarity_cutoff")

    def test_single_page_list_with_loading_bar_completes_when_tiles_present(self):
        def tiles_fn(_img, _name):
            return self._row_tiles("2", 0, tier="SSR")[:5]

        opts = cs.ScanOptions.from_params({"tabs": ["support"], "detail_check": False})
        session = cs.ScanSession(opts, tiles_fn, self._base_text)
        d = session.observe(self._synth_frame("support", loading_bar=True, populated_row0=True))
        self.assertEqual((d.kind, d.reason), ("leave", "all_tabs_scanned"))
        res = session.result()
        self.assertTrue(res["complete"])
        self.assertEqual(res["tabs"][0]["end_reason"], "scrollbar_at_end")
        self.assertEqual(len(res["cards"]), 5)

    def test_adaptive_fast_scroll_and_fallback_plus_1frame_settle(self):
        from PIL import Image

        crop = self._scrolling_canvas("support")
        rng = np.random.default_rng(999)
        opts = cs.ScanOptions.from_params({"tabs": ["support"], "fast_scroll": True, "detail_check": False})
        session = cs.ScanSession(opts, lambda _f, _n: self._row_tiles("2", 0), self._base_text)
        # Frame 0 -> down (-60)
        d0 = session.observe(crop(0))
        self.assertEqual((d0.kind, d0.direction), ("scroll", "down"))
        # Step 1: +148 px -> steady_hits=1 -> down
        f1 = crop(148)
        self.assertEqual(session.observe(f1).kind, "settle")
        d1 = session.observe(f1)
        self.assertEqual((d1.kind, d1.direction), ("scroll", "down"))
        # Step 2: +148 px -> steady_hits=2, dy <= 175 -> engages down_fast!
        f2 = crop(296)
        self.assertEqual(session.observe(f2).kind, "settle")
        d2 = session.observe(f2)
        self.assertEqual((d2.kind, d2.direction), ("scroll", "down_fast"))
        # Fast scroll step 1 (+296) -> calibrates steady_action='down_fast', hits=1
        f3 = crop(592)
        self.assertEqual(session.observe(f3).kind, "settle")
        d3 = session.observe(f3)
        self.assertEqual((d3.kind, d3.direction), ("scroll", "down_fast"))
        # Fast scroll step 2 (+296) -> steady_hits=2, steady_dy=296
        f4 = crop(888)
        self.assertEqual(session.observe(f4).kind, "settle")
        d4 = session.observe(f4)
        self.assertEqual((d4.kind, d4.direction), ("scroll", "down_fast"))
        self.assertGreaterEqual(session.tabs[0].steady_hits, 2)
        # Fast scroll step 3 (+296 matches steady_dy) -> 1-frame settle shortcut directly returns down_fast without "settle"
        d5 = session.observe(crop(1184))
        self.assertEqual((d5.kind, d5.direction), ("scroll", "down_fast"))
        # Now simulate overlap_lost on down_fast -> falls back & disables fast scroll
        bad = np.full((720, 1280, 3), 245, dtype=np.uint8)
        bad[162:699, 240:1220] = rng.integers(0, 255, (537, 980, 3), dtype=np.uint8)
        bad[169:697, 1239:1244] = 80
        bad[400:540, 1239:1244] = 250
        bad[270:332, 28:178] = (245, 90, 150)
        bad_img = Image.fromarray(bad)
        self.assertEqual(session.observe(bad_img).kind, "settle")
        d_rec = session.observe(bad_img)
        self.assertFalse(session.tabs[0].allow_fast_scroll)
        self.assertEqual((d_rec.kind, d_rec.direction), ("scroll", "up"))

    def test_cross_version_resume_fast_skip_mismatch_and_non_shrinking_carry(self):
        # Build saved partial checkpoint covering rows 0..3 at offset 296 on support
        saved_recs = []
        row0_ids = [f"2{0:03d}{c}" for c in range(cs.GRID_COLS)]
        row2_ids = [f"2{2:03d}{c}" for c in range(cs.GRID_COLS)]
        for r in range(4):
            for c in range(cs.GRID_COLS):
                saved_recs.append({
                    "frame": f"s#{r}", "tab": "support", "slot": f"r1c{c + 1}", "box": [267 + c * 138, 170, 108, 108],
                    "abs_slot": [r, c], "card_id": f"2{r:03d}{c}", "status": "accepted", "match": "accepted",
                    "match_reason": "hash", "verify": 0.99, "level": 80, "limit_break": 4, "confidence": 0.99,
                    "stars": {"status": "accepted", "count": 4}, "reasons": [],
                })
        resume_payload = {
            "version": 1, "complete": False, "scan_id": "prev-v1", "scope": {"tabs": ["support"], "categories": [], "stop_below_ssr": False},
            "tab_checkpoints": {
                "support": {
                    "complete": False, "order": ["デフォルト", "desc"], "max_offset": 296, "max_row": 3,
                    "row_anchors": {"0": row0_ids, "2": row2_ids},
                },
            },
            "records": saved_recs,
        }
        opts = cs.ScanOptions.from_params({"tabs": ["support"], "detail_check": False, "scan_id": "resumed-1"})
        tiles_reads = [0]

        def tiles_match(_img, _name):
            idx = tiles_reads[0]
            tiles_reads[0] += 1
            return self._row_tiles("2", 0 if idx == 0 else 2)

        session = cs.ScanSession(opts, tiles_match, self._base_text, resume=resume_payload)
        # First frame at offset 0 verifies row0 anchors -> enters fast_skip
        f0 = self._synth_frame("support", rows_offset=0, at_top=True)
        d0 = session.observe(f0)
        self.assertEqual((d0.kind, d0.direction), ("scroll", "down"))
        self.assertEqual(session.tabs[0].phase, "fast_skip")
        self.assertTrue(session.tabs[0].resume_verified)
        self.assertGreater(session.resumed_slots, 0)
        # Stop right after offset 148 (before reaching max_row 3) -> carried_records preserves row 1..3!
        f1 = self._synth_frame("support", rows_offset=1, at_top=False)
        session.observe(f1)
        res = session.result()
        self.assertEqual(res["resumed_slots"], 21)
        self.assertEqual(res["tab_checkpoints"]["support"]["max_row"], 3)
        self.assertIn("20036", res["cards"])

        # Anchor mismatch fallback: different cards at row 0 -> clears resume and drops saved_records
        session_bad = cs.ScanSession(opts, lambda _i, _n: self._row_tiles("2", 99), self._base_text, resume=resume_payload)
        session_bad.observe(f0)
        self.assertTrue(session_bad.tabs[0].resume_disabled)
        self.assertEqual(session_bad.tabs[0].resume_target_offset, 0)

    def test_bottom_row_below_ssr_checks_all_accepted_records_on_same_abs_row(self):
        crop = self._scrolling_canvas("support")
        opts = cs.ScanOptions.from_params({"tabs": ["support"], "stop_below_ssr": True, "detail_check": False})
        call = [0]

        def tiles_fn(_img, _name):
            idx = call[0]
            call[0] += 1
            if idx == 0:
                return self._row_tiles("2", 0, tier="rainbow", rarity="SSR")
            # Simulate second frame at offset 148 where bottom row (abs_row 2) only yields an SR tile on this frame,
            # while abs_row 2 already has an accepted SSR recorded earlier.
            sr_tile = self._row_tiles("2", 1, tier="gold", rarity="SR")[0]
            sr_tile["slot"] = "r2c7"
            sr_tile["box"] = [267 + 6 * 138, 170 + 148, 108, 108]
            return [sr_tile]

        session = cs.ScanSession(opts, tiles_fn, self._base_text)
        session.observe(crop(0))
        # Seed an accepted SSR card at abs_row=2, col=0 on support
        tab = session.tabs[0]
        session.records.append({
            "frame": "prior", "tab": "support", "slot": "r3c1", "box": [267, 170 + 2 * 148, 108, 108],
            "abs_slot": [2, 0], "card_id": "2040099999", "status": "accepted", "match": "accepted",
            "frame_tier": "rainbow", "rarity": "SSR", "limit_break": 4, "level": 80, "confidence": 0.99,
        })
        f1 = crop(148)
        self.assertEqual(session.observe(f1).kind, "settle")
        d1 = session.observe(f1)
        # Must NOT cut off at rarity_cutoff because abs_row=2 contains an SSR!
        self.assertEqual((d1.kind, d1.direction), ("scroll", "down"))

    def test_wheel_step_variations_safe_across_scroll_line_settings(self):
        crop = self._scrolling_canvas("support")
        # Larger step (> 175 px, e.g. from higher wheel rounding) stays on regular down and never engages down_fast
        opts = cs.ScanOptions.from_params({"tabs": ["support"], "fast_scroll": True, "detail_check": False})
        session = cs.ScanSession(opts, lambda _f, _n: self._row_tiles("2", 0), self._base_text)
        session.observe(crop(0))
        self.assertEqual(session.observe(crop(200)).kind, "settle")
        d0 = session.observe(crop(200))
        self.assertEqual((d0.kind, d0.direction), ("scroll", "down"))
        self.assertEqual(session.observe(crop(400)).kind, "settle")
        d = session.observe(crop(400))
        self.assertEqual((d.kind, d.direction), ("scroll", "down"))
        # Smaller step (< 154 px, e.g. 120 px) still counts cleanly as short_step and engages down_fast safely
        session_small = cs.ScanSession(opts, lambda _f, _n: self._row_tiles("2", 0), self._base_text)
        session_small.observe(crop(0))
        self.assertEqual(session_small.observe(crop(120)).kind, "settle")
        d_s1 = session_small.observe(crop(120))
        self.assertEqual((d_s1.kind, d_s1.direction), ("scroll", "down"))
        self.assertEqual(session_small.observe(crop(240)).kind, "settle")
        d_s2 = session_small.observe(crop(240))
        self.assertEqual((d_s2.kind, d_s2.direction), ("scroll", "down_fast"))

    def test_sort_keys_accept_omoide_and_stat_orders_and_hold_tab_switch_while_loading(self):
        for key in ("思い出アピールLv順", "Vocal順", "Dance順", "Visual順", "メンタル順", "アイドル順", "ユニット順"):
            order, errs = cs.parse_order(key, "▼降順", "絞り込み")
            self.assertEqual((order.key, order.direction, errs), (key, "desc", []))

        from PIL import Image
        import numpy as np

        frame = np.full((720, 1280, 3), 245, dtype=np.uint8)
        # Active tab = "fes"
        x, y, w, h = cs.TAB_TEXT_ROI["fes"]
        frame[y:y + h, x:x + w] = [245, 90, 160]
        # Scrollbar status = "loading"
        frame[169:175, 1239:1245] = 100
        frame[692:698, 1239:1245] = 100
        frame[176:691, 1239:1245] = 255
        opts = cs.ScanOptions.from_params({"tabs": ["support"], "detail_check": False})
        session = cs.ScanSession(
            opts,
            lambda _f, _n: [],
            lambda _rgb, roi: "アイドル一覧" if roi == cs.TITLE_ROI else "絞り込み",
        )
        d = session.observe(Image.fromarray(frame))
        self.assertEqual((d.kind, d.reason), ("hold", "list_loading"))
        self.assertFalse(session.tab.tapped)


if __name__ == "__main__":
    unittest.main()
