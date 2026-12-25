// Task tab: preset, compact task rows (check, drag reorder, short name, run status),
// inline settings, and a run bar with a single 开始 / 停止. Developer-only tasks/options and offline replay appear
// only with 设置 → 开发者选项. No per-run spend dialog: spending follows each task's own spend option.
// the former 日志 tab lives here as a collapsible 日志 / 运行记录 drawer between the list and the run bar.
// 2026-10-08: a closed row says in one line what is set (changed options or 「默认设置」);
// an open row groups its options into fold cards (the option `heading`s, else 常用 / 消耗 / 高级; annotations
// `layout: "flat"` keeps one plain list in task order, e.g. Match / Grade, 2026-10-09); results that need
// the user (不确定, 守卫拒绝, 失败, 需接管, settings that block 开始) are collected in one attention card on top.
import { h, symBtn, icon, jaText, clear } from "./dom.js";
import { statusPill, STATUS_HINT, details, foldSection } from "./common.js";
import { choiceChips } from "./choice.js";
import { optionField, groupField } from "./option-field.js";
import { fesLimit } from "./fes-limits.js";
import { groupSummary } from "./card-picker.js";
import { TRAINING_DEFAULT, trainingCardWarnings } from "./team-picker.js";
import { ownedCards } from "./team-store.js";
import { profileToRunConfig, profileSpendFlags } from "./store.js";
import { devMode, devRunMode, taskName, taskVisible, taskShown, visibleOptions, optionRows, optionParent, optionNote, groupNote, requireAnyWarning, spendOn, optionLabel, caseLabel, taskErrors, startBlockers, fesSummary, taskNote, costLine, costBrief, shopReserve, lastMoney } from "./display.js";
import { gameDay } from "./store.js";
import { openNotes } from "./acks.js";
import { taskIcon } from "./task-icons.js";
import { noticeCard, noticeRow } from "./notice-card.js";
import { addTaskEntry, undoBar, openContextMenu, rowMenuItems } from "./task-add.js";
import { outcomeText } from "./outcomes.js";
import { OWN_RUNS, dayRuns, isOwnRun } from "./own-runs.js";
import { setButton } from "./settings-rows.js";
import { scheduleChip, scheduleSection } from "./schedule.js";
import { attentionItems, liveTodayStatuses, todayMark, liveProblems, liveStartProblems } from "./daily-panel.js";

const DAY_FLASH_MS = 2600;
const dayFlash = { value: null, at: 0 };

export { liveProblems, liveStartProblems };   // moved to daily-panel.js (主页 uses them without the task page element)
import { saveIndicator, daysText, visiblePresets, ensureStyles as ensurePlanStyles } from "./plans.js";
import { SELL_SWITCH, sellPromptDue } from "./knowhow-scan.js";

// Only the card the user just expanded animates; later re-renders must not replay the reveal.
let revealOnce = null;

export function liveConditions(state) {
  const { policy = {}, host = {} } = state;
  return [
    { ok: policy.live_input_enabled === true, text: "项目策略允许实机输入" },
    { ok: policy.risk_reference_resolvable === true, text: "风险接受记录可解析" },
    { ok: host.pipeline_input_enabled === true, text: "宿主允许 Pipeline 输入" },
    { ok: !host.host_guard_reason, text: "宿主守卫无拒绝" },
    { ok: host.recognition_ready !== false, text: "识别资源已安装" },
  ];
}

function mutualConflicts(state) {
  const enabled = new Set(state.profile.tasks.filter((t) => t.enabled && taskShown(state, t.name)).map((t) => t.name));
  return (state.annotations.mutual_exclusion || []).filter((rule) => rule.tasks.every((n) => enabled.has(n)));
}

const isChanged = (state, entry, key) => (entry.option?.[key] ?? state.schema.options[key].default_case) !== state.schema.options[key].default_case;

const SUMMARY_OPTIONS = {
  Shop: ["商店跳过券", "商店金训练券", "商店余额保留"],
  Training: ["训练卡", "训练券", "训练数量"],
  MatchSkip: ["Match关卡", "Match次数", "Match参加权保留"],
  GradeFes: ["Grade模式", "Grade难度", "Grade编队", "Grade每日次数", "Grade自动演出"],
  MissionsClaim: ["任务奖励领取"],
  Business: ["营业收取后", "营业内容", "营业模式", "营业一括派出"],
  WingRun: ["培育局数"],
  Stage283Run: ["培育局数"],
  CollaboFes: ["Collabo会场", "Collabo局数", "Collabo编队", "Collabo等级"],
};

/**
 * Row summary (pure): key settings stay visible even at defaults. `title` contains the full summary,
 * `changed` counts changed visible options, and `spend` indicates consumption.
 */
