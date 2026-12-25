"""Read-only identity check of an undecided list tile on the サポートアイドル詳細 / プロデュースアイドル詳細 page.

2026-12-05: the remaining 待確認 tiles of the owned-card scan are look-alike art of *different* idols, which no art
threshold separates safely. The detail page that a tap on an アイドル一覧 tile opens prints the card name line
「【title】idol」, the level 「Lv. 80/80」 and the 特訓 stars (third demo -03 #169 list -> #170 detail -> ← back -> #183
list at the same scroll position). This module is the pure decision core: it reads one detail frame and decides
whether it names exactly one library card that is among the tile's art candidates. It never taps; the tap / back
steps need action-table entries and a supervised check first (``DETAIL_CHECK_ENABLED`` stays False).

Rules (all must hold, else ``uncertain`` and the tile stays 待确認):

- title OCR reads the detail page (サポート / プロデュース, matching the scanned tab);
- the name line parses as 【title】idol and names exactly one library card of that kind (title + idol, spaces and
  bracket variants ignored);
- that card is one of the tile's art candidates (the tap landed on the intended tile);
- 「Lv. N/cap」: N <= cap and cap is a level cap of the card's rarity; the 凸 is the limit break whose cap it is.
"""
from __future__ import annotations

import dataclasses
import re
import unicodedata
from typing import Any, Callable, Iterable, Mapping, Sequence

from agent.core.card_stats import LEVEL_CAPS
from agent.core.task_common import symbols_misread

DETAIL_CHECK_ENABLED = True             # enabled 2026-12-06 after live S/P detail-page capture verification
MAX_DETAIL_CHECKS = 20                  # per scan: bounded, one tap + one back each
DETAIL_TILE_BANDS = 9
DETAIL_TILE_COLS = 7
DETAIL_TILE_X0 = 281
DETAIL_TILE_DX = 138
DETAIL_TILE_W = 80
DETAIL_TILE_Y0 = 198
DETAIL_TILE_DY = 51
DETAIL_TILE_H = 52
DETAIL_LIST_VIEWPORT = (170, 680)
TITLE_ROI = (40, 8, 320, 52)            # 「サポートアイドル詳細」 [41,21,260,30] on -03 #170
NAME_ROI = (36, 84, 600, 52)            # 「【お揃いスナップ】櫻木真乃」 [36,87,408,39]
LEVEL_ROI = (280, 490, 160, 60)         # 「Lv.」 [290,511,38,28] + 「80/80」 [330,504,109,40]
TITLES = {"support": "サポートアイドル詳細", "produce": "プロデュースアイドル詳細"}
KIND_LEAD = {"support": "2", "produce": "1"}

TextReader = Callable[[Any, tuple], "str | None"]     # (rgb array, roi) -> joined OCR text or None


def _norm(text: str | None) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    return re.sub(r"[\s・･]", "", text).replace("［", "[").replace("］", "]")


def parse_name(text: str | None) -> tuple[str, str] | None:
    """「【title】idol」 -> (title, idol), normalised (allowing 0..2 leading icon chars); None otherwise."""
    match = re.fullmatch(r"^[^【\[\]】]{0,2}[【\[](.+?)[】\]](.+)$", _norm(text))
    return (match.group(1), match.group(2)) if match else None


def parse_level(text: str | None) -> tuple[int, int] | None:
    match = re.search(r"(\d{1,3})/(\d{2,3})$", _norm(text))
    if not match:
        return None
    level, cap = int(match.group(1)), int(match.group(2))
    return (level, cap) if 1 <= level <= cap else None


def cards_named(meta: Mapping[str, Mapping[str, Any]], title: str, idol: str, lead: str) -> list[str]:
    named = {cid: _norm(m.get("title")) for cid, m in meta.items()
             if cid.startswith(lead) and _norm(m.get("idol")) == idol}
    exact = sorted(cid for cid, name in named.items() if name == title)
    # no exact title: the one whose symbols (♡ ☆ …) were dropped or misread
    return exact or sorted(cid for cid, name in named.items() if name and symbols_misread(title, name))


@dataclasses.dataclass(frozen=True)
class DetailReading:
    status: str                  # confirmed | uncertain
    reason: str
    card_id: str | None = None
    level: int | None = None
    limit_break: int | None = None

    def to_dict(self):
        return dataclasses.asdict(self)


