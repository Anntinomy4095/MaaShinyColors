// 设置 → 通知 / 快捷键 / 问题反馈 / 更新 / 关于 (2026-10-15, P0).
// The page only names an operation (app.support op=…); the host owns every path, URL, file list and the hotkey.
import { h, glyph } from "./dom.js";
import { setButton, setGroup, setLine, setSegments, switchRow } from "./settings-rows.js";
import { cardLibraryTodo } from "./card-library.js";

// Notification switches grouped by what happened (all keys stay in prefs.notify; missing = on).
export const NOTIFY_GROUPS = [
  ["完成", ["all_done"]],
  ["出错", ["failed", "uncertain", "guard_refused"]],
  ["需处理", ["takeover"]],
  ["提醒", ["free_draw"]],
];
export const SYSTEM_NOTIFY_HINT = "运行结果显示为 Windows 系统通知";
export const HOTKEY_HINT = "任何窗口中按下即停止运行中的任务";
export const REPORT_HINT = "打包最近的运行记录、日志、设置和最近 10 张失败截图，保存在本机。不含登录信息、本机路径和用户名。";
export const REPORT_SHORT = "运行记录、日志、设置、失败截图";

const UPDATE_REASON = { network: "网络不可用", timeout: "连接超时", http_403: "请求过于频繁，请稍后再试", http_404: "找不到发布页",
  no_asset: "发布页没有安装包", asset_size: "下载不完整", digest: "文件校验失败", file_hash: "文件校验失败", patch_base: "更新包与当前版本不符",
  patch_target: "更新包版本不符", full_version: "安装包版本不符", not_update_zip: "不是更新包", io: "无法写入更新目录" };

/** Normalised status.update.support: {hotkey: {enabled, registered, supported}, update: {...}, lastReport}. */
export function supportModel(host) {
  const s = host?.support || {};
  const hotkey = s.hotkey || {};
  return {
    hotkey: { enabled: hotkey.enabled === true, registered: hotkey.registered === true, supported: hotkey.supported === true },
    update: s.update || { state: "idle" },
    lastApply: s.last_apply && typeof s.last_apply === "object" ? s.last_apply : null,
    package: s.package === true,
    lastReport: typeof s.last_report === "string" ? s.last_report : null,
  };
}

export function availableUpdateVersion(host, channel) {
  const update = host?.support?.update;
  return update?.state === "done" && update.newer === true && update.channel === channel && typeof update.latest === "string"
    ? update.latest || null : null;
}

function cardUpdateText(host) {
  const todo = cardLibraryTodo(host);
  return todo ? `卡牌数据待更新：${todo}` : "卡牌数据可更新";
}

export function startupNotice(host, channel, seen) {
  const check = host?.startup_check;
  if (!check?.id) return null;
  const keys = seen?.id === check.id && Array.isArray(seen.keys) ? [...seen.keys] : [];
  const messages = [];
  const add = (key, text) => {
    if (keys.includes(key)) return false;
    keys.push(key);
    messages.push(text);
    return true;
  };
  // The release check and card-index check can finish in either order.
  const version = availableUpdateVersion(host, channel);
  const app = version && add(`app:${version}`, `发现新版本 ${version}`);
  const recognition = check.recognition === "missing" && add("recognition", "缺少游戏识别资源");
  if (check.cards === "missing") add("cards", "缺少卡牌数据");
  if (check.cards === "update_available") add("cards", cardUpdateText(host));
  return messages.length ? {
    messages, seen: { id: check.id, keys },
    target: app ? "update" : recognition ? "recognition" : "cards",
  } : null;
}

const percent = (u) => (Number.isFinite(u.total) && u.total > 0 && Number.isFinite(u.bytes) ? ` ${Math.floor((u.bytes / u.total) * 100)}%` : "");

/** One line for the 更新 card: what the last check found. */
export function updateText(update, info) {
  if (!info?.repo) return "无更新源";
  switch (update?.state) {
    case "checking": return "正在检查…";
    case "failed": return `检查失败：${UPDATE_REASON[update.reason] || "未知原因"}`;
    case "downloading": return `正在下载 ${update.latest || ""}${percent(update)}`;
    case "staging": return "正在校验文件…";
    case "ready": return `${update.latest || "新版本"} 已下载（${update.files ?? "?"} 个文件），重启后完成更新`;
    case "download_failed": return `下载失败：${UPDATE_REASON[update.reason] || "未知原因"}`;
    case "done":
      if (!update.latest) return "发布页暂无版本";
      return update.newer ? `有新版本 ${update.latest}${update.published_at ? `（${String(update.published_at).slice(0, 10)}）` : ""}` : `已是最新版本（${update.latest}）`;
    default: return "尚未检查";
  }
}

/** 构建 line: package commit + build time, or 源码运行 / 界面预览. */
export function buildText(build) {
  if (!build) return "—";
  if (build.kind === "package") {
    const at = typeof build.built_utc === "string" ? build.built_utc.slice(0, 16).replace("T", " ") + " UTC" : "";
    return `测试包 ${build.commit || "?"}${build.dirty ? "（含未提交改动）" : ""}${at ? ` · ${at}` : ""}`;
  }
  return build.kind === "preview" ? "界面预览" : "源码运行";
}

