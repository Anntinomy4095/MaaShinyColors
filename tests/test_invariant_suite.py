"""Invariants of the suite itself: a test runs once, and every module belongs to one level of tools/run_tests.py."""
from __future__ import annotations

import ast
import unittest
from unittest import mock

from tools import run_tests

TESTS = {p.stem: ast.parse(p.read_text(encoding="utf-8")) for p in sorted((run_tests.ROOT / "tests").glob("*.py"))}


def test_names(cls: ast.ClassDef) -> list[str]:
    return [f.name for f in cls.body if isinstance(f, ast.FunctionDef) and f.name.startswith("test")]


class SuiteTests(unittest.TestCase):
    def test_no_test_runs_twice(self):
        """An imported or inherited class with tests is collected again; share setup through a class without tests."""
        with_tests = {(module, node.name) for module, tree in TESTS.items() for node in tree.body
                      if isinstance(node, ast.ClassDef) and test_names(node)}
        again = []
        for module, tree in TESTS.items():
            for node in tree.body:
                if isinstance(node, ast.ImportFrom):
                    source = (node.module or "").split(".")[-1]
                    again += [f"{module} imports {a.name}" for a in node.names if (source, a.name) in with_tests]
                elif isinstance(node, ast.ClassDef):
                    again += [f"{module}.{node.name} inherits {ast.unparse(b)}" for b in node.bases
                              if (module, ast.unparse(b)) in with_tests]
                    names = test_names(node)
                    again += [f"{module}.{node.name}.{n} is defined twice" for n in {n for n in names if names.count(n) > 1}]
        self.assertEqual(again, [])

    def test_levels(self):
        modules = run_tests.modules()
        self.assertEqual(set(modules.values()), set(run_tests.LEVELS))
        self.assertEqual(set(run_tests.select(["full"], False, modules)), set(modules))
        self.assertTrue({m for m in modules if m.startswith("test_invariant_")} <= set(run_tests.select(["match"], False, modules)))

    def test_a_failure_is_dropped_only_when_the_test_passes_on_its_own(self):
        results = {"test_a.C.busy": [], "test_a.C.wrong": ["tests.test_a.C.wrong"]}
        ran = []

        def run_batch(names, folder):
            ran.extend(names)
            return names, {"bad": results[names[0]]}, ""
        failed = ["tests.test_a.C.busy (slot='r1')", "tests.test_a.C.busy (slot='r2')", "tests.test_a.C.wrong", "test_b: 退出码 3"]
        with mock.patch.object(run_tests, "run_batch", run_batch):
            still, passed = run_tests.again(failed, None)
        self.assertEqual((still, passed), (["tests.test_a.C.wrong", "test_b: 退出码 3"], ["tests.test_a.C.busy"]))
        self.assertEqual(ran, ["test_a.C.busy", "test_a.C.wrong"])


if __name__ == "__main__":
    unittest.main()
