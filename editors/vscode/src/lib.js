"use strict";

const LANG = require("../data/language.json");

const STATEMENT_RE = new RegExp(`\\b(${LANG.statements.join("|").replace(/ /g, "\\s+")})\\b`, "g");
const NAME = "[A-Za-z_][A-Za-z0-9_]*";

const KEYWORDS = {
  strategy: "A strategy block: `strategy name on universe { ... }`. A file may hold several.",
  universe: "A named set of stocks: `universe banks { NIFTY50_PIT }`, or your own files: `universe mine { prices(my.csv), members(who.csv) }`. Strategies trade it with `on`.",
  prices: "`prices(my.csv)`: your own daily prices, with the columns date, symbol, open, high, low, close and volume.",
  members: "`members(who.csv)`: when each stock was in the universe, with the columns symbol, start and end. `end` is the first day it is out, or empty.",
  splits: "`splits(my_splits.csv)`: share splits, with the columns date, symbol and ratio. 2 means one share became two.",
  dividends: "`dividends(my_dividends.csv)`: dividends per share, with the columns date, symbol and amount.",
  rule_when_holding: "Exit rules that only run while you own the stock: `rule_when_holding (entry_price, bars_held) { exit ... }`. The list is optional; if given, NICK checks it.",
  exit_when_leaving_universe: "Sell a stock once it is no longer in the universe: `exit_when_leaving_universe execute_at price(<event>)`. Without this line a held stock stays until another exit fires.",
  best: "`allocate 10 stocks equally best by <formula>`: when more stocks qualify than you have room for, take the ones with the highest value. Required.",
  assume: "What the backtest assumes about the outside world: `assume { cost 0.1% cash earns 6% }`. `cost` and `cash earns` are required; write 0% if you want none.",
  add: "`add up to N times`: buy more of a stock you already own when its entry fires again, at most N extra times.",
  conflict: "`on conflict exit` or `on conflict entry`: which rule wins when an entry and an exit fire for the same stock on the same day.",
  on: "`strategy name on universe`: which declared universe the strategy trades.",
  int: "A whole-number constant: `int fast = 20`.",
  float: "A decimal constant: `float threshold = 1.5`.",
  bool: "A true/false constant: `bool use_filter = true`.",
  allow: "Accept a known data problem openly; it is reported with the results. One of: " +
    LANG.allow.join(", ") + ".",
  data: "Outside data: `data eps = fundamentals.eps known_at(report_date + 1)`.",
  signal: "A named series. May use its own past (`s[1]`), never its present or future.",
  entry: "Open a position: `entry long|short when <condition> execute_at price(<event>)`.",
  exit: "Close a position: `exit [long|short] when <condition> execute_at price(<event>)`. Plain `exit` closes both.",
  allocate: "How the money is split: `allocate 10 stocks equally best by <formula>` or `allocate 10 stocks by inverse_volatility(volatility) best by <formula>`.",
  stocks: "`allocate n stocks ...`: hold at most n stocks at a time.",
  by: "`allocate n stocks by inverse_volatility(volatility)`: calmer stocks get more money.",
  equally: "`allocate n stocks equally`: the same money in each stock.",
  cost: "Cost per trade, inside `assume`: `cost 0.1%` or `cost 10 bps`.",
  when: "Starts the condition of a rule.",
  execute_at: "`execute_at price(<event>)`: when the rule trades. The condition may use only values known strictly before it.",
  long: "Buy, expecting the price to rise.",
  short: "Sell short, expecting the price to fall.",
};

const PHRASES = {
  "fill at most": "`fill at most 5% of volume`: one day's trade in a stock is at most this share of its average volume over the 20 days before. The rest of a buy is dropped; the rest of a sale goes on the next day.",
  "cost impact": "`cost impact 10 bps at 1% of volume`: big orders move the price. An order of 1% of a day's usual volume costs 10 bps; four times the size costs twice the rate.",
  "cash earns": "`cash earns 6%`: yearly interest on idle cash, added every day.",
  "short costs": "`short costs 8%`: yearly fee on the value of open shorts, charged every day.",
  "delisting loses": "`delisting loses 30%`: the loss on a stock that stops trading, when nobody knows what its holders got.",
};

