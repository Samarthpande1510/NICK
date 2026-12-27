"""Test 3: the same trades in three tools. Needs vectorbt and backtrader; see README.md here."""

from __future__ import annotations

import csv
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from prices import made_up
from tools import SPECS, run_backtrader, run_nick, run_vectorbt


def same(a: tuple, b: tuple) -> bool:
    if a[:3] != b[:3] or a[5] != b[5]:
        return False
    nums = [(a[3], b[3]), (a[4], b[4])] + ([(a[6], b[6])] if a[6] is not None else [])
    return all(abs(x - y) < 1e-6 for x, y in nums)


def compare(name: str) -> list[tuple]:
    p = made_up(750, 10)
    rows = []
    trades, value = run_nick(name, p)
    trades.sort(key=lambda t: (t[2], t[0]))
    for tool, f in (("vectorbt", run_vectorbt), ("Backtrader", run_backtrader)):
        other, v = f(name, p)
        other.sort(key=lambda t: (t[2], t[0]))
        bad = [(a, b) for a, b in zip(trades, other, strict=False) if not same(a, b)]
        gap = abs(v[-1] / value[-1] - 1)
        ok = not bad and len(other) == len(trades) and gap < 1e-4
        rows.append((name, tool, len(trades), len(other), len(bad), f"{gap:.1e}", ok, bad[:1]))
    return rows


def main() -> None:
    with ProcessPoolExecutor(4) as pool:
        rows = [r for part in pool.map(compare, SPECS) for r in part]
    out = Path(__file__).parent / "results" / "test3_engine.csv"
    with open(out, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["strategy", "tool", "nick_trades", "trades", "different", "value_gap", "pass"])
        w.writerows(r[:-1] for r in rows)
    for r in rows:
        print(*r[:-1], sep=" | ")
        for a, b in r[-1]:
            print("   first difference:", a, b, sep="\n     ")


if __name__ == "__main__":
    main()
