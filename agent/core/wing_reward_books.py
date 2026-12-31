"""獲得報酬 → ノウハウブック: read every entry of a new book on the settlement page itself (「改到结算页」).

The detail pane is the library's detail panel moved ``DX`` px to the right (``knowhow_books.parse_detail_panel`` reads
it); it has no ノウハウ数, so a book counts as complete only when the list was seen from its top to the scrollbar's end
and the entries sit on the fixed row pitch without a gap. The pages are joined by the rows' own positions: the scrollbar
gives the shift of a wheel step to a few px, the rows give it exactly. Pure functions; wing_nav holds the state and
sends the wheel (``reward_detail_scroll``)."""
from __future__ import annotations

import dataclasses
import datetime as dt
import re
from pathlib import Path
from typing import Any, Mapping, Sequence

from agent.core import knowhow_books as kb
from agent.core import knowhow_keep as kk

DX = 213                         # settlement pane x - library detail panel x
BAR_X = 642                      # native 20261231 frame: white thumb y 283..450 on a dark track to y 605
BAR_TRACK = (280, 605)
BAR_EDGE = 6
SCROLL_RECT = (300, 340, 200, 30)  # name / effect column of the list: no button (保護 / 売却 lie below y 645)
SCROLL_WHEEL = -60               # library step: 158..161 px, about 1.5 rows
VIEW_H = 320                     # visible list height (6 rows of 103.3 px under a 168 px thumb on the 326 px track)
FIRST_Y = 288                    # Lv centre of the first row at the top of the list
PITCH = 103.3
MAX_SCROLLS = 16                 # a 21-row book needs 12 steps
MIN_MOVE = 60                    # px: less than this is still gliding, or did not move
SHIFT_TOL = 30                   # px between the scrollbar's shift and the rows' own
LAST_Y_MIN = 470                 # Lv centre of the last row at the end of the list: 514 by the row pitch
ROW_TOL = 22                     # px off the row pitch after adding up the shifts


def pane_page(texts: Sequence, image=None, ocr=None) -> dict | None:
    """The detail pane of one frame in the library panel's coordinates: ``parse_detail_panel`` fields plus ``bar``;
    None when it shows no book. ``ocr(rgb) -> tokens`` reads stacked names and missed stats again from their crops."""
    x0, y0, w, h = 222, 88, 446, 612
    shifted = [(t[0], (t[1][0] - DX, *t[1][1:]), *t[2:]) for t in texts
               if x0 <= t[1][0] + t[1][2] / 2 <= x0 + w and y0 <= t[1][1] + t[1][3] / 2 <= y0 + h]
    if any(kb.DETAIL_EMPTY in str(t[0]).replace(" ", "") for t in shifted):
        return None
    levels = [t[1][1] + t[1][3] / 2 for t in shifted if t[1][0] >= 345 and re.search(r"\d$", str(t[0]))]
    shifted = [_name_token(t, levels) for t in shifted]
    crop = None if image is None else image[:, DX:]
    if crop is not None and ocr is not None:
        shifted = kb.refine_detail_tokens(shifted, crop, ocr)
    page = kb.parse_detail_panel(shifted, crop)
    missing = [k for k in kb.STATS if k not in page["stats"]]
    if missing and page["title"] and crop is not None and ocr is not None:
        page = kb.parse_detail_panel(list(shifted) + kb.reread_detail_stats(crop, ocr, missing), crop)
    if not page["title"]:
        return None
    page["bar"] = read_bar(image)
    return page


def read_bar(image) -> dict | None:
    """The list's scrollbar: white thumb on a dark track; None when the list fits (no track). The library's reader
    expects a mostly dark track, but the thumb of a short list covers more than half of it."""
    import numpy as np

    if image is None:
        return None
    y0, y1 = BAR_TRACK
    col = np.asarray(image[y0:y1 + 1, BAR_X - 1:BAR_X + 2], dtype=np.float32).mean(axis=(1, 2))
    white, dark = col > 235, col < 160
    if dark.mean() < 0.02 or (white | dark).mean() < 0.95:
        return None
    ys = np.nonzero(white)[0]
    if not len(ys):
        return None
    top, bottom = int(ys[0]), int(ys[-1])
    if bottom - top < 8 or not white[top:bottom + 1].mean() > 0.97:
        return None
    return {"top": y0 + top, "bottom": y0 + bottom, "at_top": top <= BAR_EDGE, "at_bottom": y0 + bottom >= y1 - BAR_EDGE}


