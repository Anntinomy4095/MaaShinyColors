// 弹窗统一成同一副骨架：标题栏（标题 + 关闭）、内容区（单独滚动）、操作栏。只调整已有节点的归属，不改内容和行为。
// 新开的 dialog.dialog 由 frameDialogs() 自动套用，各弹窗不必各自排版。
import { h, icon } from "./dom.js";
export function frameDialog(dialog) {
  if (dialog.dataset.framed) return;
  dialog.dataset.framed = "1";
  const kids = [...dialog.children], ask = dialog.matches(".confirm-dialog, .game-data-dialog") || (kids.length <= 3 && !dialog.querySelector("input, ul, dl"));
  let head = kids.find((el) => el.matches(".card-dialog-head, .task-add-head, .rc-sheet-head"));
  const foot = kids.find((el) => el.matches(".dialog-actions"));
  if (!head) { head = h("div"); const title = dialog.querySelector(":scope > .dialog-title"); if (title) head.append(title); }
  head.classList.add("dlg-head");
  if (!ask && !head.querySelector(".icon-btn")) {
    head.append(h("button", { class: "icon-btn", type: "button", title: "关闭", "aria-label": "关闭", onclick: () => dialog.dispatchEvent(new Event("cancel", { cancelable: true })) }, icon("close", { size: 16 })));
  }
  const body = h("div", { class: "dlg-body" });
  body.append(...kids.filter((el) => el !== head && el !== foot && !el.matches(".dialog-title")));
  // 「关闭」与标题栏的关闭重复时去掉
  if (foot && !ask) for (const b of foot.querySelectorAll(".btn:not(.btn-primary):not(.btn-danger)")) if (b.textContent === "关闭") b.remove();
  foot?.classList.add("dlg-foot");
  dialog.classList.add("dlg", ...(ask ? ["is-ask"] : []));
  dialog.replaceChildren(head, body, ...(foot && foot.querySelector(".btn, .card-foot") ? [foot] : []));
}
export function frameDialogs() {
  for (const el of document.querySelectorAll("dialog.dialog")) frameDialog(el);
  new MutationObserver((list) => { for (const m of list) for (const el of m.addedNodes) if (el.matches?.("dialog.dialog")) frameDialog(el); }).observe(document.body, { childList: true });
}
