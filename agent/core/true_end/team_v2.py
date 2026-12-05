"""Offline W.I.N.G. v2: rank complete legal units before running the slow growth model."""
from __future__ import annotations

from collections import Counter
import os
from dataclasses import dataclass
from itertools import combinations
from time import perf_counter
from typing import Mapping

from .battle import Scenario

from ..team_slot_rules import TeamConstraintError, eligible, identity
from .growth import GrowthConfig, estimate_team_growth
from .models import CardData, CardFeatures, Ownership, extract_card_features, validate_team
from .optimizer import SearchConfig, TeamCandidate, _summary, evaluate_team
from .team_v2_cores import cores_from_results
from .team_v2_explain import explain as explain_team
from .team_v2_features import (APPROXIMATIONS, CardVector, RouteBudget, TeamScore,
                               compile_card, compile_route, order_key, score_team)

# Bumped when the v2 search or its fast score changes (team_index.INDEX_VERSION).
MODEL_VERSION = "v2-role-finalists-20261205-masteries"
COLORS = {"VO": "Vo", "DA": "Da", "VI": "Vi"}
P_PER_COLOR = 4
GUEST_SEEDS = 10
EXCHANGE_LIMIT = 12
COMPOSITE_PRIOR = 6


@dataclass(frozen=True)
class RankedTeam:
    p: CardVector
    active: tuple[CardVector, ...]
    guest: CardVector
    proxy: TeamScore

    @property
    def key(self) -> tuple:
        return (self.p.feature.card.card_id, self.p.primary,
                tuple(v.feature.card.card_id for v in self.active), self.guest.feature.card.card_id)


def _sort_key(team: RankedTeam) -> tuple:
    return order_key(team.proxy.score, team.proxy, team.key)


def _ranked(cards: tuple[CardVector, ...], slot: str, dimension: int) -> tuple[CardVector, ...]:
    return tuple(sorted(cards, key=lambda c: (-c.priors(slot)[dimension], c.feature.card.card_id)))


def _greedy(p: CardVector, guest: CardVector, ordered: tuple[CardVector, ...],
            idols: Mapping[str, str], prefix: tuple[CardVector, ...] = ()) -> tuple[CardVector, ...]:
    chosen = list(prefix)
    used = {idols[v.feature.card.card_id] for v in (p, guest, *prefix)}
    for card in ordered:
        if len(chosen) == 4:
            break
        idol = idols[card.feature.card.card_id]
        if idol not in used:
            used.add(idol)
            chosen.append(card)
    return tuple(chosen)


