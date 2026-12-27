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

from nick.checker import check
from nick.diagnostics import LOOKAHEAD_CODES
from nick.evaluator import EvalError
from nick.oracle import find_leak
from nick.panel import random_panel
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


def randoms(part: int) -> Counter[str]:
    from hypothesis import HealthCheck, Phase, given, seed, settings
    from hypothesis import strategies as st

    from test_soundness import strategies

    panel = random_panel(np.random.default_rng(900 + part), T=36, S=3)
    count: Counter[str] = Counter()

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
        try:
            w = find_leak(
                s, panel, np.random.default_rng(n), bars=list(range(0, 36, 2)), perturbations=2
            )
        except (EvalError, RecursionError):
            count[f"{side}, can't be evaluated"] += 1
            return
        if w:
            count[f"{side}, leak shown"] += 1

    go()
    return count


def main() -> None:
    results = HERE / "results"
    results.mkdir(exist_ok=True)
    with ProcessPoolExecutor(WORKERS) as pool:
        rows = list(pool.map(outside, range(len(CASES))))
        total = sum(pool.map(randoms, range(WORKERS)), Counter())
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
