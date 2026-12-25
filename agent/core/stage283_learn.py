"""283 Stage 心得: panel details and the 自主練 learning verdict (read-only hints, never game input).

``insight_details`` gives the panel a kind (sense / technique / special), the ☆ count and a short Chinese effect line
per held 心得, looked up in the runtime catalogue (assets/stage283/effects.json). ``learn_advice`` rates the 心得 the
自主練 page is describing for the fixed flush plan (position merge, number-card
technique / sense, sense multipliers, retriggers): good / ok / skip, or full when every slot is taken.
"""
from __future__ import annotations

from agent.core.stage283_effects import lookup, name_key

# Same names as the immersive translation (位置：Stella …)
POSITION_ZH = {"S": "Stella", "L": "Luna", "O": "Sol", "N": "Nova"}
DEFAULT_SLOTS = 5


def _fmt(value) -> str:
    return f"{value:g}" if isinstance(value, (int, float)) else str(value)


def _delta(value) -> str:
    """+2 / -1 for limit changes."""
    return f"{value:+g}" if isinstance(value, (int, float)) else str(value)


ROLE_ZH = {
    "high_card": "高牌", "pair": "一对", "two_pair": "两对", "three_kind": "三条", "straight": "顺子", "flush": "同花",
    "full_house": "葫芦", "four_kind": "四条", "straight_flush": "同花顺", "six_straight": "六连顺", "five_kind": "五条",
    "flush_house": "同花葫芦", "flush_five": "同花五条",
}
EVENT_ZH = {"segment_end": "结束时", "segment_start": "开始时", "turn_end": "回合结束时",
            "confirm": "确定时", "practice_visit": "每次自主练"}


def _ranks(values) -> str:
    return "/".join(values)


def _per(per: dict) -> str | None:
    unit = per.get("unit")
    if unit in ("scoring_card", "retained_card"):
        where = "计分" if unit == "scoring_card" else "未出的"
        if per.get("position"):
            return f"每张{where}{POSITION_ZH.get(per['position'], per['position'])}牌"
        if per.get("ranks"):
            return f"每张{where}{_ranks(per['ranks'])}"
        if per.get("rank_class"):
            return f"每张{where}{'数字' if per['rank_class'] == 'number' else '字母'}牌"
        return f"每张{where}牌"
    if unit == "owned_insight" and per.get("stars"):
        return f"每个☆{per['stars']}心得"
    return {"first_scoring_card": "首张计分牌", "owned_insight": "每个持有心得", "card_left_in_draw_pile": "牌库每剩 1 张",
            "segment_mental_damage": "本段每受 1 点精神伤害", "same_rank_as_previous_scoring_event": "每张与上一张同点数的计分牌",
            "lowest_retained_rule_rank": "未出的牌最小点数每 1 点", "card_below_initial_library_size": "牌库每比初始少 1 张"}.get(unit)


def _when(when: dict) -> str | None:
    if "role_contains_any" in when:
        return "含" + "/".join(ROLE_ZH.get(r, r) for r in when["role_contains_any"]) + "时"
    if "role_contains_positions" in when:
        return "牌型含全部位置时"
    if "all_retained_cards_match_positions" in when:
        return "未出的牌全是" + "/".join(POSITION_ZH.get(p, p) for p in when["all_retained_cards_match_positions"]) + "时"
    if when.get("role_scored_earlier_in_segment"):
        return "本段已打出过该牌型时"
    if when.get("last_turn_of_segment"):
        return "最后回合"
    for key, label in (("exchanges_left", "换牌剩余"), ("submitted_card_count", "出牌数"), ("draw_pile_count", "牌库"),
                       ("experience", "经验"), ("scoring_rule_rank_sum", "计分点数和"),
                       ("library_cards_with_bonus", "带加成的牌")):
        if key in when:
            cmp = when[key]
            if "lte" in cmp:
                return "换牌用完时" if key == "exchanges_left" and cmp["lte"] == 0 else f"{label}≤{cmp['lte']}时"
            if "gte" in cmp:
                return f"有{label}时" if key == "exchanges_left" and cmp["gte"] == 1 else f"{label}≥{cmp['gte']}时"
    return None


