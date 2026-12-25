"""Batch 3 immersive translation tests: 283 Stage Show, Achievements, Hands, Profile, P-Desk, Guide Missions."""

import unittest
from unittest.mock import patch

from PIL import Image

from agent.core.immersive_desk_text import IDOL_PROFILE_VALUES, PROFILE_QA_HEADERS
from agent.core.immersive_stage_effects import ACHIEVEMENTS, achievement_name, stage_effect_text
from agent.core.immersive_translation import CANVAS
from agent.core.immersive_ui_text import labelled_scene


_WHITE = Image.new("RGB", CANVAS, "white")


class TestBatch3StageAndShow(unittest.TestCase):
    def _run(self, readings):
        with patch("agent.core.immersive_fallback.local_terms", return_value={}):
            return labelled_scene(readings, _WHITE)

    def test_all_65_achievements_resolve(self):
        self.assertEqual(len(set(ACHIEVEMENTS.values())), 36)
        idols = [
            "真乃", "灯織", "めぐる", "恋鐘", "摩美々", "咲耶", "結華", "霧子",
            "果穂", "智代子", "樹里", "凛世", "夏葉", "甘奈", "甜花", "千雪",
            "あさひ", "冬優子", "愛依", "透", "円香", "小糸", "雛菜",
            "にちか", "美琴", "ルカ", "羽那", "はるき", "はづき",
        ]
        resolved = [achievement_name(f"{name}とのステージ") for name in idols]
        self.assertEqual(len(resolved), 29)
        self.assertTrue(all(resolved))
        self.assertEqual(achievement_name("満員のコール＆レスポンス"), "满场应援互动")
        self.assertEqual(achievement_name("クアドラプル・ロック"), "四重锁定")

    def test_stage283_achievements_scene_and_wrapped_cells(self):
        readings = [
            ((445, 68, 237, 47), "実績獲得状況"),
            ((786, 166, 134, 28), "所持のみ表示"),
            ((293, 284, 56, 28), "獲得条件"),
            ((834, 369, 206, 26), "クアドラプル・ロック"),
            ((834, 415, 55, 24), "獲得条件"),
            ((898, 412, 284, 23), "フォーカードの成立数が2回以上"),
            ((370, 406, 280, 26), "283ステージのプロデュース終"),
            ((360, 422, 281, 28), "了時までに獲得した経験が4,00"),
            ((898, 541, 286, 22), "シックスストレートの成立数が2"),
            ((898, 557, 63, 25), "向以上"),
            ((178, 608, 47, 19), "满身创澳"),
            ((358, 231, 291, 23), "羽那のアクティブステージスキル"),
            ((357, 248, 192, 27), "の発動回数が2回以上"),
        ]
        scene, out = self._run(readings)
        texts = {l.text for l in out}
        self.assertEqual(scene, "stage283_achievements")
        self.assertIn("成就获取情况", texts)
        self.assertIn("仅显示已获得", texts)
        self.assertIn("四重锁定", texts)
        self.assertIn("四条达成2次以上", texts)
        self.assertIn("遍体鳞伤", texts)
        self.assertTrue(any("4,000~4,499" in t for t in texts), texts)
        self.assertTrue(any("六连顺" in t for t in texts), texts)
        self.assertTrue(any("羽那" in t for t in texts) and any("2次以上" in t for t in texts), texts)

    def test_stage283_hands_does_not_route_to_help_or_lobby(self):
        readings = [
            ((585, 51, 108, 44), "役一覧"),
            ((560, 620, 140, 42), "閉じる"),
            ((289, 313, 177, 27), "シックスストレート"),
            ((208, 450, 53, 31), "ステ"),
            ((1013, 457, 123, 32), "立を目指そう!"),
        ]
        scene, out = self._run(readings)
        texts = {l.text for l in out}
        self.assertEqual(scene, "stage283_hands")
        self.assertIn("牌型一览", texts)
        self.assertIn("六连顺", texts)
        self.assertNotIn("ステ", texts)

    def test_stage283_insights_list_and_bg_custom(self):
        self.assertEqual(stage_effect_text("残り変更回数0以下でセンス+10"), "剩余换牌次数0次以下时感性+10")
        scene, out = self._run([
            ((62, 18, 108, 33), "心得一覧"),
            ((661, 308, 37, 20), "特殊"),
            ((726, 246, 226, 22), "フィルムに焼き付くー瞬"),
            ((724, 520, 296, 25), "残り変更回数0以下でセンス+10"),
        ])
        texts = {l.text for l in out}
        self.assertEqual(scene, "stage283_insights_list")
        self.assertTrue({"心得一览", "特殊", "定格在胶片上的瞬间", "剩余换牌次数0次以下时感性+10"} <= texts, texts)

        scene2, out2 = self._run([
            ((54, 124, 219, 32), "選択中の背景設定"),
            ((705, 149, 123, 28), "レッスン背景"),
            ((893, 152, 128, 28), "ステージ背景"),
            ((694, 280, 67, 23), "設定中"),
            ((802, 338, 290, 27), "背景「風野灯織(AXE8)」"),
        ])
        texts2 = {l.text for l in out2}
        self.assertEqual(scene2, "stage283_bg_custom")
        self.assertTrue({"当前背景设置", "课程背景", "舞台背景", "使用中", "背景「风野灯织（AXE8）」"} <= texts2, texts2)

    def test_stage283_show_scenes_preserve_usernames(self):
        scene, out = self._run([
            ((188, 78, 226, 41), "ショーの遊び方"),
            ((321, 154, 635, 32), "ショーで勝って、ショーランキングの順位を上げよう"),
            ((398, 37, 43, 19), "期問"),
            ((468, 17, 210, 35), "01/01 01:59まで"),
        ])
        self.assertEqual(scene, "stage283_show_howto")
        self.assertIn("舞台秀玩法", {l.text for l in out})

        scene, out = self._run([
            ((64, 19, 214, 32), "283ステージショ"),
            ((48, 378, 145, 28), "総ショー評価值"),
            ((86, 500, 107, 28), "受取何能"),
            ((346, 553, 68, 29), "增やす"),
            ((510, 120, 466, 30), "ショーに挑戦する相手を選択してください"),
            ((605, 356, 76, 23), "テスト甲"),
        ])
        self.assertEqual(scene, "stage283_show_lobby")
        texts = {l.text for l in out}
        self.assertTrue({"283舞台秀", "总舞台秀评分", "可领取", "增加"} <= texts, texts)
        self.assertNotIn("テスト甲", {l.text for l in out})

        scene, out = self._run([
            ((65, 19, 204, 32), "ショーランキング"),
            ((33, 227, 137, 32), "自分の順位へ"),
            ((264, 219, 202, 61), "8983位"),
            ((598, 201, 106, 42), "テスト乙"),
            ((600, 203, 125, 37), "テスト丙"),
            ((945, 488, 61, 20), "最多役"),
            ((1102, 512, 47, 25), "52枚"),
        ])
        self.assertEqual(scene, "stage283_show_ranking")
        texts = {l.text for l in out}
        self.assertTrue({"舞台秀排行", "定位我的排名", "第8983名", "最多牌型", "52张"} <= texts, texts)
        self.assertFalse(any(l.box[0] >= 550 and l.box[0] <= 930 for l in out))

        scene, out = self._run([
            ((554, 218, 171, 42), "ショー記録"),
            ((509, 326, 259, 30), "ショー記録がありません"),
            ((60, 554, 133, 28), "残りショー回数"),
        ])
        self.assertEqual(scene, "stage283_show_record")
        self.assertNotIn("剩余舞台秀次数", {l.text for l in out})


