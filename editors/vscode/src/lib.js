"use strict";

const LANG = require("../data/language.json");

const STATEMENT_RE = new RegExp(`\\b(${LANG.statements.join("|")})\\b`, "g");
const NAME = "[A-Za-z_][A-Za-z0-9_]*";

const KEYWORDS = {
  strategy: "Names the strategy. Must be the first statement.",
  universe: "Which stocks the strategy trades. Use a point-in-time universe such as NIFTY50_PIT.",
  params: "Named constants: `params fast = 20, slow: int = 50`.",
  allow: "Accept a known data problem openly; it is reported with the results. One of: " +
    LANG.allow.join(", ") + ".",
  data: "Outside data: `data eps = fundamentals.eps known_at(report_date + 1)`.",
  signal: "A named series. May use its own past (`s[1]`), never its present or future.",
  entry: "Open a position: `entry long|short when <condition> execute at <event>`.",
  exit: "Close a position: `exit when <condition> execute at <event>`.",
  size: "Position sizing: `equal_weight(max_positions = n)` or `inverse_vol(vol, max_positions = n)`.",
  cost: "Cost per trade: `cost 0.1%` or `cost 10 bps`.",
  when: "Starts the condition of a rule.",
  execute: "`execute at <event>`: when the rule trades. The condition may use only values known strictly before it.",
  at: "`execute at <event>`: when the rule trades.",
  long: "Buy, expecting the price to rise.",
  short: "Sell short, expecting the price to fall.",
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
  const hits = [...clean.matchAll(STATEMENT_RE)];
  return hits.map((m, i) => {
    const start = m.index;
    let end = i + 1 < hits.length ? hits[i + 1].index : clean.length;
    while (end > start && /\s/.test(clean[end - 1])) end--;
    return { keyword: m[1], start, end, body: clean.slice(start, end) };
  });
}

function oneLine(s) {
  return s.replace(/\s+/g, " ").trim();
}

function symbols(text) {
  const starts = lineStarts(text);
  const range = (a, b) => ({ start: position(starts, a), end: position(starts, b) });
  const out = [];
  for (const st of statements(text)) {
    const b = st.body;
    const sym = (name, kind, detail, a, z) => ({
      name,
      kind,
      detail,
      range: range(st.start, st.end),
      selection: range(st.start + a, st.start + z),
    });
    let m;
    switch (st.keyword) {
      case "strategy":
        if ((m = b.match(new RegExp(`^strategy\\s+(${NAME})`)))) {
          out.push(sym(m[1], "module", "strategy", m[0].length - m[1].length, m[0].length));
        }
        break;
      case "universe":
        if ((m = b.match(new RegExp(`^universe\\s+(${NAME})`)))) {
          out.push(sym(m[1], "enum", "universe", m[0].length - m[1].length, m[0].length));
        }
        break;
      case "params": {
        const re = new RegExp(`(${NAME})\\s*(?::\\s*(int|float|bool)\\s*)?=(?!=)\\s*([^,]*)`, "g");
        for (const p of b.slice(6).matchAll(re)) {
          const a = 6 + p.index;
          out.push(sym(p[1], "constant", `param = ${oneLine(p[3])}`, a, a + p[1].length));
        }
        break;
      }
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
        const side = st.keyword === "entry" ? (b.match(/^entry\s+(long|short)/) || [])[1] : null;
        const ev = (b.match(/execute\s+at\s+(\w+)/) || [])[1] || "?";
        const cond = (b.match(/when\s+([\s\S]*?)\s+execute\b/) || [])[1] || "";
        const name = side ? `entry ${side} at ${ev}` : `exit at ${ev}`;
        out.push(sym(name, "event", oneLine(cond), 0, st.keyword.length));
        break;
      }
      case "size":
      case "cost":
      case "allow":
        out.push(sym(oneLine(b), "property", "", 0, st.keyword.length));
        break;
    }
  }
  return out;
}

function definitions(text) {
  const defs = {};
  for (const s of symbols(text)) {
    if (["constant", "field", "function"].includes(s.kind)) defs[s.name] = s;
  }
  return defs;
}

function md(lines) {
  return lines.filter((l) => l !== null && l !== undefined && l !== "").join("\n\n");
}

function hover(word, text, before = "") {
  if (word.startsWith("@")) {
    const name = word.slice(1);
    const when = LANG.annotations[name];
    if (!when) return null;
    return md([
      `**@${name}**: you claim this signal is known at **${when}**.`,
      "NICK checks the claim (error E005 if it is too early). `@close[1]` means one bar earlier.",
    ]);
  }
  if (/execute\s+at\s*$/.test(before) && EVENTS[word]) {
    return md([`**execute at ${word}**: trades at ${EVENTS[word]}`,
      "The condition may use only values known strictly before this moment."]);
  }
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
  for (const name of Object.keys(definitions(text))) {
    items.push({ label: name, kind: "variable", detail: "defined in this file", doc: "", insert: name });
  }
  for (const k of [...LANG.statements, "when", "execute at", "next_open", "next_close"]) {
    items.push({ label: k, kind: "keyword", detail: "", doc: KEYWORDS[k] || EVENTS[k] || "", insert: k });
  }
  return items;
}

module.exports = { statements, symbols, definitions, hover, diagnostics, completions, blank };
