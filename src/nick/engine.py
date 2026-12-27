"""Backtest engine: turns rule decisions into trades, positions and an equity curve."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date

import numpy as np

from nick import ast as A
from nick.avail import ExecEvent
from nick.catalog import Environment
from nick.evaluator import Evaluator
from nick.panel import BoolArr, FloatArr, Panel

TRADING_DAYS = 252


@dataclass
class Position:
    symbol: int
    side: int
    shares: float
    entry_price: float
    entry_bar: int
    adds: int = 0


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

    @property
    def ok(self) -> bool:
        return not self.conflicts

    def metrics(self) -> dict[str, float]:
        eq = self.equity
        if len(eq) < 2 or eq[0] <= 0:
            return {}
        rets = eq[1:] / eq[:-1] - 1
        years = len(rets) / TRADING_DAYS
        total = eq[-1] / eq[0] - 1
        cagr = (eq[-1] / eq[0]) ** (1 / years) - 1 if years > 0 and eq[-1] > 0 else math.nan
        vol = float(np.std(rets, ddof=1) * math.sqrt(TRADING_DAYS)) if len(rets) > 1 else math.nan
        mean = float(np.mean(rets) * TRADING_DAYS)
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
        self.ev = Evaluator(strategy, panel, env)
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
        adds = strategy.of_type(A.AddUpTo)
        self.max_adds = int(self.ev._const(adds[0].times)) if adds else 0
        conflict = strategy.of_type(A.OnConflict)
        self.winner = conflict[0].winner if conflict else None
        self.buy_cost = sum(c.fraction for c in strategy.of_type(A.Cost) if c.side != "sell")
        self.sell_cost = sum(c.fraction for c in strategy.of_type(A.Cost) if c.side != "buy")
        self.rules = strategy.of_type(A.Rule)
        self.ratio = np.ones((self.T, self.S))
        self.split = np.ones((self.T, self.S))
        for a in panel.actions:
            if 0 <= a.ex_bar < self.T:
                self.ratio[a.ex_bar, a.symbol] *= a.ratio
                self.split[a.ex_bar, a.symbol] *= a.ratio if a.split is None else a.split
        self.cash = capital
        self.pos: dict[int, Position] = {}
        self.trades: list[Trade] = []
        self.open_trade: dict[int, Trade] = {}
        self.conflicts: list[Conflict] = []
        self.costs_paid = 0.0
        self.picked_by_name = 0
        self.missed_buys = 0
        self.too_small = 0
        self.waited: dict[tuple[int, int], date] = {}
        self.pending: dict[tuple[int, str], list[tuple[str, int, int, int]]] = {}

    def price(self, bar: int, phase: str) -> FloatArr:
        px: FloatArr = self.p.fields["open" if phase == "open" else "close"][bar]
        return px

    def equity(self, bar: int, phase: str) -> float:
        px = self.price(bar, phase)
        value = self.cash
        for j, ps in self.pos.items():
            v = px[j]
            if math.isnan(v):
                v = self._last_price(bar, j)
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
        self.position_values(t)
        fires: list[tuple[A.Rule, BoolArr]] = []
        for r in rules:
            c = np.nan_to_num(self.ev.value(r.cond, t)) > 0.5
            if r.action.startswith("enter"):
                c = c & self.ev.member(t).astype(bool)
            fires.append((r, c))
        for j in range(self.S):
            entries = [r for r, c in fires if c[j] and r.action.startswith("enter")]
            exits = [r for r, c in fires if c[j] and r.action.startswith("exit")]
            for e in entries:
                side = e.action.removeprefix("enter_")
                clash = [x for x in exits if x.action in ("exit", f"exit_{side}")]
                if clash:
                    if self.winner is None:
                        self.conflicts.append(Conflict(self.p.dates[t], self.p.symbols[j]))
                        entries = [x for x in entries if x is not e]
                    elif self.winner == "exit":
                        entries = [x for x in entries if x is not e]
                    else:
                        exits = [x for x in exits if x not in clash]
            for r in exits:
                self._queue(t, r.event, ("exit", j, _side_of(r.action)))
            for r in entries:
                self._queue(t, r.event, ("enter", j, _side_of(r.action)))
        if t not in self._weights:
            self._weights[t] = self.ev.value(self.weight, t) if self.weight is not None else None
            self._ranks[t] = self.ev.value(self.best, t) if self.best is not None else None

    def _queue(self, t: int, ev: ExecEvent, order: tuple[str, int, int]) -> None:
        bar = t + 1 if ev.keyword.startswith("next") else t
        phase = "open" if ev.keyword.endswith("open") else "close"
        if bar > self.last:
            return
        self.pending.setdefault((bar, phase), []).append((*order, t))

    def fill(self, bar: int, phase: str) -> None:
        orders = self.pending.pop((bar, phase), [])
        if not orders:
            return
        px = self.price(bar, phase)
        seen: set[tuple[int, int]] = set()
        for kind, j, side, t in orders:
            if kind != "exit" or (j, side) in seen:
                continue
            seen.add((j, side))
            ps = self.pos.get(j)
            if ps is None or (side != 0 and ps.side != side):
                continue
            if math.isnan(px[j]):
                self.waited.setdefault((j, ps.entry_bar), self.p.dates[bar])
                if bar < self.last:
                    self.pending.setdefault((bar + 1, phase), []).append((kind, j, side, t))
                continue
            self._close(j, bar, px[j])
        new: list[tuple[int, int, int]] = []
        for kind, j, side, t in orders:
            if kind != "enter" or any(n[0] == j for n in new):
                continue
            new.append((j, side, t))
        adds = [n for n in new if n[0] in self.pos]
        fresh = [n for n in new if n[0] not in self.pos]
        self.missed_buys += sum(1 for n in fresh if math.isnan(px[n[0]]))
        fresh = [n for n in fresh if not math.isnan(px[n[0]])]
        free = self.slots - len(self.pos)
        if len(fresh) > free:
            fresh = self._pick(fresh, max(free, 0))
        equity = self.equity(bar, phase)
        held = list(self.pos)
        for j, side, t in adds:
            ps = self.pos[j]
            if ps.side == side and ps.adds < self.max_adds and not math.isnan(px[j]):
                self._buy(
                    j, side, bar, px[j], self._amount(equity, j, t, held + [n[0] for n in fresh])
                )
        for j, side, t in fresh:
            amount = self._amount(equity, j, t, held + [n[0] for n in fresh])
            self._open(j, side, bar, px[j], amount)

    def _pick(self, cands: list[tuple[int, int, int]], n: int) -> list[tuple[int, int, int]]:
        if n == 0:
            return []
        t = cands[0][2]
        rank = self._ranks.get(t)
        if rank is None:
            self.picked_by_name += 1
            return sorted(cands, key=lambda c: self.p.symbols[c[0]])[:n]
        return sorted(
            cands,
            key=lambda c: (
                math.isnan(rank[c[0]]),
                -np.nan_to_num(rank[c[0]]),
                self.p.symbols[c[0]],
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

    def _buy(self, j: int, side: int, bar: int, px: float, amount: float) -> None:
        cost_rate = self.buy_cost if side > 0 else self.sell_cost
        if side > 0:
            amount = min(amount, self.cash / (1 + cost_rate))
        shares = self._whole(amount, px)
        if shares == 0:
            return
        amount = shares * px
        fee = amount * cost_rate
        self.cash -= side * amount + fee
        self.costs_paid += fee
        ps = self.pos[j]
        ps.adds += 1
        total = ps.shares + shares
        ps.entry_price = (ps.entry_price * ps.shares + px * shares) / total
        ps.shares = total
        self.open_trade[j].shares = total
        self.open_trade[j].entry_price = ps.entry_price

    def _open(self, j: int, side: int, bar: int, px: float, amount: float) -> None:
        cost_rate = self.buy_cost if side > 0 else self.sell_cost
        if side > 0:
            amount = min(amount, self.cash / (1 + cost_rate))
        shares = self._whole(amount, px)
        if shares == 0:
            return
        amount = shares * px
        fee = amount * cost_rate
        self.cash -= side * amount + fee
        self.costs_paid += fee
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

    def _close(self, j: int, bar: int, px: float) -> None:
        ps = self.pos.pop(j)
        value = ps.shares * px
        cost_rate = self.sell_cost if ps.side > 0 else self.buy_cost
        fee = value * cost_rate
        self.cash += ps.side * value - fee
        self.costs_paid += fee
        tr = self.open_trade.pop(j)
        tr.exit_date = self.p.dates[bar]
        tr.exit_price = px
        tr.shares = ps.shares
        tr.pnl = ps.side * (px / ps.entry_price - 1)

    def corporate_actions(self, bar: int) -> None:
        for j, ps in self.pos.items():
            r, s = self.ratio[bar, j], self.split[bar, j]
            if r == 1.0:
                continue
            before = self._last_price(bar - 1, j)
            dividend = before * (1 - s / r)
            self.cash += ps.side * ps.shares * dividend
            shares = ps.shares * s
            ps.shares = float(math.floor(shares + 1e-9))
            self.cash += ps.side * max(shares - ps.shares, 0.0) * (before - dividend) / s
            ps.entry_price /= r

    def run(self) -> Result:
        self.ev.position = {}
        self._weights: dict[int, FloatArr | None] = {}
        self._ranks: dict[int, FloatArr | None] = {}
        curve: list[float] = []
        dates: list[date] = []
        for bar in range(self.first, self.last + 1):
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
                f"on {self.picked_by_name} day(s) more stocks qualified than free slots and there "
                "is no `best by`, so stocks were picked by name"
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
        )


def _side_of(action: str) -> int:
    if action.endswith("long"):
        return 1
    if action.endswith("short"):
        return -1
    return 0
