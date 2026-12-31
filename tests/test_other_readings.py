"""Fields with a known format are read again another way when the first text does not fit."""
import unittest

import numpy as np

from agent.core import business_task as bt, grade_task as gt, shop_task as st, task_common as tc
from agent.core import training_select as ts, training_task as tt


class Script:
    """A vision whose readings are fixed: the normal one, then the others."""

    def __init__(self, first, *others):
        self.first, self.others, self.asked = first, others, 0

    def text(self, image, box, threshold=0.8):
        return self.first

    def other_texts(self, image, box, threshold=0.8):
        for text in self.others:
            self.asked += 1
            yield text


class TextAsTest(unittest.TestCase):
    def read(self, vision, parse=tc.ratio):
        return tc.text_as(vision, None, (0, 0, 10, 10), parse)

    def test_a_fitting_first_text_is_final(self):
        vision = Script("3/20", "8/20")
        self.assertEqual(self.read(vision), "3/20")
        self.assertEqual(vision.asked, 0)

    def test_the_first_other_text_that_fits_is_used(self):
        vision = Script(None, "B/20", "8/20", "9/20")
        self.assertEqual(self.read(vision), "8/20")
        self.assertEqual(vision.asked, 2)

    def test_nothing_fits_keeps_what_the_screen_gave(self):
        self.assertEqual(self.read(Script("B/20", None, "x")), "B/20")
        self.assertIsNone(self.read(Script(None)))

    def test_zero_is_a_reading(self):
        vision = Script("0", "8")
        self.assertEqual(self.read(vision, tc.to_int), "0")
        self.assertEqual(vision.asked, 0)

    def test_a_vision_without_other_readings_still_works(self):
        class Plain:
            def text(self, image, box):
                return "?"
        self.assertEqual(self.read(Plain()), "?")

    def test_page_reader_label_and_value(self):
        class Page(tc.FixedReads):
            def __init__(self, vision):
                self.vision = vision

            def text(self, image, box, threshold=0.7):
                return self.vision.text(image, box, threshold)
        self.assertEqual(Page(Script("编集", "編集")).label(None, (0, 0, 9, 9), "編集"), "編集")
        self.assertEqual(Page(Script("他", None)).label(None, (0, 0, 9, 9), "編集"), "他")
        self.assertEqual(Page(Script(None, "12")).read(None, (0, 0, 9, 9), tc.to_int), 12)
        self.assertIsNone(Page(Script(None, "1Z")).read(None, (0, 0, 9, 9), tc.to_int))


class RightsTest(unittest.TestCase):
    """2026-12-31: a shine over 「20/20」 made the black-and-white copy read "0/20"; the picture itself stays right."""

    def read(self, line, others, number):
        class Eyes(Script):
            def fixed_line(self, image, box):
                return line

            def number(self, image, box, kind, pattern):
                return number
        return tc.rights_text(Eyes(None, *others), None, (0, 0, 9, 9), "x")

    def test_the_picture_comes_before_the_black_and_white_copy(self):
        self.assertEqual(self.read("20/20", (), "0/20"), "20/20")
        self.assertEqual(self.read(None, ("19/20+0",), "1/20"), "19/20")

    def test_impossible_rights_are_not_taken(self):
        for text in ("19/7", "21/20", "9/2", "20", "/20", None):
            self.assertEqual(self.read(text, (), "18/20"), "18/20", text)
        self.assertIsNone(self.read(None, (), None))


class FormatTest(unittest.TestCase):
    """The formats accept whole fields only: a cut or merged reading is never taken as the field."""

    def test_formats(self):
        for known, good, bad in (
            (gt.is_unit_title, ["参加ユニット(Normal)"], ["参加ユニット", "参加ユニット(Nor", None]),
            (gt.is_difficulty_title, [gt.DIFFICULTY_TITLE + "化中!", gt.REHEARSAL_DIFFICULTY_TITLE],
             ["難易度を選択してください", None]),
            (gt.is_unit_notice, [gt.NO_RETURN + gt.ONE_RIGHT], [gt.ONE_RIGHT, gt.NO_RETURN + "フェス参加権を1消", None]),
            (st.is_item, [st.item_name(i) for i in st.SHOP_ITEMS], ["スキップ", None]),
            (tt.is_card_name, ["【冬の隙間】白瀬咲耶"], ["冬の隙間】白瀬咲耶", "【冬の隙間】", None]),
            (tt.is_ticket_label, ["ブロンズトレーニングチケット"], ["トレーニングチケット", None]),
            (ts.is_sort, ["Lv順", "Vocal順▼"], ["順", None]),
            (ts.is_filter, ["絞り込み", "絞り込みON"], ["込み", None]),
            (bt.is_business, ["雑誌インタビュー"], ["インタビュー", None]),
            (bt.is_duration, ["12時間00分", "所要時間:3時間00分"], ["2時間", None]),
            (bt.is_report_number, ["500", "237,500人", "+500"], ["237,50人", "Exp500", None]),
        ):
            for text in good:
                self.assertTrue(known(text), (known.__name__, text))
            for text in bad:
                self.assertFalse(known(text), (known.__name__, text))
        self.assertEqual([tt.confirm_quantity(t) for t in ("×1", "xl", "x10", "10", None)], ["x1", "x1", "x10", None, None])

    def test_result_sentence_names_a_catalog_item(self):
        name = st.item_name("skip_ticket")
        self.assertTrue(st.is_result_sentence(name + st.RESULT_SUFFIX))
        self.assertFalse(st.is_result_sentence(name[3:] + st.RESULT_SUFFIX))


class EnlargedBoxTest(unittest.TestCase):
    def test_box_is_doubled_on_its_own_background(self):
        image = np.full((40, 60, 3), 200, np.uint8)
        image[10:20, 20:30] = (10, 20, 30)
        larger = tc.enlarged_box(image, (10, 5, 40, 30))
        self.assertEqual(larger.shape, (30 * 2 + 80, 40 * 2 + 80, 3))
        self.assertEqual(larger[0, 0].tolist(), [200, 200, 200])
        self.assertEqual(larger[40 + 2 * 10, 40 + 2 * 15].tolist(), [10, 20, 30])

    def test_an_empty_place_is_not_read_again(self):
        from agent.core import task_custom
        image = np.full((40, 60, 3), 200, np.uint8)
        self.assertEqual(list(task_custom.Vision(None).other_texts(image, (0, 0, 60, 40))), [])


if __name__ == "__main__":
    unittest.main()
