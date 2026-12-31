"""H2a: say "Halo" screen recognition.

The in-run pages stop by name without RunOptions.halo_route (H2b) and are dispatched before the W.I.N.G. pages
that share their スケジュール選択 / 決定 / トラブル率 / オーディション labels. The replay classifies every H1 sample frame
(tools/halo_samples.py manifest + whole-frame OCR boxes) with the generated Pipeline; private frames, skipped when
absent."""
import json
import unittest

from agent.core import wing_nav as nav
from agent.core import wing_screen as wsc
from tools import halo_samples as hs
from tests.private_frames import needs_manifest_frames
from pathlib import Path
from agent.core import halo_screen as hsc
from tests.private_frames import needs_frames

HALO_PAGES = ("HaloRecruitConfirm", "HaloTeamFull", "HaloGrowthConfirm", "HaloLiveConfirm", "HaloLiveSelect",
              "HaloGoals", "HaloAudition", "HaloPractice", "HaloLesson", "HaloRecruit", "HaloGrowth", "HaloReport",
              "HaloSeasonEnd", "HaloTeamInfo", "HaloInheritance")
# Pages with no guard yet: the frame stays unknown (sampled, then a safe stop); never a click. Since H2c
# the book page, 継承一覧 and スキル一括変更 have their own screens.
GAPS: dict = {}


class HaloRuleTests(unittest.TestCase):
    def test_pages_stop_by_name_without_a_route(self):
        runtime = nav.WingNavRuntime()
        for screen in HALO_PAGES:
            self.assertEqual(nav.RULES[screen].kind, "decide", screen)
            self.assertEqual(runtime.decide(screen, {}).reason, "halo_not_automated", screen)
        self.assertEqual(runtime.decide("FesBirthSkillDialog", {}).reason, "fes_birth_skill_dialog")

    def test_dispatched_before_the_wing_pages_they_resemble(self):
        order = [screen for _, screen in wsc.dispatch_order(wsc.load_nodes())]
        first_wing = min(order.index(s) for s in ("Schedule", "AuditionTab", "ScheduleBusy", "SeasonEndCommu"))
        for screen in HALO_PAGES:
            self.assertLess(order.index(screen), first_wing, screen)
        for popup in ("HaloRecruitConfirm", "HaloTeamFull", "HaloGrowthConfirm", "HaloLiveConfirm", "HaloGoals"):
            self.assertLess(order.index(popup), order.index("HaloLesson"), popup)
        self.assertLess(order.index("FesBirthSkillDialog"), order.index("FesBirth"))

    def test_halo_pages_tap_only_halo_targets(self):
        # H2b: the Halo pages' own taps are the wing-halo family; the season-end OK and 誕生 reuse the W.I.N.G. rects.
        shared = {"commu_ok", "giveup_open", "fes_birth_ok"}
        for screen in HALO_PAGES + ("HaloHub", "FesBirthSkillDialog"):
            for intent in nav.screen_intents(screen):
                self.assertTrue(intent.startswith("halo_") or intent in shared, (screen, intent))


@unittest.skipUnless(hs.DEFAULT_OUT.is_file() and hs.DEFAULT_OCR.is_file(), "private Halo samples (H1) not present")
@needs_manifest_frames(hs.DEFAULT_OUT)
class HaloReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads(hs.DEFAULT_OUT.read_text(encoding="utf-8"))
        cls.table, cls.misses = hs.classify(cls.manifest, "boxes")

    def test_every_sample_frame_reads_as_its_screen(self):
        self.assertGreaterEqual(sum(len(f) for f in self.manifest.values()), 400)
        self.assertEqual([m for m in self.misses if m[0] not in GAPS], [])

    def test_gaps_never_read_as_a_clickable_page(self):
        for label, allowed in GAPS.items():
            for screen in self.table.get(label, ()):
                self.assertIn(screen, allowed, (label, dict(self.table[label])))


