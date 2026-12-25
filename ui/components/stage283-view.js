// 283 Stage 的数据与页签状态：只读，不产生游戏输入。界面在 stage283-page.js。
// 数据来自 status.update.stage283：识别进程的最新状态以及 worker / overlay /
// watching / overrides。识别到 283 Stage 时页签自动打开；修正通过 stage283.override.* 写入 overrides.json，进程回显
// override_rev 之前显示「待生效」。
export const S283_VIEW = "s283";

/** 支援技能的效果名（agent/core/stage283_team_skills.EFFECTS）。 */
const SKILL_EFFECT = { "メンタル": (n) => `精神 +${n}`, "変更": (n) => `换牌 +${n}`, "経験": (n) => `经验 +${n}`,
  "+テクニック": (n) => `技巧 +${n}`, "+センス": (n) => `感性 +${n}`, "×センス": (n) => `感性 ×${n}` };
/** advice.skill：本回合先发动的支援技能 {slot, text}；text 为空 = 技能内容还没读到。没有时为 null。 */
export function skillAdvice(raw) {
  if (!raw || typeof raw !== "object" || !Number.isInteger(raw.slot) || raw.slot < 1 || raw.slot > 4) return null;
  if (raw.action === "look") return { slot: raw.slot, text: "" };
  const effect = SKILL_EFFECT[raw.tag];
  return raw.action === "fire" && effect && Number.isFinite(raw.amount) ? { slot: raw.slot, text: effect(raw.amount) } : null;
}

const POSITION = { S: "ステラ", L: "ルーナ", O: "ソール", N: "ノヴァ" };
const ERROR = {
  python_env_missing: "找不到识别程序，请重新解压完整应用", start_failed: "识别程序无法启动", ready_timeout: "识别程序启动超时",
  frame_timeout: "识别超时", exited: "识别程序已退出", malformed: "识别输出异常", protocol: "识别程序版本不符",
};
/** Card marks (agent/core/stage283_session.MARK_PATTERN): +tN 技巧, +sN 感性, x, r, w, dR 双牌; bare +t/+s/d only shown. */
export const MARK_RE = /^(?:\+t[0-9]{1,3}|\+s[0-9]{1,2}(?:\.[0-9])?|\+t|\+s|x|r|w|d(?:[1-9]|1[0-3])?)$/;
const FLAG = { x: "不可选", r: "再发动", w: "万能" };
export function markLabel(mark) {
  if (FLAG[mark]) return FLAG[mark];
  const [, kind, value] = /^(\+t|\+s|d)(.*)$/.exec(mark) || [];
  if (kind === "+t") return `技巧+${value}`;
  if (kind === "+s") return `感性+${value}`;
  if (kind === "d") return value ? `双牌 ${rankLabel(Number(value))}` : "双牌";
  return mark;
}
const marksOf = (value) => list(value).filter((m) => typeof m === "string" && MARK_RE.test(m));
/** advice.role enum keys (agent/core/stage283_score.ROLE_PRIORITY) → Chinese role names, the same words as the
 *  immersive translation (agent/core/immersive_stage_effects.HANDS; roles in Chinese). */
export const ROLE = {
  high_card: "高牌", pair: "一对", two_pair: "两对", three_kind: "三条", straight: "顺子",
  flush: "同花", full_house: "葫芦", four_kind: "四条", straight_flush: "同花顺",
  six_straight: "六连顺", five_kind: "五条", flush_house: "同花葫芦", flush_five: "同花五条",
};
/** Role shown for a key: the Chinese name; an unknown string as sent; null stays null. */
export const roleLabel = (role) => (typeof role === "string" && role ? ROLE[role] || role : null);
const WORKERS = ["off", "starting", "running", "failed"];

const num = (value) => (typeof value === "number" && Number.isFinite(value) ? value : null);
const text = (value) => (typeof value === "string" && value ? value : null);
const list = (value) => (Array.isArray(value) ? value : []);

/** 1 → A, 11–13 → J/Q/K (the card face; scoring is the worker's job). */
export function rankLabel(rank) {
  const r = num(rank);
  if (r === null) return "?";
  return { 1: "A", 11: "J", 12: "Q", 13: "K" }[r] || String(r);
}

