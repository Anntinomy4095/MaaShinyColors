"""What a card is worth in a 283 Stage unit (pure, no I/O).

Score = technique x sense x floor(ability / 100) on a stage. A card changes the ability only: it adds growth (補正値)
and raises the ability cap (上限解放). Both depend on the card series, its level (S) or limit break (P), never on the
W.I.N.G. support skills. The leader's stage skill adds technique or sense; its level cap depends on the P series.

- ability = min(500 + caps of the five cards, 50 + (1 + bonus) x gain so far): caps exact on five real units, gains from
  the result pages of 12-02 and 12-25 and the multipliers of the full run of 12-24;
- 補正値: Wiki maximum per series; 5/9 of it at the lowest limit break, linear up to the maximum (all readings match);
- the S cards' active skills are fired when charged (stage283_support_skills): expected firings per run x effect.
"""
from __future__ import annotations

from typing import Any, Mapping, NamedTuple

ATTRIBUTES = ("Vo", "Da", "Vi")


class Series(NamedTuple):
    zh: str
    main: int        # 補正値 % at the maximum, specialty
    other: int       # ... the two other attributes
    cap: int         # ability cap at limit break 0
    cap_step: int    # ... per limit break
    leader: int = 0  # highest level of the leader's stage skill (P)


P_SERIES = {"ur": Series("UR", 18, 9, 200, 50, 10), "parallel": Series("パラコレ・キャスコレ", 16, 8, 175, 50, 8),
            "twilight": Series("トワコレ・マイコレ", 14, 7, 150, 50, 7), "limited": Series("限定", 12, 6, 100, 50, 5),
            "standard": Series("常驻", 10, 5, 50, 50, 3), "low": Series("", 5, 5, 5, 5, 1)}
S_SERIES = {"axe8": Series("AXE8", 20, 4, 100, 20), "ur": Series("UR", 18, 4, 80, 20),
            "collection": Series("コレ系列", 16, 4, 70, 20), "limited_new": Series("限定", 14, 3, 45, 20),
            "limited": Series("限定", 12, 3, 45, 20), "standard": Series("常驻", 10, 2, 20, 20),
            "low": Series("", 5, 5, 0, 5)}
LIMITED_NEW_FROM = "2025"
_P_METHOD = {"ParallelCollection": "parallel", "CastingCollection": "parallel", "TwilightCollection": "twilight",
             "MySongCollection": "twilight", "CollabTwilightCollection": "twilight", "GeneralGasha": "standard",
             "IdolRoad": "low"}
_S_METHOD = {"AXE8": "axe8", "Axe8": "axe8", "TwilightCollection": "collection", "PreludeCollection": "collection",
             "ParallelCollection": "collection", "CastingCollection": "collection", "REFRAC7IONS": "limited_new",
             "GeneralGasha": "standard"}
# Gashas with an end date. PaidGasha is read (【サマーキャンペーン2024】幽谷霧子 12/3/3); the others follow it.
_LIMITED = frozenset({"LimitedGasha", "PaidGasha", "CollaboGasha", "SituationDrama", "IllustGasha", "BirthdayGasha",
                      "AnimeGasha", "Fantasy", "FantasyGasha", "SummerIdol", "Halloween"})

BASE_ABILITY, BASE_CAP = 50, 500
# Ability gained before the stage of season 1..4 with all lessons on the main attribute, at 補正 0 %.
GAIN_MAIN, GAIN_OTHER = (130, 360, 555, 665), (25, 170, 270, 350)
# Jury: turns 1/3/5 the main attribute, 2/4 random.
SHARE_MAIN, SHARE_OTHER = 11 / 15, 2 / 15
# Leader: share of plays that fulfil the condition (325 plays of the recorded runs) and technique / sense per level.
_LEADER = {"all": (1.0, 9, 1.3), "high_card": (.08, 7, 1.7), "one_pair": (.15, 7, 1.7), "two_pair": (.20, 9, 1.3),
           "three_kind": (.04, 16, 1.9), "straight": (.065, 28, 2.5), "flush": (.26, 18, 1.3),
           "full_house": (.11, 20, 1.6), "four_kind": (.012, 20, 1.6)}
TYPICAL_TECHNIQUE, TYPICAL_SENSE = 400, 30     # of a season 3 / 4 play
LEADER_REACHED = .7                            # the level grows with the fulfilled plays: average over the stages
_LEADER_PER_LEVEL = sum(share * (tech / TYPICAL_TECHNIQUE + sense / TYPICAL_SENSE) / 2
                        for share, tech, sense in _LEADER.values()) / len(_LEADER)

