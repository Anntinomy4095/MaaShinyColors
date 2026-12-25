"""Whole-line UI patterns for normalized OCR, independent of page layout."""

import re
from collections.abc import Callable

from agent.core.immersive_dictionary import ALL_IDOL_NAMES, BUILT_IN_IDOL_NAMES
from agent.core.immersive_stage_effects import stage_effect_text


_NUMBER = r"(?:[0-9]{1,3}(?:,[0-9]{3}){1,4}|[0-9]{1,12})"
_FLOAT = r"[0-9]+(?:\.[0-9]+)?"
_DIGITS = re.compile(r"\d+(?:\.\d+)?")
_UNITS = {"回": "次", "個": "个", "枚": "张", "件": "项", "人": "人", "名": "名", "枠": "格", "本": "本"}
_FIELDS = {
    "所持数": "持有数量", "現在の所持数": "当前持有数量", "所持": "持有", "所持上限": "持有上限",
    "必要数": "所需数量", "獲得数": "获得数量", "交換上限": "兑换上限", "購入上限": "购买上限",
    "達成度": "进度", "達成率": "完成率", "進捗": "进度", "選択中": "已选择", "選択数": "已选数量",
    "挑戦回数": "挑战次数", "残り回数": "剩余次数", "残り": "剩余", "あと": "还差",
}
_COUNT = re.compile(rf"({'|'.join(_FIELDS)}):?({_NUMBER}(?:/{_NUMBER})?)([回個枚件人名枠本%]?)")
_TIMER = re.compile(
    r"(?:あと|残り(?:時間)?|終了まで(?:あと)?):?"
    r"(?:([0-9]{1,4}日)?([0-9]{1,3}時間)?([0-9]{1,2}分)?([0-9]{1,2}秒)?|([0-9]{1,3}:[0-5][0-9](?::[0-5][0-9])?))"
)
_DATE = re.compile(
    r"(開催期間|交換期間|受取期限|有効期限|期限):?"
    r"((?:[0-9]{4}/)?[0-9]{1,2}/[0-9]{1,2})([0-9]{2}:[0-5][0-9])?(?:まで)?"
)
_SUFFIXES = {
    "について": "关于{}", "とは": "{}介绍", "とは?": "什么是{}？", "の使い方": "{}的使用方法",
    "の遊び方": "{}玩法", "の獲得方法": "{}的获取方法", "の入手方法": "{}的获取方法",
    "の設定": "{}设置", "を設定": "设置{}", "の詳細": "{}详情", "の一覧": "{}一览",
    "を選択": "选择{}", "を選択してください": "请选择{}", "を選んでください": "请选择{}",
    "を設定してください": "请设置{}", "がありません": "没有{}", "が足りません": "{}不足",
}
_SUBJECT = re.compile(r"(.{1,38})(" + "|".join(map(re.escape, _SUFFIXES)) + r")(。?)")
_SELECT = re.compile(r"(.{1,38})を([0-9]{1,3})([個枚件人名枠本])(まで)?選択してください(。?)")

