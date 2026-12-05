#!/usr/bin/env python3
"""Offline replay of a recorded アイドル一覧 scan (``dev_assets/private/card-scan/card-scan-*``) through the current reader.

Reads the saved frames of one scan run with the run record's decision log (which frames were read, each step's measured
content shift), so every tile gets the same list slot (tab, row, column) as in the live run, then applies the current
``owned_levels.read_frame`` / ``card_list_scan.scan_result`` decision. No input, no host, no profile write.

    python tools/card_scan_replay.py dev_assets/private/card-scan/card-scan-20261008T222234Z [--json out.json]

The OCR of each Lv band is cached under ``dev_assets/private/work/tmp/card-scan-replay/`` (``--no-cache`` to skip).
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import pickle
import sys
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")   # the small card matmuls are ~70x slower with threaded BLAS here

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
CACHE_DIR = ROOT / "dev_assets" / "private" / "work" / "tmp" / "card-scan-replay"


def run_record(scan_dir: Path) -> dict:
    for suffix in (".json", "-partial.json"):
        path = scan_dir.with_name(scan_dir.name + suffix)
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    raise FileNotFoundError(f"没有扫描记录：{scan_dir}.json")


def read_plan(record: dict) -> list[tuple[int, str, int]]:
    """[(frame number, tab, content offset)] of every frame the live run read, from its log and measured shifts."""
    plan = []
    log = record.get("log") or []
    for tab in record.get("tabs") or []:
        name = tab["tab"]
        shifts = [s for s in tab.get("shifts") or [] if s.get("phase") == "scan" and s.get("direction") == "down"
                  and s.get("dy") is not None]
        if not shifts and not tab.get("frames"):
            continue
        first_shift = shifts[0]["frame"] if shifts else None
        # the first read frame: the last scan-step decision before the first measured shift of this tab
        starts = [e["frame"] for e in log if e.get("kind") == "scroll" and e.get("reason") == "scan"
                  and e.get("direction") == "down" and (first_shift is None or e["frame"] < first_shift)
                  and not any(p[0] == e["frame"] for p in plan)]
        if not starts:
            continue
        offset = 0
        plan.append((starts[-1], name, 0))
        for shift in shifts:
            if abs(shift["dy"]) <= 2:
                continue
            offset += shift["dy"]
            plan.append((shift["frame"], name, offset))
    return plan


class CachedOcr:
    def __init__(self, ocr, cache_path: Path | None):
        self.ocr, self.path = ocr, cache_path
        self.data = {}
        if cache_path is not None and cache_path.is_file():
            self.data = pickle.loads(cache_path.read_bytes())

    def __call__(self, bgr, roi):
        import numpy as np

        x, y, w, h = (int(v) for v in roi)
        key = hashlib.sha1(np.ascontiguousarray(bgr[y:y + h, x:x + w]).tobytes() + repr(roi).encode()).hexdigest()
        if key not in self.data:
            if self.ocr is None:
                raise KeyError("OCR 缓存缺项且未加载 OCR 模型")
            self.data[key] = self.ocr(bgr, roi)
        return self.data[key]

    def save(self):
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_bytes(pickle.dumps(self.data))


def replay(scan_dir: Path, index=None, ocr=None, use_cache: bool = True) -> dict:
    from PIL import Image

    from agent.core import card_inventory as ci
    from agent.core import card_list_scan as cs
    from agent.core import owned_levels as ol

    scan_dir = Path(scan_dir)
    record = run_record(scan_dir)
    index = index or ci.CardIndex.from_assets()
    if ocr is None:
        from tests.maa_probe import MODEL

        try:
            ocr = ol.maa_ocr(MODEL)
        except Exception:          # cache-only replay
            ocr = None
    cached = CachedOcr(ocr, CACHE_DIR / f"{scan_dir.name}.pkl" if use_cache else None)
    records = []
    for frame_no, tab, offset in read_plan(record):
        path = scan_dir / f"frame-{frame_no:03d}.png"
        if not path.is_file():
            continue
        with Image.open(path) as image:
            frame = image.convert("RGB")
        for rec in ol.read_frame(frame, index, cached, frame_name=f"{tab}#{frame_no}"):
            rec = dict(rec, tab=tab)
            col = int(rec["slot"].split("c")[1]) - 1
            rec["abs_slot"] = [round((offset + rec["box"][1] - cs.VIEWPORT[0]) / cs.ROW_PITCH), col]
            records.append(rec)
    cached.save()
    orders = {t["tab"]: (t["order"]["key"], t["order"]["direction"]) for t in record.get("tabs") or [] if t.get("order")}
    out = cs.scan_outcome(records, index=index, orders=orders)
    return {"records": records, **out}


def summary(result: dict) -> dict:
    """Per-tab counts: slots, read, 待确认 (by reason), blank, unread."""
    out = {}
    cards = result["cards"]
    for tab, lead in (("produce", "1"), ("support", "2")):
        slots = collections.defaultdict(list)
        for rec in result["records"]:
            if rec.get("tab") == tab:
                slots[tuple(rec["abs_slot"])].append(rec)
        blank = sum(1 for recs in slots.values() if all(r.get("blank") or r.get("status") == "blank" for r in recs))
        read = sum(1 for c in cards if c.startswith(lead))
        unknown_lb = sum(1 for c, v in cards.items() if c.startswith(lead) and v.get("limit_break") is None)
        unknown_lv = sum(1 for c, v in cards.items() if c.startswith("2") and lead == "2" and v.get("level") is None)
        cands = {c: v for c, v in (result.get("candidates") or {}).items() if c.startswith(lead) and c not in cards}
        reasons = collections.Counter((v.get("reason") or "?").split(";")[0].split("：")[0] for v in cands.values())
        out[tab] = {"slots": len(slots), "blank": blank, "read": read, "lb_unknown": unknown_lb, "lv_unknown": unknown_lv,
                    "eliminated": sum(1 for e in result.get("eliminated") or () if e["tab"] == tab),
                    "candidates": len(cands), "candidate_reasons": dict(reasons),
                    "unread_slots": result["unread"].get(tab, 0)}
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("scan_dirs", nargs="+", type=Path)
    parser.add_argument("--json", type=Path)
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument("--pickle", type=Path, help="also dump the full result (records) for analysis")
    args = parser.parse_args(argv)
    from agent.core import card_inventory as ci

    index = ci.CardIndex.from_assets()
    report = {}
    for scan_dir in args.scan_dirs:
        result = replay(scan_dir, index=index, use_cache=not args.no_cache)
        report[scan_dir.name] = {"summary": summary(result),
                                 "candidates": result["candidates"],
                                 "cards": {c: {k: v.get(k) for k in ("level", "limit_break", "confidence", "slot")}
                                           for c, v in result["cards"].items()}}
        print(scan_dir.name, json.dumps(report[scan_dir.name]["summary"], ensure_ascii=False), flush=True)
        if args.pickle:
            with open(args.pickle.with_name(f"{args.pickle.stem}-{scan_dir.name}.pkl"), "wb") as fh:
                pickle.dump(result, fh)
    if args.json:
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
