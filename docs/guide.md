# NICK guide

**No Information from Coming Knowledge.** A language for trading strategies whose compiler rejects look-ahead bias before anything runs.

Every value in NICK has a type that says *when* it becomes known. A strategy compiles only if each trade uses information that existed before the trade executes. The type system is the availability-type system of Fonseca (2026), *[Look-Ahead-Freedom as Temporal Non-Interference](https://arxiv.org/abs/2607.04958)*; NICK applies it to a strategy language with precisely typed built-ins.

```
universe nifty { NIFTY50_PIT }

strategy sma_cross on nifty {
    int fast = 20
    int slow = 50

    signal fast_ma @close = sma(close, fast)
    signal slow_ma @close = sma(close, slow)

    entry long when crosses_above(fast_ma, slow_ma) execute_at price(next_open)
    exit       when crosses_below(fast_ma, slow_ma) execute_at price(next_open)

    allocate 10 stocks equally best by returns(close, 60)

    assume {
        cost 0.1%
        interest 6%
    }
}
```

Change `next_open` to `close` and the compiler stops you:

```
error[NICK-E001]: enter long rule uses a value that is not known until close of t
 --> sma_cross.nick:10:21
   |
10 |     entry long when crosses_above(fast_ma, slow_ma) execute_at price(close)
   |                     ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^ known at close of t
  = note: the enter long rule executes at close of t; it may use only values known strictly before that
  = help: execute_at price(next_open), or lag the signal by one bar with [1]
  = try:  entry long when crosses_above(fast_ma, slow_ma) execute_at price(next_open)
```

## What it catches

| Leak | Example | Error |
| --- | --- | --- |
| trading at the bar that produced the signal | `close > sma(close, 20)` traded `at close` | E001 |
| reading ahead | `future(close, 1)`, `close[-1]` | E002 |
| full-sample statistics | `zscore(close)`, `minmax(volume)`, `quantile(r, 0.05)` | E003 |
| a model or pair ratio fitted on every year | `slope(close, close of "HDFCBANK")` | E003 |
| two-sided filters | `two_sided_ema(close, 10)` | E003 |
| a limit order at a later price | `price(next_open, limit = low[-1])` | E002 |
| centered windows | `sma(close, 21, center = true)` | E004 |
| revised data, back-adjusted prices | `fundamentals_latest.eps`, `economy_latest.inflation`, `adj_close` | E006 |
| fundamentals dated by period end | `known_at(period_end)` | E007 |
| insider deals used before they were disclosed | `known_at(trade_date)` | E007 |
| survivorship | today's NIFTY 50 list applied to 2010 | E008 |
| back-filling gaps | `bfill(volume)`, `interpolate(close)` | E010 |
| start-labelled resampling | `resample(close, "W", "last", align = "start")` | E011 |

It stays precise where a blunter checker would not: `future(close, 1)[1]` is today's close and is accepted, `future(open, 1)` is fine for a trade at the next close, and a centered window lagged by half its width is accepted. See [`corpus/`](../corpus) for 39 leaky and 33 clean strategies, and [`docs/spec.md`](spec.md) for the full language.

## Install

```
pip install nick
```

This needs Python 3.12 or newer. With [uv](https://docs.astral.sh/uv/) it is `uv tool install --python 3.12 nick`.

Or from the source:

```
git clone https://github.com/Samarthpande1510/NICK && cd NICK
pip install .
```

For development, `uv sync --python 3.12` and prefix commands with `uv run`.

Strategy files use the `.nick` extension.

## Use

```
nk check corpus/clean/c01_sma_cross.nick
nk run corpus/clean/c01_sma_cross.nick    # backtest on data/nifty50; --start, --end, --capital, --data
nk run corpus/clean/c01_sma_cross.nick --format json   # the same results for a program to read
nk explain corpus/clean/c16_breakout.nick
nk fmt my_strategy.nick                   # tidy the layout; --check only looks
nk lsp                                    # language server, started by your editor
nk data download --start 2010-01-01      # NIFTY 50 daily, into data/nifty50
nk data nse                              # then take every price from NSE's own daily files
nk data check
nk data check small.csv                  # look for mistakes in your own prices
```

`nk data download` uses the NIFTY 50 membership history in `src/nick/data/nifty50_membership.csv`, so each past date
has the members it really had, and it downloads every stock that was ever a member. The history comes from
[vishalvx/nifty-indices-datasets](https://github.com/vishalvx/nifty-indices-datasets) (MIT), reconstructed from NSE
Indices press releases; `tools/nifty50_membership.py` converts it. Its dates are month-ends, so a change can show up to
a month late. The changes of September 2025 and September 2026 were added by hand with their exact dates, from the NSE
Indices press releases; the download prints any difference from today's official list. 
`nk data nse` then replaces Yahoo's prices with the ones in NSE's own daily files. It also adds the stocks that Yahoo
no longer has (HDFC Ltd, Ranbaxy, ...) and trading days Yahoo misses, like budget Saturdays. The first run reads about
4,200 files and takes 5 to 25 minutes; they are kept in `data/nse_cache`. Splits and dividends still come from Yahoo.
`src/nick/data/nifty50_events.csv` lists what Yahoo doesn't have, each with its source: bonuses, demergers, rights
issues, mergers, delistings, the dividends of 7 stocks that no longer trade, and fixes for 18 dividends that come out wrong from Yahoo.

`nk run` checks the file, then backtests each strategy on the downloaded data. Without a download it uses
the practice prices in `src/nick/data/sample`: 60 made-up stocks in 2023 and 2024, written by `tools/sample_data.py`.
They show how NICK works and say nothing about real markets. `--data sample` picks them at any time. It prints the data used, the period,
when each rule trades, the costs and any assumptions, then the results (return, return per year, volatility, Sharpe,
largest drop, trades, costs paid), and saves `equity.csv` and `trades.csv` under `results/<strategy>/`. Trades fill at
the raw price of the chosen moment, in whole shares only; the money that doesn't buy a full share stays in cash. Splits
change the number of shares on their ex-date and dividends are paid in cash. A sale with no price that day waits for the
next price; a buy with no price is dropped. The notes in the report count both. A stock that leaves the index is kept
until an exit rule fires, or sold at once with `exit_when_leaving_universe execute_at price(next_open)`. If an entry and an exit
fire for the same stock on the same day, the run lists every such day as an error unless `on_conflict_exit` or
`on_conflict_entry` at the end of the entry line says which wins.

`--format json` prints the same results as JSON: the period, the numbers in `results` (percentages as decimals, `null` for
a number that doesn't exist), the `assumptions` and the `notes`. A file that doesn't pass the check gives `"ok": false` with its errors in
`diagnostics`, and the command ends with 1. It saves the same two CSV files.

### Your own prices

Name your CSV files in the universe block. This works for any daily market: small companies, US stocks, crypto.

```
universe small_companies {
    prices(small.csv),
    members(members.csv),
    splits(splits.csv),
    dividends(dividends.csv)
}
```

| File | Columns | |
| --- | --- | --- |
| `prices` | `date, symbol, open, high, low, close, volume` | One row per stock per day. Without a `symbol` column the file is one stock, named after the file. A folder works too, with one file per stock. |
| `members` | `symbol, start, end` | When each stock was in your universe. `end` is the first day it is out, or empty if it still is in. |
| `splits` | `date, symbol, ratio` | `2` means one share became two. |
| `dividends` | `date, symbol, amount` | Money per share. |

Only `prices` is needed, but without `members` you have to write `allow survivorship`. Columns can be in any order, extra
ones are ignored, and common names like `Ticker` or `Vol` work. NICK stops with the line number when it can't read a
date or a number, when a date could be day first or month first, and when a stock has two rows for one day.

Use prices as they were really traded. Many sites change old prices for later splits, and `Adj Close` always is. NICK never
reads `Adj Close`, and it refuses a splits file when the prices don't move on the day of the split. If you have no splits
file it can't tell, so the result says what it assumed. A market with prices on weekends counts 365 days in a year instead of 252.

### Costs and other assumptions

The `assume` block holds what the backtest assumes about the outside world. `cost` and `interest` are required, and so is
`best by` on the `allocate` line; write `0%` if you want none. The rest is optional:

```
assume {
    cost 0.1%                            # on every buy and sale
    interest 6%                          # yearly interest on idle cash
    fill at most 5% of volume            # big orders are cut, big sales take several days
    cost impact 10 bps at 1% of volume   # big orders cost more
    short costs 8%                       # yearly fee on open shorts
    delisting loses 30%                  # when a stock stops trading and the payout isn't known
}
```

`nk explain` prints when every signal is known and when every rule trades:

```
signals (known at)
  hh  close of t-1   declared @close of t-1

rules
  [ok ] enter long  uses data known at open of t, trades at close of t
  [ok ] exit        uses data known at open of t, trades at open of t+1
```

## How it is tested

The checker is checked against a second, independent definition of look-ahead. A slow reference evaluator computes every strategy bar by bar; the leak oracle then randomises every piece of data not yet known when a trade executes (prices, volumes, index membership, future filings and restatements, corporate actions) and confirms the decision does not change.

- every corpus strategy gets its expected verdict, and the oracle witnesses every leak;
- Hypothesis generates hundreds of random strategies from the whole language, and whenever the checker accepts one, the oracle must find nothing.

```
uv run pytest
```

## Data

Prices come from NSE's daily files, and splits and dividends from Yahoo Finance, corrected from NSE's files. NICK stores raw prices with a dated table of splits, bonuses, demergers, rights issues and dividends, then adjusts windows point-in-time (back-adjusted prices leak, as Tu, Xiang and Huang 2026 show). NIFTY 50 membership history is bundled up to December 2026, and `nk run` says so when a backtest goes past that. Strategies on `NIFTY50`, today's list, must state `allow survivorship`, and the bias is reported with every result.

## Status

Done: language, type checker, reference evaluator, leak oracle, data loader, backtest engine, prices from NSE's own files. Next: packaging.

## References

- Fonseca (2026). Look-Ahead-Freedom as Temporal Non-Interference.
- Tu, Xiang and Huang (2026). Adjustment-Anchor Dependence in Formulaic Alpha Languages.
