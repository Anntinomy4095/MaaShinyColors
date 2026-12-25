"""Level 1–4 chibi wardrobe feasibility analyzer and pure JS rules tests."""
from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import unittest

from tools.office_wardrobe_audit import analyze_wardrobe_model

ROOT = Path(__file__).resolve().parents[1]


def _base_skeleton(*, head_x=23.4, head_y=0.1, extra_bones=(), extra_slots=(), extra_normal=None,
                   anims=("wait", "ok"), include_hair=True):
    bones = [
        {"name": "root"},
        {"name": "neck", "parent": "root"},
        {"name": "head", "parent": "neck", "x": head_x, "y": head_y, "scaleX": 1, "scaleY": 1},
        {"name": "hair_F", "parent": "head"},
        *extra_bones,
    ]
    slots = [
        {"name": "shadow", "bone": "root"},
        {"name": "hair_B", "bone": "head"},
        {"name": "body", "bone": "root"},
        {"name": "head", "bone": "head"},
        {"name": "hair_F", "bone": "hair_F"},
        *extra_slots,
    ]
    normal = {
        "shadow": {"shadow": {"type": "region"}},
        "body": {"body": {"type": "region"}},
        "head": {"head": {"type": "region"}},
        **(extra_normal or {}),
    }
    if include_hair:
        normal["hair_B"] = {"hair_B": {"type": "region"}}
        normal["hair_F"] = {"hair_F": {"type": "region"}}
    return {
        "bones": bones,
        "slots": slots,
        "skins": {"default": {}, "normal": normal},
        "animations": {name: {} for name in anims},
    }


