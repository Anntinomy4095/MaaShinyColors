"""2026-12-25 daily-task speed gates: error text is read only while a dialog dims the page."""
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PIPELINE = ROOT / "assets/resource/base/pipeline"
FRAMES = ROOT / "dev_assets/private/business-native-20261003-frames"


def nodes(name):
    return json.loads((PIPELINE / name).read_text(encoding="utf-8"))


class DimGateContractTests(unittest.TestCase):
    def test_dimmed_is_the_strict_complement_of_the_bright_back_key(self):
        anchors = nodes("common/anchors.json")
        bright, dimmed = anchors["SC.Common.Color.BackUndimmed"], anchors["SC.Common.Color.BackDimmed"]
        area = bright["roi"][2] * bright["roi"][3]
        self.assertEqual(dimmed["roi"], bright["roi"])
        self.assertEqual(dimmed["upper"], [v - 1 for v in bright["lower"]])
        self.assertEqual(dimmed["count"], area - bright["count"] + 1)   # both can never hit on one frame

    def test_mission_error_ocr_is_gated_and_keeps_its_words(self):
        claim = nodes("mission_claim.json")
        self.assertEqual(claim["SC.Missions.ErrorOCR"]["all_of"],
                         ["SC.Common.Color.BackDimmed", "SC.Missions.ErrorText"])
        self.assertIn("^1012$", claim["SC.Missions.ErrorText"]["expected"])

    def test_birthday_reads_the_small_areas_first(self):
        popup = nodes("common/birthday_popup.json")
        self.assertEqual(popup["SC.Popup.Birthday.Guard"]["all_of"], popup["SC.Popup.Birthday.Close"]["all_of"])
        self.assertEqual(popup["SC.Popup.Birthday.Guard"]["all_of"][-1], "SC.Popup.Birthday.Title")

    def test_host_log_drops_the_step_dispatcher_passes_only(self):
        source = (ROOT / "browser_host/Ui/UiEngineSupervisor.cs").read_text(encoding="utf-8")
        self.assertIn('state == "succeeded" && (node.EndsWith(".Main"', source)


class BusinessErrorGateTests(unittest.TestCase):
    def setUp(self):
        try:
            from agent.core import business_custom
        except ImportError as exc:
            self.skipTest(f"maa unavailable: {exc}")
        self.custom = business_custom
        self.read = mock.Mock(return_value=[SimpleNamespace(text="エラーコード: 1012")])

    def error_text(self, undimmed):
        context = SimpleNamespace(run_recognition=lambda node, image: SimpleNamespace(hit=undimmed))
        with mock.patch.object(self.custom.ocr_memo, "results", self.read):
            return self.custom.BusinessRuntime.error_text(None, context, object())

    def test_a_bright_page_is_not_read(self):
        self.assertIsNone(self.error_text(True))
        self.read.assert_not_called()

    def test_a_dimmed_page_is_read(self):
        self.assertIn("1012", self.error_text(False))
        self.read.assert_called_once()


class ErrorFrameTests(unittest.TestCase):
    def test_the_recorded_1012_dialog_dims_the_back_key(self):
        path = FRAMES / "error-1012-20261001.png"
        if not path.is_file():
            path = Path(__file__).resolve().parents[4] / "business-native-20261003-frames" / path.name
        if not path.is_file():
            self.skipTest("private error frame not available")
        from PIL import Image
        import numpy as np

        anchors = nodes("common/anchors.json")
        x, y, w, h = anchors["SC.Common.Color.BackDimmed"]["roi"]
        region = np.array(Image.open(path).convert("RGB"))[y:y + h, x:x + w]
        dimmed = int((region <= 234).all(axis=2).sum())
        self.assertGreaterEqual(dimmed, anchors["SC.Common.Color.BackDimmed"]["count"])


if __name__ == "__main__":
    unittest.main()
