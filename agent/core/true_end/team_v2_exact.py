"""Exact branch-and-bound over legal W.I.N.G. teams for the v2 fast score (``team_v2_features.score_team``).

Goal: no skipped combination. For each P card and colour the search enumerates every legal team
(four distinct-idol starters, a distinct-idol Guest, slot rules) and drops a branch only when an **admissible upper
bound** of the numeric rank over every completion of that branch is strictly below the K-th complete team scored. The
result is the proven top-K under ``score_team`` (``optimal: true``), with the counts of scored and pruned branches.

The upper bound relaxes ``score_team`` term by term (each relaxation can only raise the value):

* training efficiency ≤ 1 (stamina never binds), unit "together" factors at their maximum ``1 + 4 × placement``;
* the SP budget is ignored: every panel of the six cards counts as bought (stat, cap, passive, Live skills), so the
  effective stat ≤ min(stat + all stat panels, cap + all cap panels), the P hand holds the four strongest Live skills
  available, passives sum their full strength (stack conditions assumed met);
* for the open slots each additive measure takes the sum of the k largest values among the remaining candidates and
  each starter's own-skill value the largest one (idol distinctness ignored), and the unknown-data tie-break the k
  smallest counts;
* the deck formula (expected best-of-three and mean) is non-decreasing in every card value, and its "useful opening"
  term uses a lower bound on cards without an attack.

There is no beam, top-k cut or time budget. Candidates are ordered by a cheap prior only to find good teams early.
"""
from __future__ import annotations

from dataclasses import dataclass
import heapq
from math import comb
from time import perf_counter
from typing import Callable, Mapping, Sequence

from ..support_effects import event_probability_scale
from .team_v2_features import RANK_DIGITS, CardVector, RouteBudget, TeamScore, damped, order_key, score_team

_K_TOP = 5          # at most five open S slots


@dataclass(frozen=True, slots=True)
class _Bound:
    """Per-card relaxed contributions for one colour (early, final where it matters)."""
    me: tuple[float, float]
    stat: tuple[float, float]
    maint: tuple[float, float]     # stamina maintenance (own + unit × max together)
    rate: tuple[float, float]      # stamina cost reduction
    cap: tuple[float, float]
    corr: float
    combat: float
    own: float                 # own Live power when a starter (0 as Guest)
    own_combat: float          # own power × combat stat
    moves: tuple[float, ...]   # panel Live powers, descending, at most four
    pstat: float
    pcap: float
    passive: float
    unknown_active: int
    unknown_guest: int
    sp: tuple[float, float] = (0.0, 0.0)        # SP growth: own + unit × max together + events (tie-break bound)
    bond: tuple[float, float] = (0.0, 0.0)      # starting bond bonus (SP tension term)
    eb: float = 0.0
    ev_me: tuple[float, float] = (0.0, 0.0)
    ev_st: tuple[float, float] = (0.0, 0.0)
    ev_sp: tuple[float, float] = (0.0, 0.0)


def _support_bound(v: CardVector, tmax: float, pp: float) -> tuple:
    out = []
    for g in (v.early, v.final):
        unit = lambda x: max(0.0, x) * tmax  # noqa: E731
        out.append((g.own.mental + unit(g.unit.mental) + g.event_mental,
                    g.own.stat + unit(g.unit.stat) + g.event_stat,
                    max(0.0, g.own.cap + unit(g.unit.cap)),
                    max(0.0, g.own.stamina + unit(g.unit.stamina)), max(0.0, g.reduction),
                    g.own.sp + unit(g.unit.sp) + g.event_sp, max(0.0, g.bond_bonus)))
    return out


