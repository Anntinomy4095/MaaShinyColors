// 资源 tab 「持有卡牌」: one model per card the user owns or a scan recognised, a short
// 待确认 list (opened from the page's notice), filters behind 筛选, a unit switch and a paged list of one row per idol
// (art, rarity frame, Lv, 凸 stars) that keeps the page one screen high (0.2, 2026-12-24).
// Writes: (a) the user's own taps — 确认 / 保存 here, 确定 in the reviewed bulk dialogs; (b) since 2026-10-08b, at the user's
// request, high-confidence readings (confidence >= AUTO_MIN) are applied automatically once per scan file
// (autoApplyPlan), never over a value the user set, with per-card and per-batch undo. All go through the
// `onCommit(nextOwned, ids)` callback the panel passes in (its single save call site, resource-panel.js).
// Declined readings ("忽略此识别") and the auto-apply provenance (which values were auto-set, their confidence and scan,
// the previous values for undo) are per-viewer (common.js remember()): the profile protocol has no field for them, so
// when they are lost every saved value simply counts as user-set (the safe side: later scans never overwrite it).
import { h, symBtn, icon, nextId, jaText, relativeTime, formatTime } from "./dom.js";
import { chip, emptyState, remembered, remember } from "./common.js";
import { choiceChips } from "./choice.js";
import { openContextMenu } from "./task-add.js";
import { anyCardArt, idolNumber, badgeIcon, attrIconKey } from "./game-assets.js";
import { normalizeOwned, MAX_LEVEL, MAX_LIMIT_BREAK } from "./team-store.js";
import { IDOL_UNITS } from "./knowhow-data.js";
import { unitBar, unitName } from "./idol-art.js";
import { pager } from "./pager.js";
import { trueEndRead, trueEndOpen, trueEndJewels } from "./true-end.js";
import { flip, enter } from "./motion.js";

const RARITY_ORDER = ["UR", "SSR", "SR", "R", "N"];
const ATTRS = [["vo", "Vo", "Vocal"], ["da", "Da", "Dance"], ["vi", "Vi", "Visual"]];
const UNIT_NAMES = IDOL_UNITS.map(([u]) => u), ROSTER = IDOL_UNITS.flatMap(([, names]) => names);
const VIEW_KEY = "sc-ui-resources-cards-v2";   // v2 (2026-10-08b): P 卡 first; the old key remembered S as the default
const DECLINED_KEY = "sc-ui-resources-declined";
const AUTO_KEY = "sc-ui-resources-auto";

/** Readings at or above this confidence are applied without per-card confirmation (= owned_levels.AUTO_ACCEPT_CONFIDENCE). */

// 「本次已确认 N 张」 notice closed for this batch (per device; a new batch shows it again)
const AUTO_NOTICE_KEY = "sc-ui-auto-notice-closed";
const batchKey = (batch) => `${batch.length}:${[...batch].sort().join(",").slice(0, 400)}`;
const autoNoticeClosed = (batch) => remembered(AUTO_NOTICE_KEY) === batchKey(batch);
const saveAutoNoticeClosed = (batch) => remember(AUTO_NOTICE_KEY, batchKey(batch));

export const AUTO_MIN = 0.7;
/** Risk added to a reading from an older recording than its scan (the card may have been trained since; ~1 card a day). */
export const STALE_RISK = 0.03;
export const AUTO_HINT = "识别清晰的卡自动确认，其余待确认";

export const STATUS_TEXT = {
  pending: "待确认", conflict: "与已填写不同", unknown: "未识别", confirmed: "已确认", auto: "已确认",
};

// ------------------------------------------------------------------------------------------------ pure model
const isP = (id) => id.startsWith("1");
const lvOk = (v) => Number.isInteger(v) && v >= 1 && v <= MAX_LEVEL;
const lbOk = (v) => Number.isInteger(v) && v >= 0 && v <= MAX_LIMIT_BREAK;

/** Signature of what a scan said about a card; a declined signature stays declined until a different reading arrives. */
export function readingSignature(entry) {
  const r = entry?.reading;
  if (r) return `lv:${r.level ?? "-"}/${r.limitBreak ?? "-"}@${r.frame || r.date || ""}`;
  return entry?.recognised ? "own" : "";
}

/** A reading's effective confidence: the scan's value (missing -> 0, i.e. low) minus STALE_RISK for an older recording. */
export function readingConfidence(confidence, stale = false) {
  if (typeof confidence !== "number" || !Number.isFinite(confidence)) return 0;
  return Math.round(Math.max(0, Math.min(1, confidence - (stale ? STALE_RISK : 0))) * 1000) / 1000;
}

/** Whether every value the recommender needs is known: S = Lv + 凸, P = 凸. */
export function complete(id, values) {
  return lbOk(values?.limit_break) && (isP(id) || lvOk(values?.level));
}

/**
 * One entry per card in 持有卡牌 ∪ inventory scan ∪ Lv/凸 scan:
 * {id, kind: "p"|"s", owned, recognised, score, reading: {level, limitBreak, stale, date, frame, confidence}|null,
 *  confidence (effective, 0..1), high (>= AUTO_MIN), auto (auto-apply record still in force)|null,
 *  current: {level?, limit_break?}, shown: {level, limit_break}, fill: [], updates: [], conflicts: [], status, art fields…}.
 * status: pending (recognised but not owned, or a reading fills an empty value / updates an auto-set one), conflict
 * (reading ≠ a value the user entered), auto (owned, values set by auto-apply and unchanged since), unknown (owned,
 * values missing, nothing to suggest), confirmed (owned, values complete and no open suggestion).
 * `auto` = the provenance map ({id: record}) from loadAuto().cards: a value is auto-set only while it still equals its
 * record; anything else in the profile counts as user-set and is never overwritten automatically.
 * Declined suggestions (same signature) are ignored; a declined unowned card is left out entirely.
 */
export function cardEntries(owned, { cardScan = null, levelScan = null, declined = {}, auto = {} } = {}) {
  const have = new Set([...(owned?.p || []), ...(owned?.s || [])]);
  const recog = new Map((cardScan?.cards || []).map((c) => [c.id, c]));
  const levels = new Map((levelScan?.cards || []).map((c) => [c.id, c]));
  const ids = [...new Set([...have, ...recog.keys(), ...levels.keys()])].filter((id) => /^[12]\d{9}$/.test(id));
  const out = [];
  for (const id of ids) {
    const lv = levels.get(id) || null;
    const entry = {
      id, kind: isP(id) ? "p" : "s", owned: have.has(id), recognised: recog.has(id) || Boolean(lv),
      score: recog.get(id)?.score ?? null,
      reading: lv ? { level: isP(id) ? null : lv.level, limitBreak: lv.limitBreak, stale: Boolean(lv.stale), date: lv.date || "",
        frame: lv.frame || "", confidence: lv.confidence ?? null } : null,
      current: { ...(owned?.details?.[id] || {}) },
    };
    const isDeclined = Boolean(declined[id]) && declined[id] === readingSignature(entry);
    if (isDeclined) entry.reading = null;
    entry.declined = isDeclined;
    entry.confidence = entry.reading ? readingConfidence(lv.confidence, entry.reading.stale)
      : !isDeclined && recog.has(id) ? readingConfidence(recog.get(id).confidence) : 0;
    entry.high = entry.confidence >= AUTO_MIN;
    const record = entry.owned && autoInForce(auto?.[id], entry.current) ? auto[id] : null;
    entry.auto = record;
    const fill = [], updates = [], conflicts = [];
    if (entry.reading) {
      for (const [key, value] of [["level", entry.reading.level], ["limit_break", entry.reading.limitBreak]]) {
        if (value === null || value === undefined) continue;
        if (entry.current[key] === undefined) fill.push(key);
        else if (entry.current[key] === value) continue;
        else if (record && record[key] === entry.current[key]) updates.push(key);   // auto-set earlier: a later scan may update it
        else conflicts.push(key);
      }
    }
    entry.fill = fill;
    entry.updates = updates;
    entry.conflicts = conflicts;
    if (!entry.owned) {
      if (isDeclined || !entry.recognised) continue;
      entry.status = "pending";
    } else if (conflicts.length) entry.status = "conflict";
    else if (fill.length || updates.length) entry.status = "pending";
    else if (record) entry.status = "auto";
    else entry.status = complete(id, entry.current) ? "confirmed" : "unknown";
    entry.shown = suggested(entry);
    Object.assign(entry, artFields(id));
    out.push(entry);
  }
  return out;
}

