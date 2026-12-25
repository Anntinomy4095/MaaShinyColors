"""Compare complete 283 Stage insight sets on identical, reproducible hands. No game input."""
from __future__ import annotations

from functools import lru_cache

from agent.core import stage283_effects as effects
from agent.core import stage283_score as score

# First eight cards are the baseline. Extra cards model a larger starting hand.
# Mix raw merged-suit draws, post-exchange S2-S4 Number Flushes, all-SL retained-card Flushes
# (so 溢れる星と月 / 眩い新星と太陽 trigger realistically), a mixed Four-Kind / Full-House hand,
# and last-turn zero-exchange Flush hands.
_FLUSH_SAMPLES = (
    # 2 raw mixed hands where 星と月 / 繋がる心 turn a weak draw into a 5-card SL Flush
    ("S10 L9 S7 L5 S3 OQ NJ O5 L8 N9", 5, 2, 44, 650, ()),
    ("S9 L8 S6 OQ NK N4 L3 S2 L10 O4", 4, 1, 36, 520, ("pair",)),
    # 2 post-exchange S2-S4 SL Number Flushes (left>=2, changes=0)
    ("S10 S8 S6 S5 S2 L4 L7 OQ L9 N3", 3, 0, 28, 420, ("flush", "pair")),
    ("S9 S7 L6 L4 S3 L2 O8 N5 L10 O3", 2, 0, 24, 380, ("flush",)),
    # 2 post-exchange SL Number Flushes whose retained 3 cards are ALL S/L (溢れる星と月 / 眩い新星と太陽)
    ("S10 S8 S6 L5 L2 S4 L7 S9 L3 SA", 3, 0, 22, 480, ("flush", "pair")),
    ("S9 S7 L6 L4 S3 L2 L8 S5 L10 S4", 2, 0, 18, 560, ("flush", "two_pair")),
    # The full house must exist in the first eight cards, not only with a hand-size upgrade.
    ("SA LA O9 N9 L8 S4 N3 L9 N4 O2", 3, 1, 30, 450, ("two_pair", "pair")),
    # 1 last-turn S4 Flush hand (left=1, changes=0) with realistic weight 0.85
    ("SJ S9 L7 L5 S4 L3 OQ S2 L8 N6", 1, 0, 16, 600, ("flush", "pair")),
)
_SAMPLES = _FLUSH_SAMPLES  # backwards-compatible alias

_FULL_HOUSE_SAMPLES = (
    # 4-suit number Full Houses (trigger フルポジション + シナジー共鳴 + ゆとりと調和 + シンメトリー)
    ("S8 L8 O8 S5 N5 L3 OQ NK S4 L2", 5, 1, 40, 620, ()),
    ("S9 L9 N9 O4 S4 L6 OQ NJ S2 L3", 4, 0, 34, 520, ("full_house", "pair")),
    ("S10 O10 N10 S7 L7 O3 L2 N5 S6 L8", 3, 0, 28, 450, ("full_house", "two_pair")),
    ("S6 L6 O6 N2 S2 L4 O9 SK S8 L3", 3, 0, 24, 480, ("full_house",)),
    # Trips + pair + extra matching number ranks in retained cards
    ("S4 L4 N4 O3 S3 L4 S8 L8 O5 N2", 2, 0, 22, 500, ("full_house", "three_kind")),
    # Two-pair & trips draws (with hand-size +1 completing Full House)
    ("SA LA O9 N9 L8 S4 N3 L9 N4 O2", 3, 1, 30, 420, ("two_pair", "pair")),
    ("S7 L7 O7 S2 N2 L10 O5 S9 L3 O4", 2, 0, 18, 560, ("full_house", "pair")),
    # Last-turn Full House (weight 0.85)
    ("S8 L8 O8 N6 S6 L3 O2 NK S4 L5", 1, 0, 14, 600, ("full_house", "pair")),
)

