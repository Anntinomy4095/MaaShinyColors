"""Issue #2: diagnostic frames are off by default and capped by the host."""
import tempfile
import unittest
from pathlib import Path

from agent.core import diag_policy
from agent.core import wing_custom

ROOT = Path(__file__).resolve().parents[1]


class DiagPolicyTests(unittest.TestCase):
    def test_sampling_off_unless_env(self):
        self.assertFalse(diag_policy.sampling_enabled({}))
        self.assertFalse(diag_policy.sampling_enabled({"MAA_DIAG_SAMPLING": "0"}))
        self.assertTrue(diag_policy.sampling_enabled({"MAA_DIAG_SAMPLING": "1"}))

    def test_shared_folder_gated_temp_folder_not(self):
        shared = wing_custom.UNKNOWN_DIR
        self.assertFalse(diag_policy.sampling_allowed(None, shared))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(diag_policy.sampling_allowed(Path(tmp), shared))
        if not diag_policy.sampling_enabled():
            self.assertFalse(diag_policy.sampling_allowed(shared, shared))

    def test_rotate_keeps_one_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "decision-live.jsonl"
            path.write_text("x" * 100, encoding="utf-8")
            diag_policy.rotate_if_large(path, limit=1000)
            self.assertTrue(path.exists())
            diag_policy.rotate_if_large(path, limit=10)
            self.assertFalse(path.exists())
            self.assertEqual((Path(tmp) / "decision-live.jsonl.1").read_text(encoding="utf-8"), "x" * 100)

    def test_host_appeal_burst_is_developer_only(self):
        source = (ROOT / "browser_host" / "CompositionDemoForm.cs").read_text(encoding="utf-8")
        self.assertIn('GetEnvironmentVariable("MAA_APPEAL_BURST") == "1"', source)


if __name__ == "__main__":
    unittest.main()
