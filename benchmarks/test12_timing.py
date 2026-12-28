"""Tests 12 and 13, on the real NIFTY 50 data: the moment of the fill, and luck.

Run: python benchmarks/test12_timing.py data/nifty50_paper_2026-12-28_dates
"""

from __future__ import annotations

import argparse
import csv
import sys
import warnings
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "outside")]

import test5_real as t5
from cases import CASES

from nick import ast as A
from nick.avail import ExecEvent
from nick.engine import Backtest
from nick.parser import parse_one

warnings.filterwarnings("ignore")

STEPS = [(d, p) for d in range(6) for p in ("open", "close")]
DRAWS = 10_000


def filled(s: A.Strategy, day: int, moment: str) -> A.Strategy:
    """The same rules, with every order filled `day` days after the decision, at the open or close."""
    event = {
        (0, "open"): ExecEvent.OPEN,
        (0, "close"): ExecEvent.CLOSE,
        (1, "open"): ExecEvent.NEXT_OPEN,
        (1, "close"): ExecEvent.NEXT_CLOSE,
    }[min(day, 1), moment]

    def move(d: A.Decl) -> A.Decl:
        if not isinstance(d, A.Rule):
            return d
        cond = A.Lag(d.cond, A.Num(float(day - 1))) if day > 1 else d.cond
        return replace(d, cond=cond, event=event)

    return replace(s, decls=tuple(move(d) for d in s.decls))


def step(job: tuple[str, int, str]) -> dict[str, object]:
    name, day, moment = job
    s = filled(parse_one(t5.part_b(name, "fixed", "main")), day, moment)
    eq, trades, _ = t5.curve(s, "main")
    year, sharpe, _ = t5.numbers(eq)
    return {"name": name, "day": day, "moment": moment, "look_ahead": day == 0,
            "year": round(year, 5), "sharpe": round(sharpe, 3), "trades": trades}  # fmt: skip


def why(name: str) -> dict[str, object]:
    """The move from the open of the signal day to the next open, at entries and at exits."""
    p = t5.PANEL
    r = Backtest(parse_one(t5.part_b(name, "fixed", "main")), p, capital=t5.CAPITAL).run()
    day = {d: i for i, d in enumerate(p.dates)}
    col = {x: i for i, x in enumerate(p.symbols)}
    o = p.fields["open"]
    ratio = np.ones((p.T, p.S))
    for a in p.actions:
        ratio[a.ex_bar, a.symbol] *= a.ratio

    def move(when: object, symbol: str) -> float:
        t, j = day[when], col[symbol]  # type: ignore[index]
        return float(o[t, j] * ratio[t, j] / o[t - 1, j] - 1) if t else np.nan

    side = np.array([1 if t.side == "long" else -1 for t in r.trades])
    into = np.array([move(t.entry_date, t.symbol.split(">")[0]) for t in r.trades])
    out = np.array(
        [move(t.exit_date, t.symbol.split(">")[-1]) if t.exit_date else np.nan for t in r.trades]
    )
    a, b = float(np.nanmean(side * into)), float(np.nanmean(side * out))
    return {"name": name, "trades": len(side), "entry_move": round(a, 6), "exit_move": round(b, 6),
            "advantage": round(a - b, 6)}  # fmt: skip


def luck(job: tuple[str, str]) -> tuple[dict[str, object], np.ndarray, np.ndarray]:
    part, name = job
    case = next((c for c in CASES if c.name == name), None)
    curves = []
    for which in ("leaky", "fixed"):
        text = t5.part_a(case, which, "main") if part == "A" else t5.part_b(name, which, "main")
        curves.append(t5.curve(parse_one(text), "main")[0])
    x, y = (np.diff(np.log(np.concatenate([[t5.CAPITAL], c]))) for c in curves)
    gap = x - y
    row: dict[str, object] = {"part": part, "name": name, "mean_daily_gap": f"{gap.mean():.8f}"}
    for block in (20, 5, 60):
        rng = np.random.default_rng(2030 + block)
        n = len(gap)
        # block sums from running totals, so nothing big is kept in memory
        total = np.concatenate([[0.0], np.cumsum(np.concatenate([gap, gap[:block]]))])
        k, rest = divmod(n, block)
        starts = rng.integers(0, n, (DRAWS, k + 1))
        s = (total[starts[:, :k] + block] - total[starts[:, :k]]).sum(axis=1)
        s += total[starts[:, k] + rest] - total[starts[:, k]]
        off = np.abs(s / n - gap.mean())
        row[f"p_{block}"] = (1 + int((off >= abs(gap.mean())).sum())) / (DRAWS + 1)
    return row, curves[0], curves[1]


def holm(p: list[float]) -> list[float]:
    out, worst = [0.0] * len(p), 0.0
    for rank, i in enumerate(sorted(range(len(p)), key=p.__getitem__)):
        worst = max(worst, min(1.0, p[i] * (len(p) - rank)))
        out[i] = worst
    return out


def save(name: str, rows: list[dict[str, object]]) -> None:
    with open(HERE / f"results/{name}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("data", help="dataset folder, or `random` to try the script")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    from strategies import SPECS

    b = [n for n, s in SPECS.items() if not s.at_close]
    a = [c.name for c in CASES if "fundamentals" not in c.leaky + c.fixed]
    with ProcessPoolExecutor(args.workers, initializer=t5.start, initargs=(args.data,)) as pool:
        ladder = pool.map(step, [(n, d, m) for n in b for d, m in STEPS])
        reasons = pool.map(why, b)
        tests = pool.map(luck, [("A", n) for n in a] + [("B", n) for n in b])
        steps, whys, lucks = list(ladder), list(reasons), list(tests)
    rows = [r for r, _, _ in lucks]
    for block in (20, 5, 60):
        for r, h in zip(rows, holm([float(str(r[f"p_{block}"])) for r in rows]), strict=True):
            r[f"holm_{block}"] = round(h, 5)
    t5.start(args.data)
    dates = t5.PANEL.dates
    last = [
        i for i in range(len(dates)) if i + 1 == len(dates) or dates[i].month != dates[i + 1].month
    ]
    curves = [
        {"month": dates[i].isoformat()[:7]}
        | {f"{r['name']} {w}": round(c[i] / t5.CAPITAL, 4)
           for r, x, y in lucks if r["part"] == "B" for w, c in (("mistake", x), ("fixed", y))}
        for i in last
    ]  # fmt: skip
    if args.data != "random":
        save("test12_ladder", steps)
        save("test12_why", whys)
        save("test13_luck", rows)
        save("test13_curves", curves)
    for n in b:
        print(f"{n:18}", *(f"{float(str(r['year'])):7.1%}" for r in steps if r["name"] == n))
    for r in whys:
        print(r)
    for block in (20, 5, 60):
        print("block", block, "p<5%:", sum(float(str(r[f"p_{block}"])) < 0.05 for r in rows),
              "after Holm:", sum(float(str(r[f"holm_{block}"])) < 0.05 for r in rows))  # fmt: skip


if __name__ == "__main__":
    main()
