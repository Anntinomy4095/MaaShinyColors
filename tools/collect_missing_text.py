"""Offline batch: find untranslated Japanese UI text in local 1280x720 game screenshots.

Reads PNGs already saved under dev_assets/private (never the running game, never input), drops repeated screens,
reads each distinct screen with the translation layer's OCR and dictionary in a few low-priority processes, and
ranks every line still left in Japanese by how many distinct screens show it: fixed UI text repeats across
screens, OCR fragments and idol lines rarely do. Results are cached per screen, so a stopped run resumes.

    python tools/collect_missing_text.py                 # all local screenshots
    python tools/collect_missing_text.py --limit 200     # a quick sample
    python tools/collect_missing_text.py --report-only   # rewrite the CSV from the cache

Output (private, never committed): dev_assets/private/work/translation-review/batch-missing.csv
"""

import argparse
import csv
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from agent.core.file_replace import replace_file  # noqa: E402

from PIL import Image  # noqa: E402

PRIVATE = ROOT / "dev_assets" / "private"
REVIEW = PRIVATE / "work" / "translation-review"
CACHE = REVIEW / "batch-cache.jsonl"
OUTPUT = REVIEW / "batch-missing.csv"
CANVAS = (1280, 720)
# Folders holding card art, downloaded references, UI self-test output or other non-game images.
SKIP_PARTS = {"game-assets", "game-assets-src", "thumbs", "ui-selftest", "translation-review", "models", "videos",
              "easter-eggs", "icons", "promo"}
HEADER = ["text", "trans", "frames", "shots", "scenes", "reason", "example", "x", "y", "w", "h"]


def below_normal_priority():
    """Keep the game and the host responsive while the batch runs."""
    if os.name == "nt":
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.SetPriorityClass(kernel.GetCurrentProcess(), 0x4000)  # BELOW_NORMAL_PRIORITY_CLASS
    else:
        os.nice(5)


def screenshots(roots):
    for root in roots:
        for path in sorted(Path(root).rglob("*.png")):
            if not SKIP_PARTS.intersection(path.parts):
                yield path


def signature(path):
    """(path, key) for a 1280x720 frame; the key ignores tiny pixel noise, so repeated screens share it."""
    try:
        with Image.open(path) as image:
            if image.size != CANVAS:
                return str(path), None
            small = image.convert("L").resize((64, 36), Image.BILINEAR)
            data = bytes(value >> 3 for value in small.tobytes())
            return str(path), hashlib.blake2b(data, digest_size=12).hexdigest()
    except (OSError, ValueError):
        return str(path), None


_OCR = None


def _start_reader():
    global _OCR
    below_normal_priority()
    from replay_ocr import MaaOcrRecognizer
    from immersive_translation_worker import model_dir
    _OCR = MaaOcrRecognizer(model_dir())
    _OCR.tasker.set_save_draw(False)


def read_screen(item):
    """(key, rows) for one distinct screen: every untranslated line with its scene and box."""
    key, path = item
    from agent.core.immersive_review import candidate_rows
    from agent.core.immersive_ui_text import labelled_scene
    from immersive_translation_worker import recognize_lines
    try:
        with Image.open(path) as raw:
            image = raw.convert("RGB")
        readings = recognize_lines(_OCR, image)
        scene, labels = labelled_scene(readings, image)
        painted = [label.box for label in labels]
        rows = [[text_key, *row] for text_key, row in candidate_rows(scene, readings, labels, painted)]
        return key, path, rows, None
    except Exception as error:  # noqa: BLE001 - one bad screenshot must not stop the batch
        return key, path, [], type(error).__name__


def load_cache():
    done = {}
    if CACHE.exists():
        with CACHE.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    entry = json.loads(line)
                    done[entry["key"]] = entry
                except (ValueError, KeyError):
                    continue
    return done


def write_report(groups, done):
    """Ranks lines by distinct screens, then by screenshots (repeats included)."""
    lines = {}
    for key, entry in done.items():
        shots = len(groups.get(key, ())) or 1
        for text_key, text, _trans, scene, reason, x, y, w, h in entry["rows"]:
            line = lines.setdefault(text_key, {"text": text, "frames": 0, "shots": 0, "scenes": {}, "reason": reason,
                                               "example": entry["path"], "box": (x, y, w, h)})
            line["frames"] += 1
            line["shots"] += shots
            line["scenes"][scene] = line["scenes"].get(scene, 0) + 1
            if reason == "render":
                line["reason"] = "render"
    known = {}
    if OUTPUT.exists():
        with OUTPUT.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                if row.get("trans"):
                    known[row["text"]] = row["trans"]
    ranked = sorted(lines.values(), key=lambda line: (-line["frames"], -line["shots"], line["text"]))
    REVIEW.mkdir(parents=True, exist_ok=True)
    temp = OUTPUT.with_suffix(".tmp")
    with temp.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(HEADER)
        for line in ranked:
            scenes = " ".join(f"{name}:{count}" for name, count in
                              sorted(line["scenes"].items(), key=lambda item: -item[1])[:4])
            writer.writerow([line["text"], known.get(line["text"], ""), line["frames"], line["shots"], scenes,
                             line["reason"], os.path.relpath(line["example"], ROOT), *line["box"]])
    replace_file(temp, OUTPUT)
    return len(ranked)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--roots", nargs="*", default=[str(PRIVATE)])
    parser.add_argument("--workers", type=int, default=max(1, min(3, (os.cpu_count() or 2) // 2)))
    parser.add_argument("--limit", type=int, default=0, help="read at most this many new distinct screens")
    parser.add_argument("--report-only", action="store_true")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    below_normal_priority()
    started = time.monotonic()
    paths = list(screenshots(args.roots))
    print(f"截图 {len(paths)} 张，计算画面指纹…", flush=True)
    groups = {}
    with multiprocessing.Pool(args.workers + 1, initializer=below_normal_priority) as pool:
        for path, key in pool.imap_unordered(signature, paths, chunksize=32):
            if key:
                groups.setdefault(key, []).append(path)
    done = load_cache()
    print(f"1280×720 画面 {sum(map(len, groups.values()))} 张，不同画面 {len(groups)} 个，已读 {len(done)} 个"
          f"（{time.monotonic() - started:.0f} 秒）", flush=True)
    todo = [(key, sorted(group)[0]) for key, group in groups.items() if key not in done]
    if args.limit:
        todo = todo[:args.limit]
    if not args.report_only and todo:
        failed = 0
        read_started = time.monotonic()
        with CACHE.open("a", encoding="utf-8") as cache, multiprocessing.Pool(args.workers, initializer=_start_reader) as pool:
            for count, (key, path, rows, error) in enumerate(pool.imap_unordered(read_screen, todo), 1):
                if error:
                    failed += 1
                    continue
                entry = {"key": key, "path": path, "rows": rows}
                done[key] = entry
                cache.write(json.dumps(entry, ensure_ascii=False) + "\n")
                if count % 25 == 0 or count == len(todo):
                    cache.flush()
                    rate = count / max(0.001, time.monotonic() - read_started)
                    print(f"已读 {count}/{len(todo)}，失败 {failed}，剩余约 {(len(todo) - count) / rate / 60:.0f} 分钟",
                          flush=True)
    total = write_report(groups, done)
    print(f"未译文字 {total} 条，按出现画面数排序：{os.path.relpath(OUTPUT, ROOT)}", flush=True)


if __name__ == "__main__":
    main()
