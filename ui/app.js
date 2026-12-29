// MaaShinyColors panel UI (U0.2). Native ES modules, no build step, no external resources.
// In the BrowserHost UI WebView2 the page talks to the host only through the ui/protocol.json whitelist.
// In an ordinary browser it runs in mock mode: a 1280x720 placeholder game area plus the panel, fed by
// synthetic fixtures, so the whole window can be previewed offline.
import { focusAfterRender, h, clear, jaText, setJaTerms, formatTime } from "./components/dom.js";
import { guardedRender, toast, openConfirm } from "./components/common.js";
import { cardDetailsStatus } from "./components/card-library.js";
import { HostBridge, MockBridge, inWebView, loadLocal, saveLocal } from "./components/bridge.js";
import { clampFesProfile } from "./components/fes-limits.js";
import { Store, gameDay, sanitizeProfile, profileFromPreset, profileToRunConfig, profileSpendFlags, PROFILE_VERSION, applyTaskPlacement, applyConsent, addTaskToPlan, removeTaskFromPlan, restoreTaskToPlan } from "./components/store.js";
import { hostSummary, visibleTabs, hostChange } from "./components/header.js";
import { renderQueue, scrollActivity, watchScrolling } from "./components/render-queue.js";
import { devMode, devRunMode, optionRows, startBlockers, addConflicts, SCENARIO_CASES, SCENARIO_OPTION, wingOnly, singleTaskState, dailyRunState, wingBlockers, taskPlacement, consentOptions, taskInQueue, taskShown, taskName, WING_TASK } from "./components/display.js";
import { loadAcks, saveAcks, openLedger, noteKey, openNotes } from "./components/acks.js";
import { loadPassiveReadings, passiveReadingTiles, passiveGachaHint, gachaReminder, mergeTiles } from "./components/passive-readings.js";
import { loadEndResult, maybeOpenPreview, openProduceEnd, unseenEndResult } from "./components/produce-end.js";
import { loadTeamSnapshot } from "./components/team-snapshot.js";
import { loadTeamProposal } from "./components/team-proposal.js";
import { loadGameAssets } from "./components/game-assets.js";
import { openItemPicker } from "./components/card-picker.js";
import { openTrainingCardPicker } from "./components/team-picker.js";
import { openTaskPicker } from "./components/task-add.js";
import { loadPlanStore, savePlanStore, upsertPlan, removePlan, renamePlan, renamePreset, visiblePresets, setWeekday, targetForDay, syncPlans, syncPreset, profileFromPlan, profileFromPresetEdit, openPlanDialog } from "./components/plans.js";
import { ownedCards, saveOwnedCards, clearOwnedCardsLocal } from "./components/team-store.js";
import { clearCardScanLocalState } from "./components/resource-cards.js";
import { readingTiles, refreshHoldings } from "./components/resource-panel.js";
import { reasonText, updateCardScanProgress } from "./components/card-scan.js";
import { knowhowScanGate, librarySync, openKnowhowScanConfirm, openLibrarySyncPrompt, updateKnowhowScanProgress } from "./components/knowhow-scan.js";
import { invalidateKnowhowData, loadKnowhowData } from "./components/knowhow-data.js";
import { attentionItems, startNotice } from "./components/daily-panel.js";
import { COUNTDOWN_MS, dueStarts, entriesOf, entryLabel, entryNames, idleResult, LOG_KEY, openRerun, scheduleStep, scheduledState, startupState, STEP_MS } from "./components/schedule.js";
import { liveModel, liveRunning, liveBanner, restoredRun, updateLiveTick } from "./components/live-panel.js";
import protocol from "./protocol.js";
import { applyAppearance, loadDockSide, panelSide, saveDockSide, VISITOR_LABEL, windowLayout } from "./components/appearance-settings.js?v=7";
import { loadTicks, saveTicks, emptyTicks, untickDone, forgetTicks, retickForDay } from "./components/day-ticks.js";
import { loadLayout, saveLayout, watchLayout } from "./components/layout-mode.js";
import { availableUpdateVersion, startupNotice } from "./components/support-settings.js";
import { liveProblems } from "./components/task-panel.js";
import "./components/wing-panel.js";
import { haloStartNotice } from "./components/wing-run.js";
import { addOwnRun, isOwnRun, dayRuns, legNames, namesText, ownRunState, runLegs, tickedNames, withNames } from "./components/own-runs.js";
import { autoModel, previewStage283Team } from "./components/stage283-auto.js";
import { S283_VIEW, stage283Model, s283Takeover, s283Close } from "./components/stage283-view.js";
import "./components/stage283-page.js";
import { logPanel, logsShown } from "./components/log-panel.js";
import { createChibiVisitor } from "./components/chibi-visitor.js?v=10";
import { updateHomeTick } from "./components/home-panel.js";
import { frameDialogs } from "./components/dialog-frame.js";
import { guideOpen, guideSeen, openGuide, savedKind } from "./components/guide.js";
import { demoRun, guideKind, guideSteps } from "./components/guide-steps.js";
import { wireIcons } from "./components/task-icons.js";
import { loadWeekLog, saveWeekLog, addProduced } from "./components/week-log.js";
import "./components/resource-panel.js";
import "./components/wing-panel.js";
import { autoBookPrefs } from "./components/knowhow-panel.js";
import { autoRuns } from "./components/knowhow-auto.js";
import "./components/settings-panel.js?v=6";

// 主页 first; ?tab=logs (preview) opens the log drawer over 主页.
const PANEL_TAGS = {
  live: "sc-live-panel",  // 「运行中」: shown while a run is live; takes over once per run
  s283: "sc-s283-panel",  // v0.2 「283」: shown while the game is in 283 Stage; takes over once per visit
  home: "sc-home-panel",
  tasks: "sc-task-panel",
  produce: "sc-wing-panel",  // 2026-10-13: W.I.N.G. (and later other Produce runs) start here, never in the daily queue
  resources: "sc-resource-panel",
  knowhow: "sc-knowhow-panel",
  settings: "sc-settings-panel",
};
const PREFS_KEY = "sc-ui-prefs";
const OWN_RUNS_KEY = "sc-ui-own-runs";   // today's finished W.I.N.G. / Halo / 283 Stage rows (own-runs.js)
const DEFAULT_PREFS = { theme: "system", notify: {}, developer: false };
const TAB_ALIASES = { daily: "home", logs: "home", wing: "produce" };
const TERMINAL = new Set(["succeeded", "skipped", "failed", "uncertain", "guard_refused", "takeover"]);

async function createBridge() {
  if (inWebView()) return { bridge: new HostBridge(protocol, window.chrome.webview), demo: null };
  const fixtures = await import("./fixtures/mock-bundle.js");
  return { bridge: new MockBridge(protocol, fixtures), demo: fixtures.demo };
}

function emptyDemo() {
  return { host: { connected: false }, policy: {}, live_entry: {}, runs: [], logs: [], readings: [], ledger: [], audit: [], daily: { items: [] }, produce: null };
}

function applyPrefs(prefs) {
  applyAppearance(document.documentElement, prefs);
}

function buildLayout(layout) {
  const app = document.getElementById("app");
  clear(app);
  app.className = `app layout-${layout}`;
  app.removeAttribute("aria-busy");
  const header = document.createElement("sc-app-header");
  const rail = document.createElement("sc-tab-rail");
  const body = h("div", { id: "panel-body", class: "panel-body", role: "tabpanel" });
  // 日志: a drawer over the page, or from 1200 px (.app[data-aside]) a column beside it; empty while closed
  const aside = h("div", { class: "run-aside" });
  const drawer = h("div", { class: "log-layer", hidden: true });
  const panel = h("aside", { class: "side-panel", "aria-label": "工具面板" }, rail, body, aside, drawer);
  const parts = { header, rail, body, aside, drawer, statusbar: null };
  if (layout === "window") {
    const game = h("main", { class: "game-area", "aria-label": "游戏画面占位" },
      h("div", { class: "game-frame" },
        h("div", { class: "game-caption" },
          h("span", { class: "game-size num", text: "1280 × 720" }))));
    parts.statusbar = h("footer", { class: "status-bar", "aria-label": "状态栏" });
    app.append(header, game, panel, parts.statusbar);
  } else {
    app.append(header, panel);
  }
  return parts;
}

const LOG_DOCK_KEY = "sc-ui-log-docked";

function showLogs(store, patch) {
  const docked = store.get().wide === "aside";
  if (docked) saveLocal(LOG_DOCK_KEY, true);
  store.set({ ...patch, ...(docked ? { logDocked: true } : { logDrawer: true }), logSeenTs: Date.now() });
  if (!docked) focusAfterRender("log-close");
}

/** 日志: the column beside the page (≥ 1200 px) or the drawer over it; the page behind an open drawer takes no input. */
function renderLogs(parts, state, actions) {
  const docked = state.wide === "aside", shown = logsShown(state), { aside, drawer } = parts;
  if (docked && shown) guardedRender(aside, (el) => el.append(logPanel(state, actions, { docked: true }))); else if (aside.firstChild) clear(aside);
  const open = shown && !docked, entering = open && drawer.hidden;
  drawer.hidden = !open;
  [parts.rail, parts.body].forEach((el) => { el.inert = open; });
  if (!open) { if (drawer.firstChild) clear(drawer); return; }
  guardedRender(drawer, (el) => el.append(h("div", { class: "log-scrim", onclick: () => actions.closeLogs() }),
    h("div", { class: `log-sheet${entering ? " is-entering" : ""}`, role: "dialog", "aria-modal": "true", "aria-label": "日志" }, logPanel(state, actions))));
}

function renderStatusBar(el, state) {
  if (!el) return;
  clear(el);
  const last = state.logs[state.logs.length - 1];
  const host = hostSummary(state.host);
  el.append(h("span", { class: "sb-item sb-log" }, last ? jaText(`${formatTime(last.ts)}  ${last.text}`) : "暂无日志"));
  if (devMode(state)) {
    el.append(
      h("span", { class: "sb-item num" }, `帧龄 ${state.host?.frame_age_ms ?? "—"} ms`),
      h("span", { class: "sb-item num" }, `点击 ${state.host?.clicks_this_run ?? 0}`));
  }
  el.append(h("span", { class: `sb-item tone-text-${host.tone}` }, host.text));
}

function tabBadges(state) {
  const attention = Object.entries(state.taskStatus).filter(([n, s]) => ["uncertain", "takeover"].includes(s.status) && taskInQueue(state, n));
  const wing = Object.entries(state.taskStatus).filter(([n, s]) => ["uncertain", "takeover"].includes(s.status) && n === WING_TASK);
  const today = gameDay(state.now ? new Date(state.now) : new Date());
  const home = openNotes(state, attentionItems(state, today), today).filter((i) => i.key !== "host");  // host state is already in the header
  const ledger = openLedger(state);   // 已核对 entries drop out (acks.js)
  const update = availableUpdateVersion(state.host, state.prefs.update_channel === "beta" ? "beta" : "stable");
  const badge = (list, title, sig) => (list.length ? { text: String(list.length), tone: "uncertain", title: `${list.length} ${title}`, sig: JSON.stringify(sig) } : null);
  return {
    home: badge(home, "项待处理", home.map((i) => i.key)),
    tasks: badge(attention, "个任务待核对", attention.map(([n, s]) => [n, s.status])),
    produce: badge(wing, "个结果待核对", wing.map(([n, s]) => [n, s.status])),
    resources: badge(ledger, "条消耗待核对", ledger.map((l) => l.id ?? l.ts ?? l.status)),
    settings: update ? { text: "更新", tone: "primary", title: `发现新版本 ${update}`, sig: update } : null,
  };
}

/**
 * Red dots clear once the user has looked: the open tab never shows its dot, and the dot stays gone until the items
 * behind it change (a new or different item brings it back).
 */
function visibleBadges(store, state) {
  const all = tabBadges(state);
  const seen = { ...(state.badgeSeen || {}) };
  let moved = false;
  const out = {};
  for (const [key, badge] of Object.entries(all)) {
    if (!badge) { if (key in seen) { delete seen[key]; moved = true; } continue; }
    if (key === state.activeTab) { if (seen[key] !== badge.sig) { seen[key] = badge.sig; moved = true; } continue; }
    out[key] = seen[key] === badge.sig ? null : badge;
  }
  if (moved) store.state = { ...store.state, badgeSeen: seen };  // no re-render: nothing visible changes for this tab
  return out;
}

function captureView() {
  const active = document.activeElement;
  const focus = active?.dataset?.focusKey
    ? { key: active.dataset.focusKey, start: active.selectionStart ?? null, end: active.selectionEnd ?? null }
    : null;
  const scroll = {};
  document.querySelectorAll("[data-scroll-key]").forEach((el) => { scroll[el.dataset.scrollKey] = el.scrollTop; });
  // <details> the user opened or closed survive a re-render (keyed by data-open-key, else class + summary + occurrence).
  const open = new Map();
  detailsKeys().forEach(([key, el]) => open.set(key, el.open));
  return { focus, scroll, open };
}

function detailsKeys() {
  const seen = new Map();
  return [...document.querySelectorAll("#app details")].map((el) => {
    const base = el.dataset.openKey || `${el.className}|${el.querySelector(":scope > summary")?.textContent?.trim() || ""}`;
    const n = (seen.get(base) || 0) + 1;
    seen.set(base, n);
    return [`${base}#${n}`, el];
  });
}

function restoreView({ focus, scroll, open }) {
  detailsKeys().forEach(([key, el]) => {
    if (el.parentElement?.classList.contains("deck-view")) return;   // a section list opens its pick itself
    if (open?.has(key) && el.open !== open.get(key)) el.open = open.get(key);
  });
  document.querySelectorAll("[data-scroll-key]").forEach((el) => {
    if (el.dataset.scrollKey in scroll) el.scrollTop = scroll[el.dataset.scrollKey];
  });
  if (!focus) return;
  const el = document.querySelector(`[data-focus-key="${CSS.escape(focus.key)}"]`);
  if (!el || el.disabled) return;
  el.focus({ preventScroll: true });
  if (focus.start !== null && typeof el.setSelectionRange === "function") {
    try { el.setSelectionRange(focus.start, focus.end); } catch { /* not a text input */ }
  }
}

