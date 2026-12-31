"""Active skills of the S cards in a 283 battle: when they are due, what a fired one adds, and the taps."""
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

import numpy as np

from agent.core import stage283_auto as auto
from agent.core import stage283_exec as ex
from agent.core import stage283_policy as policy
from agent.core import stage283_session as sessions
from agent.core import stage283_support_skills as skills
from agent.core.stage283_read import _charge_digit_crops
from tests.private_frames import needs_frames
from unittest.mock import Mock, patch
from tools import stage283_support_replay as replay

ROOT = Path(__file__).resolve().parents[1]
MENTAL = {"condition": "change", "threshold": 14, "timing": "発動時", "tag": "メンタル", "amount": 50}
TECH = {"condition": "flush", "threshold": 9, "timing": "確定時", "tag": "+テクニック", "amount": 90}
SENSE = {"condition": "flush", "threshold": 10, "timing": "確定時", "tag": "+センス", "amount": 6}


def supports(**charge):
    full = {"S": 9, "L": 10, "O": 14, "N": 12}
    return [{"slot": i, "position": p, "charge": charge.get(p, 0), "charge_max": full[p],
             "ready": charge.get(p, 0) >= full[p]} for i, p in enumerate("SLON", 1)]


def session(effect=None, **known):
    out = sessions.empty_session()
    out.update(support_skills=dict(known), insight_count=0)
    out["stage_rules"]["effect_text"] = effect
    return out


def battle(charge, *, turn=1, confirm=5, change=3, mental=300, gap=100000, multiplier=2, zone="used", **extra):
    hand = [{"index": i, "position": "S", "rank": r, "marks": [], "selectable": True, "selected": False,
             "box": [200 + 80 * i, 449, 80, 80]} for i, r in enumerate((2, 4, 6, 8, 10))]
    return {"turn": turn, "confirm_left": confirm, "change_left": change, "mental": mental, "mental_max": 500, "zone": zone,
            "hand": hand, "supports": supports(**charge), "insight_count": 0, "multiplier": {"attr": "Vo", "value": multiplier},
            "target": {"tier": "success", "gap": gap, "success": gap, "great": gap * 2, "current": 0}, **extra}


def advice(data, held, screen="battle_stage", goal="great"):
    return policy.advise({"screen": screen, "battle": data}, held, {"goal": goal})


class DecisionTests(unittest.TestCase):
    def test_unread_skill_is_looked_at_once_and_other_units_are_not_trusted(self):
        got = advice(battle({"S": 9}), session())["skill"]
        self.assertEqual((got["action"], got["slot"]), ("look", 1))
        self.assertEqual(advice(battle({"S": 9}), session(S={**TECH, "threshold": 8}))["skill"]["action"], "look")
        self.assertIsNone(advice(battle({"S": 9}), session(S={"threshold": 9, "unread": True}))["skill"])
        self.assertIsNone(advice(battle({"S": 8}), session())["skill"])

    def test_mental_waits_until_the_whole_amount_fits(self):
        held = session(O=MENTAL)
        self.assertEqual(advice(battle({"O": 14}, mental=450), held)["skill"]["action"], "fire")
        self.assertIsNone(advice(battle({"O": 14}, mental=451), held)["skill"])
        self.assertIsNone(advice(battle({"O": 14}, mental=None), held)["skill"])

    def test_boost_goes_to_the_strongest_remaining_judge(self):
        held = session(S=TECH)
        held["lessons"], held["multipliers"], held["season"] = {"1-1": "Vo", "1-2": "Vo"}, {"Vo": 5, "Da": 1}, 1
        self.assertEqual(advice(battle({"S": 9}, multiplier=5), held)["skill"]["tag"], "+テクニック")
        low = battle({"S": 9}, turn=2, confirm=4, change=0, multiplier=1)
        low["multiplier"]["attr"] = "Da"
        self.assertIsNone((advice(low, held) or {}).get("skill"))
        last = battle({"S": 9}, turn=5, confirm=1, change=0, multiplier=1)
        self.assertEqual(advice(last, held)["skill"]["action"], "fire")

    def test_boost_is_kept_when_the_goal_is_reached_without_it(self):
        held = session(S=TECH)
        data = battle({"S": 9}, turn=5, confirm=1, change=0, gap=1)
        data["target"].update(great=2)
        self.assertIsNone(advice(data, held)["skill"])

    def test_lesson_uses_a_boost_only_when_it_decides_the_last_confirm(self):
        held = session(S=TECH)
        plain = advice(battle({}, confirm=1, change=0), held, "battle_lesson")["expected"]
        state = {"screen": "battle_lesson", "battle": battle({"S": 9}, confirm=1, change=0)}
        best = advice(state["battle"], held, "battle_lesson")
        boosted = int(skills._points(state, held, best, [TECH]))
        self.assertGreater(boosted, plain)
        for gap, change, confirm, fires in ((plain, 0, 1, False), (boosted, 0, 1, True), (boosted + 1, 0, 1, False),
                                            (boosted, 0, 2, False)):
            got = advice(battle({"S": 9}, confirm=confirm, change=change, gap=gap), held, "battle_lesson", "success")
            self.assertEqual(bool(got["skill"]), fires, (gap, confirm))

    def test_use_limit_of_the_stage(self):
        text = "アクティブステージスキルが2回までしか使用できない"
        self.assertEqual(skills.use_limit(session(text)), 2)
        self.assertIsNone(skills.use_limit(session()))
        held = session(text, O=MENTAL, S=TECH)
        both = {"O": 14, "S": 9}
        self.assertEqual(advice(battle(both), session(O=MENTAL, S=TECH))["skill"]["tag"], "メンタル")
        self.assertEqual(advice(battle(both), held)["skill"]["tag"], "+テクニック")
        self.assertIsNone(advice(battle(both, skills_used=2), held)["skill"])


