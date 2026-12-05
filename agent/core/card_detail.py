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
from typing import Any, Callable, Iterable, Mapping

from agent.core.card_stats import LEVEL_CAPS

DETAIL_CHECK_ENABLED = False            # needs action-table entries for tile taps + one supervised sample
MAX_DETAIL_CHECKS = 20                  # per scan: bounded, one tap + one back each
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
    """「【title】idol」 -> (title, idol), normalised; None when the line does not have that shape."""
    match = re.fullmatch(r"[【\[](.+?)[】\]](.+)", _norm(text))
    return (match.group(1), match.group(2)) if match else None


def parse_level(text: str | None) -> tuple[int, int] | None:
    match = re.search(r"(\d{1,3})/(\d{2,3})$", _norm(text))
    if not match:
        return None
    level, cap = int(match.group(1)), int(match.group(2))
    return (level, cap) if 1 <= level <= cap else None


def cards_named(meta: Mapping[str, Mapping[str, Any]], title: str, idol: str, lead: str) -> list[str]:
    return sorted(cid for cid, m in meta.items() if cid.startswith(lead)
                  and _norm(m.get("title")) == title and _norm(m.get("idol")) == idol)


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
    if card_id not in set(candidates):
        return DetailReading("uncertain", "not_the_tapped_tile", card_id)
    lv = parse_level(read_text(rgb, LEVEL_ROI))
    level = limit_break = None
    if lv is not None:
        caps = LEVEL_CAPS.get(str(meta[card_id].get("rarity") or "").replace("S_", "").replace("P_", ""))
        if caps and lv[1] in caps:
            level, limit_break = lv[0], caps.index(lv[1])
    if tab == "produce":
        level = None                 # P cards carry no level in 持有卡牌
    return DetailReading("confirmed", "ok", card_id, level, limit_break)


def detail_targets(candidates: Mapping[str, Mapping[str, Any]], limit: int = MAX_DETAIL_CHECKS) -> list[dict]:
    """The 待確認 slots a detail check would visit (scan ``candidates``), at most ``limit``, art-undecided first."""
    rows = [{"tab": c.get("tab"), "slot": c.get("slot"), "candidates": list(dict.fromkeys([cid, *c.get("candidates", [])]))}
            for cid, c in candidates.items() if c.get("tab") in TITLES and c.get("slot") is not None]
    rows.sort(key=lambda r: (r["tab"], r["slot"]))
    return rows[:limit]
