// 「扫描持有卡」: button gate, confirmation, progress and result text for the self-scrolling
// アイドル一覧 scan that the HOST launches (cards.scan.start / stop). The page only asks (after its own confirmation), watches
// the host's status.update `card_scan` object and can stop; it supplies no path, option or budget and never writes the
// owned-card profile itself: once the host reports the import files written, resource-panel.js re-reads them and the normal
// auto-accept flow applies (high-confidence automatically, the rest to 需要你确认).
import { h, jaText, append } from "./dom.js";
import { TE_SCAN } from "./true-end.js";
import { closableNote } from "./scan-note.js";

const CODE = /^[a-z_]{1,40}(?::[a-z0-9,-]{1,200})?$/;
const SAFE = /^[A-Za-z0-9_:.-]{1,80}$/;

/** Host refusal / blocker codes -> plain Chinese (unknown codes are shown as the code itself). */
export const BLOCKER_TEXT = {
  pipeline_input_disabled: "程序未启用游戏操作，无法开始扫描",
  host_not_connected: "游戏窗口未连接",
  host_guard_active: "游戏窗口现在不能操作（先处理弹窗或解锁桌面）",
  engine_active: "有任务正在运行，结束后再扫描",
  other_input_activity: "检测到另一个程序正在操作游戏，请等它结束",
  already_running: "已有扫描进行中",
};

export const REASON_TEXT = {
  scroll_budget_exhausted: "滚动次数用完仍没有到底",
  frame_budget_exhausted: "观察帧数用完",
  hold_budget_exhausted: "页面一直在加载，等待超时",
  list_filter_active: "列表开着筛选（请在游戏里取消筛选后再扫描）",
  filter_setup_failed: "筛选设置未完成",
  filter_restore_failed: "扫描后未能取消筛选，请在游戏里手动点「リセット（重置）→ 決定（确定）」",
  list_sort_unknown: "无法确认列表的排序",
  list_order_mismatch: "列表排序不是预期的（Lv 降序）",
  list_order_changed: "扫描中列表排序变了",
  resume_order_changed: "列表排序已变化，无法继续上次断点",
  tab_switch_failed: "切换 S/P 标签失败",
  overlap_lost: "滚动后与上一页对不上（页面可能还在加载或有弹窗）",
  content_stuck: "列表滚不动了（没到底）",
  abort: "中途离开了列表页面",
  card_library_missing: "缺少卡牌数据：在「资源 → 卡牌数据」下载",
  user_stop: "你停止了扫描",
  deadline: "超过预定时长（50 分钟）",
  killed_after_stop: "停止后进程未退出，已被终止",
  summary_unreadable: "运行摘要读不出来",
  import_files_missing: "扫描完成但结果未保存",
  import_copy_failed: "扫描完成，但界面未能读取",
  python_env_missing: "缺少运行环境，请重新解压完整安装包",
  gacha_announcement_unhandled: "卡池公告挡住首页：请在游戏里关闭后再开始",
};

const TAB_TEXT = { support: "S 卡", produce: "P 卡" };
const PHASE_TEXT = { nav: "正在进入列表", filter: "正在设置筛选", scan: "正在扫描", detail: "正在核对卡片详情" };

export const CATEGORY_OPTIONS = [
  { key: "limited", label: "期間限定ガシャ", zh: "限定", tabs: ["support", "produce"] },
  { key: "twilight", label: "トワイライツ", zh: "暮光", tabs: ["support", "produce"] },
  { key: "parallel", label: "パラレル", zh: "平行", tabs: ["support", "produce"] },
  { key: "casting", label: "キャスティング", zh: "选角", tabs: ["support", "produce"] },
  { key: "mysongs", label: "マイソングス", zh: "角色曲", tabs: ["produce"] },
  { key: "prelude", label: "プレリュード", zh: "序曲", tabs: ["support"] },
  { key: "general", label: "通常ガシャ", zh: "常驻", tabs: ["support", "produce"] },
  { key: "collabo", label: "コラボガシャ", zh: "联动", tabs: ["support", "produce"] },
  { key: "event", label: "各種イベント", zh: "活动", tabs: ["support", "produce"] },
  { key: "other", label: "その他", zh: "其他", tabs: ["support", "produce"] },
];

