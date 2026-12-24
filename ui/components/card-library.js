import { h, formatTime } from "./dom.js";
import { cardScanGate, gateTitle, openCardScanConfirm } from "./card-scan.js";

const count = (value) => Number.isInteger(value) && value >= 0 ? value : 0;
const STEPS = { connect: "连接数据源", verify: "核对本地资料", prepare: "整理卡牌资料", build: "生成卡图列表", publish: "同步卡图" };
const STATES = ["idle", "running", "done", "partial", "paused", "failed", "stopped"];
// 2026-12-15: about one card detail per second from the community source; card art comes in parallel from its CDN
const DETAIL_SECONDS = 1.15;
const ICON_WEIGHT = 0.2;   // one picture costs about a fifth of a detail; the overall percent follows time, not files

/** Public card data is separate from the player's inventory and levels. */
export function cardLibraryModel(host) {
  const raw = host?.card_library || {};
  const last = raw.last && typeof raw.last === "object" ? raw.last : null;
  const state = STATES.includes(raw.state) ? raw.state : "idle";
  const busy = state === "running";
  return {
    supported: raw.supported === true, state, busy, phase: raw.phase, auto: raw.auto === true,
    catalogDone: count(raw.catalog_done), catalogTotal: count(raw.catalog_total),
    itemsDone: count(raw.items_done), itemsTotal: count(raw.items_total),
    updated: count(raw.updated_cards), total: count(raw.total_cards),
    updatedIcons: count(raw.updated_icons), totalIcons: count(raw.total_icons),
    iconsReady: raw.icons_ready === true,
    ownedKnown: busy ? raw.owned_known === true : last?.owned_known === true,
    ownedReady: busy ? raw.owned_ready === true : last?.owned_ready === true,
    ownedDone: count(raw.owned_done), ownedTotal: busy ? count(raw.owned_total) : count(last?.owned_total),
    restDone: count(raw.rest_done), restTotal: count(raw.rest_total),
    eta: count(raw.eta_s), retryIn: count(raw.retry_in), pausing: raw.pausing === true,
    retryNetwork: raw.retry_kind === "network", step: raw.step,
    verifyDone: count(raw.verify_done), verifyTotal: count(raw.verify_total),
    attempt: count(raw.attempt), attempts: count(raw.attempts),
    resumable: raw.resumable === true,
    todo: cardLibraryTodo(host),
    error: raw.error, errorDetail: typeof raw.error_detail === "string" ? raw.error_detail : "",
    cards: count(last?.local_cards), last,
  };
}

/** 「剩余约 3 分钟」 from seconds; nothing in the last minute. */
export function etaText(seconds) {
  if (!(seconds >= 60)) return "";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `剩余约 ${minutes} 分钟`;
  const rest = minutes % 60;
  return `剩余约 ${Math.floor(minutes / 60)} 小时${rest ? ` ${rest} 分` : ""}`;
}

/**
 * Download parts for the percent and the capability list (2026-12-15): 卡图, owned cards' details, the rest.
 * Not shown as steps; one overall bar carries the progress. Owned cards are unknown until a scan or import.
 */
export function cardLibraryParts(model) {
  const last = model.last || {};
  const running = model.busy;
  const iconsTotal = running ? model.totalIcons : count(last.icons_total);
  // an icon the CDN does not have (404, e.g. 1040020080) counts as handled: it never blocks the step
  const iconsDone = running ? model.updatedIcons
    : Math.min(iconsTotal, count(last.icons_present) + count(last.icons_missing_upstream));
  const catalog = count(last.catalog_cards);
  const restTotal = running ? model.restTotal : Math.max(0, catalog - model.ownedTotal);
  const restDone = running ? model.restDone
    : last.cards_complete === true ? restTotal : Math.max(0, Math.min(restTotal, model.cards - (model.ownedReady ? model.ownedTotal : 0)));
  const ownedDone = running ? model.ownedDone : model.ownedReady ? model.ownedTotal : 0;
  const iconsComplete = running ? model.iconsReady : iconsTotal > 0 && iconsDone >= iconsTotal;
  return {
    icons: { done: iconsDone, total: iconsTotal, complete: iconsComplete },
    owned: { done: ownedDone, total: model.ownedTotal, known: model.ownedKnown },
    rest: { done: restDone, total: restTotal },
  };
}

/** Overall percent, weighted by time: pictures are fast, details are about one per second. */
export function cardLibraryPercent(parts) {
  const { icons, owned, rest } = parts;
  const total = icons.total * ICON_WEIGHT + owned.total + rest.total;
  if (!total) return 0;
  return Math.min(100, Math.floor(((icons.done * ICON_WEIGHT + owned.done + rest.done) / total) * 100));
}

