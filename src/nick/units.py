"""Works out how a formula changes when a share split changes the size of one share."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from nick import ast as A

Unit = tuple[float, float]

PLAIN: Unit = (0.0, 0.0)
PRICE: Unit = (1.0, 0.0)
SHARES: Unit = (0.0, -1.0)
ZERO = "zero"

NAMES: dict[str, Unit] = {
    "open": PRICE,
    "high": PRICE,
    "low": PRICE,
    "close": PRICE,
    "vwap": PRICE,
    "entry_price": PRICE,
    "volume": SHARES,
}

SAME = frozenset(
    [
        "magnitude",
        "ffill",
        "bfill",
        "interpolate",
        "sma",
        "wma",
        "ema",
        "two_sided_ema",
        "rolling_sum",
        "rolling_std",
        "rolling_min",
        "rolling_max",
        "momentum",
        "cumsum",
        "cummax",
        "cummin",
        "expanding_mean",
        "expanding_std",
        "mean",
        "std",
        "demean",
        "quantile",
        "resample",
        "future",
        "lead",
    ]
)
RATIO = frozenset(
    [
        "sign",
        "returns",
        "log_returns",
        "relative_strength_index",
        "rolling_zscore",
        "rolling_rank",
        "expanding_zscore",
        "zscore",
        "minmax",
        "climbing",
        "dropping",
    ]
)
PLAIN_ONLY = frozenset(
    ["log", "exp", "clip", "rank", "cs_zscore", "cs_demean", "top", "bottom", "bars_since"]
)
SLOPES = frozenset(("slope", "rolling_slope", "expanding_slope"))
MATCH = frozenset(("min", "max", "middle", "if_missing"))
MATCH_RATIO = frozenset(("between", "crosses_above", "crosses_below"))


def _match(units: list[Unit | str | None]) -> Unit | str | None:
    if None in units:
        return None
    real = {u for u in units if u != ZERO}
    if len(real) > 1:
        return None
    return real.pop() if real else ZERO


def _scale(u: Unit | str | None, k: float) -> Unit | str | None:
    return (u[0] * k, u[1] * k) if isinstance(u, tuple) else u


@dataclass
class Units:
    """`of(e)` is None when the formula mixes units, like `close > 100`."""

    signals: dict[str, A.Signal]
    const: Callable[[A.Expr], float | None]
    _memo: dict[int, Unit | str | None] = field(default_factory=dict)
    _guess: dict[str, Unit | str | None] = field(default_factory=dict)
    _asked: set[str] = field(default_factory=set)

    def of(self, e: A.Expr) -> Unit | None:
        u = self._of(e)
        return u if isinstance(u, tuple) else (PLAIN if u == ZERO else None)

    def _of(self, e: A.Expr) -> Unit | str | None:
        if id(e) in self._memo:
            return self._memo[id(e)]
        out = self._work_out(e)
        if not self._guess:
            self._memo[id(e)] = out
        return out

    def _work_out(self, e: A.Expr) -> Unit | str | None:
        match e:
            case A.Num(value=v):
                return ZERO if v == 0 else PLAIN
            case A.Name(ident=i) if i in self.signals:
                return self._signal(i)
            case A.Name(ident=i):
                return NAMES.get(i, PLAIN)
            case A.Lag(expr=x) | A.Unary(op="-", operand=x):
                return self._of(x)
            case A.Binary(op="*" | "/" as op, left=a, right=b):
                ua, ub = self._of(a), self._of(b)
                if ua is None or ub is None:
                    return None
                if isinstance(ua, str) or isinstance(ub, str):
                    return ZERO
                sign = 1 if op == "*" else -1
                return (ua[0] + sign * ub[0], ua[1] + sign * ub[1])
            case A.Binary(op="**", left=a, right=b):
                base, power = self.of(a), self.of(b)
                if base is None or power != PLAIN:
                    return None
                k = self.const(b)
                return PLAIN if base == PLAIN else (_scale(base, k) if k is not None else None)
            case A.Binary(op="+" | "-", left=a, right=b):
                return _match([self._of(a), self._of(b)])
            case A.Binary(op="and" | "or", left=a, right=b):
                return PLAIN if self.of(a) == PLAIN and self.of(b) == PLAIN else None
            case A.Binary(left=a, right=b):
                return None if _match([self._of(a), self._of(b)]) is None else PLAIN
            case A.Unary(operand=x):
                return PLAIN if self.of(x) == PLAIN else None
            case A.Cond(cond=c, then=a, other=b):
                return _match([self._of(a), self._of(b)]) if self.of(c) == PLAIN else None
            case A.Of(expr=x):
                # the other stock's splits come on other days
                return PLAIN if self.of(x) == PLAIN else None
            case A.Call(fn=fn, args=args):
                return self._call(fn, args)
        return PLAIN

    def _call(self, fn: str, args: tuple[A.Expr, ...]) -> Unit | str | None:
        first = self._of(args[0])
        if fn in SAME:
            return first
        if fn in RATIO:
            return None if first is None else PLAIN
        if fn in PLAIN_ONLY:
            return PLAIN if self.of(args[0]) == PLAIN else None
        if fn in MATCH:
            return _match([self._of(a) for a in args])
        if fn == "average_true_range":
            return _match([self._of(a) for a in args[:3]])
        if fn in MATCH_RATIO:
            return None if _match([self._of(a) for a in args]) is None else PLAIN
        if fn in SLOPES:
            y, x = first, self._of(args[1])
            if y is None or x is None:
                return None
            if isinstance(y, str) or isinstance(x, str):
                return ZERO
            return (y[0] - x[0], y[1] - x[1])
        if fn == "sqrt":
            return _scale(first, 0.5)
        if fn == "inverse_volatility":
            return _scale(first, -1)
        return None

    def _signal(self, name: str) -> Unit | str | None:
        if name in self._guess:
            self._asked.add(name)
            return self._guess[name]
        expr = self.signals[name].expr
        self._guess[name] = ZERO
        try:
            found = self._of(expr)
            if name not in self._asked:
                return found
            self._guess[name] = found
            return found if self._of(expr) == found else None
        finally:
            del self._guess[name]
            self._asked.discard(name)
