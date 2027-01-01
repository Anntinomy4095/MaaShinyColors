// 培育 → 「283 Stage」 (v0.2): full-auto & semi-auto entry aligned with W.I.N.G. settings. 目标 / 风格 share the host
// strategy (stage283.strategy.set) with the semi-auto 「283」 tab.
import { h, symBtn, icon, jaText } from "./dom.js";
import { foldSection, oneOpen, sectionDeck, STATUS_HINT } from "./common.js";
import { unitPicker } from "./choice.js";
import { liveStartProblems } from "./daily-panel.js";
import { stage283LoopReading } from "./display.js";
import { gameDay } from "./store.js";
import { noticeCard } from "./notice-card.js";
import { outcomeText } from "./outcomes.js";
import { anyCardArt } from "./game-assets.js";
import { liveIndicator } from "./task-panel.js";
import { ownedCards } from "./team-store.js";
import { openTeamCardPicker } from "./team-picker.js";
import { editOwnedCards, trainingLine, valueText } from "./team-field.js";
import { cleanTrainingHints } from "./team-proposal.js";
import { v2Block, replaceCard, resetTeamConstraints, signed } from "./team-v2-view.js";
import { GOAL, ROLE_TARGET, ROLE_TARGET_LABEL, STYLE, stage283Model, strategyOf, workerBadge } from "./stage283-view.js";

const STYLE_HREF = "styles/stage283.css";
export const MODE = [["auto", "托管模式"], ["semi", "辅助模式"]];
export const STAT = [["auto", "自动"], ["Vo", "Vo"], ["Da", "Da"], ["Vi", "Vi"]];
// 编队来源, same two-way choice as the W.I.N.G. page (team-field.js TEAM_MODES)
export const TEAM = [["auto", "自动编队"], ["unit", "指定编队"]];
export const RUNS = [[1, "1"], [2, "2"], [3, "3"], [4, "4"], [5, "5"]];
export const ROUTE = [[0, "默认"], [1, "1"], [2, "2"], [3, "3"], [4, "风险最小"]];
// ステージ選択 的限时活动舞台（游戏日，含首尾）：活动结束后这一行不再显示，按普通舞台开局
export const EVENT_STAGE = { from: "2027-01-01", to: "2027-01-29", name: "繋がる心" };
export const STAGE = [["normal", "普通"], ["event", `『${EVENT_STAGE.name}』`]];
export const eventStageOpen = (state) => {
  const day = gameDay(state.now ? new Date(state.now) : new Date());
  return EVENT_STAGE.from <= day && day <= EVENT_STAGE.to;
};
export const GROUPS = [1, 2, 3];
const TEAM_TIP = { auto: "按持有卡牌推荐编队，写入所选编队", unit: "用所选编队原样开局" };
// 风格 rules, in the tooltip only
const ROLE_TIP = Object.fromEntries(ROLE_TARGET.map(([k, , tip]) => [k, tip]));
const STYLE_TIP = {
  safe: "营业后至少保留 250 点精神，第三季起提高到 350 点。每次自主练最多刷新 1 次，舞台效果按可用经验重抽",
  balanced: "营业后至少保留 200 点精神，第三季起提高到 300 点。每次自主练最多刷新 3 次，舞台效果按可用经验重抽",
  bold: "营业后至少保留 150 点精神，第三季起提高到 250 点。每次自主练最多刷新 5 次，舞台效果按可用经验重抽",
};
const S283_TASK = "Stage283Auto";
const LAST_WARN_STATUSES = ["failed", "takeover", "uncertain", "guard_refused", "stopped"];

export function lastStage283Run(state) {
  return (state.runs || []).find((r) => r.mode === "supervised_stage283" && (r.tasks || []).some((t) => t.name === S283_TASK)) || null;
}

export function lastStage283RunLine(state, actions = {}) {
  const run = lastStage283Run(state);
  if (!run || (run.started_at && run.started_at === state.acks?.s283Run)) return null;
  const task = run.tasks.find((t) => t.name === S283_TASK);
  if (!LAST_WARN_STATUSES.includes(task?.status)) return null;
  const when = run.started_at ? new Date(run.started_at) : null;
  const at = when && !Number.isNaN(when.getTime()) ? `${when.getMonth() + 1}/${when.getDate()} ${String(when.getHours()).padStart(2, "0")}:${String(when.getMinutes()).padStart(2, "0")}` : "";
  const text = outcomeText(task?.reason, S283_TASK) || STATUS_HINT[task?.status] || "";
  const [tone, kind] = task.status === "failed" ? ["danger", "失败"] : task.status === "stopped" ? ["warn", "已停止"] : task.status === "takeover" ? ["warn", "中断"] : ["warn", "上次"];
  const extra = actions.openLogs ? [h("button", { type: "button", class: "link", onclick: () => actions.openLogs(S283_TASK) }, "日志")] : [];
  const card = noticeCard([{ tone, kind, text: `上次${at ? ` ${at}` : ""}${text ? ` · ${text}` : ""}`, extra }], {
    label: "上次 283 Stage 结果",
    onClose: () => actions.dismissS283Run?.(run.started_at),
  });
  return h("div", { class: "task-attention s283a-last-notice page" }, card);
}
export const AUTO_READY = true;

