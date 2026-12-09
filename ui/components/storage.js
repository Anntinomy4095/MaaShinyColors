// 设置 → 存储: how much local data dev_assets/private holds per category, 清理 per category (confirm dialog)
// and 自动清理 (default off, keep 7 / 14 / 30 days). The page only asks (storage.status / storage.clean / storage.auto); the
// host decides which files belong to a category, never deletes settings, login, scan results or ledgers, and refuses while
// a run, scan or recording is active. A host build without status.update.storage shows 「需要更新程序」.
import { h } from "./dom.js";
import { formatBytes } from "./game-data.js";

export const STORAGE_CATEGORIES = [
  { key: "samples", label: "截图样本", what: "任务样本帧、扫描截图", keep: "保留扫描结果" },
  { key: "logs", label: "运行记录", what: "运行日志与历史", keep: "保留最近 2 天（今日进度要用）" },
  // 2026-10-29: W.I.N.G. hand portraits; deleting only means one look per card again; never auto-cleaned
  { key: "cache", label: "手牌识别", what: "Live 手牌头像与技能的对应", keep: "删除后每张卡重新点一次", auto: false },
];
// 空间清理: one row per kind of data, each cleared on its own; the host maps kinds to folders.
export const STORAGE_KINDS = [
  { key: "failures", label: "失败截图", what: "任务失败时的截图" },
  { key: "diag", label: "诊断样本", what: "未知画面、识别评估、任务取证帧" },
  { key: "manual", label: "手动采样", what: "手动采样的截图（不会自动清理）" },
  { key: "scanframes", label: "扫描记录帧", what: "持有卡、ノウハウ扫描的截图（扫描记录保留）" },
  { key: "logs", label: "运行记录", what: "运行日志与历史（保留最近 2 天）" },
  { key: "videos", label: "录像", what: "录像文件（MP4）", hideEmpty: true },
  { key: "cache", label: "手牌识别", what: "Live 手牌头像与技能的对应（删除后每张卡重新点一次）" },
];
export const OTHER_HINT = "设置、登录、扫描结果和消耗记录";
export const AUTO_HINT = "程序启动和每次运行结束后：失败截图只留最近 20 个（7 天内），诊断样本和扫描帧留 24 小时，运行记录留 7 天。手动采样、录像不会自动删除。";
export const AUTO_DAYS = 7;
const DAY = 86400000;

const BLOCKER_TEXT = {
  engine_active: "任务运行中",
  card_scan_active: "正在扫描持有卡",
  knowhow_scan_active: "正在扫描ノウハウ",
  video_active: "正在录像",
  external_run: "有任务正在操作游戏",
};

const num = (v) => (Number.isFinite(v) && v >= 0 ? v : null);

/** Normalised status.update.storage. */
export function storageModel(host) {
  const s = host?.storage;
  if (!s || typeof s !== "object") return { supported: false };
  const cats = Array.isArray(s.categories) ? s.categories : null;
  const byKey = Object.fromEntries((cats || []).filter((c) => c && typeof c.key === "string").map((c) => [c.key, c]));
  const kinds = Array.isArray(s.kinds) ? s.kinds : null;
  const kindByKey = Object.fromEntries((kinds || []).filter((c) => c && typeof c.key === "string").map((c) => [c.key, c]));
  return {
    supported: true,
    knowhowReset: s.knowhow_reset === true,
    cardReset: s.card_reset === true,
    state: ["scanning", "cleaning"].includes(s.state) ? s.state : "idle",
    known: Boolean(cats && kinds),
    kinds: STORAGE_KINDS.map((k) => ({ ...k, bytes: num(kindByKey[k.key]?.bytes), files: num(kindByKey[k.key]?.files),
      cleanable: num(kindByKey[k.key]?.cleanable_bytes), cleanableFiles: num(kindByKey[k.key]?.cleanable_files),
      oldest: Date.parse(kindByKey[k.key]?.oldest) || null })),
    categories: STORAGE_CATEGORIES.map((c) => ({ ...c, bytes: num(byKey[c.key]?.bytes), files: num(byKey[c.key]?.files),
      cleanable: num(byKey[c.key]?.cleanable_bytes), cleanableFiles: num(byKey[c.key]?.cleanable_files) })),
    other: num(s.other_bytes),
    total: num(s.total_bytes),
    auto: { enabled: s.auto?.enabled !== false },
    blocker: typeof s.blocker === "string" && s.blocker ? s.blocker : null,
    last: s.last && typeof s.last === "object" ? s.last : null,
  };
}

/** Why 清理 cannot be used now, or "" when it can. */
export function storageBlocker(state, model = storageModel(state?.host)) {
  if (!model.supported) return "需要更新程序";
  if (state?.run?.active) return "任务运行中";
  if (model.blocker) return BLOCKER_TEXT[model.blocker] || "现在不能清理";
  if (model.state === "cleaning") return "正在清理…";
  if (model.state === "scanning" || !model.known) return "计算中…";
  return "";
}