/** 2026-11-23 (user): 自动挖矿 needs the card details (skills, stats). 2026-12-15: ready as soon as the owned cards'
 * details are in (they are fetched first); minutes estimates the time until then at about one detail per second. */
export function cardDetailsStatus(host) {
  const model = cardLibraryModel(host);
  const complete = model.last?.cards_complete === true && model.cards > 0;
  const ownedReady = model.ownedReady && model.ownedTotal > 0 && (model.busy || model.cards > 0);
  const ready = complete || ownedReady;
  const details = ["owned", "rest", "cards"].includes(model.phase);
  const useOwned = model.ownedKnown && model.ownedTotal > 0;
  const updated = details ? (useOwned ? model.ownedDone : model.updated) : 0;
  const total = details ? (useOwned ? model.ownedTotal : model.total || model.restTotal) : 0;
  const left = model.busy && details && total ? Math.max(0, total - updated) : null;
  const minutes = left !== null ? Math.max(1, Math.ceil((left * DETAIL_SECONDS) / 60)) : 30;
  return { ready, busy: model.busy, updated, total, minutes, phase: details ? "cards" : model.phase };
}


const ERROR_HEAD = { network: "网络中断 · 进度已保存", stalled: "下载停滞 · 进度已保存" };

/** 「2026-12-08」 → 「12-08」. */
function snapshotDate(last) {
  const raw = typeof last?.latest_release === "string" ? last.latest_release : "";
  const match = /^\d{4}-(\d{2}-\d{2})/.exec(raw);
  return match ? match[1] : "";
}

/** 「2 张新卡、1 张缺图」: what the next update has to do, from the start-up check or the last run; "" = nothing known. */
export function cardLibraryTodo(host) {
  const todo = host?.card_library?.todo;
  return [["new", "张新卡"], ["changed", "张有变动"], ["details", "张缺资料"], ["icons", "张缺图"]]
    .filter(([key]) => count(todo?.[key])).map(([key, label]) => `${count(todo[key])} ${label}`).join("、");
}

/** 「核对本地资料 800/1546」 / 「连接数据源 · 第 2/3 次」: the current step where no bar moves; "" when a bar or count shows it. */
export function cardLibraryStep(model) {
  const label = STEPS[model.step] || "";
  const counted = model.step === "verify" && model.verifyTotal ? `${label} ${model.verifyDone}/${model.verifyTotal}` : label;
  const attempt = model.attempt > 1 && model.attempts ? `第 ${model.attempt}/${model.attempts} 次` : "";
  return [counted, attempt].filter(Boolean).join(" · ");
}

/**
 * One state card (user 2026-12-16): kind, head (short status right of the title), action, bars (two labelled bars or null),
 * line (one small line), percent/eta (for the summary). Complete and idle: no bars, line = 「1538 张 · 截至 12-08」.
 */
