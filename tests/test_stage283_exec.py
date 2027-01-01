"""283 Stage supervised executor (agent/core/stage283_exec.py, tools/run_tasks.py ``Stage283Auto``).

Offline only; no host, no game input. Launcher gating, slot/table/Pipeline consistency, the decide -> pick mapping
with fake readers, and (private, opt-in) a replay of recorded frames through the decide path with native guards.
"""
from __future__ import annotations

import dataclasses
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from agent.core import pipeline_actions as pa
from agent.core import stage283_exec as ex
from tools import run_tasks as launcher

ROOT = Path(__file__).resolve().parent.parent
TASK = "Stage283Auto"
SPEND = "stage283-produce-start"


def config(option=None, spend=()):
    return {"preset": None, "tasks": [{"name": TASK, "option": option or {}}], "session_max_minutes": 120,
            "task_timeout_s": 3600, "allow_spend": list(spend)}


def scoped(value, live=True):
    return launcher.supervised_task_config(value, live=live, offline=not live, simulate_input=False)


class LauncherGatingTests(unittest.TestCase):
    def test_live_only(self):
        with self.assertRaises(ValueError):
            scoped(config(), live=False)
        with self.assertRaises(ValueError):
            launcher.supervised_task_config(config(), live=True, offline=False, simulate_input=True)
        out = scoped(config())
        self.assertEqual(set(out["families"]), {"stage283", "stage283-start", "stage283-team", "nav", "popup"})

    def test_team_slots_only_for_an_auto_team_run(self):
        team = {s.id for s in ex.SLOTS if s.team_edit}
        for option, allowed in (({"team_source": "auto", "allow_team_edit": True}, True), ({"team_source": "auto"}, False),
                                ({"team_source": "unit", "allow_team_edit": True}, False), (None, False)):
            actions = launcher.stage283_task_actions((), launcher.stage283_team_edit(option))
            self.assertEqual(actions & team, team if allowed else set(), option)

    def test_team_only_opens_the_entry_but_never_a_start(self):
        with self.assertRaises(ValueError):
            ex.options_of({"team_source": "unit", "team_only": True})
        x = ex.Stage283Executor(input_enabled=True, allow_start_spend=True)
        x.options = ex.options_of({"team_source": "auto", "allow_team_edit": True, "team_only": True})
        done = {"team_confirmed": True, "team_edit": {"phase": "done"}}
        for action, reason in (("decide_unit", "done:team_ready"), ("choose_route", "team_only"),
                               ("decide_route", "team_only"), ("start_produce", "team_only")):
            slot = next(s for s in ex.SLOTS if s.action == action)
            got = x._gate_act({}, {"action": action, "targets": [list(slot.rect)]}, done, x.clock())
            self.assertEqual((got[0], got[2]["reason"]), ("pause", reason))
        x.allow_start_spend = False
        slot = next(s for s in ex.SLOTS if s.action == "entry_next")
        self.assertEqual(x._gate_act({}, {"action": "entry_next", "targets": [list(slot.rect)]}, {}, x.clock())[0], "act")
        x.options["team_only"] = False
        self.assertEqual(x._gate_act({}, {"action": "entry_next", "targets": [list(slot.rect)]}, {}, x.clock())[2]["reason"],
                         "spend_not_allowed:new_run")

    def test_not_in_project_interface(self):
        interface = launcher.load_interface()
        self.assertNotIn(TASK, interface.tasks)
        self.assertNotIn(TASK, launcher.SEQUENCE_TASK_FAMILIES)
        self.assertIn("SC.Stage283.", launcher.SUPERVISED_ONLY_NODE_PREFIXES)
        # an ordinary live run (all families, no allowlist) never enables a 283 Stage node
        ordinary = launcher.mode_override(launcher.LIVE_INPUT, sorted(pa.default_table().families), (SPEND,))
        self.assertFalse(any(n.startswith("SC.Stage283.") for n in ordinary))

    def test_spend_flag_and_scope(self):
        self.assertNotIn("allow_stage283_spend", launcher.SPEND_FLAGS)     # CLI only; the UI schema exports SPEND_FLAGS
        self.assertEqual(launcher.STAGE283_SPEND_FLAG, "allow_stage283_spend")
        self.assertIn(SPEND, launcher.SPEND_ACTIONS_ALLOWED)
        self.assertIn('"--allow-stage283-spend"', (ROOT / "tools/run_tasks.py").read_text(encoding="utf-8"))
        self.assertEqual(scoped(config(spend=[SPEND]))["allow_spend"], [SPEND])
        with self.assertRaises(ValueError):
            scoped(config(spend=["wing-produce-start"]))
        with self.assertRaises(ValueError):          # another task cannot carry the 283 start
            scoped({"preset": None, "tasks": [{"name": "Wing", "option": {"mode": "start"}}], "allow_spend": [SPEND]})

    def test_cli_flag_adds_only_the_start(self):
        cfg = Path(tempfile.mkdtemp(prefix="s283-cli-"))
        self.addCleanup(shutil.rmtree, cfg, True)
        path = cfg / "run.json"
        path.write_text(json.dumps(config()), encoding="utf-8")
        seen = {}

        def fake_run(value, **kwargs):
            seen.update(config=value, kwargs=kwargs)
            return {"order": [TASK], "input_mode": "live_input", "fes_allocation": {}, "tasks": [], "succeeded": 1,
                    "failed": 0, "run_control": {"stop_requested": False, "events_complete": True}}
        with patch.object(launcher, "run", fake_run), patch.object(launcher, "_enable_fault_log"), \
                patch("builtins.print"):
            launcher.main(["--config", str(path), "--supervised-task", "--allow-stage283-spend"])
        self.assertEqual(seen["config"]["allow_spend"], [SPEND])
        self.assertTrue(seen["kwargs"]["supervised_task"])

    def test_cli_without_live_is_refused(self):
        cfg = Path(tempfile.mkdtemp(prefix="s283-cli-"))
        self.addCleanup(shutil.rmtree, cfg, True)
        path = cfg / "run.json"
        path.write_text(json.dumps(config()), encoding="utf-8")
        with patch.object(launcher, "_enable_fault_log"), patch("builtins.print") as printed:
            code = launcher.main(["--config", str(path), "--supervised-task", "--allow-stage283-spend",
                                  "--live-status", "off"])
        self.assertEqual(code, 2)
        self.assertIn("--supervised-task 仅用于 --live", printed.call_args[0][0])

    def test_options_refused(self):
        for bad in ({"unknown": 1}, {"unit_slot": 0}, {"unit_slot": 11}, {"main_attr": "Me"}, {"goal": "x"},
                    {"style": "wild"}, {"new_run": "yes"}, {"idle_pause_s": 5}, {"runs": 2}):
            with self.assertRaises(ValueError, msg=bad):
                scoped(config(bad))
        params = launcher.stage283_options({"unit_slot": 3, "style": "safe"})
        self.assertEqual(params, {"options": {"unit_slot": 3, "style": "safe"}})
        self.assertEqual(ex.options_of({})["runs"], 1)
        self.assertEqual(ex.options_of({})["idle_pause_s"], 180.0)

    def test_plan_enables_flow_only(self):
        plan = launcher.supervised_only_plan({"name": TASK, "option": {"unit_slot": 2}}, config())
        self.assertEqual((plan.name, plan.entry), (TASK, "SC.Stage283.Nav.Start"))
        self.assertEqual(plan.pipeline_override["SC.Stage283.Nav.Start"]["custom_action_param"],
                         {"options": {"unit_slot": 2}})
        enabled = {n for n, v in plan.pipeline_override.items() if v.get("enabled")}
        for name in ("SC.Stage283.Nav.Entry", "SC.Stage283.Nav.Loop", "SC.Stage283.Hold", "SC.Stage283.Halted",
                     "SC.Stage283.After", "SC.Stage283.Nav.Away", "SC.Stage283.Stop.Lost"):
            self.assertIn(name, enabled)
        self.assertFalse(any(n.startswith(("SC.Stage283.Click.", "SC.Stage283.Pick.", "SC.Stage283.Guard."))
                             for n in enabled))

    def test_allowlist_and_click_nodes(self):
        prefixes = launcher.SUPERVISED_TASK_NODE_PREFIXES[TASK]
        families = sorted(launcher.SUPERVISED_TASK_FAMILIES[TASK])
        actions = launcher.stage283_task_actions()
        self.assertNotIn(SPEND, actions)
        self.assertIn(SPEND, launcher.stage283_task_actions((SPEND,)))
        live = launcher.mode_override(launcher.LIVE_INPUT, families, (), actions, prefixes)
        self.assertTrue(all(n.startswith(prefixes) for n in live))
        self.assertNotIn("SC.Stage283.Click.Popup.StaminaStart", live)
        ours = {n for n in live if n.startswith("SC.Stage283.")}
        self.assertTrue(ours and all(n.startswith("SC.Stage283.Click.") for n in ours))
        self.assertEqual(ours, {s.node for s in ex.SLOTS if not s.consuming and not s.team_edit})
        others = {pa.default_table().node_actions()[n] for n in live if not n.startswith("SC.Stage283.")}
        self.assertEqual(others, {"nav-back", *launcher.STAGE283_POPUP_ACTIONS} & others)
        self.assertIn("nav-back", others)
        spend = launcher.mode_override(launcher.LIVE_INPUT, families, (SPEND,), launcher.stage283_task_actions((SPEND,)),
                                       prefixes)
        self.assertIn("SC.Stage283.Click.Popup.StaminaStart", spend)
        self.assertFalse(any(n.startswith("SC.Wing.") for n in spend))

    def test_gate_grants_one_start(self):
        from agent.core import webview_controller as wc
        from tests.test_task_launcher import RISK_POLICY

        audit = Path(tempfile.mkdtemp(dir=launcher.PRIVATE, prefix="s283-gate-"))
        self.addCleanup(shutil.rmtree, audit, True)
        gate = wc.WebViewInputGate(object(), wc.RunConfig(True, launcher.SUPERVISED_TASK_FAMILIES[TASK]), {},
                                   wc.SpendGate((SPEND,), max_per_action=1), wc.AuditLog(audit), policy=RISK_POLICY,
                                   action_table=pa.default_table())
        gate.restrict_actions(launcher.stage283_task_actions((SPEND,)), launcher.SUPERVISED_TASK_NODE_PREFIXES[TASK])

        def resolve(action, node):
            point = gate.table.centre(action)
            with patch.object(gate.frame_permits, "refusal", return_value=None):
                return gate._resolve_pipeline_click(point, SimpleNamespace(node_name=node, action=action))

        self.assertEqual(resolve(SPEND, "SC.Stage283.Click.Popup.StaminaStart")[2], "spend_not_authorized")
        slot = ex.BY_ACTION["confirm"][0]
        self.assertEqual(resolve(slot.id, slot.node), (slot.id, None, None))
        with self.assertRaises(ValueError):           # no start in the allowlist without the spend flag
            wc.WebViewInputGate(object(), wc.RunConfig(True, launcher.SUPERVISED_TASK_FAMILIES[TASK]), {},
                                wc.SpendGate(), wc.AuditLog(audit), policy=RISK_POLICY,
                                action_table=pa.default_table()).restrict_actions(
                {SPEND}, launcher.SUPERVISED_TASK_NODE_PREFIXES[TASK])


