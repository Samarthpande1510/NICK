# NICK language specification

Version 0.1 (milestone 1). NICK stands for No Information from Coming Knowledge.

NICK is a language for daily-bar trading strategies. Its compiler accepts a strategy only if every trading decision uses information that was available before the trade executes. The type system is the availability-type system of Fonseca (2026), *Look-Ahead-Freedom as Temporal Non-Interference*, applied to a fixed set of strategy built-ins whose timing is known exactly.

## 1. A first example

```
universe nifty { NIFTY50_PIT }

strategy sma_cross on nifty {
    int fast = 20
    int slow = 50

    signal fast_ma    @close = sma(close, fast)
    signal slow_ma    @close = sma(close, slow)
    signal volatility @close = rolling_std(returns(close, 1), 20)

    entry long when crosses_above(fast_ma, slow_ma) execute_at price(next_open)
    exit       when crosses_below(fast_ma, slow_ma) execute_at price(next_open)

    allocate 10 stocks by inverse_volatility(volatility)
    cost 0.1%
}
```

The `universe` block names a set of stocks (`nifty`) and says which catalog universe it is (`NIFTY50_PIT`, the NIFTY 50 with its members on each past date). Several strategies may share one universe, and one file may hold several universes and strategies:

```
universe banks { NIFTY50_PIT }
universe large_caps { NIFTY50_PIT }

strategy a on banks { ... }
strategy b on large_caps { ... }
```

A universe can also be your own CSV files. Paths start from the folder of the `.nick` file, and a name with a space goes in double quotes:

```
universe small_companies {
    prices(small.csv),
    members(members.csv),
    splits(splits.csv),
    dividends(dividends.csv)
}
```

Only `prices` is required (E105), and each may appear once (E104). With `members` the universe is point-in-time. Without it every stock in the file counts as a member on every date, which is survivorship bias: E008, unless the strategy says `allow survivorship`. The checker doesn't open the files; `nk run` does. It can't see whether prices were changed for later splits, so the result states the assumption that they weren't. Say `allow adjusted_prices` if they were.

Inside a strategy, `int`, `float` and `bool` declare named constants: `int fast = 20`, `float threshold = 1.5`, `bool use_filter = true`. An `int` must hold a whole number. Each strategy is checked on its own. `nk check sma_cross.nick` accepts the example. `nk explain sma_cross.nick` prints when each signal is known and when each rule trades.

## 2. Lexical structure

- Comments start with `#` or `//` and run to the end of the line.
- Whitespace, including newlines, is not significant. Every statement starts with a keyword, so a long expression may span several lines.
- A file holds `universe` blocks and `strategy` blocks, in any number. Each strategy names the universe it trades with `on`; a strategy without a declared universe does not compile.
- Names: `[A-Za-z_][A-Za-z0-9_]*`, excluding the reserved words `strategy universe on int float bool allow data signal entry exit when execute_at rule_when_holding exit_when_leaving_universe allocate stocks by equally cost and or not true false known_at long short`.
- Numbers: `20`, `0.5`, `1e-3`. Strings: `"W"` (used only for options and file names).

## 3. Grammar

