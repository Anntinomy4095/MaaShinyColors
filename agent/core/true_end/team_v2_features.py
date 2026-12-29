"""Cheap, full-team W.I.N.G. estimates for shortlisting. No run outcome or calibrated probability."""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field
import heapq
from math import comb
import re

from ..support_effects import event_probability_scale, room_placements, support_skill_expectation
from ..team_slot_rules import is_ur_support
from .growth import BASE, UNIT_MEMBERS, GrowthConfig, _default_actions, _passive_supported, _traversable, idol_key, passive_turn_buff
from .models import ATTRIBUTES, ROOMS, CardFeatures, LiveSkill, Panel
from .skill_identity import panel_skill_identity, strict_live_identity


_STAT = {"Vocal": "Vo", "Dance": "Da", "Visual": "Vi"}
_ATTRIBUTE = "|".join(_STAT)
_PLAIN_BUFF = re.compile(
    rf"passive requires battle interpreter: ((?:{_ATTRIBUTE})(?:&(?:{_ATTRIBUTE}))*)(\d+)%UP / "
    r"\[条件:([^\]]+)\] \[確率:(\d+)%\] \[最大:(\d+)回\]"
)
_ON_STAGE = re.compile(r"(?:(\d+)ターン以降)?(.+?)がライブに参加している場合")
_UNIT_COUNT = re.compile(r"編成アイドルの所属ユニットが(\d+)種類(以上|以下)の場合")
_STACKS = re.compile(rf"({_ATTRIBUTE})UPが(?:(\d+)個以上)?付与されている場合")
_HISTORY = re.compile(r"(?:(\d+)ターン以降)?履歴に1ジャンル以下(?:又は3ジャンル以上)?")
_GOALS = ("true_end", "fans", "win")
_ROOM_SPEND = (15, 15, 15, 20, 20, 5)
_PASSIVE_TURNS = 6
# Conditions that exist only in Fes (unit positions, Leader / Center) or only in Halo (know-how books): they change
# nothing in a W.I.N.G. run, so they are neither a data gap nor a penalty for a W.I.N.G. recommendation.
_NOT_WING = ("ポジション担当", "リーダー", "センター", "Leader", "Center", "ノウハウ", 'say "Halo"', "アドバイス")


def wing_relevant(text) -> bool:
    """False for an unparsed effect that only acts outside W.I.N.G. (Fes positions, Halo know-how)."""
    return not any(mark in str(text) for mark in _NOT_WING)


def _panel_texts(p: Panel) -> list[str]:
    return [*map(str, p.unsupported), *([str(p.effects["unsupported"])] if p.effects.get("unsupported") else [])]

APPROXIMATIONS = (
    "W.I.N.G. 单属性快筛使用阶段平均房间分布、体力预算和一条面板路径。",
    "主属性起手为均匀抽三张的组合概率，和实际胜率分开。",
    "已验证属性 UP 可作为叠层来源，叠层覆盖按可用札与持续回合估计。",
    "Quick、Fes 位置、复杂效果组、EX 和特殊能力仍待按玩法验证。",
)


@dataclass(frozen=True, slots=True)
class _Move:
    identity: str
    power: float
    buff_attr: str | None
    buff_turns: int
    name: str = ""


@dataclass(frozen=True, slots=True)
class _Passive:
    strength: float
    roster: tuple[str, ...] = ()
    unit_limit: tuple[int, str] | None = None
    stack_attr: str | None = None
    stack_count: int = 0


@dataclass(frozen=True, slots=True)
class _Panel:
    index: int
    sp: int
    identity: str | None
    cap: float
    stat: float
    move: _Move | None
    passive: _Passive | None


@dataclass(frozen=True, slots=True)
class _Purchase:
    priority: float
    path: tuple[_Panel, ...]
    target: _Panel


@dataclass(frozen=True, slots=True)
class _Growth:
    sp: float = 0
    stat: float = 0
    mental: float = 0
    stamina: float = 0
    cap: float = 0


@dataclass(frozen=True, slots=True)
class _Phase:
    visits: tuple[float, ...]
    spend: float
    sp: float
    stat: float
    mental: float
    auditions: int
    rest: int
    final_week: int


@dataclass(frozen=True, slots=True)
class _Support:
    own: _Growth
    unit: _Growth
    event_sp: float
    event_stat: float
    event_mental: float
    reduction: float
    bond_bonus: float


