// 主页「本周」：每天日常是否完成、本周培育的偶像。宿主只保留最近 20 次运行，所以本机另记一份，只留最近两周。
//   { days: { "2026-12-24": "d" | "w" }, produced: [{ key, week, idol, rank }] }
import { gameDay } from "./store.js";
import { loadLocal, saveLocal } from "./bridge.js";
import { weekCycle } from "./passive-readings.js";
import { liveTodayStatuses } from "./daily-panel.js";

export const WEEK_KEY = "sc-ui-week-log";
const LIGHT = new Set(["Startup", "ResourceRead", "MissionStatus"]);   // 只到首页读数的运行不算日常
const GOOD = new Set(["succeeded", "skipped"]);
const DAY = /^\d{4}-\d{2}-\d{2}$/;

export function cleanWeekLog(raw) {
  const days = Object.fromEntries(Object.entries(raw?.days || {}).filter(([d, m]) => DAY.test(d) && (m === "d" || m === "w")).sort().slice(-14));
  const produced = (Array.isArray(raw?.produced) ? raw.produced : []).filter((p) => p && typeof p.key === "string" && typeof p.week === "string")
    .map((p) => ({ key: p.key.slice(0, 80), week: p.week.slice(0, 20), idol: typeof p.idol === "string" ? p.idol.slice(0, 20) : null, rank: typeof p.rank === "string" ? p.rank.slice(0, 4) : null })).slice(-12);
  return { days, produced };
}
export const loadWeekLog = () => cleanWeekLog(loadLocal(WEEK_KEY));
export const saveWeekLog = (log) => saveLocal(WEEK_KEY, cleanWeekLog(log));

/** 本周七天的日期（周日起，日本时间 05:00 换日）。 */
export function weekDates(now = new Date()) {
  const start = Date.parse(`${weekCycle(now).slice(2)}T00:00:00Z`);
  return Array.from({ length: 7 }, (_, i) => new Date(start + i * 86400e3).toISOString().slice(0, 10));
}
/** 某一天的结果："d" 全部完成，"w" 有未完成，null 没有运行。 */
export function dayMark(runs, day) {
  const entries = Object.entries(liveTodayStatuses(runs || [], day)).filter(([name]) => !LIGHT.has(name));
  if (!entries.length) return null;
  return entries.every(([, status]) => GOOD.has(status)) ? "d" : "w";
}
/** 七天的标记："d" 完成、"w" 未完成、"-" 未运行、"n" 今天尚未完成、"f" 以后。同时返回补记后的日志。 */
export function weekMarks(runs, log, now = new Date(), today = null) {
  const now0 = gameDay(now), days = { ...log.days };
  const marks = weekDates(now).map((day) => {
    if (day > now0) return "f";
    const mark = (day === now0 ? today : null) || dayMark(runs, day);
    if (mark) days[day] = mark;
    return days[day] || (day === now0 ? "n" : "-");
  });
  return { marks, log: { ...log, days } };
}
/** 记一局培育的偶像与评价（同一局只记一次）。 */
export function addProduced(log, { key, idol = null, rank = null }, now = new Date()) {
  if (!key || log.produced.some((p) => p.key === key)) return log;
  return { ...log, produced: [...log.produced, { key, week: weekCycle(now), idol, rank }] };
}
export const producedThisWeek = (log, now = new Date()) => log.produced.filter((p) => p.week === weekCycle(now));