def _name_token(token: tuple, levels: Sequence[float]) -> tuple:
    """A name read together with its type icon starts left of the name column (「WING優勝」 x 27, 20261231 frame): a wide
    token level with a 「Lv.N」 is that row's name, so it is moved into the column. Effect lines sit 25 px lower."""
    x, y, w, h = token[1]
    if 15 <= x < kb.DETAIL_NAME_X[0] and w >= 60 and any(abs(y + h / 2 - lv) <= 10 for lv in levels):
        left = kb.DETAIL_NAME_X[0] + 2
        return (token[0], (left, y, x + w - left, h), *token[2:])
    return token


# ---- reading one book ------------------------------------------------------------------------------------------
def new_read() -> dict:
    return {"pages": [], "shifts": [], "scrolls": 0, "last": None, "waited": 0, "resent": False, "done": False, "why": None, "book": None}


def _ys(page: Mapping[str, Any]) -> list:
    return [r.get("y") for r in page.get("rows") or ()]


def content_rows(bar: Mapping[str, Any] | None) -> float | None:
    """How many rows the list holds, from the thumb's length; None without a scrollbar."""
    if not bar:
        return None
    return VIEW_H * (BAR_TRACK[1] - BAR_TRACK[0] + 1) / (bar["bottom"] - bar["top"] + 1) / PITCH


def page_shift(before: Mapping[str, Any], after: Mapping[str, Any]) -> int | None:
    """px the list moved up between two pages: the row-to-row distance nearest to what the scrollbar says; None when
    the scrollbar is missing or no pair of rows agrees with it."""
    a, b = before.get("bar"), after.get("bar")
    if not a or not b:
        return None
    est = (b["top"] - a["top"]) * VIEW_H / (a["bottom"] - a["top"] + 1)
    pairs = [y - z for y in _ys(before) for z in _ys(after) if y is not None and z is not None]
    pairs += [round(p + PITCH) for p in pairs]             # the shared row may be cut on one of the pages
    best = min(pairs, key=lambda v: abs(v - est), default=None)
    return best if best is not None and abs(best - est) <= SHIFT_TOL else None


def same_view(a: Mapping[str, Any] | None, b: Mapping[str, Any]) -> bool:
    return a is not None and (a.get("bar") or {}).get("top") == (b.get("bar") or {}).get("top") and _ys(a) == _ys(b)


def step(read: dict, page: Mapping[str, Any], *, max_wait: int, vocabulary=None) -> str:
    """Feed one observed page of the selected book: ``wait`` (the last wheel step has not arrived), ``scroll`` (send
    one wheel step) or ``done`` (``read["book"]``; ``why`` names what stopped a partial reading)."""
    if read["done"]:
        return "done"
    page = {k: page.get(k) for k in ("title", "idol", "stats", "rows", "protected", "dropped", "bar")}
    bar, shift = page["bar"], None
    if not read["pages"]:
        if bar is not None and not bar["at_top"]:
            read["pages"], read["shifts"] = [page], [None]
            return _finish(read, "not_at_top", vocabulary)
    else:
        shift = page_shift(read["pages"][-1], page)
        still, read["last"] = same_view(read["last"], page), page
        arrived = shift is not None and shift > 0 and (
            bar["at_bottom"] or shift >= 2 * MIN_MOVE or (still and shift >= MIN_MOVE))
        if not arrived:
            read["waited"] += 1
            if read["waited"] <= max_wait:
                return "wait"
            if same_view(read["pages"][-1], page) and not read["resent"]:
                read["waited"], read["resent"] = 0, True          # the step never arrived; it only scrolls: once more
                return "scroll"
            return _finish(read, "scroll_unread", vocabulary)
        page["rows"] = [{**r, "clipped": bool(r.get("clipped")) or r["y"] < FIRST_Y - 4} for r in page["rows"]]
    read["pages"].append(page)
    read["shifts"].append(shift)
    read.update(waited=0, last=None, resent=False)
    if bar is None or bar["at_bottom"]:
        return _finish(read, None, vocabulary)
    if read["scrolls"] >= MAX_SCROLLS:
        return _finish(read, "scroll_budget", vocabulary)
    read["scrolls"] += 1
    return "scroll"