export function rowSummary(state, task, entry) {
  const keys = visibleOptions(state, task, entry);
  const changed = keys.filter((key) => isChanged(state, entry, key));
  const essential = (SUMMARY_OPTIONS[task.name] || []).filter((key) => keys.includes(key));
  const summaryValue = (key) => {
    const value = entry.option?.[key] ?? state.schema.options[key].default_case;
    return key === "训练卡" && !value ? TRAINING_DEFAULT : caseLabel(state, key, value);
  };
  const title = [...new Set([...essential, ...changed])].map((key) => `${optionLabel(state, key)}：${summaryValue(key)}`).join("\n");
  const parts = [];
  for (const row of optionRows(state, task, entry)) {
    if (row.group) {
      if (!row.keys.some((k) => isChanged(state, entry, k))) continue;
      const note = groupNote(state, row.group);
      const values = Object.fromEntries(row.keys.map((k) => [k, entry.option?.[k] ?? state.schema.options[k].default_case]));
      parts.push(note.control === "team" ? `${note.label || row.group}已改` : `${note.label || row.group} ${groupSummary(state, row.group, row.keys, values)}`);
    } else if (essential.includes(row.key) || isChanged(state, entry, row.key)) {
      const rawValue = entry.option?.[row.key] ?? state.schema.options[row.key].default_case;
      const part = compactPart(state, row.key, summaryValue(row.key), isChanged(state, entry, row.key), rawValue);
      if (part) parts.push(part);
    }
  }
  // 商店: what it buys and the reserve (omit default "不保留余额")
  if (task.name === "Shop") {
    const shop = shopReserve(state, entry);
    parts.splice(0, parts.length, `今日限定 ${shop.on} 件`, ...(shop.reserve ? [`保留 ${shop.label}`] : []));
  }
  // Values only; a task without settings shows nothing
  const text = parts.join(" · ");
  return { changed: changed.length, title, text, spend: task.ui.spend_flag ? spendOn(state, task, { ...entry, enabled: true }) : false };
}

const COUNT_KEYS = new Set(["培育局数", "训练数量", "Grade每日次数", "Match次数", "Collabo局数"]);
const ON = new Set(["开启", "开", "Yes"]);
const OFF = new Set(["关闭", "关", "No", "不保留", "0"]);
const DEFAULT_NOISE = new Set(["保留 0", "当前", "不保留余额"]);

/** One summary value: counts as ×n, a switch by its label when on (nothing when off), default noise omitted when unchanged. */
function compactPart(state, key, value, changed, rawValue = value) {
  const label = optionLabel(state, key);
  if (COUNT_KEYS.has(key)) return /^\d+$/.test(value) ? `×${value}` : value === "全部" ? "全部次数" : value;
  if (key === "Match关卡" && value === "最新") return "最新关卡";
  if (ON.has(value)) return label;
  if (OFF.has(value) || OFF.has(rawValue) || DEFAULT_NOISE.has(value)) return changed ? (/^\d+$/.test(value) ? `${label} ${value}` : value) : null;
  if (/^\d+$/.test(value)) return `${label} ${value}`;
  return value;
}

const GROUP_LABEL = { common: "常用", spend: "消耗", advanced: "高级" };
const FES_COUNT_OPTION = { MatchSkip: "Match次数", GradeFes: "Grade每日次数" };

/**
 * Option rows grouped for fold cards (pure): by the annotation `heading`s when the task has any (W.I.N.G.: 编队 / 目标 /
 * 培养 / …), else 常用 / 消耗 (the task's spend `budget_options`) / 高级 (developer options). A child option stays with its
 * parent. Returns [] when one plain list is clearer (a single non-empty group and no headings).
 */
export function optionGroups(state, task, entry) {
  if (taskNote(state, task.name).layout === "flat") return [];
  const rows = optionRows(state, task, entry);
  const keyOf = (row) => row.key || row.keys[0];
  const headed = rows.some((row) => optionNote(state, keyOf(row)).heading);
  // 2026-10-11 (UI audit #17): one rule — only a task with annotation headings (W.I.N.G.) uses fold cards; every other
  // task lists its options flat in task order, without 常用 / 消耗 / 高级 subheads.
  if (!headed) return [];
  const groups = [];
  const byId = new Map();
  const put = (id, label, row) => {
    if (!byId.has(id)) { const g = { id, label, rows: [] }; byId.set(id, g); groups.push(g); }
    byId.get(id).rows.push(row);
  };
  if (headed) {
    let current = { id: "common", label: GROUP_LABEL.common };
    for (const row of rows) {
      const heading = optionNote(state, keyOf(row)).heading;
      if (heading) current = { id: `h-${heading}`, label: heading };
      put(current.id, current.label, row);
    }
    return groups;
  }
  const budget = new Set(taskNote(state, task.name).spend?.budget_options || []);
  const placed = new Map();
  for (const row of rows) {
    const key = keyOf(row);
    const parent = optionParent(state, key);
    const id = parent && placed.has(parent) ? placed.get(parent)
      : optionNote(state, key).dev ? "advanced" : (row.keys || [key]).some((k) => budget.has(k)) ? "spend" : "common";
    (row.keys || [key]).forEach((k) => placed.set(k, id));
    put(id, GROUP_LABEL[id], row);
  }
  const order = Object.keys(GROUP_LABEL);
  groups.sort((a, b) => order.indexOf(a.id) - order.indexOf(b.id));
  return groups.length > 1 ? groups : [];
}

