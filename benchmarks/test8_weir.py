"""Test 8: NICK against weir. Run: python benchmarks/test8_weir.py {moments,random,trades,speed} OUT

Needs both in one environment. It runs weir's code, so do it walled off. For speed, use `taskset -c 0`.
"""

from __future__ import annotations

import os

for x in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "POLARS_MAX_THREADS", "RAYON_NUM_THREADS"):
    os.environ[x] = "1"

import csv
import sys
import warnings
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import median
from time import perf_counter

import numpy as np
import pandas as pd
import weir
from prices import made_up
from wording import exit_wins

from nick.checker import check
from nick.diagnostics import LOOKAHEAD_CODES
from nick.engine import Backtest
from nick.panel import Panel
from nick.parser import parse_one

NEXT = "execute_at price(next_open)"
DOWN = f"exit when dropping(close, 3) {NEXT}"


def nick_text(body: str, slots: int = 10, cost: str = "0.1%") -> str:
    return (
        f"universe u {{ NIFTY50_PIT }}\n\nstrategy s on u {{\n{exit_wins(body)}\n"
        f"allocate {slots} stocks equally best by 1\nassume {{ cost {cost} interest 0% }}\n}}\n"
    )


def nick_says(body: str) -> str:
    errors = check(parse_one(nick_text(body))).errors
    if not errors:
        return "accepted"
    return "refused" if any(e.code in LOOKAHEAD_CODES for e in errors) else "other error"


def weir_run(source: str, **names: object) -> dict:
    space: dict = {}
    exec("from weir import *\nfrom weir import ta", space)  # noqa: S102
    space.update(names)
    exec(compile(source, "strategy", "exec"), space)  # noqa: S102
    return space


def wide(p: Panel) -> dict[str, pd.DataFrame]:
    idx = pd.DatetimeIndex(p.dates)
    return {f: pd.DataFrame(p.fields[f], idx, p.symbols) for f in ("open", "high", "low", "close")}


