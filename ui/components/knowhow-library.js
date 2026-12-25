// ① 书库: the read ノウハウブック as a shelf (5×3 per page, the same page as 一覧 in the game) or a list (8 per page), with a
// jump strip per sort group, a slider, search / filters / 推荐卖出 rules, one book's detail and 手动编辑. Display only: Maa
// never sells, protects or marks a book from here.
import { h, symBtn, glyph, icon as line } from "./dom.js";
import { toast } from "./common.js";
import { loadLocal, saveLocal } from "./bridge.js";
import { effectFor, nameMatches } from "./knowhow-data.js";
import {
  GENERAL_IDOL, IDOL_UNITS, LIBRARY_STATUS, PER_PAGE, bookUsability, checkEdit, copyRecords, entryCatalog, entryFilter, libraryList, libraryRows,
  pendingNotes, reviewFacts, searchRecipe, statusCounts,
} from "./knowhow-views.js";
import { analyzeInventory, evaluateBook, newBookValue } from "./knowhow-rules.js";
import { bookHistory, editBook, removeUserBook, setMain } from "./knowhow-plan.js";
import { SELL_STRATEGIES } from "./knowhow-sell.js";
import { reasonText } from "./knowhow-scan.js";
import {
  LEVELS, bookLabel, btn, copyText, coverIdol, entryPicker, entryTag, flag, idolGrid, idolPick, isWide, keyed, pill, seg, sourceText, statText, unitIdols, unitOf,
} from "./knowhow-ui.js";
import { bookCover, unitBar } from "./idol-art.js";
import { cross } from "./notice-card.js";
import { play } from "./motion.js";
import { pager } from "./pager.js";
import { COMPARE_MAX, compareView, isPicked, pickBar, pickedCount, setPicks, togglePick } from "./knowhow-compare.js";

const COLS = 5;
export const PER = { shelf: PER_PAGE, list: 8 };
/** Books per page: 5 per row like 一覧 in the game; the wide layout adds rows while the window has the height. */
export function booksPerPage(mode, wide = false, height = 788) {
  if (!wide) return PER[mode];
  return mode === "list" ? Math.max(8, Math.min(14, Math.floor((height - 400) / 58))) : COLS * Math.max(3, Math.min(6, Math.floor((height - 430) / 112)));
}
const MANY = 8;                       // entries of an opened book before 「+N 条」
const MODE_KEY = "sc-ui-knowhow-view";
const SORTS = [["eval", "評価値"], ["wanted", "目标条目"], ["idol", "偶像"], ["new", "最近读取"]];
const STATUS = [...LIBRARY_STATUS.slice(0, 1), ["new", "新获得"], ...LIBRARY_STATUS.slice(1), ["covered", "可替代"], ["unique", "唯一未保護"], ["review", "需核对"]];
const SELL_TEXT = { useless_only: "无用条目", keep3: "已有 3 本", keep1: "已有 1 本" };
const NEW_GROUP = "新书";
// new books, most useful first (knowhow-rules.js newBookValue, knowhow-views.js pendingNotes)
const VERDICT = { main: "优于主书", fills: "补足缺项", higher: "Lv 更高", same: "书库已有", none: "非目标" };
const RANK = Object.keys(VERDICT);

// Page state: the panel element is rebuilt on every store render.
export const lib = {
  q: "", sort: "eval", status: "all", unit: "", idol: "", picks: [], all: true, minLevel: 1, cat: false, sell: "useless_only", filter: false,
  open: null, page: 0, at: "", more: false, mode: null, select: false, compare: false, diff: false, where: false, entry: "", draft: null, seek: "", per: 0,
};
const catalogState = { group: "common", query: "", more: false };
const CLEAR = { q: "", status: "all", unit: "", idol: "", picks: [], cat: false };

/** Open one book (from 目标 / 带书 / 对比): filters cleared, its page shown. */
export function showBook(fingerprint) {
  Object.assign(lib, CLEAR, { compare: false, select: false, open: fingerprint, draft: null, entry: "", at: "", where: false, seek: fingerprint });
}
/** Open the shelf on one filter (notices). */
export function showStatus(status) {
  Object.assign(lib, CLEAR, { status, filter: true, compare: false, select: false, open: null, draft: null, page: 0, at: "" });
}

// ------------------------------------------------------------------------------------------------- facts
const physical = (rows) => rows.reduce((n, r) => n + (r.copies || r.book?.count || 1), 0);
export const libraryTotal = (data, books) => data.pending.length + books.reduce((n, b) => n + (b.count || 1), 0);

/** New books with what they are worth, most useful first; keep = useful and not 保護-ed (Maa never protects). */
export function pendingFacts(ctx) {
  const { data, books, wanted, plan } = ctx;
  return ctx.memo("pending", [data, books, wanted, plan], () => pendingNotes(data.pending, books, wanted).map((n) => {
    const value = books.length ? newBookValue(n.book, books, plan.targets, { plan }) : null;
    const higher = wanted.length ? n.notes.filter((x) => x.wanted) : n.notes;
    const hit = n.book.rows.some((r) => wanted.some((w) => nameMatches(w, r.name)));
    const verdict = value?.key || (!books.length ? null : higher.length ? "higher" : wanted.length && !hit ? "none" : "same");
    const useful = Boolean(verdict) && !["same", "none"].includes(verdict);
    return { ...n, value, verdict, useful, keep: useful && n.book.protected === false, up: new Set(n.notes.map((x) => x.name)) };
  }).sort((a, b) => (RANK.indexOf(a.verdict) - RANK.indexOf(b.verdict)) || String(b.book.seen || "").localeCompare(String(a.book.seen || ""))));
}

