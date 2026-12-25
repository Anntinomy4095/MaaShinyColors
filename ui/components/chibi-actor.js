import { loadOfficeNativeRuntime, loadOfficeNativeModel, officeNativeBounds } from "./office-eggs-native.js?v=11";
import {
  arrivalOutfit,
  buildWardrobeCatalog,
  defaultWardrobeSelection,
  validateWardrobeSelection,
  loadSavedWardrobe,
} from "./chibi-wardrobe.js";

const CHIBI_WIDTH = 148;
const CHIBI_HEIGHT = 168;
const PORTRAIT_SIZE = 64;
const OUTFIT_THUMB_W = 60;
const OUTFIT_THUMB_H = 72;
const SQUARE_THUMB_SIZE = 60;
const CANONICAL_ROOT_SCALE = 0.36;
const CANONICAL_CORE_HEIGHT = 445;
const TARGET_FIGURE_HEIGHT = 122;
const THUMB_FIGURE_HEIGHT = 50;
const CASUAL_PERF = { stand: "wait", phase: 0, loop: true, reaction: "ok", actions: ["talk_ok_02", "pr"] };
const FES_PERF = { stand: "wait", phase: 0, loop: true, reaction: "win", actions: ["appeal", "kiai", "live_dance_01"] };
const STAFF_PERF = { stand: "vocal_wait", phase: 0, loop: true, reaction: "ok", actions: ["radio_ok", "pr"] };
const FALLBACK_SKINS = ["normal_j", "reverse", "reverse_j"];
const CORE_BODY_SLOTS = [
  "body", "leg_L_top", "leg_L_bottom", "leg_R_top", "leg_R_bottom",
  "arm_L_top", "arm_L_bottom", "arm_R_top", "arm_R_bottom", "hand_L", "hand_R", "shadow",
];
const CORE_FIT_SLOTS = new Set(["head", ...CORE_BODY_SLOTS]);
const NAMES = {
  mano: "櫻木真乃", hiori: "風野灯織", meguru: "八宮めぐる",
  kogane: "月岡恋鐘", mamimi: "田中摩美々", sakuya: "白瀬咲耶", yuika: "三峰結華", kiriko: "幽谷霧子",
  kaho: "小宮果穂", chiyoko: "園田智代子", juri: "西城樹里", rinze: "杜野凛世", natsuha: "有栖川夏葉",
  amana: "大崎甘奈", tenka: "大崎甜花", chiyuki: "桑山千雪", asahi: "芹沢あさひ", fuyuko: "黛冬優子", mei: "和泉愛依",
  toru: "浅倉透", madoka: "樋口円香", koito: "福丸小糸", hinana: "市川雛菜", nichika: "七草にちか", mikoto: "緋田美琴",
  luca: "斑鳩ルカ", hana: "鈴木羽那", haruki: "郁田はるき", hazuki: "七草叶月",
};
const portraits = new Map();
const outfitThumbs = new Map();
const headThumbs = new Map();
const accThumbs = new Map();
const resolvedSkins = new WeakMap();
let extractChain = Promise.resolve();
const enqueueExtract = (fn) => {
  const next = extractChain.then(fn, fn);
  extractChain = next.catch(() => {});
  return next;
};
const ACTION_BLEND = .3;
const MIN_IDLE_SECONDS = 12;
const MAX_IDLE_SECONDS = 20;
const pick = (items, random) => items[Math.floor(random() * items.length)];
const performance = (category) => category === "staff" ? STAFF_PERF : category === "fes" ? FES_PERF : CASUAL_PERF;

function standingPose(data, category) {
  const { stand, phase, loop } = performance(category);
  const clip = data.findAnimation(stand) || data.findAnimation("wait");
  return clip && { clip, time: clip.duration * phase, loop };
}

function previewPose(data, category) {
  const preferred = category === "fes" ? "win" : "vocal_wait";
  const clip = data.findAnimation(preferred);
  if (clip) return { clip, time: 0, loop: false };
  return standingPose(data, category);
}

