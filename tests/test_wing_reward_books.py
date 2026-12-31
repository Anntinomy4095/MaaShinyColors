"""獲得報酬: every entry of a new book read on the settlement page, the computed 評価値, the library copy and the lock
plan. Offline; no game, no input."""
from __future__ import annotations

import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from agent.core import knowhow_books as kb
from agent.core import knowhow_rating as kr
from agent.core import knowhow_scan as ks
from agent.core import produce_end as pe
from agent.core import wing_nav as nav
from agent.core import wing_reward_books as rb
from agent.core import wing_screen as wsc
from tests.maa_probe import maa_ready, ocr_items, rgb
from tests.private_frames import needs_frames

ROOT = Path(__file__).resolve().parent.parent
FRAME = "dev_assets/private/work/live023-1231/wing3/frames/145137-660.png"
NOW = dt.datetime(2026, 12, 31, 16, 30, tzinfo=dt.timezone.utc)      # 2027-01-01 in Japan
STATS = {"vo": 80, "da": 20, "vi": 20, "me": 30}


def rows_of(n):
    names = ["VocalUP", "ファンの声援", "WING優勝", "WING準決勝(Da)", "W.I.N.G.(Vo)", "Vocal上限UP"]
    return [(names[i % len(names)], i % 5 + 1) for i in range(n)]


class Pane:
    """The settlement detail list as the frames show it: 103.3 px rows, 320 px view, a wheel step of 160 px."""

    def __init__(self, rows, title="【ギンコ・ビローバ】樋口円香", stats=STATS, protected=False, hide=()):
        self.rows, self.title, self.stats, self.protected, self.hide = rows, title, stats, protected, set(hide)
        self.offset = 0.0

    @property
    def end(self):
        return max(0.0, len(self.rows) * rb.PITCH - rb.VIEW_H)

    def wheel(self):
        self.offset = min(self.end, self.offset + 160)

    def bar(self):
        if not self.end:
            return None
        track = rb.BAR_TRACK[1] - rb.BAR_TRACK[0] + 1
        thumb = round(track * rb.VIEW_H / (len(self.rows) * rb.PITCH))
        top = rb.BAR_TRACK[0] + round((track - thumb) * self.offset / self.end)
        return {"top": top, "bottom": top + thumb - 1, "at_top": self.offset == 0, "at_bottom": self.offset == self.end}

    def page(self):
        rows = []
        for i, (name, level) in enumerate(self.rows):
            y = rb.FIRST_Y + i * rb.PITCH - self.offset
            if 264 <= y <= 555 and i not in self.hide:
                rows.append({"name": name, "level": level, "effect": None, "clipped": False, "score": 0.99, "y": round(y)})
        return {"title": self.title, "idol": "樋口円香", "stats": dict(self.stats), "rows": rows, "dropped": 0,
                "protected": self.protected, "bar": self.bar()}


def read_through(pane, late=0):
    read, steps = rb.new_read(), 0
    for _ in range(200):
        act = rb.step(read, pane.page(), max_wait=4)
        if act == "done":
            return read, steps
        if act == "scroll":
            steps += 1
            for _ in range(late):
                assert rb.step(read, pane.page(), max_wait=4) == "wait"
            pane.wheel()
    raise AssertionError("never finished")


