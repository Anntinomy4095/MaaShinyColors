// 术语小提示：标题旁的「?」，点开一张小卡，用画面里同样的书、标签和格子当图例，每条一句话。点别处、Esc 或再点一次关闭。
import { h } from "./dom.js";
import { bookCover, medal } from "./idol-art.js";
/** body = 图例行 [图, 文字] 或任意元素。 */
export function hint(title, body, cls = "") {
  const card = h("div", { class: "tip-card", popover: "auto", role: "note" }, h("b", { class: "tip-title" }, title), body.map((x) => (Array.isArray(x) ? h("div", { class: "tip-row" }, h("span", { class: "tip-mark" }, x[0]), h("span", {}, x[1])) : x)));
  const ask = h("button", { type: "button", class: `tip-ask ${cls}`.trim(), "aria-label": `${title}说明` }, "?");
  ask.popoverTargetElement = card;
  return h("span", { class: "tip" }, ask, card);
}
const book = (idol, bars, mark = false) => h("span", { class: "tip-book" }, bookCover(idol, mark), h("span", { class: "tip-bars" }, bars.split("").map((c) => h("i", { class: { x: "off", "-": "gone" }[c] || `c${c}` }))));
const scene = (name, from, to, text) => h("section", { class: "tip-scene" }, h("div", { class: "tip-art", "aria-hidden": "true" }, from, h("i", { class: "tip-arrow" }), to), h("p", {}, h("b", {}, name), text));
const pips = (n) => h("i", { class: "pips" }, [0, 1, 2].map((i) => h("b", { class: i < n ? "on" : "" }))), tag = (text, tone = "") => h("small", { class: `tag ${tone}`.trim() }, text), plain = (text) => h("small", { class: "dim" }, text);

// 图例用 L'Antica：三本汇到結華；摩美々的杂项由霧子剥离
export const usesTip = () => hint("合书与剥离", [
  scene("合书", [book("月岡恋鐘", "1x2"), book("田中摩美々", "3x1"), book("白瀬咲耶", "24x")], book("三峰結華", "1234"), "以三本书进行 S.T.E.P.，将目标条目集中到一本新书。需剥离的书自动列入路线。"),
  scene("剥离", [book("田中摩美々", "1xx2x")], book("幽谷霧子", "1-2--"), "以一本书为对象进行 S.T.E.P.，保留选定条目，移除其余条目。结果随机，可能需要多次。")]);
export const routeTip = () => hint("路线", [
  [h("span", { class: "tome-gap num" }, "2"), "采集：书库缺少的条目，需先培育取得"],
  [bookCover("幽谷霧子", true), "剥离：移除一本书的多余条目"],
  [bookCover("白瀬咲耶", true), "中间书：后续步骤的材料，以书签标识"],
  [bookCover("三峰結華"), "成品：最终产出。目标超过 20 条时分为三本，条目互补"]], "is-route");
export const gainTip = (run, strip) => hint("条目标记", [
  ...(run === "halo" ? [[tag("本局可得", "sky"), "带入的书未含，本局培育可取得"]] : [[pips(3), "三本均含，最易继承"], [pips(1), "仅一本含有，可能未继承"]]),
  [tag("头", "violet"), "每本书的首条，必定继承"],
  ...(strip ? [] : [[tag("仅本局"), "本局生效，不写入新书"], [plain("缺"), "带入的书均未含，后附来源剧本"]]),
  ...(run === "halo" || strip ? [] : [[plain("21"), "单本条目上限，超出部分随机舍弃"], [plain("手动"), "Auto 会混入 ファンの声援，成品需手动培育"]])]);
export const booksTip = (strip) => hint("带入的书", [
  ...(strip ? [[tag("剥离对象", "sky"), "本次移除多余条目的书"], [tag("辅助"), "含有保留条目，用于提高继承机会"]] : []),
  [tag("推荐", "violet"), `自全书库选取，${strip ? "保留" : "目标"}条目多、多余条目少者优先`],
  [tag("编队内", "warn"), "与编队偶像同名，不可带入"],
  [h("span", { class: "entry k-me" }, plain("条目")), "着色为目标条目，数字为 Lv"]]);
export const goalsTip = () => hint("条目优先级", [
  [plain("必需"), "缺少时目标视为未完成"], [plain("优先"), "尽量取得，次于必需"], [plain("可选"), "不影响完成判定"], [plain("排除"), "选书时避开含有该条目的书"],
  [plain("3 本 Lv5"), "书库中的持有本数与最高 Lv"], [plain("同组已有"), "可相互替代的条目已有其一"]]);
// 283 Stage
const kindTag = (k, t) => h("small", { class: `kind-tag t-${k}` }, t), face = (cls, rank, mark) => h("span", { class: `pcard ${cls}` }, h("b", { class: "num" }, rank), mark ? h("small", { class: "pmark" }, mark) : null);
export const modeTip = () => hint("运行模式", [
  [plain("托管"), "Maa 自动出牌、排课，直至本局结束"], [plain("辅助"), "由玩家操作，Maa 识别画面并给出建议"], [plain("切换"), "随时可切换，沿用当前一局"]]);
export const insightTip = () => hint("心得", [
  h("div", { class: "formula" }, h("span", {}, "得分"), "=", kindTag("technique", "技巧"), "×", kindTag("sense", "感性"), "×", h("span", {}, "评委倍率")),
  [kindTag("technique", "技巧"), "提高基础分"], [kindTag("sense", "感性"), "提高倍数，多个 × 效果依次相乘"], [kindTag("special", "特殊"), "改变牌型判定、次数等规则"],
  [h("small", { class: "dim" }, "含同花"), "生效条件，未标注的始终生效"], [h("b", { class: "perk-gain num" }, "+90"), "本次加分，即没有该心得时少得的分数"], [h("small", { class: "perk-to num" }, "→2"), "推荐位次；拖动心得可试算得分"], [h("span", { class: "medal-row" }, [1, 2, 3].map((n) => medal(n))), "稀有度，由低到高"]]);
export const gameTip = (assist) => hint("牌面与次数", [
  [face("p-S", "A", "感4"), "计分时感性 +4，「技20」为技巧 +20"], [face("p-S", "6", "↻"), "再次发动该牌效果"], [face("p-L is-off", "9"), "本回合不可选"],
  [tag("Zone", "warn"), "消耗 200 精神，本次得分 ×1.5，每局限一次"], [plain("≈×3.5"), "评委未定，按已知倍率估算"], ...(assist ? [[plain("点选"), "点选手牌可修正识别结果"]] : [])]);
/** 舞台效果的短标签：点开看全文。 */
export function effectTip(e, body) {
  const card = h("div", { class: "tip-card is-short", popover: "auto", role: "note" }, h("p", {}, body));
  const ask = h("button", { type: "button", class: "state is-link effect-tag", title: e.text, "aria-label": `舞台效果：${e.text}` }, e.short);
  ask.popoverTargetElement = card;
  return h("span", { class: "tip" }, ask, card);
}
export const styleTip = () => hint("风格", [
  [plain("稳妥"), "Zone 与换牌仅用于达成「成功」"], [plain("均衡"), "最后一次确定时使用 Zone"], [plain("积极"), "可达成目标时使用 Zone，并提前换牌"]]);
