"""283 Stage Auto-Team tests (T0 baseline, T1 model, T2 assignment/BFS, T3 preview/plumbing, T4 flow, T5-T6 replay).

Synthetic tests always run; private-frame replay tests skip cleanly when the capture folder or local OCR model is absent.
Zero live input, zero spend.
"""
from __future__ import annotations

import itertools
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from tests.private_frames import needs_frames

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.core import stage283_auto_read as ar
from agent.core import stage283_exec as ex
from agent.core import stage283_screen as sc
from agent.core import stage283_team as st
from agent.core import stage283_team_edit as te
from agent.core import wing_team_edit as wte

PRIVATE_CAP = ROOT / "dev_assets" / "private" / "captures-20261221-111312Z"
MODEL_DIR = ROOT / "dev_assets" / "private" / "models" / "ppocr_v6_small"
if not MODEL_DIR.is_dir():
    alt = ROOT.parents[2] / "dev_assets" / "private" / "models" / "ppocr_v6_small"
    if alt.is_dir():
        MODEL_DIR = alt


def setUpModule():
    # This computer's own 「not in the 283 list」 record must not decide what the made-up rosters recommend.
    from agent.core import stage283_team_observations as observations
    patcher = patch.object(observations, "UNLISTED", ROOT / "no-such-record.json")
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


def _card(cid: str, rarity: str = "SSR", max_levels=None):
    kind = "P" if cid.startswith("1") else "S"
    data = {"card_id": cid, "kind": kind, "idol": f"idol{cid[3:6]}", "rarity": f"{kind}_{rarity}"}
    if max_levels is not None:
        data["max_levels"] = max_levels
    return data


def _read_box(cid: str) -> dict:
    return {"card_id": cid, "status": "accepted", "candidates": [[cid, 0.99, 0.98]]}


def _team_map(p: str, s1: str, s2: str, s3: str, s4: str) -> dict[str, str]:
    return {"P": p, "S1": s1, "S2": s2, "S3": s3, "S4": s4}


def _find_baseline_frame(rel: str) -> Path | None:
    p = (ROOT / rel).resolve()
    return p if p.is_file() else None


class T0BaselineTests(unittest.TestCase):
    def test_baseline_frames_member_vs_position(self):
        frames = [
            _find_baseline_frame("../../captures-20261202-105152Z/frame-000102.png"),
            _find_baseline_frame("../../captures-20261202-105152Z/frame-000125.png"),
            _find_baseline_frame("dev_assets/private/captures-20261220-live/frames-02/frame-000689.png"),
        ]
        present = [p for p in frames if p is not None]
        if not present:
            self.skipTest("baseline T0 frames not present")
        import numpy as np
        from PIL import Image

        for path in present:
            rgb = np.asarray(Image.open(path).convert("RGB"))
            slots = ex.read_formation_slots(rgb)
            self.assertEqual(len(slots), 5, str(path))
            for k in ("P", "S1", "S2", "S3", "S4"):
                self.assertEqual(slots[k].get("status"), "accepted", f"{path} {k}")
            cur = {k: slots[k]["card_id"] for k in ("P", "S1", "S2", "S3", "S4")}
            owned = {"p": [cur["P"]], "s": [cur[f"S{i}"] for i in range(1, 5)]}
            prep = st.prepare(owned, current_cards=slots)
            self.assertEqual(prep["status"], "ok")
            # Member set matches 5/5.
            self.assertEqual({prep["p_card"], *prep["s_cards"]}, set(cur.values()))
            # T2 positional assignment keeps 0 edits when no position scores exist.
            assign = prep["placement"]
            self.assertEqual(assign["status"], "ok")
            self.assertEqual(assign["changed_slots"], [])
            plan = te.plan_edits(slots, assign["target_slots"])
            self.assertEqual((plan["status"], plan["edits"]), ("matched", 0))


