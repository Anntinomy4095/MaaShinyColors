// 任务与页签图标：单色，直接用游戏原版图形（本机 ui/game-assets/glyphs/，按部件分层），颜色跟随文字；缺图时用 glyphs.js 的实心图标。
// 每个图标有一段一次性动作（指针移入、键盘聚焦、勾选任务、切换页签时播放），只动 transform / opacity。
import { h, glyph } from "./dom.js";
import { play } from "./motion.js";
import { taskName } from "./display.js";
const T = (t, offset) => (offset === undefined ? { transform: t } : { transform: t, offset });
const hop = (y) => [T("none"), T("scale(1.08, .9)", .18), T(`translateY(${-y}%) scale(.97, 1.04)`, .5), T("scale(1.05, .95)", .8), T("none")];
const swing = (a) => [T("none"), T(`rotate(${-a}deg)`, .28), T(`rotate(${a * .7}deg)`, .62), T("none")];
const drive = [T("none"), T("translateX(-9%) rotate(-5deg)", .25), T("translateX(10%) rotate(3deg)", .65), T("none")];
const pop = [T("scale(.4)"), T("scale(1.12)", .65), T("none")];
const from = (x) => [{ transform: `translateX(${x}%)`, opacity: .2 }, { transform: "none", opacity: 1 }];
// 书脊方向与书脊上一点，取自书本图形；shift 为整本书在各时刻的右移量
const SPINE = "33.5% 7%", FLIP = 1050;
const shift = (t) => 20 * Math.min(1, t / .3, (1 - t) / .28);
const book = (...steps) => Object.assign(steps.map(([t, deg, show = 1, easing = "linear"]) => ({ offset: t, easing, opacity: show, transform: `translateX(${Math.max(0, shift(t)).toFixed(1)}%) perspective(4em) rotate3d(.344, -.939, 0, ${deg}deg)` })), { ms: FLIP });
// 翻动的一页：抬起时出现，越过书脊，落到左页后消失
const leaf = (t) => [SPINE, book([0, 0, 0], [t, 0, 0], [t + .015, 4, 1, "ease-in"], [t + .12, 90, 1, "ease-out"], [t + .225, 162], [t + .24, 166, 0], [1, 166, 0]), true];
const timed = (ms, frames) => Object.assign(frames, { ms });
// 清单：三行内容先被盖住，再从左到右逐行写出（遮片向右收起），写完整块轻按一下
const LIST = 860;
const row = (y, a, b) => [`80% ${y}%`, timed(LIST, [{ offset: 0, opacity: 0, transform: "none" }, { offset: .06, opacity: 1, transform: "none" }, { offset: a, opacity: 1, transform: "none", easing: "cubic-bezier(.5, 0, .2, 1)" }, { offset: b, opacity: 1, transform: "scaleX(0)" }, { offset: 1, opacity: 0, transform: "scaleX(0)" }]), true];
// 王冠：冠身轻跳，三颗珠子依次弹起
const CROWN = 640;
const ball = (t) => timed(CROWN, [T("none", 0), T("none", t), T("translateY(-15%)", t + .24), T("translateY(2%)", t + .46), T("none", 1)]);
// 名称：[后备图标, [部件原点, 关键帧] …]，部件顺序与图层文件一致，null 表示不动；第三项为 true 的部件只在动作中出现
export const ICONS = {
  home: ["home", ["50% 90%", hop(14)]],
  shop: ["shop", ["50% 85%", drive]],
  ticket: ["ticket", ["50% 100%", [T("none"), T("rotate(-9deg) translateY(4%)", .25), T("rotate(5deg) translateY(-14%)", .6), T("none")]]],
  mic: ["mic", ["30% 95%", swing(16)]],
  mission: ["mission", ["50% 60%", timed(LIST, [T("none", 0), T("none", .76), T("scale(.93)", .86), T("none", 1)])], row(33, .1, .32), row(51, .32, .54), row(69, .54, .76)],
  present: ["present", null, ["88% 34%", [T("none"), T("translateY(-10%) rotate(13deg)", .4), T("none")]]],
  business: ["business", ["50% 60%", swing(8)]],
  crown: ["crown", ["50% 88%", timed(CROWN, [T("none", 0), T("scale(1.05, .92)", .16), T("translateY(-5%) scale(.98, 1.03)", .42), T("none", .7), T("none", 1)])], ["50% 50%", ball(.1)], ["50% 50%", ball(.22)], ["50% 50%", ball(.34)]],
  people: ["duo", null, ["50% 90%", from(26)], ["50% 90%", from(-26)]],
  wing: ["wing", ["50% 80%", [T("none"), T("translateY(-8%) scaleX(1.12)", .3), T("scaleX(.94)", .6), T("none")]]],
  // 天鹅（tools/ui_swan_icons.py）：光环轻浮；两只天鹅先向外让开，再低头合成拱门
  halo: ["halo", ["50% 80%", [T("none"), T("scale(1.03, .96)", .3), T("none")]], ["50% 10%", [T("none"), T("translateY(-5%) rotate(-7deg)", .35), T("translateY(1%) rotate(4deg)", .7), T("none")]]],
  arch: ["arch", ["22% 95%", [T("none"), T("rotate(-7deg)", .3), T("rotate(1.5deg)", .7), T("none")]], ["78% 95%", [T("none"), T("rotate(7deg)", .3), T("rotate(-1.5deg)", .7), T("none")]], ["50% 11%", [T("none"), T("scale(.4) rotate(-45deg)", .3), T("scale(1.25)", .75), T("none")]]],
  items: ["can", ["50% 60%", [T("none"), T("rotate(-14deg)", .2), T("rotate(11deg)", .4), T("rotate(-7deg)", .6), T("rotate(4deg)", .8), T("none")]]],
  // 翻书：封面掀开，翻过一页，再合上；封面立起时与左页交接，整本书右移给左页留位置
  book: ["book", [SPINE, book([0, 0], [.3, 0], [.72, 0], [1, 0])],
    [SPINE, book([0, 0, 0], [.02, 0, 0], [.05, 0], [.3, 0], [.72, 0], [.95, 0], [.98, 0, 0], [1, 0, 0]), true],
    [SPINE, book([0, 90, 0], [.15, 90, 0], [.15, 90, 1, "ease-out"], [.3, 166], [.7, 166, 1, "ease-in"], [.85, 90], [.85, 90, 0], [1, 90, 0]), true],
    leaf(.3),
    [SPINE, book([0, 0, 1, "ease-in"], [.15, 90], [.15, 90, 0], [.85, 90, 0], [.85, 90, 1, "ease-out"], [1, 0])]],
  settings: ["gear", ["50% 50%", swing(22)]],
  camera: ["scan", ["50% 60%", [T("none"), T("scale(.88)", .3), T("scale(1.06)", .65), T("none")]]],
  cards: ["card", ["60% 100%", [T("rotate(-16deg)"), T("rotate(5deg)", .65), T("none")]], null],
  play: ["play", ["50% 50%", [{ transform: "translateX(-30%)", opacity: .2 }, { transform: "none", opacity: 1 }]]],
};
/** 任务名 -> 图标。 */
export const TASK_ICONS = {
  Startup: "home", Shop: "shop", Training: "ticket", MatchSkip: "mic", GradeFes: "crown", CollaboFes: "people", MissionStatus: "mission", MissionsClaim: "mission",
  ResourceRead: "items", Business: "business", PresentClaim: "present", WeeklyCheck: "mission", AutoProduce: "wing", WeeklyProduce: "wing", Stage283Auto: "arch", WingRun: "wing", HaloRun: "halo", Stage283Run: "arch",
  Diagnostics: "camera", ProduceDryRun: "play",
};
/** 页签 key -> 图标。 */
export const TAB_ICONS = { live: "play", s283: "arch", home: "home", tasks: "mission", resources: "items", knowhow: "book", logs: "mission", produce: "wing", settings: "settings" };

