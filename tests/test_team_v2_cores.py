"""S cores, P × cores at request time, 练级提示 and the precompute cache. Invented fixtures only."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from agent.core.team_cache import TeamCache, best_entry, fingerprint, satisfies  # noqa: E402
from agent.core.team_slot_rules import identity  # noqa: E402
from agent.core.true_end.models import Ownership  # noqa: E402
from agent.core.true_end.team_v2 import search  # noqa: E402
from agent.core.true_end.team_v2_cores import merge_cores, shortlist_from_cores  # noqa: E402
from test_team_v2_constraints import AKANE, HAZUKI, P, S, box, card  # noqa: E402


class CoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards, cls.owned, cls.growth, cls.cfg = box()
        cls.first = search(cls.cards, cls.owned, P, growth=cls.growth, config=cls.cfg, exact_limit=3, exhaustive=False)
        cls.cores = cls.first["cores"]

    def run_cores(self, owned=None, p_cards=P, lock=()):
        return search(self.cards, owned or self.owned, p_cards, growth=self.growth, config=self.cfg, exact_limit=3,
                      cores=self.cores, lock=lock)

    def members(self, rec):
        return [rec["p_card"], *rec["active"], rec["guest"]]

    def test_cores_are_distinct_legal_sets_best_first(self):
        rows = self.cores["Vo"]
        self.assertTrue(rows)
        self.assertEqual([r["score"] for r in rows], sorted((r["score"] for r in rows), reverse=True))
        self.assertEqual(len({frozenset((*r["active"], r["guest"])) for r in rows}), len(rows))   # one row per five cards

    def test_prefilter_keeps_the_given_cards_and_every_idols_best(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from agent.core.true_end import team_v2

        def vector(cid, prior):
            return SimpleNamespace(feature=SimpleNamespace(card=SimpleNamespace(card_id=cid)),
                                   ur_support=cid == "b-5", priors=lambda slot: (prior,) * 7)
        rows = tuple(vector(f"{idol}-{n}", 10 * n + k) for k, idol in enumerate("abcdef") for n in range(1, 6))
        idols = {v.feature.card.card_id: v.feature.card.card_id[0] for v in rows}
        with patch.object(team_v2, "PREFILTER_PER_ROLE", 1), patch.object(team_v2, "PREFILTER_TOP", 2):
            got = {v.feature.card.card_id for v in team_v2._prefilter(rows, "active", frozenset({"a-1"}), idols)}
        self.assertEqual(got, {"a-1", "b-4", *(f"{idol}-5" for idol in "abcdef")})

    def test_rated_sets_lead_the_cores_and_are_rated_for_the_next_p(self):
        rated = [r for r in self.cores["Vo"] if "rating" in r]
        self.assertTrue(rated)
        self.assertEqual(self.cores["Vo"][:len(rated)], rated)
        self.assertEqual([r["rating"] for r in rated], sorted((r["rating"] for r in rated), reverse=True))
        best = self.first["recommendation"]
        self.assertEqual({*rated[0]["active"], rated[0]["guest"]}, {*best["active"], best["guest"]})
        # the best rated set as the only core: the request may not return anything rated below it
        only = search(self.cards, self.owned, (best["p_card"],), growth=self.growth, config=self.cfg, exact_limit=1,
                      cores={"Vo": rated[:1]})
        self.assertGreaterEqual(only["recommendation"]["goal_score"], best["goal_score"] - 1e-6)
        self.assertNotIn("proven", only["search"]["cores_used"]["Vo"])

    def test_merge_keeps_the_best_different_rated_sets_first(self):
        row = lambda ids, score, **kw: {"active": list(ids[:4]), "guest": ids[4], "score": score, "p_card": "p", **kw}  # noqa: E731
        first = [row("abcde", 9.0, rating=80.0), row("fghij", 5.0)]
        second = [row("abcdx", 8.0, rating=81.0), row("abuvw", 7.0, rating=70.0), row("fghij", 5.0)]
        got = merge_cores(first, second)
        self.assertEqual(["".join((*r["active"], r["guest"])) for r in got], ["abcdx", "abuvw", "abcde", "fghij"])
        self.assertEqual([r.get("rating") for r in got], [81.0, 70.0, None, None])

    def test_shortlist_lists_a_card_once(self):
        ids = [f"2040{n:02d}0010" for n in range(1, 9)]
        rows = [{"active": ids[:4], "guest": ids[4]}, {"active": [*ids[1:4], ids[4]], "guest": ids[0]},
                {"active": ids[:4], "guest": ids[5]}, {"active": [*ids[:3], ids[6]], "guest": ids[4]}]
        got = shortlist_from_cores({"Vo": rows}, ids)["Vo"]
        self.assertEqual(sorted(got["active"]), ids[:4])
        self.assertEqual(got["guest"], [ids[4], ids[5]])

    def test_request_with_cores_matches_the_quick_search_and_is_not_exhaustive(self):
        result = self.run_cores()
        self.assertFalse(result["search"]["optimal"])
        self.assertTrue(result["search"]["cores_used"]["Vo"]["cores"] >= 1)
        self.assertGreaterEqual(result["recommendation"]["goal_score"] + 1e-6, self.first["recommendation"]["goal_score"] - 1.0)

    def test_conflicting_slot_is_refilled_legally(self):
        rec = self.run_cores()["recommendation"]
        removed = rec["active"][0]
        owned = {k: v for k, v in self.owned.items() if k != removed}         # excluded / no longer owned
        again = self.run_cores(owned=owned)["recommendation"]
        ids = self.members(again)
        self.assertNotIn(removed, ids)
        self.assertEqual(len({identity(self.cards[k]) for k in ids}), 6)

    def test_lock_with_cores(self):
        rec = self.run_cores(lock=(AKANE,))["recommendation"]
        self.assertEqual(rec["guest"], AKANE)

    def test_training_hint_for_a_card_below_its_cap(self):
        from agent.core.true_end.models import CardData
        low = {**self.owned, "s-6": Ownership("s-6", 4, 1)}
        raw = card("s-6", idol="idol-6", mastery=60, sp=40)               # clearly the best card once levelled
        cards = {**self.cards, "s-6": raw}
        upgrades = {"s-6": (raw, Ownership("s-6", 4, 80))}
        result = search(cards, low, P, growth=self.growth, config=self.cfg, exact_limit=3, exhaustive=False,
                        upgrades=upgrades)
        self.assertTrue(result["training_hints"])
        for hint in result["training_hints"]:
            self.assertEqual(hint["card_id"], "s-6")
            self.assertGreater(hint["gain"], 0)
            self.assertIn(hint["slot"], ("S1", "S2", "S3", "S4", "guest"))
        self.assertIsNotNone(result["search"]["hint_seconds"])
        self.assertIsInstance(CardData, type)


class CacheTests(unittest.TestCase):
    def test_fingerprint_moves_with_owned_levels_and_cache_round_trip(self):
        owned = {"p": ["1040010010"], "s": ["2040020010"], "details": {"2040020010": {"level": 60, "limit_break": 3}}}
        a = fingerprint("lib", owned, {"recognised_levels": True})
        b = fingerprint("lib", {**owned, "details": {"2040020010": {"level": 70, "limit_break": 3}}},
                        {"recognised_levels": True})
        self.assertNotEqual(a, b)
        self.assertNotEqual(a, fingerprint("lib2", owned, {"recognised_levels": True}))
        with tempfile.TemporaryDirectory() as tmp:
            cache = TeamCache(a, Path(tmp))
            self.assertIsNone(cache.read_cores())
            cache.write_cores({"Vo": [{"active": ["2040020010"], "guest": "2040030010"}]})
            self.assertEqual(cache.read_cores()["Vo"][0]["guest"], "2040030010")
            self.assertIsNone(TeamCache(b, Path(tmp)).read_cores())
            self.assertTrue(cache.try_lock())
            self.assertFalse(cache.try_lock())
            cache.unlock()
            cache.set_progress(state="running", done=1, total=3)
            current = json.loads((Path(tmp) / "current.json").read_text(encoding="utf-8"))
            self.assertEqual((current["state"], current["done"], current["total"]), ("running", 1, 3))

    def test_lock_of_a_killed_precompute_does_not_refuse_the_next(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as tmp:
            cache = TeamCache("fp", Path(tmp))
            code = ("import sys,time;from pathlib import Path;from agent.core.team_cache import TeamCache;"
                    "print(TeamCache('fp', Path(sys.argv[1])).try_lock() and 'x', flush=True)")
            held = subprocess.Popen([sys.executable, "-c", code.replace("print(TeamCache('fp', Path(sys.argv[1])).try_lock()",
                                    "c=TeamCache('fp', Path(sys.argv[1]));print(c.try_lock()") + ";time.sleep(60)", tmp],
                                    cwd=ROOT, stdout=subprocess.PIPE, text=True)
            try:
                self.assertEqual(held.stdout.readline().strip(), "x")
                self.assertFalse(cache.try_lock())
            finally:
                # The venv launcher starts the real interpreter: end both, as the host does.
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(held.pid)], capture_output=True) if sys.platform == "win32" else held.kill()
                held.wait(10)
                held.stdout.close()
            self.assertTrue((Path(tmp) / "fp" / "precompute.lock").exists())
            self.assertTrue(cache.try_lock())
            cache.unlock()

    def test_cached_alternatives_must_respect_current_locks_and_exclusions(self):
        from types import SimpleNamespace
        from tools.auto_team_propose import read_cache

        main = {"p_card": "1040010010", "s_cards": ["2040020010", "2040030010", "2040040010", "2040050010"],
                "guest": "2040060010"}
        other = {**main, "guest": "2040070010"}
        args = SimpleNamespace(p_card=main["p_card"], requested_p_card=None, primary="Vo", quick=False,
                               exhaustive=False, lock=[], exclude=[], goal="true_end")
        with tempfile.TemporaryDirectory() as tmp:
            cache = TeamCache("box", Path(tmp))
            cache.write(args.p_card, args.primary, {"proposal": main, "alternatives": [{"proposal": other}], "optimal": True})
            self.assertIsNotNone(read_cache(cache, args))
            args.lock = [main["s_cards"][0]]
            self.assertIsNotNone(read_cache(cache, args))
            for lock, exclude in (([main["guest"]], []), ([], [other["guest"]])):
                with self.subTest(lock=lock, exclude=exclude):
                    args.lock, args.exclude = lock, exclude
                    self.assertIsNone(read_cache(cache, args))

    def test_best_entry_and_constraint_check(self):
        rows = [{"proposal": {"p_card": "1", "s_cards": ["a"], "guest": "g"}, "reason": "team_needs_confirmation",
                 "summary": {"ProxyTERating": 90}},
                {"proposal": {"p_card": "2", "s_cards": ["b"], "guest": "h"}, "reason": "team_needs_confirmation",
                 "summary": {"ProxyTERating": 95}},
                {"proposal": None, "reason": "auto_team_rejected", "summary": {"ProxyTERating": 99}}]
        self.assertEqual(best_entry(rows)["proposal"]["p_card"], "2")
        self.assertTrue(satisfies(rows[0], ["a"], ["x"]))
        self.assertFalse(satisfies(rows[0], ["b"], []))
        self.assertFalse(satisfies(rows[0], [], ["g"]))


if __name__ == "__main__":
    unittest.main()
