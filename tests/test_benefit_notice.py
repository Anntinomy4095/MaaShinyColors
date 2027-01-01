"""The New Year 「ご利益発動」 notice (live 2027-01-01) covered the S card training page and ended the run."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
FRAMES = ROOT / "dev_assets" / "private" / "benefit-notice"


@unittest.skipUnless((FRAMES / "notice.png").is_file(), "needs the 2027-01-01 notice frames")
class BenefitNoticeTests(unittest.TestCase):
    def test_the_notice_is_known_and_the_page_under_it_reads_again(self):
        from tests.maa_probe import NodeProbe

        probe = NodeProbe()
        self.assertTrue(probe.hits(FRAMES / "notice.png", "SC.Popup.Benefit.Guard"))
        self.assertTrue(probe.hits(FRAMES / "notice.png", "SC.Popup.CloseKnown"))
        self.assertFalse(probe.hits(FRAMES / "after.png", "SC.Popup.CloseKnown"))
        # 「大成功発生中！あと3回」 hangs over the トレーニング button from now on
        self.assertTrue(probe.hits(FRAMES / "after.png", "SC.Nav.TrainingSelected.Guard"))


if __name__ == "__main__":
    unittest.main()
