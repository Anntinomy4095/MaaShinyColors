// 自制矢量图：书封（代表色 + 短名）与组合图标，按游戏原图简化，任意尺寸都清晰。偶像头像仍用本机游戏素材，缺图时显示代表色底和短名。
import { h } from "./dom.js";
import { IDOL_UNITS } from "./knowhow-data.js";
const NS = "http://www.w3.org/2000/svg";
/** 描述式 SVG：[标签, 属性, [子节点…]]。 */
function svg(tag, attrs = {}, kids = []) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  for (const k of kids) el.append(Array.isArray(k) ? svg(...k) : k);
  return el;
}
const P = (d, fill, more = {}) => ["path", { d, fill, ...more }], ring = (d, stroke, w, more = {}) => ["path", { d, fill: "none", stroke, "stroke-width": w, "stroke-linecap": "round", "stroke-linejoin": "round", ...more }], disc = (cx, cy, r, fill) => ["circle", { cx, cy, r, fill }];
const star = (cx, cy, r, w = .22) => `M${cx} ${cy - r}L${cx + r * w} ${cy - r * w}L${cx + r} ${cy}L${cx + r * w} ${cy + r * w}L${cx} ${cy + r}L${cx - r * w} ${cy + r * w}L${cx - r} ${cy}L${cx - r * w} ${cy - r * w}Z`;
const dia = (x, y, r) => `M${x} ${y - r}L${x + r} ${y}L${x} ${y + r}L${x - r} ${y}Z`, PAPER = "#FFFFFF";
const EMBLEM = [
  [["g", { transform: "translate(16 16) rotate(-32)" }, [ring("M-14.5 0A14.5 4.6 0 0 1 14.5 0", "#E8BE2B", 2)]], disc(16, 16, 10.5, "#7A8B99"), P(star(15, 15, 7.5), "#FFE58A"), disc(20.6, 20.4, 1.2, "#FFE58A"), ["g", { transform: "translate(16 16) rotate(-32)" }, [ring("M-14.5 0A14.5 4.6 0 0 0 14.5 0", "#E8BE2B", 2)]]],
  [P("M16 1.5L30.5 16L16 30.5L1.5 16Z", "#8C5B9B"), ...[[16, 8.6], [8.6, 16], [16, 16], [23.4, 16], [16, 23.4]].map(([x, y]) => P(dia(x, y, 3.1), PAPER))],
  [disc(8.8, 8.6, 5.6, "#7CC52C"), P("M3 16.5H14.5V20H12.6L14 30H9.8L9 24L8 30H3.8L5 20H3Z", "#F6A32C"), P("M18.5 15.5H30V19H26.6V26H30V30H18V26H21.8V19H18.5Z", "#F0862A"), P("M20.5 1.5H28L24 8.2H28.4L15.6 21L18.6 12H14.6Z", "#FFD21F")],
  [["circle", { cx: 16, cy: 16, r: 13.4, fill: "none", stroke: "#D8437F", "stroke-width": 2.2 }], ...[0, 60, 120, 180, 240, 300].map((a) => ["ellipse", { cx: 16, cy: 9.6, rx: a % 120 ? 2.5 : 3.7, ry: 5.2, fill: a % 120 ? "#7C3A5C" : "#EC6A9C", transform: `rotate(${a} 16 16)` }]), disc(16, 16, 1.8, PAPER)],
  [disc(16, 16, 14, "#C5202B"), ring("M5 11.2H23.2L9.4 25", PAPER, 3.6, { "stroke-linecap": "butt", "stroke-linejoin": "miter" }), ring("M18.6 17.6L26 25", PAPER, 3.6, { "stroke-linecap": "butt" })],
  [["circle", { cx: 16, cy: 16, r: 9.6, fill: "none", stroke: "#3D54A8", "stroke-width": 7.2 }], ring("M4.6 4.6L27.4 27.4", PAPER, 5), ring("M4 4L28 28", "#3D54A8", 2.2)],
  [P("M10.4 2.5H21.6L29.5 10.4V21.6L21.6 29.5H10.4L2.5 21.6V10.4Z", "#0F8A6E"), P("M3.6 15.8C8 9.8 11.6 8 13.8 8C15 8 15.5 8.7 16 9.2C16.5 8.7 17 8 18.2 8C20.4 8 24 9.8 28.4 15.8C24 22 20 23.4 16 23.4C12 23.4 8 22 3.6 15.8Z", PAPER), P("M5.8 15.4C9.4 11.2 12 9.8 13.8 9.8C15 9.8 15.4 10.6 16 11.2C16.6 10.6 17 9.8 18.2 9.8C20 9.8 22.6 11.2 26.2 15.4C22.4 14.6 19 14.4 16 15.2C13 14.4 9.6 14.6 5.8 15.4Z", "#CE1B2C"), P("M6.6 17C10 16.4 13 16.6 16 17.2C19 16.6 22 16.4 25.4 17C22.4 20.4 19 21.6 16 21.6C13 21.6 9.6 20.4 6.6 17Z", "#CE1B2C"), P("M13.6 29.5V14.4A2.4 2.4 0 0 1 18.4 14.4V29.5Z", PAPER, { stroke: "#0F8A6E", "stroke-width": 1.2 })],
  [P("M16 9.6L20.4 1.6L20.9 10.2L30 5.4L23.6 13.4L31 16.2L23.8 18.6L28.6 27.6L20 22.4L17.4 30.6L13.4 22.8L4.4 28.6L8.6 19L1 17.4L8.4 13.6L2.6 4.4L12.2 10.2L12.6 3.8Z", "var(--unit-ink)")],
];
export const emblem = (i, size = 26) => svg("svg", { viewBox: "0 0 32 32", width: size, height: size, class: "emblem", "aria-hidden": "true" }, EMBLEM[i]);
const FULL = ["illumination STARS", "L'Antica", "放課後クライマックスガールズ", "アルストロメリア", "Straylight", "noctchill", "SHHis", "CoMETIK"];
export const unitName = (u) => FULL[IDOL_UNITS.findIndex(([n]) => n === u)];
/** 组合切换：八个组合图标排成一行，选中者带代表色边。toggle=true 时可再点取消。 */
export function unitBar(value, pick, toggle = false) {
  return h("div", { class: "units", role: "group", "aria-label": "组合", dataset: { key: "units" } }, IDOL_UNITS.map(([u], i) =>
    h("button", { type: "button", class: `unit u${i}${value === u ? " is-on" : ""}`, title: FULL[i], "aria-label": u, "aria-pressed": String(value === u), onclick: () => pick(toggle && value === u ? "" : u) }, emblem(i))));
}
// 偶像：[封面短名, 代表色]
const IDOL = { 櫻木真乃: ["真乃", "#F08FB4"], 風野灯織: ["灯織", "#144384"], 八宮めぐる: ["めぐる", "#F2C500"], 月岡恋鐘: ["恋鐘", "#F84CAD"], 田中摩美々: ["摩美々", "#A846FB"], 白瀬咲耶: ["咲耶", "#006047"], 三峰結華: ["結華", "#3B91C4"], 幽谷霧子: ["霧子", "#8CC4DC"],
  小宮果穂: ["果穂", "#E5461C"], 園田智代子: ["智代子", "#F93B90"], 西城樹里: ["樹里", "#FFC602"], 杜野凛世: ["凛世", "#89C3EB"], 有栖川夏葉: ["夏葉", "#72CC48"], 大崎甘奈: ["甘奈", "#F54275"], 大崎甜花: ["甜花", "#E75BEC"], 桑山千雪: ["千雪", "#C9C4CC"],
  芹沢あさひ: ["あさひ", "#F30100"], 黛冬優子: ["冬優子", "#4FCC20"], 和泉愛依: ["愛依", "#F01EE8"], 浅倉透: ["透", "#50D0D0"], 樋口円香: ["円香", "#BE1E3E"], 福丸小糸: ["小糸", "#7967C3"], 市川雛菜: ["雛菜", "#FFC639"],
  七草にちか: ["にちか", "#8CC2A2"], 緋田美琴: ["美琴", "#760F10"], 斑鳩ルカ: ["ルカ", "#33211A"], 鈴木羽那: ["羽那", "#DDA3C8"], 郁田はるき: ["はるき", "#E0C985"], "283プロ": ["283", "#5BB8DE"] };