```
file      := (universe | strategy)*
universe  := "universe" NAME "{" (NAME | own_file ("," own_file)* [","]) "}"
own_file  := ("prices" | "members" | "splits" | "dividends") "(" (FILE_NAME | STRING) ")"
strategy  := "strategy" NAME "on" NAME "{" decl* "}"
decl      := constant | allow | data | signal | rule | leaving | holding | allocate | assume
leaving   := "exit_when_leaving_universe" execute
holding   := "rule_when_holding" ["(" NAME ("," NAME)* ")"] "{" exit_rule* "}"
constant  := ("int" | "float" | "bool") NAME "=" expr
allow     := "allow" NAME
data      := "data" NAME "=" NAME "." NAME ["known_at" "(" NAME ["+" INT] ")"]
signal    := "signal" NAME ["@" EVENTNAME ["[" INT "]"]] "=" expr
rule      := "entry" ("long" | "short") "when" expr execute option*
           | "exit" ["long" | "short"] "when" expr execute
option    := "add_upto" expr "times" | "on_conflict_exit" | "on_conflict_entry"
execute   := "execute_at" "price" "(" EVENT ["," "limit" "=" expr] ")"
EVENT     := "open" | "close" | "next_open" | "next_close"
allocate  := "allocate" expr "stocks" ("by" expr | "equally") "best" "by" expr
assume    := "assume" "{" (cost | impact | filllimit | interest | short | delisting)* "}"
cost      := "cost" [NAME] NUMBER ("%" | "bps") ["on" ("buy" | "sell")]
impact    := "cost" "impact" NUMBER ("%" | "bps") "at" NUMBER ("%" | "bps") "of" "volume"
filllimit := "fill" "at" "most" NUMBER ("%" | "bps") "of" "volume"
interest  := "interest" NUMBER ("%" | "bps")
short     := "short" "costs" NUMBER ("%" | "bps")
delisting := "delisting" "loses" NUMBER ("%" | "bps")

expr      := or
or        := and ("or" and)*
and       := not ("and" not)*
not       := "not" not | cmp
cmp       := sum [("<" | "<=" | ">" | ">=" | "==" | "!=") sum]
sum       := product (("+" | "-") product)*
product   := unary (("*" | "/") unary)*
unary     := "-" unary | power
power     := postfix ["**" unary]
postfix   := atom ("[" expr "]" | "of" STRING)*
atom      := NUMBER | STRING | "true" | "false" | NAME
           | NAME "(" [arg ("," arg)*] ")" | "(" expr ")"
arg       := expr | NAME "=" expr
```

Comparisons do not chain; use `between(x, low, high)`. Binary operators are left-associative except `**`, which is right-associative and binds tighter than unary minus (`-2 ** 2` is `-(2 ** 2)`). `x[k]` is `x` lagged by `k` bars. `x of "TCS"` is the value of `x` for the stock TCS, whichever stock the rule is looking at. A name with no prices stops the backtest, and the result says that the stock was picked by name, because the checker can't tell whether it was chosen with hindsight. `if(c, a, b)` is the conditional.

**Position values.** `entry_price` (the price the entry filled at), `bars_held` (bars since the fill) and `pnl` (profit as a fraction of the entry price) exist only in `exit` rules. Using one in a signal or an entry rule is error E100. They are known from the entry's fill event; `pnl` also needs the bar's close. `rule_when_holding { ... }` groups exit rules that use them. Its optional list, such as `rule_when_holding (entry_price, bars_held)`, is checked: a value used but not listed is error E105, and one listed but not used is warning W002.

**Trade rules.** If an entry and an exit fire for the same stock on the same day, the backtest still runs to the end and then reports every such day as an error, unless the entry ends with `on_conflict_exit` or `on_conflict_entry`, which says what wins. An entry for a stock already held is ignored unless it ends with `add_upto N times`, which allows that many extra buys. Both belong to their own entry, may come in either order, and may appear once per entry (E104). If two entries fire for one stock on one day, the one that allows more extra buys counts. When more stocks qualify than `allocate n stocks` allows, `best by <formula>` takes the n with the highest value; ties are broken by symbol, and the results say so when every score is the same. The `best by` formula is checked against the earliest entry event.

**Leaving the universe.** `exit_when_leaving_universe execute_at price(<event>)` sells a held stock once it is no longer a member. It needs a trade time like every rule, may appear once (E104), and uses membership, known at the pre-open. Without it, a stock that leaves is kept until another exit fires. On a universe that is today's list it can never fire, which is warning W002.

**Fills.** Only whole shares are bought: the money is divided by the price and rounded down, and the rest stays in cash. A split changes the number of shares on its ex-date; a leftover part of a share, and every dividend, is paid in cash. If a stock has no price at the fill, a sale waits for the next bar's price at the same moment, and a buy is dropped. The report counts buys that couldn't afford one share, dropped buys and sales that waited.

**Limits.** `execute_at price(next_open, limit = close * 0.98)` trades only at the limit or better: at most the limit to buy, at least the limit to sell. An order sent at an open waits until that day's close and is then gone. It fills at the opening price if that is already good enough, and at the limit if the day's low (to buy) or high (to sell) reaches it. An order sent at a close looks only at the closing price. Touching the limit counts as a fill, which is a little generous. The limit is checked like the condition: it must be known strictly before the moment the order goes in, not before it fills. The number of shares is set by the limit. When more stocks qualify than there is room for, `best by` chooses before anyone knows which orders will fill. During a day buys are filled before sales with a limit, so money from such a sale can't pay for a buy on the same day. A limit moves with a split, and a missing limit sends no order. An entry with a limit at an open makes `entry_price` and `bars_held` known during the session, so an exit at that day's close may use them.

