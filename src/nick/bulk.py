"""Works out a formula for every day at once, with the same numbers as the reference evaluator.

`table(e)` is None for anything it doesn't cover. The evaluator then goes day by day.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING

import numpy as np

from nick import ast as A
from nick.panel import FloatArr
from nick.units import NAMES, PLAIN

if TYPE_CHECKING:
    from nick.evaluator import Evaluator

BLOCK = 32_768
WINDOWS = frozenset(
    [
        "sma",
        "wma",
        "rolling_sum",
        "rolling_std",
        "rolling_min",
        "rolling_max",
        "rolling_zscore",
        "rolling_rank",
    ]
)


class NotCovered(Exception):
    pass


class Bulk:
    def __init__(self, ev: Evaluator) -> None:
        self.ev = ev
        self.T, self.S = ev.T, ev.S
        self._tables: dict[int, FloatArr | None] = {}
        self._signals: dict[str, FloatArr] = {}
        self._busy: set[str] = set()

    def table(self, e: A.Expr) -> FloatArr | None:
        if id(e) not in self._tables:
            try:
                self._tables[id(e)] = self._eval(e)
            except NotCovered:
                self._tables[id(e)] = None
        return self._tables[id(e)]

    def _full(self, v: float) -> FloatArr:
        return np.full((self.T, self.S), v, dtype=np.float64)

    def _eval(self, e: A.Expr) -> FloatArr:
        match e:
            case A.Num(value=num):
                return self._full(float(num))
            case A.Bool(value=b):
                return self._full(1.0 if b else 0.0)
            case A.Name(ident=i):
                return self._name(i)
            case A.Lag(expr=x, k=k):
                return self._back(self._eval(x), self.ev._int(k))
            case A.Unary(op="-", operand=x):
                return -self._eval(x)
            case A.Unary(op="not", operand=x):
                v = self._eval(x)
                return np.where(np.isnan(v), np.nan, 1.0 - v)
            case A.Binary(op=op, left=a, right=b):
                return self.ev._binary(op, self._eval(a), self._eval(b))
            case A.Cond(cond=c, then=a, other=b):
                cv = self._eval(c)
                picked = np.where(cv > 0.5, self._eval(a), self._eval(b))
                return np.where(np.isnan(cv), np.nan, picked)
            case A.Of(expr=x, stock=s):
                return np.repeat(self._eval(x)[:, [self.ev.column(s)]], self.S, axis=1)
            case A.Call():
                with np.errstate(all="ignore"):
                    return self._call(e)
        raise NotCovered

    def _name(self, i: str) -> FloatArr:
        ev = self.ev
        if i in ev.signals:
            if i in self._busy:
                raise NotCovered
            if i not in self._signals:
                self._busy.add(i)
                try:
                    self._signals[i] = self._eval(ev.signals[i].expr)
                finally:
                    self._busy.discard(i)
            return self._signals[i]
        if i in ev.params:
            return self._full(ev.params[i])
        if i in ev.data:
            return ev._data_series(i)
        if i in ev.p.fields:
            unit = NAMES.get(i, PLAIN)
            scale = ev._price_factor ** unit[0] * ev._share_factor ** unit[1]
            return ev.p.fields[i].astype(np.float64) * scale
        raise NotCovered

    def _back(self, v: FloatArr, k: int) -> FloatArr:
        if k < 0:
            raise NotCovered
        out = self._full(np.nan)
        out[k:] = v[: max(self.T - k, 0)]
        return out

    def _call(self, e: A.Call) -> FloatArr:
        from nick.evaluator import POINTWISE

        fn, args = e.fn, e.args
        if fn in POINTWISE:
            return POINTWISE[fn](self._eval(args[0]))
        if fn in ("min", "max"):
            a, b = self._eval(args[0]), self._eval(args[1])
            return np.minimum(a, b) if fn == "min" else np.maximum(a, b)
        if fn == "between":
            x, lo, hi = (self._eval(a) for a in args)
            missing = np.isnan(x) | np.isnan(lo) | np.isnan(hi)
            return np.where(missing, np.nan, ((lo <= x) & (x <= hi)).astype(np.float64))
        if fn == "clip":
            return np.clip(self._eval(args[0]), self.ev._const(args[1]), self.ev._const(args[2]))
        if fn == "if_missing":
            v = self._eval(args[0])
            return np.where(np.isnan(v), self._eval(args[1]), v)
        if fn in ("crosses_above", "crosses_below"):
            a, b = self._eval(args[0]), self._eval(args[1])
            a1, b1 = self._back(a, 1), self._back(b, 1)
            r = (a > b) & (a1 <= b1) if fn == "crosses_above" else (a < b) & (a1 >= b1)
            return r.astype(np.float64)
        if fn in ("returns", "log_returns", "momentum"):
            a = self._eval(args[0])
            b = self._back(a, self.ev._int(args[1]))
            if fn == "momentum":
                return a - b
            ratio = np.where(b > 0, a / np.where(b > 0, b, 1.0), np.nan)
            return ratio - 1 if fn == "returns" else np.log(ratio)
        if fn in WINDOWS:
            if any(isinstance(v, A.Bool) and v.value for _, v in e.kwargs):
                raise NotCovered
            return self._window(fn, self._eval(args[0]), self.ev._int(args[1]))
        if fn == "rolling_slope":
            return self._slope(self._eval(args[0]), self._eval(args[1]), self.ev._int(args[2]))
        if fn in ("climbing", "dropping"):
            return self._steps(fn, self._eval(args[0]), self.ev._int(args[1]))
        if fn == "ema":
            return self._ema(self._eval(args[0]), 2.0 / (self.ev._int(args[1]) + 1))
        if fn == "relative_strength_index":
            return self._rsi(self._eval(args[0]), self.ev._int(args[1]))
        if fn == "average_true_range":
            h, lo, c = (self._eval(a) for a in args[:3])
            return self._atr(h, lo, self._back(c, 1), self.ev._int(args[3]))
        if fn == "ffill":
            v = self._eval(args[0])
            day = np.where(np.isnan(v), 0, np.arange(self.T)[:, None])
            return np.take_along_axis(v, np.maximum.accumulate(day, axis=0), axis=0)
        if fn == "bars_since":
            days = np.arange(self.T, dtype=np.float64)[:, None]
            last = np.where(self._eval(args[0]) > 0.5, days, -np.inf)
            out = days - np.maximum.accumulate(last, axis=0)
            return np.where(np.isinf(out), np.nan, out)
        if fn == "cumsum":
            v = self._eval(args[0])
            return np.add.accumulate(np.where(np.isnan(v), 0.0, v), axis=0)
        if fn == "cummax":
            return np.fmax.accumulate(self._eval(args[0]), axis=0)
        if fn == "cummin":
            return np.fmin.accumulate(self._eval(args[0]), axis=0)
        if fn == "rank":
            return self._rank(self._eval(args[0]))
        if fn in ("top", "bottom"):
            return self._top(fn, self._eval(args[0]), self.ev._int(args[1]))
        raise NotCovered

    def _blocks(self, first: int) -> Iterator[tuple[int, int]]:
        """Runs of days small enough to stay in the processor's cache."""
        step = max(BLOCK // max(self.S, 1), 1)
        for a in range(first, self.T, step):
            yield a, min(a + step, self.T)

    def _window(self, fn: str, x: FloatArr, n: int) -> FloatArr:
        # numpy adds a single column in another order, so its last digit can differ
        if n < 1 or self.S < 2:
            raise NotCovered
        out = self._full(np.nan)
        weights = np.arange(1, n + 1, dtype=np.float64)

        def over(a: int, b: int, f: Callable[[FloatArr, int], FloatArr]) -> FloatArr:
            total = f(x[a - n + 1 : b - n + 1], 0) + 0.0
            for i in range(1, n):
                total += f(x[a - n + 1 + i : b - n + 1 + i], i)
            return total

        for a, b in self._blocks(n - 1):
            if fn in ("rolling_min", "rolling_max"):
                pick = np.minimum if fn == "rolling_min" else np.maximum
                r = x[a:b].copy()
                for i in range(1, n):
                    pick(r, x[a - i : b - i], out=r)
            elif fn == "wma":
                r = over(a, b, lambda v, i: v * weights[i]) / weights.sum()
            elif fn == "rolling_rank":
                now = x[a:b]
                r = over(a, b, lambda v, _, now=now: (v <= now).astype(np.float64)) / n  # type: ignore[misc]
                r[np.isnan(over(a, b, lambda v, _: v))] = np.nan
            else:
                r = over(a, b, lambda v, _: v)
                if fn != "rolling_sum":
                    r /= n
                if fn in ("rolling_std", "rolling_zscore"):
                    if n == 1:
                        break
                    mean = r
                    off = over(a, b, lambda v, _, m=mean: (v - m) * (v - m))  # type: ignore[misc]
                    r = np.sqrt(off / (n - 1))
                    if fn == "rolling_zscore":
                        r = np.where(r > 0, (x[a:b] - mean) / r, np.nan)
            out[a:b] = r
        return out

    def _slope(self, y: FloatArr, x: FloatArr, n: int) -> FloatArr:
        from nick.evaluator import STILL

        if n < 1 or self.S < 2:
            raise NotCovered
        out = self._full(np.nan)
        for a, b in self._blocks(n - 1):
            days = [slice(a - n + 1 + i, b - n + 1 + i) for i in range(n)]
            my, mx = sum(y[d] for d in days) / n, sum(x[d] for d in days) / n
            both, own, size = (np.zeros((b - a, self.S)) for _ in range(3))
            for d in days:
                dx = x[d] - mx
                both += dx * (y[d] - my)
                own += dx * dx
                size += x[d] * x[d]
            out[a:b] = np.where(own > STILL * size, both / own, np.nan)
        return out

    def _steps(self, fn: str, x: FloatArr, n: int) -> FloatArr:
        if n < 1:
            raise NotCovered
        d = x - self._back(x, 1)
        good = d > 0 if fn == "climbing" else d < 0
        r = good.copy()
        for i in range(1, n):
            r[i:] &= good[: self.T - i]
        r[:n] = False
        return r.astype(np.float64)

    def _ema(self, x: FloatArr, alpha: float) -> FloatArr:
        out = x.copy()
        gaps = np.isnan(x)
        any_gap = gaps.any(axis=1) | (np.cumsum(gaps.all(axis=1)) > 0)
        new = alpha * x
        for t in range(1, self.T):
            prev = out[t - 1]
            if any_gap[t] or np.isnan(prev).any():
                kept = np.where(gaps[t], prev, new[t] + (1 - alpha) * prev)
                out[t] = np.where(np.isnan(prev), x[t], kept)
            else:
                out[t] = new[t] + (1 - alpha) * prev
        return out

    def _rsi(self, x: FloatArr, n: int) -> FloatArr:
        d = x - self._back(x, 1)
        ups, downs, gaps = np.maximum(d, 0), np.maximum(-d, 0), np.isnan(d)
        out = self._full(np.nan)
        gain, loss, days = (np.zeros(self.S) for _ in range(3))
        for t in range(1, self.T):
            k = np.minimum(days + 1, n)
            gain = gain + (ups[t] - gain) / k
            loss = loss + (downs[t] - loss) / k
            days = k
            if gaps[t].any():
                gain[gaps[t]] = loss[gaps[t]] = days[gaps[t]] = 0
            r = np.where(loss == 0, 100.0, 100 - 100 / (1 + gain / loss))
            out[t] = np.where(days < n, np.nan, r)
        return out

    def _atr(self, h: FloatArr, lo: FloatArr, c1: FloatArr, n: int) -> FloatArr:
        tr = np.maximum(h - lo, np.maximum(np.abs(h - c1), np.abs(lo - c1)))
        gaps = np.isnan(tr)
        out = self._full(np.nan)
        avg, days = np.zeros(self.S), np.zeros(self.S)
        for t in range(1, self.T):
            k = np.minimum(days + 1, n)
            avg = avg + (tr[t] - avg) / k
            days = k
            if gaps[t].any():
                avg[gaps[t]] = days[gaps[t]] = 0
            out[t] = np.where(days < n, np.nan, avg)
        return out

    def _members(self) -> Iterator[tuple[int, FloatArr]]:
        for t in range(self.T):
            yield t, self.ev.member(t)

    def _rank(self, x: FloatArr) -> FloatArr:
        out = self._full(np.nan)
        for t, member in self._members():
            ok = (member > 0.5) & ~np.isnan(x[t])
            v = x[t][ok]
            if len(v) == 0:
                continue
            order = np.sort(v)
            below = np.searchsorted(order, v, "left")
            same = np.searchsorted(order, v, "right") - below
            out[t][ok] = (below + (same - 1) / 2) / (len(v) - 1) if len(v) > 1 else 0.5
        return out

    def _top(self, fn: str, x: FloatArr, k: int) -> FloatArr:
        out = self._full(0.0)
        for t, member in self._members():
            ok = np.flatnonzero((member > 0.5) & ~np.isnan(x[t]))
            v = x[t][ok]
            out[t][ok[np.argsort(-v if fn == "top" else v, kind="stable")[:k]]] = 1.0
        return out
