// Pure wardrobe catalog, feasibility validation, and persistence for the office chibi visitor.
// Zero DOM access so Node tests can verify every Level 1–4 rule directly.

// 【白いツバサ】: the outfit a visitor arrives in until the player saves another.
const DEFAULT_KIND = "white-wing";

export const WARDROBE_KINDS = [
  "white-wing",
  "cb",
  "first-ssr-casual",
  "casual-extra-1",
  "casual-extra-2",
  "casual-extra-3",
  "casual-extra-4",
  "fes-cb",
  "fes-extra-1",
  "fes-extra-2",
  "fes-extra-3",
  "fes-extra-4",
  "fes-extra-5",
  "fes-extra-6",
  "idol-road",
  "staff",
];

export const CASUAL_KINDS = new Set([
  "white-wing",
  "cb",
  "first-ssr-casual",
  "casual-extra-1",
  "casual-extra-2",
  "casual-extra-3",
  "casual-extra-4",
]);

export const FES_KINDS = new Set([
  "fes-cb",
  "fes-extra-1",
  "fes-extra-2",
  "fes-extra-3",
  "fes-extra-4",
  "fes-extra-5",
  "fes-extra-6",
  "idol-road",
]);

// Casual cards replaced by alternate SSR picks (applies only to casual kinds, never FES).
export const REPLACED_OUTFITS = new Set(["1040040010", "1040060010", "1040110010", "1040130010"]);

export const ACCESSORY_CATEGORIES = [
  { key: "hat", label: "帽子" },
  { key: "glasses", label: "眼镜" },
  { key: "earring", label: "耳饰" },
  { key: "hairpin", label: "发饰" },
];

export const STORAGE_KEY = "sc.chibi.wardrobe.v1";

const CATEGORY_LABEL = {
  casual: "私服",
  fes: "FES",
  staff: "事务员",
};

const KIND_FALLBACK_LABEL = {
  "white-wing": "白いツバサ",
  cb: "私服",
  "first-ssr-casual": "私服 1",
  "casual-extra-1": "私服 2",
  "casual-extra-2": "私服 3",
  "casual-extra-3": "私服 4",
  "casual-extra-4": "私服 5",
  "fes-cb": "FES",
  "fes-extra-1": "FES 1",
  "fes-extra-2": "FES 2",
  "fes-extra-3": "FES 3",
  "fes-extra-4": "FES 4",
  "fes-extra-5": "FES 5",
  "fes-extra-6": "FES 6",
  "idol-road": "偶像之路",
  staff: "事务员",
};

function shortTitle(dressName, kind) {
  if (kind === "idol-road") return "偶像之路";
  if (kind === "staff") return "事务员";
  const text = String(dressName || "").trim();
  const match = text.match(/【([^】]+)】/);
  if (match && match[1]) return match[1].trim();
  return text || KIND_FALLBACK_LABEL[kind] || kind;
}

function outfitLabel(category, kind, dressName) {
  const short = shortTitle(dressName, kind);
  if (kind === "idol-road" || kind === "staff") return short;
  return `${CATEGORY_LABEL[category] || category} · ${short}`;
}