const ruleNum = (value) => (Number.isInteger(value) && value >= 1 && value <= 5 ? value : null);

/** status.update.stage283.overrides (overrides.json, protocol 「overrides.json」) normalised; rev 0 = nothing saved yet. */
export function overridesModel(raw) {
  const o = raw && typeof raw === "object" ? raw : {};
  const rules = {};
  for (const key of ["confirm_max", "confirm_exact"]) {
    if (o.stage_rules && typeof o.stage_rules === "object" && key in o.stage_rules) {
      const value = o.stage_rules[key];
      if (value === null || ruleNum(value) !== null) rules[key] = value;
    }
  }
  const model = {
    rev: Number.isInteger(o.rev) && o.rev > 0 ? o.rev : 0,
    insights: Array.isArray(o.insights) ? o.insights.filter((n) => typeof n === "string" && n) : null,
    rules,
    cards: list(o.cards).filter((c) => c && Number.isInteger(c.index) && POSITION[c.position] && Number.isInteger(c.rank))
      .map((c) => ({ index: c.index, position: c.position, rank: c.rank, marks: marksOf(c.marks) })),
  };
  model.count = (model.insights ? 1 : 0) + (Object.keys(rules).length ? 1 : 0) + model.cards.length;
  return model;
}

/** The insight list shown: the host's full corrected list when there is one, else the observed list. */
export function applyInsights(observed, overrides) {
  return overrides.insights ? [...overrides.insights] : observed;
}

/** The correction saved for this card, only while the same position + rank is still in that slot. */
export function cardOverride(card, overrides) {
  return overrides.cards.find((c) => c.index === card.index && c.position === card.position && c.rank === card.rank) || null;
}

/** session.insight_details ([{name, stars, kind, short}], worker catalog lookup) keyed by name. */
function insightInfoOf(details) {
  const out = {};
  for (const d of list(details)) {
    if (!d || typeof d.name !== "string" || !d.name) continue;
    out[d.name] = { zh: text(d.zh), stars: Number.isInteger(d.stars) && d.stars >= 1 && d.stars <= 3 ? d.stars : null,
      kind: ["sense", "technique", "special"].includes(d.kind) ? d.kind : null, short: text(d.short) };
  }
  return out;
}

/** 本手的计算：技巧 × 感性 × 倍率 × Zone（advice.terms）；缺技巧或感性时为 null。 */
export function playTerms(raw) {
  const technique = num(raw?.technique), sense = num(raw?.sense);
  return technique === null || sense === null ? null : { technique, sense, zone: num(raw.zone) ?? 1 };
}
/** 每条心得在本手中的加分（advice.gains：日文名 → 分数）；没有数据时为 null。 */
export function playGains(raw) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  return Object.fromEntries(Object.entries(raw).slice(0, 12).filter(([, v]) => num(v) !== null));
}

const sameNames = (a, b) => a.length === b.length && new Set(a).size === a.length && a.every((n) => b.includes(n));
/** session.insight_order → { recommended, changed, fixed }；与当前心得不是同一组时为 null。 */
export function insightOrder(raw, names) {
  const recommended = list(raw?.recommended);
  return names.length && sameNames(recommended, names) ? { recommended, changed: raw.changed === true && recommended.some((n, i) => n !== names[i]), fixed: raw.fixed === true } : null;
}
/** advice.order：本手得分随心得顺序变化的部分（感性的加与乘依次计算）；数据不完整时为 null。 */
export function orderTerms(raw) {
  const technique = num(raw?.technique), sense = num(raw?.sense), factor = num(raw?.factor);
  if (technique === null || sense === null || factor === null || !raw.steps || typeof raw.steps !== "object") return null;
  const steps = Object.entries(raw.steps).map(([name, items]) => [name, list(items)]);
  if (!steps.every(([, items]) => items.every((x) => Array.isArray(x) && ["add", "mul"].includes(x[0]) && num(x[1]) !== null))) return null;
  return { technique, sense, factor, steps: Object.fromEntries(steps), gain: num(raw.gain) };
}
/** 某个顺序下的本手得分。 */
export function orderScore(terms, names) {
  let sense = terms.sense;
  for (const name of names) for (const [op, value] of Object.hasOwn(terms.steps, name) ? terms.steps[name] : []) sense = op === "add" ? sense + value : sense * value;
  return Math.round(terms.technique * sense * terms.factor);
}
/** 每条心得的本次加分在新顺序下的值：原加分加上「去掉它少得的分数」的变化。 */
export function orderGains(terms, gains, from, to) {
  const share = (names, name) => orderScore(terms, names) - orderScore(terms, names.filter((n) => n !== name));
  return Object.fromEntries(Object.entries(gains).map(([name, value]) => [name, name in terms.steps ? Math.max(0, value + share(to, name) - share(from, name)) : value]));
}
const EFFECT_LEVEL = ["full", "partial", "unknown"];
/** session.stage_effect → { text, level, note, ja, short }；没读到时为 null。short = 状态行上的短标签，不认识的效果为 null。 */
export function stageEffect(raw) {
  const ja = text(raw?.text), shown = text(raw?.zh) || ja;
  return shown ? { text: shown, ja, level: EFFECT_LEVEL.includes(raw.level) ? raw.level : "unknown", note: text(raw.note), short: text(raw.short) } : null;
}

