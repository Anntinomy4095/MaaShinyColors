// ② 目标: the Targets (with the best single book of each), then the current one's entries by priority: tap an entry to change
// its priority and Lv in place, 「+ 添加条目」 for the recommended catalogue, settings, 目标对比 and the 覆盖图. All edits go to the
// plan (knowhow-plan.js) and are mirrored to prefs.knowhow_wanted by knowhow-panel.js.
import { h, symBtn, glyph, icon as line } from "./dom.js";
import { toast } from "./common.js";
import { POSITION_LABEL, cleanName, effectFor, nameMatches, normalizeName } from "./knowhow-data.js";
import { MAX_TARGETS, RECOMMENDED_ITEMS, TARGET_TEMPLATES, newId, removeTarget, setActive, setMain, targetFromTemplate, upsertTarget } from "./knowhow-plan.js";
import { ATTR_LABEL, ROLES, ROLE_LABEL, ROLE_TIP, compareTargets, evaluateBook, neededUnits, reusePlan, targetUnits, unitHit, validateTarget } from "./knowhow-rules.js";
import { coverageMap, knowhowKind } from "./knowhow-views.js";
import { LEVELS, bookLabel, btn, coverIdol, goalBar, isWide, itemLabel, pill, plainName, seg, setRow, sourceText } from "./knowhow-ui.js";
import { bookCover } from "./idol-art.js";
import { goalsTip } from "./tip.js";

const RUN = { any: "通用", halo: 'say "Halo"', step: "S.T.E.P." };
const DONE = [["quick", "必需", "必需条目达到最低 Lv"], ["balanced", "必需与优先", "必需与优先条目达到最低 Lv"], ["optimized", "理想 Lv", "必需与优先条目达到理想 Lv"]];
const PLACE = [["", "不限"], ["center", "Center"], ["leader", "Leader"], ["vocal", "Vo", "Vocal 特化"], ["dance", "Da", "Dance 特化"], ["visual", "Vi", "Visual 特化"]];
const MATCH = { exact: "完全一致", prefix: "开头一致", contains: "包含" };
const HOLD = 5;         // holders shown in the editor
const MAX_ITEMS = 40;

export const goalView = { edit: null, add: false, pick: false, set: false, group: RECOMMENDED_ITEMS[0].key, query: "", more: false, versus: null, base: null };
const RESET = { edit: null, add: false, set: false, base: null };

/** One-tap starting targets as tiles; a template that is already a Target switches to it. custom = also an empty one. */
export function targetPicker(ctx, { onClose = null } = {}) {
  const { plan } = ctx;
  const full = plan.targets.length >= MAX_TARGETS;
  const existing = (key) => plan.targets.find((t) => t.source === `template:${key}`) || null;
  const use = (next, id, patch) => ctx.save(setActive(next, id), () => Object.assign(goalView, RESET, { pick: false }, patch));
  const adopt = (key) => {
    const have = existing(key);
    const t = have || targetFromTemplate(key);
    use(have ? plan : upsertTarget(plan, t), t.id);
  };
  // the wide page has room for what a template holds
  const inside = (t) => (isWide() ? h("span", { class: "tpl-items" }, targetFromTemplate(t.key).items.filter((i) => i.role !== "excluded").slice(0, 6).map((i) =>
    h("span", { class: `entry k-${knowhowKind(i.name)}` }, h("span", { lang: "ja" }, plainName(i.name))))) : null);
  const tile = (key, name, sub, onclick, cls = "", more = null) => h("button", { type: "button", class: `goal-tpl ${cls}`.trim(), disabled: onclick ? null : true, title: onclick ? null : `最多 ${MAX_TARGETS} 个目标`,
    dataset: { focusKey: `kh-pick-${key}` }, onclick }, h("b", {}, name), h("small", { class: "num" }, sub), more);
  return h("div", { class: "goal-new", dataset: { key: "goal-new" } }, h("div", { class: "row" }, h("h3", {}, "选择模板"), onClose ? symBtn("close", "push", "取消", "kh-new-close", onClose) : null),
    h("div", { class: "goal-tpls", role: "group", "aria-label": "目标模板" },
      TARGET_TEMPLATES.map((t) => tile(t.key, t.name, existing(t.key) ? "已添加" : `${RUN[t.scenario]} · ${targetUnits(targetFromTemplate(t.key)).filter((u) => u.role !== "excluded").length} 条`,
        full && !existing(t.key) ? null : () => adopt(t.key), "", inside(t))),
      tile("custom", "空白", "自行添加条目", full ? null : () => {
        const t = { id: newId(), name: "自定义目标", items: [] };
        use(upsertTarget(plan, t), t.id, { add: true, set: true });
      }, "is-blank")));
}

