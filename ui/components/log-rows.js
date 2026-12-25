// Host log lines -> what the player reads. One row per task (结果、用时、原因) instead of 开始 / 结束 / 原因 lines;
// click, recognition-node and process-output lines are 调试 (开发者选项 only). Pure, so node tests can import it.
import { outcomeText } from "./outcomes.js";

const TECHNICAL = new Set(["node", "click", "refusal", "stderr", "snapshot", "end", "recap"]);
const STATUS = { 成功: "succeeded", 失败: "failed", 跳过: "skipped", 不确定: "uncertain", 需要你操作: "takeover", 未执行: "guard_refused" };
const at = (log) => (typeof log.ts === "number" ? log.ts : Date.parse(log.ts));

export function duration(ms) {
  const s = Math.round(ms / 1000);
  if (!(s >= 0)) return "";
  return s < 60 ? `${s} 秒` : s < 3600 ? `${Math.floor(s / 60)} 分 ${s % 60} 秒` : `${Math.floor(s / 3600)} 小时 ${Math.floor((s % 3600) / 60)} 分`;
}

/** A line's level as shown: technical kinds are never warnings. */
export const logLevel = (log) => (TECHNICAL.has(log.kind) ? "debug" : log.level);

/** Rows oldest first: { ts, level, task, text, status?, took? }. `status` marks a task row (its name is the title). */
export function logRows(logs, { dev = false } = {}) {
  const rows = [], open = new Map(), ended = new Map();
  for (const log of logs) {
    const level = logLevel(log), task = log.task || null;
    if (level === "debug" && !dev) continue;
    if (log.kind === "task_start" && task) {
      const row = { ts: log.ts, level: "info", task, status: "running", text: "", from: at(log) };
      open.set(task, row); ended.delete(task); rows.push(row);
      continue;
    }
    if (log.kind === "task_end" && task) {
      const match = /^结束：([^（]+)(?:（([\s\S]*)）)?$/.exec(log.text);
      const old = open.get(task), i = old ? rows.indexOf(old) : -1;
      if (i >= 0) rows.splice(i, 1);
      open.delete(task);
      const row = { ts: log.ts, level, task, status: STATUS[match?.[1]] || null, text: match ? outcomeText(match[2] || "", task) || "" : log.text,
        took: old ? duration(at(log) - old.from) : "" };
      ended.set(task, row); rows.push(row);
      continue;
    }
    if (log.kind === "task_reason" && task) {   // the final reason replaces the live one; the task keeps one row
      const text = outcomeText(log.text.replace(/^原因：/, ""), task), status = level === "error" ? "failed" : "uncertain";
      const row = ended.get(task) || open.get(task);
      if (row) { Object.assign(row, { text, status, level, ts: log.ts }); open.delete(task); continue; }
      rows.push({ ts: log.ts, level, task, status, text });
      continue;
    }
    if (log.kind === "run") {   // a new run or its end: a task left without a result is no longer running
      for (const row of open.values()) row.status = null;
      open.clear(); ended.clear();
    }
    rows.push({ ts: log.ts, level, task, text: log.text });
  }
  return rows;
}
