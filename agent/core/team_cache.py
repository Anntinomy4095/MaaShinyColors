"""Precomputed 推荐编队 v2 data (「先算好，不要等」).

After the card library or the owned cards change, ``tools/team_precompute.py`` builds the S cores (strong 4 出战 +
Guest sets per colour, ``true_end/team_v2_cores``) and stores them here (``cores.json``). Each recommendation then scores
its P (or every candidate P for 推荐编队) against these cores instead of searching S teams again. A fixed-P result is
also stored (``p-<id>-<primary>.json``; ``-fans`` for 「只过季门槛」) and read back for the same request; the precompute
stores the one for the profile's P card.

Layout (local only, under the private data root): ``team_v2_cache/<fingerprint>/{manifest.json, p-<id>-<primary>.json}``
and ``team_v2_cache/current.json`` (the fingerprint and progress of the latest precompute, read by the host status).
Completed progress includes the preview and the raw owned-card fingerprint for the UI to reject an older scan.
The fingerprint covers the library files (``team_index.PreparedIndex.key``: mtime/size + rules/model versions), the owned
list with Lv/凸, the recognised-levels file and the request assumptions. Nothing here is a run authorisation.
"""
from __future__ import annotations

import json
import os
from hashlib import sha256
from pathlib import Path
from time import time
from typing import Any, BinaryIO, Mapping

from agent.core.file_replace import replace_file

CACHE_VERSION = "cache-1"


def cache_root() -> Path:
    from agent.core.card_id_map import PRIVATE
    return Path(PRIVATE) / "team_v2_cache"


def fingerprint(index_key: str, owned: Mapping[str, Any], assume: Mapping[str, bool]) -> str:
    from agent.core import team_recommend as tr
    recognised = Path(tr.RECOGNISED_LEVELS)
    try:
        st = recognised.stat()
        levels = (st.st_mtime_ns, st.st_size)
    except OSError:
        levels = None
    body = json.dumps({"v": CACHE_VERSION, "index": index_key, "levels": levels,
                       "assume": {k: bool(v) for k, v in sorted((assume or {}).items())},
                       "owned": {"p": sorted(owned.get("p") or []), "s": sorted(owned.get("s") or []),
                                 "details": owned.get("details") or {}}},
                      sort_keys=True, ensure_ascii=False, default=str)
    return sha256(body.encode("utf-8")).hexdigest()[:24]


def _entry_name(p_card: str, primary: str, goal: str = "true_end") -> str:
    return f"p-{p_card}-{primary}{'' if goal == 'true_end' else '-' + goal}.json"


def _lock_file(handle: BinaryIO) -> None:
    """Exclusive and without waiting; OSError when another process (or handle) holds it."""
    if os.name == "nt":
        import msvcrt
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


class TeamCache:
    def __init__(self, fp: str, root: Path | None = None):
        self.fp = fp
        self.root = Path(root or cache_root())
        self.dir = self.root / fp
        self._lock: BinaryIO | None = None

    # ---- entries ----
    def read(self, p_card: str, primary: str, goal: str = "true_end") -> dict | None:
        try:
            data = json.loads((self.dir / _entry_name(p_card, primary, goal)).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) and data.get("cache_fingerprint") == self.fp else None

    def write(self, p_card: str, primary: str, result: Mapping[str, Any], goal: str = "true_end") -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        name = _entry_name(p_card, primary, goal)
        tmp = self.dir / f"{name}.{os.getpid()}.tmp"       # the precompute and a request may write the same entry
        tmp.write_text(json.dumps({**result, "cache_fingerprint": self.fp}, ensure_ascii=False), encoding="utf-8")
        replace_file(tmp, self.dir / name)

    def entries(self, primary: str = "auto") -> list[dict]:
        out = []
        for path in sorted(self.dir.glob(f"p-*-{primary}.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict) and data.get("cache_fingerprint") == self.fp:
                out.append(data)
        return out

    # ---- S cores (team_v2_cores) ----
    def read_cores(self) -> dict | None:
        try:
            data = json.loads((self.dir / "cores.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or data.get("cache_fingerprint") != self.fp:
            return None
        cores = data.get("cores")
        return cores if isinstance(cores, dict) and cores else None

    def write_cores(self, cores: Mapping[str, Any]) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.dir / "cores.json.tmp"
        tmp.write_text(json.dumps({"cache_fingerprint": self.fp, "cores": cores}, ensure_ascii=False), encoding="utf-8")
        replace_file(tmp, self.dir / "cores.json")

    # ---- progress ----
    def manifest(self) -> dict:
        try:
            data = json.loads((self.dir / "manifest.json").read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def set_progress(self, **fields) -> dict:
        self.dir.mkdir(parents=True, exist_ok=True)
        data = {**self.manifest(), **fields, "fingerprint": self.fp, "updated_at": round(time(), 1)}
        for path in (self.dir / "manifest.json", self.root / "current.json"):
            # Separate temp names for overlapping precomputes of different fingerprints.
            tmp = path.with_name(f"{path.name}.{self.fp}.tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            replace_file(tmp, path)
        return data

    def complete(self) -> bool:
        m = self.manifest()
        return m.get("state") == "done" and m.get("done") == m.get("total")

    # ---- one precompute at a time per fingerprint ----
    def try_lock(self) -> bool:
        """The system drops this lock when the process ends, however it ends; the file itself means nothing."""
        self.dir.mkdir(parents=True, exist_ok=True)
        try:
            handle = open(self.dir / "precompute.lock", "ab")
        except OSError:
            return False
        try:
            _lock_file(handle)
        except OSError:
            handle.close()
            return False
        self._lock = handle
        return True

    def unlock(self) -> None:
        handle, self._lock = self._lock, None
        if handle is not None:
            handle.close()


def rating(result: Mapping[str, Any]) -> float:
    summary = result.get("summary") or {}
    value = summary.get("ProxyTERating") if isinstance(summary, Mapping) else None
    return float(value) if isinstance(value, (int, float)) else float("-inf")


def best_entry(entries: list[dict]) -> dict | None:
    """推荐编队 from the cache: the usable per-P result with the highest rating (ties: P card id)."""
    usable = [e for e in entries if e.get("proposal") and e.get("reason") == "team_needs_confirmation"]
    return max(usable, key=lambda e: (rating(e), str((e.get("proposal") or {}).get("p_card"))), default=None)


def satisfies(result: Mapping[str, Any], lock, exclude) -> bool:
    """The cached main team already holds every locked card and no excluded one."""
    team = result.get("proposal") or {}
    members = {team.get("p_card"), *(team.get("s_cards") or []), team.get("guest")}
    return set(lock) <= members and not set(exclude) & members
