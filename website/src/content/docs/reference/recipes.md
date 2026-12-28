---
title: Ready-made strategies
description: Complete files to copy, run and change.
---

Each of these is a whole file. Copy one, save it with a name ending in `.nick`, and change it.

:::note
They show how to write an idea in NICK. They aren’t advice, and none of them is promised to make money.
:::

## Follow the trend, with a safety net

Buy when the fast average passes the slow one. Sell when it drops back, or when you’re down 10%.

```nick title="trend.nick"
universe nifty { NIFTY50_PIT }

strategy trend on nifty {
    signal fast = sma(close, 20)
    signal slow = sma(close, 50)

    entry long when crosses_above(fast, slow) execute_at price(next_open)
    exit when crosses_below(fast, slow) execute_at price(next_open)

    rule_when_holding {
        exit when pnl < -0.1 execute_at price(next_open)
    }

    on conflict exit
    allocate 10 stocks equally best by returns(close, 60)

    assume {
        cost 0.1%
        cash earns 6%
    }
}
```

## A stop-loss that fits each stock

A 10% fall is a lot for a calm stock and an ordinary week for a jumpy one. This one sells after a fall of two normal days’ moves, measured with [`average_true_range`](../../functions/swings/#average_true_range-how-far-it-moves-in-a-day).

```nick title="atr_stop.nick"
universe nifty { NIFTY50_PIT }

strategy atr_stop on nifty {
    signal trend = sma(close, 50)
    signal atr   = average_true_range(high, low, close, 14)

    entry long when crosses_above(close, trend) execute_at price(next_open)
    exit when crosses_below(close, trend) execute_at price(next_open)

    rule_when_holding {
        exit when close < entry_price - 2 * atr execute_at price(next_open)
    }

    on conflict exit
    allocate 10 stocks equally best by returns(close, 60)

    assume {
        cost 0.1%
        cash earns 6%
    }
}
```

If you paid ₹500 and the ATR is ₹10, it sells the morning after a close below ₹480.

## Breakout

Buy a stock that closes above its highest price of the last 50 days. Sell when it closes below its lowest price of the last 20.

```nick title="breakout.nick"
universe nifty { NIFTY50_PIT }

strategy breakout on nifty {
    entry long when close > rolling_max(high[1], 50) execute_at price(next_open)
    exit when close < rolling_min(low[1], 20) execute_at price(next_open)

    allocate 10 stocks equally best by returns(close, 120)

    assume {
        cost 0.1%
        cash earns 6%
    }
}
```

## Buy the dip

In a stock that’s been rising for a long time, buy after a sharp short fall. Sell once it recovers, or after 20 days.

```nick title="dip.nick"
universe nifty { NIFTY50_PIT }

strategy dip on nifty {
    signal rising = close > sma(close, 200)
    signal rsi = relative_strength_index(close, 5)

    entry long when rising and rsi < 25 execute_at price(next_open)
    exit when rsi > 60 execute_at price(next_open)

    rule_when_holding {
        exit when bars_held >= 20 execute_at price(next_open)
    }

    on conflict exit
    allocate 10 stocks equally best by -rsi

    assume {
        cost 0.1%
        cash earns 6%
    }
}
```

## Trade the morning gap

If a stock opens at least 2% below yesterday’s close, buy it that afternoon and sell the next morning. This one uses today’s `open` to trade at today’s `close`, which is allowed.

```nick title="gap.nick"
universe nifty { NIFTY50_PIT }

strategy gap on nifty {
    entry long when open < 0.98 * close[1] execute_at price(close)

    rule_when_holding {
        exit when bars_held >= 0 execute_at price(next_open)
    }

    allocate 10 stocks equally best by -(open / close[1])

    assume {
        cost 0.1%
        cash earns 6%
    }
}
```

## Up and down, with real-life costs

Buy stocks that rose over six months, bet against ones that fell a lot, and pay for everything.

```nick title="both_ways.nick"
universe nifty { NIFTY50_PIT }

strategy both_ways on nifty {
    signal strength = returns(close, 120)

    entry long when crosses_above(strength, 0.1) execute_at price(next_open)
    exit long when strength < 0 execute_at price(next_open)

    entry short when crosses_below(strength, -0.2) execute_at price(next_open)
    exit short when strength > -0.1 execute_at price(next_open)

    allocate 10 stocks equally best by magnitude(strength)

    assume {
        cost brokerage 0.03%
        cost stt 0.1% on sell
        fill at most 5% of volume
        cash earns 6%
        short costs 8%
    }
}
```

## Three for you to write

These are well known and have been studied for decades. Everything you need is in these docs.

1. **Momentum.** Each day, look at how much every stock rose over the past year, but leave out the last month. Hold the strongest. *Hint: `returns(close[21], 231)` and `rank`.*
2. **Low volatility.** Hold the calmest stocks. *Hint: `rolling_std` of the daily `returns`, and `rank`.*
3. **Trend filter.** Only own a stock while it’s above its 200-day average. *Hint: `sma`.*