class FiredSkillTests(unittest.TestCase):
    def test_history_follows_a_counter_that_restarts_before_the_confirm(self):
        history, held = skills.SkillHistory(), session(S=TECH, O=MENTAL)

        def see(charge, **fields):
            data = battle(charge, **fields)
            history.observe("battle_stage", data, held)
            return data.get("armed_skills"), data.get("skills_used")

        self.assertEqual(see({"S": 9, "O": 14}), (None, None))
        history.observe("popup", None, held)
        self.assertEqual(see({"O": 14})[0], [{"position": "S", "tag": "+テクニック", "amount": 90}])
        self.assertEqual(see({}, mental=350), ([{"position": "S", "tag": "+テクニック", "amount": 90}], 2))
        self.assertEqual(see({}, change=2)[0][0]["amount"], 90)            # a change keeps it
        self.assertEqual(see({}, turn=2, confirm=4), (None, 2))           # the confirm took it
        self.assertEqual(see({}, turn=1, confirm=4), (None, None))         # another stage

    def test_fired_boosts_change_the_expected_points(self):
        held, plain = session(), advice(battle({}, confirm=1, change=0), session())
        base = plain["terms"]
        for item, technique, sense in ((TECH, 90, 0), (SENSE, 0, 6)):
            got = advice(battle({}, confirm=1, change=0, armed_skills=[item]), held)
            self.assertEqual((got["terms"]["technique"], got["terms"]["sense"]), (base["technique"] + technique, base["sense"] + sense))
            self.assertEqual(got["expected"], int(got["terms"]["technique"] * got["terms"]["sense"] * 2))
        times = advice(battle({}, confirm=1, change=0, armed_skills=[{"tag": "×センス", "amount": 1.2}]), held)
        self.assertEqual(times["expected"], round(Decimal(plain["expected"]) * Decimal("1.2")))
        self.assertAlmostEqual(times["terms"]["sense"], base["sense"] * 1.2)


class SessionTests(unittest.TestCase):
    def test_skill_is_kept_for_the_run_and_dropped_with_the_next_unit(self):
        seen = {"slot": 3, "position": "O", "charge": 14, "charge_max": 14, "ready": True, "skill": MENTAL}
        held = sessions.apply(sessions.empty_session(), "popup", {"support_detail": seen})
        held = sessions.apply(held, "popup", {"support_detail": {**seen, "position": "S", "charge_max": 9, "skill": None}})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "session.json"
            sessions.save(held, path)
            held = sessions.load(path)
        self.assertEqual(held["support_skills"], {"O": MENTAL, "S": {"threshold": 9, "unread": True}})
        self.assertEqual(sessions.public(held)["support_skills"]["O"]["tag"], "メンタル")
        next_run = sessions.apply(held, "formation", {"formation_source": "unit_select", "formation_unit": None})
        self.assertEqual(next_run["support_skills"], {})
        self.assertEqual(skills.valid_skills({"X": MENTAL, "S": {"tag": "メンタル"}, "L": 3}), {})


