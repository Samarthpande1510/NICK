import importlib.util
from pathlib import Path

GEN = Path(__file__).resolve().parent.parent / "editors" / "vscode" / "generate.py"


def test_vscode_files_match_the_language():
    spec = importlib.util.spec_from_file_location("generate", GEN)
    assert spec and spec.loader
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    for path, text in gen.outputs().items():
        assert path.read_text(encoding="utf-8") == text, (
            f"{path.name} is out of date: run python editors/vscode/generate.py"
        )
