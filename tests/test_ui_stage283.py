"""v0.2 「Produce → 283 Stage」: read-only view, corrections, host watch worker and highlight boxes.

The panel view renders from status.update.stage283 (offline DOM stand-in); the protocol, router, host wiring, the
event-driven wake-ups and the fixed worker command are checked statically. Nothing here starts the worker or touches
the game.
"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "ui"
HOST = ROOT / "browser_host"

PRELUDE = (
    "import './tests/fixtures/ui/fake_dom.mjs';"
    "globalThis.HTMLElement ??= class {}; globalThis.customElements ??= { define() {}, get() {} };"
    "import { readFileSync } from 'node:fs';"
    "const V = await import('./ui/components/stage283-view.js');"
    "const Page = await import('./ui/components/stage283-page.js');"
    "const demo = JSON.parse(readFileSync('ui/fixtures/demo-state.json', 'utf8'));"
    "const all = (n, cls) => { const out = []; const walk = (x) => { for (const c of x.childNodes || []) {"
    " if ((c.attributes?.class || '').split(/\\s+/).includes(cls)) out.push(c); walk(c); } }; walk(n); return out; };"
    "const key = (n, k) => n?.dataset?.focusKey === k ? n : (n?.childNodes || []).reduce((a, c) => a || key(c, k), null);"
    "const data = JSON.parse(process.argv[1] || 'null');"
)


def code(text: str) -> str:
    return re.sub(r"//[^\n]*", "", text)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class Stage283ViewTests(unittest.TestCase):
    def run_node(self, body, data=None):
        result = subprocess.run(["node", "--input-type=module", "-e", PRELUDE + body, json.dumps(data)],
                                cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_card_holds_insights_score_and_hand_in_order(self):
        out = self.run_node("""
const calls = [];
const view = Page.stage283View({ host: demo.host }, { stage283Overlay: (on) => calls.push(['overlay', on]), closeS283: () => calls.push(['close']) });
key(view, 's283-overlay').listeners.click[0]();
key(view, 's283-close').listeners.click[0]();
const card = all(view, 'stage-card');
const inputs = []; const walk = (x) => { for (const c of x.childNodes || []) { if (c.tagName === 'INPUT' || c.tagName === 'TEXTAREA') inputs.push(c); walk(c); } }; walk(view);
console.log(JSON.stringify({ cards: card.length, parts: card[0].childNodes.map((c) => c.attributes.class),
  text: view.textContent, nums: all(view, 'stage-nums')[0].childNodes.map((f) => f.textContent), score: all(view, 'stage-score')[0].textContent,
  picked: all(view, 'is-pick').map((c) => c.textContent), rest: all(view, 'is-rest').map((c) => c.textContent), off: all(all(view, 'hand')[0], 'is-off').length,
  title: all(all(view, 'hand')[0], 'pcard')[2].getAttribute('title'), rankClass: all(all(view, 'hand')[0], 'pcard')[0].attributes.class,
  alts: all(view, 'alt').map((a) => a.textContent), names: all(view, 'perk-name').map((t) => t.textContent),
  effects: all(view, 'perk-fx').map((t) => t.textContent), head: all(view, 'part-head')[0].textContent, gain: all(all(view, 'stage-perks')[0].childNodes[1], 'perk-gain').length,
  medals: all(all(view, 'stage-perks')[0].childNodes[1], 'medal').map((x) => x.attributes.class),
  fix: all(view, 'stage-fix').length, overlay: key(view, 's283-overlay').getAttribute('aria-checked'), calls, inputs: inputs.length, resume: key(view, 's283-resume') }));
""")
        # one card: 心得 on top, then the score, then the hand with the advised play
        self.assertEqual((out["cards"], out["parts"]), (1, ["stage-perks", "stage-goal", "stage-hand"]))
        self.assertEqual(out["nums"], ["4确定", "2换牌", "500精神", "可用Zone", "×2评委 Vo"])
        self.assertEqual(out["score"], "132+528距大成功 868")
        self.assertEqual((out["picked"], out["rest"], out["off"]), (["10", "10技", "10", "A"], ["4", "A"], 1))
        self.assertEqual(out["title"], "ソール 10")
        self.assertIn("p-S", out["rankClass"])
        for word in ("第1季 第3周", "课程 · TURN 2/5", "识别中", "三条", "成功 600", "大成功 1,000"):
            self.assertIn(word, out["text"])
        self.assertEqual(out["alts"], ["三条+402", "高牌+40"])
        self.assertEqual(out["names"], ["感性萌芽", "日常训练", "合成示例心得", "未识别"])
        self.assertEqual(out["effects"], ["感性 +4", "技巧 +30结束时经验 +100", "—", ""])
        self.assertIn("4/5", out["head"])
        self.assertIn("空位 1", out["head"])
        self.assertEqual(out["medals"], ["medal r1", "medal r1", "medal r0", "medal r0"])   # rarity: 1-3 small stars
        self.assertEqual((out["gain"], out["fix"], out["inputs"], out["overlay"]), (0, 0, 0, "false"))
        self.assertEqual(out["calls"], [["overlay", True], ["close"]])
        self.assertIsNone(out["resume"])

    def test_due_support_skill_is_shown_before_the_play(self):
        out = self.run_node("""
const L = await import('./ui/components/live-panel.js');

const fire = { action: 'fire', slot: 4, position: 'N', tag: 'メンタル', amount: 50, timing: '発動時' };
const show = (skill) => { const st = { ...demo.host.stage283, advice: { ...demo.host.stage283.advice, skill } };
  return all(Page.stage283View({ host: { stage283: st } }, {}), 'tag').map((x) => x.textContent).filter((t) => t.includes('技能')); };
const live = L.cleanLive({ version: 1, run_id: 'r', state: 'running', stage283: { season: 1, week: 3, insights: [], battle: { kind: 'stage', hand: [{ rank: 3, position: 'S' }],
  advice: { kind: 'play', cards: [0], role: 'pair', points: 1, skill: { ...fire, tag: '×センス', amount: 1.2 } } } } }).stage283;
console.log(JSON.stringify({ fire: show(fire), look: show({ action: 'look', slot: 1 }), none: show(null), live: Page.fromLive(live, demo.host, () => '').skill,
  bad: [{ ...fire, slot: 9 }, { ...fire, tag: 'x' }, 'x'].map(V.skillAdvice) }));
""")
        self.assertEqual((out["fire"], out["look"], out["none"]), (["S4 技能 精神 +50"], ["S1 技能已充满"], []))
        self.assertEqual((out["live"], out["bad"]), ({"slot": 4, "text": "感性 ×1.2"}, [None, None, None]))

    def test_support_skills_have_no_switch(self):
        # Always used in 托管模式, always counted by the recommendation.
        out = self.run_node("""
const A = await import('./ui/components/stage283-auto.js');
const log = [], v = A.stage283AutoView({ prefs: { stage283_auto: { team: 'unit', skills: true } }, host: {} }, { setPref: (k, p) => log.push(p) });
key(v, 's283a-runs-2').listeners.click[0]();
console.log(JSON.stringify({ text: v.textContent.includes('支援技能'), saved: 'skills' in log[0] }));
""")
        self.assertEqual(out, {"text": False, "saved": False})

    def test_insight_effects_and_gain(self):
        out = self.run_node("""
const terms = { technique: 88, sense: 6, zone: 1 };
const st = { ...demo.host.stage283, advice: { ...demo.host.stage283.advice, terms, gains: { 'センスの芽生え': 352, '日課のトレーニング': 0, bad: 'x' }, unmodelled: ['合成示例心得'] } };
const d = Page.fromHost({ stage283: st });
const view = Page.stage283View({ host: { stage283: st } }, {});
console.log(JSON.stringify({ fx: data.map(Page.insightEffects), terms: d.terms, gains: d.gains,
  gain: d.insights.map((x) => Page.insightGain(x, d)), none: Page.insightGain(d.insights[0], { ...d, gains: null }),
  shown: all(all(view, 'stage-perks')[0].childNodes[1], 'perk-gain').map((x) => x.textContent), tally: all(view, 'tally')[0].textContent, skip: all(view, 'stage-skip').length }));
""", ["技巧+30 · 结束时经验+100", "含葫芦时 感性×1.8", "每张计分字母牌 再发动+1", "获得时随机强化一张牌", "", None, "每张计分4/A/2 感性+4 · 每张计分4/A/2 技巧+12"])
        self.assertEqual(out["fx"], [[["", "技巧 +30"], ["结束时", "经验 +100"]], [["含葫芦时", "感性 ×1.8"]],
                                     [["每张计分字母牌", "再发动 +1"]], [["", "获得时随机强化一张牌"]], [], [],
                                     [["每张计分4/A/2", "感性 +4　技巧 +12"]]])
        self.assertEqual(out["terms"], {"technique": 88, "sense": 6, "zone": 1})
        self.assertEqual(out["gains"], {"センスの芽生え": 352, "日課のトレーニング": 0})
        self.assertEqual([g["points"] for g in out["gain"]], [352, 0, 0])
        self.assertEqual([g["lit"] for g in out["gain"]], [True, False, False])
        self.assertIsNone(out["none"])
        self.assertEqual(out["shown"], ["+352", "未触发", "—"])
        self.assertEqual(out["tally"], "技巧88×感性6×Vo2=528")
        self.assertEqual(out["skip"], 0)   # What the estimate leaves out is not shown

    def test_other_play_shows_on_the_hand(self):
        out = self.run_node("""
const picks = [];
const state = { host: demo.host };
const actions = { setS283Pick: (x) => picks.push(x) };
key(Page.stage283View(state, actions), 's283-alt-0').listeners.click[0]();
const seen = Page.stage283View({ ...state, ...picks[0] }, actions);
key(seen, 's283-alt-0').listeners.click[0]();
const stale = Page.stage283View({ ...state, s283Alt: { key: 'old', at: 1 } }, actions);
console.log(JSON.stringify({ at: picks[0].s283Alt.at, back: picks[1], seen: all(seen, 'is-pick').length, stale: all(stale, 'is-pick').length }));
""")
        self.assertEqual(out, {"at": 1, "back": {"s283Alt": None}, "seen": 3, "stale": 4})

    def test_states_are_badges(self):
        out = self.run_node("""
const render = (st) => { const calls = []; const view = Page.stage283View({ host: { stage283: st } }, { stage283Watch: (on) => calls.push(on) });
  const resume = key(view, 's283-resume'); if (resume) resume.listeners.click[0]();
  return { worker: all(view, 'state')[0].textContent, title: all(view, 'state')[0].getAttribute('title'), text: view.textContent, calls,
    nums: all(view, 'stage-nums').length, hand: all(view, 'pcard').length, wait: all(view, 'stage-wait')[0]?.textContent || null,
    overlay: Boolean(key(view, 's283-overlay')), dataWorker: all(view, 'stage')[0].dataset.worker }; };
