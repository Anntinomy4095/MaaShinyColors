// 设置 tab: 5 fold groups — 外观与窗口 / 通知与快捷键 / 数据与存储 / 更新与关于 / 开发者 (游戏操作 removed 2026-12-18, user:
// its readiness problems show on the 任务 page and in 主页 待处理).
// Every switch says what it does in its title; the live-input state is shown, never changed here.
import { h, clear, icon } from "./dom.js";
import { foldSection, oneOpen, sectionDeck } from "./common.js";
import { dataView, muteState } from "./game-data.js";
import { storageView, storageModel, storageSummary } from "./storage.js";
import { appearanceSummary, appearanceView, windowLayout } from "./appearance-settings.js?v=7";
import { setButton, setGroup, setLine, setSegments, switchRow } from "./settings-rows.js";
import { openSettingsBackupDialog } from "./settings-backup.js";
import { NOTIFY_GROUPS, SYSTEM_NOTIFY_HINT, supportModel, updateText, hotkeyView, feedbackView, updateView, aboutView } from "./support-settings.js";

let supportAsked = false;   // app.support op=info: asked once per page load, when 设置 first renders

export const NOTIFY_KEYS = [
  ["all_done", "运行结束"],
  ["failed", "任务失败"],
  ["uncertain", "结果待核对"],
  ["takeover", "需手动处理"],
  ["guard_refused", "未执行"],   // UI conciseness pass 2026-12-16: the bracket moved into the switch tooltip
  ["free_draw", "免费ガシャ"],
];
// What each notification switch does (switch title; plain words).
export const NOTIFY_HINT = {
  guard_refused: "画面与任务不符时提醒",
  free_draw: "首页ガシャ显示「無料」时提醒",
};

export const TABLE_HINT = "重新读取并校验 assets/input/pipeline_actions.json，全部通过才替换。运行中不可用。";

export function devTools(state, actions) {
  const table = state.host?.action_table || null;
  const last = table?.last_reload;
  const tableStatus = table
    ? `${String(table.sha256 || "").slice(0, 8)} · ${table.enabled ?? 0}/${table.actions ?? 0} 启用`
      + (last ? (last.ok ? " · 已重新载入" : ` · 上次失败：${last.reason}`) : "")
    : "当前宿主不支持";
  return [setLine("动作表", setButton("重新载入", "dev-table-reload", () => actions.devActionTable(), { disabled: !table || state.run.active }),
    { note: tableStatus, hint: TABLE_HINT })];
}

export const BACKGROUND_HINT = "开启：最小化时隐藏到托盘，任务继续运行；点托盘图标还原。锁屏时无法截图和点击。";
export const AFTER_RUN_OPTIONS = [["none", "无操作"], ["exit", "退出程序"], ["sleep", "系统睡眠"]];
export function windowModel(host) {
  const w = host?.window_background;
  if (!w || typeof w !== "object" || w.supported !== true) {
    return { supported: false, enabled: false, forced: false, hidden: false, startHidden: false, afterRun: "none" };
  }
  return {
    supported: true,
    enabled: w.enabled === true,
    forced: w.forced === true,
    hidden: typeof w.hide_mode === "string" && w.hide_mode !== "none",
    startHidden: w.start_hidden === true,
    afterRun: ["none", "exit", "sleep"].includes(w.after_run) ? w.after_run : "none",
  };
}

/** 设置 → 窗口: 后台运行 switch (host setting, default off), 启动隐藏, 运行结束后, 现在隐藏. Host-side; the page only asks. */
export function windowView(state, actions) {
  const m = windowModel(state.host);
  const note = !m.supported ? null : m.forced ? "由启动参数固定开启"
    : m.hidden ? "窗口已隐藏，从托盘图标还原" : null;
  return h("div", {},
    switchRow("window-background", "后台运行", m.enabled, () => actions.windowBackground?.(!m.enabled),
      { focusKey: "window-background", disabled: !m.supported || m.forced, hint: BACKGROUND_HINT, note }),
    m.supported ? switchRow("window-start-hidden", "启动时隐藏到托盘", m.startHidden,
      () => actions.windowBackgroundOpts?.({ startHidden: !m.startHidden }),
      { focusKey: "window-start-hidden", disabled: !m.enabled, hint: "需要开启「后台运行」；下次打开直接隐藏到托盘" }) : null,
    m.supported && m.enabled ? setLine("隐藏到托盘", setButton("隐藏", "window-hide", () => actions.windowHide?.(), { disabled: m.hidden })) : null,
    m.supported ? setLine("运行结束后", setSegments("after-run", AFTER_RUN_OPTIONS, m.afterRun, (key) => actions.windowBackgroundOpts?.({ afterRun: key })),
      { hint: "单次有效：触发后自动恢复为无操作" }) : null);
}

export const DEV_HINT = "显示未完成的任务、高级选项与调试工具";

