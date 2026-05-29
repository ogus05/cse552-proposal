from __future__ import annotations

import ast
from collections import deque
from dataclasses import dataclass, field
from typing import Iterable

from .domains import FuncToken
from .symbols import SymbolTable


@dataclass
class ConstraintVar:
    name: str
    sol: set[FuncToken] = field(default_factory=set)
    succ: set[str] = field(default_factory=set)
    cond: dict[FuncToken, set[tuple[str, str]]] = field(default_factory=dict)


@dataclass(frozen=True)
class TokenConstraint:
    token: FuncToken
    var: str


@dataclass(frozen=True)
class EdgeConstraint:
    src: str
    dst: str


@dataclass(frozen=True)
class ConditionalConstraint:
    token: FuncToken
    guard_var: str
    src: str
    dst: str


Constraint = TokenConstraint | EdgeConstraint | ConditionalConstraint


@dataclass
class CFAResult:
    solutions: dict[str, set[FuncToken]]
    call_graph: dict[str, set[str]]


class CFASolver:
    def __init__(self) -> None:
        self.vars: dict[str, ConstraintVar] = {}
        self.worklist: deque[tuple[FuncToken, str]] = deque()

    def var(self, name: str) -> ConstraintVar:
        if name not in self.vars:
            self.vars[name] = ConstraintVar(name)
        return self.vars[name]

    def add_token(self, token: FuncToken, var: str) -> None:
        v = self.var(var)
        if token in v.sol:
            return
        v.sol.add(token)
        self.worklist.append((token, var))

    def add_edge(self, src: str, dst: str) -> None:
        s = self.var(src)
        self.var(dst)
        if dst in s.succ:
            return
        s.succ.add(dst)
        for token in list(s.sol):
            self.add_token(token, dst)

    def add_cond(self, token: FuncToken, guard_var: str, src: str, dst: str) -> None:
        guard = self.var(guard_var)
        self.var(src)
        self.var(dst)
        if token in guard.sol:
            self.add_edge(src, dst)
            return
        guard.cond.setdefault(token, set()).add((src, dst))

    def propagate(self) -> None:
        while self.worklist:
            token, var_name = self.worklist.popleft()
            var = self.var(var_name)
            for src, dst in list(var.cond.get(token, set())):
                self.add_edge(src, dst)
            for succ in list(var.succ):
                self.add_token(token, succ)

    def solve(self, constraints: Iterable[Constraint]) -> dict[str, set[FuncToken]]:
        for constraint in constraints:
            if isinstance(constraint, TokenConstraint):
                self.add_token(constraint.token, constraint.var)
            elif isinstance(constraint, EdgeConstraint):
                self.add_edge(constraint.src, constraint.dst)
            elif isinstance(constraint, ConditionalConstraint):
                self.add_cond(constraint.token, constraint.guard_var, constraint.src, constraint.dst)
        self.propagate()
        return {name: set(var.sol) for name, var in self.vars.items()}


def solve(constraints: list[Constraint]) -> dict[str, set[FuncToken]]:
    return CFASolver().solve(constraints)