export function hotkeyView(state, actions) {
  const m = supportModel(state.host);
  const keys = state.supportInfo?.hotkey_keys || "Ctrl + Alt + Shift + S";
  const taken = m.hotkey.enabled && m.hotkey.supported && !m.hotkey.registered;
  const hint = !m.hotkey.supported ? "需要在游戏窗口中使用" : taken ? "快捷键被其他程序占用，未生效；关闭占用它的程序后重新打开此开关" : HOTKEY_HINT;
  return setGroup("快捷键", switchRow("hotkey-stop", "紧急停止", m.hotkey.enabled, () => actions.support?.("hotkey", { enabled: !m.hotkey.enabled }),
    { focusKey: "hotkey-stop", disabled: !m.hotkey.supported, hint, note: taken ? `${keys} · 快捷键被占用` : keys, tone: taken ? "warning" : "" }));
}

export function feedbackView(state, actions) {
  const host = state.bridgeKind !== "mock";
  const m = supportModel(state.host);
  return setGroup("问题反馈", setLine("问题包", setButton("导出", "support-report", () => actions.support?.("issue_report"), { disabled: !host, title: REPORT_HINT }),
    { note: m.lastReport ? `上次：${m.lastReport}` : REPORT_SHORT, hint: REPORT_HINT }));
}

const CARD_STATUS = { checking: "正在核对版本…", missing: "缺少卡牌数据", update_available: "可更新", unavailable: "无法检查版本" };

export function updateView(state, actions) {
  const info = state.supportInfo;
  const m = supportModel(state.host);
  const channel = state.prefs.update_channel === "beta" ? "beta" : "stable";
  const update = m.update.channel && m.update.channel !== channel ? { state: "idle" } : m.update;
  const busy = ["checking", "downloading", "staging"].includes(update.state);
  const canCheck = Boolean(info?.repo) && state.bridgeKind !== "mock" && !busy;
  // 2026-11-27: 下载更新 after a check found a newer release (installed package only); 重启并更新 once it is staged.
  const download = m.package && ((update.state === "done" && update.newer) || update.state === "download_failed")
    ? setButton("下载更新", "update-download", () => actions.support?.("update_download"), { tone: "primary" }) : null;
  const restart = update.state === "ready" ? setButton("重启并更新", "update-restart", () => actions.support?.("update_restart"),
    { tone: "primary", disabled: state.run.active, title: state.run.active ? "任务结束后再重启" : null }) : null;
  const resources = state.host?.startup_check;
  const todo = resources?.cards === "update_available" ? cardLibraryTodo(state.host) : "";
  const cards = todo ? `待更新：${todo}` : CARD_STATUS[resources?.cards];
  return setGroup("更新", [
    setLine("程序更新", [download, restart, setButton("检查更新", "update-check", () => actions.support?.("update_check", { channel }), { disabled: !canCheck })],
      { note: updateText(update, info), tone: update.newer || update.state === "ready" ? "accent" : "" }),
    m.lastApply ? setLine("上次更新", null, m.lastApply.ok ? { note: `已更新到 ${m.lastApply.version}` }
      : { note: `上次更新未完成，已恢复原版本：${m.lastApply.message || "未知原因"}`, tone: "warning" }) : null,
    setLine("更新通道", setSegments("update", [["stable", "正式版"], ["beta", "测试版"]], channel, (key) => actions.setPref("update_channel", key))),
    resources?.recognition === "missing" ? setLine("识别资源", null, { note: "缺失：重新解压完整安装包", tone: "warning" }) : null,
    cards ? setLine("卡牌数据", resources.cards === "checking" ? null : setButton("查看", "update-card-library", () => actions.openUpdateSection?.("resources", "res-card-library")),
      { note: cards }) : null,
  ]);
}

export function aboutView(state, actions) {
  const info = state.supportInfo;
  const links = Array.isArray(info?.links) ? info.links : [];
  const label = { repo: "项目主页", issues: "问题反馈", releases: "发布页" };
  const ver = info?.version || state.schema.interface?.version || "—";
  const build = buildText(info?.build);
  const link = (key, text, onclick) => setButton(text, `about-${key}`, onclick, { tone: "text" });
  return setGroup("关于", [
    setLine("版本", h("span", { class: "set-value num about-meta", text: ver }), { note: build }),
    setLine("新手指引", setButton("查看", "about-tour", () => actions.openGuide?.(), { disabled: state.run?.active === true })),
    state.bridgeKind !== "mock" || links.length ? setLine("链接", [
      state.bridgeKind !== "mock" ? link("guide", "使用说明", () => actions.support?.("open_guide")) : null,
      links.map((key) => link(key, label[key] || key, () => actions.support?.("open_link", { link: key })))]) : null,
    h("details", { class: "about-licenses" },
      h("summary", { class: "set-line" }, h("span", { class: "set-title", text: "开源与第三方许可" }), glyph("chevron", { size: 16 })),
      h("ul", { class: "plain-list small" }, (info?.licenses || []).map((item) =>
        h("li", {}, h("span", { text: item.name }), h("span", { class: "muted num", text: ` · ${item.license}` })))),
      h("p", { class: "muted small", text: "完整说明：LICENSE、README.md" })),
  ]);
}
