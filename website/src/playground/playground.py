"""Runs a strategy for the playground page. Only needs numpy and lark, so it works in a browser."""

import json
import math
from datetime import date
from pathlib import Path

import numpy as np

from nick import ast as A
from nick.checker import check_program
from nick.diagnostics import Diagnostic
from nick.engine import Backtest, Result
from nick.evaluator import EvalError
from nick.panel import Action, Panel
from nick.parser import ParseError, parse

FILE = "strategy.nick"
CAPITAL = 1_000_000.0
FIELDS = ("open", "high", "low", "close", "volume")
PERIODS = {
    "2023": (None, date(2023, 12, 31)),
    "2024": (date(2024, 1, 1), None),
    "both": (None, None),
}


def save_panel(p: Panel, path: Path) -> None:
    assert not p.filings and not p.endings
    np.savez_compressed(
        path,
        dates=np.array([d.isoformat() for d in p.dates]),
        symbols=np.array(p.symbols),
        member=p.member,
        actions=np.array([(a.symbol, a.ex_bar, a.ratio, a.split) for a in p.actions]),
        **{f: p.fields[f] for f in FIELDS},
    )


def load_panel(path: Path) -> Panel:
    with np.load(path) as z:
        fields = {f: z[f] for f in FIELDS}
        fields["vwap"] = (fields["high"] + fields["low"] + fields["close"]) / 3
        return Panel(
            [date.fromisoformat(d) for d in z["dates"].tolist()],
            z["symbols"].tolist(),
            fields,
            z["member"],
            actions=[Action(int(s), int(b), r, k) for s, b, r, k in z["actions"].tolist()],
        )


def _checked(src: str):
    try:
        r = check_program(parse(src))
    except ParseError as e:
        return None, [e.diagnostic]
    return r, r.all_diagnostics


def _problem(d: Diagnostic, src: str) -> dict[str, object]:
    return {
        "code": d.code.name,
        "severity": d.severity.value,
        "message": d.message,
        "help": d.help,
        "line": d.span.line,
        "col": d.span.col,
        "end_line": d.span.end_line,
        "end_col": d.span.end_col,
        "text": d.render(src, FILE),
    }


def check(src: str) -> str:
    return json.dumps([_problem(d, src) for d in _checked(src)[1]])


def _number(x: float) -> float | None:
    return float(x) if math.isfinite(x) else None


def holding(p: Panel, first: int, last: int) -> list[float]:
    """Splits the money equally over the index on the first day, and never trades again."""
    ratio = np.ones((p.T, p.S))
    for a in p.actions:
        ratio[a.ex_bar, a.symbol] *= a.ratio
    worth = (p.fields["close"] * np.cumprod(ratio, axis=0))[first : last + 1, p.member[first]]
    return (worth / worth[0]).mean(axis=1).tolist()


def _backtest(s: A.Strategy, panel: Panel, period: str) -> dict[str, object]:
    if s.of_type(A.Universe)[0].files:
        return {
            "problem": "Your own CSV files don’t work on this page yet. "
            "Use `universe nifty { NIFTY50_PIT }` here, or install NICK to use your files."
        }
    start, end = PERIODS[period]
    try:
        out = Backtest(s, panel, capital=CAPITAL, start=start, end=end).run()
    except EvalError as e:
        return {"problem": str(e)}
    if out.conflicts:
        c = out.conflicts[0]
        return {
            "problem": f"Your entry and exit rules both fired on the same day, {len(out.conflicts)} "
            f"times. The first was {c.symbol} on {c.day}. Add `on_conflict_exit` or "
            "`on_conflict_entry` to the end of the entry line to say which one wins."
        }
    return _results(out, panel)


def _results(out: Result, panel: Panel) -> dict[str, object]:
    first = panel.dates.index(out.dates[0])
    return {
        "metrics": {k: _number(v) for k, v in out.metrics().items()},
        "final": float(out.equity[-1]),
        "dates": [d.isoformat() for d in out.dates],
        "equity": [float(e / CAPITAL) for e in out.equity],
        "hold": holding(panel, first, first + len(out.dates) - 1),
        "notes": out.notes,
        "trades": [
            {
                "symbol": t.symbol,
                "side": t.side,
                "bought": t.entry_date.isoformat(),
                "sold": t.exit_date.isoformat() if t.exit_date else None,
                "return": None if t.pnl is None else _number(t.pnl),
            }
            for t in out.trades
        ],
    }


def run(src: str, panel: Panel, period: str) -> str:
    r, found = _checked(src)
    ok = r is not None and r.ok
    strategies = []
    if ok:
        for res in r.results:
            strategies.append(
                {"name": res.strategy.name, "assumptions": res.assumptions}
                | _backtest(res.strategy, panel, period)
            )
    return json.dumps(
        {"ok": ok, "problems": [_problem(d, src) for d in found], "strategies": strategies}
    )