/** View model of status.update.stage283 (pure). Unknown or missing fields stay null. */
export function stage283Model(host) {
  const raw = host?.stage283;
  if (!raw || typeof raw !== "object" || raw.supported !== true) {
    return { supported: false, worker: "off", inside: null, screen: null, missing: [], battle: null, advice: null, insights: [],
      week: null, season: null, overlay: false, suspended: false, hand: [], rules: null, overrides: overridesModel(null),
      overrideRev: null, pending: false, insightInfo: {}, insightMax: null, insightCount: null, learn: null, choices: [],
      buildRole: null, strategy: strategyOf(null) };
  }
  const worker = WORKERS.includes(raw.worker) ? raw.worker : "off";
  const live = worker === "running" && typeof raw.in_stage283 === "boolean";
  const battle = live && raw.battle && typeof raw.battle === "object" ? raw.battle : null;
  const hand = list(battle?.hand).filter((c) => c && typeof c === "object");
  const card = (index) => {
    const c = hand.find((x) => x.index === index);
    return { index, position: c && POSITION[c.position] ? c.position : null, rank: num(c?.rank), marks: marksOf(c?.marks) };
  };
  const play = (a) => (a && typeof a === "object" ? {
    cards: list(a.cards).filter((i) => Number.isInteger(i)).map(card), role: roleLabel(a.role), expected: num(a.expected),
  } : null);
  const advice = live && raw.in_stage283 && raw.advice && typeof raw.advice === "object" ? {
    kind: text(raw.advice.kind) || "play", ...play(raw.advice),
    after: raw.advice.after && typeof raw.advice.after === "object" ? { tier: text(raw.advice.after.tier), gap: num(raw.advice.after.gap) } : null,
    zone: raw.advice.zone === true, keepChanges: raw.advice.keep_changes === true,
    roleTarget: text(raw.advice.role_target), buildRole: text(raw.advice.build_role),
    aimRole: text(raw.advice.aim_role), reasonCode: text(raw.advice.reason_code),
    omitted: list(raw.advice.unmodelled).filter((s) => typeof s === "string" && !s.startsWith("role_lock")),
    planTotal: num(raw.advice.plan_total), skill: skillAdvice(raw.advice.skill), terms: playTerms(raw.advice.terms), gains: playGains(raw.advice.gains), order: orderTerms(raw.advice.order),
    alternatives: list(raw.advice.alternatives).map(play).filter((a) => a && a.cards.length).slice(0, 2),
    // this and the remaining stage turns' judges (value = estimated multiplier; known = genre and value both known)
    outlook: list(raw.advice.outlook).filter((o) => o && Number.isInteger(o.turn) && num(o.value) !== null)
      .map((o) => ({ turn: o.turn, attr: ["Vo", "Da", "Vi"].includes(o.attr) ? o.attr : null, value: o.value, known: o.known === true })),
  } : null;
  // 游戏里抬起的牌的得分；和建议选的是同一组牌时不另外列出
  const chosen = live && raw.in_stage283 && raw.selected && typeof raw.selected === "object" ? raw.selected : null;
  const selected = chosen && list(chosen.cards).length && num(chosen.points) !== null ? {
    ...play(chosen), points: num(chosen.points), zonePoints: num(chosen.zone_points), legal: chosen.legal !== false, estimate: chosen.estimate === true,
    after: chosen.after && typeof chosen.after === "object" ? { tier: text(chosen.after.tier), gap: num(chosen.after.gap) } : null,
    terms: playTerms(chosen.terms), gains: playGains(chosen.gains), order: orderTerms(chosen.order),
  } : null;
  const session = live && raw.session && typeof raw.session === "object" ? raw.session : null;
  const target = battle?.target && typeof battle.target === "object" ? battle.target : null;
  const overrides = overridesModel(raw.overrides);
  const overrideRev = Number.isInteger(raw.override_rev) ? raw.override_rev : null;
  const rules = session?.stage_rules && typeof session.stage_rules === "object"
    ? { confirmMax: ruleNum(session.stage_rules.confirm_max), confirmExact: ruleNum(session.stage_rules.confirm_exact) } : null;
  const insights = applyInsights(list(session?.insights).filter((s) => typeof s === "string" && s), overrides);
  return {
    supported: true, worker, error: text(raw.error), fatalReason: text(raw.fatal_reason),
    watching: raw.watching === true, suspended: raw.suspended === true, overlay: raw.overlay === true,
    inside: live ? raw.in_stage283 === true : null,
    screen: live ? text(raw.screen) : null,
    missing: list(raw.missing).filter((m) => typeof m === "string"),
    battle: battle ? {
      turn: num(battle.turn), turnMax: num(battle.turn_max), confirmLeft: num(battle.confirm_left), changeLeft: num(battle.change_left),
      target: target ? { success: num(target.success), great: num(target.great), current: num(target.current), tier: text(target.tier) } : null,
      multiplier: battle.multiplier && typeof battle.multiplier === "object" ? { attr: text(battle.multiplier.attr), value: num(battle.multiplier.value) } : null,
      mental: num(battle.mental), zone: text(battle.zone), lockedRole: roleLabel(battle.locked_role), orderRead: battle.insight_order_read === true,
    } : null,
    advice, selected,
    insights, insightOrder: insightOrder(session?.insight_order, insights), effect: stageEffect(session?.stage_effect),
    insightInfo: { ...insightInfoOf(session?.insight_choices), ...insightInfoOf(session?.insight_details) },
    choices: list(session?.insight_choices).filter((d) => d && typeof d.name === "string" && d.name).map((d) => d.name),
    // the host's full list is the whole truth (the worker sets the count to it too)
    insightCount: overrides.insights ? overrides.insights.length
      : Number.isInteger(session?.insight_count) && session.insight_count >= 0 ? session.insight_count : null,
    insightMax: Number.isInteger(session?.insight_max) && session.insight_max > 0 ? session.insight_max : null,
    learn: live && raw.in_stage283 && raw.screen === "jishuren" && raw.learn && typeof raw.learn === "object" ? {
      name: text(raw.learn.name), zh: text(raw.learn.zh), verdict: text(raw.learn.verdict), reason: text(raw.learn.reason), short: text(raw.learn.short), gain: num(raw.learn.gain),
    } : null,
    week: num(session?.week), season: num(session?.season),
    hand: hand.filter((c) => Number.isInteger(c.index)).map((c) => card(c.index)),
    rules, overrides, overrideRev,
    buildRole: text(session?.build_role) || advice?.buildRole || null,
    strategy: strategyOf(raw.strategy),
    // A saved correction the running worker has not echoed yet (override_rev lags behind overrides.rev).
    pending: worker === "running" && overrides.rev > 0 && (overrideRev ?? -1) < overrides.rev,
  };
}

