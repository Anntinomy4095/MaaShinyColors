"""Invariants over all Pipeline nodes: no endless loop, nothing outside the screen, no option the framework ignores.

(References, templates, positive guards of Click nodes and the action table are checked by tools/check_project.py.)"""
from __future__ import annotations

import re
import unittest

from tools.check_project import load_jsonc, pipeline_files

NODES = {name: (path.name, node) for path in pipeline_files() for name, node in load_jsonc(path).items()}


def names(value) -> list[str]:
    """Node names of a ``next`` / ``on_error`` list without the ``[JumpBack]`` style prefixes."""
    value = [value] if isinstance(value, (str, dict)) else value or []
    return [re.sub(r"^(\[[^\]]*\])+", "", v if isinstance(v, str) else v.get("name", "")) for v in value]


def counts_rounds(node) -> bool:
    """A wait or skip-tap window the Agent ends itself (wing_nav.WAIT_LIMITS, wing_skip, the 283 and weekly budgets): the
    custom recognition fails once the budget is used. test_invariant_bounded runs the W.I.N.G. waits to their end."""
    param = node.get("custom_recognition_param")
    if isinstance(param, dict) and (param.get("wait") is True or param.get("stage") == "wait"
                                    or param.get("want") in ("wait", "requeue", "skip_wait", "skip_tap", "skip_one")):
        return True
    return any(counts_rounds(NODES[p][1]) for p in node.get("all_of") or () if isinstance(p, str) and p in NODES)


def cycle(graph: dict[str, list[str]]) -> list[str]:
    """Some cycle of the graph, or []."""
    state: dict[str, int] = {}
    for root in graph:
        if root in state:
            continue
        path, todo = [root], [iter(graph[root])]
        state[root] = 1
        while todo:
            step = next((n for n in todo[-1] if n in graph and state.get(n) != 2), None)
            if step is None:
                todo.pop()
                state[path.pop()] = 2
            elif state.get(step) == 1:
                return path[path.index(step):]
            else:
                state[step] = 1
                path.append(step)
                todo.append(iter(graph[step]))
    return []


class PipelineInvariantTests(unittest.TestCase):
    def test_every_loop_has_a_node_with_a_limit(self):
        free = {n for n, (_f, node) in NODES.items() if "max_hit" not in node and not counts_rounds(node)}
        graph = {n: [t for key in ("next", "on_error") for t in names(NODES[n][1].get(key)) if t in free] for n in free}
        self.assertEqual(cycle(graph), [])
        self.assertEqual(cycle({"a": ["b"], "b": ["c"], "c": ["b"]}), ["b", "c"])

    def test_every_rectangle_lies_on_the_canvas(self):
        for name, (file, node) in NODES.items():
            for key in ("roi", "target", "begin", "end"):
                box = node.get(key)
                if isinstance(box, list) and len(box) == 4:
                    x, y, w, h = box
                    with self.subTest(file=file, node=name, key=key):
                        self.assertTrue(x >= 0 and y >= 0 and w > 0 and h > 0 and x + w <= 1280 and y + h <= 720, box)

    def test_expected_texts_are_valid_patterns(self):
        for name, (file, node) in NODES.items():
            expected = node.get("expected") or []
            for text in [expected] if isinstance(expected, str) else expected:
                if isinstance(text, str):
                    with self.subTest(file=file, node=name):
                        re.compile(text)

    def test_an_inverted_node_is_never_a_part_of_another(self):
        # MaaFramework ignores ``inverse`` of a node that all_of / any_of refers to: the part would mean the opposite.
        inverted = {n for n, (_f, node) in NODES.items() if node.get("inverse")}
        self.assertTrue(inverted)
        for name, (file, node) in NODES.items():
            with self.subTest(file=file, node=name):
                parts = {p for key in ("all_of", "any_of") for p in node.get(key) or () if isinstance(p, str)}
                self.assertFalse(parts & inverted)


if __name__ == "__main__":
    unittest.main()