class SlotTableTests(unittest.TestCase):
    def test_table_and_pipeline_match_the_specs(self):
        import tools.stage283_exec_build as build

        table_text = build.TABLE.read_bytes().decode("utf-8")
        new_table, new_pipeline = build.build(table_text)
        self.assertEqual(new_table, table_text, "pipeline_actions.json is stale: tools/stage283_exec_build.py --apply")
        self.assertEqual(new_pipeline, build.PIPELINE.read_text(encoding="utf-8"))
        table = pa.default_table()
        for slot in ex.SLOTS:
            action = table.get(slot.id)
            self.assertEqual((action.family, action.consuming, action.rect, action.nodes),
                             (slot.family, slot.consuming, slot.rect, (slot.node,)))
            self.assertIsNotNone(table.inner_rect(slot.id), slot.id)
        self.assertEqual([s.id for s in ex.SLOTS if s.consuming], [SPEND])
        nodes = json.loads(new_pipeline)
        for slot in ex.SLOTS:
            node = nodes[slot.node]
            target = True if slot.action == ex.DYNAMIC else list(slot.rect)    # the tick follows the recognised name
            if slot.drag_to is None:
                self.assertEqual((node["action"], node["target"], node["enabled"]), ("Click", target, False))
            else:
                self.assertTrue(pa.is_drag_node(node, table.get(slot.id)))
                self.assertEqual((node["end"], node["enabled"], node["box_index"]), (list(slot.drag_to), False, 0))
            parts = [slot.pick, ex.GUARD_PREFIX + slot.guard]
            self.assertEqual(node["all_of"], parts[::-1] if slot.consuming else parts)
            self.assertIn(ex.GUARD_PREFIX + slot.guard, nodes)

    def test_every_insight_move_to_the_left_has_one_drag(self):
        from agent.core import stage283_auto as auto
        for count in range(2, auto.ORDER_MAX + 1):
            names = [str(i) for i in range(count)]
            for start in range(1, count):
                for to in range(start):
                    want = names[:to] + [names[start]] + [n for n in names[to:] if n != names[start]]
                    state = {"screen": "battle_lesson", "battle": {"hand": [], "insight_order_read": True}, "targets": {},
                             "session": {"insights": names, "insight_order": {"recommended": want, "changed": True, "fixed": False}}}
                    act = auto._plan_order(state, {}, {})
                    slot = ex.choose_slot(act["action"], act["targets"][0], act["drag_to"])
                    self.assertIsNotNone(slot, (count, start, to))
                    self.assertTrue(ex.inside(slot.drag_to, act["drag_to"]))
                    self.assertIsNone(ex.choose_slot(act["action"], act["targets"][0]))

    def test_choose_slot(self):
        self.assertEqual(ex.choose_slot("confirm", [465, 628, 190, 60]).name, "Battle.Confirm")
        card = ex.choose_slot("tap_card", [170, 449, 23, 80])
        self.assertTrue(card.name.startswith("Battle.Card.X") and ex.inside(card.rect, [170, 449, 23, 80]))
        self.assertTrue(ex.inside(ex.choose_slot("tap_card", [700, 416, 60, 80]).rect, [700, 416, 60, 80]))
        offer = ex.choose_slot("select_offer", [1000, 325, 50, 45])
        self.assertTrue(offer.name.startswith("Jishuren.Offer.R2"))
        self.assertTrue(ex.choose_slot("learn", [900, 375, 130, 34]).name.startswith("Jishuren.Learn.R2"))
        self.assertEqual(ex.choose_slot("close_popup", [555, 416, 170, 55]).name, "Popup.LearnedClose")
        self.assertEqual(ex.choose_slot("close_popup", [545, 615, 190, 75]).name, "Popup.EigyoClose")
        self.assertEqual(ex.choose_slot("start_produce", [655, 490, 185, 70]).name, "Popup.StaminaStart")
        self.assertIsNone(ex.choose_slot("tap_card", [5, 5, 4, 4]))
        self.assertIsNone(ex.choose_slot("confirm", [700, 628, 190, 60]))
        self.assertIsNone(ex.choose_slot("unknown_action", [0, 0, 1280, 720]))