class _Candidates:
    def __init__(self, route: RouteBudget, active: tuple[CardVector, ...], guests: tuple[CardVector, ...],
                 cfg: SearchConfig, idols: Mapping[str, str], locked: tuple[CardVector, ...] = (),
                 guest_bound: frozenset[str] = frozenset()):
        self.route, self.idols = route, idols
        # 锁定: every team holds the locked S cards; a card that can only be Guest is the Guest.
        self.locked = locked
        self.locked_ids = frozenset(v.feature.card.card_id for v in locked)
        self.active = tuple(_ranked(active, "active", dim) for dim in (COMPOSITE_PRIOR, 0, 1, 2, 3, 4))
        self.all_guests = guests
        self.guests = _role_pool(guests, "guest", (COMPOSITE_PRIOR, 1, 3, 4, 2), min(4, cfg.candidate_per_role))
        if guest_bound:
            self.guests = tuple(v for v in self.guests if v.feature.card.card_id in guest_bound)
        elif len(locked) == 5:
            self.guests = tuple(v for v in self.guests if v.feature.card.card_id in self.locked_ids)
        self.exchanges = _role_pool(active, "active", (COMPOSITE_PRIOR, 0, 1, 2, 3, 4, 5), 2)
        units = Counter(v.feature.card.unit for v in active if v.feature.card.unit)
        self.by_unit = tuple(tuple(v for v in self.active[0] if v.feature.card.unit == unit)
                             for unit, count in units.most_common() if count > 1)
        self.results: dict[tuple, RankedTeam] = {}

    def greedy(self, p: CardVector, guest: CardVector, ordered: tuple[CardVector, ...],
               prefix: tuple[CardVector, ...] = ()) -> tuple[CardVector, ...]:
        """_greedy with the locked starters (every locked S card except this Guest) placed first."""
        gid = guest.feature.card.card_id
        lead = tuple(v for v in self.locked if v.feature.card.card_id != gid)
        lead += tuple(v for v in prefix if v.feature.card.card_id not in self.locked_ids)
        return _greedy(p, guest, ordered, self.idols, lead[:4])

    def add(self, p: CardVector, active: tuple[CardVector, ...], guest: CardVector) -> RankedTeam | None:
        if len(active) != 4:
            return None
        if self.locked_ids and not self.locked_ids <= {v.feature.card.card_id for v in (*active, guest)}:
            return None
        active = tuple(sorted(active, key=lambda v: v.feature.card.card_id))
        if len({self.idols[v.feature.card.card_id] for v in (p, *active, guest)}) != 6:
            return None
        key = p.feature.card.card_id, p.primary, tuple(v.feature.card.card_id for v in active), guest.feature.card.card_id
        if key not in self.results:
            self.results[key] = RankedTeam(p, active, guest, score_team(p, active, guest, self.route))
        return self.results[key]

    def probe(self, p: CardVector) -> RankedTeam | None:
        # Evaluate every P on both the generalist and attackers' rosters. When a preferred
        # guest collides with the P or one of only four starters, look for a legal guest further down.
        probes = []
        p_idol = self.idols[p.feature.card.card_id]
        for guest in self.guests:
            if self.idols[guest.feature.card.card_id] == p_idol:
                continue
            for order in self.active[:2]:
                team = self.add(p, self.greedy(p, guest, order), guest)
                if team:
                    probes.append(team)
            if probes:
                break
        return min(probes, key=_sort_key) if probes else None

    def expand(self, p: CardVector) -> None:
        p_idol = self.idols[p.feature.card.card_id]
        seeds = []
        for guest in self.guests[:GUEST_SEEDS]:
            if self.idols[guest.feature.card.card_id] == p_idol:
                continue
            for order in self.active:
                team = self.add(p, self.greedy(p, guest, order), guest)
                if team:
                    seeds.append(team)
        # Explicitly plant same-unit pairs before ranking. A supplier with a weak individual
        # prior can enable a strong unit-mastery route even if neither won any scalar sort.
        for guest in self.guests[:3]:
            gid = self.idols[guest.feature.card.card_id]
            if gid == p_idol:
                continue
            for members in self.by_unit:
                prefix = _greedy(p, guest, members, self.idols)[:2]
                if len(prefix) == 2:
                    team = self.add(p, self.greedy(p, guest, self.active[0], prefix), guest)
                    if team:
                        seeds.append(team)
        unique = {team.key: team for team in seeds}
        for team in sorted(unique.values(), key=_sort_key)[:2]:
            self.exchange(team)

    def exchange(self, team: RankedTeam) -> None:
        p, active, guest = team.p, team.active, team.guest
        for new_guest in self.guests[:GUEST_SEEDS]:
            self.add(p, active, new_guest)
        for slot, card in enumerate(active):
            kept = active[:slot] + active[slot + 1:]
            for old_guest in (guest, card):
                for replacement in self.exchanges[:EXCHANGE_LIMIT]:
                    self.add(p, (*kept, replacement), old_guest)
        # Compare replacement pairs together to cross activation thresholds that a single swap misses.
        for left, right in combinations(range(4), 2):
            kept = tuple(card for i, card in enumerate(active) if i not in (left, right))
            for pair in combinations(self.exchanges[:5], 2):
                self.add(p, (*kept, *pair), guest)


def _role_pool(cards: tuple[CardVector, ...], slot: str, dims: tuple[int, ...],
               per_role: int) -> tuple[CardVector, ...]:
    orders = [_ranked(cards, slot, dim) for dim in dims]
    pool = {}
    for depth in range(per_role):
        for order in orders:
            if depth < len(order):
                card = order[depth]
                pool[card.feature.card.card_id] = card
    # Keep the complete list for feasibility fallback after considering the diverse top cards.
    for card in orders[0]:
        pool[card.feature.card.card_id] = card
    return tuple(pool.values())


