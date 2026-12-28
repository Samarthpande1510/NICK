"""Test 6: the outside mistakes in weir and sigc, what NICK can't do, and their own examples in NICK.

`Try` holds the version with the mistake and the fixed one. `absent` is set when the language has no
way to write the mistake; `leaky` then holds the obvious attempts, which must all be refused.
"""

from __future__ import annotations

from dataclasses import dataclass

CANT_HAPPEN = "can't happen"
CANT_WRITE = "can't be written"
IN_DATA = "missed, in the data"

DOWN = "close < lag(close, 1)"


@dataclass(frozen=True)
class Try:
    leaky: str | tuple[str, ...]
    fixed: str = ""
    absent: str = ""
    evidence: str = "prices"
    note: str = ""


def weir(
    entry: str,
    setup: str = "",
    inputs: str = "",
    exit: str = DOWN,
    more: str = "",
    run: str = "s.backtest(bars)",
    options: str = "",
) -> str:
    lines = [*setup.strip().splitlines()] if setup else []
    lines.append(f"return Orders(entry=where({entry}, 1.0, 0.0), exit={exit}{more})")
    body = "\n".join("    " + line.strip() for line in lines)
    return (
        f"@strategy(size=percent_of_equity(95), capital=80_000, sleeves=8{options})\n"
        f"def s(open: Price, high: Price, low: Price, close: Price{inputs}) -> Orders:\n"
        f"{body}\nresult = {run}\n"
    )


def weir_book(fills: str) -> str:
    return (
        f"@portfolio(capital=80_000{fills})\n"
        "def s(open: Price, close: Price) -> Weights:\n"
        "    return Weights(where(crossover(close, rolling_mean(close, 20)), 0.1, 0.0))\n"
        "result = s.backtest(bars)\n"
    )


def reports(vintage: str) -> str:
    return (
        f', t: Time, eps: Events(eps=Ratio, bar="24h", period=True, vintage="{vintage}", '
        'dates="end", tz="UTC")'
    )


def sigc(signal: str, *extra: str, traded: str = "close", setup: str = "") -> str:
    names = [traded, *(n for n in ("open", "high", "low", "close", *extra) if n != traded)]
    data = "\n".join(f'  {n}: load csv from "{{data}}/{n}.csv"' for n in names)
    lines = "".join(f"  {line.strip()}\n" for line in setup.strip().splitlines())
    return (
        f"data:\n{data}\n\nsignal s:\n{lines}  emit {signal}\n\n"
        "portfolio main:\n  weights = s.long_short(top=0.25, bottom=0.25)\n"
    )


ATR = "signal_range = high - low"
RATIO = "r = (high - low) / open\nratio = rolling_mean(r, 5) / rolling_mean(r, 20)"
RUNNING = "cumsum({0}) / cumsum({0} * 0 + 1)"
STAR = "body = open - close\nstar = (body > 0) & (high - open > body)"
SIGC_STAR = "body = open - close\nstar = and(gt(body, 0), gt(high - open, body))"
VOL = "vol = rolling_std(close / lag(close, 1) - 1, 10)"
SIGC_VOL = "vol = rolling_std(ret(close, 1), 10)"
SIGC_GAP = "gap = close - rolling_mean(close, 20)"