class ReadBook(unittest.TestCase):
    def test_every_length_reads_whole_and_in_order(self):
        for n in range(1, 22):
            for late in (0, 2):
                pane = Pane(rows_of(n))
                read, steps = read_through(pane, late)
                book = read["book"]
                self.assertTrue(book["complete"], (n, read["why"]))
                self.assertEqual([(r["name"], r["level"]) for r in book["rows"]], rows_of(n))
                self.assertEqual((book["knowhow_count"], book["rows_partial"]), (n, False))
                self.assertLessEqual(steps, 12)

    def test_repeated_entries_are_not_folded(self):
        rows = [("Vocal上限+++", 1)] * 9
        self.assertEqual(len(read_through(Pane(rows))[0]["book"]["rows"]), 9)

    def test_a_row_nobody_read_leaves_the_book_partial(self):
        for hidden in (0, 3, 6):
            read, _ = read_through(Pane(rows_of(7), hide=[hidden]))
            self.assertFalse(read["book"]["complete"], hidden)
            self.assertIsNone(read["book"]["knowhow_count"])

    def test_a_list_that_does_not_move_is_scrolled_once_more_then_partial(self):
        pane, read, acts = Pane(rows_of(8)), rb.new_read(), []
        while not acts or acts[-1] != "done":
            acts.append(rb.step(read, pane.page(), max_wait=4))
        self.assertEqual(acts.count("scroll"), 2)
        self.assertEqual((read["why"], read["book"]["rows_partial"]), ("scroll_unread", True))

    def test_bar_of_a_short_and_of_a_long_list(self):
        for top, bottom, at_top, at_bottom in ((283, 450, True, False), (435, 602, False, True), (300, 350, False, False)):
            image = np.full((720, 1280, 3), 250, dtype=np.uint8)
            image[280:606, 640:645] = 117
            image[top:bottom + 1, 636:649] = 255
            bar = rb.read_bar(image)
            self.assertEqual((bar["top"], bar["bottom"], bar["at_top"], bar["at_bottom"]), (top, bottom, at_top, at_bottom))
        self.assertIsNone(rb.read_bar(np.full((720, 1280, 3), 250, dtype=np.uint8)))

    @unittest.skipUnless(maa_ready(FRAME), "private settlement frame")
    def test_native_frame(self):
        texts = [(i["text"], tuple(i["box"])) for i in ocr_items(FRAME)]
        r = wsc.read_end("RewardDetail", texts, image=rgb(FRAME))
        page = r["reward_page"]
        self.assertEqual([(x["name"], x["level"], x["y"]) for x in page["rows"]],
                         [("Dance上限UP", 1, 288), ("ファンの声援", 2, 390), ("WING優勝", 3, 494)])
        self.assertEqual(page["stats"], STATS)
        self.assertEqual((page["bar"]["at_top"], page["bar"]["at_bottom"], page["protected"]), (True, False, False))
        self.assertAlmostEqual(rb.content_rows(page["bar"]), 6, delta=0.2)      # the library showed 6 entries
        self.assertEqual(rb.step(rb.new_read(), page, max_wait=4), "scroll")


class Rating(unittest.TestCase):
    def test_sum_of_points_without_level(self):
        rows = [{"name": "Vocal上限+++", "level": 1}, {"name": "ファンの声援", "level": 5}, {"name": "VocalUP+", "level": 3}]
        self.assertEqual(kr.rate(rows), 150)
        self.assertIsNone(kr.rate(rows + [{"name": "未知の条目", "level": 1}]))
        self.assertIsNone(kr.rate([]))

    def test_learns_a_new_name_only_from_agreeing_books(self):
        book = lambda value, *names: {"complete": True, "eval_value": value,  # noqa: E731
                                      "rows": [{"name": n, "level": 1} for n in names]}
        one = [book(60, "VocalUP", "新しい条目")]
        self.assertNotIn("新しい条目", kr.learn(one))
        self.assertEqual(kr.learn(one + [book(110, "新しい条目", "新しい条目", "DanceUP")])["新しい条目"], 50)
        self.assertNotIn("新しい条目", kr.learn(one + [book(75, "VocalUP", "新しい条目")]))

    def test_panel_shows_the_computed_value_and_the_inventory_keeps_only_measured_ones(self):
        inv = kb.KnowhowInventory()
        kb.store_reward_books(inv, [read_through(Pane(rows_of(6)))[0]["book"]], now=NOW)
        shown = kb.ui_payload(inv)["books"][0]
        self.assertEqual((shown["eval_value"], shown["eval_computed"]), (10 + 5 + 20 + 20 + 10 + 10, True))
        self.assertIsNone(next(iter(inv.books.values())).eval_value)


