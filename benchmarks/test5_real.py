"""Test 5: what look-ahead adds on real prices. Run: python benchmarks/test5_real.py data/nifty50"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sys
import warnings
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

import numpy as np

warnings.filterwarnings("ignore")

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "outside"), str(HERE)]

from cases import CASES

from nick import ast as A
from nick.checker import check
from nick.data.nifty import load, to_panel
from nick.engine import Backtest
from nick.panel import Panel
from nick.parser import parse_one

CAPITAL = 10_000_000.0
DAYS = 252
FILES = {
    "prices.parquet": "51fa773c4bec2f8c1d29a47885b982877ba2cc47bc203aea3e9b79dc92386ab9",
    "actions.parquet": "37f932cb5b5546eccbedfd49ffb66e076974c87d4d0919c606432aa6a6b4e318",
    "membership.parquet": "d0f7efdd92d8b1fbf8febe4edb9cfd2c2909cbcc57b244d281c2625d9a35d463",
}
SETTINGS = ("main", "no costs", "first half", "second half", "10 stocks")
PANEL: Panel


def part_a(case, which: str, setting: str) -> str:  # type: ignore[no-untyped-def]
    text = case.nick(which)
    n = 10 if setting == "10 stocks" else 50
    text = re.sub(r"allocate 4 stocks", f"allocate {n} stocks", text)
    extra = [] if "on conflict" in text else ["on conflict exit"]
    if setting == "10 stocks":
        text = text.replace("best by 1", "best by momentum(close, 20)[1]")
    if setting != "no costs":
        text = text.replace("cost 0%", "cost 0.1%")
    return text.rstrip().removesuffix("}") + "".join(f"    {x}\n" for x in extra) + "}\n"


def part_b(name: str, which: str, setting: str) -> str:
    from strategies import SPECS, program

    text = program(name, SPECS[name].nick)
    if "on conflict" not in text:
        text = text.rstrip().removesuffix("}") + "    on conflict exit\n}\n"
    if which == "leaky":
        text = text.replace("price(next_open)", "price(open)")
    if setting == "no costs":
        text = re.sub(r"cost .* interest", "cost 0% interest", text)
    return text


def late(s: A.Strategy) -> A.Strategy:
    def shift(r):  # type: ignore[no-untyped-def]
        return replace(r, cond=A.Lag(r.cond, A.Num(1.0))) if isinstance(r, A.Rule) else r

    return replace(s, decls=tuple(shift(x) for x in s.decls))


def curve(s: A.Strategy, setting: str) -> tuple[np.ndarray, int, int]:
    d = PANEL.dates
    middle = d[len(d) // 2]
    start = middle if setting == "second half" else None
    end = d[len(d) // 2 - 1] if setting == "first half" else None
    r = Backtest(s, PANEL, capital=CAPITAL, start=start, end=end).run()
    assert r.ok
    return r.equity, len(r.trades), sum("picked by name" in n for n in r.notes)


def numbers(eq: np.ndarray) -> tuple[float, float, float]:
    eq = np.concatenate([[CAPITAL], eq])
    r = eq[1:] / eq[:-1] - 1
    year = (eq[-1] / eq[0]) ** (DAYS / len(r)) - 1
    sharpe = r.mean() / r.std(ddof=1) * DAYS**0.5 if r.std() else 0.0
    return year, sharpe, (eq / np.maximum.accumulate(eq) - 1).min()


def interval(a: np.ndarray, b: np.ndarray, n: int = 2_000, block: int = 20) -> tuple[float, float]:
    x = np.diff(np.log(np.concatenate([[CAPITAL], a])))
    y = np.diff(np.log(np.concatenate([[CAPITAL], b])))
    rng = np.random.default_rng(2027)
    starts = rng.integers(0, len(x), (n, -(-len(x) // block)))
    rows = ((starts[:, :, None] + np.arange(block)) % len(x)).reshape(n, -1)[:, : len(x)]
    gap = np.expm1(x[rows].mean(axis=1) * DAYS) - np.expm1(y[rows].mean(axis=1) * DAYS)
    lo, hi = np.quantile(gap, [0.025, 0.975])
    return float(lo), float(hi)


def one(job: tuple[str, str, str]) -> dict[str, object]:
    part, name, setting = job
    case = next((c for c in CASES if c.name == name), None)

    def text(which: str) -> str:
        return part_a(case, which, setting) if part == "A" else part_b(name, which, setting)

    leaky, fixed = parse_one(text("leaky")), parse_one(text("fixed"))
    assert not check(leaky).ok, f"{name}: the leaky version passes"
    assert check(fixed).ok, f"{name}: the fixed version fails"
    assert check(late(fixed)).ok
    row: dict[str, object] = {
        "part": part,
        "name": name,
        "kind": case.kind if case else "same bar",
        "setting": setting,
    }
    curves = {}
    for which, s in (("leaky", leaky), ("fixed", fixed), ("late", late(fixed))):
        eq, trades, by_name = curve(s, setting)
        curves[which] = eq
        year, sharpe, drop = numbers(eq)
        row |= {
            f"{which}_year": round(year, 5),
            f"{which}_sharpe": round(sharpe, 3),
            f"{which}_drop": round(drop, 4),
            f"{which}_trades": trades,
        }
    row["added"] = round(numbers(curves["leaky"])[0] - numbers(curves["fixed"])[0], 5)
    row["low"], row["high"] = (round(v, 5) for v in interval(curves["leaky"], curves["fixed"]))
    row["late_added"] = round(numbers(curves["late"])[0] - numbers(curves["fixed"])[0], 5)
    return row


def start(path: str) -> None:
    global PANEL
    if path == "random":
        from prices import made_up

        PANEL = made_up(750, 10)
    else:
        PANEL = to_panel(load(Path(path)))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("data", help="dataset folder, or `random` to try the script")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--only", choices=SETTINGS)
    args = ap.parse_args()
    if args.data != "random":
        for name, sha in FILES.items():
            got = hashlib.sha256((Path(args.data) / name).read_bytes()).hexdigest()
            if got != sha:
                print(f"note: {name} is not the file named in PROTOCOL.md")
    a = [c.name for c in CASES if "fundamentals" not in c.leaky + c.fixed]
    from strategies import SPECS

    b = [n for n, s in SPECS.items() if not s.at_close]
    jobs = [
        (part, name, setting)
        for setting in ((args.only,) if args.only else SETTINGS)
        for part, names in (("A", a), ("B", b))
        for name in names
        if not (part == "B" and setting == "10 stocks")
    ]
    with ProcessPoolExecutor(args.workers, initializer=start, initargs=(args.data,)) as pool:
        rows = list(pool.map(one, jobs))
    if args.data != "random":
        with open(HERE / "results/test5_real.csv", "w", newline="") as f:
            w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
    for r in rows:
        if r["setting"] == "main":
            print(
                f"{r['part']} {r['name']:32} {r['leaky_year']:10.1%} {r['fixed_year']:8.1%} "
                f"{r['added']:+10.1%} [{r['low']:+.1%}, {r['high']:+.1%}]  late {r['late_added']:+.1%}"
            )
    for setting in SETTINGS:
        for part in "AB":
            some = [r for r in rows if r["setting"] == setting and r["part"] == part]
            if some:
                added = [float(str(r["added"])) for r in some]
                shift = [abs(float(str(r["late_added"]))) for r in some]
                print(
                    f"{setting:12} {part}: median {np.median(added):+.1%}, "
                    f"from {min(added):+.1%} to {max(added):+.1%}, "
                    f"clearly above zero {sum(float(str(r['low'])) > 0 for r in some)} of {len(some)}, "
                    f"one day late moves it {np.median(shift):.1%}"
                )


if __name__ == "__main__":
    main()