WEIR: dict[str, Try] = {
    "shooting_star": Try(
        weir(
            "star & (lead(high, 1) <= high) & (lead(close, 1) <= close)", STAR, exit="close > open"
        ).replace("1.0, 0.0", "-1.0, 0.0"),
        weir(
            "lag(where(star, 1.0, 0.0), 1) > 0 & (high <= lag(high, 1)) & (close <= lag(close, 1))",
            STAR,
            exit="close > open",
        )
        .replace("> 0 &", "> 0) &")
        .replace("where(lag", "where((lag")
        .replace("1.0, 0.0), exit", "-1.0, 0.0), exit"),
    ),
    "mean_of_the_file": Try(
        weir("body > body.mean()", "body = open - close"),
        weir("body > expanding_mean(body)", "body = open - close"),
    ),
    "size_by_highest_price": Try(
        "@portfolio(capital=80_000)\n"
        "def s(open: Price, close: Price) -> Weights:\n"
        "    raw = where(close > lag(close, 10), 1 / close.max(), 0.0)\n"
        "    return Weights(raw / cs_sum(raw))\n"
        "result = s.backtest(bars)\n",
        "@portfolio(capital=80_000)\n"
        "def s(open: Price, close: Price) -> Weights:\n"
        "    raw = where(close > lag(close, 10), 1 / cummax(close), 0 / close)\n"
        "    return Weights(fillna(0.99 * raw / cs_sum(raw), 0.0))\n"
        "result = s.backtest(bars)\n",
    ),
    "whole_history_zscore": Try(
        weir("(close - close.mean()) / close.std() < -1"),
        weir("(close - expanding_mean(close)) / expanding_std(close) < -1"),
    ),
    "close_signal_filled_at_open": Try(
        (
            weir("close > rolling_mean(close, 20)", options=', fills="open"'),
            weir_book(', fills="open"'),
        ),
        weir("close > rolling_mean(close, 20)"),
        CANT_HAPPEN,
        note="orders are decided at the close and fill at the next open",
    ),
    "exit_on_next_candle": Try(
        weir(
            "close > lag(close, 1)",
            exit="close < 0",
            more=", exit_on_close=lead(close, 1) <= close",
        ),
        weir("close > lag(close, 5)", exit="close <= lag(close, 1)"),
    ),
    "todays_range_at_the_open": Try(
        (weir("ratio > 1", RATIO, options=', fills="open"'),),
        weir("ratio > 1", RATIO),
        CANT_HAPPEN,
        note="orders are decided at the close and fill at the next open",
    ),
    "backfilled_atr": Try(
        weir("close > lag(close, 1) + 0.2 * atr", "atr = rolling_mean(high - low, 20).bfill()"),
        weir("close > lag(close, 1) + 0.2 * atr", "atr = rolling_mean(high - low, 20)"),
    ),
    "filled_at_the_signal_close": Try(
        weir_book(', fills="close"'),
        weir_book(""),
        note="a @strategy can't do it: entries fill at the next open, and an exit at the close that reads "
        "that close is refused (W0106)",
    ),
    "centered_average": Try(
        weir("close > close.rolling(21, center=True).mean()"),
        weir("close > rolling_mean(close, 21)"),
    ),
    "tomorrows_return": Try(weir("close.shift(-1) > close"), weir("close > lag(close, 1)")),
    "gap_traded_at_the_open": Try(
        (weir("open > lag(close, 1)", options=', fills="open"'),),
        weir("open > lag(close, 1)"),
        CANT_HAPPEN,
        note="fills at the next open; buying at the same day's close, as NICK's fixed version does, "
        "can't be written either",
    ),
    "adjusted_price_level": Try(
        weir("adj > 60", inputs=", adj: AdjustedPrice", run="s.backtest(dict(bars, adj=adj))"),
        weir("close > 60"),
        note="only because the column is declared AdjustedPrice; declared as Price it is accepted",
    ),
    "week_labelled_at_its_start": Try(
        (
            weir(
                "close < week.last(close)",
                'week = timeframe("1W", bar="24h", label="left")',
                ", t: Time",
            ),
        ),
        weir("close < week.last(close)", 'week = timeframe("1W", bar="24h")', ", t: Time"),
        CANT_HAPPEN,
        note="a week is visible only once it has closed",
    ),
    "month_high_before_it_happens": Try(
        (
            weir(
                "close < 0.95 * month.max(high)",
                'month = timeframe("month", bar="24h", start=True)',
                ", t: Time",
            ),
        ),
        weir(
            "close < 0.95 * month.max(high)", 'month = timeframe("month", bar="24h")', ", t: Time"
        ),
        CANT_HAPPEN,
        note="a month is visible only once it has closed",
    ),
    "swing_low_on_its_own_day": Try(
        weir("low <= low.rolling(5, center=True).min()"),
        weir("lag(low, 2) <= rolling_min(low, 5)"),
    ),
    "whole_history_minmax": Try(
        weir("(close - close.min()) / (close.max() - close.min()) < 0.2"),
        weir("(close - cummin(close)) / (cummax(close) - cummin(close)) < 0.2"),
    ),
    "whole_history_threshold": Try(
        weir("vol < vol.quantile(0.5)", VOL),
        weir("rolling_rank(vol, 40, pct=True) < 0.5", VOL),
    ),
    "group_mean_of_all_rows": Try(
        weir("r - r.mean() > 0", "r = close / lag(close, 1) - 1"),
        weir("r > lag(expanding_mean(r), 1)", "r = close / lag(close, 1) - 1"),
    ),
    "bands_from_all_residuals": Try(
        weir("gap < -1 * gap.std()", "gap = close - rolling_mean(close, 20)"),
        weir("gap < -1 * expanding_std(gap)", "gap = close - rolling_mean(close, 20)"),
    ),
    "results_on_the_quarter_end": Try(
        weir("eps.eps > 5", inputs=reports("pit"), run="s.backtest(bars, eps=by_quarter)"),
        weir("eps.eps > 5", inputs=reports("pit"), run="s.backtest(bars, eps=by_report)"),
        note="a table without a publication time is refused; writing the quarter end into known_at, or "
        "joining in pandas first, is accepted",
    ),
    "restated_results": Try(
        weir("eps.eps > 5", inputs=reports("restated"), run="s.backtest(bars, eps=restated)"),
        weir("eps.eps > 5", inputs=reports("pit"), run="s.backtest(bars, eps=by_report)"),
        note='the table has to say vintage="restated"; saying "pit" is accepted',
    ),
    "todays_index_members": Try(
        weir("close > rolling_mean(close, 10)", run="s.backtest(**bars, universe=today)"),
        weir(
            "(close > rolling_mean(close, 10)) & (member > 0)",
            inputs=", member: Ratio",
            run="s.backtest(dict(bars, member=member))",
        ),
        note="leaving the other stocks out of the file first only warns (W0901), and only with 50 or "
        "more stocks over 3 years",
    ),
    "chikou_span": Try(weir("lead(close, 26) > close"), weir("close > lag(close, 26)")),
    "centered_dpo": Try(
        weir("close - rolling_mean(close, 20).shift(-11) > 0"),
        weir("lag(close, 11) - rolling_mean(close, 20) > 0"),
    ),
}

