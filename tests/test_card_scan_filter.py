"""Unit & real-capture tests for agent.core.card_scan_filter and single-page list detection."""
from __future__ import annotations

import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from agent.core import card_list_scan as cs
from agent.core import card_scan_filter as cf
from tests.maa_probe import MODEL, maa_ready

ROOT = Path(__file__).resolve().parents[1]
CAP_DIR = ROOT / "dev_assets/private/captures-20261208-024611Z"


def _popup_ocr():
    from tools.replay_ocr import MaaOcrRecognizer

    recognizer = MaaOcrRecognizer(MODEL)

    def read_items(rgb, roi):
        bgr = np.ascontiguousarray(rgb[:, :, ::-1])
        res = recognizer.recognize({"name": "SC.Test.FilterOcr", "roi": list(roi), "expected": "^.*$", "threshold": 0.0}, bgr)
        return [{"text": r["text"], "box": list(r["box"])} for r in res["results"]]

    def read_text(rgb, roi):
        items = read_items(rgb, roi)
        return "".join(i["text"] for i in sorted(items, key=lambda i: i["box"][0])) or None

    return read_items, read_text


class CardScanFilterUnitTests(unittest.TestCase):
    def _rgb(self, ticked_boxes=()):
        rgb = np.full((720, 1280, 3), 245, dtype=np.uint8)
        for x, y, w, h in ticked_boxes:
            rgb[y:y + h, x:x + w] = (255, 60, 130)
        return rgb

    def _popup_items(self, hdr_y=210, tab="produce"):
        items = [{"text": "登場種類", "box": [180, hdr_y, 120, 24]}]
        keys = cf.TAB_CATEGORIES[tab]
        for idx, k in enumerate(keys):
            row = idx // 5
            col = idx % 5
            y = hdr_y + (cf.ROW1_DY if row == 0 else cf.ROW2_DY) - 10
            items.append({"text": cf.CATEGORIES[k][0], "box": [cf.LABEL_X_COLS[col], y, 130, 20]})
        return items

    def test_locate_and_plan_setup_tick_apply_restore(self):
        items = self._popup_items(hdr_y=210, tab="support")
        status, boxes = cf.locate_section_and_boxes(items)
        self.assertEqual(status, "ready")
        self.assertEqual(set(boxes), set(cf.TAB_CATEGORIES["support"]))

        plan = cf.CardScanFilterPlan(("limited", "twilight"))
        self.assertEqual(plan.observe_list("絞り込み").kind, "open")
        # Not yet scrolled to section: request scroll down first
        s1 = plan.observe_popup(self._rgb(), [{"text": "入手順", "box": [233, 180, 80, 20]}], "500")
        self.assertEqual((s1.kind, s1.direction), ("scroll", "down"))
        # Section visible -> tick twilight then limited (canonical CATEGORIES order)
        s2 = plan.observe_popup(self._rgb(), items, "500")
        self.assertEqual(s2.kind, "tick")
        self.assertEqual(s2.reason, "tick:twilight")
        # Re-observe without pink -> retries once
        s2_retry = plan.observe_popup(self._rgb(), items, "500")
        self.assertEqual(s2_retry.kind, "tick")
        self.assertTrue(s2_retry.reason.startswith("retry:"))
        # Now twilight ticked -> ticks limited
        rgb_one = self._rgb([boxes["twilight"]])
        s3 = plan.observe_popup(rgb_one, items, "120")
        self.assertEqual(s3.kind, "tick")
        self.assertEqual(s3.reason, "tick:limited")
        # Both ticked -> applies with filtered count
        rgb_both = self._rgb([boxes["twilight"], boxes["limited"]])
        s4 = plan.observe_popup(rgb_both, items, "42")
        self.assertEqual((s4.kind, plan.phase, plan.filtered), ("apply", "applying", 42))
        done = plan.observe_list("絞り込みON")
        self.assertEqual((done.kind, plan.phase), ("done", "applied"))

        # Restore sequence: open -> reset -> apply -> observe_list off
        r1 = plan.request_restore()
        self.assertEqual(r1.kind, "open")
        self.assertEqual(plan.observe_popup(self._rgb(), items, "42").kind, "reset")
        self.assertEqual(plan.observe_popup(self._rgb(), items, "500").kind, "apply")
        r_done = plan.observe_list("絞り込み")
        self.assertEqual((r_done.kind, plan.phase), ("done", "restored"))

    def test_zero_match_resets_and_cancels(self):
        items = self._popup_items(hdr_y=210, tab="produce")
        _, boxes = cf.locate_section_and_boxes(items)
        plan = cf.CardScanFilterPlan(("collabo",))
        plan.observe_list("絞り込み")
        s1 = plan.observe_popup(self._rgb([boxes["collabo"]]), items, "0")
        self.assertEqual((s1.kind, plan.zero_matches, plan.phase), ("reset", True, "zero_reset"))
        s2 = plan.observe_popup(self._rgb(), items, "500")
        self.assertEqual((s2.kind, plan.phase), ("cancel", "zero_close"))

    def test_canonical_order_and_clipped_second_row_keeps_scrolling(self):
        self.assertEqual(cf.normalize_categories(["limited", "twilight"]), ("twilight", "limited"))
        # hdr_y = 380 -> too low to show both rows -> need_scroll_down
        low_items = self._popup_items(hdr_y=380, tab="produce")
        self.assertEqual(cf.locate_section_and_boxes(low_items)[0], "need_scroll_down")
        # Only row 1 visible at hdr_y=320 while wanting row 2 key ('general') -> keep scrolling down
        partial_row1 = [i for i in self._popup_items(hdr_y=320, tab="produce") if int(i["box"][1]) < 400]
        plan = cf.CardScanFilterPlan(("general",))
        plan.observe_list("絞り込み")
        step = plan.observe_popup(self._rgb(), partial_row1, "500")
        self.assertEqual((step.kind, step.direction), ("scroll", "down"))
        # Next frame has full section scrolled higher -> ready and ticks general
        full_items = self._popup_items(hdr_y=210, tab="produce")
        tick_step = plan.observe_popup(self._rgb(), full_items, "500")
        self.assertEqual((tick_step.kind, tick_step.reason), ("tick", "tick:general"))


