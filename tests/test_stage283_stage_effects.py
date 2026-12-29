import random
import re
import unittest
from decimal import Decimal
from pathlib import Path

import numpy as np

from agent.core import stage283_effects as effects
from agent.core import stage283_insight_icons as icons
from agent.core import stage283_policy as policy
from agent.core import stage283_roles as roles
from agent.core import stage283_score as score
from agent.core import stage283_stage_effects as se
from agent.core.stage283_policy import RoleHistory, advise, selected_play
from agent.core.stage283_session import ROLE_LOCK_TEXT, apply, empty_session, public
from tests.test_stage283_policy import state

ROOT = Path(__file__).resolve().parents[1]
UNIT = {"slots": {"S": {"idols": ["月岡恋鐘", "恋鐘"]}, "L": {"idols": ["市川雛菜", "雛菜"]},
                  "O": {"idols": ["幽谷霧子", "霧子"]}, "N": {"idols": ["緋田美琴", "美琴"]}}}
VO = {"attr": "Vo", "value": 5}


def run(text=None, insights=(), **fields):
    session = dict(empty_session(), insights=list(insights), insight_count=len(insights), unit=UNIT, **fields)
    session["stage_rules"] = {"confirm_max": None, "confirm_exact": None, "effect_text": text}
    return session


