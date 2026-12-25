// 设置: the one row every group is built from (0.2): title and note on the left, its control on the right. Groups are a small
// head (with the group's own actions at its right end) over such rows; no button stands on a line of its own.
import { h } from "./dom.js";

/** One row. note = a value or state shown under the title; control = switch, segments or buttons. */
export function setLine(title, control, { note = null, hint = null, id = null, cls = "", tone = "" } = {}) {
  return h("div", { class: `set-line${cls ? ` ${cls}` : ""}`, title: hint },
    h("div", { class: "set-text" }, h("span", { id, class: "set-title", text: title }), note ? h("span", { class: `set-note num${tone ? ` tone-${tone}` : ""}`, text: note }) : null),
    control ? h("div", { class: "set-control" }, control) : null);
}

export function setGroup(title, rows, { note = null, actions = null, cls = "" } = {}) {
  return h("section", { class: `set-group${cls ? ` ${cls}` : ""}` },
    h("div", { class: "set-head" }, h("h3", { text: title }), note ? h("span", { class: "set-note num", text: note }) : null, actions ? h("span", { class: "set-control" }, actions) : null),
    h("div", { class: "set-rows" }, rows));
}

/** 按钮：一行里右对齐，宽度一致。tone: "danger" / "primary" / "text". */
export function setButton(label, focusKey, onclick, { disabled = false, title = null, tone = "", data = null } = {}) {
  return h("button", { class: `btn btn-small${tone === "danger" ? " btn-danger-quiet" : tone ? ` btn-${tone}` : ""}`, type: "button", disabled: disabled ? "" : null, title,
    dataset: { focusKey, ...data }, onclick }, label);
}

/** Segments of equal width. list = [[key, label]…]. */
export function setSegments(name, list, current, onPick, { swatch = false, disabled = false } = {}) {
  return h("div", { class: `segmented text-seg${swatch ? " accent-seg" : ""}`, role: "radiogroup", "aria-label": name },
    list.map(([key, text]) => h("button", { class: `segment${current === key ? " is-selected" : ""}`, type: "button", role: "radio",
      "aria-checked": String(current === key), disabled, dataset: { focusKey: `${name}-${key}` }, onclick: () => onPick(key) },
      swatch ? h("span", { class: `accent-swatch swatch-${key}`, "aria-hidden": "true" }) : null, h("span", { text }))));
}

/** A switch row; the hint is the row's tooltip. */
export function switchRow(id, label, on, onToggle, { focusKey, disabled = false, hint = null, note = null, tone = "", extra = null } = {}) {
  const toggle = h("button", { class: `toggle${on ? " is-on" : ""}`, type: "button", role: "switch", "aria-checked": String(on), "aria-labelledby": id,
    title: hint, disabled, dataset: { focusKey: focusKey || id }, onclick: onToggle }, h("span", { class: "toggle-track" }, h("span", { class: "toggle-thumb" })));
  return setLine(label, extra ? [extra, toggle] : toggle, { id, hint, note, tone, cls: "is-switch" });
}
