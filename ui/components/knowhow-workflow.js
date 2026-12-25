// ノウハウ 製本 records on 带书: the state every sub-page shares (current Target, main book, runs), 登记新书 after a S.T.E.P.,
// the registered book against the main book with its decision, and the record list. Logic lives in knowhow-rules.js /
// knowhow-plan.js; display and planning only — nothing here touches the game.
import { h, symBtn, glyph, icon as line } from "./dom.js";
import { toast } from "./common.js";
import { compareResult, evaluateBook, headOf, targetHits, targetUnits, unitHit } from "./knowhow-rules.js";
import { activeTarget, decideRun, newId, parseRowsText, recordRun, removeUserBook, revertRun, runsFor } from "./knowhow-plan.js";
import { IDOL_UNITS } from "./knowhow-data.js";
import { GENERAL_IDOL, knowhowKind } from "./knowhow-views.js";
import { LEVELS, bookLabel, btn, coverIdol, flag, fullEntries, goalBar, idolPick, keyed, pill, plainName, seg, unitOf } from "./knowhow-ui.js";
import { bookCover } from "./idol-art.js";
import { pager } from "./pager.js";

export const DECISION_LABEL = { main: "设为主书", backup: "留作备用", stop: "不采用", failed: "无可用书" };
const SUGGEST = { main: ["建议设为主书", "ok"], backup: ["建议留作备用", ""], stop: ["建议不采用", "warn"] };
const PAGE = 3;
export const STALLED = 3;   // runs in a row without progress before the page says so

/** Current Target, its main book and its runs. */
export function workflowState({ plan, books, target = activeTarget(plan) }) {
  const byFp = new Map(books.map((b) => [b.fingerprint, b]));
  const mainFp = target ? plan.main[target.id] || null : null;
  return { plan, target, byFp, mainFp, mainBook: mainFp ? byFp.get(mainFp) || null : null, runs: target ? runsFor(plan, target.id) : { runs: [], failures: 0, last: null } };
}

/** Same-idol books read alike: name plus 評価値. */
export const bookName = (book) => `${bookLabel(book)}${Number.isInteger(book?.eval_value) ? ` ${book.eval_value}` : ""}`;

/**
 * 登记新书 for the step just played. draft = {mode, pick, q, page, idol, unit, lv: {entry: Lv}, text}; units = the entries the step
 * was to give. submit(results, failed) saves the run.
 */
