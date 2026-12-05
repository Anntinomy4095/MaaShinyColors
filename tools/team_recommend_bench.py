#!/usr/bin/env python3
"""Offline W.I.N.G. recommender benchmark. Every simulated card uses local catalog data.

Point --data-root at the main checkout's dev_assets/private directory when the
worktree has no library. Simulated allocations never touch the actual profile.
The report contains counts and scores, with no IDs from the real profile.
"""
from __future__ import annotations

import argparse
import itertools
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.core import team_recommend as tr  # noqa: E402
from agent.core.card_data_merge import with_owned_level  # noqa: E402
from agent.core.card_id_map import CardIdMap  # noqa: E402
from agent.core.card_stats import resolve_level_caps  # noqa: E402
from agent.core.true_end.growth import GrowthConfig, estimate_team_growth  # noqa: E402
from agent.core.true_end.models import CardData, Ownership, extract_card_features, load_inventory  # noqa: E402
from agent.core.true_end.optimizer import SearchConfig, TeamCandidate, evaluate_team, find_best_teams  # noqa: E402
from agent.core.true_end.skill_identity import with_live_skill_names  # noqa: E402
from agent.core.wing_sp_catalog import _local_texts  # noqa: E402
from tools.auto_team_propose import load_owned  # noqa: E402

GUEST_CASE = ("2040910020", "2040910090", "2048040010")  # Cake Break, summer Hazuki, Actors Akane
DA_CASE = ("2030070020", "2040210130", "2040160090", "2040080180", "2050200010")
MODERN_CASE = (*GUEST_CASE, *DA_CASE, "2040280100", "2050150010")
CASE_NAMES = ("real", "sim-tiny", "sim-guest", "sim-modern", "sim-deep")
STRATEGIES = ("VO", "DA", "VI")


@dataclass(frozen=True)
class Box:
    name: str
    owned: dict
    strategies: tuple[str, ...] = STRATEGIES
    expected_guest_only: tuple[str, ...] = ()


def guest_only(card_id: str) -> bool:
    """Independent assertions for the two confirmed guest-only identities."""
    return len(card_id) == 10 and card_id.isdigit() and card_id[3:6] in {"091", "804"}


def support_row(card: dict, breaks: tuple[int, ...]) -> tuple[dict, Ownership] | None:
    """Choose a verified or derivable stat row under the simulated rank cap."""
    card_id = card["card_id"]
    caps, _ = resolve_level_caps(card)
    for limit in breaks:
        level = caps.get(limit)
        if level is None:
            continue
        raw = card if str(level) in card.get("levels", {}) else with_owned_level(card, level, limit)
        try:
            own = Ownership(card_id, limit, level)
            feature = extract_card_features(CardData.from_dict(raw), own)
        except (ValueError, TypeError, KeyError):
            continue
        if feature.ready_as_guest and (feature.ready or guest_only(card_id)):
            return raw, own
    return None