# Active skills. Charge events of one full run (2026-12-24: 36 plays, 15 changes; roles smoothed with the other runs).
SKILL_EVENTS = {"confirm": 36, "change": 15, "flush": 16, "two_pair": 6, "full_house": 4, "one_pair": 4,
                "straight": 2, "three_kind": 1.5}
PEAK_SHARE = 1 / 3            # of a stage's points come from the play a boost is saved for
STAGES = 4
# 4,500 experience bought the 心得 of that run and a season 4 play scores ~15x one without any (18 % per 300 on average).
# Later 心得 add less and help only the rest of the run: a quarter of that is counted (estimate). 1 mental counts as 5
# experience: the skill table pairs them so (40 / 200, 50 / 250, 60 / 300) and one more 営業 step pays 100 for 25.
EXP_GAIN, MENTAL_EXP, CHANGE_GAIN = .045 / 300, 5, .15
# (+テクニック, +センス, 経験, メンタル, 変更) and firings of a skill nobody has read yet, by series (Wiki skill table).
_TYPICAL_SKILL = {"axe8": (90, 15, 300, 100, 1), "ur": (120, 12, 300, 80, 1), "collection": (90, 9, 300, 60, 1),
                  "limited_new": (90, 9, 300, 60, 1), "limited": (60, 6, 250, 50, 1), "standard": (40, 4, 200, 40, 1),
                  "low": (20, 2, 30, 15, 1)}
_TYPICAL_TAGS = ("+テクニック", "+センス", "経験", "メンタル", "変更")
TYPICAL_FIRINGS = .8          # mean of the charge conditions above at their usual totals; one player reports ~2 per run and unit


def series(card: Mapping[str, Any]) -> Series:
    kind = "P" if card.get("kind") == "P" else "S"
    rarity = str(card.get("rarity") or "").split("_")[-1]
    method = str((card.get("scdb") or {}).get("get_method") or "")
    table = P_SERIES if kind == "P" else S_SERIES
    if rarity == "UR":
        return table["ur"]
    if rarity != "SSR":
        return table["low"]
    if method in _LIMITED:
        new = kind == "S" and str(card.get("implementation_date") or "") >= LIMITED_NEW_FROM
        return table["limited_new" if new else "limited"]
    # No or an unknown source counts as the lowest SSR, never as a strong card.
    return table[(_P_METHOD if kind == "P" else _S_METHOD).get(method, "standard")]


def growth(card: Mapping[str, Any], level: int, limit_break: int | None) -> float:
    """Share of the maximum 補正値 reached: 5/9 .. 1. An unknown training state counts as untrained."""
    if card.get("kind") == "P":
        step = (limit_break or 0) / 4
    else:
        low = 70 if str(card.get("rarity") or "").endswith("UR") else 60
        step = (level - low) / 20
    return 5 / 9 + 4 / 9 * min(1.0, max(0.0, step))


def estimated_bonus(card: Mapping[str, Any], attrs, level: int, limit_break: int | None) -> dict[str, float]:
    """補正値 of a card that has not been read in the game. In 283 a card favours one attribute. Of two listed ones
    either can be it (くらくら "Dance & Vocal" is Vo), so both get the mean."""
    kind = series(card)
    share = growth(card, level, limit_break)
    favoured = [a for a in tuple(attrs)[:2] if a in ATTRIBUTES]
    out = {}
    for a in ATTRIBUTES:
        value = kind.other + (kind.main - kind.other) / len(favoured) if a in favoured else kind.other
        out[a] = round(value * share, 1)
    return out


def cap(card: Mapping[str, Any], limit_break: int | None) -> int:
    kind = series(card)
    return kind.cap + kind.cap_step * (limit_break or 0)


def leader(card: Mapping[str, Any], skill: Mapping[str, Any] | None = None) -> float:
    """Expected score gain of the leader's stage skill. ``skill``: the read condition and amount at the top level."""
    if skill and skill.get("condition") in _LEADER and skill.get("tag") in ("+テクニック", "+センス"):
        typical = TYPICAL_TECHNIQUE if skill["tag"] == "+テクニック" else TYPICAL_SENSE
        return LEADER_REACHED * _LEADER[skill["condition"]][0] * skill["amount"] / typical
    return LEADER_REACHED * series(card).leader * _LEADER_PER_LEVEL


