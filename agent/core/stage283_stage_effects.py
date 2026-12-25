"""283 Stage ステージ効果 as structured rules for the scorer and the advice. No capture, no input.

The week board gives one Japanese sentence (agent/core/stage283_read.py). ``parse`` turns it into a ``StageEffect`` the
policy can apply to the visible hand, to simulated draws and to later turns. Numbers come from the wiki's 解説 of each
effect; the rank sum, forced cards, same-rank link, role lock and
20-card rules keep their own matchers in stage283_policy.
"""
from __future__ import annotations

import random
import re
import unicodedata
from dataclasses import dataclass, replace
from functools import lru_cache

POSITIONS_JA = {"ステラ": "S", "ルーナ": "L", "ソール": "O", "ノヴァ": "N"}
DECLINE = {1: 0, 2: 1, 3: 2, 4: 4, 5: 8}   # technique lost per card of the named position on turns 1-5 (wiki 解説)
_MINUS = "[-ー一−‐]"


@dataclass(frozen=True)
class StageEffect:
    text: str = ""
    kind: str | None = None                    # None: a sentence this module does not know
    level: str = "unknown"                     # full / partial / unknown: how much of it the advice accounts for
    note: str | None = None                    # what stays open, for the panel
    debuff_positions: tuple[str, ...] = ()
    debuff_class: str | None = None            # "alphabet" / "number"
    decline_positions: tuple[str, ...] = ()
    hidden_class: str | None = None            # drawn cards of this class arrive face down
    hidden_initial: bool = False               # only the first hand is face down
    hidden_draw: str | None = None             # "refill" (after a confirm; changes stay visible) / "all"
    distinct: str | None = None                # "position" / "rank": draws are spread as far as possible
    draw_per_turn: int | None = None           # fixed refill whatever was played; changes are normal
    used_hand: int = 0                         # random hand cards lost with each confirm / at each turn end
    mental_damage: int = 0
    order_fixed: bool = False                  # hand and 心得 cannot be reordered
    shuffled: bool = False                     # 心得 are turned over and shuffled once, at the start
    insight_off_from: int | None = None        # from this turn one random 心得 has no effect

    def debuffs(self, position: str | None, rank: int | None) -> bool:
        if position in self.debuff_positions:
            return True
        return self.debuff_class is not None and rank is not None and self.debuff_class == _class(rank)

    def technique_loss(self, position: str | None, turn: int | None) -> int:
        if position not in self.decline_positions or not isinstance(turn, int):
            return 0
        return DECLINE.get(turn, DECLINE[5] if turn > 5 else 0)

    def card(self, card, turn: int | None):
        """The scorer card as this stage scores it."""
        loss = self.technique_loss(card.position, turn)
        debuffed = card.debuffed or self.debuffs(card.position, card.rank)
        if loss == card.technique_loss and debuffed == card.debuffed:
            return card
        return replace(card, technique_loss=loss, debuffed=debuffed)

    def drawn(self, card, turn: int | None):
        """A card drawn by a change: face-down ones cannot be chosen on purpose."""
        card = self.card(card, turn)
        if self.hidden_draw == "all" or (self.hidden_class is not None and self.hidden_class == _class(card.rank)):
            return replace(card, blocked=True)
        return card

    def draw(self, pool, count: int, rng: random.Random) -> list:
        """``count`` cards of ``pool`` in draw order; any prefix is a valid smaller draw."""
        if self.distinct is None:
            return rng.sample(pool, count)
        rest, out, seen = rng.sample(pool, len(pool)), [], {}
        while len(out) < count:
            # The earliest shuffled card whose position (or rank) was drawn least so far.
            index = min(range(len(rest)), key=lambda i: (seen.get(getattr(rest[i], self.distinct), 0), i))
            card = rest.pop(index)
            key = getattr(card, self.distinct)
            seen[key] = seen.get(key, 0) + 1
            out.append(card)
        return out


NONE = StageEffect()


def _class(rank: int) -> str:
    return "number" if 2 <= rank <= 10 else "alphabet"


