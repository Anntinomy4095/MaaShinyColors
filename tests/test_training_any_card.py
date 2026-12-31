"""Training target = any confirmed S card, or the default. Offline: fake DB index / fake locate, no device.

* Config: the card id option (``^2\\d{9}$``), the legacy names, and the empty default (first trainable of the sort).
* Identity: ``spec_for`` / ``check_tile`` of an uncalibrated card (DB matcher + frame tier only), look-alike stop.
* Default mode: the first bright (not dimmed) tile in reading order; an unclassifiable tile stops; the detail page
  binds an unidentified tile's name and S badge before any spend.
* Runtime: generic card identity is enabled; a verified max-level page can continue the bounded search.
"""
import datetime as dt
import shutil
import unittest
from pathlib import Path
from unittest import mock

from agent.core import card_inventory as ci
from agent.core import pipeline_actions as pa
from agent.core import task_common as tc
from agent.core import training_select as ts
from agent.core import training_task as tt
from agent.core import training_pick as tp
from tools import ui_engine

ROOT = Path(__file__).resolve().parent.parent
PRIVATE = ROOT / "dev_assets" / "private"
TABLE = pa.default_table()
ASAHI = tt.CARD_IDS[tt.CARD_ID]
MANO = "2040010010"        # a made-up SSR of idol 001 (only the id shape matters)
MANO2 = "2040010020"       # another card of the same idol (idol = id[3:6])
FIRST_BOX = (267, 184, 108, 108)
ORDER = ts.ListOrder("default", "desc")


def blank():
    from PIL import Image
    return Image.new("RGB", ci.CANVAS)


class FakeIndex:
    def __init__(self):
        self.meta = {
            ASAHI: {"idol": "芹沢あさひ", "title": "くっつく、くっつかない", "rarity": "UR"},
            MANO: {"idol": "櫻木真乃", "title": "ほわっと", "rarity": "SSR"},
            MANO2: {"idol": "櫻木真乃", "title": "ひだまりの中で", "rarity": "SR"},
            "2040030010": {"idol": "櫻木真乃", "title": "名前なし", "rarity": ""},
        }


class ConfigTests(unittest.TestCase):
    def test_card_id_option_any_s_card(self):
        config = tt.TrainingConfig.from_params({"card_id": MANO})
        self.assertEqual((config.card_id, config.selected, config.default_mode), (MANO, True, False))
        self.assertEqual(config.card, "")      # the name is bound from the DB index by the list step

    def test_empty_is_the_default_mode_not_a_skip(self):
        for params in ({}, {"card_id": ""}, {"card": "", "card_id": ""}):
            config = tt.TrainingConfig.from_params(params)
            self.assertEqual((config.card_id, config.selected, config.default_mode), ("", False, True))

    def test_legacy_name_and_id_agree(self):
        by_name = tt.TrainingConfig.from_params({"card": tt.CARD_ID})
        by_id = tt.TrainingConfig.from_params({"card_id": ASAHI})
        self.assertEqual((by_name.card_id, by_id.card), (ASAHI, tt.CARD_ID))
        with self.assertRaises(Exception):
            tt.TrainingConfig.from_params({"card": tt.CARD_ID, "card_id": MANO})

    def test_malformed_ids_are_refused(self):
        for bad in ("1050170010", "20501700", "20501700101", "2050170O10", " 2050170010", 2050170010, None):
            with self.assertRaises(Exception, msg=repr(bad)):
                tt.TrainingConfig.from_params({"card_id": bad})
        with self.assertRaises(Exception):
            tt.TrainingConfig.from_params({"card": "【別】カード"})

    def test_symbols_may_be_dropped_or_misread_but_letters_must_match(self):
        fits = tc.symbols_misread
        for read, name in (("【Happyplace】市川雛菜", "【Happy♡place】市川雛菜"), ("【オフレコ】黛冬優子", "【オ♡フ♡レ♡コ】黛冬優子"),
                           ("【LovexDestiny】鈴木羽那", "【Love∞Destiny】鈴木羽那"), ("【SIDEK】月岡恋鐘", "【SIDE：K】月岡恋鐘")):
            self.assertTrue(fits(read, name), name)
        for read, name in (("【Hapyplace】市川雛菜", "【Happy♡place】市川雛菜"), ("【SIDEY】月岡恋鐘", "【SIDE：K】月岡恋鐘"),
                           ("【Happyplace】和泉愛依", "【Happy♡place】市川雛菜"), ("Happyplace市川雛菜", "【Happy♡place】市川雛菜"),
                           ("【】", "【♡】")):
            self.assertFalse(fits(read, name), name)

    def test_identity_uses_the_bound_name_and_never_an_empty_one(self):
        config = tt.TrainingConfig.from_params({"card_id": MANO})
        self.assertEqual(tt.identity_reasons(config, "【ほわっと】櫻木真乃"), ["card_name_unbound"])
        self.assertEqual(tt.identity_reasons(config, "【ほわっと】櫻木真乃", "【ほわっと】櫻木真乃"), [])
        self.assertEqual(tt.identity_reasons(config, "【ひだまりの中で】櫻木真乃", "【ほわっと】櫻木真乃"), ["identity_mismatch"])
        self.assertEqual(tt.identity_reasons(config, None, "【ほわっと】櫻木真乃"), ["card_name_unreadable"])
        # Live 2026-10-31: OCR reads the katakana middle dot as U+00B7.
        self.assertEqual(tt.identity_reasons(config, "【煌·煌·星·娘】幽谷霧子", "【煌・煌・星・娘】幽谷霧子"), [])
        self.assertEqual(tt.identity_reasons(config, "【煌·煌·星·娘】幽谷霧子", "【霧・霧・奇・譚】幽谷霧子"),
                         ["identity_mismatch"])