/** Values a one-tap 确认 would save: the reading where it has one, else what is already entered. */
export function suggested(entry) {
  const r = entry.reading || {};
  const level = entry.kind === "p" ? null : (r.level ?? entry.current.level ?? null);
  const limitBreak = r.limitBreak ?? entry.current.limit_break ?? null;
  return { level, limit_break: limitBreak };
}

function artFields(id) {
  const art = anyCardArt(id);
  const attrText = art?.idea || art?.specialty || "";
  return {
    name: (art?.idol || art?.idolEn || "").replace(/\s+/g, "") || `卡 ${id}`,
    title: art?.title || "", rarity: art?.rarity || "", src: art?.src || "", idolNo: idolNumber(id),
    attrs: ATTRS.filter(([, , word]) => attrText.includes(word)).map(([key]) => key), attrText,
    search: [art?.idol, art?.idolEn, art?.title, art?.titleEn].filter(Boolean).join(" ").toLowerCase().replace(/\s+/g, ""),
  };
}

/** Counts per status for chips: {all, pending (incl. conflict), unknown, confirmed, auto}. */
export function statusCounts(entries) {
  const c = { all: entries.length, pending: 0, unknown: 0, confirmed: 0, auto: 0 };
  for (const e of entries) {
    if (e.status === "pending" || e.status === "conflict") c.pending += 1;
    else c[e.status] += 1;
  }
  return c;
}

/** The 「需要你确认」 order: conflicts first, then fresh readings, then old recordings / ownership-only suggestions. */
export function queueOf(entries) {
  const rank = (e) => (e.status === "conflict" ? 0 : e.reading && !e.reading.stale ? 1 : e.reading ? 2 : 3);
  return entries.filter((e) => e.status === "pending" || e.status === "conflict")
    .sort((a, b) => rank(a) - rank(b) || a.id.localeCompare(b.id));
}

/** Needs the user: conflicts with an entered value, or a reading too uncertain to apply by itself (the page's notice). */
export function needsDecision(entry) {
  return entry.status === "conflict" || (entry.status === "pending" && !entry.high);
}

/** Filter + sort for the grid. view: {kind, status, rarity: [], attr: [], q, sort}. */
export function filterCards(entries, view) {
  const q = String(view.q || "").toLowerCase().replace(/\s+/g, "");
  const list = entries.filter((e) => e.kind === view.kind
    && (view.status === "all" || !view.status || (view.status === "pending" ? e.status === "pending" || e.status === "conflict" : view.status === "confirmed" ? e.status === "confirmed" || e.status === "auto" : e.status === view.status))
    && (!view.rarity?.length || view.rarity.includes(e.rarity))
    && (!view.attr?.length || view.attr.some((a) => e.attrs.includes(a)))
    && (!view.te || trueEndOpen(e.id))
    && (!q || e.search.includes(q) || e.name.includes(q)));
  const rar = (e) => { const i = RARITY_ORDER.indexOf(e.rarity); return i < 0 ? 9 : i; };
  const lv = (e) => (e.shown.level ?? -1) * 10 + (e.shown.limit_break ?? -1);
  const byIdol = (a, b) => a.idolNo.localeCompare(b.idolNo) || a.id.localeCompare(b.id);
  const sorters = {
    idol: byIdol,
    rarity: (a, b) => rar(a) - rar(b) || byIdol(a, b),
    lv: (a, b) => lv(b) - lv(a) || rar(a) - rar(b) || byIdol(a, b),
  };
  return list.sort(sorters[view.sort] || byIdol);
}

/**
 * Owned list after the user's decision on one card: `own` false removes it (and its Lv/凸); otherwise the card is
 * added and its details become `level` / `limit_break` (null = unknown, P cards never get a level).
 */
export function applyCardDecision(owned, id, { own = true, level = null, limit_break: limitBreak = null } = {}) {
  const kind = isP(id) ? "p" : "s";
  const next = { p: [...(owned?.p || [])], s: [...(owned?.s || [])], details: { ...(owned?.details || {}) } };
  const set = new Set(next[kind]);
  if (own) set.add(id); else set.delete(id);
  next[kind] = [...set];
  delete next.details[id];
  if (own) {
    const item = {};
    if (kind === "s" && lvOk(level)) item.level = level;
    if (lbOk(limitBreak)) item.limit_break = limitBreak;
    if (Object.keys(item).length) next.details[id] = item;
  }
  const clean = normalizeOwned(next);
  // This is a full edit result: an empty object means the user explicitly cleared the last Lv/凸 entry.
  clean.details ??= {};
  return clean;
}

const RARITY_CAP0 = { UR: 70, SSR: 60, SR: 50, R: 40, N: 30 };

/** Support-card Lv cap for a rarity + limit break (0–4), or null. */
export function rarityLevelCap(rarity, limitBreak) {
  const key = String(rarity || "").replace(/^[PS]_/, "");
  const base = RARITY_CAP0[key];
  return base && lbOk(limitBreak) ? base + 5 * limitBreak : null;
}

/** Batch-apply Lv/凸 to a subset of already-owned card ids (`level: "cap"` fills each S card's rarity cap). */
export function applyBatchDecision(owned, ids, { level = null, limit_break = null, rarities = {} } = {}) {
  let next = normalizeOwned(owned);
  const have = new Set([...(next.p || []), ...(next.s || [])]);
  const changed = [];
  for (const id of ids || []) {
    if (!have.has(id)) continue;
    const prev = next.details?.[id] || {};
    const lb = lbOk(limit_break) ? limit_break : (prev.limit_break ?? null);
    let lv = null;
    if (!isP(id)) {
      lv = level === "cap" ? rarityLevelCap(rarities[id], lb) : (lvOk(level) ? level : (prev.level ?? null));
    }
    if (!lbOk(lb) && (isP(id) || !lvOk(lv))) continue;
    next = applyCardDecision(next, id, { own: true, level: lv, limit_break: lb });
    changed.push(id);
  }
  return { next, ids: changed };
}

export function loadDeclined() {
  const value = remembered(DECLINED_KEY, {});
  return value && typeof value === "object" && !Array.isArray(value) ? value : {};
}

function declineEntry(entry) {
  const map = loadDeclined();
  map[entry.id] = readingSignature(entry);
  remember(DECLINED_KEY, map);
}

