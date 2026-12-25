// The one 推荐编队 display (every scenario shows its recommendation the same way, only the algorithm
// differs): W.I.N.G. / Halo (team-field.js) and 283 Stage (stage283-auto.js) both pass a cleaned proposal to `v2Block`.
// 推荐编队 v2 view: team strip (P large | S1-S4 | Guest) with a one-line role per card, score header,
// reason / risk rows, folded 备选 swaps and per-card 锁定 / 排除 / 替换. Display only: it reads the cleaned v2 proposal
// (team-proposal.js cleanV2) and calls back into team-field.js for adopting a team / recalculating with marks.
// Wording: short plain labels with a one-line tooltip (METRIC_LABELS in team-proposal.js).
import { h, symBtn, glyph, icon, jaText } from "./dom.js";
import { anyCardArt, attrIconKey, badgeIcon } from "./game-assets.js";
import { cardLines, metricLabel, METRIC_LABELS } from "./team-proposal.js";

export { METRIC_LABELS, metricLabel };

const ROLE_LABEL = ["P", "出战", "出战", "出战", "出战", "Guest"];
export const HOST_TIP = "需要新版宿主";
export const TIPS = {
  replaceable: { label: "可替换", tip: "换成同类卡差别很小" },
  score: "相对评分，越高越好（估算）",
  lock: "重新推荐时保留这张卡",
  exclude: "重新推荐时不使用这张卡",
  replace: "选一张卡替换它并重新推荐",
};

const name = (id) => { const a = anyCardArt(id); return a ? `${a.idol || a.idolEn || id}${a.title ? `【${a.title}】` : ""}` : id || ""; };
const levelText = (d) => [Number.isInteger(d?.level) ? `Lv${d.level}` : null, Number.isInteger(d?.limit_break) ? `${d.limit_break}凸` : null].filter(Boolean).join(" · ");

/** Per-card 锁定 / 排除 marks the player set in this page (not persisted). `canRecalc` (host supports lock / exclude in
 *  `actions.teamPropose`) turns on 「重新推荐」; without it the mark buttons stay disabled (HOST_TIP). */
const SCOPES = {};   // each scenario (「wing」 / 「s283」) keeps its own marks and open card menu
const marksOf = (scope = "wing") => (SCOPES[scope] ||= { lock: new Set(), exclude: new Set(), open: "" });
export function teamConstraints(scope) { const m = marksOf(scope); return { lock: [...m.lock], exclude: [...m.exclude] }; }
export function resetTeamConstraints(scope) { const m = marksOf(scope); m.lock.clear(); m.exclude.clear(); m.open = ""; }
export function markCount(scope) { const m = marksOf(scope); return m.lock.size + m.exclude.size; }
export function mark(kind, id, scope) {
  const CONSTRAINTS = marksOf(scope);
  const other = kind === "lock" ? "exclude" : "lock";
  CONSTRAINTS[other].delete(id);
  if (CONSTRAINTS[kind].has(id)) CONSTRAINTS[kind].delete(id); else CONSTRAINTS[kind].add(id);
}
/** 替换: the card picked for a slot is kept, the old one is left out; returns the constraints to recalculate with. */
export function replaceCard(oldId, newId, scope) {
  const CONSTRAINTS = marksOf(scope);
  CONSTRAINTS.lock.delete(oldId); CONSTRAINTS.exclude.delete(newId);
  CONSTRAINTS.exclude.add(oldId); CONSTRAINTS.lock.add(newId);
  CONSTRAINTS.open = "";
  return teamConstraints(scope);
}

function lockIcon() {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", width: "12", height: "12", fill: "currentColor", "aria-hidden": "true", class: "v2-lock-icon" })) svg.setAttribute(k, v);
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", "M7 10V8a5 5 0 0 1 10 0v2h1.5a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1h-13a1 1 0 0 1-1-1v-9a1 1 0 0 1 1-1Zm2 0h6V8a3 3 0 0 0-6 0Z");
  svg.append(path);
  return svg;
}