export function autoModel(state) {
  const saved = state.prefs?.stage283_auto || {};
  const mode = MODE.some(([k]) => k === saved.mode) ? saved.mode : "auto";
  const slot = Number.isInteger(saved.slot) && saved.slot >= 1 && saved.slot <= 10 ? saved.slot : 1;
  const stat = STAT.some(([k]) => k === saved.stat) ? saved.stat : "auto";
  const team = TEAM.some(([k]) => k === saved.team) ? saved.team : "unit";
  const runs = Number.isInteger(saved.runs) && saved.runs >= 1 && saved.runs <= 5 ? saved.runs : 1;
  const route = Number.isInteger(saved.route) && saved.route >= 0 && saved.route <= 4 ? saved.route : 0;
  const groups = Array.isArray(saved.groups)
    ? [...new Set(saved.groups.filter((g) => Number.isInteger(g) && g >= 1 && g <= 3))].sort((a, b) => a - b)
    : [];
  const p = /^1\d{9}$/.test(saved.p) ? saved.p : "";   // 自动编队的 P 卡；空 = 由推荐选择
  // 自动编队里选用的一队（P + 4 张 S）；空 = 综合推荐
  const pick = Array.isArray(saved.pick) && saved.pick.length === 5 && saved.pick.every((id) => /^[12]\d{9}$/.test(id)) ? saved.pick : null;
  const stage = saved.stage === "event" ? "event" : "normal";
  return { mode, slot, stat, team, p, pick, runs, route, ...(stage === "event" ? { stage } : {}), groups, ...strategyOf(state.host?.stage283?.strategy) };
}

/**
 * Compute a lightweight cache key for owned_cards + recommendation settings.
 * Pure display key; no card scoring happens in JS.
 */
export function teamPreviewKey(ownedCards, stat = "auto", slot = 1, roleTarget = "auto", librarySeq = 0, pCard = "", pick = null) {
  const p = Array.isArray(ownedCards?.p) ? [...ownedCards.p].sort().join(",") : "";
  const s = Array.isArray(ownedCards?.s) ? [...ownedCards.s].sort().join(",") : "";
  const details = ownedCards?.details && typeof ownedCards.details === "object"
    ? Object.keys(ownedCards.details).sort().map((k) => {
      const r = ownedCards.details[k] || {};
      return `${k}:${r.level ?? ""}:${r.limit_break ?? ""}`;
    }).join(",")
    : "";
  return `${stat}|${slot}|${roleTarget}|${pCard || "auto"}|${librarySeq}|${p}|${s}|${details}|${(pick || []).join(",")}`;
}

/**
 * Pure display adapter for Python's unified ``stage283.team.preview`` result.
 * Enriches card IDs with local art/title metadata only; NEVER ranks or estimates levels in JS.
 */
function cardEvidence(row) {
  const hints = [];
  if (row?.level > 0) hints.push(row.level_source === "cap" ? `估计上限 Lv.${row.level}` : `Lv.${row.level}`);
  if (row?.series) hints.push(row.series);
  const bonus = row?.bonus || row?.bonus_estimate;
  const axes = ["Vo", "Da", "Vi"];
  if (bonus && axes.every((a) => Number.isInteger(bonus[a]))) {
    hints.push(axes.map((a) => `${a} +${bonus[a]}%`).join("  "));
  }
  const skill = row?.skill;
  const trigger = { one_pair: "一对", two_pair: "两对", three_kind: "三条", full_house: "葫芦",
    flush: "同花", straight: "顺子", change: "换牌", confirm: "出牌" }[skill?.condition];
  const effects = { "メンタル": "精神", "変更": "换牌次数", "経験": "经验",
    "+テクニック": "技巧", "+センス": "感性", "×センス": "感性倍率" };
  if (trigger && effects[skill?.tag]) {
    const effect = skill.tag === "×センス" ? "感性 ×" : effects[skill.tag] + " +";
    hints.push(`${skill.display_max ? "领队满级 · " : ""}${trigger} ${skill.threshold} 次 · ${effect}${skill.amount}`);
  } else if (effects[row?.skill_tag]) {
    hints.push(`支援技能 · ${effects[row.skill_tag]}`);
  }
  return hints.join("\n");
}

