"""Optional local Japanese/Chinese CSV tables and static template matching. Never evaluate patterns from data."""

import csv
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import re
import sqlite3
import unicodedata
import zlib


BUILTIN_TABLES = Path(__file__).resolve().parents[2] / "assets/translation"
# v0.2: the 「资源」 page downloads the community library into SYNC_TABLES (protected from auto-cleanup); a library
# synced earlier by hand into LEGACY_TABLES is still read until the new folder has data.
SYNC_TABLES = Path(__file__).resolve().parents[2] / "dev_assets/private/translation/sc-text"
LEGACY_TABLES = Path(__file__).resolve().parents[2] / "dev_assets/private/work/sc-text"


def _has_tables(directory: Path) -> bool:
    try:
        return directory.is_dir() and (any(directory.glob("*.csv")) or (directory / "story.sqlite").is_file())
    except OSError:
        return False


def resolve_local_tables(new: Path = SYNC_TABLES, legacy: Path = LEGACY_TABLES) -> Path:
    """The local third-party tables: the downloaded folder, else the old hand-synced one."""
    return legacy if not _has_tables(new) and _has_tables(legacy) else new


LOCAL_TABLES = resolve_local_tables()
_INVALID = re.compile(r"[$\\{}<>]|%\w|[\x00-\x08]")
_INVALID_TEMPLATE = re.compile(r"[\\<>]|[\x00-\x08]")
_DIGITS = re.compile(r"\d+(?:\.\d+)?")
_HAS_JP_OR_CJK = re.compile(r"[ぁ-ヿ一-龯]")
_HAS_CJK = re.compile(r"[一-龯]")

# Complete 28-idol + staff name table for exact lookup and template $name/$uk resolution.
BUILT_IN_IDOL_NAMES: dict[str, str] = {
    # illumination STARS
    "櫻木真乃": "樱木真乃",
    "風野灯織": "风野灯织", "灯織": "灯织",
    "八宮めぐる": "八宫巡", "めぐる": "巡",
    # L'Antica
    "月岡恋鐘": "月冈恋钟", "恋鐘": "恋钟",
    "田中摩美々": "田中摩美美", "摩美々": "摩美美",
    "白瀬咲耶": "白濑咲耶",
    "三峰結華": "三峰结华", "結華": "结华",
    "幽谷霧子": "幽谷雾子", "霧子": "雾子",
    # Houkago Climax Girls
    "小宮果穂": "小宫果穗", "果穂": "果穗",
    "園田智代子": "园田智代子",
    "西城樹里": "西城树里", "樹里": "树里",
    "杜野凛世": "杜野凛世",
    "有栖川夏葉": "有栖川夏叶", "夏葉": "夏叶",
    # ALSTROEMERIA
    "大崎甘奈": "大崎甘奈",
    "大崎甜花": "大崎甜花",
    "桑山千雪": "桑山千雪",
    # Straylight
    "芹沢あさひ": "芹泽朝日", "あさひ": "朝日",
    "黛冬優子": "黛冬优子", "冬優子": "冬优子",
    "和泉愛依": "和泉爱依", "愛依": "爱依",
    # noctchill
    "浅倉透": "浅仓透",
    "樋口円香": "樋口圆香", "円香": "圆香",
    "福丸小糸": "福丸小糸",
    "市川雛菜": "市川雏菜", "雛菜": "雏菜",
    # SHHis
    "七草にちか": "七草日花", "にちか": "日花",
    "緋田美琴": "绯田美琴",
    # CoMETIK
    "斑鳩ルカ": "斑鸠路加", "ルカ": "路加",
    "鈴木羽那": "铃木羽那",
    "郁田はるき": "郁田春树", "はるき": "春树",
    # Staff / common
    "七草はづき": "七草叶月", "はづき": "叶月",
    "天井努": "天井努", "プロデューサー": "制作人",
    # Oshi no Ko collab
    "MEMちょ": "MEM啾",
    "ルビー": "露比",
    "有馬かな": "有马加奈",
    "黒川あかね": "黑川茜",
}

ALL_IDOL_NAMES: dict[str, str] = {
    **BUILT_IN_IDOL_NAMES,
    "真乃": "真乃", "咲耶": "咲耶", "智代子": "智代子", "凛世": "凛世",
    "甘奈": "甘奈", "甜花": "甜花", "千雪": "千雪", "透": "透",
    "小糸": "小糸", "美琴": "美琴", "羽那": "羽那",
}

