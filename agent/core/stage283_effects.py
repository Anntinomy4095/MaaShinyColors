"""283 Stage insight catalogue (assets/stage283/effects.json) to scorer rule options. No capture or input."""
from __future__ import annotations

import json
import unicodedata
from dataclasses import replace
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from agent.core import stage283_score as score

ROOT = Path(__file__).resolve().parents[2]
CATALOG_PATH = ROOT / "assets" / "stage283" / "effects.json"
CATALOG_VERSION = 1

# These change the run or later turns. The caller supplies the visible hand and counters.
OUT_OF_TURN = frozenset({
    "gain_experience", "learn_insights", "free_practice_refreshes", "assign_photo_effect",
    "change_exchange_limit", "change_confirm_limit", "change_initial_hand_size", "change_hand_capacity",
})


def name_key(text: str) -> str:
    """Compare game names across OCR width/space variants (「ポジション：星と月」 == 'ポジション:星と月')."""
    text = "".join(unicodedata.normalize("NFKC", text).split())
    return text.translate(_DASHES)


_DASHES = str.maketrans({"一": "ー", "－": "ー", "-": "ー", "―": "ー", "‐": "ー"})


def _distance(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        current = [i]
        for j, y in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (x != y)))
        previous = current
    return previous[-1]


@lru_cache(maxsize=4)
def _load(path: str) -> dict:
    try:
        catalog = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError("无法读取 283 Stage 心得目录") from error
    if catalog.get("catalog_version") != CATALOG_VERSION or not isinstance(catalog.get("insights"), list):
        raise ValueError("283 Stage 心得目录的版本不兼容")
    return catalog


def load_catalog(path: Path | None = None) -> dict:
    return _load(str(path or CATALOG_PATH))


def lookup(catalog: dict) -> dict[str, dict]:
    """id, Japanese name and its normalized form -> catalogue item."""
    table = {}
    for item in catalog["insights"]:
        for key in (item["id"], item["name_ja"], name_key(item["name_ja"])):
            table[key] = item
    return table


def match_name(text: str, catalog: dict | None = None) -> str | None:
    """Catalogue name for an OCR line: exact after normalisation, else the single name one character away
    (OCR swaps 重/量 or drops a mark). Ambiguous or farther readings return None."""
    catalog = catalog or load_catalog()
    key = name_key(text)
    item = lookup(catalog).get(key)
    if item is not None:
        return item["name_ja"]
    if len(key) < 4:
        return None
    scored = sorted((_distance(key, name_key(entry["name_ja"])), entry["name_ja"]) for entry in catalog["insights"])
    if scored and scored[0][0] <= 1 and (len(scored) == 1 or scored[1][0] > 2):
        return scored[0][1]
    return None


def recommended_order(names, catalog: dict | None = None) -> list[str] | None:
    """The owned 心得 left to right as they score best: 感性 multipliers after every addition (a multiplier under 1
    first). Additions commute, so everything else keeps its place. None while a name is unread or not in the catalogue."""
    names = list(names or ())
    table = lookup(catalog or load_catalog())
    items = [table.get(name) or table.get(name_key(name)) if isinstance(name, str) else None for name in names]
    if not items or None in items:
        return None

    def group(item) -> int:
        out = 1
        for effect in item["effects"]:
            if effect["op"] != "multiply_sense":
                continue
            value = Decimal(str(effect["value"]))
            stars = (effect.get("per") or {}).get("stars")
            if stars:
                value *= sum(entry["stars"] == stars for entry in items)
            out = 2 if value > 1 else 0 if value < 1 else out
        return out

    return [name for name, _ in sorted(zip(names, map(group, items)), key=lambda pair: pair[1])]


