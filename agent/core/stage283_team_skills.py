"""Read 283 情報切替 charge conditions and effects. """
from __future__ import annotations

import re
import unicodedata

# Japanese labels on the skill page are exact hand names, not inclusive poker combinations.
HANDS = {"ワンペア": "one_pair", "ツーペア": "two_pair", "スリーカード": "three_kind",
         "フラッシュ": "flush", "フルハウス": "full_house", "ストレート": "straight"}
EFFECTS = (("メンタル", r"メンタル([1-9]\d?)回復"), ("経験", r"経験([1-9]\d{0,2})獲得"),
           ("変更", r"変更回数\+([1-9])"), ("+テクニック", r"テクニック\+([1-9]\d{0,2})"),
           ("+センス", r"センス\+([1-9]\d?)"), ("×センス", r"センス×([1-9]\.\d{1,2})"))


def _line(read, pixels):
    lines = [unicodedata.normalize("NFKC", "".join(t.split())).replace("变更", "変更")
             for t, score in read(pixels) if t and score >= 0.90]
    return lines[0] if len(lines) == 1 else ""


def _support(charge, effect):
    m = re.fullmatch(r"チャージ:(?:([ァ-ヶー]+)を)?([1-9]\d?)回(確定|変更)する", charge)
    if not m:
        return None
    hand, threshold, op = m.groups()
    if hand and (hand not in HANDS or op != "確定"):
        return None
    timing, _, value = effect.partition("、")
    if timing not in ("確定時", "発動時"):
        return None
    for tag, pattern in EFFECTS:
        match = re.fullmatch(pattern, value)
        if match:
            return {"condition": HANDS[hand] if hand else ("change" if op == "変更" else "confirm"),
                    "threshold": int(threshold), "timing": timing, "tag": tag,
                    "amount": float(match[1]) if tag.startswith("×") else int(match[1])}
    return None


def _ink_line(read, crop):
    """One text line without the empty space behind it (it makes OCR add characters)."""
    import numpy as np

    ink = np.where((crop.min(axis=2) < 150).sum(axis=0) >= 2)[0]
    return _line(read, crop[:, :ink[-1]+7]) if len(ink) else ""


def parse_skill(read, charge, effect):
    """The skill of two text lines (「チャージ：…」 and 「…時、…」), or None."""
    return _support(_ink_line(read, charge), _ink_line(read, effect))


def read_skills(frame, read):
    """S08, 1280x720 RGB. Read each S row independently. Leader stats are the displayed maximum."""
    def line(y, a, b):
        return _ink_line(read, frame[y+a:y+b, 700:1210])

    result = {}
    for pos, y in zip("SLON", (210, 311, 412, 513)):
        charge = line(y, 30, 53)
        if charge.startswith("チャージ:"):
            item = _support(charge, line(y, 51, 75))
            if item:
                result[pos] = item
    if not result:
        return {}
    label = _line(read, frame[496:524, 42:520]) + _line(read, frame[520:549, 42:100])
    leader = re.fullmatch(r"\[条件:([ァ-ヶー]+)を累計([1-9]\d?)回確定\]\1テクニック\+([1-9]\d{0,2})", label)
    if leader and leader[1] in HANDS:
        result["P"] = {"condition": HANDS[leader[1]], "threshold": int(leader[2]),
                       "timing": "確定時", "tag": "+テクニック", "amount": int(leader[3]), "display_max": True}
    return result


def valid_skill(item):
    if not isinstance(item, dict):
        return False
    return (item.get("condition") in (*HANDS.values(), "confirm", "change")
            and type(item.get("threshold")) is int and 0 < item["threshold"] <= 99
            and item.get("timing") in ("確定時", "発動時")
            and item.get("tag") in tuple(t for t, _ in EFFECTS)
            and type(item.get("amount")) in (int, float) and 0 < item["amount"] < 1000)
