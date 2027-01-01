"""283 Stage run state collected across screens. No capture, no input.

The observed state lives in ``dev_assets/private/stage283/session.json`` (repo-relative), written only by the worker
(atomic temp + replace). Panel corrections are written only by the host to ``overrides.json`` next to it (protocol
section "overrides.json"); the worker checks that file before each frame and overlays it in memory, never writing it.
Observations update only the fields the current screen proves.
"""
from __future__ import annotations

import copy
import json
import os
import re
import tempfile
from pathlib import Path

from agent.core.file_replace import replace_file

ROOT = Path(__file__).resolve().parents[2]
SESSION_PATH = ROOT / "dev_assets" / "private" / "stage283" / "session.json"
OVERRIDES_PATH = SESSION_PATH.with_name("overrides.json")
OVERRIDES_VERSION = 1
VERSION = 1
MAX_INSIGHTS = 8
ATTRS = ("Vo", "Da", "Vi")


def empty_session() -> dict:
    return {
        "version": VERSION,
        "insights": [],             # game names in screen order (left to right); None = slot seen, name unread
        "start_insight": None,      # 心得 the stage chosen on ステージ選択 starts with (event stage), until the run begins
        "insight_count": None,      # owned count last shown by the game (battle top bar, 自主練, 所持心得)
        "stage_rules": {"confirm_max": None, "confirm_exact": None, "effect_text": None},
        "targets": {"lesson": None, "stage": None},  # {"success": n, "great": n|None} from the week board
        "week": None,
        "season": None,
        "formation": None,          # {"source": "unit_select"|"unit_detail"} when a formation screen was seen
        "unit": None,               # runtime unit model read from ユニット編成 (main_attr, slots, total_bonus, supports)
        "support_skills": {},       # position -> skill text read from サポートアイドル詳細 (stage283_support_skills)
        "insight_icons": {},        # name -> icon thumbnail of this run (stage283_insight_icons); follows drags in battle
        "jishuren": None,           # {"count": n, "described": name}: pending 自主練 observation
        # judges (審査ジャンル): each lesson's genre by "season-week" (a stage's T1/T3 judge is the season's 1st/2nd
        # lesson genre) and the latest stage multiplier seen per genre (= that base stat // 100)
        "lessons": {},
        "multipliers": {},
        "deck": {"added": [], "deleted": 0, "deleted_cards": [], "bonus_cards": 0, "tracked_from_start": False},
    }


def _valid_unit(raw) -> dict | None:
    if not isinstance(raw, dict):
        return None
    total = raw.get("total_bonus")
    slots = raw.get("slots")
    if not isinstance(total, dict) or any(type(total.get(a)) is not int or total[a] < 0 for a in ATTRS):
        return None
    if not isinstance(slots, dict) or set(slots) != {"S", "L", "O", "N"}:
        return None
    clean_slots = {}
    for pos in ("S", "L", "O", "N"):
        slot = slots.get(pos)
        if not isinstance(slot, dict):
            return None
        bonus = slot.get("bonus")
        if not isinstance(bonus, dict) or any(type(bonus.get(a)) is not int or bonus[a] < 0 for a in ATTRS):
            return None
        idols = slot.get("idols")
        clean_slots[pos] = {
            "card": slot.get("card") if isinstance(slot.get("card"), str) else None,
            "idols": [str(x) for x in idols if isinstance(x, str)] if isinstance(idols, list) else [],
            "tag": slot.get("tag") if isinstance(slot.get("tag"), str) else None,
            "bonus": {a: bonus[a] for a in ATTRS},
        }
    strongest = [a for a in ATTRS if total[a] == max(total[k] for k in ATTRS)]
    p_bonus = raw.get("p_bonus")
    clean_p = ({a: p_bonus[a] for a in ATTRS}
               if isinstance(p_bonus, dict) and all(type(p_bonus.get(a)) is int and p_bonus[a] >= 0 for a in ATTRS)
               else None)
    if clean_p and any(clean_p[a] + sum(s["bonus"][a] for s in clean_slots.values()) != total[a] for a in ATTRS):
        return None
    tags = [s["tag"] for s in clean_slots.values()]
    return {
        "p_tag": raw.get("p_tag") if isinstance(raw.get("p_tag"), str) else None,
        "p_bonus": clean_p,
        "slots": clean_slots,
        "total_bonus": {a: total[a] for a in ATTRS},
        "main_attr": strongest[0] if len(strongest) == 1 else None,
        "mental_supports": tags.count("メンタル"),
        "exp_supports": tags.count("経験"),
    }


