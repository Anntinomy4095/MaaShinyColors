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
import numpy as np
from agent.core import stage283_screen as s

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

    def test_photo_cards_to_add(self):
        from agent.core import stage283_auto_read as auto_read

        frame = self.frame({"recording": "long", "frame": 261})
        if frame is None:
            self.skipTest("frame 261 is not available")
        out = {"buttons": {}}
        auto_read._card_pick(frame, self.read, out)
        self.assertEqual((out["mode"], out["max_select"], out["mental"], "cancel" in out["buttons"]), ("add", 2, 300, True))
        self.assertEqual([(c["position"], c["rank"]) for c in out["cards"]],
                         [("S", 6), ("S", 5), ("L", 6), ("O", 12), ("O", 9), ("O", 8), ("O", 4), ("N", 12), ("N", 9), ("N", 8)])
        self.assertEqual([c["bonus"] for c in out["cards"]],
                         ["exp", None, "exp", "technique", None, None, None, None, "sense", "sense"])
        self.assertFalse(any(c["selected"] for c in out["cards"]))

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


class CounterRetryTests(unittest.TestCase):
    def test_expand_only_on_failure_and_require_consistent_scores(self):
        import numpy as np
        from agent.core import stage283_read as reader

        frame = np.zeros((60, 80, 3), dtype=np.uint8)
        for answers, expected in (
            ([[("Opt", .99)]], "0"),
            ([[("Opt", .79)], [("0pt", .94)], [("Opt", .93)]], "0"),
            ([[("8pt", .79)], [("0pt", .99)]], None),
            ([[], [("0pt", .99)], [("8pt", .99)]], None),
            ([[], [("0pt", .89)]], None),
            ([[("Opt", .99), ("8pt", .96)]], None),
        ):
            sizes = []
            def read(crop):
                sizes.append(crop.shape[0])
                return answers[len(sizes) - 1]

            match = reader.read_line(read, frame, (10, 10, 60, 30), r"([0-9]+)pt", .8, numeric=True, retry=True)
            self.assertEqual(match[1] if match else None, expected)
            self.assertEqual(len(sizes), len(answers))
            self.assertTrue(all(a < b for a, b in zip(sizes, sizes[1:])))

    def test_remaining_count_needs_visible_ink_and_agreement(self):
        import numpy as np
        from agent.core import stage283_read as reader

        frame = np.zeros((30, 40, 3), dtype=np.uint8)
        box = (0, 0, 40, 30)
        self.assertIsNone(reader.read_white_count(lambda _: self.fail(), frame, box))
        frame[4:22, 20:30] = 255
        for last, expected in (("1", 1), ("2", None)):
            answers = iter(["?", "I", last])
            self.assertEqual(reader.read_white_count(lambda _: [(next(answers), .99)], frame, box), expected)


class HandRetryTests(unittest.TestCase):
    @staticmethod
    def frame(*rows):
        import numpy as np

        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        for y in rows:
            frame[y:y + 28, 195:323] = 255
            frame[y + 6:y + 25, 204:217] = (192, 48, 240)
        return frame

    def test_pick_grid_retries_only_an_existing_glyph(self):
        from agent.core import stage283_read as reader

        frame = self.frame(140)
        self.assertEqual(reader.read_pick_face(frame, lambda _: self.fail(), 195, 240), (None, None))
        for last, expected in (("10", 10), ("Q", None)):
            answers = iter(["101", "10", last])
            self.assertEqual(reader.read_pick_face(frame, lambda _: [(next(answers), .99)], 195, 140), ("N", expected))

    def test_local_retry_across_hand_widths(self):
        from agent.core import stage283_read as reader

        frame = self.frame(reader.TOP_LOWERED)
        for count in range(1, reader.HAND_MAX + 1):
            width = reader.CARD_W if count == 1 else int(reader.hand_layout(count)[1])
            sizes = []

            def read(crop):
                sizes.append(crop.shape[0])
                return [("10", 0.99)]

            result = reader._retry_face(frame, read, 195, width)
            self.assertEqual(result[2:], (False, 10, "N"), count)
            self.assertGreater(sizes[1], sizes[0])

    def test_disagreement_or_weak_single_read_does_not_select_a_card(self):
        from agent.core import stage283_read as reader

        frame = self.frame(reader.TOP_RAISED)
        for ranks in ([("Q", .99), ("10", .98)], [("Q", .99), ("Q", .7), ("F", .5)]):
            reads = iter(ranks)
            self.assertIsNone(reader._retry_face(frame, lambda _: [next(reads)], 195, 76))
        both = self.frame(reader.TOP_RAISED, reader.TOP_LOWERED)
        self.assertIsNone(reader._retry_face(both, lambda _: [("Q", .99)], 195, 76))

    def test_nine_card_lesson_ranks_and_selection(self):
        import numpy as np
        from PIL import Image
        from agent.core import stage283_read as reader

        folder = private_dir("stage283/samples/20261230")
        model = model_path()
        if folder is None or model is None:
            self.skipTest("private lesson frames or local OCR unavailable")
        sys.path.insert(0, str(ROOT / "tools"))
        from tools import stage283_watch_worker as worker
        read = worker.CachedReader(worker.maa_line_reader(model))
        for name, expected in (("ten", "^S5 LQ L9 L7 L3 N10 N8 N6 N3"),
                               ("queen", "^SQ ^SJ LA OA O7 ^NK ^NQ NJ N4")):
            with self.subTest(name=name), Image.open(folder / f"lesson-nine-{name}.png") as image:
                frame = np.asarray(image.convert("RGB"))
                hand = reader.read_hand(frame, read)
                self.assertEqual(hand_text(hand), expected)
                lefts = [x for x, _ in reader._measured_layout(frame)[2]]
                self.assertEqual([card["box"][0] for card in hand], lefts)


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
        self.assertIsNone(reader.read_target(dark, lambda crop: [("156pt", 0.99)], "lesson", {"success": 600, "great": None}))
        x, y, right, bottom = reader.BOX_TOTAL_INK
        dark[y:bottom, right - 30:right] = (250, 130, 30)     # orange 累計 digits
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


