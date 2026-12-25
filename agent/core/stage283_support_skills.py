"""When to use the active skills of the four S cards in a 283 battle. Pure; no capture, no input.

What the game shows (recording 2026-12-02, frames 889-911): the counter under a portrait fills up (14/14 in red), a tap
on the portrait opens 「サポートアイドル詳細」 with the charge condition and the effect, 「スキル発動」 fires it and the counter
restarts at 0. 「発動時」 effects act at once; 「確定時」 effects are added to the next confirm.

- A charged skill whose text was never read is looked at once (``look``); the text is then kept for the run.
- 「発動時」: メンタル when the whole amount fits, 経験 at once, 変更 while the goal is not reached and cards can be drawn.
- 「確定時」 (テクニック / センス): on a stage before the play of the strongest remaining judge, or the last confirm;
  in a lesson only on the last confirm when it decides the result. Never on a turn that reaches the goal without it.
- A stage effect that limits the uses (「アクティブステージスキルは…N回まで」) keeps them for the 「確定時」 skills first.
"""
from __future__ import annotations

import re
from dataclasses import replace
from decimal import Decimal

from agent.core.stage283_team_skills import valid_skill

POSITIONS = ("S", "L", "O", "N")
AT_CONFIRM = ("+テクニック", "+センス", "×センス")


def valid_skills(raw) -> dict:
    """{position: skill} as stored in session.json; {"threshold": n, "unread": True} marks a text nobody could parse."""
    out = {}
    for position, item in (raw.items() if isinstance(raw, dict) else ()):
        if position not in POSITIONS or not isinstance(item, dict):
            continue
        if valid_skill(item):
            out[position] = {key: item[key] for key in ("condition", "threshold", "timing", "tag", "amount")}
        elif item.get("unread") is True and type(item.get("threshold")) is int and item["threshold"] > 0:
            out[position] = {"threshold": item["threshold"], "unread": True}
    return out


def skill_of(session: dict, support: dict) -> dict | None:
    """The skill read for this slot. A different charge total means a different card (another unit): not used."""
    item = (session.get("support_skills") or {}).get(support.get("position"))
    return item if item and item.get("threshold") == support.get("charge_max") else None


def armed_effects(battle: dict) -> tuple[int, Decimal, Decimal]:
    """(technique, sense, sense factor) of the fired 「確定時」 skills that the next confirm carries."""
    technique, sense, factor = 0, Decimal(0), Decimal(1)
    for item in battle.get("armed_skills") or ():
        amount = Decimal(str(item["amount"]))
        if item["tag"] == "+テクニック":
            technique += int(amount)
        elif item["tag"] == "+センス":
            sense += amount
        elif item["tag"] == "×センス":
            factor *= amount
    return technique, sense, factor


def use_limit(session: dict) -> int | None:
    """How often this stage lets active skills be used; None without such an effect, 0 when its number is not read."""
    from agent.core import stage283_stage_effects as stage_effects

    text = stage_effects.normal((session.get("stage_rules") or {}).get("effect_text"))
    if "アクティブステージスキル" not in text:
        return None
    found = re.search(r"(\d)回", text)
    return int(found[1]) if found else 0


class SkillHistory:
    """Skills fired in this lesson or stage: a full counter that restarted before the confirm."""

    def __init__(self):
        self.key = self.segment = None
        self.used = 0
        self.charged = {}
        self.armed = []

    def observe(self, screen, battle, session) -> None:
        if screen in ("week_board", "result", "jishuren", "formation", "entry"):
            self.__init__()
            return
        if screen not in ("battle_lesson", "battle_stage") or not battle:
            return      # the skill dialog covers the battle; the turn goes on
        turn, left = battle.get("turn"), battle.get("confirm_left")
        if turn is None or left is None:
            return
        if (screen, turn + left) != self.segment:      # each confirm takes one turn: the sum names the lesson or stage
            self.segment, self.used = (screen, turn + left), 0
        key = screen, turn, left
        if key != self.key:
            self.key, self.charged, self.armed = key, {}, []
        for support in battle.get("supports") or ():
            position = support["position"]
            if support["ready"]:
                self.charged[position] = support["charge_max"]
            elif self.charged.pop(position, None) == support["charge_max"]:
                self.used += 1
                skill = skill_of(session, support)
                if skill and skill.get("tag") in AT_CONFIRM:
                    self.armed.append({"position": position, "tag": skill["tag"], "amount": skill["amount"]})
        if self.used:
            battle["skills_used"] = self.used
        if self.armed:
            battle["armed_skills"] = [dict(item) for item in self.armed]