class SpecTests(unittest.TestCase):
    def test_calibrated_reference_loads_from_the_packaged_bundle(self):
        # 0.2.0: an installed package has no dev_assets/private/resource_native, so this card stopped with
        # identity_reference_missing on every machine but the development one.
        import tempfile
        from pathlib import Path
        from unittest import mock
        from PIL import Image
        from agent.core import resource_bundles
        spec = next(iter(ts.TARGETS.values()))
        with tempfile.TemporaryDirectory() as folder:
            packaged = Path(folder) / "recognition"
            target = packaged / "image" / spec.template
            target.parent.mkdir(parents=True)
            Image.new("RGB", (101, 87), (10, 20, 30)).save(target)
            with mock.patch.object(resource_bundles, "PRIVATE_NATIVE_BUNDLE", Path(folder) / "absent"), \
                    mock.patch.object(resource_bundles, "PACKAGED_RECOGNITION_BUNDLE", packaged):
                x0, y0, x1, y1 = spec.art
                self.assertEqual(ts.load_reference(spec).shape, (y1 - y0, x1 - x0, 3))
                target.unlink()
                with self.assertRaises(FileNotFoundError):
                    ts.load_reference(spec)

    def test_spec_for_calibrated_and_uncalibrated(self):
        index = FakeIndex()
        self.assertIs(ts.spec_for(ASAHI, index.meta[ASAHI]), ts.TARGETS[tt.CARD_ID])
        spec = ts.spec_for(MANO, index.meta[MANO])
        self.assertEqual((spec.calibrated, spec.tier, spec.idol, spec.name), (False, "rainbow", "001", "【ほわっと】櫻木真乃"))
        self.assertIsNone(ts.load_reference(spec))          # no native template needed
        for card_id, meta in ((MANO, None), (MANO, {"idol": "x", "title": "y", "rarity": "??"}),
                              ("2040030010", index.meta["2040030010"]), ("1040010010", index.meta[MANO]), (None, None)):
            self.assertIsNone(ts.spec_for(card_id, meta), card_id)

    def tile(self, card_id, status="accepted"):
        return {"slot": "r1c1", "box": list(FIRST_BOX), "status": status, "card_id": card_id if status == "accepted" else None}

    def check(self, spec, tile, idol, tier):
        with mock.patch.object(ci, "frame_tier", return_value=tier):
            return ts.check_tile(None, None, tile, spec, None, idol)

    def test_uncalibrated_target_needs_the_db_accept_and_the_frame(self):
        spec = ts.spec_for(MANO, FakeIndex().meta[MANO])
        self.assertEqual(self.check(spec, self.tile(MANO), "001", "rainbow").verdict, "target")
        self.assertEqual(self.check(spec, self.tile(MANO), "001", "gold").verdict, "other")    # frame of another rarity
        self.assertEqual(self.check(spec, self.tile(MANO2), "001", "rainbow").verdict, "other")  # a different card, accepted
        self.assertEqual(self.check(spec, self.tile(None, "rejected"), "001", "rainbow").verdict, "lookalike")
        self.assertEqual(self.check(spec, self.tile(None, "rejected"), "002", "rainbow").verdict, "other")

    def test_unplaced_tile_of_the_target_idol_stops_the_search(self):
        spec = ts.spec_for(MANO, FakeIndex().meta[MANO])
        result = {"offset": 184, "tiles": [self.tile(None, "rejected")], "accepted": [], "rejected": 1}
        with mock.patch.object(ci, "recognise", return_value=result), mock.patch.object(ci, "frame_tier", return_value="rainbow"),                 mock.patch.object(ts, "_coarse_idols", return_value=["001"]):
            view = ts.locate(blank(), spec, FakeIndex(), None)
        self.assertEqual((view.status, len(view.lookalikes)), ("ambiguous", 1))
        # 2026-11-21 live: the closest variant is clearly another card of the idol -> not the target, search goes on
        other = {**self.tile(None, "rejected"), "variant": MANO2, "variant_margin": 0.2}
        self.assertEqual(self.check(spec, other, "001", "rainbow").verdict, "other")
        close = {**self.tile(None, "rejected"), "variant": MANO2, "variant_margin": 0.01}
        self.assertEqual(self.check(spec, close, "001", "rainbow").verdict, "lookalike")
        same = {**self.tile(None, "rejected"), "variant": MANO, "variant_margin": 0.2}
        self.assertEqual(self.check(spec, same, "001", "rainbow").verdict, "lookalike")

    def test_card_art_proof_keeps_every_check_except_cross_idol_margin(self):
        spec = ts.spec_for(MANO, FakeIndex().meta[MANO])
        # The two score sets in the 0.1.7 report, with test card identifiers.
        for score, margin, verify, edge, gap in ((0.876, 0.0346, 0.736, 0.379, 0.1196),
                                                (0.8267, 0.0076, 0.704, 0.3331, 0.0885)):
            tile = {**self.tile(MANO, "rejected"), "reason": "ambiguous_other_idol", "variant": MANO,
                    "score": score, "margin": margin, "verify": verify, "edge": edge, "variant_margin": gap}
            result = self.check(spec, tile, "001", "rainbow")
            self.assertEqual(result.verdict, "lookalike")
            self.assertTrue(result.verified_art_under_idol_filter)
            for bad in ({"variant": MANO2}, {"score": 0.79}, {"verify": 0.59}, {"edge": 0.29},
                        {"variant_margin": 0.01}, {"reason": "low_score"}):
                self.assertFalse(self.check(spec, {**tile, **bad}, "001", "rainbow").verified_art_under_idol_filter, bad)
            self.assertFalse(self.check(spec, tile, "002", "rainbow").verified_art_under_idol_filter)
            self.assertFalse(self.check(spec, tile, "001", "gold").verified_art_under_idol_filter)


