"""增量更新本地公共卡资料；个人持有、Lv、凸、书库和设置不在写入范围。"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timezone
from hashlib import sha256
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import threading
import time
from typing import Any, Callable
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import card_library_index as library
from tools import shinycolorsdb_import as imp
from tools.card_library_index import publish
from agent.core import shinycolorsdb_cards as converter
from agent.core.card_inventory import sanitize_owned_cards
from agent.core.card_data_merge import _load_wiki_cache, merge_database, readiness_counts

SOURCE_REPOSITORY = "https://github.com/ShinyColorsDB/ShinyColorsDB-DataSite"
DEFAULT_ROOT = imp.DEFAULT_SNAPSHOT_ROOT
# 2026-12-15 (user): owned cards' details first. The UI profile holds the owned list once a scan or import saved it.
DEFAULT_PROFILE = imp.PRIVATE_ROOT / "ui" / "profile.json"
# The host creates this file to pause; the updater stops after the current request and keeps everything fetched.
STOP_FILE_NAME = "pause.request"
DETAIL_SECONDS = 1.15   # prior per-detail estimate (about 1 request/s) until a rate is measured
ICON_SECONDS = 0.2
VERIFY_WORKERS = 8
# 2026-12-24 (user): the start-up check already read the new cards' catalogues; an update this soon starts from them.
REUSE_CHECK_SECONDS = 30 * 60
SLOW_REQUEST_SECONDS = 3.0   # detail requests are logged only when slow, retried or failed
RARITY_RANK = {"UR": 0, "SSR": 1, "SR": 2, "R": 3, "N": 4}
NETWORK_ERRORS = (URLError, ConnectionError, TimeoutError, socket.timeout, socket.gaierror, http.client.HTTPException)


class Reprioritise(Exception):
    """The owned list changed mid-batch: publish what is fetched and re-plan the queue."""


def is_network_error(exc: BaseException) -> bool:
    if isinstance(exc, HTTPError):   # an answer: only "busy" or "server error" will pass by itself
        return exc.code in imp.RETRY_STATUSES
    return isinstance(exc, NETWORK_ERRORS) or isinstance(exc, imp.SourceBusy)


def load_owned_ids(path: Path | None) -> set[str] | None:
    """Owned P/S ids from the UI profile; None = no owned list yet (fresh install, not scanned)."""
    if path is None:
        return None
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    prefs = data.get("prefs") if isinstance(data, dict) else None
    owned = prefs.get("owned_cards") if isinstance(prefs, dict) else None
    cards = sanitize_owned_cards(owned)
    if cards is None:
        return None
    return set(cards["p"] + cards["s"]) or None


class OwnedWatch:
    """Re-reads the owned list only when the profile file changed (a scan or import finished mid-download)."""

    def __init__(self, path: Path | None):
        self.path, self.stamp, self.ids = path, None, None
        self.refresh()

    def refresh(self) -> bool:
        try:
            stat = Path(self.path).stat() if self.path is not None else None
            stamp = (stat.st_mtime_ns, stat.st_size) if stat is not None else None
        except OSError:
            stamp = None
        if stamp == self.stamp:
            return False
        self.stamp = stamp
        ids = load_owned_ids(self.path)
        changed = ids != self.ids
        self.ids = ids
        return changed


def order_pending(pending: list[str], index: dict[str, dict], owned: set[str] | None) -> list[str]:
    """Owned first; otherwise (and for the rest) newest release first, then higher rarity."""
    def rarity(card_id: str) -> int:
        return RARITY_RANK.get(str(index.get(card_id, {}).get("card_type", ""))[2:], 9)
    ordered = sorted(sorted(pending, reverse=True), key=rarity)   # same rarity: larger (newer) id first
    ordered = sorted(ordered, key=lambda c: str(index.get(c, {}).get("release_date") or ""), reverse=True)
    if not owned:
        return ordered
    return [c for c in ordered if c in owned] + [c for c in ordered if c not in owned]


class StageLog:
    """Append-only JSONL, one line per stage start/end and notable request. Written as it happens, so a run that was
    killed or stalled still shows where it was. Never blocks an update."""

    def __init__(self, folder: Path):
        now = datetime.now(timezone.utc)
        self.path = folder / f"card-library-{now:%Y-%m-%d}.jsonl"
        self.run = f"{now:%H%M%S}-{os.getpid()}"

    def __call__(self, event: str, **fields) -> None:
        row = {"at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "run": self.run, "event": event, **fields}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            pass


class Tracker:
    """Per-step counts, measured rates and the remaining-time estimate, as JSON progress events."""

    def __init__(self, sink: Callable[[dict], None] | None, clock: Callable[[], float] = time.monotonic,
                 log: Callable[..., None] | None = None):
        self.sink, self.clock, self.log = sink, clock, log or (lambda *_args, **_fields: None)
        self.step: str | None = None
        self.stages: dict[str, float] = {}   # seconds spent per step, in order
        self._step_started = 0.0
        self.started = clock()
        self.phase = "catalog"
        self.icons_done = self.icons_total = 0
        self.icons_ready = False
        self.owned_known = False
        self.owned_done = self.owned_total = 0
        self.rest_done = self.rest_total = 0
        self.owned_ready = False
        self.updated_cards = 0
        self.total_cards: int | None = None
        self.catalog_cards: int | None = None
        self.detail_rate, self.icon_rate = DETAIL_SECONDS, ICON_SECONDS
        self._last_detail: float | None = None
        self._last_icon: tuple[float, int] | None = None
        self.timings: dict[str, float] = {}

    def mark(self, name: str) -> None:
        self.timings.setdefault(name, round(self.clock() - self.started, 1))

    def enter(self, step: str | None, phase: str | None = None, **extra) -> None:
        """Start a step (closing the previous one) and tell the host; ``None`` only closes."""
        if step != self.step:
            now = self.clock()
            if self.step is not None:
                seconds = round(now - self._step_started, 2)
                self.stages[self.step] = round(self.stages.get(self.step, 0) + seconds, 2)
                self.log("stage_end", stage=self.step, seconds=seconds)
            self.step, self._step_started = step, now
            if step is None:
                return
            self.log("stage_start", stage=step)
        self.emit(phase, **extra)

    def request(self, info: dict) -> None:
        if (not info["path"].startswith(("/info/pCardInfo", "/info/sCardInfo")) or info["attempt"] > 1
                or info["seconds"] >= SLOW_REQUEST_SECONDS or info.get("status") not in (200, 304)):
            self.log("request", **info)

    def detail_tick(self) -> None:
        now = self.clock()
        if self._last_detail is not None:
            self.detail_rate = 0.8 * self.detail_rate + 0.2 * max(0.05, now - self._last_detail)
        self._last_detail = now

    def icon_tick(self, done: int, total: int) -> None:
        now = self.clock()
        if self._last_icon is not None and done > self._last_icon[1]:
            per = (now - self._last_icon[0]) / (done - self._last_icon[1])
            self.icon_rate = 0.7 * self.icon_rate + 0.3 * max(0.01, per)
        self._last_icon = (now, done)
        self.icons_done, self.icons_total = done, total

    def eta(self) -> int:
        icons = max(0, self.icons_total - self.icons_done) * self.icon_rate if not self.icons_ready else 0
        details = (max(0, self.owned_total - self.owned_done) + max(0, self.rest_total - self.rest_done)) * self.detail_rate
        return int(round(icons + details))

    def emit(self, phase: str | None = None, **extra) -> None:
        if phase is not None:
            self.phase = phase
        if self.sink is None:
            return
        self.sink({"event": "card_library_progress", "phase": self.phase, "step": self.step,
                   "updated_cards": self.updated_cards, "total_cards": self.total_cards,
                   "catalog_cards": self.catalog_cards,
                   "updated_icons": self.icons_done, "total_icons": self.icons_total, "icons_ready": self.icons_ready,
                   "owned_known": self.owned_known, "owned_done": self.owned_done, "owned_total": self.owned_total,
                   "owned_ready": self.owned_ready, "rest_done": self.rest_done, "rest_total": self.rest_total,
                   "eta_s": self.eta(), "elapsed_s": int(self.clock() - self.started), **extra})


def write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def print_json(payload: Any) -> None:
    sys.stdout.buffer.write((json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def fetch_catalog(client: imp.Importer, root: Path, *, save: bool = True,
                  lists: dict | None = None, progress: Callable[[int, int], None] | None = None) -> dict[str, dict]:
    """Full public catalogue, not the latest-per-idol tables. Cached indexes use ETag.
    ``lists`` receives the raw idolList / idolInfo payloads so the icon step needs no second request."""
    cache = root / "index-cache"
    def fetch(url: str) -> Any:
        return client.fetch_index(url, cache) if save else client.fetch_index(url, cache, save=False)

    idols = fetch(f"{imp.API_BASE}/info/idolList")
    if lists is not None:
        lists["idolList"] = idols
    if not isinstance(idols, list) or not 1 <= len(idols) <= 200:
        raise imp.ImportRefused("偶像目录格式或数量异常")
    idol_ids = [row.get("idolId") for row in idols if isinstance(row, dict)]
    if (len(idol_ids) != len(idols) or any(type(i) is not int or not 1 <= i <= 9999 for i in idol_ids)
            or len(set(idol_ids)) != len(idol_ids)):
        raise imp.ImportRefused("偶像目录包含无效或重复 ID")
    rows = []
    for done, idol_id in enumerate(idol_ids, 1):
        info = fetch(f"{imp.API_BASE}/info/idolInfo?idolId={idol_id}")
        if not isinstance(info, dict) or not isinstance(info.get("cardLists"), list) or not info["cardLists"]:
            raise imp.ImportRefused(f"偶像 {idol_id} 的卡目录不完整")
        rows.extend(info["cardLists"])
        if lists is not None:
            lists[idol_id] = info
        if progress is not None:
            progress(done, len(idol_ids))
    return publish_catalog(root, rows, save=save)


def publish_catalog(root: Path, rows: list[dict], *, save: bool) -> dict[str, dict]:
    catalog = root / "catalog.json"
    candidate = root / "catalog-candidate.json"
    index = imp.index_cards([(rows, str(candidate))])
    if not index:
        raise imp.ImportRefused("卡目录中没有可用的精确 ID")
    if any(isinstance(row, dict) and str(row.get("cardType", ""))[:2] in ("P_", "S_")
           and row.get("enzaId") not in index for row in rows):
        raise imp.ImportRefused("部分 P/S 卡无法按精确 ID/UUID 读取，未替换目录")
    if save:
        write_json(candidate, rows)
        publish(candidate, catalog)
    return index


RECENT_WINDOW = 12


def recent_changes(client: imp.Importer, root: Path, local: dict[str, dict], *, bridge: bool = True) -> dict | None:
    """Return changed rows, or None for an invalid feed or (``bridge``) a gap beyond the recent window."""
    if len(local) < RECENT_WINDOW:
        return None
    url = f"{imp.API_BASE}/info/recentUpdate"
    try:
        rows = client.fetch_index(url, root / "index-cache")
        if not isinstance(rows, list) or len(rows) < RECENT_WINDOW:
            return None
        recent = imp.index_cards([(rows, url)])
        if len(recent) != len(rows) or any(not row["card_hash"] for row in recent.values()):
            return None
        # The start-up check already knows there are new cards. Only the updater needs to fill a gap.
        if bridge and recent.keys().isdisjoint(local):
            return None
        if any(type(row.get("idolId")) is not int or not 1 <= row["idolId"] <= 9999 for row in rows):
            return None
        latest = max(datetime.fromisoformat(row["release_date"]) for row in recent.values())
        if latest.date().isoformat() < max(row["release_date"] for row in local.values()):
            return None
    except HTTPError as error:
        if error.code not in (404, 410):
            raise
        return None
    except (imp.InvalidIndex, json.JSONDecodeError, UnicodeDecodeError):
        return None
    except imp.ImportRefused:
        raise
    except ValueError:
        return None
    fields = ("card_uuid", "card_hash", "card_type", "release_date")
    changes = {}
    for raw in rows:
        key = raw["enzaId"]
        if key not in local or any(local[key][field] != recent[key][field] for field in fields):
            changes[key] = raw
    return changes


def recent_catalog(root: Path, client: imp.Importer, progress: Callable[[int, int], None]) -> tuple[dict, str] | None:
    """Merge only affected idols. None means we cannot bridge the recent feed to the local catalogue."""
    catalog = root / "catalog.json"
    if not catalog.is_file():
        return None
    try:
        rows = json.loads(catalog.read_text(encoding="utf-8"))
        if not isinstance(rows, list):
            return None
        local = imp.index_cards([(rows, str(catalog))])
        if len(local) != len(rows) or any(not row["card_hash"] for row in local.values()):
            return None
        if any(type(row.get("idolId")) is not int or not 1 <= row["idolId"] <= 9999 for row in rows):
            return None
    except (OSError, ValueError, TypeError, KeyError):
        return None
    changes = recent_changes(client, root, local)
    if changes is None:
        return None
    if not changes:
        return local, "recent"
    affected = sorted({row["idolId"] for row in changes.values()})
    old_groups = {row["enzaId"]: row["idolId"] for row in rows}
    if any(old_groups.get(key, row["idolId"]) != row["idolId"] for key, row in changes.items()):
        return None

    merged = [row for row in rows if row["idolId"] not in affected]
    for done, idol_id in enumerate(affected, 1):
        info = client.fetch_index(f"{imp.API_BASE}/info/idolInfo?idolId={idol_id}", root / "index-cache")
        cards = info.get("cardLists") if isinstance(info, dict) else None
        if not isinstance(cards, list) or not cards or any(
                not isinstance(row, dict) or type(row.get("idolId")) is not int or row["idolId"] != idol_id
                for row in cards):
            raise imp.ImportRefused(f"偶像 {idol_id} 的卡目录不完整，已保留原目录")
        group = imp.index_cards([(cards, str(catalog))])
        expected = {key for key, owner in old_groups.items() if owner == idol_id}
        if (len(group) != len(cards) or not expected.issubset(group)
                or any(old_groups.get(key, idol_id) != idol_id or not row["card_hash"] for key, row in group.items())
                or any(group.get(key, {}).get("card_uuid") != row["cardUuid"]
                       or group.get(key, {}).get("card_hash") != row["cardHash"]
                       for key, row in changes.items() if row["idolId"] == idol_id)):
            raise imp.ImportRefused(f"偶像 {idol_id} 的卡目录与近期列表不一致，已保留原目录")
        old_groups.update(dict.fromkeys(group, idol_id))
        merged.extend(cards)
        progress(done, len(affected))
    return publish_catalog(root, merged, save=True), "targeted"


def check_updates(root: Path, client: imp.Importer) -> dict:
    """Start-up check: list what the next update has to do. Catalogue, details and images are not changed; only the
    index and the index cache are written, so that update can start from here."""
    local = imp.load_index([root / "catalog.json"])
    if not local:
        return {"state": "missing", "todo": {}}
    changes = recent_changes(client, root, local, bridge=False)
    if changes is None:
        remote = fetch_catalog(client, root, save=False)
        changes = {key for key, row in remote.items() if key not in local
                   or (row["card_uuid"], row["card_hash"]) != (local[key]["card_uuid"], local[key]["card_hash"])}
    elif changes and (len(changes) < RECENT_WINDOW or not local.keys().isdisjoint(changes)):
        # (a feed of nothing but new cards needs the full directory anyway)
        try:
            for idol_id in sorted({row["idolId"] for row in changes.values()}):
                client.fetch_index(f"{imp.API_BASE}/info/idolInfo?idolId={idol_id}", root / "index-cache")
        except (OSError, ValueError, http.client.HTTPException):
            pass   # only a head start; the update asks again
    todo = plan_next(root, local, cached_cards(root), new=set(changes).difference(local), changed=set(changes) & set(local))
    return {"state": "update_available" if any(todo.values()) else "current", "todo": todo}


def plan_next(root: Path, index: dict[str, dict], cached: dict[str, dict], *, new: set[str] = frozenset(),
              changed: set[str] = frozenset(), images: set[str] | None = None,
              unavailable: set[str] = frozenset()) -> dict[str, int]:
    data = library.load(root)
    return library.record_plan(
        root, data, index, new=new, changed=changed, details=update_plan(index, cached)["pending"],
        ready=installed_images()[0] if images is None else images,
        unavailable=library.unavailable_icons(data) | unavailable)


def catalog_version(index: dict[str, dict]) -> str:
    rows = [(key, row["card_uuid"], row.get("card_hash")) for key, row in sorted(index.items())]
    return sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()


def file_sha256(path: Path) -> str | None:
    try:
        return sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def cached_cards(root: Path, stats: dict | None = None) -> dict[str, dict]:
    """Newest checksum-verified raw response per card; unfinished snapshots are not active.

    A file whose size and mtime match its last verification (library index) is not read again. ``stats`` receives
    done / total / hashed while this runs (read by the main thread for progress)."""
    stats = stats if stats is not None else {}
    started = time.monotonic()
    manifests = []
    for path in root.glob("snapshot-*/manifest.json"):
        payload = json.loads(path.read_text(encoding="utf-8"))
        manifests.append((str(payload.get("generated_at") or ""), str(path), path, payload))
    stats.update(done=0, hashed=0, total=len({entry.get("enza_id") for *_, payload in manifests
                                              for entry in payload.get("entries", [])}))
    data, files, found = library.load(root), {}, {}
    known = library.file_stamps(data)
    with ThreadPoolExecutor(max_workers=VERIFY_WORKERS) as pool:
        for _, _, path, payload in sorted(manifests, reverse=True):
            folder = path.parent
            with os.scandir(folder) as listing:   # one directory listing instead of a stat per card
                stamps = {item.name: (item.stat().st_size, item.stat().st_mtime_ns) for item in listing if item.is_file()}
            if "converted-cards.json" not in stamps:
                continue
            checks = []
            for entry in payload.get("entries", []):
                name = entry["file"]
                if entry.get("enza_id") in found or name not in stamps:
                    continue
                key = f"{folder.name}/{name}"
                stamp = (*stamps[name], entry.get("sha256"))
                checks.append((entry, key, stamp,
                               None if known.get(key) == stamp else pool.submit(file_sha256, folder / name)))
            for entry, key, (size, mtime, digest), actual in checks:
                if actual is not None:
                    stats["hashed"] += 1
                    if actual.result() != digest:
                        continue
                card_id = entry.get("enza_id")
                if card_id in found:
                    continue
                found[card_id] = entry
                files[card_id] = {"uuid": entry.get("card_uuid"), "hash": entry.get("card_hash"), "file": key,
                                  "size": size, "mtime": mtime, "sha256": digest}
                stats["done"] = len(found)
    library.record_files(root, data, files)
    stats["seconds"] = round(time.monotonic() - started, 2)
    return found


def update_plan(index: dict[str, dict], previous: dict[str, dict]) -> dict:
    added, changed = [], []
    for card_id, row in sorted(index.items()):
        old = previous.get(card_id)
        if old is None:
            added.append(card_id)
        elif (not row.get("card_hash") or old.get("card_hash") != row["card_hash"]
              or old.get("card_uuid") != row["card_uuid"]):
            changed.append(card_id)
    # This is a catalogue fingerprint, not a claimed upstream release/tag version.
    return {"source": imp.API_BASE, "source_repository": SOURCE_REPOSITORY,
            "source_version": catalog_version(index), "previous_cards": len(previous), "catalog_cards": len(index),
            "added": added, "changed": changed, "absent_from_catalog": sorted(set(previous) - set(index)),
            "pending": added + changed}


def cached_wiki_cards(paths: list[Path] | None = None) -> list[dict]:
    """Use existing public Wiki evidence only; never treat merged/owned-level output as Wiki input."""
    base = imp.PRIVATE_ROOT / "true_end"
    paths = paths if paths is not None else [base / "verified-cache-cards.json",
                                            base / "reviewed-combined-cards-20261006.json"]
    cards = []
    for path in paths:
        if path.is_file():
            cards.extend(c for c in json.loads(path.read_text(encoding="utf-8")).get("cards", [])
                         if c.get("kind") in ("P", "S"))
    if paths and paths[0].parent == base:
        for log in sorted(base.glob("wiki_cache*/fetch-log.jsonl")):
            cards.extend(_load_wiki_cache(log, []))
    return cards


def publish_stage(root: Path, stage: Path, report: dict, wiki_cards: list[dict] | None, count: int,
                  suffix: str = "update") -> dict:
    """Convert and atomically enable one staged batch (complete or partial)."""
    # A pause, network stop or queue change may publish before fetch() returns.
    manifest = json.loads((stage / "manifest.json").read_text(encoding="utf-8"))
    if any(entry.get("card_hash_changed") for entry in manifest["entries"]):
        raise imp.ImportRefused("明细与本次目录 cardHash 不一致，稍后重新检查目录")
    payload = converter.convert_snapshot(stage)
    merged = merge_database(payload, cached_wiki_cards() if wiki_cards is None else wiki_cards)
    merged["readiness_counts"] = readiness_counts(merged["cards"])
    # A new merged file must outrank older merged cards in team_recommend.load_library.
    # Old untouched cards stay in previous snapshots; no whole-library conversion or deletion.
    write_json(stage / "converted-cards.json", payload)
    write_json(stage / "merged-update.json", merged)
    stamp = stage.name.removeprefix("pending-")
    result = {**report, "status": "updated", "updated_cards": count, "rebuilt": True,
              "remaining_cards": len(report.get("pending", [])) - count, "readiness_counts": merged["readiness_counts"],
              "snapshot": f"snapshot-{stamp}-{suffix}"}
    write_json(stage / "update-report.json", result)
    publish(stage, root / result["snapshot"])
    return result


def salvage_pending(root: Path, wiki_cards: list[dict] | None = None) -> list[str]:
    """2026-12-15: a killed or crashed run leaves ``pending-*`` with per-card files; enable their verified entries
    (identity-checked when fetched) so a restart continues instead of fetching them again."""
    enabled = []
    for stage in sorted(root.glob("pending-*")):
        manifest_path = stage / "manifest.json"
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
            kept = [e for e in manifest.get("entries", [])
                    if not e.get("card_hash_changed") and (stage / str(e.get("file"))).is_file()
                    and sha256((stage / str(e["file"])).read_bytes()).hexdigest() == e.get("sha256")]
        except (OSError, ValueError, KeyError, TypeError):
            kept = []
        if not kept:
            shutil.rmtree(stage, ignore_errors=True)
            continue
        manifest["entries"] = kept
        write_json(manifest_path, manifest)
        try:
            result = publish_stage(root, stage, {"pending": [e["enza_id"] for e in kept], "status": "salvaged"},
                                   wiki_cards, len(kept), suffix="resumed")
        except (OSError, ValueError, KeyError, TypeError):
            continue   # left for the next try; never blocks the new run
        enabled.append(result["snapshot"])
    return enabled


def apply_update(root: Path, index: dict[str, dict], report: dict, client: imp.Importer,
                 *, max_cards: int = imp.HARD_MAX_IDS, wiki_cards: list[dict] | None = None,
                 progress: Callable[[int, int], None] | None = None,
                 on_card: Callable[[str, int, int], None] | None = None) -> dict:
    pending = report["pending"]
    if not pending:
        return {**report, "status": "unchanged", "updated_cards": 0, "rebuilt": False}
    if not 1 <= max_cards <= imp.HARD_MAX_IDS:
        raise imp.ImportRefused("每批卡明细数量必须在 1–100 之间")
    # Keep each batch bounded; only --all explicitly advances through further batches.
    selected = pending[:max_cards]
    jobs, missing = imp.plan(selected, index)
    if missing:
        raise imp.ImportRefused(f"精确映射缺失: {missing}")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    stage = root / f"pending-{stamp}"
    stage.mkdir()
    client.out_dir = stage
    fetched: list[str] = []

    def each(done: int, total: int) -> None:
        fetched.append(jobs[done - 1]["enza_id"])
        if progress is not None:
            progress(done, total)
        if on_card is not None:
            on_card(jobs[done - 1]["enza_id"], done, total)

    try:
        client.fetch(jobs, progress=each)
    except Exception as exc:
        # 2026-12-15: pause, re-prioritisation or a network stop keeps the cards already fetched usable.
        refused = isinstance(exc, imp.ImportRefused) and not isinstance(exc, imp.SourceBusy)
        if fetched and not refused:
            try:
                exc.partial = publish_stage(root, stage, {**report, "pending": selected}, wiki_cards, len(fetched))
            except (OSError, ValueError, KeyError, TypeError):
                # Unpublished cards remain pending. Never continue a reordered queue without them.
                if isinstance(exc, Reprioritise):
                    raise
        elif not fetched:
            shutil.rmtree(stage, ignore_errors=True)
        raise
    if not fetched:   # every card of this batch was unusable (client.on_bad)
        shutil.rmtree(stage, ignore_errors=True)
        return {**report, "status": "unchanged", "updated_cards": 0, "rebuilt": False, "remaining_cards": len(pending)}
    result = publish_stage(root, stage, report, wiki_cards, len(fetched))
    result["remaining_cards"] = len(pending) - len(fetched)
    return result


def sync_host_assets(source: Path, *, include_cards: bool = True, reuse_ids: set[str] | None = None) -> bool:
    """Portable host serves its own UI copy; syncing thumbnails does not require rebuilding it."""
    host = ROOT / "host"
    if not (host / "MaaShinyColors.BrowserHost.exe").is_file() or not (host / "ui" / "index.html").is_file():
        return False
    target = host / "ui" / "game-assets"
    target.mkdir(parents=True, exist_ok=True)
    folders = ("cards", "items", "icons") if include_cards else ("items", "icons")
    for name in folders:
        if (source / name).is_dir():
            skip = set()
            if name == "cards" and reuse_ids and (target / name).is_dir():
                with os.scandir(target / name) as files:
                    copied = {entry.name: entry.stat() for entry in files if entry.is_file()}
                with os.scandir(source / name) as files:
                    for entry in files:
                        old = copied.get(entry.name)
                        if old and entry.name.removesuffix(".png") in reuse_ids:
                            current = entry.stat()
                            if old.st_size == current.st_size and old.st_mtime_ns == current.st_mtime_ns:
                                skip.add(entry.name)
            shutil.copytree(source / name, target / name, dirs_exist_ok=True, ignore=lambda *_: skip)
    # Last: the host compares manifest.json to decide whether an interrupted copy has to be repeated.
    for name in ("manifest.js", "manifest.json"):
        if (source / name).is_file():
            temp = target / (name + ".part")
            shutil.copy2(source / name, temp)
            publish(temp, target / name)
    return True


def mirror_lists(lists: dict) -> None:
    """Hand the catalogue just read (ETag-checked) to the icon fetcher, so it does not request the lists again."""
    from tools import ui_game_assets_fetch as fetch
    def write(path: Path, payload: Any) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            if path.read_bytes() == data:
                return   # unchanged list: no write (and no gitignore check) on an incremental run
        except OSError:
            pass
        fetch._write(path, data)
    write(fetch.DB_DIR / "idolList.json", lists["idolList"])
    for idol_id, info in lists.items():
        if idol_id != "idolList":
            write(fetch.DB_IDOLS_DIR / f"idolInfo-{int(idol_id)}.json", info)


def download_items(should_stop, on_item=None) -> dict:
    """One rate-limited worker for Enza. Card data and art have independent hosts."""
    from tools import ui_game_assets_fetch as fetch
    fetcher = fetch.Fetcher(max_total=fetch.MAX_TOTAL_BYTES - fetch.DB_MAX_TOTAL_BYTES)
    fetcher.timeout = 10
    fetcher.should_stop = should_stop
    fetcher.on_item = on_item
    items = []
    error = None
    try:
        items.extend(fetch.fetch_enza(fetcher))
        items.extend(fetch.fetch_tiles(fetcher))
    except fetch.Paused:
        return {"items_paused": True}
    except (OSError, ValueError, OverflowError, fetch.RateLimited, http.client.HTTPException) as exc:
        error = str(exc)[:160]
    result = {"items_downloaded": sum(row["status"] == "downloaded" for row in items),
              "items_failed": sum(row["status"] not in ("present", "downloaded") for row in items)}
    if error is not None:
        result["items_error"] = error
        result["items_failed"] += 1
    return result


class ItemDownloads:
    """Only the main thread publishes manifests or sends progress to the host."""

    def __init__(self, should_stop):
        from tools import ui_game_assets_fetch as fetch
        self.total = len(fetch.ENZA_SOURCES) + len(fetch.ENZA_TILES)
        self.done = 0
        self.cancelled = threading.Event()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.future = self.pool.submit(download_items, lambda: self.cancelled.is_set() or should_stop(), self.advance)

    def advance(self):
        self.done += 1

    def finish(self, track, report):
        from tools import ui_game_assets as assets
        last_done = -1
        while not self.future.done():
            if self.done != last_done:
                last_done = self.done
                track.emit("items", items_done=last_done, items_total=self.total)
            wait([self.future], timeout=0.5)
        report.update(self.future.result())
        if report.get("items_paused"):
            raise imp.Paused("pause requested")
        if (assets.OUT_DIR / "manifest.json").is_file() and (report.get("items_downloaded") or assets.items_pending()):
            try:
                assets.refresh_item_images()
                report["host_synced"] = sync_host_assets(assets.OUT_DIR, include_cards=False)
            except (OSError, ValueError) as exc:
                report["items_error"] = str(exc)[:160]
                report["items_failed"] = max(1, report["items_failed"])

    def close(self):
        self.cancelled.set()
        self.pool.shutdown()


def refresh_icons(progress: Callable[[dict], None] | None = None, *, lists: dict | None = None,
                  local_lists: bool = False, reuse_ids: set[str] | None = None,
                  on_icons: Callable[[int, int], None] | None = None,
                  should_stop: Callable[[], bool] | None = None, background_items: bool = False,
                  on_build: Callable[[], None] | None = None) -> dict:
    """Optional existing thumbnail path: cached icons are reused, no host build."""
    from tools import ui_game_assets_fetch as fetch
    from tools import ui_game_assets as assets
    def signature() -> str:
        if not fetch.DB_CARDS_FILE.is_file():
            return ""
        rows = json.loads(fetch.DB_CARDS_FILE.read_text(encoding="utf-8")).get("cards", [])
        return sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
    before = signature()
    fetcher = fetch.Fetcher()
    fetcher.timeout = 15
    fetcher.should_stop = should_stop
    refresh_list = True
    if not local_lists and lists and "idolList" in lists:
        try:
            mirror_lists(lists)
            refresh_list = False
        except (OSError, ValueError, TypeError):
            refresh_list = True
    db_progress = on_icons if on_icons is not None else (
        None
        if progress is None
        else (lambda done, total: progress({"event": "card_library_progress", "phase": "icons",
                                            "updated_icons": done, "total_icons": total,
                                            "updated_cards": 0, "total_cards": None}))
    )
    report = fetch.fetch_db(fetcher, refresh_list=refresh_list,
                            **({"lists": lists, "reuse_ids": reuse_ids} if local_lists and lists else {}),
                            **({"progress": db_progress} if db_progress is not None else {}))
    if not background_items and not report.get("paused"):
        report.update(download_items(should_stop))
    items_downloaded = report.get("items_downloaded", 0)
    report["rebuilt"] = False
    # A missing thumbnail does not invalidate the successfully fetched catalogue or the other icons.
    catalog_ready = (report.get("catalog_complete") is True
                     or ("catalog_complete" not in report and not report.get("stopped")))
    partial_ready = fetch.DB_CARDS_FILE.is_file() and (report.get("downloaded", 0) > 0 or items_downloaded > 0)
    missing = not (assets.OUT_DIR / "manifest.json").is_file()
    if not missing and report.get("cards"):
        # A killed build can leave the current source index next to an older UI manifest.
        missing = assets.card_images_pending()
    if (catalog_ready or partial_ready) and (report["downloaded"] or items_downloaded or missing or signature() != before):
        if on_build is not None:
            on_build()
        assets.build(reuse_ids=reuse_ids)
        report["rebuilt"] = True
        report["host_synced"] = sync_host_assets(assets.OUT_DIR, reuse_ids=reuse_ids)
    return report


def installed_images() -> tuple[set[str], bool]:
    """Check published files without contacting the icon CDN or loading every source image."""
    from tools import ui_game_assets as assets
    folder = assets.OUT_DIR
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or not (folder / "manifest.js").is_file():
            return set(), False
        listed = {row["id"] for field in ("cards", "p_cards") for row in manifest[field]
                  if row["src"] == f"game-assets/cards/{row['id']}.png" and not row.get("thumbnail_missing")
                  and row.get("thumb_source") in ("wiki", "shinycolorsdb")}
        with os.scandir(folder / "cards") as files:
            available = {entry.name for entry in files if entry.is_file() and entry.stat().st_size}
        ready = {key for key in listed if f"{key}.png" in available}
        items_ready = bool(manifest.get("items") and manifest.get("icons")) and not assets.items_pending(manifest)
        return ready, items_ready
    except (OSError, KeyError, ValueError, TypeError):
        return set(), False


def local_icon_lists(root: Path) -> dict:
    """Repair missing images using the already checked catalogue, with no idol queries."""
    groups = {}
    for row in json.loads((root / "catalog.json").read_text(encoding="utf-8")):
        idol_id = row.get("idolId") if isinstance(row, dict) else None
        if type(idol_id) is not int or not 1 <= idol_id <= 9999:
            return {}
        groups.setdefault(idol_id, {"cardLists": []})["cardLists"].append(row)
    return {"idolList": [{"idolId": key} for key in groups], **groups}


def run_update(root: Path, *, max_cards: int = imp.HARD_MAX_IDS, all_cards: bool = False,
               with_icons: bool = False, client: imp.Importer | None = None,
               progress: Callable[[dict], None] | None = None, owned_profile: Path | None = None,
               stop_file: Path | None = None, clock: Callable[[], float] = time.monotonic,
               log: Callable[..., None] | None = None) -> dict:
    """Catalogue -> card art -> owned card details -> the rest (2026-12-15, user-approved order).

    Every finished card is on disk at once; a pause, network stop or kill keeps it and the next run continues.
    Batches are published atomically so the recommender can use owned cards before the rest arrive."""
    result = {"status": "stopped", "updated_cards": 0, "rebuilt": False,
              "complete": False, "cards_complete": False, "local_cards": None,
              "remaining_cards": None, "completed_batches": 0,
              "snapshots": [], "resumable": False, "error_kind": None,
              "owned_known": False, "owned_total": 0, "owned_ready": False}
    skipped: dict[str, str] = {}   # cards the source could not serve usably; the next update asks again
    items = None
    track = Tracker(progress, clock, log)
    verify: dict = {}   # done / total / hashed of the local checksum pass
    should_stop = (lambda: stop_file.exists()) if stop_file is not None else (lambda: False)
    owned = OwnedWatch(owned_profile)
    report: dict = {}  # Missing plan differs from a verified empty queue.
    remaining: list[str] = []  # stays pending until the snapshot is published
    staged: set[str] = set()
    wiki: list[dict] | None = None
    index: dict[str, dict] = {}

    def owned_set() -> set[str]:
        return set(owned.ids or ()) & set(index)

    def known_only() -> None:
        """Before (or without) the catalogue: the owned list is still known (2026-12-15: a paused/early-stopped run
        showed 「待扫描」 although the profile had 894 owned cards). Ready = every owned card already cached locally."""
        track.owned_known = owned.ids is not None
        if track.owned_known:
            try:
                local = set(cached_cards(root))
            except (OSError, ValueError, KeyError, TypeError):
                local = set()
            ids = set(owned.ids)
            track.owned_total = len(ids)
            track.owned_done = len(ids & local)
            track.owned_ready = bool(ids) and ids <= local

    def record_published(batch: dict) -> None:
        result["local_cards"] += len(staged.difference(previous))
        remaining[:] = [key for key in remaining if key not in staged]
        staged.clear()
        result["snapshots"].append(batch["snapshot"])
        result["readiness_counts"] = batch["readiness_counts"]
        result["updated_cards"] += batch["updated_cards"]
        result["rebuilt"] = True

    def recount() -> None:
        # Progress includes downloads in flight. Readiness requires an active snapshot.
        left = set(remaining) - staged
        mine = owned_set()
        track.owned_known = owned.ids is not None
        track.owned_total = len(mine)
        track.owned_done = len(mine - left)
        track.rest_total = len(index) - len(mine)
        track.rest_done = track.rest_total - len(left - mine)
        track.owned_ready = bool(mine) and mine.isdisjoint(remaining)
        if track.owned_ready:
            track.mark("owned_ready")

    try:
        if not 1 <= max_cards <= imp.HARD_MAX_IDS:
            raise imp.ImportRefused("每批卡明细数量必须在 1–100 之间")
        root.mkdir(parents=True, exist_ok=True)
        default_client = client is None
        if default_client:
            client = imp.Importer(root, cache_dir=root / "index-cache")
            # Start from the start-up check when it just found something; also resume an interrupted first catalogue.
            if library.planned_recently(library.load(root), REUSE_CHECK_SECONDS) or not (root / "catalog.json").is_file():
                client.fresh_seconds = REUSE_CHECK_SECONDS
        client.should_stop = should_stop
        client.on_wait = lambda seconds: track.emit(None, retry_in=max(1, int(seconds)), retry_kind=client.wait_kind)
        client.on_attempt = lambda attempt, attempts: (
            track.emit(None, attempt=attempt, attempts=attempts) if attempt > 1 else None)
        client.on_response = track.request
        client.on_bad = lambda card_id, reason: skipped.setdefault(card_id, reason)
        track.enter("connect", "catalog")
        lists: dict = {}
        # Verify local detail checksums while waiting for the server. Salvage may publish new files.
        pending = any(root.glob("pending-*"))
        with ThreadPoolExecutor(max_workers=1) as pool:
            verified = None if pending else pool.submit(cached_cards, root, verify)

            def on_catalog(done: int, total: int) -> None:
                track.enter("directory", catalog_done=done, catalog_total=total)

            try:
                recent = recent_catalog(root, client, on_catalog)
            except imp.ImportRefused as exc:
                if isinstance(exc, imp.SourceBusy) or not client.reused:
                    raise
                client.fresh_seconds = 0   # the remembered lists do not fit together: ask the source
                recent = recent_catalog(root, client, on_catalog)
            result["check_reused"] = client.reused > 0
            if recent:
                index, result["catalog_check"] = recent
            else:
                track.enter("directory")
                if (root / "catalog.json").is_file():
                    client.fresh_seconds = 0
                index = fetch_catalog(client, root, lists=lists, progress=on_catalog)
                result["catalog_check"] = "full"
            track.catalog_cards = len(index)
            track.mark("catalog")
            result["latest_release"] = max((str(row.get("release_date") or "") for row in index.values()), default="")
            # the detail plan (offline): a killed run's per-card files are enabled first; the counts feed the estimate
            if pending:
                track.enter("prepare")
                wiki = cached_wiki_cards()
                result["snapshots"].extend(salvage_pending(root, wiki))
                verified = pool.submit(cached_cards, root, verify)
            # Only this thread reports progress; the check itself runs in the pool.
            while not verified.done():
                track.enter("verify", verify_done=verify.get("done", 0), verify_total=verify.get("total", 0))
                wait([verified], timeout=0.3)
            previous = verified.result()
        report = update_plan(index, previous)
        result.update(report)
        remaining = list(report["pending"])
        # Count only checksum-verified cards and successfully published batches, never in-flight downloads.
        result["local_cards"] = len(previous)
        if default_client and report["changed"]:
            jobs, _ = imp.plan(report["changed"], index)
            client.etags = imp.previous_etags(root, {job["url"] for job in jobs})
        track.total_cards = len(remaining)
        result["remaining_cards"] = len(remaining)
        recount()
        # 2. card art in parallel from the CDN; the owned-card scan needs only these
        ready, items_ready = installed_images() if with_icons and recent else (set(), False)
        unavailable = library.unavailable_icons(library.load(root)).intersection(index) - ready
        if (with_icons and result["catalog_check"] == "recent" and items_ready
                and (ready | unavailable).issuperset(index)):
            track.icons_done = track.icons_total = len(index)
            result["icons"] = {"cards": len(index), "present": len(index) - len(unavailable), "downloaded": 0,
                               "missing_upstream": [{"card_id": key} for key in sorted(unavailable)],
                               "failed": [], "rebuilt": False, "reused": True}
        elif with_icons:
            track.enter("icons", "icons")
            if recent:
                lists = local_icon_lists(root)
            items = ItemDownloads(should_stop)

            def on_icons(done: int, total: int) -> None:
                track.icon_tick(done, total)
                track.emit(None)
            result["icons"] = refresh_icons(lists=lists, on_icons=on_icons, should_stop=should_stop,
                                            background_items=True, local_lists=bool(recent),
                                            on_build=lambda: track.enter("build"),
                                            reuse_ids=ready.intersection(index).difference(remaining))
            icons = result["icons"] if isinstance(result["icons"], dict) else {}
            if icons.get("paused") is True:
                raise imp.Paused("pause requested")
            if icons.get("network") is True:
                raise ConnectionError(str(icons.get("stopped") or "network"))
            counts = [icons.get(key) for key in ("present", "downloaded", "cards")]
            if all(type(value) is int for value in counts):
                missing = icons.get("missing_upstream")
                track.icons_done = max(track.icons_done, counts[0] + counts[1] + (len(missing) if isinstance(missing, list) else 0))
                track.icons_total = max(track.icons_total, counts[2])
        track.icons_ready = True
        track.mark("icons_ready")
        # 3. card details: owned cards first (when known), then the rest, newest and higher rarity first
        if remaining or items is not None:
            track.enter("details", "owned" if track.owned_known and not track.owned_ready else "rest")
        while len(remaining) > len(skipped):
            owned.refresh()
            recount()
            queue = order_pending([key for key in remaining if key not in skipped], index, owned.ids)
            mine = owned_set()
            group_owned = queue[0] in mine
            batch = []
            for card_id in queue:
                if (card_id in mine) != group_owned or len(batch) >= max_cards:
                    break
                batch.append(card_id)
            phase = "owned" if group_owned else "rest"
            track.emit(phase)
            if wiki is None:
                track.enter("prepare")
                wiki = cached_wiki_cards()   # read once per run (several seconds), not per batch
                track.enter("details")

            def on_card(card_id: str, _done: int, _total: int) -> None:
                staged.add(card_id)
                track.updated_cards += 1
                track.detail_tick()
                recount()
                track.emit(phase)
                # a scan or import finished mid-download: owned cards jump the queue
                if not group_owned and owned.refresh() and owned_set() & (set(remaining) - staged):
                    raise Reprioritise()

            try:
                batch_result = apply_update(root, index, {**report, "pending": batch}, client,
                                            max_cards=max_cards, wiki_cards=wiki, on_card=on_card)
            except Reprioritise as exc:
                partial = getattr(exc, "partial", None)
                if partial:
                    record_published(partial)
                result["reprioritised"] = result.get("reprioritised", 0) + 1
                continue
            if batch_result.get("snapshot"):
                record_published(batch_result)
                result["snapshot"] = batch_result["snapshot"]
            result["completed_batches"] += 1
            result["remaining_cards"] = len(remaining)
            recount()
            track.emit(phase, published=batch_result["updated_cards"])
            if not all_cards:
                break
        result["pending"] = list(remaining)
        result["remaining_cards"] = len(remaining)
        result["cards_complete"] = not remaining
        result["complete"] = not remaining
        result["status"] = "updated" if result["updated_cards"] else "unchanged"
        if not remaining:
            track.mark("full")
        if items is not None:
            track.enter("items")
            items.finish(track, result["icons"])
            if result["icons"].get("stopped") or result["icons"].get("failed"):
                result["status"] = "stopped"
                result["complete"] = False
                if isinstance(result["icons"].get("stopped"), str) and not result.get("error"):
                    result["error"] = result["icons"]["stopped"]
    except (imp.Paused, OSError, ValueError, KeyError, TypeError, http.client.HTTPException) as exc:
        partial = getattr(exc, "partial", None)
        if partial:
            record_published(partial)
        staged.clear()
        paused = isinstance(exc, imp.Paused)
        result["failed_phase"] = track.phase
        result["failed_step"] = track.step
        result.update(status="paused" if paused else "stopped", complete=False,
                      error=None if paused else str(exc)[:300],
                      error_kind="paused" if paused else "network" if is_network_error(exc) else "error",
                      resumable=True)
        if "pending" in report:
            result["pending"] = list(remaining)
            result["remaining_cards"] = len(remaining) if index else None
        if not paused:
            # pending tracks only atomically enabled batches; unfinished per-card files resume via salvage_pending
            sys.stderr.buffer.write(f"更新已停止：{exc}。已下载的部分已保存。\n".encode("utf-8"))
    finally:
        if items is not None:
            items.close()
    track.enter(None)
    try:
        cached = cached_cards(root) if result["local_cards"] is None else None
        if cached is not None:
            result["local_cards"] = len(cached)
        if result["error_kind"] in ("network", "paused"):
            # An interrupted check does not make a complete installed library incomplete.
            if "pending" in report:
                result["cards_complete"] = not remaining
            elif cached:
                local = imp.load_index([root / "catalog.json"])
                if local and not update_plan(local, cached)["pending"]:
                    result.update(cards_complete=True, catalog_cards=len(local),
                                  latest_release=max(str(row.get("release_date") or "") for row in local.values()))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        result.update(status="stopped", complete=False, error=f"无法核验本地卡数：{exc}")
    if index and "pending" in report:
        recount()
        try:
            icons = result.get("icons") or {}
            missing = icons.get("missing_upstream") or []
            result["todo"] = plan_next(
                root, index, cached_cards(root) if result["updated_cards"] else previous,
                images=ready if icons.get("reused") else None,
                unavailable={row["card_id"] for row in missing})
        except (OSError, ValueError, KeyError, TypeError):
            pass   # the next check rebuilds it
    else:
        known_only()
    result.update(owned_known=track.owned_known, owned_total=track.owned_total, owned_ready=track.owned_ready,
                  owned_done=track.owned_done, icons_ready=track.icons_ready, timings=track.timings,
                  catalog_cards=len(index) if index else result.get("catalog_cards"))
    result.update(stages=track.stages, verified_files=verify.get("total", 0), hashed_files=verify.get("hashed", 0),
                  verify_seconds=verify.get("seconds"))
    result["skipped"] = [{"card_id": key, "error": reason} for key, reason in sorted(skipped.items())]
    result["checked_at"] = datetime.now(timezone.utc).isoformat()
    track.log("end", status=result["status"], error=result.get("error"), error_kind=result["error_kind"],
              failed_step=result.get("failed_step"), seconds=round(clock() - track.started, 2), stages=track.stages,
              catalog_check=result.get("catalog_check"), verified_files=result["verified_files"],
              skipped=result["skipped"], hashed_files=result["hashed_files"], verify_seconds=result["verify_seconds"], updated_cards=result["updated_cards"])
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fetch", action="store_true", help="读取公共目录并更新；默认只预览本地缓存")
    mode.add_argument("--check-index", action="store_true", help="联网核对有没有新卡，只写入待办索引，不获取卡明细或图片")
    parser.add_argument("--max-cards", type=int, default=100, help="每批最多获取的新增/变更卡明细（1–100，默认只运行一批）")
    parser.add_argument("--all", action="store_true", help="与 --fetch 同用，按每批上限完成本次目录的全部新增/变更卡")
    parser.add_argument("--progress-json", action="store_true", help="向 stderr 输出按阶段和批次的 JSON 进度")
    parser.add_argument("--with-icons", action="store_true", help="同时补缺失卡图并更新卡选择列表；复用已有图片")
    args = parser.parse_args(argv)
    if not 1 <= args.max_cards <= imp.HARD_MAX_IDS:
        parser.error("--max-cards 必须在 1–100 之间")
    if args.all and not args.fetch:
        parser.error("--all 必须与 --fetch 同用")
    root = DEFAULT_ROOT
    log_folder = (imp.PRIVATE_ROOT if root == imp.DEFAULT_SNAPSHOT_ROOT else root) / "run_logs"
    try:
        if args.check_index:
            log, started = StageLog(log_folder), time.monotonic()
            client = imp.Importer(root, cache_dir=root / "index-cache")
            client.on_response = lambda info: log("request", **info)
            found = check_updates(root, client)
            log("check", **found, seconds=round(time.monotonic() - started, 2))
            print_json(found)
            return 0
        if not args.fetch:
            catalog = root / "catalog.json"
            index = imp.load_index([catalog]) if catalog.is_file() else imp.load_index(imp.DEFAULT_INDEXES)
            report = update_plan(index, cached_cards(root))
            print_json({**report, "status": "preview", "complete_catalog": catalog.is_file(),
                              "note": "仅本地预览；无 catalog.json 时使用已有旧索引，不能代表当前完整新卡；联网更新请加 --fetch"},
                       )
            return 0
        def progress_json(payload: dict) -> None:
            sys.stderr.buffer.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
            sys.stderr.buffer.flush()
        stop_file = root / STOP_FILE_NAME
        if not args.progress_json:   # the panel clears it before starting this process and may already ask for a pause
            try:
                stop_file.unlink(missing_ok=True)   # a pause request belongs to one run only
            except OSError:
                pass
        result = run_update(root, max_cards=args.max_cards, all_cards=args.all, with_icons=args.with_icons,
                            progress=progress_json if args.progress_json else None,
                            owned_profile=DEFAULT_PROFILE, stop_file=stop_file,
                            log=StageLog(log_folder))
        try:
            write_json(root / "last-update.json", result)
        except OSError as exc:
            result.update(status="stopped", complete=False, error=f"无法保存更新摘要：{exc}")
        print_json(result)
        return 1 if result["status"] == "stopped" else 0   # paused is a clean exit
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.stderr.buffer.write(f"更新已停止：{exc}。已启用的旧快照保留。\n".encode("utf-8"))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
