"""锁定 / 排除, the persistent recommender worker and the learn-plan hand-off. Invented fixtures only."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from agent.core import produce_config as pc, team_recommend as tr  # noqa: E402
from agent.core.card_id_map import CardIdMap  # noqa: E402
from agent.core.team_index import PreparedIndex  # noqa: E402
from agent.core.team_slot_rules import TeamConstraintError, identity  # noqa: E402
from agent.core.true_end.growth import GrowthConfig  # noqa: E402
from agent.core.true_end.models import Ownership  # noqa: E402
from agent.core.true_end.optimizer import SearchConfig  # noqa: E402
from agent.core.true_end.team_v2 import search  # noqa: E402
from true_end_fixtures import card, growth_input  # noqa: E402

HAZUKI = "2040910020"
AKANE = "2048040010"
P = ("p-a", "p-b")
S = tuple(f"s-{i}" for i in range(7))


def box():
    cards = {cid: card(cid, kind="P", idol=f"idol-p{i}") for i, cid in enumerate(P)}
    cards.update({cid: card(cid, idol=f"idol-{i}", mastery=4 + 3 * i, sp=4 + 2 * i) for i, cid in enumerate(S)})
    cards["s-twin"] = card("s-twin", idol="idol-6", mastery=2)          # same idol as s-6
    cards[HAZUKI] = card(HAZUKI, idol="七草はづき", multiplier=20)
    cards[AKANE] = card(AKANE, idol="黒川あかね", multiplier=15)
    owned = {k: Ownership(k, 4, 80) for k in cards}
    growth = GrowthConfig.from_dict(growth_input())
    cfg = SearchConfig(strategies=("VO",), candidate_per_role=3, evaluate_top=3, sensitivity=False)
    return cards, owned, growth, cfg


class LockTests(unittest.TestCase):
    def test_ur_limit_applies_to_every_result_and_lock_in_both_searches(self):
        from dataclasses import replace
        cards, own, growth, cfg = box()
        ur = {"s-6", "s-5", HAZUKI}
        for k in (*ur, "p-a"):
            cards[k] = replace(cards[k], rarity="UR")
        for exhaustive in (False, True):
            result = search(cards, own, ("p-a",), growth=growth, config=cfg, goal="fans",
                            exact_limit=3, exhaustive=exhaustive, lock=(HAZUKI,))
            for rec in (result["recommendation"], *result["alternatives"]):
                self.assertEqual(self.members(rec) & ur, {HAZUKI})
                self.assertEqual(rec["guest"], HAZUKI)
        with self.assertRaises(TeamConstraintError) as caught:
            search(cards, own, P, growth=growth, config=cfg, lock=("s-6", HAZUKI))
        self.assertEqual(caught.exception.code, "lock_ur_conflict")

    @classmethod
    def setUpClass(cls):
        cls.cards, cls.owned, cls.growth, cls.cfg = box()

    def run_search(self, lock=(), owned=None, p_cards=P, explain=False):
        return search(self.cards, owned or self.owned, p_cards, growth=self.growth, config=self.cfg, exact_limit=3,
                      lock=tuple(lock), explain=explain)

    def members(self, rec):
        return {rec["p_card"], *rec["active"], rec["guest"]}

    def test_locked_s_card_is_in_every_team_and_alternative(self):
        free = self.members(self.run_search()["recommendation"])
        outside = next(k for k in S if k not in free)          # a card the free search did not choose
        result = self.run_search(lock=(outside,), explain=True)
        for rec in (result["recommendation"], *result["alternatives"]):
            self.assertIn(outside, self.members(rec))
            self.assertEqual(len({identity(self.cards[k]) for k in self.members(rec)}), 6)
        for alt in result["explanation"]["alternatives"]:
            team = alt["team"]
            self.assertIn(outside, [team["p_card"], *team["active"], team["guest"]])

    def test_locked_p_is_the_only_p(self):
        result = self.run_search(lock=("p-b",))
        self.assertEqual(result["recommendation"]["p_card"], "p-b")

    def test_guest_only_lock_becomes_the_guest(self):
        rec = self.run_search(lock=(HAZUKI, "s-0"))["recommendation"]
        self.assertEqual(rec["guest"], HAZUKI)
        self.assertIn("s-0", rec["active"])
        rec = self.run_search(lock=(AKANE,))["recommendation"]
        self.assertEqual(rec["guest"], AKANE)

    def test_illegal_locks_raise_codes(self):
        for lock, code in (((HAZUKI, AKANE), "lock_guest_conflict"), (("s-6", "s-twin"), "lock_same_idol"),
                           (("p-a", "p-b"), "lock_two_p"), (("missing",), "lock_not_usable"),
                           (S[:6], "lock_too_many")):
            with self.subTest(code=code), self.assertRaises(TeamConstraintError) as caught:
                self.run_search(lock=lock)
            self.assertEqual(caught.exception.code, code)

    def test_excluded_cards_never_appear(self):
        owned = {k: v for k, v in self.owned.items() if k not in ("s-6", HAZUKI)}
        rec = self.run_search(owned=owned)["recommendation"]
        self.assertFalse({"s-6", HAZUKI} & self.members(rec))


class ExhaustiveTests(unittest.TestCase):
    """Under the strict order (score, margin, SP, raw hand, card ids) the branch-and-bound pick equals brute force over
    every legal team, every bound component is admissible, and repeated / reordered runs give the same answer."""

    def brute_force(self, cards, owned, growth, goal="fans"):
        from itertools import combinations
        from agent.core.team_slot_rules import eligible
        from agent.core.true_end.models import extract_card_features
        from agent.core.true_end.team_v2_exact import TeamBound, _Bound, _Suffix, _as_dict, card_bound
        from agent.core.true_end.team_v2_features import (compile_card, compile_route, order_key, score_team,
                                                           tie_measures)
        route = compile_route(growth, "Vo", goal=goal)
        vec = {k: compile_card(extract_card_features(c, owned[k], require_te=False), "Vo", growth)
               for k, c in cards.items()}
        rows = []
        for pk in P:
            for guest in [k for k in cards if k not in P and eligible(cards[k], "guest")]:
                pool = [k for k in cards if k not in P and k != guest and eligible(cards[k], "active")]
                for four in combinations(pool, 4):
                    ids = [pk, *four, guest]
                    if len({identity(cards[k]) for k in ids}) != 6:
                        continue
                    team = tuple(sorted(four))
                    score = score_team(vec[pk], tuple(vec[k] for k in team), vec[guest], route)
                    key = (pk, "Vo", team, guest)
                    rows.append((order_key(score.score, score, key), key))
                    bound = TeamBound(vec[pk], route, {})
                    gb = _Bound(**{**_as_dict(card_bound(vec[guest], route, vec[pk])), "own": 0.0, "own_combat": 0.0})
                    ub = bound(tuple(card_bound(vec[k], route, vec[pk]) for k in team), gb, _Suffix([]), 0, 0, 0)
                    for upper, actual in zip(ub, (score.score, *tie_measures(score))):
                        self.assertGreaterEqual(upper + 1e-6, actual)
        return sorted(rows)

    def test_exhaustive_matches_brute_force_under_the_strict_order(self):
        cards, owned, growth, cfg = box()
        result = search(cards, owned, P, growth=growth, config=cfg, exact_limit=3, goal="fans", exhaustive=True)
        self.assertTrue(result["search"]["optimal"])
        best = self.brute_force(cards, owned, growth)[0][1]
        rec = result["recommendation"]
        self.assertEqual((rec["p_card"], tuple(sorted(rec["active"])), rec["guest"]), (best[0], best[2], best[3]))

    def test_deterministic_across_runs_and_input_order(self):
        cards, owned, growth, cfg = box()
        first = search(cards, owned, P, growth=growth, config=cfg, exact_limit=3, goal="fans", exhaustive=True)
        again = search(dict(reversed(list(cards.items()))), dict(reversed(list(owned.items()))), tuple(reversed(P)),
                       growth=growth, config=cfg, exact_limit=3, goal="fans", exhaustive=True)
        quick = search(cards, owned, P, growth=growth, config=cfg, exact_limit=3, goal="fans", exhaustive=False)
        pick = lambda r: (r["recommendation"]["p_card"], tuple(sorted(r["recommendation"]["active"])),  # noqa: E731
                          r["recommendation"]["guest"])
        self.assertEqual(pick(first), pick(again))
        self.assertEqual([pick({"recommendation": a}) for a in first["alternatives"]],
                         [pick({"recommendation": a}) for a in again["alternatives"]])
        self.assertEqual(pick(quick), pick(first))          # this small box: the quick search already finds it


class ConstraintRequestTests(unittest.TestCase):
    def test_ur_locks_and_manual_guest(self):
        ur = ("2050070010", "2050170010")
        self.assertEqual(tr.constraint_problem({"s": list(ur)}, ur, ())["code"], "lock_ur_conflict")
        team = {**pc.DEFAULT_TEAM, "p_card": "1050010010", "s_cards": [ur[0], None, None, None]}
        self.assertEqual(pc.validate_team(team), team)
        with self.assertRaisesRegex(ValueError, "UR"):
            pc.validate_team({**team, "guest": ur[1]})

    OWNED = {"p": ["1040010010"], "s": ["2040020010", "2040030010", HAZUKI, AKANE, "2040020020"]}

    def test_id_level_codes(self):
        cases = ((("2040020010",), ("2040020010",), None, "lock_excluded"),
                 (("2040990010",), (), None, "lock_not_owned"),
                 (("2040020010", "2040020020"), (), None, "lock_same_idol"),
                 ((HAZUKI, AKANE), (), None, "lock_guest_conflict"),
                 (("1040010010",), (), "1040050010", "lock_p_mismatch"),
                 ((), ("1040010010",), "1040010010", "exclude_selected_p"))
        owned = {**self.OWNED, "p": ["1040010010", "1040050010"]}
        for lock, exclude, p_card, code in cases:
            with self.subTest(code=code):
                self.assertEqual(tr.constraint_problem(owned, lock, exclude, p_card)["code"], code)
        self.assertIsNone(tr.constraint_problem(owned, ("2040020010", HAZUKI), ("2040030010",), "auto"))

    def test_recommend_never_falls_back_with_constraints(self):
        out = tr.recommend(self.OWNED, "Vo", cards={}, id_map=CardIdMap(), settings={}, lock=["2040020010"])
        self.assertEqual(out["status"], "constraint_invalid")
        self.assertEqual(out["constraint_error"]["code"], "no_team_with_constraints")
        self.assertEqual(out["engine"], tr.ENGINE_V2)
        bad = tr.recommend(self.OWNED, "Vo", cards={}, id_map=CardIdMap(), settings={}, lock=[HAZUKI, AKANE])
        self.assertEqual(bad["constraint_error"]["code"], "lock_guest_conflict")

    def test_cli_refuses_with_an_error_line_and_writes_nothing(self):
        from tools import auto_team_propose as atp
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / "profile.json"
            profile.write_text(json.dumps({"prefs": {"owned_cards": self.OWNED}}), encoding="utf-8")
            target = Path(tmp) / "team-proposal.js"
            from contextlib import redirect_stdout
            from io import StringIO
            buffer = StringIO()
            with redirect_stdout(buffer):
                code = atp.main(["--owned", str(profile), "--p-card", "auto", "--primary", "auto",
                                 "--lock", f"{HAZUKI},{AKANE}"], out_file=target)
            self.assertEqual(code, 3)
            self.assertFalse(target.exists())
            line = json.loads(buffer.getvalue().strip().splitlines()[-1])
            self.assertEqual(line, {"error": "lock_guest_conflict", "cards": [HAZUKI, AKANE]})
        with self.assertRaises(SystemExit):
            atp.build_parser().parse_args(["--owned", "x", "--lock", "123"])

    def test_protocol_declares_lock_and_exclude(self):
        protocol = json.loads((ROOT / "ui" / "protocol.json").read_text(encoding="utf-8"))
        props = protocol["commands"]["team.propose"]["params"]["properties"]
        for key in ("lock", "exclude"):
            self.assertEqual(props[key]["items"]["pattern"], "^[12][0-9]{9}$")
            self.assertEqual(props[key]["maxItems"], 12)
        self.assertIn('"lock"', (ROOT / "browser_host" / "Ui" / "UiMessageRouter.cs").read_text(encoding="utf-8"))


class IndexTests(unittest.TestCase):
    def test_prepared_index_caches_and_rebuilds_on_file_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "shinycolorsdb"
            snap = root / "snapshot-1"
            snap.mkdir(parents=True)
            (snap / "manifest.json").write_text(json.dumps({"generated_at": "1", "entries": []}), encoding="utf-8")
            converted = snap / "converted-cards.json"
            converted.write_text(json.dumps({"cards": []}), encoding="utf-8")
            index = PreparedIndex(root=root, legacy=(), map_path=Path(tmp) / "map.json",
                                  settings_path=Path(tmp) / "settings.json")
            first = index.prepare()
            self.assertTrue(first["rebuilt"])
            self.assertFalse(index.prepare()["rebuilt"])
            self.assertEqual(index.texts(["2040010010"]), {})
            self.assertEqual(index.stats["builds"], 1)
            stamp = converted.stat().st_mtime_ns + 5_000_000_000
            converted.write_text(json.dumps({"cards": [], "x": 1}), encoding="utf-8")
            os.utime(converted, ns=(stamp, stamp))
            self.assertTrue(index.prepare()["rebuilt"])
            (Path(tmp) / "settings.json").write_text("{}", encoding="utf-8")
            self.assertTrue(index.prepare()["rebuilt"])           # a new settings file is a new key
            self.assertEqual(index.stats["builds"], 3)

    def test_index_key_carries_rules_and_model_versions(self):
        from agent.core import team_index, team_slot_rules
        from agent.core.true_end import team_v2
        self.assertIn(team_slot_rules.RULES_VERSION, team_index.INDEX_VERSION)
        self.assertIn(team_v2.MODEL_VERSION, team_index.INDEX_VERSION)


class WorkerTests(unittest.TestCase):
    def test_worker_answers_each_request_and_detects_stale_code(self):
        from tools import team_propose_worker as tpw
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": str(ROOT)}
            proc = subprocess.Popen([sys.executable, str(ROOT / "tools" / "team_propose_worker.py"), "--data-root", tmp],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                    encoding="utf-8", env=env, cwd=str(ROOT))
            try:
                out, _ = proc.communicate("\n".join([
                    json.dumps({"id": 1, "argv": ["--bogus"]}),
                    json.dumps({"id": 2, "argv": ["--owned", "x", "--data-root", tmp]}),
                    "not json"]) + "\n", timeout=120)
            finally:
                proc.kill()
            lines = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
            self.assertTrue(lines[0]["worker_ready"])
            done = [line for line in lines if "worker_done" in line]
            self.assertEqual([(d["worker_done"], d["exit"]) for d in done], [(1, 2), (2, 2), (None, 2)])
            sig = {str(Path(tmp) / "gone.py"): (1, 1)}
            self.assertTrue(tpw.code_changed(sig))
            self.assertFalse(tpw.code_changed({}))


class LearnPlanRunConfigTests(unittest.TestCase):
    PLAN = [{"order": 1, "card_id": "2040020010", "slot": "active", "panel_id": "live", "kind": "live_skill",
             "name": "X", "skill_identity": "x:1", "sp": 30, "target": True, "week_by": 22}]
    TEAM = {"p_card": "1040010010", "s_cards": ["2040020010", "2040030010", "2040040010", "2040050010"],
            "guest": "2040060010"}

    def proposal(self, **team):
        main = {**self.TEAM, **team}
        return {"version": 2, "engine": "team_v2", "proposal": {"mode": "manual", **main}, "learn_plan": self.PLAN}

    def test_adopted_main_team_gets_the_plan(self):
        from tools import ui_wing
        team = {**self.TEAM, "s_cards": list(reversed(self.TEAM["s_cards"]))}
        self.assertEqual(ui_wing.adopted_learn_plan(self.proposal(), team), self.PLAN)
        self.assertEqual(ui_wing.adopted_learn_plan(self.proposal(guest="2040070010"), team), [])
        self.assertEqual(ui_wing.adopted_learn_plan({**self.proposal(), "version": 1}, team), [])
        self.assertEqual(ui_wing.adopted_learn_plan(None, team), [])

    def test_plan_reaches_the_sp_params_only_when_present(self):
        data = pc.default_config("true_end")
        self.assertNotIn("learn_plan", pc.wing_params(pc.ProduceConfig.from_dict(data))["sp"])
        data["manual"]["learn_plan"] = self.PLAN
        sp = pc.wing_params(pc.ProduceConfig.from_dict(data))["sp"]
        self.assertEqual(sp["learn_plan"][0]["skill_identity"], "x:1")
        data["manual"]["learn_plan"] = [{"panel_id": 3}]
        with self.assertRaises(ValueError):
            pc.ProduceConfig.from_dict(data)

    def test_wing_run_config_writes_the_plan_for_the_adopted_team(self):
        source = (ROOT / "tools" / "ui_wing.py").read_text(encoding="utf-8")
        self.assertIn('data["manual"] = {**data["manual"], "learn_plan": learn_plan}', source)
        self.assertIn('"learn_plan": len(learn_plan)', source)


class SlotRuleTests(unittest.TestCase):
    def test_ui_guest_only_list_matches_python(self):
        from agent.core import team_slot_rules as rules
        text = (ROOT / "ui" / "components" / "team-picker.js").read_text(encoding="utf-8")
        ui = set(json.loads(text.split("GUEST_ONLY_IDOLS = Object.freeze(", 1)[1].split(")", 1)[0]))
        self.assertEqual({str(int(n)) for n in ui}, set(rules._GUEST_ONLY))

    @unittest.skipUnless(__import__("shutil").which("node"), "node not installed")
    def test_picker_disables_guest_only_and_same_idol(self):
        script = ("const T = await import('./ui/components/team-picker.js');"
                  "const used = { '2040020010': 'S1' };"
                  "console.log(JSON.stringify({"
                  " activeHazuki: T.slotBlock('2040910020', 'active', {})?.lock,"
                  " guestHazuki: T.slotBlock('2040910020', 'guest', {}),"
                  " pAkane: T.slotBlock('2048040010', 'p', {})?.lock,"
                  " sameIdol: T.slotBlock('2040020020', 'guest', used)?.lock,"
                  " same: T.slotBlock('2040020010', 'active', used)?.lock,"
                  " urGuest: T.slotBlock('2050030010', 'guest', {'2050020010':'S1'})?.lock,"
                  " urActive: T.slotBlock('2050030010', 'active', {'2050020010':'Guest'})?.lock,"
                  " urWithP: T.slotBlock('2050030010', 'active', {'1050020010':'P'}),"
                  " free: T.slotBlock('2040030010', 'active', used) }));")
        out = subprocess.run(["node", "--input-type=module", "-e", script], cwd=str(ROOT), capture_output=True,
                             text=True, encoding="utf-8", timeout=60)
        data = json.loads(out.stdout.strip().splitlines()[-1])
        self.assertEqual(data, {"activeHazuki": "仅 Guest", "guestHazuki": None, "pAkane": "仅 Guest",
                                "sameIdol": "同一偶像", "same": "已在编队", "free": None,
                                "urGuest": "UR 已满", "urActive": "UR 已满", "urWithP": None})

    def test_observed_team_rule_hint(self):
        from agent.core.wing_nav import observed_team_rule_problems
        team = {"P": "1040010010", "S": [HAZUKI, "2040020010", "2040030010", "2040040010"], "guest": "2040010020"}
        problems = observed_team_rule_problems(team)
        self.assertIn("team_S1_guest_only", problems)
        self.assertTrue(any(p.startswith("team_duplicate_idol") for p in problems))
        self.assertEqual(observed_team_rule_problems(None), [])

    def test_team_profile_flags_a_guest_only_starter(self):
        from agent.core.wing_team_profile import build_team_profile
        cards = {HAZUKI: card(HAZUKI, idol="七草はづき"), "2040020010": card("2040020010", idol="idol-2"),
                 "2040030010": card("2040030010", idol="idol-3"), "2040040010": card("2040040010", idol="idol-4"),
                 "2040050010": card("2040050010", idol="idol-5"), "1040010010": card("1040010010", kind="P", idol="idol-1")}
        details = {k: {"level": 80, "limit_break": 4} for k in cards}
        team = {"p_card": "1040010010", "s_cards": [HAZUKI, "2040020010", "2040030010", "2040040010"], "guest": "2040050010"}
        built = build_team_profile(team, {"p": ["1040010010"], "s": list(cards)[:-1], "details": details},
                                   cards={}, id_map=CardIdMap(), library=cards)
        self.assertTrue(any("team:guest_only_active" in u for u in built.unknowns), built.unknowns)


if __name__ == "__main__":
    unittest.main()