/** Books whose entries another same-idol book all holds (reviewFacts; never sale advice). */
const coveredFacts = (ctx) => ctx.memo("covered", [ctx.books, ctx.wanted], () => new Map(reviewFacts(ctx.books, ctx.wanted).facts.filter((f) => f.by.length).map((f) => [f.book.fingerprint, f])));

/** Target entries only one unprotected book holds: Map fingerprint -> entry labels. */
export function uniqueFacts(ctx) {
  return ctx.memo("unique", [ctx.books, ctx.target], () => {
    const out = new Map();
    if (ctx.target) for (const a of analyzeInventory(ctx.books, ctx.target)) if (a.protectWarn) out.set(a.unique.fingerprint, [...(out.get(a.unique.fingerprint) || []), a.unit.label]);
    return out;
  });
}

/** Reminders on top of the page: [{key, kind, tone, text, title, status | scan}] (noticeCard rows, closed for the day by app.js). */
export function libraryNotices(ctx) {
  const { data, books } = ctx;
  const fresh = pendingFacts(ctx);
  const keep = fresh.filter((n) => n.keep).length;
  const unread = books.filter((b) => !b.complete).length;
  const unique = uniqueFacts(ctx);
  const names = [...unique.values()].flat();
  const covered = coveredFacts(ctx).size;
  const review = data.scan?.review?.length || 0;
  return [
    fresh.length ? { key: `kh-new-${fresh.map((n) => n.book.fingerprint).join("")}`, kind: "新书", tone: "violet", text: `W.I.N.G. 新获得 ${fresh.length} 本${keep ? `，建议保護 ${keep} 本` : ""}`, status: "new" } : null,
    names.length ? { key: "kh-unique", kind: "未保護", tone: "warn", text: names.length === 1 ? `「${names[0]}」仅 1 本持有` : `${names.length} 项目标条目仅 1 本持有`, title: names.join("、"), status: "unique" } : null,
    review ? { key: "kh-review", kind: "需核对", tone: "warn", text: `${review} 本扫描结果需核对`, status: "review" } : null,
    unread ? { key: "kh-unread", kind: "未读完", tone: "warn", text: `${unread} 本条目未读完`, status: "incomplete" } : null,
    covered ? { key: "kh-covered", kind: "可替代", tone: "sky", text: `${covered} 本的条目均由另一本持有`, status: "covered" } : null,
  ].filter(Boolean);
}

// ------------------------------------------------------------------------------------------------- page
/**
 * ctx (knowhow-panel.js): data, books (scanned + registered), wanted, target, plan, team, effects, sell(strategy), memo, paint(change),
 * save(plan), locate(book), halo {can, is(book), entry(book), set(book)}, scan {line(focusKey), stamp, gate, open()}.
 */