_STRAIGHT_SAMPLES = (
    # Number straights (4-8 for 残光, mixed suits for フルポジション crossover)
    ("S4 L5 O6 N7 S8 L2 OQ NK S3 L9", 5, 1, 40, 600, ()),
    ("S5 L6 O7 N8 L9 S2 OQ NJ S4 L3", 4, 0, 34, 520, ("straight",)),
    ("S3 L4 O5 N6 S7 O10 LQ NJ S2 L8", 3, 0, 28, 450, ("straight", "pair")),
    # A-low & A-high straights
    ("SA L2 O3 N4 S5 OQ NJ S8 L7 O6", 3, 0, 24, 480, ("straight",)),
    ("S10 LJ OQ NK SA L2 O5 S4 L3 N7", 2, 0, 22, 540, ("straight",)),
    # 4-card / gap-1 straight draws (繋がる心 / 間を埋めるアドリブ)
    ("S3 L4 O6 N7 S9 L2 OQ NK S5 L8", 3, 1, 30, 430, ("pair",)),
    ("S6 L7 O8 N9 S2 L4 OQ NJ S5 L10", 2, 0, 18, 520, ("straight",)),
    # Last-turn straight (weight 0.85)
    ("S5 L6 O7 N8 S9 L2 OQ NK S4 L3", 1, 0, 14, 600, ("straight", "pair")),
)

_MIXED_SAMPLES = (
    # Balanced cross-archetype pool for uncommitted "auto" insight comparison
    ("S10 L9 S7 L5 S3 OQ NJ O5 L8 N9", 5, 2, 44, 620, ()),             # raw mixed SL draw
    ("S10 S8 S6 S5 S2 L4 L7 OQ L9 N3", 3, 0, 28, 450, ("flush", "pair")),   # made SL flush
    ("S10 S8 S6 L5 L2 S4 L7 S9 L3 SA", 3, 0, 22, 500, ("flush", "pair")),   # retained SL flush
    ("S8 L8 O8 S5 N5 L3 OQ NK S4 L2", 4, 0, 32, 520, ("full_house", "pair")),  # 4-suit FH
    ("SA LA O9 N9 L8 S4 N3 L9 N4 O2", 3, 1, 30, 440, ("two_pair", "pair")),  # FH/trips+2p
    ("S4 L5 O6 N7 S8 L2 OQ NK S3 L9", 3, 0, 26, 480, ("straight",)),         # number straight
    ("S3 L4 O6 N7 S9 L2 OQ NK S5 L8", 2, 1, 20, 460, ("pair",)),             # gutshot/gap straight
    ("S2 S3 S4 S8 L8 N9 O9 O5 L6 N7", 1, 0, 16, 580, ("flush", "full_house", "straight")),  # cross-role last turn
)

_BANKS = {
    "flush": _FLUSH_SAMPLES,
    "full_house": _FULL_HOUSE_SAMPLES,
    "straight": _STRAIGHT_SAMPLES,
    "mixed": _MIXED_SAMPLES,
}

_SL_NAMES = {effects.name_key(n) for n in ("ポジション：星と月", "ポジション：ステラ", "ポジション：ルーナ", "溢れる星と月")}
_ON_NAMES = {effects.name_key(n) for n in ("ポジション：太陽と新星", "ポジション：ソール", "ポジション：ノヴァ", "眩い新星と太陽")}


def _family_of(names: tuple[str, ...]) -> str | None:
    keys = {effects.name_key(n) for n in names if isinstance(n, str) and n}
    sl = sum(1 for k in _SL_NAMES if k in keys) + int(effects.name_key("ポジション：星と月") in keys)
    on = sum(1 for k in _ON_NAMES if k in keys) + int(effects.name_key("ポジション：太陽と新星") in keys)
    if sl > on:
        return "SL"
    if on > sl:
        return "ON"
    return None


def _deck_key(deck: dict | None) -> tuple[int, int | None]:
    if not isinstance(deck, dict):
        return (0, None)
    deleted = deck.get("deleted") if type(deck.get("deleted")) is int and deck.get("deleted") >= 0 else 0
    added = len(deck["added"]) if isinstance(deck.get("added"), list) else 0
    bonus = deck.get("bonus_cards") if type(deck.get("bonus_cards")) is int and deck.get("bonus_cards") >= 0 else None
    return (deleted - added, bonus)


@lru_cache(maxsize=16)
def _hands(family: str | None = None, role: str = "flush"):
    bank = _BANKS.get(role, _FLUSH_SAMPLES)
    if family == "SL":
        rotations = ("SLON", "LSNO")
    elif family == "ON":
        rotations = ("ONSL", "NOLS")
    else:
        rotations = ("SLON", "LSNO", "ONSL", "NOLS")
    return tuple((score.parse_hand(text.translate(str.maketrans("SLON", suits))), *context[1:], damage_per_turn)
                 for i, (text, *_) in enumerate(bank)
                 for suits in rotations
                 for context, damage_per_turn in ((bank[i], 0), (bank[(i + 3) % len(bank)], 30)))