const CATEGORY_LABEL = Object.fromEntries(CATEGORY_OPTIONS.map((c) => [c.key, `${c.label}（${c.zh}）`]));

const SCOPE_OPTIONS = [
  { key: "all", label: "P + S", tabs: ["support", "produce"] },
  { key: "support", label: "S 卡", tabs: ["support"] },
  { key: "produce", label: "P 卡", tabs: ["produce"] },
  // its own read: the P cards still without their True End; no 卡池 / rarity choice
  { key: "te", label: "TE 未达成", tabs: ["produce"], title: "只读未达成 True End 的 P 卡，约 1 分半" },
];

const SPECIAL_CATS = ["limited", "twilight", "parallel", "casting", "mysongs", "prelude"];
const COMMON_CATS = [...SPECIAL_CATS, "general"];

/** Reason code -> text; engine_exit_N and unknown codes stay readable and are never HTML. */
export function reasonText(reason) {
  if (typeof reason !== "string" || !SAFE.test(reason)) return "";
  if (REASON_TEXT[reason]) return REASON_TEXT[reason];
  if (/^engine_exit_-?\d{1,6}$/.test(reason)) return `扫描程序异常退出（${reason.slice(12)}）`;
  return reason;
}

/**
 * Button state. `policy` = policy.get summary, `host` = status.update fields (may be missing in tests / preview).
 * ready: enabled. running: a scan is in progress (the button turns into the progress block). Anything the host
 * reports as blocking keeps the button disabled with the reason in its tooltip; the host re-checks all of it on start.
 */
export function cardScanGate(policy, host) {
  const policyReady = policy?.card_scan_ready === true;
  const raw = policy?.card_scan_reason;
  const reason = typeof raw === "string" && CODE.test(raw) ? raw : "";
  const scan = host?.card_scan;
  const running = scan?.state === "running" || scan?.state === "stopping";
  let blocker = "";
  if (policyReady && host) {
    if (host.pipeline_input_enabled === false) blocker = "pipeline_input_disabled";
    else if (host.engine_running === true) blocker = "engine_active";
    else if (typeof scan?.blocker === "string" && CODE.test(scan.blocker)) blocker = scan.blocker;
  }
  const ready = policyReady && !blocker && !running;
  const blockText = blocker ? (BLOCKER_TEXT[blocker] || `现在不能开始（${blocker}）`) : "";
  return {
    ready, running, reason, blocker,
    label: "扫描持有卡",
    title: ready
      ? "读取 S/P 卡的持有、Lv 和凸数 · 约 10–20 分钟"
      : running ? "扫描进行中"
      : blocker ? `现在不能扫描：${blockText}`
      : "此功能暂不可用：需更新程序",
    // Developer view only (设置 → 开发者): the exact condition behind 暂不可用.
    detail: policyReady ? "" : `动作与入口仍禁用，需监督校准（单格滚轮位移与完整扫描）后开放${reason ? `（${reason}）` : ""}`,
  };
}

/** Button tooltip: the player sentence; the technical condition is appended only in the developer view. */
export function gateTitle(gate, developer = false) {
  return developer && gate?.detail ? `${gate.title}
${gate.detail}` : gate?.title || "";
}

// UI conciseness pass: one line; low-confidence cards go to 「待确认」 (said on the result, not here)
export const CONFIRM_LINES = [
  "扫描时请勿操作游戏",
];

// 2026-11-23 (user): the scan compares every tile with the local card images; without them it downloads them first.
export const LIBRARY_LINE = "先下载卡图（约 5 分钟）再扫描";

function scopeKeyOf(tabs) {
  if (!Array.isArray(tabs) || tabs.length === 0 || tabs.length >= 2) return "all";
  return tabs[0] === "support" ? "support" : tabs[0] === "produce" ? "produce" : "all";
}

