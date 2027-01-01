// 资源 tab (0.2, 2026-12-24): one page, top to bottom:
//   1. 提醒 (notice-card.js) — 消耗待核对 and 待确认 cards; 查看 opens the record list below it, 确认 the 待确认 list.
//   2. 持有数量 — マニー / Fes 参加权 / 体力 / ジュエル in four equal columns, with one 更新.
//   3. 持有卡牌 — resource-cards.js: P/S, search, 筛选, unit switch, one paged screen of cards; 扫描 and ⋯ in its head.
//   4. one list card — W.I.N.G. 推荐支援, 最近运行读数, 卡牌数据. The wide layout uses the same page with more columns.
// Every value shown was observed (engine readings or the offline scan files); nothing is inferred or zero-filled.
// Owned cards are saved after an explicit tap (确认 / 保存 here, 确定 in the reviewed bulk dialogs) or — at the user's
// request (2026-10-08b) — automatically for high-confidence readings, once per newly loaded scan file, never over a value
// the user set, with undo (resource-cards.js autoApplyPlan / undoAuto). All go through persistOwned() — the one save
// call site in this file. Icons: one look for the page — the pinned in-game tile wherever one exists, in the same square
// well (resIcon); the line / glyph plates remain only as the fallback for packaged builds without private assets.
import { h, symBtn, jaText, clear, formatNumber, formatTime, relativeTime } from "./dom.js";
import { toast, foldSection, openConfirm } from "./common.js";
import { taskName, NEVER_USE_ITEMS, RESOURCE_TASK } from "./display.js";
import { gameDay } from "./store.js";
import { outcomeText } from "./outcomes.js";
import { ledgerKey, openLedger, openNotes } from "./acks.js";
import { noticeCard } from "./notice-card.js";
import { liveStartProblems } from "./daily-panel.js";
import { lastReadSummary, openResourceUpdate } from "./resource-update.js";
import { flip } from "./motion.js";
import { itemIcon, itemSpec, readingItemKey, gameAssets, badgeIcon, attrIconKey, P_ITEM_NAMES } from "./game-assets.js";
import { cleanScan, openInventoryImport } from "./team-import.js";
import { loadLevelScan, cleanLevelScan } from "./team-levels-import.js";
import { ownedCards, saveOwnedCards, normalizeOwned } from "./team-store.js";
import { setTrueEnd } from "./true-end.js";
import { ownedFingerprint } from "./team-proposal.js";
import { cardScanGate, gateTitle, openCardScanConfirm, cardScanProgress, cardScanResultNote } from "./card-scan.js";
import { scanSuffix, bumpScanVersion } from "./scan-version.js";
import { cardLibraryView } from "./card-library.js";
import { cardEntries, cardsView, cardTile, openEntry, needsDecision, unrecognisedTiles, loadDeclined, freshness, STALE_NOTE, loadAuto, saveAuto, autoApplyPlan, undoAuto, forgetAuto, lastBatch } from "./resource-cards.js";

const KIND_LABEL = { shop: "商店", training: "训练", grade: "Grade", match: "Match", business: "营业", mission_status: "每日任务", diagnostics: "诊断" };
// the ⋯ menu measures itself when it opens, so its stylesheet is loaded with the page's own
const STYLE_HREFS = ["styles/resource-inventory.css", "styles/task-add.css"];

export function recommendationPool(cache, owned) {
  if (cache?.state !== "done" || cache.owned_fingerprint !== ownedFingerprint(owned)) return [];
  const held = new Set(owned.s);
  const ids = (value, max) => Array.isArray(value) ? [...new Set(value.filter(id => held.has(id)))].slice(0, max) : [];
  return ["Vo", "Da", "Vi"].map(color => ({ color,
    active: ids(cache.shortlist?.[color]?.active, 4), guest: ids(cache.shortlist?.[color]?.guest, 3),
  })).filter(row => row.active.length || row.guest.length);
}

/** 出战 and Guest are different slots, so each is its own part with its own count. */
export const POOL_PARTS = [["active", "出战"], ["guest", "Guest"]];
export const poolCount = (rows, part) => new Set(rows.flatMap((row) => row[part])).size;

/** One part per slot, one row per attribute, the same tiles as the list; a tap opens the card. */
function recommendationPoolView(rows, entries, onOpen) {
  const byId = new Map(entries.map((e) => [e.id, e]));
  return h("div", { class: "pool" }, POOL_PARTS.filter(([part]) => poolCount(rows, part)).map(([part, label]) =>
    h("div", { role: "group", "aria-label": label, dataset: { pool: part } },
      h("div", { class: "row pool-head" }, h("b", {}, label), h("span", { class: "dim push" }, `${poolCount(rows, part)} 张`)),
      rows.filter((row) => row[part].length).map((row) => h("div", { class: "pool-row", role: "group", "aria-label": row.color },
        h("span", { class: "pool-attr" }, badgeIcon(attrIconKey(row.color.toLowerCase()), { size: 18, decorative: true }), row.color),
        h("div", { class: "rc-grid" }, row[part].filter((id) => byId.has(id)).map((id) => cardTile(byId.get(id), { onOpen }))))))));
}

/**
 * U3: reading tiles from engine run readings (readings.update events / run.history records). Only values the engine
 * actually observed become tiles; nothing is inferred or zero-filled. Falls back to the given list (preview fixtures).
 */
