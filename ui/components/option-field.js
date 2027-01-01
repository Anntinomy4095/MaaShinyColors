// OptionField: form controls generated from the PI v2 option schema plus the ui/annotations.json display layer.
// select -> segmented text (<=5 short cases), else pills (<=8 cases) or an in-place filterable list (2026-10-24: no
// dropdowns); switch -> toggle; card picker -> thumbnail button + modal.
// 2026-10-09: `control: "stepper"` = compact − n + spinbutton over numeric cases (non-numeric cases such as 全部用完 sit
// after the largest number) with optional quick chips; `control: "stage_target"` = segmented quick cases + 自定义, which
// reveals the remaining cases as pills grouped by area. Explanations stay out of the layout (2026-10-24: the layout carries the
// information): the option description, an annotation `note` and `hints[case]` are tooltips; only a 「消耗：…」 statement
// stays visible under the control, and a note starting with 暂不可用 locks the control with a 「未开放」 tag.
import { h, symBtn, icon, clear, jaText, nextId, focusAfterRender } from "./dom.js";
import { choiceChips, listPicker, unitPicker } from "./choice.js";
import { optionLabel, caseLabel, visibleCases, optionNote, groupNote, teamDisplayText } from "./display.js";
import { itemIcon, itemKeyFor, itemSpec } from "./game-assets.js";
import { pickerButton, openItemPicker, groupSummary } from "./card-picker.js";
import { trainingCardButton, openTrainingCardPicker } from "./team-picker.js";
import { teamField } from "./team-field.js";
import { ownedCards } from "./team-store.js";
import { cleanWanted, loadKnowhowData } from "./knowhow-data.js";
import { SCENARIO_LABEL, targetPlan } from "./knowhow-auto-plan.js";

// 2026-12-02: up to 5 short cases share one segmented style (Grade/彩排 难度, 满员换会场, 保留マニー ...); longer lists use pills
const SEGMENT_MAX_CASES = 5;
const SEGMENT_MAX_CHARS = 9;
const CHIP_MAX_CASES = 8;

export function optionControlKind(spec, cases = spec.cases, note = {}) {
  if (note.control === "card_picker") return "card";
  if (note.control === "stepper" && cases.length >= 1) return "stepper";
  if (note.control === "stage_target" && (note.quick_cases || []).length) return "stage";
  if (note.control === "unit_grid" && cases.length > 1) return "units";
  const names = cases.map((c) => c.name);
  if (note.control === "segmented" && names.length > 1 && names.length <= 6) return "segmented";  // annotations override
  if (spec.type === "switch" && names.length === 2 && names.includes("Yes") && names.includes("No")) return "switch";
  // annotations `control: "switch"` + `switch_on`: a two-case on/off select shown as a toggle (case names unchanged)
  if (note.control === "switch" && names.length === 2 && names.includes(note.switch_on)) return "switch";
  if (spec.type === "select" || spec.type === "switch") {
    if (names.length <= 1) return "readonly";
    if (names.length <= SEGMENT_MAX_CASES && note.labels.every((n) => n.length <= SEGMENT_MAX_CHARS)) return "segmented";
    return names.length <= CHIP_MAX_CASES ? "chips" : "list";
  }
  if (spec.type === "input") return "input";
  return "readonly";
}

/** Short display text for a chosen case (kept for callers without state: Yes/No become 开/关). */
export function caseText(spec, value) {
  if (spec?.type === "switch" && (value === "Yes" || value === "No")) return value === "Yes" ? "开" : "关";
  return value ?? "—";
}

/** visible stays null (rules live in the label tooltip); flags unavailable & unverified notes via tags. */
export function splitNote(text) {
  if (!text) return { visible: null, tip: null, unavailable: false, unverified: false };
  return { visible: null, tip: text, unavailable: text.startsWith("暂不可用"), unverified: /还没实机采样/.test(text) };
}

/** The note of an option for its current value (annotations `keep_cases`, else `keep`); shown in the label tooltip. */
export function keptNote(note, value) {
  return note?.keep_cases?.[value] || note?.keep || null;
}

