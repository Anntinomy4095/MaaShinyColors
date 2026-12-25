"""2026-12-05: recommended-team v2 view (reasons / risk / swap alternatives / data gaps) and the version-1 fallback."""
import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_js(body):
    prelude = "import './tests/fixtures/ui/fake_dom.mjs';\n"
    result = subprocess.run(["node", "--input-type=module", "-e", prelude + body], cwd=ROOT,
                            capture_output=True, text=True, encoding="utf-8", timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


SETUP = """
const P = await import('./ui/components/team-proposal.js');
const V = await import('./ui/components/team-v2-view.js');
const demo = (await import('./ui/fixtures/team-proposal-v2-demo.js')).default;
"""


class TeamV2Tests(unittest.TestCase):
    def test_clean_v2_fields(self):
        out = run_js(SETUP + """
const c = P.cleanProposal(demo);
console.log(JSON.stringify({ v: c.v2 && { reasons: c.v2.reasons.length, risk: c.v2.risk.metric, truncated: c.v2.truncated,
  swaps: c.v2.swaps.map((s) => [s.id, s.proposal.s_cards[3], s.proposal.guest]), gaps: c.v2.gaps[0].items, score: c.v2.score },
  cands: P.proposalCandidates(c).map((x) => [x.id, x.main]), lines: P.cardLines(c.v2, "Vo") }));
""")
        self.assertEqual(out["v"]["reasons"], 3)
        self.assertEqual(out["v"]["risk"], "unknown_effects")
        self.assertTrue(out["v"]["truncated"])
        self.assertEqual(out["v"]["swaps"], [["swap-0", "2020090010", "2040050080"], ["swap-1", "2040060080", "2020100010"]])
        self.assertEqual(out["v"]["gaps"], ["被动 2", "EX 技能"])
        self.assertEqual(out["v"]["score"], 96.8)
        self.assertEqual([c[0] for c in out["cands"]], ["main", "swap-0", "swap-1"])
        self.assertEqual(out["lines"]["2040050080"], "同组加成")
        self.assertEqual(out["lines"]["2040250050"], "Vo 上限")

    def test_goal_halo_team_and_estimates(self):
        out = run_js(SETUP + """
const team = { p_card: demo.proposal.p_card, s_cards: ["2040010010", "2040020010", "2040030010", "2040040010"], guest: "2040910020" };
const file = { ...demo, requested_goal: "fans", estimated_cards: [demo.proposal.guest], halo: { proposal: team, card_tags: { "2040910020": ["最佳建议"] } } };
const c = P.cleanProposal(file);
P.recordProposalBasis?.(c, "");
// 主属性「自动」: a v2 file that searched only the P card's specialty (before 2026-12-25) is out of date
const fresh = (compared) => P.cleanProposal({ ...demo, engine: "team_v2", compared_primaries: compared });
const autoStale = [undefined, ["Vo"], ["Vo", "Da", "Vi"]].map((x) => P.autoProposalStale({ ...fresh(x), ownedCounts: null }, "auto", { p: [], s: [], details: {} }, demo.requested_p_card));
const stale = (goal) => P.autoProposalStale({ ...c, requestedP: "", requestedAuto: true }, "auto", { p: [], s: [], details: {} }, "", goal);
console.log(JSON.stringify({ goal: c.requestedGoal, old: P.cleanProposal(demo).requestedGoal, noHalo: P.cleanProposal(demo).halo === undefined,
  none: P.cleanProposal({ ...file, halo: null }).halo, halo: c.halo, estimated: [...c.v2.estimated], stale: stale("true_end"), autoStale }));
""")
        self.assertEqual((out["goal"], out["old"], out["noHalo"], out["none"]), ("fans", "true_end", True, None))
        self.assertEqual(out["halo"]["proposal"]["guest"], "2040910020")
        self.assertEqual(out["halo"]["cardTags"], {"2040910020": ["最佳建议"]})
        self.assertEqual(len(out["estimated"]), 1)
        self.assertTrue(out["stale"])
        self.assertEqual(out["autoStale"], [True, True, False])

    def test_invalid_swaps_are_dropped(self):
        out = run_js(SETUP + """
const bad = { ...demo, alternatives: [{ swap: { out: ["2099990010"], in: ["2020040010"] }, text_zh: "x" },
  { swap: { out: ["2040060080"], in: ["2040040090"] }, text_zh: "x" }, { swap: { out: [], in: [] } }] };
console.log(JSON.stringify(P.cleanProposal(bad).v2.swaps.length));
""")
        self.assertEqual(out, 0)

    def test_view_labels_and_sections(self):
        out = run_js(SETUP + """
const { useGameAssets } = await import('./ui/components/game-assets.js');
useGameAssets({
  cards: [
    { id: "2040060080", src: "game-assets/cards/2040060080.png", idol: "白瀬咲耶", title: "x", rarity: "SSR" },
    { id: "2020090010", src: "game-assets/cards/2020090010.png", idol: "黛冬優子", title: "y", rarity: "SSR" },
  ],
});
const c = P.cleanProposal(demo);
const top = P.proposalCandidates(c)[0];
const el = V.v2Block({ proposal: c, top, owned: { details: { "2020090010": { level: 80, limit_break: 4 } } }, focusKey: 'f', disabled: false, onUse() {}, onBack() {}, rerender() {} });
const text = el.textContent;
const withRealRisk = P.cleanProposal({ ...demo, risk: { kind: 'hand', metric: 'no_main_card_probability', value: 0.07, text_zh: 'x' } });
const elRisk = V.v2Block({ proposal: withRealRisk, top: P.proposalCandidates(withRealRisk)[0], owned: { details: {} }, focusKey: 'f', disabled: false, onUse() {}, onBack() {}, rerender() {} });
const find = (n, cls, out = []) => { if ((n.attributes?.class || '').split(/\\s+/).includes(cls)) out.push(n); (n.childNodes || []).forEach((k) => find(k, cls, out)); return out; };
const formats = {
  sp_early: V.formatReason({ kind: 'card', cards: ['2040060080'], metric: 'sp_early', delta: 140 }, 'Vo'),
  skill: V.formatReason({ kind: 'card', cards: ['2040060080'], metric: 'skill', delta: 1, week: 22, skill: 'にゃん' }, 'Vo'),
  hand_early: V.formatReason({ kind: 'card', cards: ['2040060080'], metric: 'hand_early', delta: 0.042 }, 'Vo'),
  passive: V.formatReason({ kind: 'card', cards: ['2040060080'], metric: 'passive', delta: 0.12 }, 'Da'),
  cap: V.formatReason({ kind: 'card', cards: ['2040060080'], metric: 'cap', delta: 50 }, 'Vi'),
  synergy_unlock: V.formatReason({ kind: 'synergy', synergy: 'joint_unlock', cards: ['2040040090', '2050070010'], skill: '特化' }, 'Vo'),
  synergy_unit: V.formatReason({ kind: 'synergy', synergy: 'same_unit', cards: ['2040040090', '2050070010'] }, 'Vo'),
};
console.log(JSON.stringify({ text, riskText: elRisk.textContent, reasonCount: find(el, 'v2-reason').length,
  kindCount: find(el, 'v2-kind').length,
  altFrames: find(el, 'v2-alt-card-frame').length,
  altImgs: find(el, 'v2-alt-card-img').filter((n) => n.tagName === 'IMG').map((n) => n.getAttribute('src')),
  altTags: find(el, 'v2-alts').flatMap((a) => find(a, 'v2-tag')).map((n) => n.textContent),
  reasonVals: find(el, 'is-gain').map((n) => n.textContent),
  formats,
  rows: c.v2.reasons.map((r) => [r.name, r.items.join(' · ')]).slice(0, 1), risk: V.riskText(c.v2.risk),
  tags: c.v2.swaps.map((x) => x.items), delta: c.v2.swaps[0].scoreDelta }));
useGameAssets(null);
""")
        for word in ["同组 +97", "备选", "应用", "Guest", "出战", "可替换"]:
            self.assertIn(word, out["text"])
        for word in ["推荐理由", "未计算", "风险", "效果未计算", "使用这队", "换一张", "限时推荐", "快速结果", "同团精通", "同团加成", "手牌输出", "未解析", "得分"]:
            self.assertNotIn(word, out["text"])
        self.assertEqual(out["reasonCount"], 0)
        self.assertEqual(out["kindCount"], 0)
        self.assertGreaterEqual(out["altFrames"], 4)
        self.assertEqual(out["altImgs"], ["game-assets/cards/2040060080.png", "game-assets/cards/2020090010.png"])
        self.assertEqual(out["altTags"], ["同组联动 -72", "前期试镜打分 -3.9%"])
        # UI conciseness round 2: gain tags sit directly under each card slot, full sentence moves to the tooltip
        self.assertIn("同组 +97", out["reasonVals"])
        expected = {
            "sp_early": ("+140 SP", "前期多提供约 140 SP"),
            "skill": ("可学「にゃん」", "可学主力手牌「にゃん」（前期可点出）"),
            "hand_early": ("前期打分 +4.2%", "前期试镜手牌打分预计高 4.2%"),
            "passive": ("决赛被动 +12%", "决赛 Da 被动加成预计高 12%"),
            "cap": ("上限 +50", "Vi 上限高 50"),
            "synergy_unlock": ("解锁「特化」", "两人同队 SP 足够，可额外解锁「特化」"),
            "synergy_unit": ("同组联动", "同组合出战，共同触发额外属性/SP 联动"),
        }
        for metric, (tag, sentence) in expected.items():
            self.assertEqual(out["formats"][metric]["text"], tag, metric)
            self.assertTrue(out["formats"][metric]["tip"].startswith(sentence), metric)
            self.assertLessEqual(len(tag), 12, metric)
        for fmt in out["formats"].values():   # no filler clauses on the row
            self.assertNotRegex(fmt["text"], "更早|更稳|不易|，")
        self.assertIn("风险", out["riskText"])
        self.assertIn("起手无 Vo 手牌 7%", out["riskText"])
        self.assertEqual(out["rows"][0], ["月岡恋鐘", "同组加成 +97 · 可学 にゃんにゃんにゃ～ん♡＋ · 22 周前学会"])
        self.assertEqual(out["risk"], "21 项效果未计算")
        self.assertEqual(out["tags"][1], ["试镜打分 −3.9% · 22 周前"])
        self.assertEqual(out["tags"][0], ["同组加成 −72"])
        self.assertEqual(out["delta"], -4.33)
        self.assertNotIn("第 22 周前", out["text"])

    def test_metric_labels_have_tooltips(self):
        out = run_js(SETUP + """
const keys = Object.keys(V.METRIC_LABELS);
const bad = keys.filter((k) => { const m = V.metricLabel(k, "Vo"); return !m.label || (m.label.length > 8 && k !== "no_main_card_probability") || !m.tip || m.label.includes("{") || m.tip.includes("{"); });
console.log(JSON.stringify({ bad, cap: V.metricLabel("cap", "Da"), unit: V.metricLabel("unit"), none: V.metricLabel("nope"),
  risk: V.riskParts({ metric: "unknown_effects", value: 21, text: "x" }), open: V.riskParts({ metric: "no_main_card_probability", value: 0.07, text: "x" }, "Vo") }));
""")
        self.assertEqual(out["bad"], [])
        self.assertEqual(out["cap"], {"label": "Da 上限", "tip": "Da 属性上限，越高后期越能涨"})
        self.assertEqual(out["unit"], {"label": "同组加成", "tip": "与同组合偶像同房时多得 SP/属性"})
        self.assertIsNone(out["none"])
        self.assertEqual(out["risk"], {"text": "21 项效果未计算", "tip": "这些卡面效果暂不支持，按无效果估算，实际可能更强"})
        self.assertEqual(out["open"]["text"], "起手无 Vo 手牌 7%")

    def test_view_tooltips_and_no_truncation_tag(self):
        out = run_js(SETUP + """
const c = P.cleanProposal(demo);
const top = P.proposalCandidates(c)[0];
const el = V.v2Block({ proposal: c, top, owned: { details: {} }, focusKey: 'f', disabled: false, onUse() {}, onBack() {}, rerender() {} });
const all = (n, out = []) => { out.push(n); (n.childNodes || []).forEach((k) => all(k, out)); return out; };
const nodes = all(el);
const title = (cls) => nodes.filter((n) => (n.getAttribute?.("class") || "").includes(cls)).map((n) => n.getAttribute("title"));
console.log(JSON.stringify({ trunc: title("v2-truncated"), repl: title("v2-replaceable"), delta: title("v2-delta"), text: el.textContent }));
""")
        self.assertEqual(out["trunc"], [])
        self.assertEqual(out["repl"], ["换成同类卡差别很小"])
        self.assertTrue(out["delta"] and all("相对评分，越高越好" in t for t in out["delta"]))
        self.assertIn("评分 -4.3", out["text"])

    def test_lock_exclude_marks_and_recalc(self):
        out = run_js(SETUP + """
const c = P.cleanProposal(demo);
const top = P.proposalCandidates(c)[0];
const calls = [];
const build = (canRecalc) => V.v2Block({ proposal: c, top, owned: { details: {} }, focusKey: 'f', disabled: false, canRecalc,
  onUse() {}, onBack() {}, onRecalc: (x) => calls.push(x), onReplace() {}, rerender() {} });
const find = (n, pred, out = []) => { if (pred(n)) out.push(n); (n.childNodes || []).forEach((k) => find(k, pred, out)); return out; };
const btn = (el, label) => find(el, (n) => n.tagName === "BUTTON" && (n.getAttribute("aria-label") || n.textContent) === label);
V.resetTeamConstraints();
V.mark("lock", "2040040090"); V.mark("exclude", "2040060080");
const swapped = V.replaceCard("2040060080", "2020090010");
const el = build(true);
btn(el, "重新推荐")[0].listeners.click[0]();
const off = btn(build(false), "重新推荐")[0];
const hadClear = btn(el, "清除标记").length;
V.resetTeamConstraints();
console.log(JSON.stringify({ swapped, calls, offDisabled: "disabled" in off.attributes, offTip: off.getAttribute("title"),
  hadClear, after: btn(build(true), "重新推荐").length, count: V.markCount() }));
""")
        self.assertEqual(out["swapped"], {"lock": ["2040040090", "2020090010"], "exclude": ["2040060080"]})
        self.assertEqual(out["calls"], [out["swapped"]])
        self.assertEqual(out["offTip"], "需要新版宿主")
        self.assertTrue(out["offDisabled"])
        self.assertEqual(out["hadClear"], 1)
        self.assertEqual(out["after"], 0)
        self.assertEqual(out["count"], 0)

    def test_refine_status(self):
        out = run_js(SETUP + """
const c = P.cleanProposal({ ...demo, search: { optimal: false } });
const top = P.proposalCandidates(c)[0];
const show = (cp, refine) => V.v2Block({ proposal: cp, top, owned: { details: {} }, focusKey: 'f', disabled: false, refine, onUse() {}, onBack() {}, rerender() {} }).textContent;
const done = P.cleanProposal({ ...demo, search: { optimal: true } });
console.log(JSON.stringify({ optimal: [c.v2.optimal, done.v2.optimal, P.cleanProposal(demo).v2.optimal],
  running: V.refineInfo(false, { state: "running" }), failed: V.refineInfo(false, { state: "timeout" }), exact: V.refineInfo(true, { state: "done" }),
  idle: V.refineInfo(false, { state: "idle" }),
  t1: show(c, { state: "running" }), t2: show(c, { state: "failed" }), t3: show(done, { state: "done" }) }));
""")
        self.assertEqual(out["optimal"], [False, True, None])
        self.assertEqual(out["running"]["text"], "核查中")
        self.assertEqual(out["failed"]["text"], "核查未完成")
        self.assertIsNone(out["idle"])
        self.assertIsNone(out["exact"])
        self.assertIn("核查中", out["t1"])
        self.assertIn("核查未完成", out["t2"])
        self.assertNotIn("核查", out["t3"])

    def test_resource_pool_tracks_the_current_box(self):
        out = run_js(SETUP + """
globalThis.HTMLElement ??= class {};
globalThis.customElements ??= { get() {}, define() {} };
const R = await import('./ui/components/resource-panel.js');
const a = '2040110060', g = '2030070020', x = '2040910020';
const own = {p: [], s: [a, g], details: {[a]: {level: 70}}};
const cache = {state: 'done', owned_fingerprint: P.ownedFingerprint(own), shortlist: {Da: {active: [a, a, x], guest: [g]}}};
const hv = R.holdingsView({ host: { team_propose: { cache } }, prefs: { owned_cards: own } }, null, {});
const folds = []; (function walk(n) { if (n?.dataset?.fold) folds.push(n.dataset.fold); (n?.childNodes || []).forEach(walk); })(hv);
const every = (n, ok, out = []) => { if (ok(n)) out.push(n); (n.childNodes || []).forEach((c) => every(c, ok, out)); return out; };
const P2 = (n, cls) => every(n, (x) => String(x.className || x.getAttribute?.('class') || '').split(' ').includes(cls)).map((x) => x.textContent);
const fold = every(hv, (n) => n?.dataset?.fold === 'res-team-pool')[0]; fold.open = true; (fold.listeners?.toggle || []).forEach((f) => f());
const parts = every(hv, (n) => n?.dataset?.pool);
const ids = (n) => every(n, (x) => x?.dataset?.card).map((x) => x.dataset.card);
console.log(JSON.stringify({ pool: [R.recommendationPool(cache, own),
  R.recommendationPool(cache, {...own, details: {[a]: {level: 80}}}), R.recommendationPool({...cache, state: 'running'}, own)],
  folds, sum: P2(hv, 'fold-summary'), parts: parts.map((n) => [n.getAttribute('aria-label'), P2(n, 'push')[0], ids(n)]),
  twice: R.poolCount([{ active: ['x'], guest: ['y'] }, { active: ['x', 'z'], guest: [] }], 'active') }));
""")
        # 出战 and Guest are separate parts, each with its own count
        self.assertEqual(out["parts"], [["出战", "1 张", ["2040110060"]], ["Guest", "1 张", ["2030070020"]]])
        self.assertIn("出战 1 · Guest 1", out["sum"])
        self.assertEqual(out["twice"], 2)
        self.assertEqual(out["pool"], [[{"color": "Da", "active": ["2040110060"], "guest": ["2030070020"]}], [], []])
        self.assertEqual(out["folds"], ["res-team-pool"])

    def test_version_1_proposal_has_no_v2(self):
        out = run_js(SETUP + """
const v1 = { ...demo, version: 1 };
delete v1.reasons_v2; delete v1.risk; delete v1.alternatives;
const c = P.cleanProposal(v1);
console.log(JSON.stringify({ v2: c.v2, cands: P.proposalCandidates(c).length, ok: Boolean(c.proposal) }));
""")
        self.assertEqual(out, {"v2": None, "cands": 1, "ok": True})


if __name__ == "__main__":
    unittest.main()
