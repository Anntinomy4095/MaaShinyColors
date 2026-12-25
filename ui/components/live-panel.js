// 「运行中」 live view (「这个tab在后续wing任务的时候可以占据ui实时显示 其他任务也一样
// 实时显示队列操作之类的 当然保持直观美观面向用户而非开发者」). Data: status.update.run_live = the run's live status file
// (agent/core/live_status.py), forwarded by the host; without it (older host) the queue is derived from run.update.
// Compact on purpose (one page, no scrolling at the default 400 px panel; terse game-like labels, numbers
// over sentences). Generic part: state + elapsed + 停止, the current step, progress / clicks, the queue with short results.
// W.I.N.G. part: season/week, stat bars, SP / fans / stamina, this week's top options (score bars) and the last 4 events.
// 283 Stage 使用 stage283-page.js 的版面（与辅助模式相同），数据为 agent/core/stage283_exec.battle_view。
// Display only: nothing here decides, and the only control is the run's own cooperative stop.
import { h, clear, icon } from "./dom.js";
import { taskIcon } from "./task-icons.js";
import { taskName, teamDisplayText } from "./display.js";
import { logList, logsShown, visibleLogs } from "./log-panel.js";
import { outcomeText } from "./outcomes.js";
import { playGains, playTerms, roleLabel, skillAdvice, stageEffect } from "./stage283-view.js";
import { fromLive, stageBusy, stagePage } from "./stage283-page.js";

const STYLE_HREF = "styles/live.css";
const RUNNING = new Set(["starting", "running", "stopping"]);
const TASK_STATES = new Set(["pending", "running", "done", "failed", "skipped", "stopped"]);
const EVENT_KINDS = new Set(["week", "skill", "forget", "sp", "audition", "choice", "live", "fail", "stop", "info"]);
export const STALE_S = 120;          // a running snapshot older than this is a crashed / lost run: no takeover
export const KEEP_FINISHED_S = 1800; // a finished snapshot stays viewable for 30 min
const ATTRS = ["Vo", "Da", "Vi", "Me"];
const STATE_TEXT = { starting: "准备", running: "运行中", stopping: "停止中", finished: "已结束" };
const EVENT_TEXT = { week: "日程", skill: "学会", forget: "忘记", sp: "SP", audition: "试镜", choice: "事件", live: "Live", fail: "失败", stop: "停止", info: "·" };
const EVENTS_SHOWN = 4;
const OPTIONS_SHOWN = 3;

function str(v, max = 80) { return typeof v === "string" ? v.slice(0, max) : null; }
function int(v) { return Number.isInteger(v) ? v : null; }
function num(v) { return typeof v === "number" && Number.isFinite(v) ? v : null; }

function cleanDecision(d) {
  if (!d || typeof d !== "object") return null;
  const options = (Array.isArray(d.options) ? d.options : []).slice(0, 4).filter((o) => o && typeof o.label === "string")
    .map((o) => ({ label: str(o.label, 40), score: num(o.score), why: str(o.why, 80), chosen: o.chosen === true, risk: num(o.risk) }));
  const excluded = (Array.isArray(d.excluded) ? d.excluded : []).slice(0, 8).filter((e) => e && typeof e.label === "string")
    .map((e) => ({ label: str(e.label, 40), reason: str(e.reason, 60) || "" }));
  return { season: int(d.season), weeksLeft: int(d.weeks_left), chosen: str(d.chosen, 40), chosenScore: num(d.chosen_score),
    why: str(d.why, 80), rule: str(d.rule, 40), options, excluded, more: int(d.more) || 0 };
}