/** Full-library check status. The usual proposal is usable while the check runs. */
export function refineInfo(optimal, refine) {
  if (optimal !== false) return null;   // exact (or unknown): nothing extra
  const state = refine?.state;
  if (state === "timeout" || state === "failed") return { text: "核查未完成", tip: "已保留当前推荐", tone: "uncertain" };
  return state === "running" ? { text: "核查中", tip: "正在核查快评分前列，完成后更新", tone: "neutral" } : null;
}
function refineStatus(optimal, refine) {
  const info = refineInfo(optimal, refine);
  return info ? h("span", { class: `v2-refine dot-text tone-${info.tone}`, role: "status", title: info.tip, dataset: { refine: info.tone } },
    h("span", { class: "dot", "aria-hidden": "true" }), h("span", { text: info.text })) : null;
}

/** 0-100 score as a slim bar (the number stays beside it). */
export function scoreBar(score) {
  if (!Number.isFinite(score)) return null;
  const pct = Math.max(0, Math.min(100, score));
  const fill = h("span", { class: "v2-score-fill" });
  if (fill.style) fill.style.width = `${pct.toFixed(0)}%`;   // CSSOM (an inline style attribute would break the CSP)
  return h("span", { class: "v2-score", title: `评分 ${score.toFixed(1)}：${TIPS.score}`, role: "img", "aria-label": `评分 ${score.toFixed(1)}` },
    h("span", { class: "v2-score-bar", "aria-hidden": "true" }, fill),
    h("span", { class: "v2-score-num", text: score.toFixed(1) }));
}

function cardTile({ id, index, detail, lines, tip = "", replaceable, gap, role = ROLE_LABEL[index], scope, focusKey, disabled, rerender }) {
  const CONSTRAINTS = marksOf(scope);
  const art = anyCardArt(id);
  const rarity = art?.rarity ? ` rar-${String(art.rarity).toLowerCase()}` : "";
  const lock = CONSTRAINTS.lock.has(id), exclude = CONSTRAINTS.exclude.has(id);
  const img = art ? h("img", { class: "v2-card-img", src: art.src, alt: "", width: "72", height: "72", draggable: "false", decoding: "async" })
    : h("span", { class: "v2-card-img v2-card-empty", "aria-hidden": "true" }, icon("card", { size: 16 }));
  const lv = levelText(detail);
  const facts = `${name(id)}${art?.rarity ? ` · ${art.rarity}` : ""}${lv ? ` · ${lv}` : ""}`;
  const gapItems = gap ? gap.items.join("、") || gap.text : "";
  const button = h("button", { class: `v2-card-btn${index === 0 ? " is-p" : ""}${exclude ? " is-excluded" : ""}`, type: "button", disabled, "aria-haspopup": "menu",
    "aria-expanded": String(CONSTRAINTS.open === id), "aria-label": `${role}：${facts}${lock ? "（已锁定）" : exclude ? "（已排除）" : ""}`, title: [facts, tip].filter(Boolean).join("\n"),
    dataset: { focusKey: `${focusKey}:${index}`, card: id },
    onclick: () => { CONSTRAINTS.open = CONSTRAINTS.open === id ? "" : id; rerender(); } },
  h("span", { class: `v2-card-frame${rarity}` }, img,
    lv ? h("span", { class: "v2-card-lv", text: lv }) : null,
    gap ? h("span", { class: "v2-gap-mark", title: `${gapItems} 未计算：${METRIC_LABELS.unknown_effects.tip}`, text: "!" }) : null,
    lock ? h("span", { class: "v2-card-flag is-lock", title: "已锁定", "aria-hidden": "true" }, lockIcon()) : null,
    exclude ? h("span", { class: "v2-card-flag is-exclude", title: "已排除", text: "排" }) : null));
  return h("div", { class: `v2-card${index === 0 ? " is-p" : ""}${index === 5 ? " is-guest" : ""}`, dataset: { slot: String(index) } },
    button,
    h("span", { class: `v2-role${index === 5 ? " is-guest" : ""}`, text: role }),
    lines.map((x) => h("span", { class: `v2-card-line${x.gain ? " is-gain" : ""}`, title: x.tip || x.text || null }, x.text ? jaText(x.text) : null)),
    replaceable ? h("span", { class: "v2-tag v2-replaceable", title: TIPS.replaceable.tip, text: TIPS.replaceable.label }) : null);
}

