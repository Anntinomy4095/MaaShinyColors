// 283 Stage 进行中的页面（2026-12-24 定稿）：托管模式（运行中页，run_live.stage283）与辅助模式（283 页，status.update.stage283）
// 共用一个版面，一屏放完。自上而下：模式与操作、当前位置、一张主卡（心得 → 得分 → 手牌与出法）、出牌策略。
// 两种数据先由 fromHost / fromLive 换算成同一形状，stagePage 只负责画。
import { h, symBtn, glyph, jaText } from "./dom.js";
import { glint, play as anim, calm } from "./motion.js";
import { medal } from "./idol-art.js";
import { effectTip, gameTip, insightTip, modeTip, styleTip } from "./tip.js";
import { liveStartProblems } from "./daily-panel.js";
import { GOAL, MARK_RE, REASON_LABEL, ROLE_TARGET, STYLE, cardOverride, directionLabel, orderGains, orderScore, rankLabel, stage283Model, strategyOf, workerBadge } from "./stage283-view.js";

const KIND = { sense: "感性", technique: "技巧", special: "特殊" };
const POS = { S: "ステラ", L: "ルーナ", O: "ソール", N: "ノヴァ" };
const FLAG = { x: "不可选", r: "再发动", w: "万能" };
const TIER = { success: "成功", great: "大成功" };
const ZONE = { available: "可用", active: "发动中", used: "已用", short: "精神不足" };
const VERDICT = { good: ["ok", "建议习得"], ok: ["", "可习得"], skip: ["", "不建议"], full: ["warn", "持有已满"] };
const PLACE = { battle_lesson: "课程", battle_stage: "舞台", week_board: "白板", jishuren: "自主练", card_pick: "选牌", result: "结算", formation: "编队", insight_list: "心得一览", popup: "弹窗" };
const fmt = (n) => Math.round(n).toLocaleString("en-US");

/** 心得说明拆成 [条件, 效果]：末尾的「技巧+30」「感性×1.8」是效果，前面是条件；没有数值的整句算效果（纯函数）。 */
export function insightEffects(short) {
  const out = [];
  for (const part of String(short || "").split(" · ").filter(Boolean)) {
    const m = /^(.*?)\s*((?:技巧|感性|感性倍率|(?:结束时)?经验|精神|换牌次数|确定次数|初始手牌|手牌上限|再发动|免费刷新)[+×−-][\d.]+%?)$/.exec(part);
    const [when, what] = m ? [m[1] || (m[2].startsWith("结束时") ? "结束时" : ""), m[2].replace(/^结束时/, "").replace(/([+×−-])/, " $1")] : ["", part];
    const same = when && out.length && out.at(-1)[0] === when;
    if (same) out.at(-1)[1] += `　${what}`; else out.push([when, what]);
  }
  return out;
}

const insightOf = (name, info = {}) => ({ name, zh: info.zh || null, stars: info.stars || 0, kind: info.kind || "special", short: info.short || "" });

/** 辅助模式：status.update.stage283 → 页面数据（纯函数）。 */
export function fromHost(host) {
  const m = stage283Model(host), b = m.battle, a = m.advice;
  const hand = (m.hand.length ? m.hand : []).map((c) => { const saved = cardOverride(c, m.overrides); return { ...c, hidden: c.position === null && c.rank === null, off: c.marks.includes("x"), marks: saved ? saved.marks : c.marks, read: c.marks, saved: Boolean(saved) }; });
  const own = m.selected, at = (cards) => cards.map((c) => hand.findIndex((x) => x.index === c.index)).filter((i) => i >= 0);
  const plays = a && a.cards.length ? [{ change: a.kind === "change", cards: at(a.cards), label: a.kind === "change" ? "换牌" : a.role || "出牌", points: a.kind === "change" ? null : a.expected, zone: a.zone },
    ...a.alternatives.map((p) => ({ cards: at(p.cards), label: p.role || "出牌", points: p.expected }))] : [];
  const same = own && plays[0] && !plays[0].change && own.cards.length === a.cards.length && own.cards.every((c) => a.cards.some((x) => x.index === c.index));
  return {
    mode: "assist", model: m, inside: m.inside === true, season: m.season, week: m.week, screen: m.screen,
    battle: b ? { turn: b.turn, turnMax: b.turnMax ?? 5, confirm: b.confirmLeft, change: b.changeLeft, mental: b.mental, zone: b.zone, target: b.target,
      judges: a?.outlook?.length ? a.outlook : b.multiplier?.value != null ? [{ turn: b.turn, attr: b.multiplier.attr, value: b.multiplier.value, known: true }] : [] } : null,
    hand, plays, own: own && !same ? { ...own, cards: at(own.cards), label: own.role || "出牌" } : null, locked: b?.lockedRole || null, orderRead: b?.orderRead === true,
    terms: a?.terms || null, gains: a?.gains || null, plan: a?.planTotal ?? null, omitted: a?.omitted || [], skill: a?.skill || null,
    why: a ? REASON_LABEL[a.reasonCode] || (a.roleTarget ? directionLabel(a.roleTarget, a.buildRole ?? m.buildRole) : null) : null,
    order: m.insightOrder, orderTerms: a && a.kind === "play" ? a.order : null, effect: m.screen === "battle_lesson" ? null : m.effect,
    insights: m.insights.map((name) => insightOf(name, m.insightInfo[name])), held: Math.max(m.insightCount ?? 0, m.insights.length), max: m.insightMax ?? 5,
    choices: m.choices.filter((n) => !m.insights.includes(n)).map((name) => insightOf(name, m.insightInfo[name])),
    learn: m.learn ? { ...insightOf(m.learn.name, { ...(m.insightInfo[m.learn.name] || {}), short: m.learn.short, zh: m.learn.zh }), verdict: m.learn.verdict, reason: m.learn.reason, gain: m.learn.gain } : null,
    strategy: m.strategy,
  };
}

