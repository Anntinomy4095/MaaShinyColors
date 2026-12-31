"""What each page reader makes of its page, from fixed readings: the weekly Auto, Collabo Fes and Match pages.

A field with a known format also takes the second reading of its box when the first one is a misread; a field nobody can
read stays None, so the task waits instead of using a wrong value. Pages without a private screenshot have only this test."""
from __future__ import annotations

import unittest

import numpy as np

from agent.core import collabo_task as ct, match_play as mp, weekly_auto as wa


class Board:
    """A vision with fixed texts per box: a string, or a tuple (normal reading, other readings...)."""

    def __init__(self, texts=(), hits=(), rows=()):
        self.texts, self.hits, self.lines = {tuple(k): v for k, v in dict(texts).items()}, set(hits), list(rows)

    def _all(self, box):
        value = self.texts.get(tuple(box))
        return value if isinstance(value, tuple) else (value,)

    def text(self, image, box, threshold=0.8):
        return self._all(box)[0]

    def other_texts(self, image, box, threshold=0.8):
        return iter(self._all(box)[1:])

    def hit(self, node, image):
        return node in self.hits

    def rows(self, image, box):
        return self.lines


def screen(*fills):
    """A black frame with (box, BGR) areas; a colour of None draws stripes, i.e. a tile with a picture in it."""
    image = np.zeros((720, 1280, 3), np.uint8)
    for (x, y, w, h), colour in fills:
        if colour is None:
            image[y:y + h, x:x + w:2] = 255
        else:
            image[y:y + h, x:x + w] = colour
    return image


BLACK = screen()


