"""推荐卖出 (ui/components/knowhow-sell.js): the whole-library advice uses the rules of
agent/core/knowhow_keep.decide. Synthetic libraries only; the JS result is compared with a Python reference that runs
knowhow_keep.decide over the same greedy order (weakest 評価値 first, a sold copy leaves the library)."""
from __future__ import annotations

import json
import random
import shutil
import subprocess
import unittest
from pathlib import Path

from agent.core import knowhow_books as kb
from agent.core import knowhow_keep as kk

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
STATS = {"vo": 100, "da": 100, "vi": 100, "me": 100}
NAMES = ["Center適正◯", "Leader適正◯", "思い出(ノウハウ)+", "エキシビションマッチ+", "ファンの声援+", "WING優勝",
         "VocalUP+", "VocalUP++", "DanceUP+++", "歌姫楽宴(Vo)", "パッシブスキル延長", "目標達成(Da)", "プロダンサー"]


def run_node(body, data):
    script = ("const data = JSON.parse(process.argv[1]);\n"
              "const base = 'file:///' + process.cwd().replace(/\\\\/g, '/') + '/';\n"
              "const d = await import(new URL('ui/components/knowhow-data.js', base));\n"
              "const s = await import(new URL('ui/components/knowhow-sell.js', base));\n" + body)
    result = subprocess.run([NODE, "--input-type=module", "-e", script, json.dumps(data, ensure_ascii=False)],
                            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


def book(fp, rows, *, value=100, count=1, **extra):
    return {"fingerprint": fp, "title": f"【{fp}】櫻木真乃", "idol": "櫻木真乃", "stats": dict(STATS), "eval_value": value,
            "rows": [{"name": n, "level": lv} for n, lv in rows], "knowhow_count": len(rows), "count": count,
            "protected": False, "marked": False, **extra}


def js_advice(books, wanted, strategy, counts_ok):
    """Same book ids on both sides: the fingerprint the Python record derives from the content (as knowhow.js has)."""
    books = [{**b, "fingerprint": kb.KnowhowBookRecord.from_dict({**b, "source": "scan"}).fingerprint} for b in books]
    out = run_node("const a = s.sellAdvice(d.cleanBooks({ books: data.books }), d.cleanWanted(data.wanted),"
                   " { strategy: data.strategy, countsOk: data.counts_ok });"
                   "console.log(JSON.stringify(Object.fromEntries([...a.books].map(([k, v]) => [k, [v.copies, v.reason]]))));",
                   {"books": books, "wanted": wanted, "strategy": strategy, "counts_ok": counts_ok})
    return {k: tuple(v) for k, v in out.items()}


def ids(books, advice):
    """Python-fingerprint keys -> the test's own ids."""
    back = {kb.KnowhowBookRecord.from_dict({**b, "source": "scan"}).fingerprint: b["fingerprint"] for b in books}
    return {back[k]: v for k, v in advice.items()}


def py_advice(books, wanted, strategy, counts_ok):
    records = [kb.KnowhowBookRecord.from_dict({**b, "source": "scan"}) for b in books]
    items = kb.clean_wanted(wanted)
    settings = kk.KeepSettings(sell=True, strategy=strategy)
    counts = {r.fingerprint: r.count for r in records}
    out = {}
    for r in sorted(records, key=lambda r: (r.eval_value or 0, r.fingerprint)):
        for _ in range(r.count):
            counts[r.fingerprint] -= 1
            pool = kk._Pool((x, counts[x.fingerprint]) for x in records)
            v = kk.decide(r, items, pool, settings, counts_ok=counts_ok)
            if v.action != "sell":
                counts[r.fingerprint] += 1
                break
            copies, _ = out.get(r.fingerprint, (0, v.reason))
            out[r.fingerprint] = (copies + 1, v.reason)
    return out


@unittest.skipUnless(NODE, "node not installed")
class SellAdviceTests(unittest.TestCase):
    WANTED = [{"name": "Center適正◯", "min_level": 3}, {"name": "思い出(ノウハウ)", "match": "prefix", "min_level": 2}]

    def test_rules(self):
        books = [
            book("low", [("ファンの声援+", 5), ("WING優勝", 3), ("VocalUP+", 1)], value=50),          # nothing useful
            book("other", [("パッシブスキル延長", 4)], value=60),                                   # an entry the library lacks
            book("need", [("Center適正◯", 4), ("ファンの声援+", 2)], value=70, count=3),          # 3 copies of a need
            book("kept", [("ファンの声援+", 1)], value=40, protected=True),
            book("marked", [("WING優勝", 1)], value=41, marked=True),
            book("head", [("DanceUP+++", 3), ("ファンの声援+", 1)], value=42),                     # ++ heads are needs
        ]
        self.assertEqual(ids(books, js_advice(books, self.WANTED, "useless_only", True)), {"low": (1, "useless")})
        # keep1: 3 copies of 「need」: the first two each see >= 1 other copy, the last one is kept
        self.assertEqual(ids(books, js_advice(books, self.WANTED, "keep1", True)), {"low": (1, "useless"), "need": (2, "enough")})
        self.assertEqual(ids(books, js_advice(books, self.WANTED, "keep3", True)), {"low": (1, "useless")})
        # without a complete library read, only books of low entries (no 「other」 row is judged against the library)
        self.assertEqual(ids(books, js_advice(books, self.WANTED, "keep1", False)), {"low": (1, "useless")})
        self.assertEqual(ids(books, js_advice(books, [], "useless_only", True)), {})                     # no Target: no advice

    def test_matches_knowhow_keep_on_random_libraries(self):
        rng = random.Random(20261128)
        for case in range(12):
            books = []
            for i in range(rng.randint(4, 14)):
                rows = [(n, rng.randint(1, 5)) for n in rng.sample(NAMES, rng.randint(1, 5))]
                books.append(book(f"b{case}-{i}", rows, value=rng.randint(10, 900), count=rng.choice((1, 1, 1, 2, 3)),
                                  protected=rng.random() < 0.1, marked=rng.random() < 0.1))
            wanted = rng.sample(self.WANTED + [{"name": "エキシビションマッチ", "match": "prefix", "min_level": 3},
                                               {"name": "プロダンサー", "min_level": 2}], rng.randint(1, 4))
            for strategy in kk.STRATEGIES:
                for counts_ok in (True, False):
                    with self.subTest(case=case, strategy=strategy, counts_ok=counts_ok):
                        self.assertEqual(ids(books, js_advice(books, wanted, strategy, counts_ok)),
                                         ids(books, py_advice(books, wanted, strategy, counts_ok)))

    def test_counts_ok_needs_a_complete_grid_equal_to_the_library(self):
        out = run_node("const B = d.cleanBooks({ books: data.books });"
                       "console.log(JSON.stringify([s.libraryCountsOk(B, data.a), s.libraryCountsOk(B, data.b),"
                       " s.libraryCountsOk(B, data.c), s.libraryCountsOk(B, null)]));",
                       {"books": [book("x", [("WING優勝", 1)], count=2), book("y", [("WING優勝", 2)])],
                        "a": {"grid": {"complete": True, "owned_total": 3}, "sync": {"state": "up_to_date"}},
                        "b": {"grid": {"complete": True, "owned_total": 4}, "sync": None},
                        "c": {"grid": {"complete": True, "owned_total": 3}, "sync": {"state": "new_books"}}})
        self.assertEqual(out, [True, False, False, False])


if __name__ == "__main__":
    unittest.main()