/** 托管模式：cleanLive().stage283 → 页面数据（纯函数）。host 补上心得的中文名与说明。 */
export function fromLive(s, host, playLabel) {
  const m = stage283Model(host), b = s.battle, a = b?.advice;
  const play = (p) => ({ change: p.kind === "change", cards: p.cards, label: playLabel(p), points: p.kind === "change" ? null : p.points, zone: p.zone });
  return {
    mode: "auto", inside: true, season: s.season, week: s.week, screen: b ? (b.kind === "stage" ? "battle_stage" : "battle_lesson") : s.learn ? "jishuren" : null,
    battle: b ? { turn: b.turn, turnMax: b.turnMax ?? 5, confirm: b.confirmLeft, change: b.changeLeft, mental: b.mental, zone: b.zone, target: b.target,
      judges: a?.outlook?.length ? a.outlook : b.multiplier !== null ? [{ turn: b.turn, attr: b.attr, value: b.multiplier, known: true }] : [] } : null,
    hand: b ? b.hand.map((c, index) => ({ index, position: c.position, rank: c.rank, hidden: c.hidden, marks: c.marks || [], off: c.selectable === false || (c.marks || []).includes("x") })) : [],
    plays: b ? [a ? play(a) : null, ...b.alternatives.map(play)].filter((p) => p && p.cards.length) : [],
    terms: a?.terms || null, gains: a?.gains || null, plan: a?.planTotal ?? null, omitted: a?.omitted || [], skill: a?.skill || null,
    why: a ? REASON_LABEL[a.reasonCode] || (s.roleTarget || a.roleTarget ? directionLabel(a.roleTarget || s.roleTarget, a.buildRole || s.buildRole) : null) : null,
    insights: s.insights.map((i) => insightOf(i.name, { ...(m.insightInfo[i.name] || {}), ...Object.fromEntries(Object.entries(i).filter(([, v]) => v !== null)) })),
    held: Math.max(s.insightCount ?? 0, s.insights.length), max: s.insightMax ?? 5, choices: [],
    effect: b?.kind === "stage" || !b ? s.effect ?? null : null,
    learn: s.learn ? { ...insightOf(s.learn.name, { ...(m.insightInfo[s.learn.name] || {}), short: s.learn.short, zh: s.learn.zh }), verdict: s.learn.verdict, reason: s.learn.reason, gain: s.learn.gain } : null,
    strategy: strategyOf(host?.stage283?.strategy),
  };
}

const button = (cls, label, key, onclick, more = {}) => h("button", { type: "button", class: `btn ${cls}`.trim(), dataset: { focusKey: key }, onclick, ...more }, label);
const signature = (d) => JSON.stringify([d.mode, d.battle?.turn, d.battle?.confirm, d.hand.map((c) => [c.position, c.rank]), d.plays[0]?.cards]);

/** 数字从 0 走到结果；减弱动态时直接显示。 */
function countUp(el, n, delay) {
  if (!el || calm()) return;
  const t0 = performance.now() + delay;
  const step = (t) => {
    const k = Math.min(1, Math.max(0, (t - t0) / 420));
    el.textContent = `+${fmt(n * (1 - (1 - k) ** 3))}`;
    if (k < 1 && el.isConnected) requestAnimationFrame(step); else el.textContent = `+${fmt(n)}`;
  };
  requestAnimationFrame(step);
}

/** 手牌：点数用位置色，角标是附加效果；建议的牌抬起，其余变淡。 */
function handCard(c, { picked = null, onclick = null, on = false, own = false } = {}) {
  const tags = c.marks.map((m) => (m.startsWith("+t") ? ["t", `技${m.slice(2)}`] : m.startsWith("+s") ? ["s", `感${m.slice(2)}`] : m === "r" ? ["r", "↻"] : m === "w" ? ["w", "★"] : /^d\d/.test(m) ? ["d", rankLabel(Number(m.slice(1)))] : null)).filter(Boolean);
  return h(onclick ? "button" : "span", { type: onclick ? "button" : null, role: onclick ? null : "listitem",
    class: `pcard${c.hidden ? " is-back" : ` p-${c.position}`}${picked === true ? " is-pick" : picked === false ? " is-rest" : ""}${c.off ? " is-off" : ""}${on ? " is-on" : ""}${c.saved ? " is-fixed" : ""}${own ? " is-own" : ""}`,
    title: c.hidden ? "背面" : [POS[c.position], rankLabel(c.rank), c.off ? "不可选" : "", c.saved ? "已修正" : "", own ? "游戏中已选" : ""].filter(Boolean).join(" "),
    "aria-pressed": onclick ? String(on) : null, dataset: onclick ? { focusKey: `s283-hand-${c.index}` } : null, onclick },
  c.hidden ? null : h("b", { class: "num" }, rankLabel(c.rank)), c.hidden ? null : tags.map(([k, t]) => h("small", { class: `pmark m-${k}` }, t)));
}

/** 位置名用游戏里的颜色，其余文字不变。 */
const POS_WORD = /(\bStella\b|\bLuna\b|\bSol\b|\bNova\b|ステラ|ルーナ|ソール|ノヴァ)/;
const POS_KEY = { Stella: "S", Luna: "L", Sol: "O", Nova: "N", ステラ: "S", ルーナ: "L", ソール: "O", ノヴァ: "N" };
const posText = (value) => String(value).split(POS_WORD).filter(Boolean).map((part) => (POS_KEY[part] ? h("span", { class: `pos pos-${POS_KEY[part]}` }, part) : part));

