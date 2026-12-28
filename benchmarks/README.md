# Tests for the paper

The plan, what counts as a pass and every later change are in [PROTOCOL.md](PROTOCOL.md). It was committed before any of
these tests ran. The numbers below come from the files in `results/`.

All prices in tests 1 to 4 are made up from a fixed seed, so they don't say whether a strategy makes money. Tests 5 and 7 use real ones.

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

**In 15 of 31 strategies the mistake made the result look better, in 8 it made it look worse, and in 8 there is no clear
difference.** Better or worse means that the whole 95% range is on that side of zero, even if the change is small. So look-ahead doesn't always flatter a strategy. It makes the number wrong, and you can't tell in
which direction.

**Part B, one missing shift.** 8 ordinary strategies. The only change is that orders fill at the open of the day whose close
decided them. Every result moves by at least 8 points a year.

| Strategy | With the mistake | Fixed | Difference, points a year | 95% range |
| --- | --- | --- | --- | --- |
| breakout 10 days | 66.1% | -1.6% | +67.7 | +60.8 to +75.8 |
| calm stocks | 65.8% | 2.2% | +63.6 | +57.6 to +70.3 |
| top momentum | 48.9% | -2.5% | +51.5 | +45.6 to +57.9 |
| stop loss | 35.3% | 8.6% | +26.7 | +18.1 to +35.0 |
| sma cross | 14.7% | 6.0% | +8.7 | +7.2 to +10.4 |
| rsi | -11.4% | 10.9% | -22.3 | -25.6 to -19.3 |
| short the high | -37.5% | -7.1% | -30.5 | -34.7 to -26.3 |
| zscore | -34.8% | 3.1% | -38.0 | -43.2 to -32.7 |

The mistake credits the strategy with the move of the day that gave the signal. That helps if it buys after a rise, and
hurts if it buys after a fall or shorts after a rise.

**Part A, published mistakes.** 23 of the 25 examples from test 1. The other two need company results.

| Strategy | With the mistake | Fixed | Difference, points a year | 95% range |
| --- | --- | --- | --- | --- |
| exit on next candle | 38.5% | -5.6% | +44.1 | +39.6 to +48.9 |
| week labelled at its start | 30.7% | 3.8% | +26.8 | +24.6 to +29.5 |
| chikou span | 30.6% | 4.1% | +26.5 | +23.4 to +30.1 |
| close signal filled at open | 26.9% | 4.6% | +22.3 | +20.4 to +24.5 |
| tomorrows return | 23.6% | 4.7% | +19.0 | +17.3 to +21.3 |
| swing low on its own day | 19.4% | 4.1% | +15.4 | +13.4 to +17.4 |
| shooting star | 5.9% | -5.8% | +11.7 | +10.6 to +12.9 |
| month high before it happens | 16.1% | 5.4% | +10.7 | +8.9 to +12.5 |
| todays index members | 10.3% | 4.7% | +5.6 | +3.8 to +7.5 |
| whole history minmax | 4.5% | 1.6% | +2.8 | -0.0 to +5.9 |
| filled at the signal close | 6.3% | 4.5% | +1.8 | +1.5 to +2.2 |
| whole history zscore | 1.9% | 1.6% | +0.3 | -1.4 to +2.0 |
| todays range at the open | 4.9% | 4.7% | +0.2 | -0.8 to +1.2 |
| adjusted price level | 4.8% | 4.7% | +0.0 | -1.1 to +1.0 |
| group mean of all rows | 4.6% | 4.7% | -0.1 | -0.2 to +0.1 |
| mean of the file | 5.2% | 5.4% | -0.2 | -0.4 to -0.0 |
| backfilled atr | 4.1% | 4.4% | -0.3 | -0.9 to +0.1 |
| whole history threshold | 3.1% | 4.4% | -1.4 | -3.4 to +0.6 |
| bands from all residuals | 0.7% | 2.3% | -1.6 | -3.7 to +0.3 |
| size by highest price | 1.1% | 4.3% | -3.1 | -4.7 to -1.5 |
| gap traded at the open | 4.9% | 8.2% | -3.3 | -4.5 to -2.1 |
| centered average | -20.0% | 4.7% | -24.6 | -27.3 to -22.3 |
| centered dpo | -22.5% | 5.2% | -27.7 | -31.3 to -24.5 |

The median is +0.3 points, but it hides two groups. Reading later prices directly moves the result a lot. Averages over the
whole history hardly move it, which is what we expected. Two of the three centered windows make the result much worse,
because a price above its centered average tends to fall next.

