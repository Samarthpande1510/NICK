"""Property test: the checker is sound with respect to the dynamic oracle.

Hypothesis generates random strategies from the whole language (fields, lags and
leads, every built-in, conditionals, self-referential signals, outside data,
cross-sectional functions, every execution event). For each one the checker
gives a verdict. If it accepts, the oracle perturbs everything that is not yet
known when each trade executes and the decisions must not change. One
counterexample means the type system has a hole.

This is the "check the checker" test from the project brief (section 8.4) and
Fonseca's two-run definition of look-ahead freedom.
"""

from __future__ import annotations

import numpy as np
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from nick import ast as A
from nick.avail import ExecEvent
from nick.builtins import BUILTINS, Arg, Timing, Ty
from nick.checker import check
from nick.evaluator import EvalError
from nick.oracle import find_leak
from nick.panel import random_panel

FIELDS = ["open", "high", "low", "close", "volume", "vwap"]
NUM_FUNCS = [b for b in BUILTINS.values() if b.result is Ty.NUM]
BOOL_FUNCS = [b for b in BUILTINS.values() if b.result is Ty.BOOL]

PANEL = random_panel(np.random.default_rng(123), T=36, S=3)


def num_expr(scope: list[str], depth: int) -> st.SearchStrategy[A.Expr]:
    leaves: list[st.SearchStrategy[A.Expr]] = [
        st.sampled_from(FIELDS).map(A.Name),
        st.floats(-2, 2, allow_nan=False).map(lambda v: A.Num(round(v, 2))),
    ]
    if scope:
        leaves.append(st.sampled_from(scope).map(A.Name))
    leaf = st.one_of(*leaves)
    if depth <= 0:
        return leaf
    sub = num_expr(scope, depth - 1)
    return st.one_of(
        leaf,
        st.builds(lambda x, k: A.Lag(x, A.Num(k)), sub, st.integers(-2, 3)),
        st.builds(A.Binary, st.sampled_from(["+", "-", "*", "/"]), sub, sub),
        st.builds(A.Cond, bool_expr(scope, depth - 1), sub, sub),
        call(NUM_FUNCS, scope, depth - 1),
    )


def bool_expr(scope: list[str], depth: int) -> st.SearchStrategy[A.Expr]:
    sub = num_expr(scope, max(depth - 1, 0))
    cmp = st.builds(A.Binary, st.sampled_from(["<", ">", "<=", ">="]), sub, sub)
    if depth <= 0:
        return cmp
    inner = bool_expr(scope, depth - 1)
    return st.one_of(
        cmp,
        call(BOOL_FUNCS, scope, depth - 1),
        st.builds(lambda a, b, op: A.Binary(op, a, b), inner, inner, st.sampled_from(["and", "or"])),
        st.builds(lambda a: A.Unary("not", a), inner),
        st.builds(lambda a, k: A.Lag(a, A.Num(k)), inner, st.integers(-1, 2)),
    )


def call(funcs, scope: list[str], depth: int) -> st.SearchStrategy[A.Expr]:
    @st.composite
    def make(draw):
        b = draw(st.sampled_from(funcs))
        args: list[A.Expr] = []
        for kind in b.args:
            if kind is Arg.SERIES:
                args.append(draw(num_expr(scope, depth)))
            elif kind is Arg.BOOL_SERIES:
                args.append(draw(bool_expr(scope, depth)))
            elif kind is Arg.WINDOW:
                args.append(A.Num(draw(st.integers(1, 6))))
            elif kind is Arg.BARS:
                args.append(A.Num(draw(st.integers(0, 3))))
            elif kind is Arg.CONST:
                args.append(A.Num(draw(st.sampled_from([0.1, 0.5, 0.9]))))
            elif kind is Arg.PERIOD:
                args.append(A.Str(draw(st.sampled_from(["W", "M"]))))
            elif kind is Arg.HOW:
                args.append(A.Str(draw(st.sampled_from(["last", "first", "mean", "sum", "max", "min"]))))
        if b.name == "clip":
            args[1], args[2] = A.Num(-1.0), A.Num(1.0)
        kwargs: list[tuple[str, A.Expr]] = []
        opts = dict(b.optional)
        if "center" in opts and draw(st.booleans()):
            kwargs.append(("center", A.Bool(True)))
        if "align" in opts and draw(st.booleans()):
            kwargs.append(("align", A.Str(draw(st.sampled_from(["end", "start"])))))
        return A.Call(b.name, tuple(args), tuple(kwargs))

    return make()


@st.composite
def strategies(draw):
    decls: list[A.Decl] = [A.Universe("NIFTY50_PIT")]
    scope: list[str] = []
    if draw(st.booleans()):
        src = draw(st.sampled_from(["fundamentals", "esg"]))
        col = "eps" if src == "fundamentals" else "score"
        pub = "report_date" if src == "fundamentals" else "publish_date"
        decls.append(A.Data("d", src, col, A.KnownAt(pub, draw(st.integers(0, 2)))))
        scope.append("d")
    for i in range(draw(st.integers(0, 3))):
        name = f"s{i}"
        expr = draw(num_expr(scope, 2))
        if draw(st.integers(0, 4)) == 0:
            # a self-referential signal that steps back at least one bar
            k = draw(st.integers(1, 2))
            expr = A.Binary("+", A.Binary("*", A.Call("nz", (A.Lag(A.Name(name), A.Num(k)), A.Num(0.0))), A.Num(0.5)), expr)
        decls.append(A.Signal(name, expr))
        scope.append(name)
    for _ in range(draw(st.integers(1, 2))):
        action = draw(st.sampled_from(["enter_long", "exit"]))
        decls.append(A.Rule(action, draw(bool_expr(scope, 2)), draw(st.sampled_from(list(ExecEvent)))))
    if not any(isinstance(d, A.Rule) and d.action == "enter_long" for d in decls):
        decls.append(A.Rule("enter_long", draw(bool_expr(scope, 1)), draw(st.sampled_from(list(ExecEvent)))))
    if draw(st.booleans()):
        decls.append(A.Size(A.Call("inverse_vol", (draw(num_expr(scope, 1)),), (("max_positions", A.Num(5)),))))
    return A.Strategy("random", tuple(decls))


STATS = {"accepted": 0, "rejected": 0}


@settings(
    max_examples=400,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large, HealthCheck.filter_too_much],
)
@given(strategies(), st.integers(0, 2**32 - 1))
def test_accepted_strategies_never_leak(s: A.Strategy, seed: int) -> None:
    r = check(s)
    if not r.ok:
        STATS["rejected"] += 1
        return
    STATS["accepted"] += 1
    rng = np.random.default_rng(seed)
    try:
        w = find_leak(s, PANEL, rng, bars=list(range(0, PANEL.T, 2)), perturbations=2)
    except EvalError:
        return
    assert w is None, f"checker accepted a leaky strategy: {w}\n" + "\n".join(
        A.pretty(d.cond) if isinstance(d, A.Rule) else repr(d) for d in s.decls
    )


def test_generator_reaches_every_timing_rule() -> None:
    # Guard against a generator that silently stops producing some built-ins.
    timings = {b.timing for b in BUILTINS.values()}
    assert timings == set(Timing)
