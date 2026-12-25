// 定时: while the program is open, saved entries start runs by themselves at their local time. An entry
// has its own choice of tasks, also ones that are not in the 任务 list; they run in list order with the list's settings
// (own-runs.js). A saved entry is the consent for their natural stamina. The first half is pure logic; app.js feeds it the state every few seconds and starts through the same actions as the 开始 buttons, so every
// host check and spend rule stays the same.
//   prefs.schedule = [{ id, on, time: "HH:MM", days: [1..7] (1 = 周一), tasks: [name], since: ms }]
//   log (this device) = { [id]: { done: ms, skip: ms, last: { at, outcome, reason } } }; done / skip = start times
import { ackedTasks } from "./acks.js";
import { liveTodayStatuses } from "./daily-panel.js";
import { dailyRunState, startBlockers, isDevTask, taskInQueue, taskName, taskShown } from "./display.js";
import { glyph, h, icon, nextId, symBtn } from "./dom.js";
import { dayRuns, doneNames, isOwnRun, namesText, withNames } from "./own-runs.js";
import { setSegments } from "./settings-rows.js";
import { gameDay } from "./store.js";
import { ensureStyles } from "./task-add.js";
import { taskIcon } from "./task-icons.js";
import { timeWheel } from "./time-wheel.js";

export const COUNTDOWN_MS = 30_000;       // shown with 跳过 before a run starts
export const QUIET_MS = 3 * 60_000;       // someone is playing: wait until the game was not clicked for this long
export const STEP_MS = 5_000;
export const LOG_KEY = "sc-ui-schedule";
export const MAX_ENTRIES = 8;
const HOUR = 3_600_000, MIN_WINDOW = 3 * HOUR;
const DAY = ["一", "二", "三", "四", "五", "六", "日"];
const ALL_DAYS = [1, 2, 3, 4, 5, 6, 7];
const REPEATS = { every: ALL_DAYS, work: [1, 2, 3, 4, 5], weekend: [6, 7] };
const TIME_RE = /^([01]\d|2[0-3]):[0-5]\d$/;

/** What an entry runs: "商店、训练、W.I.N.G.", in list order. */
export const entryLabel = (state, entry) => (entry.tasks.length ? namesText(state, inOrder(state, entry.tasks)) : "未选任务");
// a timed start is always a live run: developer tasks have none
const inOrder = (state, names) => (state.profile?.tasks || []).map((t) => t.name).filter((n) => names.includes(n) && !isDevTask(state, n));

export function entriesOf(prefs) {
  const seen = new Set();
  return (Array.isArray(prefs?.schedule) ? prefs.schedule : []).filter((e) => e && typeof e.id === "string" && !seen.has(e.id) && seen.add(e.id)
    && TIME_RE.test(e.time)).slice(0, MAX_ENTRIES).map((e) => ({
    id: e.id, on: e.on === true, time: e.time, tasks: [...new Set((Array.isArray(e.tasks) ? e.tasks : []).filter((n) => typeof n === "string"))],
    days: [...new Set((Array.isArray(e.days) ? e.days : []).filter((d) => ALL_DAYS.includes(d)))].sort(),
    since: Number.isFinite(e.since) ? e.since : 0 }));
}

const clockOn = (now, offset, time) => {
  const [hour, minute] = time.split(":").map(Number), d = new Date(now);
  return new Date(d.getFullYear(), d.getMonth(), d.getDate() + offset, hour, minute).getTime();
};

/** The start on the local day `offset` days from now, or null: a day that is not chosen, or before the entry was set. */
function startOn(entry, now, offset) {
  const at = clockOn(now, offset, entry.time);
  if (at < entry.since || !(entry.tasks.length) || !entry.days.includes(new Date(at).getDay() || 7)) return null;
  // it may still start until midnight, at least for three hours
  return { entry, at, end: Math.max(clockOn(now, offset + 1, "00:00"), at + MIN_WINDOW) };
}
const handled = (rec, at) => (rec?.done || 0) >= at || rec?.skip === at;

/** Starts whose time has come and that were not run, skipped or given up: earliest first, then in list order. */
export function dueStarts(entries, log, now) {
  return entries.filter((e) => e.on).flatMap((e) => [-1, 0].map((day) => startOn(e, now, day)))
    .filter((s) => s && s.at <= now && now <= s.end && !handled(log?.[s.entry.id], s.at)).sort((a, b) => a.at - b.at);
}