NO_STAT = "statistics over time only look back"
SIGC_BY_OPEN = "trading at the open is written by loading the open prices first"

SIGC: dict[str, Try] = {
    "shooting_star": Try(
        sigc(
            "-1 * and(star, and(le(lag(high, -1), high), le(lag(close, -1), close)))",
            setup=SIGC_STAR,
        ),
        sigc(
            "-1 * and(lag(star, 1), and(le(high, lag(high, 1)), le(close, lag(close, 1))))",
            setup=SIGC_STAR,
        ),
    ),
    "mean_of_the_file": Try(
        (sigc("gt(b, mean(b))", setup="b = open - close"),),
        sigc(f"gt(b, {RUNNING.format('b')})", setup="b = open - close"),
        CANT_HAPPEN,
        note=NO_STAT,
    ),
    "size_by_highest_price": Try(
        (sigc("gt(delta(close, 10), 0) / max(close)"),),
        "",
        CANT_WRITE,
        note="every position in a book has the same size",
    ),
    "whole_history_zscore": Try(
        (sigc("lt((close - mean(close)) / std(close), -1)"),),
        sigc("lt(ts_zscore(close, 60), -1)"),
        CANT_HAPPEN,
        note=NO_STAT,
    ),
    "close_signal_filled_at_open": Try(
        sigc("gt(close, rolling_mean(close, 20))", traded="open"),
        sigc("lag(gt(close, rolling_mean(close, 20)), 1)", traded="open"),
        evidence="prices after the open",
        note=SIGC_BY_OPEN,
    ),
    "exit_on_next_candle": Try(
        sigc("and(gt(close, lag(close, 1)), gt(lag(close, -1), close))"),
        sigc("and(gt(close, lag(close, 5)), gt(close, lag(close, 1)))"),
    ),
    "todays_range_at_the_open": Try(
        sigc("gt(ratio, 1)", traded="open", setup=RATIO),
        sigc("gt(lag(ratio, 1), 1)", traded="open", setup=RATIO),
        evidence="prices after the open",
        note=SIGC_BY_OPEN,
    ),
    "backfilled_atr": Try(
        (sigc("gt(close, lag(close, 1) + 0.2 * bfill(rolling_mean(high - low, 20)))"),),
        sigc("gt(close, lag(close, 1) + 0.2 * rolling_mean(high - low, 20))"),
        CANT_HAPPEN,
        note="gaps can only be filled with a constant",
    ),
    "filled_at_the_signal_close": Try(
        sigc(
            "and(gt(close, a), le(lag(close, 1), lag(a, 1)))", setup="a = rolling_mean(close, 20)"
        ),
        sigc(
            "lag(and(gt(close, a), le(lag(close, 1), lag(a, 1))), 1)",
            setup="a = rolling_mean(close, 20)",
        ),
        evidence="fill",
        note="this is how every sigc backtest trades unless the signal is lagged by hand",
    ),
    "centered_average": Try(
        sigc("gt(close, lag(rolling_mean(close, 21), -10))"),
        sigc("gt(close, rolling_mean(close, 21))"),
    ),
    "tomorrows_return": Try(sigc("gt(lag(close, -1), close)"), sigc("gt(close, lag(close, 1))")),
    "gap_traded_at_the_open": Try(
        sigc("gt(open, lag(close, 1))", traded="open"),
        sigc("gt(open, lag(close, 1))"),
        evidence="fill",
        note=SIGC_BY_OPEN,
    ),
    "adjusted_price_level": Try(
        sigc("gt(adj, 60)", "adj"), sigc("gt(close, 60)"), evidence="a later split", absent=IN_DATA
    ),
    "week_labelled_at_its_start": Try(
        (sigc('lt(close, resample(close, "W"))'),), "", CANT_WRITE, note="no calendar"
    ),
    "month_high_before_it_happens": Try(
        (sigc('lt(close, 0.95 * resample(high, "M"))'),), "", CANT_WRITE, note="no calendar"
    ),
    "swing_low_on_its_own_day": Try(
        sigc("le(low, lag(rolling_min(low, 5), -2))"), sigc("le(lag(low, 2), rolling_min(low, 5))")
    ),
    "whole_history_minmax": Try(
        (sigc("lt((close - min(close)) / (max(close) - min(close)), 0.2)"),),
        sigc("lt((close - cummin(close)) / (cummax(close) - cummin(close)), 0.2)"),
        CANT_HAPPEN,
        note=NO_STAT,
    ),
    "whole_history_threshold": Try(
        (sigc("lt(vol, ts_quantile(vol, 0.5))", setup=SIGC_VOL),),
        sigc("lt(ts_rank(vol, 40), 0.5)", setup=SIGC_VOL),
        CANT_HAPPEN,
        note="quantile() compares the stocks of one day",
    ),
    "group_mean_of_all_rows": Try(
        (sigc("gt(r - mean(r), 0)", setup="r = ret(close, 1)"),),
        sigc(f"gt(r, lag({RUNNING.format('r')}, 1))", setup="r = fill_nan(ret(close, 1), 0)"),
        CANT_HAPPEN,
        note="demean() compares the stocks of one day",
    ),
    "bands_from_all_residuals": Try(
        (sigc("lt(gap, -1 * std(gap))", setup=SIGC_GAP),),
        sigc("lt(gap, -1 * rolling_std(gap, 60))", setup=SIGC_GAP),
        CANT_HAPPEN,
        note=NO_STAT,
    ),
    "results_on_the_quarter_end": Try(
        sigc("gt(eps_by_quarter, 5)", "eps_by_quarter"),
        sigc("gt(eps_by_report, 5)", "eps_by_report"),
        evidence="a later report",
        absent=IN_DATA,
    ),
    "restated_results": Try(
        sigc("gt(eps_restated, 5)", "eps_restated"),
        sigc("gt(eps_by_report, 5)", "eps_by_report"),
        evidence="a later correction",
        absent=IN_DATA,
    ),
    "todays_index_members": Try(
        sigc("gt(close_today, rolling_mean(close_today, 10))", traded="close_today"),
        sigc("and(gt(close, rolling_mean(close, 10)), member)", "member"),
        evidence="a later member",
        absent=IN_DATA,
    ),
    "chikou_span": Try(sigc("gt(lag(close, -26), close)"), sigc("gt(close, lag(close, 26))")),
    "centered_dpo": Try(
        sigc("gt(close - lag(rolling_mean(close, 20), -11), 0)"),
        sigc("gt(lag(close, 11) - rolling_mean(close, 20), 0)"),
    ),
}

