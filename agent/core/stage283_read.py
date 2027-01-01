"""283 Stage read-only screen readers on the 1280x720 canvas. No capture, no input.

Every reader takes an RGB frame (numpy uint8, shape (720, 1280, 3)) and a ``read`` callable that recognises one
already-cropped text line: ``read(crop_rgb) -> [(text, score), ...]`` (Maa OCR ``only_rec`` in the worker, a fake in
tests). Fixed ROIs were measured on the 2026-12-02 official-version recordings. A value that cannot be read with
positive evidence is ``None`` and its field name goes into ``missing``; nothing is filled in by guessing.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Callable, Iterable

import numpy as np

TextReader = Callable[[np.ndarray], list]

POSITIONS = ("S", "L", "O", "N")
RANK_TEXT = {"A": 1, "J": 11, "Q": 12, "K": 13, **{str(n): n for n in range(2, 11)}}
MIN_SCORE = 0.85

# Battle (lesson / stage) fixed boxes: (x0, y0, x1, y1).
BOX_KIND = (30, 2, 150, 38)            # レッスン / ステージ
BOX_TURN = (21, 38, 162, 82)           # TURN n
BOX_CONFIRM = (598, 640, 652, 682)     # 確定する 残 n (digit only)
BOX_CHANGE = (848, 640, 886, 682)      # 変更する 残 n (digit only, right of 残)
BOX_MENTAL = (1040, 60, 1130, 88)      # n/500
BOX_GAP = (1095, 300, 1272, 338)       # 目標まであと n pt (bubble)
BOX_GAP_BUBBLE = (1095, 290, 1272, 338) # white bubble mask (0.637-0.692 open vs 0.000-0.260 closed across 25 frames)
GAP_BUBBLE_WHITE_MIN = 0.45
BOX_TOTAL = (1040, 318, 1268, 362)     # 累計 n pt (when the bubble is closed)
BOX_TOTAL_INK = (1130, 326, 1272, 352) # its orange digits (0.081 and more of the box); the bubble's are dark (0.000)
TOTAL_ORANGE_MIN = 0.04
BOX_STAR1 = (1110, 370, 1140, 400)     # stage bar: success star (orange when reached, navy when not)
BOX_ATTR_LABEL = (1195, 478, 1252, 503)  # Vo. / Da. / Vi. above the stage multiplier
BOX_MULTIPLIER = (1190, 502, 1252, 545)
BOX_ATTR_ICON = (30, 125, 140, 255)    # big turn-attribute icon (pink Vo, blue Da, orange Vi)
BOX_ZONE = (225, 640, 320, 670)        # ゾーン1.5倍 (red) / 使用済み (grey)
BOX_INSIGHT_COUNT = (850, 128, 902, 158)  # owned insights n/5 in the battle top bar

# Hand: eight overlapping cards, left edges on a fixed grid. Selected cards are raised by 32 px.
HAND_LEFT0, HAND_STEP, HAND_SLOTS = 195.0, 85.57, 8
# The game centres the hand at x≈558.5 and fans it into at most HAND_SPAN px of card-left positions: up to 8 cards sit
# HAND_STEP apart, more overlap (20 cards under the S2 「20枚のフォトカードを手札に」 effect: step ≈ 34.9; audit 2026-12-18).
HAND_CENTRE, HAND_SPAN, HAND_MAX = 558.5, 663.0, 20
GLYPH_ALIGN = 7   # px: the rank glyphs of one layout start within this many columns of each other
TOP_RAISED, TOP_LOWERED = 387, 420
CARD_W, CARD_H = 128, 178
TIGHT_STEP = 60   # px: below this only a narrow strip of each card can be tapped (12 cards and more)

# Support charges (moved from tools/stage283_support_replay.py; that tool imports these).
CHARGE_X = (964, 1042, 1118, 1196)
CHARGE_Y = 665
CHARGE_WIDTH, CHARGE_HEIGHT = 60, 21
DIGITS = r"[0-9]{1,2}"
CHARGE_THRESHOLD = 0.95

# Week board.
BOX_BOARD_TITLE = (285, 98, 520, 150)   # レッスン / ステージ / 予定を選択 / 自主練
BOX_SEASON = (100, 125, 190, 190)       # n/4
BOX_LESSON_TARGET = (600, 240, 815, 295)
BOX_STAGE_TARGETS = ((600, 215, 815, 265), (600, 268, 815, 318))
BOX_STAGE_EFFECT = (345, 432, 822, 492)
BOX_STAGE_EFFECT_LINES = ((345, 432, 822, 462), (345, 460, 822, 492))   # a two-line effect read whole came out garbled
WEEK_ROWS_Y0, WEEK_ROW_STEP, WEEK_ROWS = 242, 42.9, 9
BOX_WEEK_TEXT_X = (100, 192)

# 自主練.
BOX_JISHUREN_COUNT = (535, 142, 588, 168)
BOX_JISHUREN_NAME = (408, 596, 760, 623)


def _crop(frame: np.ndarray, box) -> np.ndarray:
    x0, y0, x1, y1 = box
    return np.ascontiguousarray(frame[y0:y1, x0:x1])


def _upscale(crop: np.ndarray, scale: float) -> np.ndarray:
    """Small dialog text reads better enlarged (bicubic)."""
    from PIL import Image

    height, width = crop.shape[:2]
    image = Image.fromarray(crop).resize((int(width * scale), int(height * scale)), Image.BICUBIC)
    return np.ascontiguousarray(np.asarray(image))


def _verified_read(read, crop, parse, min_score, retries=None):
    """Keep a clear first read. A weak reading cannot be overruled by a different number."""
    previous = None
    for attempt in range(3 if retries else 1):
        pixels = crop if not attempt else retries(attempt)
        lines = [(t.strip(), score) for t, score in read(pixels) if t and t.strip()]
        if len(lines) > 1:
            return None
        text, score = lines[0] if lines else ("", 0)
        value = parse(text) if text else None
        if not attempt:
            if value is not None and score >= min_score:
                return value
        elif value is None or score < max(0.9, min_score) or (previous is not None and previous != value):
            return None
        previous = value
    return previous if retries else None


def read_line(read: TextReader, frame: np.ndarray, box, pattern: str, min_score: float = MIN_SCORE,
              numeric: bool = False, retry: bool = False):
    """The one recognised line that fully matches ``pattern``, else None.

    numeric=True maps the rounded-font letters O/o to 0 first (the game's 0 is often read as O).
    """
    def parse(text):
        text = text.replace(" ", "")
        if numeric:
            text = re.sub(r"[Oo](?=[0-9,Oo]*(?:pt|/|$))", "0", text)
        return text if re.fullmatch(pattern, text) else None

    def expand(attempt):
        x, y, right, bottom = box
        pad = 2 * attempt
        crop = frame[max(0, y - pad):bottom + pad, max(0, x - pad):right + pad]
        return _upscale(crop, 1.5 if attempt == 1 else 2)

    text = _verified_read(read, _crop(frame, box), parse, min_score, expand if retry else None)
    return re.fullmatch(pattern, text) if text else None


def read_white_count(read: TextReader, frame: np.ndarray, box, min_score: float = 0.8) -> int | None:
    """A white counter digit group (the 残 n in the confirm/change buttons), binarised before recognition.

    The thin '1' on the coloured pill is otherwise read as 'D'. The rightmost ink group is the number.
    """
    patch = _crop(frame, box).astype(np.int16)
    # With no card selected the game dims the whole button bar to ~80 %: the digits peak near 205 instead of 255.
    low = patch.min(axis=2)
    peak = int(low.max())
    if peak < 170:
        return None
    mask = low > (200 if peak >= 240 else peak - 30)
    columns = np.flatnonzero(mask.sum(axis=0) >= 2)
    if not len(columns):
        return None
    groups = np.split(columns, np.flatnonzero(np.diff(columns) > 4) + 1)
    chosen = groups[-1]
    ink = mask[:, chosen[0]:chosen[-1] + 1]
    rows = np.flatnonzero(ink.any(axis=1))
    if rows[-1] - rows[0] < 12:
        return None
    ink = ink[rows[0]:rows[-1] + 1]
    def parse(text):
        text = {"l": "1", "I": "1", "|": "1", "O": "0", "o": "0"}.get(text, text)
        return int(text) if re.fullmatch(DIGITS, text) else None

    return _verified_read(read, glyph_pixels(ink), parse, min_score, lambda n: glyph_pixels(ink, 3 + n))


def _int(text: str) -> int:
    return int(text.replace(",", ""))


# ---------------------------------------------------------------- colour helpers

def _hue(rgb: np.ndarray) -> float:
    r, g, b = (float(v) / 255 for v in rgb)
    hi, lo = max(r, g, b), min(r, g, b)
    if hi - lo < 1e-6:
        return -1.0
    if hi == r:
        h = ((g - b) / (hi - lo)) % 6
    elif hi == g:
        h = (b - r) / (hi - lo) + 2
    else:
        h = (r - g) / (hi - lo) + 4
    return h * 60


def position_from_hue(hue: float) -> str | None:
    """Rank glyph colour -> position: pink Stella, blue Luna, orange Sol, purple Nova."""
    if hue < 0:
        return None
    if 15 <= hue <= 50:
        return "O"
    if 190 <= hue <= 235:
        return "L"
    if 255 <= hue <= 300:
        return "N"
    if hue >= 315 or hue <= 5:
        return "S"
    return None


def attribute_from_hue(hue: float) -> str | None:
    if hue < 0:
        return None
    if 15 <= hue <= 50:
        return "Vi"
    if 195 <= hue <= 235:
        return "Da"
    if hue >= 320 or hue <= 8:
        return "Vo"
    return None


def _saturated_mean(px: np.ndarray, min_sat: int = 80):
    flat = px.reshape(-1, 3).astype(np.int16)
    sat = flat.max(axis=1) - flat.min(axis=1)
    chosen = flat[sat >= min_sat]
    if len(chosen) < max(20, len(flat) // 10):
        return None
    return chosen.mean(axis=0)


# ---------------------------------------------------------------- hand

def _border_top(frame: np.ndarray, left: int, lo: int, hi: int, width: int = CARD_W):
    """Row of a card's top border under its darker outline: a neutral label edge (white, or grey when the hand
    is dimmed) followed by a uniform frame edge (white on number cards, the position colour on letter cards). When the
    next card covers this one (``width`` = visible strip < 84 px, a fanned hand) only the strip is checked."""
    strip = width < 84
    for top in range(lo, hi + 1):
        label = frame[top, left + 4:left + (min(30, width - 3) if strip else 30)].astype(np.int16)
        rest = frame[top, left + 36:left + 80].astype(np.int16)
        above = frame[top - 2, left + 4:left + (width - 3 if strip else 80)].astype(np.int16)
        level = float(np.median(label.mean(axis=1)))
        if level < 90:
            continue
        sat = label.max(axis=1) - label.min(axis=1)
        neutral = (sat < 18) & (np.abs(label.mean(axis=1) - level) < 14)
        rest_level = label.max(axis=1) if strip else rest.max(axis=1)
        uniform = float(rest_level.std()) < 25 and float(rest_level.mean()) >= 60
        darker = above.max(axis=1) < min(level, float(rest_level.mean())) - 30
        if neutral.mean() >= 0.8 and uniform and darker.mean() >= 0.6:
            # An anti-aliased first row (half as bright) would read as a dimmed hand: report the full row under it.
            below = frame[top + 1, left + 4:left + (min(30, width - 3) if strip else 30)].astype(np.int16)
            below_level = float(np.median(below.mean(axis=1)))
            if below_level > level + 40 and float((below.max(axis=1) - below.min(axis=1) < 18).mean()) >= 0.8:
                return top + 1, below_level
            return top, level
    return None


def _glyph(frame: np.ndarray, left: int, top: int, level: float, *, with_column: bool = False):
    """Saturated rank glyph inside the white label at the card's top-left corner (``with_column``: also its first
    column inside the label, which lines up across a correctly placed hand)."""
    label = frame[top + 3:top + 28, left + 3:left + 31].astype(np.int16)
    sat = label.max(axis=2) - label.min(axis=2)
    mask = sat >= max(30, int(level * 0.25))
    if not 0.04 <= mask.mean() <= 0.55:
        return None
    rows, cols = np.nonzero(mask)
    if rows.max() - rows.min() < 10:
        return None
    glyph = mask[rows.min():rows.max() + 1, cols.min():cols.max() + 1]
    # The colour is the rank's own: art reaching in from the right (the last card's pink heart) turned a purple 4 into no
    # position, and the whole hand stayed unread (live 2026-12-24, 9-card hands).
    end = _art_start(glyph)
    ink = mask.copy()
    if end is not None:
        ink[:, cols.min() + end:] = False
    colour = label[ink].mean(axis=0)
    return (glyph, colour, int(cols.min())) if with_column else (glyph, colour)


def glyph_pixels(mask: np.ndarray, scale: int = 3) -> np.ndarray:
    """Black glyph on white, upscaled and padded, three channels (OCR input)."""
    from agent.core.task_common import resize_numeric

    pixels = np.where(mask, 0, 255).astype(np.uint8)
    padded = np.pad(resize_numeric(pixels, scale), round(8 * scale / 3), constant_values=255)
    return np.ascontiguousarray(np.repeat(padded[:, :, None], 3, axis=2))


def parse_rank(text: str) -> int | None:
    text = re.sub(r"[^0-9A-Z]", "", text.upper())
    text = {"I0": "10", "IO": "10", "1O": "10", "L0": "10", "LO": "10"}.get(text, text)
    return RANK_TEXT.get(text)


def _debuff_ring(frame: np.ndarray, left: int, top: int, level: float, width: int = CARD_W) -> bool:
    """Red 'no entry' ring drawn over a dimmed card (observed on S2 stage debuff turns)."""
    if level > 170:
        return False
    body = frame[top + 50:top + 160, left + 8:left + max(20, min(84, width - 2))].reshape(-1, 3).astype(np.int16)
    ring = (body[:, 0] > 180) & (body[:, 1] < 90) & (body[:, 2] > 60) & (body[:, 2] < 170)
    return float(ring.mean()) >= 0.03


def _unselectable_overlay(frame: np.ndarray, read: TextReader, left: int, top: int, level: float,
                          width: int = CARD_W) -> bool:
    """Dark grey '選択不可' overlay drawn over a locked card (observed on S4 stage lock turns)."""
    if level > 170:
        return False
    x1 = left + max(24, min(84, width))
    body = frame[top + 45:top + 115, left + 4:x1].astype(np.int16)
    if not body.size:
        return False
    if (float(body.mean()) > 120.0
            or float((body.max(axis=2) - body.min(axis=2)).mean()) > 22.0
            or float((body.max(axis=2) < 130).mean()) < 0.60):
        return False
    crop = frame[top + 50:top + 110, left:left + min(width + 10, 90)]
    return any(("選択" in text or "不可" in text) and score >= 0.7 for text, score in read(crop))


def hand_layout(count: int) -> tuple[float, float]:
    """(left of the first card, step) for a hand of ``count`` cards."""
    step = HAND_STEP if count <= 1 else min(HAND_STEP, HAND_SPAN / (count - 1))
    return HAND_CENTRE - (step * (count - 1) + CARD_W) / 2, step


def _label_white(frame: np.ndarray, left: int, top: int, level: float) -> float:
    """Share of the rank label that is plain label colour: a card's own label 0.56-0.64, another card's art 0.08-0.22."""
    label = frame[top + 3:top + 27, left + 3:left + 30].astype(np.int16)
    return float(((label.max(axis=2) - label.min(axis=2) < 18) & (np.abs(label.mean(axis=2) - level) < 20)).mean())


def _face_candidates(frame: np.ndarray, left: int, width: int):
    """Card tops with a visible rank glyph, before resolving overlapping rows."""
    if left < 0 or left + 81 > frame.shape[1]:
        return []
    candidates = []
    for lo, is_raised in ((TOP_RAISED, True), (TOP_LOWERED, False)):
        found = _border_top(frame, left, lo - 3, lo + 2, width)
        if found is None:
            continue
        glyph = _glyph(frame, left, found[0], found[1], with_column=True)
        if glyph is not None:
            candidates.append((found, is_raised, glyph))
    return candidates


def _slot(frame: np.ndarray, left: int, width: int = CARD_W, prev_raised: bool = False):
    """(top, level, raised, mask, colour, glyph column) for the card whose left edge is ``left``."""
    candidates = _face_candidates(frame, left, width)
    if len(candidates) == 2:
        # Two tops: this card's label is on one of them, the other is a neighbour's art. In a 20-card fan (35 px strips) a
        # raised card also runs over the three cards after it (live 2026-12-25, S2 20-card hand: whole hand unread).
        whites = [_label_white(frame, left, *c[0]) for c in candidates]
        if abs(whites[0] - whites[1]) >= 0.2:
            candidates = [candidates[whites.index(max(whites))]]
    if len(candidates) == 2 and prev_raised:
        # A raised neighbour's top edge (and art) runs on over this slot's raised row; the lowered card is this one
        # (live 2026-12-19, S3 20-card hand with 4 raised cards).
        candidates = [c for c in candidates if not c[1]]
    elif len(candidates) == 2:
        # With no raised neighbour a raised-row top can only be this card's own; its rank glyph then sits on the lowered
        # row and reads as a second top (live 2026-12-20, 9-card hand with A A ... 5 5 raised).
        candidates = [c for c in candidates if c[1]]
    if len(candidates) != 1:
        return None
    (top, level), is_raised, (mask, colour, column) = candidates[0]
    return top, level, is_raised, mask, colour, column


def _layout_slots(frame: np.ndarray, count: int, left0: float | None = None, step: float | None = None,
                  align: int = GLYPH_ALIGN):
    """Every slot of a ``count``-card layout, or None when a slot is empty or the glyphs drift (a wrong step puts the
    probes progressively off the cards' left edges)."""
    if left0 is None or step is None:
        left0, step = hand_layout(count)
    slots = []
    for index in range(count):
        left = int(round(left0 + step * index))
        slot = _slot(frame, left, CARD_W if index == count - 1 else int(step), bool(slots) and slots[-1][1][2])
        if slot is None:
            return None
        slots.append((left, slot))
    columns = [slot[5] for _, slot in slots]
    if max(columns) - min(columns) > align:
        return None
    # A short hand stands alone: no card top just outside it (a dealing frame shows a few settled cards among moving ones).
    if count < HAND_SLOTS:
        for left in (int(round(left0 - HAND_STEP)), int(round(left0 + HAND_STEP * count))):
            if 0 <= left and left + 81 <= frame.shape[1] and any(
                    _border_top(frame, left, lo - 3, lo + 2) for lo in (TOP_RAISED, TOP_LOWERED)):
                return None
    return left0, step, slots


HAND_X = (145, 1010)   # card-left search range on the canvas (first card left: 160-195)


def _hand_span(frame: np.ndarray):
    """(start, end) x of the hand's top edge: bright card tops under a darker band, over the raised and lowered rows."""
    start = end = None
    for lo in (TOP_RAISED, TOP_LOWERED):
        best = None
        for top in range(lo - 3, lo + 3):
            bright = frame[top, HAND_X[0]:HAND_X[1] + CARD_W].max(axis=1).astype(np.int16)
            above = frame[top - 2, HAND_X[0]:HAND_X[1] + CARD_W].max(axis=1).astype(np.int16)
            edge = np.r_[0, ((bright >= 90) & (bright - above > 30)).astype(np.int8), 0]
            jumps = np.diff(edge)
            # A run cut by the left limit is not a card: the 「ランク合計」 box of the rank-sum stage effect ends at x 185 on
            # the raised row (live 2026-12-20, S2 「合計ランクが30以下」).
            runs = [(a, b) for a, b in zip(np.flatnonzero(jumps == 1), np.flatnonzero(jumps == -1)) if b - a >= 20 and a > 0]
            if runs and (best is None or sum(b - a for a, b in runs) > best[0]):
                best = (sum(b - a for a, b in runs), runs[0][0], runs[-1][1])
        if best is not None:
            start = best[1] if start is None else min(start, best[1])
            end = best[2] if end is None else max(end, best[2])
    if start is None:
        return None
    return HAND_X[0] + int(start), HAND_X[0] + int(end)


def _measured_layout(frame: np.ndarray):
    """Layout fitted between the hand's measured ends (the game's fan spacing for 9+ cards is not one formula: 15 cards
    were 46.2 px apart from x 160, 20 cards 34.9 px from x 163). The ends are good to a few px; the glyph columns then
    correct the step (a probe drifting right sees its glyph start further left)."""
    span = _hand_span(frame)
    if span is None:
        return None
    first, last = span[0] - 1, span[1] + 4 - CARD_W
    if last < first:
        return None
    if last - first < 10:
        return _layout_slots(frame, 1, first, HAND_STEP)
    best = None
    for count in range(2, HAND_MAX + 1):
        step = (last - first) / (count - 1)
        if step > HAND_STEP + 4:
            continue
        if step < 25:
            break
        rough = _layout_slots(frame, count, first, step, align=12)
        if rough is None:
            continue
        columns = np.array([s[5] for _, s in rough[2]], float)
        slope = float(np.polyfit(np.arange(count), columns, 1)[0]) if count > 2 else 0.0
        offset = float(np.median(columns)) - 2
        strict = max(columns) - min(columns) <= GLYPH_ALIGN
        layout = _layout_slots(frame, count, first + offset, step + slope) or (rough if strict else None)
        if layout is not None:
            spread = max(s[5] for _, s in layout[2]) - min(s[5] for _, s in layout[2])
            if best is None or spread < best[0]:
                best = (spread, layout)
    return best[1] if best else None


def _read_rank(read: TextReader, mask: np.ndarray, *, scale: int = 3, min_score: float = 0.6):
    results = [(t.strip(), s) for t, s in read(glyph_pixels(mask, scale)) if t and t.strip()]
    if len(results) != 1 or results[0][1] < min_score:
        return None
    return parse_rank(results[0][0])


def _art_start(mask: np.ndarray, gap: int = 4) -> int | None:
    """First column of a block that stands apart at the right edge (see ``_trim_glyph``), or None."""
    columns = mask.any(axis=0)
    if not columns[-1]:
        return None
    x = mask.shape[1] - 1
    while x >= 0:
        while x >= 0 and columns[x]:
            x -= 1
        block_start, empty = x + 1, 0
        while x >= 0 and not columns[x]:
            empty += 1
            x -= 1
        if x >= 0 and empty >= gap:
            return block_start
    return None


def _trim_glyph(mask: np.ndarray, gap: int = 4) -> np.ndarray:
    """Drop art that reaches into the glyph box from the right: the last (uncovered) card's picture can (live 2026-12-19,
    S3 20-card hand read 「21」 for a 2; live 2026-12-20, 10-card hand split-art 「21」). Finds the rightmost empty gap of
    at least ``gap`` columns with ink on both sides and drops everything to its right, so the "0" of a 10 (3 px gap) stays."""
    start = _art_start(mask, gap)
    if start is None:
        return mask
    trimmed = mask.copy()
    trimmed[:, start:] = False
    rows, cols = np.nonzero(trimmed)
    return trimmed[rows.min():rows.max() + 1, cols.min():cols.max() + 1]


BACK_BLUE_MIN = 0.5   # share of light-blue gingham in a card's visible strip: backs 0.69-0.70, faces 0.02-0.09 (12-19)


def _back_share(frame: np.ndarray, left: int, top: int, width: int = CARD_W, level: float = 245.0) -> float:
    patch = frame[top + 30:top + 150, left + 8:left + min(78, width - 3)].astype(np.float32)
    if patch.size == 0:
        return 0.0
    if level < 220:
        scale = min(2.2, 245.0 / max(float(level), 90.0))
        patch = np.clip(patch * scale, 0, 255)
    red, green, blue = patch[..., 0], patch[..., 1], patch[..., 2]
    return float(((blue > 200) & (green > 170) & (blue - red > 20) & (red > 120)).mean())


def _slot_or_back(frame: np.ndarray, left: int, width: int = CARD_W, prev_raised: bool = False):
    """Like ``_slot``, but accepts a face-down gingham back (including dimmed unselected backs)."""
    if left < 0 or left + 81 > frame.shape[1]:
        return None
    candidates = []
    for lo, is_raised in ((TOP_RAISED, True), (TOP_LOWERED, False)):
        found = _border_top(frame, left, lo - 3, lo + 2, width)
        if found is None:
            continue
        glyph = _glyph(frame, left, found[0], found[1], with_column=True)
        if glyph is not None:
            candidates.append((found, is_raised, glyph, False))
        elif _back_share(frame, left, found[0], width, level=found[1]) >= BACK_BLUE_MIN:
            candidates.append((found, is_raised, (None, None, None), True))
    if len(candidates) == 2:
        faces = [c for c in candidates if not c[3]]
        if len(faces) == 1:
            candidates = faces
        elif len(faces) == 2:
            whites = [_label_white(frame, left, *c[0]) for c in candidates]
            if abs(whites[0] - whites[1]) >= 0.2:
                candidates = [candidates[whites.index(max(whites))]]
    if len(candidates) == 2 and prev_raised:
        candidates = [c for c in candidates if not c[1]]
    elif len(candidates) == 2:
        candidates = [c for c in candidates if c[1]]
    if len(candidates) != 1:
        return None
    (top, level), is_raised, (mask, colour, column), _ = candidates[0]
    return top, level, is_raised, mask, colour, column


def _layout_slots_with_backs(frame: np.ndarray, count: int, left0: float | None = None, step: float | None = None,
                             align: int = GLYPH_ALIGN):
    """Grid-based fallback accepting hands with at least one face-down card (dimmed or lit)."""
    if left0 is None or step is None:
        left0, step = hand_layout(count)
    span = _hand_span(frame)
    if span is None or abs(span[0] - left0) > 6 or abs(span[1] - (left0 + (count - 1) * step + CARD_W)) > 6:
        return None
    slots = []
    for index in range(count):
        left = int(round(left0 + step * index))
        slot = _slot_or_back(frame, left, CARD_W if index == count - 1 else int(step), bool(slots) and slots[-1][1][2])
        if slot is None:
            return None
        slots.append((left, slot))
    if not any(slot[3] is None for _, slot in slots):
        return None
    columns = [slot[5] for _, slot in slots if slot[3] is not None]
    if len(columns) >= 2 and max(columns) - min(columns) > align:
        return None
    if count < HAND_SLOTS:
        for left in (int(round(left0 - HAND_STEP)), int(round(left0 + HAND_STEP * count))):
            if 0 <= left and left + 81 <= frame.shape[1] and any(
                    _border_top(frame, left, lo - 3, lo + 2) for lo in (TOP_RAISED, TOP_LOWERED)):
                return None
    return left0, step, slots


def _hidden_layout(frame: np.ndarray):
    """Measure the left outlines of both backs and faces. Blue alone cannot distinguish e.g. 10 from 19
    overlapping backs. Each outline must meet a horizontal top edge on exactly one of the two rows."""
    span = _hand_span(frame)
    if span is None:
        return None
    corners = {}
    for row in (TOP_RAISED, TOP_LOWERED):
        label = frame[row + 6:row + 27].max(axis=2).mean(axis=0)
        body = frame[row + 10:row + 125].max(axis=2).mean(axis=0)
        light = np.mean([np.roll(label, -dx) for dx in range(3, 7)], axis=0)
        # A vertical dark outline continues down the body. Ignore short edges inside the rank label.
        # Dimmed backs lose contrast along the whole seam. Require the body to corroborate weaker edges.
        contrast = np.where((light < 180) & (np.roll(body, -3) > body + 25), 25, 45)
        seams = (light > label + contrast) & (label <= np.roll(label, 1)) & (label < np.roll(label, -1))
        for x in np.flatnonzero(seams).tolist():
            if not HAND_X[0] < x < HAND_X[1]:
                continue
            x = min(range(x - 2, x + 3), key=lambda i: (body[i], -i))
            if body[x] >= 165 or body[x] + 15 >= body[x + 3]:
                continue
            left = x + 1
            border = _border_top(frame, left, row - 3, row + 2, 34)  # narrowest strip in a 20-card fan
            if border is not None:
                corners[left, row] = border
    if not 1 <= len(corners) <= HAND_MAX:
        return None
    # Deduplicate columns where both raised and lowered rows matched within 2 px.
    groups: list[list[tuple[int, int]]] = []
    for key in sorted(corners):
        if groups and abs(key[0] - groups[-1][0][0]) <= 2:
            groups[-1].append(key)
        else:
            groups.append([key])
    edges: list[tuple[int, int]] = []
    prev_raised = False
    for group in groups:
        if len(group) == 1:
            chosen = group[0]
        else:
            # Prefer a candidate with a valid face glyph or back share; break ties by prev_raised.
            valid = []
            for left, row in group:
                top, level = corners[left, row]
                is_face = _glyph(frame, left, top, level, with_column=True) is not None
                is_back = _back_share(frame, left, top, 34, level=level) >= BACK_BLUE_MIN
                if is_face or is_back:
                    valid.append(((left, row), is_face, row == TOP_RAISED))
            faces = [v for v in valid if v[1]]
            pool = faces or valid or [((l, r), False, r == TOP_RAISED) for l, r in group]
            if len(pool) == 1:
                chosen = pool[0][0]
            else:
                want_raised = not prev_raised
                chosen = next((v[0] for v in pool if v[2] == want_raised), pool[0][0])
        edges.append(chosen)
        prev_raised = chosen[1] == TOP_RAISED
    first, last = edges[0][0], edges[-1][0]
    # Reject partial deals, gaps and moving cards even if every stationary card shows a back.
    if abs(first - (span[0] - 3)) > 5 or abs(last - (span[1] + 4 - CARD_W)) > 5:
        return None
    start, step = hand_layout(len(edges))
    if len(edges) > HAND_SLOTS:
        # 9 cards measure ~76.5 px apart, 20 cards ~34.9. Use the observed fan, not the nominal spacing.
        if abs(first - start) > 5 or not 600 <= last - first <= HAND_SPAN + 5:
            return None
        start, step = first, (last - first) / (len(edges) - 1)
    slots = []
    for i, (left, row) in enumerate(edges):
        if abs(left - (start + i * step)) > 3:
            return None
        top, level = corners[left, row]
        width = CARD_W if i == len(edges) - 1 else int(step)
        if _back_share(frame, left, top, width, level=level) >= BACK_BLUE_MIN:
            glyph = (None, None, None)
        else:
            glyph = _glyph(frame, left, top, level, with_column=True)
            if glyph is None:
                return None
        slots.append((left, (top, level, row == TOP_RAISED, *glyph)))
    return (start, step, slots) if any(slot[3] is None for _, slot in slots) else None


def _retry_face(frame: np.ndarray, read: TextReader, left: int, width: int, *, fixed_top=None):
    """A probe too far right clips the 1 of 10 or sees a false lower edge on a raised card.
    Recheck the two rows locally. Only the reading moves, never the hand layout or tap x."""
    previous = None
    for dx in (1, 2, 3):
        match = None
        if fixed_top is None:
            candidates = _face_candidates(frame, left - dx, width)
        else:
            # The add/delete grid has a fixed label row, even for a selected card.
            glyph = _glyph(frame, left - dx, fixed_top, 250.0, with_column=True)
            candidates = [((fixed_top, 250.0), False, glyph)] if glyph else []
        for (top, level), raised, (mask, colour, column) in candidates:
            position = position_from_hue(_hue(colour))
            if position is None or column > GLYPH_ALIGN + dx:
                continue
            rank = _read_rank(read, mask, scale=3 if dx == 1 else 5, min_score=0.9)
            if rank is None:
                continue
            if match is not None:  # both rows read as valid ranks
                return None
            match = (top, level, raised, rank, position)
        if match is None:
            continue
        if previous is not None:
            return match if match[2:] == previous[2:] else None
        previous = match
    return None


def _face_value(read, mask, colour):
    position = position_from_hue(_hue(colour))
    rank = _read_rank(read, mask)
    if rank is None:
        trimmed = _trim_glyph(mask)
        if trimmed is not mask:
            rank = _read_rank(read, trimmed)
    return position, rank


def read_pick_face(frame, read, left, top):
    glyph = _glyph(frame, left, top, 250.0)
    if glyph is None:
        return None, None
    position, rank = _face_value(read, *glyph)
    if rank is None or position is None:
        retry = _retry_face(frame, read, left, CARD_W, fixed_top=top)
        if retry is not None:
            return retry[4], retry[3]
    return position, rank


def read_hand(frame: np.ndarray, read: TextReader, *, prefer: int | None = None):
    """The hand left to right (1–20 cards), or None when no layout has positive evidence in every slot.

    The usual 8 cards (or ``prefer``, a count up to 8 seen last) are tried first at their fixed places; otherwise the
    first and last cards are measured and the count fitted between them. Only the accepted layout is read by OCR."""
    layout = None
    for count in dict.fromkeys(n for n in (prefer, HAND_SLOTS) if n and 1 <= n <= HAND_SLOTS):
        layout = _layout_slots(frame, count)
        if layout is not None:
            break
    if layout is None:
        layout = _measured_layout(frame)
    if layout is None:
        layout = _hidden_layout(frame)
    if layout is None:
        for count in dict.fromkeys(n for n in (prefer, HAND_SLOTS, *range(HAND_SLOTS - 1, 0, -1)) if n and 1 <= n <= HAND_SLOTS):
            layout = _layout_slots_with_backs(frame, count)
            if layout is not None:
                break
    if layout is None:
        span = _hand_span(frame)
        if span is not None:
            first, last = span[0] - 3, span[1] + 4 - CARD_W
            for count in range(HAND_SLOTS + 1, HAND_MAX + 1):
                if last <= first:
                    break
                step = (last - first) / (count - 1)
                if step < 25:
                    break
                candidate = _layout_slots_with_backs(frame, count, first, step)
                if candidate is not None:
                    if layout is not None:
                        return None  # Multiple counts fit the same span. No verified tap geometry.
                    layout = candidate
    if layout is None:
        return None
    _, step, slots = layout
    lefts = [left for left, _ in slots]
    measured_edges = any(slot[3] is None for _, slot in slots)
    span = _hand_span(frame) if not measured_edges and step < TIGHT_STEP and len(slots) > 1 else None
    if span is not None:
        # The probes follow the rank glyphs, up to 5 px right of the card edges. A tap in a 35 px strip needs the edges: it
        # raised the neighbour (live 2026-12-25, 20 cards). The ends of the hand give them to 1 px.
        first, last = span[0] - 3, span[1] + 4 - CARD_W
        lefts = [int(round(first + (last - first) * i / (len(slots) - 1))) for i in range(len(slots))]
    cards = []
    for index, (left, (top, level, is_raised, mask, colour, _)) in enumerate(slots):
        width = CARD_W if index == len(slots) - 1 else int(round(step))
        if mask is None:
            cards.append({"index": index, "position": None, "rank": None, "hidden": True, "selectable": True,
                          "selected": is_raised, "marks": [], "box": [left, top - 1, width, CARD_H]})
            continue
        position, rank = _face_value(read, mask, colour)
        if rank is None or position is None:
            # Match _layout_slots' visible strip exactly; rounding up includes the next card's edge.
            probe_width = CARD_W if index == len(slots) - 1 else int(step)
            retry = _retry_face(frame, read, left, probe_width)
            if retry is None:
                return None
            top, level, is_raised, rank, position = retry
        debuffed = _debuff_ring(frame, left, top, level, width)
        marks = ["x"] if debuffed else []
        selectable = not _unselectable_overlay(frame, read, left, top, level, width)
        cards.append({"index": index, "position": position, "rank": rank, "selectable": selectable,
                      "selected": is_raised, "marks": marks, "box": [lefts[index], top - 1, width, CARD_H]})
    return cards


# ---------------------------------------------------------------- support charges

def _digit_crop(mask):
    from agent.core.task_common import resize_numeric

    rows, columns = np.nonzero(mask)
    if len(rows) < 10:
        return None
    ink = mask[rows.min():rows.max() + 1, columns.min():columns.max() + 1]
    pixels = np.where(ink, 0, 255).astype(np.uint8)
    padded = np.pad(resize_numeric(pixels), 6, constant_values=255)
    return np.ascontiguousarray(np.repeat(padded[:, :, None], 3, axis=2))


def _charge_digit_crops(patch):
    blue, green, red = patch.transpose(2, 0, 1)
    # Blue while it charges, red once it is full (14/14, recording 2026-12-02 frames 897-906).
    current_mask = ((blue > 160) & (green > 100) & (red < 90)
                    | (red > 180) & (green < 130) & (red.astype(np.int16) - green > 100) & (blue < 190))
    dark = (patch.max(axis=2) - patch.min(axis=2) < 45) & (patch.max(axis=2) < 162)
    columns = np.flatnonzero(dark.any(axis=0))
    gaps = np.flatnonzero(np.diff(columns) > 1)
    if not len(gaps):
        return None, None
    # The slash is the first separate group of grey columns. Validate its slope
    # before excluding it, so a joined slash or occluded total cannot turn into a guess.
    slash_right = columns[gaps[0]]
    slash = dark[:, :slash_right + 1]
    slash_rows, slash_columns = np.nonzero(slash)
    upper = slash_columns[slash_rows < 10]
    lower = slash_columns[slash_rows >= 10]
    if not len(upper) or not len(lower) or float(np.median(upper) - np.median(lower)) < 2:
        return None, None
    target_mask = dark[:, slash_right + 1:]
    return _digit_crop(current_mask), _digit_crop(target_mask)


def _accepted_integer(recognize_digits, pixels):
    if pixels is None:
        return None
    return _verified_read(recognize_digits, pixels, lambda t: int(t) if re.fullmatch(DIGITS, t) else None,
                          CHARGE_THRESHOLD, lambda n: _upscale(pixels, 1.5 if n == 1 else 2))


def read_charge_counters(image, recognize_digits):
    """Read displayed values only from a 1280x720 **BGR** frame. None means the slot was unreadable."""
    if image.shape != (720, 1280, 3):
        raise ValueError("充能读取仅支持 1280×720 BGR 画面")
    charge = {}
    for position, x in zip(POSITIONS, CHARGE_X):
        patch = image[CHARGE_Y:CHARGE_Y + CHARGE_HEIGHT, x:x + CHARGE_WIDTH]
        current_pixels, target_pixels = _charge_digit_crops(patch)
        current = _accepted_integer(recognize_digits, current_pixels)
        target = _accepted_integer(recognize_digits, target_pixels)
        charge[position] = (
            {"current": current, "target": target}
            if current is not None and target is not None and 0 <= current <= target and target > 0
            else None
        )
    return charge


def read_supports(frame: np.ndarray, read: TextReader):
    charges = read_charge_counters(np.ascontiguousarray(frame[:, :, ::-1]), read)
    if not all(charges.values()):
        return None
    return [{"slot": slot, "position": position, "charge": value["current"], "charge_max": value["target"],
             "ready": value["current"] >= value["target"]}
            for slot, (position, value) in enumerate(charges.items(), 1)]


SUPPORT_DOTS_X, SUPPORT_DOTS_Y = (596, 623, 650, 678), (500, 513)   # the page dots of サポートアイドル詳細, S to N
BOX_SUPPORT_GAUGE = (630, 272, 716, 296)
BOX_SUPPORT_CHARGE, BOX_SUPPORT_EFFECT = (345, 414, 930, 440), (345, 438, 930, 464)


def read_support_detail(frame: np.ndarray, read: TextReader) -> dict | None:
    """サポートアイドル詳細 opened from a battle portrait: slot, charge and the skill text; None when any is unproven.
    ``skill`` is None when the two text lines are not a known skill."""
    from agent.core.stage283_team_skills import parse_skill

    y0, y1 = SUPPORT_DOTS_Y
    pink = []
    for x in SUPPORT_DOTS_X:
        dot = frame[y0:y1, x - 6:x + 7].astype(np.int16)
        pink.append(float(((dot[..., 0] > 200) & (dot[..., 1] < 150) & (dot[..., 2] > 80)).mean()) > 0.35)
    gauge = read_line(read, frame, BOX_SUPPORT_GAUGE, r"([0-9]{1,2})/([1-9][0-9]?)", 0.9)
    if pink.count(True) != 1 or gauge is None or int(gauge[1]) > int(gauge[2]):
        return None
    slot, charge, full = pink.index(True), int(gauge[1]), int(gauge[2])
    skill = parse_skill(read, _crop(frame, BOX_SUPPORT_CHARGE), _crop(frame, BOX_SUPPORT_EFFECT))
    if skill and skill["threshold"] != full:
        return None
    return {"slot": slot + 1, "position": POSITIONS[slot], "charge": charge, "charge_max": full,
            "ready": charge >= full, "skill": skill}


# ---------------------------------------------------------------- battle fields

def read_effect_counters(frame, read, names) -> dict:
    """Read only the optional counters relevant to the held insights, on a confirmed battle frame."""
    result = {}
    if {"ミニマリスト", "経験の証"}.intersection(names):
        pile = read_line(read, frame, (39, 551, 77, 582), r"([0-9]{1,2})", 0.95, numeric=True)
        if pile:
            result["draw_pile_count"] = int(pile[1])
    if "控えめポテンシャル" in names:
        exp = read_line(read, frame, (1070, 10, 1166, 58), r"([0-9]{1,5})", 0.95, numeric=True)
        if exp:
            result["experience"] = int(exp[1])
    return result


def read_kind(frame: np.ndarray, read: TextReader) -> str | None:
    match = read_line(read, frame, BOX_KIND, r"(レッスン|ステージ)")
    return None if match is None else {"レッスン": "lesson", "ステージ": "stage"}[match[1]]


def bar_dim(frame: np.ndarray) -> float:
    """Brightness of the bottom button bar: 1.0 normally, ~0.8 while no card is selected (the game dims it)."""
    peak = int(_crop(frame, BOX_CONFIRM).astype(np.int16).min(axis=2).max())
    return 1.0 if peak >= 240 or peak < 170 else peak / 255


def read_zone(frame: np.ndarray) -> str | None:
    px = _crop(frame, BOX_ZONE).reshape(-1, 3).astype(np.float32)
    px = np.clip(px / bar_dim(frame), 0, 255).astype(np.int16)
    sat = px.max(axis=1) - px.min(axis=1)
    grey = (sat < 25) & (px.max(axis=1) < 110)
    red = (px[:, 0] > 190) & (px[:, 1] < 150) & (px[:, 2] < 120)
    if grey.mean() >= 0.3 and red.mean() < 0.05:
        return "used"
    if red.mean() >= 0.35:
        return "available"
    # The same button darkened: Zone is unused but costs more mental than is left (live 2026-12-24, 180/500).
    dark = (px[:, 0] > 90) & (px[:, 0] - px[:, 2] > 60) & (px[:, 0] >= px[:, 1] + 25)
    return "short" if dark.mean() >= 0.6 else None


def read_attr_icon(frame: np.ndarray) -> str | None:
    mean = _saturated_mean(_crop(frame, BOX_ATTR_ICON))
    return None if mean is None else attribute_from_hue(_hue(mean))


def star1_state(frame: np.ndarray) -> str | None:
    px = _crop(frame, BOX_STAR1).reshape(-1, 3).astype(np.int16)
    orange = (px[:, 0] > 215) & (px[:, 1] > 90) & (px[:, 1] < 185) & (px[:, 2] < 90)
    navy = (px[:, 2] > px[:, 0] + 50) & (px[:, 0] < 90) & (px[:, 2] > 90)
    if orange.mean() >= 0.2 and navy.mean() < 0.1:
        return "reached"
    if navy.mean() >= 0.25 and orange.mean() < 0.05:
        return "open"
    return None


def _gap_bubble_open(frame: np.ndarray) -> bool:
    """True when the white 目標まであと bubble is present (avoids BOX_GAP reading 累計 N pt across their 20 px overlap)."""
    px = _crop(frame, BOX_GAP_BUBBLE)
    white = (px[..., 0] > 225) & (px[..., 1] > 225) & (px[..., 2] > 225)
    return float(white.mean()) >= GAP_BUBBLE_WHITE_MIN


def _total_shown(frame: np.ndarray) -> bool:
    """True when orange 累計 digits stand in BOX_TOTAL. While the bubble slides in or out its dark 「あと n pt」 reaches
    this box too (live 2027-01-01: 2,380 left was taken as the score, 1,620)."""
    px = _crop(frame, BOX_TOTAL_INK).astype(np.int16)
    orange = (px[..., 0] > 215) & (px[..., 1] > 70) & (px[..., 1] < 190) & (px[..., 2] < 110)
    return float(orange.mean()) >= TOTAL_ORANGE_MIN


def read_target(frame: np.ndarray, read: TextReader, kind: str | None, targets: dict | None):
    """Remaining gap from the 目標まであと bubble or 累計, bound to the tier by the bar's success star."""
    targets = targets or {}
    success, great = targets.get("success"), targets.get("great")
    gap_match = read_line(read, frame, BOX_GAP, r"([0-9][0-9,]*)pt", numeric=True, retry=True) if _gap_bubble_open(frame) else None
    current = gap = tier = None
    if kind == "lesson":
        tier = "success"
    elif kind == "stage":
        state = star1_state(frame)
        tier = {"reached": "great", "open": "success"}.get(state)
    if gap_match is not None:
        gap = _int(gap_match[1])
        goal = {"success": success, "great": great}.get(tier)
        if goal is not None and gap <= goal:
            current = goal - gap
    elif _total_shown(frame):
        total = read_line(read, frame, BOX_TOTAL, r"([0-9][0-9,]*)pt", 0.8, numeric=True, retry=True)
        if total is not None:
            current = _int(total[1])
            goal = {"success": success, "great": great}.get(tier)
            if goal is not None:
                gap = max(0, goal - current)
    if gap is None and current is None:
        return None
    return {"success": success, "great": great, "current": current, "gap": gap, "tier": tier}


ROLE_NAMES_JA = {"ハイカード": "high_card", "ワンペア": "pair", "ツーペア": "two_pair", "スリーカード": "three_kind",
                 "ストレート": "straight", "フラッシュ": "flush", "フルハウス": "full_house", "フォーカード": "four_kind",
                 "ストレートフラッシュ": "straight_flush", "ロングストレート": "six_straight", "シックスストレート": "six_straight",
                 "ファイブカード": "five_kind", "フラッシュハウス": "flush_house", "フラッシュファイブ": "flush_five"}
BOX_NO_SCORE = (320, 216, 820, 246)   # 「このステージでは[ストレート]しか得点されません」 while another role is selected


def read_locked_role(frame: np.ndarray, read: TextReader) -> str | None:
    """The only role this stage still scores, from the game's own line over the hand (live 2026-12-24)."""
    crop = _crop(frame, BOX_NO_SCORE)
    if float((crop.min(axis=2) > 235).mean()) < 0.04:
        return None
    line = read_line(read, frame, BOX_NO_SCORE, r".*では[^ァ-ヶ]?([ァ-ヶー]+)[^ァ-ヶー]?しか得点.*", 0.7)
    return None if line is None else ROLE_NAMES_JA.get(line[1].lstrip("ー"))


def read_battle(frame: np.ndarray, read: TextReader, *, kind: str | None = None, targets: dict | None = None,
                average: bool = False):
    """Battle fields for the protocol plus the list of fields that stayed unread. ``average``: the stage scores the mean of
    Vo, Da and Vi, so the multiplier belongs to no attribute and stands without one."""
    missing = []
    kind = kind or read_kind(frame, read)
    turn = read_line(read, frame, BOX_TURN, r"TURN([1-9][0-9]?)", retry=True)
    turn = None if turn is None else int(turn[1])
    confirm = read_white_count(read, frame, BOX_CONFIRM)
    change = read_white_count(read, frame, BOX_CHANGE)
    mental = read_line(read, frame, BOX_MENTAL, r"([0-9]{1,4})/([0-9]{2,4})", numeric=True, retry=True)
    mental, mental_max = (None, None) if mental is None or int(mental[1]) > int(mental[2]) else (int(mental[1]), int(mental[2]))
    # Each confirm advances one TURN and changes do not, so the last playable TURN follows from the counters.
    turn_max = turn + confirm - 1 if turn is not None and confirm is not None else None
    multiplier = None
    icon = read_attr_icon(frame)
    if kind == "lesson":
        multiplier = None if icon is None else {"attr": icon, "value": 1}
    elif kind == "stage":
        avg_label = read_line(read, frame, BOX_ATTR_LABEL, r".*平均.*", 0.6) is not None
        average = average or avg_label
        label = None if avg_label else read_line(read, frame, BOX_ATTR_LABEL, r"(?i)(vo|da|vi)[.:：。]?", 0.6)
        value = read_line(read, frame, BOX_MULTIPLIER, r"([0-9]{1,2}(?:\.[0-9])?)", numeric=True)
        attr = None if label is None else label[1].capitalize()
        if average or attr != icon:
            attr = None
        if value is not None and (attr is not None or average):
            number = float(value[1])
            multiplier = {"attr": attr, "value": int(number) if number.is_integer() else number}
    count = read_line(read, frame, BOX_INSIGHT_COUNT, r"([0-9])/([0-9])", retry=True)
    battle = {
        "turn": turn, "turn_max": turn_max, "confirm_left": confirm, "change_left": change,
        "target": read_target(frame, read, kind, targets),
        "multiplier": multiplier, "mental": mental, "mental_max": mental_max, "zone": read_zone(frame),
        "supports": read_supports(frame, read), "hand": read_hand(frame, read),
        "insight_count": None if count is None else int(count[1]),
    }
    if kind == "stage" and (locked := read_locked_role(frame, read)):
        battle["locked_role"] = locked
    for key in ("turn", "turn_max", "confirm_left", "change_left", "target", "multiplier", "mental", "zone",
                "supports", "hand"):
        if battle[key] is None:
            missing.append(key)
    return battle, missing


# ---------------------------------------------------------------- week board, 自主練, popups

def read_week(frame: np.ndarray) -> int | None:
    """1-based row of the pink 進行中 entry in the season schedule."""
    x0, x1 = BOX_WEEK_TEXT_X
    hits = []
    for row in range(WEEK_ROWS):
        y = int(round(WEEK_ROWS_Y0 + WEEK_ROW_STEP * row))
        px = frame[y - 10:y + 10, x0:x1].reshape(-1, 3).astype(np.int16)
        pink = (px[:, 0] > 200) & (px[:, 1] < 110) & (px[:, 2] > 90) & (px[:, 2] < 180)
        if pink.mean() >= 0.06:
            hits.append(row + 1)
    return hits[0] if len(hits) == 1 else None


STAGE_RULE_PATTERNS = (
    (re.compile(r"(?:最大|最高)([1-5])枚"), "confirm_max"),
    (re.compile(r"(?:ちょうど|丁度)([1-5])枚|([1-5])枚ちょうど"), "confirm_exact"),
    (re.compile(r"([1-5])枚のフォトカードを確定しなければ"), "confirm_exact"),
)
_CONFIRM_MAX_DELTA = re.compile(r"確定できる枚数[-ー一−‐]([1-4])")


def stage_rules_from_text(text: str) -> dict:
    text = "".join(unicodedata.normalize("NFKC", text or "").split())
    rules = {"confirm_max": None, "confirm_exact": None, "effect_text": text or None}
    for pattern, key in STAGE_RULE_PATTERNS:
        match = pattern.search(text or "")
        if match:
            rules[key] = int(next(group for group in match.groups() if group))
    delta = _CONFIRM_MAX_DELTA.search(text or "")
    if delta and rules["confirm_max"] is None:
        rules["confirm_max"] = max(1, 5 - int(delta.group(1)))
    return rules


def _stage_effect(frame: np.ndarray, read: TextReader) -> dict | None:
    """The stage effect: two lines read separately (「すべての 美琴 / を含むフォトカードに…」, live 12-19), a one-line effect
    (both halves read the same sentence) read whole."""
    import difflib

    def line(box):
        return "".join(text.strip() for text, score in read(_crop(frame, box)) if text and score >= 0.6)

    whole = line(BOX_STAGE_EFFECT)
    top, bottom = (line(box) for box in BOX_STAGE_EFFECT_LINES)
    if top and bottom and difflib.SequenceMatcher(None, top, bottom).ratio() < 0.6:
        text = top + bottom
    else:
        text = whole or top or bottom
    from agent.core.stage283_stage_effects import sentence

    text = sentence(text)
    return stage_rules_from_text(text) if text else None


def read_board(frame: np.ndarray, read: TextReader) -> dict:
    """Season, week, board kind and the targets (lesson: one, stage: two) of the ゲームTOP whiteboard."""
    title = read_line(read, frame, BOX_BOARD_TITLE, r"(レッスン|ステージ|予定を選択|自主練)", 0.8)
    season = read_line(read, frame, BOX_SEASON, r"([1-4])/?4", 0.6)
    board = {"kind": None if title is None else title[1], "season": None if season is None else int(season[1]),
             "week": read_week(frame), "targets": None, "stage_rules": None}
    if board["kind"] == "レッスン":
        value = read_line(read, frame, BOX_LESSON_TARGET, r"([0-9][0-9,]*)pt", retry=True)
        if value is not None:
            board["targets"] = {"kind": "lesson", "success": _int(value[1]), "great": None}
    elif board["kind"] == "ステージ":
        values = [read_line(read, frame, box, r"([0-9][0-9,]*)pt", retry=True) for box in BOX_STAGE_TARGETS]
        if all(values) and _int(values[0][1]) < _int(values[1][1]):
            board["targets"] = {"kind": "stage", "success": _int(values[0][1]), "great": _int(values[1][1])}
        if board["season"] is not None:
            board["stage_rules"] = _stage_effect(frame, read)
    return board


def read_jishuren(frame: np.ndarray, read: TextReader, catalog: dict | None = None) -> dict:
    from agent.core.stage283_effects import match_name

    count = read_line(read, frame, BOX_JISHUREN_COUNT, r"([0-9])/([0-9])", 0.8)   # 6/6 on the event stage
    lines = [text for text, score in read(_crop(frame, BOX_JISHUREN_NAME)) if text and score >= 0.8]
    name = match_name(lines[0], catalog) if len(lines) == 1 else None
    return {"insight_count": None if count is None else int(count[1]),
            "insight_max": None if count is None else int(count[2]), "described": name}


def dialog_title_band(frame: np.ndarray):
    """(top, bottom) of a centred blue dialog title bar, or None."""
    region = frame[40:560, 450:830].astype(np.int16)
    r, g, b = region[..., 0], region[..., 1], region[..., 2]
    blue = (b > 215) & (g > 150) & (g < 232) & (r > 60) & (r < 190) & (b - r > 45)
    rows = np.flatnonzero(blue.mean(axis=1) >= 0.40)
    if not len(rows):
        return None
    start = previous = rows[0]
    for row in rows[1:]:
        if row != previous + 1:
            break
        previous = row
    if not 22 <= previous - start + 1 <= 70:
        return None
    return int(start) + 40, int(previous) + 41


def read_dialog_title(frame: np.ndarray, read: TextReader) -> str | None:
    band = dialog_title_band(frame)
    if band is None:
        return None
    top, bottom = band
    lines = [text.strip() for text, score in read(_crop(frame, (450, top, 830, bottom))) if text and score >= 0.8]
    return lines[0] if len(lines) == 1 else None


def read_insight_detail(frame: np.ndarray, read: TextReader, catalog: dict | None = None):
    """心得詳細 popup: (insight name, 0-based page, page count) or None."""
    from agent.core.stage283_effects import match_name

    band = dialog_title_band(frame)
    if band is None:
        return None
    top = band[0]
    name_box = (474, top + 100, 890, top + 132)
    crop = _crop(frame, name_box)
    lines = [text for text, score in read(_upscale(crop, 1.5)) if text and score >= 0.8]
    name = match_name(lines[0], catalog) if len(lines) == 1 else None
    dots_y = top + 246
    row = frame[dots_y - 4:dots_y + 5, 520:760].astype(np.int16)
    dark = (row.max(axis=2) < 110).any(axis=0)
    pink = ((row[..., 0] > 200) & (row[..., 1] < 120) & (row[..., 2] > 100)).any(axis=0)
    dots = []
    previous = None
    for x in range(row.shape[1]):
        kind = "pink" if pink[x] else "dark" if dark[x] else None
        if kind and (previous is None or x - previous[1] > 3):
            dots.append([kind, x])
        if kind:
            previous = (kind, x)
            dots[-1][1] = x
    kinds = [kind for kind, _ in dots]
    if name is None or kinds.count("pink") != 1 or not 1 <= len(kinds) <= 5:
        return None
    return name, kinds.index("pink"), len(kinds)


def merge_targets(board_targets: Iterable[dict] | None, kind: str | None) -> dict | None:
    for item in board_targets or ():
        if item and item.get("kind") == kind:
            return item
    return None


# ---------------------------------------------------------------- unit formation (ユニット編成)

BOX_UNIT_P_TAG = (105, 455, 200, 488)
BOX_UNIT_P_BONUS = {"Vo": (425, 485, 515, 522), "Da": (425, 528, 515, 565), "Vi": (425, 570, 515, 608)}
UNIT_S_ROW_Y = (210, 310, 410, 510)   # Stella, Luna, Sol, Nova rows (verified 2026-12-20 frame-000689.png)


def _norm_skill_tag(raw: str | None) -> str | None:
    """Normalise 283 stage-skill pill OCR (ナ/十 -> +, 变更 -> 変更)."""
    if not raw or not raw.strip():
        return None
    text = "".join(raw.split())
    text = text.replace("变更", "変更")
    if text and text[0] in ("ナ", "十", "＋"):
        text = "+" + text[1:]
    for canonical in ("×センス", "+センス", "+テクニック", "変更", "メンタル", "経験"):
        if canonical in text:
            return canonical
    if "センス" in text:
        return "+センス"
    if "テクニック" in text:
        return "+テクニック"
    return text


def _extract_idol_aliases(card_text: str) -> list[str]:
    """All matching Japanese idol name keys (longest first, e.g. ['月岡恋鐘', '恋鐘']) from a card line."""
    from agent.core.immersive_dictionary import ALL_IDOL_NAMES

    cleaned = "".join(re.sub(r"【[^】]*】", "", card_text or "").split())
    if not cleaned:
        return []
    matches = [key for key in ALL_IDOL_NAMES if cleaned.endswith(key) or key in cleaned]
    return sorted(set(matches), key=lambda k: (-len(k), k))


def _read_pct(read: TextReader, frame: np.ndarray, box, min_score: float = 0.85) -> int | None:
    match = read_line(read, frame, box, r"([0-9]{1,3})%", min_score=min_score, numeric=True)
    return int(match.group(1)) if match else None


def read_formation(frame: np.ndarray, read: TextReader) -> dict | None:
    """Read the 283 ユニット編成 screen (P + 4 S cards, skill tags, Vo/Da/Vi 補正値 and idol aliases).

    Returns None unless P and all four S slots yield positive Vo/Da/Vi 補正値 readings.
    """
    p_bonus = {attr: _read_pct(read, frame, box) for attr, box in BOX_UNIT_P_BONUS.items()}
    if any(v is None for v in p_bonus.values()):
        return None
    p_tag_lines = [(t.strip(), sc) for t, sc in read(_crop(frame, BOX_UNIT_P_TAG)) if t and t.strip() and sc >= 0.7]
    p_tag = _norm_skill_tag(p_tag_lines[0][0]) if len(p_tag_lines) == 1 else None

    slots = {}
    for pos, y0 in zip(POSITIONS, UNIT_S_ROW_Y):
        vo = _read_pct(read, frame, (935, y0 + 52, 1005, y0 + 86))
        da = _read_pct(read, frame, (1045, y0 + 52, 1115, y0 + 86))
        vi = _read_pct(read, frame, (1155, y0 + 52, 1225, y0 + 86))
        if vo is None or da is None or vi is None:
            return None
        name_lines = [(t.strip(), sc) for t, sc in read(_crop(frame, (685, y0 + 8, 1215, y0 + 46)))
                      if t and t.strip() and sc >= 0.7]
        card = name_lines[0][0] if len(name_lines) == 1 else ""
        tag_lines = [(t.strip(), sc) for t, sc in read(_crop(frame, (690, y0 + 52, 795, y0 + 86)))
                     if t and t.strip() and sc >= 0.7]
        tag = _norm_skill_tag(tag_lines[0][0]) if len(tag_lines) == 1 else None
        slots[pos] = {
            "card": card or None,
            "idols": _extract_idol_aliases(card),
            "tag": tag,
            "bonus": {"Vo": vo, "Da": da, "Vi": vi},
        }

    total_bonus = {attr: p_bonus[attr] + sum(slot["bonus"][attr] for slot in slots.values())
                   for attr in ("Vo", "Da", "Vi")}
    top_val = max(total_bonus.values())
    top_attrs = [attr for attr, val in total_bonus.items() if val == top_val]
    main_attr = top_attrs[0] if len(top_attrs) == 1 else None
    return {
        "p_tag": p_tag,
        "p_bonus": p_bonus,
        "slots": slots,
        "total_bonus": total_bonus,
        "main_attr": main_attr,
        "mental_supports": sum(1 for slot in slots.values() if slot.get("tag") == "メンタル"),
        "exp_supports": sum(1 for slot in slots.values() if slot.get("tag") == "経験"),
    }
