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

## Limits we already know

- The same person chose the examples and wrote the NICK versions. A second reader should check the labels before the
  paper is sent anywhere.
- Rewriting an example in NICK can lose part of the original mistake. That is why the link and the pandas version stay
  next to it.
- NICK can only check mistakes that can be written in NICK. A wrong publication date in the data itself passes the check.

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
