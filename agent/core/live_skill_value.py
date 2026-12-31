"""Worth of a Live skill, read from its text (pure). One reading for the card choice in a Live and for the SP panel.

A skill is a list of appeals plus buffs (2026-12-31: all 3,116 Live skills of the local card data were gone through):

* 「全観客に」 reaches every judge, not one; 「Vocal&Dance2倍アピール」 is one appeal per attribute and
  「Vo3倍アピール/Vi2倍アピール」 are two appeals: each uses its own stat and is Excellent on its own judge;
* 「最大N倍アピール[…]」 reaches N only at the end of its condition. The game data stores a fifth of N, the least it gives
  (4.8倍 -> 120 %). Shares from the players' measurements (scamenbo.hatenablog.com 2019-11-22): mental high 1.6 r - 0.6,
  mental low 1 - 0.8 r, memory gauge 0.8 g + 0.2, attention high 0.4 a + 0.2, attention low 0.6 - 0.8 a, erase
  0.2 n + 0.2, each held in 0.2..1. The others (history, units, recoveries, evasion) are estimates;
* 「Vocal50%UP[3ターン]」 on a Live skill works from the next turn on, for one turn less than written."""
from __future__ import annotations

import re
from typing import Mapping, Sequence

ATTRIBUTES = ("Vo", "Da", "Vi")
ALL = "All"                                                     # 「Excellent」 appeal: Excellent on any judge
_WORDS = (("Vocal", "Vo"), ("Dance", "Da"), ("Visual", "Vi"))
_NAMES = r"(?:(?:Vocal|Dance|Visual|Vo|Da|Vi)[&＆]?)+"
_APPEAL = re.compile(rf"(全観客に)?({_NAMES}Excellent|Excellent|{_NAMES})(最大)?(\d+(?:\.\d+)?)倍アピ(?:ール)?(?:\[([^\]]*))?")
_BUFF = re.compile(rf"(時|、)?({_NAMES})(\d{{1,3}})%UP\[(?:(\d{{1,2}})ターン|ダメージを受けるまで)")
_CONDITIONS = (("mental_high", r"(?:メンタル|Me)が多い"), ("mental_low", r"(?:メンタル|Me)が少ない"),
               ("gauge", "思い出ゲージが"), ("attention_high", "注目度が高い"), ("attention_low", "注目度が低い"),
               ("erase", "消去"), ("history", "履歴"), ("units", "ユニットが"), ("recovery", "回復回数"),
               ("evasion", "回避率"))
# Share of the maximum when nothing is read: mental about 80 %, half a gauge, the audition's flat attention.
USUAL_SHARE = {"mental_high": 0.68, "mental_low": 0.36, "gauge": 0.6, "attention_high": 0.25, "attention_low": 0.6,
               "erase": 0.3, "history": 0.5, "units": 0.5, "recovery": 0.3, "evasion": 0.3}
UNKNOWN_SHARE = 0.5
UNTIL_DAMAGE_TURNS = 2                                          # 「[ダメージを受けるまで]」
ALL_JUDGES_WEIGHT = 1.4         # SP panel: worth of a 「全観客に」 appeal against the same one on one judge (estimate)
SIDE_WEIGHT = 0.5               # an appeal of another attribute in the same skill: no Excellent on that judge
BUFF_TURN = 0.9                 # SP panel: multiplier gained per 100 % and later turn (2.5x cards, 1.4 of other buffs, half used)
MAX_BUFF_TURNS = 3


def _attrs(words: str) -> list[str]:
    named = [a for word, a in _WORDS if word in words or re.search(a + r"(?![a-z])", words)]
    return named + ([ALL] if words.endswith("Excellent") else [])


def parse(description: str) -> dict:
    """{"appeals": [[attribute, maximum, all judges, condition]], "buffs": [[attribute, percent, turns]]} of a normalised
    skill text. Reactive buffs (「ダメージ時…」) are left out."""
    appeals, buffs, everyone = [], [], False
    for m in _APPEAL.finditer(description):
        everyone = everyone or bool(m.group(1))                 # it holds for the appeals after it too (card data)
        condition = None
        if m.group(3):
            condition = next((k for k, rx in _CONDITIONS if re.search(rx, m.group(5) or "")), "unknown")
        appeals += [[a, float(m.group(4)), everyone, condition] for a in _attrs(m.group(2))]
    for m in _BUFF.finditer(description):
        if not m.group(1):
            turns = int(m.group(4)) if m.group(4) else UNTIL_DAMAGE_TURNS
            buffs += [[a, int(m.group(3)), turns] for a in _attrs(m.group(2))]
    return {"appeals": appeals, "buffs": buffs}


