"""S cores (「S 侧大多通用」): strong 4 出战 + Guest sets per colour, computed once after the library or the
owned cards change, then combined with the chosen / candidate P at request time.

* :func:`cores_from_results` keeps, per colour, the best distinct S sets the quick search found over every P, with the
  score of each set's best P (the ``cores`` field of a v2 result; ``tools/team_precompute.py`` caches it).
* :func:`apply_cores` scores P × every cached core. A slot that conflicts with this P (same idol, excluded or unusable
  card) or misses a 锁定 card is refilled by an exact scan of that slot over the whole legal pool, and the best teams
  then get a one-slot exact improvement pass (every legal card in every slot).
* :func:`training_hints` (「练级后可入队」): owned S cards levelled to their current 凸's cap, placed in each legal slot of
  the recommended team; any that raise the fast score are returned with the slot and the gain.

Fast score only (``team_v2_features.score_team``); the slow growth rerank and the explanation run afterwards as usual.
"""
from __future__ import annotations

from collections import Counter
from time import perf_counter
from typing import Any, Callable, Iterable, Mapping, Sequence

from ..team_slot_rules import eligible, identity
from .team_v2_features import CardVector, RouteBudget, order_key, score_team

CORES_PER_COLOR = 24
RATED_CORES = 8
COLORS = ("Vo", "Da", "Vi")


def cores_from_results(results: Iterable, limit: int = CORES_PER_COLOR, rated: Iterable = ()) -> list[dict]:
    """Distinct sets of five S cards by their best score over every P seen, best first. The same five cards with
    another Guest count once, in their best arrangement. ``rated`` ((slow rating, team), best first):
    up to ``RATED_CORES`` of these sets that differ in two or more cards lead the list and carry ``rating``."""
    best: dict[frozenset, dict] = {}
    for rating, team in rated:
        active, guest = sorted(v.feature.card.card_id for v in team.active), team.guest.feature.card.card_id
        key = frozenset((*active, guest))
        if len(best) == RATED_CORES:
            break
        if all(len(key & other) <= 3 for other in best):
            best[key] = {"active": active, "guest": guest, "score": round(team.proxy.score, 4),
                         "p_card": team.p.feature.card.card_id, "rating": round(rating, 4)}
    for team in sorted(results, key=lambda t: order_key(t.proxy.score, t.proxy, t.key)):
        active, guest = sorted(v.feature.card.card_id for v in team.active), team.guest.feature.card.card_id
        key = frozenset((*active, guest))
        if key not in best:
            best[key] = {"active": active, "guest": guest, "score": round(team.proxy.score, 4),
                         "p_card": team.p.feature.card.card_id}
    return list(best.values())[:limit]                 # rated sets, then the strict order of the fast score


def merge_cores(first: Sequence[Mapping], second: Sequence[Mapping], limit: int = CORES_PER_COLOR) -> list[dict]:
    """The cores of two searches as one list with the same rules: rated sets that differ in two or more cards, best
    rating first, then the others by the fast score."""
    best: dict[frozenset, dict] = {}
    rows = [dict(r) for r in (*first, *second)]
    for row in sorted((r for r in rows if "rating" in r), key=lambda r: -r["rating"]):
        key = frozenset((*row["active"], row["guest"]))
        if len(best) < RATED_CORES and all(len(key & other) <= 3 for other in best):
            best[key] = row
    for row in sorted(rows, key=lambda r: -r["score"]):
        best.setdefault(frozenset((*row["active"], row["guest"])), {k: v for k, v in row.items() if k != "rating"})
    return list(best.values())[:limit]


def shortlist_from_cores(cores: Mapping[str, Any], owned: Iterable[str]) -> dict:
    """Small per-slot preview from successful team candidates, independent of the card's printed color. A card is
    listed once, under the slot it fills more often, and no idol appears in both slots of a color."""
    held = set(owned)
    preview = {}
    for color in COLORS:
        roles = {"active": Counter(), "guest": Counter()}
        rows = cores.get(color)
        for row in rows if isinstance(rows, list) else ():
            if not isinstance(row, Mapping):
                continue
            active, guest = row.get("active"), row.get("guest")
            for role, ids in (("active", active if isinstance(active, list) else ()), ("guest", (guest,))):
                # A card counts once per core. Counter retains the ranked input order for ties.
                legal_ids = dict.fromkeys(cid for cid in ids if isinstance(cid, str) and cid in held
                                          and eligible({"card_id": cid}, role))
                roles[role].update(legal_ids.keys())
        slots = {}
        seen = set()
        for role, other, limit in (("active", "guest", 4), ("guest", "active", 3)):
            chosen = []
            for cid, count in roles[role].most_common():
                idol = identity({"card_id": cid})
                rarer = count < roles[other][cid] if role == "active" else count <= roles[other][cid]
                if idol not in seen and not rarer:
                    seen.add(idol)
                    chosen.append(cid)
                if len(chosen) == limit:
                    break
            slots[role] = chosen
        preview[color] = slots
    return preview