def simulation_boxes(library: dict, held: set[str], names: set[str]) -> list[Box]:
    """Fixed examples plus a deep, reproducible library draw biased toward unowned cards."""
    cards = sorted(library.values(), key=lambda c: (c["card_id"] in held, c["card_id"]))
    ps = [c for c in cards if c["kind"] == "P" and c.get("te_eligible") is True and c["card_id"].isdigit()]
    if not ps and names:
        raise ValueError("模拟编队需要至少一张有 True End 资格证据的 P 卡")
    support_cards = sorted(
        (c for c in cards if c["kind"] == "S" and c["card_id"].isdigit()),
        key=lambda c: (c["card_id"] in held, len(c.get("levels", {})) < 2, c["card_id"]),
    )
    rows: dict[str, Ownership] = {}

    def supports(seeds: tuple[str, ...], count: int, p: dict | None = None, active_only: bool = False) -> list[str]:
        picked = []
        reserved = [library[key] for key in seeds if key in library]
        for raw in itertools.chain(reserved, support_cards):
            key = raw["card_id"]
            if key in picked or (p is not None and raw["idol"] == p["idol"]) or (active_only and guest_only(key)):
                continue
            if key not in rows:
                # Exercise lower actual caps where library data allows it; reserve illustrative modern cards at full power.
                order = (4,) if key in MODERN_CASE and key != DA_CASE[0] else (
                    (0, 2, 4), (2, 4, 0), (4, 0, 2)
                )[int(key[-4:-1]) % 3]
                result = support_row(raw, order)
                if result is None:
                    continue
                _, rows[key] = result
            # Keep more than one version of an idol in the deep box, but make the small cases feasible.
            if count <= 8 and key not in seeds and any(library[x]["idol"] == raw["idol"] for x in picked):
                continue
            picked.append(key)
            if len(picked) == count:
                return picked
        raise ValueError(f"本地卡库无法构成 {count} 张有效 S 卡的模拟编队")

    def box(name: str, p_rows: list[dict], selected: list[str], strategies=STRATEGIES, *, guests=()) -> Box:
        p_keys = [p["card_id"] for p in p_rows]
        details = {key: {"level": 1, "limit_break": i % 5} for i, key in enumerate(p_keys)}
        details.update({key: {"level": rows[key].level, "limit_break": rows[key].limit_break} for key in selected})
        return Box(name, {"p": p_keys, "s": selected, "details": details}, strategies, guests)

    boxes = []
    if "sim-tiny" in names:
        boxes.append(box("sim-tiny", ps[:1], supports(DA_CASE, 6, ps[0])))
    if "sim-guest" in names:
        active = supports(DA_CASE, 4, ps[0], active_only=True)
        guests = supports(GUEST_CASE, 3, ps[0])
        boxes.append(box("sim-guest", ps[:1], active + guests, ("DA",), guests=GUEST_CASE))
    if "sim-modern" in names:
        boxes.append(box("sim-modern", ps[:8], supports(MODERN_CASE, 24)))
    if "sim-deep" in names:
        boxes.append(box("sim-deep", ps[:24], supports(MODERN_CASE, 120)))
    return boxes


def prepare(box: Box, library: dict, id_map: CardIdMap, raw_root: Path):
    coverage, ownership, _ = tr._card_coverage(box.owned, tr.clean_details(box.owned), library, id_map)
    derived, _ = tr.with_owned_rows(library, ownership)
    raw = _local_texts(set(ownership), root=raw_root)
    cards = {}
    features, retained = {}, []
    unknown_te = 0
    for key, row in ownership.items():
        source = derived[key]
        if source["kind"] == "P" and source.get("te_eligible") is None:
            # Match the current automatic P search assumption. Simulated cases choose known eligible P cards.
            source = {**source, "te_eligible": True}
            unknown_te += 1
        try:
            card = with_live_skill_names(CardData.from_dict(source), raw.get(key, {}))
            feature = extract_card_features(card, Ownership(key, row["limit_break"], row["level"]))
        except (ValueError, TypeError, KeyError):
            continue
        cards[key], features[key] = card, feature
        retained.append({k: row[k] for k in ("card_id", "level", "limit_break")})
    inventory = load_inventory(retained)
    keys = {key: row["wiki_id"] for key, row in ownership.items()}
    p_cards = tuple(key for key, card in cards.items() if card.kind == "P" and features[key].ready)
    return cards, inventory, features, p_cards, keys, unknown_te, len(coverage)


def valid_team(ids: tuple[str, ...], features: dict, keys: dict) -> bool:
    if len(ids) != 6 or len(set(ids)) != 6 or not all(k in features for k in ids):
        return False
    p, *active, guest = (features[k] for k in ids)
    idol_numbers = {keys[k][3:6] for k in ids}
    return (p.card.kind == "P" and p.ready and len(idol_numbers) == 6
            and all(s.card.kind == "S" and s.ready and not guest_only(keys[s.card.card_id]) for s in active)
            and guest.ready_as_guest)


def evaluate(ids, strategy, features, growth, config) -> float:
    p, *active, guest = (features[k] for k in ids)
    projection = estimate_team_growth(p, tuple(active), guest, strategy, growth)
    candidate = TeamCandidate(p, tuple(active), guest, strategy, projection)
    return evaluate_team(candidate, (), config, trials=config.screening_trials)["rating"]


def order(rec: dict) -> tuple[str, ...]:
    return (rec["p_card"], *rec["active"], rec["guest"])


def fingerprint(rec: dict) -> tuple:
    return order(rec), rec["team_strategy"], rec.get("goal_score"), rec.get("ProxyTERating")


