"""Go-home page coverage: reasoned stops, the table-binding proposal and offline replays on native frames.

The page back nodes (Present, アイドル一覧, 営業 Top, Match ステージ選択, Grade 难度/参加ユニット, Produce 开始前三页) ship as
``docs/proposals/go_home_pages_20261009.json`` until the action table can be rebuilt (the host compares its table hash
with the file). Until ``tools/go_home_pages.py --apply`` landed them, the replay merges the proposal in memory.
"""
import json
import unittest
from pathlib import Path

from tools import build_native_resource as bundle_tool
from tools import go_home_pages as pages
from tools import replay_common_pipeline as harness
from tools.check_project import load_jsonc

ROOT = Path(__file__).resolve().parent.parent
PIPELINE = ROOT / "assets/resource/base/pipeline"
STOPS = {"SC.Common.Stop.ProduceInProgress": "produce_in_progress", "SC.Common.Stop.BusinessReport": "business_report_pending",
         "SC.Common.Stop.GradeLive": "grade_live_in_progress", "SC.Common.Stop.Maintenance": "maintenance",
         "SC.Common.Stop.CommunicationError": "communication_error", "SC.Common.Stop.FesMenuOpen": "fes_menu_open",
         "SC.Common.Stop.StoryUnverified": "story_overlay_unverified"}
FES_MAIN = ("dev_assets/private/issue-frames-20261230/fes-main.png",
            "dev_assets/private/issue-frames-20261230/fes-main-join-shine.png")

try:
    from maa.library import Library
    HAVE_MAA = Library.version() == harness.FRAMEWORK
except Exception:  # pragma: no cover
    HAVE_MAA = False


def pipeline_nodes():
    nodes = {}
    for path in sorted(PIPELINE.rglob("*.json")):
        nodes.update(load_jsonc(path))
    return nodes


class ReasonedStopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.nodes = pipeline_nodes()

    def test_stops_end_with_a_bounded_reason_and_never_click(self):
        for name, reason in STOPS.items():
            with self.subTest(name=name):
                node = self.nodes[name]
                self.assertEqual((node["action"], node["custom_action"]), ("Custom", "SC.FailTask"))
                self.assertEqual(node["custom_action_param"], {"reason": reason})
                self.assertNotIn("next", node)
                self.assertNotIn("target", node)

    def test_back_one_dispatches_clicks_first_then_reasoned_stops_then_unknown(self):
        back = self.nodes["SC.Nav.BackOne"]
        stops = [n for n in back["next"] if n.startswith("SC.Common.Stop.")]
        self.assertEqual(set(stops), {n for n in STOPS if n != "SC.Common.Stop.FesMenuOpen"})
        index = back["next"].index(stops[0])
        self.assertEqual(back["next"][index:], stops + ["SC.Nav.Unsettled", "SC.Nav.NotHandled"])
        self.assertTrue(all(self.nodes[n].get("action") == "Click" for n in back["next"][:index]))
        self.assertTrue(set(stops) <= set(back["any_of"]))

    @unittest.skipUnless(HAVE_MAA and all((ROOT / f).is_file() for f in FES_MAIN), "需要 MaaFramework 与 2026-12-30 フェス主页帧")
    def test_a_button_shine_between_guard_and_click_is_read_again(self):
        """Issue 2026-12-30: 「フェスに参加する」 shines every few seconds; the shine frame right after the page guard ended
        Match (and one Missions attempt) as unknown_or_unhandled_state."""
        from maa.tasker import Tasker

        from tests.maa_probe import NodeProbe
        from tools import run_tasks as launcher

        page, shine = FES_MAIN
        images, advances = launcher.load_frames([(ROOT / page, 2), (ROOT / shine, 1), (ROOT / page, launcher.STAY)])
        scenario = launcher.ReplayScenario(images, advances, allow_input=False)
        controller = launcher.create_replay_controller(scenario)
        self.assertTrue(controller.set_screenshot_use_raw_size(True) and controller.post_connection().wait().succeeded)
        tasker = Tasker()
        self.assertTrue(tasker.bind(NodeProbe.resource(), controller))
        job = tasker.post_task("SC.Test.Start", {
            "SC.Test.Start": {"recognition": "DirectHit", "next": ["[JumpBack]SC.Nav.BackOne"]},
            "SC.Nav.FesMain.Back": {"enabled": True, "action": "StopTask", "next": []},
            "SC.Common.FailTask": {"recognition": "DirectHit", "action": "StopTask", "next": []}}).wait()
        names = [n.name for n in tasker.get_task_detail(job.job_id).nodes if n is not None]
        self.assertIn("SC.Nav.Unsettled", names)
        self.assertIn("SC.Nav.FesMain.Back", names)
        self.assertNotIn("SC.Nav.NotHandled", names)

    def test_home_with_open_fes_menu_stops_with_its_reason(self):
        reached = self.nodes["SC.Common.HomeReached"]
        self.assertEqual(reached["on_error"], ["SC.Common.Stop.FesMenuOpen", "SC.Common.FailTask"])

    def test_produce_active_uses_header_text_only(self):
        active = self.nodes["SC.Common.Presence.ProduceActive"]
        for name in active["any_of"]:
            node = self.nodes[name]
            self.assertEqual(node["recognition"], "OCR")
            self.assertLessEqual(node["roi"][1] + node["roi"][3], 70)  # header strip only: no portraits/counters below it

