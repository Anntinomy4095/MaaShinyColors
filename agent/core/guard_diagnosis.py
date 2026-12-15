"""Read-only page-guard diagnosis: which guards hit, and which miss by exactly one anchor (``near_miss``).

2026-10-22 live: the shop opened on プレミアム in a new layout; one of four anchors of ``SC.Shop.Premium.Guard``
(PremiumSelected, whose template carried the edge of a vanished 「NEW!!」 badge) fell below its threshold, the Shop
task timed out and every later task started on that unknown page. A near miss names the guard and the failing anchor
(with its best template score), so such a layout change is diagnosed from one frame.

Used by ``SC.Diagnostics.FailureSnapshot`` (after a failed task, before the next one) and by
``tools/audit_guard_margins.py`` (offline over saved native frames). Never clicks.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PIPELINE_DIR = ROOT / "assets" / "resource" / "base" / "pipeline"
MIN_ANCHORS = 3          # guards with fewer components are too small for a meaningful "all but one"
DEFAULT_BUDGET_S = 20.0  # live failure snapshot: never hold the run longer than this
STATELESS_CUSTOM = frozenset({"SC.Common.PageHeader"})


def _load(path):
    text = Path(path).read_text(encoding="utf-8")
    return json.loads(text)


def pipeline_nodes(pipeline_dir=PIPELINE_DIR):
    nodes = {}
    for path in sorted(Path(pipeline_dir).rglob("*.json")):
        for name, node in _load(path).items():
            if isinstance(node, dict):
                nodes.setdefault(name, node)
    return nodes


def _has_runtime_custom(nodes, name, depth=0):
    node = nodes.get(name) or {}
    if node.get("recognition") == "Custom":
        return node.get("custom_recognition") not in STATELESS_CUSTOM
    if depth > 4:
        return False
    return any(_has_runtime_custom(nodes, c, depth + 1)
               for c in (node.get("all_of") or []) + (node.get("any_of") or [])
               if isinstance(c, str))


def page_guards(nodes, min_anchors=MIN_ANCHORS):
    """{guard: [component, ...]}: ``*.Guard`` And-nodes of >= min_anchors named components, none requiring task runtime."""
    guards = {}
    for name, node in nodes.items():
        parts = node.get("all_of")
        if (not name.endswith(".Guard") or node.get("recognition") != "And" or not isinstance(parts, list)
                or len(parts) < min_anchors or not all(isinstance(p, str) and p in nodes for p in parts)):
            continue
        if any(_has_runtime_custom(nodes, p) for p in parts):
            continue
        guards[name] = list(parts)
    return guards


def all_screen_guards(nodes):
    """All non-runtime-custom ``*.Guard`` (including 2-anchor guards) and ``SC.Common.Stop.*`` nodes for hit detection."""
    guards = page_guards(nodes, min_anchors=1)
    for name, node in nodes.items():
        if not name.startswith("SC.Common.Stop.") or name in guards:
            continue
        if _has_runtime_custom(nodes, name):
            continue
        rec = node.get("recognition")
        if rec == "And" and isinstance(node.get("all_of"), list):
            parts = [p for p in node["all_of"] if isinstance(p, str) and p in nodes]
            if len(parts) == len(node["all_of"]) and parts:
                guards[name] = parts
        elif rec in ("OCR", "TemplateMatch", "ColorMatch", "Or", "Custom"):
            guards[name] = [name]
    return guards


CHEAP = ("TemplateMatch", "ColorMatch")


def evaluate(context, image, nodes, guards, budget_s=None, clock=time.monotonic, extra_guards=None):
    """Each needed component once: hit, and for TemplateMatch the best score (also below its threshold).

    Cheap components (template/colour) of every guard run first; the costly ones (OCR, nested Or/And) only for guards
    that can still be a hit or a near miss (at most one cheap component missing). ``extra_guards`` (if supplied) are
    checked only for exact hits, never generating noisy near-misses.

    Returns {"hits": [guard...], "near_miss": [{guard, anchor, score, threshold}], "evaluated": n, "complete": bool}."""
    started = clock()
    results, complete = {}, True
    hit_guards = dict(guards)
    if extra_guards:
        for name, parts in extra_guards.items():
            hit_guards.setdefault(name, parts)

    def run(part):
        node = nodes.get(part) or {}
        if node.get("recognition") == "TemplateMatch":
            threshold = node.get("threshold", 0.7)
            threshold = max(threshold) if isinstance(threshold, list) else threshold
            detail = context.run_recognition(part, image)  # all_results keeps the best score below threshold
            return (bool(detail is not None and detail.hit), _score(detail), threshold)
        detail = context.run_recognition(part, image)
        return (bool(detail is not None and detail.hit), None, None)

    def cheap(part):
        return (nodes.get(part) or {}).get("recognition") in CHEAP

    for costly in (False, True):
        for guard, parts in hit_guards.items():
            if costly:
                missing = [p for p in parts if cheap(p) and not results.get(p, (True,))[0]]
                allowed = 1 if guard in guards else 0
                if len(missing) > allowed:
                    continue
            for part in parts:
                if part in results or cheap(part) == costly:
                    continue
                if budget_s is not None and clock() - started > budget_s:
                    complete = False
                    break
                results[part] = run(part)
            if not complete:
                break
        if not complete:
            break
    hits, near = [], []
    for guard, parts in hit_guards.items():
        if any(p not in results for p in parts):
            continue
        missing = [p for p in parts if not results[p][0]]
        if not missing:
            hits.append(guard)
        elif guard in guards and len(missing) == 1:
            _, score, threshold = results[missing[0]]
            near.append({"guard": guard, "anchor": missing[0],
                         "score": None if score is None else round(score, 3), "threshold": threshold})
    near.sort(key=lambda n: -(n["score"] if n["score"] is not None else 0))
    return {"hits": hits, "near_miss": near, "evaluated": len(results), "complete": complete}


def _score(detail):
    if detail is None:
        return None
    best = getattr(detail, "best_result", None)
    score = getattr(best, "score", None) if best is not None else None
    if score is None:
        for item in getattr(detail, "all_results", None) or []:
            value = getattr(item, "score", None)
            if value is not None and (score is None or value > score):
                score = value
    return None if score is None else float(score)


LAYOUT_HINT_MIN_SCORE = 0.6  # a template anchor this close, on a frame no page guard recognises, suggests a layout change


def _short_guard_name(guard):
    page = guard[3:] if guard.startswith("SC.") else guard
    return page[:-6] if page.endswith(".Guard") else page


def layout_hint(report):
    """{page, anchor, score} for the player-facing note 「画面与已知布局不一致」, or None.

    Only when no page guard hit (a recognised page means the near miss is just a similar page) and the best near miss
    is a template anchor scoring >= LAYOUT_HINT_MIN_SCORE (an OCR/colour miss carries no score and is mostly another page)."""
    if not report or report.get("hits"):
        return None
    for item in report.get("near_miss", []):
        score = item.get("score")
        if score is None or score < LAYOUT_HINT_MIN_SCORE:
            continue
        return {"page": _short_guard_name(item["guard"]), "anchor": item["anchor"], "score": score}
    return None


def _pick_hit_guard(hits):
    for prefix in ("SC.Common.Stop.", "SC.Popup."):
        for hit in hits:
            if hit.startswith(prefix) and hit != "SC.Popup.LoginBoard":
                return hit
    for hit in hits:
        if hit != "SC.Common.Home.Guard":
            return hit
    return hits[0]


def screen_hint(report):
    """Best concise screen hint across exact hits, template/OCR near-misses, and OCR title fallback."""
    if not report:
        return None
    hits = report.get("hits") or []
    if hits:
        return {"kind": "page", "page": _short_guard_name(_pick_hit_guard(hits))}
    hint = layout_hint(report)
    if hint is not None:
        return {"kind": "near_miss", **hint}
    near = report.get("near_miss") or []
    if near:
        top = near[0]
        return {"kind": "near_miss", "page": _short_guard_name(top["guard"]),
                "anchor": top["anchor"], "score": top.get("score")}
    ocr_title = report.get("ocr_title")
    if isinstance(ocr_title, str) and ocr_title.strip():
        return {"kind": "title", "text": ocr_title.strip()}
    return None


def summary_lines(report, limit=3):
    """Short codes for a run record, e.g. ``near_miss:SC.Shop.Premium.Guard/SC.Shop.Anchor.Premium.PremiumSelected@0.91``."""
    out = []
    for item in report.get("near_miss", [])[:limit]:
        score = "" if item["score"] is None else f"@{item['score']}"
        out.append(f"near_miss:{item['guard']}/{item['anchor']}{score}")
    for hit in report.get("hits", [])[:limit]:
        out.append(f"hit:{hit}")
    return out
