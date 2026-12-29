"""283 Stage advice: one pure function shared by the read-only assistant and the later full-auto run.

``advise(state, session)`` takes the worker's protocol ``state`` (screen + battle readings) and the session dict
(agent/core/stage283_session.py) and returns the protocol ``advice`` or None. No I/O, no input. The score comes from
agent/core/stage283_score.py with the session insights mapped through assets/stage283/effects.json; insights the
catalogue cannot estimate are listed in ``unmodelled`` instead of being guessed.
"""
from __future__ import annotations

import random
import re
from dataclasses import replace
from decimal import Decimal
from functools import lru_cache
from itertools import permutations

from agent.core import stage283_effects as effects
from agent.core import stage283_roles as roles
from agent.core import stage283_score as score
from agent.core import stage283_stage_effects as stage_effects
from agent.core import stage283_support_skills as skills

BATTLE_SCREENS = ("battle_lesson", "battle_stage")
ZONE_COST = 200
ZONE_SHARE = {"safe": Decimal(1), "balanced": Decimal("0.3"), "bold": Decimal("0.2")}   # play / remaining goal
ZONE_FACTOR = Decimal("1.5")
# 目标档位 / 风格 / 牌型偏好 and,
# shared with the full-auto run.
GOALS, STYLES = ("success", "great"), ("safe", "balanced", "bold")
ROLE_TARGETS = roles.ROLE_TARGETS
DEFAULT_STRATEGY = {"goal": "great", "style": "balanced", "role_target": "auto"}


def strategy_of(raw) -> dict:
    """A valid {goal, style, role_target}; unknown or missing values take the defaults."""
    raw = raw if isinstance(raw, dict) else {}
    return {"goal": raw.get("goal") if raw.get("goal") in GOALS else DEFAULT_STRATEGY["goal"],
            "style": raw.get("style") if raw.get("style") in STYLES else DEFAULT_STRATEGY["style"],
            "role_target": roles.role_target_of(raw.get("role_target"), default=DEFAULT_STRATEGY["role_target"])}


