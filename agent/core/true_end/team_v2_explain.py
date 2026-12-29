"""Structured reasons for a v2 W.I.N.G. team, all derived from the same fast scorer (``score_team``).

Every number is a counterfactual on that scorer: a card's reason is how the team's measures change when the card is
replaced by its best legal alternative in the same slot. Chinese texts are rendered from those numbers only; they are
never the source of a reason. Nothing here reads a profile, writes a file or sends input.
"""
from __future__ import annotations

from itertools import combinations
import re
from typing import Callable, Iterable, Mapping, Sequence

from .growth import _traversable
from .team_v2_features import CardVector, RouteBudget, TeamScore, _passive, _paths, score_team, wing_relevant

SLOTS = ("P", "S1", "S2", "S3", "S4", "Guest")
GUEST = 5
# (unit, normalising scale): a delta of one scale unit counts as one "notable" effect when ranking measures.
METRICS = {
    "sp_early": ("SP", 40.0),
    "sp_final": ("SP", 60.0),
    "opening_early": ("probability", .03),
    "s_live_early": ("cards", 1.0),
    "s_live": ("cards", 1.0),
    "passive": ("buff", .03),
    "unit": ("points", 30.0),
    "effective_stat": ("stat", 30.0),
    "hand_early": ("ratio", .03),
    "hand_final": ("ratio", .03),
    "mental_final": ("stat", 25.0),
    "cap": ("stat", 40.0),
}
CARD_MIN_SCORE = .05        # a card whose best replacement costs less than this score is no reason
SYNERGY_MIN_SCORE = .3      # pair interaction (score points) to report a synergy
RISK_OPENING = .05          # probability that the key-week opening hand has no main-attribute card
RISK_UNKNOWN = 8            # unmodelled effects in the team


def _skill_name(vector: CardVector, panel_index: int) -> str:
    panel = vector.feature.panels[panel_index]
    effects = panel.effects
    for name in (effects.get("skill_name"), effects.get("name"), effects.get("id")):
        if isinstance(name, str) and name.strip() and not re.fullmatch(r"scdb-\d+(?:-mb)?(?:-dup)*", name):
            return name
    return ""


def _panel_kind(vector: CardVector, panel_index: int) -> str:
    return {"live": "live_skill", "passive": "passive", "cap": "cap_up", "stat": "stat"}.get(
        vector.feature.panels[panel_index].kind, vector.feature.panels[panel_index].kind)


def measures(team: Sequence[CardVector], score: TeamScore) -> dict:
    """Comparable measures of one scored team (positions: 0 P, 1..4 active, 5 guest)."""
    live = [(pos, phase) for pos, index, phase, target in score.bought
            if pos > 0 and team[pos].feature.panels[index].kind == "live"]
    return {"score": score.score, "sp_early": score.sp_early, "sp_final": score.sp_final,
            "opening_early": score.useful_opening, "opening_final": score.useful_final,
            "s_live_early": float(sum(phase == 0 for _, phase in live)), "s_live": float(len(live)),
            "passive": score.passive, "unit": score.active_unit_mastery,
            "effective_stat": score.effective_stat, "cap": score.cap, "unknown": float(score.unknown),
            "hand_early": score.hand_early, "hand_final": score.hand_final, "mental_final": score.mental_final}


def _signed(value: float, digits: int = 0, suffix: str = "") -> str:
    """+12 / −12 with a typographic minus (UI labels)."""
    return ("+" if value >= 0 else "−") + f"{abs(value):.{digits}f}" + suffix