export function readingTiles(runReadings, fallback = []) {
  let money = null;
  let rights = null;
  for (const entry of runReadings || []) {
    const r = entry?.readings || {};
    const source = `${KIND_LABEL[entry.kind] || entry.kind} · ${entry.run_id || ""}`.trim();
    for (const obs of Array.isArray(r.observations) ? r.observations : []) {
      const m = [obs.money_after, obs.money, obs.money_before].find((v) => Number.isInteger(v));
      if (m != null) money = { value: m, observed_at: entry.ts, source };
      const pair = [obs.rights_after, obs.rights, obs.rights_before].find((v) => Array.isArray(v) && v.length === 2);
      if (pair) rights = { value: pair[0], max: pair[1], observed_at: entry.ts, source };
    }
  }
  const tiles = [];
  if (money) tiles.push({ key: "money", label: "マニー", item: "money", unit: "", ...money });
  if (rights) tiles.push({ key: "fes_rights", label: "Fes 参加权", item: "fes", unit: "", ...rights });
  return tiles.length ? tiles : fallback || [];
}

// ------------------------------------------------------------------------------------------------ 识别持有 (holdings)
// Account items / counters always listed (未观测 until a reading exists). Labels for keys game-assets.js lacks.
export const HOLDING_ITEMS = ["money", "stamina", "fes", "bronze_ticket", "silver_ticket", "gold_ticket", "platinum_ticket",
  "lv50_ticket", "skip_ticket", "fes_ticket", "stamina_drink", "handmade_gift", "jewel"];
const EXTRA_LABELS = {
  stamina: { label: "体力（プロデュース）", icon: "dot" },
  lv50_ticket: { label: "Lv50 训练券", icon: "ticket" },
  fes_ticket: { label: "フェスエントリーチケット", icon: "ticket" },
  stamina_drink: { label: "リカバリーソーダ30（体力回复）", icon: "dot" },
  stamina_drink_60: { label: "リカバリーソーダ60", icon: "dot" },          // アイテム一覧 (agent/core/item_list.py)
  stamina_drink_100: { label: "リカバリーソーダ100", icon: "dot" },
  fes_ticket_5: { label: "フェスエントリーチケット5", icon: "ticket" },
  continue_ticket: { label: "コンティニューチケット", icon: "ticket" },
  handmade_gift: { label: "お手製差し入れ", icon: "dot" },
};
const ITEM_ID = /^[a-z][a-z0-9_]{0,40}$/;
const ICON_SRC = /^game-assets\/item-scan\/[a-z0-9_]{1,48}\.png$/;
const FRAME = /^[\w./-]{1,200}$/;
const CARD_ID = /^[12]\d{9}$/;

function iso(value) {
  return typeof value === "string" && value.length <= 40 && !Number.isNaN(Date.parse(value)) ? value : null;
}
function count(value) {
  return Number.isInteger(value) && value >= 0 && value <= 1e10 ? value : null;
}
function unit(value) {
  return typeof value === "number" && Number.isFinite(value) ? Math.max(0, Math.min(1, value)) : null;
}
function text(value, max = 60) {
  return typeof value === "string" ? value.slice(0, max) : "";
}

/** Validated tools/item_inventory_scan.py output: {items: [...], cards: {id: {frame, observedAt, score}}, generatedAt}. */
export function cleanItemScan(data) {
  const out = { items: [], cards: {}, generatedAt: "" };
  if (!data || typeof data !== "object" || data.version !== 1) return out;
  const seen = new Set();
  for (const item of Array.isArray(data.items) ? data.items.slice(0, 500) : []) {
    const id = item?.id;
    if (typeof id !== "string" || !ITEM_ID.test(id) || seen.has(id) || count(item.count) === null) continue;
    seen.add(id);
    out.items.push({
      id, count: item.count, max: count(item.max), plus: count(item.plus), confidence: unit(item.confidence),
      frame: typeof item.frame === "string" && FRAME.test(item.frame) ? item.frame : "", observedAt: iso(item.observed_at),
      name: text(item.name), look: text(item.look), icon: typeof item.icon === "string" && ICON_SRC.test(item.icon) ? item.icon : null,
      produce: item.kind === "produce_item", indicatorOnly: item.indicator_only === true,
    });
  }
  for (const card of Array.isArray(data.cards) ? data.cards.slice(0, 3000) : []) {
    if (typeof card?.id !== "string" || !CARD_ID.test(card.id)) continue;
    out.cards[card.id] = { frame: typeof card.frame === "string" && FRAME.test(card.frame) ? card.frame : "",
      observedAt: iso(card.observed_at), score: unit(card.score) };
  }
  out.generatedAt = iso(data.generated_at) || "";
  return out;
}

