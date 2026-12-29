# Tests for the paper

The plan, what counts as a pass and every later change are in [PROTOCOL.md](PROTOCOL.md). It was committed before any of
these tests ran. The numbers below come from the files in `results/`.

All prices in tests 1 to 4 are made up from a fixed seed, so they don't say whether a strategy makes money. Tests 5, 7, 12 and 13 use real ones.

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
every day, which is part of its time. NICK's engine has been made faster since, see test 8. This table was not made again.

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

## Test 8: NICK against weir, head to head

weir is the closest language to NICK, so it got a longer comparison. The [plan](PROTOCOL.md) was committed before any of it was
run. weir is version 0.9.0, commit 78b0142, with its fast Rust engine.

| | NICK | weir | better |
| --- | --- | --- | --- |
| A. trade times that cheat: refused, or can't be written | 18 of 18 | 14 of 18, the other 4 only warn | NICK |
| A. honest trade times accepted without a warning | 30 of 30 | 20 of 30 | NICK |
| B. leaking random rules let through, of 2,961 | 0 | 0 | same |
| B. random rules refused although no leak was found, of 2,039 | 247 | 499 | NICK |
| C. the same trades, 8 strategies, 1,469 trades | all | all | same |
| D. checking a strategy with 1,000 signals | 0.76 s | 4.95 s | NICK |
| D. backtest, 500 stocks over 15 years | 1.05 s | 2.23 s | NICK |
| D. backtest, 10 stocks over 15 years | 0.17 s | 0.05 s | weir |

**A. When a trade may happen.** 6 kinds of data, 4 moments to trade, entry and exit: 48 combinations. NICK was designed around
these moments, so this part suits it. In weir a market order is decided at the close and filled at the next open. Of the 30 honest combinations, 8
get a warning and 2 can't be written. The 4 cheating ones that only warn are trades at a close that was used to decide them, and they still run.

**B. Random rules.** 5,000 rules, 4,901 of them different. A third program changed the future and watched for a different
answer. Neither language let a leak through. weir refused every rule that NICK refused, and 252 more. Most of those look forward and then back by at least as
much, like `high[-1][3]`, which is only the past. weir refuses any look forward, which is simpler to explain, and few people would
write such a rule. The 247 are an upper limit: a leak may be there without the third program finding it.

**C. The same trades.** Stock, side, days and prices are the same for every closed trade. Share counts were not compared,
because weir gives each stock its own money.

**D. Speed.** Seconds on one core, two averages crossing, median of 7.

| Stocks | Years | NICK before | NICK now | weir |
| --- | --- | --- | --- | --- |
| 10 | 1 | 0.051 | 0.011 | 0.027 |
| 50 | 1 | 0.069 | 0.017 | 0.098 |
| 200 | 1 | 0.123 | 0.033 | 0.364 |
| 500 | 1 | 0.247 | 0.066 | 0.901 |
| 10 | 5 | 0.267 | 0.058 | 0.036 |
| 50 | 5 | 0.357 | 0.089 | 0.137 |
| 200 | 5 | 0.656 | 0.172 | 0.589 |
| 500 | 5 | 1.347 | 0.362 | 1.520 |
| 10 | 15 | 0.829 | 0.170 | 0.051 |
| 50 | 15 | 1.101 | 0.260 | 0.260 |
| 200 | 15 | 2.136 | 0.533 | 0.957 |
| 500 | 15 | 4.016 | 1.049 | 2.231 |

**In the planned run NICK lost on the long backtests.** It worked out every average again on every day. Now it does all days at once, with
exactly the same numbers. The table was made after that change, so the planned result is the "before" column.

The change was made while looking at this one strategy, so all 8 strategies were timed too, on 200 stocks over 15 years (not in
the plan, median of 5):

| | NICK before | NICK now | weir |
| --- | --- | --- | --- |
| two averages crossing | 2.02 | 0.54 | 1.00 |
| z-score | 2.35 | 0.71 | 1.04 |
| momentum ranking | 1.87 | 0.60 | 1.13 |
| RSI | 1.79 | 0.60 | 1.06 |
| breakout, out after 10 days | 1.68 | 0.89 | 1.08 |
| stop loss and profit target | 2.57 | 1.38 | 1.07 |
| shorting the high | 2.37 | 0.63 | 1.22 |
| calm stocks | 4.14 | 1.03 | 1.00 |

NICK is faster on 6, about equal on 1 and slower on 1, the one whose exits depend on the price you paid. Two runs of the
same thing differed by up to 20%, and more for the shortest times. weir also works out more figures in each run, and it can run on live and intraday prices.

**What NICK should improve**

