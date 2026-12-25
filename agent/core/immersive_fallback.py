"""Translate visible text without a page template or a second OCR pass."""

import re

from agent.core.immersive_dictionary import (
    ALL_IDOL_NAMES,
    BUILT_IN_IDOL_NAMES,
    local_joined_terms,
    local_story_lookup,
    local_terms,
    match_local_template,
)
from agent.core.immersive_help_text import BODY, TOPICS
from agent.core.immersive_missions import mission_text
from agent.core.immersive_patterns import dynamic_text, skill_text
from agent.core.immersive_shared_terms import SHARED_TERMS
from agent.core.immersive_stage_effects import stage_effect_text
from agent.core.immersive_ui_labels import Label, joined_label


_OCR_FIXES = (
    ("審查", "審査"),
    ("履歷", "履歴"),
    ("果穗", "果穂"),
    ("ポーナス", "ボーナス"),
    ("アビール", "アピール"),
    ("レペル", "レベル"),
    ("スキッブ", "スキップ"),
    ("ショッブ", "ショップ"),
    ("オーデイション", "オーディション"),
    ("オールラウンダー〇", "オールラウンダー◎"),
    ("7エス", "フェス"),
    ("フエス", "フェス"),
    ("歌姬", "歌姫"),
    ("協カ", "協力"),
    ("達のカを", "達の力を"),
    ("ブリセット", "プリセット"),
    ("カリセット", "プリセット"),
    ("獲得ス夕一", "獲得スター"),
    ("時問", "時間"),
    ("ボジション", "ポジション"),
    ("变更", "変更"),
    ("厚美々", "摩美々"),
    ("補正恒", "補正値"),
    ("丹香", "円香"),
    ("小条", "小糸"),
    ("小系", "小糸"),
    ("桔華", "結華"),
    ("灯蜡", "灯織"),
    ("爱依", "愛依"),
    ("值", "値"),
    ("數", "数"),
    ("實", "実"),
    ("すベて", "すべて"),
    ("イペント", "イベント"),
    ("能カ", "能力"),
    ("ボ一ナス", "ボーナス"),
    ("ポーチス", "ボーナス"),
    ("ボーチス", "ボーナス"),
    ("思い出グージ", "思い出ゲージ"),
    ("シュエル", "ジュエル"),
    ("ハヴァ", "ノヴァ"),
    ("ッーペア", "ツーペア"),
    ("日棵まであと", "目標まであと"),
    ("新総合評俪", "新総合評価"),
    ("ダメ一沙值", "ダメージ値"),
    ("プテュース", "プロデュース"),
    # 2026-12-18 283 Stage recording: simplified-Chinese look-alikes and dropped long marks.
    ("补正", "補正"), ("捕正", "補正"), ("铺正", "補正"), ("辅正", "補正"),
    ("决定", "決定"), ("确定", "確定"), ("终了", "終了"), ("营業", "営業"), ("总合", "総合"),
    ("総合評俪", "総合評価"), ("勉强", "勉強"), ("熟心", "熱心"),
    ("リロ-ド", "リロード"), ("リOード", "リロード"), ("フオト", "フォト"),
    ("ユ二ット", "ユニット"), ("ユニット卜", "ユニット"), ("ユニッ卜", "ユニット"),
    ("ル-ナ", "ルーナ"), ("N-ナ", "ルーナ"), ("1ヴァ", "ノヴァ"),
    ("手礼数", "手札数"), ("ボーナ十ス", "ボーナス"), ("ボー十ス", "ボーナス"),
    ("ダメーラ", "ダメージ"), ("刺除", "削除"), ("ステーシ", "ステージ"),
    ("未便用", "未使用"), ("レッス成功", "レッスン成功"), ("レッスシ", "レッスン"), ("レンッスン", "レッスン"),
    ("ユ二ニット", "ユニット"), ("状憩を", "状態を"), ("状想を", "状態を"), ("优想を", "状態を"),
    ("回覆", "回復"), ("体垫", "休憩"), ("恋益", "恋鐘"), ("耕田美琴", "緋田美琴"),
    # 2026-12-21 Batch 3 captures: 283 Stage Show, Achievements, Profile, P-Desk, Beginner/WING missions.
    ("Lν", "Lv"), ("期問", "期間"), ("シヨー", "ショー"), ("ンョー", "ショー"),
    ("增やす", "増やす"), ("受取何能", "受取可能"), ("受(取何能", "受取可能"),
    ("ホワイトポード", "ホワイトボード"), ("スリーサズ", "スリーサイズ"),
    ("プロデューサーFxn", "プロデューサーExp"), ("ステータスアップー覧", "ステータスアップ一覧"),
    ("未满", "未満"), ("满身创澳", "満身創痍"), ("霸子", "霧子"), ("斑鳩ル力", "斑鳩ルカ"),
    ("W.1.N.G.", "W.I.N.G."), ("ー緒に", "一緒に"), ("焼き付くー瞬", "焼き付く一瞬"),
    ("ー目で", "一目で"), ("第3弹", "第3弾"), ("実績獲得状沉", "実績獲得状況"),
    ("大富豪で遊心", "大富豪で遊ぶ"), ("報酬州", "報酬"), ("Lッ.", "Lv."),
    ("年齢", "年齢"), ("年齡", "年齢"), ("ハ宮", "八宮"), ("初期值", "初期値"),
)
# Dialog titles drawn larger than ordinary text; the renderer itself stops at 96 px.
# Animated banners and stamps (レッスン成功, ステージ大成功, 終了) are taller and stay untranslated.
_TALL_TITLES = frozenset({"追加営業が発生!"})
_KATAKANA_PROLONG = re.compile(r"([ァ-ヺ])一(?![一-龯0-9])")
_HIRAGANA_PROLONG = re.compile(r"([ぁ-ん])一([んっ])")
_OCR_PLUS_PERCENT = re.compile(r"十(\d+%)")
# Whole-line misreads of short 283 Stage words: a dropped or changed kana, or 十/ナ/キ read for the plus sign.
_WHOLE_LINE_FIXES = (
    (re.compile(r"[十ナキ+]?[テデラ]?ク[ニエ][ッソリタク59]?[クグ]"),
     lambda m: ("+テクニック" if m[0][0] in "十ナキ+" else "テクニック") if len(m[0]) >= 4 else m[0]),
    (re.compile(r"[7フ]ニック"), lambda m: "テクニック"),
    (re.compile(r"フ[オォ]"), lambda m: "フォト"),
    (re.compile(r"283ステー"), lambda m: "283ステージ"),
    (re.compile(r"[十ナ+]センス"), lambda m: "+センス"),
    (re.compile(r"[ソゾ]{0,2}[ー一]?ン未[使便]用"), lambda m: "ゾーン未使用"),
    (re.compile(r"[ソゾ]ーン(\d+(?:[.,]\d+)?倍)"), lambda m: "ゾーン" + m[1].replace(",", ".")),
    (re.compile(r"スライドで.{1,3}を変更"), lambda m: "スライドで順番を変更"),
    (re.compile(r"[日目][標槽棵様]まであと|日様はであと"), lambda m: "目標まであと"),
    (re.compile(r"特[理雅姓线辣]"), lambda m: "特殊"),
)
# A card name: 【title】idol, possibly cut at the left edge. Translated when the title is Latin, a cut-off digit
# or a known term; a Japanese title without a translation keeps the whole name in Japanese.
_CARD_NAME = re.compile(r"(.*)】(.+)")