LIVE_INHERITANCE = hs.PRIVATE / "live-20261106/halo-inheritance-success.png"


@unittest.skipUnless(LIVE_INHERITANCE.is_file(), "private H2d frame not present")
class NativeAnchorTests(unittest.TestCase):
    """H2d live 2026-11-06: Maa's ROI OCR merged the 継承 stats row into one string, so the native Stats anchor (the
    click node's guard) missed while the whole-frame classification hit. The native anchors must hit that frame."""
    def test_inheritance_anchors_hit_with_roi_ocr(self):
        from tools.wing_demo_replay import load_rgb
        from tools.wing_sample_ocr import WingRecognizer
        nodes = json.loads((hs.ROOT / "assets/resource/base/pipeline/wing.json").read_text(encoding="utf-8"))
        image = load_rgb(LIVE_INHERITANCE)[:, :, ::-1].copy()
        rec = WingRecognizer()
        for name in nodes["SC.Wing.Screen.HaloInheritance"]["all_of"]:
            node = nodes[name]
            hit = rec.run(image, {k: node[k] for k in ("recognition", "roi", "expected", "threshold")})["hit"]
            self.assertTrue(hit, name)
        self.assertEqual(rec.input_attempts, [] if isinstance(rec.input_attempts, list) else 0)


LIVE_AUDITIONS = {"halo-audition-s2-live-card.png": 14093, "halo-audition-s3-locked.png": 114204}


@unittest.skipUnless(all((hs.PRIVATE / "live-20261106" / n).is_file() for n in LIVE_AUDITIONS),
                     "private H2d frames not present")
class FanTotalTests(unittest.TestCase):
    """H2d live 2026-11-06: the schedule page's fan total, read by Maa's ROI OCR (the people icon reads 「18」 and
    stays outside the ROI)."""
    def test_fan_total_with_roi_ocr(self):
        from agent.core import halo_screen
        from tools.wing_demo_replay import load_rgb
        from tools.wing_sample_ocr import WingRecognizer
        nodes = json.loads((hs.ROOT / "assets/resource/base/pipeline/wing.json").read_text(encoding="utf-8"))
        node = nodes["SC.Wing.Read.Halo.Fans"]
        rec = WingRecognizer()
        for name, fans in LIVE_AUDITIONS.items():
            image = load_rgb(hs.PRIVATE / "live-20261106" / name)[:, :, ::-1].copy()
            out = rec.run(image, {k: node[k] for k in ("recognition", "roi", "expected", "threshold") if k in node})
            texts = [(t["text"], t["box"]) for t in out["texts"]]
            self.assertEqual(halo_screen.parse_total_fans(texts), fans, name)


DISBAND = hs.PRIVATE / "wing_samples" / "2026-11-15"
DISBAND_FRAMES = {"20261115T035028394885Z-wait.png": ("HaloTeamEdit", [True] * 4),
                  "20261115T035117835820Z-wait.png": ("HaloLeaveConfirm", "小宮果穂"),
                  "20261115T035125494497Z-wait.png": ("HaloTeamEdit", [False, False, True, True]),
                  "20261115T035159404825Z-look.png": ("HaloTeamEdit", [False] * 4)}