- Mistakes it has no way to write yet: a regression fitted on all the data, pair ratios, two-sided filters, revised
  economic figures, and the dates on which dealings were disclosed. weir catches all of these. Test 10: NICK can write these now.
- Stop and limit orders, intraday prices and live trading. weir has all three.
- A Sharpe ratio corrected for the number of settings tried, and the chance of overfitting.
- A check on units, such as comparing a price with a volume, which weir refuses.
- Speed with few stocks over many years, and for exits that depend on the price you paid.

**What the paper can say**

- NICK checks the exact moment of each trade. It got all 48 combinations right. weir has no way to write some of them, and only warns about others.
- NICK refused about half as many leak-free random rules as weir, and neither let a leak through.
- NICK checks strategies faster, 2 to 6 times here, and is faster in most daily backtests with 200 stocks or more.
- NICK has the NIFTY 50's member history built in and a written proof. We found no proof in weir's documentation.

It can't say that NICK is better at everything, that it catches more than weir, or that it was the first such language.

**Limits.** The author of NICK planned this and wrote both versions. Random rules are not what people write. Speed was measured on one
machine. weir's author should be asked to check the weir code before the paper is sent anywhere.

## Test 11: planted mistakes

[test11_planted.py](test11_planted.py) takes 58 strategies without a mistake and plants one mistake at a time, wherever it fits. That gives
1,006 different programs with the originals. Changing the future decides which of them really leak: 789 do, in 216 no leak was found, and 1 has no answer.

| | Leaking programs caught, of 789 | Refused with no leak found, of 216 |
| --- | --- | --- |
| NICK | 789 (100%, range 99.5 to 100) | 110 (51%) |
| a search for suspicious words | 444 (56%) | 74 (34%) |
| running again on shorter data | 394 (50%) | 7 (3%) |

NICK accepts all 58 originals. The 110 are planted changes that happen to do no harm. 59 of them use adjusted prices, where the adjustment can cancel
out, and 36 fill gaps from later values. NICK looks at when a value is known, not at whether it matters, so it refuses these too.

The rerun mostly misses early fills, adjusted prices and today's members, because old signals stay the same. Its 7 false alarms are all on the last day of
the shorter data, where the next open is missing or a week looks finished.

**Random strategies.** 4,000 new ones. 2,246 leak and NICK refused all of them. It also refused 201 of the 1,754 with no leak found (11%).

**Taking one rule away** lets these leaks through:

| Rule taken away | Planted, of 789 | Random, of 2,246 |
| --- | --- | --- |
| reading ahead | 181 | 109 |
| back-fills | 146 | 5 |
| "strictly before" (becomes "at or before") | 129 | 790 |
| revised data and adjusted prices | 92 | 0 |
| today's members | 58 | 0 |
| whole history | 45 | 18 |
| centered windows | 41 | 3 |
| publication dates | 3 | 0 |
| periods labelled at the start | 3 | 0 |

A clock with whole days only, no open or close, lets 361 and 1,849 through if a value of the same day may be used. If it may not, nothing gets
through, but more harmless programs are refused: 120 and 289, against 110 and 201.

A 0 means that no random strategy depended on that rule alone. The generator doesn't make most of those kinds.

## Test 12: when does the advantage disappear?

[test12_timing.py](test12_timing.py) moves only the moment of the fill, on real NIFTY 50 data. Return in % a year:

| | same open | same close | next open | next close | 5 days later, close |
| --- | --- | --- | --- | --- | --- |
| sma_cross | 14.7 | 5.7 | 6.0 | 6.2 | 7.9 |
| zscore | -34.8 | 3.0 | 3.1 | 5.5 | 5.7 |
| top_momentum | 48.9 | -1.3 | -2.5 | -1.1 | -0.1 |
| rsi | -11.4 | 10.7 | 10.9 | 10.2 | 10.5 |
| breakout_10_days | 66.1 | 1.0 | -1.6 | -0.3 | 1.8 |
| stop_loss | 35.3 | 7.6 | 8.6 | 7.3 | 2.8 |
| short_the_high | -37.5 | -7.6 | -7.1 | -7.1 | -7.9 |
| calm_stocks | 65.8 | 2.0 | 2.2 | 3.4 | 3.7 |

The first two columns are look-ahead. In all 8 strategies the largest step is the one between them. Filling at the same close is still look-ahead, and NICK refuses
it, but here it is never more than 2.6 points from the next open. So nearly all of the error comes from being paid for the day that gave the signal.

That also explains the direction. In the honest trades, the average move from the open of the signal day to the next open, entries minus exits, has the same sign as
the change in test 5 for all 8 strategies: for example +2.6% a trade for the breakout and -4.7% for the RSI dip.