def metric_text(metric: str, delta: float, primary: str, early_week: int) -> str:
    """Compact label for one measure delta, e.g. 「SP +140（第 22 周前）」. Rendered from the numbers only."""
    early = f"（第 {early_week} 周前）"
    if metric == "sp_early":
        return f"SP {_signed(delta)}{early}"
    if metric == "sp_final":
        return f"SP {_signed(delta)}（整局）"
    if metric == "opening_early":
        return f"起手 {primary} 手牌 {_signed(delta * 100, 1, '%')}{early}"
    if metric == "s_live_early":
        return f"可学 S 手牌 {_signed(delta)}{early}"
    if metric == "s_live":
        return f"可学 S 手牌 {_signed(delta)}"
    if metric == "passive":
        return f"决赛被动 {_signed(delta * 100, 1, '%')}"
    if metric == "unit":
        return f"同团精通 {_signed(delta)}"
    if metric == "effective_stat":
        return f"决赛 {primary} {_signed(delta)}"
    if metric == "cap":
        return f"{primary} 上限 {_signed(delta)}"
    if metric == "hand_early":
        return f"手牌输出 {_signed(delta * 100, 1, '%')}{early}"
    if metric == "hand_final":
        return f"决赛手牌输出 {_signed(delta * 100, 1, '%')}"
    if metric == "mental_final":
        return f"决赛 Me {_signed(delta)}"
    return f"得分 {_signed(delta, 2)}"


def _relative(diff: dict, base: Mapping[str, float]) -> dict:
    """Hand power is reported as a ratio of the main team's (its absolute scale is internal to the scorer)."""
    for key in ("hand_early", "hand_final"):
        diff[key] = diff[key] / base[key] if base.get(key) else 0.0
    return diff


# Reason families: at most one reason per family unless nothing else is significant (coordinator 2026-12-05).
FAMILY = {"sp_early": "sp", "sp_final": "sp", "opening_early": "opening", "s_live_early": "skill", "s_live": "skill",
          "skill": "skill", "cap": "cap", "passive": "passive", "unit": "unit", "hand_early": "outcome",
          "hand_final": "outcome", "effective_stat": "outcome", "mental_final": "outcome"}
SIGNIFICANT = .25           # normalised delta (METRICS scale units) for a measure to count as a card's effect


def role_text(metric: str | None, primary: str) -> str:
    """One-line role of a card in the team (UI card label)."""
    return {"sp_early": "SP 供给", "sp_final": "SP 供给", "unit": "同团精通", "cap": f"{primary} 上限",
            "opening_early": f"起手 {primary} 手牌", "s_live_early": f"{primary} 手牌", "s_live": f"{primary} 手牌",
            "skill": f"{primary} 手牌", "passive": "被动", "effective_stat": f"{primary} 成长",
            "hand_early": f"{primary} 输出", "hand_final": f"{primary} 输出", "mental_final": "Me"}.get(metric, "可替换")


# Outcome measures follow from the causes above (SP, skills, caps, same-unit support); a card reason names its cause
# first unless the outcome change is clearly larger.
OUTCOMES = frozenset({"hand_early", "hand_final", "effective_stat", "mental_final"})


def _ranked_metrics(diff: Mapping[str, float], outcome_weight: float = 1.0) -> list[tuple[float, str]]:
    return sorted(((diff[k] / scale * (outcome_weight if k in OUTCOMES else 1), k)
                   for k, (_, scale) in METRICS.items() if abs(diff.get(k, 0)) > 1e-9),
                  key=lambda x: (-abs(x[0]), x[1]))


class _Team:
    """A fixed team plus cached scores of single and double replacements."""

    def __init__(self, team: tuple[CardVector, ...], route: RouteBudget, idols: Mapping[str, str]):
        self.team, self.route, self.idols = team, route, idols
        self.cache: dict[tuple[str, ...], TeamScore] = {}

    def ids(self, team: Sequence[CardVector]) -> tuple[str, ...]:
        return tuple(v.feature.card.card_id for v in team)

    def score(self, team: Sequence[CardVector]) -> TeamScore:
        key = self.ids(team)
        if key not in self.cache:
            self.cache[key] = score_team(team[0], tuple(team[1:5]), team[5], self.route)
        return self.cache[key]

    def legal(self, team: Sequence[CardVector]) -> bool:
        return len({self.idols[v.feature.card.card_id] for v in team}) == 6 and sum(v.ur_support for v in team) <= 1

    def replaced(self, swaps: Mapping[int, CardVector]) -> tuple[CardVector, ...]:
        return tuple(swaps.get(i, v) for i, v in enumerate(self.team))