def _resolve(cards: Mapping[str, CardData], inventory: Mapping[str, Ownership], *,
             require_te: bool) -> tuple[dict[str, CardFeatures], dict[str, list[str]]]:
    resolved, rejected = {}, {}
    for card_id, own in inventory.items():
        if card_id not in cards:
            rejected[card_id] = ["缺少卡片资料"]
            continue
        try:
            feature = extract_card_features(cards[card_id], own, require_te=require_te)
        except ValueError as error:
            rejected[card_id] = [str(error)]
            continue
        if not feature.ready and not feature.ready_as_guest:
            rejected[card_id] = list(feature.unknowns) or [feature.card.status]
        else:
            resolved[card_id] = feature
    return resolved, rejected


def exact_workers() -> int:
    """Processes for the exhaustive search: MAA_TEAM_EXACT_WORKERS, else CPU count − 1 (at most 8)."""
    value = os.environ.get("MAA_TEAM_EXACT_WORKERS", "")
    if value.isdigit() and int(value) >= 1:
        return min(int(value), 32)
    return max(1, min(8, (os.cpu_count() or 2) - 1))


def _check_locks(locked: tuple[str, ...], resolved: Mapping[str, CardFeatures]
                 ) -> tuple[tuple[str, ...], frozenset[str]]:
    """(locked S keys, keys that can only be the Guest); raises TeamConstraintError for an unusable lock."""
    missing = [k for k in locked if k not in resolved]
    if missing:
        raise TeamConstraintError("lock_not_usable", missing)
    ps = [k for k in locked if resolved[k].card.kind == "P"]
    ss = tuple(k for k in locked if resolved[k].card.kind == "S")
    if len(ps) > 1:
        raise TeamConstraintError("lock_two_p", ps)
    if ps and not eligible(resolved[ps[0]], "p"):
        raise TeamConstraintError("lock_slot_illegal", ps)
    if len(ss) > 5:
        raise TeamConstraintError("lock_too_many", ss)
    idols: dict[str, str] = {}
    for key in locked:
        idol = identity(resolved[key])
        if idol in idols:
            raise TeamConstraintError("lock_same_idol", [idols[idol], key])
        idols[idol] = key
    as_active = {k for k in ss if resolved[k].ready and eligible(resolved[k], "active")}
    as_guest = {k for k in ss if resolved[k].ready_as_guest and eligible(resolved[k], "guest")}
    illegal = [k for k in ss if k not in as_active and k not in as_guest]
    if illegal:
        raise TeamConstraintError("lock_slot_illegal", illegal)
    bound = frozenset(k for k in ss if k not in as_active)
    if len(bound) > 1 or (len(ss) == 5 and not as_guest & set(ss)):
        raise TeamConstraintError("lock_guest_conflict", sorted(bound) or list(ss))
    return ss, bound


def _shortlist(ranked: list[list[RankedTeam]], limit: int) -> list[RankedTeam]:
    """Reserve each color a chance to be evaluated with the same slow model."""
    out, seen = [], set()
    preferred = [queue[0] for queue in ranked if queue]
    for proposal in (*sorted(preferred, key=_sort_key), *sorted(
            (proposal for queue in ranked for proposal in queue), key=_sort_key)):
        if proposal.key not in seen:
            out.append(proposal)
            seen.add(proposal.key)
        if len(out) == limit:
            break
    return out


def _finalists(ranked: list[list[RankedTeam]], limit: int) -> list[RankedTeam]:
    """Keep the established shortlist and test a few different strengths in the full model."""
    selected = _shortlist(ranked, min(limit, 12))
    seen = {team.key for team in selected}
    for value in (lambda s: (s.useful_opening, s.hand_early),
                  lambda s: (s.sp_early, s.sp_final),
                  lambda s: (s.hand_final * (1 + min(.65, s.passive)), s.hand_early)):
        for queue in ranked:
            if len(selected) >= limit:
                return selected
            candidate = min((team for team in queue[:48] if team.key not in seen),
                            key=lambda t: (*(-v for v in value(t.proxy)), _sort_key(t)), default=None)
            if candidate is not None:
                selected.append(candidate)
                seen.add(candidate.key)
    return selected