/** Item readings carried by engine runs: money / Fes rights observations and (future hook) `readings.items`. */
export function engineHoldings(runReadings) {
  const out = {};
  const put = (id, value) => {
    const prev = out[id];
    if (!prev || (Date.parse(value.observedAt || 0) || 0) >= (Date.parse(prev.observedAt || 0) || 0)) out[id] = value;
  };
  for (const entry of runReadings || []) {
    const r = entry?.readings || {};
    const source = `${KIND_LABEL[entry.kind] || entry.kind || "运行"} · ${entry.run_id || ""}`.replace(/ · $/, "");
    const at = iso(entry?.ts);
    for (const obs of Array.isArray(r.observations) ? r.observations : []) {
      const m = [obs.money_after, obs.money, obs.money_before].find((v) => count(v) !== null);
      if (m != null) put("money", { count: m, observedAt: at, source, confidence: null });
      const pair = [obs.rights_after, obs.rights, obs.rights_before].find((v) => Array.isArray(v) && v.length === 2 && v.every((x) => count(x) !== null));
      if (pair) put("fes", { count: pair[0], max: pair[1], observedAt: at, source, confidence: null });
    }
    const items = r.items && typeof r.items === "object" && !Array.isArray(r.items) ? r.items : {};
    for (const [id, value] of Object.entries(items).slice(0, 200)) {
      if (!ITEM_ID.test(id) || count(value?.count) === null) continue;
      put(id, { count: value.count, max: count(value.max), observedAt: at, source, confidence: unit(value.confidence) });
    }
  }
  return out;
}

/**
 * One row per holding: the fixed account list plus every scanned Produce item. Newest observation wins between the engine
 * and the scan file; a holding nobody observed has `count: null` (shown as 未观测, never 0).
 */
export function holdingRows(state, itemScan, runReadings = state?.runReadings) {
  const engine = engineHoldings(runReadings);
  const scanned = Object.fromEntries((itemScan?.items || []).map((i) => [i.id, i]));
  const ids = [...HOLDING_ITEMS, ...(itemScan?.items || []).filter((i) => !HOLDING_ITEMS.includes(i.id)).map((i) => i.id)];
  return [...new Set(ids)].map((id) => {
    const spec = { ...(EXTRA_LABELS[id] || {}), ...(itemSpec(state, id) || {}) };
    const fromScan = scanned[id] ? { ...scanned[id], source: scanned[id].frame ? `截图 ${scanned[id].frame.split("/").pop()}` : "截图扫描" } : null;
    const fromEngine = engine[id] || null;
    const pick = [fromScan, fromEngine].filter(Boolean)
      .sort((a, b) => (Date.parse(b.observedAt || 0) || 0) - (Date.parse(a.observedAt || 0) || 0))[0] || null;
    const label = scanned[id]?.produce ? produceName(id, scanned[id]) : (spec.label || id);
    return {
      id, label, spec: { ...spec, key: id, label }, produce: Boolean(scanned[id]?.produce), icon: scanned[id]?.icon || null,
      count: pick ? pick.count : null, max: pick?.max ?? null, plus: pick?.plus ?? null,
      observedAt: pick?.observedAt || null, source: pick?.source || "", frame: pick === fromScan ? fromScan?.frame || "" : "",
      confidence: pick?.confidence ?? null, indicatorOnly: id === "jewel" || NEVER_USE_ITEMS.has(id) || Boolean(scanned[id]?.indicatorOnly),
    };
  });
}

/** Produce item label: the scan's in-game name, else the アイテム一覧 name for the id (marked 推测 if not `sure`), else 未确认名称. */
export function produceName(id, scanned) {
  if (scanned?.name) return scanned.name;
  const known = P_ITEM_NAMES[id];
  if (known) return known.sure ? known.name : `${known.name}（推测）`;
  return `未确认名称（${scanned?.look || id}）`;
}

/** Card rows from the reviewed-import scan (inventory-scan.js), annotated with per-card frame/time when item-scan has it. */
export function cardRows(cardScan, itemScan) {
  return (cardScan?.cards || []).map((card) => {
    const seen = itemScan?.cards?.[card.id] || null;
    return { id: card.id, score: card.score, frames: card.frames, observedAt: seen?.observedAt || iso(cardScan.generatedAt) || null,
      frame: seen?.frame || "", source: seen?.frame ? `截图 ${seen.frame.split("/").pop()}` : `${card.frames} 帧扫描` };
  });
}

let holdingsCache = null;
/** The local scan modules (gitignored, same-origin imports); missing files give empty results, never errors. */
export async function loadHoldings() {
  const load = (path) => import(`${path}${scanSuffix()}`).then((m) => m.default).catch(() => null);
  const [items, cards, levelScan] = await Promise.all([load("../game-assets/item-scan.js"), load("../game-assets/inventory-scan.js"),
    loadLevelScan().catch(() => cleanLevelScan(null))]);
  holdingsCache = { itemScan: cleanItemScan(items), cardScan: cleanScan(cards), levelScan };
  setTrueEnd(holdingsCache.cardScan.trueEnd);
  return holdingsCache;
}

function ensureStyles() {
  if (typeof document === "undefined") return;
  for (const href of STYLE_HREFS) if (!document.querySelector(`link[href="${href}"]`)) document.head.append(h("link", { rel: "stylesheet", href }));
}

/** "1,234" below 10 000, then "1.2万" / "3.4亿" (tile overlay; the exact value is in the tile title). */
export function compactNumber(value) {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  const trim = (n) => String(Number(n.toFixed(n >= 100 ? 0 : 1)));
  if (Math.abs(value) < 10000) return formatNumber(value);
  if (Math.abs(value) < 1e8) return `${trim(value / 1e4)}万`;
  return `${trim(value / 1e8)}亿`;
}

// ------------------------------------------------------------------------------------------------ summary strip
/**
 * The four counters shown first. Order is fixed so they never jump around. Since 2026-10-08b (user: 「体力icon换成体力药，
 * 训练券换成钻石，fes参加权换成fes回复券」) the fourth card is ジュエル (display only: never spent) and the training tickets
 * live in the 道具 grid.
 */
