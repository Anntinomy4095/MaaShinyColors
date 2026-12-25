// 带书「按目标自动」：点「开始」时按目标给书库排序，存成一串书；选书时变灰（与编队同名）或找不到的换下一本。
//   Halo 1 本：按目标命中排序。S.T.E.P. 3 本：选书页只有一屏，从評価値最高的 15 本里选组合，其余作替补。
import { evaluateBook, haloRank, recommendStep } from "./knowhow-rules.js";
import { PER_PAGE, autoStepBook } from "./knowhow-views.js";

export const AUTO_CASE = "按目标自动";
export const HALO_QUEUE = 12;
const score = (b) => (Number.isInteger(b.eval_value) ? b.eval_value : -1);
const byScore = (books) => [...books].sort((a, b) => score(b) - score(a));
const entries = (books, max) => books.map(autoStepBook).filter(Boolean).slice(0, max);

export function haloQueue(books, target, { position = "" } = {}) {
  const ready = books.filter(autoStepBook);
  return entries(haloRank(ready, target, null, { position, limit: HALO_QUEUE }).picks.map((p) => p.book), HALO_QUEUE);
}

/** 选书页第一屏的书（評価値降序，同一本多册各占一格）。 */
export function firstScreen(books) {
  const out = [];
  let cells = 0;
  for (const b of byScore(books)) {
    if (cells >= PER_PAGE) break;
    out.push(b);
    cells += b.count || 1;
  }
  return out;
}

export function stepQueue(books, target, { plan = null, mainBook = null } = {}) {
  const shown = firstScreen(books).filter(autoStepBook);
  const trio = recommendStep(shown, target, { mainBook, plan, maxUnits: PER_PAGE }).best?.trio || [];
  const value = new Map(shown.map((b) => { const e = evaluateBook(b, target); return [b, [e.progress.done, -e.excluded.length, score(b)]]; }));
  const rest = shown.filter((b) => !trio.includes(b)).sort((a, b) => { const x = value.get(a), y = value.get(b); return y[0] - x[0] || y[1] - x[1] || y[2] - x[2]; });
  const queue = entries([...trio, ...rest], PER_PAGE);
  return queue.length >= 3 ? queue : [];
}

/** 本次运行需要的排序："halo"、"step"。 */
export function autoRuns(config) {
  const task = (name) => (config?.tasks || []).find((t) => t.name === name && t.enabled)?.option || {};
  const wing = task("AutoProduce"), week = task("WeeklyProduce");
  return [wing["Produce剧本"] === 'say "Halo"' && wing["Halo带书"] === AUTO_CASE ? "halo" : null,
    week["Auto核对剧本"] === "S.T.E.P." && week["Auto带书"] === AUTO_CASE ? "step" : null].filter(Boolean);
}
