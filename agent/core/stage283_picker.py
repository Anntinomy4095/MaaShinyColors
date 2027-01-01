"""283 Stage picker observations and bounded, read-only search. No input dispatch."""
from __future__ import annotations

from agent.core import card_list_scan as scan
from agent.core import wing_team_edit as wte

# captures-20261221-111312Z S04: 28 -> 62 (P r1c3) and 65 -> 115 (S r1c1), one tap, no save button. Opened for the
# whole grid by the user on 2026-12-23: a tile is tapped only through a rect that lies inside the tile whose card id
# was recognised on the same frame (wte.find_tile), and the formation is read back after every pick.
VERIFIED_INTENTS = {"produce": frozenset(wte.TILE_INTENTS), "support": frozenset(wte.TILE_INTENTS)}
WAIT_ROUND_S = 1.3    # the wait limits were set for rounds this long; faster rounds must not shorten the wait


def counts_as_wait(state, now) -> bool:
    """One count per ``WAIT_ROUND_S``, however fast the frames come. ``now`` None (tests): every frame counts."""
    if now is None:
        return True
    if now - state.get("waited_at", float("-inf")) < WAIT_ROUND_S:
        return False
    state["waited_at"] = now
    return True


def _in_unit(rgb, box) -> bool:
    """Pink 編成中 diagonal across the top right. S01/S07 badges >650 pixels, art <=229."""
    x, y, _, _ = box
    r, g, b = rgb[y - 10:y + 38, x + 54:x + 130, :3].transpose(2, 0, 1)
    return int(((r >= 238) & (g < 96) & (b >= 52) & (b < 161)).sum()) >= 450


def read_picker(frame_rgb, filtered: bool = False) -> dict:
    """Read the grid and scrollbar on the same 1280x720 RGB frame. ``filtered``: 絞り込みON; a filtered list that fits
    the screen shows one full-length thumb (frame 136), which otherwise means that the list is loading."""
    import numpy as np
    from PIL import Image
    from agent.core import card_inventory, wing_unit_check

    rgb = np.asarray(frame_rgb)
    bar = scan.read_scrollbar(rgb)
    out = {"picker_thumb_top": bar.thumb_top, "picker_scrollbar": bar.status,
           "picker_at_top": bar.at_top if bar.status == "ok" else None,
           "picker_at_bottom": bar.at_bottom if bar.status == "ok" else None,
           "picker_tiles": [], "picker_offset": None}
    if filtered and bar.status == "loading":
        out.update(picker_scrollbar="none", picker_thumb_top=None)
    if out["picker_scrollbar"] == "loading" or scan.card_thumbnails_loading(rgb):
        out["picker_scrollbar"] = "loading"
        return out
    index = wing_unit_check.card_index()
    if index is None:
        return out
    short = out["picker_scrollbar"] == "none"       # live 2026-12-24: 4 cards in one row
    grid = card_inventory.recognise(Image.fromarray(rgb), index, layout_name="idol_list", badge_retry=True,
                                    y_hint=wte.GRID_TOP_OFFSET if short else None, y_only=short)
    out["picker_offset"] = grid.get("offset")
    for tile in grid["tiles"]:
        out["picker_tiles"].append({**tile, "in_unit": _in_unit(rgb, tile["box"])})
    return out


