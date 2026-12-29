"""任务页设置精简（2026-10-09，用户反馈）：商店去掉每日上限、其他商品配游戏图标；训练只留 偶像 / 券 / 数量；Match 关卡四选
（最新 Vo/Da/Vi 道具关卡 + 自定义）、次数在关卡下；Grade 平铺、模式二选一、まとめて消費 1–5、次数到 20；计数用步进器；
旧档案迁移（UI store 与 tools/ui_schema 一致）。离线，无游戏输入。
"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from agent.core import fes_allocation as fa
from agent.core import grade_task as gt
from agent.core import match_stage_target as mst
from agent.core import match_task as mt
from agent.core import training_task as tt
from agent.core.match_progress import MatchProgress
from tools import run_tasks, ui_schema
from tools.check_project import load_jsonc

ROOT = Path(__file__).resolve().parents[1]
PIPELINE = ROOT / "assets" / "resource" / "base" / "pipeline"


def attach_of(interface, key, case):
    option = interface.options[key]
    body = next(c for c in option["cases"] if c["name"] == case)["pipeline_override"]
    merged = {}
    for node in body.values():
        merged.update(node["attach"])
    return merged


def entry_params(pipeline, entry, overrides=()):
    """Merged attach of a task's config nodes (pipeline defaults, then the chosen option overrides)."""
    nodes = pipeline[entry]["custom_action_param"]["config_nodes"]
    params = {}
    for node in nodes:
        params.update(pipeline[node].get("attach", {}))
    for extra in overrides:
        params.update(extra)
    return params


class InterfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.interface = run_tasks.load_interface()
        cls.training = load_jsonc(PIPELINE / "training.json")
        cls.grade = load_jsonc(PIPELINE / "grade.json")
        cls.match = load_jsonc(PIPELINE / "match.json")

    def test_shop_has_no_budget(self):
        self.assertNotIn("商店预算", self.interface.options)
        self.assertNotIn("商店预算", self.interface.tasks["Shop"]["option"])
        shop = load_jsonc(PIPELINE / "shop.json")
        self.assertNotIn("coin_budget", shop["SC.Shop.Config.Budget"]["attach"])      # 移除所有预算
        self.assertEqual(shop["SC.Shop.Config.Budget"]["attach"]["coin_reserve"], 100000)
        self.assertIn("商店余额保留", self.interface.tasks["Shop"]["option"])
        option = self.interface.options["商店余额保留"]
        self.assertEqual(option["default_case"], "10万")
        self.assertEqual([c["name"] for c in option["cases"]], ["不保留", "1万", "10万", "100万"])

    def test_training_settings_are_card_ticket_quantity_only(self):
        self.assertEqual(self.interface.tasks["Training"]["option"], ["训练卡", "训练券", "训练数量"])
        for gone in ("训练每日一次", "训练列表滚动"):
            self.assertNotIn(gone, self.interface.options)
        self.assertEqual([c["name"] for c in self.interface.options["训练券"]["cases"]],
                         ["ブロンズトレーニングチケット", "シルバートレーニングチケット", "ゴールドトレーニングチケット"])
        self.assertEqual([c["name"] for c in self.interface.options["训练数量"]["cases"]], [str(n) for n in range(1, 11)])
        self.assertEqual((self.interface.options["训练券"]["default_case"], self.interface.options["训练数量"]["default_case"]),
                         ("ブロンズトレーニングチケット", "1"))
        params = entry_params(self.training, "SC.Training.Entry", [
            {"card_id": "2050170010"},   # input option "训练卡": run_tasks substitutes {card}
            attach_of(self.interface, "训练券", "ブロンズトレーニングチケット"), attach_of(self.interface, "训练数量", "1")])
        config = tt.TrainingConfig.from_params(params)
        # The bounded list scroll is fixed behaviour; a re-run trains again (the UI warns first).
        self.assertFalse(config.skip_if_done_today)
        self.assertEqual(config.max_scroll_steps, 10)  # 2026-10-11: whole-list search budget
        self.assertEqual((config.ticket, config.quantity), ("basic_bronze", 1))
        with self.assertRaises(Exception):
            tt.TrainingConfig.from_params({**params, "quantity": 11})   # 1–10

    def test_match_stage_defaults_to_the_latest_stage_of_the_progress(self):
        # 2026-10-11: default = the latest stage of the observed progress; 最新 Vo/Da/Vi stop with
        # stage_reward_unverified until the reward table is verified, so they are developer cases now.
        option = self.interface.options["Match关卡"]
        names = [c["name"] for c in option["cases"]]
        self.assertEqual(names[:3], ["最新Vo道具关卡", "最新Da道具关卡", "最新Vi道具关卡"])
        self.assertEqual(len(names), 3 + 25 + 1)
        self.assertEqual(option["default_case"], "最新（全部关卡）")
        self.assertNotIn("最新", names)
        for name in names:
            mt.MatchConfig.from_params(attach_of(self.interface, "Match关卡", name))
        self.assertEqual(attach_of(self.interface, "Match关卡", "エリア2 ステージ6")["stage"], "A2-S6")
        # PI default = Pipeline default = Python default
        self.assertEqual(self.match["SC.Match.Config.Stage"]["attach"]["stage"], "latest")
        self.assertEqual(mt.MatchConfig().stage, "latest")
        self.assertEqual(attach_of(self.interface, "Match关卡", option["default_case"])["stage"], "latest")
        notes = json.loads((ROOT / "ui" / "annotations.json").read_text(encoding="utf-8"))["options"]["Match关卡"]
        self.assertEqual(notes["quick_cases"], ["最新（全部关卡）"])
        self.assertEqual(set(notes["dev_cases"]), {"最新Vo道具关卡", "最新Da道具关卡", "最新Vi道具关卡"})
        # 2026-12-02: the sampling option is gone; the task always plays/skips (sample_only false in the pipeline default)
        self.assertNotIn("Match只采样", self.interface.options)
        self.assertNotIn("Grade采样每日上限", self.interface.options)
        reserve = [c["name"] for c in self.interface.options["Match参加权保留"]["cases"]]
        self.assertEqual(reserve, [c["name"] for c in self.interface.options["Grade参加权保留"]["cases"]])
        self.assertEqual(reserve, [str(n) for n in range(20)])   # 2026-12-02: any 0–19 so the linked limits can bind
        for name in reserve:
            mt.MatchConfig.from_params(attach_of(self.interface, "Match参加权保留", name))
            gt.GradeConfig.from_params(attach_of(self.interface, "Grade参加权保留", name))
        task_options = self.interface.tasks["MatchSkip"]["option"]
        self.assertEqual(task_options.index("Match次数"), task_options.index("Match关卡") + 1)  # count right under the stage

    def test_grade_mode_count_to_twenty_and_bulk(self):
        options = self.interface.tasks["GradeFes"]["option"]
        self.assertNotIn("Grade彩排次数", options)
        self.assertEqual(options[0], "Grade模式")
        self.assertEqual(options.index("Grade五倍消耗"), options.index("Grade每日次数") - 1)   # directly above the count
        self.assertEqual(options[:3], ["Grade模式", "Grade难度", "Grade五倍消耗"])
        runs = [c["name"] for c in self.interface.options["Grade每日次数"]["cases"]]
        self.assertEqual(runs, [str(n) for n in range(1, 21)])
        self.assertEqual([c["name"] for c in self.interface.options["Grade五倍消耗"]["cases"]], ["Yes", "No"])
        self.assertEqual(self.interface.options["Grade五倍消耗"]["default_case"], "No")
        self.assertEqual([c["name"] for c in self.interface.options["Grade难度"]["cases"]], ["Easy", "Normal", "Hard", "Very Hard"])
        self.assertNotIn("SC.Grade.Config.Rehearsal", self.grade)
        base = entry_params(self.grade, "SC.Grade.Entry")
        # The daily pipeline explicitly enables timing. A bare runtime still defaults to off.
        self.assertEqual(gt.GradeConfig.from_params(base), gt.GradeConfig(live_timed_click=True))
        # 2026-10-11: 自动演出 on by default (Maa plays the live) so a spent right does not end in an uncertain observe-only run
        self.assertEqual(self.interface.options["Grade自动演出"]["default_case"], "开启")
        self.assertTrue(gt.GradeConfig.from_params({**base, **attach_of(self.interface, "Grade自动演出", "开启")}).live_play)
        twenty = gt.GradeConfig.from_params({**base, **attach_of(self.interface, "Grade每日次数", "20")})
        self.assertEqual((twenty.runs_per_day, twenty.grade_runs, twenty.rehearsal_runs), (20, 20, 0))
        rehearsal = gt.GradeConfig.from_params({**base, **attach_of(self.interface, "Grade模式", "フェスリハーサル"),
                                                **attach_of(self.interface, "Grade每日次数", "2")})
        self.assertEqual((rehearsal.grade_runs, rehearsal.rehearsal_runs), (0, 2))
        self.assertEqual(gt.GradeConfig.from_params(base).unit, 0)
        self.assertEqual(gt.GradeConfig.from_params({**base, **attach_of(self.interface, "Grade编队", "ユニット7")}).unit, 7)
        self.assertEqual(gt.GradeConfig.from_params({**base, "mode": "rehearsal", "unit": 7}).unit, 0)
        self.assertEqual(gt.GradeConfig.from_params({**base, "unit_score": "21801"}).unit, 0)  # removed option still loads
        notes = json.loads((ROOT / "ui" / "annotations.json").read_text(encoding="utf-8"))["options"]
        self.assertEqual(notes["Grade编队"]["show_when"], {"Grade模式": "グレードフェス"})
        bulk = gt.GradeConfig.from_params({**base, **attach_of(self.interface, "Grade五倍消耗", "Yes")})
        self.assertEqual((bulk.bulk, bulk.cost, bulk.bulk_count), (True, 5, 5))
        self.assertFalse(gt.GradeConfig.from_params({**base, **attach_of(self.interface, "Grade五倍消耗", "No")}).bulk)
        vh = gt.GradeConfig.from_params({**base, **attach_of(self.interface, "Grade难度", "Very Hard"),
                                         **attach_of(self.interface, "Grade模式", "フェスリハーサル")})
        self.assertEqual(vh.difficulty, "Very Hard")
        with self.assertRaises(Exception):
            gt.GradeConfig.from_params({**base, "bulk_count": 6})
        with self.assertRaises(Exception):
            gt.GradeConfig.from_params({**base, "runs_per_day": 21})


    def test_business_after_collect_reaches_the_runtime(self):
        """2026-10-11 user: collect, then 再営業へ and 決定 with the game's prefilled 12 h team, every day. 「收取后」
        maps to redispatch=decide (default) / back through SC.Business.Config.Redispatch; no team name is needed."""
        from agent.core import business_task as bt
        business = load_jsonc(PIPELINE / "business.json")
        option = self.interface.options["营业收取后"]
        self.assertEqual(option["default_case"], "再营业（默认）")
        self.assertEqual(self.interface.tasks["Business"]["option"][0], "营业收取后")
        self.assertIn("SC.Business.Config.Redispatch", business["SC.Business.Entry"]["custom_action_param"]["config_nodes"])
        base = entry_params(business, "SC.Business.Entry")
        self.assertEqual(bt.BusinessConfig.from_params(base).redispatch, bt.DEFAULT_REDISPATCH)
        decide = bt.BusinessConfig.from_params({**base, **attach_of(self.interface, "营业收取后", "再营业（默认）")})
        back = bt.BusinessConfig.from_params({**base, **attach_of(self.interface, "营业收取后", "只收取")})
        self.assertEqual((decide.redispatch, back.redispatch), ("decide", "back"))
        self.assertEqual((decide.team, decide.bulk_dispatch, decide.mode), ("", "off", "bulk_default"))
        plans = run_tasks.plan_tasks(self.interface, {"tasks": [{"name": "Business", "option": {"营业收取后": "只收取"}}]})
        self.assertEqual(run_tasks.task_config(plans[0], "business.json", bt.BusinessConfig).redispatch, "back")
        plans = run_tasks.plan_tasks(self.interface, {"tasks": [{"name": "Business"}]})
        self.assertEqual(run_tasks.task_config(plans[0], "business.json", bt.BusinessConfig).redispatch, "decide")

    def test_business_duration_reaches_the_runtime(self):
        from agent.core import business_task as bt
        option = self.interface.options["营业内容"]
        self.assertEqual(option["default_case"], "雑誌インタビュー（12小时）")
        for business, hours in bt.BUSINESSES.items():
            with self.subTest(hours=hours):
                selected = {"营业内容": f"{business}（{hours}小时）"}
                plans = run_tasks.plan_tasks(self.interface, {"tasks": [{"name": "Business", "option": selected}]})
                config = run_tasks.task_config(plans[0], "business.json", bt.BusinessConfig)
                self.assertEqual((config.business, config.duration_hours, config.gift), (business, hours, False))
        plans = run_tasks.plan_tasks(self.interface, {"tasks": [{"name": "Business"}]})
        config = run_tasks.task_config(plans[0], "business.json", bt.BusinessConfig)
        self.assertEqual((config.business, config.duration_hours), ("雑誌インタビュー", 12))
        for invalid in ({"business": "ミニライブ", "duration_hours": 12},
                        {"business": "TV出演", "duration_hours": "6"},
                        {"business": "ミニライブ", "gift": True}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                bt.BusinessConfig.from_params(invalid)


class FesAllocationTests(unittest.TestCase):
    POLICY = fa.TicketPolicy()

    def test_bulk_multiplies_demand_by_five(self):
        grade = gt.GradeConfig(runs_per_day=3, bulk=True)
        allocation = fa.Allocation.from_configs(None, grade, order=("GradeFes",))
        self.assertEqual(allocation.grade_demand(), 15)
        plan = fa.plan(allocation, observed=(20, 20), policy=self.POLICY)
        self.assertFalse(plan.refused)
        self.assertEqual(plan.total, 15)
        self.assertIn("over_allocated", fa.plan(fa.Allocation.from_configs(None, gt.GradeConfig(runs_per_day=5, bulk=True),
                                                                           order=("GradeFes",)), observed=(20, 20), policy=self.POLICY).warnings)  # 12-15: warning
        ok = fa.plan(fa.Allocation.from_configs(None, gt.GradeConfig(runs_per_day=3), order=("GradeFes",)),
                     observed=(20, 20), policy=self.POLICY)
        self.assertFalse(ok.refused)
        self.assertEqual(ok.grade, 3)

    def test_rehearsal_mode_plans_rehearsal_only(self):
        grade = gt.GradeConfig.from_params({"mode": "rehearsal", "runs_per_day": 2})
        allocation = fa.Allocation.from_configs(None, grade, order=("GradeFes",))
        self.assertEqual((allocation.grade_runs, allocation.rehearsal_runs), (0, 2))
        # Rehearsal was sampled 2026-10-11, so the plan no longer refuses it as unsampled.
        self.assertNotIn("rehearsal_not_sampled", fa.plan(allocation, policy=self.POLICY).errors)


def progress(*rows):
    return MatchProgress.from_dict({"cycle_id": "c1", "state": "ready", "stage_list_complete": True, "stages": [
        {"stage_id": f"A{a}-S{s}", "stage_order": order, "skip_available": skip} for a, s, order, skip in rows]})


class StageTargetTests(unittest.TestCase):
    def test_reward_table(self):
        self.assertEqual([n for n, a in mst.STAGE_REWARD.items() if a == "vo"], [1, 4, 13, 16, 19])
        self.assertEqual([n for n, a in mst.STAGE_REWARD.items() if a == "da"], [2, 5, 14, 17, 20])
        self.assertEqual([n for n, a in mst.STAGE_REWARD.items() if a == "vi"], [3, 6, 15, 18, 21])
        self.assertEqual(mst.attribute((2, 6)), "vi")
        self.assertIsNone(mst.attribute((1, 6)))       # stage 6 is in area 2: an inconsistent pair is unknown
        self.assertFalse(mst.REWARD_TABLE_VERIFIED)     # research table until native reward icons are sampled

    def test_latest_of_an_attribute_never_falls_back(self):
        p = progress((1, 1, 1, True), (2, 4, 4, True), (5, 13, 13, True), (5, 14, 14, True), (6, 16, 16, False))
        seen = {r.stage: r.skip_available for r in p.stages}
        self.assertEqual(mst.resolve("latest_vo", p.stages, seen), (None, "stage_reward_unverified"))
        self.assertEqual(mst.resolve("latest_vo", p.stages, seen, verified=True), (None, "latest_attribute_not_skippable"))
        self.assertEqual(mst.resolve("latest_da", p.stages, seen, verified=True), ((5, 14), None))
        self.assertEqual(mst.resolve("latest_vi", p.stages, seen, verified=True), (None, "attribute_stage_unavailable"))
        unseen = {**seen, (5, 14): False}
        self.assertEqual(mst.resolve("latest_da", p.stages, unseen, verified=True), (None, "latest_attribute_not_skippable"))
        with self.assertRaises(ValueError):
            mst.resolve("latest", p.stages, seen, verified=True)

    def test_planner_stops_on_the_unverified_table(self):
        p = progress((1, 1, 1, True), (1, 2, 2, True))
        planner = mt.SkipPlanner(mt.MatchConfig(stage="latest_vo", count=1, count_mode="fixed", sample_only=False), p)
        planner.seen = {(1, 1): True, (1, 2): True}
        decision = planner._choose(20)
        self.assertEqual((decision.kind, decision.outcome), ("abort", "stage_reward_unverified"))


class MigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = ui_schema.export_schema()

    LEGACY = {"schema_version": 1, "preset": "daily", "tasks": [
        {"name": "Shop", "enabled": True, "option": {"商店预算": "预算1000/保留100000", "商店跳过券": "Yes"}},
        {"name": "Training", "enabled": True, "option": {"训练每日一次": "No", "训练列表滚动": "4"}},
        {"name": "MatchSkip", "enabled": True, "option": {"Match关卡": "最新", "Match次数": "5"}},
        {"name": "GradeFes", "enabled": False, "option": {"Grade彩排次数": "2", "Grade每日次数": "1"}},
    ]}

    def test_python_migration(self):
        out = ui_schema.migrate_legacy_profile(self.schema, self.LEGACY)
        options = {t["name"]: t["option"] for t in out["tasks"]}
        self.assertEqual(options["Shop"], {"商店跳过券": "Yes"})
        self.assertEqual(options["Training"], {})
        self.assertEqual(options["MatchSkip"], {"Match关卡": "最新（全部关卡）", "Match次数": "5"})
        self.assertEqual(options["GradeFes"], {"Grade模式": "フェスリハーサル", "Grade每日次数": "2"})
        config = ui_schema.profile_to_run_config(self.schema, self.LEGACY)  # removed keys no longer fail the config
        shop = next(t for t in config["tasks"] if t["name"] == "Shop")
        self.assertNotIn("商店预算", shop.get("option", {}))
        zero = {**self.LEGACY, "tasks": [{"name": "GradeFes", "enabled": False, "option": {"Grade彩排次数": "0"}}]}
        self.assertEqual(ui_schema.migrate_legacy_profile(self.schema, zero)["tasks"][0]["option"], {})

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_js_migration_mirrors_python(self):
        script = (
            "globalThis.HTMLElement ||= class {}; globalThis.customElements ||= { define() {}, get() { return null; } };"
            "const { migrateLegacyProfile } = await import('./ui/components/store.js');"
            "const { readFileSync } = await import('node:fs');"
            "const schema = JSON.parse(readFileSync('ui/fixtures/schema.json', 'utf8'));"
            f"const legacy = {json.dumps(self.LEGACY, ensure_ascii=False)};"
            "console.log(JSON.stringify(migrateLegacyProfile(schema, legacy)));")
        result = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT, capture_output=True, text=True,
                                encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), ui_schema.migrate_legacy_profile(self.schema, self.LEGACY))


