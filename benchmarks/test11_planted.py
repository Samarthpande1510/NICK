"""Test 11: plant one mistake at a time, see who catches it, then take rules away from the checker.

Run: python benchmarks/test11_planted.py [--random 4000]
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
import warnings
from collections import Counter
from collections.abc import Callable, Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import fields, is_dataclass, replace
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "outside"), str(HERE.parent / "tests")]

from nick import ast as A
from nick.avail import Avail, ExecEvent, Phase
from nick.builtins import BUILTINS, Arg, Timing
from nick.checker import POSITION_VALUES, check
from nick.diagnostics import LOOKAHEAD_CODES
from nick.evaluator import EvalError, Evaluator
from nick.oracle import perturb
from nick.panel import Panel, random_panel
from nick.parser import parse_one

warnings.filterwarnings("ignore")

LONGEST = 30
WHOLE = {
    "sma": "mean", "ema": "mean", "wma": "mean", "expanding_mean": "mean",
    "rolling_std": "std", "expanding_std": "std",
    "rolling_zscore": "zscore", "expanding_zscore": "zscore",
}  # fmt: skip
PRICES = ("open", "high", "low", "close", "volume", "vwap")
EARLIER = {
    ExecEvent.NEXT_CLOSE: ExecEvent.NEXT_OPEN,
    ExecEvent.NEXT_OPEN: ExecEvent.CLOSE,
    ExecEvent.CLOSE: ExecEvent.OPEN,
}
DAY_EARLIER = {ExecEvent.NEXT_CLOSE: ExecEvent.CLOSE, ExecEvent.NEXT_OPEN: ExecEvent.OPEN}


# walking and changing programs


def rewrite(e: A.Expr, f: Callable[[A.Expr], A.Expr]) -> A.Expr:
    """`f` on every part of `e`, from the inside out."""
    match e:
        case A.Lag(expr=x, k=k):
            e = replace(e, expr=rewrite(x, f), k=k)
        case A.Call(args=args, kwargs=kw):
            e = replace(e, args=tuple(rewrite(a, f) for a in args), kwargs=kw)
        case A.Unary(operand=x):
            e = replace(e, operand=rewrite(x, f))
        case A.Binary(left=a, right=b):
            e = replace(e, left=rewrite(a, f), right=rewrite(b, f))
        case A.Cond(cond=c, then=a, other=b):
            e = replace(e, cond=rewrite(c, f), then=rewrite(a, f), other=rewrite(b, f))
    return f(e)


def sites(e: A.Expr, change: Callable[[A.Expr], A.Expr | None]) -> Iterator[A.Expr]:
    """Every version of `e` with exactly one part changed."""
    new = change(e)
    if new is not None:
        yield new
    match e:
        case A.Lag(expr=x):
            yield from (replace(e, expr=y) for y in sites(x, change))
        case A.Call(args=args):
            for i, a in enumerate(args):
                for y in sites(a, change):
                    yield replace(e, args=(*args[:i], y, *args[i + 1 :]))
        case A.Unary(operand=x):
            yield from (replace(e, operand=y) for y in sites(x, change))
        case A.Binary(left=a, right=b):
            yield from (replace(e, left=y) for y in sites(a, change))
            yield from (replace(e, right=y) for y in sites(b, change))
        case A.Cond(cond=c, then=a, other=b):
            yield from (replace(e, cond=y) for y in sites(c, change))
            yield from (replace(e, then=y) for y in sites(a, change))
            yield from (replace(e, other=y) for y in sites(b, change))


PLACE = {A.Signal: "expr", A.Rule: "cond", A.Size: "weight", A.Best: "expr"}


def each_formula(s: A.Strategy, f: Callable[[A.Expr], A.Expr]) -> A.Strategy:
    out = []
    for d in s.decls:
        name = PLACE.get(type(d))
        old = getattr(d, name) if name else None
        out.append(replace(d, **{name: rewrite(old, f)}) if old is not None else d)
    return replace(s, decls=tuple(out))


def constants(s: A.Strategy) -> dict[str, float]:
    return {p.name: p.default.value for p in s.of_type(A.Param) if isinstance(p.default, A.Num)}


def whole(e: A.Expr, known: dict[str, float]) -> float | None:
    match e:
        case A.Num(value=v):
            return v
        case A.Name(ident=i):
            return known.get(i)
        case A.Unary(op="-", operand=x):
            v = whole(x, known)
            return None if v is None else -v
    return None


def prepare(s: A.Strategy) -> A.Strategy:
    """Put the constants in place, leave out rules on open positions, and make long windows fit."""
    known = constants(s)
    s = each_formula(
        s, lambda e: A.Num(known[e.ident]) if isinstance(e, A.Name) and e.ident in known else e
    )

    def put(e: A.Expr) -> A.Expr:
        if isinstance(e, A.Lag):
            v = whole(e.k, known)
            return e if v is None else replace(e, k=A.Num(v))
        return e

    s = each_formula(s, put)
    keep = []
    for d in s.decls:
        if isinstance(d, A.Param):
            continue
        if isinstance(d, A.Rule) and any(
            isinstance(x, A.Name) and x.ident in POSITION_VALUES for x in A.walk(d.cond)
        ):
            continue
        if isinstance(d, A.Size) and isinstance(d.count, A.Name):
            d = replace(d, count=A.Num(known[d.count.ident]))
        keep.append(d)
    s = replace(s, decls=tuple(keep))
    sizes: list[float] = [1.0]

    def look(e: A.Expr) -> A.Expr:
        if isinstance(e, A.Lag) and isinstance(e.k, A.Num):
            sizes.append(abs(e.k.value))
        if isinstance(e, A.Call) and e.fn in BUILTINS:
            for kind, a in zip(BUILTINS[e.fn].args, e.args, strict=False):
                if kind in (Arg.WINDOW,) and isinstance(a, A.Num):
                    sizes.append(a.value)
        return e

    each_formula(s, look)
    if max(sizes) <= LONGEST:
        return s
    ratio = LONGEST / max(sizes)

    def small(v: float) -> A.Num:
        return A.Num(float(max(2, round(v * ratio))) if v > 5 else v)

    def shrink(e: A.Expr) -> A.Expr:
        if isinstance(e, A.Lag) and isinstance(e.k, A.Num):
            return replace(e, k=small(e.k.value))
        if isinstance(e, A.Call) and e.fn in BUILTINS:
            kinds = BUILTINS[e.fn].args
            return replace(
                e,
                args=tuple(
                    small(a.value) if k is Arg.WINDOW and isinstance(a, A.Num) else a
                    for k, a in zip(kinds, e.args, strict=False)
                ),
            )
        return e

    return each_formula(s, shrink)


# the twelve kinds of mistake


def lag_of(e: A.Expr) -> float | None:
    return e.k.value if isinstance(e, A.Lag) and isinstance(e.k, A.Num) else None


def drop_lag(e: A.Expr) -> A.Expr | None:
    k = lag_of(e)
    return e.expr if k and k > 0 else None  # type: ignore[union-attr]


def wrong_sign(e: A.Expr) -> A.Expr | None:
    k = lag_of(e)
    return replace(e, k=A.Num(-k)) if k and k > 0 else None  # type: ignore[type-var]


def a_day_ahead(e: A.Expr) -> A.Expr | None:
    return A.Lag(A.Name(e.ident), A.Num(-1.0)) if is_price(e) else None  # type: ignore[union-attr]


def is_price(e: A.Expr) -> bool:
    return isinstance(e, A.Name) and e.ident in PRICES


def center(e: A.Expr) -> A.Expr | None:
    if isinstance(e, A.Call) and e.fn in BUILTINS and "center" in dict(BUILTINS[e.fn].optional):
        return replace(e, kwargs=(("center", A.Bool(True)),))
    return None


def whole_history(e: A.Expr) -> A.Expr | None:
    if isinstance(e, A.Call) and e.fn in WHOLE:
        return A.Call(WHOLE[e.fn], e.args[:1])
    return None


def back_fill(e: A.Expr) -> A.Expr | None:
    if isinstance(e, A.Call) and e.fn == "ffill":
        return replace(e, fn="bfill")
    return A.Call("bfill", (A.Name(e.ident),)) if is_price(e) else None  # type: ignore[union-attr]


def label_at_start(e: A.Expr) -> A.Expr | None:
    if isinstance(e, A.Call) and e.fn == "resample":
        return replace(e, kwargs=(("align", A.Str("start")),))
    return None


def adjusted(e: A.Expr) -> A.Expr | None:
    return A.Name("adj_close") if isinstance(e, A.Name) and e.ident == "close" else None


FORMULA = {
    "lag dropped": drop_lag,
    "lag with the wrong sign": wrong_sign,
    "price read a day ahead": a_day_ahead,
    "centered window": center,
    "whole history": whole_history,
    "gap filled backwards": back_fill,
    "period labelled at its start": label_at_start,
    "adjusted price": adjusted,
}


def plant(s: A.Strategy) -> Iterator[tuple[str, A.Strategy]]:
    def swap(i: int, d: A.Decl) -> A.Strategy:
        return replace(s, decls=(*s.decls[:i], d, *s.decls[i + 1 :]))

    for i, d in enumerate(s.decls):
        if isinstance(d, A.Rule):
            for kind, table in (
                ("fill a moment early", EARLIER),
                ("fill a day early", DAY_EARLIER),
            ):
                if d.event in table:
                    yield kind, swap(i, replace(d, event=table[d.event]))
        if isinstance(d, A.Universe):
            yield "today's index members", swap(i, replace(d, name="NIFTY50"))
        if isinstance(d, A.Data) and d.known_at:
            yield (
                "dated by period end",
                swap(i, replace(d, known_at=replace(d.known_at, column="period_end"))),
            )
        name = PLACE.get(type(d))
        old = getattr(d, name) if name else None
        if old is not None:
            for kind, change in FORMULA.items():
                for new in sites(old, change):
                    yield kind, swap(i, replace(d, **{name: new}))


# the truth


def parts(s: A.Strategy) -> dict[ExecEvent, list[A.Expr]]:
    """For each moment of a trade, the numbers that its decisions compare."""
    signals = {x.name: x.expr for x in s.of_type(A.Signal)}

    def split(e: A.Expr, seen: frozenset[str]) -> list[A.Expr]:
        match e:
            case A.Name(ident=i) if i in signals and i not in seen:
                return [e, *split(signals[i], seen | {i})]
            case A.Unary(op="not", operand=x):
                return split(x, seen)
            case A.Binary(op=op, left=a, right=b) if op in ("and", "or"):
                return split(a, seen) + split(b, seen)
            case A.Binary(op=op, left=a, right=b) if op in ("<", ">", "<=", ">=", "==", "!="):
                return [e, a, b]
            case A.Call(fn=fn, args=args) if fn in ("crosses_above", "crosses_below"):
                return [e, *args]
            case A.Lag(expr=x, k=k):
                return [e, *(A.Lag(y, k) for y in split(x, seen)[1:])]
        return [e]

    out: dict[ExecEvent, list[A.Expr]] = {}
    for r in s.of_type(A.Rule):
        out.setdefault(r.event, []).extend(split(r.cond, frozenset()))
    entries = sorted(
        {r.event for r in s.of_type(A.Rule) if r.action.startswith("enter")}, key=lambda x: x.stamp
    )
    if entries:
        for z in s.of_type(A.Size):
            if z.weight is not None:
                out[entries[0]].append(z.weight)
        out[entries[0]].extend(b.expr for b in s.of_type(A.Best))
    return out


def answers(ev: Evaluator, exprs: list[A.Expr], t: int) -> np.ndarray:
    return np.array([ev.value(e, t) for e in exprs] + [ev.member(t)])


def same(a: np.ndarray, b: np.ndarray) -> bool:
    return bool(np.allclose(a, b, rtol=1e-9, atol=1e-9, equal_nan=True))


def leaks(s: A.Strategy, panels: list[Panel], seed: int, tries: int, step: int = 1) -> bool:
    want = parts(s)
    rng = np.random.default_rng(seed)
    for p in panels:
        base = Evaluator(s, p)
        # late days first, because long windows have values there
        for t in range(p.T - 1, -1, -step):
            for event, exprs in want.items():
                old = answers(base, exprs, t)
                for _ in range(tries):
                    if not same(old, answers(Evaluator(s, perturb(p, t, event, rng)), exprs, t)):
                        return True
    return False


def shorter(p: Panel, n: int, pit: bool) -> Panel:
    """The first n days, as they are in the file: today's members and adjusted prices don't change."""
    member = p.member[:n].copy()
    if not pit:
        member[-1] = p.member[-1]
    return replace(
        p,
        dates=p.dates[:n],
        fields={k: v[:n] for k, v in p.fields.items()},
        member=member,
        filings={k: [r for r in v if r.period_end_bar < n] for k, v in p.filings.items()},
        actions=[a for a in p.actions if a.ex_bar < n],
    )


def rerun_notices(s: A.Strategy, p: Panel) -> bool:
    exprs = [e for group in parts(s).values() for e in group]
    full = Evaluator(s, p)
    old = [answers(full, exprs, t) for t in range(p.T)]
    for n in range(15, p.T, 11):
        ev = Evaluator(s, shorter(p, n, full.pit_universe))
        ev._adj_factor = full._adj_factor[:n]
        if any(not same(old[t], answers(ev, exprs, t)) for t in range(n)):
            return True
    return False


# the checkers


def verdict(s: A.Strategy) -> str:
    codes = {d.code for d in check(s).errors}
    if codes & LOOKAHEAD_CODES:
        return "refused"
    return "not valid" if codes else "accepted"


def suspicious(s: A.Strategy) -> bool:
    found = False

    def look(e: A.Expr) -> A.Expr:
        nonlocal found
        if isinstance(e, A.Lag):
            found |= isinstance(e.k, A.Num) and e.k.value < 0
        if isinstance(e, A.Call) and e.fn in BUILTINS:
            found |= BUILTINS[e.fn].timing in (Timing.LEAD, Timing.FULL_SAMPLE, Timing.BACKFILL)
            kw = dict(e.kwargs)
            found |= kw.get("center") == A.Bool(True) or kw.get("align") == A.Str("start")
        return e

    each_formula(s, look)
    return found


def no_lead(e: A.Expr) -> A.Expr:
    k = lag_of(e)
    if k is not None and k < 0:
        return e.expr  # type: ignore[union-attr]
    if isinstance(e, A.Call) and e.fn in ("future", "lead"):
        return e.args[0]
    return e


def swap_timing(timing: Timing, twin: str) -> Callable[[A.Expr], A.Expr]:
    def f(e: A.Expr) -> A.Expr:
        if isinstance(e, A.Call) and e.fn in BUILTINS and BUILTINS[e.fn].timing is timing:
            return A.Call(twin, e.args[:1])
        return e

    return f


def without_option(name: str) -> Callable[[A.Expr], A.Expr]:
    def f(e: A.Expr) -> A.Expr:
        if isinstance(e, A.Call) and any(k == name for k, _ in e.kwargs):
            return replace(e, kwargs=tuple(x for x in e.kwargs if x[0] != name))
        return e

    return f


def members_known(s: A.Strategy) -> A.Strategy:
    return replace(
        s,
        decls=tuple(
            replace(d, name="NIFTY50_PIT") if isinstance(d, A.Universe) else d for d in s.decls
        ),
    )


def first_reported(s: A.Strategy) -> A.Strategy:
    s = each_formula(
        s, lambda e: A.Name("close") if isinstance(e, A.Name) and e.ident == "adj_close" else e
    )
    return replace(
        s,
        decls=tuple(
            replace(d, source=d.source.removesuffix("_latest")) if isinstance(d, A.Data) else d
            for d in s.decls
        ),
    )


def dated(s: A.Strategy) -> A.Strategy:
    def fix(d: A.Decl) -> A.Decl:
        if not isinstance(d, A.Data):
            return d
        column = "publish_date" if d.source == "esg" else "report_date"
        return replace(d, known_at=A.KnownAt(column, d.known_at.lag_bars if d.known_at else 0))

    return replace(s, decls=tuple(fix(d) for d in s.decls))


HIDE: dict[str, Callable[[A.Strategy], A.Strategy]] = {
    "reading ahead": lambda s: each_formula(s, no_lead),
    "centered windows": lambda s: each_formula(s, without_option("center")),
    "whole history": lambda s: each_formula(s, swap_timing(Timing.FULL_SAMPLE, "expanding_mean")),
    "back-fills": lambda s: each_formula(s, swap_timing(Timing.BACKFILL, "ffill")),
    "periods labelled at the start": lambda s: each_formula(s, without_option("align")),
    "today's members": members_known,
    "revised data and adjusted prices": first_reported,
    "publication dates": dated,
}


def clock(test: Callable[[Avail, Avail], bool]) -> Callable[[A.Strategy], str]:
    def run(s: A.Strategy) -> str:
        old = Avail.known_strictly_before
        Avail.known_strictly_before = test  # type: ignore[method-assign]
        try:
            return verdict(s)
        finally:
            Avail.known_strictly_before = old  # type: ignore[method-assign]

    return run


def whole_days(strict: bool) -> Callable[[Avail, Avail], bool]:
    def test(a: Avail, event: Avail) -> bool:
        if a.is_never or a.is_always:
            return a.is_always
        if a.phase is Phase.PRE_OPEN and a.bar == event.bar:
            return True  # index members are published the day before
        return a.bar < event.bar if strict else a.bar <= event.bar

    return test


CHECKERS: dict[str, Callable[[A.Strategy], str]] = {
    "full checker": verdict,
    'without "strictly"': clock(lambda a, b: a <= b),
    **{f"without {k}": (lambda s, f=f: verdict(f(s))) for k, f in HIDE.items()},
    "whole days, before": clock(whole_days(True)),
    "whole days, at or before": clock(whole_days(False)),
    "refuse every look forward": lambda s: "refused" if suspicious(s) else verdict(s),
}


# running it


def bases() -> list[tuple[str, A.Strategy]]:
    from cases import CASES
    from strategies import SPECS, program

    out = []
    for f in sorted((HERE.parent / "corpus/clean").glob("*.nick")):
        s = parse_one(f.read_text())
        own = any(u.files for u in s.of_type(A.Universe))
        if not s.of_type(A.Allow) and not own:
            out.append((f"corpus {f.stem}", s))
    out += [(f"published {c.name}", parse_one(c.nick("fixed"))) for c in CASES]
    out += [(f"test 3 {n}", parse_one(program(n, x.nick))) for n, x in SPECS.items()]
    return [(n, prepare(s)) for n, s in out]


def key(s: A.Strategy) -> str:
    """The program without its name and without where each part was written."""

    def show(x: object) -> str:
        if isinstance(x, tuple):
            return "(" + ",".join(show(y) for y in x) + ")"
        if is_dataclass(x) and not isinstance(x, type):
            if isinstance(x, A.Span):
                return ""
            return (
                type(x).__name__ + "(" + ",".join(show(getattr(x, f.name)) for f in fields(x)) + ")"
            )
        return repr(x)

    kinds = (A.Universe, A.Data, A.Signal, A.Rule, A.Size, A.Best)
    return "|".join(show(d) for d in s.decls if isinstance(d, kinds))


PANELS: list[Panel] = []


def begin() -> None:
    sys.setrecursionlimit(10_000)
    PANELS[:] = [
        random_panel(np.random.default_rng(2028), T=90, S=4),
        random_panel(np.random.default_rng(2029), T=90, S=4, weekends=True),
    ]


def judge(job: tuple[int, str, str, A.Strategy]) -> dict[str, object]:
    i, base, kind, s = job
    row: dict[str, object] = {"base": base, "mistake": kind}
    said = {name: f(s) for name, f in CHECKERS.items()}
    row["truth"] = "not valid"
    if said["full checker"] == "not valid":
        return row | said
    try:
        row["truth"] = "leak" if leaks(s, PANELS, i, 4) else "no leak found"
        row["rerun"] = "refused" if any(rerun_notices(s, p) for p in PANELS) else "accepted"
        row["word search"] = "refused" if suspicious(s) else "accepted"
    except EvalError:  # a signal that needs itself on the same day has no value
        row["truth"] = "not valid"
    return row | said


def randoms(job: tuple[int, int]) -> list[dict[str, object]]:
    from hypothesis import HealthCheck, given, seed, settings
    from hypothesis import Phase as Step
    from hypothesis import strategies as st

    from test_soundness import strategies

    begin()
    part, n = job
    panel = random_panel(np.random.default_rng(1900 + part), T=36, S=3, weekends=part % 2 == 1)
    rows: list[dict[str, object]] = []

    @seed(2_028_000 + part)
    @settings(
        max_examples=n,
        deadline=None,
        database=None,
        phases=[Step.generate],
        suppress_health_check=list(HealthCheck),
    )
    @given(strategies(), st.integers(0, 2**32 - 1))
    def go(s, k):  # type: ignore[no-untyped-def]
        row: dict[str, object] = {"base": "random", "mistake": "random"}
        row |= {name: f(s) for name, f in CHECKERS.items()}
        try:
            row["truth"] = "leak" if leaks(s, [panel], k, 2, step=2) else "no leak found"
        except (EvalError, RecursionError):
            row["truth"] = "not valid"
        row["word search"] = "refused" if suspicious(s) else "accepted"
        rows.append(row)

    go()
    return rows


def wilson(k: int, n: int) -> tuple[float, float]:
    if not n:
        return 0.0, 1.0
    z, p = 1.959964, k / n
    mid = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, mid - half), min(1.0, mid + half)


def save(name: str, rows: list[dict[str, object]]) -> None:
    head = ["base", "mistake", "truth", "rerun", "word search", *CHECKERS]
    with open(HERE / f"results/{name}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, head, restval="", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--random", type=int, default=4000)
    ap.add_argument("--first", type=int, help="only the first N programs, to try the script")
    ap.add_argument("--only", choices=("planted", "random"))
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    jobs, seen = [], set()
    for name, s in bases():
        for kind, t in [("none", s), *plant(s)]:
            if key(t) not in seen:
                seen.add(key(t))
                jobs.append((len(jobs), name, kind, t))
    print(len(jobs), "programs", dict(Counter(j[2] for j in jobs)))
    if args.first:
        jobs = jobs[:: len(jobs) // args.first]
    with ProcessPoolExecutor(args.workers, initializer=begin) as pool:
        planted = [] if args.only == "random" else list(pool.map(judge, jobs, chunksize=4))
        batches = [] if args.only == "planted" else [(i, args.random // 16) for i in range(16)]
        drawn = [r for batch in pool.map(randoms, batches) for r in batch]
    for name, rows in (("test11_planted", planted), ("test11_random", drawn)):
        if rows and not args.first:
            save(name, rows)
    for title, rows in (("planted", planted), ("random", drawn)):
        print("\n" + title, dict(Counter(str(r["truth"]) for r in rows)))
        bad = [r for r in rows if r["truth"] == "leak"]
        fine = [r for r in rows if r["truth"] == "no leak found"]
        for c in ("rerun", "word search", *CHECKERS):
            if rows and c not in rows[0]:
                continue
            hit, off = (sum(r.get(c) == "refused" for r in x) for x in (bad, fine))
            print(f"{c:42} caught {hit}/{len(bad)}  refused for nothing {off}/{len(fine)}")
        for r in rows:
            if r["truth"] == "leak" and r["full checker"] == "accepted":
                print("MISSED", r["base"], r["mistake"])
    print(
        "\nbases",
        Counter((r["truth"], r["full checker"]) for r in planted if r["mistake"] == "none"),
    )


if __name__ == "__main__":
    main()