@dataclass(frozen=True, slots=True)
class RouteBudget:
    growth: GrowthConfig
    primary: str
    goal: str
    early: _Phase
    final: _Phase


@dataclass(frozen=True, slots=True)
class CardVector:
    feature: CardFeatures
    primary: str
    idol: str
    unit: str | None
    combat_stat: float
    own_move: _Move | None
    draws: tuple[_Move, ...]
    early: _Support
    final: _Support
    purchases: tuple[_Purchase, ...]
    starting_stat: float
    starting_mental: float
    early_prior: tuple[float, ...]
    unknown: int
    primary_placement: float = 1 / 6
    event_boost: float = 0.0
    ur_support: bool = False

    def priors(self, slot: str) -> tuple[float, ...]:
        """Ordering signals: attack, SP, growth, cap, passive, unit support, combined."""
        if slot not in ("active", "guest"):
            raise ValueError("invalid support slot")
        owned = self.own_move.power if slot == "active" and self.own_move else 0.0
        attack, sp, growth, cap, passive, unit = self.early_prior
        attack += owned
        return attack, sp, growth, cap, passive, unit, attack + 2 * sp + growth + cap + passive + unit


@dataclass(frozen=True, slots=True)
class TeamScore:
    score: float
    sp_early: float
    useful_opening: float
    passive: float
    unknown: int
    effective_stat: float
    active_unit_mastery: float
    learned: tuple[str, ...] = ()
    # Explanation measures (team_v2_explain); unused by the ranking itself.
    sp_final: float = 0.0
    useful_final: float = 0.0
    cap: float = 0.0
    # (team position 0=P 1..4=active 5=guest, panel index, phase 0=early/1=final, is target) in buying order
    bought: tuple[tuple[int, int, int, bool], ...] = ()
    hand_early: float = 0.0
    hand_final: float = 0.0
    mental_final: float = 0.0


# Strict ranking: primary value (fast score, or the slow rating for the final pick), then unsaturated
# measures that the score damps -- the margin over the TE lines (final Me + effective primary stat), the SP at the
# two key weeks, the raw audition hand (early + final × passive) -- then fewer unmodelled effects, then the card ids.
# Rounded so float noise never decides; the same order is used by the quick search, the cores, the exact search and the
# cache.
RANK_DIGITS = 6


def tie_measures(s: "TeamScore") -> tuple[float, float, float]:
    """(margin, SP, raw hand) of a scored team: all larger-is-better and not saturated."""
    return (s.mental_final + s.effective_stat, s.sp_early + s.sp_final,
            s.hand_early + s.hand_final * (1 + min(.65, s.passive)))


def rank_measures(primary: float, s: "TeamScore") -> tuple[float, float, float, float, float]:
    return tuple(round(float(x), RANK_DIGITS) for x in (primary, *tie_measures(s), -s.unknown))


# Past its line a measure keeps this share of its worth. With a hard cap every strong account's best teams scored the
# same and the count of unmodelled effects decided (a 1凸 P beat the 4凸 one; review 2026-12-25).
OVER_LINE = .05


def damped(value: float, line: float) -> float:
    """``value`` up to ``line``, then :data:`OVER_LINE` of the rest (increasing, so the exact search's bounds hold)."""
    return value if value <= line else line + OVER_LINE * (value - line)


def order_key(primary: float, s: "TeamScore", ids) -> tuple:
    """Smaller is better: negated rank measures, then the flattened card ids (deterministic last resort)."""
    flat = []
    for x in ids:
        flat.extend(x if isinstance(x, (tuple, list)) else (x,))
    return (*(-m for m in rank_measures(primary, s)), tuple(map(str, flat)))