/** 心得的一行：（位次、）星数（稀有度）、名称、条件与效果、本次加分，各列对齐；可习得与手动选择也用这一行。move = 推荐移到的位次。 */
function perk(x, { gain = null, onclick = null, open = null, key = null, no = null, move = null } = {}) {
  const lit = gain === null || gain.lit, fx = insightEffects(x.short);
  return h(onclick ? "button" : "div", { type: onclick ? "button" : null, class: `perk t-${x.kind}${lit ? " is-lit" : ""}`, "aria-expanded": open === null ? null : String(open),
    title: [x.name, x.short].filter(Boolean).join("\n"), dataset: { ...(key ? { focusKey: key } : {}), ...(gain?.points > 0 ? { gain: gain.points } : {}) }, onclick },
  no === null ? null : h("span", { class: "perk-no num" }, String(no)), medal(x.stars, "?"),
  h("span", { class: "perk-title" }, h("b", { class: "perk-name" }, x.zh ? posText(x.zh) : jaText(x.name)), move === null ? null : h("small", { class: "perk-to num", title: `推荐第 ${move} 位` }, `→${move}`)),
  h("span", { class: "perk-fx" }, fx.length ? fx.map(([when, what]) => [when ? h("small", {}, posText(when)) : null, h("b", { class: "num" }, posText(what))]) : h("small", {}, "—")),
  gain === null ? null : h("span", { class: `perk-gain num${gain.points > 0 ? "" : " is-none"}` }, gain.points > 0 ? `+${fmt(gain.points)}` : gain.text));
}
/** 某条心得在本次建议中的加分：{ points, lit, text }；后端没有给出时为 null（整列不显示）。 */
export function insightGain(x, d) {
  if (!d.battle || !d.gains) return null;
  if (d.omitted.includes(x.name)) return { points: 0, lit: false, text: "—" };
  const points = d.gains[x.name];
  if (typeof points !== "number") return { points: 0, lit: x.kind === "special", text: "" };
  return points > 0 ? { points, lit: true, text: "" } : { points: 0, lit: x.kind === "special", text: x.kind === "special" ? "" : "未触发" };
}

/** 试排：面板里换过的顺序；心得变化后作废。 */
const orderKey = (names) => JSON.stringify(names);
export function trialOrder(d, state) {
  const names = d.insights.map((x) => x.name), saved = state.s283Order;
  return saved?.key === orderKey(names) && saved.names.length === names.length && names.every((n) => saved.names.includes(n)) && saved.names.some((n, i) => n !== names[i]) ? saved.names : null;
}
/** 试排一行的内容：试排的得分与差值，或推荐顺序能多得的分数。 */
function orderLine(d, names, trial, { put, record }) {
  const terms = d.orderTerms;
  if (trial) {
    const score = terms ? orderScore(terms, trial) : null, diff = terms ? score - orderScore(terms, names) : 0;
    return [h("span", { class: "dim" }, "试排"), terms ? [h("b", { class: "num" }, fmt(score)), diff ? h("b", { class: `num order-diff${diff > 0 ? "" : " is-down"}` }, `${diff > 0 ? "+" : "−"}${fmt(Math.abs(diff))}`) : h("span", { class: "dim" }, "得分不变")] : null,
      record ? button("btn-small btn-text", "设为当前", "s283-order-record", record, { title: "识别的顺序与游戏不同时使用" }) : null, symBtn("undo", "", "还原", "s283-order-reset", () => put(null))];
  }
  return [h("span", { class: "dim" }, "推荐顺序"), terms?.gain > 0 ? h("b", { class: "num order-diff" }, `+${fmt(terms.gain)}`) : null,
    button("btn-small btn-text", "试排", "s283-order-try", () => put(d.order.recommended))];
}
/** 拖动换位：按住一行上下移动，其余行让位；松手后交给 drop(from, to)。移动时用 over(from, to) 更新试算。 */
function dragRows(ul, over, drop) {
  ul.addEventListener("pointerdown", (e) => {
    const li = e.target.closest?.(".perk")?.closest("li");
    if (e.button || !li || li.parentNode !== ul) return;
    const rows = [...ul.children], from = rows.indexOf(li), boxes = rows.map((r) => r.getBoundingClientRect()), y0 = e.clientY, own = boxes[from];
    let to = from, held = false;
    const move = (ev) => {
      if (ev.pointerId !== e.pointerId) return;
      if (!li.isConnected) return end();
      const dy = Math.min(boxes.at(-1).bottom - own.bottom, Math.max(boxes[0].top - own.top, ev.clientY - y0));
      if (!held) { if (Math.abs(ev.clientY - y0) < 5) return; held = true; ul.setPointerCapture?.(e.pointerId); ul.classList.add("is-dragging"); li.classList.add("is-held"); }
      // 上方的行看被拖行的上边，下方的行看下边，越过对方的中线就换位
      const next = boxes.reduce((n, b, i) => n + (i !== from && (i < from ? own.top : own.bottom) + dy > b.top + b.height / 2 ? 1 : 0), 0);
      li.style.transform = `translateY(${dy}px)`;
      rows.forEach((r, i) => { if (r !== li) r.style.transform = i > from && i <= next ? `translateY(${-own.height}px)` : i < from && i >= next ? `translateY(${own.height}px)` : ""; });
      if (next !== to) { to = next; over(from, to); }
    };
    const end = (ev) => {
      if (ev && ev.pointerId !== e.pointerId) return;
      for (const [type, fn] of [["pointermove", move], ["pointerup", end], ["pointercancel", end]]) removeEventListener(type, fn);
      ul.classList.remove("is-dragging"); li.classList.remove("is-held"); rows.forEach((r) => { r.style.transform = ""; });
      if (!held) return;
      const stop = (c) => { c.stopPropagation(); c.preventDefault(); };   // 松手带出的点击不展开该行
      ul.addEventListener("click", stop, { capture: true, once: true }); setTimeout(() => ul.removeEventListener("click", stop, { capture: true }));
      if (ev?.type === "pointerup" && to !== from) drop(from, to); else over(from, from);
    };
    for (const [type, fn] of [["pointermove", move], ["pointerup", end], ["pointercancel", end]]) addEventListener(type, fn);
  });
}
const moved = (names, from, to) => { const next = [...names]; next.splice(to, 0, next.splice(from, 1)[0]); return next; };

