"""Give a development worktree the private sample frames its native-replay tests need.

A worktree under ``dev_assets/private/work`` has none of the main checkout's private captures, so those tests skip
silently. This copies only the dated sample folders that ``tests/*.py`` name (never state, logs, profiles or folders the
tests write) from the main checkout; nothing in the main checkout is changed. Copies stay under ``dev_assets/private``.

    python tools/worktree_frames.py          # list what is missing and its size
    python tools/worktree_frames.py --copy   # copy it
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = Path("dev_assets/private")
NESTED = ("card-scan", "knowhow-scan", "recordings", "sample-live-20261011", "work/issues",   # named one level deeper
          "run_logs/samples", "run_logs/diagnostics/failures", "browser_tasks", "in_app_browser", "daily_navigation", "wing_samples")
# single fixed inputs inside folders that also hold state or files the tests write
REFERENCES = ("mission-claim/silver-reference.png", "mission-claim/bronze-reference.png",
              "mission-claim/bronze-reference.json", "b5-replay/match-confirm-a2s6.png")
PLAIN = {"ocr-eval", "wing-demo-analysis", "wing-demo2-analysis", "wing-demo3-analysis", "wing-demo4-analysis"}
SAMPLE = re.compile(r"2026-?\d\d-?\d\d|^nav-v\d|-frames$|-results$")
NEVER = re.compile(r"^synthetic|synthetic$|webview2|profile|^b5-replay|^shop-b4-replay|runner-pending", re.I)


def main_checkout(root: Path = ROOT) -> Path | None:
    return next((p for p in root.parents if (p / ".git").is_dir() and (p / PRIVATE).is_dir()), None)


def wanted(main: Path, root: Path = ROOT) -> list[Path]:
    """Relative (to dev_assets/private) sample folders or files that the tests name and this worktree lacks."""
    text = "\n".join(p.read_text(encoding="utf-8") for p in (root / "tests").rglob("*.py"))
    tokens = set(re.findall(r"[\w.-]+", text))
    # a name may be written in parts ("wing-demo3-20261006-1643-0" + "2/..."): accept a long literal prefix
    prefixes = tuple(t for t in tokens if len(t) >= 20 and SAMPLE.search(t))
    out = []
    for parent in ("", *NESTED):
        base = main / PRIVATE / parent
        if not base.is_dir():
            continue
        for entry in os.scandir(base):
            name, relative = entry.name, Path(parent) / entry.name
            named = name in tokens or Path(name).stem in tokens or name.startswith(prefixes)
            if (named and (SAMPLE.search(name) or name in PLAIN or parent and len(name) >= 12) and not NEVER.search(name)
                    and relative.as_posix() not in NESTED and not (root / PRIVATE / relative).exists()):
                out.append(relative)
    out += [r for r in map(Path, REFERENCES)
            if (main / PRIVATE / r).is_file() and not (root / PRIVATE / r).exists()]
    return sorted(out)


def files(path: Path) -> list[Path]:
    return [path] if path.is_file() else [Path(d) / f for d, _, names in os.walk(path) for f in names]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--copy", action="store_true")
    args = parser.parse_args(argv)
    main_root = main_checkout()
    if main_root is None:
        print("不是主仓库内的工作树，无需复制")
        return 0
    items = [(r, files(main_root / PRIVATE / r)) for r in wanted(main_root)]
    items = [(r, found) for r, found in items if found]     # emptied in the main checkout: the sample is gone
    total = 0
    for relative, found in items:
        size = sum(f.stat().st_size for f in found)
        total += size
        print(f"{size / 1e6:9.1f} MB {len(found):6d} {relative.as_posix()}")
    print(f"合计 {len(items)} 项，{total / 1e9:.2f} GB，可用 {shutil.disk_usage(ROOT).free / 1e9:.0f} GB")
    if args.copy:
        def copy(path):
            target = ROOT / PRIVATE / path.relative_to(main_root / PRIVATE)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(copy, [f for _, found in items for f in found]))
        print("已复制")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
