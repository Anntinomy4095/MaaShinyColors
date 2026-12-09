"""Read-only owned Lv / limit-break (凸) reader for the in-game アイドル一覧 list. Offline only.

Builds on :mod:`agent.core.card_inventory` (same ``idol_list`` grid, DB thumbnails and rarity-frame check) and adds two
per-tile readings on a canonical 1280x720 frame:

* **Stars** (left edge of the tile, stacked from the bottom, 18 px apart, at most 4): the count is the limit-break
  count (特訓回数; the user's rule, and the サポートアイドル詳細 「特訓」 row shows the same stars).  The colour is read
  too: on every observed tile 1-3 stars are gold and 4 stars are purple/rainbow, i.e. the colour marks a completed
  4凸 card and carries no extra quantity.  A tile whose colours mix, whose stars are not one contiguous run
  from the bottom, or whose colour contradicts the count is refused.
* **Lv** (S tiles only; P cards have no level): MaaFramework OCR of the ``Lv.NN`` band, ``^Lv\\.?(\\d{1,3})$``.

Every accepted reading must also agree with the level cap of the matched card's rarity at the read limit break
(``LEVEL_CAPS``); anything below a threshold, ambiguous or contradictory is ``rejected`` with its reason.  The output is
a suggestion for ``prefs.owned_cards.details``: the resources page auto-applies readings whose ``confidence`` is at least
``AUTO_ACCEPT_CONFIDENCE`` (never over a user-set value) and asks the user about the rest;
this module never writes a profile.
"""
from __future__ import annotations

import dataclasses
import re
from typing import Any, Callable, Iterable, Mapping

from agent.core import card_inventory as ci
from agent.core.card_stats import LEVEL_CAPS, level_cap  # noqa: F401  (re-exported for callers)

# Star slots relative to the tile box (x, y): slot k (0 = top, 3 = bottom) covers
# x in [x + STAR_X, x + STAR_X + 17), y in [y + STAR_Y0 + 18k, +17).  Measured on the 2026-10-07 Lv-sorted list frame.
STAR_X, STAR_Y0, STAR_DY, STAR_SLOTS, STAR_SIZE = -3, 34, 18, 4, 17
STAR_SHIFT = range(-2, 4)          # gold stars sit ~2 px lower than purple ones; search a small window
# Star core (pixels inside the star outline on every measured purple star; a geometric shape, not a game image).
STAR_MASK = (
    ".................",
    ".................",
    ".................",
    ".................",
    "........#........",
    ".......##........",
    "......######.....",
    "...###########...",
    "...###########...",
    "....##########...",
    ".....########....",
    "......######.....",
    "......######.....",
    "......######.....",
    "......##...##....",
    ".................",
    ".................",
)
MIN_STAR_FILL = 0.85               # fraction of core pixels in one star colour
MAX_OTHER_FILL = 0.10              # ... while the other star colour stays below this
MIN_RING_CONTRAST = 0.20           # core brighter than its dark-grey outline ring (V, 0..1); art behind stars is not
# Ambiguity band: something star-coloured but not clearly a star -> the tile is refused, never counted either way.
AMBIGUOUS_FILL, AMBIGUOUS_CONTRAST = 0.75, 0.12
# Lv band (bottom-right of a tile) for OCR.
LEVEL_ROI = (40, 84, 68, 22)
LEVEL_PATTERN = r"^Lv\.?(\d{1,3})$"
RETRY_LEVEL_PATTERN = r"^[A-Za-z0-9]?[Ll1I|]?[vVyYuU]\.?(\d{1,3})$"
MIN_OCR_SCORE = 0.90
RETRY_MIN_OCR_SCORE = 0.85
UPSCALE = 3
N_LEVEL_CAPS = (30, 35, 40, 45, 50)


def _mask():
    import numpy as np

    return np.array([[c == "#" for c in row] for row in STAR_MASK], dtype=bool)


