"""ノウハウ評価値 of a book computed from its entries.

The game shows the value only on the library tiles in 「ノウハウ評価値順」. It is a sum of fixed points, one per entry name;
Lv and the four stats do not count. Fitted on 504 measured books of a private library: leaving a fifth of
the books out, every held-out book whose entries were all known (423) came out exactly. ``POINTS`` lists the names that
fit; ``learn`` adds names from the user's own measured books. A book with an unknown entry has no computed value."""
from __future__ import annotations

from collections import Counter
from typing import Any, Iterable, Mapping

from agent.core.knowhow_books import normalize_name

_ATTRS = ("Vocal", "Dance", "Visual")
_SHORT = ("Vo", "Da", "Vi")


def _table() -> dict[str, int]:
    out: dict[str, int] = {}
    for a in (*_ATTRS, "メンタル"):
        out.update({f"{a}UP": 10, f"{a}UP+": 15, f"{a}UP++": 20, f"{a}UP+++": 40,
                    f"{a}上限UP": 10, f"{a}上限UP+": 15, f"{a}上限UP++": 20,
                    f"{a}上限+": 70, f"{a}上限++": 100, f"{a}上限+++": 130})
    for a in (*_ATTRS, "Leader", "Center"):
        out.update({f"{a}適正◯": 40, f"{a}適正◎": 40})
    for a in _SHORT:
        out.update({f"エントリー目標達成({a})": 10, f"ノービス目標達成({a})": 20, f"ミドル目標達成({a})": 30,
                    f"エキスパート目標達成({a})": 40, f"WING準決勝({a})": 20, f"踊っていいとも?増刊号({a})": 20,
                    f"歌姫楽宴({a})": 20, f"おはよう街角の朝ごはん({a})": 20, f"HOPPINJAM({a})": 20,
                    f"今がキラキラ!おもいッきりアイドル!({a})": 20, f"W.I.N.G.({a})": 10, f"W.I.N.G.({a})+": 20,
                    f"G.R.A.D.({a})": 40, f"G.R.A.D.({a})+": 40, f"G.R.A.D.({a})++": 40})
    out.update({"ファンの声援": 5, "ファンの声援+": 10, "ファンの声援++": 20, "WING優勝": 20, "SP獲得(+10)": 10,
                "G.R.A.D.予選": 10, "G.R.A.D.敗者復活": 10, "G.R.A.D.決勝": 20, "アピールUP(思い出高)": 40,
                "アピールUP(思い出低)": 40, "アピールUP(思い出高&低)(G.R.A.D.)": 40, "スタートダッシュ": 40,
                "スロースターター": 40, "スペシャリスト(G.R.A.D.)": 40, "パーフェクトリィ(G.R.A.D.)": 40,
                "ロマンチスト(G.R.A.D.)": 40, "オールラウンダー◎": 40, "オールラウンダー◯": 40, "打たれ強い": 40,
                "物静か": 40, "基礎能力値UP(+3%)(W.I.N.G.)": 40, "除去:メランコリー1": 40, "除去:リラックス1": 40,
                "除去:リラックス2": 40, "エキシビションマッチ": 40, "エキシビションマッチ+": 70,
                "エキシビションマッチ++": 100, "W.I.N.G.(Me)": 30, "アピール値UP(トワコレ)": 40, "打たれ弱い": 40, "テンション+5": 5,
                "LandingPoint大成功(SP)+": 35, "LandingPoint大成功(SP)++": 50, "メンタル回復量+": 70, "思い出(ノウハウ)+": 70})
    return {normalize_name(k): v for k, v in out.items()}


POINTS: Mapping[str, int] = _table()
LEARN_MIN_BOOKS = 2          # measured books that must agree on a new name
LEARN_AGREE = 0.7
LEARN_PASSES = 4


def _names(rows: Iterable[Any], vocabulary=None) -> list[str]:
    out = []
    for row in rows or ():
        name = row.get("name") if isinstance(row, Mapping) else row.name
        effect = row.get("effect") if isinstance(row, Mapping) else row.effect
        name = normalize_name(name or "")
        if name not in POINTS and vocabulary is not None:
            snap = vocabulary.snap(name, effect)
            name = snap.name if snap.trusted else name
        out.append(name)
    return out


def rate(rows: Iterable[Any], points: Mapping[str, int] | None = None, vocabulary=None) -> int | None:
    """The computed 評価値; None when an entry has no known points."""
    points = POINTS if points is None else points
    values = [points.get(n) for n in _names(rows, vocabulary)]
    return sum(values) if values and None not in values else None


def learn(books: Iterable[Mapping[str, Any]], vocabulary=None) -> dict[str, int]:
    """``POINTS`` plus the names the measured, complete books (``to_dict``) settle: a book with exactly one unknown name
    gives that name's points; at least ``LEARN_MIN_BOOKS`` books must agree."""
    points = dict(POINTS)
    measured = [(Counter(_names(b.get("rows"), vocabulary)), b["eval_value"]) for b in books
                if b.get("complete") and isinstance(b.get("eval_value"), int) and b["eval_value"] % 5 == 0]
    for _ in range(LEARN_PASSES):
        votes: dict[str, Counter] = {}
        for names, value in measured:
            unknown = [n for n in names if n not in points]
            if len(unknown) != 1:
                continue
            left = value - sum(points[n] * c for n, c in names.items() if n in points)
            each, rest = divmod(left, names[unknown[0]])
            votes.setdefault(unknown[0], Counter())[each if rest == 0 and each > 0 and each % 5 == 0 else None] += 1
        new = {}
        for name, count in votes.items():
            value, hits = count.most_common(1)[0]
            if value is not None and hits >= LEARN_MIN_BOOKS and hits >= LEARN_AGREE * sum(count.values()):
                new[name] = value
        if not new:
            break
        points.update(new)
    return points


__all__ = ["POINTS", "rate", "learn"]
