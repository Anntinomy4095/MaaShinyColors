"""Analyze Spine 3.6 chibi models for Level 1–4 wardrobe dress-up feasibility.

Strictly read-only over parsed skeleton JSON dicts. Any model or accessory whose
geometry crosses the neck/head bone boundary or breaks the shared head contract
is marked infeasible so the UI forbids selecting it.
"""
from __future__ import annotations

import re

EXTRA_CASUAL_KINDS = ("casual-extra-3", "casual-extra-4")
FES_KINDS = ("fes-extra-1", "fes-extra-2", "fes-extra-3", "fes-extra-4", "fes-extra-5", "fes-extra-6", "fes-cb")
FES_ALL_KINDS = ("idol-road", *FES_KINDS)

EXPECTED_HEAD_PARENT = "neck"
EXPECTED_HEAD_X = 23.4
EXPECTED_HEAD_Y = 0.1
HEAD_POS_TOL = 1.0
HEAD_SCALE_TOL = 0.05

EXCLUDED_PIGEON_SLOTS = frozenset({"body_Pchan", "wing_L", "wing_R"})
IDENTITY_SLOT_PREFIXES = (
    "head", "face", "mouth", "eye", "eyebrow", "hair_",
    "mole", "ear2", "sweat", "chewing_gum", "body_Pchan", "wing_L", "wing_R",
)

# Exact safe Level-4 detachable accessory categories (matched inside head subtree only).
ACCESSORY_RULES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("hat", "帽子", re.compile(r"^(hat|cap)(_|$|\d)", re.IGNORECASE)),
    ("glasses", "眼镜", re.compile(r"^(item_glass|glass|megane)", re.IGNORECASE)),
    ("earring", "耳饰", re.compile(r"^(pierce|earring)(_|$|\d)", re.IGNORECASE)),
    ("hairpin", "发饰", re.compile(r"^(hairpin|heapin|pin|ribbon)(_|$|\d)", re.IGNORECASE)),
)


def _model_category(kind: str) -> str:
    if kind == "staff":
        return "staff"
    if kind in FES_ALL_KINDS:
        return "fes"
    return "casual"


def _active_skins(skeleton: dict) -> dict[str, dict]:
    skins = skeleton.get("skins") or {}
    merged: dict[str, dict] = {}
    # Same attachment priority as resolveSkin in chibi-actor.js. Spine falls back to default last.
    primary = "normal" if "normal" in skins else "default" if "default" in skins else next(iter(skins), None)
    order = (primary, "normal_j", "reverse", "reverse_j", *(k for k in skins if k != "default"), "default")
    for skin_name in dict.fromkeys(order):
        skin_map = skins.get(skin_name)
        if not isinstance(skin_map, dict):
            continue
        for slot_name, attachments in skin_map.items():
            if isinstance(attachments, dict):
                for name, attachment in attachments.items():
                    if attachment is not None:
                        merged.setdefault(slot_name, {}).setdefault(name, attachment)
    return merged


def _slot_bones(attachments: dict, skins: dict, slot_name: str, bone_names: list[str]) -> set[str]:
    used: set[str] = set()
    for item in attachments.values():
        if not isinstance(item, dict):
            continue
        source = item
        if item.get("type") == "linkedmesh":
            parent_skin = item.get("skin", "default")
            parent_name = item.get("parent")
            resolved = (skins.get(parent_skin) or {}).get(slot_name, {}).get(parent_name)
            if isinstance(resolved, dict):
                source = resolved
        if source.get("type") != "mesh":
            continue
        uvs = source.get("uvs") or []
        vertices = source.get("vertices") or []
        if not uvs or len(vertices) <= len(uvs):
            continue
        pos = 0
        count = len(uvs) // 2
        for _ in range(count):
            if pos >= len(vertices):
                break
            weights = int(vertices[pos])
            pos += 1
            for _ in range(weights):
                if pos + 3 >= len(vertices):
                    break
                bone_idx = int(vertices[pos])
                if 0 <= bone_idx < len(bone_names):
                    used.add(bone_names[bone_idx])
                pos += 4
    return used


def _accessory_category(slot_name: str) -> tuple[str, str] | None:
    lowered = slot_name.lower()
    if lowered == "ear":
        return None
    if any(lowered.startswith(prefix) for prefix in IDENTITY_SLOT_PREFIXES):
        return None
    for cat, label, pattern in ACCESSORY_RULES:
        if pattern.match(slot_name):
            return cat, label
    return None


