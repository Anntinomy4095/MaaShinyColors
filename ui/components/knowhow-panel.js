// ノウハウ tab: 书库 → 目标 → 带书. This module is the shell: it loads the local records, keeps
// the 製本 plan (knowhow-plan.js, localStorage; every Target mirrored to prefs.knowhow_wanted), and hands one context to
// the pages: knowhow-library.js (+ -compare), knowhow-goals.js, knowhow-bring.js (+ -workflow). Display and planning only:
// no run, no game input; the one request is 「读取书库」 (knowhow-scan.js, the supervised KnowhowScan, its own gate and
// confirmation). A saved choice (Halo / Auto 带书) is a preference that Produce reads.
import { h, clear, formatTime } from "./dom.js";
import { loadLocal, saveLocal } from "./bridge.js";
import { anyCardArt } from "./game-assets.js";
import { S_SLOTS, expectedTeam, teamGroup, teamRoles } from "./team-rules.js";
import protocol from "../protocol.js";
import { gateTitle, knowhowScanGate, knowhowScanProgress, knowhowScanResultNote, librarySync, openKnowhowScanConfirm } from "./knowhow-scan.js";
import { libraryCountsOk, sellAdvice } from "./knowhow-sell.js";
import { buildCatalog, cleanWanted, effectIndex, knowhowReloadKey, loadKnowhowData, normalizeName } from "./knowhow-data.js";
import { autoStepBook, gridLocation, libraryRows, loadExtras, scanStatus, teamFromSlots } from "./knowhow-views.js";
import { PLAN_KEY, activeTarget, mergeBooks, migratePlan, plansToWanted, targetFromTemplate, targetToWanted, upsertTarget } from "./knowhow-plan.js";
import { btn } from "./knowhow-ui.js";
import { lib, libraryNotices, libraryPage, libraryTotal, showBook, showStatus } from "./knowhow-library.js";
import { goalsPage } from "./knowhow-goals.js";
import { bring, bringPage, bringTarget } from "./knowhow-bring.js";
import { haloQueue, stepQueue } from "./knowhow-auto.js";
import { ownedCards } from "./team-store.js";
import { loadTeamSnapshot, snapshotWhen, teamSnapshot } from "./team-snapshot.js";
import { openNotes } from "./acks.js";
import { gameDay } from "./store.js";
import { noticeCard } from "./notice-card.js";
import { flip } from "./motion.js";

const STYLE_HREF = "styles/knowhow.css";
const LOCAL_KEY = "sc-ui-knowhow-wanted";
export const SCAN_STATUS = "需要先读取书库";
// Tabs in the order of use (书库 → 目标 → 带书); until a library and a Target exist they carry the step number or 「✓」, then counts.
export const SUBPAGES = [["library", "书库"], ["goals", "目标"], ["bring", "带书"]];

// Page state: the panel element is rebuilt on every store render.
const view = { sub: "library", touched: false, chosen: false, preview: false, localData: false, template: null, data: null, extras: null, loading: null, fresh: false, runKey: undefined, plan: null, scroll: {} };
let lastPanel = null;   // the element on screen: a load that ends after a store render paints this one

export function knowhowPrefSupported(state) {
  if (state?.bridgeKind === "mock") return true;
  return Boolean(protocol?.definitions?.profile?.properties?.prefs?.properties?.knowhow_wanted);
}

export function wantedList(state) {
  const fromPrefs = knowhowPrefSupported(state) ? state?.prefs?.knowhow_wanted : null;
  return cleanWanted(Array.isArray(fromPrefs) ? fromPrefs : loadLocal(LOCAL_KEY));
}

/** True when nothing was ever saved. */
export function wantedNeverSaved(state) {
  if (knowhowPrefSupported(state) && Array.isArray(state?.prefs?.knowhow_wanted)) return false;
  return !Array.isArray(loadLocal(LOCAL_KEY));
}