IMPLIED_EVENT = {"gain_experience", "add_sense"}   # the condition itself already says when a sense bonus counts


def effect_line(effect: dict) -> str | None:
    """Short Chinese line for one catalogue effect: condition, then the effect."""
    if effect.get("op") == "multiply_sense" and (effect.get("per") or {}).get("stars"):
        return f"感性×（☆{effect['per']['stars']}心得数×{_fmt(effect['value'])}）"
    text = _effect(effect)
    if not text:
        return None
    lead = [part for part in (EVENT_ZH.get(effect.get("event")) if effect.get("op") not in IMPLIED_EVENT else None,
                              _when(effect["when"]) if effect.get("when") else None,
                              _per(effect["per"]) if effect.get("per") else None) if part]
    if effect.get("when") and not _when(effect["when"]):
        lead.append("条件满足时")
    return " ".join([*lead, text])


def _effect(effect: dict) -> str | None:
    op, v = effect.get("op"), effect.get("value")
    text = {
        "add_sense": f"感性+{_fmt(v)}",
        "multiply_sense": f"感性倍率+{_fmt(v)}" if effect.get("per") else f"感性×{_fmt(v)}", "add_technique": f"技巧+{_fmt(v)}",
        "change_initial_hand_size": f"初始手牌{_delta(v)}", "change_exchange_limit": f"换牌次数{_delta(v)}",
        "add_retriggers": f"再发动+{_fmt(v)}", "gain_experience": f"经验+{_fmt(v)}",
        "change_confirm_limit": f"确定次数{_delta(v)}", "score_all_submitted_cards": "出的牌全部计分",
        "learn_insights": f"获得☆{effect.get('stars', 1)}心得×{_fmt(v)}", "free_practice_refreshes": f"免费刷新+{_fmt(v)}",
        "cap_submitted_cards": f"最多出 {_fmt(v)} 张",
        "assign_photo_effect": f"给计分数字牌附加{'技巧' if effect.get('photo_effect') == 'add_technique' else '效果'}+{_fmt(v)}",
        "add_alphabet_class_to_all_cards": "所有牌算字母牌", "set_role_size": f"同花/顺子 {_fmt(v)} 张成立",
        "allow_straight_rank_gap": f"顺子可跳 {_fmt(v)} 个点数", "change_hand_capacity": f"手牌上限{_delta(v)}",
    }.get(op)
    if op == "merge_positions":
        text = "＝".join(POSITION_ZH.get(p, p) for p in effect.get("positions", [])) + " 同位置"
    if op == "gain_experience" and effect.get("event") in EVENT_ZH:
        text = f"{EVENT_ZH[effect['event']]}经验+{_fmt(v)}"
    return text


def kind_of(entry: dict) -> str:
    ops = {e.get("op") for e in entry.get("effects", [])}
    if ops & {"add_sense", "multiply_sense"}:
        return "sense"
    if "add_technique" in ops:
        return "technique"
    return "special"


def _entry(name: str, catalog: dict | None):
    return lookup(catalog).get(name_key(name)) if catalog and isinstance(name, str) else None


def zh_name(name: str | None) -> str | None:
    """The Chinese 心得 name from the immersive translation table (agent/core/immersive_stage_effects.INSIGHTS)."""
    import unicodedata

    if not isinstance(name, str) or not name:
        return None

    from agent.core.immersive_stage_effects import INSIGHTS

    key = "".join(unicodedata.normalize("NFKC", name).split())
    zh = INSIGHTS.get(key)
    return zh if zh and zh != key else None


def insight_details(names, catalog: dict | None) -> list[dict]:
    """[{name, zh, stars, kind, short}] for the held 心得; unknown names keep only the name, unread slots (None) are
    skipped (a None crashed every frame live, 2026-12-18 audit)."""
    out = []
    for name in names or []:
        if not isinstance(name, str) or not name:
            continue
        entry = _entry(name, catalog)
        if entry is None:
            out.append({"name": name, "zh": zh_name(name), "stars": None, "kind": None, "short": None})
            continue
        out.append({"name": name, "zh": zh_name(name), "stars": entry.get("stars"), "kind": kind_of(entry),
                    "short": short_line(entry)})
    return out