const missing = new Set();   // 本机没有图形文件的图标，之后直接画实心图标
/** 单色图标：每层一个遮罩。 */
export function ic(name, size = 22, cls = "") {
  const [fallback, ...parts] = ICONS[name] || ICONS.play, el = h("span", { class: `ic ${cls}`.trim(), "aria-hidden": "true", dataset: { icon: name } });
  if (el.style) Object.assign(el.style, { width: `${size}px`, height: `${size}px`, fontSize: `${size}px` });
  const plain = () => el.replaceChildren(glyph(fallback, { size }));
  if (!parts.length || missing.has(name) || typeof Image === "undefined") { plain(); return el; }
  parts.forEach((part, i) => {
    const layer = document.createElement("i"), src = `game-assets/glyphs/${name}_${i}.png`;
    layer.style.maskImage = `url("${src}")`;
    if (part) { layer.style.transformOrigin = part[0]; layer.frames = part[1]; if (part[2]) layer.style.opacity = "0"; }
    el.append(layer);
    if (!i) { const probe = new Image(); probe.onerror = () => { missing.add(name); plain(); }; probe.src = src; }
  });
  return el;
}
/** 任务图标；没有对应图形的任务显示名称首字。 */
export function taskIcon(state, name, { size = 24, cls = "" } = {}) {
  const key = TASK_ICONS[name];
  return h("span", { class: `task-icon${cls ? ` ${cls}` : ""}`, "aria-hidden": "true" }, key ? ic(key, size) : Array.from(taskName(state, name))[0] || "?");
}
export const tabIcon = (key) => (TAB_ICONS[key] ? ic(TAB_ICONS[key], 20, "tab-icon") : null);

/** 播放一次；上一次还没结束就不重播。 */
export function act(el, delay = 0) {
  if (!el || el.getAnimations?.({ subtree: true }).length) return;
  for (const g of el.children) if (g.frames) play(g, g.frames, g.frames.ms ? { duration: g.frames.ms, delay, easing: "linear" } : { duration: 520, delay, easing: "cubic-bezier(.3, .7, .3, 1)" });
}
/** 全站一次：指针移入或键盘聚焦到按钮 / 任务行，以及勾选任务时，播放其中的图标。 */
export function wireIcons() {
  const host = (n) => n?.closest?.("button, .task-row, .check-item, a");
  const go = (e) => { const el = host(e.target); if (el && el !== host(e.relatedTarget)) act(el.querySelector(".ic")); };
  document.addEventListener("pointerover", go);
  document.addEventListener("focusin", (e) => { if (e.target.matches?.(":focus-visible")) go(e); });
  document.addEventListener("change", (e) => {
    const row = e.target.checked && host(e.target), name = row?.dataset?.name;   // 勾选会重绘整行，等新图标出现再播放
    if (row) setTimeout(() => act((name ? document.querySelector(`.task-row[data-name="${name}"]`) : row)?.querySelector(".ic")), 30);
  });
}
