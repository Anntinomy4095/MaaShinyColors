"""Invariant: a setting the player can change reaches the run, on every layer it passes.

Panel profile -> run config -> launcher -> Pipeline override / W.I.N.G. run options. Every case of every option is tried,
so a new option that one layer forgets fails here without a test of its own."""
from __future__ import annotations

import contextlib
import dataclasses
import functools
import io
import json
import unittest
from unittest import mock

from agent.core import wing_nav
from tools import run_tasks, ui_schema, ui_wing

SCHEMA = ui_schema.export_schema()
TEAM = {"ProduceP卡": "1040010010", "ProduceS卡1": "2040020010", "ProduceS卡2": "2040030010",
        "ProduceS卡3": "2040040010", "ProduceS卡4": "2040050010", "Produce客串": "2040060010"}
# Cases that only matter together with something else: (option, case or None for all) -> what it needs.
CONDITIONAL = {("Produce大富豪", "关"): "自动 already does not play without a rated recommendation",
               ("Produce核对上次编队", "No"): "needs an earlier team snapshot",
               ("Halo带书", "按目标自动"): "needs book goals; without any it is the default",
               ("Halo带书", "ノウハウ页指定"): "needs a book saved on that page (the user's own data)",
               ("Produce剧本", 'say "Halo"'): "the base case of its own round"}


def task(name):
    return next(t for t in SCHEMA["tasks"] if t["name"] == name)


def other_cases(name):
    for key in task(name)["options"]:
        spec = SCHEMA["options"][key]
        if spec["type"] != "input":
            yield from ((key, c["name"]) for c in spec["cases"] if c["name"] != spec["default_case"])


def profile(name, option):
    return {"tasks": [{"name": name, "enabled": True, "option": option}]}


class Ledger:
    def __getattr__(self, _name):
        return lambda *args, **kwargs: None


def wing_config(option):
    config, _info = ui_wing.wing_run_config(SCHEMA, profile("AutoProduce", {**TEAM, **option}), allow_produce_spend=True,
                                            proposal={}, snapshot={}, ledger=Ledger(),
                                            memory_file=ui_wing.MEMORY_FILE.parent / "missing.json")
    return config


def setUpModule():
    # one parsed interface instead of one per conversion; the "unknown case" notes of the launcher are not test output
    for context in (mock.patch.object(run_tasks, "load_interface", functools.lru_cache(run_tasks.load_interface)),
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())):
        unittest.enterModuleContext(context)


class DailyOptionTests(unittest.TestCase):
    def test_every_case_of_every_option_changes_the_plan(self):
        interface = run_tasks.load_interface()

        def plan(name, option):
            config = ui_schema._profile_to_run_config(SCHEMA, profile(name, option))
            return [p.pipeline_override for p in run_tasks.plan_tasks(interface, config)], config.get("allow_spend")

        for name in (t["name"] for t in SCHEMA["tasks"] if not t["ui"].get("own_run")):
            base = plan(name, {})
            for key, case in other_cases(name):
                if not SCHEMA["options"][key].get("ui_only"):
                    with self.subTest(task=name, option=key, case=case):
                        self.assertNotEqual(plan(name, {key: case}), base)

    def test_a_case_that_no_longer_exists_means_the_default_not_off(self):
        for name in (t["name"] for t in SCHEMA["tasks"] if not t["ui"].get("own_run")):
            for key in task(name)["options"]:
                if SCHEMA["options"][key]["type"] != "input":
                    with self.subTest(task=name, option=key):
                        self.assertEqual(ui_schema.profile_to_run_config(SCHEMA, profile(name, {key: "已删除的选项"})),
                                         ui_schema.profile_to_run_config(SCHEMA, profile(name, {})))


class WingOptionTests(unittest.TestCase):
    def test_every_case_of_every_option_changes_the_run(self):
        for scenario, other in (("W.I.N.G.", "Halo"), ('say "Halo"', None)):
            base_option = {"Produce剧本": scenario}
            base = wing_config(base_option)
            for key, case in other_cases("AutoProduce"):
                if (key, case) in CONDITIONAL or (other and key.startswith(other)) or key == "Produce难度":
                    continue
                with self.subTest(scenario=scenario, option=key, case=case):
                    self.assertNotEqual(json.dumps(wing_config({**base_option, key: case}), sort_keys=True),
                                        json.dumps(base, sort_keys=True))

    def test_the_launcher_accepts_what_the_panel_builds(self):
        for scenario in ("W.I.N.G.", 'say "Halo"'):
            config = wing_config({"Produce剧本": scenario})
            params, options = run_tasks.wing_options(config["tasks"][0]["option"], allow_spend=config["allow_spend"])
            self.assertEqual(options.mode, "start")
            self.assertEqual(params["produce_config"]["team"]["p_card"], TEAM["ProduceP卡"])

    def test_every_run_option_can_be_passed_by_the_launcher(self):
        launcher_only = {"input_enabled", "allow_start_spend", "allow_reward_reroll", "max_acts", "segment_acts"}
        fields = {f.name for f in dataclasses.fields(wing_nav.RunOptions)} - launcher_only
        self.assertEqual(fields, set(run_tasks.WING_RUN_KEYS))


if __name__ == "__main__":
    unittest.main()
