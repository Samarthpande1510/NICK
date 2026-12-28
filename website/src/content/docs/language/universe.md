---
title: 'Universe: which stocks'
description: Choose the stocks a strategy may trade, and why the date matters.
---

A **universe** is the set of stocks a strategy may trade. You give it a name, then use that name after `on`.

```nick
universe nifty { NIFTY50_PIT }

strategy trend on nifty {
    entry long when close > sma(close, 50) execute_at price(next_open)
    exit when close < sma(close, 50) execute_at price(next_open)
    allocate 10 stocks equally best by returns(close, 60)

    assume {
        cost 0.1%
        cash earns 6%
    }
}
```

## The two you can use

| Name | Which stocks | Use it? |
| --- | --- | --- |
| `NIFTY50_PIT` | The NIFTY 50 **as it was on each day** | Yes |
| `NIFTY50` | **Today’s** 50 stocks, on every past day | Only if you accept the problem below |

PIT stands for *point in time*.

## Why today’s list is a trap

Imagine testing a strategy on 2010, using the 50 largest companies of today. You’d only be picking from companies that did well since then. The ones that shrank or collapsed are missing.

Nobody in 2010 had that list. This is called **survivorship bias**, because you only test on the survivors.

NICK stops you with [E008](../../errors/e008/) if you use `NIFTY50`. If you really want it, say so with [`allow survivorship`](../allow/). The result will then carry a reminder.

## When a stock leaves the index

You can only buy a stock while it’s in the universe. If one you own drops out, NICK keeps it until one of your exit rules fires.

To sell it straight away instead, add this line:

```nick
exit_when_leaving_universe execute_at price(next_open)
```

## If you write several

You may declare several universes and use them for different strategies. For now they’ll all be the NIFTY 50. More markets are planned.
