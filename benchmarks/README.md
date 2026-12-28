# Tests for the paper

The plan, what counts as a pass and every later change are in [PROTOCOL.md](PROTOCOL.md). It was committed before any of
these tests ran. The numbers below come from the files in `results/`.

All prices in tests 1 to 4 are made up from a fixed seed, so they don't say whether a strategy makes money. Test 5 uses real ones.

## Test 1: does NICK catch look-ahead mistakes?

**Mistakes published by other people.** 25 different ones, from GitHub issues, tool documentation and articles. Each is in
[outside/cases.py](outside/cases.py) with its links, once with the mistake and once fixed.

| | Result |
| --- | --- |
| versions with the mistake that NICK rejects for a timing error | 25 of 25 |
| fixed versions that NICK rejects | 0 of 25 |
| versions with the mistake where changing the future changes a decision | 25 of 25 |

Another 10 mistakes can't be written in NICK at all, for example a model trained on all the years, and 3 can be written and
NICK does not see them: settings picked on the test years, stocks picked with hindsight, and wrong dates in the data.

**Random strategies.** 10,000, of which 9,543 are different.

| | Count |
| --- | --- |
| accepted | 4,106 |
| accepted, and a leak found | 0 |
| rejected | 5,894 |
| rejected, and a leak found | 3,099 |

A random strategy can be as empty as `open < open`, which always gives the same answer and can't leak. 1,588 different
accepted strategies gave more than one answer, so those are the ones that really test the claim. For the same reason, no
leak was found in 2,795 rejected ones: some are empty, some are wrongly rejected, and in some the leak was not hit.

## Test 2: do other tools notice?

The same 25 mistakes, in vectorbt 1.2.3 and with a simple check that runs the strategy again on shorter data and looks for
old signals that changed.

| | With the mistake | Fixed |
| --- | --- | --- |
| NICK rejects it | 25 | 0 |
| vectorbt warns or stops | 0 | 0 |
| running again on shorter data notices | 17 | 0 |

The rerun check misses the 4 mistakes where a trade fills on the same day, no later than its signal is known, and the 4 where the
data file itself holds later knowledge (adjusted prices, restated results, today's index members, results dated by quarter
end). In both cases the old signals stay the same.

In Backtrader 1.9.78.123, one example of each of the 9 kinds:

- 7 ran without a word.
- Reading tomorrow's price stopped with `IndexError: array index out of range`, on the last day only. With a check for the
  last day it ran without a word.
- A same-day mistake needs `set_coc(True)`, because Backtrader normally fills an order on the next day. With that switch it
  ran without a word. vectorbt's `from_signals` normally fills at the close of the signal's own day.

These tools don't promise to find look-ahead. This only shows that the user gets no warning.

## Test 3: are NICK's trades right?

9 strategies written again for vectorbt and Backtrader: averages crossing, z-score, momentum ranking, RSI, breakout with a time
limit, stop-loss with a profit target, a short, more money for calm stocks, and trades at the close. 10 stocks, 750 days,
1,786 trades in NICK.

**All 9 give the same trades in all three tools**: stock, day, price and number of shares. The final values differ by less than
one part in 10^14.

The first run agreed on 8. The ninth, RSI, showed a bug in NICK, which started the index from a single day's change
instead of the average of the first 14. The result before the fix is in `test3_engine_before_fix.csv`.

The three versions were written by the same author, so a wrong idea about how trading works would be in all of them.
`ema` is not covered: NICK starts it from the first price, Backtrader from a simple average.

## Test 4: speed

**Checking.** The slowest of the 53 corpus files takes 0.0018 seconds. A made-up strategy with 10 signals takes 0.003 s, with 100 0.027 s and with 1,000 0.64 s.

**Backtesting.** The strategy where two averages cross, on one core of a 2.1 GHz Intel Xeon. Median of 7 runs.