_SRC_TOKEN = re.compile(
    r"\$(?:num|percent|noun|unit|produce|item|up|restore|note|rank|change|other|name|sep|uk|unknown|1)"
    r"|%\{([a-zA-Z0-9_]+)\}"
)
_TGT_TOKEN = re.compile(r"\$([1-9][0-9]*)|%\{([a-zA-Z0-9_]+)\}")
_NUM_RE = r"([+-]?(?:[0-9]{1,3}(?:,[0-9]{3}){1,4}|[0-9]{1,12})(?:\.[0-9]{1,3})?)"
_PERCENT_RE = r"([+-]?[0-9]{1,4}(?:\.[0-9]{1,2})?%)"
_DATE_RE = r"((?:[0-9]{4}/)?[0-9]{1,2}/[0-9]{1,2}(?:[0-9]{2}:[0-5][0-9])?)"
_OPEN_RE = r"([^\s/「」【】\[\]]{1,24}?)"
_MODIFIER_MAP = {
    "極小": "极小", "小": "小", "中": "中", "大": "大", "特大": "特大",
    "低": "低", "高": "高", "短": "短", "長": "长",
}
_NUMERIC_VARS = frozenset({
    "num", "count", "value", "seasonNum", "minutes", "hours", "hour",
    "level", "order", "deckNumber", "min", "max",
})
_DATE_VARS = frozenset({"date", "closeAt"})
_NAMED_DICT_VARS = {
    "idolName": "name", "firstName": "name", "charName": "name", "name": "name",
    "itemName": "item", "attribute": "noun",
}
_OPEN_VARS = frozenset({"title", "comment", "remainTime", "contentName"})
_BUILTIN_NOUNS = {
    "Vocal": "Vocal", "Dance": "Dance", "Visual": "Visual",
    "メンタル": "精神", "SP": "SP", "体力": "体力",
    "ボーカル": "歌唱", "ダンス": "舞蹈", "ビジュアル": "表现",
}


def _smart_join(parts: list[str]) -> str:
    out = ""
    for part in parts:
        chunk = part.strip()
        if not chunk:
            continue
        if out and out[-1].isascii() and out[-1].isalnum() and chunk[0].isascii() and chunk[0].isalnum():
            out += " " + chunk
        else:
            out += chunk
    return out


def _pairs(row):
    source = row.get("text") or row.get("name") or ""
    target = row.get("trans") or ""
    if not source or not target:
        return
    left, right = [unicodedata.normalize("NFKC", s).replace(r"\n", "\n").splitlines()
                   for s in (source, target)]
    if len(left) != len(right):
        return
    for original, translated in zip(left, right):
        key = "".join(original.split())
        value = translated.strip()
        if (not 2 <= len(key) <= 120 or not 1 <= len(value) <= 140
                or key == value or key.isascii() or _INVALID.search(key + value)
                or not _HAS_JP_OR_CJK.search(key) or not _HAS_CJK.search(value)
                or _DIGITS.findall(key) != _DIGITS.findall(value)):
            continue
        yield key, value


def _read_terms_from_dir(directory: Path) -> dict[str, str]:
    """Read and conservatively deduplicate CSV text/trans pairs from a single directory."""
    if not directory.is_dir():
        return {}
    terms: dict[str, str | None] = {}
    for path in sorted(directory.glob("*.csv")):
        try:
            with path.open(encoding="utf-8-sig", newline="") as stream:
                rows = csv.DictReader(stream, strict=True)
                if "trans" not in (rows.fieldnames or ()):
                    continue
                pairs = [pair for row in rows for pair in _pairs(row)]
        except (OSError, UnicodeError, csv.Error):
            continue
        for key, value in pairs:
            if terms.setdefault(key, value) != value:
                terms[key] = None
    return {key: value for key, value in terms.items() if value}


@lru_cache(maxsize=4)
def builtin_terms(directory=None) -> dict[str, str]:
    """Built-in reviewed translation CSVs shipped inside assets/translation/."""
    target = BUILTIN_TABLES if directory is None else directory
    return _read_terms_from_dir(Path(target))


