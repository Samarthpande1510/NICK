# Why an accepted strategy can't look ahead

New here? Start with the [short version with pictures](soundness-short.pdf) (3 pages).

The claim: if `nk check` accepts a strategy and it uses no `allow` line, then no trading decision depends on anything
that becomes known at or after the moment of the trade.

The idea of giving every value an availability type, the definition of look-ahead freedom as "the same past gives the
same decision", and the first proof of this kind are Fonseca's (2026, arXiv:2607.04958). This page adapts that argument
to NICK, which differs in four ways: time is a fixed set of moments in each trading day, the built-in functions have
known timing instead of being opaque, signals may refer to each other and to their own past, and past prices are
rescaled when a share splits. It is a proof on paper. It has not been checked by a proof assistant.

## 1. Setting

A *moment* is a pair `(t, p)` of a trading day `t` and one of the phases pre-open < open < session < close < post-close.
Moments are ordered by day, then by phase.

The *market data* `D` is a finite set of data points, each with the moment it becomes known:

| Data point | Becomes known at |
| --- | --- |
| `open` of day u | (u, open) |
| `high`, `low`, `close`, `volume`, `vwap` of day u | (u, close) |
| index membership on day u | (u, pre-open) |
| a split or dividend with ex-date u | (u, pre-open) |
| a published row (company results, scores, economic figures, insider deals) with publication day u | (u, post-close) |

The list of trading days itself is public and the same in every `D` we compare.

**Same past.** `D ~ D' before m` means that `D` and `D'` hold the same data points among those known strictly before the
moment `m`. A data point that exists in only one of them must become known at `m` or later.

**Look-ahead free.** A rule that executes at event `E` is look-ahead free if for every day `t`, whenever
`D ~ D' before E(t)`, the rule gives the same answer for every stock on day `t` under `D` and under `D'`. Here
`E(t)` is `(t, open)`, `(t, close)`, `(t+1, open)` or `(t+1, close)`.

A *stamp* is `always`, a pair `(b, p)` or `never`. On day `u`, the stamp `(b, p)` stands for the moment `(u + b, p)`.
Write `a@u` for that moment. `always` comes before every moment and `never` after every moment.

**Value of an expression.** `[e](u; t)` is the value of `e` on day `u`, for all stocks at once, seen from decision day
`t`. The second day matters only for prices and volumes: they are expressed in day `t`'s shares, by multiplying with
the split and dividend factors between `u` and `t`. On a day outside the data the value is missing.

## 2. Signals always have a value

Take the graph whose points are pairs (signal, day) inside the data, with an arrow from `(s, u)` to `(r, v)` when working
out `s` on day `u` needs `r` on day `v`. Let `w(s, r)` be the largest number of days ahead at which `s` reads `r`,
negative for a lag. Then `v <= u + w(s, r)`.

**Lemma 1.** If the checker reports no E009 and no signal reading its own future, this graph has no cycle.

*Proof.* Around a cycle the days return to where they started, so the steps `v - u` add up to 0 and the sum of the `w`
is at least 0. The checker computes the largest sum of `w` over every path from a signal to itself and rejects the
strategy when it is 0 or more. ∎

The graph is finite, so every signal value can be worked out in finitely many steps, and we can prove facts about
values by induction along the graph.

**Lemma 2.** When inference stops, the stamp of every signal is at least the stamp that the rules give its expression.

*Proof.* Each round recomputes the stamps from the previous round. By Lemma 1's condition, going around a cycle moves a
stamp to a strictly earlier day, so the largest stamp comes from a path that visits no signal twice. There are `n`
signals, so after `n` rounds nothing changes. The checker runs up to `n + 2`. A declared stamp such as `@close` replaces
the computed one only when it is later; an earlier one is error E005. ∎

## 3. Expressions

**Lemma 3.** Let `e` have stamp `a`, not `never`, and let `m` be a moment with `a@u < m` and `(t, pre-open) < m`. If
`D ~ D' before m`, then `[e](u; t)` is the same under `D` and `D'`.

*Proof.* By induction along the graph of section 2, and inside each signal on the shape of `e`.

- **Constants** don't depend on the data.
- **`open`, `high`, `low`, `close`, `volume`, `vwap`.** The raw value is known at `a@u < m`, so it is the same. The
  rescaling factor uses actions with ex-dates up to the later of `u` and `t`. Up to `t` they are known by
  `(t, pre-open) < m`. Up to `u` they are known by `(u, pre-open)`, which is before `a@u`, since no price is known
  before the open.
- **`data x = src.col known_at(pub + k)`** reads, on day `u`, only rows published on day `u - k` or before. Those are
  known by `(u - k, post-close) = a@u < m`, so both sets of rows are equal, including which rows exist.
- **Membership** on day `u` is known at `(u, pre-open) = a@u`.
- **Operators, `if` and pointwise functions** take values on day `u` with stamps no later than `a`. By induction the
  inputs are the same, so the output is.
- **`e of "S"`** is the value of `e` for the stock S on the same day, put in S's own shares. The induction speaks about
  all stocks at once, so S is included.
- **`e[k]`** has stamp `a` moved by `-k` days, which on day `u` is the moment of `e` on day `u - k`. This holds for a
  negative `k` too.
- **Trailing windows, `ema`, `relative_strength_index`, `average_true_range`, `rolling_slope`, expanding functions, `ffill`, `bars_since`** read days `v <= u`
  only, and `a@v <= a@u < m`.
