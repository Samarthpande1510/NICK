"""`nk lsp`: a language server, so that any editor can show NICK's errors while you type.

It talks JSON-RPC over stdin and stdout, as the Language Server Protocol says.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from typing import Any, BinaryIO

from nick import __version__, editor
from nick import ast as A
from nick.diagnostics import Diagnostic, Severity, docs_url
from nick.format import FormatError, format_source
from nick.parser import ParseError

Json = dict[str, Any]

_COMPLETION_KIND = {"function": 3, "field": 5, "name": 6, "keyword": 14, "block": 15}
_SYMBOL_KIND = {"universe": 10, "strategy": 5, "constant": 14, "data": 8, "signal": 12}


class _Positions:
    """NICK counts characters from 1. The protocol counts UTF-16 units from 0."""

    def __init__(self, source: str) -> None:
        self.lines = source.split("\n")

    def out(self, line: int, col: int) -> Json:
        n = min(max(line, 1), len(self.lines))
        before = self.lines[n - 1][: max(col - 1, 0)]
        return {"line": n - 1, "character": len(before.encode("utf-16-le")) // 2}

    def range(self, s: A.Span) -> Json:
        if s.line < 1:
            s = A.Span(1, 1, 1, 2)
        return {"start": self.out(s.line, s.col), "end": self.out(s.end_line, s.end_col)}

    def into(self, pos: Json) -> tuple[int, int]:
        n = min(pos["line"], len(self.lines) - 1)
        units = self.lines[n].encode("utf-16-le")[: pos["character"] * 2]
        return n + 1, len(units.decode("utf-16-le", "ignore")) + 1


class Server:
    def __init__(self, send: Callable[[Json], None]) -> None:
        self.send = send
        self.docs: dict[str, editor.Document] = {}
        self.done = False
        self.exit_code = 1
        self.requests: dict[str, Callable[[Json], Any]] = {
            "initialize": self.initialize,
            "shutdown": self.shutdown,
            "textDocument/hover": self.hover,
            "textDocument/completion": self.completion,
            "textDocument/definition": self.definition,
            "textDocument/documentSymbol": self.document_symbol,
            "textDocument/formatting": self.formatting,
            "textDocument/codeAction": self.code_action,
            "textDocument/inlayHint": self.inlay_hint,
        }

    def handle(self, msg: Json) -> None:
        method, params = msg.get("method"), msg.get("params") or {}
        if method is None:
            return
        if "id" not in msg:
            try:
                self.notified(method, params)
            except Exception as e:  # noqa: BLE001
                print(f"nk lsp: {method}: {type(e).__name__}: {e}", file=sys.stderr)
            return
        reply: Json = {"jsonrpc": "2.0", "id": msg["id"]}
        fn = self.requests.get(method)
        if fn is None:
            reply["error"] = {"code": -32601, "message": f"no method {method}"}
        else:
            try:
                reply["result"] = fn(params)
            except Exception as e:  # noqa: BLE001
                reply["error"] = {"code": -32603, "message": f"{type(e).__name__}: {e}"}
        self.send(reply)

    def notified(self, method: str, params: Json) -> None:
        if method == "exit":
            self.done = True
        elif method == "textDocument/didOpen":
            d = params["textDocument"]
            self.changed(d["uri"], d["text"], d.get("version"))
        elif method == "textDocument/didChange":
            d = params["textDocument"]
            self.changed(d["uri"], params["contentChanges"][-1]["text"], d.get("version"))
        elif method == "textDocument/didClose":
            uri = params["textDocument"]["uri"]
            self.docs.pop(uri, None)
            self.publish(uri, None, [])

    def changed(self, uri: str, source: str, version: int | None) -> None:
        source = source.replace("\r\n", "\n")
        doc = editor.open_document(source)
        self.docs[uri] = doc
        at = _Positions(source)
        self.publish(uri, version, [self.diagnostic(d, at, uri) for d in doc.diagnostics])

    def publish(self, uri: str, version: int | None, items: list[Json]) -> None:
        params: Json = {"uri": uri, "diagnostics": items}
        if version is not None:
            params["version"] = version
        self.send({"jsonrpc": "2.0", "method": "textDocument/publishDiagnostics", "params": params})

    def diagnostic(self, d: Diagnostic, at: _Positions, uri: str) -> Json:
        extra = [f"note: {n}" for n in d.notes] + ([f"help: {d.help}"] if d.help else [])
        return {
            "range": at.range(d.span),
            "severity": 1 if d.severity is Severity.ERROR else 2,
            "code": f"NICK-{d.code.name}",
            "codeDescription": {"href": docs_url(d.code)},
            "source": "nk",
            "message": "\n".join([d.message, *extra]),
        }

    def initialize(self, params: Json) -> Json:
        return {
            "capabilities": {
                "textDocumentSync": 1,
                "hoverProvider": True,
                "completionProvider": {"triggerCharacters": ["("]},
                "definitionProvider": True,
                "documentSymbolProvider": True,
                "documentFormattingProvider": True,
                "codeActionProvider": {"codeActionKinds": ["quickfix"]},
                "inlayHintProvider": True,
            },
            "serverInfo": {"name": "nick", "version": __version__},
        }

    def shutdown(self, params: Json) -> None:
        self.exit_code = 0

    def _doc(self, params: Json) -> tuple[editor.Document, _Positions]:
        doc = self.docs.get(params["textDocument"]["uri"]) or editor.open_document("")
        return doc, _Positions(doc.source)

    def hover(self, params: Json) -> Json | None:
        doc, at = self._doc(params)
        found = editor.hover(doc, *at.into(params["position"]))
        if found is None:
            return None
        text, span = found
        return {"contents": {"kind": "markdown", "value": text}, "range": at.range(span)}

    def completion(self, params: Json) -> list[Json]:
        doc, at = self._doc(params)
        line, _ = at.into(params["position"])
        return [
            {
                "label": c.label,
                "kind": _COMPLETION_KIND[c.kind],
                "detail": c.detail,
                "documentation": {"kind": "markdown", "value": c.doc},
                "insertText": c.insert,
                "insertTextFormat": 2 if "$" in c.insert else 1,
            }
            for c in editor.completions(doc, line)
        ]

    def definition(self, params: Json) -> Json | None:
        doc, at = self._doc(params)
        span = editor.definition(doc, *at.into(params["position"]))
        return {"uri": params["textDocument"]["uri"], "range": at.range(span)} if span else None

    def document_symbol(self, params: Json) -> list[Json]:
        doc, at = self._doc(params)
        out: list[Json] = []
        for s in editor.symbols(doc):
            item: Json = {
                "name": s.name,
                "detail": s.detail,
                "kind": _SYMBOL_KIND[s.kind],
                "range": at.range(s.span),
                "selectionRange": at.range(s.name_span),
                "children": [],
            }
            if s.kind in ("universe", "strategy"):
                out.append(item)
            else:
                out[-1]["children"].append(item)
        return out

    def formatting(self, params: Json) -> list[Json]:
        doc, at = self._doc(params)
        try:
            new = format_source(doc.source)
        except (ParseError, FormatError):
            return []
        if new == doc.source:
            return []
        last = len(at.lines)
        whole = A.Span(1, 1, last, len(at.lines[-1]) + 1)
        return [{"range": at.range(whole), "newText": new}]

    def code_action(self, params: Json) -> list[Json]:
        doc, at = self._doc(params)
        uri = params["textDocument"]["uri"]
        first = params["range"]["start"]["line"] + 1
        last = params["range"]["end"]["line"] + 1
        return [
            {
                "title": d.fix.title[0].upper() + d.fix.title[1:],
                "kind": "quickfix",
                "isPreferred": True,
                "diagnostics": [self.diagnostic(d, at, uri)],
                "edit": {
                    "changes": {
                        uri: [{"range": at.range(e.span), "newText": e.new} for e in d.fix.edits]
                    }
                },
            }
            for d in doc.diagnostics
            if d.fix is not None and d.span.line <= last and d.span.end_line >= first
        ]

    def inlay_hint(self, params: Json) -> list[Json]:
        doc, at = self._doc(params)
        first = params["range"]["start"]["line"] + 1
        last = params["range"]["end"]["line"] + 1
        return [
            {
                "position": at.out(h.line, h.col),
                "label": h.text,
                "tooltip": {"kind": "markdown", "value": h.tooltip},
                "paddingLeft": True,
            }
            for h in editor.hints(doc)
            if first <= h.line <= last
        ]


def read_message(stream: BinaryIO) -> Json | None:
    length = 0
    while True:
        line = stream.readline()
        if not line:
            return None
        line = line.strip()
        if not line:
            break
        name, _, value = line.partition(b":")
        if name.lower() == b"content-length":
            length = int(value)
    msg: Json = json.loads(stream.read(length))
    return msg


def write_message(stream: BinaryIO, msg: Json) -> None:
    body = json.dumps(msg).encode()
    stream.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
    stream.flush()


def serve(stdin: BinaryIO | None = None, stdout: BinaryIO | None = None) -> int:
    source, sink = stdin or sys.stdin.buffer, stdout or sys.stdout.buffer
    server = Server(lambda msg: write_message(sink, msg))
    while not server.done:
        msg = read_message(source)
        if msg is None:
            break
        server.handle(msg)
    return server.exit_code
