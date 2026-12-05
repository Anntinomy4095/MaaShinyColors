"""Verified WING support formulas; probabilities are not activation observations."""
from __future__ import annotations

import math
import re
from itertools import product
from typing import Any, Mapping, Sequence

SOURCE = "https://note.com/ze3rx/n/ndc0cfb2da6ba"
STAY_WEIGHT_PER_LEVEL = 0.08
TENSION_MAX_PROBABILITY = 0.40


def room_placements(support_effects: Sequence[tuple[Any, float]], base_probability: float,
                    rooms: Sequence[str]) -> dict[str, float]:
    """Expected per-room placement probabilities adjusted conservatively for active ``stay_mastery``."""
    weights = {r: 1.0 for r in rooms}
    for skill, lv in support_effects:
        if skill.kind == "stay_mastery" and not skill.unsupported and lv > 0 and skill.room in weights:
            weights[skill.room] += lv * STAY_WEIGHT_PER_LEVEL
    total = sum(weights.values())
    return {r: min(1.0, len(rooms) * base_probability * weights[r] / total) for r in rooms}


def expected_event_probability(base_probability: float, boost_sum: float) -> float:
    """Expected event completion probability under summed event boost multipliers (hazard-rate scaling)."""
    if base_probability <= 0:
        return 0.0
    if base_probability >= 1 or boost_sum <= 0:
        return min(1.0, base_probability)
    return 1.0 - (1.0 - base_probability) ** (1.0 + boost_sum)


def event_probability_scale(base_probability: float, boost_sum: float) -> float:
    """Multiplier applied to baseline event rewards under summed event boost."""
    if base_probability <= 0 or boost_sum <= 0:
        return 1.0
    return expected_event_probability(base_probability, boost_sum) / base_probability


def support_skill_expectation(skill: Any, level: float, rarity: str | None) -> dict[str, float] | None:
    """Resolve SupportSkill + actual unlocked amount, refusing unknown/conflicting text.

    Old parsers stored the final ladder description as unsupported. Only an exact
    standard Japanese description, validated against that ladder, may be cleared.
    """
    # ShinyColorsDB keeps the S_ card-type prefix; Wiki records use the bare rarity.
    rarity = str(rarity or "").removeprefix("S_")
    if skill.kind == "trouble_guard":
        return trouble_guard_expectation(skill, level)
    if skill.kind not in ("stamina_support", "rest_support"):
        return None
    if not math.isfinite(level) or not 0 <= level <= 100 / 3:
        return None
    amount = ({"SSR": .5, "SR": .3, "R": .15, "UR": .5} if skill.kind == "stamina_support"
              else {"SSR": 15., "SR": 10., "R": 5.}).get(rarity)
    if amount is None:
        return None
    # All six cached UR cards agree: skill Lv3 -> 9%, Lv5 -> 15%, reduction 50%.
    # The existing unlock ladder determines the current rank; no UR rest/rank rule is inferred.
    if rarity == "UR" and (not skill.levels or set(skill.levels.values()) - {0, 3, 5} or level not in (0, 3, 5)):
        return None
    probability_pattern = r"(\d+(?:\.\d+)?|<Lv\*3>)"
    pattern = (r"レッスンかお仕事を選択する時に" + probability_pattern + r"%の確率で体力消費量-(\d+(?:\.\d+)?)%"
               if skill.kind == "stamina_support" else
               r"「休む」を選択時に" + probability_pattern + r"%の確率で体力回復量\+(\d+(?:\.\d+)?)")
    for text in skill.unsupported:
        match = re.fullmatch(pattern, str(text).strip())
        if (not match or not skill.levels or
                (match[1] != "<Lv*3>" and not math.isclose(float(match[1]), max(skill.levels.values()) * 3)) or
                not math.isclose(float(match[2]), amount * (100 if skill.kind == "stamina_support" else 1))):
            return None
    probability = level * .03
    if skill.kind == "stamina_support":
        return {"activation_probability": probability, "stamina_reduction": amount,
                "expected_stamina_reduction": probability * amount}
    return {"activation_probability": probability, "recovery": amount,
            "expected_recovery": probability * amount}


_TROUBLE_GUARD = re.compile(r"レッスンかお仕事を選択する時に(\d+(?:\.\d+)?|<Lv\*3>)%の確率でトラブル率-(\d+(?:\.\d+)?)")


def trouble_guard_expectation(skill: Any, level: float) -> dict[str, float] | None:
    """トラブルガード (card text: 「レッスンかお仕事を選択する時にLv×3%の確率でトラブル率-N」): on each lesson / work
    choice, with probability Lv × 3 % the trouble rate falls by N points. Every stored text must name the same N and a
    probability equal to the ladder's top level × 3 (as for 体力サポート); anything else is refused."""
    texts = tuple(skill.unsupported) or tuple(getattr(skill, "resolved_text", ()))
    if not math.isfinite(level) or not 0 <= level <= 100 / 3 or not skill.levels or not texts:
        return None
    points = set()
    for text in texts:
        match = _TROUBLE_GUARD.fullmatch(str(text).strip())
        if not match or (match[1] != "<Lv*3>" and not math.isclose(float(match[1]), max(skill.levels.values()) * 3)):
            return None
        points.add(float(match[2]))
    if len(points) != 1:
        return None
    reduction = points.pop() / 100
    if not 0 < reduction <= 1:
        return None
    return {"activation_probability": level * .03, "trouble_reduction": reduction,
            "expected_trouble_reduction": level * .03 * reduction}


