"""Read-only card inventory recognition (「持有卡牌」自动识别). Offline only.

Matches card thumbnails in a canonical 1280x720 frame against the local reference icons ``ui/game-assets/cards/<id>.png``
(via ``manifest.json``; private and gitignored): since 2026-10-06 the ShinyColorsDB game-extracted icon per card id, with
the Shinycolors Wiki ``CardIcon`` as fallback (``thumb_source`` in the manifest). No input, no device, no network.

Method (per tile):

1. **Coarse**: centre crop of the tile (avoids the in-game rarity frame, P/S badge, stars, ``Lv.80`` bar and gear icon),
   resized to 16x16 RGB, zero-mean / unit-norm -> cosine = normalised cross-correlation against every reference.
2. **Margin**: the best card must beat the best card of a *different idol* by ``min_margin`` (variants of the same idol
   look alike; another idol winning by a hair means we do not know).
3. **Verify**: the winner is re-checked at 40x40 colour on a slightly larger crop (``min_verify``) and on 32x32 gradient
   magnitude (``min_edge``: line structure, which smooth backgrounds and partial tiles lack). Variants of the same idol
   must also be separated (``min_variant_margin``). Only then is it accepted. In list layouts the tile's rarity frame
   (``frame_tier``) first restricts the same-idol variants to matching rarities: some art exists twice (R【白いツバサ】 and
   its SR 93… re-release), and only the frame tells them apart; no fitting variant -> ``rarity_mismatch``.

Thresholds were calibrated on the user's captures: 67 of 69 real tiles accepted, 0 of 360
random 108 px crops from non-list frames accepted.

Anything below a threshold is reported as ``rejected`` with the reason; the module never guesses. Results are suggestions
for a reviewed import in the UI (the user confirms before 持有卡牌 is saved); they never authorise anything.

Layouts are fixed 1280x720 geometry measured on the user's own captures (WING demo #130/#143/#157/#159 アイドル選択 grid,
#163 ユニット編成, and the training list): the selection grids are 7 columns x 138 px, rows 154 px apart, 108 px tiles;
grids scroll, so the row offset is searched (the offset with the best mean coarse score wins) and only rows fully inside
the list viewport are read.
"""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[2]
ASSET_DIR = ROOT / "ui" / "game-assets"
CANVAS = (1280, 720)
COARSE = 16
FINE = 40
# Fractions of the tile side: avoid left limit-break stars, P/S badge and bottom Lv. pill.
COARSE_CROP = (0.22, 0.18, 0.88, 0.76)   # left, top, right, bottom
FINE_CROP = (0.22, 0.18, 0.88, 0.76)
REF_INSET = (0.04, 0.04, 0.96, 0.96)     # wiki CardIcon -> art inside its rounded border

DEFAULT_THRESHOLDS = {"min_score": 0.80, "min_margin": 0.06, "min_verify": 0.60, "min_edge": 0.30,
                      "min_variant_margin": 0.02}
# Rarity frame of a list tile (third demo 2026-10-06, home アイドル一覧 P/S tabs):
# R/N silver (low saturation, one hue), SR gold (saturated, one hue), SSR/UR rainbow (hue spread). Measured on 164
# accepted tiles: silver sat ~0.15 / hue-std <= 0.04, gold sat >= 0.58 / hue-std <= 0.03, rainbow hue-std >= 0.14.
# A winner whose rarity disagrees with the frame is a variant missing from the reference set -> rejected.
FRAME_TIERS = {"N": "silver", "R": "silver", "SR": "gold", "SSR": "rainbow", "UR": "rainbow"}
EDGE = 32
# Corner badges over the art (MV, loop and new marks; top-right of a list tile): the masked re-match drops this region
# of the tile (fractions of the tile side, same for every rarity frame since the badge sits inside the frame).
BADGE_MASK = (0.62, 0.0, 1.0, 0.42)
BADGE_RETRY_REASONS = ("low_score", "verify_failed", "structure_mismatch")
# Less of the art is compared, so the masked decision needs a clearer win: on 240 library cards rendered as tiles with
# the true card left out of the library (a card missing from the reference set), plain thresholds let 4 wrong masked
# matches through (margin <= 0.11, score <= 0.85); the 2026-10-08 badge tiles it rescues have margin >= 0.18.
MASKED_THRESHOLDS = {"min_score": 0.85, "min_margin": 0.15, "min_verify": 0.65, "min_edge": 0.40, "min_variant_margin": 0.08}
ALTERNATIVES = 8
# Masked agreement gate for every list-scan acceptance (``recognise(badge_retry=True)``): the masked match must name the
# same card and lead the best other idol by this much (240-card negative sample: cross-idol false matches 0.033 / 0.066).
GATE_MIN_MASKED_MARGIN = 0.07
GATE_LOOSE = {"min_score": 0.0, "min_margin": -1.0, "min_verify": -1.0, "min_edge": -1.0, "min_variant_margin": -1.0}
BLANK_MIN_BACKGROUND = 0.97

