"""say "Halo" (掘条目) support team: four S cards and a Guest for the player's P card, from the owned cards.

The dig route collects アドバイス in lessons and work, spends them on 施設効率相談 / +
(Me・閃・休・仕・限; ベスト replaces any of them) and stops, so W.I.N.G. growth and audition strength do not matter:

1. the Guest slot goes to a card with ベストアドバイスマスタリー (七草はづき; players measured 9.4 % -> 73.4 % ベスト at
   its top level);
2. then stamina support skills: fewer weeks lost to rest;
3. then アドバイス skills of the kinds 施設効率相談 needs, each kind once per team;
4. then SP, attribute caps, level, rarity and card id.

Only skills unlocked at the card's level count. No idol appears twice; support characters take the Guest slot only.
Pure module, deterministic: every id comes from ``owned`` (same shape as ``agent/core/auto_team.py``).
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

from agent.core.auto_team import SCENARIO_SKILLS, owned_level, rarity, scenario_value
from agent.core.team_slot_rules import eligible, identity, is_ur_support

SCENARIO = "WING"        # slot rules: an external collaboration idol is allowed as in W.I.N.G.
BEST_ADVICE = "ベストアドバイスマスタリー"
# アドバイス skills of the kinds 施設効率相談 / + spends (halo_policy.FACILITY_COST; no skill raises 休憩)
ADVICE = {"メンタルアドバイスマスタリー": "me", "ひらめきアドバイスマスタリー": "hirameki",
          "お仕事アドバイスマスタリー": "work", "限界突破アドバイスマスタリー": "limit"}
LABELS = {"me": "Me 建议", "hirameki": "灵感建议", "work": "工作建议", "limit": "突破建议"}
STAMINA_KINDS = frozenset(k for k, w in SCENARIO_SKILLS[""].items() if w == 3)


def _skills(card: Mapping[str, Any], level: int) -> list[tuple[str, str, float]]:
    """(name, kind, value) of the support skills unlocked at ``level``."""
    out = []
    for skill in card.get("support_skills") or ():
        values = [float(v) for threshold, v in (skill.get("levels") or {}).items() if int(threshold) <= level]
        if values:
            out.append((str(skill.get("id") or "").rstrip("＋+"), str(skill.get("kind") or ""), max(values)))
    return out


def _row(card_id: str, card: Mapping[str, Any], level: int) -> dict:
    skills = _skills(card, level)
    return {"id": card_id, "idol": identity({**card, "card_id": card_id}), "card": card, "level": level,
            "rarity": rarity(card), "best": max((v for name, _, v in skills if name == BEST_ADVICE), default=0.0),
            "stamina": sum(v for _, kind, v in skills if kind in STAMINA_KINDS),
            "advice": {ADVICE[name] for name, _, _ in skills if name in ADVICE},
            "other": scenario_value(card, level)}


def choose(owned: Mapping[str, Any], cards: Mapping[str, Mapping[str, Any]], p_card: str, *,
           lock: Iterable[str] = (), exclude: Iterable[str] = ()) -> dict | None:
    """{"proposal": {p_card, s_cards[4], guest}, "card_tags": {id: [text]}} or None when no legal team exists."""
    details, banned = owned.get("details") or {}, {str(c) for c in exclude}
    p = cards.get(str(p_card))
    if not p or p.get("kind") != "P":
        return None
    locked = {str(c) for c in lock} - {str(p_card)}
    rows = []
    for card_id in map(str, owned.get("s") or ()):
        card = cards.get(card_id)
        if not card or card_id in banned or not eligible({**card, "card_id": card_id}, "guest", SCENARIO):
            continue
        row = _row(card_id, card, owned_level(card, details.get(card_id)))
        row["ur"] = is_ur_support({**card, "card_id": card_id})
        row["active"] = eligible({**card, "card_id": card_id}, "active", SCENARIO)
        rows.append(row)
    if locked - {r["id"] for r in rows}:
        return None

    used, advice, picked, guest = {identity({**p, "card_id": str(p_card)})}, set(), [], None

    locked_ur = [r["id"] for r in rows if r["ur"] and r["id"] in locked]
    if len(locked_ur) > 1:
        return None
    ur = locked_ur[0] if locked_ur else None

    def order(row):
        return (row["id"] in locked, row["stamina"], len(row["advice"] - advice), row["other"], row["level"],
                row["rarity"], -int(row["id"]))

    def take(row):
        nonlocal ur
        if row["ur"]:
            ur = row["id"]
        used.add(row["idol"])
        advice.update(row["advice"])
        return row

    def free(r):
        return r["idol"] and r["idol"] not in used and (not r["ur"] or ur in (None, r["id"]))

    must = [r for r in rows if r["id"] in locked and not r["active"]]        # a locked support character: Guest
    locked_idols = {r["idol"] for r in rows if r["id"] in locked}
    first = must or [r for r in rows if r["best"] and free(r)
                     and (r["id"] in locked or len(locked) < 5 and r["idol"] not in locked_idols)]
    if first:
        guest = take(max(first, key=lambda r: (r["best"], *order(r))))
    while len(picked) < 4:
        options = [r for r in rows if r["active"] and free(r)]
        if not options:
            return None
        picked.append(take(max(options, key=order)))
    if guest is None:
        options = [r for r in rows if free(r)]
        if not options:
            return None
        guest = take(max(options, key=order))
    team = [*picked, guest]
    if locked - {r["id"] for r in team}:
        return None
    tags = {r["id"]: [*(["最佳建议"] if r["best"] else []), *(["省体力"] if r["stamina"] else []),
                      *(LABELS[k] for k in LABELS if k in r["advice"])] for r in team}
    return {"proposal": {"p_card": str(p_card), "s_cards": [r["id"] for r in picked], "guest": guest["id"]},
            "card_tags": {k: v for k, v in tags.items() if v}}
