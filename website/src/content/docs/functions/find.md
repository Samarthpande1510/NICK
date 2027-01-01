---
title: Find a function
description: Start from what you want to do and find the function that does it.
---

A **function** takes some numbers and gives you an answer. You write its name, then what it needs in brackets:

```nick
signal average = sma(close, 20)
```

This is `sma`. It needs two things: *what* to average (`close`) and over *how many days* (`20`).

You can put one function inside another. NICK works from the inside out. This is the average of the daily changes:

```nick
signal typical_change = sma(returns(close, 1), 20)
```

## I want to…

### Smooth out the noise

| I want… | Use |
| --- | --- |
| the average of the last n days | [`sma(x, n)`](../averages/#sma-simple-average) |
| an average that cares more about recent days | [`ema(x, n)`](../averages/#ema-average-that-favours-recent-days) or [`wma(x, n)`](../averages/#wma-weighted-average) |

### Know how much it moved

| I want… | Use |
| --- | --- |
| the change over n days, as a percentage | [`returns(x, n)`](../moves/#returns-change-as-a-percentage) |
| the change in rupees | [`momentum(x, n)`](../moves/#momentum-change-in-rupees) |
| whether it rose too fast, from 0 to 100 | [`relative_strength_index(x, n)`](../moves/#relative_strength_index-rose-or-fell-too-fast) |

### Spot a moment

| I want… | Use |
| --- | --- |
| the day one line passes another | [`crosses_above(a, b)`](../crossings/#crosses_above-and-crosses_below) or `crosses_below(a, b)` |
| several rising days in a row | [`climbing(x, n)`](../crossings/#climbing-and-dropping) |
| a new 20-day high | [`rolling_max(x, n)`](../swings/#rolling_max-highest) |
| how long since something happened | [`bars_since(condition)`](../crossings/#bars_since-days-since-it-happened) |

### Measure how jumpy it is

| I want… | Use |
| --- | --- |
| how much it jumps around | [`rolling_std(x, n)`](../swings/#rolling_std-how-jumpy) |
| its volatility or variance | [`rolling_std(returns(x, 1), n)`](../swings/#volatility-and-variance), with `** 2` for variance |
| how many rupees it moves on a normal day | [`average_true_range(high, low, close, n)`](../swings/#average_true_range-how-far-it-moves-in-a-day) |
| how unusual today is | [`rolling_zscore(x, n)`](../swings/#rolling_zscore-how-unusual) |

### Compare stocks with each other

| I want… | Use |
| --- | --- |
| a score from 0 to 1 among all stocks today | [`rank(x)`](../compare/#rank-place-among-all-stocks) |
| the best 5 stocks | [`top(x, 5)`](../compare/#top-and-bottom) |

### Compare two things

| I want… | Use |
| --- | --- |
| how much one moves when the other does | [`rolling_slope(y, x, n)`](../slopes/#rolling_slope) |
| another stock’s price | [`close of "HDFCBANK"`](../../language/prices/#another-stock-of) |

### Tidy up numbers

| I want… | Use |
| --- | --- |
| to know if a number lies between two others | [`between(x, low, high)`](../small-maths/#between-is-it-inside) |
| the smaller or larger of two | [`min(a, b)`, `max(a, b)`](../small-maths/#min-and-max) |
| to fill a gap | [`if_missing(x, y)`](../missing/#if_missing-use-something-else) or [`ffill(x)`](../missing/#ffill-carry-the-last-one-forward) |
| weekly or monthly prices | [`resample(x, "W", "last")`](../weeks-months/) |

## How to read the little tables

Most functions here come with a table like this one, for `close[1]`. The top rows are what goes in, and the last row is what comes out. A dash `–` means “not known yet”.

| | Day 1 | Day 2 | Day 3 |
| --- | --- | --- | --- |
| `close` | 100 | 102 | 101 |
| `close[1]` | – | 100 | 102 |

NICK worked out every number in these tables itself.

## Can I make my own function?

Not yet. For now, give your formula a name with a [signal](../../language/signals/) and use that name wherever you need it.
