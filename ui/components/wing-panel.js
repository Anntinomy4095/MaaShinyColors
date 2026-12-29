// 「Produce」 tab: Produce runs that cannot share the daily queue. W.I.N.G. is the first (and today only)
// mode; a one-row scenario rail on top lists the game's scenarios (2026-10-25: the later ones as placeholders). A later
// mode joins PRODUCE_MODES and its rail item becomes a tab, so the narrow panel shows one mode's settings at a time.
// The W.I.N.G. settings are the AutoProduce options of the saved profile (same fields, same fold cards as before in
// 任务); 开始 calls actions.startWing() -> the supervised_wing start path in app.js. 2026-10-13 (user): no start dialog and
// no 开局 choice — pressing 开始 is the stamina consent (30, at most one Produce per run); an in-progress Produce is continued
// only after the Agent verified its P idol and team (else it stops). The request carries confirmed:true and the host
// re-derives the spend flag. 2026-10-13 visual polish: a summary card on top (P card + 目标 / 主属性 / P 偶像 / 编队, each
// opens its fold), per-fold value summaries, long notes behind an ⓘ toggle.
import { h, symBtn, glyph, icon, jaText, clear } from "./dom.js";
import { foldSection, oneOpen, sectionDeck, STATUS_HINT, statusMark } from "./common.js";
import { noticeCard, noticeRow } from "./notice-card.js";
import { openNotes } from "./acks.js";
import { attentionItems } from "./daily-panel.js";
import { gameDay } from "./store.js";
import { optionBody, liveIndicator, liveStartProblems } from "./task-panel.js";
import { caseLabel, devMode, groupNote, optionRows, knowhowAfterReading, knowhowAfterText, SCENARIO_CASES, SCENARIO_OPTION, wingBlockers, wingLoopReading, wingLoopText, wingRunBar, wingScenario, WING_TASK } from "./display.js";
import { caseNote, haloGoalsLine, inactiveSettings, minigameLine, runPrimary, runPrimaryLine, scenarioItems, sectionSummary, switchNoteParts, wingSummary } from "./wing-run.js";

export { caseNote, inactiveSettings, wingSummary };
import { taskIcon } from "./task-icons.js";
import { MINIGAME_ENTRY_VERIFIED, loadTeamProposal, teamProposal } from "./team-proposal.js";
import { outcomeText } from "./outcomes.js";
import { anyCardArt } from "./game-assets.js";
import { openPPicker } from "./team-field.js";
import { cardDetailsStatus } from "./card-library.js";
import { scoreCardHeadline, scoreCardSection, loadWingRecap, wingRecap, ensureStyles as ensureScoreStyles } from "./wing-score-card.js";
import { loadEndResult, openProduceEnd } from "./produce-end.js";
import { AUTO_CASE } from "./knowhow-auto.js";
import { autoTargetName } from "./knowhow-panel.js";
import { S283_VIEW } from "./stage283-view.js";
import { stage283AutoView, stage283AutoRunBar } from "./stage283-auto.js";

const STYLE_HREF = "styles/wing-panel.css";

let stylesReady = false;
let proposalRequested = false;
let recapSeqLoaded = -1;
let scenarioMoreOpen = false;

/** Links styles/wing-panel.css once; `onReady` runs when it has loaded (the panel stays hidden until then, no flash). */
function ensureStyles(onReady) {
  if (typeof document === "undefined" || stylesReady) return true;
  let link = document.querySelector(`link[href="${STYLE_HREF}"]`);
  if (!link) {
    link = h("link", { rel: "stylesheet", href: STYLE_HREF });
    document.head.append(link);
  }
  if (link.sheet) { stylesReady = true; return true; }
  const done = () => { stylesReady = true; onReady?.(); };
  link.addEventListener("load", done, { once: true });
  link.addEventListener("error", done, { once: true });
  return false;
}

/** Fold groups shown on their own; the rest goes into 「进阶设置」 (option keys and values unchanged). */
export const PRODUCE_CORE_GROUPS = ["common", "h-培养目标", "h-P 偶像与编队", "h-高级"];