def save(rows: list[tuple], head: tuple, path: Path) -> None:
    with open(path, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(head)
        w.writerows(rows)


# A. When a trade may happen

DATA = ["close[1]", "open", "high", "low", "volume", "close"]
MOMENTS = ["open", "close", "next_open", "next_close"]
HEADER = (
    "@strategy(size=percent_of_equity(95), capital=100_000, sleeves=10)\n"
    "def s(open: Price, high: Price, low: Price, close: Price, volume: Volume) -> Orders:\n"
)


def honest(data: str, moment: str) -> bool:
    if data == "close[1]" or moment.startswith("next"):
        return True
    return moment == "close" and data == "open"


def weir_moment(data: str, moment: str, side: str) -> str | None:
    x = {"close[1]": "lag(close, 1)"}.get(data, data)
    if moment == "open":
        return None
    late = f"lag({x}, 1)" if moment == "next_close" else x
    if side == "exit":
        how = "exit" if moment == "next_open" else "exit_on_close"
        return HEADER + f"    return Orders(entry=where(close > 0, 1.0, 0.0), {how}={late} > 50)\n"
    if moment == "next_open":
        return HEADER + f"    return Orders(entry=where({x} > 50, 1.0, 0.0), exit=close < 1)\n"
    return (
        '@portfolio(capital=100_000, fills="close")\n'
        "def s(open: Price, high: Price, low: Price, close: Price, volume: Volume) -> Weights:\n"
        f"    return Weights(where({late} > 50, 0.05, 0.0))\n"
    )


def weir_says(source: str | None, bars: dict) -> str:
    if source is None:
        return "can't be written"
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always")
        try:
            weir_run(source + "s.backtest(bars)\n", bars=bars)
        except weir.WeirError as e:
            return "refused" if "lookahead" in str(e) else "other error"
    return "warned" if any("W0907" in str(w.message) for w in seen) else "accepted"


def moments(out: Path) -> None:
    p = made_up(60, 10)
    bars = wide(p) | {
        "volume": pd.DataFrame(p.fields["volume"], pd.DatetimeIndex(p.dates), p.symbols)
    }
    rows = []
    for side in ("entry", "exit"):
        for data in DATA:
            for m in MOMENTS:
                rule = f"{'entry long' if side == 'entry' else 'exit'} when {data} > 50 execute_at price({m})"
                other = DOWN if side == "entry" else f"entry long when close > 0 {NEXT}"
                rows.append(
                    (side, data, m, "honest" if honest(data, m) else "cheating",
                     nick_says(f"{rule}\n{other}"), weir_says(weir_moment(data, m, side), bars))
                )  # fmt: skip
    save(rows, ("side", "data", "trades_at", "truth", "nick", "weir"), out / "test8_moments.csv")
    for i, tool in ((4, "NICK"), (5, "weir")):
        print(tool, dict(sorted(Counter((r[3], r[i]) for r in rows).items())))


# B. Random rules, as nested tuples

RULES = 5000
STATS = ["mean", "std", "min", "max"]


def number(rng: np.random.Generator, depth: int) -> tuple:
    kind = rng.choice(["field", "shift", "math", "roll", "center", "run", "whole", "bfill", "if"],
                      p=[0.2, 0.2, 0.2, 0.15, 0.05, 0.08, 0.04, 0.03, 0.05])  # fmt: skip
    if depth == 0 or kind == "field":
        return ("field", str(rng.choice(["open", "high", "low", "close", "volume"])))
    sub = number(rng, depth - 1)
    if kind == "shift":
        return ("shift", sub, int(rng.choice([-2, -1, 1, 2, 3], p=[0.1, 0.2, 0.3, 0.2, 0.2])))
    if kind == "math":
        return ("math", str(rng.choice(["+", "-", "*", "/"])), sub, number(rng, depth - 1))
    if kind == "roll":
        return ("roll", str(rng.choice(STATS)), sub, int(rng.integers(2, 7)))
    if kind == "center":
        return ("center", str(rng.choice(STATS)), sub, int(rng.choice([3, 5])))
    if kind == "run":
        return ("run", str(rng.choice(["mean", "min", "max"])), sub)
    if kind == "whole":
        return ("whole", str(rng.choice(["mean", "std"])), sub)
    if kind == "bfill":
        return ("bfill", sub)
    return ("if", yes_no(rng, depth - 1), sub, number(rng, depth - 1))


def yes_no(rng: np.random.Generator, depth: int) -> tuple:
    kind = rng.choice(["cmp", "and", "or", "not"], p=[0.7, 0.12, 0.12, 0.06])
    if depth <= 1 or kind == "cmp":
        d = max(depth - 1, 0)
        return ("cmp", str(rng.choice([">", "<"])), number(rng, d), number(rng, d))
    if kind == "not":
        return ("not", yes_no(rng, depth - 1))
    return (str(kind), yes_no(rng, depth - 1), yes_no(rng, depth - 1))


NICK_ROLL = {"mean": "sma", "std": "rolling_std", "min": "rolling_min", "max": "rolling_max"}
NICK_RUN = {"mean": "expanding_mean", "min": "cummin", "max": "cummax"}


def to_nick(e: tuple) -> str:
    match e:
        case ("field", f):
            return f
        case ("shift", x, k):
            return f"({to_nick(x)})[{k}]"
        case ("math" | "cmp", op, a, b):
            return f"({to_nick(a)} {op} {to_nick(b)})"
        case ("roll", s, x, n):
            return f"{NICK_ROLL[s]}({to_nick(x)}, {n})"
        case ("center", s, x, n):
            return f"{NICK_ROLL[s]}({to_nick(x)}, {n}, center = true)"
        case ("run", s, x):
            return f"{NICK_RUN[s]}({to_nick(x)})"
        case ("whole", s, x):
            return f"{s}({to_nick(x)})"
        case ("bfill", x):
            return f"bfill({to_nick(x)})"
        case ("if", c, a, b):
            return f"if({to_nick(c)}, {to_nick(a)}, {to_nick(b)})"
        case ("not", x):
            return f"(not {to_nick(x)})"
        case (op, a, b):
            return f"({to_nick(a)} {op} {to_nick(b)})"
    raise ValueError(e)


def to_weir(e: tuple) -> str:
    match e:
        case ("field", f):
            return f
        case ("shift", x, k):
            return f"lag({to_weir(x)}, {k})"
        case ("math" | "cmp", op, a, b):
            return f"({to_weir(a)} {op} {to_weir(b)})"
        case ("roll", s, x, n):
            return f"rolling_{s}({to_weir(x)}, {n})"
        case ("center", s, x, n):
            return f"{to_weir(x)}.rolling({n}, center=True).{s}()"
        case ("run", s, x):
            return f"{'expanding_mean' if s == 'mean' else 'cum' + s}({to_weir(x)})"
        case ("whole", s, x):
            return f"{to_weir(x)}.{s}()"
        case ("bfill", x):
            return f"bfill({to_weir(x)})"
        case ("if", c, a, b):
            return f"where({to_weir(c)}, {to_weir(a)}, {to_weir(b)})"
        case ("not", x):
            return f"(~{to_weir(x)})"
        case (op, a, b):
            return f"({to_weir(a)} {'&' if op == 'and' else '|'} {to_weir(b)})"
    raise ValueError(e)


def compute(e: tuple, d: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """The rule in pandas, with neither tool."""
    match e:
        case ("field", f):
            return d[f]
        case ("shift", x, k):
            return compute(x, d).shift(k)
        case ("math" | "cmp", op, a, b):
            x, y = compute(a, d), compute(b, d)
            return {"+": x.add, "-": x.sub, "*": x.mul, "/": x.div, ">": x.gt, "<": x.lt}[op](y)
        case ("roll", s, x, n):
            return getattr(compute(x, d).rolling(n), s)()
        case ("center", s, x, n):
            return getattr(compute(x, d).rolling(n, center=True), s)()
        case ("run", s, x):
            return getattr(compute(x, d).expanding(), s)()
        case ("whole", s, x):
            v = compute(x, d)
            return v * 0 + getattr(v, s)()
        case ("bfill", x):
            return compute(x, d).bfill()
        case ("if", c, a, b):
            return compute(a, d).where(compute(c, d), compute(b, d))
        case ("not", x):
            return ~compute(x, d)
        case ("and", a, b):
            return compute(a, d) & compute(b, d)
        case ("or", a, b):
            return compute(a, d) | compute(b, d)
    raise ValueError(e)


def market(rng: np.random.Generator, days: int = 40, stocks: int = 12) -> dict[str, np.ndarray]:
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.03, (days, stocks)), axis=0))
    o = c * np.exp(rng.normal(0, 0.02, c.shape))
    fields = {
        "open": o,
        "high": np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.02, c.shape))),
        "low": np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.02, c.shape))),
        "close": c,
        "volume": 100 * np.exp(rng.normal(0, 0.5, c.shape)),
    }
    missing = rng.random(c.shape) < 0.05
    return {k: np.where(missing, np.nan, v) for k, v in fields.items()}