class WardrobeAnalyzerTests(unittest.TestCase):
    def test_skin_fallback_uses_primary_and_recovers_missing_hair(self):
        from tools.office_wardrobe_audit import _active_skins
        skel = _base_skeleton()
        skins = skel["skins"]
        skins["reverse"] = {"hair_F": skins["normal"].pop("hair_F"), "head": {"head": {"type": "other"}}}
        skins["default"] = {"hair_F": {"hair_F": {"type": "other"}}}
        active = _active_skins(skel)
        self.assertEqual(active["hair_F"]["hair_F"]["type"], "region")
        self.assertEqual(active["head"]["head"]["type"], "region")

    def test_valid_casual_and_fes_models_extract_safe_accessories(self):
        skel = _base_skeleton(
            extra_slots=[
                {"name": "hat", "bone": "head"},
                {"name": "item_glass", "bone": "head"},
                {"name": "pierce_L", "bone": "head"},
                {"name": "hairpin_R", "bone": "head"},
                {"name": "mole", "bone": "head"},
                {"name": "ear", "bone": "head"},
                {"name": "sweat", "bone": "head"},
            ],
            extra_normal={
                "hat": {"hat": {"type": "region"}},
                "item_glass": {"item_glass": {"type": "region"}},
                "pierce_L": {"pierce_L": {"type": "region"}},
                "hairpin_R": {"hairpin_R": {"type": "region"}},
                "mole": {"mole": {"type": "region"}},
                "ear": {"ear": {"type": "region"}},
                "sweat": {"sweat": {"type": "region"}},
            },
        )
        casual = analyze_wardrobe_model(skel, "casual-extra-3", dress_name="【花风】真乃", idol_key="mano")
        self.assertEqual(casual["category"], "casual")
        self.assertTrue(casual["canHead"])
        self.assertTrue(casual["canBody"])
        self.assertEqual(casual["headBackSlots"], ["hair_B"])
        self.assertIn("hat", casual["headFrontSlots"])
        cats = [a["category"] for a in casual["accessories"]]
        self.assertEqual(cats, ["hat", "glasses", "earring", "hairpin"])
        for acc in casual["accessories"]:
            self.assertTrue(acc["canToggle"])
            self.assertTrue(acc["canOverlay"])

        fes = analyze_wardrobe_model(skel, "fes-extra-1", dress_name="【星】真乃", idol_key="mano")
        self.assertEqual(fes["category"], "fes")
        self.assertTrue(fes["canHead"])
        self.assertTrue(fes["canBody"])

    def test_mano_pigeon_slots_are_excluded_from_head_layers(self):
        skel = _base_skeleton(
            extra_slots=[
                {"name": "body_Pchan", "bone": "head"},
                {"name": "wing_L", "bone": "head"},
                {"name": "wing_R", "bone": "head"},
            ],
            extra_normal={
                "body_Pchan": {"body_Pchan": {"type": "region"}},
                "wing_L": {"wing_L": {"type": "region"}},
                "wing_R": {"wing_R": {"type": "region"}},
            },
        )
        mano = analyze_wardrobe_model(skel, "cb", idol_key="mano")
        for s in ("body_Pchan", "wing_L", "wing_R"):
            self.assertNotIn(s, mano["headFrontSlots"])
            self.assertNotIn(s, mano["headBackSlots"])

    def test_cross_boundary_earphone_forbids_head_and_accessory(self):
        skel = _base_skeleton(
            extra_bones=[{"name": "earphone_body", "parent": "root"}],
            extra_slots=[{"name": "earphone_01", "bone": "head"}],
            extra_normal={
                "earphone_01": {
                    "earphone_01": {
                        "type": "mesh",
                        "uvs": [0, 0, 1, 0, 1, 1],
                        "vertices": [1, 4, 0, 0, 1, 1, 2, 0, 0, 1, 1, 2, 0, 0, 1],
                    }
                }
            },
        )
        res = analyze_wardrobe_model(skel, "cb", idol_key="mikoto")
        self.assertFalse(res["canHead"])
        self.assertTrue(res["canBody"])
        self.assertIn("不能单独替换", res["headReason"])

    def test_cross_boundary_hat_forbids_toggle_and_overlay(self):
        skel = _base_skeleton(
            extra_bones=[{"name": "neck_tie", "parent": "root"}],
            extra_slots=[{"name": "hat", "bone": "head"}],
            extra_normal={
                "hat": {
                    "hat": {
                        "type": "mesh",
                        "uvs": [0, 0, 1, 0, 1, 1],
                        "vertices": [1, 4, 0, 0, 1, 1, 2, 0, 0, 1, 1, 2, 0, 0, 1],
                    }
                }
            },
        )
        res = analyze_wardrobe_model(skel, "casual-extra-1", idol_key="toru")
        self.assertFalse(res["canHead"])
        hat = res["accessories"][0]
        self.assertFalse(hat["canToggle"])
        self.assertFalse(hat["canOverlay"])

    def test_non_standard_head_offset_and_staff_are_forbidden(self):
        bad_offset = _base_skeleton(head_x=30.0)
        res_bad = analyze_wardrobe_model(bad_offset, "cb")
        self.assertFalse(res_bad["canHead"])
        self.assertFalse(res_bad["canBody"])

        staff = _base_skeleton(anims=("vocal_wait",))
        res_staff = analyze_wardrobe_model(staff, "staff", idol_key="hazuki")
        self.assertEqual(res_staff["category"], "staff")
        self.assertFalse(res_staff["canHead"])
        self.assertFalse(res_staff["canBody"])