def normal(text) -> str:
    return "".join(unicodedata.normalize("NFKC", str(text or "")).split()).rstrip("。")


# The board icon runs into 「確定回数-1」, live 12-21: 「磅定回数1確是回数-1」. Nothing else on the board ends like this.
_CONFIRM_COUNT = re.compile(rf"[確磅碓][定是]回数{_MINUS}?(\d)$")


def sentence(text) -> str | None:
    """The effect sentence of a week-board reading, or None for the points and counters of a popup over the board. The
    counter effects (「確定回数-1」「初期手札数-1」「確定できる枚数-1」) have hardly any kana, so a known kind also counts."""
    text = normal(text)
    if m := _CONFIRM_COUNT.search(text):
        return f"確定回数-{m[1]}"
    return text if len(re.findall("[ぁ-んァ-ヶ]", text)) >= 4 or parse(text).kind is not None else None


def _positions(target: str, unit) -> tuple[str, ...]:
    """The position code(s) a target names: a position, or an idol of the unit (「すべての美琴を含む…」)."""
    small = target.replace("ァ", "ア")
    for name, code in POSITIONS_JA.items():
        if name.replace("ァ", "ア") in small:
            return (code,)
    slots = (unit or {}).get("slots") if isinstance(unit, dict) else None
    out = []
    for code, slot in (slots or {}).items():
        names = [n for n in ((slot or {}).get("idols") or ()) if isinstance(n, str) and n]
        if any(name == target or (len(target) >= 2 and target in name) for name in names):
            out.append(code)
    return tuple(out)


def _idols_key(unit) -> tuple:
    slots = (unit or {}).get("slots") if isinstance(unit, dict) else None
    return tuple((code, tuple(n for n in ((slot or {}).get("idols") or ()) if isinstance(n, str)))
                 for code, slot in sorted((slots or {}).items()))


UNKNOWN_TARGET = "对象没对应到位置，减益按手牌上的标记判断"


def _build(text: str, unit) -> StageEffect:
    def made(kind, level="full", note=None, **fields):
        return StageEffect(text=text, kind=kind, level=level, note=note, **fields)

    if m := re.search(r"の(アルファベット|ナンバー)カードにデバフ", text):
        return made("debuff", debuff_class="alphabet" if m[1] == "アルファベット" else "number")
    if m := re.search(r"(?:すべて|全て)の(.+?)(?:を含む|の)?フォトカードにデバフ", text):
        found = _positions(m[1], unit)
        return made("debuff", "full" if found else "partial", None if found else UNKNOWN_TARGET, debuff_positions=found)
    if m := re.search(r"(アルファベット|ナンバー)カードが、?裏向き", text):
        return made("hidden", hidden_class="alphabet" if m[1] == "アルファベット" else "number")
    if "最初の手札" in text and "裏向き" in text:
        return made("hidden", hidden_initial=True)
    if "裏向き" in text and "補充" in text:
        return made("hidden", hidden_draw="refill")
    if "裏向き" in text and "引く" in text:
        return made("hidden", hidden_draw="all")
    if "別々のポジション" in text or "別ポジション" in text:
        return made("distinct", distinct="position")
    if "別々のランク" in text or "別ランク" in text:
        return made("distinct", distinct="rank")
    if m := re.search(r"引くフォトカードは(\d+)枚", text):
        return made("draw", draw_per_turn=int(m[1]))
    if "減少" in text and "テクニック" in text:
        m = re.search(r"(?:(?:ターン毎に|毎ターン)、?)?(?:(?:すべて|全て)の)?(.+?)(?:を含む|の)?(?:フォトカード)?(?:から得られる|の)テクニック", text)
        found = _positions(m[1], unit) if m else ()
        return made("decline", "full" if found else "partial", None if found else "对象没对应到位置，技巧递减未计入", decline_positions=found)
    if "使用済み" in text and "フォトライブラリー" in text:
        return made("used_library")
    if "使用済み" in text and "手札" in text:
        m = re.search(r"(\d+)枚", text)
        return made("used_hand", used_hand=int(m[1]) if m else 1)    # the kept cards are never counted on for later turns
    if m := re.search(r"メンタルダメージが(\d+)", text):
        return made("mental_damage", mental_damage=int(m[1]))
    if "心得" in text and ("シャッフル" in text or "裏返" in text):
        return made("shuffle", "full", "顺序未知时按各种顺序取平均", shuffled=True)
    if "入れ替え" in text and ("手札" in text or "心得" in text):
        return made("order_fixed", order_fixed=True)
    if "心得の効果が無効" in text:
        m = re.search(r"(\d+)ターン目以降", text)
        return made("insight_off", "full", "按各心得轮流失效取平均", insight_off_from=int(m[1]) if m else 1)
    if "アクティブステージスキル" in text:
        return made("skill_limit")
    if "選択できなくなる" in text:
        return made("unselectable")
    if "強制的に選" in text:
        return made("forced")
    if re.search(r"\d+種類の役しか", text):
        return made("role_lock")
    if "合計ランク" in text:
        return made("rank_sum")
    if "引くことはできない" in text or re.search(r"\d+枚の(?:フォト)?カードを手札", text):
        return made("no_draw")
    if re.search(rf"確定回数{_MINUS}", text) or "変更回数" in text or "初期手札数" in text:
        return made("counter")          # the counters and the hand on screen already carry it
    if re.search(rf"確定できる枚数{_MINUS}", text) or re.search(r"\d+枚のフォトカードを確定しなければ", text) \
            or re.search(r"(?:最大|最高|ちょうど|丁度)[1-5]枚|[1-5]枚ちょうど", text):
        return made("confirm_size")
    if "平均" in text:
        return made("average")
    return made(None, "unknown")


