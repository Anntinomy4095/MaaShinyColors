// Synthetic 「运行中」 preview frame for a 283 Stage auto run (?live=s283; a made-up hand scored by the real advisor).
// Same shape as agent/core/live_status.py with the stage283 section (agent/core/stage283_exec.battle_view).
export default {
  version: 1, run_id: "preview-s283", state: "running", outcome: null, outcome_text: null,
  started_at: "2026-12-19T12:00:00+00:00", updated_at: "2026-12-19T12:08:20+00:00", elapsed_s: 500,
  tasks: [{ name: "Stage283Auto", label: "283 Stage", state: "running", text: "进行" }],
  current: "Stage283Auto", step: "283 Stage · 第1季 第8周 · 舞台 · 出牌",
  progress: { done: 0, total: 1 }, clicks: { used: 212, cap: null }, last_frame_at: "2026-12-19T12:08:19+00:00", wing: null,
  stage283: {
    season: 1, week: 8, screen: "battle_stage", action: "tap_card", reason: "best_play", acts: 212,
    stop: null, stop_text: null, finished: false,
    insights: [
      {name: "センスの芽生え", zh: "感性萌芽", stars: 1, kind: "sense", short: "感性+4"},
      {name: "日課のトレーニング", zh: "日常训练", stars: 1, kind: "technique", short: "技巧+30 · 结束时经验+100"},
      {name: "輝くワントーン", zh: "闪耀的单色调", stars: 1, kind: "technique", short: "含同花时 技巧+100"},
      {name: "完璧な統一感", zh: "完美的统一感", stars: 3, kind: "sense", short: "含同花时 感性×1.5"},
      {name: "一対一", zh: "一对一", stars: 1, kind: "technique", short: "含一对时 技巧+60"},
    ],
    insight_max: 5,
    insight_count: 5,
    unit: { total_bonus: { Vo: 80, Da: 75, Vi: 120 }, main_attr: "Vi", mental_supports: 1, exp_supports: 1 },
    battle: {
      kind: "stage", turn: 3, turn_max: 5, confirm_left: 3, change_left: 1, mental: 186, zone: "available", gap: 26000, tier: "great", target: {current: 14760, success: 20000, great: 40760, gap: 26000, tier: "great"}, attr: "Vi", multiplier: 4.5,
      hand: [
        {rank: 1, position: "S", hidden: false, selected: true, marks: ["+s4"], selectable: true},
        {rank: 12, position: "S", hidden: false, selected: true, marks: [], selectable: true},
        {rank: 9, position: "L", hidden: false, selected: false, marks: ["x"], selectable: false},
        {rank: 9, position: "S", hidden: false, selected: true, marks: ["+t20"], selectable: true},
        {rank: 4, position: "O", hidden: false, selected: false, marks: [], selectable: true},
        {rank: 6, position: "S", hidden: false, selected: true, marks: ["r"], selectable: true},
        {rank: 7, position: "L", hidden: false, selected: false, marks: [], selectable: true},
        {rank: 2, position: "S", hidden: false, selected: true, marks: [], selectable: true},
      ],
      advice: {kind: "play", cards: [0, 1, 3, 5, 7], role: "flush", points: 22194, zone: false, plan_total: null, role_target: "auto", build_role: "flush", aim_role: "flush", reason_code: null, outlook: [{turn: 3, attr: "Vi", value: 4.5, known: true}, {turn: 4, attr: null, value: 4.5, known: false}, {turn: 5, attr: "Vi", value: 4.5, known: true}], omitted: [], terms: {technique: 274, sense: 18.0, zone: 1.0}, gains: {"センスの芽生え": 7398, "日課のトレーニング": 2430, "輝くワントーン": 8100, "完璧な統一感": 7398, "一対一": 0}},
      alternatives: [{kind: "play", cards: [0], role: "high_card", points: 2066}, {kind: "play", cards: [3], role: "high_card", points: 1552}],
    },
  },
};
