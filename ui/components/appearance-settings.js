// 设置 → 外观: 主题 / 主题色 / 字号 / 紧凑度 / 动画 / 面板位置 / 布局. Page prefs live in the profile (prefs.*)
// and are applied as root attributes (tokens.css); the panel side is a host window preference (window.layout); 布局 is a
// per-device choice (layout-mode.js).
import { setButton, setGroup, setLine as row, setSegments as segmented, switchRow } from "./settings-rows.js";
import { LAYOUTS, layoutMode } from "./layout-mode.js";

export const THEMES = [["system", "跟随系统"], ["light", "浅色"], ["dark", "深色"]];
export const ACCENTS = [["pink", "粉"], ["sky", "蓝"], ["violet", "紫"], ["teal", "青"]];
export const FONT_SIZES = [["small", "小"], ["normal", "标准"], ["large", "大"], ["xlarge", "特大"]];
export const DENSITIES = [["normal", "标准"], ["compact", "紧凑"]];
export const PANEL_SIDES = [["right", "右侧"], ["left", "左侧"], ["detached", "独立窗口"]];
const DEFAULTS = { theme: "system", accent: "pink", font_size: "normal", density: "normal" };
const OPTIONS = { theme: THEMES, accent: ACCENTS, font_size: FONT_SIZES, density: DENSITIES };

/** A known value of an appearance pref, or its default. */
export function lookPref(prefs, key) {
  const value = prefs?.[key];
  return OPTIONS[key].some(([k]) => k === value) ? value : DEFAULTS[key];
}

/** Root attributes for the prefs (defaults remove the attribute). */
export function applyAppearance(root, prefs) {
  const set = (name, value, fallback) => { if (value === fallback) delete root.dataset[name]; else root.dataset[name] = value; };
  set("theme", lookPref(prefs, "theme"), "system");
  set("accent", lookPref(prefs, "accent"), "pink");
  set("font", lookPref(prefs, "font_size"), "normal");
  set("density", lookPref(prefs, "density"), "normal");
  set("motion", prefs?.reduce_motion === true ? "reduce" : "normal", "normal");
}

const label = (list, key) => list.find(([k]) => k === key)?.[1] || "";

/** Fold summary: only what differs from the defaults (UI conciseness pass 2026-12-16: 跟随系统 is not named either). */
export function appearanceSummary(prefs, panelSide, layout = "auto") {
  const parts = [];
  if (lookPref(prefs, "theme") !== "system") parts.push(label(THEMES, lookPref(prefs, "theme")));
  if (lookPref(prefs, "accent") !== "pink") parts.push(`${label(ACCENTS, lookPref(prefs, "accent"))}色`);
  if (lookPref(prefs, "font_size") !== "normal") parts.push(`字号${label(FONT_SIZES, lookPref(prefs, "font_size"))}`);
  if (lookPref(prefs, "density") === "compact") parts.push("紧凑");
  if (prefs?.reduce_motion === true) parts.push("减弱动效");
  if (panelSide === "left") parts.push("面板在左");
  if (panelSide === "detached") parts.push("独立窗口");
  if (layoutMode(layout) !== "auto") parts.push(label(LAYOUTS, layoutMode(layout)));
  return parts.join(" · ");
}

/** Host layout support (status.update.window_layout): {panel_side, supported, top_inset}; old hosts have none. */
export function windowLayout(host) {
  const w = host?.window_layout || {};
  return { side: panelSide(w.panel_side), supported: w.supported === true, inset: Math.min(12, Math.max(0, Number(w.top_inset) || 0)) };
}

const DOCK_KEY = "sc-ui-dock-side";

/** The docked side 「放回游戏窗口」 returns to (per device; the host keeps its own copy for closing the panel window). */
export function loadDockSide() {
  try { return localStorage.getItem(DOCK_KEY) === "left" ? "left" : "right"; } catch { return "right"; }
}

export function saveDockSide(side) {
  try { if (side === "left" || side === "right") localStorage.setItem(DOCK_KEY, side); } catch { /* storage unavailable: right */ }
}

/** right / left / detached (独立窗口); anything else is the default right side. */
export function panelSide(side) {
  return PANEL_SIDES.some(([key]) => key === side) ? side : "right";
}

export const VISITOR_LABEL = "事务所访客";

export function appearanceView(state, actions) {
  const prefs = state.prefs;
  const pick = (key) => (value) => actions.setPref(key, value);
  const layout = windowLayout(state.host);
  const visitsOn = prefs.hide_chibi_visitor !== true;
  return [setGroup("外观", [
    row("主题", segmented("theme", THEMES, lookPref(prefs, "theme"), pick("theme"))),
    row("主题色", segmented("accent", ACCENTS, lookPref(prefs, "accent"), pick("accent"), { swatch: true })),
    row("字号", segmented("font", FONT_SIZES, lookPref(prefs, "font_size"), pick("font_size"))),
    row("间距", segmented("density", DENSITIES, lookPref(prefs, "density"), pick("density")), { hint: "紧凑：缩小行距和留白，一屏显示更多任务和日志" }),
    switchRow("look-reduce-motion", "减弱动效", prefs.reduce_motion === true, () => actions.setPref("reduce_motion", prefs.reduce_motion !== true)),
    switchRow("look-chibi-visitor", VISITOR_LABEL, visitsOn, () => actions.setPref("hide_chibi_visitor", visitsOn), { focusKey: "look-chibi-visitor",
      extra: setButton("迎接访客", "look-welcome-visitor", () => actions.welcomeVisitor?.()) }),
  ]), setGroup("面板", [
    row("面板位置", segmented("panel", PANEL_SIDES, layout.side, (side) => actions.windowLayout?.(side), { disabled: !layout.supported }),
      { hint: layout.supported ? "独立窗口：面板单独成窗，可拖到别处；关掉它就放回原来的一侧" : "需要在游戏窗口中使用" }),
    row("布局", segmented("layout", LAYOUTS, layoutMode(state.layoutMode), (mode) => actions.setLayout?.(mode)),
      { hint: "双栏：分组列表在左，内容在右；自动：面板够宽时用双栏" }),
  ])];
}