function resumeScopeSummary(pending) {
  if (!pending) return "";
  const parts = [];
  const sk = scopeKeyOf(pending.tabs);
  parts.push(sk === "support" ? "只扫 S 卡" : sk === "produce" ? "只扫 P 卡" : "P + S");
  if (Array.isArray(pending.categories) && pending.categories.length > 0) {
    parts.push(`${pending.categories.length} 类卡池`);
  }
  if (pending.stop_below_ssr) parts.push("仅 UR/SSR");
  return parts.join(" · ");
}

/** Modal confirmation with scope / category filter / UR-SSR cutoff / resume choices. */
export function openCardScanConfirm({ onConfirm, libraryMissing = false, pendingResume = null } = {}) {
  if (typeof document === "undefined" || typeof document.createElement("dialog").showModal !== "function") return null;
  const hasResume = Boolean(pendingResume && Number.isInteger(pendingResume.cards_read) && pendingResume.cards_read > 0);
  const normTabs = (tabs) => {
    const valid = Array.isArray(tabs) ? tabs.filter((t) => t === "support" || t === "produce") : [];
    return valid.length ? [...new Set(valid)].sort() : ["produce", "support"];
  };
  const pendingSel = hasResume ? {
    tabs: normTabs(pendingResume.tabs),
    categories: CATEGORY_OPTIONS.map((c) => c.key).filter((k) => Array.isArray(pendingResume.categories) && pendingResume.categories.includes(k)),
    stop_below_ssr: Boolean(pendingResume.stop_below_ssr),
  } : null;

  let scopeKey = hasResume ? scopeKeyOf(pendingResume.tabs) : "all";
  let stopBelowSsr = hasResume ? Boolean(pendingResume.stop_below_ssr) : false;
  // every pool is ticked until the user unticks some; a saved scan without categories read them all
  const allCats = CATEGORY_OPTIONS.map((c) => c.key);
  const chosenCats = new Set(pendingSel?.categories.length ? pendingSel.categories : allCats);

  const dialog = h("dialog", { class: "dialog card-scan-dialog", "aria-labelledby": "card-scan-confirm-title" });
  const close = () => { dialog.close(); dialog.remove(); };

  const visibleOptions = () => {
    const tabs = SCOPE_OPTIONS.find((s) => s.key === scopeKey)?.tabs || ["support", "produce"];
    return CATEGORY_OPTIONS.filter((c) => tabs.some((t) => c.tabs.includes(t)));
  };

  const currentSelection = () => {
    if (scopeKey === "te") return { tabs: [...TE_SCAN.tabs], categories: [...TE_SCAN.categories], stop_below_ssr: TE_SCAN.stop_below_ssr };
    const tabs = SCOPE_OPTIONS.find((s) => s.key === scopeKey)?.tabs || ["support", "produce"];
    const visKeys = visibleOptions().map((c) => c.key);
    const activeCats = visKeys.filter((k) => chosenCats.has(k));
    const categories = activeCats.length === visKeys.length ? [] : activeCats;
    return { tabs, categories, stop_below_ssr: stopBelowSsr };
  };

  const matchesPending = (sel) => Boolean(pendingSel
    && normTabs(sel.tabs).join(",") === pendingSel.tabs.join(",")
    && sel.categories.join(",") === pendingSel.categories.join(",")
    && sel.stop_below_ssr === pendingSel.stop_below_ssr);

  const scopeGroup = h("div", { class: "segmented", role: "radiogroup", "aria-label": "扫描范围" });
  const catGrid = h("div", { class: "card-scan-cat-grid" });
  const presetRow = h("div", { class: "card-scan-presets" });
  const filterSection = h("div", { class: "card-scan-section" });
  const ssrToggle = h("button", {
    type: "button",
    class: `toggle${stopBelowSsr ? " is-on" : ""}`,
    role: "switch",
    "aria-checked": String(stopBelowSsr),
    "aria-label": "只扫 UR / SSR",
    onclick: () => { stopBelowSsr = !stopBelowSsr; renderControls(); },
  },
    h("span", { class: "toggle-track", "aria-hidden": "true" }, h("span", { class: "toggle-thumb" })),
    h("span", { class: "toggle-text" }, stopBelowSsr ? "开" : "关"));

  const restartBtn = hasResume ? h("button", {
    type: "button", class: "btn", dataset: { cardScanRestart: "1" },
    onclick: () => {
      close();
      onConfirm?.({ ...currentSelection(), resume: false });
    },
  }, "从头扫描") : null;

  const confirmBtn = h("button", {
    type: "button", class: "btn btn-primary", dataset: { cardScanConfirm: "1" },
    onclick: () => {
      close();
      const sel = currentSelection();
      if (hasResume && matchesPending(sel)) {
        onConfirm?.({
          tabs: Array.isArray(pendingResume.tabs) && pendingResume.tabs.length ? pendingResume.tabs : ["support", "produce"],
          categories: Array.isArray(pendingResume.categories) ? pendingResume.categories : [],
          stop_below_ssr: Boolean(pendingResume.stop_below_ssr),
          resume: true,
        });
        return;
      }
      onConfirm?.({ ...sel, resume: false });
    },
  }, hasResume ? "继续扫描" : "开始扫描");

  const resumeHint = hasResume ? h("div", { class: "muted small card-scan-resume-hint" }) : null;
  const resumeBox = hasResume ? h("div", { class: "card-scan-resume-box" },
    h("div", { class: "small card-scan-resume-title" },
      jaText(`上次未扫完：已读 ${pendingResume.cards_read} 张${resumeScopeSummary(pendingResume) ? `（${resumeScopeSummary(pendingResume)}）` : ""}`)),
    resumeHint) : null;

  const sameSet = (a, b) => a.length === b.size && a.every((k) => b.has(k));

  const renderControls = () => {
    const willResume = matchesPending(currentSelection());
    if (resumeHint) {
      // the 继续扫描 / 从头扫描 buttons say the choice; only a changed scope needs a word
      resumeHint.textContent = willResume ? "" : "范围已改，从头扫描";
      resumeHint.hidden = willResume;
    }
    if (restartBtn) restartBtn.hidden = !willResume;
    ssrToggle.classList.toggle("is-on", stopBelowSsr);
    ssrToggle.setAttribute("aria-checked", String(stopBelowSsr));
    const toggleLabel = ssrToggle.querySelector(".toggle-text");
    if (toggleLabel) toggleLabel.textContent = stopBelowSsr ? "开" : "关";

    scopeGroup.replaceChildren(...SCOPE_OPTIONS.map((opt) => {
      const selected = scopeKey === opt.key;
      return h("button", {
        type: "button",
        class: `segment${selected ? " is-selected" : ""}`,
        role: "radio",
        "aria-checked": String(selected),
        title: opt.title || null, dataset: { cardScanScope: opt.key },
        onclick: () => { scopeKey = opt.key; renderControls(); },
      }, opt.label);
    }));

    const vis = visibleOptions();
    const visSet = new Set(vis.map((c) => c.key));
    const visActive = new Set([...chosenCats].filter((k) => visSet.has(k)));
    const specialList = SPECIAL_CATS.filter((k) => visSet.has(k));
    const commonList = COMMON_CATS.filter((k) => visSet.has(k));
    const isAll = visActive.size === vis.length;
    const te = scopeKey === "te";
    filterSection.hidden = te;
    ssrRow.hidden = te;
    confirmBtn.disabled = !te && visActive.size === 0;
    const isSpecial = !isAll && sameSet(specialList, visActive);
    const isCommon = !isAll && sameSet(commonList, visActive);

    presetRow.replaceChildren(
      h("button", { type: "button", class: `card-scan-preset${isAll ? " is-active" : ""}`,
        "aria-pressed": String(isAll), title: isAll ? "全部取消" : "全选",
        onclick: () => { chosenCats.clear(); if (!isAll) for (const k of allCats) chosenCats.add(k); renderControls(); } }, "全部"),
      h("button", { type: "button", class: `card-scan-preset${isSpecial ? " is-active" : ""}`,
        onclick: () => { chosenCats.clear(); for (const k of SPECIAL_CATS) chosenCats.add(k); renderControls(); } }, "限定/特殊池"),
      h("button", { type: "button", class: `card-scan-preset${isCommon ? " is-active" : ""}`,
        onclick: () => { chosenCats.clear(); for (const k of COMMON_CATS) chosenCats.add(k); renderControls(); } }, "常用卡池"));

    catGrid.replaceChildren(...vis.map((cat) => {
      const checked = chosenCats.has(cat.key);
      return h("label", { class: `card-scan-cat small${checked ? " is-on" : ""}` },
        h("input", { type: "checkbox", class: "checkbox", value: cat.key, checked: checked ? "" : null,
          onchange: (e) => { if (e.target.checked) chosenCats.add(cat.key); else chosenCats.delete(cat.key); renderControls(); } }),
        h("span", { class: "card-scan-cat-text" },
          jaText(cat.label),
          h("span", { class: "card-scan-cat-zh" }, `（${cat.zh}）`)));
    }));
    confirmBtn.textContent = willResume ? "继续扫描" : "开始扫描";
  };

  filterSection.append(presetRow, catGrid);
  const ssrRow = h("div", { class: "card-scan-ssr-row" },
    h("div", { class: "card-scan-ssr-copy" },
      h("span", { class: "small", text: "只扫 UR / SSR" }),
      h("span", { class: "muted small", text: "默认排序下扫到 SR 即停" })),
    ssrToggle);

  renderControls();

  const actionsRow = h("div", { class: "dialog-actions" });
  append(actionsRow, [
    h("span", { class: "grow" }),
    h("button", { type: "button", class: "btn", dataset: { cardScanCancel: "1" }, onclick: close }, "取消"),
    restartBtn,
    confirmBtn,
  ]);

  append(dialog, [
    h("h2", { id: "card-scan-confirm-title", class: "dialog-title", text: "开始扫描持有卡？" }),
    resumeBox,
    h("div", { class: "card-scan-section" },
      h("div", { class: "card-scan-sec-label", text: "扫描范围" }),
      scopeGroup),
    filterSection,
    ssrRow,
    h("ul", { class: "card-scan-lines" }, [...(libraryMissing ? [LIBRARY_LINE] : []), ...CONFIRM_LINES]
      .map((line) => h("li", { class: "small" }, jaText(line)))),
    actionsRow,
  ]);
  dialog.addEventListener("cancel", (event) => { event.preventDefault(); close(); });
  document.body.append(dialog);
  dialog.showModal();
  return dialog;
}