export function recordForm(ctx, { draft, units, target, inputs, setDraft, submit, cancel }) {
  const { books, data } = ctx;
  const pending = data.pending.filter((b) => !inputs.includes(b.fingerprint));
  const d = { mode: "library", pick: pending.length === 1 ? pending[0].fingerprint : "", q: "", page: 0, idol: "", unit: "", lv: {}, text: "", ...draft };
  const list = units.length ? units : targetUnits(target).filter((u) => u.role !== "excluded");
  const nameOf = (u) => u.entry || u.items[0].name;
  const holds = (b) => list.filter((u) => unitHit(u, b.rows)).length;
  const known = new Set(books.map((b) => b.fingerprint));

  function fromLibrary() {
    const text = d.q.normalize("NFKC").trim().toLowerCase();
    const rows = [...pending.map((b) => ({ b, tag: flag("新", "new") })), ...books.filter((b) => !inputs.includes(b.fingerprint)).map((b) => ({ b, n: holds(b) }))
      .sort((x, y) => Number(y.b.source === "user") - Number(x.b.source === "user") || y.n - x.n).map(({ b }) => ({ b, tag: b.source === "user" ? flag("登记", "sky") : null }))]
      .filter(({ b }) => !text || [b.idol, b.title, ...b.rows.map((r) => r.name)].join(" ").normalize("NFKC").toLowerCase().includes(text));
    const count = Math.ceil(rows.length / PAGE);
    const page = Math.min(d.page, Math.max(0, count - 1));
    const search = h("input", { type: "search", class: "input", placeholder: "偶像、卡名或条目", "aria-label": "筛选书", value: d.q, dataset: { focusKey: "kh-rec-q" } });
    const typed = () => { if (search.value !== d.q) setDraft({ q: search.value, page: 0 }); };
    search.addEventListener("input", (e) => { if (!e.isComposing) typed(); });
    search.addEventListener("compositionend", typed);
    return [h("div", { class: "search-wrap" }, line("search", { size: 16 }), search),
      rows.length ? null : h("p", { class: "dim swap-none" }, "没有符合条件的书"),
      h("div", { class: "swap-page" }, rows.slice(page * PAGE, (page + 1) * PAGE).map(({ b, tag }) => h("button", { type: "button", class: `book-row${d.pick === b.fingerprint ? " is-on" : ""}`, "aria-pressed": String(d.pick === b.fingerprint),
        dataset: { key: `rec-${b.fingerprint}`, focusKey: `kh-rec-${b.fingerprint}` }, onclick: () => setDraft({ pick: b.fingerprint }) },
      bookCover(coverIdol(b)), h("span", { class: "book-main" }, h("span", { class: "row" }, h("b", { lang: "ja" }, bookLabel(b)), tag, d.pick === b.fingerprint ? flag("已选", "ok") : null, h("span", { class: "dim num push" }, Number.isInteger(b.eval_value) ? String(b.eval_value) : "")),
        fullEntries(b.rows, new Set(targetHits(b, target).map((r) => r.name)), headOf(b)))))),
      keyed(pager(page, count, (to) => setDraft({ page: to })), "kh-rec-page")];
  }
  function byHand() {
    const lvs = [["", "无"], ...LEVELS.map((n) => [n, String(n)])];
    const lvOf = (u) => d.lv[nameOf(u)] ?? "";
    const parsed = parseRowsText(d.text);
    const text = h("textarea", { class: "input kh-rows-input", rows: 3, placeholder: "一行一条，如 Vocal上限+ Lv5", "aria-label": "其他条目（一行一条）", dataset: { focusKey: "kh-rec-rows" }, onchange: () => setDraft({ text: text.value }) }, d.text);
    return [keyed(idolPick(d.idol, d.unit || unitOf(d.idol) || IDOL_UNITS[0][0], (unit) => setDraft({ unit }), (idol) => setDraft({ idol: d.idol === idol ? "" : idol }), "kh-rec-idol"), "kh-rec-unit"),
      h("div", { class: "chip-row" }, pill(d.idol === GENERAL_IDOL, GENERAL_IDOL, "kh-rec-general", () => setDraft({ idol: d.idol === GENERAL_IDOL ? "" : GENERAL_IDOL }))),
      h("ul", { class: "edit-rows" }, list.length > 1 ? h("li", {}, h("div", { class: "row" }, h("b", { class: "grow" }, "全部"), seg("全部 Lv", lvs, list.every((u) => lvOf(u) === lvOf(list[0])) ? lvOf(list[0]) : null, (v) => setDraft({ lv: Object.fromEntries(list.map((u) => [nameOf(u), v])) }), "kh-rec-lv-all", "uses lvs"))) : null,
        list.map((u) => h("li", {}, h("div", { class: "row" }, h("span", { class: `gain k-${knowhowKind(u.label)}`, title: nameOf(u) }, h("span", { lang: "ja" }, plainName(nameOf(u)))), seg(`${u.label} Lv`, lvs, lvOf(u), (v) => setDraft({ lv: { ...d.lv, [nameOf(u)]: v } }), `kh-rec-lv-${u.key}`, "uses lvs"))))),
      text, parsed.errors.length ? h("p", { class: "seat-note" }, parsed.errors.join("；")) : null];
  }
  const save = () => {
    // a 新获得 book is not in the library until the next scan: its content is registered so that it can be compared
    const fresh = pending.find((b) => b.fingerprint === d.pick && !known.has(b.fingerprint));
    const rows = [...Object.entries(d.lv).filter(([, level]) => level).map(([name, level]) => ({ name, level })), ...parseRowsText(d.text).rows];
    const results = d.mode === "library" ? (fresh ? [{ idol: fresh.idol, title: fresh.title, rows: fresh.rows, stats: fresh.stats, eval_value: fresh.eval_value, protected: fresh.protected }] : d.pick ? [d.pick] : [])
      : rows.length ? [{ idol: d.idol === GENERAL_IDOL ? null : d.idol, title: d.idol === GENERAL_IDOL ? "283プロのノウハウブック" : "", rows }] : [];
    if (!results.length) { toast(d.mode === "library" ? "请选择新书" : "请至少选择一条 Lv", "neutral"); return; }
    submit(results, false);
  };
  return h("section", { class: "part record", dataset: { key: "record" }, "aria-label": "登记新书" },
    h("div", { class: "row part-head" }, h("h2", {}, "登记新书"), h("span", { class: "push" }, seg("来源", [["library", "选择书"], ["manual", "手动录入"]], d.mode, (mode) => setDraft({ mode }), "kh-rec-mode"))),
    d.mode === "library" ? fromLibrary() : byHand(),
    h("div", { class: "row record-foot" }, btn("btn-small btn-text", "取消", "kh-rec-cancel", cancel), btn("btn-small push", "无可用书", "kh-rec-fail", () => submit([], true), { title: "本次没有得到可用的书，记为未取得进展" }), btn("btn-small btn-primary", "登记", "kh-rec-save", save)));
}

