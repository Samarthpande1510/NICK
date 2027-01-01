---
title: Cheat sheet
description: The whole language on one page.
tableOfContents: false
---

Keep this open while you write. Every heading links to the full explanation.

## A whole strategy

```nick
universe nifty { NIFTY50_PIT }          # which stocks

strategy example on nifty {
    int days = 50                       # a setting
    signal trend = sma(close, days)     # an idea with a name

    entry long when crosses_above(close, trend) execute_at price(next_open)
        on_conflict_exit                # if both fire on one day
    exit when crosses_below(close, trend) execute_at price(next_open)

    rule_when_holding {                 # rules about your own trade
        exit when pnl < -0.1 execute_at price(next_open)
    }

    allocate 10 stocks equally          # split the money
        best by returns(close, 60)      # choose when there are too many

    assume {                            # the real world
        cost 0.1%                       # fees
        interest 6%                     # interest on idle money
    }
}
```

## [Rules](../../language/rules/)

| | |
| --- | --- |
| `entry long when …` | buy |
| `entry short when …` | bet on a fall |
| `exit when …` | close the position |
| `exit long when …`, `exit short when …` | close only that kind |
| `exit_when_leaving_universe` | sell when it leaves the index |

Each one ends with `execute_at price(…)`:

| You trade at | You may use |
| --- | --- |
| `price(open)` | everything up to yesterday |
| `price(close)` | yesterday, and today’s `open` |
| `price(next_open)` | all of today |
| `price(next_close)` | all of today |

`price(next_open, limit = close * 0.98)` trades only at that price or better.

At the end of an `entry` line, `on_conflict_exit` or `on_conflict_entry` says which wins when a sale fires too, and `add_upto 2 times` lets you buy more of a stock you already own.

## [Prices](../../language/prices/)

`open` `high` `low` `close` `volume` `vwap`, `close[1]` for yesterday, and `close of "HDFCBANK"` for another stock.

## [Your trade](../../language/holding/)

`entry_price`, `bars_held` and `pnl`. Only in `exit` rules.

## [Maths and comparing](../../language/maths/)

`+ - * / **` · `> >= < <= == !=` · `and or not` · `if(condition, a, b)` · `between(x, low, high)`

5% is `0.05`.

## [Money](../../language/allocate/)

```nick
allocate 10 stocks equally best by returns(close, 60)
```

or

```nick
allocate 10 stocks by inverse_volatility(rolling_std(returns(close, 1), 20))
    best by returns(close, 60)
```

## [Costs and real life](../../language/costs/)

```nick
assume {
    cost brokerage 0.03%
    cost stt 0.1% on sell
    interest 6%

    cost impact 10 bps at 1% of volume   # from here on, only if you want
    fill at most 5% of volume
    short costs 8%
    delisting loses 30%
}
```

`cost` and `interest` are needed. Write `0%` if you want none.

## [Functions](../../functions/find/)

| | |
| --- | --- |
| [Averages](../../functions/averages/) | `sma(x, n)` `ema(x, n)` `wma(x, n)` |
| [Highs, lows, swings](../../functions/swings/) | `rolling_max(x, n)` `rolling_min(x, n)` `rolling_std(x, n)` `rolling_sum(x, n)` `rolling_zscore(x, n)` `rolling_rank(x, n)` `average_true_range(high, low, close, n)` |
| [How much it moved](../../functions/moves/) | `returns(x, n)` `momentum(x, n)` `log_returns(x, n)` `relative_strength_index(x, n)` |
| [Crossings, streaks](../../functions/crossings/) | `crosses_above(a, b)` `crosses_below(a, b)` `climbing(x, n)` `dropping(x, n)` `bars_since(condition)` |
| [Compare stocks](../../functions/compare/) | `rank(x)` `top(x, k)` `bottom(x, k)` `cs_zscore(x)` `cs_demean(x)` |
| [Two things together](../../functions/slopes/) | `rolling_slope(y, x, n)` `expanding_slope(y, x)` |
| [Since the first day](../../functions/since-start/) | `cummax(x)` `cummin(x)` `cumsum(x)` `expanding_mean(x)` `expanding_std(x)` `expanding_zscore(x)` |
| [Weeks and months](../../functions/weeks-months/) | `resample(x, "W", "last")` |
| [Small maths](../../functions/small-maths/) | `min(a, b)` `max(a, b)` `between(x, low, high)` `clip(x, low, high)` `middle(a, b, c)` `magnitude(x)` `sign(x)` `sqrt(x)` `log(x)` `exp(x)` |
| [Missing values](../../functions/missing/) | `if_missing(x, y)` `ffill(x)` |

## [Commands](../commands/)

```bash
nk check file.nick      # does it look ahead?
nk explain file.nick    # when is everything known?
nk run file.nick        # backtest it
nk run file.nick --format json   # the results for your own program
```