function resolveSkin(PIXI, data) {
  const primary = data.findSkin("normal") || data.defaultSkin || data.skins[0];
  if (!primary) return null;
  if (resolvedSkins.has(data)) return resolvedSkins.get(data);
  const merged = new PIXI.Spine37.Skin("sc-resolved");
  const copyMissing = (src) => {
    if (!src?.attachments) return;
    for (let slotIndex = 0; slotIndex < src.attachments.length; slotIndex++) {
      const entries = src.attachments[slotIndex];
      if (!entries) continue;
      for (const [name, attachment] of Object.entries(entries)) {
        if (attachment && !merged.getAttachment(slotIndex, name)) {
          merged.addAttachment(slotIndex, name, attachment);
        }
      }
    }
  };
  copyMissing(primary);
  for (const name of FALLBACK_SKINS) copyMissing(data.findSkin(name));
  for (const skin of data.skins || []) {
    if (skin !== primary && skin.name !== "default") copyMissing(skin);
  }
  resolvedSkins.set(data, merged);
  return merged;
}

function collectHeadDescendants(skeleton) {
  const head = skeleton.findBone("head");
  if (!head) return { head: null, descendants: [] };
  const headSet = new Set([head.data.name]);
  const descendants = [];
  for (const bone of skeleton.bones) {
    if (bone === head) continue;
    let parent = bone.parent;
    while (parent) {
      if (headSet.has(parent.data.name)) {
        headSet.add(bone.data.name);
        descendants.push(bone);
        break;
      }
      parent = parent.parent;
    }
  }
  return { head, descendants };
}

function maskSlots(spine, allowedSlots) {
  if (!allowedSlots) return;
  for (const slot of spine.skeleton.slots) {
    if (!allowedSlots.has(slot.data.name)) slot.setAttachment(null);
  }
}

function createSkeleton(PIXI, data) {
  const actor = new PIXI.Spine37.Spine({ skeletonData: data, autoUpdate: false });
  const skin = resolveSkin(PIXI, data);
  if (skin) actor.skeleton.setSkin(skin);
  return actor;
}

function createSyncedLayer(PIXI, data, category, bodyHead, bodySlot, allowedSlots) {
  const spine = createSkeleton(PIXI, data);
  const { head: layerHead, descendants } = collectHeadDescendants(spine.skeleton);
  const idleClip = standingPose(data, category)?.clip || null;
  spine.afterUpdateWorldTransforms = () => {
    if (bodyHead && layerHead) {
      layerHead.a = bodyHead.a;
      layerHead.b = bodyHead.b;
      layerHead.c = bodyHead.c;
      layerHead.d = bodyHead.d;
      layerHead.worldX = bodyHead.worldX;
      layerHead.worldY = bodyHead.worldY;
      for (const bone of descendants) bone.updateWorldTransform();
    }
    maskSlots(spine, allowedSlots);
    const targetAlpha = bodySlot ? bodySlot.color.a : 1;
    for (const slot of spine.skeleton.slots) {
      if (!allowedSlots || allowedSlots.has(slot.data.name)) slot.color.a = targetAlpha;
    }
  };
  return { spine, data, idleClip, allowedSlots };
}

function setLayerClip(layer, clipName, loop, timeScale = 1, trackTime = null) {
  const clip = (clipName && layer.data.findAnimation(clipName)) || layer.idleClip;
  if (!clip) return;
  const track = layer.spine.state.setAnimation(0, clip.name, loop);
  track.timeScale = timeScale;
  if (trackTime !== null) track.trackTime = trackTime;
}

function measureCoreBox(layers) {
  let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
  for (const layer of layers) {
    const selection = layer.allowedSlots
      ? new Set([...layer.allowedSlots].filter(name => CORE_FIT_SLOTS.has(name)))
      : CORE_FIT_SLOTS;
    if (!selection.size) continue;
    const hasVerts = layer.spine.skeleton.slots.some(
      slot => selection.has(slot.data.name) && typeof slot.getAttachment()?.computeWorldVertices === "function",
    );
    if (!hasVerts) continue;
    const box = officeNativeBounds(layer.spine, selection);
    left = Math.min(left, box.x);
    top = Math.min(top, box.y);
    right = Math.max(right, box.x + box.width);
    bottom = Math.max(bottom, box.y + box.height);
  }
  if (Number.isFinite(left)) {
    return { x: left, y: top, width: right - left, height: bottom - top };
  }
  const fallback = layers[0];
  return officeNativeBounds(fallback.spine, fallback.allowedSlots || null);
}