@lru_cache(maxsize=64)
def _cached(text: str, idols: tuple) -> StageEffect:
    unit = {"slots": {code: {"idols": list(names)} for code, names in idols}}
    return _build(text, unit) if text else NONE


def parse(text, unit=None) -> StageEffect:
    return _cached(normal(text), _idols_key(unit))


def of_session(screen: str | None, session: dict) -> StageEffect:
    """The effect in force: stage battles only (lessons have none)."""
    if screen != "battle_stage":
        return NONE
    return parse((session.get("stage_rules") or {}).get("effect_text"), session.get("unit"))


_CLASS_ZH = {"alphabet": "字母牌", "number": "数字牌"}
_POSITION_ZH = {"S": "Stella", "L": "Luna", "O": "Sol", "N": "Nova"}
_SHORT = {"used_library": "牌库弃牌", "shuffle": "心得打乱", "order_fixed": "不能换序", "insight_off": "心得失效",
          "skill_limit": "技能限次", "unselectable": "随机封牌", "role_lock": "限定牌型", "no_draw": "不能补牌",
          "average": "三维平均", "decline": "技巧递减", "used_hand": "随机弃牌", "rank_sum": "点数上限"}


def _said(effect: StageEffect) -> str | None:
    """A Chinese sentence for a known effect in a wording the translation rules do not have."""
    number = re.search(r"(\d+)", effect.text)
    n = number[1] if number else ""
    if effect.kind in ("debuff", "decline"):
        places = effect.debuff_positions or effect.decline_positions
        who = "、".join(f"包含{_POSITION_ZH[p]}的照片卡" for p in places) or _CLASS_ZH.get(effect.debuff_class, "部分照片卡")
        return f"{who}受到减益" if effect.kind == "debuff" else f"{who}提供的技巧逐回合减少"
    if effect.kind == "hidden":
        return f"{_CLASS_ZH[effect.hidden_class]}背面朝上发放" if effect.hidden_class else \
            "初始手牌背面朝上发放" if effect.hidden_initial else "补充的照片卡背面朝上发放" if effect.hidden_draw == "refill" \
            else "新抽到的照片卡全部背面朝上"
    if effect.kind == "distinct":
        return "抽到的照片卡尽量分属不同位置" if effect.distinct == "position" else "抽到的照片卡尽量点数各不相同"
    if effect.kind == "draw":
        return f"每回合只抽{effect.draw_per_turn}张照片卡"
    if effect.kind == "used_hand":
        return f"随机{effect.used_hand}张手牌变为已使用"
    if effect.kind == "mental_damage":
        return f"每回合受到{effect.mental_damage}点精神伤害"
    if effect.kind == "forced":
        return "同点数的照片卡会被一并强制选中" if "同ランク" in effect.text else f"随机强制选中{n or 1}张手牌"
    if effect.kind == "rank_sum":
        return f"所选照片卡点数合计须在{n}以下才能确定" if n else "所选照片卡的点数合计有上限"
    if effect.kind == "counter":
        return f"换牌次数从{n or 0}开始" if "変更回数" in effect.text else f"确定次数-{n}" if "確定回数" in effect.text \
            else f"初始手牌数{'+' if '+' in effect.text else '-'}{n}"
    if effect.kind == "confirm_size":
        return f"可确定的张数-{n}" if "確定できる枚数" in effect.text else f"必须确定{n}张照片卡才能计入表现分" \
            if "しなければ" in effect.text else f"最多确定{n}张照片卡" if re.search("最大|最高", effect.text) else f"须正好确定{n}张照片卡"
    return {"used_library": "照片库中的照片卡随机变为已使用", "shuffle": "所有心得翻面并打乱顺序", "order_fixed": "手牌和心得无法调整顺序",
            "insight_off": "每回合随机有心得的效果失效", "skill_limit": "主动舞台技能的使用次数有限制",
            "unselectable": f"每回合随机{n or 1}张手牌无法选择", "role_lock": "本场只有1种牌型能得分",
            "no_draw": "开局抽完全部手牌，之后不能再从照片库抽牌", "average": "表现分改按Vo、Da、Vi的平均值计算基础能力"}.get(effect.kind)


