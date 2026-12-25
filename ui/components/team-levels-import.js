// Recognised Lv / 凸 (tools/owned_levels_scan.py, agent/core/card_list_scan.py -> ui/game-assets/owned-levels.js, local and
// gitignored), validated for the 资源 page: resource-panel.js auto-accepts clear readings, the rest wait under 待确认.
// 2026-12-23 user: the bulk 「导入识别的 Lv / 凸」 dialog is gone (it repeated those two paths). Pure helpers, node-tested.
import { scanSuffix } from "./scan-version.js";
import { MAX_LEVEL, MAX_LIMIT_BREAK } from "./team-store.js";

const ID = /^[12]\d{9}$/;
const FRAME = /^[\w./-]{1,200}$/;

const lvOk = (v) => Number.isInteger(v) && v >= 1 && v <= MAX_LEVEL;
const lbOk = (v) => Number.isInteger(v) && v >= 0 && v <= MAX_LIMIT_BREAK;

/** "YYYY-MM-DD" of the recording a frame path names (…-20261006-… / …20261007/…), else "". */
export function frameDate(path) {
  const m = /(?:^|[^\d])(20\d{2})(\d{2})(\d{2})(?!\d)/.exec(path || "");
  return m ? `${m[1]}-${m[2]}-${m[3]}` : "";
}

/**
 * Validated scan: {cards: [{id, level, limitBreak, confidence, frame, frames, date, stale}], generatedAt, scanDate}.
 * `stale` = the reading's recording date is before the scan date (or unknown).
 */
export function cleanLevelScan(data) {
  const out = { cards: [], generatedAt: "", scanDate: "", rejected: 0 };
  if (!data || typeof data !== "object" || data.version !== 1) return out;
  out.generatedAt = typeof data.generated_at === "string" ? data.generated_at.slice(0, 32) : "";
  out.scanDate = /^\d{4}-\d{2}-\d{2}/.test(out.generatedAt) ? out.generatedAt.slice(0, 10) : "";
  out.rejected = Number.isInteger(data.rejected_tiles) && data.rejected_tiles > 0 ? Math.min(data.rejected_tiles, 99999) : 0;
  const cards = data.cards && typeof data.cards === "object" && !Array.isArray(data.cards) ? data.cards : {};
  const selfScan = data.generated_by === "agent/core/card_list_scan.py";
  for (const [id, c] of Object.entries(cards).slice(0, 3000)) {
    if (!ID.test(id) || !c || typeof c !== "object") continue;
    const level = id.startsWith("2") && lvOk(c.level) ? c.level : null;   // P cards have no level
    const limitBreak = lbOk(c.limit_break) ? c.limit_break : null;
    if (level === null && limitBreak === null) continue;
    const frame = typeof c.frame === "string" && FRAME.test(c.frame) ? c.frame : "";
    // Dated by the newest frame that read the same value; a self-scrolling scan's frames ("support#3") are as new as the scan.
    const latest = typeof c.latest_frame === "string" && FRAME.test(c.latest_frame) ? c.latest_frame : frame;
    const date = frameDate(latest) || frameDate(frame) || (selfScan ? out.scanDate : "");
    out.cards.push({ id, level, limitBreak, frame, date, frames: Number.isInteger(c.frames) ? c.frames : 0,
      confidence: typeof c.confidence === "number" && Number.isFinite(c.confidence) ? Math.max(0, Math.min(1, c.confidence)) : null,
      stale: !date || (out.scanDate && date < out.scanDate) });
  }
  out.cards.sort((a, b) => a.id.localeCompare(b.id));
  return out;
}

export async function loadLevelScan() {
  try {
    const module = await import(`../game-assets/owned-levels.js${scanSuffix()}`);
    return cleanLevelScan(module.default);
  } catch {
    return cleanLevelScan(null);
  }
}