/** Fold titles that differ from the annotation heading (the group id stays): the P idol is picked on the summary card. */
export const GROUP_TITLES = { "h-P 偶像与编队": "编队与局数" };

/** Produce modes of this tab, in order. `task` = the interface task holding the mode's settings. */
export const PRODUCE_MODES = [
  { key: "wing", label: "W.I.N.G.", task: WING_TASK },
];

/** Modes whose task the schema has (pure). */
export function produceModes(state) {
  return PRODUCE_MODES.filter((m) => state.schema.tasks.some((t) => t.name === m.task));
}

/** Latest finished W.I.N.G. run of the run history (mode supervised_wing), or null (pure). */
export function lastWingRun(state) {
  return (state.runs || []).find((r) => r.mode === "supervised_wing" && (r.tasks || []).some((t) => t.name === WING_TASK)) || null;
}

// ---- Option decoration (display only) ---------------------------------------------------------------------------------
// Notes per chosen case come from annotations `case_notes`; settings another choice makes irrelevant are shown inactive
// (their values are kept); long static notes sit behind an ⓘ toggle (kept open across re-renders for this page load).

const opt = (state, entry, key) => entry.option?.[key] ?? state.schema.options[key]?.default_case;
const foldKey = (heading) => `task-${WING_TASK}-h-${heading}`;

function fieldOf(root, key) {
  const id = `opt-${WING_TASK}-${key}`;
  const el = root.querySelector(`[data-focus-key="${id}"], [data-focus-key^="${id}:"]`);
  return el?.closest(".field") || null;
}

function addHint(field, text, cls = "") {
  if (!field || !text) return null;
  const p = h("p", { class: `field-hint wing-hint${cls ? ` ${cls}` : ""}` }, jaText(text));
  field.append(p);
  return p;
}

/** Per-choice note as the tooltip of the chosen control (2026-10-24: the layout carries the information, not lines). */
function caseTip(field, text) {
  if (!field || !text) return;
  const target = field.querySelector(".segment.is-selected, .toggle, select") || field.querySelector(".field-label-row");
  if (target) target.title = text;
}

function labelRow(field) {
  return field?.querySelector(".field-label-row") || null;
}

function tagOn(field, text, tone) {
  labelRow(field)?.append(h("span", { class: `wing-tag tone-${tone}`, text }));
}

function appendTitle(el, text) {
  if (!el || !text) return;
  const cur = el.title || "";
  if (cur.includes(text)) return;
  el.title = cur ? `${cur}\n${text}` : text;
}

