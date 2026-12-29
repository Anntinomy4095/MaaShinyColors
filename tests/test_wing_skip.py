"""W.I.N.G. animation skip taps (agent/core/wing_skip.py)."""
import collections
import json
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from agent.core import wing_custom as wc
from agent.core import wing_nav as nav
from agent.core import wing_skip as ws
from tools import run_tasks
from tools import wing_nav_build as build
from tests.private_frames import needs_frames

ROOT = Path(__file__).resolve().parent.parent
RECORDINGS = ROOT / "dev_assets/private/recordings"
HAS_RECORDINGS = (RECORDINGS / "wing-demo2-20261006-0106-02").is_dir()


def frame(seed=0):
    """A non-static BGR frame without any arrival cue."""
    return np.random.default_rng(seed).integers(0, 90, (720, 1280, 3), dtype=np.uint8)


def painted(*marks):
    image = frame()
    for (x, y, w, h), bgr in marks:
        image[y:y + h, x:x + w] = bgr
    return image


def talk(state, seed=0):
    """A conversation frame with the 早送り toggle ("on" / "off")."""
    image = frame(seed)
    x, y, w, h = ws.FF_TEXT
    image[y:y + h, x:x + w] = (252, 250, 250)
    image[y:y + h, x:x + w // 2 if state == "off" else x + w // 4] = (240, 120, 80) if state == "off" else (160, 40, 250)
    return image


PINK, GREEN, ORANGE = (170, 90, 240), (70, 200, 60), (20, 170, 240)


class CueTest(unittest.TestCase):
    def test_synthetic_cues(self):
        self.assertIsNone(ws.arrival_cue(frame()))
        self.assertEqual(ws.arrival_cue(painted((ws.PINK_BUTTON, PINK))), "button")
        self.assertEqual(ws.arrival_cue(painted((ws.HUB_GREEN, GREEN))), "hub")
        self.assertEqual(ws.arrival_cue(painted((ws.CHOICE_MARKS[0], PINK), (ws.CHOICE_MARKS[2], ORANGE))), "choice")
        self.assertIsNone(ws.arrival_cue(painted((ws.CHOICE_MARKS[0], PINK))))      # one mark alone is no choice
        self.assertEqual((ws.arrival_cue(talk("off")), ws.ff_state(talk("off"))), ("ff_off", "off"))
        self.assertEqual((ws.arrival_cue(talk("on")), ws.ff_state(talk("on"))), (None, "on"))

    @unittest.skipUnless(HAS_RECORDINGS, "private demo recordings missing")
    @needs_frames("recordings/wing-demo-20261005-0058-01/frame-000920.png")
    def test_labelled_demo_frames(self):
        """Pages that wait for a decision (and a conversation whose 早送り is OFF) are recognised by colour; commu SKIP and
        the busy schedule keep the taps going."""
        from PIL import Image
        wanted = {"Hub": 12, "HubFinal": 3, "HubSemiFinal": 2, "Schedule": 12, "AuditionTab": 12, "Choice": 12, "PassCommu": 5,
                  "RankUpCommu": 1, "SeasonEndCommu": 1, "CommuSkip": 20, "ScheduleBusy": 20, "CommuFastForwardOff": 4}
        groups = collections.defaultdict(list)
        for name in ("wing_demo_labels.json", "wing_demo2_labels.json"):
            doc = json.loads((ROOT / "tools" / name).read_text(encoding="utf-8"))
            for key, label in doc["labels"].items():
                path = RECORDINGS / Path(doc["recording"]).name / f"frame-{int(key):06d}.png"
                if label in wanted and path.is_file():
                    groups[label].append(path)
        rate, toggle = {}, collections.defaultdict(set)
        for label, paths in groups.items():
            paths = paths[::max(1, len(paths) // wanted[label])][:wanted[label]]
            images = [np.asarray(Image.open(p).convert("RGB"))[:, :, ::-1] for p in paths]
            hits = [ws.arrival_cue(image) is not None for image in images]
            toggle[label] = {ws.ff_state(image) for image in images}
            rate[label] = sum(hits) / len(hits)
        for label in ("Hub", "HubFinal", "HubSemiFinal", "AuditionTab", "PassCommu", "RankUpCommu", "SeasonEndCommu"):
            self.assertEqual(rate[label], 1.0, (label, rate))
        for label in ("Schedule", "Choice"):        # the rest are fade-ins: covered by the still picture / time yield
            self.assertGreaterEqual(rate[label], .75, (label, rate))
        for label in ("CommuSkip", "ScheduleBusy"):              # one event commu starts with 早送り OFF beside SKIP
            self.assertLessEqual(rate[label], .05, (label, rate))
        self.assertEqual((rate["CommuFastForwardOff"], toggle["CommuFastForwardOff"]), (1.0, {"off"}))
        self.assertEqual(toggle["Choice"], {"on"})
        for label in ("Hub", "HubFinal", "HubSemiFinal", "Schedule", "AuditionTab", "ScheduleBusy", "PassCommu"):
            self.assertEqual(toggle[label], {None}, label)       # skip_one of a conversation is never sent there


class WindowTest(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.window = ws.SkipWindow(lambda: self.now)

    def opened(self, screen="Schedule", intent="schedule_decide"):
        self.window.observe("Schedule", "decide")
        self.window.open(screen, intent)
        return self.window

    def tap(self, image):
        """The tap chosen for one frame, asked by both click nodes in turn (as the Pipeline does)."""
        key = object()
        return next((intent for intent in ws.INTENTS if self.window.wants_tap(image, intent, key)), None)

    def test_armed_only_between_week_page_and_final(self):
        self.window.open("CommuSkip", "commu_skip")
        self.assertFalse(self.window.is_open)                 # attached mid-commu: could be the True End commu
        self.assertTrue(self.opened().is_open)
        self.window.observe("HubFinal", "decide")
        self.window.open("CommuSkip", "commu_skip")
        self.assertFalse(self.window.is_open)

    def test_only_triggers_open(self):
        self.window.observe("Hub", "decide")
        for screen, intent in (("Hub", "hub_review"), ("Schedule", "schedule_room_1"), ("ResultJudge", "tap_textbox"),
                               ("Live", "live_card_1"), ("HazukiCommu", "tap_textbox"), ("Review", "skill_learn")):
            self.window.open(screen, intent)
            self.assertFalse(self.window.is_open, (screen, intent))

    def test_taps_until_arrival(self):
        window = self.opened()
        self.assertEqual([self.tap(frame(1)), self.tap(frame(2)), self.tap(frame(3))], [ws.INTENT, ws.INTENT, ws.SINGLE])
        self.assertIsNone(self.tap(painted((ws.HUB_GREEN, GREEN))))
        self.now += 1.5
        self.assertIsNone(window.observe("ScheduleBusy", "wait"))      # a transition page keeps the window
        self.assertTrue(window.is_open)
        entry = window.observe("Hub", "decide")
        self.assertEqual((entry["bursts"], entry["singles"], entry["after"], entry["seconds"]),
                         (2, 1, ["Schedule", "schedule_decide"], 1.5))
        self.assertIsNone(self.tap(frame(4)))

    def test_no_burst_once_the_hub_may_come_up(self):
        """Live 2026-12-24: the tail of a burst opened the Hub's 「ホームに戻る・諦める」."""
        self.opened()
        self.now += ws.BURST_S + .1
        self.assertIsNone(self.tap(frame(1)))                          # classification first
        self.assertEqual(self.tap(frame(2)), ws.SINGLE)
        for screen, intents in ws.TRIGGERS.items():
            for intent in intents:
                plan = ws.PLANS[screen, intent]
                if (screen, intent) != ("AuditionTab", "schedule_decide"):
                    self.assertLessEqual(plan.bursts if screen in ("Schedule", "Hub", "RestConfirm") else plan.bursts * 9, 2)
                    self.assertLessEqual(plan.burst_s, 2.5)

    def test_morning_conversation(self):
        """ON: single taps on the text box; OFF: handed to the classifier; anything else (the Hub fading in): no tap."""
        self.opened("Choice", "choice_left")
        self.assertEqual([self.tap(talk("on", i)) for i in range(1, 3)], [ws.SINGLE] * 2)
        self.assertIsNone(self.tap(talk("off", 3)))
        self.assertIsNone(self.tap(frame(4)))
        self.assertEqual(sum(self.tap(talk("on", i)) == ws.SINGLE for i in range(5, 20)), 4)
        self.assertFalse(self.window.active)

    def test_only_the_corner_until_the_live(self):
        self.opened("AuditionTab", "schedule_decide")
        self.assertEqual({self.tap(frame(i)) for i in range(4)}, {ws.INTENT})
        self.window.observe("CommuSkip", "fixed")
        self.window.open("CommuSkip", "commu_skip")
        self.assertEqual({self.tap(frame(i)) for i in range(4, 8)}, {ws.INTENT})     # hand cards under skip_one
        self.window.observe("Live", "decide")
        self.window.open("CommuSkip", "commu_skip")
        self.assertEqual(self.tap(frame(9)), ws.SINGLE)

    def test_yields(self):
        window = self.opened()
        self.assertTrue(self.tap(frame(1)))
        self.assertIsNone(self.tap(frame(1)))                          # the picture stands still
        self.assertTrue(self.tap(frame(2)))
        self.assertTrue(window.wants_tap(frame(3), ws.SINGLE, "same"))
        self.assertFalse(window.wants_tap(frame(3), ws.SINGLE, "same"))     # the same capture never taps twice
        self.now += ws.YIELD_S + .1
        self.assertIsNone(self.tap(frame(4)))                          # one classification at least every YIELD_S
        self.assertTrue(self.tap(frame(5)))
        self.assertTrue(window.active)

    def test_limits(self):
        window = self.opened()
        self.assertEqual(sum(self.tap(frame(i)) is not None for i in range(ws.MAX_BURSTS + 5)), 2 + ws.MAX_SINGLES)
        window = self.opened()
        self.now += ws.WINDOW_S + .1
        self.assertIsNone(self.tap(frame(1)))
        self.assertFalse(window.active)


class SessionTest(unittest.TestCase):
    def session(self, outcome="sent", **options):
        authority = mock.Mock(spec=["clicks_since"], clicks_since=lambda mark: outcome)
        session = wc.WingSession(authority=authority, input_enabled=True)
        session.runtime = nav.WingNavRuntime(options=nav.RunOptions(input_enabled=True, **options))
        session.runtime.begin()
        session.skip.observe("Schedule", "decide")
        session.skip.open("Schedule", "schedule_decide")
        session.pending_act = {"screen": "Schedule", "intent": "schedule_decide", "mark": 0, "pre": None, "ledger": None}
        return session

    def test_taps_only_after_a_proven_click(self):
        self.assertTrue(self.session(skip_taps=True).state({"want": "skip_tap"}, frame(1)))
        self.assertFalse(self.session(skip_taps=True).state({"want": "skip_one"}, frame(1)))
        for outcome in ("not_sent", "unknown"):
            session = self.session(outcome, skip_taps=True)
            self.assertFalse(session.state({"want": "skip_tap"}, frame(1)), outcome)
            self.assertFalse(session.skip.is_open)

    def test_off_by_default_and_after_a_stop(self):
        self.assertFalse(nav.RunOptions().skip_taps)
        self.assertFalse(self.session().state({"want": "skip_tap"}, frame(1)))
        session = self.session(skip_taps=True)
        session.runtime.stop("Schedule", "test")
        self.assertFalse(session.state({"want": "skip_tap"}, frame(1)))

    def test_classified_page_closes_and_logs(self):
        session = self.session(skip_taps=True)
        self.assertTrue(session.state({"want": "skip_tap"}, frame(1)))
        session.observe("Loading")
        self.assertTrue(session.skip.is_open)
        session.observe("Hub")
        self.assertEqual([e["bursts"] for e in session.runtime.log if e["event"] == "skip_taps"], [1])


class WiringTest(unittest.TestCase):
    def test_tap_boxes(self):
        """No other W.I.N.G. target that can follow a trigger is under a tap, apart from the commu text box."""
        sx, sy, sw, sh = nav.TARGETS["commu_skip"][0]
        x, y, w, h = nav.TARGETS[ws.INTENT][0]
        self.assertTrue(sx <= x and sy <= y and x + w <= sx + sw and y + h <= sy + sh)
        for tap, harmless in ((ws.INTENT, {"commu_skip"}), (ws.SINGLE, {"tap_textbox"})):
            (x, y, w, h), verified = nav.TARGETS[tap]
            self.assertTrue(verified)
            under = {}
            for screen in {s for screen in ws.TRIGGERS for s in nav.RULES[screen].expect} | set(ws.TRIGGERS):
                for intent in nav.screen_intents(screen):
                    tx, ty, tw, th = nav.TARGETS[intent][0]
                    if x < tx + tw and tx < x + w and y < ty + th and ty < y + h and intent not in harmless:
                        under[screen] = intent
            # Live: only behind an audition decision (``pre_live``: the corner tap). Review: opened by Maa's own tap on the
            # Hub, never by a trigger; a node tap there only selects.
            self.assertLessEqual(set(under), {"Live", "Review"} if tap == ws.SINGLE else set(), under)

    def test_triggers_and_nodes(self):
        nodes = build.build()
        for screen, intents in ws.TRIGGERS.items():
            self.assertLessEqual(set(intents), set(nav.screen_intents(screen)), screen)
            skips = [f"SC.Wing.Click.{screen}.{tap}" for tap in ws.INTENTS]
            for intent in nav.screen_intents(screen):
                following = nodes[f"SC.Wing.Click.{screen}.{intent}"]["next"]
                after = "SC.Wing.After." + screen
                again = "SC.Wing.SkipAgain." + screen
                self.assertEqual(following, [*skips, after, again] if intent in intents else [after], (screen, intent))
            # A pass without a hit restarts the capture batch (pipeline_frame_guard: one click candidate per batch).
            for name in (*skips, again):
                self.assertEqual(nodes[name]["next"], [*skips, after, again])
                self.assertEqual(nodes[name]["on_error"], ["SC.Wing.Stop.ClickUnconfirmed"])
            self.assertEqual([nodes[s]["all_of"] for s in skips], [["SC.Wing.State.Skip", "SC.Wing.State.Active"],
                                                                   ["SC.Wing.State.SkipOne", "SC.Wing.State.Active"]])
        self.assertEqual(nodes["SC.Wing.State.Skip"]["custom_recognition_param"], {"want": "skip_tap"})
        self.assertEqual(nodes["SC.Wing.State.SkipOne"]["custom_recognition_param"], {"want": "skip_one"})
        loop = nodes["SC.Wing.Nav.Loop"]["next"]
        self.assertEqual((loop[:2], loop[-1]), (["SC.Wing.Click.Loop.skip_tap", "SC.Wing.Click.Loop.skip_one"],
                                                "SC.Wing.SkipAgain.Loop"))

    def test_admission(self):
        taps = {"wing-skip-tap", "wing-skip-one"}
        self.assertFalse(taps & run_tasks.wing_task_actions())
        self.assertLessEqual(taps, run_tasks.wing_task_actions(skip=True))
        plan = lambda **option: run_tasks.wing_plan({"name": "Wing", "option": option})  # noqa: E731
        self.assertTrue(run_tasks.wing_plan_skip(plan(skip_taps=True)))
        self.assertFalse(run_tasks.wing_plan_skip(plan()))
        with self.assertRaises(ValueError):
            nav.RunOptions(skip_taps=True, halo_route="dig")


@unittest.skipUnless(HAS_RECORDINGS, "private demo recordings missing")
class NativeReplayTest(unittest.TestCase):
    """Demo 2 #528 commu SKIP -> transition -> #532 Hub through the real Maa task, frame permits included."""

    def replay(self, **option):
        from agent.core import pipeline_actions as pa
        from tests.test_wing_live_wiring import OfflineMaaReplayTests, enabled_table

        folder = RECORDINGS / "wing-demo2-20261006-0106-02"
        # 595/543/583 transitions, one capture each; 521/540 busy schedule pages keep the loop's own node in play.
        order = [(528, "click"), (595, 1), (543, 1), (583, 1), (521, 2), (540, 2), (532, "click")]
        images, advances = run_tasks.load_frames([(folder / f"frame-{i:06d}.png", how) for i, how in order])
        armed = lambda window: setattr(window, "armed", True)  # noqa: E731  (the Hub of the week was seen before)
        with mock.patch.object(pa, "_DEFAULT", enabled_table()), mock.patch.object(ws.SkipWindow, "reset", armed):
            return run_tasks.run_wing_offline(images, advances, {"sp_mode": "skip", **option}, timeout_s=60.0,
                                              extra_override=OfflineMaaReplayTests.SHORT_AFTER)

    @needs_frames("recordings/wing-demo2-20261006-0106-02/frame-000528.png")
    def test_bursts_between_the_decision_and_the_hub(self):
        out = self.replay(skip_taps=True)
        scenario, log = out["scenario"], out["session"].runtime.log
        self.assertEqual(scenario.actions[0], "wing-commu-skip")
        self.assertGreaterEqual(scenario.actions.count("wing-skip-one"), 2, scenario.actions)
        self.assertNotIn("wing-skip-tap", scenario.actions)
        self.assertEqual(scenario.refused, [])
        entry = next(e for e in log if e["event"] == "skip_taps")
        self.assertEqual(entry["singles"], scenario.actions.count("wing-skip-one"))
        hub = next(i for i, e in enumerate(log) if e["event"] == "decide" and e["screen"] == "Hub")
        self.assertLess(log.index(entry), hub)          # no burst once the Hub is up

    @needs_frames("recordings/wing-demo2-20261006-0106-02/frame-000528.png")
    def test_off(self):
        out = self.replay()
        self.assertEqual(out["scenario"].actions[0], "wing-commu-skip")
        self.assertNotIn("wing-skip-tap", out["scenario"].actions)
        self.assertEqual(out["scenario"].refused, [])


if __name__ == "__main__":
    unittest.main()
