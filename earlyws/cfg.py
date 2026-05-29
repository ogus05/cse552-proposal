from __future__ import annotations

import ast
from dataclasses import dataclass, field
from enum import Enum, auto


class NodeKind(Enum):
    ENTRY = auto()
    EXIT = auto()
    STMT = auto()
    ASSIGN = auto()
    CALL = auto()
    RETURN = auto()
    IF = auto()
    LOOP = auto()
    IMPORT = auto()
    UNKNOWN = auto()


@dataclass
class CFGNode:
    id: int
    kind: NodeKind
    ast_node: ast.AST | None
    label: str
    successors: list[int] = field(default_factory=list)


@dataclass
class CFG:
    function: str
    nodes: dict[int, CFGNode]
    entry: int
    exit: int

    def to_jsonable(self) -> dict[str, object]:
        return {
            "function": self.function,
            "entry": self.entry,
            "exit": self.exit,
            "nodes": {
                str(node_id): {
                    "kind": node.kind.name,
                    "label": node.label,
                    "successors": node.successors,
                }
                for node_id, node in sorted(self.nodes.items())
            },
        }


class CFGBuilder:
    def __init__(self, function: str) -> None:
        self.function = function
        self.nodes: dict[int, CFGNode] = {}
        self.next_id = 0
        self.entry = self.new_node(NodeKind.ENTRY, None, "entry")
        self.exit = self.new_node(NodeKind.EXIT, None, "exit")

    def new_node(self, kind: NodeKind, node: ast.AST | None, label: str) -> int:
        node_id = self.next_id
        self.next_id += 1
        self.nodes[node_id] = CFGNode(node_id, kind, node, label)
        return node_id

    def add_edge(self, src: int, dst: int) -> None:
        if dst not in self.nodes[src].successors:
            self.nodes[src].successors.append(dst)

    def build(self, fn: ast.FunctionDef | ast.AsyncFunctionDef) -> CFG:
        entries, exits = self.build_block(fn.body)
        if entries:
            self.add_edge(self.entry, entries[0])
            for node in exits:
                self.add_edge(node, self.exit)
        else:
            self.add_edge(self.entry, self.exit)
        return CFG(self.function, self.nodes, self.entry, self.exit)

    def build_block(self, stmts: list[ast.stmt]) -> tuple[list[int], list[int]]:
        first: list[int] = []
        prev_exits: list[int] = []
        for stmt in stmts:
            entries, exits = self.build_stmt(stmt)
            if not first:
                first = entries
            for prev in prev_exits:
                for entry in entries:
                    self.add_edge(prev, entry)
            prev_exits = exits
        return first, prev_exits

    def build_stmt(self, stmt: ast.stmt) -> tuple[list[int], list[int]]:
        if isinstance(stmt, ast.Return):
            node = self.new_node(NodeKind.RETURN, stmt, "return")
            self.add_edge(node, self.exit)
            return [node], []
        if isinstance(stmt, ast.If):
            cond = self.new_node(NodeKind.IF, stmt, "if")
            body_entries, body_exits = self.build_block(stmt.body)
            else_entries, else_exits = self.build_block(stmt.orelse)
            join = self.new_node(NodeKind.STMT, None, "join")
            for entry in body_entries or [join]:
                self.add_edge(cond, entry)
            for entry in else_entries or [join]:
                self.add_edge(cond, entry)
            for node in body_exits + else_exits:
                self.add_edge(node, join)
            return [cond], [join]
        if isinstance(stmt, (ast.For, ast.While)):
            loop = self.new_node(NodeKind.LOOP, stmt, type(stmt).__name__.lower())
            body_entries, body_exits = self.build_block(stmt.body)
            after = self.new_node(NodeKind.STMT, None, "after_loop")
            for entry in body_entries or [after]:
                self.add_edge(loop, entry)
            self.add_edge(loop, after)
            for node in body_exits:
                self.add_edge(node, loop)
            return [loop], [after]
        kind = _kind_for_stmt(stmt)
        label = type(stmt).__name__
        node = self.new_node(kind, stmt, label)
        return [node], [node]


def _kind_for_stmt(stmt: ast.stmt) -> NodeKind:
    if isinstance(stmt, ast.Assign):
        return NodeKind.ASSIGN
    if isinstance(stmt, (ast.Import, ast.ImportFrom)):
        return NodeKind.IMPORT
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
        return NodeKind.CALL
    if isinstance(stmt, (ast.Try, ast.With, ast.AsyncFunctionDef, ast.FunctionDef, ast.ClassDef)):
        return NodeKind.UNKNOWN
    return NodeKind.STMT


def build_cfg(function: str, node: ast.FunctionDef | ast.AsyncFunctionDef) -> CFG:
    return CFGBuilder(function).build(node)
