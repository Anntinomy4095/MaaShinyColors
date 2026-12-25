// Produce 结束弹窗（2026-12-24 定稿）：结果、获得的书与 EX 技能；奖励页还停在游戏里时提示去领取。
// 数据是 agent/core/produce_end.py 的 summary_payload。只显示：没有读到的项目整项不出现，也不发任何宿主请求。
// Pure helpers first (node-tested), then DOM. Styles: styles/produce-end.css, linked on first use (CSP 'self').
import { h, icon, nextId, jaText, formatNumber } from "./dom.js";
import { inWebView, loadLocal, saveLocal } from "./bridge.js";
import { badgeIcon, rankIconKey, attrIconKey } from "./game-assets.js";
import { bookCover } from "./idol-art.js";
import { snapIdol, snapTitle, wantedHits } from "./knowhow-data.js";
import { play } from "./motion.js";

const STYLE_HREF = "styles/produce-end.css";
export const EX_TIERS = ["bronze", "silver", "gold", "rainbow"];
export const EX_TIER_LABEL = { bronze: "铜", silver: "银", gold: "金", rainbow: "虹" };
const RANKS = ["F", "F+", "E", "E+", "D", "D+", "C", "C+", "B", "B+", "A", "A+", "S", "S+", "SS", "SS+"];
const STATS = [["vo", "Vo"], ["da", "Da"], ["vi", "Vi"], ["me", "Me"]];
const SCENARIO = { wing: "W.I.N.G.", halo: 'say "Halo"' };

const str = (v, max = 80) => (typeof v === "string" && v.trim() ? v.trim().slice(0, max) : null);
const int = (v) => (Number.isInteger(v) && v >= 0 ? v : null);

/** Whitelisted copy of a produce-end payload (display only; it carries no action). Unknown -> null. */
export function cleanEndPayload(raw) {
  if (!raw || typeof raw !== "object" || raw.version !== 1 || !raw.summary || typeof raw.summary !== "object") return null;
  const s = raw.summary;
  const stats = {};
  for (const [key] of STATS) {
    if (int(s.stats?.[key]) !== null) stats[key] = s.stats[key];
  }
  const ex = (Array.isArray(s.ex_skills) ? s.ex_skills : []).slice(0, 20).filter((e) => e && typeof e === "object").map((e) => ({
    name: str(e.name), tier: EX_TIERS.includes(e.tier) ? e.tier : null,
    target: e.target === "produce" || e.target === "support" ? e.target : null, idol: snapIdol(str(e.idol, 40)),
  }));
  const books = (Array.isArray(s.knowhow_books) ? s.knowhow_books : []).slice(0, 10).filter((b) => b && typeof b === "object").map((b) => ({
    name: snapTitle(str(b.name)), level: Number.isInteger(b.level) && b.level >= 1 && b.level <= 6 ? b.level : null,
    idol: snapIdol(str(b.idol, 40)), protected: b.protected === true,
    rows: (Array.isArray(b.rows) ? b.rows : []).filter((r) => r && str(r.name, 40)).slice(0, 12).map((r) => ({ name: str(r.name, 40), level: int(r.level) })),
    count: Number.isInteger(b.count) && b.count >= 1 && b.count <= 9 ? b.count : 1,
  }));
  return {
    scenario: s.scenario === "halo" ? "halo" : "wing", won: s.wing_won === true,
    rank: RANKS.includes(s.rank) ? s.rank : null, finalFans: int(s.final_fans), stats, ex, books, trueEnd: s.true_end === true,
    stopReason: str(raw.stop_reason, 60),
    // ANN-29: parts of 獲得報酬 Maa could not read; the run stayed on the page instead of pressing OK.
    rewardMissing: (Array.isArray(raw.reward_missing) ? raw.reward_missing : []).filter((m) => typeof m === "string" && /^[a-z0-9_]{1,40}$/.test(m)).slice(0, 12),
  };
}

const MISSING_LABEL = { ex_skills: "Exスキル 列表", ex_rows_partial: "Exスキル 列表（未读全）", knowhow_books: "ノウハウブック 数量" };

/** "第 2 本书" / "第 3 本书的保護" ... for the reward parts Maa could not read (pure). */
export function missingText(code) {
  if (MISSING_LABEL[code]) return MISSING_LABEL[code];
  const m = /^book_(\d+)(?:_(rows_partial|protect))?$/.exec(code);
  if (!m) return code;
  return `第 ${m[1]} 本ノウハウブック${m[2] === "protect" ? "的「保護」" : m[2] === "rows_partial" ? "（内容未读全）" : ""}`;
}

