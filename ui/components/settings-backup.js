// 设置 → 数据与存储「导出 / 导入设置」:
// Pure serialization / validation helpers + dialog. Only handles UI profile, prefs and named plans;
// never reads cookies, login tokens, spend grants or host paths.
import { h, icon, nextId, clear } from "./dom.js";
import { sanitizeProfile, PROFILE_VERSION } from "./store.js";
import { normalizeOwned } from "./team-store.js";
import { cleanPlans } from "./plans.js";

export const BACKUP_VERSION = 1;

/** Builds a clean, portable JSON backup object (omitting daily_manual and host secrets). */
export function buildExportPayload(state, { includeOwned = true, now = new Date() } = {}) {
  const profile = state?.profile || {};
  const srcPrefs = state?.prefs && typeof state.prefs === "object" ? state.prefs : (profile.prefs || {});
  const prefs = { ...srcPrefs };
  if (!includeOwned) delete prefs.owned_cards;
  const tasks = (profile.tasks || []).map((t) => ({ name: t.name, enabled: t.enabled === true, option: { ...(t.option || {}) } }));
  const plans = cleanPlans(state?.plans || []);
  return {
    version: BACKUP_VERSION,
    exported_at: now.toISOString(),
    profile: {
      schema_version: PROFILE_VERSION,
      preset: profile.preset || null,
      tasks,
      removed_tasks: Array.isArray(profile.removed_tasks) ? [...profile.removed_tasks] : [],
      prefs,
    },
    ...(plans.length ? { plans } : {}),
  };
}

/** Parses and sanitizes an imported backup string against `schema`. Pure. */
export function parseImportPayload(rawText, schema) {
  let doc;
  try { doc = JSON.parse(String(rawText || "")); } catch { return { ok: false, error: "JSON 格式无效" }; }
  if (!doc || typeof doc !== "object" || Array.isArray(doc)) return { ok: false, error: "设置文件格式无效" };
  let rawProfile = null;
  if ("profile" in doc) {
    if (doc.version !== BACKUP_VERSION || !doc.profile || typeof doc.profile !== "object" || Array.isArray(doc.profile)) {
      return { ok: false, error: "不支持的备份格式或版本" };
    }
    rawProfile = doc.profile;
  } else if (doc.schema_version === PROFILE_VERSION && Array.isArray(doc.tasks)) {
    rawProfile = doc;
  } else {
    return { ok: false, error: "缺少有效的设置内容" };
  }
  if (rawProfile.schema_version !== PROFILE_VERSION || !Array.isArray(rawProfile.tasks)) {
    return { ok: false, error: "设置版本不支持或缺少任务列表" };
  }
  const clean = sanitizeProfile(schema, rawProfile, rawProfile.preset || null);
  const rawPrefs = rawProfile.prefs && typeof rawProfile.prefs === "object" && !Array.isArray(rawProfile.prefs) ? rawProfile.prefs : {};
  const plans = "plans" in doc ? cleanPlans(doc.plans) : null;
  if (plans && (!Array.isArray(doc.plans) || plans.length !== doc.plans.length)) {
    return { ok: false, error: "方案列表无效或名称重复" };
  }
  const enabledCount = (clean.tasks || []).filter((t) => t.enabled).length;
  const parts = [`${(clean.tasks || []).length} 个任务（启用 ${enabledCount} 个）`];
  if ("owned_cards" in rawPrefs) {
    const cards = rawPrefs.owned_cards;
    const cleanCards = normalizeOwned(cards);
    // A damaged list must not turn into a valid empty replacement for the user's cards.
    if (!cards || typeof cards !== "object" || Array.isArray(cards)
      || !("p" in cards || "s" in cards)
      || ("details" in cards && (!cards.details || typeof cards.details !== "object" || Array.isArray(cards.details)))
      || ["p", "s"].some(k => k in cards && (!Array.isArray(cards[k]) || cards[k].length !== cleanCards[k].length))
      || Object.entries(cards.details || {}).some(([id, detail]) => !detail || !cleanCards.details?.[id]
        || Object.keys(detail).some(k => detail[k] !== cleanCards.details?.[id]?.[k]))) {
      return { ok: false, error: "持有卡牌或等级数据无效" };
    }
    rawPrefs.owned_cards = cleanCards;
    parts.push(`持有卡 P ${cleanCards.p.length} / S ${cleanCards.s.length}`);
  }
  if (plans?.length) parts.push(`${plans.length} 个方案`);
  return { ok: true, profile: clean, prefs: rawPrefs, plans, summary: `可导入：${parts.join(" · ")}` };
}

