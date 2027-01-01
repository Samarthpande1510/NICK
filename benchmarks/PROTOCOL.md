# Test plan

Written on 27 December 2026 and committed before any of these tests were run, so that what counts as a pass can't be
changed to fit the results. If the plan has to change later, the change is added at the bottom with its date and reason,
and the old text stays.

## What was already known

- NICK gives the expected answer on its own 30 leaky and 23 clean strategies. They were written together with the
  checker, so they show that it does what we meant, not that it works on other people's mistakes. They are reported
  separately and never mixed into the outside results.
- The random tests that run with every change have not found an accepted strategy that leaks.
- The availability types are Fonseca's (2026). These tests are about our implementation of them for trading strategies.

## Words

- **Leaky**: the decision to trade at some moment changes when only data that is not yet known at that moment is changed.
- **Leak oracle**: `nick.oracle`, which looks for exactly that by changing the future and running the reference evaluator
  again. It doesn't use the checker. It can prove that a strategy leaks. Finding nothing is not a proof that it doesn't.
- **Caught**: `nk check` gives at least one timing error (E001 to E010). A syntax or type error doesn't count.

## Test 1: does it catch cheating?

**Outside examples.** Real look-ahead mistakes that other people published: questions on forums, bug reports, tool
documentation, articles and papers.

1. Sources are found with these searches on GitHub issues and on the web: `lookahead bias`, `look-ahead bias backtest`,
   `future leak shift(-1) backtest`, `repainting strategy`, `survivorship bias backtest`, `point-in-time fundamentals
   backtest`. Results are read in the order they come.
2. An example is used if it shows or clearly describes a mistake about *when* data is known, and it can be a rule on
   daily bars. Two examples with the same mistake in the same form are counted once.
3. Each one gets a link, a sentence on the mistake, the pandas version, a NICK version that keeps the mistake, and a
   NICK version with the mistake fixed.
4. An example that NICK has no way to write is listed as "can't be written", with the reason. It is not counted as caught.
5. We stop at 30 examples that can be written, or when the searches give nothing new.

**Pass:** every outside leaky version is caught, and at most 10% of the fixed versions are rejected. Every miss and
every wrong rejection is listed by name. The oracle must also find the leak in each leaky version, otherwise the
example is not a fair one and is reported as such.

**Random strategies.** 10,000 new random strategies from the generator in `tests/test_soundness.py`, with seeds not used
before. **Pass:** the oracle finds no leak in any accepted one. We also report how many rejected ones the oracle can
show to leak. The rest are either wrong rejections or leaks it didn't hit.

The checker is frozen at the commit where this file is added. If a test finds a bug, the result before the fix is
reported first, then the result after it.

## Test 2: do other tools catch the same mistakes?

Tools: Backtrader and vectorbt, latest versions on PyPI, with default settings, plus one simple method that doesn't need
NICK: run the strategy again on data that stops earlier and see if old signals change (the idea behind freqtrade's
`lookahead-analysis`). The last one is our own short version of it, and is named that way.

Every outside leaky example runs in vectorbt from its pandas version, which is how that tool is normally used. In
Backtrader we write one example for each kind of mistake, in that tool's normal style.

For each one we record what the user sees: stopped before running, warned, crashed, or ran without a word. There is no
pass mark. These tools don't promise to find look-ahead, and the write-up must say so.

## Test 3: is the engine right?

At least 8 clean strategies are written again by hand in Backtrader and in vectorbt, with the same prices, whole shares,
costs and trade times. Prices are random but realistic and are made by a script with a fixed seed, so anyone can repeat
it. **Pass:** the same trades (stock, dates, prices, number of shares), and final values that differ by less than 0.01%.
Any difference is explained and shown to be a different rule, not a bug. If it is a bug in NICK, it is reported and fixed.

## Test 4: speed

Median of 7 runs on one core, with the machine's details.

- Checker: every corpus file, and made-up strategies with 10, 100 and 1,000 signals.
- Engine: 10, 50, 200 and 500 stocks over 1, 5 and 15 years. The same strategy in Backtrader and vectorbt.