# kind: "grid" (scrolling selection list) or "boxes" (fixed slots). Boxes are (x, y, w, h) of the outer tile.
LAYOUTS = {
    # プロデュースアイドル編成 / サポートアイドル編成 selection list and the training list share this grid.
    # The home アイドル一覧 (P / S tabs, third demo) uses the same grid geometry.
    "idol_list": {"kind": "grid", "x0": 267, "dx": 138, "cols": 7, "tile": 108, "dy": 154,
                  "viewport": (170, 680), "card_kind": None, "frame_check": True},
    # ユニット編成: P slot, four supports, guest (demo #163).
    "unit_formation": {"kind": "boxes", "card_kind": None,
                       "slot_kinds": {"P": "P", "S1": "S", "S2": "S", "S3": "S", "S4": "S", "guest": "S"},
                       "boxes": {
                           "P": (404, 250, 104, 104), "S1": (538, 250, 104, 104), "S2": (686, 250, 104, 104),
                           "S3": (834, 250, 104, 104), "S4": (982, 250, 104, 104), "guest": (1132, 250, 104, 104)}},
    # 283 ユニット編成: P card left, four S rows (ステラ / ルーナ / ソール / ノヴァ); no guest.
    "stage283_formation": {"kind": "boxes", "card_kind": None,
                           "slot_kinds": {"P": "P", "S1": "S", "S2": "S", "S3": "S", "S4": "S"},
                           "boxes": {"P": (26, 413, 75, 75), "S1": (604, 220, 79, 79), "S2": (604, 321, 79, 79),
                                     "S3": (604, 422, 79, 79), "S4": (604, 523, 79, 79)}},
    # プロデュース再開 dialog: the P card portrait left of the stats (native sample-produce-resume-dialog.png, 2026-10-14:
    # 【ひとりじゃない夜のこと】 1040020080 accepted at (402,224) with score 0.987 / margin 0.15).
    "resume_dialog": {"kind": "boxes", "card_kind": None, "slot_kinds": {"P": "P"}, "boxes": {"P": (402, 224, 104, 104)}},
}


def sanitize_owned_cards(source: Mapping | None) -> dict | None:
    """Copy only owned P/S ids and optional integer Lv/LB; mirror UiProfileStore.SanitizeOwnedCards.

    This snapshot is modelling data, never input or spend authority. Missing fields stay unknown.
    """
    if not isinstance(source, Mapping):
        return None
    cards = {}
    for kind, lead in (("p", "1"), ("s", "2")):
        values = source.get(kind)
        if not isinstance(values, list):
            values = []
        cards[kind] = sorted({v for v in values if isinstance(v, str) and len(v) == 10
                              and v.startswith(lead) and v.isascii() and v.isdigit()})[:2000]
    known = set(cards["p"]) | set(cards["s"])
    details = source.get("details")
    if isinstance(details, Mapping):
        kept = {}
        for card, entry in details.items():
            if len(kept) >= 1000 or card not in known or not isinstance(entry, Mapping):
                continue
            item = {key: entry[key] for key, low, high in (("level", 1, 100), ("limit_break", 0, 4))
                    if type(entry.get(key)) is int and low <= entry[key] <= high}
            if item:
                kept[card] = item
        if kept:
            cards["details"] = dict(sorted(kept.items()))
    return cards