/** 目标 / 风格 / 牌型偏好 (the same choices as the automatic 283 run; the host saves them). */
export const GOAL = [["success", "成功"], ["great", "大成功"]];
export const STYLE = [["safe", "稳妥", "Zone 和换牌只为达成成功"], ["balanced", "均衡", "最后一次确定才用 Zone"],
  ["bold", "积极", "能达到目标就用 Zone，更早换牌"]];
export const ROLE_TARGET = [
  ["auto", "自动", "按心得与牌库自动选择方向"],
  ["flush", "同花", "优先凑同花与位置合并"],
  ["full_house", "葫芦", "优先凑葫芦与同点数加成"],
  ["straight", "顺子", "优先凑顺子与连续窗口"],
];
export const ROLE_TARGET_LABEL = { auto: "自动", flush: "同花", full_house: "葫芦", straight: "顺子" };
export const REASON_LABEL = {
  secure_success: "本手保成功",
  locked_role: "已锁定牌型",
  forced_selection: "含强制选牌",
  no_draw: "本场不能补牌",
  better_other_role: "本手高分优先",
  off_attr_dump: "低倍率保核心",
  last_stand_burn: "清空换牌触发背水",
};
export function directionLabel(roleTarget, buildRole) {
  const pref = ROLE_TARGET_LABEL[roleTarget] ? roleTarget : "auto";
  if (pref === "auto") return buildRole && ROLE_TARGET_LABEL[buildRole] ? `自动 · ${ROLE_TARGET_LABEL[buildRole]}` : "自动 · 未定向";
  return ROLE_TARGET_LABEL[pref];
}
export function strategyOf(raw) {
  const goal = GOAL.some(([k]) => k === raw?.goal) ? raw.goal : "great";
  const style = STYLE.some(([k]) => k === raw?.style) ? raw.style : "balanced";
  const role_target = ROLE_TARGET.some(([k]) => k === raw?.role_target) ? raw.role_target : "auto";
  return { goal, style, role_target };
}

