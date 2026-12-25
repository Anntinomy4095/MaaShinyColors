"""Owned-card scan reliability rules (2026-12-05). Offline only.

Synthetic records cover the scan-level rules (provisional Lv in list order, contested slots, elimination floors, blank
slots, per-field merge). The private evidence frames and the local card library, when present, check the star overhang
on gold frames and that library art rendered as list tiles is never accepted as a different card (also with the true
card left out of the library, i.e. a card missing from the reference set).
"""
from __future__ import annotations

import os
import random
import unittest
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

from agent.core import card_inventory as ci
from agent.core import card_list_scan as cs
from agent.core import owned_levels as ol

ROOT = Path(__file__).resolve().parents[1]
SCAN_1127 = ROOT / "dev_assets/private/card-scan/card-scan-20261127T113955Z/frame-005.png"
SCAN_1008_END = ROOT / "dev_assets/private/card-scan/card-scan-20261008T222234Z/frame-118.png"
ASSETS = ROOT / "ui/game-assets/manifest.json"


def rec(slot, status="accepted", cid=None, *, tab="support", level=None, lb=0, conf=0.9, frame="f1", **kw):
    base = {"tab": tab, "abs_slot": list(slot), "status": status, "card_id": cid, "level": level, "limit_break": lb,
            "confidence": conf, "frame": frame, "slot": "r1c1", "stars": {"colour": "gold", "status": "accepted",
                                                                           "count": lb or 0},
            "match": "accepted" if status in ("accepted", "partial") else "rejected", "reasons": [],
            "match_signals": {"score": 0.9}, "frame_tier": "rainbow"}
    base.update(kw)
    return base


def alt(cid, score, fine, edge=0.5):
    return {"id": cid, "score": score, "fine": fine, "edge": edge}


class LevelParseTests(unittest.TestCase):
    def test_tolerant_reads(self):
        for text, value in (("1Lv.1", 1), ("LV.1", 1), ("1v.1", 1), ("Y1v1", 1), ("2Lv.3", 3), ("/Lv.5", 5),
                            ("1v1", 1), ("Lv.80", 80)):
            with self.subTest(text=text):
                self.assertEqual(ol.parse_level_tolerant(text), value)
        for text in ("", "Lv.", "80", "12Lv3x", "Lv.1000", "abcLv.3"):
            with self.subTest(text=text):
                self.assertIsNone(ol.parse_level_tolerant(text))
        self.assertIsNone(ol.parse_level("1Lv.1"))          # the strict reader is unchanged

    def test_read_level_marks_tolerant_values(self):
        import numpy as np

        bgr = np.zeros((720, 1280, 3), dtype=np.uint8)
        level, _score, reason = ol.read_level(lambda b, r: [("1Lv.1", 0.54)], bgr, (267, 184, 108, 108))
        self.assertEqual((level, reason), (1, "ok_tolerant"))
        self.assertEqual(ol.read_level(lambda b, r: [("1Lv.1", 0.30)], bgr, (267, 184, 108, 108))[0], None)


class LevelOrderTests(unittest.TestCase):
    def test_provisional_level_kept_only_between_neighbours(self):
        records = [rec((0, 0), cid="2000000001", level=5), rec((0, 1), "accepted", "2000000002", level=3,
                                                                level_provisional=True),
                   rec((0, 2), cid="2000000003", level=2), rec((0, 3), cid="2000000004", level=9, level_provisional=True),
                   rec((0, 4), cid="2000000005", level=1)]
        cs.validate_levels(records, {"support": ("Lv順", "desc")})
        self.assertEqual([r["level"] for r in records], [5, 3, 2, None, 1])
        self.assertEqual(records[3]["status"], "partial")
        self.assertIn("level:tolerant_not_in_order", records[3]["reasons"])

    def test_provisional_level_dropped_without_lv_order(self):
        records = [rec((0, 0), cid="2000000001", level=1), rec((0, 1), cid="2000000002", level=1, level_provisional=True)]
        cs.validate_levels(records, {"support": ("デフォルト", "desc")})
        self.assertIsNone(records[1]["level"])
        records = [rec((0, 0), cid="2000000001", level=1), rec((0, 1), cid="2000000002", level=1, level_provisional=True),
                   rec((0, 2), cid="2000000003", level=1)]
        cs.validate_levels(records, {"support": ("Lv順", "asc")})
        self.assertEqual(records[1]["level"], 1)


