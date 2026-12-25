"""283 Stage card value (agent/core/stage283_card_power.py) against numbers read in the game."""
import unittest

from agent.core import stage283_card_power as power


def card(kind, method="GeneralGasha", rarity="SSR", date="2022-01-01"):
    return {"kind": kind, "rarity": f"{kind}_{rarity}", "scdb": {"get_method": method}, "implementation_date": date}


class CardPowerTests(unittest.TestCase):
    def test_bonus_matches_the_readings(self):
        for row, level, lb, expected in (
                (card("S"), 80, 4, (10, 2, 2)), (card("S", "LimitedGasha"), 80, 4, (12, 3, 3)),
                (card("S", "PaidGasha", date="2024-08-30"), 80, 4, (12, 3, 3)),
                (card("S", "TwilightCollection"), 80, 4, (16, 4, 4)),
                (card("S", rarity="UR"), 21, 0, (10, 2, 2)), (card("S", rarity="UR"), 70, 0, (10, 2, 2)),
                (card("P", rarity="UR"), 0, 0, (10, 5, 5)), (card("P", "LimitedGasha"), 0, 4, (12, 6, 6)),
                (card("P"), 0, 4, (10, 5, 5)), (card("P", "IdolRoad"), 0, 2, (4, 4, 4))):
            got = power.estimated_bonus(row, ("Vo",), level, lb)
            self.assertEqual(tuple(round(got[a]) for a in ("Vo", "Da", "Vi")), expected, row)

    def test_ability_cap_matches_the_units(self):
        lim, std, col = card("S", "LimitedGasha"), card("S"), card("S", "TwilightCollection")
        for team, expected in (([(card("P", "LimitedGasha"), 4), (col, 4), (col, 4), (lim, 4), (lim, 4)], 1350),
                               ([(card("P", "LimitedGasha"), 4), (std, 4), (std, 4), (lim, 4), (std, 4)], 1225),
                               ([(card("P", "IdolRoad"), 2), (lim, 4), (lim, 4), (std, 4), (std, 4)], 965)):
            self.assertEqual(power.BASE_CAP + sum(power.cap(c, lb) for c, lb in team), expected)

    def test_two_listed_attributes_share_the_bonus(self):
        self.assertEqual(power.estimated_bonus(card("P", "LimitedGasha"), ("Da", "Vo"), 0, 4), {"Vo": 9, "Da": 9, "Vi": 6})

    def test_series_order_and_unknown_source(self):
        rows = [card("S", "AXE8"), card("S", rarity="UR"), card("S", "PreludeCollection"),
                card("S", "LimitedGasha", date="2025-01-10"), card("S", "LimitedGasha"), card("S")]
        self.assertEqual([power.series(r).main for r in rows], [20, 18, 16, 14, 12, 10])
        self.assertEqual(power.series(card("S", "NewThing")), power.series(card("S")))
        self.assertGreater(power.leader(card("P", rarity="UR")), power.leader(card("P", "LimitedGasha")))

    def test_team_value_concentrates_and_respects_the_cap(self):
        vo, da = {"Vo": 12, "Da": 3, "Vi": 3}, {"Vo": 3, "Da": 12, "Vi": 3}
        self.assertGreater(power.team_value([vo] * 5, [200] * 5, "Vo"), power.team_value([vo, vo, vo, da, da], [200] * 5, "Vo"))
        self.assertGreater(power.team_value([vo] * 5, [200] * 5, "Vo"), power.team_value([vo] * 5, [20] * 5, "Vo"))
        flush = {"condition": "flush", "tag": "+テクニック", "amount": 90}
        self.assertGreater(power.leader(card("P"), flush), power.leader(card("P"), {**flush, "condition": "four_kind"}))

    def test_active_skills_count_by_charge_and_effect(self):
        old, new = card("S", "LimitedGasha"), card("S", "TwilightCollection")
        flush = {"condition": "flush", "threshold": 10, "timing": "確定時", "tag": "+テクニック", "amount": 90}
        self.assertGreater(power.skill_gain(new, flush), power.skill_gain(new, {**flush, "condition": "three_kind"}))
        self.assertGreater(power.skill_gain(new, flush), power.skill_gain(new, {**flush, "threshold": 14}))
        # At most one boost a stage is used on its strongest play.
        self.assertEqual(power.skill_gain(new, {**flush, "threshold": 1}), power.skill_gain(new, {**flush, "threshold": 4}))
        self.assertGreater(power.skill_gain(new), power.skill_gain(old))
        self.assertGreater(power.skill_gain(old), power.skill_gain(card("S")))
        self.assertGreater(power.skill_gain(old, tag="メンタル"), power.skill_gain(old, tag="変更"))
        # A standing card with the best tag stays below an unread limited one of the same attribute.
        rate = lambda c, main, **kw: main + power.bonus_points(power.skill_gain(c, **kw))  # noqa: E731
        self.assertLess(rate(card("S"), 10, tag="メンタル"), rate(old, 12))


if __name__ == "__main__":
    unittest.main()