class LibraryCopy(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(dir=Path(kb.INVENTORY_PATH).parent.parent, prefix="test-reward-") \
            if Path(kb.INVENTORY_PATH).parent.parent.is_dir() else tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "inventory.json"

    def book(self, n=6, **kw):
        return read_through(Pane(rows_of(n), **kw))[0]["book"]

    def test_the_next_library_read_continues_after_the_stored_books(self):
        inv = kb.KnowhowInventory(owned_total=40, grid={"complete": True, "owned_total": 40},
                                  owned_seen={"owned": 40, "capacity": 600, "at": None})
        records = kb.store_reward_books(inv, [self.book(6), self.book(6), self.book(4)], now=NOW)
        self.assertEqual([r.complete for r in records], [True] * 3)
        self.assertEqual(sorted(b.count for b in inv.books.values()), [1, 2])
        self.assertEqual(inv.recent[-1]["signature"], ["2027-01-01", 0, 4])
        sync = ks.library_sync(inv)
        self.assertEqual((sync["state"], sync["owned_now"]), ("up_to_date", 43))
        self.assertEqual(ks.topup_plan(ks.library_basis(inv), 43), (0, "library_up_to_date"))

    def test_one_partial_book_keeps_the_whole_produce_for_the_library_read(self):
        inv = kb.KnowhowInventory()
        partial = read_through(Pane(rows_of(7), hide=[3]))[0]["book"]
        self.assertEqual(kb.store_reward_books(inv, [self.book(), partial], now=NOW), [])
        self.assertEqual((inv.books, inv.recent), ({}, []))

    def settle(self, review, home):
        with mock.patch.object(kb, "_check_private", side_effect=lambda p: Path(p)):
            return rb.settle(review, home=home, inventory=self.path, now=NOW, export=lambda inv: None)

    def test_books_wait_while_the_page_is_open_and_move_once_ok_was_pressed(self):
        review = {"books": {0: self.book(6), 1: self.book(3)}, "complete": True}
        out = self.settle(review, home=False)
        self.assertEqual((out["whole"], out["stored"]), (True, False))
        self.assertEqual(kb.load_inventory(self.path).open_pending, 2)
        review = json.loads(json.dumps(review))                    # the checkpoint a later segment restores
        self.assertEqual(self.settle(review, home=False)["stored"], False)
        self.assertEqual(kb.load_inventory(self.path).open_pending, 2)
        self.assertTrue(self.settle(review, home=True)["stored"])
        inv = kb.load_inventory(self.path)
        self.assertEqual((inv.pending, len(inv.books)), ([], 2))
        self.settle(review, home=True)                             # reported twice, stored once
        self.assertEqual(sum(b.count for b in kb.load_inventory(self.path).books.values()), 2)

    def test_unmatched_waiting_books_stop_asking_for_library_reads(self):
        inv = kb.KnowhowInventory()
        kb.ingest_reward_books(inv, [{**self.book(3), "title": "【昔の本】風野灯織", "rows_partial": True, "knowhow_count": None}])
        self.assertEqual(ks.topup_plan(ks.library_basis(inv), None), (1, "pending"))
        found = {**self.book(5), "grid_index": 0, "signature": None}
        result = {"mode": "newest", "topup": {"n": 1, "reason": "pending"}, "books": [found], "owned_total": 12}
        ks.apply_to_inventory(result, inv, scanned_at="2026-12-31T00:00:00+00:00")
        self.assertEqual(len(inv.pending), 1)                      # still listed
        self.assertEqual(ks.topup_plan(ks.library_basis(inv), None), (0, "nothing_pending"))


class Review(unittest.TestCase):
    """The settlement review of wing_nav with a simulated page."""

    def run_review(self, panes, queue=(), protect_verified=True, **end):
        rt = nav.WingNavRuntime(params={"end": {"read": True, **end}}, options=nav.RunOptions(input_enabled=True))
        rt.begin()
        rt.memory.end = pe.EndCollector()
        plans = []

        class Library:
            vocabulary = None

            def plan(self, books, keep):
                plans.append((books, keep))
                return {"queue": list(queue), "would_sell": [], "locked": [], "sold": [], "uncertain": None,
                        "counts_ok": True, "verdicts": [], "outcome": "done"}

        rt.knowhow = Library()
        state = {"tab": "knowhow", "sel": None}
        clicks = []
        with mock.patch.dict(nav.TARGETS, {"reward_book_protect": (nav.TARGETS["reward_book_protect"][0], protect_verified)}):
            for _ in range(200):
                r = {"reward_tab": state["tab"], "texts": [], "dialog": False}
                if state["tab"] == "ex":
                    r.update(ex_skills=[], ex_rows_cut=False)
                else:
                    page = None if state["sel"] is None else panes[state["sel"]].page()
                    r.update(reward_items=len(panes), reward_selected=state["sel"], reward_page=page,
                             reward_book=None if page is None else {**page, "max_level": 3, "rows_partial": True})
                d = rt.decide("RewardDetail", r)
                if d.action == "wait":
                    continue
                if d.action != "click":
                    return rt, d, clicks, plans
                self.assertTrue(rt.act("RewardDetail", d)[0], d)
                clicks.append(d.intent)
                if d.intent.startswith("reward_tab"):
                    state["tab"] = d.intent.rsplit("_", 1)[1]
                elif d.intent.startswith("reward_item"):
                    state["sel"] = int(d.intent[-1]) - 1
                    panes[state["sel"]].offset = 0
                elif d.intent == "reward_detail_scroll":
                    panes[state["sel"]].wheel()
                elif d.intent == "reward_book_protect":
                    self.assertFalse(panes[state["sel"]].protected)
                    panes[state["sel"]].protected = True
        raise AssertionError("review never ended")

    def test_three_books_are_read_whole_and_planned_once(self):
        rt, d, clicks, plans = self.run_review([Pane(rows_of(9)), Pane(rows_of(2)), Pane(rows_of(21))],
                                               keep={"lock": False, "sell": False})
        rv = rt.memory.reward_review
        self.assertEqual([len(rv["books"][i]["rows"]) for i in range(3)], [9, 2, 21])
        self.assertTrue(all(b["complete"] for b in rv["books"].values()))
        self.assertEqual(len(plans), 1)
        self.assertNotIn("reward_book_protect", clicks)
        self.assertNotIn("reads", rv)
        json.dumps(rt.memory.snapshot() if hasattr(rt.memory, "snapshot") else rv)

    def test_planned_books_are_locked_once_each(self):
        rt, d, clicks, _ = self.run_review([Pane(rows_of(4)), Pane(rows_of(7)), Pane(rows_of(5))], queue=[0, 1])
        self.assertEqual(clicks.count("reward_book_protect"), 2)
        plan = rt.memory.reward_review["plan"]
        self.assertEqual((plan["locked"], plan["uncertain"]), ([0, 1], None))
        self.assertTrue(rt.memory.reward_review["books"][1]["protected"])

    @needs_frames("wing_samples/2026-12-31/reward-book-unprotected.png", "wing_samples/2026-12-31/reward-book-protected.png")
    def test_lock_state_on_the_native_page(self):
        """2026-12-31 live: 保護 locks at once, no dialog; the button in its place then reads 保護解除."""
        evaluator = wsc.Evaluator(wsc.load_nodes(), wsc.BoxBackend(), {"SC.Wing.State": lambda p, f: True})
        for name, locked in (("unprotected", False), ("protected", True)):
            path = str(ROOT / f"dev_assets/private/wing_samples/2026-12-31/reward-book-{name}.png")
            frame = wsc.Frame([(i["text"], tuple(i["box"])) for i in ocr_items(path)], lambda: rgb(path), key=path)
            read = wsc.read_screen("RewardDetail", evaluator, frame)
            self.assertIs(read["reward_book"]["protected"], locked)
            self.assertEqual((read["reward_items"], read["reward_selected"]), (1, 0))

    def sell_run(self, panes, would_sell, *, sell=True, dialog=None, opens=True, result=True, auto_select=False,
                 swap=None, queue=()):
        """The review against a page that behaves like the game: 売却 -> 売却確認 -> 売却結果 -> the book leaves the row and
        the ones after it move up. Returns (runtime, final decision, clicks, titles sold by the page)."""
        rt = nav.WingNavRuntime(params={"end": {"read": True, "press_ok": True, "keep": {"sell": sell}}},
                                options=nav.RunOptions(input_enabled=True))
        rt.begin()
        rt.memory.end = pe.EndCollector()

        class Library:
            vocabulary = None

            def plan(self, books, keep):
                return {"queue": list(queue), "would_sell": list(would_sell), "locked": [], "sold": [], "uncertain": None,
                        "counts_ok": True, "verdicts": [], "outcome": "done"}

        rt.knowhow = Library()
        row, state, clicks, gone = list(panes), {"tab": "knowhow", "sel": None, "modal": None}, [], []
        for _ in range(300):
            if state["modal"]:
                screen = {"confirm": "RewardSellConfirm", "result": "RewardSellResult"}[state["modal"]]
                r = {"texts": [], "sell_dialog": dialog or {"books": 1, "after": 1000, "gain": 31}, "sell_gained": 31}
            else:
                screen, r = "RewardDetail", {"reward_tab": state["tab"], "texts": [], "dialog": False}
                if state["tab"] == "ex":
                    r.update(ex_skills=[], ex_rows_cut=False)
                else:
                    page = None if state["sel"] is None else row[state["sel"]].page()
                    r.update(reward_items=len(row), reward_selected=state["sel"], reward_page=page,
                             reward_book=None if page is None else {**page, "max_level": 3, "rows_partial": True})
            d = rt.decide(screen, r)
            if d.action == "wait":
                continue
            if d.action != "click" or d.intent == "reward_ok":
                return rt, d, clicks, gone
            self.assertTrue(rt.act(screen, d)[0], d)
            clicks.append(d.intent)
            if d.intent.startswith("reward_tab"):
                state["tab"] = d.intent.rsplit("_", 1)[1]
            elif d.intent.startswith("reward_item"):
                state["sel"] = int(d.intent[-1]) - 1
                row[state["sel"]].offset = 0
            elif d.intent == "reward_detail_scroll":
                row[state["sel"]].wheel()
            elif d.intent == "reward_book_protect":
                row[state["sel"]].protected = True
            elif d.intent == "reward_book_sell":
                self.assertFalse(row[state["sel"]].protected)
                state["modal"] = "confirm" if opens else None
            elif d.intent == "reward_sell_cancel":
                state["modal"] = None
            elif d.intent == "reward_sell_ok":
                if result:
                    state["modal"] = "result"
                    gone.append(row.pop(state["sel"]))
                    state["sel"] = 0 if auto_select and row else None
                    if swap:
                        row[0] = swap
            elif d.intent == "reward_sell_close":
                state["modal"] = None
        raise AssertionError("review never ended")

    def test_three_useless_books_are_sold_and_the_run_goes_on(self):
        for auto_select in (False, True):
            panes = [Pane(rows_of(2)), Pane(rows_of(6)), Pane(rows_of(9))]
            rt, d, clicks, gone = self.sell_run(panes, [0, 1, 2], auto_select=auto_select)
            self.assertEqual(gone, panes[::-1])
            self.assertEqual(d.intent, "reward_ok", d)
            plan = rt.memory.reward_review["plan"]
            self.assertEqual((plan["sold"], plan["money"], plan["uncertain"]), ([2, 1, 0], 93, None))
            home = Path(kb.INVENTORY_PATH).parent.parent
            with tempfile.TemporaryDirectory(dir=home if home.is_dir() else None, prefix="test-reward-") as tmp:
                path = Path(tmp) / "inv.json"
                kb.save_inventory(kb.KnowhowInventory(), path)
                out = rb.settle(rt.memory.reward_review, home=True, inventory=path, now=NOW, export=lambda inv: None)
                inv = kb.load_inventory(path)
            self.assertEqual((len(inv.books), len(inv.pending)), (0, 0))
            self.assertEqual((out["books"], out["stored"]), (3, True))      # no library visit is left to do

    def test_only_the_planned_books_are_sold(self):
        panes = [Pane(rows_of(2)), Pane(rows_of(6)), Pane(rows_of(9))]
        rt, d, clicks, gone = self.sell_run(panes, [0, 2], queue=[1])
        self.assertEqual((gone, d.intent, panes[1].protected), ([panes[2], panes[0]], "reward_ok", True))
        self.assertEqual(clicks.count("reward_sell_ok"), 2)

    def test_nothing_is_sold_with_the_switch_off(self):
        _, d, clicks, gone = self.sell_run([Pane(rows_of(2))], [0], sell=False)
        self.assertEqual((gone, d.intent), ([], "reward_ok"))
        self.assertNotIn("reward_book_sell", clicks)

    def test_unreadable_confirmation_is_cancelled_and_the_book_kept(self):
        for bad in ({"books": None, "after": 1000, "gain": 31}, {"books": 1, "after": None, "gain": None}):
            _, d, clicks, gone = self.sell_run([Pane(rows_of(2)), Pane(rows_of(4))], [0, 1], dialog=bad)
            self.assertEqual((gone, d.intent, clicks.count("reward_sell_ok")), ([], "reward_ok", 0))
            self.assertEqual(clicks.count("reward_sell_cancel"), 2)

    def test_a_confirmation_that_never_opens_keeps_the_book(self):
        _, d, clicks, gone = self.sell_run([Pane(rows_of(2))], [0], opens=False)
        self.assertEqual((gone, d.intent, clicks.count("reward_book_sell")), ([], "reward_ok", 1))

    def test_a_sale_without_a_result_stops_and_is_not_repeated(self):
        rt, d, clicks, _ = self.sell_run([Pane(rows_of(2))], [0], result=False)
        self.assertEqual((d.action, d.reason, clicks.count("reward_sell_ok")), ("stop", "reward_sell_unconfirmed", 1))
        self.assertEqual(rt.memory.reward_review["plan"]["uncertain"], 0)

    def test_another_book_in_the_place_is_not_sold(self):
        panes = [Pane(rows_of(2)), Pane(rows_of(6))]
        _, d, clicks, gone = self.sell_run(panes, [0, 1], swap=Pane(rows_of(5)))
        self.assertEqual((gone, d.intent), ([panes[1]], "reward_ok"))

    @needs_frames("wing_samples/2026-12-31/reward-sell-confirm.png", "wing_samples/2026-12-31/reward-sell-result.png",
                  "captures-20261223-063826Z/frame-000153.png")
    def test_sale_dialogs_and_three_book_row_on_native_frames(self):
        base = ROOT / "dev_assets/private"
        confirm = rgb(str(base / "wing_samples/2026-12-31/reward-sell-confirm.png"))
        money = [("18,414,879", (575, 430, 130, 25)), ("（", (728, 430, 10, 25)), ("+31", (748, 430, 42, 25)), ("）", (806, 430, 10, 25))]
        self.assertEqual(wsc.parse_sell_dialog(money, confirm), {"books": 1, "after": 18414879, "gain": 31})
        two = confirm.copy()
        two[178:285, 458:565] = confirm[178:285, 320:427]
        self.assertIsNone(wsc.parse_sell_dialog(money, two)["books"])
        self.assertIsNone(wsc.parse_sell_dialog(money[:1], confirm)["gain"])
        self.assertEqual(wsc.parse_sell_result([("31マニーを獲得しました", (513, 334, 268, 27))]), 31)
        three = rgb(str(base / "captures-20261223-063826Z/frame-000153.png")).copy()
        self.assertEqual(wsc.reward_items(three), 3)
        blank = three[190:310, 738 + 138 * 3 - 8:738 + 138 * 3 + 112].copy()
        for left in (2, 1, 0):                       # the row with the last books taken away
            x = 738 + 138 * left - 8
            three[190:310, x:x + 120] = blank
            self.assertEqual(wsc.reward_items(three), left)

    def test_a_partial_book_is_neither_planned_nor_locked(self):
        rt, d, clicks, plans = self.run_review([Pane(rows_of(7), hide=[3])], queue=[0])
        self.assertEqual((plans, clicks.count("reward_book_protect")), ([], 0))
        self.assertTrue(any(n.startswith("books_partial:1=") for n in rt.memory.reward_review["notes"]))


if __name__ == "__main__":
    unittest.main()