// ------------------------------------------------------------------------------------------------ auto-apply
// Provenance store (per viewer, common.js remember): {v: 1, scans: [scanKey…], last: scanKey, cards: {id: record},
// undone: {id: readingSignature}}. record = {source: "auto", level?, limit_break?, added, prev: {owned, level?,
// limit_break?}, confidence, scan, at, sig}. A copy is kept in memory so a session without storage still has undo.
let autoMemory = null;
const emptyAuto = () => ({ v: 1, scans: [], last: "", cards: {}, undone: {} });
const isMap = (v) => Boolean(v) && typeof v === "object" && !Array.isArray(v);
const CARD = /^[12]\d{9}$/;

export function loadAuto() {
  const raw = remembered(AUTO_KEY, null) || autoMemory;
  if (!isMap(raw) || raw.v !== 1) return emptyAuto();
  const cards = {};
  for (const [id, r] of Object.entries(isMap(raw.cards) ? raw.cards : {}).slice(0, 3000)) {
    if (!CARD.test(id) || !isMap(r) || r.source !== "auto") continue;
    const prev = isMap(r.prev) ? r.prev : {};
    const rec = { source: "auto", added: r.added === true, prev: { owned: prev.owned === true },
      confidence: typeof r.confidence === "number" ? r.confidence : null, scan: String(r.scan || "").slice(0, 120),
      at: String(r.at || "").slice(0, 40), sig: String(r.sig || "").slice(0, 300) };
    if (lvOk(r.level)) rec.level = r.level;
    if (lbOk(r.limit_break)) rec.limit_break = r.limit_break;
    if (lvOk(prev.level)) rec.prev.level = prev.level;
    if (lbOk(prev.limit_break)) rec.prev.limit_break = prev.limit_break;
    cards[id] = rec;
  }
  const undone = Object.fromEntries(Object.entries(isMap(raw.undone) ? raw.undone : {})
    .filter(([id, sig]) => CARD.test(id) && typeof sig === "string").slice(0, 3000));
  const scans = Array.isArray(raw.scans) ? raw.scans.filter((k) => typeof k === "string").slice(-20) : [];
  return { v: 1, scans, last: typeof raw.last === "string" ? raw.last : "", cards, undone };
}

export function saveAuto(store) {
  autoMemory = store;
  remember(AUTO_KEY, store);
}

/** Clear per-viewer declined / auto-apply provenance and auto-notice dismissal (used when resetting resource library). */
export function clearCardScanLocalState() {
  remember(DECLINED_KEY, {});
  saveAuto(emptyAuto());
  remember(AUTO_NOTICE_KEY, "");
}

/** An auto record is in force while every value it set is still what the profile holds. */
function autoInForce(record, current) {
  if (!record) return false;
  return ["level", "limit_break"].every((k) => record[k] === undefined || record[k] === current?.[k]);
}

/**
 * One key per pair of scan files AND threshold: auto-apply runs once per new scan (a re-render or reload of the same files
 * does nothing), but lowering/raising AUTO_MIN gives a new key, so readings the old threshold skipped are re-evaluated
 * (2026-10-10: 0.85 -> 0.70 never re-ran for files that had been handled with 0.85).
 */
export function scanKey({ cardScan = null, levelScan = null } = {}) {
  const parts = [levelScan?.generatedAt || "", cardScan?.generatedAt || ""];
  return parts.some(Boolean) ? `lv:${parts[0]}|own:${parts[1]}|t:${AUTO_MIN}` : "";
}

/** Tiles the scans could not tie to a card (no identity): shown as a small note, never as something to confirm. */
export function unrecognisedTiles({ cardScan = null, levelScan = null } = {}) {
  const n = [levelScan?.rejected, cardScan?.rejected].find((v) => Number.isInteger(v) && v > 0);
  return n || 0;
}

/**
 * Auto-apply plan for newly loaded scan files: every high-confidence suggestion (status pending: adds a recognised card,
 * fills an empty value or updates a value an earlier auto-apply set) that the user did not undo or decline. Conflicts with
 * user-set values, low-confidence and unrecognised cards are left for 「需要你确认」. Idempotent: a scan key that was
 * already handled returns `changed: false` and the same store. Returns {next, store, ids, changed}.
 */
export function autoApplyPlan(owned, { cardScan = null, levelScan = null, declined = {} } = {}, store = emptyAuto(), { now = Date.now() } = {}) {
  const key = scanKey({ cardScan, levelScan });
  if (!key || store.scans.includes(key)) return { next: owned, store, ids: [], changed: false };
  const entries = cardEntries(owned, { cardScan, levelScan, declined, auto: store.cards });
  let next = normalizeOwned(owned);
  const cards = { ...store.cards };
  const ids = [];
  const at = new Date(now).toISOString();
  for (const entry of entries) {
    if (entry.status !== "pending" || !entry.high || entry.declined) continue;
    const sig = readingSignature(entry);
    if (store.undone[entry.id] && store.undone[entry.id] === sig) continue;
    const after = applyCardDecision(next, entry.id, { own: true, ...suggested(entry) });
    const saved = after.details?.[entry.id] || {};
    // An update of an earlier auto value keeps that record's "before" so undo returns to what the user had.
    const before = entry.auto ? entry.auto.prev
      : { owned: entry.owned, ...(entry.current.level !== undefined ? { level: entry.current.level } : {}),
        ...(entry.current.limit_break !== undefined ? { limit_break: entry.current.limit_break } : {}) };
    cards[entry.id] = { source: "auto", ...saved, added: !before.owned, prev: before, confidence: entry.confidence, scan: key, at, sig };
    next = after;
    ids.push(entry.id);
  }
  const out = { v: 1, scans: [...store.scans, key].slice(-20), last: ids.length ? key : store.last, cards, undone: store.undone };
  return { next, store: out, ids: ids.sort(), changed: ids.length > 0 };
}

/** Ids whose auto values from the latest batch are still in force (the 「撤销本次自动采用」 set). */
export function lastBatch(owned, store) {
  if (!store?.last) return [];
  const details = owned?.details || {};
  const have = new Set([...(owned?.p || []), ...(owned?.s || [])]);
  return Object.entries(store.cards).filter(([id, r]) => r.scan === store.last && have.has(id) && autoInForce(r, details[id] || {}))
    .map(([id]) => id).sort();
}

/**
 * Undo auto-applied values: each card whose auto values are still in force gets its previous state back (a card the
 * auto-apply added is removed again). The reading is remembered as undone so the same reading is never re-applied; the
 * card then waits in 「需要你确认」. A card the user changed since is left alone (its record is just dropped).
 * Returns {next, store, ids (cards actually restored)}.
 */
export function undoAuto(owned, store, ids) {
  let next = normalizeOwned(owned);
  const cards = { ...store.cards };
  const undone = { ...store.undone };
  const done = [];
  for (const id of ids) {
    const r = cards[id];
    if (!r) continue;
    const have = new Set([...(next.p || []), ...(next.s || [])]);
    if (have.has(id) && autoInForce(r, next.details?.[id] || {})) {
      next = r.prev.owned
        ? applyCardDecision(next, id, { own: true, level: r.prev.level ?? null, limit_break: r.prev.limit_break ?? null })
        : applyCardDecision(next, id, { own: false });
      done.push(id);
    }
    if (r.sig) undone[id] = r.sig;
    delete cards[id];
  }
  return { next, store: { ...store, cards, undone }, ids: done };
}