class StageEffectTests(unittest.TestCase):
    def test_every_documented_effect_is_known_and_translated(self):
        doc = (ROOT / "").read_text(encoding="utf-8")
        rows = [line.split("|")[1].strip() for line in doc.split("## 一、效果表")[1].split("## 二")[0].splitlines()
                if line.startswith("| ") and "原文" not in line and "---" not in line]
        self.assertGreaterEqual(len(rows), 28)
        live = ["ターン終了時、手札からランダムなフォトカードを2枚使用済みにする", "手札や心得の順番入れ替え禁止",
                "毎ターンランダムに1枚の手札が選択できなくなる", "ターン毎に全ての雛菜を含むフォトカードから得られるテクニックが減少していく",
                "磅定回数1確是回数-1", "毎ターンテクニック減少", "2ターン目以降の各ターン、ランダムな1枚の心得の効果が無効になる"]
        for raw in rows + live:
            text = re.sub(r"〔.+?〕", "ルーナ", raw)
            self.assertIsNotNone(se.sentence(text), text)    # never dropped as popup numbers
            effect = se.parse(se.sentence(text), UNIT)
            self.assertIsNotNone(effect.kind, text)
            self.assertIn(effect.level, ("full", "partial"), text)
            line = public(run(text))["stage_effect"]
            self.assertNotRegex(line["zh"], "[ぁ-んァ-ヶ]", text)
            self.assertTrue(line["short"] and len(line["short"]) <= 6, (text, line["short"]))    # one narrow tag
            self.assertNotRegex(line["short"], "[ぁ-んァ-ヶ]", text)
        self.assertEqual(se.parse("見たことのない効果").level, "unknown")

    def test_counter_effects_survive_the_board_reading_and_numbers_do_not(self):
        """「確定回数-1」 has no kana: the filter for popup numbers dropped it, and the stage started blind (live 12-25)."""
        from agent.core import stage283_read as reader

        frame = np.zeros((720, 1280, 3), np.uint8)
        def read(text):
            return reader._stage_effect(frame, lambda crop: [(text, 0.9)])
        for text, kept in (("確定回数-1", "確定回数-1"), ("磅定回数1確是回数-1", "確定回数-1"), ("確定回数ー1", "確定回数-1"),
                           ("初期手札数-1", "初期手札数-1"), ("確定できる枚数-1", "確定できる枚数-1")):
            self.assertEqual((read(text) or {}).get("effect_text"), kept, text)
        self.assertEqual(read("確定できる枚数-1")["confirm_max"], 4)
        for text in ("688.239pt5", "3/4", ""):
            self.assertIsNone(read(text), text)

    def test_every_known_kind_has_a_chinese_sentence_of_its_own(self):
        doc = (ROOT / "").read_text(encoding="utf-8")
        for line in doc.split("## 一、效果表")[1].split("## 二")[0].splitlines():
            if line.startswith("| ") and "原文" not in line and "---" not in line:
                said = se._said(se.parse(re.sub(r"〔.+?〕", "ルーナ", line.split("|")[1].strip()), UNIT))
                self.assertTrue(said and not re.search("[ぁ-んァ-ヶ]", said), line)

    def test_targets_name_a_position_or_an_idol_of_the_unit(self):
        self.assertEqual(se.parse("すべてのノヴァを含むフォトカードにデバフがかかる").debuff_positions, ("N",))
        self.assertEqual(se.parse("すべての 美琴 を含むフォトカードにデバフがかかる", UNIT).debuff_positions, ("N",))
        unmatched = se.parse("すべての果穂を含むフォトカードにデバフがかかる", UNIT)
        self.assertEqual((unmatched.debuff_positions, unmatched.level), ((), "partial"))
        decline = se.parse("ターン毎にすべての雛菜を含むフォトカードから得られるテクニックが減少していく", UNIT)
        self.assertEqual(decline.decline_positions, ("L",))
        self.assertEqual([decline.technique_loss("L", t) for t in range(1, 6)], [0, 1, 2, 4, 8])
        self.assertEqual(decline.technique_loss("S", 5), 0)

    def test_debuff_and_decline_change_the_score_without_a_ring_reading(self):
        cards = "S10 S9 S7 S5 S2 L3 O4 N6"
        stage = dict(turn=4, confirm_left=1, change_left=0, multiplier=VO)
        plain = advise(state("battle_stage", cards, **stage), run())
        self.assertEqual((plain["role"], plain["expected"]), ("flush", (80 + 33) * 4 * 5))
        debuffed = advise(state("battle_stage", cards, **stage), run("すべてのステラを含むフォトカードにデバフがかかる"))
        # The flush is worth its base alone, so 2-3-4-5-6 (its own two ステラ debuffed) beats it.
        self.assertEqual((debuffed["role"], debuffed["expected"]), ("straight", (70 + 13) * 4 * 5))
        declined = advise(state("battle_stage", cards, **stage), run("ステラから得られるテクニックが減少していく"))
        self.assertEqual(declined["expected"], (80 + 33 - 4 * 4 - 2) * 4 * 5)      # the 2 cannot fall under zero
        lesson = advise(state("battle_lesson", cards, turn=4, confirm_left=1, change_left=0),
                        run("すべてのステラを含むフォトカードにデバフがかかる"))
        self.assertEqual(lesson["expected"], (80 + 33) * 4)

    def test_drawn_cards_follow_the_effect(self):
        card = score.Card("S", 12)
        self.assertTrue(se.parse("すべてのアルファベットカードにデバフがかかる").drawn(card, 1).debuffed)
        self.assertTrue(se.parse("すべてのアルファベットカードが裏向きで配られる").drawn(card, 1).blocked)
        self.assertFalse(se.parse("すべてのアルファベットカードが裏向きで配られる").drawn(score.Card("S", 9), 1).blocked)
        self.assertTrue(se.parse("新たに引くフォトカードは、すべて裏向きになる").drawn(score.Card("S", 9), 1).blocked)
        refill = se.parse("フォトカードの補充時、裏向きで配られる（変更、スキルによる追加は対象外）")
        self.assertEqual((refill.hidden_draw, refill.drawn(card, 1).blocked), ("refill", False))
        pool = [score.Card(p, r) for p in "SLON" for r in range(1, 14)]
        spread = se.parse("引くフォトカードが可能な限り別々のポジションになる")
        for seed in range(20):
            drawn = spread.draw(pool, 5, random.Random(seed))
            self.assertEqual(len({c.position for c in drawn[:4]}), 4)
        ranks = se.parse("引くフォトカードが可能な限り別々のランクになる").draw(pool, 5, random.Random(1))
        self.assertEqual(len({c.rank for c in ranks}), 5)

    def test_a_fixed_refill_keeps_unused_cards_in_hand(self):
        cards = "S7 L7 O2 N3 S9 LK OQ N5"
        stage = dict(confirm_left=3, change_left=0, multiplier=VO, zone="used")
        self.assertGreater(len(advise(state("battle_stage", cards, **stage), run())["cards"]), 2)
        self.assertEqual(advise(state("battle_stage", cards, **stage), run("毎ターン引くフォトカードは3枚になる"))["cards"], [0, 1])

    def test_a_fixed_refill_shrinks_the_later_hands(self):
        effect = se.parse("毎ターン引くフォトカードは3枚になる")
        cards = [score.Card("S", r) for r in (10, 9, 7, 5, 2)] + [score.Card("L", 3), score.Card("O", 4), score.Card("N", 6)]
        plays = {n: next(p for p in score.best_plays(tuple(cards), limit=None, distinct_scoring=False) if len(p.selected) == n) for n in (3, 5)}
        weights = [Decimal(1)] * 4
        kept, shrunk = (policy._later_weights(weights, effect, 1, cards, plays[n], score.Rules()) for n in (3, 5))
        self.assertEqual(kept, weights)                       # three out, three in
        self.assertEqual(shrunk[0], 1)
        self.assertTrue(1 > shrunk[1] > shrunk[2] >= shrunk[3] > 0, shrunk)       # 6, 4, then 3 cards

    def test_an_inactive_insight_counts_before_its_first_turn(self):
        text, held = "2ターン目以降の各ターン、1枚の心得の効果が無効になる", ["天性のセンス"]
        battle = state("battle_stage", FLUSH, turn=1, confirm_left=2, change_left=0, multiplier=VO)
        session, rules = run(text, held), None
        rules, _ = policy._rules(battle, session, Decimal(5))
        cards, _ = policy._cards(battle["battle"]["hand"])
        play = score.best_plays(cards, rules, limit=1)[0]
        share = policy._off_share(cards, battle, session, play, rules)
        self.assertEqual(share, Decimal(4) / 12)              # its only 心得 is the one that stops: sense 12 → 4
        effect = se.parse(text)
        self.assertEqual(policy._later_weights([Decimal(1)] * 3, effect, 1, cards, play, rules, off_share=share), [1, share, share])
        self.assertEqual(policy._later_weights([Decimal(1)] * 3, effect, 2, cards, play, rules, off_share=share), [1, 1, 1])

    def test_a_shuffled_bar_is_priced_at_the_mean_of_its_orders(self):
        from itertools import permutations

        text, held = "すべての心得が裏向きになりシャッフルされる", InsightOrderTests.HELD
        battle = state("battle_stage", FLUSH, confirm_left=1, change_left=0, multiplier=VO)
        mean = sum(advise(battle, run(None, names))["expected"] for names in permutations(held)) / 6
        unknown = advise(battle, run(text, held))
        self.assertAlmostEqual(unknown["expected"], mean, delta=1)
        raised = state("battle_stage", "^S10 ^S9 ^S7 ^S5 ^S2 L3 O4 N6", confirm_left=1, change_left=0, multiplier=VO)
        self.assertAlmostEqual(selected_play(raised, run(text, held))["points"], mean, delta=1)
        read = state("battle_stage", FLUSH, confirm_left=1, change_left=0, multiplier=VO, insight_order_read=True)
        self.assertEqual(advise(read, run(text, held))["expected"], advise(battle, run(None, held))["expected"])

    def test_rings_on_the_hand_name_the_position_of_an_unknown_idol(self):
        battle = state("battle_stage", "S10x S9x S7x L5 L2 L3 O4 N6", multiplier=VO)
        effect = se.parse("すべての果穂を含むフォトカードにデバフがかかる", UNIT)
        self.assertEqual(policy._seen_debuff(effect, battle["battle"]["hand"]).debuff_positions, ("S",))

    def test_every_season_effect_gives_advice(self):
        """Each effect the game can draw, on an ordinary hand: a play or a change, never nothing."""
        from agent.core.stage283_read import stage_rules_from_text
        from agent.core.stage283_route import SEASON_EFFECTS

        for season, groups in SEASON_EFFECTS.items():
            for text in {t for group in groups for t in group}:
                for turn in (1, 3):
                    battle = state("battle_stage", FLUSH, turn=turn, confirm_left=6 - turn, change_left=2, mental=300, multiplier=VO,
                                   target={"tier": "success", "gap": 90000, "success": 90000, "great": 120000})
                    session = run(None, InsightOrderTests.HELD, season=season)
                    session["stage_rules"] = stage_rules_from_text(text)
                    advice = advise(battle, session)
                    self.assertIn((advice or {}).get("kind"), ("play", "change"), text)
                    self.assertEqual(se.parse(text, UNIT).level, "full", text)

    def test_zone_is_taken_before_the_mental_drain_removes_it(self):
        text = "毎ターンメンタルダメージが30発生する"
        target = {"tier": "success", "gap": 90000, "success": 90000, "great": 120000}
        stage = dict(confirm_left=3, change_left=0, multiplier=VO, target=target)
        session = run(text, season=3)
        self.assertTrue(advise(state("battle_stage", FLUSH, mental=220, **stage), session)["zone"])
        self.assertFalse(advise(state("battle_stage", FLUSH, mental=400, **stage), session)["zone"])
        self.assertFalse(advise(state("battle_stage", FLUSH, mental=220, **stage), run(season=3))["zone"])

    def test_face_down_cards_leave_with_a_play(self):
        battle = state("battle_stage", FLUSH, confirm_left=4, change_left=2, multiplier=VO, zone="used")
        for i in (5, 6, 7):
            battle["battle"]["hand"][i].update(hidden=True, position=None, rank=None)
        text = "最初の手札が、裏向きで配られる"
        small = advise(battle, run(text))
        self.assertEqual((small["kind"], small["cards"]), ("play", [0, 1, 2, 3, 4]))
        for i, (p, r) in enumerate((("S", 9), ("L", 9), ("O", 4), ("N", 12), ("S", 2))):
            battle["battle"]["hand"][i].update(position=p, rank=r)
        battle["battle"]["target"] = {"tier": "success", "gap": 100, "success": 100, "great": None}
        pair = advise(battle, run(text))
        self.assertEqual((pair["kind"], pair["role"]), ("play", "pair"))
        self.assertTrue({0, 1, 5, 6, 7} == set(pair["cards"]))
        # Every draw face down: a change only brings more backs.
        self.assertEqual(advise(battle, run("新たに引くフォトカードは、すべて裏向きになる"))["kind"], "play")

    def test_the_games_own_line_names_the_locked_role(self):
        session = apply(run(None, season=2, week=8), "battle_stage", {"battle": {"locked_role": "straight"}})
        self.assertEqual(session["stage_rules"]["effect_text"], ROLE_LOCK_TEXT)
        battle = state("battle_stage", "^S9 ^L9 O2 N3 S4 L5 O6 NK", turn=3, multiplier=VO, locked_role="straight")
        RoleHistory().observe("battle_stage", battle["battle"], session)
        self.assertEqual(session["stage_roles"], ["straight"])
        self.assertEqual(advise(battle, session)["role"], "straight")
        chosen = selected_play(battle, session)
        self.assertEqual((chosen["role"], chosen["points"], chosen["legal"]), ("pair", 0, False))

    def test_a_locked_stage_changes_for_the_locked_role_only(self):
        rng = random.Random(9)
        rules = score.Rules(stage_multiplier=Decimal(5))
        for _ in range(40):
            hand = tuple(score.Card(rng.choice("SLON"), rng.randint(1, 13), wild=rng.random() < .1) for _ in range(8))
            for role in ("pair", "two_pair", "straight", "flush"):
                full = [p.points for p in score.best_plays(hand, rules, limit=None) if p.role == role]
                self.assertEqual(roles._locked_points(hand, rules, role), max(full, default=0))
        # Four of 3-7 and three kings: keeping the kings earns more in general, nothing on a straight-only stage.
        cards = tuple(score.Card(p, r) for p, r in (("S", 13), ("L", 13), ("O", 13), ("N", 3), ("S", 4), ("L", 5), ("O", 6), ("N", 10)))
        kings, run_ = ((1, 2, 3), (4, 5, 6, 7, 8), "straight"), ((4, 5, 6, 7), (1, 2, 3, 8), "straight")
        self.assertEqual(roles.evaluate_changes(cards, rules, [kings, run_])["discard"], kings[1])
        self.assertEqual(roles.evaluate_changes(cards, rules, [kings, run_], locked_role="straight", sample_count=96)["discard"], run_[1])

    def test_popup_text_never_replaces_a_known_effect(self):
        session = run("初期手札数-1", season=4, week=3)
        board = {"kind": "ステージ", "season": 4, "week": 3, "stage_rules": {"effect_text": "688.239pt5圆+172"}}
        self.assertEqual(apply(session, "week_board", {"board": board})["stage_rules"]["effect_text"], "初期手札数-1")
        self.assertIsNone(public(run("688.239pt5圆+172"))["stage_effect"])
        self.assertEqual(public(run("見たことのない効果"))["stage_effect"]["level"], "unknown")
        board["stage_rules"]["effect_text"] = "確定回数-1"
        self.assertEqual(apply(session, "week_board", {"board": board})["stage_rules"]["effect_text"], "確定回数-1")


