"""絞り込み by idol in the W.I.N.G. / Halo team-edit pickers (RunOptions.picker_filter)."""
import unittest
from pathlib import Path
from unittest import mock

from agent.core import picker_sort as ps
from agent.core import pipeline_actions as pa
from agent.core import wing_nav as nav
from agent.core import wing_screen as wsc
from agent.core import wing_team_edit as wte
from tests.private_frames import needs_frames

ROOT = Path(__file__).resolve().parents[1]
CAPTURES = ROOT / "dev_assets/private/captures-20261221-111312Z"
ONE_ROW = ROOT / "dev_assets/private/stage283/replay-frames/picker-filtered-one-row.png"
LONG_POPUP = next((p / "dev_assets/private/training-tickets-20261127" for p in (ROOT, *ROOT.parents)
                   if (p / "dev_assets/private/training-tickets-20261127").is_dir()), ROOT / "missing")
MODEL = ROOT / "dev_assets/private/models/ppocr_v6_small"
P, S1, S2, S3, S4, GUEST = "1040020030", "2040070080", "2040080010", "2040060080", "2040050080", "2040150010"
LIBRARY = ({P: {"idol": "風野灯織"}, S1: {"idol": "三峰結華"}, S2: {"idol": "大崎甜花"}}, "x")
F = wte.FILTER_INTENTS


def acc(card):
    return {"status": "accepted", "card_id": card, "candidates": [[card, 0.95, 0.9]], "blank": False}


def tile(slot, card):
    return {"slot": slot, "status": "accepted", "card_id": card}


def picker(tiles, on=False, kind="support", bar="ok", bottom=False):
    return {"picker_kind": kind, "picker_offset": 184, "picker_thumb_top": 191 if bar == "ok" else None,
            "picker_at_bottom": bottom if bar == "ok" else None, "picker_scrollbar": bar, "picker_tiles": tiles,
            "picker_header": ps.Header("Lv順", "desc", not on).to_dict()}


def popup(count, *names):
    """``names``: (given name, y, ticked)."""
    return {"team_filter": {"count": count, "items": [{"text": n, "box": [450, y, 60, 24], "tick": 0.13 if t else 0.0}
                                                      for n, y, t in names]}}