/** Fold-card summary: 「共 1.2 GB · 自动 14 天」 / 「计算中…」. */
export function storageSummary(model) {
  if (!model.supported) return "需要更新程序";
  const auto = model.auto.enabled ? " · 自动清理" : "";
  if (model.state === "cleaning") return `正在清理…${auto}`;
  if (!model.known || model.total === null) return `计算中…${auto}`;
  return `共 ${formatBytes(model.total)}${auto}`;
}

/** 「上次清理：释放 35 MB（120 个文件）」 */
export function lastText(last) {
  if (!last) return "";
  const head = last.op === "prune" ? "自动清理" : "上次清理";
  if (last.ok === false && !Number.isFinite(last.files)) return `${head}失败`;
  const failed = Number(last.failed) > 0 ? `，${last.failed} 个未能删除` : "";
  return `${head}：释放 ${formatBytes(Number(last.freed_bytes) || 0)}（${Number(last.files) || 0} 个文件${failed}）`;
}

/** Confirmation for one category's 清理; onConfirm runs only from the red button. */
export function openStorageConfirm(category, { onConfirm } = {}) {
  if (typeof document === "undefined" || typeof document.createElement("dialog").showModal !== "function") return null;
  const dialog = h("dialog", { class: "dialog game-data-dialog", "aria-labelledby": "storage-confirm-title" });
  const close = () => { dialog.close(); dialog.remove(); };
  const files = category.cleanableFiles ?? 0;
  dialog.append(
    h("h2", { id: "storage-confirm-title", class: "dialog-title", text: `清理${category.label}` }),
    h("ul", { class: "card-scan-lines" },
      h("li", { class: "small", title: category.what, text: `${category.what} · ${files} 个文件 · 约 ${formatBytes(category.cleanable ?? 0)}` }),
      h("li", { class: "small", text: "任务、设置和登录不受影响；2 小时内的文件保留；删除后不能恢复" })),
    h("div", { class: "dialog-actions" },
      h("span", { class: "grow" }),
      h("button", { type: "button", class: "btn", dataset: { storageCancel: "1" }, onclick: close }, "取消"),
      h("button", { type: "button", class: "btn btn-danger", dataset: { storageConfirm: category.key }, onclick: () => { close(); onConfirm?.(); } }, "清理")));
  dialog.addEventListener("cancel", (event) => { event.preventDefault(); close(); });
  document.body.append(dialog);
  dialog.showModal();
  return dialog;
}

export function openKnowhowResetConfirm(onConfirm) {
  const dialog = h("dialog", { class: "dialog game-data-dialog", "aria-labelledby": "knowhow-reset-title" });
  const close = () => { dialog.close(); dialog.remove(); };
  dialog.append(
    h("h2", { id: "knowhow-reset-title", class: "dialog-title", text: "清空书库扫描数据" }),
    h("p", { class: "small", text: "已读书目、待归档的新书和续扫进度将移至备份。愿望清单保留，下次从头扫描。" }),
    h("div", { class: "dialog-actions" },
      h("span", { class: "grow" }),
      h("button", { type: "button", class: "btn", onclick: close }, "取消"),
      h("button", { type: "button", class: "btn btn-danger", onclick: () => { close(); onConfirm?.(); } }, "备份并清空")));
  dialog.addEventListener("cancel", (event) => { event.preventDefault(); close(); });
  document.body.append(dialog);
  dialog.showModal();
}

export function openCardResetConfirm(onConfirm) {
  const dialog = h("dialog", { class: "dialog game-data-dialog", "aria-labelledby": "card-reset-title" });
  const close = () => { dialog.close(); dialog.remove(); };
  dialog.append(
    h("h2", { id: "card-reset-title", class: "dialog-title", text: "清空持有卡数据" }),
    h("p", { class: "small", text: "已扫描的持有卡、Lv/凸记录、待确认项和续扫进度将移至备份并清空。卡牌基础资料与图标保留，下次从头扫描。" }),
    h("div", { class: "dialog-actions" },
      h("span", { class: "grow" }),
      h("button", { type: "button", class: "btn", onclick: close }, "取消"),
      h("button", { type: "button", class: "btn btn-danger", onclick: () => { close(); onConfirm?.(); } }, "备份并清空")));
  dialog.addEventListener("cancel", (event) => { event.preventDefault(); close(); });
  document.body.append(dialog);
  dialog.showModal();
}

/** 「最早 3 天前」: age of the oldest file, "" when unknown. */
export function ageText(oldest, now = Date.now()) {
  if (!oldest) return "";
  const days = Math.floor((now - oldest) / DAY);
  return days <= 0 ? "最早今天" : `最早 ${days} 天前`;
}