FLUSH = "S10 S9 S7 S5 S2 L3 O4 N6"


class InsightOrderTests(unittest.TestCase):
    HELD = ["完璧な統一感", "天性のセンス", "アピールテクニック"]   # ×1.5 flush, +8, +40 technique per number

    def test_multipliers_go_after_additions(self):
        self.assertEqual(effects.recommended_order(self.HELD), ["天性のセンス", "アピールテクニック", "完璧な統一感"])
        self.assertEqual(effects.recommended_order(["天性のセンス", "ブレないテクニック"]), ["天性のセンス", "ブレないテクニック"])
        # 0.5 × one two-star 心得 (itself not) halves: it belongs before the additions.
        self.assertEqual(effects.recommended_order(["センスの芽生え", "天性のセンス", "ふたつの共鳴"])[0], "ふたつの共鳴")
        self.assertIsNone(effects.recommended_order(["天性のセンス", None]))
        shown = public(run("手札や心得の順番を入れ替えることができない", self.HELD))["insight_order"]
        self.assertEqual((shown["changed"], shown["fixed"]), (True, True))
        unread = dict(run(None, self.HELD), insight_count=4)
        self.assertIsNone(public(unread)["insight_order"])

    def test_the_trial_data_prices_every_order_like_the_scorer(self):
        from itertools import permutations

        battle = state("battle_stage", FLUSH, confirm_left=1, change_left=0, multiplier=VO)
        order = advise(battle, run(None, self.HELD))["order"]
        points = {}
        for names in permutations(self.HELD):
            sense = order["sense"]
            for name in names:
                for op, value in order["steps"].get(name, ()):
                    sense = sense + value if op == "add" else sense * value
            points[names] = round(order["technique"] * sense * order["factor"])
            self.assertEqual(points[names], advise(battle, run(None, names))["expected"])
        best = tuple(effects.recommended_order(self.HELD))
        self.assertEqual(points[best], max(points.values()))
        self.assertEqual(order["gain"], points[best] - points[tuple(self.HELD)])

    def test_a_drag_on_the_bar_moves_the_names(self):
        rng = np.random.default_rng(3)
        art = {name: rng.integers(0, 255, (8, 8, 3)).astype(np.float32) for name in "ABCDE"}
        bar = lambda order: [art[name] for name in order]
        names, known, matched = icons.follow(bar("ABCDE"), "ABCDE", {}, None)
        self.assertEqual((known, matched), ({}, False))       # learned only from a bar that holds still
        names, known, _ = icons.follow(bar("ABCDE"), names, known, bar("ABCDE"))
        self.assertEqual(set(known), set("ABCDE"))
        names, known, matched = icons.follow(bar("BACDE"), names, known, bar("BACDE"))
        self.assertEqual((names, matched), (list("BACDE"), True))
        busy = [art["B"], art["A"] + 60, art["C"] + 60, art["D"], art["E"]]
        self.assertEqual(icons.follow(busy, names, known, busy)[0], names)
        # A newly learned one takes the only free place even when the player already moved it.
        fresh = {name: value for name, value in known.items() if name != "E"}
        self.assertEqual(icons.follow(bar("EBACD"), names, fresh, bar("EBACD"))[0], list("EBACD"))


