"""Invariant: nothing of one Live or one Produce is left over in the next one.

The checks list the fields that stay on purpose; a new field that nobody classified fails here."""
from __future__ import annotations

import dataclasses
import json
import unittest

from agent.core import produce_config as pc
from agent.core import wing_nav as nav

FIELDS = {f.name: f for f in dataclasses.fields(nav.RunMemory)}
# Settings of the run, and one-run records that belong to no particular Produce.
RUN_WIDE = {"strategy", "goal", "target_unit", "team", "live_mode", "audition_survey", "primary", "team_slots", "p_idol", "p_title",
            "difficulty", "start_attempted", "sp_handled_once", "options_read", "options_fix", "unit_search", "team_edit",
            "support_avatars", "minigame", "cheer", "halo_setup"}
# Live fields that outlive one Live: settings, the wanted place, and what is known about the cards.
BEYOND_ONE_LIVE = {"live_mode", "live_need_first", "live_cards", "live_skills"}


def default(name):
    field = FIELDS[name]
    return field.default if field.default_factory is dataclasses.MISSING else field.default_factory()


def runtime():
    config = pc.ProduceConfig.from_dict(pc.default_config("true_end"))
    rt = nav.WingNavRuntime(nav.RunMemory.from_produce_config(config))
    rt.begin()
    return rt


class RunStateTests(unittest.TestCase):
    def test_every_live_field_is_clear_after_the_live(self):
        for screen in nav.RESULT_FLOW:
            rt = runtime()
            names = {n for n in FIELDS if n.startswith("live_")} - BEYOND_ONE_LIVE
            for name in names - {"live_special"}:
                setattr(rt.memory, name, 7 if isinstance(default(name), int) else {"old": 1})
            rt.memory.live_special = "s3"
            rt._selected_waits = 5
            rt.decide(screen, {})
            with self.subTest(screen=screen):
                self.assertEqual({n: getattr(rt.memory, n) for n in names}, {n: default(n) for n in names})
                self.assertEqual(rt._selected_waits, 0)

    def test_a_new_produce_starts_without_the_facts_of_the_last_one(self):
        self.assertEqual(set(FIELDS) - set(nav.RunMemory.PRODUCE_FACTS), RUN_WIDE)
        memory = runtime().memory
        for name in FIELDS:
            setattr(memory, name, "old")
        memory.reset_for_new_produce()
        self.assertEqual({n for n in FIELDS if getattr(memory, n) == "old"}, RUN_WIDE)

    def test_two_runs_share_no_mutable_default(self):
        a, b = nav.RunMemory(), nav.RunMemory()
        for name in FIELDS:
            value = getattr(a, name)
            if isinstance(value, (list, dict, set)):
                self.assertIsNot(value, getattr(b, name), name)

    def test_a_saved_segment_restores_what_it_saved(self):
        memory = runtime().memory
        memory.wins, memory.final_fans, memory.cheer = [(1, 1000)], {"stage": "semi", "before": 5}, True
        memory.stat_caps, memory.live_trend = {"Vo": 536}, {"Vo": 1, "Da": 2, "Vi": 3}
        saved = json.loads(json.dumps(memory.snapshot()))
        self.assertLessEqual(set(saved) & set(FIELDS), set(nav.RunMemory.SNAPSHOT_KEYS))
        again = runtime().memory
        again.restore(saved)
        self.assertEqual(json.loads(json.dumps(again.snapshot())), saved)


if __name__ == "__main__":
    unittest.main()