def _whole(read: Mapping[str, Any], count: int) -> bool:
    """The rows of all pages sit on one row grid from the first row down without a gap, and the list ends after the
    last one."""
    seen, offset = set(), 0
    for page, shift in zip(read["pages"], read["shifts"]):
        offset += shift or 0
        for y in _ys(page):
            index = round((y + offset - FIRST_Y) / PITCH)
            if abs(y + offset - FIRST_Y - index * PITCH) > ROW_TOL:
                return False
            seen.add(index)
    last = read["pages"][-1]
    ends = max(_ys(last), default=0) >= LAST_Y_MIN if last["bar"] is not None else count <= 3
    return ends and seen == set(range(count))


def _finish(read: dict, why: str | None, vocabulary) -> str:
    merged = kb.merge_detail_pages(read["pages"], shifts=read["shifts"], vocabulary=vocabulary)
    unknowns = [u for u in merged["unknowns"] if u != "rows.count_unverified"]
    rows = merged["rows"]
    if why is None and not _whole(read, len(rows)):
        why = "rows_gap"
    if why is not None:
        unknowns.append("rows.partial")
    whole = bool(rows) and not unknowns and all(k in merged["stats"] for k in kb.STATS)
    levels = [r["level"] for r in rows if isinstance(r.get("level"), int)]
    read["book"] = {"title": merged["title"], "idol": merged["idol"], "stats": merged["stats"],
                    "rows": [{k: r.get(k) for k in ("name", "level", "effect", "clipped")} for r in rows],
                    "protected": merged["protected"], "max_level": max(levels) if levels else None,
                    "knowhow_count": len(rows) if whole else None, "rows_partial": not whole, "complete": whole,
                    "unknowns": unknowns}
    read.update(done=True, why=why or (None if whole else ",".join(unknowns) or "stats"))
    read["pages"], read["shifts"], read["last"] = [], [], None
    return "done"


def same_book(book: Mapping[str, Any], page: Mapping[str, Any] | None) -> bool:
    """The detail pane shows this book (before it is sold): the same stats, the Lv of the rows in view where they are in
    the list (the last book read is still scrolled to its end), no lock, and not another idol's title."""
    if not page or book.get("protected") is not False or page.get("protected") is not False:
        return False
    bar = page.get("bar") or {"at_top": True}
    shown = [r.get("level") for r in page.get("rows") or () if not r.get("clipped")]
    kept = [r.get("level") for r in book.get("rows") or ()]
    starts = [0] if bar["at_top"] else range(1, len(kept) - len(shown) + 1)
    return (bool(shown) and any(shown == kept[i:i + len(shown)] for i in starts) and dict(page.get("stats") or {}) == dict(book.get("stats") or {})
            and (not page.get("idol") or not book.get("idol") or page["idol"] == book["idol"]))


# ---- library ----------------------------------------------------------------------------------------------------
def settings_of(keep: Mapping[str, Any] | None) -> kk.KeepSettings:
    keep = keep or {}
    return kk.KeepSettings(sell=keep.get("sell") is True, lock=keep.get("lock") is True,
                           strategy=keep.get("strategy") or "useless_only")