def _valid(data) -> dict:
    """Keep only well-typed fields of a stored (possibly hand-edited) session."""
    session = empty_session()
    if not isinstance(data, dict) or data.get("version") != VERSION:
        return session
    insights = data.get("insights")
    if isinstance(insights, list) and len(insights) <= MAX_INSIGHTS and all(
            item is None or isinstance(item, str) for item in insights):
        session["insights"] = list(insights)
    if isinstance(data.get("start_insight"), str):
        session["start_insight"] = data["start_insight"]
    for key in ("insight_count", "week", "season"):
        if type(data.get(key)) is int and data[key] >= 0:
            session[key] = data[key]
    rules = data.get("stage_rules")
    if isinstance(rules, dict):
        for key in ("confirm_max", "confirm_exact"):
            if type(rules.get(key)) is int and 1 <= rules[key] <= 5:
                session["stage_rules"][key] = rules[key]
        if isinstance(rules.get("effect_text"), str):
            session["stage_rules"]["effect_text"] = rules["effect_text"]
    targets = data.get("targets")
    if isinstance(targets, dict):
        for kind in ("lesson", "stage"):
            item = targets.get(kind)
            if isinstance(item, dict) and type(item.get("success")) is int and item["success"] > 0 and (
                    item.get("great") is None or type(item.get("great")) is int):
                session["targets"][kind] = {"success": item["success"], "great": item.get("great")}
    for key in ("formation", "jishuren"):
        if isinstance(data.get(key), dict):
            session[key] = dict(data[key])
    unit = _valid_unit(data.get("unit"))
    if unit is not None:
        session["unit"] = unit
    from agent.core.stage283_support_skills import valid_skills
    session["support_skills"] = valid_skills(data.get("support_skills"))
    icons = data.get("insight_icons")
    if isinstance(icons, dict):
        session["insight_icons"] = {name: art for name, art in list(icons.items())[:MAX_INSIGHTS] if isinstance(name, str)
                                    and isinstance(art, list) and len(art) == 192 and all(type(v) is int for v in art)}
    lessons = data.get("lessons")
    if isinstance(lessons, dict):
        session["lessons"] = {k: v for k, v in lessons.items()
                              if isinstance(k, str) and re.fullmatch(r"[1-4]-[1-9]", k) and v in ATTRS}
    values = data.get("multipliers")
    if isinstance(values, dict):
        session["multipliers"] = {k: v for k, v in values.items()
                                  if k in ATTRS and type(v) in (int, float) and 0 < v < 100}
    deck = data.get("deck")
    if isinstance(deck, dict):
        added = [
            {"position": c.get("position"), "rank": c.get("rank"), "bonus": c.get("bonus")}
            for c in (deck.get("added") if isinstance(deck.get("added"), list) else [])
            if isinstance(c, dict) and c.get("position") in ("S", "L", "O", "N")
        ][:30]
        deleted_cards = [
            {"position": c.get("position"), "rank": c.get("rank"), "bonus": c.get("bonus")}
            for c in (deck.get("deleted_cards") if isinstance(deck.get("deleted_cards"), list) else [])
            if isinstance(c, dict) and c.get("position") in ("S", "L", "O", "N")
        ][:30]
        deleted = deck.get("deleted") if type(deck.get("deleted")) is int and deck.get("deleted") >= 0 else 0
        bonus_cards = deck.get("bonus_cards") if type(deck.get("bonus_cards")) is int and deck.get("bonus_cards") >= 0 else 0
        tracked = bool(deck.get("tracked_from_start"))
        session["deck"] = {"added": added, "deleted": deleted, "deleted_cards": deleted_cards,
                           "bonus_cards": bonus_cards, "tracked_from_start": tracked}
    return session