class PlannerTests(unittest.TestCase):
    BUTTONS = {"confirm": [460, 625, 200, 65], "change": [705, 630, 200, 60]}

    def state(self, due, charge=14, t=0.0, **fields):
        data = battle({"O": charge}, change=0)
        return {"screen": "battle_stage", "battle": data, "session": session(O=MENTAL), "t": t,
                "advice": {"kind": "play", "cards": [0], "skill": due}, "targets": {"page": "battle", "loading": False,
                                                                                    "buttons": self.BUTTONS}, **fields}

    def popup(self, t, ready=True, slot=3):
        buttons = {"close": [450, 542, 162, 58], **({"fire": [665, 542, 163, 58]} if ready else {})}
        return {"screen": "popup", "t": t, "session": session(O=MENTAL), "targets": {
            "page": "popup", "loading": False, "title": auto.SUPPORT_TITLE, "buttons": buttons,
            "support": {"slot": slot, "ready": ready, "skill": MENTAL if slot == 3 else TECH}}}

    def run_steps(self, states, memory=None, **options):
        out = []
        for state in states:
            decision = auto.plan(state, options=options, memory=memory)
            memory = decision["memory"]
            out.append(decision.get("action"))
        return out, memory

    FIRE = {"action": "fire", "slot": 3, "position": "O", "tag": "メンタル", "amount": 50, "timing": "発動時"}

    def test_opens_fires_verifies_and_goes_on(self):
        states = [self.state(self.FIRE, t=t) for t in (0, 1)] + [self.popup(2), self.popup(3)]
        states += [self.state(self.FIRE, t=4)] + [self.state(None, 0, t=t) for t in (5, 6)]
        actions, memory = self.run_steps(states)
        self.assertEqual(actions, [None, "open_support", None, "fire_skill", None, None, "tap_card"])
        self.assertNotIn("skill_fails", memory)

    def test_another_dialog_is_closed_without_firing(self):
        for popup in (dict(ready=False), dict(slot=1)):
            states = [self.state(self.FIRE, t=t) for t in (0, 1)] + [self.popup(t, **popup) for t in (2, 3)]
            actions, memory = self.run_steps(states)
            self.assertEqual((actions[-1], memory["skill_fails"]), ("close_popup", 1))
        self.assertEqual(self.run_steps([self.popup(0), self.popup(1)])[0], [None, "close_popup"])   # opened by the player

    def test_a_tap_without_effect_is_given_up_after_two_tries(self):
        actions, _ = self.run_steps([self.state(self.FIRE, t=float(t)) for t in range(30)])
        self.assertEqual((actions.count("open_support"), actions[-1] is not None or "tap_card" in actions), (auto.MAX_SKILL_FAILS, True))

    def test_unread_text_is_looked_at_once(self):
        look = {"action": "look", "slot": 3, "position": "O"}
        states = [self.state(look, t=t) for t in (0, 1)] + [self.popup(t) for t in (2, 3)] + [self.state(look, t=t) for t in (4, 5)]
        self.assertEqual([a for a in self.run_steps(states)[0] if a], ["open_support", "close_popup", "tap_card"])

    def test_taps_have_their_own_guarded_slots(self):
        for slot in range(1, 5):
            self.assertEqual(ex.choose_slot("open_support", auto.support_target(slot)).name, f"Battle.Support{slot}")
        guards = ex.guard_nodes()
        fire = guards["SC.Stage283.Guard.PopupSupportFire"]["all_of"]
        self.assertEqual(len(fire), 3)
        self.assertTrue(all(name in guards for name in fire))


