// 推荐编队 v2 view: team strip (P large | S1-S4 | Guest) with a one-line role per card, score header,
// reason / risk rows, folded 备选 swaps and per-card 锁定 / 排除 / 替换. Display only: it reads the cleaned v2 proposal
// (team-proposal.js cleanV2) and calls back into team-field.js for adopting a team / recalculating with marks.
// Wording: short plain labels with a one-line tooltip (METRIC_LABELS in team-proposal.js).
import { h, icon, jaText } from "./dom.js";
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
const CONSTRAINTS = { lock: new Set(), exclude: new Set() };
const OPEN_CARD = { id: "" };
export function teamConstraints() { return { lock: [...CONSTRAINTS.lock], exclude: [...CONSTRAINTS.exclude] }; }
export function resetTeamConstraints() { CONSTRAINTS.lock.clear(); CONSTRAINTS.exclude.clear(); OPEN_CARD.id = ""; }
export function markCount() { return CONSTRAINTS.lock.size + CONSTRAINTS.exclude.size; }
export function mark(kind, id) {
  const other = kind === "lock" ? "exclude" : "lock";
  CONSTRAINTS[other].delete(id);
  if (CONSTRAINTS[kind].has(id)) CONSTRAINTS[kind].delete(id); else CONSTRAINTS[kind].add(id);
}
/** 替换: the card picked for a slot is kept, the old one is left out; returns the constraints to recalculate with. */
export function replaceCard(oldId, newId) {
  CONSTRAINTS.lock.delete(oldId); CONSTRAINTS.exclude.delete(newId);
  CONSTRAINTS.exclude.add(oldId); CONSTRAINTS.lock.add(newId);
  OPEN_CARD.id = "";
  return teamConstraints();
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

function cardTile({ id, index, detail, line, lineTip, replaceable, gap, focusKey, disabled, rerender }) {
  const art = anyCardArt(id);
  const rarity = art?.rarity ? ` rar-${String(art.rarity).toLowerCase()}` : "";
  const lock = CONSTRAINTS.lock.has(id), exclude = CONSTRAINTS.exclude.has(id);
  const img = art ? h("img", { class: "v2-card-img", src: art.src, alt: "", width: "72", height: "72", draggable: "false", decoding: "async" })
    : h("span", { class: "v2-card-img v2-card-empty", "aria-hidden": "true" }, icon("card", { size: 16 }));
  const lv = levelText(detail);
  const facts = `${name(id)}${art?.rarity ? ` · ${art.rarity}` : ""}${lv ? ` · ${lv}` : ""}`;
  const gapItems = gap ? gap.items.join("、") || gap.text : "";
  const button = h("button", { class: `v2-card-btn${index === 0 ? " is-p" : ""}${exclude ? " is-excluded" : ""}`, type: "button", disabled, "aria-haspopup": "menu",
    "aria-expanded": String(OPEN_CARD.id === id), "aria-label": `${ROLE_LABEL[index]}：${facts}${lock ? "（已锁定）" : exclude ? "（已排除）" : ""}`, title: facts,
    dataset: { focusKey: `${focusKey}:${index}`, card: id },
    onclick: () => { OPEN_CARD.id = OPEN_CARD.id === id ? "" : id; rerender(); } },
  h("span", { class: `v2-card-frame${rarity}` }, img,
    lv ? h("span", { class: "v2-card-lv", text: lv }) : null,
    gap ? h("span", { class: "v2-gap-mark", title: `${gapItems} 未计算：${METRIC_LABELS.unknown_effects.tip}`, text: "!" }) : null,
    lock ? h("span", { class: "v2-card-flag is-lock", title: "已锁定", "aria-hidden": "true" }, lockIcon()) : null,
    exclude ? h("span", { class: "v2-card-flag is-exclude", title: "已排除", text: "排" }) : null));
  return h("div", { class: `v2-card${index === 0 ? " is-p" : ""}${index === 5 ? " is-guest" : ""}`, dataset: { slot: String(index) } },
    button,
    h("span", { class: `v2-role${index === 5 ? " is-guest" : ""}`, text: ROLE_LABEL[index] }),
    h("span", { class: "v2-card-line", title: lineTip || line || null }, line ? jaText(line) : null),
    replaceable ? h("span", { class: "v2-tag v2-replaceable", title: TIPS.replaceable.tip, text: TIPS.replaceable.label }) : null);
}

function cardMenu({ id, index, focusKey, disabled, canRecalc, onRecalc, onReplace, rerender }) {
  const off = disabled || !canRecalc;
  const item = (key, label, tip, onclick) => h("button", { class: "btn btn-small v2-menu-btn", type: "button", role: "menuitem", disabled: off,
    "aria-pressed": key === "replace" ? null : String(CONSTRAINTS[key].has(id)), dataset: { focusKey: `${focusKey}:${key}` }, title: canRecalc ? tip : HOST_TIP, onclick }, label);
  const after = () => { OPEN_CARD.id = ""; rerender(); };
  return h("div", { class: "v2-menu", role: "menu", "aria-label": `${name(id)}：操作`, dataset: { card: id } },
    h("span", { class: "v2-menu-name" }, jaText(name(id))),
    item("lock", "锁定", TIPS.lock, () => { mark("lock", id); after(); }),
    item("exclude", "排除", TIPS.exclude, () => { mark("exclude", id); after(); }),
    onReplace ? item("replace", "替换", TIPS.replace, () => { OPEN_CARD.id = ""; onReplace({ id, index, recalc: onRecalc }); rerender(); }) : null);
}

const signed = (n) => `${n > 0 ? "+" : ""}${Number.isInteger(n) ? n : n.toFixed(1)}`;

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

/** Player-facing one-line recommendation reason from structured counterfactual fields. Pure. */
export function formatReason(r, primary = "") {
  const p = /^(Vo|Da|Vi)$/.test(primary) ? primary : "主属性";
  const cards = Array.isArray(r?.cards) ? r.cards : [];
  if (r?.kind === "synergy" || cards.length >= 2) {
    const key = cards.slice(0, 2).map((id) => shortName(id, id)).join(" + ") || r?.name || "组合联动";
    const matched = /可学\s*「?([^」·\s]+)」?/.exec(r?.text || "");
    const skill = r?.skill || (matched ? matched[1] : "");
    let text = "两人搭配互补，合用整体表现更高";
    if (r?.synergy === "joint_unlock") {
      text = skill ? `两人同队 SP 足够，可额外解锁「${skill}」` : "两人同队 SP 足够，可额外解锁主力技能";
    } else if (r?.synergy === "same_unit") {
      text = "同组合出战，共同触发额外属性/SP 联动";
    } else if (r?.synergy === "passive_trigger") {
      text = "两人同队可额外触发决赛被动加成";
    }
    const names = cards.map(name).filter(Boolean).join(" + ");
    const tip = names && r?.text ? `${names}（${r.text}）` : names || r?.text || "";
    return { key, text, tip };
  }

  const cardId = cards[0] || "";
  const key = shortName(cardId, r?.name) || reasonParts(r, primary).label;
  const learnItem = (r?.items || []).find((item) => /^可学\s+/.test(item));
  const skillFromItem = learnItem ? trimWeek(learnItem.replace(/^可学\s+/, "")) : "";
  const skillName = r?.skill || skillFromItem;
  const d = r?.delta;
  let text = "";
  if (Number.isFinite(d)) {
    switch (r?.metric) {
      case "sp_early": text = `前期多提供约 ${absInt(d)} SP，更早学出主力技能`; break;
      case "sp_final": text = `整局多提供约 ${absInt(d)} SP，能多学技能和上限`; break;
      case "skill": text = skillName ? `可学主力手牌「${skillName}」${r.week && r.week <= 24 ? "（前期可点出）" : ""}` : `提供可学 ${p} 主力手牌`; break;
      case "s_live_early": text = `前期多学 ${absInt(d)} 张 ${p} 主力手牌，试镜更稳`; break;
      case "s_live": text = `多学 ${absInt(d)} 张 ${p} 主力手牌`; break;
      case "opening_early": text = `前期试镜起手抽到 ${p} 手牌的概率高 ${absPct(d)}%`; break;
      case "hand_early": text = `前期试镜手牌打分预计高 ${absPct(d)}%`; break;
      case "hand_final": text = `决赛试镜手牌打分预计高 ${absPct(d)}%`; break;
      case "passive": text = `决赛 ${p} 被动加成预计高 ${absPct(d)}%`; break;
      case "unit": text = `与同组偶像联动，预计多提供 ${absInt(d)} 点属性/SP`; break;
      case "cap": text = `${p} 上限高 ${absInt(d)}，后期属性不易卡上限`; break;
      case "effective_stat": text = `决赛预计 ${p} 属性高约 ${absInt(d)}`; break;
      case "mental_final": text = `决赛预计 Me 高约 ${absInt(d)}，抗压更稳`; break;
      default: break;
    }
  }
  if (!text) text = trimWeek(r?.items?.[0]) || r?.items?.[0] || reasonParts(r, primary).value;
  const cardLabel = cardId ? name(cardId) : key;
  const detail = r?.items?.length ? r.items.join(" · ") : r?.text || "";
  const tip = detail ? `${cardLabel}：${detail}` : cardLabel;
  return { key, text, tip };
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

function swapRow(alt, { owned, primary, disabled, onUse, focusKey, index }) {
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
      h("span", { class: "v2-alt-swap" },
        h("span", { class: "v2-alt-group is-out" }, alt.swap.out.map((id) => swapCard(id, owned, "is-out"))),
        icon("chevron", { size: 16, cls: "v2-arrow" }),
        h("span", { class: "v2-alt-group is-in" }, alt.swap.in.map((id) => swapCard(id, owned, "is-in")))),
      Number.isFinite(d) ? h("span", { class: `v2-delta${d < 0 ? " is-neg" : ""}`, title: `${METRIC_LABELS.score.tip}；换后比当前推荐${d < 0 ? "低" : "高"} ${Math.abs(d).toFixed(1)}`,
        text: `评分 ${signed(d)}` }) : null,
      h("button", { class: "btn btn-small", type: "button", disabled: disabled || bad.length > 0, dataset: { focusKey: `${focusKey}:alt-${index}` },
        title: "改用这套编队；点开始时按它改写所选编队", onclick: () => onUse(alt) }, "应用")),
    h("div", { class: "v2-tags" }, tags));
}

