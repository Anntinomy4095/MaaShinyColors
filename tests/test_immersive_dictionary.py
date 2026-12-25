import csv
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from PIL import Image

from agent.core.immersive_dictionary import (
    builtin_terms,
    close_story_connections,
    local_joined_terms,
    local_story_lookup,
    local_templates,
    local_terms,
    match_local_template,
)
from agent.core.immersive_fallback import fallback_labels, normalize_ocr_typos
from agent.core.immersive_missions import mission_text
from agent.core.immersive_patterns import skill_text
from agent.core.immersive_translation import CANVAS
from agent.core.immersive_ui_text import fixed_labels, labelled_scene

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import build_shinycolorsdb_dict as db_dict  # noqa: E402
import sync_sc_translation_data as sync_sc  # noqa: E402


class ImmersiveDictionaryTests(unittest.TestCase):
    def setUp(self):
        builtin_terms.cache_clear()
        local_terms.cache_clear()
        local_joined_terms.cache_clear()
        local_templates.cache_clear()
        self.addCleanup(close_story_connections)

    def test_layered_builtin_and_local_terms_merge_and_isolate(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            builtin_dir = base / "builtin"
            local_dir = base / "local"
            isolated_dir = base / "isolated"
            builtin_dir.mkdir()
            isolated_dir.mkdir()
            (builtin_dir / "custom.csv").write_text(
                "text,trans\n白いツバサ,白色之翼\n花ノ名前,花之名\n", encoding="utf-8-sig",
            )
            (isolated_dir / "extra.csv").write_text("text,trans\nテスト,测试\n", encoding="utf-8-sig")

            # Missing LOCAL_TABLES still exposes built-in terms out of the box.
            with patch("agent.core.immersive_dictionary.BUILTIN_TABLES", builtin_dir), \
                 patch("agent.core.immersive_dictionary.LOCAL_TABLES", local_dir):
                builtin_terms.cache_clear()
                local_terms.cache_clear()
                merged = local_terms()
                self.assertEqual(merged["白いツバサ"], "白色之翼")
                self.assertEqual(merged["花ノ名前"], "花之名")
                # Explicit directory argument stays completely isolated from BUILTIN_TABLES.
                self.assertEqual(local_terms(isolated_dir), {"テスト": "测试"})

                # Present LOCAL_TABLES merges with and overrides BUILTIN_TABLES.
                local_dir.mkdir()
                (local_dir / "override.csv").write_text(
                    "text,trans\n花ノ名前,花朵之名\n新規語彙,新增词汇\n", encoding="utf-8-sig",
                )
                local_terms.cache_clear()
                overlaid = local_terms()
                self.assertEqual(overlaid["白いツバサ"], "白色之翼")
                self.assertEqual(overlaid["花ノ名前"], "花朵之名")
                self.assertEqual(overlaid["新規語彙"], "新增词汇")
        builtin_terms.cache_clear()
        local_terms.cache_clear()

    def test_joined_terms_recovers_mismatched_multiline_sentences(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "comm-story.csv").write_text(
                "text,trans\n"
                "おはよう、お前を待っていたぞ,早上好\\n我正等着你呢\n"
                "今もまだ興奮しちゃってて、\\n今日はもう眠れそうにありません！,直到现在我都很兴奋，今天晚上肯定睡不着了！\n",
                encoding="utf-8-sig",
            )
            self.assertEqual(local_terms(directory), {})
            joined = local_joined_terms(directory)
            self.assertEqual(joined["おはよう、お前を待っていたぞ"], "早上好我正等着你呢")
            self.assertEqual(
                joined["今もまだ興奮しちゃってて、今日はもう眠れそうにありません!"],
                "直到现在我都很兴奋，今天晚上肯定睡不着了！",
            )

    def test_templates_resolve_typed_placeholders_and_escape_regex_literals(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "skill.csv").write_text(
                "text,trans,type\n"
                "ボーカルレッスン,声乐课,noun\n"
                "Visual,Visual,noun\n"
                "SP,SP,noun\n"
                "イルミネ,illumine,unit\n"
                "一緒に$nounをするとSP+$num,一起参加$1时SP+$2,\n"
                "一緒に$nounをすると$noun$uk$num,一起参加$1时$2$3$4,\n"
                "$unit$sepの$sep$noun$percentUP,$1的$2$3UP,\n"
                "[条件:$uk],条件[$1],\n"
                "スキル%{num}(テスト.*+?),技能%{num}(测试.*+?),\n",
                encoding="utf-8-sig",
            )
            (directory / "idol-name.csv").write_text(
                "name,trans\n櫻木 真乃,樱木 真乃\n",
                encoding="utf-8-sig",
            )
            (directory / "mission.csv").write_text(
                "text,trans,type\n"
                "%{idolName}を編成しよう,编入%{idolName},\n",
                encoding="utf-8-sig",
            )
            terms = local_terms(directory)
            self.assertEqual(
                match_local_template("一緒にボーカルレッスンをするとSP+8", terms.get, directory),
                "一起参加声乐课时SP+8",
            )
            # Non-greedy $uk must not swallow digits from multi-digit $num.
            self.assertEqual(
                match_local_template("一緒にボーカルレッスンをするとSP+12", terms.get, directory),
                "一起参加声乐课时SP+12",
            )
            self.assertEqual(
                match_local_template("一緒にボーカルレッスンをするとVisual+10", terms.get, directory),
                "一起参加声乐课时Visual+10",
            )
            self.assertEqual(
                match_local_template("イルミネのボーカルレッスン25%UP", terms.get, directory),
                "illumine的声乐课25%UP",
            )
            self.assertEqual(
                match_local_template("櫻木真乃を編成しよう", terms.get, directory),
                "编入樱木真乃",
            )
            # Regex metacharacters in CSV must match literally, not as regex wildcards.
            self.assertEqual(
                match_local_template("スキル3(テスト.*+?)", terms.get, directory),
                "技能3(测试.*+?)",
            )
            self.assertIsNone(match_local_template("スキル3(テストXXXX)", terms.get, directory))
            # Open wildcard $uk rejects unknown untranslated Japanese captures.
            self.assertIsNone(match_local_template("[条件:未知の条件]", terms.get, directory))
            self.assertEqual(match_local_template("[条件:小]", terms.get, directory), "条件[小]")

    def test_story_sqlite_lookup_and_missing_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            self.assertIsNone(local_story_lookup("テスト台詞", directory))
            db_path = directory / "story.sqlite"
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE lines (src TEXT PRIMARY KEY, trans TEXT NOT NULL)")
            conn.execute("INSERT INTO lines (src, trans) VALUES (?, ?)", ("テスト台詞", "测试台词"))
            conn.commit()
            conn.close()
            self.assertEqual(local_story_lookup("テスト台詞", directory), "测试台词")
            self.assertIsNone(local_story_lookup("存在しない台詞", directory))
            close_story_connections()


class SkillAndFallbackTests(unittest.TestCase):
    def test_skill_text_translates_tags_knowhow_and_compound_lines(self):
        self.assertEqual(skill_text("[条件:2ターン以前]", {}.get), "[条件:第2回合前]")
        self.assertEqual(skill_text("[確率:30%]", {}.get), "[概率:30%]")
        self.assertEqual(skill_text("[最大:1回]", {}.get), "[最多:1次]")
        self.assertEqual(skill_text("アピールUP(思い出高)", {}.get), "Appeal UP(高回忆)")
        self.assertEqual(skill_text("エキシビションマッチ+", {}.get), "表演赛+")
        self.assertEqual(
            skill_text("Vocal4倍アピール/パッシブスキル発動率5%UP[3ターン]/リラックス効果1%付与[3ターン]", {}.get),
            "Vocal4倍Appeal/被动技能发动率5%UP[3回合]/赋予放松效果1%[3回合]",
        )
        # Partially untranslated slash-separated line must be rejected cleanly.
        self.assertIsNone(skill_text("Vocal4倍アピール/未知の効果発動", {}.get))
        for src, expected in (
            ("Vocal&Dance&Visual上限UP", "歌唱&舞蹈&表现上限提升"),
            ("Vocal&Dance&Visual上限+25", "歌唱&舞蹈&表现上限+25"),
            ("Vocal上限+50", "歌唱上限+50"),
            ("Vocal&Dance&Visual1.5倍アピール", "Vocal&Dance&Visual1.5倍Appeal"),
            ("ボーカル滞在マスタリー", "歌唱停留精通"),
            ("ボーカルレッスン滞在率が中UP", "歌唱课停留率中幅提升"),
            ("オーディションマスタリーSP", "试镜精通SP"),
            ("あさひアピール++", "朝日Appeal++"),
            ("発動時に思い出ゲージ20%UP", "发动时回忆槽+20%"),
            ("メンタルキュアIV", "精神回复IV"),
            ("[条件:2位]", "[条件:第2名]"),
            ("25Pカップランクイン+", "25P杯入榜+"),
            ("アピール値最大20%UP[経過ターンが長いほど効果UP]", "表现力最大20%UP[经过回合越长效果越高]"),
            ("真乃アピール++", "真乃Appeal++"),
            ("美琴アピール+++", "美琴Appeal+++"),
            ("霧子アピール++", "雾子Appeal++"),
            ("透アピール++", "透Appeal++"),
            ("撮影マスタリーSP", "拍摄精通SP"),
            ("【GAP】緋田美琴", "【GAP】绯田美琴"),
            ("【DIVEIN!】市川雛菜", "【DIVEIN!】市川雏菜"),
            ("[条件:注目度UPが2個以上付与されている場合]", "[条件:持有2个以上关注度UP时]"),
            ("[条件:コメティック全員がライブに参加している場合]", "[条件:CoMETIK全员参演时]"),
            ("[条件:最大メンタル10000以上メンタル64%以下]", "[条件:最大精神10000以上且精神64%以下]"),
            ("[条件:メンタル35%以上64%以下]", "[条件:精神35%以上64%以下]"),
            ("[条件:回復回数5回以上]", "[条件:回复次数5次以上]"),
            ("[条件:履歴に放クラのアイドルが3人以上ある場合]", "[条件:履历中有放课后偶像3人以上时]"),
            ("[条件:3ターン以降履歴に1ジャンル以下]", "[条件:第3回合后履历1种以下]"),
            ("[条件:緋田美琴のアピール倍率UPが付与されている場合]", "[条件:持有绯田美琴的表现倍率UP时]"),
            ("[条件:ライブスキルが生成されている場合]", "[条件:已生成演出技能时]"),
            ("Visual3.5倍アピール[Visual強化]/Visual60%UP[4ターン]", "Visual3.5倍Appeal[表现强化]/Visual60%UP[4回合]"),
            ("特訓4回目、メモリーブースト2/5で解放", "特训4次、记忆强化2/5解锁"),
            ("[条件:2ターン以前アルスト全員がライブに参加している場合]", "[条件:第2回合前且ALSTRO全员参演时]"),
            ("[条件:回復回数8回以上アルスト全員がライブに参加]", "[条件:回复次数8次以上且ALSTRO全员参演时]"),
            ("[条件:メンタル74%以下注目度DOWNが付与されている場合]", "[条件:精神74%以下且持有关注度DOWN效果时]"),
            ("[条件:編成アイドルの所属ユニットが4種類以上又は1種類]", "[条件:编队偶像所属组合4种以上或1种]"),
            ("[条件:アンティーカ1人以上がライブに参加している場合]", "[条件:L'Antica1人以上参演时]"),
            ("[条件:イルミネ又はアルスト全員がライブに参加]", "[条件:illumine或ALSTRO全员参演时]"),
            ("[条件:DanceUPが3つ以上付与されている場合]", "[条件:持有3个以上DanceUP时]"),
            ("Visual3.5倍アピール/交換数UP[1回]", "Visual3.5倍Appeal/换牌数UP[1次]"),
            ("Vocal2.5倍アピール/Vocal30%UP[ダメージを受けるまで]", "Vocal2.5倍Appeal/Vocal30%UP[直到受到伤害]"),
            ("Dance4倍アピール/気力+1", "Dance4倍Appeal/气力+1"),
            ("Dance2.8倍アピール/パッシブスキル5%強化[3ターン]", "Dance2.8倍Appeal/被动技能强化5%[3回合]"),
            ("Dance最大4倍アピール[メンタルが多いほど効果UP]", "Dance最大4倍Appeal[精神越多效果越高]"),
            ("Vocal100%UP[3ターン][コスト:3]", "Vocal100%UP[3回合][消耗:3]"),
            ("Dance2.5倍アピール[興味無視]", "Dance2.5倍Appeal[无视兴趣]"),
            ("全観客にDa最大2倍アピール[スキル履歴が多いほど効果UP]", "对全体观众Da最大2倍Appeal[技能履历越多效果越高]"),
            ("思い出Lv.5、特訓4回目で解放", "回忆Lv.5、特训4次解锁"),
            ("Vo&Da&Vi80%UP/次のターングローアップLv.+1", "Vo&Da&Vi80%UP/下回合Grow Up Lv.+1"),
            ("’25Pカップランクイン", "25P杯入榜"),
            ("お仕事アドバイスマスタリー", "工作建议精通"),
        ):
            with self.subTest(src=src):
                self.assertEqual(skill_text(src, {}.get), expected)

        self.assertEqual(
            skill_text("[MB]花ノ名前++", {"花ノ名前": "花之名"}.get),
            "[MB]花之名++",
        )
        self.assertEqual(
            skill_text("【白いツバサ】七草にちか", {"白いツバサ": "白色之翼"}.get),
            "【白色之翼】七草日花",
        )
        # Untranslated Japanese card title must not produce half-translated output.
        self.assertIsNone(skill_text("【未知のタイトル】大崎甘奈", {}.get))

        # 283 Stage missions and practice/hand UI.
        self.assertEqual(mission_text("【283ステージ】283ステージで1回プロデュースしよう"), "【283舞台】在283舞台进行1次育成")
        self.assertEqual(mission_text("【283ステージ】役「フルハウス」を3回確定しよう"), "【283舞台】确认牌型「葫芦」3次")
        image = Image.new("RGB", CANVAS, "white")
        with patch("agent.core.immersive_fallback.local_terms", return_value={}):
            labels = fixed_labels([
                ((100, 100, 120, 26), "■ご注意"),
                ((100, 130, 120, 26), "再抽選"),
                ((100, 160, 120, 26), "合宿中!"),
                ((100, 190, 150, 26), "消費アドバイス"),
                ((100, 220, 100, 26), "セール中"),
                ((100, 250, 200, 26), "ナンバーカード得点時、テクニック+40"),
                ((100, 280, 180, 26), "美琴得点時、センス+4"),
                ((100, 310, 200, 26), "残り変更回数1以上でセンス+10"),
                ((100, 340, 140, 26), "変更する残3"),
                ((100, 370, 80, 26), "残5"),
                ((100, 400, 120, 26), "Visual担当"),
                ((100, 430, 160, 26), "審査員の興味0.97倍"),
                ((100, 460, 120, 26), "SP獲得(+10)"),
                ((100, 490, 160, 26), "ノービス目標達成(Da)"),
                ((100, 520, 160, 26), "大成功目標:6,000"),
                ((100, 550, 320, 26), "フォトライブラリーの残り枚数が30枚以下の場合、センス+10"),
                ((100, 580, 140, 26), "歌姫楽宴(Vo)"),
                ((100, 610, 120, 26), "ブリセット"),
            ], image)
            self.assertEqual(
                [l.text for l in labels],
                ["■注意", "重新抽选", "集训中！", "消耗建议", "促销中",
                 "数字牌得分时，技巧+40", "美琴得分时，感性+4", "剩余换牌次数1次以上时感性+10",
                 "更换 剩3", "剩5", "表现担当", "评委兴趣0.97倍", "获得SP(+10)",
                 "新手目标达成(Da)", "大成功目标：6,000", "照片库剩余张数30张以下时，感性+10",
                 "歌姬乐宴(Vo)", "预设"],
            )

    def test_ocr_typo_normalization_and_three_line_rejoin(self):
        self.assertEqual(normalize_ocr_typos("審查終了"), "審査終了")
        self.assertEqual(normalize_ocr_typos("履歷"), "履歴")
        self.assertEqual(normalize_ocr_typos("丹香"), "円香")
        self.assertEqual(normalize_ocr_typos("小条"), "小糸")
        self.assertEqual(normalize_ocr_typos("オールラウンダー〇"), "オールラウンダー◎")
        self.assertEqual(normalize_ocr_typos("ふふんふ一んふ一ん"), "ふふんふーんふーん")
        self.assertEqual(normalize_ocr_typos("7エスユニット"), "フェスユニット")
        self.assertEqual(normalize_ocr_typos("協カ"), "協力")
        self.assertEqual(normalize_ocr_typos("ブリセット"), "プリセット")
        self.assertEqual(normalize_ocr_typos("獲得ス夕一"), "獲得スター")
        # Valid kanji phrases containing 一 must remain intact.
        self.assertEqual(normalize_ocr_typos("もう一度"), "もう一度")
        self.assertEqual(normalize_ocr_typos("スキル一覧"), "スキル一覧")

        image = Image.new("RGB", CANVAS, "white")
        with patch("agent.core.immersive_fallback.local_terms", return_value={"審査終了": "评审结束"}):
            labels = fixed_labels([((300, 200, 140, 28), "審查終了")], image)
            self.assertEqual([lbl.text for lbl in labels], ["评审结束"])

        # Overlapping 2-line knowhow_shelf boxes must still rejoin cleanly.
        knowhow_rows = [
            ((24, 521, 330, 33), "アピール値最大20%UP[経過ターンが長いほ"),
            ((26, 542, 83, 28), "ど効果UP]"),
        ]
        with patch("agent.core.immersive_fallback.local_terms", return_value={}):
            labels = list(fallback_labels(knowhow_rows, image, "knowhow_shelf"))
            self.assertEqual(len(labels), 2)
            self.assertEqual("".join(lbl.text for lbl in labels), "表现力最大20%UP[经过回合越长效果越高]")

        with patch(
            "agent.core.immersive_fallback.local_terms",
            return_value={"フェスユニット編成時、Visualに設定した際の基礎ポジションボーナスを+15%": "编入Fes队伍时，设为Visual的基础位置加成+15%"},
        ):
            labels = list(fallback_labels([
                ((38, 403, 308, 19), "7エスユニット編成時、Visualに設定した際"),
                ((25, 415, 263, 24), "の基礎ポジションポーナスを+15%"),
            ], image, "knowhow_shelf"))
            self.assertEqual(len(labels), 2)
            self.assertEqual("".join(lbl.text for lbl in labels), "编入Fes队伍时，设为Visual的基础位置加成+15%")

        # story_controls must translate dialogue and upper choices while skipping top HUD.
        story_readings = [
            ((1169, 430, 60, 30), "ログ"),
            ((1169, 520, 70, 30), "非表示"),
            ((330, 10, 100, 28), "シーズン2"),
            ((146, 207, 183, 36), "いいことでも"),
            ((146, 242, 180, 35), "あったのか?"),
            ((486, 113, 298, 32), "変わったデザインだな"),
            ((257, 620, 443, 31), "これ、冬優子のスマホのストラップか?"),
        ]
        with patch("agent.core.immersive_fallback.local_terms", return_value={"dummy": "占位"}), \
             patch("agent.core.immersive_fallback.local_joined_terms", return_value={}), \
             patch("agent.core.immersive_fallback.match_local_template", return_value=None), \
             patch("agent.core.immersive_fallback.local_story_lookup", side_effect={
                 "いいことでもあったのか?": "遇到什么好事了吗？",
                 "変わったデザインだな": "真是独特的设计啊",
                 "これ、冬優子のスマホのストラップか?": "这个是冬优子手机的挂件吗？",
             }.get):
            scene, labels = labelled_scene(story_readings, image)
            self.assertEqual(scene, "story_controls")
            texts = [lbl.text for lbl in labels]
            self.assertNotIn("第2赛季", texts)
            self.assertIn("真是独特的设计啊", texts)
            self.assertIn("这个是冬优子手机的挂件吗？", texts)
            self.assertIn("遇到什么好事了吗？", "".join(texts))

        # 3-line wrapped sentence joined and split back into 3 help lines.
        three_lines = [
            ((120, 160, 220, 24), "チェックした条件を"),
            ((120, 190, 220, 24), "すベて満たすノウハウが"),
            ((120, 220, 220, 24), "絞り込まれます"),
        ]
        with patch("agent.core.immersive_fallback.local_terms", return_value={}):
            labels = list(fallback_labels(three_lines, image, "shared_help"))
            self.assertEqual(len(labels), 3)
            with self.subTest(three_lines=True):
                self.assertEqual("".join(lbl.text for lbl in labels), "仅显示满足全部所选条件的技能")
                self.assertTrue(all(lbl.control == "help_line" for lbl in labels))

    def test_extended_skill_grammar_stage283_effects_and_ocr_fixes(self):
        mock_groups = {
            "約束": "约定",
            "三つ子の魂えたーなる!": "三岁之魂永恒不灭！",
        }
        cases = (
            ("興味1.5倍[2ターン]", "兴趣1.5倍[2回合]"),
            ("全観客に興味0.75倍[1ターン]付与[コスト:3]", "对全体观众兴趣0.75倍[1回合]赋予[消耗:3]"),
            ("興味限定[1ターン]", "兴趣限定[1回合]"),
            ("全観客に興味限定[1ターン]", "对全体观众兴趣限定[1回合]"),
            ("デュエット[編成アイドル]", "二重唱[编成偶像]"),
            ("デュエット[コメティック]", "二重唱[CoMETIK]"),
            ("このターンのアピールにデュエット[編成アイドル]を追加[コスト:2]", "本回合表现追加二重唱[编成偶像][消耗:2]"),
            ("メンタル25%回復[超過分は思い出ゲージに変換]", "精神25%恢复[溢出转为回忆槽]"),
            ("Me15%回復[超過思い出変換]", "Me15%恢复[溢出转为回忆槽]"),
            ("Vocal4倍アピール[魅了強化]", "Vocal4倍Appeal[魅惑强化]"),
            ("必ず最初にVisual3.5倍アピール", "必定最先Visual3.5倍Appeal"),
            ("必ず最後に全観客にDance4.5倍アピール", "必定最后对全体观众Dance4.5倍Appeal"),
            ("全観客にVocal&Dance&Visual3.5倍アピール", "对全体观众Vocal&Dance&Visual3.5倍Appeal"),
            ("全観客にDa&Vi3.5倍アピール", "对全体观众Da&Vi3.5倍Appeal"),
            ("Dance最大3.5倍アピール[消去:DanceUP]", "Dance最大3.5倍Appeal[消除:DanceUP]"),
            ("Vi最大4倍アピール[Meが少ない程効果UP]", "Vi最大4倍Appeal[精神越少效果越高]"),
            ("Visual最大3.5倍アピール[回復回数増加で効果UP]", "Visual最大3.5倍Appeal[回复次数越多效果越高]"),
            ("自身のメンタルを30%減らし、Vi最大90%UP[減少値が多い程効果UP][3ターン]", "自身精神减少30%，Vi最大90%UP[减少量越多效果越高][3回合]"),
            ("3ターンの間回避時Visual50%UP[3ターン][3回]", "3回合内回避时Visual50%UP[3回合][3次]"),
            ("3ターンの間ダメージ時Da60%UP[3ターン]、Vi60%UP[3ターン][6回]", "3回合内受伤时Da60%UP[3回合]、Vi60%UP[3回合][6次]"),
            ("魅了[3ターン]", "魅惑[3回合]"),
            ("瞳の輝き[2ターン]", "眼眸光辉[2回合]"),
            ("熱狂[4ターン]", "狂热[4回合]"),
            ("フレキシブル[1ターン]", "灵活[1回合]"),
            ("[条件:ストレイ又はシーズ全員がライブに参加]", "[条件:Straylight或SHHis全员参演时]"),
            ("[条件:履歴に1ジャンル以下又は3ジャンル以上]", "[条件:履历1种属性以下或3种属性以上]"),
            ("[条件:履歴に凛世、美琴いずれかがある場合]", "[条件:履历中有凛世、美琴任一人时]"),
            ("[条件:編成ユニットが3種類以上3ターン以降]", "[条件:编成组合3种以上且第3回合后]"),
            ("[条件:履歴にMEMちょがある場合]", "[条件:履历中有MEM啾时]"),
            ("[条件:あさひ、めぐる、樹里いずれかがライブに参加している場合]", "[条件:朝日、巡、树里任一人参演时]"),
            ("[条件:VoDaViUP全てが2個以上付与されている場合]", "[条件:Vo/Da/Vi UP全部持有2个以上时]"),
            ("[条件:Vocal又はDanceポジション担当に編成している場合]", "[条件:编入歌唱或舞蹈站位时]"),
            ("[条件:キーワードリーダーシップ、カリスマ]", "[条件:关键词:领袖气质、魅力领袖]"),
            ("鈴木羽那&郁田はるきのアピール倍率0.1倍UP[4ターン]", "铃木羽那&郁田春树的表现倍率+0.1倍[4回合]"),
            ("小宮果穂と芹沢あさひのアピール値を+30%UP", "小宫果穗与芹泽朝日的表现值+30%"),
            ("小宮果穂のアピール値を+100%UP[グループ:約束]", "小宫果穗的表现值+100%[分组:约定]"),
            ("和泉愛依のアピール値を+60%UP[グループ:三つ子の魂えたーなる!]", "和泉爱依的表现值+60%[分组:三岁之魂永恒不灭！]"),
            ("アピール値を+10%UP[グループ:vacati♡n!!!!]", "表现值+10%[分组:vacati♡n!!!!]"),
            ("一緒にラジオへ出演するとVocal上限+3", "一起出演广播时歌唱上限+3"),
            ("小宮果穂との約束", "与小宫果穗的约定"),
            ("ひらめきアドバイスマスタリー", "灵感建议精通"),
            ("限界突破アドバイスマスタリー", "突破极限建议精通"),
            ("『say\"Halo\"』編でのひらめきアドバイスの抽選確率がスキルLv.に応じて少し増加", '『say"Halo"』篇中灵感建议的抽选概率随技能Lv.小幅提升'),
            ("パーフェクトリィ(G.R.A.D.)", "完美主义(G.R.A.D.)"),
            ("アピールUP(思い出高&低)(G.R.A.D.)", "Appeal UP(高低回忆)(G.R.A.D.)"),
            ("ライブスキル生成", "生成演出技能"),
            ("ごくごく稀に現在の興味値に関わらず一気に満足させる", "极低概率无视当前兴趣值直接令其满足"),
        )
        for src, expected in cases:
            with self.subTest(src=src):
                self.assertEqual(skill_text(src, mock_groups.get), expected)

        self.assertEqual(normalize_ocr_typos("すベてのアピール値を10%UP"), "すべてのアピール値を10%UP")
        self.assertEqual(normalize_ocr_typos("全基礎能カヘのボ一ナス十2%"), "全基礎能力ヘのボーナス+2%")
        self.assertEqual(normalize_ocr_typos("十二月短篇"), "十二月短篇")
        self.assertEqual(normalize_ocr_typos("ハヴァ"), "ノヴァ")

        image = Image.new("RGB", CANVAS, "white")
        with patch("agent.core.immersive_fallback.local_terms", return_value={}):
            labels = list(fallback_labels([
                ((100, 100, 320, 24), "すベてのアピール値を10%UP"),
                ((100, 130, 220, 24), "スライドで交換あと3回"),
                ((100, 160, 220, 24), "成功目標:10,000"),
                ((100, 190, 90, 24), "3倍速"),
                ((100, 220, 90, 24), "ハヴァ"),
                ((100, 250, 420, 24), "確定した役がこのレッスン・ステージで既に得点済みの場合、セン"),
                ((100, 276, 120, 24), "ス×1.4"),
                ((100, 310, 420, 24), "フォトライブラリーの残りフォトカード1枚×3をテクニックに加"),
                ((100, 336, 90, 24), "える"),
                ((100, 370, 380, 24), "確定した後、残りの手札にある2/8/3、1枚×6をセンスに加える"),
            ], image, "stage283_practice"))
            texts = [l.text for l in labels]
            self.assertIn("全表现值+10%", texts)
            self.assertIn("滑动换牌 剩3次", texts)
            self.assertIn("成功目标：10,000", texts)
            self.assertNotIn("3倍速", texts)  # identical glyphs require no repaint
            self.assertIn("Nova", texts)
            self.assertIn("确定后，剩余手牌每张2/8/3使感性+6", texts)
            joined_all = "".join(texts)
            self.assertIn("确定的牌型在本场已得过分时，感性×1.4", joined_all)
            self.assertIn("照片库每张剩余照片卡使技巧+3", joined_all)


class OfflineToolsTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(close_story_connections)

    def test_sync_sc_translation_data_from_dir_and_zip_with_story(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src_dir = base / "repo" / "data"
            (src_dir / "etc").mkdir(parents=True)
            (src_dir / "story" / "event").mkdir(parents=True)
            (src_dir / "common.csv").write_text("text,trans\nホーム,首页\n", encoding="utf-8-sig")
            (src_dir / "etc" / "extra.csv").write_text("text,trans\n設定,设置\n", encoding="utf-8-sig")
            (src_dir / "story" / "event" / "ep1.csv").write_text(
                "id,name,text,trans\n1,真乃,今日はいい天気ですね,今天天气真好呢\n",
                encoding="utf-8-sig",
            )
            zip_path = base / "sc.zip"
            with zipfile.ZipFile(zip_path, "w") as zf:
                for p in (base / "repo").rglob("*"):
                    if p.is_file():
                        zf.write(p, p.relative_to(base / "repo"))

            dest_dir = base / "dest_dir"
            stats = sync_sc.sync(dest_dir, from_dir=base / "repo", with_story=True)
            self.assertEqual(stats["ui_csvs"], 1)
            self.assertEqual(stats["etc_csvs"], 1)
            self.assertEqual(stats["story_files"], 1)
            self.assertEqual(stats["story_lines"], 1)
            self.assertEqual(local_story_lookup("今日はいい天気ですね", dest_dir), "今天天气真好呢")

            dest_zip = base / "dest_zip"
            stats_zip = sync_sc.sync(dest_zip, from_zip=zip_path, with_story=True)
            self.assertEqual(stats_zip["story_lines"], 1)
            self.assertTrue((dest_zip / "common.csv").is_file())
            self.assertTrue((dest_zip / "extra.csv").is_file())
            close_story_connections()

            # v0.2 「资源」 download: progress lines on stderr, one JSON report on stdout, last-sync.json beside the tables.
            import contextlib
            import io
            dest_json = base / "translation" / "sc-text"
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                    patch.object(sys.stdout, "reconfigure", create=True):
                code = sync_sc.main(["--dest", str(dest_json), "--from-zip", str(zip_path), "--with-story", "--progress-json"])
            self.assertEqual(code, 0)
            report = json.loads(out.getvalue())
            self.assertEqual((report["status"], report["ui_csvs"], report["story_lines"]), ("updated", 1, 1))
            self.assertEqual(json.loads((dest_json / "last-sync.json").read_text(encoding="utf-8"))["ui_csvs"], 1)
            phases = [json.loads(line)["phase"] for line in err.getvalue().splitlines()]
            self.assertIn("extract", phases)
            self.assertIn("story", phases)
            close_story_connections()

            # A network failure is a JSON report too (the host shows it and offers a retry).
            out = io.StringIO()
            import urllib.error
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), \
                    patch.object(sys.stdout, "reconfigure", create=True), \
                    patch.object(sync_sc.urllib.request, "urlopen", side_effect=urllib.error.URLError("offline")):
                code = sync_sc.main(["--dest", str(base / "net" / "sc-text"), "--progress-json"])
            self.assertEqual(code, 2)
            self.assertEqual(json.loads(out.getvalue())["error_kind"], "network")

    def test_local_tables_prefer_the_downloaded_folder_and_keep_the_old_one(self):
        from agent.core.immersive_dictionary import SYNC_TABLES, resolve_local_tables
        self.assertEqual(SYNC_TABLES.parts[-3:], ("private", "translation", "sc-text"))
        with tempfile.TemporaryDirectory() as tmp:
            new, legacy = Path(tmp) / "translation" / "sc-text", Path(tmp) / "work" / "sc-text"
            self.assertEqual(resolve_local_tables(new, legacy), new)
            legacy.mkdir(parents=True)
            (legacy / "a.csv").write_text("text,trans\nホーム,首页\n", encoding="utf-8")
            self.assertEqual(resolve_local_tables(new, legacy), legacy)
            new.mkdir(parents=True)
            self.assertEqual(resolve_local_tables(new, legacy), legacy)
            (new / "b.csv").write_text("text,trans\nホーム,首页\n", encoding="utf-8")
            self.assertEqual(resolve_local_tables(new, legacy), new)

    def test_build_shinycolorsdb_dict_extract_import_and_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db_root = base / "db"
            snap = db_root / "snapshot-20261208"
            snap.mkdir(parents=True)
            out_dir = base / "review"
            sc_dir = base / "sc"
            sc_dir.mkdir(parents=True)
            (sc_dir / "skill.csv").write_text("text,trans\n", encoding="utf-8-sig")

            card = {
                "enzaId": "1020010010",
                "cardName": "【白いツバサ】櫻木真乃",
                "cardPanels": [
                    {"skillTitle": "ボーカルアピールIV", "skillDesc": "[条件:2ターン以前]\n[確率:30%]\n[最大:1回]"},
                    {"skillTitle": "白いツバサ+", "skillDesc": "[条件:1位]"},
                ],
                "cardSupportSkills": [
                    {"skillName": "ビジュアルマスタリーSP", "skillDesc": "未知の固有サポート効果"},
                ],
                "cardEvents": [{"eventName": "空の向こうへ"}],
            }
            (snap / "p_1.json").write_text(json.dumps(card, ensure_ascii=False), encoding="utf-8")

            summary = db_dict.build_reports(db_root, out_dir, sc_dir)
            self.assertEqual(summary["skill_title"]["total"], 3)
            self.assertEqual(summary["skill_title"]["hit"], 2)
            self.assertEqual(summary["skill_desc"]["total"], 5)
            self.assertEqual(summary["skill_desc"]["hit"], 4)
            self.assertEqual(summary["skill_desc"]["remaining"], 1)
            self.assertEqual(summary["card_titles"]["remaining"], 1)
            with (out_dir / "shinycolorsdb-card-titles.csv").open(encoding="utf-8-sig", newline="") as s:
                ct_rows = list(csv.DictReader(s))
            self.assertEqual(ct_rows, [
                {"impact": "2", "card_count": "1", "skill_count": "1", "text": "白いツバサ", "trans": ""},
            ])

            reviewed = base / "reviewed.csv"
            reviewed.write_text(
                "text,trans\n"
                "空の向こうへ,向着天空的彼方\n"
                "スキル3個,技能5个\n"
                "不良$placeholder,坏$1\n"
                "未翻訳,\n",
                encoding="utf-8-sig",
            )
            imp = db_dict.import_reviewed(reviewed, sc_dir)
            self.assertEqual(imp["accepted"], 1)
            self.assertEqual(imp["rejected"], 2)
            with (sc_dir / "custom-shinycolorsdb.csv").open(encoding="utf-8-sig", newline="") as s:
                rows = list(csv.DictReader(s))
            self.assertEqual(rows, [{"text": "空の向こうへ", "trans": "向着天空的彼方"}])

            # Test PII & already-translated filtering on --export-missing.
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "batch-missing.csv").write_text(
                "text,trans,frames,shots,scenes,reason,example,x,y,w,h\n"
                "ボーカルアピールIV,,10,10,home:10,missing,dev_assets/private/shot.png,1,2,3,4\n"
                "ユーザーID:987654321,,10,10,home:10,missing,dev_assets/private/shot.png,1,2,3,4\n"
                "新しい未知UI,,5,5,home:5,missing,dev_assets/private/shot.png,1,2,3,4\n"
                "低頻度テキスト,,1,1,home:1,missing,dev_assets/private/shot.png,1,2,3,4\n",
                encoding="utf-8-sig",
            )
            export_path = base / "exported.csv"
            exported = db_dict.export_missing(out_dir, sc_dir, export_path, min_frames=2)
            self.assertEqual(exported, 1)
            with export_path.open(encoding="utf-8-sig", newline="") as s:
                exp_rows = list(csv.DictReader(s))
            self.assertEqual(exp_rows, [{"text": "新しい未知UI", "trans": "", "frames": "5"}])


if __name__ == "__main__":
    unittest.main()
