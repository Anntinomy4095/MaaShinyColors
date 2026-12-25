"""Regression coverage for the 283 team plan boundary. No game input or account files."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent.core import stage283_auto as auto, stage283_exec as ex
from agent.core import stage283_team as team, stage283_team_observations as evidence
from tools import ui_engine


P = "1040010010"
SS = ["2040020010", "2040030010", "2040040010", "2040050010"]
OWNED = {"p": [P], "s": SS, "details": {cid: {"level": 65, "limit_break": 1} for cid in [P, *SS]}}


class ObservationTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.path = Path(td.name) / "observations.json"
        self.cards = {slot: {"status": "accepted", "card_id": cid}
                      for slot, cid in zip(team.SLOTS, [P, *SS])}
        bonus = {"Vo": 4, "Da": 5, "Vi": 10}
        self.unit = {"p_bonus": bonus, "total_bonus": {k: v * 5 for k, v in bonus.items()},
                     "slots": {pos: {"bonus": bonus, "tag": tag}
                               for pos, tag in zip("SLON", ["メンタル", "経験", "+センス", "変更"])}}

    def test_bind_by_slot_then_use_for_ranking(self):
        evidence.remember(OWNED, evidence.snapshot(self.cards, self.unit, 2), self.path)
        tags, bonuses = evidence.observed_for(OWNED, self.path)
        self.assertEqual([tags[c] for c in SS], ["メンタル", "経験", "+センス", "変更"])
        cards = {cid: {"kind": "P" if cid == P else "S", "idol": cid[3:6],
                       "rarity": "P_SSR" if cid == P else "S_SSR"} for cid in [P, *SS]}
        result = team.prepare(OWNED, cards=cards, specialties={}, bonuses=bonuses, skill_tags=tags)
        self.assertEqual(result["ranking_basis"], "measured_bonus")
        self.assertEqual((result["main_attr"], result["total_bonus"]["Vi"]), ("Vi", 50))
        changed = {**OWNED, "details": {**OWNED["details"], SS[0]: {"level": 70, "limit_break": 1}}}
        tags, bonuses = evidence.observed_for(changed, self.path)
        self.assertNotIn(SS[0], tags)
        self.assertNotIn(SS[0], bonuses)
        self.assertIn(SS[1], tags)

    def test_reject_mixed_unread_and_conflicting_observations(self):
        self.assertIsNone(evidence.snapshot(self.cards, self.unit, None))
        self.assertIsNone(evidence.snapshot(dict(self.cards, S1={"status": "unread"}), self.unit, 1))
        self.assertIsNone(evidence.snapshot(dict(self.cards, S1=self.cards["S2"]), self.unit, 1))
        self.assertIsNone(evidence.snapshot(self.cards, {**self.unit, "total_bonus": {}}, 1))
        self.path.write_text("broken", encoding="utf-8")
        self.assertEqual(evidence.observed_for(OWNED, self.path), ({}, {}))
        evidence.remember(OWNED, evidence.snapshot(self.cards, self.unit, 1), self.path)
        self.unit["slots"]["S"]["tag"] = "変更"
        evidence.remember(OWNED, evidence.snapshot(self.cards, self.unit, 2), self.path)
        tags, bonuses = evidence.observed_for(OWNED, self.path)
        self.assertNotIn(SS[0], tags)
        self.assertIn(SS[0], bonuses)

    def test_cards_the_game_does_not_list_leave_the_recommendation(self):
        path = self.path.with_name("unlisted.json")
        spare = "2040060010"
        owned = {**OWNED, "s": [*SS, spare]}
        cards = {cid: {"kind": cid[:1] == "1" and "P" or "S", "idol": cid[3:6],
                       "rarity": "P_SSR" if cid == P else "S_SSR"} for cid in [P, *SS, spare]}
        before = team.prepare(owned, cards=cards, specialties={})
        self.assertEqual(evidence.unlisted(path), set())
        # The unit's own card is behind its badge; a card outside the inventory proves nothing.
        missing = evidence.remember_listing(owned, "support", [*SS[2:], spare, "2040990010"], [SS[1]], path)
        self.assertEqual(missing, [SS[0]])
        after = team.prepare(owned, cards=cards, specialties={}, unlisted=evidence.unlisted(path))
        self.assertIn(SS[0], before["s_cards"])
        self.assertEqual((after["status"], sorted(after["s_cards"])), ("ok", [*SS[1:], spare]))
        self.assertEqual(after["excluded"][SS[0]], "not_in_283_list")
        self.assertNotEqual(before["version"], after["version"])
        evidence.remember_listing(owned, "produce", [], [], path)
        self.assertEqual(evidence.unlisted(path), {SS[0], P})
        evidence.remember_listing(owned, "support", owned["s"], [], path)     # listed again
        self.assertEqual(evidence.unlisted(path), {P})


class BindingTests(unittest.TestCase):
    def test_charge_of_the_chosen_role_decides_between_equal_cards(self):
        extra = "2040060010"
        supports = [*SS, extra]
        cards = {cid: {"kind": "P" if cid == P else "S", "idol": cid[3:6],
                       "rarity": "P_SSR" if cid == P else "S_SSR"} for cid in [P, *supports]}
        tags = {cid: "変更" for cid in supports}
        details = {cid: dict(tag="変更", amount=1, condition="flush", threshold=8, timing="発動時")
                   for cid in supports}
        def recommend(role):
            return team.prepare({"p": [P], "s": supports}, cards=cards, specialties={},
                                skill_tags=tags, skill_details=details, role_target=role)
        first = recommend("full_house")
        self.assertFalse(first["team"]["charge_matches"])
        details[extra]["condition"] = "full_house"
        self.assertNotIn(extra, recommend("auto")["s_cards"])
        matched = recommend("full_house")
        self.assertEqual(matched["team"]["charge_matches"], [extra])
        self.assertNotEqual(first["version"], matched["version"])
        del details[SS[0]]
        self.assertIn(extra, recommend("full_house")["s_cards"])      # an unread card does not hide the match

    def test_learning_between_runs_cannot_substitute_members(self):
        roster = [P, *SS]
        profile = {"owned_cards": OWNED, "stage283_auto": {"team": "auto", "team_version": "old",
                                                          "team_members": roster}}
        for supports in (SS[::-1], [*SS[1:], "2040060010"]):
            with patch.object(team, "prepare", return_value={"version": "new", "status": "ok",
                                                            "p_card": P, "s_cards": supports}):
                cfg = ui_engine.stage283_run_config(profile, previous_team=roster)
                opt = cfg["tasks"][0]["option"]
                self.assertEqual(opt["team_version"], "new")
                self.assertCountEqual(opt["team_members"], roster)
                self.assertTrue(opt["allow_team_edit"])
                self.assertEqual(cfg["allow_spend"], [])

    def test_resume_without_candidates_and_no_unverified_start(self):
        x = ex.Stage283Executor(input_enabled=False, clock=lambda: 0)
        x.options = ex.options_of({"team_source": "auto", "allow_team_edit": True})
        state = {"screen": "popup", "targets": {"page": "popup", "title": "プロデュース再開",
                                                "buttons": {"resume": [100, 100, 64, 30]}}}
        self.assertIsNone(x._team_edit_step(None, state))
        self.assertEqual(auto.plan_popup(state, x.options, x.memory)["action"], "resume_produce")
        for action in ("decide_unit", "choose_route", "decide_route", "start_produce"):
            slot = ex.BY_ACTION[action][0]
            decision = {"action": action, "targets": [slot.rect]}
            result = x._gate_act({}, decision, x.memory, 0)
            self.assertEqual((result[0], result[2]["reason"]), ("pause", "team_edit_unverified"))
