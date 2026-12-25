#!/usr/bin/env python3
"""Offline 自动编队 proposal: ``produce_config.auto_team_plan`` over 「持有卡牌」 — the True End recommender
(``agent/core/team_recommend.py``; needs the private card database, ``card_id_map.json`` and per-card Lv/凸 in
``prefs.owned_cards.details``), falling back to ``wing_team.select_team`` with a stated ``fallback_reason``.

Reads only local files: the owned-card list (a UI profile JSON with ``prefs.owned_cards`` or a plain
``{"p": [...], "s": [...]}`` file) and optional per-card features (``--features``: ``{card_id: {level, te_flag,
live_skill_attr, ...}}``; plus rarity from the local wiki manifest ``ui/game-assets/manifest.json`` when present).
Unknown features stay unknown: with ids only, the fallback ``select_team`` rejects (levels / TE flags unread) and nothing is
proposed. Writes ``ui/game-assets/team-proposal.js`` (gitignored, CSP-safe ES module) that the Produce team field
shows in 自动编队 mode; the run stays refused (``team_needs_confirmation``) until the user accepts the proposal into the
slots in the UI. No device, no input, no network.

    python tools/auto_team_propose.py --owned PROFILE_OR_OWNED.json [--features FEATURES.json] [--primary Vo] [--dry-run]
    python tools/auto_team_propose.py --owned-snapshot dev_assets/private/shinycolorsdb/snapshot-20261006-owned         [--assume-lb4-cap] [--assume-p-te]

Card library: the whole local library (``team_recommend.load_library``: every ShinyColorsDB snapshot's
converted / merged cards, newest manifest first, plus the reviewed Wiki cards) and every owned ID. The output lists each
owned card's missing data per role (``card_gaps``: unknown vs unresolved). ``--assume-lb4-cap`` / ``--assume-p-te``
fill unknown Lv/凸 or P TE eligibility with an explicit, labelled assumption; both are off by default.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.core import produce_config as pc  # noqa: E402

OUT_FILE = ROOT / "ui" / "game-assets" / "team-proposal.js"
MANIFEST = ROOT / "ui" / "game-assets" / "manifest.json"


def load_owned(path: Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("prefs"), dict):
        data = data["prefs"].get("owned_cards") or {}
    if not isinstance(data, dict):
        raise ValueError("持有卡牌文件格式错误")
    owned = {"p": list(data.get("p") or []), "s": list(data.get("s") or [])}
    if isinstance(data.get("details"), dict):
        owned["details"] = data["details"]   # per-card Lv/凸; validated by team_recommend.clean_details
    return owned


def profile_goal(path: Path) -> str:
    """The W.I.N.G. 培养目标 of a UI profile (AutoProduce 「Produce目标」): "fans" for 「只过季门槛」, else "true_end"."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    for task in (data.get("tasks") if isinstance(data, dict) else None) or ():
        if isinstance(task, dict) and task.get("name") == "AutoProduce":
            return "fans" if (task.get("option") or {}).get("Produce目标") in ("只过季门槛", "粉丝") else "true_end"
    return "true_end"