export function goalsPage(ctx) {
  const { plan, target, books } = ctx;
  const view = goalView;
  const paint = (patch = {}) => ctx.paint(() => Object.assign(view, patch));
  if (!target) return h("div", { class: "lib goals" }, h("section", { class: "shelf", dataset: { key: "goal-list" } }, targetPicker(ctx)));

  const progress = (b, t) => evaluateBook(b, t).progress;
  const best = ctx.memo("goal-best", [books, plan.targets, plan.main], () => new Map(plan.targets.map((t) => {
    const main = books.find((b) => b.fingerprint === plan.main[t.id]);
    const ranked = (main ? [main] : books).map((b) => ({ b, p: progress(b, t) })).sort((x, y) => y.p.done - x.p.done);
    return [t.id, { ...ranked[0], main: Boolean(main) }];
  })));
  /** Books holding an entry, highest Lv first. */
  const holders = (item) => ctx.memo(`hold:${item.match}:${item.name}`, [books], () => books.map((b) => ({ b, r: b.rows.filter((r) => nameMatches(item, r.name)).sort((x, y) => (y.level || 0) - (x.level || 0))[0] }))
    .filter((x) => x.r).sort((x, y) => (y.r.level || 0) - (x.r.level || 0)));
  const copies = (own) => own.reduce((n, x) => n + (x.b.count || 1), 0);
  const change = (patch, then = null) => ctx.save(upsertTarget(plan, { ...target, ...patch }), then);
  const setItems = (items, then = null) => {
    const base = view.base?.id === target.id ? view.base : target;   // the Target before this round of edits (换主书 hint)
    change({ items }, () => { view.base = base; then?.(); });
  };
  const show = (b) => ctx.show(b.fingerprint);

  function rowOf(t) {
    const top = best.get(t.id);
    const p = top?.p || { done: 0, total: neededUnits(t).length };
    const on = t.id === target.id;
    return h("li", { dataset: { key: `t-${t.id}` } }, h("button", { type: "button", class: `book-row goal-item${on ? " is-on" : ""}`, "aria-pressed": String(on), dataset: { focusKey: `kh-t-${t.id}` },
      onclick: () => { if (!on) ctx.save(setActive(plan, t.id), () => Object.assign(view, RESET)); } },
    p.done ? bookCover(coverIdol(top.b)) : h("span", { class: "tome-gap" }),
    h("span", { class: "book-main" }, h("span", { class: "row" }, h("b", { class: "cut" }, t.name), h("span", { class: `tag ${t.scenario === "halo" ? "sky" : "violet"}` }, RUN[t.scenario]), t.position ? h("span", { class: "dim" }, POSITION_LABEL[t.position]) : null),
      h("span", { class: "row" }, goalBar(p.done, p.total), h("span", { class: "num goal-num", title: top?.main ? "主书进度" : "单本最高进度" }, h("b", {}, String(p.done)), `/${p.total}`)))));
  }

  function settings() {
    const name = h("input", { type: "text", class: "input", value: target.name, maxlength: 30, "aria-label": "目标名称", dataset: { focusKey: "kh-target-name" }, onchange: () => { if (name.value.trim()) change({ name: name.value.trim() }); } });
    const copy = () => { const t = { ...target, id: newId(), name: `${target.name} 副本`.slice(0, 30), source: "" }; ctx.save(setActive(upsertTarget(plan, t), t.id)); };
    const remove = () => {
      ctx.save(removeTarget(plan, target.id), () => Object.assign(view, RESET));
      toast(`已删除「${target.name}」`, "neutral", { action: { label: "撤销", onclick: () => ctx.save(plan) } });
    };
    return h("div", { class: "goal-set", dataset: { key: "goal-set" } }, setRow("名称", name),
      setRow("用途", seg("用途", Object.entries(RUN), target.scenario, (scenario) => change({ scenario }), "kh-target-scn")),
      setRow("位置", seg("位置", PLACE, target.position || "", (position) => change({ position }), "kh-target-pos")),
      setRow("主属性", seg("主属性", [["", "不限"], ...Object.entries(ATTR_LABEL)], target.attribute || "", (attribute) => change({ attribute }), "kh-target-attr")),
      setRow("完成条件", seg("完成条件", DONE, target.strategy, (strategy) => change({ strategy }), "kh-strat")),
      h("div", { class: "row" }, btn("btn-small", "复制", "kh-target-copy", copy, { disabled: plan.targets.length >= MAX_TARGETS }), symBtn("trash", "push", "删除目标", "kh-target-del", remove)));
  }

  /** One entry of the Target: highest Lv and copies in the library, or where it comes from when it is missing. */
  function entryRow(item, i) {
    const own = holders(item);
    const ok = copies(own.filter((x) => (x.r.level || 0) >= item.min_level));
    const on = view.edit === i;
    const twin = !ok && item.group && target.items.some((x) => x !== item && x.group === item.group && x.role !== "excluded" && holders(x).some((y) => (y.r.level || 0) >= x.min_level));
    const src = sourceText(item.name);
    const state = item.role === "excluded" ? h("small", { class: "dim num" }, own.length ? `${copies(own)} 本含有` : "")
      : ok ? [h("small", { class: "dim num" }, `${ok} 本`), h("b", { class: "num" }, `Lv${own[0].r.level}`)] : twin ? h("small", {}, "同组已有")
        : own.length ? h("small", { class: "tag warn" }, `仅 Lv${own[0].r.level ?? "?"}`) : h("small", {}, src ? `缺 · ${src}` : "缺");
    return h("li", {}, h("button", { type: "button", class: `gain k-${knowhowKind(item.name)}${ok || item.role === "excluded" ? "" : " is-miss"}${on ? " is-open" : ""}`, title: item.name, "aria-expanded": String(on),
      dataset: { focusKey: `kh-item-${i}` }, onclick: () => paint({ edit: on ? null : i }) },
    h("span", { lang: "ja" }, itemLabel(item), item.min_level > 1 && item.role !== "excluded" ? h("small", { class: "num need" }, `≥${item.min_level}`) : null), state));
  }

  function editor(i) {
    const item = target.items[i];
    const set = (patch) => setItems(target.items.map((x, j) => (j === i ? { ...x, ...patch } : x)), () => { view.edit = i; });
    const own = holders(item);
    const src = sourceText(item.name);
    const effect = effectFor(ctx.effects, item);
    const groups = [...new Set(target.items.map((x) => x.group).filter(Boolean))];
    const name = h("input", { type: "text", class: "input", value: item.group || "", placeholder: "不分组", maxlength: 20, "aria-label": "替代组", dataset: { focusKey: `kh-group-${i}` }, onchange: () => set({ group: name.value.trim() || undefined }) });
    const lvs = LEVELS.map((n) => [n, String(n)]);
    const wanted = item.role !== "excluded";
    return h("div", { class: "goal-edit", dataset: { key: "goal-edit" }, role: "group", "aria-label": `编辑 ${item.name}` },
      h("div", { class: "row" }, h("b", { lang: "ja" }, plainName(item.name)), src ? h("span", { class: "dim" }, src) : null,
        symBtn("trash", "push", "移除", `kh-del-${i}`, () => setItems(target.items.filter((_, j) => j !== i), () => { view.edit = null; }))),
      effect ? h("span", { lang: "ja" }, effect) : null,
      setRow("优先级", seg("优先级", ROLES.map((r) => [r, ROLE_LABEL[r], ROLE_TIP[r]]), item.role, (role) => set({ role }), `kh-role-${i}`)),
      wanted ? setRow("最低 Lv", seg("最低 Lv", lvs, item.min_level, (n) => set({ min_level: n, ideal_level: Math.max(n, item.ideal_level) }), `kh-lv-${i}`)) : null,
      wanted ? setRow("理想 Lv", seg("理想 Lv", lvs, item.ideal_level, (n) => set({ ideal_level: Math.max(n, item.min_level) }), `kh-ideal-${i}`)) : null,
      setRow("匹配", seg("匹配", Object.entries(MATCH), item.match, (match) => set({ match }), `kh-match-${i}`)),
      wanted ? setRow("替代组", h("div", { class: "row twin" }, name, groups.filter((g) => g !== item.group).slice(0, 3).map((g) => pill(false, g, `kh-group-${i}-${g}`, () => set({ group: g }), { ja: true }))), "同组任一达标即算完成") : null,
      own.length ? h("div", { class: "set-row holders" }, h("span", {}, "持有"), h("div", { class: "hold-list" }, own.slice(0, HOLD).map(({ b, r }) => h("button", { type: "button", class: "hold", title: `${bookLabel(b)} ${r.name}`,
        "aria-label": `在书库中查看 ${bookLabel(b)}`, dataset: { focusKey: `kh-hold-${b.fingerprint}` }, onclick: () => show(b) }, bookCover(coverIdol(b)), h("small", { class: "num" }, `Lv${r.level ?? "?"}`))),
      own.length > HOLD ? h("small", { class: "dim num" }, `共 ${copies(own)} 本`) : null)) : null);
  }

  function catalog() {
    const at = (e) => target.items.findIndex((i) => normalizeName(i.name) === normalizeName(e.name));
    const toggle = (e) => {
      const i = at(e);
      if (i < 0 && target.items.length >= MAX_ITEMS) { toast(`一个目标最多 ${MAX_ITEMS} 个条目`, "neutral"); return; }
      const { group, ...entry } = e;
      setItems(i >= 0 ? target.items.filter((_, j) => j !== i) : [...target.items, { role: "required", min_level: 1, ideal_level: 5, ...entry, match: e.match || "contains", ...(group && e.role ? { group } : {}) }], () => { view.edit = null; });
    };
    const rows = h("div", { class: "cat" });
    const fill = () => {
      const text = normalizeName(view.query).toLowerCase();
      const seen = new Map();
      if (text) {
        for (const e of [...RECOMMENDED_ITEMS.flatMap((g) => g.items), ...ctx.data.catalog, ...books.flatMap((b) => b.rows.map((r) => ({ name: r.name, match: "exact" })))]) {
          const k = normalizeName(e.name);
          if (!seen.has(k) && k.toLowerCase().includes(text)) seen.set(k, { name: e.name, match: e.match, ...(e.role ? { role: e.role, group: e.group, min_level: e.min_level || 1, ideal_level: e.ideal_level || 5 } : {}) });
        }
      }
      const found = text ? [...seen.values()].slice(0, 12) : RECOMMENDED_ITEMS.find((g) => g.key === view.group).items;
      const custom = cleanName(view.query);
      rows.replaceChildren(...[
        text ? null : h("div", { class: "chip-row" }, RECOMMENDED_ITEMS.map((g) => pill(g.key === view.group, g.label, `kh-catg-${g.key}`, () => { view.group = g.key; fill(); }))),
        found.length ? h("ul", { class: "gains" }, found.map((e) => { const on = at(e) >= 0; return h("li", {}, h("button", { type: "button", class: `gain k-${knowhowKind(e.name)}${on ? " is-added" : ""}`,
          title: [e.name, effectFor(ctx.effects, { match: "exact", ...e })].filter(Boolean).join("\n"), "aria-pressed": String(on), dataset: { focusKey: `kh-rec-${e.name}` }, onclick: () => toggle(e) },
        h("span", { lang: "ja" }, plainName(e.name)), h("small", {}, ROLE_LABEL[e.role || "required"], (e.min_level || 1) > 1 ? ` ≥${e.min_level}` : ""), h("i", { class: "cat-mark" }, on ? glyph("check", { size: 12 }) : "+"))); }))
          : text ? h("p", { class: "dim" }, "没有匹配的条目") : null,
        custom && !seen.has(normalizeName(custom)) && at({ name: custom }) < 0 ? btn("btn-small", `添加「${custom}」`, "kh-custom", () => { view.query = ""; toggle({ name: custom, match: "contains" }); }) : null,
      ].filter(Boolean));
    };
    const search = h("input", { type: "search", class: "input", placeholder: "条目名", "aria-label": "搜索条目名", value: view.query, dataset: { focusKey: "kh-search" }, oninput: () => { view.query = search.value; fill(); } });
    fill();
    return h("div", { class: "goal-add", dataset: { key: "goal-add" } }, h("div", { class: "search-wrap" }, line("search", { size: 16 }), search), rows);
  }

  /** After entries came or went: the main book when another one now holds more (knowhow-rules.js reusePlan). */
  function reuseLine() {
    if (view.base?.id !== target.id || !ctx.mainBook) return null;
    const r = reusePlan(view.base, target, books, { mainBook: ctx.mainBook, team: ctx.team, plan });
    if ((!r.added.length && !r.removed.length) || r.keepMain || !r.suggestMain) return null;
    return h("div", { class: "row goal-reuse" }, h("span", { class: "tag violet" }, "主书"), h("span", { class: "cut", lang: "ja" }, `${bookLabel(r.suggestMain)} `, h("b", { class: "num" }, `${r.bestProgress.done}/${r.bestProgress.total}`)),
      btn("btn-small btn-text push", "设为主书", "kh-reuse-main", () => ctx.save(setMain(plan, target.id, r.suggestMain.fingerprint), () => { view.base = null; })));
  }

  /** Another Target next to this one: shared entries, each side's own, books that serve both. */
  function versus() {
    const others = plan.targets.filter((t) => t.id !== target.id);
    const other = others.find((t) => t.id === view.versus);
    if (!others.length) return null;
    const c = other ? compareTargets(target, other, books) : null;
    const group = (label, list) => h("div", { class: "goal-group" }, h("div", { class: "row" }, h("h3", { class: "cut" }, label), h("span", { class: "dim num" }, String(list.length))),
      list.length ? h("ul", { class: "gains" }, list.map((n) => h("li", {}, h("span", { class: `gain k-${knowhowKind(n)}`, title: n }, h("span", { lang: "ja" }, plainName(n)))))) : null);
    return h("section", { class: "part", dataset: { key: "goal-versus" } }, h("div", { class: "row part-head" }, h("h2", {}, "目标对比"),
      h("div", { class: "chip-row push" }, others.map((t) => pill(t === other, t.name, `kh-cmp-target-${t.id}`, () => paint({ versus: t === other ? null : t.id }))))),
    c ? [group("共用", c.shared), group(`仅「${target.name}」`, c.onlyA), group(`仅「${other.name}」`, c.onlyB),
      c.both.length ? h("div", { class: "goal-group" }, h("div", { class: "row" }, h("h3", {}, "两者均可用的书"), h("span", { class: "dim num" }, String(c.both.length))),
        h("div", { class: "hold-list both-books" }, c.both.slice(0, 8).map((b) => h("button", { type: "button", class: "hold", title: bookLabel(b), "aria-label": `在书库中查看 ${bookLabel(b)}`, dataset: { focusKey: `kh-both-${b.fingerprint}` }, onclick: () => show(b) }, bookCover(coverIdol(b)))),
          c.both.length > 8 ? h("small", { class: "dim num" }, `+${c.both.length - 8}`) : null)) : null] : null);
  }

  const needed = neededUnits(target);
  const covered = needed.filter((u) => ctx.memo(`unit:${u.key}`, [books, target], () => books.some((b) => unitHit(u, b.rows)?.meets)));
  if (view.edit !== null && !target.items[view.edit]) view.edit = null;
  const issues = validateTarget(target, books).filter((x) => x.level !== "info" && x.code !== "missing");
  const groups = ROLES.map((role) => [role, target.items.map((item, i) => [item, i]).filter(([item]) => item.role === role)]).filter(([, list]) => list.length);
  return h("div", { class: "lib goals" },
    h("section", { class: "shelf goal-card", dataset: { key: "goal-list" } }, h("ul", { class: "book-list", "aria-label": "目标" }, plan.targets.map(rowOf)),
      view.pick ? targetPicker(ctx, { onClose: () => paint({ pick: false }) }) : h("button", { type: "button", class: "goal-more", dataset: { focusKey: "kh-new-open" }, onclick: () => paint({ pick: true }) }, "+ 新建目标")),
    h("div", { class: "goal-side" },
      h("section", { class: "part goal-body", dataset: { key: "goal-body" } },
        h("div", { class: "row part-head" }, h("h2", { class: "cut" }, target.name), symBtn(view.set ? "up" : "gear", "push", view.set ? "收起" : "目标设置", "kh-target-settings", () => paint({ set: !view.set }), { expanded: view.set }),
          btn("btn-small btn-primary", "带书", "kh-goal-bring", () => ctx.go("bring"))),
        view.set ? settings() : null,
        issues.map((x) => h("p", { class: "seat-note" }, x.text)),
        reuseLine(),
        needed.length ? h("div", { class: "row goal-sum" }, h("span", {}, "书库已有 ", h("b", { class: "num" }, String(covered.length)), h("span", { class: "num" }, `/${needed.length} 条`)), goalsTip()) : null,
        groups.map(([role, list]) => h("div", { class: "goal-group", dataset: { key: `r-${role}` } }, h("div", { class: "row" }, h("h3", { title: ROLE_TIP[role] }, ROLE_LABEL[role]), h("span", { class: "dim num" }, String(list.length))),
          h("ul", { class: "gains" }, list.map(([item, i]) => entryRow(item, i))), list.some(([, i]) => i === view.edit) ? editor(view.edit) : null)),
        h("button", { type: "button", class: "goal-more", "aria-expanded": String(view.add), dataset: { focusKey: "kh-add-open" }, onclick: () => paint({ add: !view.add, edit: null }) }, view.add ? "收起" : "+ 添加条目"),
        view.add ? catalog() : null),
      versus(), isWide() ? null : coverage(ctx, show)),
    isWide() ? coverage(ctx, show) : null);   // 覆盖图 spans both columns
}