| Stocks | Years | NICK | vectorbt | Backtrader |
| --- | --- | --- | --- | --- |
| 10 | 1 | 0.03 s | 0.02 s | 0.14 s |
| 50 | 1 | 0.04 s | 0.03 s | 0.64 s |
| 200 | 1 | 0.06 s | 0.08 s | 3.04 s |
| 500 | 1 | 0.10 s | 0.17 s | 8.28 s |
| 10 | 5 | 0.18 s | 0.03 s | 0.68 s |
| 50 | 5 | 0.21 s | 0.08 s | 3.27 s |
| 200 | 5 | 0.31 s | 0.25 s | 14 s |
| 500 | 5 | 0.49 s | 0.61 s | 40 s |
| 10 | 15 | 0.54 s | 0.06 s | 2.20 s |
| 50 | 15 | 0.66 s | 0.19 s | 10 s |
| 200 | 15 | 0.93 s | 0.69 s | 42 s |
| 500 | 15 | 1.65 s | 1.86 s | 134 s (one run) |

Both pass marks are met: under 0.1 seconds for a corpus file, and under 10 seconds for 50 stocks over 15 years.

This is one simple strategy with 10 slots, so it is not a general ranking of the tools. Loading data is not included, and
neither is vectorbt's first run, in which it compiles itself. The Backtrader version works out share counts in Python on
every day, which is part of its time.

## Test 5: how much does look-ahead change results on real prices?

NIFTY 50, 2010 to 2026, prices from NSE's daily files, 0.1% for each buy and sale. Each strategy is run with the mistake and
without it, in NICK's engine. All numbers are returns per year.

**In 15 of 31 strategies the mistake made the result look better, in 9 it made it look worse, and in 7 there is no clear
difference.** Better or worse means that the whole 95% range is on that side of zero, even if the change is small. So look-ahead doesn't always flatter a strategy. It makes the number wrong, and you can't tell in
which direction.

**Part B, one missing shift.** 8 ordinary strategies. The only change is that orders fill at the open of the day whose close
decided them. Every result moves by at least 8 points a year.

| Strategy | With the mistake | Fixed | Difference, points a year | 95% range |
| --- | --- | --- | --- | --- |
| breakout 10 days | 66.0% | -1.4% | +67.5 | +60.4 to +75.4 |
| calm stocks | 65.9% | 2.3% | +63.6 | +57.6 to +70.3 |
| top momentum | 49.2% | -2.2% | +51.4 | +45.5 to +57.9 |
| stop loss | 35.3% | 8.6% | +26.6 | +18.1 to +35.1 |
| sma cross | 14.5% | 5.8% | +8.7 | +7.1 to +10.3 |
| rsi | -11.2% | 11.2% | -22.3 | -25.7 to -19.4 |
| short the high | -37.5% | -7.4% | -30.1 | -34.4 to -26.0 |
| zscore | -34.8% | 3.1% | -37.9 | -43.2 to -32.8 |

The mistake credits the strategy with the move of the day that gave the signal. That helps if it buys after a rise, and
hurts if it buys after a fall or shorts after a rise.

**Part A, published mistakes.** 23 of the 25 examples from test 1. The other two need company results.