function insightPart(d, state, actions) {
  const assist = d.mode === "assist", send = (command, params) => actions.stage283Override?.(command, params), pick = (value) => actions.setS283Pick?.({ s283Insight: value });
  const unread = Math.max(0, d.held - d.insights.length), open = state.s283Insight, names = d.insights.map((x) => x.name);
  const movable = assist && !unread && names.length > 1 && d.order?.fixed !== true, trial = movable ? trialOrder(d, state) : null, shown = trial || names, want = movable && d.order?.changed ? d.order.recommended : null;
  const put = (next) => actions.setS283Pick?.({ s283Order: next ? { key: orderKey(names), names: next } : null });
  const record = d.orderRead ? null : () => { send("stage283.override.insight_order", { names: trial }); put(null); };
  const gains = trial && d.orderTerms && d.gains ? { ...d, gains: orderGains(d.orderTerms, d.gains, names, trial) } : d;
  if (!d.insights.length && !unread) return null;
  const row = (x, at) => {
    const on = open === x.name;
    const target = want ? want.indexOf(x.name) : at;
    return h("li", {}, perk(x, { gain: insightGain(x, gains), no: movable ? at + 1 : null, move: target === at ? null : target + 1, open: on, key: `s283-insight-${x.name}`, onclick: () => pick(on ? null : x.name) }),
      on ? h("div", { class: "row perk-more" }, h("small", { class: `kind-tag t-${x.kind}` }, KIND[x.kind]), h("span", { lang: "ja" }, x.name), h("span", { class: "push" }),
        movable && at > 0 ? symBtn("up", "", "上移", "s283-insight-up", () => put(moved(shown, at, at - 1))) : null,
        movable && at < names.length - 1 ? symBtn("chevron", "", "下移", "s283-insight-down", () => put(moved(shown, at, at + 1))) : null,
        assist ? symBtn("trash", "", "移除", "s283-insight-remove", () => { send("stage283.override.insight", { action: "remove", name: x.name }); pick(null); }) : null) : null);
  };
  const blank = (i) => {
    const key = `+${i}`, on = open === key, can = assist && d.choices.length > 0;
    return h("li", {}, h(can ? "button" : "div", { type: can ? "button" : null, class: "perk is-unread", "aria-expanded": can ? String(on) : null, dataset: can ? { focusKey: `s283-slot-${i}` } : null, onclick: can ? () => pick(on ? null : key) : null },
      medal(0, "?"), h("b", { class: "perk-name" }, "未识别"), h("span", { class: "perk-fx" }), can ? h("span", { class: "perk-act" }, glyph(on ? "up" : "plus", { size: 16 })) : null),
    on ? h("div", { class: "perk-more perks is-pool", role: "group", "aria-label": "选择心得" }, d.choices.map((y) => perk(y, { onclick: () => { send("stage283.override.insight", { action: "add", name: y.name }); pick(null); } }))) : null);
  };
  const free = Math.max(0, d.max - d.held), byName = new Map(d.insights.map((x) => [x.name, x]));
  const rows = h("ul", { class: `perks${movable ? " is-ordered" : ""}` }, shown.map((name, at) => row(byName.get(name), at)), Array.from({ length: unread }, (_, i) => blank(i)));
  const line = h("span", { class: "order-line", hidden: !trial && !want }, trial || want ? orderLine(d, names, trial, { put, record }) : null);
  const plain = h("span", { class: "push dim num", hidden: Boolean(trial || want) }, d.battle && d.gains ? "本次加分" : free ? `空位 ${free}` : "");
  if (movable) {
    dragRows(rows, (from, to) => {
      const next = moved(shown, from, to), now = next.some((n, i) => n !== names[i]) ? next : null;
      line.hidden = !now && !want; plain.hidden = !line.hidden; line.replaceChildren(...(now || want ? orderLine(d, names, now, { put, record }) : []).flat().filter(Boolean));
    }, (from, to) => put(moved(shown, from, to)));
  }
  return h("section", { class: "stage-perks", "aria-label": "心得" }, h("div", { class: "row part-head" }, h("h3", {}, "心得"), h("span", { class: "dim num" }, `${d.held}/${Math.max(d.max, d.held)}`), insightTip(),
    line, plain), rows);
}

/** 舞台效果：认识的效果是状态行上的短标签（effectTip）；不认识的没有短标签，在卡片里写原文。 */
function effectPart(d) {
  const e = d.effect;
  return h("section", { class: "stage-effect", "aria-label": "舞台效果" }, h("h3", {}, "舞台效果"), h("p", { title: e.ja }, posText(e.text)));
}

