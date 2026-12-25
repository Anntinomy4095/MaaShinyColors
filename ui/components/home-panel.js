// 主页 tab（2026-12-24 定稿）：自上而下为 今日日常（操作卡）、提醒、资源与进度、本周、生日，400×788 一屏放完。
// 只有「开始日常 / 继续剩余任务」会启动运行（与任务页的「开始」同一条 actions.startAll，检查项相同）；其余按钮只切换页面、
// 修改设置或收起提醒。本页不发送游戏操作，也不消耗资源。
import { h, glyph, symBtn, jaText, clear, formatNumber, relativeTime, formatTime } from "./dom.js";
import { gameDay } from "./store.js";
import { readingItemKey } from "./game-assets.js";
import { taskIcon, act } from "./task-icons.js";
import { taskName, taskShown, devRunMode, startBlockers, RESOURCE_TASK } from "./display.js";
import { attentionItems, liveTodayStatuses, liveStartProblems, dailyDefinition, dailyPlanProgress, nextRollover, resetText, stoppedAt } from "./daily-panel.js";
import { holdingRows, loadHoldings, compactNumber, autoApplyHoldings } from "./resource-panel.js";
import { cardEntries, loadAuto, loadDeclined } from "./resource-cards.js";
import { lastReadSummary, readAge } from "./resource-update.js";
import { ownedCards } from "./team-store.js";
import { cardDetailsStatus } from "./card-library.js";
import { isOwnRun } from "./own-runs.js";
import { scheduleLine } from "./schedule.js";
import { noteKey, openNotes } from "./acks.js";
import { noticeCard, noticeRow } from "./notice-card.js";
import { liveModel } from "./live-panel.js";
import { play, glint } from "./motion.js";
import { chibi, face, idolColor, resArt, penlight } from "./idol-art.js";
import { nextBirthday, daysLeft } from "./idol-birthdays.js";
import { loadWeekLog, saveWeekLog, weekMarks, producedThisWeek } from "./week-log.js";
import { passiveGachaHint, gachaReminder, passiveMissionPages, weeklyProduceFromMissions, dailyMissionSummary, weeklyMissionSummary, passiveBusinessStatus, businessSummary, weeklyProduceNudge, passiveEventHints, eventOffer } from "./passive-readings.js";

const WEEKDAY = ["日", "一", "二", "三", "四", "五", "六"];
/** The counters read from the game; 主页 shows Fes 参加权 and 体力, 资源 shows all four. */
export const HOME_COUNTERS = [
  { id: "fes", label: "Fes 参加权" }, { id: "stamina", label: "体力" }, { id: "money", label: "マニー" }, { id: "jewel", label: "ジュエル" },
];

// The local scan files (item counts, card readings) load once per page; the newest home panel re-renders when they arrive.
let holdings = null;
let holdingsLoading = null;
let lastPanel = null;

/**
 * Newest observed value per home counter (pure): the holding row (scan / engine) or the matching reading, whichever is newer.
 * Unseen counters stay `count: null` (未观测), never 0.
 */
export function homeCounters(state, rows) {
  const byId = Object.fromEntries((rows || []).map((r) => [r.id, r]));
  return HOME_COUNTERS.map(({ id, label }) => {
    const row = byId[id];
    const reading = (state?.readings || []).find((r) => readingItemKey(r) === id && r.value !== null && r.value !== undefined && r.observed_at);
    const picks = [
      row && row.count !== null && row.count !== undefined ? { count: row.count, max: row.max ?? null, at: row.observedAt || null, source: row.source || "" } : null,
      reading ? { count: reading.value, max: reading.max ?? null, at: reading.observed_at, source: reading.source || "" } : null,
    ].filter(Boolean).sort((a, b) => (Date.parse(b.at || 0) || 0) - (Date.parse(a.at || 0) || 0));
    const pick = picks[0] || null;
    return { id, label, count: pick ? pick.count : null, max: pick?.max ?? null, at: pick?.at || null, source: pick?.source || "" };
  });
}

