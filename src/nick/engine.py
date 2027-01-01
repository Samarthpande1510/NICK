"""Backtest engine: turns rule decisions into trades, positions and an equity curve."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from datetime import date

import numpy as np

from nick import ast as A
from nick.avail import ExecEvent
from nick.catalog import Environment
from nick.evaluator import Evaluator
from nick.panel import BoolArr, Ending, FloatArr, Panel

VOLUME_DAYS = 20
QUIET_DAYS = 60


@dataclass(frozen=True)
class Order:
    kind: str  # "enter", "exit", or "rest" for what is left of a sale
    symbol: int
    side: int
    day: int  # decided on this bar; the bar of the entry for "rest"
    limit: float | None = None
    adds: int = 0  # how many extra buys its entry allows


@dataclass
class Position:
    symbol: int
    side: int
    shares: float
    entry_price: float
    entry_bar: int
    adds: int = 0
    sold: float = 0.0
    gross: float = 0.0
    leaving: bool = False


@dataclass
class Trade:
    symbol: str
    side: str
    entry_date: date
    entry_price: float
    exit_date: date | None
    exit_price: float | None
    shares: float
    pnl: float | None


@dataclass
class Conflict:
    day: date
    symbol: str


@dataclass
class Result:
    dates: list[date]
    equity: FloatArr
    trades: list[Trade]
    conflicts: list[Conflict]
    notes: list[str] = field(default_factory=list)
    capital: float = 0.0
    costs_paid: float = 0.0
    interest: float = 0.0
    borrow_paid: float = 0.0
    days_a_year: int = 252

    @property
    def ok(self) -> bool:
        return not self.conflicts

    def metrics(self) -> dict[str, float]:
        eq = self.equity
        if len(eq) < 2 or eq[0] <= 0:
            return {}
        rets = eq[1:] / eq[:-1] - 1
        years = len(rets) / self.days_a_year
        total = eq[-1] / eq[0] - 1
        cagr = (eq[-1] / eq[0]) ** (1 / years) - 1 if years > 0 and eq[-1] > 0 else math.nan
        vol = (
            float(np.std(rets, ddof=1) * math.sqrt(self.days_a_year)) if len(rets) > 1 else math.nan
        )
        mean = float(np.mean(rets) * self.days_a_year)
        peak = np.maximum.accumulate(eq)
        drawdown = float(np.min(eq / peak - 1))
        closed = [t for t in self.trades if t.pnl is not None]
        wins = sum(1 for t in closed if (t.pnl or 0) > 0)
        return {
            "total_return": float(total),
            "cagr": float(cagr),
            "volatility": vol,
            "sharpe": mean / vol if vol and vol > 0 else math.nan,
            "max_drawdown": drawdown,
            "trades": float(len(self.trades)),
            "win_rate": wins / len(closed) if closed else math.nan,
            "costs_paid": self.costs_paid,
        }


class Backtest:
    def __init__(
        self,
        strategy: A.Strategy,
        panel: Panel,
        env: Environment | None = None,
        capital: float = 1_000_000.0,
        start: date | None = None,
        end: date | None = None,
    ) -> None:
        self.s = strategy
        self.p = panel
        self.ev = Evaluator(strategy, panel, env, fast=True)
        self.capital = capital
        self.T, self.S = panel.T, panel.S
        self.first = next(
            (i for i, d in enumerate(panel.dates) if start is None or d >= start), self.T
        )
        self.last = max(
            (i for i, d in enumerate(panel.dates) if end is None or d <= end), default=-1
        )
        sizes = strategy.of_type(A.Size)
        self.slots = int(self.ev._const(sizes[0].count)) if sizes else 1
        self.weight = sizes[0].weight if sizes else None
        best = strategy.of_type(A.Best)
        self.best = best[0].expr if best else None
        self.buy_cost = sum(c.fraction for c in strategy.of_type(A.Cost) if c.side != "sell")
        self.sell_cost = sum(c.fraction for c in strategy.of_type(A.Cost) if c.side != "buy")
        impact = strategy.of_type(A.Impact)
        self.impact = impact[0] if impact else None
        limit = strategy.of_type(A.FillLimit)
        self.limit = limit[0].fraction if limit else None
        earns = strategy.of_type(A.Interest)
        self.cash_rate = earns[0].rate if earns else 0.0
        borrow = strategy.of_type(A.ShortCosts)
        self.short_rate = borrow[0].rate if borrow else 0.0
        delisting = strategy.of_type(A.Delisting)
        self.delisting_loss = delisting[0].loss if delisting else 0.0
        self.rules = strategy.of_type(A.Rule)
        self.ratio = np.ones((self.T, self.S))
        self.split = np.ones((self.T, self.S))
        for a in panel.actions:
            if 0 <= a.ex_bar < self.T:
                self.ratio[a.ex_bar, a.symbol] *= a.ratio
                self.split[a.ex_bar, a.symbol] *= a.ratio if a.split is None else a.split
        self.action_days = set(np.flatnonzero((self.ratio != 1.0).any(axis=1)).tolist())
        self.uses_position = any(
            isinstance(x, A.Name) and x.ident in ("entry_price", "bars_held", "pnl")
            for e in self._formulas()
            for x in A.walk(e)
        )
        self.shares_index = np.cumprod(self.split, axis=0)
        self.endings: dict[int, list[Ending]] = {}
        for x in panel.endings:
            self.endings.setdefault(x.bar, []).append(x)
        self.cash = capital
        self.interest = 0.0
        self.borrow_paid = 0.0
        self.capped = 0
        self.slow_sales: set[tuple[int, int]] = set()
        self.used: dict[int, float] = {}
        self.quiet: dict[int, int] = {}
        self.ended: list[str] = []
        self.pos: dict[int, Position] = {}
        self.trades: list[Trade] = []
        self.open_trade: dict[int, Trade] = {}
        self.conflicts: list[Conflict] = []
        self.costs_paid = 0.0
        self.picked_by_name = 0
        self.missed_buys = 0
        self.too_small = 0
        self.waited: dict[tuple[int, int], date] = {}
        self.pending: dict[tuple[int, str], list[Order]] = {}
        self.limits_sent = 0
        self.limits_missed = 0

    def _formulas(self) -> list[A.Expr]:
        out = [e for r in self.rules for e in r.exprs] + [x.expr for x in self.s.of_type(A.Signal)]
        return out + [e for e in (self.weight, self.best) if e is not None]

    def price(self, bar: int, phase: str) -> list[float]:
        px: list[float] = self.p.fields["open" if phase == "open" else "close"][bar].tolist()
        return px

    def equity(self, bar: int, phase: str) -> float:
        px = self.price(bar, phase)
        value = self.cash
        for j, ps in self.pos.items():
            v = px[j]
            if math.isnan(v):
                v = self._last_price(bar if phase == "close" else bar - 1, j)
            value += ps.side * ps.shares * v
        return value

    def _last_price(self, bar: int, j: int) -> float:
        col = self.p.fields["close"][: bar + 1, j]
        ok = np.flatnonzero(~np.isnan(col))
        return float(col[ok[-1]]) if len(ok) else 0.0

    def position_values(self, bar: int) -> None:
        nan = np.full(self.S, math.nan)
        entry, held, pnl = nan.copy(), nan.copy(), nan.copy()
        close = self.p.fields["close"][bar]
        for j, ps in self.pos.items():
            entry[j] = ps.entry_price
            held[j] = bar - ps.entry_bar
            pnl[j] = ps.side * (close[j] / ps.entry_price - 1)
        assert self.ev.position is not None
        self.ev.position[bar] = {"entry_price": entry, "bars_held": held, "pnl": pnl}

    def decide(self, t: int, events: tuple[str, ...]) -> None:
        rules = [r for r in self.rules if r.event.keyword in events]
        if not rules:
            return
        if self.uses_position:
            self.position_values(t)
        rules.sort(key=lambda r: r.action.startswith("enter"))
        fires: list[BoolArr] = []
        limits: list[FloatArr | None] = []
        for r in rules:
            c = self.ev.value(r.cond, t) > 0.5
            limits.append(self.ev.value(r.limit, t) if r.limit is not None else None)
            at = limits[-1]
            if at is not None:
                c = c & (at > 0)
            if r.action.startswith("enter"):
                c = c & self.ev.member(t).astype(bool)
            fires.append(c)
        self._settle_conflicts(t, rules, fires)
        orders = [self._orders_for(r.event, t) for r in rules]
        kinds = [(r.action.split("_")[0], _side_of(r.action)) for r in rules]
        adds = [int(self.ev._const(r.adds)) if r.adds is not None else 0 for r in rules]
        entered = False
        # stock by stock, each stock's exits before its entries
        for j, i in np.argwhere(np.array(fires).T).tolist():
            kind, side = kinds[i]
            entered = entered or kind == "enter"
            at = limits[i]
            limit = float(at[j]) if at is not None else None
            orders[i].append(Order(kind, j, side, t, limit, adds[i]))
        if (entered or self.uses_position) and t not in self._weights:
            self._weights[t] = self.ev.value(self.weight, t) if self.weight is not None else None
            self._ranks[t] = self.ev.value(self.best, t) if self.best is not None else None

    def _settle_conflicts(self, t: int, rules: list[A.Rule], fires: list[BoolArr]) -> None:
        clashes: list[tuple[int, int]] = []
        fired = list(fires)
        for i, e in enumerate(rules):
            if not e.action.startswith("enter"):
                continue
            leaves = ("exit", "exit_" + e.action.removeprefix("enter_"))
            against = [k for k, x in enumerate(rules) if x.action in leaves]
            if e.winner == "entry":
                for k in against:
                    fires[k] = fires[k] & ~fired[i]
            elif against:
                both = fired[i] & np.any([fired[k] for k in against], axis=0)
                fires[i] = fired[i] & ~both
                if e.winner is None:
                    clashes += [(j, i) for j in np.flatnonzero(both).tolist()]
        for j, _ in sorted(clashes):
            self.conflicts.append(Conflict(self.p.dates[t], self.p.symbols[j]))

    def _orders_for(self, ev: ExecEvent, t: int) -> list[Order]:
        bar = t + 1 if ev.keyword.startswith("next") else t
        phase = "open" if ev.keyword.endswith("open") else "close"
        return self.pending.setdefault((bar, phase), []) if bar <= self.last else []

    def fill(self, bar: int, phase: str) -> None:
        orders = self.pending.pop((bar, phase), [])
        if not orders:
            return
        px = self.price(bar, phase)
        orders = [self._after_split(o, bar) for o in orders]
        seen: set[int] = set()
        patient: list[Order] = []
        for o in orders:
            if o.kind == "enter" or o.symbol in seen:
                continue
            j = o.symbol
            ps = self.pos.get(j)
            if ps is None or (o.side != 0 and ps.side != o.side):
                continue
            if o.kind == "rest" and ps.entry_bar != o.day:
                continue
            if o.limit is not None:
                patient.append(o)
                continue
            seen.add(j)
            if math.isnan(px[j]):
                self.waited.setdefault((j, ps.entry_bar), self.p.dates[bar])
            else:
                self._sell(j, bar, px[j])
            if j in self.pos and bar < self.last:
                rest = Order("rest", j, o.side, ps.entry_bar)
                self.pending.setdefault((bar + 1, phase), []).append(rest)
        # a stock that a plain order is already selling has no use for a limit
        patient = [o for o in patient if o.symbol not in seen]
        owned = {o.symbol: self.pos[o.symbol] for o in patient}
        first: dict[int, Order] = {}
        for o in orders:
            # when two entries fire for one stock, the one that allows more extra buys counts
            if o.kind == "enter" and (o.symbol not in first or o.adds > first[o.symbol].adds):
                first[o.symbol] = o
        new = list(first.values())
        adds = [o for o in new if o.symbol in self.pos]
        fresh = [o for o in new if o.symbol not in self.pos]
        no_price = [o for o in fresh if math.isnan(px[o.symbol]) and o.limit is None]
        self.missed_buys += len(no_price)
        fresh = [o for o in fresh if o not in no_price]
        free = self.slots - len(self.pos)
        if len(fresh) > free:
            fresh = self._pick(fresh, max(free, 0))
        equity = self.equity(bar, phase)
        group = list(self.pos) + [o.symbol for o in fresh]
        # orders without a limit fill at once; the others wait their turn during the day
        for o in sorted([*adds, *fresh], key=lambda o: o.limit is not None):
            j = o.symbol
            held = self.pos.get(j)
            if held is not None and not (
                held.side == o.side and held.adds < o.adds and not held.leaving
            ):
                continue
            at = px[j] if o.limit is None else self._reached(o, o.side, bar, phase)
            if math.isnan(at):
                continue
            amount = self._amount(equity, j, o.day, group)
            if held is not None:
                self._buy(j, o.side, bar, at, amount, o.limit)
            else:
                self._open(j, o.side, bar, at, amount, o.limit)
        # sales come last, so a buy never counts on money that may arrive after it
        for o in patient:
            j = o.symbol
            if self.pos.get(j) is not owned[j]:
                continue
            at = self._reached(o, -owned[j].side, bar, phase)
            if not math.isnan(at):
                self._sell(j, bar, at, keep_trying=False)

    def _after_split(self, o: Order, bar: int) -> Order:
        if o.limit is None or o.day == bar:
            return o
        return replace(o, limit=o.limit / float(self.split[bar, o.symbol]))

    def _reached(self, o: Order, side: int, bar: int, phase: str) -> float:
        """The price a limit order fills at, or nan. `side` is 1 to buy and -1 to sell."""
        assert o.limit is not None
        self.limits_sent += 1
        day = {k: float(self.p.fields[k][bar, o.symbol]) for k in ("open", "high", "low", "close")}
        at = day[phase]
        if side * (at - o.limit) <= 0:
            return at
        # one sent at the open waits until the close
        if phase == "open" and side * (day["low" if side > 0 else "high"] - o.limit) <= 0:
            return o.limit
        self.limits_missed += 1
        return math.nan

    def _pick(self, cands: list[Order], n: int) -> list[Order]:
        if n == 0:
            return []
        rank = self._ranks.get(cands[0].day)
        if rank is None or len({float(rank[c.symbol]) for c in cands}) == 1:
            self.picked_by_name += 1
            return sorted(cands, key=lambda c: self.p.symbols[c.symbol])[:n]
        return sorted(
            cands,
            key=lambda c: (
                math.isnan(rank[c.symbol]),
                -np.nan_to_num(rank[c.symbol]),
                self.p.symbols[c.symbol],
            ),
        )[:n]

    def _amount(self, equity: float, j: int, t: int, group: list[int]) -> float:
        w = self._weights.get(t)
        if w is None:
            return equity / self.slots
        vals = np.clip(np.nan_to_num(w[group]), 0, None)
        total = float(vals.sum())
        if total <= 0:
            return 0.0
        share = max(float(np.nan_to_num(w[j])), 0.0) / total
        return equity * share * len(group) / self.slots

    def _whole(self, amount: float, px: float) -> float:
        if amount <= 0 or px <= 0:
            return 0.0
        shares = float(math.floor(amount / px + 1e-9))
        if shares == 0:
            self.too_small += 1
        return shares

    def usual_volume(self, bar: int, j: int) -> float:
        """Average daily volume before this bar, in today's shares."""
        lo = max(0, bar - VOLUME_DAYS)
        v = self.p.fields["volume"][lo:bar, j] * self.shares_index[bar, j]
        v = v / self.shares_index[lo:bar, j]
        v = v[~np.isnan(v)]
        return float(v.mean()) if len(v) else 0.0

    def _room(self, bar: int, j: int) -> float:
        if self.limit is None:
            return math.inf
        most = math.floor(self.limit * self.usual_volume(bar, j) + 1e-9)
        return max(most - self.used.get(j, 0.0), 0.0)

    def _fee(self, bar: int, j: int, shares: float, px: float, rate: float) -> float:
        if self.impact is not None and shares > 0:
            usual = self.usual_volume(bar, j)
            part = shares / usual if usual > 0 else 1.0
            rate += self.impact.fraction * math.sqrt(part / self.impact.at)
        return shares * px * rate

    def _order(
        self, j: int, side: int, bar: int, px: float, amount: float, limit: float | None
    ) -> float:
        """Shares to trade for this much money, after cash and volume limits."""
        rate = self.buy_cost if side > 0 else self.sell_cost
        if side > 0:
            amount = min(amount, self.cash / (1 + rate))
        # the number of shares was fixed when the order went in, at its limit
        shares = self._whole(amount, px if limit is None else limit)
        room = self._room(bar, j)
        if shares > room:
            self.capped += 1
            shares = room
        if side > 0 and self.impact is not None:
            lo, hi = 0, int(shares)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if mid * px + self._fee(bar, j, mid, px, rate) <= self.cash:
                    lo = mid
                else:
                    hi = mid - 1
            shares = float(lo)
        if shares > 0:
            fee = self._fee(bar, j, shares, px, rate)
            self.cash -= side * shares * px + fee
            self.costs_paid += fee
            self.used[j] = self.used.get(j, 0.0) + shares
        return shares

    def _buy(
        self, j: int, side: int, bar: int, px: float, amount: float, limit: float | None
    ) -> None:
        shares = self._order(j, side, bar, px, amount, limit)
        if shares == 0:
            return
        ps = self.pos[j]
        ps.adds += 1
        total = ps.shares + shares
        ps.entry_price = (ps.entry_price * ps.shares + px * shares) / total
        ps.shares = total
        self.open_trade[j].shares = total
        self.open_trade[j].entry_price = ps.entry_price

    def _open(
        self, j: int, side: int, bar: int, px: float, amount: float, limit: float | None
    ) -> None:
        shares = self._order(j, side, bar, px, amount, limit)
        if shares == 0:
            return
        self.pos[j] = Position(j, side, shares, px, bar)
        tr = Trade(
            self.p.symbols[j],
            "long" if side > 0 else "short",
            self.p.dates[bar],
            px,
            None,
            None,
            shares,
            None,
        )
        self.trades.append(tr)
        self.open_trade[j] = tr

    def _sell(self, j: int, bar: int, px: float, keep_trying: bool = True) -> None:
        ps = self.pos[j]
        shares = min(ps.shares, self._room(bar, j))
        if shares < ps.shares and keep_trying:
            ps.leaving = True
            self.slow_sales.add((j, ps.entry_bar))
        if shares <= 0:
            return
        rate = self.sell_cost if ps.side > 0 else self.buy_cost
        fee = self._fee(bar, j, shares, px, rate)
        self.used[j] = self.used.get(j, 0.0) + shares
        self.cash -= fee
        self.costs_paid += fee
        self._settle(j, bar, px, shares)

    def _settle(self, j: int, bar: int, px: float, shares: float | None = None) -> None:
        ps = self.pos[j]
        shares = ps.shares if shares is None else shares
        self.cash += ps.side * shares * px
        ps.shares -= shares
        ps.sold += shares
        ps.gross += shares * px
        if ps.shares > 0:
            return
        del self.pos[j]
        tr = self.open_trade.pop(j)
        tr.exit_date = self.p.dates[bar]
        tr.exit_price = ps.gross / ps.sold
        tr.shares = ps.sold
        tr.pnl = ps.side * (tr.exit_price / ps.entry_price - 1)

    def interest_day(self, bar: int) -> None:
        if bar == self.first or not (self.cash_rate or self.short_rate):
            return
        years = (self.p.dates[bar] - self.p.dates[bar - 1]).days / 365
        shorts = sum(
            ps.shares * self._last_price(bar - 1, j) for j, ps in self.pos.items() if ps.side < 0
        )
        earned = max(self.cash - shorts, 0.0) * self.cash_rate * years
        paid = shorts * self.short_rate * years
        self.cash += earned - paid
        self.interest += earned
        self.borrow_paid += paid

    def stopped_stocks(self, bar: int) -> None:
        """Mergers and delistings on their date, and stocks with no price for QUIET_DAYS."""
        for x in self.endings.get(bar, []):
            if x.symbol not in self.pos:
                continue
            if x.into is not None and self._swap(x, x.into, bar):
                continue
            self._end(x.symbol, bar, x.cash if x.into is None else None)
        if bar == 0:
            return
        gone = np.isnan(self.p.fields["close"][bar - 1])
        self.quiet = {j: self.quiet.get(j, 0) + 1 for j in self.pos if gone[j]}
        for j in [j for j, n in self.quiet.items() if n >= QUIET_DAYS]:
            self._end(j, bar, None)

    def _end(self, j: int, bar: int, payout: float | None) -> None:
        ps = self.pos[j]
        px = payout
        if px is None:
            px = self._last_price(bar - 1, j)
            if ps.side > 0:
                px *= 1 - self.delisting_loss
        self.ended.append(f"{self.p.symbols[j]} {self.p.dates[bar]} at {px:g}")
        self._settle(j, bar, px)

    def _swap(self, x: Ending, k: int, bar: int) -> bool:
        j = x.symbol
        ps = self.pos[j]
        px = self._last_price(bar - 1, k)
        other = self.pos.get(k)
        shares = ps.shares * x.ratio
        whole = float(math.floor(shares + 1e-9))
        if px <= 0 or whole == 0 or (other is not None and other.side != ps.side):
            return False
        old, new = self.p.symbols[j], self.p.symbols[k]
        self.ended.append(f"{old} {self.p.dates[bar]} became {new}")
        self.cash += ps.side * (max(shares - whole, 0.0) * px + ps.shares * (x.cash or 0.0))
        if other is not None:
            tr = self.open_trade.pop(j)
            ps.gross += ps.shares * self._last_price(bar - 1, j)
            ps.sold += ps.shares
            tr.exit_date, tr.exit_price = self.p.dates[bar], ps.gross / ps.sold
            tr.shares, tr.pnl = ps.sold, ps.side * (tr.exit_price / ps.entry_price - 1)
            total = other.shares + whole
            other.entry_price = (other.entry_price * other.shares + px * whole) / total
            other.shares = total
            self.open_trade[k].shares = total
            self.open_trade[k].entry_price = other.entry_price
            del self.pos[j]
            return True
        del self.pos[j]
        ps.symbol, ps.shares = k, whole
        ps.entry_price /= x.ratio
        ps.sold *= x.ratio
        self.pos[k] = ps
        tr = self.open_trade.pop(j)
        tr.symbol = f"{tr.symbol}>{new}"
        self.open_trade[k] = tr
        for orders in self.pending.values():
            orders[:] = [
                replace(o, symbol=k, limit=o.limit and o.limit / x.ratio)
                if o.symbol == j and o.kind != "enter"
                else o
                for o in orders
            ]
        return True

    def corporate_actions(self, bar: int) -> None:
        if bar not in self.action_days:
            return
        for j, ps in self.pos.items():
            r, s = self.ratio[bar, j], self.split[bar, j]
            if r == 1.0:
                continue
            before = self._last_price(bar - 1, j)
            dividend = before * (1 - s / r)
            self.cash += ps.side * ps.shares * dividend
            shares = ps.shares * s
            ps.shares = float(math.floor(shares + 1e-9))
            ps.sold *= s
            self.cash += ps.side * max(shares - ps.shares, 0.0) * (before - dividend) / s
            ps.entry_price /= r

    def run(self) -> Result:
        self.ev.position = {}
        self._weights: dict[int, FloatArr | None] = {}
        self._ranks: dict[int, FloatArr | None] = {}
        curve: list[float] = []
        dates: list[date] = []
        for bar in range(self.first, self.last + 1):
            self.used = {}
            self.interest_day(bar)
            self.stopped_stocks(bar)
            self.corporate_actions(bar)
            self.decide(bar, ("open",))
            self.fill(bar, "open")
            self.decide(bar, ("close",))
            self.fill(bar, "close")
            self.decide(bar, ("next_open", "next_close"))
            curve.append(self.equity(bar, "close"))
            dates.append(self.p.dates[bar])
        notes: list[str] = []
        if self.picked_by_name:
            notes.append(
                f"on {self.picked_by_name} day(s) more stocks qualified than free slots and "
                "`best by` gave them all the same score, so stocks were picked by name"
            )
        if self.too_small:
            notes.append(
                f"{self.too_small} buy(s) skipped: the money for the stock was less than one share"
            )
        if self.missed_buys:
            notes.append(f"{self.missed_buys} buy(s) dropped: the stock had no price that day")
        if self.waited:
            first = [f"{self.p.symbols[j]} {d}" for (j, _), d in list(self.waited.items())[:5]]
            notes.append(
                f"{len(self.waited)} sale(s) had no price on the day and waited for the next one: "
                + ", ".join(first)
                + (", ..." if len(self.waited) > 5 else "")
            )
        if self.limits_missed:
            notes.append(
                f"{self.limits_missed} of {self.limits_sent} orders with a limit never got their price"
            )
        if self.capped:
            notes.append(
                f"{self.capped} buy(s) cut down to {(self.limit or 0) * 100:g}% of usual daily volume"
            )
        if self.slow_sales:
            notes.append(f"{len(self.slow_sales)} sale(s) took more than one day to fill")
        if self.ended:
            more = ", ..." if len(self.ended) > 5 else ""
            notes.append(f"stopped trading while held: {', '.join(self.ended[:5])}{more}")
        if not self.short_rate and any(t.side == "short" for t in self.trades):
            notes.append("shorting is free here; add `short costs 8%` to charge a yearly rate")
        stuck = [
            self.p.symbols[j] for j in self.pos if math.isnan(self.p.fields["close"][self.last, j])
        ]
        if stuck:
            notes.append(f"still held with no price on the last day: {', '.join(stuck)}")
        return Result(
            dates,
            np.array(curve),
            self.trades,
            self.conflicts,
            notes,
            self.capital,
            self.costs_paid,
            self.interest,
            self.borrow_paid,
            self.p.days_a_year,
        )


def _side_of(action: str) -> int:
    if action.endswith("long"):
        return 1
    if action.endswith("short"):
        return -1
    return 0
