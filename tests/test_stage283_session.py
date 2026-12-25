import json
import os
import tempfile
import unittest
from pathlib import Path

from agent.core import stage283_session as sessions


def board(season=1, week=1, kind="レッスン", targets=None, stage_rules=None):
    return {"board": {"season": season, "week": week, "kind": kind, "targets": targets, "stage_rules": stage_rules}}


class Stage283SessionTests(unittest.TestCase):
    def test_verified_picks_survive_reload_without_overwriting_fresher_observations(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = sessions.SessionStore(Path(tmp) / "session.json")
            observed = store.update("week_board", board(3, 4))
            card = {"rank": 2, "position": "S", "bonus": "technique"}
            deck = sessions.record_card_pick({}, "add", [card])
            self.assertTrue(store.save_deck(observed, deck))
            self.assertFalse(store.save_deck(observed, sessions.empty_session()["deck"]))
            resumed = sessions.load(store.path)
            self.assertEqual(resumed["deck"], {"added": [card], "deleted": 0, "deleted_cards": [],
                                               "bonus_cards": 1, "tracked_from_start": False})
            sessions.record_card_pick(resumed, "delete", [card])
            self.assertEqual(resumed["deck"], {"added": [card], "deleted": 1, "deleted_cards": [card],
                                               "bonus_cards": 0, "tracked_from_start": False})

    def test_averaged_judge_cannot_overwrite_genre_measurements(self):
        run = dict(sessions.empty_session(), multipliers={"Vo": 12})
        run["stage_rules"]["effect_text"] = "基礎能力はVo、Da、Viの平均値になる"
        updated = sessions.apply(run, "battle_stage", {"battle": {"multiplier": {"attr": "Vo", "value": 5}}})
        self.assertEqual(updated["multipliers"], {"Vo": 12})

    def test_judges_are_recorded_per_lesson_and_genre(self):
        from agent.core.stage283_session import apply, empty_session, public
        session = empty_session()
        session.update(season=2, week=3)
        session = apply(session, "battle_lesson", {"battle": {"multiplier": {"attr": "Da", "value": 1}}})
        session = apply(session, "battle_stage", {"battle": {"multiplier": {"attr": "Vi", "value": 4}}})
        session = apply(session, "battle_stage", {"battle": {"multiplier": {"attr": "Vi", "value": 5}}})
        session = apply(session, "battle_stage", {"battle": {"multiplier": {"attr": "Xx", "value": 9}}})
        self.assertEqual((session["lessons"], session["multipliers"]), ({"2-3": "Da"}, {"Vi": 5}))
        self.assertEqual(public(session)["multipliers"], {"Vi": 5})

    def test_stage_effect_is_kept_during_a_missed_read_but_expires_on_progress(self):
        rules = {"confirm_exact": 3, "effect_text": "1種類の役しか得点されない"}
        targets = {"kind": "stage", "success": 25000, "great": 50000}
        current = sessions.apply(sessions.empty_session(), "week_board", board(1, 8, "ステージ", targets, rules))
        missed = sessions.apply(current, "week_board", board(1, 8, "ステージ"))
        self.assertEqual(missed["stage_rules"]["effect_text"], rules["effect_text"])
        for season, week in ((2, 1), (2, 8), (1, 9)):
            later = sessions.apply(missed, "week_board", board(season, week, "ステージ"))
            self.assertEqual(later["stage_rules"], sessions.empty_session()["stage_rules"])
            self.assertIsNone(later["targets"]["stage"])

    def test_board_readings_and_new_run_detection(self):
        session = sessions.apply(sessions.empty_session(), "week_board",
                                 board(2, 4, targets={"kind": "lesson", "success": 10000, "great": None}))
        self.assertEqual((session["season"], session["week"]), (2, 4))
        self.assertEqual(session["targets"]["lesson"], {"success": 10000, "great": None})
        next_week = sessions.apply(session, "week_board", board(2, 5))
        self.assertIsNone(next_week["targets"]["lesson"])
        session = sessions.apply(session, "week_board", board(2, 8, "ステージ", stage_rules={
            "confirm_max": None, "confirm_exact": 5, "effect_text": "ちょうど5枚"}))
        self.assertEqual(session["stage_rules"]["confirm_exact"], 5)
        session["insights"] = ["撮影OK！"]
        # A lower season than before is a new run.
        fresh = sessions.apply(session, "week_board", board(1, 1))
        self.assertEqual((fresh["insights"], fresh["season"], fresh["stage_rules"]["confirm_exact"]), ([], 1, None))
        # So is the pre-run unit selection; the in-run unit details are not.
        self.assertEqual(sessions.apply(session, "formation", {"formation_source": "unit_detail"})["insights"],
                         ["撮影OK！"])
        self.assertEqual(sessions.apply(session, "formation", {"formation_source": "unit_select"})["insights"], [])
        # Unproven fields stay as they were.
        self.assertEqual(sessions.apply(session, "battle_lesson", {"battle": {"insight_count": None}}), session)

    def test_jishuren_learn_and_insight_detail_pages(self):
        session = sessions.empty_session()
        session = sessions.apply(session, "jishuren", {"jishuren": {"insight_count": 0, "described": "撮影OK！"}})
        self.assertEqual(session["insights"], [])
        session = sessions.apply(session, "jishuren", {"jishuren": {"insight_count": 1, "described": None}})
        self.assertEqual((session["insights"], session["insight_count"]), (["撮影OK！"], 1))
        # Two counts apart: nothing is inferred.
        skipped = sessions.apply(session, "jishuren", {"jishuren": {"insight_count": 3, "described": "重要な一歩目"}})
        self.assertEqual(skipped["insights"], ["撮影OK！"])

        detail = sessions.apply(session, "popup", {"insight_detail": ("重要な一歩目", 2, 3)})
        self.assertEqual((detail["insights"], detail["insight_count"]), (["撮影OK！", None, "重要な一歩目"], 3))
        moved = sessions.apply(detail, "popup", {"insight_detail": ("撮影OK！", 1, 3)})
        self.assertEqual(moved["insights"], [None, "撮影OK！", "重要な一歩目"])

    def test_jishuren_forget_removes_the_described_insight(self):
        session = sessions.empty_session()
        session["insights"] = ["撮影OK！", "重要な一歩目", None]
        session = sessions.apply(session, "jishuren", {"jishuren": {"insight_count": 3, "described": "重要な一歩目"}})
        session = sessions.apply(session, "jishuren", {"jishuren": {"insight_count": 2, "described": None}})
        self.assertEqual((session["insights"], session["insight_count"]), (["撮影OK！", None], 2))
        # learned while an unread slot is in the list: still appended while there is room
        session = sessions.apply(session, "jishuren", {"jishuren": {"insight_count": 2, "described": "ファーストテイク"}})
        session = sessions.apply(session, "jishuren", {"jishuren": {"insight_count": 3, "described": None}})
        self.assertEqual(session["insights"], ["撮影OK！", None, "ファーストテイク"])

    def test_owned_row_repairs_unknown_slots_and_survives_a_replacement(self):
        run = sessions.empty_session()
        for count, index, name in [(2, 1, "B"), (2, 0, "A"), (1, None, "C"), (2, None, "D")]:
            run = sessions.apply(run, "jishuren", {"jishuren": {
                "insight_count": count, "owned_selected": index, "described": name}})
        self.assertEqual(run["insights"], ["B", "C"])

    def test_formation_unit_is_validated_and_preserved_across_new_run(self):
        unit = {
            "p_tag": "+テクニック",
            "p_bonus": {"Vo": 12, "Da": 6, "Vi": 6},
            "slots": {
                "S": {"card": "【にゃん】月岡恋鐘", "idols": ["月岡恋鐘", "恋鐘"], "tag": "+センス", "bonus": {"Vo": 16, "Da": 4, "Vi": 4}},
                "L": {"card": "【DIVEIN!】市川雛菜", "idols": ["市川雛菜", "雛菜"], "tag": "変更", "bonus": {"Vo": 16, "Da": 4, "Vi": 4}},
                "O": {"card": "【SC】幽谷霧子", "idols": ["幽谷霧子", "霧子"], "tag": "+テクニック", "bonus": {"Vo": 12, "Da": 3, "Vi": 3}},
                "N": {"card": "【GAP】緋田美琴", "idols": ["緋田美琴", "美琴"], "tag": "メンタル", "bonus": {"Vo": 12, "Da": 3, "Vi": 3}},
            },
            "total_bonus": {"Vo": 68, "Da": 20, "Vi": 20},
            "main_attr": "Vo",
            "mental_supports": 1,
            "exp_supports": 0,
        }
        old = sessions.empty_session()
        old["season"], old["insights"] = 2, ["ポジション：星と月"]
        updated = sessions.apply(old, "formation", {"formation_source": "unit_select", "formation_unit": unit})
        self.assertIsNone(updated["season"])
        self.assertEqual(updated["insights"], [])
        self.assertEqual(updated["unit"]["main_attr"], "Vo")
        self.assertEqual(updated["unit"]["total_bonus"], {"Vo": 68, "Da": 20, "Vi": 20})
        self.assertEqual(sessions._valid(updated)["unit"], unit)
        from agent.core import stage283_auto as auto
        received = sessions.public(updated)
        self.assertEqual(auto.main_attr(auto.options_of({}), received, "Da"), "Vo")
        received["insights"] = ["ポジション：星と月"]
        self.assertTrue(auto.effect_is_bad("雛菜にデバフ", received))
        self.assertFalse(auto.effect_is_bad("美琴にデバフ", received))
        self.assertEqual(sessions._valid_unit(dict(unit, main_attr="Vi", mental_supports=4)), unit)
        self.assertIsNone(sessions.apply(updated, "formation", {"formation_source": "unit_select"})["unit"])
        self.assertIsNone(sessions._valid_unit({"total_bonus": {"Vo": "bad"}}))

    def test_store_writes_only_its_session_atomically(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "stage283" / "session.json"
            store = sessions.SessionStore(path)
            store.update("unknown", {})
            self.assertFalse(path.exists())
            store.update("week_board", board(1, 2))
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["week"], 2)
            self.assertNotIn(b"\r\n", path.read_bytes())
            self.assertEqual(sorted(os.listdir(path.parent)), ["session.json"])
            self.assertEqual(sessions.load(path)["week"], 2)
            path.write_text("{broken", encoding="utf-8")
            self.assertEqual(sessions.load(path), sessions.empty_session())

    def test_overrides_are_validated_overlaid_and_reloaded_by_rev(self):
        self.assertIsNone(sessions.parse_overrides({"version": 1, "rev": -1}))
        self.assertIsNone(sessions.parse_overrides({"version": 1, "rev": 1, "insights": ["a"] * 9}))
        self.assertIsNone(sessions.parse_overrides({"version": 1, "rev": 1, "stage_rules": {"confirm_max": 6}}))
        self.assertIsNone(sessions.parse_overrides({"version": 1, "rev": 1, "cards": [
            {"index": 0, "position": "S", "rank": 1, "marks": ["zzz"]}]}))

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "session.json"
            store = sessions.SessionStore(path)
            self.assertIsNone(store.overrides())
            store.overrides_path.write_text(json.dumps({
                "version": 1, "rev": 3, "insights": ["撮影OK！", "重要な一歩目"],
                "stage_rules": {"confirm_max": 4},
                "cards": [{"index": 1, "position": "O", "rank": 10, "marks": ["+t20", "r"]}]}), encoding="utf-8")
            overrides = store.overrides()
            self.assertEqual(overrides["rev"], 3)

            observed = sessions.empty_session()
            battle = {"hand": [{"position": "S", "rank": 10, "marks": []}, {"position": "O", "rank": 10, "marks": []}]}
            session, scored = sessions.overlay(observed, battle, overrides)
            self.assertEqual((session["insights"], session["insight_count"]), (["撮影OK！", "重要な一歩目"], 2))
            self.assertEqual(session["stage_rules"]["confirm_max"], 4)
            self.assertEqual(scored["hand"][1]["marks"], ["+t20", "r"])
            self.assertEqual((observed["insights"], battle["hand"][1]["marks"]), ([], []))  # overlay is in memory
            # A different card now in that slot ignores the old correction.
            _, other = sessions.overlay(observed, {"hand": [{}, {"position": "O", "rank": 9, "marks": []}]}, overrides)
            self.assertEqual(other["hand"][1]["marks"], [])

            store.overrides_path.write_text(json.dumps({"version": 1, "rev": 12}), encoding="utf-8")
            self.assertEqual(store.overrides()["rev"], 12)
            os.unlink(store.overrides_path)
            self.assertIsNone(store.overrides())
            self.assertFalse(path.exists())  # reading overrides never writes the session


if __name__ == "__main__":
    unittest.main()
