---
title: 'Allow: accept a problem'
description: Use imperfect data on purpose, with a reminder on every result.
---

Sometimes the honest data isn’t available, and you know that. `allow` lets you go ahead anyway, with your eyes open.

```nick
universe today { NIFTY50 }

strategy quick_look on today {
    allow survivorship

    entry long when close > sma(close, 200) execute_at price(next_open)
    exit when close < sma(close, 200) execute_at price(next_open)
    allocate 10 stocks equally best by returns(close, 60)
    assume { cost 0.1% cash earns 6% }
}
```

NICK now accepts the file, but it isn’t silent about it:

```text
quick_look: no look-ahead, given 1 stated assumption(s)
  assumes: NIFTY50 uses today's members for all past dates (survivorship bias)
```

The reminder also appears in every backtest result, so nobody mistakes it for a clean one.

## The three you can allow

| You write | You accept | Error it turns off |
| --- | --- | --- |
| `allow survivorship` | testing on today’s list of stocks | [E008](../../errors/e008/) |
| `allow restatements` | company numbers that were corrected later | [E006](../../errors/e006/) |
| `allow adjusted_prices` | prices rewritten after later splits and dividends | [E006](../../errors/e006/) |

Each one accepts only its own problem.

## What you can never allow

You can’t allow trading on tomorrow’s price, averages over the whole history, or a trade at a moment before you know the answer. Those aren’t imperfect data. They make the result meaningless.
