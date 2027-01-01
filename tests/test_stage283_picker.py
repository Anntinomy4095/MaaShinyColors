"""283 picker-only regression tests. No game host or input."""
from pathlib import Path
import unittest

from agent.core import stage283_picker as picker
from agent.core import wing_team_edit as wte
from tests.private_frames import needs_frames

CAP = Path(__file__).resolve().parents[1] / "dev_assets/private/captures-20261221-111312Z"

LONG_THUMB = Path(__file__).resolve().parents[1] / "dev_assets/private/picker-long-thumb/page-and-a-half.png"


def tile(card, col=1, **fields):
    return {"status": "accepted", "card_id": card, "slot": f"r1c{col}", **fields}


def page(*tiles, thumb=191, bottom=False, kind="support", offset=184):
    return {"picker_kind": kind, "picker_tiles": list(tiles), "picker_offset": offset,
            "picker_thumb_top": thumb, "picker_at_bottom": bottom}


class _PickerCase(unittest.TestCase):
    def setUp(self):
        self.state = {"phase": "opening"}
        self.active = {"slot": "S1", "picker_kind": "support", "to": "wanted", "kind": "pick"}

    def step(self, obs, **kwargs):
        return picker.picker_step(obs, self.state, self.active, max_scrolls=kwargs.pop("max_scrolls", 30), **kwargs)


