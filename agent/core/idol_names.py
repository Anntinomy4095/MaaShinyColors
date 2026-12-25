"""OCR-read idol names -> the 283 roster (offline, pure).

2026-12-24: 「樋口円香」 read as 「樋ロ円香」 (katakana RO) was stored as the owner of a new book, so the end dialog showed
that name on a cover without an idol. The library of that day also held 小宮果穗, 幽谷霸子, 斑ル力, 篇冬優子 ...
``snapIdol`` in ui/components/knowhow-data.js corrects readings that were stored before this module for display; it
allows two edits, this rule only one because its result is stored and compared by the same-idol checks.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

from agent.core.true_end.growth import UNIT_MEMBERS

ROSTER: tuple[str, ...] = tuple(idol for members in UNIT_MEMBERS.values() for idol in members)
# Kana and kanji (and variant kanji) that look the same to the OCR; compared as one character, never written out.
_LOOKALIKE = str.maketrans("口力二八夕工卜千ヘ穗圓", "ロカニハタエトチへ穂園")


def _fold(name: str) -> str:
    return name.translate(_LOOKALIKE)


_FOLDED = {_fold(idol): idol for idol in ROSTER}


def one_edit(a: str, b: str) -> bool:
    """Levenshtein distance exactly 1."""
    if abs(len(a) - len(b)) > 1 or a == b:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return any(long_[:i] + long_[i + 1:] == short for i in range(len(long_)))


def roster_idol(text: Any) -> str | None:
    """The one roster idol a reading stands for: equal up to look-alike characters, else the only name one glyph away.
    None when no name or more than one fits (「大崎甘花」 is one glyph from both 大崎甘奈 and 大崎甜花)."""
    name = _fold(re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or ""))))
    if name in _FOLDED:
        return _FOLDED[name]
    near = [idol for folded, idol in _FOLDED.items() if len(name) >= 3 and one_edit(name, folded)]
    return near[0] if len(near) == 1 else None


def resolve_idol(name: str | None) -> str | None:
    """``roster_idol``, or the reading itself when it names nobody on the roster (never guessed)."""
    return roster_idol(name) or name
