"""Invariant: every reason a 283 Stage run can stop with has player text; no bare English code reaches the panel.

(The W.I.N.G. codes are checked the same way against ui/components/outcomes.js in tests/test_ui_outcomes.py.)"""
from __future__ import annotations

import ast
from pathlib import Path
import unittest

from agent.core import stage283_exec

CORE = Path(__file__).resolve().parents[1] / "agent" / "core"


def codes(node):
    """The codes an argument can be: a literal, both branches of a condition, or the prefix of ``"code:" + detail``."""
    if isinstance(node, ast.IfExp):
        return codes(node.body) + codes(node.orelse)
    if isinstance(node, ast.BinOp):
        return codes(node.left)
    if isinstance(node, ast.JoinedStr) and node.values:
        return codes(node.values[0])
    return [node.value] if isinstance(node, ast.Constant) and isinstance(node.value, str) else []


class StopTextTests(unittest.TestCase):
    def test_every_283_stop_code_has_text(self):
        found = set()
        for name in ("stage283_auto.py", "stage283_exec.py"):
            for call in ast.walk(ast.parse((CORE / name).read_text(encoding="utf-8"))):
                if isinstance(call, ast.Call) and call.args:
                    called = getattr(call.func, "id", "") or getattr(call.func, "attr", "")
                    if called in ("_pause", "pause", "stop"):
                        found.update(codes(call.args[0]))
        self.assertGreater(len(found), 30)
        for code in found:
            with self.subTest(code=code):
                self.assertRegex(stage283_exec.stop_text(code), "[\u4e00-\u9fff]")


if __name__ == "__main__":
    unittest.main()
