"""Compare local visitor rigs and atlas regions. Read data only, never execute JS or export artwork."""
from __future__ import annotations

import argparse
from collections import Counter
from itertools import combinations
import json
from pathlib import Path

import numpy as np
from PIL import Image

if __package__:
    from .ui_office_native import CASUAL_ORDERS, KEYS, casual_card_id
else:
    from ui_office_native import CASUAL_ORDERS, KEYS, casual_card_id

ROOT = Path(__file__).resolve().parents[1] / "ui/game-assets/office-native"
CLIPS = ("wait", "ok", "talk_ok_02", "pr")
PARTS = {
    "hair": ("hair_",), "front": ("hair_F",), "side": ("hair_L", "hair_R"), "back": ("hair_B",),
    "top": ("hair_T",), "hat": ("hat",), "hairpin": ("hairpin",), "earring": ("pierce", "earring"),
    "collar": ("collar",), "jacket": ("jacket",), "bag": ("bag",), "ribbon": ("ribbon",),
    "cuff": ("cuff_",), "leg": ("leg_",), "pants": ("pants_",), "shoes": ("shoe", "boot"),
    "skirt": ("skirt",), "eye": ("eye_",), "mouth": ("mouth",), "head": ("head",),
    "body": ("body",), "arm": ("arm_",),
}
COMPARE = {k: PARTS[k] for k in ("hair", "front", "back", "side", "head", "eye", "mouth", "body", "arm", "leg",
                                  "hat", "earring", "collar", "cuff", "bag")}
COMPARE["hair_and_head"] = ("hair_", "head")


def _data(path):
    # ui_office_native.write_module writes a JSON literal. index.js also has a runtime declaration.
    _, marker, payload = path.read_text(encoding="utf-8").partition("export default ")
    if not marker:
        raise ValueError(f"缺少模型数据：{path.name}")
    return json.loads(payload.strip().removesuffix(";"))


def _atlas(text):
    """Region names and packing metadata of the single-page Spine 3.6 visitor atlases."""
    out, region = {}, None
    for line in text.splitlines():
        if not line.strip():
            continue
        if line[0].isspace():
            if region is None:
                raise ValueError("图集区域名称缺失")
            field, value = line.strip().split(": ", 1)
            if field == "rotate":
                region[field] = value == "true"
            elif field in ("xy", "size", "orig", "offset"):
                region[field] = tuple(map(int, value.split(",")))
        elif ":" not in line and not line.endswith(".png"):
            region = out[line] = {}
    return out


def _pixels(page, region):
    x, y = region["xy"]
    w, h = region["size"]
    rotated = region["rotate"]
    raw = page[y:y + (w if rotated else h), x:x + (h if rotated else w)]
    pixels = np.rot90(raw, -1) if rotated else raw
    if min(x, y) < 0 or min(w, h) <= 0 or pixels.shape[:2] != (h, w):
        raise ValueError("图集区域越界")
    return pixels


