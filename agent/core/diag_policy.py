"""Diagnostic-image policy (issue #2, 2026-12-03): development sampling is off unless MAA_DIAG_SAMPLING=1.

The W.I.N.G. unknown-screen / OCR-evaluation / APPEAL follow-up / trouble-rate frames are only needed to write new
recognition rules offline; a normal run must not fill the disk with them. Failure snapshots and task evidence frames are
kept (the issue bundle uses them) and capped by the host (UiStorage). Tests that point ``unknown_dir`` at a temp folder
are not affected: only the shared ``dev_assets/private`` folders are gated.
"""
from __future__ import annotations

import os
from pathlib import Path

from agent.core.file_replace import replace_file

ENV_NAME = "MAA_DIAG_SAMPLING"
DECISION_LIVE_MAX_BYTES = 4 * 1024 * 1024


def sampling_enabled(env=None) -> bool:
    return (os.environ if env is None else env).get(ENV_NAME) == "1"


def sampling_allowed(folder, shared_default) -> bool:
    """False for the shared private sampling folder while sampling is off; temp / explicit folders stay usable."""
    if folder is None:
        return False
    return sampling_enabled() or Path(folder) != Path(shared_default)


def rotate_if_large(path, limit=DECISION_LIVE_MAX_BYTES) -> None:
    """Append-only trace files keep one previous generation (``<name>.1``) so they cannot grow without bound."""
    path = Path(path)
    try:
        if path.is_file() and path.stat().st_size > limit:
            replace_file(path, path.with_name(path.name + ".1"))
    except OSError:
        pass