def _ring(mask):
    """Two-pixel band around the star core (the outline), without SciPy."""
    import numpy as np

    grown = mask.copy()
    for _ in range(2):
        g = grown.copy()
        g[1:, :] |= grown[:-1, :]
        g[:-1, :] |= grown[1:, :]
        g[:, 1:] |= grown[:, :-1]
        g[:, :-1] |= grown[:, 1:]
        grown = g
    return grown & ~mask


def _star_colours(hsv):
    """(purple, gold) boolean maps of an HSV float array (h in degrees, s/v in 0..1)."""
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    purple = (h >= 170) & (h <= 330) & (s >= 0.12) & (v >= 0.70)
    gold = (h >= 30) & (h <= 65) & (s >= 0.45) & (v >= 0.75)
    return purple, gold


def _hsv(frame):
    import numpy as np

    arr = np.asarray(frame.convert("HSV"), dtype=np.float32) / 255.0
    arr[..., 0] *= 360.0
    return arr


# Star overhang: every star sticks out left of the tile frame (columns x-6..x-1), over the list panel's
# white background; the frame itself never does. Measured on 1,501 accepted stars of the 10-08 / 11-27 scans (all
# frames tiers): non-background fraction 0.09..0.40; 511 accepted empty slots and the empty gold slots: 0.00.
OVERHANG_COLS = (-6, -1)
OVERHANG_ROWS = (2, 15)            # rows inside a slot (slot top = y + STAR_Y0 + STAR_DY * k)
OVERHANG_EMPTY_MAX = 0.02
OVERHANG_STAR_MIN = 0.05


def star_overhang(hsv, box, k) -> float:
    """Fraction of non-background pixels left of the frame beside star slot ``k`` (0 = top)."""
    x, y = box[0], box[1]
    y0 = y + STAR_Y0 + STAR_DY * k
    patch = hsv[y0 + OVERHANG_ROWS[0]:y0 + OVERHANG_ROWS[1], x + OVERHANG_COLS[0]:x + OVERHANG_COLS[1]]
    if patch.size == 0:
        return 1.0
    background = (patch[..., 2] >= 0.85) & (patch[..., 1] <= 0.12)
    return float(1.0 - background.mean())


@dataclasses.dataclass(frozen=True)
class StarReading:
    status: str                  # accepted | rejected
    count: int | None
    colour: str | None           # purple | gold | none
    slots: tuple                 # per slot (top..bottom): "purple" | "gold" | None
    fill: float                  # weakest accepted star's core fill (1.0 when no star)
    reason: str
    contrast: float = 1.0        # weakest accepted star's core-vs-outline contrast (1.0 when no star)
    empty_peak: float = 0.0      # strongest star-colour fill seen in a slot read as empty (0.0 when all four are stars)

    def to_dict(self) -> dict:
        return dataclasses.asdict(self) | {"slots": list(self.slots)}