/** The user decided these cards themselves (确认 / 保存 / 移出 / bulk 确定): their values count as user-set from now on. */
export function forgetAuto(store, ids) {
  const list = (ids || []).filter((id) => store.cards[id]);
  if (!list.length) return store;
  const cards = { ...store.cards };
  for (const id of list) delete cards[id];
  return { ...store, cards };
}

// ------------------------------------------------------------------------------------------------ view pieces
const fmtLv = (e, v = e.shown) => (e.kind === "p" ? "" : v.level != null ? `Lv${v.level}` : "Lv?");
const fmtLb = (v) => (v.limit_break != null ? `${v.limit_break}凸` : "凸?");
export const valuesText = (e, v = e.shown) => [fmtLv(e, v), fmtLb(v)].filter(Boolean).join(" · ");

/** Four stars, `n` filled: gold for 1–3, purple when fully broken (as in the game). */
export function stars(n) {
  if (!lbOk(n)) return null;
  return h("span", { class: `lb-stars${n === MAX_LIMIT_BREAK ? " is-max" : ""}`, role: "img", "aria-label": `${n}凸`, title: `${n}凸` },
    Array.from({ length: MAX_LIMIT_BREAK }, (_, i) => h("span", { class: `lb-star${i < n ? " is-on" : ""}`, "aria-hidden": "true", text: "★" })));
}

function thumb(entry, size) {
  if (entry.src) {
    return h("img", { class: "rc-img", src: entry.src, alt: "", width: String(size), height: String(size), draggable: "false",
      loading: "lazy", decoding: "async" });
  }
  return h("span", { class: "rc-img rc-placeholder", "aria-hidden": "true" }, icon("card", { size: 20 }));
}

function rarityClass(entry) {
  return entry.rarity ? ` rar-${entry.rarity.toLowerCase()}` : "";
}

/** Grid tile: art in a rarity frame, Lv + stars bar, status corner mark, name below. */
export function cardTile(entry, { onOpen, batchActive = false, batchPicked = false } = {}) {
  const v = entry.shown;
  const bar = v.level != null || v.limit_break != null
    ? h("span", { class: "rc-bar" }, entry.kind === "s" ? h("span", { class: "rc-lv num", text: v.level != null ? `Lv${v.level}` : "Lv?" }) : h("span"),
      stars(v.limit_break) || h("span", { class: "rc-lv", text: "凸?" }))
    : null;
  const mark = batchActive
    ? (batchPicked ? h("span", { class: "rc-mark is-picked", "aria-hidden": "true", text: "✓" }) : null)
    : entry.status === "confirmed" || entry.status === "auto" ? null   // a mark only where something is missing or to decide
      : h("span", { class: `rc-mark is-${entry.status}`, "aria-hidden": "true",
        text: entry.status === "unknown" ? "?" : entry.status === "conflict" ? "!" : "" });
  const conf = entry.status === "auto" && entry.auto?.confidence != null ? `（可信度 ${Math.round(entry.auto.confidence * 100)}%）` : "";
  const label = `${entry.name}${entry.title ? `【${entry.title}】` : ""} · ${entry.rarity || "稀有度未知"} · ${valuesText(entry)} · ${STATUS_TEXT[entry.status]}${conf}`;
  return h("button", { type: "button", class: `rc-tile is-${entry.status}${batchPicked ? " is-batch-picked" : ""}`, title: label, "aria-label": label,
    "aria-pressed": batchActive ? String(Boolean(batchPicked)) : null,
    dataset: { card: entry.id, focusKey: `rc-${entry.id}` }, onclick: () => onOpen?.(entry) },
  h("span", { class: `rc-frame${rarityClass(entry)}` }, thumb(entry, 64), bar, mark),
  h("span", { class: "rc-name" }, jaText(entry.name)));
}

/** One 「需要你确认」 row: what was recognised (and what is entered, if different) + 确认 / 修改. */
export function queueRow(entry, { onConfirm, onEdit } = {}) {
  const r = entry.reading;
  const what = !entry.owned
    ? (r ? `识别到持有 · ${valuesText(entry)}` : `识别到持有 · 匹配 ${Math.round((entry.score || 0) * 100)}%`)
    : entry.status === "conflict" ? `已填 ${valuesText(entry, { level: entry.current.level ?? null, limit_break: entry.current.limit_break ?? null })} → 识别 ${valuesText(entry)}`
      : `识别 ${valuesText(entry)}`;
  const confTip = entry.status !== "conflict" && (r || entry.recognised)
    ? (entry.confidence > 0 ? `识别可信度 ${Math.round(entry.confidence * 100)}%（≥${Math.round(AUTO_MIN * 100)}% 自动确认）` : "识别可信度未知")
    : "";
  const confirmLabel = entry.status === "conflict" ? "用识别值" : "确认";
  return h("li", { class: `rq-row is-${entry.status}`, dataset: { card: entry.id }, title: confTip || null },
    h("span", { class: `rc-frame rq-thumb${rarityClass(entry)}` }, thumb(entry, 40)),
    h("span", { class: "rq-main" },
      h("span", { class: "rq-name" }, jaText(entry.name), entry.title ? h("span", { class: "rq-title" }, jaText(` ${entry.title}`)) : null),
      h("span", { class: "rq-what" }, h("span", { text: what }),
        r?.stale ? h("span", { class: "rq-tag is-stale", title: "来自较早的扫描" }, `较早扫描 ${r.date ? r.date.slice(5) : ""}`.trim()) : null)),
    h("span", { class: "rq-actions" },
      h("button", { type: "button", class: "btn btn-small btn-primary", dataset: { focusKey: `rq-ok-${entry.id}` },
        title: `${confirmLabel}：保存 ${entry.name} 的持有与 ${valuesText(entry)}`, onclick: () => onConfirm?.(entry) }, confirmLabel),
      h("button", { type: "button", class: "btn btn-small", dataset: { focusKey: `rq-edit-${entry.id}` }, onclick: () => onEdit?.(entry) }, "修改")));
}

// ------------------------------------------------------------------------------------------------ section
function defaultView(entries) {
  const saved = remembered(VIEW_KEY, {}) || {};
  const hasP = entries.some((e) => e.kind === "p");
  const kind = saved.kind === "p" || saved.kind === "s" ? saved.kind : hasP ? "p" : "s";
  const first = IDOL_UNITS.find(([, names]) => entries.some((e) => e.kind === kind && names.includes(e.name)));
  return {
    kind,
    sort: ["idol", "rarity", "lv"].includes(saved.sort) ? saved.sort : "idol",
    unit: saved.unit === "" || UNIT_NAMES.includes(saved.unit) ? saved.unit : first ? first[0] : "",
    status: "all", rarity: [], attr: [], te: false, q: "", open: "", page: 0,
  };
}
let view = null;  // kept across panel re-renders (module scope), like the store keeps open drawers
let filtersOpen = false;   // 筛选 drawer (状态 / 排序 / 稀有度 / 属性); the chosen filters apply while it is closed
const batch = { active: false, picked: new Set(), level: 1, lb: 0 };   // 批量填写 on the 未识别 list; survives the save's re-render

/** Cards per idol row and idol rows per page for the current window (400 × 788: 5 × 3; the wide layout: up to 12 × 5). */
export function gridSize(width, height, wide = false) {
  const pad = wide ? 48 : 40;
  const cols = Math.max(5, Math.min(12, Math.floor((width - pad - 65) / 59)));
  const rows = wide ? 5 : Math.max(3, Math.min(5, 3 + Math.floor((height - 788) / 66)));
  return { cols, rows };
}
function currentSize(wide) {
  const width = globalThis.document?.querySelector?.(".panel-body")?.clientWidth || globalThis.innerWidth || 400;
  return gridSize(width, globalThis.innerHeight || 788, wide);
}