console.log(JSON.stringify(data.map(render)));
""", [
            None,
            {"supported": True, "worker": "off"},
            {"supported": True, "worker": "starting"},
            {"supported": True, "worker": "running", "in_stage283": False, "screen": "unknown"},
            {"supported": True, "worker": "failed", "error": "fatal", "fatal_reason": "models missing"},
            {"supported": True, "worker": "failed", "error": "python_env_missing"},
            {"supported": True, "worker": "off", "suspended": True},
            {"supported": True, "worker": "running", "in_stage283": True, "screen": "battle_stage",
             "battle": {"turn": None, "turn_max": 5, "confirm_left": 3, "change_left": None, "target": None,
                        "multiplier": None, "mental": None, "zone": None, "hand": [{"index": 0, "position": "S", "rank": 3}]},
             "advice": None, "missing": ["turn", "change_left"]},
            # a stale state while the worker is off is not shown
            {"supported": True, "worker": "off", "in_stage283": True, "battle": {"turn": 1}, "advice": {"cards": [0]}},
        ])
        unsupported, idle, starting, outside, fatal, no_python, stopped, partial, stale = out
        self.assertEqual((unsupported["worker"], unsupported["overlay"], unsupported["dataWorker"], unsupported["wait"][:10]),
                         ("不可用", False, "unsupported", "需要在游戏窗口中使用"))
        self.assertEqual((idle["worker"], idle["nums"], idle["hand"]), ("待机", 0, 0))
        self.assertEqual(starting["worker"], "启动中")
        self.assertEqual((outside["worker"], outside["wait"]), ("等待画面", "等待 283 Stage 画面进入后自动开始识别"))
        self.assertEqual((fatal["worker"], fatal["title"], fatal["calls"]), ("识别失败", "models missing；点击重试", [True]))
        self.assertIn("重新解压", no_python["title"])
        self.assertEqual((stopped["worker"], stopped["calls"]), ("已停止", [True]))
        self.assertIn("3确定—换牌—精神", partial["text"])
        self.assertIn("识别不全，修正", partial["text"])
        self.assertIn("舞台", partial["text"])
        self.assertEqual((stale["worker"], stale["nums"], stale["hand"]), ("待机", 0, 0))

    def test_role_keys_map_to_game_names(self):
        score = (ROOT / "agent" / "core" / "stage283_score.py").read_text(encoding="utf-8")
        block = score[score.index("ROLE_STATS = {"):score.index("ROLE_PRIORITY")]
        keys = re.findall(r'^\s+"([a-z_]+)":', block, re.M)
        out = self.run_node("console.log(JSON.stringify({ keys: Object.keys(V.ROLE), labels: data.map(V.roleLabel), raw: V.roleLabel('謎'), none: V.roleLabel(null) }));", keys)
        self.assertEqual(out["keys"], keys)   # every ROLE_PRIORITY key, in order
        self.assertEqual(dict(zip(keys, out["labels"]))["full_house"], "葫芦")
        # Chinese, the same words as the immersive translation table
        hands = (ROOT / "agent" / "core" / "immersive_stage_effects.py").read_text(encoding="utf-8")
        for label in out["labels"]:
            self.assertIn(f'"{label}"', hands)
        self.assertEqual((out["raw"], out["none"]), ("謎", None))

    def test_corrections_send_override_commands_and_show_pending(self):
        out = self.run_node("""
const sent = []; const picks = [];
const actions = { stage283Override: (c, p) => sent.push([c, p]), setS283Pick: (x) => picks.push(x) };
const host = (st) => ({ stage283: { ...demo.host.stage283, ...st } });
const show = (st, extra = {}) => Page.stage283View({ host: host(st), ...extra }, actions);
let view = show({});
key(view, 's283-insight-日課のトレーニング').listeners.click[0]();   // tap a 心得: its row opens
key(view, 's283-slot-0').listeners.click[0]();                     // tap 未识别: the pick list
key(view, 's283-hand-2').listeners.click[0]();                     // tap a card: its marks
view = show({}, { s283Insight: '日課のトレーニング' });
const detail = all(view, 'perk-more')[0].textContent;
const moveWhileUnread = Boolean(key(view, 's283-insight-up'));
key(view, 's283-insight-remove').listeners.click[0]();
view = show({}, { s283Insight: '+0' });
const choices = all(all(view, 'is-pool')[0], 'perk');
const firstName = choices[0].getAttribute('title').split(String.fromCharCode(10))[0];
choices[0].listeners.click[0]();
const full = { ...demo.host.stage283.session, insight_count: 3 };
view = show({ session: full }, { s283Insight: '日課のトレーニング' });
key(view, 's283-insight-up').listeners.click[0]();     // 试排: the panel only, no command
key(view, 's283-insight-down').listeners.click[0]();
const tried = picks.slice(-2).map((p) => p.s283Order.names);
view = show({ session: full }, picks.at(-1));
key(view, 's283-order-record').listeners.click[0]();   // the tried order is what the game shows
view = show({}, { s283Fix: true, s283Card: 2 });
for (const k of ['exact', 'none', 'auto']) key(view, `s283-rule-${k}`).listeners.click[0]();
key(view, 's283-mark-w').listeners.click[0]();
key(view, 's283-mark-+t-up').listeners.click[0]();
key(view, 's283-mark-+s-up').listeners.click[0]();
key(view, 's283-mark-d-up').listeners.click[0]();
const inputs = []; const walk = (x) => { for (const c of x.childNodes || []) { if (['INPUT', 'TEXTAREA', 'SELECT'].includes(c.tagName)) inputs.push(c); walk(c); } }; walk(view);
const saved = { version: 1, rev: 4, insights: ['センスの芽生え', '新心得'], stage_rules: { confirm_max: null, confirm_exact: 5 },
  cards: [{ index: 2, position: 'O', rank: 10, marks: ['+t20', 'r'] }, { index: 3, position: 'S', rank: 9, marks: ['w'] }] };
const pend = show({ overrides: saved, override_rev: 3 }, { s283Fix: true, s283Card: 2 });
const done = show({ overrides: saved, override_rev: 4 }, { s283Fix: true, s283Card: 2 });
const steps = all(done, 'step').map((s) => s.textContent);
key(done, 's283-rule-n-down').listeners.click[0]();
key(done, 's283-mark-+t-down').listeners.click[0]();
key(done, 's283-mark-reset').listeners.click[0]();
key(done, 's283-fix-clear').listeners.click[0]();
key(done, 's283-fix-done').listeners.click[0]();
const partial = show({ advice: null, missing: ['change_left'] });
key(partial, 's283-partial').listeners.click[0]();
const off = Page.stage283View({ host: host({ overrides: saved, override_rev: 3, worker: 'off' }) }, actions);
console.log(JSON.stringify({ sent, tried, picks: picks.filter((p) => !('s283Order' in p)), steps, detail, moveWhileUnread, choices: choices.length, firstName, inputs: inputs.length,
  fix: all(done, 'stage-fix')[0].textContent, pending: /待生效/.test(pend.textContent), done: /待生效/.test(done.textContent), offPending: /待生效/.test(off.textContent),
  insights: all(done, 'perk-name').map((x) => x.textContent), marked: all(done, 'is-fixed').length,
  ruleSelected: all(all(done, 'uses')[0], 'is-selected').map((b) => b.textContent),
  labels: ['+t20', '+s1.5', 'd13', 'd', 'x', '+t'].map(V.markLabel),
  valid: ['+t20', '+s1.5', 'd13', '+t', 'd', '+t1000', 'd14', '+s1.25', 'q'].map((m) => V.MARK_RE.test(m)) }));
""")
        sent = out["sent"]
        card2 = {"index": 2, "position": "O", "rank": 10}
        self.assertEqual(sent, [
            ["stage283.override.insight", {"action": "remove", "name": "日課のトレーニング"}],
            ["stage283.override.insight", {"action": "add", "name": out["firstName"]}],   # picked, not typed
            ["stage283.override.insight_order", {"names": ["センスの芽生え", "合成示例心得", "日課のトレーニング"]}],
            ["stage283.override.stage_rules", {"confirm_max": None, "confirm_exact": 5}],
            ["stage283.override.stage_rules", {"confirm_max": None, "confirm_exact": None}],
            ["stage283.override.stage_rules", {}],
            # the card's observed marks (bare +t) start the list; every edit sends the whole list with position + rank
            ["stage283.override.card_mark", {**card2, "marks": ["+t", "w"]}],
            ["stage283.override.card_mark", {**card2, "marks": ["+t10"]}],
            ["stage283.override.card_mark", {**card2, "marks": ["+t", "+s0.5"]}],
            ["stage283.override.card_mark", {**card2, "marks": ["+t", "d1"]}],
            ["stage283.override.stage_rules", {"confirm_max": None, "confirm_exact": 4}],
            ["stage283.override.card_mark", {**card2, "marks": ["r", "+t10"]}],
            ["stage283.override.card_mark", {**card2, "marks": None}],
            ["stage283.override.clear", {}],
        ])
        self.assertEqual(out["picks"][:3], [{"s283Insight": "日課のトレーニング"}, {"s283Insight": "+0"},
                                            {"s283Fix": True, "s283Card": 2}])
        self.assertIn({"s283Fix": False, "s283Card": None}, out["picks"])   # 完成 closes the panel
        self.assertEqual(out["picks"][-1], {"s283Fix": True, "s283Card": None})   # 识别不全 opens it
        self.assertEqual(out["detail"], "技巧日課のトレーニング")
        self.assertFalse(out["moveWhileUnread"])   # the order is only sent for a complete list
        self.assertEqual(out["inputs"], 0)   # taps and steppers only
        self.assertIn("第 3 张ソール 10", out["fix"])
        self.assertEqual(out["choices"], 6)   # fixture catalogue minus held
        self.assertEqual(out["steps"], ["技巧−+20+", "感性−0+", "双牌−—+", "张数−5+"])
        self.assertEqual((out["pending"], out["done"], out["offPending"]), (True, False, False))
        self.assertEqual(out["insights"], ["感性萌芽", "新心得"])   # the host's full list replaces the reading
        # card 3 is S9 in the correction but N10 sits in that slot now: not marked (bound to position + rank)
        self.assertEqual((out["marked"], out["ruleSelected"]), (1, ["指定"]))
        self.assertEqual(out["labels"], ["技巧+20", "感性+1.5", "双牌 K", "双牌", "不可选", "技巧+"])
        self.assertEqual(out["valid"], [True, True, True, True, True, False, False, False, False])

    def test_strategy_selects_send_goal_and_style(self):
        out = self.run_node("""
