"""W.I.N.G. skill-panel (振り返り) SP allocation planner: pure, deterministic, no input, no screen reading.

Rules from the first supervised True End run (unit7, Middle, 2026-10-04) and the user's
tier order of 2026-10-05:

* Before every audition and before W.I.N.G. (semifinal/final) spend all SP; do not hoard. After W.I.N.G. is won,
  spend nothing (the run ends; leftover SP is lost anyway, so there is no reason to touch the panel).
* Tiers, strictly in this order (a lower tier is bought only when no useful higher-tier node is affordable):

  1. ``p_card``: the P card's primary Live skills and the P card's primary cap raises;
  2. ``main_skill``: Live skills of the two main S cards (``source="s_main"``) and Live skills of unknown source
     (legacy behaviour: every Live skill was ranked before caps);
  3. ``cap``: other primary cap raises, valued by their whole path raise while the projection overflows (2026-11-28:
     finish a line to its +100; before, ``min(amount, projected − cap_now)``). The
     projection is the primary stat at the end of the run's growth (``final_stat``, a 40 SP
     Vocal7%UP was bought over a 40 SP Vo cap before an S3 audition because only the audition's zero growth was
     looked at); else the next action's preview; without either the legacy gate applies (``cap − stat <= cap_margin``).
     With ``final_stat`` a passive waits while such a cap is still learnable, and a cap needed only by later growth
     waits while a planned Live target is still unaffordable;
  4. ``other_skill``: Live skills of other S cards (``source="s_other"``);
  5. ``passive``.

  Within a tier, value per SP decides (useful value / total path cost, then lower cost, then id). Useful value is the
  marginal multiplier for Live skills (new − replaced) and the useful cap amount for caps. Per-SP value is never
  compared across tiers: the user's lexicographic order wins (a pure PEP
  conversion would put caps before Live skills, which contradicts both the community and the observed TE runs).
  ``params["tier_order"]`` may reorder the tiers (W.I.N.G. T.E. setting 「SP 加点」, ``TIER_PRESETS``); default = above.
  With ``caps_first_near_cap``, all primary caps share the same urgent priority when the next known growth would
  overflow; buying enough capacity clears that priority. Without a preview the near-cap rule remains the fallback.
  Stage visits have no further growth, so normal cap value is zero there; explicit spend-down remains optional.
* A Live skill with the same known name and complete effect identity as one already acquired costs 0 SP at another
  panel position. That position can open a path without occupying another skill slot, even after the skill is forgotten.
* At most 4 Live skills. A 「+」 skill such as ``DIVE IN!+`` takes its own slot like any other. A full
  set forgets a recovery skill first (the initial メンタルキュアI), then the weakest appeal skill (multiplier × attribute
  weight, ``wing_skill_panel.skill_strength``), and only for a skill stronger by ``forget_margin``.
  When no learnable Live skill beats the weakest held one, no Live skill is planned and the SP goes to caps/passives
  (reason ``live_skills_not_stronger``). The game cannot undo a forget, so the plan lists it explicitly for the
  executor to confirm on screen.

* Lookahead (``future_sp``, 2026-10-10): Live skills follow a run plan over whole
  paths (deep nodes included) within SP now + safe future income; SP beyond what that income covers is kept for
  the plan's targets; nothing is kept at the last chance (W.I.N.G. stage).
* Whole-run plan (2026-11-28, ``params["whole_run_plan"]``, default on): with future income the whole plan (all tiers,
  over SP now + safe income) is made once per session in learning order and only its affordable prefix is bought;
  ``SPPlan.schedule`` holds the full order.
* Cap room: inside the whole-run plan caps go first only while the primary stat is within ``cap_margin``
  of its cap (or the next growth would pass it) and the run still needs them, Live skills otherwise. Within one week
  of the cap SP is not kept for a dearer target: the best cap that can be paid is learnt.

Values (skill multiplier, cap amount, passive score) are inputs read from the panel; nothing here is a verified game
formula.
"""
from __future__ import annotations

import dataclasses
import itertools
import math
from typing import Iterable

ATTRIBUTES = ("Vo", "Da", "Vi")
NODE_KINDS = ("live_skill", "cap_up", "passive")
NODE_SOURCES = ("p_card", "s_main", "s_other", "unknown")
TIERS = ("p_card", "main_skill", "cap", "other_skill", "passive")
LIVE_SKILL_SLOTS = 4
TRADE_REASON = "cap_path_trade"        # step reason: the weakest held Live skill is given up for the cap behind this one