def search(cards: Mapping[str, CardData], inventory: Mapping[str, Ownership], p_cards: tuple[str, ...], *,
           growth: GrowthConfig, config: SearchConfig, scenarios: tuple[Scenario, ...] = (), exact_limit: int = 18,
           goal: str = "true_end", explain: bool = False, lock: tuple[str, ...] = (), exhaustive: bool | None = None,
           on_p=None, cores: Mapping[str, list] | None = None, upgrades: Mapping | None = None) -> dict:
    """Return a reproducible experimental proposal. This function never writes a profile or sends input.

    ``explain``: also return ``explanation`` (team_v2_explain: counterfactual reasons, risk, alternatives, data gaps,
    learn plan) for the recommended team, timed separately as ``search.explain_seconds``.

    ``lock`` (card keys, 2026-12-05 锁定): a locked P is the only P; locked S cards are in every team (starters, or the
    Guest when that is their only legal slot). Excluded cards are simply left out of ``inventory`` by the caller. An
    illegal lock raises ``TeamConstraintError``.

    ``exhaustive`` (opt-in, or ``MAA_TEAM_EXHAUSTIVE=1`` when omitted): after the quick candidate search seeds the best teams, an
    exact branch-and-bound (``team_v2_exact``) visits every legal team of every eligible P and colour and prunes only
    by an admissible upper bound, so the finalists are the proven top ``exact_limit`` teams under the fast score
    (``search.optimal``). ``on_p(primary, p_key, stats)`` reports after each P (benchmarks).

    ``cores`` ({"Vo"/"Da"/"Vi": [{active, guest}, ...]}, card keys): precomputed S cores replace the
    quick candidate search for that colour: every P is scored with every core, conflicting slots refilled by an exact
    slot scan (``team_v2_cores.apply_cores``); the exhaustive search is then off unless requested. The result always
    carries ``cores`` from the teams it scored. ``upgrades`` ({key: (CardData at the 凸 cap, Ownership)}) adds
    ``training_hints`` for the recommended team (「练级后可入队」)."""
    if (not 1 <= exact_limit <= 48 or goal not in ("true_end", "fans", "win")
            or any(strategy not in COLORS for strategy in config.strategies)):
        raise ValueError("v2 currently supports W.I.N.G. mono Vo/Da/Vi, known goals and 1..48 exact evaluations")
    explicit = os.environ.get("MAA_TEAM_EXHAUSTIVE", "")
    start = perf_counter()
    resolved, rejected = _resolve(cards, inventory, require_te=goal == "true_end")
    ps = tuple(resolved[k] for k in dict.fromkeys(p_cards) if k in resolved and eligible(resolved[k], "p"))
    active = tuple(f for f in resolved.values() if f.ready and eligible(f, "active"))
    guests = tuple(f for f in resolved.values() if f.ready_as_guest and eligible(f, "guest"))
    blocked = {"status": "BLOCKED_DATA", "reason": "可用卡不足以组成合法编队", "rejected_cards": rejected,
               "recommendation": None, "alternatives": [], "true_end_probability": None,
               "input_budget": 0, "resource_budget": 0}
    locked = tuple(dict.fromkeys(lock))
    locked_s, guest_bound = _check_locks(locked, resolved)
    locked_p = [k for k in locked if k not in locked_s]
    if locked_p:
        ps = tuple(f for f in ps if f.card.card_id == locked_p[0])
        if not ps:
            raise TeamConstraintError("lock_slot_illegal", locked_p)
    if not ps or len({identity(f) for f in active}) < 4 or not guests:
        return blocked
    if exhaustive is None:
        exhaustive = explicit == "1"
    idols = {card_id: identity(f) for card_id, f in resolved.items()}
    resolved_at = perf_counter()
    ranked = []
    finders: dict[str, _Candidates] = {}
    p_vectors: dict[str, list[CardVector]] = {}
    compiled_p, expanded_p = set(), set()
    core_stats: dict[str, dict] = {}
    for strategy in config.strategies:
        primary = COLORS[strategy]
        vectors = {c.card.card_id: compile_card(c, primary, growth) for c in ps}
        for c in (*active, *guests):
            if c.card.card_id not in vectors:
                vectors[c.card.card_id] = compile_card(c, primary, growth)
        finder = _Candidates(compile_route(growth, primary, goal=goal),
                             tuple(vectors[f.card.card_id] for f in active),
                             tuple(vectors[f.card.card_id] for f in guests), config, idols,
                             locked=tuple(vectors[k] for k in locked_s), guest_bound=guest_bound)
        color_cores = (cores or {}).get(primary)
        if color_cores:
            from .team_v2_cores import apply_cores
            core_stats[primary] = apply_cores([vectors[p.card.card_id] for p in ps], color_cores, vectors, finder.route,
                                              idols, finder.active[0], finder.all_guests, finder.add,
                                              locked=finder.locked, guest_bound=guest_bound)
            best_p: dict[str, RankedTeam] = {}
            for team in finder.results.values():
                pid = team.p.feature.card.card_id
                if pid not in best_p or team.proxy.score > best_p[pid].proxy.score:
                    best_p[pid] = team
            probes = list(best_p.values())
            compiled_p.update(best_p)
            # A P absent from every usable core still deserves a probe. A fixed P also gets a
            # search around its own needs, even when a global core fits.
            extra = [probe for p in ps if (len(ps) == 1 or p.card.card_id not in best_p)
                     and (probe := finder.probe(vectors[p.card.card_id])) is not None]
            probes.extend(extra)
            compiled_p.update(probe.p.feature.card.card_id for probe in extra)
            for team in sorted(extra, key=_sort_key)[:P_PER_COLOR]:
                expanded_p.add(team.p.feature.card.card_id)
                finder.expand(team.p)
        else:
            probes = [team for p in ps if (team := finder.probe(vectors[p.card.card_id])) is not None]
            compiled_p.update(t.p.feature.card.card_id for t in probes)
            # The cheap search scans every eligible P. Expand a bounded shortlist per color.
            for team in sorted(probes, key=_sort_key)[:P_PER_COLOR]:
                expanded_p.add(team.p.feature.card.card_id)
                finder.expand(team.p)
        ranked.append(sorted(finder.results.values(), key=_sort_key))
        finders[primary] = finder
        order = {t.p.feature.card.card_id: -t.proxy.score for t in probes}
        p_vectors[primary] = sorted((vectors[p.card.card_id] for p in ps),
                                    key=lambda v: (order.get(v.feature.card.card_id, 0.0), v.feature.card.card_id))
    exact_stats = None
    quick_finalists = _finalists(ranked, exact_limit)
    if exhaustive:
        from .team_v2_exact import ExactStats, TopK, parallel_exact
        top, exact_stats = TopK(exact_limit), ExactStats()
        for queue in ranked:
            for team in queue:
                top.offer(team.proxy, team.key, team)
        for primary, finder in finders.items():
            active_v = finder.active[0]
            guest_v = tuple(sorted(finder.all_guests, key=lambda v: v.feature.card.card_id))
            parallel_exact(p_vectors[primary], finder.route, active_v, guest_v, idols, top, exact_stats,
                           locked=finder.locked, guest_bound=guest_bound, workers=exact_workers(),
                           make=lambda p_, a_, g_, s_: RankedTeam(p_, a_, g_, s_))
            if on_p is not None:
                on_p(primary, "*", exact_stats)
        # the proven top K of the fast score, plus the quick / cores shortlist: the slow rating then picks from both, so
        # the exact result is never rated below the quick one (the fast score and the rating can disagree)
        finalists = [row[2] for row in top.ranked()]
        keys = {t.key for t in finalists}
        finalists += [t for t in quick_finalists if t.key not in keys]
    before_exact = perf_counter()
    if not exhaustive:
        finalists = quick_finalists
    evaluated = []
    for team in finalists:
        p, starters, guest = team.p.feature, tuple(v.feature for v in team.active), team.guest.feature
        validate_team(p, starters, guest)
        strategy = team.p.primary.upper()
        projection = estimate_team_growth(p, starters, guest, strategy, growth, evaluate_sensitivity=False)
        result = evaluate_team(TeamCandidate(p, starters, guest, strategy, projection),
                               scenarios, config, trials=config.screening_trials)
        # Use a common exact rating for the True End benchmark. Other goals use their route proxy
        # after checking that the full modeled route is feasible, and stay explicitly experimental.
        rank_score = result["rating"] if goal == "true_end" else team.proxy.score
        evaluated.append((rank_score, result, team))
    end = perf_counter()
    if not evaluated:
        return blocked
    # final pick: route feasible first, then the strict order with the slow rating as the primary value
    evaluated.sort(key=lambda row: (not row[1]["candidate"].projection.route_feasible,
                                    *order_key(row[0], row[2].proxy, row[2].key)))
    explanation, explained = None, perf_counter()
    top = evaluated[0][2]
    finder = finders[top.p.primary]

    def exact(team: tuple[CardVector, ...]) -> float:
        features = tuple(v.feature for v in team)
        strategy = team[0].primary.upper()
        if goal != "true_end":
            return score_team(team[0], team[1:5], team[5], finder.route).score
        projection = estimate_team_growth(features[0], features[1:5], features[5], strategy, growth,
                                          evaluate_sensitivity=False)
        return evaluate_team(TeamCandidate(features[0], features[1:5], features[5], strategy, projection),
                             scenarios, config, trials=config.screening_trials)["rating"]

    main_rating = evaluated[0][1]["rating"] if goal == "true_end" else top.proxy.score
    if explain:

        explanation = explain_team(top.p, top.active, top.guest, finder.route, idols, finder.active[0], finder.guests,
                                   results=finder.results.values(), exact=exact, keep=frozenset(locked),
                                   main_rating=evaluated[0][1]["rating"] if goal == "true_end" else top.proxy.score)
        explanation["main_rating"] = round(evaluated[0][1]["rating"] if goal == "true_end" else top.proxy.score, 4)
    explained_end = perf_counter()
    hints, hint_seconds = [], None
    if upgrades:
        from .team_v2_cores import training_hints
        hinted = perf_counter()
        top = evaluated[0][2]
        levelled = {}
        for key, (card, own) in upgrades.items():
            if key not in inventory or key in p_cards:
                continue
            try:
                feature = extract_card_features(card, own, require_te=False)
            except ValueError:
                continue
            if feature.ready or feature.ready_as_guest:
                levelled[key] = compile_card(feature, top.p.primary, growth)
        hint_idols = {**idols, **{k: identity(v.feature) for k, v in levelled.items()}}
        hints = training_hints(top, finders[top.p.primary].route, hint_idols, levelled, rate=exact,
                               base_rating=main_rating)
        hint_seconds = round(perf_counter() - hinted, 4)
    summaries, sets = [], set()
    for rank_score, result, team in evaluated:
        member_set = team.key[:2] + (frozenset((*team.key[2], team.key[3])),)
        if member_set in sets:
            continue
        sets.add(member_set)
        summary = _summary(result, include_battle=bool(scenarios))
        summary.update(goal=goal, goal_score=round(rank_score, 4), evaluation="EXPERIMENTAL_V2",
                       proxy={"early_sp": round(team.proxy.sp_early, 2),
                              "opening_useful": round(team.proxy.useful_opening, 4),
                              "passive": round(team.proxy.passive, 4),
                              "unit_mastery": round(team.proxy.active_unit_mastery, 2),
                              "learned_skill_ids": list(team.proxy.learned),
                              "unknown": team.proxy.unknown})
        summaries.append(summary)
    return {**blocked, "status": "NEEDS_REVIEW", "reason": "bounded_v2_estimate",
            "recommendation": summaries[0], "alternatives": summaries[1:4],
            "search": {"p_eligible": len(ps), "p_probed": len(compiled_p), "p_expanded": len(expanded_p),
                       "active_pool": len(active), "guest_pool": len(guests),
                       "proxy_evaluations": sum(map(len, ranked)), "exact_evaluations": len(finalists),
                       "feature_seconds": round(resolved_at - start, 4),
                       "shortlist_seconds": round(before_exact - resolved_at, 4),
                       "exact_seconds": round(end - before_exact, 4),
                       "explain_seconds": round(explained_end - explained, 4) if explain else None,
                       "seconds": round(end - start, 4),
                       "finalist_keys": [team.key for team in finalists],
                       "optimal": bool(exhaustive),
                       "cores_used": core_stats or None, "hint_seconds": hint_seconds,
                       **({"exact": {"scored": exact_stats.scored, "pruned_nodes": exact_stats.pruned_nodes,
                                     "pruned_p": exact_stats.pruned_p, "pruned_guests": exact_stats.pruned_guests,
                                     "seconds": round(exact_stats.seconds, 4)}} if exact_stats else {})},
            "explanation": explanation, "training_hints": hints,
            "cores": {primary: cores_from_results(f.results.values()) for primary, f in finders.items()},
            "limitations": [*APPROXIMATIONS, "全库核查证明快评分的前 K 名；完整模型只复评这些队和常规候选，未验证整局胜率"
                            if exhaustive else "限制候选和精排次数，未验证整局胜率"]}