def _reached(gap, tier, nxt, goal: str, points) -> bool:
    if gap is None or points < gap:
        return False
    return goal == "success" or tier == "great" or nxt is None or points - gap >= nxt[1]


def advise(state: dict, session: dict, advice: dict | None) -> dict | None:
    """{action: fire | look, slot, position, tag, amount, timing} for the next tap on a portrait, or None."""
    from agent.core import stage283_policy as policy

    battle = state.get("battle") or {}
    ready = [s for s in battle.get("supports") or () if s.get("ready")]
    if not ready or not advice or advice.get("kind") not in ("play", "change"):
        return None

    def out(action, support, skill=None):
        found = {"action": action, "slot": support["slot"], "position": support["position"]}
        return found | {key: skill[key] for key in ("tag", "amount", "timing")} if skill else found

    known = []
    for support in ready:
        skill = skill_of(session, support)
        if skill is None:
            return out("look", support)
        if not skill.get("unread"):
            known.append((support, skill))
    stage = state.get("screen") == "battle_stage"
    last = battle.get("confirm_left") == 1
    gap, tier, nxt = policy._goal(battle)
    goal = (advice.get("strategy") or {}).get("goal", "great")
    play = advice["kind"] == "play"
    base = Decimal(advice.get("expected") or 0) / (policy.ZONE_FACTOR if advice.get("zone") else 1) if play else Decimal(0)
    reached = play and _reached(gap, tier, nxt, goal, base)
    effect = (session.get("stage_rules") or {}).get("effect_text") if stage else None
    drawless = stage and policy.no_draw(len(battle.get("hand") or ()), effect)
    limit = use_limit(session) if stage else None
    if limit is not None and battle.get("skills_used", 0) >= limit:
        return None
    boosts = [(support, skill) for support, skill in known if skill["tag"] in AT_CONFIRM]
    for support, skill in () if limit is not None and boosts and not last else known:
        if skill["tag"] == "メンタル":
            now, full = battle.get("mental"), battle.get("mental_max")
            if now is not None and full is not None and now + skill["amount"] <= full:
                return out("fire", support, skill)
        elif skill["tag"] == "経験" or skill["tag"] == "変更" and not reached and not drawless:
            return out("fire", support, skill)
    if not boosts or not play or reached or gap is None:
        return None
    if stage:
        judges = [o["value"] for o in advice.get("outlook") or ()]
        use = last or not judges or judges[0] >= max(judges)
    else:
        with_all = _points(state, session, advice, [skill for _, skill in boosts])
        factor = policy.ZONE_FACTOR if battle.get("zone") == "available" else 1
        use = last and with_all is not None and (
            tier == "success" and base < gap <= with_all * factor or _reached(gap, tier, nxt, goal, with_all))
    if not use:
        return None
    # +テクニック is worth the most on the high sense of a stage; the order only matters when one alone is enough.
    support, skill = max(boosts, key=lambda pair: (_points(state, session, advice, [pair[1]]) or 0, -pair[0]["slot"]))
    return out("fire", support, skill)


def _points(state: dict, session: dict, advice: dict, extra: list) -> Decimal | None:
    """Points of the advised cards with ``extra`` skills on top of those already fired."""
    from agent.core import stage283_policy as policy
    from agent.core import stage283_score as score

    battle = state["battle"]
    battle = dict(battle, armed_skills=[*(battle.get("armed_skills") or ()), *extra])
    stage = state["screen"] == "battle_stage"
    multiplier = Decimal(str((battle.get("multiplier") or {}).get("value") or 1)) if stage else Decimal(1)
    rules, _ = policy._rules(dict(state, battle=battle), session, multiplier)
    if rules is None or any(card.get("hidden") for card in battle["hand"]):
        return None
    cards, _ = policy._cards(battle["hand"], policy.stage_effects.of_session(state["screen"], session), battle.get("turn"))
    play = score.score_selection(cards, tuple(i + 1 for i in advice["cards"]), rules)
    return None if play is None else play.points


def apply_armed(rules, battle: dict):
    """``Rules`` of the next confirm with the fired skills. The factor multiplies the finished sense."""
    technique, sense, factor = armed_effects(battle)
    if not technique and not sense and factor == 1:
        return rules
    return replace(rules, technique=rules.technique + technique, sense=rules.sense + sense,
                   stage_multiplier=rules.stage_multiplier * factor)