**Assumptions about the market.** Everything the result assumes about the outside world sits in one `assume { ... }` block. `best by`, one `cost` and `interest` are required (E105), because a result without them isn't accurate; `0%` has to be written out. The other lines are optional. A strategy without `allocate` is E105 too. A money line outside the block is error E106, with the block to write instead.

Costs are charged on the traded value and add up. `cost 0.1%` is one total; named parts such as `cost brokerage 0.03%`, `cost stt 0.1% on sell` and `cost slippage 5 bps` let you set each piece, on both sides or only on buys or sells. The same part twice on the same side is error E104.

**Size and price.** `fill at most 5% of volume` caps what one day's trades in a stock may be, as a share of its usual volume: the average over the 20 trading days before the fill, in today's shares. The day's own volume is never used, because it isn't known when the order fills. The rest of a buy is dropped; the rest of a sale goes on the next day, and the trade's exit price is the average. `cost impact 10 bps at 1% of volume` adds a cost that grows with the square root of the order's share of usual volume: 10 bps for 1%, 20 bps for 4%. A stock with no volume history counts as an order of 100% of volume.

**Money.** `interest 6%` pays yearly interest on idle cash and `short costs 8%` charges a yearly fee on the value of open shorts. Both are added every trading day for the calendar days since the last one, divided by 365. The money received from a short sale earns nothing. Without `short costs`, a backtest that shorts says that shorting was free.

**Stocks that stop trading.** The data has a dated table of mergers and delistings. In a merger the shares become the new company's shares at the swap ratio on that date, a leftover part of a share is paid in cash, and the position keeps its entry date. In a delisting the holder gets the known payout. When it isn't known, or a stock has had no price for 60 trading days, the position closes at the last price less `delisting loses N%` (0% without the line; it applies to long positions). The report names each one.

Each of these lines may appear once (E104). `interest`, `fill`, `impact`, `at` and the other new words stay free for your own names.

`exit long` closes only long positions, `exit short` only short ones, and plain `exit` closes both. An `exit long` or `exit short` with no matching `entry` gives warning W002.

## 4. Time model

Each trading day (bar) `t` has five events, always in this order:

```
pre-open(t) < open(t) < session(t) < close(t) < post-close(t) < pre-open(t+1) < ...
```

Every value has an **availability stamp**: the earliest event, relative to the bar it is computed for, at which the value is known. A stamp is a pair `(bar offset, event)`, ordered lexicographically, plus a bottom element `compile time` (constants) and a top element `never` (anything that depends on the end of the data).

| Leaf | Stamp |
| --- | --- |
| number, parameter | compile time |
| `open` | open of t |
| `high`, `low`, `close`, `volume`, `vwap` | close of t |
| `adj_close` (back-adjusted) | never |
| `data x = src.col known_at(pub + k)` | post-close of t−k (point-in-time source); never otherwise |
| index membership, point-in-time universe | pre-open of t |

A row of an outside dataset published on day `d` may arrive after the close, so its stamp is the post-close of `d`.

## 5. Typing rules

Each expression has a value type (number or bool) and a stamp. Writing `A(e)` for the stamp:

| Construct | Stamp |
| --- | --- |
| `e1 op e2`, `f(e1, ..., en)` pointwise, `if(c, a, b)` | `max(A(e1), ..., A(en))` |
| `e[k]`, k a compile-time integer | `A(e)` shifted back k bars |
| trailing window `sma(e, n)`, `rolling_*`, `relative_strength_index`, `average_true_range`, `returns`, `crosses_*`... | `A(e)` |
| `e of "STOCK"` | `A(e)` |
| centered window (`center = true`) | `A(e)` shifted ahead `(n−1) div 2` bars |
| expanding (`cumsum`, `expanding_*`, `ffill`, `bars_since`) | `A(e)` |
| `future(e, k)`, `lead(e, k)` | `A(e)` shifted ahead k bars |
| full sample (`zscore`, `mean`, `std`, `demean`, `minmax`, `quantile`, `slope`, `two_sided_ema`) | never |
| back-fill (`bfill`, `interpolate`) | never |
| cross-section (`rank`, `cs_zscore`, `cs_demean`, `top`, `bottom`) | `max(A(e), membership)` |
| `resample(e, P, how)` (align end) | `A(e)` |
| `resample(e, P, how, align = "start")` | `A(e)` shifted ahead (longest period − 1) bars: 6 for "W", 30 for "M", because a week can have weekend sessions |

