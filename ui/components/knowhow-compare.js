// 书本对比: 2–6 books side by side (picked in 书库, or the records behind one 条目相同 row). The pick is kept on this device.
// The table is knowhow-views.js compareModel plus the active Target's progress and each book's place in 一覧.
import { h, symBtn, glyph } from "./dom.js";
import { loadLocal, saveLocal } from "./bridge.js";
import { compareModel, knowhowKind } from "./knowhow-views.js";
import { bookLabel, btn, coverIdol, entryTag, flag, pill } from "./knowhow-ui.js";
import { bookCover } from "./idol-art.js";
import { cross } from "./notice-card.js";

const COMPARE_KEY = "sc-ui-knowhow-compare";
export const COMPARE_MAX = 6;
let picks = null;

function list() {
  if (!picks) {
    const saved = loadLocal(COMPARE_KEY);
    picks = (Array.isArray(saved) ? saved : []).filter((fp) => typeof fp === "string").slice(0, COMPARE_MAX);
  }
  return picks;
}
export const pickedCount = (books) => pickedBooks(books).length;
export const isPicked = (book) => list().includes(book.fingerprint);
export function pickedBooks(books) {
  const byFp = new Map(books.map((b) => [b.fingerprint, b]));
  return list().map((fp) => byFp.get(fp)).filter(Boolean);
}
export function setPicks(fingerprints) {
  picks = [...new Set(fingerprints)].slice(0, COMPARE_MAX);
  saveLocal(COMPARE_KEY, picks);
}
/** Add or remove one book; false when the list is full. `books` = the library, so picks of books that left it make room. */
export function togglePick(book, books) {
  const now = pickedBooks(books).map((b) => b.fingerprint);
  if (now.includes(book.fingerprint)) setPicks(now.filter((fp) => fp !== book.fingerprint));
  else if (now.length < COMPARE_MAX) setPicks([...now, book.fingerprint]);
  else return false;
  return true;
}

/** While picking: the chosen books and 「对比」, at the bottom of the page. */
export function pickBar(books, { open, changed, cancel, full = false }) {
  const chosen = pickedBooks(books);
  if (full) {   // wide window: the picked books with their entries beside the shelf
    return h("section", { class: "pick-panel", "aria-label": "对比的书", dataset: { key: "pick-bar" } },
      h("div", { class: "row" }, h("h2", {}, "已选"), h("span", { class: "dim num" }, `${chosen.length}/${COMPARE_MAX}`),
        symBtn("close", "push", "取消", "kh-pick-cancel", () => { setPicks([]); cancel(); }),
        btn("btn-small btn-primary", "对比", "kh-pick-open", open, { disabled: chosen.length < 2 })),
      h("ul", { class: "book-list" }, chosen.map((b) => h("li", { dataset: { key: `pick-${b.fingerprint}` } }, h("div", { class: "book-row" }, bookCover(coverIdol(b)),
        h("span", { class: "book-main" }, h("span", { class: "row" }, h("b", { lang: "ja" }, bookLabel(b)), h("span", { class: "dim num push" }, Number.isInteger(b.eval_value) ? String(b.eval_value) : "—")),
          h("span", { class: "book-entries" }, b.rows.slice(0, 6).map((r) => entryTag(r)))),
        h("button", { type: "button", class: "icon-btn row-x", title: `移出 ${bookLabel(b)}`, "aria-label": `移出 ${bookLabel(b)}`, dataset: { focusKey: `kh-pick-${b.fingerprint}` }, onclick: () => { togglePick(b, books); changed(); } }, cross()))))));
  }
  return h("div", { class: "pick-bar", role: "group", "aria-label": "对比的书", dataset: { key: "pick-bar" } },
    h("div", { class: "pick-books" }, Array.from({ length: COMPARE_MAX }, (_, i) => {
      const b = chosen[i];
      return b ? h("button", { type: "button", class: "pick-book", title: `移出 ${bookLabel(b)}`, "aria-label": `移出 ${bookLabel(b)}`, dataset: { focusKey: `kh-pick-${b.fingerprint}` },
        onclick: () => { togglePick(b, books); changed(); } }, bookCover(coverIdol(b)), h("span", { class: "pick-x" }, cross())) : h("span", { class: "pick-slot" });
    })),
    symBtn("close", "push", "取消", "kh-pick-cancel", () => { setPicks([]); cancel(); }),
    btn("btn-small btn-primary", "对比", "kh-pick-open", open, { disabled: chosen.length < 2 }));
}