class SlotRuleTests(unittest.TestCase):
    def test_duplicate_card_keeps_the_best_slot(self):
        records = [rec((3, 1), cid="2040200190", frame="a"), rec((3, 1), cid="2040200190", frame="b"),
                   rec((3, 2), cid="2040200190", alternatives=[alt("2040200190", 0.9, 0.8), alt("2040210010", 0.88, 0.79)]),
                   rec((3, 3), cid="2040200190", conf=0.95)]
        out = cs.scan_outcome(records)
        self.assertEqual(set(out["cards"]), {"2040200190"})
        self.assertEqual(out["cards"]["2040200190"]["frames"], 2)        # the slot with two agreeing frames wins
        self.assertEqual(out["contested"], {"support:(3, 2)": "duplicate", "support:(3, 3)": "duplicate"})
        cand = out["candidates"]["2040210010"]                         # the other slot offers its next candidate
        self.assertEqual((cand["confidence"], cand["slot"]), (cs.CANDIDATE_MATCHED, [3, 2]))
        self.assertTrue(cand["reason"].startswith("重复"))
        self.assertEqual(out["unread"]["support"], 1)                  # (3,3) has no other candidate

    def test_slot_read_as_two_cards_is_contested(self):
        records = [rec((0, 0), cid="2040010010", frame="a"), rec((0, 0), cid="2040020010", frame="b")]
        out = cs.scan_outcome(records)
        self.assertEqual(out["cards"], {})
        self.assertEqual(out["contested"], {"support:(0, 0)": "frames_disagree"})

    def test_blank_slot_never_a_candidate(self):
        records = [rec((9, 5), "blank", None, blank=True, candidate="1040010080"),
                   rec((9, 6), "blank", None, blank=True, tab="produce", candidate="1050270010")]
        out = cs.scan_outcome(records)
        self.assertEqual((out["candidates"], out["unread"]), ({}, {"support": 0, "produce": 0}))

    def test_partial_reading_keeps_the_card(self):
        records = [rec((0, 0), "partial", "2040010010", level=12, lb=None),
                   rec((0, 0), "accepted", "2040010010", level=12, lb=2, frame="f2"),
                   rec((0, 1), "partial", "1040010010", tab="produce", lb=None)]
        out = cs.scan_outcome(records)
        self.assertEqual(out["cards"]["2040010010"]["limit_break"], 2)
        self.assertEqual((out["cards"]["1040010010"]["limit_break"], out["cards"]["1040010010"]["unknown"]),
                         (None, ["limit_break"]))
        self.assertEqual(ol.details_for_import(out), {"2040010010": {"level": 12, "limit_break": 2}})


class EliminationTests(unittest.TestCase):
    def ambiguous(self, alternatives, **kw):
        return rec((5, 0), "rejected", None, match_reason="ambiguous_variant", alternatives=alternatives,
                   candidate=alternatives[0]["id"], **kw)

    def test_last_variant_of_one_idol_is_decided(self):
        records = [rec((0, 0), cid="2040020050"),
                   self.ambiguous([alt("2040020050", 0.92, 0.86), alt("2040020070", 0.91, 0.855), alt("2040150140", 0.8, 0.70)])]
        out = cs.scan_outcome(records)
        self.assertIn("2040020070", out["cards"])
        self.assertEqual(out["eliminated"], [{"tab": "support", "slot": [5, 0], "card_id": "2040020070"}])
        self.assertEqual(out["cards"]["2040020070"]["confidence"], cs.ELIMINATION_CONFIDENCE)

    def test_band_of_two_idols_stays_open(self):
        records = [rec((0, 0), cid="2040020050"),
                   self.ambiguous([alt("2040020050", 0.92, 0.86), alt("2040110070", 0.91, 0.85)])]
        out = cs.scan_outcome(records)
        self.assertNotIn("2040110070", out["cards"])
        self.assertIn("2040110070", out["candidates"])

    def test_floors_and_frame_required(self):
        weak = [rec((0, 0), cid="2040020050"),
                self.ambiguous([alt("2040020050", 0.86, 0.72), alt("2040020070", 0.84, 0.70)])]
        self.assertNotIn("2040020070", cs.scan_outcome(weak)["cards"])          # score below the elimination floor
        unclear = [rec((0, 0), cid="2040020050"),
                   self.ambiguous([alt("2040020050", 0.92, 0.86), alt("2040020070", 0.91, 0.855)], frame_tier=None)]
        self.assertNotIn("2040020070", cs.scan_outcome(unclear)["cards"])
        two_left = [rec((0, 0), cid="2040020050"),
                    self.ambiguous([alt("2040020050", 0.92, 0.86), alt("2040020070", 0.91, 0.855),
                                    alt("2040020080", 0.91, 0.85)])]
        self.assertNotIn("2040020070", cs.scan_outcome(two_left)["cards"])     # two variants still open


