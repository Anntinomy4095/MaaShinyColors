"""283 Stage 自动编队: pick the P card and four S cards for a 283 Stage unit from 持有卡牌 (pure, no I/O, no input).

Evidence:

- the 283 ユニット編成 page holds one P and four S cards in the positions ステラ / ルーナ / ソール / ノヴァ, no guest,
  ユニット1–10 (12-02 #102/#125, 12-18 t=4.5); the units are 283 Stage's own, not the W.I.N.G. ones;
- each card shows 補正値 Vo/Da/Vi; on all eight S cards seen (two units) the largest 補正値 is the card's specialty
  (``ui/game-assets/manifest.json``), so a team of one specialty raises one attribute;
- the community concentrates on one attribute (stage turns 1/3/5 use the lesson attribute / the highest stat), and
  prefers mental-recovery supports, then 経験. The S card's 283
  stage-skill tag (メンタル / 経験 / +センス / +テクニック / 変更) is not in the local card data; a card that has not been
  read counts as the average skill of its series;
- SSR is the recommendation floor, not an eligibility rule. Unit 3 (12-21 #180) contains R supports.
  A P of lower rarity was seen in a unit (12-02 #102), so P cards have no rarity floor.

Ranking: the expected stage multiplier of the whole team (stage283_card_power: 補正値, ability caps,
leader skill, active skills by charge and effect). A card's 補正値 is the one read in the game, else the value of its series and training. Equal cards are
ordered by stage skill, ability cap, level, card id.

W.I.N.G. rules reused (agent/core/team_slot_rules.py): no idol twice across P and S; support
characters other than 七草はづき and external collaboration idols are not eligible (283 is not a verified
collaboration scenario). Every chosen id comes from ``owned``; nothing is invented.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from typing import Any, Iterable, Mapping, NamedTuple

from agent.core import stage283_card_power as power
from agent.core.auto_team import _limit_break, card_level, rarity
from agent.core.team_slot_rules import eligible, identity

ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = ROOT / "ui" / "game-assets" / "manifest.json"
MODEL_VERSION = "stage283-team-v8"
ATTRIBUTES = ("Vo", "Da", "Vi")
POSITIONS = ("ステラ", "ルーナ", "ソール", "ノヴァ")   # S1..S4 on the 283 ユニット編成 page
SLOTS = ("P", "S1", "S2", "S3", "S4")
SCENARIO = "283"
MIN_S_RARITY = "SSR"
RARITY_RANK = {"UR": 4, "SSR": 3, "SR": 2, "R": 1, "N": 0}
# 283 stage-skill tag of an S card (shown under its name on ユニット編成) -> preference. Mental recovery first, then
# 経験 (players ran 4 mental or 3 mental + 1 経験); the others add score or swaps.
SKILL_WEIGHT = {"メンタル": 3, "経験": 2, "+センス": 1, "×センス": 1, "+テクニック": 1, "変更": 1}
UNREAD_SKILL = 1.5
_SPECIALTY = {"Vocal": "Vo", "Dance": "Da", "Visual": "Vi"}

_LIB_CACHE: dict[str, Any] = {"sig": None, "cards": None, "version": None}
_MANIFEST_CACHE: dict[tuple[str, int, int], tuple[dict[str, tuple[str, ...]], str]] = {}


def specialty_attrs(text: Any) -> tuple[str, ...]:
    """Ordered Vo/Da/Vi of a manifest specialty: "Dance & Vocal" -> (Da, Vo), "Dance (Vocal)" -> (Da, Vo),
    "Balanced" / unknown -> ()."""
    if not isinstance(text, str):
        return ()
    out: list[str] = []
    for word in re.findall(r"Vocal|Dance|Visual", text):
        if _SPECIALTY[word] not in out:
            out.append(_SPECIALTY[word])
    return tuple(out)


def specialties_from_manifest(manifest: Mapping[str, Any]) -> dict[str, tuple[str, ...]]:
    """{card id: specialty attrs} of a parsed ``ui/game-assets/manifest.json`` (``p_cards`` + ``cards``)."""
    out: dict[str, tuple[str, ...]] = {}
    for card in [*(manifest.get("p_cards") or ()), *(manifest.get("cards") or ())]:
        if isinstance(card, Mapping) and card.get("id") is not None:
            out.setdefault(str(card["id"]), specialty_attrs(card.get("specialty")))
    return out


def _rows(owned: Mapping[str, Any], cards: Mapping[str, Mapping[str, Any]], kind: str,
          specialties: Mapping[str, Iterable[str]], excluded: dict[str, str], min_rarity: int) -> list[dict]:
    details = owned.get("details") or {}
    slot = "p" if kind == "P" else "active"
    out = []
    for raw in owned.get(kind.lower()) or ():
        card_id = str(raw)
        card = cards.get(card_id)
        if not card:
            excluded[card_id] = "no_card_data"
            continue
        if not eligible(card, slot, SCENARIO):
            excluded[card_id] = "not_eligible"
            continue
        rank = rarity(card)
        if rank < min_rarity:
            excluded[card_id] = "rarity_below_min"
            continue
        scanned, lb = (details.get(card_id) or {}).get("level"), _limit_break(details, card_id)
        if type(scanned) is int and 1 <= scanned <= 100:
            level, level_source = scanned, "observed"
        else:
            level = card_level(card, lb) if lb is not None else 0
            level_source = "cap" if level else "unknown"
        attrs = tuple(specialties.get(card_id) or ())
        out.append({"id": card_id, "idol": identity(card), "rarity": rank, "level": level,
                    "level_source": level_source, "attrs": attrs, "card": card, "cap": power.cap(card, lb),
                    "bonus": power.estimated_bonus(card, attrs, level, lb), "measured": False})
    return out


def _valid_bonus(value: Any) -> bool:
    return isinstance(value, Mapping) and all(type(value.get(a)) is int and 0 <= value[a] <= 100 for a in ATTRIBUTES)


def _best_four(ss: list[dict], used: set[str], lock: Iterable[str] = ()) -> list[dict]:
    """The first four S cards of different idols, the locked ones always among them ([] when they do not fit)."""
    lock, picked = set(lock), []
    has_ur = False
    for s in (*(s for s in ss if s["id"] in lock), *ss) if lock else ss:
        if len(picked) == 4:
            break
        ur = s["rarity"] == RARITY_RANK["UR"]
        if s["idol"] and s["idol"] not in used and not (has_ur and ur):
            has_ur |= ur
            picked.append(s)
            used.add(s["idol"])
    if lock:
        if not lock <= {s["id"] for s in picked}:
            return []
        picked.sort(key=ss.index)
    return picked


def _replacement(four: list[dict], candidate: dict) -> dict | None:
    """A swap must remove both conflicts. Two different occupied slots cannot be replaced at once."""
    conflicts = [s for s in four if s["idol"] == candidate["idol"]
                 or s["rarity"] == candidate["rarity"] == RARITY_RANK["UR"]]
    return None if len(conflicts) > 1 else conflicts[0] if conflicts else four[-1]


class _Pool(NamedTuple):
    """The usable owned cards with everything a team's worth depends on."""
    ps: list
    ss: list
    excluded: dict
    tags: dict
    details: dict
    aligned: set
    leaders: dict
    skill: dict