/** 卡图下的短句：主属性加成（实读或按卡种与练度算出的百分比，都没有时写特长），然后是舞台技能的作用；没有依据就不写（纯函数）。 */
export function cardLines(row, attr) {
  const skill = row?.skill, tag = skill?.tag || row?.skill_tag, n = Number.isFinite(skill?.amount) && !skill.display_max ? skill.amount : null;
  const known = row?.bonus || row?.bonus_estimate;
  const bonus = attr && Number.isInteger(known?.[attr]) ? known[attr] : null;
  const first = bonus !== null ? (bonus > 0 ? `${attr} +${bonus}%` : "") : attr && (row?.specialty || []).includes?.(attr) ? `${attr} 特长` : "";
  const what = { "メンタル": ["回复精神", "精神 +"], "経験": ["增加经验", "经验 +"], "変更": ["增加换牌", "换牌 +"], "+テクニック": ["提高技巧", "技巧 +"], "+センス": ["提高感性", "感性 +"], "×センス": ["提高感性", "感性 ×"] }[tag];
  return [first, what ? (n === null ? what[0] : `${what[1]}${n}`) : ""].filter(Boolean);
}

export function previewStage283Team(result) {
  if (!result || typeof result !== "object") {
    return { status: "empty", mainAttr: null, pCard: null, sCards: [], version: null, reason: "请先同步持有卡牌" };
  }
  const status = result.status;
  if (status === "loading") {
    return { status: "loading", mainAttr: null, pCard: null, sCards: [], version: null, reason: "计算中…" };
  }
  if (status !== "ok") {
    return {
      status: status === "rejected" ? "rejected" : "empty",
      mainAttr: result.main_attr || null,
      pCard: null,
      sCards: [],
      version: result.version || null,
      reason: result.reason || (status === "rejected" ? "暂无可用推荐编队" : "请先同步持有卡牌"),
    };
  }
  const shape = (rawId) => {
    const id = String(rawId || "");
    const art = anyCardArt(id);
    const meta = result.slots && typeof result.slots === "object"
      ? Object.values(result.slots).find((x) => x && String(x.id) === id)
      : null;
    return {
      id,
      idol: art?.idol || meta?.idol || id,
      title: art?.title || meta?.name || "",
      rarity: art?.rarity || meta?.rarity || "",
      evidence: cardEvidence(result.evidence?.[id]),
      level: result.evidence?.[id]?.level > 0 ? result.evidence[id].level : null,
      lines: cardLines(result.evidence?.[id], result.main_attr),
      src: art?.src || null,
    };
  };
  const sIds = Array.isArray(result.s_cards) ? result.s_cards : [];
  if (!result.p_card || sIds.length !== 4) {
    return { status: "rejected", mainAttr: result.main_attr || null, pCard: null, sCards: [], version: result.version || null, reason: "推荐结果不完整" };
  }
  const notes = Array.isArray(result.notes) ? result.notes : [];
  return {
    status: "ok",
    mainAttr: result.main_attr || null,
    attrSource: result.attr_source || null,
    rankingBasis: result.ranking_basis || null,
    version: result.version || null,
    notes,
    pCard: shape(result.p_card),
    sCards: sIds.map(shape),
    reason: "",
  };
}

const FOLD = { strategy: "s283a-strategy", team: "s283a-team", assist: "s283a-assist" };

/** Same controls as the W.I.N.G. settings: a segmented strip per choice. */
function seg(label, options, value, pick, key, tips = {}, disabled = false) {
  return h("div", { class: "segmented text-seg s283a-seg", role: "radiogroup", "aria-label": label }, options.map(([k, text]) =>
    h("button", { type: "button", class: `segment${value === k ? " is-selected" : ""}`, role: "radio", "aria-checked": String(value === k),
      title: tips[k] || null, disabled, dataset: { focusKey: `s283a-${key}-${k}` }, onclick: () => { if (!disabled && value !== k) pick(k); } }, h("span", {}, jaText(text)))));
}

/** One settings line, the same grid as the W.I.N.G. 编队 lines (team.css .team-line). */
function line(label, ...controls) {
  return h("div", { class: "team-line" }, h("span", { class: "team-line-label", text: label }),
    h("div", { class: "team-line-body" }, h("div", { class: "team-line-head" }, controls.filter(Boolean))));
}