def short_line(entry: dict) -> str | None:
    """The insight in one line, unconditional effects first so a condition never seems to cover them."""
    effects = sorted(entry.get("effects", []), key=lambda e: bool(e.get("when") or e.get("per")))
    return " · ".join(line for line in map(effect_line, effects) if line) or None


def insight_choices(catalog: dict | None) -> list[dict]:
    """Every catalogue 心得 as [{name, zh, stars, kind, short}], ★ high first then by name: the panel's pick list for a
    slot recognition missed (no typing)."""
    names = [item["name_ja"] for item in (catalog or {}).get("insights", []) if item.get("name_ja")]
    out = insight_details(names, catalog)
    return sorted(out, key=lambda d: (-(d["stars"] or 0), d["zh"] or d["name"]))


GOOD_OPS = {"merge_positions", "add_retriggers", "multiply_sense", "change_initial_hand_size", "change_hand_capacity"}
SKIP_OPS = {"cap_submitted_cards"}
FAMILIES = {
    "SL": {"merge": "ポジション：星と月", "boosters": ("ポジション：ステラ", "ポジション：ルーナ"), "ret_mul": "溢れる星と月"},
    "ON": {"merge": "ポジション：太陽と新星", "boosters": ("ポジション：ソール", "ポジション：ノヴァ"), "ret_mul": "眩い新星と太陽"},
}
_FAMILY_POS = {"SL": ("S", "L"), "ON": ("O", "N")}
_POS_JA = {"S": "ステラ", "L": "ルーナ", "O": "ソール", "N": "ノヴァ"}


def active_family(held_names) -> str | None:
    """Which position-merge suit family the held 心得 commit to: 'SL', 'ON', or None."""
    held = {name_key(n) for n in (held_names or ()) if isinstance(n, str) and n}
    scores = {}
    for fam, parts in FAMILIES.items():
        score = 2 * int(name_key(parts["merge"]) in held)
        score += sum(1 for name in parts["boosters"] if name_key(name) in held)
        score += int(name_key(parts["ret_mul"]) in held)
        scores[fam] = score
    if scores["SL"] > scores["ON"]:
        return "SL"
    if scores["ON"] > scores["SL"]:
        return "ON"
    return None


def family_tokens(held_names, unit: dict | None = None) -> list[str]:
    """Position names and idol aliases that belong to the committed suit family (for stage debuff rerolls)."""
    fam = active_family(held_names)
    if fam is None:
        return []
    tokens = [_POS_JA[p] for p in _FAMILY_POS[fam]]
    slots = (unit or {}).get("slots") if isinstance(unit, dict) else None
    if isinstance(slots, dict):
        for pos in _FAMILY_POS[fam]:
            slot = slots.get(pos)
            if isinstance(slot, dict):
                tokens.extend(a for a in (slot.get("idols") or ()) if isinstance(a, str) and a)
    return list(dict.fromkeys(tokens))


