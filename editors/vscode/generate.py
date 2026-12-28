"""Write the VS Code grammar and hover data from the language's own tables."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from nick.avail import ANNOTATION_NAMES
from nick.builtins import BUILTINS, HOWS, PERIOD_MAX_BARS, STRATEGY_FUNCTIONS, Arg, Builtin, Timing
from nick.catalog import DATASETS, MARKET_FIELDS, Environment
from nick.checker import ALLOWABLE, POSITION_VALUES

HERE = Path(__file__).resolve().parent

STATEMENTS = [
    "strategy",
    "universe",
    "int",
    "float",
    "bool",
    "allow",
    "data",
    "signal",
    "entry",
    "exit",
    "rule_when_holding",
    "exit_when_leaving_universe",
    "allocate",
    "assume",
    "cost",
    "add",
    "fill at most",
    "cash earns",
    "short costs",
    "delisting loses",
]
OWN_FILES = ["prices", "members", "splits", "dividends"]
TYPES = ["int", "float", "bool"]
RULE_WORDS = [
    "when",
    "execute_at",
    "conflict",
    "up",
    "to",
    "times",
    "buy",
    "sell",
    "long",
    "short",
    "stocks",
    "by",
    "equally",
]
PHRASES = [s for s in STATEMENTS if " " in s]
EVENTS = ["next_open", "next_close", "open", "close"]
LEAKY = {Timing.LEAD, Timing.FULL_SAMPLE, Timing.BACKFILL}
STATEMENT_START = r"(?=\}|\b(?:" + "|".join(s.replace(" ", r"\s+") for s in STATEMENTS) + r")\b)"
NAME = r"[A-Za-z_][A-Za-z0-9_]*"

_ARG_NAMES = {
    Arg.SERIES: "x",
    Arg.BOOL_SERIES: "c",
    Arg.WINDOW: "n",
    Arg.BARS: "k",
    Arg.CONST: "c",
    Arg.PERIOD: "period",
    Arg.HOW: "how",
}


def words(ws: list[str] | set[str]) -> str:
    return "|".join(sorted(ws, key=lambda w: (-len(w), w)))


def arg_names(b: Builtin) -> list[str]:
    names = [_ARG_NAMES[a] for a in b.args]
    if names.count("x") > 1:
        letters = iter("abcdef")
        names = [next(letters) if n == "x" else n for n in names]
    if b.name == "clip":
        names = ["x", "lo", "hi"]
    if b.name == "quantile":
        names = ["x", "q"]
    return names


def signature(b: Builtin) -> str:
    parts = arg_names(b) + [f"{k} = ..." for k, _ in b.optional]
    return f"{b.name}({', '.join(parts)})"


def grammar() -> dict[str, object]:
    leaky = [n for n, b in BUILTINS.items() if b.timing in LEAKY]
    safe = (
        [n for n, b in BUILTINS.items() if b.timing not in LEAKY]
        + sorted(STRATEGY_FUNCTIONS)
        + ["if"]
    )
    fields = [n for n, f in MARKET_FIELDS.items() if not f.stamp.is_never]
    leaky_fields = [n for n, f in MARKET_FIELDS.items() if f.stamp.is_never]
    expr = [
        {"include": "#comment"},
        {"include": "#string"},
        {"include": "#annotation"},
        {"include": "#execute"},
        {"include": "#costpart"},
        {"include": "#phrase"},
        {"include": "#keyword"},
        {"include": "#function"},
        {"include": "#field"},
        {"include": "#option"},
        {"include": "#number"},
        {"include": "#operator"},
    ]
    return {
        "$schema": "https://raw.githubusercontent.com/martinring/tmlanguage/master/tmlanguage.json",
        "name": "NICK",
        "scopeName": "source.nick",
        "fileTypes": ["nick"],
        "patterns": [
            {"include": "#comment"},
            {"include": "#strategy"},
            {"include": "#universe"},
            {"include": "#ownfile"},
            {"include": "#constant"},
            {"include": "#allow"},
            {"include": "#data"},
            {"include": "#signal"},
            *expr[1:],
            {"match": r"[{}]", "name": "punctuation.section.block.nick"},
        ],
        "repository": {
            "comment": {
                "patterns": [
                    {"match": r"#.*$", "name": "comment.line.number-sign.nick"},
                    {"match": r"//.*$", "name": "comment.line.double-slash.nick"},
                ]
            },
            "string": {"match": r'"[^"\n]*"', "name": "string.quoted.double.nick"},
            "annotation": {
                "patterns": [
                    {
                        "match": r"(@)(" + words(list(ANNOTATION_NAMES)) + r")\b(?:(\[)(\d+)(\]))?",
                        "name": "storage.type.annotation.nick",
                    },
                    {"match": r"@" + NAME, "name": "invalid.illegal.annotation.nick"},
                ]
            },
            "strategy": {
                "match": r"\b(strategy)\s+(" + NAME + r")(?:\s+(on)\b(?:\s+(" + NAME + r"))?)?",
                "captures": {
                    "1": {"name": "keyword.control.statement.nick"},
                    "2": {"name": "entity.name.type.strategy.nick"},
                    "3": {"name": "keyword.control.statement.nick"},
                    "4": {"name": "entity.name.type.universe.nick"},
                },
            },
            "universe": {
                "match": r"\b(universe)\s+("
                + NAME
                + r")(?:\s*(\{)\s*(?:((?!(?:"
                + words(OWN_FILES)
                + r")\s*\()"
                + NAME
                + r")\s*)?(\})?)?",
                "captures": {
                    "1": {"name": "keyword.control.statement.nick"},
                    "2": {"name": "entity.name.type.universe.nick"},
                    "3": {"name": "punctuation.section.block.nick"},
                    "4": {"name": "support.class.universe.nick"},
                    "5": {"name": "punctuation.section.block.nick"},
                },
            },
            "ownfile": {
                "match": r"\b("
                + words(OWN_FILES)
                + r")\s*(\()\s*(\"[^\"\n]*\"|[^\s\"(){},]+)\s*(\))",
                "captures": {
                    "1": {"name": "support.function.builtin.nick"},
                    "2": {"name": "punctuation.parenthesis.nick"},
                    "3": {"name": "string.unquoted.file.nick"},
                    "4": {"name": "punctuation.parenthesis.nick"},
                },
            },
            "allow": {
                "match": r"\b(allow)\s+(" + NAME + r")",
                "captures": {
                    "1": {"name": "keyword.control.statement.nick"},
                    "2": {"name": "support.class.assumption.nick"},
                },
            },
            "constant": {
                "match": r"\b(" + words(TYPES) + r")\s+(" + NAME + r")",
                "captures": {
                    "1": {"name": "storage.type.nick"},
                    "2": {"name": "entity.name.variable.param.nick"},
                },
            },
            "data": {
                "begin": r"\b(data)\s+(" + NAME + r")",
                "beginCaptures": {
                    "1": {"name": "keyword.control.statement.nick"},
                    "2": {"name": "entity.name.variable.data.nick"},
                },
                "end": STATEMENT_START,
                "patterns": [
                    {"include": "#comment"},
                    {
                        "match": r"\b(" + NAME + r")(\.)(" + NAME + r")",
                        "captures": {
                            "1": {"name": "support.class.dataset.nick"},
                            "2": {"name": "punctuation.accessor.nick"},
                            "3": {"name": "support.class.dataset.column.nick"},
                        },
                    },
                    {
                        "begin": r"\b(known_at)\s*(\()",
                        "beginCaptures": {
                            "1": {"name": "support.function.builtin.nick"},
                            "2": {"name": "punctuation.parenthesis.nick"},
                        },
                        "end": r"\)",
                        "endCaptures": {"0": {"name": "punctuation.parenthesis.nick"}},
                        "patterns": [
                            {
                                "match": r"\b" + NAME + r"\b",
                                "name": "support.class.dataset.column.nick",
                            },
                            {"include": "#number"},
                            {"include": "#operator"},
                        ],
                    },
                    {"include": "#operator"},
                ],
            },
            "signal": {
                "match": r"\b(signal)\s+(" + NAME + r")",
                "captures": {
                    "1": {"name": "keyword.control.statement.nick"},
                    "2": {"name": "entity.name.function.signal.nick"},
                },
            },
            "costpart": {
                "match": r"\b(cost)\s+(" + NAME + r")(?=\s+[0-9.])",
                "captures": {
                    "1": {"name": "keyword.control.statement.nick"},
                    "2": {"name": "entity.name.tag.cost.nick"},
                },
            },
            "phrase": {
                "patterns": [
                    {
                        "match": r"\b(" + words(PHRASES).replace(" ", r"\s+") + r")\b",
                        "name": "keyword.control.statement.nick",
                    },
                    {
                        "match": r"\b(of)\s+(volume)\b",
                        "captures": {
                            "1": {"name": "keyword.control.rule.nick"},
                            "2": {"name": "variable.language.field.nick"},
                        },
                    },
                    {
                        "match": r"\bat(?=\s+[0-9.]+\s*(?:%|bps)\s+of\b)",
                        "name": "keyword.control.rule.nick",
                    },
                ]
            },
            "execute": {
                "match": r"\b(execute_at)\s+(price)\s*\(\s*(" + words(EVENTS) + r")\b",
                "captures": {
                    "1": {"name": "keyword.control.rule.nick"},
                    "2": {"name": "keyword.control.rule.nick"},
                    "3": {"name": "constant.language.event.nick"},
                },
            },
            "keyword": {
                "patterns": [
                    {"match": r"\b(" + words(TYPES) + r")\b", "name": "storage.type.nick"},
                    {
                        "match": r"\b("
                        + words([s for s in STATEMENTS if " " not in s] + ["best"])
                        + r"|on)\b",
                        "name": "keyword.control.statement.nick",
                    },
                    {
                        "match": r"\b(" + words(RULE_WORDS) + r")\b",
                        "name": "keyword.control.rule.nick",
                    },
                    {"match": r"\b(and|or|not)\b", "name": "keyword.operator.logical.nick"},
                    {"match": r"\b(true|false)\b", "name": "constant.language.boolean.nick"},
                    {
                        "match": r"\b(next_open|next_close)\b",
                        "name": "constant.language.event.nick",
                    },
                ]
            },
            "function": {
                "patterns": [
                    {
                        "match": r"\b(" + words(leaky) + r")\b(?=\s*\()",
                        "name": "support.function.builtin.leaky.nick",
                    },
                    {
                        "match": r"\b(" + words(safe) + r")\b(?=\s*\()",
                        "name": "support.function.builtin.nick",
                    },
                ]
            },
            "field": {
                "patterns": [
                    {
                        "match": r"\b(" + words(leaky_fields) + r")\b",
                        "name": "variable.language.field.leaky.nick",
                    },
                    {
                        "match": r"\b(" + words(list(POSITION_VALUES)) + r")\b",
                        "name": "variable.language.position.nick",
                    },
                    {
                        "match": r"\b(" + words(fields) + r")\b",
                        "name": "variable.language.field.nick",
                    },
                ]
            },
            "option": {
                "match": r"\b(" + NAME + r")\s*(?==(?!=))",
                "captures": {"1": {"name": "variable.parameter.option.nick"}},
            },
            "number": {
                "patterns": [
                    {
                        "match": r"\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b(?:\s*(%|bps\b))?",
                        "name": "constant.numeric.nick",
                    }
                ]
            },
            "operator": {
                "patterns": [
                    {"match": r"<=|>=|==|!=|<|>", "name": "keyword.operator.comparison.nick"},
                    {"match": r"[+\-*/]", "name": "keyword.operator.arithmetic.nick"},
                    {"match": r"=", "name": "keyword.operator.assignment.nick"},
                    {"match": r"[\[\]]", "name": "punctuation.lag.nick"},
                ]
            },
        },
    }


def hover_data() -> dict[str, object]:
    funcs = {}
    for n, b in BUILTINS.items():
        funcs[n] = {
            "signature": signature(b),
            "args": arg_names(b),
            "kinds": [a.value for a in b.args],
            "options": [k for k, _ in b.optional],
            "result": b.result.value,
            "timing": b.timing.value,
            "doc": b.doc,
            "leaky": b.timing in LEAKY,
            "fix": b.fix,
        }
    funcs["inverse_volatility"] = {
        "signature": "allocate n stocks by inverse_volatility(volatility)",
        "args": ["volatility"],
        "kinds": ["series"],
        "options": [],
        "result": "allocation",
        "timing": "checked against the entry event",
        "doc": "Give each stock a share of the money proportional to 1 / volatility, so calmer stocks get more. "
        "Only after `allocate n stocks by`.",
        "leaky": False,
        "fix": None,
    }
    funcs["if"] = {
        "signature": "if(c, a, b)",
        "args": ["c", "a", "b"],
        "kinds": ["bool series", "series", "series"],
        "options": [],
        "result": "type of a",
        "timing": "join of all three",
        "doc": "a where c is true, b where it is false. Both branches count for timing.",
        "leaky": False,
        "fix": None,
    }
    funcs["known_at"] = {
        "signature": "known_at(publication_column + lag)",
        "args": [],
        "kinds": [],
        "options": [],
        "result": "",
        "timing": "",
        "doc": "Which column says when a row was published, plus an optional lag in bars. "
        "A row published on day d is known after the close of d.",
        "leaky": False,
        "fix": None,
    }
    fields = {
        n: {"doc": f.doc, "known": str(f.stamp), "leaky": f.stamp.is_never, "fix": f.fix}
        for n, f in MARKET_FIELDS.items()
    }
    for n, doc in POSITION_VALUES.items():
        fields[n] = {
            "doc": doc[0].upper() + doc[1:] + ". Only in `exit` rules.",
            "known": "once the entry fills",
            "leaky": False,
            "fix": None,
        }
    datasets = {
        n: {
            "doc": d.doc,
            "point_in_time": d.point_in_time,
            "columns": {c: r.value for c, r in d.columns.items()},
        }
        for n, d in DATASETS.items()
    }
    universes = {
        n: {"doc": u.doc, "point_in_time": u.point_in_time}
        for n, u in Environment().universes.items()
    }
    return {
        "statements": STATEMENTS,
        "functions": funcs,
        "fields": fields,
        "datasets": datasets,
        "universes": universes,
        "annotations": {n: str(a) for n, a in ANNOTATION_NAMES.items()},
        "allow": sorted(ALLOWABLE),
        "periods": sorted(PERIOD_MAX_BARS),
        "hows": sorted(HOWS),
    }


def outputs() -> dict[Path, str]:
    return {
        HERE / "syntaxes" / "nick.tmLanguage.json": json.dumps(grammar(), indent=2) + "\n",
        HERE / "data" / "language.json": json.dumps(hover_data(), indent=2) + "\n",
    }


def main() -> int:
    for path, text in outputs().items():
        path.write_text(text, encoding="utf-8")
        print(f"wrote {path.relative_to(HERE)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