function openFold(from, key) {
  const fold = from?.closest?.(".wing-panel, .panel-scroll")?.querySelector?.(`details[data-fold="${key}"]`);
  if (!fold) return;
  fold.open = true;
  fold.scrollIntoView?.({ block: "start", behavior: "smooth" });
}

const members = (team) => (team?.p_card && team.s_cards?.length === 4 ? [team.p_card, ...team.s_cards] : null);
const sameCards = (a, b) => Boolean(a && b) && a.length === b.length && a.every((id) => b.includes(id));

/**
 * The advisor's answer in the shape of the shared recommendation display (team-v2-view.js `v2Block`):
 * {proposal, top, hints, best}. `top` is the shown team: the recommended one, or the one the player chose (pure).
 */
export function stage283Proposal(result) {
  const shown = members(result);
  if (result?.status !== "ok" || !shown) return null;
  const more = result.more || {}, best = members(more.best) || shown, primary = more.best?.main_attr || result.main_attr || "";
  const swaps = (Array.isArray(more.alternatives) ? more.alternatives : []).flatMap((a, i) => {
    const cards = members(a);
    if (!cards) return [];
    const items = [a.kind === "attr" ? `${a.main_attr} 补正 +${a.bonus}%` : a.bonus_delta ? `${a.main_attr} 补正 ${signed(a.bonus_delta)}%` : "",
      a.cap_delta ? `上限 ${signed(a.cap_delta)}` : ""].filter(Boolean);
    return [{ id: `alt-${i}`, whole: a.kind !== "swap", label: a.kind === "attr" ? `${a.main_attr} 编队` : anyCardArt(cards[0])?.idol || "P", primary: a.main_attr || primary,
      swap: { out: best.filter((id) => !cards.includes(id)), in: cards.filter((id) => !best.includes(id)) },
      scoreDelta: Number.isFinite(a.score_delta) ? a.score_delta : null, gains: [], losses: [], items, text: "", proposal: { p_card: a.p_card, s_cards: a.s_cards } }];
  });
  const main = sameCards(shown, best), alt = swaps.find((a) => sameCards(members(a.proposal), shown));
  return { best, hints: cleanTrainingHints(more.training_hints),
    proposal: { primary, v2: { score: more.best?.score ?? result.score, optimal: null, reasons: [], roles: {}, risk: null, swaps } },
    top: { id: main ? "main" : alt?.id || "own", main, primary: result.main_attr || primary, score: result.score,
      reasons: alt ? [...(alt.scoreDelta ? [`评分 ${signed(alt.scoreDelta)}`] : []), ...alt.items] : [], proposal: { p_card: result.p_card, s_cards: result.s_cards } } };
}


/** 「推荐编队」 row: the same display as W.I.N.G. (v2Block, 训练后可加入推荐); only the numbers come from the 283 algorithm. */
function recommendLines({ state, actions, preview, data, busy, disabled, pick, refresh, usePick, search, pickP }) {
  const reload = symBtn("refresh", "", busy ? "推荐中…" : preview.status === "rejected" ? "重试" : "重新推荐", "s283a-preview-refresh", refresh, { disabled: disabled || busy, busy });
  const back = pick && preview.status !== "ok" && !busy ? h("button", { class: "btn btn-small", type: "button", disabled, dataset: { focusKey: "s283a-preview-best" }, onclick: () => usePick(null) }, "综合推荐") : null;
  const view = stage283Proposal(data);
  if (!view) return [line("推荐编队", valueText(busy ? "推荐中…" : preview.reason, busy ? "" : "is-warn"), back, reload)];
  const { proposal, top, hints } = view, owned = ownedCards(state), cards = [preview.pCard, ...preview.sCards];
  const describe = (id) => {
    const card = cards.find((c) => c.id === id);
    return { lines: card.lines.map((text, i) => ({ text, gain: i === 0 })), tip: card.evidence, detail: owned.details?.[id] || (card.level ? { level: card.level } : null) };
  };
  const replace = ({ id, index }) => {
    if (index === 0) { pickP(); return; }
    const shown = members(top.proposal);
    openTeamCardPicker({ kind: "S", slotLabel: "S", slot: "s283", value: id, used: Object.fromEntries(shown.filter((x) => x !== id).map((x) => [x, x === shown[0] ? "P" : "S"])),
      owned: new Set(owned.s), editOwned: () => editOwnedCards(state, actions, "S"), goResources: actions.setTab ? () => actions.setTab("resources") : null,
      onSelect: (next) => { if (next !== id) search(replaceCard(id, next, "s283")); } });
  };
  return [
    line("推荐编队", valueText(top.main ? "综合推荐" : top.id === "own" ? "自选" : "备选"), busy ? h("span", { class: "team-line-text muted", role: "status", text: "推荐中…" }) : null, reload),
    h("div", { class: "s283a-preview", role: "group", "aria-label": "推荐编队", dataset: { focusKey: "s283a-preview" } },
      v2Block({ proposal, top, owned, focusKey: "s283a-preview", disabled: disabled || busy, canRecalc: Boolean(actions.stage283TeamSearch), describe, scope: "s283",
        onUse: (alt) => usePick(members(alt.proposal)), onBack: () => usePick(null), onRecalc: search, onReplace: replace, rerender: () => actions.repaint?.() })),
    top.main && hints.length ? trainingLine(hints, { state, actions, disabled, focusKey: "s283a-preview" }) : null,
  ].filter(Boolean);
}