async function main() {
  const params = new URLSearchParams(window.location.search);
  const { bridge, demo: demoFixture } = await createBridge();
  await loadGameAssets();
  const layout = bridge.kind === "mock" && params.get("layout") !== "panel" ? "window" : "panel";
  const ready = await bridge.request("ui.ready", { protocol_version: 1 });
  const { schema, annotations } = await bridge.request("schema.get", {});
  const { profile: stored } = await bridge.request("profile.get", {});
  // 安全 tab: read-only policy summary from the host (display only; the mock preview uses its fixture).
  const hostPolicy = bridge.kind === "mock" ? null
    : await bridge.request("policy.get", {}).then((r) => r.policy || {}).catch(() => ({}));
  setJaTerms(annotations.ja_terms || []);
  // Preview-only: ?fresh=1 shows the first-run panel (no runs, readings or scans) for new-user review.
  const fresh = bridge.kind === "mock" && params.get("fresh") === "1";
  const demo = fresh ? { ...emptyDemo(), host: { ...demoFixture?.host, run_live: null } } : demoFixture || emptyDemo();
  // Preview-only: ?setup=missing|downloading|paused|ready|incomplete|offline|upgrade|upgrade-missing (install and resource states).
  if (bridge.kind === "mock" && params.get("setup")) {
    const { setupHost } = await import("./fixtures/setup-states.js");
    demo.host = setupHost(params.get("setup"), demo.host);
    if (demoFixture) demoFixture.host = demo.host;
  }
  const prefs = { ...DEFAULT_PREFS, ...(bridge.kind === "mock" ? loadLocal(PREFS_KEY) : stored?.prefs) };
  // Preview-only overrides (mock bridge): ?theme=light|dark for screenshots of both themes.
  if (bridge.kind === "mock" && ["light", "dark", "system"].includes(params.get("theme"))) prefs.theme = params.get("theme");
  // Preview-only: ?accent= / ?font= / ?density= for screenshots of the 外观 choices.
  if (bridge.kind === "mock") for (const [param, key] of [["accent", "accent"], ["font", "font_size"], ["density", "density"]]) {
    if (params.has(param)) prefs[key] = params.get(param);
  }
  // Preview-only: ?dev=1|0 forces 开发者选项 for screenshots.
  if (bridge.kind === "mock" && ["0", "1"].includes(params.get("dev"))) prefs.developer = params.get("dev") === "1";
  // Preview-only: ?winlayout=1 pretends the host can move the panel (面板位置 and the header 拆分 button; nothing moves).
  if (bridge.kind === "mock" && params.get("winlayout") === "1") demo.host = { ...demo.host, window_layout: { panel_side: "right", supported: true } };
  // Preview-only: ?enginerun=1 loads the page beside a run that is already going (after a crash of the panel page).
  if (bridge.kind === "mock" && params.get("enginerun") === "1") demoFixture.host = { ...demoFixture.host, run_live: null, engine_run: { run_id: "ui-preview", mode: "supervised_daily",
    started_at: new Date(Date.now() - 95_000).toISOString(), stopping: false, tasks: [["Startup", "succeeded"], ["Shop", "succeeded"], ["Training", "running"], ["MatchSkip", "pending"]].map(([name, status]) => ({ name, status, reason: null })) } };
  // Preview-only: ?gamedata=1 pretends the host reports game_data (to look at the enabled controls; nothing is cleared).
  if (bridge.kind === "mock" && params.get("gamedata") === "1") demo.host = { ...demo.host, game_data: { muted: false, clear_supported: true, cache_bytes: 412 * 1024 * 1024, profile_bytes: 538 * 1024 * 1024, busy: false } };
  const defaultPreset = schema.run_config?.default_preset || schema.presets[0]?.name || null;
  // 2026-10-13: MissionStatus is an automatic read of the daily run and W.I.N.G. lives on 「Produce」; saved queues and
  // 我的方案 that still list them are adjusted on load (options kept, nothing fails).
  const placement = taskPlacement(annotations, schema);
  const consent = consentOptions(annotations);  // 2026-10-26: ticking Grade Fes is its spend consent
  const place = (profile) => applyConsent(applyTaskPlacement(profile, placement), consent);

  const planStore = loadPlanStore();  // U17: 我的方案 (panel storage; the host profile keeps only the current settings)
  const store = new Store({
    bridgeKind: bridge.kind,
    layoutMode: loadLayout(),  // 设置 → 外观 → 布局 (per device, localStorage)
    wide: null,  // 宽屏 tier from watchLayout: null (单栏) | "md" (分组列表 + 详情) | "aside" (+ 运行 column)
    taskSelected: null,  // 任务 list → detail pick in the wide layout
    // "browser_host" = the frameless game/demo host window: it paints 最小化 / 关闭 over the header's right end.
    hostKind: ready?.host || null,
    schema,
    annotations,
    host: demo.host,
    policy: hostPolicy ?? demo.policy,
    liveEntry: demo.live_entry,
    runs: demo.runs,
    logs: demo.logs,
    readings: demo.readings,
    runReadings: [],  // U3: filtered readings from engine run events (readings.update / run.history)
    ledger: demo.ledger,
    audit: demo.audit,
    daily: demo.daily,
    produce: demo.produce,
    profile: place(sanitizeProfile(schema, stored, defaultPreset)),
    prefs,
    dailyManual: stored?.daily_manual || {},
    taskStatus: {},
    supportInfo: null,  // 设置 → 关于 / 更新: app.support op=info (asked when the settings tab first renders)
    scheduleLog: loadLocal(LOG_KEY) || {},   // 定时: what was run or skipped, and the last result (schedule.js)
    scheduleWait: null,
    ownRuns: loadLocal(OWN_RUNS_KEY) || [],
    runQueue: null,   // { left, done, next }: one 开始 runs the list as several runs; left = next.length = tasks still to come
    acks: loadAcks(),  // 已核对: {day, tasks, ledger}, kept across restarts (acks.js)
    run: { active: false, id: null, mode: null, tasks: [] },
    liveTakeover: null,  // run_live id the 「运行中」 view already took over for (or "pending" after 开始)
    // ANN-17: the normal 开始 runs the ticked daily tasks for real (supervised_daily); 只识别 / 离线回放 are developer modes.
    runMode: bridge.kind === "mock" && params.get("replay") === "1" ? "offline_replay" : "supervised_daily",  // preview-only ?replay=1
    activeTab: params.get("produce") === S283_VIEW ? "s283"
      : PANEL_TAGS[TAB_ALIASES[params.get("tab")] || params.get("tab")] ? TAB_ALIASES[params.get("tab")] || params.get("tab") : "home",
    logDrawer: ["logs", "history"].some((k) => params.get("tab") === k || params.get(k === "logs" ? "log" : k) === "1"),  // preview: ?log=1 / ?history=1
    logDocked: loadLocal(LOG_DOCK_KEY) !== false,   // ≥ 1200 px: the log column shows (kept per device)
    logView: params.get("history") === "1" ? "history" : "logs",
    expanded: params.get("expand") ? params.get("expand").split(",") : [],
    plans: planStore.plans,
    activePlan: planStore.active,
    presetDays: planStore.presetDays,   // 预设 weekdays ({ daily: [1..5] }); shared with the plans' weekdays
    presetNames: planStore.presetNames,   // per-device display names of built-in 预设
    presetEdits: planStore.presetEdits,   // per-device edited contents of built-in 预设 (auto-saved; 恢复默认 drops one)
    hiddenPresets: planStore.hiddenPresets,   // 预设 removed from the 方案 row on this device (恢复预设 in 新建)
    presetSince: planStore.presetSince,   // when each 预设 first got weekdays (ranks it against plans created later)
    planDay: planStore.day,   // game day whose plan choice is settled (weekday auto-select or a manual pick)
    saveStatus: { state: "saved", at: null },  // U17: 已自动保存 / 保存失败 + 重试
    planUndo: null,  // { name, index, enabled } of the last task taken out of the 方案 (inline 撤销)
    logFilter: { level: "", task: "", text: "" },
    now: params.get("now") || null,
    produceView: null,  // (v0.2: 283 Stage moved to its own 「283」 tab; preview: ?produce=s283 opens it)
    s283Active: false,  // the 「283」 tab shows (like 「运行中」)
    s283Seen: false,    // the worker sees 283 Stage (this visit)
    s283Closed: false,  // 关闭 pressed during this visit
    s283Return: null,   // the tab the 283 takeover left, restored when 283 Stage ends
    s283Fix: params.get("produce") === S283_VIEW && params.get("fix") === "1",  // 283 Stage 「修正」 fold open (preview: &fix=1)
    s283Card: null,     // hand card picked for marks
    s283Insight: null,  // the 心得 row that is open
    s283Alt: null,      // { key, at }: another play shown on the hand
    s283Order: null,    // { key, names }: the 心得 order tried in the panel; key = the order it started from
    s283ReturnToSemi: false,  // set when switching from full-auto back to semi-auto
    s283Manual: false,  // keeps the 283 tab open while the watch worker starts after a manual switch
  });

  let lastProfileSave = Promise.resolve(true);
  const persist = () => {
    const s = store.get();
    const profile = { schema_version: PROFILE_VERSION, preset: s.profile.preset, tasks: s.profile.tasks, removed_tasks: s.profile.removed_tasks || [], daily_manual: s.dailyManual };
    if (bridge.kind === "mock") saveLocal(PREFS_KEY, s.prefs); else profile.prefs = s.prefs;
    lastProfileSave = bridge.request("profile.save", { profile }).then(() => {
      const at = formatTime(new Date());
      if (store.get().saveStatus.state !== "saved") store.set({ saveStatus: { state: "saved", at } }, "save-status");
      else store.get().saveStatus.at = at;
      return true;
    }).catch((error) => {
      store.set({ saveStatus: { state: "failed", at: null, error: String(error?.message || error) } }, "save-status");
      toast(`保存失败：${error.message}`, "danger");
      return false;
    });
    return lastProfileSave;
  };
  // U17: undoable replacement of the whole profile (重置 / 切换方案): the toast's 撤销 puts the previous one back.
  const replaceProfile = (profile, activePlan, message) => {
    const before = store.get();
    const previous = { profile: before.profile, activePlan: before.activePlan, taskStatus: before.taskStatus };
    store.set({ profile, activePlan, taskStatus: {}, planUndo: null });
    savePlanStore(store.get().plans, activePlan);
    persist();
    toast(message, "neutral", { action: { label: "撤销", onclick: () => {
      if (store.get().run.active) return;
      store.set(previous, "undo-replace");
      savePlanStore(store.get().plans, previous.activePlan);
      persist();
    } } });
  };
  // 2026-12-03 (user): the selected plan saves itself (debounced); a selected built-in 预设 saves itself the same way,
  // as a per-device override (恢复默认 drops it). A failed write shows the 保存失败 / 重试 state.
  let planTimer = null;
  const storageFailed = () => store.set({ saveStatus: { state: "failed", at: null, error: "方案保存失败，请检查本机存储" } }, "save-status");
  const flushPlan = () => {
    if (planTimer === null) return true;
    clearTimeout(planTimer);
    planTimer = null;
    const s = store.get();
    if (s.activePlan) {
      const next = syncPlans(s.plans, s.activePlan, s.profile);
      if (!next.changed) return true;
      store.set({ plans: next.plans });
      if (savePlanStore(next.plans, next.active)) return true;
      storageFailed();
      return false;
    }
    const name = s.profile.preset;
    if (!name || !schema.presets.some((p) => p.name === name)) return true;
    const next = syncPreset(s.presetEdits, name, s.profile, actions.presetProfile(name));
    if (!next.changed) return true;
    store.set({ presetEdits: next.edits });
    if (savePlanStore(s.plans, null, undefined, undefined, undefined, undefined, undefined, next.edits)) return true;
    storageFailed();
    return false;
  };
  const commitProfile = () => {
    clearTimeout(planTimer);
    planTimer = setTimeout(flushPlan, 400);
    return persist();
  };
  // the profile a 预设 loads on this device: its override, else the shipped contents
  const loadPreset = (name) => place(profileFromPresetEdit(schema, name, store.get().presetEdits[name], null) || profileFromPreset(schema, name));
  const settleDay = () => {
    const day = gameDay(store.get().now ? new Date(store.get().now) : new Date());
    store.set({ planDay: day });
    savePlanStore(store.get().plans, store.get().activePlan, day);
  };
  // 2026-12-03 (user): a task done today is unticked by itself, and ticked again the next game day (components/day-ticks.js)
  let ticks = loadTicks();
  const dayNow = () => gameDay(store.get().now ? new Date(store.get().now) : new Date());
  const forgetManual = (names) => { const next = forgetTicks(ticks, names, store.get().activePlan); if (next !== ticks) { ticks = next; saveTicks(ticks); } };
  const updateProfile = (mutate) => {
    const s = store.get();
    const tasks = s.profile.tasks.map((t) => ({ ...t, option: { ...t.option } }));
    mutate(tasks);
    store.set({ profile: clampFesProfile(schema, applyConsent({ ...s.profile, preset: s.profile.preset, tasks }, consent)) });
    commitProfile();
  };

  let storageAskedAt = 0;
  const presetCache = new Map();
  let guideDemo = false;  // 新手指引 「停止任务」: the panels draw a sample run
  const taskInPlan = (s, name) => s.profile.tasks.some((t) => t.name === name) && !(s.profile.removed_tasks || []).includes(name);
  let relayout = null;  // set once the layout is built (see watchLayout below)
  // 定时: one entry's note; false when it could not be kept (then nothing is started)
  const markSchedule = (id, change) => {
    const s = store.get(), ids = new Set(entriesOf(s.prefs).map((e) => e.id));
    const log = Object.fromEntries(Object.entries({ ...s.scheduleLog, [id]: { ...s.scheduleLog?.[id], ...change } }).filter(([key]) => ids.has(key)));
    const saved = saveLocal(LOG_KEY, log);
    store.set({ scheduleLog: log });
    return saved;
  };
  /** A Produce row: running (no outcome), or its result of today. */
  const markOwnRun = (name, startedAt, outcome = null, reason = null) => {
    const s = store.get(), ownRuns = outcome ? addOwnRun(s.ownRuns, name, { startedAt, outcome, reason }) : s.ownRuns;
    if (outcome) saveLocal(OWN_RUNS_KEY, ownRuns);
    const { [name]: _, ...taskStatus } = s.taskStatus;   // no null entries: every reader takes .status of what is there
    if (!outcome) taskStatus[name] = { status: "running", reason: null };
    store.set({ ownRuns, taskStatus });
  };
  const runEnd = (id) => new Promise((resolve) => {
    const look = () => {
      const s = store.get();
      if (s.run.id === id) return;
      store.removeEventListener("change", look);
      resolve(s.runs.find((r) => r.id === id) || { id, outcome: null });
    };
    store.addEventListener("change", look);
    look();
  });
  const engineIdle = async () => {
    for (let i = 0; i < 60 && (store.get().host?.engine_running || store.get().run.active); i += 1) await new Promise((done) => setTimeout(done, 1000));
  };
  let chainStop = false;
  /** Runs `names` in list order: neighbouring daily tasks as one run, each Produce row as its own (own-runs.js). A Produce
   *  row that did not finish ends it (the next task starts from the home page); a stop ends it at once.
   *  Returns { outcome, reason, at, rest }: rest = the tasks that were not run. */
  const runChain = async ({ names, scheduled = false }) => {
    const plan = withNames(store.get(), names), legs = runLegs(plan), text = (list) => namesText(plan, list);
    const lastDaily = legs.findLastIndex((leg) => leg.kind === "daily");
    // 「运行结束后」 (exit / sleep, once) waits for the last run
    const after = store.get().host?.window_background?.after_run, background = (value) => bridge.request("window.background", { op: "set", after_run: value });
    let held = after === "exit" || after === "sleep", total = null;
    const done = [];   // { name, status } of the finished runs, for the queue of 「运行中」
    if (!legs.length) return { outcome: "refused", reason: "所选任务不在当前方案", at: null, rest: null };
    chainStop = false;
    try {
      if (held) await background("none");
      for (const [i, leg] of legs.entries()) {
        const later = legs.slice(i + 1).flatMap(legNames);
        const end = (outcome, reason = null) => ({ outcome, reason, at: text(legNames(leg)), rest: outcome === "refused" ? null : text(later) || null });
        store.set({ runQueue: { left: later.length, done: [...done], next: later } });
        // a daily run ends at home; every other start needs its own way home. A 283 run in progress is taken over.
        if (leg.kind !== "daily" && legs[i - 1]?.kind !== "daily" && !(leg.kind === "stage283" && i === 0 && stage283Model(store.get().host || {}).inside === true)) {
          const refused = await actions.startRun(null, { scheduled: "startup" });
          if (refused !== null) return end("refused", refused);
          const first = await runEnd(store.get().run.id);
          if (first.outcome === "stopped") return end("stopped");
          await engineIdle();   // a failed 启动 does not end it: the run checks the page itself (a Produce in progress)
        }
        if (chainStop) return end("stopped");
        if (!later.length && held) { held = false; await background(after); }
        const startedAt = new Date().toISOString();
        const refused = leg.kind === "daily" ? await actions.startRun(null, { scheduled: scheduled ? "daily" : "list", names: leg.names, reads: i === lastDaily })
          : leg.kind === "stage283" ? await actions.startStage283({ scheduled: leg }) : await actions.startRun(WING_TASK, { scheduled: leg });
        if (refused !== null) return end("refused", refused);
        if (leg.name) markOwnRun(leg.name, startedAt);
        const record = await runEnd(store.get().run.id), outcome = record.outcome || "uncertain";
        if (leg.name) markOwnRun(leg.name, startedAt, outcome, record.reason || null);
        if (outcome === "stopped") return end("stopped");
        done.push(...(leg.name ? [{ name: leg.name, status: outcome }] : (record.tasks || []).filter((t) => leg.names.includes(t.name)).map(({ name, status }) => ({ name, status }))));
        if (leg.kind === "daily") { if (!total || outcome !== "succeeded") total = { ...end(outcome, record.reason), rest: null }; }
        else if (outcome !== "succeeded") return end(outcome, record.reason);
        else actions.untickDoneToday();
        if (later.length) await engineIdle();
        if (chainStop) return end("stopped");
      }
      return total || { outcome: "succeeded", reason: null, at: null, rest: null };
    } finally {
      if (held) await background(after).catch(() => {});
      store.set({ runQueue: null });
    }
  };
  const actions = {
    setTab: (key) => store.set({ activeTab: key }),
    /** 新手指引: walks the tabs over a dimmed page; ends on 主页. Nothing in the app is pressed while it is open. */
    openGuide: ({ start = 0, kind = "fresh" } = {}) => {
      if (store.get().run.active) return;
      if (store.get().logDrawer) store.set({ logDrawer: false });
      const before = { expanded: store.get().expanded, taskSelected: store.get().taskSelected };
      openGuide({ start, steps: guideSteps(kind, store.get().host), context: () => ({ host: store.get().host, wide: Boolean(store.get().wide), tab: store.get().activeTab }),
        run: (name) => (name === "openReleases" ? actions.support("open_link", { link: "releases" }) : actions[name]?.()),
        // the 任务设置 step opens one task's settings and 停止任务 shows a sample run: both only while their step is up
        enter: (step) => {
          guideDemo = step.demo === true;
          if (step.open && taskInPlan(store.get(), step.open)) actions.openTask(step.open);
          else store.set({ activeTab: step.tab, expanded: before.expanded, taskSelected: before.taskSelected });
        },
        leave: () => { guideDemo = false; store.set({ expanded: before.expanded, taskSelected: before.taskSelected }); },
        running: () => store.get().run.active,
        finish: () => { actions.setTab("home"); focusAfterRender("tab-home"); } });
    },
    // v0.2 283 Stage (read-only): the Produce tab's view; the host watches the screen only while it is shown.
    // 培育 → 283 Stage shows the automatic run settings in place; the 283 tab opens by itself in 283 Stage
    setProduceView: (view) => store.set({ produceView: view === S283_VIEW ? S283_VIEW : null,
      ...(view === S283_VIEW ? { wingAfterLibrary: false } : {}) }),
    closeS283: () => store.set(s283Close(store.get())),
    stage283Watch: async (active) => {
      try { await bridge.request("stage283.watch", { active: Boolean(active) }); }
      catch (error) { toast(`283 Stage：${error.message}`, "danger"); }
    },
    stage283Overlay: async (enabled) => {
      try { await bridge.request("stage283.overlay.set", { enabled: Boolean(enabled) }); }
      catch (error) { toast(`高亮框：${error.message}`, "danger"); }
    },
    // 目标 / 风格 / 牌型偏好: the host saves them (prefs + strategy.json) and the worker re-plans on its next frame.
    stage283Strategy: async (goal, style, roleTarget) => {
      if (store.get().s283StrategyPending) return;
      store.set({ s283StrategyPending: true });
      const params = roleTarget ? { goal, style, role_target: roleTarget } : { goal, style };
      try {
        const reply = await bridge.request("stage283.strategy.set", params);
        const host = store.get().host;
        const prev = host?.stage283?.strategy || {};
        const next = reply.strategy || { goal, style, role_target: roleTarget || prev.role_target || "auto" };
        store.set({ host: { ...host, stage283: { ...host?.stage283, strategy: next } } }, "status-tick");
      }
      catch (error) { toast(`策略：${error.message}`, "danger"); }
      finally {
        const s = store.get();
        store.set({ s283StrategyPending: false }, s.activeTab === "s283" || (s.activeTab === "produce" && s.produceView === S283_VIEW) ? "strategy" : "status-tick");
      }
    },
    // 「修正」: the host saves overrides.json and the worker applies it on its next frame.
    stage283Override: async (command, params) => {
      if (!/^stage283\.override\.[a-z_]+$/.test(command)) return;
      try { await bridge.request(command, params); }
      catch (error) { toast(`修正：${error.message}`, "danger"); }
    },
    readTeamScreen: async () => (await bridge.request("team.read_screen", {}, 25000)).cards,
    repaint: () => store.set({}, "preview"),
    // 锁定 / 排除 / 替换 on the 283 推荐编队: one team that respects the marks, or null; the page saves it as the chosen
    // team, whose own preview then binds the run.
    stage283TeamSearch: async (ask) => {
      const reqId = (store.get().s283PreviewSeq || 0) + 1;
      const stale = () => { const s = store.get(); store.set({ s283TeamSearch: null, s283TeamPreview: s.s283TeamPreview ? { ...s.s283TeamPreview, key: "" } : null }); };
      const kept = store.get().s283TeamPreview;
      store.set({ s283PreviewSeq: reqId, s283TeamSearch: reqId, s283TeamPreviewInflight: null, s283TeamPreview: kept ? { ...kept, key: "" } : null }, "preview");
      try {
        const reply = await bridge.request("stage283.team.preview", { ...ask, req_id: reqId }, 20000);
        if (store.get().s283TeamSearch !== reqId) return null;
        if (reply?.preview?.status !== "ok") throw new Error(reply?.preview?.reason || "没有结果");
        return reply.preview;
      } catch (error) {
        if (store.get().s283TeamSearch === reqId) toast(`推荐编队：${error.message}`, "danger");
        return null;
      } finally { if (store.get().s283TeamSearch === reqId) setTimeout(stale, 0); }   // after the caller saved the team
    },
    stage283TeamPreview: async ({ stat = "auto", slot = 1, role_target = "auto", p_card = "auto", pick = null, key }) => {
      const cur = store.get();
      if (cur.s283TeamPreviewInflight === key) return;
      const reqId = (cur.s283PreviewSeq || 0) + 1;
      store.set({ s283PreviewSeq: reqId, s283TeamPreviewInflight: key }, "preview");
      try {
        // setPref schedules the render before the profile save. Wait for the newest saved snapshot.
        await Promise.resolve();
        const saved = await lastProfileSave;
        if (store.get().s283PreviewSeq !== reqId) return;
        if (!saved && !await persist()) throw new Error("档案尚未保存");
        if (store.get().s283PreviewSeq !== reqId) return;
        const reply = await bridge.request("stage283.team.preview", { stat, slot, role_target, p_card, ...(pick ? { pick } : {}), req_id: reqId }, 20000);
        const latest = store.get();
        if (latest.s283PreviewSeq !== reqId) return;   // drop stale out-of-order reply
        const preview = reply?.preview;
        if (preview?.req_id !== reqId) throw new Error("推荐结果已失效");
        store.set({ s283TeamPreview: { key, data: preview }, s283TeamPreviewInflight: null });
      } catch (error) {
        const latest = store.get();
        if (latest.s283PreviewSeq !== reqId) return;
        store.set({ s283TeamPreview: { key, data: { status: "rejected", reason: error.message || "预览失败" } }, s283TeamPreviewInflight: null });
      }
    },
    setS283Pick: (change) => {
      const keep = {};
      for (const key of ["s283Fix", "s283Card", "s283Insight", "s283Alt", "s283Order"]) if (key in change) keep[key] = change[key];
      store.set(keep);
    },
    openS283Semi: async () => {
      const s = store.get();
      store.set({ s283Active: true, s283Closed: false, s283Manual: true, s283Return: s.activeTab === "s283" ? s.s283Return : s.activeTab, activeTab: "s283" });
      try { await bridge.request("stage283.watch", { active: true }); }
      catch (error) { toast(`283 Stage：${error.message}`, "danger"); }
    },
    // `scheduled` (runChain): the 培育 item { runs }; returns why it did not start, or null once it runs.
    startStage283: async ({ allowSpend = true, fromSemi = false, scheduled = null } = {}) => {
      const s = store.get();
      if (s.run.active || s.s283StrategyPending) return scheduled ? "任务运行中" : undefined;
      const blocked = bridge.kind === "mock" ? [] : liveProblems(s, { start: true });
      if (blocked.length) { if (scheduled) return blocked[0]; toast(`无法开始：${blocked[0]}`, "danger"); return; }
      try {
        if (!await persist()) return scheduled ? "设置没有保存" : undefined;
        // Strategy may have changed while the profile save was awaiting its acknowledgement.
        if (store.get().s283StrategyPending) return scheduled ? "策略正在保存" : undefined;
        const m = scheduled ? autoModel(s) : null;
        if (m?.team === "auto" && bridge.kind !== "mock") {
          // the host binds the run to a recommendation: 「培育」 asks for it while shown, a timed start asks here
          const seq = (store.get().s283PreviewSeq || 0) + 1;
          store.set({ s283PreviewSeq: seq }, "status-tick");
          const reply = await bridge.request("stage283.team.preview", { stat: m.stat, slot: m.slot, role_target: m.role_target, p_card: m.p || "auto", ...(m.pick ? { pick: m.pick } : {}), req_id: seq }, 20000);
          const preview = previewStage283Team(reply?.preview || { status: "rejected", reason: "推荐编队失败" });
          if (preview.status !== "ok") return preview.reason || "推荐编队失败";
        }
        const request = {
          mode: "supervised_stage283",
          confirmed: true,
          config: { tasks: [{ name: "Stage283Auto", enabled: true }] },
          spend_flags: allowSpend ? ["allow_stage283_spend"] : [],
          ...(scheduled ? { stage283_runs: scheduled.runs } : {}),
        };
        const { run_id: runId } = await bridge.request("run.start", request);
        store.set({
          run: { active: true, id: runId, mode: "supervised_stage283", tasks: ["Stage283Auto"], startedAt: new Date().toISOString() },
          taskStatus: { ...s.taskStatus, Stage283Auto: { status: "pending", reason: null } },
          s283ReturnToSemi: false,
          activeTab: "live", logDrawer: false, liveTakeover: "pending",
          ...(fromSemi ? { s283Closed: false } : {}),
        });
        return null;
      } catch (error) {
        if (scheduled) return error.message || "启动失败";
        toast(`无法开始：${error.message}`, "danger");
      }
    },
    switchStage283ToSemi: async () => {
      const s = store.get();
      if (!s.run.active) { await actions.openS283Semi(); return; }
      store.set({ s283ReturnToSemi: true });
      await actions.stopRun("cooperative");
    },
    openUpdateSection: (tab, section) => {
      actions.setTab(tab);
      queueMicrotask(() => {
        const chooser = document.querySelector(`[data-deck-fold="${section}"]`);
        if (chooser) { chooser.click(); return; }
        const fold = document.querySelector(`[data-fold="${section}"]`);
        if (fold) { fold.open = true; fold.scrollIntoView({ block: "nearest" }); }
      });
    },
    // 2026-12-03: choosing a 预设 or a plan settles today's plan choice (a weekday auto-select no longer overrides it).
    selectPreset: (name) => {
      if (!name) return;
      flushPlan();
      settleDay();
      replaceProfile(loadPreset(name), null, "已切换到预设方案");
    },
    selectPlan: (name) => {
      const plan = store.get().plans.find((p) => p.name === name);
      if (!plan || store.get().run.active) return;
      flushPlan();
      settleDay();
      replaceProfile(place(profileFromPlan(schema, plan)), plan.name, `已切换到方案「${plan.name}」`);
    },
    // 新建: copy the current settings into a new named plan and select it.
    createPlan: (rawName, days = []) => {
      const s = store.get();
      flushPlan();
      const result = upsertPlan(store.get().plans, s.profile, rawName);
      if (result.error) return result;
      if (result.replaced) return { error: "已有同名方案" };
      let weekdays = { plans: result.plans, presetDays: store.get().presetDays, presetSince: store.get().presetSince };
      for (const d of days) weekdays = setWeekday(weekdays.plans, weekdays.presetDays, { kind: "plan", name: result.name }, d, true, weekdays.presetSince);
      result.plans = weekdays.plans;
      if (!savePlanStore(result.plans, result.name, undefined, weekdays.presetDays, weekdays.presetSince)) {
        const error = "方案保存失败，请检查本机存储后重试";
        toast(error, "danger");
        return { error };
      }
      settleDay();
      store.set({ plans: result.plans, activePlan: result.name, presetDays: weekdays.presetDays, presetSince: weekdays.presetSince });
      toast(`已新建方案「${result.name}」`);
      return result;
    },
    renamePlan: (from, rawName) => {
      const s = store.get();
      flushPlan();
      const result = renamePlan(store.get().plans, from, rawName);
      if (result.error) return result;
      const activePlan = s.activePlan === from ? result.name : s.activePlan;
      if (!savePlanStore(result.plans, activePlan)) return { error: "方案保存失败，请重试" };
      store.set({ plans: result.plans, activePlan });
      return result;
    },
    // target = { kind: "plan" | "preset", name }: weekdays may overlap (the newest plan wins, see targetForDay)
    setPlanDay: (target, weekday, on) => {
      flushPlan();
      const next = setWeekday(store.get().plans, store.get().presetDays, target, weekday, on, store.get().presetSince);
      if (!savePlanStore(next.plans, store.get().activePlan, undefined, next.presetDays, next.presetSince)) { toast("保存失败，请重试", "danger"); return; }
      store.set({ plans: next.plans, presetDays: next.presetDays, presetSince: next.presetSince });
    },
    // the game day's weekday plan (also when the panel stays open over the reset); a manual pick settles the day
    applyWeekdayPlan: () => {
      const s = store.get();
      if (s.run.active) return;
      const day = gameDay(s.now ? new Date(s.now) : new Date());
      if (s.planDay === day) return;
      flushPlan();
      const shownDays = Object.fromEntries(Object.entries(store.get().presetDays).filter(([n]) => !store.get().hiddenPresets.includes(n)));
      const target = targetForDay(store.get().plans, shownDays, day, store.get().presetSince);
      settleDay();
      const plan = target.kind === "plan" ? store.get().plans.find((p) => p.name === target.name) : null;
      if (target.kind === "plan" ? !plan || plan.name === s.activePlan : !s.activePlan && s.profile.preset === target.name) return;
      if (target.kind === "preset" && !schema.presets.some((p) => p.name === target.name)) return;
      const before = { profile: s.profile, activePlan: s.activePlan };
      const label = target.kind === "plan" ? target.name : visiblePresets(schema.presets, store.get().presetNames).find((p) => p.name === target.name).shown;
      store.set({ profile: plan ? place(profileFromPlan(schema, plan)) : loadPreset(target.name), activePlan: plan ? plan.name : null, taskStatus: {}, planUndo: null });
      savePlanStore(store.get().plans, plan ? plan.name : null);
      persist();
      toast(`任务方案已切换为：${label}`, "neutral", { action: { label: "撤销", onclick: () => {
        if (store.get().run.active) return;
        store.set({ ...before, taskStatus: {}, planUndo: null }, "undo-replace");
        savePlanStore(store.get().plans, before.activePlan);
        persist();
      } } });
    },
    // the built-in 预设 as it would load now (placement and Grade consent applied), for 「与预设不同」
    presetProfile: (name) => {
      if (!presetCache.has(name)) presetCache.set(name, place(profileFromPreset(schema, name)));
      return presetCache.get(name);
    },
    deletePlan: (name) => {
      const s = store.get();
      const plan = s.plans.find((p) => p.name === name);
      if (!plan) return;
      flushPlan();
      const plans = removePlan(store.get().plans, name);
      const activePlan = s.activePlan === name ? null : s.activePlan;
      if (!savePlanStore(plans, activePlan)) { toast("方案删除失败，请重试", "danger"); return; }
      store.set({ plans, activePlan });
      toast(`已删除方案「${name}」`, "neutral", { action: { label: "撤销", onclick: () => {
        const now = store.get();
        const restored = [...now.plans.filter((p) => p.name !== name), plan].slice(0, 12);
        const restoredActive = s.activePlan === name ? name : now.activePlan;
        if (!savePlanStore(restored, restoredActive)) { toast("方案恢复失败，请重试", "danger"); return; }
        store.set({ plans: restored, activePlan: restoredActive });
      } } });
    },
    // a built-in 预设: rename = per-device display name, delete = hide on this device (日常 has neither delete nor hide)
    renamePreset: (name, rawName) => {
      const s = store.get();
      const result = renamePreset(s.presetNames, schema.presets, s.plans, name, rawName);
      if (result.error) return result;
      if (!savePlanStore(s.plans, s.activePlan, undefined, undefined, undefined, result.names)) return { error: "保存失败，请重试" };
      store.set({ presetNames: result.names });
      return result;
    },
    hidePreset: (name) => {
      const s = store.get();
      if (name === "daily" || s.hiddenPresets.includes(name) || !schema.presets.some((p) => p.name === name)) return;
      flushPlan();
      const hiddenPresets = [...s.hiddenPresets, name];
      if (!savePlanStore(store.get().plans, store.get().activePlan, undefined, undefined, undefined, undefined, hiddenPresets)) { toast("删除失败，请重试", "danger"); return; }
      store.set({ hiddenPresets });
      if (!store.get().activePlan && store.get().profile.preset === name) actions.selectPreset("daily");
      const label = s.presetNames[name] || schema.presets.find((p) => p.name === name).label.replace(/（.*?）/g, "");
      toast(`已删除预设「${label}」`, "neutral", { action: { label: "撤销", onclick: () => {
        const now = store.get();
        const back = now.hiddenPresets.filter((n) => n !== name);
        if (savePlanStore(now.plans, now.activePlan, undefined, undefined, undefined, undefined, back)) store.set({ hiddenPresets: back });
      } } });
    },
    // 恢复默认: drop this device's override of a built-in 预设 (撤销 puts it back)
    restorePresetDefault: async (name) => {
      const s = store.get();
      const edit = s.presetEdits[name];
      if (!edit || s.run.active) return;
      const label = visiblePresets(schema.presets, s.presetNames).find((p) => p.name === name)?.shown || name;
      if (!await openConfirm({ title: `恢复「${label}」的默认内容？`, lines: ["本机对这个预设的修改会被丢弃。"], confirmText: "恢复默认" })) return;
      flushPlan();
      const prior = store.get().presetEdits[name] || edit;
      const { [name]: _gone, ...rest } = store.get().presetEdits;
      if (!savePlanStore(store.get().plans, store.get().activePlan, undefined, undefined, undefined, undefined, undefined, rest)) { toast("恢复失败，请重试", "danger"); return; }
      const before = { profile: store.get().profile, activePlan: store.get().activePlan };
      store.set({ presetEdits: rest });
      if (!store.get().activePlan && store.get().profile.preset === name) { store.set({ profile: place(profileFromPreset(schema, name)), taskStatus: {}, planUndo: null }); persist(); }
      toast(`已恢复「${label}」的默认内容`, "neutral", { action: { label: "撤销", onclick: () => {
        if (store.get().run.active) return;
        const now = store.get();
        const back = { ...now.presetEdits, [name]: prior };
        if (!savePlanStore(now.plans, now.activePlan, undefined, undefined, undefined, undefined, undefined, back)) { toast("撤销失败，请重试", "danger"); return; }
        store.set({ presetEdits: back, ...(!now.activePlan && now.profile.preset === name ? { profile: before.profile, taskStatus: {} } : {}) }, "undo-replace");
        persist();
      } } });
    },
    restorePresets: () => {
      const s = store.get();
      if (!savePlanStore(s.plans, s.activePlan, undefined, undefined, undefined, undefined, [])) { toast("恢复失败，请重试", "danger"); return; }
      store.set({ hiddenPresets: [] });
      toast("已恢复预设");
    },
    openNewPlan: () => openPlanDialog(store.get(), { on: { create: (name, days) => actions.createPlan(name, days), restorePresets: () => actions.restorePresets() } }),
    openPlanEditor: (name) => openPlanDialog(store.get(), { plan: name, on: {
      rename: (from, to) => actions.renamePlan(from, to), day: (t, weekday, on) => actions.setPlanDay(t, weekday, on), remove: (n) => actions.deletePlan(n) } }),
    openPresetEditor: (name) => openPlanDialog(store.get(), { presetName: name, presetLabel: visiblePresets(schema.presets, store.get().presetNames).find((p) => p.name === name)?.shown,
      on: { day: (t, weekday, on) => actions.setPlanDay(t, weekday, on), renamePreset: (n, to) => actions.renamePreset(n, to), hidePreset: (n) => actions.hidePreset(n), restoreDefault: (n) => actions.restorePresetDefault(n) } }),
    importSettings: async ({ profile: imported, prefs: rawPrefs, plans: importedPlans }) => {
      if (store.get().run.active || !imported || !flushPlan()) return false;
      const { profile, prefs, plans, activePlan } = store.get();
      const mergedProfile = place({
        ...imported,
        daily_manual: profile.daily_manual,
      });
      const nextPrefs = {
        ...prefs,
        ...(rawPrefs && typeof rawPrefs === "object" ? rawPrefs : {}),
        notify: { ...prefs.notify, ...(rawPrefs?.notify || {}) },
        owned_cards: rawPrefs?.owned_cards ?? prefs.owned_cards,
      };
      if (Array.isArray(importedPlans) && !savePlanStore(importedPlans, null)) {
        toast("方案保存失败，请重试", "danger");
        return false;
      }
      applyAppearance(document.documentElement, nextPrefs);
      store.set({
        profile: { ...mergedProfile, prefs: nextPrefs },
        prefs: nextPrefs,
        ...(Array.isArray(importedPlans) ? { plans: importedPlans, activePlan: null } : {}),
      });
      if (!await persist()) {
        // Restore only the import that failed, never a newer edit.
        if (store.get().prefs === nextPrefs && store.get().profile.tasks === mergedProfile.tasks) {
          if (Array.isArray(importedPlans) && !savePlanStore(plans, activePlan)) {
            toast("原方案未能恢复，请检查本机存储", "danger");
          }
          applyAppearance(document.documentElement, prefs);
          store.set({ profile, prefs, plans, activePlan });
        }
        return false;
      }
      toast("设置已导入", "success");
      return true;
    },
    retrySave: () => { persist(); },
    // a new game day ticks again what the auto-untick took (before the weekday plan is chosen)
    retickNewDay: () => {
      const s = store.get();
      if (s.run.active) return;
      const day = dayNow();
      const back = retickForDay(s.plans, s.profile, s.activePlan, ticks, day, consent);
      ticks = back.ticks;
      saveTicks(ticks);
      if (!back.changed) return;
      flushPlan();
      store.set({ plans: back.plans, profile: back.profile });
      savePlanStore(back.plans, s.activePlan);
      commitProfile();
    },
    // tasks that succeeded today (runs not handled yet) are unticked in the current plan
    untickDoneToday: () => {
      const s = store.get();
      if (s.run.active) return;
      const result = untickDone(s.profile, dayRuns(s), dayNow(), ticks, s.activePlan);
      ticks = result.ticks;
      saveTicks(ticks);
      if (!result.changed) return;
      store.set({ profile: result.profile });
      commitProfile();
    },
    setEnabled: (name, enabled) => { forgetManual([name]); updateProfile((tasks) => { tasks.find((t) => t.name === name).enabled = enabled; }); },
    // 2026-10-14 user: 全选 / 全取消 of the shown 任务 rows (one profile change)
    setEnabledMany: (names, enabled) => { forgetManual(names); updateProfile((tasks) => { for (const t of tasks) if (names.includes(t.name)) t.enabled = enabled; }); },
    // 只勾选此项 (row menu) ticks one 任务 row and unticks the other shown rows
    setOnly: (name) => {
      const s = store.get();
      forgetManual(s.profile.tasks.map((t) => t.name));
      updateProfile((tasks) => { for (const t of tasks) if (t.name === name || taskShown(s, t.name)) t.enabled = t.name === name; });
    },
    setOption: (name, key, value) => updateProfile((tasks) => { tasks.find((t) => t.name === name).option[key] = value; }),
    setOptions: (name, changes) => updateProfile((tasks) => { Object.assign(tasks.find((t) => t.name === name).option, changes); }),
    moveTask: (from, to) => {
      const n = store.get().profile.tasks.length;
      if (to < 0 || to >= n || from === to) return;
      updateProfile((tasks) => { const [item] = tasks.splice(from, 1); tasks.splice(to, 0, item); });
    },
    // 方案 membership: one instance per task (run configs reject repeated names); removal is undoable in place.
    addTask: (name) => {
      const s = store.get();
      if (s.run.active || !taskInQueue(s, name)) return;  // W.I.N.G. / automatic reads are not 任务 rows
      const conflict = addConflicts(s, name).length > 0;  // e.g. Match / Grade share 参加权: join unchecked
      let profile = addTaskToPlan(schema, s.profile, name);
      if (profile === s.profile) return;
      if (conflict) profile = { ...profile, tasks: profile.tasks.map((t) => (t.name === name ? { ...t, enabled: false } : t)) };
      store.set({ profile, planUndo: null });
      commitProfile();
    },
    removeTask: (name) => {
      const s = store.get();
      if (s.run.active) return;
      const { profile, undo } = removeTaskFromPlan(s.profile, name);
      if (!undo) return;
      store.set({ profile, planUndo: undo, expanded: s.expanded.filter((n) => n !== name) });
      commitProfile();
    },
    undoRemove: () => {
      const s = store.get();
      if (s.run.active || !s.planUndo) return;
      store.set({ profile: restoreTaskToPlan(s.profile, s.planUndo), planUndo: null });
      commitProfile();
    },
    dismissUndo: () => store.set({ planUndo: null }),
    selectTask: (name) => store.set({ taskSelected: name }),
    toggleExpanded: (name) => {
      const list = store.get().expanded;
      store.set({ expanded: list.includes(name) ? list.filter((n) => n !== name) : [...list, name] });
    },
    takeOverWing: async (startedAt) => {
      try {
        await bridge.request("wing.memory.reset", { confirmed: true });
        actions.ackStatus(WING_TASK, startedAt);
      } catch (error) { toast(error.message, "bad"); }
    },
    dismissWingRun: (startedAt) => {
      const s = store.get(), today = loadAcks();
      const day = gameDay(s.now ? new Date(s.now) : new Date());
      const closed = attentionItems(s, day).filter((item) => item.key === `task:${WING_TASK}` || item.key === `run:${WING_TASK}`).map(noteKey);
      const notes = [...new Set([...(s.acks.day === today.day ? s.acks.notes || [] : []), ...closed])];
      const acks = { ...today, wingRun: startedAt || today.wingRun, s283Run: s.acks.s283Run ?? today.s283Run,
        tasks: s.acks.day === today.day ? s.acks.tasks : [], ledger: s.acks.ledger, notes };
      saveAcks(acks);
      store.set({ acks });
    },
    dismissS283Run: (startedAt) => {
      const s = store.get(), today = loadAcks();
      const day = gameDay(s.now ? new Date(s.now) : new Date());
      const closed = attentionItems(s, day).filter((item) => item.key === "task:Stage283Auto" || item.key === "run:Stage283Auto").map(noteKey);
      const notes = [...new Set([...(s.acks.day === today.day ? s.acks.notes || [] : []), ...closed])];
      const acks = { ...today, wingRun: s.acks.wingRun ?? today.wingRun, s283Run: startedAt || today.s283Run,
        tasks: s.acks.day === today.day ? s.acks.tasks : [], ledger: s.acks.ledger, notes };
      saveAcks(acks);
      store.set({ acks });
    },
    ackStatus: (name, wingRun) => {
      const s = store.get();
      const statuses = { ...s.taskStatus };
      delete statuses[name];
      // Also hide the same task's reminder from today's run history (主页 / 任务), kept after a restart.
      const today = loadAcks();
      if (name === WING_TASK && wingRun) today.wingRun = wingRun;
      const acks = { ...today, wingRun: (name === WING_TASK && wingRun) ? wingRun : (s.acks.wingRun ?? today.wingRun),
        s283Run: s.acks.s283Run ?? today.s283Run,
        tasks: [...new Set([...(s.acks.day === today.day ? s.acks.tasks : []), name])], ledger: s.acks.ledger,
        notes: s.acks.day === today.day ? s.acks.notes || [] : [] };
      saveAcks(acks);
      store.set({ taskStatus: statuses, acks });
      toast("已核对");
    },
    // × on a 待处理 line: hidden for today while its text stays the same; nothing is retried.
    // One ✕ closes a whole 提醒 card; each line returns only when its text changes or the next game day.
    closeNotes: (items) => {
      const s = store.get(), before = s.acks, today = loadAcks(), same = before.day === today.day;
      const tasks = items.map((item) => item.ack || (item.key.startsWith("task:") ? item.key.slice(5) : null)).filter(Boolean);
      const acks = { ...today, ledger: before.ledger, tasks: [...new Set([...(same ? before.tasks : []), ...tasks])],
        notes: [...new Set([...(same ? before.notes || [] : []), ...items.map(noteKey)])] };
      saveAcks(acks);
      store.set({ acks });
      toast(`已关闭 ${items.length} 条提醒`, "neutral", { action: { label: "撤销", onclick: () => { saveAcks(before); store.set({ acks: before }); } } });
    },
    ackLedger: (key) => {
      const s = store.get();
      const live = new Set((s.ledger || []).map((l) => `${l.ts || ""}|${l.task || ""}`));
      const acks = { ...s.acks, ledger: [...new Set([...s.acks.ledger.filter((k) => live.has(k)), key])] };
      saveAcks(acks);
      store.set({ acks });
      toast("已核对");
    },
    // 全部已核对 (资源 → 消耗待核对): every listed record, the same mark as the per-row 已核对
    ackLedgerMany: (keys) => {
      const s = store.get();
      const live = new Set((s.ledger || []).map((l) => `${l.ts || ""}|${l.task || ""}`));
      const acks = { ...s.acks, ledger: [...new Set([...s.acks.ledger.filter((k) => live.has(k)), ...keys])] };
      saveAcks(acks);
      store.set({ acks });
      toast("已核对");
    },
    // A task's settings: picked in the wide list, expanded in one column (主页 「去任务」, 「去修改」, the row menu).
    openTask: (name) => {
      const s = store.get();
      store.set({ activeTab: "tasks", taskSelected: name, expanded: s.expanded.includes(name) ? s.expanded : [...s.expanded, name] });
    },
    // Offline replay is a developer option; the main UI only starts / stops.
    setRunMode: (mode) => { if (["supervised_daily", "read_only", "offline_replay"].includes(mode)) store.set({ runMode: mode }); },
    setLogFilter: (patch) => store.set({ logFilter: { ...store.get().logFilter, ...patch } }),
    // 日志 (log-panel.js): opened from a task it shows that task's lines; the page underneath stays.
    setLogView: (view) => store.set({ logView: view === "history" ? "history" : "logs" }),
    openLogs: (task = "") => showLogs(store, { logView: "logs", logFilter: { level: "", task: typeof task === "string" ? task : "", text: "" } }),
    openHistory: () => showLogs(store, { logView: "history" }),
    closeLogs: () => {
      if (store.get().wide === "aside") { saveLocal(LOG_DOCK_KEY, false); store.set({ logDocked: false, logSeenTs: Date.now() }); }
      else store.set({ logDrawer: false, logSeenTs: Date.now() });
      focusAfterRender("header-log");
    },
    setDailyManual: (day, key, value) => {
      const manual = { ...store.get().dailyManual };
      manual[day] = { ...(manual[day] || {}), [key]: value };
      store.set({ dailyManual: manual });
      persist();
    },
    setPref: (key, value) => {
      const next = { ...store.get().prefs, [key]: value };
      applyPrefs(next);
      const patch = { prefs: next };
      if (key === "developer" && !value) patch.runMode = "supervised_daily";
      store.set(patch);
      return persist();
    },
    /** 主页「再次运行」: pick tasks and run them now, also ones that are done today. */
    openRerun: () => { if (!store.get().run.active) openRerun(store.get(), (names) => actions.startAll(names)); },
    /** 开始: the ticked tasks, in list order (`only`: one row of the list, or the names of 「再次运行」). */
    startAll: async (only = null) => {
      const current = store.get(), devRun = devRunMode(current) !== null;
      const picked = Array.isArray(only);
      const s = only ? withNames(current, picked ? only : [only]) : current, names = tickedNames(s);
      if (devRun && (picked || isOwnRun(only))) return;
      if (devRun || (!picked && !names.some(isOwnRun))) return actions.startRun(only);
      const wrong = startBlockers(s)[0];
      if (wrong && picked) toast(`无法开始：${taskName(s, wrong.name)}：${wrong.errors[0]}`, "danger");
      if (current.run.active || current.runQueue || wrong) return;
      const blocked = bridge.kind === "mock" ? [] : liveProblems(s, { start: true });
      if (blocked.length) { toast(`无法开始：${blocked[0]}`, "danger"); return; }
      const notice = startNotice(s, dayNow(), names.filter((name) => !isOwnRun(name)), { done: false });   // asked once, before the first run
      if (notice.lines.length && !await openConfirm({ title: notice.title, lines: notice.lines, confirmText: "继续运行" })) return;
      const end = await runChain({ names });
      if (end.outcome === "refused" && end.reason) toast(`无法开始：${end.reason}`, "danger");
      else if (end.rest) notify("failed", `${end.at}未完成，${end.rest}没有运行`, "warning");
    },
    openProduceSettings: (kind) => {
      if (kind !== "stage283" && !store.get().run.active) {
        const now = store.get().profile.tasks.find((t) => t.name === WING_TASK)?.option?.[SCENARIO_OPTION];
        if (now !== SCENARIO_CASES[kind]) actions.setOption(WING_TASK, SCENARIO_OPTION, SCENARIO_CASES[kind]);
      }
      actions.setProduceView(kind === "stage283" ? S283_VIEW : null);
      actions.setTab("produce");
    },
    openSchedule: () => {
      actions.setTab("tasks");
      queueMicrotask(() => requestAnimationFrame(() => document.querySelector('[data-schedule="section"]')?.scrollIntoView({ block: "start", behavior: "smooth" })));
    },
    /** 跳过这次 (at = that start) / 恢复 (null). */
    setNotify: (key, value) => actions.setPref("notify", { ...store.get().prefs.notify, [key]: value }),
    setLayout: (mode) => { saveLayout(mode); store.set({ layoutMode: mode }); relayout?.(); },
    // `scheduled` (runChain): "startup", "list" / "daily" (定时) with `names`, or a Produce row { kind, runs }. The same start
    // without a dialog; returns why it did not start, or null once it runs.
    startRun: async (onlyTask = null, { scheduled = false, names = null, reads = true } = {}) => {
      if (!scheduled && isOwnRun(onlyTask)) return actions.startAll(onlyTask);
      const current = store.get();
      if (!scheduled && onlyTask === WING_TASK && current.produceView === S283_VIEW) return;
      // 2026-10-13: W.I.N.G. starts only from 「Produce」 (startRun(WING_TASK)); the daily 开始 runs the 任务 rows
      // (dailyRunState: hidden developer tasks and other tabs' tasks never run, the automatic MissionStatus read joins).
      const s = scheduled === "startup" ? startupState(current) : scheduled ? (onlyTask ? ownRunState(current, scheduled) : scheduled === "list" ? dailyRunState(withNames(current, names), { reads }) : scheduledState(withNames(current, names), { reads })) : onlyTask ? singleTaskState(current, onlyTask) : dailyRunState(current);
      if (!s) return scheduled ? "没有可运行的任务" : undefined;
      if (s.run.active) return scheduled ? "任务运行中" : undefined;
      const wingRun = onlyTask === WING_TASK;
      if ((wingRun ? wingBlockers(s) : startBlockers(s)).length) return scheduled ? "有设置待修改" : undefined;  // e.g. a team that repeats an idol; the button is disabled too
      const profile = s.profile;
      const devRun = scheduled ? null : devRunMode(s);
      const wing = wingRun && wingOnly(s) && !devRun;
      const mode = wing ? "supervised_wing" : devRun || "supervised_daily";
      // 2026-12-03 (user): no same-day prompt; a task done today is unticked by itself (applyDayTicks) and a ticked one runs.
      const config = profileToRunConfig(schema, profile);
      const request = { mode, config, spend_flags: profileSpendFlags(schema, profile) };
      // The 开始 buttons are disabled while the host cannot operate the game (liveStartProblems); a stale click still
      // stops here before anything is saved or sent (the host re-checks everything).
      const blocked = bridge.kind === "mock" || devRun ? [] : liveProblems(s, { start: true });
      if (blocked.length) { if (scheduled) return blocked[0]; toast(`无法开始：${blocked[0]}`, "danger"); return; }
      if (mode === "offline_replay") request.frames_id = "demo-frames";
      // No confirmation dialog: W.I.N.G.'s saved 「没有进行中就开新局」 switch is its stamina consent, and
      // each daily task shows its 「消耗：…」 in its settings, so pressing 开始 is the consent.
      // The host still requires confirmed:true and re-derives every spend from the saved profile.
      if (wing || mode === "supervised_daily") request.confirmed = true;
      // An uncertain result or an open ledger entry only warns (each task re-reads the game screen).
      const notice = devRun || scheduled ? { lines: [] } : startNotice(s, gameDay(s.now ? new Date(s.now) : new Date()),
        wingRun ? [WING_TASK] : config.tasks.filter((t) => t.enabled && taskInQueue(s, t.name)).map((t) => t.name),
        { done: false });
      if (notice.lines.length && !await openConfirm({ title: notice.title, lines: notice.lines, confirmText: "继续运行" })) return;
      try {
        // 带书「按目标自动」: rank the library for the Target now, so the run uses today's books
        const runs = autoRuns(config);
        if (runs.length) {
          const queues = await autoBookPrefs(store.get(), runs);
          store.set({ prefs: { ...store.get().prefs, ...queues } }, "status-tick");
        }
        // First use and migrated profiles can exist only in the page. Save the full plan (not this run's temporary
        // selection) before the host re-derives spending from it; do not start if saving failed.
        if (!await persist()) return scheduled ? "设置没有保存" : undefined;
        if (!scheduled && wingRun && store.get().produceView === S283_VIEW) return;
        const { run_id: runId } = await bridge.request("run.start", request);
        const names = config.tasks.filter((t) => t.enabled).map((t) => t.name);
        const statuses = { ...s.taskStatus };
        names.forEach((n) => { statuses[n] = { status: "pending", reason: null }; });
        const acks = { ...s.acks, tasks: (s.acks?.tasks || []).filter((n) => !names.includes(n)) };  // a new result needs a new 已核对
        saveAcks(acks);
        // the 「运行中」 view takes over at once; the first run_live of this run then only records its id.
        store.set({ run: { active: true, id: runId, mode, tasks: names, startedAt: new Date().toISOString() }, taskStatus: statuses, acks,
          activeTab: "live", logDrawer: false, liveTakeover: "pending" });
        if (wing) {
          const message = haloStartNotice(s, profile.tasks.find((task) => task.name === WING_TASK));
          if (message) toast(message);
        }
        return null;
      } catch (error) {
        if (scheduled) return error.message || "启动失败";
        toast(`无法开始：${error.message}`, "danger");
      }
    },
    startWing: async () => {
      if (store.get().produceView === S283_VIEW) return;
      // 2026-11-23 (user): without the card details 开始 asks first; 「下载完后自动开始」 starts once they are complete
      const st = cardDetailsStatus(store.get().host);
      if (st.ready || !store.get().host?.card_library?.supported) return actions.startRun(WING_TASK);
      const ok = await openConfirm({ title: "开始 Produce？",
        lines: ["Produce 需要卡牌数据（技能、属性）。", st.busy && st.total ? `下载中 ${st.updated}/${st.total}，约 ${st.minutes} 分钟。` : `尚未下载，约 ${st.minutes} 分钟。`],
        confirmText: "下载后自动开始" });
      if (!ok || store.get().produceView === S283_VIEW) return;
      store.set({ wingAfterLibrary: true });
      if (!st.busy) await actions.cardLibraryUpdate();
    },
    devActionTable: async () => {
      try {
        await bridge.request("dev.action_table", { op: "reload" });
        toast("动作表已重新载入");
      } catch (error) { toast(`重新载入动作表：${error.message}`, "danger"); }
    },
    // 设置 → 静音游戏: availability is reported by status.update.game_data; clearing is a separate capability.
    gameMute: async (muted) => {
      try {
        await bridge.request("game.audio.set", { muted: Boolean(muted) });
        toast(muted ? "游戏已静音" : "游戏声音已打开");
      } catch (error) { toast(`静音游戏：${error.message}`, "danger"); }
    },
    // 设置 → 外观 → 面板位置 (2026-10-16; 独立窗口): host window preference; the host re-lays out and reports status.update.window_layout.
    windowLayout: async (side) => {
      const target = panelSide(side);
      try {
        await bridge.request("window.layout", { panel_side: target });
        saveDockSide(target);   // remembers right / left for 「放回游戏窗口」
      } catch (error) { toast(`面板位置：${error.message}`, "danger"); }
    },
    // header button: split the panel into its own window, or put it back where it was docked.
    togglePanelWindow: () => {
      const current = windowLayout(store.get().host).side;
      saveDockSide(current);
      return actions.windowLayout(current === "detached" ? loadDockSide() : "detached");
    },
    // U05: 「按当前 P 重新生成」 — the host reruns the offline recommender for this P card and stat; resolves
    // true once status.update.team_propose reports this run finished (the caller then reloads the proposal file).
    // lock / exclude (recommender v2): sent only when the protocol (host) declares them; `teamConstraints` is the feature flag.
    teamConstraints: Boolean(protocol.commands?.["team.propose"]?.params?.properties?.lock),
    teamPropose: async ({ pCard, primary, lock, exclude }) => {
      const before = store.get().host?.team_propose?.generation ?? 0;
      const marks = actions.teamConstraints && (lock?.length || exclude?.length) ? { lock: lock || [], exclude: exclude || [] } : {};
      // the host's recommender reads the owned cards and the 目标 from the saved profile
      await Promise.resolve();
      if (!await lastProfileSave && !await persist()) return false;
      try { await bridge.request("team.propose", { p_card: pCard, primary, ...marks }); }
      catch (error) { toast(`重新推荐：${error.message}`, "danger"); return false; }
      toast("正在推荐编队…");
      for (let i = 0; i < 320; i += 1) {   // host timeout 300 s (推荐编队 compares up to 8 P cards)
        await new Promise((resolve) => setTimeout(resolve, 1000));
        const tp = store.get().host?.team_propose;
        if (!tp || (tp.generation ?? 0) <= before || tp.state === "running") continue;
        if (tp.state === "done") { toast("推荐已更新"); return true; }
        toast(tp.error === "lock_ur_conflict" ? "最多锁定 1 张 UR 支援卡" : `重新推荐失败（${tp.error || "未知原因"}）`, "danger");
        return false;
      }
      toast("重新推荐超时", "danger");
      return false;
    },
    // 设置 → 窗口: 后台运行 (host setting, default off; minimize hides to the tray and keeps running) / 现在隐藏.
    windowBackground: async (enabled) => {
      try {
        await bridge.request("window.background", { op: "set", enabled: Boolean(enabled) });
        toast(enabled ? "后台运行已开启" : "后台运行已关闭");
      } catch (error) { toast(`后台运行：${error.message}`, "danger"); }
    },
    windowBackgroundOpts: async ({ startHidden, afterRun } = {}) => {
      try {
        const params = { op: "set" };
        if (typeof startHidden === "boolean") params.start_hidden = startHidden;
        if (["none", "exit", "sleep"].includes(afterRun)) params.after_run = afterRun;
        await bridge.request("window.background", params);
        if (typeof startHidden === "boolean") toast(startHidden ? "下次启动将隐藏到托盘" : "已取消启动隐藏");
        if (afterRun) toast(afterRun === "none" ? "运行结束后不自动操作" : afterRun === "exit" ? "本次运行结束后将退出程序" : "本次运行结束后将系统睡眠");
      } catch (error) { toast(`窗口设置：${error.message}`, "danger"); }
    },
    windowHide: async () => {
      try { await bridge.request("window.background", { op: "hide" }); }
      catch (error) { toast(`隐藏窗口：${error.message}`, "danger"); }
    },
    // 设置 → 关于 / 问题反馈 / 更新 / 通知测试 / 快捷键: the host owns every path, URL and file list.
    supportInfo: async () => {
      try { store.set({ supportInfo: await bridge.request("app.support", { op: "info" }) }, "support-info"); }
      catch { store.set({ supportInfo: { unavailable: true } }, "support-info"); }
    },
    support: async (op, extra = {}) => {
      try {
        const result = await bridge.request("app.support", { op, ...extra }, 30000);
        if (op === "issue_report") toast("问题包已生成，已在文件夹中选中", "success");
        else if (op === "export_settings") toast("设置已保存到备份目录", "success");
        else if (op === "notify_test") toast("已发送测试通知");
        else if (op === "update_check") toast("正在检查更新…");
        else if (op === "update_download") toast("正在下载更新…");
        else if (op === "hotkey") toast(result.hotkey?.enabled ? (result.hotkey.registered ? "紧急停止快捷键已开启" : "快捷键被其他程序占用，未能开启") : "紧急停止快捷键已关闭",
          result.hotkey?.enabled && !result.hotkey.registered ? "warning" : undefined);
        return result;
      } catch (error) { toast(error.message, "danger"); return null; }
    },
    gameClearCache: async () => {
      try {
        await bridge.request("game.data.clear", { kind: "cache" });
        toast("正在清理游戏缓存…");
      } catch (error) { toast(`清理游戏缓存：${error.message}`, "danger"); }
    },
    gameClearLogin: async () => {
      try {
        // The panel has already shown its own confirmation (openLoginClearConfirm); the host re-checks `confirmed`.
        await bridge.request("game.data.clear", { kind: "login", confirmed: true }, 60000);
        toast("正在清除登录信息…");
      } catch (error) { toast(`清除登录信息：${error.message}`, "danger"); }
    },
    // 设置 → 存储: sizes (host caches 5 min; asked at most once a minute unless 重新计算), 清理 one category (the panel has already shown
    // its own confirmation; the host re-checks confirmed and what may be deleted), 自动清理 switch + retention days.
    storageStatus: async (refresh = false) => {
      const now = Date.now();
      if (!refresh && now - storageAskedAt < 60000) return;
      storageAskedAt = now;
      try { await bridge.request("storage.status", refresh ? { refresh: true } : {}); }
      catch (error) { if (refresh) toast(`存储：${error.message}`, "danger"); }
    },
    storageClean: async (category) => {
      try {
        await bridge.request("storage.clean", { category, confirmed: true });
        toast("正在清理…");
      } catch (error) { toast(`清理：${error.message}`, "danger"); }
    },
    knowhowReset: async () => {
      try {
        const { backed_up } = await bridge.request("knowhow.scan.reset", { confirmed: true });
        toast(backed_up ? "书库扫描数据已清空并备份" : "书库已清空", "success");
        actions.storageStatus(true);
      } catch (error) { toast(error.message, "danger"); }
    },
    cardReset: async () => {
      try {
        const { backed_up } = await bridge.request("cards.scan.reset", { confirmed: true });
        clearCardScanLocalState();
        clearOwnedCardsLocal();
        saveOwnedCards(store.get(), actions, { p: [], s: [], details: {} });
        await refreshHoldings(store.get(), actions, () => store.set({}, "scan")).catch(() => {});
        toast(backed_up ? "持有卡数据已清空并备份" : "持有卡数据已清空", "success");
        actions.storageStatus(true);
      } catch (error) { toast(error.message, "danger"); }
    },
    storageAuto: async (enabled, days) => {
      try {
        await bridge.request("storage.auto", { enabled: Boolean(enabled), days });
        toast(enabled ? "自动清理已开启" : "自动清理已关闭");
      } catch (error) { toast(`自动清理：${error.message}`, "danger"); }
    },
    // 资源 → 扫描持有卡: the host launches the supervised scan (the panel has already shown its own confirmation).
    cardScanStart: async (options = null) => {
      try {
        const params = { confirmed: true };
        if (options && typeof options === "object") {
          if (Array.isArray(options.tabs)) params.tabs = options.tabs;
          if (Array.isArray(options.categories)) params.categories = options.categories;
          if (typeof options.stop_below_ssr === "boolean") params.stop_below_ssr = options.stop_below_ssr;
          if (typeof options.resume === "boolean") params.resume = options.resume;
        }
        await bridge.request("cards.scan.start", params);
        toast("扫描持有卡已开始：请勿触碰游戏画面", "warning");
      } catch (error) { toast(error.message, "danger"); }
    },
    cardLibraryUpdate: async () => {
      try { await bridge.request("cards.library.update", {}); }
      catch (error) { toast(`更新卡牌数据：${error.message}`, "danger"); }
    },
    cardLibraryPause: async () => {
      try { await bridge.request("cards.library.pause", {}); }
      catch (error) { toast(`暂停：${error.message}`, "danger"); }
    },
    cardLibraryResume: async () => {
      try { await bridge.request("cards.library.resume", {}); }
      catch (error) { toast(`继续下载：${error.message}`, "danger"); }
    },
    cardLibraryStop: async () => {
      try { await bridge.request("cards.library.stop", {}); }
      catch (error) { toast(`停止更新：${error.message}`, "danger"); }
    },
    // ノウハウ → 扫描ノウハウ: the host launches the supervised KnowhowScan (mode chosen in the panel's own confirmation).
    knowhowScanStart: async (mode, count = 0) => {
      // 2026-11-27: 校准 left the UI (the scan measures each scroll itself); the host keeps it for development runs.
      const params = mode === "newest" ? { confirmed: true, mode, count: Number.isInteger(count) ? count : 0 } : { confirmed: true, mode: "scan" };
      try {
        await bridge.request("knowhow.scan.start", params);
        toast(mode === "newest" ? "补读新书已开始：请勿触碰游戏画面" : "扫描ノウハウ已开始：请勿触碰游戏画面", "warning");
      } catch (error) { toast(error.message, "danger"); }
    },
    // 自动卖书 turned on / strategy changed (task-panel): when the local library is not current, suggest reading it and go
    // to the ノウハウ page's own 读取书库 confirmation (补读新书 when only new books are missing and the host has it).
    knowhowSellCheck: async () => {
      const state = store.get();
      const data = await loadKnowhowData({ demo: state.bridgeKind === "mock" });
      const sync = librarySync(data.books, data.scan, data.pending.length);
      const newest = Array.isArray(state.host?.knowhow_scan?.modes) && state.host.knowhow_scan.modes.includes("newest");
      openLibrarySyncPrompt(sync, { newest, onRead: (mode, count) => {
        actions.setTab("knowhow");
        if (!knowhowScanGate(store.get().policy, store.get().host).ready) return;   // the page's button shows why
        openKnowhowScanConfirm({ mode, count, pendingResume: store.get().host?.knowhow_scan?.pending_resume || null, onConfirm: (chosen) => actions.knowhowScanStart(chosen, chosen === "newest" ? count : 0) });
      } });
    },
    knowhowScanStop: async () => {
      try {
        await bridge.request("knowhow.scan.stop", {});
        toast("正在停止扫描，已读书库资料会保留");
      } catch (error) { toast(`停止请求失败：${error.message}`, "danger"); }
    },
    cardScanStop: async () => {
      try {
        await bridge.request("cards.scan.stop", {});
        toast("正在停止扫描，回到首页后结束");
      } catch (error) { toast(`停止请求失败：${error.message}`, "danger"); }
    },
    stopRun: async (kind) => {
      chainStop = true;   // nothing further of the list starts
      if (!store.get().run.active && store.get().runQueue) { store.set({ runQueue: null }); toast("已停止"); return; }
      try {
        const { accepted } = await bridge.request("run.stop", { kind, run_id: store.get().run.id || undefined });
        if (!accepted) { toast("当前没有运行中的任务"); return; }
        const run = store.get().run;
        if (run.active) {
          store.set({ run: { ...run, stopping: true } });  // the button shows 「停止中…」 until run.update finished
        }
        toast(kind === "emergency" ? "已发送停止请求" : "当前步骤结束后停止");
      } catch (error) {
        toast(`停止请求失败：${error.message}`, "danger");
      }
    },
  };

  const notify = (key, message, tone) => {
    if (store.get().prefs.notify?.[key] !== false) toast(message, tone);
  };
  let notifiedRunId = null;
  const notifiedRunTasks = new Set();

  bridge.addEventListener("log.append", (event) => store.set({ logs: [...store.get().logs, event.detail].slice(-5000) }, "log"));
  // U3: engine readings and recent run records (host mode). Tiles are derived only from observed readings.
  // ANN-17: run readings merged with the persisted passive readings (ui/game-assets/passive-readings.js, newest wins).
  const tilesFor = (runReadings) => {
    const passive = passiveReadingTiles();
    return passive.length ? mergeTiles(readingTiles(runReadings, []), passive) : readingTiles(runReadings, demo.readings);
  };
  // 2026-10-12: one toast per game day when the Home ガシャ 「無料」 tag was read (display only; the tool never draws).
  let gachaToastDay = null;
  const gachaToast = () => {
    const reminder = gachaReminder(passiveGachaHint(), new Date());
    if (!reminder || gachaToastDay === gameDay()) return;
    gachaToastDay = gameDay();
    notify("free_draw", `免费ガシャ「${reminder.tag}」`, "accent");
  };
  // 2026-12-03 (user): a running event seen on the Home banner shows as a 待处理 line on 主页 (home-panel.js), not as a toast.
  const refreshPassive = () => loadPassiveReadings({ force: true })
    .then(() => { store.set({ readings: tilesFor(store.get().runReadings) }, "readings"); gachaToast(); }).catch(() => {});
  bridge.addEventListener("readings.update", (event) => {
    const runReadings = [...store.get().runReadings, event.detail].slice(-500);
    store.set({ runReadings, readings: tilesFor(runReadings) }, "readings");
  });
  // 主页「本周」: who was produced this week (the host keeps only the newest runs)
  const recordProduced = (key, payload) => {
    const summary = payload?.summary || {}, idol = (summary.knowhow_books || []).find((b) => b?.idol)?.idol || null;
    saveWeekLog(addProduced(loadWeekLog(), { key, idol, rank: summary.rank || null }));
  };
  bridge.addEventListener("run.history", (event) => {
    const runs = Array.isArray(event.detail.runs) ? event.detail.runs : [];
    const runReadings = runs.slice().reverse().flatMap((r) => (Array.isArray(r.readings) ? r.readings : [])).slice(-500);
    store.set({ runs, runReadings, readings: tilesFor(runReadings) }, "history");
    actions.untickDoneToday();
  });
  const startupPromptKey = "sc-ui-startup-prompt";
  let startupPromptSeen = loadLocal(startupPromptKey);
  let firstStatus = true;
  bridge.addEventListener("status.update", (event) => {
    const prev = store.get().host;
    const { engine_run: engineRun, ...detail } = event.detail;
    const host = { ...prev, ...detail };
    // The first status after loading: a run that is still going (the panel page crashed and came back) is taken up again.
    const restored = firstStatus && !store.get().run.active ? restoredRun(engineRun) : null;
    firstStatus = false;
    if (restored) store.set({ run: restored.run, taskStatus: { ...store.get().taskStatus, ...restored.taskStatus }, activeTab: "live", liveTakeover: "pending" });
    const change = hostChange(prev, host);
    if (change === "same") return;
    if (prev?.game_assets?.modules?.["knowhow.js"] !== host.game_assets?.modules?.["knowhow.js"]) invalidateKnowhowData();
    store.set({ host }, change === "tick" ? "status-tick" : "status");
    const channel = store.get().prefs.update_channel === "beta" ? "beta" : "stable";
    const prompt = startupNotice(host, channel, startupPromptSeen);
    if (prompt) {
      startupPromptSeen = prompt.seen;
      saveLocal(startupPromptKey, startupPromptSeen);
      const cards = prompt.target === "cards";
      // 新手指引 has its own card data step: no second notice behind it
      if (!(cards && (guideOpen() || (bridge.kind !== "mock" && !guideSeen())))) toast(prompt.messages.join("，"), "warning", { dismissible: true,
        action: {
          label: prompt.target === "update" ? "查看更新" : "查看",
          onclick: () => cards ? actions.openUpdateSection("resources", "res-card-library")
                               : actions.openUpdateSection("settings", "settings-about"),
        } });
    }
    // v0.2 283 takeover: while the worker sees 283 Stage the 「283」 tab shows and opens once per visit
    // (not over a live Maa run); when 283 Stage ends the tab goes and the panel returns to the tab it left.
    const s283 = s283Takeover(store.get(), stage283Model(host));
    if (s283) store.set(s283);
    // auto-takeover: a new live run (also one started outside the panel, e.g. a supervised W.I.N.G. segment) opens
    // 「运行中」 once; the user may switch tabs afterwards and is not pulled back for the same run.
    const model = liveModel(store.get());
    const seen = store.get().liveTakeover;
    if (liveRunning(model) && model.runId && seen !== model.runId) {
      store.set(seen === "pending" ? { liveTakeover: model.runId } : { liveTakeover: model.runId, activeTab: "live" });
    }
    // A scan the host finished since this page last looked: re-read the import files once (the baseline is the first status
    // seen, so reopening the page never replays an old result). Imported results follow the normal auto-accept flow.
    const before = prev?.card_scan?.finished_seq;
    const after = host.card_scan?.finished_seq;
    if (Number.isInteger(before) && Number.isInteger(after) && after > before) {
      const scan = host.card_scan;
      if (scan.outcome === "scanned" && scan.imported === true) {
        refreshHoldings(store.get(), actions, () => store.set({}, "scan")).catch(() => {});
        notify("all_done", "扫描持有卡完成，正在读入结果", "success");
      } else {
        notify("failed", `扫描持有卡未完成：${reasonText(scan.reason) || "原因未知"}`, "warning");
      }
    }
    const libraryBefore = prev?.card_library?.finished_seq;
    const libraryAfter = host.card_library?.finished_seq;
    if (Number.isInteger(libraryBefore) && Number.isInteger(libraryAfter) && libraryAfter > libraryBefore) {
      // Import the newly published public list once; keep all personal selections in the profile.
      if (host.card_library.state !== "done" || !host.card_library.last?.images_reused) {
        loadGameAssets({ force: true }).then(() => store.set({}, "card-library")).catch(() => {});
      }
      if (store.get().wingAfterLibrary) {
        store.set({ wingAfterLibrary: false });
        if (cardDetailsStatus(host).ready) actions.startRun(WING_TASK);
        else notify("failed", "卡牌数据没有下载完，Produce 未开始", "warning");
      }
    } else if ((prev?.card_library?.phase === "icons" && host.card_library?.phase !== "icons")
      || (prev?.card_library?.icons_ready === false && host.card_library?.icons_ready === true)) {
      // 2026-11-23: images come first and are published before the card details; show them right away
      loadGameAssets({ force: true }).then(() => store.set({}, "card-library")).catch(() => {});
    }
    // Modules the host copied after a write outside its own flows (2026-10-24: command-line ノウハウ scan segments):
    // re-read each once. knowhow.js follows knowhowReloadKey; the first status seen is the baseline.
    const assetsBefore = prev?.game_assets?.modules;
    const assetsAfter = host.game_assets?.modules;
    if (assetsBefore && assetsAfter && bridge.kind !== "mock") {
      const changed = new Set(Object.keys(assetsAfter).filter((name) => assetsAfter[name] !== assetsBefore[name]));
      if (["owned-levels.js", "inventory-scan.js", "item-scan.js"].some((name) => changed.has(name))) {
        refreshHoldings(store.get(), actions, () => store.set({}, "scan")).catch(() => {});
      }
      if (changed.has("passive-readings.js")) refreshPassive();
      if (changed.has("team-snapshot.js")) loadTeamSnapshot({ force: true }).then(() => store.set({}, "snapshot")).catch(() => {});
      if (changed.has("team-proposal.js")) loadTeamProposal(Date.now()).then(() => store.set({}, "proposal")).catch(() => {});
    }
  });
  bridge.addEventListener("run.update", (event) => {
    const data = event.detail;
    const s = store.get();
    if (s.run.id && data.run_id !== s.run.id) return;
    const statuses = { ...s.taskStatus };
    if (data.task && data.status) {
      statuses[data.task] = { status: data.status, reason: data.reason || null };
      if (data.run_id !== notifiedRunId) {
        notifiedRunId = data.run_id;
        notifiedRunTasks.clear();
      }
      const onceKey = `${data.task}:${data.status}`;
      if (!notifiedRunTasks.has(onceKey)) {
        notifiedRunTasks.add(onceKey);
        const label = taskName(s, data.task);
        if (data.status === "uncertain") notify("uncertain", `${label}：结果不确定，请在游戏中核对`, "uncertain");
        if (data.status === "takeover") notify("takeover", `${label}：需在游戏里接手`, "accent");
        if (data.status === "failed") notify("failed", `${label}失败，详情见「日志」`, "danger");
        if (data.status === "guard_refused") notify("guard_refused", `${label}未执行：画面与任务不符`, "warning");
      }
    }
    if (data.state === "stopping") {
      if (s.run.active && !s.run.stopping) store.set({ run: { ...s.run, stopping: true } });
      for (const name of s.run.tasks) {
        const cur = statuses[name]?.status;
        if (cur === "running") statuses[name] = { status: data.status || "uncertain", reason: data.reason === "emergency" ? "已紧急停止，请在游戏中核对" : "已停止" };
        else if (!cur || cur === "pending") statuses[name] = { status: "skipped", reason: "未开始" };
      }
    }
    if (data.state === "finished") {
      const record = {
        id: s.run.id, started_at: s.run.startedAt, mode: s.run.mode, outcome: data.outcome || null, reason: data.reason || null,
        tasks: s.run.tasks.map((n) => ({ name: n, status: TERMINAL.has(statuses[n]?.status) ? statuses[n].status : "skipped", reason: statuses[n]?.reason || null })),
      };
      const backToSemi = s.run.mode === "supervised_stage283" && s.s283ReturnToSemi === true;
      store.set({
        taskStatus: statuses,
        run: { active: false, id: null, mode: null, tasks: [] },
        runs: [record, ...s.runs],
        s283ReturnToSemi: false,
        ...(backToSemi ? { activeTab: "s283", s283Active: true, s283Closed: false, s283Manual: true } : {}),
      });
      if (backToSemi) bridge.request("stage283.watch", { active: true }).catch(() => {});
      actions.untickDoneToday();
      // A supervised W.I.N.G. run may have saved a new 编队快照 (the host copied team-snapshot.js); re-read it.
      if (s.run.mode === "supervised_wing") loadTeamSnapshot({ force: true }).then(() => store.set({}, "snapshot"));
      // ANN-17: the host published this run's passive readings (资源 page).
      if (bridge.kind !== "mock") refreshPassive();
      // ANN-29: the real Produce end summary of this W.I.N.G. run (reward handover / finish), in the end-result dialog.
      if (s.run.mode === "supervised_wing") {
        loadEndResult(s.run.startedAt).then((result) => {
          if (result) recordProduced(s.run.id, result.payload);
          if (result) openProduceEnd({ result, wanted: store.get().prefs.knowhow_wanted, onLibrary: () => actions.setTab("knowhow") });
        }).catch(() => {});
      }
      // The host reports the outcome from run events + summary; never assume success from the process ending.
      const tone = { succeeded: "success", failed: "danger", uncertain: "uncertain", stopped: "warning", refused: "warning" }[data.outcome] || "success";
      if (data.outcome === "succeeded" && store.get().runQueue?.left) return;   // the next run of the same 开始 follows
      notify("all_done", data.reason ? `运行结束：${data.reason}` : "运行结束", tone);
      return;
    }
    store.set({ taskStatus: statuses });
  });

  applyPrefs(prefs);
  frameDialogs();
  wireIcons();
  // Popover-style <details> (实机未就绪 checklist) close on a click outside them or Esc, never on their own.
  document.addEventListener("pointerdown", (event) => {
    document.querySelectorAll("details.live-indicator[open]").forEach((el) => { if (!el.contains(event.target)) el.open = false; });
  }, true);
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    document.querySelectorAll("details.live-indicator[open]").forEach((el) => { el.open = false; });
    const s = store.get();
    if (s.wide !== "aside" && s.logDrawer && !event.defaultPrevented && !document.querySelector("dialog[open]")) actions.closeLogs();
  });
  const parts = buildLayout(layout);
  // 单栏 / 双栏 layout of the docked panel (the mock window keeps its fixed 400 px panel)
  relayout = layout === "panel"
    ? watchLayout(document.getElementById("app"), () => store.get().layoutMode, (tier) => { if (store.get().wide !== tier) store.set({ wide: tier }); })
    : null;
  let shownTab = null;
  // what the panels draw: the store, or for one step of 新手指引 the store with a sample run over it (never saved or sent)
  const drawn = () => (guideDemo ? demoRun(store.get()) : store.get());
  const render = () => {
    const view = captureView();
    let state = drawn();
    state = { ...state, liveTab: Boolean(liveModel(state)) };
    if (!guideDemo && !visibleTabs(state).some((t) => t.key === state.activeTab)) { store.state = { ...state, activeTab: "home" }; state = store.get(); }
    if (state.liveTab === undefined) state = { ...state, liveTab: Boolean(liveModel(state)) };
    // The docked panel starts below the window's resize edge: a header that much shorter stays level with the window buttons.
    document.getElementById("app").style.setProperty("--header-inset", `${windowLayout(state.host).inset}px`);
    parts.header.data = { state, actions };
    parts.rail.data = { state, actions, badges: visibleBadges(store, state) };
    guardedRender(parts.body, (container) => {
      const panel = document.createElement(PANEL_TAGS[state.activeTab]);
      // 2026-12-20 (user: 加入一些小 motion 但不影响性能): the page fades in once when the tab changes; background renders
      // rebuild the panel without the class, so status updates never replay it.
      if (shownTab !== null && shownTab !== state.activeTab) panel.classList.add("tab-enter");
      shownTab = state.activeTab;
      container.setAttribute("aria-labelledby", `tab-${state.activeTab}`);
      // small 「运行中」 banner on the other tabs; 主页 shows the run in its own card
      const banner = state.activeTab === "home" ? null : liveBanner(state, actions);
      if (banner) container.append(banner);
      container.append(panel);
      panel.data = { state, actions };
    });
    renderLogs(parts, state, actions);
    renderStatusBar(parts.statusbar, state);
    restoreView(view);
  };
  // Update changing counters without rebuilding the panel.
  const renderTick = () => {
    const view = captureView();
    const state = drawn();
    if (state.activeTab === "resources") updateCardScanProgress(parts.body, state.host?.card_scan);
    if (state.activeTab === "knowhow") updateKnowhowScanProgress(parts.body, state.host?.knowhow_scan);
    if (state.activeTab === "s283") {
      parts.body.querySelector("sc-s283-panel")?.tick(state, actions);
    }
    // run_live is a volatile field -- refresh the 「运行中」 view in place, or just the banner on other tabs.
    if (state.activeTab === "live") {
      if (!updateLiveTick(parts.body, state)) guardedRender(parts.body, (container) => {
        const panel = document.createElement(PANEL_TAGS.live);
        container.append(panel);
        panel.data = { state, actions };
      });
    } else {
      const old = parts.body.querySelector(":scope > .live-banner");
      const next = state.activeTab === "home" ? null : liveBanner(state, actions);
      if (state.activeTab === "home") updateHomeTick(parts.body, state);
      if (old && next) old.replaceWith(next);
      else if (old) old.remove();
      else if (next) parts.body.prepend(next);
    }
    if (state.activeTab === "settings" && devMode(state)) {
      guardedRender(parts.body, (container) => {
        const panel = document.createElement(PANEL_TAGS[state.activeTab]);
        container.append(panel);
        panel.data = { state, actions };
      });
    }
    renderStatusBar(parts.statusbar, state);
    restoreView(view);
  };
  // Host-driven changes wait while the user scrolls a panel (components/render-queue.js); the user's own render at once.
  const activity = scrollActivity();
  watchScrolling(document, activity);
  const enqueue = renderQueue({ render, renderTick, activity });
  store.addEventListener("change", (event) => enqueue(event.detail?.reason));
  // v0.2 283 Stage: tell the host when 「Produce → 283 Stage」 is on screen (opening it starts the read-only worker).
  let watching283 = false;
  const sync283 = () => {
    const s = store.get();
    const activePreview = s.activeTab === "produce" && s.produceView === S283_VIEW
      && s.prefs.stage283_auto?.team === "auto" && s.prefs.stage283_auto?.mode !== "semi";
    if (!activePreview && (s.s283TeamPreview || s.s283TeamPreviewInflight || s.s283TeamSearch)) {
      store.set({ s283PreviewSeq: s.s283PreviewSeq + 1, s283TeamPreview: null, s283TeamPreviewInflight: null, s283TeamSearch: null }, "status-tick");
    }
    const want = s.activeTab === "s283";
    if (want === watching283) return;
    watching283 = want;
    bridge.request("stage283.watch", { active: want }).catch(() => {});
  };
  store.addEventListener("change", sync283);
  render();
  sync283();
  // Preview-only: ?open=cards opens the training card picker (mock bridge, nothing is started).
  if (bridge.kind === "mock" && ["cards", "cards-all"].includes(params.get("open"))) {
    const entry = store.get().profile.tasks.find((t) => t.name === "Training");
    if (entry) openTrainingCardPicker(store.get(), { value: entry.option["训练卡"], onSelect: (v) => actions.setOption("Training", "训练卡", v) });
  }
  maybeOpenPreview();   // Preview-only: ?open=produce-end / produce-end-plain
  // Preview-only: ?open=live opens the 「实机未就绪」 checklist (read-only; with ?ticks=1 it must stay open).
  if (bridge.kind === "mock" && params.get("open") === "live") document.querySelector("details.live-indicator")?.setAttribute("open", "");
  // Preview-only: ?open=add-task opens the 「添加任务」 picker; ?remove=<Task> takes a task out first (shows 撤销).
  if (bridge.kind === "mock" && params.get("remove")) actions.removeTask(params.get("remove"));
  // Preview-only: ?add=WeeklyProduce,Diagnostics puts removed tasks back into the 方案 (mock bridge, nothing runs).
  if (bridge.kind === "mock" && params.get("add")) params.get("add").split(",").forEach((name) => actions.addTask(name));
  if (bridge.kind === "mock" && params.get("open") === "add-task") openTaskPicker(store.get(), { onAdd: (name) => actions.addTask(name) });
  // Preview-only: ?open=shop-items opens the shop 其他商品 picker.
  if (bridge.kind === "mock" && params.get("open") === "shop-items") {
    const entry = store.get().profile.tasks.find((t) => t.name === "Shop");
    const task = store.get().schema.tasks.find((t) => t.name === "Shop");
    const row = entry && task && optionRows(store.get(), task, entry).find((r) => r.group);
    if (row) {
      const values = Object.fromEntries(row.keys.map((k) => [k, entry.option[k]]));
      openItemPicker(store.get(), { group: row.group, keys: row.keys, values, onApply: (changes) => actions.setOptions("Shop", changes) });
    }
  }
  // Preview-only: ?live=wing plays a recorded W.I.N.G. run (the mock bridge emits run_live); the panel treats it as its own run.
  if (bridge.kind === "mock" && params.get("live") === "wing") {
    store.set({ run: { active: true, id: "preview-wing", mode: "read_only", tasks: ["Wing"], startedAt: new Date().toISOString() }, activeTab: "live", liveTakeover: "pending" });
  }
  if (bridge.kind === "mock" && params.get("live") === "s283") {
    store.set({ run: { active: true, id: "preview-s283", mode: "read_only", tasks: ["Stage283Auto"], startedAt: new Date().toISOString() }, activeTab: "live", liveTakeover: "pending" });
  }
  if (bridge.kind !== "mock") refreshPassive();
  // 上一局结束时面板没开着或没看：打开面板后补上结算
  if (bridge.kind !== "mock") {
    unseenEndResult().then((result) => {
      if (result && !store.get().run.active) openProduceEnd({ result, wanted: store.get().prefs.knowhow_wanted, onLibrary: () => actions.setTab("knowhow"), past: true });
    }).catch(() => {});
  }
  // 2026-12-03: today's weekday plan when the panel opens and at each game-day reset (JST 05:00) while it stays open
  let lastDay = dayNow();
  const dayStep = () => {
    const curDay = dayNow();
    if (curDay !== lastDay) {
      lastDay = curDay;
      if (!store.get().run.active) store.set({ taskStatus: {} });
    }
    actions.retickNewDay(); actions.applyWeekdayPlan(); actions.untickDoneToday();
  };
  dayStep();
  setInterval(dayStep, 60_000);
  // 定时 (schedule.js): the clock only decides when; the starts themselves are actions.startRun / startStage283.
  let clockMemory = null, closeCountdown = null, clockBusy = false;
  const awayNotice = (text) => {   // the page may be hidden in the tray: also a system notification
    const on = store.get().prefs.notify || {};
    if (on.failed === false) return;
    toast(text, "warning");
    if (on.system !== false) bridge.request("app.support", { op: "notify", text: text.slice(0, 120) }).catch(() => {});
  };
  const runEntry = async ({ entry, at }) => {
    const label = entryLabel(store.get(), entry), names = entryNames(store.get(), entry, at);
    const refuse = (reason) => { markSchedule(entry.id, { last: { at, outcome: "refused", reason } }); awayNotice(`定时任务 ${label}未运行：${reason}`); };
    // noted before the start: a crash or restart never runs (and spends) the same start twice
    if (!markSchedule(entry.id, { done: at, last: { at, outcome: "running", reason: null } })) { refuse("运行记录没有保存"); return; }
    const end = await runChain({ names, scheduled: true });
    if (end.outcome === "refused") { refuse(end.reason || "启动失败"); return; }
    markSchedule(entry.id, { last: { at, outcome: end.outcome, reason: end.rest ? `${end.at}未完成，${end.rest}没有运行` : end.reason } });
    if (end.rest && end.outcome !== "stopped") awayNotice(`定时任务：${end.at}未完成，${end.rest}没有运行`);
  };
  const clockStep = async () => {
    const s = store.get(), entries = entriesOf(s.prefs), host = s.host || {}, now = Date.now();
    if (!entries.length && !clockMemory?.target) return;
    const stopped = s.run.active || s.runQueue || clockBusy || host.external_run || host.engine_running ? "任务运行中"
      : [host.card_scan?.state, host.knowhow_scan?.state].some((scan) => scan === "running" || scan === "stopping") ? "正在扫描"
      : document.querySelector("dialog[open]:not(.end)") ? "有窗口未关闭" : liveProblems(s, { start: true })[0] || null;
    const busy = (entry, at) => {
      if (stopped) return stopped;
      const names = entryNames(s, entry, at), list = withNames(s, names), first = runLegs(list)[0];
      if (stage283Model(host).inside === true && first?.kind !== "stage283") return "283 Stage 进行中";   // else that run is taken over
      if (names.some((name) => name === "WingRun" || name === "HaloRun") && host.card_library?.supported && !cardDetailsStatus(host).ready) return "卡牌数据未下载";
      return startBlockers(list)[0]?.errors[0] || null;
    };
    if (!stopped) {
      // nothing left to run: say so, else a start that is due looks like it was forgotten
      for (const { entry, at } of dueStarts(entries, s.scheduleLog, now)) {
        if (entryNames(s, entry, at).length) continue;
        const idle = idleResult(s, entry, at), label = entryLabel(s, entry);
        if (!markSchedule(entry.id, { done: at, last: { at, ...idle } })) continue;
        if (idle.outcome === "done") toast(`定时任务 ${label}：已完成，未重复运行`, "accent");
        else awayNotice(`定时任务 ${label}未运行：${idle.reason}`);
      }
    }
    const step = scheduleStep(clockMemory, { entries, log: store.get().scheduleLog, now, busy, clicks: host.manual_click_seq || 0 });
    clockMemory = step.memory;
    if (JSON.stringify(step.wait) !== JSON.stringify(s.scheduleWait || null)) store.set({ scheduleWait: step.wait }, "status-tick");
    for (const miss of step.missed) {
      markSchedule(miss.entry.id, { done: miss.at, last: { at: miss.at, outcome: "missed", reason: miss.reason, run: null } });
      awayNotice(`定时任务 ${entryLabel(s, miss.entry)}未运行：${miss.reason}`);
    }
    if (step.act) { closeCountdown?.(); closeCountdown = null; }
    if (step.act === "countdown") {
      const { entry, at } = step.start;
      closeCountdown = toast(`${entryLabel(s, entry)} ${COUNTDOWN_MS / 1000} 秒后开始`, "accent", { lifetime: COUNTDOWN_MS + STEP_MS,
        action: { label: "跳过", onclick: () => markSchedule(entry.id, { skip: at }) } });
    } else if (step.act === "start") {
      clockBusy = true;
      try { await runEntry(step.start); }
      catch (error) { awayNotice(`定时任务 ${entryLabel(s, step.start.entry)}未运行：${error.message}`); }
      finally { clockBusy = false; }
    }
  };
  if (bridge.kind !== "mock") setInterval(clockStep, STEP_MS);
  bridge.request("status.subscribe", { enabled: true }).catch(() => {});
  bridge.request("log.subscribe", { enabled: true }).catch(() => {});
  document.documentElement.dataset.ready = "true";
  // 新手指引: once per device, after the first full status (it says whether the card data and recognition files are here);
  // not over a run or another dialog. Preview: ?guide=<step> (?guide=auto = the host's way), with ?setup= for the install state (fixtures/setup-states.js).
  const autoGuide = () => {
    const s = store.get();
    if (guideOpen() || guideSeen() || s.run.active || s.host?.external_run || ["live", "s283"].includes(s.activeTab) || document.querySelector("dialog[open]")) return;
    actions.openGuide({ kind: savedKind(() => guideKind(stored, s.runs)) });
  };
  if (bridge.kind === "mock" && params.get("guide") !== "auto") {
    const at = Number(params.get("guide")) || 0;
    if (at) actions.openGuide({ start: at - 1, kind: (params.get("setup") || "").startsWith("upgrade") ? "upgrade" : "fresh" });
  } else if (!guideSeen()) {
    const first = (event) => {
      if (event && !event.detail?.card_library) return;
      bridge.removeEventListener("status.update", first);
      clearTimeout(waiting);
      autoGuide();
    };
    const waiting = setTimeout(first, 5000);
    bridge.addEventListener("status.update", first);
  }
  const previewVisitor = bridge.kind === "mock" && params.get("open") === "chibi";
  const visitor = createChibiVisitor(parts.body, {
    onMotionChange: value => actions.setPref("reduce_chibi_motion", value),
    onHide: async () => {
      if (await actions.setPref("hide_chibi_visitor", true)) toast(`已关闭「${VISITOR_LABEL}」，可在「设置 → 外观」重新开启`);
    },
  });
  actions.welcomeVisitor = async () => {
    if (store.get().prefs.hide_chibi_visitor === true && !(await actions.setPref("hide_chibi_visitor", false))) return;
    if (!(await visitor.welcome())) toast("访客没有出现，请再试一次");
  };
  let visitorDisabled;
  function syncVisitor() {
    const prefs = store.get().prefs;
    visitor.setReducedMotion(prefs.reduce_chibi_motion === true, prefs.reduce_motion === true);
    const disabled = prefs.hide_chibi_visitor === true;
    if (disabled === visitorDisabled) return;
    visitorDisabled = disabled;
    if (disabled) visitor.stop();
    else visitor.start({ preview: previewVisitor });
  }
  syncVisitor();
  store.addEventListener("change", syncVisitor);
  window.addEventListener("pagehide", () => { visitorDisabled = undefined; visitor.stop(); });
  window.addEventListener("pageshow", event => { if (event.persisted) syncVisitor(); });
}

main().catch((error) => {
  console.error(error);
  const app = document.getElementById("app");
  clear(app);
  app.append(h("div", { class: "fatal" }, h("h1", { text: "界面无法启动" }), h("p", { text: String(error && error.message || error) })));
});