const sent = [];
const actions = { stage283Strategy: (g, s, r) => sent.push([g, s, r]) };
const show = (st, extra = {}) => Page.stage283View({ host: { stage283: { ...demo.host.stage283, ...st } }, ...extra }, actions);
const view = show({ strategy: { goal: 'success', style: 'bold' } });
const box = (k, v) => { const el = key(view, `s283-${k}`); el.value = v; el.listeners.change[0](); };
box('goal', 'great'); box('style', 'safe'); box('role_target', 'flush');
console.log(JSON.stringify({ sent, on: all(view, 'select').map((s) => s.childNodes.find((o) => 'selected' in o.attributes)?.textContent),
  fallback: V.strategyOf({ goal: 'x' }), editing: all(show({}, { s283Fix: true, s283Card: 2 }), 'plan').length,
  outside: all(show({ in_stage283: false }), 'plan').length }));
""")
        self.assertEqual(out["sent"], [["great", "bold", "auto"], ["success", "safe", "auto"], ["success", "bold", "flush"]])
        self.assertEqual(out["on"], ["自动", "成功", "积极"])
        self.assertEqual(out["fallback"], {"goal": "great", "style": "balanced", "role_target": "auto"})
        self.assertEqual((out["editing"], out["outside"]), (0, 0))

    def test_later_judges_show_under_the_stats(self):
        out = self.run_node("""
const st = demo.host.stage283;
const outlook = [{ turn: 3, attr: 'Vo', value: 2, known: true }, { turn: 4, attr: null, value: 4.0, known: false },
  { turn: 5, attr: 'Vi', value: 6, known: true }];
const view = Page.stage283View({ host: { stage283: { ...st, advice: { ...st.advice, outlook } } } }, {});
const plain = Page.stage283View({ host: { stage283: st } }, {});
console.log(JSON.stringify({ judges: all(view, 'judge').map((j) => [j.attributes.class, j.textContent]), none: all(plain, 'judges').length }));
""")
        self.assertEqual(out["judges"], [["judge is-now", "T3Vo×2"], ["judge", "T4≈×4"], ["judge", "T5Vi×6"]])
        self.assertEqual(out["none"], 0)

    def test_overrides_model_follows_worker_schema(self):
        out = self.run_node("""
const o = V.overridesModel({ version: 1, rev: 2, insights: ['C', 'A'], stage_rules: { confirm_max: null },
  cards: [{ index: 1, position: 'L', rank: 4, marks: ['+t20', 'bogus'] }, { index: 2, position: 'Q', rank: 1, marks: [] }] });
console.log(JSON.stringify({ o, shown: V.applyInsights(['A', 'B'], o), observed: V.applyInsights(['A', 'B'], V.overridesModel(null)),
  bound: Boolean(V.cardOverride({ index: 1, position: 'L', rank: 4 }, o)), moved: Boolean(V.cardOverride({ index: 1, position: 'L', rank: 5 }, o)),
  empty: V.overridesModel(null) }));
""")
        self.assertEqual(out["o"]["rules"], {"confirm_max": None})
        self.assertEqual(out["o"]["cards"], [{"index": 1, "position": "L", "rank": 4, "marks": ["+t20"]}])
        self.assertEqual(out["o"]["count"], 3)
        self.assertEqual((out["shown"], out["observed"]), (["C", "A"], ["A", "B"]))
        self.assertEqual((out["bound"], out["moved"]), (True, False))
        self.assertEqual((out["empty"]["rev"], out["empty"]["count"], out["empty"]["insights"]), (0, 0, None))

    def test_takeover_tab_opens_once_and_returns(self):
        out = self.run_node("""
const run = (state, st) => V.s283Takeover(state, V.stage283Model({ stage283: { supported: true, ...st } }));
const running = { worker: 'running', in_stage283: true };
console.log(JSON.stringify({
  enter: run({ activeTab: 'knowhow' }, running),
  stay: run({ activeTab: 'knowhow', s283Active: true, s283Seen: true }, running),
  popup: run({ activeTab: 's283', s283Active: true, s283Seen: true }, { worker: 'running', in_stage283: null }),
  outside: run({ activeTab: 'home', s283Active: false }, { worker: 'running', in_stage283: false }),
  leave: run({ activeTab: 's283', s283Active: true, s283Seen: true, s283Return: 'knowhow' }, { worker: 'off' }),
  leaveElsewhere: run({ activeTab: 'tasks', s283Active: true, s283Seen: true, s283Return: 'knowhow' }, { worker: 'off' }),
  overRun: run({ activeTab: 'live', liveTab: true, run: { active: true } }, running),
  closedStays: run({ activeTab: 'home', s283Seen: true, s283Closed: true }, running),
  closedNewVisit: run({ activeTab: 'home', s283Closed: true }, running),
  close: V.s283Close({ activeTab: 's283', s283Active: true, s283Return: 'tasks', s283Fix: true }),
  closeElsewhere: V.s283Close({ activeTab: 'home', s283Active: true }),
}));
""")
        self.assertEqual(out["enter"], {"s283Seen": True, "s283Active": True, "activeTab": "s283", "s283Return": "knowhow"})
        self.assertIsNone(out["stay"])
        self.assertIsNone(out["popup"])      # an undecided frame keeps the tab
        self.assertIsNone(out["outside"])
        self.assertEqual(out["leave"], {"s283Seen": False, "s283Active": False, "s283Closed": False, "activeTab": "knowhow", "s283Return": None})
        self.assertEqual(out["leaveElsewhere"], {"s283Seen": False, "s283Active": False, "s283Closed": False, "s283Return": None})
        self.assertEqual(out["overRun"], {"s283Seen": True, "s283Active": True})   # a live Maa run keeps its view
        self.assertIsNone(out["closedStays"])                    # × hides it for the rest of this visit
        self.assertEqual(out["closedNewVisit"], {"s283Seen": True})
        self.assertEqual(out["close"]["activeTab"], "tasks")
        self.assertEqual((out["close"]["s283Active"], out["close"]["s283Closed"], out["close"]["s283Fix"]), (False, True, False))
        self.assertEqual(out["closeElsewhere"]["activeTab"], "home")   # another tab stays put

    def test_tab_wiring(self):
        app = code((UI / "app.js").read_text(encoding="utf-8"))
        header = code((UI / "components" / "header.js").read_text(encoding="utf-8"))
        self.assertIn('s283: "sc-s283-panel"', app)
        self.assertIn('const want = s.activeTab === "s283";', app)
        self.assertIn("s283Takeover(store.get(), stage283Model(host))", app)
        self.assertIn('{ key: "s283", label: "283", s283: true }', header)
        self.assertIn('state.s283Active === true', header)

    def test_learn_verdict_on_practice_page(self):
        out = self.run_node("""
const st = { ...demo.host.stage283, screen: 'jishuren', battle: null, advice: null,
  learn: { name: '重要な一歩目', zh: '关键的第一步', verdict: 'good', reason: '同花核心', short: '首张计分牌 再发动+2' } };
const view = Page.stage283View({ host: { stage283: st } }, {});
const off = Page.stage283View({ host: { stage283: { ...st, screen: 'battle_lesson' } } }, {});
console.log(JSON.stringify({ learn: all(view, 'stage-learn').map((x) => x.textContent), off: all(off, 'stage-learn').length }));
""")
        self.assertEqual(out["learn"], ["可习得心得建议习得?关键的第一步首张计分牌再发动 +2同花核心"])
        self.assertEqual(out["off"], 0)

    def test_replacement_and_unmodelled_effect_are_visible_without_team_bonus(self):
        out = self.run_node("""
const base = demo.host.stage283;
const render = (patch) => Page.stage283View({ host: { stage283: { ...base, ...patch } } }, {}).textContent;
const session = { ...base.session, unit: { main_attr: 'Vo', total_bonus: {Vo:68, Da:20, Vi:20}, mental_supports: 3, exp_supports: 1 } };
console.log(JSON.stringify([render({ screen: 'formation', session, battle: null, advice: null }),
  render({screen: 'jishuren', battle: null, advice: null, learn: {name: 'A', reason: '替换「B」', gain: 12, verdict: 'full'}}),
  render({advice: {...base.advice, unmodelled:['アンコール'], plan_total: 2000}})]));
""")
        self.assertNotIn("编队加成", out[0])   # 283 页不显示编队加成
        self.assertNotIn("+68%", out[0])
        self.assertIn("替换「B」", out[1])
        self.assertIn("持有已满", out[1])
        self.assertNotIn("未计入", out[2])
        self.assertIn("+2,000后续预计", out[2])

    def test_position_names_use_the_game_colours(self):
        out = self.run_node("""
const base = demo.host.stage283;
const session = { ...base.session, insights: ['ポジション：ステラ', 'ソロ'], insight_details: [
  { name: 'ポジション：ステラ', zh: '位置：Stella', stars: 1, kind: 'sense', short: '含Luna时 感性+4' }, { name: 'ソロ', zh: 'Solo', stars: 1, kind: 'sense', short: '感性+4' }] };
const view = Page.stage283View({ host: { stage283: { ...base, session } } }, {});
console.log(JSON.stringify([all(view, 'pos').map((x) => [x.textContent, x.attributes.class]), all(view, 'perk-name').slice(0, 2).map((x) => x.textContent)]));
""")
        self.assertEqual(out[0], [["Stella", "pos pos-S"], ["Luna", "pos pos-L"]])
        self.assertEqual(out[1], ["位置：Stella", "Solo"])
        # the solid pixels of the rank glyphs in real hands; the same in both themes
        css = (ROOT / "ui" / "styles" / "tokens.css").read_text(encoding="utf-8")
        for token, colour in (("s", "#FF54A0"), ("l", "#0E8AFF"), ("o", "#FF9000"), ("n", "#BC3EE0")):
            self.assertEqual(set(re.findall(rf"--s283-{token}: (#[0-9A-F]{{6}})", css)), {colour})

    ORDER = """