**Pass:** under 0.1 seconds to check any corpus file, and under 10 seconds to backtest 50 stocks over 15 years. The
comparison with other tools has no pass mark.

## Test 5: how much does look-ahead inflate results on real prices?

Written on 27 December 2026, before any strategy with a mistake was run on real prices. Already known at this point: the
results of the two averages crossing in `corpus/clean/c01_sma_cross.nick`, which has no mistake, on this same data.

**Data.** NIFTY 50 with its members on every date, 4 January 2010 to 24 December 2026, 97 stocks. Prices from NSE's daily
files, dividends and splits as described in the guide. It can't be shared, so the files are named by their SHA-256:

- `prices.parquet` 51fa773c4bec2f8c1d29a47885b982877ba2cc47bc203aea3e9b79dc92386ab9
- `actions.parquet` b062d2ee74c33ad69fb17d5e97eb8af55a233f888abba42279cc39836e279a64
- `membership.parquet` e3f7e7f7f4534034105c46572c654e902d51a05bd54f0edbbf421ba5a5351aa8

7 stocks that no longer trade have no dividends in it. Both versions of a strategy use the same data, so this hardly
changes the difference between them. If the dividends are added later, both results are reported.

**Part A, published mistakes.** The outside examples of test 1, each with the mistake and fixed. Two of the 25 need company
results, which this data doesn't have, so 23 are run. The fixed versions were written for test 1 and don't change here.

**Part B, one missing shift.** The strategies of test 3 that trade at the next open, which is 8 of the 9. The only change
is that every order fills at the open of the day whose close decided it.

**Settings.** NICK's engine runs both versions. The checker is only switched off, nothing else changes. Whole shares, ₹1
crore to start, and if a stock has an entry and an exit on the same day the exit wins. Part A holds up to 50 stocks with
equal money and pays 0.1% for each buy and each sale, so almost every signal is taken and picking stocks can't decide the
result. Part B keeps each strategy's own settings.

**What is measured.** The return per year with the mistake, minus the return per year without it. Also the Sharpe ratio and
the largest drop. The range around each difference is a 95% interval from 2,000 resamples of the paired daily returns, in
blocks of 20 days, seed 2027. The headline is the median over the strategies, for parts A and B separately, together with
the smallest and the largest.

**How much is luck?** Two versions of a strategy can differ without any cheating. So every fixed version is also run one
day late: each rule uses yesterday's answer. That has no look-ahead. Its difference from the fixed version shows how much
a harmless change of the same size moves the result.

**Other settings, to see if the answer holds.** No costs. The first and the second half of the period. In part A, 10 stocks
chosen by `best by momentum(close, 20)[1]`.

**Pass.** None, this is a measurement. Every strategy is listed, also those where the mistake changes nothing or makes the
result worse. What we expect: mistakes that read the next days' prices inflate results a lot, and averages over the whole
history much less.

## Test 6: do the other languages that refuse look-ahead catch the same mistakes?

Written on 28 December 2026 and committed before sigc or weir was built or run here. Already known at this point: both
projects' documentation and parts of their source were read, because their syntax had to be learned. So we have an idea
of the answers, and the rules below are there to keep us from bending the comparison.

**Tools.** The newest commit of each on 28 December 2026, built from source, default settings:

- [sigc](https://github.com/esploro-group/sigc) b707ae6d5c84de748bdfb0375c470b7ff10d19f7
- [weir](https://github.com/Dodaflop1/weir) 78b0142bf783d36b3f7116a8399e024eb252a15d (0.9.0; PyPI has 0.8.1)

**Part A, the 25 outside mistakes of test 1.** Each one is written in both languages, with the mistake and fixed, starting
from the pandas version and not from the NICK version.

1. We write it the way that language's own documentation does it. If there are several ways, we use the one that gives
   the tool the best chance. If the language lets you say what a data column is (adjusted, restated, when it was
   published), the version with the mistake says it truthfully.
2. If there is no word for the operation, we try the obvious names once and keep the error. "Unknown function" is not a catch.
3. Each one gets exactly one of these results:
   - **caught**: refused before running, with an error about look-ahead or about when data is known. If the message is
     about something else, it doesn't count.
   - **warned**: it runs, and a warning names this mistake.
   - **can't happen**: the language has the feature, but only in its safe form, so the mistake has no way in. This is a
     good result, and is not counted as a miss.
   - **can't be written**: the language doesn't have the feature. Counted separately, neither for nor against it.
   - **missed**: it runs without a word.
   - **missed, in the data**: it runs without a word, and the mistake is inside a file that the language has no way to
     describe. Listed apart from the other misses.
4. A **missed** result needs evidence: the tool is run twice, with prices that differ only after some day, and something
   it decided on or before that day changes. When the mistake is the price the trade fills at, the evidence is the fill.
   Without evidence it is reported as "not shown".
5. The fixed version must be accepted. If it is refused, that is a wrong rejection and is listed by name.

**Part B, what NICK can't do.** The 10 mistakes that can't be written in NICK and the 3 that NICK doesn't see, tried in
both languages with the same results as above. This is where the others can do better than NICK.

**Part C, their examples in NICK.** Every example of look-ahead in the two repositories' own documentation of their
errors: sigc's `examples/leaky`, and weir's pages for W0101 to W0107, W0213, W0214, W0220, W0901 and W0907. Each is written in
NICK and gets the same results. This is a test on examples that we didn't choose.

**Pass:** none, this is a measurement. Every result is listed, and so is everything another tool does better.

**Limits.** The same author wrote NICK and these versions, and knows NICK much better than the other two. Both projects
change every week, so the results only hold for these commits. Before the paper is sent anywhere, their authors should be
asked to check their column.

## Test 7: does our data rebuild a real index?

Written on 28 December 2026, before our data was compared with any value of this index. Already seen: the index's own levels
on a few days and the returns in its November 2026 factsheet.

**The index.** NIFTY50 Equal Weight: the members of the NIFTY 50 with the same money in each. NSE has published it since April
2017. It uses the same prices, dividends, splits and member list as our data, so a wrong one shows up as a gap. NICK can't
rebalance stocks it already holds, so `test7_index.py` does the sums. This tests the data, not the language or the engine.

**Data.** The same three files as test 5. The index's daily closes come from NSE's daily index files
(`ind_close_all_ddmmyyyy.csv`), from the first one that has it in April 2017 to 24 December 2026. They are the price version.
The version with dividends isn't in those files. For now it is checked against the returns in NSE's factsheet of 30 November
2026, and day by day if its history is downloaded later. No index values are put in the repo, only our differences.

**NSE's rules**, from the June 2026 methodology document and the press releases of 1 August 2018, 23 February 2021 and 28 June 2022:

- Equal weights every quarter. The number of shares is set with the closes 3 trading days before the change. The change is
  made before the open of the last trading day of March, June, September and December. Until the end of 2020 it was the first
  trading day after that month's futures expiry (the last Thursday, or the trading day before if that is a holiday).
- Equal weights also when a member changes in between. We use the member dates in our data as they are, right or wrong.
- Weights drift with prices between these days.
- Splits, bonuses and rights issues don't move the index. Ordinary dividends lower the price version. A dividend counts as
  special, and doesn't, from 10% of the price, from 1 August 2018 from 5%, and from 29 June 2022 from 2%. NSE takes the price
  on the day of the announcement. We don't have that day, so we take the close before the ex-date.
- The version with dividends adds the ordinary ones on the ex-date, spread over the whole index.

**Known differences.** After a demerger NSE holds the new company until its third day of trading. We put its value back in the old
company at the open, as NICK does. Tata Motors' second share class (DVR), which shared Tata Motors' weight while it was in
the index, is not in our data.

**What is measured.** The return per year of both and the gap, for the whole period and for each calendar year. The size of
the daily differences: the median, the largest, and their standard deviation times the square root of 252 (tracking error).

**Pass**, all three, on the price version:

1. The gap over the whole period is at most 0.25 percentage points a year.
2. The gap in every calendar year is at most 1 percentage point.
3. The tracking error is at most 0.5% a year.

With dividends: the gap to the factsheet's 5-year return is at most 0.25 points a year.

**Where the gap comes from.** Every day that differs by more than 0.05 points is listed with its cause, or as unexplained. If
the cause is an error in our data, the result before the fix is the main one, and the result after it is given next to it.

## Test 8: NICK against weir, head to head

Written on 28 December 2026 and committed before any of it was run. Known already: the results of test 6, both languages'
documentation, and NICK's own speed in test 4. The aim is to find where each tool is better. Whatever comes out is reported, also
where NICK loses. weir is the same commit as in test 6, with its Rust engine. NICK is the commit that this plan is in.

**A. When a trade may happen.** 6 kinds of data (today's open, high, low, close and volume, and yesterday's close), 4 moments to
trade (today's open, today's close, the next open, the next close), entry and exit: 48 combinations. The right answer follows from
the calendar: a trade is fine when its data is known strictly before it. For each tool we count the honest ones that can be written and
are accepted without a warning, the honest ones that can't, and the cheating ones that are accepted, warned about, refused or impossible to
write. NICK was designed around these moments, so this part suits it, and the write-up must say so.

**B. Random rules.** 5,000 random rules from a new generator, fixed seed 2028, made only from things both languages have: prices,
volume, shifts back and forward, arithmetic, comparisons, and/or/not, trailing and centred windows, running and whole-history statistics,
and back-fill. All trade at the next open. In weir every input is declared as a plain ratio, so its checks on units, which NICK doesn't have, can't
count against it. The truth comes from a third program that uses neither tool: it computes the rule in numpy, changes everything after
a day, and sees whether that day's answer changes. For each tool: leaking rules that it accepts, and rules it refuses although
no leak was found. Finding no leak is not proof that there is none, so the second number is an upper limit. An error that is not about look-ahead is counted apart.

**C. The same trades.** The 8 strategies of test 3 that trade at the next open, with room for all 10 stocks, so that
choosing stocks can't matter. We compare stock, side, days and prices. Share counts are not compared, because weir gives each stock
its own money. The three that need something else in weir are written with its own features.

**D. Speed.** One core, median of 7 runs, prices already in memory. Checking: 10, 100 and 1,000 signals that build on each other. Backtesting: two
averages crossing, 10, 50, 200 and 500 stocks over 1, 5 and 15 years.

**Pass:** none, this is a measurement. "NICK is better" may only be said of a part where these numbers show it.

## Test 9: three strategies followed live, with pretend money

Written on 28 December 2026, before the first recorded day. Known already: how the script behaves on past days from September to
December 2026 (28 December included), which were used to test it, and the strategies' results on those days. The first trades are at the open of
29 December, which nobody has seen yet. No order is ever sent to a broker.

**Question.** A backtest is run after the fact. If NICK really uses only what was known, then orders written down the evening before must be
exactly the trades that a backtest shows later.

**Strategies.** `benchmarks/paper/`: `trend` (20-day average crossing the 50-day average), `breakout` (highest price in 50 days) and
`dip` (a rising stock after a sharp fall). They are the playground's examples with the cost set to 0.15% per trade, for taxes, fees and
a little slippage. They were not tuned. Each starts with a pretend Rs 10 lakh, holds up to 10 NIFTY 50 stocks and trades at the next open.

**Each evening.** `test9_paper.py` downloads the day's prices, NSE's list of dividends and splits, and NSE's list of index members. It
runs each strategy up to that day and writes down the next day's orders. A record is never changed, and each one holds the SHA-256 of
the one before. The public part is committed the same evening to `benchmarks/paper/record/`: `checks.csv` (did the last orders
happen, and what each strategy is worth) and `orders.csv` (what it will buy and sell next, and the record's SHA-256). The full record has NSE's
prices in it, so it stays private.

**Version.** Every evening uses the code and strategies of the commit that first set this start date, so later changes to NICK can't change
the test.

**Time.** The first evening is 28 December 2026, for orders at the next open. The last is 30 June 2027. Everything is reported, also if the test stops early.

**What we count.**
- Evenings on time: the record was made before 9:00 in India on the next trading day. Late ones are kept, but their orders don't count.
- Orders that happened: the stocks to buy and sell in an on-time plan, against the trades that the next evening's run shows. Share counts are
  not compared, because the opening price isn't known the evening before.
- Changed history: any earlier trade or daily value that comes out different in a later run.

**Pass:** at least 95% of evenings on time, every on-time order happened and no other trade did, and no changed history. Every
exception is listed with its cause, and one with a good cause still counts as an exception.

**Profit** is shown next to the NIFTY 50 and the NIFTY50 Equal Weight index (both without dividends), but it is not part of the pass. Six
months are too short to say whether a strategy is good.

**What this can't show.** Fills are at NSE's official opening price. A real order could get a worse price, and nothing here measures that.

## Limits we already know

- The same person chose the examples and wrote the NICK versions. A second reader should check the labels before the
  paper is sent anywhere.
- Rewriting an example in NICK can lose part of the original mistake. That is why the link and the pandas version stay
  next to it.
- NICK can only check mistakes that can be written in NICK. A wrong publication date in the data itself passes the check.

## Test 11: planted mistakes, and which rules of the checker matter

Written on 28 December 2026 and committed before any of it was run. Already known: the results of tests 1, 6 and 8. This is
mutation testing: take strategies without a mistake, plant one mistake at a time, and see what is caught. It answers two
questions that test 1 can't, because its 25 mistakes were kept only if NICK could write them.

**The strategies.** Every clean strategy in `corpus/clean` without an `allow` line or its own files, the 25 fixed versions of
test 1, and the 9 strategies of test 3. A strategy that the oracle finds a leak in, or that NICK rejects, is reported.

**The mistakes.** Each kind is planted at every place where it fits, one place at a time:

1. an order fills one moment earlier (next close, next open, close, open)
2. an order fills one day earlier
3. a lag is dropped: `x[k]` becomes `x`
4. a lag has the wrong sign: `x[k]` becomes `x[-k]`
5. a price is read one day ahead: `close` becomes `close[-1]`
6. a window is centered
7. a trailing average, deviation or z-score becomes the one over the whole history
8. a gap in a price is filled from later values
9. a week or month is labelled at its start
10. today's index members are used for every date
11. `close` becomes `adj_close`
12. a published figure is dated by the end of its period

The same program made twice is counted once. A planted change is not always a mistake (`high[1]` read one day later may still be
in the past), so the oracle decides: a program **leaks** if it finds a leak on every day of two random panels of 90 days, one
with weekend sessions, with 4 tries each. Otherwise it counts as "no leak found", which is not proof that there is none.

**What is compared**, on the same programs:

- NICK's checker.
- Running again on shorter data, as in test 2: old answers are compared with those from data that stops earlier.
- A word search: refuse a program with a negative lag, `future`, `lead`, a centered window, a whole-history function, a
  back-fill or `align = "start"`. It stands for a linter that knows every suspicious word but not when data is known.

**Taking rules away.** The checker is run again with one rule missing at a time. The rule is taken away by showing the checker
the harmless twin of what it covers: (a) "strictly before" becomes "at or before", (b) reading ahead, (c) centered windows, (d) whole-history
functions, (e) back-fills, (f) periods labelled at the start, (g) today's members, (h) revised data and adjusted prices, (i) the
publication date. Two coarser clocks are tried too: whole days with no open or close, once with "before" and once with "at or
before"; and a checker that also refuses every look forward even if a later lag cancels it. They run on the planted programs, the clean ones and 4,000 new
random strategies from the generator of test 1 (seeds not used before).

**What is measured.** Leaking programs caught, and programs refused although no leak was found, with 95% Wilson ranges.

**Pass:** NICK accepts no program that leaks. Everything else is a measurement. Every leaking program that NICK accepts would be listed.

## Test 12: when exactly does the advantage disappear?

Written on 28 December 2026 and committed before any of it was run. Known: the results of test 5, so also that filling at the same open
changes a lot. Same data (the `_dates` files), settings and 8 strategies as part B of test 5.

**The ladder.** Only the moment of the fill changes: the open of the day whose close decides, that same close, the next open, the
next close, and so on to the open and close five days after the decision. The first two are look-ahead. All others are honest, only later.
We report the return per year at each step.

**Expected:** a jump between the last look-ahead step and the first honest one, or between the two look-ahead steps, that is larger
than every step between two honest ones. We count in how many of the 8 strategies the largest single step touches a look-ahead fill.

**Why the direction differs.** Test 5 explained it in words: the mistake credits the strategy with the price move of the day that gave the
signal. Here it is measured. From the trades of the honest version: the average move from the open of the signal day to the next open, for
entries minus for exits, with the sign turned for shorts. If the explanation is right, its sign is the sign of the change in test 5. We count
in how many of the 8 it is.

**Pass:** none, this is a measurement.

## Test 13: are the results of test 5 just luck?

Written on 28 December 2026 and committed before any of it was run. Test 5 gave a range for each of 31 strategies, with no correction for
making 31 comparisons. Here each one gets a p-value: the same paired block resampling with 10,000 resamples, centered on zero,
two-sided, for the difference in mean daily log return. Holm's method corrects for 31 comparisons. Blocks are 20 days, and 5 and 60 as a check.
The number that stay clear at 5% after the correction is reported next to the number in test 5, whichever is larger.

## Test 14: how fast do NICK, weir and sigc check a strategy?

Written on 29 December 2026 and committed before sigc was timed. Test 8 already timed NICK against weir. No one had timed
sigc. It is written in Rust and NICK in Python, so sigc may well be faster.

- **The strategy:** the one of test 8, with 10, 100 and 1,000 signals. Each signal is the 3-day average of the one before it plus
  yesterday's value of an earlier one. In sigc the last signal minus the close is what gets ranked.
- **What is timed:** from the text of the strategy to "accepted", as each tool does it by itself: `check(parse_one(text))` in NICK, running the
  decorated function in weir and `pysigc.compile(text)` in sigc. No prices are loaded. Every tool has to accept the
  strategy, and sigc has to refuse the same strategy with one lag turned into a look ahead.
- **How:** one processor core, no network, the median of 7 runs after one warm-up (3 for weir on 1,000 signals), all on the same machine,
  with sigc as an optimised build. The commits of weir and sigc are those of test 6.
- **What we report:** all nine times, whoever is faster. Backtests are not compared, because sigc's has no costs, no whole shares and no
  choice of trade time, so it does less work.

## Changes

- **27 December 2026, before running test 1.** "Caught" said E001 to E010. There is also E011 (a week or month labelled
  before it ends), which is a timing error too, so it counts.
- **27 December 2026, before running test 1.** The searches gave 25 different mistakes that can be written in NICK, not
  30. Many sources describe the same mistake, for example a z-score over the whole history, so those are one example
  with several links. Another 10 can't be written in NICK and 3 can be written but are not in the strategy itself. All
  are in `outside/cases.py`. The examples were committed before the checker was run on any of them.
- **27 December 2026, before running test 1.** The searches also turned up other projects that reject look-ahead when a
  strategy is compiled, such as sigc. They have to be compared in the paper. They are not part of this plan.
- **27 December 2026, after the first run of tests 1 and 3.** Test 3 found a bug: NICK's relative strength index started
  from a single day's change, not from the average of the first n days as Wilder defined it. Writing the soundness proof
  found three more: a week was assumed to have at most 5 trading days (NSE has had Saturday sessions), a week still
  running on the last day of the data was treated as finished, and an order placed at the open could be sized with that
  day's close if another held stock had no opening price. All four are fixed. The results before the fixes are kept in
  the files ending in `_before_fix`.
- **27 December 2026, before the second run of test 1.** The random panels only had weekdays, so they could never show
  the 5-day mistake. Half of them now trade on all seven days. The script also counts how many random strategies are
  different, and in how many accepted ones the answer ever changes, because `open < open` can't leak.
- **27 December 2026, test 3.** In Backtrader a strategy at the close gets one extra flat day at the end, because
  Backtrader fills an order at the close only when another day follows. Its strategies also start before every
  indicator is ready, as NICK's do.
- **27 December 2026.** Test 5 added, after tests 1 to 4 and before running any of it.
- **27 December 2026, test 5.** The script was tried on made-up prices first, with no change to the plan. After the run, one
  comparison was added that was not planned: buying every index member and holding it.
- **28 December 2026, test 5.** The dividends of the 7 stocks that no longer trade were added from NSE's daily
  corporate-action files (61 dividends). Comparing those files with Yahoo for every other stock also found 18 that
  were wrong in our data: 8 amounts of Tata Steel off by 1%, 4 other wrong amounts, 2 missing, 2 on the wrong day and 2
  that were never paid. All are in `src/nick/data/nifty50_events.csv`. Only `actions.parquet` changed, and its SHA-256 is
  now 37f932cb5b5546eccbedfd49ffb66e076974c87d4d0919c606432aa6a6b4e318. Test 5 was run again with the same script and
  settings. The first results are kept in `results/test5_real_first_data.csv`. This is the frozen dataset for the paper.
- **28 December 2026, all tests.** NICK's syntax changed: `best by`, `cost` and `cash earns` are now required, and the
  money lines go in an `assume` block. The strategies here were rewritten with `best by 1` (every stock ties, so the
  choice is by name, as before) and `cash earns 0%`. Tests 1 and 3 were run again and every number is the same. For test
  5, 13 of the runs were repeated with the old and the new version and gave the same final value to the last digit.
- **28 December 2026.** Test 6 added, before building or running sigc or weir.
- **28 December 2026, test 6, while writing the versions.** Three things the rules left open. "Can't happen" means that the
  attempts are refused and the fixed version can be written. A version that takes several attempts is caught if one of them gets a look-ahead
  error. For the 3 mistakes that NICK doesn't see, there is no evidence to look for, because they are made before the strategy is written.
- **28 December 2026, test 6, after the first run.** `filled_at_the_signal_close` in sigc first came out as "not shown". Our
  own copy of its calculation left the first 19 days empty, but sigc averages the days there are. With that corrected the two agree to
  the last digit, and the result is "missed". Two attempts were also reworded: one for weir had the word
  "lookahead" in it, so the script took the reply for a look-ahead error, and one gave an unrelated warning about weights.
- **28 December 2026, test 6.** Two checks were added that were not planned: every fixed version is run again with all later prices
  changed, and the 4 mistakes in the data are given to weir without saying what the data is.
- **28 December 2026.** Test 8 added, before running any of it. (Test 7 is the check against an NSE index.)
- **28 December 2026.** Test 7 added, before any comparison. It was called test 6 in that commit (a284d1f), but another test
  already had that number.
- **28 December 2026, test 7, after the first run.** It passed. Two more runs were added to find where the gap comes from:
  one with 8 dates in our member list corrected, and one that also leaves out the rebalance NSE put off in March 2020 and sets
  weights with prices from 5 trading days before the change until 2020. The 5 days were picked by trying 1 to 6. The first run stays the main
  result. The frozen dataset was not changed.
- **28 December 2026, test 5, before running it again.** Test 7 found wrong dates in the member list. All changes since 2009
  were compared with NSE's press releases and news of the time. In this dataset 16 dates were wrong, by 1 to 31 days, and one more
  fell on a weekend, where it makes no difference. NICK's list and the dataset are corrected. Only `membership.parquet`
  changed, and its SHA-256 is now d0f7efdd92d8b1fbf8febe4edb9cfd2c2909cbcc57b244d281c2625d9a35d463. Test 5 is run again with
  the same script and settings and both results are reported. The ones before this change stay in
  `results/test5_real_old_dates.csv`. This is now the frozen dataset for the paper.
- **28 December 2026, test 8, random rules, after trying 200 and 400 of them.** The third program first compared only the
  final yes or no, so a rule whose two sides are far apart hid its leak. It now compares the numbers on both sides of every comparison.
  Its market also had no missing prices, so a back-fill never had anything to fill; now 5% are missing. It
  makes 12 tries for each rule. The rules themselves did not change.
- **28 December 2026.** Tests 11, 12 and 13 added, before writing or running any of them. They were called 9, 10 and 11 in that commit
  (56e710c), but tests 9 and 10 already exist on other branches.
- **28 December 2026, test 11, while writing the script.** Four things the plan left open. Rules on an open position (entry price, days
  held) are left out, because the oracle has no positions. If the longest window of a strategy is over 30 days, its windows and lags are shortened in
  proportion so that they fit in 90 days. As in test 8, a leak is a change in any number that a decision compares, not only in the final yes or no, and
  ranking and sizing formulas count too. Random strategies are judged on 36 days, as in test 1. The script was tried on 60 planted and 160 random programs first.
- **28 December 2026, test 11, after trying the script.** Removing a lag can make a signal need its own value of the same day. Such a program has no
  answer, so it counts as "not valid" (1 of 1,006).
- **28 December 2026, tests 12 and 13.** The script was tried on made-up prices first, with no change to the plan.
- **28 December 2026, test 8, same trades.** Our weir versions that track a position by hand could buy again on the day of a sale,
  which gave 20 differences. That was our mistake, not weir's, and is fixed.
- **28 December 2026, test 8, speed.** In the planned run NICK's backtests were up to 17 times slower than weir's, and about 2 times
  slower on the largest markets. NICK's engine was then made faster and the test was run again, so the newer numbers are for a later commit than the
  plan says. Both are kept (`test8_speed_before.csv`). `tests/test_bulk.py` checks that the fast way gives exactly the
  reference evaluator's numbers. Before the change was kept, about 1,000 random strategies and all clean corpus files were backtested with the old
  and the new engine, and every trade and every day's value was identical. Test 3 was run again too, with no difference.
- **28 December 2026.** Test 10 added, before running it: the 6 mistakes that weir caught in test 6 and NICK couldn't write. NICK got
  the missing features with these 6 in mind, so this shows that they work. It is not an independent test, and it doesn't change test 6.
  Each mistake has a leaky and an honest version in `corpus/`. It passes if every leaky one is caught by a timing error and
  leaks according to the leak oracle, and every honest one is accepted with no leak found. The prices and figures are random.
- **28 December 2026, test 8, speed.** The plan times one strategy. Because the engine was changed while looking at
  that strategy, all 8 strategies of part C were timed as well, on 200 stocks over 15 years (median of 5).
- **28 December 2026.** Test 9 added, before its first recorded day.
- **29 December 2026.** Test 14 added, before timing sigc.
- **29 December 2026, wording.** `cash earns 0%` is now written `interest 0%` in NICK, and the strategies here were rewritten to
  match. Only the word changed, not what it does. The three files in `paper/` keep the old wording, because test 9 runs on fixed code.
- **30 December 2026, test 10, the other tools.** Added before running it. The 6 mistakes of test 10 are also written in pandas and
  given to vectorbt and to the rerun check, in the same way as the 25 in test 2, on the same random market. weir and sigc already
  met these 6 in test 6, and those results are used as they are. Test 10 itself is run again on the current code. The paper then
  shows one table for all 31. Three count as "whole history", and the others as "same bar", "data as of today" and "publication date".
  Every result is reported. The 6 were first chosen because weir catches them and NICK then could not write them.
- **1 January 2027, wording.** `on conflict exit` is now written `on_conflict_exit`, at the end of the entry line, and the strategies
  here were rewritten to match. It does the same. The files in `paper/` keep the old wording, because test 9 runs on fixed code.
