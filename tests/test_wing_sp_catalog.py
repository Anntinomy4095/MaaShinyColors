"""本地 SP 深层路线、真实凸锁及信息栏绑定（0 游戏输入）。"""
import copy
import unittest

from agent.core.wing_sp_catalog import bind_sp_catalog, load_sp_catalog
from agent.core.shinycolorsdb_cards import complete_card
from agent.core.wing_skill_panel import cell_of, petal_of, same_skill, slot_intent, slot_position
from agent.core.wing_sp_view import SMALL_INTENTS


def card(cid="2049990010", *, event=False):
    nodes = [
        {"id": "scdb-11", "kind": "cap", "sp_cost": 10, "required_lb": 0,
         "effects": {"Vo": 25}},
        {"id": "scdb-21", "kind": "passive", "sp_cost": 20, "required_lb": 0,
         "effects": {"attribute": "Vo", "buff": .2, "probability": .3}},
        {"id": "scdb-31", "kind": "live", "sp_cost": 30, "required_lb": 2,
         "effects": {"id": "scdb-31", "components": {"Vo": 4.5}},
         "event": "event-unspecified" if event else None},
    ]
    return {"card_id": cid, "name": "测试", "idol": "偶像", "kind": "S", "status": "PARTIAL",
            "source_url": "https://example.invalid/card", "panels": nodes,
            "panel_topology": {"roots": ["scdb-11"], "edges": [["scdb-11", "scdb-21"],
                                ["scdb-21", "scdb-31"]], "complete": True,
                                "source_url": "https://example.invalid/topology", "locator": "test",
                                "confidence": "TEMPLATE_SUBSET_DATASITE_GEOMETRY"}}


def raw(cid="2049990010"):
    return {"enzaId": cid, "cardPanels": [
        {"panelSlot": 11, "skillTitle": "Vocal上限UP", "skillDesc": "Vocal上限＋25"},
        {"panelSlot": 21, "skillTitle": "Vocal20％UP", "skillDesc": "[条件:2ターン以降][確率:30％]"},
        {"panelSlot": 31, "skillTitle": "高倍率", "skillDesc": "Vocal4.5倍アピール"},
    ]}


def catalog(*, lb=2, event=False, other=False):
    ids = ["2049990010", "2049990020"] if other else ["2049990010"]
    return load_sp_catalog({"P": None, "S": ids, "guest": None},
                           {cid: {"level": 25, "limit_break": lb} for cid in ids},
                           cards={cid: card(cid, event=event) for cid in ids},
                           raw_cards={cid: raw(cid) for cid in ids})


SLOTS = {"root": {"slot": [-2, 1], "petal": "left", "cost": 10, "state": "open"}}
KNOWN = {"root": {"name": "Vocal上限UP", "kind": "cap_up", "value": 25,
                   "attributes": ["Vo"], "cost": 10, "state": "learnable"}}