def profile_request(path: Path) -> tuple[str, str, str] | None:
    """(P card, 主属性, goal) of the W.I.N.G. page's request for this profile, or None without a P card."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    for task in (data.get("tasks") if isinstance(data, dict) else None) or ():
        if isinstance(task, dict) and task.get("name") == "AutoProduce":
            option = task.get("option") or {}
            p_card, primary = str(option.get("ProduceP卡") or ""), option.get("Produce主属性")
            if len(p_card) == 10 and p_card.isdigit() and p_card[0] == "1":
                return p_card, primary if primary in pc.PRIMARY_STATS else "auto", profile_goal(path)
    return None


def halo_team(owned: dict, p_card: str | None, index=None, lock=(), exclude=(), recognised: bool = False) -> dict | None:
    """The say "Halo" team of the same P card (agent/core/halo_team.py): {proposal, card_tags} or None."""
    if not p_card:
        return None
    from agent.core import halo_team as ht
    from agent.core import team_recommend as tr
    if recognised:
        owned, _ = tr.with_recognised_levels(owned)
    cards = (index.prepare()["library"] if index is not None else tr.load_library())["cards"]
    return ht.choose(owned, cards, p_card, lock=lock, exclude=exclude)


def load_features(path: Path | None, manifest: Path | None = MANIFEST) -> dict:
    features: dict = {}
    if manifest is not None and Path(manifest).is_file():
        doc = json.loads(Path(manifest).read_text(encoding="utf-8"))
        for row in (doc.get("cards") or []) + (doc.get("p_cards") or []):
            if isinstance(row, dict) and isinstance(row.get("id"), str) and row.get("rarity") in ("UR", "SSR", "SR", "R"):
                features.setdefault(row["id"], {})["rarity"] = row["rarity"]
    if path is not None:
        extra = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(extra, dict):
            raise ValueError("--features 必须是 {card_id: {...}}")
        for card, value in extra.items():
            if isinstance(value, dict):
                features.setdefault(card, {}).update(value)
    return features


def _delta_text(delta: dict, sp: float, sign: int) -> str:
    parts = [f"{k} {v:+.0f}" for k, v in (delta or {}).items() if sign * v >= 1]
    if sign * (sp or 0) >= 1:
        parts.append(f"SP {sp:+.0f}")
    return "、".join(parts)[:60]


def alternatives(candidates: list, main: dict | None) -> list:
    """「其他推荐」 for the UI (cleanAlternatives): the recommender's other teams (different card sets, 2026-10-14) with a
    short label, the projected gain / loss against the main team and the per-card tags."""
    out = []
    if not main:
        return out
    base = set(main.get("s_cards") or ()) | {main.get("guest")}
    for c in candidates[1:3]:
        team = {"p_card": c.get("p_card"), "s_cards": list(c.get("starters") or ()), "guest": c.get("guest")}
        if len(team["s_cards"]) != 4 or not team["guest"]:
            continue
        added = [k for k in (*team["s_cards"], team["guest"]) if k not in base]
        guest_only = set(team["s_cards"]) == set(main.get("s_cards") or ()) and team["guest"] != main.get("guest")
        t = c.get("tradeoffs") or {}
        out.append({"id": c.get("id"), "label": "换 Guest" if guest_only else f"换 {len(added) or 1} 张 S 卡",
                    "feature": _delta_text(t.get("stat_delta"), t.get("sp_delta"), 1),
                    "tradeoff": _delta_text(t.get("stat_delta"), t.get("sp_delta"), -1),
                    "primary": c.get("primary"), "rating": c.get("rating"), "proposal": team,
                    "card_tags": c.get("card_tags") or {}, "style": c.get("style")})
    return out


def v2_alternatives(v2: dict, candidates: list, main: dict | None, primary: str | None) -> list:
    """「其他推荐」 from the v2 engine: the old UI fields (id / label / feature / tradeoff / proposal ...) plus the
    structured ``swap`` / ``score_delta`` / ``gains`` / ``losses`` / ``text_zh``."""
    out = []
    if not main:
        return out
    for alt in v2.get("alternatives") or ():
        team = {"p_card": alt["team"]["p_card"], "s_cards": list(alt["team"]["active"]), "guest": alt["team"]["guest"]}
        guest_only = alt["swap"]["out"] == [main.get("guest")]
        # text_zh = "A → B · 得分 ±x · <gain> · <loss>" (team_v2_explain); the old UI shows gain / loss separately.
        clauses = alt.get("text_zh", "").split(" · ")
        gained = len(alt.get("gains") or ())
        out.append({**alt, "label": "换 Guest" if guest_only else f"换 {len(alt['swap']['in'])} 张 S 卡",
                    "feature": "、".join(clauses[2:2 + gained])[:60],
                    "tradeoff": "、".join(clauses[2 + gained:])[:60],
                    "primary": primary, "rating": alt.get("rating"), "proposal": team,
                    "reasons": [alt.get("text_zh", "")[:120]], "card_tags": {}, "style": None})
    return out


def owned_fingerprint(owned: dict) -> str:
    """Short dual FNV-1a digest matching ``ui/components/team-proposal.js:ownedFingerprint``."""
    details = owned.get("details") or {}
    parts = (
        sorted(owned.get("p") or [])
        + ["|"]
        + sorted(owned.get("s") or [])
        + ["|"]
        + [
            f"{cid}:{'' if details[cid].get('level') is None else details[cid]['level']}:"
            f"{'' if details[cid].get('limit_break') is None else details[cid]['limit_break']}"
            for cid in sorted(details)
        ]
    )
    a, b = 0x811C9DC5, 0x9E3779B9
    for ch in ",".join(parts):
        code = ord(ch)
        a = ((a ^ code) * 0x01000193) & 0xFFFFFFFF
        b = ((b ^ code) * 0x5BD1E995) & 0xFFFFFFFF
    return f"{a:08x}{b:08x}"


def propose(owned: dict, features: dict, primary: str, recommender: dict | None = None, p_card: str | None = None,
            engine: str = "v2", lock: list | tuple = (), exclude: list | tuple = (), goal: str = "true_end") -> dict:
    """``p_card`` = a P card id (only its teams), "auto" (推荐编队: Maa picks the P card) or None (legacy: best of the
    first owned P cards). ``primary`` = Vo / Da / Vi, or "auto" (the Vo / Da / Vi teams are compared).
    ``lock`` / ``exclude`` (2026-12-05 锁定 / 排除, wiki ids): v2 engine constraints; an illegal lock gives
    ``constraint_error`` {code, cards} and no proposal."""
    team = {"mode": "auto", "primary_stat": primary, **({"p_card": p_card} if p_card else {})}
    if lock or exclude:
        engine = "v2"
        recommender = {**(recommender or {}), "lock": list(lock), "exclude": list(exclude)}
    if engine != "old":
        recommender = {**(recommender or {}), "engine": engine, **({"goal": goal} if goal != "true_end" else {})}
    index = (recommender or {}).get("index")
    plan = pc.auto_team_plan(team, owned, features=features, recommender=recommender)
    if owned.get("source"):
        plan.setdefault("notes", []).insert(0, f"持有卡来源：{owned['source']}")
    digest = hashlib.sha256(json.dumps(owned, sort_keys=True).encode()).hexdigest()[:16]
    counts: dict = {}
    for value in (plan.get("coverage") or {}).values():
        key = value.split(":", 1)[0]
        counts[key] = counts.get(key, 0) + 1
    v2 = plan.get("v2")
    extra = {}
    if v2:
        # 推荐引擎 v2: structured reasons, one risk, trade-off alternatives, data gaps, the learn plan for
        # the in-run SP planner (wing_sp params["learn_plan"]) and per-stage timing. Old fields stay for older UIs.
        extra = {"version": 2, "reasons_v2": v2.get("reasons") or [], "roles": v2.get("roles") or [],
                 "risk": v2.get("risk"),
                 "data_gaps": v2.get("data_gaps") or [], "learn_plan": v2.get("learn_plan") or [],
                 "measures": v2.get("measures") or {}, "timing": v2.get("timing") or {},
                 "cores": v2.get("cores") or {}, "estimated_cards": v2.get("estimated_cards") or [],
                 "alternatives": v2_alternatives(v2, plan.get("candidates") or [], plan.get("proposal"),
                                                 plan.get("primary", primary))}
    if p_card not in (None, "auto") and plan.get("proposal"):
        assumed = ((recommender or {}).get("assume") or {}).get("recognised_levels") is True
        halo = halo_team(owned, plan["proposal"].get("p_card"), index, lock, exclude, assumed)
        extra["halo"] = halo                                # None: no legal team, the W.I.N.G. one is used
    return {"version": 1, "generated_by": "tools/auto_team_propose.py",
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "owned_digest": digest,
            "owned_fingerprint": owned_fingerprint(owned),
            "requested_p_card": p_card or None, "requested_primary": primary, "requested_goal": goal,
            # the attributes this result searched; a v2 「自动」 result without all three is out of date (UI)
            "compared_primaries": list(pc.PRIMARY_STATS) if v2 and primary == "auto" else [],
            "primary": plan.get("primary", primary), "status": plan.get("status"), "reason": plan["reason"],
            "confidence": plan.get("confidence"), "reasons": plan.get("reasons", []), "proposal": plan.get("proposal"),
            "engine": plan.get("engine"), "fallback_reason": plan.get("fallback_reason"),
            "recommender": plan.get("recommender"), "coverage_counts": counts,
            "candidates": plan.get("candidates", []),
            "candidate_id": (plan.get("candidates") or [{}])[0].get("id"),
            "card_tags": (plan.get("candidates") or [{}])[0].get("card_tags") or {},
            "style": (plan.get("candidates") or [{}])[0].get("style"),
            "alternatives": alternatives(plan.get("candidates") or [], plan.get("proposal")),
            "training_hints": plan.get("training_hints", []),
            "needs_parsing": plan.get("needs_parsing", []), "notes": plan.get("notes", []),
            "card_gaps": plan.get("card_gaps", []), "gap_counts": plan.get("gap_counts", {}),
            "library": plan.get("library"), "assume": plan.get("assume", {}),
            # the owned list this proposal was computed from (may differ from the UI profile, e.g. --owned-snapshot)
            "owned_counts": {"p": len(owned.get("p") or []), "s": len(owned.get("s") or []),
                             "details": len(owned.get("details") or {})},
            "owned_source": str(owned.get("source") or "profile")[:120],
            "rejected_cards": plan.get("rejected_cards") or {}, "coverage": plan.get("coverage") or {},
            "summary": plan.get("recommender"), "lock": list(lock), "exclude": list(exclude),
            # proven top teams of the fast score (exact branch-and-bound) for this P; false for the quick / cores search
            "optimal": bool(((plan.get("recommender") or {}).get("search") or {}).get("optimal")),
            **({"constraint_error": plan["constraint_error"]} if plan.get("constraint_error") else {}), **extra}


def print_progress(done: int, total: int, stage: str | None = None) -> None:
    """One stdout line per recommender step; UiTeamPropose reads it into status.update.team_propose.progress. ``stage``:
    the compared P card's wiki id or "hints" (练级提示); anything else is left out."""
    line = {"progress": [done, total]}
    if isinstance(stage, str) and (stage == "hints" or (len(stage) == 10 and stage.isdigit() and stage[0] == "1")):
        line["stage"] = stage
    print(json.dumps(line), flush=True)