def read_stars(hsv, box) -> StarReading:
    """Read the star column of one tile from an HSV array (``_hsv(frame)``)."""
    mask = _mask()
    ring = _ring(mask)
    n = int(mask.sum())
    x, y = box[0], box[1]
    slots, fills, contrasts, empties = [], [], [], []
    for k in range(STAR_SLOTS):
        best = ("", 0.0, 0.0, 0.0)
        for dy in STAR_SHIFT:
            for dx in (-1, 0, 1):
                x0, y0 = x + STAR_X + dx, y + STAR_Y0 + STAR_DY * k + dy
                patch = hsv[y0:y0 + STAR_SIZE, x0:x0 + STAR_SIZE]
                if patch.shape[:2] != mask.shape:
                    continue
                purple, gold = _star_colours(patch)
                p, g = float(purple[mask].sum()) / n, float(gold[mask].sum()) / n
                contrast = float(patch[..., 2][mask].mean() - patch[..., 2][ring].mean())
                for name, fill, other in (("purple", p, g), ("gold", g, p)):
                    if fill + contrast > best[1] + best[2]:       # best alignment: filled core, dark outline
                        best = (name, fill, contrast, other)
        name, fill, contrast, other = best
        overhang = star_overhang(hsv, box, k)
        if overhang <= OVERHANG_EMPTY_MAX:
            # Nothing left of the frame: the slot is empty, whatever the frame colour under the core (a gold SR frame
            # fills the core with star gold; 2026-12-05: 16/23 refused 凸 reads were empty slots of gold frames)
            slots.append(None)
            empties.append(0.0)
        elif (fill >= MIN_STAR_FILL and contrast >= MIN_RING_CONTRAST and other <= MAX_OTHER_FILL
              and overhang >= OVERHANG_STAR_MIN):
            slots.append(name)
            fills.append(fill)
            contrasts.append(contrast)
        elif fill >= MIN_STAR_FILL or (fill >= AMBIGUOUS_FILL and contrast >= AMBIGUOUS_CONTRAST):
            # star-coloured core without a clear outline (or a weak star): refuse rather than count either way
            return StarReading("rejected", None, None, tuple(slots) + (None,) * (STAR_SLOTS - len(slots)), round(fill, 3),
                               f"slot{k}_ambiguous_star")
        else:
            slots.append(None)
            empties.append(fill)
    present = [i for i, s in enumerate(slots) if s]
    count = len(present)
    if present and present != list(range(STAR_SLOTS - count, STAR_SLOTS)):
        return StarReading("rejected", None, None, tuple(slots), 0.0, "stars_not_bottom_aligned")
    colours = {s for s in slots if s}
    if len(colours) > 1:
        return StarReading("rejected", count, None, tuple(slots), round(min(fills), 3), "mixed_star_colours")
    colour = next(iter(colours), "none")
    # Observed semantics: 4 stars purple, 1-3 gold.  Anything else is a new state we have not seen.
    if (count == 4 and colour != "purple") or (0 < count < 4 and colour != "gold"):
        return StarReading("rejected", count, colour, tuple(slots), round(min(fills), 3), "unseen_count_colour")
    return StarReading("accepted", count, colour, tuple(slots), round(min(fills), 3) if fills else 1.0, "ok",
                       round(min(contrasts), 3) if contrasts else 1.0, round(max(empties), 3) if empties else 0.0)


def parse_level(text: str | None) -> int | None:
    match = re.fullmatch(LEVEL_PATTERN, (text or "").strip())
    return int(match.group(1)) if match else None


# Tolerant Lv read: the gold/white ``Lv.N`` glyphs over bright art come back as 「1Lv.1」「LV.1」「1v.1」
# 「Y1v1」「2Lv.3」「/Lv.5」: up to two stray characters, an L-like glyph, a v-like glyph, then the digits at the end.
# Such a value is only *provisional*: the scan keeps it when it fits between its neighbours of an Lv-sorted list
# (``card_list_scan.validate_levels``) and the card's level cap; otherwise the level stays unknown.
TOLERANT_LEVEL_PATTERN = r"^[^\d]{0,1}\d?[Ll1I|/]?[vVyY]\.?(\d{1,3})$|^[^\d]{0,2}[Ll1I|][vVyY]\.?(\d{1,3})$"


TOLERANT_MIN_OCR_SCORE = 0.50     # garbled reads score low (「1Lv.1」 0.54, 「1v1」 0.55); the list order is the check


def parse_level_tolerant(text: str | None) -> int | None:
    cleaned = re.sub(r"\s+", "", (text or "").strip())
    match = re.fullmatch(TOLERANT_LEVEL_PATTERN, cleaned)
    if not match:
        return None
    value = int(match.group(1) or match.group(2))
    return value if 1 <= value <= 100 else None


# OCR callable: (bgr_array, roi[x, y, w, h]) -> list of (text, score).
OcrFn = Callable[[Any, list], list]


def maa_ocr(model_dir) -> OcrFn:
    """MaaFramework OCR (offline replay recogniser; never sends input)."""
    from tools.replay_ocr import MaaOcrRecognizer

    recognizer = MaaOcrRecognizer(model_dir)

    def run(bgr, roi):
        field = {"name": "SC.OwnedLevels.Lv", "roi": list(roi), "expected": "^.*$", "threshold": 0.0}
        result = recognizer.recognize(field, bgr)
        if recognizer.input_attempts:
            raise RuntimeError("OCR recogniser attempted input")
        return [(item["text"], float(item["score"])) for item in result["results"]]

    return run


