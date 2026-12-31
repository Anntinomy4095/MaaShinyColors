"""Worth of a Live skill: all judges, several appeals, 「最大N倍」, buffs, 「プラスアピール」; the whole local card data
is read and compared with its effect records. Offline, zero input."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from agent.core import live_skill_value as lsv
from agent.core import wing_live_policy as wlp
from agent.core import wing_skill_catalog as wsk
from agent.core import wing_skill_panel as wsp
from agent.core.true_end import growth

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "dev_assets/private/wing_samples/2026-12-31"
JUDGES = [{"attribute": a, "trend_rank": t, "left": False, "present": True} for a, t in (("Vo", 3), ("Da", 2), ("Vi", 1))]
STATS = {"Vo": 400, "Da": 200, "Vi": 200}


def skill(text, attribute="Vo", slot=1):
    parts = lsv.parse(text)
    return {"slot": slot, "attribute": attribute, "multiplier": lsv.main_appeal(parts["appeals"])[1], **parts}


class ParseTests(unittest.TestCase):
    def test_texts(self):
        cases = {
            "全観客にVo3倍アピール/Vo最大2倍アピール[注目度が低い程効果UP]/Vocal100%UP[3ターン]":
                ([["Vo", 3.0, True, None], ["Vo", 2.0, True, "attention_low"]], [["Vo", 100, 3]]),
            "Vi2倍アピール/全観客にVi最大2.5倍アピール[スキル履歴が多いほど効果UP]":
                ([["Vi", 2.0, False, None], ["Vi", 2.5, True, "history"]], []),
            "Vocal&Dance2倍アピール[興味無視]": ([["Vo", 2.0, False, None], ["Da", 2.0, False, None]], []),
            "Vocal&Excellent4倍アピール": ([["Vo", 4.0, False, None], ["All", 4.0, False, None]], []),
            "Dance5倍アピール/4ターンの間ダメージ時Dance30%UP[4ターン][3回]": ([["Da", 5.0, False, None]], []),
        }
        for text, (appeals, buffs) in cases.items():
            with self.subTest(text=text):
                self.assertEqual(lsv.parse(text), {"appeals": appeals, "buffs": buffs})

    def test_share_of_the_maximum(self):
        self.assertAlmostEqual(lsv.share("mental_high", {"mental": 1.0}), 1.0)
        self.assertAlmostEqual(lsv.share("mental_high", {"mental": 0.4}), 0.2)
        self.assertAlmostEqual(lsv.share("mental_low", {"mental": 1.0}), 0.2)
        self.assertAlmostEqual(lsv.share("gauge", {"gauge": 0.5}), 0.6)
        # 6x for the least mental is not stronger than a plain 4x (it was counted 4.8x)
        low = wsp.classify_skill("a", "Visual最大6倍アピール[メンタルが少ないほど効果UP]")
        self.assertLess(low["multiplier"], 3)

    def test_a_live_skill_without_an_appeal_is_worth_nothing_now_and_is_not_a_passive(self):
        for text in ("Vocal&Dance&Visual50%UP[3ターン]", "全観客の興味0.7倍[1ターン]", "思い出ゲージ15%UP/Visual50%UP[2ターン]"):
            info = wsp.classify_skill("MUGEN BEAT", text)
            self.assertEqual((info["kind"], info["multiplier"]), ("live_skill", 0.0), text)
        self.assertEqual(wsp.classify_skill("Vocal60%UP", "[条件:2ターン以前][確率:30%][最大:1回]")["kind"], "passive")
        self.assertIsNone(wsp.classify_skill("x", "Vocal3.5倍ア")["multiplier"])      # a cut text stays unread

    def test_every_live_skill_of_the_card_data(self):
        """The appeals read from the text are the ones of the effect records: attribute, size, one or all judges."""
        names = {"vocal": "Vo", "dance": "Da", "visual": "Vi", "excellent": "All"}
        plain = {"damage", "direct_damage", "fastest_appeal", "slowest_appeal"}
        files = {}
        for path in sorted((ROOT / "dev_assets/private/shinycolorsdb").glob("snapshot-*/*-*-*.json")):
            files[path.name.split("-")[1]] = path
        if not files:
            self.skipTest("local card data only")
        read = 0
        for path in files.values():
            for panel in json.loads(path.read_text(encoding="utf-8")).get("cardPanels") or ():
                text = wsp.normalise(panel.get("skillDesc") or "")
                if panel.get("skillType") != "active" or "所属ユニット" in text:
                    continue
                want = sorted((names[e["attribute"]], round(e["value"] / 100 * (1 if e["effectType"] in plain else 5), 2),
                               e["targetNum"] > 1) for e in panel["skillEffects"]
                              if e["targetGroup"] == "them" and e["attribute"] in names
                              and (e["effectType"] in plain or e["effectType"].endswith("_damage")))
                got = sorted((a, round(most, 2), everyone) for a, most, everyone, _ in lsv.parse(text)["appeals"])
                self.assertEqual(got, want, f"{path.name}: {text}")
                read += 1
        self.assertGreater(read, 3000)


class CardChoiceTests(unittest.TestCase):
    def choose(self, *texts, target="Vi", judges=JUDGES, stats=STATS, **state):
        hand = [skill(t, attribute=a, slot=i) for i, (a, t) in enumerate(texts, 1)]
        return wlp.choose_card(hand, target, stats, judges=judges, state={"turn": 1, **state})["slot"]

    def test_all_judges_before_one(self):
        """2026-12-31 user: the 4x all-judge card was left for a 4x single one."""
        self.assertEqual(self.choose(("Vo", "Vocal4倍アピール"), ("Vo", "全観客にVocal4倍アピール"), ("Vo", "Vocal4.5倍アピール")), 2)
        one = [dict(j, left=j["attribute"] != "Vi", present=j["attribute"] == "Vi") for j in JUDGES]
        self.assertEqual(self.choose(("Vo", "Vocal4.5倍アピール"), ("Vo", "全観客にVocal4倍アピール"), judges=one), 1)

    def test_every_appeal_of_the_card_counts(self):
        same = {"Vo": 300, "Da": 300, "Vi": 300}
        self.assertEqual(self.choose(("Vo", "Vocal2.5倍アピール"), ("Vo", "Vocal&Dance&Visual2倍アピール"), stats=same), 2)

    def test_the_mental_on_screen_decides_the_lowest_mental_card(self):
        cards = (("Vo", "Vocal最大6倍アピール[メンタルが少ないほど効果UP]"), ("Vo", "Vocal3倍アピール"))
        self.assertEqual(self.choose(*cards, mental=1.0), 2)
        self.assertEqual(self.choose(*cards, mental=0.3), 1)

    def test_a_buff_counts_while_turns_are_left(self):
        cards = (("Vo", "Vocal3.5倍アピール/Vocal50%UP[3ターン]"), ("Vo", "Vocal4倍アピール"))
        self.assertEqual(self.choose(*cards), 1)
        self.assertEqual(self.choose(*cards, turn=5), 2)

    def test_plus_appeal_needs_its_team_and_turn(self):
        extra = {"extraEffectType": "plus",
                 "extraEffectDesc": "Vocal2倍アピール[条件:3ターン以前アンティーカ全員がライブに参加している場合]"}
        whole = growth.named_context("幽谷霧子", ["月岡恋鐘", "田中摩美々", "白瀬咲耶", "三峰結華"], "Vo")
        plus = lsv.plus_effect(extra, whole)
        self.assertEqual((plus["appeals"], plus["from"], plus["until"]), ([["Vo", 2.0, False, None]], 1, 3))
        self.assertIsNone(lsv.plus_effect(extra, growth.named_context("幽谷霧子", ["月岡恋鐘", "西城樹里"], "Vo")))
        self.assertIsNone(lsv.plus_effect({**extra, "extraEffectType": "link"}, whole))
        card = {**skill("Vocal3倍アピール"), "plus": plus}
        early, late = (wlp.turn_value(card, "Vo", STATS, state={"turn": t}) for t in (2, 4))
        self.assertAlmostEqual(early / late, 5 / 3)


class TooltipTests(unittest.TestCase):
    def test_second_box_moves_the_skill_box_left_whatever_it_is_called(self):
        base = [("縷・縷・屡・来", (328, 494, 125, 22)), ("Vocal3.5倍アピール/Vocal50%UP[3", (332, 522, 285, 20)),
                ("ターン]", (332, 538, 60, 18)), ("Vo.", (416, 428, 38, 18)), ("413+5%", (476, 428, 82, 18))]
        for title in ("プラスアピール", "リンクアピール", "チェンジ", "xx"):
            tip = wlp.parse_tooltip([*base, ("4ターン以前アンティーカ全員がライブ", (658, 432, 280, 18)), (title, (660, 490, 126, 20)),
                                     ("興味1.5倍[1ターン]", (658, 514, 146, 18))])
            self.assertEqual((tip["name"], tip["multiplier"], tip["appeal"], tip["buff"], tip["buffs"]),
                             ("縷・縷・屡・来", 3.5, 413, 5, [["Vo", 50, 3]]), title)

    def test_rare_kanji_misread_together_still_name_the_skill(self):
        names = ["縷・縷・屡・来", "縷・縷・屡・来+", "ボーカルアピールIV", "murmurmaid+"]
        catalog = {n: {"name": n, "multiplier": 1.0, "attributes": ["Vo"]} for n in names}
        self.assertEqual(wsk.lookup(catalog, "∴·裱·展·来+")["name"], "縷・縷・屡・来+")
        self.assertEqual(wsk.lookup(catalog, "接·接·屡·来")["name"], "縷・縷・屡・来")
        self.assertIsNone(wsk.lookup(catalog, "ボーカルアピールII+"))

    @unittest.skipUnless((SAMPLES / "live-plus-appeal.png").exists(), "private sample")
    def test_live_frames_with_the_plus_box(self):
        from agent.core import wing_screen as wsc
        from tests.maa_probe import ocr_items, rgb
        want = {"live-plus-appeal.png": (3, 3.5, None), "live-plus-appeal-all-judges.png": (2, 4.0, True)}
        for name, (slot, multiplier, everyone) in want.items():
            path = SAMPLES / name
            r = wsc.read_live([(i["text"], tuple(i["box"])) for i in ocr_items(path)], rgb(path))
            tip = r["tooltip"]
            self.assertEqual((r["live_phase"], r["selected_card"], tip["multiplier"], tip.get("all_judges")),
                             ("select_judge", slot, multiplier, everyone), name)


class PanelTests(unittest.TestCase):
    def test_reach(self):
        self.assertEqual(lsv.reach("Vocal4倍アピール", "Vo"), 1.0)
        self.assertEqual(lsv.reach("全観客にVocal4倍アピール", "Vo"), lsv.ALL_JUDGES_WEIGHT)
        self.assertGreater(lsv.reach("Vocal4倍アピール/Vocal50%UP[3ターン]", "Vo"), 1.1)
        self.assertEqual(lsv.reach("Vocal4倍アピール/Vocal50%UP[1ターン]", "Vo"), 1.0)      # over before the next card
        self.assertGreater(lsv.reach("Vocal2倍アピール/Visual2倍アピール", "Vo"), 1.2)

    def test_forget_compares_whole_skills(self):
        rows = [{"row": i, "name": n, "kind": "live_skill", "attributes": ("Vo",), "multiplier": m, "description": d}
                for i, (n, m, d) in enumerate((("a", 4.0, "全観客にVocal4倍アピール"), ("b", 4.0, "Vocal4倍アピール"),
                                               ("c", 4.0, "Vocal4倍アピール/Vocal50%UP[3ターン]"), ("d", 5.0, "Vocal5倍アピール")), 1)]
        choice = wsp.choose_forget(rows, 4.0, "Vo", new_attributes=("Vo",), new_reach=1.4)
        self.assertEqual(choice["row"], 2)

    def test_a_roster_passive_is_met_by_the_four_supports(self):
        whole = ["月岡恋鐘", "田中摩美々", "白瀬咲耶", "三峰結華"]
        text = "3ターン以降アンティーカ全員がライブに参加している場合"
        self.assertTrue(wsp.condition_met(text, "幽谷霧子", whole))
        self.assertFalse(wsp.condition_met(text, "幽谷霧子", whole[:3] + ["西城樹里"]))

    @unittest.skipUnless((SAMPLES / "sp-small-view-fifth-row.png").exists(), "private sample")
    def test_the_fifth_row_of_a_p_card_has_tap_targets(self):
        """2026-12-31 live (the P panel gains far more than the S cards): its 200 % passive and 「++」 skill are on
        screen in the small view and were left out for want of a sample."""
        from agent.core import wing_nav, wing_screen as wsc, wing_sp_view as wsv
        from tests.maa_probe import ocr_items, rgb
        path = SAMPLES / "sp-small-view-fifth-row.png"
        image = rgb(path)
        panel = wsv.read_panel(wsc.skill_nodes([(i["text"], tuple(i["box"])) for i in ocr_items(path)], image), image)
        found = {tuple(s["slot"]): s for s in panel["slots"].values() if tuple(s["slot"]) in wsp.OUTER_SLOTS}
        self.assertEqual({k: (v["cost"], v["petal"]) for k, v in found.items()},
                         {k: (60, wsp.P_PETAL) for k in wsp.OUTER_SLOTS})
        self.assertEqual([wsp.slot_position(s) for s in wsp.OUTER_SLOTS], [(5, 3), (5, 4)])
        for s in found.values():
            self.assertIn(s["action_intent"], wing_nav.TARGETS)
        self.assertFalse(wing_nav.OUTER_RING.search("catalog:1:scdb-54"))
        self.assertTrue(wing_nav.OUTER_RING.search("catalog:1:scdb-52"))


if __name__ == "__main__":
    unittest.main()