/** plan with the run added (and decided when it gave nothing). */
export function addRun(plan, { target, inputs, results, failed }) {
  const id = newId("r");
  const next = recordRun(plan, { target: target.id, inputs, results, id });
  return failed ? decideRun(next, id, "failed") : next;
}

/** A registered book waiting for its decision: progress, what changed against the main book, and where it goes. */
export function resultCard(ctx, flow) {
  const run = flow.runs.last;
  if (!run || run.decision) return null;
  const outputs = run.outputs.map((fp) => flow.byFp.get(fp)).filter(Boolean);
  const before = run.mainBefore ? flow.byFp.get(run.mainBefore) || null : null;
  const decide = (key, book) => { const old = ctx.plan; ctx.save(decideRun(ctx.plan, run.id, key, book?.fingerprint || null)); toast(DECISION_LABEL[key], "neutral", { action: { label: "撤销", onclick: () => ctx.save(old) } }); };
  if (!outputs.length) return h("section", { class: "part", dataset: { key: "result" } }, h("div", { class: "row part-head" }, h("h2", {}, "新书已不在书库"), btn("btn-small push", DECISION_LABEL.failed, `kh-decide-${run.id}-failed`, () => decide("failed", null))));
  return outputs.map((book) => {
    const c = compareResult(book, before, flow.target, { otherTargets: ctx.plan.targets, intermediate: Boolean(before) && run.inputs.length > 0 && !run.inputs.includes(before.fingerprint) });
    const want = (name) => targetHits(book, flow.target).some((r) => r.name === name) || (before && targetHits(before, flow.target).some((r) => r.name === name));
    const row = (r, mark, cls = "") => h("li", { class: `gain k-${knowhowKind(r.name)} ${cls}`.trim(), title: r.name }, h("span", { lang: "ja" }, r.name), mark);
    const lv = (r) => h("b", { class: "num" }, `Lv${r.level ?? "?"}`);
    const lost = c.removed.filter((r) => want(r.name));
    const lines = [...(before ? [...c.added.filter((r) => want(r.name)).map((r) => row(r, [flag("新增", "ok"), lv(r)])), ...lost.map((r) => row(r, h("small", { class: "tag warn" }, "未继承"), "is-lost")),
      ...[...c.levelUp, ...c.levelDown].filter((r) => want(r.name)).map((r) => row(r, h("b", { class: `num${r.to > r.from ? " up" : ""}` }, `Lv${r.from}→${r.to}`)))]
      : targetHits(book, flow.target).map((r) => row(r, lv(r))))];
    const facts = [c.lostRequired.length ? `失去必需条目：${c.lostRequired.join("、")}` : null, c.excludedGained.length ? `含排除条目：${c.excludedGained.join("、")}` : null,
      c.others.length ? `其他目标：${c.others.map((o) => `${o.target.name} ${o.done}/${o.total}`).join("、")}` : null].filter(Boolean);
    return h("section", { class: "shelf yield", dataset: { key: `result-${book.fingerprint}` }, "aria-label": "登记的新书" },
      h("div", { class: "yield-top" }, h("span", { class: "yield-book" }, bookCover(coverIdol(book))), h("div", { class: "yield-main" },
        h("div", { class: "row" }, h("b", { lang: "ja" }, bookLabel(book)), flag("新书", "ok"), h("span", { class: `tag push ${SUGGEST[c.decision][1]}`, title: c.reason }, SUGGEST[c.decision][0])),
        h("div", { class: "row" }, h("span", { class: "yield-n num" }, before ? h("small", {}, `${c.progress.before} → `) : null, String(c.progress.after), h("small", {}, `/${c.progress.total}`)), goalBar(c.progress.after, c.progress.total)))),
      lines.length ? h("ul", { class: "gains" }, lines) : null,
      facts.length ? h("ul", { class: "facts" }, facts.map((t) => h("li", {}, t))) : null,
      h("div", { class: "row result-acts" }, ["stop", "backup", "main"].map((k, i) => btn(`btn-small${k === c.decision ? " btn-primary" : ""}${i ? "" : " push"}`, DECISION_LABEL[k], `kh-decide-${run.id}-${k}`, () => decide(k, book)))));
  });
}