const base = demo.host.stage283;
const names = ['A', 'B', 'C'], terms = { technique: 110, sense: 4, factor: 1.5, steps: { A: [['mul', 1.5]], C: [['add', 8]] }, gain: 660 };
const session = (more) => ({ ...base.session, insights: names, insight_count: 3, insight_details: [], insight_order: { recommended: ['C', 'B', 'A'], changed: true, fixed: false }, ...more });
const st = (more = {}, order = terms) => ({ host: { stage283: { ...base, session: session(more), advice: { ...base.advice, expected: 2310, gains: { A: 330, B: 100, C: 1320 }, order } } } });
const line = (view) => all(view, 'order-line').filter((x) => !('hidden' in x.attributes)).map((x) => x.textContent);
"""

    def test_recommended_order_and_trial_score(self):
        out = self.run_node(self.ORDER + """
const picks = [], sent = [];
const actions = { setS283Pick: (x) => picks.push(x), stage283Override: (...a) => sent.push(a) };
const view = Page.stage283View(st(), actions);
key(view, 's283-order-try').listeners.click[0]();
const trial = Page.stage283View({ ...st(), ...picks[0] }, actions);
key(trial, 's283-order-reset').listeners.click[0]();
const worse = Page.stage283View({ ...st(), s283Order: { ...picks[0].s283Order, names: ['A', 'C', 'B'] } }, actions);
const stale = Page.stage283View({ ...st({ insights: ['C', 'B', 'A'], insight_order: { recommended: ['C', 'B', 'A'], changed: false, fixed: false } }), ...picks[0] }, actions);
const rows = (v) => all(v, 'perk').map((x) => x.textContent);
console.log(JSON.stringify({ rows: rows(view), line: line(view), trial: rows(trial), trialLine: line(trial), same: line(worse), stale: line(stale), staleTo: all(all(stale, 'perks')[0], 'perk-to').length, reset: picks[1], sent,
  scores: [names, ['C', 'B', 'A']].map((n) => V.orderScore(terms, n)) }));
""")
        self.assertEqual(out["scores"], [2310, 2970])                         # 110 × (4 × 1.5 + 8) × 1.5, then (4 + 8) × 1.5
        self.assertEqual(out["rows"], ["1?A→3—+330", "2?B—+100", "3?C→1—+1,320"])
        self.assertEqual(out["line"], ["推荐顺序+660试排"])
        self.assertEqual(out["trial"], ["1?C—+1,980", "2?B—+100", "3?A—+990"])  # each gain moves with the order
        self.assertEqual(out["trialLine"], ["试排2,970+660设为当前"])
        self.assertEqual(out["same"], ["试排2,310得分不变设为当前"])
        self.assertEqual((out["stale"], out["staleTo"]), ([], 0))              # the game order changed: the trial is dropped
        self.assertEqual((out["reset"], out["sent"]), ({"s283Order": None}, []))

    def test_order_without_score_fixed_order_and_bad_data(self):
        out = self.run_node(self.ORDER + """
const show = (s, extra) => Page.stage283View({ ...s, ...extra }, {});
const key0 = JSON.stringify(names), tried = { s283Order: { key: key0, names: ['B', 'A', 'C'] } };
const fixed = show(st({ insight_order: { recommended: ['C', 'B', 'A'], changed: true, fixed: true } }), tried);
const bad = [{ ...terms, technique: null }, { ...terms, steps: { A: [['pow', 2]] } }, { ...terms, steps: null }, null].map(V.orderTerms);
console.log(JSON.stringify({ plain: line(show(st({}, null))), tried: line(show(st({}, null), tried)), bad,
  fixed: [line(fixed), all(fixed, 'perk-no').length, all(all(fixed, 'perks')[0], 'perk-to').length, all(fixed, 'is-ordered').length],
  other: V.insightOrder({ recommended: ['A', 'B'], changed: true }, names), unread: all(show(st({ insight_count: 4 })), 'is-ordered').length }));
""")
        self.assertEqual((out["plain"], out["tried"]), (["推荐顺序试排"], ["试排设为当前"]))
        self.assertEqual(out["bad"], [None] * 4)
        self.assertEqual(out["fixed"], [[], 0, 0, 0])
        self.assertEqual((out["other"], out["unread"]), (None, 0))

    def test_stage_effect_line(self):
        out = self.run_node(self.ORDER + """
const text = (level, note, screen = 'battle_stage') => { const s = st({ stage_effect: { text: '原文', zh: '所有包含Stella的照片卡受到减益', level, note } }); s.host.stage283.screen = screen; return all(Page.stage283View(s, {}), 'stage-effect').map((x) => x.textContent); };
console.log(JSON.stringify([text('full', null), text('partial', '说明'), text('unknown', null), text('full', null, 'battle_lesson'), V.stageEffect(null), V.stageEffect({ text: '原文', zh: null, level: 'x' })]));
""")
        line = "舞台效果所有包含Stella的照片卡受到减益"
        self.assertEqual(out[:4], [[line], [line], [line], []])   # a lesson has no stage effect
        self.assertEqual(out[4:], [None, {"text": "原文", "ja": "原文", "level": "unknown", "note": None, "short": None}])

    def test_known_stage_effect_is_a_short_tag_beside_the_week(self):
        out = self.run_node(self.ORDER + """
const L = await import('./ui/components/live-panel.js');
const eff = { text: '原文', zh: '所有包含Stella的照片卡受到减益', level: 'partial', note: '说明', short: 'Stella减益' };
const show = (e, screen = 'battle_stage') => { const s = st({ stage_effect: e }); s.host.stage283.screen = screen; return Page.stage283View(s, {}); };
const tags = (v) => all(v, 'effect-tag').map((x) => [x.textContent, x.getAttribute('title')]);
const v = show(eff), live = (kind) => L.cleanLive({ version: 1, run_id: 'r', state: 'running', stage283: { season: 1, week: 3, insights: [], battle: { kind, hand: [] }, stage_effect: eff } })?.stage283;
console.log(JSON.stringify({ tag: tags(v), line: all(v, 'stage-effect').length, card: all(all(v, 'stage-at')[0], 'tip-card')[0].textContent,
  none: tags(show({ ...eff, short: null })).length, unread: tags(show(null)).length, lesson: tags(show(eff, 'battle_lesson')).length,
  live: ['stage', 'lesson'].map((k) => { const x = live(k); return x ? Page.fromLive(x, demo.host, () => '').effect?.short ?? null : 'no live'; }) }));
""")
        self.assertEqual(out["tag"], [["Stella减益", "所有包含Stella的照片卡受到减益"]])
        self.assertEqual(out["line"], 0)                       # the full sentence is in the tip, not a second time in the card
        self.assertEqual(out["card"], "所有包含Stella的照片卡受到减益")   # Only the sentence
        self.assertEqual((out["none"], out["unread"], out["lesson"]), (0, 0, 0))
        self.assertEqual(out["live"], ["Stella减益", None])

    def test_least_risk_route_and_reasons(self):
        out = self.run_node("""
const A = await import('./ui/components/stage283-auto.js');
const log = [], actions = { setPref: (k, v) => log.push(v), stage283TeamPreview: () => {} };
const auto = { mode: 'auto', slot: 2, team: 'auto', route: 4 };
const state = (extra, evidence) => { const prefs = { stage283_auto: { ...auto, ...extra } }; return { bridgeKind: 'mock', host: demo.host, run: { active: false }, prefs,
  s283TeamPreview: { key: A.teamPreviewKey(undefined, 'auto', 2, A.autoModel({ prefs, host: demo.host }).role_target, demo.host.card_library?.finished_seq), data: { status: 'ok', main_attr: 'Vo', p_card: '1000010010', s_cards: ['2000020010', '2000030010', '2000040010', '2000050010'], evidence } } }; };
const view = A.stage283AutoView(state({}, { 1000010010: { level: 80, specialty: ['Da', 'Vo'] }, 2000020010: { level: 75, bonus: { Vo: 12, Da: 0, Vi: 0 }, skill_tag: 'メンタル' }, 2000030010: { specialty: ['Da'], series: '限定', bonus_estimate: { Vo: 3, Da: 12, Vi: 3 }, skill: { tag: '×センス', amount: 1.5 } }, 2000040010: { bonus: { Vo: 0 }, skill: { tag: '経験', amount: 40, display_max: true } } }), actions);
key(view, 's283a-runs-2').listeners.click[0]();
console.log(JSON.stringify({ tiles: all(view, 'v2-card').map((c) => [...all(c, 'v2-card-lv'), ...all(c, 'v2-card-line')].map((x) => x.textContent)), attr: all(view, 'v2-attr')[0].textContent,
  facts: all(view, 's283a-facts')[0].textContent, saved: log[0], order: Boolean(key(view, 's283a-order')) }));
""")
        # the same card strip as W.I.N.G.: each card says what it adds; nothing known = no line
        self.assertEqual(out["tiles"], [["Lv80", "Vo 特长"], ["Lv75", "Vo +12%", "回复精神"], ["Vo +3%", "感性 ×1.5"], ["增加经验"], []])
        self.assertEqual(out["attr"], "Vo")
        self.assertIn("路线 风险最小", out["facts"])
        self.assertEqual(out["saved"]["route"], 4)
        self.assertNotIn("order", out["saved"])                 # 托管 always drags, there is no switch
        self.assertFalse(out["order"])

    def test_selected_cards_are_compared_with_the_advice(self):
        out = self.run_node("""
const base = demo.host.stage283, picks = [];
const own = { cards: [1, 4], role: 'pair', points: 300, zone_points: 450, after: { tier: null, gap: 168 }, legal: true, estimate: false, terms: { technique: 50, sense: 3, zone: 1 }, gains: { 'センスの芽生え': 120 }, order: null };
const show = (selected, extra = {}, more = {}) => Page.stage283View({ host: { stage283: { ...base, ...more, selected } }, ...extra }, { setS283Pick: (x) => picks.push(x) });
const rows = (v) => all(v, 'duel-row').map((x) => x.textContent), nums = (v) => all(v, 'pcard').filter((c) => (c.attributes.class || '').includes('is-own')).length;
const view = show(own);
key(view, 's283-duel-own').listeners.click[0]();
const on = show(own, picks[0]);
key(on, 's283-duel-best').listeners.click[0]();
const change = { ...base.advice, kind: 'change', cards: [1], role: null, expected: null };
console.log(JSON.stringify({ rows: rows(view), marks: nums(view), lifted: all(view, 'is-pick').map((c) => c.textContent), head: all(view, 'sub-head')[0].textContent.includes('三条'),
  on: { rows: all(on, 'duel-row').map((x) => x.getAttribute('aria-pressed')), lifted: all(on, 'is-pick').map((c) => c.textContent), tally: all(on, 'tally')[0].textContent, zone: all(on, 'stage-skip')[0].textContent, gain: all(on, 'perk-gain').filter((x) => x.textContent.startsWith('+')).map((x) => x.textContent) },
  back: picks[1], same: rows(show({ ...own, cards: [4, 3, 2, 0], points: 528 })), none: rows(show(null)), lost: rows(show(null, picks[0])), auto: Page.fromLive({ insights: [], battle: null }, { stage283: { ...base, selected: own } }, () => '').own ?? null,
  illegal: rows(show({ ...own, points: 0, legal: false, after: null }))[1], guess: rows(show({ ...own, points: 900, estimate: true, after: { tier: 'success', gap: 0 } }))[1], change: rows(show(own, {}, { advice: change })) }));