export function optionField({ state, key, value, disabled, onChange, focusKey, actions = null, siblings = null, limit = null }) {
  const spec = state.schema.options[key];
  const note = optionNote(state, key);
  const cases = visibleCases(state, key, value, siblings);
  const kind = optionControlKind(spec, cases, { ...note, labels: cases.map((c) => caseLabel(state, key, c.name)) });
  const id = nextId("opt");
  const isDefault = value === spec.default_case;
  const split = splitNote(note.note);
  if (split.unavailable && isDefault) disabled = true;   // a changed value can still be switched back
  const labelTag = ["segmented", "chips", "list", "readonly", "card", "stepper", "stage", "units"].includes(kind) ? "span" : "label";
  // Item badge: the annotation's item, else an item named by a switch's key (shop goods, training ticket).
  const item = itemSpec(state, note.item || (spec.type === "switch" ? itemKeyFor(key) : null));
  // The value's consequence (keep_cases / keep) joins the tooltip, no visible line
  const keepText = keptNote(note, value ?? spec.default_case);
  const description = key === "Match编队" ? spec.description?.replace("按「おまかせ編成」补满", "自动补齐") : spec.description;
  const tip = teamDisplayText([keepText, split.tip, description].filter(Boolean).join("\n")) || null;
  const labelRow = h("div", { class: "field-label-row", title: tip },
    item ? itemIcon(item, { size: 20, label: "" }) : null,
    h(labelTag, { class: "field-label", for: labelTag === "label" ? id : null, id: `${id}-label` }, jaText(optionLabel(state, key))),
    split.unavailable ? h("span", { class: "field-tag", text: "未开放" })
      : split.unverified ? h("span", { class: "field-tag", title: split.tip, text: "未采样" }) : null,
    isDefault ? null : h("span", { class: "field-changed", title: `默认：${caseLabel(state, key, spec.default_case)}`, role: "img", "aria-label": "已修改" }));
  let control;
  let extra = null;
  if (kind === "stepper") {
    ({ control, extra } = stepperControl({ state, key, value, cases, note, disabled, onChange, focusKey, limit, labelledBy: `${id}-label` }));
  } else if (kind === "stage") {
    ({ control, extra } = stageControl({ state, key, value, cases, note, disabled, onChange, focusKey, labelledBy: `${id}-label` }));
  } else if (kind === "card") {
    const goScan = actions?.setTab ? () => actions.setTab("resources") : null;
    control = trainingCardButton(value, {
      id, disabled, focusKey, labelledBy: `${id}-label`,
      onclick: () => openTrainingCardPicker(state, { value, onSelect: onChange, goResources: goScan }),
    });
    // Prerequisite at the point of use: the picker lists 持有卡牌 only, so an empty list needs a card scan first.
    const ownedS = ownedCards(state).s || [];
    const notes = [];
    if (!ownedS.length) {
      notes.push(h("p", { class: "field-hint field-prereq" }, jaText("持有卡牌为空"),
        goScan ? symBtn("next", "", "去扫描", `${focusKey}:scan`, goScan) : null));
    }
    extra = notes.length ? notes : null;
  } else if (kind === "switch") {
    const onName = note.control === "switch" && note.switch_on ? note.switch_on : "Yes";
    const offName = onName === "Yes" ? "No" : cases.map((c) => c.name).find((n) => n !== onName);
    const on = value === onName;
    control = h("button", {
      class: `toggle${on ? " is-on" : ""}`, type: "button", role: "switch", id, "aria-checked": String(on),
      "aria-labelledby": `${id}-label`, disabled, dataset: { focusKey },
      onclick: () => onChange(on ? offName : onName),
    }, h("span", { class: "toggle-track" }, h("span", { class: "toggle-thumb" })));
  } else if (kind === "segmented") {
    control = h("div", { class: `segmented text-seg${cases.length === 6 ? " is-three" : ""}`, role: "radiogroup", "aria-labelledby": `${id}-label` },
      cases.map((c, i) => {
        const selected = c.name === value;
        return h("button", {
          class: `segment${selected ? " is-selected" : ""}`, type: "button", role: "radio", "aria-checked": String(selected),
          tabindex: selected || (!cases.some((x) => x.name === value) && i === 0) ? "0" : "-1",
          disabled, dataset: { focusKey: `${focusKey}:${i}` },
          onclick: () => onChange(c.name),
          onkeydown: (event) => {
            const delta = ["ArrowRight", "ArrowDown"].includes(event.key) ? 1 : ["ArrowLeft", "ArrowUp"].includes(event.key) ? -1 : 0;
            if (!delta) return;
            event.preventDefault();
            const next = (i + delta + cases.length) % cases.length;
            onChange(cases[next].name);
            focusAfterRender(`${focusKey}:${next}`);
          },
        }, jaText(caseLabel(state, key, c.name)),
        (note.case_tags || {})[c.name] ? h("span", { class: "chip-tag", title: note.case_tags[c.name].title || null }, note.case_tags[c.name].text) : null);
      }));
  } else if (kind === "units") {
    // `unit_grid` uses the number picker; `overwrite_when` marks the team that will be replaced.
    const shown = value ?? spec.default_case;
    const picker = unitPicker({ options: cases.map((c) => [c.name, unitDigits(c.name), caseLabel(state, key, c.name)]), value: shown,
      onPick: onChange, focusKey, labelledBy: `${id}-label`, disabled });
    const rule = note.overwrite_when;
    const overwrite = rule && Object.entries(rule).every(([k, v]) => (siblings?.[k] ?? state.schema.options[k]?.default_case) === v);
    control = h("div", { class: "unit-grid" }, picker,
      overwrite ? h("span", { class: "team-overwrite", role: "note" }, `将覆盖${caseLabel(state, key, shown)}`) : null);
  } else if (kind === "chips") {
    control = choiceChips({ options: cases.map((c) => [c.name, caseLabel(state, key, c.name), (note.hints || {})[c.name], (note.case_tags || {})[c.name]]), value,
      onPick: onChange, focusKey, labelledBy: `${id}-label`, disabled });
  } else if (kind === "list") {
    control = listPicker({ items: cases.map((c) => ({ value: c.name, text: caseLabel(state, key, c.name), search: c.name })), value,
      onPick: onChange, focusKey, label: optionLabel(state, key), disabled });
  } else if (kind === "input") {
    control = h("input", { class: "input", id, type: "text", value: value ?? "", disabled, dataset: { focusKey }, onchange: (e) => onChange(e.target.value) });
  } else {
    control = h("div", { class: "readonly-value" }, jaText(caseLabel(state, key, value ?? spec.default_case)));
  }
  // annotations `heading`: a small group title above this option; hidden with the option.
  const heading = note.heading ? h("div", { class: "field-heading", role: "heading", "aria-level": "4", text: note.heading }) : null;
  if (heading) ensureSectionStyles();
  const target = key === TARGET_OPTION && (value ?? spec.default_case) === TARGET_CASE ? targetPreview(state) : null;
  return h("div", { class: `field form-row kind-${kind}${heading ? " has-heading" : ""}` }, heading, labelRow, h("div", { class: "field-control" }, control), extra, target);
}