@dataclasses.dataclass(frozen=True)
class TileMatch:
    slot: str
    box: tuple
    status: str                 # accepted | rejected
    card_id: str | None
    score: float
    margin: float
    verify: float
    edge: float
    variant_margin: float
    reason: str
    runner_up: str | None = None
    variant: str | None = None  # the closest same-idol card even when rejected (never an identity by itself)
    alternatives: tuple = ()    # top fine-ranked candidates of the tile's kind and frame rarity: ({id, score, fine}, ...)
    blank: bool = False         # an empty list slot (no card drawn)
    masked: bool = False        # decided on the badge-masked vectors (corner badge over the art)

    def to_dict(self) -> dict:
        return dataclasses.asdict(self) | {"box": list(self.box), "alternatives": [dict(a) for a in self.alternatives]}


def _normalise(array):
    import numpy as np

    flat = array.reshape(array.shape[0], -1).astype(np.float32)
    flat -= flat.mean(axis=1, keepdims=True)
    norm = np.linalg.norm(flat, axis=1, keepdims=True)
    norm[norm < 1e-6] = 1e-6
    return flat / norm


def _crop(image, frac):
    return image.crop(_crop_bounds(*image.size, frac))


def _crop_bounds(w, h, frac):
    left, top, right, bottom = frac
    return round(w * left), round(h * top), round(w * right), round(h * bottom)


def _vector(image, frac, size):
    import numpy as np
    from PIL import Image

    rgb = _crop(image.convert("RGB"), frac).resize((size, size), Image.BILINEAR)
    return np.asarray(rgb, dtype=np.float32)


def _edges(image, frac, size=EDGE):
    import numpy as np
    from PIL import Image

    gray = np.asarray(_crop(image.convert("L"), frac).resize((size + 1, size + 1), Image.BILINEAR), dtype=np.float32)
    gx = np.diff(gray, axis=1)[:-1]
    gy = np.diff(gray, axis=0)[:, :-1]
    return np.sqrt(gx * gx + gy * gy)


def idol_of(card_id: str | None) -> str | None:
    return card_id[3:6] if isinstance(card_id, str) and len(card_id) == 10 and card_id.isdigit() else None