const clock = (s) => (Number.isFinite(s) && s >= 0 ? `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(Math.floor(s) % 60).padStart(2, "0")}` : "—");

/** One-line progress from the host's card_scan object (tab, phase, wheel steps, saved frames, elapsed). */
export function progressText(scan) {
  const tab = TAB_TEXT[scan?.tab] ? `${TAB_TEXT[scan.tab]}标签` : "准备中";
  const phase = (scan?.phase === "filter" || scan?.phase === "detail") ? ` · ${PHASE_TEXT[scan.phase]}` : "";
  const n = (v) => (Number.isInteger(v) && v >= 0 ? v : 0);
  const frames = n(scan?.frames);
  const scrolls = n(scan?.scrolls);
  const framesPart = frames > 0 ? ` · 已读 ${frames} 帧` : "";
  return `${tab}${phase} · 已滚动 ${scrolls} 次${framesPart} · 用时 ${clock(scan?.elapsed_s)}`;
}

/** The progress block shown instead of the button while a scan runs; 停止 only writes the stop file (host side). */
export function cardScanProgress(scan, { onStop } = {}) {
  const stopping = scan?.state === "stopping";
  return h("div", { class: "card-scan-progress", role: "status", dataset: { cardScanProgress: scan?.state || "running" } },
    h("span", { class: "card-scan-title small", text: stopping ? "正在停止扫描…" : "扫描持有卡中，请勿操作游戏" }),
    h("span", { class: "card-scan-line muted small num", dataset: { cardScanLine: "1" }, text: progressText(scan) }),
    h("button", { type: "button", class: "btn btn-small btn-emergency", disabled: stopping ? "" : null, dataset: { focusKey: "holdings-card-scan-stop" },
      onclick: () => onStop?.() }, stopping ? "停止中…" : "停止"));
}