@lru_cache(maxsize=4)
def local_terms(directory=None):
    """Load merged built-in + local CSV tables, or an isolated directory when passed explicitly."""
    if directory is not None:
        return _read_terms_from_dir(Path(directory))
    merged = dict(builtin_terms())
    merged.update(_read_terms_from_dir(LOCAL_TABLES))
    return merged


def _read_joined_terms_from_dir(directory: Path) -> dict[str, str]:
    """Recover multiline CSV rows (including mismatched line-count sentences) as whole-line keys."""
    if not directory.is_dir():
        return {}
    terms: dict[str, str | None] = {}
    for path in sorted(directory.glob("*.csv")):
        try:
            with path.open(encoding="utf-8-sig", newline="") as stream:
                rows = csv.DictReader(stream, strict=True)
                if "trans" not in (rows.fieldnames or ()):
                    continue
                collected = []
                for row in rows:
                    source = row.get("text") or row.get("name") or ""
                    target = row.get("trans") or ""
                    if not source or not target:
                        continue
                    src_norm = unicodedata.normalize("NFKC", source).replace(r"\n", "\n")
                    tgt_norm = target.replace(r"\n", "\n")
                    if "\n" not in src_norm and "\n" not in tgt_norm:
                        continue
                    key = "".join(src_norm.split())
                    value = _smart_join(tgt_norm.splitlines())
                    val_nfkc = unicodedata.normalize("NFKC", value)
                    if (not 2 <= len(key) <= 240 or not 1 <= len(value) <= 280
                            or key == value or key.isascii() or _INVALID.search(key + val_nfkc)
                            or not _HAS_JP_OR_CJK.search(key) or not _HAS_CJK.search(value)
                            or _DIGITS.findall(key) != _DIGITS.findall(val_nfkc)):
                        continue
                    collected.append((key, value))
        except (OSError, UnicodeError, csv.Error):
            continue
        for key, value in collected:
            if terms.setdefault(key, value) != value:
                terms[key] = None
    return {key: value for key, value in terms.items() if value}


@lru_cache(maxsize=4)
def local_joined_terms(directory=None) -> dict[str, str]:
    """Load merged built-in + local multiline tables, or an isolated directory when explicit."""
    if directory is not None:
        return _read_joined_terms_from_dir(Path(directory))
    merged = _read_joined_terms_from_dir(BUILTIN_TABLES)
    merged.update(_read_joined_terms_from_dir(LOCAL_TABLES))
    return merged


@dataclass(frozen=True)
class _SlotSpec:
    kind: str  # "verbatim", "dict", "open"
    name: str | None
    mapping: dict[str, str] | None


@dataclass(frozen=True)
class TemplateRule:
    regex: re.Pattern[str]
    anchor: str
    first_char: str
    last_char: str
    min_len: int
    needs_digit: bool
    literal_len: int
    slots: tuple[_SlotSpec, ...]
    named_index: dict[str, int]
    target_template: str


@dataclass(frozen=True)
class _TemplateIndex:
    rules: tuple[TemplateRule, ...]
    by_first: dict[str, tuple[TemplateRule, ...]]
    open_prefix: tuple[TemplateRule, ...]