/** S.T.E.P. 记录 of the Target: what went in, what came out, what was decided; each can be undone. */
export function historySection(ctx, flow) {
  const all = ctx.plan.runs.filter((r) => r.target === flow.target?.id).reverse();
  if (!all.length) return null;
  const covers = (fps) => fps.map((fp) => { const b = flow.byFp.get(fp); return h("span", { title: b ? bookName(b) : "已不在书库" }, bookCover(coverIdol(b))); });
  return h("details", { class: "part kh-history", dataset: { openKey: "kh-history", key: "history" } },
    h("summary", { class: "row part-head" }, h("h2", {}, "S.T.E.P. 记录"), h("span", { class: "dim num" }, String(all.length)), glyph("chevron", { size: 16 })),
    h("ul", { class: "book-list" }, all.map((run) => {
      const registered = run.outputs.filter((fp) => fp.startsWith("u-") && flow.byFp.get(fp));
      const p = run.outputs.map((fp) => flow.byFp.get(fp)).filter(Boolean).map((b) => evaluateBook(b, flow.target).progress)[0];
      return h("li", { class: run.reverted ? "is-reverted" : null }, h("div", { class: "row history-row" }, h("span", { class: "num dim" }, (run.at || "").slice(5, 10)), h("span", { class: "history-books" }, covers(run.inputs)), h("i", { class: "history-arrow" }),
        h("span", { class: "history-books" }, run.outputs.length ? covers(run.outputs) : h("span", { class: "dim" }, "无")), h("span", {}, run.reverted ? "已撤销" : DECISION_LABEL[run.decision] || "待选择", p ? h("span", { class: "dim num" }, ` ${p.done}/${p.total}`) : null),
        h("span", { class: "row push" }, run.reverted ? null : symBtn("undo", "", "撤销", `kh-hist-revert-${run.id}`, () => ctx.save(revertRun(ctx.plan, run.id))),
          registered.map((fp) => symBtn("trash", "", "删除登记", `kh-hist-del-${fp}`, () => { const old = ctx.plan; ctx.save(removeUserBook(ctx.plan, fp)); toast("已删除登记的书", "neutral", { action: { label: "撤销", onclick: () => ctx.save(old) } }); }, { title: bookName(flow.byFp.get(fp)) })))));
    })));
}