def _firing_gain(tag: str, amount: float) -> float:
    """Mean score gain over the four stages of one firing."""
    if tag == "経験":
        return amount * EXP_GAIN
    if tag == "メンタル":
        return amount * MENTAL_EXP * EXP_GAIN
    boost = {"+テクニック": amount / TYPICAL_TECHNIQUE, "+センス": amount / TYPICAL_SENSE, "×センス": amount - 1,
             "変更": amount * CHANGE_GAIN}[tag]
    return boost * PEAK_SHARE / STAGES


def skill_gain(card: Mapping[str, Any], skill: Mapping[str, Any] | None = None, tag: str | None = None,
               role: str = "auto") -> float:
    """Expected score gain of an S card's active skill over a run: the read text, else the typical amount of its
    series for the read ``tag``, else the mean of all tags. ``role``: the chosen 牌型, played as often as flushes by default."""
    if skill and skill.get("condition") in SKILL_EVENTS:
        condition = skill["condition"]
        if role in ("full_house", "straight"):
            condition = {role: "flush", "flush": role}.get(condition, condition)
        firings = SKILL_EVENTS[condition] / skill["threshold"]
        if skill["tag"] in ("+テクニック", "+センス", "×センス"):
            firings = min(firings, STAGES)
        return firings * _firing_gain(skill["tag"], skill["amount"])
    kind = series(card)
    amounts = _TYPICAL_SKILL[next(key for key, value in S_SERIES.items() if value is kind)]
    gains = dict(zip(_TYPICAL_TAGS, (_firing_gain(t, a) for t, a in zip(_TYPICAL_TAGS, amounts))))
    gains["×センス"] = gains["+センス"]
    return TYPICAL_FIRINGS * (gains[tag] if tag in gains else sum(gains[t] for t in _TYPICAL_TAGS) / len(_TYPICAL_TAGS))


def bonus_points(gain: float) -> float:
    """The 補正値 (points of the main attribute) worth the same as a relative score ``gain``, near a usual team."""
    at = lambda main: team_value([{"Vo": main, "Da": 15, "Vi": 15}], [850], "Vo")  # noqa: E731
    return gain * at(60) / (at(61) - at(60))


def marginal(bonus: Mapping[str, float], axis: str | None) -> float:
    """Worth of one card's 補正値 for a team that trains ``axis``, in points of the main attribute."""
    if axis is None:
        return sum(bonus.values()) / 3
    ratio = SHARE_OTHER * sum(GAIN_OTHER) / (SHARE_MAIN * sum(GAIN_MAIN))
    return bonus[axis] + ratio * sum(v for a, v in bonus.items() if a != axis)


def score(value: float) -> float:
    """0-100: a team's :func:`team_value` against five fully trained cards of the strongest series on one attribute."""
    global _BEST_VALUE
    if _BEST_VALUE is None:
        p, s = {"kind": "P", "rarity": "UR"}, {"kind": "S", "rarity": "SSR", "scdb": {"get_method": "AXE8"}}
        _BEST_VALUE = team_value([estimated_bonus(p, ("Vo",), 90, 4)] + [estimated_bonus(s, ("Vo",), 80, 4)] * 4,
                                 [cap(p, 4)] + [cap(s, 4)] * 4, "Vo", leader(p) + 4 * skill_gain(s))
    return round(min(100.0, 100 * value / _BEST_VALUE), 1)


_BEST_VALUE: float | None = None


def team_value(bonuses, caps, axis: str | None, leader_gain: float = 0.0) -> float:
    """Stage multiplier of a team relative to one without any bonus (mean of the four stages) x leader."""
    total = {a: sum(b[a] for b in bonuses) / 100 for a in ATTRIBUTES}
    if axis is None:
        total = dict.fromkeys(ATTRIBUTES, sum(total.values()) / 3)
        axis = ATTRIBUTES[0]
    limit = BASE_CAP + sum(caps)
    out = 0.0
    for main, other in zip(GAIN_MAIN, GAIN_OTHER):
        def ability(a, bonus):
            return min(limit, BASE_ABILITY + (1 + bonus) * (main if a == axis else other))
        weight = {a: SHARE_MAIN if a == axis else SHARE_OTHER for a in ATTRIBUTES}
        out += (sum(weight[a] * ability(a, total[a]) for a in ATTRIBUTES)
                / sum(weight[a] * ability(a, 0) for a in ATTRIBUTES))
    return out / len(GAIN_MAIN) * (1 + leader_gain)
