---
title: 'E100 to E301: typing mistakes'
description: Misspelled words, missing brackets, and the warnings.
---

These have nothing to do with the future. Something is misspelled, missing or in the wrong place. Everyone makes them, every day.

## E100: unknown name

NICK doesn’t know this word. It often guesses what you meant.

```nick title="mistake.nick" expect="E100"
universe nifty { NIFTY50_PIT }

strategy mistake on nifty {
    entry long when clsoe > 100 execute_at price(next_open)
    allocate 10 stocks equally best by returns(close, 60)
    assume { cost 0.1% interest 6% }
}
```

```text output
error[NICK-E100]: unknown name `clsoe`
 --> mistake.nick:4:21
  |
4 |     entry long when clsoe > 100 execute_at price(next_open)
  |                     ^^^^^
  = help: did you mean `close`?
  = try:  entry long when close > 100 execute_at price(next_open)
```

**Fix:** correct the spelling. Remember that `Close` and `close` are different. If it’s a signal, check that you’ve made it.

You also get this if you use `entry_price`, `bars_held` or `pnl` in an `entry` rule. They only exist after you’ve bought something.

## E101: wrong number of things in the brackets

```nick title="mistake.nick" expect="E101"
universe nifty { NIFTY50_PIT }

strategy mistake on nifty {
    entry long when close > sma(close) execute_at price(next_open)
    allocate 10 stocks equally best by returns(close, 60)
    assume { cost 0.1% interest 6% }
}
```

```text output
error[NICK-E101]: `sma` takes 2 argument(s), got 1
 --> mistake.nick:4:29
  |
4 |     entry long when close > sma(close) execute_at price(next_open)
  |                             ^^^^^^^^^^
  = help: sma(series, window length): simple moving average.
```

**Fix:** `sma` also needs the number of days, as in `sma(close, 20)`. [Find a function](../../functions/find/) shows what each one needs.

## E102: the wrong kind of value

There are two kinds of values: numbers, and yes or no. This rule needs a yes or no, and got a number:

```nick title="mistake.nick" expect="E102"
universe nifty { NIFTY50_PIT }

strategy mistake on nifty {
    entry long when close execute_at price(next_open)
    allocate 10 stocks equally best by returns(close, 60)
    assume { cost 0.1% interest 6% }
}
```

```text output
error[NICK-E102]: a rule's condition must be a bool, found a number
 --> mistake.nick:4:21
  |
4 |     entry long when close execute_at price(next_open)
  |                     ^^^^^
  = help: compare it with something, such as `> 0`
```

**Fix:** compare it with something, as in `close > 100`.

You also get this for `int days = 2.5`, because an `int` must be a whole number. Use `float`.

## E103: must be a fixed number

Some things can’t change from day to day, such as the number of days in an average.

```nick title="mistake.nick" expect="E103"
universe nifty { NIFTY50_PIT }

strategy mistake on nifty {
    entry long when close > sma(close, volume) execute_at price(next_open)
    allocate 10 stocks equally best by returns(close, 60)
    assume { cost 0.1% interest 6% }
}
```

```text output
error[NICK-E103]: the window length of `sma` must be a whole number known at compile time
 --> mistake.nick:4:40
  |
4 |     entry long when close > sma(close, volume) execute_at price(next_open)
  |                                        ^^^^^^
  = help: use a plain number or an `int` constant
```

**Fix:** use a plain number, or an `int` setting.

## E104: written twice

```nick title="mistake.nick" expect="E104"
universe nifty { NIFTY50_PIT }

strategy mistake on nifty {
    signal close = sma(open, 5)
    entry long when close > 100 execute_at price(next_open)
    allocate 10 stocks equally best by returns(close, 60)
    assume { cost 0.1% interest 6% }
}
```

```text output
error[NICK-E104]: `close` is a built-in name and cannot be redefined
 --> mistake.nick:4:5
  |
4 |     signal close = sma(open, 5)
  |     ^^^^^^^^^^^^^^^^^^^^^^^^^^^
  = help: choose another name
```

**Fix:** choose another name. You get the same error if you write a line such as `allocate` twice.

## E105: something is missing

```nick title="mistake.nick" expect="E105"
universe nifty { NIFTY50_PIT }

strategy mistake on nifty {
    exit when close < 100 execute_at price(next_open)
    allocate 10 stocks equally best by returns(close, 60)[1]
    assume { cost 0.1% interest 6% }
}
```

```text output
error[NICK-E105]: strategy has exit rules but no entry rule
 --> mistake.nick:3:10
  |
3 | strategy mistake on nifty {
  |          ^^^^^^^
```

**Fix:** add the missing line. Here, a strategy that never buys has nothing to sell.

You get the same error without `best by`, `cost` or `interest`. Every strategy needs them, and the message shows what to add. [Why?](../../language/file/#what-can-go-in-a-strategy)

## E106: NICK can’t read this part

```nick title="mistake.nick" expect="E106"
universe nifty { NIFTY50_PIT }

strategy mistake on nifty {
    entry long when close > 100
    allocate 10 stocks equally best by returns(close, 60)[1]
    assume { cost 0.1% interest 6% }
}
```

```text output
error[NICK-E106]: this rule needs a trade time before `allocate`
 --> mistake.nick:4:32
  |
4 |     entry long when close > 100
  |                                ^ missing here
  = help: write `... when <condition> execute_at price(next_open)`
  = try:  entry long when close > 100 execute_at price(next_open)
```

**Fix:** look at the marked place **and just before it**. NICK only notices a problem when the next word doesn’t fit, so the real mistake can be a little earlier. Here, the rule on line 4 has no `execute_at`. If there’s a `try` line, you can copy it.

Other usual causes:

- a missing `)` or `}`
- `1 < x < 5`, which has to be `between(x, 1, 5)`
- a value out of range, such as `cost 200%`
- `cost` or `interest` outside the [`assume` block](../../language/costs/)
- `add_upto` or `on_conflict_exit` anywhere but the end of an `entry` line
- `add up to 3 times` and `on conflict exit`, the old way to write those two
- `cash earns 6%`, the old way to write `interest 6%`

## E301: buy and sell on the same day

This one appears after a backtest, not in `nk check`. Your entry and exit rules were both true for the same stock on the same day, and NICK won’t guess which one you meant.

**Fix:** add `on_conflict_exit` or `on_conflict_entry` to the end of your entry line. [More about it](../../language/rules/#if-a-buy-and-a-sale-fire-together)

## W001: a problem you accepted

You wrote `allow …`, so NICK carries on and reminds you. There’s nothing to fix. [More about `allow`](../../language/allow/)

## W002: never used

You wrote a signal, a universe or a rule that can’t change anything.

```nick title="unused.nick" expect="W002"
universe nifty { NIFTY50_PIT }

strategy unused on nifty {
    signal average = sma(close, 50)
    entry long when close > 100 execute_at price(next_open)
    allocate 10 stocks equally best by returns(close, 60)
    assume { cost 0.1% interest 6% }
}
```

```text output
warning[NICK-W002]: signal `average` is never used by a rule
 --> unused.nick:4:5
  |
4 |     signal average = sma(close, 50)
  |     ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
```

**Fix:** use it or delete it. Often it means you forgot to add it to a rule.