_UNIT_NAMES = {
    "イルミネ": "illumine", "イルミネーションスターズ": "illumination STARS",
    "放クラ": "放课后", "放課後クライマックスガールズ": "放课后Climax Girls",
    "アンティーカ": "L'Antica",
    "アルスト": "ALSTRO", "アルストロメリア": "ALSTROEMERIA",
    "ストレイ": "Straylight", "ストレイライト": "Straylight",
    "ノクチル": "noctchill",
    "シーズ": "SHHis",
    "コメティック": "CoMETIK",
}
_KEYWORDS = {
    "アイドル": "偶像",
    "トップモデル": "顶级模特",
    "プロダンサー": "职业舞者",
    "リーダーシップ": "领袖气质",
    "カリスマ": "魅力领袖",
}
_STAT_NAMES = {
    "Vocal": "Vocal", "Dance": "Dance", "Visual": "Visual",
    "ボーカル": "歌唱", "ダンス": "舞蹈", "ビジュアル": "表现",
    "メンタル": "精神", "全属性": "全属性", "全観客": "全体观众",
    "全ユニット": "全体队伍", "自身": "自身",
    "Vo": "Vo", "Da": "Da", "Vi": "Vi", "Me": "Me", "SP": "SP", "体力": "体力",
}
_BUFF_TERMS = {
    "リラックス": "放松", "注目度": "关注度", "ダメージカット": "减伤",
    "メンタルダメージカット": "精神减伤", "興味": "兴趣", "回避": "回避",
    "パッシブスキル発動率": "被动技能发动率", "思い出ゲージ": "回忆槽",
    "リアクション回避率": "反应回避率", "ステータス効果": "属性效果",
    "パッシブスキル強化": "被动技能强化", "交換数": "换牌数", "アピール倍率": "表现倍率",
    "瞳の輝き": "眼眸光辉", "魅了": "魅惑", "熱狂": "狂热", "フレキシブル": "灵活",
}
_MASTERY_LESSON = {
    "ボーカル": "歌唱", "ダンス": "舞蹈", "ビジュアル": "形象",
    "ラジオ": "广播", "トーク": "谈话", "雑誌": "杂志", "ユニット": "组合",
    "テンション": "情绪", "体力": "体力", "メンタル": "精神", "撮影": "拍摄",
}
_MASTERY_TARGET = {
    "Vo": "Vo", "Da": "Da", "Vi": "Vi", "Me": "Me", "SP": "SP",
    "体力": "体力", "上限": "上限",
    "Vo上限": "Vo上限", "Da上限": "Da上限", "Vi上限": "Vi上限", "Me上限": "Me上限",
}
_KNOWHOW_TAG_ZH = {
    "SP": "SP", "Vo": "Vo", "Da": "Da", "Vi": "Vi", "Me": "Me",
    "思い出高": "高回忆", "思い出低": "低回忆", "思い出高&低": "高低回忆",
}
_KNOWHOW_BASES = {
    "オールラウンダー": "全才",
    "エキシビションマッチ": "表演赛",
    "アピールUP": "Appeal UP",
    "はづきさんの絆": "叶月的羁绊",
    "交換数UP": "换牌数UP",
    "パーフェクトリィ": "完美主义",
    "ロマンチスト": "浪漫主义者",
    "ライブスキル生成": "生成演出技能",
    "ノウハウブック獲得時、ノウハウ発現確率がUP": "获得技能书时，技能激发概率UP",
    '『say"Halo"』編でのベストアドバイスの抽選確率がスキルLv.に応じて大きく増加':
        '『say"Halo"』篇中最佳建议的抽选概率随技能Lv.大幅提升',
    "全観客の興味変動無効以外のステータス効果を解除": "解除全体观众除兴趣变动无效外的属性效果",
    "ごくごく稀に現在の興味値に関わらず一気に満足させる": "极低概率无视当前兴趣值直接令其满足",
}
_LIMIT_STAT_NAMES = {
    "Vocal": "歌唱",
    "Dance": "舞蹈",
    "Visual": "表现",
    "メンタル": "精神",
    "Vo": "歌唱",
    "Da": "舞蹈",
    "Vi": "表现",
    "Me": "精神",
}
_ADVICE_KINDS = {
    "ベスト": "最佳", "ボーカル": "歌唱", "ダンス": "舞蹈",
    "ビジュアル": "表现", "メンタル": "精神", "お仕事": "工作",
    "ひらめき": "灵感", "限界突破": "突破极限",
}
_STAY_LEVELS = {
    "極小": "极小", "小": "小", "中": "中", "大": "大", "特大": "特大",
}
_MASTERY_EXT_PREFIX = {
    "オーディション": "试镜",
    "ノウハウ発現": "技能激发",
    "ベストアドバイス": "最佳建议",
    "ビジュアルアドバイス": "表现建议",
    "ボーカルアドバイス": "歌唱建议",
    "ダンスアドバイス": "舞蹈建议",
    "メンタルアドバイス": "精神建议",
    "お仕事アドバイス": "工作建议",
    "ひらめきアドバイス": "灵感建议",
    "限界突破アドバイス": "突破极限建议",
}
_APPEAR_ACT = {
    "ラジオ": "广播",
    "トークイベント": "谈话活动",
    "撮影": "拍摄",
    "雑誌": "杂志",
    "レッスン": "课程",
}
_TRAIL_TAG = re.compile(r"(\[[^\[\]]{1,64}\])$")
_COND_INNER = re.compile(r"^\[条件:(.+)\]$")
_COND_ASSIGNED = re.compile(r"^(.+)が付与されている場合$")
_COND_UNIT_ONLY = re.compile(r"^(.+)から(.+)のみがライブに参加$")
_COND_UNIT_ALL = re.compile(r"^(.+)全員がライブに参加(?:している場合)?$")
_COND_UNIT_ONE = re.compile(r"^(.+?)1人以上がライブに参加(?:している場合)?$")
_COND_UNIT_OR_ALL = re.compile(r"^(.+?)又は(.+?)全員がライブに参加(?:している場合)?$")
_COND_UNIT_MULT = re.compile(r"^(.+?)全員のアピール倍率UPが付与されている場合$")
_COND_HIST_COUNT = re.compile(r"^履歴に(.+?)([0-9]{1,2})ジャンル(以上|以下)$")
_COND_HIST_HAS = re.compile(r"^履歴に(.+)がある場合$")
_COND_STACKS = re.compile(r"^(.+?)が([0-9]{1,2})[個つ]以上付与されている場合$")
_COND_HIST_UNIT = re.compile(r"^履歴に(.+?)のアイドルが([0-9]{1,2})人以上ある場合$")
_COND_IDOL_MULT = re.compile(r"^(.+?)のアピール倍率UPが付与されている場合$")
_COND_COMPOUND = re.compile(
    r"^([0-9]{1,2}ターン(?:以前|以降|目)|回復回数[0-9]{1,2}回以上|メンタル[0-9]{1,3}%(?:以上|以下)|最大メンタル[0-9]{1,6}以上)(.+)$"
)
_STAGE_IDOL_SCORE = re.compile(rf"^(.+?)得点時、(テクニック|センス)([+×-]{_FLOAT})$")
_STAGE_REMAIN_REROLL = re.compile(rf"^残り変更回数([0-9]{{1,2}})(以上|以下)で(テクニック|センス)([+×-]{_FLOAT})$")
_STAGE_NUMBER_SCORE = re.compile(rf"^ナンバーカード得点時、(テクニック|センス)([+×-]{_FLOAT})$")