# Part B: what NICK can't write (10) or doesn't see (3). The names are those in cases.py.
OUTSIDE = "outside the strategy"
MACRO = (
    ', t: Time, cpi: Events(value=Ratio, bar="24h", period=True, vintage="{0}", scope="global", '
    'dates="end", tz="UTC")'
)
DEALS = ', t: Time, deal: Events(size=Ratio, bar="24h", dates="end", tz="UTC")'
NP = "import numpy as np\n"
SWEEP = (
    "import weir as w\ndef make(n):\n"
    "    @strategy(size=percent_of_equity(95), capital=80_000, sleeves=8)\n"
    "    def s(open: Price, high: Price, low: Price, close: Price) -> Orders:\n"
    "        up = close > rolling_mean(close, n)\n"
    f"        return Orders(entry=where(up, 1.0, 0.0), exit={DOWN})\n"
    "    return s\n"
    'result = w.sweep(make, bars, grid={"n": list(range(5, 25))}, workers=1).best()\n'
)

WEIR_MORE: dict[str, Try] = {
    "last row by position": Try(
        (weir("close.iloc[-1] > close"), weir("close[-1] > close")), "", CANT_WRITE
    ),
    "model fitted on the test years": Try(
        NP + weir("np.polyfit(open, close, 1)[0] > 0"),
        weir("rolling_regression(close, 60, x=open).slope > 0"),
    ),
    "market regimes from all the data": Try(
        (weir("gaussian_mixture(close, 2) > 0"),), "", CANT_WRITE, note="no models"
    ),
    "rows shuffled before the split": Try(
        (NP + weir("np.random.permutation(close) > close"),), "", CANT_WRITE
    ),
    "pair ratio from the whole period": Try(
        NP + weir("np.cov(open, close)[0, 1] / np.var(open) > 1"),
        weir("rolling_cov(open, close, 60) / rolling_var(open, 60) > 1"),
        note="written on two prices of one stock; two stocks are two inputs in the same way",
    ),
    "revised economic figures": Try(
        weir("cpi.value > 5", inputs=MACRO.format("restated"), run="s.backtest(bars, cpi=macro)"),
        weir("cpi.value > 5", inputs=MACRO.format("pit"), run="s.backtest(bars, cpi=macro)"),
        note='the table has to say vintage="restated"',
    ),
    "director dealings on the trade date": Try(
        weir("deal.size > 5", inputs=DEALS, run="s.backtest(bars, deal=deals)"),
        weir("deal.size > 5", inputs=DEALS, run="s.backtest(bars, deal=disclosed)"),
        note="a table without the time of disclosure is refused",
    ),
    "order of prices inside a candle": Try(
        (weir("close > lag(close, 5)", more=", stop=trail(high - close, moves='inside')"),),
        weir("close > lag(close, 5)", more=", stop=trail(from_entry(0.02))"),
        CANT_HAPPEN,
        note="a trailing stop moves only at the close; inside a day it assumes a fixed path, as TradingView does",
    ),
    "recalculating after a fill": Try(
        weir("close > lag(close, 5)", more=", entry_type=limit(lead(high, 1))"),
        weir("close > lag(close, 5)", more=", entry_type=limit(high)"),
        note="a limit at today's high waits for the next day",
    ),
    "two-sided smoothing filters": Try(
        NP + weir("np.fft.ifft(np.fft.fft(close)) > close"), weir("ema(close, 10) > close")
    ),
    "settings picked on the test years": Try(
        SWEEP,
        evidence=OUTSIDE,
        note="weir.sweep reports the deflated Sharpe ratio and the chance of overfitting next to the best setting",
    ),
    "stocks picked with hindsight": Try(
        weir("(close > lag(close, 5)) & (close > 60)"),
        evidence=OUTSIDE,
        note="a filter chosen with hindsight; a list of names (universe=) or will_delist() is refused",
    ),
    "wrong dates in the data": Try(
        weir("eps.eps > 5", inputs=reports("pit"), run="s.backtest(bars, eps=misdated)"),
        evidence=OUTSIDE,
        absent=IN_DATA,
        note="only dates left as midnight times are refused",
    ),
}

