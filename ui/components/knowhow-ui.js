// Small DOM helpers shared by the ノウハウ pages (knowhow-panel / -library / -compare / -goals / -bring / -workflow).
// Every button carries a focusKey: the panel rebuilds its content on each change and puts the focus back by it.
import { h, icon as line } from "./dom.js";
import { IDOL_UNITS, nameMatches, normalizeName } from "./knowhow-data.js";
import { entryGroup, ENTRY_GROUPS, isGeneralBook, knowhowKind } from "./knowhow-views.js";
import { face, unitBar } from "./idol-art.js";
import SOURCES from "./knowhow-sources.js";

export const LEVELS = [1, 2, 3, 4, 5, 6];
const SHOW = 16;   // entries listed before 「其余 N 条」

export function bookLabel(book) {
  return book?.idol || (isGeneralBook(book) ? "283プロ（通用）" : book?.title || (book?.source === "user" ? "登记的书" : "名义未读取"));
}

/** Idol on the cover: 283プロ for the general book, else the book's own (null = unread, a grey cover). */
export function coverIdol(book) {
  return book?.idol || (isGeneralBook(book) ? "283プロ" : null);
}

export function statText(book) {
  const s = book?.stats || {};
  return ["vo", "da", "vi", "me"].map((k) => (Number.isInteger(s[k]) ? s[k] : "?")).join("/");
}

