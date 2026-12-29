"""絞り込み by idol in the 283 card pickers: pure decisions, the planner around them and the recorded popup."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from agent.core import stage283_exec as ex
from agent.core import stage283_filter as fl
from agent.core import stage283_team_edit as te
from tests.private_frames import needs_frames

ROOT = Path(__file__).resolve().parents[1]
CAPTURES = ROOT / "dev_assets/private/captures-20261221-111312Z"
ONE_ROW = ROOT / "dev_assets/private/stage283/replay-frames/picker-filtered-one-row.png"
MODEL = ROOT / "dev_assets/private/models/ppocr_v6_small"
LIBRARY = ({"2040070080": {"idol": "三峰結華"}, "2040070099": {"idol": "三峰結華"}, "2040080010": {"idol": "大崎甜花"}}, "x")


def item(text, y, pink=0.0):
    return {"text": text, "box": (450, y, 60, 24), "pink": pink}


class PopupStepTests(unittest.TestCase):
    def test_ticks_then_applies_only_after_the_count_fell(self):
        flt = fl.new_filter(["結華"])
        self.assertEqual(fl.popup_step(flt, 161, [item("結華", 300)])["kind"], "tick")
        self.assertEqual(fl.popup_step(flt, 161, [item("結華", 300)])["reason"], "filter_tick_pending")
        self.assertEqual(fl.popup_step(flt, 161, [item("結華", 300, 0.9)])["reason"], "filter_count_unchanged")
        self.assertEqual(fl.popup_step(flt, 8, [item("結華", 300, 0.9)]), {"kind": "apply", "count": 8})

    def test_foreign_tick_and_unread_count_cancel(self):
        flt = fl.new_filter(["結華"])
        self.assertEqual(fl.popup_step(flt, 20, [item("甜花", 300, 0.9)])["kind"], "cancel")
        flt = fl.new_filter(["結華"])
        kinds = [fl.popup_step(flt, None, [])["kind"] for _ in range(fl.MAX_HOLDS + 1)]
        self.assertEqual(kinds, ["hold"] * fl.MAX_HOLDS + ["cancel"])

    def test_active_filter_is_reset_first_and_scrolling_is_bounded(self):
        flt = fl.new_filter(["結華"], reset=True)
        self.assertEqual(fl.popup_step(flt, 8, [item("甜花", 300, 0.9)])["kind"], "reset")
        self.assertEqual(fl.popup_step(flt, 8, [item("甜花", 300, 0.9)])["reason"], "filter_reset_pending")
        kinds = [fl.popup_step(flt, 161, [item("甜花", 300)])["kind"] for _ in range(fl.MAX_WHEELS + 1)]
        self.assertIn("cancel", kinds)
        self.assertLessEqual(kinds.count("scroll"), fl.MAX_WHEELS)

    def test_fast_rounds_do_not_shorten_the_wait(self):
        flt = fl.new_filter(["結華"])
        kinds = [fl.popup_step(flt, None, [], now=i * 0.3)["kind"] for i in range(25)]    # 7.2 s
        self.assertEqual(set(kinds), {"hold"})
        self.assertEqual([fl.popup_step(flt, None, [], now=60.0 + 2 * i)["kind"] for i in range(2)][-1], "cancel")
        self.assertEqual(flt["phase"], "failed")
        state = te.new_edit_state()
        loading = lambda now: te.plan_team_step({"page": "team_picker", "loading": True, "now": now}, {}, state)["action"]
        self.assertEqual({loading(i * 0.3) for i in range(33)}, {"wait"})                 # 9.6 s
        self.assertEqual([loading(20.0 + 2 * i) for i in range(3)][-1], "pause")

    def test_unknown_card_means_no_filter(self):
        with patch("agent.core.stage283_team._default_library", return_value=LIBRARY):
            self.assertEqual(fl.names_of(["2040070080", "2040070099", "2040080010"]), ["結華", "甜花"])
            self.assertIsNone(fl.names_of(["2040070080", "9999999999"]))


class LoopOrderTests(unittest.TestCase):
    def test_every_order_holds_the_same_nodes(self):
        base = ex.loop_order()
        self.assertEqual(len(base), len(set(base)))
        for screen, groups in ex.SCREEN_GROUPS.items():
            order = ex.loop_order(screen)
            self.assertEqual(sorted(order), sorted(base), screen)
            self.assertEqual(order[:2], base[:2], screen)
            self.assertIn(order[2].split(".Click.")[1].split(".")[0], groups, screen)

    def test_the_pipeline_uses_this_order(self):
        nodes = json.loads((ROOT / "assets/resource/base/pipeline/stage283.json").read_text(encoding="utf-8"))
        listed = nodes["SC.Stage283.Nav.Loop"]["next"]
        self.assertEqual([n for n in listed if n in set(ex.loop_order())], ex.loop_order())

    def test_the_tick_goes_to_the_checkbox_inside_its_area(self):
        slot = ex.BY_ACTION[ex.DYNAMIC][0]
        x, y, _, _ = slot.rect
        self.assertIs(ex.choose_slot(ex.DYNAMIC, (x + 20, y + 30, 20, 20)), slot)
        self.assertIsNone(ex.choose_slot(ex.DYNAMIC, (x - 5, y + 30, 20, 20)))


@unittest.skipUnless(CAPTURES.is_dir() and (MODEL / "rec.onnx").is_file(), "private 283 captures not available")
class RecordedPopupTests(unittest.TestCase):
    """Frames 117 list → 120 popup top → 123 結華 visible → 134 ticked, 161→8 → 136 filtered list."""

    @classmethod
    def setUpClass(cls):
        import sys

        sys.path.insert(1, str(ROOT / "tools"))
        from replay_ocr import MaaOcrRecognizer
        from tools import stage283_watch_worker as worker

        cls.read = worker.CachedReader(worker.maa_line_reader(MODEL))
        cls.recognizer = MaaOcrRecognizer(MODEL)
        cls.frames = {}

    def items(self, frame, box):
        import numpy as np
        from maa.pipeline import JOCR, JRecognitionType

        x0, y0, x1, y1 = box
        param = JOCR(expected=["^.*$"], roi=(x0, y0, x1 - x0, y1 - y0), threshold=0.5)
        detail = self.recognizer.tasker.post_recognition(JRecognitionType.OCR, param,
                                                         np.ascontiguousarray(frame[:, :, ::-1])).wait().get()
        return [{"text": r.text, "box": tuple(r.box)} for r in detail.nodes[0].recognition.all_results]

    def observe(self, number):
        import numpy as np
        from PIL import Image

        from agent.core import stage283_auto_read as ar
        from agent.core import stage283_screen as sc
        from agent.core import training_filter as tf
        from agent.core.stage283_picker import read_picker

        if number not in self.frames:
            frame = np.asarray(Image.open(CAPTURES / f"frame-{number:06d}.png").convert("RGB"))
            targets = ar.read_targets(frame, self.read, {"screen": sc.detect(frame, self.read).screen})
            obs = {"page": targets["page"], "popup_title": targets.get("title")}
            if obs["page"] == "popup":
                half = tf.CHECK_SIZE // 2
                obs["filter_count"] = targets.get("filter_count")
                obs["filter_items"] = [
                    {**i, "pink": tf.pink_ratio(frame, (max(0, i["box"][0] - tf.CHECK_OFFSET_X - half),
                                                        max(0, i["box"][1] + i["box"][3] // 2 - half),
                                                        tf.CHECK_SIZE, tf.CHECK_SIZE))}
                    for i in self.items(frame, ar.BOX_FILTER_CONTENT) if tf.given_name(i["text"])]
            else:
                on = bool(targets.get("picker_filter_on"))
                obs.update(read_picker(frame, on), picker_kind=targets["picker_kind"], picker_filter_on=on,
                           filter_ready=True, settled=True)
            self.frames[number] = obs
        return json.loads(json.dumps(self.frames[number]))

    def run_frames(self, card, numbers):
        state = te.new_edit_state()
        state.update(phase="opening", active_step={"kind": "pick", "slot": "S2", "to": card, "from": "x",
                                                   "picker_kind": "support"})
        with patch("agent.core.stage283_team._default_library", return_value=LIBRARY):
            return [te.plan_team_step(self.observe(n), {}, state) for n in numbers]

    @needs_frames("captures-20261221-111312Z/frame-000117.png")
    def test_filter_to_the_card(self):
        steps = self.run_frames("2040070080", [117, 120, 123, 134, 136])
        self.assertEqual([s["action"] for s in steps[:4]], ["filter_open", "filter_scroll", "filter_tick", "filter_apply"])
        self.assertEqual(steps[2]["idol"], "結華")
        self.assertEqual(ex.choose_slot(ex.DYNAMIC, steps[2]["box"]).name, "Team.FilterTick")
        self.assertEqual((steps[4]["row"], steps[4]["col"]), (1, 7))

    @needs_frames("captures-20261221-111312Z/frame-000117.png")
    def test_missing_card_reports_what_the_filtered_list_held(self):
        last = self.run_frames("2040070099", [117, 120, 123, 134, 136])[-1]
        self.assertEqual(last["scope"], ["007"])
        self.assertIn("2040070080", last["seen"])

    @unittest.skipUnless(ONE_ROW.is_file(), "live frame of 2026-12-24 not available")
    def test_a_filtered_list_of_four_cards_is_read(self):
        import numpy as np
        from PIL import Image

        from agent.core.stage283_picker import read_picker

        got = read_picker(np.asarray(Image.open(ONE_ROW).convert("RGB")), True)
        self.assertEqual([t["card_id"] for t in got["picker_tiles"] if not t.get("blank")],
                         ["2040180010", "2040180020", "2040180040", "2040180070"])
        self.assertEqual(got["picker_scrollbar"], "none")


if __name__ == "__main__":
    unittest.main()
