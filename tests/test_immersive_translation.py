import base64
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from agent.core.immersive_translation import CANVAS, render_patch
from agent.core.immersive_dictionary import local_terms
from agent.core.immersive_missions import mission_text
from agent.core.immersive_ui_text import fixed_labels, labelled_scene
from agent.core.mission_bulk import DAILY_TITLES, WEEKLY_TITLES

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from immersive_translation_worker import TranslationWorker, changed_rects, process_frame
import csv
from agent.core.immersive_review import MissingTextLog
from agent.core.immersive_ui_labels import Label


FONTS = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
MISSION_LAYOUT = [
    ((50, 20, 122, 30), "ミッション"),
    ((40, 91, 115, 31), "デイリー"),
    ((30, 177, 128, 33), "ウィークリ"),
]


class TranslationTests(unittest.TestCase):
    def test_mission_objectives_bind_each_quantity_to_the_right_condition(self):
        for source, expected in (
            ("シーズン3を12回クリアしよう", "通过第3赛季12次"),
            ("営業を4回完了しよう", "完成4次营业"),
            ("イベントミッションを35個達成しよう", "完成35个活动任务"),
            ("Lv.45以上のサポートアイドル3人を編成しよう", "将3名Lv.45或以上的支援偶像编入队伍"),
            ("サポートアイドル2人をLv.30以上にしよう", "将2名支援偶像升至Lv.30或以上"),
            ("Aランク以上のフェスアイドルを5人誕生させよう", "育成5名A级或以上的Fes偶像"),
            ("ファン数を累計1,000,000人以上獲得しよう", "累计获得至少1,000,000名粉丝"),
            ("ファンを累計で35,000人獲得しよう", "累计获得35,000名粉丝"),
            ("いずれかのステータスが500以上のフェスアイドルを2人誕生させよう", "育成2名任一属性达到500或以上的Fes偶像"),
            ("W.I.N.G.決勝に3回進出しよう", "W.I.N.G.晋级决赛3次"),
            ("シーズン2開催の特別オーディション「試験」に3回合格しよう", "通过第2赛季的特别试镜「試験」3次"),
            ("グレード4以上のグレードフェスに参加して、2位に7回なろう", "段位4以上的Fes排位取得第2名达7次"),
            ("ランクA以上のフェスリハーサルに参加して、3位以上に5回なろう", "A级以上的Fes彩排取得前3名达5次"),
            ("グレードLv.5に昇格しよう", "晋升至段位5"),
            ("ステージ勝利数が10以上", "舞台获胜至少10次"),
            ("フェスで「完全掌握」を2回達成しよう", "Fes达成「完全掌握」2次"),
        ):
            with self.subTest(source=source):
                self.assertEqual(mission_text(source), expected)
        for unknown in ("営業を?回完了しよう", "フェスで「未確認」を2回達成しよう",
                        "ファン数を累計1,00人以上獲得しよう", "シーズン2を3回クリアしよう追加条件"):
            self.assertIsNone(mission_text(unknown))

    def test_mission_name_lookup_does_not_swallow_the_objective(self):
        with patch("agent.core.immersive_missions.local_terms", return_value={"櫻木真乃": "樱木真乃"}):
            self.assertEqual(mission_text("櫻木真乃の信頼度を5以上にしよう"), "将樱木真乃的信赖度提升至5或以上")
            self.assertEqual(mission_text("櫻木真乃をセンターに編成して、グレード4以上のフェスに6回参加しよう"),
                             "将樱木真乃设为中心，参加6次段位4或以上的Fes")

    def test_task_description_on_unseen_screen_and_wrapped_mission_row(self):
        image = Image.new("RGB", CANVAS, "white")
        word = "難易度4以上のアイデアノートを12回コンプリートしよう"
        box = (392, 144, 520, 24)
        self.assertEqual([l.text for l in fixed_labels([(box, word)], image)], ["完成12次难度4或以上的灵感笔记"])
        split = [((392, 144, 341, 24), word[:15]), ((392, 173, 286, 24), word[15:])]
        labels = fixed_labels(MISSION_LAYOUT + split, image)
        self.assertEqual("".join(l.text for l in labels if l.box[0] == 392), "完成12次难度4或以上的灵感笔记")

    def test_unseen_single_label_and_variable_sentences_without_external_tables(self):
        image = Image.new("RGB", CANVAS, "white")
        with patch("agent.core.immersive_fallback.local_terms", return_value={}):
            for source, expected in (
                ("サウンド設定", "声音设置"), ("あと2日3時間5分", "剩2天3小时5分"),
                ("所持数:1,234個", "持有数量1,234个"), ("達成度3/10", "进度3/10"),
                ("フェスについて", "关于Fes"), ("ユニット12", "队伍12"),
                ("アイドルを2人まで選択してください。", "最多选择2人偶像。"),
            ):
                with self.subTest(source=source):
                    scene, labels = labelled_scene([((242, 274, 365, 27), source)], image)
                    self.assertEqual(scene, "shared_ui")
                    self.assertEqual([l.text for l in labels], [expected])
            for source in ("NEW!", "所持数:1,23個", "未知の内容を選択してください。", "達成度3/"):
                self.assertEqual(fixed_labels([((242, 274, 365, 27), source)], image), [])

    def test_unseen_join_checks_alignment_and_uses_whole_translation(self):
        image = Image.new("RGB", CANVAS, "white")
        first = ((200, 202, 230, 26), "時間をおいてもう")
        second = ((201, 233, 262, 25), "一度お試しください。")
        with patch("agent.core.immersive_fallback.local_terms", return_value={}):
            joined = fixed_labels([second, first], image)
            self.assertEqual("".join(l.text for l in joined), "请稍后再试。")
            self.assertEqual([l.box for l in joined], [first[0], second[0]])
            self.assertEqual(fixed_labels([first, ((601, 232, 227, 25), second[1])], image), [])
            inline = fixed_labels([((170, 316, 95, 25), "について"), ((95, 318, 73, 25), "フェス")], image)
            self.assertEqual([l.text for l in inline], ["关于Fes"])

    def test_dialog_scenes_translate_shared_words_only_on_lit_text(self):
        from agent.core.immersive_fallback import fallback_labels
        image = Image.new("RGB", CANVAS, "#666666")
        ImageDraw.Draw(image).rectangle((400, 300, 700, 360), fill="white")
        lit, dimmed = ((420, 316, 64, 24), "閉じる"), ((60, 316, 64, 24), "閉じる")
        with patch("agent.core.immersive_fallback.local_terms", return_value={}):
            self.assertEqual(len(list(fallback_labels([lit, dimmed], image, "idol_list"))), 2)
            self.assertEqual([l.box for l in fallback_labels([lit, dimmed], image, "shop_confirm", True)], [lit[0]])

    def test_unseen_dialog_only_repaints_visible_foreground(self):
        image = Image.new("RGB", CANVAS, "#666666")
        ImageDraw.Draw(image).rectangle((360, 210, 920, 510), fill="white")
        readings = [((42, 21, 145, 28), "サウンド設定"), ((550, 442, 119, 25), "閉じる")]
        self.assertEqual([l.text for l in fixed_labels(readings, image)], ["关闭"])
        self.assertEqual(fixed_labels([((64, 29, 125, 27), "お知らせ"), readings[-1]], image), [])

    def test_optional_tables_skip_conflicts_templates_and_changed_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "labels.csv").write_text(
                "id,text,trans\n1,試験台,测试台\n2,試験台,试验台\n3,第２章,第2章介绍\n"
                "4,第3章,第4章介绍\n5,NEW,新增\n6,スキル%{num},技能%{num}\n"
                "7,おはよう\\nまた明日,早上好\\n明天见\n", encoding="utf-8-sig")
            terms = local_terms(directory)
            self.assertEqual(terms, {"第2章": "第2章介绍", "おはよう": "早上好", "また明日": "明天见"})
            with patch("agent.core.immersive_fallback.local_terms", return_value=terms):
                result = fixed_labels([((159, 292, 98, 26), "第2章"), ((205, 614, 103, 32), "戻る")],
                                      Image.new("RGB", CANVAS, "white"))
                self.assertEqual([label.text for label in result], ["第2章介绍", "返回"])

    def test_unseen_ui_matches_whole_labels_without_english_or_duplicates(self):
        image = Image.new("RGB", CANVAS, "white")
        scene, result = labelled_scene([
            ((155, 250, 121, 27), "並べ替え"), ((320, 250, 130, 29), "フィルター"),
            ((321, 251, 126, 27), "フィルター"), ((680, 254, 76, 29), "NEW"),
            ((160, 420, 316, 29), "未登録のフィルターです"),
        ], image)
        self.assertEqual(scene, "shared_ui")
        self.assertEqual([l.text for l in result], ["排序", "筛选"])

    def test_help_index_and_article_without_mode_specific_layout(self):
        image = Image.new("RGB", CANVAS, "white")
        index = [((46, 17, 86, 38), "ヘルプ"), ((296, 222, 264, 37), "プロデュースの流れ"),
                 ((325, 127, 355, 39), "プロデュース(W.I.N.G.)")]
        article = [((94, 46, 192, 28), "オーディション"), ((116, 186, 202, 28), "オーディションに合格"),
                   ((597, 604, 88, 39), "閉じる")]
        self.assertEqual({l.text for l in fixed_labels(index, image)}, {"帮助", "育成流程", "育成（W.I.N.G.）"})
        self.assertEqual({l.text for l in fixed_labels(article, image)}, {"试镜", "通过试镜", "关闭"})

    def test_announcement_navigation_leaves_rotating_artwork_untouched(self):
        readings = [
            ((48, 19, 106, 32), "お知らせ"), ((33, 111, 135, 33), "トピックス"),
            ((37, 211, 128, 39), "開催情報"), ((640, 112, 184, 26), "開催中のトピックス"),
            ((266, 300, 271, 22), "開催期間12/12~12/14 23:59(予定)"),
            ((501, 500, 127, 30), "イベント"), ((404, 240, 175, 43), "お知らせ"),
        ]
        scene, result = labelled_scene(readings, Image.new("RGB", CANVAS, "white"))
        self.assertEqual(scene, "announcements")
        self.assertEqual({l.text for l in result}, {"公告", "资讯", "活动资讯", "正在进行的活动"})
        self.assertTrue(all(l.box[0] < 196 or l.box[1] + l.box[3] < 154 for l in result))

    def test_event_receipt_takes_priority_over_event_progress(self):
        readings = [
            ((410, 150, 298, 28), "ミッション達成累積報酬"),
            ((381, 236, 512, 27), "以下のアイテムがプレゼントB0Xに送られました"),
            ((508, 356, 324, 22), "ゴールドトレーニングチケットx12"), ((608, 498, 62, 42), "OK"),
            ((68, 353, 138, 22), "イベントコミュ"), ((1117, 624, 128, 33), "プロデュース"),
            ((882, 382, 256, 26), "達成数に応じて報酬GET"),
        ]
        scene, result = labelled_scene(readings, Image.new("RGB", CANVAS, "white"))
        self.assertEqual(scene, "event_receipt")
        self.assertEqual({l.text for l in result}, {"累计完成任务奖励", "以下道具已送至礼物箱", "金级训练券 ×12"})

    def test_worker_reuses_layout_but_reads_again_when_label_pixels_change(self):
        def png(frame):
            buffer = io.BytesIO()
            frame.save(buffer, format="PNG")
            return buffer.getvalue()

        frame = Image.new("RGB", CANVAS, "white")
        first = png(frame)
        frame.putpixel((427, 538), (20, 30, 40))  # Moving portrait outside the home labels.
        animated = png(frame)
        ImageDraw.Draw(frame).rectangle((50, 120, 53, 121), fill=(20, 30, 40))  # The home shortcut is part of the observed layout.
        changed = png(frame)
        worker = TranslationWorker(None, FONTS)
        with patch("immersive_translation_worker.recognize_lines", return_value=[]) as recognize, \
             patch("immersive_translation_worker.labelled_scene", return_value=("home", [])):
            initial = worker.translate(first)
            self.assertIs(worker.translate(animated), initial)
            self.assertIs(worker.translate(first), initial)
            self.assertEqual(recognize.call_count, 1)
            self.assertIsNot(worker.translate(changed), initial)
            self.assertEqual(recognize.call_count, 2)

    def test_only_changed_parts_of_the_screen_are_read_again(self):
        lines = [((100, 100 + 40 * i, 200, 24), f"line {i}") for i in range(12)]
        before = Image.new("RGB", CANVAS, "white")
        after = before.copy()
        ImageDraw.Draw(after).rectangle((290, 105, 320, 120), fill="black")
        a, b = np.asarray(before), np.asarray(after)
        self.assertEqual(changed_rects(a, a, lines), [])
        rects = changed_rects(a, b, lines)
        self.assertEqual(len(rects), 1)
        self.assertLessEqual(rects[0][0], 100)          # the touched line is inside whole, not cut
        self.assertGreaterEqual(rects[0][2], 321)
        self.assertIsNone(changed_rects(a, np.zeros_like(a), lines))

        worker = TranslationWorker(None, FONTS)
        with patch("immersive_translation_worker.recognize_lines") as recognize:
            recognize.return_value = lines
            self.assertEqual(worker.read(before), lines)
            recognize.return_value = [((100, 100, 200, 24), "new")]
            second = worker.read(after)
            self.assertEqual(recognize.call_args.args[2], rects)
            self.assertEqual([text for _, text in second], ["new"] + [f"line {i}" for i in range(1, 12)])
            # A smaller reading that misses a line whose own pixels did not change does not drop it.
            again = after.copy()
            ImageDraw.Draw(again).rectangle((310, 145, 330, 160), fill="black")
            recognize.return_value = []
            self.assertEqual(worker.read(again), second)
            self.assertEqual(worker.read(again), second)
            self.assertEqual(recognize.call_count, 3)

    def test_start_caption_requires_the_start_screen_corner_marker(self):
        frame = Image.new("RGB", CANVAS, "white")
        start = ((466, 607, 340, 40), "TOUCH TO START")
        copyright = ((581, 680, 681, 30), "©Bandai Namco Entertainment Inc.")
        self.assertEqual(fixed_labels([start], frame), [])
        self.assertEqual([label.text for label in fixed_labels([start, copyright], frame)], ["点击开始"])

    def test_shop_translates_fields_only_with_the_shop_layout(self):
        frame = Image.new("RGB", CANVAS, "white")
        navigation = [
            ((50, 22, 112, 27), "ショップ"), ((45, 93, 100, 28), "プレミアム"),
            ((477, 95, 67, 29), "マニー"),
        ]
        fields = [((61, 511, 89, 25), "交換上限/日"), ((214, 511, 30, 27), "1/1"), ((561, 570, 84, 20), "5,000")]
        self.assertEqual(fixed_labels(fields, frame), [])
        labels = fixed_labels(navigation + fields, frame)
        self.assertIn("每日限兑", [label.text for label in labels])
        self.assertFalse({fields[1][0], fields[2][0]} & {label.box for label in labels})

    def test_catalog_covers_the_reviewed_daily_and_weekly_missions(self):
        image = Image.new("RGB", CANVAS, "white")
        for title in (*DAILY_TITLES, *WEEKLY_TITLES):
            with self.subTest(title=title):
                box = (391, 142, 355, 24)
                result = fixed_labels(MISSION_LAYOUT + [(box, title)], image)
                self.assertEqual(sum(label.box == box for label in result), 1)

    def test_counts_come_from_the_received_text_and_progress_is_preserved(self):
        labels = MISSION_LAYOUT + [
            ((390, 140, 355, 25), "フェスアイドルを3人誕生させよう"),
            ((871, 202, 120, 24), "あと3日6時間"),
            ((410, 198, 62, 22), "達成度"),
            ((603, 199, 35, 22), "2/3"),
            ((390, 276, 320, 24), "フェスを50回プレイしよう"),
            ((390, 421, 320, 24), "新しい遊び方を試そう"),
        ]
        translated = {label.text for label in fixed_labels(labels, Image.new("RGB", CANVAS, "white"))}
        self.assertEqual(translated, {"任务", "日常", "周常", "育成3名Fes偶像", "参加50次Fes", "剩3天6小时", "进度"})

    def test_bulk_confirmation_translates_the_foreground_without_the_shaded_list(self):
        image = Image.new("RGB", CANVAS, "#777777")
        readings = MISSION_LAYOUT + [
            ((409, 218, 348, 26), "ミッション報酬ー括受け取り"),
            ((469, 305, 340, 27), "ミッション報酬を新しいものから"),
            ((501, 332, 264, 26), "100件まで受け取ります。"),
            ((548, 358, 178, 27), "よろしいですか?"),
            ((470, 436, 136, 33), "キャンセル"),
            ((708, 432, 62, 41), "OK"),
            ((390, 522, 247, 26), "ゲームにログインしよう"),
        ]
        self.assertEqual({label.text for label in fixed_labels(readings, image)}, {
            "批量领取任务奖励", "从最新的任务奖励开始", "最多领取100项。", "确认领取吗？", "取消",
        })

    def test_stage_hand_keeps_multiplier_and_translates_hand(self):
        readings = [((33, 3, 112, 32), "レッスン"), ((1001, 477, 61, 25), "テクニック"),
                    ((1160, 477, 60, 25), "センス"), ((1029, 430, 113, 35), "フルハウス"),
                    ((220, 631, 110, 32), "ゾーン1.5倍"), ((50, 541, 62, 30), "NEW")]
        scene, result = labelled_scene(readings, Image.new("RGB", CANVAS, "white"))
        self.assertEqual(scene, "stage283_hand")
        self.assertEqual({l.text for l in result}, {"课程", "技巧", "感性", "葫芦", "Zone×1.5"})

    def test_english_mission_stamp_stays_native(self):
        image = Image.new("RGB", CANVAS, "white")
        draw = ImageDraw.Draw(image)
        draw.ellipse((1071, 391, 1178, 498), outline=(252, 79, 63), width=6)
        draw.rectangle((1051, 240, 1198, 315), fill=(252, 79, 157))
        result = fixed_labels(MISSION_LAYOUT, image)
        self.assertEqual([label.text for label in result], ["任务", "日常", "周常"])
        self.assertEqual(fixed_labels([], image), [])

    def test_error_dialog_uses_the_digits_and_reference_from_the_frame(self):
        image = Image.new("RGB", CANVAS, "white")
        readings = [
            ((406, 138, 87, 35), "エラー"), ((464, 514, 152, 32), "お問い合わせ"),
            ((674, 514, 134, 33), "タイトルへ"), ((528, 435, 221, 26), "エラーコード:1012"),
            ((404, 403, 470, 33), "お問い合わせID: sample-reference-01"),
        ]
        scene, translated = labelled_scene(readings, image)
        self.assertEqual(scene, "game_error")
        self.assertIn("错误代码：1012", [label.text for label in translated])
        self.assertIn("咨询编号：sample-reference-01", [label.text for label in translated])
        self.assertEqual(fixed_labels(readings[-2:], image), [])

    def test_menu_on_the_home_screen_uses_the_foreground_layout(self):
        image = Image.new("RGB", CANVAS, "white")
        readings = [
            ((28, 109, 65, 24), "お知らせ"), ((26, 430, 64, 23), "ミッション"),
            ((779, 667, 51, 29), "営業"), ((998, 640, 118, 29), "プロデュース"),
            ((189, 68, 138, 31), "メニュー"), ((562, 595, 165, 34), "閉じる"),
            ((265, 168, 133, 30), "アイテム一覧"), ((517, 172, 123, 32), "アルバム"),
        ]
        scene, translated = labelled_scene(readings, image)
        self.assertEqual(scene, "game_menu")
        self.assertEqual({label.text for label in translated}, {"菜单", "关闭", "道具一览", "相册"})

    def test_task_terms_and_button_outside_confirmed_layout_stay_original(self):
        readings = [((390, 140, 247, 26), "ゲームにログインしよう"), ((1065, 143, 123, 36), "受け取る")]
        image = Image.new("RGB", CANVAS, "white")
        self.assertEqual(fixed_labels(readings, image), [])
        self.assertEqual(fixed_labels(MISSION_LAYOUT + readings, Image.new("RGB", CANVAS, "#777777")), [])
        result = fixed_labels(MISSION_LAYOUT + [((280, 662, 240, 24), "ゲームにログインしよう")], image)
        self.assertNotIn("登录游戏", [label.text for label in result])

    def test_report_keeps_the_same_labels_across_animated_heading_variants(self):
        image = Image.new("RGB", CANVAS, "white")
        body = [
            ((696, 129, 125, 36), "総獲得Exp"), ((697, 180, 191, 27), "総獲得ファン人数"),
            ((445, 624, 389, 68), "Touch to Next"), ((1026, 177, 160, 33), "237,500人"),
        ]
        for heading in ("WORK REPORT", "WORK-REPORT"):
            scene, result = labelled_scene([((388, 11, 497, 68), heading)] + body, image)
            self.assertEqual(scene, "business_report")
            self.assertEqual({label.text for label in result}, {"获得总经验", "增加粉丝总数", "点击继续"})
        self.assertEqual(fixed_labels(body, image), [])

    def test_training_filter_needs_no_unobstructed_background_title(self):
        image = Image.new("RGB", CANVAS, "#777777")
        readings = [
            ((46, 17, 75, 37), "トレー"), ((190, 42, 119, 37), "絞り込み"),
            ((836, 46, 153, 26), "該当するアイドル"), ((192, 105, 165, 28), "サポートスキル"),
            ((394, 607, 135, 33), "キャンセル"), ((780, 600, 77, 45), "決定"),
        ]
        scene, result = labelled_scene(readings, image)
        self.assertEqual(scene, "idol_filter")
        self.assertIn("支援技能", [label.text for label in result])
        self.assertEqual(fixed_labels(readings[:-2], image), [])

    def test_match_help_has_priority_over_the_shaded_lobby(self):
        image = Image.new("RGB", CANVAS, "#777777")
        readings = [
            ((49, 18, 158, 36), "マッチライブ"), ((190, 86, 263, 29), "スキップについて"),
            ((593, 576, 101, 32), "閉じる"), ((65, 31, 128, 29), "獲得報酬"),
            ((244, 166, 675, 26), "各ステージのミッションを全てクリアするとスキップが可能になります"),
        ]
        scene, result = labelled_scene(readings, image)
        self.assertEqual(scene, "match_help")
        self.assertEqual({label.text for label in result}, {"跳过关卡", "关闭", "完成关卡内的全部任务后，即可跳过该关卡"})
        self.assertEqual(fixed_labels(readings[1:], image), [])

    def test_receipt_renders_only_its_foreground_and_keeps_quantity(self):
        image = Image.new("RGB", CANVAS, "#777777")
        readings = MISSION_LAYOUT + [
            ((412, 133, 341, 31), "ミッション報酬一括受け取り"),
            ((495, 214, 286, 24), "以下の報酬を受け取りました"),
            ((532, 348, 218, 26), "トレーニングチケット ×2"),
            ((1065, 274, 123, 32), "受け取る"),
        ]
        self.assertEqual([label.text for label in fixed_labels(readings, image)], [
            "批量领取任务奖励", "已领取以下奖励", "训练券 ×2",
        ])

    def test_home_localizes_navigation_without_touching_dialogue(self):
        readings = [
            ((30, 111, 64, 24), "お知らせ"), ((27, 430, 64, 23), "ミッション"),
            ((779, 668, 53, 27), "営業"), ((998, 640, 119, 33), "プロデュース"),
            ((22, 498, 82, 23), "お知らせ"), ((28, 219, 68, 24), "NEW!!"),
        ]
        image = Image.new("RGB", CANVAS, "white")
        self.assertEqual([label.text for label in fixed_labels(readings, image)], ["公告", "任务", "营业", "育成"])

    @unittest.skipUnless((FONTS / "msyh.ttc").exists() and (FONTS / "YuGothB.ttc").exists(), "需要 Windows 中日文字体")
    def test_worker_replaces_a_mission_row_without_erasing_its_neighbours(self):
        frame = Image.new("RGB", CANVAS, "#f5f3f6")
        draw = ImageDraw.Draw(frame)
        font = ImageFont.truetype(str(FONTS / "YuGothB.ttc"), 27)
        title = "フェスアイドルを３人誕生させよう"
        draw.text((390, 132), title, font=font, fill="#393044")
        left, top, right, bottom = draw.textbbox((390, 132), title, font=font)
        box = (left, top, right - left, bottom - top)
        encoded = io.BytesIO()
        frame.save(encoded, format="PNG")

        class Ocr:
            def recognize(self, field, data):
                return {"results": [
                    *({"text": text, "box": roi, "score": 0.98} for roi, text in MISSION_LAYOUT),
                    {"text": title, "box": box, "score": 0.98},
                    {"text": "受け取る", "box": (1051, 138, 121, 37), "score": 0.24},
                ]}

        [patch_data] = process_frame(encoded.getvalue(), Ocr(), FONTS)["patches"]
        with Image.open(io.BytesIO(base64.b64decode(patch_data["png"]))) as overlay:
            self.assertEqual(overlay.size, (patch_data["width"], patch_data["height"]))
            self.assertEqual(overlay.getchannel("A").getextrema(), (0, 255))
            combined = frame.convert("RGBA")
            combined.alpha_composite(overlay, (patch_data["x"], patch_data["y"]))
        self.assertEqual(combined.getpixel((345, top)), frame.convert("RGBA").getpixel((345, top)))
        original_tail = frame.crop((right - 20, top, right, bottom))
        result_tail = combined.crop((right - 20, top, right, bottom)).convert("RGB")
        self.assertLess(min(original_tail.getchannel("G").getextrema()), 100)
        self.assertGreater(min(result_tail.getchannel("G").getextrema()), 200)

    def test_uninformative_region_stays_visible(self):
        frame = Image.new("RGB", (70, 50), "#aaccdd")
        self.assertIsNone(render_patch(frame, (15, 10, 36, 22), "确认", FONTS))

    @unittest.skipUnless((FONTS / "msyhbd.ttc").exists() and (FONTS / "YuGothB.ttc").exists(), "需要 Windows 中日文字体")
    def test_outlined_button_erases_the_old_glyph_outline(self):
        background = (245, 93, 168)
        frame = Image.new("RGB", (240, 75), background)
        draw = ImageDraw.Draw(frame)
        font = ImageFont.truetype(str(FONTS / "YuGothB.ttc"), 26)
        text = "受け取る"
        draw.text((63, 20), text, font=font, fill="white", stroke_width=2, stroke_fill="#a50d54")
        left, top, right, bottom = draw.textbbox((63, 20), text, font=font, stroke_width=2)
        bounds, overlay = render_patch(frame, (left, top, right - left, bottom - top), "领取", FONTS, control="action")
        combined = frame.convert("RGBA")
        combined.alpha_composite(overlay, bounds[:2])
        tail = combined.crop((right - 20, top, right, bottom)).convert("RGB")
        self.assertTrue(all(max(abs(actual - target) for actual, target in zip(pixel, background)) <= 8
                            for pixel in tail.get_flattened_data()))

    def test_stage283_lobby_and_practice_terms_render_after_latest_expansion(self):
        image = Image.new("RGB", CANVAS, "white")
        with patch("agent.core.immersive_fallback.local_terms", return_value={}):
            labels = fixed_labels([
                ((100, 100, 180, 26), "フォトカード削除"),
                ((100, 140, 260, 26), "自主練を終了してよろしいですか?"),
                ((100, 180, 140, 26), "スキルゲージ"),
                ((100, 220, 200, 26), "メジャーアイドル"),
            ], image)
        self.assertEqual([l.text for l in labels], ["移除照片卡", "确定结束自主练习吗？", "技能槽", "一线偶像"])

    def test_newly_connected_scenes_route_to_fallback_with_guards(self):
        white = Image.new("RGB", CANVAS, "white")
        dimmed = Image.new("RGB", CANVAS, "#777777")
        with patch("agent.core.immersive_fallback.local_terms", return_value={}):
            # training_list routes card names through skill_text/fallback.
            scene, labels = labelled_scene([
                ((50, 20, 220, 32), "トレーニングアイドル選択"),
                ((580, 105, 110, 32), "絞り込み"),
                ((820, 105, 120, 32), "デフォルト"),
                ((300, 310, 240, 28), "【GAP】緋田美琴"),
            ], white)
            self.assertEqual(scene, "training_list")
            self.assertIn("【GAP】绯田美琴", [l.text for l in labels])

            # stage283_debut routes variable fallback labels on debut result.
            scene, labels = labelled_scene([
                ((1020, 120, 80, 30), "実績"),
                ((1060, 625, 140, 30), "ステージアイドル"),
                ((1120, 665, 80, 30), "誕生"),
                ((120, 500, 180, 30), "メジャーアイドル"),
            ], white)
            self.assertEqual(scene, "stage283_debut")
            self.assertIn("一线偶像", [l.text for l in labels])

            # stage283_insight clips outside the modal box (320, 155, 960, 535).
            scene, labels = labelled_scene([
                ((520, 180, 180, 36), "心得詳細"),
                ((590, 460, 100, 36), "閉じる"),
                ((420, 310, 280, 26), "ナンバーカード得点時、テクニック+40"),
                ((60, 650, 160, 26), "メジャーアイドル"),
            ], dimmed)
            self.assertEqual(scene, "stage283_insight")
            texts = [l.text for l in labels]
            self.assertIn("数字牌得分时，技巧+40", texts)
            self.assertNotIn("一线偶像", texts)

            # knowhow_filter translates lit foreground text and skips dimmed background rows.
            scene, labels = labelled_scene([
                ((200, 40, 120, 32), "絞り込み"),
                ((820, 40, 210, 32), "該当するノウハウブック"),
                ((400, 600, 120, 32), "キャンセル"),
                ((780, 600, 90, 32), "決定"),
                ((260, 300, 240, 26), "パーフェクトリィ(G.R.A.D.)"),
            ], dimmed)
            self.assertEqual(scene, "knowhow_filter")
            self.assertNotIn("完美主义(G.R.A.D.)", [l.text for l in labels])

            # match_skip routes lit fallback labels when header band is bright.
            scene, labels = labelled_scene([
                ((100, 50, 120, 32), "スキップ"),
                ((1020, 130, 110, 32), "絞り込み"),
                ((1050, 585, 140, 32), "参加権消費数"),
                ((750, 590, 150, 32), "スキップする"),
                ((420, 605, 130, 32), "キャンセル"),
                ((300, 300, 180, 26), "メジャーアイドル"),
            ], white)
            self.assertEqual(scene, "match_skip")
            self.assertIn("一线偶像", [l.text for l in labels])

    def test_stage283_effect_lines_from_the_2026_12_18_run(self):
        from agent.core.immersive_fallback import normalize_ocr_typos
        from agent.core.immersive_stage_effects import stage_effect_text
        for source, expected in (
            ("霧子と美琴が同じポジションとして扱われる", "雾子与美琴视为同一位置"),
            ("確定した役に全てのポジションを含む時、センス×1.8", "确定的牌型包含所有位置时，感性×1.8"),
            ("確定したフォトカードが3枚以下の場合、センス×1.5", "确定的照片卡不超过3张时，感性×1.5"),
            ("4/A/2得点時、センス+4、テクニック+12", "4/A/2得分时，感性+4，技巧+12"),
            ("レッスン・ステージ開始時、☆の心得を2つ習得する(空きが必要", "课程或舞台开始时，学习2个☆心得（需有空位）"),
            ("スリーカード・テクニック+16", "三条　技巧+16"),
            ("スリーカードテクニック+16", "三条　技巧+16"),
            (normalize_ocr_typos("発動時、变更回数+1"), "发动时，换牌次数+1"),
        ):
            self.assertEqual(stage_effect_text(source), expected)
        terms = local_terms()
        self.assertEqual(terms["効果詳細"], "效果详情")
        self.assertEqual(terms["四位ー体パフォーマンス"], "四位一体的表演")

    def _assert_stage_rules(self, cases):
        import unicodedata
        from agent.core.immersive_fallback import normalize_ocr_typos
        from agent.core.immersive_stage_effects import stage_effect_text
        for source, expected in cases:
            word = normalize_ocr_typos("".join(unicodedata.normalize("NFKC", source).split()))
            self.assertEqual(stage_effect_text(word), expected, source)

    def test_stage283_stage_effect_counts(self):
        self._assert_stage_rules((
            ("確定回数-1", "确定次数-1"), ("確定回数ー1", "确定次数-1"),
            ("変更回数が0でスタートする", "换牌次数从0开始"),
            ("確定できる枚数-1", "可确定的张数-1"), ("初期手札数-1", "初始手牌数-1"),
            ("毎ターン引くフォトカードは3枚になる", "每回合只抽3张照片卡"),
            ("アクティブステージスキルが2回までしか使用できない", "主动舞台技能最多只能使用2次"),
        ))

    def test_stage283_stage_effect_debuffs(self):
        self._assert_stage_rules((
            ("すべてのステラを含むフォトカードにデバフがかかる", "所有包含Stella的照片卡受到减益"),
            ("すべての円香を含むフォトカードにデバフがかかる", "所有包含圆香的照片卡受到减益"),
            ("すべてのノヴァのフォトカードにデバフがかかる", "所有包含Nova的照片卡受到减益"),
            ("すベてのアルファベットカードにデバフがかかる", "所有字母牌受到减益"),
            ("ノヴァから得られるテクニックが減少していく", "包含Nova的照片卡提供的技巧逐回合减少"),
            ("ターン毎にすべてのソールを含むフォトカードから得られるテクニックが減少していく",
             "包含Sol的照片卡提供的技巧逐回合减少"),
        ))
        # An unknown name keeps the Japanese line.
        self._assert_stage_rules((("すべての田中のフォトカードにデバフがかかる", None),))

    def test_stage283_stage_effect_face_down_cards(self):
        self._assert_stage_rules((
            ("最初の手札が、裏向きで配られる", "初始手牌背面朝上发放"),
            ("すべてのアルファベットカードが裏向きで配られる", "所有字母牌背面朝上发放"),
            ("フォトカードの補充時、裏向きで配られる（変更、スキルによる追加は対象外）",
             "补充的照片卡背面朝上发放（换牌和技能追加的除外）"),
            ("新たに引くフォトカードは、すべて裏向きになる", "新抽到的照片卡全部背面朝上"),
            ("すべての心得を裏返して、シャッフルする", "所有心得翻面并打乱顺序"),
        ))

    def test_stage283_stage_effect_hand_and_confirm_limits(self):
        self._assert_stage_rules((
            ("20枚のフォトカードを手札にし、それ以降フォトライブラリーから引くことはできない",
             "开局手牌为20张照片卡，之后不能再从照片库抽牌"),
            ("20枚のカードを手札にし、それ以降フォトカードをフォトライブラリーから引くことはできない",
             "开局手牌为20张照片卡，之后不能再从照片库抽牌"),
            ("5枚のフォトカードを確定しなければ、パフォーマンスptには反映されません", "必须确定5张照片卡才能计入表现分"),
            ("選んだフォトカードの合計ランクが30以下でないと確定できない", "所选照片卡点数合计须在30以下才能确定"),
            ("このレッスン・ステージでは、1種類の役しか得点されない", "本场只有1种牌型能得分"),
            ("手札からランダムにフォトカードが1枚、強制的に選ばれる", "随机强制选中1张手牌"),
            ("選んだフォトカードと同ランクのフォトカードが強制的に選択される", "同点数的照片卡会被一并强制选中"),
            ("毎ターンランダムに1枚のフォトカードが選択できなくなる", "每回合随机1张照片卡无法选择"),
            ("確定した時、手札からランダムなフォトカードを2枚使用済みにする", "确定时，随机2张手牌变为已使用"),
            ("確定時、フォトライブラリーからランダムで2枚使用済みにされる", "确定时，照片库中随机2张变为已使用"),
        ))

    def test_stage283_stage_effect_draws_order_and_scoring(self):
        self._assert_stage_rules((
            ("引くフォトカードが可能な限り別々のポジションになる", "抽到的照片卡尽量分属不同位置"),
            ("引くフォトカードが可能な限り別々のランクになる", "抽到的照片卡尽量点数各不相同"),
            ("手札や心得の順番を入れ替えることができない", "手牌和心得无法调整顺序"),
            ("毎ターンメンタルダメージが30発生する", "每回合受到30点精神伤害"),
            ("2ターン目以降の各ターン、1枚の心得の効果が無効になる", "第2回合起，每回合有1个心得的效果失效"),
            ("パフォーマンスptの計算に使用される基礎能力はVo、Da、Viの平均値になる",
             "表现分改按Vo、Da、Vi的平均值计算基础能力"),
            ("確定時、センス+9", "确定时，感性+9"),
        ))

    def test_stage283_board_effect_wrapped_on_two_lines_reads_as_one_sentence(self):
        # 2026-12-18 recording t=992: the effect box wraps; each line alone is not a sentence.
        board = [((65, 13, 184, 41), "ゲームTOP"), ((84, 92, 78, 28), "シーズン"),
                 ((264, 403, 125, 24), "ステージ効果"), ((270, 468, 34, 20), "+20"),
                 ((345, 434, 460, 26), "20枚のフォトカードを手札にし、それ以降フォ"),
                 ((348, 461, 384, 23), "トライブラリーから引くことはできない")]
        scene, result = labelled_scene(board, Image.new("RGB", CANVAS, "white"))
        self.assertEqual(scene, "stage283_schedule")
        lines = [l for l in result if l.control == "help_line"]
        self.assertEqual([l.box for l in lines], [(345, 434, 460, 26), (348, 461, 384, 23)])
        self.assertEqual("".join(l.text for l in lines), "开局手牌为20张照片卡，之后不能再从照片库抽牌")
        self.assertTrue(lines[0].text.endswith("，"), lines[0].text)
        board[4:] = [((344, 447, 274, 26), "確定回数ー1")]
        scene, result = labelled_scene(board, Image.new("RGB", CANVAS, "white"))
        self.assertIn("确定次数-1", [l.text for l in result])

    def test_stage283_ocr_variants_from_the_2026_12_18_recording(self):
        from agent.core.immersive_fallback import normalize_ocr_typos
        for source, expected in (
            ("十テクニソク", "+テクニック"), ("ナデクニック", "+テクニック"), ("キテクニリク", "+テクニック"),
            ("デクニック", "テクニック"), ("ラクニック", "テクニック"), ("ナセンス", "+センス"),
            ("ン未使用", "ゾーン未使用"), ("ソゾーン未使用", "ゾーン未使用"), ("ゾーン未便用", "ゾーン未使用"),
            ("ソーン1.5倍", "ゾーン1.5倍"), ("スライドで駅番を変更", "スライドで順番を変更"),
            ("目槽まであと", "目標まであと"), ("特雅", "特殊"), ("手礼数", "手札数"),
            ("补正値", "補正値"), ("捕正值", "補正値"), ("决定", "決定"), ("リOード", "リロード"),
            ("追加ボーナ十ス", "追加ボーナス"), ("ユ二ニット詳細", "ユニット詳細"),
            # 2026-12-18 second pass over the recording.
            ("十テクニッグ", "+テクニック"), ("ナテクエック", "+テクニック"), ("十テクニ9ク", "+テクニック"),
            ("7ニック", "テクニック"), ("一ン未使用", "ゾーン未使用"), ("ゾーン1,5倍", "ゾーン1.5倍"),
            ("フオ", "フォト"), ("フォ", "フォト"), ("283ステー", "283ステージ"), ("発動時、メンタル50回覆", "発動時、メンタル50回復"),
            ("手礼数", "手札数"), ("ソゾーン未使用", "ゾーン未使用"), ("スライドで番を変更", "スライドで順番を変更"),
        ):
            self.assertEqual(normalize_ocr_typos(source), expected, source)
        # Longer lines keep their text; only the listed misreads change.
        self.assertEqual(normalize_ocr_typos("テクニックやセンスを加えるなど心得には様々な種類があります"),
                         "テクニックやセンスを加えるなど心得には様々な種類があります")

    def test_stage283_hand_with_misread_counters_is_still_recognized(self):
        readings = [((33, 3, 112, 32), "ステージ"), ((966, 477, 63, 24), "デクニック"),
                    ((1082, 477, 55, 24), "センス"), ((485, 131, 188, 22), "スライドで駅番を変更"),
                    ((952, 100, 97, 19), "ーン未使用"), ((437, 88, 36, 20), "特雅"),
                    ((532, 86, 54, 23), "十テクニソク"), ((817, 639, 65, 34), "残3")]
        scene, result = labelled_scene(readings, Image.new("RGB", CANVAS, "white"))
        self.assertEqual(scene, "stage283_hand")
        texts = {label.text: label for label in result}
        self.assertTrue({"舞台", "技巧", "感性", "拖动调整顺序", "Zone未使用", "+技巧", "剩"} <= set(texts))
        # Only the small 残 is repainted; the large count keeps its own glyphs.
        x, y, w, h = texts["剩"].box
        self.assertTrue(817 < x and x + w < 850 and y > 650, texts["剩"].box)

    def test_stage283_tags_hands_and_positions_on_other_stage_pages(self):
        board = [((65, 13, 184, 41), "ゲームTOP"), ((84, 92, 78, 28), "シーズン"),
                 ((909, 665, 55, 19), "十テクニク"), ((1041, 664, 53, 20), "ナテクニタク")]
        scene, result = labelled_scene(board, Image.new("RGB", CANVAS, "white"))
        self.assertEqual(scene, "stage283_schedule")
        self.assertEqual([l.text for l in result if l.box[1] > 600], ["+技巧", "+技巧"])
        team = [((64, 21, 153, 27), "ユニット編成"), ((436, 22, 125, 24), "ステージ選択"),
                ((672, 22, 125, 24), "ユニッ卜編成"), ((544, 371, 38, 22), "ル-ナ"), ((546, 574, 32, 21), "ハヴァ")]
        scene, result = labelled_scene(team, Image.new("RGB", CANVAS, "white"))
        self.assertEqual(scene, "stage283_team")
        self.assertTrue({"Luna", "Nova"} <= {l.text for l in result})

    def test_battle_ui_under_the_insight_dialog_keeps_its_vocabulary(self):
        dimmed = Image.new("RGB", CANVAS, "#555555")
        dialog = [((565, 172, 147, 46), "心得詳細"), ((598, 472, 80, 34), "閉じる"),
                  ((485, 300, 360, 26), "確定した役にフラッシュを含む場合")]
        battle = [((34, 3, 115, 34), "ステージ"), ((37, 651, 109, 31), "ポジション"), ((66, 608, 52, 32), "数字"),
                  ((236, 657, 74, 24), "確定する"), ((476, 641, 93, 30), "確定する"), ((722, 641, 95, 30), "変更する"),
                  ((533, 86, 49, 23), "手札数"), ((478, 131, 195, 22), "スライドで番を変更"),
                  ((948, 97, 104, 23), "ソゾーン未使用"), ((218, 631, 114, 32), "ソーン1.5倍"),
                  ((969, 477, 57, 24), "テクニック"), ((1082, 477, 55, 24), "センス"),
                  ((985, 307, 96, 23), "目槽まであと"), ((1212, 284, 41, 25), "累計"),
                  ((1204, 206, 56, 25), "P詳細"), ((741, 86, 53, 23), "十テクニリク")]
        with patch("agent.core.immersive_fallback.local_terms", return_value={}):
            scene, result = labelled_scene(dialog + battle, dimmed)
            texts = {label.text for label in result}
            self.assertEqual(scene, "stage283_insight")
            self.assertTrue({"舞台", "位置", "点数", "确定", "换牌", "手牌数", "拖动调整顺序", "Zone未使用", "Zone×1.5",
                             "技巧", "感性", "距目标还差", "累计", "P详情", "+技巧"} <= texts, texts)
            # The OCR misread +テクニック whole line and the 7ニック fragment are still the same words.
            _, result = labelled_scene(dialog + [((34, 3, 115, 34), "ステージ"), ((986, 477, 40, 25), "7ニック"),
                                                 ((1082, 477, 58, 24), "センス"), ((236, 657, 74, 24), "確定する"),
                                                 ((476, 641, 93, 30), "確定する"), ((722, 641, 95, 30), "変更する")],
                                       dimmed)
            self.assertIn("技巧", {label.text for label in result})
            # Without a battle screen behind it, dialog-external text is still left alone.
            _, result = labelled_scene(dialog + [((60, 650, 160, 26), "確定する"), ((400, 20, 160, 26), "手札数")],
                                       dimmed)
            self.assertNotIn("确定", {label.text for label in result})
            # Every label stays out of the dialog box.
            self.assertTrue(all(not (315 <= l.box[0] + l.box[2] / 2 < 965 and 172 <= l.box[1] + l.box[3] / 2 < 548)
                                for l in labelled_scene(dialog + battle, dimmed)[1] if l.text not in ("心得详情", "关闭")))

    def test_stage283_idol_result_sheet_start_button_and_banner_titles(self):
        white = Image.new("RGB", CANVAS, "white")
        with patch("agent.core.immersive_fallback.local_terms", return_value={}):
            scene, result = labelled_scene([
                ((65, 21, 252, 27), "ステージアイドル誕生"), ((536, 112, 80, 48), "心得"), ((945, 643, 60, 37), "実績"),
                ((1053, 34, 105, 28), "283ステー"), ((697, 557, 225, 30), "発動時、メンタル50回復"),
                ((698, 349, 194, 26), "発動時、变更回数+1"), ((778, 334, 263, 23), "スリーカードを8回確定する"),
            ], white)
            texts = {label.text for label in result}
            self.assertEqual(scene, "stage283_birth")
            self.assertTrue({"舞台偶像诞生", "成就", "283舞台", "发动时，恢复50精神", "发动时，换牌次数+1"} <= texts, texts)
            # 開始 sits under プロデュース on the two-line start button of the confirm dialog.
            scene, result = labelled_scene([
                ((64, 21, 153, 27), "ユニット編成"), ((436, 22, 125, 24), "ステージ選択"), ((672, 22, 125, 24), "ユニット編成"),
                ((673, 492, 149, 33), "プロデュース"), ((718, 517, 60, 36), "開始"),
            ], white)
            self.assertEqual(scene, "stage283_team")
            start = [l for l in result if l.text == "开始育成"]
            self.assertEqual(len(start), 1)
            self.assertTrue(start[0].box[1] <= 492 and start[0].box[1] + start[0].box[3] >= 553)
            self.assertFalse([l for l in result if l.text in ("育成", "开始")])
            # The extra-business title is taller than ordinary text but the renderer can still paint it.
            scene, result = labelled_scene([((428, 101, 437, 64), "追加営業が発生!"), ((440, 560, 180, 36), "見送る"),
                                            ((670, 560, 160, 36), "追加営業へ")], white)
            self.assertIn("触发追加营业！", {label.text for label in result})
            # Animated result banners and stamps stay as drawn.
            _, result = labelled_scene([((298, 230, 679, 242), "レッスン成功"), ((305, 255, 660, 204), "レッスン終了"),
                                        ((662, 74, 198, 166), "终了"), ((398, 38, 48, 20), "フオ")], white)
            self.assertEqual([l.text for l in result], ["照片"])

    def test_card_names_translate_the_idol_only_with_a_known_or_latin_title(self):
        from agent.core.immersive_fallback import fallback_labels
        image = Image.new("RGB", CANVAS, "white")
        ImageDraw.Draw(image).rectangle((700, 500, 900, 560), fill="black")
        readings = [((709, 528, 175, 26), "【GAP】緋田美琴"), ((709, 600, 175, 26), "【あいうえおか】三峰結華")]
        texts = [label.text for label in fallback_labels(readings, image, "stage283_team")]
        self.assertEqual(texts, ["【GAP】绯田美琴"])

    def test_labels_of_one_role_share_a_size_from_the_source_glyphs(self):
        from agent.core.immersive_translation import harmonized_sizes
        from agent.core.immersive_ui_labels import Label
        # 次のランクまで (kana, low box) and 補正値 (kanji, taller box) are the same size in the game.
        readings = [((266, 439, 112, 22), "次のランクまで"), ((537, 439, 55, 24), "補正値"),
                    ((668, 419, 96, 29), "ランダム"), ((1145, 643, 60, 35), "決定"), ((440, 615, 96, 32), "キャンセル"),
                    ((510, 35, 258, 37), "ステージ内容選択")]
        labels = [Label(readings[0][0], "距升阶还差", control="item_title"),
                  Label(readings[1][0], "修正值", control="item_title"),
                  Label(readings[2][0], "随机", control="action"), Label(readings[3][0], "确定", control="action"),
                  Label(readings[4][0], "取消", control="action"), Label(readings[5][0], "选择舞台内容", control="action"),
                  Label((489, 131, 188, 25), "拖动调整顺序", control="stage_drag")]
        sizes = harmonized_sizes(labels, readings)
        self.assertEqual(sizes[0], sizes[1])
        self.assertEqual(len({sizes[2], sizes[3], sizes[4]}), 1)
        self.assertGreater(sizes[5], sizes[2])  # the dialog title stays larger than its buttons
        self.assertIsNone(sizes[6])  # fixed layouts keep their reviewed size

    def test_a_wider_translation_widens_its_patch_before_shrinking(self):
        image = Image.new("RGB", CANVAS, (236, 230, 242))
        ImageDraw.Draw(image).text((600, 300), "あいう", fill=(70, 60, 80),
                                   font=ImageFont.truetype(str(FONTS / "msyhbd.ttc"), 20))
        box = (598, 297, 66, 30)
        bounds, patch = render_patch(image, box, "一二三四五", FONTS, size=20)
        self.assertGreater(bounds[2] - bounds[0], box[2] + 6)  # wider than the source footprint
        self.assertEqual(patch.size, (bounds[2] - bounds[0], bounds[3] - bounds[1]))
        alpha = Image.Image.split(patch)[3].point(lambda v: 255 if v else 0)
        rows = [y for y in range(patch.height) if any(alpha.getpixel((x, y)) for x in range(patch.width))]
        self.assertGreaterEqual(rows[-1] - rows[0], 18)  # still drawn at the chosen size