""")
        self.assertEqual(out["rows"], ["建议三条528", "已选一对还差 168−228300"])
        self.assertEqual((out["marks"], out["lifted"], out["head"]), (2, ["10", "10技", "10", "A"], False))
        # 查看已选: the hand, the formula and the 心得 gains follow the selected cards
        self.assertEqual(out["on"]["rows"], ["false", "true"])
        self.assertEqual(out["on"]["lifted"], ["4", "A"])
        self.assertEqual((out["on"]["tally"], out["on"]["zone"]), ("技巧50×感性3×Vo2=300", "开 Zone 450"))
        self.assertIn("+120", out["on"]["gain"])
        self.assertEqual(out["back"], {"s283Alt": None})
        self.assertEqual((out["same"], out["none"], out["lost"], out["auto"]), ([], [], [], None))
        self.assertEqual(out["illegal"], "已选一对不得分−5280")
        self.assertEqual(out["guess"], "已选一对可达成功+372≈900")
        self.assertEqual(out["change"], ["建议换牌—", "已选一对还差 168300"])

    def test_zone_short_locked_role_and_read_order(self):
        out = self.run_node(self.ORDER + """
const s = (battle) => { const x = st(); x.host.stage283.battle = { ...base.battle, ...battle }; return x; };
const tried = { s283Order: { key: JSON.stringify(names), names: ['C', 'B', 'A'] } };
const view = Page.stage283View({ ...s({ zone: 'short', locked_role: 'flush', insight_order_read: true }), ...tried }, {});
const plain = Page.stage283View(s({ locked_role: null }), {});
const live = await import('./ui/components/live-panel.js');
console.log(JSON.stringify([all(view, 'stage-nums')[0].textContent, all(view, 'sub-head')[0].textContent, Boolean(key(view, 's283-order-record')), Boolean(key(view, 's283-order-reset')), all(plain, 'sub-head')[0].textContent.includes('仅')]));
""")
        self.assertIn("精神不足Zone", out[0])
        self.assertIn("仅同花", out[1])
        self.assertEqual(out[2:], [False, True, False])     # the order was read from the screen: nothing to correct by hand

    def test_rank_labels(self):
        out = self.run_node("console.log(JSON.stringify([1, 2, 10, 11, 12, 13, null].map(V.rankLabel)));")
        self.assertEqual(out, ["A", "2", "10", "J", "Q", "K", "?"])

    def test_rail_switches_view_without_touching_saved_scenario(self):
        out = self.run_node("""
globalThis.HTMLElement ??= class {}; globalThis.customElements ??= { define() {}, get() {} };
const P = await import('./ui/components/wing-panel.js');
const schema = JSON.parse(readFileSync('ui/fixtures/schema.json', 'utf8'));
const annotations = JSON.parse(readFileSync('ui/annotations.json', 'utf8'));
const entry = { name: 'AutoProduce', enabled: true, option: {} };
const base = { schema, annotations, profile: { tasks: [entry] }, prefs: {}, run: { active: false }, taskStatus: {} };
const log = [];
const actions = { setOption: (...a) => log.push(['option', a[2]]), setProduceView: (v) => log.push(['view', v]) };
const seg = (st) => all(P.scenarioRail(st, entry, actions, false), 'produce-rail-btn');
const fromWing = seg(base);
const labels = fromWing.map((b) => b.textContent);
fromWing[2].listeners.click[0]();
const in283 = seg({ ...base, produceView: 's283' });
const lit = in283.filter((b) => b.getAttribute('aria-checked') === 'true').map((b) => b.textContent);
in283[0].listeners.click[0]();
in283[1].listeners.click[0]();
console.log(JSON.stringify({ labels, lit, log }));
""")
        self.assertEqual(out["labels"], ["W.I.N.G.", 'say "Halo"', "283 Stage"])
        self.assertEqual(out["lit"], ["283 Stage"])
        # 283 Stage only switches the view; back to W.I.N.G. (already saved) writes no option; Halo writes only 剧本
        self.assertEqual(out["log"], [["view", "s283"], ["view", None], ["view", None], ["option", 'say "Halo"']])


    def test_produce_283_auto_settings_and_disabled_start(self):
        out = self.run_node("""
const A = await import('./ui/components/stage283-auto.js');
const log = [];
const actions = { setPref: (k, v) => log.push(['pref', k, v]), stage283Strategy: (g, s, r) => log.push(['strategy', g, s, r]) };
const state = { prefs: { stage283_auto: { slot: 10, stat: 'Da', team: 'unit' } }, host: { stage283: { strategy: { goal: 'success', style: 'safe' } } } };
const view = A.stage283AutoView(state, actions);
all(view, 'unit-picker-step')[0].listeners.click[0]();
key(view, 's283a-stat-auto').listeners.click[0]();
key(view, 's283a-team-unit').listeners.click[0]();
key(view, 's283a-team-auto').listeners.click[0]();
const autoState = { prefs: { stage283_auto: { slot: 3, team: 'auto' } }, host: {} };
const autoView = A.stage283AutoView(autoState, actions);
const team = { unitOverwrite: all(view, 'team-overwrite').length, autoOverwrite: all(autoView, 'team-overwrite').map((n) => n.textContent),
  autoChecked: key(autoView, 's283a-team-auto').getAttribute('aria-checked'),
  autoDisabled: 'disabled' in key(autoView, 's283a-team-auto').attributes,
  unitChecked: key(autoView, 's283a-team-unit').getAttribute('aria-checked'),
  tile: [all(view, 's283a-unit-key')[0].textContent, all(autoView, 's283a-unit-key').length],
  pick: [key(autoView, 's283a-pick-p').getAttribute('aria-haspopup'), key(autoView, 's283a-pick-p-name').textContent], unitPick: Boolean(key(view, 's283a-pick-p')) };
key(view, 's283a-goal-great').listeners.click[0]();
key(view, 's283a-style-bold').listeners.click[0]();
const bar = A.stage283AutoRunBar(state);
const run = key(bar, 's283a-run');
console.log(JSON.stringify({ log, up: 'disabled' in all(view, 'unit-picker-step')[1].attributes, goal: key(view, 's283a-fact-goal').textContent, facts: all(view, 's283a-facts')[0].textContent,
  run: ['disabled' in run.attributes, run.textContent], fallback: A.autoModel({ prefs: { stage283_auto: { slot: 11, stat: 'x', team: 'y' } } }), ready: A.AUTO_READY, team }));
""")
        self.assertEqual(out["log"], [["pref", "stage283_auto", {"mode": "auto", "slot": 9, "stat": "Da", "team": "unit", "runs": 1, "route": 0, "groups": []}],
                                      ["pref", "stage283_auto", {"mode": "auto", "slot": 10, "stat": "auto", "team": "unit", "runs": 1, "route": 0, "groups": []}],
                                      ["pref", "stage283_auto", {"mode": "auto", "slot": 10, "stat": "Da", "team": "auto", "runs": 1, "route": 0, "groups": []}],
                                      ["strategy", "great", "safe", "auto"], ["strategy", "success", "bold", "auto"]])
        self.assertEqual(out["team"], {"unitOverwrite": 0, "autoOverwrite": ["将覆盖编队 3"], "autoChecked": "true", "autoDisabled": False,
                                       "unitChecked": "false", "tile": ["编队", 0], "pick": ["dialog", "选择 P 偶像"], "unitPick": False})
        self.assertTrue(out["up"])   # slot 10 is the last
        self.assertEqual(out["goal"], "自动 · 成功 · 稳妥")
        self.assertEqual(out["facts"], "主属性 Da·1 局")
        self.assertEqual(out["run"], [True, "开始"])   # disabled when host is disconnected (liveStartProblems)
        self.assertTrue(out["ready"])
        self.assertEqual(out["fallback"], {"mode": "auto", "slot": 1, "stat": "auto", "team": "unit", "p": "", "pick": None, "runs": 1, "route": 0, "groups": [], "goal": "great", "style": "balanced", "role_target": "auto"})

    def test_preview_stage283_team_and_new_controls(self):
        out = self.run_node("""
const A = await import('./ui/components/stage283-auto.js');
const G = await import('./ui/components/game-assets.js');
const D = await import('./ui/components/display.js');
G.useGameAssets({
  p_cards: [
    { id: '1000010010', src: 'game-assets/cards/1000010010.png', idol: '櫻木真乃', title: 'P1', rarity: 'SSR', specialty: 'Vocal' },
    { id: '1000020010', src: 'game-assets/cards/1000020010.png', idol: '風野灯織', title: 'P2', rarity: 'SR', specialty: 'Dance' },
  ],
  cards: [
    { id: '2000010010', src: 'game-assets/cards/2000010010.png', idol: '櫻木真乃', title: 'Same', rarity: 'SSR', specialty: 'Vocal' },
    { id: '2000020010', src: 'game-assets/cards/2000020010.png', idol: '風野灯織', title: 'S1', rarity: 'SSR', specialty: 'Vocal' },
    { id: '2000030010', src: 'game-assets/cards/2000030010.png', idol: '八宮めぐる', title: 'S2', rarity: 'SSR', specialty: 'Vocal' },
    { id: '2000040010', src: 'game-assets/cards/2000040010.png', idol: '月岡恋鐘', title: 'S3', rarity: 'SSR', specialty: 'Vocal' },
    { id: '2000050010', src: 'game-assets/cards/2000050010.png', idol: '田中摩美々', title: 'S4', rarity: 'SSR', specialty: 'Vocal' },
    { id: '2000910010', src: 'game-assets/cards/2000910010.png', idol: '七草はづき', title: 'HZ', rarity: 'UR', specialty: 'Vocal' },
    { id: '2008010010', src: 'game-assets/cards/2008010010.png', idol: 'ルビー', title: 'CL', rarity: 'UR', specialty: 'Vocal' },
  ],
});
const empty = A.previewStage283Team(null);
const ok = A.previewStage283Team({
  status: 'ok',
  main_attr: 'Vo',
  attr_source: 's_cards',
  version: 'abc123',
  p_card: '1000010010',
  s_cards: ['2000020010', '2000030010', '2000040010', '2000050010'],
});
const pKey = A.teamPreviewKey({ p: ['1000010010'], s: ['2000020010'] }, 'auto', 2, 'auto');
const log = [];
const state = {
  bridgeKind: 'mock', host: demo.host, run: { active: false },
  prefs: { owned_cards: { p: ['1000010010'], s: ['2000020010'] },
    stage283_auto: { mode: 'auto', slot: 2, stat: 'auto', team: 'auto', runs: 2, route: 1, groups: [1] } },
  s283TeamPreview: { key: pKey, data: { status: 'ok', main_attr: 'Vo', p_card: '1000010010', s_cards: ['2000020010', '2000030010', '2000040010', '2000050010'] } },
};
const actions = { setPref: (k, v) => log.push([k, v]) };
const view = A.stage283AutoView(state, actions);
key(view, 's283a-runs-4').listeners.click[0]();
key(view, 's283a-route-3').listeners.click[0]();
key(view, 's283a-group-3').listeners.click[0]();
const bar = A.stage283AutoRunBar(state, actions);
const barWith = (data) => A.stage283AutoRunBar({ ...state, s283TeamPreview: { key: pKey, data } }, actions);
const refused = barWith({ status: 'rejected', reason: '缺少可用 P 卡' }).textContent;
const stale = A.stage283AutoRunBar({ ...state, s283TeamPreview: { key: 'old', data: ok } }, actions).textContent;
const loopBar = A.stage283AutoRunBar({ ...state, run: { active: true, id: 'r1', mode: 'supervised_stage283' },
  runReadings: [{ kind: 'stage283_loop', run_id: 'r1', readings: { run: 2, planned: 4, finished: 1 } }] }, actions);
