// 2026-12-03 (user): a task that succeeded today (game day, JST 05:00) is unticked by itself and ticked again the next game
// day, but only if the auto-untick was what unticked it. The memory lives in the panel's own storage (like the plans):
//   { day, entries: [{ plan, name }], seen: [run ids] }
// `plan` = the plan (null: a 预设) whose tick was taken; `seen` = runs already handled, so a task the user ticks again
// is not unticked a second time by the same run. Pure helpers first (node-tested), storage wrappers below.
import { gameDay } from "./store.js";
import { loadLocal, saveLocal } from "./bridge.js";
import { dayStatus } from "./outcomes.js";

export const TICKS_KEY = "sc-ui-day-ticks";
const MAX_SEEN = 60;

export const emptyTicks = (day = null) => ({ day, entries: [], seen: [] });

export function cleanTicks(raw) {
  const entries = (Array.isArray(raw?.entries) ? raw.entries : [])
    .filter((e) => e && typeof e.name === "string" && (e.plan === null || typeof e.plan === "string"))
    .map((e) => ({ plan: e.plan, name: e.name }));
  return { day: typeof raw?.day === "string" ? raw.day : null, entries,
    seen: (Array.isArray(raw?.seen) ? raw.seen : []).filter((x) => typeof x === "string").slice(-MAX_SEEN) };
}

export const loadTicks = () => cleanTicks(loadLocal(TICKS_KEY));
export const saveTicks = (ticks) => saveLocal(TICKS_KEY, ticks);

const runKey = (run) => String(run.id ?? run.started_at ?? "");

/**
 * Untick, in `profile`, every ticked task that succeeded today in a run not handled yet (only runs that played the game).
 * Returns { profile, ticks, changed } (`ticks` is also updated when only run ids were marked seen).
 */
export function untickDone(profile, runs, day, ticks, activePlan = null) {
  const memory = ticks.day === day ? ticks : emptyTicks(day);
  const entries = [...memory.entries];
  const seen = [...memory.seen];
  const done = new Set();
  for (const run of runs || []) {
    const key = runKey(run);
    if (!key || seen.includes(key) || (run.mode && run.mode !== "supervised_daily")) continue;
    const at = Date.parse(run.started_at || "");
    if (!Number.isFinite(at) || gameDay(new Date(at)) !== day) continue;
    seen.push(key);
    for (const t of run.tasks || []) if (dayStatus(t) === "succeeded") done.add(t.name);
  }
  const names = profile.tasks.filter((t) => t.enabled && done.has(t.name) && !(profile.removed_tasks || []).includes(t.name)).map((t) => t.name);
  for (const name of names) if (!entries.some((e) => e.plan === activePlan && e.name === name)) entries.push({ plan: activePlan, name });
  const next = { day, entries, seen: seen.slice(-MAX_SEEN) };
  if (!names.length) return { profile, ticks: next, changed: false };
  return { profile: { ...profile, tasks: profile.tasks.map((t) => (names.includes(t.name) ? { ...t, enabled: false } : t)) }, ticks: next, changed: true };
}

/** A manual (un)tick takes the task out of the memory, so the next day does not tick it again. */
export function forgetTicks(ticks, names, activePlan = undefined) {
  const drop = new Set(names);
  const entries = ticks.entries.filter((e) => !drop.has(e.name) || (activePlan !== undefined && e.plan !== activePlan));
  return entries.length === ticks.entries.length ? ticks : { ...ticks, entries };
}

/**
 * New game day: tick the remembered tasks again, in their plan (`plans`) and, when that plan (or a 预设, plan null) is the
 * selected one, in the live `profile`. Returns { plans, profile, ticks, changed } with an emptied memory for `day`.
 */
export function retickForDay(plans, profile, activePlan, ticks, day, consent = {}) {
  // a re-ticked task that consents by its tick gets its consent back too (issue #2, 2026-12-15)
  const tick = (t) => ({ ...t, enabled: true, ...(consent[t.name] ? { option: { ...t.option, [consent[t.name]]: "Yes" } } : {}) });
  if (!ticks.day || ticks.day === day) return { plans, profile, ticks, changed: false };
  let nextPlans = plans;
  let nextProfile = profile;
  let changed = false;
  for (const { plan, name } of ticks.entries) {
    const stored = plan === null ? null : nextPlans.find((p) => p.name === plan);
    if (stored && !(stored.removed_tasks || []).includes(name)) {
      nextPlans = nextPlans.map((p) => (p === stored ? { ...p, tasks: p.tasks.map((t) => (t.name === name && t.enabled !== true ? tick(t) : t)) } : p));
      changed = true;
    }
    if (plan === activePlan && !(nextProfile.removed_tasks || []).includes(name)) {
      nextProfile = { ...nextProfile, tasks: nextProfile.tasks.map((t) => (t.name === name && !t.enabled ? tick(t) : t)) };
      changed = true;
    }
  }
  return { plans: nextPlans, profile: nextProfile, ticks: emptyTicks(day), changed };
}