**Decision rule.** A rule that executes at event `E` is accepted only if the stamp of its condition, joined with the membership stamp for entries, is **strictly before** `E`. Allocations are checked against the earliest entry event. Strictness means a value cannot be used to trade at the event that produces it: today's close cannot be used to trade at today's close, and today's open cannot be used to trade at today's open.

Execution events: `open` = open of t, `close` = close of t, `next_open` = open of t+1, `next_close` = close of t+1.

**Signals.** A signal's stamp is the stamp of its expression. Signals may refer to each other and to themselves only through lags that step back at least one bar along every cycle; stamps are then the least fixed point, found by iteration. A cycle that does not step back is error E009.

**Annotations.** `signal s @close = e` declares that `s` is known by the close of t (`@close[1]` means the close of t−1). If the inferred stamp is later, it is error E005. A declared stamp later than the inferred one is accepted and used downstream (a safe weakening).

**Constants.** Window lengths, lags, bar counts and the number of stocks in `allocate` must be compile-time constants: literals, `int` and `float` constants, or arithmetic on them.

**Where errors are reported.** Only at decision points. A leaky signal that no rule uses is a warning (W002), not an error. Each error names the root cause, the innermost construct that made the value late. A lead cancelled by a later lag, as in `future(close, 1)[1]`, is not a future read.

## 6. Assumptions

`allow survivorship` accepts a universe that is today's member list. `allow restatements` accepts revised data and `allow adjusted_prices` accepts back-adjusted prices; each accepts only its own problem. Each `allow` turns that error into warning W001 and the assumption is printed with every result. Leads, full-sample statistics and timing errors can never be allowed.

## 7. Built-in functions