class T1RecommendationTests(unittest.TestCase):
    def test_unknown_level_is_not_cap(self):
        p_id = "1040010010"
        s_ids = ["2040020010", "2040030010", "2040040010", "2040050010"]
        cards = {cid: _card(cid, "SSR", max_levels=None) for cid in [p_id, *s_ids]}
        res = st.prepare({"p": [p_id], "s": s_ids}, cards=cards, specialties={})
        self.assertEqual(res["status"], "ok")
        for cid in [p_id, *s_ids]:
            self.assertEqual(res["levels"][cid], {"value": 0, "source": "unknown"})
            self.assertEqual(res["evidence"][cid]["level_source"], "unknown")

    def test_brute_force_equivalence_on_small_pool(self):
        ps = ["1040010010", "1040020010", "1030030010"]
        ss = ["2040010020", "2040020020", "2040040010", "2040050010", "2040060010", "2040070010"]
        sp_map = {
            "1040010010": ("Vo",), "1040020010": ("Da", "Vo"), "1030030010": ("Vi",),
            "2040010020": ("Vo",), "2040020020": ("Da",), "2040040010": ("Vo",),
            "2040050010": ("Da",), "2040060010": ("Da",), "2040070010": ("Da",),
        }
        cards = {cid: _card(cid, "SR" if cid[2] == "3" else "SSR", max_levels={"0": 60, "4": 80}) for cid in ps + ss}
        owned = {"p": ps, "s": ss}
        res = st.choose(owned, cards, specialties=sp_map)
        self.assertEqual(res["status"], "ok")
        chosen_p = res["p_card"]
        chosen_s = set(res["s_cards"])
        # Brute force every legal 5-card team across all 3 axes.
        best_val = None
        best_team = None
        for axis in st.ATTRIBUTES:
            for p in ps:
                p_idol = cards[p]["idol"]
                for four in itertools.combinations(ss, 4):
                    idols = {p_idol, *(cards[s]["idol"] for s in four)}
                    if len(idols) != 5:
                        continue
                    matched = sum(1 for s in four if sp_map[s][:1] == (axis,))
                    p_match = 2 if sp_map[p][:1] == (axis,) else (1 if axis in sp_map[p] else 0)
                    r_sum = sum(st.RARITY_RANK[cards[c]["rarity"][2:]] for c in (p, *four))
                    val = (matched, p_match, 0, r_sum, 300)
                    if best_val is None or val > best_val:
                        best_val = val
                        best_team = (axis, p, set(four))
        self.assertEqual(res["main_attr"], best_team[0])
        self.assertEqual(chosen_p, best_team[1])
        self.assertEqual(chosen_s, best_team[2])

    def test_version_deterministic_and_refusals(self):
        owned_a = {"p": ["1040010010"], "s": ["2040020010", "2040030010", "2040040010", "2040050010"]}
        owned_b = {"p": ["1040010010"], "s": list(reversed(owned_a["s"]))}
        v1 = st.input_version(owned_a, main_attr="Vo", unit_slot=2, role_target="flush")
        v2 = st.input_version(owned_b, main_attr="Vo", unit_slot=2, role_target="flush")
        v3 = st.input_version(owned_a, main_attr="Da", unit_slot=2, role_target="flush")
        self.assertEqual(v1, v2)
        self.assertNotEqual(v1, v3)

        self.assertEqual(st.prepare({"p": [], "s": []})["status"], "empty")
        cards = {cid: _card(cid, "SSR") for cid in [*owned_a["p"], *owned_a["s"]]}
        bad_p = st.prepare(owned_a, p_card="1999999999", cards=cards, specialties={})
        self.assertEqual(bad_p["status"], "rejected")
        self.assertIn("p_card_unusable", bad_p["notes"])
        few = st.prepare({"p": ["1040010010"], "s": owned_a["s"][:3]}, cards=cards, specialties={})
        self.assertEqual(few["status"], "rejected")
        self.assertIn("not_enough_s_cards", few["notes"])


class T2PositionAndEditTests(unittest.TestCase):
    # Distinct idols: a=001, b=002, c=003, d=004, e=005, f=006
    A1, A2 = "1040010010", "2040010020"
    B1, B2 = "2040020010", "1040020020"
    C1, D1, E1, F1, PF1 = "2040030010", "2040040010", "2040050010", "2040060010", "1040060010"

    def test_table_cases(self):
        cur = _team_map(self.A1, self.B1, self.C1, self.D1, self.E1)
        # 1. Same members, permuted S, no position scores -> 0 edits.
        assign1 = te.assign_positions(cur, self.A1, [self.E1, self.B1, self.D1, self.C1])
        self.assertEqual(assign1["changed_slots"], [])
        self.assertEqual(te.plan_edits(cur, assign1["target_slots"])["status"], "matched")

        # 2. Replace S2 C1 -> F1 only.
        assign2 = te.assign_positions(cur, self.A1, [self.B1, self.D1, self.F1, self.E1])
        plan2 = te.plan_edits(cur, assign2["target_slots"])
        self.assertEqual(plan2["status"], "planned")
        self.assertEqual(len(plan2["steps"]), 1)
        self.assertEqual((plan2["steps"][0]["slot"], plan2["steps"][0]["to"]), ("S2", self.F1))

        # 3. b2 / f1 c1 d1 e1 -> S1 first (B1->F1), then P (A1->B2).
        t3 = _team_map(self.B2, self.F1, self.C1, self.D1, self.E1)
        plan3 = te.plan_edits(cur, t3)
        self.assertEqual([(s["slot"], s["to"]) for s in plan3["steps"]], [("S1", self.F1), ("P", self.B2)])

        # 4. f1 / a2 c1 d1 e1 -> P first (A1->PF1), then S1 (B1->A2).
        t4 = _team_map(self.PF1, self.A2, self.C1, self.D1, self.E1)
        plan4 = te.plan_edits(cur, t4)
        self.assertEqual([(s["slot"], s["to"]) for s in plan4["steps"]], [("P", self.PF1), ("S1", self.A2)])

        # 5. Cyclic P/S conflict b2 / a2 c1 d1 e1: P takes b2 (確認, S1 empties), then S1 is filled. Blocked without it.
        t5 = _team_map(self.B2, self.A2, self.C1, self.D1, self.E1)
        planned5 = te.plan_edits(cur, t5)
        self.assertEqual([(s["kind"], s["slot"], s["from"], s["to"], s.get("vacates")) for s in planned5["steps"]],
                         [("replace", "P", self.A1, self.B2, "S1"), ("pick", "S1", None, self.A2, None)])
        plan5 = te.plan_edits(cur, t5, allow_replace=False)
        self.assertEqual((plan5["status"], plan5["reason"], plan5["edits"]), ("blocked", "cyclic_idol_conflict", 0))

        # 6. Hard constraints S1=c1, S2=b1 -> blocked without s_swap; 1 step with s_swap=True.
        assign6 = te.assign_positions(cur, self.A1, [self.B1, self.C1, self.D1, self.E1],
                                      hard_constraints={"S1": self.C1, "S2": self.B1})
        self.assertEqual(assign6["status"], "ok")
        self.assertEqual((assign6["target_slots"]["S1"], assign6["target_slots"]["S2"]), (self.C1, self.B1))
        self.assertEqual(te.plan_edits(cur, assign6["target_slots"], allow_s_swap=False)["status"], "blocked")
        swap_plan = te.plan_edits(cur, assign6["target_slots"], allow_s_swap=True)
        self.assertEqual((swap_plan["status"], swap_plan["edits"], swap_plan["steps"][0]["kind"]), ("planned", 1, "s_swap"))

        # 7. Loading / dimmed overlay -> wait.
        es = te.new_edit_state()
        obs = {"page": "unit_select", "loading": True, "unit_slot": 1, "cards": cur}
        step = te.plan_team_step(obs, {"status": "ok", "unit_slot": 1, "p_card": self.A1, "s_cards": [self.B1, self.C1, self.D1, self.E1]}, es)
        self.assertEqual(step["action"], "wait")

    def test_all_24_permutations_zero_edits(self):
        base_s = [self.B1, self.C1, self.D1, self.E1]
        for perm in itertools.permutations(base_s):
            cur = _team_map(self.A1, *perm)
            assign = te.assign_positions(cur, self.A1, base_s)
            self.assertEqual(assign["changed_slots"], [])
            plan = te.plan_edits(cur, assign["target_slots"])
            self.assertEqual((plan["status"], plan["edits"]), ("matched", 0))

    def test_verify_final_slots_is_positional(self):
        cur = _team_map(self.A1, self.C1, self.B1, self.D1, self.E1)
        want = _team_map(self.A1, self.B1, self.C1, self.D1, self.E1)
        res = te.verify_final_slots(cur, want)
        self.assertFalse(res["ok"])
        self.assertEqual(set(res["mismatched"]), {"S1", "S2"})