class _Team(NamedTuple):
    value: tuple      # value[0] = power.team_value, then the tie breakers
    p: dict
    four: list
    axis: str | None

    @property
    def rows(self) -> tuple:
        return (self.p, *self.four)


def _pool(owned, cards, specialties, skill_tags, skill_details, role_target, min_s_rarity, bonuses) -> _Pool:
    from agent.core.stage283_team_skills import valid_skill

    excluded: dict[str, str] = {}
    ps = _rows(owned, cards, "P", specialties, excluded, 0)
    ss = _rows(owned, cards, "S", specialties, excluded, RARITY_RANK[min_s_rarity])
    for row in (*ps, *ss):
        if _valid_bonus((bonuses or {}).get(row["id"])):
            row.update(bonus={a: bonuses[row["id"]][a] for a in ATTRIBUTES}, measured=True)
    tags = {cid: tag for cid, tag in (skill_tags or {}).items() if isinstance(tag, str) and tag in SKILL_WEIGHT}
    # Exact charge conditions only. A full house need not count as two pair or three of a kind.
    details = {cid: item for cid, item in (skill_details or {}).items() if valid_skill(item)}
    aligned = {s["id"] for s in ss if s["id"] in details and not details[s["id"]].get("display_max")
               and role_target in ("flush", "full_house", "straight") and details[s["id"]]["condition"] == role_target}
    leaders = {p["id"]: power.leader(p["card"], details.get(p["id"])) for p in ps}
    skill = {s["id"]: power.skill_gain(s["card"], details.get(s["id"]), tags.get(s["id"]), role_target) for s in ss}
    return _Pool(ps, ss, excluded, tags, details, aligned, leaders, skill)


def _ordered(pool: _Pool, ss: list[dict], axis: str | None) -> list[dict]:
    return sorted(ss, key=lambda s: (
        -round(power.marginal(s["bonus"], axis) + power.bonus_points(pool.skill[s["id"]]), 2),
        -SKILL_WEIGHT.get(pool.tags.get(s["id"], ""), UNREAD_SKILL),
        s["id"] not in pool.aligned, -s["cap"], -s["level"], s["id"]))