/** Persist the cleaned list; returns true when it went through the store (which re-renders). */
export function saveWanted(state, actions, list) {
  const clean = cleanWanted(list);
  if (knowhowPrefSupported(state) && typeof actions?.setPref === "function") {
    actions.setPref("knowhow_wanted", clean);
    return true;
  }
  saveLocal(LOCAL_KEY, clean);
  return false;
}

/** The 製本 plan (Targets, main books, STEP runs, registered books): localStorage, migrated from the wanted list once. */
export function loadPlan(wanted, key = PLAN_KEY) {
  return migratePlan(loadLocal(key), wanted);
}

/** The preview's synthetic library keeps its own plan so demo books never mix with the real one. */
function planKey(state) {
  return state?.bridgeKind === "mock" && !view.localData ? `${PLAN_KEY}-demo` : PLAN_KEY;
}

/**
 * The W.I.N.G. team for 带书: P from the profile; S and Guest from the last in-game read (team-snapshot) or registered
 * cards — the same source the W.I.N.G. task checks. Mode / unit / search options are not cards (2026-10-13 fix).
 */
export function profileTeam(state) {
  const found = teamGroup(state, "AutoProduce");
  if (!found) return { ...teamFromSlots([]), reason: "编队未设置" };
  const entry = state.profile?.tasks?.find((t) => t.name === "AutoProduce");
  const roles = teamRoles(state, found.keys);
  const p = (roles.P && (entry?.option?.[roles.P] ?? state.schema.options[roles.P]?.default_case)) || "";
  const known = expectedTeam(state, entry, roles);
  const ids = [["P", p], ...S_SLOTS.map((slot, i) => [slot, known.s[i] || ""]), ["guest", known.guest || ""]];
  const slots = ids.filter(([, id]) => id).map(([slot, id]) => {
    const art = anyCardArt(id);
    return { slot, label: slot === "guest" ? "Guest" : slot, id, idol: art ? normalizeName(art.idol || "") || null : null };
  });
  const team = teamFromSlots(slots);
  if (!p) return { ...team, verified: false, reason: "未选择 P 卡" };
  if (team.unresolved.length) return { ...team, verified: false, reason: `${team.unresolved.join("、")} 的偶像未识别` };
  if (slots.length === 1) return { ...team, verified: false, reason: "S 卡未读取（W.I.N.G. 开局时读取）" };
  return team;
}

/** Idol names in 带书 seat order for the cards read from the screen; "" = unread. */
export function teamNames(cards) {
  return ["P", ...S_SLOTS, "guest"].map((slot) => normalizeName(anyCardArt(cards?.[slot])?.idol || "") || "");
}

/** 带书「按目标自动」 of a run ("halo" / "step"): the Target 带书 shows, as {plan, target}. */
function autoGoal(state, run) {
  const plan = view.plan || loadPlan(wantedNeverSaved(state) ? [] : wantedList(state), planKey(state));
  return { plan, target: bringTarget({ plan, target: activeTarget(plan), memo: (name, deps, make) => make() }, run).target };
}
export const autoTargetName = (state, run) => autoGoal(state, run).target?.name || "";

/** The books ranked for the runs about to start, as prefs ({halo_book_queue, auto_step_queue}); a list is undefined when nothing fits. */
export async function autoBookPrefs(state, runs) {
  const { books: scanned } = await loadKnowhowData({ demo: state?.bridgeKind === "mock" && !view.localData, fresh: true });
  const out = {};
  for (const run of runs) {
    const { plan, target } = autoGoal(state, run);
    const books = mergeBooks(scanned, plan);
    const main = books.find((b) => b.fingerprint === plan.main[target.id]) || null;
    const queue = run === "halo" ? haloQueue(books, target, { position: bring.position }) : stepQueue(books, target, { plan, mainBook: main });
    out[run === "halo" ? "halo_book_queue" : "auto_step_queue"] = queue.length ? queue : undefined;
  }
  return out;
}