| Strategy | With the mistake | Fixed | Difference, points a year | 95% range |
| --- | --- | --- | --- | --- |
| exit on next candle | 38.6% | -5.6% | +44.2 | +39.7 to +49.0 |
| week labelled at its start | 30.8% | 3.9% | +26.9 | +24.7 to +29.6 |
| chikou span | 30.7% | 4.2% | +26.5 | +23.4 to +30.1 |
| close signal filled at open | 27.0% | 4.6% | +22.4 | +20.4 to +24.5 |
| tomorrows return | 23.7% | 4.7% | +18.9 | +17.2 to +21.2 |
| swing low on its own day | 19.5% | 4.1% | +15.4 | +13.4 to +17.4 |
| shooting star | 5.8% | -5.8% | +11.7 | +10.6 to +12.9 |
| month high before it happens | 16.1% | 5.4% | +10.7 | +9.0 to +12.5 |
| todays index members | 10.3% | 4.8% | +5.6 | +3.7 to +7.4 |
| whole history minmax | 4.5% | 1.6% | +2.9 | -0.0 to +5.9 |
| filled at the signal close | 6.4% | 4.6% | +1.8 | +1.5 to +2.2 |
| whole history zscore | 1.9% | 1.6% | +0.3 | -1.4 to +2.0 |
| todays range at the open | 4.9% | 4.8% | +0.1 | -0.9 to +1.1 |
| adjusted price level | 4.8% | 4.8% | +0.0 | -1.0 to +1.0 |
| group mean of all rows | 4.6% | 4.8% | -0.1 | -0.3 to -0.0 |
| mean of the file | 5.3% | 5.4% | -0.2 | -0.4 to -0.0 |
| backfilled atr | 4.2% | 4.5% | -0.3 | -0.9 to +0.1 |
| whole history threshold | 3.1% | 4.5% | -1.3 | -3.4 to +0.6 |
| bands from all residuals | 0.7% | 2.3% | -1.6 | -3.7 to +0.3 |
| size by highest price | 1.2% | 4.2% | -3.0 | -4.6 to -1.4 |
| gap traded at the open | 5.0% | 8.2% | -3.2 | -4.4 to -2.1 |
| centered average | -19.9% | 4.7% | -24.7 | -27.3 to -22.3 |
| centered dpo | -22.5% | 5.3% | -27.7 | -31.3 to -24.5 |

The median is +0.3 points, but it hides two groups. Reading later prices directly moves the result a lot. Averages over the
whole history hardly move it, which is what we expected. Two of the three centered windows make the result much worse,
because a price above its centered average tends to fall next.

**How much is luck?** Running each fixed strategy one day late, which is not cheating, moves its result by 1.1 points in the
middle case and never by more than 2.1.

**Other settings.** The medians, in points a year:

| | Part A | Part B |
| --- | --- | --- |
| main | +0.3 | +17.7 |
| no costs | +0.3 | +18.0 |
| 2010 to mid-2018 | +1.1 | +18.5 |
| mid-2018 to 2026 | +0.1 | +15.9 |
| 10 stocks instead of 50 | +2.8 | not run |

In part B the same 5 strategies look better and the same 3 look worse every time.

One comparison was not in the plan: buying every member and holding it until it leaves the index made 11.3% a year. None of
the 31 fixed strategies beat that.

**Two versions of the data.** The first run had no dividends for 7 stocks that no longer trade. They were added afterwards
from NSE's corporate-action files, together with fixes for 18 dividends that came out wrong from Yahoo, and everything was run again. The
tables show the second run. The answer didn't change: no difference in the two tables above moved by more than 0.4 points,
and no strategy switched between looking better and looking worse. One changed from no clear difference to slightly worse
(group mean of all rows, -0.1 points in both runs). The first results are in `results/test5_real_first_data.csv`.

## Test 6: the other languages that refuse look-ahead

