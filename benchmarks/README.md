# Tests for the paper

The plan, what counts as a pass and every later change are in [PROTOCOL.md](PROTOCOL.md). It was committed before any of
these tests ran. The numbers below come from the files in `results/`.

All prices in tests 1 to 4 are made up from a fixed seed, so nothing here says whether a strategy makes money.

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

## What the tests changed in NICK

Test 3 and the [soundness proof](../docs/soundness.md) found four bugs. One of them was a real hole in the checker: a week
with a Saturday session could be read early. 10,000 random strategies had not found it, because their calendars had no
weekend sessions. All four are fixed, and each has a test.

## Limits

- One author chose the outside examples, wrote the NICK versions and wrote the checker. Someone else should check them.
- 25 examples show that NICK handles the known kinds of mistake. They don't show how common each kind is.
- The prices are made up. How much look-ahead inflates results on real NIFTY 50 data is a separate test.

## Run them

vectorbt and Backtrader need their own environment:

```
python benchmarks/test1_catch.py        # about 5 minutes on 4 cores

uv venv --python 3.12 /tmp/bench
uv pip install --python /tmp/bench/bin/python -e . vectorbt==1.2.3 backtrader==1.9.78.123
/tmp/bench/bin/python benchmarks/test2_others.py
/tmp/bench/bin/python benchmarks/test3_engine.py
taskset -c 0 /tmp/bench/bin/python benchmarks/test4_speed.py    # about 20 minutes, Linux
```

## Reference

Fonseca (2026). *Look-Ahead-Freedom as Temporal Non-Interference*. arXiv:2607.04958. The availability types that NICK's
checker implements are from this paper.
