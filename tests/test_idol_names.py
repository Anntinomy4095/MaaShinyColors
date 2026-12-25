"""OCR-read idol names resolved to the 283 roster where they are read (2026-12-24: 「樋ロ円香」 with katakana RO in a new
book and in the end dialog). Offline; the misread names are the ones found in the stored library of that day."""
from __future__ import annotations

import itertools
import json
import re
import unittest
from pathlib import Path

from agent.core import idol_names as names
from agent.core import knowhow_books as kb
from agent.core import wing_screen as ws

ROOT = Path(__file__).resolve().parents[1]
STORED = {"樋ロ円香": "樋口円香", "小宮果穗": "小宮果穂", "幽谷霸子": "幽谷霧子", "幽谷鼎子": "幽谷霧子", "黛冬偃子": "黛冬優子",
          "篇冬優子": "黛冬優子", "篤冬優子": "黛冬優子", "斑ル力": "斑鳩ルカ", "圓田智代子": "園田智代子"}


class RosterTests(unittest.TestCase):
    def test_stored_misreadings_resolve(self):
        for read, idol in STORED.items():
            self.assertEqual(names.resolve_idol(read), idol, read)

    def test_every_look_alike_character_resolves(self):
        pairs = ("口ロ", "力カ", "二ニ", "八ハ", "夕タ", "工エ", "卜ト", "千チ", "穗穂", "圓園")
        swap = {a: b for pair in pairs for a, b in (pair, pair[::-1])}
        for idol in names.ROSTER:
            self.assertEqual(names.resolve_idol("".join(swap.get(c, c) for c in idol)), idol)

    def test_every_roster_name_is_itself_and_no_two_share_a_reading(self):
        self.assertEqual(len(set(names.ROSTER)), 28)
        self.assertEqual(len(names._FOLDED), 28)
        for idol in names.ROSTER:
            self.assertEqual(names.resolve_idol(idol), idol)
        for a, b in itertools.combinations(names._FOLDED, 2):
            self.assertFalse(names.one_edit(a, b), (a, b))

    def test_other_names_are_never_merged(self):
        for read in ("大崎甘花", "大崎", "七草はづき", "鈴木愛奈", "田中", "ルカ", "透", "謎の人", "283プロ"):
            self.assertIsNone(names.roster_idol(read), read)
            self.assertEqual(names.resolve_idol(read), read)
        self.assertIsNone(names.resolve_idol(None))
        self.assertEqual(names.resolve_idol("大崎甘柰"), "大崎甘奈")
        self.assertEqual(names.resolve_idol("大崎甜化"), "大崎甜花")

    def test_the_ui_roster_is_the_same(self):
        js = (ROOT / "ui/components/knowhow-data.js").read_text(encoding="utf-8")
        units = json.loads(re.sub(r",\s*\]$", "]", re.search(r"IDOL_UNITS = (\[.+?\n\]);", js, re.S).group(1)))
        self.assertEqual([idol for _, members in units for idol in members], list(names.ROSTER))


class ReadingTests(unittest.TestCase):
    def test_title_gives_the_roster_name(self):
        self.assertEqual(kb.idol_from_title("【ギンコ・ビローバ】樋ロ円香"), "樋口円香")
        self.assertEqual(kb.idol_from_title("【starringF]黛冬優子"), "黛冬優子")      # 】 read as ]
        self.assertEqual(kb.idol_from_title("【x】謎の人"), "謎の人")
        self.assertIsNone(kb.idol_from_title("【x]謎の人"))
        self.assertIsNone(kb.idol_from_title("283プロのノウハウブック"))

    def test_a_stored_book_is_corrected_on_load_and_keeps_its_fingerprint(self):
        raw = {"title": "【ギンコ・ビローバ】樋ロ円香", "idol": "樋ロ円香", "stats": {"vo": 60, "da": 20, "vi": 20, "me": 30},
               "rows": [{"name": "Vocal上限+", "level": 1}], "source": "produce_end"}
        book = kb.KnowhowBookRecord.from_dict(raw)
        self.assertEqual((book.idol, book.title), ("樋口円香", raw["title"]))
        again = kb.KnowhowBookRecord.from_dict(book.to_dict())
        self.assertEqual((again.idol, again.fingerprint), (book.idol, book.fingerprint))
        self.assertEqual(kb.book_from_reward(raw).to_dict()["idol"], "樋口円香")

    def test_merged_pages_with_a_misread_idol_are_one_book(self):
        page = {"title": "【x】斑鳩ルカ", "idol": "斑鳩ルカ", "knowhow_count": 1, "stats": {}, "rows": [{"name": "A", "level": 5}]}
        slip = {**page, "title": None, "idol": "斑ル力"}
        self.assertNotIn("merge.book_conflict", kb.merge_detail_pages([page, slip])["unknowns"])
        self.assertIn("merge.book_conflict", kb.merge_detail_pages([page, {**page, "title": None, "idol": "鈴木羽那"}])["unknowns"])

    def test_ex_skill_owner(self):
        x = ws.EX_COLUMNS[0] + 178
        rows = ws.parse_reward_ex([("樋ロ円香", (x, 200, 80, 20)), ("Vocal初期値+10", (x, 245, 120, 20))])
        self.assertEqual([(r["idol"], r["name"]) for r in rows], [("樋口円香", "Vocal初期値+10")])


if __name__ == "__main__":
    unittest.main()