@unittest.skipUnless(all((DISBAND / n).is_file() for n in DISBAND_FRAMES), "private 2026-11-15 frames not present")
class DisbandFrameTests(unittest.TestCase):
    """Live 2026-11-15 (S2 week 1): チーム編集 and チーム離脱確認 with Maa's ROI OCR; the dialog wins over the page."""
    def test_pages_and_buttons(self):
        from agent.core import halo_screen
        from tools.wing_demo_replay import load_rgb
        from tools.wing_sample_ocr import WingRecognizer
        nodes = json.loads((hs.ROOT / "assets/resource/base/pipeline/wing.json").read_text(encoding="utf-8"))
        rec = WingRecognizer()

        def run(image, name):
            node = nodes[name]
            return rec.run(image, {k: node[k] for k in ("recognition", "roi", "expected", "threshold") if k in node})

        for name, (screen, want) in DISBAND_FRAMES.items():
            image = load_rgb(DISBAND / name)[:, :, ::-1].copy()
            hit = next(s for s in ("HaloLeaveConfirm", "HaloTeamEdit")
                       if all(run(image, a)["hit"] for a in nodes[f"SC.Wing.Screen.{s}"]["all_of"]))
            self.assertEqual(hit, screen, name)
            if screen == "HaloTeamEdit":
                texts = [(t["text"], t["box"]) for t in run(image, "SC.Wing.Read.Halo.LeaveButtons")["texts"]]
                self.assertEqual(halo_screen.parse_leave_buttons(texts), want, name)
            else:
                texts = run(image, "SC.Wing.Read.Halo.LeaveQuestion")["texts"]
                self.assertIn(want, "".join(t["text"] for t in texts))


class GrowthBottomTests(unittest.TestCase):
    """Live 2026-11-15 S3: Vo filled to its cap, the bottom bar's top 「1,474」 read as 「,474」 (Maa ROI OCR) or as
    「1,474」 plus a 「474」 box; both used to leave the colour unread and the run stopped (halo_growth_status_unread)."""
    FRAME = hs.ROOT / "dev_assets/private/ocr-eval/20261115/20261115T220918-HaloGrowth-637369dc.png"

    def test_tail_box_and_lost_leading_digit(self):
        from agent.core import halo_growth as hg
        base = [("960", [366, 634, 49, 24]), ("960", [365, 665, 49, 25])]
        cap = [("1,474", [199, 664, 64, 26])]
        self.assertEqual(hg.parse_bottom(base + cap + [(",474", [211, 634, 53, 23])])["vo"], [1474, 1474])
        self.assertEqual(hg.parse_bottom(base + cap + [("1,474", [205, 634, 60, 23]), ("474", [230, 634, 35, 23])])["vo"],
                         [1474, 1474])
        self.assertEqual(hg.parse_bottom(base + cap + [(",464", [211, 634, 53, 23])])["vo"], [1464, 1474])
        # 「,980」 under a 1,020 cap cannot be 1,980 (over the cap) nor 980 (no comma below 1,000): unread
        self.assertIsNone(hg.parse_bottom([("1,020", [205, 664, 60, 26]), (",980", [211, 634, 53, 23])])["vo"])
        self.assertEqual(hg.parse_bottom(base)["da"], [960, 960])

    @unittest.skipUnless(FRAME.is_file(), "需要 2026-11-15 成長页截图")
    def test_live_frame(self):
        from agent.core import halo_growth as hg
        from tools.wing_demo_replay import load_rgb
        from tools.wing_sample_ocr import WingRecognizer
        nodes = json.loads((hs.ROOT / "assets/resource/base/pipeline/wing.json").read_text(encoding="utf-8"))
        node = nodes["SC.Wing.Read.Halo.GrowthBottom"]
        image = load_rgb(self.FRAME)[:, :, ::-1].copy()
        texts = WingRecognizer().run(image, {k: node[k] for k in ("recognition", "roi", "expected", "threshold") if k in node})["texts"]
        self.assertEqual(hg.parse_bottom([(t["text"], t["box"]) for t in texts]),
                         {"vo": [1474, 1474], "da": [960, 960], "vi": [1135, 1135], "me": [130, 500]})


# H2b readers for say "Halo" (agent/core/halo_screen.py): parsers over OCR boxes measured on the H1 frames
ROOT = Path(__file__).resolve().parent.parent
FRAMES = ROOT / "dev_assets/private/wing_samples/2026-11-01"