DEFAULT_SP_PARAMS = {
    "cap_margin": 100,          # legacy cap gate without a projection: cap - primary stat <= this
    "cap_week_growth": 60,      # primary stat a good week adds: less room than this to the cap = act now
    # A cap behind a Live skill weaker than the four held ones costs the weakest of them. It is learnt when the raise is
    # worth at least this many times the lost strength (1.5 left 235 SP unspent at the cap); None = such caps stay out of reach.
    "cap_trade_ratio": 1.0,
    # The same Live skill (アピールIV) sits on several cards: learnt once, its other nodes are free. This share of what
    # they would cost is taken off a cap line that learns it, when primary caps lie behind those nodes.
    "shared_skill_saving": 1.0,
    # Four slots full and the cap close: a stronger Live skill that can be paid now goes before the cap line when it adds
    # at least this many times the Live value per SP (2.5x -> 4.5x beats another +50). None = caps always first.
    "skill_over_cap_ratio": 4.0,
    "reserve_sp": 0,            # SP kept back (user rule: spend everything before auditions / W.I.N.G.)
    "allow_offattr_skills": False,   # learn off-attribute Live skills (default: no, they take a slot)
    # User setting 「SP 加点」: the tier order. Default = the user's order (TIERS); "上限优先" puts ``cap``
    # right after ``p_card``. Must be a permutation of TIERS.
    "tier_order": TIERS,
    # P card Live skills are tier 1 whatever their attribute (third demo 2026-10-06: in a Vo run the user learned the
    # P card's Vi 3× skill first; its 「+」 node on the same petal is Vo 4.5×). False = the attribute filter applies.
    # The caller turns it off for a card known to have a primary Live skill (2026-12-31: a Da run spent 140 SP on the
    # same card's Vocal 5.6x): an off-attribute one is then learnt only on the way to something else.
    "p_card_any_attribute": True,
    # Forget rule: the new skill must beat the weakest held one by this relative margin; an off-attribute
    # skill counts with this weight when the stats are unknown (else its stat / the primary stat).
    "forget_margin": 0.10,
    "offattr_weight": 0.5,
    # Imminent primary overflow puts caps first; without a projection use the near-cap fallback.
    "caps_first_near_cap": True,
    # An SR P card's skills are weak; its Live skills rank as other S cards' skills and its caps as
    # ordinary caps (the caller sets this from the P card's rarity).
    "p_card_weak": False,
    # Lookahead (``future_sp`` given, 2026-10-10): share of the estimated future SP income counted as certain when
    # choosing the run's Live-skill targets and the SP to keep for them; Live candidates kept for the subset search.
    "income_safety": 0.7,
    "lookahead_candidates": 10,
    # W.I.N.G. setting 「终局清空 SP」 (leftover SP at the end is fine -> default off). True: at the
    # last chance (``last_chance=True``, before the W.I.N.G. semifinal/final) SP the normal tiers leave is spent down
    # on any learnable node of positive value: caps of every Live stat (primary first, then Vo/Da/Vi, Me last) and
    # passives of any attribute whose condition is not known to fail. The subset that spends the most SP wins.
    "spend_down_last_chance": False,
    "spend_down_candidates": 14,
    # Cap jump (「当前技能够强 优先上限」; goal: pass W.I.N.G. with the least loss, neither overflow nor
    # an audition lost to weak skills). Estimated Live gain: a cap keeps min(raise, overflow) more primary stat for every
    # held skill (raise × Σ held skill strength); a Live skill adds its strength gain × the primary stat (× its tier
    # weight). A cap whose gain per SP is at least this ratio of the best Live option's goes first and may use SP kept
    # for a Live target. The ratio leaves room for the unverified coefficients; None turns the jump off.
    "cap_jump_ratio": 1.5,
    # SP redesign (community guides: P skill > support 2.5x/gold Live skills (1, at most 2) > caps >
    # gold buffs > white buffs; take a cap before the stat reaches it):
    # passives below this value (buff × probability × activations, e.g. Vocal60%UP 20% ×2 = 0.12... per activation)
    # are left out of every plan: bought at the last chance (spend-down), or once the plan has nothing left to save for;
    "passive_min_value": 0.3,
    # the second case; the caller turns it off while a card of the panel is not known (a better node may be behind it).
    "spare_passives": True,
    # 2026-12-31 (a strong P card's passives are worth far more than S cards' nodes): a passive that adds at least
    # this share of appeal per turn is planned by its gain per SP with the Live skills and caps instead of after them.
    "strong_passive": 0.1,
    # the final-stat projection is raised by the W.I.N.G. semifinal/final rewards (+20/+30) and a margin before caps
    # are valued, so a low growth estimate does not drop caps;
    "cap_projection_margin": 100,
    # at most this many support (non-P) Live skills when a new one takes a free slot (a replacement is always allowed);
    # names of the
    # support cards' Live skills (set by the caller) identify the held ones.
    "support_live_max": 2,
    "support_skill_names": (),
    # Learn plan from the team recommender (team_v2 ``learn_plan``, 2026-12-05): ordered entries
    # {"skill_identity", "name", "kind", "target", "week_by", ...}. A matching node (same strict identity, else the
    # same normalised name and kind) is preferred within its tier in plan order; a planned support Live skill counts
    # as a main skill and a planned passive skips ``passive_min_value``. Empty = the planner's own order (default).
    "learn_plan": (),
}
# Weight of a Live-skill gain by tier in the run plan (P card skills first, user order 2026-10-05).
LIVE_TIER_WEIGHT = {"p_card": 2.0, "main_skill": 1.0, "other_skill": 0.6}
TIER_PRESETS = {
    "skills_first": TIERS,
    "caps_first": ("p_card", "cap", "main_skill", "other_skill", "passive"),
}


@dataclasses.dataclass(frozen=True)
class SPNode:
    """One panel node. ``requires`` lists unlearned-or-learned node ids on the adjacency path (inner to outer)."""
    id: str
    kind: str
    cost: int
    value: float = 0.0                 # live_skill: appeal multiplier; cap_up: cap amount; passive: score
    attributes: tuple = ()             # stats the node applies to, e.g. ("Vo",) or ("Vo", "Da"); () = any / none
    learned: bool = False
    available: bool = True             # False: locked by something other than the path (e.g. not yet shown)
    requires: tuple = ()
    upgrades: str | None = None        # legacy base-skill relation; 「+」 still uses its own slot
    source: str = "unknown"            # panel owner: p_card | s_main (the two main S cards) | s_other | unknown
    skill_identity: str | None = None  # complete effect identity; never inferred from multiplier alone
    duplicate_skill: bool = False     # already obtained elsewhere; opens a path without equipping a new skill
    name: str = ""                     # panel title (info bar / catalog), used only to match ``learn_plan``
    on_screen: bool = True             # False: known from the card data only, no tap target in this view yet
    turn_buff: float | None = None     # passive: expected appeal share it adds per turn with this team (None = unread)

    def __post_init__(self) -> None:
        if self.kind not in NODE_KINDS:
            raise ValueError(f"node.kind 必须为 {NODE_KINDS} 之一")
        if type(self.cost) is not int or self.cost < 0:
            raise ValueError("node.cost 必须是非负整数")
        if set(self.attributes) - set(ATTRIBUTES + ("Me",)):
            raise ValueError("node.attributes 只能包含 Vo/Da/Vi/Me")
        if self.source not in NODE_SOURCES:
            raise ValueError(f"node.source 必须为 {NODE_SOURCES} 之一")


@dataclasses.dataclass(frozen=True)
class LiveSkill:
    """A Live skill already held (所持スキル)."""
    id: str
    attribute: str | None
    multiplier: float
    skill_identity: str | None = None