function scorePart(d) {
  const b = d.battle, t = b.target, gain = d.plays[0]?.points ?? null, goalKey = d.strategy.goal === "success" ? "success" : "great", top = Math.max(t?.great ?? 0, t?.success ?? 0, t?.current ?? 0);
  const pct = (n) => `${top > 0 ? Math.min(100, Math.max(0, (n / top) * 100)) : 0}%`, now = t?.current ?? null, next = (now ?? 0) + (gain ?? 0), goal = t?.[goalKey] ?? t?.great ?? t?.success ?? null;
  const out = [];
  if (t && top > 0) {
    const bar = h("i"), add = h("i", { class: "add" }), low = h("span", { class: "mark" }), name = h("small", { class: "num" }, `成功 ${fmt(t.success ?? 0)}`);
    bar.style.width = pct(now ?? 0); add.style.width = `${Math.max(0, parseFloat(pct(next)) - parseFloat(pct(now ?? 0)))}%`;
    if (t.success !== null) low.style.left = name.style.left = pct(t.success);
    out.push(h("div", { class: "row stage-score" }, h("span", { class: "yield-n num" }, now === null ? "—" : fmt(now)), gain === null ? null : h("b", { class: "num up" }, `+${fmt(gain)}`),
      goal === null ? null : h("span", { class: "push num" }, (now ?? 0) >= goal ? h("span", { class: "tag ok" }, `已达${TIER[goalKey]}`) : next >= goal ? h("span", { class: "tag ok" }, `可达${TIER[goalKey]}`) : h("span", { class: "dim" }, `距${TIER[goalKey]} ${fmt(goal - (now ?? 0))}`))),
    h("div", { class: "stage-bar" }, h("span", { class: "goal-bar" }, bar, add), t.success !== null && t.success < top ? [low, parseFloat(pct(t.success)) < 72 ? name : null] : null, t.great !== null ? h("small", { class: "num end" }, `大成功 ${fmt(t.great)}`) : null));
  }
  const cell = (value, label) => h("div", {}, h("b", { class: `num${value === ZONE.short ? " is-long" : ""}` }, value ?? "—"), h("small", {}, label)), one = b.judges.length === 1 ? b.judges[0] : null;
  out.push(h("div", { class: "stage-nums" }, cell(b.confirm, "确定"), cell(b.change, "换牌"), cell(b.mental === null ? null : fmt(b.mental), "精神"), b.zone ? cell(ZONE[b.zone] || "—", "Zone") : null,
    d.plan ? cell(`+${fmt(d.plan)}`, "后续预计") : null, one ? cell(`×${one.value}`, one.attr ? `评委 ${one.attr}` : "评委") : null));
  if (b.judges.length > 1) {
    out.push(h("div", { class: "row judges" }, h("span", { class: "dim" }, "评委"), b.judges.map((o, i) => h("span", { class: `judge${i ? "" : " is-now"}`, title: o.known ? null : "评委未定，按已知倍率估算" },
      h("small", { class: "num" }, `T${o.turn}`), o.attr ? h("b", { class: `a-${o.attr.toLowerCase()}` }, o.attr) : null, h("span", { class: "num" }, `${o.known ? "" : "≈"}×${o.value}`)))));
  }
  return h("section", { class: "stage-goal", "aria-label": "得分" }, out);
}

const ruleNum = (n) => (Number.isInteger(n) && n >= 1 && n <= 5 ? n : null);
function ruleOf(rules) {
  if (!Object.keys(rules).length) return { kind: "auto", n: null };
  if (ruleNum(rules.confirm_exact) !== null) return { kind: "exact", n: rules.confirm_exact };
  return ruleNum(rules.confirm_max) !== null ? { kind: "max", n: rules.confirm_max } : { kind: "none", n: null };
}
const ruleParams = (kind, n) => (kind === "auto" ? {} : kind === "none" ? { confirm_max: null, confirm_exact: null } : { confirm_max: kind === "max" ? n : null, confirm_exact: kind === "exact" ? n : null });

/** 辅助模式的修正：点中的牌的附加效果，以及出牌张数限制。 */
function fixPart(d, state, actions) {
  const m = d.model, send = (command, params) => actions.stage283Override?.(command, params), c = d.hand.find((x) => x.index === state.s283Card && !x.hidden) || null;
  const step = (label, value, key, down, up, canDown, canUp) => h("div", { class: "step", role: "group", "aria-label": label }, h("span", { class: "dim" }, label),
    h("button", { type: "button", class: "icon-btn", "aria-label": `${label}减少`, disabled: !canDown, dataset: { focusKey: `${key}-down` }, onclick: down }, "−"), h("b", { class: "num" }, value),
    h("button", { type: "button", class: "icon-btn", "aria-label": `${label}增加`, disabled: !canUp, dataset: { focusKey: `${key}-up` }, onclick: up }, "+"));
  const put = (marks) => send("stage283.override.card_mark", { index: c.index, position: c.position, rank: c.rank, marks });
  const family = (label, key, by, max, digits) => {
    const now = Number((c.marks.find((x) => x.startsWith(key)) || "").slice(key.length)) || 0;
    const to = (n) => { const v = Math.min(max, Math.max(0, Math.round(n * 10) / 10)), mark = v > 0 ? `${key}${digits ? v : Math.round(v)}` : null; if (!mark || MARK_RE.test(mark)) put([...c.marks.filter((x) => !(key === "d" ? /^d/.test(x) : x.startsWith(key))), ...(mark ? [mark] : [])]); };
    return step(label, key === "d" ? (now ? rankLabel(now) : "—") : now ? `+${now}` : "0", `s283-mark-${key}`, () => to(now - by), () => to(now + by), now > 0, now < max);
  };
  const rule = ruleOf(m.overrides.rules), n = rule.n ?? m.rules?.confirmExact ?? m.rules?.confirmMax ?? 5, setRule = (kind, k) => send("stage283.override.stage_rules", ruleParams(kind, k));
  return h("div", { class: "goal-edit stage-fix" }, h("div", { class: "row" }, h("b", {}, c ? `第 ${d.hand.indexOf(c) + 1} 张` : "修正识别"), c ? h("span", { class: "dim" }, posText(`${POS[c.position]} ${rankLabel(c.rank)}`)) : null, h("span", { class: "push" }),
    c?.saved ? symBtn("undo", "", "按识别", "s283-mark-reset", () => put(null)) : null, symBtn("check", "", "完成", "s283-fix-done", () => actions.setS283Pick?.({ s283Fix: false, s283Card: null }))),
  c ? [h("div", { class: "chip-row" }, Object.entries(FLAG).map(([k, t]) => h("button", { type: "button", class: `chip${c.marks.includes(k) ? " is-on" : ""}`, "aria-pressed": String(c.marks.includes(k)), dataset: { focusKey: `s283-mark-${k}` },
    onclick: () => put(c.marks.includes(k) ? c.marks.filter((x) => x !== k) : [...c.marks, k]) }, t))),
  h("div", { class: "steps" }, family("技巧", "+t", 10, 999, 0), family("感性", "+s", .5, 99.9, 1), family("双牌", "d", 1, 13, 0))] : null,
  h("div", { class: "set-row" }, h("span", {}, "出牌张数"), h("div", { class: "segmented uses", role: "radiogroup", "aria-label": "出牌张数" }, [["auto", "自动识别"], ["none", "不限"], ["max", "最多"], ["exact", "指定"]].map(([k, t]) =>
    h("button", { type: "button", role: "radio", class: `segment${rule.kind === k ? " is-selected" : ""}`, "aria-checked": String(rule.kind === k), dataset: { focusKey: `s283-rule-${k}` }, onclick: () => setRule(k, n) }, t)))),
  rule.kind === "max" || rule.kind === "exact" || m.overrides.count ? h("div", { class: "row fix-foot" }, rule.kind === "max" || rule.kind === "exact" ? step("张数", String(n), "s283-rule-n", () => setRule(rule.kind, n - 1), () => setRule(rule.kind, n + 1), n > 1, n < 5) : null,
    m.overrides.count ? symBtn("undo", "push", "全部还原", "s283-fix-clear", () => send("stage283.override.clear", {})) : null) : null);
}