/** Adds the per-choice notes, the inactive state and grouping to the fields built by optionBody. */
export function decorateWing(root, state, entry, actions = null, running = false) {
  const annotations = state.annotations?.options || {};
  // Static notes as built by optionField (captured before any hint is added below).
  const staticNotes = new Map();
  for (const key of Object.keys(annotations)) {
    if (!key.startsWith("Produce")) continue;
    const field = fieldOf(root, key);
    const note = field && !field.classList.contains("kind-team") ? field.querySelector(":scope > p.field-hint") : null;
    if (note) staticNotes.set(key, note);
  }
  const inactive = inactiveSettings(state, entry);
  for (const key of Object.keys(annotations)) {
    if (!key.startsWith("Produce")) continue;
    const field = fieldOf(root, key);
    if (!field) continue;
    const text = caseNote(state, entry, key);
    caseTip(field, text);   // SP 使用策略 too: its order is the tooltip (UI conciseness pass 2026-12-16)
    const note = staticNotes.get(key);
    if (!note) continue;
    // A switch note 「…。关：…」 resolves to the current state, then merges into the row tooltip (UI round 2: no ⓘ buttons).
    let plain = note.textContent || "";
    if (field.classList.contains("kind-switch")) {
      const parts = switchNoteParts(plain);
      if (parts.off) plain = opt(state, entry, key) === "Yes" ? parts.on : parts.off;
    }
    const keepInline = key in inactive || plain.startsWith("暂不可用");
    if (!keepInline) {
      appendTitle(labelRow(field), plain);
      note.remove();
    } else if (plain !== (note.textContent || "")) {
      note.replaceChildren(jaText(plain));
    }
  }
  // 主属性: the resolved attribute of 「自动选择」 — the hint plus a marked segment, so automatic ≠ manual.
  const primaryField = fieldOf(root, "Produce主属性");
  const pCard = opt(state, entry, "ProduceP卡") || "";
  const primary = runPrimary(state, entry);
  caseTip(primaryField, runPrimaryLine(state, entry));
  if (primaryField && primary.auto && primary.stat) {
    for (const seg of primaryField.querySelectorAll(".segment")) {
      if (seg.textContent.trim() === primary.stat) { seg.classList.add("is-implied"); seg.title = "自动选择的结果"; }
      if (seg.classList.contains("is-selected")) seg.append(h("span", { class: "seg-sub", text: primary.stat }));
    }
  }
  // 指定编队 with a 均衡 P card: 自动 cannot decide (team-rules.js blocks 开始), the field says it needs a choice
  if (primaryField && primary.auto && !primary.compared && pCard && !primary.stat && anyCardArt(pCard)) tagOn(primaryField, "请选择", "warning");
  for (const [key, why] of Object.entries(inactive)) {
    const field = fieldOf(root, key);
    if (!field) continue;
    field.classList.add("is-inactive");
    field.querySelectorAll("button:not(.wing-info), select, input").forEach((el) => { el.disabled = true; });
    tagOn(field, key === "Produce保护Lv5书" ? "暂不可用" : "不生效", key === "Produce保护Lv5书" ? "warning" : "muted");
    const row = labelRow(field);
    if (row) row.title = why;
  }
  // True End cannot be played on Beginner (team-rules.js): the segment says so instead of a note line.
  const difficultyField = fieldOf(root, "Produce难度");
  if (difficultyField && opt(state, entry, "Produce目标") === "True End") {
    for (const seg of difficultyField.querySelectorAll(".segment")) {
      if (seg.textContent.trim() === "Beginner" && !seg.classList.contains("is-selected")) { seg.disabled = true; seg.title = "True End 需要 Middle 或 Master"; }
    }
  }
  // say "Halo": the goals come from the ノウハウ wanted list (no option of their own); shown under 带书
  if (wingScenario(state, entry) === "halo") {
    const bookField = fieldOf(root, "Halo带书");
    if (opt(state, entry, "Halo带书") === "ノウハウ页指定") {
      const book = state.prefs?.halo_book?.[0];
      addHint(bookField, book ? `${book.title} · 評価値 ${book.eval}` : "在ノウハウ书库展开一本书并设为 Halo 带书");
    }
    if (opt(state, entry, "Halo带书") === AUTO_CASE) addHint(bookField, `选书目标：${autoTargetName(state, "halo")}`);
    const goals = haloGoalsLine(state.prefs?.knowhow_wanted);
    addHint(bookField, goals.text, goals.warn ? "is-warn" : "");
  }
  // 开局前大富豪: what 自动 decides for the next new Produce; developers also see that the home entry is unverified.
  const gameField = fieldOf(root, "Produce大富豪");
  caseTip(gameField, minigameLine(state, entry));
  if (devMode(state) && !MINIGAME_ENTRY_VERIFIED && opt(state, entry, "Produce大富豪") !== "关") {
    addHint(gameField, "开发者：首页入口（home_minigame_menu）未验证，暂不玩。", "is-dev");
  }
  // choices with long labels take the full row width (label above) instead of wrapping inside the control
  for (const key of ["Halo带书", "Produce低分兜底", "ProduceSP加点", "Produce出牌风格"]) fieldOf(root, key)?.classList.add("wing-wide");
  // 行动与 SP: keep 约定 after 低收益兜底; single-level subheads only (.fold-subhead in 进阶设置, no extra nested headers).
  const promise = fieldOf(root, "Produce约定");
  const low = fieldOf(root, "Produce低分兜底");
  if (promise && low) low.after(promise);
  fieldOf(root, "Produce上限余量")?.classList.add("is-child");
}