def analyze_wardrobe_model(
    skeleton: dict,
    kind: str,
    dress_name: str | None = None,
    idol_key: str | None = None,
) -> dict:
    """Compute strict feasibility metadata for a single Spine visitor skeleton."""
    category = _model_category(kind)
    bones = skeleton.get("bones") or []
    bone_map = {b["name"]: b for b in bones if isinstance(b, dict) and "name" in b}
    bone_names = [b.get("name", "") for b in bones]

    head_bone = bone_map.get("head")
    head_contract_ok = False
    if head_bone is not None:
        head_contract_ok = (
            head_bone.get("parent") == EXPECTED_HEAD_PARENT
            and abs(float(head_bone.get("x", 0.0)) - EXPECTED_HEAD_X) <= HEAD_POS_TOL
            and abs(float(head_bone.get("y", 0.0)) - EXPECTED_HEAD_Y) <= HEAD_POS_TOL
            and abs(float(head_bone.get("scaleX", 1.0)) - 1.0) <= HEAD_SCALE_TOL
            and abs(float(head_bone.get("scaleY", 1.0)) - 1.0) <= HEAD_SCALE_TOL
        )

    # All bones strictly inside the `head` subtree (including `head` itself).
    head_bones: set[str] = set()
    if "head" in bone_map:
        for name in bone_map:
            cur = name
            seen: set[str] = set()
            while cur and cur not in seen:
                if cur == "head":
                    head_bones.add(name)
                    break
                seen.add(cur)
                cur = bone_map.get(cur, {}).get("parent")

    skins = skeleton.get("skins") or {}
    active = _active_skins(skeleton)
    slots = skeleton.get("slots") or []

    # Determine first body slot index to split head slots into back (e.g. hair_B) vs front.
    first_body_index = len(slots)
    body_index = next((i for i, s in enumerate(slots) if s.get("name") == "body"), None)
    if body_index is not None:
        first_body_index = body_index
    else:
        for i, s in enumerate(slots):
            sname = s.get("name", "")
            if sname in active and sname != "shadow" and s.get("bone") not in head_bones:
                first_body_index = i
                break

    body_slots: list[str] = []
    head_back_slots: list[str] = []
    head_front_slots: list[str] = []
    head_cross_slots: list[str] = []

    for i, slot in enumerate(slots):
        sname = slot.get("name")
        bname = slot.get("bone")
        if not sname or sname not in active:
            continue
        in_head = bname in head_bones
        if in_head:
            if idol_key == "mano" and sname in EXCLUDED_PIGEON_SLOTS:
                continue
            used = _slot_bones(active[sname], skins, sname, bone_names)
            if any(ub not in head_bones for ub in used):
                head_cross_slots.append(sname)
            if i < first_body_index:
                head_back_slots.append(sname)
            else:
                head_front_slots.append(sname)
        else:
            body_slots.append(sname)

    animations = skeleton.get("animations") or {}
    idle_name = "vocal_wait" if category == "staff" else "wait"
    has_idle = idle_name in animations

    # Body feasibility.
    if category == "staff":
        can_body = False
        body_reason = "叶月不支持混搭"
    elif not head_contract_ok:
        can_body = False
        body_reason = "与其他服装不兼容"
    elif not has_idle:
        can_body = False
        body_reason = "缺少待机动作"
    elif not body_slots:
        can_body = False
        body_reason = "没有可替换的服装"
    else:
        can_body = True
        body_reason = None

    # Head feasibility.
    active_head_set = set(head_back_slots) | set(head_front_slots)
    if category == "staff":
        can_head = False
        head_reason = "叶月不支持混搭"
    elif not head_contract_ok:
        can_head = False
        head_reason = "与其他服装不兼容"
    elif not has_idle:
        can_head = False
        head_reason = "缺少待机动作"
    elif "head" not in active_head_set:
        can_head = False
        head_reason = "没有可替换的头部"
    elif not any(s.startswith("hair_") for s in active_head_set):
        can_head = False
        head_reason = "没有可替换的发型"
    elif head_cross_slots:
        can_head = False
        head_reason = "这套发型不能单独替换"
    else:
        can_head = True
        head_reason = None

    # Level-4 detachable accessories inside head subtree only.
    grouped: dict[str, dict] = {}
    back_set = set(head_back_slots)
    cross_set = set(head_cross_slots)
    for sname in (*head_back_slots, *head_front_slots):
        matched = _accessory_category(sname)
        if matched is None:
            continue
        cat, label = matched
        entry = grouped.setdefault(cat, {
            "category": cat,
            "label": label,
            "slots": [],
            "backSlots": [],
            "frontSlots": [],
            "_cross": False,
        })
        if sname not in entry["slots"]:
            entry["slots"].append(sname)
            if sname in back_set:
                entry["backSlots"].append(sname)
            else:
                entry["frontSlots"].append(sname)
            if sname in cross_set:
                entry["_cross"] = True

    accessories: list[dict] = []
    for cat, _, _ in ACCESSORY_RULES:
        entry = grouped.get(cat)
        if entry is None:
            continue
        has_cross = entry.pop("_cross")
        if has_cross:
            entry["canToggle"] = False
            entry["canOverlay"] = False
            entry["reason"] = "这件头饰不能单独替换"
        else:
            entry["canToggle"] = True
            entry["canOverlay"] = bool(can_head)
            entry["reason"] = None if can_head else head_reason
        accessories.append(entry)

    return {
        "category": category,
        "dressName": dress_name,
        "canBody": can_body,
        "bodyReason": body_reason,
        "canHead": can_head,
        "headReason": head_reason,
        "headBackSlots": head_back_slots,
        "headFrontSlots": head_front_slots,
        "accessories": accessories,
    }
