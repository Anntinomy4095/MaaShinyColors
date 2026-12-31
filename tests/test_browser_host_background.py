"""Static contracts for the default-off BrowserHost background keepalive."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / "browser_host"


def _read(name: str) -> str:
    return (HOST / name).read_text(encoding="utf-8")


class BackgroundKeepaliveContractTests(unittest.TestCase):
    def test_controller_is_never_hidden_or_suspended(self) -> None:
        for path in HOST.glob("*.cs"):
            source = path.read_text(encoding="utf-8")
            for pattern in (r"\.TrySuspendAsync\(", r"IsVisible\s*=\s*false", r"MemoryUsageTargetLevel\s*="):
                self.assertIsNone(re.search(pattern, source), f"{path.name}: {pattern}")

    def test_hide_never_minimizes_or_recreates_the_window(self) -> None:
        keeper = _read("BackgroundKeeper.cs")
        self.assertIn("DwmwaCloak = 13", keeper)
        self.assertNotRegex(keeper, r"ShowInTaskbar\s*=")
        self.assertNotRegex(keeper, r"WindowState\s*=")
        self.assertNotIn("SendInput", keeper)
        self.assertNotIn("SetCursorPos", keeper)
        # A hidden window must not take the foreground on an automated gesture.
        self.assertIn("NoActivate(handle, true)", keeper)
        self.assertRegex(keeper, re.escape('DefaultOrder = { Cloaked, Offscreen }'))

    def test_heartbeat_page_is_local_and_packaged(self) -> None:
        page = (HOST / "demo" / "heartbeat.html").read_text(encoding="utf-8")
        self.assertIn("default-src 'none'", page)
        self.assertNotRegex(page, r"https?://")
        self.assertIn("requestAnimationFrame", page)
        self.assertIn("setInterval", page)
        self.assertIn(r"demo\heartbeat.html", _read("MaaShinyColors.BrowserHost.csproj"))


if __name__ == "__main__":
    unittest.main()