def _upscaled(bgr, roi, scale=UPSCALE):
    """The ROI enlarged ``scale`` times on a black 1280x720 canvas (second OCR attempt) and its new ROI."""
    import numpy as np
    from PIL import Image

    x, y, w, h = roi
    crop = Image.fromarray(np.ascontiguousarray(bgr[y:y + h, x:x + w, ::-1])).resize((w * scale, h * scale), Image.BICUBIC)
    canvas = np.zeros((720, 1280, 3), dtype=np.uint8)
    canvas[100:100 + h * scale, 100:100 + w * scale] = np.asarray(crop)[:, :, ::-1]
    return canvas, [90, 90, w * scale + 20, h * scale + 20]


def _upscaled_bw(bgr, roi, scale=UPSCALE):
    """White-glyph mask of the ROI enlarged ``scale`` times on a black 1280x720 canvas (third OCR attempt)."""
    import numpy as np
    from PIL import Image

    x, y, w, h = roi
    patch = np.asarray(bgr[y:y + h, x:x + w], dtype=np.int16)
    hi = patch.max(axis=2)
    lo = patch.min(axis=2)
    white = (lo >= 190) & ((hi - lo) <= 55)
    mono = np.where(white, np.uint8(255), np.uint8(0))
    crop = Image.fromarray(mono, mode="L").resize((w * scale, h * scale), Image.BICUBIC)
    rgb = np.repeat(np.asarray(crop)[:, :, None], 3, axis=2)
    canvas = np.zeros((720, 1280, 3), dtype=np.uint8)
    canvas[100:100 + h * scale, 100:100 + w * scale] = rgb
    return canvas, [90, 90, w * scale + 20, h * scale + 20]


def _one_read(ocr: OcrFn, bgr, roi, *, pattern=LEVEL_PATTERN, min_score=MIN_OCR_SCORE) -> tuple[int | None, float, str]:
    results = [(t, s) for t, s in ocr(bgr, roi) if re.sub(r"[\s\W_]+", "", t or "")]
    if len(results) != 1:
        return None, 0.0, "no_text" if not results else "ambiguous_text"
    text, score = results[0]
    cleaned = re.sub(r"\s+", "", (text or "").strip())
    match = re.fullmatch(pattern, cleaned)
    level = int(match.group(1)) if match else None
    if level is None:
        return None, float(score), f"unexpected_text:{text}"
    if score < min_score:
        return None, float(score), "low_ocr_score"
    return level, float(score), "ok"


def _native_digits(reason: str) -> list[str]:
    if not reason.startswith("unexpected_text:"):
        return []
    raw = re.sub(r"\s+", "", reason.split(":", 1)[1])
    digits = re.findall(r"\d+", raw)
    if len(digits) == 2 and re.match(r"^[1Il|]v\.?\d+", raw):
        return [digits[1]]
    return digits


def read_level(ocr: OcrFn, bgr, box) -> tuple[int | None, float, str]:
    """OCR of the tile's ``Lv.NN`` band at native size, then 3x crop and white-mask 3x crop."""
    x, y = box[0], box[1]
    roi = [x + LEVEL_ROI[0], y + LEVEL_ROI[1], LEVEL_ROI[2], LEVEL_ROI[3]]
    level, score, reason = _one_read(ocr, bgr, roi)
    if level is not None:
        return level, score, reason
    digits = _native_digits(reason)
    retry_pattern = RETRY_LEVEL_PATTERN if digits else LEVEL_PATTERN
    for builder in (_upscaled, _upscaled_bw):
        if builder is _upscaled_bw and not bool(bgr[roi[1]:roi[1] + roi[3], roi[0]:roi[0] + roi[2]].any()):
            continue
        canvas, big_roi = builder(bgr, roi)
        level2, score2, _ = _one_read(ocr, canvas, big_roi, pattern=retry_pattern, min_score=RETRY_MIN_OCR_SCORE)
        if level2 is not None and (not digits or digits == [str(level2)]):
            return level2, score2, "ok_upscaled"
        if level2 is not None:
            return None, score, reason              # the retry read another value: no tolerant guess either
    # Provisional: a tolerant parse of the native read that clears the (low) OCR score floor.
    for text, tscore in ([(reason.split(":", 1)[1], score)] if reason.startswith("unexpected_text:") else []):
        value = parse_level_tolerant(text)
        if value is not None and tscore >= TOLERANT_MIN_OCR_SCORE:
            return value, tscore, "ok_tolerant"
    return None, score, reason