def _rate(pool: _Pool, p: dict, four: list[dict], axis: str | None) -> _Team:
    team = (p, *four)
    return _Team((round(power.team_value([r["bonus"] for r in team], [r["cap"] for r in team], axis,
                                         pool.leaders[p["id"]] + sum(pool.skill[s["id"]] for s in four)), 4),
                  sum(SKILL_WEIGHT.get(pool.tags.get(s["id"], ""), UNREAD_SKILL) for s in four),
                  sum(s["id"] in pool.aligned for s in four), sum(r["cap"] for r in team), sum(r["level"] for r in team)),
                 p, four, axis)


def _teams(pool: _Pool, ps: list[dict], ss: list[dict], attrs, lock=()) -> Iterable[_Team]:
    """The best team of every P card on every attribute of ``attrs``."""
    for axis in attrs:
        ordered = _ordered(pool, ss, axis)
        for p in sorted(ps, key=lambda r: r["id"]):
            four = _best_four(ordered, {p["idol"]}, lock) if p["idol"] else []
            if len(four) == 4:
                yield _rate(pool, p, four, axis)


def _best(teams: Iterable[_Team]) -> _Team | None:
    best = None
    for team in teams:
        if best is None or team.value > best.value:
            best = team
    return best


def _attrs(main_attr: str, rows) -> tuple:
    return (main_attr,) if main_attr != "auto" else (
        ATTRIBUTES if any(r["attrs"] or r["measured"] for r in rows) else (None,))


def choose(owned: Mapping[str, Any], cards: Mapping[str, Mapping[str, Any]], *,
           specialties: Mapping[str, Iterable[str]] | None = None, main_attr: str = "auto",
           p_card: str | None = None, skill_tags: Mapping[str, str] | None = None,
           skill_details: Mapping[str, Mapping] | None = None, role_target: str = "auto",
           min_s_rarity: str = MIN_S_RARITY,
           bonuses: Mapping[str, Mapping[str, int]] | None = None, pick: Iterable[str] | None = None,
           lock: Iterable[str] = (), exclude: Iterable[str] = ()) -> dict:
    """The 283 Stage team: ``{"status": "ok" | "rejected", "p_card", "s_cards" [S1..S4], "main_attr",
    "attr_source" ("fixed" | "bonus" | "s_cards" | "unknown"), "idols", "notes", "excluded" {id: reason}}``.

    ``pick``: the team the player chose instead ([P, 4 S]), rated as it is; ``lock`` / ``exclude``: cards the team must
    / must not contain.
    ``owned``: ``prefs.owned_cards`` (``p`` / ``s`` ids, ``details`` Lv/凸); ``cards``: ``team_recommend.load_library``
    cards; ``specialties``: :func:`specialties_from_manifest`; ``main_attr``: "auto" or Vo/Da/Vi; ``p_card``: a fixed
    owned P card (else Maa picks it); ``skill_tags``: {S card id: 283 stage-skill tag} read from the game.
    ``bonuses``: observed Vo/Da/Vi percentages per card; the other cards use the value of their series and training.
    ``value``: expected stage multiplier relative to a team without any bonus.
    ``levels`` distinguishes actual observed levels from limit-break caps used for ranking; the latter are estimates."""
    if main_attr != "auto" and main_attr not in ATTRIBUTES:
        raise ValueError("main_attr 必须是 auto/Vo/Da/Vi")
    if min_s_rarity not in RARITY_RANK:
        raise ValueError("min_s_rarity 必须是 UR/SSR/SR/R/N")
    specialties = specialties or {}
    notes: list[str] = []
    pool = _pool(owned, cards, specialties, skill_tags, skill_details, role_target, min_s_rarity, bonuses)
    ps, ss, excluded, tags, details, aligned, *_ = pool
    lock, exclude = {str(c) for c in lock}, {str(c) for c in exclude}
    constrained = pick is None and bool(lock or exclude)
    if pick is not None:
        chosen = [str(c) for c in pick]
        ps, ss = [p for p in ps if p["id"] in chosen[:1]], [s for s in ss if s["id"] in chosen[1:]]
        if len(ps) != 1 or len(ss) != 4:
            notes.append("pick_unusable")
            ps, ss = [], []
    elif p_card is not None:
        ps = [p for p in ps if p["id"] == str(p_card)]
        if not ps:
            notes.append("p_card_unusable")
    if lock or exclude:
        locked_p = {p["id"] for p in ps} & lock
        ps = [p for p in ps if p["id"] not in exclude and (not locked_p or p["id"] in locked_p)]
        ss = [s for s in ss if s["id"] not in exclude]
        lock -= locked_p
    # Evaluate legal teams jointly. A fixed P may rule out the strongest S of a nominally dominant attribute.
    viable_ps = [p for p in ps if len(_best_four(ss, {p["idol"]}, lock)) == 4]
    viable_ss = [s for s in ss if any(s["idol"] != p["idol"] for p in viable_ps)]
    if viable_ps:
        ps, ss = viable_ps, viable_ss
    attrs = _attrs(main_attr, (*ps, *ss))
    best = _best(_teams(pool, ps, ss, attrs, lock))
    attr = best.axis if best else attrs[0]
    measured = best is not None and all(r["measured"] for r in best.rows)
    source = "fixed" if main_attr != "auto" else "bonus" if measured else "s_cards" if attr else "unknown"
    if attr is None:
        notes.append("attr_unknown")
    if best is None:
        if pick is None:
            notes.append("no_p_card" if not ps else "constraints_unusable" if constrained else "not_enough_s_cards")
        elif "pick_unusable" not in notes:            # two cards of one idol
            notes.append("pick_unusable")
        return {"status": "rejected", "p_card": None, "s_cards": [], "main_attr": attr, "attr_source": source,
                "idols": [], "notes": notes, "excluded": excluded}
    value, p, four, _ = best
    matched = sum(1 for s in four if attr and s["attrs"][:1] == (attr,))
    if bonuses and not measured:
        notes.append("bonuses_incomplete")
    if not measured and attr and matched < 4:
        notes.append(f"s_off_attr:{4 - matched}")
    known = [tags.get(s["id"]) for s in four if tags.get(s["id"]) in SKILL_WEIGHT]
    if len(known) < 4:
        notes.append("stage_skills_partial" if any(s["id"] in tags for s in ss) else "stage_skills_unknown")
    notes += [f"level_unknown:{r['id']}" for r in (p, *four) if not r["level"]]
    notes += [f"level_estimated:{r['id']}" for r in (p, *four) if r["level"] and r["level_source"] == "cap"]
    return {"status": "ok", "p_card": p["id"], "s_cards": [s["id"] for s in four], "main_attr": attr,
            "charge_matches": [s["id"] for s in four if s["id"] in aligned],
            "charge_coverage": sum(s["id"] in details for s in ss),
            "support_candidates": len(ss),
            "value": value[0],
            "score": power.score(value[0]),
            "bonus_sum": {a: round(sum(r["bonus"][a] for r in (p, *four))) for a in ATTRIBUTES},
            "ability_cap": power.BASE_CAP + sum(r["cap"] for r in (p, *four)),
            "power": {r["id"]: {"series": power.series(r["card"]).zh, "measured": r["measured"],
                                # Of two listed attributes the favoured one is unknown until the card is read.
                                "bonus": ({a: round(r["bonus"][a]) for a in ATTRIBUTES}
                                          if r["measured"] or len(r["attrs"]) == 1 else None)} for r in (p, *four)},
            "attr_source": source, "mental_supports": known.count("メンタル"), "exp_supports": known.count("経験"),
            "total_bonus": ({a: sum(r["bonus"][a] for r in (p, *four)) for a in ATTRIBUTES}
                            if measured else None),
            "levels": {r["id"]: {"value": r["level"], "source": r["level_source"]} for r in (p, *four)},
            "idols": [p["idol"], *(s["idol"] for s in four)], "notes": notes,
            "excluded": excluded}


