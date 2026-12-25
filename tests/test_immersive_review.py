import csv
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent.core.immersive_review import MissingTextLog
from agent.core.immersive_ui_labels import Label


class MissingTextLogTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "missing.csv"
        self.log = MissingTextLog(self.path)

    def rows(self):
        with self.path.open(encoding="utf-8-sig", newline="") as stream:
            return list(csv.DictReader(stream))

    def test_deduplicates_across_frames_and_restarts_preserving_first_example(self):
        first = ((220, 301, 242, 29), "あと12回でボーナス")
        self.log.record("stage283_hand", [first, first], [], [])
        self.log.record("stage283_hand", [((221, 299, 240, 30), "あと9回でボーナス")], [], [])
        restarted = MissingTextLog(self.path)
        restarted.record("stage283_hand", [first, ((224, 313, 240, 30), "あと3回でボーナス")], [], [])
        self.assertEqual(self.rows(), [
            {"text": first[1], "trans": "", "scene": "stage283_hand", "reason": "missing",
             "x": "220", "y": "301", "w": "242", "h": "29"},
        ])

    def test_omits_english_identifiers_and_announcement_art(self):
        box = (371, 260, 279, 35)
        for scene in ("announcements", "announcement_detail"):
            self.log.record(scene, [(box, "期間限定ガシャ開催中")], [], [])
        readings = [(box, word) for word in (
            "NEW!!", "COMING SOON...", "お問い合わせID:123456789", "プレイヤーID:987654321",
            "写真の並び順を変更",
        )]
        self.log.record("stage283_photos", readings, [], [])
        self.assertEqual([row["text"] for row in self.rows()], ["写真の並び順を変更"])

    def test_only_rendered_regions_are_excluded(self):
        visible = (200, 213, 152, 32)
        failed = (200, 270, 158, 32)
        unknown = (200, 335, 220, 32)
        readings = [(visible, "ステージ選択"), (failed, "レッスン開始"), (unknown, "特別ボーナス")]
        labels = [Label(visible, "选择舞台"), Label(failed, "开始课程")]
        patches = [dict(x=197, y=212, width=158, height=36)]
        self.log.record("stage283_schedule", readings, labels, patches)
        self.assertEqual({r["text"]: r["reason"] for r in self.rows()},
                         {"レッスン開始": "render", "特別ボーナス": "missing"})

    def test_busy_file_retries_on_a_later_frame_without_duplicates(self):
        readings = [((400, 330, 220, 30), "新しいヒント")]
        with patch.object(Path, "open", side_effect=PermissionError), patch("time.monotonic", return_value=10):
            self.log.record("", readings, [], [])
            self.log.record("", readings, [], [])
        self.assertEqual(self.rows(), [])
        with patch("time.monotonic", return_value=16):
            self.log.record("", [], [], [])
        self.assertEqual([r["text"] for r in self.rows()], ["新しいヒント"])

    def test_words_written_the_same_in_chinese_are_not_queued(self):
        readings = [((434, 88, 39, 20), "特殊"), ((1201, 117, 60, 31), "3倍速"), ((941, 637, 59, 36), "心得"),
                    ((742, 86, 50, 23), "手札数")]
        self.log.record("stage283_hand", readings, [], [])
        self.assertEqual([r["text"] for r in self.rows()], ["手札数"])