/** Cards whose reading is too uncertain to auto-apply (or conflicts with what the user entered): the 资源 queue size. */
export function cardsToConfirm(entries) {
  return (entries || []).filter((e) => e.status === "conflict" || (e.status === "pending" && !e.high)).length;
}

/** Weekly facts (pure): 营业 remaining time, 日常 X/5, 周常 X/6, plus Produce 周常 count for the Friday nudge. */
export function weeklyFacts(state, statuses, day, now = new Date(), pages = passiveMissionPages(), businessInfo = passiveBusinessStatus()) {
  const weeklyCfg = dailyDefinition(state).weekly_produce || {};
  // 2026-10-23: the weekly/daily mission pages read by MissionStatus / MissionsClaim (passive readings) give this week's
  // Produce count and daily/weekly achievement counters; a configured trusted count still wins for the Produce nudge.
  const read = weeklyProduceFromMissions(pages?.weekly, now);
  const trusted = weeklyCfg.trusted_count ?? null;
  const daily = dailyMissionSummary(pages?.daily, now);
  const weekly = weeklyMissionSummary(pages?.weekly, now);
  const business = businessSummary(businessInfo, now);
  return {
    produce: { done: trusted ?? read?.done ?? null, target: trusted !== null ? weeklyCfg.target ?? 3 : read?.target ?? weeklyCfg.target ?? 3,
      remaining: state?.produce?.weekly_plan?.remaining_runs ?? null, at: trusted === null ? read?.at || null : null },
    daily: daily ? { done: daily.done, total: daily.total, claimable: daily.claimable, at: daily.at,
      source: `日常任务${daily.visibleOnly ? "（可见行）" : ""}` } : null,
    weekly: weekly ? { done: weekly.done, total: weekly.total, claimable: weekly.claimable, at: weekly.at,
      source: `周常任务${weekly.visibleOnly ? "（可见行）" : ""}` } : null,
    business,
  };
}

/** 卡牌数据未就绪时的提醒：扫描持有卡、推荐编队和 Produce 都需要它。下载中进度见资源页。 */
export function cardDataNotice(host) {
  const st = cardDetailsStatus(host);
  if (st.ready || !host?.card_library?.supported) return null;
  if (st.busy) return { key: "carddata", tone: "accent", tab: "resources", text: "卡牌数据下载中" };
  return { key: "carddata", tone: "accent", tab: "resources", go: "去下载", text: "扫描持有卡与推荐编队需要卡牌数据" };
}

const btn = (cls, label, key, onclick, { glyphName = null, disabled = false, title = null } = {}) =>
  h("button", { class: `btn ${cls}`.trim(), type: "button", disabled, title, dataset: { focusKey: key }, onclick }, glyphName ? glyph(glyphName, { size: 16 }) : null, label);

const TRACK_NAME = { Startup: "启动", MatchSkip: "Match", GradeFes: "Grade", CollaboFes: "Collabo", MissionsClaim: "奖励", MissionStatus: "任务", PresentClaim: "礼物", HaloRun: "Halo", Stage283Run: "283", ResourceRead: "资源", WeeklyCheck: "周常" };
const MARK = { succeeded: "d", running: "n", uncertain: "w", takeover: "w", failed: "w", guard_refused: "w" };
/** 「完成」 on this page is always this small tick; colour is kept for what is running or unfinished. */
const tick = () => { const el = glyph("check", { size: 12 }); el.classList.add("tick"); return el; };
const MARK_TEXT = { d: "已完成", n: "运行中", w: "未完成", "-": "未运行" };
const DAILY_MODES = new Set(["supervised_daily", "read_only", "offline_replay", null, undefined]);

/**
 * What the action card shows (pure): running / blocked / done / stopped / ready, one cell per task of today
 * (also the ones that finished today and were unticked by themselves), the brief line (current step, or what blocks the start).
 */
