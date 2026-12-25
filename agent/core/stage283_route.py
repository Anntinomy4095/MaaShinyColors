"""ステージ内容選択: which of the three SELECT routes carries the least risk. No capture, no input.

A route shows one ステージ効果 or 「ランダム」 per season. A shown effect counts with stage283_auto.stage_effect_risk (the scale
the 効果変更 decision uses); a random or unread one counts as the mean of that season's known effects
(一).
"""
from __future__ import annotations

from agent.core import stage283_roles as roles
from agent.core import stage283_stage_effects as effects

HIDDEN = "ステージ開始時に公開されます"     # 効果詳細 of a ランダム cell
_POSITION = tuple(f"すべての{p}を含むフォトカードにデバフがかかる" for p in ("ステラ", "ルーナ", "ソール", "ノヴァ"))
_DECLINE = tuple(f"{p}から得られるテクニックが減少していく" for p in ("ステラ", "ルーナ", "ソール", "ノヴァ"))
SEASON_EFFECTS = {
    1: (("確定回数-1",), ("変更回数が0でスタートする",), _POSITION, ("引くフォトカードが可能な限り別々のポジションになる",),
        ("引くフォトカードが可能な限り別々のランクになる",), ("最初の手札が、裏向きで配られる",), ("毎ターン引くフォトカードは3枚になる",),
        ("手札や心得の順番を入れ替えることができない",)),
    2: (("このレッスン・ステージでは、1種類の役しか得点されない",),
        ("20枚のフォトカードを手札にし、それ以降フォトライブラリーから引くことはできない",), ("すべてのアルファベットカードにデバフがかかる",),
        ("すべてのアルファベットカードが裏向きで配られる",), ("確定できる枚数-1",),
        ("選んだフォトカードの合計ランクが30以下でないと確定できない",), ("手札からランダムにフォトカードが1枚、強制的に選ばれる",),
        ("確定した時、手札からランダムなフォトカードを2枚使用済みにする",), ("毎ターンメンタルダメージが30発生する",)),
    3: (("20枚のフォトカードを手札にし、それ以降フォトライブラリーから引くことはできない",), ("毎ターンメンタルダメージが30発生する",), _DECLINE,
        ("5枚のフォトカードを確定しなければ、パフォーマンスptには反映されません",), ("すべての心得を裏返して、シャッフルする",),
        ("選んだフォトカードと同ランクのフォトカードが強制的に選択される",), ("確定時、フォトライブラリーからランダムで2枚使用済みにされる",),
        ("初期手札数-1",), ("パフォーマンスptの計算に使用される基礎能力はVo、Da、Viの平均値になる",),
        ("アクティブステージスキルが2回までしか使用できない",)),
    4: (("手札や心得の順番を入れ替えることができない",), ("確定した時、手札からランダムなフォトカードを2枚使用済みにする",),
        ("すべての心得を裏返して、シャッフルする",), ("2ターン目以降の各ターン、1枚の心得の効果が無効になる",),
        ("フォトカードの補充時、裏向きで配られる(変更、スキルによる追加は対象外)",), ("毎ターンランダムに1枚のフォトカードが選択できなくなる",)),
}


def known(text) -> str | None:
    """The normalised effect sentence, or None for one that is not a known effect."""
    clean = effects.normal(text)
    return clean if clean and effects.parse(clean).kind is not None else None


def risk(text, season: int, unit=None, build_role: str | None = None) -> float:
    from agent.core.stage283_auto import stage_effect_risk

    session = {"insights": [], "unit": unit}      # a new run holds no 心得 yet
    rate = lambda sentence: stage_effect_risk(sentence, season, session, None, build_role=build_role)  # noqa: E731
    text = known(text)
    if text:
        return float(rate(text))
    pool = SEASON_EFFECTS[season]
    return sum(sum(map(rate, group)) / len(group) for group in pool) / len(pool)


def totals(cells: dict, unit=None, role_target: str = "auto") -> list[float]:
    """Risk of SELECT 1-3; ``cells`` maps "column,row" to the shown sentence (None: random or unread)."""
    role = role_target if role_target in roles.BUILD_ROLES else None
    return [round(sum(risk(cells.get(f"{col},{row}"), row + 1, unit, role) for row in range(4)), 2) for col in range(3)]


def choose(cells: dict, default: int, unit=None, role_target: str = "auto") -> tuple[int, list[float]]:
    """(0-based column, totals). Equal totals keep the game's own choice."""
    scores = totals(cells, unit, role_target)
    return min(range(3), key=lambda col: (scores[col], col != default, col)), scores