def verdict(entry: dict, *, build_role: str | None = None, role_target: str = "auto") -> tuple[str, str]:
    effects = entry.get("effects", [])
    ops = {e.get("op") for e in effects}
    if "cap_submitted_cards" in ops or any(e.get("op") == "change_confirm_limit" and e.get("value", 0) < 0 for e in effects):
        return "skip", "限制出牌，收益受限"
    if any(e.get("op") == "change_exchange_limit" and e.get("value", 0) <= -5 for e in effects):
        return "skip", "大幅削减换牌，稳定性差"
    if "allow_straight_rank_gap" in ops:
        if build_role == "straight" or (role_target == "auto" and build_role is None):
            return "good", "顺子可跳点"
        return "skip", "仅限顺子"
    if any(e.get("op") == "change_confirm_limit" and e.get("value", 0) > 0 for e in effects):
        return "good", "确定次数增加"
    roles = {r for e in effects if e.get("op") == "set_role_size" for r in e.get("roles", [])}
    if "flush" in roles and build_role in (None, "flush"):
        return "good", "同花更容易成立"
    if "straight" in roles and build_role == "straight":
        return "good", "顺子更容易成立"
    # Archetype-aware multipliers (Design): never reject non-Flush multipliers unconditionally.
    if "multiply_sense" in ops:
        for e in effects:
            if e.get("op") != "multiply_sense":
                continue
            when = e.get("when") or {}
            if when.get("submitted_card_count", {}).get("lte", 99) <= 3:
                return "ok", "限 3 张以内"
            if "role_contains_positions" in when:
                return ("ok", "非同花倍率") if build_role == "flush" else ("good", "四位置全含倍率")
            role_any = when.get("role_contains_any") or []
            if role_any == ["full_house"]:
                return ("good", "葫芦倍率") if build_role in (None, "full_house") else ("ok", "葫芦向倍率")
            if role_any == ["straight"]:
                return ("good", "顺子倍率") if build_role in (None, "straight") else ("ok", "顺子向倍率")
            if role_any == ["two_pair"]:
                return ("good", "两对/葫芦倍率") if build_role == "full_house" else ("ok", "非同花倍率")
            if role_any == ["flush"]:
                return ("good", "同花倍率") if build_role in (None, "flush") else ("ok", "同花向倍率")
    if any(e.get("op") == "add_sense" and (e.get("per") or {}).get("unit") == "scoring_card"
           and (e.get("per") or {}).get("position") for e in effects):
        return ("good", "位置套装感性") if build_role in (None, "flush") else ("ok", "位置套装")
    if any(e.get("op") == "add_sense" and (e.get("per") or {}).get("unit") == "scoring_card"
           and (e.get("per") or {}).get("rank_class") == "number" for e in effects):
        return "good", "数字牌感性"
    if any((e.get("per") or {}).get("unit") == "same_rank_as_previous_scoring_event" for e in effects):
        return ("good", "同点数联动加成") if build_role in (None, "full_house") else ("ok", "同点数联动")
    if any("full_house" in ((e.get("when") or {}).get("role_contains_any") or ())
           and ((e.get("op") == "add_sense" and e.get("value", 0) >= 10)
                or (e.get("op") == "add_technique" and e.get("value", 0) >= 100))
           for e in effects):
        return ("good", "葫芦加成") if build_role in (None, "full_house") else ("ok", "葫芦向加成")
    if any("straight" in ((e.get("when") or {}).get("role_contains_any") or ())
           and ((e.get("op") == "add_sense" and e.get("value", 0) >= 10)
                or (e.get("op") == "add_technique" and e.get("value", 0) >= 100))
           for e in effects):
        return ("good", "顺子加成") if build_role in (None, "straight") else ("ok", "顺子向加成")
    if any("flush" in ((e.get("when") or {}).get("role_contains_any") or ())
           and ((e.get("op") == "add_sense" and e.get("value", 0) >= 10)
                or (e.get("op") == "add_technique" and e.get("value", 0) >= 100))
           for e in effects):
        return ("good", "同花加成") if build_role in (None, "flush") else ("ok", "同花向加成")
    if ops & GOOD_OPS:
        return "good", "核心机制"
    sense = max((e.get("value", 0) for e in effects if e.get("op") == "add_sense" and not e.get("when")), default=0)
    technique = max((e.get("value", 0) for e in effects if e.get("op") == "add_technique" and not e.get("when")), default=0)
    if sense >= 6 or technique >= 40:
        return "good", "加分高"
    if sense or technique:
        return "ok", "加分"
    return "ok", "辅助"