// ---- Summary card ------------------------------------------------------------------------------------------------------

function openSection(root, heading) {
  const fold = root?.querySelector(`details[data-fold="${foldKey(heading)}"]`);
  if (!fold) return;
  fold.open = true;
  fold.scrollIntoView({ block: "start", behavior: "smooth" });
  fold.querySelector("summary")?.focus({ preventScroll: true });
}

function pThumb(pCard) {
  const art = anyCardArt(pCard);
  const rarity = art?.rarity ? ` rar-${String(art.rarity).toLowerCase()}` : "";
  return h("span", { class: `wing-hero-thumb${art ? rarity : " is-empty"}`, "aria-hidden": "true" },
    art ? h("img", { src: art.src, alt: "", width: "52", height: "52", draggable: "false", decoding: "async" }) : icon("plus", { size: 20 }));
}

/**
 * Summary card (2026-10-24, user: 一眼看明白做什么): who (P card; a tap opens the P picker), what (目标 · 难度) and one line
 * of the resolved 主属性 / 编队. Each value opens its settings fold; a value that still needs a choice is accented.
 */
export function summaryCard(state, entry, panel, actions = null) {
  const facts = wingSummary(state, entry);
  const pCard = opt(state, entry, "ProduceP卡") || "";
  const art = anyCardArt(pCard);
  const by = Object.fromEntries(facts.map((f) => [f.key, f]));
  const open = (f) => () => openSection(panel, f.section);
  // 2026-12-19: the P idol is chosen only here, with the 编队 group's own picker (team-field.js openPPicker)
  const running = state.run?.active === true;
  const pickP = () => {
    const task = state.schema.tasks.find((t) => t.name === WING_TASK);
    const row = task ? optionRows(state, task, entry).find((r) => r.group && groupNote(state, r.group).control === "team") : null;
    if (!row || running || !actions) return;
    const values = Object.fromEntries(row.keys.map((k) => [k, entry.option?.[k] ?? state.schema.options[k]?.default_case]));
    openPPicker({ state, actions, group: row.group, keys: row.keys, values, onChange: (changes) => actions.setOptions(WING_TASK, changes) });
  };
  const halo = wingScenario(state, entry) === "halo";
  const difficulty = halo ? "" : caseLabel(state, "Produce难度", opt(state, entry, "Produce难度"));
  const fact = (f, text) => h("button", { class: `wing-fact${f.missing ? " is-missing" : ""}`, type: "button", title: `${f.label}：${f.value}`,
    dataset: { fact: f.key, focusKey: `wing-fact-${f.key}` }, onclick: open(f) }, jaText(text));
  return h("section", { class: "wing-hero", role: "group", "aria-label": "本次 Produce" },
    h("button", { class: "wing-hero-p", type: "button", title: pCard ? "更换 P 偶像" : "选择 P 偶像", disabled: running, "aria-haspopup": "dialog",
      dataset: { focusKey: "wing-fact-thumb" }, onclick: pickP },
      pThumb(pCard)),
    h("div", { class: "wing-hero-main" },
      h("div", { class: "wing-hero-title" },
        // the scenario name is the lit rail item above, so the card starts with 目标 · 难度
        taskIcon(state, WING_TASK, { size: 18, cls: "wing-hero-icon" }),
        // say "Halo" has no 目标 / 难度 (掘书线 only): the title names the route and opens the same fold
        h("button", { class: "wing-hero-goal", type: "button", title: "培养目标", dataset: { fact: "goal", focusKey: "wing-fact-goal" },
          onclick: open(by.goal || by.book) }, jaText(halo ? "掘书线" : [by.goal.value, difficulty].filter(Boolean).join(" · ")))),
      pCard
        ? h("div", { class: "wing-hero-idol" }, h("span", { class: "wing-hero-idol-name" }, jaText(by.p.value)),
          art?.title ? h("span", { class: "wing-hero-card" }, jaText(`【${art.title}】`)) : null)
        : h("button", { class: "wing-hero-pick", type: "button", disabled: running, "aria-haspopup": "dialog", dataset: { focusKey: "wing-fact-p" }, onclick: pickP }, "选择 P 偶像", glyph("next", { size: 14 })),
      h("div", { class: "wing-hero-facts" },
        halo ? fact(by.book, `带书 ${by.book.value}`) : fact(by.stat, `主属性 ${by.stat.short || by.stat.value}${by.stat.auto ? "（自动）" : ""}`),
        h("span", { class: "wing-hero-sep", "aria-hidden": "true", text: "·" }),
        fact(by.team, by.team.value))));
}