console.log(JSON.stringify({
  empty: empty.status,
  okStatus: ok.status, okAttr: ok.mainAttr, okP: ok.pCard?.id, okS: ok.sCards.map((c) => c.id),
  facts: all(view, 's283a-facts')[0].textContent,
  log, barDisabled: 'disabled' in key(bar, 's283a-run').attributes,
  barText: bar.textContent, refused, stale,
  loopBarText: loopBar.textContent,
  loopText: D.stage283LoopText({ planned: 3, finished: 3, ended: 'planned_runs' }),
}));
""")
        self.assertEqual(out["empty"], "empty")
        self.assertEqual((out["okStatus"], out["okAttr"], out["okP"]), ("ok", "Vo", "1000010010"))
        self.assertEqual(out["okS"], ["2000020010", "2000030010", "2000040010", "2000050010"])
        self.assertEqual(out["facts"], "主属性 自动·2 局·路线 1·分组 1")
        self.assertEqual(out["log"][0][1]["runs"], 4)
        self.assertEqual(out["log"][1][1]["route"], 3)
        self.assertEqual(out["log"][2][1]["groups"], [1, 3])
        self.assertFalse(out["barDisabled"], out["barText"])
        self.assertIn("消耗：自然体力（最多 2 局）", out["barText"])
        self.assertIn("缺少可用 P 卡", out["refused"])
        self.assertIn("正在计算推荐编队", out["stale"])
        self.assertIn("第 2/4 局", out["loopBarText"])
        self.assertEqual(out["loopText"], "连跑 3/3 局 · 已达设定局数")

    def test_auto_team_can_be_built_around_a_chosen_p_card(self):
        # 283 选 P 与 W.I.N.G. 相同；未选时由推荐选择
        out = self.run_node("""
const A = await import('./ui/components/stage283-auto.js');
const G = await import('./ui/components/game-assets.js');
G.useGameAssets({ p_cards: [
  { id: '1000010010', src: 'game-assets/cards/1000010010.png', idol: '櫻木真乃', title: 'P1', rarity: 'SSR', specialty: 'Vocal' },
  { id: '1000020010', src: 'game-assets/cards/1000020010.png', idol: '風野灯織', title: 'P2', rarity: 'SR', specialty: 'Dance' } ] });
const calls = [], prefs = [];
const make = (p, run = { active: false }) => ({ host: {}, run, prefs: { owned_cards: { p: ['1000010010', '1000020010'], s: [] },
  stage283_auto: { mode: 'auto', slot: 2, stat: 'auto', team: 'auto', ...(p ? { p } : {}) } } });
const actions = { stage283TeamPreview: (r) => calls.push(r), setPref: (k, v) => prefs.push(v) };
const chosen = make('1000020010'), auto = make('');
const a = A.stage283AutoView(chosen, actions);
A.stage283AutoView(auto, actions);
const sCards = ['2000020010', '2000030010', '2000040010', '2000050010'];
auto.s283TeamPreview = { key: calls[1].key, data: { status: 'ok', p_card: '1000010010', s_cards: sCards } };
const b = A.stage283AutoView(auto, actions);
key(b, 's283a-runs-2').listeners.click[0]();
key(a, 's283a-runs-2').listeners.click[0]();
const running = A.stage283AutoView(make('1000020010', { active: true }), actions);
const idol = (v) => all(v, 'wing-hero-idol')[0].textContent;
console.log(JSON.stringify({ sent: calls.slice(0, 2).map((c) => c.p_card), keys: calls[0].key !== calls[1].key, chosen: idol(a), auto: idol(b),
  swap: key(b, 's283a-preview:0').tagName, saved: prefs.map((p) => p.p ?? null), locked: 'disabled' in key(running, 's283a-pick-p').attributes,
  bad: A.autoModel({ prefs: { stage283_auto: { p: '2000010010' } } }).p }));
""")
        self.assertEqual(out["sent"], ["1000020010", "auto"])
        self.assertTrue(out["keys"])
        self.assertEqual((out["chosen"], out["auto"]), ("風野灯織", "櫻木真乃自动"))   # the recommended P card says 自动
        self.assertEqual(out["swap"], "BUTTON")
        self.assertEqual(out["saved"], [None, "1000020010"])
        self.assertTrue(out["locked"])
        self.assertEqual(out["bad"], "")                                              # an S card id is not a P card

    def test_other_teams_and_training_hints_use_the_shared_display(self):
        # Every scenario shows its recommendation the same way; only the algorithm differs
        out = self.run_node("""
const A = await import('./ui/components/stage283-auto.js');
const S = ['2000020010', '2000030010', '2000040010', '2000050010'], P = '1000010010';
const best = { p_card: P, s_cards: S, main_attr: 'Vo', score: 84.7 };
const more = { best, alternatives: [
  { kind: 'swap', p_card: P, s_cards: [...S.slice(0, 3), '2000060010'], main_attr: 'Vo', score: 84.5, score_delta: -0.2, bonus: 70, bonus_delta: 0, cap_delta: -25 },
  { kind: 'attr', p_card: '1000070010', s_cards: ['2000080010', ...S.slice(1)], main_attr: 'Da', score: 77.4, score_delta: -7.3, bonus: 61, bonus_delta: null, cap_delta: 0 }, { kind: 'p' }],
  training_hints: [{ card_id: '2000090010', level: 45, target_level: 80, limit_break: 4, slot: 'S4', replaces: S[3], gain: 1.6 }] };
const prefs = { stage283_auto: { mode: 'auto', slot: 2, stat: 'auto', team: 'auto' } }, saved = [], asked = [], trained = [];
const state = { prefs, host: {}, run: { active: false }, profile: { tasks: [{ name: 'Training', option: {} }] } };
const actions = { stage283TeamPreview: (r) => asked.push(r), setPref: (k, v) => saved.push(v), setOption: (...a) => trained.push(a), repaint: () => {},
  stage283TeamSearch: async (r) => { asked.push(r); return { status: 'ok', main_attr: 'Vo', score: 80, p_card: P, s_cards: [...S.slice(1), '2000060010'], more }; } };
const show = (data) => { A.stage283AutoView(state, actions); state.s283TeamPreview = { key: asked.at(-1).key, data }; return A.stage283AutoView(state, actions); };
const main = show({ status: 'ok', ...best, more });
const alts = all(main, 'v2-alt');
key(main, 's283a-preview:alt-1').listeners.click[0]();
key(main, 's283a-preview:train-0').listeners.click[0]();
prefs.stage283_auto.pick = saved[0].pick;
const other = show({ status: 'ok', main_attr: 'Da', score: 77.4, p_card: '1000070010', s_cards: ['2000080010', ...S.slice(1)], more });
key(other, 's283a-preview:back').listeners.click[0]();
const text = (v, c) => all(v, c).map((x) => x.textContent);
delete prefs.stage283_auto.pick;
const again = show({ status: 'ok', ...best, more });
key(again, 's283a-preview:1').listeners.click[0]();
const menu = A.stage283AutoView(state, actions);
key(menu, 's283a-preview:exclude').listeners.click[0]();
const marked = A.stage283AutoView(state, actions);
key(marked, 's283a-preview:recalc').listeners.click[0]();
await new Promise((r) => setImmediate(r));
state.prefs.stage283_auto.stat = 'Vi';                     // another setting: the shown team stays, but cannot be used yet
const waiting = A.stage283AutoView(state, actions);
console.log(JSON.stringify({ score: text(main, 'v2-score-num'), rows: alts.map((a) => [text(a, 'v2-alt-card-name').length, text(a, 'v2-delta')[0], text(a, 'v2-tag')]),
  hint: text(main, 'team-pick-tag'), picked: saved[0].pick, trained, attr: text(other, 'v2-attr'), otherScore: text(other, 'v2-score-num'), hints2: text(other, 'team-pick-tag').length,
  back: 'pick' in JSON.parse(JSON.stringify(saved[1])), sent: asked.find((a) => a.exclude), found: saved.at(-1).pick, tiles: all(waiting, 'v2-card').length,
  bar: A.stage283AutoRunBar(state, actions).textContent, none: A.stage283Proposal({ status: 'rejected' }) }));
""")
        self.assertEqual(out["score"], ["84.7"])
        self.assertEqual(out["rows"], [[2, "评分 -0.2", ["上限 -25"]], [5, "评分 -7.3", ["Da 补正 +61%"]]])
        self.assertEqual(out["hint"][0], "+1.6")
        self.assertEqual(out["picked"], ["1000070010", "2000080010", "2000030010", "2000040010", "2000050010"])
        self.assertEqual(out["trained"], [["Training", "训练卡", "2000090010"]])
        self.assertEqual((out["attr"], out["otherScore"], out["hints2"], out["back"]), (["Da"], ["77.4"], 0, False))
        self.assertEqual((out["sent"]["exclude"], out["sent"]["lock"]), (["2000020010"], []))
        self.assertEqual(out["found"], ["1000010010", "2000030010", "2000040010", "2000050010", "2000060010"])
        self.assertEqual(out["tiles"], 5)
        self.assertIn("正在计算推荐编队", out["bar"])
        self.assertIsNone(out["none"])

    def test_preview_roster_before_placement_and_retry_after_error(self):
        out = self.run_node("""
