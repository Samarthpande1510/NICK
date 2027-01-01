"""Works out the numbers shown on the functions pages, with NICK itself.

python website/generate.py
"""

import json
import math
import sys
import warnings
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from nick import ast as A
from nick.checker import check
from nick.evaluator import Evaluator
from nick.panel import Panel
from nick.parser import parse_one

warnings.filterwarnings("ignore", category=RuntimeWarning)

OUT = Path(__file__).parent / "src" / "data"
MISSING = math.nan
CLOSE = [100, 102, 101, 104, 108, 106]

# name: (what is given, formulas to work out)
OVER_TIME = {
    "sma": ({"close": CLOSE}, ["sma(close, 3)"]),
    "ema": ({"close": CLOSE}, ["ema(close, 3)"]),
    "wma": ({"close": CLOSE}, ["wma(close, 3)"]),
    "averages": (
        {"close": [100, 100, 100, 100, 130, 130, 130, 130]},
        ["sma(close, 4)", "wma(close, 4)", "ema(close, 4)"],
    ),
    "rolling_sum": ({"volume": [200, 300, 100, 500, 400, 100]}, ["rolling_sum(volume, 3)"]),
    "rolling_max": ({"close": CLOSE}, ["rolling_max(close, 3)", "rolling_max(close[1], 3)"]),
    "rolling_min": ({"close": CLOSE}, ["rolling_min(close, 3)"]),
    "rolling_std": (
        {"close": [100, 101, 100, 101, 110, 95]},
        ["rolling_std(close, 3)"],
    ),
    "rolling_zscore": ({"close": [100, 102, 101, 103, 90, 101]}, ["rolling_zscore(close, 4)"]),
    "rolling_rank": ({"close": [100, 102, 101, 104, 99, 103]}, ["rolling_rank(close, 4)"]),
    "returns": (
        {"close": [100, 102, 101, 104, 110, 99]},
        ["returns(close, 1)", "returns(close, 3)"],
    ),
    "log_returns": ({"close": [100, 102, 101, 104, 110, 99]}, ["log_returns(close, 1)"]),
    "momentum": ({"close": [100, 102, 101, 104, 110, 99]}, ["momentum(close, 3)"]),
    "relative_strength_index": (
        {"close": [100, 102, 104, 103, 106, 101, 98]},
        ["relative_strength_index(close, 3)"],
    ),
    "crosses_above": (
        {"close": [98, 99, 101, 103, 99, 102]},
        ["crosses_above(close, 100)", "crosses_below(close, 100)", "close > 100"],
    ),
    "climbing": (
        {"close": [100, 101, 102, 103, 101, 100]},
        ["climbing(close, 2)", "dropping(close, 2)"],
    ),
    "bars_since": (
        {"close": [98, 101, 99, 98, 103, 97]},
        ["close > 100", "bars_since(close > 100)"],
    ),
    "cumsum": ({"volume": [200, 300, 100, 500]}, ["cumsum(volume)"]),
    "cummax": ({"close": CLOSE}, ["cummax(close)", "cummin(close)"]),
    "expanding_mean": ({"close": CLOSE}, ["expanding_mean(close)", "expanding_std(close)"]),
    "expanding_zscore": ({"close": CLOSE}, ["expanding_zscore(close)"]),
    "slope": (
        {"close": [2, 4, 6, 9, 12, 15], "open": [1, 2, 3, 4, 5, 6]},
        ["rolling_slope(close, open, 3)", "expanding_slope(close, open)"],
    ),
    "lag": ({"close": CLOSE}, ["close[1]", "close[2]"]),
    "ffill": (
        {"close": [100, MISSING, MISSING, 104, 105]},
        ["ffill(close)", "if_missing(close, 0)"],
    ),
    "magnitude": (
        {"close": [100, 102, 99, 104]},
        ["momentum(close, 1)", "magnitude(momentum(close, 1))", "sign(momentum(close, 1))"],
    ),
    "min": (
        {"open": [100, 103, 101], "close": [102, 101, 104]},
        ["min(open, close)", "max(open, close)"],
    ),
    "clip": ({"close": [90, 100, 120, 105]}, ["clip(close, 95, 110)", "between(close, 95, 110)"]),
    "middle": (
        {"close": [98, 101, 107, 102]},
        ["middle(close, 100, 105)"],
    ),
    "log": ({"close": [1, 4, 9, 100]}, ["sqrt(close)", "log(close)"]),
    "exp": ({"close": [0, 1, 2, 3]}, ["exp(close)"]),
    "if": ({"close": [98, 99, 101, 103]}, ["if(close > 100, 1, 0)"]),
    "future": ({"close": [100, 102, 101, 104]}, ["future(close, 1)"]),
    "zscore": ({"close": CLOSE}, ["mean(close)", "sma(close, 3)"]),
}