/** Idols of a card list in roster order (組合 order), names outside the 28 idols last: [[name, cards]…]. */
export function idolRows(list) {
  const rows = new Map();
  for (const e of list) rows.set(e.name, [...(rows.get(e.name) || []), e]);
  const at = (name) => { const i = ROSTER.indexOf(name); return i < 0 ? ROSTER.length : i; };
  return [...rows].sort((a, b) => at(a[0]) - at(b[0]));
}

/** Opens one card's sheet; every caller saves through the same `onCommit(nextOwned, ids)`. */
export function openEntry(entry, { owned, onCommit, onDeclined, onUndoAuto, now } = {}) {
  return openCardSheet(entry, { owned, onCommit: (next) => onCommit?.(next, [entry.id]),
    onDecline: () => { declineEntry(entry); onDeclined?.(); }, onUndoAuto: () => onUndoAuto?.([entry.id]), now });
}

/** Runs `change` and puts the keyboard focus back on the same control (by focus key) if the redraw replaced it. */
function keepFocus(root, change) {
  const before = globalThis.document?.activeElement;
  const key = before && root.contains?.(before) ? before.dataset?.focusKey : null;
  change();
  if (!key || document.activeElement === before) return;
  const next = root.querySelector(`[data-focus-key="${CSS.escape(key)}"]:not(:disabled)`)
    || (key.startsWith("rc-page-") ? root.querySelector('[data-focus-key="rc-page-1"]') : null);
  next?.focus({ preventScroll: true });
}

/**
 * 「持有卡牌」 section: head (count, scan date, 扫描, ⋯), one toolbar row, the unit switch, and a paged list that keeps the
 * page one screen high: one row per idol; 「+N」 shows that idol's cards; search, 未识别 and 全部 + 稀有度/Lv are a flat grid;
 * 待确认 is a list with 确认 / 修改. `onCommit(nextOwned, ids)` saves the user's decision on `ids` (the panel's single save
 * path); `onDeclined()` re-renders after a reading was hidden for this viewer; `onBulkOwned` opens the reviewed bulk dialog;
 * `onUndoAuto(ids)` reverts auto-applied cards; `autoBatch` = ids of the latest auto-apply still in force; `scan` =
 * { date, title, control, note } from the panel. The returned element has `showPending()` for the page's notice.
 */