/** 奖励页还停在游戏里：交给用户查看（produce_end_review），或有内容没读完。 */
export const rewardWaiting = (clean) => Boolean(clean && (clean.stopReason === "produce_end_review" || clean.rewardMissing.length));

function ensureStyles() {
  if (typeof document === "undefined" || document.querySelector(`link[href="${STYLE_HREF}"]`)) return;
  document.head.append(h("link", { rel: "stylesheet", href: STYLE_HREF }));
}

// ---- DOM ---------------------------------------------------------------------------------------------------------
const wan = (n) => (n >= 1e4 ? `${(n / 1e4).toFixed(1)}万` : formatNumber(n));

function bookView(b, wanted) {
  const hit = wanted.length > 0 && wantedHits(b, wanted).length > 0;
  return h("div", { class: "end-book" }, bookCover(b.idol),
    h("div", {}, h("div", { class: "end-book-name" }, h("b", { lang: "ja" }, b.idol || b.name || "ノウハウブック"), b.count > 1 ? h("span", { class: "num" }, `×${b.count}`) : null,
      hit ? h("span", { class: "tag ok" }, "命中目标") : null, b.protected ? h("span", { class: "tag" }, "已锁定") : null),
    b.rows.length ? h("div", { class: "end-rows" }, b.rows.map((r) => h("span", {}, jaText(r.name), h("b", { class: "num" }, r.level === null ? "—" : String(r.level)))))
      : h("span", { class: "dim" }, b.level ? `最高 Lv.${b.level}` : "条目未读")));
}

/** 金、虹单独列出，其余收起。 */
function exView(list) {
  const best = list.filter((e) => e.tier === "rainbow" || e.tier === "gold"), rest = list.filter((e) => !best.includes(e)), name = (e) => jaText(e.name || "名称未读");
  return h("div", { class: "end-ex" }, best.map((e) => h("div", { class: `end-best is-${e.tier}` }, h("b", {}, EX_TIER_LABEL[e.tier]), h("span", {}, name(e)))),
    rest.length ? h("details", {}, h("summary", {}, best.length ? "其余 EX 技能" : "EX 技能", h("b", { class: "num" }, String(rest.length)), icon("chevron", { size: 16 })),
      h("div", { class: "end-rest" }, rest.map((e) => h("span", {}, name(e))))) : null);
}

/** 弹窗内容（标题行、内容、操作栏）；close / onLibrary 由调用方给出。 */
export function endView(clean, { titleId = "end-title", wanted = [], close = null, onLibrary = null, past = false } = {}) {
  const plus = clean.rank?.endsWith("+") && !/^S\+$/.test(clean.rank);
  const badge = clean.rank ? badgeIcon(rankIconKey(clean.rank), { size: 52, decorative: true }) : null;
  const rank = clean.rank ? h("span", { class: "end-rank", role: "img", "aria-label": `总合评价 ${clean.rank}` }, badge || h("b", { class: "end-rank-text" }, clean.rank), badge && plus ? h("b", {}, "+") : null) : null;
  const todo = past || !rewardWaiting(clean) ? null : h("p", { class: "end-todo" }, h("b", {}, "奖励待领取"),
    h("span", {}, clean.rewardMissing.length ? jaText(`未读完：${clean.rewardMissing.map(missingText).join("、")}`) : "在游戏里按 OK"));
  const stats = STATS.filter(([k]) => k in clean.stats);
  return [h("div", { class: "end-head" }, rank,
    h("div", {}, h("h2", { id: titleId, class: "dialog-title" }, `${SCENARIO[clean.scenario]} ${clean.won ? "优胜" : "已结束"}`),
      h("div", { class: "end-sub" }, clean.trueEnd ? h("span", { class: "tag te" }, "True End") : null, clean.finalFans === null ? null : h("span", { class: "num" }, `粉丝 ${wan(clean.finalFans)}`))),
    h("button", { class: "icon-btn", type: "button", "aria-label": "关闭", title: "关闭", onclick: close }, icon("close", { size: 16 }))),
  h("div", { class: "dlg-body" }, todo,
    stats.length ? h("div", { class: "end-stats" }, stats.map(([k, t]) => h("div", {}, badgeIcon(attrIconKey(k), { size: 20, label: t }) || h("span", { class: "dim" }, t), h("b", { class: "num" }, String(clean.stats[k]))))) : null,
    clean.books.map((b) => bookView(b, wanted)), clean.ex.length ? exView(clean.ex) : null),
  h("div", { class: "dlg-foot" }, clean.books.length && onLibrary ? h("button", { type: "button", class: "btn", onclick: onLibrary }, "查看书库") : null,
    h("button", { type: "button", class: "btn btn-primary", onclick: close }, "确定"))];
}