/**
 * Scenario rail: the game's scenarios as two groups, 育成 and 特化, set apart by spacing (a narrow panel
 * wraps the 特化 group onto a second line). The chosen one is lit; the others are dimmed placeholders (「未开放」).
 * H2c batch 5: W.I.N.G. and say "Halo" are buttons that switch 「Produce剧本」 (same settings below).
 * v0.2: 「283 Stage」 shows the automatic 283 Stage settings here (stage283-auto.js; the saved 剧本 stays as it was);
 * the read-only semi-auto 「283」 tab still opens by itself while the game is in 283 Stage.
 */
export function scenarioRail(state, entry, actions, running) {
  const ready = [...(state.schema.options[SCENARIO_OPTION] ? Object.keys(SCENARIO_CASES) : ["wing"]), S283_VIEW];
  const saved = wingScenario(state, entry);
  const items = scenarioItems(ready, state.produceView === S283_VIEW ? S283_VIEW : saved);
  const active = items.filter((s) => s.ready);
  const upcoming = items.filter((s) => !s.ready);
  const root = h("div", { class: "produce-rail", role: "region", "aria-label": "剧本" });
  const paint = () => {
    clear(root);
    const seg = h("div", { class: "segmented text-seg produce-rail-seg", role: "radiogroup", "aria-label": "可用剧本" },
      active.map((s) => h("button", {
        class: `segment produce-rail-btn${s.current ? " is-selected" : ""}`, type: "button", role: "radio",
        title: s.title, "aria-checked": String(s.current), "aria-pressed": String(s.current),
        disabled: running && !s.current, dataset: { focusKey: `produce-rail-${s.key}` },
        onclick: () => {
          if (s.current || running) return;
          if (s.key === S283_VIEW) { actions.setProduceView?.(S283_VIEW); return; }
          actions.setProduceView?.(null);
          if (s.key !== saved) actions.setOption(WING_TASK, SCENARIO_OPTION, SCENARIO_CASES[s.key]);
        },
      }, jaText(s.label))));
    const more = upcoming.length
      ? h("button", {
        class: `produce-rail-more${scenarioMoreOpen ? " is-open" : ""}`, type: "button",
        "aria-expanded": String(scenarioMoreOpen), dataset: { focusKey: "produce-rail-more" },
        onclick: () => { scenarioMoreOpen = !scenarioMoreOpen; paint(); },
      }, h("span", { text: "其他剧本" }), icon("chevron", { size: 16, cls: "produce-rail-chev" }))
      : null;
    root.append(h("div", { class: "produce-rail-bar" }, seg, more));
    if (!scenarioMoreOpen || !upcoming.length) return;
    const group = (key, label) => {
      const list = upcoming.filter((s) => s.group === key);
      if (!list.length) return null;
      return h("div", { class: "produce-rail-group", role: "group", "aria-label": label },
        h("div", { class: "produce-rail-group-head", text: label }),
        h("div", { class: "produce-rail-group-list" }, list.map((s) => h("span", {
          class: "produce-rail-item is-soon", role: "listitem", title: s.title, "aria-disabled": "true",
        }, jaText(s.label), h("span", { class: "produce-rail-soon", text: "未开放" })))));
    };
    root.append(h("div", { class: "produce-rail-drawer", role: "list", "aria-label": "未开放剧本" },
      group("growth", "育成"), group("special", "特化")));
  };
  paint();
  return root;
}