@unittest.skipUnless(shutil.which("node"), "node not installed")
class WardrobeJsRulesTests(unittest.TestCase):
    def test_validation_overlay_masking_persistence_and_random_mix(self):
        script = """
import assert from "node:assert/strict";
import {
  buildWardrobeCatalog,
  validateWardrobeSelection,
  loadSavedWardrobe,
  saveWardrobe,
  clearWardrobe,
  randomValidMix,
  arrivalOutfit,
} from "./ui/components/chibi-wardrobe.js";

const store = new Map();
globalThis.localStorage = {
  getItem: k => store.get(k) ?? null,
  setItem: (k, v) => store.set(k, v),
};

const models = {
  mano: {
    models: {
      cb: {
        cardId: "1040010010",
        wardrobe: {
          category: "casual", dressName: "【通常】真乃",
          canHead: true, headReason: null, canBody: true, bodyReason: null,
          headBackSlots: ["hair_B"], headFrontSlots: ["head", "hair_F", "hat"],
          accessories: [{
            category: "hat", label: "帽子", slots: ["hat"], backSlots: [], frontSlots: ["hat"],
            canToggle: true, canOverlay: true, reason: null,
          }],
        },
      },
      "fes-extra-1": {
        cardId: "1040010010",
        wardrobe: {
          category: "fes", dressName: "【ほわっとスマイル】櫻木真乃",
          canHead: true, headReason: null, canBody: true, bodyReason: null,
          headBackSlots: ["hair_B"], headFrontSlots: ["head", "hair_F"],
          accessories: [],
        },
      },
    },
  },
  mikoto: {
    models: {
      cb: {
        cardId: "1040250010",
        wardrobe: {
          category: "casual", dressName: "【美琴】",
          canHead: false, headReason: "这套发型不能单独替换",
          canBody: true, bodyReason: null,
          headBackSlots: ["hair_B"], headFrontSlots: ["head", "hair_F", "earphone_01"],
          accessories: [],
        },
      },
      "casual-extra-1": {
        cardId: "1040250020",
        wardrobe: {
          category: "casual", dressName: "【眼鏡美琴】",
          canHead: true, headReason: null, canBody: true, bodyReason: null,
          headBackSlots: ["hair_B"], headFrontSlots: ["head", "hair_F", "item_glass"],
          accessories: [{
            category: "glasses", label: "眼镜", slots: ["item_glass"], backSlots: [], frontSlots: ["item_glass"],
            canToggle: true, canOverlay: true, reason: null,
          }],
        },
      },
    },
  },
  toru: {
    models: {
      "casual-extra-3": {
        cardId: "1040200040",
        wardrobe: {
          category: "casual", dressName: "【浅倉透】",
          canHead: false, headReason: "这套发型不能单独替换",
          canBody: true, bodyReason: null,
          headBackSlots: ["hair_B"], headFrontSlots: ["head", "hair_F", "hat"],
          accessories: [{
            category: "hat", label: "帽子", slots: ["hat"], backSlots: [], frontSlots: ["hat"],
            canToggle: true, canOverlay: false, reason: "这套发型不能单独替换",
          }],
        },
      },
    },
  },
  hazuki: {
    models: {
      staff: {
        cardId: "2040910010",
        wardrobe: {
          category: "staff", dressName: "【283】",
          canHead: false, headReason: "叶月不支持混搭",
          canBody: false, bodyReason: "叶月不支持混搭",
          headBackSlots: [], headFrontSlots: ["head"], accessories: [],
        },
      },
    },
  },
};

const catalog = buildWardrobeCatalog(models, { mano: "櫻木真乃", mikoto: "緋田美琴", toru: "浅倉透", hazuki: "七草叶月" });
// Replaced casual card check must NOT drop FES card sharing the same cardId on mano
assert.ok(catalog.outfitsById["mano:fes-extra-1"]);
// cb must show its real card name instead of hardcoded 通常私服
assert.equal(catalog.outfitsById["mano:cb"].shortLabel, "通常");
assert.equal(catalog.outfitsById["mano:cb"].label, "私服 · 通常");
// Cross-character mix (Level 3) + Level 4 overlay glasses
const ok = validateWardrobeSelection(catalog, "mano", {
  head: "mano:cb",
  body: "mikoto:casual-extra-1",
  hiddenAccessories: [],
  overlayAccessories: ["mikoto:casual-extra-1:glasses"],
});
assert.equal(ok.valid, true);
assert.equal(ok.isComposite, true);

// Overlay hat auto-masks native hat on mano:cb
const hatSelf = validateWardrobeSelection(catalog, "mano", {
  head: "mano:cb",
  body: "mano:cb",
  hiddenAccessories: [],
  overlayAccessories: ["mano:cb:hat"],
});
assert.equal(hatSelf.valid, true);
assert.deepEqual(hatSelf.effectiveHiddenHeadSlots, ["hat"]);

// Forbidden head cannot mix with another body
const badHead = validateWardrobeSelection(catalog, "mikoto", {
  head: "mikoto:cb",
  body: "mano:fes-extra-1",
  hiddenAccessories: [],
  overlayAccessories: [],
});
assert.equal(badHead.valid, false);
assert.match(badHead.reason, /不能单独替换/);

// Forbidden accessory cannot overlay
const badAcc = validateWardrobeSelection(catalog, "mano", {
  head: "mano:cb",
  body: "mano:cb",
  hiddenAccessories: [],
  overlayAccessories: ["toru:casual-extra-3:hat"],
});
assert.equal(badAcc.valid, false);

// Hazuki/staff cannot mix
const badStaff = validateWardrobeSelection(catalog, "hazuki", {
  head: "hazuki:staff",
  body: "mano:cb",
  hiddenAccessories: [],
  overlayAccessories: [],
});
assert.equal(badStaff.valid, false);

// Persistence round-trip
saveWardrobe("mano", ok.selection);
assert.deepEqual(loadSavedWardrobe("mano"), ok.selection);
clearWardrobe("mano");
assert.equal(loadSavedWardrobe("mano"), null);

// Random valid mix always passes validation
const mix = randomValidMix(catalog, "mano", () => 0.1, { crossCharacter: true });
assert.equal(validateWardrobeSelection(catalog, "mano", mix).valid, true);

// Deduplicate cb against first-ssr-casual when cardId matches, keep alias, preserve unique P_UR cb + fes-cb + fes-extra-3..6
const dedupeModels = {
  mano: {
    models: {
      cb: { cardId: "1040010010", wardrobe: { category: "casual", dressName: "【ほわっとスマイル】櫻木真乃", canHead: true, canBody: true, headBackSlots: [], headFrontSlots: ["head"], accessories: [] } },
      "first-ssr-casual": { cardId: "1040010010", wardrobe: { category: "casual", dressName: "【ほわっとスマイル】櫻木真乃", canHead: true, canBody: true, headBackSlots: [], headFrontSlots: ["head"], accessories: [] } },
      "fes-extra-3": { cardId: "1040010040", wardrobe: { category: "fes", dressName: "【深染め、いろみぐさ】櫻木真乃", canHead: true, canBody: true, headBackSlots: [], headFrontSlots: ["head"], accessories: [] } },
    },
  },
  hiori: {
    models: {
      cb: { cardId: "1050020010", wardrobe: { category: "casual", dressName: "【胸の奥に灯る】風野灯織", canHead: true, canBody: true, headBackSlots: [], headFrontSlots: ["head"], accessories: [] } },
      "first-ssr-casual": { cardId: "1040020010", wardrobe: { category: "casual", dressName: "【柔らかな微笑み】風野灯織", canHead: true, canBody: true, headBackSlots: [], headFrontSlots: ["head"], accessories: [] } },
      "fes-cb": { cardId: "1050020010", wardrobe: { category: "fes", dressName: "【胸の奥に灯る】風野灯織", canHead: false, headReason: "跨骨骼", canBody: true, headBackSlots: [], headFrontSlots: ["head"], accessories: [] } },
    },
  },
};
const dedupeCatalog = buildWardrobeCatalog(dedupeModels, { mano: "櫻木真乃", hiori: "風野灯織" });
assert.equal(dedupeCatalog.outfitsById["mano:cb"], undefined);
assert.equal(dedupeCatalog.outfitAliases["mano:cb"], "mano:first-ssr-casual");
assert.equal(dedupeCatalog.outfitsById["mano:first-ssr-casual"].shortLabel, "ほわっとスマイル");
assert.equal(dedupeCatalog.outfitsById["mano:fes-extra-3"].category, "fes");
// Saved alias resolves cleanly
const aliased = validateWardrobeSelection(dedupeCatalog, "mano", { head: "mano:cb", body: "mano:cb", hiddenAccessories: [], overlayAccessories: [] });
assert.equal(aliased.valid, true);
assert.equal(aliased.selection.head, "mano:first-ssr-casual");
// Unique P_UR cb and its matching fes-cb both exist with real card names
assert.equal(dedupeCatalog.outfitsById["hiori:cb"].shortLabel, "胸の奥に灯る");
assert.equal(dedupeCatalog.outfitsById["hiori:fes-cb"].shortLabel, "胸の奥に灯る");
assert.equal(dedupeCatalog.outfitsById["hiori:fes-cb"].category, "fes");

// A visitor arrives in 【白いツバサ】, first in the list; without its files the random pick skips the idol road
const wing = { cardId: "1930010010", wardrobe: { category: "casual", dressName: "【白いツバサ】櫻木真乃", canHead: true, canBody: true, headBackSlots: [], headFrontSlots: ["head"], accessories: [] } };
const winged = buildWardrobeCatalog({ mano: { models: { ...dedupeModels.mano.models, "white-wing": wing } } }).byCharacter.mano;
assert.equal(winged.outfits[0].id, "mano:white-wing");
assert.equal(winged.outfits[0].label, "私服 · 白いツバサ");
assert.equal(arrivalOutfit(winged, () => 0.99).id, "mano:white-wing");
const roadOnly = kinds => ({ outfits: kinds.map(kind => ({ kind })) });
assert.equal(arrivalOutfit(roadOnly(["idol-road", "cb"]), () => 0).kind, "cb");
assert.equal(arrivalOutfit(roadOnly(["idol-road"]), () => 0).kind, "idol-road");
"""
        result = subprocess.run(["node", "--input-type=module", "-"], input=script, cwd=ROOT,
                                capture_output=True, text=True, encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_dressup_visual_grid_pagination_and_no_select(self):
        script = """
import assert from "node:assert/strict";
import "./tests/fixtures/ui/fake_dom.mjs";
import { buildWardrobeCatalog, defaultWardrobeSelection } from "./ui/components/chibi-wardrobe.js";
import { createChibiDressup } from "./ui/components/chibi-dressup.js";

const makeMeta = (category, dressName, { canHead = true, canBody = true, accessories = [] } = {}) => ({
  category,
  dressName,
  canHead,
  headReason: canHead ? null : "头部不可拆换",
  canBody,
  bodyReason: canBody ? null : "身体不可拆换",
  headBackSlots: ["hair_B"],
  headFrontSlots: ["head", "hair_F"],
  accessories,
});

const models = {
  mano: {
    models: {
      cb: { cardId: "1", wardrobe: makeMeta("casual", "【通常】", {
        accessories: [{ category: "hat", label: "帽子", slots: ["hat"], backSlots: [], frontSlots: ["hat"], canToggle: true, canOverlay: true, reason: null }],
      }) },
      "first-ssr-casual": { cardId: "2", wardrobe: makeMeta("casual", "【私服1】") },
      "casual-extra-1": { cardId: "3", wardrobe: makeMeta("casual", "【私服2】") },
      "casual-extra-2": { cardId: "4", wardrobe: makeMeta("casual", "【私服3】") },
      "casual-extra-3": { cardId: "5", wardrobe: makeMeta("casual", "【私服4】") },
      "casual-extra-4": { cardId: "6", wardrobe: makeMeta("casual", "【私服5】") },
      "fes-extra-1": { cardId: "7", wardrobe: makeMeta("fes", "【FES1】") },
      "idol-road": { cardId: "8", wardrobe: makeMeta("fes", "【偶像之路】") },
    },
  },
  hiori: {
    models: {
      cb: { cardId: "11", wardrobe: makeMeta("casual", "【灯織】", {
        accessories: [{ category: "hat", label: "帽子", slots: ["hat"], backSlots: [], frontSlots: ["hat"], canToggle: true, canOverlay: false, reason: "跨骨骼禁止" }],
      }) },
      "fes-extra-1": { cardId: "12", wardrobe: makeMeta("fes", "【灯織FES】", { canHead: false }) },
    },
  },
};

const catalog = buildWardrobeCatalog(models, { mano: "櫻木真乃", hiori: "風野灯織" });
const applied = [];
let layouts = 0;
const actor = {
  key: "mano",
  catalog,
  mixAllowed: true,
  wardrobe: defaultWardrobeSelection(catalog.outfitsById["mano:cb"]),
  portrait: async () => "data:image/png;base64,",
  thumbOutfit: async () => "data:image/png;base64,",
  thumbHead: async () => "data:image/png;base64,",
  thumbAccessory: async () => "data:image/png;base64,",
};

const walk = (node, pred, out = []) => {
  if (!node) return out;
  if (pred(node)) out.push(node);
  for (const child of node.childNodes || []) walk(child, pred, out);
  return out;
};
const findByClass = (root, cls) => walk(root, el => el.tagName && (el.attributes?.class || "").split(/\\s+/).includes(cls));

let stored = null;
globalThis.localStorage = { getItem: () => stored, setItem: (_, value) => { stored = value; } };
let accepted = false;
const dressup = createChibiDressup(sel => { applied.push(sel); return Promise.resolve({ok: accepted}); }, () => 0.5, () => { layouts++; });
dressup.panel.matches = () => true;
dressup.show(actor);
assert.ok(layouts >= 1);

// No <select> anywhere
assert.equal(walk(dressup.panel, el => el.tagName === "SELECT").length, 0);

const second = findByClass(dressup.panel, "chibi-card")[1];
second.listeners.click[0]();
await Promise.resolve();
assert.equal(stored, null);
accepted = true;
second.listeners.click[0]();
await Promise.resolve();
assert.ok(JSON.parse(stored).mano);

// Full tab: 8 outfits => 6 on page 1, 2 on page 2
assert.equal(findByClass(dressup.panel, "chibi-card").length, 6);
const [pager] = findByClass(dressup.panel, "chibi-dressup-pager");
assert.equal(pager.hidden, false);
assert.equal(pager.childNodes[1].textContent, "1 / 2");
pager.childNodes[2].listeners.click[0]();
assert.equal(findByClass(dressup.panel, "chibi-card").length, 2);
assert.equal(pager.childNodes[1].textContent, "2 / 2");

// Head tab: paginated visual cards
const tabs = findByClass(dressup.panel, "segment");
tabs[1].listeners.click[0]();
assert.equal(findByClass(dressup.panel, "chibi-card").length, 6);

// Body tab: zero <select>, switch to 其他角色 => visual idol cards => drill in => back
tabs[2].listeners.click[0]();
assert.equal(walk(dressup.panel, el => el.tagName === "SELECT").length, 0);
const scopeBtns = findByClass(dressup.panel, "segment").filter(el => el.textContent === "其他角色");
assert.equal(scopeBtns.length, 1);
scopeBtns[0].listeners.click[0]();
const idolCards = findByClass(dressup.panel, "chibi-card");
assert.equal(idolCards.length, 2);
idolCards[1].listeners.click[0](); // hiori
const hioriOutfits = findByClass(dressup.panel, "chibi-card");
assert.equal(hioriOutfits.length, 2);
const backBtns = findByClass(dressup.panel, "chibi-subchar-bar")[0].childNodes;
assert.match(backBtns[0].textContent, /换角色/);
backBtns[0].listeners.click[0]();
assert.equal(findByClass(dressup.panel, "chibi-card").length, 2);

// Acc tab: native chip + 4 category segments + infeasible item disabled
const allTabs = findByClass(dressup.panel, "chibi-dressup-tabs")[0].childNodes;
allTabs[3].listeners.click[0]();
assert.equal(findByClass(dressup.panel, "chibi-acc-cats")[0].childNodes.length, 4);
assert.equal(findByClass(dressup.panel, "chibi-acc-chips")[0].childNodes.length, 1);
const ownChip = findByClass(dressup.panel, "chibi-acc-chips")[0].childNodes[0];
assert.equal(ownChip.textContent, "帽子");
ownChip.listeners.click[0]();
assert.equal(applied.at(-1).hiddenAccessories[0], "hat");
actor.wardrobe = applied.at(-1);
dressup.sync(actor);
const ownChipAfter = findByClass(dressup.panel, "chibi-acc-chips")[0].childNodes[0];
assert.equal(ownChipAfter.textContent, "帽子");
assert.equal(ownChipAfter.getAttribute("aria-pressed"), "false");
const accCards = findByClass(dressup.panel, "chibi-card");
assert.equal(accCards.length, 2);
assert.equal(accCards[0].getAttribute("disabled"), null);
assert.equal(accCards[1].getAttribute("disabled"), "");
assert.equal(walk(dressup.panel, el => el.tagName === "SELECT").length, 0);
"""
        result = subprocess.run(["node", "--input-type=module", "-"], input=script, cwd=ROOT,
                                capture_output=True, text=True, encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