def _phase(cfg: GrowthConfig, primary: str, final_week: int) -> _Phase:
    actions = cfg.actions or _default_actions((primary,))
    visits = dict.fromkeys(ROOMS, 0.0)
    flex = [0, 0, 0, 0]
    spend = sp = stat = mental = 0.0
    auditions = rests = 0
    for week in range(cfg.start_week, final_week):
        action = actions[week]
        room = action["action"]
        season = week // 8
        if room == "flex":
            # Coarse training split, rather than a second 32-week simulation per Team.
            room = "radio" if flex[season] < (3, 3, 2, 1)[season] else primary
            flex[season] += 1
        if room == "audition":
            auditions += 1
            stat += float(action.get("stats", {}).get(primary, 0))
            mental += float(action.get("stats", {}).get("Me", 0))
            continue
        if room == "rest":
            rests += 1
            continue
        visits[room] += 1
        spend += _ROOM_SPEND[ROOMS.index(room)]
        level = int(action.get("facility_level", cfg.facility_levels[season])) - 1
        if room in ATTRIBUTES:
            base, base_sp, _ = BASE["lesson"][level]
            stat += float(base if room == primary else 0)
        else:
            base, me, base_sp, _ = BASE[room][level]
            mental += float(me)
            stat += float(base if room == {"Vo": "radio", "Da": "talk", "Vi": "magazine"}[primary] else 0)
        sp += float(base_sp)
    return _Phase(tuple(visits.values()), spend, sp, stat, mental, auditions, rests, final_week)


def compile_route(growth: GrowthConfig, primary: str, *, goal: str = "true_end") -> RouteBudget:
    if primary not in ATTRIBUTES or goal not in _GOALS:
        raise ValueError("unsupported fast-stage attribute or goal")
    return RouteBudget(growth, primary, goal, _phase(growth, primary, 22), _phase(growth, primary, 32))


def _support(c: CardFeatures, primary: str, cfg: GrowthConfig, phase: _Phase) -> _Support:
    own = dict.fromkeys(("sp", "stat", "mental", "stamina", "cap"), 0.0)
    unit = dict(own)
    reduction = bond = 0.0
    placements = room_placements(c.support_effects, cfg.placement_probability, ROOMS)
    all_exposure = sum(phase.visits[i] * placements[r] for i, r in enumerate(ROOMS))
    for skill, amount in c.support_effects:
        if amount <= 0 or skill.unsupported:
            continue
        kind = skill.kind
        if kind == "bond":
            bond += 5 * amount
            continue
        if kind == "excellent_boost":
            bond += 2 * amount
            continue
        if kind == "stamina_support":
            expected = support_skill_expectation(skill, amount, c.card.rarity) or {}
            reduction += expected.get("expected_stamina_reduction", 0)
            continue
        attr = skill.attribute
        stat_key = "stat" if attr == primary else "mental" if attr == "Me" else None
        if kind == "audition_mastery_stat" and stat_key:
            own[stat_key] += amount * phase.auditions * cfg.first_place_probability
            continue
        if kind == "audition_mastery_sp":
            own["sp"] += amount * phase.auditions * cfg.first_place_probability
            continue
        if kind == "tension_mastery_sp":
            own["sp"] += amount * all_exposure * cfg.tension_max_probability
            continue
        if kind == "tension_mastery_stat" and stat_key:
            own[stat_key] += amount * all_exposure * cfg.tension_max_probability
            continue
        if kind == "tension_mastery_cap" and attr == primary:
            own["cap"] += amount * all_exposure * cfg.tension_max_probability
            continue
        is_unit = kind.startswith("unit_mastery_")
        if not is_unit and (not kind.startswith("mastery_") or skill.room is None):
            continue
        table = unit if is_unit else own
        exposure = phase.visits[ROOMS.index(skill.room)] * placements[skill.room] if skill.room in ROOMS else all_exposure
        value = amount * exposure
        terminal = kind.rsplit("_", 1)[-1]
        if terminal == "stat" and stat_key:
            table[stat_key] += value
        elif terminal == "sp":
            table["sp"] += value
        elif terminal == "cap" and attr == primary:
            table["cap"] += value
        elif terminal == "stamina":
            table["stamina"] += 3 * value
    event = [0.0, 0.0, 0.0]
    for idx, e in enumerate(c.card.events):
        week = int(e.get("week", min(31, (idx + 1) * 6)))
        if not cfg.start_week <= week < phase.final_week or e.get("unsupported") or e.get("condition"):
            continue
        if f"{c.card.card_id}:{e.get('id', '')}" in cfg.events_completed:
            continue
        gains = e.get("gains", e.get("stats", {}))
        if e.get("options"):
            options = [o.get("gains", o.get("stats", {})) for o in e["options"]]
            gains = max(options, key=lambda o: float(o.get(primary, 0)))
        for i, key in enumerate(("SP", primary, "Me")):
            event[i] += float(gains.get(key, 0)) * cfg.event_completion_probability
    return _Support(_Growth(**own), _Growth(**unit), *event, min(.8, reduction), min(100, bond))