export function todayModel(state, now = new Date()) {
  const { items } = dailyPlanProgress(state, now, { done: true });
  const run = state.run || {}, running = run.active === true, daily = running && DAILY_MODES.has(run.mode);
  const cells = items.map((item) => {
    const status = (daily || isOwnRun(item.key)) && state.taskStatus?.[item.key]?.status === "running" ? "running" : item.status;
    return { name: item.key, label: item.label, short: TRACK_NAME[item.key] || item.label, mark: MARK[status] || "-", text: item.text || null };
  });
  const day = gameDay(now), last = (state.runs || []).find((r) => DAILY_MODES.has(r.mode)) || null;
  const today = last && gameDay(new Date(last.started_at)) === day;
  const stopped = today ? stoppedAt(last) : null;
  const live = liveStartProblems(state), block = startBlockers(state)[0] || null;
  const ticked = (state.profile?.tasks || []).some((t) => t.enabled && taskShown(state, t.name));   // done tasks were unticked by themselves
  const base = { cells, done: cells.filter((c) => c.mark === "d").length, total: cells.length, last, running };
  if (running) {
    const model = liveModel(state), step = model?.step || "";
    return { ...base, state: "running", brief: step ? { strong: step } : null };
  }
  if (live.length || block) return { ...base, state: "blocked", brief: live.length ? { strong: live[0] } : { strong: taskName(state, block.name), text: block.errors[0], task: block.name } };
  if (!cells.length) return { ...base, state: "blocked", brief: { strong: "未选择任务" } };
  // 完成与未完成由任务图标表示，不再写一行上次结果
  return { ...base, state: !ticked ? "done" : stopped ? "stopped" : "ready", brief: null };
}

const STATE_TAG = { running: ["run", "运行中"], blocked: ["warn", "无法开始"], done: ["ok", "已完成"], stopped: ["warn", "已停止"], ready: ["", "未运行"] };
/** Columns of the task track: one row up to six tasks, two even rows above that. */
export const trackColumns = (n) => (n <= 6 ? Math.max(4, n) : Math.min(7, Math.ceil(n / 2)));

/** 今日进度：全页唯一的进度线。渐变按整行铺开，完成多少露出多少。 */
const reveal = (part) => `inset(0 ${(100 - part * 100).toFixed(1)}% 0 0)`;
function dayLine(m) {
  const now = m.cells.some((c) => c.mark === "n") ? .5 : 0, part = m.total ? Math.min(1, (m.done + now) / m.total) : 0, line = h("i", {});
  line.style.clipPath = reveal(part);
  return h("div", { class: "day-line", dataset: { part }, role: "img", "aria-label": `已完成 ${m.done}/${m.total}` }, line);
}

