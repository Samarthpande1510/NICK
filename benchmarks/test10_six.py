"""The 6 mistakes that NICK couldn't write in test 6: python benchmarks/test10_six.py"""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np

from nick.checker import check
from nick.diagnostics import LOOKAHEAD_CODES
from nick.oracle import find_leak
from nick.panel import random_panel
from nick.parser import parse_one

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "benchmarks/results/test10_six.csv"
SEEDS = 5

# name in test 6: leaky file, honest file
PAIRS = {
    "model fitted on the test years": ("l32_model_on_all_years", "c25_model_on_past_years"),
    "pair ratio from the whole period": ("l33_pair_ratio_on_all_years", "c26_pair_ratio_recent"),
    "two-sided smoothing filters": ("l34_two_sided_filter", "c27_one_sided_filter"),
    "recalculating after a fill": ("l36_limit_at_todays_high", "c28_limit_orders"),
    "revised economic figures": ("l37_revised_economy", "c29_economy_first_release"),
    "director dealings on the trade date": (
        "l38_deals_before_disclosure",
        "c30_deals_after_disclosure",
    ),
}


def look(folder: str, name: str) -> tuple[str, str, str]:
    s = parse_one((ROOT / "corpus" / folder / f"{name}.nick").read_text())
    errors = check(s).errors
    timing = any(e.code in LOOKAHEAD_CODES for e in errors)
    verdict = "accepted" if not errors else "caught" if timing else "other error"
    said = "; ".join(sorted({f"{e.code.name} {e.message}" for e in errors}))
    leak = False
    for seed in range(SEEDS):
        p = random_panel(np.random.default_rng(2028 + seed), T=80, S=4)
        p.symbols[0] = "HDFCBANK"
        rng = np.random.default_rng(seed)
        leak = leak or find_leak(s, p, rng, bars=list(range(p.T)), perturbations=2) is not None
    return verdict, said, "leak" if leak else "no leak found"


def main() -> None:
    rows = []
    for name, (leaky, honest) in PAIRS.items():
        a, b = look("leaky", leaky), look("clean", honest)
        rows.append([name, *a, b[0], b[2]])
        print(f"{name:38} {a[0]} ({a[2]}); honest version {b[0]} ({b[2]})")
    with OUT.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["name", "leaky", "said", "leaky_oracle", "honest", "honest_oracle"])
        w.writerows(rows)


if __name__ == "__main__":
    main()
