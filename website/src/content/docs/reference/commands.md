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
| `--format json` | get the results in a form [your own program can read](#results-for-your-own-program) |
| `--data sample` | use the practice prices, even if you have real ones |
| `--data folder` | use the prices in another folder (normally `data/nifty50`) |

You can use several together:

```bash
nk run my_first.nick --start 2023-07-01 --end 2024-06-30 --capital 500000
```

### Results for your own program

```bash
nk run my_first.nick --end 2023-12-31 --format json
```

This prints the same results as JSON, a format that nearly every programming language can read. Use it to compare many strategies without copying numbers by hand. Here’s [your first strategy](../../start/backtest/), with the long numbers shortened:

```json
{
  "file": "my_first.nick",
  "ok": true,
  "strategies": [
    {
      "name": "my_first",
      "universe": "nifty",
      "ok": true,
      "period": {
        "start": "2023-01-02",
        "end": "2023-12-29",
        "days": 246
      },
      "capital": 1000000.0,
      "results": {
        "final_value": 1121770.81,
        "total_return": 0.122,
        "cagr": 0.125,
        "volatility": 0.133,
        "sharpe": 0.96,
        "max_drawdown": -0.118,
        "trades": 35,
        "win_rate": 0.48,
        "costs_paid": 5992.07,
        "interest": 19018.78,
        "short_fees": 0.0
      },
      "assumptions": [],
      "notes": [
        "made-up prices, so this says nothing about real markets"
      ],
      "saved": {
        "equity": "results/my_first/equity.csv",
        "trades": "results/my_first/trades.csv"
      }
    }
  ]
}
```

- `cagr` is the return per year, and `max_drawdown` is the worst fall from a high point.
- Percentages are written as decimals, so `0.122` is 12.2%. A number that doesn’t exist is `null`, like `win_rate` when nothing was sold.
- `notes` has the notes you’d see in the normal report. Read them, because they can change what the result means.
- `assumptions` lists what you accepted with [`allow`](../../language/allow/).
- If the file has a mistake, `ok` is `false`. Errors that `nk check` finds are in `diagnostics`. Other problems, like dates with no trading days, are in `error`.

This Python script runs every strategy in a folder and puts the best [Sharpe ratio](../words/) first:

```python title="compare.py"
import json
import subprocess
from pathlib import Path

results = []
for file in Path(".").glob("*.nick"):
    command = ["nk", "run", str(file), "--format", "json"]
    out = subprocess.run(command, capture_output=True, text=True)
    for s in json.loads(out.stdout)["strategies"]:
        if s["ok"] and s["results"]["sharpe"] is not None:
            results.append((s["results"]["sharpe"], s["name"]))

for sharpe, name in sorted(results, reverse=True):
    print(name, round(sharpe, 2))
```

Be careful with the winner. If you try enough strategies, one of them looks good by luck, so [test it on prices you haven’t used](../../start/make-it-yours/).

`nk check my_first.nick --format json` gives you only the errors, as a list with one entry for each file.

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