function ensureStyles() {
  if (typeof document === "undefined" || document.querySelector(`link[href="${STYLE_HREF}"]`)) return;
  document.head.append(h("link", { rel: "stylesheet", href: STYLE_HREF }));
}

/** Derived data kept while its inputs are the same objects: 600+ books are not sorted and scored again on every tap. */
const cache = new Map();
function memo(name, deps, make) {
  const old = cache.get(name);
  if (old && old.deps.length === deps.length && old.deps.every((d, i) => d === deps[i])) return old.value;
  const value = make();
  cache.set(name, { deps, value });
  return value;
}
/** The same object while the content is the same (a team rebuilt on every render). */
const stable = (name, value) => memo(name, [JSON.stringify(value)], () => value);

/** Idols the user owns a P card of (P of an intermediate run); every idol of the roster while no P card is registered. */
function ownedIdols(state) {
  const ids = ownedCards(state).p;
  const idols = [...new Set(ids.map((id) => normalizeName(anyCardArt(id)?.idol || "")).filter(Boolean))];
  return { idols, any: idols.length > 0 };
}

class KnowhowPanel extends HTMLElement {
  set data(value) {
    this._data = value;
    lastPanel = this;
    ensureStyles();
    if (!view.preview && value.state.bridgeKind === "mock" && typeof location !== "undefined") this.readPreview(new URLSearchParams(location.search));
    this.load();
    this.render();
  }

  /** Preview-only deep links for screenshots: ?kh=library|goals|bring&kh_scn=step&kh_q=… */
  readPreview(params) {
    view.preview = true;
    if (SUBPAGES.some(([k]) => k === params.get("kh"))) { view.sub = params.get("kh"); view.touched = true; }
    if (["step", "halo"].includes(params.get("kh_scn"))) bring.run = params.get("kh_scn");
    if (params.get("kh_target")) view.template = params.get("kh_target");   // start from a template Target
    if (params.get("kh_q")) lib.q = params.get("kh_q");
    if (params.get("kh_open") === "first") lib.open = "first";
    view.localData = params.get("kh_data") === "local";                      // the local game-assets/knowhow.js
  }

  /** The records are read again after a finished run (new 獲得報酬 books) or a ノウハウ scan. */
  load() {
    const key = knowhowReloadKey(this._data.state);
    if (view.data && !view.loading && view.runKey !== key) { view.data = null; view.fresh = true; }
    if (view.data || view.loading) return;
    const demo = this._data.state.bridgeKind === "mock" && !view.localData;
    view.runKey = key;
    view.loading = Promise.all([loadKnowhowData({ demo, fresh: view.fresh }), loadExtras({ demo }), loadTeamSnapshot()]).then(([data, extras]) => {
      view.loading = null;
      if (lastPanel && key !== knowhowReloadKey(lastPanel._data.state)) { view.fresh = true; lastPanel.load(); return; }
      view.data = data;
      view.extras = extras;
      if (lastPanel?.isConnected) lastPanel.render();
    });
  }

  /** Save the plan: this device, and every Target to prefs.knowhow_wanted when Targets changed (agent/core/knowhow_keep.py). */
  savePlan(plan) {
    const { state, actions } = this._data;
    const old = view.plan;
    const clean = migratePlan({ ...plan, version: 1 }, []);
    clean.migrated = plan.migrated === true;
    view.plan = clean;
    const { migrated, ...stored } = clean;
    saveLocal(planKey(state), stored);
    if (JSON.stringify(plansToWanted(old)) !== JSON.stringify(plansToWanted(clean))) saveWanted(state, actions, plansToWanted(clean));
  }