/** Whether a task's settings are open: picked in the 双栏 list (first shown task by default), else expanded in its row. */
function settingsOpen(state, name) {
  if (state.wide) {
    const shown = (state.profile?.tasks || []).filter((t) => taskShown(state, t.name));
    return (shown.find((t) => t.name === state.taskSelected) || shown[0])?.name === name;
  }
  return (state.expanded || []).includes(name);
}

/**
 * The task notices of 主页 (same keys and text, so closing one here closes it there too) that concern a listed task. A
 * blocker of a task whose settings are open is said there instead (once, beside the setting to fix; UI conciseness pass
 * 2026-12-16).
 */
export function taskAttention(state) {
  const day = gameDay(state.now ? new Date(state.now) : new Date());
  return openNotes(state, attentionItems(state, day), day).filter((item) => {
    const [kind, name] = item.key.split(":");
    return ["task", "run", "block"].includes(kind) && taskShown(state, name) && !(kind === "block" && settingsOpen(state, name));
  });
}

/** 列表顶端的总勾选框：全部勾选 / 全部取消，部分勾选时显示横线。 */
function bulkBox(names, ticked, running, actions) {
  const all = ticked === names.length, box = h("input", { type: "checkbox", class: "checkbox", disabled: running, title: all ? "全部取消" : "全选", "aria-label": all ? "全部取消" : "全选",
    dataset: { focusKey: "tasks-all" }, onchange: () => actions.setEnabledMany(names, !all) });
  box.checked = all;
  box.indeterminate = ticked > 0 && !all;
  return h("label", { class: "task-bulk" }, box, h("span", { class: "muted small num", text: `${ticked}/${names.length}` }));
}

const ATTENTION_STATUSES = ["uncertain", "guard_refused", "takeover", "failed"];
function attentionView(state, actions) {
  const items = taskAttention(state);
  return noticeCard(items.map((item) => {
    const row = noticeRow(item, actions, state.run.active === true);
    // this page is the target of 「查看」 already: a failed task leads to its log (the 工作台 tier shows the log beside the list)
    if (!item.ack && !item.task) row.action = { label: "日志", focusKey: `log-${item.key}`, onclick: () => actions.openLogs(item.key.startsWith("task:") ? item.key.slice(5) : "") };
    return row;
  }), { onClose: () => actions.closeNotes(items) });
}

/**
 * Option fields of one task (fold cards when the task has annotation headings); shared with the 「Produce」 tab.
 * `openFirst` = how many heading folds start open; `summarize(label)` gives a fold's one-line value summary (shown while
 * the fold is closed; the changed count shows while it is open). `advanced` = { keep: [group ids], label }: every other
 * heading group goes into one closed fold (its headings become subheads), so the frequent settings stand alone (UI
 * conciseness pass, Produce 「进阶设置」). Without them the 任务 tab behaviour is unchanged.
 */
export function optionBody(state, actions, task, entry, running, { openFirst = 2, openGroups = null, summarize = null, advanced = null, titles = null } = {}) {
  const { schema } = state;
  const build = (row, stripHeading) => {
    if (row.group) {
      const values = Object.fromEntries(row.keys.map((k) => [k, entry.option?.[k] ?? schema.options[k].default_case]));
      return groupField({ state, group: row.group, keys: row.keys, values, disabled: running, focusKey: `grp-${task.name}-${row.group}`, actions,
        onChange: (changes) => actions.setOptions(task.name, changes) });
    }
    const spec = schema.options[row.key];
    const field = optionField({
      state, key: row.key, value: entry.option?.[row.key] ?? spec.default_case, disabled: running, focusKey: `opt-${task.name}-${row.key}`, actions,
      siblings: entry.option, limit: fesLimit(state, task.name, row.key),
      onChange: (value) => {
        const due = sellPromptDue(entry.option, row.key, value, schema.options[SELL_SWITCH]?.default_case);
        actions.setOption(task.name, row.key, value);
        if (due) actions.knowhowSellCheck?.();      // 2026-10-25: 卖书 judges new books against the library
      },
    });
    if (optionParent(state, row.key)) field.classList.add("is-child");
    // 2026-10-11 (UI audit #17): the shared フェス参加権 split is a hint under the count, not a separate result-like row.
    if (FES_COUNT_OPTION[task.name] === row.key) {
      const fes = fesSummary(state, task, entry);
      if (fes) field.append(h("p", { class: "field-hint fes-hint" }, jaText(fes)));
    }
    if (stripHeading) { field.querySelector(".field-heading")?.remove(); field.classList.remove("has-heading"); }
    return field;
  };
  const groups = optionGroups(state, task, entry);
  if (!groups.length) return optionRows(state, task, entry).map((row) => build(row, false));
  const spendNote = taskNote(state, task.name).spend;
  // developer-only keys (e.g. the S/Guest a 推荐编队 adopted) are not the player's edits: not counted as 已改
  const changedIn = (rows) => rows.flatMap((r) => r.keys || [r.key]).filter((k) => isChanged(state, entry, k) && (devMode(state) || !optionNote(state, k)?.dev)).length;
  const merged = advanced ? groups.filter((g) => !advanced.keep.includes(g.id)) : [];
  const folds = groups.map((g, i) => {
    if (merged.includes(g)) {
      if (g !== merged[0]) return null;
      const changed = changedIn(merged.flatMap((m) => m.rows));
      return foldSection({ key: `task-${task.name}-advanced`, title: advanced.label, defaultOpen: false,
        summary: changed ? h("span", { class: "small changed fold-state", text: `已改 ${changed} 项` }) : null,
        children: h("div", { class: "fold-fields" }, merged.flatMap((m) => [
          h("div", { class: "wing-subhead fold-subhead", role: "heading", "aria-level": "4", dataset: { group: m.id }, text: m.label },
            changedIn(m.rows) ? h("span", { class: "fold-changed", role: "img", title: `已改 ${changedIn(m.rows)} 项`, "aria-label": `已改 ${changedIn(m.rows)} 项` }) : null),
          ...m.rows.map((row) => build(row, true))])) });
    }
    const changed = changedIn(g.rows);
    const values = summarize ? summarize(g.label) : "";
    // 2026-10-24: only a change is worth a word on the fold head (「默认」 on every closed fold was noise)
    const state_ = changed ? h("span", { class: "small changed fold-state", text: `已改 ${changed} 项` }) : null;
    const summary = g.id === "spend" && spendNote
      ? h("span", { class: "muted small", title: `消耗：${spendNote.resource}` }, jaText(`${spendNote.resource} · 上限`))
      : values
        ? [h("span", { class: "fold-values small", title: values }, jaText(values)),
          changed ? h("span", { class: "fold-changed", role: "img", title: `已改 ${changed} 项`, "aria-label": `已改 ${changed} 项` }) : null, state_]
        : state_;
    const open = openGroups ? openGroups.includes(g.id) : g.id === "advanced" ? false : g.id.startsWith("h-") ? i < openFirst : true;
    return foldSection({ key: `task-${task.name}-${g.id}`, title: titles?.[g.id] || g.label, defaultOpen: open, summary,
      children: h("div", { class: "fold-fields" }, g.rows.map((row) => build(row, true))) });
  });
  return folds.filter(Boolean);
}

