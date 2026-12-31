"""Run the unit tests by level, a few processes at a time.

  python tools/run_tests.py               quick: invariants, rules and page logic
  python tools/run_tests.py full          every level, in this order: LEVELS
  python tools/run_tests.py replay host   the named levels
  python tools/run_tests.py wing match    the invariants and every module whose name contains the word
  python tools/run_tests.py --changed     the invariants and the modules that mention a changed file

A later level starts only when the earlier ones passed (--keep-going runs them all). The seconds of each module are kept in
dev_assets/private/test-times.json, so the slow ones start first. A replay test that fails is run once more on its own:
its page timeouts are real seconds, which a busy computer uses up. It counts as passed then, and is named in the report."""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
TIMES = ROOT / "dev_assets" / "private" / "test-times.json"
LEVELS = {
    "invariant": "跨任务的不变量",
    "rules": "规则与计算，不读截图",
    "ui": "界面逻辑（Node）",
    "screens": "截图识别，不经 Maa",
    "replay": "Maa 离线回放",
    "host": "宿主与打包（.NET、PowerShell）",
}
QUICK = ("invariant", "rules", "ui")
MARKS = (("host", r"which\([\"'](dotnet|pwsh|powershell)|csc\.exe"),
         ("replay", r"import maa\b|from maa\b|HAVE_MAA|maa_probe|private_ready|find_spec\(\"maa\"\)|launcher\.run\("),
         ("ui", r"[\"']node[\"'][,)]"),
         ("screens", r"needs_frames|needs_manifest_frames|\.png\b"))
BATCH = 12                 # quick modules share a process; Maa ones never do (its memory is not returned)
MODULE_TIMEOUT = 1200


def level_of(name: str, source: str) -> str:
    if name.startswith("test_invariant_"):
        return "invariant"
    level = next((level for level, pattern in MARKS if re.search(pattern, source)), "rules")
    return "ui" if level == "rules" and name.startswith("test_ui_") else level


def modules() -> dict[str, str]:
    return {p.stem: level_of(p.stem, p.read_text(encoding="utf-8")) for p in sorted((ROOT / "tests").glob("test_*.py"))}


def changed_modules(all_modules: dict[str, str]) -> set[str]:
    out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=ROOT, capture_output=True,
                         text=True, encoding="utf-8", check=True).stdout
    paths = [line[3:].split(" -> ")[-1].strip('"') for line in out.splitlines()]
    stems = {Path(p).stem for p in paths if p.startswith(("agent/", "tools/", "ui/", "assets/", "browser_host/"))}
    picked = {Path(p).stem for p in paths if p.startswith("tests/")} & set(all_modules)
    for name in all_modules:
        words = set(re.findall(r"[\w-]+", (ROOT / "tests" / f"{name}.py").read_text(encoding="utf-8")))
        if words & stems:
            picked.add(name)
    return picked


def select(words: list[str], changed: bool, all_modules: dict[str, str]) -> list[str]:
    if changed:
        picked = changed_modules(all_modules)
    elif not words or words == ["quick"]:
        return [m for m, level in all_modules.items() if level in QUICK]
    elif words == ["full"]:
        return list(all_modules)
    else:
        named = [w for w in words if w not in LEVELS]
        picked = {m for m, level in all_modules.items() if level in words or any(w in m for w in named)}
        for word in named:
            if not any(word in m for m in all_modules):
                raise SystemExit(f"没有名称包含 {word} 的测试")
        if not named:
            return sorted(picked)
    return sorted(picked | {m for m, level in all_modules.items() if level == "invariant"})


def batches(names: list[str], level: str, times: dict[str, float]) -> list[list[str]]:
    names = sorted(names, key=lambda m: -times.get(m, 5.0))
    size = 1 if level in ("replay", "host") else BATCH
    slow = [[m] for m in names if times.get(m, 0.0) > 20] if size > 1 else []
    rest = names[len(slow):]
    return slow + [rest[i:i + size] for i in range(0, len(rest), size)]