# ------------------------------------------------------------------------------------------------ confidence
# Every accepted reading already cleared hard thresholds; ``confidence`` says how far clear of them it is.  Each signal
# adds a risk that is largest exactly at its acceptance threshold and falls linearly to 0 at ``threshold + span``
# (spans ~ the 25th percentile of accepted tiles in the 2026-10-06/07/08 evidence): confidence = 1 - sum(risk).
# Calibrated on native frames incl. a leave-one-out test that removes the true card from
# the reference set: the wrong matches that would still be accepted land below AUTO_ACCEPT_CONFIDENCE.
#            signal            threshold  span   risk at threshold
MATCH_RISK = (("score",          0.80,     0.07,  0.10),
              ("margin",         0.06,     0.08,  0.12),
              ("verify",         0.60,     0.08,  0.08),
              ("edge",           0.30,     0.08,  0.06),
              ("variant_margin", 0.02,     0.12,  0.10))
STAR_RISK = (("fill", MIN_STAR_FILL, 0.10, 0.06), ("contrast", MIN_RING_CONTRAST, 0.06, 0.06))
EMPTY_RISK = (AMBIGUOUS_FILL, 0.40, 0.05)       # an empty slot whose star-colour fill nears the ambiguity band
OCR_RISK = (MIN_OCR_SCORE, 0.08, 0.08)
UPSCALED_RISK = 0.03                            # Lv only read cleanly on the 3x retry
TOLERANT_RISK = 0.05                            # Lv from the tolerant parse (kept only when the list order agrees)
UNKNOWN_TIER_RISK = 0.05                        # rarity frame colour unclear (no frame agreement)
AUTO_ACCEPT_CONFIDENCE = 0.70                   # UI: >= this is applied without per-card confirmation (resource-cards.js)


def _ramp(value, threshold, span, risk):
    if value is None:
        return risk
    return risk * max(0.0, min(1.0, 1.0 - (float(value) - threshold) / span))


def match_confidence(signals: Mapping[str, Any], tier: Mapping[str, Any] | None = None) -> float:
    """Confidence of a card-thumbnail match alone (also used for ownership-only scans)."""
    risk = sum(_ramp(signals.get(name), thr, span, r) for name, thr, span, r in MATCH_RISK)
    if tier is not None and (tier.get("observed") is None or tier.get("observed") != tier.get("expected")):
        risk += UNKNOWN_TIER_RISK
    return round(max(0.0, 1.0 - risk), 3)


def reading_confidence(record: Mapping[str, Any]) -> float:
    """Confidence of one accepted tile reading: card match + rarity frame + stars + Lv OCR (see the table above)."""
    risk = 1.0 - match_confidence(record.get("match_signals") or {"verify": record.get("verify")}, record.get("tier"))
    stars = record.get("stars") or {}
    if record.get("level_provisional"):
        risk += TOLERANT_RISK
    if record.get("limit_break") is None:
        pass                                    # 凸 unknown: nothing is claimed about it
    elif record["limit_break"] > 0:
        risk += sum(_ramp(stars.get(name, 1.0), thr, span, r) for name, thr, span, r in STAR_RISK)
    if record.get("limit_break") is not None and record["limit_break"] < STAR_SLOTS:
        thr, span, r = EMPTY_RISK
        risk += r * max(0.0, min(1.0, 1.0 - (thr - float(stars.get("empty_peak", 0.0))) / span))
    if record.get("level") is not None:
        risk += _ramp(record.get("ocr_score"), *OCR_RISK)
        if record.get("level_reason") == "ok_upscaled":
            risk += UPSCALED_RISK
    return round(max(0.0, 1.0 - risk), 3)


