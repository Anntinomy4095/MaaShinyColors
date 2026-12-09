"""Read-only detail-page identity check (agent/core/card_detail.py). Offline: fake OCR always; the third demo's
サポートアイドル詳細 frame (-03 #170) through MaaFramework OCR when present."""
from __future__ import annotations

import unittest
from pathlib import Path

from agent.core import card_detail as cd

ROOT = Path(__file__).resolve().parents[1]
DETAIL = ROOT / "dev_assets/private/recordings/wing-demo3-20261006-1643-03/frame-000170.png"
LIST = ROOT / "dev_assets/private/recordings/wing-demo3-20261006-1643-03/frame-000169.png"
META = {"2040010020": {"title": "お揃いスナップ", "idol": "櫻木真乃", "rarity": "SSR"},
        "2040020020": {"title": "お揃いスナップ", "idol": "風野灯織", "rarity": "SSR"},
        "1040010020": {"title": "お揃いスナップ", "idol": "櫻木真乃", "rarity": "SSR"}}


def fake(texts):
    return lambda rgb, roi: texts.get(tuple(roi))


PAGE = {cd.TITLE_ROI: "サポートアイドル詳細", cd.NAME_ROI: "【お揃いスナップ】櫻木 真乃", cd.LEVEL_ROI: "Lv.80/80"}


class DetailTests(unittest.TestCase):
    def test_confirms_the_named_candidate_with_level_and_limit_break(self):
        got = cd.read_detail(None, fake(PAGE), META, "support", ["2040010020", "2040020020"])
        self.assertEqual((got.status, got.card_id, got.level, got.limit_break), ("confirmed", "2040010020", 80, 4))

    def test_refusals(self):
        cases = (({**PAGE, cd.TITLE_ROI: "アイドル一覧"}, ["2040010020"], "not_detail_page"),
                 ({**PAGE, cd.NAME_ROI: "お揃いスナップ 櫻木真乃"}, ["2040010020"], "name_unreadable"),
                 ({**PAGE, cd.NAME_ROI: "【お揃いスナップ】八宮めぐる"}, ["2040010020"], "name_not_in_library"),
                 (PAGE, ["2040020020"], "not_the_tapped_tile"))
        for texts, cands, reason in cases:
            with self.subTest(reason=reason):
                got = cd.read_detail(None, fake(texts), META, "support", cands)
                self.assertEqual((got.status, got.reason), ("uncertain", reason))
        mismatch = cd.read_detail(None, fake(PAGE), META, "support", ["2040020020"])
        self.assertEqual((mismatch.status, mismatch.reason, mismatch.card_id, mismatch.level, mismatch.limit_break),
                         ("uncertain", "not_the_tapped_tile", "2040010020", 80, 4))
        for text in ("【お揃いスナップ】櫻木真乃", "联【お揃いスナップ】櫻木真乃", "周 【お揃いスナップ】櫻木真乃", "12【お揃いスナップ】櫻木真乃"):
            got_prefix = cd.read_detail(None, fake({**PAGE, cd.NAME_ROI: text}), META, "support", ["2040010020"])
            self.assertEqual((got_prefix.status, got_prefix.card_id), ("confirmed", "2040010020"), text)
        for bad_name in ("お揃いスナップ 櫻木真乃", "プロデュースアイドルについて", "123【お揃いスナップ】櫻木真乃"):
            got_bad = cd.read_detail(None, fake({**PAGE, cd.NAME_ROI: bad_name}), META, "support", ["2040010020"])
            self.assertEqual((got_bad.status, got_bad.reason), ("uncertain", "name_unreadable"), bad_name)
        odd_cap = cd.read_detail(None, fake({**PAGE, cd.LEVEL_ROI: "Lv.52/52"}), META, "support", ["2040010020"])
        self.assertEqual((odd_cap.status, odd_cap.level, odd_cap.limit_break), ("confirmed", None, None))

    def test_disabled_and_bounded(self):
        self.assertTrue(cd.DETAIL_CHECK_ENABLED)
        cands = {f"20400100{i:02d}": {"tab": "support", "slot": [i, 0], "candidates": [f"20400100{i:02d}", "2040020020"]}
                 for i in range(30)}
        targets = cd.detail_targets(cands)
        self.assertEqual(len(targets), cd.MAX_DETAIL_CHECKS)
        self.assertEqual(targets[0]["candidates"], ["2040010000", "2040020020"])

    def test_detail_tile_grid_covers_every_visible_row_inside_bounds(self):
        self.assertEqual(cd.detail_tile_rect(1, 1), [281, 198, 80, 52])
        for col in range(7):
            tile_x = 267 + 138 * col
            for tile_y in range(170, 573):
                mapped = cd.tile_slot_for_box((tile_x, tile_y, 108, 108))
                self.assertIsNotNone(mapped, (col, tile_y))
                slot, action_id, rect = mapped
                self.assertEqual(action_id, f"card-scan-tile-{slot}")
                rx, ry, rw, rh = rect
                self.assertGreaterEqual(rx, tile_x)
                self.assertLessEqual(rx + rw, tile_x + 108)
                self.assertGreaterEqual(ry, tile_y)
                self.assertLessEqual(ry + rh, tile_y + 108)
        self.assertIsNone(cd.tile_slot_for_box((267, 169, 108, 108)))
        self.assertIsNone(cd.tile_slot_for_box((267, 573, 108, 108)))


