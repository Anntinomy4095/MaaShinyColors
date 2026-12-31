"""Sync community CSV tables and optional story SQLite index into dev_assets/private/translation/sc-text.

Supports local directories, local zip archives, or downloading the public archive of
ShinyGroup/SCTranslationData on explicit invocation (CLI, or the 「资源」 page button through the host's
UiTranslationLibrary, which passes --progress-json). Never commits or distributes third-party text, and never
evaluates expressions from CSV data. The old folder dev_assets/private/work/sc-text is still read until the new one
has data (agent.core.immersive_dictionary.resolve_local_tables).

--progress-json: one JSON line per progress step on stderr ({"event": "translation_library_progress", "phase":
"download" | "extract" | "story", ...}) and one JSON report on stdout; a successful sync also writes last-sync.json
into the destination.
"""

import argparse
import csv
from datetime import datetime, timezone
import io
import json
from pathlib import Path, PurePosixPath
import re
import sqlite3
import sys
import time
import unicodedata
import urllib.error
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent.core.file_replace import replace_file  # noqa: E402
from agent.core.immersive_dictionary import (  # noqa: E402
    SYNC_TABLES,
    _DIGITS,
    _HAS_CJK,
    _HAS_JP_OR_CJK,
    _INVALID,
    _smart_join,
    close_story_connections,
)

DEFAULT_URL = "https://github.com/ShinyGroup/SCTranslationData/archive/refs/heads/master.zip"
REPORT_NAME = "last-sync.json"
DOWNLOAD_NAME = ".sctranslation-download.zip"
PROGRESS_EVENT = "translation_library_progress"


def _no_progress(_phase: str, **_fields) -> None:
    return None


def _count_csv_sources(from_dir: Path | None, from_zip: Path | None) -> int:
    if from_dir is not None:
        return sum(1 for _ in _find_data_dir(from_dir).rglob("*.csv"))
    assert from_zip is not None
    with zipfile.ZipFile(from_zip, "r") as zf:
        prefix = _find_data_prefix_in_zip(zf)
        total = 0
        for info in zf.infolist():
            if info.is_dir() or not info.filename.lower().endswith(".csv"):
                continue
            if prefix is not None:
                try:
                    PurePosixPath(info.filename).relative_to(prefix)
                except ValueError:
                    continue
            total += 1
        return total


