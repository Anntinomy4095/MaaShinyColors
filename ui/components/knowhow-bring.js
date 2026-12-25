// ③ 带书: what this run gives (book, entries), then the books to bring with all their entries, then the team. A tap on a book
// or a face changes it and the result follows. S.T.E.P. has 合书 (the whole route: 采集 → 剥离 → 中间书 → 成品) and 剥离 (one book,
// keep the chosen entries); say "Halo" brings one book. The plan is knowhow-rules.js planBooks; display only.
import { h, symBtn, glyph } from "./dom.js";
import { IDOL_UNITS, normalizeName, POSITIONS, POSITION_LABEL } from "./knowhow-data.js";
import { TARGET_TEMPLATES, newId, setActive, setMain, targetFromTemplate, upsertTarget } from "./knowhow-plan.js";
import {
  HALO_DISCOUNT, HALO_INPUTS, MAX_ENTRIES, STEP_INPUTS, companions, evaluateBook, finishSteps, haloRank, headOf, isTransferable, keepTarget, leftovers, neededUnits,
  planBooks, slotCount, stepIssues, stepRows, targetHits, usableFor,
} from "./knowhow-rules.js";
import { PER_PAGE, autoStepBook, knowhowKind, searchRecipe, teamFromIdols } from "./knowhow-views.js";
import { bookLabel, btn, copyText, coverIdol, flag, fullEntries, goalBar, idolGrid, isWide, keyed, plainName, seg, sourceText, statText, unitIdols, unitOf } from "./knowhow-ui.js";
import { STALLED, addRun, bookName, historySection, recordForm, resultCard, workflowState } from "./knowhow-workflow.js";
import { toast } from "./common.js";
import { bookCover, face, unitBar } from "./idol-art.js";
import { play } from "./motion.js";
import { pager } from "./pager.js";
import { booksTip, gainTip, routeTip, usesTip } from "./tip.js";

export const SEATS = ["P", "S1", "S2", "S3", "S4", "Guest"];
const RUNS = { halo: ['say "Halo"', HALO_INPUTS], step: ["S.T.E.P.", STEP_INPUTS] };
const USES = [["merge", "合书"], ["purge", "剥离"]];
const KIND = { dig: "采集", strip: "剥离", merge: "中间书" };
const PAGE = 3;
const OTHER = "其他途径";
const fresh = () => ({ step: null, slot: 0, page: 0, open: null, scope: "pick", lane: "", who: "", lead: {}, keeps: {}, force: new Set(), skip: new Set(), pins: {}, record: null, rest: false });

// goal = the template picked for a run ("" = the current Target); names = the user's own seats (null = the team read by Maa)
export const bring = { run: "", use: "merge", goal: { step: "", halo: "" }, position: "", source: null, names: null, read: false, busy: false, seat: -1, unit: "", ...fresh() };

/** Seats of a profile team: idol names in SEATS order, "" = unread. */
export function seatNames(team) {
  return SEATS.map((label, i) => team.slots.find((s) => (i ? s.label : s.slot) === label)?.idol || "");
}

/** The Target 带书 works on: {target, saved}. A template pick stays unsaved until it is kept or a book is registered for it. */
export function bringTarget(ctx, run) {
  const fits = (t) => Boolean(t) && (run === "step" || t.scenario !== "step");
  const key = bring.goal[run];
  const own = fits(ctx.target) ? ctx.target : ctx.plan.targets.find(fits);
  if (!key && own) return { target: own, saved: true };
  const template = key || (run === "halo" ? "base" : "step");
  return { target: ctx.memo(`tpl:${template}`, [template], () => targetFromTemplate(template, `t-${template}`)), saved: false, template };
}

