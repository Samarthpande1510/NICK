"use strict";

const vscode = require("vscode");
const cp = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");
const lib = require("./lib");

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
    const local = path.join(folder.uri.fsPath, ".venv", "bin", "nk");
    if (fs.existsSync(local)) return local;
  }
  return "nk";
}

function activate(context) {
  const sel = { language: "nick" };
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

  function check(doc) {
    if (doc.languageId !== "nick") return;
    const tmp = path.join(os.tmpdir(), `nick-${process.pid}-${path.basename(doc.uri.fsPath)}`);
    fs.writeFileSync(tmp, doc.getText());
    cp.execFile(nkCommand(doc), ["check", "--format", "json", tmp], (err, out) => {
      fs.rm(tmp, () => {});
      if (err && !out) {
        if (!warned) {
          warned = true;
          vscode.window.showWarningMessage(
            "NICK: could not run `nk`. Set `nick.command` or create .venv with `uv sync --python 3.12`.",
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
    if (!vscode.workspace.getConfiguration("nick").get("checkOnType")) return;
    clearTimeout(timers.get(doc.uri.toString()));
    timers.set(doc.uri.toString(), setTimeout(() => check(doc), 400));
  }

  context.subscriptions.push(
    vscode.workspace.onDidOpenTextDocument(check),
    vscode.workspace.onDidSaveTextDocument(check),
    vscode.workspace.onDidChangeTextDocument((e) => later(e.document)),
    vscode.workspace.onDidCloseTextDocument((doc) => problems.delete(doc.uri)),
  );
  vscode.workspace.textDocuments.forEach(check);
}

function deactivate() {}

module.exports = { activate, deactivate };
