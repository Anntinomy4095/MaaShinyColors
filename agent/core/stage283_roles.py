"""283 Stage adaptive role strategy: 4-layer model (role_target / build_role / locked_role / aim_role) and
multi-archetype exchange evaluation. Pure Python, zero I/O, zero game input.

Reference:
"""
from __future__ import annotations

import random
from collections import Counter
from decimal import Decimal
from itertools import combinations, product

from agent.core import stage283_effects as effects
from agent.core import stage283_score as score
from agent.core import stage283_stage_effects as stage_effects

ROLE_TARGETS = ("auto", "flush", "full_house", "straight")
BUILD_ROLES = ("flush", "full_house", "straight")
_ARCHETYPE_MATCH = {
    "flush": frozenset(("flush", "straight_flush", "flush_house", "flush_five")),
    "full_house": frozenset(("full_house", "flush_house", "four_kind", "five_kind", "flush_five")),
    "straight": frozenset(("straight", "straight_flush", "six_straight")),
}
_RANK_OF = {name: i for i, name in enumerate(score.RANKS, 1)}
_SL = frozenset(("S", "L"))
_ON = frozenset(("O", "N"))
_SUIT_ORDER = {ch: i for i, ch in enumerate(score.POSITIONS)}
_SHARED_SEED = 28302
_TIE_MARGIN = Decimal("0.05")
_COMMIT_MIN_SCORE = 1.5
_COMMIT_LEAD_GAP = 1.5
_TIE_BREAK_RATIO = 1.05

_FLUSH_WEIGHTS = {
    effects.name_key(k): v for k, v in (
        ("ポジション：星と月", 3.0),
        ("ポジション：太陽と新星", 3.0),
        ("完璧な統一感", 3.0),
        ("溢れる星と月", 2.0),
        ("眩い新星と太陽", 2.0),
        ("輝くワントーン", 2.0),
        ("Grow to Glow", 2.0),
        ("ポジション：ステラ", 1.5),
        ("ポジション：ルーナ", 1.5),
        ("ポジション：ソール", 1.5),
        ("ポジション：ノヴァ", 1.5),
        ("繋がる心", 1.0),
        ("流れるような熱視線", 1.0),
    )
}
_FULL_HOUSE_WEIGHTS = {
    effects.name_key(k): v for k, v in (
        ("シナジー共鳴", 3.0),
        ("フルポジション", 3.0),
        ("ゆとりと調和", 2.5),
        ("シンメトリー", 2.0),
        ("SOL!LOQUY", 2.0),
        ("二重のアンサンブル", 1.5),
        ("三重奏のシンクロ", 1.5),
        ("分景", 1.5),
        ("交錯するファンサービス", 1.0),
    )
}
_STRAIGHT_WEIGHTS = {
    effects.name_key(k): v for k, v in (
        ("流麗メロディ", 3.0),
        ("流れるようなモーション", 2.5),
        ("Heavy,Heavy Rain", 2.5),
        ("間を埋めるアドリブ", 2.5),
        ("繋がる心", 1.0),
        ("流れるような熱視線", 1.0),
    )
}
_WEIGHTS_BY_ROLE = {
    "flush": _FLUSH_WEIGHTS,
    "full_house": _FULL_HOUSE_WEIGHTS,
    "straight": _STRAIGHT_WEIGHTS,
}


def role_target_of(value, *, default: str = "auto") -> str:
    return value if isinstance(value, str) and value in ROLE_TARGETS else default


def role_belongs_to(role: str | None, archetype: str | None) -> bool:
    if not role or not archetype:
        return False
    return role in _ARCHETYPE_MATCH.get(archetype, ())


def insight_role_affinity(name: str) -> str | None:
    """Single dominant role affinity of one insight name, or None when generic/shared."""
    key = effects.name_key(name)
    scores = [(w.get(key, 0.0), role) for role, w in _WEIGHTS_BY_ROLE.items()]
    scores.sort(reverse=True)
    if scores[0][0] >= 1.5 and scores[0][0] - scores[1][0] >= 1.0:
        return scores[0][1]
    return None