class TestBatch3DeskAndProfile(unittest.TestCase):
    def _run(self, readings):
        with patch("agent.core.immersive_fallback.local_terms", return_value={}):
            return labelled_scene(readings, _WHITE)

    def test_28_idols_and_40_qa_headers_present(self):
        self.assertGreaterEqual(len(IDOL_PROFILE_VALUES), 56)
        self.assertGreaterEqual(len(PROFILE_QA_HEADERS), 40)

    def test_idol_profile_tabs_and_calligraphy_guard(self):
        scene, out = self._run([
            ((48, 19, 175, 32), "プロフィール"),
            ((140, 403, 144, 78), "さくらきま"),
            ((34, 514, 200, 28), "コミュニケーションレベル"),
            ((433, 129, 156, 35), "アイドルのひみつ"),
            ((621, 131, 184, 26), "ユニットメンバーについて"),
            ((492, 182, 360, 43), "櫻木真乃(さくらぎまの)"),
            ((521, 252, 267, 27), ":イルミネーションスターズ"),
            ((526, 492, 272, 22), ":お出かけ、公園で日向ぼっこ"),
            ((437, 337, 260, 24), "0コミュニケーションレベル15で解放"),
        ])
        self.assertEqual(scene, "idol_profile")
        texts = {l.text for l in out}
        self.assertTrue({"个人资料", "交流等级", "偶像的秘密", "关于组合成员", "樱木真乃",
                         ":illumination STARS", ":出门游玩、在公园晒太阳", "交流等级15解锁"} <= texts, texts)
        self.assertFalse(any(l.box == (140, 403, 144, 78) for l in out))

    def test_minigame_pdesk_and_guide_missions(self):
        scene, out = self._run([
            ((49, 19, 129, 33), "ミニゲーム"),
            ((322, 277, 396, 83), "大富豪で遊心"),
            ((474, 622, 235, 31), "プロフィールを確認"),
            ((993, 577, 165, 22), "大富豪、懐かしいですね~"),
        ])
        self.assertEqual(scene, "minigame")
        self.assertTrue({"小游戏", "游玩大富豪", "查看个人资料", "大富豪，真怀念呢~"} <= {l.text for l in out})

        scene, out = self._run([
            ((49, 22, 261, 28), "W.I.N.G.攻略ミッション"),
            ((572, 187, 461, 27), "W.I.N.G.編のプロデュースでDanceが500"),
            ((577, 213, 423, 26), "以上のフェスアイドルを1名誕生させよう"),
            ((530, 133, 143, 27), "親愛のお守りx1"),
            ((1004, 667, 149, 22), "ミッション達成数"),
        ])
        self.assertEqual(scene, "wing_guide_mission")
        texts = {l.text for l in out}
        self.assertIn("亲爱护身符 ×1", texts)
        self.assertTrue(any("Dance≥500" in t for t in texts), texts)

        scene, out = self._run([
            ((48, 18, 256, 34), "プロデューサーレベル"),
            ((408, 93, 161, 19), "プロデューサーFxn"),
            ((1064, 641, 110, 39), "括受取"),
            ((990, 30, 194, 26), "ステータスアップ確認"),
        ])
        self.assertEqual(scene, "pdesk_level")
        self.assertTrue({"制作人等级", "一键领取", "查看属性加成"} <= {l.text for l in out})