export const IDOLS = Object.keys(IDOL);
export const idolColor = (idol) => (IDOL[idol] || ["", "#9A93A0"])[1];
// 事务所 Q 版立绘（本机 ui/game-assets/office/），顺序同上表；缺图时留代表色底和短名
const CHIBI = ["mano", "hiori", "meguru", "kogane", "mamimi", "sakuya", "yuika", "kiriko", "kaho", "chiyoko", "juri", "rinze", "natsuha", "amana", "tenka", "chiyuki", "asahi", "fuyuko", "mei", "toru", "madoka", "koito", "hinana", "nichika", "mikoto", "luca", "hana", "haruki"];
export function chibi(idol, cls = "") {
  const img = h("img", { class: `chibi ${cls}`.trim(), src: `game-assets/office/${CHIBI[IDOLS.indexOf(idol)]}.png`, alt: "" });
  img.onerror = () => img.replaceWith(h("span", { class: "chibi-text", lang: "ja" }, (IDOL[idol] || ["?"])[0]));
  return img;
}
/** 偶像圆形头像（游戏原图）；缺图时留代表色底和短名。 */
export function face(idol, cls = "") {
  const el = h("span", { class: `face ${cls}`.trim() }), img = h("img", { src: `game-assets/faces/${encodeURIComponent(idol)}.png`, alt: "" });
  img.onerror = () => img.replaceWith(h("span", { class: "chibi-text", lang: "ja" }, (IDOL[idol] || ["?"])[0]));
  el.append(img); el.style.setProperty("--c", idolColor(idol));
  return el;
}
const deep = (hex) => `#${[1, 3, 5].map((i, k) => Math.round(parseInt(hex.slice(i, i + 2), 16) * .52 + [29, 16, 38][k] * .48).toString(16).padStart(2, "0")).join("")}`;
/** 书封：代表色封面，名字写在白色书签纸上，字号按字数收在框内。mark = 中间书，右上加一条书签带。颜色写在图形里，放到任何页面或弹窗都一致。 */
export function bookCover(idol, mark = false) {
  const [name, color] = IDOL[idol] || ["", "#9A93A0"], dark = deep(color);
  return svg("svg", { viewBox: "0 0 46 50", class: "tome-img", "aria-hidden": "true" }, [
    P("M7 6H41.5A2 2 0 0 1 43.5 8V46.5A2 2 0 0 1 41.5 48.5H9.5L3 44Z", dark), P("M37 5L41.6 8.4V46.4H9.4L5 42.6H37Z", "#FBF8F2"), ring("M39.3 7V44.5H7.2", "#CFC8BD", .8),
    ["rect", { x: 2.5, y: 1.5, width: 35.5, height: 41.5, rx: 2, fill: color }], P("M4.5 1.5H7V43H4.5A2 2 0 0 1 2.5 41V3.5A2 2 0 0 1 4.5 1.5Z", dark),
    ["rect", { x: 9, y: 12.5, width: 27, height: 14, rx: 1.6, fill: "#FFFDF9" }], ring("M17 33.5H28M19.5 36.8H25.5", PAPER, 1.5, { "stroke-opacity": .85 }),
    ...(mark ? [P("M28 1.5H34V11.2L31 8.8L28 11.2Z", "#2E9BE6", { stroke: PAPER, "stroke-width": .9, "stroke-linejoin": "round" })] : []),
    ["text", { x: 22.5, y: 19.7, "font-size": [8, 10, 9.4, 7.6][[...name].length] || 6, "font-weight": 700, fill: deep(dark), "text-anchor": "middle", "dominant-baseline": "central", lang: "ja" }, [name]]]);
}