function cardMenu({ id, index, scope, focusKey, disabled, canRecalc, onRecalc, onReplace, rerender }) {
  const CONSTRAINTS = marksOf(scope);
  const off = disabled || !canRecalc;
  const item = (key, label, tip, onclick) => h("button", { class: "btn btn-small v2-menu-btn", type: "button", role: "menuitem", disabled: off,
    "aria-pressed": key === "replace" ? null : String(CONSTRAINTS[key].has(id)), dataset: { focusKey: `${focusKey}:${key}` }, title: canRecalc ? tip : HOST_TIP, onclick }, label);
  const after = () => { CONSTRAINTS.open = ""; rerender(); };
  return h("div", { class: "v2-menu", role: "menu", "aria-label": `${name(id)}：操作`, dataset: { card: id } },
    h("span", { class: "v2-menu-name" }, jaText(name(id))),
    item("lock", "锁定", TIPS.lock, () => { mark("lock", id, scope); after(); }),
    item("exclude", "排除", TIPS.exclude, () => { mark("exclude", id, scope); after(); }),
    onReplace ? item("replace", "替换", TIPS.replace, () => { CONSTRAINTS.open = ""; onReplace({ id, index, recalc: onRecalc }); rerender(); }) : null);
}

export const signed = (n) => `${n > 0 ? "+" : ""}${Number.isInteger(n) ? n : n.toFixed(1)}`;

/** Label / value of a reason row from its structured fields: 「SP 供给」 「+140 SP · 22 周前学会」. Pure. */
export function reasonParts(r, primary = "") {
  const m = metricLabel(r.kind, primary) || metricLabel(r.metric, primary);
  const label = m?.label || r.metric || "其他";
  const value = [Number.isFinite(r.delta) ? `${signed(r.delta)}${r.unit || ""}` : null, r.metric && r.metric !== label && !metricLabel(r.metric) ? r.metric : null,
    r.week ? `${r.week} 周前` : null].filter(Boolean).join(" · ");
  return { label, tip: m?.tip || "", value: value || label };
}

/** Short risk text from the structured fields: 「21 项效果未计算」「起手无 Vo 手牌 7%」 (fractions up to 1 are shown as percent). Pure. */
export function riskParts(risk, primary = "") {
  const m = metricLabel(risk.metric, primary);
  const v = risk.value;
  if (!m) return { text: risk.text, tip: "" };
  if (risk.metric === "unknown_effects") return { text: Number.isFinite(v) ? `${v} 项效果未计算` : m.label, tip: m.tip };
  return { text: Number.isFinite(v) ? `${m.label} ${v <= 1 ? `${Math.round(v * 100)}%` : signed(v)}` : m.label, tip: m.tip };
}
export const riskText = (risk, primary = "") => riskParts(risk, primary).text;

const shortName = (id, fallback) => anyCardArt(id)?.idol || fallback;
const trimWeek = (s) => String(s || "").replace(/\s*(?:（第\s*\d+\s*周前）|·\s*\d+\s*周前学会)\s*$/, "").trim();
const section = (title, ...children) => h("section", { class: "v2-section", "aria-label": title }, h("h4", { class: "v2-title", text: title }), ...children);
const absInt = (n) => Math.round(Math.abs(n));
const absPct = (n) => (Math.abs(n) * 100).toFixed(1).replace(/\.0$/, "");
const signedPct = (n) => `${n > 0 ? "+" : ""}${(n * 100).toFixed(1).replace(/\.0$/, "")}%`;

/**
 * Recommendation reason from structured counterfactual fields: `key` (card / pair), `text` = a short value tag
 * (「+140 SP」「起手 +12%」「上限 +100」) and `tip` = the full sentence plus the card's detail line.
 * UI conciseness pass: tags on the row, sentences only in the tooltip. Pure.
 */
