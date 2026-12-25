"""Offline replay of the 283 Stage screen detector and battle reader over labelled private recordings.

tests/fixtures/stage283/labels.json holds labels only. The frames (dev_assets/private, never committed) and the local
OCR model are looked up next to this checkout or in an enclosing checkout (a worktree under dev_assets/private/work);
the test skips cleanly when either is missing. One OCR process, no input.
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / "tests" / "fixtures" / "stage283" / "labels.json"
RANKS = {1: "A", 11: "J", 12: "Q", 13: "K"}
FIELDS = ("turn", "confirm_left", "change_left", "mental", "zone", "multiplier", "target", "insight_count", "hand",
          "supports")


def private_dir(name: str) -> Path | None:
    for base in (ROOT, *ROOT.parents):
        for candidate in (base / "dev_assets" / "private" / name, base / name):
            if candidate.exists() and "private" in candidate.parts:
                return candidate
    return None


def hand_text(hand):
    if hand is None:
        return None
    return " ".join(("^" if card["selected"] else "") + card["position"] + RANKS.get(card["rank"], str(card["rank"]))
                    + ("x" if "x" in card["marks"] else "") for card in hand)


def support_text(supports):
    return None if supports is None else " ".join(f"{s['charge']}/{s['charge_max']}" for s in supports)


def field_value(battle, field, expected):
    if field == "hand":
        return hand_text(battle["hand"])
    if field == "supports":
        return support_text(battle["supports"])
    if field == "multiplier":
        value = battle["multiplier"]
        return None if value is None else [value["attr"], value["value"]]
    if field == "target":
        value = battle["target"]
        return None if value is None else {key: value.get(key) for key in expected}
    return battle[field]


def model_path():
    for name in ("models/ppocr_v6_small",):
        found = private_dir(name)
        if found is not None and all((found / f).is_file() for f in ("det.onnx", "rec.onnx", "keys.txt")):
            return found
    return None


class Stage283ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.labels = json.loads(LABELS.read_text(encoding="utf-8"))
        cls.dirs = {key: private_dir(name) for key, name in cls.labels["recordings"].items()}
        model = model_path()
        if cls.dirs["long"] is None or model is None:
            raise unittest.SkipTest("private 283 Stage recordings or the local OCR model are not available")
        try:
            sys.path.insert(0, str(ROOT / "tools"))
            from tools import stage283_watch_worker as worker
            cls.read = worker.CachedReader(worker.maa_line_reader(model))
        except Exception as error:  # noqa: BLE001 - MaaFramework missing on this machine
            raise unittest.SkipTest(f"Maa OCR unavailable: {error}")

    def frame(self, item):
        import numpy as np
        from PIL import Image

        directory = self.dirs.get(item["recording"])
        path = None if directory is None else directory / ("frame-%06d.png" % item["frame"])
        if path is None or not path.exists():
            return None
        with Image.open(path) as image:
            return np.asarray(image.convert("RGB"))

    def test_labelled_frames(self):
        from agent.core import stage283_read as reader
        from agent.core import stage283_screen as screens

        screen_hits, per_screen, per_field, mismatches = 0, {}, {}, []
        checked = 0
        for item in self.labels["frames"]:
            frame = self.frame(item)
            if frame is None:
                continue
            checked += 1
            detection = screens.detect(frame, self.read, lambda image: reader.read_dialog_title(image, self.read))
            ok = detection.screen == item["screen"] and detection.in_stage283 == item["in_stage283"]
            hits, total = per_screen.get(item["screen"], (0, 0))
            per_screen[item["screen"]] = (hits + ok, total + 1)
            screen_hits += ok
            if not ok:
                mismatches.append((item["recording"], item["frame"], "screen", item["screen"],
                                   (detection.screen, detection.in_stage283)))
            if "battle" not in item:
                continue
            battle, _ = reader.read_battle(frame, self.read, kind=detection.kind)
            for field, expected in item["battle"].items():
                got = field_value(battle, field, expected if isinstance(expected, dict) else ())
                hits, total = per_field.get(field, (0, 0))
                per_field[field] = (hits + (got == expected), total + 1)
                if got != expected:
                    mismatches.append((item["recording"], item["frame"], field, expected, got))
        self.assertGreater(checked, 0)
        report = ["283 Stage labelled replay:", f"  screen {screen_hits}/{checked}"]
        report += [f"  screen[{name}] {hits}/{total}" for name, (hits, total) in sorted(per_screen.items())]
        report += [f"  {field} {hits}/{total}" for field, (hits, total) in per_field.items()]
        print("\n".join(report), file=sys.stderr)
        self.assertEqual(mismatches, [])


class TrimGlyphTests(unittest.TestCase):
    def test_split_right_edge_art_is_trimmed_to_left_block(self):
        import numpy as np
        from agent.core import stage283_read as reader

        mask = np.zeros((23, 27), dtype=bool)
        mask[0:20, 0:14] = True     # rank glyph
        mask[9:19, 22] = True       # detached art dot
        mask[9:23, 24:27] = True    # art bar touching right edge (1 px sub-gap)
        trimmed = reader._trim_glyph(mask)
        self.assertEqual(trimmed.shape, (20, 14))
        self.assertTrue(trimmed.all())

    def test_two_digit_rank_gap_is_preserved(self):
        import numpy as np
        from agent.core import stage283_read as reader

        mask = np.zeros((20, 23), dtype=bool)
        mask[:, 0:5] = True         # "1"
        mask[:, 8:23] = True        # "0" (3 px gap < 4)
        self.assertIs(reader._trim_glyph(mask), mask)


class FormationReadTests(unittest.TestCase):
    def test_reads_live_unit_formation_frame(self):
        import numpy as np
        from PIL import Image
        from agent.core import stage283_read as reader

        frame_path = ROOT / "dev_assets" / "private" / "captures-20261220-live" / "frames-02" / "frame-000689.png"
        model = model_path()
        if not frame_path.exists() or model is None:
            self.skipTest("private frame-000689.png or local OCR model not available")
        sys.path.insert(0, str(ROOT / "tools"))
        from tools import stage283_watch_worker as worker
        read = worker.CachedReader(worker.maa_line_reader(model))
        with Image.open(frame_path) as image:
            rgb = np.asarray(image.convert("RGB"))
        unit = reader.read_formation(rgb, read)
        self.assertIsNotNone(unit)
        self.assertEqual(unit["main_attr"], "Vo")
        self.assertEqual(unit["total_bonus"], {"Vo": 68, "Da": 20, "Vi": 20})
        self.assertEqual(unit["mental_supports"], 1)
        self.assertEqual(unit["exp_supports"], 0)
        self.assertEqual(unit["p_tag"], "+テクニック")
        self.assertEqual(unit["slots"]["S"]["tag"], "+センス")
        self.assertIn("恋鐘", unit["slots"]["S"]["idols"])
        self.assertEqual(unit["slots"]["L"]["tag"], "変更")
        self.assertIn("雛菜", unit["slots"]["L"]["idols"])
        self.assertEqual(unit["slots"]["O"]["tag"], "+テクニック")
        self.assertIn("霧子", unit["slots"]["O"]["idols"])
        import tempfile
        from agent.core import stage283_auto as auto
        from agent.core.stage283_session import SessionStore
        with tempfile.TemporaryDirectory() as tmp:
            watcher = worker.Watcher(read, SessionStore(Path(tmp) / "session.json"))
            watcher.context = {"auto": True}
            state = watcher.state(rgb)
            self.assertEqual(state["session"]["unit"], unit)
            self.assertEqual(auto.main_attr(auto.options_of({}), state["session"], "Vi"), "Vo")
        self.assertEqual(unit["slots"]["N"]["tag"], "メンタル")
        self.assertIn("美琴", unit["slots"]["N"]["idols"])


class GapBubbleAndBoardGuardTests(unittest.TestCase):
    def test_closed_gap_bubble_falls_back_to_total_and_board_guards_stage_rules(self):
        import numpy as np
        from agent.core import stage283_read as reader

        dark = np.zeros((720, 1280, 3), dtype=np.uint8)
        self.assertFalse(reader._gap_bubble_open(dark))
        seen_boxes = []

        def fake_read(crop):
            seen_boxes.append(crop.shape)
            if crop.shape[:2] == (reader.BOX_TOTAL[3] - reader.BOX_TOTAL[1], reader.BOX_TOTAL[2] - reader.BOX_TOTAL[0]):
                return [("156pt", 0.99)]
            if crop.shape[:2] == (reader.BOX_BOARD_TITLE[3] - reader.BOX_BOARD_TITLE[1], reader.BOX_BOARD_TITLE[2] - reader.BOX_BOARD_TITLE[0]):
                return [("ステージ", 0.99)]
            if crop.shape[:2] == (reader.BOX_STAGE_EFFECT[3] - reader.BOX_STAGE_EFFECT[1], reader.BOX_STAGE_EFFECT[2] - reader.BOX_STAGE_EFFECT[0]):
                return [("GARBAGE", 0.99)]
            return []

        target = reader.read_target(dark, fake_read, "lesson", {"success": 600, "great": None})
        self.assertEqual(target["current"], 156)
        self.assertEqual(target["gap"], 444)
        board = reader.read_board(dark, fake_read)
        self.assertIsNone(board["season"])
        self.assertIsNone(board["stage_rules"])


if __name__ == "__main__":
    unittest.main()