class PickerTests(_PickerCase):
    def test_filtered_list_rechecks_an_unread_tile_before_pausing(self):
        bad = dict(page(tile("other"), tile(None, 2, status="rejected"), bottom=True),
                   picker_filter_on=True, picker_scrollbar="none", now=1.0)
        self.assertEqual(self.step(bad)["action"], "wait")
        self.assertEqual(self.step(dict(bad, now=1.2))["action"], "wait")
        good = dict(bad, now=2.5, picker_tiles=[tile("other"), tile("wanted", 2)])
        self.assertEqual(self.step(good)["action"], "pick_card")
        self.setUp()
        self.assertEqual(self.step(bad)["action"], "wait")
        self.assertEqual(self.step(dict(bad, now=2.5))["reason"], "team_edit_scan_incomplete")
        self.setUp()
        self.assertEqual(self.step(bad)["action"], "wait")
        blank = dict(bad, now=2.5, picker_tiles=[tile("other"), tile(None, 2, status="rejected", blank=True)])
        self.assertEqual(self.step(blank)["reason"], "team_edit_scan_incomplete")

    def test_filtered_list_without_a_scrollbar_ends_only_after_a_second_look(self):
        short = dict(page(tile("other"), thumb=None), picker_filter_on=True, picker_scrollbar="none", now=1.0)
        self.assertEqual(self.step(short)["reason"], "picker_recheck_end")
        longer = dict(page(tile("other"), tile("more", 2)), picker_filter_on=True, picker_scrollbar="ok", now=2.5)
        self.assertEqual(self.step(longer)["action"], "scroll")
        self.setUp()
        self.assertEqual(self.step(short)["action"], "wait")
        self.assertEqual(self.step(dict(short, now=2.5))["reason"], "team_edit_card_not_found")

    @needs_frames(LONG_THUMB)
    def test_list_of_a_page_and_a_half_is_scrolled(self):
        import numpy as np
        from PIL import Image

        from agent.core import wing_screen

        rgb = np.asarray(Image.open(LONG_THUMB).convert("RGB"))
        for read in (picker.read_picker, wing_screen.read_picker):
            got = read(rgb, True)
            self.assertEqual((got["picker_scrollbar"], got["picker_thumb_top"], got["picker_at_bottom"]), ("ok", 191, False))
        self.active.update(to="2040230040")
        step = self.step(dict(picker.read_picker(rgb, True), picker_kind="support", picker_filter_on=True, now=1.0))
        self.assertEqual((step["action"], step["dir"]), ("scroll", "down"))

    def test_transient_gap_does_not_poison_the_rest_of_the_list(self):
        first = dict(page(tile("other"), tile(None, 2, status="rejected")), now=1.0)
        self.assertEqual(self.step(first)["action"], "wait")
        clean = dict(page(tile("other"), tile("shared", 2)), now=2.5)
        self.assertEqual(self.step(clean)["action"], "scroll")
        last = dict(page(tile("shared"), thumb=612, bottom=True), now=4.0, settled=True)
        self.assertEqual(self.step(last)["reason"], "team_edit_card_not_found")
        self.setUp()
        self.assertEqual(self.step(first)["action"], "wait")
        self.assertEqual(self.step(dict(first, now=2.5))["action"], "scroll")
        self.assertEqual(self.step(dict(last, picker_tiles=[tile("other")]))["reason"], "team_edit_scan_incomplete")

    def test_incomplete_scans_are_not_reported_as_missing_cards(self):
        from agent.core.stage283_exec import stop_text

        reasons = ("scan_incomplete", "scroll_overlap_lost", "scroll_stalled", "card_not_found")
        labels = {stop_text("team_edit_" + reason) for reason in reasons}
        self.assertEqual(len(labels), len(reasons))
        self.assertNotIn("自动编队暂停", labels)

    def test_whole_grid_is_open_and_the_rect_stays_inside_the_tile(self):
        for kind, slot in (("support", "S1"), ("produce", "P")):
            for offset in range(170, 324, 7):
                for row in (1, 2, 3):
                    for col in range(1, 8):
                        self.setUp()
                        self.active.update(slot=slot, picker_kind=kind)
                        wanted = dict(tile("wanted", col), slot=f"r{row}c{col}")
                        got = self.step(page(wanted, offset=offset, kind=kind))
                        if got["action"] != "pick_card":
                            self.assertEqual((row, got["reason"]), (3, "team_edit_tile_misaligned"))   # cut by the viewport
                            continue
                        x, y, w, h = wte.tile_rect(got["row"], got["col"], got["phase"])
                        left, top = wte.GRID_X0 + wte.GRID_DX * (col - 1), offset + wte.GRID_DY * (row - 1)
                        self.assertTrue(left <= x and top <= y and x + w <= left + wte.GRID_TILE
                                        and y + h <= top + wte.GRID_TILE, (kind, offset, row, col))
        self.setUp()
        self.assertEqual(self.step(page(tile("wanted", 2)), verified_intents=frozenset())["reason"],
                         "team_edit_tile_not_enabled")

    def test_unsafe_candidates(self):
        for tiles, expected in [
            ([tile("wanted", disabled=True)], "team_edit_tile_not_enabled"),
            ([tile("wanted", in_unit=True)], "team_edit_badge_mismatch"),
            ([tile("wanted"), tile("wanted", 3)], "team_edit_tile_ambiguous"),
        ]:
            with self.subTest(tiles=tiles):
                self.setUp()
                self.assertEqual(self.step(page(*tiles))["reason"], expected)

    def test_rewind_and_settle_before_tap(self):
        current = page(tile("other"), thumb=390, bottom=True)
        self.assertEqual(self.step(current)["dir"], "up")
        self.assertEqual(self.step(current)["action"], "wait")
        target = page(tile("wanted"))
        self.assertEqual(self.step(target)["action"], "wait")
        self.assertEqual(self.step(target)["action"], "pick_card")
        self.assertEqual(self.state["phase"], "picking")

    def test_repeated_frames_do_not_mean_missing(self):
        initial = page(tile("other"))
        self.assertEqual(self.step(initial)["dir"], "down")
        for _ in range(wte.STALL_RESENDS):
            self.assertEqual(self.step(initial)["action"], "wait")
            self.assertEqual(self.step(initial)["dir"], "down")
        self.assertEqual(self.step(initial)["action"], "wait")
        self.assertEqual(self.step(initial)["reason"], "team_edit_scroll_stalled")

    def test_verified_bottom_requires_overlap(self):
        for other, expected in [("shared", "team_edit_card_not_found"), ("skipped", "team_edit_scroll_overlap_lost")]:
            self.setUp()
            self.assertEqual(self.step(page(tile("shared")))["dir"], "down")
            last = page(tile(other), thumb=612, bottom=True)
            self.assertEqual(self.step(last)["action"], "wait")
            self.assertEqual(self.step(last)["reason"], expected)

    def test_recognition_gap_does_not_prove_missing(self):
        initial = page(tile("other"), tile(None, 2, status="rejected"))
        self.assertEqual(self.step(initial)["action"], "scroll")
        last = page(tile("other"), thumb=610, bottom=True)
        self.assertEqual(self.step(last)["action"], "wait")
        self.assertEqual(self.step(last)["reason"], "team_edit_scan_incomplete")

    def test_a_badge_over_a_unit_member_does_not_spoil_the_scan(self):
        for kind, expected in (("replace", "team_edit_card_not_found"), ("s_swap", "team_edit_scan_incomplete")):
            with self.subTest(kind=kind):
                self.setUp()
                self.active["kind"] = kind
                self.assertEqual(self.step(page(tile("first"), tile("shared", 2)))["action"], "scroll")
                last = page(tile("shared"), tile("last", 2), tile(None, 3, status="rejected", in_unit=True),
                            thumb=612, bottom=True)
                self.assertEqual(self.step(last)["action"], "wait")
                got = self.step(last)
                self.assertEqual(got["reason"], expected)
                self.assertEqual(got.get("seen"), ["first", "last", "shared"] if kind == "replace" else None)

    def test_wheel_budget_includes_stalls(self):
        first = page(tile("other"))
        self.assertEqual(self.step(first, max_scrolls=1)["action"], "scroll")
        self.assertEqual(self.step(first, max_scrolls=1)["action"], "wait")
        self.assertEqual(self.step(first, max_scrolls=1)["reason"], "team_edit_scroll_budget")

    def test_unreadable_motion_is_bounded(self):
        self.assertEqual(self.step(page(tile("other")))["action"], "scroll")
        for _ in range(wte.SETTLE_WAITS):
            self.assertEqual(self.step(page(offset=None))["action"], "wait")
        self.assertEqual(self.step(page(offset=None))["reason"], "team_edit_scroll_unsettled")


