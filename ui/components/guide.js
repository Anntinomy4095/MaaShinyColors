// 新手指引：整页变暗，只留出当前页签和要看的区域；一步一张说明卡。用 <dialog> 的模态层，后面的页面不接收输入，
// 点亮处等于说明卡上的主按钮（多数步骤是「下一步」，卡牌数据那步是「下载」），不会触发亮处里的按钮，不会开始任务。
// 步骤与文案在 guide-steps.js。看完或跳过后本机不再自动出现，「设置 → 更新与关于」可重看。
import { h } from "./dom.js";
import { loadLocal, saveLocal } from "./bridge.js";
import { calm, play } from "./motion.js";
import { stepView } from "./guide-steps.js";

const SEEN_KEY = "sc-ui-guide";
export const GUIDE_VERSION = 1;   // 步骤有较大改动时加 1，会再出现一次

/** 本机记录：{version, kind}。没看完就关闭程序时 kind 保留，下次仍按初次安装显示。 */
export const guideSeen = () => (loadLocal(SEEN_KEY)?.version || 0) >= GUIDE_VERSION;
export function savedKind(detect) {
  const saved = loadLocal(SEEN_KEY), kind = saved?.kind === "fresh" && !guideSeen() ? "fresh" : detect();
  if (saved?.kind !== kind) saveLocal(SEEN_KEY, { version: saved?.version || 0, kind });
  return kind;
}
const markSeen = () => saveLocal(SEEN_KEY, { ...loadLocal(SEEN_KEY), version: GUIDE_VERSION });

const PAD = 6, GAP = 12, EDGE = 12;
const clamp = (v, lo, hi) => Math.max(lo, Math.min(v, Math.max(lo, hi)));

/** 说明卡的位置：亮处下方（不低于 top，避开页签）、上方、右侧、左侧，取第一个放得下的；都放不下时贴在亮处底部。 */
export function placeCard(hole, card, view, top = 0) {
  const x = clamp(hole.x + hole.w / 2 - card.w / 2, EDGE, view.w - card.w - EDGE);
  const y = clamp(hole.y, EDGE, view.h - card.h - EDGE);
  const below = Math.max(hole.y + hole.h + GAP, top), above = hole.y - GAP - card.h;
  const right = hole.x + hole.w + GAP, left = hole.x - GAP - card.w;
  if (below + card.h + EDGE <= view.h) return { side: "below", x, y: below };
  if (above >= Math.max(EDGE, top)) return { side: "above", x, y: above };
  if (right + card.w + EDGE <= view.w) return { side: "right", x: right, y };
  if (left >= EDGE) return { side: "left", x: left, y };
  return { side: "inside", x, y: view.h - card.h - EDGE };
}

const svg = (tag, attrs) => { const el = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v); return el; };
/** 圆角矩形路径。 */
export function roundRect({ x, y, w, h: height }, radius = 12) {
  const r = Math.max(0, Math.min(radius, w / 2, height / 2)), n = (v) => Math.round(v * 10) / 10;
  return `M${n(x + r)} ${n(y)}h${n(w - 2 * r)}a${r} ${r} 0 0 1 ${r} ${r}v${n(height - 2 * r)}a${r} ${r} 0 0 1 ${-r} ${r}h${n(2 * r - w)}a${r} ${r} 0 0 1 ${-r} ${-r}v${n(2 * r - height)}a${r} ${r} 0 0 1 ${r} ${-r}z`;
}

/** 几处元素合起来在屏幕上看得见的部分（被滚动区裁掉的、盖到页签的不算），四周留边。 */
function visibleRect(els, pad = PAD) {
  const all = els.map((el) => el.getBoundingClientRect());
  let x1 = Math.min(...all.map((b) => b.left)) - pad, y1 = Math.min(...all.map((b) => b.top)) - pad;
  let x2 = Math.max(...all.map((b) => b.right)) + pad, y2 = Math.max(...all.map((b) => b.bottom)) + pad;
  const page = els[0].closest("#panel-body"), scroll = els[0].closest(".panel-scroll");
  for (const clip of [page, scroll].filter(Boolean).map((el) => el.getBoundingClientRect())) { y1 = Math.max(y1, clip.top + 3); y2 = Math.min(y2, clip.bottom - 3); }
  x1 = Math.max(x1, 3); y1 = Math.max(y1, 3); x2 = Math.min(x2, innerWidth - 3); y2 = Math.min(y2, innerHeight - 3);
  return x2 - x1 > 8 && y2 - y1 > 8 ? { x: x1, y: y1, w: x2 - x1, h: y2 - y1 } : null;
}

function findTarget(at) {
  const app = document.getElementById("app");
  for (const q of at) {
    const els = [...(app?.querySelectorAll(q) || [])].filter((el) => el.getClientRects().length);
    if (els.length) return els;
  }
  return null;
}
const mix = (a, b, t) => ({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t, w: a.w + (b.w - a.w) * t, h: a.h + (b.h - a.h) * t });
const same = (a, b) => a && b && ["x", "y", "w", "h"].every((k) => Math.abs(a[k] - b[k]) < .5);

let open = null;
export const guideOpen = () => open !== null;

/**
 * steps: guideSteps() 的结果；context() 给出当前 {host, wide, tab}；run(name) 执行说明卡主按钮的动作（下载、打开下载页）；enter(step) 切换到这一步的页面；
 * leave() 在收起时恢复展开的任务与示例画面，finish() 在看完或跳过后调用一次。任务开始（running）或页面被「运行中」「283」接管时自动收起，不计为看过。
 */