def resolve_build_role(session: dict | None, role_target: str = "auto", *, catalog=None) -> str | None:
    """Determine the run-level build direction strictly from confirmed construction state."""
    del catalog
    target = role_target_of(role_target, default="auto")
    if target in BUILD_ROLES:
        return target
    if not isinstance(session, dict):
        return None
    held = [n for n in (session.get("insights") or ()) if isinstance(n, str) and n]
    keys = [effects.name_key(n) for n in held]
    scores = {role: sum(weights.get(k, 0.0) for k in keys) for role, weights in _WEIGHTS_BY_ROLE.items()}

    deck = session.get("deck") if isinstance(session.get("deck"), dict) else {}
    added = deck.get("added") if isinstance(deck.get("added"), list) else []
    if len(added) >= 2:
        num_counts = Counter(c.get("rank") for c in added if isinstance(c, dict) and type(c.get("rank")) is int and 2 <= c["rank"] <= 10)
        if num_counts and num_counts.most_common(1)[0][1] >= 2:
            scores["full_house"] += 1.0
        else:
            sl_cnt = sum(1 for c in added if isinstance(c, dict) and c.get("position") in _SL)
            on_cnt = sum(1 for c in added if isinstance(c, dict) and c.get("position") in _ON)
            if max(sl_cnt, on_cnt) >= 2:
                scores["flush"] += 0.8

    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], BUILD_ROLES.index(kv[0])))
    top_role, top_score = ranked[0]
    second_role, second_score = ranked[1]
    if top_score < _COMMIT_MIN_SCORE:
        return None
    if top_score - second_score >= _COMMIT_LEAD_GAP:
        return top_role
    # Close directional signals: tie-break with reproducible multi-archetype sample portfolios (5% margin).
    from agent.core import stage283_value as val
    portfolios = val.role_portfolios(tuple(held), deck=deck, season=session.get("season"))
    top_val = portfolios.get(top_role)
    second_val = portfolios.get(second_role)
    if top_val is not None and second_val is not None and second_val > 0:
        if top_val >= second_val * _TIE_BREAK_RATIO:
            return top_role
        if second_val >= top_val * _TIE_BREAK_RATIO:
            return second_role
    return None


def target_ranks(session: dict | None) -> tuple[int, ...]:
    """Up to 3 priority number ranks (2..10) for concentrating a Full House deck."""
    session = session if isinstance(session, dict) else {}
    deck = session.get("deck") if isinstance(session.get("deck"), dict) else {}
    added = deck.get("added") if isinstance(deck.get("added"), list) else []
    held_keys = {effects.name_key(n) for n in (session.get("insights") or ()) if isinstance(n, str) and n}
    ordered: list[int] = []

    def add(rank: int) -> None:
        if 2 <= rank <= 10 and rank not in ordered and len(ordered) < 3:
            ordered.append(rank)

    num_counts = Counter(
        c.get("rank") for c in added
        if isinstance(c, dict) and type(c.get("rank")) is int and 2 <= c["rank"] <= 10
    )
    for rank, count in sorted(num_counts.items(), key=lambda kv: (-kv[1], -kv[0])):
        if count >= 2:
            add(rank)
    if effects.name_key("残光") in held_keys:
        for rank in (8, 7, 6, 5, 4):
            add(rank)
    if effects.name_key("２８３の絆") in held_keys:
        for rank in (8, 3, 2):
            add(rank)
    if effects.name_key("輝きはシャイニー") in held_keys:
        for rank in (4, 2):
            add(rank)
    for rank in (10, 9, 8):
        add(rank)
    return tuple(ordered)


# ---------------------------------------------------------------- exchange helpers

def _default_legal_change(discard: list[int], cards, rules: score.Rules) -> list[int]:
    if not set(rules.forced_slots) <= set(discard):
        return []
    if not rules.same_rank_linked:
        return discard[:5] if set(rules.forced_slots) <= set(discard[:5]) else []
    out: list[int] = []
    seen_ranks: set[int] = set()
    for slot in discard:
        r = cards[slot - 1].rank
        if r in seen_ranks:
            continue
        group = [i for i, c in enumerate(cards, 1) if not c.blocked and c.rank == r]
        if len(out) + len(group) <= 5 and set(group) <= set(discard):
            out.extend(group)
            seen_ranks.add(r)
    return sorted(out)