def open_cache(index, owned: dict, assume: dict):
    """The precompute cache (agent/core/team_cache.py) for this library / owned list, or None when unusable."""
    try:
        from agent.core.team_cache import TeamCache, fingerprint
        from agent.core.team_index import PreparedIndex
        return TeamCache(fingerprint((index or PreparedIndex()).key(), owned, assume))
    except (OSError, ValueError):
        return None


def read_cache(cache, args) -> dict | None:
    """Reuse a check for the same fixed P. Automatic P uses the prepared S cores across the Box."""
    import time as _time
    from agent.core.team_cache import satisfies
    started = _time.perf_counter()
    hit = cache.read(args.p_card, args.primary, args.goal) if args.p_card not in (None, "auto") else None
    if hit is not None and args.requested_p_card == "auto" and args.p_card != "auto":
        hit = None                                   # a refinement of 推荐编队 always computes
    if hit is None or not satisfies(hit, args.lock, args.exclude) or args.quick or args.exhaustive:
        return None
    # The UI can adopt any alternative, so a matching main team alone cannot satisfy the request.
    if (args.lock or args.exclude) and any(not satisfies(alt, args.lock, args.exclude)
                                           for alt in (*(hit.get("alternatives") or ()), hit.get("halo") or hit)):
        return None
    return {**hit, "requested_p_card": args.p_card, "requested_primary": args.primary,
            "lock": list(args.lock), "exclude": list(args.exclude),
            "cache": {"hit": True, "fingerprint": cache.fp, "read_ms": round((_time.perf_counter() - started) * 1000, 1)},
            "timing": {**(hit.get("timing") or {}), "cache_read_ms": round((_time.perf_counter() - started) * 1000, 1)}}