def _cid(v: CardVector) -> str:
    return v.feature.card.card_id


def _legal(team: Sequence[CardVector], idols: Mapping[str, str]) -> bool:
    return len({idols[_cid(v)] for v in team}) == len(team) and sum(v.ur_support for v in team) <= 1


def best_in_slot(p: CardVector, active: list[CardVector], guest: CardVector, slot: int, pool: Sequence[CardVector],
                 route: RouteBudget, idols: Mapping[str, str], banned: set[str]):
    """Exact scan of one slot (0–3 出战, 4 Guest) over ``pool``: (score, active, guest) of the best legal fill."""
    best = None
    for v in pool:
        if _cid(v) in banned:
            continue
        a, g = list(active), guest
        if slot < 4:
            a[slot] = v
        else:
            g = v
        team = (p, *a, g)
        if len({_cid(x) for x in team}) != 6 or not _legal(team, idols):
            continue
        s = score_team(p, tuple(a), g, route).score
        if best is None or s > best[0]:
            best = (s, a, g)
    return best


def apply_cores(p_list: Sequence[CardVector], cores: Sequence[Mapping], vectors: Mapping[str, CardVector],
                route: RouteBudget, idols: Mapping[str, str], active_pool: Sequence[CardVector],
                guest_pool: Sequence[CardVector], add: Callable, *, locked: Sequence[CardVector] = (),
                guest_bound: frozenset[str] = frozenset(), polish: int = 3, refill: bool | None = None) -> dict:
    """``add(p, active, guest)`` every P × core team; returns timing / counts. ``refill`` (default: at most three P):
    conflicting slots are refilled by an exact slot scan; without it (推荐编队 over every P) a core that conflicts with
    a P is skipped for that P (the other cores cover it) and the best teams are still polished slot by slot."""
    refill = len(p_list) <= 3 if refill is None else refill
    started = perf_counter()
    locked_ids = {_cid(v) for v in locked}
    active_ids, guest_ids = {_cid(v) for v in active_pool}, {_cid(v) for v in guest_pool}
    filled = scored = 0
    teams = []
    proven: dict[int, Any] = {}                            # a slow-rated core -> its best team here
    for p in p_list:
        p_idol = idols[_cid(p)]
        for number, core in enumerate(cores):
            ids = [*core["active"], core["guest"]]
            members = [vectors.get(k) for k in ids]
            active, guest = members[:4], members[4]
            # slots to refill: unusable here, same idol as P (or as an earlier slot), Guest-only rule via the pools
            seen = {p_idol}
            bad = []
            for slot, v in enumerate(members):
                if v is None or idols[_cid(v)] in seen or _cid(v) not in (guest_ids if slot == 4 else active_ids) \
                        or (slot == 4 and guest_bound and _cid(v) not in guest_bound):
                    bad.append(slot)
                else:
                    seen.add(idols[_cid(v)])
            member_ids = {_cid(v) for v in members if v is not None}
            missing = [v for v in locked if _cid(v) not in member_ids]
            if len(bad) + len(missing) > 2 or ((bad or missing) and not refill):
                continue                                   # too far from this core: other cores cover it
            fill = {slot: None for slot in bad}
            active = [a if a is not None else active_pool[0] for a in active]
            guest = guest if guest is not None else guest_pool[0]
            for v in missing:                              # a lock goes into the slot it costs least to give up
                options = [s for s in range(4) if _cid(v) in active_ids] + ([4] if _cid(v) in guest_ids else [])
                best = None
                for s in options:
                    if s < 4 and _cid(active[s]) in locked_ids or s == 4 and _cid(guest) in locked_ids:
                        continue
                    a, g = list(active), guest
                    if s < 4:
                        a[s] = v
                    else:
                        g = v
                    if len({_cid(x) for x in (p, *a, g)}) == 6:
                        sc = score_team(p, tuple(a), g, route).score if _legal((p, *a, g), idols) else None
                        scored += 1
                        if sc is not None and (best is None or sc > best[0]):
                            best = (sc, a, g, s)
                if best is None:
                    break
                _, active, guest, s = best
                fill.pop(s, None)
            else:
                for slot in sorted(fill):
                    got = best_in_slot(p, active, guest, slot, guest_pool if slot == 4 else active_pool, route,
                                       idols, locked_ids)
                    scored += len(guest_pool if slot == 4 else active_pool)
                    if got is None:
                        break
                    _, active, guest = got
                    filled += 1
                else:
                    team = add(p, tuple(active), guest)
                    scored += 1
                    if team is not None:
                        teams.append(team)
                        if "rating" in core and (number not in proven or team.proxy.score > proven[number].proxy.score):
                            proven[number] = team
    # one-slot exact improvement of the best few teams (every legal card in every slot not locked)
    teams.sort(key=lambda t: order_key(t.proxy.score, t.proxy, t.key))
    seen_keys = set()
    for team in teams[:polish]:
        if team.key in seen_keys:
            continue
        seen_keys.add(team.key)
        active, guest = list(team.active), team.guest
        for slot in range(5):
            if (slot < 4 and _cid(active[slot]) in locked_ids) or (slot == 4 and _cid(guest) in locked_ids):
                continue
            got = best_in_slot(team.p, active, guest, slot, guest_pool if slot == 4 else active_pool, route, idols,
                               set())
            scored += len(guest_pool if slot == 4 else active_pool)
            if got is not None:
                _, active, guest = got
        add(team.p, tuple(active), guest)
    return {"proven": list(proven.values()), "p": len(p_list), "cores": len(cores), "filled_slots": filled, "fast_scores": scored,
            "seconds": round(perf_counter() - started, 4)}