def card_bound(v: CardVector, route: RouteBudget, p: CardVector | None = None) -> _Bound:
    """``p``: the team's P card; a card outside P's unit then gets "together" ≤ 4 × placement, without a unit 0."""
    cfg = route.growth
    if v.unit is None:
        tmax = 0.0
    else:
        tmax = (1.0 if p is None or v.unit == p.unit else 0.0) + 4 * cfg.placement_probability
    (me_e, st_e, cap_e, mt_e, rt_e, sp_e, bd_e), (me_f, st_f, cap_f, mt_f, rt_f, sp_f, bd_f) = \
        _support_bound(v, tmax, cfg.placement_probability)
    # every panel on any purchase path (each once): the planner buys path steps too, not only targets
    nodes = {}
    for x in v.purchases:
        for n in x.path:
            nodes[n.index] = n
    powers: dict[str, float] = {}
    for n in nodes.values():
        if n.move:
            powers[n.move.identity] = max(powers.get(n.move.identity, 0.0), n.move.power)
    moves = sorted(powers.values(), reverse=True)[:4]
    pstat = sum(n.stat for n in nodes.values())
    pcap = sum(n.cap for n in nodes.values())
    passive = sum(n.passive.strength for n in nodes.values() if n.passive)
    own = v.own_move.power if v.own_move else 0.0
    guest_gap = len(v.feature.unknowns) - len(v.feature.guest_unknowns)
    return _Bound((me_e, me_f), (st_e, st_f), (mt_e, mt_f), (rt_e, rt_f), (cap_e, cap_f),
                  v.combat_stat * v.primary_placement * .0004, v.combat_stat, own, own * v.combat_stat,
                  tuple(moves), pstat, pcap, passive,
                  v.unknown, v.unknown - guest_gap, (sp_e, sp_f), (bd_e, bd_f),
                  max(0.0, v.event_boost),
                  (max(0.0, v.early.event_mental), max(0.0, v.final.event_mental)),
                  (max(0.0, v.early.event_stat), max(0.0, v.final.event_stat)),
                  (max(0.0, v.early.event_sp), max(0.0, v.final.event_sp)))


class _Suffix:
    """Top-k sums (k ≤ 5) of each measure over candidates[i:], plus maxima and positive-attack counts."""

    FIELDS = ("me0", "me1", "st0", "st1", "cap0", "cap1", "mt0", "mt1", "rt0", "rt1", "sp0", "sp1", "bd0", "bd1",
              "eb", "ev_me0", "ev_me1", "ev_st0", "ev_st1", "ev_sp0", "ev_sp1",
              "corr", "combat", "pstat", "pcap", "passive")

    def __init__(self, bounds: Sequence[_Bound]):
        n = len(bounds)
        values = {f: [self._get(b, f) for b in bounds] for f in self.FIELDS}
        self.top: dict[str, list[tuple[float, ...]]] = {}
        for f, column in values.items():
            rows: list[tuple[float, ...]] = [()] * (n + 1)
            for i in range(n - 1, -1, -1):
                rows[i] = tuple(heapq.nlargest(_K_TOP, (*rows[i + 1], column[i])))
            self.top[f] = rows
        self.unknown_low: list[tuple[int, ...]] = [()] * (n + 1)
        self.own_max = [0.0] * (n + 1)
        self.oc_max = [0.0] * (n + 1)
        self.attackers = [0] * (n + 1)
        self.moves: list[tuple[float, ...]] = [()] * (n + 1)
        for i in range(n - 1, -1, -1):
            b = bounds[i]
            self.unknown_low[i] = tuple(heapq.nsmallest(_K_TOP, (*self.unknown_low[i + 1],
                                                                 min(b.unknown_active, b.unknown_guest))))
            self.own_max[i] = max(self.own_max[i + 1], b.own)
            self.oc_max[i] = max(self.oc_max[i + 1], b.own_combat)
            self.attackers[i] = self.attackers[i + 1] + (b.own > 0)
            self.moves[i] = tuple(heapq.nlargest(4, (*self.moves[i + 1], *b.moves)))

    @staticmethod
    def _get(b: _Bound, f: str) -> float:
        if f[-1] in "01":
            return getattr(b, {"me": "me", "st": "stat", "cap": "cap", "mt": "maint", "rt": "rate", "sp": "sp",
                               "bd": "bond", "ev_me": "ev_me", "ev_st": "ev_st", "ev_sp": "ev_sp"}[f[:-1]])[int(f[-1])]
        return getattr(b, f)

    def sum(self, f: str, i: int, k: int) -> float:
        return sum(self.top[f][i][:k]) if k > 0 else 0.0


def _deck_bound(p_moves: Sequence[float], actives: Sequence[float], misses: int) -> tuple[float, float]:
    raw = sorted((*p_moves, *actives))
    n = len(raw)
    hands = comb(n, 3)
    best = sum(x * comb(i, 2) for i, x in enumerate(raw)) / hands
    return 1 - comb(misses, 3) / hands, 3 * (.65 * best + .35 * sum(raw) / n)