/**
 * 培育 → 283 Stage, laid out like W.I.N.G.: summary card (编队 · 目标 · 风格), mode switch (托管模式 | 辅助模式),
 * shared 出牌策略 fold, and either 编队与主属性 (auto) or 画面辅助 (semi).
 */
export function stage283AutoView(state, actions) {
  if (typeof document !== "undefined" && document.head && !document.querySelector(`link[href="${STYLE_HREF}"]`)) {
    document.head.append(h("link", { rel: "stylesheet", href: STYLE_HREF }));
  }
  const m = autoModel(state);
  const save = (patch) => actions.setPref?.("stage283_auto", {
    mode: m.mode, slot: m.slot, stat: m.stat, team: m.team, ...(m.p ? { p: m.p } : {}), ...(m.pick ? { pick: m.pick } : {}), runs: m.runs, route: m.route, ...(m.stage ? { stage: m.stage } : {}), groups: m.groups, ...patch,
  });
  /** P 偶像：持有的 P 卡，或「自动」（由推荐选择）。 */
  const pickP = () => openTeamCardPicker({ kind: "P", slotLabel: "P 偶像", value: m.p, owned: new Set(ownedCards(state).p),
    clear: { name: "自动", sub: "由推荐选择", tip: "从持有的 P 卡中选择评分最高的一队" },
    editOwned: () => editOwnedCards(state, actions, "P"), goResources: actions.setTab ? () => actions.setTab("resources") : null,
    onSelect: (id) => { resetTeamConstraints("s283"); save({ team: "auto", p: id || undefined, pick: undefined }); } });
  const semi = m.mode === "semi";
  const autoTeam = !semi && m.team === "auto";
  const teamText = autoTeam ? `自动编队 · 编队 ${m.slot}` : `编队 ${m.slot}`;
  const strategy = (goal, style, role_target) => actions.stage283Strategy?.(goal, style, role_target);
  const statLabel = STAT.find(([k]) => k === m.stat)[1];
  const roleLabel = ROLE_TARGET_LABEL[m.role_target] || "自动";
  const goalLabel = GOAL.find(([k]) => k === m.goal)[1];
  const styleLabel = STYLE.find(([k]) => k === m.style)[1];
  const statText = m.stat === "auto" ? "主属性 自动" : `主属性 ${statLabel}`;
  const units = Array.from({ length: 10 }, (_, i) => [String(i + 1), String(i + 1), `编队 ${i + 1}`]);
  let autoPreview = null;
  let recommend = null;
  if (autoTeam) {
    const pKey = teamPreviewKey(state.prefs?.owned_cards, m.stat, m.slot, m.role_target, state.host?.card_library?.finished_seq, m.p, m.pick);
    const cached = state.s283TeamPreview;
    const ask = { stat: m.stat, slot: m.slot, role_target: m.role_target };
    const refresh = () => actions.stage283TeamPreview?.({ ...ask, p_card: m.p || "auto", ...(m.pick ? { pick: m.pick } : {}), key: pKey });
    if (cached?.key !== pKey && state.s283TeamPreviewInflight !== pKey && !state.s283TeamSearch) refresh();
    // The previous team stays on screen (locked) while another one is computed.
    const busy = cached?.key !== pKey, data = cached?.data && (!busy || cached.data.status === "ok") ? cached.data : { status: "loading" };
    autoPreview = previewStage283Team(data);
    /** 锁定 / 排除 / 替换：算出的一队存为所选编队；锁定或排除 P 卡时由推荐选择 P。 */
    const search = async ({ lock, exclude }) => {
      const free = [...lock, ...exclude].some((id) => id[0] === "1" && (lock.includes(id) ? id !== m.p : id === m.p));
      const found = await actions.stage283TeamSearch?.({ ...ask, p_card: !m.p || free ? "auto" : m.p, lock, exclude });
      const view = stage283Proposal(found);
      if (view) save({ p: free ? undefined : m.p || undefined, pick: view.top.main ? undefined : members(view.top.proposal) });
    };
    recommend = recommendLines({ state, actions, preview: autoPreview, data, busy, disabled: state.run?.active === true, pick: m.pick, refresh, search,
      usePick: (cards) => { if (!cards) resetTeamConstraints("s283"); save({ pick: cards || undefined }); }, pickP });
  }
  const go = (key) => (event) => openFold(event?.currentTarget, key);
  const fact = (key, text, title) => h("button", { class: "wing-fact", type: "button", title, dataset: { focusKey: `s283a-fact-${key}` },
    onclick: go(key === "stat" || key === "runs" || key === "stage" || key === "route" || key === "groups" ? (semi ? FOLD.assist : FOLD.team) : FOLD.strategy) }, text);
  const autoFacts = [
    fact("stat", statText, "主属性"),
    h("span", { class: "wing-hero-sep", "aria-hidden": "true", text: "·" }),
    fact("runs", `${m.runs} 局`, "局数"),
    ...(m.stage && eventStageOpen(state) ? [h("span", { class: "wing-hero-sep", "aria-hidden": "true", text: "·" }), fact("stage", jaText(STAGE[1][1]), "活动舞台")] : []),
    ...(m.route > 0 ? [h("span", { class: "wing-hero-sep", "aria-hidden": "true", text: "·" }), fact("route", `路线 ${ROUTE.find(([k]) => k === m.route)[1]}`, "内容选择路线")] : []),
    ...(m.groups.length ? [h("span", { class: "wing-hero-sep", "aria-hidden": "true", text: "·" }), fact("groups", `分组 ${m.groups.join("/")}`, "结算分组")] : []),
  ];
  const pCard = autoTeam ? m.pick?.[0] || m.p || (autoPreview?.status === "ok" ? autoPreview.pCard.id : "") : "";
  const art = pCard ? anyCardArt(pCard) : null;
  const running = state.run?.active === true;
  const lead = autoTeam
    ? h("button", { class: "wing-hero-p", type: "button", title: m.p ? "更换 P 偶像" : "选择 P 偶像", disabled: running, "aria-haspopup": "dialog", dataset: { focusKey: "s283a-pick-p" }, onclick: pickP },
      h("span", { class: `wing-hero-thumb${art ? ` rar-${String(art.rarity || "").toLowerCase()}` : " is-empty"}`, "aria-hidden": "true" },
        art ? h("img", { src: art.src, alt: "", width: "52", height: "52", draggable: "false", decoding: "async" }) : icon("plus", { size: 20 })))
    : h("button", { class: "wing-hero-p", type: "button", title: semi ? "画面辅助" : teamText, dataset: { focusKey: "s283a-fact-unit" }, onclick: go(semi ? FOLD.assist : FOLD.team) },
      h("span", { class: "wing-hero-thumb s283a-unit", "aria-hidden": "true" },
        h("span", { class: "s283a-unit-key", text: semi ? "辅助" : "编队" }), h("b", { class: "s283a-unit-no num", text: semi ? "283" : String(m.slot) })));
  const who = autoTeam && art ? [h("span", { class: "wing-hero-idol-name" }, jaText(art.idol || "")), m.p ? null : h("span", { class: "tag" }, "自动")]
    : autoTeam ? h("button", { class: "wing-hero-pick", type: "button", disabled: running, "aria-haspopup": "dialog", dataset: { focusKey: "s283a-pick-p-name" }, onclick: pickP }, "选择 P 偶像")
      : h("span", { class: "wing-hero-idol-name", text: semi ? "283 Stage" : `编队 ${m.slot}` });
  const hero = h("section", { class: "wing-hero s283a-hero", role: "group", "aria-label": "本次 283 Stage" }, lead,
    h("div", { class: "wing-hero-main" },
      h("div", { class: "wing-hero-title" },
        h("button", { class: "wing-hero-goal", type: "button", title: "出牌策略", dataset: { focusKey: "s283a-fact-goal" }, onclick: go(FOLD.strategy) },
          `${roleLabel} · ${goalLabel} · ${styleLabel}`)),
      h("div", { class: "wing-hero-idol" }, who),
      h("div", { class: "wing-hero-facts s283a-facts" },
        ...(semi ? [fact("mode", "辅助模式", "识别与算分")] : autoFacts))));
  const modeRow = h("div", { class: "s283a-mode" },
    seg("运行方式", MODE, m.mode, (k) => save({ mode: k }), "mode",
      { auto: "自动游玩（自然体力）", semi: "识别、算分并标出建议，手动出牌" }));
  const strategyFold = foldSection({ key: FOLD.strategy, title: "出牌策略",
    summary: h("span", { class: "muted small", text: `${roleLabel} · ${goalLabel} · ${styleLabel}` }),
    children: h("div", { class: "s283a-lines" },
      line("牌型", seg("牌型", ROLE_TARGET, m.role_target, (k) => strategy(m.goal, m.style, k), "role", ROLE_TIP, state.s283StrategyPending === true)),
      line("目标", seg("目标", GOAL, m.goal, (k) => strategy(k, m.style, m.role_target), "goal", {}, state.s283StrategyPending === true)),
      line("风格", seg("风格", STYLE, m.style, (k) => strategy(m.goal, k, m.role_target), "style", STYLE_TIP, state.s283StrategyPending === true))) });
  const runsTips = Object.fromEntries(RUNS.map(([k]) => [k, k === 1 ? "每次 1 局（自然体力 30）" : `连跑最多 ${k} 局（每局自然体力 30）`]));
  const toggleGroup = (g) => {
    const next = m.groups.includes(g) ? m.groups.filter((x) => x !== g) : [...m.groups, g].sort((a, b) => a - b);
    save({ groups: next });
  };
  const teamFold = foldSection({ key: FOLD.team, title: "编队与主属性", defaultOpen: true,
    summary: h("span", { class: "muted small", text: `${teamText} · ${statText} · ${m.runs} 局` }),
    children: h("div", { class: "s283a-lines" },
      line("编队来源", h("div", { class: "segmented text-seg team-mode s283a-seg", role: "radiogroup", "aria-label": "编队来源" }, TEAM.map(([k, text]) =>
        h("button", { type: "button", class: `segment${m.team === k ? " is-selected" : ""}`, role: "radio", "aria-checked": String(m.team === k),
          title: TEAM_TIP[k], dataset: { focusKey: `s283a-team-${k}` },
          onclick: () => { if (m.team !== k) save({ team: k }); } }, h("span", { text }))))),
      recommend,
      line("编队", unitPicker({ options: units, value: String(m.slot), focusKey: "s283a-slot", label: "编队", onPick: (v) => save({ slot: Number(v) }) }),
        autoTeam ? h("span", { class: "team-overwrite", role: "note", text: `将覆盖编队 ${m.slot}` }) : null),
      line("主属性", seg("主属性", STAT, m.stat, (k) => { resetTeamConstraints("s283"); save({ stat: k, pick: undefined }); }, "stat")),
      line("局数", seg("局数", RUNS, m.runs, (k) => save({ runs: k }), "runs", runsTips)),
      eventStageOpen(state) ? line("舞台", seg("舞台", STAGE, m.stage || "normal", (k) => save({ stage: k === "event" ? k : undefined }), "stage",
        { normal: "常驻舞台", event: `限时活动舞台，开局自带心得『${EVENT_STAGE.name}』` })) : null,
      line("路线", seg("路线", ROUTE, m.route, (k) => save({ route: k }), "route",
        { 0: "保持游戏当前选中", 1: "SELECT 1", 2: "SELECT 2", 3: "SELECT 3", 4: "开局时比较三条路线的舞台效果，选择风险最低的一条" })),
      line("结算分组", h("div", { class: "s283a-groups", role: "group", "aria-label": "结算分组" }, GROUPS.map((g) => {
        const on = m.groups.includes(g);
        return h("button", { type: "button", class: `s283a-group-btn g-${g}${on ? " is-on" : ""}`, "aria-pressed": String(on),
          title: "ステージアイドル誕生 时自动勾选，不选则直接确定", dataset: { focusKey: `s283a-group-${g}` },
          onclick: () => toggleGroup(g) }, `分组 ${g}`);
      })))) });
  const s283 = stage283Model(state.host);
  const wb = workerBadge(s283);
  const assistFold = foldSection({ key: FOLD.assist, title: "画面辅助", defaultOpen: true,
    summary: h("span", { class: "muted small", text: wb.label }),
    children: h("div", { class: "s283a-lines" },
      line("识别状态", h("span", { class: `tag s283-badge tone-${wb.tone}`, title: wb.title || null, text: wb.label })),
      line("标出建议牌", h("button", { type: "button", class: `toggle s283-highlight${s283.overlay ? " is-on" : ""}`, role: "switch",
        disabled: !s283.supported, "aria-checked": String(s283.overlay), dataset: { focusKey: "s283a-overlay" },
        onclick: () => actions.stage283Overlay?.(!s283.overlay) },
      h("span", { class: "toggle-track" }, h("span", { class: "toggle-thumb" }))))) });
  return h("div", { class: "s283a-page", role: "group", "aria-label": "283 Stage 设置" }, hero, lastStage283RunLine(state, actions), modeRow,
    h("div", { class: "task-body wing-body" }, state.wide ? sectionDeck([semi ? assistFold : teamFold, strategyFold], { key: "s283", label: "283 Stage 设置" })
      : oneOpen([strategyFold, semi ? assistFold : teamFold], "s283")));
}