/**
 * One task row. `pick` (双栏 list + detail): the row selects the task for the detail column instead of
 * expanding its settings in place; the name no longer toggles the checkbox.
 */
function taskRow(state, actions, entry, index, neighbours, conflictNames, pick = null) {
  const { schema } = state;
  const task = schema.tasks.find((t) => t.name === entry.name);
  const name = taskName(state, task.name);
  const status = state.taskStatus[task.name];
  const running = state.run.active;
  const expanded = !pick && state.expanded.includes(task.name);
  const conflict = entry.enabled && conflictNames.has(task.name);
  const requireWarning = requireAnyWarning(state, task, entry);

  const row = h("li", {
    class: `task-row${entry.enabled ? " is-enabled" : ""}${expanded ? " is-expanded" : ""}${pick?.selected ? " is-selected" : ""}${conflict || requireWarning ? " has-conflict" : ""}`,
    dataset: { name: task.name, index: String(index) },
  });

  const grip = h("button", {
    class: "icon-btn grip", type: "button", "aria-label": `移动「${name}」`, title: "拖动排序",
    disabled: running, dataset: { focusKey: `grip-${task.name}` },
    onpointerdown: () => { if (!running) row.draggable = true; },
    onkeydown: (event) => {
      const target = event.key === "ArrowUp" ? neighbours.prev : event.key === "ArrowDown" ? neighbours.next : null;
      if (target === null) return;
      event.preventDefault();
      actions.moveTask(index, target);
    },
  }, icon("grip", { size: 16 }));
  row.addEventListener("dragstart", (event) => {
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", String(index));
    row.classList.add("is-dragging");
  });
  row.addEventListener("dragend", () => { row.draggable = false; row.classList.remove("is-dragging"); });
  row.addEventListener("dragover", (event) => {
    if (running) return;
    event.preventDefault();
    const rect = row.getBoundingClientRect();
    const after = event.clientY > rect.top + rect.height / 2;
    row.classList.toggle("drop-before", !after);
    row.classList.toggle("drop-after", after);
  });
  row.addEventListener("dragleave", () => row.classList.remove("drop-before", "drop-after"));
  // row context menu (right-click or the menu key on a focused control): move / settings / 移出方案.
  row.addEventListener("contextmenu", (event) => {
    if (event.target.closest(".task-body")) return;  // keep the native menu inside settings fields
    event.preventDefault();
    const keyboard = event.button !== 2 && event.clientX === 0 && event.clientY === 0;
    openContextMenu({
      x: keyboard ? undefined : event.clientX, y: keyboard ? undefined : event.clientY, anchor: row.querySelector(".task-head"),
      label: `「${name}」操作`, items: rowMenuItems(state, actions, { name: task.name, index, prev: neighbours.prev, next: neighbours.next }),
    });
  });
  row.addEventListener("drop", (event) => {
    event.preventDefault();
    const after = row.classList.contains("drop-after");
    row.classList.remove("drop-before", "drop-after");
    const from = Number(event.dataTransfer.getData("text/plain"));
    if (Number.isNaN(from)) return;
    let to = index + (after ? 1 : 0);
    if (from < to) to -= 1;
    actions.moveTask(from, to);
  });

  const checkbox = h("input", {
    type: "checkbox", class: "checkbox", id: `chk-${task.name}`, disabled: running,
    "aria-label": name, dataset: { focusKey: `chk-${task.name}` },
    onchange: (e) => actions.setEnabled(task.name, e.target.checked),
  });
  checkbox.checked = entry.enabled;
  const title = pick
    ? h("button", { class: "task-title task-pick", type: "button", "aria-current": pick.selected ? "true" : null, "aria-controls": "task-detail",
      title: devMode(state) ? task.label : null, dataset: { focusKey: `pick-${task.name}` }, onclick: pick.onSelect,
      onkeydown: (event) => {   // up/down pick the neighbouring task (the grip moves rows)
        const step = event.key === "ArrowDown" ? 1 : event.key === "ArrowUp" ? -1 : 0;
        const buttons = step ? [...(event.currentTarget.closest(".task-list")?.querySelectorAll(".task-pick") || [])] : [];
        const next = buttons[buttons.indexOf(event.currentTarget) + step];
        if (!next) return;
        event.preventDefault();
        next.click();
      } }, jaText(name))
    : h("label", { class: "task-title", for: `chk-${task.name}`, title: devMode(state) ? task.label : null }, jaText(name));
  const hasSettings = optionRows(state, task, entry).length > 0 || isOwnRun(task.name) || devMode(state);
  // 2026-10-11 (UI audit #18): no chevron for a task without settings; none in the 双栏 list (the detail column shows them).
  const toggle = hasSettings && !pick ? h("button", {
    class: "icon-btn expand", type: "button", "aria-expanded": String(expanded),
    "aria-label": `${name}设置`, title: expanded ? "收起" : "设置",
    dataset: { focusKey: `exp-${task.name}` }, onclick: () => { revealOnce = expanded ? null : task.name; actions.toggleExpanded(task.name); },
  }, icon("chevron", { size: 16 })) : !pick ? h("span", { class: "icon-btn expand expand-spacer", "aria-hidden": "true" }) : null;  // keeps ⋯ aligned on rows without settings
  // UI audit #21: 「移出方案」 and the other row actions live in this menu (also right-click on the row).
  const more = h("button", {
    class: "icon-btn row-more", type: "button", "aria-haspopup": "menu", "aria-label": `「${name}」更多操作`, title: "更多",
    dataset: { focusKey: `more-${task.name}` },
    onclick: (event) => {
      const rect = event.currentTarget.getBoundingClientRect();
      openContextMenu({ x: rect.left, y: rect.bottom, anchor: row.querySelector(".task-head"), label: `「${name}」操作`,
        items: rowMenuItems(state, actions, { name: task.name, index, prev: neighbours.prev, next: neighbours.next }) });
    },
  }, icon("more", { size: 16 }));

  const summary = rowSummary(state, task, entry);
  // 2026-10-09 (user): no item / cost icon on the right of a row; only a run status takes that place.
  // Without a live status: today's result from the run history (✓ done, ! needs a look, nothing = not run).
  const todayStatus = liveTodayStatuses(dayRuns(state), gameDay(state.now ? new Date(state.now) : new Date()))[task.name];
  const mark = todayMark(todayStatus);
  // 2026-12-03 user: only a normal finish is a ✓; any other result keeps the usual status light + text (不确定 / 失败 …)
  const tail = status?.status ? statusPill(status.status)
    : mark === "done" ? h("span", { class: "today-mark is-done", role: "img", dataset: { today: mark }, "aria-label": "今天已完成",
      title: "今天已完成，勾选可再次运行" }, icon("check", { size: 16 }))
    : mark ? h("span", { class: "today-mark is-problem", dataset: { today: mark }, title: "今天未完成，仍会运行" }, statusPill(todayStatus))
    : null;
  // One plain line under the name: what is set; cost statement lives in its tooltip.
  const cost = costLine(state, task.name, entry);
  const subTitle = [summary.title, cost].filter(Boolean).join("\n") || null;
  const sub = h("span", { class: `task-sub${summary.changed ? " is-changed" : ""}`, title: subTitle,
    onclick: !pick && hasSettings ? () => { revealOnce = expanded ? null : task.name; actions.toggleExpanded(task.name); } : null }, jaText(summary.text));
  row.append(h("div", { class: "task-head",
    // 双栏: a click anywhere on the row picks it (the checkbox, grip and menu keep their own actions)
    onclick: pick ? (event) => { if (!event.target.closest("input, button, .grip")) pick.onSelect(); } : null },
  grip, checkbox, taskIcon(state, task.name, { size: 24 }), h("div", { class: "task-name-col" }, title, sub), tail, more, toggle));

  // A result that needs the user is spelled out once, in the attention card (with 已核对 / 看日志); the row keeps its pill.
  if (status && status.status && !["pending", "running", ...ATTENTION_STATUSES].includes(status.status)) {
    row.append(h("div", { class: `task-result tone-${status.status}` },
      h("span", { class: "task-result-text" }, jaText(outcomeText(status.reason, task.name) || STATUS_HINT[status.status] || ""))));
  }
  // 双栏: the picked task's notices are on top of its detail column, not repeated in the list. Errors that block 开始 show
  // where they are fixed (open settings); a closed task's error is in the attention card.
  if (!pick?.selected) row.append(...taskNotices(state, task, entry, conflict, { errors: !pick && expanded }));

  if (expanded && hasSettings) {
    const body = taskBody(state, actions, task, entry, revealOnce === task.name);
    if (revealOnce === task.name) revealOnce = null;
    row.append(body);
  }
  return row;
}