def short(effect: StageEffect) -> str | None:
    """A tab label of about five characters: the type of the effect, the whole sentence is shown on demand. None for
    a sentence that is not known."""
    number = re.search(r"(\d+)", effect.text)
    n = number[1] if number else ""
    if effect.kind == "debuff":
        return {"alphabet": "字母牌减益", "number": "数字牌减益"}.get(effect.debuff_class, "站位减益")
    if effect.kind == "hidden":
        return {"alphabet": "字母牌背面", "number": "数字牌背面"}.get(effect.hidden_class) or \
            ("首手背面" if effect.hidden_initial else "补牌背面" if effect.hidden_draw == "refill" else "新牌背面")
    if effect.kind == "distinct":
        return "位置分散" if effect.distinct == "position" else "点数分散"
    if effect.kind == "draw":
        return f"每回合抽{effect.draw_per_turn}"
    if effect.kind == "mental_damage":
        return f"精神-{effect.mental_damage}"
    if effect.kind == "forced":
        return "同点连选" if "同ランク" in effect.text else "强制选牌"
    if effect.kind == "counter":
        return f"换牌 {n} 次" if "変更回数" in effect.text else f"确定-{n}" if "確定回数" in effect.text \
            else f"手牌{'+' if '+' in effect.text else '-'}{n}"
    if effect.kind == "confirm_size":
        return f"出牌-{n}" if "確定できる枚数" in effect.text else f"须出 {n} 张" if "しなければ" in effect.text \
            else f"限出 {n} 张"
    return _SHORT.get(effect.kind)


def public(session: dict) -> dict | None:
    """Panel line for the stage effect last read on the week board; None when none was read."""
    from agent.core.immersive_stage_effects import stage_rule_text

    raw = sentence((session.get("stage_rules") or {}).get("effect_text"))
    if not raw:
        return None     # also numbers of a popup that an earlier version stored as the effect
    effect = parse(raw, session.get("unit"))
    return {"text": effect.text, "zh": stage_rule_text(effect.text) or _said(effect) or effect.text, "level": effect.level, "note": effect.note,
            "short": short(effect)}