/** 自动编队 starts from the shown recommendation (the host binds the run to its members). */
function teamPreviewProblems(state, m) {
  const key = teamPreviewKey(state.prefs?.owned_cards, m.stat, m.slot, m.role_target, state.host?.card_library?.finished_seq, m.p, m.pick);
  const cached = state.s283TeamPreview;
  const preview = previewStage283Team(cached?.key === key ? cached.data : { status: "loading" });
  return preview.status === "ok" ? [] : [preview.status === "loading" ? "正在计算推荐编队" : preview.reason];
}

/** The run bar: 托管模式 starts Stage283Auto (checking liveStartProblems); 辅助模式 opens the read-only 283 tab. */
export function stage283AutoRunBar(state, actions = {}) {
  const m = autoModel(state);
  if (state.run?.active) {
    const loop = state.run.mode === "supervised_stage283" ? stage283LoopReading(state.runReadings, state.run.run_id || state.run.id || null) : null;
    const step = loop?.run && loop.planned > 1 && !loop.ended ? ` · 第 ${loop.run}/${loop.planned} 局` : "";
    return h("div", { class: "run-bar wing-run-bar is-running" },
      h("div", { class: "run-main" }, h("span", { text: `任务运行中${step}` }),
        h("button", { class: "btn btn-run btn-stop", type: "button", disabled: state.run.stopping === true,
          dataset: { focusKey: "s283a-stop" }, onclick: () => actions.stopRun?.("cooperative") }, state.run.stopping ? "停止中…" : "停止")));
  }
  if (m.mode === "semi") {
    const s283 = stage283Model(state.host);
    const wb = workerBadge(s283);
    return h("div", { class: "run-bar wing-run-bar" },
      h("div", { class: "run-main" },
        h("div", { class: "run-summary" },
          h("div", { class: "run-summary-main" }, h("span", { class: "wing-run-dot", "aria-hidden": "true" }),
            h("span", { text: "283 Stage · 辅助模式" })),
          h("div", { class: "run-summary-sub" }, h("span", { class: "muted small", role: "status", text: `识别与算分 · ${wb.label}` }))),
        h("button", { class: "btn btn-run btn-primary", type: "button", dataset: { focusKey: "s283a-open-semi" },
          onclick: () => actions.openS283Semi?.() }, "打开辅助")));
  }
  const problems = state.s283StrategyPending
    ? ["正在保存策略"]
    : !AUTO_READY
      ? ["实机验证中"]
      : m.team === "auto"
        ? [...teamPreviewProblems(state, m), ...liveStartProblems(state)]
        : liveStartProblems(state);
  const blocked = problems.length > 0;
  const costText = m.runs > 1 ? `消耗：自然体力（最多 ${m.runs} 局）` : "消耗：自然体力";
  return h("div", { class: `run-bar wing-run-bar${blocked ? " is-blocked" : ""}` },
    h("div", { class: "run-main" },
      h("div", { class: "run-summary" },
        h("div", { class: "run-summary-main" }, h("span", { class: "wing-run-dot", "aria-hidden": "true" }),
          h("span", { text: `283 Stage · ${GOAL.find(([k]) => k === m.goal)[1]}` })),
        h("div", { class: "run-summary-sub" }, blocked
          ? h("span", { class: "wing-run-block", role: "status", text: problems[0] })
          : h("span", { class: "muted small", role: "status", text: costText }))),
      blocked && state.bridgeKind !== "mock" ? liveIndicator(state) : null,
      h("button", { class: "btn btn-run btn-primary", type: "button", disabled: blocked, dataset: { focusKey: "s283a-run" },
        title: blocked ? problems[0] : null,
        onclick: () => { if (!blocked) actions.startStage283?.({ allowSpend: true }); } }, "开始")));
}