const LAST_WARN_STATUSES = ["failed", "takeover", "uncertain", "guard_refused", "stopped"];

/** 培育任务的提醒，与主页同一条（同键同文，关一处两处都关）。 */
function attention(state, actions, { skipWing = false } = {}) {
  const day = gameDay(state.now ? new Date(state.now) : new Date());
  const items = openNotes(state, attentionItems(state, day), day)
    .filter((item) => ["task", "run"].some((kind) => item.key === `${kind}:${WING_TASK}`))
    .filter((item) => !(skipWing && (item.key === `task:${WING_TASK}` || item.key === `run:${WING_TASK}`)));
  return noticeCard(items.map((item) => {
    const row = noticeRow(item, actions);
    if (!item.ack) row.action = { label: "日志", focusKey: `log-${item.key}`, onclick: () => actions.openLogs(WING_TASK) };
    return row;
  }), { onClose: () => actions.closeNotes(items) });
}

export function lastRunLine(state, actions = {}) {
  const run = lastWingRun(state);
  if (!run || (run.started_at && run.started_at === state.acks?.wingRun)) return null;
  const task = run.tasks.find((t) => t.name === WING_TASK);
  const when = run.started_at ? new Date(run.started_at) : null;
  const at = when && !Number.isNaN(when.getTime()) ? `${when.getMonth() + 1}/${when.getDate()} ${String(when.getHours()).padStart(2, "0")}:${String(when.getMinutes()).padStart(2, "0")}` : "";
  const loop = wingLoopText(wingLoopReading(run.readings));
  const books = knowhowAfterText(knowhowAfterReading(run.readings));
  const text = [loop, outcomeText(task?.reason, WING_TASK) || (loop ? "" : STATUS_HINT[task?.status]) || "", books].filter(Boolean).join(" · ");
  const end = symBtn("next", "", "结算", "wing-end", async (event) => {
      const button = event.currentTarget;
      const result = await loadEndResult(run.started_at);
      if (result) openProduceEnd({ result, wanted: state.prefs?.knowhow_wanted, onLibrary: () => actions.setTab("knowhow"), past: true });
      else button.replaceWith(h("span", { class: "muted small", text: "没有结算摘要" }));
    }, { title: "上次 Produce 的结算摘要" });
  if (LAST_WARN_STATUSES.includes(task?.status)) {
    const [tone, kind] = task.status === "failed" ? ["danger", "失败"] : task.status === "stopped" ? ["warn", "已停止"] : task.status === "takeover" ? ["warn", "中断"] : ["warn", "上次"];
    const extra = [
      h("button", { type: "button", class: "link", disabled: !!state.run?.active,
        title: "已核对游戏进度，归档本地续跑记录并清除提示。游戏进度和消耗记录保留。",
        onclick: () => actions.takeOverWing?.(run.started_at) }, "已接管"),
      actions.openLogs ? h("button", { type: "button", class: "link", onclick: () => actions.openLogs(WING_TASK) }, "日志") : null,
      end,
    ];
    const card = noticeCard([{ tone, kind, text: `上次${at ? ` ${at}` : ""}${text ? ` · ${text}` : ""}`, extra }], {
      label: "上次培育结果",
      onClose: () => {
        if (actions.dismissWingRun) actions.dismissWingRun(run.started_at);
        else if (actions.closeNotes) {
          const day = gameDay(state.now ? new Date(state.now) : new Date());
          actions.closeNotes(attentionItems(state, day).filter((item) => item.key === `task:${WING_TASK}` || item.key === `run:${WING_TASK}`));
        }
      },
    });
    return h("div", { class: "task-attention wing-last-notice page" }, card);
  }
  return h("div", { class: "wing-last" },
    h("span", { class: "wing-last-label", text: `上次${at ? ` ${at}` : ""}` }),
    task?.status ? statusMark(task.status) : null,
    text ? h("span", { class: "wing-last-text" }, jaText(text)) : null,
    end);
}