// 剧本「按目标词条」: the scenario the run will pick for the missing wanted entries, and how many of them
// Auto cannot find (names in the tooltip). The run decides again with the same rules (tools/ui_engine.knowhow_target).
const TARGET_OPTION = "Auto核对剧本";
const TARGET_CASE = "按目标词条";
function targetPreview(state) {
  const node = h("p", { class: "field-hint target-preview", role: "status" }, "读取ノウハウ…");
  // the host keeps the wanted list in prefs.knowhow_wanted (the ノウハウ page's store)
  loadKnowhowData({ demo: state.bridgeKind === "mock" }).then((data) => {
    if (!data.loaded) { node.replaceChildren("先在ノウハウ页扫描书库"); return; }
    const plan = targetPlan(cleanWanted(state.prefs?.knowhow_wanted), data.books);
    const manual = plan.entries.filter((e) => e.status === "manual" || e.status === "auto_unknown");
    const where = (e) => (e.status === "auto_unknown" ? "Auto 未确认" : e.scenarios.length === 1 && e.scenarios[0] === "HALO" ? "say \"Halo\"" : "手动 G.R.A.D.");
    node.replaceChildren(...[
      jaText(plan.scenario ? `${SCENARIO_LABEL[plan.scenario]}：${plan.targets.join("、")}` : "没有 Auto 能拿的缺少词条，跑 W.I.N.G."),
      manual.length ? h("span", { class: "muted", title: manual.map((e) => `${e.name}（${where(e)}）`).join("\n") },
        ` · Auto 拿不到 ${manual.length}`) : null,
    ].filter(Boolean));
  }).catch(() => node.replaceChildren("读不到ノウハウ资料"));
  return node;
}

