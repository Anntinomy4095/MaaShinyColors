import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import collect_missing_text as collector  # noqa: E402
from PIL import Image  # noqa: E402

from agent.core.immersive_review import candidate_rows  # noqa: E402


class CandidateRowsTests(unittest.TestCase):
    def test_keeps_only_untranslated_japanese(self):
        class Label:
            box = (10, 10, 100, 20)
        readings = [((10, 10, 100, 20), "ミッション"), ((10, 50, 100, 20), "スキル"), ((10, 90, 100, 20), "OK"),
                    ((10, 130, 100, 20), "ユーザーID:12345")]
        rows = candidate_rows("home", readings, [Label()], painted=[(10, 10, 100, 20)])
        self.assertEqual([row[1][0] for row in rows], ["スキル"])
        self.assertEqual(rows[0][1][3], "missing")

    def test_skips_announcements(self):
        self.assertEqual(candidate_rows("announcements", [((0, 0, 50, 20), "スキル")], [], []), [])


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.saved = collector.REVIEW, collector.CACHE, collector.OUTPUT
        collector.REVIEW = base
        collector.CACHE = base / "cache.jsonl"
        collector.OUTPUT = base / "out.csv"
        self.base = base

    def tearDown(self):
        collector.REVIEW, collector.CACHE, collector.OUTPUT = self.saved
        self.temp.cleanup()

    def test_signature_groups_repeats_and_skips_other_sizes(self):
        for name, size, shade in (("a.png", (1280, 720), 40), ("b.png", (1280, 720), 40), ("c.png", (640, 360), 40),
                                  ("d.png", (1280, 720), 200)):
            Image.new("RGB", size, (shade, shade, shade)).save(self.base / name)
        keys = {Path(path).name: key for path, key in map(collector.signature, sorted(self.base.glob("*.png")))}
        self.assertEqual(keys["a.png"], keys["b.png"])
        self.assertIsNone(keys["c.png"])
        self.assertNotEqual(keys["a.png"], keys["d.png"])

    def test_skips_asset_folders(self):
        (self.base / "game-assets").mkdir()
        Image.new("RGB", (1280, 720)).save(self.base / "game-assets" / "card.png")
        Image.new("RGB", (1280, 720)).save(self.base / "shot.png")
        self.assertEqual([path.name for path in collector.screenshots([self.base])], ["shot.png"])

    def test_report_ranks_by_distinct_screens_and_keeps_translations(self):
        def row(text, scene):
            return [text, text, "", scene, "missing", 1, 2, 3, 4]
        done = {"k1": {"key": "k1", "path": str(ROOT / "a.png"), "rows": [row("スキル", "home"), row("履歴", "home")]},
                "k2": {"key": "k2", "path": str(ROOT / "b.png"), "rows": [row("スキル", "mission")]}}
        groups = {"k1": ["a.png"], "k2": ["b.png", "c.png", "d.png"]}
        self.assertEqual(collector.write_report(groups, done), 2)
        with collector.OUTPUT.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([r["text"] for r in rows], ["スキル", "履歴"])
        self.assertEqual((rows[0]["frames"], rows[0]["shots"]), ("2", "4"))
        self.assertIn("home:1", rows[0]["scenes"])
        # A filled-in translation survives the next report.
        rows[0]["trans"] = "技能"
        with collector.OUTPUT.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, collector.HEADER)
            writer.writeheader()
            writer.writerows(rows)
        collector.write_report(groups, done)
        with collector.OUTPUT.open(encoding="utf-8-sig", newline="") as stream:
            self.assertEqual(next(csv.DictReader(stream))["trans"], "技能")

    def test_cache_resumes(self):
        collector.CACHE.write_text(json.dumps({"key": "k1", "path": "a.png", "rows": []}) + "\nnot json\n", encoding="utf-8")
        self.assertEqual(list(collector.load_cache()), ["k1"])


if __name__ == "__main__":
    unittest.main()