def _download(url: str, target: Path, progress) -> None:
    """Fetch the archive into a fixed file beside the tables (overwritten by the next run, removed after a sync)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "MaaShinyColors-OfflineSync/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp, target.open("wb") as out:
        try:
            total = max(0, int(resp.headers.get("Content-Length") or 0))
        except ValueError:
            total = 0
        done = 0
        last = 0.0
        progress("download", done=0, total=total)
        while chunk := resp.read(65536):
            out.write(chunk)
            done += len(chunk)
            now = time.monotonic()
            if now - last >= 0.5:
                last = now
                progress("download", done=done, total=total)
        progress("download", done=done, total=total or done)


def _find_data_prefix_in_zip(zf: zipfile.ZipFile) -> PurePosixPath | None:
    for name in zf.namelist():
        p = PurePosixPath(name)
        if "data" in p.parts:
            idx = p.parts.index("data")
            return PurePosixPath(*p.parts[: idx + 1])
    return None


def _find_data_dir(base: Path) -> Path:
    if (base / "data").is_dir():
        return base / "data"
    return base


def _iter_csv_sources(from_dir: Path | None, from_zip: Path | None):
    """Yield (rel_posix_parts, bytes_content) for CSVs under data/."""
    if from_dir is not None:
        data_root = _find_data_dir(from_dir)
        for path in sorted(data_root.rglob("*.csv")):
            yield path.relative_to(data_root).parts, path.read_bytes()
        return

    assert from_zip is not None
    with zipfile.ZipFile(from_zip, "r") as zf:
        prefix = _find_data_prefix_in_zip(zf)
        for info in sorted(zf.infolist(), key=lambda i: i.filename):
            if info.is_dir() or not info.filename.lower().endswith(".csv"):
                continue
            p = PurePosixPath(info.filename)
            if prefix is not None:
                try:
                    rel = p.relative_to(prefix)
                except ValueError:
                    continue
                parts = rel.parts
            else:
                parts = p.parts
            if parts:
                yield parts, zf.read(info.filename)


def _atomic_write_bytes(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_bytes(data)
    replace_file(tmp, target)


def _extract_story_pairs(raw: bytes) -> list[tuple[str, str]]:
    text = raw.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    fields = reader.fieldnames or ()
    if "trans" not in fields or ("text" not in fields and "name" not in fields):
        return []
    pairs: list[tuple[str, str]] = []
    for row in reader:
        source = row.get("text") or ""
        target = row.get("trans") or ""
        if not source or not target:
            continue
        src_norm = unicodedata.normalize("NFKC", source).replace(r"\n", "\n")
        tgt_norm = unicodedata.normalize("NFKC", target).replace(r"\n", "\n")
        left = src_norm.splitlines()
        right = tgt_norm.splitlines()
        if len(left) == len(right):
            for o, t in zip(left, right):
                k = "".join(o.split())
                v = t.strip()
                if (4 <= len(k) <= 240 and 2 <= len(v) <= min(280, max(16, int(len(k) * 3.5)))
                        and k != v and not k.isascii() and not _INVALID.search(k + v)
                        and _HAS_JP_OR_CJK.search(k) and _HAS_CJK.search(v)
                        and _DIGITS.findall(k) == _DIGITS.findall(v)):
                    pairs.append((k, v))
        if len(left) > 1 or len(right) > 1:
            k = "".join(src_norm.split())
            v = _smart_join(right)
            if (4 <= len(k) <= 240 and 2 <= len(v) <= min(280, max(16, int(len(k) * 3.5)))
                    and k != v and not k.isascii() and not _INVALID.search(k + v)
                    and _HAS_JP_OR_CJK.search(k) and _HAS_CJK.search(v)
                    and _DIGITS.findall(k) == _DIGITS.findall(v)):
                pairs.append((k, v))
    return pairs


def _write_story_sqlite(dest: Path, index: dict[str, str | None]) -> tuple[int, int]:
    db_path = dest / "story.sqlite"
    tmp_path = dest / "story.sqlite.tmp"
    if tmp_path.exists():
        tmp_path.unlink()
    clean = [(k, v) for k, v in index.items() if v is not None]
    conflicts = len(index) - len(clean)
    conn = sqlite3.connect(tmp_path)
    try:
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("CREATE TABLE lines (src TEXT PRIMARY KEY, trans TEXT NOT NULL)")
        conn.executemany("INSERT INTO lines (src, trans) VALUES (?, ?)", clean)
        conn.commit()
    finally:
        conn.close()
    close_story_connections()
    replace_file(tmp_path, db_path)
    return len(clean), conflicts


def sync(
    dest: Path,
    *,
    from_dir: Path | None = None,
    from_zip: Path | None = None,
    url: str = DEFAULT_URL,
    with_story: bool = False,
    progress=_no_progress,
) -> dict[str, int]:
    """Sync top-level/etc CSVs and optionally build story.sqlite."""
    dest.mkdir(parents=True, exist_ok=True)
    temp_zip: Path | None = None
    if from_dir is None and from_zip is None:
        temp_zip = dest.parent / DOWNLOAD_NAME
        _download(url, temp_zip, progress)
        from_zip = temp_zip

    try:
        ui_written: set[str] = set()
        etc_written = 0
        story_files = 0
        story_index: dict[str, str | None] = {}
        total_files = _count_csv_sources(from_dir, from_zip)
        progress("extract", done=0, total=total_files)

        for done, (parts, data) in enumerate(_iter_csv_sources(from_dir, from_zip), start=1):
            if done % 100 == 0:
                progress("extract", done=done, total=total_files)
            if len(parts) == 1:
                _atomic_write_bytes(dest / parts[0], data)
                ui_written.add(parts[0])
            elif len(parts) == 2 and parts[0] == "etc":
                if parts[1] not in ui_written:
                    _atomic_write_bytes(dest / parts[1], data)
                    etc_written += 1
            elif with_story and parts[0] == "story":
                story_files += 1
                for k, v in _extract_story_pairs(data):
                    if story_index.setdefault(k, v) != v:
                        story_index[k] = None

        story_lines = 0
        story_conflicts = 0
        if with_story:
            progress("story", done=len(story_index), total=len(story_index))
            story_lines, story_conflicts = _write_story_sqlite(dest, story_index)

        return {
            "ui_csvs": len(ui_written),
            "etc_csvs": etc_written,
            "story_files": story_files,
            "story_lines": story_lines,
            "story_conflicts": story_conflicts,
        }
    finally:
        if temp_zip is not None and temp_zip.exists():
            temp_zip.unlink()


def write_report(dest: Path, stats: dict[str, int], *, with_story: bool) -> dict:
    report = {
        "status": "updated",
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "with_story": with_story,
        **stats,
    }
    target = dest / REPORT_NAME
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False) + "\n", encoding="utf-8")
    replace_file(tmp, target)
    return report


def _json_progress(phase: str, **fields) -> None:
    print(json.dumps({"event": PROGRESS_EVENT, "phase": phase, **fields}), file=sys.stderr, flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dest", type=Path, default=SYNC_TABLES)
    parser.add_argument("--from-dir", type=Path, default=None)
    parser.add_argument("--from-zip", type=Path, default=None)
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--with-story", action="store_true")
    parser.add_argument("--progress-json", action="store_true",
                        help="progress lines on stderr and one JSON report on stdout")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        stats = sync(
            args.dest,
            from_dir=args.from_dir,
            from_zip=args.from_zip,
            url=args.url,
            with_story=args.with_story,
            progress=_json_progress if args.progress_json else _no_progress,
        )
    except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
        if not args.progress_json:
            raise
        reason = getattr(error, "reason", None) or error
        print(json.dumps({"status": "failed", "error_kind": "network", "error": str(reason)[:200]}, ensure_ascii=False), flush=True)
        return 2
    except (OSError, zipfile.BadZipFile, sqlite3.Error, csv.Error) as error:
        if not args.progress_json:
            raise
        print(json.dumps({"status": "failed", "error_kind": "local", "error": str(error)[:200]}, ensure_ascii=False), flush=True)
        return 3
    report = write_report(args.dest, stats, with_story=args.with_story)
    if args.progress_json:
        print(json.dumps(report, ensure_ascii=False), flush=True)
        return 0
    print(
        f"同步完成: UI CSV {stats['ui_csvs']} 个, etc CSV {stats['etc_csvs']} 个, "
        f"剧情文件 {stats['story_files']} 个, 索引句数 {stats['story_lines']} 条 "
        f"(冲突丢弃 {stats['story_conflicts']} 条) -> {args.dest}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