const isNumber = (name) => /^[0-9]+$/.test(name || "");
const unitDigits = (name) => (/(\d+)$/.exec(name || "") || [])[1] || name;

/** Step order of a stepper option: numeric cases ascending, then the other cases (e.g. 全部用完) in schema order. */
export function stepSequence(cases) {
  const names = cases.map((c) => c.name);
  return [...names.filter(isNumber).sort((a, b) => Number(a) - Number(b)), ...names.filter((n) => !isNumber(n))];
}

/** Value `delta` steps away from `value` in `seq`, clamped to the ends (an unknown value starts at the first step). */
export function stepValue(seq, value, delta) {
  const at = Math.max(0, seq.indexOf(value));
  return seq[Math.min(seq.length - 1, Math.max(0, at + delta))];
}

const STEP_KEYS = { ArrowUp: 1, ArrowRight: 1, ArrowDown: -1, ArrowLeft: -1, PageUp: 5, PageDown: -5 };

/** Numeric steps above `max` removed (the first number stays); non-numeric steps (全部用完) keep their place. */
export function limitSequence(seq, max) {
  if (!Number.isFinite(max)) return seq;
  const kept = seq.filter((n) => !isNumber(n) || Number(n) <= max);
  if (kept.some(isNumber)) return kept;
  const first = seq.find(isNumber);
  return first === undefined ? kept : [first, ...kept];
}

/**
 * Compact − n + stepper (WAI-ARIA spinbutton: arrows ±1, PageUp/PageDown ±5, Home/End) with quick chips from the
 * annotation `chips` (only names that exist as cases). The −/+ buttons are pointer helpers outside the tab order.
 */
