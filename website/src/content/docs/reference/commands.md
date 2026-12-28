---
title: Commands
description: Everything you can type after nk.
---

You type these in a terminal, in the folder where your files are.

## `nk check`: is it honest?

```bash
nk check my_first.nick
```

Reads the file and tells you if anything looks ahead, or if something is typed wrong. It takes a moment and needs no prices. You can check several files at once.

## `nk explain`: when is everything known?

```bash
nk explain my_first.nick
```

Shows when each signal is known and when each rule trades. [An example](../../start/time/#ask-nick-to-show-you)

## `nk run`: backtest it

```bash
nk run my_first.nick
```

Checks the file, then tests it. If you’ve downloaded real prices, it uses those. If not, it uses the made-up practice prices that come with NICK, and says so. [How to read the results](../../start/backtest/)

| Add this | To |
| --- | --- |
| `--start 2023-07-01` | begin on this day |
| `--end 2024-06-30` | stop on this day |
| `--capital 500000` | start with this much money (normally 1,000,000) |
| `--strategy name` | run only one strategy from the file |
| `--out folder` | save the results somewhere else (normally `results`) |
| `--data sample` | use the practice prices, even if you have real ones |
| `--data folder` | use the prices in another folder (normally `data/nifty50`) |

You can use several together:

```bash
nk run my_first.nick --start 2023-07-01 --end 2024-06-30 --capital 500000
```

## `nk fmt`: tidy it up

```bash
nk fmt my_first.nick
```

Fixes the spaces and the empty lines in your file, so that every NICK file looks alike. It never changes what the strategy does, and it keeps your comments. If the file has a typing mistake, it leaves it alone and shows you the mistake.

```nick frame="none" skip
// before
signal fast=sma( close,20 )
signal average   = sma(close,50)

// after
signal fast    = sma(close, 20)
signal average = sma(close, 50)
```

`nk fmt --check my_first.nick` only says if something would change.

## `nk lsp`: for your editor

You never type this one. Your editor starts it to show errors while you type. [Set up your editor](../editors/)

## `nk data`: get real prices

```bash
nk data download --start 2010-01-01
nk data nse
nk data check
```

1. `download` gets the list of stocks, splits and dividends, and a first set of prices from Yahoo Finance.
2. `nse` replaces every price with the one in the exchange’s own daily files. It takes 5 to 25 minutes the first time.
3. `check` looks for prices that seem odd. A few warnings are normal, because real prices sometimes jump.

To add newer days later, run the first two again.

`nk data check price.csv` looks for odd prices in [your own file](../../language/universe/#your-own-prices).

## `nk --version`

Shows which version you have.

## Update NICK

```bash
pip install --upgrade nick
```