/** 正在查看已选的牌（而不是建议）时，心得加分与算式都按已选的牌显示。 */
const ownShown = (d, state) => Boolean(d.own) && state.s283Alt?.at === "own" && state.s283Alt.key === signature(d);
/** 建议与已选两行，分数右对齐；点一行查看它的牌、算式与心得加分。 */
function duel(d, best, onOwn, pick) {
  const own = d.own, gap = own.after?.gap, diff = best.points === null ? null : own.points - best.points;
  const row = (key, on, label, tag, points, more) => h("button", { type: "button", class: `duel-row${on ? " is-on" : ""}`, "aria-pressed": String(on), dataset: { focusKey: `s283-duel-${key}` }, onclick: () => pick(key) },
    h("span", { class: "dim" }, label), tag, more, h("b", { class: "num duel-n" }, points));
  return h("div", { class: "duel", role: "group", "aria-label": "建议与已选的得分" },
    row("best", !onOwn, "建议", h("span", { class: `tag ${best.change ? "warn" : "violet"}` }, best.label), best.points === null ? "—" : fmt(best.points), h("span", { class: "push" })),
    row("own", onOwn, "已选", h("span", { class: `tag${own.legal ? "" : " warn"}` }, own.label), `${own.estimate ? "≈" : ""}${fmt(own.points)}`, [
      !own.legal ? h("span", { class: "dim" }, "不得分") : gap === 0 ? h("span", { class: "tag ok" }, `可达${TIER[own.after.tier] || "目标"}`) : gap > 0 ? h("span", { class: "dim num" }, `还差 ${fmt(gap)}`) : null,
      h("span", { class: "push" }), diff ? h("span", { class: `num order-diff${diff > 0 ? "" : " is-down"}` }, `${diff > 0 ? "+" : "−"}${fmt(Math.abs(diff))}`) : null]));
}

function playPart(d, state, actions) {
  if (!d.hand.length) return null;
  const assist = d.mode === "assist", key = signature(d), onOwn = ownShown(d, state), alt = state.s283Alt?.key === key && !onOwn ? state.s283Alt.at : 0, best = d.plays[0] || null, seen = onOwn ? d.own : d.plays[alt] || best, fixing = assist && state.s283Fix === true;
  const tap = (c) => (assist && !c.hidden && c.rank !== null ? () => actions.setS283Pick?.(fixing && state.s283Card === c.index ? { s283Fix: false, s283Card: null } : { s283Fix: true, s283Card: c.index }) : null);
  const now = d.battle.judges[0], terms = onOwn ? d.own.terms : seen === best ? d.terms : null, rest = d.plays.slice(1);
  const total = onOwn ? d.own.points : best?.points ?? null;
  return h("section", { class: "stage-hand", "aria-label": assist ? "建议出牌" : "本次出牌" },
    h("div", { class: "row sub-head" }, h("h3", {}, assist ? "建议出牌" : "本次出牌"), gameTip(assist), seen && !d.own ? h("span", { class: `tag ${seen.change ? "warn" : "violet"}` }, seen.label) : null, seen?.zone ? h("span", { class: "tag warn" }, "Zone") : null,
      d.skill ? h("span", { class: "tag ok", title: d.skill.text ? "出牌前发动" : "充能已满，点头像查看技能" }, `S${d.skill.slot} 技能${d.skill.text ? ` ${d.skill.text}` : "已充满"}`) : null, d.locked ? h("span", { class: "tag warn", title: "本场其他牌型不得分" }, `仅${d.locked}`) : null,
      assist && !best ? h("button", { type: "button", class: "tag warn is-link push", dataset: { focusKey: "s283-partial" }, title: d.model.missing.length ? `未读出：${d.model.missing.join("、")}` : null, onclick: () => actions.setS283Pick?.({ s283Fix: true, s283Card: null }) }, "识别不全，修正")
        : d.why ? h("span", { class: "dim push" }, d.why) : null),
    h("div", { class: "hand", role: "list", "aria-label": "手牌" }, d.hand.map((c, i) => handCard(c, { picked: seen ? seen.cards.includes(i) : null, on: fixing && state.s283Card === c.index, own: d.own?.cards.includes(i) === true, onclick: tap(c) }))),
    fixing ? fixPart(d, state, actions) : [
      d.own && best ? duel(d, best, onOwn, (which) => actions.setS283Pick?.({ s283Alt: which === "own" ? { key, at: "own" } : null })) : null,
      terms && now ? h("div", { class: "row tally num" }, [["技巧", terms.technique, "t-technique"], ["感性", terms.sense, "t-sense"], [now.attr || "评委", now.value], terms.zone > 1 ? ["Zone", terms.zone] : null].filter(Boolean)
        .flatMap(([t, n, k], i) => [i ? h("i", {}, "×") : null, h("span", { class: k || "" }, h("small", {}, t), h("b", {}, String(n)))]), h("i", {}, "="), h("b", { class: "tally-n" }, total === null ? "—" : fmt(total))) : null,
      onOwn && d.own.zonePoints ? h("p", { class: "dim num stage-skip" }, `开 Zone ${fmt(d.own.zonePoints)}`) : null,
      rest.length && !d.own ? h("div", { class: "row alts", role: "group", "aria-label": "其他出法" }, h("span", { class: "dim" }, "其他"), rest.map((p, i) => h("button", { type: "button", class: `alt${alt === i + 1 ? " is-on" : ""}`, "aria-pressed": String(alt === i + 1), dataset: { focusKey: `s283-alt-${i}` },
        onclick: () => actions.setS283Pick?.({ s283Alt: alt === i + 1 ? null : { key, at: i + 1 } }) }, p.label, p.points === null ? null : h("b", { class: "num" }, `+${fmt(p.points)}`)))) : null]);
}