function todayCard(state, actions, now, rollover) {
  const m = todayModel(state, now), next = nextRollover(now, rollover.hour ?? 5);
  const card = h("section", { class: "today", "aria-label": "今日日常", dataset: { key: "today", state: m.state } });
  const start = (label) => btn("main btn-primary", label, "home-start", (e) => { glint(e?.currentTarget); actions.startAll(); }, { glyphName: "play" });
  const settings = btn("", "任务设置", "home-adjust", () => actions.setTab("tasks"));
  const off = (why) => btn("main btn-primary", "开始日常", "home-start", null, { glyphName: "play", disabled: true, title: why || null });
  const acts = {
    running: () => [btn("main", "运行详情", "home-start", () => actions.setTab("live")), btn("btn-stop", state.run.stopping ? "停止中…" : "停止", "home-stop", () => actions.stopRun("cooperative"), { disabled: state.run.stopping === true })],
    blocked: () => [off([m.brief?.strong, m.brief?.text].filter(Boolean).join("：")), settings],
    stopped: () => [start("继续剩余任务"), btn("", "日志", "home-logs", () => actions.openLogs())],
    done: () => [devRunMode(state) ? null : btn("main btn-primary", "再次运行", "home-rerun", () => actions.openRerun(), { glyphName: "play" }), btn("", "运行记录", "home-history", () => actions.openHistory()), settings].filter(Boolean),
    ready: () => [start("开始日常"), settings],
  }[m.state]();
  const track = h("ol", { class: "track" }, m.cells.map((c) => h("li", {}, h("button", { type: "button", class: c.mark === "-" ? "p" : c.mark, dataset: { focusKey: `home-task-${c.name}`, bar: c.name },
    title: `${c.label}：${c.text || MARK_TEXT[c.mark]}`, onclick: () => actions.openTask(c.name) }, h("span", { class: "track-art" }, taskIcon(state, c.name, { size: 28 }), c.mark === "d" ? tick() : null), h("span", { class: "track-name" }, jaText(c.short))))));
  track.style.setProperty("--cols", trackColumns(m.total));
  const b = m.brief;
  const brief = b ? h("p", { class: "brief num", role: "status" }, h("span", {}, h("b", {}, jaText(b.strong)), b.text ? h("span", {}, " ", jaText(b.text)) : null),
    b.task ? symBtn("next", "push", "去设置", "home-fix", () => actions.openTask(b.task)) : null) : null;
  const [tone, text] = m.state === "ready" && m.done ? (m.done === m.total ? STATE_TAG.done : ["", "未完成"]) : STATE_TAG[m.state] || [];
  card.append(...[h("div", { class: "row" }, h("h1", {}, "今日日常"), text ? h("span", { class: `state ${tone}`.trim() }, text) : null,
    m.total ? h("span", { class: "dim num" }, `${m.done}/${m.total}`) : null,
    h("span", { class: "dim num push", title: `刷新时间：${formatTime(next.toISOString())}` }, `剩余 ${resetText(now, next)}`)),
  m.total ? dayLine(m) : null, track, brief, h("div", { class: "acts" }, acts)].filter(Boolean));
  return { card, model: m };
}

function stock(state, c, now) {
  const seen = c.count !== null && c.count !== undefined;
  return h("div", { title: seen ? `${c.label} ${formatNumber(c.count)}${c.max != null ? ` / ${formatNumber(c.max)}` : ""}\n${readAge(c.at, now.getTime()) || ""}` : `${c.label}：未读取`, dataset: { item: c.id } },
    resArt(c.id), h("span", { class: "dim" }, jaText(c.label)),
    h("span", { class: "val num" }, seen ? (c.id === "money" ? compactNumber(c.count) : formatNumber(c.count)) : "—", seen && c.max != null ? h("small", {}, `/${formatNumber(c.max)}`) : null));
}
function fact(id, label, f, now, value = f ? `${f.done}` : "—") {
  return h("div", { dataset: { week: id }, title: f?.at ? `${label}：${relativeTime(f.at, now.getTime())}读取` : `${label}：未读取` }, h("div", { class: "dim" }, label),
    h("div", { class: "val num" }, value, f?.total && id !== "business" ? h("small", {}, `/${f.total}`) : null, f?.total && f.done >= f.total ? tick() : null));
}

/** 资源与进度：直接放在页面底色上，不套卡。 */
function lookSection(state, now, counters, facts) {
  const read = lastReadSummary(counters, now.getTime());
  const main = counters.filter((c) => c.id === "fes" || c.id === "stamina");
  return h("section", { class: "look", "aria-label": "资源与进度", dataset: { key: "look" } },
    h("div", { class: "row" }, h("h2", {}, "资源与进度"), h("span", { class: "dim num push", title: read.at ? formatTime(read.at) : null }, read.text)),
    h("div", { class: "pair" }, main.map((c) => stock(state, c, now))),
    h("div", { class: "trio" }, fact("daily", "日常", facts.daily, now), fact("weekly", "周常", facts.weekly, now),
      fact("business", facts.business?.state === "running" ? "营业剩余" : "营业", facts.business, now, facts.business?.text || "—")));
}