const A = await import('./ui/components/stage283-auto.js');
const prefs = { stage283_auto: { mode: 'auto', slot: 2, stat: 'auto', team: 'auto' } };
const state = { prefs, host: {}, run: { active: false } };
const calls = [];
const actions = { stage283TeamPreview: p => calls.push(p.key) };
A.stage283AutoView(state, actions);
const before = calls.length;
state.s283TeamPreview = { key: calls[0], data: { status:'ok', p_card:'1000010010',
    s_cards:['2000020010','2000030010','2000040010','2000050010'] } };
const valid = A.stage283AutoView(state, actions);
const labels = all(valid, 'v2-role').map(n => n.textContent);
state.s283TeamPreview.data = { status:'rejected', reason:'推荐已取消或超时' };
const failure = A.stage283AutoView(state, actions);
key(failure, 's283a-preview-refresh').listeners.click[0]();
state.host.card_library = { finished_seq: 2 };
A.stage283AutoView(state, actions);
prefs.stage283_auto.mode = 'semi';
A.stage283AutoView(state, actions);
console.log(JSON.stringify({ before, labels, same: calls[1] === calls[0], updated: calls[2] !== calls[0], n: calls.length }));
""")
        self.assertEqual(out, {"before": 1, "labels": ["P", "出战", "出战", "出战", "出战"], "same": True, "updated": True, "n": 3})

    def test_preview_waits_for_profile_and_ignores_superseded_requests(self):
        out = self.run_node("""
const app = readFileSync('ui/app.js','utf8');
const start = app.indexOf('stage283TeamPreview: async');
const source = app.slice(start + 'stage283TeamPreview: '.length, app.indexOf('    setS283Pick:', start)).trim().replace(/,$/, '');
const state = {}, calls = [];
const store = { get: () => state, set: patch => Object.assign(state, patch) };
let ack;
const lastProfileSave = new Promise(resolve => { ack = resolve; });
const bridge = { request: (cmd, p) => new Promise(resolve => calls.push(() => resolve({ preview: { req_id:p.req_id } }))) };
const preview = eval(source);
const old = preview({ key:'old' });
await Promise.resolve();
const before = calls.length;
ack(true);
await new Promise(r => setImmediate(r));
const now = preview({ key:'new' });
await new Promise(r => setImmediate(r));
calls[1](); await now;
calls[0](); await old;
console.log(JSON.stringify({ before, key:state.s283TeamPreview.key, id:state.s283TeamPreview.data.req_id }));
""")
        self.assertEqual(out, {"before": 0, "key": "new", "id": 2})

    def test_283_run_bar_never_starts_wing_and_can_stop_existing_run(self):
        out = self.run_node("""
const P = await import('./ui/components/wing-panel.js');
const calls = [];
const actions = { startWing: () => calls.push('wing'), stopRun: (kind) => calls.push(kind) };
const state = { produceView: 's283', prefs: {}, host: {}, run: { active: false } };
const idle = P.wingRunView(state, actions);
const active = P.wingRunView({ ...state, run: { active: true, tasks: ['Shop'] } }, actions);
key(active, 's283a-stop').listeners.click[0]();
const app = readFileSync('ui/app.js', 'utf8');
const getAction = (name, end) => app.slice(app.indexOf(name + ': async'), app.indexOf(end, app.indexOf(name + ': async'))).split(': ').slice(1).join(': ').trim().replace(/,$/, '');
const store = { get: () => state };
for (const [name, end] of [['startRun', '    startWing:'], ['startWing', '    devActionTable:']]) {
  const fn = new Function('store', 'WING_TASK', 'S283_VIEW', 'isOwnRun', 'return (' + getAction(name, end) + ');')(store, 'AutoProduce', 's283', () => false);
  await fn('AutoProduce');
}
console.log(JSON.stringify({ idle: idle.textContent, disabled: 'disabled' in key(idle, 's283a-run').attributes,
  wing: key(idle, 'wing-run'), active: active.textContent, calls }));
""")
        self.assertTrue(out['disabled'])
        self.assertIsNone(out['wing'])
        self.assertIn('游戏窗口未连接', out['idle'])
        self.assertIn('停止', out['active'])
        self.assertEqual(out['calls'], ['cooperative'])

    def test_bidirectional_switches_and_manual_takeover(self):
        out = self.run_node("""
const A = await import('./ui/components/stage283-auto.js');
const calls = [];
const mockState = { bridgeKind: 'mock', host: demo.host, run: { active: false }, prefs: { stage283_auto: { mode: 'semi', slot: 2, stat: 'Vo' } } };
const semiView = A.stage283AutoView(mockState, { stage283Overlay: (on) => calls.push(['overlay', on]), openS283Semi: () => calls.push(['open']) });
const semiBar = A.stage283AutoRunBar(mockState, { openS283Semi: () => calls.push(['open']) });
key(semiBar, 's283a-open-semi').listeners.click[0]();
const tabView = Page.stage283View({ bridgeKind: 'mock', host: demo.host, run: { active: false } }, { startStage283: (opts) => calls.push(['start', opts]) });
key(tabView, 's283-to-auto').listeners.click[0]();
const manualStay = V.s283Takeover({ activeTab: 's283', s283Active: true, s283Manual: true, s283Seen: false }, { worker: 'starting', inside: null });
const manualClear = V.s283Takeover({ activeTab: 's283', s283Active: true, s283Manual: true, s283Seen: false }, { worker: 'running', inside: true });
const manualClose = V.s283Close({ activeTab: 's283', s283Active: true, s283Manual: true, s283Return: 'produce' });
console.log(JSON.stringify({
  assist: semiView.textContent.includes('画面辅助'),
  openText: key(semiBar, 's283a-open-semi').textContent,
  toAutoText: key(tabView, 's283-to-auto').textContent,
  tabHasStart: /开始/.test(tabView.textContent),
  calls, manualStay, manualClear, manualClose,
}));
""")
        self.assertTrue(out["assist"])
        self.assertEqual(out["openText"], "打开辅助")
        self.assertEqual(out["toAutoText"], "托管模式")
        self.assertFalse(out["tabHasStart"])
        self.assertEqual(out["calls"], [["open"], ["start", {"allowSpend": False, "fromSemi": True}]])
        self.assertIsNone(out["manualStay"])
        self.assertEqual(out["manualClear"], {"s283Seen": True, "s283Active": True, "s283Manual": False})
        self.assertFalse(out["manualClose"]["s283Manual"])

    def test_pending_strategy_blocks_both_auto_entries(self):
        out = self.run_node("""
const A = await import('./ui/components/stage283-auto.js');
const state = { bridgeKind: 'mock', host: demo.host, run: { active: false }, prefs: {}, s283StrategyPending: true };
const calls = [];
const actions = { startStage283: () => calls.push('start'), stage283Strategy: () => calls.push('strategy') };
const bar = A.stage283AutoRunBar(state, actions);
const semi = Page.stage283View(state, actions);
key(bar, 's283a-run').listeners.click[0]();
key(semi, 's283-to-auto').listeners.click[0]();
console.log(JSON.stringify({ calls, autoDisabled: 'disabled' in key(bar, 's283a-run').attributes,
  semiDisabled: 'disabled' in key(semi, 's283-to-auto').attributes,
  strategyDisabled: 'disabled' in key(semi, 's283-goal').attributes }));
""")
        self.assertEqual(out['calls'], [])
        self.assertTrue(out['autoDisabled'])
        self.assertTrue(out['semiDisabled'])
        self.assertTrue(out['strategyDisabled'])

    def test_start_waits_for_strategy_even_during_profile_save(self):
        out = self.run_node("""
const app = readFileSync('ui/app.js', 'utf8');
const start = app.indexOf('startStage283: async');
const source = app.slice(start + 'startStage283: '.length, app.indexOf('    switchStage283ToSemi:', start)).trim().replace(/,$/, '');
let state = { run: { active: false }, s283StrategyPending: true };
const calls = [];
let resolveSave;
const store = { get: () => state, set: (patch) => { state = { ...state, ...patch }; } };
const persist = () => { calls.push('save'); return new Promise((r) => { resolveSave = r; }); };
const bridge = { kind: 'mock', request: () => { calls.push('run'); return Promise.resolve({ run_id: 'r1' }); } };
const action = new Function('store', 'bridge', 'persist', 'liveProblems', 'toast', 'return (' + source + ');')(store, bridge, persist, () => [], () => {});
await action();
const pendingCalls = [...calls];
state.s283StrategyPending = false;
const starting = action();
state.s283StrategyPending = true;
resolveSave(true);
await starting;
state.s283StrategyPending = false;
const ready = action({ allowSpend: false, fromSemi: true });
resolveSave(true);
await ready;
console.log(JSON.stringify({ pendingCalls, calls, active: state.run.active }));
""")
        self.assertEqual(out['pendingCalls'], [])
        self.assertEqual(out['calls'], ['save', 'save', 'run'])
        self.assertTrue(out['active'])

    def test_strategy_ack_refreshes_controls_and_serializes_changes(self):
        out = self.run_node("""
const A = await import('./ui/components/stage283-auto.js');
const app = readFileSync('ui/app.js', 'utf8');
const start = app.indexOf('stage283Strategy: async');
const source = app.slice(start + 'stage283Strategy: '.length, app.indexOf('    // 「修正」', start)).trim().replace(/,$/, '');
let state = { activeTab: 'produce', produceView: 's283', prefs: {}, host: { stage283: { strategy: { goal: 'great', style: 'balanced' } } } };
const reasons = [], calls = [];
let resolve;
const store = { get: () => state, set: (patch, reason) => { state = { ...state, ...patch }; reasons.push(reason); } };
const bridge = { request: (_, params) => { calls.push(params); return new Promise((r) => { resolve = r; }); } };
const action = new Function('store', 'bridge', 'toast', 'S283_VIEW', 'return (' + source + ');')(store, bridge, () => {}, 's283');
const first = action('success', 'balanced');
await action('great', 'safe');  // a second request cannot race the first acknowledgement
const pending = A.stage283AutoView(state, {});
const locked = 'disabled' in key(pending, 's283a-style-safe').attributes;
resolve({ strategy: { goal: 'success', style: 'balanced' } });
await first;
let second;
const view = A.stage283AutoView(state, { stage283Strategy: (g,s) => { second = action(g,s); } });
const selected = key(view, 's283a-goal-success').getAttribute('aria-checked');
key(view, 's283a-style-safe').listeners.click[0]();
state = { ...state, activeTab: 'resources' };
resolve({ strategy: { goal: 'success', style: 'safe' } });
await second;
console.log(JSON.stringify({ calls, locked, selected, strategy: state.host.stage283.strategy,
  pending: state.s283StrategyPending, finalReason: reasons.at(-1) }));
