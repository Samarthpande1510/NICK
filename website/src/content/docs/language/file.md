---
title: What a file looks like
description: The parts of a .nick file, comments, names and numbers.
---

A NICK file is a plain text file whose name ends in `.nick`. It has two kinds of blocks: a **universe**, which says which stocks, and a **strategy**, which says what to do with them.

```nick
universe nifty { NIFTY50_PIT }

strategy buy_strength on nifty {
    int days = 60
    signal strength = returns(close, days)

    entry long when strength > 0.1 execute_at price(next_open)
    exit when strength < 0 execute_at price(next_open)

    allocate 10 stocks equally best by returns(close, 60)

    assume {
        cost 0.1%
        cash earns 6%
    }
}
```

## What can go in a strategy

| Line | What it’s for | Needed? |
| --- | --- | --- |
| `int`, `float`, `bool` | a setting with a name | no |
| `signal` | an idea with a name | no |
| `data` | company numbers, such as profits | no |
| `entry` | when to buy | **yes** |
| `exit` | when to sell | no, but you’ll want one |
| `allocate … best by …` | how to split the money, and which stocks to choose | **yes** |
| `assume { … }` | fees, and what idle cash earns | **yes** |
| `allow` | accept a known problem | only for some data |

The lines can go in any order. We put settings first, then signals, rules and money, because it reads well.

:::note[Why some lines are a must]
A test that forgets fees, or doesn’t say which stocks it would pick, gives a number you can’t trust. So NICK asks for `best by`, `cost` and `cash earns` every time. If you want no fees, write `cost 0%`.
:::

## Settings: `int`, `float` and `bool`

Give a number a name when you use it more than once, or might want to change it later.

```nick
int days = 20
float limit = 0.05
bool use_volume = true
```

- `int` is a whole number, such as `20`.
- `float` can have a decimal point, such as `0.05`.
- `bool` is `true` or `false`.

A setting never changes while the strategy runs. For something that changes every day, use a [signal](../signals/).

## Comments

Write notes for yourself after `#` or `//`. NICK ignores them.

```nick
# This whole line is a note
int days = 20   # so is this part
```

## Names

You choose the names of your strategies, signals and settings. Use letters, numbers and `_`, and don’t start with a number. Capital letters matter, so `Fast` and `fast` are different.

You can’t use a word NICK already uses, such as `close`, `signal` or `sma`.

## Spaces and new lines

They don’t matter. A long rule can go over several lines:

```nick
signal strong = returns(close, 60) > 0.1
signal busy = volume > sma(volume, 20)

entry long
    when strong and busy
    execute_at price(next_open)
```

## Several strategies in one file

One file can hold as many as you like. They can share a universe:

```nick
universe nifty { NIFTY50_PIT }

strategy quick on nifty {
    entry long when close > sma(close, 10) execute_at price(next_open)
    exit when close < sma(close, 10) execute_at price(next_open)
    allocate 10 stocks equally best by returns(close, 60)

    assume {
        cost 0.1%
        cash earns 6%
    }
}

strategy patient on nifty {
    entry long when close > sma(close, 200) execute_at price(next_open)
    exit when close < sma(close, 200) execute_at price(next_open)
    allocate 10 stocks equally best by returns(close, 60)

    assume {
        cost 0.1%
        cash earns 6%
    }
}
```

`nk run file.nick` runs both, one after the other. Each has its own money. To run one of them, add `--strategy patient`.
