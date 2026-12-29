"""Offline regression cases for support rarity and face-down 283 Stage deals."""
from dataclasses import asdict
import unittest

import numpy as np

from agent.core import stage283_read as read
from tests import test_auto_team as auto, test_stage283_team as stage, test_team_recommend as team


class SupportLimitTests(unittest.TestCase):
    def test_auto_team_includes_guest_in_limit(self):
        lib = {**auto.CARDS, "2001": auto.s("A", "S_UR", [auto.MASTERY]), "2003": auto.s("B", "S_UR", [auto.MASTERY])}
        result = auto.at.choose(auto.owned(**{"2001": 4, "2003": 4}), lib, avoid_idols=set())
        self.assertEqual([lib[i]["rarity"] for i in [*result["s_cards"], result["guest"]]].count("S_UR"), 1)

    def test_manual_team_guest_counts_but_produce_ur_does_not(self):
        from agent.core.wing_team_edit import team_rule_problems
        slots = dict(P="1050010010", S1="2050020010", S2="2040030010", S3="2040040010",
                     S4="2040050010", guest="2050060010")
        self.assertIn("team_too_many_s_ur", team_rule_problems(slots))
        self.assertEqual(team_rule_problems(dict(slots, guest="2040060010")), [])

    def test_stage_supports(self):
        ids = ["2050110010", "2050120010"]
        lib = stage.library()
        lib.update({i: stage.card(i, "UR", lb4=90) for i in ids})
        owned = stage.owned()
        owned["s"] += ids
        result = stage.st.choose(owned, lib, specialties=stage.specs(dict.fromkeys(ids, "Vocal")), main_attr="Vo")
        self.assertEqual(len(set(result["s_cards"]) & set(ids)), 1)

    def test_recommendation_does_not_move_second_ur_to_guest(self):
        cards = team.fixture_cards()
        for i, key in enumerate(team.S_WIKI):
            cid = team.te_id(key)
            cards[cid] = asdict(team.card(cid, idol="idol-" + key[3:6], attr="Vo", mastery=40 if i < 2 else 10,
                                         rarity="UR" if i < 2 else "SSR"))
        result = team.recommend(team.owned(), cards=cards)
        ids = [*result["starters"], result["guest"]]
        self.assertEqual([cards[team.te_id(i)]["rarity"] for i in ids].count("UR"), 1)


class HiddenHandTests(unittest.TestCase):
    def test_count_visible_outlines_instead_of_blue_area(self):
        for count in (1, 8, 9, 10, 15, 20):
            frame = np.zeros((720, 1280, 3), np.uint8)
            first, step = read.hand_layout(count)
            for i in range(count):
                left = round(first + step * i)
                top = 387 if i in (1, 3, 5) else 420
                frame[top - 2:top + 178, left:left + read.CARD_W] = 24
                card = frame[top:top + 178, left + 2:left + read.CARD_W - 2]
                card[:] = [160, 206, 243]
                card[:4] = 240
            hand = read.read_hand(frame, lambda *_: None)
            self.assertEqual(len(hand or []), count)
            self.assertEqual([c["selected"] for c in hand], [i in (1, 3, 5) for i in range(count)])
            self.assertTrue(all(c["hidden"] and c["rank"] is None for c in hand))
        frame[380:610, 150:970] = [160, 206, 243]
        self.assertIsNone(read.read_hand(frame, lambda *_: None))
