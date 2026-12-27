"""Test 1: outside examples, then random strategies. Run: python benchmarks/test1_catch.py"""

from __future__ import annotations

import csv
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "outside"), str(HERE.parent / "tests")]

from cases import CASES

from nick import ast as A
from nick.checker import check
from nick.diagnostics import LOOKAHEAD_CODES
from nick.evaluator import EvalError, Evaluator
from nick.oracle import find_leak
from nick.panel import Panel, random_panel
from nick.parser import parse_one

RANDOM = 10_000
WORKERS = 4


def outside(i: int) -> dict[str, object]:
    c = CASES[i]
    row: dict[str, object] = {"name": c.name, "kind": c.kind}
    panel = random_panel(np.random.default_rng(2027), T=90, S=4)
    for which in ("leaky", "fixed"):
        s = parse_one(c.nick(which))
        codes = sorted({d.code.name for d in check(s).errors})
        timing = [x for x in codes if x in {y.name for y in LOOKAHEAD_CODES}]
        row[which] = "accepted" if not codes else "caught" if timing else "other error"
        row[f"{which}_codes"] = " ".join(codes)
        w = None
        for seed in range(3 if which == "leaky" else 1):
            w = find_leak(
                s, panel, np.random.default_rng(seed), bars=list(range(panel.T)), perturbations=2
            )
            if w:
                break
        row[f"{which}_oracle"] = "leak" if w else "no leak found"
    return row


def changes(s: A.Strategy, panel: Panel) -> bool:
    """Does any rule give more than one answer? `open < open` never does, so it can't leak either."""
    ev = Evaluator(s, panel)
    for r in s.of_type(A.Rule):
        v = np.array([np.nan_to_num(ev.value(r.cond, t)) for t in range(0, panel.T, 3)])
        if v.min() != v.max():
            return True
    return False


def randoms(part: int) -> tuple[Counter[str], set[str], set[str]]:
    from hypothesis import HealthCheck, Phase, given, seed, settings
    from hypothesis import strategies as st

    from test_soundness import strategies

    panel = random_panel(np.random.default_rng(900 + part), T=36, S=3, weekends=part % 2 == 1)
    count: Counter[str] = Counter()
    different: set[str] = set()
    useful: set[str] = set()

    @seed(2_027_000 + part)
    @settings(
        max_examples=RANDOM // WORKERS,
        deadline=None,
        database=None,
        phases=[Phase.generate],
        suppress_health_check=list(HealthCheck),
    )
    @given(strategies(), st.integers(0, 2**32 - 1))
    def go(s, n):  # type: ignore[no-untyped-def]
        ok = check(s).ok
        side = "accepted" if ok else "rejected"
        count[side] += 1
        different.add(repr(s))
        try:
            w = find_leak(
                s, panel, np.random.default_rng(n), bars=list(range(0, 36, 2)), perturbations=2
            )
        except (EvalError, RecursionError):
            count[f"{side}, can't be evaluated"] += 1
            return
        if w:
            count[f"{side}, leak shown"] += 1
        if ok and changes(s, panel):
            useful.add(repr(s))

    go()
    return count, different, useful


def main() -> None:
    results = HERE / "results"
    results.mkdir(exist_ok=True)
    with ProcessPoolExecutor(WORKERS) as pool:
        rows = list(pool.map(outside, range(len(CASES))))
        parts = list(pool.map(randoms, range(WORKERS)))
    total = sum((p[0] for p in parts), Counter())
    total["different strategies"] = len(set().union(*(p[1] for p in parts)))
    total["accepted, different, and the answer changes"] = len(set().union(*(p[2] for p in parts)))
    with open(results / "test1_outside.csv", "w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    with open(results / "test1_random.csv", "w", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["what", "count"])
        out.writerows(sorted(total.items()))
    for r in rows:
        print(*(str(v) for v in r.values()), sep=" | ")
    print("caught", sum(r["leaky"] == "caught" for r in rows), "of", len(rows))
    print("wrongly rejected", sum(r["fixed"] != "accepted" for r in rows), "of", len(rows))
    print(dict(sorted(total.items())))


if __name__ == "__main__":
    main()