def _keep_value(cards, slot: int, pool: list[int]) -> float:
    card = cards[slot - 1]
    same_rank = sum(1 for other in pool if other != slot and cards[other - 1].rank == card.rank)
    same_position = sum(1 for other in pool if other != slot and cards[other - 1].position == card.position)
    return 3 * same_rank + 2 * same_position + card.technique / 10


def _straight_windows(length: int, gap: int = 0) -> list[tuple[int, ...]]:
    """All valid rank windows (values in 1..13, A low or A high, never wrapping K-A-2)."""
    windows: set[tuple[int, ...]] = set()
    if length < 3 or length > 6:
        return []
    if gap <= 0:
        for start in range(1, 15 - length + 1):
            w = tuple(1 if r == 14 else r for r in range(start, start + length))
            if len(set(w)) == length:
                windows.add(tuple(sorted(w)))
        return sorted(windows)
    # With gap >= 1, enumerate ascending rank tuples within max span (length - 1) * (1 + gap).
    # Keep windows anchored at real consecutive bounds so candidate counts stay tiny.
    max_span = min(13, length + gap * 2)
    for start in range(1, 15 - length + 1):
        hi_end = min(14, start + max_span - 1)
        vals = list(range(start, hi_end + 1))
        for combo in combinations(vals, length):
            if combo[0] != start:
                continue
            if all(b - a <= 1 + gap for a, b in zip(combo, combo[1:])):
                norm = tuple(1 if r == 14 else r for r in combo)
                if len(set(norm)) == length:
                    windows.add(tuple(sorted(norm)))
    return sorted(windows)


def _straight_keep_for_window(window: tuple[int, ...], by_rank: dict[int, list[int]], cards,
                              rules: score.Rules, boosted: set[str]) -> list[int]:
    """Pick the single best card for each rank in ``window`` (prefer clean, overlapping suit, higher tech)."""
    kept: list[int] = []
    # Count which merged suit is most common across the window for straight-flush crossover ties.
    suit_counts = Counter(
        rules.position(cards[s - 1].position)
        for r in window
        for s in by_rank.get(r, ())
        if not cards[s - 1].blocked and not cards[s - 1].wild
    )
    top_suit = suit_counts.most_common(1)[0][0] if suit_counts else None
    for r in window:
        options = [s for s in by_rank.get(r, ()) if not cards[s - 1].blocked]
        if not options:
            continue
        best_slot = max(
            options,
            key=lambda s: (
                not cards[s - 1].debuffed,
                bool(cards[s - 1].wild or (boosted and rules.position(cards[s - 1].position) in boosted)),
                rules.position(cards[s - 1].position) == top_suit,
                cards[s - 1].number,
                cards[s - 1].bonus_technique + int(cards[s - 1].bonus_sense * 10),
                cards[s - 1].technique,
            ),
        )
        kept.append(best_slot)
    return sorted(kept)


