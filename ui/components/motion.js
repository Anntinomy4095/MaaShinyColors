// 动效：只在状态变化时播放一次，没有循环；只动 transform / opacity。减弱动态时全部跳过，状态直接到位。
import { h } from "./dom.js";
export const OUT = "cubic-bezier(.16, 1, .3, 1)";
export const calm = () => document.documentElement.dataset.motion === "reduce" || matchMedia("(prefers-reduced-motion: reduce)").matches;
export function play(el, frames, opts = {}) {
  return !el || calm() ? null : el.animate(frames, { duration: 240, easing: OUT, fill: "backwards", ...opts });
}
/** 进场：依次出现，最多错开 6 个，总时长不超过 0.4 秒。 */
export function enter(els, { x = 0, y = 8, step = 28 } = {}) {
  [...els].forEach((el, i) => play(el, [{ opacity: 0, transform: `translate(${x}px, ${y}px)` }, { opacity: 1, transform: "none" }], { delay: Math.min(i, 6) * step }));
}
/** 位移衔接：改动前后同一 data-key 的元素从旧位置滑到新位置，新元素淡入。 */
export function flip(root, mutate) {
  const read = () => new Map([...root.querySelectorAll("[data-key]")].map((el) => [el.dataset.key, el]));
  const before = new Map([...read()].map(([k, el]) => [k, el.getBoundingClientRect().top]));
  mutate();
  let fresh = 0;
  const far = (y) => y < -200 || y > innerHeight + 100;   // 画面外的不动，长列表只算看得见的部分
  for (const [k, el] of read()) {
    const at = el.getBoundingClientRect().top, dy = before.has(k) ? before.get(k) - at : null;
    if (far(at) && (dy === null || far(before.get(k)))) continue;
    if (dy === null) play(el, [{ opacity: 0, transform: "translateY(-6px)" }, { opacity: 1, transform: "none" }], { delay: Math.min(fresh++, 6) * 22 });
    else if (Math.abs(dy) > 1) play(el, [{ transform: `translateY(${dy}px)` }, { transform: "none" }], { duration: 280 });
  }
}
/** 亮光扫过一次：开始运行、进度推进、任务完成。 */
export function glint(el, duration = 700) {
  if (!el || calm()) return;
  const light = h("span", { class: "glint", "aria-hidden": "true" });
  el.append(light);
  play(light, [{ transform: "translateX(-110%) skewX(-20deg)" }, { transform: "translateX(320%) skewX(-20deg)" }], { duration, easing: "cubic-bezier(.4, 0, .2, 1)" }).onfinish = () => light.remove();
}
