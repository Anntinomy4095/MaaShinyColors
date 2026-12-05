"""Prepared card index for a long-lived recommender process (``tools/team_propose_worker.py``, 2026-12-05).

Loading the local library (``team_recommend.load_library``: every ShinyColorsDB snapshot plus the reviewed Wiki cards)
and the six-card texts takes most of a one-shot ``tools/auto_team_propose.py`` run. :class:`PreparedIndex` keeps them
in memory and rebuilds only when a key changes:

* library key: (path, mtime_ns, size) of every snapshot manifest / converted / merged file, the legacy databases, the
  card id map and the recommender settings, plus :data:`INDEX_VERSION` (rules / model versions);
* card texts: per card id, under the library key (a changed manifest drops them all);
* owned cards and Lv/凸 are not cached here: ``recommend`` reads them on every request and the result's
  ``summary.input_digest`` is a content hash of them.

Read-only: no profile writes, no device, no input. A worker that finds its own code changed exits (see the worker).
"""
from __future__ import annotations

import os
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from typing import Any, Iterable

from agent.core import team_slot_rules
from agent.core.true_end import team_v2

# Bump when the prepared data's meaning changes (library precedence, derived rows, slot rules, v2 features).
INDEX_VERSION = f"index-1/{team_slot_rules.RULES_VERSION}/{team_v2.MODEL_VERSION}"


def _stat(path: Path) -> tuple:
    try:
        st = path.stat()
    except OSError:
        return (str(path), None, None)
    return (str(path), st.st_mtime_ns, st.st_size)


def library_files(root: Path, legacy: Iterable[Path], extra: Iterable[Path]) -> list[Path]:
    """Every file whose change invalidates the prepared library (scandir only: a few ms)."""
    files: list[Path] = []
    root = Path(root)
    try:
        snapshots = sorted(e.path for e in os.scandir(root) if e.is_dir() and e.name.startswith("snapshot-"))
    except OSError:
        snapshots = []
    for folder in snapshots:
        try:
            names = sorted(e.name for e in os.scandir(folder) if e.is_file())
        except OSError:
            continue
        files += [Path(folder) / n for n in names
                  if n in ("manifest.json", "converted-cards.json") or (n.startswith("merged-") and n.endswith(".json"))]
    return files + [Path(p) for p in legacy] + [Path(p) for p in extra]


class PreparedIndex:
    """Library, id map, settings and card texts, rebuilt when :meth:`key` changes."""

    def __init__(self, root: Path | None = None, legacy=None, map_path: Path | None = None,
                 settings_path: Path | None = None):
        from agent.core import team_recommend as tr
        from agent.core.card_id_map import DEFAULT_MAP
        self.root = Path(root or tr.SCDB_ROOT)
        self.legacy = tuple(Path(p) for p in (legacy if legacy is not None else tr.DEFAULT_DATABASES))
        self.map_path = Path(map_path or DEFAULT_MAP)
        self.settings_path = Path(settings_path or tr.DEFAULT_SETTINGS)
        self._key: str | None = None
        self._prepared: dict | None = None
        self._texts: dict[str, Any] = {}
        self.stats = {"builds": 0, "hits": 0, "build_ms": None, "key_ms": None, "texts_loaded": 0}

    def key(self) -> str:
        started = perf_counter()
        digest = sha256(INDEX_VERSION.encode())
        for path in library_files(self.root, self.legacy, (self.map_path, self.settings_path)):
            digest.update(repr(_stat(path)).encode())
        self.stats["key_ms"] = round((perf_counter() - started) * 1000, 2)
        return digest.hexdigest()[:20]

    def prepare(self) -> dict:
        """``{key, library, id_map, settings, rebuilt}``; ``rebuilt`` False on a cache hit."""
        from agent.core import team_recommend as tr
        from agent.core.card_id_map import CardIdMap
        key = self.key()
        if key == self._key and self._prepared is not None:
            self.stats["hits"] += 1
            return {**self._prepared, "rebuilt": False}
        started = perf_counter()
        id_map = CardIdMap.load(self.map_path)
        library = tr.load_library(self.root, self.legacy, id_map=id_map)
        settings = tr.load_settings(self.settings_path)
        self._key, self._texts = key, {}
        self._prepared = {"key": key, "library": library, "id_map": id_map, "settings": settings}
        self.stats["builds"] += 1
        self.stats["build_ms"] = round((perf_counter() - started) * 1000, 1)
        return {**self._prepared, "rebuilt": True}

    def texts(self, ids: Iterable[str]) -> dict:
        """Card texts (``wing_sp_catalog._local_texts``) for ``ids``; each id is read once per library key."""
        from agent.core.wing_sp_catalog import _local_texts
        wanted = {str(i) for i in ids}
        missing = wanted - self._texts.keys()
        if missing:
            found = _local_texts(missing, root=self.root)
            for cid in missing:
                self._texts[cid] = found.get(cid)      # None = not in any snapshot (not read again)
            self.stats["texts_loaded"] += len(found)
        return {cid: self._texts[cid] for cid in wanted if self._texts.get(cid) is not None}