@unittest.skipUnless(shutil.which("node"), "node not installed")
class UiControlTests(unittest.TestCase):
    PRELUDE = (
        "import './tests/fixtures/ui/fake_dom.mjs';"
        "globalThis.HTMLElement ||= class {}; globalThis.customElements ||= { define() {}, get() { return null; } };"
        "const { readFileSync } = await import('node:fs');"
        "const of = await import('./ui/components/option-field.js');"
        "const d = await import('./ui/components/display.js');"
        "const tp = await import('./ui/components/task-panel.js');"
        "const { fesPlan } = await import('./ui/components/fes-plan.js');"
        "const { profileFromPreset } = await import('./ui/components/store.js');"
        "const schema = JSON.parse(readFileSync('ui/fixtures/schema.json', 'utf8'));"
        "const annotations = JSON.parse(readFileSync('ui/annotations.json', 'utf8'));"
        "const state = { schema, annotations, prefs: {}, run: { active: false }, taskStatus: {}, expanded: [] };"
        "const task = (n) => schema.tasks.find((t) => t.name === n);"
        "const find = (el, pred) => { if (pred(el)) return el; for (const c of el.childNodes || []) { const f = find(c, pred); if (f) return f; } return null; };"
        "const all = (el, pred, out = []) => { if (pred(el)) out.push(el); for (const c of el.childNodes || []) all(c, pred, out); return out; };"
        "const cls = (el, name) => (el.attributes?.class || '').split(' ').includes(name);")

    def run_js(self, body):
        result = subprocess.run(["node", "--input-type=module", "-e", self.PRELUDE + body], cwd=ROOT, capture_output=True,
                                text=True, encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout.strip().splitlines()[-1])

    def test_stepper_sequence_and_keyboard(self):
        out = self.run_js(
            "const seq = of.stepSequence(schema.options['Match次数'].cases);"
            "const changes = [];"
            "const field = of.optionField({ state, key: 'Match次数', value: '20', disabled: false, onChange: (v) => changes.push(v), focusKey: 'k' });"
            "const spin = find(field, (n) => n.attributes?.role === 'spinbutton');"
            "for (const key of ['ArrowUp', 'ArrowDown', 'PageDown', 'Home', 'End']) spin.listeners.keydown[0]({ key, preventDefault() {} });"
            "spin.listeners.click[0]();"
            "const edit1 = spin.childNodes[0]; edit1.value = '12';"
            "edit1.listeners.keydown[0]({ key: 'Enter', preventDefault() {}, stopPropagation() {} });"
            "spin.listeners.click[0]();"
            "const edit2 = spin.childNodes[0]; edit2.value = '99'; edit2.listeners.blur[0]();"
            "spin.listeners.click[0]();"
            "const edit3 = spin.childNodes[0]; edit3.value = '3'; edit3.listeners.keydown[0]({ key: 'Escape', preventDefault() {}, stopPropagation() {} });"
            "const chips = all(field, (n) => cls(n, 'chip')).map((c) => [c.textContent, c.attributes['aria-pressed']]);"
            "const g1 = of.optionField({ state, key: 'Grade每日次数', value: '1', disabled: false, onChange() {}, focusKey: 'g' });"
            "const minus = find(g1, (n) => n.attributes?.['aria-label'] === '减少');"
            "console.log(JSON.stringify({ seq, changes, chips, kind: field.attributes.class, valuenow: spin.attributes['aria-valuenow'],"
            " minusDisabled: 'disabled' in minus.attributes, tab: minus.attributes.tabindex, editTag: edit1.tagName,"
            " step: [of.stepValue(seq, '1', -1), of.stepValue(seq, '20', 1), of.stepValue(seq, 'x', 1)] }));")
        self.assertEqual(out["seq"], [str(n) for n in range(1, 21)] + ["全部用完"])
        self.assertEqual(out["changes"], ["全部用完", "19", "15", "1", "全部用完", "12"])
        self.assertEqual(out["editTag"], "INPUT")
        self.assertEqual(out["chips"], [["1", "false"], ["5", "false"], ["10", "false"], ["20", "true"], ["全部", "false"]])
        self.assertIn("kind-stepper", out["kind"])
        self.assertEqual(out["valuenow"], "20")
        self.assertTrue(out["minusDisabled"])
        self.assertEqual(out["tab"], "-1")          # −/+ are pointer helpers; the spinbutton is the keyboard control
        self.assertEqual(out["step"], ["1", "全部用完", "2"])

    def test_stage_target_quick_and_custom(self):
        out = self.run_js(
            "const changes = [];"
            "const quick = of.optionField({ state, key: 'Match关卡', value: '最新（全部关卡）', disabled: false, onChange: (v) => changes.push(v), focusKey: 's' });"
            "const radios = all(quick, (n) => n.attributes?.role === 'radio');"
            "radios[1].listeners.click[0]();"
            "const custom = of.optionField({ state, key: 'Match关卡', value: 'エリア2 ステージ6', disabled: false, onChange() {}, focusKey: 's' });"
            "const tabs = all(custom, (n) => cls(n, 'stage-area-tab'));"
            "const activeStages = () => all(custom, (n) => cls(n, 'stage-grid')).flatMap((g) => all(g, (n) => n.attributes?.role === 'radio'));"
            "const grid2 = activeStages();"
            "const chosen = grid2.filter((o) => o.attributes['aria-checked'] === 'true').map((o) => [find(o, (n) => cls(n, 'stage-num')).textContent, find(o, (n) => cls(n, 'stage-reward'))?.textContent, o.attributes.title]);"
            "let total = 0;"
            "for (const t of tabs) { t.listeners.click[0](); total += activeStages().length; }"
            "tabs[0].listeners.click[0]();"
            "const grid1 = activeStages().map((o) => find(o, (n) => cls(n, 'stage-num')).textContent);"
            "console.log(JSON.stringify({ labels: radios.map((r) => [r.textContent, r.attributes['aria-checked']]), changes,"
            " quickSelect: !!find(quick, (n) => n.tagName === 'SELECT') || !!find(quick, (n) => cls(n, 'stage-grid')),"
            " tabLabels: tabs.map((t) => [t.textContent, t.attributes['aria-selected']]), area2Count: grid2.length, total, grid1,"
            " anySelect: !!find(custom, (n) => n.tagName === 'SELECT'), chosen,"
            " customChecked: all(custom, (n) => n.attributes?.role === 'radio' && cls(n, 'segment')).map((r) => r.attributes['aria-checked']),"
            " visibleHint: !!find(quick, (n) => cls(n, 'field-hint')),"
            " hint: all(quick, (n) => n.attributes?.title).map((n) => n.attributes.title).join('|') }));")
        self.assertEqual(out["labels"], [["最新", "true"], ["自定义", "false"]])
        self.assertEqual(out["changes"], ["エリア1 ステージ1"])
        self.assertFalse(out["quickSelect"])
        self.assertEqual([t[0] for t in out["tabLabels"]], ["1", "2", "3", "4", "5", "6", "7", "EX"])
        self.assertEqual(out["tabLabels"][1], ["2", "true"])
        self.assertEqual(out["area2Count"], 3)
        self.assertEqual(out["total"], 25)                            # 25 stages across areas 1..7 + EX
        self.assertEqual(out["grid1"], ["1-1", "1-2", "1-3"])
        self.assertFalse(out["anySelect"])                            # no dropdown
        self.assertEqual(out["chosen"], [["2-6", "Vi 道具", "2-6 · Vi 道具"]])
        self.assertEqual(out["customChecked"], ["false", "true"])
        self.assertIn("跳过列表里最靠后的一关", out["hint"])     # 2026-10-24: the explanation is a tooltip, not a line
        self.assertFalse(out["visibleHint"])

    def test_auto_unit_grid_and_book_visibility(self):
        # Compact ◀ ユニットN ▶ bar + expandable 1–10 / 11–20 grid across W.I.N.G. / Auto / Match / Grade / Collabo;
        # 「将覆盖ユニットN」 badge stays under 自动编队.
        out = self.run_js(
            "const picked = [];"
            "const field = (siblings) => of.optionField({ state, key: 'Auto编队', value: 'ユニット20', disabled: false, onChange: (v) => picked.push(v),"
            " focusKey: 'u', siblings });"
            "const auto = field({ 'Auto编队来源': '自动编队' }), unit = field({ 'Auto编队来源': '指定ユニット' });"
            "const trigger = find(auto, (n) => cls(n, 'unit-picker-trigger'));"
            "const collapsedExpanded = trigger.attributes['aria-expanded'];"
            "const collapsedText = find(trigger, (n) => cls(n, 'unit-picker-val')).textContent;"
            "trigger.listeners.click[0]();"
            "const openExpanded = find(auto, (n) => cls(n, 'unit-picker-trigger')).attributes['aria-expanded'];"
            "const pills = all(auto, (n) => n.attributes?.role === 'radio');"
            "const on = pills.filter((p) => p.attributes['aria-checked'] === 'true').map((p) => [p.textContent, p.attributes.title]);"
            "const prevBtn = find(auto, (n) => n.attributes?.['aria-label'] === '上一个编队');"
            "prevBtn.listeners.click[0]();"
            "const afterPrevExpanded = find(auto, (n) => cls(n, 'unit-picker-trigger')).attributes['aria-expanded'];"
            "const vis = (option) => d.visibleOptions(state, task('WeeklyProduce'), { name: 'WeeklyProduce', option });"
            "console.log(JSON.stringify({ kind: auto.attributes.class, collapsedExpanded, collapsedText, openExpanded, afterPrevExpanded,"
            " n: pills.length, on, picked, badge: find(auto, (n) => cls(n, 'team-overwrite'))?.textContent ?? null,"
            " noBadge: !find(unit, (n) => cls(n, 'team-overwrite')), select: !!find(auto, (n) => n.tagName === 'SELECT'),"
            " wing: vis({}), step: vis({ 'Auto核对剧本': 'S.T.E.P.' }) }));")
        self.assertIn("kind-units", out["kind"])
        self.assertEqual((out["collapsedExpanded"], out["collapsedText"], out["openExpanded"], out["afterPrevExpanded"]),
                         ("false", "编队 20", "true", "false"))
        self.assertEqual(out["n"], 20)
        self.assertEqual(out["on"], [["20", "编队 20"]])
        self.assertEqual(out["picked"], ["ユニット19"])
        self.assertEqual(out["badge"], "将覆盖编队 20")
        self.assertTrue(out["noBadge"])
        self.assertFalse(out["select"])
        self.assertNotIn("Auto带书", out["wing"])
        self.assertIn("Auto带书", out["step"])
        self.assertNotIn("Auto核对ユニット名", out["step"])
        weekly = json.loads((ROOT / "assets" / "tasks" / "weekly_produce.json").read_text(encoding="utf-8"))["option"]
        cases = [c["name"] for c in weekly["Auto育成方針"]["cases"]]
        self.assertEqual(cases, ["自动", "Vocal", "Dance", "Visual"])

    def test_legacy_team_values_still_select_the_same_teams(self):
        out = self.run_js(
            "const { sanitizeProfile, profileToRunConfig } = await import('./ui/components/store.js');"
            "const teams = [['AutoProduce', 'Produce编队槽位', 'unit20'], ['GradeFes', 'Grade编队', 'ユニット20'],"
            " ['MatchSkip', 'Match编队', 'ユニット9'], ['CollaboFes', 'Collabo编队', 'ユニット8'],"
            " ['WeeklyProduce', 'Auto编队', 'ユニット19'], ['WeeklyProduce', 'Auto编队来源', '指定ユニット']];"
            "const tasks = [...new Set(teams.map(([name]) => name))].map((name) => ({ name, enabled: true,"
            " option: Object.fromEntries(teams.filter(([t]) => t === name).map(([, key, value]) => [key, value])) }));"
            "const profile = sanitizeProfile(schema, { schema_version: 1, tasks });"
            "const sent = profileToRunConfig(schema, profile);"
            "console.log(JSON.stringify(teams.map(([name, key]) => {"
            " const saved = profile.tasks.find((task) => task.name === name).option[key];"
            " return [saved, sent.tasks.find((task) => task.name === name).option[key], d.caseLabel(state, key, saved)]; })));")
        self.assertEqual(out, [
            ["unit20", "unit20", "编队 20"],
            ["ユニット20", "ユニット20", "编队 20"],
            ["ユニット9", "ユニット9", "编队 9"],
            ["ユニット8", "ユニット8", "编队 8"],
            ["ユニット19", "ユニット19", "编队 19"],
            ["指定ユニット", "指定ユニット", "指定编队"],
        ])

    def test_task_layouts_and_visible_settings(self):
        out = self.run_js(
            "const profile = profileFromPreset(schema, 'daily');"
            "const s = { ...state, profile };"
            "const entry = (n) => profile.tasks.find((t) => t.name === n);"
            "const vis = (n) => d.visibleOptions(s, task(n), entry(n));"
            "console.log(JSON.stringify({ training: vis('Training'), match: vis('MatchSkip'), grade: vis('GradeFes'), shop: vis('Shop').includes('商店预算'),"
            " matchGroups: tp.optionGroups(s, task('MatchSkip'), entry('MatchSkip')).length,"
            " gradeGroups: tp.optionGroups(s, task('GradeFes'), entry('GradeFes')).length,"
            " ticket: of.optionField({ state: s, key: '训练券', value: 'ブロンズトレーニングチケット', disabled: false, onChange() {}, focusKey: 't' }).textContent,"
            " qty: (() => { const f = of.optionField({ state: s, key: '训练数量', value: '1', disabled: false, onChange() {}, focusKey: 'q' });"
            " return [f.textContent, ...all(f, (n) => n.attributes?.title).map((n) => n.attributes.title)].join('|'); })() }));")
        self.assertEqual(out["training"], ["训练卡", "训练券", "训练数量"])
        self.assertEqual(out["match"][:5], ["Match推进", "Match编队", "Match失败重试", "Match关卡", "Match次数"])
        # Both Grade and rehearsal are supported; only unimplemented bulk/recovery controls stay hidden.
        # 2026-10-26 (user: 勾选即同意): the Grade tick is the 参加权 consent, so its switch is hidden too.
        self.assertEqual(out["grade"][:4], ["Grade模式", "Grade难度", "Grade五倍消耗", "Grade每日次数"])
        for hidden in ("Grade使用参加权", "Grade采样每日上限"):
            self.assertNotIn(hidden, out["grade"])
        for hidden in ("Match使用参加权", "Match只采样"):
            self.assertNotIn(hidden, out["match"])
        # 2026-12-02: the recovery-ticket settings are player options now (no longer developer-only)
        self.assertIn("Grade回复券", out["grade"])
        self.assertIn("Match回复券", out["match"])
        self.assertFalse(out["shop"])
        self.assertEqual((out["matchGroups"], out["gradeGroups"]), (0, 0))
        self.assertEqual(out["ticket"], "训练券铜银金")
        self.assertIn("1", out["qty"])

    def test_optional_spend_visibility_and_costs(self):
        out = self.run_js("""
            const check = (name, key, option) => {
              const entry = {name, enabled: true, option};
              const s = {...state, profile: { tasks: [entry] }};
              return [d.visibleOptions(s, task(name), entry).includes(key), d.costLine(s, name),
                      name === 'AutoProduce' ? d.wingRunBar(s).sub : null];
            };
            const wing = opt => check('AutoProduce', 'Produce再抽选', opt);
            const tickets = ['Grade','Match'].map(k => {
              const opt = k+'回复券', cap = opt+'上限', name = k === 'Match' ? 'MatchSkip' : 'GradeFes';
              return [check(name, cap, {}), check(name, cap, {[opt]: 'Yes', [cap]: '2'})];
            });
            console.log(JSON.stringify({tickets, defaultWing: wing({}), on: wing({Produce再抽选:'Yes'}),
              off: wing({Produce再抽选:'Yes', Produce报酬读取:'No'}),
              halo: wing({Produce再抽选:'Yes', Produce剧本:'say "Halo"'})}));
        """)
        self.assertTrue(out["defaultWing"][0])
        self.assertTrue(out["on"][0])
        self.assertFalse(out["halo"][0])
        self.assertFalse(out["off"][0])
        for i in (1, 2):
            self.assertIn("30 或 90", out["on"][i])
            for mode in ("defaultWing", "halo", "off"):
                self.assertNotIn("再抽", out[mode][i])
        for off, on in out["tickets"]:
            self.assertFalse(off[0])
            self.assertNotIn("回复券", off[1])
            self.assertTrue(on[0])
            self.assertIn("回复券最多 2 张", on[1])

    def test_fes_plan_mirrors_bulk_and_mode(self):
        out = self.run_js(
            "const profile = profileFromPreset(schema, 'daily');"
            "const grade = profile.tasks.find((t) => t.name === 'GradeFes');"
            "grade.enabled = true; grade.option = { ...grade.option, 'Grade使用参加权': 'Yes', 'Grade每日次数': '3', 'Grade五倍消耗': 'Yes' };"
            "const bulk = fesPlan({ ...state, profile });"
            "grade.option = { ...grade.option, 'Grade五倍消耗': 'No', 'Grade模式': 'フェスリハーサル' };"
            "const rehearsal = fesPlan({ ...state, profile });"
            "console.log(JSON.stringify({ bulk: [bulk.errors, bulk.summary], rehearsal: [rehearsal.errors, rehearsal.grade, rehearsal.rehearsal] }));")
        self.assertEqual(out["bulk"][0], [])
        self.assertIn("Grade 3×5", out["bulk"][1])
        self.assertEqual(out["rehearsal"], [[], 0, 3])

    FES_SETUP = (
        "const { fesLimit, clampFesProfile } = await import('./ui/components/fes-limits.js');"
        "const { sanitizeProfile } = await import('./ui/components/store.js');"
        "const setup = (grade, match = null) => {"
        " const profile = profileFromPreset(schema, 'daily');"
        " const g = profile.tasks.find((t) => t.name === 'GradeFes'); const m = profile.tasks.find((t) => t.name === 'MatchSkip');"
        " g.enabled = !!grade; Object.assign(g.option, grade || {}); m.enabled = !!match; Object.assign(m.option, match || {});"
        " state.profile = profile; return profile; };"
        "const lim = (task, key) => fesLimit(state, task, key)?.max;")

    def test_fes_limits_link_counts_and_reserves(self):
        """Rights used + reserve <= 20; 五倍消耗 makes each play 5 rights; Match 次数 counts toward the same pool."""
        out = self.run_js(self.FES_SETUP +
            "setup({ 'Grade每日次数': '20' });"
            "const a = [lim('GradeFes', 'Grade参加权保留'), lim('GradeFes', 'Grade每日次数')];"
            "setup({ 'Grade每日次数': '3', 'Grade参加权保留': '5' });"
            "const b = [lim('GradeFes', 'Grade每日次数'), lim('GradeFes', 'Grade参加权保留')];"
            "setup({ 'Grade每日次数': '2', 'Grade五倍消耗': 'Yes' });"
            "const c = [lim('GradeFes', 'Grade每日次数'), lim('GradeFes', 'Grade参加权保留')];"
            "setup({ 'Grade每日次数': '1', 'Grade五倍消耗': 'Yes', 'Grade参加权保留': '5' });"
            "const dd = lim('GradeFes', 'Grade每日次数');"
            "setup({ 'Grade每日次数': '1', 'Grade五倍消耗': 'Yes' }, { 'Match次数': '10' });"
            "const e = [lim('GradeFes', 'Grade每日次数'), lim('MatchSkip', 'Match次数'), lim('MatchSkip', 'Match参加权保留')];"
            "setup({ 'Grade每日次数': '1', 'Grade五倍消耗': 'Yes' }, { 'Match次数': '全部用完', 'Match参加权保留': '2' });"
            "const f = [lim('GradeFes', 'Grade每日次数'), lim('MatchSkip', 'Match次数'), lim('GradeFes', 'Grade参加权保留')];"
            "setup(null);"
            "const g = [lim('GradeFes', 'Grade每日次数'), lim('GradeFes', 'Grade参加权保留'), fesLimit(state, 'GradeFes', 'Grade难度')];"
            "console.log(JSON.stringify({ a, b, c, d: dd, e, f, g }));")
        self.assertEqual(out["a"], [0, 20])        # 20 plays -> reserve at most 0
        self.assertEqual(out["b"], [15, 17])       # reserve 5 -> at most 15 plays; 3 plays leave up to 17 reserve
        self.assertEqual(out["c"], [4, 10])        # 五倍消耗: floor(20 / 5) plays; 2 plays x 5 -> reserve up to 10
        self.assertEqual(out["d"], 3)              # reserve 5 -> floor(15 / 5)
        self.assertEqual(out["e"], [2, 15, 5])     # Match 10 leaves floor(10 / 5); Grade 5 leaves 15 for Match; reserve <= 20 - 15
        self.assertEqual(out["f"], [3, 13, 15])    # 全部用完 counts as 0 fixed; reserve 2 -> floor(18 / 5)
        self.assertEqual(out["g"], [20, 19, None])  # a task that is not ticked, edited alone, still bounds itself to the pool

    def test_stepper_hides_steps_above_the_limit_and_greys_the_plus(self):
        out = self.run_js(
            "const changes = [];"
            "const f = of.optionField({ state, key: 'Grade每日次数', value: '15', disabled: false, onChange: (v) => changes.push(v), focusKey: 'k', limit: { max: 15, reason: '使用数量与保留合计不超过 20' } });"
            "const spin = find(f, (n) => n.attributes?.role === 'spinbutton');"
            "const plus = find(f, (n) => n.attributes?.['aria-label'] === '增加');"
            "spin.listeners.keydown[0]({ key: 'End', preventDefault() {} });"
            "const chips = all(f, (n) => cls(n, 'chip')).map((c) => c.textContent);"
            "const free = of.optionField({ state, key: 'Grade每日次数', value: '15', disabled: false, onChange() {}, focusKey: 'k2' });"
            "const reserve = of.optionField({ state, key: 'Grade参加权保留', value: '0', disabled: false, onChange() {}, focusKey: 'k3', limit: { max: 0, reason: 'x' } });"
            "console.log(JSON.stringify({ max: spin.attributes['aria-valuemax'], plusDisabled: 'disabled' in plus.attributes, tip: plus.attributes.title,"
            " changes, chips, freeMax: find(free, (n) => n.attributes?.role === 'spinbutton').attributes['aria-valuemax'],"
            " reserveKind: reserve.attributes.class, reserveBtns: all(reserve, (n) => cls(n, 'stepper-btn')).map((b) => 'disabled' in b.attributes) }));")
        self.assertEqual(out["max"], "15")
        self.assertTrue(out["plusDisabled"])
        self.assertIn("已到上限", out["tip"])
        self.assertEqual(out["changes"], [])        # End stays at the limit: nothing to change
        self.assertNotIn("20", out["chips"])
        self.assertEqual(out["freeMax"], "20")
        self.assertIn("kind-stepper", out["reserveKind"])
        self.assertEqual(out["reserveBtns"], [True, True])   # at 0 with max 0: both ends greyed

    def test_bulk_limit_offers_every_allowed_play_count(self):
        """2026-12-02: with 五倍消耗 the limit is 4 plays; the quick chips list 1, 2, 3, 4 (not only the preset 1 and 3)."""
        out = self.run_js(
            "const f = (max) => all(of.optionField({ state, key: 'Grade每日次数', value: '1', disabled: false, onChange() {}, focusKey: 'k', limit: { max, reason: 'x' } }),"
            " (n) => cls(n, 'chip')).map((c) => c.textContent);"
            "console.log(JSON.stringify({ four: f(4), three: f(3), many: f(15), free: all(of.optionField({ state, key: 'Grade每日次数', value: '1', disabled: false, onChange() {}, focusKey: 'k2' }), (n) => cls(n, 'chip')).map((c) => c.textContent) }));")
        self.assertEqual(out["four"], ["1", "2", "3", "4"])
        self.assertEqual(out["three"], ["1", "2", "3"])
        self.assertEqual(out["many"], ["1", "3", "5", "10"])
        self.assertEqual(out["free"], ["1", "3", "5", "10", "20"])

    def test_old_and_imported_values_are_clamped_to_the_pool(self):
        out = self.run_js(self.FES_SETUP +
            "const opt = (profile, name) => profile.tasks.find((t) => t.name === name).option;"
            "const a = clampFesProfile(schema, setup({ 'Grade每日次数': '20', 'Grade参加权保留': '5' }));"
            "const b = clampFesProfile(schema, setup({ 'Grade每日次数': '20', 'Grade五倍消耗': 'Yes' }));"
            "const c = clampFesProfile(schema, setup({ 'Grade每日次数': '2', 'Grade五倍消耗': 'Yes', 'Grade参加权保留': '19' }));"
            "const dd = clampFesProfile(schema, setup({ 'Grade每日次数': '8' }, { 'Match次数': '15', 'Match参加权保留': '1' }));"
            "const ok = setup({ 'Grade每日次数': '4', 'Grade五倍消耗': 'Yes' });"
            "const same = clampFesProfile(schema, ok) === ok;"
            "const off = setup({ 'Grade每日次数': '20', 'Grade参加权保留': '10' }); off.tasks.find((t) => t.name === 'GradeFes').enabled = false;"
            "const untouched = clampFesProfile(schema, off) === off;"
            "const vhGrade = clampFesProfile(schema, setup({ 'Grade难度': 'Very Hard' }));"
            "const vhReh = clampFesProfile(schema, setup({ 'Grade难度': 'Very Hard', 'Grade模式': 'フェスリハーサル' }));"
            "const stored = JSON.parse(JSON.stringify(setup({ 'Grade每日次数': '20', 'Grade五倍消耗': 'Yes', 'Grade使用参加权': 'Yes' })));"
            "const loaded = sanitizeProfile(schema, stored, 'daily');"
            "const legacy = sanitizeProfile(schema, { schema_version: 1, preset: 'daily', tasks: [{ name: 'GradeFes', enabled: true, option: { 'Grade一次消耗': '3', 'Grade每日次数': '2' } }] }, 'daily');"
            "console.log(JSON.stringify({ a: opt(a, 'GradeFes'), b: opt(b, 'GradeFes'), c: opt(c, 'GradeFes'), d: [opt(dd, 'GradeFes'), opt(dd, 'MatchSkip')], same, untouched,"
            " vhGrade: opt(vhGrade, 'GradeFes')['Grade难度'], vhReh: opt(vhReh, 'GradeFes')['Grade难度'], loaded: opt(loaded, 'GradeFes'), legacy: opt(legacy, 'GradeFes') }));")
        self.assertEqual((out["a"]["Grade每日次数"], out["a"]["Grade参加权保留"]), ("15", "5"))   # the use gives way, the reserve stays
        self.assertEqual(out["b"]["Grade每日次数"], "4")
        self.assertEqual((out["c"]["Grade每日次数"], out["c"]["Grade参加权保留"]), ("1", "15"))   # 1 play x 5 -> reserve at most 15
        self.assertEqual(out["d"][0]["Grade每日次数"], "4")      # Grade (runs first) gives way: 20 - reserve 1 - Match 15
        self.assertEqual(out["d"][1]["Match次数"], "15")
        self.assertTrue(out["same"])
        self.assertTrue(out["untouched"])                         # a task that is not ticked does not constrain
        self.assertEqual((out["vhGrade"], out["vhReh"]), ("Hard", "Very Hard"))
        self.assertEqual(out["loaded"]["Grade每日次数"], "4")
        self.assertNotIn("Grade一次消耗", out["legacy"])         # the removed option is dropped; the count is kept
        self.assertEqual(out["legacy"]["Grade每日次数"], "2")

    def test_very_hard_is_a_rehearsal_only_choice_with_an_event_tag(self):
        out = self.run_js(
            "const names = (mode) => d.visibleCases(state, 'Grade难度', 'Hard', { 'Grade模式': mode }).map((c) => c.name);"
            "const field = of.optionField({ state, key: 'Grade难度', value: 'Hard', disabled: false, onChange() {}, focusKey: 'k',"
            " siblings: { 'Grade模式': 'フェスリハーサル' } });"
            "const formal = of.optionField({ state, key: 'Grade难度', value: 'Hard', disabled: false, onChange() {}, focusKey: 'k',"
            " siblings: { 'Grade模式': 'グレードフェス' } });"
            "const tags = all(field, (n) => cls(n, 'chip-tag')).map((t) => [t.textContent, t.attributes.title]);"
            "console.log(JSON.stringify({ formal: names('グレードフェス'), rehearsal: names('フェスリハーサル'), noSiblings: d.visibleCases(state, 'Grade难度', 'Hard').length,"
            " tags, chips: all(field, (n) => cls(n, 'segment')).length, formalChips: all(formal, (n) => cls(n, 'segment')).length,"
            " kinds: [field.attributes.class, formal.attributes.class],"
            " bulk: of.optionControlKind(schema.options['Grade五倍消耗'], schema.options['Grade五倍消耗'].cases, { labels: ['Yes', 'No'] }) }));")
        self.assertEqual(out["formal"], ["Easy", "Normal", "Hard"])
        self.assertEqual(out["rehearsal"], ["Easy", "Normal", "Hard", "Very Hard"])
        self.assertEqual(out["noSiblings"], 4)
        self.assertEqual(out["tags"], [["活动", "只在活动期间出现，平时改打 Hard"]])
        self.assertEqual((out["chips"], out["formalChips"]), (4, 3))
        self.assertTrue(all("kind-segmented" in k for k in out["kinds"]))   # one style for 彩排 and Grade Fes
        self.assertEqual(out["bulk"], "switch")

    def test_grade_runs_toggles_and_business_rows(self):
        """Grade daily targets match the runtime range (1–20); 自动演出/倍速 are toggles
        that keep their case names; 营业 shows 「收取后」 and duration without a team field; 任务奖励/礼物箱 hide their 关闭 case."""
        out = self.run_js(
            "const changes = [];"
            "const runs = of.optionField({ state, key: 'Grade每日次数', value: '1', disabled: false, onChange() {}, focusKey: 'r' });"
            "const spin = find(runs, (n) => n.attributes?.role === 'spinbutton');"
            "const live = of.optionField({ state, key: 'Grade自动演出', value: '开启', disabled: false, onChange: (v) => changes.push(v), focusKey: 'l' });"
            "const sw = find(live, (n) => n.attributes?.role === 'switch');"
            "sw.listeners.click[0]();"
            "const off = of.optionField({ state, key: 'Grade自动演出', value: '关闭', disabled: false, onChange: (v) => changes.push(v), focusKey: 'l' });"
            "find(off, (n) => n.attributes?.role === 'switch').listeners.click[0]();"
            "const speed = of.optionField({ state, key: 'Grade倍速', value: '保持', disabled: false, onChange: (v) => changes.push(v), focusKey: 'v' });"
            "find(speed, (n) => n.attributes?.role === 'switch').listeners.click[0]();"
            "const e = { enabled: true, option: {} };"
            "console.log(JSON.stringify({ max: spin.attributes['aria-valuemax'], checked: sw.attributes['aria-checked'], changes,"
            " business: d.visibleOptions(state, task('Business'), e), missions: d.visibleOptions(state, task('MissionsClaim'), e),"
            " present: d.visibleCases(state, 'プレゼント领取', undefined).map((c) => c.name),"
            " devBusiness: d.visibleOptions({ ...state, prefs: { developer: true } }, task('Business'), e).length }));")
        self.assertEqual(out["max"], "20")
        self.assertEqual(out["checked"], "true")
        self.assertEqual(out["changes"], ["关闭", "开启", "开启"])
        self.assertEqual(out["business"], ["营业收取后", "营业内容"])
        self.assertEqual(out["missions"], ["任务奖励领取"])         # 2026-10-15: デイリー+ウィークリー / 仅デイリー choice
        self.assertNotIn("关闭", out["present"])
        self.assertEqual(out["devBusiness"], 5)

    def test_rows_have_no_right_side_item_icon(self):
        panel = (ROOT / "ui" / "components" / "task-panel.js").read_text(encoding="utf-8")
        self.assertNotIn("itemIcon(", panel)
        self.assertIn("const tail = status?.status ? statusPill(status.status)", panel)

    def test_match_stepper_all_mode_never_renders_null_text(self):
        out = self.run_js(
            "const allField = of.optionField({ state, key: 'Match次数', value: '全部用完', disabled: false, onChange() {}, focusKey: 'mc' });"
            "const numField = of.optionField({ state, key: 'Match次数', value: '5', disabled: false, onChange() {}, focusKey: 'mn' });"
            "const spinText = (root) => find(root, (n) => n.attributes?.role === 'spinbutton')?.textContent;"
            "console.log(JSON.stringify({ all: spinText(allField), num: spinText(numField) }));")
        self.assertEqual(out["all"], "全部")
        self.assertEqual(out["num"], "5")


class ShopIconTests(unittest.TestCase):
    def test_every_other_goods_entry_names_its_own_item(self):
        annotations = json.loads((ROOT / "ui" / "annotations.json").read_text(encoding="utf-8"))
        from tools import ui_game_assets as build
        items = {k: v["item"] for k, v in annotations["options"].items() if k.startswith("商店其他·")}
        self.assertEqual(len(items), 25)
        self.assertEqual(len(set(items.values())), 25)         # one icon per goods, no shared placeholder
        game_assets = (ROOT / "ui" / "components" / "game-assets.js").read_text(encoding="utf-8")
        pinned = set(build.TILE_ITEMS) | set(build.ATLAS_ITEMS)
        for key, item in items.items():
            self.assertTrue(item in pinned or f"  {item}: {{" in game_assets, (key, item))
        self.assertGreaterEqual(sum(item in pinned for item in items.values()), 15)


if __name__ == "__main__":
    unittest.main()
