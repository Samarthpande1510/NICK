<div align="center">
<img src="docs/assets/logo.png" alt="The NICK logo, a black swan and a white swan on a disc" width="190">
<br><br>
<img src="docs/assets/eye.jpg" alt="An eye with a star reflected in it" width="100%">


# NICK

**The trading language that won't let you cheat.**

[![Try it in your browser](https://img.shields.io/badge/try%20it-in%20your%20browser-f47230?style=for-the-badge)](https://samarthpande1510.github.io/NICK/playground/)
[![Read the docs](https://img.shields.io/badge/docs-read%20them-8E5BD8?style=for-the-badge)](https://samarthpande1510.github.io/NICK/)
[![CI](https://img.shields.io/github/actions/workflow/status/Samarthpande1510/NICK/ci.yml?branch=main&style=for-the-badge&label=tests)](https://github.com/Samarthpande1510/NICK/actions)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-8E5BD8?style=for-the-badge)](pyproject.toml)
[![AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-8E5BD8?style=for-the-badge)](LICENSE)
[![Stars](https://img.shields.io/github/stars/Samarthpande1510/NICK?style=for-the-badge&color=8E5BD8)](https://github.com/Samarthpande1510/NICK/stargazers)

If a backtest looks too good, it may be using tomorrow's prices by accident.<br>
NICK finds that mistake **before the backtest runs**, and shows you the line.

[Playground](https://samarthpande1510.github.io/NICK/playground/) · [Quick start](#-quick-start) · [How it works](#-how-it-works) · [Test results](#-does-it-work) · [Docs](https://samarthpande1510.github.io/NICK/) · [Break it](#-break-it)

<img src="docs/assets/demo.gif" alt="nk check finds a look-ahead mistake, and after one word is changed it passes" width="760">

<sub>Real output, with three of the notes left out.</sub>

</div>

## 📖 Learn NICK in seven short lessons

<div align="center">

<a href="https://samarthpande1510.github.io/NICK/"><img src="docs/assets/docs.jpg" alt="The NICK docs site, with a black swan and a white swan on dark water" width="100%"></a>

**[Open the docs](https://samarthpande1510.github.io/NICK/)**, made for beginners. You don't need to know trading or programming.

[1. What is NICK?](https://samarthpande1510.github.io/NICK/start/what-is-nick/) ·
[2. Install it](https://samarthpande1510.github.io/NICK/start/install/) ·
[3. Your first strategy](https://samarthpande1510.github.io/NICK/start/first-strategy/) ·
[4. When is it known?](https://samarthpande1510.github.io/NICK/start/time/) ·
[5. Read an error](https://samarthpande1510.github.io/NICK/start/read-an-error/) ·
[6. Run a backtest](https://samarthpande1510.github.io/NICK/start/backtest/) ·
[7. Make it yours](https://samarthpande1510.github.io/NICK/start/make-it-yours/)

Already started? [Cheat sheet](https://samarthpande1510.github.io/NICK/reference/cheat-sheet/) · [Find a function](https://samarthpande1510.github.io/NICK/functions/find/) · [Look up an error](https://samarthpande1510.github.io/NICK/errors/find/) · [Ready-made strategies](https://samarthpande1510.github.io/NICK/reference/recipes/)

</div>

## 💸 One missing word turned ₹95 into ₹510

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/leak-dark.svg">
  <img src="docs/assets/leak-light.svg" alt="The same strategy on random prices: 510 rupees with the mistake, 95 without it">
</picture>

Both lines are the same strategy on the same **random** prices, so there is nothing to win. The orange one forgot a single
`.shift(1)` in pandas, so it uses a day's closing price to decide and still collects that same day's gain. Nothing crashes
and nothing warns you.
This is called **look-ahead bias**. In NICK it's a compile error. ([The script](tools/leak_chart.py))

## 📸 Screenshots

| In VS Code, as you type | `nk explain`: when is everything known? |
| :---: | :---: |
| <img src="docs/assets/vscode.png" alt="A look-ahead error underlined in VS Code"> | <img src="docs/assets/explain.png" alt="nk explain lists when each signal is known and when each rule trades"> |

<div align="center">
<br>
<img src="docs/assets/city.jpg" alt="Someone walking between towers at night towards a star" width="100%">
<br><br>

**Every trade walks into a day you can't see yet. NICK makes sure your backtest does too.**

</div>

## ✨ Why NICK?

- 🛑 **It stops you early.** A strategy that uses the future doesn't compile, so there is no fake result to fall for.
- 💬 **The errors help.** You see which value wasn't known yet, why, and how to fix it.
- 📖 **You can read it.** `entry long when crosses_above(fast, slow) execute_at price(next_open)` means what it says.
- 🕰️ **The index as it was.** NIFTY 50 members on every past date, with the stocks that later dropped out or shut down.
- 🧾 **Honest trades.** Whole shares, costs, splits, dividends and limits on how much you can buy in a day.
- ⚡ **Quick.** Checking takes a few milliseconds. 15 years of 50 stocks takes about 0.7 seconds to backtest.

## 🔍 What it catches

| Mistake | Example |
| --- | --- |
| Trading at the price that gave you the signal | `close > sma(close, 20)`, bought at that same `close` |
| Reading ahead | `future(close, 1)`, `close[-1]` |
| Averages over the whole history | `zscore(close)`, `minmax(volume)` |
| Windows that look both ways | `sma(close, 21, center = true)` |
| Numbers that were corrected later | `fundamentals_latest.eps`, `adj_close` |
| Results dated before they were published | `known_at(period_end)` |
| Testing only on the survivors | today's NIFTY 50 list, used in 2010 |
| Filling gaps from the future | `bfill(volume)`, `interpolate(close)` |

## 🧠 How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/how-dark.svg">
  <img src="docs/assets/how-light.svg" alt="NICK works out when every value is known and compares it with when the trade happens">
</picture>

Every value has a type that says **when it becomes known**. Today's open is known in the morning, and today's close only
when the market shuts. Before anything runs, NICK compares that with the moment of each trade. If the trade comes first, you get an
error.

The idea comes from **Fonseca (2026)**,
*[Look-Ahead-Freedom as Temporal Non-Interference](https://arxiv.org/abs/2607.04958)*. NICK builds a full strategy language
and a backtester on top of it.

## 🚀 Quick start

**No install:** open the [playground](https://samarthpande1510.github.io/NICK/playground/), pick "One that cheats" and press Run.

**On your computer:** you need [Python](https://www.python.org/downloads/) 3.12 or newer. No account, API key or download of prices for this part.

**1. Install**

```bash
pip install nick
```

If pip refuses, or your Python is older, use [uv](https://docs.astral.sh/uv/getting-started/installation/), which brings its
own Python: `uv tool install --python 3.12 nick`.

**2. Check a strategy that cheats**

```bash
curl -O https://raw.githubusercontent.com/Samarthpande1510/NICK/main/examples/cross.nick
nk check cross.nick
```

**3. Fix it.** Open `cross.nick`, change `price(close)` to `price(next_open)`, and check again.

```
cross.nick: cross: no look-ahead
```

**4. Backtest it**

```bash
nk run cross.nick
```

This uses the practice prices that come with NICK: 60 made-up stocks over 2 years. They show you how it works, and say
nothing about real markets.

<details>
<summary><b>📈 Backtest it on real NIFTY 50 prices</b></summary>

<br>

```bash
nk data download --start 2010-01-01
nk data nse
nk run cross.nick
```

`nk data nse` takes 5 to 25 minutes and 150 MB the first time. It takes the prices from the exchange's own daily files,
because the free ones have mistakes and missing days. The data stays on your computer. NICK doesn't ship real prices,
because we aren't allowed to share them.

</details>

<details>
<summary><b>📂 Backtest it on your own prices</b></summary>

<br>

Any daily prices work, such as small companies, US stocks or crypto. Name the files in the universe block:

```
universe mine { prices(price.csv), members(member.csv) }
```

`price.csv` needs the columns `date, symbol, open, high, low, close, volume`. `member.csv` says when each stock was in your
list, with `symbol, start, end`. [All the details](docs/guide.md#your-own-prices)

</details>

<details>
<summary><b>🎨 Get the VS Code extension</b></summary>

<br>

Errors while you type with fixes you can click, timing hints, and tidying on save.

It isn't in the Marketplace yet. For now, build it from a clone (you need Node.js):

```bash
git clone https://github.com/Samarthpande1510/NICK && cd NICK/editors/vscode
npx @vscode/vsce package --allow-missing-repository -o nick.vsix
code --install-extension nick.vsix
```

NICK works in Neovim, Helix and other editors too, through `nk lsp`. [How to set it up](https://samarthpande1510.github.io/NICK/reference/editors/)

</details>

## 🧪 Does it work?

| Question | Result |
| --- | --- |
| 25 real mistakes, from GitHub issues, docs and articles | **25 caught** |
| The same 25, fixed | **0 wrongly rejected** |
| 4,106 random strategies that NICK accepted, attacked by changing the future | **0 leaks found** |
| 9 strategies, also written for vectorbt and Backtrader | **the same trades in all three** |

**On real NIFTY 50 prices**, a breakout strategy that loses 1.6% a year "makes" 66.1% a year if you forget one shift. We
tried the same mistake in 8 strategies: 5 looked better than they are, and 3 looked worse.

On those same 25 mistakes, vectorbt gave no warning. It doesn't promise to, so you wouldn't know.

[All results and their limits](benchmarks/README.md) · [The proof](docs/soundness.md)

## 🔨 Break it

**Can you get a cheating strategy past `nk check`?** [Open an issue](https://github.com/Samarthpande1510/NICK/issues/new) with
the `.nick` file. Once it's fixed, your strategy joins the [test corpus](corpus), so the same leak can't come back.

## 📚 Documentation

| | |
| --- | --- |
| [**Docs site**](https://samarthpande1510.github.io/NICK/) | seven short lessons for beginners, and every function and error |
| [Guide](docs/guide.md) | commands, data, costs and every option |
| [Language spec](docs/spec.md) | every keyword and built-in, and when each value is known |
| [Example strategies](corpus) | 33 clean and 39 leaky ones |
| [Benchmarks](benchmarks/README.md) | how it was tested, and the limits |
| [Proof](docs/soundness.md) | why an accepted strategy can't look ahead |

## 🗺️ Next

- [x] Language, checker, backtester
- [x] NIFTY 50 history with prices from the exchange
- [x] How much look-ahead changes results on real data
- [x] On [PyPI](https://pypi.org/project/Nick/)
- [ ] VS Code Marketplace
- [x] Your own prices from CSV files, for any market
- [ ] More markets built in

## 🤝 Contributing

Bug reports, new example strategies and questions are all welcome.

```bash
git clone https://github.com/Samarthpande1510/NICK && cd NICK
uv sync --python 3.12
uv run pytest
```

## 🙏 Credits

- **Fonseca (2026)** for the availability types that NICK is built on.
- [vishalvx/nifty-indices-datasets](https://github.com/vishalvx/nifty-indices-datasets) for the NIFTY 50 membership history.

## ⚖️ Licence

Copyright (C) 2026 Samarth. NICK is free software under the [GNU AGPL, version 3 or later](LICENSE). You can use, change and
share it. If you share a changed version, or let people use it over a network, you have to give them its source code under
the same licence and keep the credit. The strategies you write in NICK are yours.

For research and learning, not investment advice.

<div align="center">
<br>

**If NICK saved you from a fake backtest, give it a ⭐ so the next person finds it.**

</div>