def change_candidates(cards, rules: score.Rules, best, build_role: str | None, boosted: set[str],
                      locked_role: str | None = None, *, legal_fn=None) -> list[tuple[tuple[int, ...], tuple[int, ...], str]]:
    """Generate deduplicated (keep_slots, discard_slots, aim_role) exchange candidates (1-based slots)."""
    legal = legal_fn or _default_legal_change
    available = [i for i, c in enumerate(cards, 1) if not c.blocked]
    avail_set = set(available)
    seen_discards: set[tuple[int, ...]] = set()
    out: list[tuple[tuple[int, ...], tuple[int, ...], str]] = []

    def add_keep(keep_slots, aim: str) -> None:
        keep_set = {s for s in keep_slots if s in avail_set}
        discard = [s for s in available if s not in keep_set]
        if not discard:
            return
        discard = legal(discard, cards, rules)
        if not discard or len(discard) > 5:
            return
        d_key = tuple(discard)
        if d_key in seen_discards:
            return
        seen_discards.add(d_key)
        k_key = tuple(sorted(avail_set - set(d_key)))
        out.append((k_key, d_key, aim))

    by_rank: dict[int, list[int]] = {}
    by_pos: dict[str, list[int]] = {}
    wilds: list[int] = []
    for s in available:
        c = cards[s - 1]
        by_rank.setdefault(c.rank, []).append(s)
        if c.second_rank is not None:
            by_rank.setdefault(c.second_rank, []).append(s)
        if c.wild:
            wilds.append(s)
        else:
            by_pos.setdefault(rules.position(c.position), []).append(s)
    pairs = [sorted(g, key=lambda s: (cards[s - 1].debuffed, -cards[s - 1].technique))
             for r, g in sorted(by_rank.items(), key=lambda kv: (-len(kv[1]), -cards[kv[1][0] - 1].high_rank))
             if len(g) >= 2]
    trips = [g for g in pairs if len(g) >= 3]
    pair_only = [g[:2] for g in pairs if len(g) == 2]

    if locked_role:
        if locked_role in ("flush", "straight_flush", "flush_house", "flush_five"):
            for group in by_pos.values():
                if len(group) + len(wilds) >= 2:
                    add_keep(group + wilds, locked_role)
        elif locked_role in ("straight", "six_straight"):
            for win in _straight_windows(rules.flush_straight_size, rules.straight_gap):
                kept = _straight_keep_for_window(win, by_rank, cards, rules, boosted)
                if len(kept) >= max(2, rules.flush_straight_size - 2):
                    add_keep(kept, locked_role)
        else:
            # pair / two_pair / three_kind / full_house / four_kind / five_kind
            if len(pairs) >= 2:
                add_keep(pairs[0][:3] + pairs[1][:2], locked_role)
            if trips:
                add_keep(trips[0][:3], locked_role)
            if pair_only:
                add_keep(pair_only[0][:2], locked_role)
        if not out:
            keep = sorted(available, key=lambda slot: -_keep_value(cards, slot, available))[:min(3, max(0, len(available) - 1))]
            add_keep(keep, locked_role)
        return out

    # 1. Flush draws (standard + boosted 3+ suit draws + top merged-position draw).
    for draw in score.flush_draws(cards, rules):
        add_keep(draw, "flush")
    for pos, group in by_pos.items():
        clean = [s for s in group if not cards[s - 1].debuffed]
        merged = sorted(set((clean if len(clean) >= 3 else group) + wilds))
        if len(merged) >= 3 and (pos in boosted or len(merged) >= 4):
            add_keep(merged, "flush")
    # Best merged-position draw with >=3 cards even when unboosted.
    best_pos = max((sorted(set(g + wilds)) for g in by_pos.values()), key=len, default=[])
    if len(best_pos) >= 3:
        add_keep(best_pos, "flush")

    # 2. Full House draws (two-pair, trips+kicker, trips alone, pair).
    if len(pairs) >= 2:
        add_keep(pairs[0][:3] + pairs[1][:2], "full_house")
        if len(pairs[0]) >= 3 and len(pairs[1]) >= 2:
            add_keep(pairs[0][:3] + pairs[1][:2], "full_house")
        # Also consider dropping a duplicate suit from 2+2 if trips+pair needs space.
        two_pair_keep = pairs[0][:2] + pairs[1][:2]
        add_keep(two_pair_keep, "full_house")
    if trips:
        add_keep(trips[0][:3], "full_house")
        others = [s for s in available if s not in trips[0][:3]]
        if others:
            kicker = max(others, key=lambda s: (not cards[s - 1].debuffed, cards[s - 1].number, cards[s - 1].high_rank, cards[s - 1].technique))
            add_keep(trips[0][:3] + [kicker], "full_house")
    if pair_only:
        add_keep(pair_only[0][:2], "full_house")
        others = [s for s in available if s not in pair_only[0][:2]]
        if others:
            high_nums = sorted(others, key=lambda s: (not cards[s - 1].debuffed, cards[s - 1].number, cards[s - 1].high_rank, cards[s - 1].technique), reverse=True)
            add_keep(pair_only[0][:2] + high_nums[:1], "full_house")

    # 3. Straight draws (all valid non-wrapping windows).
    min_straight = rules.flush_straight_size - (2 if build_role == "straight" else 1)
    best_straights: list[tuple[int, int, tuple[int, ...]]] = []
    for win in _straight_windows(rules.flush_straight_size, rules.straight_gap):
        kept = _straight_keep_for_window(win, by_rank, cards, rules, boosted)
        if len(kept) >= max(3, min_straight):
            suit_max = max(Counter(rules.position(cards[s - 1].position) for s in kept if not cards[s - 1].wild).values(), default=0)
            best_straights.append((len(kept), suit_max, tuple(kept)))
    for _, _, kept in sorted(best_straights, reverse=True)[:4]:
        add_keep(kept, "straight")

    # 4. Single-card cross-role discards (always surface cross-archetype keeps like Design).
    if 4 <= len(available) <= 10:
        for slot in available:
            add_keep(avail_set - {slot}, "cross")

    # 5. Fallback core keep (scoring cards of pair+ plus highest keep_value cards).
    if best is not None:
        held = set(best.scoring) if score.ROLE_PRIORITY.index(best.role) >= score.ROLE_PRIORITY.index("pair") else set()
        ranked = sorted((slot for slot in available if slot not in held), key=lambda slot: _keep_value(cards, slot, available))
        discard = ranked[:min(5, max(0, len(available) - max(len(held), 3)))]
        if discard:
            add_keep(avail_set - set(discard), "core")

    return out