const STAR = "M0-1 .29-.4 .95-.31 .48.15 .59.81 0 .5-.59.81-.48.15-.95-.31-.29-.4Z", STARS = { 1: [[0, 0, 6]], 2: [[-4.1, 0, 4], [4.1, 0, 4]], 3: [[0, -3.7, 3.7], [-4, 3.2, 3.7], [4, 3.2, 3.7]] };
/** 主页的 Fes 参加权（对战券，中间一颗星）与体力（能量饮料）：与任务图标同一画法，单色实心、镂空细节，颜色跟随文字。 */
const BOLT = "M22.6 11.4L13.4 23H18.7L17 32L26.6 19.8H21.2Z";
const RES_ART = {
  fes: ["rotate(13 20 20)", "M10 1.5H30A3 3 0 0 1 33 4.5V26A2.2 2.2 0 0 0 33 30.4V35.5A3 3 0 0 1 30 38.5H10A3 3 0 0 1 7 35.5V30.4A2.2 2.2 0 0 0 7 26V4.5A3 3 0 0 1 10 1.5Z",
    [["path", { d: STAR, transform: "translate(20 14.6) scale(9)", fill: "#000", stroke: "#000", "stroke-width": .14, "stroke-linejoin": "round" }], ["path", { d: "M13 28.2H27.1", stroke: "#000", "stroke-width": 2.2, "stroke-linecap": "round", "stroke-dasharray": "0 4.7", fill: "none" }]]],
  stamina: ["rotate(17 20 20)", "M13 2H27L28.8 5.4H11.2ZM11 7.4H29L31.5 11V32.6L28.8 38H11.2L8.5 32.6V11Z", [["path", { d: BOLT, fill: "#000", stroke: "#000", "stroke-width": 1, "stroke-linejoin": "round" }]]],
};
export function resArt(id) {
  const [transform, body, cut] = RES_ART[id], mask = `res-cut-${id}`;
  return svg("svg", { viewBox: "0 0 40 40", class: "res-art", "aria-hidden": "true" }, [["mask", { id: mask, maskUnits: "userSpaceOnUse", x: 0, y: 0, width: 40, height: 40 }, [["rect", { width: 40, height: 40, fill: "#fff" }], ...cut]],
    ["g", { transform }, [["path", { d: body, fill: "currentColor", mask: `url(#${mask})` }]]]]);
}