export const SUMMARY_IDS = ["money", "fes", "stamina", "jewel"];
const SUMMARY_LABEL = { money: "マニー", fes: "Fes 参加权", stamina: "体力", jewel: "ジュエル" };
const SUMMARY_NOTE = { jewel: "不使用" };

/**
 * Icon key for a holding: counters without a tile of their own borrow the in-game item that refills them —
 * 体力 → リカバリーソーダ30, Fes 参加权 → フェスエントリーチケット — when the private assets have that tile.
 */
const ICON_STAND_IN = { stamina: "stamina_drink", fes: "fes_ticket", fes_rights: "fes_ticket" };
export function iconKeyFor(id) {
  const alt = ICON_STAND_IN[id];
  return alt && gameAssets().items[alt] ? alt : id;
}

/** The page's one icon look: a fixed square well holding the game tile (or, without private assets, the line plate). */
export function resIcon(state, id, { size = 32, spec = null } = {}) {
  const key = iconKeyFor(id);
  const use = key === id ? (spec || itemSpec(state, id) || { key: id }) : itemSpec(state, key);
  const inner = itemIcon(use, { size, label: "" });
  const kind = gameAssets().items[key] ? "is-tile" : "is-plate";
  const well = h("span", { class: `res-icon ${kind}`, "aria-hidden": "true", dataset: { icon: key } }, inner);
  if (well.style) { well.style.width = `${size}px`; well.style.height = `${size}px`; }
  return well;
}

/**
 * Summary values: the newest of the holding row (scan / engine) and the matching `state.readings` entry. A counter
 * nobody observed stays `count: null` (未观测).
 */
export function summaryValues(state, rows) {
  const byId = Object.fromEntries(rows.map((r) => [r.id, r]));
  return SUMMARY_IDS.map((id) => {
    const row = byId[id] || { id, count: null, max: null, observedAt: null, source: "" };
    const reading = (state?.readings || []).find((r) => readingItemKey(r) === id && r.value !== null && r.value !== undefined && r.observed_at);
    const fromReading = reading ? { count: reading.value, max: reading.max ?? null, observedAt: reading.observed_at, source: reading.source || "" } : null;
    const fromRow = row.count !== null && row.count !== undefined ? row : null;
    const pick = [fromRow, fromReading].filter(Boolean)
      .sort((a, b) => (Date.parse(b.observedAt || 0) || 0) - (Date.parse(a.observedAt || 0) || 0))[0] || null;
    return { id, label: SUMMARY_LABEL[id], note: SUMMARY_NOTE[id] || "", spec: row.spec || itemSpec(state, id), count: pick ? pick.count : null, max: pick?.max ?? null,
      observedAt: pick?.observedAt || null, source: pick?.source || "", frame: pick?.frame || "" };
  });
}

const hasCount = (v) => v.count !== null && v.count !== undefined;

/** One counter of 持有数量: icon, value, name. The exact value, time and source are in the title. */
export function statCard(value, now, state = null) {
  const observed = hasCount(value);
  const note = value.note ? `（${value.note}）` : "";
  const title = observed ? `${value.label} ${formatNumber(value.count)}${value.max != null ? ` / ${formatNumber(value.max)}` : ""}${note}\n${formatTime(value.observedAt)} · ${value.source || "来源未知"}`
    : `${value.label}：尚未读取${note}`;   // the page shows 「—」 (UI conciseness pass 2026-12-16); never 0
  return h("div", { class: `stat${observed ? "" : " is-missing"}`, title, dataset: { item: value.id } },
    resIcon(state, value.id, { size: 28, spec: value.spec }),
    observed ? h("span", { class: "val num stat-num" }, value.count >= 1e8 ? compactNumber(value.count) : formatNumber(value.count), value.max != null ? h("small", {}, `/${formatNumber(value.max)}`) : null)
      : h("span", { class: "val stat-num" }, "—"),
    h("span", { class: "dim" }, jaText(value.label)));
}

function stocksSection(state, summary, now, { onUpdate } = {}) {
  const read = lastReadSummary(summary.map((v) => ({ count: v.count, at: v.observedAt })), now);
  return h("section", { class: "stocks", "aria-label": "持有数量", dataset: { key: "stocks" } },
    h("div", { class: "row" }, h("h2", {}, "持有数量"),
      h("span", { class: `dim num push${read.stale ? " is-stale" : ""}`, title: read.at ? `${formatTime(read.at)}${read.stale ? STALE_NOTE : ""}` : null }, read.text),
      symBtn("refresh", "", "更新", "res-update", () => onUpdate?.())),
    h("div", { class: "quad" }, summary.map((v) => statCard(v, now, state))),
    extraReadings(state, now));
}

/**
 * Readings that are not holdings (e.g. 任务达成 3/7), as 资源 shows them (pure). 任务达成 is a daily value: it counts only on the
 * game day it was read, the same rule as 主页 (which shows 「—」 for an older one), so the two pages never disagree.
 */
export function visibleExtraReadings(state, now = Date.now()) {
  const today = gameDay(new Date(now));
  return (state?.readings || []).filter((r) => !SUMMARY_IDS.includes(readingItemKey(r) || r.key) && !HOLDING_ITEMS.includes(readingItemKey(r) || r.key)
    && r.value !== null && r.value !== undefined && r.observed_at
    && (readingItemKey(r) !== "mission" || gameDay(new Date(r.observed_at)) === today));
}