def insight_rank(entry: dict, held_names=(), *, build_role: str | None = None,
                 role_target: str = "auto") -> tuple[int, bool]:
    """(rank, is_multiplier) for the active archetype (flush / full_house / straight / uncommitted)."""
    key = name_key(entry.get("name_ja") or "")
    held = {name_key(n) for n in (held_names or ()) if isinstance(n, str) and n}
    fam = active_family(held_names)
    eff_role = build_role
    if eff_role is None and role_target in ("flush", "full_house", "straight"):
        eff_role = role_target
    if eff_role is None and fam is not None:
        eff_role = "flush"

    # Position-merge suit family synergy applies to Flush builds (and uncommitted default).
    if eff_role in (None, "flush"):
        for f, parts in FAMILIES.items():
            merge_k = name_key(parts["merge"])
            booster_ks = {name_key(b) for b in parts["boosters"]}
            ret_k = name_key(parts["ret_mul"])
            if key == merge_k or key in booster_ks or key == ret_k:
                if fam is not None and f != fam:
                    return 0, False
                if key == merge_k:
                    return 6, False
                if key in booster_ks:
                    return (6 if fam == f else 4), False
                return (6 if fam == f else 4), True

    tier, _ = verdict(entry, build_role=eff_role, role_target=role_target)
    if tier == "skip":
        return 0, False
    if tier == "ok":
        return 1, False
    effects = entry.get("effects", [])
    ops = {e.get("op") for e in effects}
    is_mul = "multiply_sense" in ops
    if any(e.get("op") == "add_retriggers" and (e.get("per") or {}).get("rank_class") == "number" for e in effects):
        return 7, True

    if eff_role == "full_house":
        if key in {name_key(n) for n in ("シナジー共鳴", "フルポジション", "背水の陣")}:
            return 6, True
        if key in {name_key(n) for n in ("ゆとりと調和", "シンメトリー", "SOL!LOQUY", "分景", "アンコール")}:
            return 5, is_mul
        if any(e.get("op") == "add_technique" and e.get("value", 0) >= 40
               and (e.get("per") or {}).get("rank_class") == "number" for e in effects):
            return 5, False
        if any(e.get("op") == "add_sense" and (e.get("per") or {}).get("unit") == "scoring_card"
               and (e.get("per") or {}).get("rank_class") == "number" for e in effects):
            return (5 if name_key("ダブルアピール") in held else 4), False
        if key in {name_key(n) for n in ("重要な一歩目", "残光", "カーテンコールの奇跡", "ボーナスシナジー",
                                        "ふたつの共鳴", "二重のアンサンブル", "三重奏のシンクロ")}:
            return 4, is_mul
        if key in {name_key(n) for n in ("自慢の引き出し", "描くベストプラン", "２８３の絆", "心を重ねて",
                                        "天性のセンス", "もっとリトライ！", "交錯するファンサービス")}:
            return 3, is_mul
        return 2, is_mul

    if eff_role == "straight":
        if key in {name_key(n) for n in ("流麗メロディ", "フルポジション", "背水の陣")}:
            return 6, True
        if key in {name_key(n) for n in ("流れるようなモーション", "Heavy,Heavy Rain", "繋がる心",
                                        "間を埋めるアドリブ", "流れるような熱視線", "アンコール")}:
            return 5, is_mul
        if any(e.get("op") == "add_technique" and e.get("value", 0) >= 40
               and (e.get("per") or {}).get("rank_class") == "number" for e in effects):
            return 5, False
        if any(e.get("op") == "add_sense" and (e.get("per") or {}).get("unit") == "scoring_card"
               and (e.get("per") or {}).get("rank_class") == "number" for e in effects):
            return (5 if name_key("ダブルアピール") in held else 4), False
        if key in {name_key(n) for n in ("重要な一歩目", "残光", "カーテンコールの奇跡", "ボーナスシナジー", "ふたつの共鳴")}:
            return 4, is_mul
        if key in {name_key(n) for n in ("自慢の引き出し", "描くベストプラン", "２８３の絆", "心を重ねて",
                                        "天性のセンス", "もっとリトライ！")}:
            return 3, is_mul
        return 2, is_mul

    # Flush / uncommitted default (preserves existing S4 Flush tier contract and elevates key FH/Straight cornerstones).
    if key in (name_key("完璧な統一感"), name_key("背水の陣")):
        return 6, True
    if eff_role is None and key in {name_key(n) for n in ("シナジー共鳴", "フルポジション", "流麗メロディ")}:
        return 6, True
    if eff_role is None and key in {name_key(n) for n in ("ゆとりと調和", "シンメトリー", "SOL!LOQUY",
                                                         "流れるようなモーション", "Heavy,Heavy Rain", "間を埋めるアドリブ")}:
        return 5, is_mul
    if any(e.get("op") == "add_technique" and e.get("value", 0) >= 40
           and (e.get("per") or {}).get("rank_class") == "number" for e in effects):
        return 5, False
    if key == name_key("アンコール"):
        return 5, True
    if any(e.get("op") == "add_sense" and (e.get("per") or {}).get("unit") == "scoring_card"
           and (e.get("per") or {}).get("rank_class") == "number" for e in effects):
        return (5 if name_key("ダブルアピール") in held else 4), False
    if key in (name_key("重要な一歩目"), name_key("残光")):
        return 4, True
    if key in {name_key(n) for n in ("繋がる心", "カーテンコールの奇跡", "ボーナスシナジー", "ふたつの共鳴")}:
        return 4, is_mul
    if key in {name_key(n) for n in ("自慢の引き出し", "描くベストプラン", "ゆとりと調和", "Grow to Glow",
                                    "流れるような熱視線", "輝くワントーン", "２８３の絆", "心を重ねて",
                                    "天性のセンス", "シナジー共鳴", "もっとリトライ！", "Heavy,Heavy Rain")}:
        return 3, is_mul
    return 2, is_mul


