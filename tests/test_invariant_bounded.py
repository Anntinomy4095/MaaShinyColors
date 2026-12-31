"""Invariant: a page that never changes ends the run within a known number of rounds, whatever the page is.

Every W.I.N.G. page the navigator knows is shown frozen; the calls follow the Pipeline's order (round guard -> decide ->
act, or the bounded hold). Taps are accepted but change nothing."""
from __future__ import annotations

import unittest

from agent.core import produce_config as pc
from agent.core import wing_nav as nav
from tests.test_wing_integration import PAGE, WEEK, focus

READINGS = {"empty": {}, "week": WEEK, "audition": PAGE, "live": focus("select_card"),
            "live_auto_on": {**focus(None), "auto": "ON"}}


def freeze(screen: str, readings: dict, limit: int) -> tuple[str | None, int]:
    config = pc.ProduceConfig.from_dict(pc.default_config("true_end"))
    rt = nav.WingNavRuntime(nav.RunMemory.from_produce_config(config), options=nav.RunOptions(input_enabled=True))
    rt.begin()
    for rounds in range(limit):
        if not rt.active_for(screen):
            return rt.finished, rounds
        decision = rt.decide(screen, dict(readings))
        if decision.action == "click":
            ok, why = rt.act(screen, decision)
            if not ok:
                return why, rounds
        elif decision.action == "wait":
            if not rt.active_for(screen, True):
                return rt.finished, rounds
        else:
            return decision.reason or decision.action, rounds
    return None, limit


class FrozenPageTests(unittest.TestCase):
    def test_every_page_ends_with_a_reason(self):
        for screen in nav.RULES:
            allowed = nav.WAIT_LIMITS.get(screen, nav.WAIT_LIMIT_DEFAULT) * nav.WAIT_POLL_MS // nav.wait_poll_ms(screen)
            for name, readings in READINGS.items():
                with self.subTest(screen=screen, readings=name):
                    reason, rounds = freeze(screen, readings, 2 * allowed + 100)
                    self.assertTrue(reason, f"still going after {rounds} rounds")


if __name__ == "__main__":
    unittest.main()
