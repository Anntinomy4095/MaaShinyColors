"""Visible-hand estimates for ordinary 283 Stage cards. No capture or input."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from itertools import combinations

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
        match = re.fullmatch(r"(!?)([SLON])(10|[2-9AJQK])", token)
        if match is None:
            raise ValueError(f"无法读取手牌 {token!r}。例 S10、LA、!O7")
        blocked, position, rank = match.groups()
        cards.append(Card(position, RANKS.index(rank) + 1, bool(blocked)))
    if len(cards) > 12:
        raise ValueError("当前原型最多处理 12 张可见手牌")
    return tuple(cards)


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
    return len(ranks) == 5 and (ranks == {1, 10, 11, 12, 13} or max(ranks) - min(ranks) == 4)


def _role(cards: tuple[Card, ...], rules: Rules) -> str | None:
    counts = sorted(Counter(card.rank for card in cards).values())
    n = len(cards)
    if n == 5:
        same_position = len({rules.position(card.position) for card in cards}) == 1
        if counts == [5]:
            return "flush_five" if same_position else "five_kind"
        if counts == [2, 3]:
            return "flush_house" if same_position else "full_house"
        if _straight({card.rank for card in cards}):
            return "straight_flush" if same_position else "straight"
        return "flush" if same_position else None
    return {(1,): "high_card", (2,): "pair", (2, 2): "two_pair",
             (3,): "three_kind", (4,): "four_kind" }.get(tuple(counts))


def best_plays(hand: tuple[Card, ...], rules: Rules = Rules(), *, limit: int = 3) -> list[Play]:
    """Rank visible selections. Extra cards can satisfy a five-card requirement but give no points."""
    if limit <= 0:
        return []
    available = tuple(i for i, card in enumerate(hand, 1) if not card.blocked)
    position_sense = {code: sum((value for position, value in rules.position_sense
                                if rules.position(position) == rules.position(code)), Decimal(0))
                      for code in POSITIONS}
    groups = {}
    for count in range(1, min(rules.confirm_max, len(available)) + 1):
        for slots in combinations(available, count):
            cards = tuple(hand[i - 1] for i in slots)
            role = _role(cards, rules)
            if role is None:
                continue
            technique, sense = ROLE_STATS[role]
            technique += rules.technique
            sense += rules.sense
            for card in cards:
                technique += card.technique + (rules.number_technique if card.number else 0)
                sense += position_sense[card.position] + (rules.number_sense if card.number else 0)
            technique = min(MAX_TECHNIQUE, technique)
            play = Play(slots, slots, role, technique, sense, Decimal(technique) * sense * rules.stage_multiplier)
            priority = (ROLE_PRIORITY.index(role), max(card.high_rank for card in cards))
            groups[slots] = priority, play

    plays = []
    for count in range(rules.confirm_min, min(rules.confirm_max, len(available)) + 1):
        for slots in combinations(available, count):
            # The game resolves the best-ranked role before applying bonuses, even if another role earns more.
            candidates = (groups[group] for n in range(1, count + 1)
                          for group in combinations(slots, n) if group in groups)
            _, best = max(candidates, key=lambda candidate: candidate[0])
            plays.append(Play(slots, best.scoring, best.role, best.technique, best.sense, best.points))
    plays.sort(key=lambda play: (-play.points, len(play.selected), play.selected))
    distinct = {}
    for play in plays:
        distinct.setdefault(play.scoring, play)
        if len(distinct) == limit:
            break
    return list(distinct.values())


def flush_draws(hand: tuple[Card, ...], rules: Rules = Rules()) -> list[tuple[int, ...]]:
    """Return visible four-card groups, with no claim about the next draw."""
    by_position: dict[str, list[int]] = {}
    for i, card in enumerate(hand, 1):
        if not card.blocked:
            by_position.setdefault(rules.position(card.position), []).append(i)
    return [tuple(slots) for slots in by_position.values() if len(slots) == 4 and rules.confirm_max >= 5]