**How much is luck?** Running each fixed strategy one day late, which is not cheating, moves its result by 1.1 points in the
middle case and never by more than 2.4.

**Other settings.** The medians, in points a year:

| | Part A | Part B |
| --- | --- | --- |
| main | +0.3 | +17.7 |
| no costs | +0.3 | +18.1 |
| 2010 to mid-2018 | +1.1 | +18.6 |
| mid-2018 to 2026 | +0.1 | +15.9 |
| 10 stocks instead of 50 | +2.9 | not run |

In part B the same 5 strategies look better and the same 3 look worse every time.

One comparison was not in the plan: buying every member and holding it until it leaves the index made 11.2% a year. None of
the 31 fixed strategies beat that.

**Three versions of the data.** The first run had no dividends for 7 stocks that no longer trade. They were added afterwards
from NSE's corporate-action files, together with fixes for 18 dividends that came out wrong from Yahoo, and everything was run again. The
answer didn't change: no difference moved by more than 0.4 points, and no strategy switched between looking better and looking worse. One changed from no clear difference to slightly worse
(group mean of all rows, -0.1 points in both runs). The first results are in `results/test5_real_first_data.csv`.

Then test 7 found wrong dates in the member list. 16 were wrong, by 1 to 31 days, and everything was run a third time with
the real ones. **The tables show this third run.** Again no difference moved by more than 0.4 points and no strategy switched
sides. Group mean of all rows went back to no clear difference. The second results are in `results/test5_real_old_dates.csv`.

## Test 7: does our data rebuild a real index?

NSE publishes the NIFTY50 Equal Weight index: the NIFTY 50 stocks with the same money in each. We rebuilt it from our own
prices, dividends, splits and member list, and compared every trading day from 18 April 2017 to 24 December 2026. This
checks the data. A small script does the sums, because NICK can't rebalance stocks it already holds.

| Price version | Pass mark | As planned | Our wrong dates fixed | and NSE's real calendar |
| --- | --- | --- | --- | --- |
| gap in return per year, points | 0.25 | +0.14 | +0.02 | -0.02 |
| largest gap in one calendar year, points | 1 | 0.90 (2019) | 0.35 (2020) | 0.34 (2025) |
| tracking error, % a year | 0.5 | 0.44 | 0.40 | 0.12 |
| middle daily difference, points | | 0.0011 | 0.0009 | 0.0002 |
| days that differ by more than 0.05 points, of 2,402 | | 73 | 52 | 9 |

**It passes as planned.** The two columns on the right were made after seeing the first result, so they show where the gap
comes from and are not the result of the test. With dividends, our 5-year return is 0.02 points a year below NSE's
factsheet of 30 November 2026 (pass mark 0.25).

**Where the gap comes from:**

- **Our member list had 8 wrong dates.** Six are a few days late. Nestle came in on 27 September 2019, a month
  later than in our list, and LTIMindtree on 13 July 2023, not 1 July. In both cases our list knew the new member before NSE
  announced it, which is a small look-ahead in the data. NICK can't see that kind. They are fixed now, and the dates
  before 2017 were checked against NSE's press releases too. 8 more were wrong.
- **NSE skipped a rebalance.** It put off the one of March 2020 because of Covid. That is the script's calendar, not our data.
- **5 days, not 3.** Until 2020 the numbers only fit if the weights were set with prices from 5 trading days before the
  change. We found that by trying 1 to 6 days, not in a document.
- **Special dividends.** On 6 of the 9 days left, one dividend counts as special for only one side. NSE looks at the price on
  the day of the announcement, and we only have the ex-date. The size of each gap fits this.
- **Tata Motors' split.** The largest one left, 0.21 points on 12 November 2025, is the first trading day of the company it
  split off. NSE still held it, and we had put its value back in the old company.
- **Unexplained:** 2 days in 2017, both just over 0.05 points. Smaller daily differences in 2017 aren't explained either.

All days are in `results/test7_big_days.csv`. The index values can't be shared, so only differences are in the repo. NSE's daily
files start in 2017 for this index, so prices and dividends from 2010 to 2017 are not checked this way.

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
/tmp/bench/bin/python benchmarks/test5_real.py data/nifty50_paper_2026-12-28_dates     # about 10 minutes on 4 cores, needs `nk data nse` and pyarrow
python benchmarks/test7_index.py data/nifty50_paper_2026-12-28 --index data/index_cache    # downloads 2,400 small files the first time
```

## Reference

Fonseca (2026). *Look-Ahead-Freedom as Temporal Non-Interference*. arXiv:2607.04958. The availability types that NICK's
checker implements are from this paper.