@dataclasses.dataclass(frozen=True)
class SPStep:
    node_id: str
    cost: int
    category: str                       # live_skill | cap_up | passive | path
    forget: str | None = None           # Live skill to forget when learning this one (irreversible)
    reason: str = ""
    tier: str = ""                      # TIERS entry that selected the purchase ("" for path steps)


@dataclasses.dataclass(frozen=True)
class SPPlan:
    steps: tuple
    sp_before: int
    sp_left: int
    skills_after: tuple
    reasons: tuple
    target: tuple = ()                  # lookahead: Live-skill node ids the SP is kept for (not affordable yet)
    reserve: int = 0                    # SP kept back for ``target`` (beyond the expected future income)
    schedule: tuple = ()                # whole-run plan (SPStep, in learning order); ``steps`` is its affordable prefix

    @property
    def spent(self) -> int:
        return self.sp_before - self.sp_left

    def to_dict(self) -> dict:
        return {"steps": [dataclasses.asdict(s) for s in self.steps], "sp_before": self.sp_before,
                "sp_left": self.sp_left, "skills_after": [dataclasses.asdict(s) for s in self.skills_after],
                "reasons": list(self.reasons), "target": list(self.target), "reserve": self.reserve,
                "schedule": [dataclasses.asdict(s) for s in self.schedule]}


def _strength(multiplier: float, attributes, primary: str, stats, params) -> float:
    from agent.core.wing_skill_panel import skill_strength
    return skill_strength({"kind": "live_skill", "multiplier": multiplier, "attributes": attributes}, primary, stats,
                          params.get("offattr_weight", 0.5)) or 0.0


def _forget_choice(skills: list[LiveSkill], new: SPNode, primary: str, stats=None,
                   params: dict | None = None) -> tuple[bool, str | None, float]:
    """(can_learn, skill_to_forget, strength gain) for a new Live skill under the 4-slot limit."""
    params = params or DEFAULT_SP_PARAMS
    new_strength = _strength(new.value, new.attributes, primary, stats, params)
    # wiki よくある質問#Unique_LS: a base skill and its 「+」 can be equipped together, so a
    # 「+」 uses the ordinary four-slot rule -- the same one the forget page executes (_decide_sp_forget).
    if len(skills) < LIVE_SKILL_SLOTS:
        return True, None, new_strength
    # recovery skills (multiplier 0) first, then the weakest appeal skill by strength
    scored = sorted(((0 if s.multiplier == 0 else 1,
                      _strength(s.multiplier, (s.attribute,) if s.attribute else (), primary, stats, params), s.id)
                     for s in skills))
    _, weakest, victim = scored[0]
    if new_strength <= 0 or new_strength <= weakest * (1 + params.get("forget_margin", 0.10)):
        return False, None, 0.0
    return True, victim, new_strength - weakest


def _weakest(skills: list[LiveSkill], new: SPNode, primary: str, stats, params: dict) -> tuple[str, float]:
    """(held skill to forget, strength gain, negative here) for a new Live skill that is weaker than all held ones."""
    strength, victim = min((_strength(s.multiplier, (s.attribute,) if s.attribute else (), primary, stats, params), s.id)
                           for s in skills)
    return victim, _strength(new.value, new.attributes, primary, stats, params) - strength


def learn_plan_ranks(nodes: Iterable[SPNode], plan) -> dict[str, int]:
    """{node id: plan position} for nodes that a recommender learn plan names (targets only)."""
    from agent.core.wing_skill_panel import normalise
    by_identity, by_name = {}, {}
    for rank, entry in enumerate(plan or ()):
        if not isinstance(entry, dict) or entry.get("target") is False:
            continue
        kind = entry.get("kind")
        if entry.get("skill_identity"):
            by_identity.setdefault(str(entry["skill_identity"]), rank)
        if entry.get("name") and kind in NODE_KINDS:
            by_name.setdefault((kind, normalise(str(entry["name"]))), rank)
    out = {}
    for node in nodes:
        rank = by_identity.get(node.skill_identity) if node.skill_identity else None
        if rank is None and node.name:
            rank = by_name.get((node.kind, normalise(node.name)))
        if rank is not None:
            out[node.id] = rank
    return out