def record_card_pick(session: dict, mode: str, picked_cards) -> dict:
    """Update session['deck'] after a confirmed card_pick add/delete action (pure helper)."""
    deck = session.setdefault("deck", {"added": [], "deleted": 0, "deleted_cards": [], "bonus_cards": 0,
                                       "tracked_from_start": False})
    if mode == "add":
        for card in picked_cards or ():
            if not isinstance(card, dict):
                continue
            deck.setdefault("added", []).append({
                "position": card.get("position"),
                "rank": card.get("rank"),
                "bonus": card.get("bonus"),
            })
            if card.get("bonus") is not None:
                deck["bonus_cards"] = int(deck.get("bonus_cards") or 0) + 1
    elif mode == "delete":
        removed = [card for card in picked_cards or () if isinstance(card, dict)]
        deck["deleted"] = deck.get("deleted", 0) + len(removed)
        deleted_cards = deck.setdefault("deleted_cards", [])
        for card in removed:
            if card.get("position") in ("S", "L", "O", "N") and len(deleted_cards) < 30:
                deleted_cards.append({
                    "position": card.get("position"),
                    "rank": card.get("rank"),
                    "bonus": card.get("bonus"),
                })
        deck["bonus_cards"] = max(0, deck.get("bonus_cards", 0) - sum(c.get("bonus") is not None for c in removed))
    return deck


