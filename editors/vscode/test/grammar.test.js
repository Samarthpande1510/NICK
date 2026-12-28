"use strict";

const test = require("node:test");
const assert = require("node:assert");
const fs = require("fs");
const path = require("path");
const { tokenize } = require("./tokens");
const lib = require("../src/lib");

const CORPUS = path.join(__dirname, "..", "..", "..", "corpus");
const files = ["clean", "leaky"].flatMap((d) =>
  fs.readdirSync(path.join(CORPUS, d)).map((f) => path.join(CORPUS, d, f)),
);

function scopeOf(tokens, text, nth = 0) {
  const hits = tokens.filter((t) => t.text.trim() === text);
  assert.ok(hits.length > nth, `token ${text} not found`);
  return hits[nth].scopes.join(" ");
}

test("c01 colours every kind of word", async () => {
  const src = fs.readFileSync(path.join(CORPUS, "clean/c01_sma_cross.nick"), "utf8");
  const t = await tokenize(src);
  const expect = {
    strategy: "keyword.control.statement.nick",
    sma_cross: "entity.name.type.strategy.nick",
    NIFTY50_PIT: "support.class.universe.nick",
    universe: "keyword.control.statement.nick",
    on: "keyword.control.statement.nick",
    int: "storage.type.nick",
    fast: "entity.name.variable.param.nick",
    fast_ma: "entity.name.function.signal.nick",
    "@close": "storage.type.annotation.nick",
    sma: "support.function.builtin.nick",
    crosses_above: "support.function.builtin.nick",
    when: "keyword.control.rule.nick",
    next_open: "constant.language.event.nick",
    allocate: "keyword.control.statement.nick",
    stocks: "keyword.control.rule.nick",
    by: "keyword.control.rule.nick",
    inverse_volatility: "support.function.builtin.nick",
    "0.1%": "constant.numeric.nick",
    "20": "constant.numeric.nick",
  };
  for (const [word, scope] of Object.entries(expect)) {
    assert.ok(scopeOf(t, word).includes(scope), `${word}: ${scopeOf(t, word)}`);
  }
  assert.ok(scopeOf(t, "nifty", 0).includes("entity.name.type.universe.nick"));
  assert.ok(scopeOf(t, "nifty", 1).includes("entity.name.type.universe.nick"));
  assert.ok(scopeOf(t, "slow").includes("entity.name.variable.param.nick"));
  assert.ok(scopeOf(t, "# Moving-average crossover on NIFTY 50, trading at the next open.").includes("comment"));
  const closes = t.filter((x) => x.text === "close").map((x) => x.scopes.join(" "));
  assert.ok(closes.every((s) => s.includes("variable.language.field.nick")));
});

test("market lines are coloured only as whole phrases", async () => {
  const t = await tokenize("signal cash = close\nsignal y = cash + 1\nfill at most 5% of volume\ncost impact 10 bps at 1% of volume\ncash earns 6%\nshort costs 8%");
  const m = await tokenize("allocate 5 stocks equally best by close\nassume {\n  cost 0.1%\n}");
  for (const w of ["best", "assume", "cost"]) assert.ok(scopeOf(m, w).includes("keyword.control.statement.nick"), w);
  for (const w of ["fill at most", "cash earns", "short costs"]) assert.ok(scopeOf(t, w).includes("keyword.control.statement.nick"), w);
  for (const w of ["of", "at"]) assert.ok(scopeOf(t, w).includes("keyword.control.rule.nick"), w);
  assert.ok(scopeOf(t, "impact").includes("entity.name.tag.cost.nick"));
  assert.ok(!t.some((x) => x.text.trim() === "cash" && x.scopes.join(" ").includes("keyword")));
});

test("events after execute_at are events, not fields", async () => {
  const t = await tokenize("entry long when open > close[1] execute_at price(close)\nexit when x execute_at price(open)");
  const last = t.filter((x) => x.text === "close").pop();
  assert.ok(last.scopes.join(" ").includes("constant.language.event.nick"));
  assert.ok(t.find((x) => x.text === "open").scopes.join(" ").includes("variable.language.field.nick"));
  assert.ok(t.filter((x) => x.text === "open").pop().scopes.join(" ").includes("constant.language.event.nick"));
});

test("leaky built-ins and adj_close are marked", async () => {
  const t = await tokenize("entry long when zscore(close) > future(close, 1) and adj_close > bfill(volume) execute_at price(next_open)");
  for (const w of ["zscore", "future", "bfill"]) {
    assert.ok(scopeOf(t, w).includes("support.function.builtin.leaky.nick"), w);
  }
  assert.ok(scopeOf(t, "adj_close").includes("variable.language.field.leaky.nick"));
});

test("data, typed constants, and bad annotations", async () => {
  const t = await tokenize(
    "int lookback = 60\nfloat k = 2.5\nbool on_off = true\ndata eps = fundamentals.eps known_at(report_date + 1)\nsignal s @closee = close\n}",
  );
  assert.ok(scopeOf(t, "lookback").includes("entity.name.variable.param.nick"));
  assert.ok(scopeOf(t, "int").includes("storage.type.nick"));
  assert.ok(scopeOf(t, "float").includes("storage.type.nick"));
  assert.ok(scopeOf(t, "k").includes("entity.name.variable.param.nick"));
  assert.ok(scopeOf(t, "on_off").includes("entity.name.variable.param.nick"));
  assert.ok(scopeOf(t, "eps").includes("entity.name.variable.data.nick"));
  assert.ok(scopeOf(t, "fundamentals").includes("support.class.dataset.nick"));
  assert.ok(scopeOf(t, "known_at").includes("support.function.builtin.nick"));
  assert.ok(scopeOf(t, "report_date").includes("support.class.dataset.column.nick"));
  assert.ok(scopeOf(t, "@closee").includes("invalid.illegal"));
});

test("every word in all corpus strategies is coloured or is a name the file defines", async () => {
  assert.ok(files.length >= 50);
  for (const f of files) {
    const src = fs.readFileSync(f, "utf8");
    const defined = new Set(Object.keys(lib.definitions(src)));
    for (const tok of await tokenize(src)) {
      if (tok.scopes.length) continue;
      for (const w of tok.text.match(/[A-Za-z_][A-Za-z0-9_]*/g) || []) {
        assert.ok(defined.has(w), `${path.basename(f)} line ${tok.line + 1}: '${w}' has no colour`);
      }
    }
  }
});

test("position values have their own scope", async () => {
  const t = await tokenize("exit long when close < 0.95 * entry_price or bars_held > 5 or pnl > 0.2 execute_at price(next_open)");
  for (const w of ["entry_price", "bars_held", "pnl"]) {
    assert.ok(scopeOf(t, w).includes("variable.language.position.nick"), w);
  }
  assert.ok(scopeOf(t, "close").includes("variable.language.field.nick"));
});
