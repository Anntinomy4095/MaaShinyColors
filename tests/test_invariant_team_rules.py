"""Invariant: every team any recommender returns is one the game accepts, whatever the player's library holds.

Random libraries: idols with many cards, several UR supports, support characters that only fit the guest slot, unscanned
levels, too few cards. The judge is the same rule check the team editor applies before the first tap."""
from __future__ import annotations

from dataclasses import asdict
import random
import unittest

from agent.core import auto_team, stage283_team
from agent.core import card_id_map as cim
from agent.core.wing_team_edit import team_rule_problems
from tests.test_team_recommend import recommend
from tests.true_end_fixtures import card as te_card

SKILL = {"id": auto_team.MASTERY, "levels": {"65": 1.0, "80": 3.0}}
ATTR = {"Vo": "Vocal", "Da": "Dance", "Vi": "Visual"}


def library(rng: random.Random, p_count: int, s_count: int):
    """-> (cards, owned, attribute per id). Few idols, so the same idol comes up as P, S and guest."""
    idols = rng.sample(range(1, 26), 9) + [91, 804]    # はづき and 黒川あかね: support characters
    cards, attrs = {}, {}
    for kind, count in (("P", p_count), ("S", s_count)):
        while count:
            idol = rng.choice([i for i in idols if kind == "S" or i < 91])
            rarity = rng.choice(("5", "5", "4", "4", "4", "3"))
            cid = f"{'1' if kind == 'P' else '2'}0{rarity}{idol:03d}{rng.randint(1, 9):03d}0"
            if cid in cards:
                continue
            count -= 1
            name = {"5": "UR", "4": "SSR", "3": "SR"}[rarity]
            cards[cid] = {"card_id": cid, "kind": kind, "idol": f"idol-{idol:03d}", "rarity": f"{kind}_{name}",
                          "max_levels": {"0": 60, "4": 80}, "support_skills": [SKILL] if rng.random() < 0.5 else [],
                          "scdb": {"get_method": "GeneralGasha"}, "implementation_date": "2022-01-01"}
            attrs[cid] = rng.choice(tuple(ATTR))
    details = {c: {"level": rng.randint(40, 80), "limit_break": rng.randint(0, 4)} for c in cards if rng.random() < 0.7}
    owned = {"p": [c for c in cards if c[0] == "1"], "s": [c for c in cards if c[0] == "2"], "details": details}
    return cards, owned, attrs


class TeamRuleTests(unittest.TestCase):
    def check(self, owned, p, starters, guest, lock=(), exclude=()):
        slots = {"P": p, **{f"S{i}": c for i, c in enumerate(starters, 1)}, **({"guest": guest} if guest else {})}
        team = set(slots.values())
        self.assertEqual(team_rule_problems(slots, owned), [])
        self.assertLessEqual(team, {*owned["p"], *owned["s"]}, "a card the player does not own")
        self.assertLessEqual(set(lock), team)
        self.assertFalse(set(exclude) & team)

    def test_official_auto_team(self):
        built = 0
        for seed in range(300):
            rng = random.Random(seed)
            cards, owned, _ = library(rng, rng.randint(1, 5), rng.randint(3, 20))
            avoid = {c["idol"] for c in rng.sample(list(cards.values()), 2)}
            with self.subTest(seed=seed):
                team = auto_team.choose(owned, cards, avoid_idols=avoid)
                if team["p_card"]:
                    built += 1
                    self.check(owned, team["p_card"], team["s_cards"], team["guest"])
        self.assertGreater(built, 150)

    def test_stage283_team_and_alternatives(self):
        built = 0
        for seed in range(120):
            rng = random.Random(seed)
            cards, owned, attrs = library(rng, rng.randint(1, 4), rng.randint(4, 14))
            specs = {c: stage283_team.specialty_attrs(ATTR[a]) for c, a in attrs.items()}
            lock = rng.sample(owned["s"], rng.choice((0, 0, 1, 2)))
            exclude = [c for c in rng.sample(owned["s"], 2) if c not in lock]
            kwargs = dict(specialties=specs, main_attr=rng.choice(("auto", *ATTR)))
            with self.subTest(seed=seed):
                best = stage283_team.choose(owned, cards, lock=lock, exclude=exclude, **kwargs)
                others = stage283_team.compare(owned, cards, **kwargs).get("alternatives", ())
                for team in (best, *others):
                    if team.get("status", "ok") == "ok" and team.get("p_card"):
                        built += 1
                        self.assertEqual(team_rule_problems({"P": team["p_card"], **{f"S{i}": c for i, c in enumerate(team["s_cards"], 1)}}, scenario="283"), [])
                        # 七草はづき and other support characters are ordinary support cards in the 283 Stage
                        s = team["s_cards"]
                        idols = [cards[c]["idol"] for c in (team["p_card"], *s)]
                        self.assertEqual((len(s), len(set(idols))), (4, 5))
                        self.assertLessEqual(sum(c[2] == "5" for c in s), 1)
                        self.assertLessEqual({team["p_card"], *s}, {*owned["p"], *owned["s"]})
                        if team is best:
                            self.assertLessEqual(set(lock), set(s))
                            self.assertFalse(set(exclude) & set(s))
        self.assertGreater(built, 60)

    def test_true_end_recommendations(self):
        for engine in ("old", "v2"):
            built = 0
            for seed in range(16):
                rng = random.Random(seed)
                raw, owned, attrs = library(rng, 1, rng.randint(9, 16))
                owned["details"] = {c: {"level": 80, "limit_break": 4} for c in raw}
                ids = {c: {"true_end_id": f"te-{c}", "kind": raw[c]["kind"], "match": "exact_title_idol_kind"} for c in raw}
                cards = {f"te-{c}": asdict(te_card(f"te-{c}", kind=raw[c]["kind"], idol=raw[c]["idol"], attr=attrs[c],
                                                   mastery=rng.randint(5, 40), rarity=raw[c]["rarity"][2:])) for c in raw}
                lock = rng.sample([c for c in owned["s"] if c[3:6] not in ("091", "804")], rng.choice((0, 1)))
                with self.subTest(engine=engine, seed=seed):
                    team = recommend(owned, cards=cards, id_map=cim.CardIdMap({"version": 1, "mapped": ids}),
                                     engine=engine, lock=tuple(lock))
                    if team.get("p_card") and team.get("starters"):
                        built += 1
                        for t in (team, *team.get("candidates", ())):
                            self.check(owned, t["p_card"], t["starters"], t["guest"], lock)
                        for other in (team.get("v2") or {}).get("alternatives", ()):
                            t = other["team"]
                            self.check(owned, t["p_card"], t["active"], t["guest"], lock)
            self.assertGreater(built, 8, engine)


if __name__ == "__main__":
    unittest.main()
