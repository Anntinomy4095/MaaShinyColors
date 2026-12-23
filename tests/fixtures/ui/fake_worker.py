"""Deterministic child for the offline scan and card-library supervisor tests."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def wait_for(path):
    deadline = time.monotonic() + 60
    while not Path(path).exists():
        if time.monotonic() >= deadline:
            raise TimeoutError(path)
        time.sleep(0.03)


def main(scenario, stop="", release="", pid="", report="", events="[]"):
    if scenario == "stall-scan":
        if pid:
            Path(pid).write_text(str(os.getpid()), encoding="ascii")
        time.sleep(60)
        return 0
    if scenario == "pause":
        wait_for(stop)
    if scenario == "tree":
        # Signal readiness from the running descendant, not the Windows venv launcher.
        subprocess.Popen([sys._base_executable, __file__, "stall-scan", "", "", pid],
                         creationflags=subprocess.CREATE_NO_WINDOW)
    if scenario in {"wait", "tree", "stall", "pause-ignored"}:
        wait_for(release)
    for event in json.loads(events):
        print(json.dumps(event), file=sys.stderr, flush=True)
        if event.get("updated_cards") == 100 or event["phase"] == "items":
            wait_for(release)
    if scenario == "verbose":
        for _ in range(1000):
            print("log-" + "x" * 100, file=sys.stderr)
    if report:
        print("not-json" if scenario == "bad" else Path(report).read_text(encoding="utf-8-sig"), end="")
    return 3 if scenario in {"nonzero", "partial-exit", "network"} else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