export function cardLibraryCard(model) {
  const parts = cardLibraryParts(model);
  const last = model.last;
  const complete = last?.cards_complete === true;
  const percent = cardLibraryPercent(parts);
  const update = complete && model.busy;
  // On an incremental run the catalogue includes cached cards. Only the pending batch measures downloads.
  const fullTotal = parts.owned.total + parts.rest.total;
  const showFull = !update && fullTotal > 0;
  const detailTotal = showFull ? fullTotal : model.total;
  const detailDone = showFull ? parts.owned.done + parts.rest.done : model.updated;
  const barsFor = () => {
    const bars = {};
    if (!update || model.phase === "icons") {
      bars.icons = { label: "卡图", done: parts.icons.done, total: parts.icons.total, complete: parts.icons.complete };
    }
    if (!update || model.phase !== "icons") {
      bars.data = { label: "卡牌资料", done: detailDone, total: detailTotal,
        text: detailTotal ? `${detailDone}/${detailTotal}` : "等待中" };
    }
    return bars;
  };
  const withHint = (card) => ({ ...card, hint: card.bars?.icons?.complete && !complete });
  if (model.busy) {
    const notice = model.pausing ? "正在暂停…" : model.retryIn
      ? model.retryNetwork ? `连接失败，${model.retryIn} 秒后重试` : "数据源繁忙，稍后自动继续" : "";
    const step = cardLibraryStep(model);
    if (model.phase === "catalog" || model.phase === "items") {
      const items = model.phase === "items";
      const label = items ? "道具图标" : "卡牌目录";
      const done = items ? model.itemsDone : model.catalogDone;
      const total = items ? model.itemsTotal : model.catalogTotal;
      const head = items ? "更新道具图标…" : total && update ? "更新卡牌目录…" : update ? "检查更新…" : "检查卡牌列表…";
      return { kind: items ? "updating" : "checking", head: notice || head, action: "pause",
        line: step || (total ? `${label} ${done}/${total}` : ""), percent: null, bars: null, hint: items && model.iconsReady };
    }
    const eta = etaText(model.eta);
    const head = notice || `${update ? "更新中" : "下载中"}${eta ? ` · ${eta}` : ""}`;
    const bars = barsFor();
    if (update) {
      // Pictures and details are counted apart, so one percent would fall back between them: name the step or its count.
      const bar = bars.icons || bars.data;
      const summary = notice || step || (bar.total ? `${bar.label} ${bar.done}/${bar.total}` : head);
      return { kind: "updating", head, line: step, summary, percent: null, eta, action: "pause", bars };
    }
    const shown = !showFull && detailTotal ? Math.floor(100 * detailDone / detailTotal) : percent;
    return withHint({ kind: "downloading", head, line: step, percent: Math.min(99, shown), eta, action: "pause", bars });
  }
  const date = snapshotDate(last);
  const base = `${model.cards} 张${date ? ` · 截至 ${date}` : ""}`;
  // An interrupted check leaves a complete library usable: show its count, and only the pictures still missing.
  const interrupted = model.state === "paused" ? "已暂停" : model.state === "stopped" ? "已停止"
    : model.state === "failed" ? { network: "网络中断", stalled: "下载停滞" }[model.error] : "";
  if (complete && interrupted) {
    const missing = parts.icons.total > 0 && !parts.icons.complete;
    return { kind: model.state, head: interrupted, line: base, percent: null, action: missing ? "resume" : model.state === "failed" ? "retry" : "update",
      bars: missing ? { icons: { label: "卡图", ...parts.icons } } : null };
  }
  if (model.state === "paused") return withHint({ kind: "paused", head: "已暂停 · 进度已保存", line: "", percent, action: "resume", bars: barsFor() });
  if (model.state === "stopped") return withHint({ kind: "stopped", head: "已停止 · 已下载的保留", line: "", percent, action: last ? "resume" : "update", bars: barsFor() });
  if (model.error === "publish_failed") return { kind: "failed", head: "卡牌数据已保存，卡选择列表未更新", line: "", percent: null, action: "retry", bars: null };
  if (model.state === "failed") {
    const resumable = model.resumable && ERROR_HEAD[model.error];
    if (resumable) {
      // pictures and details already show where they stopped in their bars
      const stage = { catalog: "卡牌目录", items: "道具图标" }[last?.failed_phase];
      const line = model.error === "network" && stage ? `中断于${stage}` : "";
      return withHint({ kind: "failed", head: ERROR_HEAD[model.error], line, percent, action: "resume", bars: barsFor() });
    }
    const head = model.error === "python_env_missing" ? "找不到更新程序，请重新解压完整应用"
      : model.error === "timeout" ? "下载超时，进度已保存" : model.errorDetail ? `更新未完成：${model.errorDetail}` : "更新未完成";
    return { kind: "failed", head, line: "", percent: null, action: model.resumable ? "resume" : "retry", bars: null };
  }
  if (!last && model.iconsReady) {
    return { kind: "installed", head: "卡图已安装", line: "", percent: null, action: "update", bars: null };
  }
  if (!last) return { kind: "fresh", head: "未下载", line: "", percent: null, action: "update", bars: null };
  // Every other card is in: these the source could not serve this time, and the next update asks again.
  if (!complete && count(last.skipped_cards) && count(last.skipped_cards) === count(last.remaining_cards)) {
    return { kind: "done", head: `${last.skipped_cards} 张明细未取得`, line: base, percent: null, action: "update", bars: null };
  }
  if (!complete) return withHint({ kind: "paused", head: "进度已保存", line: "", percent, action: "resume", bars: barsFor() });
  const checked = model.state === "done" || model.state === "partial";
  const added = count(last.added_cards);
  const issue = count(last.icons_failed) || last.icons_stopped === true
    ? (last.icons_stopped ? "部分图片未下载，可再次更新补图" : `${count(last.icons_failed)} 张图片未下载，可再次更新补图`) : "";
  const itemIssue = count(last.items_failed) ? `${last.items_failed} 个道具图标未下载` : "";
  const extra = [issue, itemIssue].filter(Boolean).join(" · ") || (checked && (added || count(last.changed_cards)) ? `新增 ${added} 张 · 更新 ${count(last.changed_cards)} 张` : "");
  const uptodate = checked && !issue && !itemIssue && !model.todo && last.status === "unchanged";
  const status = last.catalog_check === "recent" ? "未发现新卡" : "已是最新";
  const todo = !issue && !itemIssue && model.todo ? `待更新：${model.todo}` : "";
  return { kind: uptodate ? "uptodate" : "done", head: uptodate ? status : todo, todo: Boolean(todo), line: extra ? `${base} · ${extra}` : base, percent: null, action: "update", bars: null };
}