def compared(e: tuple) -> list[tuple]:
    """The two sides of every comparison the rule is made of."""
    if e[0] == "cmp":
        return [e[2], e[3]]
    return [x for part in e[1:] for x in compared(part)]


def leaks(e: tuple, rng: np.random.Generator, tries: int = 12) -> bool:
    d = market(rng)
    sides = compared(e)
    frames = {k: pd.DataFrame(v) for k, v in d.items()}
    base = [compute(x, frames).to_numpy() for x in sides]
    for i in range(tries):
        t = int(rng.integers(3, 38)) if i else 38
        new = market(rng)
        mixed = {k: pd.DataFrame(np.vstack([v[: t + 1], new[k][t + 1 :]])) for k, v in d.items()}
        # only the past is the same now, so any change up to day t is a leak
        for x, old in zip(sides, base, strict=True):
            if not np.array_equal(
                old[: t + 1], compute(x, mixed).to_numpy()[: t + 1], equal_nan=True
            ):
                return True
    return False


def weir_checks(rule: str) -> str:
    args = ", ".join(f"{f}: Ratio" for f in ("open", "high", "low", "close", "volume"))
    try:
        weir_run(f"@signal\ndef s({args}) -> Bool:\n    return {rule}\n")
    except weir.WeirError as e:
        return "refused" if "lookahead" in str(e) else "other error"
    return "accepted"