function cleanWing(w) {
  if (!w || typeof w !== "object") return null;
  const stats = {};
  for (const k of ATTRS) if (Number.isInteger(w.stats?.[k])) stats[k] = w.stats[k];
  return {
    season: int(w.season), weeksLeft: int(w.weeks_left), stats: Object.keys(stats).length ? stats : null,
    sp: int(w.sp), fans: int(w.fans), fansLeft: int(w.fans_left), stamina: int(w.stamina),
    decision: cleanDecision(w.decision),
    events: (Array.isArray(w.events) ? w.events : []).slice(-12).filter((e) => e && typeof e.text === "string")
      .map((e) => ({ kind: EVENT_KINDS.has(e.kind) ? e.kind : "info", text: str(e.text), at: str(e.at, 40) })),
    live: w.live && typeof w.live.text === "string" ? { text: str(w.live.text, 60) } : null,
  };
}

const S283_TASK = "Stage283Auto";
const S283_POSITION = { S: "ステラ", L: "ルーナ", O: "ソール", N: "ノヴァ" };
const S283_TIER = { success: "成功", great: "大成功" };
const S283_ATTRS = ["Vo", "Da", "Vi"];
const S283_HAND_MAX = 20;
const list = (v) => (Array.isArray(v) ? v : []);

const S283_KIND = new Set(["sense", "technique", "special"]);
const S283_VERDICT = new Set(["good", "ok", "skip", "full"]);
const S283_MARK_RE = /^(?:\+t[0-9]{1,3}|\+s[0-9]{1,2}(?:\.[0-9])?|\+t|\+s|x|r|w|d(?:[1-9]|1[0-3])?)$/;

function cleanS283Play(o, size) {
  if (!o || typeof o !== "object") return null;
  const cards = [...new Set(list(o.cards).filter((i) => Number.isInteger(i) && i >= 0 && i < size))].slice(0, 8);
  return { kind: o.kind === "change" ? "change" : "play", cards, role: str(o.role, 20), points: num(o.points) };
}

function cleanS283Battle(b) {
  if (!b || typeof b !== "object") return null;
  const hand = list(b.hand).slice(0, S283_HAND_MAX).filter((c) => c && typeof c === "object").map((c) => ({
    rank: Number.isInteger(c.rank) && c.rank >= 1 && c.rank <= 13 ? c.rank : null,
    position: S283_POSITION[c.position] ? c.position : null, hidden: c.hidden === true, selected: c.selected === true,
    ...(Array.isArray(c.marks) ? { marks: c.marks.filter((m) => typeof m === "string" && S283_MARK_RE.test(m)).slice(0, 6) } : {}),
    ...(typeof c.selectable === "boolean" ? { selectable: c.selectable } : {}) }));
  const advice = cleanS283Play(b.advice, hand.length);
  const t = b.target && typeof b.target === "object" ? {
    current: num(b.target.current), success: num(b.target.success), great: num(b.target.great),
    gap: num(b.target.gap), tier: S283_TIER[b.target.tier] ? b.target.tier : null,
  } : null;
  const outlook = list(b.advice?.outlook).slice(0, 6)
    .filter((o) => o && Number.isInteger(o.turn) && num(o.value) !== null)
    .map((o) => ({ turn: o.turn, attr: S283_ATTRS.includes(o.attr) ? o.attr : null, value: o.value, known: o.known === true }));
  const omitted = list(b.advice?.omitted).slice(0, 8).filter((s) => typeof s === "string" && s);
  return {
    kind: b.kind === "stage" ? "stage" : "lesson", turn: int(b.turn), turnMax: int(b.turn_max),
    confirmLeft: int(b.confirm_left), changeLeft: int(b.change_left),
    mental: num(b.mental), zone: ["available", "used", "short"].includes(b.zone) ? b.zone : null, gap: num(b.gap),
    tier: S283_TIER[b.tier] ? b.tier : null, target: t,
    attr: S283_ATTRS.includes(b.attr) ? b.attr : null, multiplier: num(b.multiplier), hand,
    advice: advice ? { ...advice, zone: b.advice.zone === true, planTotal: num(b.advice.plan_total),
      roleTarget: str(b.advice.role_target, 20), buildRole: str(b.advice.build_role, 20),
      aimRole: str(b.advice.aim_role, 20), reasonCode: str(b.advice.reason_code, 32), outlook, omitted,
      terms: playTerms(b.advice.terms), gains: playGains(b.advice.gains), skill: skillAdvice(b.advice.skill) } : null,
    alternatives: list(b.alternatives).map((o) => cleanS283Play(o, hand.length)).filter((a) => a && a.cards.length).slice(0, 3),
  };
}