/** Conflict / setting warnings of a ticked task: under its row, or on top of its 双栏 settings when picked. */
function taskNotices(state, task, entry, conflict, { errors = true } = {}) {
  const out = [];
  if (conflict) {
    const rule = (state.annotations.mutual_exclusion || []).find((r) => r.tasks.includes(task.name));
    out.push(h("div", { class: "task-warning" }, jaText(rule?.message || "与其他任务互斥")));
  }
  const requireWarning = requireAnyWarning(state, task, entry);
  if (requireWarning) out.push(h("div", { class: "task-warning", role: "status" }, h("span", { class: "task-result-text" }, jaText(requireWarning))));  // warns; never blocks 开始
  if (entry.enabled && errors) for (const error of taskErrors(state, task, entry)) out.push(h("div", { class: "task-warning is-error", role: "alert" }, h("span", { class: "task-result-text" }, jaText(error))));  // blocks 开始 (startBlockers)
  // 训练卡 chosen earlier but no longer in 持有卡牌 (a re-scan or an edit removed it): said under the row; never blocks 开始
  if (task.name === "Training" && entry.enabled) {
    const value = entry.option?.["训练卡"] || "";
    for (const warning of trainingCardWarnings(value, { owned: ownedCards(state).s || [] })) {
      if (warning.key === "unowned") out.push(h("div", { class: "task-warning", role: "status", dataset: { warning: warning.key } }, h("span", { class: "task-result-text" }, jaText(warning.text))));
    }
  }
  const shop = task.name === "Shop" && entry.enabled ? shopReserve(state, entry, lastMoney(state)) : null;
  if (shop?.short) out.push(h("div", { class: "task-warning", role: "status" }, h("span", { class: "task-result-text" }, jaText(`マニー ${shop.money.toLocaleString("ja-JP")} < 保留 ${shop.label}（跳过购买）`))));
  return out;
}

