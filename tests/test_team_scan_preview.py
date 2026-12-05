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


if __name__ == "__main__":
    unittest.main()