class CardIndex:
    """Reference vectors for the local wiki icons. ``kind`` "P" / "S" / None (both)."""

    def __init__(self, ids: Sequence[str], images: Sequence, meta: Mapping[str, dict] | None = None):
        import numpy as np

        if not ids:
            raise ValueError("没有参考卡图：先运行 tools/ui_game_assets_fetch.py 与 tools/ui_game_assets.py")
        self.ids = list(ids)
        self.meta = dict(meta or {})
        refs = [
            img.convert("RGB")
            if self.meta.get(cid, {}).get("thumb_source") == "shinycolorsdb"
            else _crop(img.convert("RGB"), REF_INSET)
            for cid, img in zip(self.ids, images)
        ]
        self.coarse = _normalise(np.stack([_vector(r, COARSE_CROP, COARSE) for r in refs]))
        self.fine = _normalise(np.stack([_vector(r, FINE_CROP, FINE) for r in refs]))
        self.edge = _normalise(np.stack([_edges(r, FINE_CROP) for r in refs]))
        self.idols = [idol_of(i) for i in self.ids]

    @classmethod
    def from_assets(cls, asset_dir: Path = ASSET_DIR, kind: str | None = None) -> "CardIndex":
        from PIL import Image

        manifest = json.loads((Path(asset_dir) / "manifest.json").read_text(encoding="utf-8"))
        cards = [*manifest.get("p_cards", []), *manifest.get("cards", [])]
        ids, images, meta = [], [], {}
        for card in cards:
            card_id = str(card.get("id", ""))
            if not (len(card_id) == 10 and card_id.isdigit()) or (kind and card_id[0] != {"P": "1", "S": "2"}[kind]):
                continue
            path = Path(asset_dir) / "cards" / f"{card_id}.png"
            if not path.is_file() or card_id in meta:
                continue
            with Image.open(path) as image:
                images.append(image.convert("RGB"))
            ids.append(card_id)
            meta[card_id] = {"idol": card.get("idol", ""), "title": card.get("title", ""), "rarity": card.get("rarity", ""),
                             "thumb_source": card.get("thumb_source", "")}
        return cls(ids, images, meta)

    def coarse_scores(self, tiles):
        """(len(tiles), N) cosine scores for already cropped tile images."""
        return self._coarse_vector_scores([_vector(t, COARSE_CROP, COARSE) for t in tiles])

    def _coarse_vector_scores(self, vectors):
        import numpy as np

        return _normalise(np.stack(vectors)) @ self.coarse.T

    def tier_of(self, index: int) -> str | None:
        return FRAME_TIERS.get(str(self.meta.get(self.ids[index], {}).get("rarity", "")))

    def _masked_refs(self):
        """Reference matrices without the badge corner (``BADGE_MASK``): a sub-vector of a zero-mean unit vector,
        re-centred and re-normalised, equals the normalised vector of the same pixels, so no image is kept."""
        if getattr(self, "_mask_cache", None) is None:
            keep = _mask_keep()
            self._mask_cache = (keep, _normalise(self.coarse[:, keep[0]]), _normalise(self.fine[:, keep[1]]),
                                _normalise(self.edge[:, keep[2]]))
        return self._mask_cache

    def match(self, tile, slot: str, box: tuple, thresholds: Mapping[str, float] | None = None,
              scores=None, tier: str | None = None, kind: str | None = None, masked: bool = False) -> TileMatch:
        """``tier`` is the tile's observed rarity frame (``frame_tier``) or None. When known, same-idol variants whose
        rarity contradicts it are dropped before the variant decision: the game reuses identical art across rarities
        (R【白いツバサ】 vs the SR 93… re-release in the ShinyColorsDB set), which only the frame separates.
        ``masked``: compare without the top-right badge corner (MV / loop / new marks over the art), same thresholds,
        same full library."""
        import numpy as np

        th = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
        fine_raw = _vector(tile, FINE_CROP, FINE).reshape(-1)
        edge_raw = _edges(tile, FINE_CROP).reshape(-1)
        if masked:
            keep, ref_coarse, ref_fine, ref_edge = self._masked_refs()
            coarse_vec = _vector(tile, COARSE_CROP, COARSE).reshape(-1)[keep[0]]
            fine_raw, edge_raw = fine_raw[keep[1]], edge_raw[keep[2]]
            row = _normalise(coarse_vec[None])[0] @ ref_coarse.T
        else:
            ref_fine, ref_edge = self.fine, self.edge
            row = self.coarse_scores([tile])[0] if scores is None else scores
        full_order = np.argsort(row)[::-1]
        lead = {"P": "1", "S": "2"}.get(kind)
        if lead is not None:
            matching_mask = [i for i, cid in enumerate(self.ids) if cid.startswith(lead)]
            if matching_mask:
                order = np.array([int(i) for i in full_order if self.ids[int(i)].startswith(lead)][:256])
            else:
                order = full_order[:256]
        else:
            order = full_order[:256]
        # Re-rank top-16 coarse candidates at 40x40 fine colour so near-ties pick the true match.
        fine = _normalise(fine_raw[None])[0]
        top_cands = [int(i) for i in order[:16]]
        top_fine = {i: float(fine @ ref_fine[i]) for i in top_cands}
        best_cand = max(top_cands, key=top_fine.get)
        best_idol = self.idols[best_cand]
        coarse_others = [int(i) for i in order if self.idols[i] != best_idol]
        other_pool = list(dict.fromkeys([i for i in top_cands if self.idols[i] != best_idol] + coarse_others[:4]))
        runner_coarse = coarse_others[0] if coarse_others else None
        runner_fine = max(other_pool, key=lambda i: float(fine @ ref_fine[i])) if other_pool else None
        coarse_margin = float(row[best_cand] - row[runner_coarse]) if runner_coarse is not None else 1.0
        fine_margin = float(top_fine[best_cand] - float(fine @ ref_fine[runner_fine])) if runner_fine is not None else 1.0
        if fine_margin >= coarse_margin and runner_fine is not None:
            runner, margin = runner_fine, fine_margin
        else:
            runner, margin = runner_coarse, coarse_margin
        # Same-idol variants: decide between them on the finer colour vector.
        same = [int(i) for i in order if self.idols[i] == best_idol][:8]
        if best_cand not in same:
            same.append(best_cand)
        tier_conflict = False
        if tier is not None:
            fitting = [i for i in same if self.tier_of(i) in (None, tier)]
            tier_conflict = not fitting      # no variant of this idol has the observed frame -> never accepted
            same = fitting or same
        fine_scores = {i: float(fine @ ref_fine[i]) for i in same}
        best = max(same, key=fine_scores.get)
        ranked = sorted(fine_scores.values(), reverse=True)
        variant_margin = ranked[0] - ranked[1] if len(ranked) > 1 else 1.0
        verify = fine_scores[best]
        edge_vec = _normalise(edge_raw[None])[0]
        edge = float(edge_vec @ ref_edge[best])
        score = float(row[best])
        reason = "ok"
        if score < th["min_score"] and not (verify >= th["min_score"] and score >= th["min_score"] - 0.08):
            reason = "low_score"
        elif margin < th["min_margin"]:
            reason = "ambiguous_other_idol"
        elif verify < th["min_verify"]:
            reason = "verify_failed"
        elif edge < th["min_edge"]:
            reason = "structure_mismatch"
        elif tier_conflict:
            reason = "rarity_mismatch"
        elif variant_margin < th["min_variant_margin"]:
            reason = "ambiguous_variant"
        status = "accepted" if reason == "ok" else "rejected"
        # Alternatives for the scan's elimination step (never an identity by themselves): the fine-ranked candidates
        # of the tile's kind whose rarity fits the observed frame, with their art scores and structure agreement.
        pool = list(dict.fromkeys(top_cands + same))
        alts = sorted(((float(fine @ ref_fine[i]), i) for i in pool if tier is None or self.tier_of(i) in (None, tier)),
                      reverse=True)[:ALTERNATIVES]
        alternatives = tuple({"id": self.ids[i], "score": round(float(row[i]), 4), "fine": round(f, 4),
                              "edge": round(float(edge_vec @ ref_edge[i]), 4)} for f, i in alts)
        return TileMatch(slot, tuple(box), status, self.ids[best] if status == "accepted" else None, round(score, 4),
                         round(margin, 4), round(verify, 4), round(edge, 4), round(variant_margin, 4), reason,
                         self.ids[runner] if runner is not None else None, self.ids[best], alternatives,
                         masked=masked)