| Function | Arguments | Result | Timing | Meaning |
| --- | --- | --- | --- | --- |
| `magnitude` | series | number | pointwise | Absolute value. |
| `log` | series | number | pointwise | Natural logarithm. |
| `exp` | series | number | pointwise | Exponential. |
| `sqrt` | series | number | pointwise | Square root. |
| `sign` | series | number | pointwise | -1, 0 or 1. |
| `min` | series, series | number | pointwise | Smaller of two values. |
| `max` | series, series | number | pointwise | Larger of two values. |
| `clip` | series, constant number, constant number | number | pointwise | Limit to [lo, hi]. |
| `middle` | series, series, series | number | pointwise | The middle one of three values. |
| `between` | series, series, series | bool | pointwise | between(x, low, high): true when low <= x <= high. |
| `if_missing` | series, series | number | pointwise | Replace a missing value with another value. |
| `ffill` | series | number | expanding window | Carry the last known value forward over gaps. |
| `sma` | series, window length; center= | number | causal window | Simple moving average. |
| `ema` | series, window length | number | causal window | Exponential moving average, span n. |
| `wma` | series, window length; center= | number | causal window | Linearly weighted moving average. |
| `rolling_sum` | series, window length; center= | number | causal window | Sum of the last n bars. |
| `rolling_std` | series, window length; center= | number | causal window | Sample std. dev. of the last n bars. |
| `rolling_min` | series, window length; center= | number | causal window | Lowest of the last n bars. |
| `rolling_max` | series, window length; center= | number | causal window | Highest of the last n bars. |
| `rolling_zscore` | series, window length; center= | number | causal window | (x - mean) / std over the last n bars. |
| `rolling_slope` | series, series, window length | number | causal window | How much y moves when x moves by 1, over the last n bars (least squares). |
| `rolling_rank` | series, window length | number | causal window | Percentile of x within its last n bars, in [0, 1]. |
| `relative_strength_index` | series, window length | number | causal window | Relative strength index (Wilder). |
| `average_true_range` | series, series, series, window length | number | causal window | Average true range of high, low and close over the last n bars (Wilder). |
| `returns` | series, window length | number | causal window | x / x[n] - 1. |
| `log_returns` | series, window length | number | causal window | log(x / x[n]). |
| `momentum` | series, window length | number | causal window | x - x[n]. |
| `crosses_above` | series, series | bool | causal window | a > b now and a <= b one bar ago. |
| `crosses_below` | series, series | bool | causal window | a < b now and a >= b one bar ago. |
| `climbing` | series, window length | bool | causal window | x increased on each of the last n bars. |
| `dropping` | series, window length | bool | causal window | x decreased on each of the last n bars. |
| `cumsum` | series | number | expanding window | Running sum from the first bar. |
| `cummax` | series | number | expanding window | Running maximum. |
| `cummin` | series | number | expanding window | Running minimum. |
| `expanding_mean` | series | number | expanding window | Mean of all bars up to t. |
| `expanding_std` | series | number | expanding window | Std. dev. of all bars up to t. |
| `expanding_slope` | series, series | number | expanding window | How much y moves when x moves by 1, over all bars up to t. |
| `expanding_zscore` | series | number | expanding window | (x - mean) / std using all bars up to t. |
| `bars_since` | bool series | number | expanding window | Bars since cond was last true. |
| `future` | series, bar count | number | reads ahead | x, k bars ahead. |
| `lead` | series, bar count | number | reads ahead | x, k bars ahead (same as future). |
| `zscore` | series | number | full sample | (x - mean) / std over the whole dataset. |
| `mean` | series | number | full sample | Mean over the whole dataset. |
| `std` | series | number | full sample | Std. dev. over the whole dataset. |
| `demean` | series | number | full sample | x minus its full-sample mean. |
| `minmax` | series | number | full sample | Scale x to [0, 1] with the full-sample min and max. |
| `quantile` | series, constant number | number | full sample | The q-quantile of x over the whole dataset. |
| `slope` | series, series | number | full sample | How much y moves when x moves by 1, fitted on the whole dataset. |
| `two_sided_ema` | series, window length | number | full sample | ema run forward and then backward over the whole dataset, so it has no delay. |
| `bfill` | series | number | back-fill | Fill gaps with the next valid value. |
| `interpolate` | series | number | back-fill | Linear interpolation between the previous and next valid values. |
| `rank` | series | number | cross-section | Percentile rank across the universe, in [0, 1]. |
| `cs_zscore` | series | number | cross-section | z-score across the universe. |
| `cs_demean` | series | number | cross-section | x minus the universe mean. |
| `top` | series, bar count | bool | cross-section | True for the k members with the largest x. |
| `bottom` | series, bar count | bool | cross-section | True for the k members with the smallest x. |
| `resample` | series, period, aggregation; align= | number | resample | Aggregate x by week ("W") or month ("M"). align="end" (default) gives each bar the last completed period; align="start" labels a period with its own final value. |

Allocation, how the money is split: `allocate n stocks equally best by <formula>` (the same amount in each of at most n stocks) or `allocate n stocks by <formula> best by <formula>`, where each stock's share is proportional to the formula's value, for example `by inverse_volatility(volatility)` (1 / volatility) or `by momentum(close, 20)`. Negative or missing weights count as zero. The formula is checked against the earliest entry event, like a rule condition.

## 8. Diagnostics

| Code | Meaning |
| --- | --- |
| E001 | a decision uses a value not known strictly before it executes |
| E002 | reads the future (`future`, `lead`, negative lag, self-reference ahead) |
| E003 | full-sample statistic |
| E004 | centered window |
| E005 | declared availability is earlier than inferred |
| E006 | data is not point-in-time (revised data, back-adjusted prices) |
| E007 | outside data with no publication time, or joined on its event time |
| E008 | universe is not point-in-time (survivorship bias) |
| E009 | signal depends on itself on the same bar |
| E010 | gap filled from a later value |
| E011 | resample labels a period with its final value |
| E100–E106 | unknown name, bad arguments, type mismatch, non-constant, duplicate, missing declaration, invalid value |
| W001, W002 | accepted assumption, unused signal or universe |

## 9. Meaning and the guarantee

The reference evaluator (`nick.evaluator`) defines what every construct computes, one bar at a time. A strategy is **look-ahead free** if, for every bar t and every rule executing at E, changing any datum that is not known strictly before E(t) leaves the rule's decision at t unchanged (Fonseca's non-interference definition).

The claim NICK makes is: if `nk check` accepts a strategy, it is look-ahead free, **given** that the data's own timestamps are correct (prices belong to the bar they are stamped with, publication dates are true publication dates, index changes are dated correctly) and that the trading calendar is known in advance.