def _bindings(attachment, bones):
    """Resolve each weighted mesh vertex's bone indices by name. Keep coordinates and weights for comparison."""
    vertices = attachment.get("vertices", [])
    if attachment.get("type") != "mesh" or len(vertices) == len(attachment["uvs"]):
        return vertices, set()
    data, names, pos = [], set(), 0
    for _ in range(len(attachment["uvs"]) // 2):
        n = vertices[pos]
        pos += 1
        data.append(n)
        for _ in range(n):
            name = bones[vertices[pos]]["name"]
            names.add(name)
            data.extend([name, *vertices[pos + 1:pos + 4]])
            pos += 4
    if pos != len(vertices):
        raise ValueError("网格权重与顶点数量不符")
    return data, names


def _part(skeleton, prefix, atlas, page):
    """Describe a group on the current 'normal' skin, including default fallback and linked mesh parents."""
    slots = [s for s in skeleton["slots"] if s["name"].startswith(prefix)]
    skins = skeleton["skins"]
    names = {s["name"] for s in slots}
    drivers = {s["bone"] for s in slots}
    bones = {b["name"]: b for b in skeleton["bones"]}
    bindings, regions, shapes, pixels = {}, {}, {}, {}
    for slot in sorted(names):
        active = {**skins["default"].get(slot, {}), **skins["normal"].get(slot, {})}
        for key, item in active.items():
            path = item.get("path") or item.get("name") or key
            region = atlas[path]
            ref = (slot, key)
            pixels[ref] = _pixels(page, region)
            regions[ref] = (region["orig"], region["size"], region["offset"])
            source = item
            if item.get("type") == "linkedmesh":
                source = skins[item.get("skin", "default")][slot][item["parent"]]
            vertices, parents = _bindings(source, skeleton["bones"])
            drivers.update(parents)
            bindings[ref] = (item.get("type", "region"), item.get("parent"), item.get("skin"), item.get("deform", True))
            shapes[ref] = ({k: v for k, v in source.items() if k not in ("name", "path", "vertices")}, vertices)
    for name in tuple(drivers):
        while parent := bones[name].get("parent"):
            drivers.add(parent)
            name = parent
    deform = any(names.intersection(affected) for clip in CLIPS
                 for affected in skeleton["animations"][clip].get("deform", {}).values())
    return {"names": names, "slots": slots, "bindings": bindings, "bones": {n: bones[n] for n in drivers},
            "shapes": shapes, "regions": regions, "pixels": pixels, "deform": deform}


def _compare(a, b):
    # This conservative screen assumes the destination rig and mesh stay unchanged.
    if not a["pixels"] or not b["pixels"]:
        return "empty"
    for field in ("names", "slots", "bindings", "bones", "shapes", "regions"):
        if a[field] != b[field]:
            return field
    for key, left in a["pixels"].items():
        right = b["pixels"][key]
        if not np.array_equal(left, right):
            return "different_pixels"
    return "same_pixels"


def _alpha_change(a, b):
    """Largest per-region percentage with an alpha change of at least 32/255. No style inference."""
    return round(100 * max(np.mean(np.abs(left[..., 3].astype(np.int16) - b["pixels"][key][..., 3]) >= 32)
                           for key, left in a["pixels"].items()), 3)


def audit(root):
    index = _data(root / "index.js")
    parts, traits = Counter(), Counter()
    groups = {name: Counter() for name in COMPARE}
    pairs, missing, stale = [], [], []
    for idol in KEYS:
        models = []
        for kind in CASUAL_ORDERS:
            entry = index.get(idol, {}).get("models", {}).get(kind)
            if not entry or not (root / entry["module"]).is_file():
                missing.append(f"{idol}/{kind}")
                continue
            if entry["cardId"] != casual_card_id(idol, kind):
                stale.append(f"{idol}/{kind}")
                continue
            model = _data(root / entry["module"])
            skeleton = model["skeleton"]
            atlas = _atlas(model["atlas"])
            (page_ref,) = model["pages"]
            if not (root / page_ref["src"]).is_file():
                missing.append(f"{idol}/{kind}")
                continue
            with Image.open(root / page_ref["src"]) as image:
                page = np.asarray(image.convert("RGBA"))
            active = {slot for skin in ("default", "normal") for slot, items in skeleton["skins"][skin].items() if items}
            parts.update(name for name, prefix in PARTS.items() if any(s.startswith(prefix) for s in active))
            info = {name: _part(skeleton, prefix, atlas, page) for name, prefix in COMPARE.items()}
            hair = info["hair"]
            traits["models"] += 1
            traits["mesh"] += any(b[0] == "mesh" for b in hair["bindings"].values())
            traits["linked"] += any(b[0] == "linkedmesh" for b in hair["bindings"].values())
            traits["deform"] += hair["deform"]
            models.append((entry["cardId"], info))
        for (a, left), (b, right) in combinations(models, 2):
            result = {name: _compare(left[name], right[name]) for name in groups}
            for name, issue in result.items():
                groups[name][issue] += 1
            changes = {name: _alpha_change(left[name], right[name]) for name, status in result.items()
                       if status in ("different_pixels", "same_pixels")}
            pairs.append({"idol": idol, "cards": [a, b], **result, "alpha_change_pct": changes})
    return {"parts": {name: parts[name] for name in PARTS}, "traits": traits, "first_difference": groups,
            "missing": missing, "stale": stale, "pairs": pairs}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--pairs", action="store_true", help="列出每对卡的首个差异")
    args = parser.parse_args()
    report = audit(args.root)
    if not args.pairs:
        report["pairs"] = len(report["pairs"])
    print(json.dumps(report, indent=2, ensure_ascii=False))
