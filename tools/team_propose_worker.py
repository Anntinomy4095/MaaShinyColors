#!/usr/bin/env python3
"""Long-lived 推荐编队 worker: the host starts it once and sends one JSON line per request on stdin.

Request:  {"id": 7, "argv": ["--owned", "<profile>", "--p-card", "auto", "--primary", "auto", "--engine", "v2", ...]}
          (the same arguments as tools/auto_team_propose.py; --data-root is given once on this worker's command line)
Output:   the CLI's own stdout lines ({"progress": ...}, the summary line, {"error": code, ...}), then
          {"worker_done": 7, "exit": <CLI exit code>, "ms": <request ms>, "index": {builds, hits, build_ms}}.
Startup:  {"worker_ready": true, "pid": ...} once the modules are imported.

The prepared card index (agent/core/team_index.PreparedIndex) stays in memory and is rebuilt when a library, id map or
settings file changes (mtime/size key) or the rules / model version changes. Owned cards and Lv/凸 are read again on
every request. When a source file of the loaded modules changes, the worker answers {"worker_done": id, "exit": 75,
"stale": true} without running and exits; the host then runs the one-shot CLI and starts a fresh worker next time.
Ends on stdin EOF. Local files only: no device, no input, no network.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

EXIT_STALE = 75


def code_signature(root: Path = ROOT) -> dict[str, tuple]:
    """(mtime_ns, size) of every loaded module file inside the repository."""
    out = {}
    for module in list(sys.modules.values()):
        path = getattr(module, "__file__", None)
        if not path:
            continue
        try:
            resolved = Path(path).resolve()
            if not resolved.is_relative_to(root):
                continue
            st = resolved.stat()
        except (OSError, ValueError):
            continue
        out[str(resolved)] = (st.st_mtime_ns, st.st_size)
    return out


def code_changed(signature: dict[str, tuple]) -> bool:
    for path, key in signature.items():
        try:
            st = os.stat(path)
        except OSError:
            return True
        if (st.st_mtime_ns, st.st_size) != key:
            return True
    return False


def emit(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False), flush=True)


def handle(request: dict, index, propose_main) -> int:
    argv = request.get("argv")
    if not isinstance(argv, list) or not all(isinstance(a, str) for a in argv) or "--data-root" in argv:
        emit({"error": "invalid_request"})
        return 2
    try:
        return int(propose_main(argv, index=index) or 0)
    except SystemExit as stop:        # argparse refusal
        return stop.code if isinstance(stop.code, int) else 2


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="推荐编队常驻进程（stdin/stdout JSON 行）")
    parser.add_argument("--data-root", type=Path, help="私有资料根目录（同 auto_team_propose --data-root）")
    parser.add_argument("--warm", action="store_true", help="启动后立即建立卡库索引")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.data_root:
        os.environ["MAA_PRIVATE_ROOT"] = str(args.data_root.resolve())
    from agent.core.team_index import PreparedIndex
    from agent.core import team_recommend  # noqa: F401  (import cost paid once)
    from tools.auto_team_propose import main as propose_main
    index = PreparedIndex()
    if args.warm:
        index.prepare()
    signature = code_signature()
    emit({"worker_ready": True, "pid": os.getpid()})
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
            rid = request["id"]
        except (ValueError, KeyError, TypeError):
            emit({"worker_done": None, "exit": 2, "error": "invalid_request"})
            continue
        if code_changed(signature):
            emit({"worker_done": rid, "exit": EXIT_STALE, "stale": True})
            return EXIT_STALE
        started = perf_counter()
        code = handle(request, index, propose_main)
        emit({"worker_done": rid, "exit": code, "ms": round((perf_counter() - started) * 1000, 1),
              "index": {k: index.stats[k] for k in ("builds", "hits", "build_ms")}})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