/** goalOf(book) = {done, total} for the active Target (null without one); place(book) = its 一覧 position text. */
export function compareView(books, { diff, setDiff, back, add, changed, show, goal, goalOf, isGoal, place, tags }) {
  const chosen = pickedBooks(books);
  const model = compareModel(chosen);
  const pad = chosen.length < 4;
  const span = String(chosen.length + (pad ? 2 : 1));
  const cell = (r, i, has = true, lv = false) => {
    const v = r.values[i];
    const top = !r.same && r.best !== null && v === r.best && (!lv || r.has.filter(Boolean).length > 1);
    return h("td", { class: `num${top ? " is-best" : ""}${has ? "" : " is-none"}` }, !has ? "—" : v === null || v === undefined ? "?" : lv ? `Lv${v}` : String(v));
  };
  const row = (name, cells, cls = "") => h("tr", { class: cls || null }, h("th", { scope: "row" }, name), cells, pad ? h("td", { class: "cmp-pad" }) : null);
  const stats = model.stats.filter((r) => !diff || !r.same);
  const entries = model.entries.filter((r) => !diff || !(r.same && r.shared));
  const goals = goalOf ? chosen.map(goalOf) : [];
  const best = Math.max(0, ...goals.map((g) => g.done));
  const goalSame = new Set(goals.map((g) => g.done)).size < 2;
  const facts = chosen.map((b) => tags(b));
  const table = chosen.length ? h("table", { class: `cmp n-${chosen.length}` },
    h("thead", {}, h("tr", {}, h("td", {}), chosen.map((b) => h("th", { scope: "col" },
      h("button", { type: "button", class: "cmp-book", title: b.title || bookLabel(b), dataset: { focusKey: `kh-cmp-book-${b.fingerprint}` }, onclick: () => show(b) }, bookCover(coverIdol(b)), h("span", { lang: "ja" }, bookLabel(b))),
      h("button", { type: "button", class: "cmp-x", "aria-label": `移出 ${bookLabel(b)}`, dataset: { focusKey: `kh-cmp-x-${b.fingerprint}` }, onclick: () => { togglePick(b, books); changed(); } }, cross()))),
    pad ? h("td", { class: "cmp-pad" }) : null)),
    h("tbody", {},
      goals.length && !(diff && goalSame) ? row(h("span", { class: "cut", title: goal }, goal), goals.map((g) => h("td", { class: `num${!goalSame && g.done === best ? " is-best" : ""}` }, String(g.done), h("small", {}, `/${g.total}`))), "is-goal") : null,
      stats.map((r) => row(r.label, chosen.map((_, i) => cell(r, i)), r.same ? "is-same" : "")),
      facts.some((f) => f.length) ? row("状态", facts.map((f) => h("td", { class: "cmp-tags" }, f.map((t) => flag(t, t === "保護" ? "ok" : ""))))) : null,
      row("一覧位置", chosen.map((b) => h("td", { class: "cmp-place" }, h("small", {}, place(b)))))),
    [["目标条目", entries.filter((r) => isGoal(r.label))], ["其他条目", entries.filter((r) => !isGoal(r.label))]].filter(([, rows]) => rows.length).map(([name, rows]) =>
      h("tbody", {}, h("tr", { class: "cmp-head" }, h("th", { scope: "rowgroup", colspan: span }, name, h("small", { class: "num" }, String(rows.length)))),
        rows.map((r) => row(h("span", { class: `entry k-${knowhowKind(r.label)}`, title: r.label }, h("span", { lang: "ja" }, r.label)), chosen.map((_, i) => cell(r, i, r.has[i], true)), r.same && r.shared ? "is-same" : ""))))) : null;
  return h("section", { class: "compare", dataset: { key: "compare" } },
    h("div", { class: "row" }, h("button", { type: "button", class: "btn btn-small btn-text cmp-back", dataset: { focusKey: "kh-cmp-back" }, onclick: back }, glyph("back", { size: 14 }), "书库"),
      h("h2", {}, "书本对比"), h("span", { class: "dim num" }, `${chosen.length}/${COMPARE_MAX}`),
      h("span", { class: "row push" }, chosen.length > 1 ? pill(diff, "只看不同", "kh-cmp-diff", () => setDiff(!diff)) : null, btn("btn-small", "选书", "kh-cmp-add", add, { disabled: chosen.length >= COMPARE_MAX }))),
    table || h("p", { class: "none dim" }, "未选择书本"),
    chosen.length > 1 && !stats.length && !entries.length ? h("p", { class: "none dim" }, "数值与条目完全一致") : null);
}
