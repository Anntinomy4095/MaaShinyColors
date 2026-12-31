"""Offline extraction, L1 coverage audit, and reviewed-CSV import for ShinyColorsDB.

Zero network calls. Reads local card snapshots under dev_assets/private/shinycolorsdb/,
evaluates current L1 coverage, exports remaining untranslated lines to a review CSV,
and safely validates/imports reviewed translations into dev_assets/private/work/sc-text/.
"""

import argparse
import csv
import json
from pathlib import Path
import re
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent.core.file_replace import replace_file  # noqa: E402
from agent.core.immersive_dictionary import (  # noqa: E402
    BUILTIN_TABLES,
    BUILT_IN_IDOL_NAMES,
    LOCAL_TABLES,
    _DIGITS,
    _HAS_CJK,
    _HAS_JP_OR_CJK,
    _INVALID,
    builtin_terms,
    local_joined_terms,
    local_story_lookup,
    local_templates,
    local_terms,
    match_local_template,
)
from agent.core.immersive_fallback import _translate  # noqa: E402
from agent.core.immersive_help_text import BODY, TOPICS  # noqa: E402
from agent.core.immersive_review import _PRIVATE  # noqa: E402
from agent.core.immersive_shared_terms import SHARED_TERMS  # noqa: E402

DEFAULT_DB_ROOT = ROOT / "dev_assets/private/shinycolorsdb"
DEFAULT_OUT_DIR = ROOT / "dev_assets/private/work/translation-review"
SKIP_JSON_NAMES = frozenset({"catalog.json", "last-update.json", "latestPInfo.json", "latestSInfo.json"})


def _make_translator(sc_text_dir: Path):
    use_default = sc_text_dir == LOCAL_TABLES
    terms = local_terms() if use_default else local_terms(sc_text_dir)
    joined = local_joined_terms() if use_default else local_joined_terms(sc_text_dir)

    def lookup(word: str):
        return (
            SHARED_TERMS.get(word)
            or BODY.get(word)
            or TOPICS.get(word)
            or BUILT_IN_IDOL_NAMES.get(word)
            or terms.get(word)
            or joined.get(word)
            or local_story_lookup(word, sc_text_dir)
        )

    def template_lookup(word: str):
        return match_local_template(word, lookup, sc_text_dir)

    return lambda word: _translate(word, lookup, template_lookup)


def _iter_deduped_cards(db_root: Path):
    """Load unique cards by enzaId, preferring newer snapshot-* directories."""
    cards_by_id: dict[str, dict] = {}
    top_jsons = [p for p in sorted(db_root.glob("*.json")) if p.name not in SKIP_JSON_NAMES]
    snap_dirs = sorted(p for p in db_root.glob("snapshot-*") if p.is_dir())
    ordered_files = list(top_jsons)
    for snap in snap_dirs:
        ordered_files.extend(sorted(snap.glob("*.json")))

    for fp in ordered_files:
        if fp.name in SKIP_JSON_NAMES:
            continue
        try:
            data = json.loads(fp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        card_id = str(data.get("enzaId") or fp.stem)
        cards_by_id[card_id] = data
    return cards_by_id


def _norm_line(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).split())


def extract_db_texts(db_root: Path) -> dict[str, dict[str, int]]:
    """Return {category: {normalized_line: card_count}} across unique cards."""
    counts: dict[str, dict[str, int]] = {
        "card": {},
        "skill_title": {},
        "skill_desc": {},
        "event": {},
    }
    cards = _iter_deduped_cards(db_root)

    def bump(cat: str, raw: str | None, seen_in_card: set[tuple[str, str]]) -> None:
        if not raw or not isinstance(raw, str):
            return
        for line in raw.splitlines():
            norm = _norm_line(line)
            if not norm or norm.isascii() or not _HAS_JP_OR_CJK.search(norm):
                continue
            pair = (cat, norm)
            if pair not in seen_in_card:
                seen_in_card.add(pair)
                counts[cat][norm] = counts[cat].get(norm, 0) + 1

    for data in cards.values():
        seen_in_card: set[tuple[str, str]] = set()
        bump("card", data.get("cardName"), seen_in_card)
        for pnl in data.get("cardPanels") or ():
            if isinstance(pnl, dict):
                bump("skill_title", pnl.get("skillTitle"), seen_in_card)
                bump("skill_desc", pnl.get("skillDesc"), seen_in_card)
                bump("skill_desc", pnl.get("panelReleaseDesc"), seen_in_card)
        for sk in data.get("cardSupportSkills") or ():
            if isinstance(sk, dict):
                bump("skill_title", sk.get("skillName"), seen_in_card)
                bump("skill_desc", sk.get("skillDesc"), seen_in_card)
        sfs = data.get("supportFightSkills")
        if isinstance(sfs, dict):
            for sk in sfs.values():
                if isinstance(sk, dict):
                    bump("skill_title", sk.get("skillName"), seen_in_card)
                    bump("skill_desc", sk.get("skillDesc"), seen_in_card)
        for ev in (data.get("cardSupportEvents") or []) + (data.get("cardEvents") or []):
            if isinstance(ev, dict):
                bump("event", ev.get("eventName"), seen_in_card)
    return counts