def read_frame(frame, index: "ci.CardIndex", ocr: OcrFn | None, *, frame_name: str = "",
               layout: str = "idol_list", y_hint: int | None = None, skip_box=None) -> list[dict[str, Any]]:
    """Per-tile records for one 1280x720 PIL frame: card match, stars, Lv and the combined decision."""
    import numpy as np

    frame = ci._check_frame(frame)
    hsv = _hsv(frame)
    bgr = np.ascontiguousarray(np.asarray(frame)[:, :, ::-1])
    scan = ci.recognise(frame, index, layout, badge_retry=True, y_hint=y_hint, skip_box=skip_box)
    records = []
    for tile in scan["tiles"]:
        box = tuple(tile["box"])
        record: dict[str, Any] = {"frame": frame_name, "slot": tile["slot"], "box": list(box),
                                  "card_id": tile["card_id"], "match": tile["status"], "match_reason": tile["reason"],
                                  "verify": tile["verify"], "candidate": tile.get("variant"),
                                  "alternatives": tile.get("alternatives") or [],
                                  "match_signals": {k: tile[k] for k in ("score", "margin", "verify", "edge", "variant_margin")}}
        if tile.get("blank"):
            # an empty slot of the list's last row: no card, never a candidate
            record.update(status="blank", blank=True, reasons=["tile:blank"], level=None, limit_break=None)
            records.append(record)
            continue
        if tile.get("masked"):
            record["masked"] = True
        stars = read_stars(hsv, box)
        record["stars"] = stars.to_dict()
        card_id = tile["card_id"]
        reasons, soft = [], []
        if tile["status"] != "accepted":
            reasons.append(f"tile:{tile['reason']}")
        lb = stars.count if stars.status == "accepted" else None
        if stars.status != "accepted":
            soft.append(f"stars:{stars.reason}")
        level, ocr_score, level_reason = None, None, "not_read"
        kind = card_id[0] if card_id else None
        record["frame_tier"] = tile["frame_tier"] if "frame_tier" in tile else ci.frame_tier(frame, box)
        if card_id is None and str(tile.get("variant") or "").startswith("2") and ocr is not None:
            # art not decided: still read the Lv band so the scan's elimination step has the value
            level, ocr_score, level_reason = read_level(ocr, bgr, box)
            record.update(level=level, ocr_score=ocr_score, level_reason=level_reason,
                          level_provisional=level_reason == "ok_tolerant" and level is not None)
            level, ocr_score, level_reason = None, None, "not_read"
        if kind == "2" and ocr is not None:
            level, ocr_score, level_reason = read_level(ocr, bgr, box)
            if level is None:
                soft.append(f"level:{level_reason}")
        elif kind == "2":
            soft.append("level:no_ocr")
        rarity = index.meta.get(card_id, {}).get("rarity") if card_id else None
        record["rarity"] = rarity
        if card_id:
            record["tier"] = {"expected": ci.FRAME_TIERS.get(str(rarity or "")), "observed": record["frame_tier"]}
        if kind == "2" and level is not None:
            # the level must fit the rarity's cap at the read 凸 (unknown 凸: the 4凸 cap); a contradiction leaves the
            # level (and a read 凸) unknown instead of guessing which of the two reads is wrong
            cap = _cap(rarity, lb if lb is not None else STAR_SLOTS)
            record["cap"] = cap
            if cap is None:
                soft.append(f"cap:unknown_for_{rarity}")
                level = None
            elif not 1 <= level <= cap:
                soft.append(f"cap:level_{level}_exceeds_LB{lb if lb is not None else '?'}_cap_{cap}")
                level, lb = None, None
        if card_id:
            record.update(level=level, ocr_score=ocr_score if level is not None else None, level_reason=level_reason,
                          level_provisional=level_reason == "ok_tolerant" and level is not None)
        else:
            record.setdefault("level", None)
        if reasons:
            record["status"] = "rejected"
        else:
            # the art matched: the card is owned even when its 凸 / Lv stays unknown (never drop an owned card)
            record["status"] = "accepted" if not soft else "partial"
            record["limit_break"] = lb
            record["confidence"] = reading_confidence(record)
        record["reasons"] = reasons + soft
        records.append(record)
    return records