PRIVATE_READY = HAVE_MAA and not bundle_tool.verify() and not harness.missing_frames()


@unittest.skipUnless(PRIVATE_READY, "需要MaaFramework v5.12.3、私有模板包与私有原生帧")
class ProposalReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Always merge the proposal: pages added after the last --apply (ItemList, Gacha) live only there.
        proposal = json.loads(pages.PROPOSAL.read_text(encoding="utf-8"))
        cls.report = harness.replay(harness.PROPOSAL_CASES, proposal=proposal)
        cls.by_id = {c["id"]: c for c in cls.report["cases"]}

    def test_every_page_walks_home_with_only_back_clicks(self):
        self.assertEqual([c["id"] for c in self.report["cases"] if not c["passed"]], [])
        self.assertEqual(self.report["real_input_attempts"], 0)
        for case in harness.PROPOSAL_CASES:
            result = self.by_id[case.id]
            self.assertEqual(result["simulated_actions"], list(case.clicks), case.id)
            self.assertTrue(set(result["simulated_actions"]) <= {"nav-back"}, case.id)
            if case.outcome == "home":
                self.assertEqual(result["node_trace"][-1], harness.HOME_END, case.id)

    def test_dialogs_over_the_pages_are_never_clicked(self):
        for case_id in ("present-bulk-confirm-never-clicked", "present-bulk-receipt-never-clicked",
                        "produce-setup-unit-copy-dialog-never-clicked"):
            self.assertEqual(self.by_id[case_id]["simulated_clicks"], [], case_id)
            self.assertFalse(self.by_id[case_id]["framework_succeeded"], case_id)

    def test_every_page_is_left_by_its_own_back_node(self):
        covered = {p.key for p in pages.PAGES}
        self.assertEqual(covered, {"Present", "IdolList", "KnowhowList", "Business", "MatchStages", "MatchInfo", "MatchUnit",
                                   "GradeDifficulty", "GradeUnit",
                                   "ProduceSelect", "ProduceUnit", "ProduceItem", "ItemList", "Gacha",
                                   "ShopPremium", "AutoSchedule", "TrainingEvent",
                                   "CollaboEvent", "CollaboDifficulty", "CollaboUnit",
                                   "Stage283Picker", "Stage283Unit", "Stage283Select", "Stage283Top"})
        visited = {node for case in self.report["cases"] for node in case["node_trace"]}
        self.assertEqual({key for key in covered if f"SC.Nav.{key}.Back" not in visited},
                         {"TrainingEvent"})      # no undimmed frame of it yet


if __name__ == "__main__":
    unittest.main()