export function formatReason(r, primary = "") {
  const p = /^(Vo|Da|Vi)$/.test(primary) ? primary : "主属性";
  const cards = Array.isArray(r?.cards) ? r.cards : [];
  const tipOf = (sentence, detail) => [sentence, detail].filter(Boolean).join("\n");
  if (r?.kind === "synergy" || cards.length >= 2) {
    const key = cards.slice(0, 2).map((id) => shortName(id, id)).join(" + ") || r?.name || "组合联动";
    const matched = /可学\s*「?([^」·\s]+)」?/.exec(r?.text || "");
    const skill = r?.skill || (matched ? matched[1] : "");
    let text = "组合联动";
    let sentence = "两人搭配互补，合用整体表现更高";
    if (r?.synergy === "joint_unlock") {
      text = skill ? `解锁「${skill}」` : "解锁主力技能";
      sentence = skill ? `两人同队 SP 足够，可额外解锁「${skill}」` : "两人同队 SP 足够，可额外解锁主力技能";
    } else if (r?.synergy === "same_unit") {
      text = "同组联动";
      sentence = "同组合出战，共同触发额外属性/SP 联动";
    } else if (r?.synergy === "passive_trigger") {
      text = "决赛被动";
      sentence = "两人同队可额外触发决赛被动加成";
    }
    const names = cards.map(name).filter(Boolean).join(" + ");
    const detail = names && r?.text ? `${names}（${r.text}）` : names || r?.text || "";
    return { key, text, tip: tipOf(sentence, detail) };
  }

  const cardId = cards[0] || "";
  const key = shortName(cardId, r?.name) || reasonParts(r, primary).label;
  const learnItem = (r?.items || []).find((item) => /^可学\s+/.test(item));
  const skillFromItem = learnItem ? trimWeek(learnItem.replace(/^可学\s+/, "")) : "";
  const skillName = r?.skill || skillFromItem;
  const d = r?.delta;
  let text = "";
  let sentence = "";
  if (Number.isFinite(d)) {
    const n = absInt(d);
    const pct = absPct(d);
    switch (r?.metric) {
      case "sp_early": text = `+${n} SP`; sentence = `前期多提供约 ${n} SP`; break;
      case "sp_final": text = `整局 +${n} SP`; sentence = `整局多提供约 ${n} SP`; break;
      case "skill":
        text = skillName ? `可学「${skillName}」` : `可学 ${p} 手牌`;
        sentence = skillName ? `可学主力手牌「${skillName}」${r.week && r.week <= 24 ? "（前期可点出）" : ""}` : `提供可学 ${p} 主力手牌`;
        break;
      case "s_live_early": text = `前期 ${p} 手牌 +${n}`; sentence = `前期多学 ${n} 张 ${p} 主力手牌`; break;
      case "s_live": text = `${p} 手牌 +${n}`; sentence = `多学 ${n} 张 ${p} 主力手牌`; break;
      case "opening_early": text = `起手 +${pct}%`; sentence = `前期试镜起手抽到 ${p} 手牌的概率高 ${pct}%`; break;
      case "hand_early": text = `前期打分 +${pct}%`; sentence = `前期试镜手牌打分预计高 ${pct}%`; break;
      case "hand_final": text = `决赛打分 +${pct}%`; sentence = `决赛试镜手牌打分预计高 ${pct}%`; break;
      case "passive": text = `决赛被动 +${pct}%`; sentence = `决赛 ${p} 被动加成预计高 ${pct}%`; break;
      case "unit": text = `同组 +${n}`; sentence = `与同组偶像联动，预计多提供 ${n} 点属性/SP`; break;
      case "cap": text = `上限 +${n}`; sentence = `${p} 上限高 ${n}`; break;
      case "effective_stat": text = `决赛 ${p} +${n}`; sentence = `决赛预计 ${p} 属性高约 ${n}`; break;
      case "mental_final": text = `决赛 Me +${n}`; sentence = `决赛预计 Me 高约 ${n}`; break;
      default: break;
    }
  }
  if (!text) text = trimWeek(r?.items?.[0]) || r?.items?.[0] || reasonParts(r, primary).value;
  const cardLabel = cardId ? name(cardId) : key;
  const detail = r?.items?.length ? r.items.join(" · ") : r?.text || "";
  return { key, text, tip: tipOf(sentence, detail ? `${cardLabel}：${detail}` : cardLabel) };
}