function extraReadings(state, now) {
  const list = visibleExtraReadings(state, now);
  if (!list.length) return null;
  return h("ul", { class: "extra-readings num" }, list.slice(0, 4).map((r) => h("li", { title: `${formatTime(r.observed_at)} · ${r.source || ""}` },
    h("span", { class: "dim" }, jaText(r.label || r.key)), ` ${formatNumber(r.value)}${r.max != null ? `/${formatNumber(r.max)}` : ""}`,
    h("span", { class: "dim" }, ` ${relativeTime(r.observed_at, now)}`))));
}

// ------------------------------------------------------------------------------------------------ item tiles
/**
 * Holding icon: a clean game icon from the manifest first (atlas / pinned tile / glyph; since 2026-10-08c every scanned
 * Produce item id has its tile), else — last resort, only when the private assets lack the id — the screenshot crop from
 * the scan, marked `is-crop` (dashed outline, title) so it reads as a stand-in, else the line plate.
 */
function holdingIcon(row, size = 32) {
  const clean = gameAssets().items[iconKeyFor(row.id)];
  if (!clean && row.icon) {
    return h("span", { class: "res-icon is-crop" }, h("img", { class: "holding-img is-crop", src: row.icon, alt: "", width: String(size), height: String(size), draggable: "false",
      loading: "lazy", title: "截图裁剪的图标", dataset: { iconSource: "crop" } }));
  }
  return resIcon(null, row.id, { size, spec: row.spec });
}

/** Full text for an item: name, exact value, when and where it was observed (tile title + the detail line). */
export function holdingDetail(row, now = Date.now()) {
  const observed = row.count !== null && row.count !== undefined;
  if (!observed) return `${row.label}：尚未读取${row.indicatorOnly ? " · 不使用" : ""}`;
  const f = freshness(row.observedAt, now);
  const conf = row.confidence != null ? ` · 置信 ${Math.round(row.confidence * 100)}%` : "";
  const value = `${formatNumber(row.count)}${row.max != null ? ` / ${formatNumber(row.max)}` : ""}${row.plus != null ? ` +${formatNumber(row.plus)}` : ""}`;
  return `${row.label}：${value}${row.indicatorOnly ? " · 不使用" : ""} · ${f.text || "时间未知"}${f.title ? `（${f.title}）` : ""} · ${row.frame ? row.frame.split("/").pop() : row.source || "来源未知"}${conf}`;
}

/**
 * Icon tile: icon, count overlay (compact), name; 未观测 greyed and 「—」 (never 0). Click shows the source line.
 * Never-used items (indicatorOnly) are muted (`is-indicator`); 「不使用」 is in the title, not the name (UI conciseness pass 2026-12-16).
 */
export function holdingTile(row, { onPick, now = Date.now() } = {}) {
  const observed = row.count !== null && row.count !== undefined;
  const label = row.label;
  return h("button", { type: "button", class: `item-tile${observed ? "" : " is-missing"}${row.indicatorOnly ? " is-indicator" : ""}`,
    title: holdingDetail(row, now), dataset: { item: row.id, focusKey: `item-${row.id}` }, onclick: () => onPick?.(row) },
  h("span", { class: "item-tile-icon" }, holdingIcon(row)),
  h("span", { class: `item-tile-count num${observed ? "" : " is-none"}`, text: observed ? compactNumber(row.count) : "—" }),
  h("span", { class: "item-tile-name" }, jaText(label)));
}

/** Observed first, then 未观测, indicator-only (ジュエル, never used) last; stable within each group. */
export function tileOrder(rows) {
  const rank = (r) => (r.indicatorOnly ? 2 : r.count !== null && r.count !== undefined ? 0 : 1);
  return rows.map((r, i) => [r, i]).sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1]).map(([r]) => r);
}

// 「扫描持有卡」: the self-scrolling アイドル一覧 scan, launched by the HOST (cards.scan.start) after the
// page's own confirmation dialog. Gate, confirmation, progress and result text live in card-scan.js; this file only places them.
// A finished scan's import files are re-read here (refreshHoldings) and then follow the normal auto-accept flow; the page
// never writes the owned list from the scan directly (the reviewed 「导入持有卡牌」 dialog, the per-card 确认 and the auto-accept flow are the only savers).
export { cardScanGate };

function scanControl(scan, dev, onCardScan) {
  const el = symBtn("scan", "", scan.label, "holdings-card-scan", () => { if (scan.ready) onCardScan?.(); }, { disabled: !scan.ready, title: gateTitle(scan, dev) });
  el.dataset.cardScan = scan.ready ? "ready" : scan.blocker ? "blocked" : "pending";
  return el;
}

/** The scan part of the 持有卡牌 head: last scan date, the button (or the running scan's progress) and the last result. */
function scanParts(scan, hostScan, scannedAt, { onCardScan, onCardScanStop, dev = false, now } = {}) {
  const day = scannedAt ? formatTime(scannedAt) : "";
  return {
    date: scan.running || !scannedAt ? "" : relativeTime(scannedAt, now), title: day ? `上次扫描：${day}` : null,
    note: cardScanResultNote(hostScan),
    progress: scan.running ? cardScanProgress(hostScan, { onStop: onCardScanStop }) : null,
    control: scan.running ? null : scanControl(scan, dev, onCardScan),
  };
}

