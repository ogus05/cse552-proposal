from __future__ import annotations

import ast
from pathlib import Path


EXCLUDED_DIRS = {".venv", "venv", "__pycache__", ".git", "site-packages"}


class SourceSyntaxError(SyntaxError):
    pass


def load_python_file(path: Path) -> ast.Module:
    path = Path(path)
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as exc:
        msg = f"{path}:{exc.lineno}: syntax error: {exc.msg}"
        raise SourceSyntaxError(msg) from exc
    tree.filename = str(path)  # type: ignore[attr-defined]
    return tree


def discover_python_files(source: Path) -> list[Path]:
    source = Path(source)
    if source.is_file():
        if source.suffix != ".py":
            raise ValueError(f"source file is not Python: {source}")
        return [source]
    if not source.is_dir():
        raise FileNotFoundError(str(source))

    files: list[Path] = []
    for path in source.rglob("*.py"):
        if any(part in EXCLUDED_DIRS for part in path.parts):
            continue
        files.append(path)
    return sorted(files)