def batch(part: int) -> list[tuple]:
    rng = np.random.default_rng([2028, part])
    rows = []
    for _ in range(RULES // 4):
        e = yes_no(rng, 4)
        n = nick_says(f"entry long when {to_nick(e)} {NEXT}\n{DOWN}")
        rows.append(
            ("leak" if leaks(e, rng) else "no leak found", n, weir_checks(to_weir(e)), to_nick(e))
        )
    return rows


def random(out: Path) -> None:
    with ProcessPoolExecutor(4) as pool:
        rows = [r for part in pool.map(batch, range(4)) for r in part]
    save(rows, ("truth", "nick", "weir", "rule"), out / "test8_random.csv")
    print(len(rows), "rules,", len({r[3] for r in rows}), "different")
    for i, tool in ((1, "NICK"), (2, "weir")):
        print(tool, dict(sorted(Counter((r[0], r[i]) for r in rows).items())))
    for r in sorted((r for r in rows if r[1] != r[2]), key=lambda r: len(r[3]))[:12]:
        print(*r, sep=" | ")


# C. The same trades


def held_rule(entry: str, out: str) -> str:
    """Days held and price paid, followed by hand: weir's rules don't see the position."""
    return (
        f"    entry = {entry}\n"
        "    before = fillna(where(lag(entry, 1), 1.0, 0.0), 0.0) > 0\n"
        "    def step(held, paid, sold):\n"
        "        fresh = (held < 0) & before & ~(sold > 0)\n"
        "        days = where(fresh, 0.0, where(held >= 0, held + 1.0, -1.0))\n"
        "        price = where(fresh, open, paid)\n"
        f"        out = (days >= 0) & ({out})\n"
        "        return where(out, -1.0, days), price, where(out, 1.0, 0.0)\n"
        "    held, paid, sold = scan((-1.0, 0.0, 0.0), step, unit=(Ratio, Price, Ratio))\n"
        "    return Orders(entry=where(entry & ~(sold > 0), 1.0, 0.0), exit=sold > 0)\n"
    )


def plain(entry: str, leave: str, setup: str = "", side: str = "1.0") -> str:
    return f"{setup}    return Orders(entry=where({entry}, {side}, 0.0), exit={leave})\n"


PAIRS = {
    "sma_cross": (
        (f"signal a = sma(close, 10)\nsignal b = sma(close, 30)\n"
        f"entry long when crosses_above(a, b) {NEXT}\nexit when crosses_below(a, b) {NEXT}"),
        plain("crossover(a, b)", "crossunder(a, b)",
              "    a, b = rolling_mean(close, 10), rolling_mean(close, 30)\n"),
    ),
    "zscore": (
        f"signal z = rolling_zscore(close, 20)\nentry long when z < -1.5 {NEXT}\nexit when z > 0 {NEXT}",
        plain("z < -1.5", "z > 0", "    z = zscore(close, 20)\n"),
    ),
    "top_momentum": (
        f"signal r = returns(close, 60)\nentry long when top(r, 3) {NEXT}\nexit when not top(r, 5) {NEXT}",
        plain("cs_top(r, 3)", "~cs_top(r, 5)", "    r = close / lag(close, 60) - 1\n"),
    ),
    "rsi": (
        (f"signal r = relative_strength_index(close, 14)\nentry long when r < 35 {NEXT}\n"
        f"exit when r > 60 {NEXT}"),
        plain("r < 35", "r > 60", "    r = ta.rsi(close, 14)\n"),
    ),
    "breakout_10_days": (
        f"entry long when close > rolling_max(high[1], 20) {NEXT}\nexit when bars_held >= 10 {NEXT}",
        held_rule("close > rolling_max(lag(high, 1), 20)", "days >= 10"),
    ),
    "stop_loss": (
        (f"entry long when crosses_above(close, sma(close, 10)) {NEXT}\n"
        "rule_when_holding (entry_price, bars_held, pnl) {\n"
        f"exit long when close < 0.95 * entry_price {NEXT}\nexit long when pnl > 0.1 {NEXT}\n"
        f"exit long when bars_held >= 40 {NEXT}\n}}"),
        held_rule(
            "crossover(close, rolling_mean(close, 10))",
            "(close < 0.95 * price) | (close > 1.1 * price) | (days >= 40)",
        ),
    ),
    "short_the_high": (
        f"entry short when close > 1.06 * sma(close, 20) {NEXT}\nexit short when close < sma(close, 20) {NEXT}",
        plain("close > 1.06 * a", "close < a", "    a = rolling_mean(close, 20)\n", "-1.0"),
    ),
    "calm_stocks": (
        f"entry long when close > sma(close, 30) {NEXT}\nexit when close < sma(close, 30) {NEXT}",
        plain("close > a", "close < a", "    a = rolling_mean(close, 30)\n"),
    ),
}  # fmt: skip


def weir_strategy(body: str, stocks: int) -> str:
    return (
        f"@strategy(size=percent_of_equity(95), costs=Costs(commission_pct=0.1), capital={stocks * 100_000}, "
        f"sleeves={stocks})\n"
        f"def s(open: Price, high: Price, low: Price, close: Price) -> Orders:\n{body}"
    )


def trades(out: Path) -> None:
    p = made_up(750, 10)
    bars, rows = wide(p), []
    for name, (n, w) in PAIRS.items():
        ours = Backtest(parse_one(nick_text(n)), p, capital=1e9).run().trades
        a = {
            (t.symbol, t.entry_date): (t.side, t.entry_price, t.exit_date, t.exit_price)
            for t in ours
        }
        res = weir_run(weir_strategy(w, 10), bars=bars)["s"].backtest(bars)
        b = {}
        for t in res.trades.itertuples():
            b[t.instrument, t.entry_time.date()] = t
        shut = {k: v for k, v in a.items() if v[2] is not None}
        diff = []
        for k, v in shut.items():
            t = b.get(k)
            if t is None or t.exit_time.date() != v[2] or abs(t.entry_price - v[1]) > 1e-9 \
                    or abs(t.exit_price - v[3]) > 1e-9:  # fmt: skip
                diff.append((k, v, t))
        extra = [k for k in b if k not in a]
        rows.append((name, len(shut), len(b), len(diff), len(extra)))
        print(*rows[-1], sep=" | ")
        if diff or extra:
            print("   ", diff[:2], extra[:3], res.trades.columns.tolist())
    save(
        rows,
        ("strategy", "nick_trades", "weir_trades", "different", "only_in_weir"),
        out / "test8_trades.csv",
    )


# D. Speed


def timed(run, times: int = 7) -> float:
    run()
    took = []
    for _ in range(times):
        t = perf_counter()
        run()
        took.append(perf_counter() - t)
    return median(took)


def chain(n: int) -> tuple[str, str]:
    a = ["signal s0 = close"] + [
        f"signal s{i} = sma(s{i - 1}, 3) + s{i // 2}[1]" for i in range(1, n)
    ]
    b = ["    s0 = close"]
    b += [f"    s{i} = rolling_mean(s{i - 1}, 3) + lag(s{i // 2}, 1)" for i in range(1, n)]
    a.append(f"entry long when s{n - 1} > close {NEXT}\n{DOWN}")
    b.append(
        f"    return Orders(entry=where(s{n - 1} > close, 1.0, 0.0), exit=close < lag(close, 1))\n"
    )
    return nick_text("\n".join(a)), weir_strategy("\n".join(b), 10)


def speed(out: Path) -> None:
    rows = []
    space = weir_run("")
    for n in (10, 100, 1000):
        a, b = chain(n)
        assert check(parse_one(a)).ok
        code = compile(b, "strategy", "exec")
        ours = timed(lambda a=a: check(parse_one(a)))
        theirs = timed(lambda c=code: exec(c, dict(space)), 7 if n < 1000 else 3)  # noqa: S102
        rows.append(("check", f"{n} signals", "", ours, theirs))
        print(*rows[-1], sep=" | ", flush=True)
    n, w = PAIRS["sma_cross"]
    for years in (1, 5, 15):
        for stocks in (10, 50, 200, 500):
            p = made_up(years * 250, stocks)
            bars = wide(p)
            strategy = parse_one(nick_text(n, stocks))
            s = weir_run(weir_strategy(w, stocks))["s"]

            def theirs_run(s=s, bars=bars):
                r = s.backtest(bars)
                return r.trades, r.equity

            ours = timed(lambda s=strategy, p=p: Backtest(s, p, capital=1e9).run())
            rows.append(("backtest", f"{stocks} stocks", f"{years} years", ours, timed(theirs_run)))
            print(*rows[-1], sep=" | ", flush=True)
    rows = [(*r[:3], f"{r[3]:.4f}", f"{r[4]:.4f}") for r in rows]
    save(rows, ("what", "size", "period", "nick_seconds", "weir_seconds"), out / "test8_speed.csv")


def eight(out: Path) -> None:
    """Not in the plan: every strategy of part C, on 200 stocks over 15 years."""
    p, rows = made_up(3750, 200), []
    bars = wide(p)
    for name, (n, w) in PAIRS.items():
        ours, theirs = parse_one(nick_text(n, 200)), weir_run(weir_strategy(w, 200))["s"]
        a = timed(lambda s=ours: Backtest(s, p, capital=1e9).run(), 5)
        b = timed(lambda s=theirs: s.backtest(bars), 5)
        rows.append((name, f"{a:.4f}", f"{b:.4f}"))
        print(*rows[-1], sep=" | ", flush=True)
    save(rows, ("strategy", "nick_seconds", "weir_seconds"), out / "test8_eight.csv")


PARTS = {"moments": moments, "random": random, "trades": trades, "speed": speed, "eight": eight}

if __name__ == "__main__":
    PARTS[sys.argv[1]](Path(sys.argv[2]))