function fitRig(rig, bodyLayer, syncedLayers, pose) {
  const allLayers = [bodyLayer, ...syncedLayers];
  for (const layer of allLayers) {
    layer.spine.state.clearTracks();
    layer.spine.skeleton.setToSetupPose();
  }
  const bodyTrack = bodyLayer.spine.state.setAnimation(0, pose.clip.name, false);
  bodyTrack.trackTime = pose.time;
  bodyLayer.spine.update(0);
  for (const layer of syncedLayers) {
    setLayerClip(layer, pose.clip.name, false, 1, pose.time);
    layer.spine.update(0);
  }
  const coreBox = measureCoreBox(allLayers);
  const rootScale = Math.abs(bodyLayer.spine.skeleton.getRootBone()?.data?.scaleY || CANONICAL_ROOT_SCALE);
  const expectedHeight = CANONICAL_CORE_HEIGHT * (rootScale / CANONICAL_ROOT_SCALE);
  let scale = TARGET_FIGURE_HEIGHT / Math.max(1, expectedHeight);
  if (coreBox.height * scale > CHIBI_HEIGHT - 22) scale = (CHIBI_HEIGHT - 22) / Math.max(1, coreBox.height);
  if (coreBox.width * scale > CHIBI_WIDTH - 16) scale = Math.min(scale, (CHIBI_WIDTH - 16) / Math.max(1, coreBox.width));
  rig.scale.set(scale);
  rig.position.set(
    CHIBI_WIDTH / 2 - (coreBox.x + coreBox.width / 2) * scale,
    CHIBI_HEIGHT - 6 - (coreBox.y + coreBox.height) * scale,
  );
}

function resolveInitialWardrobe(catalog, key, requestedWardrobe, random) {
  const char = catalog.byCharacter[key];
  if (!char || !char.outfits.length) return null;
  if (requestedWardrobe) {
    const verdict = validateWardrobeSelection(catalog, key, requestedWardrobe);
    if (verdict.valid) return verdict;
  }
  const saved = loadSavedWardrobe(key);
  if (saved) {
    const verdict = validateWardrobeSelection(catalog, key, saved);
    if (verdict.valid) return verdict;
  }
  return validateWardrobeSelection(catalog, key, defaultWardrobeSelection(arrivalOutfit(char, random)));
}

function expandBox(box, factor) {
  const dx = box.width * (factor - 1) / 2;
  const dy = box.height * (factor - 1) / 2;
  return { x: box.x - dx, y: box.y - dy, width: box.width + dx * 2, height: box.height + dy * 2 };
}

function unionBox(a, b) {
  const left = Math.min(a.x, b.x);
  const top = Math.min(a.y, b.y);
  const right = Math.max(a.x + a.width, b.x + b.width);
  const bottom = Math.max(a.y + a.height, b.y + b.height);
  return { x: left, y: top, width: right - left, height: bottom - top };
}