def dynamic_text(word: str, lookup: Callable[[str], str | None]) -> str | None:
    """Keep each number verbatim and only compose phrases with a known noun."""
    if word.isascii() or len(word) > 90:
        return None
    if m := re.fullmatch(r"早送り[×x]([1-9][0-9]?)", word):
        return f"快进×{m[1]}"
    if m := re.fullmatch(r"([1-9])倍速", word):
        return f"{m[1]}倍速"
    if m := re.fullmatch(r"([0-9]{1,2})ターン目残り([0-9]{1,2})ターン", word):
        return f"第{m[1]}回合 剩{m[2]}回合"
    if m := re.fullmatch(r"スライドで交換あと([0-9]{1,2})回", word):
        return f"滑动换牌 剩{m[1]}次"
    if m := re.fullmatch(r"イベント参加で(.+?)GET!!", word):
        if idol := ALL_IDOL_NAMES.get(m[1]):
            return f"参加活动获得{idol}!!"
    if m := re.fullmatch(r"すべての(.+?)", word):
        if idol := ALL_IDOL_NAMES.get(m[1]):
            return f"所有{idol}"
    if m := re.fullmatch(r"シーズン([1-9])で解放", word):
        return f"第{m[1]}季解锁"
    if m := re.fullmatch(r"フェス参加権を([1-9][0-9]?)消費します", word):
        return f"消耗{m[1]}次Fes参加权"
    if m := re.fullmatch(r"(変更する|確定する)残([0-9]{1,2})", word):
        return f"{'更换' if m[1] == '変更する' else '确定'} 剩{m[2]}"
    if m := re.fullmatch(r"残([0-9]{1,2})", word):
        return f"剩{m[1]}"
    if any(k in word for k in ("センス", "テクニック", "チャージ:", "フォトカード", "ストレート", "メンタル", "経験", "変更回数", "得点時")):
        if stage_eff := stage_effect_text(word):
            return stage_eff
    if m := re.fullmatch(r"(Vocal|Dance|Visual)担当", word):
        return f"{_LIMIT_STAT_NAMES[m[1]]}担当"
    if m := re.fullmatch(rf"審査員の興味({_FLOAT})倍", word):
        return f"评委兴趣{m[1]}倍"
    if m := re.fullmatch(r"SP獲得\(([+-][0-9]{1,3})\)", word):
        return f"获得SP({m[1]})"
    if m := re.fullmatch(r"ノービス目標達成\((Vo|Da|Vi|Me|SP)\)", word):
        return f"新手目标达成({m[1]})"
    if m := re.fullmatch(r"成功目標:([0-9,]+)", word):
        return f"成功目标：{m[1]}"
    if m := re.fullmatch(r"大成功目標:([0-9,]+)", word):
        return f"大成功目标：{m[1]}"
    if m := re.fullmatch(r"フォトライブラリーの残り枚数が([0-9]{1,3})枚以下の場合、(テクニック|センス)([+-][0-9]+)", word):
        return f"照片库剩余张数{m[1]}张以下时，{'技巧' if m[2] == 'テクニック' else '感性'}{m[3]}"
    if m := re.fullmatch(r"第([1-9][0-9]{0,2})弾", word):
        return f"第{m[1]}弹"
    if m := re.fullmatch(r"コミュニケーションレベル([0-9]{1,3})で解放", word):
        return f"交流等级{m[1]}解锁"
    if m := re.fullmatch(r"レベル([0-9]{1,3})で解放", word):
        return f"等级{m[1]}解锁"
    if m := re.fullmatch(r"Pレベル([0-9]{1,3})", word):
        return f"P等级{m[1]}"
    if m := re.fullmatch(r"([1-9][0-9]{0,2}(?:,[0-9]{3})*|[1-9][0-9]*)位", word):
        return f"第{m[1]}名"
    if m := re.fullmatch(r"([0-9]{1,3}(?:,[0-9]{3})*)/時間", word):
        return f"{m[1]}/小时"
    if m := re.fullmatch(r"ミッション達成数\s*([0-9]{1,3}/[0-9]{1,3})", word):
        return f"已完成任务 {m[1]}"
    if m := re.fullmatch(r"((?:[0-9]{4}/)?[0-9]{1,2}/[0-9]{1,2})\s*([0-9]{2}:[0-5][0-9])まで", word):
        return f"{m[1]} {m[2]}前"
    if m := re.fullmatch(r"背景「(.+?)\(([^()]+)\)」", word):
        if idol := ALL_IDOL_NAMES.get(m[1]):
            return f"背景「{idol}（{m[2]}）」"
    if ("×" in word or "x" in word or "X" in word) and (m := re.fullmatch(r"(.+?)[×xX]([0-9]{1,3}(?:,[0-9]{3})*)", word)):
        from agent.core.immersive_menu_text import _item_name
        if item_zh := _item_name(m[1]):
            return f"{item_zh} ×{m[2]}"
    if m := re.fullmatch(r"(ユニット|グループ|シーズン|ステージ|レッスン)([0-9]{1,3})", word):
        return {"ユニット": "队伍", "グループ": "分组", "シーズン": "赛季",
                "ステージ": "舞台", "レッスン": "课程"}[m[1]] + m[2]
    if m := _TIMER.fullmatch(word):
        duration = "".join(m.groups(default=""))
        return "剩" + duration.replace("日", "天").replace("時間", "小时") if duration else None
    if m := _COUNT.fullmatch(word):
        return _FIELDS[m[1]] + m[2] + _UNITS.get(m[3], m[3])
    if m := _DATE.fullmatch(word):
        title = {"開催期間": "活动时间", "交換期間": "兑换时间", "受取期限": "领取截止",
                 "有効期限": "有效期至", "期限": "截止"}[m[1]]
        return f"{title} {m[2]}" + (f" {m[3]}" if m[3] else "")
    if m := _SELECT.fullmatch(word):
        if subject := lookup(m[1]):
            return ("最多选择" if m[4] else "请选择") + m[2] + _UNITS[m[3]] + subject + m[5]
    if m := _SUBJECT.fullmatch(word):
        if subject := lookup(m[1]):
            return _SUFFIXES[m[2]].format(subject) + m[3]
    return None


def _translate_who(token: str, lookup: Callable[[str], str | None]) -> str | None:
    return ALL_IDOL_NAMES.get(token) or _UNIT_NAMES.get(token) or lookup(token)


def _translate_idol_list(expr: str) -> str | None:
    parts = expr.split("、")
    if not parts or len(parts) > 6:
        return None
    translated = [ALL_IDOL_NAMES.get(p) for p in parts]
    if all(translated):
        return "、".join(t for t in translated if t is not None)
    return None


def _translate_keywords(expr: str) -> str | None:
    parts = expr.split("、")
    if not parts or len(parts) > 4:
        return None
    translated = [_KEYWORDS.get(p) for p in parts]
    if all(translated):
        return "、".join(t for t in translated if t is not None)
    return None


