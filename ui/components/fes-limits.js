// Linked limits of the shared フェス参加権 pool: rights used + reserve <= 20.
//   Match 次数 (fixed count)            <= 20 - reserve - Grade/彩排 use
//   Grade 每日次数 x (1 or 5 with 五倍消耗) <= 20 - reserve - Match fixed count
//   保留参加权 (either task)             <= 20 - everything planned to be used
// "reserve" is the larger of the enabled tasks' reserves, as in agent/core/fes_allocation.plan. Pure functions over the
// schema and the profile; the steppers use `fesLimit` to hide steps above the limit, `clampFesProfile` brings old or
// imported values within it. Match 「全部用完」 counts as 0 fixed (it takes what is left).
export const FES_POOL = 20;
export const BULK_COST = 5;

const COUNT_KEYS = { MatchSkip: "Match次数", GradeFes: "Grade每日次数" };
const RESERVE_KEYS = { MatchSkip: "Match参加权保留", GradeFes: "Grade参加权保留" };
const REASON = "使用数量与保留合计不超过 20";

const toInt = (v, fallback) => { const n = Number.parseInt(v, 10); return Number.isInteger(n) ? n : fallback; };

function parts(schema, tasks, removed, self) {
  const val = (t, key) => t.option?.[key] ?? schema.options[key]?.default_case;
  let match = null;
  let grade = null;
  for (const t of tasks || []) {
    if (!(t.name === self || (t.enabled && !(removed || []).includes(t.name)))) continue;
    if (t.name === "MatchSkip" && schema.options["Match次数"]) {
      const all = val(t, "Match次数") === "全部用完";
      match = { entry: t, all, count: all ? 0 : toInt(val(t, "Match次数"), 0), reserve: toInt(val(t, "Match参加权保留"), 0) };
    }
    if (t.name === "GradeFes" && schema.options["Grade每日次数"]) {
      const cost = val(t, "Grade五倍消耗") === "Yes" ? BULK_COST : 1;
      grade = { entry: t, count: toInt(val(t, "Grade每日次数"), 1), cost, reserve: toInt(val(t, "Grade参加权保留"), 0) };
    }
  }
  return { match, grade };
}

function limits({ match, grade }) {
  const reserve = Math.max(0, ...[match, grade].filter(Boolean).map((p) => p.reserve));
  const gradeUse = grade ? grade.count * grade.cost : 0;
  const matchUse = match ? match.count : 0;
  return {
    "Match次数": FES_POOL - reserve - gradeUse,
    "Grade每日次数": grade ? Math.floor((FES_POOL - reserve - matchUse) / grade.cost) : FES_POOL,
    "Match参加权保留": FES_POOL - gradeUse - matchUse,
    "Grade参加权保留": FES_POOL - gradeUse - matchUse,
  };
}

/** {max, reason} for a Match/Grade count or reserve option of `taskName` (null for any other option). */
export function fesLimit(state, taskName, key, tasks = state.profile?.tasks) {
  if (COUNT_KEYS[taskName] !== key && RESERVE_KEYS[taskName] !== key) return null;
  const max = limits(parts(state.schema, tasks, state.profile?.removed_tasks, taskName))[key];
  return Number.isFinite(max) ? { max: Math.max(0, max), reason: REASON } : null;
}

/** The profile with every Match/Grade count and reserve brought within the pool (the same object when nothing changes). */
export function clampFesProfile(schema, profile) {
  if (!profile || !Array.isArray(profile.tasks) || !schema?.options?.["Grade每日次数"]) return profile;
  const tasks = profile.tasks.map((t) => ({ ...t, option: { ...t.option } }));
  let changed = false;
  const set = (entry, key, value) => {
    const text = String(value);
    if ((entry.option[key] ?? schema.options[key]?.default_case) !== text) {
      entry.option[key] = text;
      changed = true;
    }
  };
  // 彩排 only: Very Hard exists on that page alone (the formal Grade page has no such button)
  for (const t of tasks) {
    if (t.name === "GradeFes" && t.option["Grade难度"] === "Very Hard"
      && (t.option["Grade模式"] ?? schema.options["Grade模式"]?.default_case) !== "フェスリハーサル") set(t, "Grade难度", "Hard");
  }
  const { match, grade } = parts(schema, tasks, profile.removed_tasks, null);
  const reserve = Math.max(0, ...[match, grade].filter(Boolean).map((p) => p.reserve));
  let gradeCount = grade?.count ?? 0;
  if (grade) {
    gradeCount = Math.max(1, Math.min(grade.count, Math.floor((FES_POOL - reserve - (match?.count ?? 0)) / grade.cost)));
    if (gradeCount !== grade.count) set(grade.entry, COUNT_KEYS.GradeFes, gradeCount);
  }
  let matchCount = match?.count ?? 0;
  if (match && !match.all) {
    matchCount = Math.max(1, Math.min(match.count, FES_POOL - reserve - gradeCount * (grade?.cost ?? 0)));
    if (matchCount !== match.count) set(match.entry, COUNT_KEYS.MatchSkip, matchCount);
  }
  // the plays that still do not fit (e.g. reserve 19 with 五倍消耗) leave the reserve to give way
  const use = gradeCount * (grade?.cost ?? 0) + matchCount;
  for (const p of [match, grade]) {
    if (!p) continue;
    const key = RESERVE_KEYS[p === match ? "MatchSkip" : "GradeFes"];
    const max = Math.max(0, FES_POOL - use);
    if (p.reserve > max) set(p.entry, key, max);
  }
  return changed ? { ...profile, tasks } : profile;
}