# ---------------------------------------------------------------- unknown pool & evaluation

def build_unknown_pool(cards, deck: dict | None = None) -> list[score.Card]:
    """Remaining card multiset: standard 52 + confirmed added - confirmed deleted - visible hand."""
    pool: Counter[tuple[str, int]] = Counter((p, r) for p in score.POSITIONS for r in range(1, 14))
    if isinstance(deck, dict):
        for item in deck.get("added") or ():
            if isinstance(item, dict) and item.get("position") in score.POSITIONS and type(item.get("rank")) is int and 1 <= item["rank"] <= 13:
                pool[(item["position"], item["rank"])] += 1
        for item in deck.get("deleted_cards") or ():
            if isinstance(item, dict) and item.get("position") in score.POSITIONS and type(item.get("rank")) is int and 1 <= item["rank"] <= 13:
                key = (item["position"], item["rank"])
                if pool[key] > 0:
                    pool[key] -= 1
    for card in cards:
        if card.position in score.POSITIONS and type(card.rank) is int and 1 <= card.rank <= 13:
            key = (card.position, card.rank)
            if pool[key] > 0:
                pool[key] -= 1
    return [score.Card(pos, rank) for (pos, rank), count in sorted(pool.items(), key=lambda kv: (_SUIT_ORDER[kv[0][0]], kv[0][1]))
            for _ in range(count)]


def _needs_full_search(hand: tuple[score.Card, ...], rules: score.Rules) -> bool:
    if (rules.rank_sum_max is not None or rules.forced_slots or rules.same_rank_linked
            or rules.all_submitted_score or rules.confirm_min > 1):
        return True
    if any(c.second_rank is not None for c in hand):
        return True
    return any(
        e.retained_positions or e.per_retained_ranks or e.per_lowest_retained
        or e.role_positions or e.min_scoring_rank_sum is not None
        for e in rules.turn_effects
    )


def _card_quick_value(card: score.Card, rules: score.Rules) -> tuple:
    return (
        not card.debuffed,
        card.retrigger,
        card.bonus_technique + int(card.bonus_sense * 10),
        card.number if rules.number_technique or rules.number_sense else False,
        card.technique,
        card.high_rank,
    )


