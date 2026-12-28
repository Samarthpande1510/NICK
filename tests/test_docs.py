import importlib.util
import json
import re
from pathlib import Path

import pytest

from nick.builtins import BUILTINS
from nick.checker import check_program
from nick.diagnostics import Code
from nick.parser import ParseError, parse

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "website"
PAGES = sorted((SITE / "src/content/docs").rglob("*.md*"))
BLOCK = re.compile(r"```nick([^\n]*)\n(.*?)```", re.DOTALL)
WITH_OUTPUT = re.compile(
    r'```nick[^\n]*title="([^"]+)"[^\n]*\n((?:(?!```).)*)```(?:(?!```).)*```text output\n(.*?)\n```',
    re.DOTALL,
)


def blocks():
    for page in PAGES:
        for i, m in enumerate(BLOCK.finditer(page.read_text(encoding="utf-8")), 1):
            if " skip" not in m[1]:
                yield pytest.param(m[1], m[2], id=f"{page.parent.name}/{page.stem}-{i}")


def whole_file(code: str) -> str:
    """Adds what a short example leaves out."""
    if not re.search(r"^universe ", code, re.MULTILINE):
        if not re.search(r"^\s*entry ", code, re.MULTILINE):
            code += "entry long when close > 1 execute_at price(next_open)\n"
        if "allocate " not in code:
            code += "allocate 10 stocks equally best by volume[1]\n"
        if "assume {" not in code:
            code += "assume {\n}\n"
        for line in ("cost 0.1%", "cash earns 6%"):
            word = line.rsplit(" ", 1)[0]
            if not re.search(rf"\b{word} (?!impact)", code):
                code = code.replace("assume {", "assume { " + line, 1)
        code = "strategy s on nifty {\n" + code + "}\n"
        return "universe nifty { NIFTY50_PIT }\n" + code
    if "strategy " not in code:
        rule = "entry long when close > 1 execute_at price(next_open)\n"
        rest = "allocate 10 stocks equally best by volume assume { cost 0.1% cash earns 6% }"
        name = re.findall(r"^universe (\w+)", code, re.MULTILINE)[0]
        code += f"strategy s on {name} {{\n" + rule + rest + "}\n"
    return code


@pytest.mark.parametrize("meta, code", list(blocks()))
def test_example_does_what_the_page_says(meta, code):
    try:
        found = check_program(parse(whole_file(code))).all_diagnostics
    except ParseError as e:
        found = [e.diagnostic]
    expect = re.search(r'expect="(\w+)"', meta)
    if expect:
        assert Code[expect[1]] in {d.code for d in found}
    else:
        assert not [d.render(code) for d in found if d.code.name.startswith("E")]


def test_printed_errors_are_the_real_ones():
    n = 0
    for page in PAGES:
        for title, code, shown in WITH_OUTPUT.findall(page.read_text(encoding="utf-8")):
            try:
                real = check_program(parse(code)).render(code, title)
            except ParseError as e:
                real = e.diagnostic.render(code, title)
            assert shown.strip() == real.strip(), page.name
            n += 1
    assert n >= 19


def test_every_function_error_and_statement_has_a_place():
    text = {p.parent.name: "" for p in PAGES}
    for p in PAGES:
        text[p.parent.name] += p.read_text(encoding="utf-8")
    for name in BUILTINS:
        assert f"`{name}(" in text["functions"] or f"`{name}`" in text["functions"], name
    for code in Code:
        assert f"| [{code.name}](" in text["errors"], code.name
    words = json.loads((ROOT / "editors/vscode/data/language.json").read_text())
    for word in words["statements"]:
        assert word in text["language"], word


def test_numbers_come_from_nick():
    spec = importlib.util.spec_from_file_location("site_generate", SITE / "generate.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    for path, text in gen.outputs().items():
        assert path.read_text(encoding="utf-8") == text, "run python website/generate.py"


def test_every_link_goes_somewhere():
    slugs = {str(p.relative_to(SITE / "src/content/docs").with_suffix("")) for p in PAGES}
    for page in PAGES:
        here = page.relative_to(SITE / "src/content/docs").with_suffix("")
        base = "" if here.stem == "index" else str(here)
        for link in re.findall(r"\]\((\.[^)#]*)", page.read_text(encoding="utf-8")):
            parts = [x for x in base.split("/") if x]
            for step in link.strip("/").split("/"):
                if step == "..":
                    parts.pop()
                elif step != ".":
                    parts.append(step)
            assert "/".join(parts) in slugs, f"{page.name}: {link}"