@unittest.skipUnless((CAP / "frame-000065.png").is_file(), "No private 283 picker frames")
class PickerReplayTests(_PickerCase):
    @staticmethod
    def read(n, kind="support"):
        import numpy as np
        from PIL import Image
        with Image.open(CAP / f"frame-{n:06d}.png") as image:
            return dict(picker.read_picker(np.asarray(image.convert("RGB"))), picker_kind=kind)

    @needs_frames("captures-20261221-111312Z/frame-000117.png")
    def test_s04_replacements_and_s07_badge(self):
        p = self.read(28, "produce")
        self.assertTrue(p["picker_at_top"])
        self.assertTrue(p["picker_tiles"][1]["in_unit"])
        self.active.update(slot="P", picker_kind="produce", to=p["picker_tiles"][2]["card_id"])
        self.assertEqual(self.step(p)["intent"], wte.tile_intent(1, 3))
        self.setUp()
        s = self.read(65)
        self.active["to"] = s["picker_tiles"][0]["card_id"]
        self.assertEqual(self.step(s)["intent"], wte.tile_intent(1, 1))
        self.state = {"phase": "opening"}
        swapped = self.read(117)
        self.assertEqual(self.step(swapped)["reason"], "team_edit_badge_mismatch")
        self.state = {"phase": "opening"}
        self.active.update(slot="S2", other="S1", kind="s_swap")
        self.assertEqual(self.step(swapped)["intent"], wte.tile_intent(1, 1))

    @needs_frames("captures-20261221-111312Z/frame-000094.png")
    def test_real_s06_opened_mid_list(self):
        mid = self.read(94)
        self.assertFalse(mid["picker_at_top"])
        self.assertFalse(mid["picker_at_bottom"])
        top = self.read(65)
        self.active["to"] = top["picker_tiles"][0]["card_id"]
        self.assertEqual(self.step(mid)["dir"], "up")
        self.assertEqual(self.step(mid)["action"], "wait")
        self.assertEqual(self.step(top)["action"], "wait")
        self.assertEqual(self.step(top)["action"], "pick_card")