/** 主页「本周」的应援棒：细长灯管、束环与带按钮的深色握把；亮灯时有一圈灯光。颜色与明暗由 page.css 按当天状态给。 */
export function penlight() {
  const box = (x, y, width, height, rx, cls) => ["rect", { class: cls, x, y, width, height, rx }];
  return svg("svg", { viewBox: "0 0 20 46", class: "stick", "aria-hidden": "true" }, [box(2.6, .6, 14.8, 29, 7.4, "pl-glow"), box(4.6, 2.6, 10.8, 26, 5.4, "pl-glow"), box(6.9, 5, 6.2, 23, 3.1, "pl-tube"), box(6.9, 17.5, 6.2, 10.5, 1, "pl-half"),
    box(8.5, 7.6, 1.3, 17, .65, "pl-shine"), box(5.8, 27.4, 8.4, 2.6, .9, "pl-grip"), box(6.5, 30.8, 7, 13.6, 2, "pl-grip"), ["circle", { class: "pl-key", cx: 10, cy: 34.4, r: 1.3 }]]);
}

/** 心得稀有度：1 至 3 颗小星；0 为未识别。 */
export function medal(n, text) {
  const el = document.createElement("span"); el.setAttribute("class", `medal r${n}`); el.setAttribute("role", "img"); el.setAttribute("aria-label", n ? `${n} 星` : "未识别");
  if (!n) { const b = document.createElement("b"); b.textContent = text; el.append(b); return el; }
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"); svg.setAttribute("viewBox", "-9 -9 18 18");
  for (const [x, y, k] of STARS[n]) { const p = document.createElementNS("http://www.w3.org/2000/svg", "path"); p.setAttribute("d", STAR); p.setAttribute("transform", `translate(${x} ${y}) scale(${k})`); svg.append(p); }
  el.append(svg); return el;
}
