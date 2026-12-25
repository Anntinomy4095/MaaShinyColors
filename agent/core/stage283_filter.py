"""絞り込み by idol on the 283 card pickers. Pure decisions; the caller reads the popup and sends the taps.

Samples: captures-20261221-111312Z frames 105-148 (283 サポート picker: 該当するアイドル 161 -> 20 -> 53 -> 8 -> リセット 161).
The popup is the training list's one (``training_filter`` rects and checkbox geometry). All idols still wanted from the
same picker are ticked in one visit. Nothing here can stop a run: whatever fails is cancelled and the caller scrolls.
"""
from __future__ import annotations

from agent.core import training_filter as tf
from agent.core.stage283_picker import counts_as_wait

TITLE = "絞り込み"
MAX_WHEELS = 12       # 28 idols end within 5 wheels of the popup top (frames 120 -> 130)
MAX_HOLDS = 6
STALL_RESENDS = 2


def names_of(cards) -> list[str] | None:
    """Popup labels of the idols of ``cards`` (each once, input order); None when one has no unique label."""
    from agent.core.stage283_team import _default_library

    library, out = _default_library()[0], []
    for card in cards:
        given = tf.given_name((library.get(str(card)) or {}).get("idol"))
        if given is None:
            return None
        if given not in out:
            out.append(given)
    return out


def new_filter(want, *, reset=False) -> dict:
    """``reset``: the list already showed 絞り込みON, so リセット comes first."""
    return {"phase": "open", "want": list(want), "ticked": [], "pending": None, "reset": bool(reset), "total": None,
            "wheels": 0, "dir": "down", "last": None, "stalls": 0, "holds": 0, "reason": None}


def popup_step(flt: dict, count, items, now=None, *, texts=None, max_wheels=MAX_WHEELS) -> dict:
    """One decision on a popup frame. ``items``: [{"text", "box", "pink"}] of the scrolling part, ``pink`` = share of
    tick pink in that name's checkbox. ``texts``: every text of the part, for the list-end check of the long サポート popup
    (its first screens show no idol name). Returns {"kind": reset|tick|scroll|apply|cancel|hold, ...}."""
    def cancel(reason):
        flt.update(phase="failed", reason=reason)
        return {"kind": "cancel", "reason": reason}

    def hold(reason):
        flt["holds"] += counts_as_wait(flt, now)
        return cancel(reason) if flt["holds"] > MAX_HOLDS else {"kind": "hold", "reason": reason}

    if flt["phase"] in ("applying", "failed"):
        return hold("filter_closing")
    if flt["phase"] == "open" and flt["reset"]:
        flt.update(phase="reset", holds=0)
        return {"kind": "reset"}
    if not count:
        return hold("filter_count_unread")
    if flt["total"] is None:
        if any(i["pink"] >= tf.PINK_TICKED for i in items):
            return hold("filter_reset_pending") if flt["reset"] else cancel("filter_already_ticked")
        flt.update(phase="seek", total=count, holds=0)

    by_name = {given: tf.checkbox_for(items, given) for given in flt["want"]}
    share = {tf._norm(i["text"]): i["pink"] for i in items}
    if flt["pending"]:
        given = flt["pending"]
        if by_name[given][0] != "found" or share.get(tf._norm(given), 0) < tf.PINK_TICKED:
            return hold("filter_tick_pending")
        flt["ticked"].append(given)
        flt.update(pending=None, holds=0)
    left = [g for g in flt["want"] if g not in flt["ticked"]]
    if not left:
        if not 0 < count < flt["total"]:
            return hold("filter_count_unchanged")
        flt.update(phase="applying", holds=0)
        return {"kind": "apply", "count": count}
    for given in left:
        status, box = by_name[given]
        if status == "ambiguous":
            return cancel("filter_label_ambiguous")
        if status == "found":
            if share[tf._norm(given)] > tf.PINK_UNTICKED:
                return cancel("filter_already_ticked")
            flt.update(pending=given, last=None, stalls=0)
            return {"kind": "tick", "idol": given, "box": tf.click_box(box)}

    edges = {by_name[g][0] for g in left} & {"top", "bottom"}
    names = sorted(tf._norm(t) for t in ([i["text"] for i in items] if texts is None else texts))
    if edges:
        flt["dir"] = "down" if "bottom" in edges else "up"
    elif names == flt["last"]:
        flt["stalls"] += 1
        if flt["stalls"] > STALL_RESENDS:
            if flt["dir"] == "up":
                return cancel("filter_idol_not_found")
            flt.update(dir="up", stalls=0)
    else:
        flt["stalls"] = 0
    flt["last"] = names
    if flt["wheels"] >= max_wheels:
        return cancel("filter_wheel_budget")
    flt["wheels"] += 1
    return {"kind": "scroll", "dir": flt["dir"]}
