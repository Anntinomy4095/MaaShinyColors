"""tools/team_screen_read.py: the team on one frame for 带书 「读取画面」. Synthetic readings only."""
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from tools import team_screen_read as tool

ROOT = Path(__file__).resolve().parents[1]


def rows(**slots):
    return {slot: {"card_id": card, "status": "accepted" if ok else "rejected"} for slot, (card, ok) in slots.items()}


class TeamScreenReadTests(unittest.TestCase):
    def test_uses_the_layout_with_the_most_cards_and_leaves_unsure_slots_out(self):
        unit = rows(P=("1040010010", True), S1=("2040020010", True), S2=("2040030010", False), S3=("2040040010", True))
        by_layout = {"unit_formation": unit, "stage283_formation": rows(P=("1040010020", True))}
        out = tool.read_team(None, read=lambda _image, _index, layout: by_layout[layout])
        self.assertEqual(out, {"status": "ok", "cards": {"P": "1040010010", "S1": "2040020010", "S3": "2040040010"}})

    def test_another_page_is_not_a_team(self):
        out = tool.read_team(None, read=lambda *_: rows(P=("1040010010", True), S1=("2040020010", True)))
        self.assertEqual(out, {"status": "no_team", "cards": {}})
        self.assertEqual(tool.read_team(None, read=lambda *_: None)["status"], "no_team")

    def test_no_card_art_and_empty_input(self):
        with mock.patch("agent.core.wing_unit_check.card_index", return_value=None):
            self.assertEqual(tool.read_team(None)["status"], "no_library")
        stdin = mock.Mock(buffer=io.BytesIO(b""))
        with mock.patch.object(tool.sys, "stdin", stdin), mock.patch("builtins.print") as printed:
            self.assertEqual(tool.main(), 2)
        self.assertEqual(json.loads(printed.call_args.args[0])["status"], "error")

    def test_host_reads_only_outside_runs_and_never_writes_the_frame(self):
        source = (ROOT / "browser_host/Ui/UiTeamScreen.cs").read_text(encoding="utf-8")
        self.assertIn("if (busy())", source)
        for write in ("File.", "FileStream", "SendMouseInput"):
            self.assertNotIn(write, source)
        form = (ROOT / "browser_host/CompositionDemoForm.cs").read_text(encoding="utf-8")
        self.assertIn("CaptureForTranslation, () => PanelRunActive)", form)   # no input frame binding, never during a run


if __name__ == "__main__":
    unittest.main()