def _score_set(names: tuple[str, ...], family: str | None, deck_key: tuple[int, int | None], season: int | None,
               role: str = "flush") -> float | None:
    table = effects.lookup(effects.load_catalog())
    if any(name not in table for name in names) or len({table[name]["id"] for name in names}) != len(names):
        return None
    operations = [e for name in names for e in table[name]["effects"]]

    def delta(op):
        return sum(e["value"] for e in operations if e["op"] == op)

    size = min(10, 8 + delta("change_initial_hand_size"))
    swaps = delta("change_exchange_limit")
    confirms = delta("change_confirm_limit")
    # Model the battle policy burning its final exchange to trigger zero-exchange multipliers (e.g. 背水の陣).
    has_zero_swap_mul = any(
        e.get("op") == "multiply_sense" and (e.get("when") or {}).get("exchanges_left", {}).get("lte") == 0
        for e in operations
    )
    net_removed, bonus_cards = deck_key
    if bonus_cards is None:
        # Only missing telemetry uses a sample baseline; a recorded zero is evidence.
        bonus_cards = 4 if season is not None and season >= 3 else 0
    total = 0.0
    best_by_hand = {}
    for hand, left, changes, pile, exp, roles, damage_per_turn in _hands(family, role):
        context = {
            "draw_pile_count": max(0, pile - net_removed),
            "experience": exp,
            "scored_roles": roles,
            "library_shortfall": max(0, net_removed),
            "library_cards_with_bonus": bonus_cards,
            # Compare ordinary hands with the documented 30-damage stage. This is a sensitivity
            # sample, not a claim that half the actual stages apply damage.
            "segment_mental_damage": damage_per_turn * (5 - left),
        }
        effective_changes = 0 if (has_zero_swap_mul and changes + swaps >= 0) else max(0, changes + swaps)
        options, missing = effects.rule_options(names, confirm_left=left, changes_left=effective_changes,
                                                owned_count=len(names), battle=context, strict=False)
        if missing:
            return None
        rules = score.Rules(**options)
        key = (hand, rules)
        if key not in best_by_hand:
            best_by_hand[key] = score.best_plays(hand[:size], rules, limit=1)[0]
        best = best_by_hand[key]
        # Aggregate points, so a weak high-card baseline cannot dominate the comparison.
        total += float(best.points) * (0.85 if left == 1 else 1.0)
    return total * (5 + confirms) / 5


@lru_cache(maxsize=1024)
def _portfolio_cached(names: tuple[str, ...], family: str | None, deck_key: tuple[int, int | None],
                      season: int | None, role: str = "flush") -> float | None:
    return _score_set(names, family, deck_key, season, role)


def portfolio(names: tuple[str, ...], *, deck: dict | None = None, season: int | None = None,
              role: str | None = None) -> float | None:
    """Relative sample performance, not projected points. Unobservable effects never justify a sale."""
    names = tuple(names)
    bank = role if role in _BANKS else "flush"
    return _portfolio_cached(names, _family_of(names), _deck_key(deck), season, bank)


def role_portfolios(names: tuple[str, ...], *, deck: dict | None = None,
                    season: int | None = None) -> dict[str, float | None]:
    """Compare the same insight set across flush, full_house, and straight prototype banks."""
    names = tuple(names)
    fam = _family_of(names)
    dk = _deck_key(deck)
    return {
        "flush": _portfolio_cached(names, fam, dk, season, "flush"),
        "full_house": _portfolio_cached(names, None, dk, season, "full_house"),
        "straight": _portfolio_cached(names, None, dk, season, "straight"),
    }


def gains(held, name, *, full, deck: dict | None = None, season: int | None = None, role: str | None = None):
    """(slot removed, relative percentage) in actual slot order. A learned insight goes at the right.

    Evaluate before and after on the identical (family, role) hand set so commits and replacements are
    compared apples-to-apples without suit or archetype drift.
    """
    held = tuple(held)
    if name in held:
        return []
    deck_key = _deck_key(deck)
    bank = role if role in _BANKS else "flush"
    result = []
    for i in range(len(held)) if full else (None,):
        kept = held if i is None else held[:i] + held[i + 1:]
        candidate = (*kept, name)
        # Keep identical hands for before & after: use held's family when committed, else candidate's family.
        fam = _family_of(held) or _family_of(candidate) if bank in ("flush", "mixed") else None
        before = _portfolio_cached(held, fam, deck_key, season, bank)
        if not before:
            return []
        after = _portfolio_cached(candidate, fam, deck_key, season, bank)
        if after is not None:
            result.append((i, round(100 * (after / before - 1), 1)))
    return result


MIN_UPGRADE = 5   # small sample differences are not worth paying to forget an insight