def _alternatives_for(t: _Team, pos: int, pool: Iterable[CardVector]) -> list[tuple[float, CardVector]]:
    """Legal replacements for one slot, best first, scored by the same scorer."""
    out = []
    current = {v.feature.card.card_id for v in t.team}
    for card in pool:
        if card.feature.card.card_id in current:
            continue
        team = t.replaced({pos: card})
        if t.legal(team):
            out.append((t.score(team).score, card))
    out.sort(key=lambda x: (-x[0], x[1].feature.card.card_id))
    return out


def card_gaps(vector: CardVector, slot: str, growth) -> list[dict]:
    """Unparsed / unsupported data that the scorer valued at zero (conservative) for this card in this slot."""
    feature = vector.feature
    gaps = []
    unknowns = feature.guest_unknowns if slot == "Guest" else feature.unknowns
    for field in unknowns:
        gaps.append({"kind": "field", "id": field, "scored_as": "excluded"})
    for text in feature.unsupported:
        if slot == "Guest" and feature.owned_live and text in feature.owned_live.unsupported:
            continue
        if not wing_relevant(text):
            continue
        gaps.append({"kind": "effect", "id": str(text)[:80], "scored_as": "zero"})
    reachable = _paths(feature, growth)
    for panel in feature.panels:
        if panel.id not in reachable or not _traversable(feature, panel, growth.events_completed):
            continue
        unsupported = list(panel.unsupported) or ([str(panel.effects["unsupported"])] if panel.effects.get("unsupported") else [])
        if not unsupported or panel.kind not in ("live", "passive") or not all(map(wing_relevant, unsupported)):
            continue
        if panel.kind == "passive" and _passive(panel, vector.primary) is not None:
            continue
        gaps.append({"kind": "panel", "id": panel.id, "panel_kind": panel.kind, "sp": panel.sp_cost,
                     "detail": str(unsupported[0])[:80], "scored_as": "zero"})
    return gaps


def _gap_row(card_id: str, label: str, slot: str, in_team: bool, gaps: list[dict]) -> dict:
    items = []
    for g in gaps:
        if g["kind"] == "field":
            items.append(f"缺资料 {g['id']}")
        elif g["kind"] == "panel":
            items.append(f"{'手牌' if g['panel_kind'] == 'live' else '被动'}面板 {g['id']}（{g['sp']} SP）")
        else:
            items.append(f"效果 {g['id'][:40]}")
    return {"card": card_id, "slot": slot, "in_team": in_team, "gaps": gaps, "items_zh": items,
            "text_zh": f"{label} · 未解析 {len(gaps)} 项（按 0 计）"}


