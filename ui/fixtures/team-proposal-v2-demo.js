// Browser-preview sample of a version-2 recommended team (?proposal=v2): the shape of the real v2 output with made-up numbers
// and public wiki card ids (a legal team: six different idols).
export default {
  version: 2, status: "needs_confirmation", primary: "Vo", engine: "true_end", generated_at: "2026-12-05T10:00:00+0800",
  requested_p_card: "1040010090", requested_primary: "auto", compared_primaries: ["Vo", "Da", "Vi"],
  proposal: { p_card: "1040010090", s_cards: ["2040040090", "2050070010", "2040250050", "2040060080"], guest: "2040050080" },
  recommender: { ProxyTERating: 96.8, rating_label: "ESTIMATED", growth: { effective_stats: { Vo: 663.2 }, sp: 322.2, sp_required: 280, route_feasible: true }, battle: { rows: [] } },
  timing: { index_ms: 1618.7, search_ms: 243.7, rerank_ms: 300.2, total_ms: 2545.6, truncated: true },
  reasons_v2: [
    { kind: "card", cards: ["2040040090"], slot: "S1", metric: "unit", delta: 96.67, unit: "points", week: null, score_delta: 4.75, replacement: "2040250050",
      text_zh: "月岡恋鐘 · 同团精通 +97 · 可学「にゃんにゃんにゃ～ん♡＋」（22 周前）" },
    { kind: "card", cards: ["2050070010"], slot: "S2", metric: "unit", delta: 80.67, unit: "points", week: null, score_delta: 2.79, replacement: "2040210040",
      text_zh: "三峰結華 · 同团精通 +81 · 可学「HoP PoP らびっつ」（22 周前）" },
    { kind: "card", cards: ["2040050080"], slot: "Guest", metric: "unit", delta: 70.0, unit: "points", week: null, score_delta: 0.73, replacement: "2040200060",
      text_zh: "田中摩美々 · 同团精通 +70 · 可学「murmurmaid＋」（22 周前）" },
  ],
  risk: { kind: "data_gap", metric: "unknown_effects", value: 21, week: null, text_zh: "未解析效果 21（按 0 计）" },
  alternatives: [
    { swap: { out: ["2040060080"], in: ["2020090010"] }, rating_delta: -4.33, losses: [{ metric: "unit", delta: -72, unit: "points" }],
      text_zh: "白瀬咲耶 → 黛冬優子 · 得分 −4.33 · 同团精通 −72" },
    { swap: { out: ["2040050080"], in: ["2020100010"] }, rating_delta: -1.93, losses: [{ metric: "hand_early", delta: -0.0385, unit: "ratio" }],
      text_zh: "田中摩美々 → 和泉愛依 · 得分 −1.93 · 手牌输出 −3.9%（22 周前）" },
  ],
  roles: [
    { card: "2040040090", slot: "S1", metric: "unit", delta: 96.67, score_delta: 4.75, replaceable: false, skill: "にゃんにゃんにゃ～ん♡＋", role_zh: "同团精通" },
    { card: "2050070010", slot: "S2", metric: "sp_early", delta: 38.5, score_delta: 2.79, replaceable: false, skill: null, role_zh: "SP 供给" },
    { card: "2040250050", slot: "S3", metric: "cap", delta: 22, score_delta: 0.01, replaceable: true, skill: null, role_zh: "Vo 上限" },
    { card: "2040060080", slot: "S4", metric: "hand_early", delta: 0.039, score_delta: 1.2, replaceable: false, skill: null, role_zh: "Vo 输出" },
    { card: "2040050080", slot: "Guest", metric: "unit", delta: 70.0, score_delta: 0.73, replaceable: false, skill: "murmurmaid＋", role_zh: "同团精通" },
  ],
  data_gaps: [{ card: "2050070010", slot: "S2", in_team: true, items: ["被动 2", "EX 技能"], items_zh: ["被动 2", "EX 技能"], text_zh: "被动 2、EX 技能未解析，按 0 计算" }],
  learn_plan: [{ order: 1, card_id: "2050070010", week_by: 22 }],
};
