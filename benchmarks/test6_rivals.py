"""Test 6: sigc and weir on the same mistakes.

python benchmarks/test6_rivals.py weir OUT             needs weir
python benchmarks/test6_rivals.py sigc OUT             needs pysigc, sigc's own Python bindings
python benchmarks/test6_rivals.py nick OUT             needs NICK

OUT is the folder for the results. The first two run other people's code, so run them walled off.
"""

from __future__ import annotations

import argparse
import csv
import math
import re
import sys
import tempfile
import warnings
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "outside")]

import numpy as np
import pandas as pd
from cases import CANT_BE_WRITTEN, CASES, NOT_VISIBLE, Market, eps, random_market
from rivals import NICK, OUTSIDE, SIGC, SIGC_MORE, WEIR, WEIR_MORE, WEIR_UNSAID, Try

DAY = 200
LOOKAHEAD = re.compile(
    r"look-?ahead|\bfuture\b|survivor|became known|known only once", re.IGNORECASE
)


# --- weir ---------------------------------------------------------------------------------------


def weir_names(d: Market) -> dict:
    f = d.filings.rename(columns={"symbol": "instrument", "period_end": "period"})
    f = f.assign(period=f["period"].dt.date, known_at=f["report_date"].dt.date)
    return {
        "bars": {k: getattr(d, k) for k in ("open", "high", "low", "close")},
        "adj": d.adj_close,
        "member": d.member.astype(float),
        "today": [s for s in d.close if d.member[s].iloc[-1]],
        "by_quarter": f[["instrument", "period", "eps"]],
        "by_report": f[["instrument", "period", "known_at", "eps"]],
        "restated": f[["instrument", "period", "known_at"]].assign(eps=f["eps_latest"]),
        "misdated": f[["instrument", "period", "eps"]].assign(known_at=f["period"]),
        "macro": f.loc[f["instrument"] == "S0", ["period", "known_at"]].assign(value=f["eps"]),
        "deals": f[["instrument"]].assign(trade_date=f["period"], size=f["eps"]),
        "disclosed": f[["instrument", "known_at"]].assign(size=f["eps"]),
    }


def in_weir(source: str, d: Market) -> tuple[str, str, np.ndarray]:
    """accepted, warned or refused, what it said, and the account's value on every day."""
    names: dict = {}
    exec("from weir import *", names)  # noqa: S102
    names.update(weir_names(d))
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always")
        try:
            exec(compile(source, "strategy", "exec"), names)  # noqa: S102
        except Exception as e:  # noqa: BLE001
            return "refused", one_line(str(e) or type(e).__name__), np.array([])
    said = one_line(" / ".join(str(w.message) for w in seen))
    result = np.asarray(getattr(names["result"], "equity", []), float)
    return "warned" if said else "accepted", said, result


def one_line(text: str) -> str:
    text = re.sub(r"\n *= help.*?(?=\n\n|\Z)", "", text, flags=re.DOTALL)
    lines = [x.strip() for x in text.splitlines()]
    lines = [x for x in lines if x and not re.match(r"-->|\||\d+ *\||weir: ", x)]
    return " ".join(lines)[:300]


# --- sigc ---------------------------------------------------------------------------------------


def sigc_files(d: Market) -> dict[str, pd.DataFrame]:
    today = [s for s in d.close if d.member[s].iloc[-1]]
    return {
        **{k: getattr(d, k) for k in ("open", "high", "low", "close")},
        "adj": d.adj_close,
        "close_today": d.close[today],
        "member": d.member.reindex(d.close.index).astype(float),
        "eps_by_quarter": eps(d, "period_end", "eps"),
        "eps_by_report": eps(d, "report_date", "eps"),
        "eps_restated": eps(d, "report_date", "eps_latest"),
    }


def in_sigc(source: str, d: Market) -> tuple[str, str, np.ndarray]:
    import pysigc

    with tempfile.TemporaryDirectory() as tmp:
        for name, frame in sigc_files(d).items():
            if f"{{data}}/{name}.csv" in source:
                frame.to_csv(f"{tmp}/{name}.csv", index_label="date", date_format="%Y-%m-%d")
        try:
            r = pysigc.backtest(source.replace("{data}", tmp))
        except RuntimeError as e:
            return "refused", one_line(str(e)), np.array([])
        return "accepted", "", np.array(r.returns_series)


# --- NICK ---------------------------------------------------------------------------------------


def in_nick(source: str, d: Market) -> tuple[str, str, np.ndarray]:
    from nick.checker import check
    from nick.diagnostics import LOOKAHEAD_CODES
    from nick.parser import parse_one

    try:
        errors = check(parse_one(source)).errors
    except Exception as e:  # noqa: BLE001
        return "refused", one_line(str(e)), np.array([])
    if not errors:
        return "accepted", "", np.array([])
    said = "; ".join(sorted({f"{e.code.name} {e.message}" for e in errors}))
    timing = any(e.code in LOOKAHEAD_CODES for e in errors)
    return "refused", ("look-ahead: " if timing else "") + said, np.array([])


# --- evidence -----------------------------------------------------------------------------------