def picker_step(obs, edit_state, active, *, verified_intents=None, max_scrolls: int) -> dict:
    """Find the target once per visit. ``verified_intents`` narrows the tappable tiles (tests)."""
    kind, slot, card = active["picker_kind"], active["slot"], str(active["to"])
    visit = edit_state.setdefault("picker_visit", {"wait": 0, "stalls": 0, "from_top": False})
    now = obs.get("now")

    def pause(reason):
        edit_state["phase"] = "paused"
        return {"action": "pause", "reason": reason, "slot": slot, "card": card,
                "scrolls": edit_state.get("scroll_count", 0)}

    def wait(reason):
        visit["wait"] += counts_as_wait(visit, now)
        if visit["wait"] > wte.SETTLE_WAITS:
            return pause("team_edit_scroll_unsettled" if visit.get("pending") else "team_edit_picker_unread")
        return {"action": "wait", "reason": reason}

    if obs.get("picker_kind") != kind or kind not in VERIFIED_INTENTS:
        return pause("team_edit_wrong_picker")
    tiles, offset = obs.get("picker_tiles"), obs.get("picker_offset")
    thumb = obs.get("picker_thumb_top")
    if obs.get("picker_scrollbar") == "loading" or offset is None or not tiles:
        visit.pop("last", None)
        return wait("picker_loading")

    ids = tuple(t.get("card_id") for t in tiles if t.get("status") == "accepted" and t.get("card_id"))
    if not ids:
        visit.pop("last", None)
        return wait("picker_loading")
    sig = (offset, thumb, ids, tuple((t.get("slot"), t.get("in_unit")) for t in tiles))
    top = obs.get("picker_at_top")
    if top is None and thumb is not None:
        top = thumb <= scan.THUMB_TOP_AT_TOP
    at_top = bool(top) and abs(offset - wte.GRID_TOP_OFFSET) <= 2
    at_bottom = obs.get("picker_at_bottom") is True

    def scroll(direction):
        if edit_state.get("scroll_count", 0) >= max_scrolls:
            return pause("team_edit_scroll_budget")
        edit_state["scroll_count"] = edit_state.get("scroll_count", 0) + 1
        visit.update(pending=direction, before=sig, last=None, wait=0, sent_at=now)
        return {"action": "scroll", "dir": direction, "slot": slot, "card": card, "picker_kind": kind}

    pending = visit.get("pending")
    if pending:
        # Inertia or the previous frame immediately after a wheel. Never tap a moving list. A caller that already
        # compared two equal frames says so; an unchanged list still needs one more look before it counts as a stall.
        if sig != visit.get("last") and not (obs.get("settled") and sig != visit["before"]):
            visit["last"] = sig
            return wait("picker_scrolling")
        before = visit["before"]
        if sig == before and not (at_top if pending == "up" else at_bottom):
            if now is not None and now - visit["sent_at"] < WAIT_ROUND_S:
                return wait("picker_scrolling")      # the wheel may not have reached the page yet
            if visit["stalls"] >= wte.STALL_RESENDS:
                return pause("team_edit_scroll_stalled")
            visit["stalls"] += 1
            return scroll(pending)
        if pending == "down" and not set(ids).intersection(before[2]):
            return pause("team_edit_scroll_overlap_lost")
        visit.update(pending=None, wait=0, stalls=0)

    verified = VERIFIED_INTENTS[kind] if verified_intents is None else verified_intents
    found = wte.find_tile(tiles, offset, thumb, card, verified=verified)
    if found.get("verified"):
        tile = next(t for t in tiles if t.get("slot") == f"r{found['row']}c{found['col']}")
        if (tile.get("status") != "accepted" or tile.get("card_id") != card or tile.get("blank")
                or tile.get("enabled") is False or tile.get("disabled")):
            return pause("team_edit_tile_not_enabled")
        # An in-unit card causes a swap, not a replacement. S07 confirms this for S1/S2 only.
        swap = active.get("kind") == "s_swap"
        if bool(tile.get("in_unit")) != swap or (swap and {slot, active.get("other")} != {"S1", "S2"}):
            return pause("team_edit_badge_mismatch")
        edit_state.update(phase="picking", wait_frames=0)
        return {"action": "pick_card", "slot": slot, "card": card, "picker_kind": kind,
                **{k: found[k] for k in ("row", "col", "phase", "intent")}}
    if found["reason"] != "card_not_visible":
        return pause(found["reason"])

    # Not on this screen: narrow the list to the idols still wanted from this picker, once per visit.
    filtered = bool(obs.get("picker_filter_on"))
    if edit_state.get("filter_want") and not visit.get("filter") and not visit["from_top"]:
        ours = edit_state.get("filter") or {}
        if not (filtered and ours.get("phase") == "applied" and ours.get("kind") == kind
                and card[3:6] in ours.get("idol_codes", ())):
            visit["filter"] = True
            return {"action": "filter_open", "slot": slot, "card": card, "reset": filtered}

    # A list can reopen at the previous scroll position. Only a top-to-bottom scan
    # with overlap can report an absent card; stale wheels are not end markers.
    if filtered and obs.get("picker_scrollbar") == "none" and abs(offset - wte.GRID_TOP_OFFSET) <= 2:
        top = at_top = at_bottom = True      # a short filtered list has no scrollbar
        visit.setdefault("short_at", now)
    else:
        visit.pop("short_at", None)
    if top is None or (top and not at_top):
        return wait("picker_scrollbar_unread")
    if at_top:
        visit["from_top"] = True
    if not visit["from_top"]:
        return scroll("up")
    visit["seen"] = sorted({*visit.get("seen", ()), *ids})
    # The 編成中 badge can hide a unit member's art. The formation already names those cards; a target outside
    # the unit never wears the badge, so only a swap needs them read.
    swap = active.get("kind") == "s_swap"
    gaps = [t.get("slot") for t in tiles if t.get("status") != "accepted" and not t.get("blank")
            and (swap or not t.get("in_unit"))]
    # A filtered list may already be at the bottom while one thumbnail is still settling.
    # Keep the list still for one bounded reread. Never infer the card from a rejected match.
    retry = visit.get("gap_retry")
    if retry:
        resolved = {t.get("slot") for t in tiles if t.get("status") == "accepted" and t.get("card_id")}
        if (offset, thumb) != (retry["offset"], retry["thumb"]) or (not gaps and not resolved.issuperset(retry["slots"])):
            visit["incomplete"] = True
    if gaps and now is not None and not retry:
        visit["gap_retry"] = {"offset": offset, "thumb": thumb, "at": now, "slots": gaps}
        return {"action": "wait", "reason": "picker_recheck_tiles"}
    if gaps and retry and now is not None and now - retry["at"] < WAIT_ROUND_S:
        return {"action": "wait", "reason": "picker_recheck_tiles"}
    visit.pop("gap_retry", None)
    if gaps:
        visit["incomplete"] = True
    if at_bottom:
        if visit.get("incomplete"):
            return pause("team_edit_scan_incomplete")
        # The track is white for a moment on a list that just opened too: ending the scan takes a second look.
        if now is not None and now - (visit.get("short_at") or 0) < WAIT_ROUND_S:
            return {"action": "wait", "reason": "picker_recheck_end"}
        scope = sorted((edit_state.get("filter") or {}).get("idol_codes", ())) if filtered else None
        return {**pause("team_edit_card_not_found"), "picker_kind": kind, "seen": visit["seen"], "scope": scope}
    return scroll("down")