export function openSettingsBackupDialog(state, actions) {
  if (typeof document === "undefined" || typeof document.createElement("dialog").showModal !== "function") return null;
  const titleId = nextId("backup");
  const dialog = h("dialog", { class: "dialog backup-dialog", "aria-labelledby": titleId });
  const close = () => { dialog.close(); dialog.remove(); };
  let mode = "export";
  let includeOwned = true;
  let rawImport = "";
  const body = h("div", { class: "backup-body" });
  const paint = () => {
    clear(body);
    if (mode === "export") {
      const jsonText = JSON.stringify(buildExportPayload(state, { includeOwned }), null, 2);
      const area = h("textarea", { class: "input backup-json num", readonly: true, rows: "10", props: { value: jsonText }, "aria-label": "导出的设置 JSON" });
      const status = h("p", { class: "muted small backup-msg", role: "status" });
      const check = h("input", { type: "checkbox", checked: includeOwned,
        onchange: (e) => { includeOwned = e.target.checked; paint(); } });
      body.append(
        h("label", { class: "backup-check" }, check, h("span", { class: "small", text: "包含持有卡牌与 Lv/凸" })),
        area,
        status,
        h("div", { class: "dialog-actions" },
          state.bridgeKind !== "mock" ? h("button", { class: "btn btn-small", type: "button", dataset: { focusKey: "backup-save-file" },
            onclick: () => actions.support?.("export_settings") }, "保存到备份目录") : null,
          h("span", { class: "grow" }),
          h("button", { class: "btn btn-small", type: "button", dataset: { focusKey: "backup-copy" },
            onclick: async () => {
              try {
                await navigator.clipboard.writeText(jsonText);
                status.textContent = "已复制到剪贴板";
              } catch {
                area.focus?.(); area.select?.();
                status.textContent = "请按 Ctrl+C 复制选中内容";
              }
            } }, "复制全部"),
          h("button", { class: "btn btn-small btn-primary", type: "button", onclick: close }, "关闭")));
      return;
    }
    let parsed = rawImport.trim() ? parseImportPayload(rawImport, state.schema) : null;
    const status = h("p", { class: `small backup-msg${parsed && !parsed.ok ? " tone-text-danger" : " muted"}`, role: "status",
      text: parsed ? (parsed.ok ? parsed.summary : parsed.error) : "选择导出的 JSON 文件，或粘贴内容" });
    const applyBtn = h("button", { class: "btn btn-small btn-primary", type: "button", disabled: !parsed?.ok || Boolean(state.run?.active),
      dataset: { focusKey: "backup-apply" },
      onclick: async () => {
        if (!parsed?.ok) return;
        if (await actions.importSettings?.(parsed) !== false) close();
      } }, "导入并应用");
    const area = h("textarea", { class: "input backup-json num", rows: "8", placeholder: "在此粘贴设置 JSON…", "aria-label": "导入的设置 JSON",
      props: { value: rawImport },
      oninput: (e) => {
        rawImport = e.target.value;
        parsed = rawImport.trim() ? parseImportPayload(rawImport, state.schema) : null;
        status.textContent = parsed ? (parsed.ok ? parsed.summary : parsed.error) : "选择导出的 JSON 文件，或粘贴内容";
        status.className = `small backup-msg${parsed && !parsed.ok ? " tone-text-danger" : " muted"}`;
        applyBtn.disabled = !parsed?.ok || Boolean(state.run?.active);
      } });
    const fileInput = h("input", { class: "backup-file", type: "file", accept: ".json,application/json", "aria-label": "选择设置文件",
      onchange: (e) => {
        const file = e.target.files?.[0];
        if (!file || typeof FileReader === "undefined") return;
        const reader = new FileReader();
        reader.onload = () => { rawImport = String(reader.result || ""); paint(); };
        reader.readAsText(file, "utf-8");
      } });
    body.append(
      h("div", { class: "backup-file-row" }, fileInput),
      area,
      status,
      h("div", { class: "dialog-actions" },
        h("span", { class: "grow" }),
        h("button", { class: "btn btn-small", type: "button", onclick: close }, "取消"),
        applyBtn));
  };
  const seg = h("div", { class: "segmented text-seg", role: "radiogroup", "aria-label": "导出或导入" });
  const renderTabs = () => {
    clear(seg);
    for (const [k, label] of [["export", "导出"], ["import", "导入"]]) {
      seg.append(h("button", { type: "button", role: "radio", class: `segment${mode === k ? " is-selected" : ""}`,
        "aria-checked": String(mode === k), onclick: () => { mode = k; renderTabs(); paint(); } }, label));
    }
  };
  renderTabs();
  paint();
  dialog.append(
    h("div", { class: "card-dialog-head" },
      h("h2", { id: titleId, class: "dialog-title", text: "导出 / 导入设置" }),
      h("button", { class: "icon-btn", type: "button", "aria-label": "关闭", title: "关闭", onclick: close }, icon("close", { size: 16 }))),
    seg,
    body);
  dialog.addEventListener("cancel", (event) => { event.preventDefault(); close(); });
  document.body.append(dialog);
  dialog.showModal();
  return dialog;
}
