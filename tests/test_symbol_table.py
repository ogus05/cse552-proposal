from pathlib import Path

from earlyws.symbols import build_symbol_table


def write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def test_direct_function_definition(tmp_path):
    app = tmp_path / "app.py"
    write(app, "def handler(req):\n    return req\n")
    symbols = build_symbol_table(app)
    assert "app.handler" in symbols.functions


def test_import_aliases(tmp_path):
    app = tmp_path / "app.py"
    write(app, "import json as js\nfrom PIL import Image as Img\n")
    symbols = build_symbol_table(app)
    mod = symbols.modules["app"]
    assert mod.imports["js"] == "module:json"
    assert mod.imports["Img"] == "module:PIL.Image"


def test_local_module_import_resolution(tmp_path):
    write(tmp_path / "utils.py", "def preprocess(x):\n    return x\n")
    write(tmp_path / "app.py", "from utils import preprocess as pp\n")
    symbols = build_symbol_table(tmp_path)
    assert symbols.modules["app"].imports["pp"] == "func:utils.preprocess"
