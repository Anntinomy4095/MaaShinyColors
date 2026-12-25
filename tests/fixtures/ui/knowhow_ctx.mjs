// The context knowhow-panel.js hands to its pages, for node-run tests: real data / views / plan / rules modules over
// synthetic books, saves collected instead of stored. Pages are redrawn by paint/save like in the panel.
import "./fake_dom.mjs";
const createElement = document.createElement;
document.createElement = (tag) => { const el = createElement(tag); el.style.setProperty = () => {}; return el; };
// a toast closes by timer: the test does not wait for it
const later = globalThis.setTimeout;
globalThis.setTimeout = (...args) => { const t = later(...args); t.unref?.(); return t; };
globalThis.HTMLElement ||= class {};
globalThis.customElements ||= { define() {}, get() { return null; } };

const d = await import("../../../ui/components/knowhow-data.js");
const v = await import("../../../ui/components/knowhow-views.js");
const p = await import("../../../ui/components/knowhow-plan.js");
const s = await import("../../../ui/components/knowhow-sell.js");

export function makePage(page, { books = [], pending = [], scan = null, plan = null, team = null, wanted = [], halo = null, idols = [], readTeam = null } = {}) {
  const box = { saved: [], went: [], shown: [], opened: [], halo, plan: plan || p.migratePlan(null, []), root: null };
  const data = { books: d.cleanBooks({ books }), pending: d.cleanBooks({ books: pending }), catalog: d.buildCatalog(), scan: scan ? d.cleanScan(scan) : null, loaded: true };
  const context = () => {
    const target = p.activeTarget(box.plan);
    const all = p.mergeBooks(data.books, box.plan);
    const list = target ? p.targetToWanted(target) : wanted;
    return {
      state: { prefs: {} }, data, books: all, plan: box.plan, target, wanted: list, memo: (_name, _deps, make) => make(),
      byFp: new Map([...data.pending, ...all].map((b) => [b.fingerprint, b])), mainFp: target ? box.plan.main[target.id] || null : null,
      get mainBook() { return this.byFp.get(this.mainFp) || null; },
      team: team || { idols: [], slots: [], verified: false, label: "" }, roster: idols, ownsP: idols.length > 0, effects: d.effectIndex(data.books),
      sell: (strategy) => ({ ...s.sellAdvice(data.books, list, { strategy, countsOk: true }), countsOk: true }),
      locate: (b) => v.gridLocation(b, all, data.scan, data.pending.length),
      halo: { can: true, get saved() { return box.halo; }, entry: v.autoStepBook, why: (b) => (Number.isInteger(b.eval_value) ? "书名或四项能力未读取" : "評価値未读取"),
        is: (b) => { const e = box.halo && v.autoStepBook(b); return Boolean(e && Object.keys(e).every((k) => e[k] === box.halo[k])); },
        set: (b) => { box.halo = v.autoStepBook(b); box.saved.push(["halo_book", [box.halo]]); box.draw(); } },
      autoBooks: { can: true, is: () => false, set: (entries) => { box.saved.push(["auto_step_books", entries]); } },
      scan: { gate: { ready: true, running: false }, stamp: "", stampTitle: "", note: null, notice: () => null, open: (mode) => box.opened.push(mode),
        line: (key) => { const b = document.createElement("button"); b.dataset.focusKey = key; b.append("读取"); return b; } },
      readTeam,
      setTab: (tab) => box.went.push(tab), go: (sub) => box.went.push(sub), show: (fp) => box.shown.push(fp),
      paint: (change) => { change?.(); box.draw(); return null; },
      save: (next, after = null) => { after?.(); box.plan = p.migratePlan({ ...next, version: 1 }, []); box.saved.push(["plan", box.plan]); box.draw(); },
    };
  };
  box.draw = () => { box.root = page(context()); return box.root; };
  box.nodes = (root = box.root) => [root, ...(root.childNodes || []).flatMap((n) => box.nodes(n))];
  box.all = (cls) => box.nodes().filter((n) => (n.attributes?.class || "").split(" ").includes(cls));
  box.key = (key) => box.nodes().find((n) => n.dataset?.focusKey === key);
  box.click = (key) => { const n = box.key(key); if (!n) throw new Error(`no control ${key}`); if (n.getAttribute("disabled") !== null) throw new Error(`${key} is disabled`); (n.listeners.click || []).forEach((fn) => fn({ stopPropagation() {}, preventDefault() {} })); };
  box.text = () => box.root.textContent;
  box.draw();
  return box;
}
