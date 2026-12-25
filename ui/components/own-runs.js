// Produce as ordinary rows of the 任务 list (「直接让用户排任务」): W.I.N.G., say "Halo" and 283 Stage are tasks
// of the 方案 like the others (tick, drag, 「…」, 「添加任务」), set up on 「培育」. The engine never mixes them with the daily tasks,
// so app.js runs the ticked rows in list order as legs: neighbouring daily tasks together, each Produce row by itself.
// A ticked row is the consent for its natural stamina. 定时 (schedule.js) runs its own choice of rows the same way.
import { SCENARIO_CASES, SCENARIO_OPTION, WING_TASK, taskName, taskShown, wingBlockers, wingRunState } from "./display.js";
import { liveTodayStatuses } from "./daily-panel.js";
import { gameDay, inPlan } from "./store.js";

export const OWN_RUNS = { WingRun: "wing", HaloRun: "halo", Stage283Run: "stage283" };
export const isOwnRun = (name) => Object.hasOwn(OWN_RUNS, name);
const RUNS_OPTION = "培育局数", AFTER_REWARD = "Produce报酬后OK";
const runsOf = (entry) => { const n = Number(entry?.option?.[RUNS_OPTION]); return Number.isInteger(n) && n >= 1 && n <= 5 ? n : 1; };
export const ownItem = (entry) => ({ name: entry.name, kind: OWN_RUNS[entry.name], runs: runsOf(entry) });

/** Ticked rows of the 任务 list, in list order. */
export const tickedNames = (state) => (state.profile?.tasks || []).filter((t) => t.enabled && taskShown(state, t.name)).map((t) => t.name);

/** The state with exactly `names` ticked. A task the current 方案 does not have keeps the settings of the 方案 that has it. */
export function withNames(state, names) {
  const homes = [state.presetEdits?.daily, ...(state.plans || [])].filter(Boolean);
  const elsewhere = (name) => homes.find((p) => !(p.removed_tasks || []).includes(name) && p.tasks?.some((t) => t.name === name))?.tasks.find((t) => t.name === name);
  return { ...state, profile: { ...state.profile, removed_tasks: (state.profile.removed_tasks || []).filter((n) => !names.includes(n)),
    tasks: state.profile.tasks.map((t) => ({ ...t, enabled: names.includes(t.name), option: { ...t.option, ...(names.includes(t.name) && !inPlan(state.profile, t.name) ? elsewhere(t.name)?.option : null) } })) } };
}

/** The runs of the ticked rows: [{ kind: "daily", names } | { name, kind, runs }]. */
export function runLegs(state) {
  const legs = [];
  for (const entry of (state.profile?.tasks || []).filter((t) => t.enabled && taskShown(state, t.name))) {
    if (isOwnRun(entry.name)) legs.push(ownItem(entry));
    else if (legs.at(-1)?.kind === "daily") legs.at(-1).names.push(entry.name);
    else legs.push({ kind: "daily", names: [entry.name] });
  }
  return legs;
}
export const legNames = (leg) => leg.names || [leg.name];
export const namesText = (state, names) => names.map((name) => taskName(state, name)).join("、");

/** W.I.N.G. / Halo as set up on 「培育」, with this row's 剧本 and 局数. */
export function ownRunState(state, item) {
  const s = wingRunState(state);
  if (!s) return null;
  const option = { [SCENARIO_OPTION]: SCENARIO_CASES[item.kind], Produce次数: String(item.runs) };
  const known = Object.fromEntries(Object.entries(option).filter(([key]) => state.schema.options?.[key]));
  return { ...s, profile: { ...s.profile, tasks: s.profile.tasks.map((t) => (t.name === WING_TASK ? { ...t, option: { ...t.option, ...known } } : t)) } };
}

/** Why a ticked row cannot run as set up on 「培育」 (display.taskErrors). */
export function ownRunErrors(state, entry) {
  if (!entry || OWN_RUNS[entry.name] === "stage283") return [];
  const s = ownRunState(state, ownItem(entry));
  if (!s) return ["没有可用的设置"];
  const errors = [...(wingBlockers(s)[0]?.errors || [])];
  const wing = s.profile.tasks.find((t) => t.name === WING_TASK);
  const confirms = (wing.option?.[AFTER_REWARD] ?? state.schema.options?.[AFTER_REWARD]?.default_case) === "Yes";
  // the next task starts from the game's home page, which needs Maa to leave the reward page
  const rows = state.profile.tasks, later = rows.slice(rows.findIndex((t) => t.name === entry.name) + 1).some((t) => t.enabled && taskShown(state, t.name));
  if (entry.enabled && later && !confirms) errors.push("后面还有任务，需开启「读取后确认」");
  return errors;
}

/** Today's results: the host's run history and the finished Produce rows (this device; the history knows no row names). */
export const dayRuns = (state) => [...(state.ownRuns || []), ...(state.runs || [])];
/** state.ownRuns with one more result; earlier days are dropped. */
export function addOwnRun(list, name, { startedAt, outcome, reason = null }) {
  const day = gameDay(new Date(startedAt));
  return [{ id: `own-${Date.parse(startedAt)}-${name}`, mode: "supervised_daily", started_at: startedAt, tasks: [{ name, status: outcome, reason }] },
    ...(Array.isArray(list) ? list : []).filter((r) => r?.started_at && gameDay(new Date(r.started_at)) === day)].slice(0, 30);
}
export const doneNames = (state, day) => { const today = liveTodayStatuses(dayRuns(state), day); return Object.keys(today).filter((name) => today[name] === "succeeded"); };