  context() {
    const { state, actions } = this._data;
    const data = view.data || (view.empty ||= { books: [], pending: [], catalog: buildCatalog(), scan: null, loaded: false });
    const wanted = wantedNeverSaved(state) ? [] : wantedList(state);
    if (!view.plan) {
      view.plan = loadPlan(wanted, planKey(state));
      if (view.plan.migrated && view.plan.targets.length) saveLocal(planKey(state), { ...view.plan, migrated: undefined });
    }
    if (view.template && !view.plan.targets.length) {
      const t = targetFromTemplate(view.template);
      if (t) view.plan = upsertTarget(view.plan, t);
      view.template = null;
    }
    const plan = view.plan;
    const target = activeTarget(plan);
    const books = memo("books", [data.books, plan], () => mergeBooks(data.books, plan));
    const mock = state?.bridgeKind === "mock";
    const setPref = typeof actions?.setPref === "function" ? actions.setPref : null;
    const savable = (name) => Boolean(setPref) && (mock || Boolean(protocol?.definitions?.profile?.properties?.prefs?.properties?.[name]));
    const roster = ownedIdols(state);
    const haloSaved = state?.prefs?.halo_book?.[0] || null;
    return {
      state, data, books, plan, target, memo,
      byFp: memo("byFp", [books, data.pending], () => new Map([...data.pending, ...books].map((b) => [b.fingerprint, b]))),
      // library hits / coverage follow the current Target; without one, the saved wanted list
      wanted: memo("wanted", [target, target ? null : JSON.stringify(wanted)], () => (target ? targetToWanted(target) : wanted)),
      mainFp: target ? plan.main[target.id] || null : null,
      get mainBook() { return this.byFp.get(this.mainFp) || null; },
      team: this.team(state),
      readTeam: state?.host?.team_screen === true && actions?.readTeamScreen ? async () => teamNames(await actions.readTeamScreen()) : null,
      roster: stable("roster", roster.idols), ownsP: roster.any,
      effects: memo("effects", [data.books], () => effectIndex(data.books)),
      // 推荐卖出: every Target's entries (the list knowhow_keep sells by after a Produce), the scanned library only
      sell: (strategy) => memo(`sell:${strategy}`, [data.books, data.scan, plan, target ? null : JSON.stringify(wanted)], () => {
        const list = plan.targets.length ? plansToWanted(plan) : wanted;
        return { ...sellAdvice(data.books, list, { strategy, countsOk: libraryCountsOk(data.books, data.scan) }), countsOk: libraryCountsOk(data.books, data.scan) };
      }),
      locate: (book) => gridLocation(book, books, data.scan, data.pending.length),
      halo: {
        can: savable("halo_book"), saved: haloSaved, entry: autoStepBook,
        is: (book) => { const entry = haloSaved && autoStepBook(book); return Boolean(entry && Object.keys(entry).every((k) => entry[k] === haloSaved[k])); },
        why: (book) => (Number.isInteger(book.eval_value) ? "书名或四项能力未读取" : "評価値未读取"),
        set: (book) => setPref("halo_book", [autoStepBook(book)]),
      },
      autoBooks: {
        can: savable("auto_step_books"), is: (entries) => JSON.stringify(state?.prefs?.auto_step_books ?? null) === JSON.stringify(entries),
        set: (entries) => setPref("auto_step_books", entries),
      },
      scan: this.scanControl(books, data),
      setTab: typeof actions?.setTab === "function" ? actions.setTab : null,
      paint: (change) => this.paint(change),
      save: (next, after = null) => this.paint(() => { after?.(); (lastPanel || this).savePlan(next); }),
      go: (sub) => { this.go(sub); },
      show: (fingerprint) => { showBook(fingerprint); this.go("library"); },
    };
  }

  team(state) {
    const team = profileTeam(state);
    if (!team.slots.length && view.extras?.demoTeam) return stable("team", { ...view.extras.demoTeam, label: "示例编队" });
    return stable("team", { ...team, label: ["W.I.N.G. 编队", team.slots.length > 1 ? snapshotWhen(teamSnapshot()) : ""].filter(Boolean).join(" · ") });
  }