def learn_advice(name: str | None, session: dict, catalog: dict | None, *, slots: int | None = None,
                 strategy: dict | None = None) -> dict | None:
    """Verdict for the 心得 the 自主練 page describes; None when nothing is described or it is not in the catalogue."""
    entry = _entry(name, catalog) if name else None
    if entry is None:
        return None
    held_raw = [n for n in session.get("insights", []) if isinstance(n, str) and n]
    held = [name_key(n) for n in held_raw]
    from agent.core.stage283_roles import resolve_build_role, role_target_of
    role_target = role_target_of((strategy or {}).get("role_target"), default="auto")
    build_role = resolve_build_role(session, role_target)
    if build_role is None and strategy is None and active_family(held_raw) is not None:
        build_role = "flush"
    lines = [line for line in map(effect_line, entry.get("effects", [])) if line]
    short = " · ".join(lines) or None
    tier, reason = verdict(entry, build_role=build_role, role_target=role_target)
    rank, multiply = insight_rank(entry, held_raw, build_role=build_role, role_target=role_target)
    if rank == 0 and tier != "skip":
        tier, reason = "skip", "与当前位置套装冲突"
    base = {"name": name, "zh": zh_name(name), "tier": tier, "rank": rank, "multiply": multiply,
            "short": short, "build_role": build_role}
    if name_key(name) in held:
        return dict(base, verdict="skip", reason="已持有")
    count = session.get("insight_count")
    count = count if isinstance(count, int) else len(held)
    if entry["id"] == "bonus_synergy" and (session.get("deck") or {}).get("bonus_cards", 0) < 8:
        return dict(base, verdict="skip", tier="skip", rank=0, reason="尚未确认有 8 张加成牌")
    from agent.core.stage283_value import MIN_UPGRADE, gains
    full = count >= (slots or DEFAULT_SLOTS)
    if tier != "skip" and len(held) == count:
        if entry["id"] == "two_star_resonance" and all(_entry(n, catalog) for n in held_raw):
            stars = sum(_entry(n, catalog)["stars"] == 2 for n in held_raw)
            if stars < 3:
                return dict(base, tier="skip", verdict="skip", rank=0, reason="二星心得不足 3 个")
        eval_role = build_role or "mixed"
        comparisons = gains(held_raw, name, full=full, deck=session.get("deck"), season=session.get("season"),
                            role=eval_role)
        if comparisons:
            slot, gain = max(comparisons, key=lambda pair: pair[1])
            base["gain"] = gain
            if full:
                if gain < MIN_UPGRADE:
                    return dict(base, verdict="full", reason="保留现有搭配")
                replaced = held_raw[slot]
                return dict(base, verdict="full", replace=replaced,
                            reason=f"替换「{zh_name(replaced) or replaced}」 · 样例得分约+{gain:g}%")
            if gain > 0:
                reason = f"样例得分约+{gain:g}%"
            elif gain < 0:
                return dict(base, verdict="skip", reason=f"样例得分约{gain:g}%")
    if full:
        return dict(base, verdict="full", reason=reason if tier == "skip" else "心得栏已满")
    return dict(base, verdict=tier, reason=reason)


RANK_SETTLED = 5
TIER_VALUE = {"skip": 0, "ok": 1, "good": 2}