/** The next start of one entry: a waiting one, else the coming one. */
export function nextStart(entry, log, now) {
  if (!entry.on) return null;
  for (let day = -1; day <= 14; day += 1) {
    const s = startOn(entry, now, day);
    if (s && now <= s.end && !handled(log?.[entry.id], s.at)) return s;
  }
  return null;
}
/** The next start of all entries (主页, 开始 bar), or null. */
export function nextOf(entries, log, now) {
  return entries.map((e) => nextStart(e, log, now)).filter(Boolean).sort((a, b) => a.at - b.at)[0] || null;
}

const midnight = (ms) => new Date(ms).setHours(0, 0, 0, 0);
export function whenText(at, now) {
  const d = new Date(at), clock = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  const days = Math.round((midnight(at) - midnight(now)) / (24 * HOUR));
  return days === 0 ? clock : days === 1 ? `明天 ${clock}` : days === -1 ? `昨天 ${clock}` : `周${DAY[(d.getDay() || 7) - 1]} ${clock}`;
}
export function daysLabel(days) {
  const key = days.join("");
  return key === "1234567" ? "每天" : key === "12345" ? "工作日" : key === "67" ? "周末" : days.length ? `周${days.map((d) => DAY[d - 1]).join("、")}` : "未选星期";
}

/** One look. `busy(entry, at)`: why this entry cannot start now (or null); `clicks`: the host's count of the user's own game
 *  clicks. Returns { memory, act, start, missed, wait }: act = null | "countdown" | "hold" (called off) | "start";
 *  missed = starts whose day passed while they waited; wait = { id, reason } of the first waiting start. */
export function scheduleStep(memory, { entries, log = {}, now, busy = () => null, clicks = 0 }) {
  const m = { clicks, clickedAt: null, target: null, waiting: {}, ...memory };
  const clickedAt = clicks !== m.clicks ? now : m.clickedAt;
  const playing = clickedAt !== null && now - clickedAt < QUIET_MS ? "正在操作游戏" : null;
  const due = dueStarts(entries, log, now).map((s) => ({ ...s, reason: busy(s.entry, s.at) || playing }));
  const waiting = Object.fromEntries(due.filter((s) => s.reason).map((s) => [s.entry.id, s]));
  const missed = Object.values(m.waiting).filter((s) => now > s.end && !handled(log[s.entry.id], s.at)
    && entries.some((e) => e.id === s.entry.id && e.on && e.time === s.entry.time));
  const ready = due.find((s) => !s.reason) || null, held = m.target;
  const same = ready && held && ready.entry.id === held.id && ready.at === held.at;
  const out = (target, act, start = null) => ({ memory: { clicks, clickedAt, target, waiting }, act, start, missed,
    wait: !ready && due.length ? { id: due[0].entry.id, reason: due[0].reason } : null });
  if (!ready) return out(null, held ? "hold" : null);
  if (!same) return out({ id: ready.entry.id, at: ready.at, startAt: now + COUNTDOWN_MS }, "countdown", ready);
  return now < held.startAt ? out(held, null, ready) : out(null, "start", ready);
}

// ---------------------------------------------------------------- what an entry runs
/** Daily tasks that finished after the start time `at`: a start that had to wait, or a program opened later, does not run
 *  them a second time. A task done before `at` runs again (user 2026-12-25). */
const doneSince = (state, at, day) => { const today = liveTodayStatuses(dayRuns(state).filter((r) => Date.parse(r.finished_at || r.started_at) >= at), day);
  return (name) => !isOwnRun(name) && today[name] === "succeeded"; };
/** The tasks the start at `at` runs, in list order. A daily task whose result today is still uncertain is left out; a
 *  Produce row always runs. */
export function entryNames(state, entry, at, now = new Date()) {
  const day = gameDay(now), today = liveTodayStatuses(dayRuns(state), day), acked = ackedTasks(state, day), done = doneSince(state, at, day);
  const names = inOrder(state, entry.tasks).filter((name) => taskInQueue(state, name) && !done(name)
    && (isOwnRun(name) || !(["uncertain", "takeover"].includes(today[name]) && !acked.includes(name))));
  return names.some((name) => name !== "Startup") ? names : [];
}
/** The result of a start with nothing left to run (entryNames is empty): all done since `at`, or a task's result is still
 *  uncertain, or no chosen task can run. */