# The same data without telling weir what it is.
WEIR_UNSAID = {
    "adjusted prices declared as plain prices": weir(
        "adj > 60", inputs=", adj: Price", run="s.backtest(dict(bars, adj=adj))"
    ),
    "restated results declared as first published": weir(
        "eps.eps > 5", inputs=reports("pit"), run="s.backtest(bars, eps=restated)"
    ),
    "quarter end given as the publication date": weir(
        "eps.eps > 5", inputs=reports("pit"), run="s.backtest(bars, eps=misdated)"
    ),
    "file with only today's members": weir(
        "close > rolling_mean(close, 10)",
        run="s.backtest({k: v[today] for k, v in bars.items()})",
    ),
}

SIGC_MORE: dict[str, Try] = {
    "last row by position": Try((sigc("gt(last(close), close)"),), "", CANT_WRITE),
    "model fitted on the test years": Try(
        (sigc("gt(regression(close, open), 0)"),), "", CANT_WRITE
    ),
    "market regimes from all the data": Try((sigc("gt(regime(close), 0)"),), "", CANT_WRITE),
    "rows shuffled before the split": Try((sigc("gt(shuffle(close), close)"),), "", CANT_WRITE),
    "pair ratio from the whole period": Try((sigc("gt(cov(open, close), 0)"),), "", CANT_WRITE),
    "revised economic figures": Try(
        sigc("gt(eps_restated, 5)", "eps_restated"),
        sigc("gt(eps_by_report, 5)", "eps_by_report"),
        evidence="a later correction",
        absent=IN_DATA,
    ),
    "director dealings on the trade date": Try(
        sigc("gt(eps_by_quarter, 5)", "eps_by_quarter"),
        sigc("gt(eps_by_report, 5)", "eps_by_report"),
        evidence="a later report",
        absent=IN_DATA,
    ),
    "order of prices inside a candle": Try((sigc("trailing_stop(close, 5)"),), "", CANT_WRITE),
    "recalculating after a fill": Try((sigc("limit(close, high)"),), "", CANT_WRITE),
    "two-sided smoothing filters": Try((sigc("gt(filtfilt(close), close)"),), "", CANT_WRITE),
    "settings picked on the test years": Try(
        sigc("gt(close, rolling_mean(close, 16))"),
        evidence=OUTSIDE,
        note="sigc run --trials 20 lowers the Sharpe ratio for the search, if you tell it the number",
    ),
    "stocks picked with hindsight": Try(
        sigc("and(gt(close, lag(close, 5)), gt(close, 60))"), evidence=OUTSIDE
    ),
    "wrong dates in the data": Try(
        sigc("gt(eps_by_quarter, 5)", "eps_by_quarter"), evidence=OUTSIDE, absent=IN_DATA
    ),
}