SWAP_LIMIT, SWAP_GAP = 3, 2.0        # other S cards for one slot, at most this many points below the best team
P_LIMIT, OTHER_GAP = 2, 15.0         # other P idols, and the other attributes
HINT_LIMIT, HINT_MIN = 3, .3         # as the W.I.N.G. 「训练后可加入推荐」 (true_end.optimizer.training_hints)


def compare(owned: Mapping[str, Any], cards: Mapping[str, Mapping[str, Any]], *,
            specialties: Mapping[str, Iterable[str]] | None = None, main_attr: str = "auto", p_card: str | None = None,
            skill_tags: Mapping[str, str] | None = None, skill_details: Mapping[str, Mapping] | None = None,
            role_target: str = "auto", min_s_rarity: str = MIN_S_RARITY,
            bonuses: Mapping[str, Mapping[str, int]] | None = None) -> dict:
    """The other teams and the S cards worth training, beside :func:`choose` (; same shape as W.I.N.G.).

    ``best``: the recommended team; ``alternatives``: other S cards that rate about the same, the best teams of other P
    idols (Maa picks the P) and of the other attributes (主属性 自动), best first; ``training_hints``: owned S cards that
    raise the team once trained to the level cap of their 凸 (never 凸)."""
    pool = _pool(owned, cards, specialties or {}, skill_tags, skill_details, role_target, min_s_rarity, bonuses)
    ps = [p for p in pool.ps if p_card is None or p["id"] == str(p_card)]
    attrs = _attrs(main_attr, (*ps, *pool.ss))
    teams = list(_teams(pool, ps, pool.ss, attrs))
    best = _best(teams)
    if best is None:
        return {"best": None, "alternatives": [], "training_hints": []}
    score = lambda team: power.score(team.value[0])  # noqa: E731
    base, ids = score(best), {r["id"] for r in best.rows}
    ordered = _ordered(pool, pool.ss, best.axis)
    found, idols = [], set()
    for s in ordered:                                   # one card per idol, for the member it replaces at the least cost
        if len(idols) == 12:
            break
        if s["id"] in ids or not s["idol"] or s["idol"] in idols or s["idol"] == best.p["idol"]:
            continue
        out = _replacement(best.four, s)
        if out is None:
            continue
        idols.add(s["idol"])
        found.append(("swap", _rate(pool, best.p, [s if m is out else m for m in best.four], best.axis)))
    found = sorted((x for x in found if base - score(x[1]) <= SWAP_GAP), key=lambda x: -score(x[1]))[:SWAP_LIMIT]
    seen = {best.p["idol"]}
    for team in sorted((t for t in teams if t.axis == best.axis), key=lambda t: tuple(-v for v in t.value)):
        if len(seen) > P_LIMIT or base - score(team) > OTHER_GAP:
            break
        if team.p["idol"] not in seen:
            seen.add(team.p["idol"])
            found.append(("p", team))
    for axis in attrs:
        team = _best(t for t in teams if t.axis == axis)
        if axis != best.axis and team and base - score(team) <= OTHER_GAP:
            found.append(("attr", team))

    listed, kept = {frozenset(ids)}, []                 # a small roster can give the same five cards twice
    for kind, team in sorted(found, key=lambda x: -score(x[1])):
        members = frozenset(r["id"] for r in team.rows)
        if members not in listed:
            listed.add(members)
            kept.append((kind, team))

    def total(team, axis):
        return sum(r["bonus"][axis] for r in team.rows) if axis else 0

    rows = [{"kind": kind, "p_card": t.p["id"], "s_cards": [s["id"] for s in t.four], "main_attr": t.axis,
             "score": score(t), "score_delta": round(score(t) - base, 1), "bonus": round(total(t, t.axis)),
             "bonus_delta": round(total(t, t.axis) - total(best, t.axis)) if t.axis == best.axis else None,
             "cap_delta": sum(r["cap"] for r in t.rows) - sum(r["cap"] for r in best.rows)}
            for kind, t in kept]
    details, hints = owned.get("details") or {}, []
    for s in pool.ss:
        lb = _limit_break(details, s["id"])
        target = card_level(s["card"], lb) if lb is not None else 0
        if s["level_source"] != "observed" or s["level"] >= target or s["idol"] == best.p["idol"]:
            continue
        before = power.estimated_bonus(s["card"], s["attrs"], s["level"], lb)
        after = power.estimated_bonus(s["card"], s["attrs"], target, lb)
        raised = {**s, "level": target, "bonus": {a: s["bonus"][a] * after[a] / before[a] if s["measured"] else after[a]
                                                  for a in ATTRIBUTES}}
        out = _replacement(best.four, s)
        if out is None:
            continue
        gain = round(score(_rate(pool, best.p, [raised if m is out else m for m in best.four], best.axis)) - base, 1)
        if gain >= HINT_MIN:
            hints.append({"card_id": s["id"], "level": s["level"], "target_level": target, "limit_break": lb,
                          "slot": f"S{best.four.index(out) + 1}", "replaces": out["id"], "gain": gain})
    hints.sort(key=lambda h: (-h["gain"], h["card_id"]))
    return {"best": {"p_card": best.p["id"], "s_cards": [s["id"] for s in best.four], "main_attr": best.axis, "score": base},
            "alternatives": rows, "training_hints": hints[:HINT_LIMIT]}