def explain(p: CardVector, active: Sequence[CardVector], guest: CardVector, route: RouteBudget,
            idols: Mapping[str, str], active_pool: Sequence[CardVector], guest_pool: Sequence[CardVector], *,
            results: Iterable = (), exact: Callable[[tuple[CardVector, ...]], float] | None = None,
            alternative_limit: int = 3, main_rating: float | None = None, keep: frozenset = frozenset()) -> dict:
    """Reasons, risk, alternatives, data gaps and the learn plan of one team. ``results`` are other scored teams
    (objects with ``p``, ``active``, ``guest``) the search already holds; ``exact`` optionally rates a team with the
    slow model for the alternatives."""
    team = (p, *active, guest)
    t = _Team(team, route, idols)
    main = t.score(team)
    base = measures(team, main)
    primary, early_week, final_week = route.primary, route.early.final_week, route.final.final_week

    def name(vector: CardVector) -> str:
        # The idol is unique within a legal team, so the short label names the idol, not the card title.
        card = vector.feature.card
        return (card.idol or "").strip() or card.name or card.card_id

    def cid(vector: CardVector) -> str:
        return vector.feature.card.card_id

    # 1. Single-card counterfactuals.
    singles: dict[int, list[tuple[float, CardVector]]] = {}
    for pos in range(1, 6):
        singles[pos] = _alternatives_for(t, pos, guest_pool if pos == GUEST else active_pool)
    effects = []
    for pos, options in singles.items():
        if not options:
            continue
        alt = t.replaced({pos: options[0][1]})
        diff = _relative({k: base[k] - v for k, v in measures(alt, t.score(alt)).items()}, base)
        effects.append((diff["score"], pos, options[0][1], diff))
    effects.sort(key=lambda x: (-x[0], x[1]))
    week_of = {**dict.fromkeys(("sp_early", "opening_early", "s_live_early"), early_week),
               **dict.fromkeys(("sp_final", "s_live", "passive", "effective_stat", "cap", "hand_final", "mental_final"),
                               final_week)}
    candidates: dict[int, list[tuple[float, str, float, int | None, str | None]]] = {}
    for score_delta, pos, replacement, diff in effects:
        # (normalised size, metric, delta, week, skill name), causes before outcomes.
        rows = [(n, k, diff[k], week_of.get(k), None) for n, k in _ranked_metrics(diff, .5) if n >= SIGNIFICANT]
        learned = [(index, phase) for owner, index, phase, target in main.bought
                   if owner == pos and target and team[pos].feature.panels[index].kind == "live"]
        if learned:
            # The card supplies a Live skill P learns (its replacement may supply another, so s_live can stay equal).
            index, phase = learned[0]
            rows.append((1.0, "skill", 1.0, early_week if phase == 0 else final_week, _skill_name(team[pos], index)))
        rows.sort(key=lambda r: (-r[0], r[1]))
        candidates[pos] = rows

    def reason(pos: int, row, score_delta: float, replacement: CardVector) -> dict:
        _, metric, delta, week, skill = row
        if metric == "skill":
            clause = (f"可学「{skill}」" if skill else "可学手牌") + f"（第 {week} 周前）"
        else:
            clause = metric_text(metric, delta, primary, early_week)
        return {"kind": "card", "cards": [cid(team[pos])], "slot": SLOTS[pos], "metric": metric,
                "delta": round(delta, 4), "unit": "cards" if metric == "skill" else METRICS[metric][0],
                "week": week, "skill": skill, "score_delta": round(score_delta, 4), "replacement": cid(replacement),
                "text_zh": f"{name(team[pos])} · {clause}"}

    significant = [(d, pos, r) for d, pos, r, _ in effects if d >= CARD_MIN_SCORE and candidates.get(pos)]
    reasons, used_cards, used_families = [], set(), set()
    # Pass 1: strongest cards first, each with its strongest effect of a family not yet reported.
    for score_delta, pos, replacement in significant:
        if len(reasons) == 3:
            break
        row = next((r for r in candidates[pos] if FAMILY[r[1]] not in used_families), None)
        if row is not None:
            reasons.append(reason(pos, row, score_delta, replacement))
            used_cards.add(pos)
            used_families.add(FAMILY[row[1]])
    # Pass 2: repeat a family only when no other significant effect is left.
    for score_delta, pos, replacement in significant:
        if len(reasons) == 3:
            break
        if pos not in used_cards:
            reasons.append(reason(pos, candidates[pos][0], score_delta, replacement))
            used_cards.add(pos)

    roles = []
    by_pos = {pos: (d, r) for d, pos, r, _ in effects}
    for pos in range(1, 6):
        score_delta, _ = by_pos.get(pos, (0.0, None))
        # The card's largest own effect labels it even when an equal replacement exists (``replaceable``).
        row = candidates[pos][0] if candidates.get(pos) else None
        metric = row[1] if row else None
        roles.append({"card": cid(team[pos]), "slot": SLOTS[pos], "metric": metric,
                      "delta": round(row[2], 4) if row else None, "score_delta": round(score_delta, 4),
                      "replaceable": score_delta < CARD_MIN_SCORE,
                      "skill": row[4] if row else None, "role_zh": role_text(metric, primary)})

    # 2. Pair synergies: both cards replaced together lose more than the two single losses (an SP, stack, roster or
    # same-unit threshold that the pair crosses together).
    synergies = []
    single_best = {pos: opts[0][1] for pos, opts in singles.items() if opts}
    for a, b in combinations(sorted(single_best), 2):
        ra, rb = single_best[a], single_best[b]
        if cid(ra) == cid(rb) or idols[cid(ra)] == idols[cid(rb)]:
            continue
        both = t.replaced({a: ra, b: rb})
        if not t.legal(both):
            continue
        only_a, only_b = t.replaced({a: ra}), t.replaced({b: rb})
        s_ab, s_a, s_b = t.score(both), t.score(only_a), t.score(only_b)
        interaction = main.score - s_a.score - s_b.score + s_ab.score
        if interaction < SYNERGY_MIN_SCORE:
            continue
        kept = lambda s: {(o, i) for o, i, _, target in s.bought if target and o not in (a, b)}
        joint = kept(main) - kept(s_a) - kept(s_b)
        pair = (team[a], team[b])
        both_names = f"{name(pair[0])} + {name(pair[1])}"
        if joint:
            owner, index = min(joint)
            skill = _skill_name(team[owner], index)
            skill_name = skill or None
            kind = "joint_unlock"
            text = f"{both_names} · 可学" + (f"「{skill}」" if skill else f" {name(team[owner])} 面板")
        elif pair[0].unit and pair[0].unit == pair[1].unit and \
                main.active_unit_mastery - s_a.active_unit_mastery - s_b.active_unit_mastery + s_ab.active_unit_mastery > 0:
            skill_name = None
            kind = "same_unit"
            gain = main.active_unit_mastery - s_ab.active_unit_mastery
            text = f"{both_names} · 同团精通 {_signed(gain)}"
        elif main.passive - s_a.passive - s_b.passive + s_ab.passive > 1e-6:
            skill_name = None
            kind = "passive_trigger"
            text = f"{both_names} · 决赛被动 {_signed((main.passive - s_ab.passive) * 100, 1, '%')}"
        else:
            skill_name = None
            kind = "joint_score"
            text = f"{both_names} · 得分 {_signed(interaction, 2)}"
        synergies.append({"kind": "synergy", "synergy": kind, "cards": [cid(pair[0]), cid(pair[1])],
                          "metric": "score", "delta": round(interaction, 4), "unit": "score", "week": None,
                          "skill": skill_name, "text_zh": text})
    synergies.sort(key=lambda r: (-r["delta"], r["cards"]))

    # 3. One risk: the weakest measure.
    risks = []
    miss = 1 - base["opening_early"]
    if miss > 0:
        risks.append((miss / RISK_OPENING, {
            "kind": "opening_hand", "metric": "no_main_card_probability", "value": round(miss, 4),
            "week": early_week,
            "text_zh": f"起手无 {primary} 手牌 {miss * 100:.1f}%（第 {early_week} 周）"}))
    if base["s_live"] == 0:
        risks.append((1.0, {"kind": "no_support_skill", "metric": "s_live", "value": 0, "week": final_week,
                            "text_zh": "可学 S 手牌 0"}))
    if main.unknown:
        risks.append((main.unknown / RISK_UNKNOWN, {
            "kind": "data_gap", "metric": "unknown_effects", "value": main.unknown, "week": None,
            "text_zh": f"未解析效果 {main.unknown}（按 0 计）"}))
    risks.sort(key=lambda x: -x[0])
    risk = risks[0][1] if risks and risks[0][0] >= .5 else None

    # 4. Alternatives that differ by one or two cards.
    def card_set(vectors) -> frozenset:
        return frozenset(cid(v) for v in vectors[1:])

    main_set = card_set(team)
    pool: dict[tuple, tuple[CardVector, ...]] = {}
    for pos, options in singles.items():
        for _, card in options[:2]:
            alt = t.replaced({pos: card})
            pool[t.ids(alt)] = alt
    for other in results:
        if cid(other.p) != cid(p) or other.p.primary != p.primary:
            continue
        alt = (other.p, *other.active, other.guest)
        if 0 < len(card_set(alt) - main_set) <= 2 and t.ids(alt) not in pool:
            pool[t.ids(alt)] = alt
    def _build_learn_plan(team_vectors: Sequence[CardVector], team_score: TeamScore) -> list[dict]:
        plan = []
        for order, (pos, index, phase, target) in enumerate(team_score.bought):
            vector = team_vectors[pos]
            panel = vector.feature.panels[index]
            identity = None
            if panel.kind == "live":
                from .skill_identity import panel_skill_identity
                identity = panel_skill_identity(panel)
            plan.append({"order": order + 1, "card_id": cid(vector), "slot": SLOTS[pos], "panel_id": panel.id,
                         "kind": _panel_kind(vector, index), "name": _skill_name(vector, index) or None,
                         "skill_identity": identity, "sp": panel.sp_cost, "target": bool(target),
                         "week_by": early_week if phase == 0 else final_week})
        return plan

    ranked_alts = sorted(pool.values(), key=lambda alt: (-t.score(alt).score, t.ids(alt)))
    alternatives, seen = [], {main_set}
    for alt in ranked_alts:
        members = card_set(alt)
        if members in seen or not keep <= members | {cid(alt[0])}:   # an alternative keeps every locked card
            continue
        seen.add(members)
        out_ids = [cid(v) for v in team[1:] if cid(v) not in members]
        in_ids = [cid(v) for v in alt[1:] if cid(v) not in main_set]
        if not in_ids:
            continue
        score = t.score(alt)
        diff = _relative({k: v - base[k] for k, v in measures(alt, score).items()}, base)
        ranked = _ranked_metrics(diff)
        gains = [(k, diff[k]) for n, k in ranked if n >= .25][:1]
        losses = [(k, diff[k]) for n, k in ranked if n <= -.25][:1]
        by_id = {cid(v): v for v in (*team, *alt)}
        swap = "、".join(f"{name(by_id[o])} → {name(by_id[i])}" for o, i in zip(out_ids, in_ids))
        parts = [metric_text(k, d, primary, early_week) for k, d in (*gains, *losses)]
        rating = round(exact(alt), 4) if exact is not None else None
        overall = (rating - main_rating) if rating is not None and main_rating is not None else score.score - main.score
        parts.insert(0, f"得分 {_signed(overall, 2)}")
        entry = {"swap": {"out": out_ids, "in": in_ids},
                 "team": {"p_card": cid(alt[0]), "active": [cid(v) for v in alt[1:5]], "guest": cid(alt[5])},
                 "score_delta": round(score.score - main.score, 4),
                 "gains": [{"metric": k, "delta": round(d, 4), "unit": METRICS[k][0]} for k, d in gains],
                 "losses": [{"metric": k, "delta": round(d, 4), "unit": METRICS[k][0]} for k, d in losses],
                 "learn_plan": _build_learn_plan(alt, score),
                 "text_zh": " · ".join((swap, *parts))}
        if rating is not None:
            entry["rating"] = rating
            if main_rating is not None:
                entry["rating_delta"] = round(rating - main_rating, 4)
        alternatives.append(entry)
        if len(alternatives) == alternative_limit:
            break

    # 5. Data gaps that matter: the team and every card an alternative brings in.
    data_gaps = []
    for pos, vector in enumerate(team):
        gaps = card_gaps(vector, SLOTS[pos], route.growth)
        if gaps:
            data_gaps.append(_gap_row(cid(vector), name(vector), SLOTS[pos], True, gaps))
    added = {}
    for entry in alternatives:
        alt_team = (entry["team"]["p_card"], *entry["team"]["active"], entry["team"]["guest"])
        for card_id in entry["swap"]["in"]:
            added[card_id] = SLOTS[alt_team.index(card_id)]
    vectors = {cid(v): v for v in (*active_pool, *guest_pool)}
    for card_id, slot in added.items():
        if card_id in vectors and (gaps := card_gaps(vectors[card_id], slot, route.growth)):
            data_gaps.append(_gap_row(card_id, name(vectors[card_id]), slot, False, gaps))

    # 6. Learn plan: the order the scorer bought panels in, with the week window.
    learn_plan = _build_learn_plan(team, main)

    return {"reasons": reasons + synergies[:2], "roles": roles, "risk": risk, "alternatives": alternatives,
            "data_gaps": data_gaps, "learn_plan": learn_plan,
            "measures": {k: round(v, 4) for k, v in base.items()},
            "counterfactual_evaluations": len(t.cache)}