  /**
   * 读取书库: the button (补读 when only new books are missing), or the progress while the host runs it. Same gate as
   * 扫描持有卡 (knowhow-scan.js); the dialog offers 完整扫描 / 补读新书 and starts nothing by itself.
   */
  scanControl(books, data) {
    const { state, actions } = this._data;
    const host = state?.host?.knowhow_scan;
    const developer = state?.prefs?.developer === true;
    const gate = knowhowScanGate(state?.policy, state?.host);
    const sync = librarySync(data.books, data.scan, data.pending.length);
    const topup = sync.state === "topup" && Boolean(data.books.length);
    const open = (mode = topup ? "newest" : "scan") => openKnowhowScanConfirm({ mode, count: topup ? sync.count : 0, pendingResume: host?.pending_resume || null, onConfirm: (chosen) => actions.knowhowScanStart?.(chosen, chosen === "newest" ? sync.count : 0) });
    const status = scanStatus(data.books, data.scan, data.pending.length);
    const when = data.scan?.scanned_at ? formatTime(data.scan.scanned_at).slice(0, 5) : "";
    return {
      gate: { ...gate, title: gateTitle(gate, developer) }, open,
      stamp: when, stampTitle: [status.text, ...status.extra].filter(Boolean).join("\n"),
      line: (focusKey, { primary = false } = {}) => {
        if (gate.running) return knowhowScanProgress(host, { onStop: () => actions.knowhowScanStop?.() });
        const button = btn(primary ? "btn-primary" : "btn-small", primary ? gate.label : topup ? `补读 ${sync.count} 本` : "读取", focusKey, () => open(), { disabled: !gate.ready, title: gateTitle(gate, developer) });
        button.dataset.knowhowScan = gate.ready ? "ready" : gate.blocker ? "blocked" : "pending";
        return button;
      },
      note: developer && gate.detail ? h("p", { class: "dim kh-scan-dev" }, gate.detail) : null,
      /** The last scan that ended early, as a reminder. */
      notice: () => {
        const note = knowhowScanResultNote(host, { developer });
        if (!note || note.dataset.knowhowScanNote === "scanned" || /^(newest_read|library_up_to_date)$/.test(note.dataset.knowhowScanNote)) return null;
        return { key: `kh-scan-${note.dataset.knowhowScanNote}`, kind: "读取", tone: "warn", text: note.textContent, scan: true };
      },
    };
  }

  /** Change the page state and redraw in place: moved parts slide, scroll and focus stay. Returns the page root. */
  paint(change) {
    const panel = lastPanel?.isConnected ? lastPanel : this;
    if (!panel.isConnected) { change?.(); return null; }
    flip(panel, () => { change?.(); panel.render(); });
    return panel.querySelector(".lib-root");
  }

  go(sub) {
    view.touched = true;
    const same = view.sub === sub;
    const panel = lastPanel?.isConnected ? lastPanel : this;
    view.sub = sub;
    panel.render();
    if (!same) panel.querySelector(`[data-focus-key="kh-sub-${sub}"]`)?.focus({ preventScroll: true });
  }

  notices(ctx) {
    const { state, actions } = this._data;
    const items = [ctx.scan.notice(), ...libraryNotices(ctx)].filter(Boolean);
    const open = openNotes(state, items, gameDay(state.now ? new Date(state.now) : new Date()));
    const rows = open.map((n) => ({ ...n, action: n.scan ? (ctx.scan.gate.ready ? { label: "继续", focusKey: `${n.key}-go`, onclick: () => ctx.scan.open("scan") } : null)
      : { label: "查看", focusKey: `${n.key}-go`, onclick: () => ctx.paint(() => showStatus(n.status)) } }));
    return noticeCard(rows, { onClose: () => actions.closeNotes?.(open) });
  }