/** 覆盖图: rows = entries, columns = idols, cell = highest Lv (a tap opens the book). */
function coverage(ctx, show) {
  const { books, wanted, team, target } = ctx;
  if (!books.length || !wanted.length) return null;
  const map = ctx.memo("coverage", [books, wanted], () => coverageMap(books, wanted));
  const met = map.rows.filter((r) => r.met).length;
  const table = () => h("table", { class: "kh-map" },
    h("thead", {}, h("tr", {}, h("th", { class: "kh-map-item", scope: "col" }, "条目"), map.idols.map((idol) => h("th", { scope: "col", class: `kh-map-idol${team.idols.includes(idol) ? " is-team" : ""}`, title: team.idols.includes(idol) ? "编队内，不可带入" : null }, h("span", { lang: "ja" }, idol))))),
    h("tbody", {}, map.rows.map((row, r) => h("tr", {}, h("th", { scope: "row", class: "kh-map-item" }, h("span", { lang: "ja" }, itemLabel(row.item)), row.item.min_level > 1 ? h("small", { class: "dim num" }, ` ≥${row.item.min_level}`) : null),
      map.idols.map((idol, c) => {
        const cell = row.cells[idol];
        if (!cell) return h("td", { class: "kh-map-cell" }, h("span", { class: "kh-sr" }, "无"));
        return h("td", { class: "kh-map-cell" }, h("button", { type: "button", class: `kh-map-btn num lv-${cell.level}${cell.meets ? "" : " is-below"}`, title: `${bookLabel(cell.book)}：${row.item.name} Lv${cell.level}`, dataset: { focusKey: `kh-map-${r}-${c}` }, onclick: () => show(cell.book) }, String(cell.level)));
      })))));
  const details = h("details", { class: "part kh-cover", dataset: { openKey: "kh-coverage", key: "kh-coverage" }, "aria-label": `${target?.name || ""}覆盖图` },
    h("summary", { class: "row part-head" }, h("h2", {}, "覆盖图"), h("span", { class: "dim num" }, `${met}/${map.rows.length}`), glyph("chevron", { size: 16 })), h("div", { class: "kh-map-wrap", dataset: { scrollKey: "knowhow-map" } }));
  // the table is only built when it is opened (30+ columns)
  const fill = () => { const wrap = details.lastChild; if (details.open && !wrap.firstChild) wrap.append(table()); };
  details.addEventListener("toggle", fill);
  return details;
}