class T3PreviewAndPlumbingTests(unittest.TestCase):
    def test_advisor_preview_cli_parity_and_empty(self):
        with tempfile.TemporaryDirectory() as td:
            prof = Path(td) / "profile.json"
            prof.write_text(json.dumps({"schema_version": 1, "prefs": {"owned_cards": {"p": [], "s": []}}}), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-X", "utf8", "tools/stage283_team_advisor.py",
                 "--preview", "--owned", str(prof), "--stat", "Vo", "--slot", "3", "--role-target", "flush", "--req-id", "7"],
                cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = json.loads(proc.stdout)
            self.assertEqual((out["status"], out["req_id"], out["unit_slot"]), ("empty", 7, 3))

    def test_ui_engine_attaches_and_redacts_owned_cards(self):
        from tools import ui_engine

        owned = {"p": ["1040010010"], "s": ["2040020010", "2040030010", "2040040010", "2040050010"]}
        cards = {cid: _card(cid) for cid in [*owned["p"], "1040060010", *owned["s"]]}
        self.enterContext(patch.object(st, "_default_library", return_value=(cards, "test")))
        profile = {"stage283_auto": {"slot": 2, "stat": "Vo", "team": "auto", "runs": 2, "role_target": "straight"}, "owned_cards": owned}
        cfg = ui_engine.stage283_run_config(profile, allow_stage283_spend=True)
        opt = cfg["tasks"][0]["option"]
        self.assertEqual(opt["team_source"], "auto")
        self.assertEqual(opt["owned_cards"]["p"], ["1040010010"])
        self.assertEqual(len(opt["owned_cards"]["s"]), 4)
        self.assertTrue(isinstance(opt["team_version"], str) and len(opt["team_version"]) == 16)
        preview = st.prepare(owned, main_attr="Vo", unit_slot=2, role_target="straight")
        self.assertEqual(opt["team_version"], preview["version"])
        self.assertEqual(opt["team_members"], [preview["p_card"], *preview["s_cards"]])
        self.assertEqual(ex.options_of(opt)["role_target"], "straight")
        with self.assertRaises(ValueError):
            ex.options_of({"role_target": "other"})
        # Do not silently replace a stale preview with the computed team in the launch configuration.
        profile["stage283_auto"].update(team_version="old", team_members=opt["team_members"])
        self.assertEqual(ui_engine.stage283_run_config(profile)["tasks"][0]["option"]["team_version"], "old")

        # A P card chosen on the page is planned around, never replaced by the best one.
        two = {"p": ["1040010010", "1040060010"], "s": owned["s"]}
        for chosen in two["p"]:
            picked = ui_engine.stage283_run_config({"stage283_auto": {"team": "auto", "p": chosen}, "owned_cards": two})
            o = picked["tasks"][0]["option"]
            self.assertEqual((o["p_card"], o["team_members"][0]), (chosen, chosen))
            run = ex.Stage283Executor(input_enabled=False)
            run.begin({"options": o})
            self.assertEqual(run.auto_team_plan["version"], o["team_version"])
        self.assertNotIn("p_card", ui_engine.stage283_run_config(
            {"stage283_auto": {"team": "unit", "p": "1040010010"}, "owned_cards": two})["tasks"][0]["option"])
        with self.assertRaises(ValueError):
            ex.options_of({"p_card": "2040010010"})

        # Executor logs redact owned_cards and refuse live edit unless allow_team_edit=True.
        executor = ex.Stage283Executor(input_enabled=False)
        with self.assertRaisesRegex(ValueError, "team_edit_not_ready"):
            executor.begin({"options": {"team_source": "auto", "owned_cards": owned, "team_version": opt["team_version"]}})
        # With allow_team_edit=True, begin initializes memory["team_edit"] and redacts owned_cards.
        executor2 = ex.Stage283Executor(input_enabled=False)
        self.assertTrue(executor2.begin({"options": {"team_source": "auto", "owned_cards": owned,
                                                     "team_version": opt["team_version"], "allow_team_edit": True}}))
        self.assertIn("team_edit", executor2.memory)
        begin_ev = next(e for e in executor2.log if e["event"] == "begin")
        self.assertEqual(begin_ev["options"]["owned_cards"], {"p": 1, "s": 4})

    def test_ui_team_preview_key_and_stale_guard(self):
        if shutil.which("node") is None:
            self.skipTest("node not installed")
        from tests.test_ui_stage283 import Stage283ViewTests

        out = Stage283ViewTests().run_node("""
const A = await import('./ui/components/stage283-auto.js');
const k1 = A.teamPreviewKey({ p: ['1040010010'], s: ['2040020010'] }, 'auto', 1, 'auto');
const k2 = A.teamPreviewKey({ p: ['1040010010'], s: ['2040020010'] }, 'Vo', 1, 'auto');
const k3 = A.teamPreviewKey({ p: ['1040010010'], s: ['2040020010'], details: { '2040020010': { level: 80 } } }, 'auto', 1, 'auto');
const loading = A.previewStage283Team({ status: 'loading' });
const rejected = A.previewStage283Team({ status: 'rejected', reason: '缺少可用 P 卡' });
const detail = A.previewStage283Team({ status: "ok", p_card: "p", s_cards: ["a", "b", "c", "d"],
  evidence: { a: { skill: { condition: "change", threshold: 14, tag: "メンタル", amount: 50 } },
    b: { skill_tag: "×センス" }, c: { skill: { condition: "two_pair", threshold: 8, tag: "×センス", amount: 1.3 } } } });
console.log(JSON.stringify({ diffAttr: k1 !== k2, diffLv: k1 !== k3, loading: loading.status,
  rejected: rejected.reason, evidence: detail.sCards.map((card) => card.evidence) }));
""")
        self.assertTrue(out["diffAttr"])
        self.assertTrue(out["diffLv"])
        self.assertEqual(out["loading"], "loading")
        self.assertEqual(out["rejected"], "缺少可用 P 卡")
        self.assertEqual(out["evidence"], ["换牌 14 次 · 精神 +50", "支援技能 · 感性倍率", "两对 8 次 · 感性 ×1.3", ""])