def store_result(cache, p_card: str | None, primary: str, goal: str, result: dict) -> bool:
    """Keep a usable team of a fixed P for the next request. It goes stale with the cache fingerprint:
    owned cards, Lv/凸, library, settings or model version."""
    if p_card in (None, "auto") or result.get("engine") != "team_v2" or not result.get("proposal"):
        return False
    try:
        cache.write(p_card, primary, result, goal)
    except OSError:
        return False                                 # the result itself is still shown
    return True


def card_list(text: str) -> list[str]:
    """--lock / --exclude: comma-separated 10-digit card ids (at most 12)."""
    ids = [c for c in (text or "").split(",") if c]
    if len(ids) > 12 or any(len(c) != 10 or not c.isdigit() or c[0] not in "12" for c in ids):
        raise argparse.ArgumentTypeError("卡 ID 列表无效")
    return list(dict.fromkeys(ids))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="自动编队提案（离线，只写本地 UI 文件，不授权运行）")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--owned", type=Path, help="UI profile (prefs.owned_cards) or {p, s, details}")
    source.add_argument("--owned-snapshot", type=Path,
                        help="ShinyColorsDB snapshot folder whose manifest lists the owned IDs (e.g. *-owned)")
    parser.add_argument("--assume-lb4-cap", action="store_true",
                        help="unknown Lv/凸 -> 4 凸 + that cap's level (labelled ASSUMED_LB4_CAP)")
    parser.add_argument("--assume-p-te", action="store_true", help="P cards with unknown TE eligibility -> eligible")
    parser.add_argument("--use-recognised-levels", action="store_true",
                        help="Lv/凸 recognised from the in-game list (ui/game-assets/owned-levels.js) for cards without "
                             "user details; labelled RECOGNISED_NOT_USER_CONFIRMED (an assumption)")
    parser.add_argument("--features", type=Path)
    parser.add_argument("--primary", choices=(*pc.PRIMARY_STATS, "auto"), default="Vo",
                        help="主属性; auto (with --p-card): compare the Vo / Da / Vi teams")
    parser.add_argument("--goal", choices=("profile", "true_end", "fans"), default="profile",
                        help="培养目标；profile（默认）：读 --owned 档案里的「Produce目标」")
    parser.add_argument("--p-card", help="fix the P card (10-digit id): only teams for this P are proposed; "
                                         "auto = 推荐编队, Maa picks the P card among the owned ones")
    parser.add_argument("--engine", choices=("old", "v2"), default="v2",
                        help="推荐引擎：v2（默认：反事实理由、备选取舍、学习计划）或 old")
    parser.add_argument("--data-root", type=Path,
                        help="私有资料根目录（默认 dev_assets/private，或环境变量 MAA_PRIVATE_ROOT）；"
                             "worktree 可指向主仓的只读目录")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--progress", action="store_true",
                        help='print {"progress": [done, total]} lines while comparing P cards (the host\'s 推荐进度条)')
    parser.add_argument("--exhaustive", action="store_true",
                        help="v2：对请求的全部 P 和属性执行全库核查，可能耗时数分钟")
    parser.add_argument("--quick", action="store_true", help="v2：只用快筛，不穷举")
    parser.add_argument("--no-cache", action="store_true", help="v2：不读写预计算缓存")
    parser.add_argument("--requested-p-card", help="精算时保留原请求的 P（auto 或卡 ID），写入输出的 requested_p_card")
    parser.add_argument("--requested-primary", choices=(*pc.PRIMARY_STATS, "auto"), help="精算时保留原请求的主属性")
    parser.add_argument("--lock", type=card_list, default=[],
                        help="锁定：逗号分隔的卡 ID，必须在编队中（P 锁定即固定 P）；隐含 --engine v2")
    parser.add_argument("--exclude", type=card_list, default=[], help="排除：逗号分隔的卡 ID，永不使用；隐含 --engine v2")
    return parser