function reasonRows(reasons, primary) {
  return section("推荐理由", h("ul", { class: "v2-reasons" }, reasons.slice(0, 3).map((r) => {
    const info = formatReason(r, primary);
    return h("li", { class: `v2-reason is-${r.kind || "other"}`, dataset: { kind: r.kind }, title: info.tip || null },
      h("span", { class: "v2-reason-key" }, jaText(info.key)),
      h("span", { class: "v2-reason-val" }, jaText(info.text)));
  })));
}

function riskRow(risk, primary) {
  const p = riskParts(risk, primary);
  return section("风险", h("div", { class: "v2-risk dot-text tone-uncertain", role: "status", title: p.tip || risk.text },
    h("span", { class: "dot", "aria-hidden": "true" }), h("span", { text: p.text })));
}

/** Gain / loss tags of free text (alternatives written as 「a；b」): split at 、；，; the first few only. Pure. */
export function altTags(text) {
  return String(text || "").split(/[；;，,、]/).map((t) => t.trim()).filter(Boolean).slice(0, 4);
}

/** Gain / loss tag of a swap alternative formatted in plain Chinese. Pure. */
export function swapTagText(entry, primary = "") {
  const d = entry?.delta;
  if (!Number.isFinite(d)) return "";
  const p = /^(Vo|Da|Vi)$/.test(primary) ? primary : "主属性";
  switch (entry.metric) {
    case "sp_early": return `前期 SP ${signed(Math.round(d))}`;
    case "sp_final": return `整局 SP ${signed(Math.round(d))}`;
    case "unit": return `同组联动 ${signed(Math.round(d))}`;
    case "hand_early": return `前期试镜打分 ${signedPct(d)}`;
    case "hand_final": return `决赛试镜打分 ${signedPct(d)}`;
    case "opening_early": return `起手 ${p} 手牌 ${signedPct(d)}`;
    case "passive": return `决赛被动 ${signedPct(d)}`;
    case "s_live_early": return `前期 ${p} 手牌 ${signed(Math.round(d))}`;
    case "s_live": return `${p} 手牌 ${signed(Math.round(d))}`;
    case "cap": return `${p} 上限 ${signed(Math.round(d))}`;
    case "effective_stat": return `决赛 ${p} ${signed(Math.round(d))}`;
    case "mental_final": return `决赛 Me ${signed(Math.round(d))}`;
    default: return "";
  }
}

function swapCard(id, owned, cls) {
  const art = anyCardArt(id);
  const rarity = art?.rarity ? ` rar-${String(art.rarity).toLowerCase()}` : "";
  const lv = levelText(owned?.details?.[id]);
  const facts = `${name(id)}${art?.rarity ? ` · ${art.rarity}` : ""}${lv ? ` · ${lv}` : ""}`;
  const img = art?.src
    ? h("img", { class: "v2-alt-card-img", src: art.src, alt: "", width: "36", height: "36", draggable: "false", decoding: "async" })
    : h("span", { class: "v2-alt-card-img v2-card-empty", "aria-hidden": "true" }, icon("card", { size: 16 }));
  return h("span", { class: `v2-alt-card ${cls}`, title: facts },
    h("span", { class: `v2-alt-card-frame${rarity}`, "aria-hidden": "true" }, img),
    h("span", { class: "v2-alt-card-name" }, jaText(shortName(id, id))));
}

/** A whole other team (another P idol or 主属性): its five or six cards instead of what is swapped. */
function teamCards(alt, owned) {
  const { p_card: p, s_cards: s, guest } = alt.proposal;
  return h("span", { class: "v2-alt-team" }, [p, ...s, guest].filter(Boolean).map((id, i) => swapCard(id, owned, i ? "is-in" : "is-in is-p")));
}