class ParserTests(unittest.TestCase):
    def test_advice_bar_by_slot(self):
        boxes = [("中", (629, 40, 21, 14)), ("x1", (635, 51, 24, 19)), ("x2", (670, 55, 23, 14)),
                 ("x2", (702, 53, 23, 17)), ("x1", (738, 53, 26, 19)), ("3", (771, 40, 20, 13)),
                 ("x3", (773, 50, 26, 22)), ("x1", (807, 53, 25, 17)), ("x0", (843, 54, 23, 16)),
                 ("x2", (881, 54, 21, 16)), ("x0C", (913, 43, 31, 34))]
        self.assertEqual(hsc.parse_advice(boxes), {"vo": 1, "da": 2, "vi": 2, "me": 1, "hirameki": 3, "rest": 1,
                                                   "work": 0, "limit": 2, "best": 0})
        self.assertIsNone(hsc.parse_advice(boxes[:-1]))                       # a slot unread
        self.assertIsNone(hsc.parse_advice(boxes + [("x4", (915, 51, 25, 23))]))   # a slot twice

    def test_affection(self):
        self.assertEqual(hsc.parse_affection([("Lv.1 MEXTあと22", (1120, 42, 144, 28))]), {"level": 1, "next": 22})
        self.assertEqual(hsc.parse_affection([("Lv.5", (1121, 46, 41, 21)), ("NEXTあと40", (1161, 43, 100, 27))]),
                         {"level": 5, "next": 40})
        values = [hsc.affection_value({"level": lv, "next": n})
                  for lv, n in ((0, 1), (1, 1), (2, 1), (3, 6), (4, 20), (5, 40))]
        self.assertEqual(values, [0, 24, 49, 69, 80, 110])                   # H1: 110 on 社長からの評価
        self.assertIsNone(hsc.affection_value({"level": 6, "next": 3}))
        self.assertIsNone(hsc.affection_value({"level": 2, "next": 40}))     # below Lv2's floor: misread

    def test_hub_button_and_cards(self):
        self.assertEqual(hsc.parse_hub_button([("プロデュース", (26, 608, 266, 80))]), "produce")
        self.assertEqual(hsc.parse_hub_button([("ファイナルライブ", (5, 623, 317, 78)), ("PRO", (82, 624, 26, 12))]),
                         "final_live")
        self.assertEqual(hsc.parse_percent([("成功率", (776, 299, 82, 23)), ("100%", (761, 318, 113, 48))]), 100)
        self.assertIsNone(hsc.parse_percent([("58%", (778, 301, 92, 45)), ("72%", (800, 320, 40, 20))]))
        self.assertEqual(hsc.parse_fans([("+65000", (1096, 506, 109, 34))]), 65000)
        self.assertEqual(hsc.parse_card_note([("必要なアドバイスが不足しています", (669, 452, 200, 19))]), "short")
        self.assertEqual(hsc.parse_card_note([("ベストアドバイスで代用可能", (680, 447, 148, 17))]), "best")
        self.assertIsNone(hsc.parse_card_note([]))

    def test_live_rates_and_completion(self):
        boxes = [("成功率", (997, 153, 85, 24)), ("98%", (1005, 174, 87, 44)), ("97%", (1005, 349, 87, 44)),
                 ("62%", (1005, 525, 88, 44))]
        self.assertEqual(hsc.parse_live_rates(boxes), [98, 97, 62])
        self.assertEqual(hsc.parse_live_rates(boxes[:2]), [98, None, None])
        self.assertEqual(hsc.parse_completion([("チーム完成度：", (445, 92, 160, 30)), ("0%", (650, 90, 60, 40))]), 0)


