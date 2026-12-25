// 日志 (2026-12-24, user: one entry, a drawer): the 日志 button in the header opens it over the current page, so the page and
// the tabs stay where they are; from 1200 px it is a column beside the page that the same button hides or shows (app.js
// renderLogs). 运行记录 is its second view. A daily run keeps the newest lines on the 「运行中」 page (live-panel.js).
import { h, symBtn, icon, jaText, clear, formatTime } from "./dom.js";
import { statusMark, emptyState } from "./common.js";
import { choiceChips } from "./choice.js";
import { logRows } from "./log-rows.js";
import { MODE_LABEL } from "./header.js";
import { taskName, devMode } from "./display.js";
import { runOutcome } from "./daily-panel.js";
import { outcomeText } from "./outcomes.js";
import { loadEndResult, openProduceEnd } from "./produce-end.js";

const LEVELS = [
  { key: "", label: "全部" },
  { key: "issues", label: "警告与错误" },
  { key: "debug", label: "调试" },   // 开发者选项 only
];

const levelMatches = (level, pick) => (pick === "issues" ? level === "warn" || level === "error" : level === pick);

/** The rows the player sees (log-rows.js); 调试 lines only with 开发者选项. */
export const visibleLogs = (state) => logRows(state.logs, { dev: devMode(state) });

export function filterLogs(logs, filter) {
  const text = (filter.text || "").trim().toLowerCase();
  return logs.filter((log) => (!filter.level || levelMatches(log.level, filter.level))
    && (!filter.task || log.task === filter.task)
    && (!text || String(log.text).toLowerCase().includes(text)));
}

function filterRow(state, actions) {
  const filter = state.logFilter;
  const taskNames = [...new Set(visibleLogs(state).map((l) => l.task).filter(Boolean))];
  if (filter.task && !taskNames.includes(filter.task)) taskNames.push(filter.task);   // opened from a task that logged nothing
  const level = choiceChips({ label: "按级别筛选", options: LEVELS.filter((l) => l.key !== "debug" || devMode(state)).map((l) => [l.key, l.label]),
    value: filter.level || "", focusKey: "log-level", onPick: (v) => actions.setLogFilter({ level: v }) });
  const task = taskNames.length > 1 || filter.task ? h("div", { class: "select-wrap log-task" }, h("select", { class: "select select-compact", "aria-label": "按任务筛选", dataset: { focusKey: "log-task" },
    onchange: (e) => actions.setLogFilter({ task: e.target.value }) },
  [["", "全部任务"], ...taskNames.map((n) => [n, logName(state, n)])].map(([v, t]) => h("option", { value: v, selected: v === (filter.task || "") || null }, t)))) : null;
  const search = h("input", { class: "input input-compact", type: "search", placeholder: "搜索", "aria-label": "搜索日志", value: filter.text || "", dataset: { focusKey: "log-search" },
    oninput: (e) => actions.setLogFilter({ text: e.target.value }) });
  return h("div", { class: "log-toolbar" },
    h("div", { class: "log-toolbar-row" }, level, task),
    h("div", { class: "search-wrap" }, icon("search", { size: 16 }), search));
}

const SCAN_NAMES = { CardScan: "扫描持有卡", KnowhowScan: "扫描书库" };
const logName = (state, task) => SCAN_NAMES[task] || taskName(state, task);
const MAX_ROWS = 300;   // newest; the full record is in the log folder

export function logList(state) {
  const all = filterLogs(visibleLogs(state), state.logFilter || {}), rows = all.slice(-MAX_ROWS).reverse();
  const viewport = h("div", { class: "log-viewport", tabindex: "0", "aria-label": `日志，共 ${all.length} 条，最新在上`, role: "list", dataset: { scrollKey: "task-log" } });
  if (!rows.length) {
    viewport.append(emptyState({ title: state.logs.length ? "没有符合筛选的日志" : "暂无日志" }));
    return viewport;
  }
  let day = null;
  for (const log of rows) {
    const [date, time] = formatTime(log.ts).split(" ");
    if (date !== day) { day = date; viewport.append(h("div", { class: "log-day num", role: "presentation", text: date })); }
    viewport.append(h("div", { class: `log-row level-${log.level}`, role: "listitem" },
      h("span", { class: "log-time num", title: time }, (time || "").slice(0, 5)),
      h("div", { class: "log-main" },
        log.task ? h("div", { class: "log-head" }, h("b", {}, jaText(logName(state, log.task))), log.status ? statusMark(log.status) : null,
          log.took ? h("span", { class: "log-took num", title: "用时", text: log.took }) : null) : null,
        log.text ? h("div", { class: "log-text" }, jaText(log.text)) : null)));
  }
  return viewport;
}