def plan(books: Sequence[Mapping[str, Any]], inventory: kb.KnowhowInventory, wanted: Sequence, keep: Mapping | None,
         *, now: dt.datetime) -> dict:
    """The keep plan (same shape as the library scan's keep step) for whole books in page order, judged against a copy
    of the library that already holds them."""
    from agent.core.knowhow_scan import library_sync

    settings = settings_of(keep)
    library = dataclasses.replace(inventory, books=dict(inventory.books), pending=list(inventory.pending),
                                  recent=list(inventory.recent))
    records = kb.store_reward_books(library, books, now=now)
    report = kk.plan_new_books(records, library, wanted, settings, in_inventory=True, sync=library_sync(library))
    verdicts = [{**v, "grid_index": i} for i, v in enumerate(report["verdicts"])]
    pick = lambda action: [v["grid_index"] for v in verdicts if v["action"] == action]  # noqa: E731
    return {"settings": dataclasses.asdict(settings), "verdicts": verdicts, "counts_ok": report["counts_ok"],
            "synced": report["synced"], "queue": pick("lock"), "would_sell": pick("sell"), "locked": [], "sold": [],
            "uncertain": None, "outcome": "done"}


def settle(review: dict, *, home: bool, inventory: Path | None = None, now: dt.datetime | None = None,
           export=kb.export_ui_module) -> dict:
    """End of a run segment: the review's books go into the private inventory. ``home`` (Maa pressed OK and the Produce
    ended): whole books become library copies. Otherwise -- the page is still open, the user may re-draw or sell there --
    they wait in ``pending`` as before, and move once OK was pressed. Returns the counts for the wing report."""
    path = inventory or kb.INVENTORY_PATH
    now = now or dt.datetime.now(dt.timezone.utc)
    sold = set((review.get("plan") or {}).get("sold") or ())
    books = [b for i, b in sorted(review["books"].items(), key=lambda kv: int(kv[0])) if int(i) not in sold]
    whole = bool(review.get("complete")) and all(b.get("complete") for b in books)
    keep = review.get("plan") or {}
    # a planned lock that was not made here is left to the library read, which finds the books as new
    unlocked = [i for i in keep.get("queue") or () if i not in keep["locked"] and i != keep.get("uncertain")]
    state, want = review.get("ingested"), "stored" if home and whole and not unlocked else "pending"
    if state is True:
        state = "pending"                    # memory written before 2026-12-31
    if review["books"] and state != "stored" and state != want:     # also when every book was sold: nothing is left to read
        inv = kb.load_inventory(path)
        stamp = review.get("pending_at")
        if stamp:                            # this Produce's own waiting copies
            inv.pending = [p for p in inv.pending if p.first_seen != stamp]
        if want == "stored":
            kb.store_reward_books(inv, books, now=now)
        else:
            review["pending_at"] = now.isoformat(timespec="microseconds")
            kb.ingest_reward_books(inv, books, seen_at=review["pending_at"])
        kb.save_inventory(inv, path)
        review["ingested"] = want
        export(inv)
    return {"books": len(review["books"]), "whole": whole, "stored": review.get("ingested") == "stored",
            "partial": [int(i) for i, b in sorted(review["books"].items(), key=lambda kv: int(kv[0]))
                        if not b.get("complete")], "keep": dict(keep) or None}


class Library:
    """The user's knowhow library as the settlement review needs it (loaded on first use; never written here)."""

    def __init__(self, inventory: Path | None = None, profile: Path | None = None):
        self.paths = (inventory or kb.INVENTORY_PATH, profile or kb.PROFILE_PATH)
        self._inventory = self._vocabulary = None

    @property
    def inventory(self) -> kb.KnowhowInventory:
        if self._inventory is None:
            self._inventory = kb.load_inventory(self.paths[0])
        return self._inventory

    @property
    def vocabulary(self):
        if self._vocabulary is None:
            from agent.core import knowhow_vocab as kv
            self._vocabulary = kv.Vocabulary.load(table=kv.learn_table([b.to_dict() for b in self.inventory.books.values()]))
        return self._vocabulary

    def plan(self, books: Sequence[Mapping[str, Any]], keep: Mapping | None) -> dict:
        return plan(books, self.inventory, kb.load_wanted_from_profile(self.paths[1]), keep,
                    now=dt.datetime.now(dt.timezone.utc))