class SelectedPlayTests(unittest.TestCase):
    def test_the_raised_cards_are_priced_with_everything_in_force(self):
        held = ["完璧な統一感", "天性のセンス"]
        battle = state("battle_stage", "^S10 ^S9 ^S7 ^S5 ^S2 L3 O4 N6", confirm_left=2, multiplier=VO, mental=500,
                       target={"tier": "success", "gap": 5000, "success": 5000, "great": 9000})
        chosen = selected_play(battle, run(None, held))
        expected = int(Decimal(113) * (Decimal(4) * Decimal("1.5") + 8) * 5)
        self.assertEqual((chosen["cards"], chosen["role"], chosen["points"]), ([0, 1, 2, 3, 4], "flush", expected))
        self.assertEqual(chosen["zone_points"], int(expected * 1.5))
        self.assertEqual(chosen["after"], {"tier": "success", "gap": 4000 - (expected - 5000)})
        self.assertEqual(set(chosen["gains"]), set(held))
        self.assertGreater(chosen["order"]["gain"], 0)
        self.assertIsNone(selected_play(state("battle_stage", FLUSH, multiplier=VO), run()))

    def test_a_selection_the_stage_refuses_scores_nothing(self):
        battle = state("battle_stage", "^SK ^LQ ^OJ S2 L3 O4 N6 N7", multiplier=VO)
        chosen = selected_play(battle, run("選んだフォトカードの合計ランクが30以下でないと確定できない"))
        self.assertEqual((chosen["points"], chosen["legal"], chosen["role"]), (0, False, "high_card"))