def _translate_buff_expr(expr: str, lookup: Callable[[str], str | None]) -> str | None:
    if expr in _BUFF_TERMS:
        return _BUFF_TERMS[expr]
    if translated := lookup(expr):
        return translated
    if m := re.fullmatch(r"(Vocal|Dance|Visual|メンタル|全属性|パッシブスキル発動率|注目度|興味|思い出ゲージ)(UP|DOWN)", expr):
        base = _STAT_NAMES.get(m[1]) or _BUFF_TERMS.get(m[1])
        if base:
            return f"{base}{m[2]}"
    if expr.endswith("効果"):
        stem = expr[:-2]
        base = _BUFF_TERMS.get(stem) or lookup(stem)
        if base:
            return f"{base}效果"
    return None


def _translate_condition(cond: str, lookup: Callable[[str], str | None], _depth: int = 0) -> str | None:
    if cond == "ライブスキルが生成されている場合":
        return "已生成演出技能时"
    if cond == "魅了を観客に付与している場合":
        return "已对观众赋予魅惑时"
    if cond == "注目度UPリアクション回避率UPが付与されている場合":
        return "持有关注度UP与反应回避率UP时"
    if cond == "注目度UP又は注目度DOWNが付与されている場合":
        return "持有关注度UP或关注度DOWN时"
    if re.fullmatch(r"パッシブスキル発動率UP(?:又は)?強化が付与されている場合", cond):
        return "持有被动技能发动率UP或强化时"
    if m := re.fullmatch(r"VoDaViUP全てが([0-9]{1,2})個以上付与されている場合", cond):
        return f"Vo/Da/Vi UP全部持有{m[1]}个以上时"
    if m := re.fullmatch(r"(Vocal|Dance|Visual)又は(Vocal|Dance|Visual)ポジション担当に編成している場合", cond):
        return f"编入{_LIMIT_STAT_NAMES[m[1]]}或{_LIMIT_STAT_NAMES[m[2]]}站位时"
    if m := re.fullmatch(r"キーワード(.+)", cond):
        if kw := _translate_keywords(m[1]):
            return f"关键词:{kw}"
    if m := re.fullmatch(r"編成アイドルの所属ユニットが([1-9])種類(以上|以下)(?:又は([1-9])種類)?", cond):
        return f"编队偶像所属组合{m[1]}种{m[2]}" + (f"或{m[3]}种" if m[3] else "")
    if m := re.fullmatch(r"編成ユニットが([0-9]{1,2})種類(以上|以下)(.*)", cond):
        head_zh = f"编成组合{m[1]}种{m[2]}"
        if not m[3]:
            return head_zh
        if _depth == 0 and (tail_zh := _translate_condition(m[3], lookup, 1)):
            return f"{head_zh}且{tail_zh}"
    if m := re.fullmatch(r"観客([1-9])", cond):
        return f"观众{m[1]}"
    if m := re.fullmatch(r"([1-9])位", cond):
        return f"第{m[1]}名"
    if m := re.fullmatch(r"([0-9]{1,2})ターン以前", cond):
        return f"第{m[1]}回合前"
    if m := re.fullmatch(r"([0-9]{1,2})ターン以降", cond):
        return f"第{m[1]}回合后"
    if m := re.fullmatch(r"([0-9]{1,2})ターン目", cond):
        return f"第{m[1]}回合"
    if m := re.fullmatch(r"([0-9]{1,2})ターン以降履歴に([0-9]{1,2})ジャンル(以上|以下)", cond):
        return f"第{m[1]}回合后履历{m[2]}种{m[3]}"
    if m := re.fullmatch(r"メンタル([0-9]{1,3})%(以上|以下)", cond):
        return f"精神{m[1]}%{m[2]}"
    if m := re.fullmatch(r"メンタル([0-9]{1,3})%以上([0-9]{1,3})%以下", cond):
        return f"精神{m[1]}%以上{m[2]}%以下"
    if m := re.fullmatch(r"最大メンタル([0-9]{1,6})以上(?:メンタル([0-9]{1,3})%(以上|以下))?", cond):
        return f"最大精神{m[1]}以上" + (f"且精神{m[2]}%{m[3]}" if m[2] else "")
    if m := re.fullmatch(r"回復回数([0-9]{1,2})回以上", cond):
        return f"回复次数{m[1]}次以上"
    if m := _COND_STACKS.fullmatch(cond):
        if inner := _translate_buff_expr(m[1], lookup):
            return f"持有{m[2]}个以上{inner}时"
    if m := _COND_UNIT_MULT.fullmatch(cond):
        if unit := _UNIT_NAMES.get(m[1]):
            return f"持有{unit}全员的表现倍率UP时"
    if m := _COND_IDOL_MULT.fullmatch(cond):
        if idol := ALL_IDOL_NAMES.get(m[1]):
            return f"持有{idol}的表现倍率UP时"
    if m := _COND_ASSIGNED.fullmatch(cond):
        if inner := _translate_buff_expr(m[1], lookup):
            return f"持有{inner}效果时" if not inner.endswith("效果") else f"持有{inner}时"
    if m := _COND_UNIT_ONLY.fullmatch(cond):
        unit = _UNIT_NAMES.get(m[1]) or lookup(m[1])
        idol = ALL_IDOL_NAMES.get(m[2]) or lookup(m[2])
        if unit and idol:
            return f"{unit}仅{idol}参演时"
    if m := _COND_UNIT_ONE.fullmatch(cond):
        if unit := _UNIT_NAMES.get(m[1]):
            return f"{unit}1人以上参演时"
    if m := _COND_UNIT_OR_ALL.fullmatch(cond):
        u1, u2 = _UNIT_NAMES.get(m[1]), _UNIT_NAMES.get(m[2])
        if u1 and u2:
            return f"{u1}或{u2}全员参演时"
    if m := _COND_UNIT_ALL.fullmatch(cond):
        if unit := (_UNIT_NAMES.get(m[1]) or lookup(m[1])):
            return f"{unit}全员参演时"
    if m := re.fullmatch(r"(.+?)(いずれか)?がライブに参加(?:している場合)?", cond):
        if idols := _translate_idol_list(m[1]):
            return f"{idols}{'任一人' if m[2] else ''}参演时"
    if m := _COND_HIST_UNIT.fullmatch(cond):
        if unit := _UNIT_NAMES.get(m[1]):
            return f"履历中有{unit}偶像{m[2]}人以上时"
    if m := re.fullmatch(r"(履歴に)?([0-9]{1,2})ジャンル(以上|以下)", cond):
        return f"{'履历' if m[1] else ''}{m[2]}种属性{m[3]}"
    if m := _COND_HIST_COUNT.fullmatch(cond):
        if who := _translate_who(m[1], lookup):
            return f"履历中有{who}{m[2]}种{m[3]}"
    if m := re.fullmatch(r"履歴に(.+?)(いずれか)?が(?:([0-9]{1,2})個以上)?ある場合", cond):
        who = _translate_who(m[1], lookup) or _translate_idol_list(m[1])
        if who:
            return f"履历中有{who}{'任一人' if m[2] else ''}{f'达{m[3]}个以上' if m[3] else ''}时"
    if m := _COND_HIST_HAS.fullmatch(cond):
        if who := _translate_who(m[1], lookup):
            return f"履历中有{who}时"
    if m := re.fullmatch(r"スター([0-9]{1,2})以上([0-9]{1,2})以下", cond):
        return f"星数{m[1]}以上{m[2]}以下"
    if m := re.fullmatch(r"スター([0-9]{1,2})以上", cond):
        return f"星数{m[1]}以上"
    if m := re.fullmatch(r"経過ターンが(短い|長い)ほど効果UP", cond):
        return f"经过回合越{'短' if m[1] == '短い' else '长'}效果越高"
    if m := re.fullmatch(r"思い出ゲージが(少ない|多い)ほど効果UP", cond):
        return f"回忆槽越{'少' if m[1] == '少ない' else '多'}效果越高"
    if _depth == 0 and (m := _COND_COMPOUND.fullmatch(cond)):
        left = _translate_condition(m[1], lookup, 1)
        right = _translate_condition(m[2], lookup, 1)
        if left and right:
            return f"{left}且{right}"
    if _depth == 0 and "又は" in cond:
        left_raw, right_raw = cond.split("又は", 1)
        left = _translate_condition(left_raw, lookup, 1)
        right = _translate_condition(right_raw, lookup, 1)
        if left and right:
            return f"{left}或{right}"
    return None