export async function createChibiActor(doc, random, selectedKey, requestedWardrobe = null) {
  const { PIXI, models } = await loadOfficeNativeRuntime(doc);
  const catalog = buildWardrobeCatalog(models, NAMES);
  const characters = Object.values(catalog.byCharacter).map(char => ({
    key: char.key,
    name: char.name,
    costumes: char.outfits.map(o => o.kind),
  }));
  if (!characters.length) return null;

  const selected = selectedKey ? characters.find(character => character.key === selectedKey) : pick(characters, random);
  if (!selected) return null;
  const { key } = selected;
  const initialResolved = resolveInitialWardrobe(catalog, key, requestedWardrobe, random);
  if (!initialResolved) return null;

  const canvas = doc.createElement("canvas");
  canvas.className = "chibi-canvas";
  canvas.setAttribute("aria-hidden", "true");
  const app = new PIXI.Application();
  await app.init({ canvas, width: CHIBI_WIDTH, height: CHIBI_HEIGHT, resolution: 2,
    backgroundAlpha: 0, antialias: true, preference: "webgl", autoStart: false });

  const rig = new PIXI.Container();
  app.stage.addChild(rig);

  let bodySpine = null;
  let state = null;
  let idle = null;
  let pose = null;
  let moves = [];
  let reaction = null;
  let syncedLayers = [];
  let currentWardrobe = initialResolved.selection;
  let visible = false, ambient = true, idleLeft = null, previousMove = null, destroyed = false;
  let spontaneous = false;
  let buildToken = 0;

  const isIdle = () => Boolean(state?.getCurrent(0)?.animation === idle);
  function updateAll(delta) {
    if (!bodySpine) return;
    bodySpine.update(delta);
    for (const layer of syncedLayers) layer.spine.update(delta);
  }
  function syncTicker() {
    if (destroyed || !bodySpine) { app.stop(); return; }
    if (visible && (ambient || !isIdle())) app.start();
    else app.stop();
  }
  function stand(immediate) {
    if (!state || !idle || !bodySpine) return;
    spontaneous = false;
    if (immediate) {
      state.clearTracks();
      bodySpine.skeleton.setToSetupPose();
      for (const layer of syncedLayers) {
        layer.spine.state.clearTracks();
        layer.spine.skeleton.setToSetupPose();
      }
    } else {
      bodySpine.skeleton.setSlotsToSetupPose();
      for (const layer of syncedLayers) layer.spine.skeleton.setSlotsToSetupPose();
    }
    const timeScale = pose.loop && ambient ? 1 : 0;
    const track = state.setAnimation(0, idle.name, Boolean(pose.loop));
    track.timeScale = timeScale;
    track.trackTime = pose.time;
    for (const layer of syncedLayers) {
      setLayerClip(layer, idle.name, Boolean(pose.loop), timeScale, pose.time);
    }
    canvas.dataset.animation = idle.name;
  }
  function move(clip, automatic = false) {
    if (!state || !clip) return;
    spontaneous = automatic;
    idleLeft = null;
    state.setAnimation(0, clip.name, false);
    for (const layer of syncedLayers) {
      setLayerClip(layer, clip.name, false, 1, 0);
    }
    canvas.dataset.animation = clip.name;
    syncTicker();
  }

  async function mountWardrobe(resolved) {
    const token = ++buildToken;
    const { selection, headOutfit, bodyOutfit, overlays, effectiveHiddenHeadSlots, isComposite } = resolved;
    const [bodyData, headData, overlayDatas] = await Promise.all([
      loadOfficeNativeModel(bodyOutfit.character, doc, bodyOutfit.kind),
      isComposite && headOutfit.id !== bodyOutfit.id
        ? loadOfficeNativeModel(headOutfit.character, doc, headOutfit.kind)
        : Promise.resolve(null),
      Promise.all(overlays.map(item => loadOfficeNativeModel(item.character, doc, item.kind))),
    ]);
    if (destroyed || token !== buildToken) return false;

    const nextPose = standingPose(bodyData, bodyOutfit.category);
    if (!nextPose) return false;
    const nextIdle = nextPose.clip;
    const perf = performance(bodyOutfit.category);
    const nextMoves = perf.actions.map(name => bodyData.findAnimation(name)).filter(clip => clip?.duration > 0);
    const nextReaction = bodyData.findAnimation(perf.reaction) || bodyData.findAnimation("ok");
    const effectiveHeadData = headData || bodyData;

    for (const child of rig.removeChildren()) {
      child.destroy({ children: true, texture: false, textureSource: false });
    }

    const nextBodySpine = createSkeleton(PIXI, bodyData);
    const bodyHeadBone = nextBodySpine.skeleton.findBone("head");
    const bodyFadeSlot = nextBodySpine.skeleton.findSlot("body");
    const bodyLayer = { spine: nextBodySpine, data: bodyData, idleClip: nextIdle, allowedSlots: null };
    const nextSynced = [];

    if (!isComposite) {
      rig.addChild(nextBodySpine);
    } else {
      const hiddenSet = new Set(effectiveHiddenHeadSlots);
      const backAllowed = new Set(headOutfit.headBackSlots.filter(slot => !hiddenSet.has(slot)));
      const frontAllowed = new Set(headOutfit.headFrontSlots.filter(slot => !hiddenSet.has(slot)));
      const bodyRemoved = new Set([...bodyOutfit.headBackSlots, ...bodyOutfit.headFrontSlots]);
      const allowedBody = new Set(
        nextBodySpine.skeleton.slots.map(s => s.data.name).filter(name => !bodyRemoved.has(name)),
      );
      bodyLayer.allowedSlots = allowedBody;
      nextBodySpine.afterUpdateWorldTransforms = () => maskSlots(nextBodySpine, allowedBody);

      if (backAllowed.size) {
        const headBack = createSyncedLayer(PIXI, effectiveHeadData, headOutfit.category, bodyHeadBone, bodyFadeSlot, backAllowed);
        nextSynced.push(headBack);
        rig.addChild(headBack.spine);
      }

      overlays.forEach((item, index) => {
        if (!item.backSlots.length) return;
        const layer = createSyncedLayer(PIXI, overlayDatas[index], bodyOutfit.category, bodyHeadBone, bodyFadeSlot, new Set(item.backSlots));
        nextSynced.push(layer);
        rig.addChild(layer.spine);
      });

      rig.addChild(nextBodySpine);

      if (frontAllowed.size) {
        const headFront = createSyncedLayer(PIXI, effectiveHeadData, headOutfit.category, bodyHeadBone, bodyFadeSlot, frontAllowed);
        nextSynced.push(headFront);
        rig.addChild(headFront.spine);
      }

      overlays.forEach((item, index) => {
        if (!item.frontSlots.length) return;
        const layer = createSyncedLayer(PIXI, overlayDatas[index], bodyOutfit.category, bodyHeadBone, bodyFadeSlot, new Set(item.frontSlots));
        nextSynced.push(layer);
        rig.addChild(layer.spine);
      });
    }

    fitRig(rig, bodyLayer, nextSynced, nextPose);
    nextBodySpine.state.data.defaultMix = ACTION_BLEND;
    for (const layer of nextSynced) layer.spine.state.data.defaultMix = ACTION_BLEND;
    nextBodySpine.state.addListener({ start: track => { canvas.dataset.animation = track.animation.name; } });

    bodySpine = nextBodySpine;
    state = nextBodySpine.state;
    pose = nextPose;
    idle = nextIdle;
    moves = nextMoves;
    reaction = nextReaction;
    syncedLayers = nextSynced;
    currentWardrobe = selection;
    idleLeft = null;
    previousMove = null;
    canvas.dataset.character = key;
    canvas.dataset.cardId = bodyOutfit.cardId || "";
    canvas.dataset.headId = headOutfit.cardId || "";
    stand(true);
    updateAll(0);
    app.render();
    syncTicker();
    return true;
  }

  // An outfit whose files are gone falls back to the character's first one; nothing mountable shows no visitor.
  const fallback = validateWardrobeSelection(catalog, key, defaultWardrobeSelection(catalog.byCharacter[key].outfits[0]));
  let mounted = false;
  for (const candidate of [initialResolved, fallback]) {
    if (!candidate?.selection || mounted) continue;
    try { mounted = await mountWardrobe(candidate); } catch { mounted = false; }
  }
  if (!mounted) {
    app.destroy(true, { children: true, texture: false, textureSource: false });
    return null;
  }

  app.ticker.maxFPS = 30;
  app.ticker.add(ticker => {
    if (destroyed || !state || !idle) return;
    const track = state.getCurrent(0);
    if (!track) return;
    if (track.animation !== idle && track.trackTime >= track.animation.duration) {
      stand(!ambient);
      if (!ambient) {
        updateAll(0);
        app.render();
        syncTicker();
        return;
      }
    }
    const delta = Math.min(ticker.deltaMS, 100) / 1000;
    const current = state.getCurrent(0);
    const previousTime = current.trackTime;
    updateAll(delta);
    if (!ambient || !moves.length || !isIdle()) return;
    idleLeft ??= MIN_IDLE_SECONDS + random() * (MAX_IDLE_SECONDS - MIN_IDLE_SECONDS);
    idleLeft -= delta;
    if (idleLeft > 0) return;
    if (pose.loop && Math.floor(previousTime / idle.duration) === Math.floor(current.trackTime / idle.duration)) return;
    const choices = moves.length > 1 ? moves.filter(clip => clip !== previousMove) : moves;
    previousMove = pick(choices, random);
    move(previousMove, true);
  });

  function extractCanvasUrl(target, width, height, resolution = 2) {
    const frame = new PIXI.Rectangle(0, 0, width, height);
    return app.renderer.extract.canvas({ target, frame, resolution }).toDataURL();
  }

  function renderThumbnail(cache, cacheKey, loadModel, buildScene) {
    if (cache.has(cacheKey)) return Promise.resolve(cache.get(cacheKey));
    return enqueueExtract(async () => {
      if (cache.has(cacheKey)) return cache.get(cacheKey);
      if (destroyed) return null;
      const model = await loadModel();
      if (destroyed || !model) return null;
      const photo = createSkeleton(PIXI, model);
      const stage = new PIXI.Container();
      stage.addChild(photo);
      try {
        const url = buildScene(photo, model, stage);
        if (url) cache.set(cacheKey, url);
        return url;
      } finally {
        stage.destroy({ children: true, texture: false, textureSource: false });
      }
    });
  }

  function portrait(character) {
    const charEntry = catalog.byCharacter[character.key];
    const baseOutfit = charEntry?.outfits?.[0];
    if (!baseOutfit) return Promise.resolve(null);
    return renderThumbnail(
      portraits,
      character.key,
      () => loadOfficeNativeModel(character.key, doc, baseOutfit.kind),
      (photo, model, stage) => {
        const portraitPose = previewPose(model, baseOutfit.category);
        photo.skeleton.setToSetupPose();
        if (portraitPose) photo.state.setAnimation(0, portraitPose.clip.name, true).trackTime = portraitPose.time;
        photo.update(0);
        const { x, y, width, height } = officeNativeBounds(photo, new Set(["head"]));
        const scale = PORTRAIT_SIZE / (Math.max(width, height, 1) * 1.55);
        photo.scale.set(scale);
        photo.position.set(PORTRAIT_SIZE / 2 - (x + width / 2) * scale, PORTRAIT_SIZE / 2 - (y + height * .35) * scale);
        return extractCanvasUrl(stage, PORTRAIT_SIZE, PORTRAIT_SIZE, 1);
      },
    );
  }

  function thumbOutfit(outfit) {
    if (!outfit?.id) return Promise.resolve(null);
    return renderThumbnail(
      outfitThumbs,
      outfit.id,
      () => loadOfficeNativeModel(outfit.character, doc, outfit.kind),
      (photo, model, stage) => {
        const thumbPose = previewPose(model, outfit.category);
        photo.skeleton.setToSetupPose();
        if (thumbPose) photo.state.setAnimation(0, thumbPose.clip.name, true).trackTime = thumbPose.time;
        photo.update(0);
        const visualSlots = new Set([...outfit.headBackSlots, ...outfit.headFrontSlots, ...CORE_BODY_SLOTS]);
        const hasVerts = photo.skeleton.slots.some(
          slot => visualSlots.has(slot.data.name) && typeof slot.getAttachment()?.computeWorldVertices === "function",
        );
        const visualBox = hasVerts
          ? officeNativeBounds(photo, visualSlots)
          : measureCoreBox([{ spine: photo, allowedSlots: null }]);
        const rootScale = Math.abs(photo.skeleton.getRootBone()?.data?.scaleY || CANONICAL_ROOT_SCALE);
        const expectedHeight = CANONICAL_CORE_HEIGHT * (rootScale / CANONICAL_ROOT_SCALE);
        let scale = THUMB_FIGURE_HEIGHT / Math.max(1, expectedHeight);
        scale = Math.min(
          scale,
          (OUTFIT_THUMB_W - 6) / Math.max(1, visualBox.width),
          (OUTFIT_THUMB_H - 6) / Math.max(1, visualBox.height),
        );
        photo.scale.set(scale);
        photo.position.set(
          OUTFIT_THUMB_W / 2 - (visualBox.x + visualBox.width / 2) * scale,
          OUTFIT_THUMB_H / 2 - (visualBox.y + visualBox.height / 2) * scale,
        );
        return extractCanvasUrl(stage, OUTFIT_THUMB_W, OUTFIT_THUMB_H, 2);
      },
    );
  }

  function thumbHead(outfit) {
    if (!outfit?.id) return Promise.resolve(null);
    return renderThumbnail(
      headThumbs,
      outfit.id,
      () => loadOfficeNativeModel(outfit.character, doc, outfit.kind),
      (photo, model, stage) => {
        const headSlots = new Set([...outfit.headBackSlots, ...outfit.headFrontSlots]);
        const allowed = headSlots.size ? headSlots : new Set(["head"]);
        photo.afterUpdateWorldTransforms = () => maskSlots(photo, allowed);
        const thumbPose = previewPose(model, outfit.category);
        photo.skeleton.setToSetupPose();
        if (thumbPose) photo.state.setAnimation(0, thumbPose.clip.name, true).trackTime = thumbPose.time;
        photo.update(0);
        const box = expandBox(officeNativeBounds(photo, allowed), 1.16);
        const pad = 4;
        const scale = Math.min((SQUARE_THUMB_SIZE - pad * 2) / Math.max(1, box.width),
          (SQUARE_THUMB_SIZE - pad * 2) / Math.max(1, box.height));
        photo.scale.set(scale);
        photo.position.set(SQUARE_THUMB_SIZE / 2 - (box.x + box.width / 2) * scale,
          SQUARE_THUMB_SIZE / 2 - (box.y + box.height / 2) * scale);
        return extractCanvasUrl(stage, SQUARE_THUMB_SIZE, SQUARE_THUMB_SIZE, 2);
      },
    );
  }

  function thumbAccessory(accItem) {
    if (!accItem?.id || !accItem.slots?.length) return Promise.resolve(null);
    return renderThumbnail(
      accThumbs,
      accItem.id,
      () => loadOfficeNativeModel(accItem.character, doc, accItem.kind),
      (photo, model, stage) => {
        const accSlots = new Set(accItem.slots);
        const allowed = new Set(["head", ...accSlots]);
        photo.afterUpdateWorldTransforms = () => {
          maskSlots(photo, allowed);
          for (const slot of photo.skeleton.slots) {
            if (slot.data.name === "head" && !accSlots.has("head")) slot.color.a = 0.22;
            else if (accSlots.has(slot.data.name)) slot.color.a = 1;
          }
        };
        const accCategory = (accItem.outfitId && catalog.outfitsById[accItem.outfitId]?.category) || "casual";
        const thumbPose = previewPose(model, accCategory);
        photo.skeleton.setToSetupPose();
        if (thumbPose) photo.state.setAnimation(0, thumbPose.clip.name, true).trackTime = thumbPose.time;
        photo.update(0);
        const accBox = officeNativeBounds(photo, accSlots);
        const headBox = officeNativeBounds(photo, new Set(["head"]));
        let box;
        if (accItem.category === "hat" || accItem.category === "glasses") {
          box = expandBox(unionBox(accBox, headBox), 1.12);
        } else {
          const side = Math.max(accBox.width * 1.5, accBox.height * 1.5, headBox.width * 0.65, 1);
          let cx = accBox.x + accBox.width / 2;
          let cy = accBox.y + accBox.height / 2;
          const hcx = headBox.x + headBox.width / 2;
          const hcy = headBox.y + headBox.height / 2;
          if (Math.abs(cx - hcx) > headBox.width * 0.55) cx = cx * 0.7 + hcx * 0.3;
          if (Math.abs(cy - hcy) > headBox.height * 0.55) cy = cy * 0.7 + hcy * 0.3;
          box = { x: cx - side / 2, y: cy - side / 2, width: side, height: side };
        }
        const pad = 4;
        const scale = Math.min((SQUARE_THUMB_SIZE - pad * 2) / Math.max(1, box.width),
          (SQUARE_THUMB_SIZE - pad * 2) / Math.max(1, box.height));
        photo.scale.set(scale);
        photo.position.set(SQUARE_THUMB_SIZE / 2 - (box.x + box.width / 2) * scale,
          SQUARE_THUMB_SIZE / 2 - (box.y + box.height / 2) * scale);
        return extractCanvasUrl(stage, SQUARE_THUMB_SIZE, SQUARE_THUMB_SIZE, 2);
      },
    );
  }

  return {
    canvas,
    key,
    characters,
    catalog,
    get wardrobe() { return currentWardrobe; },
    mixAllowed: Boolean(catalog.byCharacter[key]?.canMix),
    portrait,
    thumbOutfit,
    thumbHead,
    thumbAccessory,
    async setWardrobe(candidate) {
      const verdict = validateWardrobeSelection(catalog, key, candidate);
      if (!verdict.valid) return { ok: false, reason: verdict.reason || "该组合不可行" };
      const ok = await mountWardrobe(verdict);
      return ok ? { ok: true, selection: verdict.selection } : { ok: false, reason: "切换已取消" };
    },
    width: CHIBI_WIDTH,
    height: CHIBI_HEIGHT,
    play(value, animateIdle = true) {
      visible = value;
      ambient = animateIdle;
      if (!ambient && (spontaneous || isIdle())) {
        stand(true);
        updateAll(0);
        app.render();
      } else if (ambient && pose?.loop && isIdle()) {
        state.getCurrent(0).timeScale = 1;
        for (const layer of syncedLayers) {
          const lt = layer.spine.state.getCurrent(0);
          if (lt) lt.timeScale = 1;
        }
      }
      syncTicker();
    },
    react() { if (visible && reaction && isIdle()) move(reaction); },
    destroy() {
      destroyed = true;
      app.destroy(true, { children: true, texture: false, textureSource: false });
    },
  };
}