/** Target item name for display: a prefix item 「アイドル(」 reads 「アイドル」 (its in-game suffix varies). */
export const plainName = (name) => String(name || "").replace(/[(（]$/, "");
export function itemLabel(item) {
  return `${plainName(item?.name)}${item?.match === "prefix" && !/[+(（]$/.test(item.name || "") ? "…" : ""}`;
}

/** Scenarios an entry comes from (knowhow-sources.js, else the tag in its name), or "". */
export function sourceText(name) {
  const labels = Object.fromEntries([...ENTRY_GROUPS, ["HALO", 'say "Halo"'], ["LP", "Landing Point"], ["FANS", "ファン感謝祭"], ["head", "各剧本"]]);
  const plain = normalizeName(name);
  // a prefix item (「オールラウンダー」) reads the source of the entries it covers
  const found = SOURCES.find(([n, match]) => nameMatches({ name: n, match }, name) || normalizeName(n) === plain) || SOURCES.find(([n]) => normalizeName(n).startsWith(plain));
  if (found) return found[2].length > 3 ? "各剧本" : found[2].map((k) => labels[k] || k).join("、");
  const group = entryGroup(name);
  return ["common", "other"].includes(group) ? "" : labels[group] || "";
}

export function btn(cls, text, key, onclick, { title = null, disabled = false, pressed = null, expanded = null } = {}) {
  return h("button", { type: "button", class: `btn ${cls}`.trim(), title, disabled: disabled || null, dataset: { focusKey: key },
    "aria-pressed": pressed === null ? null : String(pressed), "aria-expanded": expanded === null ? null : String(expanded), onclick }, text);
}

/** Toggle pill with an optional count. */
export function pill(on, text, key, onclick, { count = null, ja = false, title = null, disabled = false } = {}) {
  return h("button", { type: "button", class: `chip${on ? " is-on" : ""}`, "aria-pressed": String(Boolean(on)), title, disabled: disabled || null, dataset: { focusKey: key }, onclick },
    h("span", { lang: ja ? "ja" : null }, text), count === null ? null : h("span", { class: "chip-count num" }, String(count)));
}

/** One of a few options as a segmented bar: options = [[value, text, title?]]. */
export function seg(label, options, value, set, key, cls = "uses") {
  return h("div", { class: `segmented ${cls}`.trim(), role: "group", "aria-label": label }, options.map(([k, text, title]) =>
    h("button", { type: "button", class: `segment${k === value ? " is-selected" : ""}`, "aria-pressed": String(k === value), title: title || null,
      dataset: { focusKey: `${key}-${k === "" ? "any" : k}` }, onclick: () => { if (k !== value) set(k); } }, text)));
}

export const setRow = (label, control, title = null) => h("div", { class: "set-row", title }, h("span", {}, label), control);

/** Progress bar: done (and dig = still to get in this run) of total. */
export function goalBar(done, total, { dig = 0, title = null } = {}) {
  const part = (n, cls = null) => { const el = h("i", { class: cls }); el.style.width = `${(n / (total || 1)) * 100}%`; return el; };
  return h("span", { class: "goal-bar", title }, part(done), dig ? part(dig, "dig") : null);
}

/** One entry of a book: coloured dot, name, Lv. rest = not a Target entry, up = higher than the library. */
export function entryTag(r, { rest = false, up = false, head = false } = {}) {
  return h("span", { class: `entry k-${knowhowKind(r.name)}${rest ? " is-rest" : ""}`, title: `${r.name}${r.level ? ` Lv${r.level}` : ""}` },
    h("span", { lang: "ja" }, r.name), head ? h("small", { class: "tag violet" }, "头") : null, h("b", { class: `num${up ? " up" : ""}` }, String(r.level ?? "?")));
}

export const flag = (text, tone = "") => h("span", { class: `tag ${tone}`.trim() }, text);

/**
 * Entry picker by scenario with a search field (filter and 手动编辑). st = {group, query, more} is kept by the caller;
 * typing refills the list in place, so the field keeps its focus.
 */
export function entryPicker(st, groups, { isOn, pick, key }) {
  const rows = h("div", { class: "cat" });
  const fill = () => {
    const text = normalizeName(st.query).toLowerCase();
    const found = text ? groups.flatMap((g) => g.entries).filter((e) => e.name.toLowerCase().includes(text)) : (groups.find((g) => g.key === st.group) || groups[0])?.entries || [];
    const list = st.more ? found : found.slice(0, SHOW);
    rows.replaceChildren(...[
      text ? null : h("div", { class: "chip-row" }, groups.map((g) => pill(g.key === st.group, g.label, `${key}-g-${g.key}`, () => { st.group = g.key; st.more = false; fill(); }))),
      list.length ? h("ul", { class: "gains", dataset: { scrollKey: `${key}-list` } }, list.map((e) => h("li", {}, h("button", { type: "button", title: e.name, "aria-pressed": String(isOn(e.name)),
        class: `gain k-${knowhowKind(e.name)}${isOn(e.name) ? " is-open" : ""}${e.count ? "" : " is-miss"}`, dataset: { focusKey: `${key}-e-${e.name}` }, onclick: () => pick(e.name) },
      h("span", { lang: "ja" }, e.name), h("small", { class: "num" }, e.count ? String(e.count) : ""))))) : h("p", { class: "dim" }, "没有匹配的条目"),
      found.length > list.length ? h("button", { type: "button", class: "btn btn-small btn-text", dataset: { focusKey: `${key}-more` }, onclick: () => { st.more = true; fill(); } }, `+${found.length - list.length}`) : null,
    ].filter(Boolean));
  };
  fill();
  const search = h("input", { type: "search", class: "input", placeholder: "条目名", "aria-label": "搜索条目", value: st.query, dataset: { focusKey: `${key}-q` },
    oninput: () => { st.query = search.value; st.more = false; fill(); } });
  return h("div", { class: "entry-pick" }, h("div", { class: "search-wrap" }, line("search", { size: 16 }), search), rows);
}

export const unitOf = (idol) => IDOL_UNITS.find(([, list]) => list.includes(idol))?.[0] || "";
export const unitIdols = (unit) => IDOL_UNITS.find(([u]) => u === unit)?.[1] || [];

/** Idol faces of one unit; state(name) = {on, disabled, title}. */
export function idolGrid(list, state, pick, key) {
  return h("div", { class: "swap-list" }, list.map((n) => {
    const s = state(n);
    return h("button", { type: "button", class: `seat${s.on ? " is-on" : ""}`, disabled: s.disabled || null, title: s.title || n, "aria-pressed": String(Boolean(s.on)),
      dataset: { focusKey: `${key}-${n}` }, onclick: () => pick(n) }, face(n), h("small", { lang: "ja" }, n));
  }));
}

export function idolPick(value, unit, setUnit, pick, key) {
  return h("div", { class: "idol-pick" }, unitBar(unit, setUnit), idolGrid(unitIdols(unit), (n) => ({ on: n === value }), pick, key));
}

export async function copyText(text) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch { /* fall back below */ }
  try {
    const area = h("textarea", { class: "kh-copy-buffer", readonly: true, "aria-hidden": "true" });
    area.value = text;
    document.body.append(area);
    area.select();
    const ok = document.execCommand("copy");
    area.remove();
    return ok;
  } catch {
    return false;
  }
}

/** Give the buttons of a shared control (unitBar, pager) focus keys, so keyboard focus survives a re-render. */
export function keyed(el, key) {
  const walk = (node) => { for (const child of node?.children || []) { if (["BUTTON", "INPUT"].includes(child.tagName)) child.dataset.focusKey ||= `${key}-${i++}`; walk(child); } };
  let i = 0;
  walk(el);
  return el;
}

/** All entries of a book: the head first, wanted ones (Set of names) next in colour, the rest dimmed. */
export function fullEntries(rows, want, head = null) {
  const first = (r) => Number(r === head);
  return h("span", { class: "book-entries" }, [...rows].sort((a, b) => first(b) - first(a) || Number(want.has(b.name)) - Number(want.has(a.name)) || (b.level || 0) - (a.level || 0))
    .map((r) => entryTag(r, { rest: !want.has(r.name) && r !== head, head: r === head })));
}

/** 宽屏 (layout-mode.js) is on. */
export const isWide = () => Boolean(document.querySelector(".app[data-wide]"));