def rule_options(names, *, merge=(), confirm_max: int = 5, changes_left: int | None = None,
                 confirm_left: int | None = None, owned_count: int | None = None,
                 battle: dict | None = None, disabled_index: int | None = None,
                 strict: bool = True, catalog: dict | None = None) -> tuple[dict, list[str]]:
    """Scorer ``Rules`` keyword options for the insights in screen order.

    strict=True raises ValueError for unknown or unsupported insights (manual advisor). strict=False skips them and
    returns their names as the second value, so a read-only estimate can say which insights it left out.
    """
    options = {"merge": list(merge), "confirm_max": confirm_max, "card_effects": [], "turn_effects": []}
    battle = battle or {}
    names = tuple(names)
    unmodelled: list[str] = []
    if names:
        table = lookup(catalog or load_catalog())
    selected = set()
    for index, name in enumerate(names):
        # A disabled insight is still owned, including its star count.
        if index == disabled_index:
            continue
        item = table.get(name) or table.get(name_key(name))
        if item is None:
            if strict:
                raise ValueError(f"找不到心得「{name}」，请按游戏原名录入")
            unmodelled.append(name)
            continue
        if item["id"] in selected:
            if strict:
                raise ValueError(f"心得重复「{item['name_ja']}」")
            continue
        selected.add(item["id"])
        staged = {"merge": [], "card_effects": [], "turn_effects": [], "flags": {}}
        problem = None
        for effect in item["effects"]:
            op = effect["op"]
            if op in OUT_OF_TURN:
                continue
            if op == "merge_positions":
                staged["merge"].append("".join(effect["positions"]))
                continue
            if op == "score_all_submitted_cards":
                staged["flags"]["all_submitted_score"] = True
                continue
            if op == "add_alphabet_class_to_all_cards":
                staged["flags"]["all_alphabet"] = True
                continue
            if op == "set_role_size":
                staged["flags"]["flush_straight_size"] = effect["value"]
                continue
            if op == "allow_straight_rank_gap":
                staged["flags"]["straight_gap"] = effect["value"]
                continue
            if op == "cap_submitted_cards":
                staged["flags"]["cap"] = effect["value"]
                continue
            per = effect.get("per", {})
            when = effect.get("when", {})
            if (per.get("unit") in ("scoring_card", "first_scoring_card") and not when
                    and op in ("add_technique", "add_sense", "add_retriggers")):
                staged["card_effects"].append(score.CardEffect(
                    op, Decimal(str(effect["value"])),
                    ranks=tuple(score.RANKS.index(rank) + 1 for rank in per.get("ranks", ())),
                    rank_class=per.get("rank_class"), position=per.get("position"),
                    first=per["unit"] == "first_scoring_card",
                ))
                continue
            if (per.get("unit") == "retained_card" and per.get("ranks") and not when
                    and op in ("add_technique", "add_sense")):
                staged["turn_effects"].append(score.TurnEffect(
                    op, Decimal(str(effect["value"])),
                    per_retained_ranks=tuple(score.RANKS.index(rank) + 1 for rank in per.get("ranks", ())),
                ))
                continue
            if per.get("unit") == "lowest_retained_rule_rank" and not when and op == "add_sense":
                staged["turn_effects"].append(score.TurnEffect(
                    op, Decimal(str(effect["value"])), per_lowest_retained=True,
                ))
                continue
            if (per.get("unit") == "same_rank_as_previous_scoring_event" and not when
                    and op in ("add_technique", "add_sense")):
                key = "same_rank_technique" if op == "add_technique" else "same_rank_sense"
                staged["flags"][key] = effect["value"]
                continue
            if per.get("unit") in ("segment_mental_damage", "card_left_in_draw_pile", "card_below_initial_library_size"):
                field = {"segment_mental_damage": "segment_mental_damage", "card_left_in_draw_pile": "draw_pile_count",
                         "card_below_initial_library_size": "library_shortfall"}[per["unit"]]
                count = battle.get(field)
                if type(count) is not int or count < 0:
                    problem = f"心得「{item['name_ja']}」缺少 --{field.replace('_', '-')}"
                    break
                staged["turn_effects"].append(score.TurnEffect(op, Decimal(str(effect["value"])) * count))
                continue
            if per.get("unit") == "owned_insight" and not when:
                if op == "add_sense" and not per.get("stars"):
                    n = owned_count if owned_count is not None else len(names)
                    if n > 0:
                        staged["turn_effects"].append(score.TurnEffect("add_sense", Decimal(str(effect["value"])) * n))
                    continue
                if op == "multiply_sense" and per.get("stars"):
                    known = [table.get(nm) or table.get(name_key(nm)) for nm in names]
                    if (None in known or (owned_count is not None and len(names) != owned_count)
                            or len({entry["id"] for entry in known}) != len(names)):
                        problem = f"心得「{item['name_ja']}」需要完整的持有心得列表"
                        break
                    n = sum(entry["stars"] == per["stars"] for entry in known)
                    if not n:
                        problem = f"心得「{item['name_ja']}」没有二星心得时的效果尚未核实"
                        break
                    staged["turn_effects"].append(score.TurnEffect("multiply_sense", Decimal(str(effect["value"])) * n))
                    continue
            allowed_when = {
                "role_contains_any", "submitted_card_count", "exchanges_left",
                "last_turn_of_segment", "all_retained_cards_match_positions",
                "role_contains_positions", "scoring_rule_rank_sum", "role_scored_earlier_in_segment",
                "experience", "draw_pile_count", "library_cards_with_bonus",
            }
            if per or op not in ("add_technique", "add_sense", "multiply_sense") or set(when) - allowed_when:
                problem = f"心得「{item['name_ja']}」的条件暂无法估算，可用 --preview 折算游戏结算面板"
                break
            if "exchanges_left" in when:
                if changes_left is None:
                    problem = f"心得「{item['name_ja']}」需要填写 --changes-left"
                    break
                thresholds = when["exchanges_left"]
                if not thresholds.get("gte", 0) <= changes_left <= thresholds.get("lte", changes_left):
                    continue
            if "last_turn_of_segment" in when:
                if confirm_left is None:
                    problem = f"心得「{item['name_ja']}」需要当前剩余确定次数"
                    break
                if confirm_left != 1:
                    continue
            if when.get("role_scored_earlier_in_segment"):
                roles = battle.get("scored_roles")
                if battle.get("turn") == 1:
                    roles = ()
                if roles is None:
                    problem = f"心得「{item['name_ja']}」暂无法估算，需要本场已得分的牌型"
                    break
                staged["flags"]["scored_roles"] = tuple(roles)
            counter = next((key for key in ("experience", "draw_pile_count", "library_cards_with_bonus") if key in when), None)
            if counter:
                value = battle.get(counter)
                if type(value) is not int or value < 0:
                    problem = f"心得「{item['name_ja']}」缺少 --{counter.replace('_', '-')}"
                    break
                if not when[counter].get("gte", 0) <= value <= when[counter].get("lte", value):
                    continue
            min_rank_sum = None
            if "scoring_rule_rank_sum" in when:
                if "gte" in when["scoring_rule_rank_sum"]:
                    min_rank_sum = when["scoring_rule_rank_sum"]["gte"]
                else:
                    problem = f"心得「{item['name_ja']}」的条件暂无法估算，可用 --preview 折算游戏结算面板"
                    break
            staged["turn_effects"].append(score.TurnEffect(
                op, Decimal(str(effect["value"])), roles=tuple(when.get("role_contains_any", ())),
                max_submitted=when.get("submitted_card_count", {}).get("lte"),
                retained_positions=tuple(when.get("all_retained_cards_match_positions", ())),
                role_positions=tuple(when.get("role_contains_positions", ())),
                prior_role=bool(when.get("role_scored_earlier_in_segment")),
                min_scoring_rank_sum=min_rank_sum,
            ))
        if problem is not None:
            if strict:
                raise ValueError(problem)
            unmodelled.append(item["name_ja"])
            continue
        for positions in staged["merge"]:
            if positions not in options["merge"]:
                options["merge"].append(positions)
        options["card_effects"].extend(staged["card_effects"])
        options["turn_effects"].extend(replace(effect, source=item["name_ja"]) for effect in staged["turn_effects"])
        flags = staged["flags"]
        if "cap" in flags:
            options["confirm_max"] = min(options["confirm_max"], flags.pop("cap"))
        options.update(flags)
    for key in ("merge", "card_effects", "turn_effects"):
        options[key] = tuple(options[key])
    return options, unmodelled
