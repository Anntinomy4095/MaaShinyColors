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
        odd_cap = cd.read_detail(None, fake({**PAGE, cd.LEVEL_ROI: "Lv.52/52"}), META, "support", ["2040010020"])
        self.assertEqual((odd_cap.status, odd_cap.level, odd_cap.limit_break), ("confirmed", None, None))

    def test_disabled_and_bounded(self):
        self.assertFalse(cd.DETAIL_CHECK_ENABLED)
        cands = {f"20400100{i:02d}": {"tab": "support", "slot": [i, 0], "candidates": [f"20400100{i:02d}", "2040020020"]}
                 for i in range(30)}
        targets = cd.detail_targets(cands)
        self.assertEqual(len(targets), cd.MAX_DETAIL_CHECKS)
        self.assertEqual(targets[0]["candidates"], ["2040010000", "2040020020"])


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


if __name__ == "__main__":
    unittest.main()
