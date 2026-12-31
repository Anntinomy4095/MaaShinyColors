"""Fixed bronze icon checks and explicitly synthetic login/receipt/CLEAR replay.

The bronze reference came from a Fes row. Neither it nor any generated frame here proves a
native daily-login bronze reward, receipt or live claim. Every replay controller is offline.
"""
import hashlib
import unittest

import numpy as np

from agent.core import mission_claim_actions as actions, mission_claim_reader as reader
from tests import test_mission_claim_sender as sender
from tests.maa_probe import rgb
from tests.test_mission_claim_reader import NOW, TIMER, item, login_items


def list_image(template):
    image = np.full((720, 1280, 3), 245, dtype=np.uint8)
    image[92:124, 30:160] = (253, 106, 194)
    image[246:326, 1042:1210] = (253, 106, 194)
    image[250:316, 283:363] = template
    return image


def receipt_image(template):
    image = np.full((720, 1280, 3), 240, dtype=np.uint8)
    image[480:560, 557:723] = (253, 106, 194)
    image[334:400, 408:488] = template
    return np.ascontiguousarray(image[:, :, ::-1])


def receipt_items(quantity=1):
    return [item("報酬受け取り", (410, 150, 220, 30)),
            item("以下の報酬を受け取りました", (475, 239, 330, 30)),
            item(f"トレーニングチケット x{quantity}", (514, 350, 340, 28)),
            item("OK", (610, 510, 60, 30))]


@unittest.skipUnless(actions.TEMPLATE_PATH.exists() and actions.SILVER_TEMPLATE_PATH.exists(),
                     "需要独立审查的铜券和银券私有图案")
class BronzeReferenceTests(unittest.TestCase):
    def setUp(self):
        self.bronze = actions.load_ticket_template()
        self.silver = actions.load_silver_template()

    def reading(self, template, **changes):
        args = dict(image_rgb=list_image(template), list_results=login_items(), timer_results=TIMER,
                    observed_at=NOW, ticket_template=self.bronze, page_guard=True, overlay=False)
        args.update(changes)
        return reader.read_login(**args)

    def test_default_runtime_and_verified_templates_bind_distinct_kinds(self):
        rt = actions.MissionRuntime()
        self.assertEqual((rt.expected_reward, rt.ticket_template_path, rt.journal_path),
                         ("bronze_ticket", actions.TEMPLATE_PATH, actions.JOURNAL_PATH))
        self.assertFalse(rt.input_enabled)
        self.assertEqual(hashlib.sha256(self.bronze.tobytes()).hexdigest(),
                         "3f25f2fc16440dc58f241ac521fa14177bea7e023ff3594099331b33e331c98b")
        self.assertTrue(reader.template_verified(self.bronze, "bronze_ticket"))
        self.assertTrue(reader.template_verified(self.silver, "silver_ticket"))
        self.assertFalse(reader.template_verified(self.silver, "bronze_ticket"))
        self.assertFalse(reader.template_verified(self.bronze, "silver_ticket"))
        for reward, path in (("bronze_ticket", actions.SILVER_TEMPLATE_PATH),
                             ("silver_ticket", actions.TEMPLATE_PATH)):
            with self.subTest(reward=reward), self.assertRaisesRegex(ValueError, "template_unverified"):
                actions.load_ticket_template(reward, path)
        with self.assertRaisesRegex(ValueError, "reward_unsupported"):
            actions.MissionRuntime(expected_reward="jewels")
        with self.assertRaisesRegex(ValueError, "template_mismatch"):
            actions.MissionRuntime(silver_template_path=actions.SILVER_TEMPLATE_PATH)

    def test_synthetic_bronze_row_requires_exact_kind_and_one(self):
        self.assertEqual(self.reading(self.bronze).reward, ("bronze_ticket", 1))
        for changes in ({"list_results": login_items(quantity="x2")},
                        {"ticket_template": self.silver}, {"expected_reward": "silver_ticket"},
                        {"ticket_template": None, "silver_template": self.silver}):
            with self.subTest(changes=list(changes)):
                self.assertEqual(self.reading(self.bronze, **changes).state, "unknown")
        self.assertEqual(self.reading(self.silver).state, "unknown")
        silver = self.reading(self.silver, ticket_template=self.silver, expected_reward="silver_ticket")
        self.assertEqual(silver.reward, ("silver_ticket", 1))

    def test_synthetic_receipt_cannot_relabel_silver_or_accept_two(self):
        self.assertTrue(actions.receipt_matches(receipt_image(self.bronze), receipt_items(), self.bronze))
        for image, items, template in ((receipt_image(self.silver), receipt_items(), self.bronze),
                                       (receipt_image(self.silver), receipt_items(), self.silver),
                                       (receipt_image(self.bronze), receipt_items(2), self.bronze)):
            with self.subTest(kind=hashlib.sha256(template.tobytes()).hexdigest(), items=items):
                self.assertFalse(actions.receipt_matches(image, items, template))
        self.assertTrue(actions.receipt_matches(receipt_image(self.silver), receipt_items(), self.silver,
                                               expected_reward="silver_ticket"))

    @unittest.skipUnless((sender.ROOT / sender.CURRENT).exists(), "需要铜券来源的原生Fes行")
    def test_native_fes_bronze_pattern_is_distinct_from_native_login_silver(self):
        image = rgb(sender.CURRENT)
        self.assertTrue(reader.ticket_matches(image, 389, self.bronze))
        self.assertFalse(reader.ticket_matches(image, 250, self.bronze))
        self.assertTrue(reader.ticket_matches(image, 250, self.silver))
        self.assertFalse(reader.ticket_matches(image, 389, self.silver))


if __name__ == "__main__":
    unittest.main()
