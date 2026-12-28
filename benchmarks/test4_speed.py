"""Test 4: speed, on one core. Run: taskset -c 0 python benchmarks/test4_speed.py"""

from __future__ import annotations

import os

for x in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMBA_NUM_THREADS"):
    os.environ[x] = "1"

import csv
import platform
import sys
from pathlib import Path
from statistics import median
from time import perf_counter

from prices import made_up
from tools import run_backtrader, run_nick, run_vectorbt

from nick.checker import check_program
from nick.parser import parse

ROOT = Path(__file__).resolve().parent.parent
YEAR = 250
LIMIT = 60.0


def timed(run, times: int = 7) -> tuple[float, int]:
    """Median seconds. A run over a minute is not repeated."""
    took = []
    for _ in range(times):
        t = perf_counter()
        run()
        took.append(perf_counter() - t)
        if took[-1] > LIMIT:
            break
    return median(took), len(took)


def chain(n: int) -> str:
    lines = ["signal s0 = close"]
    lines += [f"signal s{i} = sma(s{i - 1}, 3) + s{i // 2}[1]" for i in range(1, n)]
    body = "\n    ".join(lines)
    return (
        f"universe u {{ NIFTY50_PIT }}\nstrategy big on u {{\n    {body}\n"
        f"    entry long when s{n - 1} > close execute_at price(next_open)\n"
        "    allocate 10 stocks equally best by volume\n    assume { cost 0% cash earns 0% }\n}\n"
    )


def checker() -> list[tuple]:
    rows = []
    for f in sorted((ROOT / "corpus").glob("*/*.nick")):
        text = f.read_text()
        s, n = timed(lambda t=text: check_program(parse(t)))
        rows.append(("nick check", f.stem, "", s, n))
    for k in (10, 100, 1000):
        text = chain(k)
        assert check_program(parse(text)).ok
        s, n = timed(lambda t=text: check_program(parse(t)))
        rows.append(("nick check", f"{k} signals", "", s, n))
    return rows


def engines(stocks: int, years: int) -> list[tuple]:
    p = made_up(years * YEAR, stocks)
    rows = []
    for tool, run in (
        ("NICK", run_nick),
        ("vectorbt", run_vectorbt),
        ("Backtrader", run_backtrader),
    ):
        s, n = timed(lambda run=run: run("sma_cross", p))
        rows.append((tool, f"{stocks} stocks", f"{years} years", s, n))
        print(*rows[-1], sep=" | ", flush=True)
    return rows


def main() -> None:
    warm = made_up(100, 10)
    for run in (run_nick, run_vectorbt, run_backtrader):
        run("sma_cross", warm)
    rows = [] if len(sys.argv) > 1 else checker()
    sizes = [(s, y) for y in (1, 5, 15) for s in (10, 50, 200, 500)]
    if len(sys.argv) > 1:
        sizes = [tuple(int(v) for v in a.split("x")) for a in sys.argv[1:]]
    slow = max((r for r in rows if "signals" not in r[1]), key=lambda r: r[3], default=None)
    print("slowest corpus file:", slow)
    print(*(r for r in rows if "signals" in r[1]), sep="\n")
    for s, y in sizes:
        rows += engines(s, y)
    if len(sys.argv) > 1:
        return
    with open(ROOT / "benchmarks" / "results" / "test4_speed.csv", "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["tool", "what", "period", "median_seconds", "runs"])
        w.writerows((*r[:3], f"{r[3]:.4f}", r[4]) for r in rows)
        info = Path("/proc/cpuinfo").read_text().splitlines()
        cpu = next((x.split(":")[1].strip() for x in info if "model name" in x), "?")
        w.writerow(["machine", cpu, platform.platform(), "", ""])


if __name__ == "__main__":
    main()