/** Per-second tick: refresh only the progress line in place (no panel rebuild, so icons never flicker). */
export function updateCardScanProgress(root, scan) {
  const line = root?.querySelector?.("[data-card-scan-line]");
  if (line) line.textContent = progressText(scan);
  return Boolean(line);
}

/** Last-result note under the button (plain reason; also surfaces cross-restart pending_resume when idle). */
export function cardScanResultNote(scan) {
  if (!scan) return null;
  const pending = scan.pending_resume;
  if (scan.state !== "finished") {
    if (pending && Number.isInteger(pending.cards_read) && pending.cards_read > 0) {
      const scope = resumeScopeSummary(pending);
      return closableNote(h("p", { class: "card-scan-note small tone-warning", role: "status", dataset: { cardScanNote: "pending_resume" } },
        jaText(`上次未扫完：已读 ${pending.cards_read} 张${scope ? `（${scope}）` : ""}，点「扫描持有卡」可续扫。`)),
      `card-resume:${pending.cards_read}:${scope}`, { keep: true });
    }
    return null;
  }
  const cards = Number.isInteger(scan.cards) ? `读到 ${scan.cards} 张` : "";
  const reason = reasonText(scan.reason);
  const canResume = Boolean(pending && Number.isInteger(pending.cards_read) && pending.cards_read > 0);
  // what the read left behind: imported, kept for 续扫, or nothing (stopped before the first page, or a TE read)
  const kept = scan.imported === true ? `已读部分已保存${cards ? `（${cards}）` : ""}` : canResume ? "已读进度已保存" : "";
  const stop = kept ? `${kept}${canResume ? "，点「扫描持有卡」可续扫" : ""}。` : "";
  let text;
  let tone = "warning";
  if (scan.outcome === "scanned" && scan.imported === true) {
    const unc = Number.isInteger(scan.unconfirmed) && scan.unconfirmed >= 0 ? scan.unconfirmed : 0;
    text = Number.isInteger(scan.cards) ? `扫描完成，读取 ${scan.cards} 张，待确认 ${unc} 张` : "扫描完成";
    tone = "success";
  }
  else if (scan.outcome === "scanned") text = `上次扫描已读完，但未导入：${reason || "导入文件不可用"}。`;
  else if (scan.outcome === "uncertain") text = `上次扫描结果不确定：${reason || "进程被终止"}。请在游戏中核对；结果未导入。`;
  else if (scan.outcome === "stopped") text = `上次扫描已停止：${reason || "已停止"}。${stop}`;
  else if (scan.outcome === "partial") text = `上次扫描未读完：${reason || "原因未知"}。${stop || "可再扫一次。"}`;
  else text = `上次扫描失败：${reason || "原因未知"}。${canResume ? "已保存此前进度，可续扫。" : "结果未导入。"}`;
  const tabs = Array.isArray(scan.tabs) && scan.outcome !== "scanned"
    ? scan.tabs.filter((t) => TAB_TEXT[t?.tab]).map((t) => `${TAB_TEXT[t.tab]}${t.complete ? "已读完" : `读到 ${Number.isInteger(t.accepted) ? t.accepted : 0} 格`}`).join("，") : "";
  const usedCats = Array.isArray(pending?.categories) && pending.categories.length > 0 && pending.categories.every((c) => CATEGORY_LABEL[c])
    ? ` · 筛选：${pending.categories.map((c) => CATEGORY_LABEL[c]).slice(0, 3).join("、")}${pending.categories.length > 3 ? "等" : ""}` : "";
  const restoreTip = scan.outcome !== "scanned" && Array.isArray(pending?.categories) && pending.categories.length > 0
    ? "（若游戏内仍开着筛选，请点「リセット（重置）→ 決定（确定）」恢复）" : "";
  return closableNote(h("p", { class: `card-scan-note small tone-${tone}`, role: "status", dataset: { cardScanNote: scan.outcome || "" } },
    jaText(text), tabs ? jaText(`（${tabs}）`) : null, usedCats && scan.outcome !== "scanned" ? jaText(usedCats) : null,
    restoreTip ? jaText(restoreTip) : null), `card:${scan.finished_seq ?? ""}:${scan.outcome || ""}`);
}
