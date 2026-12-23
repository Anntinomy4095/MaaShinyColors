"""本地卡库索引 ``library-index.json``：每张卡的资料文件、版本和卡图状态，以及下次更新的待办。

The index only speeds things up and tells the panel what is missing; snapshots, ``catalog.json`` and the images stay
the source of truth. A missing, damaged or older index is rebuilt from them by the next check or update."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
from typing import Any, Iterable

INDEX_NAME = "library-index.json"
INDEX_VERSION = 1
TODO_KINDS = ("new", "changed", "details", "icons")
FILE_FIELDS = ("uuid", "hash", "file", "size", "mtime", "sha256")


def publish(source: Path, target: Path) -> None:
    # Windows may briefly hold a newly written file/directory for antivirus indexing.
    # Only retry the atomic rename; no network request or card conversion is repeated.
    for attempt in range(5):
        try:
            source.replace(target)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.1 * (attempt + 1))


def load(root: Path) -> dict[str, Any]:
    try:
        data = json.loads((root / INDEX_NAME).read_text(encoding="utf-8"))
        if data["version"] == INDEX_VERSION and all(isinstance(data[key], dict) for key in ("cards", "todo", "check")):
            data["cards"] = {key: row for key, row in data["cards"].items() if isinstance(row, dict)}
            return data
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {"version": INDEX_VERSION, "check": {}, "todo": {}, "cards": {}}


def save(root: Path, data: dict[str, Any]) -> bool:
    temp = root / f"{INDEX_NAME}.{os.getpid()}.part"
    try:
        temp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        publish(temp, root / INDEX_NAME)
        return True
    except OSError:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def file_stamps(data: dict[str, Any]) -> dict[str, tuple]:
    """``snapshot/file`` -> (size, mtime, sha256) of the last successful checksum."""
    return {row["file"]: (row.get("size"), row.get("mtime"), row.get("sha256"))
            for row in data["cards"].values() if row.get("file")}


def record_files(root: Path, data: dict[str, Any], files: dict[str, dict[str, Any]]) -> None:
    """Replace the verified detail file of every card; written only when something changed."""
    cards = {}
    for card_id in [*data["cards"], *(key for key in files if key not in data["cards"])]:
        row = {key: value for key, value in data["cards"].get(card_id, {}).items() if key not in FILE_FIELDS}
        row.update(files.get(card_id, {}))
        if row:
            cards[card_id] = row
    if cards != data["cards"]:
        data["cards"] = cards
        save(root, data)


def unavailable_icons(data: dict[str, Any]) -> set[str]:
    """Pictures the image host does not have. Never a to-do; retried whenever other pictures are fetched."""
    return {card_id for card_id, row in data["cards"].items() if row.get("icon") == "unavailable"}


def record_plan(root: Path, data: dict[str, Any], catalogue: Iterable[str], *, ready: set[str],
                unavailable: set[str], new: Iterable[str] = (), changed: Iterable[str] = (),
                details: Iterable[str] = ()) -> dict[str, int]:
    """Write picture states and what the next update has to do; returns the counts per kind."""
    catalogue = set(catalogue)
    icons = []
    for card_id in sorted(catalogue):
        row = data["cards"].setdefault(card_id, {})
        row["icon"] = "ready" if card_id in ready else "unavailable" if card_id in unavailable else "missing"
        if row["icon"] == "missing":
            icons.append(card_id)
    data["cards"] = {key: row for key, row in data["cards"].items() if key in catalogue or row.get("file")}
    new, changed = sorted(new), sorted(changed)
    data["todo"] = {"new": new, "changed": changed, "details": sorted(set(details).difference(new, changed)), "icons": icons}
    data["check"] = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                     "state": "update_available" if any(data["todo"].values()) else "current"}
    save(root, data)
    return todo_counts(data)


def todo_counts(data: dict[str, Any]) -> dict[str, int]:
    return {kind: len(data["todo"].get(kind) or ()) for kind in TODO_KINDS}


def planned_recently(data: dict[str, Any], seconds: float) -> bool:
    """The last check found new or changed cards, less than ``seconds`` ago."""
    counts = todo_counts(data)
    return bool(counts["new"] or counts["changed"]) and age_seconds(data["check"].get("at")) < seconds


def age_seconds(stamp: Any) -> float:
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(stamp)).total_seconds()
    except (TypeError, ValueError):
        return float("inf")
    return age if age >= 0 else float("inf")   # a clock set back never makes old data fresh
