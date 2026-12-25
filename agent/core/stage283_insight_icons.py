"""Follow the 心得 order on the battle bar by icon. No capture, no input.

The bar shows one icon per owned 心得 and the player can drag them, which changes how additions and multipliers combine.
Names are read only on 自主練 and in 心得詳細, so a drag would leave the session in the old order. The icons of one run are
kept as small colour thumbnails bound to their names; a later frame with the same icons elsewhere gives the new order.
"""
from __future__ import annotations

import numpy as np

CENTRE_X, PITCH = 567.5, 103.0
TOP, SIZE, GRID = 26, 72, 8     # icon art inside its frame, canvas px; thumbnail side
SAME = 7.0                      # one icon across frames: at most 5.5; two different icons: at least 11.3
MARGIN = 4.0
STILL = 3.0                     # an icon is learned only while it does not change (it grows when its effect fires)


def thumbnails(frame: np.ndarray, count: int) -> list[np.ndarray]:
    out = []
    for index in range(count):
        left = int(round(CENTRE_X + (index - (count - 1) / 2) * PITCH - SIZE / 2))
        patch = frame[TOP:TOP + SIZE, left:left + SIZE].astype(np.float32)
        out.append(patch.reshape(GRID, SIZE // GRID, GRID, SIZE // GRID, 3).mean(axis=(1, 3)))
    return out


def _distance(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.abs(a - b).mean())


def follow(seen: list[np.ndarray], names, known: dict | None,
           previous: list[np.ndarray] | None = None) -> tuple[list[str], dict, bool]:
    """(names in the order on screen, the icon table to store, True when every icon was matched).

    ``seen`` are this frame's thumbnails, ``previous`` the last frame's; ``known`` maps names to those of this run. Icons not matched to a known name keep their place; at most one
    may be open (it takes the remaining slot), otherwise the order is left as it was."""
    names, known = list(names), dict(known or {})
    if not names or any(not isinstance(name, str) or not name for name in names) or len(set(names)) != len(names):
        return names, known, False
    table = {name: np.asarray(known[name], np.float32).reshape(GRID, GRID, 3) for name in names if name in known}
    known = {name: value for name, value in known.items() if name in table}
    placed: dict[int, str] = {}
    for slot, icon in enumerate(seen):
        ranked = sorted((_distance(icon, art), name) for name, art in table.items())
        if ranked and ranked[0][0] <= SAME and (len(ranked) == 1 or ranked[1][0] >= ranked[0][0] + MARGIN):
            placed[slot] = ranked[0][1]
    if len(set(placed.values())) != len(placed):
        return names, known, False
    open_slots = [slot for slot in range(len(names)) if slot not in placed]
    open_names = [name for name in names if name not in placed.values()]
    if len(open_slots) > 1 and any(name in table for name in open_names):
        return names, known, False      # an animation or a covered bar
    order = [placed.get(slot) for slot in range(len(names))]
    for slot, name in zip(open_slots, open_names):
        order[slot] = name
        if name not in table and previous is not None and len(previous) == len(seen) \
                and _distance(previous[slot], seen[slot]) <= STILL:
            known[name] = [int(value) for value in seen[slot].round().ravel()]
    return order, known, not open_slots


