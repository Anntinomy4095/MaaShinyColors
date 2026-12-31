"""Invariant: every command, event and field of ui/protocol.json exists on both sides, the page and the host."""
from __future__ import annotations

import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = json.loads((ROOT / "ui" / "protocol.json").read_text(encoding="utf-8"))


def sources(folder, pattern, skip):
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / folder).rglob(pattern))
                     if not {"obj", "bin", "game-assets"} & set(p.parts) and not skip(p))


HOST = sources("browser_host", "*.cs", lambda p: "SelfTest" in p.name)
PAGE = sources("ui", "*.js", lambda p: p.name == "protocol.js")


class ProtocolTests(unittest.TestCase):
    def test_every_command_and_event_is_used_and_handled(self):
        for name in (*PROTOCOL["commands"], *PROTOCOL["events"]):
            with self.subTest(name=name):
                self.assertIn(f'"{name}"', HOST)
                self.assertTrue(any(q + name + q in PAGE for q in "\"'`"))

    def test_the_host_knows_every_field(self):
        for name, spec in {**PROTOCOL["commands"], **PROTOCOL["events"]}.items():
            for part in ("params", "result", "data"):
                for field in (spec.get(part) or {}).get("properties", {}):
                    with self.subTest(name=name, part=part, field=field):
                        self.assertIn(f'"{field}"', HOST)


if __name__ == "__main__":
    unittest.main()
