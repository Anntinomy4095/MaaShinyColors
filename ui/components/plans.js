// U17 (ANN-49): named plans ("我的方案"), 撤销 for 切换方案, and the failed-save indicator.
// 2026-12-03 (user): the selected plan saves itself; a built-in 预设 saves itself the same way, as a per-device override
// (`presetEdits`, 恢复默认 drops it); a plan may own weekdays (一..日) and is then selected on those days.
// The host's profile.save whitelist only keeps the built-in profile, so named plans live in the panel's own storage
// (localStorage, like the ノウハウ wanted-list fallback). A plan is a snapshot of tasks + removed_tasks; it never holds
// live-input authorisation (applying one goes through sanitizeProfile like any stored profile). Pure helpers first
// (unit-tested offline), DOM below.
import { h } from "./dom.js";
import { loadLocal, saveLocal } from "./bridge.js";
import { sanitizeProfile, PROFILE_VERSION } from "./store.js";

export const PLANS_KEY = "sc-ui-plans";
export const MAX_PLANS = 12;
export const MAX_NAME = 16;
const STYLE_HREF = "styles/plans.css";
const NAME_RULE = `方案名需要 1–${MAX_NAME} 个字符，不含 / \\ < > 引号`;

/** Trimmed plan name, or null when empty / too long / containing control or path-like characters. */
export function cleanPlanName(raw) {
  const name = typeof raw === "string" ? raw.normalize("NFKC").trim().replace(/\s+/g, " ") : "";
  return name && name.length <= MAX_NAME && !/[\u0000-\u001f<>"'`\\/]/.test(name) ? name : null;
}

const taskKey = (profile) => JSON.stringify({
  t: (profile.tasks || []).map((t) => [t.name, t.enabled === true, Object.entries(t.option || {}).sort(([a], [b]) => (a < b ? -1 : 1))]),
  r: [...(profile.removed_tasks || [])].sort(),
});

/** Weekday numbers of a plan: 1 (周一) .. 7 (周日), unique and sorted. */
export const DEFAULT_PRESET_DAYS = { daily: [1, 2, 3, 4, 5, 6, 7], weekly: [6] };   // 周常 on 周六
/** The built-in 预设 every day falls back to; it has no delete / hide path. */
export const FALLBACK_PRESET = "daily";
export const DAY_LABELS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"];
const cleanDays = (raw) => [...new Set((Array.isArray(raw) ? raw : []).filter((n) => Number.isInteger(n) && n >= 1 && n <= 7))].sort();

export function snapshotOf(profile, name, now = Date.now(), days = [], createdAt = now) {
  return {
    name,
    preset: profile.preset || null,
    tasks: (profile.tasks || []).map((t) => ({ name: t.name, enabled: t.enabled === true, option: { ...(t.option || {}) } })),
    removed_tasks: [...(profile.removed_tasks || [])],
    days: cleanDays(days),
    saved_at: now,
    created_at: createdAt,
  };
}

/** Plans read from storage: well-formed, unique names, capped; weekdays may overlap; a plan without `created_at` counts as created in list order (older first). */
export function cleanPlans(raw) {
  const out = [];
  const seen = new Set();
  for (const item of Array.isArray(raw) ? raw : []) {
    const name = cleanPlanName(item?.name);
    if (!name || seen.has(name) || !Array.isArray(item.tasks) || out.length >= MAX_PLANS) continue;
    seen.add(name);
    const days = cleanDays(item.days);
    out.push({
      name, preset: typeof item.preset === "string" ? item.preset : null, tasks: item.tasks,
      removed_tasks: Array.isArray(item.removed_tasks) ? item.removed_tasks : [], days, saved_at: Number(item.saved_at) || 0,
      created_at: Number(item.created_at) > 0 ? Number(item.created_at) : out.length + 1,
    });
  }
  return out;
}

/** Weekdays of the built-in 预设: { presetName: [1..7] }; weekdays may overlap with plans and other presets. */
export function cleanPresetDays(raw) {
  const out = {};
  for (const [name, days] of Object.entries(raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {})) {
    const list = cleanDays(days);
    if (list.length) out[name] = list;
  }
  return out;
}

/** When a 预设 first got weekdays: { presetName: ms }; the ranking of 预设 against newer plans. */
export function cleanPresetSince(raw) {
  const out = {};
  for (const [name, at] of Object.entries(raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {})) if (Number(at) > 0) out[name] = Number(at);
  return out;
}

/** Per-device display names of the built-in 预设: { presetName: label } (a rename never touches the 预设 itself). */
export function cleanPresetNames(raw) {
  const out = {};
  for (const [name, label] of Object.entries(raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {})) {
    const clean = cleanPlanName(label);
    if (clean) out[name] = clean;
  }
  return out;
}

/** Per-device edited contents of built-in 预设: { presetName: { tasks, removed_tasks, saved_at } } (an override of the shipped 预设). */
export function cleanPresetEdits(raw) {
  const out = {};
  for (const [name, edit] of Object.entries(raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {})) {
    if (!Array.isArray(edit?.tasks)) continue;
    out[name] = { tasks: edit.tasks, removed_tasks: Array.isArray(edit.removed_tasks) ? edit.removed_tasks : [], saved_at: Number(edit.saved_at) || 0 };
  }
  return out;
}

/** Built-in 预设 hidden on this device (日常 can never be hidden). */
export function cleanHiddenPresets(raw) {
  return [...new Set((Array.isArray(raw) ? raw : []).filter((n) => typeof n === "string" && n && n !== FALLBACK_PRESET))];
}

/** 预设 shown in the 方案 row: not hidden, with the device's display name when renamed. */
export function visiblePresets(presets, names = {}, hidden = []) {
  return presets.filter((p) => !hidden.includes(p.name)).map((p) => ({ ...p, shown: names[p.name] || p.label.replace(/（.*?）/g, "") }));
}

/** Rename a 预设 (display only); an empty name restores the built-in one. Returns { names } or { error }. */
export function renamePreset(names, presets, plans, name, raw) {
  const next = { ...names };
  if (!String(raw ?? "").trim()) { delete next[name]; return { names: next }; }
  const label = cleanPlanName(raw);
  if (!label) return { error: NAME_RULE };
  const taken = new Set([...plans.map((p) => p.name), ...presets.filter((p) => p.name !== name).map((p) => next[p.name] || p.label.replace(/（.*?）/g, ""))]);
  if (taken.has(label)) return { error: "已有同名方案" };
  next[name] = label;
  return { names: next };
}

/** { plans, active, day, presetDays }: `day` is the game day whose plan choice is settled (weekday auto-select or a manual pick). */
export function loadPlanStore() {
  const raw = loadLocal(PLANS_KEY);
  const plans = cleanPlans(raw?.plans);
  const active = typeof raw?.active === "string" && plans.some((p) => p.name === raw.active) ? raw.active : null;
  const taken = plans.flatMap((p) => p.days);
  // default: the built-in 日常 on all seven days, only while no assignment was ever stored
  const presetDays = raw?.presetDays === undefined && taken.length === 0 ? { ...DEFAULT_PRESET_DAYS } : cleanPresetDays(raw?.presetDays);
  return { plans, active, day: typeof raw?.day === "string" ? raw.day : null, presetDays, presetSince: cleanPresetSince(raw?.presetSince),
    presetNames: cleanPresetNames(raw?.presetNames), hiddenPresets: cleanHiddenPresets(raw?.hiddenPresets), presetEdits: cleanPresetEdits(raw?.presetEdits) };
}

/** Writes the plan store; `day` and `presetDays` are kept from the stored value unless given. */
export function savePlanStore(plans, active, day = undefined, presetDays = undefined, presetSince = undefined, presetNames = undefined, hiddenPresets = undefined, presetEdits = undefined) {
  const old = loadLocal(PLANS_KEY);
  const keptDay = day === undefined ? old?.day : day;
  const keptPresets = presetDays === undefined ? old?.presetDays : presetDays;
  const keptSince = presetSince === undefined ? old?.presetSince : presetSince;
  const keptNames = presetNames === undefined ? old?.presetNames : presetNames;
  const keptHidden = hiddenPresets === undefined ? old?.hiddenPresets : hiddenPresets;
  const keptEdits = presetEdits === undefined ? old?.presetEdits : presetEdits;
  return saveLocal(PLANS_KEY, { plans, active, ...(typeof keptDay === "string" ? { day: keptDay } : {}),
    ...(keptNames && typeof keptNames === "object" && Object.keys(keptNames).length ? { presetNames: keptNames } : {}),
    ...(keptEdits && typeof keptEdits === "object" && Object.keys(keptEdits).length ? { presetEdits: keptEdits } : {}),
    ...(Array.isArray(keptHidden) && keptHidden.length ? { hiddenPresets: keptHidden } : {}),
    ...(keptSince && typeof keptSince === "object" ? { presetSince: keptSince } : {}),
    ...(keptPresets && typeof keptPresets === "object" ? { presetDays: keptPresets } : {}) });
}

/** Save / overwrite a plan by name (its weekdays stay). Returns { plans, name, replaced } or { error }. */
export function upsertPlan(plans, profile, rawName, now = Date.now()) {
  const name = cleanPlanName(rawName);
  if (!name) return { error: NAME_RULE };
  const old = plans.find((p) => p.name === name);
  if (!old && plans.length >= MAX_PLANS) return { error: `最多 ${MAX_PLANS} 个方案：需删除一个` };
  const next = snapshotOf(profile, name, now, old?.days, old?.created_at || now);
  return { plans: old ? plans.map((p) => (p.name === name ? next : p)) : [...plans, next], name, replaced: Boolean(old) };
}

export function removePlan(plans, name) {
  return plans.filter((p) => p.name !== name);
}

/** 「自定义」, 「自定义 2」, … the first name no plan uses. */
export function autoPlanName(plans) {
  const used = new Set(plans.map((p) => p.name));
  if (!used.has("自定义")) return "自定义";
  for (let n = 2; ; n += 1) if (!used.has(`自定义 ${n}`)) return `自定义 ${n}`;
}

/** Rename a plan; the new name must be free. Returns { plans, name } or { error }. */
export function renamePlan(plans, from, rawName) {
  const name = cleanPlanName(rawName);
  if (!name) return { error: NAME_RULE };
  if (name === from) return { plans, name };
  if (plans.some((p) => p.name === name)) return { error: "已有同名方案" };
  return { plans: plans.map((p) => (p.name === from ? { ...p, name } : p)), name };
}

/** Auto-save step (pure): the selected plan takes the live settings; with no plan selected nothing is created here. */
export function syncPlans(plans, active, profile, now = Date.now()) {
  const plan = plans.find((p) => p.name === active);
  if (!plan || taskKey(profile) === taskKey(plan)) return { plans, active, changed: false };
  return { plans: upsertPlan(plans, profile, plan.name, now).plans, active: plan.name, changed: true };
}

/** Auto-save step of a selected built-in 预设 (pure): the live settings become its override; equal to the shipped 预设 drops it. */
export function syncPreset(edits, name, profile, builtin, now = Date.now()) {
  const current = edits[name];
  if (taskKey(profile) === taskKey(builtin)) {
    if (!current) return { edits, changed: false };
    const { [name]: _gone, ...rest } = edits;
    return { edits: rest, changed: true };
  }
  if (current && taskKey(profile) === taskKey(current)) return { edits, changed: false };
  const snap = snapshotOf(profile, name, now);
  return { edits: { ...edits, [name]: { tasks: snap.tasks, removed_tasks: snap.removed_tasks, saved_at: now } }, changed: true };
}

/** The profile a 预设 loads: its stored override when there is one (sanitised like any stored profile), else `builtin`. */
export function profileFromPresetEdit(schema, name, edit, builtin) {
  return edit ? profileFromPlan(schema, { preset: name, tasks: edit.tasks, removed_tasks: edit.removed_tasks }) : builtin;
}

/** Compact weekdays of a plan: 「周一–周五」 for a run of 3+ days, else the labels apart (「周六 周日」). */
export function daysText(days) {
  const list = cleanDays(days);
  const parts = [];
  for (let i = 0; i < list.length;) {
    let j = i;
    while (j + 1 < list.length && list[j + 1] === list[j] + 1) j += 1;
    if (j - i >= 2) parts.push(`${DAY_LABELS[list[i] - 1]}–${DAY_LABELS[list[j] - 1]}`);
    else for (let k = i; k <= j; k += 1) parts.push(DAY_LABELS[list[k] - 1]);
    i = j + 1;
  }
  return parts.join(" ");
}

/** Game day "YYYY-MM-DD" (store.gameDay: JST 05:00 reset) -> weekday 1 (一) .. 7 (日). */
export function weekdayOf(day) {
  const n = new Date(`${day}T00:00:00Z`).getUTCDay();
  return n === 0 ? 7 : n;
}

/** The plan that claims a game day: of several, the most recently created (a later list position breaks a tie). */
export function planForDay(plans, day) {
  const wd = weekdayOf(day);
  let best = null;
  plans.forEach((p, i) => {
    if (!(p.days || []).includes(wd)) return;
    const at = Number(p.created_at) || i + 1;
    if (!best || at >= best.at) best = { plan: p, at };
  });
  return best ? best.plan : null;
}

/**
 * What a game day selects: { kind: "plan" | "preset", name }. Plans and 预设 that list the weekday compete; the most recently
 * created plan (a 预设: the time of its first weekday assignment) wins and 日常 ranks lowest. Nothing claiming the day
 * falls back to 日常, so the result is never null.
 */
export function targetForDay(plans, presetDays, day, presetSince = {}) {
  const wd = weekdayOf(day);
  let best = null;
  const offer = (target, at) => { if (!best || at >= best.at) best = { target, at }; };
  plans.forEach((p, i) => { if ((p.days || []).includes(wd)) offer({ kind: "plan", name: p.name }, Number(p.created_at) || i + 1); });
  for (const [name, days] of Object.entries(presetDays || {})) {
    if (name !== FALLBACK_PRESET && days.includes(wd)) offer({ kind: "preset", name }, Number(presetSince?.[name]) || 0);
  }
  return best ? best.target : { kind: "preset", name: FALLBACK_PRESET };
}

/** Switch one weekday of a plan (kind "plan") or a 预设; other owners keep it. Returns { plans, presetDays, presetSince }. */
export function setWeekday(plans, presetDays, target, weekday, on, presetSince = {}, now = Date.now()) {
  if (!Number.isInteger(weekday) || weekday < 1 || weekday > 7) return { plans, presetDays, presetSince };
  if (target.kind === "plan") {
    const nextPlans = plans.map((p) => (p.name === target.name ? { ...p, days: cleanDays(on ? [...(p.days || []), weekday] : (p.days || []).filter((n) => n !== weekday)) } : p));
    return { plans: nextPlans, presetDays, presetSince };
  }
  const days = cleanDays(on ? [...(presetDays?.[target.name] || []), weekday] : (presetDays?.[target.name] || []).filter((n) => n !== weekday));
  const nextPresets = { ...presetDays };
  if (days.length) nextPresets[target.name] = days; else delete nextPresets[target.name];
  const since = { ...presetSince };
  if (days.length && !since[target.name]) since[target.name] = now;
  if (!days.length) delete since[target.name];
  return { plans, presetDays: nextPresets, presetSince: since };
}

/** Switch one weekday of a plan (weekdays may overlap with other plans). */
export function setPlanDay(plans, name, weekday, on) {
  return setWeekday(plans, {}, { kind: "plan", name }, weekday, on).plans;
}

/** A saved plan applied to the schema: unknown tasks / options are dropped; spend and input never travel in it. */
export function profileFromPlan(schema, plan) {
  return sanitizeProfile(schema, { schema_version: PROFILE_VERSION, preset: plan.preset, tasks: plan.tasks, removed_tasks: plan.removed_tasks }, plan.preset);
}

// ---------------------------------------------------------------- save indicator
export const SAVE_TEXT = {
  saved: "已自动保存",
  failed: "保存失败，改动尚未保存",
};

/** Beside the 方案 selector: only a failed save, with 重试 (a saved state needs no line). */
export function saveIndicator(state, actions) {
  const status = state.saveStatus || { state: "saved" };
  const items = [];
  if (status.state === "failed") {
    items.push(h("span", { class: "save-state is-failed", role: "status", title: status.error || null }, h("span", { class: "save-dot", "aria-hidden": "true" }), h("span", { text: SAVE_TEXT.failed })));
    items.push(h("button", { class: "btn btn-text btn-small", type: "button", dataset: { focusKey: "save-retry" }, onclick: () => actions.retrySave() }, "重试"));
  }
  return items;
}

// ---------------------------------------------------------------- 新建 / 编辑 dialog
export function ensureStyles() {
  if (typeof document === "undefined" || document.querySelector(`link[href="${STYLE_HREF}"]`)) return;
  document.head.append(h("link", { rel: "stylesheet", href: STYLE_HREF }));
}

/**
 * One dialog for 新建 (copy the current settings into a named plan; name and weekdays together) and, with `plan` or
 * `presetName`, the editor of that plan / built-in 预设: name, weekdays (applied at once) and 删除 (a 预设: hide it on this
 * device; 日常 has no 删除). `on`: { create(name, days), rename(from, to), renamePreset(name, to), day(target, weekday, on)
 * with target { kind: "plan" | "preset", name }, remove(name), hidePreset(name), restoreDefault(name), restorePresets() }. A 预设 rename is a
 * per-device display name (empty = the built-in name). create / rename return { error } to keep the dialog open.
 */
export function openPlanDialog(state, { plan = null, presetName = null, presetLabel = null, on }) {
  if (typeof document === "undefined" || typeof document.createElement("dialog").showModal !== "function") return null;
  ensureStyles();
  const editing = plan ? (state.plans || []).find((p) => p.name === plan) : null;
  const preset = !editing && presetName ? { name: presetName, days: (state.presetDays || {})[presetName] || [] } : null;
  const target = editing || preset;
  const hidden = state.hiddenPresets || [];
  const dialog = h("dialog", { class: "dialog plan-dialog", "aria-labelledby": "plan-dialog-title" });
  const close = () => { dialog.close(); dialog.remove(); };
  const input = h("input", { class: "input", type: "text", maxlength: String(MAX_NAME), id: "plan-name", autocomplete: "off",
    placeholder: "方案名", value: editing ? editing.name : preset ? presetLabel || preset.name : autoPlanName(state.plans || []) });
  const message = h("p", { class: "small plan-message", role: "status" });
  const submit = () => {
    const value = input.value.trim();
    const result = editing ? (value === editing.name ? {} : on.rename(editing.name, input.value))
      : preset ? (value === (presetLabel || preset.name) ? {} : on.renamePreset(preset.name, input.value))
        : on.create(input.value, [...days]);
    if (result?.error) { message.textContent = result.error; input.focus(); return; }
    close();
  };
  input.addEventListener("keydown", (event) => { if (event.key === "Enter") { event.preventDefault(); submit(); } });
  const days = new Set(target?.days || []);
  const dayRow = h("div", { class: "plan-days", role: "group", "aria-label": "自动选用的星期" },
    DAY_LABELS.map((dayLabel, i) => {
      const button = h("button", { type: "button", class: `chip plan-day${days.has(i + 1) ? " is-on" : ""}`, "aria-pressed": String(days.has(i + 1)), dataset: { day: String(i + 1) },
        onclick: () => {
          const next = !days.has(i + 1);
          if (target) on.day({ kind: editing ? "plan" : "preset", name: target.name }, i + 1, next);
          if (next) days.add(i + 1); else days.delete(i + 1);
          button.classList.toggle("is-on", next);
          button.setAttribute("aria-pressed", String(next));
        } }, dayLabel);
      return h("div", { class: "plan-day-cell" }, button);
    }));
  const canDelete = Boolean(editing) || (Boolean(preset) && preset.name !== FALLBACK_PRESET);
  dialog.append(...[
    h("h2", { id: "plan-dialog-title", class: "dialog-title", text: editing ? "编辑方案" : preset ? "编辑预设" : "新建方案" }),
    h("label", { class: "eyebrow", for: "plan-name", text: "方案名" }), input, message,
    h("span", { class: "eyebrow", text: "这几天自动选用" }), dayRow,
    h("div", { class: "dialog-actions" },
      canDelete ? h("button", { type: "button", class: "btn btn-danger", dataset: { planDelete: "1" }, title: preset ? "从方案列表删除（可在「新建」里恢复预设）" : null,
        onclick: () => { if (editing) on.remove(editing.name); else on.hidePreset(preset.name); close(); } }, "删除") : null,
      preset && (state.presetEdits || {})[preset.name] ? h("button", { type: "button", class: "btn btn-text btn-small", dataset: { presetReset: "1" }, title: "放弃本机对这个预设的修改",
        onclick: () => { on.restoreDefault(preset.name); close(); } }, "恢复默认") : null,
      !target && hidden.length ? h("button", { type: "button", class: "btn btn-text btn-small", dataset: { planRestore: "1" }, onclick: () => { on.restorePresets(); close(); } }, `恢复预设（${hidden.length}）`) : null,
      h("span", { class: "grow" }),
      target ? null : h("button", { type: "button", class: "btn", onclick: close }, "取消"),
      h("button", { type: "button", class: "btn btn-primary", dataset: { planSave: "1" }, onclick: submit }, target ? "完成" : "创建"))].filter(Boolean));
  dialog.addEventListener("cancel", (event) => { event.preventDefault(); close(); });
  document.body.append(dialog);
  dialog.showModal();
  input.focus();
  input.select();
  return dialog;
}