def load(path: Path = SESSION_PATH) -> dict:
    try:
        return _valid(json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return empty_session()


def save(session: dict, path: Path = SESSION_PATH) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=".session-", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(session, stream, ensure_ascii=False, indent=1)
        replace_file(temporary, path)
    except OSError:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def new_run(session: dict) -> dict:
    """A fresh run keeps nothing from the previous one."""
    return empty_session()


ROLE_LOCK_TEXT = "このレッスン・ステージでは、1種類の役しか得点されない"


def _worse_effect(session: dict, rules: dict) -> bool:
    """A popup over the board gave 「688.239pt5…」 as the effect (live 2026-12-24): a sentence nobody knows never replaces
    a known one of the same stage."""
    from agent.core.stage283_stage_effects import parse

    old = session["stage_rules"].get("effect_text")
    return bool(old) and parse(old).kind is not None and parse(rules.get("effect_text")).kind is None


def apply(session: dict, screen: str, readings: dict) -> dict:
    """Return the session updated by one frame's positive readings (pure; the caller saves)."""
    session = copy.deepcopy(session)
    stage = readings.get("stage_select")
    if stage and stage.get("kind"):
        session["start_insight"] = stage.get("insight")
        return session
    if screen == "formation" and readings.get("formation_source") == "unit_select":
        # The pre-run unit selection (ステージ選択 > ユニット編成) starts a new run.
        start = session["start_insight"]
        if session["insights"] or session["season"] is not None:
            session = new_run(session)
        if start:
            session.update(start_insight=start, insights=[start], insight_count=1)
        session["formation"] = {"source": "unit_select"}
        # Switching unit tabs can leave a partial frame. Never carry the previous unit into the new run.
        session["unit"] = _valid_unit(readings.get("formation_unit"))
        session["support_skills"] = {}
        session["deck"]["tracked_from_start"] = True
        return session
    if screen == "formation" and readings.get("formation_source") == "unit_detail":
        session["formation"] = {"source": "unit_detail"}
    if screen == "formation":
        unit = _valid_unit(readings.get("formation_unit"))
        if unit is not None:
            session["unit"] = unit
    board = readings.get("board")
    if screen == "week_board" and board:
        season = board.get("season")
        if season is not None and session["season"] is not None and season < session["season"]:
            session = new_run(session)
        if any(board.get(k) is not None and session[k] is not None and board[k] != session[k]
               for k in ("season", "week")):
            # A missed OCR read on the same board keeps its last good rules. A different stage cannot inherit them.
            session["stage_rules"] = empty_session()["stage_rules"]
            session["targets"] = empty_session()["targets"]
        if season is not None:
            session["season"] = season
            session["start_insight"] = None
        if board.get("week") is not None:
            session["week"] = board["week"]
        targets = board.get("targets")
        if targets:
            session["targets"][targets["kind"]] = {"success": targets["success"], "great": targets["great"]}
        if board.get("kind") == "ステージ" and board.get("stage_rules") and not _worse_effect(session, board["stage_rules"]):
            rules = board["stage_rules"]
            session["stage_rules"] = {"confirm_max": rules.get("confirm_max"),
                                      "confirm_exact": rules.get("confirm_exact"),
                                      "effect_text": rules.get("effect_text")}
    if screen in ("battle_lesson", "battle_stage"):
        battle = readings.get("battle") or {}
        count = battle.get("insight_count")
        if count is not None:
            session["insight_count"] = count
        if screen == "battle_stage" and battle.get("locked_role") and "種類の役しか" not in str(session["stage_rules"]["effect_text"] or ""):
            session["stage_rules"]["effect_text"] = ROLE_LOCK_TEXT    # the game's own line in battle proves the effect
        followed = readings.get("insight_icons")
        if followed and sorted(name or "" for name in followed[0]) == sorted(name or "" for name in session["insights"]):
            session["insights"], session["insight_icons"] = list(followed[0]), dict(followed[1])
        judge = battle.get("multiplier") or {}
        attr, value = judge.get("attr"), judge.get("value")
        if attr in ATTRS:
            if screen == "battle_lesson" and session["season"] is not None and session["week"] is not None:
                session["lessons"][f"{session['season']}-{session['week']}"] = attr
            elif (screen == "battle_stage" and type(value) in (int, float) and 0 < value < 100
                  and "平均" not in str(session["stage_rules"].get("effect_text") or "")):
                session["multipliers"][attr] = value
    if screen == "jishuren" and readings.get("jishuren"):
        _apply_jishuren(session, readings["jishuren"])
    support = readings.get("support_detail")
    if support:
        session["support_skills"][support["position"]] = support["skill"] or {"threshold": support["charge_max"], "unread": True}
    detail = readings.get("insight_detail")
    if detail:
        name, page, count = detail
        insights = list(session["insights"])[:count]
        insights += [None] * (count - len(insights))
        if name in insights and insights.index(name) != page:
            insights[insights.index(name)] = None  # the order changed; the other slot is unknown again
        insights[page] = name
        if insights != session["insights"]:
            session["insight_icons"] = {}   # the names moved: bind the icons again
        session["insights"] = insights
        session["insight_count"] = count
    if readings.get("owned_count") is not None:
        session["insight_count"] = readings["owned_count"]
    return session


def _apply_jishuren(session: dict, seen: dict) -> None:
    count, described = seen.get("insight_count"), seen.get("described")
    previous = session.get("jishuren") or {}
    if count is not None:
        before = previous.get("count")
        learned = previous.get("described")
        # One more owned insight right after another was on the notebook: that one was learned (習得する).
        if (before is not None and count == before + 1 and learned and learned not in session["insights"]
                and len(session["insights"]) < count):
            session["insights"].append(learned)
        # One fewer right after a held one was on the notebook: that one was forgotten (忘れる; the popup names none).
        elif before is not None and count == before - 1 and learned and learned in session["insights"]:
            session["insights"].remove(learned)
        index = seen.get("owned_selected")
        if described and type(index) is int and 0 <= index < count <= MAX_INSIGHTS:
            slots = (session["insights"] + [None] * count)[:count]
            slots = [None if name == described else name for name in slots]
            slots[index] = described
            session["insights"] = slots
        session["insight_count"] = count
    session["jishuren"] = {"count": count if count is not None else previous.get("count"),
                           "described": described or previous.get("described")}


def insight_order(session: dict) -> dict | None:
    """Recommended left-to-right 心得 order; None until every owned name is read."""
    from agent.core import stage283_effects, stage283_stage_effects

    names = session["insights"]
    if session["insight_count"] is not None and session["insight_count"] != len(names):
        return None
    try:
        best = stage283_effects.recommended_order(names)
    except ValueError:
        return None
    if best is None:
        return None
    effect = stage283_stage_effects.parse(session["stage_rules"].get("effect_text"), session.get("unit"))
    return {"recommended": best, "changed": best != names, "fixed": effect.order_fixed}


def public(session: dict) -> dict:
    """The protocol's ``session`` object (plus the extra fields documented in the protocol)."""
    from agent.core import stage283_stage_effects

    return {
        "stage_effect": stage283_stage_effects.public(session),
        "insight_order": insight_order(session),
        "unit": copy.deepcopy(session.get("unit")),
        "insights": list(session["insights"]),
        "insight_count": session["insight_count"],
        "stage_rules": {"confirm_max": session["stage_rules"]["confirm_max"],
                        "confirm_exact": session["stage_rules"]["confirm_exact"]},
        "week": session["week"],
        "season": session["season"],
        "targets": copy.deepcopy(session["targets"]),
        "lessons": dict(session["lessons"]),
        "multipliers": dict(session["multipliers"]),
        "support_skills": copy.deepcopy(session["support_skills"]),
        "deck": copy.deepcopy(session.get("deck") or {"added": [], "deleted": 0, "deleted_cards": [],
                                                       "bonus_cards": 0, "tracked_from_start": False}),
    }


MARK_PATTERN = r"(?:\+t[0-9]{1,3}|\+s[0-9]{1,2}(?:\.[0-9])?|\+t|\+s|x|r|w|d(?:[1-9]|1[0-3])?)"


def parse_overrides(data) -> dict | None:
    """Validated overrides.json content, or None when absent/invalid (then nothing is overlaid)."""
    if not isinstance(data, dict) or data.get("version") != OVERRIDES_VERSION:
        return None
    rev = data.get("rev")
    if type(rev) is not int or rev < 0:
        return None
    result = {"rev": rev, "insights": None, "stage_rules": {}, "cards": []}
    insights = data.get("insights")
    if insights is not None:
        if not (isinstance(insights, list) and len(insights) <= MAX_INSIGHTS
                and all(isinstance(item, str) and item for item in insights)):
            return None
        result["insights"] = list(insights)
    rules = data.get("stage_rules") or {}
    if not isinstance(rules, dict):
        return None
    for key in ("confirm_max", "confirm_exact"):
        if key in rules:
            value = rules[key]
            if value is not None and not (type(value) is int and 1 <= value <= 5):
                return None
            result["stage_rules"][key] = value
    cards = data.get("cards") or []
    if not isinstance(cards, list):
        return None
    for card in cards:
        if not (isinstance(card, dict) and type(card.get("index")) is int and 0 <= card["index"] < 20
                and card.get("position") in ("S", "L", "O", "N") and type(card.get("rank")) is int
                and 1 <= card["rank"] <= 13 and isinstance(card.get("marks"), list)
                and all(isinstance(mark, str) and re.fullmatch(MARK_PATTERN, mark) for mark in card["marks"])):
            return None
        result["cards"].append({key: card[key] for key in ("index", "position", "rank", "marks")})
    return result


def overlay(session: dict, battle: dict | None, overrides: dict | None):
    """(session, battle) as used for scoring: the observed values with the host's corrections on top."""
    if not overrides:
        return session, battle
    session = copy.deepcopy(session)
    if overrides["insights"] is not None:
        session["insights"] = list(overrides["insights"])
        session["insight_count"] = len(overrides["insights"])
    for key, value in overrides["stage_rules"].items():
        session["stage_rules"][key] = value
    if battle and battle.get("hand") and overrides["cards"]:
        battle = copy.deepcopy(battle)
        for fix in overrides["cards"]:
            if fix["index"] < len(battle["hand"]):
                card = battle["hand"][fix["index"]]
                # Bound to the card that was corrected: a new hand at that slot ignores the old mark.
                if card["position"] == fix["position"] and card["rank"] == fix["rank"]:
                    card["marks"] = list(fix["marks"])
    return session, battle


class SessionStore:
    """Load the worker's own session each frame, apply observations, write only on change; read host overrides."""

    def __init__(self, path: Path = SESSION_PATH, overrides_path: Path | None = None):
        self.path = Path(path)
        self.overrides_path = Path(overrides_path) if overrides_path else self.path.with_name("overrides.json")
        self._overrides_key = None
        self._overrides = None

    def update(self, screen: str, readings: dict) -> dict:
        current = load(self.path)
        updated = apply(current, screen, readings)
        if updated != current:
            try:
                save(updated, self.path)
            except OSError:
                pass  # A locked file must not stop recognition; the next frame retries.
        return updated

    def save_deck(self, observed: dict, deck: dict) -> bool:
        """Merge a verified pick into the current run only. Never save host overrides to session.json."""
        current = load(self.path)
        if any(current[key] != observed.get(key) for key in ("season", "week", "deck")):
            return False
        current["deck"] = deck
        try:
            save(current, self.path)
        except OSError:
            return False
        return True

    def overrides(self) -> dict | None:
        """Host corrections, re-parsed only when the file's mtime/size changed."""
        try:
            stat = self.overrides_path.stat()
        except OSError:
            self._overrides_key, self._overrides = None, None
            return None
        key = (stat.st_mtime_ns, stat.st_size)
        if key != self._overrides_key:
            try:
                self._overrides = parse_overrides(json.loads(self.overrides_path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                self._overrides = None
            self._overrides_key = key
        return self._overrides