export function libraryPage(ctx) {
  const { data, books, wanted, target } = ctx;
  lib.mode ||= loadLocal(MODE_KEY) === "list" ? "list" : "shelf";
  const all = [...data.pending, ...books];
  const wide = isWide();
  const paint = (patch = {}) => ctx.paint(() => Object.assign(lib, patch));
  const shut = { open: null, draft: null, entry: "", where: false, more: false };
  const pick = (patch) => paint({ page: 0, at: "", ...shut, ...patch });
  const fresh = new Map(pendingFacts(ctx).map((n) => [n.book.fingerprint, n]));
  const isNew = (b) => fresh.has(b.fingerprint);
  const sold = ctx.sell(lib.sell).books;
  const covered = coveredFacts(ctx);
  const unique = uniqueFacts(ctx);
  const best = ctx.memo("best", [books], () => { const out = {}; for (const b of books) for (const r of b.rows) out[r.name] = Math.max(out[r.name] || 0, r.level || 0); return out; });
  const up = (b) => (r) => Boolean(fresh.get(b.fingerprint)?.up.has(r.name));
  const ranked = (b) => { const want = new Set(b.rows.filter((r) => wanted.some((w) => nameMatches(w, r.name))).map((r) => r.name));
    return [...b.rows].sort((x, y) => up(b)(y) - up(b)(x) || want.has(y.name) - want.has(x.name) || (y.level || 0) - (x.level || 0)); };
  const goalOf = (b) => evaluateBook(b, target).progress;
  const recordOf = (row, fp) => (row.book.fingerprint === fp ? row.book : (row.same || []).find((b) => b.fingerprint === fp) || null);

  if (!all.length) {
    const review = data.scan?.review || [];
    return h("div", { class: "lib" }, h("section", { class: "shelf book-empty", dataset: { key: "shelf" } },
      h("div", { class: "empty-books", "aria-hidden": "true" }, ["月岡恋鐘", "三峰結華", "幽谷霧子"].map((n) => bookCover(n))),
      h("b", {}, "尚未读取书库"), ctx.scan.line("kh-empty-scan", { primary: true })),
    review.length ? h("section", { class: "part" }, h("div", { class: "row part-head" }, h("h2", {}, `需核对 ${review.length}`)), reviewList(review)) : null);
  }
  if (lib.compare) {
    return h("div", { class: "lib" }, compareView(all, {
      diff: lib.diff, setDiff: (diff) => paint({ diff }), back: () => paint({ compare: false, select: false }), add: () => paint({ compare: false, select: true, ...shut }), changed: () => paint(),
      show: (b) => { showBook(b.fingerprint); ctx.paint(); }, goal: target?.name || "目标", goalOf: target ? goalOf : null, isGoal: (name) => wanted.some((w) => nameMatches(w, name)),
      place: (b) => { const loc = ctx.locate(b); return isNew(b) ? "未入库" : loc.approx ? "未知" : loc.text; },
      tags: (b) => [b.protected === true ? "保護" : null, b.marked === true ? "マーク" : null, ctx.halo.is(b) ? "Halo 带书" : null, isNew(b) ? "新" : null].filter(Boolean),
    }));
  }

  // ---- list for the current filters
  const base = ctx.memo("rows", [books, wanted, lib.q, lib.sort], () => libraryRows(books, wanted, { query: lib.q, sort: lib.sort }));
  const counts = ctx.memo("counts", [books, wanted, sold], () => statusCounts(libraryRows(books, wanted, {}), sold));
  const countOf = (k) => ({ new: data.pending.length, covered: covered.size, unique: unique.size, review: data.scan?.review?.length || 0 }[k] ?? counts[k] ?? 0);
  if (!wanted.length && ["wanted", "unique"].includes(lib.status)) lib.status = "all";
  const special = { covered: (r) => covered.has(r.book.fingerprint), unique: (r) => unique.has(r.book.fingerprint) }[lib.status];
  const plain = lib.status === "all" && !lib.unit && !lib.picks.length && !lib.q;
  const newRows = data.pending.length && ["all", "new"].includes(lib.status) ? libraryRows([...fresh.values()].map((n) => n.book), wanted, { query: lib.q, sort: "" }) : [];
  let found = lib.status === "new" ? [] : special ? libraryList(base, {}).filter(special) : libraryList(base, { status: lib.status, sell: sold });
  found = [...newRows.map((r) => ({ ...r, copies: 1 })), ...found];
  if (lib.picks.length) found = entryFilter(found, lib.picks, { mode: lib.all ? "all" : "any", minLevel: lib.minLevel });
  found = found.filter(({ book: b }) => (!lib.unit || unitOf(b.idol) === lib.unit) && (!lib.idol || b.idol === lib.idol));
  const active = Number(lib.status !== "all") + Number(Boolean(lib.unit)) + Number(lib.picks.length > 0);

  // ---- groups for the jump strip, pages
  const idolKey = (b) => b.idol || (bookLabel(b).startsWith("283") ? GENERAL_IDOL : "未读取");
  const day = (iso) => (iso ? `${iso.slice(5, 7)}-${iso.slice(8, 10)}` : "更早");
  const groupKey = { eval: (r) => (Number.isInteger(r.book.eval_value) ? `${Math.floor(r.book.eval_value / 100) * 100}` : "未读"), idol: (r) => idolKey(r.book),
    wanted: (r) => `${(r.hits || []).length} 条`, new: (r) => day(r.book.seen) }[lib.sort];
  const map = new Map();
  for (const r of found) { const k = isNew(r.book) ? NEW_GROUP : groupKey(r); if (!map.has(k)) map.set(k, []); map.get(k).push(r); }
  const groups = [...map].map(([key, rows]) => ({ key, rows }));
  if (lib.sort === "idol") {
    const order = IDOL_UNITS.flatMap(([, l]) => l);
    const rank = (k) => (k === NEW_GROUP ? -1 : order.includes(k) ? order.indexOf(k) : 99);
    groups.sort((a, b) => rank(a.key) - rank(b.key));
  }
  let at = 0;
  for (const g of groups) { g.at = at; at += g.rows.length; }
  const order = groups.flatMap((g) => g.rows);
  const per = booksPerPage(lib.mode, wide, globalThis.innerHeight || 788);
  if (lib.per && lib.per !== per) lib.page = Math.floor((lib.page * lib.per) / per);   // 书架 / 列表, window size: same first book
  lib.per = per;
  const pages = Math.max(1, Math.ceil(order.length / per));
  if (lib.seek) {
    const i = order.findIndex((r) => recordOf(r, lib.seek));
    if (i >= 0) lib.page = Math.floor(i / per);
    lib.seek = "";
  }
  lib.page = Math.min(lib.page, pages - 1);
  const shown = order.slice(lib.page * per, (lib.page + 1) * per);
  const rows = lib.mode === "list";
  // the shelf always shows one book's entries, so the page keeps its length while books are picked
  if (lib.open === null && (!rows || wide) && !lib.select && lib.status !== "review") lib.open = shown[0]?.book.fingerprint ?? null;
  const nowRow = lib.open ? order.find((r) => recordOf(r, lib.open)) : null;
  const now = nowRow ? recordOf(nowRow, lib.open) : null;

  const pickBook = (b) => {
    if (!togglePick(b, all)) { toast(`最多对比 ${COMPARE_MAX} 本`, "neutral", { action: { label: "查看对比", onclick: () => paint({ compare: true, select: false }) } }); return; }
    paint();
  };
  const openBook = (b, on) => (lib.select ? pickBook(b) : paint({ ...shut, open: on ? (rows && !wide ? "" : b.fingerprint) : b.fingerprint }));

  // ---- shelf and list
  function tile({ book: b, copies }) {
    const on = lib.select ? isPicked(b) : b === nowRow?.book;
    return h("button", { type: "button", class: `vol${on ? " is-on" : ""}${lib.select ? " is-select" : ""}`, "aria-pressed": String(on), title: b.title || bookLabel(b), "aria-label": `${bookLabel(b)} ${b.eval_value ?? ""}`.trim(),
      dataset: { key: b.fingerprint, focusKey: `kh-row-${b.fingerprint}` }, onclick: () => openBook(b, on) },
    bookCover(coverIdol(b)), lib.select ? h("span", { class: "vol-pick" }, on ? glyph("check", { size: 12 }) : null)
      : isNew(b) ? h("span", { class: "vol-flag" }, "新") : !b.complete ? h("span", { class: "vol-flag is-warn", title: "未读完" }, "缺") : copies > 1 ? h("span", { class: "vol-flag is-many num" }, `×${copies}`) : null,
    b.protected ? h("span", { class: "vol-lock", title: "保護" }, line("shield", { size: 16 })) : null,
    h("span", { class: "vol-value num" }, Number.isInteger(b.eval_value) ? String(b.eval_value) : "—"));
  }
  const tagsOf = (b, copies) => [copies > 1 ? h("span", { class: "dim num" }, `×${copies}`) : null, isNew(b) ? flag("新", "new") : !b.complete ? flag("未读完", "warn") : null,
    b.protected ? flag("保護", "ok") : null, b.marked ? flag("マーク") : null, b.replaces ? flag("已编辑", "sky") : b.source === "user" ? flag("登记", "sky") : null,
    ctx.mainFp === b.fingerprint ? flag("主书", "violet") : null, ctx.halo.is(b) ? flag("Halo 带书", "violet") : null, lib.status === "sell" && sold.has(b.fingerprint) ? flag("推荐卖出") : null];
  function listRow(row) {
    const { book: b, copies } = row;
    const on = !lib.select && row === nowRow;
    const inline = on && !wide;
    const top = ranked(b).slice(0, 2);
    return h("li", { dataset: { key: `l-${b.fingerprint}` } },
      h("button", { type: "button", class: `book-row${on ? " is-on" : ""}`, "aria-expanded": lib.select ? null : String(on), "aria-pressed": lib.select ? String(isPicked(b)) : null, dataset: { focusKey: `kh-row-${b.fingerprint}` }, onclick: () => openBook(b, on) },
        lib.select ? h("span", { class: `vol-pick is-row${isPicked(b) ? " on" : ""}` }, isPicked(b) ? glyph("check", { size: 12 }) : null) : null,
        bookCover(coverIdol(b)), h("span", { class: "book-main" }, h("span", { class: "row" }, h("b", { lang: "ja" }, bookLabel(b)), tagsOf(b, copies)),
          inline ? null : h("span", { class: "book-entries" }, top.length ? top.map((r) => entryTag(r, { up: up(b)(r) })) : h("span", { class: "dim" }, "条目待读取"))),
        h("span", { class: "num book-val" }, Number.isInteger(b.eval_value) ? String(b.eval_value) : "—")),
      inline ? detail(now, row, true) : null);
  }

  // ---- one book
  function notesOf(b, row) {
    const out = [];
    const note = fresh.get(b.fingerprint);
    if (note?.verdict) {
      out.push([flag(VERDICT[note.verdict], note.useful ? "ok" : ""), h("span", {}, note.value?.text || (note.useful ? `${note.up.size} 条高于书库现有` : "")), note.keep ? h("span", { class: "tag warn push" }, "建议保護") : null]);
    }
    if (sold.has(b.fingerprint)) out.push([flag("推荐卖出"), h("span", {}, sold.get(b.fingerprint).text)]);
    if (unique.has(b.fingerprint)) out.push([flag("唯一", "warn"), h("span", {}, `仅此本持有「${unique.get(b.fingerprint).join("、")}」，未保護`)]);
    const by = covered.get(b.fingerprint);
    if (by) out.push([flag("可替代"), h("span", {}, "条目均由同偶像另一本持有 ", h("b", { class: "num" }, String(by.by[0].eval_value ?? "—"))), symBtn("next", "push", "并排对比", "kh-note-covered", () => { setPicks([b.fingerprint, by.by[0].fingerprint]); paint({ compare: true }); })]);
    const group = copyRecords(row);
    if (group.records.length > 1) {
      out.push([flag("条目相同"), h("span", { class: "num" }, `${group.copies} 本`), symBtn("next", "push", "并排对比", "kh-note-copies", () => { setPicks(group.records.map((r) => r.book.fingerprint)); paint({ compare: true }); })]);
    }
    if (!b.complete) {
      out.push([flag("未读完", "warn"), h("span", { class: "num" }, Number.isInteger(b.knowhow_count) ? `已读 ${b.rows.length}/${b.knowhow_count} 条` : `已读 ${b.rows.length} 条`),
        ctx.scan.gate.running ? null : symBtn("refresh", "push", "重新读取", `kh-reread-${b.fingerprint}`, () => ctx.scan.open("scan"), { disabled: !ctx.scan.gate.ready, title: ctx.scan.gate.ready ? null : ctx.scan.gate.title })]);
    }
    const hist = bookHistory(ctx.plan, b.fingerprint);
    if (hist.made.length || hist.used.length) {
      out.push([flag("S.T.E.P."), h("span", {}, [hist.parents.length ? `由 ${hist.parents.map((fp) => bookLabel(ctx.byFp.get(fp))).join("、")} 合成` : null, hist.used.length ? `已带入 ${hist.used.length} 次` : null].filter(Boolean).join("，"))]);
    }
    return out.map((x) => h("div", { class: "row book-note" }, x));
  }
  /** 一覧 in the game: 評価値 order, 5×3 per page. */
  function place(b) {
    const loc = ctx.locate(b);
    const first = loc.first;
    const last = loc.last || first;
    const idx = (c) => (c.page - first.page) * PER_PAGE + (c.row - 1) * COLS + c.col - 1;
    const text = (t) => t.replace(/评价值/g, "評価値");
    return h("div", { class: "book-place", dataset: { key: "place" } },
      first ? h("span", { class: "place-grid", "aria-hidden": "true" }, Array.from({ length: PER_PAGE }, (_, i) => h("i", { class: i >= idx(first) && i <= idx(last) ? "on" : null }))) : null,
      h("div", {}, h("b", { class: "num" }, text(loc.text)), h("span", { class: "dim" }, "一覧 · ノウハウ評価値順 ▼"), (loc.notes || []).map((t) => h("span", { class: "dim" }, text(t)))),
      symBtn("copy", "push", "复制查找方式", `kh-copy-${b.fingerprint}`, async () => toast(await copyText(searchRecipe(b, loc, [])) ? "已复制查找方式" : "无法写入剪贴板")));
  }
  function entryNote(b) {
    const r = b.rows.find((x) => x.name === lib.entry);
    if (!r) return null;
    const own = books.filter((x) => x.rows.some((y) => y.name === r.name)).reduce((n, x) => n + (x.count || 1), 0);
    const effect = r.effect || effectFor(ctx.effects, { name: r.name, match: "exact" });
    const src = sourceText(r.name);
    return h("div", { class: "book-note entry-note", dataset: { key: "entry" } }, h("div", { class: "row" }, h("b", { lang: "ja" }, r.name),
      h("span", { class: "dim num push" }, own ? `书库 ${own} 本 · 最高 Lv${best[r.name] || r.level || "?"}` : "书库没有")),
    effect ? h("span", { lang: "ja" }, effect) : null, src ? h("span", { class: "dim" }, `来源 ${src}`) : null);
  }
  function detail(b, row, inline = false) {
    if (!b) return null;
    if (lib.draft) return h("section", { class: "vol-info", dataset: { key: "info" } }, editor(b));
    const list = ranked(b);
    const p = target ? goalOf(b) : null;
    const on = isPicked(b);
    const halo = ctx.halo.entry(b);
    const editable = !b.complete || b.replaces;
    const many = wide ? b.rows.length : MANY;                 // the wide panel has room for every entry and the place in the game
    const where = wide ? !isNew(b) : lib.where;
    const full = wide && b.rows.length <= MANY;               // few entries: one per line with its effect
    const says = (r) => (full ? r.effect || effectFor(ctx.effects, { name: r.name, match: "exact" }) : null);
    return h("section", { class: "vol-info", dataset: { key: "info" }, "aria-label": bookLabel(b) },
      h("div", { class: "row" }, wide ? bookCover(coverIdol(b)) : null, inline ? null : [h("b", { lang: "ja" }, bookLabel(b)), tagsOf(b, row.copies)], p?.done ? h("span", { class: "tag violet num", title: target.name }, `目标 ${p.done}/${p.total}`) : null,
        bookUsability(b, ctx.team) === "blocked" ? h("span", { class: "tag warn", title: "与编队偶像同名，不可带入" }, "编队内") : null,
        h("span", { class: `dim num${inline ? "" : " push"}`, title: "Vo/Da/Vi/Me" }, statText(b))),
      b.title && b.title !== b.idol ? h("p", { class: "dim book-title cut", lang: "ja", title: b.title }, b.title) : null,
      notesOf(b, row),
      b.rows.length ? h("div", { class: `all${full ? " is-full" : ""}` }, (lib.more ? list : list.slice(0, many)).map((r) => h("button", { type: "button", class: `entry-btn${lib.entry === r.name ? " is-on" : ""}`, "aria-expanded": String(lib.entry === r.name),
        dataset: { focusKey: `kh-entry-${r.name}` }, onclick: () => paint({ entry: lib.entry === r.name ? "" : r.name }) }, entryTag(r, { up: up(b)(r) }), says(r) ? h("small", { class: "dim", lang: "ja" }, says(r)) : null))) : null,
      entryNote(b), where ? place(b) : null,
      h("div", { class: "row book-acts" },
        btn(`btn-small${on ? " is-on" : ""}`, on ? "移出对比" : "加入对比", `kh-cmp-${b.fingerprint}`, () => pickBook(b), { pressed: on }),
        isNew(b) || wide ? null : btn(`btn-small${lib.where ? " is-on" : ""}`, "游戏内位置", `kh-where-${b.fingerprint}`, () => paint({ where: !lib.where }), { expanded: lib.where }),
        isNew(b) || !ctx.halo.can || ctx.halo.is(b) ? null : btn("btn-small", "用于 Halo", `kh-halo-book-${b.fingerprint}`, () => ctx.halo.set(b), { disabled: !halo, title: halo ? "Halo 的带书来源为「ノウハウ页指定」时使用" : ctx.halo.why(b) }),
        target && !isNew(b) && ctx.mainFp !== b.fingerprint ? btn("btn-small", "设为主书", `kh-main-${b.fingerprint}`, () => ctx.save(setMain(ctx.plan, target.id, b.fingerprint)), { title: "合书时最后一次带入" }) : null,
        target && ctx.mainFp === b.fingerprint ? btn("btn-small", "取消主书", `kh-main-${b.fingerprint}`, () => ctx.save(setMain(ctx.plan, target.id, null))) : null,
        list.length > many ? btn("btn-small btn-text", lib.more ? "收起" : `+${list.length - MANY}`, `kh-more-${b.fingerprint}`, () => paint({ more: !lib.more })) : null,
        isNew(b) || !editable ? null : symBtn("pencil", "push", "编辑", `kh-edit-${b.fingerprint}`, () => paint({ draft: { fp: b.fingerprint, idol: b.idol || "", rows: b.rows.map((r) => ({ name: r.name, level: r.level })), pick: null } })),
        b.source === "user" && !b.replaces ? symBtn("trash", "push", "删除登记", `kh-del-user-${b.fingerprint}`, () => {
          const before = ctx.plan;
          ctx.save(removeUserBook(ctx.plan, b.fingerprint), () => Object.assign(lib, shut));
          toast(`已删除登记的「${bookLabel(b)}」`, "neutral", { action: { label: "撤销", onclick: () => ctx.save(before) } });
        }) : null));
  }
  /** 手动编辑 of an unfinished record (knowhow-plan.js editBook: stands in until a scan reads the book in full). */
  function editor(b) {
    const d = lib.draft;
    const kinds = ctx.memo("catalog", [books], () => entryCatalog(books));
    const names = new Set(kinds.flatMap((g) => g.entries.map((e) => e.name)));
    const set = (patch) => paint({ draft: { ...d, ...patch } });
    const open = (i) => { Object.assign(catalogState, { query: "", more: false }); set({ pick: d.pick === i ? null : i }); };
    const save = () => {
      const res = checkEdit(d, names);
      if (res.errors.length) { toast(res.errors[0], "neutral"); return; }
      const before = ctx.plan;
      const next = editBook(ctx.plan, b, { idol: d.idol === GENERAL_IDOL ? null : d.idol || null, rows: res.rows });
      ctx.save(next, () => Object.assign(lib, shut, { open: next.userBooks[next.userBooks.length - 1]?.fingerprint ?? null }));
      toast("已保存", "neutral", { action: { label: "撤销", onclick: () => ctx.save(before) } });
    };
    return h("div", { class: "goal-edit book-edit", dataset: { key: "book-edit" } },
      h("button", { type: "button", class: "row edit-idol", "aria-expanded": String(d.pick === "idol"), dataset: { focusKey: "kh-edit-idol" }, onclick: () => open("idol") }, h("span", { class: "dim" }, "名义"), h("b", { lang: "ja" }, d.idol || "未选择"), glyph("chevron", { size: 16 })),
      d.pick === "idol" ? h("div", {}, keyed(idolPick(d.idol, d.unit || unitOf(d.idol) || IDOL_UNITS[0][0], (unit) => set({ unit }), (idol) => set({ idol, pick: null }), "kh-edit-idol"), "kh-edit-unit"),
        h("div", { class: "chip-row" }, pill(d.idol === GENERAL_IDOL, GENERAL_IDOL, "kh-edit-general", () => set({ idol: GENERAL_IDOL, pick: null })))) : null,
      h("ul", { class: "edit-rows" }, d.rows.map((r, i) => h("li", {}, h("div", { class: "row" },
        h("button", { type: "button", class: `gain k-${r.name ? "ot" : "none"}${r.name && !names.has(r.name) ? " is-bad" : ""}`, "aria-expanded": String(d.pick === i), dataset: { focusKey: `kh-edit-row-${i}` }, onclick: () => open(i) }, h("span", { lang: "ja" }, r.name || "选择条目")),
        seg(`${r.name || "条目"} Lv`, LEVELS.map((n) => [n, String(n)]), r.level, (level) => set({ rows: d.rows.map((x, j) => (j === i ? { ...x, level } : x)) }), `kh-edit-lv-${i}`, "uses lvs"),
        h("button", { type: "button", class: "icon-btn row-x", "aria-label": `删除 ${r.name || "这一行"}`, dataset: { focusKey: `kh-edit-del-${i}` }, onclick: () => set({ rows: d.rows.filter((_, j) => j !== i), pick: null }) }, cross())),
      d.pick === i ? entryPicker(catalogState, kinds, { key: "kh-edit-e", isOn: (n) => n === r.name, pick: (name) => set({ rows: d.rows.map((x, j) => (j === i ? { name, level: x.level || 1 } : x)), pick: null }) }) : null))),
      h("div", { class: "row" }, d.rows.length < 21 ? symBtn("plus", "", "添加条目", "kh-edit-add", () => { Object.assign(catalogState, { query: "", more: false }); set({ rows: [...d.rows, { name: "", level: null }], pick: d.rows.length }); }) : null,
        b.replaces ? symBtn("undo", "", "恢复扫描结果", "kh-edit-undo", () => ctx.save(removeUserBook(ctx.plan, b.fingerprint), () => Object.assign(lib, shut, { open: b.replaces }))) : null,
        btn("btn-small push", "取消", "kh-edit-cancel", () => paint({ draft: null })), btn("btn-small btn-primary", "保存", "kh-edit-save", save)));
  }

  // ---- toolbar pieces
  const total = physical(found);
  function heading() {
    if (ctx.scan.gate.running) return ctx.scan.line("knowhow-scan");
    const views = [["shelf", "书架", () => tiles()], ["list", "列表", () => line("list", { size: 16 })]];
    return h("div", { class: "row" }, h("h2", {}, lib.select ? "选择书本" : plain ? "全部" : "筛选结果"), h("span", { class: "dim num", dataset: { count: String(total) } }, String(total)),
      h("span", { class: "dim num push", title: ctx.scan.stampTitle }, ctx.scan.stamp), ctx.scan.line("knowhow-scan"),
      h("div", { class: "segmented views", role: "group", "aria-label": "视图" }, views.map(([k, text, art]) => h("button", { type: "button", class: `segment${lib.mode === k ? " is-selected" : ""}`, title: text, "aria-label": text, "aria-pressed": String(lib.mode === k), dataset: { focusKey: `kh-view-${k}` },
        onclick: () => { if (lib.mode === k) return; saveLocal(MODE_KEY, k); paint({ ...shut, mode: k }); } }, art()))));
  }
  function turn(page, key = "", open = null) {
    const to = Math.max(0, Math.min(pages - 1, page));
    const dir = Math.sign(to - lib.page);
    const root = paint({ ...shut, page: to, at: key, open });
    if (dir) play(root?.querySelector(".leaf"), [{ opacity: 0, transform: `translateX(${dir * 22}px)` }, { opacity: 1, transform: "none" }], { duration: 220 });
  }
  function jumpBar() {
    const jump = (key) => { const g = groups.find((x) => x.key === key); if (g) turn(Math.floor(g.at / per), key, rows && !wide ? null : g.rows[0].book.fingerprint); };
    const here = lib.at && groups.some((g) => g.key === lib.at) ? lib.at : [...groups].reverse().find((g) => g.at <= lib.page * per)?.key;
    const byIdol = lib.sort === "idol";
    const unit = byIdol ? unitOf(here) : "";
    const list = !byIdol ? groups : unit ? groups.filter((g) => unitIdols(unit).includes(g.key)) : groups.filter((g) => !unitOf(g.key));
    const sorts = SORTS.filter(([k]) => (k !== "wanted" || wanted.length) && (k !== "new" || books.some((b) => b.seen)));
    const sort = h("select", { class: "select select-compact", "aria-label": "排序", dataset: { focusKey: "kh-lib-sort" }, onchange: () => pick({ sort: sort.value }) }, sorts.map(([k, t]) => h("option", { value: k, selected: lib.sort === k || null }, t)));
    const box = h("div", { class: "jump-list", role: "group", "aria-label": "跳转", dataset: { scrollKey: "kh-jump" } }, list.map((g) => h("button", { type: "button", class: `chip${g.key === here ? " is-on" : ""}`, "aria-pressed": String(g.key === here), dataset: { focusKey: `kh-jump-${g.key}` }, onclick: () => jump(g.key) },
      h("span", { lang: byIdol ? "ja" : null, class: "num" }, g.key), h("span", { class: "chip-count num" }, String(physical(g.rows))))));
    queueMicrotask(() => { const b = box.querySelector?.(".is-on"); if (b) box.scrollLeft = b.offsetLeft - box.clientWidth / 2 + b.offsetWidth / 2; });
    return h("div", { class: "jump", dataset: { key: "jump" } },
      byIdol ? keyed(unitBar(unit, (u) => { const first = groups.find((g) => unitIdols(u).includes(g.key)); if (first) jump(first.key); }), "kh-jump-unit") : null,
      h("div", { class: "row" }, h("span", { class: "select-wrap" }, sort), box));
  }
  function filters() {
    const status = STATUS.filter(([k]) => k === "all" || k === lib.status || countOf(k) > 0 && (k !== "wanted" || wanted.length));
    const members = lib.unit ? unitIdols(lib.unit) : null;
    const kinds = lib.cat ? ctx.memo("catalog", [books], () => entryCatalog(books)) : null;
    const row = (label, kids) => h("div", { class: "filter-row" }, h("span", { class: "dim" }, label), h("div", { class: "chip-row" }, kids));
    const toggle = (name) => pick({ picks: lib.picks.includes(name) ? lib.picks.filter((n) => n !== name) : [...lib.picks, name] });
    return h("div", { class: "filters", dataset: { key: "filters" } },
      keyed(unitBar(lib.unit, (unit) => pick({ unit, idol: "" }), true), "kh-f-unit"),
      members ? h("div", { class: "idol-filter" }, idolGrid(members, (n) => ({ on: n === lib.idol }), (n) => pick({ idol: lib.idol === n ? "" : n }), "kh-f-idol")) : null,
      row("状态", status.map(([k, t]) => pill(lib.status === k, t, `kh-st-${k}`, () => pick({ status: k }), { count: k === "all" ? counts.all + data.pending.length : countOf(k) }))),
      lib.status === "sell" ? row("规则", [seg("卖出规则", SELL_STRATEGIES.map((k) => [k, SELL_TEXT[k]]), lib.sell, (sell) => pick({ sell }), "kh-sell"), ctx.sell(lib.sell).countsOk ? null : h("span", { class: "dim" }, "书库未读全")]) : null,
      row("条目", [...lib.picks.map((n) => h("button", { type: "button", class: "chip is-on pick-chip", title: `移除 ${n}`, "aria-label": `移除 ${n}`, dataset: { focusKey: `kh-f-pick-${n}` }, onclick: () => toggle(n) }, h("span", { lang: "ja" }, n), cross())),
        pill(lib.cat, lib.cat ? "收起" : lib.picks.length ? "添加" : "选择条目", "kh-f-cat", () => paint({ cat: !lib.cat }))]),
      lib.picks.length ? h("div", { class: "row entry-rule" }, lib.picks.length > 1 ? seg("匹配方式", [[true, "全部含有"], [false, "任一含有"]], lib.all, (v) => pick({ all: v }), "kh-f-all") : null,
        h("span", { class: "dim push" }, "最低 Lv"), seg("最低 Lv", LEVELS.map((n) => [n, String(n)]), lib.minLevel, (minLevel) => pick({ minLevel }), "kh-f-lv")) : null,
      kinds ? entryPicker(catalogState, kinds, { key: "kh-f-e", isOn: (n) => lib.picks.includes(n), pick: toggle }) : null,
      active ? h("div", { class: "row" }, symBtn("close", "push", "清除筛选", "kh-f-clear", () => pick({ ...CLEAR, q: lib.q }))) : null);
  }

  const search = h("input", { type: "search", class: "input", placeholder: "偶像或条目，如 Lv5 思い出", "aria-label": "搜索书库", value: lib.q, dataset: { focusKey: "kh-lib-search" } });
  const typed = () => { if (search.value !== lib.q) pick({ q: search.value }); };
  search.addEventListener("input", (e) => { if (!e.isComposing) typed(); });   // an input method composes in place; its result arrives with compositionend
  search.addEventListener("compositionend", typed);
  const chosen = pickedCount(all);
  const picker = () => pickBar(all, { changed: () => paint(), open: () => paint({ compare: true, select: false }), cancel: () => paint({ select: false }), full: wide });
  const review = lib.status === "review";
  return h("div", { class: `lib library${lib.select ? " is-picking" : ""}` },
    h("div", { class: "bar" }, review ? null : h("div", { class: "search-wrap" }, line("search", { size: 16 }), search),
      h("button", { type: "button", class: `btn filter-btn${lib.filter || active ? " is-on" : ""}`, "aria-expanded": String(lib.filter), dataset: { focusKey: "kh-filter" }, onclick: () => paint({ filter: !lib.filter }) }, "筛选", active ? h("b", { class: "num" }, String(active)) : null),
      h("button", { type: "button", class: `btn filter-btn${lib.select || chosen ? " is-on" : ""}`, "aria-pressed": String(lib.select), dataset: { focusKey: "kh-compare" },
        onclick: () => (lib.select ? paint({ select: false }) : chosen > 1 ? paint({ compare: true }) : paint({ ...shut, select: true, status: review ? "all" : lib.status })) }, "对比", chosen ? h("b", { class: "num" }, String(chosen)) : null)),
    lib.filter ? filters() : null,
    review ? h("section", { class: "part", dataset: { key: "shelf" } }, h("div", { class: "row part-head" }, h("h2", {}, "需核对"), h("span", { class: "dim num" }, String(countOf("review")))), reviewList(data.scan?.review || []))
      : h("div", { class: "lib-main" }, h("section", { class: "shelf is-flat", dataset: { key: "shelf" } }, heading(), ctx.scan.note,
        found.length ? jumpBar() : null,
        !found.length ? h("p", { class: "none dim" }, "没有符合条件的书") : rows ? h("ul", { class: "book-list leaf", "aria-label": "书库" }, shown.map(listRow)) : h("div", { class: "vols leaf", role: "group", "aria-label": "书库" }, shown.map(tile)),
        keyed(pager(lib.page, pages, (to, keep) => { turn(to); if (keep) document.querySelector(".knowhow-panel .page-bar")?.focus(); }), "kh-page")),
      now && !lib.select && (!rows || wide) ? detail(now, nowRow) : null, lib.select && wide ? picker() : null),
    lib.select && !wide ? picker() : null);
}

