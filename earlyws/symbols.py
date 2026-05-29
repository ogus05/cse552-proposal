from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path

from .ast_loader import discover_python_files, load_python_file


@dataclass
class FunctionInfo:
    name: str
    module: str
    filename: str
    node: ast.FunctionDef | ast.AsyncFunctionDef
    params: list[str]
    lineno: int


@dataclass
class ModuleInfo:
    name: str
    filename: str
    ast_node: ast.Module
    functions: dict[str, FunctionInfo] = field(default_factory=dict)
    imports: dict[str, str] = field(default_factory=dict)


@dataclass
class SymbolTable:
    root: Path
    modules: dict[str, ModuleInfo]
    functions: dict[str, FunctionInfo]

    def function(self, name: str) -> FunctionInfo | None:
        return self.functions.get(name)

    def module_for_function(self, function: str) -> ModuleInfo | None:
        info = self.functions.get(function)
        if not info:
            return None
        return self.modules.get(info.module)

    def has_function(self, name: str) -> bool:
        return name in self.functions


def module_name_for_path(path: Path, source: Path) -> str:
    path = Path(path)
    source = Path(source)
    if source.is_file():
        return path.stem
    rel = path.relative_to(source)
    parts = list(rel.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1] or ["__init__"]
    return ".".join(parts)


def build_symbol_table(source: Path) -> SymbolTable:
    source = Path(source)
    files = discover_python_files(source)
    root = source if source.is_dir() else source.parent
    modules: dict[str, ModuleInfo] = {}
    functions: dict[str, FunctionInfo] = {}

    for file_path in files:
        tree = load_python_file(file_path)
        module_name = module_name_for_path(file_path, source)
        mod = ModuleInfo(module_name, str(file_path), tree)
        modules[module_name] = mod

        for stmt in tree.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                params = [arg.arg for arg in stmt.args.args]
                full_name = f"{module_name}.{stmt.name}"
                info = FunctionInfo(full_name, module_name, str(file_path), stmt, params, stmt.lineno)
                mod.functions[stmt.name] = info
                functions[full_name] = info

    for mod in modules.values():
        for stmt in mod.ast_node.body:
            if isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    local = alias.asname or alias.name.split(".")[0]
                    mod.imports[local] = f"module:{alias.name}"
            elif isinstance(stmt, ast.ImportFrom):
                if stmt.module is None:
                    continue
                base = _resolve_relative_import(mod.name, stmt.module, stmt.level)
                for alias in stmt.names:
                    local = alias.asname or alias.name
                    canonical = f"{base}.{alias.name}" if base else alias.name
                    if canonical in functions:
                        mod.imports[local] = f"func:{canonical}"
                    else:
                        mod.imports[local] = f"module:{canonical}"

    return SymbolTable(root=root, modules=modules, functions=functions)


def _resolve_relative_import(current_module: str, module: str, level: int) -> str:
    if level <= 0:
        return module
    parts = current_module.split(".")
    if current_module.endswith("__init__"):
        parts = parts[:-1]
    prefix = parts[: max(0, len(parts) - level + 1)]
    return ".".join([*prefix, module]) if module else ".".join(prefix)