/** Worker badge: {label, tone, title, resume}. `resume` = the badge asks the host to watch again (after 紧急停止 / failure). */
export function workerBadge(model) {
  if (!model.supported) return { label: "不可用", tone: "muted", title: "需要在游戏窗口中使用", resume: false };
  if (model.suspended) return { label: "已停止", tone: "warning", title: "点击继续识别", resume: true };
  if (model.worker === "failed") {
    const why = model.error === "fatal" ? model.fatalReason || "识别资源缺失" : ERROR[model.error] || "识别失败";
    return { label: "识别失败", tone: "danger", title: `${why}；点击重试`, resume: true };
  }
  if (model.worker === "starting") return { label: "启动中", tone: "accent", title: null, resume: false };
  if (model.worker === "running") {
    return model.inside === false ? { label: "等待画面", tone: "muted", title: "不在 283 Stage", resume: false }
      : { label: "识别中", tone: "success", title: null, resume: false };
  }
  return { label: "待机", tone: "muted", title: "在游戏里进入 283 Stage 后自动识别", resume: false };
}

/** The 283 tab's state change for a new host status (pure; null = no change). Shown from the worker's first in_stage283
 *  answer until the worker stops (it exits after a few windows outside 283 Stage); a live Maa run is never taken over.
 *  关闭 (s283Closed) hides it for the rest of this visit; the next visit opens it again. */
export function s283Takeover(state, model) {
  const seen = model.worker === "running" && (model.inside === true || (state.s283Seen === true && model.inside !== false));
  if (!seen) {
    if (state.s283Manual === true) return null;
    if (state.s283Seen !== true && state.s283Active !== true) return null;
    return state.activeTab === "s283" && state.s283Active === true
      ? { s283Seen: false, s283Active: false, s283Closed: false, activeTab: state.s283Return || "home", s283Return: null }
      : { s283Seen: false, s283Active: false, s283Closed: false, s283Return: null };
  }
  const clearManual = state.s283Manual === true ? { s283Manual: false } : {};
  if (state.s283Seen === true) return state.s283Manual === true ? clearManual : null;
  if (state.s283Closed === true) return { s283Seen: true, ...clearManual };
  const busy = state.activeTab === "live" && state.liveTab !== false && state.run?.active === true;
  return busy || state.activeTab === "s283" ? { s283Seen: true, s283Active: true, ...clearManual }
    : { s283Seen: true, s283Active: true, activeTab: "s283", s283Return: state.activeTab, ...clearManual };
}

/** 关闭: hide the tab for this visit and go back to the tab it left (pure). */
export function s283Close(state) {
  return { s283Active: false, s283Closed: true, s283Manual: false, s283Fix: false, activeTab: state.activeTab === "s283" ? state.s283Return || "home" : state.activeTab, s283Return: null };
}
