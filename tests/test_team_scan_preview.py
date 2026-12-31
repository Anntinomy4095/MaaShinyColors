"""Preview generated alongside S cores, without touching a player's profile."""
from __future__ import annotations

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent.core.team_cache import TeamCache, fingerprint
from agent.core.true_end.team_v2_cores import COLORS, shortlist_from_cores
from tools import auto_team_propose as atp, team_precompute
from unittest import mock
from tools import team_screen_read as tool


A = "2040020010"
A_ALT = "2040020020"
B = "2040030010"
C = "2040040010"
D = "2040050010"
E = "2040060010"
HAZUKI = "2040910010"
AKANE = "2048040010"
UNOWNED = "2040090010"
OWNED = {"p": ["1040010010"], "s": [A, A_ALT, B, C, D, E, HAZUKI, AKANE], "details": {}}
ASSUMPTIONS = {"lb4_cap": False, "p_te_eligible": False, "recognised_levels": True}
CORES = {
    "Vo": [
        {"active": [A_ALT, B, C, D], "guest": HAZUKI},
        {"active": [A, B, C, E], "guest": HAZUKI},
        {"active": [A, B, HAZUKI, UNOWNED], "guest": AKANE},
        {"active": [A, E, E, {}], "guest": UNOWNED},
    ],
    "Vi": [{"active": [D, B, C, E], "guest": A}],
}


class ScanPreviewTests(unittest.TestCase):
    def test_preview_uses_ranked_cores_distinct_idols_and_legal_held_slots(self):
        result = shortlist_from_cores(CORES, OWNED["s"])
        self.assertEqual(tuple(result), COLORS)
        self.assertEqual(result["Vo"], {"active": [B, A, C, E], "guest": [HAZUKI, AKANE]})
        self.assertEqual(result["Vi"], {"active": [D, B, C, E], "guest": [A]})
        self.assertEqual(result["Da"], {"active": [], "guest": []})

    def test_old_complete_cache_publishes_the_current_owned_preview_without_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            profile = folder / "profile.json"
            profile.write_text(json.dumps(OWNED), encoding="utf-8")
            cache = TeamCache(fingerprint("library", OWNED, ASSUMPTIONS), folder / "cache")
            cache.write_cores(CORES)
            cache.write("1040010010", "Vi", {"optimal": True})
            cache.set_progress(state="done", done=3, total=3)
            TeamCache("old-box", folder / "cache").set_progress(state="done", done=3, total=3)
            with patch("agent.core.team_index.PreparedIndex") as index, patch.object(atp, "propose") as propose:
                index.return_value.key.return_value = "library"
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(team_precompute.main(["--owned", str(profile), "--cache-root", str(cache.root)]), 0)
                propose.assert_not_called()
            status = json.loads((cache.root / "current.json").read_text(encoding="utf-8"))
            self.assertEqual(status["fingerprint"], cache.fp)
            self.assertEqual(status["owned_fingerprint"], atp.owned_fingerprint(OWNED))
            self.assertEqual(status["shortlist"], shortlist_from_cores(CORES, OWNED["s"]))
            self.assertTrue(cache.read("1040010010", "Vi")["optimal"])

    def test_the_chosen_p_team_is_stored_once_and_answers_the_request(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / "profile.json"
            option = {"ProduceP卡": "1040010010", "Produce主属性": "自动", "Produce目标": "只过季门槛"}
            profile.write_text(json.dumps({"tasks": [{"name": "AutoProduce", "option": option}]}), encoding="utf-8")
            self.assertEqual(atp.profile_request(profile), ("1040010010", "auto", "fans"))
            cache = TeamCache("box", Path(tmp) / "cache")
            found = {"engine": "team_v2", "optimal": False, "alternatives": [],
                     "proposal": {"p_card": "1040010010", "s_cards": [A, B, C, D], "guest": E}}
            with patch.object(atp, "propose", return_value=found) as propose, patch.object(atp, "load_features"):
                self.assertTrue(team_precompute.chosen_p_team(profile, OWNED, cache, CORES, {}))
                self.assertFalse(team_precompute.chosen_p_team(profile, OWNED, cache, CORES, {}))
                propose.assert_called_once()
                self.assertEqual(propose.call_args.kwargs["goal"], "fans")
            args = SimpleNamespace(p_card="1040010010", requested_p_card=None, primary="auto", quick=False,
                                   exhaustive=False, lock=[], exclude=[], goal="fans")
            self.assertEqual(atp.read_cache(cache, args)["proposal"], found["proposal"])
            args.goal = "true_end"
            self.assertIsNone(atp.read_cache(cache, args))
            args.goal, args.exclude = "fans", [E]
            self.assertIsNone(atp.read_cache(cache, args))

    def test_a_quick_result_is_replaced_only_by_a_better_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / "profile.json"
            option = {"ProduceP卡": "1040010010", "Produce主属性": "Vo"}
            profile.write_text(json.dumps({"tasks": [{"name": "AutoProduce", "option": option}]}), encoding="utf-8")

            def found(score):
                return {"engine": "team_v2", "proposal": {"p_card": "1040010010", "guest": str(score)},
                        "summary": {"ProxyTERating": score}}
            for wide, kept in ((70, 80), (90, 90)):
                cache = TeamCache(f"box{wide}", Path(tmp) / "cache")
                atp.store_result(cache, "1040010010", "Vo", "true_end", found(80))
                with patch.object(atp, "propose", return_value=found(wide)) as propose, patch.object(atp, "load_features"):
                    self.assertTrue(team_precompute.chosen_p_team(profile, OWNED, cache, CORES, {}))
                    self.assertTrue(propose.call_args.kwargs["recommender"]["thorough"])
                    self.assertFalse(team_precompute.chosen_p_team(profile, OWNED, cache, CORES, {}))
                self.assertEqual(cache.read("1040010010", "Vo")["summary"]["ProxyTERating"], kept)

    def test_no_team_is_not_stored(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = TeamCache("box", Path(tmp))
            self.assertFalse(atp.store_result(cache, "1040010010", "Vo", "true_end", {"engine": "team_v2", "proposal": None}))
            self.assertFalse(atp.store_result(cache, "auto", "Vo", "true_end", {"engine": "team_v2", "proposal": {"p_card": "1"}}))


# tools/team_screen_read.py: the team on one frame for 带书 「读取画面」. Synthetic readings only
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