/** Every kind together: size and what 清理 could free (null while unknown). */
export function allKinds(model) {
  const sum = (key) => (model.kinds.some((k) => k[key] === null) ? null : model.kinds.reduce((total, k) => total + k[key], 0));
  return { key: "all", label: "全部", what: "以上各项", bytes: sum("bytes"), files: sum("files"), cleanable: sum("cleanable"), cleanableFiles: sum("cleanableFiles") };
}

/** Body of the 存储 fold card. `actions`: storageStatus(refresh), storageClean(key), storageAuto(enabled, days). */
export function storageView(state, actions) {
  const model = storageModel(state.host);
  actions.storageStatus?.(false);   // throttled by the app; the host refreshes a stale cache in the background
  if (!model.supported) return h("p", { class: "muted small", text: "需要更新程序后才能查看存储。" });
  const blocker = storageBlocker(state, model);
  const resetBlocker = state?.run?.active ? "任务运行中" : BLOCKER_TEXT[model.blocker] || (model.blocker ? "任务正在运行" : "");
  const all = allKinds(model);
  const allReason = blocker || (!all.cleanable && model.known ? "没有可清理的文件" : "");
  const rows = model.kinds.filter((k) => !(k.hideEmpty && model.known && !k.files)).map((c) => {
    const reason = blocker || (!c.cleanable && model.known ? "没有可清理的文件" : "");
    const detail = c.files ? [`${c.files} 个文件`, ageText(c.oldest)].filter(Boolean).join(" · ") : "";
    return h("li", { class: "storage-row", dataset: { storage: c.key } },
      h("span", { class: "storage-name", title: c.what }, h("span", { text: c.label }), detail ? h("span", { class: "muted small", text: detail }) : null),
      h("span", { class: "num muted small storage-size", text: c.bytes === null ? "—" : formatBytes(c.bytes) }),
      h("button", { type: "button", class: "btn btn-small", disabled: reason ? "" : null, title: reason || `释放约 ${formatBytes(c.cleanable ?? 0)}`,
        dataset: { focusKey: `storage-clean-${c.key}` }, onclick: () => openStorageConfirm(c, { onConfirm: () => actions.storageClean?.(c.key) }) }, "清理"));
  });
  rows.push(h("li", { class: "storage-row", dataset: { storage: "other" } },
    h("span", { class: "storage-name", title: OTHER_HINT }, h("span", { text: "其他" })),
    h("span", { class: "num muted small storage-size", text: model.other === null ? "—" : formatBytes(model.other) }),
    h("span", { class: "storage-gap" })));
  const status = blocker && blocker !== "计算中…" ? blocker : model.state === "scanning" ? "计算中…" : lastText(model.last);
  return h("div", { class: "storage" },
    h("ul", { class: "storage-list" }, rows),
    h("div", { class: "field form-row" }, h("div", { class: "field-control dev-tool-row" },
      h("button", { type: "button", class: "btn btn-small", disabled: model.state !== "idle" ? "" : null, dataset: { focusKey: "storage-refresh" },
        onclick: () => actions.storageStatus?.(true) }, "重新计算"),
      h("button", { type: "button", class: "btn btn-small", disabled: allReason ? "" : null, title: allReason || `释放约 ${formatBytes(all.cleanable ?? 0)}`,
        dataset: { focusKey: "storage-clean-all" }, onclick: () => openStorageConfirm(all, { onConfirm: () => actions.storageClean?.("all") }) }, "全部清理"),
      model.knowhowReset ? h("button", { type: "button", class: "btn btn-small", disabled: resetBlocker ? "" : null, title: resetBlocker || null,
        dataset: { focusKey: "knowhow-reset" }, onclick: () => openKnowhowResetConfirm(actions.knowhowReset) }, "清空书库扫描数据") : null,
      model.cardReset ? h("button", { type: "button", class: "btn btn-small", disabled: resetBlocker ? "" : null, title: resetBlocker || null,
        dataset: { focusKey: "card-reset" }, onclick: () => openCardResetConfirm(actions.cardReset) }, "清空持有卡数据") : null,
      status ? h("span", { class: "muted small", text: status }) : null)),
    h("ul", { class: "toggle-list" },
      h("li", { title: AUTO_HINT },
        h("span", { class: "switch-text" }, h("span", { id: "storage-auto", text: "自动清理（只保留最近的错误诊断）" })),
        h("button", { class: `toggle${model.auto.enabled ? " is-on" : ""}`, type: "button", role: "switch", "aria-checked": String(model.auto.enabled),
          "aria-labelledby": "storage-auto", dataset: { focusKey: "storage-auto" }, onclick: () => actions.storageAuto?.(!model.auto.enabled, AUTO_DAYS) },
        h("span", { class: "toggle-track" }, h("span", { class: "toggle-thumb" }))))));
}