@unittest.skipUnless(DETAIL.is_file() and LIST.is_file(), "需要第三次演示录制 -03 #169/#170")
class NativeDetailTests(unittest.TestCase):
    def test_detail_frame(self):
        from tests.maa_probe import maa_ready, ocr_items

        if not maa_ready(str(DETAIL.relative_to(ROOT))):
            self.skipTest("需要 MaaFramework 与 OCR 模型")
        path = str(DETAIL.relative_to(ROOT))

        def read_text(rgb, roi):
            items = sorted(ocr_items(path, roi), key=lambda i: i["box"][0])
            return "".join(i["text"] for i in items) or None

        got = cd.read_detail(None, read_text, META, "support", ["2040010020", "2040020020"])
        self.assertEqual((got.status, got.card_id, got.level, got.limit_break), ("confirmed", "2040010020", 80, 4))
        listed = cd.read_detail(None, lambda rgb, roi: "".join(i["text"] for i in ocr_items(str(LIST.relative_to(ROOT)), roi)),
                                META, "support", ["2040010020"])
        self.assertEqual(listed.reason, "not_detail_page")      # the list itself is never read as a detail page

    @unittest.skipUnless((ROOT / "dev_assets/private/captures-20261206-113224Z/frame-000049.png").is_file(),
                         "需要 2026-12-06 S/P 详情实机采样帧")
    def test_live_sp_and_icon_prefix_detail_frames(self):
        from agent.core import card_inventory as ci
        from tests.maa_probe import maa_ready, ocr_items

        cap_dir = ROOT / "dev_assets/private/captures-20261206-113224Z"
        if not maa_ready(str((cap_dir / "frame-000049.png").relative_to(ROOT))):
            self.skipTest("需要 MaaFramework 与 OCR 模型")
        live_meta = ci.CardIndex.from_assets().meta

        def read_text(path):
            rel = str(path.relative_to(ROOT))
            return lambda _rgb, roi: "".join(i["text"] for i in sorted(ocr_items(rel, roi), key=lambda i: i["box"][0])) or None

        cases = (
            ("frame-000009.png", "produce", "1040010070", None, None),
            ("frame-000036.png", "produce", "1040270030", None, None),
            ("frame-000049.png", "support", "2040040210", 1, 0),
            ("frame-000055.png", "support", "2040070170", 3, 0),
        )
        for fname, tab, cid, lv, lb in cases:
            with self.subTest(fname=fname):
                got = cd.read_detail(None, read_text(cap_dir / fname), live_meta, tab, [cid])
                self.assertEqual((got.status, got.card_id, got.level, got.limit_break), ("confirmed", cid, lv, lb))
        fail_frame = ROOT / "dev_assets/private/run_logs/diagnostics/failures/20261206T120704732262Z.png"
        if fail_frame.is_file():
            got = cd.read_detail(None, read_text(fail_frame), live_meta, "support", ["2040030070", "2040210010"])
            self.assertEqual((got.status, got.card_id, got.level, got.limit_break), ("confirmed", "2040030070", 1, 4))


if __name__ == "__main__":
    unittest.main()