def _move(skill: LiveSkill, primary: str, identity: str | None = None) -> _Move:
    power = float(skill.components.get(primary, 0)) + skill.excellent
    return _Move(identity or skill.id, power, skill.buff_attribute if not skill.unsupported else None,
                 skill.buff_turns if not skill.unsupported and skill.buff_amount > 0 else 0, skill.id)


def _passive(panel: Panel, primary: str) -> _Passive | None:
    effects = panel.effects
    if not panel.unsupported and _passive_supported(effects):
        return _Passive(passive_turn_buff(effects)) if effects["attribute"] == primary else None
    m = _PLAIN_BUFF.fullmatch(panel.unsupported[0]) if len(panel.unsupported) == 1 else None
    if m is None or m[3] != effects.get("condition"):
        return None
    buff, chance, count = int(m[2]) / 100, int(m[4]) / 100, int(m[5])
    tokens = {_STAT[a] for a in m[1].split("&")}
    if (primary not in tokens or effects.get("buffs") != dict.fromkeys(tokens, buff)
            or effects.get("probability") != chance or effects.get("max_activations") != count):
        return None
    stage, unit, stacks, history = (_ON_STAGE.fullmatch(m[3]), _UNIT_COUNT.fullmatch(m[3]),
                                     _STACKS.fullmatch(m[3]), _HISTORY.fullmatch(m[3]))
    first = 2 if stacks else int(stage[1] or 1) if stage else int(history[1] or 1) if history else 1
    values = {"attribute": primary, "buff": buff, "probability": chance, "max_activations": count, "start_turn": first}
    if not _passive_supported(values):
        return None
    strength = passive_turn_buff(values)
    if stage:
        name = idol_key(stage[2])
        return _Passive(strength, UNIT_MEMBERS.get(name.removesuffix("全員"), (name,)))
    if unit:
        return _Passive(strength, unit_limit=(int(unit[1]), unit[2]))
    if stacks:
        return _Passive(strength, stack_attr=_STAT[stacks[1]], stack_count=int(stacks[2] or 1))
    if history:  # Single primary W.I.N.G. approximation, see growth.live_context.
        return _Passive(strength)
    return None


def _paths(c: CardFeatures, cfg: GrowthConfig) -> dict[str, tuple[str, ...]]:
    """Precompute one legal low-cost path per node, independent of any team."""
    panels = {p.id: p for p in c.panels if _traversable(c, p, cfg.events_completed)}
    topology = c.card.panel_topology
    paid = {key for key in panels if f"{c.card.card_id}:{key}" in cfg.starting_panel_ids}
    if topology is not None:
        links: dict[str, set[str]] = {key: set() for key in panels}
        for a, b in topology["edges"]:
            if a in links and b in links:
                links[a].add(b)
                links[b].add(a)
        pre = [(0 if key in paid else panels[key].sp_cost, (key,)) for key in set(topology["roots"]) | paid if key in panels]
        heapq.heapify(pre)
        out: dict[str, tuple[str, ...]] = {}
        while pre:
            cost, path = heapq.heappop(pre)
            key = path[-1]
            if key in out:
                continue
            out[key] = tuple(k for k in path if k not in paid)
            for nxt in sorted(links[key] - out.keys()):
                heapq.heappush(pre, (cost + (0 if nxt in paid else panels[nxt].sp_cost), (*path, nxt)))
        return out

    def visit(key: str, branch: frozenset[str]) -> tuple[str, ...] | None:
        if key in paid:
            return ()
        panel = panels.get(key)
        if panel is None or key in branch or not panel.prerequisites_known:
            return None
        paths = [visit(k, branch | {key}) for k in panel.prerequisites]
        if any(path is None for path in paths):
            return None
        return tuple(dict.fromkeys([*(k for part in paths for k in part), key]))

    return {key: path for key in panels if (path := visit(key, frozenset())) is not None}