def expected_trouble(trouble: float, guards: Sequence[Mapping[str, float]]) -> float:
    """Expected trouble rate after independent トラブルガード activations (reductions add, floor at zero)."""
    result = 0.
    for flags in product((False, True), repeat=len(guards)):
        probability, reduction = 1., 0.
        for active, guard in zip(flags, guards):
            p = guard["activation_probability"]
            if not 0 <= p <= 1:
                raise ValueError("support effect probability must be in 0..1")
            probability *= p if active else 1 - p
            reduction += guard["trouble_reduction"] if active else 0
        result += probability * max(0., trouble - reduction)
    return result


# Support skills whose parser kind is a placeholder but whose card text names an existing mechanic exactly
#: 撮影マスタリー = a magazine-room mastery, エクセレントブースト = the excellent boost. ``value`` is the
# text's top-level amount divided by the ladder's top level (the mastery tables use Lv, Lv × 3 for stamina, Lv × 2 %
# for the excellent effect).
_RENAMES = (
    (re.compile(r"(?:mechanic not modeled: )?一緒に雑誌の撮影をすると(Vocal|Dance|Visual)上限\+(\d+)"), "mastery_cap", 1),
    (re.compile(r"(?:mechanic not modeled: )?一緒に雑誌の撮影をすると(Vocal|Dance|Visual|メンタル)\+(\d+)"), "mastery_stat", 1),
    (re.compile(r"(?:mechanic not modeled: )?一緒に雑誌の撮影をすると()体力(\d+)回復"), "mastery_stamina", 3),
    (re.compile(r"(?:mechanic not modeled: )?一緒に行動してエクセレントが発生するとエクセレント効果\+()(\d+)%"),
     "excellent_boost", 2),
)
_TENSION_RENAMES = (
    (re.compile(r"(?:mechanic not modeled: )?テンション最高時に一緒に行動すると()SP\+(\d+)"), "tension_mastery_sp"),
    (re.compile(r"(?:mechanic not modeled: )?テンション最高時に一緒に行動すると(Vocal|Dance|Visual)上限\+(\d+)"),
     "tension_mastery_cap"),
    (re.compile(r"(?:mechanic not modeled: )?テンション最高時に一緒に行動すると(Vocal|Dance|Visual|メンタル)\+(\d+)"),
     "tension_mastery_stat"),
)
_STAY_PATTERN = re.compile(r"(ボーカル|ダンス|ビジュアル)レッスン滞在率が(?:大|中|小)?UP")
_STAY_ROOM = {"ボーカル": "Vo", "ダンス": "Da", "ビジュアル": "Vi"}
_EVENT_BOOST_PATTERN = re.compile(r"(?:mechanic not modeled: )?アイドルイベントとサポートイベントの発生率(\d+(?:\.\d+)?)倍")
_TEXT_ATTRIBUTE = {"Vocal": "Vo", "Dance": "Da", "Visual": "Vi", "メンタル": "Me", "": None}


def normalised_support_kind(kind: str, levels: Mapping[int, float], unsupported: Sequence[str], *,
                            room: str | None = None) -> tuple[str, str | None, str | None] | None:
    """(kind, attribute, room) for a placeholder/unmodeled support skill whose every stored text matches one verified
    rule with the ladder's top level, else None."""
    if not unsupported or not levels:
        return None
    top = max(levels.values())
    if kind == "stay_mastery":
        rooms = set()
        for text in unsupported:
            match = _STAY_PATTERN.fullmatch(str(text).strip())
            if not match:
                return None
            matched_room = _STAY_ROOM[match[1]]
            if room is not None and matched_room != room:
                return None
            rooms.add(matched_room)
        if len(rooms) != 1:
            return None
        return "stay_mastery", None, rooms.pop()
    if kind == "unmodeled_tension_boost":
        found = set()
        for text in unsupported:
            raw = str(text).strip()
            if "確率で" in raw:
                return None
            for pattern, new_kind in _TENSION_RENAMES:
                match = pattern.fullmatch(raw)
                if match and math.isclose(float(match[2]), top):
                    found.add((new_kind, _TEXT_ATTRIBUTE[match[1]]))
                    break
            else:
                return None
        if len(found) != 1:
            return None
        new_kind, attribute = found.pop()
        return new_kind, attribute, None
    if kind == "unmodeled_event_boost":
        for text in unsupported:
            match = _EVENT_BOOST_PATTERN.fullmatch(str(text).strip())
            if not match or not math.isclose(float(match[1]), 1.0 + top * 0.1):
                return None
        return "event_boost", None, None
    if kind not in ("unmodeled_tag_boost", "unmodeled_tag_stamina", "unmodeled_excellent_mastery"):
        return None
    found = set()
    for text in unsupported:
        for pattern, new_kind, factor in _RENAMES:
            match = pattern.fullmatch(str(text).strip())
            if match and math.isclose(float(match[2]), top * factor):
                found.add((new_kind, _TEXT_ATTRIBUTE[match[1]]))
                break
        else:
            return None
    if len(found) != 1:
        return None
    new_kind, attribute = found.pop()
    return new_kind, attribute, None if new_kind == "excellent_boost" else "magazine"


def expected_stamina_multiplier(effects: Sequence[Mapping[str, float]]) -> float:
    """Independent activation expectation with additive reduction and a zero floor."""
    result = 0.
    for flags in product((False, True), repeat=len(effects)):
        probability, reduction = 1., 0.
        for active, effect in zip(flags, effects):
            p = effect["activation_probability"]
            if not 0 <= p <= 1 or not 0 <= effect["stamina_reduction"] <= 1:
                raise ValueError("support effect probability/reduction must be in 0..1")
            probability *= p if active else 1 - p
            reduction += effect["stamina_reduction"] if active else 0
        result += probability * max(0., 1 - reduction)
    return result
