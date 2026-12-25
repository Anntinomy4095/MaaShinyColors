"""Confirmed 283 formation readings, local to the active card inventory and its training state."""
from __future__ import annotations

import json
from pathlib import Path

from agent.core.card_inventory import idol_of, sanitize_owned_cards
from agent.core.stage283_session import ATTRS, SESSION_PATH, _valid_unit, save
from agent.core.stage283_team_skills import valid_skill

OBSERVATIONS = SESSION_PATH.with_name("team-observations.json")
# Owned cards missing from a complete top-to-bottom scan of the 283 picker (2026-12-23: 161 of 541 S cards listed).
UNLISTED = SESSION_PATH.with_name("team-unlisted.json")
POSITIONS = ("P", "S", "L", "O", "N")


def _load(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("cards"), dict):
        return {}
    return data["cards"]


def unlisted(path=None) -> set[str]:
    try:
        data = json.loads(Path(path or UNLISTED).read_text(encoding="utf-8"))
        return {c for c in data["cards"] if isinstance(c, str)} if data.get("version") == 1 else set()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return set()


def remember_listing(owned, kind, seen, in_unit=(), path=None, scope=None) -> list[str]:
    """Replace the unlisted cards of one kind after a complete scan. Cards obtained later are never in the list.
    ``scope``: idol codes (card id digits 4-6) of a filtered scan; other idols keep what is known."""
    key = {"produce": "p", "support": "s"}[kind]
    owned = sanitize_owned_cards(owned) or {}
    listed = {*seen, *in_unit}
    prefix = "1" if key == "p" else "2"
    covered = lambda c: c[:1] == prefix and (scope is None or c[3:6] in scope)
    missing = sorted(c for c in owned.get(key, ()) if covered(c) and c not in listed)
    save({"version": 1, "cards": sorted({c for c in unlisted(path) if not covered(c)} | set(missing))}, path or UNLISTED)
    return missing


def _bonus(value):
    if isinstance(value, dict) and all(type(value.get(a)) is int and 0 < value[a] <= 100 for a in ATTRS):
        return {a: value[a] for a in ATTRS}
    return None


def snapshot(cards, unit, tab, skills=None):
    """Join card art and OCR only on one unobstructed pre-run formation frame."""
    if not isinstance(cards, dict) or type(tab) is not int or not 1 <= tab <= 10:
        return None
    clean = _valid_unit(unit)
    if not clean and not skills:
        return None
    result = {}
    for i, pos in enumerate(POSITIONS):
        slot = "P" if not i else f"S{i}"
        tile = cards.get(slot) or {}
        cid = tile.get("card_id")
        if (tile.get("status") != "accepted" or tile.get("blank") or not isinstance(cid, str) or len(cid) != 10
                or not cid.isdigit() or cid[0] != ("2" if i else "1")):
            return None
        row = (clean["slots"][pos] if i else {"bonus": clean["p_bonus"]}) if clean else {}
        skill = (skills or {}).get(pos)
        if not valid_skill(skill):
            skill = None
        result[cid] = {"position": pos, "unit": tab, "bonus": _bonus(row.get("bonus")),
                       "tag": row.get("tag") or (skill or {}).get("tag"), "skill": skill}
    if len({idol_of(cid) for cid in result}) != 5:
        return None
    return result


def remember(owned, readings, path=OBSERVATIONS):
    """Store only stable rows. Conflicting evidence for the same level/LB invalidates that field."""
    if not readings:
        return
    owned = sanitize_owned_cards(owned) or {}
    details = owned.get("details", {})
    rows = _load(path)
    changed = False
    for cid in readings.keys() & set(owned.get("p", []) + owned.get("s", [])):
        row = dict(readings[cid], training=details.get(cid, {}))
        old = rows.get(cid)
        if isinstance(old, dict) and old.get("training") == row["training"]:
            for field in ("tag", "bonus", "skill"):
                if (old.get(field) and row[field] and old[field] != row[field]) or old.get(field + "_conflict"):
                    row[field] = None
                    row[field + "_conflict"] = True
                elif row[field] is None:
                    row[field] = old.get(field)
        if row != old:
            rows[cid] = row
            changed = True
    if changed:
        save({"version": 1, "cards": rows}, path)


def observed_for(owned, path=OBSERVATIONS, *, include_skills=False):
    """Unknown training state permits displaying a skill type but never scoring a measured bonus."""
    from agent.core.stage283_team import SKILL_WEIGHT

    owned = sanitize_owned_cards(owned) or {}
    details = owned.get("details", {})
    rows = _load(path)
    tags, bonuses, skills = {}, {}, {}
    for cid in owned.get("p", []) + owned.get("s", []):
        row = rows.get(cid)
        if not isinstance(row, dict) or row.get("training") != details.get(cid, {}):
            continue
        if (row.get("position") not in (POSITIONS[1:] if cid.startswith("2") else ("P",))
                or type(row.get("unit")) is not int or not 1 <= row["unit"] <= 10):
            continue
        tag = row.get("tag")
        if cid.startswith("2") and isinstance(tag, str) and tag in SKILL_WEIGHT and not row.get("tag_conflict"):
            tags[cid] = tag
        bonus = _bonus(row.get("bonus"))
        if bonus and details.get(cid) and not row.get("bonus_conflict"):
            bonuses[cid] = bonus
        skill = row.get("skill")
        if (valid_skill(skill) and not row.get("skill_conflict") and not row.get("tag_conflict")
                and skill["tag"] == tag):
            skills[cid] = skill
    return (tags, bonuses, skills) if include_skills else (tags, bonuses)