def _mask_keep():
    """Indices of the coarse / fine / edge vector components outside ``BADGE_MASK`` (tile fractions)."""
    import numpy as np

    def keep(size, channels):
        left, top, right, bottom = COARSE_CROP
        bx0, by0, bx1, by1 = BADGE_MASK
        idx = []
        for r in range(size):
            v = top + (bottom - top) * (r + 0.5) / size
            for c in range(size):
                u = left + (right - left) * (c + 0.5) / size
                if not (bx0 <= u <= bx1 and by0 <= v <= by1):
                    idx.extend(range((r * size + c) * channels, (r * size + c + 1) * channels))
        return np.array(idx, dtype=np.int64)

    return keep(COARSE, 3), keep(FINE, 3), keep(EDGE, 1)


def _hsv_patch(frame, box):
    # HSV conversion is pixel-local. Crop RGB first, preserving HSV-space padding for other modes.
    if frame.mode == "RGB":
        return frame.crop(box).convert("HSV")
    return frame.convert("HSV").crop(box)


def is_blank(frame, box) -> bool:
    """An empty list slot: the tile box is (almost) only the list panel's white background (2026-12-05: the last row
    of each tab holds up to 6 such slots; they must never produce a card or a 待确认 candidate)."""
    import numpy as np

    x, y, w, h = box
    hsv = np.asarray(_hsv_patch(frame, (x, y, x + w, y + h)), dtype=np.float32) / 255.0
    if hsv.size == 0:
        return False
    background = (hsv[..., 1] <= 0.10) & (hsv[..., 2] >= 0.85)
    return float(background.mean()) >= BLANK_MIN_BACKGROUND