def _best_hand_points(hand: tuple[score.Card, ...], rules: score.Rules) -> Decimal:
    """Fast exact maximum score for ``hand`` under ``rules`` using stage283_score as the sole scorer."""
    if _needs_full_search(hand, rules):
        plays = score.best_plays(hand, rules, limit=1)
        return plays[0].points if plays else Decimal(0)

    available = [i for i, c in enumerate(hand, 1) if not c.blocked]
    if not available:
        return Decimal(0)
    max_n = min(rules.confirm_max, len(available))
    min_sz = rules.flush_straight_size
    subsets: set[tuple[int, ...]] = set()

    # High card: top single card
    top_single = max(available, key=lambda s: _card_quick_value(hand[s - 1], rules))
    subsets.add((top_single,))

    # Rank groupings
    by_rank: dict[int, list[int]] = {}
    for s in available:
        by_rank.setdefault(hand[s - 1].rank, []).append(s)
    for g in by_rank.values():
        g.sort(key=lambda s: _card_quick_value(hand[s - 1], rules), reverse=True)

    # Pairs / Trips / Quads / Fives / Two-Pair / Full-House
    multi_ranks = [r for r, g in by_rank.items() if len(g) >= 2]
    multi_ranks.sort(key=lambda r: (len(by_rank[r]), hand[by_rank[r][0] - 1].high_rank), reverse=True)
    for r in multi_ranks:
        g = by_rank[r]
        if len(g) >= 2 and max_n >= 2:
            subsets.add(tuple(sorted(g[:2])))
        if len(g) >= 3 and max_n >= 3:
            subsets.add(tuple(sorted(g[:3])))
        if len(g) >= 4 and max_n >= 4:
            subsets.add(tuple(sorted(g[:4])))
        if len(g) >= 5 and max_n >= 5:
            subsets.add(tuple(sorted(g[:5])))
    if len(multi_ranks) >= 2 and max_n >= 4:
        for r1, r2 in combinations(multi_ranks[:5], 2):
            g1, g2 = by_rank[r1], by_rank[r2]
            subsets.add(tuple(sorted(g1[:2] + g2[:2])))
            if max_n >= 5:
                if len(g1) >= 3:
                    subsets.add(tuple(sorted(g1[:3] + g2[:2])))
                if len(g2) >= 3:
                    subsets.add(tuple(sorted(g2[:3] + g1[:2])))

    # Also test same-position pairs/trips/quads/FH when position_sense is active.
    if rules.position_sense:
        by_pos_rank: dict[tuple[str, int], list[int]] = {}
        for s in available:
            c = hand[s - 1]
            by_pos_rank.setdefault((rules.position(c.position), c.rank), []).append(s)
        for (_, _), g in by_pos_rank.items():
            if len(g) >= 2:
                subsets.add(tuple(sorted(g[:2])))
            if len(g) >= 3:
                subsets.add(tuple(sorted(g[:3])))

    # Flushes (all combos when group <= 7, else top 7)
    if max_n >= min_sz:
        by_pos: dict[str, list[int]] = {}
        wilds: list[int] = []
        for s in available:
            c = hand[s - 1]
            if c.wild:
                wilds.append(s)
            else:
                by_pos.setdefault(rules.position(c.position), []).append(s)
        for g in by_pos.values():
            merged = g + wilds
            if len(merged) >= min_sz:
                if len(merged) > 7:
                    merged.sort(key=lambda s: _card_quick_value(hand[s - 1], rules), reverse=True)
                    merged = merged[:7]
                for combo in combinations(merged, min_sz):
                    subsets.add(tuple(sorted(combo)))
                if rules.flush_straight_size == 4 and max_n >= 5 and len(merged) >= 5:
                    for combo in combinations(merged[:6], 5):
                        subsets.add(tuple(sorted(combo)))

        # Straights
        for win in _straight_windows(min_sz, rules.straight_gap):
            if not all(r in by_rank for r in win):
                continue
            # Keep up to 2 cards per rank if duplicates exist (preferring highest value / different suits).
            per_rank = [by_rank[r][:2] for r in win]
            if len(per_rank) <= 5:
                prod_count = 1
                for opts in per_rank:
                    prod_count *= len(opts)
                if prod_count <= 16:
                    for combo in product(*per_rank):
                        subsets.add(tuple(sorted(combo)))
                else:
                    subsets.add(tuple(sorted(opts[0] for opts in per_rank)))

    # Special rule: if max_submitted <= 3 triggers a turn_effect (e.g. クイックアピール), shorter plays are already included above.
    best_pts = Decimal(0)
    for slots in subsets:
        if len(slots) > max_n:
            continue
        play = score.score_selection(hand, slots, rules)
        if play is not None and play.points > best_pts:
            best_pts = play.points
    return best_pts