class Result(unittest.TextTestResult):
    """Seconds per module and the skipped tests with their reason."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.seconds: Counter = Counter()

    def startTest(self, test):
        self._began = time.perf_counter()
        super().startTest(test)

    def stopTest(self, test):
        super().stopTest(test)
        self.seconds[type(test).__module__.split(".")[-1]] += time.perf_counter() - self._began


def child(names: list[str], report: Path) -> int:
    sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
    seconds, bad, run, skipped = {}, [], 0, []
    for name in names:
        began = time.perf_counter()
        suite = unittest.defaultTestLoader.loadTestsFromName(f"tests.{name}")
        result = unittest.TextTestRunner(verbosity=1, resultclass=Result).run(suite)
        seconds[name] = round(time.perf_counter() - began, 2)
        run += result.testsRun
        skipped += [str(reason) for _test, reason in result.skipped]
        bad += [test.id() for test, _trace in result.failures + result.errors]
        bad += [test.id() for test in result.unexpectedSuccesses]
    report.write_text(json.dumps({"seconds": seconds, "bad": bad, "run": run, "skipped": skipped}, ensure_ascii=False),
                      encoding="utf-8")
    return 1 if bad else 0


def run_batch(names: list[str], folder: Path) -> tuple[list[str], dict, str]:
    report = folder / f"{names[0]}.json"
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": os.pathsep.join((str(ROOT), str(ROOT / "tests")))}
    command = [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "--child", str(report), *names]
    try:
        done = subprocess.run(command, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding="utf-8", errors="replace", timeout=MODULE_TIMEOUT * len(names))
        output, code = done.stdout, done.returncode
    except subprocess.TimeoutExpired as exc:
        output, code = str(exc.stdout or "")[-4000:] + "\n超时", 1
    if report.is_file():
        data = json.loads(report.read_text(encoding="utf-8"))
        if code and not data["bad"]:
            data["bad"] = [f"{names[0]}: 退出码 {code}"]
        return names, data, output
    return names, {"seconds": {}, "bad": [f"{', '.join(names)}: 进程中断（{code}）"], "run": 0, "skipped": []}, output


def again(bad: list[str], folder: Path) -> tuple[list[str], list[str]]:
    """(still failing, passed on their own) of the failed tests of a level, one after another."""
    still, passed = [], []
    for name in dict.fromkeys(b.split(" (")[0] for b in bad):          # the sub-tests of one test run together
        alone = name.removeprefix("tests.")
        good = name.startswith("tests.") and not run_batch([alone], folder)[1]["bad"]
        (passed if good else still).append(name)
    return still, passed


def failures(output: str) -> str:
    parts = re.split(r"(?m)^={70}$", output)
    return "\n".join(p.strip() for p in parts[1:])[-6000:] or output[-3000:]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("words", nargs="*", help="quick, full, a level, or a part of a module name")
    parser.add_argument("--changed", action="store_true")
    parser.add_argument("--keep-going", action="store_true")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("-j", "--jobs", type=int, default=2)
    parser.add_argument("--child", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")   # a redirected console uses the ANSI code page
    if args.child:
        return child(args.words, args.child)

    all_modules = modules()
    names = select(args.words, args.changed, all_modules)
    times = json.loads(TIMES.read_text(encoding="utf-8")) if TIMES.is_file() else {}
    if args.list:
        for level, title in LEVELS.items():
            rows = [m for m in names if all_modules[m] == level]
            if rows:
                print(f"{level}（{title}）{len(rows)} 个，约 {sum(times.get(m, 0) for m in rows):.0f} 秒")
                print("".join(f"  {m}\n" for m in rows), end="")
        return 0

    bad, busy, skipped, total, began = [], [], Counter(), 0, time.perf_counter()
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(max(1, args.jobs)) as pool:
        for level, title in LEVELS.items():
            rows = [m for m in names if all_modules[m] == level]
            if not rows:
                continue
            level_began, level_run, level_bad = time.perf_counter(), 0, []
            for _names, data, output in pool.map(lambda b: run_batch(b, Path(folder)), batches(rows, level, times)):
                times.update(data["seconds"])
                level_run += data["run"]
                skipped.update(data["skipped"])
                if data["bad"]:
                    level_bad += data["bad"]
                    print(failures(output), flush=True)
            if level == "replay" and level_bad:
                level_bad, passed = again(level_bad, Path(folder))
                busy += passed
            total += level_run
            bad += level_bad
            print(f"{'失败' if level_bad else '通过'}  {level}（{title}）：{len(rows)} 个模块，{level_run} 项，"
                  f"{time.perf_counter() - level_began:.0f} 秒", flush=True)
            if level_bad and not args.keep_going:
                break
    if TIMES.parent.is_dir():
        TIMES.write_text(json.dumps(dict(sorted(times.items())), indent=0), encoding="utf-8")
    print(f"共 {total} 项，跳过 {sum(skipped.values())}，失败 {len(bad)}，{time.perf_counter() - began:.0f} 秒")
    for reason, count in skipped.most_common(8):
        print(f"  跳过 {count}：{reason[:110]}")
    for name in busy:
        print(f"  首次失败、单独重跑通过：{name}")
    for name in bad:
        print(f"  失败：{name}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