_ROLE_ZH = {"flush": "同花", "full_house": "葫芦", "straight": "顺子"}


def why(team: Mapping[str, Any], specialties: Mapping[str, Iterable[str]], role_target: str = "auto") -> list[str]:
    """Up to four short facts that decided a :func:`choose` result, strongest first (the order of its ranking)."""
    if team.get("status") != "ok":
        return []
    attr, bonus, out = team.get("main_attr"), team.get("bonus_sum") or team.get("total_bonus"), []
    if bonus and attr:
        out.append(f"{attr} 补正合计 +{bonus[attr]}%")
    elif attr:
        same = sum(1 for cid in team["s_cards"] if tuple(specialties.get(cid) or ())[:1] == (attr,))
        if same:
            out.append(f"{attr} 特长 S 卡 {same} 张")
        if attr in tuple(specialties.get(team["p_card"]) or ()):
            out.append(f"P 卡特长含 {attr}")
    if team.get("ability_cap"):
        out.append(f"能力上限 {team['ability_cap']}")
    if not any(str(n).startswith("stage_skills_") for n in team.get("notes") or ()):
        out += [f"{label} {team[key]} 张" for key, label in (("mental_supports", "精神回复"), ("exp_supports", "经验支援"))
                if team.get(key)]
    if team.get("charge_matches") and role_target in _ROLE_ZH:
        out.append(f"{_ROLE_ZH[role_target]}充能 {len(team['charge_matches'])} 张")
    levels = [row.get("value") for row in (team.get("levels") or {}).values() if row.get("source") == "observed"]
    if len(levels) == 5:
        out.append(f"平均 Lv.{round(sum(levels) / 5)}")
    return out[:4]