def compile_card(feature: CardFeatures, primary: str, growth: GrowthConfig) -> CardVector:
    route = _compiled_route(growth, primary)
    # Panel keys and skill identities are independent: repeated Live skills open once,
    # while their two different panel positions may both be path steps.
    panels: dict[str, _Panel] = {}
    unknown = len(feature.unknowns) + sum(map(wing_relevant, feature.unsupported))
    paths = _paths(feature, growth)
    for i, p in enumerate(feature.panels):
        texts = _panel_texts(p)
        wing = all(map(wing_relevant, texts))
        if p.id not in paths:
            unknown += bool(p.unsupported and wing or not p.prerequisites_known and feature.card.panel_topology is None)
            continue
        identity = panel_skill_identity(p)
        effect_name = identity or f"{feature.card.card_id}:{p.id}"
        move = _move(LiveSkill.from_dict(p.effects), primary, effect_name) if p.kind == "live" else None
        passive = _passive(p, primary) if p.kind == "passive" else None
        unknown += bool((p.unsupported and passive is None or p.effects.get("unsupported")) and wing)
        panels[p.id] = _Panel(i, p.sp_cost, move.identity if move else None,
                              float(p.effects.get(primary, 0)) if p.kind == "cap" else 0,
                              float(p.effects.get(primary, 0)) if p.kind == "stat" else 0, move, passive)
    purchases = []
    for key, panel in panels.items():
        path = tuple(panels[k] for k in paths[key] if k in panels)
        if not path:
            continue
        benefit = (max(0, panel.move.power - 1) * 36 if panel.move else 0)
        benefit += panel.cap * .42 + panel.stat + (panel.passive.strength * 165 if panel.passive else 0)
        if benefit > 0:
            purchases.append(_Purchase(benefit / max(1, sum(n.sp for n in path)), path, panel))
    purchases.sort(key=lambda x: (-x.priority, x.target.index))
    a, b = _support(feature, primary, growth, route.early), _support(feature, primary, growth, route.final)
    own = _move(feature.owned_live, primary) if feature.owned_live else None
    starting = growth.starting_stats or feature.card.initial_stats
    draws: tuple[_Move, ...] = ()
    if feature.card.kind == "P":
        draws = (tuple(_move(s, primary, strict_live_identity(s.id, asdict(s))) for s in growth.starting_live_skills)
                 if growth.starting_live_skills
                 else (_Move("basic-on-attribute", 1, None, 0), *(_Move(f"basic-other-{i}", 0, None, 0) for i in range(3))))
    placements = room_placements(feature.support_effects, growth.placement_probability, ROOMS)
    event_boost = sum(lv * .1 for s, lv in feature.support_effects
                      if s.kind == "event_boost" and not s.unsupported and lv > 0)
    eb_extra = event_probability_scale(growth.event_completion_probability, event_boost) - 1.0
    attack = max((x.target.move.power for x in purchases if x.target.move), default=0)
    cap = sum(x.target.cap for x in purchases)
    passive = max((x.target.passive.strength for x in purchases if x.target.passive), default=0)
    prior = (attack, (a.own.sp + a.event_sp) / 35 + eb_extra * 40 / 35,
             (a.own.stat + a.event_stat) / 55 + a.own.stamina / 60 + eb_extra * 100 / 55,
             (cap + a.own.cap) / 140, passive * 5, (a.unit.sp + a.unit.stat + a.unit.stamina / 2) / 50)
    return CardVector(feature, primary, idol_key(feature.card.idol), feature.card.unit,
                      float(feature.stats.get(primary, 0)), own, draws, a, b, tuple(purchases),
                      float(starting.get(primary, 0)), float(starting.get("Me", 0)), prior, unknown,
                      placements[primary], event_boost, is_ur_support(feature))


# Prepare all same-attribute cards against the same immutable-in-use config object.
# Key by identity and keep a bounded set of live objects, avoiding unhashable mapping fields.
_ROUTES: dict[tuple[int, str], RouteBudget] = {}


def _compiled_route(growth: GrowthConfig, primary: str) -> RouteBudget:
    key = (id(growth), primary)
    if key not in _ROUTES:
        if len(_ROUTES) >= 12:
            _ROUTES.clear()
        _ROUTES[key] = compile_route(growth, primary)
    return _ROUTES[key]