def _translate_tag(tag: str, lookup: Callable[[str], str | None]) -> str | None:
    if m := _COND_INNER.fullmatch(tag):
        if cond := _translate_condition(m[1], lookup):
            return f"[条件:{cond}]"
        return None
    if m := re.fullmatch(r"\[キーワード:(.+?)\]", tag):
        if kw := _translate_keywords(m[1]):
            return f"[关键词:{kw}]"
    if m := re.fullmatch(r"\[グループ:(.+?)\]", tag):
        grp_zh = lookup(m[1]) or (m[1] if all(ord(c) < 128 or c in "♡★☆♪∞・" for c in m[1]) else None)
        if grp_zh:
            return f"[分组:{grp_zh}]"
    if m := re.fullmatch(r"\[確率:([0-9]{1,3}(?:\.[0-9])?)%\]", tag):
        return f"[概率:{m[1]}%]"
    if m := re.fullmatch(r"\[最大:([0-9]{1,2})回\]", tag):
        return f"[最多:{m[1]}次]"
    if m := re.fullmatch(r"\[([0-9]{1,2})回\]", tag):
        return f"[{m[1]}次]"
    if m := re.fullmatch(r"\[([0-9]{1,2})ターン\]", tag):
        return f"[{m[1]}回合]"
    if m := re.fullmatch(r"\[コスト:([0-9]{1,2})\]", tag):
        return f"[消耗:{m[1]}]"
    if m := re.fullmatch(r"\[(Vocal|Dance|Visual|メンタル|Vo|Da|Vi|Me)強化\]", tag):
        return f"[{_LIMIT_STAT_NAMES[m[1]]}强化]"
    if m := re.fullmatch(r"\[消去:(Vocal|Dance|Visual|Vo|Da|Vi|メンタル)(UP|DOWN)\]", tag):
        return f"[消除:{_STAT_NAMES[m[1]]}{m[2]}]"
    if m := re.fullmatch(r"\[(?:メンタル|Me)が(少ない|多い)(?:ほど|程)効果UP\]", tag):
        return f"[精神越{'少' if m[1] == '少ない' else '多'}效果越高]"
    if m := re.fullmatch(r"\[注目度が(高い|低い)(?:ほど|程)効果UP\]", tag):
        return f"[关注度越{'高' if m[1] == '高い' else '低'}效果越高]"
    if m := re.fullmatch(r"\[回避率が(高い|低い)(?:ほど|程)効果UP\]", tag):
        return f"[回避率越{'高' if m[1] == '高い' else '低'}效果越高]"
    if m := re.fullmatch(r"\[思い出ゲージが(少ない|多い)(?:ほど|程)効果UP\]", tag):
        return f"[回忆槽越{'少' if m[1] == '少ない' else '多'}效果越高]"
    if re.fullmatch(r"\[減少値が多い(?:ほど|程)効果UP\]", tag):
        return "[减少量越多效果越高]"
    if m := re.fullmatch(rf"\[PERFECTなら({_FLOAT})倍アピール\]", tag):
        return f"[PERFECT时{m[1]}倍Appeal]"
    return {
        "[リンクアピール]": "[Link Appeal]",
        "[プラスアピール]": "[Plus Appeal]",
        "[チャージアピール]": "[Charge Appeal]",
        "[ダメージを受けるまで]": "[直到受到伤害]",
        "[興味無視]": "[无视兴趣]",
        "[所属ユニットが多いほど効果UP]": "[所属组合越多效果越高]",
        "[スキル履歴が多いほど効果UP]": "[技能履历越多效果越高]",
        "[超過分は思い出ゲージに変換]": "[溢出转为回忆槽]",
        "[超過思い出変換]": "[溢出转为回忆槽]",
        "[魅了強化]": "[魅惑强化]",
        "[回復回数増加で効果UP]": "[回复次数越多效果越高]",
    }.get(tag)