def _read_csv_rows(path: Path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if "trans" not in (reader.fieldnames or ()):
            return None
        return list(reader)


def _merge_typed_dicts(local_map: dict[str, str], global_map: dict[str, str]) -> dict[str, str]:
    merged = dict(global_map)
    merged.update(local_map)
    return merged


def _compile_template_rule(
    src_raw: str,
    tgt_raw: str,
    file_dicts: dict[str, dict[str, str]],
    global_dicts: dict[str, dict[str, str]],
) -> TemplateRule | None:
    src = "".join(src_raw.split())
    tgt = tgt_raw.strip()
    if not src or not tgt or ("$" not in src and "%{" not in src):
        return None
    if _INVALID_TEMPLATE.search(src + tgt):
        return None
    if not _INVALID_TEMPLATE.sub("", _SRC_TOKEN.sub("", src)):
        pass
    stripped = _SRC_TOKEN.sub("", src)
    if "$" in stripped or "%{" in stripped or "%" in stripped:
        return None

    parts: list[str] = []
    literal_chunks: list[str] = []
    slots: list[_SlotSpec] = []
    named_index: dict[str, int] = {}
    pos = 0
    needs_digit = False

    for match in _SRC_TOKEN.finditer(src):
        lit = src[pos:match.start()]
        if lit:
            parts.append(re.escape(lit))
            literal_chunks.append(lit)
        pos = match.end()
        token = match.group(0)
        var_name = match.group(1)

        if token == "$sep":
            continue

        if token in ("$num", "$1") or var_name in _NUMERIC_VARS:
            parts.append(_NUM_RE)
            slots.append(_SlotSpec("verbatim", var_name, None))
            needs_digit = True
        elif token == "$percent":
            parts.append(_PERCENT_RE)
            slots.append(_SlotSpec("verbatim", None, None))
            needs_digit = True
        elif var_name in _DATE_VARS:
            parts.append(_DATE_RE)
            slots.append(_SlotSpec("verbatim", var_name, None))
            needs_digit = True
        elif token.startswith("$") and token[1:] in (
            "noun", "unit", "produce", "item", "up", "restore", "note", "rank", "change", "other", "name"
        ):
            kind = token[1:]
            mapping = _merge_typed_dicts(file_dicts.get(kind, {}), global_dicts.get(kind, {}))
            if not mapping:
                return None
            alts = "|".join(re.escape(k) for k in sorted(mapping, key=len, reverse=True))
            parts.append(f"({alts})")
            slots.append(_SlotSpec("dict", None, mapping))
        elif var_name in _NAMED_DICT_VARS:
            kind = _NAMED_DICT_VARS[var_name]
            mapping = _merge_typed_dicts(file_dicts.get(kind, {}), global_dicts.get(kind, {}))
            if not mapping:
                return None
            alts = "|".join(re.escape(k) for k in sorted(mapping, key=len, reverse=True))
            parts.append(f"({alts})")
            slots.append(_SlotSpec("dict", var_name, mapping))
        elif token in ("$uk", "$unknown") or var_name in _OPEN_VARS:
            parts.append(_OPEN_RE)
            slots.append(_SlotSpec("open", var_name, None))
        else:
            return None

        if var_name:
            named_index[var_name] = len(slots)

    tail = src[pos:]
    if tail:
        parts.append(re.escape(tail))
        literal_chunks.append(tail)

    if not slots:
        return None

    # Open wildcards require solid Japanese literal anchors around them.
    literal_text = "".join(literal_chunks)
    if any(slot.kind == "open" for slot in slots) and len(_HAS_JP_OR_CJK.findall(literal_text)) < 2:
        return None
    if not _HAS_JP_OR_CJK.search(literal_text) and not any(slot.kind == "dict" for slot in slots):
        return None

    # Validate target references before accepting the rule.
    valid_target = True
    for t_match in _TGT_TOKEN.finditer(tgt):
        idx_str, name_str = t_match.groups()
        if idx_str is not None:
            idx = int(idx_str)
            if not 1 <= idx <= len(slots):
                valid_target = False
                break
        elif name_str is not None:
            if name_str not in named_index:
                valid_target = False
                break
    if not valid_target:
        return None
    leftover_tgt = _TGT_TOKEN.sub("", tgt)
    if "$" in leftover_tgt or "%{" in leftover_tgt:
        return None

    try:
        compiled = re.compile("^" + "".join(parts) + "$")
    except re.error:
        return None

    anchor = max(literal_chunks, key=len) if literal_chunks else ""
    first_char = "" if src.startswith(("$", "%{")) else src[0]
    last_char = "" if src.endswith("$") or re.search(r"(?:\$[a-zA-Z0-9_]+|%\{[a-zA-Z0-9_]+\})$", src) else src[-1]
    min_slot_len = 0
    for slot in slots:
        if slot.kind == "dict" and slot.mapping:
            min_slot_len += min(len(k) for k in slot.mapping)
        else:
            min_slot_len += 1
    if not needs_digit and _DIGITS.search(literal_text):
        needs_digit = True

    return TemplateRule(
        regex=compiled,
        anchor=anchor,
        first_char=first_char,
        last_char=last_char,
        min_len=len(literal_text) + min_slot_len,
        needs_digit=needs_digit,
        literal_len=len(literal_text),
        slots=tuple(slots),
        named_index=named_index,
        target_template=tgt,
    )


@lru_cache(maxsize=4)
def _local_template_index(directory=LOCAL_TABLES) -> _TemplateIndex:
    """Compile and index safe static placeholder templates from local CSV tables."""
    dir_path = Path(directory)
    csv_files = sorted(dir_path.glob("*.csv"))
    if not csv_files:
        return _TemplateIndex((), {}, ())

    file_rows: list[tuple[Path, list[dict[str, str]]]] = []
    file_dicts: dict[Path, dict[str, dict[str, str]]] = {}
    global_dicts: dict[str, dict[str, str]] = {
        "name": dict(BUILT_IN_IDOL_NAMES),
        "noun": dict(_BUILTIN_NOUNS),
    }

    for path in csv_files:
        try:
            rows = _read_csv_rows(path)
        except (OSError, UnicodeError, csv.Error):
            continue
        if rows is None:
            continue
        file_rows.append((path, rows))
        local_map: dict[str, dict[str, str]] = {}
        for row in rows:
            kind = (row.get("type") or "").strip()
            src_raw = row.get("text") or row.get("name") or ""
            tgt_raw = row.get("trans") or ""
            if not src_raw or not tgt_raw:
                continue
            if _INVALID.search(src_raw + tgt_raw):
                continue
            key = "".join(unicodedata.normalize("NFKC", src_raw).split())
            val = unicodedata.normalize("NFKC", tgt_raw).strip()
            if not key or not val:
                continue
            if path.name in ("idol-name.csv", "name.csv") and not kind:
                global_dicts["name"].setdefault(key, val)
                continue
            if kind and kind not in ("text", "exp"):
                local_map.setdefault(kind, {})[key] = val
                global_dicts.setdefault(kind, {}).setdefault(key, val)
        file_dicts[path] = local_map

    rules: list[TemplateRule] = []
    seen_patterns: set[tuple[str, str]] = set()
    for path, rows in file_rows:
        fdicts = file_dicts.get(path, {})
        for row in rows:
            src_raw = row.get("text") or row.get("name") or ""
            tgt_raw = row.get("trans") or ""
            if not src_raw or not tgt_raw or ("$" not in src_raw and "%{" not in src_raw):
                continue
            left = unicodedata.normalize("NFKC", src_raw).replace(r"\n", "\n").splitlines()
            right = unicodedata.normalize("NFKC", tgt_raw).replace(r"\n", "\n").splitlines()
            pairs = (
                list(zip(left, right))
                if len(left) == len(right)
                else [("".join(left), _smart_join(right))]
            )
            for src_line, tgt_line in pairs:
                if "$" not in src_line and "%{" not in src_line:
                    continue
                rule = _compile_template_rule(src_line, tgt_line, fdicts, global_dicts)
                if rule is not None:
                    sig = (rule.regex.pattern, rule.target_template)
                    if sig not in seen_patterns:
                        seen_patterns.add(sig)
                        rules.append(rule)

    rules.sort(key=lambda r: (-r.literal_len, len(r.slots)))
    by_first_mut: dict[str, list[TemplateRule]] = {}
    open_prefix_mut: list[TemplateRule] = []
    for r in rules:
        if r.first_char:
            by_first_mut.setdefault(r.first_char, []).append(r)
        else:
            open_prefix_mut.append(r)
    return _TemplateIndex(
        rules=tuple(rules),
        by_first={k: tuple(v) for k, v in by_first_mut.items()},
        open_prefix=tuple(open_prefix_mut),
    )


def local_templates(directory=LOCAL_TABLES) -> tuple[TemplateRule, ...]:
    """Return compiled static placeholder templates from local CSV tables."""
    return _local_template_index(directory).rules


local_templates.cache_clear = _local_template_index.cache_clear  # type: ignore[attr-defined]


def _resolve_open_slot(captured: str, lookup) -> str | None:
    if re.fullmatch(r"[A-Za-z0-9.+%-]+", captured):
        return captured
    if captured in _MODIFIER_MAP:
        return _MODIFIER_MAP[captured]
    if captured in BUILT_IN_IDOL_NAMES:
        return BUILT_IN_IDOL_NAMES[captured]
    if lookup is not None:
        translated = lookup(captured)
        if translated:
            return translated
    return None


def match_local_template(word: str, lookup=None, directory=LOCAL_TABLES) -> str | None:
    """Match a normalized OCR line against static compiled local CSV templates."""
    if not word or word.isascii() or len(word) > 160:
        return None
    index = _local_template_index(directory)
    if not index.rules:
        return None
    candidates = index.by_first.get(word[0], ()) + index.open_prefix
    if not candidates:
        return None
    word_len = len(word)
    last_ch = word[-1]
    has_digit = any(ch.isdigit() for ch in word)
    for rule in candidates:
        if word_len < rule.min_len:
            continue
        if rule.last_char and last_ch != rule.last_char:
            continue
        if rule.needs_digit and not has_digit:
            continue
        if rule.anchor and rule.anchor not in word:
            continue
        m = rule.regex.fullmatch(word)
        if m is None:
            continue
        resolved: list[str] = []
        verbatim_digits: list[str] = []
        ok = True
        for slot, raw_val in zip(rule.slots, m.groups()):
            if slot.kind == "verbatim":
                resolved.append(raw_val)
                verbatim_digits.extend(_DIGITS.findall(raw_val))
            elif slot.kind == "dict":
                mapped = slot.mapping.get(raw_val) if slot.mapping else None
                if not mapped:
                    ok = False
                    break
                resolved.append(mapped)
            else:
                open_val = _resolve_open_slot(raw_val, lookup)
                if not open_val:
                    ok = False
                    break
                resolved.append(open_val)
        if not ok:
            continue

        def _subst(t_match: re.Match[str]) -> str:
            idx_str, name_str = t_match.groups()
            idx = int(idx_str) if idx_str is not None else rule.named_index[name_str]
            return resolved[idx - 1]

        out = _TGT_TOKEN.sub(_subst, rule.target_template)
        if (
            not out
            or out == word
            or "$" in out
            or "%{" in out
            or not _HAS_CJK.search(out)
        ):
            continue
        if verbatim_digits:
            out_digits = _DIGITS.findall(out)
            if any(d not in out_digits for d in verbatim_digits):
                continue
        return out
    return None


_BLOOM_BITS = 1 << 23  # 1 MiB bitset for fast negative lookup
_BLOOM_MASK = _BLOOM_BITS - 1
_STORY_CONNS: dict[Path, tuple[sqlite3.Connection, bytearray]] = {}


def close_story_connections() -> None:
    """Close cached read-only SQLite handles (for tests or before replacing story.sqlite)."""
    for conn, _bloom in list(_STORY_CONNS.values()):
        try:
            conn.close()
        except sqlite3.Error:
            pass
    _STORY_CONNS.clear()


def _bloom_hashes(key: str) -> tuple[int, int]:
    data = key.encode("utf-8")
    h1 = zlib.crc32(data) & _BLOOM_MASK
    h2 = zlib.adler32(data) & _BLOOM_MASK
    return h1, h2


def _build_bloom(conn: sqlite3.Connection) -> bytearray:
    bloom = bytearray(_BLOOM_BITS >> 3)
    for (src,) in conn.execute("SELECT src FROM lines"):
        h1, h2 = _bloom_hashes(src)
        bloom[h1 >> 3] |= 1 << (h1 & 7)
        bloom[h2 >> 3] |= 1 << (h2 & 7)
    return bloom


def _story_conn(sqlite_path: Path):
    cached = _STORY_CONNS.get(sqlite_path)
    if cached is not None:
        return cached
    if not sqlite_path.is_file():
        return None
    try:
        resolved = sqlite_path.resolve()
        uri = resolved.as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
        conn.execute("PRAGMA cache_size = -16384")
        bloom = _build_bloom(conn)
        if len(_STORY_CONNS) >= 4:
            close_story_connections()
        entry = (conn, bloom)
        _STORY_CONNS[sqlite_path] = entry
        return entry
    except (sqlite3.Error, OSError, ValueError):
        return None


def local_story_lookup(key: str, directory=LOCAL_TABLES) -> str | None:
    """Query optional local story.sqlite built by tools/sync_sc_translation_data.py."""
    if not key or len(key) < 4 or key.isascii() or len(key) > 240:
        return None
    entry = _story_conn(Path(directory) / "story.sqlite")
    if entry is None:
        return None
    conn, bloom = entry
    h1, h2 = _bloom_hashes(key)
    if not (bloom[h1 >> 3] & (1 << (h1 & 7))) or not (bloom[h2 >> 3] & (1 << (h2 & 7))):
        return None
    try:
        row = conn.execute("SELECT trans FROM lines WHERE src = ? LIMIT 1", (key,)).fetchone()
        if not row:
            return None
        val = row[0]
        if len(val) > max(16, int(len(key) * 3.5)):
            return None
        return val
    except sqlite3.Error:
        return None
