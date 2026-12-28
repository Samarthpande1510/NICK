"use strict";

const test = require("node:test");
const assert = require("node:assert");
const fs = require("fs");
const path = require("path");
const { Client } = require("../src/client");

const nk = path.join(__dirname, "../../../.venv/bin/nk");

test("talks to nk lsp", { skip: !fs.existsSync(nk) && "run `uv sync` first" }, async () => {
  let published;
  const first = new Promise((resolve) => (published = resolve));
  const exited = {};
  exited.promise = new Promise((resolve) => (exited.resolve = resolve));
  const c = new Client(nk, ["lsp"], { onNotification: (_, params) => published(params), onExit: exited.resolve });
  const { capabilities } = await c.request("initialize", {});
  assert.ok(capabilities.documentFormattingProvider);
  const textDocument = { uri: "file:///é.nick", version: 1, text: "strategy a on é {" };
  c.notify("textDocument/didOpen", { textDocument });
  const { uri, diagnostics } = await first;
  assert.strictEqual(uri, textDocument.uri);
  assert.strictEqual(diagnostics[0].code, "NICK-E106");
  await assert.rejects(c.request("nonsense", {}));
  await c.stop();
  await exited.promise;
});

test("a missing nk is an error, not a crash", async () => {
  const c = new Client("/no/such/nk", ["lsp"], { onNotification() {}, onExit() {} });
  await assert.rejects(c.request("initialize", {}));
});

test("typing { adds }", () => {
  const conf = require("../language-configuration.json");
  assert.ok(conf.autoClosingPairs.some((p) => p.open === "{" && p.close === "}"));
  const opens = new RegExp(conf.indentationRules.increaseIndentPattern);
  assert.ok(opens.test("strategy a on b {") && opens.test("assume { # costs"));
  assert.ok(!opens.test("universe a { NIFTY50 }") && !opens.test("# a {"));
});