class TeamBound:
    """Upper bound of ``score_team`` for one P and colour over partial teams."""

    def __init__(self, p: CardVector, route: RouteBudget, bounds: Mapping[str, _Bound]):
        self.p, self.route, self.cfg = p, route, route.growth
        self.bounds = bounds
        pb = card_bound(p, route)
        self.p_moves = tuple(m.power for m in p.draws) + pb.moves
        self.p_stat, self.p_cap, self.p_passive, self.p_unknown = pb.pstat, pb.pcap, pb.passive, p.unknown
        self.start_cap = float(self.cfg.starting_caps[route.primary])
        cfg = self.cfg
        self.perfect = 1 + cfg.perfect_probability
        self.early_weight = 1.45 if route.goal == "fans" else .8 if route.goal == "win" else 1
        self.late_weight = .75 if route.goal == "fans" else 1.2 if route.goal == "win" else 1

    def __call__(self, actives: Sequence[_Bound], guest: _Bound | None, suffix: _Suffix, i: int,
                 open_active: int, open_guest: int) -> float:
        """Upper bound with ``actives`` / ``guest`` fixed and ``open_active`` starters (+ ``open_guest`` Guest) still to
        choose from candidates[i:] of ``suffix``."""
        cfg, route, p = self.cfg, self.route, self.p
        k = open_active + open_guest
        fixed = (*actives, *((guest,) if guest else ()))
        moves = heapq.nlargest(4, (*self.p_moves, *(m for b in fixed for m in b.moves), *suffix.moves[i]))
        moves += [0.0] * (4 - len(moves))
        pstat = self.p_stat + sum(b.pstat for b in fixed) + suffix.sum("pstat", i, k)
        pcap = self.p_cap + sum(b.pcap for b in fixed) + suffix.sum("pcap", i, k)
        passive = min(.65, self.p_passive + sum(b.passive for b in fixed) + suffix.sum("passive", i, k))
        corr = sum(b.corr for b in fixed) + suffix.sum("corr", i, k)
        total = sum(b.combat for b in actives) + suffix.sum("combat", i, open_active)
        own_open = suffix.own_max[i]
        oc_open = suffix.oc_max[i]
        misses = sum(m <= 0 for m in moves) + sum(b.own <= 0 for b in actives) \
            + max(0, open_active - suffix.attackers[i])
        unknown = self.p_unknown + sum(b.unknown_active for b in actives) + (guest.unknown_guest if guest else 0) \
            + sum(suffix.unknown_low[i][:k])
        max_eb = sum(b.eb for b in fixed) + suffix.sum("eb", i, k)
        ev_extra = event_probability_scale(cfg.event_completion_probability, max_eb) - 1.0
        out = []
        for phase_index, (phase, week) in enumerate(((route.early, 22), (route.final, 33))):
            bonus = p.early if phase_index == 0 else p.final
            me = sum(b.me[phase_index] for b in fixed) + suffix.sum(f"me{phase_index}", i, k)
            stat = sum(b.stat[phase_index] for b in fixed) + suffix.sum(f"st{phase_index}", i, k)
            cap = sum(b.cap[phase_index] for b in fixed) + suffix.sum(f"cap{phase_index}", i, k)
            # training efficiency: increasing in the cost reduction and the maintenance, both at their maxima
            rate = sum(b.rate[phase_index] for b in fixed) + suffix.sum(f"rt{phase_index}", i, k)
            maint = sum(b.maint[phase_index] for b in fixed) + suffix.sum(f"mt{phase_index}", i, k)
            spend = max(0, phase.spend * (1 - min(.55, rate)) - maint)
            pool = max(0, cfg.starting_stamina - cfg.rest_threshold) + phase.rest * cfg.rest_recovery
            buffer = sum(phase.visits) * cfg.rest_recovery
            training = min(1, (pool + buffer) / max(spend + buffer, 1))
            sp_sum = sum(b.sp[phase_index] for b in fixed) + suffix.sum(f"sp{phase_index}", i, k)
            if ev_extra > 0:
                me += (max(0.0, bonus.event_mental) + sum(b.ev_me[phase_index] for b in fixed)
                       + suffix.sum(f"ev_me{phase_index}", i, k)) * ev_extra
                stat += (max(0.0, bonus.event_stat) + sum(b.ev_st[phase_index] for b in fixed)
                         + suffix.sum(f"ev_st{phase_index}", i, k)) * ev_extra
                sp_sum += (max(0.0, bonus.event_sp) + sum(b.ev_sp[phase_index] for b in fixed)
                           + suffix.sum(f"ev_sp{phase_index}", i, k)) * ev_extra
            bond = sum(b.bond[phase_index] for b in fixed) + suffix.sum(f"bd{phase_index}", i, k)
            projected_sp = cfg.starting_sp + max(0.0, (phase.sp * (cfg.tension + bond / 2200) * self.perfect
                                                       + bonus.event_sp + sp_sum) * training)
            stat_correction = 1 + corr * (1 + .046 * phase.final_week)
            projected_stat = p.starting_stat + max(0.0, (phase.stat * cfg.tension * stat_correction * self.perfect
                                                    + bonus.event_stat + stat) * training)
            projected_me = p.starting_mental + max(0.0, (phase.mental * cfg.tension * self.perfect
                                                    + bonus.event_mental + me) * training)
            effective = min(projected_stat + pstat, self.start_cap + cap * training + pcap)
            d = .2 * (1 + .1 * week)
            p_raw = [m * (2 * effective + total * d) for m in moves]
            a_raw = [b.own * (.5 * effective + (total + 3 * b.combat) * d) for b in actives]
            a_raw += [own_open * (.5 * effective + total * d) + 3 * oc_open * d] * open_active
            useful, hand = _deck_bound(p_raw, a_raw, misses)
            out.append((useful, hand, projected_me, effective, projected_sp))
        (useful_e, hand_e, me_e, _, sp_e), (useful_f, hand_f, me_f, eff_f, sp_f) = out
        early = .28 * damped(hand_e / 13400, 1) + .09 * useful_e + .08 * damped(me_e / 290, 1)
        late = .30 * damped(hand_f * (1 + passive) / 24000, 1.4) + .08 * useful_f + .17 * damped(me_f / 330, 1)
        score = (self.early_weight * early + self.late_weight * late) * 100
        # upper bounds of the tie-break measures (team_v2_features.tie_measures), same relaxations
        return (score, me_f + eff_f, sp_e + sp_f, hand_e + hand_f * (1 + passive), -unknown)


