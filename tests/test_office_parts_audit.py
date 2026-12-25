"""Synthetic rigs only. No visitor artwork or animation is needed for these checks."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from tools import office_parts_audit as audit


class VisitorPartsTests(unittest.TestCase):
    def setUp(self):
        self.page = np.zeros((2, 3, 4), dtype=np.uint8)
        self.atlas = {"tile": {"rotate": False, "orig": (3, 2), "size": (3, 2), "xy": (0, 0), "offset": (0, 0)}}
        parent = {"type": "mesh", "path": "tile", "uvs": [0, 0], "vertices": [1, 1, 2, 3, 1.0]}
        child = {"type": "linkedmesh", "path": "tile", "parent": "base"}
        self.rig = {
            "bones": [{"name": "root"}, {"name": "driver", "parent": "root"}],
            "slots": [{"name": "hair_F", "bone": "root", "attachment": "visible"}],
            "skins": {"default": {"hair_F": {"base": parent, "visible": {"path": "absent"}}},
                      "normal": {"hair_F": {"visible": child}}},
            "animations": {clip: {} for clip in audit.CLIPS},
        }

    def part(self, rig):
        return audit._part(rig, ("hair_F",), self.atlas, self.page)

    def test_normal_overrides_default_and_named_bones_survive_renumbering(self):
        before = self.part(self.rig)
        self.assertEqual(len(before["bindings"]), 2)
        self.assertEqual(before["shapes"]["hair_F", "visible"], before["shapes"]["hair_F", "base"])
        self.rig["bones"].insert(1, {"name": "other", "parent": "root"})
        self.rig["skins"]["default"]["hair_F"]["base"]["vertices"][1] = 2
        self.assertEqual(audit._compare(before, self.part(self.rig)), "same_pixels")
        shifted = copy.deepcopy(self.rig)
        shifted["bones"][2]["x"] = 2
        self.assertEqual(audit._compare(before, self.part(shifted)), "bones")
        self.rig["skins"]["default"]["hair_F"]["base"]["vertices"][2] = 4
        self.assertEqual(audit._compare(before, self.part(self.rig)), "shapes")

    def test_region_rotation_is_unpacked_and_alpha_delta_is_unsigned_safe(self):
        self.page[0, 0, 3] = 250
        self.page[0, 1, 3] = 31
        left = self.part(self.rig)
        rotated = np.rot90(self.page)
        region = dict(self.atlas["tile"], rotate=True)
        np.testing.assert_array_equal(audit._pixels(rotated, region), self.page)
        with self.assertRaises(ValueError):
            audit._pixels(rotated, dict(region, xy=(1, 0)))
        self.page = np.zeros_like(self.page)
        right = self.part(self.rig)
        self.assertEqual(audit._compare(left, right), "different_pixels")
        self.assertEqual(audit._alpha_change(right, left), 16.667)
        self.assertEqual(audit._alpha_change(left, right), 16.667)

    def test_only_json_literals_are_read_and_stale_outfits_are_not_compared(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            module = root / "rig.js"
            module.write_text("export default notJSON();", encoding="utf-8")
            with self.assertRaises(json.JSONDecodeError):
                audit._data(module)
            kind = next(iter(audit.CASUAL_ORDERS))
            entry = {"module": "rig.js", "cardId": "outdated"}
            index = {audit.KEYS[0]: {"models": {kind: entry}}}
            (root / "index.js").write_text("export default " + json.dumps(index) + ";", encoding="utf-8")
            result = audit.audit(root)
            self.assertEqual(result["stale"], [f"{audit.KEYS[0]}/{kind}"])
            self.assertTrue(result["missing"])
            self.assertFalse(result["pairs"])