function learnPart(d) {
  const x = d.learn, [tone, text] = VERDICT[x.verdict] || ["", ""];
  return h("section", { class: "stage-learn", "aria-label": "可习得心得" }, h("div", { class: "row part-head" }, h("h3", {}, "可习得心得"), text ? h("span", { class: `tag push ${tone}`.trim() }, text) : null), h("div", { class: "perks" }, perk(x)), x.reason ? h("p", { class: "dim stage-skip" }, x.reason) : null);
}

/** 出牌策略：一行三项；辅助模式可改，托管模式显示本局的设置。 */
function strategyPart(d, state, actions) {
  const s = d.strategy, auto = d.mode === "auto", items = [["牌型", "role_target", ROLE_TARGET], ["目标", "goal", GOAL], ["风格", "style", STYLE]];
  const set = (key, value) => { const next = { ...s, [key]: value }; actions.stage283Strategy?.(next.goal, next.style, next.role_target); };
  const pick = (label, key, list) => { const box = h("select", { class: "select select-compact", "aria-label": label, disabled: state.s283StrategyPending === true, dataset: { focusKey: `s283-${key}` }, onchange: () => set(key, box.value) }, list.map(([v, n]) => h("option", { value: v, selected: v === s[key] || null }, n))); return h("span", { class: "select-wrap" }, box); };
  return h("section", { class: "stage-part", "aria-label": "出牌策略" }, h("div", { class: "row part-head" }, h("h2", {}, "出牌策略"), auto ? null : styleTip()),
    h("div", { class: `plan${auto ? "" : " is-edit"}` }, items.map(([t, k, list]) => h("div", {}, h("small", {}, t), auto ? h("b", {}, list.find(([v]) => v === s[k])?.[1] || "—") : pick(t, k, list)))));
}

/** 顶部：模式切换与该模式的操作；切换沿用当前一局。 */
function topPart(d, state, actions, live) {
  const auto = d.mode === "auto", problems = state.s283StrategyPending ? ["正在保存策略"] : state.bridgeKind === "mock" ? [] : liveStartProblems(state), stopping = live?.state === "stopping" || state.run?.stopping === true;
  const running = auto && state.run?.active === true, can = auto ? running && !stopping : d.inside && !state.run?.active && !problems.length;
  const go = (mode) => { if (mode === d.mode || !can) return; if (mode === "assist") actions.switchStage283ToSemi?.(); else actions.startStage283?.({ allowSpend: false, fromSemi: true }); };
  return h("div", { class: "row stage-top" }, h("div", { class: "segmented run-kind", role: "radiogroup", "aria-label": "模式" }, [["auto", "托管模式"], ["assist", "辅助模式"]].map(([k, t]) => h("button", { type: "button", role: "radio", class: `segment${d.mode === k ? " is-selected" : ""}`, "aria-checked": String(d.mode === k),
    disabled: k !== d.mode && !can, title: k !== d.mode && !auto && problems.length ? problems[0] : null, dataset: { focusKey: k === "auto" ? "s283-to-auto" : "live-to-semi" }, onclick: () => go(k) }, t))), modeTip(), h("span", { class: "push" }),
  auto ? [running ? button("btn-small btn-stop", stopping ? "停止中…" : "停止", "live-stop", () => actions.stopRun?.("cooperative"), { disabled: stopping }) : null]
    : [d.model.supported ? h("button", { type: "button", class: `toggle${d.model.overlay ? " is-on" : ""}`, role: "switch", "aria-checked": String(d.model.overlay), title: "在游戏画面上标出建议出的牌", dataset: { focusKey: "s283-overlay" }, onclick: () => actions.stage283Overlay?.(!d.model.overlay) }, "标出建议牌", h("span", { class: "toggle-track" }, h("span", { class: "toggle-thumb" }))) : null,
      h("button", { type: "button", class: "icon-btn stage-close", title: "关闭", "aria-label": "关闭 283", dataset: { focusKey: "s283-close" }, onclick: () => actions.closeS283?.() }, "×")]);
}
function atPart(d, live, elapsed) {
  const auto = d.mode === "auto", badge = auto ? null : workerBadge(d.model), tones = { success: "ok", warning: "warn", danger: "warn" };
  const tag = auto ? h("span", { class: `state ${live?.stale || live?.state === "stopping" ? "warn" : "run"}` }, live?.stale ? "无更新" : { stopping: "停止中", starting: "准备" }[live?.state] || "运行中")
    : badge.resume ? h("button", { type: "button", class: `state is-link ${tones[badge.tone] || ""}`, title: badge.title, dataset: { focusKey: "s283-resume" }, onclick: () => d.resume?.() }, badge.label) : h("span", { class: `state ${tones[badge.tone] || ""}`.trim(), title: badge.title, role: "status" }, badge.label);
  const where = d.season !== null || d.week !== null ? [d.season !== null ? `第${d.season}季` : "", d.week !== null ? `第${d.week}周` : ""].filter(Boolean).join(" ") : null;
  const place = [d.effect?.short && d.battle ? null : PLACE[d.screen], d.battle?.turn != null ? `TURN ${d.battle.turn}/${d.battle.turnMax}` : null].filter(Boolean).join(" · ");
  return h("div", { class: "row stage-at" }, tag, where && d.inside ? h("b", { class: "num" }, where) : null, place && d.inside ? h("span", { class: "dim num" }, place) : null, d.inside && d.effect?.short ? effectTip(d.effect, posText(d.effect.text)) : null,
    d.model?.pending ? h("span", { class: "tag", title: "修正在下一帧生效" }, "待生效") : null, auto && elapsed ? h("span", { class: "dim num push", title: "已运行" }, h("span", { class: "live-elapsed" }, elapsed)) : null);
}