def _team_growth(p: CardVector, ss: tuple[CardVector, ...], phase: _Phase, cfg: GrowthConfig,
                 units: Counter, early: bool) -> tuple[float, float, float, float, float]:
    bonus_p = p.early if early else p.final
    amount_sp = stat = mental = 0.0
    ev_sp, ev_stat, ev_me = bonus_p.event_sp, bonus_p.event_stat, bonus_p.event_mental
    maintenance = extra_cap = rate = unit_effect = bond = eb_sum = 0.0
    for c in ss:
        g = c.early if early else c.final
        together = (float(c.unit == p.unit) + (units[c.unit] - 1) * cfg.placement_probability) if c.unit else 0
        amount_sp += g.own.sp + g.unit.sp * together
        stat += g.own.stat + g.unit.stat * together
        mental += g.own.mental + g.unit.mental * together
        ev_sp += g.event_sp
        ev_stat += g.event_stat
        ev_me += g.event_mental
        maintenance += g.own.stamina + g.unit.stamina * together
        extra_cap += g.own.cap + g.unit.cap * together
        unit_effect += (g.unit.sp + g.unit.stat + g.unit.mental + g.unit.stamina / 3 + g.unit.cap) * together
        rate += g.reduction
        bond += g.bond_bonus
        eb_sum += c.event_boost
    eb_scale = event_probability_scale(cfg.event_completion_probability, eb_sum)
    amount_sp += ev_sp * eb_scale
    stat += ev_stat * eb_scale
    mental += ev_me * eb_scale
    spend = max(0, phase.spend * (1 - min(.55, rate)) - maintenance)
    stamina_pool = max(0, cfg.starting_stamina - cfg.rest_threshold) + phase.rest * cfg.rest_recovery
    n = sum(phase.visits)
    rest_buffer = n * cfg.rest_recovery
    training = min(1, (stamina_pool + rest_buffer) / max(spend + rest_buffer, 1))
    # Support stat correction and initial bonds are weak expected signals here.
    stat_correction = 1 + sum(c.combat_stat * c.primary_placement for c in ss) * .0004 * (1 + .046 * phase.final_week)
    perfect = 1 + cfg.perfect_probability
    projected_sp = cfg.starting_sp + (phase.sp * (cfg.tension + bond / 2200) * perfect + amount_sp) * training
    projected_stat = p.starting_stat + (phase.stat * cfg.tension * stat_correction * perfect + stat) * training
    projected_me = p.starting_mental + (phase.mental * cfg.tension * perfect + mental) * training
    return projected_sp, projected_stat, projected_me, extra_cap * training, unit_effect


@dataclass(slots=True)
class _Plan:
    sp: float
    moves: list[_Move]
    purchased: dict[int, int] = field(default_factory=dict)
    ids: set[str] = field(default_factory=set)
    passives: list[_Passive] = field(default_factory=list)
    cap: float = 0
    stat: float = 0
    phase: int = 0
    log: list = field(default_factory=list)


def _eligible(p: _Passive, stage: frozenset[str], units: tuple[int, int]) -> bool:
    if p.roster and not stage.issuperset(p.roster):
        return False
    if p.unit_limit:
        threshold, op = p.unit_limit
        return units[0] >= threshold if op == "以上" else units[1] <= threshold
    return True


def _buy(choices: list[tuple[int, _Purchase]], plan: _Plan, stage: frozenset[str], units: tuple[int, int],
         raw_stat: float, available_cap: float) -> None:
    for i, choice in choices:
        mask = plan.purchased.get(i, 0)
        target = choice.target
        if mask & (1 << target.index) or target.identity in plan.ids:
            continue
        if target.passive and not _eligible(target.passive, stage, units):
            continue
        if target.move and target.move.power <= min(m.power for m in plan.moves):
            continue
        if target.cap and raw_stat + plan.stat <= available_cap + plan.cap:
            continue
        left = [n for n in choice.path if not mask & (1 << n.index)]
        pending = set()
        cost = 0
        for n in left:
            if not n.identity or n.identity not in plan.ids and n.identity not in pending:
                cost += n.sp
            if n.identity:
                pending.add(n.identity)
        if cost > plan.sp:
            continue
        plan.sp -= cost
        for n in left:
            plan.log.append((i, n.index, plan.phase, n is target))
            mask |= 1 << n.index
            if n.move and n.identity not in plan.ids:
                plan.ids.add(n.move.identity)
                slot = min(range(len(plan.moves)), key=lambda k: plan.moves[k].power)
                if n.move.power > plan.moves[slot].power:
                    plan.moves[slot] = n.move
            if n.passive and _eligible(n.passive, stage, units):
                plan.passives.append(n.passive)
            plan.cap += n.cap
            plan.stat += n.stat
        plan.purchased[i] = mask