class CounterColourTests(unittest.TestCase):
    def test_full_counter_is_red_and_still_read(self):
        # The undimmed colours of 14/14 (frame 902 of 2026-12-02 divided by its 0.569 veil).
        patch = np.full((21, 60, 3), 230, np.uint8)
        patch[4:18, 15:21] = (121, 61, 230)          # BGR
        for row in range(5, 19):
            patch[row, 34 - (row - 5) // 2:36 - (row - 5) // 2] = (70, 70, 70)
        patch[5:18, 41:48] = (70, 70, 70)
        current, total = _charge_digit_crops(patch)
        self.assertIsNotNone(current)
        self.assertIsNotNone(total)


FRAMES = next((p for p in (ROOT / "dev_assets/private/captures-20261202-105152Z",
                           ROOT.parents[2] / "captures-20261202-105152Z" if len(ROOT.parents) > 2 else ROOT) if
               (p / "frame-000902.png").is_file()), None)


@unittest.skipUnless(FRAMES, "private recording not available")
class RecordedFrameTests(unittest.TestCase):
    @needs_frames("captures-20261202-105152Z/frame-000889.png")
    def test_dialog_and_counters_of_the_recording(self):
        from PIL import Image

        from agent.core import stage283_auto_read as targets
        from tools import stage283_watch_worker as worker

        try:
            read = worker.CachedReader(worker.maa_line_reader(worker.model_dir()))
        except (RuntimeError, ImportError) as error:
            self.skipTest(str(error))
        frame = lambda n: np.asarray(Image.open(FRAMES / f"frame-{n:06d}.png").convert("RGB"))  # noqa: E731
        full = frame(889).copy()
        full[660:690, 1190:1260] = np.clip(frame(902)[660:690, 1190:1260] / 0.569, 0, 255).astype(np.uint8)
        with tempfile.TemporaryDirectory() as folder:
            watcher = worker.Watcher(read, sessions.SessionStore(Path(folder) / "session.json"))
            charged = watcher.state(full)
            self.assertEqual([(s["charge"], s["charge_max"]) for s in charged["battle"]["supports"]], [(5, 7), (0, 8), (3, 10), (14, 14)])
            self.assertEqual((charged["battle"]["mental"], charged["battle"]["mental_max"], charged["advice"]["skill"]["action"]), (370, 500, "look"))
            state = watcher.state(frame(902))
            popup = targets.read_targets(frame(902), read, state)
            self.assertEqual((popup["title"], sorted(popup["buttons"]), popup["support"]["skill"]), (auto.SUPPORT_TITLE, ["close", "fire"], MENTAL))
            self.assertEqual(watcher.state(full)["advice"]["skill"]["action"], "fire")
            self.assertEqual([s["charge"] for s in watcher.state(frame(909))["battle"]["supports"]], [5, 0, 3, 0])
            state = watcher.state(frame(911))
            popup = targets.read_targets(frame(911), read, state)
            self.assertEqual((list(popup["buttons"]), popup["support"]["ready"], popup["support"]["skill"]["amount"]), (["close"], False, 60))
            self.assertTrue(json.dumps(state, ensure_ascii=False))


def charge_frame():
    # Synthetic counter regions with separate cyan digits and grey slash/total.
    image = np.full((720, 1280, 3), 212, dtype=np.uint8)
    for x in replay.CHARGE_X:
        image[669:683, x + 15:x + 21] = (255, 167, 0)
        for row in range(5, 19):
            col = x + 34 - (row - 5) // 2
            image[replay.CHARGE_Y + row, col:col + 2] = (70, 70, 70)
        image[670:683, x + 41:x + 48] = (70, 70, 70)
    return image


class Stage283SupportReplayTests(unittest.TestCase):
    def test_independent_digit_reads_keep_the_four_slot_order(self):
        readings = iter(["6", "7", "0", "8", "3", "10", "1", "14"])

        got = replay.read_charge_counters(charge_frame(), lambda _: [(next(readings), 0.99)])

        self.assertEqual(got, {
            "S": {"current": 6, "target": 7},
            "L": {"current": 0, "target": 8},
            "O": {"current": 3, "target": 10},
            "N": {"current": 1, "target": 14},
        })

    def test_missing_slash_does_not_guess_where_total_starts(self):
        image = charge_frame()
        x = replay.CHARGE_X[1]
        image[665:686, x + 26:x + 37] = 212

        got = replay.read_charge_counters(image, lambda _: [("7", 0.99)])

        self.assertIsNone(got["L"])
        self.assertIsNotNone(got["S"])

    def test_rejects_impossible_low_confidence_and_non_numeric_counts(self):
        readings = iter([("8", 0.99), ("7", 0.99), ("0", 0.90), ("0", 0.90), ("8", 0.99),
                         ("I", 1.0), ("I", 1.0), ("10", 0.99), ("0", 0.99), ("0", 0.99)])

        got = replay.read_charge_counters(charge_frame(), lambda _: [next(readings)])

        self.assertEqual(got, dict.fromkeys(replay.POSITIONS))

    def test_charge_retry_requires_two_clear_agreeing_values(self):
        for last, expected in (("0", {"current": 0, "target": 7}), ("1", None)):
            readings = iter([[], [("0", .99)], [(last, .99)]])
            got = replay.read_charge_counters(charge_frame(), lambda _: next(readings, [("7", .99)]))
            self.assertEqual(got["S"], expected)

    def test_unrecognized_screen_does_not_call_digit_reader(self):
        recognizer = Mock()
        recognizer.recognize.return_value = {"results": [{"text": "ユニット編成", "score": 1.0}]}
        with patch.object(replay, "read_png", return_value=charge_frame()):
            got = replay._read_frame(Path("fixture.png"), recognizer)

        self.assertEqual(got, {"frame": "fixture.png", "status": "screen_unrecognized"})
        recognizer.tasker.post_recognition.assert_not_called()