class DefaultLocateTests(unittest.TestCase):
    """2026-10-12: default mode follows the game's dimming (any sort key), never the tile number or a DB identity."""

    def locate(self, tiles, offset=184, states=None, tier="rainbow"):
        result = {"offset": offset, "tiles": tiles, "accepted": [], "rejected": 0}
        states = states or {}

        def tile_state(hsv, box):
            return states.get(tuple(box[:2]), "bright"), {}

        with mock.patch.object(ci, "recognise", return_value=result), mock.patch.object(ci, "frame_tier", return_value=tier),                 mock.patch.object(ts, "tile_state", tile_state):
            return ts.locate_default(blank(), FakeIndex())

    def tile(self, slot, card_id, status="accepted"):
        row, col = int(slot[1]), int(slot[3])
        box = [267 + 138 * (col - 1), 184 + 154 * (row - 1), 108, 108]
        return {"slot": slot, "box": box, "status": status, "card_id": card_id if status == "accepted" else None,
                "reason": "ok" if status == "accepted" else "low_score"}

    def test_first_bright_tile_at_the_top_is_bound(self):
        view = self.locate([self.tile("r1c1", MANO), self.tile("r1c2", ASAHI)])
        self.assertEqual((view.status, view.target.db_card, view.target.slot), ("found", MANO, "r1c1"))

    def test_top_position_tolerance(self):
        self.assertEqual(self.locate([self.tile("r1c1", MANO)], offset=184 + ts.FIRST_ROW_TOLERANCE).status, "found")
        view = self.locate([self.tile("r1c1", MANO)], offset=184 + ts.FIRST_ROW_TOLERANCE + 2)
        self.assertEqual(view.status, "ambiguous")
        self.assertTrue(view.reasons[0].startswith("list_not_at_top"))

    def test_dimmed_tiles_are_skipped_in_reading_order(self):
        tiles = [self.tile("r2c1", MANO2), self.tile("r1c2", None, "rejected"), self.tile("r1c1", None, "rejected")]
        view = self.locate(tiles, states={(267, 184): "dimmed", (405, 184): "dimmed"})
        self.assertEqual((view.status, view.target.slot, view.target.db_card), ("found", "r2c1", MANO2))
        self.assertEqual(view.reasons[:2], ("dimmed:r1c1", "dimmed:r1c2"))

    def test_unidentified_bright_tile_is_the_target_without_a_card_id(self):
        view = self.locate([self.tile("r1c1", None, "rejected"), self.tile("r1c2", ASAHI)])
        self.assertEqual((view.status, view.target.slot, view.target.db_card), ("found", "r1c1", None))
        self.assertIn("bright:r1c1:unidentified", view.reasons)

    def test_unclassifiable_tile_stops_and_is_never_skipped(self):
        tiles = [self.tile("r1c1", MANO), self.tile("r1c2", ASAHI), self.tile("r1c3", MANO2)]
        view = self.locate(tiles, states={(267, 184): "dimmed", (405, 184): None})
        self.assertEqual((view.status, view.targets), ("ambiguous", ()))
        self.assertEqual(view.lookalikes[0].slot, "r1c2")
        self.assertTrue(view.reasons[-1].startswith("tile_unclassified:r1c2"))
        self.assertEqual(ts.ListSearch(4).observe(ORDER, view, True).reason, "target_ambiguous")

    def test_a_p_card_id_is_never_bound(self):
        view = self.locate([self.tile("r1c1", "1040010010")])
        self.assertEqual((view.status, view.target.db_card), ("found", None))

    def test_empty_list(self):
        self.assertEqual(self.locate([self.tile("r1c2", MANO)]).status, "absent")
        self.assertEqual(self.locate([]).status, "absent")

    def test_a_page_of_dimmed_cards_allows_the_bounded_search_to_continue(self):
        view = self.locate([self.tile("r1c1", MANO), self.tile("r1c2", MANO2)],
                           states={(267, 184): "dimmed", (405, 184): "dimmed"})
        self.assertEqual((view.status, view.reasons), ("absent", ("dimmed:r1c1", "dimmed:r1c2")))
        decision = ts.ListSearch(2).observe(ORDER, view, can_scroll=True)
        self.assertEqual((decision.kind, decision.direction), ("scroll", "down"))

    def test_tile_state_thresholds(self):
        import numpy as np

        def tile(badge_v, white, art_v, share=0.25):
            hsv = np.zeros((720, 1280, 3), dtype=np.uint8)
            hsv[..., 2] = 90
            x, y = 267, 184
            bx, by, bw, bh = ts.BADGE_BOX
            region = hsv[y + by:y + by + bh, x + bx:x + bx + bw]
            flat = region.reshape(-1, 3)
            n = len(flat)
            nb, nw = int(n * share), int(n * white)
            flat[:nb] = (145, 200, badge_v)
            flat[nb:nb + nw] = (0, 10, 250)
            region[:] = flat.reshape(region.shape)
            hsv[y + 30:y + 60, x + 60:x + 100, 2] = art_v    # bright art pixels outside the badge
            return ts.tile_state(hsv, (x, y))[0]

        self.assertEqual(tile(238, 0.18, 255), "bright")
        self.assertEqual(tile(142, 0.0, 153), "dimmed")
        self.assertIsNone(tile(200, 0.18, 255))                 # badge between the bands
        self.assertIsNone(tile(142, 0.0, 255))                  # features disagree
        self.assertIsNone(tile(238, 0.18, 255, share=0.05))     # no S badge
        self.assertIsNone(tile(238, 0.18, 255, share=0.0))


# ======================================================================== runtime (fake screen)
try:
    from agent.core import training_custom
    HAVE_RUNTIME = True
except Exception:  # pragma: no cover - environment without the maa package
    HAVE_RUNTIME = False


def frame(marker):
    import numpy as np

    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    image[0, 0, 0] = marker
    return image


def found(card_id, slot="r1c1", box=FIRST_BOX):
    target = ts.TileCheck(slot, box, 1.0, "rainbow", ci.idol_of(card_id), card_id, "target")
    return ts.ListView("found", 184, (target,), (), 21, "d0")