class T4SimulatedFlowTests(unittest.TestCase):
    A1, B1, C1, D1, E1, F1 = "1040010010", "2040020010", "2040030010", "2040040010", "2040050010", "2040060010"

    def test_no_change_after_open_has_a_bound(self):
        plan = dict(status="ok", unit_slot=2, p_card=self.A1, s_cards=[self.B1, self.F1, self.D1, self.E1])
        obs = dict(page="unit_select", unit_slot=2, cards=_team_map(self.A1, self.B1, self.C1, self.D1, self.E1))
        edit = te.new_edit_state()
        self.assertEqual(te.plan_team_step(obs, plan, edit)["action"], "open_slot")
        for _ in range(te.MAX_WAIT_FRAMES + 1):
            result = te.plan_team_step(obs, plan, edit)
        self.assertEqual(result["reason"], "team_edit_open_no_change")

    def test_single_s2_edit_flow_and_safety_pauses(self):
        cur = _team_map(self.A1, self.B1, self.C1, self.D1, self.E1)
        plan = {"status": "ok", "unit_slot": 2, "p_card": self.A1, "s_cards": [self.B1, self.F1, self.D1, self.E1]}
        es = te.new_edit_state()

        s1 = te.plan_team_step({"page": "unit_select", "unit_slot": 2, "cards": cur}, plan, es)
        self.assertEqual((s1["action"], s1["slot"], s1["to"]), ("open_slot", "S2", self.F1))

        # Loading picker waits.
        self.assertEqual(te.plan_team_step({"page": "team_picker", "loading": True}, plan, es)["action"], "wait")

        # Unique tile on top row picks once.
        tile = {"slot": "r1c1", "card_id": self.F1, "status": "accepted", "candidates": [[self.F1, 0.99, 0.98]]}
        s2 = te.plan_team_step({"page": "team_picker", "picker_kind": "support", "picker_offset": 184,
                                "picker_tiles": [tile], "picker_filter_on": False}, plan, es)
        self.assertEqual((s2["action"], s2["card"]), ("pick_card", self.F1))

        # Still on picker after tap -> wait (never double-tap).
        s3 = te.plan_team_step({"page": "team_picker", "picker_kind": "support", "picker_offset": 184,
                                "picker_tiles": [tile]}, plan, es)
        self.assertEqual(s3["action"], "wait")

        # Back on unit_select with S2 updated -> done.
        after = dict(cur, S2=self.F1)
        s4 = te.plan_team_step({"page": "unit_select", "unit_slot": 2, "cards": after}, plan, es)
        self.assertEqual((s4["action"], s4["edits_done"]), ("done", 1))

        # Wrong picker pauses immediately.
        es_bad = te.new_edit_state()
        te.plan_team_step({"page": "unit_select", "unit_slot": 2, "cards": cur}, plan, es_bad)
        self.assertEqual(te.plan_team_step({"page": "team_picker", "picker_kind": "produce"}, plan, es_bad)["reason"],
                         "team_edit_wrong_picker")

        # A filter left on is reset before the wanted idol is ticked (2026-12-23; it used to pause).
        es_flt = te.new_edit_state()
        te.plan_team_step({"page": "unit_select", "unit_slot": 2, "cards": cur}, plan, es_flt)
        with patch("agent.core.stage283_filter.names_of", return_value=["結華"]):
            step = te.plan_team_step({"page": "team_picker", "picker_kind": "support", "picker_filter_on": True,
                                      "filter_ready": True, "settled": True, "picker_offset": 184,
                                      "picker_tiles": [{"slot": "r1c1", "card_id": self.B1, "status": "accepted",
                                                        "candidates": [[self.B1, 0.99, 0.98]]}]}, plan, es_flt)
        self.assertEqual((step["action"], es_flt["filter"]["reset"]), ("filter_open", True))

        # Confirm dialog pauses immediately.
        es_dlg = te.new_edit_state()
        te.plan_team_step({"page": "unit_select", "unit_slot": 2, "cards": cur}, plan, es_dlg)
        self.assertEqual(te.plan_team_step({"page": "popup", "dimmed": True, "popup_title": "確認",
                                            "popup_body": "ユニット内の同一のアイドルが外れてしまいますが"}, plan, es_dlg)["reason"],
                         "team_edit_confirm_dialog")

        # Unexpected post-pick change (S3 changed instead of S2) pauses.
        es_unx = te.new_edit_state()
        te.plan_team_step({"page": "unit_select", "unit_slot": 2, "cards": cur}, plan, es_unx)
        te.plan_team_step({"page": "team_picker", "picker_kind": "support", "picker_offset": 184, "picker_tiles": [tile]},
                          plan, es_unx)
        wrong_after = dict(cur, S3=self.F1)
        self.assertEqual(te.plan_team_step({"page": "unit_select", "unit_slot": 2, "cards": wrong_after}, plan, es_unx)["reason"],
                         "team_edit_unexpected_change")