# Offline replay of the 283ステージ screen classifier on the user's private 2026-12-02 captures
try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None
_DIRS = (
    Path(__file__).resolve().parents[1] / "dev_assets" / "private" / "captures-20261202-105152Z",
    Path(r"C:\Users\public\maa\dev_assets\private\captures-20261202-105152Z"),
)
FRAMES = next((d for d in _DIRS if d.is_dir()), None)
# Frame number -> screen, verified by eye on the 2026-12-02 captures.
EXPECTED = {
    144: "week_board", 425: "week_board", 1089: "week_board",
    179: "battle_lesson", 593: "battle_stage", 569: "battle_stage",
    261: "card_pick", 631: "result", 674: "jishuren", 1064: "jishuren",
}


class Stage283ScreenSyntheticTests(unittest.TestCase):
    def test_blank_frame_is_unknown(self):
        self.assertEqual(s.classify(np.zeros((720, 1280, 3), dtype=np.uint8)), "unknown")

    def test_rejects_wrong_size(self):
        with self.assertRaises(ValueError):
            s.classify(np.zeros((360, 640, 3), dtype=np.uint8))


def box_reader(texts):
    """Fake line reader: returns the text registered for a crop of that box's size."""
    sizes = {(y1 - y0, x1 - x0): text for (x0, y0, x1, y1), text in texts.items()}
    return lambda crop: [(sizes[crop.shape[:2]], 0.99)] if crop.shape[:2] in sizes else []


class Stage283DetectSyntheticTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((720, 1280, 3), dtype=np.uint8)

    def test_header_anchor_and_formation_breadcrumb(self):
        detection = s.detect(self.frame, box_reader({s.BOX_HEADER: "283ステージ"}))
        self.assertEqual((detection.screen, detection.in_stage283), ("entry", True))
        detection = s.detect(self.frame, box_reader({s.BOX_HEADER: "ユニット編成", s.BOX_TOP_CENTER: "ステ一ジ選択"}))
        self.assertEqual((detection.screen, detection.kind, detection.in_stage283), ("formation", "unit_select", True))
        detection = s.detect(self.frame, box_reader({s.BOX_HEADER: "ユニット編成"}))
        self.assertEqual((detection.screen, detection.in_stage283), ("unknown", None))

    def test_other_header_is_outside_and_blank_header_is_no_evidence(self):
        self.assertEqual(s.detect(self.frame, box_reader({s.BOX_HEADER: "ホーム"})).in_stage283, False)
        self.assertIsNone(s.detect(self.frame, box_reader({})).in_stage283)

    def test_dimmed_frame_uses_the_dialog_title(self):
        self.frame[5:85, 20:300] = 150  # grey text under a translucent veil
        self.assertTrue(s.dimmed(self.frame))
        detection = s.detect(self.frame, box_reader({}), lambda frame: "所持心得")
        self.assertEqual((detection.screen, detection.in_stage283), ("insight_list", True))
        detection = s.detect(self.frame, box_reader({}), lambda frame: "")
        self.assertEqual((detection.screen, detection.in_stage283), ("popup", None))


@unittest.skipIf(FRAMES is None or Image is None, "private 283ステージ captures not available")
class Stage283ScreenReplayTests(unittest.TestCase):
    def test_known_frames(self):
        for number, name in EXPECTED.items():
            path = FRAMES / ("frame-%06d.png" % number)
            if not path.exists():
                self.skipTest("missing %s" % path.name)
            frame = np.asarray(Image.open(path).convert("RGB"))
            with self.subTest(frame=number):
                self.assertEqual(s.classify(frame), name)