# ---------------------------------------------------------------- executor with fake readers

class FakeWatcher:
    def __init__(self, states):
        self.states = list(states)
        self.read = lambda crop: []

    def state(self, frame):
        return dict(self.states.pop(0)) if len(self.states) > 1 else dict(self.states[0])

    def strategy(self):
        return {"goal": "great", "style": "balanced"}

    def _error(self, reason):
        return {"screen": "unknown", "in_stage283": False}


class FakeAuthority:
    def __init__(self, refusal=None, sent="sent"):
        self.refusal, self.sent, self.grants, self.n = refusal, sent, [], 0

    def authorize(self, action, image, approver):
        self.grants.append((action, approver))
        return self.refusal

    def click_mark(self):
        self.n += 1
        return self.n

    def clicks_since(self, mark):
        return self.sent


class FakeSink:
    def __init__(self):
        self.items = []

    def add(self, kind, payload):
        self.items.append((kind, payload))


def stage_select():
    return {"screen": "entry", "in_stage283": True, "session": {},
            "_targets": {"page": "stage_select", "loading": False, "buttons": {"next": [1100, 640, 160, 50]}}}


def stamina_dialog(before=120, after=90):
    return {"screen": "popup", "in_stage283": True, "session": {},
            "_targets": {"page": "popup", "loading": False, "title": "使用確認",
                         "body": "スタミナを消費してプロデュースを開始します", "stamina": {"before": before, "after": after},
                         "buttons": {"start": [655, 490, 185, 70]}}}