/** result：loadEndResult 的一份结算，关闭后记为已看过。past：不是刚结束的一局，不再提示去游戏里领取。 */
export function openProduceEnd({ result, wanted = [], onLibrary = null, past = false }) {
  const clean = cleanEndPayload(result?.payload);
  if (!clean) return null;
  ensureStyles();
  document.querySelectorAll("dialog.end").forEach((el) => el.remove());
  const titleId = nextId("pe");
  const dialog = h("dialog", { class: "dialog dlg end", "aria-labelledby": titleId, dataset: { framed: "1" } });
  const close = () => { if (result.writtenAt) saveLocal(SEEN_KEY, result.writtenAt); dialog.close(); dialog.remove(); };
  dialog.append(...endView(clean, { titleId, wanted: Array.isArray(wanted) ? wanted : [], past, close, onLibrary: onLibrary ? () => { close(); onLibrary(); } : null }));
  dialog.addEventListener("cancel", (event) => { event.preventDefault(); close(); });
  document.body.append(dialog);
  dialog.showModal();
  dialog.querySelector(".btn-primary").focus();
  play(dialog.querySelector(".end-rank"), [{ transform: "scale(.5) rotate(-12deg)", opacity: 0 }, { transform: "scale(1.08)", opacity: 1, offset: .7 }, { transform: "none" }], { duration: 420, delay: 80 });
  dialog.querySelectorAll(".end-book .tome-img").forEach((el, i) => play(el, [{ transform: "translateY(8px) rotate(6deg)", opacity: 0 }, { transform: "none", opacity: 1 }], { duration: 320, delay: 200 + i * 60 }));
  return dialog;
}

// ---- real end result (ANN-29): tools/ui_engine.py writes ui/game-assets/produce-end-last.js after a W.I.N.G. run --
/** {writtenAt, payload} of the last W.I.N.G. end summary, or null (cleaned; display only). */
export function cleanEndResult(data) {
  if (!data || typeof data !== "object" || typeof data.written_at !== "string" || Number.isNaN(Date.parse(data.written_at))) return null;
  return cleanEndPayload(data.payload) ? { writtenAt: data.written_at, payload: data.payload } : null;
}

/** The end result written by the run that started at `since` (ISO), or null. Reads the module fresh each time. */
export async function loadEndResult(since) {
  try {
    const module = await import(`../game-assets/produce-end-last.js?t=${Date.now()}`);
    const result = cleanEndResult(module.default);
    if (!result) return null;
    return !since || Date.parse(result.writtenAt) >= Date.parse(since) - 5000 ? result : null;
  } catch {
    return null;
  }
}

const SEEN_KEY = "sc-ui-end-seen";
const SEEN_DAYS = 7;
/** 要不要补弹：最近一周内、上次关闭的不是这一份。从没记过（刚更新到这一版）时只补两天内的。 */
export function endUnseen(result, seen, now = Date.now()) {
  if (!result || result.writtenAt === seen) return false;
  const age = now - Date.parse(result.writtenAt);
  return age >= 0 && age <= (seen ? SEEN_DAYS : 2) * 86400e3;
}
/** 打开面板时：上一局的结算还没看过就给出，否则 null。 */
export async function unseenEndResult() {
  const result = await loadEndResult(null);
  return endUnseen(result, loadLocal(SEEN_KEY)) ? result : null;
}

// ---- preview (mock bridge only): ?open=produce-end -------------------------------------------------------------
function whenReady(fn) {
  const root = document.documentElement;
  if (root.dataset.ready === "true") { fn(); return; }
  const observer = new MutationObserver(() => {
    if (root.dataset.ready === "true") { observer.disconnect(); fn(); }
  });
  observer.observe(root, { attributes: true, attributeFilter: ["data-ready"] });
}

export function maybeOpenPreview() {
  if (typeof window === "undefined" || typeof MutationObserver === "undefined" || inWebView()) return;
  const open = new URLSearchParams(window.location.search).get("open");
  if (open !== "produce-end" && open !== "produce-end-plain") return;
  whenReady(async () => {
    const { SAMPLE_END_PAYLOAD, PLAIN_END_PAYLOAD } = await import("../fixtures/produce-end-sample.js");
    openProduceEnd({ result: { payload: open === "produce-end" ? SAMPLE_END_PAYLOAD : PLAIN_END_PAYLOAD }, wanted: [{ name: "Vocal上限++" }], onLibrary: () => {} });
  });
}