/** Newest time among the scan files, or null. */
function scanTime(holdings) {
  return [holdings?.levelScan?.generatedAt, holdings?.cardScan?.generatedAt].filter((at) => iso(at)).sort((a, b) => Date.parse(b) - Date.parse(a))[0] || null;
}

let recordsOpen = false;   // 消耗核对 opened from the notice; closed again when nothing is left

/**
 * The page (scroll root). `onImport` opens the reviewed bulk dialog (nothing saved without 确定); `onCommit(nextOwned, ids)`
 * saves after the user's own 确认 / 保存 tap; `onDeclined` re-renders after 忽略此识别; `recent` / `library` = the panel's rows
 * of the last list card. `actions` carries the notice's 已核对 / 关闭.
 */
export function holdingsView(state, holdings, { actions = {}, onImport, onReload, onCardScan, onCardScanStop, onCommit, onDeclined, onUndoAuto, onUpdate, now = Date.now(), recent = null, library = null } = {}) {
  const summary = summaryValues(state, holdingRows(state, holdings?.itemScan));
  const owned = state ? ownedCards(state) : { p: [], s: [] };
  const auto = loadAuto();
  const entries = cardEntries(owned, { cardScan: holdings?.cardScan, levelScan: holdings?.levelScan, declined: loadDeclined(), auto: auto.cards });
  const card = { owned, onCommit, onDeclined, onUndoAuto, now };
  const cards = cardsView(entries, { ...card, onReload, onBulkOwned: onImport, autoBatch: lastBatch(owned, auto), wide: Boolean(state?.wide),
    rejected: unrecognisedTiles({ cardScan: holdings?.cardScan, levelScan: holdings?.levelScan }), hasCardScan: Boolean(holdings?.cardScan?.cards?.length),
    jewel: () => resIcon(state, "jewel", { size: 16 }),
    scan: scanParts(cardScanGate(state?.policy, state?.host), state?.host?.card_scan, scanTime(holdings), { onCardScan, onCardScanStop, dev: state?.prefs?.developer === true, now }) });

  // 提醒: the same lines (key + text) as 主页, so a closed line is closed on both pages
  const flagged = openLedger(state || {});
  const waiting = entries.filter(needsDecision).length;
  const notes = openNotes(state || {}, [flagged.length ? { key: "ledger", text: `${flagged.length} 条消耗记录待核对` } : null,
    waiting ? { key: "cards", text: `${waiting} 张卡待确认` } : null].filter(Boolean), gameDay(new Date(now)));
  if (!flagged.length) recordsOpen = false;
  const records = recordsSection(state, actions, flagged, now);
  const showRecords = () => {
    recordsOpen = !recordsOpen;
    const change = () => { records.hidden = !recordsOpen; };
    if (records.isConnected) flip(records.parentElement, change); else change();
  };
  const notice = noticeCard(notes.map((note) => (note.key === "ledger"
    ? { tone: "warn", kind: "核对", text: note.text, action: { label: "查看", focusKey: "goto-ledger", onclick: showRecords } }
    : { tone: "violet", kind: "卡牌", text: note.text, action: { label: "确认", focusKey: "goto-cards", onclick: () => { cards.showPending(); cards.scrollIntoView?.({ block: "nearest", behavior: "smooth" }); } } })),
  { onClose: () => { recordsOpen = false; actions.closeNotes?.(notes); } });

  const pool = recommendationPool(state?.host?.team_propose?.cache, owned);
  const folds = [
    pool.length ? foldSection({ key: "res-team-pool", title: "W.I.N.G. 推荐支援", summary: POOL_PARTS.filter(([part]) => poolCount(pool, part)).map(([part, label]) => `${label} ${poolCount(pool, part)}`).join(" · "),
      children: () => recommendationPoolView(pool, entries, (entry) => openEntry(entry, card)) }) : null,
    recent, library].filter(Boolean);
  return h("div", { class: "panel-scroll page res-scroll", dataset: { scrollKey: "resources" } }, notice, records,
    stocksSection(state, summary, now, { onUpdate }), cards,
    folds.length ? h("section", { class: "shelf fold-card", dataset: { key: "folds" } }, folds) : null);
}

/**
 * The single owned-cards save path of this page: per-card 确认 / 保存, the reviewed bulk dialogs, auto-apply and its undo.
 * `userIds` = cards the user decided here (their values count as user-set from now on, so later scans never overwrite them).
 */
function persistOwned(state, actions, value, rerender, { userIds = null, autoStore = null } = {}) {
  // An auto-apply / undo brings its own provenance store; any other save marks the changed cards as user-set.
  saveAuto(autoStore || forgetAuto(loadAuto(), userIds || changedCards(ownedCards(state), normalizeOwned(value))));
  if (!saveOwnedCards(state, actions, value)) rerender?.();
}

/** Ids whose ownership or Lv/凸 differ between two owned lists. */
export function changedCards(a, b) {
  const own = (o) => new Set([...(o?.p || []), ...(o?.s || [])]);
  const ha = own(a), hb = own(b);
  const ids = new Set([...ha, ...hb]);
  return [...ids].filter((id) => ha.has(id) !== hb.has(id)
    || JSON.stringify(a?.details?.[id] || {}) !== JSON.stringify(b?.details?.[id] || {})).sort();
}

/** Holdings objects already offered to auto-apply (any page may load them first: 2026-10-10 the home tab did, so 资源 never ran it). */
const appliedHoldings = new WeakSet();
export function needsAutoApply(holdings) { return Boolean(holdings) && !appliedHoldings.has(holdings); }