def read_detail(rgb, read_text: TextReader, meta: Mapping[str, Mapping[str, Any]], tab: str,
                candidates: Iterable[str]) -> DetailReading:
    """Decide one detail frame for the tile whose art candidates are ``candidates`` (see module rules)."""
    title = _norm(read_text(rgb, TITLE_ROI))
    if TITLES[tab] not in title:
        return DetailReading("uncertain", "not_detail_page")
    name = parse_name(read_text(rgb, NAME_ROI))
    if name is None:
        return DetailReading("uncertain", "name_unreadable")
    ids = cards_named(meta, *name, KIND_LEAD[tab])
    if len(ids) != 1:
        return DetailReading("uncertain", "name_not_unique" if ids else "name_not_in_library")
    card_id = ids[0]
    lv = parse_level(read_text(rgb, LEVEL_ROI))
    level = limit_break = None
    if lv is not None:
        caps = LEVEL_CAPS.get(str(meta[card_id].get("rarity") or "").replace("S_", "").replace("P_", ""))
        if caps and lv[1] in caps:
            level, limit_break = lv[0], caps.index(lv[1])
    if tab == "produce":
        level = None                 # P cards carry no level in 持有卡牌
    if card_id not in set(candidates):
        return DetailReading("uncertain", "not_the_tapped_tile", card_id, level, limit_break)
    return DetailReading("confirmed", "ok", card_id, level, limit_break)


def detail_tile_rect(band: int, col: int) -> list[int]:
    """Fixed inset 80x52 click rect for 1-based band (1..9) and col (1..7) on the アイドル一覧 viewport."""
    if not (1 <= band <= DETAIL_TILE_BANDS and 1 <= col <= DETAIL_TILE_COLS):
        raise ValueError(f"band/col out of range: {(band, col)}")
    return [DETAIL_TILE_X0 + DETAIL_TILE_DX * (col - 1), DETAIL_TILE_Y0 + DETAIL_TILE_DY * (band - 1),
            DETAIL_TILE_W, DETAIL_TILE_H]


def detail_tile_slot(band: int, col: int) -> str:
    return f"b{band}c{col}"


def detail_tile_action_id(band: int, col: int) -> str:
    return f"card-scan-tile-b{band}c{col}"


def detail_tile_node_name(band: int, col: int) -> str:
    return f"SC.CardScan.List.TapTile.B{band}C{col}"


def tile_slot_for_box(box: Sequence[int]) -> tuple[str, str, list[int]] | None:
    """Best fixed (slot_key, action_id, rect) contained inside a full visible tile box [x, y, w, h], else None."""
    if len(box) != 4:
        return None
    x, y, w, h = (int(v) for v in box)
    if w < DETAIL_TILE_W or h < DETAIL_TILE_H or y < DETAIL_LIST_VIEWPORT[0] or y + h > DETAIL_LIST_VIEWPORT[1]:
        return None
    cx, cy = x + w / 2.0, y + h / 2.0
    best = None
    for band in range(1, DETAIL_TILE_BANDS + 1):
        for col in range(1, DETAIL_TILE_COLS + 1):
            rect = detail_tile_rect(band, col)
            rx, ry, rw, rh = rect
            if x <= rx and rx + rw <= x + w and y <= ry and ry + rh <= y + h:
                dist = (rx + rw / 2.0 - cx) ** 2 + (ry + rh / 2.0 - cy) ** 2
                if best is None or dist < best[0]:
                    best = (dist, detail_tile_slot(band, col), detail_tile_action_id(band, col), rect)
    return None if best is None else best[1:]


def detail_targets(candidates: Mapping[str, Mapping[str, Any]], limit: int = MAX_DETAIL_CHECKS) -> list[dict]:
    """The 待確認 slots a detail check would visit (scan ``candidates``), at most ``limit``, art-undecided first."""
    rows = [{"tab": c.get("tab"), "slot": c.get("slot"), "candidates": list(dict.fromkeys([cid, *c.get("candidates", [])]))}
            for cid, c in candidates.items() if c.get("tab") in TITLES and c.get("slot") is not None]
    rows.sort(key=lambda r: (r["tab"], r["slot"]))
    return rows[:limit]