/** The run's 283 Stage section: 心得 (strings or {name, zh, stars, kind, short}), battle, learn. */
function cleanS283(s) {
  if (!s || typeof s !== "object") return null;
  const insights = list(s.insights).slice(0, 12)
    .map((i) => (typeof i === "string" ? { name: str(i, 40), zh: null, stars: null, kind: null, short: null }
      : i && typeof i.name === "string" ? {
        name: str(i.name, 40), zh: str(i.zh, 40),
        stars: Number.isInteger(i.stars) && i.stars >= 1 && i.stars <= 3 ? i.stars : null,
        kind: S283_KIND.has(i.kind) ? i.kind : null, short: str(i.short, 80),
      } : null))
    .filter((i) => i && i.name);
  const learn = s.learn && typeof s.learn === "object" && typeof s.learn.name === "string" ? {
    name: str(s.learn.name, 40), zh: str(s.learn.zh, 40), verdict: S283_VERDICT.has(s.learn.verdict) ? s.learn.verdict : null,
    reason: str(s.learn.reason, 80), short: str(s.learn.short, 80), gain: num(s.learn.gain),
  } : null;
  return {
    season: int(s.season), week: int(s.week),
    roleTarget: str(s.role_target, 20), buildRole: str(s.build_role, 20),
    insightCount: int(s.insight_count), insightMax: int(s.insight_max), effect: stageEffect(s.stage_effect),
    insights, battle: cleanS283Battle(s.battle), learn,
  };
}

/** Validated copy of status.update.run_live (agent/core/live_status.py snapshot), or null. */
export function cleanLive(raw) {
  if (!raw || typeof raw !== "object" || raw.version !== 1 || typeof raw.run_id !== "string") return null;
  const state = STATE_TEXT[raw.state] ? raw.state : "running";
  const tasks = (Array.isArray(raw.tasks) ? raw.tasks : []).slice(0, 24).filter((t) => t && typeof t.name === "string")
    .map((t) => ({ name: str(t.name, 40), label: str(t.label, 40) || t.name, state: TASK_STATES.has(t.state) ? t.state : "pending", text: str(t.text, 20) || "" }));
  return {
    runId: str(raw.run_id, 64), state, outcome: str(raw.outcome, 20), outcomeText: str(raw.outcome_text, 40),
    elapsed: int(raw.elapsed_s), age: num(raw.age_s), tasks, current: str(raw.current, 40), step: str(raw.step),
    progress: { done: int(raw.progress?.done) ?? tasks.filter((t) => !["pending", "running"].includes(t.state)).length, total: int(raw.progress?.total) ?? tasks.length },
    clicks: { used: int(raw.clicks?.used) ?? 0, cap: int(raw.clicks?.cap) },
    lastFrameAt: str(raw.last_frame_at, 40), updatedAt: str(raw.updated_at, 40),
    wing: cleanWing(raw.wing),
    stage283: cleanS283(raw.stage283),
  };
}

const RUN_STATUSES = new Set(["pending", "running", "succeeded", "skipped", "failed", "uncertain", "guard_refused", "takeover"]);
/**
 * status.update.engine_run → { run, taskStatus } for a page that was loaded again while its run goes on (the panel page
 * crashed): the same shape 开始 leaves in the store. null = the host has no run.
 */