## Test 13: are the results of test 5 just luck?

Before a correction, 23 of the 31 differences are clear at 5%. After Holm's correction for making 31 comparisons 22 are, with blocks of 5, 20 or 60 days. The one that
drops out is "mean of the file", whose difference is tiny anyway.

## Test 14: checking speed, with sigc

Seconds from the text of a strategy to "accepted", on one core of the same machine. Each signal builds on the one before it.

| Signals | NICK | weir | sigc |
|---|---|---|---|
| 10 | 0.0028 | 0.0047 | 0.0002 |
| 100 | 0.0250 | 0.0614 | 0.0013 |
| 1,000 | 0.467 | 3.037 | 0.012 |

sigc is the fastest, about 38 times faster than NICK on 1,000 signals. It is written in Rust. NICK is 6.5 times faster than weir there, the
same as in test 8. All three are fast enough for the strategies people write by hand.

## What the tests changed in NICK

Test 3 and the [soundness proof](../docs/soundness.md) found four bugs. One of them was a real hole in the checker: a week
with a Saturday session could be read early. 10,000 random strategies had not found it, because their calendars had no
weekend sessions. All four are fixed, and each has a test.

Writing test 5 showed one more: `on conflict` right after a `cost` line was a syntax error. That is fixed too.

Test 8 showed that NICK's long backtests were slower than weir's. The engine is now about 2 to 5 times faster, with the same results.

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

```
python benchmarks/test11_planted.py     # about 8 minutes on 4 cores
/tmp/bench/bin/python benchmarks/test12_timing.py data/nifty50_paper_2026-12-28_dates   # tests 12 and 13
```

Test 6 runs other people's code, so do it without network access and away from your own files. Build weir and sigc's Python
bindings (`crates/pysigc`) from the commits in PROTOCOL.md, in one environment with pandas:

```
python benchmarks/test6_rivals.py weir benchmarks/results
python benchmarks/test6_rivals.py sigc benchmarks/results
python benchmarks/test6_rivals.py nick benchmarks/results       # in NICK's own environment
```

Test 14 needs all three in one environment, with the same care: `taskset -c 0 python benchmarks/test14_check_speed.py benchmarks/results`.

Test 8 needs weir and NICK (`src` on `PYTHONPATH`, plus lark) in one environment, with the same care:

```
python benchmarks/test8_weir.py moments benchmarks/results      # also random and trades
taskset -c 0 python benchmarks/test8_weir.py speed benchmarks/results    # also eight
```

Test 9 follows three strategies live with pretend money. Run it each evening after about 6 pm in India; it catches up on days it missed:

```
python benchmarks/test9_paper.py --home data/paper_test
```

## Reference

Fonseca (2026). *Look-Ahead-Freedom as Temporal Non-Interference*. arXiv:2607.04958. The availability types that NICK's
checker implements are from this paper.

## Test 10: the 6 mistakes NICK couldn't write

In test 6 weir caught 6 mistakes that NICK had no way to write. NICK can write them now. Tests 1 to 8 are from before this change.

| Mistake | Leaky version | Honest version |
| --- | --- | --- |
| a model fitted on every year | caught, E003 | accepted |
| a pair ratio from the whole period | caught, E003 | accepted |
| a two-sided filter | caught, E003 | accepted |
| a limit order at today's high, sent at the open | caught, E001 | accepted |
| revised economic figures | caught, E006 | accepted |
| insider deals used before they were disclosed | caught, E007 | accepted |

The leak oracle found a leak in all 6 leaky versions and none in the honest ones.

**This is not an independent test.** The features were built for these 6 mistakes, so it shows that they work and nothing more.
With test 1 it makes 31 of the 38 mistakes on the list, the same number as weir's 25 caught and 6 that can't happen in it. That is
a tie, on a weir version from 28 December 2026. The last two are only checked for timing: NICK has no economic figures or insider
deals to run a backtest with. As in weir, the data has to say truthfully whether it was revised and when it was published.

**The other tools on the same 6** (`test10_others.py`, 30 December 2026). vectorbt ran all 6 without a word. The rerun check caught the
3 that use the whole history and missed the other 3. It raised no false alarm on the honest versions. weir catches all 6, which is
how they were chosen. sigc can't write 4 of them and missed 2 that sit in the data (test 6). With the first 25, each tool stops:

| | NICK | weir | sigc | rerun | vectorbt |
| --- | --- | --- | --- | --- | --- |
| of 31 | 31 | 30, warns about 1 | 14 | 20 | 0 |
