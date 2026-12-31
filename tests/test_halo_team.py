"""say "Halo" 推荐编队 (agent/core/halo_team.py, 2026-12-25) and its way into the run. Invented cards only."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from agent.core import halo_team as ht
from tools import auto_team_propose as atp, ui_wing
from tools import halo_samples as hs

P = "1040010010"
LEVELS = {"0": 60, "4": 80}


def sid(idol, n=1):
    return f"2040{idol:02d}00{n}0"


def skill(name, kind, **levels):
    return {"id": name, "kind": kind, "levels": {k[1:]: v for k, v in levels.items()}}


BEST = skill("ベストアドバイスマスタリー＋＋", "unmodeled_lesson_card_drop_rate_up", l70=4.0, l80=12.0)
STAMINA = skill("体力サポート", "stamina_support", l55=2.0, l75=8.0)
WORK = skill("お仕事アドバイスマスタリー", "unmodeled_lesson_card_drop_rate_up", l5=2.0)
SP = skill("ボーカルマスタリーSP", "mastery_sp", l5=5.0)


def card(kind="S", skills=()):
    return {"kind": kind, "rarity": f"{kind}_SSR", "max_levels": LEVELS, "support_skills": list(skills)}


HAZUKI, HAZUKI_PLAIN = sid(91), sid(91, 2)
CARDS = {P: card("P"), HAZUKI: card(skills=[BEST]), HAZUKI_PLAIN: card(skills=[SP]),
         sid(2): card(skills=[STAMINA]), sid(3): card(skills=[STAMINA, SP]), sid(4): card(skills=[WORK]),
         sid(5): card(skills=[WORK, SP]), sid(6): card(skills=[SP]), sid(7): card(), sid(1): card(skills=[STAMINA])}


def owned(*ids, level=80):
    return {"p": [P], "s": list(ids), "details": {k: {"level": level, "limit_break": 4} for k in ids}}


ALL = [k for k in CARDS if k != P]


class ChooseTests(unittest.TestCase):
    def test_ur_slots_reserved_for_locked_card_before_choosing_guest(self):
        lib = {**CARDS, HAZUKI: {**CARDS[HAZUKI], "rarity": "S_UR"}, sid(2): {**CARDS[sid(2)], "rarity": "S_UR"}}
        inventory = owned(HAZUKI, *(sid(n) for n in range(2, 8)))
        result = ht.choose(inventory, lib, P, lock=[sid(2)])["proposal"]
        self.assertNotIn(HAZUKI, [*result["s_cards"], result["guest"]])
        self.assertIn(sid(2), [*result["s_cards"], result["guest"]])
        self.assertIsNone(ht.choose(inventory, lib, P, lock=[sid(2), HAZUKI]))

    def test_best_advice_guest_then_stamina_then_missing_advice(self):
        got = ht.choose(owned(*ALL), CARDS, P)
        team = got["proposal"]
        self.assertEqual(team["guest"], HAZUKI)
        self.assertEqual(team["s_cards"][:3], [sid(3), sid(2), sid(5)])      # stamina, then one 工作建议 card
        self.assertNotIn(sid(1), team["s_cards"])                             # the P card's idol
        self.assertEqual(got["card_tags"][HAZUKI], ["最佳建议"])
        self.assertEqual(got["card_tags"][sid(5)], ["工作建议"])

    def test_a_locked_skill_does_not_count_at_a_low_level(self):
        own = owned(*ALL)
        own["details"][HAZUKI] = {"level": 60, "limit_break": 0}             # ベストアドバイス opens at Lv70
        team = ht.choose(own, CARDS, P)["proposal"]
        self.assertNotIn(HAZUKI, [*team["s_cards"], team["guest"]])

    def test_support_character_never_takes_a_starter_slot(self):
        ids = [HAZUKI_PLAIN, *(sid(n) for n in (2, 3, 4, 5))]
        self.assertEqual(ht.choose(owned(*ids), CARDS, P)["proposal"]["guest"], HAZUKI_PLAIN)
        self.assertIsNone(ht.choose(owned(*ids[:4]), CARDS, P))

    def test_lock_and_exclude(self):
        team = ht.choose(owned(*ALL), CARDS, P, lock=(sid(7),), exclude=(HAZUKI,))["proposal"]
        self.assertIn(sid(7), team["s_cards"])
        self.assertNotIn(HAZUKI, team.values())
        self.assertEqual(ht.choose(owned(*ALL), CARDS, P, lock=(HAZUKI_PLAIN,))["proposal"]["guest"], HAZUKI_PLAIN)
        self.assertIsNone(ht.choose(owned(*ALL), CARDS, P, lock=(sid(9),)))


class RunTests(unittest.TestCase):
    TEAM = {"p_card": P, "s_cards": [sid(2), sid(3), sid(4), sid(6)], "guest": sid(7)}

    def test_shown_team_is_used_only_for_the_same_p_and_owned_cards(self):
        shown = {"p_card": P, "s_cards": [sid(3), sid(4), sid(5), sid(6)], "guest": sid(2)}
        proposal = {"proposal": self.TEAM, "halo": {"proposal": shown}}
        pick = lambda prop, own: ui_wing.halo_recommended_team(self.TEAM, prop, own, CARDS)  # noqa: E731
        self.assertEqual(pick(proposal, owned(*ALL)), shown)
        computed = ht.choose(owned(*ALL), CARDS, P)["proposal"]
        self.assertEqual(pick(None, owned(*ALL)), computed)
        self.assertEqual(pick({**proposal, "proposal": {**self.TEAM, "p_card": "1040020010"}}, owned(*ALL)), computed)
        without = owned(*(k for k in ALL if k != sid(6)))
        self.assertNotIn(sid(6), pick(proposal, without)["s_cards"])
        self.assertIsNone(pick(None, None))

    def test_profile_goal(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "profile.json"
            for value, goal in (("True End", "true_end"), ("只过季门槛", "fans"), (None, "true_end")):
                option = {} if value is None else {"Produce目标": value}
                path.write_text(json.dumps({"tasks": [{"name": "AutoProduce", "option": option}]}), encoding="utf-8")
                self.assertEqual(atp.profile_goal(path), goal)
            path.write_text(json.dumps({"p": [], "s": []}), encoding="utf-8")
            self.assertEqual(atp.profile_goal(path), "true_end")


# Note/label -> screen rules of tools/halo_samples.py; no private data needed
class ScreenOfTests(unittest.TestCase):
    def test_label_wins_over_the_note(self):
        self.assertEqual(hs.screen_of({"label": "HaloHub", "note": "H1: S2W1 select Visual"}), "HaloHub")

    def test_notes_name_the_screen_the_click_was_made_on(self):
        cases = {
            "H1: S2W1 hub プロデュース": "HaloHub",
            "H1: S2W5 select Visual (5 supports)": "HaloLesson",
            "H1: S2W6 audition tab": "HaloLesson",              # tapped on the lesson page
            "H1: back to lesson tab (save Me/閃 for 施設効率相談)": "HaloPractice",
            "H1: audition carousel > (3)": "HaloAudition",
            "H1: S3W7 施設効率相談 100% 決定 (target entry)": "HaloPractice",
            "H1: 成長確認 習得する": "HaloGrowthConfirm",
            "H1: final 成長 Vocal上限 + r1": "HaloGrowth",
            "H1: 勧誘確認 櫻木真乃 決定": "HaloRecruitConfirm",
            "H1: AUDITION-REPORT 次へ": "HaloReport",
            "H1: 挑戦確認 First Live Visual 挑戦する": "HaloLiveConfirm",
            "H1: First Live select Visual (78%, Vi pt scarce)": "HaloLiveSelect",
            "H1: 誕生確認 キャンセル (sample スキル変更 first)": "FesBirthConfirm",
            "H1: Halo tutorial page → (2)": "HaloTutorial",
        }
        for note, screen in cases.items():
            self.assertEqual(hs.screen_of({"note": note}), screen, note)

    def test_unprefixed_or_unknown_notes_are_left_out(self):
        self.assertIsNone(hs.screen_of({"note": "Match sampling: open skip"}))
        self.assertIsNone(hs.screen_of({"note": "H1: something new"}))