/**
 * The v2 block for the shown candidate `top` (main or a swap alternative). `rerender` redraws the field; `onUse(alt)`
 * adopts a swap alternative; `onBack()` returns to the main recommendation; `onRecalc({lock, exclude})` only when
 * `canRecalc` (the host supports constraints); `onReplace({id, index})` opens the card picker for that slot.
 */
export function v2Block({ proposal, top, owned, focusKey, disabled, canRecalc = false, refine = null, onUse, onBack, onRecalc, onReplace, rerender }) {
  const v2 = proposal.v2;
  const ids = [top.proposal.p_card, ...top.proposal.s_cards, top.proposal.guest];
  const attr = proposal.primary;
  const lines = top.main ? cardLines(v2, attr) : {};
  const badge = badgeIcon(attrIconKey(attr), { size: 20, decorative: true, cls: "v2-attr-img" });
  const head = h("div", { class: "v2-head" },
    h("span", { class: `v2-attr is-${(attr || "").toLowerCase()}`, title: `主属性 ${attr || "—"}` }, badge, h("span", { text: attr || "—" })),
    scoreBar(v2.score), refineStatus(v2.optimal, refine));
  const tile = (id, index, detail) => {
    const role = top.main ? v2.roles?.[id] : null;
    const m = role?.metric ? metricLabel(role.metric, attr) : null;
    const lineTip = m ? `${m.tip}${role.skill ? `\n技能：${role.skill}` : ""}` : "";
    return cardTile({ id, index, detail, line: lines[id], lineTip, replaceable: Boolean(role?.replaceable), focusKey, disabled, rerender });
  };
  const strip = h("div", { class: "v2-strip", role: "group", "aria-label": "推荐编队" },
    tile(ids[0], 0, null),
    h("span", { class: "v2-strip-sep", "aria-hidden": "true" }),
    h("div", { class: "v2-strip-s" }, ids.slice(1).map((id, i) => [i === 4 ? h("span", { class: "v2-strip-sep", "aria-hidden": "true" }) : null,
      tile(id, i + 1, owned?.details?.[id])])));
  const menu = OPEN_CARD.id && ids.includes(OPEN_CARD.id)
    ? cardMenu({ id: OPEN_CARD.id, index: ids.indexOf(OPEN_CARD.id), focusKey, disabled, canRecalc, onRecalc, onReplace, rerender }) : null;
  const marks = markCount() ? h("div", { class: "v2-marks", role: "group", "aria-label": "标记" },
    h("span", { class: "v2-marks-count muted small", text: `锁定 ${CONSTRAINTS.lock.size} · 排除 ${CONSTRAINTS.exclude.size}` }),
    h("button", { class: "btn btn-small v2-recalc", type: "button", disabled: disabled || !canRecalc, title: canRecalc ? "按锁定和排除重新推荐" : HOST_TIP,
      dataset: { focusKey: `${focusKey}:recalc` }, onclick: () => onRecalc(teamConstraints()) }, "重新推荐"),
    h("button", { class: "btn btn-small btn-text v2-clear", type: "button", disabled, dataset: { focusKey: `${focusKey}:clear` },
      onclick: () => { resetTeamConstraints(); rerender(); } }, "清除标记")) : null;
  const back = top.main ? null : h("div", { class: "v2-back" }, h("button", { class: "btn btn-small btn-text", type: "button", disabled, dataset: { focusKey: `${focusKey}:back` }, onclick: onBack }, "综合推荐"));
  const reasons = top.main ? (v2.reasons.length ? reasonRows(v2.reasons, attr) : null)
    : (top.reasons?.length ? section("推荐理由", h("div", { class: "v2-tags" }, top.reasons.map((t) => h("span", { class: "v2-tag", text: t })))) : null);
  const alts = v2.swaps.filter((a) => a.id !== top.id);
  const altBlock = alts.length ? h("details", { class: "v2-alts-wrap" },
    h("summary", { class: "v2-title" }, `备选（${alts.length}）`),
    h("ul", { class: "v2-alts" }, alts.map((a, i) => swapRow(a, { owned, primary: attr, disabled, onUse, focusKey, index: i })))) : null;
  const realRisk = v2.risk && v2.risk.metric !== "unknown_effects" ? riskRow(v2.risk, attr) : null;
  return h("div", { class: "v2-block" }, head, strip, menu, marks, back, reasons, realRisk, altBlock);
}