[sigc](https://github.com/esploro-group/sigc) and [weir](https://github.com/Dodaflop1/weir) also refuse look-ahead when a
strategy is compiled. Both were built from their newest commit on 28 December 2026. The rules were committed before either
was run. The code of every version is in [outside/rivals.py](outside/rivals.py).

**The 25 published mistakes of test 1**

| | NICK | weir | sigc |
| --- | --- | --- | --- |
| caught: refused, with an error about look-ahead | 25 | 19 | 7 |
| warned | 0 | 1 | 0 |
| can't happen: only the safe form exists | 0 | 5 | 7 |
| can't be written: the feature is missing | 0 | 0 | 3 |
| missed | 0 | 0 | 4 |
| missed, in the data: the mistake is inside a file | 0 | 0 | 4 |
| fixed versions refused | 0 of 25 | 0 of 25 | 0 of 22 |

**weir let none of the 25 through without a word, so on this test it does as well as NICK.** The one that only gets a warning
is a trade at the close that decided it. NICK's own column is not a fair win: the 25 were kept because they can be written in NICK.

The 4 that sigc missed are all about the price a trade fills at. A sigc backtest holds a position from the very close its
signal used, unless the signal is lagged by hand. Three of the 4 are trades at the open, which sigc has no word for. They were
written by giving it the opening prices as the traded prices. If those three are counted as "can't be written", it missed 1.

The 4 in the data are adjusted prices, quarter-end dates, restated results and today's index members. In sigc a file is just
numbers. weir and NICK catch them only when they are told what the data is. With the same data described wrongly, weir
accepted all 4 (for index members it warns only with 50 stocks or more over 3 years), and NICK can't see a wrongly described file either.

**The 13 mistakes that NICK can't write (10) or can't see (3)**

| | weir | sigc |
| --- | --- | --- |
| caught | 6 | 0 |
| can't happen | 1 | 0 |
| can't be written | 3 | 8 |
| missed | 2 | 2 |
| missed, in the data | 1 | 3 |

**Their own examples in NICK.** Of the 14 look-ahead examples in the documentation of sigc and weir, NICK catches 11. One
can't happen, and two can't be written: reading the next row's date, and asking whether a stock will be delisted.

**What they do better than NICK**

- weir catches 6 mistakes that NICK has no way to write: a regression or a pair ratio fitted on all the data, two-sided
  filters, a limit order at a future price, revised economic figures, and dealings used before they were disclosed.
- weir handles intraday prices, stops and limit orders, live trading, and events with their time of publication. NICK has only daily bars.
- When you search for the best setting, both can report a Sharpe ratio corrected for the number of tries. weir also reports
  the chance of overfitting. NICK has neither.

**What only NICK does here**

- You write the moment of each trade, open or close, and that moment is checked. A market order in weir is always
  decided at the close and filled at the next open, so buying at today's close on what was known at the open can't be written in a weir strategy.
- The history of the NIFTY 50's members is built in, and a strategy on today's list is refused.
- There is a written proof for the checker. We found none in the documentation of the other two, which rely on tests.

**Limits.** The same person wrote NICK and all these versions, and had read both projects' documentation before writing the
rules. Both projects change every week. Their authors should be asked to check their column before the paper is sent anywhere.

## What the tests changed in NICK

Test 3 and the [soundness proof](../docs/soundness.md) found four bugs. One of them was a real hole in the checker: a week
with a Saturday session could be read early. 10,000 random strategies had not found it, because their calendars had no
weekend sessions. All four are fixed, and each has a test.

Writing test 5 showed one more: `on conflict` right after a `cost` line was a syntax error. That is fixed too.

## Limits

- One author chose the outside examples, wrote the NICK versions and wrote the checker. Someone else should check them.
- 25 examples show that NICK handles the known kinds of mistake. They don't show how common each kind is.
- Test 5 is one index, daily prices and 31 simple strategies.

## Run them

vectorbt and Backtrader need their own environment:

```
python benchmarks/test1_catch.py        # about 5 minutes on 4 cores

uv venv --python 3.12 /tmp/bench
uv pip install --python /tmp/bench/bin/python -e . vectorbt==1.2.3 backtrader==1.9.78.123
/tmp/bench/bin/python benchmarks/test2_others.py
/tmp/bench/bin/python benchmarks/test3_engine.py
taskset -c 0 /tmp/bench/bin/python benchmarks/test4_speed.py    # about 20 minutes, Linux
/tmp/bench/bin/python benchmarks/test5_real.py data/nifty50     # about 10 minutes on 4 cores, needs `nk data nse` and pyarrow
```

Test 6 runs other people's code, so do it without network access and away from your own files. Build weir and sigc's Python
bindings (`crates/pysigc`) from the commits in PROTOCOL.md, in one environment with pandas:

```
python benchmarks/test6_rivals.py weir benchmarks/results
python benchmarks/test6_rivals.py sigc benchmarks/results
python benchmarks/test6_rivals.py nick benchmarks/results       # in NICK's own environment
```

## Reference

Fonseca (2026). *Look-Ahead-Freedom as Temporal Non-Interference*. arXiv:2607.04958. The availability types that NICK's
checker implements are from this paper.
