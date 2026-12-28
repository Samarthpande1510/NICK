# NICK

**No Information from Coming Knowledge.** A language for trading strategies whose compiler rejects look-ahead bias before anything runs.

A strategy has look-ahead bias when it uses a number it could not have known at the time of the trade. In NICK that is a compile error. The availability types behind it are from Fonseca (2026), [Look-Ahead-Freedom as Temporal Non-Interference](https://arxiv.org/abs/2607.04958).

## Install

```
pip install nick
```

This needs Python 3.12 or newer, and gives you the `nk` command.

## Use

```
universe nifty { NIFTY50_PIT }

strategy sma_cross on nifty {
    int fast = 20
    int slow = 50

    signal fast_ma @close = sma(close, fast)
    signal slow_ma @close = sma(close, slow)

    entry long when crosses_above(fast_ma, slow_ma) execute_at price(next_open)
    exit       when crosses_below(fast_ma, slow_ma) execute_at price(next_open)

    allocate 10 stocks equally best by momentum(close, 20)

    assume {
        cost 0.1%
        cash earns 6%
    }
}
```

```
nk check sma_cross.nick      # look for look-ahead
nk explain sma_cross.nick    # when each value is known and each rule trades
nk run sma_cross.nick        # backtest on made-up sample prices
nk fmt sma_cross.nick        # tidy the layout
nk data download             # get real NIFTY 50 prices
```

Change `next_open` to `close` and `nk check` stops you.

## More

- [Docs, with seven short lessons](https://samarthpande1510.github.io/NICK/)
- [Source and pictures](https://github.com/Samarthpande1510/NICK)
- [Guide](https://github.com/Samarthpande1510/NICK/blob/main/docs/guide.md)
- [Language spec](https://github.com/Samarthpande1510/NICK/blob/main/docs/spec.md)

AGPL-3.0 licence. The strategies you write are yours. For research and learning, not investment advice.