def share(condition: str | None, state: Mapping | None = None) -> float:
    """Part of the maximum an appeal reaches; ``state``: {"mental", "gauge"} as fractions when they are on screen."""
    if condition is None:
        return 1.0
    mental, gauge = (state or {}).get("mental"), (state or {}).get("gauge")
    value = None
    if condition == "mental_high" and mental is not None:
        value = 1.6 * mental - 0.6
    elif condition == "mental_low" and mental is not None:
        value = 1.0 - 0.8 * mental
    elif condition == "gauge" and gauge is not None:
        value = 0.8 * gauge + 0.2
    return USUAL_SHARE.get(condition, UNKNOWN_SHARE) if value is None else max(0.2, min(1.0, value))


def main_appeal(appeals: Sequence[Sequence]) -> tuple[tuple, float] | None:
    """(attributes, multiplier) of the strongest attribute, its appeals added up; equal ones are named together."""
    total: dict[str, float] = {}
    for attr, most, _, condition in appeals:
        total[attr] = total.get(attr, 0.0) + most * share(condition)
    if not total:
        return None
    best = max(total.values())
    attrs = tuple(a for a in (ALL, *ATTRIBUTES) if total.get(a, 0) >= best - 1e-9)
    return (() if ALL in attrs else attrs), round(best, 3)


def reach(description: str | None, primary: str, stats: Mapping | None = None) -> float:
    """SP panel: how much more the whole skill is worth than its main multiplier on one judge (>= 1)."""
    parts = parse(description or "")
    main = main_appeal(parts["appeals"])
    if main is None or main[1] <= 0:
        return 1.0
    attrs, multiplier = main
    lead = ALL if not attrs else primary if primary in attrs else attrs[0]
    own = (stats or {}).get(lead if lead in ATTRIBUTES else primary)

    def ratio(attr):
        other = (stats or {}).get(attr)
        if isinstance(own, (int, float)) and own > 0 and isinstance(other, (int, float)):
            return max(0.25, min(1.5, other / own))
        return 0.5
    total = sum(most * share(condition) * (ALL_JUDGES_WEIGHT if everyone else 1.0)
                * (1.0 if attr == lead else SIDE_WEIGHT * ratio(attr))
                for attr, most, everyone, condition in parts["appeals"])
    used = lead if lead in ATTRIBUTES else primary
    total += sum(percent / 100 * min(MAX_BUFF_TURNS, max(0, turns - 1)) * BUFF_TURN
                 for attr, percent, turns in parts["buffs"] if attr == used)
    return round(max(1.0, total / multiplier), 4)


def plus_effect(extra: Mapping | None, stage: frozenset) -> dict | None:
    """The 「プラスアピール」 of a library skill (``extraEffect``) for a team on stage (``growth.named_context``):
    {"text", "appeals", "buffs", "from", "until"}; None when its condition is not met by the team or not understood,
    or when it neither appeals nor raises an attribute. A link effect needs the idol played before it: not counted."""
    if not isinstance(extra, Mapping) or extra.get("extraEffectType") != "plus":
        return None
    from agent.core.true_end import growth
    from agent.core.wing_skill_panel import normalise
    text, _, condition = normalise(extra.get("extraEffectDesc") or "").partition("[条件:")
    fields = growth.condition_fields(condition.rstrip("]")) if condition else None
    if not fields or "history" in fields or (fields.get("mental_max") or 1) < 0.8:
        return None
    if not growth.PassiveSpec(buffs=(), probability=1.0, max_activations=1, **fields).holds(stage):
        return None
    parts = parse(text)
    if not any(parts.values()):
        return None
    return {"text": text, **parts, "from": fields.get("start_turn") or 1, "until": fields.get("end_turn") or 99}


def team_stage(raw_cards: Mapping[str, Mapping], p_card: str | None, supports: Sequence) -> frozenset:
    """The idols on stage of a team, from its library cards."""
    from agent.core.true_end import growth
    names = [str(((raw_cards.get(str(c)) or {}).get("idol") or {}).get("idolName") or "") for c in (p_card, *supports)]
    return growth.named_context(names[0] or None, [n for n in names[1:] if n], "Vo")