def _atomic_write_csv(path: Path, header: list[str], rows: list[list]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(header)
        writer.writerows(rows)
    replace_file(tmp, path)


def build_reports(db_root: Path, out_dir: Path, sc_text_dir: Path) -> dict[str, dict[str, int]]:
    """Evaluate L1 coverage on ShinyColorsDB and write l1-hits and todo CSVs."""
    translate = _make_translator(sc_text_dir)
    counts = extract_db_texts(db_root)

    todo_path = out_dir / "shinycolorsdb-todo.csv"
    existing_trans: dict[str, str] = {}
    if todo_path.exists():
        with todo_path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                if row.get("text") and row.get("trans"):
                    existing_trans[_norm_line(row["text"])] = row["trans"].strip()

    hit_rows: list[list] = []
    todo_rows: list[list] = []
    summary: dict[str, dict[str, int]] = {}

    for cat in ("card", "skill_title", "skill_desc", "event"):
        items = counts[cat]
        hits = 0
        for text, cnt in sorted(items.items(), key=lambda kv: (-kv[1], kv[0])):
            tr = translate(text)
            if tr and tr != text:
                hits += 1
                hit_rows.append([cat, cnt, text, tr])
            else:
                todo_rows.append([cat, cnt, text, existing_trans.get(text, "")])
        summary[cat] = {
            "total": len(items),
            "hit": hits,
            "remaining": len(items) - hits,
        }

    hit_rows.sort(key=lambda r: (-r[1], r[0], r[2]))
    todo_rows.sort(key=lambda r: (-r[1], r[0], r[2]))
    _atomic_write_csv(out_dir / "shinycolorsdb-l1-hits.csv", ["category", "count", "text", "trans"], hit_rows)
    _atomic_write_csv(todo_path, ["category", "count", "text", "trans"], todo_rows)

    card_titles_path = out_dir / "shinycolorsdb-card-titles.csv"
    existing_titles: dict[str, str] = {}
    if card_titles_path.exists():
        with card_titles_path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                if row.get("text") and row.get("trans"):
                    existing_titles[_norm_line(row["text"])] = row["trans"].strip()

    card_title_counts: dict[str, int] = {}
    bracket_re = re.compile(r"^【([^】]+)】")
    for cat, _cnt, text, _tr in todo_rows:
        if cat == "card" and (m := bracket_re.match(text)):
            card_title_counts[m[1]] = card_title_counts.get(m[1], 0) + 1

    skill_title_counts: dict[str, int] = {}
    for cat, _cnt, text, _tr in todo_rows:
        if cat != "skill_title":
            continue
        if text in card_title_counts:
            skill_title_counts[text] = skill_title_counts.get(text, 0) + 1
        else:
            base = text.removeprefix("[MB]").rstrip("+＋")
            if base in card_title_counts:
                skill_title_counts[base] = skill_title_counts.get(base, 0) + 1

    title_rows: list[list] = []
    for title, card_cnt in card_title_counts.items():
        skill_cnt = skill_title_counts.get(title, 0)
        impact = card_cnt + skill_cnt
        title_rows.append([impact, card_cnt, skill_cnt, title, existing_titles.get(title, "")])
    title_rows.sort(key=lambda r: (-r[0], -r[1], r[3]))
    _atomic_write_csv(
        card_titles_path,
        ["impact", "card_count", "skill_count", "text", "trans"],
        title_rows,
    )
    summary["card_titles"] = {"total": len(title_rows), "hit": 0, "remaining": len(title_rows)}
    return summary


def import_reviewed(reviewed_csv: Path, sc_text_dir: Path) -> dict[str, int]:
    """Validate reviewed (text, trans) CSV and merge into custom-shinycolorsdb.csv."""
    dest = sc_text_dir / "custom-shinycolorsdb.csv"
    merged: dict[str, tuple[str, str]] = {}
    if dest.exists():
        with dest.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                t = (row.get("text") or "").strip()
                tr = (row.get("trans") or "").strip()
                if t and tr:
                    merged[_norm_line(t)] = (t, tr)

    accepted = 0
    rejected = 0
    with reviewed_csv.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if "text" not in (reader.fieldnames or ()) or "trans" not in (reader.fieldnames or ()):
            raise ValueError("Reviewed CSV must contain 'text' and 'trans' columns")
        for row in reader:
            raw_src = (row.get("text") or "").strip()
            raw_tgt = (row.get("trans") or "").strip()
            if not raw_src or not raw_tgt:
                continue
            key = _norm_line(raw_src)
            val = unicodedata.normalize("NFKC", raw_tgt).strip()
            if (
                not 2 <= len(key) <= 240
                or not 1 <= len(val) <= 280
                or key == val
                or key.isascii()
                or _INVALID.search(key + val)
                or not _HAS_JP_OR_CJK.search(key)
                or not _HAS_CJK.search(val)
                or _DIGITS.findall(key) != _DIGITS.findall(val)
            ):
                rejected += 1
                continue
            merged[key] = (raw_src, val)
            accepted += 1

    rows = [[src, tr] for src, tr in sorted(merged.values(), key=lambda pair: pair[0])]
    _atomic_write_csv(dest, ["text", "trans"], rows)
    builtin_terms.cache_clear()
    local_terms.cache_clear()
    local_joined_terms.cache_clear()
    local_templates.cache_clear()
    return {"accepted": accepted, "rejected": rejected, "total_custom": len(rows)}


def export_missing(out_dir: Path, sc_text_dir: Path, dest_csv: Path, min_frames: int = 2) -> int:
    """Export sanitized, deduplicated pure-text missing lines not covered by current L1."""
    translate = _make_translator(sc_text_dir)
    candidates: dict[str, int] = {}

    batch_path = out_dir / "batch-missing.csv"
    if batch_path.exists():
        with batch_path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                if (row.get("trans") or "").strip():
                    continue
                frames = int(row.get("frames") or 0)
                if frames < min_frames:
                    continue
                raw = (row.get("text") or "").strip()
                norm = _norm_line(raw)
                if (not 2 <= len(norm) <= 180 or norm.startswith(("=", "+", "-", "@"))
                        or not _HAS_JP_OR_CJK.search(norm) or _PRIVATE.search(norm)):
                    continue
                if translate(norm):
                    continue
                candidates[raw] = max(candidates.get(raw, 0), frames)

    live_path = out_dir / "missing.csv"
    if live_path.exists():
        with live_path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                if (row.get("trans") or "").strip():
                    continue
                raw = (row.get("text") or "").strip()
                norm = _norm_line(raw)
                if (not 2 <= len(norm) <= 180 or norm.startswith(("=", "+", "-", "@"))
                        or not _HAS_JP_OR_CJK.search(norm) or _PRIVATE.search(norm)):
                    continue
                if translate(norm):
                    continue
                candidates.setdefault(raw, 1)

    rows = [[text, "", cnt] for text, cnt in sorted(candidates.items(), key=lambda kv: (-kv[1], kv[0]))]
    _atomic_write_csv(dest_csv, ["text", "trans", "frames"], rows)
    return len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db-root", type=Path, default=DEFAULT_DB_ROOT)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--sc-text-dir", type=Path, default=LOCAL_TABLES)
    parser.add_argument("--import-reviewed", type=Path, default=None)
    parser.add_argument("--import-dest", type=Path, default=BUILTIN_TABLES)
    parser.add_argument("--export-missing", type=Path, default=None)
    parser.add_argument("--min-frames", type=int, default=2)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    if args.import_reviewed is not None:
        stats = import_reviewed(args.import_reviewed, args.import_dest)
        print(
            f"导入完成: 接收 {stats['accepted']} 条, 拒绝 {stats['rejected']} 条, "
            f"custom-shinycolorsdb.csv 共 {stats['total_custom']} 条",
            flush=True,
        )
        return

    if args.export_missing is not None:
        count = export_missing(args.out_dir, args.sc_text_dir, args.export_missing, args.min_frames)
        print(f"已导出脱敏待译文本 {count} 条 -> {args.export_missing}", flush=True)
        return

    summary = build_reports(args.db_root, args.out_dir, args.sc_text_dir)
    for cat in ("card", "skill_title", "skill_desc", "event"):
        st = summary[cat]
        pct = 100.0 * st["hit"] / max(1, st["total"])
        print(f"{cat:12s}: total={st['total']:5d}  L1_hit={st['hit']:5d} ({pct:5.1f}%)  todo={st['remaining']:5d}")
    print(f"card_titles : unique_todo={summary['card_titles']['remaining']:5d}")
    print(f"报告输出目录: {args.out_dir}", flush=True)


if __name__ == "__main__":
    main()
