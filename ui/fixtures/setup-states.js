// 预览用的安装与资源状态（?setup=…，仅浏览器预览）。字段与宿主 status.update 一致，数值为虚构。
const TOTAL = 1538;
const library = (extra) => ({ supported: true, state: "idle", icons_ready: false, last: null, ...extra });
const LAST = { cards_complete: true, local_cards: TOTAL, catalog_cards: TOTAL, icons_total: TOTAL, icons_present: TOTAL, latest_release: "2026-12-24", status: "unchanged" };
const DONE = library({ state: "idle", icons_ready: true, last: LAST });
const NONE = library();
const check = (recognition, cards) => ({ id: "preview", recognition, cards });

export const SETUPS = {
  missing: { card_library: NONE, startup_check: check("ready", "missing") },
  downloading: { startup_check: check("ready", "missing"), card_library: library({ state: "running", phase: "icons", total_icons: TOTAL, updated_icons: 620, rest_total: TOTAL, eta_s: 1860, done_demo: 155 }) },
  paused: { startup_check: check("ready", "missing"), card_library: library({ state: "paused", icons_ready: true, done_demo: 760,
    last: { ...LAST, cards_complete: false, local_cards: 501 } }) },
  ready: { card_library: DONE, startup_check: check("ready", "current") },
  incomplete: { card_library: NONE, recognition_ready: false, startup_check: check("missing", "missing") },
  offline: { connected: false, card_library: NONE, startup_check: check("ready", "missing") },
  upgrade: { card_library: DONE, startup_check: check("ready", "current") },
  "upgrade-missing": { card_library: NONE, startup_check: check("ready", "missing") },
};
export const setupHost = (name, host) => ({ ...host, stage283: null, window_layout: { panel_side: "right", supported: true }, pipeline_input_enabled: true, ...SETUPS[name] });