const EVENTS = {
  open: "open of t: today's opening auction.",
  close: "close of t: today's closing auction.",
  next_open: "open of t+1: tomorrow's opening auction.",
  next_close: "close of t+1: tomorrow's closing auction.",
};

function blank(text) {
  return text.replace(/(#|\/\/)[^\n]*|"[^"\n]*"/g, (m) => " ".repeat(m.length));
}

function lineStarts(text) {
  const starts = [0];
  for (let i = 0; i < text.length; i++) if (text[i] === "\n") starts.push(i + 1);
  return starts;
}

function position(starts, offset) {
  let lo = 0;
  let hi = starts.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (starts[mid] <= offset) lo = mid;
    else hi = mid - 1;
  }
  return { line: lo, character: offset - starts[lo] };
}

function statements(text) {
  const clean = blank(text);
  // a file name such as data/small.csv isn't a statement
  const files = [...clean.matchAll(/\buniverse\b[^{}]*\{[^{}]*\}?/g)].map((m) => [m.index, m.index + m[0].length]);
  const hits = [...clean.matchAll(STATEMENT_RE)].filter((m) => !files.some(([a, z]) => a < m.index && m.index < z));
  return hits.map((m, i) => {
    const start = m.index;
    let end = i + 1 < hits.length ? hits[i + 1].index : clean.length;
    const close = clean.indexOf("}", start);
    if (m[1] === "universe") {
      if (close >= 0 && close < end) end = close + 1;
    } else if (m[1] === "strategy") {
      const open = clean.indexOf("{", start);
      if (open >= 0 && open < end) end = open;
    } else if (close >= 0 && close < end) {
      end = close;
    }
    while (end > start && /\s/.test(clean[end - 1])) end--;
    return { keyword: oneLine(m[1]), start, end, body: clean.slice(start, end) };
  });
}

function blocks(text) {
  const clean = blank(text);
  const out = [];
  for (const m of clean.matchAll(new RegExp(`\\bstrategy\\s+(${NAME})`, "g"))) {
    const open = clean.indexOf("{", m.index);
    let close = -1;
    for (let i = open, depth = 0; open >= 0 && i < clean.length; i++) {
      if (clean[i] === "{") depth++;
      else if (clean[i] === "}" && --depth === 0) { close = i; break; }
    }
    out.push({ name: m[1], start: m.index, end: close >= 0 ? close + 1 : clean.length });
  }
  return out;
}

function oneLine(s) {
  return s.replace(/\s+/g, " ").trim();
}

function symbols(text) {
  const flat = flatSymbols(text);
  const starts = lineStarts(text);
  const range = (a, b) => ({ start: position(starts, a), end: position(starts, b) });
  const out = [];
  const owners = blocks(text);
  for (const s of flat) {
    if (s.kind === "class") {
      const b = owners.find((o) => o.start === s.offset);
      if (b) s.range = range(b.start, b.end);
      s.children = [];
      out.push(s);
      continue;
    }
    const owner = owners.find((o) => o.start <= s.offset && s.offset < o.end);
    const parent = owner && out.find((p) => p.kind === "class" && p.offset === owner.start);
    if (parent) parent.children.push(s);
    else out.push(s);
  }
  return out;
}

function allSymbols(text) {
  return symbols(text).flatMap((s) => [s, ...(s.children || [])]);
}

function flatSymbols(text) {
  const starts = lineStarts(text);
  const range = (a, b) => ({ start: position(starts, a), end: position(starts, b) });
  const out = [];
  for (const st of statements(text)) {
    const b = st.body;
    const sym = (name, kind, detail, a, z) => ({
      offset: st.start,
      name,
      kind,
      detail,
      range: range(st.start, st.end),
      selection: range(st.start + a, st.start + z),
    });
    let m;
    switch (st.keyword) {
      case "strategy":
        if ((m = b.match(new RegExp(`^strategy\\s+(${NAME})(?:\\s+on\\s+(${NAME}))?`)))) {
          const a = b.indexOf(m[1], 8);
          out.push(sym(m[1], "class", m[2] ? `on ${m[2]}` : "strategy", a, a + m[1].length));
        }
        break;
      case "universe":
        if ((m = b.match(new RegExp(`^universe\\s+(${NAME})(?:\\s*\\{\\s*(${NAME}(?:\\s*\\([^(){}]*\\))?))?`)))) {
          const a = b.indexOf(m[1], 8);
          out.push(sym(m[1], "enum", m[2] || "universe", a, a + m[1].length));
        }
        break;
      case "int":
      case "float":
      case "bool":
        if ((m = b.match(new RegExp(`^(int|float|bool)\\s+(${NAME})\\s*=\\s*([\\s\\S]*)`)))) {
          const a = b.indexOf(m[2], m[1].length);
          out.push(sym(m[2], "constant", `${m[1]} = ${oneLine(m[3])}`, a, a + m[2].length));
        }
        break;
      case "data":
        if ((m = b.match(new RegExp(`^data\\s+(${NAME})\\s*=\\s*(${NAME}\\.${NAME})`)))) {
          const a = b.indexOf(m[1], 4);
          out.push(sym(m[1], "field", `data from ${m[2]}`, a, a + m[1].length));
        }
        break;
      case "signal":
        if ((m = b.match(new RegExp(`^signal\\s+(${NAME})\\s*(@\\w+(?:\\[\\d+\\])?)?`)))) {
          const a = b.indexOf(m[1], 6);
          out.push(sym(m[1], "function", m[2] ? `signal ${m[2]}` : "signal", a, a + m[1].length));
        }
        break;
      case "entry":
      case "exit": {
        const side = (b.match(/^(?:entry|exit)\s+(long|short)/) || [])[1] || null;
        const ev = (b.match(/execute_at\s+price\s*\(\s*(\w+)/) || [])[1] || "?";
        const cond = (b.match(/when\s+([\s\S]*?)\s+execute_at\b/) || [])[1] || "";
        const name = side ? `${st.keyword} ${side} at ${ev}` : `exit at ${ev}`;
        out.push(sym(name, "event", oneLine(cond), 0, st.keyword.length));
        break;
      }
      case "exit_when_leaving_universe": {
        const ev = (b.match(/execute_at\s+price\s*\(\s*(\w+)/) || [])[1] || "?";
        out.push(sym(`exit on leaving at ${ev}`, "event", "", 0, st.keyword.length));
        break;
      }
      case "allocate":
      case "cost":
      case "fill at most":
      case "cash earns":
      case "short costs":
      case "delisting loses":
      case "allow":
        out.push(sym(oneLine(b), "property", "", 0, st.keyword.length));
        break;
    }
  }
  return out;
}

function definitions(text) {
  const defs = {};
  for (const s of allSymbols(text)) {
    if (["constant", "field", "function", "enum", "class"].includes(s.kind)) defs[s.name] = s;
  }
  return defs;
}

function md(lines) {
  return lines.filter((l) => l !== null && l !== undefined && l !== "").join("\n\n");
}

function phraseAt(word, before, after) {
  return Object.keys(PHRASES).find((p) => {
    const w = p.split(" ");
    const i = w.indexOf(word);
    const left = w.slice(0, i).map((x) => `\\b${x}\\s+`).join("");
    const right = w.slice(i + 1).map((x) => `\\s+${x}\\b`).join("");
    return i >= 0 && new RegExp(`${left}$`).test(before) && new RegExp(`^${right}`).test(after);
  });
}

function hover(word, text, before = "", after = "") {
  if (word.startsWith("@")) {
    const name = word.slice(1);
    const when = LANG.annotations[name];
    if (!when) return null;
    return md([
      `**@${name}**: you claim this signal is known at **${when}**.`,
      "NICK checks the claim (error E005 if it is too early). `@close[1]` means one bar earlier.",
    ]);
  }
  if (/execute_at\s+price\s*\(\s*$/.test(before) && EVENTS[word]) {
    return md([`**execute_at price(${word})**: trades at ${EVENTS[word]}`,
      "The condition may use only values known strictly before this moment."]);
  }
  const phrase = phraseAt(word, before, after);
  if (phrase) return PHRASES[phrase];
  const f = LANG.functions[word];
  if (f) {
    return md([
      "```nick\n" + f.signature + "\n```",
      f.doc,
      f.kinds.length ? `Arguments: ${f.args.map((a, i) => `\`${a}\` ${f.kinds[i]}`).join(", ")}.` : null,
      f.result && f.timing ? `Returns a ${f.result}. Timing: ${f.timing}.` : null,
      f.leaky ? `⚠ **Always a look-ahead error.** ${f.fix ? "Instead: " + f.fix + "." : ""}` : null,
    ]);
  }
  const fld = LANG.fields[word];
  if (fld) {
    return md([
      `**${word}** (market field)`,
      fld.doc,
      fld.leaky ? `⚠ **Not point-in-time.** ${fld.fix || ""}` : `Known at the **${fld.known}**.`,
    ]);
  }
  if (EVENTS[word]) return md([`**${word}**: ${EVENTS[word]}`]);
  const ds = LANG.datasets[word];
  if (ds) {
    const cols = Object.entries(ds.columns).map(([c, r]) => `\`${c}\` (${r})`).join(", ");
    return md([`**${word}** (dataset${ds.point_in_time ? ", point-in-time" : ", NOT point-in-time"})`, ds.doc,
      `Columns: ${cols}.`]);
  }
  const u = LANG.universes[word];
  if (u) {
    return md([`**${word}** (universe${u.point_in_time ? ", point-in-time" : ", today's members only"})`, u.doc]);
  }
  if (KEYWORDS[word]) return md([`**${word}**`, KEYWORDS[word]]);
  const d = definitions(text)[word];
  if (d) {
    const st = statements(text).find((s) => s.start <= offsetOf(text, d.selection.start) &&
      offsetOf(text, d.selection.start) < s.end);
    return md(["```nick\n" + oneLine(st ? st.body : d.name) + "\n```", d.detail]);
  }
  return null;
}

function offsetOf(text, pos) {
  return lineStarts(text)[pos.line] + pos.character;
}

function diagnostics(jsonText) {
  const res = JSON.parse(jsonText);
  const out = [];
  for (const file of res) {
    for (const d of file.diagnostics) {
      const line = Math.max(0, d.line - 1);
      const col = Math.max(0, d.col - 1);
      const endLine = d.end_line > 0 ? d.end_line - 1 : line;
      const endCol = d.end_col > 0 ? d.end_col - 1 : col + 1;
      const extra = [...d.notes.map((n) => `note: ${n}`), d.help ? `help: ${d.help}` : null].filter(Boolean);
      out.push({
        severity: d.severity,
        code: d.code,
        message: [d.message, ...extra].join("\n"),
        range: { start: { line, character: col }, end: { line: endLine, character: Math.max(endCol, col + 1) } },
      });
    }
  }
  return out;
}

function completions(text) {
  const items = [];
  for (const [name, f] of Object.entries(LANG.functions)) {
    if (f.leaky) continue;
    const args = f.args.map((a, i) => `\${${i + 1}:${a}}`).join(", ");
    items.push({ label: name, kind: "function", detail: f.signature, doc: f.doc, insert: `${name}(${args})` });
  }
  for (const [name, f] of Object.entries(LANG.fields)) {
    if (!f.leaky) items.push({ label: name, kind: "field", detail: `known at ${f.known}`, doc: f.doc, insert: name });
  }
  for (const [name, d] of Object.entries(definitions(text))) {
    if (d.kind === "class") continue;
    const what = d.kind === "enum" ? "universe in this file" : "defined in this file";
    items.push({ label: name, kind: "variable", detail: what, doc: "", insert: name });
  }
  for (const name of Object.keys(LANG.universes)) {
    items.push({ label: name, kind: "field", detail: "catalog universe", doc: LANG.universes[name].doc, insert: name });
  }
  for (const k of [...LANG.statements, "on", "when", "execute_at", "price", "next_open", "next_close"]) {
    items.push({ label: k, kind: "keyword", detail: "", doc: KEYWORDS[k] || EVENTS[k] || "", insert: k });
  }
  return items;
}

module.exports = { statements, symbols, allSymbols, definitions, hover, diagnostics, completions, blank };