export function idleResult(state, entry, at, now = new Date()) {
  const done = doneSince(state, at, gameDay(now));
  const names = inOrder(state, entry.tasks).filter((name) => name !== "Startup" && taskInQueue(state, name));
  const open = names.filter((name) => !done(name));
  return !names.length ? { outcome: "refused", reason: "没有可运行的任务" }
    : open.length ? { outcome: "refused", reason: `${namesText(state, open)}结果待核对` } : { outcome: "done", reason: null };
}
/** The daily run of the ticked tasks; 启动游戏 always comes along (the game may have returned to the title screen). */
export const scheduledState = (state, options) => withStartup(dailyRunState(state, options));
const withStartup = (state) => ({ ...state, profile: { ...state.profile,
  removed_tasks: (state.profile.removed_tasks || []).filter((n) => n !== "Startup"),
  tasks: state.profile.tasks.map((t) => (t.name === "Startup" ? { ...t, enabled: true } : t)) } });
/** 启动游戏 alone: runs before a Produce entry, which starts from the game's home page. */
export const startupState = (state) => withStartup({ ...state, profile: { ...state.profile, tasks: state.profile.tasks.map((t) => ({ ...t, enabled: false })) } });
// ---------------------------------------------------------------- 任务页「定时」, the 开始 bar and 主页
const OUTCOME = { running: ["", "运行中"], succeeded: ["ok", "完成"], failed: ["bad", "失败"], uncertain: ["warn", "结果不确定"],
  done: ["", "已完成，未重复运行"], stopped: ["warn", "已停止"], refused: ["warn", "未运行"], missed: ["warn", "未运行"] };
/** The last result of an entry: { tone, text, title } or null. */
export function lastResult(rec, now, activeRun = null) {
  const last = rec?.last;
  if (!last || !OUTCOME[last.outcome]) return null;
  // the program was closed during that run: its result is in 运行记录, not here
  const [tone, word] = last.outcome === "running" && !activeRun ? ["", "已开始"] : OUTCOME[last.outcome];
  const text = last.outcome === "running" && activeRun ? word : `${whenText(last.at, now)} ${word}`;
  return { tone, text, title: last.reason || null };
}

let justAdded = null;    // a new entry opens for editing once
let ownDays = null;      // the entry whose single days are shown although they make 每天 / 工作日 / 周末

/** A small dialog with 确定; outside the page, so a status tick does not redraw it. */
function openDialog(title, cls, body, okKey, onOk, okText = "确定") {
  ensureStyles();
  const id = nextId("schedule"), dialog = h("dialog", { class: `dialog task-add-dialog ${cls}`, "aria-labelledby": id });
  const close = () => { dialog.close(); dialog.remove(); }, ok = () => { close(); onOk(); };
  dialog.append(h("div", { class: "task-add-head" }, h("h2", { id, class: "dialog-title", text: title }),
    h("button", { class: "icon-btn", type: "button", "aria-label": "关闭", title: "关闭", onclick: close }, icon("close", { size: 16 }))), body,
  h("div", { class: "dialog-actions" }, h("button", { class: "btn btn-primary", type: "button", dataset: { focusKey: okKey }, onclick: ok }, okText)));
  dialog.addEventListener("cancel", (event) => { event.preventDefault(); close(); });
  dialog.addEventListener("click", (event) => { if (event.target === dialog) close(); });
  document.body.append(dialog);
  dialog.showModal();
  return dialog;
}
/** Slide to a time; 确定 saves. */
export function openScheduleTime(entry, onSave) {
  const wheel = timeWheel(entry.time, "schedule-time");
  const dialog = openDialog("选择时间", "schedule-time-dialog", wheel.view, "schedule-time-ok", () => { if (wheel.value() !== entry.time) onSave(wheel.value()); });
  wheel.start();
  return dialog;
}

