"""Role and scenario eligibility for Produce lineups, independent of scoring data coverage."""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from typing import Any


# Bumped when a slot rule changes (team_index.INDEX_VERSION keys prepared recommender data on it).
RULES_VERSION = "slots-2026-12-28"
_ENZA_CARD_ID = re.compile(r"[12][0-9]{9}\Z")
_IDOL_NUMBER = re.compile(r"(?:idol[#-])?([0-9]{1,3})\Z")

# These identify characters, so every current and future card version inherits the same rule.
# Hazuki card announcement: https://gameo.jp/imassc/145030
# Akane introduction: https://gameo.jp/imassc/138219
_GUEST_ONLY = frozenset({"91", "804"})
# A 283 Stage unit has no Guest; its card list shows Hazuki, who takes any S slot there.
_STAGE283_STARTERS = frozenset({"91"})
# External collaboration scenario matrix:
# https://wikiwiki.jp/shinycolors/%E3%82%B3%E3%83%A9%E3%83%9C%E3%82%A2%E3%82%A4%E3%83%89%E3%83%AB
_EXTERNAL_COLLAB = frozenset({"801", "802", "803", "804"})
_VERIFIED_EXTERNAL_SCENARIOS = frozenset({"WING", "STEP"})
_NAMED_ROLE_IDENTITIES = {
    "七草はづき": "91",
    "七草叶月": "91",
    "hazukinanakusa": "91",
    "nanakusahazuki": "91",
    "ルビー": "801",
    "有馬かな": "802",
    "memちょ": "803",
    "黒川あかね": "804",
    "黑川茜": "804",
    "akanekurokawa": "804",
    "kurokawaakane": "804",
}


def _text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return "".join(unicodedata.normalize("NFKC", value).casefold().split())


def _field(card: Any, key: str) -> Any:
    return card.get(key) if isinstance(card, Mapping) else getattr(card, key, None)


def _data(card: Any) -> Any:
    """Use the underlying data when passed precomputed CardFeatures."""
    return _field(card, "card") or card


def _enza_id(card: Any) -> str:
    for key in ("card_id", "enzaId", "enza_id", "id"):
        value = _field(card, key)
        if isinstance(value, str) and _ENZA_CARD_ID.fullmatch(value):
            return value
    return ""


def _idol_number(value: Any) -> str:
    if type(value) is int:
        value = str(value)
    match = _IDOL_NUMBER.fullmatch(_text(value))
    return str(int(match[1])) if match else ""


def identity(card: Any) -> str:
    """Canonical lineup identity for CardData, CardFeatures, or a raw card row."""
    data = _data(card)
    idol = _field(data, "idol")
    number = _idol_number(_field(data, "idolId") or _field(data, "idol_id") or _field(idol, "idolId"))
    if not number and (card_id := _enza_id(data)):
        number = str(int(card_id[3:6]))
    name = _text(idol if isinstance(idol, str) else _field(idol, "idolName") or _field(data, "idolName"))
    number = number or _idol_number(name) or _NAMED_ROLE_IDENTITIES.get(name, "")
    if number:
        return f"idol#{number}"
    return f"name:{name}" if name and name not in {"unknown", "不明"} else ""


def is_ur_support(card: Any) -> bool:
    """One UR support per unit, including Guest. P-UR has its own slot.

    Prefer card data. Slot checks and saved picks only carry Enza ids (205 = S-UR).
    """
    data = _data(card) if not isinstance(card, str) else {"card_id": card}
    rank = _field(data, "rarity")
    if rank:
        return rank == "S_UR" or (rank == "UR" and _field(data, "kind") == "S")
    return _enza_id(data).startswith("205")


def guest_only(card: Any, scenario: str = "WING") -> bool:
    """A support character (Hazuki, Akane, any card marked サポートキャラクター): Guest slot only, except Hazuki in
    ``scenario`` "283". A plain 10-digit card id is enough; an unknown card is not guest-only (the other checks decide)."""
    data = _data(card) if not isinstance(card, str) else {"card_id": card}
    number = identity(data).removeprefix("idol#")
    if scenario == "283" and number in _STAGE283_STARTERS:
        return False
    return number in _GUEST_ONLY or _text(_field(data, "card_role")) in {"support_character", "サポートキャラクター"}


def eligible(card: Any, slot: str, scenario: str = "WING") -> bool:
    """Whether the known card may occupy this Produce slot regardless of Lv/panel data."""
    if slot not in {"p", "active", "guest"}:
        return False
    data = _data(card)
    kind = _field(data, "kind") or _field(data, "cardType") or ""
    kind = kind.split("_", 1)[0] if isinstance(kind, str) else ""
    card_id = _enza_id(data)
    id_kind = {"1": "P", "2": "S"}.get(card_id[:1], "")
    if kind and id_kind and kind != id_kind:
        return False
    if (kind or id_kind) != ("P" if slot == "p" else "S"):
        return False
    key = identity(data)
    if not key:
        return False
    number = key.removeprefix("idol#")
    if guest_only(data, scenario) and slot != "guest":
        return False
    if number in _EXTERNAL_COLLAB:
        code = _text(scenario).replace(".", "").upper()
        return code in _VERIFIED_EXTERNAL_SCENARIOS
    return True


class TeamConstraintError(Exception):
    """An illegal 锁定 / 排除 request (``code`` + card ids). Not a ValueError: callers never treat it as missing data,
    so a constrained recommendation never falls back to another engine."""

    def __init__(self, code: str, cards=()):
        super().__init__(code)
        self.code, self.cards = code, tuple(cards)