def training_hints(team, route: RouteBudget, idols: Mapping[str, str], upgraded: Mapping[str, CardVector],
                   limit: int = 3, *, rate: Callable | None = None, base_rating: float | None = None,
                   screen: int = 6, min_gain: float = .3) -> list[dict]:
    """Owned S cards levelled to their 凸's cap (``upgraded``: key -> vector at that level), each put in its best legal
    slot of the recommended team by the fast score. The fast score saturates near the top, so the ``screen`` best of
    them (fast gain, then the card's own prior) are rated in every legal slot with ``rate`` (the slow model, same scale
    as the recommendation) and kept in the best one when the rating rises by at least ``min_gain``: {card_id,
    target_level, limit_break, slot, replaces, gain, fast_gain}, best gain first. Without ``rate`` the fast gain
    decides."""
    base = team.proxy.score
    out = []
    members = (team.p, *team.active, team.guest)
    for key, v in upgraded.items():
        best, places = None, []
        for slot in range(5):
            a, g = list(team.active), team.guest
            old = a[slot] if slot < 4 else g
            if _cid(old) != key and idols[key] in {idols[_cid(x)] for x in members if x is not old}:
                continue
            if slot < 4:
                if not (v.feature.ready and not _guest_only(v)):
                    continue
                a[slot] = v
            else:
                if not v.feature.ready_as_guest:
                    continue
                g = v
            if not _legal((team.p, *a, g), idols):
                continue
            gain = score_team(team.p, tuple(a), g, route).score - base
            place = {"card_id": key, "target_level": v.feature.ownership.level,
                     "limit_break": v.feature.ownership.limit_break,
                     "slot": "guest" if slot == 4 else f"S{slot + 1}", "replaces": _cid(old),
                     "fast_gain": round(gain, 3), "_team": (team.p, *a, g),
                     "_prior": v.priors("guest" if slot == 4 else "active")[-1]}
            places.append(place)
            if best is None or gain > best["fast_gain"]:
                best = place
        if best is not None:
            best["_places"] = places
            out.append(best)
    out.sort(key=lambda h: (-h["fast_gain"], -h["_prior"], h["card_id"]))
    kept = []
    for hint in out[:screen] if rate is not None else out:
        if rate is not None and base_rating is not None:
            gain, hint = max(((rate(x["_team"]) - base_rating, x) for x in hint["_places"]), key=lambda row: row[0])
        else:
            gain = hint["fast_gain"]
        if gain >= (min_gain if rate is not None else .01):
            kept.append({k: v for k, v in hint.items() if not k.startswith("_")} | {"gain": round(gain, 3)})
    return sorted(kept, key=lambda h: -h["gain"])[:limit]


def _guest_only(v: CardVector) -> bool:
    from ..team_slot_rules import guest_only
    return guest_only(v.feature)