/** Where the host keeps full run records (UiEngineSupervisor runs root); shown so a stopped run can be looked up. */
export const RUNS_FOLDER = "dev_assets/private/ui/runs/";

// One run's tasks with their result text (expandable), so 「哪一步停了、为什么」 is readable after the fact.
function runTasks(state, run) {
  const tasks = (run.tasks || []).map((t) => (typeof t === "string" ? { name: t } : t || {}));
  if (!tasks.some((t) => t.status)) return h("span", { class: "muted small", text: ` ${tasks.length} 个任务` });
  return h("details", { class: "history-tasks" },
    h("summary", { class: "muted small", text: `${tasks.length} 个任务` }),
    h("ul", { class: "history-task-list small" }, tasks.map((t) => h("li", {},
      h("span", { text: `${taskName(state, t.name)} ` }), statusMark(t.status || "pending"),
      t.reason ? h("span", { class: "muted" }, jaText(` ${outcomeText(t.reason, t.name)}`)) : null))));
}

function historyTable(state, actions) {
  if (!state.runs.length) return emptyState({ title: "暂无运行记录" });
  const dev = devMode(state);
  const newestWingId = state.runs.find((r) => r.mode === "supervised_wing")?.id ?? null;
  const wingEndBtn = (run) => symBtn("next", "", "结算", null, async (event) => {
      const btn = event.currentTarget;
      const result = await loadEndResult(run.started_at);
      if (result) openProduceEnd({ result, wanted: state.prefs?.knowhow_wanted, onLibrary: () => actions.setTab("knowhow"), past: true });
      else btn.replaceWith(h("span", { class: "muted small", text: "无结算" }));
    }, { title: "本次 Produce 的结算摘要" });
  return h("div", {},
    h("table", { class: "table table-compact" },
      h("thead", {}, h("tr", {}, h("th", { text: "开始时间" }), dev ? h("th", { text: "模式" }) : null, h("th", { text: "结果" }))),
      h("tbody", {}, state.runs.slice(0, 20).map((run) => h("tr", {},
        h("td", { class: "num", text: formatTime(run.started_at) }), dev ? h("td", { text: MODE_LABEL[run.mode] || run.mode }) : null,
        h("td", {}, statusMark(runOutcome(run)), runTasks(state, run), run.id && run.id === newestWingId ? wingEndBtn(run) : null))))),
    dev ? h("p", { class: "muted small history-foot", text: `完整记录在程序目录 ${RUNS_FOLDER}。` }) : null);
}

/** 日志 / 运行记录 with one head row; `docked` = the column beside the page (≥ 1200 px), else the drawer over it. */
export function logPanel(state, actions, { docked = false } = {}) {
  const view = state.logView === "history" ? "history" : "logs";
  const count = (n) => ({ text: String(n), cls: "view-count" });
  const close = docked ? "收起日志" : "关闭日志";
  return h("section", { class: `log-panel${docked ? " is-docked" : ""}`, "aria-label": "日志与运行记录" },
    h("div", { class: "log-page-head" },
      choiceChips({ label: "日志或运行记录", focusKey: "log-view", value: view, cls: "view-tabs", onPick: (v) => actions.setLogView?.(v),
        options: [["logs", "日志", null, count(visibleLogs(state).length)], ["history", "运行记录", null, count(state.runs.length)]] }),
      actions?.support ? symBtn("folder", "log-open-dir", "日志目录", "log-open-dir", () => actions.support("open_logs"), { title: "打开程序日志目录" }) : null,
      h("button", { class: "icon-btn log-close", type: "button", title: close, "aria-label": close, dataset: { focusKey: "log-close" },
        onclick: () => actions.closeLogs() }, icon("close", { size: 16 }))),
    ...(view === "history"
      ? [h("div", { class: "log-page-history", dataset: { scrollKey: "log-history" } }, historyTable(state, actions))]
      : [filterRow(state, actions), h("div", { class: "log-body" }, logList(state))]));
}

/** True while the log is on screen: the docked column (≥ 1200 px, kept per device) or the open drawer. */
export const logsShown = (state) => (state.wide === "aside" ? state.logDocked !== false : state.logDrawer === true);