def exhaustive(features, keys, p_cards, growth, config, recommendation) -> dict:
    """Enumerate complete legal slot assignments and compare against the existing slow evaluator."""
    supports = tuple(k for k, f in features.items() if f.ready_as_guest)
    if len(supports) > 8:
        raise ValueError("穷举仅用于 8 张 S 卡以内的测试")
    start = perf_counter()
    score, evaluated = 0., 0
    for p, guest in itertools.product(p_cards, supports):
        for active in itertools.combinations((k for k in supports if k != guest), 4):
            ids = (p, *active, guest)
            if not valid_team(ids, features, keys):
                continue
            for strategy in config.strategies:
                score = max(score, evaluate(ids, strategy, features, growth, config))
                evaluated += 1
    chosen = evaluate(order(recommendation), recommendation["team_strategy"], features, growth, config)
    return {"evaluated": evaluated, "best": round(score, 4), "chosen": round(chosen, 4),
            "relative_gap": round((score - chosen) / score, 6) if score else None,
            "seconds": round(perf_counter() - start, 4)}


def benchmark(box, library, id_map, raw_root, held, growth, args) -> dict:
    from agent.core.true_end.team_v2 import search

    start = perf_counter()
    cards, inventory, features, p_cards, keys, unknown_te, count = prepare(box, library, id_map, raw_root)
    prep = perf_counter() - start
    config = SearchConfig.from_dict({**tr.UI_SEARCH, "strategies": box.strategies})
    legacy_allowed = args.goal == "true_end"
    timings, results = [], []
    for _ in range(args.repeat):
        start = perf_counter()
        result = search(cards, inventory, p_cards, growth=growth, config=config, exact_limit=args.exact_limit, goal=args.goal,
                        explain=args.explain)
        timings.append(perf_counter() - start)
        results.append(result)
    final = results[-1]
    rec = final.get("recommendation")
    valid = bool(rec) and valid_team(order(rec), features, keys)
    precise = ({f.card.card_id for f in features.values() if f.ready_as_guest}
               | set(p_cards))
    public_seed = set(MODERN_CASE) & set(box.owned["s"])
    search_metrics = {k: v for k, v in (final.get("search") or {}).items() if type(v) in (int, float, bool)}
    proxy_metrics = {k: v for k, v in ((rec or {}).get("proxy") or {}).items() if type(v) in (int, float)}
    report = {"case": box.name, "p_cards": len(box.owned["p"]), "s_cards": len(box.owned["s"]),
              "coverage_rows": count, "usable_p": len(p_cards), "usable_s": len(precise) - len(p_cards),
              "unknown_te_assumed": unknown_te, "prepare_seconds": round(prep, 4),
              "engine_seconds": [round(s, 4) for s in timings], "engine_median_seconds": round(median(timings), 4),
              "status": final.get("status"), "valid": valid,
              "deterministic": valid and all(r.get("recommendation") and fingerprint(r["recommendation"]) == fingerprint(rec)
                                             for r in results),
              "search": search_metrics, "rating": (rec or {}).get("ProxyTERating"),
              "strategy": (rec or {}).get("team_strategy"), "goal_score": (rec or {}).get("goal_score"),
              "proxy": proxy_metrics}
    explanation = final.get("explanation")
    if explanation:
        # Anonymised: measures and counts only; card names and texts need --show-team.
        report["explain"] = {
            "reasons": [{k: r.get(k) for k in ("kind", "synergy", "slot", "metric", "delta", "unit", "week", "score_delta")
                         if r.get(k) is not None} for r in explanation["reasons"]],
            "risk": {k: explanation["risk"][k] for k in ("kind", "metric", "value")} if explanation["risk"] else None,
            "alternatives": [{"swapped": len(a["swap"]["out"]), "score_delta": a["score_delta"], "rating": a.get("rating"),
                              "gains": a["gains"], "losses": a["losses"]} for a in explanation["alternatives"]],
            "data_gap_cards": len(explanation["data_gaps"]),
            "learn_plan_targets": sum(x["target"] for x in explanation["learn_plan"]),
            "counterfactual_evaluations": explanation["counterfactual_evaluations"]}
        if args.show_team:
            report["explain"]["text_zh"] = ([r["text_zh"] for r in explanation["reasons"]]
                                            + [a["text_zh"] for a in explanation["alternatives"]]
                                            + ([explanation["risk"]["text_zh"]] if explanation["risk"] else []))
    if args.show_team and valid:
        report["team"] = [{"slot": slot, "card": features[k].card.name}
                          for slot, k in zip(("P", "S1", "S2", "S3", "S4", "Guest"), order(rec))]
    if box.name != "real":
        report["simulated"] = {"eligible_unowned": sum(keys[k] not in held for k in precise),
                               "picked_unowned": sum(keys[k] not in held for k in order(rec)) if valid else 0,
                               "usable_public_cases": sorted(public_seed & {keys[k] for k in precise}),
                               "selected_public_cases": sorted(public_seed & {keys[k] for k in order(rec)}) if valid else [],
                               "lower_lb_s": sum(v["limit_break"] < 4 for k, v in box.owned["details"].items() if k in box.owned["s"])}
    if box.expected_guest_only:
        report["guest_only_test_passed"] = valid and keys[rec["guest"]] in box.expected_guest_only
    if valid and legacy_allowed and box.name in ("sim-tiny", "sim-guest"):
        report["exhaustive_reference"] = exhaustive(features, keys, p_cards, growth, config, rec)
    if args.legacy and legacy_allowed and p_cards:
        # Compare the same P, strategies, feature set, and no disk/result cache for either engine.
        p = rec["p_card"] if valid else p_cards[0]
        start = perf_counter()
        legacy = find_best_teams(cards, inventory, p, growth=growth, config=config)
        previous_seconds = perf_counter() - start
        old = legacy.get("recommendation")
        start = perf_counter()
        fixed = search(cards, inventory, (p,), growth=growth, config=config, exact_limit=args.exact_limit)
        current_seconds = perf_counter() - start
        fixed_rec = fixed.get("recommendation")
        report["fixed_p_comparison"] = {
            "legacy_seconds": round(previous_seconds, 4), "legacy_status": legacy.get("status"),
            "legacy_valid": bool(old) and valid_team(order(old), features, keys),
            "legacy_rating": old.get("ProxyTERating") if old else None,
            "v2_seconds": round(current_seconds, 4), "v2_status": fixed.get("status"),
            "v2_valid": bool(fixed_rec) and valid_team(order(fixed_rec), features, keys),
            "v2_rating": fixed_rec.get("ProxyTERating") if fixed_rec else None,
            "search_speedup": round(previous_seconds / current_seconds, 2) if current_seconds else None,
        }
    return report


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="离线比较真实卡库和模拟卡库的编队推荐")
    parser.add_argument("--data-root", type=Path, default=ROOT / "dev_assets/private")
    parser.add_argument("--case", action="append", choices=CASE_NAMES)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--exact-limit", type=int, default=12)
    parser.add_argument("--goal", default="true_end", choices=("true_end", "fans", "win"))
    parser.add_argument("--legacy", action="store_true", help="用同一张 P 卡另外比较两代引擎的搜索耗时")
    parser.add_argument("--show-team", action="store_true", help="仅供本机查看，输出推荐队的卡名")
    parser.add_argument("--explain", action="store_true", help="同时生成反事实理由、备选、资料缺口和学习计划，并计时")
    args = parser.parse_args()
    if args.repeat < 1 or not 1 <= args.exact_limit <= 48:
        parser.error("--repeat 必须大于 0，--exact-limit 需在 1 至 48 之间")
    names = set(args.case or CASE_NAMES)
    start = perf_counter()
    data = args.data_root.resolve()
    raw_root = data / "shinycolorsdb"
    true_end = data / "true_end"
    profile = data / "ui/profile.json"
    if not profile.is_file():
        parser.error("--data-root 缺少 ui/profile.json，无法区分真实未持有卡")
    owned = load_owned(profile)
    held = set(owned["p"]) | set(owned["s"])
    owned, _ = tr.with_recognised_levels(owned, data.parent.parent / "ui/game-assets/owned-levels.js")
    id_map = CardIdMap.load(true_end / "card_id_map.json")
    library = tr.load_library(raw_root, (true_end / "cards.json", true_end / "verified-cache-cards.json"), id_map)["cards"]
    growth = GrowthConfig.from_dict(tr.load_settings(true_end / "ui-recommender.json").get("growth", {}))
    boxes = ([Box("real", owned)] if "real" in names else []) + simulation_boxes(library, held, names - {"real"})
    print(json.dumps({"goal": args.goal, "library_cards": len(library), "load_and_build_seconds": round(perf_counter() - start, 4)}), flush=True)
    reports = []
    for box in boxes:
        report = benchmark(box, library, id_map, raw_root, held, growth, args)
        reports.append(report)
        print(json.dumps(report, ensure_ascii=False, sort_keys=True), flush=True)
    return int(not all(r["valid"] and r["deterministic"] and r.get("guest_only_test_passed", True) for r in reports))


if __name__ == "__main__":
    raise SystemExit(main())