def main(argv=None, *, index=None, out_file: Path | None = None) -> int:
    """One proposal. ``index`` (tools/team_propose_worker.py): a prepared card index kept in memory between calls.
    Exit 0 = proposal written; 3 = refused 锁定 / 排除 (an ``{"error": code, "cards": [...]}`` line, nothing written)."""
    parser = build_parser()
    args = parser.parse_args(argv)
    # Per request (the worker reuses the process): explicit exhaustive search only.
    if args.exhaustive:
        os.environ["MAA_TEAM_EXHAUSTIVE"] = "1"
    elif args.quick:
        os.environ["MAA_TEAM_EXHAUSTIVE"] = "0"
    else:
        os.environ.pop("MAA_TEAM_EXHAUSTIVE", None)
    if args.primary == "auto" and not args.p_card:
        parser.error("--primary auto 需要 --p-card（指定 P 卡或 auto）")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.data_root and index is None:
        # Read by agent.core.card_id_map.PRIVATE, which the recommender modules import lazily below.
        if "agent.core.card_id_map" in sys.modules:
            parser.error("--data-root 必须在加载卡库模块之前设置")
        os.environ["MAA_PRIVATE_ROOT"] = str(args.data_root.resolve())
    if args.owned_snapshot:
        from agent.core.team_recommend import owned_from_snapshot
        owned = {**owned_from_snapshot(args.owned_snapshot), "source": f"snapshot manifest {args.owned_snapshot.name}"}
    else:
        owned = load_owned(args.owned)
    if args.goal == "profile":
        args.goal = profile_goal(args.owned) if args.owned else "true_end"
    assume = {"lb4_cap": args.assume_lb4_cap, "p_te_eligible": args.assume_p_te,
              "recognised_levels": args.use_recognised_levels}
    recommender = {"assume": assume, **({"progress": print_progress} if args.progress else {}),
                   **({"index": index} if index is not None else {})}
    manifest = MANIFEST
    if args.data_root and not MANIFEST.is_file():
        manifest = args.data_root.resolve().parent.parent / "ui" / "game-assets" / "manifest.json"
    v2 = args.engine == "v2" or bool(args.lock or args.exclude)
    cache = open_cache(index, owned, assume) if v2 and args.owned and not args.features and not args.no_cache else None
    result = read_cache(cache, args) if cache is not None else None
    if result is None and cache is not None:
        cores = cache.read_cores()                          # precomputed S cores: P × cores instead of a new S search
        if cores:
            recommender = {**recommender, "cores": cores}
    if result is None:
        result = propose(owned, load_features(args.features, manifest), args.primary, recommender=recommender,
                         p_card=args.p_card, engine=args.engine, lock=args.lock, exclude=args.exclude,
                         goal=args.goal)
        if cache is not None and not args.quick and not (args.lock or args.exclude):
            store_result(cache, args.p_card, args.primary, args.goal, result)
    # 精算 (host, 2026-12-05): the exact search for the shown P keeps the original request in the output
    if args.requested_p_card and (args.requested_p_card == "auto" or len(args.requested_p_card) == 10):
        result = {**result, "requested_p_card": args.requested_p_card}
    if args.requested_primary:
        result = {**result, "requested_primary": args.requested_primary}
    if result.get("constraint_error"):
        problem = result["constraint_error"]
        print(json.dumps({"error": problem.get("code"), "cards": list(problem.get("cards") or [])[:6]}, ensure_ascii=False),
              flush=True)
        return 3
    print(json.dumps({k: result[k] for k in ("engine", "fallback_reason", "status", "reason", "confidence", "proposal",
                                             "coverage_counts", "gap_counts", "assume", "timing") if k in result},
                     ensure_ascii=False))
    if not args.dry_run:
        target = Path(out_file or OUT_FILE)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("// Generated by tools/auto_team_propose.py; local, gitignored. A proposal for the user to "
                            "confirm; never a run authorisation.\nexport default "
                            + json.dumps(result, ensure_ascii=False, indent=1) + ";\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
