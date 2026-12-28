"use strict";

const vscode = require("vscode");
const cp = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");
const lib = require("./lib");
const { Client } = require("./client");

const KINDS = {
  class: vscode.SymbolKind.Class,
  enum: vscode.SymbolKind.Enum,
  constant: vscode.SymbolKind.Constant,
  field: vscode.SymbolKind.Field,
  function: vscode.SymbolKind.Function,
  event: vscode.SymbolKind.Event,
  property: vscode.SymbolKind.Property,
};

const COMPLETION_KINDS = {
  function: vscode.CompletionItemKind.Function,
  field: vscode.CompletionItemKind.Field,
  variable: vscode.CompletionItemKind.Variable,
  keyword: vscode.CompletionItemKind.Keyword,
};

const range = (r) => new vscode.Range(r.start.line, r.start.character, r.end.line, r.end.character);

function nkCommand(doc) {
  const configured = vscode.workspace.getConfiguration("nick").get("command");
  if (configured) return configured;
  const folder = vscode.workspace.getWorkspaceFolder(doc.uri);
  if (folder) {
    for (const nk of [["bin", "nk"], ["Scripts", "nk.exe"]]) {
      const local = path.join(folder.uri.fsPath, ".venv", ...nk);
      if (fs.existsSync(local)) return local;
    }
  }
  return "nk";
}

let client = null;