/**
 * Auto-apply (b: 「识别准确率八九十基本就是了，不需要确认」): when scan files are loaded, readings
 * with confidence >= AUTO_MIN are saved without per-card confirmation — once per scan file, never over a user-set value.
 * Runs after loading, not while rendering. Returns the ids applied ([] when nothing new).
 */
export function autoApplyHoldings(state, actions, holdings, rerender, { now = Date.now(), notify = toast } = {}) {
  if (!state || !holdings) return [];
  appliedHoldings.add(holdings);
  const owned = ownedCards(state);
  const plan = autoApplyPlan(owned, { cardScan: holdings.cardScan, levelScan: holdings.levelScan, declined: loadDeclined() }, loadAuto(), { now });
  if (!plan.changed) { saveAuto(plan.store); return []; }
  persistOwned(state, actions, plan.next, rerender, { autoStore: plan.store });
  notify(`已自动确认 ${plan.ids.length} 张识别清晰的卡；可在资源页撤销`, "success");
  return plan.ids;
}

/** Undo auto-applied cards (one card from its sheet, or the whole latest batch). */
export function undoAutoApplied(state, actions, ids, rerender) {
  const result = undoAuto(ownedCards(state), loadAuto(), ids);
  persistOwned(state, actions, result.next, rerender, { autoStore: result.store });
  return result.ids;
}

/** Opens the reviewed import; the owned list is saved only through the dialog's 确定 (team-import.js onCommit). */
export function importOwnedCards(state, actions, rerender, open = openInventoryImport) {
  return open({
    owned: ownedCards(state),
    onApply: (merged) => persistOwned(state, actions, merged, rerender),
  });
}

// 最近运行读数 (2026-10-26 role-play D12): Chinese names for the engine's reading fields (run_control.readings). A field
// without a name here is left out rather than shown as an English key; state words go through READING_STATE / outcomeText.
const READING_LABEL = {
  ok: "正常", home_clean: "首页无弹窗", available: "可用", capacity: "容量", quantity: "数量", price: "价格", runs_done: "已完成局数",
  runs_done_today: "今日已完成", remaining: "剩余", level: "等级", stage: "关卡", latest_stage: "最新关卡", total: "总数", count: "数量",
  succeeded: "成功数", counter: "计数", takeover_required: "需接管", status: "状态", outcome: "结果", conclusion: "结论", log_state: "日志状态",
};
const READING_STATE = {
  starting: "准备", succeeded: "成功", failed: "失败", error: "出错", timeout: "超时", interrupted: "中断", skipped: "跳过", sent: "已发送",
  refused: "已拒绝", denied: "已拒绝", unknown: "未知", intent: "已记录意图", not_sent: "未发送", uncertain: "不确定", verified: "已核实",
  takeover: "需接管", completed: "已完成", claimable: "可领取", incomplete: "未完成", nothing_to_do: "已跳过", rights_used_up: "已跳过", rights_reserved: "已跳过", card_at_max_level: "已跳过", stopped: "已停止",
  bought: "已购买", trained: "已训练", played: "已进行", claimed: "已领取", dispatched: "已派遣", sampled: "已采样",
};

/** One run reading as Chinese facts, 「状态 成功 · 数量 3」; fields without a Chinese name are omitted. */
export function readingFacts(readings) {
  const parts = [];
  for (const [key, value] of Object.entries(readings || {})) {
    const label = READING_LABEL[key];
    if (!label) continue;
    if (typeof value === "boolean") parts.push(`${label} ${value ? "是" : "否"}`);
    else if (Number.isInteger(value)) parts.push(`${label} ${value}`);
    else if (typeof value === "string") {
      const word = READING_STATE[value] || (outcomeText(value) !== value ? outcomeText(value) : null);
      if (word) parts.push(`${label} ${word}`);
    } else if (Array.isArray(value) && value.length && value.every(Number.isInteger)) parts.push(`${label} ${value.join("/")}`);
  }
  return parts.join(" · ") || "无数值";
}

// Indicator only: the tool never spends jewels or draws gacha; shown so the boundary is visible.
export const LEDGER_FRESH_MS = 24 * 3600 * 1000;

/** Open ledger entries split by age: `recent` (within 24 h, or without a readable time) and `older`. */
export function splitLedger(flagged, nowMs, freshMs = LEDGER_FRESH_MS) {
  const recent = [];
  const older = [];
  for (const entry of flagged) {
    const at = Date.parse(entry.ts || "");
    (Number.isFinite(at) && nowMs - at > freshMs ? older : recent).push(entry);
  }
  return { recent, older };
}

function ledgerRow(state, actions, l) {
  const at = Date.parse(l.ts || "");
  return h("li", { class: "row spent-row" },
    h("div", {}, h("b", {}, jaText(taskName(state, l.task))), h("span", { class: "dim" }, jaText(l.note || (l.status === "uncertain" ? "结果不确定" : "待核对")))),
    h("span", { class: "dim num push", title: formatTime(l.ts) }, Number.isFinite(at) ? relativeTime(l.ts, state.now ? Date.parse(state.now) || Date.now() : Date.now()) : "—"),
    // the same 已核对 as 主页 / 任务 (acks.js): hides the entry, nothing is retried
    h("button", { class: "btn btn-small", type: "button", dataset: { focusKey: `ack-ledger-${ledgerKey(l)}` },
      onclick: () => actions.ackLedger(ledgerKey(l)) }, "已核对"));
}

