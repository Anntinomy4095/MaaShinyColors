#!/usr/bin/env python3
"""Local, read-only 283 Stage score and hand advisor."""
from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.core import stage283_score as score

ROLE_NAMES = dict(zip(score.ROLE_PRIORITY, ("高牌", "一对", "两对", "三条", "顺子", "同花", "葫芦",
                                           "四条", "同花顺", "六连顺", "五条", "同花葫芦", "同花五条")))
INSIGHT_CATALOG = ROOT / "docs" / "research" / "STAGE283_EFFECTS.json"


def insight_rule_options(names, args):
    if not names:
        return {"merge": tuple(args.merge), "confirm_max": args.max_cards}
    options = {
        "merge": list(args.merge),
        "confirm_max": args.max_cards,
        "card_effects": [],
        "turn_effects": [],
    }
    try:
        catalog = json.loads(INSIGHT_CATALOG.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError("无法读取 283 Stage 心得目录") from error
    if catalog.get("catalog_version") != 1:
        raise ValueError("283 Stage 心得目录的版本不兼容")
    lookup = {key: item for item in catalog["insights"] for key in (item["id"], item["name_ja"])}
    selected = set()
    # These change the run or subsequent turns. The caller supplies the visible current hand and counters.
    out_of_turn = {
        "gain_experience", "learn_insights", "free_practice_refreshes", "assign_photo_effect",
        "change_exchange_limit", "change_confirm_limit", "change_initial_hand_size", "change_hand_capacity",
    }
    for name in names:
        item = lookup.get(name)
        if item is None:
            raise ValueError(f"找不到心得「{name}」，请按游戏原名录入")
        if item["id"] in selected:
            raise ValueError(f"心得重复「{item['name_ja']}」")
        selected.add(item["id"])
        for effect in item["effects"]:
            op = effect["op"]
            if op in out_of_turn:
                continue
            if op == "merge_positions":
                positions = "".join(effect["positions"])
                if positions not in options["merge"]:
                    options["merge"].append(positions)
                continue
            if op == "score_all_submitted_cards":
                options["all_submitted_score"] = True
                continue
            if op == "add_alphabet_class_to_all_cards":
                options["all_alphabet"] = True
                continue
            if op == "set_role_size":
                options["flush_straight_size"] = effect["value"]
                continue
            if op == "cap_submitted_cards":
                options["confirm_max"] = min(options["confirm_max"], effect["value"])
                continue
            per = effect.get("per", {})
            when = effect.get("when", {})
            if (per.get("unit") in ("scoring_card", "first_scoring_card") and not when
                    and op in ("add_technique", "add_sense", "add_retriggers")):
                options["card_effects"].append(score.CardEffect(
                    op, Decimal(str(effect["value"])), ranks=tuple(score.RANKS.index(rank) + 1
                                                                  for rank in per.get("ranks", ())),
                    rank_class=per.get("rank_class"), position=per.get("position"),
                    first=per["unit"] == "first_scoring_card",
                ))
                continue
            if (per or op not in ("add_technique", "add_sense", "multiply_sense")
                    or set(when) - {"role_contains_any", "submitted_card_count", "exchanges_left"}):
                raise ValueError(f"心得「{item['name_ja']}」的条件暂无法估算，可用 --preview 折算游戏结算面板")
            if "exchanges_left" in when:
                if args.changes_left is None:
                    raise ValueError(f"心得「{item['name_ja']}」需要填写 --changes-left")
                thresholds = when["exchanges_left"]
                if not thresholds.get("gte", 0) <= args.changes_left <= thresholds.get("lte", args.changes_left):
                    continue
            options["turn_effects"].append(score.TurnEffect(
                op, Decimal(str(effect["value"])), roles=tuple(when.get("role_contains_any", ())),
                max_submitted=when.get("submitted_card_count", {}).get("lte"),
            ))
    for key in ("merge", "card_effects", "turn_effects"):
        options[key] = tuple(options[key])
    return options


def nonnegative(value):
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise argparse.ArgumentTypeError("请输入非负数字") from None
    if not number.is_finite() or number < 0:
        raise argparse.ArgumentTypeError("请输入有限的非负数字")
    return number


def position_bonus(value):
    position, sep, number = value.upper().partition("=")
    if not sep or len(position) != 1 or position not in score.POSITIONS:
        raise argparse.ArgumentTypeError("位置感性格式为 S=4")
    return position, nonnegative(number)


def number(value):
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def slots(values):
    return "、".join(map(str, values))


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="283 Stage 算分与出牌建议。手工录入，只读。")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--hand", help="从左到右录入牌。例 S7、!S7、S7+t20、S7+s4、S7x1.4、S7r、S7w、S7/8")
    source.add_argument("--preview", nargs=2, type=nonnegative, metavar=("技巧", "感性"),
                        help="用游戏结算面板显示的两项数值折算")
    parser.add_argument("--multiplier", type=nonnegative, default=Decimal(1), help="舞台所显示的属性倍率，课程为 1")
    parser.add_argument("--zone", action="store_true", help="估算使用本局唯一一次 Zone（消耗 200 精神值）的分数")
    parser.add_argument("--target", type=nonnegative, help="当前距离成功所需的分数")
    parser.add_argument("--great", type=nonnegative, help="当前距离大成功所需的分数")
    parser.add_argument("--confirms-left", type=int, help="整段剩余确定次数")
    parser.add_argument("--changes-left", type=int, help="整段剩余换牌次数")
    parser.add_argument("--max-cards", type=int, choices=range(1, 6), default=5, help="一次最多允许确定的张数")
    parser.add_argument("--require-five", action="store_true", help="舞台要求恰好提交 5 张才记分")
    parser.add_argument("--merge", choices=("SL", "ON"), action="append", default=[], help="合并的位置对，可重复")
    parser.add_argument("--technique", type=int, default=0, help="已确认对所有候选生效的固定技巧加值")
    parser.add_argument("--sense", type=nonnegative, default=Decimal(0), help="逐张计分前已经生效的固定感性加值")
    parser.add_argument("--number-technique", type=int, default=0, help="每张计分数字牌的技巧加值")
    parser.add_argument("--number-sense", type=nonnegative, default=Decimal(0), help="每张计分数字牌的感性加值")
    parser.add_argument("--position-sense", type=position_bonus, action="append", default=[],
                        help="每张计分牌的位置感性加值，可重复，如 S=4")
    parser.add_argument("--insight", action="append", default=[], metavar="心得",
                        help="心得的游戏原名，可按从左到右重复填写")
    args = parser.parse_args(argv)
    if args.multiplier <= 0:
        parser.error("请填写画面上大于零的倍率")
    if any(value is not None and value < 0 for value in
           (args.technique, args.number_technique, args.confirms_left, args.changes_left)):
        parser.error("技巧加值和剩余次数须为非负数")
    multiplier = args.multiplier * (Decimal("1.5") if args.zone else 1)
    factor = number(args.multiplier) + (" × 1.5" if args.zone else "")
    if args.zone:
        print("按使用 Zone 估算。请确认本局尚可使用且精神值足够")

    def goals(points):
        for title, target in (("成功", args.target), ("大成功", args.great)):
            if target is not None:
                print(f"{title}目标还差 {number(target - points)} pt" if target > points
                      else f"这组估分可达到{title}目标")

    if args.preview is not None:
        if args.insight:
            parser.error("--preview 使用游戏已经结算的数值。按手牌算心得请选择 --hand")
        technique, sense = args.preview
        points = technique * sense * multiplier
        print(f"面板折算 {number(technique)} × {number(sense)} × {factor} = {number(points)} pt")
        goals(points)
        return 0

    if args.confirms_left == 0:
        print("确定次数已用完")
        return 0
    try:
        hand = score.parse_hand(args.hand)
        options = insight_rule_options(args.insight, args)
        if args.require_five and options["confirm_max"] < 5:
            print("当前最多可选张数小于舞台所需的 5 张")
            return 0
        rules = score.Rules(confirm_min=5 if args.require_five else 1, technique=args.technique, sense=args.sense,
                            number_technique=args.number_technique, number_sense=args.number_sense,
                            position_sense=tuple(args.position_sense), stage_multiplier=multiplier, **options)
    except ValueError as error:
        parser.error(str(error))
    plays = score.best_plays(hand, rules)
    if not plays:
        print("当前手牌没有满足出牌张数要求的候选")
        return 0
    print("按已录入的手牌和心得估分。出牌前核对牌型、张数和当局效果")
    if any(card.wild for card in hand) and (rules.position_sense or any(effect.position for effect in rules.card_effects)):
        print("本次按万能牌可代位置组牌、位置加分不触发试算")
    if any(card.sense_multiplier != 1 for card in hand):
        print("感性乘算按录入牌序估算。精神扣减和游戏取整以画面为准")
    for play in plays:
        filler = f"（计分牌 {slots(play.scoring)}）" if play.scoring != play.selected else ""
        print(f"第 {slots(play.selected)} 张  {ROLE_NAMES[play.role]}{filler}  "
              f"{number(play.technique)} × {number(play.sense)} × {factor} = {number(play.points)} pt")
    goals(plays[0].points)
    wanted = next((target for target in (args.target, args.great) if target is not None and target > 0), None)
    if wanted is not None:
        if plays[0].points >= wanted:
            print("可先核对首选牌组再确定，保留换牌次数")
        else:
            if args.confirms_left:
                print(f"整段剩余 {args.confirms_left} 次确定，平均每次需 {number(wanted / args.confirms_left)} pt")
            if args.changes_left:
                for draw in score.flush_draws(hand, rules):
                    print(f"同花备选可保留第 {slots(draw)} 张，再考虑换其他牌")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