function activate(context) {
  const sel = { language: "nick" };
  const setting = (name) => vscode.workspace.getConfiguration("nick").get(name);
  const hintsChanged = new vscode.EventEmitter();
  const sent = new Map(); // the version of each file that nk has seen
  let starting = null;
  const problems = vscode.languages.createDiagnosticCollection("nick");
  const output = vscode.window.createOutputChannel("NICK");
  const timers = new Map();
  let warned = false;

  context.subscriptions.push(
    problems,
    output,
    vscode.languages.registerDocumentSymbolProvider(sel, {
      provideDocumentSymbols(doc) {
        const make = (s) => {
          const d = new vscode.DocumentSymbol(s.name, s.detail, KINDS[s.kind], range(s.range), range(s.selection));
          d.children = (s.children || []).map(make);
          return d;
        };
        return lib.symbols(doc.getText()).map(make);
      },
    }),
    vscode.languages.registerHoverProvider(sel, {
      provideHover(doc, pos) {
        const wr = doc.getWordRangeAtPosition(pos);
        if (!wr) return null;
        const before = doc.lineAt(pos.line).text.slice(0, wr.start.character);
        const after = doc.lineAt(pos.line).text.slice(wr.end.character);
        const text = lib.hover(doc.getText(wr), doc.getText(), before, after);
        return text ? new vscode.Hover(new vscode.MarkdownString(text), wr) : null;
      },
    }),
    vscode.languages.registerDefinitionProvider(sel, {
      provideDefinition(doc, pos) {
        const wr = doc.getWordRangeAtPosition(pos);
        const d = wr && lib.definitions(doc.getText())[doc.getText(wr)];
        return d ? new vscode.Location(doc.uri, range(d.selection)) : null;
      },
    }),
    vscode.languages.registerCompletionItemProvider(sel, {
      provideCompletionItems(doc) {
        return lib.completions(doc.getText()).map((c) => {
          const item = new vscode.CompletionItem(c.label, COMPLETION_KINDS[c.kind]);
          item.detail = c.detail;
          item.documentation = new vscode.MarkdownString(c.doc);
          item.insertText = c.kind === "function" ? new vscode.SnippetString(c.insert) : c.insert;
          return item;
        });
      },
    }),
    vscode.commands.registerCommand("nick.explain", () => {
      const ed = vscode.window.activeTextEditor;
      if (!ed || ed.document.languageId !== "nick") return;
      cp.execFile(nkCommand(ed.document), ["explain", ed.document.uri.fsPath], (err, out, errOut) => {
        output.clear();
        output.append(out + errOut);
        output.show(true);
      });
    }),
  );

  const isNick = (doc) => doc.languageId === "nick";
  const about = (doc) => ({ textDocument: { uri: doc.uri.toString() } });

  function toDiagnostic(d) {
    const kind = vscode.DiagnosticSeverity;
    const diag = new vscode.Diagnostic(range(d.range), d.message, d.severity === 1 ? kind.Error : kind.Warning);
    diag.code = { value: d.code, target: vscode.Uri.parse(d.codeDescription.href) };
    diag.source = "nk";
    return diag;
  }

  // Resolves to true once `nk lsp` runs, or to false if this nk doesn't have it.
  function server(doc) {
    if (starting) return starting;
    let ready = false;
    const c = new Client(nkCommand(doc), ["lsp"], {
      onNotification(method, params) {
        if (method !== "textDocument/publishDiagnostics") return;
        problems.set(vscode.Uri.parse(params.uri), params.diagnostics.map(toDiagnostic));
        hintsChanged.fire();
      },
      onExit() {
        client = null;
        // started again at the next change, but only if it ever worked
        if (ready) starting = null;
      },
    });
    starting = c.request("initialize", { processId: process.pid, rootUri: null, capabilities: {} }).then(
      () => {
        ready = true;
        client = c;
        c.notify("initialized", {});
        vscode.workspace.textDocuments.filter(isNick).forEach(open);
        return true;
      },
      () => false,
    );
    return starting;
  }

  function open(doc) {
    sent.set(doc.uri.toString(), doc.version);
    client.notify("textDocument/didOpen", {
      textDocument: { uri: doc.uri.toString(), languageId: "nick", version: doc.version, text: doc.getText() },
    });
  }

  function changed(doc) {
    if (sent.get(doc.uri.toString()) === doc.version) return;
    sent.set(doc.uri.toString(), doc.version);
    client.notify("textDocument/didChange", {
      textDocument: { uri: doc.uri.toString(), version: doc.version },
      contentChanges: [{ text: doc.getText() }],
    });
  }

  async function ask(doc, method, params) {
    if (!client) return null;
    changed(doc);
    return client.request(method, { ...about(doc), ...params }).catch(() => null);
  }

  // vscode.Range turns into an array in JSON, so spell it out
  const plain = (r) => ({
    start: { line: r.start.line, character: r.start.character },
    end: { line: r.end.line, character: r.end.character },
  });
  const toEdits = (edits) => edits.map((e) => new vscode.TextEdit(range(e.range), e.newText));

  context.subscriptions.push(
    hintsChanged,
    vscode.workspace.onDidChangeConfiguration((e) => {
      if (e.affectsConfiguration("nick")) hintsChanged.fire();
    }),
    vscode.languages.registerDocumentFormattingEditProvider(sel, {
      async provideDocumentFormattingEdits(doc) {
        return toEdits((await ask(doc, "textDocument/formatting", {})) || []);
      },
    }),
    vscode.languages.registerCodeActionsProvider(sel, {
      async provideCodeActions(doc, where, ctx) {
        const found = (await ask(doc, "textDocument/codeAction", { range: plain(where) })) || [];
        return found.map((a) => {
          const action = new vscode.CodeAction(a.title, vscode.CodeActionKind.QuickFix);
          action.edit = new vscode.WorkspaceEdit();
          action.edit.set(doc.uri, toEdits(a.edit.changes[doc.uri.toString()]));
          action.isPreferred = a.isPreferred;
          const { start } = a.diagnostics[0].range;
          action.diagnostics = ctx.diagnostics.filter(
            (d) => d.range.start.line === start.line && d.range.start.character === start.character,
          );
          return action;
        });
      },
    }, { providedCodeActionKinds: [vscode.CodeActionKind.QuickFix] }),
    vscode.languages.registerInlayHintsProvider(sel, {
      onDidChangeInlayHints: hintsChanged.event,
      async provideInlayHints(doc, where) {
        if (!client || !setting("timingHints")) return [];
        const found = await client.request("textDocument/inlayHint", { ...about(doc), range: plain(where) }).catch(() => []);
        return found.map((h) => {
          const hint = new vscode.InlayHint(new vscode.Position(h.position.line, h.position.character), h.label);
          hint.paddingLeft = h.paddingLeft;
          hint.tooltip = new vscode.MarkdownString(h.tooltip.value);
          return hint;
        });
      },
    }),
  );

  async function check(doc) {
    if (!isNick(doc)) return;
    if (client) changed(doc);
    else if (!(await server(doc))) checkOnce(doc);
  }

  // For an nk without `nk lsp`: run `nk check` on a copy of the file.
  function checkOnce(doc) {
    const tmp = path.join(os.tmpdir(), `nick-${process.pid}-${path.basename(doc.uri.fsPath)}`);
    fs.writeFileSync(tmp, doc.getText());
    cp.execFile(nkCommand(doc), ["check", "--format", "json", tmp], (err, out) => {
      fs.rm(tmp, () => {});
      if (err && !out) {
        if (!warned) {
          warned = true;
          vscode.window.showWarningMessage(
            "NICK: could not run `nk`. Install it with `pip install nick`, or set `nick.command`.",
          );
        }
        return;
      }
      problems.set(
        doc.uri,
        lib.diagnostics(out).map((d) => {
          const diag = new vscode.Diagnostic(
            range(d.range),
            d.message,
            d.severity === "error" ? vscode.DiagnosticSeverity.Error : vscode.DiagnosticSeverity.Warning,
          );
          diag.code = d.code;
          diag.source = "nk";
          return diag;
        }),
      );
    });
  }

  function later(doc) {
    if (!isNick(doc) || !setting("checkOnType")) return;
    clearTimeout(timers.get(doc.uri.toString()));
    timers.set(doc.uri.toString(), setTimeout(() => check(doc), client ? 100 : 400));
  }

  context.subscriptions.push(
    vscode.workspace.onDidOpenTextDocument((doc) => (client && isNick(doc) ? open(doc) : check(doc))),
    vscode.workspace.onDidSaveTextDocument(check),
    vscode.workspace.onDidChangeTextDocument((e) => later(e.document)),
    vscode.workspace.onDidCloseTextDocument((doc) => {
      if (client && isNick(doc)) client.notify("textDocument/didClose", about(doc));
      problems.delete(doc.uri);
    }),
  );
  vscode.workspace.textDocuments.forEach(check);
}

function deactivate() {
  return client ? client.stop() : undefined;
}

module.exports = { activate, deactivate };