function stepperControl({ state, key, value, cases, note, disabled, onChange, focusKey, labelledBy, limit = null }) {
  const fullSeq = stepSequence(cases);
  const seq = limit ? limitSequence(fullSeq, limit.max) : fullSeq;
  const trimmed = seq.length < fullSeq.length;
  const at = seq.indexOf(value);
  const numbers = seq.filter(isNumber).map(Number);
  const set = (next) => { if (next !== undefined && next !== value) onChange(next); };
  const label = caseLabel(state, key, value);
  const unit = note.unit && isNumber(value) ? note.unit : "";
  const single = fullSeq.length <= 1;   // a limited stepper keeps its (greyed) buttons
  const canEdit = !disabled && numbers.length > 1;
  const spin = h("span", {
    class: `stepper-value num${canEdit ? " is-editable" : ""}`, role: "spinbutton", tabindex: disabled ? "-1" : "0", "aria-labelledby": labelledBy,
    "aria-valuenow": isNumber(value) ? value : null, "aria-valuemin": numbers.length ? String(numbers[0]) : null,
    "aria-valuemax": numbers.length ? String(numbers[numbers.length - 1]) : null, "aria-valuetext": `${label}${unit}`,
    "aria-disabled": disabled ? "true" : null, "aria-readonly": single ? "true" : null,
    title: canEdit ? "点击可直接输入数字" : null, dataset: { focusKey },
    onkeydown: (event) => {
      if (disabled) return;
      if (event.key in STEP_KEYS) { event.preventDefault(); set(stepValue(seq, value, STEP_KEYS[event.key])); }
      else if (event.key === "Home") { event.preventDefault(); set(seq[0]); }
      else if (event.key === "End") { event.preventDefault(); set(seq[seq.length - 1]); }
    },
  });
  const restoreView = () => {
    spin.replaceChildren(...[h("span", { text: label }), unit ? h("span", { class: "stepper-unit", text: unit }) : null].filter(Boolean));
  };
  restoreView();
  if (canEdit) {
    spin.addEventListener("click", () => {
      if (spin.classList.contains("is-editing")) return;
      spin.classList.add("is-editing");
      const initial = isNumber(value) ? value : String(numbers[0]);
      const input = h("input", {
        class: "stepper-edit num", type: "number", inputmode: "numeric",
        min: String(numbers[0]), max: String(numbers[numbers.length - 1]),
        "aria-label": `${optionLabel(state, key)} 数值`,
        props: { value: initial },
      });
      let done = false;
      const finish = (commit) => {
        if (done) return;
        done = true;
        spin.classList.remove("is-editing");
        restoreView();
        if (!commit) return;
        const n = Number.parseInt(String(input.value ?? "").trim(), 10);
        if (!Number.isFinite(n)) return;
        const clamped = Math.max(numbers[0], Math.min(numbers[numbers.length - 1], n));
        let best = numbers[0];
        let bestDist = Math.abs(clamped - best);
        for (const cand of numbers) {
          const dist = Math.abs(clamped - cand);
          if (dist < bestDist) { best = cand; bestDist = dist; }
        }
        set(String(best));
      };
      input.addEventListener("keydown", (event) => {
        event.stopPropagation?.();
        if (event.key === "Enter") { event.preventDefault?.(); finish(true); }
        else if (event.key === "Escape") { event.preventDefault?.(); finish(false); }
      });
      input.addEventListener("blur", () => finish(true));
      spin.replaceChildren(input);
      input.focus?.();
      input.select?.();
    });
  }
  const button = (delta, text, name) => h("button", {
    class: "stepper-btn", type: "button", tabindex: "-1", "aria-label": name,
    title: delta > 0 && trimmed && isNumber(value) && Number(value) >= numbers[numbers.length - 1] ? `已到上限：${limit.reason}` : name,
    disabled: disabled || (delta < 0 ? at <= 0 : at >= seq.length - 1), onclick: () => set(stepValue(seq, value, delta)),
  }, text);
  const control = h("div", { class: `stepper${single ? " is-single" : ""}` },
    single ? null : button(-1, "−", "减少"), spin, single ? null : button(1, "+", "增加"));
  const names = new Set(seq);
  // a limit that leaves only a few numbers (五倍消耗: 1–4 plays) shows every allowed value, not just the preset chips
  const everyNumber = trimmed && numbers.length <= 6;
  const chips = everyNumber ? seq.filter((name) => isNumber(name) || (note.chips || []).includes(name))
    : (note.chips || []).filter((name) => names.has(name));
  const extra = chips.length ? h("div", { class: "chip-row stepper-chips field-extra", role: "group", "aria-label": "常用值" },
    chips.map((name) => h("button", {
      type: "button", class: `chip${name === value ? " is-on" : ""}`, "aria-pressed": name === value ? "true" : "false", disabled,
      dataset: { focusKey: `${focusKey}:chip:${name}` }, onclick: () => set(name),
    }, h("span", { text: caseLabel(state, key, name) })))) : null;
  return { control, extra };
}

/**
 * Stage target: a segmented strip of the annotation `quick_cases` plus 「自定义」; while a non-quick case is chosen a
 * dropdown of the other cases appears under it. `hints[case]` (or `hints.custom`) is the strip's tooltip.
 */