def frame_tier(frame, box) -> str | None:
    """Rarity frame colour of a list tile: ``silver`` / ``gold`` / ``rainbow`` or None (unclear). Samples the right
    border and the top border right of the P/S badge (the left border carries the rank stars)."""
    import numpy as np

    x, y, w, h = box
    borders = ((x + w - 5, y + 25, x + w - 1, y + h - 25), (x + 40, y + 1, x + w - 10, y + 4))
    parts = [np.asarray(_hsv_patch(frame, border), dtype=np.float32).reshape(-1, 3) for border in borders]
    px = np.concatenate(parts) / 255.0
    if px.size == 0:
        return None
    sat, hue_std = float(px[:, 1].mean()), float(px[:, 0].std())
    if hue_std >= 0.10 and sat >= 0.08:
        return "rainbow"
    if hue_std <= 0.06 and sat >= 0.45:
        return "gold"
    if hue_std <= 0.06 and sat <= 0.25:
        return "silver"
    return None


def _rarity_check(match: "TileMatch", frame, index: "CardIndex", observed_tier: str | None = None) -> "TileMatch":
    """Reject an accepted tile whose matched rarity contradicts the tile's frame colour (unknown -> unchanged)."""
    if match.status != "accepted":
        return match
    want = FRAME_TIERS.get(str(index.meta.get(match.card_id, {}).get("rarity", "")))
    got = observed_tier if observed_tier is not None else frame_tier(frame, match.box)
    if want is None or got is None or want == got:
        return match
    return dataclasses.replace(match, status="rejected", card_id=None, reason="rarity_mismatch")


def _check_frame(frame):
    if frame.size != CANVAS:
        raise ValueError(f"画面必须是 1280×720，实际 {frame.size}")
    return frame.convert("RGB")


def _grid_rows(layout, offset):
    top, bottom = layout["viewport"]
    rows, y = [], offset
    while y + layout["tile"] <= bottom:
        if y >= top:
            rows.append(y)
        y += layout["dy"]
    return rows


def _search_grid_offset(frame, index: CardIndex, layout, candidates):
    import numpy as np
    from PIL import Image

    size = layout["tile"]
    xs = [layout["x0"] + layout["dx"] * col for col in range(layout["cols"])]
    left, top, right, bottom = _crop_bounds(size, size, COARSE_CROP)
    # Pillow's bilinear resizer processes RGB horizontally, then vertically. Reuse the
    # horizontal pass for each column while leaving the per-offset scoring batches intact.
    strips = [frame.crop((x + left, 0, x + right, frame.height))
              .resize((COARSE, frame.height), Image.BILINEAR) for x in xs]
    best_score, best_offset, best_rows = -2.0, None, []
    for candidate in candidates:
        rows = _grid_rows(layout, candidate)
        if not rows:
            continue
        vectors = [np.asarray(strip.crop((0, y + top, COARSE, y + bottom))
                              .resize((COARSE, COARSE), Image.BILINEAR))
                   for y in rows for strip in strips]
        mean = float(np.mean(np.max(index._coarse_vector_scores(vectors), axis=1)))
        if mean > best_score:
            best_score, best_offset, best_rows = mean, candidate, rows
    boxes = [(f"r{row + 1}c{col + 1}", (x, y, size, size))
             for row, y in enumerate(best_rows) for col, x in enumerate(xs)]
    return best_score, best_offset, boxes or None