def judge_outlook(battle: dict, session: dict) -> list[dict]:
    """The judges of this and the remaining stage turns, [{turn, attr, value, known}] (value = estimated multiplier).

    Rules (wiki 283ステージ): T1 / T3 judge the season's 1st / 2nd lesson genre, T2 / T4 are random, T5 judges the
    highest base stat. The multiplier is that stat // 100, so values seen this run (stats only grow) stand for the
    genre; T2 / T4 use the mean of the known values, T5 the largest. An effect that scores the Vo/Da/Vi average
    makes every turn alike. Unknown estimates fall back to the current multiplier."""
    turn, left = battle.get("turn"), battle.get("confirm_left")
    current = (battle.get("multiplier") or {})
    cur_attr, cur_value = current.get("attr"), current.get("value")
    if not isinstance(turn, int) or not isinstance(left, int) or left < 1 or cur_value is None:
        return []
    values = dict(session.get("multipliers") or {})
    if cur_attr:
        values[cur_attr] = cur_value
    season = session.get("season")
    lessons = [attr for key, attr in sorted(((k, v) for k, v in (session.get("lessons") or {}).items()
                                             if k.split("-")[0] == str(season)), key=lambda kv: int(kv[0].split("-")[1]))]
    average = "平均" in ((session.get("stage_rules") or {}).get("effect_text") or "")
    out = [{"turn": turn, "attr": cur_attr, "value": cur_value, "known": True}]
    for t in range(turn + 1, turn + left):
        attr, value = None, None
        if not average:
            if t == 5 and values:
                attr = max(values, key=values.get)
                value = values[attr]
            elif t in (1, 3) and len(lessons) > (t - 1) // 2:
                attr = lessons[(t - 1) // 2]
                value = values.get(attr)
            elif t in (2, 4) and values:
                value = round(sum(values.values()) / len(values), 1)
        known = value is not None and attr is not None
        out.append({"turn": t, "attr": attr, "value": value if value is not None else cur_value, "known": known})
    return out


def _goal_gap(gap, tier, nxt, goal: str):
    """Points still needed for the chosen goal tier: 0 once it is reached, the success gap plus the great margin while
    aiming for 大成功 from below 成功."""
    if gap is None:
        return None
    if goal == "success":
        return 0 if tier == "great" else gap
    if tier == "success" and nxt is not None:
        return gap + nxt[1]
    return gap


def _card(card: dict) -> tuple[score.Card, list[str]]:
    """Scorer card from a protocol hand entry; marks without a usable value are returned as unmodelled."""
    marks = card.get("marks", ())
    kwargs, unmodelled = {}, []
    for mark in marks:
        if mark == "w":
            kwargs["wild"] = True
        elif mark == "r":
            kwargs["retrigger"] = True
        elif mark == "x":
            kwargs["debuffed"] = True
        elif mark.startswith("+t") and mark[2:].isdigit():
            kwargs["bonus_technique"] = int(mark[2:])
        elif mark.startswith("+s") and mark[2:]:
            kwargs["bonus_sense"] = Decimal(mark[2:])
        elif mark.startswith("d") and mark[1:].isdigit():
            kwargs["second_rank"] = int(mark[1:])
        else:
            unmodelled.append(mark)
    return score.Card(card["position"], card["rank"], blocked=not card.get("selectable", True), **kwargs), unmodelled


def _cards(hand, effect: stage_effects.StageEffect = stage_effects.NONE,
           turn: int | None = None) -> tuple[tuple[score.Card, ...], list[str]]:
    pairs = [_card(card) for card in hand]
    return tuple(effect.card(card, turn) for card, _ in pairs), sorted({mark for _, marks in pairs for mark in marks})


def _goal(battle: dict):
    """(points still needed for the next tier, that tier, the tier after it and its extra points)."""
    target = battle.get("target") or {}
    tier, gap = target.get("tier"), target.get("gap")
    success, great, current = target.get("success"), target.get("great"), target.get("current")
    if gap is None and current is not None:
        goal = {"success": success, "great": great}.get(tier)
        gap = None if goal is None else max(0, goal - current)
    nxt = None
    if tier == "success" and great is not None and success is not None:
        nxt = ("great", great - success)
    return gap, tier, nxt


def score_delta(before: dict, after: dict) -> int | None:
    """Compare adjacent confirmed turns only. Remaining points reset when the target tier changes."""
    if any(after.get(t) is not None and before.get(t) is not None and before[t] != after[t]
           for t in ("success", "great")):
        return None
    old, new = before.get("current"), after.get("current")
    if type(old) is int and type(new) is int:
        return new - old if new >= old else None
    start, end = before.get("tier"), after.get("tier")
    if not start or not end or any(type(t.get("gap")) is not int for t in (before, after)):
        return None
    change = before["gap"] - after["gap"]
    if start != end:
        if (start, end) != ("success", "great"):
            return None
        success, great = before.get("success"), before.get("great")
        if type(success) is not int or type(great) is not int or success >= great:
            return None
        change += great - success
    return change if change >= 0 else None


def _rules(state: dict, session: dict, multiplier: Decimal, *, disabled_index=None):
    battle = state["battle"]
    names = [name for name in session.get("insights") or [] if name]
    unknown = sum(1 for name in session.get("insights") or [] if not name)
    count = session.get("insight_count")
    if count is not None and count > len(session.get("insights") or []):
        unknown += count - len(session.get("insights") or [])
    if count is not None and len(names) > count:
        # A count drop with no known forgotten slot cannot tell us which effects survived.
        names, unknown = [], count
    confirm_min, confirm_max = 1, 5
    if state["screen"] == "battle_stage":
        rules = session.get("stage_rules") or {}
        if rules.get("confirm_exact"):
            confirm_min = confirm_max = rules["confirm_exact"]
        elif rules.get("confirm_max"):
            confirm_max = rules["confirm_max"]
    rank_sum = None
    forced_slots: tuple[int, ...] = ()
    same_rank_linked = False
    if state["screen"] == "battle_stage":
        effect_text = str((session.get("stage_rules") or {}).get("effect_text") or "")
        found = RANK_SUM.search(effect_text)
        rank_sum = int(found.group(1)) if found else None
        forced_slots = _forced_slots(battle, effect_text)
        same_rank_linked = is_rank_linked(effect_text) or bool(battle.get("linked_rank"))
    deck = session.get("deck") or {}
    if deck.get("added") or deck.get("deleted"):
        battle = dict(battle)
        battle.setdefault("library_shortfall", max(0, deck.get("deleted", 0) - len(deck.get("added") or ())))
        # Eight observed bonuses suffice. Below that, unobserved bonuses may still trigger the effect.
        if deck.get("bonus_cards", 0) >= 8:
            battle.setdefault("library_cards_with_bonus", deck["bonus_cards"])
    options, unmodelled = effects.rule_options(names, confirm_max=confirm_max, disabled_index=disabled_index,
                                               changes_left=battle.get("change_left"),
                                               confirm_left=battle.get("confirm_left"),
                                               owned_count=count, battle=battle, strict=False)
    if options["confirm_max"] < confirm_min:
        confirm_min = options["confirm_max"]
        unmodelled.append("confirm_min_impossible")
    unmodelled += ["?"] * unknown
    rules = score.Rules(confirm_min=confirm_min, stage_multiplier=multiplier, rank_sum_max=rank_sum,
                        forced_slots=forced_slots, same_rank_linked=same_rank_linked, **options)
    return skills.apply_armed(rules, battle), unmodelled


RANK_SUM = re.compile(r"合計ランクが([0-9]+)以下")   # live 2026-12-20 S2 stage
FORCED_RANDOM = "強制的に選ばれる"
FORCED_SAME_RANK = "同ランクのフォトカードが強制的に"


def is_rank_linked(effect: str) -> bool:
    return "同ランク" in effect and "強制" in effect


INSIGHT_DISABLE = "心得の効果が無効になる"
OFF_ATTR_RATIO = Decimal("0.55")   # dump junk & save changes when cur_mul <= 0.55 * peak future mul


def forced_key(battle: dict, session: dict) -> tuple:
    return (session.get("season"), session.get("week"), battle.get("turn"), battle.get("confirm_left"),
            battle.get("change_left"))


def hand_key(screen, battle: dict, session: dict) -> list:
    """Slots survive raising/lowering, but not replacement, a new stage or a new deal."""
    return [screen, *forced_key(battle, session), len(battle.get("hand") or ())]


def expand_linked(hand, chosen):
    ranks = {hand[i].get("rank") for i in chosen} - {None}
    return chosen | {i for i, c in enumerate(hand) if c.get("selectable", True) and c.get("rank") in ranks}


def selection_problem(state, kind, chosen, *, linked=False, forced=()):
    """Check the final zero-based selection, including any automatic raises, before input."""
    battle = state["battle"]
    hand = battle["hand"]
    rules, _ = _rules(state, state.get("session") or {}, Decimal(1))
    if not chosen or any(type(i) is not int or not 0 <= i < len(hand) for i in chosen):
        return "incomplete"
    if len(chosen) > (CHANGE_MAX if kind == "change" else rules.confirm_max):
        return "too_many_cards"
    if not set(forced).union(s - 1 for s in rules.forced_slots) <= chosen:
        return "forced_selection"
    if any(not hand[i].get("selectable", True) and not hand[i].get("selected") for i in chosen):
        return "blocked_card"
    if (linked or rules.same_rank_linked) and expand_linked(hand, chosen) != chosen:
        return "linked_selection"
    if kind == "play" and rules.rank_sum_max is not None:
        ranks = [hand[i].get("rank") for i in chosen]
        if any(r is None for r in ranks) or sum(ranks) > rules.rank_sum_max:
            return "rank_sum"
    return None


def no_legal_play(state):
    """Separate a proven hard conflict from a transient missing recommendation."""
    battle, session = state["battle"], state.get("session") or {}
    hand = battle["hand"]
    if battle.get("change_left") != 0 or not hand or any(c.get("rank") is None for c in hand):
        return False
    rules, _ = _rules(state, session, Decimal(1))
    # Additional cards can only increase the sum/count. Test the smallest possible groups.
    required = {s - 1 for s in rules.forced_slots}
    groups = [required] if required else [{i} for i, c in enumerate(hand) if c.get("selectable", True)]
    return bool(groups) and all(selection_problem(state, "play", expand_linked(hand, g) if rules.same_rank_linked else g)
                                for g in groups)


def _forced_slots(battle: dict, effect_text: str) -> tuple[int, ...]:
    if FORCED_RANDOM not in effect_text:
        return ()
    explicit = battle.get("forced_cards")
    if isinstance(explicit, (list, tuple)):
        return tuple(sorted({i + 1 for i in explicit if isinstance(i, int) and 0 <= i < len(battle.get("hand") or ())}))
    return ()


class RoleHistory:
    """Current battle only. Confirm an observed selection by an adjacent turn and a positive score delta."""

    def __init__(self):
        self.key = None
        self.turn = 0
        self.earned = set()
        self.pending = {}
        self.mental_damage = 0
        self.prev_mental = None

    def observe(self, screen, battle, session):
        locked = ROLE_LOCK in str((session.get("stage_rules") or {}).get("effect_text") or "")
        insights = session.get("insights") or ()
        want_roles = locked or "アンコール" in insights
        want_damage = "くじけない気持ち" in insights
        if screen in ("formation", "week_board", "jishuren", "entry", "result") or (not want_roles and not want_damage):
            self.key = None
            self.mental_damage = 0
            self.prev_mental = None
            return
        if screen not in BATTLE_SCREENS or not battle:
            return
        turn, left = battle.get("turn"), battle.get("confirm_left")
        if not isinstance(turn, int) or not isinstance(left, int):
            return
        key = screen, session.get("season"), session.get("week"), turn + left
        if self.key != key or turn < self.turn:
            self.earned.clear()
            self.pending.clear()
            self.mental_damage = 0
            self.prev_mental = None
        self.key, self.turn = key, turn
        mental = battle.get("mental")
        if isinstance(mental, int):
            if turn == 1 and self.prev_mental is None:
                self.mental_damage = 0
                self.prev_mental = mental
            elif self.prev_mental is not None:
                if mental < self.prev_mental:
                    self.mental_damage += self.prev_mental - mental
                self.prev_mental = mental
        if want_damage and self.prev_mental is not None:
            battle["segment_mental_damage"] = self.mental_damage
        if not want_roles:
            return
        target = battle.get("target") or {}
        # 「このステージでは[ストレート]しか得点されません」 names the locked role; no earlier turn has to be seen.
        if locked and screen == "battle_stage" and battle.get("locked_role"):
            self.earned = {battle["locked_role"]}
        previous = self.pending.get(turn - 1)
        if previous:
            role, before = previous
            if score_delta(before, target):
                self.earned.add(role)
                self.pending.pop(turn - 1)
        if self.earned or turn == 1:
            battle["scored_roles"] = sorted(self.earned)
        if locked and screen == "battle_stage" and len(self.earned) == 1:
            session["stage_roles"] = sorted(self.earned)
        hand = battle.get("hand")
        if not hand:
            return
        self.pending.pop(turn, None)
        slots = tuple(i for i, c in enumerate(hand, 1) if c.get("selected"))
        if not slots or any(c.get("hidden") for c in hand):
            return
        rules, _ = _rules({"screen": screen, "battle": battle}, session, Decimal(1))
        cards, _ = _cards(hand, stage_effects.of_session(screen, session), turn)
        play = score.score_selection(cards, slots, rules) if rules else None
        if play:
            self.pending[turn] = play.role, dict(target)


def _play_dict(play: score.Play, hand) -> dict:
    return {"cards": [slot - 1 for slot in play.selected], "role": play.role,
            "expected": int(play.points.to_integral_value())}


ROLE_RANK = {role: rank for rank, role in enumerate(score.ROLE_PRIORITY)}
# How much a later stage confirm is expected to repeat this one's points (lower = change cards more readily).
FUTURE_DISCOUNT = {"safe": Decimal("0.9"), "balanced": Decimal("0.8"), "bold": Decimal("0.65")}
HAND_DRAW_MAX = 8          # a larger stage hand has no draws (S3 stage: 20 cards for 5 confirms)
HAND_BONUS_MAX = 2         # 心得 such as 自慢の引き出し (初期手札+1) keep a drawing hand at 9-10 (live 2026-12-20)
NO_DRAW_TEXT = ("引くことはできない", "20枚")


def no_draw(hand_len: int, effect_text) -> bool:
    """A stage hand that is never refilled: the 20-card stage effect, or more cards than any 心得 bonus explains."""
    text = str(effect_text or "")
    return any(word in text for word in NO_DRAW_TEXT) or hand_len > HAND_DRAW_MAX + HAND_BONUS_MAX
NO_DRAW_CANDIDATES = 6


def _plan_no_draw(cards, rules, weights, plays, state, session):
    """Try disjoint partitions, then schedule their confirms against the judge multipliers.

    Build the full-hand ranking once. With no retained-card or exact-count constraint the first
    disjoint scoring set is also the greedy answer for a smaller hand. Re-score each proposed
    order on the actual remaining hand, including Encore, retained cards and last-turn effects.
    """
    battle = state["battle"]
    dynamic = any(e.per_retained_ranks or e.per_lowest_retained or e.retained_positions for e in rules.turn_effects)
    pool = tuple(range(1, len(cards) + 1))
    partitions, cache, best = set(), {}, None
    names = session.get("insights") or ()
    encore = "アンコール" in names
    curtain = "カーテンコールの奇跡" in names

    def evaluate(remaining, slots, turn, roles):
        key = remaining, slots, turn, roles
        if key not in cache:
            current = rules
            if turn and (encore or (curtain and turn == len(weights) - 1)):
                future = dict(battle, turn=(battle.get("turn") or 1) + turn,
                              confirm_left=len(weights) - turn, scored_roles=sorted(roles))
                current, _ = _rules(dict(state, battle=future), session, rules.stage_multiplier)
            hand = tuple(cards[i - 1] for i in remaining)
            local = tuple(remaining.index(i) + 1 for i in slots)
            cache[key] = score.score_selection(hand, local, current)
        return cache[key]

    seeds = list(plays[:NO_DRAW_CANDIDATES])
    seen_seeds = {p.selected for p in seeds}
    for archetype in ("flush", "full_house", "straight", "four_kind"):
        extra = next((p for p in plays if p.selected not in seen_seeds and (
            p.role == archetype or roles.role_belongs_to(p.role, archetype))), None)
        if extra is not None:
            seeds.append(extra)
            seen_seeds.add(extra.selected)
    for first in seeds:
        groups = [first.selected]
        remaining = pool
        while len(groups) < len(weights):
            remaining = tuple(i for i in remaining if i not in groups[-1])
            if len(remaining) < rules.confirm_min:
                break
            if dynamic or rules.confirm_min > 1:
                hand = tuple(cards[i - 1] for i in remaining)
                options = score.best_plays(hand, rules, limit=1)
                if not options:
                    break
                groups.append(tuple(remaining[i - 1] for i in options[0].selected))
            else:
                available = set(remaining)
                next_play = next((p for p in plays if available.issuperset(p.selected)), None)
                if not next_play:
                    break
                groups.append(next_play.selected)
        partition = tuple(sorted(groups))
        if partition in partitions:
            continue
        partitions.add(partition)
        if len(groups) <= 5 and (dynamic or encore or curtain):
            orders = permutations(groups)
        else:
            # Constant scores: the rearrangement inequality pairs the biggest hand with the best judge.
            order = groups.copy()
            ranked = sorted(groups, key=lambda g: evaluate(pool, g, 0, frozenset()).points, reverse=True)
            for i, group in zip(sorted(range(len(groups)), key=weights.__getitem__, reverse=True), ranked):
                order[i] = group
            orders = (groups, order)
        for order in orders:
            remaining = pool
            scored_roles = frozenset(battle.get("scored_roles") or ())
            sequence = []
            for turn, slots in enumerate(order):
                play = evaluate(remaining, slots, turn, scored_roles)
                if not turn:
                    opening = play
                if encore and play.points > 0:
                    scored_roles = scored_roles | {play.role}
                sequence.append(play.points * weights[turn])
                remaining = tuple(i for i in remaining if i not in slots)
            key = sum(sequence), sequence[0]
            if best is None or key > best[0]:
                best = key, opening, sequence
    return best[1:]


HIDDEN_REFILL_SHARE = Decimal("0.6")   # rough: a hand refilled face down plays from the kept cards alone


SHARE_SAMPLES = 30     # fresh hands per hand size: the mean of the best play is good to about 5 %


@lru_cache(maxsize=256)
def _mean_best(size: int, rules: score.Rules) -> Decimal:
    """Mean best play of a fresh ``size``-card hand (the same draws for every size: a larger hand contains the smaller)."""
    pool, rng = roles.build_unknown_pool(()), random.Random(283)
    return sum(roles._best_hand_points(tuple(rng.sample(pool, HAND_DRAW_MAX)[:size]), rules) for _ in range(SHARE_SAMPLES)) / SHARE_SAMPLES


def _short_refill_share(size: int, played: int, refill: int, turns: int, rules: score.Rules) -> Decimal:
    """「毎ターン引くフォトカードは3枚」: a play of more cards than come back leaves a smaller hand ``turns`` turns later."""
    later = max(refill, size - turns * (played - refill))
    if later >= min(size, HAND_DRAW_MAX):
        return Decimal(1)
    fresh = replace(rules, stage_multiplier=Decimal(1), forced_slots=())
    full = _mean_best(min(size, HAND_DRAW_MAX), fresh)
    return min(Decimal(1), _mean_best(later, fresh) / full) if full else Decimal(1)


def _later_weights(weights, effect, turn, hand, play, rules, *, change_left=None, off_share=None):
    """What this play is worth on the remaining turns under a stage effect that weakens later hands. ``off_share``: the
    share of its points that is left on average once one 心得 per turn stops working."""
    if len(weights) < 2:
        return weights
    out = list(weights)
    for i in range(1, len(out)):
        if effect.decline_positions and isinstance(turn, int):
            later = score.score_selection(_cards(hand, effect, turn + i)[0], play.selected, rules)
            out[i] *= later.points / play.points if later else 1
        elif effect.hidden_draw == "all" or effect.hidden_draw == "refill" and not change_left:
            out[i] *= HIDDEN_REFILL_SHARE
        elif effect.draw_per_turn is not None:
            out[i] *= _short_refill_share(len(hand), len(play.selected), effect.draw_per_turn, i, rules)
        elif off_share is not None and effect.insight_off_from and isinstance(turn, int) and turn < effect.insight_off_from <= turn + i:
            out[i] *= off_share
    return out


def _off_share(cards, state, session, play, rules) -> Decimal | None:
    """Mean points of ``play`` with each 心得 off in turn, as a share of its points with all of them."""
    names = [name for name in session.get("insights") or () if name]
    if not names or play.points <= 0:
        return None
    total = Decimal(0)
    for i in range(len(names)):
        variant, _ = _rules(state, session, rules.stage_multiplier, disabled_index=i)
        off = score.score_selection(cards, play.selected, variant) if variant else None
        total += off.points if off else 0
    return min(Decimal(1), total / len(names) / play.points)


ORDER_SAMPLES = 120     # every order of five sense steps; a longer bar is sampled


def _any_order(cards, play: score.Play, rules: score.Rules) -> score.Play:
    """``play`` at its mean over every order of the 心得 (they were shuffled face down and the order is not known)."""
    trace: dict = {}
    if score.score_selection(cards, play.selected, rules, trace) is None:
        return play
    steps: dict[str, list] = {}
    for source, op, value in trace["steps"]:
        steps.setdefault(source, []).append((op, value))
    if len(steps) < 2 or {op for items in steps.values() for op, _ in items} != {"add", "mul"}:
        return play     # additions alone or factors alone: every order gives the same
    groups = list(steps.values())
    if len(groups) <= 5:
        orders = list(permutations(groups))
    else:
        rng = random.Random(283)
        orders = [rng.sample(groups, len(groups)) for _ in range(ORDER_SAMPLES)]
    total = Decimal(0)
    for order in orders:
        sense = trace["sense"]
        for items in order:
            for op, value in items:
                sense = sense + value if op == "add" else sense * value
        total += sense
    sense = total / len(orders)
    return replace(play, sense=sense, points=Decimal(play.technique) * sense * rules.stage_multiplier)


def _order_unknown(effect: stage_effects.StageEffect, battle: dict) -> bool:
    return effect.shuffled and not battle.get("insight_order_read")


def _seen_debuff(effect: stage_effects.StageEffect, hand) -> stage_effects.StageEffect:
    """A debuff whose target (an idol) has no known position: the red rings on the hand show it. A position counts when
    all of its cards, and at least one, carry the ring."""
    if effect.kind != "debuff" or effect.debuff_positions or effect.debuff_class:
        return effect
    rings: dict[str, list[bool]] = {}
    for card in hand:
        if card.get("position"):
            rings.setdefault(card["position"], []).append("x" in card.get("marks", ()))
    return replace(effect, debuff_positions=tuple(sorted(p for p, marks in rings.items() if all(marks))))


def _keep_value(cards, slot: int, pool: list[int]) -> float:
    """How much a card left in hand is worth for later plays: pairs (same rank) and flush draws (same position)."""
    card = cards[slot - 1]
    same_rank = sum(1 for other in pool if other != slot and cards[other - 1].rank == card.rank)
    same_position = sum(1 for other in pool if other != slot and cards[other - 1].position == card.position)
    return 3 * same_rank + 2 * same_position + card.technique / 10


def _with_discards(cards, play, rules):
    """Play the weakest unused cards along with the scoring ones (a confirm doubles as a change; the
    played cards are replaced from the deck). A card is added only while the play keeps its role and points."""
    selected = list(play.selected)
    pool = [slot for slot in range(1, len(cards) + 1) if slot not in selected and not cards[slot - 1].blocked]
    while len(selected) < rules.confirm_max and pool:
        pool.sort(key=lambda slot: _keep_value(cards, slot, pool))
        for slot in list(pool):
            trial = score.score_selection(cards, tuple(selected + [slot]), rules)
            if trial is not None and trial.role == play.role and trial.points >= play.points:
                selected.append(slot)
                pool.remove(slot)
                play = trial
                break
        else:
            break
    return play


ROLE_LOCK = "1種類の役しか"   # S2 stage effect 「このレッスン・ステージでは、1種類の役しか得点されない」 (live 12-19 run 4:
# a 20,544 flush scored, then a full house 28,020 and others scored 0)
# How often a role can be made again from a refilled 8-card hand (rough, for the first play of a role-locked stage).
ROLE_REPEAT = {"high_card": 1.0, "pair": 0.85, "two_pair": 0.45, "three_kind": 0.35, "straight": 0.2, "flush": 0.4,
               "full_house": 0.2, "four_kind": 0.05}


def missing_locked_role(state: dict, session: dict) -> bool:
    """TURN advances only on 確定, not 変更 (12-02 labelled S2 turns). After a confirmed play the first scored role
    cannot be recovered from the current hand or its preview. Do not treat a mid-stage takeover as the first play.
    This is diagnostic, not an input stop. Only verified play history supplies stage_roles; no run identity is inferred.
    """
    turn = (state.get("battle") or {}).get("turn")
    return (state.get("screen") == "battle_stage" and type(turn) is int and turn > 1
            and ROLE_LOCK in str((session.get("stage_rules") or {}).get("effect_text") or "")
            and not session.get("stage_roles"))


def _fallback_unplayable(cards, hand, rules: score.Rules, battle: dict, session: dict, strategy: dict,
                         build_role, stage: stage_effects.StageEffect, unmodelled: list[str], *,
                         reason_code: str = "fallback_play") -> dict | None:
    """Only a scoring minimum may be missed. Never relax a constraint on actual input."""
    selectable = [slot for slot in range(1, len(cards) + 1) if not cards[slot - 1].blocked]
    if not selectable:
        return None
    effect_text = (session.get("stage_rules") or {}).get("effect_text")
    change_left = battle.get("change_left") or 0
    drawless = no_draw(len(hand), effect_text)
    role_meta = {"role_target": strategy["role_target"], "build_role": build_role, "aim_role": build_role,
                 "reason_code": reason_code}
    if change_left > 0 and not drawless and stage.hidden_draw != "all" and "confirm_min_impossible" not in unmodelled:
        throw = _legal_change(selectable, cards, rules)
        if throw:
            return {"kind": "change", "cards": [slot - 1 for slot in throw], "role": "change", "expected": 0,
                    "after": None, "zone": False, "keep_changes": False, "alternatives": [],
                    "highlight": [hand[slot - 1]["box"] for slot in throw],
                    "unmodelled": list(unmodelled) + ["fallback_play"], "strategy": strategy, **role_meta}
    if rules.confirm_min == 1 and "confirm_min_impossible" not in unmodelled:
        return None
    found = score.best_plays(cards, replace(rules, confirm_min=1), limit=1)
    if not found:
        return None
    play = found[0]
    return {"kind": "play", "cards": [slot - 1 for slot in play.selected], "scoring": [slot - 1 for slot in play.scoring],
            "role": play.role, "expected": 0, "after": None, "zone": False, "keep_changes": True,
            "alternatives": [], "highlight": [hand[slot - 1]["box"] for slot in play.selected],
            "unmodelled": list(unmodelled) + ["fallback_play"], "strategy": strategy, **role_meta}


def _role_lock(state, session, rules, cards, hand, strategy, *, build_role=None, effect=stage_effects.NONE):
    """Only the first scored role counts in this stage: before it, pick the role with the best repeated value; after it,
    play only that role, changing (or, with no change left, playing as discards) the cards that do not build it."""
    battle = state["battle"]
    confirm_left, change_left = battle.get("confirm_left") or 1, battle.get("change_left") or 0
    role_meta = {"role_target": strategy["role_target"], "build_role": build_role, "reason_code": "locked_role"}
    # A locked, low-scoring role can lie below sixty better roles. best_plays already evaluates every legal subset;
    # retaining all distinct results avoids mistaking a truncated ranking for absence of the locked role.
    plays = score.best_plays(cards, rules, limit=None)
    if not plays:
        return _fallback_unplayable(cards, hand, rules, battle, session, strategy, build_role, effect,
                                    ["role_lock"], reason_code="locked_role")
    roles_seen = session.get("stage_roles") or []
    if not roles_seen:
        def value(play):
            return play.points * (1 + Decimal(str(ROLE_REPEAT.get(play.role, 0.1))) * (confirm_left - 1))
        unknown = missing_locked_role(state, session)
        # No gain on a previous try is a reason to try a different role, never proof of the locked one.
        tried = session.get("stage_zero_roles") if unknown else None
        choices = [play for play in plays if play.role not in tried] if tried else plays
        best = max(choices or plays, key=value)
        return {"kind": "play", "cards": [slot - 1 for slot in best.selected], "role": best.role,
                "expected": None if unknown else int(best.points.to_integral_value()), "after": None,
                "zone": False, "keep_changes": unknown,
                "alternatives": [] if unknown else [_play_dict(play, hand) for play in plays[:3] if play is not best][:2],
                "highlight": [hand[slot - 1]["box"] for slot in best.selected],
                "unmodelled": ["role_lock_unknown" if unknown else "role_lock"],
                "strategy": strategy, "locked": None, "aim_role": best.role, **role_meta}
    locked = roles_seen[0]
    best = next((play for play in plays if play.role == locked), None)
    if best is not None:
        if confirm_left > 1:
            best = _with_discards(cards, best, rules)
        gap, tier, nxt = _goal(battle)
        want = _goal_gap(gap, tier, nxt, strategy["goal"])
        if confirm_left == 1 and tier == "success" and gap is not None and best.points < gap:
            want = gap
        zone = (battle.get("zone") == "available" and (battle.get("mental") or 0) > ZONE_COST
                and want is not None and best.points < want <= best.points * ZONE_FACTOR)
        return {"kind": "play", "cards": [slot - 1 for slot in best.selected], "role": best.role,
                "expected": int((best.points * (ZONE_FACTOR if zone else 1)).to_integral_value()), "after": None,
                "zone": zone, "keep_changes": False,
                "alternatives": [], "highlight": [hand[slot - 1]["box"] for slot in best.selected],
                "unmodelled": ["role_lock"], "strategy": strategy, "locked": locked, "aim_role": locked, **role_meta}
    # Nothing of the locked role: use role-specific candidate keeps (rank/position/straight window).
    pool = [slot for slot in range(1, len(cards) + 1) if not cards[slot - 1].blocked]
    kind = "change" if change_left > 0 and not no_draw(len(hand), session["stage_rules"].get("effect_text")) else "play"
    if kind == "change":
        cands = roles.change_candidates(cards, rules, plays[0], locked, _boosted_positions(rules),
                                        locked_role=locked, legal_fn=_legal_change)
        if cands:
            chosen = roles.evaluate_changes(cards, rules, cands, deck=session.get("deck"),
                                            goal=strategy["goal"], build_role=build_role,
                                            role_target=strategy["role_target"], sample_count=96, stage=effect,
                                            turn=battle.get("turn"), locked_role=locked)
            throw = [slot - 1 for slot in (chosen["discard"] if chosen else cands[0][1])]
        else:
            keep = sorted(pool, key=lambda slot: -_keep_value(cards, slot, pool))[:min(3, max(0, len(pool) - 1))]
            discard = _legal_change([slot for slot in pool if slot not in keep], cards, rules)
            if not discard:
                kind, discard = "play", plays[0].selected
            throw = [slot - 1 for slot in discard]
    else:
        # A discard is still a real confirm: use a legal selection (exact count/rank sum included), even with ≤3 cards.
        throw = [slot - 1 for slot in plays[0].selected]
    return {"kind": kind, "cards": throw, "role": "discard", "expected": 0, "after": None, "zone": False,
            "keep_changes": False, "alternatives": [], "highlight": [hand[i]["box"] for i in throw],
            "unmodelled": ["role_lock"], "strategy": strategy, "locked": locked, "aim_role": locked, **role_meta}


BLIND_PLAY = 5
CHANGE_MAX = 5


def _blind_pick(pool: list[int], must: list[int], limit: int) -> list[int]:
    if limit <= 0:
        return []
    ordered = list(must) + [i for i in pool if i not in must]
    seen, out = set(), []
    for i in ordered:
        if i not in seen:
            seen.add(i)
            out.append(i)
        if len(out) >= limit:
            break
    return sorted(out)


def _advise_hidden(state: dict, session: dict, strategy: dict, hand: list) -> dict | None:
    """Face-down cards (a stage effect, live 2026-12-19 S1 W8: all eight dealt face down). The visible cards are scored on
    their own. Face-down cards scored almost nothing when played (five blind cards: 160 pt), so while changes remain they
    are discarded (with the visible discards, at most CHANGE_MAX) unless the visible play already reaches the goal; with
    no change left and nothing visible, blind cards are played up to confirm_max."""
    build_role = roles.resolve_build_role(session, strategy["role_target"])
    role_meta = {"role_target": strategy["role_target"], "build_role": build_role, "aim_role": build_role, "reason_code": None}
    shown = [index for index, card in enumerate(hand) if not card.get("hidden")]
    hidden = [index for index, card in enumerate(hand) if card.get("hidden") and card.get("selectable", True)]
    selectable_all = [index for index, card in enumerate(hand) if card.get("selectable", True)]
    if not hidden and not shown:
        return None
    battle = state.get("battle") or {}
    rules_now, _ = _rules(state, session, Decimal(1))
    confirm_min = rules_now.confirm_min if rules_now is not None else 1
    confirm_max = rules_now.confirm_max if rules_now is not None else BLIND_PLAY
    forced_orig = [i for i in (battle.get("forced_cards") or ()) if isinstance(i, int) and 0 <= i < len(hand)]
    forced_shown = [i for i in forced_orig if i in shown]
    forced_hidden = [i for i in forced_orig if i in hidden]
    change_left = battle.get("change_left") or 0
    stage = stage_effects.of_session(state["screen"], session)
    effect = (session.get("stage_rules") or {}).get("effect_text") if state["screen"] == "battle_stage" else None
    if no_draw(len(hand), effect) or stage.hidden_draw == "all":  # match plan_battle before dropping hidden cards
        change_left = 0
    if change_left > 0 and not shown:
        picked = _blind_pick(hidden, forced_hidden, min(CHANGE_MAX, len(hidden)))
        if not picked:
            return None
        return {"kind": "change", "cards": picked, "role": "change", "expected": None, "after": None,
                "zone": False, "keep_changes": False, "alternatives": [], "highlight": [hand[i]["box"] for i in picked],
                "unmodelled": ["hidden"], "strategy": strategy, "hidden": len(hidden), **role_meta}
    if shown:
        inner_battle = dict(battle, change_left=change_left, hand=[dict(hand[i], index=n) for n, i in enumerate(shown)])
        if forced_orig:
            inner_battle["forced_cards"] = [shown.index(i) for i in forced_shown]
        advice = advise(dict(state, battle=inner_battle), session, strategy)
        if advice is None:
            if not selectable_all:
                return None
            if change_left > 0:
                picked = _blind_pick(hidden + [i for i in shown if hand[i].get("selectable", True)], forced_orig,
                                     min(CHANGE_MAX, len(selectable_all)))
                return {"kind": "change", "cards": picked, "role": "change", "expected": None, "after": None,
                        "zone": False, "keep_changes": False, "alternatives": [],
                        "highlight": [hand[i]["box"] for i in picked], "unmodelled": ["hidden"],
                        "strategy": strategy, "hidden": len(hidden), **role_meta}
            limit = min(confirm_max, max(confirm_min, 1), len(selectable_all))
            picked = _blind_pick([i for i in shown if hand[i].get("selectable", True)] + hidden, forced_orig, limit)
            return {"kind": "play", "cards": picked, "role": "blind", "expected": None, "after": None,
                    "zone": False, "keep_changes": True, "alternatives": [],
                    "highlight": [hand[i]["box"] for i in picked], "unmodelled": ["hidden"],
                    "strategy": strategy, "hidden": len(hidden), **role_meta}
        for key in ("cards", "scoring"):
            advice[key] = [shown[i] for i in advice.get(key) or ()]
        if "keep" in advice:
            advice["keep"] = [shown[i] for i in advice["keep"]]
        advice["alternatives"] = []
        advice["hidden"] = len(hidden)
        # Only the first hand is face down: later draws are visible, so with a full play in sight the backs leave with it.
        first_only = stage.hidden_initial and len(shown) >= 5 and advice["kind"] == "play"
        if hidden and change_left > 0 and not first_only and (advice["kind"] == "change" or not advice.get("keep_changes")):
            discards = _blind_pick(hidden + [i for i in advice["cards"] if advice["kind"] == "change"], forced_orig,
                                   min(CHANGE_MAX, len(selectable_all)))
            advice.update(kind="change", cards=discards, zone=False, role=None,
                          expected=None, after=None, keep_changes=False,
                          highlight=[hand[i]["box"] for i in discards])
        elif advice["kind"] == "play" and hidden and advice.get("scoring") and (battle.get("confirm_left") or 1) > 1:
            _play_backs(advice, hidden, hand, state, session)
        elif advice["kind"] == "play" and forced_hidden:
            merged = _blind_pick(advice["cards"], forced_orig, min(confirm_max, len(selectable_all)))
            advice["cards"] = merged
            advice["highlight"] = [hand[i]["box"] for i in merged]
        return advice
    limit = min(BLIND_PLAY, confirm_max, len(hidden))
    cards = _blind_pick(hidden, forced_hidden, limit)
    if not cards:
        return None
    return {"kind": "play", "cards": cards, "role": "blind", "expected": None, "after": None, "zone": False,
            "keep_changes": True, "alternatives": [], "highlight": [hand[i]["box"] for i in cards], "unmodelled": ["hidden"],
            "strategy": strategy, "hidden": len(hand), **role_meta}


def _play_backs(advice: dict, hidden: list[int], hand: list, state: dict, session: dict) -> None:
    """Fill the unused places of a play with face-down cards before visible ones: they are replaced from the deck and a
    chance match can only raise the role."""
    rules, _ = _rules(state, session, Decimal(1))
    if rules is None or rules.rank_sum_max is not None or any(e.max_submitted is not None for e in rules.turn_effects):
        return
    forced = [i for i in ((state.get("battle") or {}).get("forced_cards") or ()) if isinstance(i, int) and 0 <= i < len(hand)]
    base = list(dict.fromkeys([*advice["scoring"], *forced]))
    extra = [i for i in advice["cards"] if i not in base]
    limit = rules.confirm_max
    picked = _blind_pick(hidden + extra, base, min(limit, len(hand)))
    advice["cards"] = picked
    advice["highlight"] = [hand[i]["box"] for i in picked]


def _boosted_positions(rules: score.Rules) -> set[str]:
    """Canonical merged position codes boosted by held 心得 (merge pairs, per-position sense, retained position)."""
    out: set[str] = set()
    for pair in rules.merge:
        for ch in pair:
            out.add(rules.position(ch))
    for pos, _ in rules.position_sense:
        out.add(rules.position(pos))
    for eff in rules.card_effects:
        if eff.position:
            out.add(rules.position(eff.position))
    for eff in rules.turn_effects:
        for pos in eff.retained_positions:
            out.add(rules.position(pos))
    return out


def _number_boosted(rules: score.Rules) -> bool:
    return bool(rules.number_technique > 0 or rules.number_sense > 0
                or any(eff.rank_class == "number" for eff in rules.card_effects))


def _off_attr_dump(cards, rules: score.Rules, best, boosted: set[str], outlook: list[dict],
                   battle: dict, session: dict, *, build_role: str | None = None, most: int = 5):
    """On a strictly weak off-attribute turn (e.g. Da ×2 before Vo ×6–12), dump junk cards to keep a
    strong core or boosted draw intact for the upcoming high-multiplier judge. Returns a legal Play or None."""
    from itertools import combinations

    if len(outlook) < 2 or not (battle.get("confirm_left") and battle["confirm_left"] >= 2):
        return None
    cur_mul = Decimal(str(outlook[0]["value"]))
    peak_mul = max(Decimal(str(o["value"])) for o in outlook[1:])
    if cur_mul <= 0 or cur_mul > OFF_ATTR_RATIO * peak_mul or best.points * (peak_mul / cur_mul) < best.points * Decimal("1.8"):
        return None
    available = [slot for slot in range(1, len(cards) + 1) if not cards[slot - 1].blocked]
    # Protect core cards worth holding for the high-multiplier turn.
    keep_core: list[int] = []
    if build_role == "full_house":
        if roles.role_belongs_to(best.role, "full_house"):
            keep_core = list(best.scoring)[:5]
        else:
            by_rank: dict[int, list[int]] = {}
            for slot in available:
                if not cards[slot - 1].debuffed:
                    by_rank.setdefault(cards[slot - 1].rank, []).append(slot)
            pairs = [g for g in sorted(by_rank.values(), key=len, reverse=True) if len(g) >= 2]
            if pairs and len(pairs[0]) >= 3:
                keep_core = pairs[0][:3]
            elif len(pairs) >= 2:
                keep_core = (pairs[0][:2] + pairs[1][:2])[:4]
    elif build_role == "straight":
        if roles.role_belongs_to(best.role, "straight"):
            keep_core = list(best.scoring)[:5]
        else:
            by_rank = {}
            for slot in available:
                by_rank.setdefault(cards[slot - 1].rank, []).append(slot)
            for win in roles._straight_windows(rules.flush_straight_size, rules.straight_gap):
                kept = roles._straight_keep_for_window(win, by_rank, cards, rules, boosted)
                if len(kept) >= max(4, rules.flush_straight_size - 1):
                    keep_core = kept[:5]
                    break
    if not keep_core and ROLE_RANK.get(best.role, 0) >= ROLE_RANK["flush"]:
        scoring_boosted = [s for s in best.scoring if not cards[s - 1].blocked
                           and (not boosted or cards[s - 1].wild or rules.position(cards[s - 1].position) in boosted)]
        if len(scoring_boosted) >= 4:
            keep_core = list(best.scoring)[:5]
    if not keep_core and boosted and build_role in (None, "flush"):
        by_pos: dict[str, list[int]] = {}
        for slot in available:
            c = cards[slot - 1]
            if not c.debuffed and (c.wild or rules.position(c.position) in boosted):
                key = rules.position(c.position) if not c.wild else "*"
                by_pos.setdefault(key, []).append(slot)
        best_group = max((g for k, g in by_pos.items() if k != "*"), key=len, default=[])
        wilds = by_pos.get("*", [])
        merged = best_group + wilds
        if len(merged) >= 3:
            merged.sort(key=lambda s: (not cards[s - 1].number, -cards[s - 1].technique))
            keep_core = merged[:5]
    if not keep_core:
        return None
    keep_set = set(keep_core) - set(rules.forced_slots)
    junk = [slot for slot in available if slot not in keep_set]
    if rules.same_rank_linked:
        keep_ranks = {cards[s - 1].rank for s in keep_set}
        junk = [slot for slot in junk if cards[slot - 1].rank not in keep_ranks]
    if len(junk) < rules.confirm_min or not set(junk).issuperset(rules.forced_slots):
        return None
    # Order junk: debuffed first, then off-family letters, then off-family numbers, then weak cards.
    junk.sort(key=lambda s: (
        not cards[s - 1].debuffed,
        bool(cards[s - 1].wild or (boosted and rules.position(cards[s - 1].position) in boosted)),
        cards[s - 1].number,
        cards[s - 1].technique,
    ))
    best_dump = None
    max_take = min(5, rules.confirm_max, len(junk), max(most, rules.confirm_min))
    for count in range(max_take, rules.confirm_min - 1, -1):
        pool = junk[:min(len(junk), max(count + 2, 6))]
        if rules.forced_slots:
            must = [s for s in rules.forced_slots if s in junk]
            extra = [s for s in pool if s not in must]
            combos = [tuple(sorted(must + list(c))) for c in combinations(extra, count - len(must))] if count >= len(must) else []
        else:
            combos = [tuple(sorted(c)) for c in combinations(pool, count)]
        for slots in combos:
            play = score.score_selection(cards, slots, rules)
            if play is not None:
                key = (len(play.selected), play.points)
                if best_dump is None or key > best_dump[0]:
                    best_dump = (key, play)
        if best_dump is not None:
            return best_dump[1]
    return None


def _legal_change(discard: list[int], cards, rules: score.Rules) -> list[int]:
    """Never exchange a protected card incidentally through a forced rank group."""
    if not set(rules.forced_slots) <= set(discard):
        return []
    discard = sorted(discard, key=lambda slot: slot not in rules.forced_slots)
    if not rules.same_rank_linked:
        return discard[:CHANGE_MAX] if set(rules.forced_slots) <= set(discard[:CHANGE_MAX]) else []
    out: list[int] = []
    seen_ranks: set[int] = set()
    for slot in discard:
        r = cards[slot - 1].rank
        if r in seen_ranks:
            continue
        group = [i for i, c in enumerate(cards, 1) if not c.blocked and c.rank == r]
        if len(out) + len(group) <= CHANGE_MAX and set(group) <= set(discard):
            out.extend(group)
            seen_ranks.add(r)
    return sorted(out) if set(rules.forced_slots) <= set(out) else []


def _flush_draw_key(draw, cards, rules: score.Rules, boosted: set[str], num_boosted: bool) -> tuple:
    group = [cards[slot - 1] for slot in draw]
    boosted_cnt = sum(1 for c in group if not c.wild and rules.position(c.position) in boosted)
    num_cnt = sum(1 for c in group if c.number) if num_boosted else 0
    clean_cnt = sum(1 for c in group if not c.debuffed)
    return (len(draw), boosted_cnt, num_cnt, clean_cnt, sum(c.technique for c in group))


def _disabled_plays(cards, state, session, rules, goal):
    """Compare identical submissions under each possible single inactive insight.

    The game does not identify the inactive slot in our readings. Weight slots equally, preferring
    submissions that clear the target under more scenarios. Do not merge plays by scoring subset
    before comparing them: losing a position merge can change the role of the same submission.
    """
    names = session.get("insights") or ()
    variants = []
    for i in range(len(names)):
        variant, _ = _rules(state, session, rules.stage_multiplier, disabled_index=i)
        if variant is None:
            return []
        variants.append({p.selected: p for p in score.best_plays(cards, variant, limit=None, distinct_scoring=False)})
    ranked = []
    for slots in set.intersection(*(set(v) for v in variants)):
        outcomes = [v[slots] for v in variants]
        average = sum(p.points for p in outcomes) / len(outcomes)
        wins = sum(p.points >= goal for p in outcomes) if goal else 0
        representative = min(outcomes, key=lambda p: abs(p.points - average))
        ranked.append(((-wins, -average, len(slots), slots), replace(representative, points=average)))
    return [p for _, p in sorted(ranked)[:3]]


def selected_play(state: dict, session: dict) -> dict | None:
    """The cards raised in the game right now, priced like the advice: {cards, role, points, zone_points, after, legal,
    terms, gains, order}. None without a selection or while the hand cannot be scored. ``legal`` False: this stage does
    not accept or does not score the selection."""
    if state.get("screen") not in BATTLE_SCREENS:
        return None
    battle = state.get("battle") or {}
    hand = battle.get("hand") or []
    cards = [i for i, card in enumerate(hand) if card.get("selected")]
    if not cards or not battle.get("confirm_left") or any(hand[i].get("hidden") for i in cards):
        return None
    stage = state["screen"] == "battle_stage"
    value = (battle.get("multiplier") or {}).get("value") if stage else 1
    if not value or value <= 0:
        return None
    rules, unmodelled = _rules(state, session, Decimal(str(value)))
    if rules is None:
        return None
    effect = stage_effects.of_session(state["screen"], session)
    # Backs left in the hand are not scored; the visible retained cards still are.
    shown = [i for i, card in enumerate(hand) if not card.get("hidden")]
    scored, _ = _cards([hand[i] for i in shown], effect, battle.get("turn"))
    slots = tuple(shown.index(i) + 1 for i in cards)
    play = score.score_selection(scored, slots, rules)
    legal = play is not None and "confirm_min_impossible" not in unmodelled
    if play is None:     # price it anyway, so the panel can say what it would have been
        free = replace(rules, confirm_min=1, confirm_max=5, rank_sum_max=None, forced_slots=(), same_rank_linked=False)
        play = score.score_selection(scored, slots, free)
        if play is None:
            return None
    points = play.points
    text = str((session.get("stage_rules") or {}).get("effect_text") or "") if stage else ""
    names = [name for name in session.get("insights") or [] if name]
    estimate = bool(unmodelled)
    if legal and INSIGHT_DISABLE in text and (battle.get("turn") or 1) >= 2 and names:
        variants = [_rules(state, session, Decimal(str(value)), disabled_index=i)[0] for i in range(len(names))]
        plays = [score.score_selection(scored, slots, v) for v in variants if v]
        points = sum(p.points for p in plays if p) / max(1, len(plays))
        estimate = True
    elif legal and _order_unknown(effect, battle):
        points = _any_order(scored, play, rules).points
        estimate = True
    locked = session.get("stage_roles") or []
    if ROLE_LOCK in text and locked and play.role not in locked:
        legal = False
    if not legal:
        points = Decimal(0)
    total = int(points.to_integral_value())
    zone = legal and battle.get("zone") == "available" and (battle.get("mental") or 0) > ZONE_COST
    gap, tier, nxt = _goal(battle)
    out = {"cards": cards, "role": play.role, "points": total, "legal": legal, "estimate": estimate,
           "zone_points": int((points * ZONE_FACTOR).to_integral_value()) if zone else None,
           "after": _after(gap, tier, nxt, points)}
    if legal and not any(card.get("hidden") for card in hand):
        out.update(play_breakdown(state, session, {"kind": "play", "cards": cards, "expected": total}))
    return out


def _after(gap, tier, nxt, expected) -> dict | None:
    """The target after scoring ``expected``: the tier reached and what the next one still needs."""
    if gap is None:
        return None
    if expected < gap:
        return {"tier": None, "gap": int((gap - expected).to_integral_value())}
    extra = expected - gap
    if nxt is None:
        return {"tier": tier, "gap": 0}
    if extra >= nxt[1]:
        return {"tier": nxt[0], "gap": 0}
    return {"tier": tier, "gap": max(0, int(nxt[1] - extra))}


def play_breakdown(state: dict, session: dict, advice: dict) -> dict:
    """{terms, gains} of the advised play for the live page: technique × sense × multiplier × Zone, and the points each
    held insight adds (the same cards scored without it). Empty when the shown points are only an estimate."""
    if advice.get("kind") != "play" or any(card.get("hidden") for card in state["battle"]["hand"]):
        return {}
    stage = state["screen"] == "battle_stage"
    if stage and INSIGHT_DISABLE in str((session.get("stage_rules") or {}).get("effect_text") or ""):
        return {}
    multiplier = Decimal(str((state["battle"].get("multiplier") or {}).get("value"))) if stage else Decimal(1)
    rules, _ = _rules(state, session, multiplier)
    cards, _ = _cards(state["battle"]["hand"], stage_effects.of_session(state["screen"], session), state["battle"].get("turn"))
    slots = tuple(index + 1 for index in advice["cards"])
    trace: dict = {}
    play = score.score_selection(cards, slots, rules, trace) if rules else None
    zone = ZONE_FACTOR if advice.get("zone") else Decimal(1)
    if play is None or int((play.points * zone).to_integral_value()) != advice.get("expected"):
        return {}
    gains = {}
    names = [name for name in session.get("insights") or [] if name]
    if session.get("insight_count") is None or len(names) <= session["insight_count"]:
        for index, name in enumerate(names):
            without, _ = _rules(state, session, multiplier, disabled_index=index)
            other = score.score_selection(cards, slots, without) if without else None
            if other is not None:
                gains[name] = max(0, int(((play.points - other.points) * zone).to_integral_value()))
    fired = skills.armed_effects(state["battle"])[2]      # 「センス×」 of a fired skill: shown inside the sense
    out = {"terms": {"technique": play.technique, "sense": float(play.sense * fired), "zone": float(zone)}, "gains": gains}
    if gains:
        out["order"] = _order_trial(names, play, trace, multiplier * zone * fired)
    return out


def _order_trial(names, play: score.Play, trace: dict, factor: Decimal) -> dict:
    """What the panel needs to price any 心得 order for this play: only the sense steps depend on the order."""
    steps: dict[str, list] = {}
    for source, op, value in trace["steps"]:
        steps.setdefault(source, []).append([op, value])

    def total(order):
        sense = trace["sense"]
        for name in order:
            for op, value in steps.get(name, ()):
                sense = sense + value if op == "add" else sense * value
        return int((play.technique * sense * factor).to_integral_value())

    best = effects.recommended_order(names)
    return {"technique": play.technique, "sense": float(trace["sense"]), "factor": float(factor),
            "steps": {name: [[op, float(value)] for op, value in items] for name, items in steps.items()},
            "gain": max(0, total(best) - total(names)) if best else 0}


def advise(state: dict, session: dict, strategy: dict | None = None) -> dict | None:
    """Best play for the visible hand, or None when the readings are not complete enough to score."""
    advice = _advise(state, session, strategy)
    if advice and "fallback_play" not in advice.get("unmodelled", ()):
        advice.update(play_breakdown(state, session, advice))
        advice["skill"] = skills.advise(state, session, advice)
    return advice


def _advise(state: dict, session: dict, strategy: dict | None = None) -> dict | None:
    strategy = strategy_of(strategy)
    if state.get("screen") not in BATTLE_SCREENS:
        return None
    battle = state.get("battle") or {}
    hand = battle.get("hand")
    if not hand or not battle.get("confirm_left"):
        return None
    if any(card.get("hidden") for card in hand):
        return _advise_hidden(state, session, strategy, hand)
    if state["screen"] == "battle_stage":
        value = (battle.get("multiplier") or {}).get("value")
        if value is None or value <= 0:
            return None
        multiplier = Decimal(str(value))
    else:
        multiplier = Decimal(1)
    rules, unmodelled = _rules(state, session, multiplier)
    if rules is None:
        return None
    stage = _seen_debuff(stage_effects.of_session(state["screen"], session), hand)
    turn = battle.get("turn")
    cards, loose_marks = _cards(hand, stage, turn)
    build_role = roles.resolve_build_role(session, strategy["role_target"])
    if "confirm_min_impossible" in unmodelled:
        return _fallback_unplayable(cards, hand, rules, battle, session, strategy, build_role, stage, unmodelled)
    if state["screen"] == "battle_stage" and ROLE_LOCK in str((session.get("stage_rules") or {}).get("effect_text") or ""):
        locked = _role_lock(state, session, rules, cards, hand, strategy, build_role=build_role, effect=stage)
        if locked:
            locked["unmodelled"] += unmodelled + [f"mark:{mark}" for mark in loose_marks]
        return locked
    drawless = state["screen"] == "battle_stage" and no_draw(len(hand), (session.get("stage_rules") or {}).get("effect_text"))
    gap, tier, nxt = _goal(battle)
    want = _goal_gap(gap, tier, nxt, strategy["goal"])
    effect = str((session.get("stage_rules") or {}).get("effect_text") or "") if state["screen"] == "battle_stage" else ""
    uncertain = INSIGHT_DISABLE in effect and (battle.get("turn") or 1) >= 2
    names = session.get("insights") or ()
    simulate = (uncertain and not drawless and bool(names) and all(names)
                and session.get("insight_count") in (None, len(names)))
    if uncertain:
        unmodelled.append("实际失效的心得")
    order_unknown = _order_unknown(stage, battle)
    if order_unknown:
        unmodelled.append("打乱后的心得顺序")
    if simulate:
        goal = gap if tier == "success" and battle["confirm_left"] == 1 else want
        plays = _disabled_plays(cards, state, session, rules, goal)
        if not plays:
            plays = score.best_plays(cards, rules, limit=8)
    else:
        plays = score.best_plays(cards, rules, limit=None if drawless else 8)
    if order_unknown:
        plays = sorted((_any_order(cards, play, rules) for play in plays), key=lambda play: -play.points)
    if not plays:
        return _fallback_unplayable(cards, hand, rules, battle, session, strategy, build_role, stage,
                                    unmodelled + [f"mark:{mark}" for mark in loose_marks])
    # Direct-play tie-breaking (Design): prefer matching build_role on exact score ties; never downgrade points.
    best = plays[0]
    if build_role:
        top_pts = best.points
        preferred_tie = next((p for p in plays if p.points == top_pts and roles.role_belongs_to(p.role, build_role)), None)
        if preferred_tie is not None:
            best = preferred_tie
    confirm_left = battle["confirm_left"]
    # The remaining confirms weighted by each turn's judge: points × Σ(multiplier_t / multiplier_now). Lessons are ×1.
    outlook = judge_outlook(battle, session) if state["screen"] == "battle_stage" else []
    weights = [Decimal(str(o["value"])) / multiplier for o in outlook] if outlook else [Decimal(1)] * confirm_left
    sequence = None
    if drawless and confirm_left > 1:
        if want is not None and best.points >= want:
            sequence = [best.points]
        else:
            best, sequence = _plan_no_draw(cards, rules, weights, plays, state, session)
    # A fixed refill (3 cards whatever was played) never replaces extra cards: keep them.
    if confirm_left > 1 and not drawless and not simulate and stage.draw_per_turn is None:
        best = _with_discards(cards, best, rules)
        if order_unknown:
            best = _any_order(cards, best, rules)
    points = best.points
    if not sequence and points > 0:
        weights = _later_weights(weights, stage, turn, hand, best, rules, change_left=battle.get("change_left"),
                                 off_share=_off_share(cards, state, session, best, rules) if stage.insight_off_from else None)
    # A changed hand is scored with every 心得 on and in the order last seen: ask it for as much more as that overstates.
    known = score.score_selection(cards, best.selected, rules) if simulate or order_unknown else None
    overstated = max(Decimal(1), known.points / points) if known and points > 0 else Decimal(1)
    style = strategy["style"]
    last = battle.get("confirm_left") == 1
    # A last-turn success is worth securing even when the requested great tier is out of reach.
    rescue = last and tier == "success" and gap is not None and points < gap <= points * ZONE_FACTOR
    season = session.get("season")
    projected = (sum(sequence) if sequence else points * (weights[0] + FUTURE_DISCOUNT[style] * sum(weights[1:])))
    peak_turn = (not outlook) or outlook[0]["value"] >= max(o["value"] for o in outlook)
    zone = False
    if battle.get("zone") == "available" and (battle.get("mental") or 0) > ZONE_COST and want is not None:
        safe_gap = gap if tier == "success" else None
        if rescue:
            zone = True
        elif isinstance(season, int):
            # Season-aware preservation: Zone is once per run — never burn it on S1/S2 lessons or overkill S1 stages.
            if state["screen"] == "battle_stage":
                if season == 1:
                    zone = last and safe_gap is not None and points < safe_gap <= points * ZONE_FACTOR
                elif season == 2:
                    if last and safe_gap is not None:
                        zone = (points < safe_gap <= points * ZONE_FACTOR
                                or (bool(unmodelled) and points < safe_gap
                                    and safe_gap <= points * ZONE_FACTOR * Decimal("1.5")))
                    elif not last and style != "safe" and safe_gap is not None:
                        if sequence:
                            total = sum(sequence)
                            zone = total < safe_gap and sequence[0] == max(sequence) and total + points * (ZONE_FACTOR - 1) > total
                        elif projected < safe_gap and points >= safe_gap * Decimal("0.35") and peak_turn:
                            zone = True
                else:
                    if last:
                        zone = (points < want <= points * ZONE_FACTOR
                                or (safe_gap is not None and points < safe_gap
                                    and (season >= 4 or (bool(unmodelled) and safe_gap <= points * ZONE_FACTOR * Decimal("1.5")))))
                    elif style != "safe":
                        if sequence:
                            total = sum(sequence)
                            zone = total < want and sequence[0] == max(sequence) and total + points * (ZONE_FACTOR - 1) > total
                        else:
                            share = ZONE_SHARE[style]
                            effect_text = str((session.get("stage_rules") or {}).get("effect_text") or "")
                            if INSIGHT_DISABLE in effect_text and battle.get("turn") == 1:
                                share = max(Decimal("0.15"), share - Decimal("0.05"))
                            if projected < want and points >= want * share and peak_turn:
                                zone = True
            elif last and safe_gap is not None and points < safe_gap <= points * ZONE_FACTOR:
                # A failed lesson can end the run. Save Zone until the final confirm can secure success.
                zone = True
            elif style == "bold" and season >= 3 and last:
                zone = points < want <= points * ZONE_FACTOR
        else:
            # Standalone / season-less mode preserves legacy advisor behavior.
            if style == "safe":
                zone = last and safe_gap is not None and points < safe_gap <= points * ZONE_FACTOR
            elif style == "balanced":
                zone = last and points < want <= points * ZONE_FACTOR
                if (not zone and last and safe_gap is not None and points < safe_gap and unmodelled
                        and safe_gap <= points * ZONE_FACTOR * Decimal("1.5")):
                    zone = True
            else:
                zone = (points < want <= points * ZONE_FACTOR) or last
            if (not zone and style != "safe" and state["screen"] == "battle_lesson" and confirm_left > 1
                    and (battle.get("mental") or 0) >= 300 and ROLE_RANK.get(best.role, 0) >= ROLE_RANK["flush"]
                    and points >= want * Decimal("0.25") and points * (confirm_left - 1) < want):
                zone = True
            if not zone and sequence and style != "safe":
                total = sum(sequence)
                zone = total < want and sequence[0] == max(sequence) and total + points * (ZONE_FACTOR - 1) > total
            if (not zone and style != "safe" and state["screen"] == "battle_stage" and confirm_left > 1
                    and points >= want * ZONE_SHARE[style]):
                zone = True
    if (not zone and stage.mental_damage and season != 1 and battle.get("zone") == "available" and confirm_left > 1
            and want is not None and ZONE_COST < (battle.get("mental") or 0) <= ZONE_COST + stage.mental_damage):
        # The stage drains mental every turn: after this confirm Zone can no longer be paid.
        aim = gap if style == "safe" and tier == "success" else want
        zone = projected < aim
    if sequence and want is not None and sum(sequence) >= want:
        zone = False
    expected = points * (ZONE_FACTOR if zone else 1)
    after = _after(gap, tier, nxt, expected)
    change_left = battle.get("change_left")
    # Do not exchange away a passing final hand merely because great is still out of reach.
    secures_pass = last and tier == "success" and gap is not None and expected >= gap
    reaches = (want is not None and expected >= want) or secures_pass
    reason_code = None
    if rules.forced_slots:
        reason_code = "forced_selection"
    elif drawless:
        reason_code = "no_draw"
    elif secures_pass:
        reason_code = "secure_success"
    elif build_role and not roles.role_belongs_to(best.role, build_role) and ROLE_RANK.get(best.role, 0) >= ROLE_RANK["straight"]:
        reason_code = "better_other_role"
    advice = {
        "kind": "play",
        "cards": [slot - 1 for slot in best.selected],
        "scoring": sorted(slot - 1 for slot in best.scoring),
        "role": best.role,
        "expected": int(expected.to_integral_value()),
        "after": after,
        "zone": zone,
        # Unused changes pay a bonus at the end of the segment; keep them when this confirm already reaches the goal.
        "keep_changes": bool(drawless or change_left == 0 or reaches),
        "alternatives": [_play_dict(play, hand) for play in plays[:4] if play.selected != best.selected][:2],
        "highlight": [hand[slot - 1]["box"] for slot in best.selected],
        "unmodelled": unmodelled + [f"mark:{mark}" for mark in loose_marks],
        "strategy": strategy,
        "role_target": strategy["role_target"],
        "build_role": build_role,
        "aim_role": build_role or best.role,
        "reason_code": reason_code,
    }
    if outlook:
        advice["outlook"] = outlook
    if sequence:
        advice["plan_total"] = int(sum(sequence) + expected - points)
        return advice
    # 换牌 toward a strong role when the remaining confirms at this rate fall short: 稳妥 measures against 成功 only,
    # 均衡 against the goal, 积极 also changes while the goal is only just in reach (less than one more confirm to spare).
    need = (gap if tier == "success" else 0) if style == "safe" and gap is not None else want
    short = need is not None and points * sum(weights) < need
    if style == "bold" and need is not None and confirm_left > 1:
        short = short or points * sum(weights[1:]) < need
    boosted = _boosted_positions(rules)
    num_boosted = _number_boosted(rules)
    # Off-attribute / low-multiplier turn discipline (e.g. Da ×2 before Vo ×6–12):
    # dump junk cards to preserve a strong core or boosted draw for the upcoming high-multiplier judge.
    if (state["screen"] == "battle_stage" and not drawless and not reaches and not uncertain and confirm_left >= 2
            and not stage.used_hand   # a protected core can be lost at random
            and len(outlook) >= 2 and Decimal(str(outlook[0]["value"])) <= OFF_ATTR_RATIO * max(Decimal(str(o["value"])) for o in outlook[1:])):
        dump = _off_attr_dump(cards, rules, best, boosted, outlook, battle, session, build_role=build_role,
                              most=stage.draw_per_turn or 5)
        if dump is not None:
            dump_advice = {
                "kind": "play",
                "cards": [slot - 1 for slot in dump.selected],
                "role": dump.role,
                "expected": int(dump.points.to_integral_value()),
                "after": None,
                "zone": False,
                "keep_changes": True,
                "alternatives": [_play_dict(best, hand)] + advice["alternatives"][:1],
                "highlight": [hand[slot - 1]["box"] for slot in dump.selected],
                "unmodelled": advice["unmodelled"],
                "strategy": strategy,
                "off_attr_dump": True,
                "role_target": strategy["role_target"],
                "build_role": build_role,
                "aim_role": build_role or best.role,
                "reason_code": "off_attr_dump",
            }
            if outlook:
                dump_advice["outlook"] = outlook
            return dump_advice
    held_keys = {effects.name_key(n) for n in (session.get("insights") or ()) if isinstance(n, str)}
    has_last_stand = effects.name_key("背水の陣") in held_keys
    # 背水の陣 safe change-burn on stages: keep our made strong hand intact while emptying remaining changes for ×1.6.
    last_stand_roles = ROLE_RANK.get(best.role, 0) >= ROLE_RANK["straight"] if build_role == "straight" else ROLE_RANK.get(best.role, 0) >= ROLE_RANK["flush"]
    if (state["screen"] == "battle_stage" and has_last_stand and not uncertain and change_left and change_left > 0
            and not drawless and last_stand_roles and not reaches):
        keep_set = set(best.selected)
        junk = [slot for slot in range(1, len(cards) + 1) if slot not in keep_set and not cards[slot - 1].blocked]
        discard = _legal_change(junk, cards, rules)
        if discard:
            advice.update({"kind": "change", "cards": [slot - 1 for slot in discard], "role": None,
                           "expected": None, "after": None, "zone": False,
                           "keep": sorted(slot - 1 for slot in keep_set),
                           "highlight": [hand[slot - 1]["box"] for slot in discard], "keep_changes": False,
                           "aim_role": build_role or best.role, "reason_code": "last_stand_burn"})
            advice["alternatives"] = [_play_dict(best, hand)] + advice["alternatives"][:1]
            return advice
    weak = (state["screen"] == "battle_stage" and ROLE_RANK.get(best.role, 0) < ROLE_RANK["flush"] and confirm_left > 1
            and (need is None or projected < need))
    made_big = confirm_left > 1 and (
        ROLE_RANK.get(best.role, 0) >= ROLE_RANK["straight"] if build_role == "straight"
        else ROLE_RANK.get(best.role, 0) >= ROLE_RANK["flush"]
    )
    # Allow re-fishing an unboosted flush if we already hold a >=4-card boosted flush draw and fall short.
    draws = score.flush_draws(cards, rules)
    if not draws and boosted:
        by_pos: dict[str, list[int]] = {}
        for slot, c in enumerate(cards, 1):
            if not c.blocked and not c.debuffed and not c.wild:
                key = rules.position(c.position)
                if key in boosted:
                    by_pos.setdefault(key, []).append(slot)
        draws = [tuple(g) for g in by_pos.values() if 3 <= len(g) < len(cards)]
    if (made_big and best.role == "flush" and boosted and short and not drawless and build_role in (None, "flush")):
        scoring_pos = {rules.position(cards[slot - 1].position) for slot in best.scoring if not cards[slot - 1].wild}
        boosted_draw = any(
            len(d) >= 4 and all(cards[s - 1].wild or rules.position(cards[s - 1].position) in boosted for s in d)
            for d in draws
        )
        if not (scoring_pos & boosted) and boosted_draw:
            made_big = False
    # Allow re-fishing an unboosted flush when committed to Full House with a strong FH draw.
    has_fh_synergy = bool(held_keys & {effects.name_key(n) for n in ("シナジー共鳴", "フルポジション", "ゆとりと調和")})
    if made_big and best.role == "flush" and build_role == "full_house" and has_fh_synergy and short and not drawless:
        rank_counts = {}
        for c in cards:
            if not c.blocked and not c.debuffed:
                rank_counts[c.rank] = rank_counts.get(c.rank, 0) + 1
        multi = sorted(rank_counts.values(), reverse=True)
        if (multi and multi[0] >= 3) or (len(multi) >= 2 and multi[1] >= 2):
            made_big = False
    # Off-attribute stage turn: save ALL changes for a strictly higher-multiplier future turn
    # unless we have surplus changes (>= confirm_left) or a pure high_card hand.
    off_attr_low = (
        state["screen"] == "battle_stage" and confirm_left >= 2 and len(outlook) > 1
        and Decimal(str(outlook[0]["value"])) <= OFF_ATTR_RATIO * max(Decimal(str(o["value"])) for o in outlook[1:])
    )
    off_attr_save = (
        state["screen"] == "battle_stage" and confirm_left > 1 and change_left
        and len(outlook) > 1 and max(o["value"] for o in outlook[1:]) > outlook[0]["value"]
        and ((off_attr_low and change_left < confirm_left)
             or (change_left == 1 and ROLE_RANK.get(best.role, 0) > ROLE_RANK["high_card"]))
    )
    keep_last_change = (
        confirm_left >= 3
        and change_left == 1
        and (
            ROLE_RANK.get(best.role, 0) >= ROLE_RANK["three_kind"]
            or (bool(unmodelled) and ROLE_RANK.get(best.role, 0) >= ROLE_RANK["two_pair"])
        )
    )
    if off_attr_save and not drawless and not reaches:
        advice["keep_changes"] = True
    if (not drawless and stage.hidden_draw != "all" and change_left and change_left > 0 and not made_big and not keep_last_change and not off_attr_save
            and ((need is not None and not reaches and short) or weak)):
        candidates = roles.change_candidates(cards, rules, best, build_role, boosted, legal_fn=_legal_change)
        weight_sum = (sum(weights) if weights else Decimal(1)) / overstated
        success_need = None
        great_need = None
        if gap is not None:
            if tier == "success":
                success_need = Decimal(gap) / (1 / overstated if last else weight_sum)
                if nxt is not None:
                    great_need = Decimal(gap + nxt[1]) / (1 / overstated if last else weight_sum)
            elif tier == "great":
                great_need = Decimal(gap) / (1 / overstated if last else weight_sum)
        chosen = roles.evaluate_changes(
            cards, rules, candidates, deck=session.get("deck"),
            success_need=success_need, great_need=great_need,
            goal=strategy["goal"], build_role=build_role, role_target=strategy["role_target"], stage=stage, turn=turn,
        )
        if chosen is not None:
            discard = list(chosen["discard"])
            keep = set(chosen["keep"])
            aim = chosen["aim"] if chosen["aim"] not in ("cross", "core") else (build_role or "cross")
            advice.update({"kind": "change", "cards": [slot - 1 for slot in discard], "role": None,
                           "expected": None, "after": None, "zone": False,
                           "keep": sorted(slot - 1 for slot in keep),
                           "highlight": [hand[slot - 1]["box"] for slot in discard], "keep_changes": False,
                           "aim_role": aim})
            advice["alternatives"] = [_play_dict(best, hand)] + advice["alternatives"][:1]
    return advice