function stageControl({ state, key, value, cases, note, disabled, onChange, focusKey, labelledBy }) {
  const quick = (note.quick_cases || []).filter((n) => cases.some((c) => c.name === n));
  const others = cases.filter((c) => !quick.includes(c.name));
  const custom = !quick.includes(value);
  const customLabel = note.custom_label || "自定义";
  const items = [...quick.map((name) => ({ name, label: caseLabel(state, key, name) })), { name: null, label: customLabel }];
  const pick = (item) => {
    if (item.name) { if (item.name !== value) onChange(item.name); return; }
    if (custom || !others.length) return;
    onChange(others.some((c) => c.name === note.custom_default) ? note.custom_default : others[0].name);
  };
  const selectedIndex = custom ? items.length - 1 : quick.indexOf(value);
  const hint = (note.hints || {})[custom ? "custom" : value] || null;
  const control = h("div", { class: "segmented text-seg stage-seg", role: "radiogroup", "aria-labelledby": labelledBy, title: hint },
    items.map((item, i) => h("button", {
      class: `segment${i === selectedIndex ? " is-selected" : ""}`, type: "button", role: "radio", "aria-checked": String(i === selectedIndex),
      tabindex: i === selectedIndex ? "0" : "-1", disabled: disabled || (!item.name && !others.length), dataset: { focusKey: `${focusKey}:${i}` },
      onclick: () => pick(item),
      onkeydown: (event) => {
        const delta = ["ArrowRight", "ArrowDown"].includes(event.key) ? 1 : ["ArrowLeft", "ArrowUp"].includes(event.key) ? -1 : 0;
        if (!delta) return;
        event.preventDefault();
        const next = (i + delta + items.length) % items.length;
        pick(items[next]);
        focusAfterRender(`${focusKey}:${next}`);
      },
    }, jaText(item.label))));
  const extra = custom && others.length ? h("div", { class: "field-extra" }, stageGrid({ state, key, value, cases: others, disabled, onChange,
    focusKey: `${focusKey}:custom`, label: `${customLabel}关卡` })) : null;
  return { control, extra };
}

const STAGE_AREA = new Map();

/** 「1-1 · Vo 道具」 -> ["1-1", "vo", "Vo 道具"]; 「3-7 · Leader/Center 道具」 -> ["3-7", "lc", "L/C 道具"]. */
function stageParts(label) {
  const [stage, reward = ""] = String(label).split(" · ");
  const kind = /^(Vo|Da|Vi)\b/.exec(reward)?.[1]?.toLowerCase() || (reward.startsWith("Leader") ? "lc" : "");
  const rewardShort = reward.startsWith("Leader") ? "L/C 道具" : reward;
  return [stage, kind, rewardShort];
}

/**
 * Custom stage grouped by area tabs (1..7 / EX): only the active area's 3–4 stages appear at a time,
 * each showing its stage number, reward dot and short reward label.
 */
function stageGrid({ state, key, value, cases, disabled, onChange, focusKey, label }) {
  const areas = new Map();
  let valueArea = null;
  cases.forEach((c, i) => {
    const text = caseLabel(state, key, c.name);
    const [stage, kind, rewardShort] = stageParts(text);
    const area = stage.split("-")[0];
    if (!areas.has(area)) areas.set(area, []);
    areas.get(area).push({ c, i, text, stage, kind, rewardShort });
    if (c.name === value) valueArea = area;
  });
  const firstArea = [...areas.keys()][0];
  valueArea ||= firstArea;
  const saved = STAGE_AREA.get(focusKey);
  if (!saved || saved.val !== value || !areas.has(saved.area)) {
    STAGE_AREA.set(focusKey, { area: valueArea, val: value });
  }
  const root = h("div", { class: "stage-picker" });
  const paint = () => {
    const activeArea = STAGE_AREA.get(focusKey)?.area || valueArea;
    clear(root);
    const tabs = h("div", { class: "chip-row stage-areas", role: "tablist", "aria-label": "区域" },
      [...areas.keys()].map((area) => h("button", {
        type: "button", role: "tab",
        class: `chip stage-area-tab${area === activeArea ? " is-on" : ""}${area === valueArea ? " has-value" : ""}`,
        "aria-selected": String(area === activeArea),
        title: area === "EX" ? "エリアEX" : `エリア${area}`,
        dataset: { focusKey: `${focusKey}:area:${area}` },
        onclick: () => { STAGE_AREA.set(focusKey, { area, val: value }); paint(); },
      }, area)));
    const group = areas.get(activeArea) || [];
    const list = h("div", { class: "chip-row choice-chips stage-grid", role: "radiogroup", "aria-label": label },
      group.map(({ c, i, text, stage, kind, rewardShort }) => {
        const on = c.name === value;
        return h("button", {
          type: "button", role: "radio", class: `chip stage-pill${on ? " is-on" : ""}`, "aria-checked": String(on), title: text,
          tabindex: on ? "0" : "-1", disabled, dataset: { focusKey: `${focusKey}:${i}` },
          onclick: () => { if (!on) onChange(c.name); },
        }, kind ? h("span", { class: `stage-dot is-${kind}`, "aria-hidden": "true" }) : null,
        h("span", { class: "stage-num", text: stage }),
        rewardShort ? h("span", { class: "stage-reward", text: rewardShort }) : null);
      }));
    root.append(tabs, list);
  };
  paint();
  return root;
}