class SameIdolReplaceTests(unittest.TestCase):
    """P holds a1, S1 holds b1; the team wants P b2 and S1 a2. No plain order exists."""
    A1, A2, B1, B2 = "1040010010", "2040010020", "2040020010", "1040020020"
    C1, D1, E1 = "2040030010", "2040040010", "2040050010"
    BODY = "ユニット内の同ーのアイドルが外れてしまいますが"

    def setUp(self):
        self.cur = _team_map(self.A1, self.B1, self.C1, self.D1, self.E1)
        self.plan = dict(status="ok", unit_slot=2, p_card=self.B2, s_cards=[self.A2, self.C1, self.D1, self.E1])
        self.edit = te.new_edit_state()

    def step(self, **obs):
        return te.plan_team_step(obs, self.plan, self.edit)

    def unit(self, **changes):
        return self.step(page="unit_select", unit_slot=2, cards=dict(self.cur, **changes))

    def pick(self, card, kind):
        return self.step(page="team_picker", picker_kind=kind, picker_offset=184,
                         picker_tiles=[{"slot": "r1c1", "card_id": card, "status": "accepted"}])

    def dialog(self, **obs):
        return self.step(**{"page": "popup", "dimmed": True, "popup_title": "確認", "popup_body": self.BODY,
                            "popup_ok": True, **obs})

    def to_dialog(self):
        self.assertEqual(self.unit()["slot"], "P")
        self.assertEqual(self.pick(self.B2, "produce")["action"], "pick_card")

    def test_p_and_s_conflict_runs_to_the_exact_team(self):
        self.to_dialog()
        self.assertEqual(self.dialog(popup_ok=False)["action"], "wait")
        self.assertEqual(self.dialog()["action"], "confirm_replace")
        self.assertEqual(self.dialog()["action"], "wait")           # OK is pressed once
        self.assertEqual(self.step(page="team_picker", picker_kind="produce")["action"], "wait")
        for empty in ({"blank": True}, {"status": "rejected"}):       # an empty 283 slot has no sample yet
            edit = json.loads(json.dumps(self.edit))
            opened = te.plan_team_step(dict(page="unit_select", unit_slot=2, cards=dict(self.cur, P=self.B2, S1=empty)),
                                       self.plan, edit)
            self.assertEqual((opened["action"], opened["slot"], opened["to"]), ("open_slot", "S1", self.A2))
        self.unit(P=self.B2, S1={"blank": True})
        self.assertEqual(self.unit(P=self.B2, S1={"blank": True})["reason"], "opening_picker")
        self.assertEqual(self.pick(self.A2, "support")["action"], "pick_card")
        done = self.unit(P=self.B2, S1=self.A2)
        self.assertEqual((done["action"], done["edits_done"]), ("done", 2))

    def test_a_unit_that_starts_with_empty_slots_is_filled(self):
        self.plan.update(p_card=self.A1, s_cards=[self.B1, self.C1, self.D1, self.E1])
        empty = {"S1": {"blank": True}, "S3": {"blank": True}}
        self.assertEqual([self.unit(**empty)["action"] for _ in range(te.BLANK_WAITS)], ["wait"] * te.BLANK_WAITS)
        opened = self.unit(**empty)
        self.assertEqual((opened["action"], opened["slot"], opened["to"]), ("open_slot", "S1", self.B1))
        self.pick(self.B1, "support")
        opened = self.unit(S3={"blank": True})
        self.assertEqual((opened["action"], opened["slot"], opened["to"]), ("open_slot", "S3", self.D1))
        self.pick(self.D1, "support")
        self.assertEqual(self.unit()["action"], "done")
        self.assertEqual(self.unit(S2={"blank": True})["action"], "wait")     # a filled slot must not read empty later

    def test_unexpected_results_and_dialogs_stop(self):
        self.to_dialog()
        self.dialog()
        self.assertEqual(self.unit(P=self.B2, S1={"blank": True}, S3=self.B1)["reason"], "team_edit_unexpected_change")
        self.setUp()
        self.to_dialog()
        self.assertEqual(self.dialog(popup_body="別の確認")["reason"], "team_edit_popup")
        self.setUp()
        self.to_dialog()
        self.dialog()
        for _ in range(te.MAX_WAIT_FRAMES + 1):
            last = self.dialog()
        self.assertEqual(last["reason"], "team_edit_confirm_timeout")

    def test_a_finished_slot_is_never_vacated(self):
        # S2 wants an idol that sits in S1, and S1 is already right: no legal team, no edit.
        target = _team_map(self.A1, self.B1, "2040020020", self.D1, self.E1)
        self.assertEqual(te.plan_edits(self.cur, target)["status"], "blocked")