_ROLE_SIZE = {"high_card": 1, "pair": 2, "three_kind": 3, "two_pair": 4, "four_kind": 4,
              "full_house": 5, "five_kind": 5, "flush_house": 5, "flush_five": 5}


def _locked_points(hand: tuple[score.Card, ...], rules: score.Rules, role: str) -> Decimal:
    """Exact best score of ``role`` alone, for a stage that scores no other one."""
    if (rules.rank_sum_max is not None or rules.forced_slots or rules.same_rank_linked or rules.all_submitted_score
            or rules.confirm_min > 1 or any(c.second_rank is not None for c in hand)
            or any(e.retained_positions or e.per_retained_ranks or e.per_lowest_retained for e in rules.turn_effects)):
        return max((p.points for p in score.best_plays(hand, rules, limit=None) if p.role == role), default=Decimal(0))
    available = [i for i, c in enumerate(hand, 1) if not c.blocked]
    size = _ROLE_SIZE.get(role)
    sizes = (size,) if size else range(rules.flush_straight_size, rules.confirm_max + 1)
    ranks = [0] + [c.rank for c in hand]
    codes = [None] + [None if c.wild else rules.position(c.position) for c in hand]
    best = Decimal(0)
    for n in sizes:
        for slots in combinations(available, n):
            same = n >= rules.flush_straight_size and len({codes[s] for s in slots} - {None}) <= 1
            if score._role_of(tuple(sorted([ranks[s] for s in slots])), same,
                              rules.flush_straight_size, rules.straight_gap) == role:
                play = score.score_selection(hand, slots, rules)
                if play is not None and play.role == role and play.points > best:
                    best = play.points
    return best


def single_exchange_stats(cards: tuple[score.Card, ...], rules: score.Rules, slot_1based: int,
                          *, pool: list[score.Card] | None = None,
                          thresholds=(400, 600, 800)) -> dict:
    """Exact single-card replacement stats matching STAGE283_ROLE_CASES_20261221.json."""
    if pool is None:
        pool = build_unknown_pool(cards)
    idx = slot_1based - 1
    hits = [0] * len(thresholds)
    total = Decimal(0)
    for replacement in pool:
        trial = cards[:idx] + (replacement,) + cards[idx + 1:]
        pts = _best_hand_points(trial, rules)
        total += pts
        for i, th in enumerate(thresholds):
            if pts >= th:
                hits[i] += 1
    n = len(pool)
    mean = float(total / n) if n else 0.0
    return {"slot": slot_1based, "outcomes": n, "hits": hits, "mean": round(mean, 2), "raw_mean": total / n if n else Decimal(0)}


def _candidate_aim_match(aim: str, preferred: str | None) -> int:
    if not preferred:
        return 0
    return 1 if aim == preferred else 0