def later(d: Market, what: str) -> tuple[Market, int]:
    """The same market with something changed that nobody could know yet, and the last return
    that comes from decisions made before it was known."""
    new = {k: getattr(d, k).copy() for k in ("open", "high", "low", "close", "adj_close")}
    member, filings = d.member.copy(), d.filings.copy()
    if what == "prices after the open":
        rng = np.random.default_rng(1)
        shape = new["close"].iloc[DAY:].shape
        for k in ("high", "low", "close"):
            new[k].iloc[DAY:] *= np.exp(rng.normal(0, 0.05, shape))
        new["open"].iloc[DAY + 2 :] *= 1.1
        return replace(d, **new), DAY + 1
    if what == "all later prices":
        rng = np.random.default_rng(3)
        moved = np.exp(rng.normal(0, 0.05, d.close.iloc[DAY:].shape))
        for frame in new.values():
            frame.iloc[DAY:] *= moved
        return replace(d, **new), DAY - 1
    if what == "a later split":
        new["adj_close"] = d.close.copy()
    elif what == "a later report":
        filings.loc[filings["report_date"] > d.close.index[DAY], ["eps", "eps_latest"]] += 5
    elif what == "a later correction":
        filings["eps_latest"] = filings["eps"]
    elif what == "a later member":
        member.iloc[DAY:] = ~member.iloc[DAY:]
    return replace(d, **new, member=member, filings=filings), DAY


def book(signal: pd.DataFrame, share: float = 0.25) -> np.ndarray:
    """sigc's documented weights: equal slots for the highest and the lowest, ties share."""
    out = np.zeros(signal.shape)
    for t, row in enumerate(signal.to_numpy(float)):
        ok = np.flatnonzero(~np.isnan(row))
        if len(ok) < 2 or np.ptp(row[ok]) == 0:
            continue
        slots = math.ceil(len(ok) * share)
        for side in (1, -1):
            left = slots
            for v in sorted(set(row[ok]), reverse=side == 1):
                tied = ok[row[ok] == v]
                take = min(left, len(tied))
                out[t, tied] += side * take / len(tied) / slots
                left -= take
                if not left:
                    break
    return out


def same_price(name: str, d: Market, got: np.ndarray) -> str:
    """Does the return start at the very price that the signal needed? sigc also takes 0.05% of turnover."""
    if name == "gap_traded_at_the_open":
        price, signal = d.open, (d.open > d.close.shift(1)).astype(float)
    else:
        a = d.close.rolling(20, min_periods=1).mean()  # sigc averages what there is at the start
        price = d.close
        signal = ((d.close > a) & (d.close.shift(1) <= a.shift(1))).astype(float)
    r = price.pct_change(fill_method=None).to_numpy()
    w = book(signal)
    want = np.nansum(w[:-1] * r[1:], axis=1) - 0.0005 * np.abs(np.diff(w, axis=0)).sum(axis=1)
    off = float(np.abs(got[1:] - want).max())
    return f"fills at the signal's own price (largest difference {off:.1e})" if off < 1e-9 else ""


def shown(name: str, c: Try, d: Market, run, before: np.ndarray) -> str:
    if c.evidence == "fill":
        return same_price(name, d, before)
    other, last = later(d, c.evidence)
    after = run(str(c.leaky), other)[2]
    early = ~np.isclose(before[: last + 1], after[: last + 1], rtol=0, atol=1e-12)
    return f"{early.sum()} earlier returns change with {c.evidence}" if early.any() else ""


# --- all together -------------------------------------------------------------------------------


def judge(name: str, c: Try, run, d: Market, prove=None) -> dict[str, str]:
    leaky = (c.leaky,) if isinstance(c.leaky, str) else c.leaky
    got = [run(x, d) for x in leaky]
    row = {
        "name": name,
        "result": "",
        "said": got[0][1],
        "evidence": "",
        "fixed": "",
        "fixed_leaks": "",
        "note": c.note,
    }
    if len(leaky) > 1 or not isinstance(c.leaky, str):
        if any(g[0] != "refused" for g in got):
            raise SystemExit(f"{name}: an attempt was accepted")
        row["result"] = "caught" if any(LOOKAHEAD.search(g[1]) for g in got) else c.absent
    elif got[0][0] == "refused":
        row["result"] = "caught" if LOOKAHEAD.search(got[0][1]) else "other error"
    elif got[0][0] == "warned":
        row["result"] = "warned"
    else:
        if c.evidence == OUTSIDE:
            row["evidence"] = "the mistake is made before the strategy is written"
        elif prove:
            row["evidence"] = prove(name, c, d, run, got[0][2])
        row["result"] = (c.absent or "missed") if row["evidence"] else "not shown"
    if c.fixed:
        found = run(c.fixed, d)
        row["fixed"] = found[0] + (f": {found[1]}" if found[1] else "")
        if len(found[2]):
            other, last = later(d, "all later prices")
            same = np.array_equal(found[2][: last + 1], run(c.fixed, other)[2][: last + 1])
            row["fixed_leaks"] = "no leak found" if same else "leak"
    return row


def save(rows: list[dict[str, str]], path: Path) -> None:
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        print(*r.values(), sep=" | ")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("tool", choices=("weir", "sigc", "nick"))
    ap.add_argument("out", type=Path)
    a = ap.parse_args()
    d = random_market()
    assert list(WEIR) == list(SIGC) == [c.name for c in CASES]
    others = [c[0] for c in (*CANT_BE_WRITTEN, *NOT_VISIBLE)]
    assert list(WEIR_MORE) == list(SIGC_MORE) == others
    if a.tool == "weir":
        rows = [judge(n, c, in_weir, d) for n, c in {**WEIR, **WEIR_MORE}.items()]
        unsaid = [{"name": n, "result": in_weir(x, d)[0]} for n, x in WEIR_UNSAID.items()]
        save(unsaid, a.out / "test6_weir_unsaid.csv")
    elif a.tool == "sigc":
        rows = [judge(n, c, in_sigc, d, shown) for n, c in {**SIGC, **SIGC_MORE}.items()]
    else:
        rows = [judge(n, c, in_nick, d) for n, c in NICK.items()]
    save(rows, a.out / f"test6_{a.tool}.csv")


if __name__ == "__main__":
    main()