class T5T6RealFrameReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not PRIVATE_CAP.is_dir() or not (MODEL_DIR / "rec.onnx").is_file():
            raise unittest.SkipTest("private captures-20261221-111312Z or OCR model not available")
        tools_dir = str(ROOT / "tools")
        if tools_dir not in sys.path:
            sys.path.insert(0, tools_dir)
        from tools import stage283_watch_worker as worker
        cls.read = worker.CachedReader(worker.maa_line_reader(MODEL_DIR))

    def _frame(self, n: int):
        import numpy as np
        from PIL import Image
        return np.asarray(Image.open(PRIVATE_CAP / f"frame-{n:06d}.png").convert("RGB"))

    @needs_frames("captures-20261221-111312Z/frame-000139.png")
    def test_screen_detect_and_read_targets(self):
        # Dimmed sort/confirm overlays must NEVER classify as week_board.
        for n in (48, 100, 139):
            f = self._frame(n)
            self.assertTrue(sc.dimmed(f), f"frame-{n} should be dimmed")
            self.assertNotEqual(sc.classify(f), "week_board", f"frame-{n} misclassified as week_board")
        # P and S pickers detected cleanly.
        det28 = sc.detect(self._frame(28), self.read)
        self.assertEqual((det28.screen, det28.kind), ("team_picker", "produce"))
        for n in (65, 94, 117, 136):
            det = sc.detect(self._frame(n), self.read)
            self.assertEqual((det.screen, det.kind), ("team_picker", "support"), f"frame-{n}")
        # Filtered S picker reports picker_filter_on=True.
        t136 = ar.read_targets(self._frame(136), self.read, {"screen": "team_picker"})
        self.assertEqual(t136["page"], "team_picker")
        self.assertTrue(t136.get("picker_filter_on"), t136)
        # Same-idol confirmation popup (139) detected with body and cancel.
        from agent.core import stage283_read as reader
        det139 = sc.detect(self._frame(139), self.read, dialog_title=lambda fr: reader.read_dialog_title(fr, self.read))
        self.assertEqual(det139.screen, "popup")
        t139 = ar.read_targets(self._frame(139), self.read, {"screen": "popup"})
        self.assertEqual(t139["title"], "確認")
        self.assertRegex(t139.get("body") or "", r"同[一ー]のアイドル")
        self.assertIn("cancel", t139["buttons"])
        slot = ex.choose_slot("team_confirm_replace", t139["buttons"]["ok"])
        self.assertEqual(slot.name, "Team.ReplaceOk")

    def test_live_list_bottom_and_replaced_slot(self):
        """2026-12-23 live samples: the real list bottom (three badges hide the art) and the slot emptied by OK."""
        import numpy as np
        from PIL import Image
        from agent.core import stage283_picker as picker
        runs = ROOT / "dev_assets" / "private" / "stage283" / "auto-runs"
        bottom = runs / "20261223T225905-94fc3502db2e-team_edit_scan_incomplete.png"
        emptied = runs / "team-b495aee322e0" / "021-team_open_slot.png"
        if not bottom.is_file() or not emptied.is_file():
            self.skipTest("private 2026-12-23 team frames not available")
        load = lambda path: np.asarray(Image.open(path).convert("RGB"))
        obs = {**picker.read_picker(load(bottom)), "picker_kind": "support"}
        self.assertTrue(obs["picker_at_bottom"])
        hidden = [t["slot"] for t in obs["picker_tiles"] if t["status"] != "accepted" and not t.get("blank")]
        self.assertEqual(hidden, [t["slot"] for t in obs["picker_tiles"] if t["in_unit"]])
        self.assertEqual(len(hidden), 3)
        state = te.new_edit_state()
        state["picker_visit"] = {"wait": 0, "stalls": 0, "from_top": True}
        step = {"kind": "pick", "slot": "S2", "to": "2040030100", "picker_kind": "support"}
        got = picker.picker_step(obs, state, step, max_scrolls=te.MAX_SCROLLS)
        self.assertEqual(got["reason"], "team_edit_card_not_found")
        self.assertIn("2020020010", got["seen"])
        cards = ex.read_formation_slots(load(emptied))
        self.assertTrue(cards["S1"].get("blank"), cards["S1"])
        self.assertEqual([cards[s]["status"] for s in ("P", "S2", "S3", "S4")], ["accepted"] * 4)

    @needs_frames("captures-20261221-111312Z/frame-000139.png")
    def test_native_guards_on_team_frames(self):
        from tests.maa_probe import NodeProbe
        probe = NodeProbe()
        hits = lambda n, guard: probe.hits(PRIVATE_CAP / f"frame-{n:06d}.png", ex.GUARD_PREFIX + guard)
        for guard, yes, no in (("UnitSlot", (25, 62), (28, 65, 139)), ("TeamPicker", (28, 65, 94), (25,)),
                               ("PopupTeamReplace", (139,), (25, 65, 100))):
            for n in yes:
                self.assertTrue(hits(n, guard), (guard, n))
            for n in no:
                self.assertFalse(hits(n, guard), (guard, n))

    @needs_frames("captures-20261221-111312Z/frame-000156.png")
    def test_info_page_charge_follows_the_card_across_positions(self):
        from agent.core.stage283_team_skills import read_skills
        from agent.core.stage283_team_observations import snapshot

        def observations(n, tab):
            frame = self._frame(n)
            return snapshot(ex.read_formation_slots(frame), None, tab, read_skills(frame, self.read))

        self.assertFalse(read_skills(self._frame(156), self.read))
        before = observations(184, 2)
        after = observations(192, 2)
        self.assertEqual({cid: row["skill"] for cid, row in before.items()},
                         {cid: row["skill"] for cid, row in after.items()})
        self.assertEqual(sum(before[c]["position"] != after[c]["position"] for c in before), 2)
        skills = {row["position"]: row["skill"] for row in before.values()}
        self.assertTrue(skills["P"]["display_max"])
        self.assertEqual(skills["P"]["amount"], 21)
        self.assertEqual((skills["S"]["condition"], skills["S"]["tag"], skills["S"]["amount"]),
                         ("two_pair", "×センス", 1.3))
        self.assertEqual(skills["O"]["amount"], 60)
        self.assertEqual((skills["N"]["condition"], skills["N"]["threshold"], skills["N"]["amount"]),
                         ("change", 14, 50))
        other = {row["position"]: row["skill"] for row in observations(180, 3).values()}
        self.assertEqual((other["P"]["amount"], other["S"]["amount"], other["L"]["amount"]), (27, 15, 30))

    @needs_frames("captures-20261221-111312Z/frame-000156.png")
    def test_selected_team_learns_without_editing_or_extra_actions(self):
        import numpy as np
        from agent.core.stage283_team_observations import observed_for
        from tools.ui_engine import stage283_run_config

        slots = ex.read_formation_slots(self._frame(156))
        owned = {"p": [slots["P"]["card_id"]], "s": [slots[s]["card_id"] for s in te.S_SLOTS],
                 "details": {v["card_id"]: {"limit_break": 1} for v in slots.values()}}
        opt = stage283_run_config({"stage283_auto": {"slot": 2, "team": "unit"},
                                   "owned_cards": owned})["tasks"][0]["option"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for n in (156, 158):
                x = ex.Stage283Executor(read=self.read, store_path=root / "session.json",
                                        ledger=root / "ledger.json", clock=lambda: 1., input_enabled=False)
                x.begin({"options": opt})
                frame = np.ascontiguousarray(self._frame(n)[:, :, ::-1])
                first = x._compute(("offline", n), frame, 1.)
                self.assertEqual(first.kind, "wait")
                x.memory = first.memory
                second = x._compute(("offline", n + 1), frame, 1.)
                self.assertEqual(second.decision.get("action"), "decide_unit")
            tags, bonuses, skills = observed_for(owned, root / "team-observations.json", include_skills=True)
            self.assertEqual(tags[owned["s"][0]], "×センス")
            self.assertEqual(bonuses[owned["s"][0]]["Vo"], 10)
            self.assertEqual(skills[owned["s"][3]]["amount"], 50)

    @needs_frames("captures-20261221-111312Z/frame-000094.png")
    def test_executor_including_navigation_and_fresh_frames(self):
        # Use the actual watcher, page readers, planner and geometry. Only advance the in-memory
        # result, never call pick(), register a controller or dispatch a click.
        import numpy as np
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        frames = {n: np.ascontiguousarray(self._frame(n)[:, :, ::-1]) for n in (21, 25, 28, 62, 65, 94, 115)}
        cards = ex.read_formation_slots(self._frame(115))
        owned = {"p": [cards["P"]["card_id"]], "s": [cards[slot]["card_id"] for slot in te.S_SLOTS]}

        def run(**options):
            x = ex.Stage283Executor(read=self.read, store_path=root / "session.json",
                                    ledger=root / "ledger.json", clock=lambda: 1., input_enabled=False)
            x.begin({"options": dict(team_source="auto", unit_slot=2, allow_team_edit=True, **options)})
            return x

        def advance(x, seq):
            result = []
            for n in seq:
                r = x._compute(("offline", n), frames[n], 1.)
                self.assertFalse(r.decision.get("reason", "").startswith("decide_error"), r.decision)
                x.memory = r.memory
                result.append(r.decision.get("action", r.kind))
                if r.kind == "pause":
                    break
            return result

        for bad in ({}, {"owned_cards": owned, "team_version": "stale"},
                    {"owned_cards": owned, "team_members": [owned["p"][0], *owned["s"][:3], "2040990010"]}):
            x = run(**bad)
            self.assertEqual(advance(x, [25, 25])[-1], "pause")
        x = run(owned_cards=owned)
        self.assertEqual(advance(x, [21, 21, 25, 25, 28, 28, 62, 62, 65, 65, 115, 115]),
                         ["wait", "choose_unit", "wait", "team_open_slot", "wait", "team_pick_card",
                          "wait", "team_open_slot", "wait", "team_pick_card", "wait", "decide_unit"])
        self.assertEqual(x.memory["team_edit"]["done_slots"], ["P", "S1"])
        from agent.core.stage283_team_observations import observed_for
        tags, bonuses = observed_for(owned, root / "team-observations.json")
        self.assertCountEqual(tags, owned["s"])
        self.assertEqual(bonuses, {})  # the fixture has no training details
        self.assertEqual(advance(x, [115]), ["wait"])
        x = run(owned_cards=owned)
        self.assertEqual(advance(x, [115, 115]), ["wait", "decide_unit"])
        x = run(owned_cards=owned, team_only=True)     # verified team -> finished, 決定 is never decided
        self.assertEqual(advance(x, [115, 115]), ["wait", "pause"])
        self.assertEqual(x._compute(("offline", 115), frames[115], 1.).decision["reason"], "done:team_ready")
        x = run(owned_cards=owned)
        self.assertEqual(advance(x, [25, 25, 28, 28])[-1], "team_pick_card")
        self.assertEqual(advance(x, [21, 21])[-1], "pause")
        # A picker left open by an earlier stop is closed first, then the edit starts from the formation.
        x = run(owned_cards=owned)
        self.assertEqual(advance(x, [94, 62, 62]), ["team_back", "wait", "team_open_slot"])
        x = run(owned_cards=owned)
        self.assertEqual(advance(x, [62, 62, 94, 94, 94]),
                         ["wait", "team_open_slot", "wait", "team_filter_open", "wait"])

    @needs_frames("captures-20261221-111312Z/frame-000192.png")
    def test_real_swap_replays(self):
        from agent.core import card_inventory as ci
        from agent.core import wing_unit_check as wuc
        idx = wuc.card_index()

        # 0-edit matched on frame-000021 (Unit 1) and frame-000184 (Unit 2 after edits).
        for n in (21, 184):
            slots = ex.read_formation_slots(self._frame(n))
            cur = {k: slots[k]["card_id"] for k in ("P", "S1", "S2", "S3", "S4")}
            es = te.new_edit_state()
            plan = {"status": "ok", "unit_slot": 1 if n == 21 else 2,
                    "p_card": cur["P"], "s_cards": [cur[f"S{i}"] for i in range(1, 5)]}
            step = te.plan_team_step({"page": "unit_select", "unit_slot": plan["unit_slot"], "cards": slots}, plan, es)
            self.assertEqual((step["action"], step["edits_done"]), ("done", 0))

        # Real P swap: frame-000025 -> 28 (produce picker) -> 62.
        s25 = ex.read_formation_slots(self._frame(25))
        s62 = ex.read_formation_slots(self._frame(62))
        target_p = s62["P"]["card_id"]
        es_p = te.new_edit_state()
        plan_p = {"status": "ok", "unit_slot": 2, "p_card": target_p, "s_cards": [s25[f"S{i}"]["card_id"] for i in range(1, 5)]}
        open_p = te.plan_team_step({"page": "unit_select", "unit_slot": 2, "cards": s25}, plan_p, es_p)
        self.assertEqual((open_p["action"], open_p["slot"], open_p["to"]), ("open_slot", "P", target_p))
        from PIL import Image
        rec28 = ci.recognise(Image.fromarray(self._frame(28)), idx, layout_name="idol_list", badge_retry=True)
        pick_p = te.plan_team_step({"page": "team_picker", "picker_kind": "produce",
                                    "picker_tiles": rec28["tiles"], "picker_offset": rec28["offset"],
                                    "picker_thumb_top": None}, plan_p, es_p)
        self.assertEqual((pick_p["action"], pick_p["card"], pick_p["row"], pick_p["col"]), ("pick_card", target_p, 1, 3))
        done_p = te.plan_team_step({"page": "unit_select", "unit_slot": 2, "cards": s62}, plan_p, es_p)
        self.assertEqual((done_p["action"], done_p["edits_done"]), ("done", 1))

        # Real S1 swap: frame-000062 -> 65 (support picker) -> 115.
        s115 = ex.read_formation_slots(self._frame(115))
        target_s1 = s115["S1"]["card_id"]
        es_s = te.new_edit_state()
        plan_s = {"status": "ok", "unit_slot": 2, "p_card": s62["P"]["card_id"],
                  "s_cards": [target_s1, s62["S2"]["card_id"], s62["S3"]["card_id"], s62["S4"]["card_id"]]}
        open_s = te.plan_team_step({"page": "unit_select", "unit_slot": 2, "cards": s62}, plan_s, es_s)
        self.assertEqual((open_s["action"], open_s["slot"], open_s["to"]), ("open_slot", "S1", target_s1))
        rec65 = ci.recognise(Image.fromarray(self._frame(65)), idx, layout_name="idol_list", badge_retry=True)
        pick_s = te.plan_team_step({"page": "team_picker", "picker_kind": "support",
                                    "picker_tiles": rec65["tiles"], "picker_offset": rec65["offset"],
                                    "picker_thumb_top": None}, plan_s, es_s)
        self.assertEqual((pick_s["action"], pick_s["card"], pick_s["row"], pick_s["col"]), ("pick_card", target_s1, 1, 1))
        done_s = te.plan_team_step({"page": "unit_select", "unit_slot": 2, "cards": s115}, plan_s, es_s)
        self.assertEqual((done_s["action"], done_s["edits_done"]), ("done", 1))

        # Real S1<->S2 swap: frame-000184 -> 117 (support picker with 編成中) -> 192.
        s184 = ex.read_formation_slots(self._frame(184))
        s192 = ex.read_formation_slots(self._frame(192))
        self.assertEqual(s184["S1"]["card_id"], s192["S2"]["card_id"])
        self.assertEqual(s184["S2"]["card_id"], s192["S1"]["card_id"])
        swap_plan = te.plan_edits(s184, {k: s192[k]["card_id"] for k in ("P", "S1", "S2", "S3", "S4")}, allow_s_swap=True)
        self.assertEqual((swap_plan["status"], swap_plan["edits"], swap_plan["steps"][0]["kind"]), ("planned", 1, "s_swap"))
        # Confirm 117 recognises the swapped-in card cleanly.
        rec117 = ci.recognise(Image.fromarray(self._frame(117)), idx, layout_name="idol_list", badge_retry=True)
        found = wte.find_tile(rec117["tiles"], rec117["offset"], None,
                              s184["S1"]["card_id"], verified={wte.tile_intent(1, 1)})
        self.assertTrue(found.get("verified"), found)


if __name__ == "__main__":
    unittest.main()
