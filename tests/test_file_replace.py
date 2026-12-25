"""A file held for a moment by a virus scanner must not stop a task (WinError 5 on os.replace)."""
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent.core import file_replace
from agent.core.file_replace import ATTEMPTS, replace_file

ROOT = Path(__file__).resolve().parents[1]


class FileReplaceTests(unittest.TestCase):
    def test_a_short_lock_is_waited_out(self):
        real, calls, waits = file_replace.os.replace, [], []

        def locked(source, target):
            calls.append(target)
            if len(calls) < 4:
                raise PermissionError(5, "Access is denied")
            return real(source, target)

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(file_replace.os, "replace", locked):
            source, target = Path(folder, "a.tmp"), Path(folder, "a.json")
            source.write_text("new", encoding="utf-8")
            target.write_text("old", encoding="utf-8")
            replace_file(source, target, sleep=waits.append)
            self.assertEqual(target.read_text(encoding="utf-8"), "new")
            self.assertFalse(source.exists())
        self.assertEqual(len(calls), 4)
        self.assertEqual(waits, sorted(waits))

    def test_a_lasting_lock_is_reported_after_about_a_second(self):
        waits = []
        with mock.patch.object(file_replace.os, "replace", side_effect=PermissionError(5, "Access is denied")) as replace:
            with self.assertRaises(PermissionError):
                replace_file("a", "b", sleep=waits.append)
        self.assertEqual(replace.call_count, ATTEMPTS)
        self.assertLess(sum(waits), 1.5)

    def test_other_errors_are_not_retried(self):
        with mock.patch.object(file_replace.os, "replace", side_effect=FileNotFoundError()) as replace:
            with self.assertRaises(FileNotFoundError):
                replace_file("a", "b")
        self.assertEqual(replace.call_count, 1)

    def test_every_json_store_uses_a_retrying_replace(self):
        """Files that write state during a run: a plain rename there would end the task."""
        for name in ("present_claim", "knowhow_books", "reading_store", "team_cache", "weekly_missions", "wing_ledger",
                     "wing_options", "card_scan_actions"):
            text = (ROOT / "agent/core" / f"{name}.py").read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"os\.replace\(|\btmp\.replace\(", text), name)
            self.assertIn("replace_file(", text, name)


if __name__ == "__main__":
    unittest.main()