def _deck(p_moves: list[_Move], active: tuple[CardVector, ...], stat: float, week: int) -> tuple[float, float]:
    total = sum(c.combat_stat for c in active)
    correction = .2 * (1 + .1 * week)
    raw = [m.power * (2 * stat + total * correction) for m in p_moves]
    raw += [c.own_move.power * (.5 * stat + (total + 3 * c.combat_stat) * correction)
            if c.own_move else 0 for c in active]
    raw.sort()
    n = len(raw)
    misses = sum(v <= 0 for v in raw)
    hands = comb(n, 3)
    useful = 1 - comb(misses, 3) / hands
    best = sum(x * comb(i, 2) for i, x in enumerate(raw)) / hands
    return useful, 3 * (.65 * best + .35 * sum(raw) / n)


def _supported_passives(plan: _Plan, active: tuple[CardVector, ...]) -> float:
    if not any(p.stack_attr for p in plan.passives):
        return sum(p.strength for p in plan.passives)
    producers: dict[str, list[int]] = {}
    for move in (*plan.moves, *(c.own_move for c in active)):
        if move and move.buff_attr and move.buff_turns > 1:
            producers.setdefault(move.buff_attr, []).append(move.buff_turns - 1)
    value = 0.0
    for passive in plan.passives:
        if passive.stack_attr is None:
            value += passive.strength
            continue
        terms = sorted(producers.get(passive.stack_attr, ()), reverse=True)
        needed = passive.stack_count
        if len(terms) >= needed and all(t >= needed - i for i, t in enumerate(terms[:needed])):
            # On previous turns, played effects must overlap. This intentionally
            # discounts availability/reliability instead of counting every known buff.
            overlap = sum(min(5, t) for t in terms[:needed]) / (needed * 5)
            value += passive.strength * (.7 ** needed) * overlap
    return value


def score_team(p: CardVector, active: tuple[CardVector, ...], guest: CardVector, route: RouteBudget) -> TeamScore:
    """Rank a prevalidated four-active and one-guest team; larger is better."""
    if len(active) != 4:
        raise ValueError("expected four active supports")
    cfg = route.growth
    ss = (*active, guest)
    team = (p, *ss)
    stage = frozenset(c.idol for c in (p, *active))
    confirmed_units = len({c.unit for c in (p, *active) if c.unit})
    stage_units = (confirmed_units, confirmed_units + sum(c.unit is None for c in (p, *active)))
    units = Counter(c.unit for c in ss if c.unit)
    options = [(i, choice) for i, c in enumerate(team) for choice in c.purchases]
    options.sort(key=lambda x: (-x[1].priority, team[x[0]].feature.card.card_id, x[1].target.index))
    sp_early, stat_early, mental_early, cap_early, _ = _team_growth(p, ss, route.early, cfg, units, True)
    sp, stat, mental, cap, unit_effect = _team_growth(p, ss, route.final, cfg, units, False)
    plan = _Plan(sp_early, list(p.draws), ids={m.identity for m in p.draws})
    start_cap = float(cfg.starting_caps[route.primary])
    _buy(options, plan, stage, stage_units, stat_early, start_cap + cap_early)
    effective_early = min(stat_early + plan.stat, start_cap + cap_early + plan.cap)
    useful_early, hand_early = _deck(plan.moves, active, effective_early, 22)
    plan.sp += max(0, sp - sp_early)
    plan.phase = 1
    _buy(options, plan, stage, stage_units, stat, start_cap + cap)
    effective = min(stat + plan.stat, start_cap + cap + plan.cap)
    useful, hand = _deck(plan.moves, active, effective, 33)
    passive = _supported_passives(plan, active)
    # Unmodelled effects only break ties (order_key): a new card is not weak because its text is not parsed yet.
    unknown = sum(c.unknown for c in team) - (len(guest.feature.unknowns) - len(guest.feature.guest_unknowns))
    early_power = (.28 * damped(hand_early / 13400, 1) + .09 * useful_early
                   + .08 * damped(mental_early / 290, 1))
    late_power = (.30 * damped(hand * (1 + min(.65, passive)) / 24000, 1.4) + .08 * useful
                  + .17 * damped(mental / 330, 1))
    early_weight = 1.45 if route.goal == "fans" else .8 if route.goal == "win" else 1
    late_weight = .75 if route.goal == "fans" else 1.2 if route.goal == "win" else 1
    value = (early_weight * early_power + late_weight * late_power) * 100
    return TeamScore(value, sp_early, useful_early, passive, unknown, effective, unit_effect,
                     tuple(m.name for m in plan.moves if m.name), sp, useful, start_cap + cap + plan.cap,
                     tuple(plan.log), hand_early, hand, mental)