class SPCatalogTests(unittest.TestCase):
    def test_complete_route_reserves_invisible_high_skill(self):
        result = bind_sp_catalog(catalog(), SLOTS, KNOWN)
        self.assertEqual(result["bindings"], {"left": "2049990010"})
        route = result["routes"][0]
        self.assertEqual(route["cost"], 60)
        self.assertEqual(route["multiplier"], 4.5)
        self.assertEqual(route["path"][0], "root")
        self.assertTrue(route["planning_only"])
        self.assertEqual(list(result["screen_nodes"]), ["root"])
        self.assertEqual(result["graph"][route["node_id"]]["requires"], tuple(route["path"][:-1]))

    def test_offline_route_has_no_screen_target(self):
        result = catalog()
        self.assertEqual(result["offline_routes"][0]["cost"], 60)
        self.assertTrue(all(k.startswith("catalog:") for k in result["offline_routes"][0]["path"]))

    def test_unknown_or_insufficient_lb_excludes_high_skill(self):
        for lb in (None, 1):
            self.assertFalse(bind_sp_catalog(catalog(lb=lb), SLOTS, KNOWN)["routes"])

    def test_support_order_does_not_bind_identical_root(self):
        result = bind_sp_catalog(catalog(other=True), SLOTS, KNOWN)
        self.assertFalse(result["bindings"])
        self.assertFalse(result["screen_map"])

    def test_known_petal_disambiguates_root_without_new_coordinates(self):
        result = bind_sp_catalog(catalog(other=True), SLOTS, KNOWN,
                                 petal_cards={"left": "2049990020"})
        self.assertEqual(result["screen_map"], {"catalog:2049990020:scdb-11": "root"})
        self.assertEqual(set(result["screen_nodes"]), {"root"})

    def test_learning_removes_consumed_cost(self):
        slots = {"root": {**SLOTS["root"], "state": "learned", "cost": 0}}
        known = {"root": {**KNOWN["root"], "state": "learned"}}
        result = bind_sp_catalog(catalog(), slots, known)
        self.assertEqual(result["routes"][0]["cost"], 50)
        self.assertNotIn("root", result["routes"][0]["path"])

    def test_unknown_event_is_not_planned_until_screen_proves_open(self):
        c = catalog(event=True)
        self.assertFalse(bind_sp_catalog(c, SLOTS, KNOWN)["routes"])
        slots = {**SLOTS, "live": {"petal": "left", "cost": 30, "state": "open"}}
        known = {**KNOWN, "live": {"name": "高倍率", "kind": "live_skill", "multiplier": 4.5,
                                   "value": 4.5, "attributes": ["Vo"], "cost": 30,
                                   "state": "learnable"}}
        result = bind_sp_catalog(c, slots, known)
        self.assertEqual(result["routes"][0]["node_id"], "live")
        self.assertEqual(result["routes"][0]["cost"], 60)

    def test_duplicate_labels_do_not_alias_screen_slots(self):
        slots = {**SLOTS, "root2": dict(SLOTS["root"])}
        known = {**KNOWN, "root2": dict(KNOWN["root"])}
        result = bind_sp_catalog(catalog(), slots, known)
        self.assertFalse(result["screen_map"])

    def test_inconsistent_info_and_label_do_not_bind(self):
        known = {"root": {**KNOWN["root"], "cost": 20}}
        self.assertFalse(bind_sp_catalog(catalog(), SLOTS, known)["bindings"])

    def test_actual_unique_node_cost_overrides_local_cost(self):
        slots = {"root": {**SLOTS["root"], "cost": 20}}
        known = {"root": {**KNOWN["root"], "cost": 20}}
        result = bind_sp_catalog(catalog(), slots, known)
        self.assertEqual(result["screen_nodes"]["root"]["cost"], 20)
        self.assertEqual(result["routes"][0]["remaining_cost"], 70)

    def test_contested_costs_are_settled_by_a_label(self):
        """The sources disagree by 10 SP on every node of the card (樹里 1040110110): one label read shifts them all."""
        c = catalog()
        known_cost = bind_sp_catalog(c, SLOTS, KNOWN)["routes"][0]["remaining_cost"]
        c["cards"]["2049990010"]["costs_known"] = False
        self.assertFalse(bind_sp_catalog(c, {}, {}, petal_cards={"top_left": "2049990010"})["graph"])
        self.assertEqual(bind_sp_catalog(c, SLOTS, KNOWN)["routes"][0]["remaining_cost"], known_cost)
        dearer = {"root": {**SLOTS["root"], "cost": SLOTS["root"]["cost"] + 10}}
        result = bind_sp_catalog(c, dearer, {"root": {**KNOWN["root"], "cost": dearer["root"]["cost"]}})
        steps = len(result["routes"][0]["path"])
        self.assertEqual(result["routes"][0]["remaining_cost"], known_cost + 10 * steps)

    def test_a_memory_boost_version_is_not_another_cell(self):
        raw_card, texts = card(), raw()
        base = max(raw_card["panels"], key=lambda p: p["id"])
        raw_card["panels"].append({**copy.deepcopy(base), "id": base["id"] + "-mb"})
        slot = int(base["id"].split("-")[1])
        extra = next(p for p in texts["cardPanels"] if p["panelSlot"] == slot)
        texts["cardPanels"].append({**extra, "skillTitle": "[MB]" + extra["skillTitle"]})
        c = load_sp_catalog({"S": ["2049990010"]}, {"2049990010": {"limit_break": 4}},
                            cards={"2049990010": complete_card(raw_card)}, raw_cards={"2049990010": texts})
        entry = c["cards"]["2049990010"]
        self.assertFalse([p for p in entry["nodes"] if p.endswith("-mb")])
        self.assertTrue(same_skill("[MB]" + extra["skillTitle"], extra["skillTitle"]))

    def test_a_learned_cell_is_never_planned_again(self):
        """2026-12-31 live: 「縷·縷·屡·来++」 (U+00B7 dots) and a 150% passive kept at 1.5 did not match their cells, so
        22 SP were saved for two nodes learned weeks before. Whatever was read, a learned cell of a bound petal is done."""
        c = catalog()
        nodes = c["cards"]["2049990010"]["nodes"]
        petals = {"top_left": "2049990010"}
        first = bind_sp_catalog(c, SLOTS, KNOWN)
        target = first["routes"][0]["node_id"]
        pid = target.rsplit(":", 1)[1]
        row, column = nodes[pid]["position"]["row"], nodes[pid]["position"]["column"]
        intent = next(slot_intent(s) for s in SMALL_INTENTS.values()
                      if petal_of(s) == "top_left" and slot_position(s) == (row, column))
        for name in (nodes[pid]["name"], "読み違えた名前"):
            read = {intent: {"name": name, "kind": nodes[pid]["kind"], "value": 99.0, "cost": 50, "state": "learned"}}
            again = bind_sp_catalog(c, {}, read, petal_cards=petals, learned=[intent])
            self.assertNotIn(target, [n["node_id"] for n in again["routes"]], name)
            self.assertNotIn(target, again["graph"], name)

    def test_every_cell_of_the_small_view_is_found_by_its_intent(self):
        """62 cells, 37 of them tappable in the standard view: a learned cell whose label one frame missed counted as
        open when only the 37 were looked up (「Vocal&Dance&Visual上限UP」, column 1 of the P petal)."""
        cells = set(SMALL_INTENTS.values())
        self.assertGreaterEqual(len(cells), 62)
        for cell in cells:
            self.assertEqual(cell_of(slot_intent(cell)), tuple(cell))
        self.assertIsNone(cell_of("skill_node_c07_r09"))       # the centre portrait
        self.assertIsNone(cell_of("catalog:2049990010:scdb-11"))
        c = catalog()
        for intent in (slot_intent(s) for s in cells if petal_of(s) == "top_left" and slot_position(s) == (1, 1)):
            again = bind_sp_catalog(c, {}, {}, petal_cards={"top_left": "2049990010"}, learned=[intent])
            self.assertEqual(again["screen_map"], {"catalog:2049990010:scdb-11": intent})
            self.assertNotIn("catalog:2049990010:scdb-11", again["graph"])

    def test_names_differ_only_in_marks(self):
        self.assertTrue(same_skill("縷·縷·屡·来++", "縷・縷・屡・来＋＋"))
        self.assertFalse(same_skill("縷·縷·屡·来+", "縷・縷・屡・来＋＋"))
        self.assertFalse(same_skill("Vocal1.5倍", "Vocal15倍"))

    def test_library_inputs_are_not_mutated(self):
        c, slots, known = catalog(), copy.deepcopy(SLOTS), copy.deepcopy(KNOWN)
        before = copy.deepcopy((c, slots, known))
        bind_sp_catalog(c, slots, known)
        self.assertEqual((c, slots, known), before)

    def test_compound_appeal_does_not_become_single_attribute_multiplier(self):
        raw_card = card()
        raw_card["panels"][-1]["effects"]["components"] = {"Vo": 4.5, "Vi": 4.5}
        c = load_sp_catalog({"S": ["2049990010"]}, {"2049990010": {"limit_break": 2}},
                            cards={"2049990010": raw_card}, raw_cards={"2049990010": raw()})
        node = c["cards"]["2049990010"]["nodes"]["scdb-31"]
        self.assertIsNone(node["kind"])
        self.assertIsNone(node["multiplier"])
        self.assertFalse(c["offline_routes"])


if __name__ == "__main__":
    unittest.main()
