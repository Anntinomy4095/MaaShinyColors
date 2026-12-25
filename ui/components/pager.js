// 翻页条：书库与带书共用。两侧按钮，中间拖动条可直接翻到任意页；聚焦时左右方向键翻页。
import { h, glyph } from "./dom.js";
export function pager(page, count, turn) {
  if (count < 2) return null;
  const text = h("span", { class: "num page-no" }, h("b", {}, String(page + 1)), `/${count}`);
  const arrow = (cls, label, to) => h("button", { type: "button", class: `icon-btn turn ${cls}`, "aria-label": label, title: label, disabled: to < 0 || to >= count || null, onclick: () => turn(to) }, glyph("chevron", { size: 16 }));
  const bar = h("input", { type: "range", class: "page-bar", min: "1", max: String(count), value: String(page + 1), "aria-label": "页", oninput: () => { text.firstChild.textContent = bar.value; }, onchange: () => turn(Number(bar.value) - 1, true) });
  return h("div", { class: "row pager", dataset: { key: "pager" } }, arrow("is-prev", "上一页", page - 1), bar, text, arrow("", "下一页", page + 1));
}
