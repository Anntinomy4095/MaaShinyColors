"""Real OCR of Live frames whose card labels or turn number the text detector skips."""
from __future__ import annotations

import unittest

from agent.core import wing_custom as wcu
from agent.core import wing_screen as wsc
from tests.maa_probe import MODEL, rgb
from tests.private_frames import needs_frames

FOLDER = "issue-frames-20261230/live-raised-vi-slot"
# frame: hand, raised slot, turn. The detector reads neither the raised 「Vi.」 nor the turn digit of any of them.
FRAMES = {"1a": (("Vi", "Da", "Da"), 1, 1), "1b": (("Vi", "Da", "Da"), 1, 1),
          "2": (("Vi", "Vi", "Vi"), 2, 1), "3": (("Vo", "Da", "Vi"), 3, 4)}
DEALT = "live-20261015n/samples/live-green-card-turn1.png"           # three lowered cards
HOME = "fes-match-reader-20261007/after_startup.png"          # the third slot's place is as blue as a 「Da.」 icon


@needs_frames(*(f"{FOLDER}{name}.png" for name in FRAMES), DEALT, HOME)
@unittest.skipUnless(MODEL.is_dir(), "缺少 OCR 模型")
class LiveLabelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tools.replay_ocr import MaaOcrRecognizer
        from tools.wing_reader_bench import OfflineContext
        cls.context = OfflineContext(MaaOcrRecognizer(MODEL))
        cls.nodes = wsc.load_nodes()

    def frame(self, name, change=None):
        image = rgb(f"dev_assets/private/{name}")
        if change is not None:
            image = change(image.copy())
        frame = wsc.Frame([], image_loader=lambda: image)
        frame.image_bgr = image[:, :, ::-1].copy()
        backend = wcu.RoiOcrBackend(wcu.MaaContextBackend(self.context), {}, (name, change))
        return frame, image, wsc.Evaluator(self.nodes, backend)

    def test_the_hand_and_the_turn_are_read_without_the_detector(self):
        for name, (hand, raised, turn) in FRAMES.items():
            frame, image, evaluator = self.frame(f"{FOLDER}{name}.png")
            texts = evaluator.texts("SC.Wing.Read.Live.Full", frame)
            line = lambda roi: evaluator.backend.ocr({"roi": list(roi), "threshold": 0.5, "only_rec": True}, frame)
            with self.subTest(name):
                self.assertIsNone(wsc.live_hand(texts)[raised - 1]["attribute"])
                cards = wsc.live_hand([(t, b) for t, b in texts if b[1] > 580], image, line)   # no tooltip either
                self.assertEqual(tuple(c["attribute"] for c in cards), hand)
                self.assertEqual([c["slot"] for c in cards if c["raised"]], [raised])
                out = wsc.read_screen("Live", evaluator, frame)
                self.assertEqual((out["live_phase"], out["selected_card"], out["turn"]), ("select_judge", raised, turn))

    @staticmethod
    def new_icons(image):
        """Every skill icon replaced by one the reader has never seen."""
        for x, _ in wsc.LIVE_HAND_SLOTS:
            top = 588 if wsc.live_card_frame(image, x) else 622
            image[top:top + 78, x + 125:x + 205] = (130, 60, 170)
        return image

    def test_cards_with_unknown_icons_can_be_chosen_and_played(self):
        for name, phase, slot in ((DEALT, "select_card", None), (f"{FOLDER}3.png", "select_judge", 3)):
            with self.subTest(name):
                frame, _, evaluator = self.frame(name, self.new_icons)
                out = wsc.read_screen("Live", evaluator, frame)
                self.assertEqual([o["attribute"] for o in out["live_state"]["options"]], ["Unread"] * 3)
                self.assertEqual((out["live_phase"], out["selected_card"]), (phase, slot))
                if slot:
                    self.assertEqual((out["tooltip"]["multiplier"], out["tooltip"]["attribute"]), (1.0, "Vi"))

    def test_dimmed_cards_are_not_dealt(self):
        frame, image, _ = self.frame(DEALT, lambda image: (image * 0.6).astype(image.dtype))
        self.assertEqual([wsc.live_card_frame(image, x) for x, _ in wsc.LIVE_HAND_SLOTS], [None] * 3)

    def test_colours_of_another_page_are_not_cards(self):
        frame, image, evaluator = self.frame(HOME)
        self.assertEqual(wsc._attribute_card_pixels(image, wsc.LIVE_HAND_SLOTS[2][0]), ("Da", False))
        out = wsc.read_live(evaluator.texts("SC.Wing.Read.Live.Full", frame), image, lambda roi: evaluator.backend.ocr(
            {"roi": list(roi), "threshold": 0.5, "only_rec": True}, frame))
        self.assertEqual((out["live_phase"], out["turn"]), (None, None))
        self.assertNotIn("card3", [o["id"] for o in out["live_state"]["options"]])


if __name__ == "__main__":
    unittest.main()
