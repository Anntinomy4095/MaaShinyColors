// P cards still without their True End, as the game's own filter lists them (アイドル一覧 → 絞り込み → True End ミッション：未達成).
// Read by the card scan (agent/core/card_scan_filter.py TE_OPEN), stored as `true_end` of inventory-scan.js; loadHoldings sets it.
/** Free jewels for a card's first True End (P-UR as P-SSR: ). */
export const TE_JEWELS = Object.freeze({ UR: 6000, SSR: 6000, SR: 3000 });
export const TE_SCAN = Object.freeze({ tabs: ["produce"], categories: ["te_open"], stop_below_ssr: false, resume: false });

let current = null;

/** {open: Set, at} of a module's `true_end`, or null (never read, or malformed). */
export function cleanTrueEnd(value) {
  if (!value || typeof value !== "object" || !Array.isArray(value.open)) return null;
  return { open: new Set(value.open.filter((id) => typeof id === "string" && /^1\d{9}$/.test(id)).slice(0, 3000)),
    at: typeof value.generated_at === "string" ? value.generated_at.slice(0, 32) : "" };
}

export function setTrueEnd(value) { current = value || null; }
export function trueEndRead() { return current; }
export function trueEndOpen(id) { return current?.open.has(id) === true; }

/** {total, lines}: jewels of these rarities, one line per rarity. */
export function trueEndJewels(rarities) {
  const counts = {};
  for (const r of rarities) counts[r] = (counts[r] || 0) + 1;
  const known = Object.keys(TE_JEWELS).filter((r) => counts[r]);
  return {
    total: known.reduce((sum, r) => sum + TE_JEWELS[r] * counts[r], 0),
    lines: known.map((r) => `${r} ${counts[r]} 张 × ${TE_JEWELS[r].toLocaleString("en-US")}`),
  };
}