def _translate_simple_skill(
    clause: str,
    lookup: Callable[[str], str | None],
    template_lookup: Callable[[str], str | None] | None = None,
) -> str | None:
    if clause in ("魅了", "瞳の輝き", "熱狂", "フレキシブル"):
        return _BUFF_TERMS[clause]
    if m := re.fullmatch(r"必ず最初に(.+)", clause):
        if inner := _translate_clause(m[1], lookup, template_lookup, True):
            return f"必定最先{inner}"
    if m := re.fullmatch(r"必ず最後に(.+)", clause):
        if inner := _translate_clause(m[1], lookup, template_lookup, True):
            return f"必定最后{inner}"
    if m := re.fullmatch(r"このターンのアピールにデュエット\[([^\]]+)\]を追加", clause):
        target = "编成偶像" if m[1] == "編成アイドル" else _UNIT_NAMES.get(m[1])
        if target:
            return f"本回合表现追加二重唱[{target}]"
    if m := re.fullmatch(r"デュエット\[([^\]]+)\]", clause):
        target = "编成偶像" if m[1] == "編成アイドル" else _UNIT_NAMES.get(m[1])
        if target:
            return f"二重唱[{target}]"
    if m := re.fullmatch(rf"(全観客(?:に|の))?興味({_FLOAT})倍(?:\[([0-9]{{1,2}})ターン\])?(付与)?", clause):
        return (
            f"{'对全体观众' if m[1] else ''}兴趣{m[2]}倍"
            f"{f'[{m[3]}回合]' if m[3] else ''}{'赋予' if m[4] else ''}"
        )
    if m := re.fullmatch(r"(全観客に)?興味限定", clause):
        return f"{'对全体观众' if m[1] else ''}兴趣限定"
    if m := re.fullmatch(r"((?:Vocal|Dance|Visual|メンタル)(?:&(?:Vocal|Dance|Visual|メンタル)){0,3})上限(UP|[+-][0-9]+)", clause):
        stats_zh = "&".join(_LIMIT_STAT_NAMES[p] for p in m[1].split("&"))
        return f"{stats_zh}上限提升" if m[2] == "UP" else f"{stats_zh}上限{m[2]}"
    if m := re.fullmatch(rf"((?:Vocal|Dance|Visual|メンタル)(?:&(?:Vocal|Dance|Visual|メンタル)){{1,3}})({_FLOAT})倍アピール", clause):
        return f"{m[1]}{m[2]}倍Appeal"
    if m := re.fullmatch(r"(ボーカル|ダンス|ビジュアル)アピール([IVX]+|\+*)", clause):
        return f"{_STAT_NAMES[m[1]]}Appeal{m[2]}"
    if m := re.fullmatch(r"(ボーカル|ダンス|ビジュアル|ラジオ|トーク|雑誌)滞在マスタリー", clause):
        return f"{_MASTERY_LESSON[m[1]]}停留精通"
    if m := re.fullmatch(r"(ボーカル|ダンス|ビジュアル|ラジオ|トーク|雑誌)レッスン滞在率が(極小|小|中|大|特大)UP", clause):
        return f"{_MASTERY_LESSON[m[1]]}课停留率{_STAY_LEVELS[m[2]]}幅提升"
    if m := re.fullmatch(
        r"(オーディション|ノウハウ発現|ベストアドバイス|ビジュアルアドバイス|ボーカルアドバイス|ダンスアドバイス|メンタルアドバイス|お仕事アドバイス|ひらめきアドバイス|限界突破アドバイス)"
        r"マスタリー(Vo上限|Da上限|Vi上限|Me上限|Vo|Da|Vi|Me|SP|体力|上限)?(\+{0,3})",
        clause,
    ):
        target = _MASTERY_TARGET.get(m[2], "") if m[2] else ""
        return f"{_MASTERY_EXT_PREFIX[m[1]]}精通{target}{m[3]}"
    if m := re.fullmatch(r"(ボーカル|ダンス|ビジュアル|ラジオ|トーク|雑誌|撮影|ユニット|テンション|体力|メンタル)マスタリー(.+)", clause):
        target = _MASTERY_TARGET.get(m[2])
        if target:
            return f"{_MASTERY_LESSON[m[1]]}精通{target}"
    if clause.startswith("【") and (m := re.fullmatch(r"【([^】]{1,40})】(.{2,10})", clause)):
        title, idol_raw = m.groups()
        if idol_zh := ALL_IDOL_NAMES.get(idol_raw):
            title_zh = lookup(title) or lookup(f"【{title}】")
            if title_zh and title_zh.startswith("【") and title_zh.endswith("】"):
                title_zh = title_zh[1:-1]
            elif not title_zh and title.isascii():
                title_zh = title
            if title_zh:
                out = f"【{title_zh}】{idol_zh}"
                return out if out != clause else None
    if m := re.fullmatch(r"(.+?)との約束", clause):
        if idol := ALL_IDOL_NAMES.get(m[1]):
            return f"与{idol}的约定"
    if m := re.fullmatch(r"特訓([1-4])回目、メモリーブースト([0-9]/[0-9])で解放", clause):
        return f"特训{m[1]}次、记忆强化{m[2]}解锁"
    if m := re.fullmatch(r"思い出Lv\.([1-5])、特訓([1-4])回目で解放", clause):
        return f"回忆Lv.{m[1]}、特训{m[2]}次解锁"
    if m := re.fullmatch(r'(?:新プロデュースシナリオ)?『say"Halo"』編での(.+?)アドバイスの抽選確率がスキルLv\.に応じて(大きく|少し)?増加', clause):
        if kind := _ADVICE_KINDS.get(m[1]):
            degree = "大幅" if m[2] == "大きく" else ("小幅" if m[2] == "少し" else "")
            return f'『say"Halo"』篇中{kind}建议的抽选概率随技能Lv.{degree}提升'
    if m := re.fullmatch(r"一緒に(ラジオ|トークイベント|撮影|雑誌|レッスン)へ出演すると(Vocal|Dance|Visual|メンタル)上限([+-][0-9]+)", clause):
        return f"一起出演{_APPEAR_ACT[m[1]]}时{_LIMIT_STAT_NAMES[m[2]]}上限{m[3]}"
    if m := re.fullmatch(r"テンション最高時に一緒に行動すると(Vocal|Dance|Visual|メンタル)上限([+-][0-9]+)", clause):
        return f"情绪最高时一起行动{_LIMIT_STAT_NAMES[m[1]]}上限{m[2]}"
    if "アピール" in clause and (m := re.fullmatch(r"((?:Vo|Da|Vi)(?:&(?:Vo|Da|Vi)){1,2})アピール([IVX]+|\+*)", clause)):
        return f"{m[1]} Appeal{m[2]}"
    if "アピール" in clause and (m := re.fullmatch(r"(.+?)アピール(\+{0,3}|◎)", clause)):
        if idol := ALL_IDOL_NAMES.get(m[1]):
            return f"{idol}Appeal{m[2]}"
    if "アピール倍率" in clause and (m := re.fullmatch(rf"(.+?)&(.+?)のアピール倍率({_FLOAT})倍UP", clause)):
        i1, i2 = ALL_IDOL_NAMES.get(m[1]), ALL_IDOL_NAMES.get(m[2])
        if i1 and i2:
            return f"{i1}&{i2}的表现倍率+{m[3]}倍"
    if "アピール値" in clause and (m := re.fullmatch(r"思い出ゲージの増加量を([0-9]{1,3})%UP、すべてのアピール値を\+?([0-9]{1,3})%UP", clause)):
        return f"回忆槽增加量+{m[1]}%，全表现值+{m[2]}%"
    if "のアピール値を" in clause and (m := re.fullmatch(r"(.+?)(?:と(.+?))?のアピール値を\+?([0-9]{1,3})%UP", clause)):
        i1 = ALL_IDOL_NAMES.get(m[1])
        i2 = ALL_IDOL_NAMES.get(m[2]) if m[2] else None
        if i1 and (not m[2] or i2):
            return f"{i1}{f'与{i2}' if i2 else ''}的表现值+{m[3]}%"
    if m := re.fullmatch(r"(?:すべての)?アピール値を\+?([0-9]{1,3})%UP", clause):
        return f"{'全' if clause.startswith('すべて') else ''}表现值+{m[1]}%"
    if m := re.fullmatch(r"発動時に思い出ゲージ([0-9]{1,3})%UP", clause):
        return f"发动时回忆槽+{m[1]}%"
    if m := re.fullmatch(r"メンタルキュア([IVX]+|\+*)", clause):
        return f"精神回复{m[1]}"
    if m := re.fullmatch(r"アピール値最大([0-9]{1,3})%UP\[(.+)\]", clause):
        if cond := _translate_condition(m[2], lookup):
            return f"表现力最大{m[1]}%UP[{cond}]"
    if m := re.fullmatch(r"アピール値(最大)?([0-9]{1,3})%UP", clause):
        return f"表现值{'最大' if m[1] else ''}{m[2]}%UP"
    if m := re.fullmatch(r"[’']?([0-9]{2,4})Pカップ(ランクイン)?(\+?)", clause):
        return f"{m[1]}P杯{'入榜' if m[2] else ''}{m[3]}"
    if m := re.fullmatch(r"ランダム効果([0-9]{1,2})個付与", clause):
        return f"赋予{m[1]}个随机效果"
    if m := re.fullmatch(r"気力([+-][0-9]{1,2})", clause):
        return f"气力{m[1]}"
    if m := re.fullmatch(r"パッシブスキル([0-9]{1,3})%強化", clause):
        return f"被动技能强化{m[1]}%"
    if m := re.fullmatch(r"次のターングローアップLv\.([+-][0-9]+)", clause):
        return f"下回合Grow Up Lv.{m[1]}"
    if m := re.fullmatch(r"(リアクション回避率|回避率|注目度)([0-9]{1,3})%(UP|DOWN)", clause):
        return f"{_BUFF_TERMS.get(m[1], m[1])}{m[2]}%{m[3]}"
    if m := re.fullmatch(r"(Vocal|Dance|Visual|Vo|Da|Vi|メンタル|全属性)最大([0-9]{1,3})%(UP|DOWN)", clause):
        return f"{_STAT_NAMES[m[1]]}最大{m[2]}%{m[3]}"
    if m := re.fullmatch(r"(Vocal|Dance|Visual|メンタル|全観客|全ユニット|自身)上限([+-][0-9]+|UP)", clause):
        out = f"{_STAT_NAMES[m[1]]}上限{m[2]}"
        return out if out != clause else None
    if m := re.fullmatch(rf"(Vocal|Dance|Visual|Vo|Da|Vi|メンタル|Me|全属性)({_FLOAT}%?)(UP|DOWN|回復)", clause):
        action = "恢复" if m[3] == "回復" else m[3]
        out = f"{_STAT_NAMES[m[1]]}{m[2]}{action}"
        return out if out != clause else None
    if "アピール" in clause and (m := re.fullmatch(rf"(全観客に)?((?:Vocal|Dance|Visual|Vo|Da|Vi|メンタル|全属性|全観客)(?:&(?:Vocal|Dance|Visual|Vo|Da|Vi|メンタル)){{0,3}})(最大)?({_FLOAT})倍アピール", clause)):
        stats_zh = "&".join(_STAT_NAMES[s] for s in m[2].split("&"))
        return f"{'对全体观众' if m[1] else ''}{stats_zh}{'最大' if m[3] else ''}{m[4]}倍Appeal"
    if m := re.fullmatch(r"([0-9]{1,2})ターン目に(.+)", clause):
        if inner := _translate_clause(m[2], lookup, template_lookup, False):
            return f"第{m[1]}回合{inner}"
    if m := re.fullmatch(r"アピールフェイズ開始毎に([0-9]{1,3})%の確率で(.+?)付与", clause):
        if inner := _translate_clause(m[2], lookup, template_lookup, False):
            return f"每次表现阶段开始时{m[1]}%概率赋予{inner}"
    if m := re.fullmatch(r"([0-9]{1,2})ターンの間(回避|ダメージ)時(.+)", clause):
        parts_raw = m[3].split("、")
        parts_zh = [
            _translate_clause(p, lookup, template_lookup, True) or (p if p.isascii() else None)
            for p in parts_raw
        ]
        if all(parts_zh):
            kind = "回避" if m[2] == "回避" else "受伤"
            return f"{m[1]}回合内{kind}时{'、'.join(p for p in parts_zh if p is not None)}"
    if m := re.fullmatch(r"自身のメンタルを([0-9]{1,3})%減らし、(.+)", clause):
        inner = _translate_clause(m[2], lookup, template_lookup, True) or (m[2] if m[2].isascii() else None)
        if inner:
            return f"自身精神减少{m[1]}%，{inner}"
    if m := re.fullmatch(r"自身のステータス効果全てを(.+?)に変換", clause):
        if inner := _translate_clause(m[1], lookup, template_lookup, False):
            return f"将自身所有属性效果转为{inner}"
    if m := re.fullmatch(rf"(.+?)効果({_FLOAT}%?)付与", clause):
        if buff := (_BUFF_TERMS.get(m[1]) or lookup(m[1])):
            return f"赋予{buff}效果{m[2]}"
    if m := re.fullmatch(rf"(.+?)発動率({_FLOAT}%?)(UP|DOWN)", clause):
        if buff := (_BUFF_TERMS.get(m[1]) or lookup(m[1]) or (
            "被动技能" if m[1] == "パッシブスキル" else None
        )):
            return f"{buff}发动率{m[2]}{m[3]}"
    # Knowhow suffixes: base(思い出高)+, base(G.R.A.D.), base+, base◎
    if m := re.fullmatch(r"(.+?)(?:\((SP|Vo|Da|Vi|Me|思い出高|思い出低|思い出高&低|G\.R\.A\.D\.)\))?(?:\((G\.R\.A\.D\.)\))?(\+{1,3}|◎)?$", clause):
        base, tag, grad, mark = m.groups()
        if tag or grad or mark:
            base_zh = _KNOWHOW_BASES.get(base) or lookup(base) or (template_lookup(base) if template_lookup else None)
            if not base_zh:
                base_zh = _translate_simple_skill(base, lookup, template_lookup)
            if base_zh:
                suffix = f"({_KNOWHOW_TAG_ZH[tag]})" if tag in _KNOWHOW_TAG_ZH else (f"({tag})" if tag else "")
                grad_s = f"({grad})" if grad else ""
                return f"{base_zh}{suffix}{grad_s}{mark or ''}"
    return None