export function cardLibrarySummary(model) {
  const card = cardLibraryCard(model);
  if (model.busy) {
    const eta = card.eta;
    return card.percent === null ? card.summary || card.line || card.head : `${card.percent}%${eta ? ` · ${eta}` : ""}`;
  }
  if (card.kind === "installed") return card.head;
  if (card.kind === "fresh") return "未下载";
  if (card.kind === "paused") return "已暂停";
  if (card.kind === "stopped") return "已停止";
  if (card.kind === "failed") return model.resumable ? "已中断" : "更新失败";
  return `本地 ${model.cards} 张${card.todo ? ` · ${card.head}` : ""}`;
}

/** Same look as common.js meter (pink; green when complete); kept local so this module loads without custom elements. */
function meter(done, total) {
  const ratio = total ? Math.max(0, Math.min(1, done / total)) : 0;
  const bar = h("span", { class: `meter${total && done >= total ? " is-done" : ""}`, "aria-hidden": "true" }, h("span", { class: "meter-fill" }));
  if (bar.firstChild.style) bar.firstChild.style.width = `${Math.round(ratio * 100)}%`;
  return bar;
}

function barRow(key, bar, text, complete) {
  return h("div", { class: `cl-bar${complete ? " is-complete" : ""}`, dataset: { bar: key } },
    h("span", { class: "cl-bar-name small", text: bar.label }),
    meter(bar.done, bar.total),
    h("span", { class: "cl-bar-count small num", text: `${complete ? "✓ " : ""}${text}` }));
}

export function cardLibraryView(state, actions) {
  const model = cardLibraryModel(state.host);
  const card = cardLibraryCard(model);
  const supported = model.supported;
  const gate = cardScanGate(state.policy, state.host);
  const checkedAt = model.last?.checked_at;
  const scanButton = h("button", { type: "button", class: "btn btn-small btn-text", disabled: gate.ready ? null : "", title: gateTitle(gate),
    dataset: { focusKey: "card-library-scan" },
    onclick: () => { if (gate.ready) openCardScanConfirm({ onConfirm: (options) => actions.cardScanStart?.(options), pendingResume: state.host?.card_scan?.pending_resume || null }); } }, "去扫描");
  let button;
  if (card.action === "pause") {
    button = h("button", { type: "button", class: "btn btn-small", disabled: model.pausing ? "" : null,
      title: "当前请求结束后暂停，已下载的保留", dataset: { focusKey: "card-library-pause" },
      onclick: () => actions.cardLibraryPause?.() }, model.pausing ? "正在暂停" : "暂停");
  } else if (card.action === "resume") {
    button = h("button", { type: "button", class: "btn btn-small btn-primary", disabled: !supported ? "" : null,
      title: "从已保存的进度继续", dataset: { focusKey: "card-library-resume" }, onclick: () => actions.cardLibraryResume?.() }, "继续");
  } else {
    const first = card.kind === "fresh";
    button = h("button", { type: "button", class: `btn btn-small${first || card.todo ? " btn-primary" : ""}`, disabled: !supported ? "" : null,
      title: !supported ? "需要更新程序" : first ? "下载公开卡牌数据与图片（不含持有卡、Lv、凸），约 35 分钟，可暂停"
        : "检查新卡并补齐缺少的资料和图片",
      dataset: { focusKey: "card-library-update" }, onclick: () => actions.cardLibraryUpdate?.() },
    first ? "下载" : card.action === "retry" ? "重试" : "更新");
  }
  const { icons, data } = card.bars || {};
  return h("div", { class: `card-library is-${card.kind}`, dataset: { state: card.kind } },
    h("div", { class: "cl-head" },
      h("span", { class: "cl-title", text: "卡牌数据" }),
      card.head ? h("span", { class: "cl-status small muted", role: "status", text: card.head }) : null,
      h("span", { class: "grow" }),
      button),
    icons ? barRow("icons", icons, icons.total ? `${icons.done}/${icons.total}` : "准备中", icons.complete) : null,
    data ? barRow("data", data, data.text, false) : null,
    card.hint ? h("p", { class: "cl-hint small muted" }, "卡图已就绪，可扫描持有卡 ", scanButton) : null,
    card.line ? h("p", { class: "cl-line small muted", text: card.line }) : null,
    checkedAt && !model.busy && card.kind !== "fresh" ? h("p", { class: "cl-line small muted", text: `最近检查：${formatTime(checkedAt)}` }) : null);
}