def expected_slots(team: Mapping[str, Any]) -> dict[str, str]:
    """{"P", "S1".."S4"} of a :func:`choose` result, the shape ``wing_team_edit.next_slot`` / ``team_rule_problems``
    take (no guest on the 283 page)."""
    if team.get("status") != "ok":
        return {}
    out = {"P": str(team["p_card"])}
    out.update({f"S{i + 1}": str(card) for i, card in enumerate(team["s_cards"][:4])})
    return out


def _file_sig(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
        return (int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return None


def _manifest_specialties(manifest_path: str | Path | None = None) -> tuple[dict[str, tuple[str, ...]], str]:
    path = Path(manifest_path) if manifest_path else MANIFEST_PATH
    sig = _file_sig(path)
    if sig is None:
        return {}, "missing"
    key = (str(path.resolve()), sig[0], sig[1])
    cached = _MANIFEST_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        spec = specialties_from_manifest(data)
    except (OSError, ValueError):
        return {}, "invalid"
    _MANIFEST_CACHE.clear()
    result = spec, _digest(spec)
    _MANIFEST_CACHE[key] = result
    return result


def _default_library() -> tuple[dict[str, Mapping[str, Any]], str]:
    from agent.core import team_recommend as tr

    # Mirror team_recommend.load_library's inputs, including the legacy DB and converted snapshot files.
    paths = [tr.DEFAULT_MAP, *tr.DEFAULT_DATABASES]
    for folder in sorted(tr.SCDB_ROOT.glob("snapshot-*")):
        if (folder / "manifest.json").is_file():
            paths.extend([folder / "manifest.json", folder / "converted-cards.json", *sorted(folder.glob("merged-*.json"))])
    sig = tuple((str(path), _file_sig(path)) for path in paths)
    if _LIB_CACHE["sig"] == sig and _LIB_CACHE["cards"] is not None:
        return _LIB_CACHE["cards"], _LIB_CACHE["version"]
    loaded = tr.load_library()
    cards = loaded["cards"]
    version = _digest(sig)
    _LIB_CACHE.update(sig=sig, cards=cards, version=version)
    return cards, version


def _digest(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()[:16]


def input_version(owned: Mapping[str, Any] | None, *, main_attr: str = "auto", unit_slot: int = 1,
                  p_card: str | None = None, role_target: str = "auto", min_s_rarity: str = MIN_S_RARITY,
                  model_version: str = MODEL_VERSION, library_version: str | None = None,
                  manifest_version: str | None = None, skill_tags: Mapping[str, str] | None = None,
                  skill_details: Mapping[str, Mapping] | None = None,
                  bonuses: Mapping[str, Mapping[str, int]] | None = None, pick: Iterable[str] | None = None) -> str:
    """Deterministic digest identifying the exact recommendation inputs and model version."""
    owned = owned or {}
    details = owned.get("details") or {}
    canon = {
        "m": model_version,
        "skill_weights": SKILL_WEIGHT,
        "skills": skill_details or {},
        "axes": ATTRIBUTES,
        "lib": library_version or "",
        "man": manifest_version or "",
        "slot": int(unit_slot),
        "attr": main_attr,
        "p_fixed": None if p_card is None else str(p_card),
        "role": role_target,
        "min_s": min_s_rarity,
        "p": sorted(str(x) for x in owned.get("p") or ()),
        "s": sorted(str(x) for x in owned.get("s") or ()),
        "d": {str(k): {fk: details[k][fk] for fk in sorted(details[k]) if fk in ("level", "limit_break")}
              for k in sorted(details) if isinstance(details.get(k), Mapping)},
        "tags": {str(k): str(v) for k, v in sorted((skill_tags or {}).items())},
        "bonus": {str(k): {a: values[a] for a in ATTRIBUTES if a in values}
                  for k, values in (bonuses or {}).items() if isinstance(values, Mapping)},
    }
    if pick is not None:
        canon["pick"] = [str(c) for c in pick]
    return _digest(canon)


def _problem_text(problem: str) -> str:
    """The player's wording of one ``team_rule_problems`` code."""
    if problem.endswith("_guest_only"):
        return "支援角色只能放在 Guest"
    if problem.startswith("team_duplicate_idol"):
        return "编队里有重复偶像"
    if problem == "team_too_many_s_ur":
        return "每队最多 1 张 UR 支援卡"
    return "推荐的编队不完整"


def _reason_text(status: str, notes: list[str], rule_problems: list[str]) -> str | None:
    if status == "ok":
        return None
    if rule_problems:
        return "；".join(dict.fromkeys(_problem_text(p) for p in rule_problems))
    if "owned_cards_missing" in notes:
        return "请先同步持有卡牌"
    if "pick_unusable" in notes:
        return "所选编队有卡不可用"
    if "constraints_unusable" in notes:
        return "没有符合锁定和排除的编队"
    if "p_card_unusable" in notes:
        return "指定 P 卡不可用"
    if "no_p_card" in notes:
        return "缺少可用 P 卡"
    if "not_enough_s_cards" in notes:
        return "可用 SSR/UR S 卡不足 4 张"
    return notes[0] if notes else status


def prepare(owned_cards: Any, *, main_attr: str = "auto", unit_slot: int = 1, p_card: str | None = None,
            role_target: str = "auto", skill_tags: Mapping[str, str] | None = None,
            skill_details: Mapping[str, Mapping] | None = None,
            bonuses: Mapping[str, Mapping[str, int]] | None = None, min_s_rarity: str = MIN_S_RARITY,
            cards: Mapping[str, Mapping[str, Any]] | None = None, manifest_path: str | Path | None = None,
            specialties: Mapping[str, Iterable[str]] | None = None,
            current_cards: Mapping[str, Any] | None = None,
            unlisted: Iterable[str] | None = None, pick: Iterable[str] | None = None,
            lock: Iterable[str] = (), exclude: Iterable[str] = (), extras: bool = False) -> dict[str, Any]:
    """Unified recommendation entry shared by advisor CLI, host UI preview and Stage283Executor.

    Returns a JSON-serializable dict with ``status`` (``"ok"`` | ``"rejected"`` | ``"empty"``), ``version``,
    ``model_version``, ``unit_slot``, ``p_card``, ``s_cards``, ``expected``, ``main_attr``, ``attr_source``,
    ``ranking_basis``, ``evidence``, ``notes``, ``excluded``, ``rule_problems``, ``reason``, and ``placement``.
    ``pick``: the team chosen in the panel ([P, 4 S]); ``extras`` adds ``more`` (:func:`compare`) for the panel only.
    """
    from agent.core.card_inventory import sanitize_owned_cards
    from agent.core.wing_team_edit import team_rule_problems

    owned = sanitize_owned_cards(owned_cards)
    if unlisted is None and cards is None:
        from agent.core.stage283_team_observations import unlisted as load_unlisted
        unlisted = load_unlisted()
    # Cards the 283 picker does not list leave the candidates, and so change the version digest too.
    skipped = set(unlisted or ()) & {*(owned or {}).get("p", ()), *(owned or {}).get("s", ())}
    if skipped:
        owned = {**owned, "p": [c for c in owned["p"] if c not in skipped],
                 "s": [c for c in owned["s"] if c not in skipped]}
    if main_attr != "auto" and main_attr not in ATTRIBUTES:
        return {"status": "rejected", "model_version": MODEL_VERSION, "version": None, "unit_slot": unit_slot,
                "p_card": None, "s_cards": [], "expected": {}, "main_attr": None, "attr_source": "invalid",
                "ranking_basis": None, "evidence": {}, "notes": ["invalid_main_attr"], "excluded": {},
                "rule_problems": [], "reason": "主属性无效", "placement": None, "team": None,
                "levels": {}, "total_bonus": None, "slots": {}}
    if not owned or (not owned["p"] and not owned["s"]):
        ver = input_version(owned, main_attr=main_attr, unit_slot=unit_slot, p_card=p_card,
                            role_target=role_target, min_s_rarity=min_s_rarity)
        return {"status": "empty", "model_version": MODEL_VERSION, "version": ver, "unit_slot": unit_slot,
                "p_card": None, "s_cards": [], "expected": {}, "main_attr": None, "attr_source": "unknown",
                "ranking_basis": None, "evidence": {}, "notes": ["owned_cards_missing"], "excluded": {},
                "rule_problems": [], "reason": "请先同步持有卡牌", "placement": None, "team": None,
                "levels": {}, "total_bonus": None, "slots": {}}
    if not owned["p"] or not owned["s"]:
        notes = ["no_p_card" if not owned["p"] else "not_enough_s_cards"]
        ver = input_version(owned, main_attr=main_attr, unit_slot=unit_slot, p_card=p_card,
                            role_target=role_target, min_s_rarity=min_s_rarity)
        return {"status": "rejected", "model_version": MODEL_VERSION, "version": ver, "unit_slot": unit_slot,
                "p_card": None, "s_cards": [], "expected": {}, "main_attr": None, "attr_source": "unknown",
                "ranking_basis": None, "evidence": {}, "notes": notes, "excluded": {},
                "rule_problems": [], "reason": _reason_text("rejected", notes, []), "placement": None, "team": None,
                "levels": {}, "total_bonus": None, "slots": {}}
    if cards is None and specialties is None and skill_tags is None and bonuses is None and skill_details is None:
        from agent.core.stage283_team_observations import observed_for
        skill_tags, bonuses, skill_details = observed_for(owned, include_skills=True)
    if cards is None:
        cards, lib_ver = _default_library()
    else:
        lib_ver = _digest(cards)
    if specialties is None:
        spec, man_ver = _manifest_specialties(manifest_path)
    else:
        spec = {cid: tuple(attrs) for cid, attrs in specialties.items()}
        man_ver = _digest(spec)
    ver = input_version(owned, main_attr=main_attr, unit_slot=unit_slot, p_card=p_card,
                        role_target=role_target, min_s_rarity=min_s_rarity,
                        library_version=lib_ver, manifest_version=man_ver,
                        skill_tags=skill_tags, bonuses=bonuses, skill_details=skill_details, pick=pick)
    team = choose(owned, cards, specialties=spec, main_attr=main_attr, p_card=p_card,
                  skill_details=skill_details, role_target=role_target,
                  skill_tags=skill_tags, min_s_rarity=min_s_rarity, bonuses=bonuses, pick=pick, lock=lock, exclude=exclude)
    more = compare(owned, cards, specialties=spec, main_attr=main_attr, p_card=p_card, skill_details=skill_details,
                   role_target=role_target, skill_tags=skill_tags, min_s_rarity=min_s_rarity,
                   bonuses=bonuses) if extras else None
    expected = expected_slots(team)
    problems = team_rule_problems(expected, scenario=SCENARIO) if team.get("status") == "ok" else []
    status = "ok" if team.get("status") == "ok" and not problems else "rejected"
    if status != "ok":
        expected = {}
    notes = list(team.get("notes") or [])
    levels = dict(team.get("levels") or {})
    chosen_ids = [team["p_card"], *(team.get("s_cards") or ())] if team.get("status") == "ok" else []
    tags_map = dict(skill_tags or {})
    bonuses_map, by_card = bonuses or {}, team.get("power") or {}
    evidence = {}
    slots_info = {}
    for cid in chosen_ids:
        card = cards.get(cid) or {}
        lv = levels.get(cid) or {"value": 0, "source": "unknown"}
        evidence[cid] = {
            "level": lv.get("value", 0),
            "level_source": lv.get("source", "unknown"),
            "rarity": card.get("rarity"),
            "specialty": list(spec.get(cid) or ()),
            "skill_tag": tags_map.get(cid),
            "skill": (skill_details or {}).get(cid),
            "bonus": dict(bonuses_map[cid]) if isinstance(bonuses_map.get(cid), Mapping) else None,
            "bonus_estimate": None if by_card[cid]["measured"] else by_card[cid]["bonus"],
            "series": by_card[cid]["series"],
        }
    if status == "ok":
        for slot_name, cid in expected.items():
            card = cards.get(cid) or {}
            lv = levels.get(cid) or {"value": 0, "source": "unknown"}
            slots_info[slot_name] = {
                "id": cid,
                "name": card.get("name"),
                "idol": card.get("idol"),
                "rarity": card.get("rarity"),
                "level": lv.get("value", 0),
                "level_source": lv.get("source", "unknown"),
                "specialty": list(spec.get(cid) or ()),
            }
    attr_source = team.get("attr_source")
    ranking_basis = ("measured_bonus" if team.get("total_bonus") is not None
                     else "card_power")
    placement = None
    if status == "ok" and current_cards is not None:
        from agent.core import stage283_team_edit as te
        placement = te.assign_positions(current_cards, team["p_card"], team["s_cards"])
    return {
        "status": status,
        "model_version": MODEL_VERSION,
        "version": ver,
        "unit_slot": unit_slot,
        "role_target": role_target,
        "p_card": team.get("p_card") if status == "ok" else None,
        "s_cards": list(team.get("s_cards") or []) if status == "ok" else [],
        "expected": expected,
        "main_attr": team.get("main_attr"),
        "attr_source": attr_source,
        "ranking_basis": ranking_basis,
        "mental_supports": team.get("mental_supports", 0),
        "exp_supports": team.get("exp_supports", 0),
        "total_bonus": team.get("total_bonus"),
        "bonus_sum": team.get("bonus_sum"),
        "ability_cap": team.get("ability_cap"),
        "value": team.get("value"),
        "score": team.get("score"),
        "more": more,
        "levels": levels,
        "idols": list(team.get("idols") or []) if status == "ok" else [],
        "evidence": evidence,
        "slots": slots_info,
        "notes": notes,
        "why": why(team, spec, role_target) if status == "ok" else [],
        "excluded": {**(team.get("excluded") or {}), **dict.fromkeys(skipped, "not_in_283_list")},
        "rule_problems": problems,
        "reason": _reason_text(status, notes, problems),
        "placement": placement,
        "team": team,
    }