function altRow(alt, { owned, primary, disabled, onUse, scope, focusKey, index }) {
  const CONSTRAINTS = marksOf(scope);
  const d = alt.scoreDelta;
  const bad = [...alt.swap.in.filter((id) => CONSTRAINTS.exclude.has(id)), ...alt.swap.out.filter((id) => CONSTRAINTS.lock.has(id))];
  const structuredTags = [
    ...(alt.gains || []).map((g) => ({ cls: "is-gain", text: swapTagText(g, primary) })),
    ...(alt.losses || []).map((l) => ({ cls: "is-loss", text: swapTagText(l, primary) })),
  ].filter((t) => t.text);
  const tags = structuredTags.length
    ? structuredTags.map((t) => h("span", { class: `v2-tag ${t.cls}`, text: t.text }))
    : (alt.items || []).map((t) => h("span", { class: "v2-tag", text: t }));
  return h("li", { class: `v2-alt${bad.length ? " is-excluded" : ""}`, dataset: { candidate: alt.id }, title: bad.length ? "含已排除或已锁定的卡" : alt.text || null },
    h("div", { class: "v2-alt-head" },
      alt.whole ? h("span", { class: "v2-alt-name" }, alt.primary && alt.primary !== primary ? badgeIcon(attrIconKey(alt.primary), { size: 16, decorative: true, cls: "v2-attr-img" }) : null, jaText(alt.label)) : h("span", { class: "v2-alt-swap" },
        h("span", { class: "v2-alt-group is-out" }, alt.swap.out.map((id) => swapCard(id, owned, "is-out"))),
        icon("chevron", { size: 16, cls: "v2-arrow" }),
        h("span", { class: "v2-alt-group is-in" }, alt.swap.in.map((id) => swapCard(id, owned, "is-in")))),
      Number.isFinite(d) ? h("span", { class: `v2-delta${d < 0 ? " is-neg" : ""}`, title: `${METRIC_LABELS.score.tip}；换后比当前推荐${d < 0 ? "低" : "高"} ${Math.abs(d).toFixed(1)}`,
        text: d ? `评分 ${signed(d)}` : "评分相同" }) : null,
      h("button", { class: "btn btn-small", type: "button", disabled: disabled || bad.length > 0, dataset: { focusKey: `${focusKey}:alt-${index}` },
        title: "改用这套编队", onclick: () => onUse(alt) }, "应用")),
    alt.whole ? teamCards(alt, owned) : null,
    h("div", { class: "v2-tags" }, tags));
}

/**
 * The v2 block for the shown candidate `top` (main or a swap alternative). `rerender` redraws the field; `onUse(alt)`
 * adopts a swap alternative; `onBack()` returns to the main recommendation; `onRecalc({lock, exclude})` only when
 * `canRecalc` (the host supports constraints); `onReplace({id, index})` opens the card picker for that slot.
 * A scenario without a Guest leaves `top.proposal.guest` out. `describe(id)` = {lines: [{text, gain, tip}], tip, detail}
 * gives the text under a card where the proposal has no v2 reasons / roles; `scope` separates the marks of the scenarios.
 */