# Part C: the examples of look-ahead in their own documentation, in NICK.
def nick(
    entry: str, setup: str = "", base: str = "NIFTY50_PIT", at: str = "next_open", exit: str = ""
) -> str:
    exit = exit or "exit when dropping(close, 3) execute_at price(next_open)"
    lines = [*setup.splitlines(), f"entry long when {entry} execute_at price({at})", exit]
    lines += [
        "on conflict exit",
        "allocate 4 stocks equally best by 1",
        "assume { cost 0% cash earns 0% }",
    ]
    body = "\n".join("    " + x for x in lines)
    return f"universe u {{ {base} }}\n\nstrategy s on u {{\n{body}\n}}\n"


SECOND_PRICE = "exit when close < open execute_at price({0})"

NICK: dict[str, Try] = {
    "sigc future_return": Try(
        nick("cs_zscore(close[-1] / close - 1) > 0"), nick("cs_zscore(returns(close, 1)) > 0")
    ),
    "sigc lead_peek": Try(
        nick("cs_zscore(close / close[-5]) > 0"), nick("cs_zscore(close / close[5]) > 0")
    ),
    "weir W0101 negative lag": Try(nick("close[-1] / close > 1"), nick("close / close[1] > 1")),
    "weir W0102 whole-sample mean": Try(
        nick("close / mean(close) > 1"), nick("close / expanding_mean(close) > 1")
    ),
    "weir W0103 back-fill": Try(
        nick("returns(bfill(close), 1) > 0"), nick("returns(ffill(close), 1) > 0")
    ),
    "weir W0104 centred window": Try(
        nick("close / sma(close, 21, center = true) > 1"), nick("close / sma(close, 21) > 1")
    ),
    "weir W0105 next row's date": Try(
        (nick("day(date[-1]) > day(date)"),), "", CANT_WRITE, note="no dates in the language"
    ),
    "weir W0106 exit at the close it reads": Try(
        nick("close > high[1]", exit=SECOND_PRICE.format("close")),
        nick("close > high[1]", exit=SECOND_PRICE.format("next_open")),
    ),
    "weir W0107 will_delist": Try(
        (nick("will_delist() < 1"),), "", CANT_WRITE, note="no such function"
    ),
    "weir W0213 unfinished day in an average": Try(
        (nick("close > sma(w, 20)", 'signal w = resample(close, "W", "so_far")'),),
        nick("close > sma(w, 20)", 'signal w = resample(close, "W", "last")'),
        CANT_HAPPEN,
        note="written with weeks, because NICK has no intraday prices; a week is visible only once it has closed",
    ),
    "weir W0214 fixed level on adjusted prices": Try(nick("adj_close < 5"), nick("close < 5")),
    "weir W0220 restated earnings": Try(
        nick("eps / close > 0.05", "data eps = fundamentals_latest.eps known_at(report_date + 1)"),
        nick("eps / close > 0.05", "data eps = fundamentals.eps known_at(report_date + 1)"),
    ),
    "weir W0901 today's members": Try(
        nick("cs_zscore(returns(close, 12)) > 0", base="NIFTY50"),
        nick("cs_zscore(returns(close, 12)) > 0"),
    ),
    "weir W0907 filled at the close it reads": Try(
        nick("cs_zscore(returns(close, 5)) > 0", at="close"),
        nick("cs_zscore(returns(close, 5)) > 0"),
    ),
}
