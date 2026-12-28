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

## The two that come with NICK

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

You may declare several universes and use them for different strategies, such as the NIFTY 50 for one and your own stocks for another.

## Your own prices

You can use any daily prices you have in a CSV file, such as small companies, US stocks or crypto. A CSV is a plain table that Excel and Google Sheets can save. Put it next to your `.nick` file and name it here:

```nick
universe mine { prices(price.csv), members(member.csv) }
```

A file name with a space goes in double quotes: `prices("my prices.csv")`.

**`price.csv`** has one row per stock per day:

```text
date,symbol,open,high,low,close,volume
2024-01-01,ACME,100,104,99,103,25000
2024-01-02,ACME,103,105,101,102,18000
```

**`member.csv`** says when each stock was on your list. `end` is the first day it was off the list. Leave it empty if the stock is still on it.

```text
symbol,start,end
ACME,2020-01-01,
OLDCO,2020-01-01,2022-06-15
```

If you leave out `members`, you get [E008](../../errors/e008/), because NICK can’t know which failed companies are missing from your file. You can accept that with [`allow survivorship`](../allow/).

Two more files are optional:

| File | Columns | Example |
| --- | --- | --- |
| `splits(split.csv)` | `date, symbol, ratio` | `2` means one share became two |
| `dividends(dividend.csv)` | `date, symbol, amount` | money paid per share |

:::caution[Use the prices people really paid]
Many websites change old prices after a split. Those prices contain news from the future. Look for a setting like “unadjusted”. NICK can’t always tell, so it writes in the result what it assumed.
:::

To look for mistakes in a file, type `nk data check price.csv`.
