from dataclasses import replace
import unittest

from agent.core.team_slot_rules import eligible, identity
from agent.core.true_end.models import CardData, CardFeatures, Ownership
import numpy as np
from agent.core import stage283_read as read


class TeamSlotRulesTests(unittest.TestCase):
    def test_hazuki_card_variants_stay_guest_when_fully_scored(self):
        card = CardData.from_dict({
            "card_id": "2040910020", "name": "ケーキブレイク", "idol": "七草はづき",
            "kind": "S", "status": "OK", "source_url": "https://gameo.jp/imassc/145030",
        })
        for rarity, count in (("203", 4), ("204", 10)):
            for serial in range(1, count + 1):
                key = f"{rarity}091{serial:03d}0"
                with self.subTest(key=key):
                    variant = replace(card, card_id=key)
                    feature = CardFeatures(variant, Ownership(key, 4, 70), {}, (), None, (), (), ())
                    self.assertTrue(feature.ready)
                    self.assertTrue(eligible(feature, "guest"))
                    self.assertFalse(eligible(feature, "active"))
                    self.assertEqual(identity(feature), "idol#91")

    def test_guest_identity_is_stable_across_raw_rows_and_name_forms(self):
        forms = (
            {"idol": " 七草 はづき ", "kind": "S"},
            {"idol": "Hazuki Nanakusa", "kind": "S"},
            {"idol": "idol#091", "kind": "S"},
            {"idolId": 91, "cardType": "S_SSR"},
            {"enzaId": "2040910100", "idol": {"idolId": 91}, "cardType": "S_SSR"},
        )
        for row in forms:
            with self.subTest(row=row):
                self.assertEqual(identity(row), "idol#91")
                self.assertTrue(eligible(row, "guest"))
                self.assertFalse(eligible(row, "active"))

    def test_hazuki_is_an_ordinary_support_only_in_283(self):
        from agent.core.wing_team_edit import team_rule_problems
        hazuki, akane = {"card_id": "2040910010", "kind": "S"}, {"card_id": "2048040010", "kind": "S"}
        self.assertTrue(eligible(hazuki, "active", "283"))
        self.assertFalse(eligible(akane, "active", "283"))
        for i in range(1, 5):
            slots = {"P": "1040010010", **{f"S{n}": f"20400{n + 1}0010" for n in range(1, 5)}, f"S{i}": "2040910010"}
            self.assertEqual(team_rule_problems(slots, scenario="283"), [])
            self.assertIn(f"team_S{i}_guest_only", team_rule_problems(slots))

    def test_collaboration_character_is_not_the_same_as_collaboration_support(self):
        akane = {"enzaId": "2048040010"}
        ruby = {"enzaId": "2048010010"}
        mem = {"enzaId": "2048030010"}
        for scenario in ("WING", "W.I.N.G.", "STEP", "S.T.E.P."):
            with self.subTest(scenario=scenario):
                self.assertTrue(eligible(akane, "guest", scenario))
                self.assertFalse(eligible(akane, "active", scenario))
                self.assertTrue(eligible(ruby, "active", scenario))
                self.assertTrue(eligible(mem, "active", scenario))
        self.assertFalse(eligible(akane, "guest", "G.R.A.D."))
        self.assertFalse(eligible(ruby, "active", "Landing Point"))

    def test_produce_and_support_variants_use_same_idol_identity(self):
        p = {"card_id": "1040010010", "kind": "P"}
        s = {"card_id": "2040010020", "kind": "S"}
        self.assertEqual(identity(p), identity(s))
        self.assertTrue(eligible(p, "p"))
        self.assertFalse(eligible(p, "guest"))
        self.assertTrue(eligible(s, "active"))
        self.assertFalse(eligible(s, "p"))
        self.assertFalse(eligible({**p, "kind": "S"}, "active"))

    def test_explicit_support_character_and_unidentified_card(self):
        support_character = {"idol": "Fixture", "kind": "S", "card_role": "support_character"}
        self.assertFalse(eligible(support_character, "active"))
        self.assertTrue(eligible(support_character, "guest"))
        self.assertFalse(eligible({"idol": "UNKNOWN", "kind": "S"}, "guest"))


# Offline regression cases for support rarity and face-down 283 Stage deals
class SupportLimitTests(unittest.TestCase):
    def test_manual_team_guest_counts_but_produce_ur_does_not(self):
        from agent.core.wing_team_edit import team_rule_problems
        slots = dict(P="1050010010", S1="2050020010", S2="2040030010", S3="2040040010",
                     S4="2040050010", guest="2050060010")
        self.assertIn("team_too_many_s_ur", team_rule_problems(slots))
        self.assertEqual(team_rule_problems(dict(slots, guest="2040060010")), [])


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