SAMPLES = ROOT / "dev_assets/private/stage283/samples/20261224"


@unittest.skipUnless((SAMPLES / "223606-790-no_advice.png").is_file(), "private capture missing")
class LiveHandTests(unittest.TestCase):
    """Frames of the player's own run on 2026-12-24 that gave no advice."""

    @classmethod
    def setUpClass(cls):
        from tests.test_stage283_watch_worker import worker

        try:
            cls.read = staticmethod(worker.CachedReader(worker.maa_line_reader(worker.model_dir())))
        except (RuntimeError, ImportError) as error:
            raise unittest.SkipTest(str(error))

    def battle(self, name):
        from PIL import Image

        from agent.core.stage283_read import read_battle
        return read_battle(np.asarray(Image.open(SAMPLES / name).convert("RGB")), self.read, kind="stage")

    def test_a_nine_card_hand_ending_in_a_heart_and_the_dark_zone_button(self):
        battle, missing = self.battle("223606-790-no_advice.png")
        self.assertEqual([(c["position"], c["rank"]) for c in battle["hand"]], [
            ("S", 1), ("O", 1), ("S", 11), ("L", 10), ("L", 8), ("N", 8), ("N", 7), ("L", 5), ("N", 4)])
        self.assertEqual((battle["zone"], missing), ("short", []))

    def test_the_locked_role_line(self):
        battle, _ = self.battle("223623-280-no_advice.png")
        self.assertEqual(battle["locked_role"], "straight")
        self.assertEqual([c["index"] for c in battle["hand"] if c["selected"]], [2, 3, 4, 5])

    def test_an_average_stage_needs_no_attribute_for_its_multiplier(self):
        from unittest import mock

        from PIL import Image

        from agent.core import stage283_read as reader
        frame = np.asarray(Image.open(SAMPLES / "223606-790-no_advice.png").convert("RGB"))
        with mock.patch.object(reader, "read_attr_icon", return_value=None):
            self.assertIsNone(reader.read_battle(frame, self.read, kind="stage")[0]["multiplier"])
            found = reader.read_battle(frame, self.read, kind="stage", average=True)[0]["multiplier"]
        self.assertEqual(found, {"attr": None, "value": 6})
        # Explicit 「平均」 label in BOX_ATTR_LABEL reads multiplier even when average=False.
        def avg_read(crop):
            if crop.shape[:2] == (reader.BOX_ATTR_LABEL[3] - reader.BOX_ATTR_LABEL[1],
                                   reader.BOX_ATTR_LABEL[2] - reader.BOX_ATTR_LABEL[0]):
                return [("平均", 0.95)]
            if crop.shape[:2] == (reader.BOX_MULTIPLIER[3] - reader.BOX_MULTIPLIER[1],
                                   reader.BOX_MULTIPLIER[2] - reader.BOX_MULTIPLIER[0]):
                return [("6", 0.95)]
            return []
        with mock.patch.object(reader, "read_attr_icon", return_value=None):
            found_label = reader.read_battle(frame, avg_read, kind="stage", average=False)[0]["multiplier"]
        self.assertEqual(found_label, {"attr": None, "value": 6})

    def test_dimmed_face_down_backs_and_grid_fallback(self):
        from agent.core import stage283_read as reader

        def draw_back(img, left, top, scale=1.0):
            # Dark border above top row so _border_top finds it.
            img[top - 3:top, left:left + reader.CARD_W] = (40, 40, 40)
            # Neutral top edge (white when lit, grey when dimmed).
            edge = int(round(240 * scale))
            img[top:top + 3, left:left + reader.CARD_W] = (edge, edge, edge)
            # Light-blue gingham body.
            img[top + 3:top + reader.CARD_H, left:left + reader.CARD_W] = (
                int(round(165 * scale)), int(round(205 * scale)), int(round(242 * scale))
            )

        frame = np.full((720, 1280, 3), 30, dtype=np.uint8)
        left0, step = reader.hand_layout(8)
        for i in range(8):
            raised = i in (0, 1, 2)
            draw_back(frame, int(round(left0 + step * i)), reader.TOP_RAISED if raised else reader.TOP_LOWERED,
                      scale=1.0 if raised else 0.6)
        self.assertGreaterEqual(
            reader._back_share(frame, int(round(left0 + step * 5)), reader.TOP_LOWERED, int(step), level=144.0),
            reader.BACK_BLUE_MIN,
        )
        hand = reader.read_hand(frame, lambda crop: [])
        self.assertIsNotNone(hand)
        self.assertEqual(len(hand), 8)
        self.assertTrue(all(c.get("hidden") for c in hand))
        self.assertEqual([c["index"] for c in hand if c["selected"]], [0, 1, 2])

        # Partial dealing frame (4 cards inside an 8-card span with an adjacent neighbour) must stay None.
        partial = np.full((720, 1280, 3), 30, dtype=np.uint8)
        l4, s4 = reader.hand_layout(4)
        for i in range(4):
            draw_back(partial, int(round(l4 + s4 * i)), reader.TOP_LOWERED, scale=1.0)
        draw_back(partial, int(round(l4 + s4 * 4)), reader.TOP_LOWERED, scale=1.0)
        self.assertIsNone(reader._layout_slots_with_backs(partial, 4))

    def test_dim_wide_fan_never_fits_an_eight_card_subgrid(self):
        from agent.core import stage283_read as reader

        left, step = reader.hand_layout(20)
        top = reader.TOP_LOWERED
        for seam in (95, 105, 145):
            frame = np.full((720, 1280, 3), 30, dtype=np.uint8)
            for i in range(20):
                x = round(left + step * i)
                frame[top:top + 3, x:x + reader.CARD_W] = 144
                frame[top + 3:top + reader.CARD_H, x:x + reader.CARD_W] = (99, 123, 145)
                frame[top:top + reader.CARD_H, x - 1] = seam
            hand = reader.read_hand(frame, lambda crop: [])
            if seam == 145:
                self.assertIsNone(hand)
            else:
                self.assertEqual(len(hand), 20)
                self.assertTrue(all(c["hidden"] for c in hand))

    def test_twenty_cards_with_raised_ones(self):
        """The frames of the two stops of 2026-12-25: a raised card runs over the next three 35 px strips, and the tap box of
        a card must stay on its own strip."""
        from PIL import Image

        from agent.core.stage283_auto import card_target
        from agent.core.stage283_exec import choose_slot
        from agent.core.stage283_read import read_hand
        runs = ROOT / "dev_assets/private/stage283/auto-runs"
        for name, raised in (("20261225T172847-a5da80315beb", [10]), ("20261225T172914-c0c7c9da8eeb", [9, 14])):
            path = runs / f"{name}-no_change_tap_card.png"
            if not path.is_file():
                self.skipTest("private capture missing")
            hand = read_hand(np.asarray(Image.open(path).convert("RGB")), self.read)
            self.assertEqual([c["rank"] for c in hand], [1, 1, 13, 13, 13, 12, 11, 11, 10, 9, 9, 8, 7, 7, 6, 5, 5, 3, 3, 3])
            self.assertEqual([c["index"] for c in hand if c["selected"]], raised)
            for card in hand[:-1]:
                x, _, w, _ = choose_slot("tap_card", card_target(card)).rect
                left = 160.5 + 34.85 * card["index"]          # measured on the frame
                self.assertTrue(left + 5 <= x and x + w <= left + 34.85 - 5, (card["index"], x))


if __name__ == "__main__":
    unittest.main()
