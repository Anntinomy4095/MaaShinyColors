"""Offline only: reward button, overwrite confirmation and post-reroll grid, 2026-12-23."""
import unittest
from pathlib import Path

from agent.core import wing_screen as wsc
from tests.maa_probe import maa_ready, ocr_items, rgb

CAPTURE = Path("dev_assets/private/captures-20261223-063826Z")
BEFORE, MODAL, AFTER = (CAPTURE / f"frame-{i:06}.png" for i in (156, 161, 166))


class RerollParsingTests(unittest.TestCase):
    def test_full_labels_only(self):
        def read(label, cost):
            return wsc.parse_reward_reroll([(label, (921, 629, 143, 38)), (cost, (920, 669, 145, 23))])

        self.assertEqual(read("再抽選 1/1", "消費スタミナ：90"), {"left": 1, "total": 1, "stamina": 90})
        for count in ("1/10", "1/2", "10/1", "1/1/1", "1/1再抽選0/1"):
            self.assertIsNone(read("再抽選" + count, "消費スタミナ：90"), count)
        for cost in ("900", "300", "60", "90.0", "90消費スタミナ：30"):
            self.assertIsNone(read("再抽選1/1", "消費スタミナ：" + cost), cost)

    def test_modal_uses_unique_balances_only(self):
        def row(text):
            return [(text, (545, 329, 50, 29))]

        parse = wsc.parse_reward_reroll_dialog
        self.assertEqual(parse(row("30"), row("0")), {"stamina_before": 30, "stamina_after": 0, "stamina": 30})
        for before, after in [(row("210"), []), (row("210"), row("120") * 2),
                              (row("210"), row("150")), (row("120"), row("210")), (row("210"), row("12O"))]:
            self.assertIsNone(parse(before, after))

    def test_background_button_is_not_a_modal_balance(self):
        frame = wsc.Frame([("再抽選1/1", (921, 629, 143, 38)), ("消費スタミナ：90", (920, 669, 145, 23))])
        evaluator = wsc.Evaluator(wsc.load_nodes())
        self.assertFalse(evaluator.hit("SC.Wing.Screen.RewardRerollConfirm", frame))
        self.assertIsNone(wsc.read_screen("RewardRerollConfirm", evaluator, frame)["reroll_dialog"])

    def test_three_book_pitch_and_selected_check(self):
        import numpy as np
        for index, x in enumerate((738, 876, 1014)):
            self.assertEqual(wsc.reward_tile_box(index), (x, 197, 106, 106))
            image = np.zeros((720, 1280, 3), dtype=np.uint8)
            image[195:219, x + 87:x + 109] = [255, 80, 170]
            self.assertEqual(wsc.reward_selected(image, 3), index)


class ReplayBackend(wsc.BoxBackend):
    def ocr(self, node, frame):
        return [(o["text"], o["box"]) for o in ocr_items(frame.key, node["roi"])
                if o["score"] >= node.get("threshold", 0.3) and o["text"]]


@unittest.skipUnless(maa_ready(BEFORE, MODAL, AFTER), "需要 2026-12-23 三倍 W.I.N.G. 再抽选录帧")
class RerollReplayTests(unittest.TestCase):
    def test_confirm_and_return(self):
        classifier = wsc.ScreenClassifier()
        reader = wsc.Evaluator(classifier.nodes, ReplayBackend())
        for path, expected, current, remaining in [(BEFORE, "Reward", 210, 1), (MODAL, "RewardRerollConfirm", None, None),
                                                    (AFTER, "Reward", 120, 0)]:
            with self.subTest(path=path):
                frame = wsc.Frame(key=path, _image=rgb(path))
                frame.texts = reader.texts("SC.Wing.Read.End.Full", frame)
                classified = classifier.classify(frame, all_hits=True)
                self.assertEqual(classified.screen, expected)
                self.assertEqual(reader.hit("SC.Wing.Screen.RewardRerollConfirm", frame), path == MODAL)
                if path == MODAL:
                    self.assertNotIn("RewardDetail", classified.hits)
                    self.assertIsNone(wsc.read_screen("RewardDetail", reader, frame)["reroll"])
                    self.assertEqual(wsc.read_screen(expected, reader, frame)["reroll_dialog"],
                                     {"stamina_before": 210, "stamina_after": 120, "stamina": 90})
                else:
                    reading = wsc.read_screen(expected, reader, frame)
                    self.assertEqual(reading["reroll"], {"left": remaining, "total": 1, "stamina": 90})
                    self.assertEqual((reading["reward_items"], reading["reward_selected"], reading["stamina_now"]),
                                     (3, None, current))