class WeeklyReaderTests(unittest.TestCase):
    def reader(self, texts=(), **more):
        return wa.Reader(Board(texts, **more))

    def configured(self, banner, books):
        items = wa.ROW1_ITEMS if books else wa.ROW1_TRAIN_ITEMS
        tiles = (wa.ROW1_BANNER, *wa.ROW1_UNITS, *(wa.ROW1_BOOKS if books else ()), *items)
        texts = {wa.ROW1_EDIT: ("編", "編集"), wa.ROW1_CLEAR: "クリア", wa.ROW1_BANNER: banner, wa.ROW1_UNIT_NAME: "結華",
                 wa.ROW1_POLICY: ("Voca1", "Vocal"), wa.ROW1_COUNT: ("B", "3"), wa.TOTAL_RUNS: ("5 25", "3/25"),
                 wa.TOTAL_STAMINA: (None, "90")}
        return self.reader(texts).schedule(screen(*((box, None) for box in tiles)))

    def test_schedule_row(self):
        step = self.configured("S.T.E.P.", True)
        self.assertEqual((step["row"], step["layout"], step["units"], step["books"], step["items"]),
                         ("configured", "step", 6, 3, 2))
        self.assertEqual((step["policy"], step["count"], step["total_runs"], step["total_stamina"], step["loop"]),
                         ("Vocal", 3, (3, 25), 90, "off"))
        wing = self.configured("W.I.N.G.", False)
        self.assertEqual((wing["layout"], wing["scenario"], wing["books"], wing["items"]), ("train", "WING", None, 2))

    def test_empty_and_unknown_rows(self):
        empty = self.reader({wa.ROW1_EMPTY_TEXT: "未設定", wa.ROW1_SET_BUTTON: "設定"})
        self.assertEqual(empty.schedule(BLACK)["row"], "empty")
        self.assertEqual(self.reader().schedule(BLACK)["row"], "unknown")

    def test_home(self):
        home = self.reader({wa.HOME_LABEL: "プロデュー-ス中", wa.HOME_STAMINA: ("300300", "300/300")}).home(BLACK)
        self.assertEqual((home["running"], home["ready"], home["stamina"]), (True, False, (300, 300)))
        home = self.reader({wa.HOME_LABEL: "プロデュース"}).home(BLACK)
        self.assertEqual((home["running"], home["ready"], home["stamina"]), (False, True, None))

    def test_running_time_needs_the_whole_clock(self):
        self.assertEqual(self.reader({wa.RUNNING_LEFT: "56:44"}).running_left(BLACK), "56:44")
        self.assertIsNone(self.reader({wa.RUNNING_LEFT: "56:4"}).running_left(BLACK))

    def test_unit_pages(self):
        reader = self.reader({wa.UNIT_COUNTER: ("1120", "11/20"), wa.UNIT_TAB1: ("ユニットl1", "ユニット11"),
                              wa.UNIT_NAME: "結華", wa.SCENARIO_CAPTION: "S.T.E.P. 編"})
        self.assertEqual((reader.unit(BLACK), reader.unit_tab_page(BLACK), reader.unit_name(BLACK), reader.caption(BLACK)),
                         (11, 1, "結華", "S.T.E.P.編"))
        self.assertEqual(self.reader({wa.UNIT_TAB1: "ユニット1"}).unit_tab_page(BLACK), 0)
        self.assertIsNone(self.reader({wa.UNIT_COUNTER: "3/7"}).unit(BLACK))
        self.assertIsNone(self.reader().unit_tab_page(BLACK))

    def test_policy(self):
        self.assertEqual(self.reader({wa.POLICY_TEXT: ("Danceに", "Danceに関するスキルパネルを")}).policy_choice(BLACK), "Dance")
        self.assertIsNone(self.reader({wa.POLICY_TEXT: "育成方針"}).policy_choice(BLACK))

    def test_presets_and_history(self):
        texts = {wa.PRESET_LABEL[0]: "プリセット1", wa.PRESET_NAME[0]: "Vo", wa.PRESET_SET[0]: "セット"}
        self.assertEqual(self.reader(texts).presets(BLACK), [{"label": "プリセット1", "name": "Vo", "set": True},
                                                             {"label": None, "name": None, "set": False}])
        history = self.reader({wa.HISTORY_DATE: "2026/10/22 22:05", wa.HISTORY_CALL: ("呼出し", "呼び出し")})
        self.assertEqual(history.history(BLACK), {"date": "2026/10/22 22:05", "call": True})
        self.assertEqual(self.reader({wa.HISTORY_DATE: "履歴なし"}).history(BLACK), {"date": None, "call": False})

    def test_book_page(self):
        texts = {box: "+100" for box in wa.BOOK_VO[:2]}
        texts[wa.BOOK_STATS[0]["me"]] = "+4O"
        reader = self.reader({**texts, wa.BOOK_PROMPT: "ノウハウブックを3つ選択してください"})
        self.assertEqual(reader.books(BLACK), {"filled": 2, "prompt": True})
        self.assertEqual(reader.book_stats(BLACK)[0], {"vo": 100, "da": None, "vi": None, "me": None})

    def picker_box(self, part, r, c):
        x, y = wa.PICKER_ORIGIN[0] + wa.PICKER_PITCH * c, wa.PICKER_ORIGIN[1] + wa.PICKER_PITCH * r
        return x + part[0], y + part[1], part[2], part[3]

    def test_book_picker(self):
        image = screen((self.picker_box(wa.PICKER_BG, 0, 0), (249, 249, 249)), (self.picker_box(wa.PICKER_CHECK, 0, 0), (112, 64, 240)),
                       (self.picker_box(wa.PICKER_BG, 1, 2), (249, 249, 249)))
        out = self.reader({self.picker_box(wa.PICKER_EVAL, 0, 0): "1020", self.picker_box(wa.PICKER_EVAL, 1, 2): "98O",
                           wa.PICKER_CHOSEN: ("13", "1/3"), wa.PICKER_ORDER: ("降", "降順"), wa.PICKER_SORT: "ノウハウ評価値順",
                           wa.PICKER_FILTER: "絞り込みON"}).picker(image)
        tiles = {(t["r"], t["c"]): t for t in out["tiles"]}
        self.assertEqual(len(tiles), wa.PICKER_ROWS * wa.PICKER_COLS)
        self.assertEqual(tiles[0, 0], {"r": 0, "c": 0, "eval": 1020, "grey": False, "selected": True})
        self.assertEqual(tiles[1, 2], {"r": 1, "c": 2, "eval": None, "grey": False, "selected": False})
        self.assertTrue(tiles[2, 4]["grey"])
        self.assertEqual((out["chosen"], out["order"], out["sort"], out["filter"]), ([1, 3], "降順", "ノウハウ評価値順", "絞り込みON"))
        self.assertIsNone(self.reader().picker(image)["chosen"])

    def test_picker_filter_and_detail(self):
        out = self.reader({wa.FILTER_COUNT: "12"}, rows=[("樋口円香", (337, 200, 80, 30))]).picker_filter(BLACK)
        self.assertEqual(out, {"count": 12, "items": [{"text": "樋口円香", "box": (337, 200, 80, 30)}]})
        detail = self.reader({wa.DETAIL_TITLE: "【オイサラバエル】樋口円香", wa.DETAIL_STATS["vo"]: ("I00", "100")}).picker_detail(BLACK)
        self.assertEqual(detail, {"title": "【オイサラバエル】樋口円香", "stats": {"vo": 100, "da": None, "vi": None, "me": None}})

    def test_items(self):
        self.assertEqual(self.reader({wa.ITEM_SLOTS[1]: "アイテムを選択していません"}).items(BLACK), 1)

    def test_start_dialog(self):
        texts = {wa.DIALOG_BEFORE: ("3OO", "300"), wa.DIALOG_AFTER: "210", wa.DIALOG_SKIP_LEFT: ("残り5回", "残り5回/日")}
        reader = self.reader(texts, hits=[wa.NODE_DIALOG_SKIP])
        self.assertEqual(reader.dialog(BLACK, True), {"before": 300, "after": 210, "skip_left": 5})
        self.assertIsNone(reader.dialog(BLACK, False)["skip_left"])

    def test_recovery_dialog(self):
        texts = {wa.RECOVERY_SET[0]: "120", wa.RECOVERY_SET[1]: ("2A0", "220"), wa.RECOVERY_REQUIRED: "220/210",
                 wa.SODA_OWNED[0]: ("162", "x162"), wa.SODA_OWNED[1]: "×7", wa.SODA_COUNT[0]: "0", wa.SODA_COUNT[2]: ("l", "1")}
        self.assertEqual(self.reader(texts).recovery(BLACK), {"before": 120, "after": 220, "required": (220, 210),
                                                             "owned": [162, 7, None], "counts": [0, None, 1]})