@unittest.skipUnless((FONTS / "msyhbd.ttc").exists(), "需要 Windows 中文字体")
class PaintTests(unittest.TestCase):
    def test_heading_removes_shadow_below_ocr_bounds_and_preserves_neighbour(self):
        green = (75, 235, 100)
        source = Image.new("RGB", CANVAS, green)
        draw = ImageDraw.Draw(source)
        face = ImageFont.truetype(str(FONTS / "msyhbd.ttc"), 31)
        title = "设施强化帮助说明"
        left, top, right, bottom = draw.textbbox((190, 73), title, font=face)
        draw.text((190, 76), title, font=face, fill="#207533", stroke_width=2, stroke_fill="#207533")
        draw.text((190, 73), title, font=face, fill="white", stroke_width=2, stroke_fill="#28bb42")
        draw.rectangle((165, 75, 179, 110), fill="yellow")
        bounds, patch = render_patch(source, (left, top, right-left, bottom-top), "设施", FONTS,
                                     align="left", control="help_title")
        output = source.convert("RGBA")
        output.alpha_composite(patch, bounds[:2])
        self.assertEqual(output.getpixel((179, 90)), (255, 255, 0, 255))
        tail = output.crop((right - 65, top - 3, right + 3, bottom + 6))
        self.assertEqual(tail.getcolors(), [(tail.width * tail.height, (*green, 255))])


class MissingTextLogTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "missing.csv"
        self.log = MissingTextLog(self.path)

    def rows(self):
        with self.path.open(encoding="utf-8-sig", newline="") as stream:
            return list(csv.DictReader(stream))

    def test_deduplicates_across_frames_and_restarts_preserving_first_example(self):
        first = ((220, 301, 242, 29), "あと12回でボーナス")
        self.log.record("stage283_hand", [first, first], [], [])
        self.log.record("stage283_hand", [((221, 299, 240, 30), "あと9回でボーナス")], [], [])
        restarted = MissingTextLog(self.path)
        restarted.record("stage283_hand", [first, ((224, 313, 240, 30), "あと3回でボーナス")], [], [])
        self.assertEqual(self.rows(), [
            {"text": first[1], "trans": "", "scene": "stage283_hand", "reason": "missing",
             "x": "220", "y": "301", "w": "242", "h": "29"},
        ])

    def test_omits_english_identifiers_and_announcement_art(self):
        box = (371, 260, 279, 35)
        for scene in ("announcements", "announcement_detail"):
            self.log.record(scene, [(box, "期間限定ガシャ開催中")], [], [])
        readings = [(box, word) for word in (
            "NEW!!", "COMING SOON...", "お問い合わせID:123456789", "プレイヤーID:987654321",
            "写真の並び順を変更",
        )]
        self.log.record("stage283_photos", readings, [], [])
        self.assertEqual([row["text"] for row in self.rows()], ["写真の並び順を変更"])

    def test_only_rendered_regions_are_excluded(self):
        visible = (200, 213, 152, 32)
        failed = (200, 270, 158, 32)
        unknown = (200, 335, 220, 32)
        readings = [(visible, "ステージ選択"), (failed, "レッスン開始"), (unknown, "特別ボーナス")]
        labels = [Label(visible, "选择舞台"), Label(failed, "开始课程")]
        patches = [dict(x=197, y=212, width=158, height=36)]
        self.log.record("stage283_schedule", readings, labels, patches)
        self.assertEqual({r["text"]: r["reason"] for r in self.rows()},
                         {"レッスン開始": "render", "特別ボーナス": "missing"})

    def test_busy_file_retries_on_a_later_frame_without_duplicates(self):
        readings = [((400, 330, 220, 30), "新しいヒント")]
        with patch.object(Path, "open", side_effect=PermissionError), patch("time.monotonic", return_value=10):
            self.log.record("", readings, [], [])
            self.log.record("", readings, [], [])
        self.assertEqual(self.rows(), [])
        with patch("time.monotonic", return_value=16):
            self.log.record("", [], [], [])
        self.assertEqual([r["text"] for r in self.rows()], ["新しいヒント"])

    def test_words_written_the_same_in_chinese_are_not_queued(self):
        readings = [((434, 88, 39, 20), "特殊"), ((1201, 117, 60, 31), "3倍速"), ((941, 637, 59, 36), "心得"),
                    ((742, 86, 50, 23), "手札数")]
        self.log.record("stage283_hand", readings, [], [])
        self.assertEqual([r["text"] for r in self.rows()], ["手札数"])