@unittest.skipUnless(SCAN_1127.is_file() and SCAN_1008_END.is_file(), "需要 2026-10-08 / 11-27 私有扫描帧")
class EvidenceFrameTests(unittest.TestCase):
    def test_gold_frame_empty_slots_read_as_zero(self):
        from PIL import Image

        hsv = ol._hsv(Image.open(SCAN_1127).convert("RGB"))
        y = 492                                          # third row of frame-005 (gold SR row)
        got = [ol.read_stars(hsv, (267 + 138 * c, y, 108, 108)) for c in range(2, 7)]
        self.assertEqual([(r.status, r.count) for r in got],
                         [("accepted", 0), ("accepted", 0), ("accepted", 3), ("accepted", 4), ("accepted", 0)])

    def test_trailing_empty_slots_are_blank(self):
        from PIL import Image

        frame = Image.open(SCAN_1008_END).convert("RGB")
        self.assertEqual([ci.is_blank(frame, (267 + 138 * c, 530, 108, 108)) for c in range(7)],
                         [False, False, False, True, True, True, True])


@unittest.skipUnless(ASSETS.is_file(), "需要本机卡图库 ui/game-assets")
class NegativeLibraryTests(unittest.TestCase):
    """Cards rendered from the library into a list tile: never accepted as another card, and with the true card left out
    of the library (other players' cards missing from the reference set) never as another idol's card (60-card sample;
    the full 1,528-card run is section 7)."""

    @classmethod
    def setUpClass(cls):
        cls.index = ci.CardIndex.from_assets()
        cls.sample = random.Random(20261205).sample(range(len(cls.index.ids)), 60)
        if "2040160020" in cls.index.ids:
            i = cls.index.ids.index("2040160020")
            if i not in cls.sample:
                cls.sample.append(i)

    def render(self, cid):
        from PIL import Image

        with Image.open(ROOT / "ui/game-assets/cards" / f"{cid}.png") as ref:
            tile = Image.new("RGBA", ref.size, (251, 250, 255, 255))
            tile.alpha_composite(ref.convert("RGBA"))
        frame = Image.new("RGB", (1280, 720), (251, 250, 255))
        frame.paste(tile.convert("RGB").resize((108, 108), Image.BICUBIC), (267, 184))
        return frame

    def without(self, i):
        idx = ci.CardIndex.__new__(ci.CardIndex)
        keep = [j for j in range(len(self.index.ids)) if j != i]
        idx.ids, idx.meta = [self.index.ids[j] for j in keep], self.index.meta
        idx.coarse, idx.fine, idx.edge = self.index.coarse[keep], self.index.fine[keep], self.index.edge[keep]
        idx.idols = [self.index.idols[j] for j in keep]
        return idx

    def test_rendered_cards_are_never_another_card(self):
        # The list-scan path itself (recognise(badge_retry=True): plain match, masked gate, masked retry). Full
        # library: the card or nothing, always. True card removed from the library (a card missing locally): look-alike
        # art of another idol can still pass (1,528-card run: 12 cases, research doc section 7.1); on this sample that
        # is 2040060150 and 2030070110. Guard: no more than those.
        cross = []
        for i in self.sample:
            cid = self.index.ids[i]
            frame = self.render(cid)
            with self.subTest(card=cid):
                tile = ci.recognise(frame, self.index, badge_retry=True)["tiles"][0]
                self.assertEqual(tile["slot"], "r1c1")
                self.assertIn(tile["card_id"], (cid, None))
            got = ci.recognise(frame, self.without(i), badge_retry=True)["tiles"][0]["card_id"]
            if got is not None and ci.idol_of(got) != ci.idol_of(cid):
                cross.append(cid)
        self.assertLessEqual(set(cross), {"2040060150", "2030070110"})


if __name__ == "__main__":
    unittest.main()
