"""Screenshot-only worker for the host's experimental translation layer."""

import base64
from collections import OrderedDict
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT)]   # the packaged Python does not add this script's folder itself

from agent.core.immersive_translation import CANVAS, harmonized_sizes, render_patch, source_text
from agent.core.immersive_ui_text import labelled_scene
from PIL import Image
import numpy as np
from replay_ocr import MODEL_FILES, MaaOcrRecognizer


# Compare the original pixels containing every watched label and page marker.
# Portrait animation and banners outside those areas do not require another OCR pass.
WATCHED_REGIONS = {
    "title_start": ((19, 45, 97, 91), (420, 480, 1275, 720)),
    "home": ((16, 43, 110, 460), (392, 598, 624, 671), (641, 597, 737, 641), (747, 612, 861, 673),
             (393, 631, 1275, 716), (960, 498, 1275, 638)),
    "mission": ((40, 11, 385, 75), (882, 0, 1279, 88), (17, 79, 196, 575), (355, 94, 1265, 610), (276, 620, 1267, 708)),
}
CACHE_SIZE = 20


def model_dir():
    for directory in (
        ROOT / "assets/resource/base/model/ocr",
        ROOT / "dev_assets/private/models/ppocr_v6_small",
        ROOT / "dev_assets/private/models/ja_ppocrv3_v4",
    ):
        if all((directory / name).is_file() for name in MODEL_FILES):
            return directory
    raise RuntimeError("ocr_missing")


BLOCK = 16              # px; a block with a few clearly different pixels is read again
# Measured 2026-12-24 (i7-12700, ms): one detection pass on the canvas 234, on a quarter 107, on 320x320 52; a line 12.
DETECT_BASE, DETECT_CANVAS, READ_LINE = 60, 180, 12


def _touches(box, rect) -> bool:
    x, y, w, h = box
    return x < rect[2] and x + w > rect[0] and y < rect[3] and y + h > rect[1]


def _moved(before, after):
    return np.abs(after.astype(np.int16) - before.astype(np.int16)).max(axis=2) > 24


