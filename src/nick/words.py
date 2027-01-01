"""Help text for NICK's words, shown by editors."""

from __future__ import annotations

from nick.builtins import Arg, Builtin
from nick.checker import ALLOWABLE
from nick.units import SLOPES

KEYWORDS: dict[str, str] = {
    "strategy": "A strategy block: `strategy name on universe { ... }`. A file may hold several.",
    "universe": "A named set of stocks: `universe banks { NIFTY50_PIT }`, or your own files: `universe mine { prices(my.csv), members(who.csv) }`. Strategies trade it with `on`.",
    "prices": "`prices(my.csv)`: your own daily prices, with the columns date, symbol, open, high, low, close and volume.",
    "members": "`members(who.csv)`: when each stock was in the universe, with the columns symbol, start and end. `end` is the first day it is out, or empty.",
    "splits": "`splits(my_splits.csv)`: share splits, with the columns date, symbol and ratio. 2 means one share became two.",
    "dividends": "`dividends(my_dividends.csv)`: dividends per share, with the columns date, symbol and amount.",
    "rule_when_holding": "Exit rules that only run while you own the stock: `rule_when_holding (entry_price, bars_held) { exit ... }`. The list is optional; if given, NICK checks it.",
    "exit_when_leaving_universe": "Sell a stock once it is no longer in the universe: `exit_when_leaving_universe execute_at price(<event>)`. Without this line a held stock stays until another exit fires.",
    "best": "`allocate 10 stocks equally best by <formula>`: when more stocks qualify than you have room for, take the ones with the highest value. Required.",
    "assume": "What the backtest assumes about the outside world: `assume { cost 0.1% interest 6% }`. `cost` and `interest` are required; write 0% if you want none.",
    "add_upto": "At the end of an `entry` line, `add_upto N times`: buy more of a stock you already own when this entry fires again, at most N extra times.",
    "on_conflict_exit": "At the end of an `entry` line: when this entry and an exit fire for the same stock on the same day, the exit wins.",
    "on_conflict_entry": "At the end of an `entry` line: when this entry and an exit fire for the same stock on the same day, the entry wins.",
    "on": "`strategy name on universe`: which declared universe the strategy trades.",
    "int": "A whole-number constant: `int fast = 20`.",
    "float": "A decimal constant: `float threshold = 1.5`.",
    "bool": "A true/false constant: `bool use_filter = true`.",
    "data": "Outside data: `data eps = fundamentals.eps known_at(report_date + 1)`.",
    "signal": "A named series. May use its own past (`s[1]`), never its present or future.",
    "entry": "Open a position: `entry long|short when <condition> execute_at price(<event>)`.",
    "exit": "Close a position: `exit [long|short] when <condition> execute_at price(<event>)`. Plain `exit` closes both.",
    "allocate": "How the money is split: `allocate 10 stocks equally best by <formula>` or `allocate 10 stocks by inverse_volatility(volatility) best by <formula>`.",
    "stocks": "`allocate n stocks ...`: hold at most n stocks at a time.",
    "by": "`allocate n stocks by inverse_volatility(volatility)`: calmer stocks get more money.",
    "equally": "`allocate n stocks equally`: the same money in each stock.",
    "cost": "Cost per trade, inside `assume`: `cost 0.1%` or `cost 10 bps`.",
    "when": "Starts the condition of a rule.",
    "execute_at": "`execute_at price(<event>)`: when the rule trades. The condition may use only values known strictly before it.",
    "limit": "`execute_at price(next_open, limit = close * 0.98)`: trade only at this price or better. Sent at an open, the order waits until that day's close. The limit too must be known before the order goes in.",
    "of": '`close of "HDFCBANK"`: the value for one named stock, whichever stock the rule is looking at.',
    "interest": "`interest 6%`: yearly interest on idle cash, added every day. Required.",
    "long": "Buy, expecting the price to rise.",
    "short": "Sell short, expecting the price to fall.",
}

PHRASES: dict[str, str] = {
    "fill at most": "`fill at most 5% of volume`: one day's trade in a stock is at most this share of its average volume over the 20 days before. The rest of a buy is dropped; the rest of a sale goes on the next day.",
    "cost impact": "`cost impact 10 bps at 1% of volume`: big orders move the price. An order of 1% of a day's usual volume costs 10 bps; four times the size costs twice the rate.",
    "short costs": "`short costs 8%`: yearly fee on the value of open shorts, charged every day.",
    "delisting loses": "`delisting loses 30%`: the loss on a stock that stops trading, when nobody knows what its holders got.",
}

EVENTS: dict[str, str] = {
    "open": "open of t: today's opening auction.",
    "close": "close of t: today's closing auction.",
    "next_open": "open of t+1: tomorrow's opening auction.",
    "next_close": "close of t+1: tomorrow's closing auction.",
}

KEYWORDS["allow"] = (
    "Accept a known data problem openly; it is reported with the results. One of: "
    + ", ".join(sorted(ALLOWABLE))
    + "."
)

BLOCKS: dict[str, str] = {
    "universe": "universe ${1:nifty} { ${2:NIFTY50_PIT} }",
    "strategy": "strategy ${1:name} on ${2:nifty} {\n    $0\n}",
    "rule_when_holding": "rule_when_holding {\n    $0\n}",
    "assume": "assume {\n    cost ${1:0.1}%\n    interest ${2:6}%\n}",
}

_ARG_NAMES = {
    Arg.SERIES: "x",
    Arg.BOOL_SERIES: "c",
    Arg.WINDOW: "n",
    Arg.BARS: "k",
    Arg.CONST: "c",
    Arg.PERIOD: "period",
    Arg.HOW: "how",
}


def arg_names(b: Builtin) -> list[str]:
    if b.name == "clip":
        return ["x", "lo", "hi"]
    if b.name == "quantile":
        return ["x", "q"]
    if b.name == "average_true_range":
        return ["high", "low", "close", "n"]
    if b.name in SLOPES:
        return ["y", "x", "n"][: len(b.args)]
    names = [_ARG_NAMES[a] for a in b.args]
    if names.count("x") > 1:
        letters = iter("abcdef")
        names = [next(letters) if n == "x" else n for n in names]
    return names


def signature(b: Builtin) -> str:
    return f"{b.name}({', '.join([*arg_names(b), *(f'{k} = ...' for k, _ in b.optional)])})"
