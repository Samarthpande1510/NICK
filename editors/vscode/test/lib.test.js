"use strict";

const test = require("node:test");
const assert = require("node:assert");
const fs = require("fs");
const path = require("path");
const lib = require("../src/lib");

const c01 = fs.readFileSync(path.join(__dirname, "sma_cross.nick"), "utf8");

test("outline of c01", () => {
  const top = lib.symbols(c01).map((s) => `${s.kind}:${s.name}`);
  assert.deepStrictEqual(top, ["enum:nifty", "class:sma_cross"]);
  const strat = lib.symbols(c01)[1];
  assert.strictEqual(strat.detail, "on nifty");
  assert.deepStrictEqual(strat.range.end, { line: 21, character: 1 });
  const names = strat.children.map((s) => `${s.kind}:${s.name}`);
  assert.deepStrictEqual(names, [
    "constant:fast",
    "constant:slow",
    "function:fast_ma",
    "function:slow_ma",
    "function:volatility",
    "event:entry long at next_open",
    "event:exit at next_open",
    "property:allocate 10 stocks by inverse_volatility(volatility) best by momentum(close, 20)[1]",
    "property:cost 0.1%",
    "property:interest 6%",
  ]);
  const fast = lib.allSymbols(c01).find((s) => s.name === "fast_ma");
  assert.deepStrictEqual(fast.selection.start, { line: 8, character: 11 });
  assert.strictEqual(lib.allSymbols(c01).find((s) => s.name === "fast").detail, "int = 20");
  assert.strictEqual(fast.detail, "signal @close");
});

test("comments and strings never start a statement", () => {
  const src = '# entry long when signal\nuniverse u { NIFTY50_PIT } # data here\nstrategy x on u {\nsignal w = resample(close, "W", "last")\n}\n';
  assert.deepStrictEqual(lib.statements(src).map((s) => s.keyword), ["universe", "strategy", "signal"]);
});

test("multi-line rules", () => {
  const src = "strategy x on u {\nentry long\n  when close > open\n  execute_at price(next_close)\n}\n";
  const r = lib.allSymbols(src).find((s) => s.kind === "event");
  assert.strictEqual(r.name, "entry long at next_close");
  assert.strictEqual(r.detail, "close > open");
  assert.strictEqual(r.range.end.line, 3);
});

test("hover", () => {
  assert.match(lib.hover("sma", c01), /sma\(x, n, center = \.\.\.\)/);
  assert.match(lib.hover("zscore", c01), /Always a look-ahead error/);
  assert.match(lib.hover("close", c01), /Known at the \*\*close of t\*\*/);
  assert.match(lib.hover("next_open", c01, "entry long when x execute_at "), /open of t\+1/);
  assert.match(lib.hover("@close", c01), /close of t/);
  assert.match(lib.hover("fast_ma", c01), /signal fast_ma @close = sma\(close, fast\)/);
  assert.match(lib.hover("NIFTY50_PIT", c01), /point-in-time/);
  assert.match(lib.hover("nifty", c01), /universe nifty \{ NIFTY50_PIT \}/);
  assert.match(lib.hover("fast", c01), /int fast = 20/);
  assert.match(lib.hover("float", c01), /decimal/);
  assert.match(lib.hover("magnitude", c01), /Absolute value/);
  assert.strictEqual(lib.hover("abs", c01), null);
});

test("definitions", () => {
  const d = lib.definitions(c01);
  assert.deepStrictEqual(Object.keys(d).sort(), ["fast", "fast_ma", "nifty", "slow", "slow_ma", "sma_cross", "volatility"]);
});

test("several universes and strategies in one file", () => {
  const src = [
    "universe banks { NIFTY50_PIT }",
    "universe today { NIFTY50 }",
    "strategy a on banks {",
    "    int n = 5",
    "    entry long when close[1] > sma(close[1], n) execute_at price(open)",
    "}",
    "strategy b on today {",
    "    float t = 0.5",
    "    entry long when rank(close[1]) > t execute_at price(open)",
    "}",
  ].join("\n");
  const s = lib.symbols(src);
  assert.deepStrictEqual(s.map((x) => `${x.kind}:${x.name}:${x.detail}`),
    ["enum:banks:NIFTY50_PIT", "enum:today:NIFTY50", "class:a:on banks", "class:b:on today"]);
  assert.deepStrictEqual(s[2].children.map((x) => x.name), ["n", "entry long at open"]);
  assert.deepStrictEqual(s[3].children.map((x) => x.name), ["t", "entry long at open"]);
  assert.deepStrictEqual(s[3].range.end, { line: 9, character: 1 });
  const labels = lib.completions(src).map((c) => c.label);
  assert.ok(labels.includes("banks") && labels.includes("NIFTY50_PIT") && labels.includes("on"));
});