export function buildWardrobeCatalog(models, names = {}) {
  const byCharacter = {};
  const outfitsById = {};
  const outfitAliases = {};
  const allBodies = [];
  const allAccessories = [];
  const accessoriesById = {};

  for (const [key, entry] of Object.entries(models || {})) {
    const charName = names[key] || key;
    const outfits = [];
    const entryModels = entry?.models || {};

    // Map casual cardId -> non-cb casual kind so duplicate `cb` entries alias to their SSR counterpart.
    const nonCbCasualByCard = new Map();
    for (const kind of WARDROBE_KINDS) {
      if (kind === "cb" || !CASUAL_KINDS.has(kind)) continue;
      const model = entryModels[kind];
      if (!model || REPLACED_OUTFITS.has(model.cardId)) continue;
      if (model.cardId && !nonCbCasualByCard.has(model.cardId)) {
        nonCbCasualByCard.set(model.cardId, kind);
      }
    }

    const seenByCategoryCard = new Map();

    for (const kind of WARDROBE_KINDS) {
      const model = entryModels[kind];
      if (!model) continue;
      if (CASUAL_KINDS.has(kind) && REPLACED_OUTFITS.has(model.cardId)) continue;
      const meta = model.wardrobe || null;
      const category = meta?.category || (kind === "staff" ? "staff" : FES_KINDS.has(kind) ? "fes" : "casual");
      const id = `${key}:${kind}`;

      if (kind === "cb" && model.cardId && nonCbCasualByCard.has(model.cardId)) {
        outfitAliases[id] = `${key}:${nonCbCasualByCard.get(model.cardId)}`;
        continue;
      }

      if (model.cardId) {
        const dedupeKey = `${category}:${model.cardId}`;
        if (seenByCategoryCard.has(dedupeKey)) {
          outfitAliases[id] = seenByCategoryCard.get(dedupeKey);
          continue;
        }
        seenByCategoryCard.set(dedupeKey, id);
      }

      const short = shortTitle(meta?.dressName, kind);
      const label = outfitLabel(category, kind, meta?.dressName);
      const outfit = {
        id,
        character: key,
        characterName: charName,
        kind,
        cardId: model.cardId || null,
        category,
        categoryLabel: CATEGORY_LABEL[category] || category,
        shortLabel: short,
        label,
        canHead: meta ? Boolean(meta.canHead) : false,
        headReason: meta ? (meta.headReason || null) : "重新准备素材后可用",
        canBody: meta ? Boolean(meta.canBody) : false,
        bodyReason: meta ? (meta.bodyReason || null) : "重新准备素材后可用",
        headBackSlots: Array.isArray(meta?.headBackSlots) ? [...meta.headBackSlots] : [],
        headFrontSlots: Array.isArray(meta?.headFrontSlots) ? [...meta.headFrontSlots] : [],
        accessories: Array.isArray(meta?.accessories) ? meta.accessories.map(acc => ({
          ...acc,
          slots: [...(acc.slots || [])],
          backSlots: [...(acc.backSlots || [])],
          frontSlots: [...(acc.frontSlots || [])],
        })) : [],
      };
      outfits.push(outfit);
      outfitsById[id] = outfit;
      if (category !== "staff") {
        allBodies.push(outfit);
        for (const acc of outfit.accessories) {
          const accId = `${id}:${acc.category}`;
          const item = {
            id: accId,
            outfitId: id,
            character: key,
            characterName: charName,
            kind,
            outfitLabel: label,
            shortLabel: short,
            category: acc.category,
            label: acc.label,
            slots: [...acc.slots],
            backSlots: [...acc.backSlots],
            frontSlots: [...acc.frontSlots],
            canToggle: Boolean(acc.canToggle),
            canOverlay: Boolean(acc.canOverlay),
            reason: acc.reason || null,
          };
          allAccessories.push(item);
          accessoriesById[accId] = item;
        }
      }
    }
    if (outfits.length) {
      const canMix = key !== "hazuki" && outfits.some(o => o.category !== "staff");
      byCharacter[key] = { key, name: charName, outfits, canMix };
    }
  }

  return { byCharacter, outfitsById, outfitAliases, allBodies, allAccessories, accessoriesById };
}

// Without the default outfit's files: any outfit except the stage-only idol road.
export function arrivalOutfit(char, random = Math.random) {
  const classic = char.outfits.find(o => o.kind === DEFAULT_KIND);
  if (classic) return classic;
  const everyday = char.outfits.filter(o => o.kind !== "idol-road");
  const pool = everyday.length ? everyday : char.outfits;
  return pool[Math.floor(random() * pool.length)];
}

export function defaultWardrobeSelection(outfit) {
  return {
    head: outfit.id,
    body: outfit.id,
    hiddenAccessories: [],
    overlayAccessories: [],
  };
}

function resolveOutfitAlias(catalog, id) {
  return catalog?.outfitAliases?.[id] || id;
}

function resolveAccessoryAlias(catalog, accId) {
  if (catalog?.accessoriesById?.[accId]) return accId;
  const idx = typeof accId === "string" ? accId.lastIndexOf(":") : -1;
  if (idx <= 0) return accId;
  const outfitId = accId.slice(0, idx);
  const category = accId.slice(idx + 1);
  const aliased = resolveOutfitAlias(catalog, outfitId);
  return aliased !== outfitId ? `${aliased}:${category}` : accId;
}