def normalize_ocr_typos(text: str) -> str:
    """Apply deterministic fixes for verified PP-OCR misreads."""
    for wrong, right in _OCR_FIXES:
        if wrong in text:
            text = text.replace(wrong, right)
    if "十" in text:
        text = _OCR_PLUS_PERCENT.sub(r"+\1", text)
    if "一" in text:
        text = _KATAKANA_PROLONG.sub(r"\1ー", text)
        text = _HIRAGANA_PROLONG.sub(r"\1ー\2", text)
    if len(text) <= 12:
        for pattern, fix in _WHOLE_LINE_FIXES:
            if pattern.fullmatch(text):
                return fix(pattern.fullmatch(text))
    return text


def _translate_once(word, lookup, template_lookup):
    if word.isascii():
        return None
    exact = mission_text(word) or lookup(word)
    if exact:
        return exact
    # Allow a terminal mark to be recognized separately from its sentence.
    if word.endswith(("。", "!", "?")):
        stem = lookup(word[:-1])
        if stem:
            return stem.rstrip("。！？!?") + {"!": "！", "?": "？", "。": "。"}[word[-1]]
    if "】" in word and (m := _CARD_NAME.fullmatch(word)) and (idol := ALL_IDOL_NAMES.get(m[2])):
        title = m[1].lstrip("【")
        known = title if title.isascii() else lookup(title)
        if known:
            return f"{'【' if m[1].startswith('【') else ''}{known}】{idol}"
    return dynamic_text(word, lookup) or template_lookup(word) or stage_effect_text(word) or skill_text(
        word, lookup, template_lookup, allow_whole_template=False
    )


def _translate(word, lookup, template_lookup=None):
    if template_lookup is None:
        template_lookup = lambda _w: None  # noqa: E731
    direct = _translate_once(word, lookup, template_lookup)
    if direct:
        return direct
    fixed = normalize_ocr_typos(word)
    if fixed != word:
        return _translate_once(fixed, lookup, template_lookup)
    return None


def _split_translation(target, left_width, right_width):
    """Keep numbers and Latin names intact when reflowing a translated paragraph."""
    ideal = len(target) * left_width / (left_width + right_width)
    breaks = [i for i in range(1, len(target))
              if target[i] not in "，。！？、：；）】」,!?:;)"
              and not re.fullmatch(r"[A-Za-z0-9.,%/]+", target[i - 1:i + 1])]
    if not breaks:
        return None
    # Prefer a break after a comma; NFKC dictionary values carry the ASCII comma.
    cut = min(breaks, key=lambda i: abs(i - ideal) - (2 if target[i - 1] in "，。；、,;" else 0))
    return target[:cut].strip(), target[cut:].strip()


