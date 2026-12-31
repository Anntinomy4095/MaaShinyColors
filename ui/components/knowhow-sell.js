// 推荐卖出: every physical book of the library judged by the rules of agent/core/knowhow_keep.py
// (the post-Produce sell step), weakest 評価値 first; a copy recommended for sale leaves the library before the next
// copy is judged, so two copies never vouch for each other. Advice only: Maa sells nothing from this list.
// tests/test_knowhow_sell.py checks it against knowhow_keep.decide.
import { nameMatches, normalizeName } from "./knowhow-data.js";

export const SELL_STRATEGIES = ["useless_only", "keep3", "keep1"];
export const SELL_STRATEGY_LABEL = { useless_only: "只卖没用的", keep3: "库存够 3 本", keep1: "库存有 1 本" };
const COPIES = { useless_only: null, keep3: 3, keep1: 1 };
const LOCK_BELOW = 3;
const UNSURE_COPIES = 3;
const HEAD_KEEP_TIER = 2;
const HEAD = /^((?:Vocal|Dance|Visual|メンタル)(?:UP|上限UP))(\+{0,3})$/;
// knowhow_keep._LOW: + NON_TRANSFERABLE, without the trailing tier.
const LOW = new RegExp("^ファンの声援|^ファーストライブ|^ファイナルライブ|目標.成|^WING優勝|^WING準決勝|トワコレ|トヴコレ|^ファン感謝祭"
  + "|^ファン感MVP|^G\\.?R\\.?A\\.?D\\.?(予選|敗者復活|決勝)|^G\\.R\\.A\\.D\\.\\((Vo|Da|Vi|Le|Ce)\\)$"
  + "|^LandingPoint\\((Vo|Da|Vi|Me)\\)$|^LandingPoint大成功\\(アビリティ\\)|^W\\.I\\.N\\.G\\.\\("
  + "|^(なないろ歌合戦|週刊プリズムメロディーズ|TOPSONGS|七彩メモリーズ)");
const TIER = /\+{1,3}(?=(\([^)]*\))?$)/;
export const SELL_REASON = { useless: "没有有用的条目", enough: "想要的条目库存已够", below_min: "想要的条目 Lv 未达标，库存已够" };

export function headTier(name) {
  const m = HEAD.exec(normalizeName(name));
  return m ? [m[1], m[2].length] : null;
}

export function isLowValue(name) {
  return LOW.test(normalizeName(name).replace(TIER, ""));
}

/** Highest Lv per row name (KnowhowBookRecord.levels). */
function levels(book) {
  const out = new Map();
  for (const r of book.rows) if (Number.isInteger(r.level) && r.level > (out.get(r.name) ?? 0)) out.set(r.name, r.level);
  return out;
}

class Pool {
  constructor() { this.names = new Map(); this.heads = new Map(); }
  add(book, n) {
    if (!book.complete || !n) return;
    for (const [name, lv] of levels(book)) bump(this.names, name, lv, n);
    const heads = new Set(book.rows.map((r) => headTier(r.name)).filter(Boolean).map(([t, k]) => `${t}|${k}`));
    for (const key of heads) { const [t, k] = key.split("|"); bump(this.heads, t, Number(k), n); }
  }
  copies(name, level) {
    const head = headTier(name);
    const table = head ? this.heads.get(head[0]) : this.names.get(name);
    let sum = 0;
    for (const [lv, n] of table || []) if (lv >= level) sum += n;
    return sum;
  }
}
function bump(map, key, lv, n) {
  const levelsOf = map.get(key) || new Map();
  levelsOf.set(lv, (levelsOf.get(lv) || 0) + n);
  map.set(key, levelsOf);
}

/** knowhow_keep.decide with selling on: {sell, reason}. ``pool`` holds the rest of the library, not this copy. */
export function judge(book, wanted, pool, strategy, countsOk) {
  if (book.protected) return { sell: false, reason: "protected" };
  if (!book.complete) return { sell: false, reason: "incomplete" };
  if (!wanted.length) return { sell: false, reason: "no_wanted" };
  const best = new Map();
  let near = false;
  const others = [];
  for (const row of book.rows) {
    const hits = wanted.filter((w) => nameMatches(w, row.name));
    const met = hits.filter((w) => Number.isInteger(row.level) && row.level >= w.min_level);
    const head = headTier(row.name);
    if (met.length && !head) {
      const cur = best.get(row.name);
      if (!cur || row.level > cur.level) best.set(row.name, { level: row.level, have: pool.copies(row.name, row.level) });
      continue;
    }
    near = near || hits.length > 0;
    if (head) {
      if ((head[1] >= HEAD_KEEP_TIER || met.length) && !best.has(row.name)) best.set(row.name, { level: head[1], have: pool.copies(row.name, head[1]) });
    } else if (!isLowValue(row.name)) others.push(row);
  }
  const needs = [...best.values()];
  const unique = others.filter((r) => pool.copies(r.name, r.level ?? 0) < (countsOk || r.level === 1 ? 1 : UNSURE_COPIES));
  const copies = countsOk ? COPIES[strategy] : null;
  let reason = null;
  if (!needs.length && !near && !unique.length) reason = "useless";
  else if (copies !== null && !unique.length && needs.every((n) => n.have >= copies)) reason = needs.length ? "enough" : "below_min";
  if (!reason) return { sell: false, reason: needs.some((n) => n.have < LOCK_BELOW) ? "scarce" : needs.length ? "needed" : near ? "near" : "unique" };
  return book.marked ? { sell: false, reason: "marked" } : { sell: true, reason };
}

/** The library's physical count equals the 所持数 of a complete grid read (knowhow_keep counts_ok). */
export function libraryCountsOk(books, scan) {
  const physical = books.reduce((n, b) => n + (b.count || 1), 0);
  return Boolean(scan?.grid?.complete) && physical === scan.grid.owned_total && (!scan.sync || scan.sync.state === "up_to_date");
}

/**
 * Sale advice for the scanned library: {books: Map fingerprint -> {copies, reason, text}, copies, kinds, countsOk}.
 * Copies are judged weakest first (評価値 ascending, then fingerprint).
 */
export function sellAdvice(books, wanted, { strategy = "useless_only", countsOk = false } = {}) {
  const pool = new Pool();
  for (const b of books) pool.add(b, b.count || 1);
  const order = [...books].sort((a, b) => (a.eval_value ?? 0) - (b.eval_value ?? 0) || (a.fingerprint < b.fingerprint ? -1 : 1));
  const out = new Map();
  let total = 0;
  for (const book of order) {
    for (let k = 0; k < (book.count || 1); k += 1) {
      pool.add(book, -1);
      const v = judge(book, wanted, pool, strategy, countsOk);
      if (!v.sell) { pool.add(book, 1); break; }       // the remaining copies are judged alike
      const cur = out.get(book.fingerprint) || { copies: 0, reason: v.reason, text: SELL_REASON[v.reason] };
      cur.copies += 1;
      out.set(book.fingerprint, cur);
      total += 1;
    }
  }
  return { books: out, copies: total, kinds: out.size, countsOk, strategy };
}