class FlowTests(unittest.TestCase):
    def setUp(self):
        for patch in (mock.patch.object(wte, "VERIFIED_INTENTS", frozenset(wte.PICKER_INTENTS + wte.SORT_POPUP_INTENTS)),
                      mock.patch("agent.core.stage283_team._default_library", return_value=LIBRARY)):
            patch.start()
            self.addCleanup(patch.stop)

    def start(self, slots, **option):
        rt = nav.WingNavRuntime(options=nav.RunOptions(mode="start", team_edit=True, picker_filter=True, **option))
        rt.memory.target_unit = 17
        rt.memory.team_slots = {"P": P, "S": [S1, S2, S3, S4], "guest": GUEST}
        cards = {"P": acc(P), "S1": acc(S1), "S2": acc(S2), "S3": acc(S3), "S4": acc(S4), "guest": acc(GUEST)}
        cards.update({s: acc("2040990010" if s != "P" else "1040990010") for s in slots})
        self.unit = {"unit_index": 17, "unit_total": 20, "unit_page": 1, "unit_cards": cards}
        self.assertEqual(rt.decide("UnitSelect", self.unit).intent, wte.SLOT_INTENTS[slots[0]])
        return rt

    def to_applied(self, rt, count=161):
        """Popup open -> both idols ticked -> 決定."""
        self.assertEqual(rt.decide("TeamFilter", popup(count, ("真乃", 200, False))).intent, F["down"])
        seen = lambda a, b: (("結華", 300, a), ("甜花", 400, b))  # noqa: E731
        d = rt.decide("TeamFilter", popup(count, *seen(False, False)))
        self.assertEqual((d.intent, d.detail["idol"]), (F["tick"], "結華"))
        x, y, w, h = d.target
        self.assertTrue(385 - 25 <= x <= 385 + 25 and 300 <= y + h // 2 <= 324, d.target)      # the box left of the name
        self.assertTrue(rt.act("TeamFilter", d)[0] or not rt.is_active())
        self.assertEqual(rt.decide("TeamFilter", popup(count, *seen(False, False))).action, "wait")
        self.assertEqual(rt.decide("TeamFilter", popup(20, *seen(True, False))).detail["idol"], "甜花")
        self.assertEqual(rt.decide("TeamFilter", popup(38, *seen(True, True))).intent, F["apply"])

    def test_both_support_cards_in_one_filter(self):
        rt = self.start(["S1", "S2"])
        d = rt.decide("IdolPicker", picker([tile("r1c1", "2040880010")]))
        self.assertEqual((d.intent, d.detail["idols"]), (F["open"], ["結華", "甜花"]))
        self.to_applied(rt)
        self.assertEqual(rt.decide("IdolPicker", picker([tile("r1c1", "2040880010")])).action, "wait")    # not ON yet
        both = picker([tile("r1c2", S1), tile("r2c3", S2)], on=True, bar="none")
        self.assertEqual(rt.decide("IdolPicker", both).action, "wait")                                     # settle
        self.assertEqual(rt.decide("IdolPicker", both).intent, "picker_tile_r1c2")
        # the second slot reopens the filtered list: picked without another popup
        self.unit["unit_cards"]["S1"] = acc(S1)
        self.assertEqual(rt.decide("UnitSelect", self.unit).intent, wte.SLOT_INTENTS["S2"])
        self.assertEqual(rt.decide("IdolPicker", both).intent, "picker_tile_r2c3")
        self.assertEqual(sum(e["event"] == "picker_filter_open" for e in rt.log), 1)

    def test_p_picker_has_its_own_filter(self):
        rt = self.start(["P"])
        rt.memory.team_edit["filter"] = {"kind": "support", "phase": "applied", "want": ["結華"]}
        d = rt.decide("IdolPicker", picker([tile("r1c1", "1040880010")], kind="produce"))
        self.assertEqual((d.intent, d.detail["idols"]), (F["open"], ["灯織"]))

    def test_first_screen_needs_no_filter_and_a_left_filter_is_reset(self):
        rt = self.start(["S1"])
        self.assertEqual(rt.decide("IdolPicker", picker([tile("r1c4", S1)])).intent, "picker_tile_r1c4")
        rt = self.start(["S1"])
        self.assertEqual(rt.decide("IdolPicker", picker([tile("r1c1", "2040880010")], on=True)).intent, F["open"])
        self.assertEqual(rt.decide("TeamFilter", popup(8, ("真乃", 200, True))).intent, F["reset"])

    def test_missing_card_stops_at_the_end_of_the_short_list(self):
        rt = self.start(["S1", "S2"])
        rt.decide("IdolPicker", picker([tile("r1c1", "2040880010")]))
        self.to_applied(rt)
        only = picker([tile("r1c2", S1)], on=True, bar="none")
        rt.decide("IdolPicker", only)
        d = rt.decide("IdolPicker", only)
        self.assertEqual((d.action, d.reason), ("stop", "team_edit_card_not_in_list"))

    def test_failed_popup_falls_back_to_the_scan(self):
        rt = self.start(["S1"])
        full = picker([tile("r1c1", "2040880010")])
        rt.decide("IdolPicker", full)
        self.assertEqual(rt.decide("TeamFilter", popup(20, ("真乃", 200, True))).intent, F["cancel"])      # a foreign tick
        self.assertEqual(rt.decide("IdolPicker", full).intent, "picker_scroll_down")
        rt = self.start(["S1"])
        rt.decide("IdolPicker", full)
        reasons = [rt.decide("IdolPicker", full) for _ in range(wte.FILTER_WAITS + 1)]                     # never opened
        self.assertEqual({d.action for d in reasons[:-1]}, {"wait"})
        self.assertEqual(reasons[-1].intent, "picker_scroll_down")

    def test_long_popup_scrolls_past_the_sections_without_names(self):
        rt = self.start(["S1"])
        rt.decide("IdolPicker", picker([tile("r1c1", "2040880010")]))
        for n in range(20):         # live サポート popup 2026-12-24: skills, live skills, ... then the idols
            section = {"team_filter": {"count": 545, "items": [{"text": f"スキル{n}", "box": [300, 200, 60, 24]}]}}
            self.assertEqual(rt.decide("TeamFilter", section).intent, F["down"], n)
        self.assertEqual(rt.decide("TeamFilter", popup(545, ("結華", 300, False))).intent, F["tick"])
        self.assertGreaterEqual(nav.REPEAT_LIMITS[F["down"]], 40)

    def test_unconfirmed_list_stops(self):
        rt = self.start(["S1", "S2"])
        full = picker([tile("r1c1", "2040880010")])
        rt.decide("IdolPicker", full)
        self.to_applied(rt)
        last = [rt.decide("IdolPicker", full) for _ in range(wte.FILTER_WAITS + 1)][-1]
        self.assertEqual((last.action, last.reason), ("stop", "picker_filter_unverified"))

    def test_off_by_default_and_not_ours(self):
        rt = self.start(["S1"])
        rt.options = nav.RunOptions(mode="start", team_edit=True)
        self.assertEqual(rt.decide("IdolPicker", picker([tile("r1c1", "2040880010")])).intent, "picker_scroll_down")
        d = rt.decide("TeamFilter", popup(161))                       # not opened by the run: キャンセル
        self.assertEqual((d.intent, d.reason), ("picker_filter_cancel", "detour"))
        self.assertFalse(nav.RunOptions().picker_filter)
        with self.assertRaises(ValueError):
            nav.RunOptions(mode="start", picker_filter=True)

    def test_sort_first_then_filter(self):
        rt = self.start(["S1"], picker_sort=True)
        rt.attributes = {S1: "Vo"}
        unsorted = dict(picker([tile("r1c1", "2040880010")]), picker_header=ps.Header("デフォルト", "desc", True).to_dict())
        self.assertEqual(rt.decide("IdolPicker", unsorted).intent, wte.SORT_OPEN_INTENT)


class WiringTests(unittest.TestCase):
    def test_targets_and_dynamic_tick(self):
        table = pa.default_table()
        for key, intent in F.items():
            entry = table.get(nav.action_id(intent))
            self.assertEqual((tuple(entry.rect), entry.consuming, entry.enabled), (wte.FILTER_RECTS[key], False, True))
            self.assertIn(intent, nav.screen_intents("IdolPicker" if key == "open" else "TeamFilter"))
        node, _ = pa.DYNAMIC_TARGETS["wing-picker-filter-idol"]
        self.assertEqual(node, "SC.Wing.Click.TeamFilter." + F["tick"])
        host = (ROOT / "browser_host/PipelineInput.cs").read_text(encoding="utf-8-sig")
        self.assertIn(f'["wing-picker-filter-idol"] = "{node}"', host)
        self.assertGreaterEqual(nav.REPEAT_LIMITS[F["tick"]], 5)


@unittest.skipUnless(CAPTURES.is_dir() and (MODEL / "rec.onnx").is_file(), "private picker captures not available")
class RecordedPopupTests(unittest.TestCase):
    """Frames 117 list -> 120 popup top -> 123 結華 visible -> 134 ticked, 161 -> 8 -> 136 filtered list, read by the
    W.I.N.G. screen reader (the same サポートアイドル編成 page in the 283 Stage)."""

    @classmethod
    def setUpClass(cls):
        import sys

        sys.path.insert(1, str(ROOT / "tools"))
        from replay_ocr import MaaOcrRecognizer

        cls.recognizer = MaaOcrRecognizer(MODEL)
        cls.classifier = wsc.ScreenClassifier(customs={"SC.Wing.State": lambda p, f: True})

    def observe(self, path):
        import numpy as np
        from maa.pipeline import JOCR, JRecognitionType
        from PIL import Image

        rgb = np.asarray(Image.open(path).convert("RGB"))
        detail = self.recognizer.tasker.post_recognition(JRecognitionType.OCR, JOCR(expected=["^.*$"], threshold=0.3),
                                                         np.ascontiguousarray(rgb[:, :, ::-1])).wait().get()
        texts = [(r.text, tuple(r.box)) for r in detail.nodes[0].recognition.all_results]
        frame = wsc.Frame(texts, lambda: rgb, key=path.name)
        screen = self.classifier.classify(frame).screen
        return screen, wsc.read_screen(screen, self.classifier.evaluator, frame)

    @needs_frames("captures-20261221-111312Z/frame-000117.png")
    def test_filter_to_the_card(self):
        with mock.patch("agent.core.stage283_team._default_library", return_value=LIBRARY):
            flow = FlowTests()
            rt = FlowTests.start(flow, ["S1"])
            got = []
            for number in (117, 120, 123, 134, 136, 136):
                screen, reading = self.observe(CAPTURES / f"frame-{number:06d}.png")
                decision = rt.decide(screen, reading)
                got.append((screen, decision.intent or decision.action))
        self.assertEqual(got, [("IdolPicker", F["open"]), ("TeamFilter", F["down"]), ("TeamFilter", F["tick"]),
                               ("TeamFilter", F["apply"]), ("IdolPicker", "wait"), ("IdolPicker", "picker_tile_r1c7")])

    @needs_frames("wing_samples/2026-12-31/picker-lv-ascending-last-row.png")
    def test_last_row_of_an_ascending_list(self):
        frame = ROOT / "dev_assets/private/wing_samples/2026-12-31/picker-lv-ascending-last-row.png"
        screen, reading = self.observe(frame)
        header = reading["picker_header"]
        self.assertEqual((screen, header["key"], header["direction"], header["filter_off"]),
                         ("IdolPicker", "Lv順", "asc", False))
        found = wte.find_tile(reading["picker_tiles"], reading["picker_offset"], None, "2040050080")
        self.assertEqual((found.get("intent"), found.get("verified")), ("picker_tile_b_r3c2", True))

    @unittest.skipUnless(LONG_POPUP.is_dir(), "training popup captures not available")
    def test_long_support_popup_is_read(self):
        screen, reading = self.observe(LONG_POPUP / "list-filter-popup.png")      # title top left, no idol in view
        self.assertEqual((screen, reading["team_filter"]["count"]), ("TeamFilter", 542))
        screen, reading = self.observe(LONG_POPUP / "filter-idol-section.png")
        ticks = {i["text"]: i.get("tick") for i in reading["team_filter"]["items"]}
        self.assertEqual((screen, ticks["結華"], ticks["凛世"]), ("TeamFilter", 0.0, 0.0))

    @unittest.skipUnless(ONE_ROW.is_file(), "live frame of 2026-12-24 not available")
    def test_a_filtered_list_of_four_cards_is_read(self):
        screen, reading = self.observe(ONE_ROW)
        self.assertEqual((screen, reading["picker_scrollbar"], reading["picker_header"]["filter_off"]),
                         ("IdolPicker", "none", False))
        self.assertEqual([t["card_id"] for t in reading["picker_tiles"] if t["status"] == "accepted"],
                         ["2040180010", "2040180020", "2040180040", "2040180070"])


if __name__ == "__main__":
    unittest.main()
