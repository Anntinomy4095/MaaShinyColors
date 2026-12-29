import unittest

from agent.core import stage283_score as score
from agent.core.stage283_policy import advise, no_draw, strategy_of
from agent.core.stage283_session import empty_session

RANKS = {"A": 1, "J": 11, "Q": 12, "K": 13}


def hand(text):
    """'^S10 O10x ...': ^ raised, position, rank, x = debuff ring (labels.json notation)."""
    cards = []
    for index, token in enumerate(text.split()):
        selected, debuffed = token.startswith("^"), token.endswith("x")
        token = token.strip("^x")
        cards.append({"index": index, "position": token[0], "rank": RANKS.get(token[1:]) or int(token[1:]),
                      "selectable": True, "selected": selected, "marks": ["x"] if debuffed else [],
                      "box": [100 * index, 387, 86, 178]})
    return cards


def state(screen, cards, **battle):
    values = {"turn": 1, "confirm_left": 5, "change_left": 2, "mental": 500, "zone": "available",
              "multiplier": None, "target": None, "hand": hand(cards)}
    values.update(battle)
    return {"screen": screen, "battle": values}


FIRST_LESSON = "S10 O10 N10 N7 L6 O6 N6 S5"   # Dec 2 frame 210


class Stage283PolicyTests(unittest.TestCase):
    def test_score_gap_resets_when_crossing_success(self):
        from agent.core.stage283_policy import score_delta

        # Historical runs, assuming the thresholds recorded for each season.
        for success, great, gap, remaining, gained in (
            (50000, 75000, 21752, 9936, 36816),
            (250000, 375000, 30580, 95910, 59670),
            (400000, 600000, 400000, 124032, 475968),
        ):
            before = {"tier": "success", "gap": gap, "success": success, "great": great}
            after = {"tier": "great", "gap": remaining}
            self.assertEqual(score_delta(before, after), gained)
            self.assertIsNone(score_delta(dict(before, great=None), after))
            self.assertIsNone(score_delta(before, dict(after, great=great + 10)))

    def test_full_width_stage_effects_and_unreadable_multiplier(self):
        from agent.core.stage283_read import stage_rules_from_text

        self.assertEqual(stage_rules_from_text("確定できる枚数 － １")["confirm_max"], 4)
        session = dict(empty_session(), stage_rules=stage_rules_from_text("合計ランクが ３０ 以下"))
        battle = state("battle_stage", FIRST_LESSON, multiplier={"value": 0})
        self.assertIsNone(advise(battle, session))
        battle["battle"]["multiplier"]["value"] = 2
        chosen = advise(battle, session)["cards"]
        self.assertLessEqual(sum(battle["battle"]["hand"][i]["rank"] for i in chosen), 30)

    def test_last_confirm_rescues_success_even_when_great_is_unreachable(self):
        for season in (2, 3, 4):
            session = dict(empty_session(), season=season)
            stage = state("battle_stage", "S2 S4 S6 S8 L7 OJ NQ NK", confirm_left=1, change_left=2,
                          multiplier={"attr": "Vo", "value": 2}, zone="used")
            base = advise(dict(stage, battle=dict(stage["battle"], change_left=0)), session)["expected"]
            stage["battle"].update(zone="available", target={"tier": "success", "gap": base + 1,
                                                           "success": 5000, "great": 80000})
            result = advise(stage, session)
            self.assertEqual((result["zone"], result["kind"], result["after"]["tier"]), (True, "play", "success"))
            stage["battle"]["target"]["gap"] = base
            result = advise(stage, session)
            self.assertEqual((result["zone"], result["kind"]), (False, "play"))

    def test_disabled_insight_is_rescored_only_from_turn_two(self):
        session = dict(empty_session(), insights=["アピールテクニック"], insight_count=1)
        session["stage_rules"]["effect_text"] = "2ターン目以降の各ターン、1枚の心得の効果が無効になる"
        stage = state("battle_stage", "S2 S4 S6 S8 S10 OJ NQ NK", confirm_left=1, change_left=0,
                      multiplier={"attr": "Vo", "value": 2})
        baseline = advise(stage, empty_session())["expected"]
        self.assertGreater(advise(stage, session)["expected"], baseline)
        stage["battle"]["turn"] = 2
        result = advise(stage, session)
        self.assertEqual(result["expected"], baseline)
        self.assertIn("实际失效的心得", result["unmodelled"])
        session.update(insights=["アピールテクニック", "ブレないテクニック"], insight_count=2)
        individual = [advise(stage, dict(empty_session(), insights=[name]))["expected"] for name in session["insights"]]
        self.assertEqual(advise(stage, session)["expected"], sum(individual) / 2)

    def test_auto_exchange_respects_forced_and_linked_cards(self):
        stage = state("battle_stage", "S2 S4 S6 S8 S10 L2 O5 N7", confirm_left=3,
                      multiplier={"attr": "Vo", "value": 2}, target={"tier": "success", "gap": 500000})
        session = dict(empty_session(), insights=["背水の陣"])
        session["stage_rules"]["effect_text"] = "選んだフォトカードと同ランクのフォトカードが強制的に選択される"
        stage["battle"]["hand"][5]["rank"] = 3
        self.assertEqual(advise(stage, session)["cards"], [5, 6, 7])
        stage["battle"]["hand"][7]["rank"] = 3
        self.assertEqual(advise(stage, session)["cards"], [5, 6, 7])
        session["stage_rules"]["effect_text"] = "手札からランダムにフォトカードが1枚、強制的に選ばれる"
        stage["battle"]["forced_cards"] = [0]
        advice = advise(stage, session)
        self.assertEqual(advice["kind"], "play")
        self.assertIn(0, advice["cards"])

    def test_observed_deck_contributes_only_net_shortfall_and_confirmed_bonus_threshold(self):
        session = dict(empty_session(), insights=["過去からのエール", "ボーナスシナジー"])
        lesson = state("battle_lesson", "S2 S4 S6 S8 S10 OJ NQ NK", confirm_left=1, change_left=0)
        session["deck"] = {"added": [{}] * 8, "deleted": 10, "bonus_cards": 8}
        explicit = dict(lesson, battle=dict(lesson["battle"], library_shortfall=2, library_cards_with_bonus=8))
        reference = advise(explicit, dict(session, deck=None))
        self.assertEqual(advise(lesson, session)["expected"], reference["expected"])
        session["deck"]["bonus_cards"] = 7
        self.assertLess(advise(lesson, session)["expected"], reference["expected"])
        self.assertIn("ボーナスシナジー", advise(lesson, session)["unmodelled"])

    def test_the_advised_play_explains_its_points(self):
        names = ["スーパーテクニシャン", "輝くワントーン", "センスの芽生え", "一対一"]
        run = dict(empty_session(), insights=names, insight_count=4)
        lesson = state("battle_lesson", "S2 S4 S6 S8 S10 OJ NQ NK", confirm_left=1, change_left=0)
        a = advise(lesson, run)
        self.assertEqual((a["kind"], a["role"]), ("play", "flush"))
        terms, gains = a["terms"], a["gains"]
        self.assertEqual(int(terms["technique"] * terms["sense"] * terms["zone"]), a["expected"])
        self.assertEqual(list(gains), names)
        self.assertEqual(gains["一対一"], 0)                          # a pair bonus adds nothing to this flush
        for name in names:
            left = [n for n in names if n != name]
            self.assertEqual(gains[name], a["expected"] - advise(lesson, dict(run, insights=left, insight_count=3))["expected"])
        # Points that are only an average over an unknown inactive insight are not broken down.
        stage = state("battle_stage", "S2 S4 S6 S8 S10 OJ NQ NK", turn=2, multiplier={"attr": "Vo", "value": 2}, change_left=0)
        self.assertIn("gains", advise(stage, run))
        unsure = dict(run, stage_rules={"effect_text": "ランダムに心得の効果が無効になる"})
        self.assertNotIn("gains", advise(stage, unsure))

    def test_no_draw_reserves_four_kind_for_peak_and_recomputes_last_turn(self):
        run = empty_session()
        run.update(season=3, multipliers={"Da": 6, "Vi": 3}, lessons={"3-1": "Da", "3-4": "Da"})
        run["stage_rules"]["effect_text"] = "20枚"
        st = state("battle_stage", "SA SK LK NK SQ LQ O10 S10 N8 S7 L7 N7 S6 L6 O5 S4 L4 O4 N4 S2",
                   turn=2, confirm_left=4, multiplier={"attr": "Vo", "value": 1}, scored_roles=[])
        a = advise(st, run)
        self.assertEqual((a["kind"], a["role"], a["expected"]), ("play", "pair", 64))
        self.assertGreater(a["plan_total"], 9645)
        immediate = dict(st, battle=dict(st["battle"], target={"tier": "success", "gap": 510}))
        finish = advise(immediate, run, {"goal": "success"})
        self.assertGreaterEqual(finish["expected"], 510)
        self.assertFalse(finish["zone"])
        run.update(insights=["カーテンコールの奇跡", "アンコール"], insight_count=2)
        self.assertGreater(advise(st, run)["plan_total"], a["plan_total"])
        small = state("battle_stage", "S2 O7", turn=4, confirm_left=2, multiplier={"attr": "Vo", "value": 1},
                      scored_roles=[], target={"tier": "success", "gap": 99999})
        a = advise(small, run)
        self.assertEqual((a["kind"], a["cards"]), ("play", [0]))
        self.assertEqual(a["plan_total"], int(12 + 17 * 2 * 1.4 * 6))

    def test_readonly_lock_is_proved_by_raised_cards_and_points(self):
        from agent.core.stage283_policy import RoleHistory, missing_locked_role
        run = empty_session()
        run["stage_rules"]["effect_text"] = "1種類の役しか"
        history = RoleHistory()
        first = state("battle_stage", "^S7 ^O7 N9", target={"current": 0})
        history.observe(first["screen"], first["battle"], run)
        second = state("battle_stage", "S9 L9 N9 S5 O5", turn=2, confirm_left=4,
                       multiplier={"attr": "Vo", "value": 3}, target={"current": 68})
        history.observe(second["screen"], second["battle"], run)
        self.assertFalse(missing_locked_role(second, run))
        self.assertEqual(advise(second, run)["role"], "pair")

    def test_encore_tracks_scoring_selection_and_never_a_suggestion(self):
        from agent.core.stage283_policy import RoleHistory
        run = dict(empty_session(), insights=["アンコール"], insight_count=1)
        history = RoleHistory()
        def observe(cards, turn, gap, tier="success"):
            st = state("battle_lesson", cards, turn=turn, confirm_left=6 - turn, change_left=0,
                       target={"tier": tier, "gap": gap})
            history.observe(st["screen"], st["battle"], run)
            return st
        first = observe("^S7 ^O7 S9 L9 N9", 1, 7000)
        self.assertEqual(advise(first, run)["role"], "full_house")
        self.assertNotIn("scored_roles", observe("S7 L7", 2, 7000)["battle"])
        next_turn = observe("S7 L7", 2, 5516)
        self.assertEqual(next_turn["battle"]["scored_roles"], ["pair"])
        self.assertEqual(advise(next_turn, run)["expected"], round(34 * 2 * 1.4))
        observe("^S7 ^O7 ^N7", 2, 5516)
        self.assertEqual(observe("S7 L7", 3, 20, "great")["battle"]["scored_roles"], ["pair"])
        history.observe("week_board", None, run)
        self.assertNotIn("scored_roles", observe("S7 L7", 3, 10)["battle"])
        observe("^S7 ^O7", 1, 7000)
        observe("S7 O7", 1, 7000)
        self.assertNotIn("scored_roles", observe("S7 L7", 2, 5000)["battle"])

    def test_rank_sum_limit_keeps_plays_at_or_under_thirty(self):
        cards = (score.Card("S", 1), score.Card("L", 1), score.Card("S", 12), score.Card("O", 11), score.Card("N", 10),
                 score.Card("S", 5), score.Card("L", 5), score.Card("O", 5), score.Card("N", 2))
        plays = score.best_plays(cards, score.Rules(rank_sum_max=30))
        self.assertTrue(plays)
        for play in plays:
            self.assertLessEqual(sum(cards[slot - 1].rank for slot in play.selected), 30)
        self.assertEqual(plays[0].role, "full_house")
        self.assertIsNone(score.score_selection(cards, (3, 4, 5), score.Rules(rank_sum_max=30)))

    def test_a_hand_size_insight_still_draws(self):
        # 自慢の引き出し (初期手札+1) deals 9 cards every turn; only the 20-card effect or a larger hand has no draws.
        self.assertFalse(no_draw(9, "毎ターンメンタルダメージが30発生する"))
        self.assertFalse(no_draw(10, None))
        self.assertTrue(no_draw(20, None))
        self.assertTrue(no_draw(10, "20枚のフォトカードを手札に加え、山札から引くことはできない"))

    def test_big_stage_play_takes_zone_before_the_last_confirm(self):
        stage = dict(multiplier={"attr": "Vo", "value": 1}, change_left=0, confirm_left=4, mental=300)
        big = advise(state("battle_stage", FIRST_LESSON, target={"gap": 1500, "tier": "success"}, **stage), empty_session())
        self.assertTrue(big["zone"])
        small = advise(state("battle_stage", FIRST_LESSON, target={"gap": 90000, "tier": "success"}, **stage),
                       empty_session())
        self.assertFalse(small["zone"])

    def test_role_locked_stage_plays_only_the_first_scored_role(self):
        session = empty_session()
        session["stage_rules"]["effect_text"] = "このレッスン・ステージでは、1種類の役しか得点されない"
        stage = dict(multiplier={"attr": "Vo", "value": 1}, change_left=2)
        first = advise(state("battle_stage", FIRST_LESSON, **stage), session)
        self.assertIsNone(first["locked"])
        session["stage_roles"] = ["pair"]
        locked = advise(state("battle_stage", FIRST_LESSON, **stage), session)
        self.assertEqual((locked["kind"], locked["role"], locked["locked"]), ("play", "pair", "pair"))
        session["stage_roles"] = ["four_kind"]
        none = advise(state("battle_stage", FIRST_LESSON, **stage), session)
        self.assertEqual((none["kind"], none["role"]), ("change", "discard"))
        none = advise(state("battle_stage", FIRST_LESSON, **dict(stage, change_left=0)), session)
        self.assertEqual((none["kind"], none["expected"]), ("play", 0))

    def test_mid_stage_role_lock_without_history_continues_without_claiming_a_score(self):
        session = empty_session()
        session["stage_rules"]["effect_text"] = "このレッスン・ステージでは、1種類の役しか得点されない"
        stage = state("battle_stage", FIRST_LESSON, turn=2, multiplier={"attr": "Vo", "value": 2})
        unknown = advise(stage, session)
        self.assertEqual(unknown["kind"], "play")
        self.assertTrue(unknown["cards"])
        self.assertIsNone(unknown["expected"])
        self.assertIsNone(unknown["locked"])
        self.assertFalse(unknown["zone"])
        self.assertIn("role_lock_unknown", unknown["unmodelled"])
        session["stage_zero_roles"] = [unknown["role"]]
        retry = advise(stage, session)
        self.assertNotEqual(retry["role"], unknown["role"])
        self.assertIsNone(retry["expected"])
        self.assertFalse(retry["zone"])
        # Even if every role has already failed, the strategy still has a legal action.
        session["stage_zero_roles"] = list(score.ROLE_PRIORITY)
        self.assertTrue(advise(stage, session)["cards"])
        # Only the continuous executor has a verified role; the same hand must keep playing that role.
        session["stage_roles"] = ["pair"]
        self.assertEqual(advise(stage, session)["role"], "pair")
        session.pop("stage_roles")
        # A change leaves TURN at 1 even if change_left fell; there is no role to recover yet.
        stage["battle"].update(turn=1, change_left=1)
        self.assertIsNotNone(advise(stage, session))
        stage["battle"]["turn"] = 2
        stage["screen"] = "battle_lesson"
        self.assertIsNotNone(advise(stage, session))
        stage["screen"] = "battle_stage"
        session["stage_rules"]["effect_text"] = "毎ターンメンタルダメージが30発生する"
        self.assertIsNotNone(advise(stage, session))

    def test_locked_role_search_is_not_truncated_and_small_hands_still_have_legal_actions(self):
        session = empty_session()
        session["stage_rules"]["effect_text"] = "このレッスン・ステージでは、1種類の役しか得点されない"
        session["stage_roles"] = ["pair"]
        cards = "S2 S3 S4 S5 S6 S7 S8 S9 S10 SJ SQ SK SA L2 L3 L4 L5 L6 L7 L8"
        stage = state("battle_stage", cards, turn=2, change_left=0, multiplier={"attr": "Vo", "value": 1})
        scored = tuple(score.Card(c["position"], c["rank"]) for c in stage["battle"]["hand"])
        self.assertFalse(any(p.role == "pair" for p in score.best_plays(scored, limit=60)))
        self.assertEqual(advise(stage, session)["role"], "pair")
        session["stage_roles"] = ["four_kind"]
        for count in (1, 2, 3):
            for changes in (0, 2):
                small = state("battle_stage", " ".join("S2 L3 O4".split()[:count]),
                              turn=2, change_left=changes, multiplier={"attr": "Vo", "value": 1})
                advice = advise(small, session)
                self.assertTrue(advice["cards"])
                self.assertFalse(advice["zone"])
                if advice["kind"] == "play":
                    chosen = tuple(i + 1 for i in advice["cards"])
                    hand_cards = tuple(score.Card(c["position"], c["rank"]) for c in small["battle"]["hand"])
                    self.assertIsNotNone(score.score_selection(hand_cards, chosen))

    def test_role_lock_with_short_hand_falls_back_to_legal_play(self):
        session = empty_session()
        session["stage_rules"].update(effect_text="1種類の役しか得点されない", confirm_exact=5)
        stage = state("battle_stage", "S2 L3 O4", turn=2, multiplier={"attr": "Vo", "value": 1})
        out = advise(stage, session)
        self.assertIsNotNone(out)
        self.assertIn(out["kind"], ("change", "play"))
        self.assertTrue(out["cards"])
        self.assertTrue(set(out["cards"]).issubset({0, 1, 2}))
        self.assertIn("fallback_play", out["unmodelled"])

    def test_known_locked_role_uses_zone_only_when_it_can_finish_a_verified_goal(self):
        session = empty_session()
        session["stage_rules"]["effect_text"] = "1種類の役しか得点されない"
        session["stage_roles"] = ["pair"]
        stage = state("battle_stage", FIRST_LESSON, turn=2, confirm_left=1, multiplier={"attr": "Vo", "value": 2})
        base = advise(stage, session)
        self.assertFalse(base["zone"])
        stage["battle"]["target"] = {"tier": "great", "gap": base["expected"] + 1}
        self.assertTrue(advise(stage, session)["zone"])
        stage["battle"]["mental"] = 200
        self.assertFalse(advise(stage, session)["zone"])
        stage["battle"].update(mental=500, target={"tier": "great", "gap": base["expected"] * 10})
        self.assertFalse(advise(stage, session)["zone"])

    def test_face_down_hand_plays_five_blind_and_scores_only_shown_cards(self):
        blind = state("battle_lesson", FIRST_LESSON)
        for card in blind["battle"]["hand"]:
            card.update(rank=None, position=None, hidden=True)
        advice = advise(blind, empty_session())
        self.assertEqual((advice["kind"], advice["cards"]), ("change", [0, 1, 2, 3, 4]))
        blind["battle"]["change_left"] = 0
        advice = advise(blind, empty_session())
        self.assertEqual((advice["kind"], advice["cards"], advice["role"], advice["zone"]), ("play", [0, 1, 2, 3, 4], "blind", False))
        mixed = state("battle_lesson", FIRST_LESSON, change_left=0)
        for index in (1, 3):
            mixed["battle"]["hand"][index].update(rank=None, position=None, hidden=True)
        advice = advise(mixed, empty_session())
        self.assertEqual(advice["kind"], "play")
        self.assertTrue(advice["cards"])
        self.assertFalse({1, 3} & set(advice["cards"]))
        # with changes left and the goal out of reach, the face-down cards go first
        mixed["battle"].update(change_left=2, target={"current": 0, "success": 99999, "great": None, "tier": "success", "gap": 99999})
        advice = advise(mixed, empty_session())
        self.assertEqual(advice["kind"], "change")
        self.assertTrue({1, 3} <= set(advice["cards"]))

    def test_first_lesson_full_house_and_zone_on_the_last_confirm(self):
        advice = advise(state("battle_lesson", FIRST_LESSON, target={"current": 0, "success": 600, "great": None,
                                                                     "tier": "success", "gap": None}),
                        empty_session())
        self.assertEqual((advice["kind"], advice["role"], advice["expected"]), ("play", "full_house", 528))
        self.assertEqual(advice["cards"], [0, 1, 2, 4, 5])
        self.assertEqual(advice["after"], {"tier": None, "gap": 72})
        self.assertFalse(advice["zone"])
        self.assertIn(advice["role"], score.ROLE_PRIORITY)
        self.assertTrue(all(item["role"] in score.ROLE_PRIORITY for item in advice["alternatives"]))
        self.assertEqual(advice["highlight"][0], [0, 387, 86, 178])

        # Observed: 132 x 4 x 1.5 = 792 with Zone; only on the last confirm and only when it turns a miss into a pass.
        last = advise(state("battle_lesson", FIRST_LESSON, confirm_left=1, target={"gap": 700, "tier": "success"}),
                      empty_session())
        self.assertEqual((last["expected"], last["zone"], last["after"]), (792, True, {"tier": "success", "gap": 0}))
        self.assertTrue(last["keep_changes"])
        used = advise(state("battle_lesson", FIRST_LESSON, confirm_left=1, zone="used", change_left=0,
                            target={"gap": 700, "tier": "success"}), empty_session())
        self.assertEqual((used["expected"], used["zone"]), (528, False))
        # with changes left and no way to reach, change (without a flush draw: keep the full house, change the rest)
        fish = advise(state("battle_lesson", FIRST_LESSON, confirm_left=1, zone="used",
                            target={"gap": 700, "tier": "success"}), empty_session())
        self.assertEqual(fish["kind"], "change")
        self.assertFalse(set(fish["cards"]) & {0, 1, 2, 4, 5})

    def test_debuffed_cards_form_roles_but_score_nothing(self):
        # Dec 2 frame 1132 (S2: every letter card debuffed): observed 90 x 10 x Vi2 = 1,800.
        session = empty_session()
        session["insights"] = ["センスの急成長", "フィルムに焼き付く一瞬", "重要な一歩目", "撮影OK！", "主役はみんな！"]
        session["insight_count"] = 5
        advice = advise(state("battle_stage", "OQx OJx S9x O9x N3x S2x L2x N2x", confirm_left=4, change_left=None,
                              multiplier={"attr": "Vi", "value": 2}, target={"gap": 49200, "tier": "success"}),
                        session)
        self.assertEqual((advice["role"], advice["expected"], advice["cards"]), ("full_house", 1800, [2, 3, 5, 6, 7]))
        self.assertEqual(advice["unmodelled"], [])

    def test_incomplete_readings_give_no_advice(self):
        session = empty_session()
        self.assertIsNone(advise(state("week_board", FIRST_LESSON), session))
        self.assertIsNone(advise(state("battle_lesson", FIRST_LESSON, hand=None), session))
        self.assertIsNone(advise(state("battle_lesson", FIRST_LESSON, confirm_left=None), session))
        self.assertIsNone(advise(state("battle_stage", FIRST_LESSON, multiplier=None), session))

    def test_stage_exact_card_rule_and_unknown_insights(self):
        session = empty_session()
        session["stage_rules"]["confirm_exact"] = 5
        cards = "SA L3 O5 N7 S9 LJ OK N2"
        exact = advise(state("battle_stage", cards, multiplier={"attr": "Vo", "value": 1}, change_left=0), session)
        self.assertEqual(len(exact["cards"]), 5)
        # The rule belongs to the stage; a lesson in the same week is free: on the last confirm only the scoring card goes,
        # earlier the weakest unused cards ride along as a free change.
        self.assertEqual(len(advise(state("battle_lesson", cards, change_left=0, confirm_left=1), session)["cards"]), 1)
        early = advise(state("battle_lesson", cards, change_left=0), session)
        last = advise(state("battle_lesson", cards, change_left=0, confirm_left=1), session)
        self.assertEqual((len(early["cards"]), early["role"], early["expected"]), (5, last["role"], last["expected"]))
        self.assertTrue(set(last["cards"]) <= set(early["cards"]))

        session = empty_session()
        session["insights"], session["insight_count"] = ["存在しない心得", None], 3
        advice = advise(state("battle_lesson", cards, change_left=0), session)
        self.assertEqual(sorted(advice["unmodelled"]), ["?", "?", "存在しない心得"])

    def test_change_advice_keeps_a_flush_draw_when_plays_cannot_reach(self):
        advice = advise(state("battle_lesson", "L2 L5 L9 LK S3 O7 N4 S8", confirm_left=3, change_left=2,
                              target={"gap": 20000, "tier": "success"}), empty_session())
        self.assertEqual(advice["kind"], "change")
        self.assertEqual(advice["keep"], [0, 1, 2, 3])
        self.assertEqual(advice["cards"], [4, 5, 6, 7])
        self.assertEqual((advice["role"], advice["expected"], advice["after"]), (None, None, None))
        self.assertIn(advice["alternatives"][0]["role"], score.ROLE_PRIORITY)
        # No changes left: play the best hand instead.
        self.assertEqual(advise(state("battle_lesson", "L2 L5 L9 LK S3 O7 N4 S8", confirm_left=3, change_left=0,
                                      target={"gap": 20000, "tier": "success"}), empty_session())["kind"], "play")

    def test_later_judges_weight_the_remaining_confirms(self):
        # TURN 3 judges Vo ×2; T4 is random (mean of known ×2 / ×6 = ×4), T5 the highest stat (Vi ×6).
        session = empty_session()
        session.update(season=1, lessons={"1-2": "Da", "1-4": "Vo"}, multipliers={"Vi": 6})
        stage = state("battle_stage", "L2 L5 L9 LK S3 O7 N4 S8", turn=3, confirm_left=3, change_left=2, zone="used",
                      multiplier={"attr": "Vo", "value": 2}, target={"gap": 200, "tier": "success"})
        flat, judged = advise(stage, empty_session()), advise(stage, session)
        self.assertEqual(judged["outlook"], [{"turn": 3, "attr": "Vo", "value": 2, "known": True},
                                             {"turn": 4, "attr": None, "value": 4.0, "known": False},
                                             {"turn": 5, "attr": "Vi", "value": 6, "known": True}])
        # +40 now: ×2 three times (120) falls short and changes; 40 × (1 + 2 + 3) = 240 is enough, so play
        self.assertEqual((flat["kind"], judged["kind"]), ("change", "play"))
        early = dict(stage, battle={**stage["battle"], "turn": 1, "confirm_left": 5})
        self.assertEqual([o["attr"] for o in advise(early, session)["outlook"]], ["Vo", None, "Vo", None, "Vi"])
        session["stage_rules"]["effect_text"] = "パフォーマンスptの計算に使用される基礎能力はVo、Da、Viの平均値になる"
        self.assertEqual({o["value"] for o in advise(stage, session)["outlook"]}, {2})   # the average effect: all alike

    def test_strategy_goal_and_style(self):
        self.assertEqual(strategy_of(None), {"goal": "great", "style": "balanced", "role_target": "auto"})
        self.assertEqual(strategy_of({"goal": "x", "style": "bold"}), {"goal": "great", "style": "bold", "role_target": "auto"})
        self.assertEqual(strategy_of({"role_target": "full_house"}), {"goal": "great", "style": "balanced", "role_target": "full_house"})
        self.assertEqual(strategy_of({"role_target": "invalid"}), {"goal": "great", "style": "balanced", "role_target": "auto"})
        lesson = lambda **battle: state("battle_lesson", FIRST_LESSON, **battle)
        # 成功 already reached (the screen shows the 大成功 tier): goal 成功 keeps the changes, goal 大成功 still aims.
        above = {"gap": 300, "tier": "great"}
        done = advise(lesson(confirm_left=3, target=above), empty_session(), {"goal": "success", "style": "balanced"})
        aim = advise(lesson(confirm_left=1, target={"gap": 700, "tier": "great"}), empty_session(), {"goal": "great"})
        self.assertTrue(done["keep_changes"])
        self.assertEqual(done["strategy"], {"goal": "success", "style": "balanced", "role_target": "auto"})
        self.assertTrue(aim["zone"])        # Zone turns the last confirm into reaching 大成功
        # 稳妥 spends Zone only to pass 成功, so not for 大成功
        safe = advise(lesson(confirm_left=1, target={"gap": 700, "tier": "great"}), empty_session(), {"style": "safe"})
        self.assertFalse(safe["zone"])
        # 积极 spends it whenever this play then reaches the goal, also before the last confirm
        early = lesson(confirm_left=3, target={"gap": 700, "tier": "success"})
        self.assertFalse(advise(early, empty_session(), {"style": "balanced"})["zone"])
        self.assertTrue(advise(early, empty_session(), {"style": "bold"})["zone"])
        # 积极 changes toward a flush while the goal is only just in reach; 均衡 plays
        tight = state("battle_lesson", "L2 L5 L9 LK S3 O7 N4 S8", confirm_left=3, change_left=2, zone="used",
                      target={"gap": 50, "tier": "success"})
        self.assertEqual(advise(tight, empty_session(), {"style": "balanced"})["kind"], "play")
        self.assertEqual(advise(tight, empty_session(), {"style": "bold"})["kind"], "change")

    def test_unreadable_mark_is_reported(self):
        cards = hand(FIRST_LESSON)
        cards[0]["marks"] = ["+t"]
        advice = advise({"screen": "battle_lesson", "battle": {"confirm_left": 5, "change_left": 0, "hand": cards,
                                                               "target": None}}, empty_session())
        self.assertIn("mark:+t", advice["unmodelled"])
        self.assertIsNone(advice["after"])

    def test_change_pacing_keeps_big_hands_and_last_change_early(self):
        # Made flush on TURN 1 must NOT be changed away even if projected score falls short of a huge target.
        flush_hand = "S2 S4 S6 S8 S10 L3 O5 N7"
        res = advise(state("battle_lesson", flush_hand, confirm_left=5, change_left=3,
                           target={"gap": 50000, "tier": "success"}), empty_session())
        self.assertEqual((res["kind"], res["role"]), ("play", "flush"))
        # Solid three-of-a-kind with only 1 change left early keeps the last change.
        trips = "S7 L7 O7 S2 L5 O9 N10 SK"
        res_trips = advise(state("battle_lesson", trips, confirm_left=4, change_left=1,
                                 target={"gap": 50000, "tier": "success"}), empty_session())
        self.assertEqual((res_trips["kind"], res_trips["role"]), ("play", "three_kind"))
        # Last turn still changes when short and changes remain.
        last = advise(state("battle_lesson", FIRST_LESSON, confirm_left=1, change_left=1, zone="used",
                            target={"gap": 700, "tier": "success"}), empty_session())
        self.assertEqual(last["kind"], "change")

    def test_balanced_lesson_zone_triggers_on_hard_big_hand_not_easy_one(self):
        flush_hand = "S2 S4 S6 S8 S10 L3 O5 N7"
        hard = advise(state("battle_lesson", flush_hand, confirm_left=5, change_left=0, mental=400,
                            target={"gap": 1500, "tier": "great"}), empty_session(), {"style": "balanced"})
        self.assertFalse(hard["zone"])  # 440 * 4 = 1760 >= 1500
        hardest = advise(state("battle_lesson", flush_hand, confirm_left=4, change_left=0, mental=400,
                               target={"gap": 1700, "tier": "great"}), empty_session(), {"style": "balanced"})
        self.assertTrue(hardest["zone"])  # 440 >= 425 (25%), 440 * 3 = 1320 < 1700
        low_mental = advise(state("battle_lesson", flush_hand, confirm_left=4, change_left=0, mental=299,
                                  target={"gap": 1700, "tier": "great"}), empty_session(), {"style": "balanced"})
        self.assertFalse(low_mental["zone"])

    def test_season_aware_zone_preservation(self):
        # S1 stage T1 MUST conserve Zone even when the play is >30% of the 4,000 goal.
        s1 = empty_session()
        s1["season"] = 1
        st = state("battle_stage", FIRST_LESSON, confirm_left=3, change_left=0, mental=400,
                   multiplier={"attr": "Vo", "value": 2}, target={"gap": 2500, "tier": "success"})
        self.assertFalse(advise(st, s1, {"style": "balanced"})["zone"])
        # S1 stage last turn uses Zone only when it turns a miss into passing 成功.
        st_last = state("battle_stage", FIRST_LESSON, confirm_left=1, change_left=0, mental=400,
                        multiplier={"attr": "Vo", "value": 2}, target={"gap": 1200, "tier": "success"})
        self.assertTrue(advise(st_last, s1, {"style": "balanced"})["zone"])
        for gap, expected in ((68, False), (69, True), (102, True), (103, False)):
            lesson = state("battle_lesson", "S7 L7", turn=5, confirm_left=1, change_left=0,
                           target={"tier": "success", "gap": gap})
            self.assertEqual(advise(lesson, dict(s1, season=2))["zone"], expected)
        # S3 stage on peak multiplier spends Zone when projected falls short.
        s3 = empty_session()
        s3.update(season=3, multipliers={"Vo": 6, "Da": 2})
        st_peak = state("battle_stage", FIRST_LESSON, turn=1, confirm_left=3, change_left=0, mental=400,
                        multiplier={"attr": "Vo", "value": 6}, target={"gap": 9000, "tier": "success"})
        self.assertTrue(advise(st_peak, s3, {"style": "balanced"})["zone"])
        # S3 off-multiplier turn (×2 when future judge is ×6) saves Zone.
        st_off = state("battle_stage", FIRST_LESSON, turn=1, confirm_left=5, change_left=0, mental=400,
                       multiplier={"attr": "Da", "value": 2}, target={"gap": 3000, "tier": "success"})
        self.assertFalse(advise(st_off, s3, {"style": "balanced"})["zone"])

    def test_boosted_suit_flush_draw_and_last_stand_burn(self):
        # 4-card SL draw vs 4-card ON draw (no accidental straight/pair): with ポジション：星と月, keep SL.
        s = empty_session()
        s["insights"] = ["ポジション：星と月", "アピールテクニック"]
        tie_hand = "S2 S4 L7 L9 O3 O5 N10 NK"
        adv = advise(state("battle_stage", tie_hand, confirm_left=3, change_left=2,
                           multiplier={"attr": "Vo", "value": 2}, target={"gap": 50000, "tier": "success"}), s)
        self.assertEqual(adv["kind"], "change")
        self.assertEqual(adv["keep"], [0, 1, 2, 3])
        # 背水の陣: with a made flush and unused junk cards on stage, burn junk without dropping the flush.
        ls = empty_session()
        ls["insights"] = ["背水の陣"]
        flush_hand = "S2 S4 S6 S8 S10 L3 O5 N7"
        adv_ls = advise(state("battle_stage", flush_hand, confirm_left=3, change_left=2,
                              multiplier={"attr": "Vo", "value": 2}, target={"gap": 50000, "tier": "success"}), ls)
        self.assertEqual(adv_ls["kind"], "change")
        self.assertEqual(adv_ls["keep"], [0, 1, 2, 3, 4])
        self.assertEqual(adv_ls["cards"], [5, 6, 7])

    def test_off_attr_low_multiplier_turn_dumps_junk_and_saves_flush_and_changes(self):
        s = empty_session()
        s.update(season=4, insights=["ポジション：星と月", "アピールテクニック"],
                 lessons={"4-1": "Vo", "4-2": "Vo"}, multipliers={"Vo": 12, "Da": 2})
        # Hand holds a made SL Flush (0..4) plus 3 off-family junk cards (5..7) on a Da ×2 turn with Vo ×12 coming!
        hand = "S10 S8 L6 L4 S2 OQ NJ O3"
        adv = advise(state("battle_stage", hand, turn=2, confirm_left=4, change_left=2, mental=400,
                           multiplier={"attr": "Da", "value": 2}, target={"gap": 400000, "tier": "success"}), s)
        self.assertEqual(adv["kind"], "play")
        self.assertTrue(adv.get("off_attr_dump"))
        self.assertEqual(adv["cards"], [5, 6, 7])
        self.assertFalse(adv["zone"])
        self.assertTrue(adv["keep_changes"])
        # When the play already clears the remaining goal, never dump — just finish!
        adv_win = advise(state("battle_stage", hand, turn=2, confirm_left=4, change_left=2, mental=400,
                               multiplier={"attr": "Da", "value": 2}, target={"gap": 1000, "tier": "success"}), s)
        self.assertFalse(adv_win.get("off_attr_dump"))
        self.assertEqual(adv_win["role"], "flush")

    def test_off_attr_saves_changes_when_weak_multiplier(self):
        s = empty_session()
        s.update(season=4, insights=["アピールテクニック"], lessons={"4-1": "Vo", "4-2": "Vo"},
                 multipliers={"Vo": 12, "Da": 2})
        hand = "S10 S8 L6 O4 N2 OQ NJ O3"
        adv = advise(state("battle_stage", hand, turn=2, confirm_left=4, change_left=2, mental=400,
                           multiplier={"attr": "Da", "value": 2}, target={"gap": 400000, "tier": "success"}), s)
        self.assertEqual(adv["kind"], "play")
        self.assertTrue(adv["keep_changes"])

    def test_role_history_tracks_segment_mental_damage(self):
        from agent.core.stage283_policy import RoleHistory

        rh = RoleHistory()
        sess = empty_session()
        sess.update(season=1, week=2, insights=["くじけない気持ち"])
        b1 = {"turn": 1, "confirm_left": 5, "mental": 300}
        rh.observe("battle_stage", b1, sess)
        self.assertEqual(b1["segment_mental_damage"], 0)
        b2 = {"turn": 2, "confirm_left": 4, "mental": 240}
        rh.observe("battle_stage", b2, sess)
        self.assertEqual(b2["segment_mental_damage"], 60)
        b3 = {"turn": 3, "confirm_left": 3, "mental": 260}   # healed: cumulative damage stays 60
        rh.observe("battle_stage", b3, sess)
        self.assertEqual(b3["segment_mental_damage"], 60)
        b4 = {"turn": 4, "confirm_left": 2, "mental": 200}
        rh.observe("battle_stage", b4, sess)
        self.assertEqual(b4["segment_mental_damage"], 120)
        # New battle entered mid-way (turn 2 without turn 1): must not claim segment_mental_damage = 0.
        mid = {"turn": 2, "confirm_left": 4, "mental": 250}
        rh.observe("battle_stage", mid, {**sess, "week": 3})
        self.assertNotIn("segment_mental_damage", mid)

    def test_debuff_fallback_preserves_input_constraints(self):
        # 1. Mixed face-down hand under confirm_exact=5 with only 3 visible cards.
        session = empty_session()
        session["stage_rules"].update(effect_text="5枚のフォトカードを確定しなければ、パフォーマンスptには反映されません", confirm_exact=5)
        mixed_hand = [
            {"index": 0, "position": "S", "rank": 2, "selected": False, "selectable": True, "marks": [], "box": [100, 419, 85, 178]},
            {"index": 1, "position": "L", "rank": 3, "selected": False, "selectable": True, "marks": [], "box": [185, 419, 85, 178]},
            {"index": 2, "position": "O", "rank": 4, "selected": False, "selectable": True, "marks": [], "box": [270, 419, 85, 178]},
            *[{"index": i, "position": None, "rank": None, "hidden": True, "selected": False, "selectable": True, "marks": [],
               "box": [100 + 85 * i, 419, 85, 178]} for i in range(3, 8)],
        ]
        st_change = state("battle_stage", FIRST_LESSON, turn=1, change_left=2, multiplier={"attr": "Vo", "value": 2})
        st_change["battle"]["hand"] = mixed_hand
        out_change = advise(st_change, session)
        self.assertIsNotNone(out_change)
        self.assertEqual(out_change["kind"], "change")
        st_play = state("battle_stage", FIRST_LESSON, turn=1, change_left=0, multiplier={"attr": "Vo", "value": 2})
        st_play["battle"]["hand"] = mixed_hand
        out_play = advise(st_play, session)
        self.assertIsNotNone(out_play)
        self.assertEqual(out_play["kind"], "play")
        self.assertEqual(len(out_play["cards"]), 5)

        # 2. All-face-down hand with 慎重な選択 (max 3) must play <= 3 cards, never 5.
        cautious = empty_session()
        cautious["insights"] = ["慎重な選択"]
        all_back = [{"index": i, "position": None, "rank": None, "hidden": True, "selected": False, "selectable": True,
                     "marks": [], "box": [100 + 85 * i, 419, 85, 178]} for i in range(8)]
        st_back = state("battle_stage", FIRST_LESSON, turn=1, change_left=0, multiplier={"attr": "Vo", "value": 2})
        st_back["battle"]["hand"] = all_back
        out_back = advise(st_back, cautious)
        self.assertIsNotNone(out_back)
        self.assertEqual(out_back["kind"], "play")
        self.assertLessEqual(len(out_back["cards"]), 3)

        # 3. FORCED_RANDOM on a face-down card must always include the forced card.
        forced_sess = empty_session()
        forced_sess["stage_rules"]["effect_text"] = "手札からランダムにフォトカードが1枚、強制的に選ばれる"
        st_forced = state("battle_stage", FIRST_LESSON, turn=1, change_left=0, multiplier={"attr": "Vo", "value": 2})
        st_forced["battle"]["hand"] = [dict(c, selected=(c["index"] == 7)) for c in all_back]
        st_forced["battle"]["forced_cards"] = [7]
        out_forced = advise(st_forced, forced_sess)
        self.assertIsNotNone(out_forced)
        self.assertIn(7, out_forced["cards"])

        # 4. Impossible confirm_max < confirm_min (慎重な選択 + 5枚のフォトカードを確定しなければ).
        conflict = empty_session()
        conflict["insights"] = ["慎重な選択"]
        conflict["stage_rules"].update(effect_text="5枚のフォトカードを確定しなければ、パフォーマンスptには反映されません", confirm_exact=5)
        st_conflict = state("battle_stage", FIRST_LESSON, turn=1, change_left=0, multiplier={"attr": "Vo", "value": 2})
        out_conflict = advise(st_conflict, conflict)
        self.assertIsNotNone(out_conflict)
        self.assertEqual(out_conflict["kind"], "play")
        self.assertLessEqual(len(out_conflict["cards"]), 3)
        self.assertIn("confirm_min_impossible", out_conflict["unmodelled"])
        self.assertEqual(out_conflict["expected"], 0)
        self.assertFalse(out_conflict["zone"])
        for i in out_conflict["cards"]:
            st_conflict["battle"]["hand"][i]["selected"] = True
        from agent.core.stage283_policy import selected_play
        self.assertEqual(selected_play(st_conflict, conflict)["points"], 0)

        # 5. The compulsory ranks already exceed the cap. Only a change could resolve this.
        rank_sess = empty_session()
        rank_sess["stage_rules"]["effect_text"] = "選んだフォトカードの合計ランクが30以下でないと確定できない；手札からランダムにフォトカードが1枚、強制的に選ばれる"
        st_rank = state("battle_stage", "SK LQ OJ S9 L8 O8 N7 O6", turn=1, change_left=0, multiplier={"attr": "Vo", "value": 2})
        st_rank["battle"]["forced_cards"] = [0, 1, 2]
        out_rank = advise(st_rank, rank_sess)
        self.assertIsNone(out_rank)
        st_rank["battle"]["change_left"] = 1
        self.assertEqual(advise(st_rank, rank_sess)["kind"], "change")


if __name__ == "__main__":
    unittest.main()
