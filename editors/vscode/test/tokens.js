"use strict";

const fs = require("fs");
const path = require("path");
const oniguruma = require("vscode-oniguruma");
const textmate = require("vscode-textmate");

const wasm = fs.readFileSync(require.resolve("vscode-oniguruma/release/onig.wasm")).buffer;
const onig = oniguruma.loadWASM(wasm).then(() => ({
  createOnigScanner: (s) => new oniguruma.OnigScanner(s),
  createOnigString: (s) => new oniguruma.OnigString(s),
}));

const registry = new textmate.Registry({
  onigLib: onig,
  loadGrammar: async () =>
    textmate.parseRawGrammar(
      fs.readFileSync(path.join(__dirname, "..", "syntaxes", "nick.tmLanguage.json"), "utf8"),
      "nick.tmLanguage.json",
    ),
});

async function tokenize(text) {
  const grammar = await registry.loadGrammar("source.nick");
  let stack = textmate.INITIAL;
  const out = [];
  text.split("\n").forEach((line, i) => {
    const r = grammar.tokenizeLine(line, stack);
    for (const t of r.tokens) {
      out.push({ line: i, text: line.slice(t.startIndex, t.endIndex), scopes: t.scopes.slice(1) });
    }
    stack = r.ruleStack;
  });
  return out;
}

module.exports = { tokenize };