/** Every task an entry can run: the rows of the 任务 list, then the others. */
export function scheduleTasks(state) {
  const names = state.profile.tasks.map((t) => t.name).filter((n) => !isDevTask(state, n) && taskInQueue(state, n));
  return [...names.filter((n) => taskShown(state, n)), ...names.filter((n) => !taskShown(state, n))];
}
/** Tick tasks of a list. `needed`: the button waits for the first tick. */
function pickTasks(state, title, names, tasks, onOk, { okText, needed = false } = {}) {
  const picked = new Set(tasks), ok = () => dialog.querySelector('[data-focus-key="schedule-pick-ok"]');
  const row = (name) => {
    const box = h("input", { type: "checkbox", class: "checkbox", dataset: { focusKey: `schedule-pick-${name}` },
      onchange: () => { if (picked.has(name)) picked.delete(name); else picked.add(name); if (needed) ok().disabled = !picked.size; } });
    box.checked = picked.has(name);
    return h("label", { class: "task-add-item" }, box, taskIcon(state, name, { size: 24 }), h("span", { class: "task-add-name", text: taskName(state, name) }));
  };
  const dialog = openDialog(title, "schedule-dialog", h("div", { class: "task-add-list" }, names.map(row)), "schedule-pick-ok", () => onOk(names.filter((n) => picked.has(n))), okText);
  if (needed) ok().disabled = !picked.size;
  return dialog;
}
/** Tick the tasks of one entry; 确定 saves. */
export const openScheduleTasks = (state, entry, onSave) => pickTasks(state, `${entry.time} 的任务`, scheduleTasks(state), entry.tasks, onSave);
/** 「再次运行」 (user 2026-12-25): tasks for one more run today; the ticks of the 任务 list stay as they are. */
export const openRerun = (state, onRun) => pickTasks(state, "再次运行", scheduleTasks(state).filter((n) => taskShown(state, n)), [], onRun, { okText: "开始", needed: true });

function entryRow(state, actions, entries, entry, now) {
  const rec = state.scheduleLog?.[entry.id];
  // a new time counts from now on: 09:00 set at 15:00 starts tomorrow
  const save = (change) => actions.setPref("schedule", entries.map((e) => (e.id === entry.id
    ? { ...e, ...change, ...("on" in change || "time" in change || "days" in change ? { since: Date.now() } : {}) } : e)));
  const wait = state.scheduleWait?.id === entry.id ? state.scheduleWait.reason : null;
  const last = lastResult(rec, now, state.run?.active);
  const name = entryLabel(state, entry), names = inOrder(state, entry.tasks);
  const toggle = h("button", { class: `toggle${entry.on ? " is-on" : ""}`, type: "button", role: "switch", "aria-checked": String(entry.on), "aria-label": `${entry.time} ${name}`,
    dataset: { focusKey: `schedule-on-${entry.id}` }, onclick: (event) => { event.preventDefault(); event.stopPropagation(); save({ on: !entry.on }); } },
  h("span", { class: "toggle-track" }, h("span", { class: "toggle-thumb" })));
  const result = !last ? null : last.tone === "ok" ? [whenText(rec.last.at, now), h("span", { class: "schedule-last ok", role: "img", "aria-label": "完成", title: "完成" }, glyph("check", { size: 16 }))]
    : h("span", { class: `schedule-last ${last.tone}`.trim(), title: last.title }, last.text);
  const same = Object.keys(REPEATS).find((k) => REPEATS[k].join() === entry.days.join()), repeat = ownDays === entry.id || !same ? "own" : same;
  const setRepeat = (key) => { ownDays = key === "own" ? entry.id : null; save(key === "own" ? {} : { days: REPEATS[key] }); };
  const days = repeat !== "own" ? null : h("div", { class: "schedule-days", role: "group", "aria-label": "星期" }, DAY.map((text, i) => {
    const day = i + 1, on = entry.days.includes(day);
    return h("button", { type: "button", class: `chip${on ? " is-on" : ""}`, "aria-pressed": String(on), "aria-label": `周${text}`, dataset: { focusKey: `schedule-day-${entry.id}-${day}` },
      onclick: () => { ownDays = entry.id; save({ days: on ? entry.days.filter((d) => d !== day) : [...entry.days, day].sort() }); } }, text);
  }));
  const errors = entry.on ? startBlockers(withNames(state, entry.tasks)) : [];
  const row = h("details", { class: `schedule-row${entry.on ? " is-on" : ""}`, dataset: { openKey: `schedule-${entry.id}`, schedule: entry.id } },
    h("summary", {}, h("span", { class: "schedule-clock num", text: entry.time }),
      h("div", { class: "task-name-col" }, h("span", { class: "task-title", text: name, title: name }),
        h("span", { class: "task-sub", title: wait || null }, h("span", { class: wait ? "schedule-last warn" : null }, wait ? `等待：${wait}` : daysLabel(entry.days)), result ? " · " : null, result)),
      toggle, h("span", { class: "icon-btn expand", "aria-hidden": "true" }, icon("chevron", { size: 16 }))),
    h("div", { class: "schedule-body" },
      h("div", { class: "schedule-line" }, h("button", { type: "button", class: "schedule-time num", title: "选择时间", "aria-label": `时间 ${entry.time}`, "aria-haspopup": "dialog",
        dataset: { focusKey: `schedule-time-${entry.id}` }, onclick: () => openScheduleTime(entry, (time) => save({ time })) }, entry.time),
        setSegments(`schedule-repeat-${entry.id}`, [["every", "每天"], ["work", "工作日"], ["weekend", "周末"], ["own", "自选"]], repeat, setRepeat)),
      days,
      h("div", { class: "schedule-line" },
        h("button", { type: "button", class: "schedule-pick", "aria-label": `任务：${name}`, title: "选择任务", dataset: { focusKey: `schedule-tasks-${entry.id}` },
          onclick: () => openScheduleTasks(state, entry, (tasks) => save({ tasks })) },
        names.length ? names.map((n) => h("span", { title: taskName(state, n) }, taskIcon(state, n, { size: 22 }))) : h("span", { text: "选择任务" }), glyph("next", { size: 16 })),
        symBtn("trash", "", "删除", `schedule-del-${entry.id}`, () => actions.setPref("schedule", entries.filter((e) => e.id !== entry.id)))),
      errors.map((e) => h("p", { class: "schedule-error", role: "alert", text: `${taskName(state, e.name)}：${e.errors[0]}` }))));
  if (justAdded === entry.id) { row.setAttribute("open", ""); justAdded = null; }
  return row;
}