/**
 * A task's settings: in its row (one column) or in the 双栏 detail column (UI conciseness round 2: cost stays in task tooltip).
 */
function taskBody(state, actions, task, entry, reveal = false) {
  const body = h("div", { class: `task-body${reveal ? " reveal" : ""}` });
  const rows = optionRows(state, task, entry);
  if (rows.length) body.append(...optionBody(state, actions, task, entry, state.run.active));
  else if (!isOwnRun(task.name)) body.append(h("p", { class: "muted small task-empty", text: "无设置" }));
  // P 偶像, 编队 and the strategy live on 「培育」
  if (isOwnRun(task.name)) body.append(h("div", { class: "own-run-go" }, setButton(`${taskName(state, task.name)} 设置`, `own-go-${task.name}`,
    () => actions.openProduceSettings(OWN_RUNS[task.name]), { title: "到「培育」页设置" })));
  if (devMode(state)) {
    body.append(h("p", { class: "task-facts muted small" }, jaText(`${task.name}${task.ui.spend_flag ? ` · ${task.ui.spend_flag}` : ""}`)));
  }
  return body;
}

/** 双栏 detail column: the picked task's name, what is set, and the same settings as its row would show. */
function taskDetail(state, actions, entry, conflictNames) {
  if (!entry) return h("p", { class: "muted small task-detail-empty", text: "选一个任务查看设置" });
  const task = state.schema.tasks.find((t) => t.name === entry.name);
  const summary = rowSummary(state, task, entry);
  const cost = costLine(state, task.name, entry);
  const subTitle = [summary.title, cost].filter(Boolean).join("\n") || null;
  const status = state.taskStatus[task.name];
  const notices = taskNotices(state, task, entry, entry.enabled && conflictNames.has(task.name));
  return h("section", { class: "task-detail", id: "task-detail", role: "region", "aria-label": `${taskName(state, task.name)}设置` },
    h("div", { class: "task-detail-head" }, taskIcon(state, task.name, { size: 24 }),
      h("div", { class: "task-name-col" }, h("span", { class: "task-detail-title" }, jaText(taskName(state, task.name))),
        h("span", { class: `task-sub${summary.changed ? " is-changed" : ""}`, title: subTitle }, jaText(summary.text))),
      status?.status ? statusPill(status.status) : null),
    // no result line here: a result that needs the user is in the attention card above both columns, others under the row
    notices.length ? h("div", { class: "task-detail-notices" }, notices) : null,
    taskBody(state, actions, task, entry));
}


