#!/usr/bin/env python3
"""Background precompute of 推荐编队 v2 (「先算好，不要等」).

For the current card library and owned list (a UI profile), builds the S cores per colour (Vo/Da/Vi, True End): the
quick v2 search over every owned P, keeping the strongest distinct 4 出战 + Guest sets (``true_end/team_v2_cores``), and
stores them in ``agent/core/team_cache`` (private data root, local only). The current status also publishes a compact
per-colour S card preview after precompute. A cache hit refreshes the preview from the existing cores. Then the team of
the P card set in the profile is computed too, so the W.I.N.G. page shows it at once. Local files only: no device, no
input, no network.

    python tools/team_precompute.py --owned ui/profile.json [--data-root dev_assets/private] [--cache-root LOCAL_CACHE]
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import sys
from pathlib import Path
from time import perf_counter, time

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def color_cores(propose, owned: dict, features: dict, color: str, recommender: dict) -> list[dict]:
    """The S cores of one colour (any card box): a quick search over every owned P, then a wider one
    that starts from its cores. The two reach different local bests, so the best sets of both are kept."""
    from agent.core.true_end.team_v2_cores import merge_cores
    rows: list[dict] = []
    for thorough in (False, True):
        result = propose(owned, features, color, p_card="auto", engine="v2",
                         recommender={**recommender, "thorough": thorough, **({"cores": {color: rows}} if rows else {})})
        rows = merge_cores(rows, (result.get("cores") or {}).get(color) or ())
    return rows


def chosen_p_team(profile: Path, owned: dict, cache, cores: dict | None, recommender: dict) -> bool:
    """Compute and store the team of the profile's P card with the wider search, unless the cache already has that; True
    when stored. A quick result stored by a request is replaced only by a better one. A failure only leaves it to the
    request itself."""
    from agent.core.team_cache import rating
    from tools import auto_team_propose as atp
    try:
        request = atp.profile_request(profile)
        if request is None or request[0] not in owned["p"]:
            return False
        stored = cache.read(*request)
        if stored is not None and (stored.get("thorough") or stored.get("optimal")):
            return False
        p_card, primary, goal = request
        with contextlib.redirect_stdout(io.StringIO()):
            result = atp.propose(owned, atp.load_features(None, atp.MANIFEST), primary, p_card=p_card, goal=goal,
                                 recommender={**recommender, "thorough": True, **({"cores": cores} if cores else {})})
        if stored is not None and rating(stored) >= rating(result):
            result = stored
        result = {**result, "thorough": True}
        return atp.store_result(cache, p_card, primary, goal, result)
    except Exception:                                        # noqa: BLE001 - optional work after the real precompute
        return False


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="推荐编队预计算（离线，只写本地缓存）")
    parser.add_argument("--owned", type=Path, required=True)
    parser.add_argument("--data-root", type=Path)
    parser.add_argument("--cache-root", type=Path, help="缓存输出目录，可与只读卡库分开")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.data_root:
        os.environ["MAA_PRIVATE_ROOT"] = str(args.data_root.resolve())
    os.environ.pop("MAA_TEAM_EXHAUSTIVE", None)          # a fixed P is exact by default
    from agent.core.team_cache import TeamCache, fingerprint
    from agent.core.team_index import PreparedIndex
    from agent.core.true_end.team_v2_cores import COLORS, shortlist_from_cores
    from tools import auto_team_propose as atp
    index = PreparedIndex()
    owned = atp.load_owned(args.owned)
    assume = {"lb4_cap": False, "p_te_eligible": False, "recognised_levels": True}   # the host's request flags
    cache = TeamCache(fingerprint(index.key(), owned, assume), root=args.cache_root)
    if not cache.try_lock():
        print(json.dumps({"precompute": "running", "fingerprint": cache.fp}), flush=True)
        return 0
    started, wall = perf_counter(), time()
    owned_fp = atp.owned_fingerprint(owned)
    try:
        previous_cores = cache.read_cores()
        if cache.complete() and (previous_cores is not None or cache.manifest().get("cores") == {}):
            cache.set_progress(shortlist=shortlist_from_cores(previous_cores or {}, owned["s"]),
                               owned_fingerprint=owned_fp)
            chosen_p_team(args.owned, owned, cache, previous_cores, {"assume": assume, "index": index})
            print(json.dumps({"precompute": "complete", "fingerprint": cache.fp}), flush=True)
            return 0
        cache.set_progress(state="running", done=0, total=len(COLORS), started_at=round(wall, 1), seconds=None,
                           shortlist=None, owned_fingerprint=owned_fp)
        features = atp.load_features(None, atp.MANIFEST)
        recommender = {"assume": assume, "index": index}
        os.environ["MAA_TEAM_EXHAUSTIVE"] = "0"           # cores come from the quick search over every P
        cores: dict = {}
        request = atp.profile_request(args.owned)
        used = request[1] if request else None            # the 主属性 set in the profile first, then its P card's team
        for done, color in enumerate(sorted(COLORS, key=lambda c: c != used), start=1):
            with contextlib.redirect_stdout(io.StringIO()):
                found = color_cores(atp.propose, owned, features, color, recommender)
            if found:
                cores[color] = found
                cache.write_cores(cores)                  # requests during the rest already use this colour
            if color == used:
                chosen_p_team(args.owned, owned, cache, cores, recommender)
            cache.set_progress(state="running", done=done, total=len(COLORS), seconds=round(perf_counter() - started, 1))
        cache.write_cores(cores)
        final = cache.set_progress(state="done", done=len(COLORS), total=len(COLORS),
                                   seconds=round(perf_counter() - started, 1),
                                   cores={k: len(v) for k, v in cores.items()},
                                   shortlist=shortlist_from_cores(cores, owned["s"]))
        os.environ.pop("MAA_TEAM_EXHAUSTIVE", None)
        chosen_p_team(args.owned, owned, cache, cores, recommender)
    except Exception as error:                            # recorded for the status; the cache stays incomplete
        cache.set_progress(state="failed", error=type(error).__name__, seconds=round(perf_counter() - started, 1))
        raise
    finally:
        os.environ.pop("MAA_TEAM_EXHAUSTIVE", None)
        cache.unlock()
    print(json.dumps({"precompute": "done", **{k: final[k] for k in ("fingerprint", "done", "total", "seconds")}}),
          flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
