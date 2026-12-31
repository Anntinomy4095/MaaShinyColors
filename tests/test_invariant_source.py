"""Invariants of the Python sources that no single run shows: a missing import on a rare branch, a file read with the
machine's code page, a replace that fails while a virus scanner holds the file, a second way to click or to reach the
network."""
from __future__ import annotations

import ast
import builtins
from pathlib import Path
import symtable
import unittest

ROOT = Path(__file__).resolve().parents[1]
FILES = {p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8")
         for folder in ("agent", "tools") for p in sorted((ROOT / folder).rglob("*.py"))}
MODULE_NAMES = {*dir(builtins), "__file__", "__path__", "__conditional_annotations__"}

INPUT_CALLS = {"click", "swipe", "post_click", "post_swipe", "post_touch_down", "post_touch_move", "post_touch_up",
               "post_click_key", "post_input_text", "mouse_event", "SendInput", "PostMessageW", "SendMessageW"}
INPUT_FILES = {"agent/core/webview_controller.py",       # the host's guarded input gate
               "tools/run_tasks.py",                     # offline replay: moves the scenario, no device
               "tools/wing_transition_bench.py"}         # offline replay on saved frames
NETWORK_MODULES = {"socket", "urllib", "http", "requests", "httpx", "aiohttp", "ftplib"}
NETWORK_FILES = {"agent/core/browser_bridge.py", "agent/core/webview_controller.py",   # host pipe
                 "agent/core/true_end/wiki.py", "tools/fetch_ocr_candidates.py", "tools/package.py",
                 "tools/shinycolorsdb_import.py", "tools/sync_sc_translation_data.py", "tools/ui_game_assets_fetch.py",
                 "tools/ui_office_assets.py", "tools/ui_office_native.py", "tools/update_card_library.py"}


def imported(source: str) -> set[str]:
    out = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and not node.level:
            out |= {node.module, *(f"{node.module}.{a.name}" for a in node.names)}
    return {m.split(".")[0] for m in out if m not in ("urllib", "urllib.parse") and not m.startswith("urllib.parse.")}


def undefined_names(source: str, name: str) -> set[str]:
    """Global names some function reads that the module never defines or imports."""
    tables = [symtable.symtable(source, name, "exec")]
    for table in tables:
        tables += table.get_children()
    defined = MODULE_NAMES | {s.get_name() for i, t in enumerate(tables) for s in t.get_symbols()
                              if (s.is_assigned() or s.is_imported() or s.is_namespace())
                              and (i == 0 or s.is_declared_global())}
    return {s.get_name() for t in tables for s in t.get_symbols()
            if s.is_referenced() and s.is_global() and s.get_name() not in defined}


def calls(source: str):
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            owner = ast.unparse(func.value) if isinstance(func, ast.Attribute) else ""
            yield node, owner, name, {k.arg for k in node.keywords}


class SourceTests(unittest.TestCase):
    def test_every_name_a_function_uses_exists(self):
        self.assertEqual(undefined_names("import a\ndef f():\n    b = a\n    return lambda: b + c", "x"), {"c"})
        self.assertEqual({name: missing for name, source in FILES.items() if (missing := undefined_names(source, name))}, {})

    def test_text_is_read_and_written_as_utf8(self):
        found = []
        for name, source in FILES.items():
            for node, owner, call, keywords in calls(source):
                values = [a.value for a in (*node.args, *(k.value for k in node.keywords)) if isinstance(a, ast.Constant)]
                binary = any(isinstance(v, str) and v in ("rb", "wb", "ab", "xb", "r+b") for v in values)
                text_file = (call == "write_text" or call == "read_text" and not node.args     # a reader callback has arguments
                             or call == "open" and (not owner or values and values[0] in ("r", "w", "a", "x")) and not binary
                             or owner == "subprocess" and keywords & {"text", "universal_newlines"})
                if text_file and "encoding" not in keywords:
                    found.append(f"{name}:{node.lineno}")
        self.assertEqual(found, [])

    def test_files_are_replaced_with_the_retrying_helper(self):
        found = []
        for name, source in FILES.items():
            for node, owner, call, _keywords in calls(source):
                path_method = call == "replace" and len(node.args) == 1 and owner and not owner.endswith("dataclasses")
                if owner == "os" and call in ("replace", "rename") or path_method:
                    if name != "agent/core/file_replace.py":
                        found.append(f"{name}:{node.lineno}: {ast.unparse(node)}")
        self.assertEqual(found, [])

    def test_only_the_controller_sends_input(self):
        """Readers, planners and scorers decide; the click itself exists in one place."""
        self.assertEqual({name for name, source in FILES.items()
                          if any(call in INPUT_CALLS for _n, _o, call, _k in calls(source))}, INPUT_FILES)

    def test_only_the_download_tools_use_the_network(self):
        self.assertEqual({name for name, source in FILES.items() if imported(source) & NETWORK_MODULES}, NETWORK_FILES)


if __name__ == "__main__":
    unittest.main()