class SettingsPanel extends HTMLElement {
  set data(value) {
    this._data = value;
    this.render();
  }
  render() {
    const { state, actions } = this._data;
    clear(this);
    this.className = "panel";
    const prefs = state.prefs;

    if (!state.supportInfo && !supportAsked) { supportAsked = true; actions.supportInfo?.(); }
    // 2026-10-15: ordered by what happened; 系统通知 switches the Windows notifications (the in-page reminders stay).
    // UI conciseness pass: one list, no 完成 / 出错 / 需接手 / 提醒 subheadings for 8 switches.
    const label = Object.fromEntries(NOTIFY_KEYS);
    const systemOn = prefs.notify?.system !== false;
    const notify = setGroup("通知", [switchRow("nt-system", "系统通知", systemOn, () => actions.setNotify("system", !systemOn), { focusKey: "notify-system", hint: SYSTEM_NOTIFY_HINT }),
      NOTIFY_GROUPS.flatMap(([, keys]) => keys).map((key) =>
        switchRow(`nt-${key}`, label[key], prefs.notify?.[key] !== false, () => actions.setNotify(key, prefs.notify?.[key] === false),
          { focusKey: `notify-${key}`, hint: NOTIFY_HINT[key] }))], { cls: "is-switches",
      actions: setButton("发送测试", "notify-test", () => actions.support?.("notify_test"),
        { tone: "text", disabled: state.bridgeKind === "mock" || !systemOn, title: state.bridgeKind === "mock" ? "界面预览不支持" : "显示一条系统通知" }) });
    const notifyOn = NOTIFY_KEYS.filter(([key]) => prefs.notify?.[key] !== false).length;
    const support = supportModel(state.host);

    const dev = prefs.developer === true;
    const replay = state.runMode === "offline_replay";
    const devBody = [
      switchRow("dev-on", "开发者选项", dev, () => actions.setPref("developer", !dev), { focusKey: "dev-on", hint: DEV_HINT }),
      dev ? switchRow("dev-replay", "离线回放", replay, () => actions.setRunMode(replay ? "supervised_daily" : "offline_replay"),
        { focusKey: "dev-replay", disabled: state.run.active, hint: "改为回放演示帧" }) : null,
      // ANN-17: the normal 开始 clicks the game; 只识别 keeps the old read-only run (no click, no spend) for checks.
      dev && !replay ? switchRow("dev-read-only", "只识别", state.runMode === "read_only",
        () => actions.setRunMode(state.runMode === "read_only" ? "supervised_daily" : "read_only"),
        { focusKey: "dev-read-only", disabled: state.run.active, hint: "日常任务只识别，不点击" }) : null];
    if (dev && replay) {
      // one frame set only: shown as a value, not a one-option dropdown
      devBody.push(setLine("回放帧集", null, { note: state.bridgeKind === "mock" ? "演示帧（预览）" : "宿主提供" }));
    }
    if (dev) devBody.push(...devTools(state, actions));
    // What the switch unlocks (W.I.N.G. / 安全 tabs, roleplay test 2026-10-07) is its tooltip since 2026-10-24.

    const muted = muteState(state);
    const win = windowModel(state.host);
    const lookLabel = appearanceSummary(prefs, windowLayout(state.host).side, state.layoutMode);
    // UI conciseness pass: fold heads name only what differs from the defaults or needs a look
    const brief = (...parts) => parts.filter(Boolean).join(" · ") || null;
    const headText = (text, cls = "muted small") => (text ? h("span", { class: cls, text }) : null);
    const lead = (name) => icon(name, { size: 16, cls: "settings-lead" });
    const notifyOff = NOTIFY_KEYS.length - notifyOn;
    const update = updateText(support.update, state.supportInfo);
    const updateNote = ["done", "checking", undefined, null].includes(support.update?.state) && !support.update?.newer ? "" : update;
    const folds = [
      foldSection({ key: "settings-look", title: "外观与窗口", defaultOpen: false, icon: lead("dockin"),
        summary: headText(brief(lookLabel, muted.on && "已静音", win.supported && win.enabled && "后台运行")),
        children: h("div", {}, appearanceView(state, actions),
          setGroup("窗口", [switchRow("game-mute", "静音", muted.on, () => actions.gameMute?.(!muted.on),
            { focusKey: "game-mute", disabled: muted.disabled, hint: muted.hint }), windowView(state, actions)])) }),
      foldSection({ key: "settings-notify", title: "通知与快捷键", icon: lead("flag"), count: notifyOff ? `${notifyOn}/${NOTIFY_KEYS.length}` : null, defaultOpen: false,
        summary: headText(brief(!systemOn && "仅界面内", support.hotkey.enabled && !support.hotkey.registered && "快捷键未生效")),
        children: h("div", {}, notify, hotkeyView(state, actions)) }),
      foldSection({ key: "settings-data", title: "数据与存储", defaultOpen: false, icon: lead("can"),
        summary: headText(storageSummary(storageModel(state.host)), "muted small num"),
        children: () => h("div", {},
          setGroup("设置与文件", [
            setLine("设置", setButton("导出 / 导入", "settings-backup", () => openSettingsBackupDialog(state, actions))),
            state.bridgeKind !== "mock" ? setLine("数据目录", setButton("打开", "settings-open-data", () => actions.support?.("open_data"))) : null,
            state.bridgeKind !== "mock" ? setLine("日志目录", setButton("打开", "settings-open-logs", () => actions.support?.("open_logs"))) : null]),
          dataView(state, actions), storageView(state, actions)) }),
      foldSection({ key: "settings-about", title: "更新与关于", defaultOpen: false, icon: lead("help"),
        summary: headText(brief(state.schema.interface?.version || "—", updateNote), "muted small num"),
        children: () => h("div", {}, updateView(state, actions), feedbackView(state, actions), aboutView(state, actions)) }),
      foldSection({ key: "settings-dev", title: "开发者", defaultOpen: false, icon: lead("gear"),
        summary: headText(dev ? `开${replay ? " · 离线回放" : ""}` : ""),
        children: h("div", {}, h("section", { class: "set-group" }, h("div", { class: "set-rows" }, devBody))) }),
    ].filter(Boolean);
    // 双栏: the same folds as a section list beside the picked group (common.js sectionDeck)
    this.append(h("div", { class: "panel-scroll settings-scroll", dataset: { scrollKey: "settings" } },
      state.wide ? sectionDeck(folds, { key: "settings", label: "设置分组",
        defaultKey: "settings-look" }) : oneOpen(folds, "settings")));
  }
}
customElements.define("sc-settings-panel", SettingsPanel);