export function openGuide({ steps, context, run, enter, leave, finish, running = () => false, start = 0 }) {
  if (open || !steps.length) return;
  let index = -1, from = null, shown = null, since = 0, key = "", said = "", view = null, frame = 0, found = false;
  const dim = svg("path", { class: "guide-dim", "fill-rule": "evenodd" });
  const ring = svg("path", { class: "guide-ring" });
  const layer = svg("svg", { class: "guide-layer", "aria-hidden": "true" });
  layer.append(dim, ring);
  const sample = h("span", { class: "tag sky" }, "示例画面"), count = h("span", { class: "dim num" }), title = h("h2", { id: "guide-title" }), text = h("p", { id: "guide-text" }), facts = h("dl");
  const main = h("button", { class: "btn btn-primary", type: "button", onclick: () => primary() });
  const later = h("button", { class: "btn", type: "button", onclick: () => step(index + 1) });
  const skip = h("button", { class: "btn btn-text guide-skip", type: "button", onclick: () => close(true) }, "跳过，我已完全理解");
  const card = h("div", { class: "guide-card" }, h("div", { class: "row" }, title, sample, count), h("div", { "aria-live": "polite" }, text, facts), h("div", { class: "guide-foot" }, skip, later, main));
  const dialog = h("dialog", { class: "guide", "aria-labelledby": "guide-title", "aria-describedby": "guide-text" }, layer, card);

  function close(done) {
    if (open !== dialog) return;
    open = null;
    cancelAnimationFrame(frame);
    dialog.close();
    dialog.remove();
    leave?.();
    if (done) { markSeen(); finish?.(); }
  }
  const primary = () => (view?.action ? run(view.action.run) : step(index + 1));
  function step(i) {
    if (i >= steps.length) { close(true); return; }
    index = i;
    enter(steps[i]);
    from = shown; since = performance.now(); found = false; key = ""; said = "";
    write();
    play(card, [{ opacity: 0, transform: "translateY(6px)" }, { opacity: 1, transform: "none" }]);
    main.focus({ preventScroll: true });
  }
  /** 说明卡文字：状态变化（下载开始、完成）时同一步换内容，其余时候不动 DOM。 */
  function write() {
    view = stepView(steps[index], context());
    const sig = JSON.stringify(view);
    if (sig === said) return;
    said = sig;
    const last = index === steps.length - 1;
    title.textContent = view.title; text.textContent = view.text; count.textContent = `${index + 1}/${steps.length}`;
    facts.replaceChildren(...view.facts.flatMap(([name, value]) => [h("dt", {}, name), h("dd", {}, value)]));
    facts.hidden = !view.facts.length;
    sample.hidden = !view.demo;
    main.textContent = view.action ? view.action.label : last ? "完成" : "下一步";
    later.textContent = view.later || ""; later.hidden = !view.action;
    skip.hidden = last;
  }
  /** 每帧对一次位置：页面重绘、滚动、改变窗口大小后亮处仍对准目标；没有变化时不写 DOM。 */
  function follow() {
    if (running() || context().tab !== steps[index].tab) { close(false); return; }
    frame = requestAnimationFrame(follow);
    write();
    const now = steps[index], wide = context().wide, also = (wide && now.wideAlso) || now.also, els = findTarget((wide && now.wideAt) || now.at), extra = also ? findTarget(also) : null, tab = document.querySelector(`#app #tab-${now.tab}`);
    if (els && !found) { found = true; els[0].scrollIntoView({ block: "nearest" }); }
    const tabRect = (tab && visibleRect([tab], 0)) || { x: innerWidth / 2, y: 0, w: 0, h: 0 };
    const goal = [tabRect, (els && visibleRect(els)) || tabRect, ...(extra ? [visibleRect(extra)].filter(Boolean) : [])];
    const t = !from || calm() ? 1 : Math.min(1, (performance.now() - since) / 280), eased = 1 - (1 - t) ** 3;
    shown = goal.map((g, i) => (from ? mix(from[i] || g, g, eased) : g));
    const sig = `${shown.map((r) => [r.x, r.y, r.w, r.h].map(Math.round)).join("|")}|${innerWidth}x${innerHeight}|${card.offsetWidth}x${card.offsetHeight}`;
    if (sig === key) return;
    key = sig;
    const rects = same(shown[0], shown[1]) ? [shown[0], ...shown.slice(2)] : shown;
    dim.setAttribute("d", `M0 0H${innerWidth}V${innerHeight}H0z${rects.map((r, i) => roundRect(r, i || rects.length === 1 ? 12 : 8)).join("")}`);
    ring.setAttribute("d", shown.slice(1).map((r) => roundRect(r)).join(""));
    const at = placeCard(goal[1], { w: card.offsetWidth, h: card.offsetHeight }, { w: innerWidth, h: innerHeight }, tabRect.y + tabRect.h + GAP);
    card.style.left = `${Math.round(at.x)}px`; card.style.top = `${Math.round(at.y)}px`;
  }

  dialog.addEventListener("cancel", (event) => { event.preventDefault(); close(true); });
  dialog.addEventListener("click", (event) => {
    if (card.contains(event.target)) return;
    const hit = shown?.some((r) => event.clientX >= r.x && event.clientX <= r.x + r.w && event.clientY >= r.y && event.clientY <= r.y + r.h);
    if (hit) primary();
  });
  open = dialog;
  document.body.append(dialog);
  dialog.showModal();
  step(clamp(start, 0, steps.length - 1));
  follow();
}