export function cardsView(entries, { onCommit, onDeclined, onBulkOwned, onUndoAuto, onReload, autoBatch = [], owned, scan = {}, jewel = null, rejected = 0, hasCardScan = true, wide = false, now = Date.now() } = {}) {
  if (!view && entries.length) view = defaultView(entries);   // not before the scan files have loaded (kind default)
  const root = h("section", { class: "owned", "aria-label": "持有卡牌", dataset: { key: "owned" } });
  const body = h("div", { class: "cards", dataset: { key: "cards" } });
  const listBox = h("div", { class: "card-list" });
  const live = () => root.isConnected === true;
  const matches = (kind, status) => filterCards(entries, { kind, status, rarity: [], attr: [], q: "" }).length;
  const ctx = { owned, onCommit, onDeclined, onUndoAuto, now };
  const confirm = (entry) => onCommit?.(applyCardDecision(owned, entry.id, { own: true, ...suggested(entry) }), [entry.id]);
  const edit = (entry) => openEntry(entry, ctx);

  /** `keep` = leave the page number; only the search text redraws the list alone, so typing (and an IME) is not interrupted. */
  const set = (patch, { keep = false, how = null } = {}) => {
    Object.assign(view, patch);
    if (!keep) view.page = 0;
    if (view.status !== "unknown" || patch.kind !== undefined) { batch.active = false; batch.picked.clear(); }
    remember(VIEW_KEY, { kind: view.kind, sort: view.sort, unit: view.unit });
    const redraw = () => keepFocus(root, () => (patch.q !== undefined && patch.status === undefined ? paint() : draw()));
    if (how === "flip" && live()) flip(root.parentElement, redraw); else redraw();
    if (how === "enter" && live()) enter(listBox.querySelectorAll(".idol, .rc-flat > .rc-tile, .rq-row"), { y: 6, step: 16 });
  };
  const clearAll = () => { search.value = ""; set({ status: "all", rarity: [], attr: [], te: false, q: "", open: "" }); };
  const toggleTe = () => set(view.te ? { te: false } : { kind: "p", status: "all", te: true, open: "" }, { how: "enter" });
  const search = h("input", { type: "search", class: "input rc-search", placeholder: "偶像或卡名", "aria-label": "搜索偶像或卡名",
    dataset: { focusKey: "rc-search" }, props: { value: view?.q || "" }, oninput: (e) => set({ q: e.target.value, open: "" }) });

  function draw() {
    if (!entries.length || !view) { body.replaceChildren(emptyState({ title: "暂无卡牌" })); return; }
    // the last 待确认 of this kind is done: go on with the other kind, then back to the whole list
    if (view.status === "pending" && !matches(view.kind, "pending")) {
      const other = view.kind === "p" ? "s" : "p";
      if (matches(other, "pending")) view.kind = other; else view.status = "all";
    }
    const active = view.rarity.length + view.attr.length + (view.status !== "all") + (view.te ? 1 : 0);
    const kinds = h("div", { class: "segmented kind", role: "group", "aria-label": "卡牌类型" }, ["p", "s"].map((k) =>
      h("button", { type: "button", class: `segment${view.kind === k ? " is-selected" : ""}`, "aria-pressed": String(view.kind === k),
        dataset: { focusKey: `rc-kind-${k}` }, onclick: () => set({ kind: k, status: "all", rarity: [], attr: [], te: false, open: "" }, { how: "enter" }) },
      `${k === "s" ? "S" : "P"} 卡`, h("small", { class: "num" }, String(matches(k, "all"))))));
    const filterBtn = h("button", { type: "button", class: `btn filter-btn${filtersOpen || active ? " is-on" : ""}`, "aria-expanded": String(filtersOpen),
      title: "状态 · True End · 排序 · 稀有度 · 属性", dataset: { focusKey: "rc-filter" }, onclick: () => { filtersOpen = !filtersOpen; set({}, { keep: true, how: "flip" }); } },
    "筛选", active ? h("b", { class: "num" }, String(active)) : null);
    body.replaceChildren(...[trueEndRow(), h("div", { class: "bar" }, kinds, h("div", { class: "search-wrap" }, icon("search", { size: 16 }), search), filterBtn),
      filtersOpen ? filterRows() : null, listBox].filter(Boolean));
    paint();
  }

  function filterRows() {
    const mine = entries.filter((e) => e.kind === view.kind);
    const counts = statusCounts(mine);
    const rarities = RARITY_ORDER.filter((r) => mine.some((e) => e.rarity === r));
    const row = (label, content) => h("div", { class: "filter-row" }, h("span", { class: "dim" }, label), content);
    const toggle = (key, value) => set({ [key]: view[key].includes(value) ? view[key].filter((x) => x !== value) : [...view[key], value], open: "" });
    const status = (key, label, count, title = null) => chip(label, { pressed: view.status === key, count, focusKey: `rc-st-${key}`, title,
      onclick: () => set({ status: view.status === key ? "all" : key, open: "" }) });
    return h("div", { class: "filters", role: "group", "aria-label": "筛选与排序", dataset: { key: "filters" } },
      row("状态", h("div", { class: "chip-row", role: "group", "aria-label": "按状态筛选" }, status("all", "全部", null),
        status("pending", "待确认", counts.pending, "已识别，持有或 Lv/凸 未确认"), status("unknown", "未识别", counts.unknown, "已持有，Lv/凸 未知"),
        status("confirmed", "已确认", counts.confirmed + counts.auto))),
      view.kind === "p" && trueEndRead() ? row("TE", h("div", { class: "chip-row", role: "group", "aria-label": "按 True End 筛选" },
        chip("未达成", { pressed: view.te, count: mine.filter((e) => trueEndOpen(e.id)).length, focusKey: "rc-te", onclick: toggleTe }))) : null,
      row("排序", choiceChips({ label: "排序", value: view.sort, focusKey: "rc-sort", cls: "rc-sort", onPick: (v) => set({ sort: v }),
        options: [["idol", "偶像", "按偶像排序"], ["rarity", "稀有度", "按稀有度排序"], ["lv", "Lv", "按 Lv/凸 排序"]] })),
      rarities.length ? row("稀有度", h("div", { class: "chip-row", role: "group", "aria-label": "按稀有度筛选" }, rarities.map((r) =>
        chip(r, { pressed: view.rarity.includes(r), focusKey: `rc-rar-${r}`, lead: h("span", { class: `rar-swatch rar-${r.toLowerCase()}`, "aria-hidden": "true" }),
          onclick: () => toggle("rarity", r) })))) : null,
      row("属性", h("div", { class: "chip-row", role: "group", "aria-label": "按属性筛选" }, ATTRS.map(([key, short, word]) =>
        chip(short, { pressed: view.attr.includes(key), focusKey: `rc-attr-${key}`, title: word,
          lead: badgeIcon(attrIconKey(key), { size: 14, decorative: true, cls: "chip-badge" }), onclick: () => toggle("attr", key) })))));
  }

  /** The list under the toolbar: unit switch (unless flat), one caption line with the pager, the page itself. */
  function paint() {
    const { cols, rows } = currentSize(wide);
    listBox.style?.setProperty?.("--cols", String(cols));
    const list = filterCards(entries, view);
    const flat = Boolean(view.q.trim()) || view.te || view.status === "pending" || view.status === "unknown";
    const names = view.unit ? IDOL_UNITS.find(([u]) => u === view.unit)[1] : null;
    const scope = flat || !names ? list : list.filter((e) => names.includes(e.name));
    const narrowed = view.rarity.length > 0 || view.attr.length > 0 || view.te || view.status !== "all";
    const opened = !flat && view.open ? scope.filter((e) => e.name === view.open) : [];
    const parts = [];
    let title, back = null, pages, page, content, total = scope.length;
    const cut = (items, size) => {
      pages = Math.max(1, Math.ceil(items.length / size));
      page = view.page = Math.min(view.page, pages - 1);
      return items.slice(page * size, (page + 1) * size);
    };
    const grid = (cards, named) => h("div", { class: `rc-grid rc-flat${named ? " is-named" : ""}`, role: "group", "aria-label": `${view.kind === "p" ? "P" : "S"} 卡 ${total} 张` },
      cut(cards, (cols + 1) * rows).map((e) => tile(e)));
    if (flat || (!names && view.sort !== "idol")) {
      title = view.q.trim() ? "搜索结果" : view.te && view.status === "all" ? "TE 未达成" : flat ? STATUS_TEXT[view.status] : "全部偶像";
      if (flat) back = ["清除", clearAll, "rc-clear", "close"];
      content = view.status === "pending" ? h("ul", { class: "rq-list" }, cut(queueOf(scope), rows + 1).map((e) => queueRow(e, { onConfirm: confirm, onEdit: edit })))
        : grid(scope, true);
    } else if (opened.length) {
      title = view.open; total = opened.length;
      back = ["返回", () => set({ open: "" }, { how: "flip" }), "rc-back", "back"];
      content = grid(opened, false);
    } else {
      const byIdol = new Map(idolRows(scope));
      const groups = names && !narrowed ? names.map((n) => [n, byIdol.get(n) || []]) : [...byIdol];
      title = names ? unitName(view.unit) : "全部偶像";
      content = h("div", { class: "idols" }, cut(groups, rows).map(([name, cards]) => idolRow(name, cards, cols)));
    }
    if (!flat) parts.push(unitSwitch());
    if (view.status === "unknown" && scope.length) parts.push(batchBar(scope));
    const turn = (to) => {
      const height = content.offsetHeight || 0;   // a shorter last page keeps the height: the rest of the page does not jump
      set({ page: to }, { keep: true, how: "enter" });
      const last = listBox.lastChild;
      if (height && last?.offsetHeight < height) last.style.minHeight = `${height}px`;
    };
    const pages_ = pager(page, pages, turn);
    if (pages_) [...pages_.childNodes].forEach((el, i) => { if (el.dataset && i !== 2) el.dataset.focusKey = `rc-page-${i}`; });
    parts.push(h("div", { class: "unit-name" }, h("b", { lang: "ja" }, title), h("span", { class: "dim num" }, String(total)),
      back ? symBtn(back[3], "", back[0], back[2], back[1]) : null, pages_));
    parts.push(scope.length || (!flat && names && !narrowed) ? content : emptyState({ title: "没有符合条件的卡",
      action: narrowed || view.q ? h("button", { type: "button", class: "btn btn-small", onclick: clearAll }, "清除筛选") : null }));
    listBox.replaceChildren(...parts);
  }

  function unitSwitch() {
    // the icon of the shown unit turns the unit off: every idol, paged
    const bar = unitBar(view.unit, (u) => set({ unit: u, open: "" }, { how: "enter" }), true);
    [...bar.childNodes].forEach((el, i) => { el.dataset.focusKey = `rc-unit-${i}`; });
    return bar;
  }
  function tile(e) {
    const picking = view.status === "unknown" && batch.active;
    const el = cardTile(e, { batchActive: picking, batchPicked: batch.picked.has(e.id), onOpen: picking ? togglePick : edit });
    el.dataset.key = `c${e.id}`;
    return el;
  }
  function idolRow(name, cards, cols) {
    const more = cards.length - cols;
    return h("section", { class: "idol", "aria-label": name, dataset: { key: name } },
      h("div", { class: "idol-name" }, h("b", { lang: "ja" }, name), more > 0
        ? h("button", { type: "button", class: "more num", title: `显示全部 ${cards.length} 张`, "aria-label": `${name}：显示全部 ${cards.length} 张`,
          dataset: { focusKey: `rc-open-${name}` }, onclick: () => set({ open: name }, { how: "flip" }) }, `+${more}`)
        : h("span", { class: "dim num" }, String(cards.length))),
      h("div", { class: "rc-grid" }, cards.slice(0, cols).map(tile)));
  }
  function togglePick(entry) {
    if (batch.picked.has(entry.id)) batch.picked.delete(entry.id); else batch.picked.add(entry.id);
    keepFocus(root, paint);
  }

  /** 批量填写: pick cards on the 未识别 list, then a shortcut or an exact Lv / 凸 for all of them. */
  function batchBar(list) {
    const repaint = () => keepFocus(root, paint);
    if (!batch.active) {
      return h("div", { class: "rc-batch" }, h("button", { type: "button", class: "btn btn-small", dataset: { focusKey: "rc-batch-toggle" },
        onclick: () => { batch.active = true; repaint(); } }, "批量填写"));
    }
    const picked = list.filter((e) => batch.picked.has(e.id)).map((e) => e.id);
    const all = picked.length === list.length, support = view.kind === "s", off = !picked.length;
    const rarities = Object.fromEntries(list.map((e) => [e.id, e.rarity]));
    const apply = ({ level, limit_break }) => {
      const res = applyBatchDecision(owned, picked, { level, limit_break, rarities });
      if (!res.ids.length) return;
      batch.picked.clear();
      if (all) batch.active = false;
      onCommit?.(res.next, res.ids);
    };
    const quick = (key, label, values) => h("button", { type: "button", class: "btn btn-small", disabled: off, dataset: { focusKey: `rc-batch-${key}` }, onclick: () => apply(values) }, label);
    return h("div", { class: "rc-batch is-open" },
      h("div", { class: "rc-batch-row" },
        h("button", { type: "button", class: "btn btn-small btn-text", dataset: { focusKey: "rc-batch-all" },
          onclick: () => { if (all) batch.picked.clear(); else for (const e of list) batch.picked.add(e.id); repaint(); } }, all ? "取消全选" : `全选 ${list.length} 张`),
        h("span", { class: "dim num", text: `已选 ${picked.length} 张` }),
        symBtn("check", "push", "完成", "rc-batch-done", () => { batch.active = false; batch.picked.clear(); repaint(); })),
      h("div", { class: "rc-batch-row" }, h("span", { class: "dim rc-batch-label" }, "快捷"),
        support ? quick("lv1", "0 凸 Lv.1", { limit_break: 0, level: 1 }) : quick("lb0", "0 凸", { limit_break: 0 }),
        support ? quick("max", "4 凸满级", { limit_break: 4, level: "cap" }) : quick("lb4", "4 凸", { limit_break: 4 })),
      h("div", { class: "rc-batch-row" }, h("span", { class: "dim rc-batch-label" }, "指定"),
        support ? [h("span", { class: "dim" }, "Lv"), h("input", { class: "input rc-batch-lv num", type: "number", min: "1", max: String(MAX_LEVEL), inputmode: "numeric",
          "aria-label": "批量 Lv", dataset: { focusKey: "rc-batch-lv" }, props: { value: batch.level }, oninput: (e) => { const n = Number(e.target.value); if (lvOk(n)) batch.level = n; } })] : null,
        h("div", { class: "segmented rc-lb-seg", role: "radiogroup", "aria-label": "批量凸数" }, [0, 1, 2, 3, 4].map((v) =>
          h("button", { type: "button", role: "radio", class: `segment${batch.lb === v ? " is-selected" : ""}`, "aria-checked": String(batch.lb === v),
            dataset: { focusKey: `rc-batch-lb-${v}` }, onclick: () => { batch.lb = v; repaint(); } }, String(v)))),
        h("button", { type: "button", class: "btn btn-small btn-primary push", disabled: off, dataset: { focusKey: "rc-batch-apply" },
          onclick: () => apply({ limit_break: batch.lb, level: support ? batch.level : null }) }, "应用")));
  }

  /** ⋯: the reviewed bulk import, 批量填写 on the 未识别 list, and re-reading the scan files. */
  function moreButton() {
    const unknown = ["p", "s"].map((k) => [k, matches(k, "unknown")]).sort((a, b) => b[1] - a[1])[0];
    const items = [
      hasCardScan ? { label: "导入持有卡牌", onSelect: () => onBulkOwned?.() } : null,
      unknown[1] ? { label: "批量填写 Lv 与凸", onSelect: () => { set({ kind: unknown[0], status: "unknown", q: "", open: "" }); search.value = ""; batch.active = true; paint(); } } : null,
      onReload ? { label: "重新读取扫描结果", onSelect: () => onReload() } : null,
    ].filter(Boolean);
    return items.length ? h("button", { type: "button", class: "icon-btn", "aria-haspopup": "menu", "aria-label": "更多", title: "更多", dataset: { focusKey: "rc-bulk-menu" },
      onclick: (event) => {
        const target = event?.currentTarget;
        const rect = target?.getBoundingClientRect?.();
        openContextMenu({ x: rect?.left, y: rect?.bottom, anchor: target, label: "持有卡牌", items });
      } }, icon("more", { size: 16 })) : null;
  }

  /** 「TE 未达成 67 ◆396,000」: how many P cards still miss their True End and the free jewels they give. */
  function trueEndRow() {
    const read = trueEndRead();
    if (!read && !entries.some((e) => e.kind === "p")) return null;
    if (!read) return h("div", { class: "row te-row", title: "在「扫描持有卡」里选「TE 未达成」读取", dataset: { key: "te" } }, h("b", {}, "TE 未达成"), h("span", { class: "dim push" }, "未读取"));
    const list = entries.filter((e) => e.kind === "p" && trueEndOpen(e.id));
    const jewels = trueEndJewels(list.map((e) => e.rarity));
    return h("div", { class: "row te-row", dataset: { key: "te" } },
      h("button", { type: "button", class: `chip te-chip${view?.te ? " is-on" : ""}`, "aria-pressed": String(Boolean(view?.te)), title: "只看未达成的 P 卡", dataset: { focusKey: "rc-te-row" },
        onclick: toggleTe },
      h("span", {}, "TE 未达成"), h("span", { class: "chip-count num" }, String(list.length))),
      list.length ? h("span", { class: "te-jewel num", title: ["首次达成可获得", ...jewels.lines].join("\n") }, jewel?.() || null, jewels.total.toLocaleString("en-US")) : null,
      h("span", { class: "dim num push", title: read.at ? `上次读取：${formatTime(read.at)}` : null }, read.at ? relativeTime(read.at, now) : ""));
  }

  /** The latest auto-apply, with undo; closing it keeps the confirmations. Tiles a scan could not read are counted here. */
  function noteRow() {
    const auto = autoBatch.length && !autoNoticeClosed(autoBatch);
    if (!auto && !rejected) return null;
    const row = h("div", { class: `row auto-note${auto ? "" : " is-quiet"}`, role: "status", dataset: { key: "auto-note" } },
      auto ? h("span", { class: "num" }, `已自动确认 ${autoBatch.length} 张`) : null,
      rejected ? h("span", { class: "dim num", title: AUTO_HINT }, `${rejected} 格未识别`) : null,
      auto ? symBtn("undo", "push", "撤销", "rc-auto-undo", () => onUndoAuto?.(autoBatch), { title: "撤销，回到待确认" }) : null,
      // 2026-12-03 user: the notice can be closed (the confirmations stay)
      auto ? h("button", { type: "button", class: "icon-btn", "aria-label": "关闭", title: "关闭", dataset: { focusKey: "rc-auto-close" }, onclick: () => {
        saveAutoNoticeClosed(autoBatch);
        if (live()) flip(root.parentElement, () => row.remove()); else row.remove?.();
      } }, icon("close", { size: 16 })) : null);
    return row;
  }

  draw();
  root.append(...[h("div", { class: "row" }, h("h2", {}, "持有卡牌"), entries.length ? h("span", { class: "dim num" }, String(entries.length)) : null,
    h("span", { class: "dim num push", title: scan.title || null }, scan.date || ""), scan.control || null, moreButton()),
  scan.progress || null, scan.note || null, noteRow(), body].filter(Boolean));
  /** Page notice → 确认: the 待确认 list, P first (the kind that has something to decide). */
  root.showPending = () => {
    if (!view) return;
    search.value = "";
    set({ kind: queueOf(entries).find((e) => needsDecision(e) && e.kind === "p") ? "p" : "s", status: "pending", rarity: [], attr: [], te: false, q: "", open: "" }, { how: "enter" });
  };
  return root;
}

