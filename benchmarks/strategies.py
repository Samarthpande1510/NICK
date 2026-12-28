"""Clean strategies for tests 3 and 4: in NICK, in pandas for vectorbt, and in Backtrader's own style.

A pandas rule gives entry, exit and, where used, rank and weight, each on the day whose data decides.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import backtrader as bt
import numpy as np
import pandas as pd


@dataclass
class Rules:
    entry: pd.DataFrame
    exit: pd.DataFrame
    rank: pd.DataFrame | None = None
    weight: pd.DataFrame | None = None


@dataclass
class Spec:
    nick: str
    pandas: object
    trader: type
    slots: int
    buy_cost: float = 0.001
    sell_cost: float = 0.001
    at_close: bool = False
    side: int = 1
    hold: dict[str, float] = field(default_factory=dict)


NEXT = "execute_at price(next_open)"


def program(name: str, body: str) -> str:
    lines = "\n".join("    " + x.strip() for x in body.strip().splitlines())
    return f"universe u {{ NIFTY50_PIT }}\n\nstrategy {name} on u {{\n{lines}\n}}\n"


def crossed_up(a: pd.DataFrame, b: pd.DataFrame) -> pd.DataFrame:
    return (a > b) & (a.shift(1) <= b.shift(1))


def sma(x: pd.DataFrame, n: int) -> pd.DataFrame:
    return x.rolling(n).mean()


def wilder_rsi(close: pd.DataFrame, n: int) -> pd.DataFrame:
    d = close.diff().to_numpy()
    up, down = np.maximum(d, 0), np.maximum(-d, 0)
    out = np.full(d.shape, np.nan)
    g, lo = up[1 : n + 1].mean(axis=0), down[1 : n + 1].mean(axis=0)
    out[n] = 100 - 100 / (1 + g / lo)
    for t in range(n + 1, len(d)):
        g, lo = (g * (n - 1) + up[t]) / n, (lo * (n - 1) + down[t]) / n
        out[t] = 100 - 100 / (1 + g / lo)
    return pd.DataFrame(out, close.index, close.columns)


class Base(bt.Strategy):
    """Shared money rules. A strategy only says what it wants for each stock."""

    params = (("spec", None), ("log", None))

    def setup(self, d):
        return {}

    def enter(self, d, i):
        raise NotImplementedError

    def leave(self, d, i):
        return False

    def rank(self, d, i):
        return 0.0

    def weight(self, d, i):
        return 1.0

    def __init__(self):
        self.i = {d: self.setup(d) for d in self.datas}
        self.bought = {}

    # When next_open runs, prices are already on today's bar but indicators are still on yesterday's.
    now = 0

    def next_open(self):
        if not self.p.spec.at_close:
            self.trade(-1, lambda d: d.open[0])

    # Backtrader waits until every indicator has a value. NICK trades as soon as the rule itself does.
    def prenext_open(self):
        self.next_open()

    def next(self):
        if self.p.spec.at_close and len(self) < self.data.buflen():
            self.trade(0, lambda d: d.close[0])

    def trade(self, ago, price):
        s = self.p.spec
        self.ago = ago
        wants = [d for d in self.datas if len(d) + ago > 0 and self.enter(d, self.i[d])]
        cash = self.broker.getcash()
        held = {d: self.getposition(d).size for d in self.datas}
        held = {d: n for d, n in held.items() if n}
        for d in list(held):
            n = held[d]
            if self.leave(d, self.i[d]):
                if d in wants:
                    wants.remove(d)
                self.close(d)
                cash += n * price(d) - abs(n) * price(d) * (s.sell_cost if n > 0 else s.buy_cost)
                del held[d]
        fresh = [d for d in wants if d not in held]
        free = s.slots - len(held)
        if len(fresh) > free:
            score = {d: self.rank(d, self.i[d]) for d in fresh}
            fresh.sort(key=lambda d: (np.isnan(score[d]), -np.nan_to_num(score[d]), d._name))
            fresh = fresh[:free]
        equity = cash + sum(n * price(d) for d, n in held.items())
        group = [*held, *fresh]
        total = sum(self.weight(d, self.i[d]) for d in group)
        for d in fresh:
            money = equity * self.weight(d, self.i[d]) / total * len(group) / s.slots
            rate = s.buy_cost if s.side > 0 else s.sell_cost
            if s.side > 0:
                money = min(money, cash / (1 + rate))
            n = int(money / price(d) + 1e-9)
            if n:
                (self.buy if s.side > 0 else self.sell)(d, size=n)
                cash -= n * price(d) * (s.side + rate)
                self.bought[d] = (price(d), len(d) - 1)

    def notify_order(self, order):
        if order.status == order.Completed:
            e = order.executed
            self.p.log.append((order.data._name, bt.num2date(e.dt).date(), e.price, e.size))
        elif order.status in (order.Margin, order.Rejected):
            raise RuntimeError("order refused")


class SmaCross(Base):
    def setup(self, d):
        return bt.ind.CrossOver(bt.ind.SMA(d, period=10), bt.ind.SMA(d, period=30))

    def enter(self, d, i):
        return i[self.now] > 0

    def leave(self, d, i):
        return i[self.now] < 0


class ZScore(Base):
    def setup(self, d):
        return bt.ind.SMA(d, period=20)

    def z(self, d, mean):
        x = np.array(d.close.get(ago=self.ago, size=20))
        return (x[-1] - x.mean()) / x.std(ddof=1) if len(x) == 20 else np.nan

    def enter(self, d, i):
        return self.z(d, i) < -1.5

    def leave(self, d, i):
        return self.z(d, i) > 0


class TopMomentum(Base):
    def setup(self, d):
        return bt.ind.ROC(d.close, period=60)

    def place(self, d):
        r = self.i[d][self.now]
        return sum(self.i[x][self.now] > r for x in self.datas) if not np.isnan(r) else 999

    def enter(self, d, i):
        return self.place(d) < 3

    def leave(self, d, i):
        return self.place(d) >= 5


class Rsi(Base):
    def setup(self, d):
        return bt.ind.RSI(d.close, period=14)

    def enter(self, d, i):
        return i[self.now] < 35

    def leave(self, d, i):
        return i[self.now] > 60


class Breakout(Base):
    def setup(self, d):
        return bt.ind.Highest(d.high(-1), period=20)

    def enter(self, d, i):
        return d.close[self.ago] > i[self.now]

    def leave(self, d, i):
        return len(d) - 1 + self.ago - self.bought[d][1] >= 10


class StopLoss(Base):
    def setup(self, d):
        return bt.ind.SMA(d, period=10), bt.ind.Momentum(d.close, period=20)

    def enter(self, d, i):
        a = self.ago
        return d.close[a] > i[0][self.now] and d.close[a - 1] <= i[0][self.now - 1]

    def leave(self, d, i):
        c, (paid, day) = d.close[self.ago], self.bought[d]
        return c < 0.95 * paid or c / paid - 1 > 0.1 or len(d) - 1 + self.ago - day >= 40

    def rank(self, d, i):
        return i[1][self.now]


class ShortHigh(Base):
    def setup(self, d):
        return bt.ind.SMA(d, period=20)

    def enter(self, d, i):
        return d.close[self.ago] > 1.06 * i[self.now]

    def leave(self, d, i):
        return d.close[self.ago] < i[self.now]


class Calm(Base):
    def setup(self, d):
        return bt.ind.SMA(d, period=30)

    def weight(self, d, i):
        c = np.array(d.close.get(ago=self.ago, size=21))
        return 1 / (c[1:] / c[:-1] - 1).std(ddof=1)

    def enter(self, d, i):
        return d.close[self.ago] > i[self.now]

    def leave(self, d, i):
        return d.close[self.ago] < i[self.now]


class GapAtClose(Base):
    def setup(self, d):
        return d.open / d.close(-1)

    def enter(self, d, i):
        return i[self.now] < 0.99

    def leave(self, d, i):
        return i[self.now] > 1.005


def never(x: pd.DataFrame) -> pd.DataFrame:
    return x.astype(bool) & False


def zscore(c: pd.DataFrame) -> pd.DataFrame:
    return (c - sma(c, 20)) / c.rolling(20).std()


def place(c: pd.DataFrame) -> pd.DataFrame:
    return (c / c.shift(60)).rank(axis=1, ascending=False)


SPECS = {
    "sma_cross": Spec(
        f"""signal fast = sma(close, 10)
        signal slow = sma(close, 30)
        entry long when crosses_above(fast, slow) {NEXT}
        exit when crosses_below(fast, slow) {NEXT}
        allocate 10 stocks equally best by 1
        assume {{ cost 0.1% cash earns 0% }}""",
        lambda o, h, lo, c: Rules(
            crossed_up(sma(c, 10), sma(c, 30)), crossed_up(sma(c, 30), sma(c, 10))
        ),
        SmaCross,
        10,
    ),
    "zscore": Spec(
        f"""signal z = rolling_zscore(close, 20)
        entry long when z < -1.5 {NEXT}
        exit when z > 0 {NEXT}
        allocate 10 stocks equally best by 1
        assume {{ cost 0.1% cash earns 0% }}""",
        lambda o, h, lo, c: Rules(zscore(c) < -1.5, zscore(c) > 0),
        ZScore,
        10,
    ),
    "top_momentum": Spec(
        f"""signal r = returns(close, 60)
        entry long when top(r, 3) {NEXT}
        exit when not top(r, 5) {NEXT}
        allocate 5 stocks equally best by 1
        assume {{ cost 0.1% cash earns 0% }}""",
        lambda o, h, lo, c: Rules(place(c) <= 3, place(c) > 5),
        TopMomentum,
        5,
    ),
    "rsi": Spec(
        f"""signal r = relative_strength_index(close, 14)
        entry long when r < 35 {NEXT}
        exit when r > 60 {NEXT}
        allocate 10 stocks equally best by 1
        assume {{ cost 0.1% cash earns 0% }}""",
        lambda o, h, lo, c: Rules(wilder_rsi(c, 14) < 35, wilder_rsi(c, 14) > 60),
        Rsi,
        10,
    ),
    "breakout_10_days": Spec(
        f"""entry long when close > rolling_max(high[1], 20) {NEXT}
        exit when bars_held >= 10 {NEXT}
        on conflict exit
        allocate 10 stocks equally best by 1
        assume {{ cost 0.1% cash earns 0% }}""",
        lambda o, h, lo, c: Rules(c > h.shift(1).rolling(20).max(), never(c)),
        Breakout,
        10,
        hold={"days": 10},
    ),
    "stop_loss": Spec(
        f"""entry long when crosses_above(close, sma(close, 10)) {NEXT}
        rule_when_holding (entry_price, bars_held, pnl) {{
        exit long when close < 0.95 * entry_price {NEXT}
        exit long when pnl > 0.1 {NEXT}
        exit long when bars_held >= 40 {NEXT}
        }}
        on conflict exit
        allocate 4 stocks equally best by momentum(close, 20)
        assume {{ cost brokerage 0.03% cost stt 0.1% on sell cash earns 0% }}""",
        lambda o, h, lo, c: Rules(crossed_up(c, sma(c, 10)), never(c), rank=c - c.shift(20)),
        StopLoss,
        4,
        0.0003,
        0.0013,
        hold={"days": 40, "stop": 0.95, "target": 0.1},
    ),
    "short_the_high": Spec(
        f"""entry short when close > 1.06 * sma(close, 20) {NEXT}
        exit short when close < sma(close, 20) {NEXT}
        allocate 10 stocks equally best by 1
        assume {{ cost brokerage 0.03% cost stt 0.1% on sell cash earns 0% }}""",
        lambda o, h, lo, c: Rules(c > 1.06 * sma(c, 20), c < sma(c, 20)),
        ShortHigh,
        10,
        0.0003,
        0.0013,
        side=-1,
    ),
    "calm_stocks": Spec(
        f"""signal volatility = rolling_std(returns(close, 1), 20)
        entry long when close > sma(close, 30) {NEXT}
        exit when close < sma(close, 30) {NEXT}
        allocate 10 stocks by inverse_volatility(volatility) best by 1
        assume {{ cost 0.1% cash earns 0% }}""",
        lambda o, h, lo, c: Rules(
            c > sma(c, 30), c < sma(c, 30), weight=1 / c.pct_change().rolling(20).std()
        ),
        Calm,
        10,
    ),
    "gap_at_the_close": Spec(
        """entry long when open < 0.99 * close[1] execute_at price(close)
        exit when open > 1.005 * close[1] execute_at price(close)
        allocate 10 stocks equally best by 1
        assume { cost 0.1% cash earns 0% }""",
        lambda o, h, lo, c: Rules(o < 0.99 * c.shift(1), o > 1.005 * c.shift(1)),
        GapAtClose,
        10,
        at_close=True,
    ),
}