@dataclass
class ExactStats:
    scored: int = 0
    pruned_nodes: int = 0
    pruned_p: int = 0
    pruned_guests: int = 0
    seconds: float = 0.0


class TopK:
    """The K best complete teams in the strict order (``team_v2_features.order_key``). ``floor``: the rank measures
    (score, margin, SP, hand, -unmodelled) of the K-th best, or ``minimum`` (a parent's floor) until K are held; None = no floor."""

    def __init__(self, k: int, minimum: tuple | None = None):
        self.k, self.rows, self.keys, self.minimum = k, [], set(), minimum

    @property
    def floor(self) -> tuple | None:
        own = rank_from_order(self.rows[-1][0]) if len(self.rows) >= self.k else None
        if own is None:
            return self.minimum
        if self.minimum is None:
            return own
        return max(own, self.minimum)

    def offer(self, score: TeamScore, key: tuple, team) -> None:
        if key in self.keys:
            return
        okey = order_key(score.score, score, key)
        if len(self.rows) >= self.k and okey >= self.rows[-1][0]:
            return
        # A worker receives the parent's numeric floor. With equal measures, its candidate can still win by ID.
        if self.minimum is not None and rank_from_order(okey) < self.minimum:
            return
        self.keys.add(key)
        import bisect
        bisect.insort(self.rows, (okey, key, team), key=lambda row: row[0])
        if len(self.rows) > self.k:
            _, gone, _ = self.rows.pop()
            self.keys.discard(gone)

    def prunable(self, upper: tuple) -> bool:
        """True when no completion can enter: the bound tuple is lexicographically below the floor (ties on every
        measure are kept, since the card ids could still win)."""
        floor = self.floor
        if floor is None:
            return False
        for bound, threshold in zip(upper, floor):
            # Compare in the same bins as order_key, with slack in the safe direction for the bound arithmetic.
            # A symmetric tolerance can mistake a strictly better first bin for a tie and prune on a later measure.
            rounded = round(bound + max(1e-9, abs(bound) * 1e-12), RANK_DIGITS)
            if rounded != threshold:
                return rounded < threshold
        return False

    @property
    def heap(self) -> list:
        return [(row[0], row[1], row[2]) for row in self.rows]

    def ranked(self) -> list:
        return list(self.rows)


def rank_from_order(okey: tuple) -> tuple:
    return tuple(-x for x in okey[:5])