The proof on paper is in [soundness.md](soundness.md). It is about the rules, so the code is tested as well:

- `tests/test_corpus.py`: 39 leaky and 33 clean strategies. The checker gives the expected verdict on all 72, and the dynamic oracle witnesses a leak in every leaky strategy whose error is a real information leak.
- `tests/test_soundness.py`: Hypothesis generates random strategies from the whole language. Whenever the checker accepts one, the oracle perturbs all not-yet-known data and the decisions must not change.
- `tests/test_engine.py`: every clean strategy is backtested twice, with different data from some moment on. Cash and positions at that moment must be equal.
- `benchmarks/`: 25 look-ahead mistakes published by other people, and the same trades compared with two other tools.

A machine-checked proof is future work.

## 10. Data

`nk data download` fetches NIFTY 50 daily data from Yahoo Finance. Yahoo's prices and dividends are adjusted for later splits, so NICK undoes that and stores raw prices plus a dated table of splits and dividends. Windows are adjusted point-in-time: the window seen from bar t is adjusted only for actions with ex-date at or before t (Tu, Xiang and Huang 2026 show why back-adjustment leaks). This holds for every formula: at bar t, a price from an earlier bar is divided by the splits and dividends since then, and a volume is multiplied by the splits since then. NIFTY 50 membership is point-in-time up to December 2026 from a bundled history; `--membership` or `--changes` supplies another one. With `--today-only`, strategies must say `allow survivorship`.

`nk data nse` replaces every price with the one in NSE's own daily file, because Yahoo's have mistakes: a repeated close on some days, missing trading days, and older prices scaled for events it doesn't list. Yahoo is kept only for splits and dividends, and both are checked against NSE's files:

- A split counts only if NSE's price fell by about that much on the day. If it didn't, NICK looks at the 5 trading days on each side, and reports the split if it isn't there either.
- `nifty50_events.csv` adds the bonuses, demergers and rights issues that Yahoo leaves out. A bonus works like a split. A demerger is paid out in cash: the last close minus the first open, or the value listed in the file. A rights issue is paid out as the value of the right, `(close - offer price) * r / (1 + r)` for `r` new shares per old one.
- Yahoo also shrinks old dividends for bonuses and rights issues. NICK undoes this, unless that would make the amounts less round, which means Yahoo hadn't shrunk them.
- If Yahoo rescaled older prices on a day and none of the above explains it, `nk data nse` prints the day.
- `nifty50_events.csv` also has the 61 dividends of the 7 stocks Yahoo no longer has, and fixes 18 that come out wrong from Yahoo (wrong amount or day, missing, or never paid). They come from NSE's daily corporate-action files, read twice a week from 2010 to 2026. When an ex-date moved, the last file before it counts. A value of 0 means the dividend was never paid.

`nk run` uses `data/nifty50` if it exists. Otherwise, or with `--data sample`, it uses the practice prices in `src/nick/data/sample`: 60 made-up stocks, 2023 and 2024, with splits, dividends and a changing index of 50. They are drawn at random, with sizes measured on the real NIFTY 50 in those two years (volatility, correlation, overnight moves, turnover). The report always says that they are made up.

`nk run --format json` prints one JSON object instead of the report: `file`, `ok` and `strategies`. Each strategy that ran has its `name`, `universe`, `period`, `capital`, `results`, `assumptions`, `notes` and the paths of the `saved` files. Returns, volatility, the largest drop and the win rate are fractions, not percentages, and a number that isn't defined is `null`. If the checker rejects the file, nothing runs and `diagnostics` has the errors in the form `nk check --format json` uses. Other problems, such as missing prices or an entry and an exit on the same day, are a text in `error`, for the whole file or for the one strategy it concerns. The exit code is 0 when every strategy ran.

Not covered: small bonus debentures (Britannia, Dr Reddy's).

## References

- Fonseca (2026). *Look-Ahead-Freedom as Temporal Non-Interference*. arXiv:2607.04958.
- Tu, Xiang and Huang (2026). *Adjustment-Anchor Dependence in Formulaic Alpha Languages*. arXiv:2611.07751.
- Nystrom (2021). *Crafting Interpreters*.
- Pierce (2002). *Types and Programming Languages*.
- Aho, Lam, Sethi and Ullman (2006). *Compilers: Principles, Techniques, and Tools*.