test("diagnostics from nk check --format json", () => {
  const json = JSON.stringify([
    {
      file: "x.nick",
      ok: false,
      diagnostics: [
        { code: "NICK-E001", severity: "error", message: "too late", line: 6, col: 17, end_line: 6, end_col: 18,
          label: "", notes: ["n1"], help: "execute_at price(next_open)" },
        { code: "NICK-W002", severity: "warning", message: "unused", line: 0, col: 0, end_line: 0, end_col: 0,
          label: "", notes: [], help: null },
      ],
    },
  ]);
  const [e, w] = lib.diagnostics(json);
  assert.deepStrictEqual(e.range, { start: { line: 5, character: 16 }, end: { line: 5, character: 17 } });
  assert.strictEqual(e.message, "too late\nnote: n1\nhelp: execute_at price(next_open)");
  assert.strictEqual(w.severity, "warning");
  assert.deepStrictEqual(w.range.start, { line: 0, character: 0 });
});

test("completions offer safe built-ins only", () => {
  const labels = lib.completions(c01).map((c) => c.label);
  assert.ok(labels.includes("sma") && labels.includes("fast_ma") && labels.includes("next_open"));
  assert.ok(!labels.includes("zscore") && !labels.includes("adj_close"));
  const sma = lib.completions(c01).find((c) => c.label === "sma");
  assert.strictEqual(sma.insert, "sma(${1:x}, ${2:n})");
});

test("a rule_when_holding block stays inside its strategy in the outline", () => {
  const src = "universe u { NIFTY50_PIT }\nstrategy a on u {\n  entry long when close > 1 execute_at price(next_open)\n  rule_when_holding {\n    exit when pnl > 0.1 execute_at price(next_open)\n  }\n  allocate 5 stocks equally\n}\nstrategy b on u {\n}\n";
  const syms = lib.symbols(src);
  const a = syms.find((s) => s.name === "a");
  assert.ok(a.children.some((c) => c.name.startsWith("exit")));
  assert.ok(a.children.some((c) => c.name.startsWith("allocate") || c.detail !== undefined));
  assert.ok(syms.some((s) => s.name === "b"));
});

test("market lines are statements with their own hover, and the words stay free", () => {
  const src = "strategy a on u {\n  signal cash = close\n  signal y = interest\n  allocate 5 stocks equally best by close\n  assume {\n  fill at most 5% of volume\n  cost impact 10 bps at 1% of volume\n  interest 6%\n  short costs 8%\n  delisting loses 30%\n  }\n}\n";
  assert.deepStrictEqual(lib.statements(src).map((s) => s.keyword),
    ["strategy", "signal", "signal", "allocate", "assume", "fill at most", "cost", "interest", "short costs", "delisting loses"]);
  assert.match(lib.hover("interest", src, "  ", " 6%"), /idle cash/);
  assert.match(lib.hover("assume", src, "  ", " {"), /required/);
  assert.match(lib.hover("cash", src, "signal x = ", " + 1"), /signal cash/);
  assert.match(lib.hover("impact", src, "  cost ", " 10 bps"), /four times/);
});

test("exit_when_leaving_universe is its own statement", () => {
  const src = "universe u { NIFTY50_PIT }\nstrategy a on u {\n  entry long when close > 1 execute_at price(next_open)\n  exit_when_leaving_universe execute_at price(open)\n  allocate 5 stocks equally\n}\n";
  assert.ok(lib.statements(src).some((s) => s.keyword === "exit_when_leaving_universe"));
  assert.ok(lib.allSymbols(src).some((s) => s.name === "exit on leaving at open"));
});

test("snippets use the current syntax", () => {
  const all = JSON.stringify(require("../snippets/nick.json"));
  assert.ok(!/execute_at (?!price\()/.test(all));
});

test("a universe with your own files", () => {
  const src = "universe mine { prices(data/small.csv), members(signal.csv) }\nstrategy a on mine {\n}\n";
  assert.deepStrictEqual(lib.statements(src).map((s) => s.keyword), ["universe", "strategy"]);
  assert.match(lib.hover("members", src), /first day it is out/);
});