def exact_search(p: CardVector, route: RouteBudget, active: Sequence[CardVector], guests: Sequence[CardVector],
                 idols: Mapping[str, str], top: TopK, stats: ExactStats, *,
                 locked: Sequence[CardVector] = (), guest_bound: frozenset[str] = frozenset(),
                 make: Callable[[CardVector, tuple, CardVector, TeamScore], object] | None = None,
                 part: tuple[int, int] = (0, 1)) -> None:
    """Every legal team of ``p`` in this colour whose bound can beat ``top.floor`` is scored into ``top``.
    ``part`` = (index, count): only every count-th Guest from index (a worker's share)."""
    started = perf_counter()
    cid = lambda v: v.feature.card.card_id  # noqa: E731
    p_idol = idols[cid(p)]
    order = sorted((v for v in active if idols[cid(v)] != p_idol),
                   key=lambda v: (-v.priors("active")[-1], cid(v)))
    guest_order = sorted((v for v in guests if idols[cid(v)] != p_idol),
                         key=lambda v: (-v.priors("guest")[-1], cid(v)))
    bounds = {cid(v): card_bound(v, route, p) for v in (*order, *guest_order)}
    guest_bounds = {cid(v): _Bound(**{**_as_dict(bounds[cid(v)]), "own": 0.0, "own_combat": 0.0})
                    for v in guest_order}
    bound = TeamBound(p, route, bounds)
    locked_ids = {cid(v) for v in locked}
    # P-level bound: every S slot open over the union of both pools.
    union = _Suffix([*(bounds[cid(v)] for v in order), *(guest_bounds[cid(v)] for v in guest_order)])
    if top.prunable(bound((), None, union, 0, 4, 1)):
        stats.pruned_p += 1
        stats.seconds += perf_counter() - started
        return
    for g in guest_order[part[0]::part[1]]:
        gid = cid(g)
        if guest_bound and gid not in guest_bound:
            continue
        if len(locked_ids) == 5 and gid not in locked_ids:
            continue
        g_idol = idols[gid]
        fixed = tuple(v for v in locked if cid(v) != gid)
        if g.ur_support + sum(v.ur_support for v in fixed) > 1:
            continue
        if len(fixed) > 4 or any(idols[cid(v)] == g_idol for v in fixed):
            continue
        fixed_ids = {cid(v) for v in fixed}
        if not fixed_ids <= {cid(v) for v in order}:
            continue                                     # a locked card that cannot start
        used = {p_idol, g_idol, *(idols[cid(v)] for v in fixed)}
        cands = [v for v in order if cid(v) != gid and cid(v) not in fixed_ids and idols[cid(v)] not in used]
        suffix = _Suffix([bounds[cid(v)] for v in cands])
        gb = guest_bounds[gid]
        fixed_b = tuple(bounds[cid(v)] for v in fixed)
        open_slots = 4 - len(fixed)
        if len(cands) < open_slots or top.prunable(bound(fixed_b, gb, suffix, 0, open_slots, 0)):
            stats.pruned_guests += 1
            continue
        _dfs(p, g, fixed, fixed_b, gb, cands, suffix, 0, open_slots, set(used), route, bound, idols, top, stats, make)
    stats.seconds += perf_counter() - started


def _as_dict(b: _Bound) -> dict:
    return {f: getattr(b, f) for f in b.__slots__}


def _dfs(p, g, chosen, chosen_b, gb, cands, suffix, start, open_slots, used, route, bound, idols, top, stats, make):
    if open_slots == 0:
        active = tuple(sorted(chosen, key=lambda v: v.feature.card.card_id))
        score = score_team(p, active, g, route)
        stats.scored += 1
        key = (p.feature.card.card_id, p.primary, tuple(v.feature.card.card_id for v in active), g.feature.card.card_id)
        top.offer(score, key, make(p, active, g, score) if make else (p, active, g, score))
        return
    n = len(cands)
    for i in range(start, n - open_slots + 1):
        # everything from i on is covered by this bound: stop the loop when it cannot beat the floor
        if top.prunable(bound(chosen_b, gb, suffix, i, open_slots, 0)):
            stats.pruned_nodes += 1
            return
        v = cands[i]
        idol = idols[v.feature.card.card_id]
        if idol in used or (v.ur_support and (g.ur_support or any(x.ur_support for x in chosen))):
            continue
        b = bound.bounds[v.feature.card.card_id]
        if open_slots > 1 and top.prunable(bound((*chosen_b, b), gb, suffix, i + 1, open_slots - 1, 0)):
            stats.pruned_nodes += 1
            continue
        used.add(idol)
        _dfs(p, g, (*chosen, v), (*chosen_b, b), gb, cands, suffix, i + 1, open_slots - 1, used, route, bound, idols,
             top, stats, make)
        used.discard(idol)