@unittest.skipUnless(HAVE_RUNTIME, "需要 maa Python 包")
# one fake frame per step: the live settle check is covered by test_training_select.SettleTests
@mock.patch.object(tt, "MAX_SETTLE_HOLDS", 0)
class RuntimeTests(unittest.TestCase):
    NAMES = {10: "【ほわっと】櫻木真乃", 11: "【くっつく、くっつかない】芹沢あさひ"}

    def setUp(self):
        # a cold card index on a busy computer is not a slow list (that would defer the answer to the next frame)
        slow = mock.patch("agent.core.training_custom.SLOW_DECISION_S", float("inf"))
        slow.start()
        self.addCleanup(slow.stop)
        self.root = PRIVATE / "run_logs" / ("_unittest_tany_" + self.id().rsplit(".", 1)[-1])
        shutil.rmtree(self.root, ignore_errors=True)
        self.addCleanup(shutil.rmtree, self.root, True)
        test = self
        self.view = None
        self.calls = []
        self.order_text = ("デフォルト", "▼降順")
        self.filter_text = "絞り込み"

        class Vision:
            def __init__(self, context):
                pass

            def text(self, image, roi, threshold=None):
                if list(roi) == tt.CARD_NAME_BOX:
                    return test.NAMES.get(int(image[0, 0, 0]))
                if tuple(roi) in map(tuple, tt.ROW_LABEL_BOXES):
                    return tt.TICKETS[tt.TICKET]['label']
                if list(roi) == tt.CONFIRM_QUANTITY_BOX:
                    return 'x1'
                sort, direction = test.order_text
                return {tuple(ts.SORT_BOX): sort, tuple(ts.DIRECTION_BOX): direction, tuple(ts.FILTER_BOX): test.filter_text}[tuple(roi)]

            def hit(self, node, image):
                return node == tt.CONFIRM_TICKET_NODES[tt.TICKET]

            def number(self, image, crop, kind, pattern, cutoff=128, unanimous=False):
                return "2"

        def fake_locate(pil, spec, index, reference):
            self.calls.append(("explicit", spec.card_id))
            return self.view

        def fake_default(pil, index, ocr=None, **kwargs):
            self.calls.append(("default", None))
            return self.view

        for name, fake in (("locate", fake_locate), ("locate_default", fake_default)):
            patcher = mock.patch.object(ts, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        now = dt.datetime(2026, 10, 10, 3, 0, tzinfo=dt.timezone.utc)
        self.table = self.enabled_grid()
        self.runtime = training_custom.TrainingRuntime(log_root=self.root, now=lambda: now, vision=Vision, card_index=FakeIndex(),
                                                       reference_loader=lambda spec: "ref", table=self.table)

    def start(self, **params):
        self.runtime.run = tt.TrainingRun(tt.TrainingConfig.from_params(params), self.runtime.log)
        self.runtime.started(self.runtime.run)
        return self.runtime.run

    def open(self, marker=1):
        action = "training-list-slot-r1c1"
        return self.runtime.list_step(None, frame(marker), {"want": "open", "action": action, "node": ts.SELECT_NODES[action]})

    def test_card_library_name_of_the_same_id_passes_the_name_check(self):
        # 2026-11-22 live: manifest 【当冬の隙間】白瀬咲耶 vs game/library 【冬の隙間】白瀬咲耶 -> identity_mismatch
        run = self.start(card_id=MANO)
        run.target_id, run.target_name = MANO, "【当ほわっと】櫻木真乃"
        self.runtime._library = {}
        self.assertEqual(self.runtime.identity(None, frame(10)), ["identity_mismatch"])
        run.identity_frame = None
        self.runtime._library = {MANO: {"name": "【ほわっと】櫻木真乃"}}
        self.assertEqual(self.runtime.identity(None, frame(10)), [])
        run.identity_frame = None
        self.runtime._library = {MANO: {"name": "【くっつく、くっつかない】芹沢あさひ"}}
        self.assertEqual(self.runtime.identity(None, frame(10)), ["identity_mismatch"])

    def test_crossed_card_names_get_no_library_alias(self):
        run = self.start(card_id=MANO)
        run.target_id, run.target_name = MANO, "【当ほわっと】櫻木真乃"
        self.runtime._library = {MANO: {"name": "【ほわっと】櫻木真乃"}}
        self.runtime._swapped = {MANO}
        self.assertEqual(self.runtime.identity(None, frame(10)), ["identity_mismatch"])

    def test_swapped_names_and_dash_variants(self):
        manifest = {"a": "【雪】咲耶", "b": "【紅】咲耶", "c": "【当冬】咲耶", "d": "【──過去】咲耶"}
        library = {"a": "【紅】咲耶", "b": "【雪】咲耶", "c": "【冬】咲耶", "d": "【――過去】咲耶"}
        self.assertEqual(tt.swapped_names(manifest, library), {"a", "b"})
        self.assertEqual(tt.name_key("【──過去】"), tt.name_key("【――過去】"))

    def test_level_band_drops_same_idol_tiles_of_another_level(self):
        # 2026-11-21 live: 三峰結華 tiles the art matcher could not place; the target UR is at Lv66, the others Lv80
        self.runtime._open_uncalibrated = True
        self.runtime._levels = {MANO: 66}
        run = self.start(card_id=MANO)
        spec = ts.spec_for(MANO, FakeIndex().meta[MANO])

        def look(slot, x):
            return ts.TileCheck(slot, (x, 184, 108, 108), 0.0, spec.tier, spec.idol, None, "lookalike", ("db_not_accepted",))

        view = ts.ListView("ambiguous", 184, (), (look("r1c1", 267), look("r1c2", 405)), 21, "d0")
        levels = {267: 80, 405: 66}
        self.runtime.tile_level = lambda context, image, box: levels[box[0]]
        out = self.runtime._level_filter(None, frame(1), spec, view)
        self.assertEqual((out.status, out.target.slot), ("found", "r1c2"))
        levels[405] = None                    # unread level: never opened
        self.assertEqual(self.runtime._level_filter(None, frame(1), spec, view).status, "ambiguous")
        levels.update({267: 80, 405: 75})     # every same-idol tile at another level: search goes on
        self.assertEqual(self.runtime._level_filter(None, frame(1), spec, view).status, "absent")
        self.runtime._levels = {}             # target level unknown: unchanged
        self.assertIs(self.runtime._level_filter(None, frame(1), spec, view), view)
        self.assertFalse(run.finished)

    def setup_filtered_candidate(self, *, manual=False, grid="filtered", duplicate=False, second_candidate=False,
                                 unread_before=False):
        run = self.start(card_id=MANO)
        label = [{"text": "真乃", "box": [336, 219, 48, 31]}]
        before = ts.ListView("absent", 184, (), (), 21, "before")
        initial_label = None if unread_before else "絞り込みON" if manual else "絞り込み"
        spec = ts.spec_for(MANO, FakeIndex().meta[MANO])
        step, _ = self.runtime._filter_step({"filter": initial_label}, spec, before, self.table)
        self.assertEqual(step.kind, "filter_open")
        plan = run.filter_plan
        self.assertEqual(run.filter_start_grid, None if unread_before or manual else "before")
        if manual:
            self.assertEqual(plan.observe_popup(12, [], lambda _: 0).kind, "reset")
        self.assertEqual(plan.observe_popup(542, label, lambda _: 0).kind, "tick")
        self.assertEqual(plan.observe_popup(26, label, lambda _: 0.12).kind, "apply")
        self.filter_text = "絞り込みON"
        tile = ts.TileCheck("r1c1", FIRST_BOX, 0.0, "rainbow", "001", None, "lookalike",
                            ("db_not_accepted",), verified_art_under_idol_filter=True)
        lookalikes = (tile, ts.TileCheck("r1c2", (405, 184, 108, 108), 0.0, "rainbow", "001", None,
                                        "lookalike")) if second_candidate else (tile,)
        self.view = ts.ListView("ambiguous", 184, (), lookalikes, 21, grid)
        self.runtime._levels = {}
        if duplicate:
            meta = self.runtime.card_index().meta
            meta[MANO2] = meta[MANO]
        return run

    def test_verified_idol_filter_can_inspect_but_another_version_cannot_train(self):
        run = self.setup_filtered_candidate()
        with mock.patch.object(tt, "MAX_SETTLE_HOLDS", 2):
            self.assertFalse(self.open(1))
            self.assertTrue(self.open(2))
        record = run.decisions[-1]
        self.assertIn("verified_idol_filter", record["view"]["targets"][0]["reasons"])
        self.assertEqual(self.runtime.identity(None, frame(10)), [])
        other_name = "【ひだまりの中で】櫻木真乃"
        self.runtime._library = {MANO: {"name": other_name}}
        with mock.patch.dict(self.NAMES, {12: other_name}):
            self.assertFalse(self.runtime.plan(None, frame(12), {"step": "plus"}))
            self.assertTrue(self.runtime.check_identity(None, frame(12)))
        self.assertEqual(run.outcome, "identity_mismatch")

    def test_filtered_candidate_stays_ambiguous_without_exclusive_current_evidence(self):
        for settings, label in (({}, "別のOCR結果"), ({"manual": True}, "絞り込みON"),
                                ({"unread_before": True}, "絞り込みON"),
                                ({"grid": "before"}, "絞り込みON"), ({"duplicate": True}, "絞り込みON"),
                                ({"second_candidate": True}, "絞り込みON")):
            with self.subTest(settings=settings, label=label):
                self.runtime._card_index = FakeIndex()
                run = self.setup_filtered_candidate(**settings)
                self.filter_text = label
                with mock.patch.object(tt, "MAX_SETTLE_HOLDS", 2):
                    self.assertFalse(self.open(1))
                    self.assertFalse(self.open(2))
                self.assertEqual(run.outcome, "target_ambiguous")

    # -- arbitrary confirmed card
    def test_an_explicitly_disabled_generic_identity_mode_does_not_tap(self):
        self.runtime._open_uncalibrated = False
        run = self.start(card_id=MANO)
        self.assertFalse(run.finished)                     # an explicit card is no longer a skip
        self.view = found(MANO)
        self.assertFalse(self.open())
        self.assertEqual((run.outcome, self.calls), ("target_uncalibrated", [("explicit", MANO)]))
        self.assertIn(MANO, run.notes)
        self.assertEqual(run.target_id, MANO)

    def test_uncalibrated_card_opens_once_the_reviewed_switch_is_on(self):
        self.runtime._open_uncalibrated = True
        run = self.start(card_id=MANO)
        self.view = found(MANO)
        self.assertTrue(self.open())
        self.assertEqual((run.target_id, run.target_name, run.target_mode), (MANO, "【ほわっと】櫻木真乃", "explicit"))
        # the detail page must show exactly that name: the bound name, not an empty configured one
        self.assertFalse(self.runtime.check_identity(None, frame(10)))
        self.assertTrue(self.runtime.check_identity(None, frame(11)))
        self.assertEqual(run.outcome, "identity_mismatch")

    def test_card_without_db_meta_stops_before_any_tap(self):
        run = self.start(card_id="2099990010")
        self.view = found("2099990010")
        self.assertFalse(self.open())
        self.assertEqual((run.outcome, self.calls), ("identity_reference_missing", []))

    def test_calibrated_card_by_id_opens_as_before(self):
        run = self.start(card_id=ASAHI)
        self.view = found(ASAHI)
        self.assertTrue(self.open())
        self.assertEqual((run.target_id, run.target_name), (ASAHI, tt.CARD_ID))
        self.assertFalse(self.runtime.check_identity(None, frame(11)))

    # -- default mode
    def test_default_mode_binds_the_first_tile_and_never_scrolls(self):
        self.runtime._open_uncalibrated = True
        run = self.start()
        self.assertTrue(run.config.default_mode)
        self.view = found(MANO)
        self.assertTrue(self.open())
        self.assertEqual(self.calls, [("default", None)])
        self.assertEqual((run.list_search.max_steps, run.target_mode, run.target_id), (tt.DEFAULT_SCROLL_STEPS, "default", MANO))
        self.assertEqual(run.decisions[-1]["mode"], "default")
        self.assertFalse(self.runtime.check_identity(None, frame(10)))

    def test_default_mode_with_generic_identity_disabled_stops_untapped(self):
        self.runtime._open_uncalibrated = False
        run = self.start()
        self.view = found(MANO)
        self.assertFalse(self.open())
        self.assertEqual(run.outcome, "target_uncalibrated")

    def test_default_mode_calibrated_first_card_opens(self):
        run = self.start()
        self.view = found(ASAHI)
        self.assertTrue(self.open())
        self.assertEqual((run.target_name, run.target_mode), (tt.CARD_ID, "default"))

    def test_default_mode_needs_the_reviewed_r1c1_action(self):
        import dataclasses
        table = pa.default_table()
        self.runtime._table = dataclasses.replace(table, actions=tuple(
            dataclasses.replace(action, enabled=False) if action.id == "training-list-slot-r1c1" else action
            for action in table.actions))
        run = self.start()
        self.view = found(ASAHI)
        self.assertFalse(self.open())
        self.assertEqual(run.outcome, "target_slot_unbound")

    def enabled_grid(self):
        import dataclasses
        return dataclasses.replace(TABLE, actions=tuple(dataclasses.replace(a, enabled=True) if a.id.startswith("training-list-")
                                                        else a for a in TABLE.actions))

    def without_sort_keys(self):
        """2026-12-03: with the 並び替え keys the sort ladder runs first (test_training_sort_fallback); these tests keep
        the older fallbacks that remain when the keys are not in the table."""
        import dataclasses
        keys = (ts.SORT_OPEN_ACTION, ts.SORT_APPLY_ACTION, *ts.SORT_KEY_ACTIONS)
        self.runtime._table = dataclasses.replace(TABLE, actions=tuple(
            dataclasses.replace(a, enabled=False) if a.id in keys else a for a in TABLE.actions))

    def test_default_mode_turns_lv_desc_to_asc_before_scrolling(self):
        # Live 2026-10-31 (ui-20261031-043350): the list opened as Lv順▼降順, 21 grey maxed cards on the first screen;
        # the default search scrolled to the list end and stopped with target_slot_unbound. Now: one toggle to ▲昇順.
        self.without_sort_keys()
        run = self.start()
        self.order_text = ("Lv順", "▼降順")
        self.view = ts.ListView("absent", 184, (), (), 21, "d0", ("dimmed:r1c1",))
        self.assertTrue(self.runtime.list_step(None, frame(1), {"want": "sort", "node": ts.SORT_NODE}))
        self.assertEqual((run.sort_toggles, run.sort_expected), (1, "asc"))
        self.assertEqual(run.decisions[-1]["sort_plan"]["why"], "default_lv_desc_all_dimmed")
        self.order_text = ("Lv順", "▲昇順")
        self.view = found(MANO)
        self.runtime._open_uncalibrated = True
        self.assertTrue(self.open(2))
        self.assertEqual((run.target_mode, run.target_id, run.finished), ("default", MANO, False))

    def test_toggle_decided_but_never_sent_is_decided_again(self):
        # 2026-11-21 live: the toggle was decided, its click node never ran, the next frame still read ▼降順 -> the run
        # stopped with sort_toggle_unverified. Not sent = decide again.
        self.without_sort_keys()
        run = self.start()
        self.order_text = ("Lv順", "▼降順")
        self.view = ts.ListView("absent", 184, (), (), 21, "d0", ("dimmed:r1c1",))
        scroll = {"want": "scroll", "direction": "down", "node": ts.SCROLL_NODES["down"]}
        self.assertFalse(self.runtime.list_step(None, frame(1), scroll))      # decided "sort" on frame 1, not this node
        self.assertEqual(run.sort_expected, "asc")
        self.assertTrue(self.runtime.list_step(None, frame(2), {"want": "sort", "node": ts.SORT_NODE}))
        self.assertFalse(run.finished)
        self.assertEqual(run.sort_toggles, 1)

    def test_plan_yes_without_the_click_is_not_sent(self):
        # 2026-11-21 live (external-run-20261121j): Plan.Sort answered yes but SortToggle never hit (no click); the next
        # frame read the old direction and the run stopped. Only SC.Training.List.Sorted (after the click) marks it sent.
        self.without_sort_keys()
        run = self.start()
        self.order_text = ("Lv順", "▼降順")
        self.view = ts.ListView("absent", 184, (), (), 21, "d0", ("dimmed:r1c1",))
        self.assertTrue(self.runtime.list_step(None, frame(1), {"want": "sort", "node": ts.SORT_NODE}))
        self.runtime.list_step(None, frame(2), {"want": "sort", "node": ts.SORT_NODE})
        self.assertFalse(run.finished)
        self.assertEqual((run.sort_toggles, run.sort_expected), (1, "asc"))

    def test_default_mode_toggle_without_effect_stops_and_other_orders_are_kept(self):
        self.without_sort_keys()
        run = self.start()
        self.order_text = ("Lv順", "▼降順")
        self.view = ts.ListView("absent", 184, (), (), 21, "d0", ("dimmed:r1c1",))
        self.assertTrue(self.runtime.list_step(None, frame(1), {"want": "sort", "node": ts.SORT_NODE}))
        self.assertTrue(self.runtime.list_step(None, frame(1), {"want": "sort_sent"}))   # SC.Training.List.Sorted
        self.assertFalse(self.runtime.list_step(None, frame(2), {"want": "sort", "node": ts.SORT_NODE}))
        self.assertEqual(run.outcome, "sort_toggle_unverified")
        for order_text in (("Vocal順", "▼降順"), ("Lv順", "▲昇順"), ("加入順", "▼降順")):
            run = self.start()
            self.order_text = order_text
            self.assertFalse(self.runtime.list_step(None, frame(3), {"want": "sort", "node": ts.SORT_NODE}), order_text)
            self.assertEqual(getattr(run, "sort_toggles", 0), 0, order_text)

    def test_default_mode_ambiguity_stops_and_never_scrolls(self):
        self.without_sort_keys()
        run = self.start()
        look = ts.TileCheck("r1c1", FIRST_BOX, 0.0, None, None, None, "lookalike", ("first_tile_unidentified:low_score",))
        self.view = ts.ListView("ambiguous", 184, (), (look,), 21, "d0", look.reasons)
        self.assertFalse(self.open())
        self.assertEqual(run.outcome, "target_ambiguous")
        self.assertFalse(self.runtime.list_step(None, frame(1), {"want": "scroll", "direction": "down",
                                                                 "node": ts.SCROLL_NODES["down"]}))

    def test_default_card_without_exp_ends_before_any_spend(self):
        self.runtime._open_uncalibrated = True
        run = self.start()
        self.view = found(MANO)
        self.assertTrue(self.open())
        self.runtime.read = lambda context, image, stage: ({}, {"inventory": 5, "level": 80, "remaining_exp": 0})
        self.runtime.can_spend = lambda: True
        self.assertFalse(self.runtime.plan(None, frame(10), {"step": "plus"}))
        self.assertEqual(run.outcome, "default_card_not_trainable")
        self.assertIn("no_remaining_exp", run.notes)
        self.assertIn("default_card_not_trainable", tt.FAILURE_OUTCOMES)

    # -- default mode, first bright tile without DB identity: the detail page binds the name
    def open_unidentified(self):
        run = self.start()
        self.view = found(None)
        self.assertTrue(self.open())
        self.assertEqual((run.target_mode, run.target_id, run.target_name, run.default_bind_pending),
                         ("default", None, None, True))
        self.assertEqual(run.decisions[-1]["identity"], "detail_page")
        return run

    def test_default_unidentified_tile_binds_the_detail_name_then_checks_it(self):
        run = self.open_unidentified()
        with mock.patch.object(ts, "detail_s_badge", return_value=True):
            self.assertFalse(self.runtime.check_identity(None, frame(10)))
        self.assertEqual((run.target_name, run.target_id, run.default_bind_pending), ("【ほわっと】櫻木真乃", MANO, False))
        self.assertFalse(run.finished)
        self.assertFalse(self.runtime.check_identity(None, frame(10)))      # same card: continue to the Zero page
        self.assertTrue(self.runtime.check_identity(None, frame(11)))       # another card later: stop, no spend
        self.assertEqual(run.outcome, "identity_mismatch")

    def heart_cards(self, *more):
        meta = self.runtime.card_index().meta
        for card_id, title in (("2030230100", "Happy♡place"), *more):
            meta[card_id] = {"title": title, "idol": "市川雛菜", "rarity": "S_SR"}
        self.NAMES = {**self.NAMES, 14: "【Happyplace】市川雛菜"}      # 2026-12-24 live reading

    def test_a_dropped_symbol_is_the_same_card_unless_another_card_fits(self):
        for more, reasons in (((), []), ((("2030230110", "Happy☆place"),), ["identity_mismatch"])):
            with self.subTest(more=more):
                run = self.start(card_id="2030230100")
                self.heart_cards(*more)
                self.runtime._all_names = None
                run.target_id, run.target_name, run.target_mode = "2030230100", "【Happy♡place】市川雛菜", "explicit"
                self.assertEqual(self.runtime.identity(None, frame(14)), reasons)

    def test_default_mode_takes_the_card_the_detail_page_names(self):
        run = self.start()
        run.target_id, run.target_name, run.target_mode = MANO, "【ほわっと】櫻木真乃", "default"
        self.heart_cards()
        with mock.patch.object(ts, "detail_s_badge", return_value=True):
            self.assertFalse(self.runtime.check_identity(None, frame(14)))
        self.assertEqual((run.target_id, run.target_name), ("2030230100", "【Happy♡place】市川雛菜"))
        self.assertFalse(self.runtime.check_identity(None, frame(14)))
        self.assertTrue(self.runtime.check_identity(None, frame(11)))       # it changed again: stop, no spend
        self.assertEqual(run.outcome, "identity_mismatch")

    def test_default_detail_name_unknown_to_the_db_binds_without_an_id(self):
        run = self.open_unidentified()
        self.NAMES = {**self.NAMES, 13: "【新しいカード】櫻木真乃"}
        with mock.patch.object(ts, "detail_s_badge", return_value=True):
            self.assertFalse(self.runtime.check_identity(None, frame(13)))
        self.assertEqual((run.target_name, run.target_id), ("【新しいカード】櫻木真乃", None))

    def test_default_detail_without_the_s_badge_stops_before_any_spend(self):
        run = self.open_unidentified()
        with mock.patch.object(ts, "detail_s_badge", return_value=False):
            self.assertTrue(self.runtime.check_identity(None, frame(10)))
        self.assertEqual((run.outcome, run.target_name), ("default_card_not_trainable", None))
        self.assertIn("detail_not_s_card", run.notes)

    def test_default_detail_name_unreadable_or_malformed_holds_then_stops(self):
        run = self.open_unidentified()
        self.NAMES = {**self.NAMES, 12: "櫻木真乃"}
        with mock.patch.object(ts, "detail_s_badge", return_value=True):
            for marker in (12, 99) * (tt.MAX_UNREADABLE_FRAMES // 2):
                self.assertTrue(self.runtime.check_identity(None, frame(marker)))
                self.assertFalse(run.finished)
            self.assertTrue(self.runtime.check_identity(None, frame(99)))
        self.assertEqual((run.outcome, run.target_name), ("ocr_unreadable", None))

    def test_default_detail_without_a_list_tap_is_never_bound(self):
        run = self.start()
        with mock.patch.object(ts, "detail_s_badge", return_value=True):
            self.assertFalse(self.runtime.check_identity(None, frame(10)))   # BackOne returns to the list
        self.assertEqual((run.target_name, run.finished), (None, False))

    def test_default_plus_binds_the_name_first_and_keeps_the_spend_guards(self):
        run = self.open_unidentified()
        self.runtime.read = lambda context, image, stage: ({}, {"inventory": 5, "level": 3, "remaining_exp": 40})
        self.runtime.can_spend = lambda: True
        with mock.patch.object(ts, "detail_s_badge", return_value=False):
            self.assertFalse(self.runtime.plan(None, frame(10), {"step": "plus"}))
        self.assertEqual((run.baseline, run.outcome), (None, "default_card_not_trainable"))

    def test_default_plus_after_binding_reads_the_zero_page(self):
        run = self.open_unidentified()
        self.runtime.read = lambda context, image, stage: ({}, {"inventory": 0, "level": 3, "remaining_exp": 40})
        self.runtime.can_spend = lambda: True
        with mock.patch.object(ts, "detail_s_badge", return_value=True):
            self.assertFalse(self.runtime.plan(None, frame(10), {"step": "plus"}))
        self.assertEqual((run.target_name, run.outcome), ("【ほわっと】櫻木真乃", "insufficient_tickets"))

    def test_default_unidentified_tile_with_generic_identity_disabled_stops_untapped(self):
        self.runtime._open_uncalibrated = False
        run = self.start()
        self.view = found(None)
        self.assertFalse(self.open())
        self.assertEqual(run.outcome, "target_uncalibrated")

    def test_explicit_card_without_exp_has_nothing_to_do(self):
        # 2026-12-15 over-defensive audit: a chosen card at max level is done, not a failure (was baseline_mismatch)
        run = self.start(card_id=ASAHI)
        self.view = found(ASAHI)
        self.assertTrue(self.open())
        self.runtime.read = lambda context, image, stage: ({}, {"inventory": 5, "level": 80, "remaining_exp": 0})
        self.assertFalse(self.runtime.plan(None, frame(11), {"step": "plus"}))
        self.assertEqual((run.outcome, run.succeeded), ("card_at_max_level", True))

    def test_fewer_tickets_than_the_count_trains_with_what_there_is(self):
        # 2026-12-15 over-defensive audit: count 3 with 2 tickets -> train x2 (was insufficient_tickets); 0 still stops
        run = self.start(card_id=ASAHI, quantity=3)
        self.view = found(ASAHI)
        self.assertTrue(self.open())
        self.runtime.read = lambda context, image, stage: ({}, {"inventory": 2, "level": 3, "remaining_exp": 40})
        self.runtime.can_spend = lambda: True
        self.assertTrue(self.runtime.plan(None, frame(11), {"step": "plus"}))
        self.assertEqual((run.config.quantity, run.baseline["inventory"], run.finished), (2, 2, False))
        self.assertIn("quantity_clamped_3_to_2", run.notes)
        self.assertEqual(tt.confirm_reasons(run.config, run.baseline, {"level": 3}), [])
        empty = self.start(card_id=ASAHI, quantity=3)
        self.assertTrue(self.open())
        self.runtime.read = lambda context, image, stage: ({}, {"inventory": 0, "level": 3, "remaining_exp": 40})
        self.assertFalse(self.runtime.plan(None, frame(11), {"step": "plus"}))
        self.assertEqual(empty.outcome, "insufficient_tickets")

    def test_a_count_that_does_not_show_yet_is_waited_for_then_stops_unsent(self):
        run = self.start(card_id=ASAHI)
        self.view = found(ASAHI)
        self.assertTrue(self.open())
        run.phase, run.plus_sent, run.baseline = "plus_tapped", 1, {"inventory": 5, "level": 3, "remaining_exp": 40}
        shown = {"count": 0}
        fields = {"inventory": 5, "level": 3, "exp_gain": tt.TICKETS[run.config.ticket]["exp"], "layout": "top"}
        run.ticket_layout, row = "top", tt.ticket_row(run.config.ticket, "top")
        self.runtime.preview = lambda context, image: ({}, fields, {row: shown["count"]})
        for _ in range(tt.PROOF_FRAMES):
            self.assertFalse(self.runtime.plan(None, frame(11), {"step": "submit"}))
            self.assertFalse(run.finished)
        shown["count"] = 1                  # it shows on the last frame it may
        self.assertTrue(self.runtime.plan(None, frame(11), {"step": "submit"}))
        self.assertEqual((run.phase, run.unreadable), ("submitted", 0))
        run.phase, shown["count"] = "plus_tapped", 2
        for _ in range(tt.PROOF_FRAMES + 1):
            self.assertFalse(self.runtime.plan(None, frame(11), {"step": "submit"}))
        self.assertEqual((run.outcome, run.phase == "submitted"), ("baseline_mismatch", False))

    def test_intent_log_names_the_bound_card(self):
        self.runtime._open_uncalibrated = True
        run = self.start()
        self.view = found(MANO)
        self.assertTrue(self.open())
        run.phase, run.baseline = "submitted", {"inventory": 10, "level": 2, "remaining_exp": 40}
        self.runtime.read = lambda context, image, stage: ({}, {"level": 2})
        self.runtime.can_spend = lambda: True
        self.runtime.authorize = lambda image, approver: None
        self.assertTrue(self.runtime.check_confirm(None, frame(10)))
        self.assertEqual((run.intent["card"], run.intent["card_id"]), ("【ほわっと】櫻木真乃", MANO))


CAPS = {"UR": {"0": 70, "4": 90}, "SSR": {"0": 60, "4": 80}, "SR": {"0": 50, "4": 70}, "R": {"0": 40}, "N": {"0": 20}}
CARDS = {f"20{i:08d}": {"kind": "S", "rarity": "S_" + r, "max_levels": CAPS[r]}
         for i, r in enumerate(("UR", "SSR", "SR", "R", "N", "SSR", "UR"), 1)}


def owned(levels):
    return {"p": [], "s": list(levels), "details": {c: {"level": lv, "limit_break": lb} for c, (lv, lb) in levels.items()}}


class TrainingPickTest(unittest.TestCase):
    def test_team_card_first_lowest_level(self):
        o = owned({"2000000001": (10, 0), "2000000002": (30, 0), "2000000006": (20, 0)})
        self.assertEqual(tp.pick(o, CARDS, ["2000000002", "2000000006"])["id"], "2000000006")

    def test_maxed_team_cards_fall_back_to_highest_rarity(self):
        o = owned({"2000000002": (80, 4), "2000000003": (5, 0), "2000000001": (69, 0), "2000000007": (40, 0)})
        chosen = tp.pick(o, CARDS, ["2000000002"])
        self.assertEqual((chosen["id"], chosen["reason"]), ("2000000001", "rarity"))   # UR, highest non-max level

    def test_hints_come_after_the_team_and_before_rarity(self):
        o = owned({"2000000001": (69, 0), "2000000006": (20, 0), "2000000003": (5, 0), "2000000002": (80, 4)})
        hints = ["2000000002", "2000000003", "2000000006"]                  # the first is at its cap already
        self.assertEqual(tp.pick(o, CARDS, ["2000000006"], hints=hints)["reason"], "team")
        chosen = tp.pick(o, CARDS, ["2000000002"], hints=hints)
        self.assertEqual((chosen["id"], chosen["reason"]), ("2000000003", "hint"))

    def test_newer_reading_overrides_the_scan(self):
        o = owned({"2000000001": (66, 0), "2000000006": (20, 0)})
        chosen = tp.pick(o, CARDS, ["2000000001"], {"2000000001": {"level": 70, "limit_break": 0}})
        self.assertEqual((chosen["id"], chosen["reason"]), ("2000000006", "rarity"))

    def test_skipped_ids_are_never_picked(self):
        o = owned({"2000000001": (10, 0), "2000000007": (20, 0)})
        self.assertEqual(tp.pick(o, CARDS, (), {}, skip={"2000000007"})["id"], "2000000001")

    def test_n_r_maxed_and_unread_levels_are_never_picked(self):
        o = owned({"2000000004": (1, 0), "2000000005": (1, 0), "2000000001": (90, 4)})
        o["s"].append("2000000002")   # no level read
        self.assertIsNone(tp.pick(o, CARDS, ["2000000004", "2000000005", "2000000002"]))


class TrainingDefaultCardTest(unittest.TestCase):
    def profile(self, card=""):
        return {"tasks": [{"name": "Training", "enabled": True, "option": {"训练卡": card}}]}

    def test_empty_option_gets_the_pick(self):
        profile = self.profile()
        snap = {"version": 1, "unit": 1, "p_card": "1000000001", "s_cards": ["2000000006", "2000000011",
                "2000000012", "2000000013"], "guest": "2000000014"}
        o = owned({"2000000001": (10, 0), "2000000006": (20, 0)})
        chosen = ui_engine.training_default_card({}, profile, o, snapshot=snap, cards=CARDS, readings={},
                                                 art_present=lambda card_id: True)
        self.assertEqual(chosen["id"], "2000000006")
        self.assertEqual(profile["tasks"][0]["option"]["训练卡"], "2000000006")

    def test_guest_counts_as_a_team_card_and_hints_need_the_same_p(self):
        snap = {"version": 1, "unit": 1, "p_card": "1000000001", "s_cards": ["2000000008", "2000000011",
                "2000000012", "2000000013"], "guest": "2000000006"}
        o = owned({"2000000001": (10, 0), "2000000006": (20, 0), "2000000003": (5, 0)})
        pick = lambda snapshot, proposal: ui_engine.training_default_card(  # noqa: E731
            {}, self.profile(), o, snapshot=snapshot, cards=CARDS, readings={}, art_present=lambda card_id: True,
            proposal=proposal)
        self.assertEqual(pick(snap, {})["id"], "2000000006")
        proposal = {"proposal": {"p_card": "1000000001"}, "training_hints": [{"card_id": "2000000003"}]}
        self.assertEqual(pick({}, proposal)["reason"], "rarity")            # no P card in this profile's team
        with mock.patch("tools.ui_wing.wing_team_cards", return_value=("1000000001", ())):
            self.assertEqual(pick({}, proposal)["id"], "2000000003")

    def test_pick_without_card_art_leaves_the_in_game_default(self):
        # issue #1 (0.1.1): game assets not downloaded -> the pick could not be found in the list (identity missing)
        profile = self.profile()
        snap = {"version": 1, "unit": 1, "p_card": "1000000001", "s_cards": ["2000000006", "2000000011",
                "2000000012", "2000000013"], "guest": "2000000014"}
        o = owned({"2000000001": (10, 0), "2000000006": (20, 0)})
        self.assertIsNone(ui_engine.training_default_card({}, profile, o, snapshot=snap, cards=CARDS, readings={},
                                                          art_present=lambda card_id: False))
        self.assertEqual(profile["tasks"][0]["option"]["训练卡"], "")
        self.assertFalse(ui_engine.card_art_present("2999999999"))

    def test_user_choice_is_kept(self):
        profile = self.profile("2000000001")
        self.assertIsNone(ui_engine.training_default_card({}, profile, owned({"2000000006": (1, 0)}), cards=CARDS,
                                                          snapshot={}, readings={}))
        self.assertEqual(profile["tasks"][0]["option"]["训练卡"], "2000000001")
