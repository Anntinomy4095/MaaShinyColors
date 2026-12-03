// One-tap choice controls (2026-10-24, user: dropdowns are slow to use and ugly): ChoiceChips for a short single choice,
// ListPicker for a long one. No DOM globals at module scope, so node tests can import the fields that use them.
import { h, icon, clear, jaText, focusAfterRender } from "./dom.js";

const textNode = (text) => (typeof text === "string" ? jaText(text) : text);

/**
 * ChoiceChips (2026-10-24, user: dropdowns are slow and ugly): a single choice as wrapping pills — every option visible,
 * one tap (radio group; arrow keys move the choice). options = [[value, text, title?]]; `text` may be a node.
 */
export function choiceChips({ options, value, onPick, focusKey, label = null, labelledBy = null, disabled = false, cls = "" }) {
  const list = options.filter(Boolean);
  const at = Math.max(0, list.findIndex(([v]) => v === value));
  return h("div", { class: `chip-row choice-chips${cls ? ` ${cls}` : ""}`, role: "radiogroup", "aria-label": label, "aria-labelledby": labelledBy },
    list.map(([v, text, title, tag], i) => h("button", {
      type: "button", role: "radio", class: `chip${v === value ? " is-on" : ""}`, "aria-checked": String(v === value),
      tabindex: i === at ? "0" : "-1", disabled, title: title || null, dataset: { focusKey: `${focusKey}:${i}` },
      onclick: () => { if (v !== value) onPick(v); },
      onkeydown: (event) => {
        const delta = ["ArrowRight", "ArrowDown"].includes(event.key) ? 1 : ["ArrowLeft", "ArrowUp"].includes(event.key) ? -1 : 0;
        if (!delta) return;
        event.preventDefault();
        const next = (i + delta + list.length) % list.length;
        onPick(list[next][0]);
        focusAfterRender(`${focusKey}:${next}`);
      },
    }, h("span", {}, textNode(text)), tag ? h("span", { class: `chip-tag${tag.cls ? ` ${tag.cls}` : ""}`, title: tag.title || null,
      style: tag.delay ? `animation-delay:-${tag.delay}ms` : null }, tag.text) : null)));
}

const PICKER_OPEN = new Set();      // focus keys of open list pickers (survive re-renders)
const PICKER_QUERY = new Map();     // focus key -> filter text

/**
 * ListPicker: a long single choice (idols, cards, …) in place — a button shows the current value; opened,
 * a filter field (more than `limit` items) and the matching rows; one tap picks and closes. Typing refilters only the
 * rows (focus stays). items = [{ value, text, sub?, lead?, search? }].
 */
export function listPicker({ items, value, onPick, focusKey, label, placeholder = "未选择", disabled = false, limit = 8,
  filterPlaceholder = "筛选", cls = "" }) {
  const root = h("div", { class: `list-picker${cls ? ` ${cls}` : ""}` });
  const current = items.find((it) => it.value === value);
  const paint = () => {
    const open = PICKER_OPEN.has(focusKey) && !disabled;
    clear(root);
    root.classList.toggle("is-open", open);
    root.append(h("button", { class: `list-picker-head${current ? "" : " is-empty"}`, type: "button", disabled, "aria-expanded": String(open),
      "aria-label": label, dataset: { focusKey }, onclick: () => { if (open) PICKER_OPEN.delete(focusKey); else PICKER_OPEN.add(focusKey); paint(); } },
    current?.lead || null, h("span", { class: "list-picker-value" }, textNode(current ? current.text : placeholder)),
    icon("chevron", { size: 16, cls: "list-picker-chev" })));
    if (!open) return;
    const rows = h("ul", { class: "list-picker-rows", role: "listbox", "aria-label": label });
    const fill = (query) => {
      clear(rows);
      const q = String(query || "").normalize("NFKC").trim().toLowerCase();
      const hits = q ? items.filter((it) => `${it.search || ""} ${it.text}`.normalize("NFKC").toLowerCase().includes(q)) : items;
      for (const it of hits) {
        rows.append(h("li", { role: "option", "aria-selected": String(it.value === value) },
          h("button", { class: `list-picker-row${it.value === value ? " is-on" : ""}`, type: "button", dataset: { focusKey: `${focusKey}:${it.value}` },
            onclick: () => { PICKER_OPEN.delete(focusKey); PICKER_QUERY.delete(focusKey); if (it.value === value) paint(); else onPick(it.value); } },
          it.lead || null, h("span", { class: "list-picker-text" }, textNode(it.text)),
          it.sub ? h("span", { class: "list-picker-sub" }, textNode(it.sub)) : null)));
      }
      if (!hits.length) rows.append(h("li", { class: "list-picker-none muted small", text: "没有符合的项" }));
    };
    const query = PICKER_QUERY.get(focusKey) || "";
    const qInput = items.length > limit
      ? h("input", { class: "input input-compact list-picker-q", type: "search", placeholder: filterPlaceholder, "aria-label": filterPlaceholder,
        value: query, dataset: { focusKey: `${focusKey}:q` }, oninput: (e) => { PICKER_QUERY.set(focusKey, e.target.value); fill(e.target.value); } })
      : null;
    fill(query);
    root.append(h("div", { class: "list-picker-panel" }, qInput, rows));
  };
  paint();
  return root;
}