- **Centered windows** of length `n` read up to day `u + (n-1) div 2`, and the stamp is moved ahead by that much.
  **`future(e, k)` and `lead(e, k)`** are the same with `k`.
- **`rank`, `top` and the other functions across stocks** read the values and the membership of day `u`. The stamp is the
  later of the two, and stamps always speak about all stocks at once.
- **`resample` with `align = "end"`** reads days `v <= u`. Whether day `u` ends its week or month comes from the list of
  trading days, which is the same in `D` and `D'`.
- **`resample` with `align = "start"`** reads every day of the same week or month. There is at most one bar for each
  calendar date, so the last of them is at most 6 days ahead for a week and 30 for a month, and the stamp is moved ahead
  by that much.
- **Signals.** By Lemma 2 the stamp of the signal is at least the stamp of its expression, and the induction covers the
  expression.
- **Functions over the whole history, back-fills, `adj_close` and revised data** have stamp `never`, so there is nothing
  to show. ∎

## 4. Decisions

**Theorem 1.** In an accepted strategy without `allow`, every rule that doesn't use `entry_price`, `bars_held` or `pnl`
is look-ahead free, and so is its limit price if it has one. The same holds for `allocate ... by` and `best by`, at the
earliest moment an entry can execute.

*Proof.* The checker accepts a rule only if the stamp of its condition, and of membership, is strictly before `E`. So
`a@t < E(t)`. Every event is at the open or later, so `(t, pre-open) < E(t)` as well. Lemma 3 with `u = t` and
`m = E(t)` gives the same condition, and the same membership for entries. The check for `allocate` and `best by` is the
same one, with the earliest entry event. A limit is checked against the moment its order goes in, so it is the same too. ∎

**Why "strictly" matters.** With "at or before", today's close could trigger a trade at today's close.

## 5. The whole backtest

A rule about an open position depends on earlier trades, so the claim has to cover the account too.

**Theorem 2.** Take an accepted strategy without `allow`, a day `t` and a phase `p`, open or close. Suppose
`D ~ D' before (t, p)` and the prices at `(t, p)` are the same. Then after the orders at `(t, p)` are filled, the cash,
the positions and the list of trades are the same under `D` and `D'`.

If the strategy has limits, an order sent at an open can fill until that day's close. For such a strategy the high and
low of day `t` have to be the same as well. Whether your own order has filled is something you see during the day, so
`entry_price` gets the stamp session, and a rule at the close may use it. The orders themselves don't depend on that
day's high and low, by Theorem 1: which stocks to try, how many shares and at what limit are settled before the open.

*Proof.* By induction over the moments at which orders fill. Before the first one the account is the starting capital.
Between two of them the engine changes the account using only:

- calendar days, for interest and the cost of shorting, and the last known price of a short position
- splits, dividends, mergers and delistings of the day, known at the pre-open, and the last close before the day

Orders to be filled at `(t, p)` were decided on day `t` or `t - 1` by rules that execute at `(t, p)`. Without position
values they are the same by Theorem 1. `entry_price` and `bars_held` are known once the entry fills, and `pnl` also needs
the close. The checker gives them the stamp of the latest phase at which an entry can fill, and at least the close for
`pnl`. When that is strictly before `(t, p)`, the position is the same by induction and the close by assumption.

Filling uses the price at `(t, p)`, and for a limit the high or low of day `t`, the same by assumption, the account, the ranking and weights from Theorem 1, and the
average volume of earlier days. A held stock with no price at that moment is valued at its last price before it. ∎

The trade itself does use the price at which it fills, for example to work out how many whole shares the money buys.
That is not information used for the decision, but a real order at the open is placed before the exact price is known, so
the number of shares could differ slightly.

## 6. What this doesn't say

- **The data must be labelled correctly.** If a file says a result was published on 1 May and it came out on 20 May,
  NICK can't know.
- **The list of trading days is assumed to be known in advance.** Mostly it is, but NSE announced the extra Saturday and
  the Monday holiday of January 2024 only days before. `resample` with `align = "end"` relies on this on the last day
  of a week or month.
- **It is about each decision, not about you.** Trying 200 settings on the same years and keeping the best one, or
  picking stocks because you know how they did, is hindsight that no compiler can see.
- **`allow` lines are your own responsibility.** They are printed with every result.
- **Good strategies can be rejected.** The checker looks at when values are known, not at what is done with them.
  `close[-1] - close[-1] > 0` is rejected, though it never uses tomorrow's close in any way that matters. Fonseca shows
  that any sound checker that doesn't look inside the operations has to reject some strategies like this.
- **It is a proof about the rules, not about the Python code.** The random tests, and the test that changes future prices
  and compares trades, are there to catch the difference.

## 7. What writing it down found

Three steps of this proof failed on the first attempt, and each one was a real bug, now fixed and tested:

1. `align = "start"` moved the stamp ahead by 4 days for a week and 22 for a month. NSE sometimes trades on a Saturday,
   for example [on 20 January 2024](https://www.business-standard.com/markets/news/equity-markets-to-have-normal-trading-session-on-sat-holiday-on-mon-124011901135_1.html),
   so a week can have 6 trading days. A strategy could read Saturday's close
   on Monday and be accepted. The tests used calendars without weekend sessions, so they couldn't find it.
2. On the last day of the data, `resample` treated the current week as finished even in the middle of the week. That is
   not look-ahead, but the same day would give another answer once more data arrived.
3. An order at the open valued the account at that day's close if a held stock had no opening price that day.