def plan_sp(nodes: Iterable[SPNode], *, sp: int | None, primary: str, stat: int | None, cap: int | None,
            skills: Iterable[LiveSkill] = (), wing_won: bool = False, params: dict | None = None,
            projected_stat: int | None = None, stats: dict | None = None,
            future_sp: int | None = None, last_chance: bool = False, final_stat: int | None = None,
            mastered_skills: Iterable[str] = ()) -> SPPlan:
    """Spend ``sp`` on the panel by tier. Unknown SP/stat/cap never guess: an unknown SP stops; an unknown stat or
    cap disables only cap valuation (skills and passives are still planned).

    ``projected_stat``: the primary stat after the action that prompted this session; its overflow makes caps urgent
    (bought before Live skills). ``final_stat``: the primary stat expected when the run's growth ends; a cap is worth
    only the part of its amount that stat would overflow (0 -> not bought). Without ``final_stat`` the next action's
    projection values caps (legacy). ``stats``: Vo/Da/Vi of the idol, used to weigh
    off-attribute Live skills against the primary (unknown -> ``offattr_weight``).

    ``future_sp`` (lookahead, 2026-10-10; None = legacy greedy): SP expected before the last spending chance of the
    run (0 = this is the last one, e.g. before the W.I.N.G. final). The Live skills are then chosen as a **run plan**:
    the subset of at most four Live targets (whole paths, shared path nodes counted once, the 4-slot forget rule
    simulated in order) with the largest tier-weighted strength gain whose cost fits ``sp + income_safety ×
    future_sp``. Only Live skills of that plan are bought; the part of their cost the safe future income will not
    cover is kept back (``SPPlan.reserve``) and caps/passives use only the SP above it -- except cap raises while the
    primary sits within ``cap_margin`` of its cap (lessons would be wasted). With ``future_sp == 0`` nothing is kept.

    ``last_chance`` (the W.I.N.G. semifinal/final hub): with ``params["spend_down_last_chance"]`` the SP left after the
    tiers goes to the spend-down set (see DEFAULT_SP_PARAMS); off by default, the tiers alone decide."""
    params = {**DEFAULT_SP_PARAMS, **(params or {})}
    skills = list(skills)
    if primary not in ATTRIBUTES:
        raise ValueError("primary 必须是 Vo/Da/Vi")
    tier_order = tuple(params["tier_order"])
    if sorted(tier_order) != sorted(TIERS):
        raise ValueError(f"tier_order 必须是 {TIERS} 的一个排列")
    if future_sp is not None and (type(future_sp) is not int or future_sp < 0):
        raise ValueError("future_sp 必须是非负整数")
    if sp is None:
        return SPPlan((), 0, 0, tuple(skills), ("sp_unread",))
    if wing_won:
        return SPPlan((), sp, sp, tuple(skills), ("wing_won_no_spend",))
    nodes = list(nodes)
    by_id = {n.id: n for n in nodes}
    if len(by_id) != len(nodes):
        raise ValueError("node id 重复")
    learned = {n.id for n in by_id.values() if n.learned}
    mastered = set(mastered_skills) | {n.skill_identity for n in nodes if n.skill_identity
                                      and (n.learned or n.duplicate_skill)}
    mastered.update(s.skill_identity for s in skills if s.skill_identity)
    budget = sp - params["reserve_sp"]
    planned_rank = learn_plan_ranks(nodes, params.get("learn_plan"))
    unplanned = len(params.get("learn_plan") or ())       # 0 without a plan: ordering keys stay as before
    steps: list[SPStep] = []
    reasons: list[str] = []
    blocked_live: set = set()
    traded: set = set()                 # weak Live skills learnt only to reach a cap (a stronger one is forgotten)
    cap_now = cap
    lookahead = future_sp is not None
    future_safe = int(math.floor((future_sp or 0) * float(params["income_safety"])))
    reserve, target, pending_cost = 0, (), 0

    def path_of(node: SPNode) -> list[SPNode] | None:
        out = []
        seen, visiting = set(learned), {node.id}

        def visit(rid: str) -> bool:
            if rid in seen:
                return True
            req = by_id.get(rid)
            if rid in visiting or req is None or not req.available:
                return False                                 # unknown, locked or cyclic path: skip
            visiting.add(rid)
            for parent in req.requires:
                if not visit(parent):
                    return False
            visiting.remove(rid)
            seen.add(rid)
            out.append(req)
            return True

        if not all(visit(rid) for rid in node.requires):
            return None
        return out

    def price(node: SPNode, identities: set) -> int:
        if node.kind == "live_skill" and node.skill_identity:
            duplicate = node.skill_identity in identities
            identities.add(node.skill_identity)
            if duplicate:
                return 0
        return node.cost

    def total_cost(node: SPNode) -> int | None:
        path = path_of(node)
        if path is None:
            return None
        seen = set(mastered)
        return sum(price(n, seen) for n in [*path, node])

    def union_cost(targets) -> int:
        ids, seen, cost = set(learned), set(mastered), 0
        for t in sorted(targets, key=lambda n: (tier_order.index(tier_of(n)) if tier_of(n) in tier_order else 99,
                                                -n.value, n.id)):
            for node in [*(path_of(t) or ()), t]:
                if node.id not in ids:
                    cost += price(node, seen)
                    ids.add(node.id)
        return cost

    def tier_of(node: SPNode) -> str | None:
        tier = base_tier(node)
        if tier == "other_skill" and node.id in planned_rank:
            return "main_skill"
        return tier

    def plan_rank(node: SPNode) -> int:
        return planned_rank.get(node.id, unplanned)

    def base_tier(node: SPNode) -> str | None:
        weak_p = node.source == "p_card" and params.get("p_card_weak")
        if node.kind == "live_skill" and weak_p:
            if node.attributes and primary not in node.attributes and not params["allow_offattr_skills"]:
                return None
            return "other_skill"
        if node.kind == "cap_up" and weak_p:
            return "cap" if primary in node.attributes else None
        if node.kind == "live_skill":
            if node.source == "p_card" and params["p_card_any_attribute"]:
                return "p_card"
            if node.attributes and primary not in node.attributes and not params["allow_offattr_skills"]:
                return None
            if node.source == "p_card":
                return "p_card"
            return "other_skill" if node.source == "s_other" else "main_skill"
        if node.kind == "cap_up":
            if primary not in node.attributes:
                return None
            return "p_card" if node.source == "p_card" else "cap"
        return "passive" if (not node.attributes or primary in node.attributes) else None

    def near_cap() -> bool:
        if last_chance or stat is None or cap_now is None:
            return False
        if projected_stat is None:
            return cap_now - stat <= params["cap_margin"]
        return projected_stat > cap_now or stat >= cap_now      # at the cap even when the next action adds nothing

    def cap_short(room: int | None = None) -> bool:
        """The run still grows and the primary stat has less than ``room`` (default ``cap_margin``) or the next growth
        left to its cap."""
        if last_chance or stat is None or cap_now is None or not params.get("caps_first_near_cap", True):
            return False
        horizon = horizon_stat()
        return (max(projected_stat or 0, stat + int(params["cap_margin"] if room is None else room)) > cap_now
                and (horizon is None or horizon > cap_now))

    def horizon_stat() -> int | None:
        """Primary stat the caps are valued against: the run's final projection plus cap_projection_margin, else the
        next action's projection."""
        if final_stat is not None:
            return final_stat + int(params.get("cap_projection_margin") or 0)
        return projected_stat

    support_names = set()
    for name in params.get("support_skill_names") or ():
        from agent.core.wing_skill_panel import normalise
        support_names.add(normalise(str(name)))

    def is_support(held_skill) -> bool:
        node = by_id.get(held_skill.id)
        if node is not None and node.kind == "live_skill":
            return node.source != "p_card"
        if not support_names:
            return False
        from agent.core.wing_skill_panel import normalise
        return normalise(str(held_skill.id)) in support_names

    support_limit = max(int(params.get("support_live_max") or LIVE_SKILL_SLOTS),
                        sum(1 for x in skills if is_support(x)))

    def over_support(held) -> bool:
        return sum(1 for x in held if is_support(x)) > support_limit

    def path_cap_value(node: SPNode) -> float:
        """Cap raise of the whole path (2026-10-14 user: finish a line to its +100 instead of picking +20 nodes; a
        path's own primary caps count too, so a deep +100 is not out-ranked by a lone +25 next to the centre)."""
        if last_chance or stat is None or cap_now is None:
            return 0.0
        total = sum(float(p.value) for p in [*(path_of(node) or ()), node]
                    if p.kind == "cap_up" and primary in (p.attributes or ()))
        horizon = horizon_stat()
        if horizon is not None:
            # 2026-11-28 user: follow a cap line to its +100 end. While the projection still overflows, a path counts
            # with its whole raise (not clamped to the overflow), so the deep +100 out-ranks a few lone +20 nodes per SP.
            return float(total) if horizon > cap_now else 0.0
        return total if near_cap() else 0.0

    def trade_loss(node: SPNode) -> float | None:
        """Strength lost to the Live skills on ``node``'s path that are weaker than the four held (each one learnt makes
        the game forget one of those); None when no such skill is on the path."""
        held, seen, lost, weaker = list(skills), set(mastered), 0.0, False
        for req in path_of(node) or ():
            if req.kind != "live_skill" or (req.skill_identity and req.skill_identity in seen):
                continue
            if req.skill_identity:
                seen.add(req.skill_identity)
            ok, forget, gain = _forget_choice(held, req, primary, stats, params)
            if not ok:
                weaker = True
                forget, gain = _weakest(held, req, primary, stats, params)
            lost -= gain
            if forget:
                held = [s for s in held if s.id != forget]
            held.append(as_skill(req))
        return max(0.0, lost) if weaker else None

    def held_strength() -> float:
        return max(1.0, sum(_strength(x.multiplier, (x.attribute,) if x.attribute else (), primary, stats, params)
                            for x in skills))

    def cap_trade(node: SPNode) -> float | None:
        """Raise of a primary cap whose path costs a held Live skill, when it is worth it (``cap_trade_ratio``)."""
        ratio, horizon = params.get("cap_trade_ratio"), horizon_stat()
        if ratio is None or stat is None or cap_now is None or horizon is None:
            return None
        lost = trade_loss(node)
        raise_ = path_cap_value(node)
        if lost is None or raise_ <= 0:
            return None
        kept = min(raise_, horizon - cap_now)
        return raise_ if kept * held_strength() >= float(ratio) * lost * cap_now else None

    def shared_saving(node: SPNode) -> float:
        """SP that a Live skill on ``node``'s path saves on other cards' cap lines (``shared_skill_saving``)."""
        share, total = float(params.get("shared_skill_saving") or 0), 0.0
        if not share:
            return 0.0
        path = [*(path_of(node) or ()), node]
        for req in path:
            if req.kind != "live_skill" or not req.skill_identity or req.skill_identity in mastered:
                continue
            for other in by_id.values():
                if (other.skill_identity == req.skill_identity and other.id != req.id and other.id not in learned
                        and any(cap.kind == "cap_up" and primary in cap.attributes and cap.available
                                and cap.id not in learned and any(p.id == other.id for p in path_of(cap) or ())
                                for cap in by_id.values())):
                    total += other.cost * share
        return total

    def value_of(node: SPNode) -> tuple[float, str | None] | None:
        """(useful value, skill to forget) or None when the node cannot be learned now."""
        held = list(skills)
        seen = set(mastered)
        for req in path_of(node) or ():
            if req.kind != "live_skill":
                continue
            if req.skill_identity and req.skill_identity in seen:
                continue
            ok, forget, _ = _forget_choice(held, req, primary, stats, params)
            if not ok:
                blocked_live.add(req.id)
                return None
            if forget:
                held = [s for s in held if s.id != forget]
            held.append(as_skill(req))
            if req.skill_identity:
                seen.add(req.skill_identity)
        if node.kind == "live_skill":
            if node.skill_identity and node.skill_identity in seen:
                return 0.0, None
            ok, forget, gain = _forget_choice(held, node, primary, stats, params)
            if not ok:
                blocked_live.add(node.id)
                return None
            # The limit stops a support skill taking a free slot; a replacement (4 held, the weakest forgotten) is
            # always allowed (2026-11-28 live: にゃん 3.5x would forget ボーカルアピール 1.0x and was refused).
            if forget is None and over_support(held + [as_skill(node)]):
                blocked_live.add(node.id)
                return None
            return gain, forget
        if node.kind == "cap_up":
            return path_cap_value(node), None
        # an unread condition counts a third of buff x chance (about one or two of its activations over a Live)
        return (float(node.turn_buff) if node.turn_buff is not None else float(node.value) / 3), None

    def strong_passive(node: SPNode) -> bool:
        return (node.kind == "passive" and node.turn_buff is not None and tier_of(node) is not None
                and node.turn_buff >= float(params["strong_passive"]))

    def passive_rate(node: SPNode) -> float:
        """Estimated Live gain per SP of a passive: its share of what the held skills already do (cf. cap_gain)."""
        cost = total_cost(node)
        if not cost or stat is None:
            return 0.0
        level = max(stat, min(horizon_stat() or stat, cap_now if cap_now is not None else math.inf))
        path = [n for n in path_of(node) or () if strong_passive(n)]
        weight = LIVE_TIER_WEIGHT["p_card" if node.source == "p_card" and not params.get("p_card_weak") else "main_skill"]
        return sum(n.turn_buff for n in [*path, node]) * level * held_strength() * weight / cost

    def passive_first(node: SPNode) -> bool:
        """A strong passive that beats every Live skill and cap payable now per SP."""
        if not strong_passive(node):
            return False
        caps = (cap_gain(c) / (total_cost(c) or 1) for c in by_id.values()
                if c.kind == "cap_up" and c.id not in learned and c.available and tier_of(c) in ("p_card", "cap")
                and total_cost(c) is not None and total_cost(c) <= budget)
        return passive_rate(node) >= max(live_bar, *caps, 0.0)

    def as_skill(node: SPNode) -> LiveSkill:
        return LiveSkill(node.id, node.attributes[0] if len(node.attributes) == 1 else None, node.value, node.skill_identity)

    def simulate(subset) -> tuple | None:
        """(tier-weighted strength gain, P-card gain) of learning ``subset`` (Live skills on the paths included) in tier order;
        None when the 4-slot rule would refuse one of them."""
        held, done, total = list(skills), set(learned), 0.0
        seen = set(mastered)
        p_total = 0.0
        order = sorted(subset, key=lambda n: (tier_order.index(tier_of(n)), -n.value, n.id))
        for t in order:
            weight = LIVE_TIER_WEIGHT[tier_of(t)]
            for node in [p for p in path_of(t) or () if p.kind == "live_skill"] + [t]:
                if node.id in done:
                    continue
                if node.skill_identity and node.skill_identity in seen:
                    done.add(node.id)
                    continue
                ok, forget, gain = _forget_choice(held, node, primary, stats, params)
                if not ok:
                    return None
                if forget is None and over_support(held + [as_skill(node)]):
                    return None
                if forget:
                    held = [s for s in held if s.id != forget]
                held.append(as_skill(node))
                done.add(node.id)
                if node.skill_identity:
                    seen.add(node.skill_identity)
                total += gain * weight
                if tier_of(t) == "p_card":
                    p_total += gain
        return total, p_total

    def live_plan(limit: int) -> list[SPNode]:
        """Best Live-skill target set within ``limit`` SP (empty when no Live skill adds strength)."""
        cands = []
        for node in by_id.values():
            if node.kind != "live_skill" or node.id in learned or not node.available:
                continue
            tier = tier_of(node)
            cost = total_cost(node)
            if tier not in LIVE_TIER_WEIGHT or cost is None or cost > limit:
                continue
            sim = simulate([node])
            gain = None if sim is None else sim[0]
            if gain is None or gain <= 0:
                blocked_live.add(node.id)
                continue
            # Pruning must preserve the user's tier order too: a cheap P skill must not disappear just because
            # enough S-card targets have a higher weighted gain.
            cands.append((tier_order.index(tier), plan_rank(node), -gain, cost, node.id, node))
        cands = [c[5] for c in sorted(cands)[:int(params["lookahead_candidates"])]]
        best, best_key = [], (0.0, 0.0, 0)
        for size in range(1, min(LIVE_SKILL_SLOTS, len(cands)) + 1):
            for subset in itertools.combinations(cands, size):
                cost = union_cost(subset)
                if cost > limit:
                    continue
                sim = simulate(subset)
                if sim is None:
                    continue
                key = (round(sim[1], 6), round(sim[0], 6), -cost)     # P card skills first (user order)
                if key > best_key:
                    best, best_key = list(subset), key
        return best

    def cap_gain(node: SPNode) -> float:
        """Estimated Live gain of a primary cap path: the stat it keeps from overflowing × the held skills' strength."""
        if last_chance or stat is None or cap_now is None:
            return 0.0
        horizon = horizon_stat()
        if horizon is None:
            return 0.0
        raise_ = sum(float(p.value) for p in [*(path_of(node) or ()), node]
                     if p.kind == "cap_up" and primary in (p.attributes or ()))
        held = sum(_strength(x.multiplier, (x.attribute,) if x.attribute else (), primary, stats, params) for x in skills)
        return min(raise_, max(0, horizon - cap_now)) * max(held, 1.0)

    def best_live_per_sp(limit: int) -> float:
        """Best estimated Live gain per SP among learnable Live skills within ``limit`` (tier-weighted)."""
        if stat is None:
            return 0.0
        horizon = final_stat if final_stat is not None else (projected_stat if projected_stat is not None else stat)
        level = min(horizon, cap_now) if cap_now is not None else horizon
        best = 0.0
        for node in by_id.values():
            if node.kind != "live_skill" or node.id in learned or not node.available:
                continue
            tier, cost = tier_of(node), total_cost(node)
            if tier not in LIVE_TIER_WEIGHT or cost is None or cost > limit or cost <= 0:
                continue
            valued = value_of(node)
            if valued is not None and valued[0] > 0:
                best = max(best, valued[0] * level * LIVE_TIER_WEIGHT[tier] / cost)
        return best

    def skill_over_cap(cap: SPNode) -> SPNode | None:
        """Payable Live skill worth clearly more per SP than the primary cap ``cap`` (``skill_over_cap_ratio``)."""
        ratio = params.get("skill_over_cap_ratio")
        if ratio is None or stat is None or cap_now is None or len(skills) < LIVE_SKILL_SLOTS:
            return None
        level = min(horizon_stat() or stat, cap_now)
        bar = float(ratio) * cap_gain(cap) / max(1, total_cost(cap) or 1)
        best, best_rate = None, 0.0
        for node in by_id.values():
            tier = tier_of(node) if node.kind == "live_skill" and node.id not in learned and node.available else None
            if tier not in LIVE_TIER_WEIGHT or tier_order.index("cap") < tier_order.index(tier):    # 「上限优先」
                continue
            cost = total_cost(node)
            if not cost or cost > budget:
                continue
            valued = value_of(node)
            rate = 0.0 if valued is None else valued[0] * level / cost
            if rate > best_rate and rate >= bar:
                best, best_rate = node, rate
        return best

    def cap_jumps(node: SPNode) -> bool:
        ratio = params.get("cap_jump_ratio")
        if ratio is None or node.kind != "cap_up" or tier_of(node) not in ("p_card", "cap"):
            return False
        cost = total_cost(node)
        gain = cap_gain(node)
        if not cost or gain <= 0:
            return False
        return gain / cost >= float(ratio) * live_bar

    live_bar = 0.0

    def candidates(tier: str, planned: set) -> list[tuple]:
        out = []
        for node in by_id.values():
            if node.id in learned or not node.available or tier_of(node) != tier:
                continue
            cost = total_cost(node)
            if cost is None or cost > budget:
                continue
            if lookahead:
                if node.kind == "live_skill" and node.id not in planned:
                    continue
                # Ordinary caps/passives respect the Live reserve; imminent overflow may use it.
                urgent = (node.kind == "cap_up" and params.get("caps_first_near_cap", True) and near_cap()) \
                    or cap_jumps(node) or passive_first(node)
                if node.kind != "live_skill" and cost > budget - reserve and not urgent:
                    continue
                # A cap needed only by later growth waits for a pending Live target (user order: skills > caps).
                if node.kind == "cap_up" and not urgent and cost > budget - pending_cost:
                    continue
            if node.kind == "passive" and not passive_first(node) and caps_needed():
                continue
            if (node.kind == "passive" and not strong_passive(node) and not last_chance and (future_sp or params.get("_run_plan_inner"))
                    and float(node.value) < float(params.get("passive_min_value") or 0)
                    and node.id not in planned_rank):
                continue
            valued = value_of(node)
            if valued is None or valued[0] <= 0:
                continue
            worth = max(cost - shared_saving(node), cost / 4) if node.kind == "cap_up" else cost
            per_sp = valued[0] / worth if worth else math.inf
            out.append((-per_sp, cost, node.id, node, valued[1]))
        return sorted(out, key=lambda c: c[:3])

    def caps_needed() -> bool:
        """With ``final_stat``: a learnable primary cap the run's growth still needs (passives wait for it, user
        2026-10-25). Its cost does not matter: the SP is kept for it rather than spent on a passive."""
        if final_stat is None:
            return False
        for node in by_id.values():
            if (node.kind == "cap_up" and node.id not in learned and node.available
                    and tier_of(node) in ("p_card", "cap") and total_cost(node) is not None):
                valued = value_of(node)
                if valued is not None and valued[0] > 0:
                    return True
        return False

    def spend_down_rank(node: SPNode) -> int | None:
        """Spend-down priority (lower first) or None: caps of a Live stat (primary, Vo/Da/Vi, Me), then passives."""
        if node.kind == "cap_up" and node.value > 0:
            attrs = node.attributes or ()
            if primary in attrs:
                return 0
            if any(a in ATTRIBUTES for a in attrs):
                return 1
            if "Me" in attrs:
                return 2
            return None
        if node.kind == "passive" and node.value > 0:
            return 3
        return None

    def spend_down(limit: int) -> list[SPNode]:
        """Subset of spend-down nodes (whole paths, shared nodes once) spending the most SP within ``limit``; ties ->
        better priority sum, then fewer nodes. Returned in priority order (paths are bought with their node)."""
        cands = []
        for node in by_id.values():
            if node.id in learned or not node.available:
                continue
            rank = spend_down_rank(node)
            cost = total_cost(node)
            if rank is None or cost is None or cost > limit:
                continue
            if any(p.kind == "live_skill" for p in path_of(node) or ()):
                continue                                  # never learn a Live skill as a side effect
            cands.append((rank, cost, node.id, node))
        cands = [c[3] for c in sorted(cands)[:int(params["spend_down_candidates"])]]
        best, best_key = [], (0, 0, 0)
        for size in range(1, len(cands) + 1):
            for subset in itertools.combinations(cands, size):
                cost = union_cost(subset)
                if cost > limit:
                    continue
                key = (cost, -sum(spend_down_rank(n) + 1 for n in subset), -size)
                if key > best_key:
                    best, best_key = list(subset), key
            if size >= 6:
                break                                     # bounded search (a session learns at most 12 nodes)
        return sorted(best, key=lambda n: (spend_down_rank(n), n.id))

    def learn_skill(node: SPNode) -> str | None:
        nonlocal skills
        if node.skill_identity and node.skill_identity in mastered:
            return None
        ok, forget, _ = _forget_choice(skills, node, primary, stats, params)
        if not ok:
            forget, _ = _weakest(skills, node, primary, stats, params)
            traded.add(node.id)
        if forget:
            skills = [s for s in skills if s.id != forget]
        skills.append(as_skill(node))
        if node.skill_identity:
            mastered.add(node.skill_identity)
        return forget

    def buy(node: SPNode, tier: str) -> None:
        nonlocal budget, cap_now
        for req in path_of(node) or []:
            cost = price(req, set(mastered))
            req_forget = learn_skill(req) if req.kind == "live_skill" else None
            steps.append(SPStep(req.id, cost, "path", forget=req_forget,
                                reason=TRADE_REASON if req.id in traded else f"path_to_{node.id}"))
            learned.add(req.id)
            budget -= cost
            if req.kind == "cap_up" and primary in req.attributes and cap_now is not None:
                cap_now += int(req.value)
        cost = price(node, set(mastered))
        forget = learn_skill(node) if node.kind == "live_skill" else None     # after the path's own skills
        steps.append(SPStep(node.id, cost, node.kind, forget, f"{tier}_value_{node.value:g}", tier))
        learned.add(node.id)
        budget -= cost
        if node.kind == "cap_up" and cap_now is not None and primary in node.attributes:
            cap_now += int(node.value)

    if lookahead and future_safe > 0 and not last_chance and params.get("whole_run_plan", True):
        # Whole-run plan: one plan over SP now + safe future income, learnt in its own order;
        # this session buys the prefix it can afford and keeps the rest, so later sessions continue the same line
        # instead of re-deciding (the cap line that stopped at 40 SP).
        full = plan_sp(nodes, sp=sp + future_safe, primary=primary, stat=stat, cap=cap, skills=skills,
                       params={**params, "whole_run_plan": False, "_run_plan_inner": True},
                       projected_stat=projected_stat, stats=stats,
                       future_sp=0, final_stat=final_stat, mastered_skills=set(mastered))
        # A target is bought whole with its path (SP is kept for it rather than spent on half of the way). Order inside
        # the plan (2026-12-31 live: Vo 1064/1064 with 121 SP and nothing bought, because the plan's first target cost
        # more; and caps for the whole run bought weeks before a 5x skill): a cap is worth nothing until the stat gets
        # there and a lesson at the cap is lost, so caps go first only while the primary stat is within ``cap_margin``
        # of its cap, Live skills otherwise.
        scheduled = {st.node_id: i for i, st in enumerate(full.steps)}
        filled = spared = False
        while True:
            pending = [st for st in full.steps if st.category != "path" and st.node_id not in learned]
            pending.sort(key=lambda st: (st.category != "live_skill" and not strong_passive(by_id[st.node_id]),
                                         st.category == "live_skill"
                                         and not by_id[st.node_id].on_screen, scheduled[st.node_id]))
            node = next((by_id[st.node_id] for st in pending if value_of(by_id[st.node_id]) is not None), None)
            cost = None if node is None else total_cost(node) or 0
            if cap_short():
                caps = []
                for cand in by_id.values():
                    if (cand.kind != "cap_up" or primary not in cand.attributes or cand.id in learned
                            or not cand.available):
                        continue
                    price_, valued = total_cost(cand), value_of(cand)
                    if price_ is None or price_ > budget + future_safe:
                        continue
                    if valued is None:                       # behind a Live skill weaker than the held four
                        valued = (cap_trade(cand), None)
                    if not valued[0] or valued[0] <= 0:
                        continue
                    worth = max(price_ - shared_saving(cand), price_ / 4)
                    caps.append((cand.id not in scheduled, -valued[0] / worth if worth else -math.inf, price_, cand.id))
                payable = [c for c in caps if c[2] <= budget]
                stronger = skill_over_cap(by_id[min(payable or caps)[3]]) if caps else None
                # Both payable: the cap first loses nothing, the skill follows in the next round.
                if stronger is not None and not (payable and min(payable)[2] + total_cost(stronger) <= budget):
                    buy(stronger, tier_of(stronger))
                    continue
                if payable and (min(caps) == min(payable) or cap_short(params["cap_week_growth"])):
                    # one week from overflowing: the best cap that can be paid now; else the best one of the plan
                    best = min(payable)
                    # Before an action that does not reach the cap, a Live skill that leaves the cap payable goes first.
                    overflows = (stat >= cap_now or projected_stat > cap_now if projected_stat is not None
                                 else cap_short(params["cap_week_growth"]))
                    if (overflows or node is None or cost + best[2] > budget
                            or node.kind != "live_skill" and not strong_passive(node)):
                        buy(by_id[best[3]], "cap")
                        filled = True
                        continue
                elif caps:
                    break
            if node is None and not pending and params.get("spare_passives", True):
                # 2026-12-31 live: the P card and every useful cap learned, 47 SP and seven weeks left, nothing bought. With
                # nothing left to save for, a small passive serves every audition from now on instead of only the last.
                spare = [(-float(n.turn_buff if n.turn_buff is not None else n.value / 3) / (total_cost(n) or 1),
                          total_cost(n), n.id) for n in by_id.values()
                         if n.kind == "passive" and n.id not in learned and n.available and tier_of(n) is not None
                         and total_cost(n) is not None and total_cost(n) <= budget and value_of(n) and value_of(n)[0] > 0]
                if spare:
                    buy(by_id[min(spare)[2]], "passive")
                    spared = True
                    continue
            if node is None or cost > budget:
                break
            buy(node, tier_of(node) or node.kind)
        # The SP left is kept for the plan's next items (SP spent on cheap filler never reaches the
        # 50 SP caps and gold skills). Only the last chance spends without a plan.
        rest = [st for st in full.steps if st.node_id not in learned]
        target = tuple(sorted(st.node_id for st in rest if st.category == "live_skill"))
        reasons = (["whole_run_plan"] + (["cap_room"] if filled else [])
                   + (["spare_passives"] if spared else []) + (["reserve_for_plan"] if rest else [])
                   + ([] if steps else ["nothing_affordable"]))
        return SPPlan(tuple(steps), sp, budget + params["reserve_sp"], tuple(skills), tuple(reasons), target,
                      budget if rest else 0, tuple(full.steps))

    while True:
        planned: set = set()
        live_bar = best_live_per_sp(budget + future_safe)
        if lookahead:
            plan_set = live_plan(budget + future_safe)
            planned = {n.id for n in plan_set}
            pending = [n for n in plan_set if (total_cost(n) or 0) > budget]
            pending_cost = union_cost(pending) if pending else 0
            reserve = min(budget, max(0, pending_cost - future_safe))
            target = tuple(sorted(n.id for n in pending))
        # One choice entry for caps and Live skills, including lookahead targets. An imminent overflow
        # may use the reserved budget; after enough cap is bought it no longer overrides the normal tiers.
        options = []
        for tier in tier_order:
            for per_sp, cost, nid, node, forget in candidates(tier, planned):
                urgent = node.kind == "cap_up" and params.get("caps_first_near_cap", True) and near_cap()
                if passive_first(node):
                    options.append(((0, -2, 0, -passive_rate(node), cost, nid), node, tier))
                    continue
                if cap_jumps(node):
                    options.append(((0, -1, plan_rank(node), per_sp, cost, nid), node, tier))
                    continue
                within = -node.value if lookahead and node.kind == "live_skill" else per_sp
                options.append(((0 if urgent else 1, 0 if urgent else tier_order.index(tier), plan_rank(node), within,
                                 cost, nid), node, tier))
        if not options:
            break
        _, best, tier = min(options, key=lambda v: v[0])
        buy(best, tier)

    if last_chance and params.get("spend_down_last_chance") and budget > 0:
        for node in spend_down(budget):
            buy(node, "spend_down")
        if any(st.tier == "spend_down" for st in steps):
            reasons.append("spend_down_last_chance")

    if stat is None or cap is None:
        reasons.append("cap_rule_disabled_stat_or_cap_unread")
    if blocked_live and not any(st.category == "live_skill" for st in steps) and not target:
        reasons.append("live_skills_not_stronger")
    if target:
        reasons.append("reserve_for_live_target")
    if not steps:
        reasons.append("nothing_affordable")
    return SPPlan(tuple(steps), sp, budget + params["reserve_sp"], tuple(skills), tuple(reasons) or ("ok",),
                  target, reserve)
