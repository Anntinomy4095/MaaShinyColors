"""Read centered skill panels and detect a whole-step shift for guarded re-entry."""
from __future__ import annotations

from agent.core import wing_skill_panel as panel

SMALL_X0, SMALL_Y0 = 639., 348.75
SMALL_DX, SMALL_DY, SMALL_LIFT = 58.5, 33.75, 25.
ZOOM_OUT = "skill_zoom_out"
ZOOM_RECT = (1199, 434, 55, 54)


def label_point(slot):
    return SMALL_X0 + SMALL_DX * slot[0], SMALL_Y0 + SMALL_DY * slot[1]


def node_rect(slot):
    x, y = label_point(slot)
    return round(x - 16), round(y - SMALL_LIFT - 11), 32, 22


# Empty background in the small view: a tap there closes the info bar (live 2026-10-14, supervised: the frame after
# the tap at (1100,140) was byte-identical to the small view before any node was selected).
INFO_CLOSE = "skill_info_close"
INFO_CLOSE_RECT = (1085, 125, 30, 30)


def _overlaps(rect, other):
    x, y, w, h = rect
    a, b, c, d = other
    return not (x + w <= a or a + c <= x or y + h <= b or b + d <= y)


def _clear(slot):
    """On screen and not under the fixed overlays (status box, title, zoom buttons). The info bar is NOT an obstacle:
    nodes under it are tapped after closing the bar (live 2026-10-14: the lower petals' outer gold skills sit there)."""
    x, y, w, h = node_rect(slot)
    if not (0 <= x and 40 <= y and x + w <= 1280 and y + h <= 720):
        return False
    return not any(_overlaps((x, y, w, h), r) for r in ((0, 84, 328, 208), (0, 0, 420, 70), (1188, 222, 78, 76),
                                                         (1188, 422, 78, 76)))


def under_info_bar(slot) -> bool:
    return _overlaps(node_rect(slot), panel.INFO_BAR)


SMALL_SLOTS = tuple((i, k) for i in range(-6, 7) for k in range(-10, 13)
                    if (i + k) % 2 == 1 and 2 <= panel.hex_distance((i, k)) <= 5
                    and panel.petal_of((i, k)) and _clear((i, k))) + panel.OUTER_SLOTS


def action_intent(slot):
    return "skill_node_small_" + panel.slot_name(tuple(slot))


SMALL_INTENTS = {action_intent(slot): slot for slot in SMALL_SLOTS}


def _portrait_cluster(image, shift, offset):
    """Check the six circular portrait rims around the center in the recorded middle zoom."""
    if image is None or image.shape[:2] != (720, 1280):
        return False
    import numpy as np

    yy, xx = np.ogrid[-34:35, -34:35]
    radius2 = xx * xx + yy * yy
    inside = (18 ** 2 <= radius2) & (radius2 < 22 ** 2)
    rim = (26 ** 2 <= radius2) & (radius2 < 29 ** 2)
    outside = (32 ** 2 <= radius2) & (radius2 < 34 ** 2)
    cx, cy = panel.slot_label((shift[0], 1 + shift[1]))
    cx, cy = cx + offset[0], cy + offset[1] - 32
    matches = 0
    for dx, dy in ((-36, -63), (36, -63), (-73, 0), (73, 0), (-36, 63), (36, 63)):
        x, y = round(cx + dx), round(cy + dy)
        if not (34 <= x < 1246 and 34 <= y < 686):
            continue
        bright = image[y - 34:y + 35, x - 34:x + 35, :3].min(axis=2)
        edge = np.median(bright[rim])
        if edge >= 228 and edge >= np.median(bright[inside]) + 20 and edge >= np.median(bright[outside]) + 10:
            matches += 1
    return matches >= 4


def _shifted_middle(nodes, image, result):
    """Identify a whole-step translation from the inner ring, the board shape and the portrait rims."""
    at = panel.label_lattice(nodes)
    candidates = {(i - a, k - b) for (i, k), n in at.items() if n.get("cost") in panel.INNER_RING_COSTS
                  for a, b in panel.INNER_RING}
    found = []
    for i, k in sorted(candidates - {(0, 0)}):
        board = {(a - i, b - k): n for (a, b), n in at.items()}
        if any(panel.hex_distance(s) < 2 for s in board):
            continue
        if not panel.valid_inner_ring(board, minimum=4):
            continue
        if sum(panel.slot_position(s) is not None for s in board) < panel.CANONICAL_MIN_SHARE * len(nodes):
            continue
        if _portrait_cluster(image, (i, k), result["offset"]):
            found.append(((i, k), board))
    if len(found) != 1:
        return result
    shift, board = found[0]
    return {**result, "view": "shifted", "reason": "middle_view_shifted", "shift": shift,
            "shifted_ring": panel.inner_costs(board)}


def read_panel(nodes, image=None):
    """Read standard or small slots, or report a uniquely located shifted middle view."""
    nodes = [n for n in nodes or () if n.get("label")]
    result = panel.read_panel(nodes)
    if result["canonical"]:
        return {**result, "view": "canonical"}
    if result["reason"] == "inner_ring_mismatch" and image is not None:
        return _shifted_middle(nodes, image, result)
    widths = sorted(n["label"][2] for n in nodes)
    if len(nodes) < panel.CANONICAL_MIN_LABELS or not 34 <= widths[len(widths) // 2] <= 43:
        return result
    matched, dx, dy = {}, [], []
    for n in nodes:
        x, y, w, h = n["label"]
        cx, cy = x + w / 2, y + h / 2
        slot = (round((cx - SMALL_X0) / SMALL_DX), round((cy - SMALL_Y0) / SMALL_DY))
        px, py = label_point(slot)
        if (sum(slot) % 2 == 1 and abs(cx - px) <= 6 and abs(cy - py) <= 6):
            # Small OCR can truncate SP:20 to SP:2 (#625 right inner node).
            # Keep its geometry, but never turn that text into a spendable cost.
            matched[slot] = {**n, "cost": None} if 0 < (n.get("cost") or 0) < 10 else n
            dx.append(cx - px)
            dy.append(cy - py)
    result = {**result, "view": "small", "width": widths[len(widths) // 2], "on_lattice": len(matched)}
    if len(matched) < panel.CANONICAL_MIN_SHARE * len(nodes):
        return {**result, "reason": "small_view_transition"}
    offset = (sorted(dx)[len(dx) // 2], sorted(dy)[len(dy) // 2])
    result["offset"] = tuple(round(v, 1) for v in offset)
    if any(abs(v) > 4 for v in offset):
        return {**result, "reason": "small_view_shifted"}
    ring = {s: n for s, n in matched.items() if n.get("cost") is not None}
    result["ring"] = panel.inner_costs(ring)
    if not panel.valid_inner_ring(ring, minimum=3) and not (
            panel.valid_inner_ring(ring, minimum=0) and panel.centred_by_costs(ring)):
        return {**result, "reason": "inner_ring_mismatch"}
    return {**result, "canonical": True, "reason": "", "slots": {
        panel.slot_intent(s): {"slot": list(s), "cost": n.get("cost"), "state": n.get("state"),
                              "label": list(n["label"]), "petal": panel.petal_of(s),
                              "action_intent": action_intent(s)}
        for s, n in matched.items() if s in SMALL_SLOTS}}