def _translate_clause(
    clause: str,
    lookup: Callable[[str], str | None],
    template_lookup: Callable[[str], str | None] | None,
    allow_whole_template: bool = True,
) -> str | None:
    if not clause:
        return None
    if clause.startswith("[MB]") and len(clause) > 4:
        inner = _translate_clause(clause[4:], lookup, template_lookup, allow_whole_template)
        if inner:
            return f"[MB]{inner}"
    if clause.startswith("[") and clause.endswith("]") and clause.count("[") == 1:
        return _translate_tag(clause, lookup)

    if clause in _KNOWHOW_BASES:
        return _KNOWHOW_BASES[clause]

    tags: list[str] = []
    head = clause
    for _ in range(3):
        m = _TRAIL_TAG.search(head)
        if not m:
            break
        tag_zh = _translate_tag(m[1], lookup)
        if not tag_zh:
            if not tags:
                break
            return None
        tags.append(tag_zh)
        head = head[:m.start()]

    if tags:
        tags.reverse()
        if not head:
            return "".join(tags)
        head_zh = (
            _KNOWHOW_BASES.get(head)
            or lookup(head)
            or (template_lookup(head) if template_lookup else None)
            or _translate_simple_skill(head, lookup, template_lookup)
            or (head if head.isascii() else None)
        )
        if head_zh:
            return head_zh + "".join(tags)
        return None

    return (
        (lookup(clause) if allow_whole_template else None)
        or (template_lookup(clause) if (allow_whole_template and template_lookup) else None)
        or _translate_simple_skill(clause, lookup, template_lookup)
    )


def skill_text(
    word: str,
    lookup: Callable[[str], str | None],
    template_lookup: Callable[[str], str | None] | None = None,
    allow_whole_template: bool = True,
) -> str | None:
    """Translate ShinyColors skill, passive condition, knowhow, and slash-separated compound lines."""
    if not word or word.isascii() or len(word) > 180:
        return None
    if "/" not in word:
        res = _translate_clause(word, lookup, template_lookup, allow_whole_template)
        return res if res and res != word else None
    direct = _translate_clause(word, lookup, template_lookup, allow_whole_template)
    if direct and direct != word:
        return direct

    parts = word.split("/")
    if len(parts) > 6 or any(not p for p in parts):
        return None
    translated_parts: list[str] = []
    changed = False
    for part in parts:
        if part.isascii():
            translated_parts.append(part)
            continue
        tr = _translate_clause(part, lookup, template_lookup)
        if not tr:
            return None
        if tr != part:
            changed = True
        translated_parts.append(tr)
    if not changed:
        return None
    joined = "/".join(translated_parts)
    if _DIGITS.findall(word) != _DIGITS.findall(joined):
        return None
    return joined