/** 消耗核对: the open spend records, older than a day folded; shown from the notice's 查看. */
function recordsSection(state, actions, flagged, now) {
  if (!flagged.length) return null;
  const { recent, older } = splitLedger(flagged, now);
  const ackAll = () => openConfirm({ title: `${flagged.length} 条消耗记录都已核对？`, lines: [], confirmText: "全部已核对" })
    .then((yes) => { if (yes) actions.ackLedgerMany(flagged.map(ledgerKey)); });
  const list = (rows) => h("ul", { class: "book-list" }, rows.map((l) => ledgerRow(state, actions, l)));
  return h("section", { class: "shelf spent", "aria-label": "消耗核对", hidden: recordsOpen ? null : "", dataset: { key: "spent" } },
    h("div", { class: "row" }, h("h2", {}, "消耗核对"), h("span", { class: "dim num" }, String(flagged.length)),
      flagged.length > 1 ? symBtn("check", "push", "全部已核对", "ack-ledger-all", ackAll) : null),
    list(recent.length ? recent : older),
    recent.length && older.length ? h("details", { class: "rest", dataset: { openKey: "ledger-older" } },
      h("summary", {}, `更早 ${older.length} 条`), list(older)) : null);
}

/**
 * A finished host scan wrote new import modules: bump the module version (ES import cache), re-read them and let the normal
 * auto-accept flow apply high-confidence readings; the rest appear in 需要你确认. Returns the applied ids.
 */
export async function refreshHoldings(state, actions, rerender) {
  bumpScanVersion();
  const fresh = await loadHoldings();
  const ids = autoApplyHoldings(state, actions, fresh, rerender);
  rerender?.();
  return ids;
}

// Node unit tests import this module without a browser: define the element only where custom elements exist.
const Base = globalThis.HTMLElement || class {};

class ResourcePanel extends Base {
  set data(value) {
    this._data = value;
    if (holdingsCache && needsAutoApply(holdingsCache)) autoApplyHoldings(value.state, value.actions, holdingsCache, () => this.render());
    if (!holdingsCache && !this._loading) {
      this._loading = loadHoldings()
        .then((holdings) => { if (this._data) autoApplyHoldings(this._data.state, this._data.actions, holdings, () => this.render()); })
        .finally(() => { this._loading = null; if (this._data) this.render(); });
    }
    this.render();
  }
  render() {
    const { state, actions } = this._data;
    ensureStyles();
    clear(this);
    this.className = "panel";
    const now = state.now && !Number.isNaN(Date.parse(state.now)) ? Date.parse(state.now) : Date.now();
    const rerender = () => this.render();

    const runs = (state.runReadings || []).slice(-8).reverse();
    const recent = runs.length ? foldSection({ key: "res-recent", title: "最近运行读数", summary: `${runs.length} 次`,
      children: () => h("ul", { class: "book-list" }, runs.map((r) => h("li", { class: "row spent-row" },
        h("div", {}, h("b", {}, jaText(r.task ? taskName(state, r.task) : KIND_LABEL[r.kind] || r.kind || "运行")), h("span", { class: "dim num" }, jaText(readingFacts(r.readings)))),
        h("span", { class: "dim num push", title: r.ts ? formatTime(r.ts) : null }, r.ts ? relativeTime(r.ts, now) : "—")))) }) : null;
    // app.js openUpdateSection("resources", "res-card-library") scrolls here (设置 → 更新, the update notice)
    const library = h("div", { class: "library-row", dataset: { fold: "res-card-library", key: "library" } }, cardLibraryView(state, actions, { title: "卡牌数据" }));
    const startScan = () => openCardScanConfirm({
      onConfirm: (options) => actions.cardScanStart?.(options),
      libraryMissing: !gameAssets().cards.length && !gameAssets().pCards.length,
      pendingResume: state.host?.card_scan?.pending_resume || null,
    });
    const gate = cardScanGate(state.policy, state.host);
    const reload = () => loadHoldings().then((fresh) => { autoApplyHoldings(this._data.state, this._data.actions, fresh, rerender); rerender(); });
    this.append(holdingsView(state, holdingsCache || { itemScan: cleanItemScan(null), cardScan: cleanScan(null), levelScan: cleanLevelScan(null) }, {
      actions, now, recent, library,
      onImport: () => importOwnedCards(state, actions, rerender),
      onCommit: (next, ids) => persistOwned(state, actions, next, rerender, { userIds: ids || null }),
      onDeclined: rerender,
      onUndoAuto: (ids) => undoAutoApplied(state, actions, ids, rerender),
      onReload: reload,
      onCardScan: startScan,
      onCardScanStop: () => actions.cardScanStop?.(),
      onUpdate: () => openResourceUpdate({ now, counters: summaryValues(state, holdingRows(state, holdingsCache?.itemScan)).map((v) => ({ ...v, at: v.observedAt })),
        onRead: () => actions.startRun(RESOURCE_TASK), readBlocked: state.run?.active ? "正在运行" : liveStartProblems(state)[0] || "",
        onScan: startScan, scanBlocked: gate.ready ? "" : gate.title, onReload: reload }),
    }));
  }
}
if (globalThis.customElements && !globalThis.customElements.get("sc-resource-panel")) {
  globalThis.customElements.define("sc-resource-panel", ResourcePanel);
}
