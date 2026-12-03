"""Visible-hand estimates for 283 Stage. No capture or input."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, replace
from decimal import Decimal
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

    @property
    def high_rank(self) -> int:
        return 14 if self.rank == 1 else self.rank

    @property
    def technique(self) -> int:
        return 11 if self.rank == 1 else min(self.rank, 10)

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
    if len(cards) > 12:
        raise ValueError("当前原型最多处理 12 张可见手牌")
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


@dataclass(frozen=True)
class Rules:
    merge: tuple[str, ...] = ()
    confirm_min: int = 1
    confirm_max: int = 5
    technique: int = 0
    sense: Decimal = Decimal(0)
    number_technique: int = 0
    number_sense: Decimal = Decimal(0)
    position_sense: tuple[tuple[str, Decimal], ...] = ()
    stage_multiplier: Decimal = Decimal(1)
    card_effects: tuple[CardEffect, ...] = ()
    turn_effects: tuple[TurnEffect, ...] = ()
    all_submitted_score: bool = False
    all_alphabet: bool = False
    flush_straight_size: int = 5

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


def _straight(ranks: set[int]) -> bool:
    high = (ranks - {1}) | {14} if 1 in ranks else ranks
    return min(max(ranks) - min(ranks), max(high) - min(high)) == len(ranks) - 1


def _positions_match(cards: tuple[Card, ...], rules: Rules) -> bool:
    return len({rules.position(card.position) for card in cards if not card.wild}) <= 1


def _role(cards: tuple[Card, ...], rules: Rules) -> str | None:
    counts = sorted(Counter(card.rank for card in cards).values())
    n = len(cards)
    same_position = n >= rules.flush_straight_size and _positions_match(cards, rules)
    if n == 5:
        if counts == [5]:
            return "flush_five" if same_position else "five_kind"
        if counts == [2, 3]:
            return "flush_house" if same_position else "full_house"
    if n >= rules.flush_straight_size:
        ranks = {card.rank for card in cards}
        if len(ranks) == n and _straight(ranks):
            if n >= 6:
                return "six_straight"
            return "straight_flush" if same_position else "straight"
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
        return any(_straight(set(ranks)) for ranks in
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
           hand: tuple[Card, ...], rules: Rules, position_sense: dict[str, Decimal]) -> Play:
    technique, base_sense = ROLE_STATS[role]
    technique += rules.technique
    sense = Decimal(base_sense) + rules.sense
    scoring_cards = role_cards
    if rules.all_submitted_score:
        scoring_cards = tuple(
            card for slot in selected for card in _rank_options(hand[slot - 1])[0]
        )
        scoring = selected
    for index, card in enumerate(scoring_cards):
        effects = [effect for effect in rules.card_effects if _card_effect_applies(effect, card, index == 0, rules)]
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
        for _ in range(repeats):
            sense = (sense + card.bonus_sense) * card.sense_multiplier + sense_after_photo
    for effect in rules.turn_effects:
        if effect.max_submitted is not None and len(selected) > effect.max_submitted:
            continue
        if effect.roles and not any(_contains_role(role_cards, included, rules) for included in effect.roles):
            continue
        if effect.op == "add_technique":
            technique += int(effect.value)
        elif effect.op == "add_sense":
            sense += effect.value
        else:
            sense *= effect.value
    technique = min(MAX_TECHNIQUE, technique)
    return Play(selected, tuple(dict.fromkeys(scoring)), role, technique, sense,
                Decimal(technique) * sense * rules.stage_multiplier)


def best_plays(hand: tuple[Card, ...], rules: Rules = Rules(), *, limit: int = 3) -> list[Play]:
    """Rank visible selections after resolving the highest-ranked role in each one."""
    if limit <= 0:
        return []
    available = tuple(i for i, card in enumerate(hand, 1) if not card.blocked)
    rank_options = {slot: _rank_options(hand[slot - 1]) for slot in available}
    position_sense = {code: sum((value for position, value in rules.position_sense
                                if rules.position(position) == rules.position(code)), Decimal(0))
                      for code in POSITIONS}
    groups = {}
    for count in range(1, min(rules.confirm_max, len(available)) + 1):
        for slots in combinations(available, count):
            for options in product(*(rank_options[slot] for slot in slots)):
                cards = tuple(card for pair in options for card in pair)
                role = _role(cards, rules)
                if role is None:
                    continue
                priority = (ROLE_PRIORITY.index(role), max(card.high_rank for card in cards), len(cards))
                if slots not in groups or priority > groups[slots][0]:
                    scoring = tuple(slot for slot, parts in zip(slots, options) for _ in parts)
                    groups[slots] = priority, scoring, cards, role

    plays = []
    for count in range(rules.confirm_min, min(rules.confirm_max, len(available)) + 1):
        for slots in combinations(available, count):
            # The game resolves the best-ranked role before applying bonuses, even if another role earns more.
            candidates = (groups[group] for n in range(1, count + 1)
                          for group in combinations(slots, n) if group in groups)
            _, scoring, cards, role = max(candidates, key=lambda candidate: candidate[0])
            plays.append(_score(slots, scoring, cards, role, hand, rules, position_sense))
    plays.sort(key=lambda play: (-play.points, len(play.selected), play.selected))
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