/** 本周：七支应援棒，日常完成的那天点亮，未完成亮一半；下面是培育名额。 */
function weekSection(actions, now, marks, produced, produce) {
  const today = marks.reduce((at, m, i) => (m === "f" ? at : i), 0), left = 6 - today, goal = produce.target || 3;
  const done = Math.max(produce.done ?? 0, produced.length);
  return h("section", { class: "week", "aria-label": "本周", dataset: { key: "week" } },
    h("div", { class: "row" }, h("h2", {}, "本周"), h("span", { class: "dim num push" }, left ? `剩余 ${left} 天` : "最后一天")),
    h("ol", { class: "days" }, marks.map((m, i) => h("li", { class: `${m}${i === today ? " today-cell" : ""}`, title: `周${WEEKDAY[i]}${{ d: "：已完成", w: "：未完成", "-": "：未运行", n: "：今天" }[m] || ""}` },
      h("span", {}, WEEKDAY[i]), penlight()))),
    h("div", { class: "row slots" }, h("div", {}, h("div", { class: "dim" }, "培育"), h("div", { class: "val num" }, produce.done === null && !produced.length ? "—" : String(done), h("small", {}, `/${goal}`))),
      h("div", { class: "faces" }, Array.from({ length: goal }, (_, i) => {
        const p = produced[i], el = p?.idol ? face(p.idol) : h("span", { class: `face ${i < done ? "is-done" : "empty"}` }, i < done ? glyph("check", { size: 16 }) : null);
        el.title = p?.idol ? [p.idol, p.rank].filter(Boolean).join(" · ") : i < done ? "已培育" : "未培育";
        return el;
      })), symBtn("next", "push", "去培育", "home-produce", () => actions.setTab("produce"))));
}

function birthdayRow(now) {
  const next = nextBirthday(now);
  const el = h("section", { class: "bday", "aria-label": "生日", dataset: { key: "bday" }, onpointerenter: () => el.querySelectorAll(".chibi").forEach((c, i) =>
    play(c, [{ transform: "none" }, { transform: "translateY(-7px)", offset: .4 }, { transform: "none" }], { duration: 420, delay: i * 110, easing: "ease-in-out" })) },
  h("div", { class: "stand" }, next.idols.map((n) => chibi(n))),
  h("div", {}, h("div", { class: "dim num" }, `生日 ${next.date}`), h("b", { lang: "ja" }, next.idols.join(" · "))), h("span", { class: "num push" }, daysLeft(next.days)));
  next.idols.forEach((n, i) => el.style.setProperty(`--c${i + 1}`, idolColor(n)));
  if (next.idols.length === 1) el.style.setProperty("--c2", idolColor(next.idols[0]));
  return el;
}

// What the last drawn page showed; a change plays once (the line grows, the finished task's icon moves), never on a plain redraw.
let shown = null;
function animate(root, model) {
  const line = root.querySelector(".day-line"), part = Number(line?.dataset.part || 0);
  const marks = Object.fromEntries(model.cells.map((c) => [c.name, c.mark])), was = shown;
  shown = { state: model.state, marks, part };
  if (!was) return;
  if (line && was.part !== part) play(line.firstChild, [{ clipPath: reveal(was.part) }, { clipPath: reveal(part) }], { duration: 520 });
  for (const el of root.querySelectorAll(".track [data-bar]")) {
    const from = was.marks[el.dataset.bar], to = marks[el.dataset.bar];
    if (from === undefined || from === to) continue;
    if (to === "d") play(el.querySelector(".tick"), [{ transform: "scale(0)" }, { transform: "scale(1.25)", offset: .7 }, { transform: "none" }], { duration: 360 });
    act(el.querySelector(".ic"), 80);
  }
  if (was.state !== model.state) play(root.querySelector(".today .state"), [{ transform: "scale(.7)", opacity: 0 }, { transform: "scale(1)", opacity: 1 }]);
}

