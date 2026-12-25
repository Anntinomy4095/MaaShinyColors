"""Visible-hand estimates for 283 Stage. No capture or input."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, replace
from decimal import Decimal
from functools import lru_cache
from itertools import combinations, product

POSITIONS = "SLON"  # Stella, Luna, Sol, Nova
RANKS = ("A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K")
ROLE_STATS = {
    "high_card": (10, 1),
    "pair": (20, 2),
    "two_pair": (40, 2),
    "three_kind": (60, 3),
    "straight": (70, 4),
    "flush": (80, 4),
    "full_house": (90, 4),
    "four_kind": (150, 7),
    "straight_flush": (200, 10),
    "six_straight": (200, 10),
    "five_kind": (250, 12),
    "flush_house": (300, 14),
    "flush_five": (350, 16),
}
ROLE_PRIORITY = tuple(ROLE_STATS)
MAX_TECHNIQUE = 999


@dataclass(frozen=True)
class Card:
    position: str
    rank: int
    blocked: bool = False
    second_rank: int | None = None
    wild: bool = False
    retrigger: bool = False
    bonus_technique: int = 0
    bonus_sense: Decimal = Decimal(0)
    sense_multiplier: Decimal = Decimal(1)
    # Red-ring debuff: the card still forms the role, but adds nothing itself (S2 stage, Dec 2 frame 1132:
    # a debuffed full house preview 90 x 4 x Vi 2 scored exactly 1,800, i.e. role technique x role+insight sense).
    debuffed: bool = False
    technique_loss: int = 0   # stage effect 「…から得られるテクニックが減少していく」 on this turn

    @property
    def high_rank(self) -> int:
        return 14 if self.rank == 1 else self.rank

    @property
    def technique(self) -> int:
        return max(0, (11 if self.rank == 1 else min(self.rank, 10)) - self.technique_loss)

    @property
    def number(self) -> bool:
        return 2 <= self.rank <= 10


def parse_hand(text: str) -> tuple[Card, ...]:
    cards = []
    for token in re.split(r"[\s,，]+", text.strip().upper()):
        match = re.fullmatch(
            r"(!?)([SLON])(10|[2-9AJQK])(?:(W|R)|/(10|[2-9AJQK])|\+T([0-9]+)|(\+S|X)([0-9]+(?:\.[0-9]+)?))?",
            token,
        )
        if match is None:
            raise ValueError(f"无法读取手牌 {token!r}。附加效果例 S7+t20、S7+s4、S7x1.4、S7r、S7w、S7/8")
        blocked, position, rank, flag, second, technique, sense_op, sense = match.groups()
        if sense_op == "X" and Decimal(sense) <= 0:
            raise ValueError("照片卡感性倍率须大于零")
        cards.append(Card(position, RANKS.index(rank) + 1, bool(blocked),
                          second_rank=RANKS.index(second) + 1 if second else None,
                          wild=flag == "W", retrigger=flag == "R", bonus_technique=int(technique or 0),
                          bonus_sense=Decimal(sense) if sense_op == "+S" else Decimal(0),
                          sense_multiplier=Decimal(sense) if sense_op == "X" else Decimal(1)))
    if len(cards) > 20:
        raise ValueError("最多处理 20 张可见手牌")
    return tuple(cards)


@dataclass(frozen=True)
class CardEffect:
    op: str
    value: Decimal
    ranks: tuple[int, ...] = ()
    rank_class: str | None = None
    position: str | None = None
    first: bool = False


@dataclass(frozen=True)
class TurnEffect:
    op: str
    value: Decimal
    roles: tuple[str, ...] = ()
    max_submitted: int | None = None
    per_retained_ranks: tuple[int, ...] = ()
    per_lowest_retained: bool = False
    prior_role: bool = False
    retained_positions: tuple[str, ...] = ()
    role_positions: tuple[str, ...] = ()
    min_scoring_rank_sum: int | None = None
    source: str | None = None   # catalogue name of the 心得, for the order trial


@dataclass(frozen=True)
class Rules:
    merge: tuple[str, ...] = ()
    confirm_min: int = 1
    confirm_max: int = 5
    technique: int = 0
    sense: Decimal = Decimal(0)
    number_technique: int = 0
    number_sense: Decimal = Decimal(0)
    same_rank_technique: int = 0
    same_rank_sense: Decimal = Decimal(0)
    position_sense: tuple[tuple[str, Decimal], ...] = ()
    stage_multiplier: Decimal = Decimal(1)
    card_effects: tuple[CardEffect, ...] = ()
    turn_effects: tuple[TurnEffect, ...] = ()
    all_submitted_score: bool = False
    all_alphabet: bool = False
    flush_straight_size: int = 5
    straight_gap: int = 0
    scored_roles: tuple[str, ...] = ()
    rank_sum_max: int | None = None   # stage effect 「選んだフォトカードの合計ランクが30以下でないと確定できない」 (A = 1)
    forced_slots: tuple[int, ...] = ()   # 1-based slots forced selected (「手札からランダムに…強制的に選ばれる」)
    same_rank_linked: bool = False       # stage effect 「選んだフォトカードと同ランクのフォトカードが強制的に選択される」

    def __post_init__(self):
        if not 1 <= self.confirm_min <= self.confirm_max <= 5:
            raise ValueError("确定张数须在 1–5 之间")

    def position(self, code: str) -> str:
        return next((pair for pair in self.merge if code in pair), code)


@dataclass(frozen=True)
class Play:
    selected: tuple[int, ...]  # 1-based slots, left to right
    scoring: tuple[int, ...]
    role: str
    technique: int
    sense: Decimal
    points: Decimal


def _straight(ranks: set[int], gap: int = 0) -> bool:
    high = (ranks - {1}) | {14} if 1 in ranks else ranks
    if gap:
        for values in (ranks, high):
            ordered = sorted(values)
            if all(b - a <= 1 + gap for a, b in zip(ordered, ordered[1:])):
                return True
        return False
    return min(max(ranks) - min(ranks), max(high) - min(high)) == len(ranks) - 1


def _positions_match(cards: tuple[Card, ...], rules: Rules) -> bool:
    return len({rules.position(card.position) for card in cards if not card.wild}) <= 1


def _role(cards: tuple[Card, ...], rules: Rules) -> str | None:
    n = len(cards)
    return _role_of(tuple(sorted([card.rank for card in cards])),
                    n >= rules.flush_straight_size and _positions_match(cards, rules),
                    rules.flush_straight_size, rules.straight_gap)


@lru_cache(maxsize=65536)
def _role_of(ordered: tuple[int, ...], same_position: bool, size: int, gap: int) -> str | None:
    counts = sorted(Counter(ordered).values())
    n = len(ordered)
    if n == 5:
        if counts == [5]:
            return "flush_five" if same_position else "five_kind"
        if counts == [2, 3]:
            return "flush_house" if same_position else "full_house"
    if n >= size:
        ranks = set(ordered)
        if len(ranks) == n and _straight(ranks):
            if n >= 6:
                return "six_straight"
            return "straight_flush" if same_position else "straight"
        if gap and len(ranks) == n and _straight(ranks, gap):
            # The catalogue grants the gap to straight and six_straight only, not straight_flush.
            if n >= 6:
                return "six_straight"
            if not same_position:
                return "straight"
        if same_position:
            return "flush"
    return {(1,): "high_card", (2,): "pair", (2, 2): "two_pair",
             (3,): "three_kind", (4,): "four_kind"}.get(tuple(counts))


def _rank_options(card: Card) -> tuple[tuple[Card, ...], ...]:
    if card.second_rank is None:
        return ((card,),)
    first = replace(card, second_rank=None)
    second = replace(first, rank=card.second_rank)
    return tuple(dict.fromkeys(((first, second), (first,), (second,))))


def _contains_role(cards: tuple[Card, ...], role: str, rules: Rules) -> bool:
    counts = sorted(Counter(card.rank for card in cards).values(), reverse=True)
    if role == "two_pair":
        return len(counts) >= 2 and counts[1] >= 2
    if role == "full_house":
        return len(counts) >= 2 and counts[0] >= 3 and counts[1] >= 2
    if role == "straight":
        return any(_straight(set(ranks), rules.straight_gap) for ranks in
                   combinations({card.rank for card in cards}, rules.flush_straight_size))
    if role == "flush":
        return any(_positions_match(group, rules) for group in combinations(cards, rules.flush_straight_size))
    return counts[0] >= {"pair": 2, "three_kind": 3, "four_kind": 4}[role]


def _card_effect_applies(effect: CardEffect, card: Card, first: bool, rules: Rules) -> bool:
    if effect.first and not first:
        return False
    if effect.ranks and card.rank not in effect.ranks:
        return False
    if effect.rank_class == "number" and not card.number:
        return False
    if effect.rank_class == "alphabet" and card.number and not rules.all_alphabet:
        return False
    return effect.position is None or (
        not card.wild and rules.position(card.position) == rules.position(effect.position)
    )


def _score(selected: tuple[int, ...], scoring: tuple[int, ...], role_cards: tuple[Card, ...], role: str,
           hand: tuple[Card, ...], rules: Rules, position_sense: dict[str, Decimal], trace: dict | None = None) -> Play:
    technique, base_sense = ROLE_STATS[role]
    technique += rules.technique
    sense = Decimal(base_sense) + rules.sense
    scoring_cards = role_cards
    if rules.all_submitted_score:
        scoring_cards = tuple(
            card for slot in selected for card in _rank_options(hand[slot - 1])[0]
        )
        scoring = selected
    previous_rank = None
    for card in scoring_cards:
        if card.debuffed:
            continue
        effects = [effect for effect in rules.card_effects if _card_effect_applies(effect, card, previous_rank is None, rules)]
        repeats = 1 + sum(int(effect.value) for effect in effects if effect.op == "add_retriggers")
        repeats *= 2 if card.retrigger else 1
        technique_add = card.technique + card.bonus_technique
        sense_add = Decimal(0) if card.wild else position_sense[card.position]
        if card.number:
            technique_add += rules.number_technique
            sense_add += rules.number_sense
        technique_add += sum(int(effect.value) for effect in effects if effect.op == "add_technique")
        sense_after_photo = sense_add + sum(effect.value for effect in effects if effect.op == "add_sense")
        technique += technique_add * repeats
        # The previous scoring event includes retriggers. A card with a red ring emits no event.
        if rules.same_rank_technique:
            technique += (repeats - 1 + int(previous_rank == card.rank)) * rules.same_rank_technique
        for repeat in range(repeats):
            sense = (sense + card.bonus_sense) * card.sense_multiplier + sense_after_photo
            if rules.same_rank_sense and (repeat or previous_rank == card.rank):
                sense += rules.same_rank_sense
        previous_rank = card.rank
    retained = None
    if trace is not None:
        trace.update(sense=sense, steps=[])
    for effect in rules.turn_effects:
        if effect.prior_role and role not in rules.scored_roles:
            continue
        if effect.max_submitted is not None and len(selected) > effect.max_submitted:
            continue
        if effect.roles and not any(_contains_role(role_cards, included, rules) for included in effect.roles):
            continue
        if effect.role_positions:
            needed = {rules.position(p) for p in effect.role_positions}
            covered = {rules.position(c.position) for c in role_cards if not c.wild}
            wilds = sum(1 for c in role_cards if c.wild)
            if len(needed - covered) > wilds:
                continue
        if retained is None and (effect.retained_positions or effect.per_retained_ranks or effect.per_lowest_retained):
            retained = tuple(card for slot, card in enumerate(hand, 1) if slot not in selected and not card.debuffed)
        if effect.retained_positions:
            if not retained or not all(
                c.wild or any(rules.position(c.position) == rules.position(p) for p in effect.retained_positions)
                for c in retained
            ):
                continue
        if effect.min_scoring_rank_sum is not None and sum(c.rank for c in scoring_cards if not c.debuffed) < effect.min_scoring_rank_sum:
            continue
        if effect.per_retained_ranks or effect.per_lowest_retained:
            if effect.per_retained_ranks:
                cnt = sum(1 for c in retained if c.rank in effect.per_retained_ranks)
            else:
                cnt = min((c.rank for c in retained), default=0)
            if cnt <= 0:
                continue
            amount = effect.value * cnt + (effect.op == "multiply_sense")
        else:
            amount = effect.value
        if effect.op == "add_technique":
            technique += int(amount)
        elif effect.op == "add_sense":
            sense += amount
        else:
            sense *= amount
        if trace is not None and effect.op != "add_technique":
            trace["steps"].append((effect.source, "add" if effect.op == "add_sense" else "mul", amount))
    technique = min(MAX_TECHNIQUE, technique)
    return Play(selected, tuple(dict.fromkeys(scoring)), role, technique, sense,
                Decimal(technique) * sense * rules.stage_multiplier)


def score_selection(hand: tuple[Card, ...], slots: tuple[int, ...], rules: Rules = Rules(),
                    trace: dict | None = None) -> Play | None:
    """The play for exactly these 1-based ``slots`` (the game's role resolution, as in ``best_plays``). ``trace`` gets
    the sense before the whole-hand 心得 and their sense steps in order."""
    slots = tuple(sorted(slots))
    if (not rules.confirm_min <= len(slots) <= rules.confirm_max or len(set(slots)) != len(slots)
            or any(not 1 <= slot <= len(hand) or hand[slot - 1].blocked for slot in slots)):
        return None
    if not _rank_sum_ok(hand, slots, rules) or not _selection_constraints_ok(hand, slots, rules):
        return None
    position_sense = {code: sum((value for position, value in rules.position_sense
                                if rules.position(position) == rules.position(code)), Decimal(0))
                      for code in POSITIONS}
    best = None
    for n in range(1, len(slots) + 1):
        for group in combinations(slots, n):
            for options in product(*(_rank_options(hand[slot - 1]) for slot in group)):
                cards = tuple(card for pair in options for card in pair)
                role = _role(cards, rules)
                if role is None:
                    continue
                priority = (ROLE_PRIORITY.index(role), max(card.high_rank for card in cards), len(cards))
                if best is None or priority > best[0]:
                    best = priority, tuple(slot for slot, parts in zip(group, options) for _ in parts), cards, role
    if best is None:
        return None
    _, scoring, cards, role = best
    return _score(slots, scoring, cards, role, hand, rules, position_sense, trace)


def _rank_sum_ok(hand: tuple[Card, ...], slots, rules: Rules) -> bool:
    return rules.rank_sum_max is None or sum(hand[slot - 1].rank for slot in slots) <= rules.rank_sum_max


def _selection_constraints_ok(hand: tuple[Card, ...], slots, rules: Rules) -> bool:
    chosen = set(slots)
    if rules.forced_slots and not chosen.issuperset(rules.forced_slots):
        return False
    if rules.same_rank_linked:
        chosen_ranks = {hand[s - 1].rank for s in chosen}
        for idx, card in enumerate(hand, 1):
            if not card.blocked and card.rank in chosen_ranks and idx not in chosen:
                return False
    return True


def best_plays(hand: tuple[Card, ...], rules: Rules = Rules(), *, limit: int | None = 3,
               distinct_scoring: bool = True) -> list[Play]:
    """Rank visible selections. A role-restricted stage needs every distinct scoring hand (limit=None)."""
    if limit is not None and limit <= 0:
        return []
    available = tuple(i for i, card in enumerate(hand, 1) if not card.blocked)
    rank_options = {slot: _rank_options(hand[slot - 1]) for slot in available}
    position_sense = {code: sum((value for position, value in rules.position_sense
                                if rules.position(position) == rules.position(code)), Decimal(0))
                      for code in POSITIONS}
    # Only these make a score depend on more than the scoring cards; otherwise every selection around the same role
    # shares one score (a 9-card hand: 381 selections, far fewer roles).
    by_selection = rules.all_submitted_score or any(
        e.max_submitted is not None or e.retained_positions or e.per_retained_ranks or e.per_lowest_retained
        for e in rules.turn_effects)
    scored: dict[tuple, Play] = {}
    groups = {}
    single = all(len(options) == 1 for options in rank_options.values())
    for count in range(1, min(rules.confirm_max, len(available)) + 1):
        for slots in combinations(available, count):
            for options in (((),) if single else product(*(rank_options[slot] for slot in slots))):
                cards = tuple([hand[slot - 1] for slot in slots] if single else [card for pair in options for card in pair])
                role = _role(cards, rules)
                if role is None:
                    continue
                priority = (ROLE_PRIORITY.index(role), max([card.high_rank for card in cards]), len(cards))
                if slots not in groups or priority > groups[slots][0]:
                    scoring = slots if single else tuple(slot for slot, parts in zip(slots, options) for _ in parts)
                    groups[slots] = priority, scoring, cards, role, (count, slots)

    # Best role inside each selection, from the selections one card smaller.
    for count in range(1, min(rules.confirm_max, len(available)) + 1):
        for slots in combinations(available, count):
            found = groups.get(slots)
            if count > 1:
                for i in range(count):
                    inner = groups[slots[:i] + slots[i + 1:]]
                    if found is None or inner[0] > found[0] or (inner[0] == found[0] and inner[4] < found[4]):
                        found = inner
            groups[slots] = found
    plays = []
    for count in range(rules.confirm_min, min(rules.confirm_max, len(available)) + 1):
        for slots in combinations(available, count):
            if not _rank_sum_ok(hand, slots, rules) or not _selection_constraints_ok(hand, slots, rules):
                continue
            # The game resolves the best-ranked role before applying bonuses, even if another role earns more.
            _, scoring, cards, role, _ = groups[slots]
            if by_selection:
                plays.append(_score(slots, scoring, cards, role, hand, rules, position_sense))
                continue
            key = scoring, cards
            if key not in scored:
                scored[key] = _score(slots, scoring, cards, role, hand, rules, position_sense)
            elif distinct_scoring:
                continue        # the first selection of a scoring set is its smallest one, the one kept below
            plays.append(replace(scored[key], selected=slots))
    plays.sort(key=lambda play: (-play.points, len(play.selected), play.selected))
    if not distinct_scoring:
        return plays[:limit]
    distinct = {}
    for play in plays:
        distinct.setdefault(play.scoring, play)
        if len(distinct) == limit:
            break
    return list(distinct.values())


def flush_draws(hand: tuple[Card, ...], rules: Rules = Rules()) -> list[tuple[int, ...]]:
    """Return visible groups that need one more matching rank."""
    by_position: dict[str, list[int]] = {}
    wild = []
    for i, card in enumerate(hand, 1):
        if card.blocked:
            continue
        if card.wild:
            wild.append(i)
        else:
            by_position.setdefault(rules.position(card.position), []).append(i)
    draws = []
    for matching in by_position.values():
        slots = tuple(sorted(matching + wild))
        rank_count = sum(1 + (hand[slot - 1].second_rank is not None) for slot in slots)
        if rank_count == rules.flush_straight_size - 1 and len(slots) < rules.confirm_max:
            draws.append(slots)
    return draws