export function v2Block({ proposal, top, owned, focusKey, disabled, canRecalc = false, refine = null, describe = null, scope = "wing", onUse, onBack, onRecalc, onReplace, rerender }) {
  const CONSTRAINTS = marksOf(scope);
  const v2 = proposal.v2;
  const ids = [top.proposal.p_card, ...top.proposal.s_cards, top.proposal.guest].filter(Boolean);
  const attr = top.primary || proposal.primary;
  const lines = top.main ? cardLines(v2, attr) : {};
  const badge = badgeIcon(attrIconKey(attr), { size: 20, decorative: true, cls: "v2-attr-img" });
  const head = h("div", { class: "v2-head" },
    h("span", { class: `v2-attr is-${(attr || "").toLowerCase()}`, title: `主属性 ${attr || "—"}` }, badge, h("span", { text: attr || "—" })),
    scoreBar(top.score ?? v2.score), refineStatus(v2.optimal, refine));
  const reasonByCard = new Map();
  if (top.main) {
    for (const r of v2.reasons || []) {
      const cards = Array.isArray(r?.cards) ? r.cards : [];
      if (!cards.length) continue;
      const info = formatReason(r, attr);
      const target = cards.length === 1 ? cards[0] : (cards.find((id) => !reasonByCard.has(id)) || cards[0]);
      if (!reasonByCard.has(target)) reasonByCard.set(target, { text: info.text, tip: info.tip });
      else if (info.tip) {
        const cur = reasonByCard.get(target);
        cur.tip = [cur.tip, info.tip].filter(Boolean).join("\n");
      }
    }
  }
  const tile = (id, index, detail) => {
    const base = { id, index, scope, focusKey, disabled, rerender };
    const said = describe?.(id);
    if (said) return cardTile({ ...base, detail: said.detail || detail, lines: said.lines || [], tip: said.tip });
    const role = top.main ? v2.roles?.[id] : null;
    const m = role?.metric ? metricLabel(role.metric, attr) : null;
    const baseTip = m ? `${m.tip}${role.skill ? `\n技能：${role.skill}` : ""}` : "";
    const reason = reasonByCard.get(id);
    const line = reason?.text || lines[id];
    const lineTip = [reason?.tip, baseTip].filter(Boolean).join("\n");
    const estimate = v2.estimated?.has(id) ? [{ text: "估算", tip: "未满级，属性按满级数据估算" }] : [];
    return cardTile({ ...base, detail, lines: [{ text: line, tip: lineTip, gain: Boolean(reason?.text) }, ...estimate], replaceable: Boolean(role?.replaceable) });
  };
  const strip = h("div", { class: "v2-strip", role: "group", "aria-label": "推荐编队" },
    tile(ids[0], 0, null),
    h("span", { class: "v2-strip-sep", "aria-hidden": "true" }),
    h("div", { class: `v2-strip-s${ids.length === 5 ? " is-four" : ""}` }, ids.slice(1).map((id, i) => [i === 4 ? h("span", { class: "v2-strip-sep", "aria-hidden": "true" }) : null,
      tile(id, i + 1, owned?.details?.[id])])));
  const menu = CONSTRAINTS.open && ids.includes(CONSTRAINTS.open)
    ? cardMenu({ id: CONSTRAINTS.open, index: ids.indexOf(CONSTRAINTS.open), scope, focusKey, disabled, canRecalc, onRecalc, onReplace, rerender }) : null;
  const marks = markCount(scope) ? h("div", { class: "v2-marks", role: "group", "aria-label": "标记" },
    h("span", { class: "v2-marks-count muted small", text: `锁定 ${CONSTRAINTS.lock.size} · 排除 ${CONSTRAINTS.exclude.size}` }),
    h("button", { class: "btn btn-small v2-recalc", type: "button", disabled: disabled || !canRecalc, title: canRecalc ? "按锁定和排除重新推荐" : HOST_TIP,
      dataset: { focusKey: `${focusKey}:recalc` }, onclick: () => onRecalc(teamConstraints(scope)) }, "重新推荐"),
    symBtn("close", "v2-clear", "清除标记", `${focusKey}:clear`, () => { resetTeamConstraints(scope); rerender(); }, { disabled })) : null;
  const back = top.main ? null : h("div", { class: "v2-back" }, h("button", { class: "btn btn-small btn-text", type: "button", disabled, dataset: { focusKey: `${focusKey}:back` }, onclick: onBack }, glyph("back", { size: 14 }), "综合推荐"));
  // Per-card gains sit directly under each slot (.v2-card-line.is-gain); remove the separate 3-line 推荐理由 block.
  const reasons = top.main || !top.reasons?.length ? null
    : h("div", { class: "v2-tags" }, top.reasons.map((t) => h("span", { class: "v2-tag", text: t })));
  const alts = v2.swaps.filter((a) => a.id !== top.id);
  const altBlock = alts.length ? h("details", { class: "v2-alts-wrap" },
    h("summary", { class: "v2-title" }, `备选（${alts.length}）`),
    h("ul", { class: "v2-alts" }, alts.map((a, i) => altRow(a, { owned, primary: proposal.primary, disabled, onUse, scope, focusKey, index: i })))) : null;
  const realRisk = v2.risk && v2.risk.metric !== "unknown_effects" ? riskRow(v2.risk, attr) : null;
  return h("div", { class: "v2-block" }, head, strip, menu, marks, back, reasons, realRisk, altBlock);
}