ACROSS_STOCKS = {
    "rank": ([40, 90, 10, 70, 20], ["rank(close)"]),
    "cs_zscore": ([40, 90, 10, 70, 20], ["cs_zscore(close)", "cs_demean(close)"]),
    "top": ([40, 90, 10, 70, 20], ["top(close, 2)", "bottom(close, 2)"]),
}

# MINE moves twice as much as BANK for five days, then four times as much
MINE, BANK = [20, 22, 24, 26, 28, 32, 36, 40], [10, 11, 12, 13, 14, 15, 16, 17]
TOGETHER = [
    ("slope", 'slope(close, close of "BANK")'),
    ("expanding_slope", 'expanding_slope(close, close of "BANK")'),
    ("rolling_slope, 3 days", 'rolling_slope(close, close of "BANK", 3)'),
]
ATR = {
    "high": [101, 103, 106, 112, 109],
    "low": [99, 100, 101, 107, 102],
    "close": [100, 102, 105, 110, 103],
}
JUMPY = [100, 102, 101, 104, 110, 99]
DAILY = "returns(close, 1) * 100"
FALL = [100, 99, 98, 97, 96, 95, 99, 104]

WEEK = [100, 102, 109, 104, 108, 106, 107, 103, 111, 105]

VALUES = {
    "yesterday": "close[1]",
    "open": "open",
    "close": "close",
    "results": "eps",
}
TRADES = ["open", "close", "next_open", "next_close"]


def strategy(body: str) -> A.Strategy:
    return parse_one("universe u { NIFTY50_PIT }\nstrategy s on u {\n" + body + "\n}\n")


def panel(dates: list[date], given: dict[str, list[list[float]]]) -> Panel:
    n, stocks = len(dates), len(next(iter(given.values()))[0])
    fields = {
        f: np.array(given.get(f, [[MISSING] * stocks] * n), dtype=float)
        for f in ("open", "high", "low", "close", "volume", "vwap")
    }
    return Panel(dates, [f"S{i}" for i in range(stocks)], fields, np.ones((n, stocks), dtype=bool))


def is_yes_no(formula: str) -> bool:
    s = strategy(f"entry long when {formula} execute_at price(next_open)")
    return not any("must be a bool" in d.message for d in check(s).diagnostics)


def show(v: float, yes_no: bool = False) -> str:
    if math.isnan(v):
        return "–"
    if yes_no:
        return "true" if v > 0.5 else "false"
    return f"{round(v, 3) + 0.0:.3f}".rstrip("0").rstrip(".")


def work_out(formula: str, p: Panel) -> list[list[str]]:
    s = strategy(f"signal answer = {formula}")
    ev = Evaluator(s, p)
    yes_no = is_yes_no(formula)
    e = s.of_type(A.Signal)[0].expr
    return [[show(v, yes_no) for v in ev.value(e, t)] for t in range(p.T)]


def table(columns: list[str], rows: list[tuple[str, list[str], bool]]) -> dict[str, object]:
    return {
        "columns": columns,
        "rows": [{"name": n, "values": v, "result": r} for n, v, r in rows],
    }


def some_days(rows, days):
    rows = [(name, [values[d - 1] for d in days], result) for name, values, result in rows]
    return table([f"Day {d}" for d in days], rows)


