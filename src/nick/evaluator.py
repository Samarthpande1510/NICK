"""Reference evaluator, day by day. Ground truth for the oracle and the engine."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

import numpy as np

from nick import ast as A
from nick.builtins import PERIOD_MAX_BARS
from nick.bulk import Bulk
from nick.catalog import Environment, Role
from nick.panel import EVERY_STOCK, Filing, FloatArr, Panel, month_id, week_id
from nick.units import NAMES, PLAIN, Unit, Units

Vec = FloatArr

POINTWISE: dict[str, Callable[[Vec], Vec]] = {
    "magnitude": np.abs,
    "inverse_volatility": lambda v: np.where(v > 0, 1.0 / np.where(v > 0, v, 1.0), math.nan),
    "log": lambda v: np.log(np.where(v > 0, v, math.nan)),
    "exp": np.exp,
    "sqrt": lambda v: np.sqrt(np.where(v >= 0, v, math.nan)),
    "sign": np.sign,
}


@dataclass
class Decisions:
    rules: list[FloatArr]
    size: FloatArr | None


# a constant x can look as if it moved, by a rounding error
STILL = 1e-20


def slope(y: FloatArr, x: FloatArr) -> Vec:
    """Least squares over the first axis."""
    dy, dx = y - y.mean(axis=0), x - x.mean(axis=0)
    own = (dx * dx).sum(axis=0)
    moves = own > STILL * (x * x).sum(axis=0)
    out: Vec = np.where(moves, (dx * dy).sum(axis=0) / own, math.nan)
    return out


class EvalError(Exception):
    pass


class Evaluator:
    """`fast` works out what it can for all days at once. The numbers are the same."""

    def __init__(
        self,
        strategy: A.Strategy,
        panel: Panel,
        env: Environment | None = None,
        fast: bool = False,
    ) -> None:
        self.s = strategy
        self.p = panel
        self.env = env or Environment()
        self.T, self.S = panel.T, panel.S
        self.params: dict[str, float] = {}
        for prm in strategy.of_type(A.Param):
            self.params[prm.name] = self._const(prm.default)
        self.signals = {sig.name: sig for sig in strategy.of_type(A.Signal)}
        self.data = {d.name: d for d in strategy.of_type(A.Data)}
        uni = strategy.of_type(A.Universe)
        self.universe = uni[0].name if uni else "NIFTY50_PIT"
        info = self.env.info(uni[0]) if uni else self.env.universes.get(self.universe)
        self.pit_universe = bool(info and info.point_in_time)
        self._cache: dict[tuple[int, int, int], Vec] = {}
        self._busy: set[tuple[int, int, int]] = set()
        self._adj_factor = self._adjustment_factors()
        self._price_factor, self._share_factor = self._factors_so_far()
        self._last_change = self._last_action_bar()
        self._units = Units(self.signals, self._maybe_const)
        self._today: int | None = None
        self._mixed_for = -1
        self._data_cache: dict[str, FloatArr] = {}
        self._series: dict[tuple[object, ...], list[Vec]] = {}
        self.position: dict[int, dict[str, Vec]] | None = None
        self._bulk = Bulk(self) if fast else None

    def _const(self, e: A.Expr) -> float:
        match e:
            case A.Num(value=num):
                return float(num)
            case A.Bool(value=flag):
                return 1.0 if flag else 0.0
            case A.Name(ident=ident) if ident in self.params:
                return self.params[ident]
            case A.Unary(op="-", operand=inner):
                return -self._const(inner)
            case A.Binary(op=op, left=lhs, right=rhs) if op == "**":
                return float(np.power(self._const(lhs), self._const(rhs)))
            case A.Binary(op=op, left=lhs, right=rhs) if op in ("+", "-", "*", "/"):
                x, y = self._const(lhs), self._const(rhs)
                return {"+": x + y, "-": x - y, "*": x * y, "/": x / y if y else math.nan}[op]
        raise EvalError(f"not a constant: {A.pretty(e)}")

    def _maybe_const(self, e: A.Expr) -> float | None:
        try:
            return self._const(e)
        except EvalError:
            return None

    def _int(self, e: A.Expr) -> int:
        return int(self._const(e))

    def column(self, stock: str) -> int:
        if stock not in self.p.symbols:
            raise EvalError(f'there are no prices for "{stock}"')
        return self.p.symbols.index(stock)

    def member(self, t: int) -> Vec:
        if not (0 <= t < self.T):
            return np.zeros(self.S)
        if self.pit_universe:
            return self.p.member[t].astype(np.float64)
        return self.p.member[self.T - 1].astype(np.float64)

    def value(self, e: A.Expr, t: int) -> Vec:
        """The formula at bar t, with every past price put in bar t's share size."""
        if not (0 <= t < self.T):
            return np.full(self.S, math.nan)
        self._today = t
        try:
            return self._at_bar(e, t)
        finally:
            self._today = None

    def _at_bar(self, e: A.Expr, t: int) -> Vec:
        if not (0 <= t < self.T):
            return np.full(self.S, math.nan)
        today, regime = self._today, -1
        if today is not None:
            unit = self._units.of(e)
            if unit is not None:
                return self._in_todays_shares(e, t, today, unit)
            regime = self._last_change[today]
            if regime != self._mixed_for:
                self._mixed_for = regime
                self._cache = {k: v for k, v in self._cache.items() if k[2] == -1}
                self._series = {k: v for k, v in self._series.items() if k[0] == -1}
        key = (id(e), t, regime)
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        if key in self._busy:
            raise EvalError(f"circular evaluation of {A.pretty(e)} at bar {t}")
        self._busy.add(key)
        try:
            out = self._eval(e, t)
        finally:
            self._busy.discard(key)
        self._cache[key] = out
        return out

    def _in_todays_shares(self, e: A.Expr, t: int, today: int, unit: Unit) -> Vec:
        if isinstance(e, A.Name) and e.ident in self.p.fields:
            return self._raw(e.ident, t) * (self._scale(unit, t) / self._scale(unit, today))
        table = self._bulk.table(e) if self._bulk is not None else None
        if table is not None:
            v = table[t]
        else:
            self._today = None
            try:
                v = self._at_bar(e, t)
            finally:
                self._today = today
        return v if unit == PLAIN else v / self._scale(unit, today)

    def _scale(self, unit: Unit, t: int) -> Vec:
        out: Vec = self._price_factor[t] ** unit[0] * self._share_factor[t] ** unit[1]
        return out

    def _raw(self, name: str, t: int) -> Vec:
        return self.p.fields[name][t].astype(np.float64)

    def _mode(self) -> int:
        return -1 if self._today is None else self._mixed_for

    def _full(self, v: float) -> Vec:
        return np.full(self.S, v, dtype=np.float64)

    def _eval(self, e: A.Expr, t: int) -> Vec:
        match e:
            case A.Num(value=v):
                return self._full(float(v))
            case A.Bool(value=b):
                return self._full(1.0 if b else 0.0)
            case A.Name(ident=i):
                return self._name(i, t)
            case A.Lag(expr=x, k=k):
                return self._at_bar(x, t - self._int(k))
            case A.Unary(op="-", operand=x):
                return -self._at_bar(x, t)
            case A.Unary(op="not", operand=x):
                v = self._at_bar(x, t)
                return np.where(np.isnan(v), math.nan, 1.0 - v)
            case A.Binary(op=op, left=a, right=b):
                return self._binary(op, self._at_bar(a, t), self._at_bar(b, t))
            case A.Cond(cond=c, then=a, other=b):
                cv = self._at_bar(c, t)
                return np.where(
                    np.isnan(cv),
                    math.nan,
                    np.where(cv > 0.5, self._at_bar(a, t), self._at_bar(b, t)),
                )
            case A.Of(expr=x, stock=s):
                return self._full(float(self._at_bar(x, t)[self.column(s)]))
            case A.Call():
                return self._call(e, t)
        raise EvalError(f"cannot evaluate {e!r}")

    @staticmethod
    def _binary(op: str, x: Vec, y: Vec) -> Vec:
        with np.errstate(all="ignore"):
            if op == "+":
                return x + y
            if op == "-":
                return x - y
            if op == "*":
                return x * y
            if op == "/":
                return np.where(y == 0, math.nan, x / np.where(y == 0, 1.0, y))
            if op == "**":
                r = np.power(x, y)
                return np.where(np.isfinite(r), r, math.nan)
            nan = np.isnan(x) | np.isnan(y)
            if op in ("and", "or"):
                xb, yb = np.nan_to_num(x) > 0.5, np.nan_to_num(y) > 0.5
                r = (xb & yb) if op == "and" else (xb | yb)
                return r.astype(np.float64)
            cmp: dict[str, Callable[[Vec, Vec], Vec]] = {
                "<": np.less,
                "<=": np.less_equal,
                ">": np.greater,
                ">=": np.greater_equal,
                "==": np.equal,
                "!=": np.not_equal,
            }
            r = cmp[op](x, y)
            return np.where(nan, 0.0, r.astype(np.float64))

    def _name(self, i: str, t: int) -> Vec:
        if i in self.signals:
            e = self.signals[i].expr
            m = self._mode()
            b = t
            while (
                b > 0
                and (id(e), b - 1, m) not in self._cache
                and (id(e), b - 1, m) not in self._busy
            ):
                b -= 1
            for k in range(b, t):
                self._at_bar(e, k)
            return self._at_bar(e, t)
        if i in self.params:
            return self._full(self.params[i])
        if i in self.data:
            return self._data_series(i)[t]
        if i == "adj_close":
            return self.p.fields["close"][t] / self._adj_factor[t]
        if i in self.p.fields:
            return self._raw(i, t) * self._scale(NAMES.get(i, PLAIN), t)
        if i == A.LEFT_UNIVERSE:
            return 1.0 - self.member(t)
        if i in ("entry_price", "bars_held", "pnl"):
            if self.position is not None:
                v = self.position.get(t, {}).get(i, self._full(math.nan))
                return v * self._price_factor[t] if i == "entry_price" else v
            raise EvalError(
                f"`{i}` depends on open positions; only the backtest engine tracks them"
            )
        raise EvalError(f"unknown name {i}")

    def _factors_so_far(self) -> tuple[FloatArr, FloatArr]:
        price, shares = np.ones((self.T, self.S)), np.ones((self.T, self.S))
        for a in self.p.actions:
            if 0 <= a.ex_bar < self.T:
                price[a.ex_bar :, a.symbol] *= a.ratio
                shares[a.ex_bar :, a.symbol] *= a.ratio if a.split is None else a.split
        return price, shares

    def _last_action_bar(self) -> list[int]:
        days = {a.ex_bar for a in self.p.actions}
        out, last = [], 0
        for t in range(self.T):
            last = t if t in days else last
            out.append(last)
        return out

    def _adjustment_factors(self) -> FloatArr:
        f = np.ones((self.T, self.S))
        for a in self.p.actions:
            if 0 <= a.ex_bar < self.T:
                f[: a.ex_bar, a.symbol] *= a.ratio
        return f

    def _data_series(self, name: str) -> FloatArr:
        cached = self._data_cache.get(name)
        if cached is not None:
            return cached
        d = self.data[name]
        ds = self.env.datasets[d.source]
        lag = d.known_at.lag_bars if d.known_at else 0
        rows = self.p.filings.get(d.source, [])
        out = np.full((self.T, self.S), math.nan)
        by_pub = (
            d.known_at is not None and ds.columns.get(d.known_at.column) is Role.PUBLICATION_TIME
        )

        def when(r: Filing) -> int:
            return r.pub_bar if by_pub else r.period_end_bar

        if ds.point_in_time:
            for s in range(self.S):
                # the newest period, in its newest version
                mine = sorted(
                    (r for r in rows if r.symbol in (s, EVERY_STOCK)),
                    key=lambda r: (r.period, r.pub_bar),
                )
                for t in range(self.T):
                    vals = [r for r in mine if when(r) <= t - lag]
                    if vals:
                        out[t, s] = vals[-1].values[d.field_name]
        else:
            for s in range(self.S):
                mine = [r for r in rows if r.symbol in (s, EVERY_STOCK)]
                final: dict[int, float] = {}
                for r in sorted(mine, key=lambda r: r.pub_bar):
                    final[r.period] = r.values[d.field_name]
                for t in range(self.T):
                    seen = [r.period for r in mine if when(r) <= t - lag]
                    if seen:
                        out[t, s] = final[max(seen)]
        self._data_cache[name] = out
        return out

    def _window(self, x: A.Expr, t: int, lo: int, hi: int) -> FloatArr | None:
        if t + lo < 0 or t + hi >= self.T:
            return None
        return np.stack([self._at_bar(x, u) for u in range(t + lo, t + hi + 1)])

    def _call(self, e: A.Call, t: int) -> Vec:
        fn, args = e.fn, e.args
        kw = dict(e.kwargs)
        nan = self._full(math.nan)

        def win(n: int) -> tuple[int, int]:
            center = isinstance(kw.get("center"), A.Bool) and bool(kw["center"].value)
            if center:
                h = (n - 1) // 2
                return -(n - 1 - h), h
            return -(n - 1), 0

        with np.errstate(all="ignore"):
            if fn in POINTWISE:
                return POINTWISE[fn](self._at_bar(args[0], t))
            if fn in ("min", "max"):
                a, b = self._at_bar(args[0], t), self._at_bar(args[1], t)
                return np.minimum(a, b) if fn == "min" else np.maximum(a, b)
            if fn == "middle":
                v = np.stack([self._at_bar(a, t) for a in args])
                return np.where(np.isnan(v).any(axis=0), math.nan, np.median(v, axis=0))
            if fn == "between":
                x, lo, hi = (self._at_bar(a, t) for a in args)
                nan_any = np.isnan(x) | np.isnan(lo) | np.isnan(hi)
                return np.where(nan_any, math.nan, ((lo <= x) & (x <= hi)).astype(np.float64))
            if fn == "clip":
                return np.clip(self._at_bar(args[0], t), self._const(args[1]), self._const(args[2]))
            if fn == "if_missing":
                v = self._at_bar(args[0], t)
                return np.where(np.isnan(v), self._at_bar(args[1], t), v)
            if fn == "ffill":
                out = nan.copy()
                for u in range(t, -1, -1):
                    v = self._at_bar(args[0], u)
                    fill = np.isnan(out) & ~np.isnan(v)
                    out[fill] = v[fill]
                    if not np.isnan(out).any():
                        break
                return out

            if fn in (
                "sma",
                "wma",
                "rolling_sum",
                "rolling_std",
                "rolling_min",
                "rolling_max",
                "rolling_zscore",
                "rolling_rank",
            ):
                n = self._int(args[1])
                lo, hi = win(n)
                w = self._window(args[0], t, lo, hi)
                if w is None or np.isnan(w).any(axis=0).all():
                    return nan
                bad = np.isnan(w).any(axis=0)
                if fn == "sma":
                    r = w.mean(axis=0)
                elif fn == "wma":
                    wt = np.arange(1, n + 1, dtype=np.float64)
                    r = (w * wt[:, None]).sum(axis=0) / wt.sum()
                elif fn == "rolling_sum":
                    r = w.sum(axis=0)
                elif fn == "rolling_std":
                    r = w.std(axis=0, ddof=1) if n > 1 else nan.copy()
                elif fn == "rolling_min":
                    r = w.min(axis=0)
                elif fn == "rolling_max":
                    r = w.max(axis=0)
                elif fn == "rolling_zscore":
                    sd = w.std(axis=0, ddof=1) if n > 1 else nan.copy()
                    cur = self._at_bar(args[0], t)
                    r = np.where(sd > 0, (cur - w.mean(axis=0)) / sd, math.nan)
                else:
                    cur = self._at_bar(args[0], t)
                    r = (w <= cur).mean(axis=0)
                return np.where(bad, math.nan, r)
            if fn == "rolling_slope":
                n = self._int(args[2])
                ys, xs = self._window(args[0], t, 1 - n, 0), self._window(args[1], t, 1 - n, 0)
                return nan if ys is None or xs is None else slope(ys, xs)
            if fn == "expanding_slope":
                return self._slope_so_far(args[0], args[1], t)
            if fn == "slope":
                return self._slope_so_far(args[0], args[1], self.T - 1)
            if fn == "two_sided_ema":
                return self._both_ways(args[0], t, 2.0 / (self._int(args[1]) + 1))
            if fn == "ema":
                n = self._int(args[0 + 1])
                alpha = 2.0 / (n + 1)
                return self._recursive_smooth(args[0], t, alpha)
            if fn == "relative_strength_index":
                n = self._int(args[1])
                return self._rsi(args[0], t, n)
            if fn == "average_true_range":
                return self._atr(args[0], args[1], args[2], t, self._int(args[3]))
            if fn in ("returns", "log_returns", "momentum"):
                n = self._int(args[1])
                a, b = self._at_bar(args[0], t), self._at_bar(args[0], t - n)
                if fn == "momentum":
                    return a - b
                ratio = np.where(b > 0, a / np.where(b > 0, b, 1.0), math.nan)
                return ratio - 1 if fn == "returns" else np.log(ratio)
            if fn in ("crosses_above", "crosses_below"):
                a, b = self._at_bar(args[0], t), self._at_bar(args[1], t)
                a1, b1 = self._at_bar(args[0], t - 1), self._at_bar(args[1], t - 1)
                if fn == "crosses_above":
                    r = (a > b) & (a1 <= b1)
                else:
                    r = (a < b) & (a1 >= b1)
                return r.astype(np.float64)
            if fn in ("climbing", "dropping"):
                n = self._int(args[1])
                w = self._window(args[0], t, -n, 0)
                if w is None:
                    return self._full(0.0)
                d = np.diff(w, axis=0)
                r = (d > 0).all(axis=0) if fn == "climbing" else (d < 0).all(axis=0)
                return r.astype(np.float64)
            if fn in (
                "cumsum",
                "cummax",
                "cummin",
                "expanding_mean",
                "expanding_std",
                "expanding_zscore",
            ):
                hist = np.stack([self._at_bar(args[0], u) for u in range(t + 1)])
                if fn == "cumsum":
                    return np.nansum(hist, axis=0)
                if fn == "cummax":
                    return np.nanmax(hist, axis=0) if not np.isnan(hist).all() else nan
                if fn == "cummin":
                    return np.nanmin(hist, axis=0) if not np.isnan(hist).all() else nan
                m = np.nanmean(hist, axis=0)
                if fn == "expanding_mean":
                    return m
                cnt = (~np.isnan(hist)).sum(axis=0)
                sd = np.where(cnt > 1, np.nanstd(hist, axis=0, ddof=1), math.nan)
                if fn == "expanding_std":
                    return sd
                return np.where(sd > 0, (hist[-1] - m) / sd, math.nan)
            if fn == "bars_since":
                out = nan.copy()
                for u in range(t, -1, -1):
                    c = self._at_bar(args[0], u) > 0.5
                    hit = np.isnan(out) & c
                    out[hit] = t - u
                return out
            if fn in ("future", "lead"):
                return self._at_bar(args[0], t + self._int(args[1]))
            if fn in ("zscore", "mean", "std", "demean", "minmax", "quantile"):
                hist = np.stack([self._at_bar(args[0], u) for u in range(self.T)])
                cur = self._at_bar(args[0], t)
                m = np.nanmean(hist, axis=0)
                if fn == "mean":
                    return m
                sd = np.nanstd(hist, axis=0, ddof=1)
                if fn == "std":
                    return sd
                if fn == "zscore":
                    return np.where(sd > 0, (cur - m) / sd, math.nan)
                if fn == "demean":
                    return cur - m
                if fn == "minmax":
                    lo_, hi_ = np.nanmin(hist, axis=0), np.nanmax(hist, axis=0)
                    return np.where(hi_ > lo_, (cur - lo_) / (hi_ - lo_), math.nan)
                return np.nanquantile(hist, self._const(args[1]), axis=0)
            if fn == "bfill":
                out = self._at_bar(args[0], t).copy()
                for u in range(t + 1, self.T):
                    if not np.isnan(out).any():
                        break
                    v = self._at_bar(args[0], u)
                    fill = np.isnan(out) & ~np.isnan(v)
                    out[fill] = v[fill]
                return out
            if fn == "interpolate":
                cur = self._at_bar(args[0], t)
                out = cur.copy()
                for s in np.where(np.isnan(cur))[0]:
                    prev = next(
                        (
                            (u, self._at_bar(args[0], u)[s])
                            for u in range(t - 1, -1, -1)
                            if not np.isnan(self._at_bar(args[0], u)[s])
                        ),
                        None,
                    )
                    nxt = next(
                        (
                            (u, self._at_bar(args[0], u)[s])
                            for u in range(t + 1, self.T)
                            if not np.isnan(self._at_bar(args[0], u)[s])
                        ),
                        None,
                    )
                    if prev and nxt:
                        out[s] = prev[1] + (nxt[1] - prev[1]) * (t - prev[0]) / (nxt[0] - prev[0])
                return out
            if fn in ("rank", "cs_zscore", "cs_demean", "top", "bottom"):
                v = self._at_bar(args[0], t)
                mem = self.member(t) > 0.5
                ok = mem & ~np.isnan(v)
                out = nan.copy() if fn in ("rank", "cs_zscore", "cs_demean") else self._full(0.0)
                if not ok.any():
                    return out
                vals = v[ok]
                if fn == "rank":
                    m = len(vals)
                    ranks = np.array(
                        [((vals < x).sum() + ((vals == x).sum() - 1) / 2) for x in vals]
                    )
                    out[ok] = ranks / (m - 1) if m > 1 else 0.5
                elif fn == "cs_zscore":
                    sd = vals.std(ddof=1) if len(vals) > 1 else math.nan
                    out[ok] = (vals - vals.mean()) / sd if sd and sd > 0 else math.nan
                elif fn == "cs_demean":
                    out[ok] = vals - vals.mean()
                else:
                    k = self._int(args[1])
                    order = np.argsort(-vals if fn == "top" else vals, kind="stable")
                    chosen = np.zeros(len(vals), dtype=bool)
                    chosen[order[:k]] = True
                    out[ok] = chosen.astype(np.float64)
                return out
            if fn == "resample":
                return self._resample(e, t)
        raise EvalError(f"no reference semantics for `{fn}`")

    def _incremental(
        self, tag: tuple[object, ...], t: int, step: Callable[[int, Vec | None], Vec]
    ) -> Vec:
        state = self._series.setdefault((self._mode(), *tag), [])
        while len(state) <= t:
            u = len(state)
            state.append(step(u, state[-1] if state else None))
        return state[t]

    def _recursive_smooth(self, x: A.Expr, t: int, alpha: float) -> Vec:
        def step(u: int, prev: Vec | None) -> Vec:
            v = self._at_bar(x, u)
            if prev is None:
                return v.copy()
            return np.where(
                np.isnan(prev), v, np.where(np.isnan(v), prev, alpha * v + (1 - alpha) * prev)
            )

        return self._incremental(("ema", id(x), alpha), t, step)

    def _both_ways(self, x: A.Expr, t: int, alpha: float) -> Vec:
        def step(k: int, prev: Vec | None) -> Vec:
            v = self._recursive_smooth(x, self.T - 1 - k, alpha)
            if prev is None:
                return v.copy()
            return np.where(
                np.isnan(prev), v, np.where(np.isnan(v), prev, alpha * v + (1 - alpha) * prev)
            )

        return self._incremental(("both ways", id(x), alpha), self.T - 1 - t, step)

    def _slope_so_far(self, y: A.Expr, x: A.Expr, t: int) -> Vec:
        """Least squares, one bar at a time: count, both means, and the two sums."""

        def step(u: int, prev: Vec | None) -> Vec:
            old = np.zeros((5, self.S)) if prev is None else prev.reshape(5, self.S)
            a, b = self._at_bar(y, u), self._at_bar(x, u)
            n, my, mx, both, own = old
            dx = b - mx
            my2, mx2 = my + (a - my) / (n + 1), mx + dx / (n + 1)
            new = np.stack([n + 1, my2, mx2, both + dx * (a - my2), own + dx * (b - mx2)])
            return np.where(np.isnan(a) | np.isnan(b), old, new).ravel()

        state = self._incremental(("slope", id(y), id(x)), t, step).reshape(5, self.S)
        n, _, mx, both, own = state
        return np.where(own > STILL * n * mx * mx, both / own, math.nan)

    def _rsi(self, x: A.Expr, t: int, n: int) -> Vec:
        def step(u: int, prev: Vec | None) -> Vec:
            zero = np.zeros((3, self.S))
            if u == 0:
                return zero.ravel()
            assert prev is not None
            d = self._at_bar(x, u) - self._at_bar(x, u - 1)
            gain, loss, days = prev.reshape(3, self.S)
            k = np.minimum(days + 1, n)
            up = gain + (np.maximum(d, 0) - gain) / k
            down = loss + (np.maximum(-d, 0) - loss) / k
            return np.where(np.isnan(d), zero, np.stack([up, down, k])).ravel()

        gain, loss, days = self._incremental(("rsi", id(x), n), t, step).reshape(3, self.S)
        with np.errstate(all="ignore"):
            r = np.where(loss == 0, 100.0, 100 - 100 / (1 + gain / loss))
        return np.where(days < n, math.nan, r)

    def _atr(self, high: A.Expr, low: A.Expr, close: A.Expr, t: int, n: int) -> Vec:
        def step(u: int, prev: Vec | None) -> Vec:
            zero = np.zeros((2, self.S))
            if u == 0:
                return zero.ravel()
            assert prev is not None
            h, lo, c1 = self._at_bar(high, u), self._at_bar(low, u), self._at_bar(close, u - 1)
            tr = np.maximum(h - lo, np.maximum(np.abs(h - c1), np.abs(lo - c1)))
            avg, days = prev.reshape(2, self.S)
            k = np.minimum(days + 1, n)
            return np.where(np.isnan(tr), zero, np.stack([avg + (tr - avg) / k, k])).ravel()

        tag = ("atr", id(high), id(low), id(close), n)
        avg, days = self._incremental(tag, t, step).reshape(2, self.S)
        return np.where(days < n, math.nan, avg)

    def _resample(self, e: A.Call, t: int) -> Vec:
        x = e.args[0]
        period = e.args[1].value if isinstance(e.args[1], A.Str) else "W"
        how = e.args[2].value if isinstance(e.args[2], A.Str) else "last"
        align_e = dict(e.kwargs).get("align")
        align = align_e.value if isinstance(align_e, A.Str) else "end"
        pid = self.p.week_id() if period == "W" else self.p.month_id()
        assert PERIOD_MAX_BARS[period] >= 1

        def agg(bars: list[int]) -> Vec:
            w = np.stack([self._at_bar(x, u) for u in bars])
            f: dict[str, Callable[..., Vec]] = {
                "last": lambda a: a[-1],
                "first": lambda a: a[0],
                "mean": lambda a: a.mean(axis=0),
                "sum": lambda a: a.sum(axis=0),
                "max": lambda a: a.max(axis=0),
                "min": lambda a: a.min(axis=0),
            }
            return f[how](w)

        if align == "start":
            bars = [u for u in range(self.T) if pid[u] == pid[t]]
            return agg(bars)
        ends_here = self._next_period(period) != pid[t] if t == self.T - 1 else pid[t + 1] != pid[t]
        target = pid[t] if ends_here else None
        if target is None:
            prev = [u for u in range(t) if pid[u] != pid[t]]
            if not prev:
                return self._full(math.nan)
            target = pid[prev[-1]]
        bars = [u for u in range(t + 1) if pid[u] == target]
        return agg(bars)

    def _next_period(self, period: str) -> int:
        """The week or month of the next weekday after the data ends."""
        d = self.p.dates[-1] + timedelta(days=1)
        while d.weekday() > 4:
            d += timedelta(days=1)
        return week_id(d) if period == "W" else month_id(d)

    def decisions_at(self, t: int) -> tuple[list[Vec], Vec | None]:
        """For each rule 1 where it fires, or its limit price if it has one."""
        out: list[Vec] = []
        for r in self.s.of_type(A.Rule):
            c = self.value(r.cond, t)
            fire = np.nan_to_num(c) > 0.5
            if r.action.startswith("enter"):
                fire = fire & (self.member(t) > 0.5)
            order = fire.astype(np.float64)
            if r.limit is not None:
                order *= np.nan_to_num(self.value(r.limit, t))
            out.append(order)
        size: Vec | None = None
        for z in self.s.of_type(A.Size):
            if z.weight is not None:
                size = self.value(z.weight, t)
        return out, size