def changed_rects(before, after, lines):
    """Rectangles of ``after`` to read again: changed blocks joined with every known line they touch. None: read all."""
    from scipy import ndimage

    grid = _moved(before, after).reshape(CANVAS[1] // BLOCK, BLOCK, CANVAS[0] // BLOCK, BLOCK).sum(axis=(1, 3)) >= 3
    if not grid.any():
        return []
    joined = ndimage.binary_dilation(grid, np.ones((3, 5), bool), iterations=2)
    labels, _ = ndimage.label(joined, np.ones((3, 3)))
    rects = [[s[1].start * BLOCK, s[0].start * BLOCK, s[1].stop * BLOCK, s[0].stop * BLOCK] for s in ndimage.find_objects(labels)]
    grown = True
    while grown:
        grown = False
        for (x, y, w, h), _ in lines:       # a line is read whole or not at all
            for rect in rects:
                if _touches((x, y, w, h), rect):
                    wide = [min(rect[0], x - 8), min(rect[1], y - 8), max(rect[2], x + w + 8), max(rect[3], y + h + 8)]
                    if wide != rect:
                        rect[:] = wide
                        grown = True
        for i in range(len(rects) - 1, 0, -1):
            for other in rects[:i]:
                a = rects[i]
                if a[0] < other[2] and a[2] > other[0] and a[1] < other[3] and a[3] > other[1]:
                    other[:] = [min(a[0], other[0]), min(a[1], other[1]), max(a[2], other[2]), max(a[3], other[3])]
                    del rects[i]
                    grown = True
                    break
    rects = [[max(0, a), max(0, b), min(CANVAS[0], c), min(CANVAS[1], d)] for a, b, c, d in rects]
    inside = sum(any(_touches(box, rect) for rect in rects) for box, _ in lines)
    area = sum((c - a) * (d - b) for a, b, c, d in rects) / (CANVAS[0] * CANVAS[1])
    part = DETECT_BASE * len(rects) + DETECT_CANVAS * area + READ_LINE * inside
    return rects if part < 0.85 * (DETECT_BASE + DETECT_CANVAS + READ_LINE * len(lines)) else None


def recognize_lines(ocr, image, rects=None):
    rgb = np.asarray(image)
    bgr = np.ascontiguousarray(rgb[:, :, ::-1])
    if rects is not None:
        return [line for a, b, c, d in rects for line in _lines(ocr, bgr, (a, b, c - a, d - b))]
    return _lines(ocr, bgr, (0, 0, *CANVAS))


def _lines(ocr, bgr, roi):
    result = ocr.recognize({"expected": ".+", "roi": roi, "threshold": 0.65}, bgr)
    candidates = []
    for item in result["results"]:
        if not item["score"] >= 0.65:
            continue
        x, y, w, h = item["box"]
        line = source_text(item["text"])
        if 0 <= x < x + w <= CANVAS[0] and 0 <= y < y + h <= CANVAS[1] and w >= 8 and h >= 8 and line:
            candidates.append(((x, y, w, h), line))
    return candidates


def decode_frame(png):
    with Image.open(io.BytesIO(png)) as raw:
        if raw.size != CANVAS:
            raise RuntimeError("invalid_frame")
        return raw.convert("RGB")


def render_labels(image, labels, font_dir, readings=()):
    patches = []
    for label, size in zip(labels, harmonized_sizes(labels, readings)):
        result = render_patch(image, label.box, label.text, font_dir, align=label.align, control=label.control,
                              size=size)
        if result is None:
            continue
        (left, top, right, bottom), patch = result
        encoded = io.BytesIO()
        patch.save(encoded, format="PNG", compress_level=1)
        patches.append({"x": left, "y": top, "width": right - left, "height": bottom - top,
                        "text": label.text, "control": label.control,
                        "png": base64.b64encode(encoded.getvalue()).decode("ascii")})
    return {"patches": patches}


def process_frame(png, ocr, font_dir):
    image = decode_frame(png)
    readings = recognize_lines(ocr, image)
    _, labels = labelled_scene(readings, image)
    return render_labels(image, labels, font_dir, readings)


def watched_key(image, scene):
    digest = hashlib.blake2b(digest_size=16)
    for region in WATCHED_REGIONS[scene]:
        digest.update(image.crop(region).tobytes())
    return digest.digest()


class TranslationWorker:
    """Reuse the full result only while the watched source pixels are identical."""

    def __init__(self, ocr, font_dir, review=None):
        self.ocr = ocr
        self.font_dir = font_dir
        self.cache = OrderedDict()
        self.review = review
        self.last = None        # (pixels, lines) of the previous reading

    def read(self, image):
        """Every text line; unchanged parts of the screen keep the lines of the previous reading."""
        pixels = np.asarray(image)
        rects = None if self.last is None else changed_rects(self.last[0], pixels, self.last[1])
        if rects is None:
            lines = recognize_lines(self.ocr, image)
        else:
            fresh = recognize_lines(self.ocr, image, rects) if rects else []
            kept = []
            for box, text in self.last[1]:
                if any(_touches(box, rect) for rect in rects):
                    # Read again. A line the smaller reading missed is still there while its own pixels are the same.
                    x, y, w, h = box
                    if (any(_touches(box, (a, b, a + c, b + d)) for (a, b, c, d), _ in fresh)
                            or _moved(self.last[0][y:y + h, x:x + w], pixels[y:y + h, x:x + w]).any()):
                        continue
                kept.append((box, text))
            lines = sorted(kept + fresh, key=lambda line: (line[0][1], line[0][0]))
        self.last = pixels, lines
        return lines

    def translate(self, png):
        # An exact PNG hit can skip decoding as well as recognition and rendering.
        exact = ("", hashlib.blake2b(png, digest_size=16).digest())
        if exact in self.cache:
            self.cache.move_to_end(exact)
            return self.cache[exact]
        image = decode_frame(png)
        seen = {scene for scene, _ in self.cache if scene}
        for scene in seen:
            key = (scene, watched_key(image, scene))
            if key in self.cache:
                self.cache.move_to_end(key)
                return self.cache[key]
        readings = self.read(image)
        scene, labels = labelled_scene(readings, image)
        result = render_labels(image, labels, self.font_dir, readings)
        if self.review is not None:
            try:
                self.review.record(scene, readings, labels, result["patches"])
            except (OSError, ValueError):
                self.review = None  # A locked CSV must not block translation.
        self.cache[exact] = result
        if scene in WATCHED_REGIONS:
            self.cache[(scene, watched_key(image, scene))] = result
        while len(self.cache) > CACHE_SIZE:
            self.cache.popitem(last=False)
        return result


def main():
    font_dir = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    review = None
    if os.environ.get("MAASC_RECORD_MISSING") == "1":
        from agent.core.immersive_review import MissingTextLog
        try:
            review = MissingTextLog(ROOT / "dev_assets/private/work/translation-review/missing.csv")
        except (OSError, ValueError):
            pass
    try:
        ocr = MaaOcrRecognizer(model_dir())
        ocr.tasker.set_save_draw(False)
        worker = TranslationWorker(ocr, font_dir, review)
    except (OSError, RuntimeError, ValueError):
        worker = None  # Report or retry initialization on the first frame request.
    stdin = sys.stdin.buffer
    while header := stdin.read(4):
        size, = struct.unpack("<I", header)
        if not 0 < size <= 8_000_000:
            return
        png = stdin.read(size)
        if len(png) != size:
            return
        try:
            if worker is None:
                ocr = MaaOcrRecognizer(model_dir())
                ocr.tasker.set_save_draw(False)
                worker = TranslationWorker(ocr, font_dir, review)
            result = worker.translate(png)
        except RuntimeError as error:
            result = {"error": str(error) if str(error) in {
                "ocr_missing", "invalid_frame",
            } else "ocr_error"}
        except (OSError, ValueError):
            result = {"error": "ocr_error"}
        print(json.dumps(result, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