# ---- parallel driver: one task per (P, Guest share); the parent keeps the global top K ----------------
# The pool lives as long as the process (the long-lived recommender worker reuses it between requests); the card data
# of a request is pickled once and unpickled once per child (cached by digest).
_SHARED: dict = {}
_POOLS: dict = {}


def _shared(digest: str, blob: bytes | None) -> dict:
    if _SHARED.get("digest") != digest:
        import pickle
        _SHARED.clear()
        _SHARED.update(pickle.loads(blob), digest=digest)
    return _SHARED


def _task(digest: str, blob: bytes, p_id: str, floor: tuple | None, part: tuple[int, int]):
    sh = _shared(digest, blob)
    vectors = sh["vectors"]
    top, stats = TopK(sh["k"], floor), ExactStats()
    exact_search(vectors[p_id], sh["route"], [vectors[k] for k in sh["active"]], [vectors[k] for k in sh["guests"]],
                 sh["idols"], top, stats, locked=[vectors[k] for k in sh["locked"]], guest_bound=sh["guest_bound"],
                 part=part, make=lambda p_, a_, g_, s_: (p_.feature.card.card_id,
                                                         tuple(v.feature.card.card_id for v in a_),
                                                         g_.feature.card.card_id, s_))
    return [(key, team) for _, key, team in top.rows], stats


def _pool(workers: int):
    from concurrent.futures import ProcessPoolExecutor
    pool = _POOLS.get(workers)
    if pool is None:
        for old in _POOLS.values():
            old.shutdown(cancel_futures=True)
        _POOLS.clear()
        pool = _POOLS[workers] = ProcessPoolExecutor(max_workers=workers)
    return pool


def parallel_exact(p_list: Sequence[CardVector], route: RouteBudget, active: Sequence[CardVector],
                   guests: Sequence[CardVector], idols: Mapping[str, str], top: TopK, stats: ExactStats, *,
                   locked: Sequence[CardVector] = (), guest_bound: frozenset[str] = frozenset(),
                   make: Callable | None = None, workers: int = 1, shares: int = 0) -> None:
    """``exact_search`` for every P in ``p_list`` split into (P, Guest share) tasks over ``workers`` processes. Each
    task prunes against the floor the parent had when it was submitted; the parent merges every task's top K, so the
    result is the same proven top K as the serial search (only pruning is weaker). Any pool failure runs the missing
    shares serially here."""
    if workers <= 1:
        for p in p_list:
            exact_search(p, route, active, guests, idols, top, stats, locked=locked, guest_bound=guest_bound, make=make)
        return
    import hashlib
    import pickle
    from concurrent.futures import as_completed
    cid = lambda v: v.feature.card.card_id  # noqa: E731
    vectors = {cid(v): v for v in (*p_list, *active, *guests, *locked)}
    shares = shares or workers
    started = perf_counter()
    blob = pickle.dumps({"route": route, "vectors": vectors, "idols": dict(idols), "locked": tuple(map(cid, locked)),
                         "guest_bound": guest_bound, "k": top.k, "active": tuple(map(cid, active)),
                         "guests": tuple(map(cid, guests))}, protocol=pickle.HIGHEST_PROTOCOL)
    digest = hashlib.sha256(blob).hexdigest()
    done: set = set()
    try:
        pool = _pool(workers)
        futures = {pool.submit(_task, digest, blob, cid(p), top.floor, (i, shares)): (cid(p), i)
                   for p in p_list for i in range(shares)}
        for future in as_completed(futures):
            rows, part = future.result()
            for key, (p_id, active_ids, guest_id, team_score) in rows:
                team = (vectors[p_id], tuple(vectors[k] for k in active_ids), vectors[guest_id], team_score)
                top.offer(team_score, key, make(*team) if make else team)
            stats.scored += part.scored
            stats.pruned_nodes += part.pruned_nodes
            stats.pruned_p += part.pruned_p
            stats.pruned_guests += part.pruned_guests
            done.add(futures[future])
    except Exception:            # spawn / pickling / broken pool: the missing shares run here, serially
        _POOLS.pop(workers, None)
        for p in p_list:
            for i in range(shares):
                if (cid(p), i) not in done:
                    exact_search(p, route, active, guests, idols, top, stats, locked=locked,
                                 guest_bound=guest_bound, make=make, part=(i, shares))
    stats.seconds += perf_counter() - started