const SECTION_STYLE_HREF = "styles/option-sections.css";

/** Link styles/option-sections.css once (CSP 'self'; index.html and the shared css files stay untouched). */
function ensureSectionStyles() {
  if (typeof document === "undefined" || document.querySelector(`link[href="${SECTION_STYLE_HREF}"]`)) return;
  document.head.append(h("link", { rel: "stylesheet", href: SECTION_STYLE_HREF }));
}

function groupLabel(id, label, changed, title) {
  return h("div", { class: "field-label-row", title: title || null },
    h("span", { class: "field-label", id: `${id}-label` }, jaText(label)),
    changed ? h("span", { class: "field-changed", title: "已修改", role: "img", "aria-label": "已修改" }) : null);
}

/**
 * One row for a group of Yes/No switches. `chips` groups: one toggle chip per switch. item_picker groups: label, a summary button (「银训练券 等 2 项」 / 「未选」) that
 * opens the multi-select picker, and the changed-mark when any member differs from its default.
 */
export function groupField({ state, group, keys, values, disabled, onChange, focusKey, actions = null }) {
  const note = groupNote(state, group);
  if (note.control === "team") return teamField({ state, group, keys, values, disabled, onChange, focusKey, actions });
  const id = nextId("grp");
  const changed = keys.some((k) => values[k] !== state.schema.options[k].default_case);
  if (note.control === "chips") {
    const chips = h("div", { class: "switch-chips", role: "group", "aria-labelledby": `${id}-label` }, keys.map((k, i) => {
      const on = values[k] === "Yes";
      return h("button", { type: "button", disabled, class: `chip${on ? " is-on" : ""}`, "aria-pressed": on ? "true" : "false",
        title: state.schema.options[k].description || null, dataset: { focusKey: `${focusKey}:${i}` },
        text: optionNote(state, k).chip || optionLabel(state, k), onclick: () => onChange({ [k]: on ? "No" : "Yes" }) });
    }));
    return h("div", { class: "field form-row kind-segmented" }, groupLabel(id, note.label || group, changed, note.note), h("div", { class: "field-control" }, chips));
  }
  const on = keys.filter((k) => values[k] === "Yes");
  const lead = h("span", { class: "group-lead", "aria-hidden": "true" },
    on.length ? itemIcon(itemSpec(state, optionNote(state, on[0]).item), { size: 24, label: "" }) : icon("dot", { size: 16 }));
  const labelRow = groupLabel(id, note.label || group, changed, note.note);
  const control = pickerButton({
    id, disabled, focusKey, labelledBy: `${id}-label`, lead, text: groupSummary(state, group, keys, values),
    title: on.map((k) => optionLabel(state, k)).join("、") || null,
    onclick: () => openItemPicker(state, { group, keys, values, onApply: onChange }),
  });
  return h("div", { class: "field form-row kind-group" }, labelRow, h("div", { class: "field-control" }, control));
}