const UNIT_OPEN = new Set();        // focus keys of expanded unitPicker grids

/**
 * Compact team picker: [当前?] + [◀ 编队 N ▶] bar that opens an in-flow 1–10 / 11–20 grid on tap.
 * options = [[value, shortText, fullTitle?]].
 */
export function unitPicker({ options, value, onPick, focusKey, label = null, labelledBy = null, disabled = false, cls = "" }) {
  const list = options.filter(Boolean);
  const quick = list.filter(([, text]) => !/^\d+$/.test(String(text || "").trim()));
  const numbered = list.filter(([, text]) => /^\d+$/.test(String(text || "").trim()));
  const root = h("div", { class: `unit-picker${cls ? ` ${cls}` : ""}` });
  const paint = () => {
    const open = UNIT_OPEN.has(focusKey) && !disabled;
    clear(root);
    root.classList.toggle("is-open", open);
    const curIdx = numbered.findIndex(([v]) => v === value);
    const cur = curIdx >= 0 ? numbered[curIdx] : null;
    const triggerText = cur ? (cur[2] || `编队 ${cur[1]}`) : "选编队";
    const pick = (v) => {
      UNIT_OPEN.delete(focusKey);
      if (v === value) { paint(); return; }
      paint();
      onPick(v);
    };
    const quickBtns = quick.map(([v, text, title]) => h("button", {
      type: "button", role: "radio", class: `chip unit-picker-quick${v === value ? " is-on" : ""}`,
      "aria-checked": String(v === value), disabled, title: title || text,
      dataset: { focusKey: `${focusKey}:${v}` }, onclick: () => pick(v),
    }, textNode(text)));
    const prevBtn = h("button", {
      type: "button", class: "unit-picker-step", tabindex: "-1", "aria-label": "上一个编队", title: "上一个编队",
      disabled: disabled || !numbered.length || curIdx === 0,
      onclick: () => { if (curIdx > 0) pick(numbered[curIdx - 1][0]); else if (numbered.length) pick(numbered[0][0]); },
    }, "◀");
    const nextBtn = h("button", {
      type: "button", class: "unit-picker-step", tabindex: "-1", "aria-label": "下一个编队", title: "下一个编队",
      disabled: disabled || !numbered.length || curIdx >= numbered.length - 1,
      onclick: () => { if (curIdx >= 0) pick(numbered[curIdx + 1][0]); else if (numbered.length) pick(numbered[0][0]); },
    }, "▶");
    const trigger = h("button", {
      type: "button", class: `unit-picker-trigger${cur ? "" : " is-empty"}`, disabled,
      "aria-expanded": String(open), "aria-label": label, "aria-labelledby": labelledBy,
      title: cur ? triggerText : "展开编队列表", dataset: { focusKey },
      onclick: () => { if (open) UNIT_OPEN.delete(focusKey); else UNIT_OPEN.add(focusKey); paint(); },
    }, h("span", { class: "unit-picker-val" }, textNode(triggerText)), icon("chevron", { size: 16, cls: "unit-picker-chev" }));
    root.append(h("div", { class: "unit-picker-row" }, ...quickBtns,
      h("div", { class: "unit-picker-bar" }, prevBtn, trigger, nextBtn)));
    if (!open || !numbered.length) return;
    const tile = ([v, text, title]) => h("button", {
      type: "button", role: "radio", class: `chip${v === value ? " is-on" : ""}`,
      "aria-checked": String(v === value), disabled, title: title || text,
      dataset: { focusKey: `${focusKey}:${v}` }, onclick: () => pick(v),
    }, h("span", {}, textNode(text)));
    const groups = numbered.length > 10
      ? [["1–10", numbered.slice(0, 10)], ["11–20", numbered.slice(10)]]
      : [[null, numbered]];
    const pop = h("div", { class: "unit-picker-pop", role: "radiogroup", "aria-label": label, "aria-labelledby": labelledBy },
      groups.filter(([, slice]) => slice.length).map(([head, slice]) => h("div", { class: "unit-picker-sec" },
        head ? h("span", { class: "unit-picker-sec-label muted", text: head }) : null,
        h("div", { class: "unit-picker-grid" }, slice.map(tile)))));
    root.append(pop);
  };
  paint();
  return root;
}

