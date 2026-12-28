---
title: What NICK can’t do
description: The mistakes that are still yours to avoid.
---

NICK catches one kind of mistake very well: using something before it was known. It can’t catch these.

## Trying until you get lucky

If you test 200 versions and keep the best, that one is probably lucky, not clever. NICK doesn’t know how many you tried. [Hide some years and count your tries](../../start/make-it-yours/#two-habits-that-keep-you-honest).

## Knowing how history went

If you test “buy technology stocks in 2010”, you may have chosen it because you already know what happened. That knowledge is in your head, not in the file.

## Wrong data

NICK trusts the dates and prices it gets, also in your own files. If a file says a price is from Monday, NICK believes it.

## The real market

A backtest assumes your trades go through at the price in the data. In real life prices move while you trade, orders fail, and rules change. The [cost lines](../../language/costs/) help, but they’re estimates.

## Things NICK doesn’t have yet

- Prices within the day, such as every minute
- Markets other than the NIFTY 50, unless you [bring the prices](../../language/universe/#your-own-prices)
- A source for company results, ESG scores, economic figures and insider deals
- Stop orders, which sell during the day once the price falls to a level
- Buying one stock and betting against another as one trade
- Your own functions
- Sending real orders to a broker

## Found a way to cheat?

If you can get a strategy that uses the future past `nk check`, that’s a bug, and we’d love to see it. [Open an issue](https://github.com/Samarthpande1510/NICK/issues/new) with your file.