""")
        self.assertEqual(out['calls'], [{'goal': 'success', 'style': 'balanced'}, {'goal': 'success', 'style': 'safe'}])
        self.assertTrue(out['locked'])
        self.assertEqual(out['selected'], 'true')
        self.assertEqual(out['strategy'], {'goal': 'success', 'style': 'safe'})
        self.assertFalse(out['pending'])
        self.assertEqual(out['finalReason'], 'status-tick')

class Stage283ContractTests(unittest.TestCase):
    def test_protocol_commands(self):
        protocol = json.loads((UI / "protocol.json").read_text(encoding="utf-8"))
        watch = protocol["commands"]["stage283.watch"]["params"]
        self.assertEqual((watch["required"], watch["additionalProperties"]), (["active"], False))
        self.assertEqual(watch["properties"], {"active": {"type": "boolean"}})
        overlay = protocol["commands"]["stage283.overlay.set"]["params"]
        self.assertEqual((overlay["required"], overlay["additionalProperties"]), (["enabled"], False))
        self.assertEqual(overlay["properties"], {"enabled": {"type": "boolean"}})
        self.assertIn("stage283", protocol["events"]["status.update"]["data"]["properties"])
        commands = protocol["commands"]
        overrides = sorted(c for c in commands if c.startswith("stage283.override."))
        self.assertEqual(overrides, ["stage283.override.card_mark", "stage283.override.clear", "stage283.override.insight",
                                     "stage283.override.insight_order", "stage283.override.stage_rules"])
        for name in overrides:
            self.assertIs(commands[name]["params"]["additionalProperties"], False, name)
        mark = commands["stage283.override.card_mark"]["params"]
        self.assertEqual(mark["required"], ["index", "position", "rank", "marks"])
        self.assertEqual((mark["properties"]["index"]["minimum"], mark["properties"]["index"]["maximum"]), (0, 19))
        self.assertEqual(mark["properties"]["position"]["enum"], ["S", "L", "O", "N"])
        # the same mark grammar as the worker's parser (agent/core/stage283_session.MARK_PATTERN)
        session = (ROOT / "agent" / "core" / "stage283_session.py").read_text(encoding="utf-8")
        worker_pattern = re.search(r'MARK_PATTERN = r"(.+)"', session).group(1)
        self.assertEqual(mark["properties"]["marks"]["items"]["pattern"], f"^{worker_pattern}$")
        host = (HOST / "Stage283Overrides.cs").read_text(encoding="utf-8")
        self.assertIn(f'MarkPattern = @"^{worker_pattern}$";', host)
        rules = commands["stage283.override.stage_rules"]["params"]
        self.assertNotIn("required", rules)   # a missing key follows the observed rule
        self.assertEqual(rules["properties"]["confirm_max"], {"type": ["integer", "null"], "minimum": 1, "maximum": 5})
        self.assertEqual(commands["stage283.override.insight_order"]["params"]["properties"]["names"]["maxItems"], 8)
        self.assertNotIn("翻译球", commands["stage283.watch"]["description"])
        strategy = commands["stage283.strategy.set"]["params"]
        self.assertEqual(strategy["properties"]["goal"]["enum"], ["success", "great"])
        self.assertEqual(strategy["properties"]["style"]["enum"], ["safe", "balanced", "bold"])
        self.assertEqual(strategy["properties"]["role_target"]["enum"], ["auto", "flush", "full_house", "straight"])
        mirror = (UI / "protocol.js").read_text(encoding="utf-8")
        for name in ["stage283.watch", "stage283.overlay.set", "stage283.strategy.set", *overrides]:
            self.assertIn(f'"{name}"', mirror)
        app = (UI / "app.js").read_text(encoding="utf-8")
        self.assertIn('bridge.request("stage283.watch", { active: want })', app)
        self.assertIn('bridge.request("stage283.overlay.set", { enabled: Boolean(enabled) })', app)
        self.assertIn('bridge.request("stage283.strategy.set", params)', app)
        header = (UI / "components" / "header.js").read_text(encoding="utf-8")
        self.assertIn("stage283: true", header)   # per-frame states refresh the view in place
        demo = json.loads((UI / "fixtures" / "demo-state.json").read_text(encoding="utf-8"))
        self.assertEqual(demo["host"]["stage283"]["worker"], "running")
        self.assertEqual(demo["host"]["stage283"]["advice"]["role"], "three_kind")   # protocol enum key, mapped by the panel
        self.assertEqual(demo["host"]["stage283"]["overrides"], {"version": 1, "rev": 0, "insights": None, "stage_rules": {}, "cards": []})
        self.assertIn('"stage283"', (UI / "fixtures" / "mock-bundle.js").read_text(encoding="utf-8"))

    def test_router_wiring_and_emergency_stop(self):
        router = code((HOST / "Ui" / "UiMessageRouter.cs").read_text(encoding="utf-8"))
        fan_out = router[router.index("internal bool RequestStop(string kind)"):][:700]
        self.assertIn('if (kind == "emergency") { accepted |= Stage283Stop?.Invoke() ?? false; }', fan_out)
        for snippet in ('case "stage283.watch":', 'case "stage283.overlay.set":', 'Part("stage283", Stage283Status);',
                        'case "stage283.override.insight":', 'case "stage283.override.clear":', 'case "stage283.strategy.set":',
                        'var (overrideRev, overrideError) = Stage283Override(command, parameters);'):
            self.assertIn(snippet, router)
        form = code((HOST / "CompositionDemoForm.cs").read_text(encoding="utf-8"))
        # same viewport/guard as the translation layer; a Maa run (panel or external) stops the worker
        self.assertIn("new Stage283Watch(Handle, TranslationViewport, SampleForTranslation, CaptureForTranslation,", form)
        self.assertIn("() => PanelRunActive || ExternalPipelineRecent, routeMatch: Stage283Route.Matcher);", form)
        self.assertIn("_prefs = _prefs with { Stage283Overlay = enabled };", form)
        # wake-ups: the user's forwarded game click and route changes only; the 翻译球 is no longer a trigger
        manual = form[form.index("private void ForwardManualMouse("):][:1600]
        self.assertIn("_manualClickSeq++;", manual)
        self.assertIn("_stage283?.Click();", manual)
        self.assertEqual(form.count("_stage283?.Click();"), 1)
        self.assertIn("core.SourceChanged += (_, _) => _stage283?.RouteChanged(core.Source);", form)
        self.assertIn("core.HistoryChanged += (_, _) => _stage283?.RouteChanged(core.Source);", form)
        self.assertNotIn("SetBall", form)
        self.assertIn("if (error is null) { watch.Reread(); }", form)
        self.assertIn("new Stage283Overrides(SelectionLoopBudget.Root(), watch.SessionInsights);", form)
        # a Maa run or scan starting stops an idle worker at once (the host's run edge)
        keep_awake = form[form.index("private void KeepAwakeTick(bool running)"):][:400]
        self.assertIn("if (running) { _stage283?.RunStarted(); }", keep_awake)

    def test_worker_is_fixed_read_only_and_supervised(self):
        watch = code((HOST / "Stage283Watch.cs").read_text(encoding="utf-8"))
        self.assertIn('internal static readonly string[] WorkerArguments = ["-X", "utf8", WorkerScript, "--stdio"];', watch)
        self.assertIn('internal const string WorkerScript = "tools/stage283_watch_worker.py";', watch)
        self.assertIn("Ui.UiEngineSupervisor.NewStartInfo(_root, python)", watch)
        self.assertIn("internal const int StopAfterOutside = 3;", watch)
        self.assertIn("Kill(entireProcessTree: true)", watch)
        # event-driven: no idle interval; the timer runs only while a probe, a start or a window is pending
        self.assertIn("int DebounceMs = 600, int WindowMs = 2_500, int FrameMs = 150", watch)
        self.assertNotIn("IdleMs", watch)
        self.assertIn("var pending = !_disposed && !_suspended && (_probeAt != 0 || _startWanted || _windowEnd != 0);", watch)
        self.assertNotIn("SetBall", watch)
        overrides = code((HOST / "Stage283Overrides.cs").read_text(encoding="utf-8"))
        self.assertIn('internal static readonly Func<string, bool>? Matcher = null;', overrides)   # no route until confirmed live
        self.assertIn('Path.Combine(Path.GetFullPath(root), "dev_assets", "private", "stage283", "overrides.json")', overrides)
        self.assertIn("SafeFile.Replace(temp, _path);", overrides)   # atomic replace
        for source in (watch, overrides):
            for banned in ("SendMouseInput", "PipelineInput", "UseShellExecute = true", "cmd.exe", "--live", "CapturePreviewAsync",
                           "ExecuteScript", "AddScriptToExecuteOnDocumentCreated", "PostWebMessage"):
                self.assertNotIn(banned, source)
        # the host writes only overrides.json (temp + replace); the worker's session.json is read, never written
        self.assertEqual((overrides.count("File.WriteAllText("), overrides.count("SafeFile.Replace(")), (1, 1))
        self.assertIn("File.WriteAllText(temp, json, new UTF8Encoding(false));", overrides)
        self.assertNotIn("session.json", watch)
        overlay = (HOST / "Stage283OverlayWindow.cs").read_text(encoding="utf-8")
        self.assertIn("ExStyle = 0x080800A0", overlay)   # NOACTIVATE | LAYERED | TOOLWINDOW | TRANSPARENT: never hit-tested

    def test_overlay_pref_defaults_on_and_session_folder_is_protected(self):
        prefs = (HOST / "Ui" / "UiHostPrefs.cs").read_text(encoding="utf-8")
        self.assertIn("bool Stage283Overlay = true,", prefs)   # Boxes on by default
        self.assertIn('["stage283_highlight"] = Stage283Overlay,', prefs)
        self.assertIn('string Stage283Goal = "great"', prefs)
        self.assertIn('string Stage283Style = "balanced"', prefs)
        storage = (HOST / "Ui" / "UiStorage.cs").read_text(encoding="utf-8")
        protected = storage[storage.index("ProtectedTop = new"):][:600]
        self.assertIn('"stage283"', protected)


if __name__ == "__main__":
    unittest.main()