@unittest.skipUnless(FRAMES.is_dir(), "private H1 frames not present")
class RoomAdviceTests(unittest.TestCase):
    # Checked by eye on the lesson band crops; ringed promise portraits included.
    TRUTH = {
        "20261101T102308061767Z-r13c17": [[], ["vo"], ["rest", "da", "rest", "work", "work"], [], ["work", "vi", "da"],
                                          ["vo", "vi"]],
        "20261101T100138372159Z-r13c17": [["work"], ["me"], ["rest", "me", "hirameki"], ["limit", "limit"],
                                          ["hirameki"], ["vi", "best"]],
        "20261101T105843112798Z-r13c29": [["vi"], ["vi", "work", "rest"], ["vo", "vi"], ["hirameki"], ["vo"],
                                          ["rest", "me", "best", "limit"]],
        "20261101T101256589173Z-r13c21": [["rest"], ["work", "hirameki"], ["vi", "work"], ["vi", "me", "best", "vi"],
                                          ["limit"], ["limit", "da", "hirameki"]],
        "20261101T103022274375Z-r13c21": [["da", "da"], ["limit", "limit", "hirameki", "vi"], ["me"],
                                          ["limit", "hirameki", "vi"], ["vi"], ["hirameki"]],
    }

    @needs_frames("wing_samples/2026-11-01/20261101T102308061767Z-r13c17-before.png")
    def test_rooms(self):
        from tools.wing_demo_replay import load_rgb
        for stem, want in self.TRUTH.items():
            self.assertEqual(hsc.read_room_advice(load_rgb(FRAMES / f"{stem}-before.png")), want, stem)

    def test_no_image(self):
        self.assertIsNone(hsc.read_room_advice(None))


PICKER_LIVE = hs.PRIVATE / "live-20261128-picker"


@unittest.skipUnless((PICKER_LIVE / "picker-filter-popup.png").is_file(), "private 2026-11-28 picker frames not present")
class BookFilterNativeTests(unittest.TestCase):
    """带书「第一屏外」 (2026-11-28 live): the picker's 絞り込み popup is its own screen; the picker header reads the
    filter button text and 選択数."""
    @classmethod
    def setUpClass(cls):
        from tools.wing_demo_replay import load_rgb
        from tools.wing_sample_ocr import WingRecognizer
        cls.nodes = json.loads((hs.ROOT / "assets/resource/base/pipeline/wing.json").read_text(encoding="utf-8"))
        cls.rec = WingRecognizer()
        cls.images = {name: load_rgb(PICKER_LIVE / f"{name}.png")[:, :, ::-1].copy()
                      for name in ("picker-filter-popup", "picker-first-screen")}

    def run_node(self, image, name):
        node = self.nodes[name]
        return self.rec.run(self.images[image], {k: node[k] for k in ("recognition", "roi", "expected", "threshold")
                                                 if k in node})

    def screen_hits(self, image, screen):
        return all(self.run_node(image, n)["hit"] for n in self.nodes["SC.Wing.Screen." + screen]["all_of"])

    def test_popup_and_picker_are_told_apart(self):
        self.assertTrue(self.screen_hits("picker-filter-popup", "BookFilter"))
        self.assertFalse(self.screen_hits("picker-filter-popup", "BookPicker"))
        self.assertTrue(self.screen_hits("picker-first-screen", "BookPicker"))
        self.assertFalse(self.screen_hits("picker-first-screen", "BookFilter"))

    def test_readers(self):
        from agent.core import halo_screen
        from agent.core import training_filter as tf
        texts = lambda image, name: [(t["text"], t["box"]) for t in self.run_node(image, name)["texts"]]  # noqa: E731
        filt = "".join(t for t, _ in texts("picker-first-screen", "SC.Wing.Read.Halo.PickerFilter"))
        self.assertIs(tf.filter_active(filt), False)
        self.assertEqual(halo_screen.parse_chosen(texts("picker-first-screen", "SC.Wing.Read.Halo.PickerChosen")), [0, 1])
        view = halo_screen.parse_book_filter(texts("picker-filter-popup", "SC.Wing.Read.Halo.FilterCount"),
                                             texts("picker-filter-popup", "SC.Wing.Read.Halo.FilterContent"))
        self.assertEqual(view["count"], 509)