class HomePanel extends HTMLElement {
  set data(value) {
    this._data = value;
    lastPanel = this;
    if (!holdings && !holdingsLoading) {
      holdingsLoading = loadHoldings().then((loaded) => {
        holdings = loaded;
        // High-confidence readings are applied wherever the files are first loaded (also here: the home tab is the default one).
        if (this._data) autoApplyHoldings(this._data.state, this._data.actions, loaded, () => lastPanel?.isConnected && lastPanel.render());
      }).catch(() => { holdings = { itemScan: null }; })
        .finally(() => { if (lastPanel?.isConnected) lastPanel.render(); });
    }
    this.render();
  }
  render() {
    const { state, actions } = this._data;
    clear(this);
    this.className = "panel home-panel";
    const now = state.now ? new Date(state.now) : new Date();
    const day = gameDay(now);
    const daily = dailyDefinition(state);
    const { card, model } = todayCard(state, actions, now, daily.rollover || {});
    // the action card already names what blocks the start: no second line about it
    const blocked = model.state === "blocked" ? liveStartProblems(state)[0] : null;
    const attention = attentionItems(state, day).filter((item) => !(blocked && item.key === "host") && !(model.brief?.task && item.key === `block:${model.brief.task}`));
    if (holdings?.cardScan || holdings?.levelScan) {
      let count = 0;
      try {
        count = cardsToConfirm(cardEntries(ownedCards(state), { cardScan: holdings.cardScan, levelScan: holdings.levelScan, declined: loadDeclined(), auto: loadAuto().cards }));
      } catch { count = 0; }
      if (count) attention.push({ key: "cards", tone: "accent", tab: "resources", text: `${count} 张卡待确认` });
    }
    const data = cardDataNotice(state.host);
    if (data) attention.push(data);
    const counters = homeCounters(state, holdingRows(state, holdings?.itemScan || null));
    const facts = weeklyFacts(state, null, day, now);
    const nudge = weeklyProduceNudge(facts.produce, now);
    if (nudge) attention.push({ key: "weekly-produce", tone: "accent", tab: "produce", text: nudge });
    // a running Collabo Fes (Home banner read): offer its task; once added or closed it is gone for the game day
    const offer = eventOffer(passiveEventHints(), state.profile, state.schema, liveTodayStatuses(state.runs || [], day), day);
    if (offer) attention.push({ key: `event:${offer.task}`, tone: "accent", text: offer.text, event: offer });
    // 免费ガシャ: the Home button showed 「無料」 today; the draw stays with the user
    const gacha = gachaReminder(passiveGachaHint(), now);
    if (gacha) attention.push({ key: "gacha", tone: "accent", text: `免费ガシャ ${gacha.tag}`, drawn: true });
    const notes = openNotes(state, attention, day);
    const log = loadWeekLog(), week = weekMarks(state.runs, log, now, model.state === "done" || (model.state === "ready" && model.total > 0 && model.done === model.total) ? "d" : model.state === "stopped" ? "w" : model.state === "running" ? "n" : null);
    if (JSON.stringify(week.log.days) !== JSON.stringify(log.days)) saveWeekLog(week.log);
    const notice = noticeCard(notes.map((item) => noticeRow(item, actions, state.run?.active === true)), { onClose: () => actions.closeNotes(notes) });
    const look = lookSection(state, now, counters, facts);
    const timed = scheduleLine(state, actions);
    const weekly = weekSection(actions, now, week.marks, producedThisWeek(log, now), facts.produce);
    const bday = birthdayRow(now);
    // 宽屏两栏：左 今日日常、资源与进度，右 提醒、本周、生日
    const scroll = state.wide
      ? h("div", { class: "panel-scroll home-scroll home-wide", dataset: { scrollKey: "home" } }, h("div", { class: "page home-col" }, card, timed, look), h("div", { class: "page home-col" }, notice, weekly, bday))
      : h("div", { class: "panel-scroll page home-scroll", dataset: { scrollKey: "home" } }, card, timed, notice, look, weekly, bday);
    this.append(scroll);
    animate(scroll, model);
  }
}
customElements.define("sc-home-panel", HomePanel);

/** Status ticks during a run refresh only the brief line (app.js renderTick). */
export function updateHomeTick(root, state) {
  const el = root?.querySelector?.(".home-scroll .today[data-state=running] .brief b"), step = liveModel(state)?.step;
  if (el && step && el.textContent !== step) el.replaceChildren(jaText(step));
}