class CFAExtractor(ast.NodeVisitor):
    def __init__(self, symbols: SymbolTable) -> None:
        self.symbols = symbols
        self.constraints: list[Constraint] = []
        self.call_graph: dict[str, set[str]] = {}
        self.current_function = ""
        self.current_module = ""
        self.callsite_vars: list[tuple[str, str]] = []

    def run(self) -> CFAResult:
        for name, info in self.symbols.functions.items():
            self.constraints.append(TokenConstraint(FuncToken(name), self.var(name)))
            self.current_function = name
            self.current_module = info.module
            self.visit(info.node)
        solutions = solve(self.constraints)
        for callsite, var in self.callsite_vars:
            self.call_graph[callsite] = {tok.name for tok in solutions.get(var, set())}
        return CFAResult(solutions, self.call_graph)

    def var(self, local: str) -> str:
        if "." in local and local in self.symbols.functions:
            return local
        return f"{self.current_function}:{local}"

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        for stmt in node.body:
            if isinstance(stmt, ast.FunctionDef):
                continue
            self.visit(stmt)

    def visit_Assign(self, node: ast.Assign) -> None:
        if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
            self.generic_visit(node)
            return
        target = self.var(node.targets[0].id)
        value = node.value
        if isinstance(value, ast.Name):
            known = self.resolve_name(value.id)
            if known:
                self.constraints.append(TokenConstraint(FuncToken(known), target))
            else:
                self.constraints.append(EdgeConstraint(self.var(value.id), target))
        elif isinstance(value, ast.Attribute):
            known = self.resolve_attr(value)
            if known:
                self.constraints.append(TokenConstraint(FuncToken(known), target))
        elif isinstance(value, ast.Call):
            self._handle_call(value, target)
        self.generic_visit(value)

    def visit_Expr(self, node: ast.Expr) -> None:
        if isinstance(node.value, ast.Call):
            self._handle_call(node.value, f"{self.current_function}:_")
        else:
            self.generic_visit(node)

    def visit_Return(self, node: ast.Return) -> None:
        if isinstance(node.value, ast.Name):
            self.constraints.append(EdgeConstraint(self.var(node.value.id), self.var("RET")))
        elif isinstance(node.value, ast.Call):
            self._handle_call(node.value, self.var("RET"))
        else:
            self.generic_visit(node)

    def _handle_call(self, node: ast.Call, result_var: str) -> None:
        call_var = f"{self.current_function}:CALL@{node.lineno}:{node.col_offset}"
        known = self.resolve_callee(node.func)
        if known:
            self.constraints.append(TokenConstraint(FuncToken(known), call_var))
        elif isinstance(node.func, ast.Name):
            self.constraints.append(EdgeConstraint(self.var(node.func.id), call_var))
        self.callsite_vars.append((self.callsite_id(node), call_var))

        possible = [known] if known else list(self.symbols.functions)
        for callee in possible:
            info = self.symbols.functions.get(callee)
            if not info:
                continue
            token = FuncToken(callee)
            for arg, param in zip(node.args, info.params):
                if isinstance(arg, ast.Name):
                    self.constraints.append(ConditionalConstraint(token, call_var, self.var(arg.id), f"{callee}:{param}"))
            self.constraints.append(ConditionalConstraint(token, call_var, f"{callee}:RET", result_var))

    def callsite_id(self, node: ast.AST) -> str:
        info = self.symbols.functions[self.current_function]
        return f"{info.filename}:{getattr(node, 'lineno', 0)}:{getattr(node, 'col_offset', 0)}"

    def resolve_name(self, name: str) -> str | None:
        local = f"{self.current_module}.{name}"
        if local in self.symbols.functions:
            return local
        mod = self.symbols.modules.get(self.current_module)
        if mod and name in mod.imports and mod.imports[name].startswith("func:"):
            return mod.imports[name].split(":", 1)[1]
        return None

    def resolve_attr(self, node: ast.Attribute) -> str | None:
        parts: list[str] = []
        cur: ast.AST = node
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(cur.id)
        parts.reverse()
        if not parts:
            return None
        mod = self.symbols.modules.get(self.current_module)
        if mod and parts[0] in mod.imports:
            base_kind, _, base = mod.imports[parts[0]].partition(":")
            if base_kind in {"module", "func"}:
                candidate = ".".join([base, *parts[1:]])
                if candidate in self.symbols.functions:
                    return candidate
        candidate = ".".join(parts)
        return candidate if candidate in self.symbols.functions else None

    def resolve_callee(self, func: ast.AST) -> str | None:
        if isinstance(func, ast.Name):
            return self.resolve_name(func.id)
        if isinstance(func, ast.Attribute):
            return self.resolve_attr(func)
        return None


def analyze_cfa(symbols: SymbolTable) -> CFAResult:
    return CFAExtractor(symbols).run()
