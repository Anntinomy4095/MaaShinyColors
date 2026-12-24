"""Bounded ShinyColorsDB card-detail importer (explicit IDs only, private snapshots).

Usage (network only with --fetch; default is a dry run that prints the plan):

    .venv/Scripts/python.exe tools/shinycolorsdb_import.py --ids 1040130050,2040060210 --fetch

* Mapping is exact: a 10-digit Enza ID must equal ``enzaId`` in a local index file
  (catalog / latestPInfo / latestSInfo / getAllTable shapes).  No name matching.
* Serial requests about 1 s apart (2026-12-15; a robots crawl-delay wins), no cookies,
  no redirects, robots.txt honoured, bounded body size, ETag/If-None-Match against
  earlier snapshots. 429/5xx and connection errors get a bounded backoff (Retry-After
  honoured); other HTTP errors stop. A pause is checked before every request.
* Raw JSON lands in ``dev_assets/private/shinycolorsdb/snapshot-YYYYMMDD/`` with
  a manifest (URL, sha256, retrieval time, cardHash).  Never commit these files.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import http.client
import json
from pathlib import Path
import random
import re
import socket
import sys
import time
from typing import Any, Callable, Iterable, Mapping
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener
from urllib.robotparser import RobotFileParser

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.card_library_index import age_seconds, publish

PRIVATE_ROOT = ROOT / "dev_assets" / "private"
DEFAULT_SNAPSHOT_ROOT = PRIVATE_ROOT / "shinycolorsdb"
DEFAULT_INDEXES = (
    PRIVATE_ROOT / "true_end" / "shinycolorsdb-20261006" / "catalog.json",
    PRIVATE_ROOT / "shinycolorsdb" / "latestPInfo.json",
    PRIVATE_ROOT / "shinycolorsdb" / "latestSInfo.json",
)
API_HOST = "api.shinycolors.moe"
API_BASE = f"https://{API_HOST}"
USER_AGENT = "MaaShinyColorsResearch/0.1 (+local card-data pilot; serial, cached)"
ROBOTS_AGENT = "MaaShinyColorsResearch"
DEFAULT_MAX_IDS = 20      # above this an explicit --allow-many is required
HARD_MAX_IDS = 100        # never a bulk fetch, even with --allow-many
MAX_BODY_BYTES = 2_000_000
# 2026-12-15 (user): about one request per second, serial; a robots crawl-delay above this still wins.
MIN_INTERVAL, MAX_INTERVAL = 1.0, 1.2
RETRY_STATUSES = (429, 500, 502, 503, 504)
CARD_STATUSES = (400, 404, 410, 422, 500, 502, 503, 504)   # may concern one card only (5xx after its retries)
MAX_BAD_CARDS = 5   # unusable cards in a row: the source itself changed or is down
MAX_ATTEMPTS = 4
INDEX_ATTEMPTS = 3        # catalogue check: the user is waiting, and 「重试」 is one click
# 2026-12-24: socket.create_connection gives *every* resolved address the full timeout (30 s x addresses x attempts of
# silence). One budget now covers all addresses; a slow trickle is bounded by the whole-response limit.
CONNECT_SECONDS = 10.0
READ_SECONDS = 15.0       # one TLS / header / body read
RESPONSE_SECONDS = 60.0   # the whole body
ROBOTS_SECONDS = 12 * 3600   # robots.txt may be cached for a day; asking every time cost a request plus the pacing gap
MAX_RETRY_AFTER = 120.0   # seconds; a longer Retry-After stops the run (resumable) instead of waiting
# 10-digit Enza ID: [12] = P/S, then 0 (ordinary) or 9 (IdolRoad 19xx / P-Cup 29xx special cards).
ENZA_RE = re.compile(r"^[12][09]\d{8}$")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
ENDPOINT = {"P": "/info/pCardInfo", "S": "/info/sCardInfo"}


class ImportRefused(ValueError):
    """Input or policy violation; nothing was fetched for the refused request."""


class InvalidIndex(ImportRefused):
    """An optional index was returned but cannot be trusted."""


class SourceBusy(ImportRefused):
    """The source asked for a longer wait than one bounded session allows; resume later."""


class Paused(Exception):
    """The user asked to pause; raised between requests, everything fetched so far is on disk."""


def retry_after_seconds(headers: Mapping[str, str] | None, default: float) -> float:
    """Seconds from a Retry-After header (delta-seconds form); the default when absent or unreadable."""
    value = {k.lower(): v for k, v in (headers or {}).items()}.get("retry-after")
    try:
        return max(0.0, float(str(value).strip())) if value is not None else default
    except ValueError:
        return default


def parse_ids(values: Iterable[str], *, allow_many: bool = False) -> list[str]:
    ids: list[str] = []
    for value in values:
        for part in re.split(r"[\s,]+", value.strip()):
            if not part:
                continue
            if not ENZA_RE.match(part):
                raise ImportRefused(f"not a 10-digit Enza card ID: {part!r}")
            if part not in ids:
                ids.append(part)
    if not ids:
        raise ImportRefused("--ids is required (explicit card list only)")
    if len(ids) > HARD_MAX_IDS:
        raise ImportRefused(f"{len(ids)} IDs exceeds the hard cap {HARD_MAX_IDS}; bulk fetch is not allowed")
    if len(ids) > DEFAULT_MAX_IDS and not allow_many:
        raise ImportRefused(f"{len(ids)} IDs exceeds {DEFAULT_MAX_IDS}; pass --allow-many after user approval")
    return ids


def _index_entries(payload: Any) -> Iterable[Mapping[str, Any]]:
    if isinstance(payload, list):
        for item in payload:
            if isinstance(item, Mapping):
                yield item
    elif isinstance(payload, Mapping):
        if "enzaId" in payload:
            yield payload
        for value in payload.values():
            if isinstance(value, (list, dict)):
                yield from _index_entries(value)


def load_index(paths: Iterable[Path]) -> dict[str, dict[str, Any]]:
    """Exact enzaId -> {card_uuid, kind, card_hash, name}; conflicting UUIDs are refused."""
    return index_cards((json.loads(path.read_text(encoding="utf-8")), str(path)) for path in map(Path, paths) if path.is_file())


def index_cards(sources: Iterable[tuple[Any, str]]) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for payload, source in sources:
        for entry in _index_entries(payload):
            enza, uuid, ctype = entry.get("enzaId"), entry.get("cardUuid"), entry.get("cardType")
            if not (isinstance(enza, str) and ENZA_RE.match(enza) and isinstance(uuid, str)
                    and UUID_RE.match(uuid) and isinstance(ctype, str) and ctype[:2] in ("P_", "S_")):
                continue
            row = dict(card_uuid=uuid, kind=ctype[0], card_type=ctype, card_hash=entry.get("cardHash"),
                       name=entry.get("cardName"), index_file=source,
                       release_date=str(entry.get("releaseDate") or "")[:10])
            old = index.get(enza)
            if old and (old["card_uuid"] != uuid or old["kind"] != row["kind"]):
                raise InvalidIndex(f"index conflict for {enza}: {old['card_uuid']} vs {uuid}")
            if not old or (row["card_hash"] and not old.get("card_hash")):
                index[enza] = row
    return index


def plan(ids: list[str], index: Mapping[str, Mapping[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    jobs, missing = [], []
    for enza in ids:
        row = index.get(enza)
        if row is None:
            missing.append(enza)
            continue
        if not enza.startswith("1" if row["kind"] == "P" else "2"):
            raise ImportRefused(f"{enza}: index kind {row['kind']} contradicts the ID prefix")
        url = f"{API_BASE}{ENDPOINT[row['kind']]}?{urlencode({'cardId': row['card_uuid']})}"
        jobs.append(dict(enza_id=enza, url=url, **row))
    return jobs, missing


def check_url(url: str) -> str:
    parts = urlsplit(url)
    if (parts.scheme != "https" or parts.hostname != API_HOST or parts.port or parts.username
            or parts.password or parts.fragment):
        raise ImportRefused("only https://api.shinycolors.moe is allowed")
    if parts.path not in (*ENDPOINT.values(), "/robots.txt", "/info/idolList", "/info/recentUpdate", "/info/idolInfo"):
        raise ImportRefused(f"endpoint not allowlisted: {parts.path}")
    if parts.path == "/info/idolInfo" and not re.fullmatch(r"idolId=[1-9]\d{0,3}", parts.query):
        raise ImportRefused("idolInfo requires one bounded numeric idolId")
    if parts.path in ("/robots.txt", "/info/idolList", "/info/recentUpdate") and parts.query:
        raise ImportRefused("unexpected query for index endpoint")
    return url


def resolve_out_dir(out_dir: Path | None, today: str) -> Path:
    path = Path(out_dir) if out_dir else DEFAULT_SNAPSHOT_ROOT / f"snapshot-{today}"
    if not path.resolve().is_relative_to(PRIVATE_ROOT.resolve()):
        raise ImportRefused("snapshots must stay under dev_assets/private")
    return path


def previous_etags(snapshot_root: Path, urls: set[str] | None = None) -> dict[str, dict[str, Any]]:
    """Latest known ETag/file per URL from earlier manifests (for If-None-Match); ``urls`` limits what is hashed."""
    known: dict[str, dict[str, Any]] = {}
    for manifest in sorted(Path(snapshot_root).glob("snapshot-*/manifest.json")):
        try:
            entries = json.loads(manifest.read_text(encoding="utf-8")).get("entries", [])
        except (OSError, ValueError):
            continue
        for e in entries:
            if e.get("etag") and e.get("file") and (urls is None or e.get("url") in urls):
                path = manifest.parent / e["file"]
                if path.is_file() and sha256(path.read_bytes()).hexdigest() == e.get("sha256"):
                    known[e["url"]] = dict(etag=e["etag"], path=path, sha256=e["sha256"])
    return known


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ImportRefused("redirect refused; review the source first")


Response = tuple[int, Mapping[str, str], bytes]


def bounded_connect(address, _timeout=None, source_address=None) -> socket.socket:
    """``socket.create_connection`` with one CONNECT_SECONDS budget shared by all resolved addresses."""
    infos = socket.getaddrinfo(*address, 0, socket.SOCK_STREAM)
    deadline = time.monotonic() + CONNECT_SECONDS
    error: OSError | None = None
    for position, (family, kind, proto, _, target) in enumerate(infos):
        sock = None
        try:
            sock = socket.socket(family, kind, proto)
            sock.settimeout(max(0.1, (deadline - time.monotonic()) / (len(infos) - position)))
            if source_address:
                sock.bind(source_address)
            sock.connect(target)
            sock.settimeout(READ_SECONDS)
            return sock
        except OSError as exc:
            error = exc
            if sock is not None:
                sock.close()
    raise error or OSError("no address for the data source")


class BoundedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = bounded_connect


class BoundedHTTPSHandler(HTTPSHandler):
    def https_open(self, req):
        return self.do_open(BoundedHTTPSConnection, req)


def read_body(response, clock: Callable[[], float] = time.monotonic) -> bytes:
    deadline = clock() + RESPONSE_SECONDS
    body = bytearray()
    while len(body) <= MAX_BODY_BYTES:
        chunk = response.read1(65536)
        if not chunk:
            expected = response.headers.get("Content-Length")
            if expected and expected.isdigit() and len(body) < int(expected):
                raise http.client.IncompleteRead(bytes(body), int(expected) - len(body))
            break
        body += chunk
        if clock() > deadline:
            raise TimeoutError(f"response not finished in {int(RESPONSE_SECONDS)} s")
    return bytes(body)


def urllib_transport(url: str, headers: Mapping[str, str]) -> Response:
    # no HTTPCookieProcessor: cookies never sent or stored
    opener = build_opener(NoRedirect(), BoundedHTTPSHandler())
    try:
        with opener.open(Request(url, headers=dict(headers)), timeout=READ_SECONDS) as response:
            return response.status, dict(response.headers.items()), read_body(response)
    except HTTPError as exc:
        if exc.code == 304:
            return 304, dict(exc.headers.items()), b""
        raise


class Importer:
    def __init__(self, out_dir: Path, *, transport: Callable[[str, Mapping[str, str]], Response] = urllib_transport,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
                 etags: Mapping[str, Mapping[str, Any]] | None = None, cache_dir: Path | None = None):
        self.out_dir, self.transport, self.sleep, self.clock = Path(out_dir), transport, sleep, clock
        self.etags = dict(etags or {})
        self.last_request: float | None = None
        self.min_interval = MIN_INTERVAL
        self.robots: RobotFileParser | None = None
        self.requests = 0
        self.cache_dir = cache_dir      # keeps robots.txt between processes
        self.fresh_seconds = 0.0        # an index checked this recently is used without a request (0 = always ask)
        self.reused = 0
        self.should_stop: Callable[[], bool] | None = None   # checked before every request (pause)
        self.on_wait: Callable[[float], None] | None = None  # told about each backoff (keeps the host's stall watchdog fed)
        self.wait_kind = "busy"   # why the current backoff waits: "busy" (the source asked) or "network"
        self.on_attempt: Callable[[int, int], None] | None = None   # (attempt, attempts) before every request
        self.on_bad: Callable[[str, str], None] | None = None   # (enza_id, reason): skip an unusable card, go on
        self.bad_streak = 0
        self.on_response: Callable[[dict[str, Any]], None] | None = None   # path, attempt, seconds, status or error

    def _send(self, url: str, headers: Mapping[str, str], attempt: int) -> Response:
        """One transport call, reported to ``on_response`` whatever its outcome."""
        started = self.clock()
        outcome: dict[str, Any] = {}
        try:
            response = self.transport(url, headers)
            outcome = {"status": response[0], "bytes": len(response[2])}
            return response
        except HTTPError as exc:
            outcome = {"status": exc.code}
            raise
        except Exception as exc:
            outcome = {"error": f"{type(exc).__name__}: {getattr(exc, 'reason', exc)}"[:160]}
            raise
        finally:
            if self.on_response is not None:
                self.on_response({"path": url.removeprefix(API_BASE), "attempt": attempt,
                                  "seconds": round(self.clock() - started, 2), **outcome})

    def _get(self, url: str, extra: Mapping[str, str] | None = None, *, attempts: int = MAX_ATTEMPTS) -> Response:
        check_url(url)
        last_exc: Exception | None = None
        for attempt in range(attempts):
            last = attempt == attempts - 1
            backoff = 2.0 ** attempt          # 1, 2, 4 s between attempts (plus the pacing gap)
            self.check_stop()
            if self.last_request is not None:
                gap = random.uniform(self.min_interval, max(self.min_interval, MAX_INTERVAL))
                wait = gap - (self.clock() - self.last_request)
                if wait > 0:
                    self.sleep(wait)
            self.last_request = self.clock()
            self.requests += 1
            if self.on_attempt is not None:
                self.on_attempt(attempt + 1, attempts)
            try:
                status, headers, body = self._send(url, {"User-Agent": USER_AGENT, "Accept": "application/json",
                                                         **(extra or {})}, attempt + 1)
            except HTTPError as exc:
                if exc.code in RETRY_STATUSES and not last:
                    last_exc = exc
                    self._backoff(retry_after_seconds(exc.headers, backoff), url)
                    continue
                raise
            except (OSError, http.client.HTTPException) as exc:   # URLError and TimeoutError are OSError
                if not last:
                    last_exc = exc
                    self._backoff(backoff, url, kind="network")
                    continue
                raise
            if len(body) > MAX_BODY_BYTES:
                raise ImportRefused(f"response exceeds {MAX_BODY_BYTES} bytes: {url}")
            if status in RETRY_STATUSES and not last:
                self._backoff(retry_after_seconds(headers, backoff), url)
                continue
            if status not in (200, 304):
                raise ImportRefused(f"HTTP {status} for {url}; stopping without retry")
            return status, headers, body
        assert last_exc is not None
        raise last_exc

    def check_stop(self) -> None:
        if self.should_stop is not None and self.should_stop():
            raise Paused("pause requested")

    def _backoff(self, seconds: float, url: str, *, kind: str = "busy") -> None:
        if seconds > MAX_RETRY_AFTER:
            raise SourceBusy(f"source asked to wait {int(seconds)} s: {url}")
        self.wait_kind = kind
        if self.on_wait is not None:
            self.on_wait(seconds)
        self.sleep(seconds)

    def _cached_robots(self) -> str | None:
        if self.cache_dir is None:
            return None
        try:
            saved = json.loads((self.cache_dir / "robots.json").read_text(encoding="utf-8"))
            return saved["text"] if age_seconds(saved["at"]) < ROBOTS_SECONDS and isinstance(saved["text"], str) else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _save_robots(self, text: str) -> None:
        if self.cache_dir is None:
            return
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            (self.cache_dir / "robots.json").write_text(
                json.dumps({"at": datetime.now(timezone.utc).isoformat(), "text": text}), encoding="utf-8")
        except OSError:
            pass

    def _robots(self) -> None:
        if self.robots is not None:
            return
        text = self._cached_robots()
        if text is None:
            try:
                status, _, body = self._get(f"{API_BASE}/robots.txt", attempts=INDEX_ATTEMPTS)
            except HTTPError as exc:
                if exc.code != 404:
                    raise
                status, body = 404, b""  # no robots file: standard semantics allow, still rate-limited
            text = body.decode("utf-8", "replace") if status == 200 else ""
            self._save_robots(text)
        robots = RobotFileParser()
        robots.parse(text.splitlines())
        delay = robots.crawl_delay(ROBOTS_AGENT)
        if delay and float(delay) > 60:
            raise ImportRefused("robots crawl-delay exceeds the bounded session")
        self.min_interval = max(MIN_INTERVAL, float(delay or 0))
        self.robots = robots

    def _previous_manifest(self) -> tuple[list[dict[str, Any]], int]:
        """Entries of an earlier batch in the same snapshot (checksum-verified) and its request count."""
        path = self.out_dir / "manifest.json"
        if not path.is_file():
            return [], 0
        old = json.loads(path.read_text(encoding="utf-8"))
        kept = []
        for e in old.get("entries", []):
            body = self.out_dir / str(e.get("file"))
            if not body.is_file() or sha256(body.read_bytes()).hexdigest() != e.get("sha256"):
                raise ImportRefused(f"existing snapshot entry drifted: {e.get('file')}; use a new --out-dir")
            kept.append(e)
        return kept, int(old.get("requests") or 0)

    def fetch_index(self, url: str, cache_dir: Path, *, save: bool = True) -> Any:
        """Read a small public index with the same robots, pacing and ETag policy as cards."""
        check_url(url)
        key = sha256(url.encode()).hexdigest()
        target, meta = cache_dir / f"{key}.json", cache_dir / f"{key}.meta.json"
        try:
            old = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):   # absent, or cut off by a kill or power loss: ask the source again
            old = {}
        old = old if isinstance(old, dict) else {}

        def write(path: Path, data: bytes) -> None:
            temp = path.with_suffix(".part")
            temp.write_bytes(data)
            publish(temp, path)
        valid = target.is_file() and sha256(target.read_bytes()).hexdigest() == old.get("sha256")
        if valid and self.fresh_seconds and age_seconds(old.get("checked_at")) < self.fresh_seconds:
            self.reused += 1
            return json.loads(target.read_text(encoding="utf-8"))
        self._robots()
        if not self.robots.can_fetch(ROBOTS_AGENT, url):
            raise ImportRefused(f"robots.txt disallows {url}")
        def save_meta(etag: str | None, digest: str) -> None:
            write(meta, json.dumps({"url": url, "etag": etag, "sha256": digest,
                                    "checked_at": datetime.now(timezone.utc).isoformat()}, indent=2).encode("utf-8"))
        status, headers, body = self._get(url, {"If-None-Match": old["etag"]}
                                          if valid and old.get("etag") else None, attempts=INDEX_ATTEMPTS)
        if status == 304:
            if not valid:
                raise InvalidIndex("304 without verified index cache")
            if save:
                save_meta(old["etag"], old["sha256"])
            return json.loads(target.read_text(encoding="utf-8"))
        headers = {k.lower(): v for k, v in headers.items()}
        if "json" not in headers.get("content-type", ""):
            raise InvalidIndex(f"non-JSON index response: {url}")
        payload = json.loads(body.decode("utf-8"))
        if save:
            cache_dir.mkdir(parents=True, exist_ok=True)
            write(target, body)
            save_meta(headers.get("etag"), sha256(body).hexdigest())
        return payload

    def _write_manifest(self, entries: list[dict[str, Any]], previous_requests: int) -> dict[str, Any]:
        manifest = dict(version=1, generated_by="tools/shinycolorsdb_import.py",
                        generated_at=datetime.now(timezone.utc).isoformat(), source=API_BASE,
                        note="Private research cache. Do not commit or redistribute.",
                        requests=previous_requests + self.requests, entries=entries)
        # temp + rename: a pause, kill or power loss never leaves a half-written manifest (resume reads it)
        target = self.out_dir / "manifest.json"
        temp = target.with_suffix(".json.part")
        temp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        for attempt in range(6):   # Windows indexers/antivirus may hold the old file for a moment
            try:
                temp.replace(target)
                break
            except PermissionError:
                if attempt == 5:
                    raise
                time.sleep(0.05 * (attempt + 1))
        return manifest

    def fetch(self, jobs: list[dict[str, Any]], *, progress: Any = None) -> dict[str, Any]:
        """Fetch ``jobs`` serially.  Batches into the same snapshot merge into one manifest
        (same card -> replaced); the manifest is rewritten after every card so a stop leaves
        an accurate record of what was saved.

        With ``on_bad`` a card the source cannot serve usably (404, 5xx after its retries, wrong identity, a version
        other than the catalogue's) is reported and left out; ``MAX_BAD_CARDS`` in a row still stop the run."""
        self.out_dir.mkdir(parents=True, exist_ok=True)
        previous, previous_requests = self._previous_manifest()
        batch_ids = {job["enza_id"] for job in jobs}
        entries = [e for e in previous if e.get("enza_id") not in batch_ids]
        self._robots()
        for done, job in enumerate(jobs, 1):
            self.check_stop()
            if not self.robots.can_fetch(ROBOTS_AGENT, job["url"]):
                raise ImportRefused(f"robots.txt disallows {job['url']}")
            try:
                entry = self._fetch_card(job)
            except (HTTPError, ValueError) as exc:
                about_card = exc.code in CARD_STATUSES if isinstance(exc, HTTPError) else not isinstance(exc, SourceBusy)
                self.bad_streak += 1
                if self.on_bad is None or not about_card or self.bad_streak >= MAX_BAD_CARDS:
                    raise
                self.on_bad(job["enza_id"], str(exc)[:200])
                continue
            self.bad_streak = 0
            entries.append(entry)
            self._write_manifest(entries, previous_requests)
            if progress is not None:
                progress(done, len(jobs))
        return self._write_manifest(entries, previous_requests)

    def _fetch_card(self, job: dict[str, Any]) -> dict[str, Any]:
        known = self.etags.get(job["url"])
        status, headers, body = self._get(job["url"], {"If-None-Match": known["etag"]} if known else None)
        retrieved = datetime.now(timezone.utc).isoformat()
        if status == 304:
            body = Path(known["path"]).read_bytes()
        ctype = {k.lower(): v for k, v in headers.items()}.get("content-type", "")
        if status == 200 and "json" not in ctype:
            raise ImportRefused(f"non-JSON response for {job['enza_id']}")
        card = json.loads(body.decode("utf-8"))
        if (not isinstance(card, Mapping) or card.get("enzaId") != job["enza_id"]
                or card.get("cardUuid") != job["card_uuid"]
                or not str(card.get("cardType", "")).startswith(job["kind"] + "_")):
            raise ImportRefused(f"response identity mismatch for {job['enza_id']}; stopping")
        changed = bool(job.get("card_hash") and card.get("cardHash") != job["card_hash"])
        if changed and self.on_bad is not None:
            raise ImportRefused(f"card version differs from the catalogue for {job['enza_id']}")
        name = f"{job['kind'].lower()}-{job['enza_id']}-{card.get('cardHash') or 'nohash'}.json"
        (self.out_dir / name).write_bytes(body)
        etag = {k.lower(): v for k, v in headers.items()}.get("etag") or (known or {}).get("etag")
        return dict(enza_id=job["enza_id"], card_uuid=job["card_uuid"], kind=job["kind"],
                            card_name=card.get("cardName"), url=job["url"], file=name,
                            sha256=sha256(body).hexdigest(), bytes=len(body), retrieved_at=retrieved,
                            http_status=status, etag=etag, card_hash=card.get("cardHash"),
                            index_card_hash=job.get("card_hash"),
                            card_hash_changed=changed,
                            last_modified=card.get("lastModified"), release_date=card.get("releaseDate"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ids", action="append", required=True, help="explicit 10-digit Enza IDs (comma separated)")
    ap.add_argument("--index", type=Path, action="append", help="local index JSON (default: private catalog/latest*)")
    ap.add_argument("--out-dir", type=Path, help="snapshot dir under dev_assets/private (default snapshot-YYYYMMDD)")
    ap.add_argument("--allow-many", action="store_true", help=f"permit more than {DEFAULT_MAX_IDS} IDs (user approval)")
    ap.add_argument("--fetch", action="store_true", help="actually perform network requests (otherwise dry run)")
    args = ap.parse_args(argv)
    try:
        ids = parse_ids(args.ids, allow_many=args.allow_many)
        jobs, missing = plan(ids, load_index(args.index or DEFAULT_INDEXES))
        today = datetime.now().strftime("%Y%m%d")
        out_dir = resolve_out_dir(args.out_dir, today)
    except ImportRefused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    for job in jobs:
        print(f"{job['enza_id']} {job['kind']} {job['card_uuid']} {job['name']}")
    for enza in missing:
        print(f"{enza} MISSING (no exact enzaId in local indexes; not fetched)")
    if not args.fetch:
        print(f"dry run: {len(jobs)} card(s) would be fetched into {out_dir}")
        return 0
    try:
        manifest = Importer(out_dir, etags=previous_etags(out_dir.parent)).fetch(jobs)
    except (ImportRefused, HTTPError, OSError, ValueError) as exc:
        print(f"stopped: {exc}", file=sys.stderr)
        return 1
    print(f"wrote {len(jobs)} card(s); manifest now lists {len(manifest['entries'])} card(s) in {out_dir} "
          f"({manifest['requests']} requests in total)")
    return 0 if not missing else 3


if __name__ == "__main__":
    sys.exit(main())