@unittest.skipUnless(CAP_DIR.is_dir() and maa_ready(), "需要 2026-12-08 筛选原生帧")
class Native20261208CaptureTests(unittest.TestCase):
    def test_popup_frames_locate_all_categories_and_ticked_states(self):
        read_items, _ = _popup_ocr()
        cases = (
            ("frame-000028.png", set(cf.TAB_CATEGORIES["produce"]), {"casting"}),
            ("frame-000056.png", set(cf.TAB_CATEGORIES["produce"]), {"twilight", "mysongs", "parallel"}),
            ("frame-000111.png", set(cf.TAB_CATEGORIES["support"]), {"twilight"}),
            ("frame-000137.png", set(cf.TAB_CATEGORIES["support"]), set()),
        )
        for name, expected_keys, expected_ticked in cases:
            with self.subTest(frame=name):
                rgb = np.asarray(Image.open(CAP_DIR / name).convert("RGB"))
                items = read_items(rgb, cf.CONTENT)
                status, boxes = cf.locate_section_and_boxes(items)
                self.assertEqual(status, "ready")
                self.assertEqual(set(boxes), expected_keys)
                ticked = {k for k, box in boxes.items() if cf.pink_ratio(rgb, box) >= cf.PINK_TICKED}
                self.assertEqual(ticked, expected_ticked)

    def test_single_page_list_has_tiles_on_20261208_frames(self):
        for name, expected in (("frame-000031.png", True), ("frame-000059.png", True),
                               ("frame-000062.png", False), ("frame-000147.png", False)):
            with self.subTest(frame=name):
                rgb = np.asarray(Image.open(CAP_DIR / name).convert("RGB"))
                self.assertEqual(cs.list_has_tiles(rgb), expected)


if __name__ == "__main__":
    unittest.main()
