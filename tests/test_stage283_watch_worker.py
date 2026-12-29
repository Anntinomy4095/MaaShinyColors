import io
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import stage283_watch_worker as worker


class FakeWatcher:
    def __init__(self):
        self.frames = []

    def process(self, png):
        self.frames.append(png)
        return {"type": "state", "protocol": 1, "screen": "unknown", "size": len(png)}


class KeptOpen(io.BytesIO):
    def close(self):  # the worker's TextIOWrapper closes its buffer when collected
        pass


def framed(*payloads):
    return b"".join(struct.pack("<i", len(payload)) + payload for payload in payloads)


def lines(stream):
    return [json.loads(line) for line in stream.getvalue().splitlines()]


class Stage283WorkerFramingTests(unittest.TestCase):
    def test_readonly_mid_stage_role_lock_keeps_legal_advice_without_claiming_a_score(self):
        import numpy as np
        from agent.core import stage283_read as reader
        from agent.core import stage283_screen as screens
        from agent.core.stage283_session import SessionStore, empty_session, save

        with tempfile.TemporaryDirectory() as folder:
            store = SessionStore(Path(folder) / "session.json")
            session = empty_session()
            session.update(season=2, week=8)
            session["stage_rules"]["effect_text"] = "このレッスン・ステージでは、1種類の役しか得点されない"
            save(session, store.path)
            hand = [{"position": "SLON"[i % 4], "rank": rank, "marks": [], "selectable": True,
                     "box": [100 * i, 419, 85, 178]} for i, rank in enumerate((10, 10, 10, 7, 6, 6, 6, 5))]
            battle = {"turn": 2, "confirm_left": 4, "change_left": 2, "hand": hand, "mental": 400,
                      "zone": "available", "multiplier": {"attr": "Vo", "value": 2}}
            watcher = worker.Watcher(lambda crop: [], store)
            frame = np.zeros((720, 1280, 3), np.uint8)
            with mock.patch.object(screens, "detect", return_value=screens.Detection("battle_stage", 1, True, "stage")), \
                    mock.patch.object(reader, "read_battle", side_effect=lambda *args, **kwargs: (battle, [])):
                readonly = watcher.state(frame)
                self.assertTrue(readonly["advice"]["cards"])
                self.assertIsNone(readonly["advice"]["expected"])
                self.assertFalse(readonly["advice"]["zone"])
                self.assertIn("locked_role", readonly["missing"])
                watcher.context = {"auto": True, "stage_roles": ["pair"]}
                continuous = watcher.state(frame)
                self.assertEqual(continuous["advice"]["role"], "pair")
                self.assertNotIn("locked_role", continuous["missing"])
                # A fresh read-only context cannot reuse that cached executor-only answer.
                watcher.context = {}
                resumed = watcher.state(frame)
                self.assertTrue(resumed["advice"]["cards"])
                self.assertIsNone(resumed["advice"]["expected"])
                self.assertIsNone(resumed["advice"]["locked"])
                self.assertIn("locked_role", resumed["missing"])
                watcher.context = {"auto": True, "stage_zero_roles": [resumed["advice"]["role"]]}
                following = watcher.state(frame)
                self.assertNotEqual(following["advice"]["role"], resumed["advice"]["role"])
                self.assertIsNone(following["advice"]["locked"])

    def test_context_applies_linked_rank_and_blocked_cards(self):
        import numpy as np
        from agent.core import stage283_read as reader
        from agent.core import stage283_screen as screens
        from agent.core.stage283_session import SessionStore, empty_session, save

        with tempfile.TemporaryDirectory() as folder:
            store = SessionStore(Path(folder) / "session.json")
            session = empty_session()
            session.update(season=2, week=8)
            save(session, store.path)
            hand = [{"position": "SLON"[i % 4], "rank": 2 + i, "marks": [], "selectable": True,
                     "box": [100 * i, 419, 85, 178]} for i in range(8)]
            battle = {"turn": 1, "confirm_left": 5, "change_left": 0, "hand": hand, "mental": 400,
                      "zone": "available", "multiplier": {"attr": "Vo", "value": 2}}
            watcher = worker.Watcher(lambda crop: [], store)
            frame = np.zeros((720, 1280, 3), np.uint8)
            with mock.patch.object(screens, "detect", return_value=screens.Detection("battle_stage", 1, True, "stage")), \
                    mock.patch.object(reader, "read_battle", side_effect=lambda *args, **kwargs: (battle, [])):
                key = ["battle_stage", 2, 8, 1, 5, 0, 8]
                watcher.context = {"auto": True, "linked_rank": True, "selection_turn": key, "blocked_turn": key,
                                   "blocked_cards": [0, 1, 2]}
                out = watcher.state(frame)
                self.assertTrue(out["battle"]["linked_rank"])
                self.assertFalse(any(out["battle"]["hand"][i]["selectable"] for i in (0, 1, 2)))
                self.assertFalse(set(out["advice"]["cards"]) & {0, 1, 2})
                battle["change_left"] = 1
                following = watcher.state(frame)
                self.assertFalse(following["battle"].get("linked_rank"))
                self.assertTrue(all(c["selectable"] for c in following["battle"]["hand"]))

    def test_auto_receives_the_current_effect_without_changing_the_host_protocol(self):
        import numpy as np
        from agent.core import stage283_auto as auto
        from agent.core import stage283_read as reader
        from agent.core import stage283_screen as screens
        from agent.core.stage283_session import SessionStore

        with tempfile.TemporaryDirectory() as folder:
            watcher = worker.Watcher(lambda crop: [], SessionStore(Path(folder) / "session.json"))
            frame = np.zeros((720, 1280, 3), np.uint8)
            board = {"season": 1, "week": 8, "kind": "ステージ", "stage_rules": {
                "confirm_max": None, "confirm_exact": None, "effect_text": "最初の手札が裏向きになる"}}
            with mock.patch.object(screens, "detect", return_value=screens.Detection("week_board", 1, True)), \
                    mock.patch.object(reader, "read_board", return_value=board):
                host_state = watcher.state(frame)
                self.assertNotIn("effect_text", host_state["session"]["stage_rules"])
                self.assertNotIn("_auto_stage_rules", host_state)
                watcher.context = {"auto": True}
                state = watcher.state(frame)
                state["targets"] = {"page": "board_stage", "exp": 500, "reroll_cost": 100,
                                    "buttons": {"start": [320, 525, 180, 60], "reroll": [530, 525, 185, 60]}}
                self.assertEqual(auto.plan_board(state, auto.options_of({}), {})["action"], "reroll_effect")
                self.assertEqual(state["session"]["stage_rules"]["effect_text"], board["stage_rules"]["effect_text"])
                # The next frame cannot read the effect. The stored session still has it, but no reroll may use it.
                board["stage_rules"] = None
                unread = watcher.state(frame)
                unread["targets"] = state["targets"]
                self.assertIsNone(unread["_auto_stage_rules"])
                memory = {}
                for _ in range(6):
                    self.assertNotEqual(auto.plan_board(unread, auto.options_of({}), memory).get("action"), "reroll_effect")

    def test_half_drawn_week_board_reports_what_is_missing(self):
        # Recorded 2026-12-24: the board of season 2 was read before 「2/4」 and 進行中 were drawn, and the panel kept 第1季 第7周.
        import numpy as np
        from unittest import mock
        from agent.core import stage283_read as reader, stage283_screen as screens
        from agent.core.stage283_session import SessionStore

        frame = np.zeros((720, 1280, 3), np.uint8)
        with tempfile.TemporaryDirectory() as folder:
            store = SessionStore(Path(folder) / "session.json")
            store.update("week_board", {"board": {"season": 1, "week": 7, "kind": "ステージ"}})
            watcher = worker.Watcher(lambda crop: [], store)
            with mock.patch.object(screens, "detect", return_value=screens.Detection("week_board", 1, True)), \
                    mock.patch.object(reader, "read_board") as board:
                for season, week, missing, shown in ((None, None, ["season", "week"], (1, 7)), (1, None, ["week"], (1, 7)),
                                                     (2, 1, [], (2, 1))):
                    board.return_value = {"season": season, "week": week, "kind": None, "targets": None, "stage_rules": None}
                    state = watcher.state(frame)
                    self.assertEqual(state["missing"], missing)
                    self.assertEqual((state["session"]["season"], state["session"]["week"]), shown)

    def test_ready_then_one_state_line_per_frame_and_clean_exit(self):
        out, watcher = io.StringIO(), FakeWatcher()
        code = worker.serve(io.BytesIO(framed(b"abc", b"defg") + struct.pack("<i", 0) + framed(b"late")), out, watcher)
        self.assertEqual(code, 0)
        self.assertEqual(lines(out), [{"type": "ready", "protocol": 1},
                                      {"type": "state", "protocol": 1, "screen": "unknown", "size": 3},
                                      {"type": "state", "protocol": 1, "screen": "unknown", "size": 4}])
        self.assertEqual(watcher.frames, [b"abc", b"defg"])

    def test_invalid_length_is_fatal_and_eof_exits(self):
        out = io.StringIO()
        self.assertEqual(worker.serve(io.BytesIO(struct.pack("<i", -5)), out, FakeWatcher()), 2)
        self.assertEqual(lines(out)[-1], {"type": "fatal", "reason": "invalid_length"})
        out = io.StringIO()
        self.assertEqual(worker.serve(io.BytesIO(struct.pack("<i", 10) + b"short"), out, FakeWatcher()), 0)
        self.assertEqual(len(lines(out)), 1)

    def test_bad_frames_are_reported_without_stopping(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as folder:
            from agent.core.stage283_session import SessionStore

            watcher = worker.Watcher(lambda crop: [], SessionStore(Path(folder) / "session.json"))
            state = watcher.process(b"not a png")
            self.assertEqual((state["error"], state["screen"], state["override_rev"]), ("invalid_frame", "unknown", 0))
            small = io.BytesIO()
            Image.new("RGB", (640, 360)).save(small, "PNG")
            self.assertEqual(watcher.process(small.getvalue())["error"], "invalid_frame")
            black = io.BytesIO()
            Image.new("RGB", (1280, 720)).save(black, "PNG")
            state = watcher.process(black.getvalue())
            self.assertNotIn("error", state)
            self.assertEqual((state["screen"], state["advice"], state["battle"]), ("unknown", None, None))
            self.assertIn("elapsed_ms", state)
            self.assertEqual(set(state) - {"elapsed_ms"}, {"type", "protocol", "screen", "confidence", "in_stage283",
                                                           "battle", "session", "advice", "selected", "override_rev", "missing"})

    def test_raised_cards_reuse_ranking_but_refresh_highlights_and_encore(self):
        import numpy as np
        from agent.core import stage283_policy as policy, stage283_read as reader, stage283_screen as screens
        from agent.core.stage283_session import SessionStore, empty_session, save
        from tests.test_stage283_policy import state
        with tempfile.TemporaryDirectory() as folder:
            store = SessionStore(Path(folder) / "session.json")
            save(dict(empty_session(), insights=["アンコール"], insight_count=1), store.path)
            watcher = worker.Watcher(lambda crop: [], store)
            frame = np.zeros((720, 1280, 3), np.uint8)
            battle = state("battle_lesson", "S7 L7", target={"tier": "success", "gap": 7000})["battle"]
            with mock.patch.object(screens, "detect", return_value=screens.Detection("battle_lesson", 1, True, "lesson")), \
                    mock.patch.object(reader, "read_battle", return_value=(battle, [])), \
                    mock.patch.object(policy, "advise", wraps=policy.advise) as compute:
                original = watcher.state(frame)
                for card in battle["hand"]:
                    card.update(selected=True, box=[card["box"][0], 350, 86, 178])
                raised = watcher.state(frame)
                self.assertEqual(compute.call_count, 1)
                self.assertNotEqual(raised["advice"]["highlight"], original["advice"]["highlight"])
                battle.update(turn=2, confirm_left=4, target={"tier": "success", "gap": 6932})
                watcher.context = {"auto": True}
                self.assertEqual(watcher.state(frame)["advice"]["expected"], 95)
                self.assertEqual(compute.call_count, 2)

    def test_forced_selection_bound_before_advice_and_not_inherited_by_next_turn(self):
        import numpy as np
        from agent.core.stage283_screen import Detection
        from agent.core.stage283_session import SessionStore
        from tests.test_stage283_policy import state

        with tempfile.TemporaryDirectory() as folder:
            store = SessionStore(Path(folder) / "session.json")
            store.update("week_board", {"board": {"season": 2, "week": 8, "kind": "ステージ",
                         "stage_rules": {"effect_text": "手札からランダムにフォトカードが1枚、強制的に選ばれる"}}})
            watcher = worker.Watcher(lambda crop: [], store)
            frame = np.zeros((720, 1280, 3), np.uint8)
            with (mock.patch("agent.core.stage283_screen.detect", return_value=Detection("battle_stage", 1.0, True, "stage")),
                  mock.patch("agent.core.stage283_read.read_battle") as read_battle):
                for turn, selected, forced in [(1, [5], 5), (1, [5, 6], 5), (2, [7], 7)]:
                    battle = state("battle_stage", "S2 S4 S6 S8 S10 L3 O5 N7", turn=turn, confirm_left=6-turn,
                                   multiplier={"attr": "Vo", "value": 2}, change_left=0)["battle"]
                    for i in selected:
                        battle["hand"][i]["selected"] = True
                    read_battle.return_value = (battle, [])
                    result = watcher.state(frame)
                    self.assertEqual(result["battle"]["forced_cards"], [forced])
                    self.assertIn(forced, result["advice"]["cards"])

    def test_forced_cards_context_propagates_to_battle_and_advise(self):
        import numpy as np
        from agent.core.stage283_screen import Detection
        from agent.core.stage283_session import SessionStore

        with tempfile.TemporaryDirectory() as folder:
            watcher = worker.Watcher(lambda crop: [], SessionStore(Path(folder) / "session.json"))
            battle = {
                "turn": 1, "turn_max": 5, "confirm_left": 5, "change_left": 2, "mental": 500, "zone": "available",
                "target": {"success": 1000, "great": None, "current": 0, "gap": 1000, "tier": "success"},
                "multiplier": {"attr": "Vo", "value": 1},
                "hand": [{"index": 0, "position": "S", "rank": 2, "selectable": True, "selected": False, "marks": [],
                          "box": [195, 420, 86, 178]}],
            }
            seen = []

            def fake_advise(state, session, strategy):
                seen.append(state["battle"].get("forced_cards"))
                return {"kind": "play", "cards": [0], "role": "high_card", "expected": 10, "highlight": [[195, 420, 86, 178]]}

            frame = np.zeros((720, 1280, 3), np.uint8)
            with (mock.patch("agent.core.stage283_screen.detect", return_value=Detection("battle_stage", 1.0, True, "stage")),
                  mock.patch("agent.core.stage283_read.read_battle", return_value=(battle, [])),
                  mock.patch("agent.core.stage283_read.read_effect_counters", return_value={}),
                  mock.patch("agent.core.stage283_policy.advise", side_effect=fake_advise)):
                watcher.context = {"auto": True, "forced_cards": [0]}
                out = watcher.state(frame)
            self.assertEqual(out["battle"]["forced_cards"], [0])
            self.assertEqual(seen, [[0]])

    def test_strategy_follows_the_host_file(self):
        with tempfile.TemporaryDirectory() as folder:
            from agent.core.stage283_session import SessionStore

            watcher = worker.Watcher(None, SessionStore(Path(folder) / "session.json"))
            self.assertEqual(watcher.strategy(), {"goal": "great", "style": "balanced", "role_target": "auto"})
            (Path(folder) / "strategy.json").write_text('{"version":1,"goal":"success","style":"bold","role_target":"full_house"}', encoding="utf-8")
            self.assertEqual(watcher.strategy(), {"goal": "success", "style": "bold", "role_target": "full_house"})
            (Path(folder) / "strategy.json").write_text("{broken", encoding="utf-8")
            self.assertEqual(watcher.strategy(), {"goal": "great", "style": "balanced", "role_target": "auto"})

    def test_in_stage283_is_kept_briefly_without_evidence(self):
        watcher = worker.Watcher(None, None)
        self.assertTrue(watcher._resolve(True))
        for _ in range(worker.INHERIT_FRAMES):
            self.assertTrue(watcher._resolve(None))
        self.assertFalse(watcher._resolve(None))
        self.assertFalse(watcher._resolve(False))

    def test_startup_failures_are_fatal_lines(self):
        def run(argv=("--stdio",), **patches):
            buffer = KeptOpen()
            with mock.patch.object(worker.sys, "stdout", mock.Mock(buffer=buffer)), mock.patch.multiple(worker, **patches):
                code = worker.main(list(argv))
            return code, json.loads(buffer.getvalue().decode("utf-8").splitlines()[0])

        code, line = run(["--bogus"], PROTOCOL=1)
        self.assertEqual((code, line["type"]), (2, "fatal"))
        code, line = run(model_dir=mock.Mock(side_effect=RuntimeError("ocr_missing")))
        self.assertEqual((code, line), (1, {"type": "fatal", "reason": "ocr_missing"}))
        with mock.patch("agent.core.stage283_effects.load_catalog", side_effect=ValueError("bad")):
            code, line = run(model_dir=mock.Mock())
        self.assertEqual((code, line), (1, {"type": "fatal", "reason": "catalog_invalid"}))


class CachedReaderTests(unittest.TestCase):
    def test_same_crop_is_recognised_once(self):
        import numpy as np

        calls = []
        reader = worker.CachedReader(lambda crop: calls.append(1) or [("x", 1.0)], size=2)
        crop = np.zeros((4, 4, 3), np.uint8)
        self.assertEqual(reader(crop), reader(crop.copy()))
        self.assertEqual(len(calls), 1)
        for value in (1, 2, 3):
            reader(np.full((4, 4, 3), value, np.uint8))
        self.assertEqual(len(reader.cache), 2)


class SampleKeeperTests(unittest.TestCase):
    def test_keeps_only_unread_frames_rate_limited_and_capped(self):
        wanted = worker.SampleKeeper.wanted
        self.assertEqual(wanted({"screen": "battle_stage", "advice": None}), "no_advice")
        self.assertIsNone(wanted({"screen": "battle_stage", "advice": {"cards": [0]}}))
        self.assertEqual(wanted({"error": "bad_frame"}), "error")
        self.assertEqual(wanted({"in_stage283": True, "screen": "popup"}), "popup")
        self.assertIsNone(wanted({"in_stage283": False, "screen": "unknown"}))
        self.assertEqual(wanted({"in_stage283": True, "screen": "week_board", "session": {"insights": ["a", None]}}), "unread_insight")
        with tempfile.TemporaryDirectory() as tmp:
            keeper = worker.SampleKeeper(Path(tmp) / "d", gap_s=60, limit=1)
            state = {"screen": "battle_stage", "advice": None, "missing": ["turn"]}
            keeper.keep(b"png1", state)
            keeper.keep(b"png2", state)   # inside gap_s
            keeper.last = 0.0
            keeper.keep(b"png3", state)   # over the limit
            self.assertEqual(len(list((Path(tmp) / "d").glob("*.png"))), 1)
            log = [json.loads(x) for x in (Path(tmp) / "d" / "samples.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual([(x["reason"], x["missing"]) for x in log], [("no_advice", ["turn"])])


if __name__ == "__main__":
    unittest.main()