class AchievementConditionTests(unittest.TestCase):
    def test_every_hand_keeps_its_name_and_count(self):
        from agent.core.immersive_stage_effects import HANDS
        from agent.core.immersive_stage_text import _translate_ach_cond

        for hand, zh in HANDS.items():
            self.assertEqual(_translate_ach_cond(f"{hand}の成立数が5回以上"), f"{zh}达成5次以上", hand)
        self.assertEqual(_translate_ach_cond("フラッシの成立数が2回以上"), "同花达成2次以上")      # OCR drops ュ
        self.assertEqual(_translate_ach_cond("ァイブカードの成立数が2回以上"), "五条达成2次以上")

    def test_limits_keep_their_direction(self):
        from agent.core.immersive_stage_text import _translate_ach_cond

        for text, zh in (("ダメージが100未満", "育成累计受到精神伤害不足100"), ("ダメージが300以上", "育成累计受到精神伤害300以上"),
                         ("自主練で心得を習得した回数が5未満", "自主练习习得心得不足5次"),
                         ("確定した回数が10回以上", "通关前确定次数10次以上"), ("確定した回数が10回以下", "通关前确定次数10次以下")):
            self.assertEqual(_translate_ach_cond(text), zh, text)


if __name__ == "__main__":
    unittest.main()
