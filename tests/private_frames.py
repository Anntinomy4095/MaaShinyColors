"""Skip a replay test while its private screenshots are absent (list to capture again:)."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

PRIVATE = Path(__file__).resolve().parents[1] / "dev_assets" / "private"


def needs_frames(*frames: str | Path):
    """``frames``: paths under dev_assets/private the test cannot run without."""
    missing = [name for name in frames if not (PRIVATE / name).is_file()]
    return unittest.skipIf(missing, "缺少截图：" + (str(missing[0]) if missing else ""))


def needs_manifest_frames(manifest: Path):
    """``manifest``: {label: [absolute frame path, ...]}; skipped when a labelled frame is gone."""
    if not manifest.is_file():
        return unittest.skip("缺少截图清单：" + manifest.name)
    paths = [Path(p) for frames in json.loads(manifest.read_text(encoding="utf-8")).values() for p in frames]
    missing = sum(not p.is_file() for p in paths)
    return unittest.skipIf(missing, f"缺少截图：{manifest.parent.name} {missing}/{len(paths)}")