export function validateWardrobeSelection(catalog, character, raw) {
  const char = catalog?.byCharacter?.[character];
  if (!char) return { valid: false, reason: "角色不存在" };
  if (!raw || typeof raw !== "object") return { valid: false, reason: "换装配置无效" };

  const headOutfit = catalog.outfitsById[resolveOutfitAlias(catalog, raw.head)];
  const bodyOutfit = catalog.outfitsById[resolveOutfitAlias(catalog, raw.body)];
  if (!headOutfit || headOutfit.character !== character) {
    return { valid: false, reason: "发型不属于当前角色" };
  }
  if (!bodyOutfit) {
    return { valid: false, reason: "所选服装不存在" };
  }

  const hiddenAccessories = [...new Set(Array.isArray(raw.hiddenAccessories) ? raw.hiddenAccessories : [])];
  const overlayAccessories = [
    ...new Set((Array.isArray(raw.overlayAccessories) ? raw.overlayAccessories : []).map(id => resolveAccessoryAlias(catalog, id))),
  ];

  if (!char.canMix || headOutfit.category === "staff" || bodyOutfit.category === "staff") {
    if (headOutfit.id !== bodyOutfit.id || hiddenAccessories.length || overlayAccessories.length) {
      return { valid: false, reason: "叶月不支持混搭和头饰调整" };
    }
    return {
      valid: true,
      selection: { head: headOutfit.id, body: bodyOutfit.id, hiddenAccessories: [], overlayAccessories: [] },
      headOutfit,
      bodyOutfit,
      overlays: [],
      effectiveHiddenHeadSlots: [],
      isComposite: false,
    };
  }

  const mixingParts = headOutfit.id !== bodyOutfit.id;
  if (mixingParts) {
    if (!headOutfit.canHead) {
      return { valid: false, reason: headOutfit.headReason || "该发型禁止拆换" };
    }
    if (!bodyOutfit.canBody) {
      return { valid: false, reason: bodyOutfit.bodyReason || "该服装禁止拆换" };
    }
  }

  const headAccMap = new Map(headOutfit.accessories.map(acc => [acc.category, acc]));
  for (const cat of hiddenAccessories) {
    const acc = headAccMap.get(cat);
    if (!acc) return { valid: false, reason: `当前发型没有该头饰（${cat}）` };
    if (!acc.canToggle) return { valid: false, reason: acc.reason || "该头饰禁止隐藏" };
  }

  const overlays = [];
  const usedCategories = new Set();
  for (const accId of overlayAccessories) {
    if (!headOutfit.canHead) {
      return { valid: false, reason: headOutfit.headReason || "当前发型禁止叠加头饰" };
    }
    const item = catalog.accessoriesById[accId];
    if (!item) return { valid: false, reason: "所选头饰不存在" };
    if (!item.canOverlay) return { valid: false, reason: item.reason || "该头饰禁止叠加" };
    if (usedCategories.has(item.category)) {
      return { valid: false, reason: `同类头饰只能叠加一个（${item.label}）` };
    }
    usedCategories.add(item.category);
    overlays.push(item);
  }

  const hiddenHeadSlots = new Set();
  for (const cat of hiddenAccessories) {
    const acc = headAccMap.get(cat);
    if (acc) for (const slot of acc.slots) hiddenHeadSlots.add(slot);
  }
  for (const item of overlays) {
    const native = headAccMap.get(item.category);
    if (native && native.canToggle) {
      for (const slot of native.slots) hiddenHeadSlots.add(slot);
    }
  }

  const effectiveHiddenHeadSlots = [...hiddenHeadSlots];
  const isComposite = mixingParts || effectiveHiddenHeadSlots.length > 0 || overlays.length > 0;

  return {
    valid: true,
    selection: {
      head: headOutfit.id,
      body: bodyOutfit.id,
      hiddenAccessories,
      overlayAccessories,
    },
    headOutfit,
    bodyOutfit,
    overlays,
    effectiveHiddenHeadSlots,
    isComposite,
  };
}

function readAllSaved() {
  try {
    const raw = globalThis.localStorage?.getItem(STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : {};
  } catch {
    return {};
  }
}

export function loadSavedWardrobe(character) {
  const all = readAllSaved();
  const entry = all[character];
  return entry && typeof entry === "object" ? entry : null;
}

export function saveWardrobe(character, selection) {
  try {
    const all = readAllSaved();
    all[character] = {
      head: selection.head,
      body: selection.body,
      hiddenAccessories: [...(selection.hiddenAccessories || [])],
      overlayAccessories: [...(selection.overlayAccessories || [])],
    };
    globalThis.localStorage?.setItem(STORAGE_KEY, JSON.stringify(all));
  } catch {
    // Storage unavailable or full: keep in-memory state only.
  }
}

export function clearWardrobe(character) {
  try {
    const all = readAllSaved();
    delete all[character];
    globalThis.localStorage?.setItem(STORAGE_KEY, JSON.stringify(all));
  } catch {
    // Ignore storage errors.
  }
}

export function randomValidMix(catalog, character, random = Math.random, { crossCharacter = false } = {}) {
  const char = catalog?.byCharacter?.[character];
  if (!char || !char.outfits.length) return null;
  const pick = (list) => list[Math.floor(random() * list.length)];
  if (!char.canMix) return defaultWardrobeSelection(char.outfits[0]);

  const heads = char.outfits.filter(o => o.canHead);
  const bodyPool = crossCharacter ? catalog.allBodies : char.outfits;
  const bodies = bodyPool.filter(o => o.canBody);
  if (!heads.length || !bodies.length) {
    return defaultWardrobeSelection(pick(char.outfits));
  }
  const head = pick(heads);
  const body = pick(bodies);
  const overlayPool = catalog.allAccessories.filter(a => a.canOverlay && (crossCharacter || a.character === character));
  const overlayAccessories = [];
  if (overlayPool.length && random() < 0.35) {
    overlayAccessories.push(pick(overlayPool).id);
  }
  const candidate = { head: head.id, body: body.id, hiddenAccessories: [], overlayAccessories };
  const verdict = validateWardrobeSelection(catalog, character, candidate);
  return verdict.valid ? verdict.selection : defaultWardrobeSelection(pick(char.outfits));
}
