// 提醒卡：需要用户处理的事，一行一条，右上角一键关闭整张卡（当天内容不变就不再出现，可撤销）。各页共用。
import { h, glyph, jaText, symBtn } from "./dom.js";
import { play } from "./motion.js";

const SVG = "http://www.w3.org/2000/svg";
/** 圆头细线的叉，与关闭键同一线型。 */
export function cross(size = 10) {
  const svg = document.createElementNS(SVG, "svg"), p = document.createElementNS(SVG, "path");
  for (const [k, v] of Object.entries({ viewBox: "0 0 10 10", width: size, height: size, "aria-hidden": "true" })) svg.setAttribute(k, v);
  p.setAttribute("d", "M2 2l6 6M8 2l-6 6"); svg.append(p);
  return svg;
}
/** rows = [{ tone, kind, text, title, extra, action: { label, title, focusKey, onclick, sym } }]；没有 sym 的行为「前往」，整行可点；有 sym 的行末尾是一个操作按钮；extra 为附加控件数组（置于末尾操作之前）；tone 为标签颜色 warn / violet / sky / danger。 */
export function noticeCard(rows, { onClose, label = "提醒", max = 3 } = {}) {
  if (!rows?.length) return null;
  const line = (r) => {
    const a = r.action, extra = Array.isArray(r.extra) ? r.extra.filter(Boolean) : [];
    const body = [h("span", { class: `tag ${r.tone || "warn"}` }, r.kind), h("span", { class: "todo-text" }, typeof r.text === "string" ? jaText(r.text) : r.text)];
    if (a && !a.sym && !extra.length) return h("button", { type: "button", class: "row todo-row todo-go num", title: a.title || r.title || a.label, dataset: a.focusKey ? { focusKey: a.focusKey } : null, onclick: a.onclick }, body, glyph("next", { size: 16, cls: "push" }));
    const tail = extra.length || (a && !a.sym)
      ? h("span", { class: "todo-actions push" }, extra, a ? (a.sym ? symBtn(a.sym, "", a.label, a.focusKey, a.onclick, { title: a.title }) : h("button", { type: "button", class: "link", title: a.title || a.label, dataset: a.focusKey ? { focusKey: a.focusKey } : null, onclick: a.onclick }, a.label)) : null)
      : (a ? symBtn(a.sym, "push", a.label, a.focusKey, a.onclick, { title: a.title }) : null);
    return h("div", { class: "row todo-row num", title: r.title || null }, body, tail);
  };
  const body = h("div", { class: "todo-rows" }, rows.slice(0, max).map(line));
  if (rows.length > max) {
    const more = h("button", { type: "button", class: "todo-more", onclick: () => more.replaceWith(...rows.slice(max).map(line)) }, `另有 ${rows.length - max} 条`, glyph("chevron", { size: 14 }));
    body.append(more);
  }
  const card = h("section", { class: "todo", "aria-label": label, dataset: { key: "todo" } }, body);
  if (onClose) {
    card.append(h("button", { type: "button", class: "todo-close", title: "关闭提醒", "aria-label": `关闭 ${rows.length} 条提醒`, dataset: { focusKey: "todo-close" }, onclick: () => {
      const out = play(card, [{ opacity: 1, transform: "none" }, { opacity: 0, transform: "scale(.94)" }], { duration: 170, easing: "ease-in", fill: "forwards" });
      if (out) out.onfinish = () => onClose(); else onClose();
    } }, cross()));
  }
  return card;
}

const TAB_LABEL = { tasks: "查看", resources: "查看", produce: "去培育" };
/** 提醒的标签：[颜色, 文字]。 */
const KIND = { ledger: ["warn", "核对"], feedback: ["sky", "反馈"], host: ["danger", "连接"], recognition: ["danger", "安装"], cards: ["violet", "卡牌"], carddata: ["violet", "卡牌"], "weekly-produce": ["sky", "本周"], gacha: ["violet", "ガシャ"] };
function noticeKind(item) {
  const at = item.key.split(":")[0];
  if (at === "block") return ["warn", "设置"];
  if (at === "event") return ["violet", "活动"];
  if (at === "task" || at === "run") return item.tone === "danger" ? ["danger", "失败"] : ["warn", item.tone === "warning" ? "未执行" : "核对"];
  return KIND[at] || ["warn", "提醒"];
}
/** 提醒卡的一行：标签、内容、一个操作。 */
export function noticeRow(item, actions, running = false) {
  const [tone, kind] = noticeKind(item);
  const action = item.event ? { label: item.event.action === "add" ? "添加" : "勾选", sym: item.event.action === "add" ? "plus" : "check", focusKey: `event-${item.event.task}`,
    onclick: () => { if (running) return; if (item.event.action === "add") actions.addTask(item.event.task); else actions.setEnabled(item.event.task, true); } }
    : item.drawn ? { label: "已抽取", sym: "check", focusKey: "gacha-done", onclick: () => actions.closeNotes([item]) }
      : item.ack ? { label: "已核对", sym: "check", focusKey: `ack-${item.key}`, onclick: () => actions.ackStatus(item.ack) }
        : item.task ? { label: "去设置", focusKey: `goto-${item.key}`, onclick: () => actions.openTask(item.task) }
          : item.section ? { label: "导出", focusKey: `goto-${item.key}`, title: "设置 → 更新与关于", onclick: () => actions.openUpdateSection(...item.section) }
            : item.tab ? { label: item.go || TAB_LABEL[item.tab] || "查看", focusKey: `goto-${item.key}`, onclick: () => actions.setTab(item.tab) } : null;
  return { tone, kind, text: item.text, action };
}