/** Records the scan could not settle: where they were and why (no book is made from them). */
export function reviewList(entries) {
  if (!entries.length) return h("p", { class: "none dim" }, "没有需核对的记录");
  return h("ul", { class: "review-list", "aria-label": "需核对" }, entries.map((entry) => {
    const reason = reasonText(entry.reason);
    const facts = [`扫描时第 ${entry.grid_index + 1} 格${entry.sort ? `（${entry.sort}）` : ""}`, entry.cover_name ? `封面读到「${entry.cover_name}」` : null, entry.eval_value === null ? null : `評価値 ${entry.eval_value}`,
      entry.knowhow_count === null ? null : `${entry.knowhow_count} 条词条`, reason && reason !== entry.reason ? reason : "详情未读完"];
    return h("li", {}, h("b", { lang: entry.title ? "ja" : null }, entry.title || "书名未读到"), h("span", { class: "dim" }, facts.filter(Boolean).join(" · ")));
  }));
}

/** 书架 view mark: four squares. */
function tiles() {
  const NS = "http://www.w3.org/2000/svg";
  const make = (tag, attrs) => { const el = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v)); return el; };
  const svg = make("svg", { viewBox: "0 0 16 16", width: 16, height: 16, "aria-hidden": "true" });
  for (const [x, y] of [[2.5, 2.5], [9, 2.5], [2.5, 9], [9, 9]]) svg.append(make("rect", { x, y, width: 4.5, height: 4.5, rx: 1.2 }));
  return svg;
}