  /** Sub-page tabs: step marks until a library and a Target exist (the page's guide), then the book and Target counts. */
  tabs(ctx) {
    const read = ctx.data.books.length > 0;
    const saved = ctx.plan.targets.length > 0;
    const steps = read && saved ? {} : { library: read ? "✓" : "1", goals: saved ? "✓" : "2", bring: "3" };
    const counts = { library: libraryTotal(ctx.data, ctx.books), goals: ctx.plan.targets.length };
    return h("nav", { class: "segmented sub", "aria-label": "ノウハウ", dataset: { key: "kh-sub" } }, SUBPAGES.map(([k, label]) => h("button", { type: "button", class: `segment${view.sub === k ? " is-selected" : ""}`, "aria-pressed": String(view.sub === k), dataset: { focusKey: `kh-sub-${k}` },
      onclick: () => { if (view.sub !== k) this.go(k); } }, steps[k] ? h("i", { class: `kh-step${steps[k] === "✓" ? " is-done" : ""}` }, steps[k]) : null, label, !steps[k] && counts[k] ? h("small", { class: "num" }, String(counts[k])) : null)));
  }

  render() {
    const kept = this.capture();
    const ctx = this.context();
    if (!view.touched && !view.chosen && ctx.data.loaded) {
      view.chosen = true;
      if (ctx.books.length && ctx.target) view.sub = "bring";   // 带书 is the main page once there is a library and a Target
    }
    if (lib.open === "first" && ctx.books.length) lib.open = libraryRows(ctx.books, ctx.wanted, { sort: lib.sort })[0]?.book.fingerprint;
    clear(this);
    this.className = "panel knowhow-panel";
    const loading = Boolean(view.loading) && !ctx.data.loaded;
    const body = loading ? h("p", { class: "none dim", role: "status" }, "正在读取本地记录…")
      : view.sub === "library" ? libraryPage(ctx) : view.sub === "goals" ? goalsPage(ctx) : bringPage(ctx);
    const scroll = h("div", { class: "panel-scroll page", dataset: { scrollKey: `knowhow-${view.sub}`, sub: view.sub } },
      h("div", { class: "lib-root" }, this.tabs(ctx), view.sub === "library" && !loading && !ctx.scan.gate.running ? this.notices(ctx) : null, body));
    this.append(scroll);
    this.restore(scroll, kept);
  }

  /** What a redraw must keep: scroll positions, opened folds, focus with its caret. */
  capture() {
    const old = this.querySelector(".panel-scroll");
    if (!old) return null;
    view.scroll[old.dataset.sub] = old.scrollTop;
    const active = document.activeElement;
    const focus = active?.dataset?.focusKey && this.contains(active) ? { key: active.dataset.focusKey, start: active.selectionStart ?? null, end: active.selectionEnd ?? null } : null;
    return { focus, open: new Set([...this.querySelectorAll("details[open][data-open-key]")].map((el) => el.dataset.openKey)),
      scrolls: new Map([...this.querySelectorAll("[data-scroll-key]")].map((el) => [el.dataset.scrollKey, [el.scrollTop, el.scrollLeft]])) };
  }

  restore(scroll, kept) {
    if (kept) {
      for (const el of this.querySelectorAll("details[data-open-key]")) if (kept.open.has(el.dataset.openKey)) el.open = true;
      for (const el of this.querySelectorAll("[data-scroll-key]")) { const at = kept.scrolls.get(el.dataset.scrollKey); if (at && el !== scroll) [el.scrollTop, el.scrollLeft] = at; }
    }
    scroll.scrollTop = view.scroll[view.sub] || 0;
    if (!kept?.focus) return;
    const el = [...this.querySelectorAll("[data-focus-key]")].find((x) => x.dataset.focusKey === kept.focus.key && !x.disabled);
    if (!el) return;
    el.focus({ preventScroll: true });
    if (kept.focus.start !== null && typeof el.setSelectionRange === "function") {
      try { el.setSelectionRange(kept.focus.start, kept.focus.end); } catch { /* not a text field */ }
    }
  }
}
customElements.define("sc-knowhow-panel", KnowhowPanel);