let fired = "";
/** 整个页面。live = 运行中页的模型（步骤、状态、用时），辅助模式不传。 */
export function stagePage(d, state, actions, { live = null, elapsed = null, step = "" } = {}) {
  d.resume = () => actions.stage283Watch?.(true);
  const root = h("div", { class: "stage", dataset: { mode: d.mode, inside: String(d.inside), worker: d.model ? (d.model.supported ? d.model.worker : "unsupported") : "" } });
  const fixing = d.mode === "assist" && state.s283Fix === true, badge = d.model ? workerBadge(d.model) : null;
  const byOwn = ownShown(d, state) ? { ...d, gains: d.own.gains, orderTerms: d.own.order } : d;
  const parts = d.inside ? [insightPart(byOwn, state, actions), d.effect && !d.effect.short ? effectPart(d) : null, d.battle ? scorePart(d) : null, d.battle ? playPart(d, state, actions) : null, d.learn ? learnPart(d) : null] : [];
  // 舞台外（营业、选课、转场）写当前步骤
  if (d.mode === "auto" && !d.battle && step) parts.unshift(h("section", { class: "stage-now" }, h("b", { "aria-live": "polite" }, step)));
  const card = parts.filter(Boolean).length ? h("div", { class: "stage-card" }, parts) : d.inside ? null
    : h("div", { class: "stage-card stage-wait" }, h("b", {}, d.model && !d.model.supported ? "需要在游戏窗口中使用" : badge?.resume ? badge.label : "等待 283 Stage 画面"), h("span", { class: "dim" }, badge?.resume ? badge.title : "进入后自动开始识别"));
  root.append(...[topPart(d, state, actions, live), atPart(d, live, elapsed), card, fixing || (!d.inside && d.mode === "assist") ? null : strategyPart(d, state, actions)].filter(Boolean));
  const key = signature(d);
  if (d.battle && d.plays.length && key !== fired) {   // 新的一手：生效的心得从上到下依次触发
    queueMicrotask(() => {
      root.querySelectorAll(".perk[data-gain]").forEach((row, i) => { const at = 260 + i * 200;
        setTimeout(() => row.isConnected && glint(row, 620), at); countUp(row.querySelector(".perk-gain"), Number(row.dataset.gain), at); });
      anim(root.querySelector(".stage-bar .add"), [{ transform: "scaleX(0)" }, { transform: "none" }], { duration: 420 });
    });
  }
  fired = key;
  return root;
}

/** 283 页签（辅助模式）的滚动区。 */
export function stage283View(state, actions) {
  return h("div", { class: "panel-scroll page", dataset: { scrollKey: "s283" } }, stagePage(fromHost(state.host), state, actions));
}
/** 画面内容的指纹：不变就不重画，识别进程每秒多次更新时不打断展开的内容。 */
export function stageKey(state) {
  return JSON.stringify([state.host?.stage283, state.s283Insight, state.s283Card, state.s283Fix, state.s283Alt, state.s283Order, state.s283StrategyPending, state.run?.active, state.run?.stopping]);
}
/** 正在选下拉项或看说明时不重画。 */
export const stageBusy = (root) => Boolean(root?.querySelector?.("select:open, .stage :popover-open, .perks.is-dragging"));

if (globalThis.customElements && !customElements.get?.("sc-s283-panel")) {
  customElements.define("sc-s283-panel", class extends HTMLElement {
    set data({ state, actions }) { this._key = stageKey(state); this.replaceChildren(stage283View(state, actions)); }
    /** 状态更新：内容有变化才重画，并保留滚动位置。 */
    tick(state, actions) {
      if (this._key === stageKey(state) || stageBusy(this)) return;
      const top = this.firstElementChild?.scrollTop || 0;
      this.data = { state, actions };
      if (this.firstElementChild) this.firstElementChild.scrollTop = top;
    }
  });
}