/** 2026-11-23 (user): until the card details are on this PC, the top of the Produce page says so; gone once complete. */
export function cardDetailsBanner(state, actions) {
  const st = cardDetailsStatus(state.host);
  if (st.ready || !state.host?.card_library?.supported) return null;
  const text = st.busy
    ? (st.phase === "cards" && st.total ? `卡牌数据 ${st.updated}/${st.total} · 约 ${st.minutes} 分` : "卡牌数据下载中…")
    : "缺少卡牌数据";
  const tip = st.busy ? null : `Produce 需要卡牌数据（技能、属性），首次约 ${st.minutes} 分钟`;
  return h("div", { class: "wing-library-banner", role: "status", title: tip, dataset: { cardDetails: st.busy ? "busy" : "missing" } },
    h("span", { class: "grow", text }),
    st.busy ? null : h("button", { type: "button", class: "btn btn-small", title: tip, dataset: { focusKey: "wing-library-download" },
      onclick: () => actions.cardLibraryUpdate?.() }, "下载"));
}

/** 开始 / 停止 for W.I.N.G.: under the Produce page, or at the top of the wide layout's run column. */
export function wingRunView(state, actions) {
  if (state.produceView === S283_VIEW) return stage283AutoRunBar(state, actions);
  const model = wingRunBar(state);
  // 实机未就绪 first (disabled with the reason, not a toast after the click)
  const blockers = model.kind === "start" ? [...liveStartProblems(state, model.devRun), ...wingBlockers(state).flatMap((b) => b.errors)] : [];
  const tone = model.kind === "stop" ? "is-running" : model.kind === "busy" ? "is-busy" : blockers.length ? "is-blocked" : "is-ready";
  const button = model.kind === "stop"
    ? h("button", { class: "btn btn-run btn-stop", type: "button", disabled: model.stopping, "aria-busy": model.stopping ? "true" : null, dataset: { focusKey: "wing-run" },
      title: model.stopping ? "已请求停止：当前步骤结束后停止" : "当前步骤结束后停下", onclick: () => actions.stopRun("cooperative") }, model.stopping ? "停止中…" : "停止")
    : h("button", { class: "btn btn-run btn-primary", type: "button", disabled: model.kind === "busy" || model.disabled || blockers.length > 0,
      title: model.title || model.tip || null, dataset: { focusKey: "wing-run" }, onclick: () => actions.startWing() }, "开始");
  // a missing P idol is already the accented 「选择 P 偶像」 on the summary card above: not repeated here (the button stays off)
  const said = blockers.filter((b) => b !== "未选择 P 偶像");
  const sub = said.length
    ? h("span", { class: "wing-run-block", role: "status" }, jaText(said[0]), said.length > 1 ? ` 等 ${said.length} 项` : "")
    // clauses wrap as whole phrases (「新局消耗：体力 30」 never splits across lines in the narrow panel)
    : model.sub ? h("span", { class: "wing-cost" }, model.sub.split(/(?<=；)/).map((part) => h("span", { class: "wing-clause" }, jaText(part)))) : null;
  return h("div", { class: `run-bar wing-run-bar ${tone}` },
    h("div", { class: "run-main" },
      h("div", { class: "run-summary" },
        h("div", { class: "run-summary-main" }, h("span", { class: "wing-run-dot", "aria-hidden": "true" }), h("span", { text: model.main })),
        h("div", { class: "run-summary-sub" }, liveStartProblems(state, model.devRun).length || devMode(state) ? liveIndicator(state) : null, sub)),
      button));
}

