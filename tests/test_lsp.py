import json
import subprocess
import sys

import pytest

from nick.lsp import Server

URI = "file:///a.nick"
SOURCE = """\
universe nifty { NIFTY50_PIT }

strategy cross on nifty {
    # 😀 é
    signal fast = sma(close, 20)
    signal old = fast[2]
    entry long when "😀" == "x" or fast > old execute_at price(close)
    allocate 10 stocks equally best by old
    assume { cost 0.1% cash earns 6% }
}
"""


class Editor:
    def __init__(self, source):
        self.sent = []
        self.server = Server(self.sent.append)
        self.ask("initialize")
        doc = {"uri": URI, "version": 1, "text": source}
        self.server.handle({"method": "textDocument/didOpen", "params": {"textDocument": doc}})

    def ask(self, method, **params):
        params["textDocument"] = {"uri": URI}
        self.server.handle({"id": 1, "method": method, "params": params})
        reply = self.sent.pop()
        assert "error" not in reply, reply
        return reply["result"]

    @property
    def problems(self):
        last = [m for m in self.sent if m["method"].endswith("publishDiagnostics")][-1]
        return last["params"]["diagnostics"]


GOOD = SOURCE.replace('"😀" == "x" or ', "")
ALL = {"start": {"line": 0, "character": 0}, "end": {"line": 99, "character": 0}}


def test_errors_and_quick_fix():
    e = Editor(GOOD)
    (p,) = e.problems
    assert p["code"] == "NICK-E001" and p["codeDescription"]["href"].endswith("/errors/e001/")
    line = GOOD.split("\n")[6]
    where = p["range"]
    assert line[where["start"]["character"] : where["end"]["character"]] == "fast > old"
    (a,) = e.ask("textDocument/codeAction", range=where)
    (edit,) = a["edit"]["changes"][URI]
    assert edit["newText"] == "next_open"
    change = {
        "textDocument": {"uri": URI, "version": 2},
        "contentChanges": [{"text": GOOD.replace("price(close)", "price(next_open)")}],
    }
    e.server.handle({"method": "textDocument/didChange", "params": change})
    assert e.problems == []


def test_columns_are_counted_like_the_protocol_does():
    e = Editor(SOURCE)
    line = SOURCE.split("\n")[6].encode("utf-16-le")
    marked = [
        line[p["range"]["start"]["character"] * 2 : p["range"]["end"]["character"] * 2]
        for p in e.problems
        if p["range"]["start"]["line"] == 6
    ]
    assert '"😀"' in [m.decode("utf-16-le") for m in marked]


def test_timing_hints():
    e = Editor(GOOD)
    hints = {
        (h["position"]["line"], h["label"]) for h in e.ask("textDocument/inlayHint", range=ALL)
    }
    assert hints == {
        (4, "@close"),
        (5, "@close[2]"),
        (6, "✗ known close of t, trades close of t"),
    }


def test_hints_stay_while_another_line_is_broken():
    e = Editor(GOOD.replace("signal old = fast[2]", "signal old = fast["))
    assert e.problems
    assert "@close" in [h["label"] for h in e.ask("textDocument/inlayHint", range=ALL)]


def test_hover_definition_symbols_and_completion():
    e = Editor(GOOD)
    here = {"line": 6, "character": 21}
    assert (
        "Known at **close of t**" in e.ask("textDocument/hover", position=here)["contents"]["value"]
    )
    assert e.ask("textDocument/definition", position=here)["range"]["start"] == {
        "line": 4,
        "character": 11,
    }
    assert e.ask("textDocument/hover", position={"line": 3, "character": 7}) is None
    top = e.ask("textDocument/documentSymbol")
    assert [(s["name"], [c["name"] for c in s["children"]]) for s in top] == [
        ("nifty", []),
        ("cross", ["fast", "old"]),
    ]
    items = {c["label"]: c for c in e.ask("textDocument/completion", position=here)}
    assert items["assume"]["insertText"].endswith("}")
    assert "fast" in items and "sma" in items and "zscore" not in items


def test_formatting():
    e = Editor(GOOD.replace("signal old = ", "signal   old="))
    (edit,) = e.ask("textDocument/formatting")
    assert "signal old  = fast[2]" in edit["newText"]
    assert Editor("strategy a on").ask("textDocument/formatting") == []


@pytest.mark.parametrize("text", ["", "\n", "strategy", "}", "strategy a on b {\r\n}\r\n"])
def test_unfinished_files(text):
    e = Editor(text)
    for m in ("documentSymbol", "formatting"):
        e.ask(f"textDocument/{m}")
    e.ask("textDocument/inlayHint", range=ALL)
    for m in ("hover", "completion", "definition"):
        e.ask(f"textDocument/{m}", position={"line": 0, "character": 0})


def test_over_a_pipe():
    def frame(msg):
        body = json.dumps(msg).encode()
        return b"Content-Length: %d\r\n\r\n" % len(body) + body

    sent = [
        {"id": 1, "method": "initialize", "params": {}},
        {"id": 2, "method": "nonsense"},
        {"id": 3, "method": "shutdown"},
        {"method": "exit"},
    ]
    cmd = [sys.executable, "-m", "nick.cli", "lsp"]
    done = subprocess.run(
        cmd, check=False, input=b"".join(map(frame, sent)), capture_output=True, timeout=60
    )
    assert done.returncode == 0
    assert b'"inlayHintProvider": true' in done.stdout and b"-32601" in done.stdout
