"""Run one strategy in NICK, vectorbt and Backtrader. Each gives (trades, daily value)."""

from __future__ import annotations

import warnings

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

import backtrader as bt
import vectorbt as vbt
from numba import njit
from strategies import SPECS, Spec, program
from vectorbt.portfolio import nb
from vectorbt.portfolio.enums import NoOrder

from nick.engine import Backtest
from nick.panel import Panel
from nick.parser import parse_one

CAPITAL = 1_000_000.0


def run_nick(name: str, p: Panel):
    r = Backtest(parse_one(program(name, SPECS[name].nick)), p, capital=CAPITAL).run()
    trades = [
        (t.symbol, t.side, t.entry_date, t.entry_price, t.shares, t.exit_date, t.exit_price)
        for t in r.trades
    ]
    return trades, r.equity


def frames(p: Panel) -> list[pd.DataFrame]:
    idx = pd.DatetimeIndex(p.dates)
    return [pd.DataFrame(p.fields[f], idx, p.symbols) for f in ("open", "high", "low", "close")]


@njit
def plan_nb(c, entry, leave, rank, weight, price, close, slots, side, hold, paid, day, money, lag):
    """Before each day's orders: which stocks to sell, then which to buy, and for how much."""
    i, k = c.i, c.group_len
    money[:] = 0.0
    held = np.zeros(k)
    out = np.zeros(k)
    for j in range(k):
        c.last_val_price[j] = price[i, j]
        if c.last_position[j] != 0:
            held[j] = 1
            px = close[i - lag, j]
            gone = leave[i, j]
            if hold[0] > 0 and i - lag - day[j] >= hold[0]:
                gone = True
            if hold[1] > 0 and (px < hold[1] * paid[j] or px / paid[j] - 1 > hold[2]):
                gone = True
            if gone:
                out[j], held[j] = 1, 0
    fresh = np.zeros(k)
    for j in range(k):
        if entry[i, j] and not held[j] and not out[j]:
            fresh[j] = 1
    free = slots - int(held.sum())
    order = np.argsort(-rank[i], kind="mergesort")
    picked = np.zeros(k)
    if fresh.sum() > free:
        for j in order:
            if fresh[j] and picked.sum() < free:
                picked[j] = 1
    else:
        picked = fresh
        order = np.arange(k)
    n = 0
    for j in range(k):
        if out[j]:
            c.call_seq_now[n] = j
            money[j] = -1.0
            n += 1
    group = held + picked
    total = (weight[i] * group).sum()
    for j in order:
        if picked[j]:
            c.call_seq_now[n] = j
            money[j] = weight[i, j] / total * group.sum() / slots
            n += 1
    for j in range(k):
        if not out[j] and not picked[j]:
            c.call_seq_now[n] = j
            n += 1
    value = np.full(1, np.nan)
    return (value,)


@njit
def order_nb(c, value, price, side, buy_cost, sell_cost, paid, day, money):
    i, j = c.i, c.col
    px = price[i, j]
    if money[j] == 0.0:
        return NoOrder
    if money[j] < 0:
        fee = sell_cost if side > 0 else buy_cost
        return nb.order_nb(size=-c.position_now, price=px, fees=fee)
    if np.isnan(value[0]):
        value[0] = c.cash_now
        for k in range(c.from_col, c.to_col):
            value[0] += c.last_position[k] * price[i, k]
    amount = money[j] * value[0]
    fee = buy_cost if side > 0 else sell_cost
    if side > 0:
        amount = min(amount, c.cash_now / (1 + fee))
    n = np.floor(amount / px + 1e-9)
    if n <= 0:
        return NoOrder
    paid[j], day[j] = px, i
    return nb.order_nb(size=n * side, price=px, fees=fee)


def run_vectorbt(name: str, p: Panel):
    s: Spec = SPECS[name]
    o, h, lo, c = frames(p)
    r = s.pandas(o, h, lo, c)
    lag = 0 if s.at_close else 1
    price = (c if s.at_close else o).to_numpy()
    entry = r.entry.shift(lag, fill_value=False).to_numpy(bool)
    leave = r.exit.shift(lag, fill_value=False).to_numpy(bool)
    ones = np.ones(price.shape)
    rank = ones if r.rank is None else r.rank.shift(lag).fillna(-1e18).to_numpy()
    weight = ones if r.weight is None else r.weight.shift(lag).fillna(0).to_numpy()
    n = price.shape[1]
    hold = np.array([s.hold.get(x, 0.0) for x in ("days", "stop", "target")])
    paid, day, money = np.zeros(n), np.zeros(n), np.zeros(n)
    pf = vbt.Portfolio.from_order_func(
        c,
        order_nb,
        price,
        s.side,
        s.buy_cost,
        s.sell_cost,
        paid,
        day,
        money,
        pre_segment_func_nb=plan_nb,
        pre_segment_args=(
            entry, leave, rank, weight, price, c.to_numpy(), s.slots, s.side, hold,
            paid, day, money, lag,
        ),
        group_by=np.zeros(n, dtype=int),
        cash_sharing=True,
        init_cash=CAPITAL,
        freq="1D",
    )  # fmt: skip
    t = pf.trades.records
    dates = p.dates
    trades = [
        (
            p.symbols[x.col],
            "long" if x.direction == 0 else "short",
            dates[x.entry_idx],
            x.entry_price,
            x.size,
            dates[x.exit_idx] if x.status == 1 else None,
            x.exit_price if x.status == 1 else None,
        )
        for x in t.itertuples()
    ]
    return trades, pf.value().to_numpy()


class TwoSided(bt.CommInfoBase):
    params = (
        ("buy", 0.0),
        ("sell", 0.0),
        ("stocklike", True),
        ("commtype", bt.CommInfoBase.COMM_PERC),
    )

    def _getcommission(self, size, price, pseudoexec):
        return abs(size) * price * (self.p.buy if size > 0 else self.p.sell)


def run_backtrader(name: str, p: Panel):
    s: Spec = SPECS[name]
    o, h, lo, c = frames(p)
    log: list = []
    cerebro = bt.Cerebro(stdstats=False, cheat_on_open=not s.at_close)
    for sym in p.symbols:
        df = pd.DataFrame({"open": o[sym], "high": h[sym], "low": lo[sym], "close": c[sym]})
        df["volume"] = 0
        if s.at_close:
            # an order at the close is only filled when another day follows
            df.loc[df.index[-1] + pd.Timedelta(days=1)] = [c[sym].iloc[-1]] * 4 + [0]
        cerebro.adddata(bt.feeds.PandasData(dataname=df), name=sym)
    cerebro.broker.setcash(CAPITAL)
    cerebro.broker.addcommissioninfo(TwoSided(buy=s.buy_cost, sell=s.sell_cost))
    if s.at_close:
        cerebro.broker.set_coc(True)
    cerebro.addstrategy(s.trader, spec=s, log=log)
    cerebro.addanalyzer(bt.analyzers.TimeReturn, _name="value", timeframe=bt.TimeFrame.NoTimeFrame)
    cerebro.run()
    trades: list = []
    live: dict = {}
    for sym, day, px, n in log:
        if sym in live:
            t = trades[live.pop(sym)]
            t[5], t[6] = day, px
        else:
            live[sym] = len(trades)
            trades.append([sym, "long" if n > 0 else "short", day, px, abs(n), None, None])
    return [tuple(t) for t in trades], np.array([cerebro.broker.getvalue()])