def evaluate_changes(cards: tuple[score.Card, ...], rules: score.Rules,
                     candidates: list[tuple[tuple[int, ...], tuple[int, ...], str]],
                     *, deck: dict | None = None, success_need: Decimal | int | None = None,
                     great_need: Decimal | int | None = None, goal: str = "great",
                     build_role: str | None = None, role_target: str = "auto",
                     sample_count: int = 24, stage: stage_effects.StageEffect = stage_effects.NONE,
                     turn: int | None = None, locked_role: str | None = None) -> dict | None:
    """Evaluate all exchange candidates on the shared unknown pool using Design lexicographic order. ``stage``
    decides how the drawn cards arrive (debuffed, declining, face down, spread over positions or ranks). With
    ``locked_role`` a drawn hand is worth only what that role scores."""
    if not candidates:
        return None
    pool = build_unknown_pool(cards, deck)
    if not pool:
        return None
    s_need = Decimal(str(success_need)) if success_need is not None and success_need > 0 else None
    g_need = Decimal(str(great_need)) if great_need is not None and great_need > 0 else None
    active_need = g_need if (goal == "great" and g_need is not None) else s_need
    preferred = build_role if build_role in BUILD_ROLES else (role_target if role_target in BUILD_ROLES else None)

    # Pre-generate deterministic shared draw sequences for multi-card discards.
    max_discard = max(len(d) for _, d, _ in candidates)
    shared_draws: list[list[score.Card]] = []
    if max_discard >= 2 and len(pool) >= max_discard:
        rng = random.Random(_SHARED_SEED)
        for _ in range(sample_count):
            shared_draws.append([stage.drawn(card, turn) for card in stage.draw(pool, max_discard, rng)])

    results: list[dict] = []
    for keep, discard, aim in candidates:
        k = len(discard)
        if k == 1:
            outcomes_iter = [[stage.drawn(c, turn)] for c in pool]
        elif shared_draws:
            outcomes_iter = [draw[:k] for draw in shared_draws]
        else:
            continue
        n = len(outcomes_iter)
        if n == 0:
            continue
        pass_hits = 0
        great_hits = 0
        shortfall_sum = Decimal(0)
        pts_sum = Decimal(0)
        for drawn in outcomes_iter:
            hand_list = list(cards)
            for slot, repl in zip(discard, drawn):
                hand_list[slot - 1] = repl
            pts = (_locked_points(tuple(hand_list), rules, locked_role) if locked_role
                   else _best_hand_points(tuple(hand_list), rules))
            pts_sum += pts
            if s_need is not None and pts >= s_need:
                pass_hits += 1
            if g_need is not None and pts >= g_need:
                great_hits += 1
            if active_need is not None and pts < active_need:
                shortfall_sum += active_need - pts
        results.append({
            "keep": keep,
            "discard": discard,
            "aim": aim,
            "n": n,
            "pass_rate": Decimal(pass_hits) / Decimal(n),
            "great_rate": Decimal(great_hits) / Decimal(n),
            "shortfall": shortfall_sum / Decimal(n),
            "mean": pts_sum / Decimal(n),
            "match": _candidate_aim_match(aim, preferred),
        })

    if not results:
        return None

    # Lexicographic filter (Design):
    # 1. Success coverage (when s_need is known)
    if s_need is not None:
        best_pass = max(r["pass_rate"] for r in results)
        pool_r = [r for r in results if r["pass_rate"] == best_pass]
    else:
        pool_r = results
    # 2. Great coverage (when goal == great and g_need is known)
    if goal == "great" and g_need is not None:
        best_great = max(r["great_rate"] for r in pool_r)
        pool_r = [r for r in pool_r if r["great_rate"] == best_great]
    # 3. 5% tie band on shortfall (with reachable target) or mean score (without/unreachable target)
    max_mean = max(r["mean"] for r in pool_r)
    if locked_role and not max_mean:       # no sample completed the role: see as many new cards as possible
        return max(pool_r, key=lambda r: len(r["discard"]))
    if active_need is not None and max_mean > 0 and active_need <= max_mean * 2:
        min_sf = min(r["shortfall"] for r in pool_r)
        band = _TIE_MARGIN * active_need
        tied = [r for r in pool_r if r["shortfall"] <= min_sf + band]
        winner = min(tied, key=lambda r: (len(r["discard"]), -r["match"], r["shortfall"], -r["mean"], r["discard"]))
    else:
        floor = max_mean * (Decimal(1) - _TIE_MARGIN)
        tied = [r for r in pool_r if r["mean"] >= floor]
        winner = min(tied, key=lambda r: (len(r["discard"]), -r["match"], -r["mean"], r["discard"]))
    return winner