/** 「定时任务」 under the task list: one row per entry, opened to edit it. */
export function scheduleSection(state, actions) {
  const entries = entriesOf(state.prefs), now = state.now ? new Date(state.now).getTime() : Date.now();
  const add = () => {
    const id = `t${Date.now().toString(36)}`;
    justAdded = id;
    const taken = new Set(entries.map((e) => e.time));
    const time = Array.from({ length: 24 }, (_, i) => `${String((9 + i) % 24).padStart(2, "0")}:00`).find((t) => !taken.has(t));
    // starts as what 开始 runs today, with what is already done
    const done = doneNames(state, gameDay(new Date(now))), tasks = state.profile.tasks.filter((t) => taskShown(state, t.name) && (t.enabled || done.includes(t.name))).map((t) => t.name);
    actions.setPref("schedule", [...entries, { id, on: true, time, days: ALL_DAYS, tasks, since: Date.now() }]);
    requestAnimationFrame(() => document.querySelector(`[data-schedule="${id}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" }));
  };
  return h("section", { class: "schedule", "aria-label": "定时任务", dataset: { schedule: "section" } },
    h("div", { class: "schedule-head" }, h("h2", {}, "定时任务"),
      entries.length < MAX_ENTRIES ? symBtn("plus", "push", "新建", "schedule-add", add, { title: "新建定时任务（程序开着、未锁屏时到点自动运行）" }) : null),
    entries.length ? h("div", { class: "schedule-list" }, entries.map((entry) => entryRow(state, actions, entries, entry, now))) : null);
}

const nextFor = (state) => {
  const now = state.now ? new Date(state.now).getTime() : Date.now(), next = nextOf(entriesOf(state.prefs), state.scheduleLog, now);
  return next && { ...next, when: next.at <= now ? "等待中" : whenText(next.at, now), label: entryLabel(state, next.entry), names: entryLabel(state, next.entry).split("、"), wait: next.at <= now ? state.scheduleWait?.reason || null : null };
};
/** Beside 开始: the next start, "14:00 日常 +2"; a click shows 「定时」. */
export function scheduleChip(state, actions) {
  const next = nextFor(state);
  if (!next) return null;
  const [head, ...more] = next.names;
  return h("button", { type: "button", class: "schedule-chip num", title: [`定时任务：${next.when} ${next.label}`, next.wait].filter(Boolean).join("\n"), dataset: { focusKey: "schedule-chip" },
    onclick: () => actions.openSchedule() }, glyph("clock", { size: 16 }), h("span", {}, `${next.when} ${head}${more.length ? ` +${more.length}` : ""}`));
}
/** 主页: one line with the next start. */
export function scheduleLine(state, actions) {
  const next = nextFor(state);
  if (!next) return null;
  return h("section", { class: "next-run", "aria-label": "下一个定时任务", dataset: { key: "schedule" } },
    h("button", { type: "button", title: next.wait || "定时任务", dataset: { focusKey: "home-schedule" }, onclick: () => actions.openSchedule() },
      glyph("clock", { size: 16 }), h("b", { class: "num" }, next.when), h("span", {}, next.label), glyph("next", { size: 16 })));
}