def _cap(rarity, limit_break):
    cap = level_cap(rarity, limit_break)
    if cap is None and str(rarity or "").removeprefix("S_") == "N" and 0 <= int(limit_break) <= 4:
        cap = N_LEVEL_CAPS[int(limit_break)]
    return cap


def _frame_date(name: str) -> str:
    """YYYYMMDD a frame path names (…-20261006-… / …20261008-…/…), else "" (same rule as team-levels-import.js)."""
    match = re.search(r"(?:^|\D)(20\d{6})(?!\d)", name or "")
    return match.group(1) if match else ""


def merge_readings(records: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Combine tile records of many frames. Strict majority wins if 2+ frames agree against a lone glitch read."""
    """2026-12-05: a card whose art was accepted in any frame is owned. Lv and 凸 are voted separately over the frames
    that read them (a frame that could not read a value does not vote); a value without a clear majority stays unknown
    (None) and is listed in ``conflicts``. Fully read frames are preferred over partial ones for the card's evidence."""
    import collections

    by_card: dict[str, list] = {}
    rejected = 0
    for rec in records:
        if rec.get("status") not in ("accepted", "partial"):
            rejected += 1
            continue
        by_card.setdefault(rec["card_id"], []).append(rec)
    cards: dict[str, dict[str, Any]] = {}
    conflicts = {}
    for cid, recs in by_card.items():
        values = {}
        for field in ("level", "limit_break"):
            cnt = collections.Counter(r.get(field) for r in recs if r.get(field) is not None)
            ranked = cnt.most_common()
            total = sum(cnt.values())
            if not ranked:
                values[field] = None
            elif len(ranked) == 1 or (ranked[0][1] >= 2 and ranked[0][1] * 2 > total):
                values[field] = ranked[0][0]
            else:
                values[field] = None
                conflicts.setdefault(cid, {})[field] = sorted(cnt)
        agree = [r for r in recs if all(r.get(f) == values[f] for f in values if values[f] is not None)
                 and all(r.get(f) is not None for f in values if values[f] is not None)]
        pool = agree or recs
        winner = max(pool, key=lambda r: (r.get("status") == "accepted", r.get("confidence") or 0.0))
        cards[cid] = {"level": values["level"], "limit_break": values["limit_break"],
                      "confidence": winner["confidence"], "frame": winner["frame"],
                      "slot": winner["slot"], "star_colour": (winner.get("stars") or {}).get("colour"),
                      "frames": len(pool)}
        if values["limit_break"] is None or (cid.startswith("2") and values["level"] is None):
            cards[cid]["unknown"] = [f for f in ("level", "limit_break") if values[f] is None
                                     and not (f == "level" and cid.startswith("1"))]
        names = {r.get("frame") for r in pool}
        cards[cid]["frames_distinct"] = len(names)
        dated = sorted((_frame_date(n), n) for n in names if n)
        cards[cid]["latest_frame"] = dated[-1][1] if dated and dated[-1][0] else cards[cid]["frame"]
    return {"cards": dict(sorted(cards.items())), "conflicts": conflicts, "rejected": rejected}


def details_for_import(merged: Mapping[str, Any]) -> dict[str, dict[str, int]]:
    """``prefs.owned_cards.details``-shaped suggestions ({id: {level?, limit_break}}); P cards carry no level."""
    out = {}
    for cid, card in merged.get("cards", {}).items():
        entry = {}
        if card.get("limit_break") is not None:
            entry["limit_break"] = int(card["limit_break"])
        if card.get("level") is not None:
            entry["level"] = int(card["level"])
        if entry:
            out[cid] = entry
    return out