class CollaboReaderTests(unittest.TestCase):
    def reader(self, texts=(), **more):
        return ct.Reader(Board(texts, **more))

    def test_event_page(self):
        reader = self.reader({ct.EVENT_DEADLINE: ("開催期限", "11/30 14:59まで"), ct.STAGE_FULL["dance"]: "満員御礼",
                              ct.STAGE_PERCENT["vocal"]: "45%", ct.EVENT_RECOVERY: "あと56:19"})
        out = reader.event(BLACK, ("vocal", "dance"))
        self.assertEqual((out["deadline"], out["full"], out["percent"]), ("11/30", {"vocal": False, "dance": True}, "45%"))
        self.assertEqual(ct.parse_recovery(out["recovery"]), 56 * 60 + 19)

    def test_banner(self):
        self.assertTrue(self.reader({ct.BANNER: "PASS+0"}).banner(BLACK))
        self.assertFalse(self.reader({ct.BANNER: "ガシャ"}).banner(BLACK))

    def test_difficulty_and_unit(self):
        out = self.reader({ct.DIFF_STAGE: "VocalStage", ct.HARD_LEVEL: ("Lv", "Lv.7"), ct.HARD_OK: "OK"}).difficulty(BLACK)
        self.assertEqual((out["stage"], out["level"], out["ok"]), ("VocalStage", 7, True))
        self.assertIsNone(self.reader({ct.HARD_LEVEL: "Lv"}).difficulty(BLACK)["level"])
        unit = self.reader({ct.UNIT_NAME: ("ユニツト3", "ユニット3"), ct.UNIT_SLOTS[4]: "タッチして編成"}).unit(BLACK)
        self.assertEqual(unit, {"shown": 3, "empty": 1})

    def test_live_and_report(self):
        reader = self.reader({ct.TENSION_BUTTON: "ライブ開始", ct.BATTLE_TURN: ("TURN", "TURN 2"), ct.SKILL_ROLES: "Dance担当",
                              ct.BATTLE_PROMPT: "使用するスキルを決めてください", ct.REPORT_LEVEL: ("Hard", "Hard Lv.1"),
                              ct.REPORT_CLEAR: ("10,000", "10,000pt"), ct.REPORT_SCORE: "8,250pt"})
        self.assertEqual(reader.tension(BLACK), "start")
        battle = reader.battle(BLACK)
        self.assertEqual((battle["turn"], battle["skills"]), (2, True))
        self.assertEqual(reader.report(BLACK), {"level": 1, "clear": 10000, "score": 8250})


class MatchReaderTests(unittest.TestCase):
    def test_button_rights(self):
        reader = mp.Reader(Board({mp.BUTTON_RIGHTS: ("2020", "20/20")}))
        self.assertEqual(reader.info_rights(BLACK), mp.parse_rights("20/20"))
        self.assertIsNotNone(reader.info_rights(BLACK))
        self.assertIsNone(mp.Reader(Board({mp.BUTTON_RIGHTS: "2020"})).info_rights(BLACK))


if __name__ == "__main__":
    unittest.main()
