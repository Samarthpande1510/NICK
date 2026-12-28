"""Look-ahead mistakes other people published, each in pandas and in NICK, with the mistake and fixed.

Every pandas rule returns Signals: `entry` and `exit` are true on the row whose data decides, `lag`
says how many rows later the order fills, and `price` which price it fills at.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd

EXIT = "exit when dropping(close, 3) execute_at price(next_open)"
GH = "https://github.com"
INFIGRESS = "https://dev.to/infigress/look-ahead-bias-in-python-backtests-one-missing-shift-2oi"
FREQTRADE = f"{GH}/freqtrade/freqtrade/blob/develop/docs/strategy-customization.md"
MARKETCALLS = (
    "https://www.marketcalls.in/machine-learning/"
    "understanding-look-ahead-bias-and-how-to-avoid-it-in-trading-strategies.html"
)
OPTALGO = "https://optalgo.com/en/guides/lookahead-bias-examples"
PRAKASH = (
    "https://dev.to/prakashjha_quant/"
    "look-ahead-bias-in-backtesting-5-leaks-in-python-and-a-20-line-helper-daj"
)
PATTERNSMART = (
    "https://patternsmart.com/wp/how-to-avoid-look-ahead-bias-when-coding-trading-indicators/"
)
TEMPORALCV = "https://temporalcv.readthedocs.io/en/latest/guide/common_pitfalls.html"
STOCKSCREEN = "https://www.stockscreen.uk/academy/backtesting/lookahead-bias-in-backtesting"
TRADEVO = (
    "https://dev.to/tradevodata/"
    "how-to-detect-lookahead-bias-in-a-backtest-a-practical-checklist-2cb6"
)
REFERENTIAL = "https://referentiallabs.com/blog/backtest-bias-taxonomy/"


@dataclass
class Market:
    open: pd.DataFrame
    high: pd.DataFrame
    low: pd.DataFrame
    close: pd.DataFrame
    volume: pd.DataFrame
    adj_close: pd.DataFrame
    member: pd.DataFrame
    filings: pd.DataFrame

    def cut(self, n: int) -> Market:
        """The first n rows, as a file downloaded today would have them."""
        last = self.close.index[n - 1]
        return Market(
            *(getattr(self, f).iloc[:n] for f in ("open", "high", "low", "close", "volume")),
            self.adj_close.iloc[:n],
            self.member,
            self.filings[self.filings["period_end"] <= last],
        )


@dataclass
class Signals:
    entry: pd.DataFrame
    exit: pd.DataFrame
    lag: int = 1
    price: str = "open"
    exit_lag: int = 1
    exit_price: str = "open"
    short: bool = False
    size: pd.DataFrame | None = None


@dataclass(frozen=True)
class Case:
    name: str
    kind: str
    mistake: str
    sources: tuple[str, ...]
    leaky: str
    fixed: str
    leaky_py: Callable[[Market], Signals]
    fixed_py: Callable[[Market], Signals]
    universe: tuple[str, str] = ("NIFTY50_PIT", "NIFTY50_PIT")

    def nick(self, which: str) -> str:
        body = self.leaky if which == "leaky" else self.fixed
        base = self.universe[0 if which == "leaky" else 1]
        if "exit " not in body:
            body += "\n" + EXIT
        if "allocate" not in body:
            body += "\nallocate 4 stocks equally"
        body = re.sub(r"(allocate .*)", r"\1 best by 1", body)
        body += "\nassume { cost 0% cash earns 0% }"
        body = "\n".join("    " + line.strip() for line in body.strip().splitlines())
        return f"universe u {{ {base} }}\n\nstrategy {self.name} on u {{\n{body}\n}}\n"


def out(d: Market) -> pd.DataFrame:
    return d.close.diff().lt(0).rolling(3).sum().eq(3)


def rule(cond: Callable[[Market], pd.DataFrame], lag: int = 1, price: str = "open", **kw: bool):
    return lambda d: Signals(cond(d), out(d), lag, price, **kw)


def sma(x: pd.DataFrame, n: int, center: bool = False) -> pd.DataFrame:
    return x.rolling(n, center=center).mean()


def ret(d: Market) -> pd.DataFrame:
    return d.close.pct_change(fill_method=None)


def candle(d: Market) -> pd.DataFrame:
    body = d.open - d.close
    return (body > 0) & (d.high - d.open > body)


def star_leaky(d: Market) -> pd.DataFrame:
    return candle(d) & (d.high.shift(-1) <= d.high) & (d.close.shift(-1) <= d.close)


def star_fixed(d: Market) -> pd.DataFrame:
    c = candle(d).shift(1, fill_value=False)
    return c & (d.high <= d.high.shift(1)) & (d.close <= d.close.shift(1))


def sized(size: Callable[[Market], pd.DataFrame]) -> Callable[[Market], Signals]:
    return lambda d: Signals(d.close.diff(10) > 0, out(d), size=size(d))


def vol_ratio(d: Market) -> pd.DataFrame:
    r = (d.high - d.low) / d.open
    return sma(r, 5) / sma(r, 20)


def next_candle_exit(d: Market) -> Signals:
    return Signals(d.close.diff() > 0, d.close.shift(-1) <= d.close, exit_lag=0, exit_price="close")


def last_candle_exit(d: Market) -> Signals:
    return Signals(d.close.diff(5) > 0, d.close <= d.close.shift(1))


def higher_timeframe(x: pd.DataFrame, freq: str, how: str, start: bool) -> pd.DataFrame:
    period = x.index.to_period(freq)
    if start:
        return x.groupby(period).transform(how)
    done = x.groupby(period).agg(how)
    ends = pd.Series(x.index, index=x.index).groupby(period).max()
    done.index = pd.DatetimeIndex(ends)
    if period[-1] == (x.index[-1] + pd.offsets.BDay(1)).to_period(freq):
        done = done.iloc[:-1]
    return done.reindex(x.index).ffill()


def vol10(d: Market) -> pd.DataFrame:
    return ret(d).rolling(10).std()


def eps(d: Market, on: str, col: str) -> pd.DataFrame:
    f = d.filings.sort_values([on, "report_date"])
    wide = f.pivot_table(index=on, columns="symbol", values=col, aggfunc="last")
    idx = d.close.index.union(wide.index)
    wide = wide.reindex(idx).ffill().reindex(d.close.index)
    if on == "report_date":
        wide = wide.shift(1)
    return wide.reindex(columns=d.close.columns)


def members(d: Market, today: bool) -> pd.DataFrame:
    if today:
        return d.close.notna() & d.member.iloc[-1].astype(bool)
    return d.member.reindex(d.close.index).astype(bool)


CASES = [
    Case(
        "shooting_star",
        "future bar",
        "The pattern needs the next day's high and close, but the short is opened at today's close.",
        (f"{GH}/je-suis-tm/quant-trading/issues/69",),
        """signal body = open - close
        signal star = if(body > 0 and high - open > body, 1, 0)
        entry short when star > 0 and high[-1] <= high and close[-1] <= close execute_at price(close)""",
        """signal body = open - close
        signal star = if(body > 0 and high - open > body, 1, 0)
        entry short when star[1] > 0 and high <= high[1] and close <= close[1] execute_at price(next_open)""",
        rule(star_leaky, 0, "close", short=True),
        rule(star_fixed, short=True),
    ),
    Case(
        "mean_of_the_file",
        "whole history",
        "The candle body is compared with the average over the whole file.",
        (f"{GH}/je-suis-tm/quant-trading/issues/69", FREQTRADE),
        "entry long when open - close > mean(open - close) execute_at price(next_open)",
        "entry long when open - close > expanding_mean(open - close) execute_at price(next_open)",
        rule(lambda d: d.open - d.close > (d.open - d.close).mean()),
        rule(lambda d: d.open - d.close > (d.open - d.close).expanding().mean()),
    ),
    Case(
        "size_by_highest_price",
        "position size",
        "The number of shares depends on the highest price of the whole backtest.",
        (f"{GH}/je-suis-tm/quant-trading/issues/67",),
        """entry long when momentum(close, 10) > 0 execute_at price(next_open)
        allocate 4 stocks by 1 / quantile(close, 1)""",
        """entry long when momentum(close, 10) > 0 execute_at price(next_open)
        allocate 4 stocks by 1 / cummax(close)""",
        sized(lambda d: d.close * 0 + 1 / d.close.max()),
        sized(lambda d: 1 / d.close.cummax()),
    ),
    Case(
        "whole_history_zscore",
        "whole history",
        "Prices are normalised with the mean and standard deviation of the full data set.",
        (
            f"{GH}/jinglescode/time-series-forecasting-pytorch/issues/19",
            f"{GH}/Naser-66/cvx-xom-pairs-trading/issues/1",
            INFIGRESS,
            OPTALGO,
            PRAKASH,
            "https://www.mql5.com/en/blogs/post/777715",
        ),
        "entry long when zscore(close) < -1 execute_at price(next_open)",
        "entry long when expanding_zscore(close) < -1 execute_at price(next_open)",
        rule(lambda d: (d.close - d.close.mean()) / d.close.std() < -1),
        rule(lambda d: (d.close - d.close.expanding().mean()) / d.close.expanding().std() < -1),
    ),
    Case(
        "close_signal_filled_at_open",
        "same bar",
        "The signal uses the day's close, but the trade fills at the same day's open.",
        (
            INFIGRESS,
            "https://dev.to/mattleeee/the-lookahead-bias-that-faked-a-1702-backtest-340b",
            f"{GH}/pythonlessons/RL-Bitcoin-trading-bot/issues/15",
            PRAKASH,
            PATTERNSMART,
        ),
        "entry long when close > sma(close, 20) execute_at price(open)",
        "entry long when close > sma(close, 20) execute_at price(next_open)",
        rule(lambda d: d.close > sma(d.close, 20), 0),
        rule(lambda d: d.close > sma(d.close, 20)),
    ),
    Case(
        "exit_on_next_candle",
        "future bar",
        "The position is closed at today's close because the next candle turns down.",
        (
            (
                f"{GH}/johnson70630/Cryptocurrency-Trading-Strategy-Using-LSTM-for-Predicting-"
                "Profitable-Periods/issues/1"
            ),
        ),
        """entry long when close > close[1] execute_at price(next_open)
        exit when close[-1] <= close execute_at price(close)
        on conflict exit""",
        """entry long when momentum(close, 5) > 0 execute_at price(next_open)
        exit when close <= close[1] execute_at price(next_open)
        on conflict exit""",
        next_candle_exit,
        last_candle_exit,
    ),
    Case(
        "todays_range_at_the_open",
        "same bar",
        "A volatility filter uses the full day's high and low for a trade earlier that day.",
        (
            f"{GH}/sam-bateman/trading-orb/issues/6",
            (
                "https://datadriveninvestor.com/articles/"
                "backtesting-lies-how-look-ahead-bias-makes-broken-trading-bots-look-like-holy-grails"
            ),
        ),
        """signal day_range = (high - low) / open
        signal ratio = sma(day_range, 5) / sma(day_range, 20)
        entry long when ratio > 1 execute_at price(open)""",
        """signal day_range = (high - low) / open
        signal ratio = sma(day_range, 5) / sma(day_range, 20)
        entry long when ratio[1] > 1 execute_at price(open)""",
        rule(lambda d: vol_ratio(d) > 1, 0),
        rule(lambda d: vol_ratio(d) > 1),
    ),
    Case(
        "backfilled_atr",
        "back-fill",
        "The first values of the average range are filled with a later value.",
        (f"{GH}/kernc/backtesting.py/issues/963", STOCKSCREEN),
        """signal atr = bfill(sma(high - low, 20))
        entry long when close > close[1] + 0.2 * atr execute_at price(next_open)""",
        """signal atr = sma(high - low, 20)
        entry long when close > close[1] + 0.2 * atr execute_at price(next_open)""",
        rule(lambda d: d.close > d.close.shift(1) + 0.2 * sma(d.high - d.low, 20).bfill()),
        rule(lambda d: d.close > d.close.shift(1) + 0.2 * sma(d.high - d.low, 20)),
    ),
    Case(
        "filled_at_the_signal_close",
        "same bar",
        "The signal needs the closing price and the trade is booked at that same price.",
        (INFIGRESS, OPTALGO, MARKETCALLS, REFERENTIAL, TEMPORALCV),
        "entry long when crosses_above(close, sma(close, 20)) execute_at price(close)",
        "entry long when crosses_above(close, sma(close, 20)) execute_at price(next_open)",
        rule(
            lambda d: (
                (d.close > sma(d.close, 20)) & (d.close.shift(1) <= sma(d.close, 20).shift(1))
            ),
            0,
            "close",
        ),
        rule(
            lambda d: (d.close > sma(d.close, 20)) & (d.close.shift(1) <= sma(d.close, 20).shift(1))
        ),
    ),
    Case(
        "centered_average",
        "centered window",
        "A centered moving average includes days after today.",
        (INFIGRESS, OPTALGO, PRAKASH, TEMPORALCV),
        "entry long when close > sma(close, 21, center = true) execute_at price(next_open)",
        "entry long when close > sma(close, 21) execute_at price(next_open)",
        rule(lambda d: d.close > sma(d.close, 21, center=True)),
        rule(lambda d: d.close > sma(d.close, 21)),
    ),
    Case(
        "tomorrows_return",
        "future bar",
        "A negative shift puts the next day's price in today's row.",
        (FREQTRADE, INFIGRESS, OPTALGO, MARKETCALLS, PATTERNSMART),
        "entry long when close[-1] > close execute_at price(next_open)",
        "entry long when close > close[1] execute_at price(next_open)",
        rule(lambda d: d.close.shift(-1) > d.close),
        rule(lambda d: d.close > d.close.shift(1)),
    ),
    Case(
        "gap_traded_at_the_open",
        "same bar",
        "The gap is measured with today's open and the trade fills at that same open.",
        (INFIGRESS,),
        "entry long when open > close[1] execute_at price(open)",
        "entry long when open > close[1] execute_at price(close)",
        rule(lambda d: d.open > d.close.shift(1), 0),
        rule(lambda d: d.open > d.close.shift(1), 0, "close"),
    ),
    Case(
        "adjusted_price_level",
        "data as of today",
        "A price level is tested on prices rescaled for later splits and dividends.",
        (INFIGRESS, STOCKSCREEN),
        "entry long when adj_close > 60 execute_at price(next_open)",
        "entry long when close > 60 execute_at price(next_open)",
        rule(lambda d: d.adj_close > 60),
        rule(lambda d: d.close > 60),
    ),
    Case(
        "week_labelled_at_its_start",
        "unfinished period",
        "Resampling labels the week by its first day, so Monday already has Friday's close.",
        (FREQTRADE, OPTALGO, PRAKASH),
        """signal week = resample(close, "W", "last", align = "start")
        entry long when close < week execute_at price(next_open)""",
        """signal week = resample(close, "W", "last")
        entry long when close < week execute_at price(next_open)""",
        rule(lambda d: d.close < higher_timeframe(d.close, "W", "last", True)),
        rule(lambda d: d.close < higher_timeframe(d.close, "W", "last", False)),
    ),
    Case(
        "month_high_before_it_happens",
        "unfinished period",
        "Pine's lookahead_on shows the high of a longer period from its first bar.",
        (
            "https://tradingview.com/pine-script-docs/concepts/repainting",
            (
                "https://tradingview.com/support/solutions/43000614705-strategy-produces-"
                "unrealistically-good-results-by-peeking-into-the-future"
            ),
            MARKETCALLS,
            PATTERNSMART,
        ),
        """signal month_high = resample(high, "M", "max", align = "start")
        entry long when close < 0.95 * month_high execute_at price(next_open)""",
        """signal month_high = resample(high, "M", "max")
        entry long when close < 0.95 * month_high execute_at price(next_open)""",
        rule(lambda d: d.close < 0.95 * higher_timeframe(d.high, "M", "max", True)),
        rule(lambda d: d.close < 0.95 * higher_timeframe(d.high, "M", "max", False)),
    ),
    Case(
        "swing_low_on_its_own_day",
        "centered window",
        "A swing low needs later days to confirm it, but is traded on the day it happens.",
        (
            "https://quantra.quantinsti.com/community/t/short-selling-in-trading-look-ahead-bias/22755",
            PATTERNSMART,
            MARKETCALLS,
        ),
        "entry long when low <= rolling_min(low, 5, center = true) execute_at price(next_open)",
        "entry long when low[2] <= rolling_min(low, 5) execute_at price(next_open)",
        rule(lambda d: d.low <= d.low.rolling(5, center=True).min()),
        rule(lambda d: d.low.shift(2) <= d.low.rolling(5).min()),
    ),
    Case(
        "whole_history_minmax",
        "whole history",
        "A min-max scaler is fitted on all rows before the test.",
        (OPTALGO, STOCKSCREEN, MARKETCALLS, TEMPORALCV),
        "entry long when minmax(close) < 0.2 execute_at price(next_open)",
        """signal lowest = cummin(close)
        entry long when (close - lowest) / (cummax(close) - lowest) < 0.2 execute_at price(next_open)""",
        rule(
            lambda d: (d.close - d.close.min()) / (d.close.max() - d.close.min()) < 0.2,
        ),
        rule(
            lambda d: (d.close - d.close.cummin()) / (d.close.cummax() - d.close.cummin()) < 0.2,
        ),
    ),
    Case(
        "whole_history_threshold",
        "whole history",
        "Calm days are those below a quantile of volatility over all the data.",
        (TEMPORALCV,),
        """signal vol = rolling_std(returns(close, 1), 10)
        entry long when vol < quantile(vol, 0.5) execute_at price(next_open)""",
        """signal vol = rolling_std(returns(close, 1), 10)
        entry long when rolling_rank(vol, 40) < 0.5 execute_at price(next_open)""",
        rule(lambda d: vol10(d) < vol10(d).quantile(0.5)),
        rule(lambda d: vol10(d).rolling(40).rank(pct=True) < 0.5),
    ),
    Case(
        "group_mean_of_all_rows",
        "whole history",
        "Each stock's average return over all rows is taken off its daily return.",
        (TEMPORALCV,),
        "entry long when demean(returns(close, 1)) > 0 execute_at price(next_open)",
        """signal r = returns(close, 1)
        entry long when r > expanding_mean(r)[1] execute_at price(next_open)""",
        rule(lambda d: ret(d) - ret(d).mean() > 0),
        rule(lambda d: ret(d) > ret(d).expanding().mean().shift(1)),
    ),
    Case(
        "bands_from_all_residuals",
        "whole history",
        "The width of the bands is the standard deviation over the whole period.",
        (MARKETCALLS,),
        """signal gap = close - sma(close, 20)
        entry long when gap < -1 * std(gap) execute_at price(next_open)""",
        """signal gap = close - sma(close, 20)
        entry long when gap < -1 * expanding_std(gap) execute_at price(next_open)""",
        rule(lambda d: d.close - sma(d.close, 20) < -(d.close - sma(d.close, 20)).std()),
        rule(
            lambda d: d.close - sma(d.close, 20) < -(d.close - sma(d.close, 20)).expanding().std()
        ),
    ),
    Case(
        "results_on_the_quarter_end",
        "publication date",
        "Company results are used from the last day of the quarter, before they were published.",
        (
            TRADEVO,
            "https://coriva.eu.org/en/backtesting-pitfalls/",
            "https://www.alphanume.com/blog/point-in-time-merge-pandas",
            STOCKSCREEN,
            MARKETCALLS,
        ),
        """data eps = fundamentals.eps known_at(period_end)
        entry long when eps > 5 execute_at price(next_open)""",
        """data eps = fundamentals.eps known_at(report_date + 1)
        entry long when eps > 5 execute_at price(next_open)""",
        rule(lambda d: eps(d, "period_end", "eps") > 5),
        rule(lambda d: eps(d, "report_date", "eps") > 5),
    ),
    Case(
        "restated_results",
        "data as of today",
        "The figure used is the one after later corrections, not the one first published.",
        (TRADEVO, REFERENTIAL),
        """data eps = fundamentals_latest.eps known_at(report_date + 1)
        entry long when eps > 5 execute_at price(next_open)""",
        """data eps = fundamentals.eps known_at(report_date + 1)
        entry long when eps > 5 execute_at price(next_open)""",
        rule(lambda d: eps(d, "report_date", "eps_latest") > 5),
        rule(lambda d: eps(d, "report_date", "eps") > 5),
    ),
    Case(
        "todays_index_members",
        "data as of today",
        "The backtest trades today's index members in every past year.",
        (REFERENTIAL, PRAKASH, STOCKSCREEN, f"{GH}/HadrienT/data-ingest/issues/60"),
        "entry long when close > sma(close, 10) execute_at price(next_open)",
        "entry long when close > sma(close, 10) execute_at price(next_open)",
        rule(lambda d: (d.close > sma(d.close, 10)) & members(d, True)),
        rule(lambda d: (d.close > sma(d.close, 10)) & members(d, False)),
        ("NIFTY50", "NIFTY50_PIT"),
    ),
    Case(
        "chikou_span",
        "future bar",
        "Ichimoku's lagging line is today's close drawn 26 days back; used as a signal, it reads "
        "26 days ahead.",
        (f"{GH}/freqtrade/technical/issues/12", f"{GH}/freqtrade/technical/issues/56"),
        """signal chikou = close[-26]
        entry long when chikou > close execute_at price(next_open)""",
        "entry long when close > close[26] execute_at price(next_open)",
        rule(lambda d: d.close.shift(-26) > d.close),
        rule(lambda d: d.close > d.close.shift(26)),
    ),
    Case(
        "centered_dpo",
        "centered window",
        "pandas_ta's detrended price oscillator is shifted back by default, so it reads 11 days "
        "ahead.",
        (f"{GH}/TolgaUyanik/PandasTa/issues/5",),
        "entry long when close - sma(close, 20)[-11] > 0 execute_at price(next_open)",
        "entry long when close[11] - sma(close, 20) > 0 execute_at price(next_open)",
        rule(lambda d: (d.close.shift(11) - sma(d.close, 20)).shift(-11) > 0),
        rule(lambda d: d.close.shift(11) - sma(d.close, 20) > 0),
    ),
]

# Mistakes from the same sources that a NICK strategy has no way to write.
CANT_BE_WRITTEN = [
    ("last row by position", "`.iloc[-1]` in an indicator", FREQTRADE, "no way to name the last row"),
    ("model fitted on the test years", "a regression fitted on all years", MARKETCALLS, "no models"),
    ("market regimes from all the data", "a mixture model fitted on all rows", MARKETCALLS, "no models"),
    ("rows shuffled before the split", "random train/test split", MARKETCALLS, "no models"),
    ("pair ratio from the whole period", "the hedge ratio of two stocks", f"{GH}/Naser-66/cvx-xom-pairs-trading/issues/1", "one rule for each stock, no pairs"),
    ("revised economic figures", "revised employment numbers", REFERENTIAL, "no economic data set"),
    ("director dealings on the trade date", "used before they were disclosed", STOCKSCREEN, "no such data set"),
    ("order of prices inside a candle", "a trailing stop filled near the high", "https://brookmiles.github.io/freqtrade-stuff/2021/04/12/backtesting-traps", "trades only at the open and the close"),
    ("recalculating after a fill", "a limit at the current bar's high", "https://tradingview.com/support/solutions/43000614705-strategy-produces-unrealistically-good-results-by-peeking-into-the-future", "trades only at the open and the close"),
    ("two-sided smoothing filters", "filters that need the whole series", f"{GH}/statsmodels/statsmodels/issues/9275", "no such function"),
]  # fmt: skip

# These can be written and NICK accepts them: the mistake is not in the strategy.
NOT_VISIBLE = [
    ("settings picked on the test years", PRAKASH, "the best of 20 lengths, reported on the same days"),
    ("stocks picked with hindsight", REFERENTIAL, "a filter chosen because the outcome is known"),
    ("wrong dates in the data", f"{GH}/zachisit/july-backtester/issues/682", "a filing date that isn't the filing date"),
]  # fmt: skip


def random_market(seed: int = 7, days: int = 500, stocks: int = 8) -> Market:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2022-01-03", periods=days)
    names = [f"S{i}" for i in range(stocks)]

    def frame(x: np.ndarray) -> pd.DataFrame:
        return pd.DataFrame(x, index=idx, columns=names)

    close = 60 * np.exp(np.cumsum(rng.normal(0.0003, 0.02, (days, stocks)), axis=0))
    open_ = np.vstack([close[:1], close[:-1]]) * np.exp(rng.normal(0, 0.006, (days, stocks)))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.006, (days, stocks))))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.006, (days, stocks))))
    split = np.ones((days, stocks))
    split[days // 2, ::2] = 2.0
    after = np.cumprod(split[::-1], axis=0)[::-1] / split
    member = rng.random((days // 50 + 1, stocks)) > 0.25
    rows = []
    for s in names:
        for q in range(0, days, 63):
            pub = q + int(rng.integers(15, 45))
            if pub < days:
                first = float(rng.normal(5, 1))
                rows.append((s, idx[q], idx[pub], first, first + float(rng.normal(0, 1))))
    filings = pd.DataFrame(
        rows, columns=["symbol", "period_end", "report_date", "eps", "eps_latest"]
    )
    return Market(
        frame(open_), frame(high), frame(low), frame(close),
        frame(rng.integers(10_000, 1_000_000, (days, stocks)).astype(float)),
        frame(close / after),
        frame(np.repeat(member, 50, axis=0)[:days]),
        filings,
    )  # fmt: skip