def _split_translation_n(target, widths):
    if len(widths) == 2:
        return _split_translation(target, widths[0], widths[1])
    if len(widths) == 3:
        first_split = _split_translation(target, widths[0], widths[1] + widths[2])
        if not first_split or not all(first_split):
            return None
        second_split = _split_translation(first_split[1], widths[1], widths[2])
        if not second_split or not all(second_split):
            return None
        return first_split[0], second_split[0], second_split[1]
    return None


def _rejoin(rows, translate):
    """Only rejoin neighboring fragments if their complete text has a translation."""
    consumed = set()
    for i, (first, start, known) in enumerate(rows):
        if first in consumed or start.endswith(("。", "!", "?")):
            continue
        x, y, w, h = first
        for j in range(i + 1, len(rows)):
            second, end, other_known = rows[j]
            a, b, c, d = second
            if b - y > h * 1.75:
                break
            if second in consumed or (known and other_known):
                continue
            same_row_height = abs(h - d) <= min(h, d) * 0.4
            inline = same_row_height and abs(y - b) <= h * 0.3 and -2 <= a - x - w <= h * 0.65
            reverse = same_row_height and abs(y - b) <= h * 0.3 and -2 <= x - a - c <= h * 0.65
            wrapped = (
                w >= 4 * h
                and abs(x - a) <= h
                and abs(h - d) <= min(h, d) * 0.5
                and b - y >= min(h, d) * 0.5
                and -h * 0.45 <= b - y - h <= h * 0.75
            )
            if not (inline or reverse or wrapped):
                continue
            combined = end + start if reverse else start + end
            target = translate(combined)
            if target and target != combined:
                if inline or reverse:
                    yield joined_label([first, second], target, control="action" if w + c < 365 else "")
                    consumed.update((first, second))
                    break
                parts = _split_translation_n(target, (w, c))
                if parts and all(parts):
                    yield Label(first, parts[0], "left", "help_line")
                    yield Label(second, parts[1], "left", "help_line")
                    consumed.update((first, second))
                    break
            if wrapped:
                matched_three = False
                for k in range(j + 1, len(rows)):
                    third, tail, third_known = rows[k]
                    e, f, g, l = third
                    if f - b > d * 1.75:
                        break
                    if (third in consumed or third_known
                            or abs(d - l) > min(d, l) * 0.5
                            or abs(x - e) > h
                            or f - b < min(d, l) * 0.5
                            or not (-d * 0.45 <= f - b - d <= d * 0.75)):
                        continue
                    combined3 = combined + tail
                    target3 = translate(combined3)
                    if not target3 or target3 == combined3:
                        continue
                    parts3 = _split_translation_n(target3, (w, c, g))
                    if not parts3 or not all(parts3):
                        continue
                    yield Label(first, parts3[0], "left", "help_line")
                    yield Label(second, parts3[1], "left", "help_line")
                    yield Label(third, parts3[2], "left", "help_line")
                    consumed.update((first, second, third))
                    matched_three = True
                    break
                if matched_three:
                    break
    for box, word, target in rows:
        if box not in consumed and target and word != target:
            prose = len(word) > 13 or box[2] > 365
            yield Label(box, target, "left" if prose else "center", "" if prose else "action")


def fallback_labels(readings, image, scene, lit_only=False):
    """lit_only: the page may sit under a dialog or carry dimmed rows; skip unlit text."""
    tables = local_terms()
    use_local = bool(tables)
    joined = local_joined_terms() if use_local else {}
    story_lookup = local_story_lookup if use_local else (lambda _k: None)

    def lookup(word):
        return (
            SHARED_TERMS.get(word)
            or BODY.get(word)
            or TOPICS.get(word)
            or BUILT_IN_IDOL_NAMES.get(word)
            or tables.get(word)
            or joined.get(word)
            or story_lookup(word)
        )

    template_lookup = (lambda word: match_local_template(word, lookup)) if use_local else (lambda _w: None)

    def translate(word):
        return _translate(word, lookup, template_lookup)

    def visible(box):
        # Shaded background labels should not be repainted as foreground UI.
        x, y, w, h = box
        return (bool(scene) and not lit_only) or image.crop((x, y, x + w, y + h)).convert("L").getextrema()[1] >= 155

    rows = []
    for box, word in readings:
        tall = word in _TALL_TITLES or normalize_ocr_typos(word) in _TALL_TITLES
        if not word or not (12 <= box[3] <= (96 if tall else 58) and 18 <= box[2] <= 1200):
            continue
        rows.append((box, word, translate(word)))
    rows.sort(key=lambda item: (item[0][1], item[0][0]))
    for label in _rejoin(rows, translate):
        if visible(label.box):
            if not label.control and scene == "shared_help":
                label = Label(label.box, label.text, label.align, "help_line")
            yield label