def recognise(frame, index: CardIndex, layout_name: str = "idol_list", thresholds: Mapping[str, float] | None = None,
              *, badge_retry: bool = False, y_hint: int | None = None, skip_box=None,
              y_only: bool = False) -> dict:
    """Recognise every tile of ``layout_name`` in a 1280x720 PIL image. Returns
    {layout, offset, tiles: [TileMatch dict], accepted: [ids], rejected: n}. Raises ValueError for a wrong canvas.
    ``badge_retry`` (the owned-card list scan, 2026-12-05): an empty grid slot is marked ``blank``; a tile rejected on
    its art is matched once more without the badge corner (stricter thresholds, full library); every plain acceptance
    must pass the masked agreement gate (``GATE_MIN_MASKED_MARGIN``) or is rejected as ``masked_gate``.
    ``y_hint`` narrows the grid y-offset search window (falling back to full search on low confidence; ``y_only``: never,
    for a list that cannot scroll, whose few cards score lower on average than some wrong offset);
    ``skip_box`` omits already-accepted overlapping grid boxes from matching/OCR."""
    frame = _check_frame(frame)
    layout = LAYOUTS[layout_name]
    offset = None
    if layout["kind"] == "boxes":
        boxes = list(layout["boxes"].items())
    else:
        top = layout["viewport"][0]
        bottom_off = top + layout["dy"]
        best = (-2.0, None, None)
        if y_hint is not None:
            lo = max(top, int(y_hint) - 6)
            hi = min(bottom_off, int(y_hint) + 7)
            if lo < hi:
                best = _search_grid_offset(frame, index, layout, range(lo, hi, 2))
        if (best[0] < 0.50 and not y_only) or best[2] is None:
            best = _search_grid_offset(frame, index, layout, range(top, bottom_off, 2))
        _, offset, boxes = best
        boxes = boxes or []
    if skip_box is not None:
        boxes = [(slot, box) for slot, box in boxes if not skip_box(box)]
    tiles = [frame.crop((x, y, x + w, y + h)) for _, (x, y, w, h) in boxes]
    scores = index.coarse_scores(tiles) if tiles else []
    tiers = [frame_tier(frame, box) for _, box in boxes]
    frame_check_tiers = [tiers[i] if layout.get("frame_check") else None for i in range(len(boxes))]
    slot_kinds = layout.get("slot_kinds") or {}
    results = [index.match(tile, slot, box, thresholds, scores[i], frame_check_tiers[i],
                           kind=slot_kinds.get(slot, layout.get("card_kind")))
               for i, (tile, (slot, box)) in enumerate(zip(tiles, boxes))]
    if layout.get("frame_check"):
        results = [_rarity_check(m, frame, index, tiers[i]) for i, m in enumerate(results)]
    if badge_retry and layout["kind"] == "grid":
        for i, (tile, (slot, box)) in enumerate(zip(tiles, boxes)):
            m = results[i]
            kind = slot_kinds.get(slot, layout.get("card_kind"))
            if m.status == "accepted":
                # Second, independent look: the same art without the badge corner must name the same card
                # with a clear lead over every other idol. Full library (1,528 rendered cards): 0 wrong. On the
                # 2026-10-08 / 11-27 scans it sends 3 of 1,384 slots to 待确认 (one a duplicate misread). A card missing
                # from the local library can still pass as a look-alike of another idol (research doc section 7.1).
                gate = index.match(tile, slot, box, GATE_LOOSE, None, frame_check_tiers[i], kind=kind, masked=True)
                # A weak whole-tile match also needs a clearer masked lead. Removing a reference from
                # the 1,544-card index produced a cross-idol match at 0.8849 / 0.0791. No accepted tile
                # on the Oct 8 and Nov 27 scans (3,304 observations) was in this band.
                min_lead = 0.08 if m.score < 0.90 else GATE_MIN_MASKED_MARGIN
                if gate.variant != m.card_id or gate.margin < min_lead:
                    results[i] = dataclasses.replace(m, status="rejected", card_id=None, reason="masked_gate",
                                                     variant=m.card_id)
                continue
            if is_blank(frame, box):
                results[i] = dataclasses.replace(m, reason="blank", blank=True, alternatives=(), variant=None,
                                                 runner_up=None)
                continue
            if m.reason in BADGE_RETRY_REASONS:
                retry = index.match(tile, slot, box, {**(thresholds or {}), **MASKED_THRESHOLDS}, None,
                                    frame_check_tiers[i], kind=kind, masked=True)
                if layout.get("frame_check"):
                    retry = _rarity_check(retry, frame, index, tiers[i])
                if retry.status == "accepted":
                    results[i] = retry
    accepted = [m.card_id for m in results if m.status == "accepted"]
    return {"layout": layout_name, "offset": offset,
            "tiles": [{**m.to_dict(), "frame_tier": tiers[i]} for i, m in enumerate(results)],
            "accepted": list(dict.fromkeys(accepted)), "rejected": sum(m.status == "rejected" for m in results)}


def merge_scans(results: Iterable[Mapping]) -> dict:
    """Union of accepted ids over several frames (e.g. a scrolled list): {p: [...], s: [...], frames: n}."""
    found, frames = [], 0
    for result in results:
        frames += 1
        found.extend(result.get("accepted", []))
    unique = list(dict.fromkeys(found))
    return {"p": sorted(i for i in unique if i.startswith("1")), "s": sorted(i for i in unique if i.startswith("2")),
            "frames": frames}