def examples() -> dict[str, object]:
    out: dict[str, object] = {}
    monday = date(2024, 1, 1)
    for name, (given, formulas) in OVER_TIME.items():
        n = len(next(iter(given.values())))
        days = [monday + timedelta(days=i) for i in range(n)]
        p = panel(days, {k: [[x] for x in v] for k, v in given.items()})
        rows = [(k, [show(x) for x in v], False) for k, v in given.items()]
        rows += [(f, [r[0] for r in work_out(f, p)], True) for f in formulas]
        out[name] = table([f"Day {i + 1}" for i in range(n)], rows)
    for name, (close, formulas) in ACROSS_STOCKS.items():
        p = panel([monday], {"close": [close]})
        rows = [("close", [show(x) for x in close], False)]
        rows += [(f, work_out(f, p)[0], True) for f in formulas]
        out[name] = table([f"Stock {c}" for c in "ABCDE"[: len(close)]], rows)
    days = [monday + timedelta(days=i) for i in range(len(MINE))]
    p = panel(days, {"close": [list(x) for x in zip(MINE, BANK, strict=True)]})
    p.symbols = ["MINE", "BANK"]
    rows = [("MINE", [show(x) for x in MINE], False), ("BANK", [show(x) for x in BANK], False)]
    rows += [(name, [r[0] for r in work_out(f, p)], True) for name, f in TOGETHER]
    out["two_stocks"] = some_days(rows, [2, 5, 6, 7, 8])
    p = panel(days, {"close": [[x] for x in FALL]})
    rows = [("close", [show(x) for x in FALL], False)]
    rows += [
        (f, [r[0] for r in work_out(f, p)], True)
        for f in ("two_sided_ema(close, 5)", "ema(close, 5)")
    ]
    out["two_sided_ema"] = some_days(rows, [5, 6, 7, 8])
    p = panel(days[:5], {k: [[x] for x in v] for k, v in ATR.items()})
    rows = [(k, [show(x) for x in v], False) for k, v in ATR.items()]
    rows += [
        (name, [r[0] for r in work_out(f"average_true_range(high, low, close, {n})", p)], True)
        for name, n in (("true range", 1), ("ATR, n = 3", 3))
    ]
    out["average_true_range"] = some_days(rows, [1, 2, 3, 4, 5])
    p = panel(days[:6], {"close": [[x] for x in JUMPY]})
    rows = [("close", [show(x) for x in JUMPY], False)]
    rows += [
        (name, [r[0] for r in work_out(f, p)], True)
        for name, f in (
            ("daily change, %", DAILY),
            ("volatility", f"rolling_std({DAILY}, 3)"),
            ("variance", f"rolling_std({DAILY}, 3) ** 2"),
        )
    ]
    out["volatility"] = some_days(rows, [1, 2, 3, 4, 5, 6])
    days = [monday + timedelta(days=d) for d in (0, 1, 2, 3, 4, 7, 8, 9, 10, 11)]
    p = panel(days, {"close": [[x] for x in WEEK]})
    formulas = ['resample(close, "W", "last")', 'resample(close, "W", "max")']
    rows = [("close", [show(x) for x in WEEK], False)]
    rows += [(f, [r[0] for r in work_out(f, p)], True) for f in formulas]
    out["resample"] = table([f"{d:%a}" for d in days], rows)
    return out


def timing() -> dict[str, dict[str, bool]]:
    """Which value may be used for which trade, asked from the checker."""
    out: dict[str, dict[str, bool]] = {}
    for name, value in VALUES.items():
        out[name] = {}
        for when in TRADES:
            s = strategy(
                "data eps = fundamentals.eps known_at(report_date)\n"
                f"entry long when {value} > 100 execute_at price({when})"
            )
            out[name][when] = not any(d.is_lookahead for d in check(s).diagnostics)
    return out


def outputs() -> dict[Path, str]:
    return {
        OUT / "examples.json": json.dumps(examples(), indent=1, ensure_ascii=False) + "\n",
        OUT / "timing.json": json.dumps(timing(), indent=1) + "\n",
    }


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for path, text in outputs().items():
        path.write_text(text, encoding="utf-8")
        print("wrote", path.name)
    here = Path(__file__).parent / "src" / "playground"
    sys.path.insert(0, str(here))
    from playground import save_panel

    from nick.data.nifty import SAMPLE, load, to_panel

    save_panel(to_panel(load(SAMPLE)), here / "sample.npz")
    print("wrote sample.npz")