class WingPanel extends HTMLElement {
  set data(value) {
    this._data = value;
    this.render();
  }
  render() {
    const { state, actions } = this._data;
    clear(this);
    this.className = "panel wing-panel";
    // first paint waits for wing-panel.css (an unstyled summary card flashed when the page opened on this tab)
    const styled = ensureStyles(() => { if (this.style) this.style.visibility = ""; });
    if (this.style) this.style.visibility = styled ? "" : "hidden";
    const modes = produceModes(state);
    const task = state.schema.tasks.find((t) => t.name === WING_TASK);
    const entry = state.profile.tasks.find((t) => t.name === WING_TASK);
    if (!modes.length || !task || !entry) {
      this.append(h("div", { class: "panel-scroll" }, h("p", { class: "muted small", text: "当前版本没有可用的 Produce 任务" })));
      return;
    }
    const running = state.run.active;
    if (state.produceView === S283_VIEW) {   // 培育 → 283 Stage (automatic run settings)
      this.append(h("div", { class: "panel-scroll", dataset: { scrollKey: "produce-s283" } },
        scenarioRail(state, entry, actions, running), stage283AutoView(state, actions)));
      this.append(wingRunView(state, actions));
      return;
    }
    const last = lastRunLine(state, actions);
    const lastIsWarn = Boolean(last?.classList?.contains?.("wing-last-notice"));
    const card = attention(state, actions, { skipWing: lastIsWarn });
    // 编队与局数 (group h-P 偶像与编队) starts open; 培养目标 starts collapsed (its values already sit on summaryCard above and click to expand).
    const body = h("div", { class: "task-body wing-body" },
      optionBody(state, actions, task, entry, running, { openGroups: ["h-P 偶像与编队"], summarize: (heading) => sectionSummary(state, entry, heading),
        advanced: { keep: PRODUCE_CORE_GROUPS, label: "进阶设置" }, titles: GROUP_TITLES }));
    decorateWing(body, state, entry, actions, running);
    // 双栏: the setting groups as a section list beside the picked group (same fields, common.js sectionDeck)
    if (state.wide && body.querySelector(":scope > details.fold")) {
      const kids = [...body.children];
      body.replaceChildren(...kids.filter((el) => !el.matches("details.fold")), sectionDeck(kids, { key: "produce", label: "Produce 设置" }));
    }
    // the 大富豪 自动 line reads the recommendation's score: repaint once the proposal file has loaded
    if (!teamProposal() && !proposalRequested) {
      proposalRequested = true;
      loadTeamProposal().then(() => { if (this.isConnected !== false && this._data) this.render(); });
    }
    const recapSeq = state.host?.game_assets?.modules?.["wing-recap-last.js"] ?? 0;
    if (recapSeq !== recapSeqLoaded) {
      recapSeqLoaded = recapSeq;
      loadWingRecap(recapSeq).then(() => { if (this.isConnected !== false && this._data) this.render(); });
    }
    const recapItems = wingRecap()?.cards || [];
    const recapCard = recapItems.length
      ? foldSection({
        key: "wing-score",
        title: "上次评分记录",
        summary: h("span", { class: "muted small", text: `共 ${recapItems.length} 周 · ${scoreCardHeadline(recapItems[recapItems.length - 1].card)}` }),
        children: () => { ensureScoreStyles(); return scoreCardSection(state, { items: recapItems }); },
      })
      : devMode(state)
        ? foldSection({ key: "wing-score", title: "本周评分卡", summary: h("span", { class: "muted small", text: "只读" }),
          children: () => { ensureScoreStyles(); return scoreCardSection(state); } })
        : null;
    const scroll = h("div", { class: "panel-scroll", dataset: { scrollKey: "produce" } },
      cardDetailsBanner(state, actions), scenarioRail(state, entry, actions, running), summaryCard(state, entry, this, actions), last, card ? h("div", { class: "task-attention page" }, card) : null, body, recapCard);
    if (!state.wide) oneOpen([...body.childNodes, recapCard], "wing");
    this.append(scroll);
    this.append(wingRunView(state, actions));
  }
}
customElements.define("sc-wing-panel", WingPanel);