def home():
    return {"screen": "unknown", "in_stage283": False, "session": None,
            "_targets": {"page": None, "loading": False, "buttons": {}}}


class ExecutorTests(unittest.TestCase):
    def make(self, states, *, input_enabled=True, spend=False, authority=None, option=None, home_label=False):
        self.clock = [100.0]
        self.seq = [0]
        self.sink = FakeSink()
        ledger_dir = Path(tempfile.mkdtemp(prefix="s283-ledger-"))
        self.addCleanup(shutil.rmtree, ledger_dir, True)
        self.authority = authority or FakeAuthority()
        executor = ex.Stage283Executor(self.sink, self.authority, input_enabled=input_enabled,
                                       allow_start_spend=spend, clock=lambda: self.clock[0],
                                       capture_seq=lambda: self.seq[0], ledger=ledger_dir / "ledger.json")
        watcher = FakeWatcher(states)
        patches = [patch.object(ex.Stage283Executor, "_make_watcher", lambda self: watcher),
                   patch.object(ex.ar, "read_targets", lambda frame, read, state: state.pop("_targets")),
                   patch.object(ex, "home_stage283", lambda frame, read: home_label)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        executor.begin({"options": option or {}})
        return executor

    def frame(self, executor, dt=0.5):
        self.clock[0] += dt
        self.seq[0] += 1
        image = np.zeros((720, 1280, 3), np.uint8)
        rnd = executor.decide(image)
        return rnd, image

    def test_deck_update_waits_for_board_then_reaches_the_next_worker_once(self):
        from agent.core import stage283_session as ss
        with tempfile.TemporaryDirectory() as folder:
            store = ss.SessionStore(Path(folder) / "session.json")
            observed = store.update("week_board", {"board": {"season": 3, "week": 4}})
            state = {"screen": "week_board", "in_stage283": True, "session": ss.public(observed),
                     "_targets": {"page": "board_jishuren", "buttons": {}}}
            executor = self.make([dict(state, screen="unknown", _targets={"loading": True}), state, state])
            executor.watcher.store = store
            picked = [{"position": "S", "rank": 2, "bonus": "technique"}]
            executor.memory["pending"] = {"action": "confirm_card_pick", "t0": 100,
                                          "expect": {"mode": "add", "cards": picked}}
            self.frame(executor)
            self.assertEqual(ss.load(store.path)["deck"]["added"], [])
            self.frame(executor)
            self.frame(executor)
            self.assertEqual(ss.load(store.path)["deck"], {"added": picked, "deleted": 0, "deleted_cards": [],
                                                           "bonus_cards": 1, "tracked_from_start": False})

    def test_cards_of_one_frame_go_out_in_a_row_when_the_host_can(self):
        from tests.test_stage283_auto import battle_state

        def hand():
            state = battle_state()
            return {**{k: v for k, v in state.items() if k not in ("targets", "t")}, "in_stage283": True, "_targets": state["targets"]}

        class Host(FakeAuthority):
            taps = None
            def tap_sequence_supported(self):
                return True
            def stage_taps(self, action, then):
                self.taps = (action, then)
        executor = self.make([hand()], authority=Host())
        self.frame(executor)
        rnd, image = self.frame(executor)
        self.assertEqual(executor.pick(None, image, rnd.slot.id), rnd.slot.rect)
        cards = [ex.choose_slot("tap_card", c["target"]).id for c in rnd.decision["expect"]["burst"]]
        self.assertEqual(len(cards), 2)
        self.assertEqual(self.authority.taps, (cards[0], cards[1:]))
        # an older host: one card, the next one after its frame
        executor = self.make([hand()])
        self.frame(executor)
        rnd, image = self.frame(executor)
        self.assertEqual((len(rnd.decision["expect"]["batch"]), "burst" in rnd.decision["expect"]), (1, False))

    def test_the_gate_sends_the_row_only_for_hand_cards_on_the_same_frame(self):
        from agent.core import webview_controller as wc
        from tests.test_task_launcher import RISK_POLICY

        table, sha = pa.default_table(), "ab" * 32
        cards = [s.id for s in ex.BY_ACTION["tap_card"][::12]][:3]
        node = table.get(cards[0]).nodes[0]
        session = {"version": 2, "frame_binding_protocol": wc.PIPELINE_FRAME_BINDING_PROTOCOL, "host": "127.0.0.1", "port": 50009,
                   "token": "a" * 64, "pid": 4343, "input_enabled": True, "browser_demo_only": False,
                   "transport": wc.PIPELINE_TRANSPORT, "actions": table.ids, "consuming_actions": table.consuming_ids,
                   "action_table_sha256": table.sha256, "spend_secret": "07" * 32, "audit_root": str(launcher.PRIVATE / "run_logs"),
                   "tap_sequence_protocol": wc.TAP_SEQUENCE_PROTOCOL,
                   "limits": {"min_interval_ms": 800, "interval_jitter_max_ms": 200, "per_action_per_minute": 60, "run_max": 0,
                              "run_spend_max": 8, "grant_max_ttl_ms": 5000, "session_max_ms": 3_600_000}}
        status = {"ready": True, "browser_demo": False, "input_enabled": False, "width": 1280, "height": 720,
                  "composition_game": True, "minimized": False, "window_visible": True, "webview_visible": True,
                  "supervised_navigation": None, "pipeline_input": True, "frame_sha256": sha, "frame_age_ms": 10.0,
                  "source_capture_width": 1280, "source_capture_height": 720, "capture_seq": 1, "frame_binding_seq": 2,
                  "capture_pending": False}

        def request(then, session=session, action=cards[0], **more):
            return wc.pipeline_click_request(session, status, sha, action, capture_seq=1, frame_binding_seq=2,
                                             node_name=table.get(action).nodes[0], then_actions=then, **more)
        self.assertEqual(request(cards[1:])["then_actions"], cards[1:])
        play = ex.BY_ACTION["confirm"][0].id
        old = {k: v for k, v in session.items() if k != "tap_sequence_protocol"}
        for bad in (lambda: request([]), lambda: request([cards[0]]), lambda: request([play]), lambda: request([SPEND]),
                    lambda: request(cards[1:], action=play), lambda: request(cards[1:], session=old),
                    lambda: request([s.id for s in ex.BY_ACTION["tap_card"][1:9]]), lambda: request(cards[1:], hold_ms=500)):
            self.assertRaises(ValueError, bad)

        audit = Path(tempfile.mkdtemp(dir=launcher.PRIVATE, prefix="s283-gate-"))
        self.addCleanup(shutil.rmtree, audit, True)
        sent = []
        gate = wc.WebViewInputGate(SimpleNamespace(status=lambda: status), wc.RunConfig(True, launcher.SUPERVISED_TASK_FAMILIES[TASK]),
                                   {"pipeline": wc.Endpoint("pipeline", session)}, wc.SpendGate(), wc.AuditLog(audit),
                                   lambda _, r: sent.append(r) or {"ok": True, "attempted": True, "reason": "sent"},
                                   policy=RISK_POLICY, action_table=table)
        gate.restrict_actions(launcher.stage283_task_actions(()), launcher.SUPERVISED_TASK_NODE_PREFIXES[TASK])
        gate.frame_guard_enabled, gate.frame_binding = True, None
        authority = wc.LiveSpendAuthority(gate)

        def frame():
            gate._frame = wc.FrameCapture(**{**dict.fromkeys((f.name for f in dataclasses.fields(wc.FrameCapture))),
                                             "sha256": sha, "captured_at": gate.clock(), "shape": (720, 1280, 3), "capture_seq": len(sent) + 1,
                                             "host_capture_seq": 1, "host_binding_seq": 2})
            return gate._frame

        def click(bound):
            permit = SimpleNamespace(node_name=node, action=cards[0], frame=bound, task_id=1, reco_id=1)
            with patch.object(gate.frame_permits, "take", return_value=permit), \
                 patch.object(gate.frame_permits, "refusal", return_value=None):
                return gate.click(*table.centre(cards[0]))
        frame()
        self.assertIsNone(authority.stage_taps(cards[0], cards[1:]))
        self.assertTrue(click(gate._frame))
        frame()
        self.assertTrue(click(gate._frame))                    # staged once only
        frame()
        authority.stage_taps(cards[0], cards[1:])
        self.assertTrue(click(frame()))                        # read on another frame: the first card alone
        self.assertEqual([r.get("then_actions") for r in sent], [cards[1:], None, None])
        self.assertEqual(authority.stage_taps(cards[0], [play]), "tap_sequence_not_allowed")
        gate.endpoints["pipeline"].session.pop("tap_sequence_protocol")
        self.assertEqual(authority.stage_taps(cards[0], cards[1:]), "tap_sequence_host_unavailable")

    def test_a_wait_decides_on_its_next_capture(self):
        nodes = json.loads((ROOT / "assets/resource/base/pipeline/stage283.json").read_text(encoding="utf-8"))
        calls = []
        executor = self.make([stage_select()])
        self.frame(executor)
        executor.prefer_likely(SimpleNamespace(override_next=lambda name, order: calls.append((name, order)) or True))
        self.assertEqual([name for name, _ in calls], ["SC.Stage283." + n for n in ex.LOOP_NODES])
        for name in ex.LOOP_NODES:
            self.assertEqual(nodes["SC.Stage283." + name]["next"], ex.loop_order())

    def test_pick_only_the_decided_slot(self):
        executor = self.make([stage_select()], spend=True)
        rnd, image = self.frame(executor)
        self.assertEqual(rnd.kind, "wait")                     # one frame is not stable yet
        rnd, image = self.frame(executor)
        self.assertEqual((rnd.kind, rnd.decision["action"], rnd.slot.name), ("act", "entry_next", "Entry.Next"))
        other = ex.BY_ACTION["confirm"][0]
        self.assertIsNone(executor.pick(None, image, other.id))
        self.assertEqual(executor.pick(None, image, rnd.slot.id), rnd.slot.rect)
        self.assertIsNone(executor.pick(None, image, rnd.slot.id))      # one tap per round
        self.assertEqual(executor.settle_act(), "sent")
        self.assertTrue(executor.active)
        self.assertEqual(executor.memory["pending"]["action"], "entry_next")

    def test_new_run_needs_the_spend_flag(self):
        executor = self.make([stage_select()], spend=False)
        self.frame(executor)
        rnd, _ = self.frame(executor)
        self.assertEqual(rnd.kind, "pause")
        self.assertFalse(executor.active)
        self.assertEqual(executor.reason, "spend_not_allowed:new_run")
        executor.report()
        self.assertEqual(self.sink.items[-1], ("fail", {"reason": "stage283:spend_not_allowed:new_run"}))

    def test_start_produce_grant_and_ledger(self):
        executor = self.make([stamina_dialog()], spend=True)
        executor.memory["last_done"] = {"action": "decide_route", "t": 0}
        self.frame(executor)
        rnd, image = self.frame(executor)
        self.assertEqual((rnd.kind, rnd.slot.name), ("act", "Popup.StaminaStart"))
        self.assertEqual(executor.pick(None, image, rnd.slot.id), rnd.slot.rect)
        self.assertEqual(self.authority.grants, [(SPEND, "SC.Stage283.Decide")])
        entry = executor.ledger.get(executor.spend_key)
        self.assertEqual(entry["state"], "intent")
        executor.settle_act()
        self.assertEqual(executor.ledger.get(executor.spend_key)["state"], "sent")

    def test_start_produce_refused_without_flag_or_grant(self):
        executor = self.make([stamina_dialog()], spend=False)
        executor.memory["last_done"] = {"action": "decide_route", "t": 0}
        self.frame(executor)
        self.frame(executor)
        self.assertEqual(executor.reason, "spend_not_allowed:start_produce")
        executor = self.make([stamina_dialog()], spend=True, authority=FakeAuthority(refusal="frame_stale"))
        executor.memory["last_done"] = {"action": "decide_route", "t": 0}
        self.frame(executor)
        rnd, image = self.frame(executor)
        self.assertIsNone(executor.pick(None, image, rnd.slot.id))
        self.assertEqual(executor.reason, "spend_grant_refused:frame_stale")

    def test_wrong_stamina_amount_pauses(self):
        executor = self.make([stamina_dialog(120, 60)], spend=True)
        executor.memory["last_done"] = {"action": "decide_route", "t": 0}
        self.frame(executor)
        self.frame(executor)
        self.assertEqual(executor.reason, "stamina:amount")

    def test_unresolved_ledger_blocks_a_start(self):
        executor = self.make([stamina_dialog()], spend=True)
        executor.ledger_pending = [{"key": "x", "state": "sent"}]
        executor.memory["last_done"] = {"action": "decide_route", "t": 0}
        self.frame(executor)
        self.frame(executor)
        self.assertEqual(executor.reason, "start_spend_uncertain")

    def test_not_sent_stops(self):
        executor = self.make([stage_select()], spend=True, authority=FakeAuthority(sent="not_sent"))
        self.frame(executor)
        rnd, image = self.frame(executor)
        executor.pick(None, image, rnd.slot.id)
        executor.settle_act()
        self.assertEqual(executor.reason, "click_not_sent:entry_next")

    def test_approved_tap_whose_guard_failed_is_withdrawn(self):
        authority = FakeAuthority(sent="not_sent")
        executor = self.make([stage_select()], spend=True, authority=authority)
        self.frame(executor)
        rnd, image = self.frame(executor)
        before = executor.memory
        executor.pick(None, image, rnd.slot.id)
        self.assertEqual(executor.memory["pending"]["action"], "entry_next")
        rnd, _ = self.frame(executor)                 # After never ran: the native guard refused the tap
        self.assertTrue(executor.active)
        self.assertIsNone(executor.pending_act)
        self.assertEqual(executor.unrun, ("entry_next", 1))
        self.assertEqual((rnd.kind, rnd.decision["action"]), ("act", "entry_next"))   # decided again, not "verify"
        self.assertEqual(before["acts"] + 1, rnd.memory["acts"])

    def test_input_disabled_session_never_approves(self):
        result = {"screen": "result", "in_stage283": True, "session": {},
                  "_targets": {"page": None, "loading": False, "buttons": {"ok": [1110, 645, 130, 50]}}}
        executor = self.make([result], input_enabled=False, spend=True)
        self.frame(executor)
        rnd, image = self.frame(executor)
        self.assertEqual(rnd.slot.name, "Result.Ok")
        self.assertFalse(executor.allow_start_spend)
        self.assertIsNone(executor.pick(None, image, rnd.slot.id))
        self.assertEqual(executor.reason, "input_disabled")

    def test_unrun_click_stops(self):
        executor = self.make([stage_select()], spend=True)
        self.frame(executor)
        for _ in range(ex.MAX_UNRUN + 1):
            self.frame(executor)                      # decided every frame, its Click node never ran
        self.assertEqual(executor.reason, "click_unavailable:entry_next")

    def test_slow_decision_is_dropped(self):
        executor = self.make([stage_select()], spend=True)
        self.frame(executor)
        real = executor.watcher.state

        def slow(frame):
            self.clock[0] += ex.DECISION_STALE_S + 0.5
            return real(frame)
        executor.watcher.state = slow
        rnd, image = self.frame(executor)
        self.assertEqual(rnd.kind, "stale")
        self.assertIsNone(executor.pick(None, image, rnd.slot.id))
        self.assertTrue(executor.state({"want": "wait"}, image))
        for _ in range(ex.MAX_STALE + 1):
            self.frame(executor)
        self.assertEqual(executor.reason, "decision_too_slow")

    def test_geometry_mismatch_pauses(self):
        state = stage_select()
        state["_targets"]["buttons"]["next"] = [900, 640, 160, 50]
        executor = self.make([state], spend=True)
        self.frame(executor)
        self.frame(executor)
        self.assertEqual(executor.reason, "geometry:entry_next")

    def test_done_finishes(self):
        top = {"screen": "entry", "in_stage283": True, "session": {},
               "_targets": {"page": "produce_top", "loading": False, "buttons": {"produce": [200, 250, 380, 200]}}}
        executor = self.make([top], option={"new_run": False})
        self.frame(executor)
        self.frame(executor)
        self.assertEqual(executor.finished, "done:runs")
        self.assertTrue(executor.stop_action({"reason": "halted"}))
        self.assertEqual(self.sink.items[-1][0], "stage283")
        self.assertTrue(self.sink.items[-1][1]["finished"])

    def test_navigation_from_home(self):
        executor = self.make([home(), home(), home(), {**stage_select(), "_targets": {
            "page": "produce_top", "loading": False, "buttons": {"produce": [200, 250, 380, 200]}}}],
            spend=True, home_label=True)
        self.frame(executor)
        rnd, image = self.frame(executor)
        self.assertEqual((rnd.kind, rnd.slot.name), ("act", "Nav.HomeStage283"))
        self.assertEqual(executor.pick(None, image, rnd.slot.id), tuple(ex.HOME_STAGE283_RECT))
        executor.settle_act()
        rnd, _ = self.frame(executor)
        self.assertEqual((rnd.kind, rnd.decision["reason"]), ("wait", "verify:nav_home_stage283"))
        rnd, _ = self.frame(executor)
        self.assertIsNone(executor.nav)
        self.assertEqual(rnd.kind, "wait")                  # 283ステージ page: the planner takes over

    def test_navigation_timeout(self):
        executor = self.make([home()], spend=True, home_label=True)
        self.frame(executor)
        rnd, image = self.frame(executor)
        executor.pick(None, image, rnd.slot.id)
        executor.settle_act()
        self.frame(executor, dt=ex.NAV_BUDGET_S + 1)
        self.assertEqual(executor.reason, "no_change:nav_home_stage283")

    def test_entry_away_goes_home_once(self):
        executor = self.make([{"screen": "unknown", "in_stage283": False, "_targets": {"page": None}}])
        image = np.zeros((720, 1280, 3), np.uint8)
        with patch.object(ex.Stage283Executor, "_entry_view", return_value="unknown"):
            self.assertFalse(executor.state({"want": "away"}, image))
            self.assertFalse(executor.state({"want": "away"}, image))
            self.assertTrue(executor.state({"want": "away"}, image))
            self.assertFalse(executor.state({"want": "away"}, image))
            self.assertFalse(executor.state({"want": "away"}, image))
            self.assertFalse(executor.state({"want": "away"}, image))
        self.assertEqual(executor.reason, "not_home")

# ---------------------------------------------------------------- recorded frames (private, opt-in)

AUDIT = os.environ.get("STAGE283_AUDIT_FRAMES")


@unittest.skipUnless(AUDIT and Path(AUDIT).is_dir(), "set STAGE283_AUDIT_FRAMES to the 12-18 audit frame folder")
class RecordedReplayTests(unittest.TestCase):
    def test_decided_taps_map_to_slots_and_pass_native_guards(self):
        import io
        from contextlib import redirect_stdout

        import tools.stage283_exec_replay as replay

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = replay.main([AUDIT, "--to", "120"])
        summary = json.loads(buffer.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(summary["slot_mismatch"], [])
        self.assertEqual(summary["guard_failed_n"], 0)
        self.assertEqual(summary["input_attempts"], 0)
        self.assertGreater(sum(summary["acts"].values()), 50)

    def test_pipeline_replay_entry_to_first_lesson(self):
        """Real Pipeline + Maa OCR + frame binder through ``run_stage283_offline``: 次へ → 決定 → 決定 → プロデュース開始
        (one grant) → レッスン開始; the 使用確認 frame shown again instead of the lesson stops the run."""
        from PIL import Image

        names = ["t00000.5.jpg", "t00004.5.jpg", "t00008.0.jpg", "t00027.5.jpg", "t00032.0.jpg", "t00027.5.jpg"]
        images = [np.ascontiguousarray(np.asarray(Image.open(Path(AUDIT) / n).convert("RGB"))[:, :, ::-1])
                  for n in names]
        store = Path(tempfile.mkdtemp(prefix="s283-pipe-"))
        self.addCleanup(shutil.rmtree, store, True)
        out = launcher.run_stage283_offline(images, ["click"] * len(images), {}, allow_spend=(SPEND,),
                                            task_options={"stage283": {"store_path": store / "session.json"}},
                                            timeout_s=240.0)
        scenario, session = out["scenario"], out["session"]
        self.assertEqual(scenario.actions, ["stage283-entry-next", "stage283-entry-unit-decide",
                                            "stage283-entry-route-decide", SPEND, "stage283-board-lesson-start"])
        self.assertEqual(len(scenario.spends), 1)
        self.assertEqual(session.reason, "no_change:start_lesson")      # the lesson never appeared: stop, no retry
        self.assertEqual(out["result"]["status"], "failed")
        self.assertFalse(scenario.refused)


NAV_CAPTURE = Path(os.environ.get("STAGE283_NAV_CAPTURE")
                   or ROOT / "dev_assets" / "private" / "captures-20261202-115012Z")


@unittest.skipUnless((NAV_CAPTURE / "frame-000002.png").is_file(), "private 2026-12-02 home -> 283ステージ capture")
class RecordedNavigationTests(unittest.TestCase):
    def test_home_to_stage_select_without_spend(self):
        """Home (real SC.Common.Home.Guard + 「283ステ」) → 283ステージ → プロデュース → ステージ選択, where a run without
        --allow-stage283-spend stops before setting up a new run."""
        from tools.replay_screenshots import read_png

        images = [read_png(NAV_CAPTURE / n) for n in ("frame-000002.png", "frame-000006.png", "frame-000009.png")]
        store = Path(tempfile.mkdtemp(prefix="s283-nav-"))
        self.addCleanup(shutil.rmtree, store, True)
        out = launcher.run_stage283_offline(images, ["click"] * len(images), {},
                                            task_options={"stage283": {"store_path": store / "session.json"}},
                                            timeout_s=180.0)
        scenario, session = out["scenario"], out["session"]
        self.assertEqual(scenario.actions, ["stage283-nav-home-stage283", "stage283-entry-produce"])
        self.assertEqual(scenario.spends, [])
        self.assertEqual(session.reason, "spend_not_allowed:new_run")


ROUTE_ORDER = ROOT / "dev_assets" / "private" / "stage283" / "route-order-20261218"


@unittest.skipUnless((ROUTE_ORDER / "order-after.png").is_file(), "private 2026-12-18 route / 心得 order frames")
class RouteAndOrderReplayTests(unittest.TestCase):
    """The two optional features through the real Pipeline, native guards, Maa OCR and Maa Swipe (offline)."""

    def run_frames(self, names, option, session=None):
        from tools.replay_screenshots import read_png

        folder = Path(tempfile.mkdtemp(prefix="s283-opt-"))
        self.addCleanup(shutil.rmtree, folder, True)
        if session:
            from agent.core.stage283_session import empty_session, save
            save({**empty_session(), **session}, folder / "session.json")
        images = [read_png(ROUTE_ORDER / f"{name}.png") for name in names]
        return launcher.run_stage283_offline(images, ["click"] * len(images), option, timeout_s=150.0,
                                             task_options={"stage283": {"store_path": folder / "session.json"}})

    def test_least_risk_route_taps_cells_then_decides(self):
        out = self.run_frames(["route-default"] + ["route-s2"] * 7, {"stage_route": 4})
        actions = out["scenario"].actions
        self.assertEqual(actions[0], "stage283-entry-route-cell1-s1")
        self.assertEqual(set(actions[1:-1]), {"stage283-entry-route-cell2-s1", "stage283-entry-route-cell3-s2",
                                              "stage283-entry-route-cell2-s3", "stage283-entry-route-cell3-s3"})
        self.assertEqual(actions[-1], "stage283-entry-route-decide")
        self.assertFalse(out["scenario"].refused)
        route = [e for e in out["session"].log if e["event"] == "act"][-1]
        self.assertIn("SELECT 1 risk", route["reason"])

    def test_insight_is_dragged_and_the_new_order_seen(self):
        from unittest.mock import patch

        names = ["ポジション：太陽と新星", "フィルムに焼き付く一瞬", "ポジション：星と月", "輝くワントーン", "自慢の引き出し"]
        want = [names[4], *names[:4]]
        with patch("agent.core.stage283_effects.recommended_order", return_value=want):
            out = self.run_frames(["order-before", "order-after"], {},
                                  {"insights": names, "insight_count": 5, "season": 2, "week": 8})
        self.assertEqual(out["scenario"].actions[0], "stage283-order-f10-t2")
        self.assertEqual(sum(a.startswith("stage283-order") for a in out["scenario"].actions), 1)
        from agent.core.stage283_session import load
        self.assertEqual(load(out["session"].watcher.store.path)["insights"], want)
        self.assertFalse(out["scenario"].refused)

    def test_insight_detail_dialog_is_closed(self):
        out = self.run_frames(["insight-detail", "order-after"], {"idle_pause_s": 30.0})
        self.assertEqual(out["scenario"].actions[0], "stage283-popup-insight-close")
        # four of the five names are unread: the frames after it are still understood
        self.assertFalse(any(e.get("screen") in (None, "unknown") for e in out["session"].log if e["event"] == "decide"))

    def test_a_refused_drag_is_given_up_without_stopping(self):
        from agent.core import stage283_auto as auto

        executor = ex.Stage283Executor(input_enabled=False)
        executor.authority = SimpleNamespace(clicks_since=lambda mark: "not_sent")
        executor.active = True
        for count in (1, 2):
            executor.memory = dict(auto.new_memory(), order_fails=count - 1)
            executor.pending_act = {"action": "drag_insight", "expect": {}, "slot": "Order.F5T3", "mark": 0, "consuming": False,
                                    "memory_before": executor.memory, "nav_before": None}
            self.assertTrue(executor._withdraw_unsent())
            self.assertEqual((executor.memory["order_fails"], executor.active), (count, True))


class Batch1PrepTests(unittest.TestCase):
    def test_slots_and_formation_layout_and_build_in_sync(self):
        from agent.core import card_inventory as ci
        from tools import stage283_exec_build as builder

        self.assertEqual(len(ex.SLOTS), 421)
        enabled = [s for s in ex.SLOTS if s.enabled]
        team = [s for s in ex.SLOTS if s.team_edit]
        self.assertEqual(len(enabled), 421)
        self.assertEqual(len(team), 72)
        self.assertTrue(all(s.enabled and not s.consuming and s.family == ex.TEAM_FAMILY for s in team))
        default_ids = ex.task_action_ids()
        self.assertFalse(any(s.id in default_ids for s in team))
        edit_ids = ex.task_action_ids(allow_team_edit=True)
        self.assertTrue(all(s.id in edit_ids for s in team))
        for idx in (1, 2, 3):
            self.assertIn(f"stage283-entry-route{idx}", ex.BY_ID)
            self.assertIn(f"stage283-end-group{idx}", ex.BY_ID)
        layout = ci.LAYOUTS["stage283_formation"]
        self.assertEqual(list(layout["boxes"].keys()), ["P", "S1", "S2", "S3", "S4"])
        self.assertEqual(builder.main(["--check"]), 0)

    def test_options_and_auto_team_refused_cleanly(self):
        opts = ex.options_of({"stage_route": 2, "end_groups": [1, 3], "team_source": "unit"})
        self.assertEqual((opts["stage_route"], opts["end_groups"], opts["team_source"]), (2, [1, 3], "unit"))
        self.assertEqual(ex.options_of({"stage_route": 4})["stage_route"], 4)
        for bad in ({"stage_route": 5}, {"auto_order": True}, {"end_groups": [1, 1]}, {"end_groups": [0]}, {"team_source": "other"}):
            with self.assertRaises(ValueError):
                ex.options_of(bad)
        executor = ex.Stage283Executor(input_enabled=False, owned_cards={"p": [], "s": []})
        with self.assertRaisesRegex(ValueError, "team_edit_not_ready"):
            executor.begin({"options": {"team_source": "auto"}})
        self.assertTrue(any(e["event"] == "auto_team_plan" for e in executor.log))


if __name__ == "__main__":
    unittest.main()