// ------------------------------------------------------------------------------------------------ card sheet
/**
 * Card sheet dialog: big art, what was recognised (source frame, date) vs what is saved, and an editor (Lv box for S,
 * 凸 0–4 segments). 保存 / 确认 writes through onCommit; 移出持有 removes; 忽略此识别 hides this reading for this viewer.
 */
export function openCardSheet(entry, { owned, onCommit, onDecline, onUndoAuto, now = Date.now() } = {}) {
  if (typeof document === "undefined" || typeof document.createElement("dialog").showModal !== "function") return null;
  const titleId = nextId("sheet");
  const start = entry.status === "confirmed" || entry.status === "unknown" || entry.status === "auto"
    ? { level: entry.current.level ?? null, limit_break: entry.current.limit_break ?? null } : suggested(entry);
  let lb = start.limit_break;
  const dialog = h("dialog", { class: "dialog rc-sheet", "aria-labelledby": titleId });
  const close = () => { dialog.close(); dialog.remove(); };
  const err = h("span", { class: "rc-err small", role: "status" });
  const level = entry.kind === "s"
    ? h("input", { class: "input rc-lv-input num", type: "number", min: "1", max: String(MAX_LEVEL), inputmode: "numeric", placeholder: "未知",
      "aria-label": "Lv（空白=未知）", props: { value: start.level ?? "" } })
    : null;
  const segs = h("div", { class: "segmented rc-lb-seg", role: "radiogroup", "aria-label": "凸" });
  const paint = () => {
    segs.replaceChildren(...[null, 0, 1, 2, 3, 4].map((v) => h("button", { type: "button", role: "radio", class: `segment${lb === v ? " is-selected" : ""}`,
      "aria-checked": String(lb === v), onclick: () => { lb = v; paint(); } }, v === null ? "未知" : `${v}`)));
  };
  paint();
  const save = () => {
    const raw = level ? String(level.value).trim() : "";
    const lv = raw === "" ? null : Number(raw);
    if (level && raw !== "" && !lvOk(lv)) { err.textContent = `Lv 需为 1–${MAX_LEVEL} 的整数，或留空表示未知`; return; }
    onCommit?.(applyCardDecision(owned, entry.id, { own: true, level: lv, limit_break: lb }));
    close();
  };
  const r = entry.reading;
  const facts = [
    ["状态", entry.status === "auto" && entry.auto ? `${STATUS_TEXT.auto}${entry.auto.confidence != null ? `（可信度 ${Math.round(entry.auto.confidence * 100)}%）` : ""}${entry.auto.at ? ` · ${formatTime(entry.auto.at)}` : ""}` : STATUS_TEXT[entry.status]],
    r ? ["识别", `${valuesText(entry, { level: r.level, limit_break: r.limitBreak })}${r.stale ? "（较早扫描）" : ""}`] : entry.score != null ? ["识别", `持有 · 匹配 ${Math.round(entry.score * 100)}%`] : null,
    r ? ["来源", `${r.date ? `扫描 ${r.date} · ` : ""}可信度 ${entry.confidence > 0 ? `${Math.round(entry.confidence * 100)}%` : "未知"}`] : null,
    entry.owned ? ["已保存", Object.keys(entry.current).length ? valuesText(entry, { level: entry.current.level ?? null, limit_break: entry.current.limit_break ?? null }) : "持有 · Lv/凸 未填"] : ["已保存", "未加入持有卡牌"],
  ].filter(Boolean);
  const primary = entry.owned && entry.status !== "pending" && entry.status !== "conflict" ? "保存" : "确认";
  const undo = entry.status === "auto" && onUndoAuto
    ? h("button", { type: "button", class: "btn btn-text", title: entry.auto?.added ? "撤销：从「持有卡牌」移除这张自动加入的卡" : "撤销：恢复确认前的 Lv/凸",
      onclick: () => { onUndoAuto(); close(); } }, "撤销确认")
    : null;
  dialog.append(
    h("div", { class: "rc-sheet-head" },
      h("span", { class: `rc-frame rc-sheet-art${rarityClass(entry)}` }, thumb(entry, 96)),
      h("div", { class: "rc-sheet-id" },
        h("h2", { id: titleId, class: "dialog-title" }, jaText(entry.name)),
        entry.title ? h("div", { class: "muted small" }, jaText(entry.title)) : null,
        h("div", { class: "rc-sheet-tags" },
          entry.rarity ? h("span", { class: `rc-tag rar-text rar-${entry.rarity.toLowerCase()}`, text: entry.rarity }) : null,
          h("span", { class: "rc-tag", text: entry.kind === "p" ? "P 卡" : "S 卡" }),
          entry.attrText ? h("span", { class: "rc-tag", text: entry.attrText }) : null)),
      h("button", { class: "icon-btn", type: "button", "aria-label": "关闭", title: "关闭", onclick: close }, icon("close", { size: 16 }))),
    h("dl", { class: "kv rc-facts" }, facts.map(([k, v]) => [h("dt", { text: k }), h("dd", {}, jaText(v))])),
    h("div", { class: "rc-edit" },
      level ? h("label", { class: "rc-field" }, h("span", { class: "small muted", text: "Lv" }), level) : null,
      h("div", { class: "rc-field" }, h("span", { class: "small muted", text: "凸" }), segs)),
    err,
    h("div", { class: "dialog-actions rc-sheet-actions" },
      undo,
      entry.owned && !undo ? h("button", { type: "button", class: "btn btn-text", title: "从「持有卡牌」移除这张卡及其 Lv/凸",
        onclick: () => { onCommit?.(applyCardDecision(owned, entry.id, { own: false })); close(); } }, "移出持有") : null,
      (entry.status === "pending" || entry.status === "conflict") ? h("button", { type: "button", class: "btn btn-text",
        title: "不采用这次识别（有新结果时会再次出现）", onclick: () => { onDecline?.(); close(); } }, "忽略此识别") : null,
      h("span", { class: "grow" }),
      h("button", { type: "button", class: "btn", onclick: close }, "取消"),
      h("button", { type: "button", class: "btn btn-primary", onclick: save }, primary)));
  dialog.addEventListener("cancel", (event) => { event.preventDefault(); close(); });
  document.body.append(dialog);
  dialog.showModal();
  level?.focus?.();
  return dialog;
}

/** U18: counters like 体力 move within hours, so a reading is flagged after 6 h (was 1 day). */
export const STALE_MS = 6 * 3600 * 1000;
export const STALE_NOTE = "（超过 6 小时）";

/** Freshness of an observation: {text: "3 天前", stale: older than STALE_MS, title: exact time}. */
export function freshness(at, now = Date.now()) {
  if (!at) return { text: "", stale: false, title: "" };
  const t = Date.parse(at);
  if (Number.isNaN(t)) return { text: "", stale: false, title: "" };
  return { text: relativeTime(at, now), stale: now - t > STALE_MS, title: formatTime(at) };
}