export function liveIndicator(state) {
  const conds = liveConditions(state);
  const unmet = conds.filter((c) => !c.ok);
  const problems = liveProblems(state);
  const shown = devMode(state) ? conds : problems.map((text) => ({ ok: false, text }));
  const problemCount = devMode(state) ? unmet.length : problems.length;
  const list = h("ul", { class: "cond-list" }, shown.map((c) => h("li", { class: c.ok ? "ok" : "bad" },
    h("span", { class: "dot", "aria-hidden": "true" }), h("span", {}, jaText(c.text)))));
  // Read-only checklist of what live (实机) input would need; it never connects or enables anything. It stays open
  // across status ticks (app.js keeps <details> state by data-open-key) until the user clicks it, outside, or Esc.
  const box = h("details", { class: "live-indicator", dataset: { openKey: "live-indicator" } },
    h("summary", { title: problemCount ? `未就绪：${problemCount} 项待处理` : "已就绪" },
      h("span", { class: `dot-text tone-${problemCount ? "muted" : "success"}` }, h("span", { class: "dot", "aria-hidden": "true" }),
        h("span", { text: problemCount ? "未就绪" : "已就绪" }))),
    h("div", { class: "live-pop", role: "note" },
      h("p", { class: "live-pop-title", text: devMode(state) ? "游戏操作条件" : problems.length ? "开始前需处理" : "游戏操作已就绪" }),
      list,
      devMode(state) ? h("p", { class: "live-pop-foot muted", text: "此处只显示状态。" }) : null));
  return box;
}

/** 开始 / 停止 for the ticked daily tasks: under the 任务 list, or at the top of the wide layout's run column. */
export function dailyRunView(state, actions) {
  const running = state.run.active;
  const visible = state.profile.tasks.filter((t) => t.enabled && taskShown(state, t.name));
  const between = !running && Boolean(state.runQueue);   // the next run of the same 开始 is about to start
  const current = running ? state.run.tasks.find((n) => state.taskStatus[n]?.status === "running") : null;
  // ANN-17: the normal 开始 runs the ticked tasks live (supervised_daily); 只识别 / 离线回放 are developer modes.
  const devRun = devRunMode(state);
  const main = running ? (state.run.stopping ? "正在停止" : current ? `运行中 · ${taskName(state, current)}` : "运行中")
    : between ? "准备下一项" : visible.length ? `${visible.length} 个任务` : "未勾选任务";
  const replay = devRun === "offline_replay";
  // Batch 4: once a stop was accepted the button stays disabled as 「停止中…」 until the run reports finished.
  const stopping = running && state.run.stopping;
  // why 开始 is disabled, written beside it (the same on every tab of the wide layout's run column)
  const live = running ? [] : liveStartProblems(state, devRun);
  const blockers = running ? [] : startBlockers(state);
  const block = live.length ? live[0] : blockers.length ? `${blockers.length} 项设置待修改` : null;
  const primary = running || between
    ? h("button", { class: "btn btn-run btn-stop", type: "button", disabled: stopping, "aria-busy": stopping ? "true" : null,
      title: stopping ? "已请求停止：当前步骤结束后停止" : "当前步骤结束后停下",
      dataset: { focusKey: "run-main" }, onclick: () => actions.stopRun("cooperative") }, stopping ? "停止中…" : "停止")
    : h("button", { class: "btn btn-run btn-primary", type: "button", disabled: !visible.some((t) => !devRun || !isOwnRun(t.name)) || blockers.length > 0 || live.length > 0,
      title: [...live, ...blockers.map((b) => `${taskName(state, b.name)}：${b.errors[0]}`)].join("\n") || null, dataset: { focusKey: "run-main" }, onclick: () => actions.startAll() }, "开始");
  const bar = h("div", { class: "run-bar" },
    h("div", { class: "run-main" },
      h("div", { class: "run-summary" },
        h("div", { class: "run-summary-main", text: main }),
        h("div", { class: "run-summary-sub" }, live.length || devMode(state) ? liveIndicator(state) : null, state.runQueue?.left ? h("span", { class: "run-tag num", text: `还有 ${state.runQueue.left} 个任务` }) : scheduleChip(state, actions), devRun ? h("span", { class: "run-tag", text: replay ? "离线回放" : "只识别" }) : null,
          block ? h("span", { class: "run-block", role: "status" }, jaText(block)) : null)),
      primary));
  if (devMode(state)) {
    const flags = profileSpendFlags(state.schema, state.profile);
    bar.append(h("div", { class: "run-advanced" },
      details("运行配置", h("pre", { class: "code", text: JSON.stringify({ config: profileToRunConfig(state.schema, state.profile), spend_flags: flags }, null, 2) }))));
  }
  return bar;
}