export function restoredRun(raw) {
  if (!raw || typeof raw !== "object" || typeof raw.run_id !== "string" || !raw.run_id) return null;
  const rows = (Array.isArray(raw.tasks) ? raw.tasks : []).filter((t) => t && typeof t.name === "string" && t.name);
  return {
    run: { active: true, id: raw.run_id, mode: str(raw.mode, 40), tasks: rows.map((t) => t.name), startedAt: str(raw.started_at, 40), ...(raw.stopping === true ? { stopping: true } : {}) },
    taskStatus: Object.fromEntries(rows.map((t) => [t.name, { status: RUN_STATUSES.has(t.status) ? t.status : "pending", reason: str(t.reason, 200) }])),
  };
}

/** The live model shown by the view: the host's run_live, else the queue derived from run.update. */
export function liveModel(state) {
  const live = cleanLive(state.host?.run_live);
  const run = state.run || {};
  if (live?.state === "finished" && !run.active) return null;
  // A W.I.N.G. segment can finish while the GUI run is waiting to start its next segment.
  // Keep the active run's derived queue visible until the whole run ends.
  if (live && live.state !== "finished") {
    if (run.active === false && run.id && run.id === live.runId) return null;
    const stale = live.age !== null && (RUNNING.has(live.state) ? live.age > STALE_S : live.age > KEEP_FINISHED_S);
    if (!stale || (run.active && run.id === live.runId)) return { ...live, stale: stale && RUNNING.has(live.state) };
    if (!run.active) return null;
  }
  if (!run.active) return null;
  const statuses = state.taskStatus || {};
  const tasks = (run.tasks || []).map((name) => {
    const s = statuses[name]?.status || "pending";
    const reason = statuses[name]?.reason;
    const text = (reason ? outcomeText(reason, name) : "") || ({ pending: "待办", running: "进行", succeeded: "完成" }[s] || "");
    return { name, label: taskName(state, name), state: QUEUE_STATE[s] || "pending", text };
  });
  const current = tasks.find((t) => t.state === "running") || null;
  return { runId: run.id, state: run.stopping ? "stopping" : "running", outcome: null, outcomeText: null, elapsed: null, age: null, tasks,
    current: current?.name || null, step: current ? current.label : "准备", progress: { done: tasks.filter((t) => !["pending", "running"].includes(t.state)).length, total: tasks.length },
    clicks: { used: null, cap: null }, lastFrameAt: null, updatedAt: null, wing: null, stage283: null, derived: true, stale: false };
}

export function liveRunning(model) {
  return Boolean(model && RUNNING.has(model.state) && !model.stale);
}

export function ensureStyles() {
  if (typeof document === "undefined") return;
  for (const href of [STYLE_HREF]) {
    if (!document.querySelector(`link[href="${href}"]`)) document.head.append(h("link", { rel: "stylesheet", href }));
  }
}

function mmss(seconds) {
  if (!Number.isInteger(seconds) || seconds < 0) return null;
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return m >= 60 ? `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}:${String(s).padStart(2, "0")}` : `${m}:${String(s).padStart(2, "0")}`;
}

