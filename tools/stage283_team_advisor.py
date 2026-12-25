"""283 Stage 离线编队建议。读取本地持有列表，不改动游戏和用户配置。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.core import stage283_team as team
from agent.core.team_recommend import owned_from_snapshot
from tools.auto_team_propose import load_owned


def recommendations(owned, cards=None, manifest=None, *, p_card=None, observed=None, role_target="auto"):
    observed = observed or {}
    specialties = team.specialties_from_manifest(manifest) if manifest is not None else None
    result = {}
    for attr in ("auto", *team.ATTRIBUTES):
        proposal = team.prepare(owned, cards=cards, main_attr=attr, p_card=p_card, specialties=specialties,
                                role_target=role_target, skill_details=observed.get("skill_details"),
                                skill_tags=observed.get("skill_tags"), bonuses=observed.get("bonuses"))
        # Keep the four-axis CLI output compact; never expose a roster that failed final validation.
        if proposal["status"] == "ok":
            result[attr] = {key: value for key, value in proposal["team"].items() if key != "excluded"}
        else:
            result[attr] = {"status": "rejected", "p_card": None, "s_cards": [], "idols": [],
                            "main_attr": proposal["main_attr"], "attr_source": proposal["attr_source"],
                            "notes": proposal["notes"] + proposal["rule_problems"]}
        result[attr]["slots"] = {slot: {k: row[k] for k in ("id", "name", "idol")}
                                 for slot, row in proposal["slots"].items()}
    return result


def preview_payload(owned, *, main_attr="auto", unit_slot=1, role_target="auto", p_card=None, observed=None,
                    req_id=None, cards=None, manifest_path=None, pick=None, lock=(), exclude=()):
    observed = observed or {}
    res = team.prepare(
        owned,
        main_attr=main_attr,
        unit_slot=unit_slot,
        role_target=role_target,
        p_card=p_card,
        skill_tags=observed.get("skill_tags"),
        skill_details=observed.get("skill_details"),
        bonuses=observed.get("bonuses"),
        cards=cards,
        manifest_path=manifest_path,
        pick=pick,
        lock=lock,
        exclude=exclude,
        extras=True,
    )
    if req_id is not None:
        res["req_id"] = req_id
    return res


def card_ids(text):
    ids = [part for part in text.split(",") if part]
    if not all(len(cid) == 10 and cid.isascii() and cid.isdigit() and cid[0] in "12" for cid in ids):
        raise argparse.ArgumentTypeError("卡号无效")
    return ids


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--owned", type=Path, help="UI 配置或持有卡牌 JSON")
    source.add_argument("--owned-stdin", action="store_true", help="从标准输入读取持有卡牌 JSON")
    source.add_argument("--owned-snapshot", type=Path, help="本地持有快照目录")
    parser.add_argument("--p-card", help="固定 P 卡 ID")
    parser.add_argument("--observed", type=Path, help="按卡号记录的实测补正 bonuses、标签 skill_tags 与条件 skill_details")
    parser.add_argument("--preview", action="store_true", help="输出统一预览 JSON（用于宿主/UI）")
    parser.add_argument("--stat", default="auto", choices=("auto", *team.ATTRIBUTES), help="主属性")
    parser.add_argument("--slot", type=int, default=1, help="目标编队 1-10")
    parser.add_argument("--role-target", default="auto", choices=("auto", "flush", "full_house", "straight"),
                        help="目标牌型")
    parser.add_argument("--pick", type=card_ids, default=None, help="所选编队：P 和 4 张 S 卡的卡号，用逗号分隔")
    parser.add_argument("--lock", type=card_ids, default=[], help="必须编入的卡号，用逗号分隔")
    parser.add_argument("--exclude", type=card_ids, default=[], help="不编入的卡号，用逗号分隔")
    parser.add_argument("--req-id", type=str, default=None, help="异步请求序号（原样回传）")
    args = parser.parse_args(argv)
    try:
        if args.owned_stdin:
            owned = json.load(sys.stdin)
            if not isinstance(owned, dict):
                raise ValueError("持有卡牌格式错误")
        else:
            owned = load_owned(args.owned) if args.owned else owned_from_snapshot(args.owned_snapshot)
        observed = json.loads(args.observed.read_text(encoding="utf-8")) if args.observed else None
        if args.preview:
            if not (1 <= args.slot <= 10):
                raise ValueError("slot 必须是 1-10")
            result = preview_payload(
                owned,
                main_attr=args.stat,
                unit_slot=args.slot,
                role_target=args.role_target,
                p_card=args.p_card,
                observed=observed,
                pick=args.pick,
                lock=args.lock,
                exclude=args.exclude,
            )
            if args.req_id is not None:
                result["req_id"] = int(args.req_id) if args.req_id.isdigit() else args.req_id
            print(json.dumps(result, ensure_ascii=False))
            return 0
        result = recommendations(owned, p_card=args.p_card, observed=observed, role_target=args.role_target)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        if args.preview:
            payload = {"status": "rejected", "reason": str(exc), "model_version": team.MODEL_VERSION}
            if args.req_id is not None:
                payload["req_id"] = int(args.req_id) if args.req_id.isdigit() else args.req_id
            print(json.dumps(payload, ensure_ascii=False))
            return 0
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["auto"]["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