class TaskPanel extends HTMLElement {
  set data(value) {
    this._data = value;
    this.render();
  }
  render() {
    const { state, actions } = this._data;
    clear(this);
    this.className = "panel task-panel";
    // U17: built-in 预设 first, then 我的方案 (value "plan:<name>"). 2026-12-03: a selected plan saves itself, a 预设 never
    // changes (the first edit starts a new plan). 2026-10-24 (user: dropdowns are slow): one pill each, current highlighted.
    const current = state.activePlan ? `plan:${state.activePlan}` : state.profile.preset || "";
    const presetDays = state.presetDays || {};
    // The weekdays flash on the chosen pill after a switch, then fade (the tooltip keeps them)
    if (current !== dayFlash.value) { dayFlash.value = current; dayFlash.at = Date.now(); }
    const flashAge = Date.now() - dayFlash.at;
    const dayTag = (days, value) => ((days || []).length && value === current && flashAge < DAY_FLASH_MS
      ? { text: daysText(days), title: "这几天自动选用", cls: "chip-tag-flash", delay: flashAge } : null);
    const presets = visiblePresets(state.schema.presets, state.presetNames, state.hiddenPresets);
    const presetChips = choiceChips({ label: "方案", value: current, focusKey: "preset", disabled: state.run.active, cls: "grow plan-chips",
      options: [...presets.map((p) => [p.name, p.shown, `预设 · 右键编辑${(presetDays[p.name] || []).length ? `
${daysText(presetDays[p.name])}` : ""}`, dayTag(presetDays[p.name], p.name)]),
        ...(state.plans || []).map((plan) => [`plan:${plan.name}`, plan.name, `我的方案（右键编辑）${(plan.days || []).length ? `
${daysText(plan.days)}` : ""}`, dayTag(plan.days, `plan:${plan.name}`)]),
        ],
      onPick: (v) => (v.startsWith("plan:") ? actions.selectPlan(v.slice(5)) : actions.selectPreset(v)) });
    // right-click on a pill edits it: a plan's name / weekdays / 删除, a 预设' weekdays (the ⋯ button does the same for the selected one)
    presetChips.addEventListener("contextmenu", (event) => {
      const chip = event.target.closest?.(".chip");
      const index = chip ? [...presetChips.querySelectorAll(".chip")].indexOf(chip) : -1;
      if (index < 0 || state.run.active) return;
      event.preventDefault();
      if (index < presets.length) actions.openPresetEditor(presets[index].name);
      else if ((state.plans || [])[index - presets.length]) actions.openPlanEditor(state.plans[index - presets.length].name);
    });
    const editTarget = state.activePlan || state.profile.preset || null;
    const head = h("div", { class: `panel-head${(state.plans || []).length >= 3 ? " has-many-plans" : ""}` },
      h("span", { class: "eyebrow", text: "方案" }),
      presetChips,
      h("div", { class: "panel-head-actions" },
        editTarget ? h("button", { class: "icon-btn", type: "button", disabled: state.run.active, "aria-haspopup": "dialog", "aria-label": `编辑方案「${editTarget}」`, title: state.activePlan ? "改名、自动选用的星期、删除" : "改名、自动选用的星期、恢复默认",
          dataset: { focusKey: "plan-edit" }, onclick: () => (state.activePlan ? actions.openPlanEditor(state.activePlan) : actions.openPresetEditor(state.profile.preset)) }, icon("more", { size: 16 })) : null,
        symBtn("plus", "", "新建", "plan-new", () => actions.openNewPlan(), { disabled: state.run.active, title: "新建方案（复制当前设置）" })));
    const planRow = h("div", { class: "plan-row" }, saveIndicator(state, actions));
    ensurePlanStyles();

    const conflicts = mutualConflicts(state);
    const conflictNames = new Set(conflicts.flatMap((c) => c.tasks));
    const shown = state.profile.tasks.map((entry, i) => ({ entry, i })).filter(({ entry }) => taskShown(state, entry.name));
    // 双栏: the list picks the task whose settings fill the detail column (kept per device in the store)
    const picked = state.wide ? (shown.find(({ entry }) => entry.name === state.taskSelected) || shown.find(({ entry }) => optionRows(state, state.schema.tasks.find((t) => t.name === entry.name), entry).length) || shown[0])?.entry || null : null;
    const list = h("ol", { class: "task-list", "aria-label": "任务" },
      shown.map(({ entry, i }, pos) => taskRow(state, actions, entry, i,
        { prev: pos > 0 ? shown[pos - 1].i : null, next: pos < shown.length - 1 ? shown[pos + 1].i : null }, conflictNames,
        picked ? { selected: entry.name === picked.name, onSelect: () => actions.selectTask(entry.name) } : null)));
    const empty = shown.length ? null : h("p", { class: "muted small task-list-empty", text: "方案里没有任务：点「添加任务」" });
    const names = shown.map(({ entry }) => entry.name);
    const ticked = shown.filter(({ entry }) => entry.enabled).length;
    const bulk = shown.length > 1 && actions.setEnabledMany ? bulkBox(names, ticked, state.run.active, actions) : null;
    const attention = attentionView(state, actions);
    const listParts = [bulk, list, empty, undoBar(state, actions), addTaskEntry(state, actions), scheduleSection(state, actions)];
    const scroll = h("div", { class: "panel-scroll", dataset: { scrollKey: "tasks" } },
      attention ? h("div", { class: "task-attention page" }, attention) : null,
      state.wide
        ? h("div", { class: "task-md" },
          h("div", { class: "task-md-list", dataset: { scrollKey: "tasks-list" } }, listParts),
          h("div", { class: "task-md-detail", dataset: { scrollKey: `tasks-detail-${picked?.name || ""}` } }, taskDetail(state, actions, picked, conflictNames)))
        : listParts);
    this.append(head, planRow, scroll, dailyRunView(state, actions));
  }
}
customElements.define("sc-task-panel", TaskPanel);