function clockText(iso) {
  const d = iso ? new Date(iso) : null;
  if (!d || Number.isNaN(d.getTime())) return "";
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

function ago(iso, ref) {
  const d = iso ? new Date(iso) : null;
  const r = ref ? new Date(ref) : new Date();
  if (!d || Number.isNaN(d.getTime()) || Number.isNaN(r.getTime())) return null;
  const s = Math.max(0, Math.round((r - d) / 1000));
  return s < 5 ? "刚刚" : s < 60 ? `${s}秒前` : `${Math.round(s / 60)}分前`;
}

const QUEUE_STATE = { pending: "pending", running: "running", succeeded: "done", failed: "failed", skipped: "skipped", uncertain: "stopped", guard_refused: "failed", takeover: "stopped" };

function iconName(name) { return name === "Wing" ? "AutoProduce" : name; }

/** Small banner for the other tabs while a run is live: 「运行中 · <step>  查看 ›」. */
export function liveBanner(state, actions) {
  const model = liveModel(state);
  if (!liveRunning(model) || state.activeTab === "live") return null;
  ensureStyles();
  return h("button", { class: "live-banner", type: "button", dataset: { focusKey: "live-banner" }, title: "运行中",
    onclick: () => actions.setTab("live") },
  h("span", { class: "live-dot", "aria-hidden": "true" }),
  h("span", { class: "live-banner-text" }, h("b", { text: model.state === "stopping" ? "停止中" : "运行中" }), model.step ? ` · ${teamDisplayText(model.step)}` : ""),
  h("span", { class: "live-banner-go", text: "›" }));
}

/**
 * The step line (2026-11-21: long waits were cut off). 「Collabo Fes · Vocal 满员，等重开 · 20:47 再看 · 已打 5/6 局」 →
 * a small task label, the status in bold, the remaining facts as chips; a step without 「 · 」 stays one bold line.
 */
function stepView(text) {
  const parts = String(text).split(" · ").map((s) => s.trim()).filter(Boolean);
  if (parts.length < 2) return h("div", { class: "live-step", "aria-live": "polite" }, h("span", { class: "live-step-main", text }));
  const [task, main, ...facts] = parts;
  return h("div", { class: "live-step", "aria-live": "polite", title: text },
    h("span", { class: "live-step-task", text: task }),
    h("span", { class: "live-step-main", text: main || "" }),
    facts.length ? h("span", { class: "live-step-facts" }, facts.map((f) => h("span", { class: "live-step-fact", text: f }))) : null);
}

/** Per-task state mark: a small disc in the status colour (check / cross drawn as icons, the rest in CSS). */
function stateMark(taskState) {
  const glyph = taskState === "done" ? icon("check", { size: 16 }) : taskState === "failed" ? icon("close", { size: 16 }) : null;
  return h("span", { class: `live-mark is-${taskState}`, "aria-hidden": "true" }, glyph);
}

/**
 * The hero number (2026-12-19, user: 「1/2 是什么」): a Produce run shows the weeks left in the season, a daily run the
 * finished tasks out of the queue; a small caption names it. Daily runs also get one bar segment per task.
 */
/** One 开始 may be several runs (app.js runChain): the tasks before and after this run belong to the same queue. */
function queueRows(model, state) {
  const { done = [], next = [] } = state.runQueue || {};
  const row = (name, taskState) => ({ name, label: taskName(state, name), state: taskState, text: "" });
  return [...done.map((t) => row(t.name, QUEUE_STATE[t.status] || "stopped")), ...model.tasks, ...next.map((name) => row(name, "pending"))];
}

function progressView(model, rows) {
  const w = model.wing;
  const block = (caption, value, unit, title) => h("div", { class: "live-count-box", title },
    caption ? h("span", { class: "live-count-cap", text: caption }) : null,
    h("span", { class: "live-count num" }, value, h("span", { class: "live-of", text: unit })));
  if (w && w.season !== null) {
    const count = w.weeksLeft !== null
      ? block(`第${w.season}季 剩余`, String(w.weeksLeft), "周", "本季剩余周数")
      : block("当前", String(w.season), "季", null);
    return { count, segs: null };
  }
  const more = rows.length - model.tasks.length, before = rows.indexOf(model.tasks[0]);
  const total = more ? rows.length : model.progress.total, done = more ? Math.max(0, before) + (model.progress.done ?? 0) : model.progress.done;
  const count = Number.isInteger(total) && total > 0 ? block(null, String(done ?? 0), `/${total}`, "已完成 / 任务数") : null;
  const segs = rows.length
    ? h("div", { class: "live-segs", "aria-hidden": "true" }, rows.map((t) => h("span", { class: `live-seg is-${t.state}`, title: teamDisplayText(t.label) })))
    : null;
  return { count, segs };
}

function heroCard(model, state, actions) {
  const running = RUNNING.has(model.state);
  const stopping = model.state === "stopping" || state.run?.stopping;
  const elapsed = mmss(model.elapsed);
  const facts = state.prefs?.developer === true ? factsText(model) : "";
  const tone = model.stale ? "stale" : stopping && running ? "stopping" : model.state;
  const pill = h("span", { class: `live-state is-${tone}` },
    running && !model.stale ? h("span", { class: "live-dot", "aria-hidden": "true" }) : null,
    model.stale ? "无更新" : STATE_TEXT[tone] || STATE_TEXT[model.state]);
  const stop = running && state.run?.active
    ? h("button", { class: "btn btn-stop live-stop", type: "button", disabled: Boolean(stopping), "aria-busy": stopping ? "true" : null,
      dataset: { focusKey: "live-stop" }, title: "当前步骤结束后停下", onclick: () => actions.stopRun("cooperative") }, stopping ? "停止中" : "停止")
    : null;
  const done = model.state === "finished" && model.outcomeText !== model.step
    ? h("span", { class: `live-outcome is-${model.outcome === "succeeded" ? "success" : "warning"}` }, teamDisplayText(model.outcomeText) || "已结束")
    : null;
  const produce = Boolean(model.wing) || model.tasks.some((t) => t.name === "Wing" || t.name === S283_TASK);
  const { count, segs } = progressView(model, queueRows(model, state));
  return h("section", { class: `live-hero is-${tone}`, "aria-label": "当前运行" },
    h("div", { class: "live-hero-top" },
      pill,
      h("span", { class: "live-hero-title", text: produce ? "培育" : "日常" }),
      elapsed ? h("span", { class: "live-elapsed num", title: "已运行", text: elapsed }) : h("span", { class: "live-hero-gap" }), stop),
    h("div", { class: "live-hero-body" },
      stepView(model.stale ? "状态未更新，见游戏画面" : teamDisplayText(model.step) || "准备"),
      count),
    segs,
    facts || done ? h("div", { class: "live-progress" }, done, h("span", { class: "live-facts", text: facts })) : null);
}

/** Queue: one aligned row per task (icon, name, state mark) in two columns; the title carries the plain result. */
function queueCard(rows, state) {
  return h("ol", { class: "live-queue", "aria-label": "队列" }, rows.map((t) => h("li", {
    class: `live-qitem is-${t.state}`, title: teamDisplayText(t.text) || STATE_TEXT[t.state] || null },
  taskIcon(state, iconName(t.name), { size: 18 }),
  h("span", { class: "live-task-name", text: teamDisplayText(t.label) }),
  stateMark(t.state))));
}

function statBars(stats) {
  const max = Math.max(1, ...Object.values(stats)) * 1.1;
  return h("div", { class: "live-stats", role: "list", "aria-label": "属性" }, ATTRS.filter((k) => k in stats).map((k) => {
    const fill = h("span", { class: `live-bar-fill attr-${k.toLowerCase()}` });
    if (fill.style) fill.style.width = `${Math.round((stats[k] / max) * 100)}%`;
    return h("div", { class: `live-stat attr-${k.toLowerCase()}`, role: "listitem", title: `${k} ${stats[k]}` },
      h("span", { class: "live-stat-key", text: k }), h("span", { class: "live-bar", "aria-hidden": "true" }, fill),
      h("span", { class: "live-stat-val num", text: String(stats[k]) }));
  }));
}

/** Fans toward the season goal: value, a bar, the goal and what is left (goal = fans + fans_left). */
function fansRow(w) {
  if (w.fans === null) return null;
  const fmt = (n) => n.toLocaleString("ja-JP");
  if (w.fansLeft === null) {
    return h("div", { class: "live-fans" }, h("span", { class: "live-fans-key", text: "粉丝" }), h("b", { class: "live-fans-val num", text: fmt(w.fans) }));
  }
  const goal = w.fans + Math.max(0, w.fansLeft);
  const fill = h("span", { class: "live-bar-fill is-fans" });
  if (fill.style) fill.style.width = `${goal > 0 ? Math.min(100, Math.round((w.fans / goal) * 100)) : 0}%`;
  return h("div", { class: "live-fans", title: `粉丝 ${fmt(w.fans)} / 目标 ${fmt(goal)}` },
    h("span", { class: "live-fans-key", text: "粉丝" }),
    h("b", { class: "live-fans-val num", text: fmt(w.fans) }),
    h("span", { class: "live-bar live-fans-bar", "aria-hidden": "true" }, fill),
    h("span", { class: "live-fans-goal num" }, w.fansLeft > 0 ? `差 ${fmt(w.fansLeft)}` : "已达成"));
}

function wingHeader(w) {
  const pair = (k, v) => h("span", { class: "live-pair" }, h("span", { class: "live-pair-key", text: k }), h("b", { class: "live-pair-val num", text: v }));
  const pairs = [w.sp !== null ? pair("SP", String(w.sp)) : null, w.stamina !== null ? pair("体力", `${w.stamina}%`) : null].filter(Boolean);
  return h("section", { class: "live-card live-wing" },
    h("div", { class: "live-wing-head" }, h("span", { class: "live-h", text: "属性" }), pairs.length ? h("span", { class: "live-pairs" }, pairs) : null),
    w.stats ? statBars(w.stats) : h("p", { class: "muted small", text: "—" }),
    fansRow(w),
    w.live ? h("div", { class: "live-now-live" }, h("span", { class: "live-dot", "aria-hidden": "true" }), w.live.text) : null);
}

function scoreBar(score, max) {
  const fill = h("span", { class: "live-bar-fill" });
  if (fill.style) fill.style.width = `${score !== null && max > 0 ? Math.max(3, Math.round((Math.max(0, score) / max) * 100)) : 0}%`;
  return h("span", { class: "live-bar live-score-bar", "aria-hidden": "true" }, fill);
}

function decisionCard(d) {
  const shown = d.options.slice(0, OPTIONS_SHOWN);
  const max = Math.max(0, ...shown.map((o) => o.score ?? 0));
  const rows = shown.map((o) => h("li", { class: `live-option${o.chosen ? " is-chosen" : ""}`, title: o.why || null },
    o.chosen ? stateMark("done") : h("span", { class: "live-mark is-none", "aria-hidden": "true" }),
    h("span", { class: "live-option-label", text: o.label }),
    h("span", { class: "live-risk num", title: o.risk ? "失败风险" : null, text: o.risk ? `险${o.risk}%` : "" }),
    scoreBar(o.score, max),
    h("span", { class: "live-option-score num", title: "得分", text: o.score === null ? "—" : o.score.toFixed(1) })));
  return h("section", { class: "live-card live-decision", "aria-label": "本周行动" },
    h("div", { class: "live-h" }, "本周行动"), h("ol", { class: "live-options" }, rows));
}

/** 283 Stage 是当前任务，或本次运行只有它（准备阶段还没有当前任务）。 */
export function s283Page(model) {
  return Boolean(model && (model.current === S283_TASK || (!model.current && model.tasks.length === 1 && model.tasks[0].name === S283_TASK)));
}

/** Play label: 换牌, the hand role in Chinese (stage283-view ROLE), 盲出 for face-down cards, else 出牌. */
export function s283PlayLabel(play) {
  if (play.kind === "change" || play.role === "change") return "换牌";
  if (play.role === "blind") return "盲出";
  return roleLabel(play.role) || "出牌";
}

function timeline(events) {
  if (!events.length) return null;
  return h("section", { class: "live-card live-timeline-card", "aria-label": "历史" },
    h("div", { class: "live-h" }, "历史"),
    h("ol", { class: "live-timeline" }, events.slice().reverse().slice(0, EVENTS_SHOWN).map((e) => h("li", { class: `live-event is-${e.kind}` },
      h("span", { class: "live-event-kind", text: EVENT_TEXT[e.kind] || "·" }),
      h("span", { class: "live-event-text", text: teamDisplayText(e.text) }),
      h("span", { class: "live-event-at num", text: clockText(e.at) })))));
}

/** Everything that changes the picture except the clock fields (elapsed / updated / frame age). */
export function liveKey(state) {
  const raw = state.host?.run_live;
  const { age_s: _a, elapsed_s: _e, updated_at: _u, last_frame_at: _f, ...rest } = raw && typeof raw === "object" ? raw : {};
  return JSON.stringify([rest, state.run?.active, state.run?.stopping, state.taskStatus, state.runQueue]);
}

/**
 * Status tick on the 「运行中」 tab: when only the clock fields moved, update the elapsed time and the facts line in place
 * (no icon <img> is recreated, so nothing flickers) and return true; otherwise return false and the caller re-renders.
 */
export function updateLiveTick(root, state) {
  const panel = root?.querySelector?.("sc-live-panel");
  if (!panel) return false;
  if (panel._key !== liveKey(state) && !stageBusy(panel)) return false;
  const model = liveModel(state);
  if (!model) return false;
  const elapsed = panel.querySelector(".live-elapsed");
  if (elapsed && mmss(model.elapsed)) elapsed.textContent = mmss(model.elapsed);
  const facts = panel.querySelector(".live-facts");
  if (facts) facts.textContent = state.prefs?.developer === true ? factsText(model) : "";
  return true;
}

function factsText(model) {
  return [
    model.clicks.used !== null ? `点击 ${model.clicks.used}` : null,
    model.lastFrameAt ? `帧 ${ago(model.lastFrameAt, model.updatedAt) || "—"}` : null,
  ].filter(Boolean).join(" · ");
}

class LivePanel extends HTMLElement {
  set data(value) {
    this._data = value;
    this.render();
  }
  render() {
    const { state, actions } = this._data;
    ensureStyles();
    clear(this);
    this._key = liveKey(state);
    this.className = "panel live-panel log-page";
    const model = liveModel(state);
    if (!model) return;   // the tab exists only while a run is shown (app.js liveTab)
    const rows = queueRows(model, state);
    if (s283Page(model)) {   // 283 Stage 与辅助模式同一版面；日志在该页顶部
      const data = fromLive(model.stage283 || cleanS283({}), state.host, s283PlayLabel);
      const step = teamDisplayText(model.step) || "准备";
      this.append(h("div", { class: "panel-scroll page", dataset: { scrollKey: "live" } },
        stagePage(data, state, actions, { live: model, elapsed: mmss(model.elapsed), step }),
        rows.length > 1 ? h("section", { class: "live-card live-queue-card" }, queueCard(rows, state)) : null));
      return;
    }
    const w = model.wing;
    const queue = rows.length <= 1 ? null : h("section", { class: "live-card live-queue-card" }, queueCard(rows, state));
    this.append(h("div", { class: `panel-scroll live-scroll${w ? " is-produce" : ""}`, dataset: { scrollKey: "live" } },
      heroCard(model, state, actions),
      w ? wingHeader(w) : null,
      w?.decision ? decisionCard(w.decision) : null,
      w ? timeline(w.events) : null,
      queue));
    // 2026-11-28 (user): a Produce run keeps the whole page for its status; the log stays one tap away (日志 N).
    // The docked log column (≥ 1200 px) already shows it.
    if (w || (state.wide === "aside" && logsShown(state))) return;
    // 2026-11-20 (user: the lower half stayed empty): the log, newest first, fills the rest of the run view.
    this.append(h("section", { class: "live-log", "aria-label": "日志" },
      h("button", { class: "live-log-head", type: "button", title: "日志全部与筛选", onclick: () => actions.openLogs?.() },
        h("span", { class: "live-log-title", text: "日志" }), h("span", { class: "live-log-count num", text: String(visibleLogs(state).length) }),
        h("span", { class: "live-log-more" }, "筛选", icon("chevron", { size: 16, cls: "live-log-chevron" }))),
      h("div", { class: "log-body" }, logList(state))));
  }
}
customElements.define("sc-live-panel", LivePanel);