export function bringPage(ctx) {
  const { books, plan, team: profile } = ctx;
  const view = bring;
  const paint = (patch = {}) => ctx.paint(() => Object.assign(view, patch));
  const run = view.run || (ctx.target?.scenario === "halo" || !ctx.target ? "halo" : "step");
  const { target, saved, template } = bringTarget(ctx, run);
  const flow = workflowState({ plan, books, target });
  const names = view.names || seatNames(profile);
  const key = names.join("|");
  const team = ctx.memo("bring-team", [key, Boolean(view.names), profile.verified], () => ({ ...teamFromIdols(names.filter(Boolean)), verified: view.names ? names.some(Boolean) : profile.verified }));
  const many = run === "step";
  const find = (fp) => ctx.byFp.get(fp) || null;
  const pins = Object.fromEntries(Object.entries(view.pins).map(([k, fp]) => [k, find(fp)]).filter(([, b]) => b));
  const usable = (b) => usableFor(b, team) !== "blocked";
  const switchTo = (patch) => ctx.paint(() => Object.assign(view, fresh(), patch));

  /** Every step of the current use; Halo and a single 剥离 have one. */
  function route() {
    const single = (step) => ({ steps: finishSteps([{ final: true, nth: 0, only: null, ...step }], { seats: names, roster: ctx.roster, pins }), absent: [], direct: [], ready: [], done: null, base: null });
    if (!many) {
      const best = haloRank(books, target, team, { position: view.position, limit: 1 }).picks[0]?.book || null;
      const out = single({ id: "halo", kind: "merge", target, inputs: [{ book: best }] });
      Object.assign(out.steps[0], { inputs: out.steps[0].inputs.slice(0, HALO_INPUTS), auto: [{ book: best }] });
      return out;
    }
    if (view.use === "merge") return planBooks(books, target, { seats: names, team, roster: ctx.roster, mainBook: flow.mainBook, lead: view.lead, pins, keeps: view.keeps, force: view.force, skip: view.skip });
    const source = find(view.source) || [...books].filter((b) => usable(b) && targetHits(b, target).some((r) => isTransferable(r.name)))
      .sort((a, b) => targetHits(b, target).length * 2 + leftovers(b, target).length - targetHits(a, target).length * 2 - leftovers(a, target).length)[0] || books.find(usable);
    if (!source) return { steps: [], absent: [], direct: [], ready: [], done: null, base: null };
    const keep = keepTarget(target, view.keeps.purge || targetHits(source, target).filter((x) => isTransferable(x.name)).map((x) => x.name));
    return single({ id: "purge", kind: "strip", source, target: keep, inputs: [{ book: source }, ...companions(source, keep, books, usable).map((book) => ({ book }))] });
  }
  const routed = ctx.memo("route", [books, target, run, view.use, view.position, view.source, key, team, flow.mainBook, view.lead, view.pins, view.keeps, view.force, view.skip, ctx.roster], route);
  const steps = routed.steps;
  const runs = steps.filter((s) => s.kind !== "dig");
  const canRun = (s) => s.kind !== "dig" && s.inputs.every((x) => x.book);
  const now = steps.find((s) => s.id === view.step) || runs.find(canRun) || runs[0] || steps[0] || null;

  /** One run's outcome per needed entry: how many inputs carry it, whether the new book can hold it, whether this run can find it. */
  function outcome(step, inputs = step.inputs) {
    const own = inputs.map((x) => x.book).filter(Boolean);
    const made = inputs.filter((x) => x.from).map((x) => ({ rows: x.from.makes }));
    const taken = new Set();
    const rows = (step.only || neededUnits(step.target)).map((u) => {
      const held = own.map((b) => targetHits(b, step.target, [u])[0]).filter(Boolean);
      const kept = [...held.filter((x) => isTransferable(x.name)), ...made.map((m) => targetHits(m, step.target, [u])[0]).filter(Boolean)];
      const top = [...(kept.length ? kept : held)].sort((a, b) => (b.level || 0) - (a.level || 0))[0];
      for (const x of [...held, ...kept]) taken.add(x.name);
      const dig = !many && /say "Halo"/.test(sourceText(u.items[0].name));
      return { u, n: kept.length, name: top?.name || plainName(u.label), level: top?.level, state: kept.length ? "got" : held.length ? "once" : dig ? "dig" : "miss" };
    });
    const heads = own.map((b) => headOf(b)).filter(Boolean);
    const all = new Map([...own, ...made].flatMap((b) => b.rows).sort((a, b) => (a.level || 0) - (b.level || 0)).map((r) => [r.name, r]));
    const rest = [...all.values()].filter((r) => !taken.has(r.name) && !heads.some((x) => x.name === r.name)).reverse();
    const n = (state) => rows.filter((r) => r.state === state).length;
    return { rows, rest, heads, size: slotCount(stepRows({ ...step, inputs }).map((r) => r.name)), total: rows.length, got: n("got") + (many ? 0 : n("once")), dig: n("dig") };
  }

  // ---- header: scenario, use, Target
  function pickGoal(value) {
    if (value.startsWith("tpl:")) { switchTo({ goal: { ...view.goal, [run]: value.slice(4) } }); return; }
    const next = { goal: { ...view.goal, [run]: "" } };
    if (value === ctx.target?.id) switchTo(next); else ctx.save(setActive(plan, value), () => Object.assign(view, fresh(), next));
  }
  function goalSelect() {
    const option = (value, text, on) => h("option", { value, selected: on || null }, text);
    const own = plan.targets.filter((t) => many || t.scenario !== "step");
    const tpls = [...TARGET_TEMPLATES].filter((t) => many || t.scenario !== "step").sort((a, b) => Number(b.scenario === run) - Number(a.scenario === run));
    const el = h("select", { class: "select select-compact goal", "aria-label": "目标", dataset: { focusKey: "kh-bring-goal" }, onchange: () => pickGoal(el.value) },
      own.length ? h("optgroup", { label: "我的目标" }, own.map((t) => option(t.id, t.name, saved && t.id === target.id))) : null,
      h("optgroup", { label: "模板" }, tpls.map((t) => option(`tpl:${t.key}`, t.name, !saved && template === t.key))));
    return h("div", { class: "select-wrap" }, el);
  }
  /** The plan with this template kept as a Target (registering a book or a main book needs one). */
  function keepGoal() {
    if (saved) return { next: plan, id: target.id };
    const have = plan.targets.find((t) => t.source === `template:${template}`);
    const t = have || targetFromTemplate(template, newId());
    const next = setActive(have ? plan : upsertTarget(plan, t), t.id);
    return { next, id: next.targets.some((x) => x.id === t.id) ? t.id : null };
  }
  const withGoal = (change, after = null) => {
    const { next, id } = keepGoal();
    if (!id) { toast("最多 12 个目标", "neutral"); return; }
    ctx.save(change(next, id), () => { view.goal = { ...view.goal, [run]: "" }; after?.(); });
  };

  const gainRow = (r, mark) => h("li", { class: `gain k-${knowhowKind(r.name)} is-${r.state}`, title: r.name }, h("span", { lang: "ja" }, r.name), mark);
  /** 采集: entries no usable book holds, by the scenario that gives them. */
  function digCard() {
    const by = new Map();
    for (const u of now.units) { const src = sourceText(u.items[0].name) || OTHER; by.set(src, [...(by.get(src) || []), u]); }
    return h("section", { class: "shelf yield", dataset: { key: "yield" } }, h("div", { class: "row" }, h("h2", {}, "书库缺少的条目"), h("span", { class: "dim num" }, `${now.units.length} 条`),
      ctx.setTab ? btn("btn-small push", "前往 Produce", "kh-dig-go", () => ctx.setTab("produce")) : null),
    [...by].map(([src, units]) => h("div", { class: "dig-group" }, h("div", { class: "row" }, h("b", {}, src)), h("ul", { class: "gains" }, units.map((u) => gainRow({ name: plainName(u.label), state: "miss" }, null))))));
  }

  function hero(step) {
    const strip = step.kind === "strip";
    const out = outcome(step);
    const source = strip ? step.source : null;
    const kept = strip ? new Set(step.target.items.map((i) => i.name)) : null;
    const head = strip ? headOf(source)?.name : null;
    const drop = strip ? source.rows.filter((r) => !kept.has(r.name) && r.name !== head) : [];
    const have = out.got + out.dig;
    const name = !step.final ? (strip ? "剥离" : "中间书") : !many || step.id === "purge" ? "新书" : step.nth ? `成品 ${step.nth}/3` : "成品";
    const MARK = { miss: (r) => { const src = sourceText(r.u?.items[0].name || r.name); return h("small", {}, src ? `缺 · ${src}` : "缺"); }, dig: () => h("small", { class: "tag sky" }, "本局可得"), once: () => (many ? h("small", { class: "tag" }, "仅本局") : [h("small", { class: "tag" }, "仅本局"), lv]) };
    let lv = null;
    const lvOf = (r) => h("b", { class: "num", title: !many && HALO_DISCOUNT[r.level] ? `習得 -${HALO_DISCOUNT[r.level]}%` : null }, r.level ? `Lv${r.level}` : "");
    const mark = (r) => { lv = r.level ? lvOf(r) : null; return MARK[r.state]?.(r) || (many ? h("i", { class: "pips", title: `${r.n} 本带有` }, [0, 1, 2].map((i) => h("b", { class: i < r.n ? "on" : null }))) : lvOf(r)); };
    const setKeep = (next) => paint({ keeps: { ...view.keeps, [step.id]: [...next] }, page: 0 });
    const toggle = (r) => {
      const on = kept.has(r.name);
      const hit = out.rows.find((x) => x.name === r.name);
      const can = isTransferable(r.name);
      return h("li", {}, h("button", { type: "button", class: `gain k-${knowhowKind(r.name)}${on ? "" : " is-off"}`, "aria-pressed": String(on), disabled: can ? null : true, title: `${r.name} Lv${r.level ?? "?"}`, dataset: { focusKey: `kh-keep-${r.name}` },
        onclick: () => { const next = new Set(kept); if (on) next.delete(r.name); else next.add(r.name); setKeep(next); } }, h("span", { lang: "ja" }, r.name), on && hit ? mark(hit) : h("small", {}, can ? "移除" : "不写入新书")));
    };
    const over = many && !strip && out.size > MAX_ENTRIES;
    // Halo: one book cannot hold them all; a S.T.E.P. can bring more together
    const more = many ? 0 : ctx.memo("reach", [books, target, team], () => neededUnits(target).filter((u) => books.some((b) => usable(b) && targetHits(b, target, [u]).some((x) => isTransferable(x.name)))).length);
    const restList = () => h("ul", { class: "gains" }, out.rest.map((r) => gainRow({ name: r.name, state: "got" }, isTransferable(r.name) ? h("b", { class: "num" }, r.level ? `Lv${r.level}` : "") : h("small", { class: "tag" }, "仅本局"))));
    const order = ["got", "dig", "once", "miss"];
    const facts = issues(step);
    return h("section", { class: "shelf yield", dataset: { key: "yield" }, "aria-label": "产出" },
      h("div", { class: "yield-top" }, h("span", { class: "yield-book" }, bookCover(step.maker, !step.final)),
        h("div", { class: "yield-main" }, h("div", { class: "row" }, h("b", { lang: "ja" }, step.maker || "P 未选择"), h("span", { class: `tag ${step.final ? "violet" : "sky"}` }, name),
          many ? h("span", { class: "dim push", title: step.final && !strip ? "Auto 会混入 ファンの声援" : null }, step.final && !strip ? "手动培育" : "可用 Auto") : null),
        h("div", { class: "row" }, h("span", { class: "yield-n num" }, String(have), h("small", {}, `/${out.total}`)), goalBar(out.got, out.total, { dig: out.dig })),
        strip ? h("div", { class: "row" }, h("span", { class: "dim cut" }, "由", h("span", { lang: "ja" }, `「${bookLabel(source)}」`), "剥离"), step.id === "purge" ? null
          : btn("btn-small btn-text push", "跳过", "kh-strip-skip", () => paint({ skip: new Set([...view.skip, source.fingerprint]), force: new Set([...view.force].filter((x) => x !== source.fingerprint)), step: null }))) : null)),
      h("div", { class: "row sub-head" }, h("h3", {}, strip ? "保留的条目" : many ? "预计获得" : "获得条目"), gainTip(run, strip),
        strip ? [h("span", { class: "dim num" }, `保留 ${out.total} · 移除 ${drop.length}`), btn("btn-small btn-text push", kept.size ? "清空" : "按目标选", "kh-keep-all", () => (kept.size ? setKeep([]) : paint({ keeps: Object.fromEntries(Object.entries(view.keeps).filter(([k]) => k !== step.id)) })))]
          : [many ? h("span", { class: "dim" }, "重复本数越多，越易继承") : null, h("span", { class: `num push${over ? " over" : " dim"}`, title: "条目数" }, `${out.size}/${MAX_ENTRIES}`)]),
      h("ul", { class: "gains" }, strip ? source.rows.filter((r) => r.name !== head).map(toggle) : [...out.rows].sort((a, b) => order.indexOf(a.state) - order.indexOf(b.state) || b.n - a.n).map((r) => gainRow(r, mark(r)))),
      out.heads.length ? h("p", { class: "head-line" }, h("span", { class: "tag violet" }, "头"), h("span", { lang: "ja", class: "cut" }, [...new Set(out.heads.map((r) => r.name))].join(" / ")), h("span", { class: "dim push" }, "必定继承")) : null,
      facts.length ? h("ul", { class: "facts" }, facts.map(([text, label, focusKey, act]) => h("li", {}, text, label ? symBtn("next", "", label, focusKey, act) : null))) : null,
      more > have ? h("div", { class: "row merge-hint" }, h("span", { class: "num" }, `合书上限 ${more}/${out.total}`), btn("btn-small push", "查看路线", "kh-halo-merge", () => switchTo({ run: "step", use: "merge", goal: { ...view.goal, step: view.goal.halo || (saved ? "" : template) } }))) : null,
      out.rest.length && !strip && isWide() ? h("div", { class: "rest is-open" }, h("div", { class: "row" }, h("h3", {}, "其他条目"), h("span", { class: "num dim" }, String(out.rest.length))), restList()) :
      out.rest.length && !strip ? h("details", { class: "rest", dataset: { openKey: "kh-rest" } }, h("summary", {}, "其他条目", h("span", { class: "num dim" }, String(out.rest.length)), glyph("chevron", { size: 14 })),
        restList()) : null);
  }

  /** What to look at before this run: [text, action label, focus key, action]. */
  function issues(step) {
    const list = [];
    if (many) {
      for (const x of stepIssues(step, { team })) {
        const dirty = x.code === "excluded" && view.use === "merge" ? x.books.filter((b) => !view.force.has(b.fingerprint)) : [];
        list.push(dirty.length ? [x.text, "先剥离", "kh-fact-strip", () => paint({ force: new Set([...view.force, ...dirty.map((b) => b.fingerprint)]), skip: new Set([...view.skip].filter((fp) => !dirty.some((b) => b.fingerprint === fp))), step: null })] : [x.text]);
      }
      if (!step.maker) list.push([step.final ? "P 未选择" : "持有的 P 均与编队或带入的书同名"]);
      if (step.kind === "merge" && step.final && routed.direct.length) list.push([`无法写入新书，直接带入原书：${routed.direct.map((u) => u.label).join("、")}`]);
      if (flow.runs.failures >= STALLED) list.push([`连续 ${flow.runs.failures} 次未取得进展`, "调整目标", "kh-fact-goal", () => ctx.go("goals")]);
    } else {
      const book = step.inputs[0]?.book;
      const bad = book ? evaluateBook(book, step.target).excluded : [];
      if (bad.length) list.push([`含排除条目：${bad.join("、")}`]);
      if (book && !book.complete) list.push(["条目未读完，可能含有其他目标条目"]);
    }
    return list;
  }

  // ---- books
  const count = (rows, stats) => h("span", { class: "dim num push", title: stats ? "Vo/Da/Vi/Me" : null }, stats ? `${stats} · ` : "", `${rows.length} 条`);
  const wants = (rows, step) => new Set(targetHits({ rows }, step.target, step.only).map((r) => r.name));
  function bookCard(step) {
    const strip = step.kind === "strip";
    const blocked = (b) => !usable(b);
    const candidates = () => {
      const i = view.slot;
      const at = step.inputs[i]?.book;
      const id = `${step.id}:${i}`;
      const source = strip && !i;
      const others = step.inputs.filter((_, j) => j !== i);
      const used = (b) => others.filter((x) => x.book === b).length >= (b.count || 1);
      const best = source ? step.source : step.auto[i]?.book;
      const all = view.scope === "all";
      const lane = view.lane || unitOf((at || best)?.idol) || IDOL_UNITS[0][0];
      const found = ctx.memo("candidates", [routed, step, i, view.scope, lane, view.who, view.slot], () => {
        const score = (b) => { const o = outcome(step, step.inputs.map((x, j) => (j === i ? { book: b } : x))); return (o.got + o.dig) * 100 + o.rows.reduce((n, r) => n + (r.state === "got" ? r.n * 5 + (r.level || 0) / 2 : 0), 0) - (strip ? b.rows.length * 4 : 0); };
        let list;
        if (!many && !all) list = haloRank(books, target, team, { position: view.position, limit: 15 }).picks.map(({ book }, n) => ({ b: book, s: -n, no: "" }));
        else {
          const pool = all ? books.filter((b) => (view.who ? b.idol === view.who : unitIdols(lane).includes(b.idol) || (!b.idol && lane === IDOL_UNITS[0][0])))
            : books.filter((b) => !used(b) && (source ? b.rows.length > 5 : strip || targetHits(b, step.target, step.only).length || b === best));
          // the full score needs every input: rank by hits first, then score the best ones
          const near = all || pool.length < 40 ? pool : [...pool].sort((a, b) => targetHits(b, step.target, step.only).length - targetHits(a, step.target, step.only).length).slice(0, 40);
          list = near.map((b) => ({ b, s: score(b), no: blocked(b) ? "编队内" : b !== at && used(b) ? "已带入" : "" }));
        }
        list.sort((x, y) => Number(y.b === best) - Number(x.b === best) || Number(Boolean(x.no)) - Number(Boolean(y.no)) || y.s - x.s);
        return all ? list : [...list.filter((x) => !x.no).slice(0, 13), ...list.filter((x) => x.no).slice(0, 2)];
      });
      const pages = Math.ceil(found.length / PAGE);
      const page = Math.min(view.page, Math.max(0, pages - 1));
      const choose = (b) => {
        const root = ctx.paint(() => {
          if (step.id === "purge" && !i) { Object.assign(view, fresh(), { source: b.fingerprint }); return; }
          const { [id]: old, ...left } = view.pins;
          Object.assign(view, { pins: b === best ? left : { ...left, [id]: b.fingerprint }, open: null });
        });
        play(root?.querySelector(".yield-book"), [{ transform: "scale(.92) rotate(-4deg)" }, { transform: "none" }], { duration: 360 });
      };
      return h("div", { class: "swap-books", dataset: { key: "cand" } },
        h("div", { class: "row swap-head" }, seg("候选范围", [["pick", "推荐"], ["all", "全书库"]], view.scope, (scope) => paint({ scope, page: 0 }), "kh-cand"), h("span", { class: "dim num push" }, `${found.length} 本`)),
        all ? [keyed(unitBar(lane, (u) => paint({ lane: u, who: "", page: 0 })), "kh-cand-unit"), idolGrid(unitIdols(lane), (n) => ({ on: view.who === n }), (n) => paint({ lane, who: view.who === n ? "" : n, page: 0 }), "kh-cand-idol")] : null,
        found.length ? null : h("p", { class: "dim swap-none" }, all ? "该组合暂无书籍" : "暂无其他推荐"),
        h("div", { class: "swap-page" }, found.slice(page * PAGE, (page + 1) * PAGE).map(({ b, no }) => h("button", { type: "button", class: `book-row${at === b ? " is-on" : ""}`, "aria-pressed": String(at === b), disabled: Boolean(no) || null,
          dataset: { key: `p-${b.fingerprint}`, focusKey: `kh-cand-${b.fingerprint}` }, onclick: () => choose(b) },
        bookCover(coverIdol(b)), h("span", { class: "book-main" }, h("span", { class: "row" }, h("b", { lang: "ja" }, bookLabel(b)), at === b ? flag("已选", "ok") : b === best ? flag("推荐", "violet") : no ? flag(no, "warn") : null, b.fingerprint === flow.mainFp ? flag("主书") : null, count(b.rows)), fullEntries(b.rows, wants(b.rows, step), headOf(b)))))),
        keyed(pager(page, pages, (to, keep) => { paint({ page: to }); if (keep) document.querySelector(".knowhow-panel .swap-books .page-bar")?.focus(); }), "kh-cand-page"));
    };
    const books3 = step.inputs.map((x) => x.book).filter(Boolean);
    const all = books3.length === step.inputs.length;
    return h("section", { class: "part books", dataset: { key: "books" } }, h("div", { class: "row part-head" }, h("h2", {}, "带入"), h("span", { class: "dim num" }, `${step.inputs.length} 本`), booksTip(strip), all ? h("span", { class: "push" }, copyButton(books3)) : null),
      h("ul", { class: "book-list" }, step.inputs.map((x, i) => {
        const fixed = Boolean(x.from) || (strip && !i && step.id !== "purge");
        const on = !fixed && (view.open ?? (!many && isWide())) && view.slot === i;   // say "Halo" on the wide page lists the other books at once
        const b = x.book;
        const main = x.from ? h("span", { class: "book-main" }, h("span", { class: "row" }, h("b", { lang: "ja" }, x.from.maker || "P 未选择"), flag(x.from.kind === "strip" ? "剥离后" : "中间书", "sky"), count(x.from.makes)), fullEntries(x.from.makes, wants(x.from.makes, step)))
          : h("span", { class: "book-main" }, h("span", { class: "row" }, h("b", { lang: b ? "ja" : null, title: b?.title || null }, b ? bookLabel(b) : "未选择"), strip ? flag(i ? "辅助" : "剥离对象", i ? "" : "sky") : null, b && b.fingerprint === flow.mainFp ? flag("主书", "violet") : null, b ? count(b.rows, statText(b)) : null),
            b ? fullEntries(b.rows, wants(b.rows, step), headOf(b)) : null);
        const cover = x.from ? bookCover(x.from.maker, true) : b ? bookCover(coverIdol(b)) : h("span", { class: "tome-gap" });
        return h("li", {}, fixed ? h("div", { class: "book-row" }, cover, main)
          : h("button", { type: "button", class: `book-row${on ? " is-on" : ""}`, "aria-expanded": String(on), dataset: { focusKey: `kh-slot-${i}` }, onclick: () => paint({ slot: i, page: 0, open: !on, scope: "pick", lane: "", who: "" }) }, cover, main, glyph("chevron", { size: 16 })), on ? candidates() : null);
      })));
  }
  const copyButton = (list) => symBtn("copy", "", "复制查找方式", "kh-copy-books", async () => {
    const text = list.map((b, i) => `${list.length > 1 ? `【第 ${i + 1} 本】\n` : ""}${searchRecipe(b, ctx.locate(b), [])}`).join("\n\n");
    toast(await copyText(text) ? "已复制查找方式" : "无法写入剪贴板");
  });

  /** Steps in order; a bookmark on the cover = an intermediate book. */
  const stepper = () => h("ol", { class: "route", dataset: { key: "route" }, "aria-label": "路线" }, steps.map((s) => {
    const text = s.kind === "dig" ? KIND.dig : s.final ? (s.nth ? `成品 ${s.nth}` : "成品") : KIND[s.kind];
    return h("li", { class: s === now ? "is-on" : null }, h("button", { type: "button", "aria-pressed": String(s === now), title: s.maker ? `${text}：${s.maker}` : text, dataset: { focusKey: `kh-step-${s.id}` }, onclick: () => paint({ step: s.id, slot: 0, page: 0, open: false, record: null }) },
      s.kind === "dig" ? h("span", { class: "tome-gap num" }, String(s.units.length)) : bookCover(s.maker, !s.final), h("small", {}, text)));
  }), h("li", { class: "route-tip" }, routeTip()));

  // ---- team
  function teamCard(step) {
    const seated = [step.maker || "", ...names.slice(1)];
    const lane = view.unit || unitOf(seated[Math.max(0, view.seat)]) || IDOL_UNITS[0][0];
    const seats = h("div", { class: "seats", role: "group", "aria-label": "编队" }, seated.map((n, i) => h("button", { type: "button", class: `seat${view.seat === i ? " is-on" : ""}`, title: n || "未读取", "aria-label": `${SEATS[i]} ${n || "未读取"}`, "aria-expanded": String(view.seat === i),
      dataset: { focusKey: `kh-seat-${i}` }, onclick: () => paint({ seat: view.seat === i ? -1 : i, unit: unitOf(n) }) }, n ? face(n) : h("span", { class: "face empty" }, "+"), h("small", {}, SEATS[i]))));
    const barred = (n) => view.seat === 0 && step.barred.has(normalizeName(n));
    const unowned = (n) => view.seat === 0 && ctx.ownsP && !ctx.roster.includes(n) && n !== names[0];
    const choose = (n) => {
      if (!view.seat && !step.final) { paint({ lead: { ...view.lead, [step.id]: n }, seat: -1 }); return; }
      paint({ names: names.map((x, i) => (i === view.seat ? n : x)), read: false, seat: -1, page: 0 });
    };
    const from = view.names ? (view.read ? "游戏画面" : "手动指定") : profile.label;
    const read = !ctx.readTeam ? null : symBtn("scan", "push", "读取画面", "kh-team-read", async () => {
      paint({ busy: true });
      try {
        const got = await ctx.readTeam();
        paint({ names: got, read: true, busy: false, seat: -1, page: 0 });
        const unread = SEATS.filter((_, i) => !got[i]);
        toast(unread.length ? `已读取编队，未识别：${unread.join("、")}` : "已读取编队", unread.length ? "neutral" : "success");
      } catch (error) { paint({ busy: false }); toast(error.message || "读取失败", "danger"); }
    }, { disabled: view.busy, busy: view.busy });
    return h("section", { class: "part team", dataset: { key: "team" } },
      h("div", { class: "row part-head" }, h("h2", {}, "编队"), h("span", { class: "dim cut" }, from),
        read, view.names ? symBtn("undo", read ? "" : "push", "还原", "kh-team-reset", () => paint({ names: null, read: false, seat: -1 }))
          : profile.reason && ctx.setTab ? symBtn("next", read ? "" : "push", "设置编队", "kh-team-produce", () => ctx.setTab("produce")) : null),
      !view.names && profile.reason ? h("p", { class: "seat-note" }, profile.reason) : null,
      seats,
      step.final ? null : h("p", { class: "dim seat-why" }, "本次 P：", h("span", { lang: "ja" }, step.maker || "未选择"), "。产出的书可带入下一次"),
      view.seat < 0 ? null : h("div", { class: "swap", dataset: { key: "swap" } }, keyed(unitBar(lane, (unit) => paint({ unit })), "kh-seat-unit"),
        idolGrid(unitIdols(lane), (n) => {
          const there = seated.indexOf(n);
          const off = barred(n) && there < 0 ? "与带入的书或下一次的 P 同名" : unowned(n) ? "未持有 P 卡" : there >= 0 && there !== view.seat ? `已在 ${SEATS[there]}` : "";
          return { on: there === view.seat, disabled: Boolean(off), title: off || n };
        }, choose, "kh-seat-idol")));
  }

  // ---- footer: save the books, register the new one
  function foot(step) {
    const list = step.inputs.map((x) => x.book).filter(Boolean);
    if (list.length < step.inputs.length) return null;
    if (!many) {
      const b = list[0];
      if (!ctx.halo.can) return null;
      const on = ctx.halo.is(b);
      return h("div", { class: "row bring-foot", dataset: { key: "foot" } }, ctx.halo.saved && !on ? h("span", { class: "dim cut", lang: "ja", title: ctx.halo.saved.title }, `现为 ${ctx.halo.saved.title}`) : null,
        on ? h("span", { class: "push" }, flag("已设为 Halo 带书", "ok")) : btn("btn-primary push", "设为 Halo 带书", "kh-halo-set", () => ctx.halo.set(b), { disabled: !ctx.halo.entry(b), title: ctx.halo.entry(b) ? "Halo 的带书来源为「ノウハウ页指定」时使用" : ctx.halo.why(b) }));
    }
    // the entry a book really brings (「基礎能力値UP(+6%)」), not the Target's prefix
    const units = outcome(step).rows.filter((r) => r.u.items.some((i) => isTransferable(i.name))).map((r) => ({ ...r.u, entry: r.n ? r.name : r.u.items[0].name }));
    const inputs = list.map((b) => b.fingerprint);
    if (view.record) {
      return recordForm(ctx, { draft: view.record, units, target, inputs, setDraft: (patch) => paint({ record: { ...view.record, ...patch } }), cancel: () => paint({ record: null }),
        submit: (results, failed) => withGoal((next, id) => addRun(next, { target: { ...target, id }, inputs, results, failed }), () => Object.assign(view, { record: null, step: null, open: false })) });
    }
    return h("div", { class: "row bring-foot", dataset: { key: "foot" } }, autoTrio(list), btn("btn-primary push", "登记新书", "kh-record", () => paint({ record: { mode: "library" }, open: false }), { title: "S.T.E.P. 结束后登记得到的书" }));
  }
  /** Weekly Produce 带书「ノウハウ页指定」 (prefs.auto_step_books): Auto only looks at the picker's first screen. */
  function autoTrio(list) {
    if (!ctx.autoBooks.can) return null;
    const entries = list.map(autoStepBook);
    const ready = entries.every(Boolean);
    const far = list.filter((b) => { const loc = ctx.locate(b); return !loc.approx && loc.position > PER_PAGE; });
    const note = far.length ? h("span", { class: "tag warn", title: `${far.map(bookName).join("、")} 排在选书首屏（前 ${PER_PAGE} 本）之后，Auto 将停止` }, "首屏外") : null;
    if (ready && ctx.autoBooks.is(entries)) return [flag("已设为 Auto 带书", "ok"), note];
    return [btn("", "设为 Auto 带书", "kh-auto-trio", () => ctx.autoBooks.set(entries), { disabled: !ready, title: ready ? "周常 Produce 的带书来源为「ノウハウ页指定」时使用" : "书名、属性或評価値未读取" }), note];
  }

  /** The Target is already met, or everything the library has is already in one book. */
  function stateRow() {
    const book = routed.done || routed.base;
    const p = book ? evaluateBook(book, target).progress : null;
    return [
      book ? h("div", { class: "row main-line", dataset: { key: "main-line" } }, bookCover(coverIdol(book)), h("span", { lang: "ja", class: "cut" }, bookName(book)), routed.done ? flag("已满足目标", "ok") : h("span", { class: "tag num" }, `现有最佳 ${p.done}/${p.total}`),
        book.fingerprint === flow.mainFp ? flag("主书", "violet") : btn("btn-small push", "设为主书", "kh-route-main", () => withGoal((next, id) => setMain(next, id, book.fingerprint)))) : null,
      !book && flow.mainBook ? h("div", { class: "row main-line", dataset: { key: "main-line" } }, bookCover(coverIdol(flow.mainBook)), h("span", { lang: "ja", class: "cut" }, bookName(flow.mainBook)), flag("主书", "violet"), h("span", { class: "dim num" }, (() => { const x = evaluateBook(flow.mainBook, target).progress; return `${x.done}/${x.total}`; })()),
        symBtn("close", "push", "取消主书", "kh-main-clear", () => ctx.save(setMain(plan, target.id, null)))) : null,
      routed.ready.map(({ nth, book: b }) => h("div", { class: "row main-line" }, bookCover(coverIdol(b)), h("span", { lang: "ja", class: "cut" }, bookName(b)), flag(`成品 ${nth} 已有`, "ok"))),
    ];
  }

  const positions = !many && !target.position && target.items.some((i) => i.position);
  const top = [
    h("div", { class: "segmented run-kind", role: "group", "aria-label": "剧本", dataset: { key: "run" } }, Object.entries(RUNS).map(([k, [text, n]]) => h("button", { type: "button", class: `segment${run === k ? " is-selected" : ""}`, "aria-pressed": String(run === k), dataset: { focusKey: `kh-scn-${k}` }, onclick: () => switchTo({ run: k }) }, text, h("small", {}, `${n} 本`)))),
    h("div", { class: "row goal-row", dataset: { key: "bring-goal" } }, many ? [seg("用法", USES, view.use, (use) => switchTo({ use }), "kh-use"), usesTip()] : null, goalSelect(),
      saved ? symBtn("pencil", "", "编辑", "kh-goal-edit", () => (target.id === ctx.target?.id ? ctx.go("goals") : ctx.save(setActive(plan, target.id), () => ctx.go("goals")))) : btn("btn-small btn-text", "存为目标", "kh-goal-keep", () => withGoal((next) => next))),
    positions ? seg("位置", [["", "不限"], ...POSITIONS.map((p) => [p, POSITION_LABEL[p]])], view.position, (position) => switchTo({ position }), "kh-position") : null,
  ];
  if (!books.length) {
    return h("div", { class: "lib bring" }, h("section", { class: "shelf book-empty", dataset: { key: "yield" } }, h("b", {}, "尚未读取书库"), ctx.scan.line("kh-bring-scan", { primary: true }),
      ctx.data.pending.length ? btn("btn-small", `新获得 ${ctx.data.pending.length} 本`, "kh-bring-new", () => ctx.show(ctx.data.pending[0].fingerprint)) : null));
  }
  if (!now) {
    const none = !neededUnits(target).length;
    return h("div", { class: "lib bring" }, top, many ? stateRow() : null, h("p", { class: "none dim" }, none ? "目标没有必需或优先条目" : "书库中没有可带入的书"), none && saved ? btn("btn-small", "添加条目", "kh-bring-add", () => ctx.go("goals")) : null);
  }
  const dig = now.kind === "dig";
  return h("div", { class: "lib bring" },
    h("div", { class: "bring-top" }, top, many && view.use === "merge" ? stateRow() : null, steps.length > 1 ? stepper() : null),
    many ? resultCard(ctx, flow) : null,
    dig ? digCard() : [hero(now), h("div", { class: "bring-books" }, bookCard(now), foot(now), isWide() ? teamCard(now) : null), isWide() ? null : teamCard(now)],
    many ? historySection(ctx, flow) : null);
}
