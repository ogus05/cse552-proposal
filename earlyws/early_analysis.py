from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from .cfa import analyze_cfa
from .domains import (
    AbsVal,
    FiniteSetOrTop,
    FunctionSummary,
    FuncToken,
    ModuleToken,
    ObjectToken,
    Unit,
    UnknownReason,
    concat_strings,
    dedupe_unknowns,
    unit_strings,
)
from .stubs import StubAction, StubDB
from .symbols import ModuleInfo, SymbolTable, build_symbol_table


RESOURCE_KINDS = {"file", "model", "s3", "url"}
UNSUPPORTED_CALLS = {
    "eval": "eval",
    "exec": "exec",
    "__import__": "dynamic_import",
    "importlib.import_module": "dynamic_import",
    "getattr": "reflection",
    "setattr": "reflection",
    "globals": "reflection",
    "locals": "reflection",
    "vars": "reflection",
}


@dataclass
class State:
    env: dict[str, AbsVal] = field(default_factory=dict)
    units: set[Unit] = field(default_factory=set)
    unknowns: list[UnknownReason] = field(default_factory=list)

    def copy(self) -> "State":
        return State(dict(self.env), set(self.units), list(self.unknowns))

    def join(self, other: "State") -> "State":
        keys = set(self.env) | set(other.env)
        env = {key: self.env.get(key, AbsVal.bottom()).join(other.env.get(key, AbsVal.bottom())) for key in keys}
        return State(env, self.units | other.units, dedupe_unknowns([*self.unknowns, *other.unknowns]))


@dataclass
class AnalysisResult:
    entry: str
    source: str
    early_units: set[Unit]
    resources: set[Unit]
    call_graph: dict[str, set[str]]
    function_summaries: dict[str, FunctionSummary]
    unknowns: list[UnknownReason]
    warnings: list[str] = field(default_factory=list)
    debug_cfg: dict[str, object] | None = None


@dataclass
class _FunctionRun:
    early_units: set[Unit] = field(default_factory=set)
    may_output: bool = False
    may_return_without_output: bool = False
    unknowns: list[UnknownReason] = field(default_factory=list)
    return_value: AbsVal = field(default_factory=AbsVal.bottom)

    def record_state(self, state: State) -> None:
        self.early_units.update(state.units)
        self.unknowns = dedupe_unknowns([*self.unknowns, *state.unknowns])

    def to_summary(self, function: str) -> FunctionSummary:
        return FunctionSummary(
            function=function,
            early_units=set(self.early_units),
            may_output=self.may_output,
            may_return_without_output=self.may_return_without_output,
            unknowns=dedupe_unknowns(self.unknowns),
            return_value=self.return_value,
        )


class EarlyAnalyzer:
    def __init__(self, source: Path, stubs: StubDB) -> None:
        self.source = Path(source)
        self.stubs = stubs
        self.symbols: SymbolTable = build_symbol_table(self.source)
        self.cfa = analyze_cfa(self.symbols)
        self.module_globals: dict[str, dict[str, AbsVal]] = {
            name: self._module_initial_env(mod) for name, mod in self.symbols.modules.items()
        }
        self.call_graph: dict[str, set[str]] = {}

    def analyze(self, entry: str) -> AnalysisResult:
        if entry not in self.symbols.functions:
            raise ValueError(f"entry function not found: {entry}")
        self.call_graph = {k: set(v) for k, v in self.cfa.call_graph.items()}
        summaries = self.compute_summaries(entry)
        entry_summary = self.analyze_function(entry, summaries, is_entry=True)
        summaries[entry] = entry_summary
        early_units = set(entry_summary.early_units)
        resources = {unit for unit in early_units if unit.kind in RESOURCE_KINDS}
        unknowns = dedupe_unknowns(
            [*entry_summary.unknowns, *[u for summary in summaries.values() for u in summary.unknowns]]
        )
        return AnalysisResult(
            entry=entry,
            source=str(self.source),
            early_units=early_units,
            resources=resources,
            call_graph=self._sorted_call_graph_sets(self.call_graph),
            function_summaries=summaries,
            unknowns=unknowns,
            warnings=[],
        )

    def compute_summaries(self, entry: str | None = None) -> dict[str, FunctionSummary]:
        summaries = {
            name: FunctionSummary(
                function=name,
                early_units={Unit("func", name)},
                may_output=False,
                may_return_without_output=True,
            )
            for name in self.symbols.functions
        }
        for _ in range(20):
            changed = False
            next_summaries = dict(summaries)
            for name in sorted(self.symbols.functions):
                if name == entry:
                    continue
                new = self.analyze_function(name, summaries, is_entry=False)
                if self._summary_key(new) != self._summary_key(summaries[name]):
                    next_summaries[name] = new
                    changed = True
            summaries = next_summaries
            if not changed:
                break
        return summaries

    def analyze_function(
        self,
        function: str,
        current_summaries: dict[str, FunctionSummary],
        is_entry: bool = False,
    ) -> FunctionSummary:
        info = self.symbols.functions[function]
        env = self._initial_env(info.module)
        for param in info.params:
            env[param] = AbsVal.bottom()
        state = State(env=env, units={Unit("func", function)})
        run = _FunctionRun()
        states = self._transfer_block(info.node.body, [state], function, current_summaries, is_entry, run)
        for out_state in states:
            run.record_state(out_state)
            run.may_return_without_output = True
        return run.to_summary(function)

    def _module_initial_env(self, mod: ModuleInfo) -> dict[str, AbsVal]:
        env: dict[str, AbsVal] = {}
        for local, canonical in mod.imports.items():
            kind, _, name = canonical.partition(":")
            if kind == "module":
                env[local] = AbsVal.module(name)
            elif kind == "func":
                env[local] = AbsVal.func(name)
        for fname, info in mod.functions.items():
            env[fname] = AbsVal.func(info.name)
        for stmt in mod.ast_node.body:
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                val = self._eval_global_expr(stmt.value, env, mod)
                if val is not None:
                    env[stmt.targets[0].id] = val
        return env

    def _initial_env(self, module: str) -> dict[str, AbsVal]:
        return {key: value for key, value in self.module_globals.get(module, {}).items()}

    def _eval_global_expr(self, expr: ast.AST, env: dict[str, AbsVal], mod: ModuleInfo) -> AbsVal | None:
        if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
            return AbsVal.string(expr.value)
        if isinstance(expr, ast.Name):
            return env.get(expr.id)
        if isinstance(expr, ast.Attribute):
            base = self._eval_global_expr(expr.value, env, mod)
            if base is None:
                return None
            result = AbsVal.bottom()
            if not base.modules.is_top:
                for module in base.modules.values:
                    result = result.join(AbsVal.func(f"{module.name}.{expr.attr}"))
            if not base.objects.is_top:
                for obj in base.objects.values:
                    result = result.join(AbsVal.func(f"{obj.name}.{expr.attr}"))
            if isinstance(expr.value, ast.Attribute):
                dotted = self._dotted_name(expr)
                if dotted:
                    result = result.join(AbsVal.func(dotted))
            return result
        if isinstance(expr, ast.Call):
            callee = self._eval_global_expr(expr.func, env, mod)
            if callee is None or callee.funcs.is_top:
                return None
            result = AbsVal.bottom()
            for func in callee.funcs.values:
                action = self.stubs.classify_call(func.name)
                if action and action.kind == "object_factory":
                    ret_name = action.returns
                    if action.returns_by_string and action.service_arg is not None and action.service_arg < len(expr.args):
                        service = expr.args[action.service_arg]
                        if isinstance(service, ast.Constant) and isinstance(service.value, str):
                            ret_name = action.returns_by_string.get(service.value)
                    if ret_name:
                        result = result.join(AbsVal.object(ret_name))
            return result
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.Add, ast.Mod)):
            left = self._eval_global_expr(expr.left, env, mod)
            if isinstance(expr.op, ast.Mod):
                return left
            right = self._eval_global_expr(expr.right, env, mod)
            if left and right:
                return AbsVal(strings=concat_strings(left.strings, right.strings))
        return None

    def _transfer_block(
        self,
        body: list[ast.stmt],
        states: list[State],
        function: str,
        summaries: dict[str, FunctionSummary],
        is_entry: bool,
        run: _FunctionRun,
    ) -> list[State]:
        current = states
        for stmt in body:
            next_states: list[State] = []
            for state in current:
                next_states.extend(self._transfer_stmt(stmt, state, function, summaries, is_entry, run))
            current = self._join_states(next_states)
            if not current:
                break
        return current

    def _transfer_stmt(
        self,
        stmt: ast.stmt,
        state: State,
        function: str,
        summaries: dict[str, FunctionSummary],
        is_entry: bool,
        run: _FunctionRun,
    ) -> list[State]:
        if isinstance(stmt, ast.Return):
            new_state = state.copy()
            value = self.eval_expr(stmt.value, new_state, function, summaries, run) if stmt.value else AbsVal.bottom()
            self._add_value_units(new_state, value)
            run.record_state(new_state)
            if is_entry:
                run.may_output = True
            else:
                run.may_return_without_output = True
                run.return_value = run.return_value.join(value)
            return []

        if isinstance(stmt, ast.Assign):
            return self._transfer_assign(stmt, state, function, summaries, is_entry, run)

        if isinstance(stmt, ast.AnnAssign):
            fake = ast.Assign(targets=[stmt.target], value=stmt.value or ast.Constant(None))
            ast.copy_location(fake, stmt)
            return self._transfer_assign(fake, state, function, summaries, is_entry, run)

        if isinstance(stmt, ast.Expr):
            new_state = state.copy()
            if isinstance(stmt.value, ast.Call):
                result, continues = self.transfer_call(stmt.value, new_state, None, function, summaries, run)
                if not continues:
                    return []
                self._add_value_units(new_state, result)
                return [new_state]
            value = self.eval_expr(stmt.value, new_state, function, summaries, run)
            self._add_value_units(new_state, value)
            return [new_state]

        if isinstance(stmt, ast.If):
            test_state = state.copy()
            self._add_value_units(test_state, self.eval_expr(stmt.test, test_state, function, summaries, run))
            true_states = self._transfer_block(stmt.body, [test_state.copy()], function, summaries, is_entry, run)
            false_states = self._transfer_block(stmt.orelse, [test_state.copy()], function, summaries, is_entry, run)
            return true_states + false_states

        if isinstance(stmt, (ast.For, ast.While)):
            loop_state = state.copy()
            if isinstance(stmt, ast.For):
                self._add_value_units(loop_state, self.eval_expr(stmt.iter, loop_state, function, summaries, run))
                if isinstance(stmt.target, ast.Name):
                    loop_state.env[stmt.target.id] = AbsVal.bottom()
                else:
                    self._unknown(loop_state, stmt, function, "unsupported_unpack", "loop target unpacking is unsupported")
            else:
                self._add_value_units(loop_state, self.eval_expr(stmt.test, loop_state, function, summaries, run))
            body_states = self._transfer_block(stmt.body, [loop_state.copy()], function, summaries, is_entry, run)
            return [state.copy(), *body_states]

        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            new_state = state.copy()
            mod = self.symbols.module_for_function(function)
            if mod:
                for local, canonical in mod.imports.items():
                    kind, _, name = canonical.partition(":")
                    if kind == "module":
                        new_state.env.setdefault(local, AbsVal.module(name))
                    elif kind == "func":
                        new_state.env.setdefault(local, AbsVal.func(name))
            return [new_state]

        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            new_state = state.copy()
            self._unknown(new_state, stmt, function, "nested_function", "nested function definitions are unsupported")
            return [new_state]

        if isinstance(stmt, ast.With):
            new_state = state.copy()
            for item in stmt.items:
                context_value = self.eval_expr(item.context_expr, new_state, function, summaries, run)
                self._add_value_units(new_state, context_value)
                if isinstance(item.optional_vars, ast.Name):
                    new_state.env[item.optional_vars.id] = context_value
                elif item.optional_vars is not None:
                    self._unknown(new_state, item.optional_vars, function, "unsupported_unpack", "with target unpacking is unsupported")
            return self._transfer_block(stmt.body, [new_state], function, summaries, is_entry, run)

        if isinstance(stmt, (ast.Try, ast.AsyncWith, ast.ClassDef)):
            new_state = state.copy()
            self._unknown(new_state, stmt, function, "unsupported_statement", f"{type(stmt).__name__} is unsupported")
            return [new_state]

        new_state = state.copy()
        for child in ast.walk(stmt):
            if isinstance(child, ast.Call):
                value, continues = self.transfer_call(child, new_state, None, function, summaries, run)
                self._add_value_units(new_state, value)
                if not continues:
                    return []
        return [new_state]

    def _transfer_assign(
        self,
        stmt: ast.Assign,
        state: State,
        function: str,
        summaries: dict[str, FunctionSummary],
        is_entry: bool,
        run: _FunctionRun,
    ) -> list[State]:
        del is_entry
        new_state = state.copy()
        if len(stmt.targets) != 1:
            self._unknown(new_state, stmt, function, "unsupported_assignment", "only simple name assignment is supported")
            value = self.eval_expr(stmt.value, new_state, function, summaries, run)
            self._add_value_units(new_state, value)
            return [new_state]

        target_node = stmt.targets[0]
        target_names = self._assignment_target_names(target_node)
        if isinstance(stmt.value, ast.Call):
            value, continues = self.transfer_call(
                stmt.value,
                new_state,
                target_names[0] if len(target_names) == 1 else None,
                function,
                summaries,
                run,
            )
            if not continues:
                return []
            if len(target_names) == 1:
                new_state.env[target_names[0]] = value
            elif target_names:
                for name in target_names:
                    new_state.env[name] = AbsVal.bottom()
            else:
                self._unknown(new_state, stmt, function, "unsupported_assignment", "assignment target is unsupported")
            self._add_value_units(new_state, value)
            return [new_state]

        value = self.eval_expr(stmt.value, new_state, function, summaries, run)
        if len(target_names) == 1:
            new_state.env[target_names[0]] = value
        elif target_names:
            for name in target_names:
                new_state.env[name] = AbsVal.bottom()
        else:
            self._unknown(new_state, stmt, function, "unsupported_assignment", "assignment target is unsupported")
        self._add_value_units(new_state, value)
        return [new_state]

    def _assignment_target_names(self, target: ast.AST) -> list[str]:
        if isinstance(target, ast.Name):
            return [target.id]
        if isinstance(target, (ast.Tuple, ast.List)):
            names: list[str] = []
            for elt in target.elts:
                if not isinstance(elt, ast.Name):
                    return []
                names.append(elt.id)
            return names
        return []

    def eval_expr(
        self,
        expr: ast.AST | None,
        state: State,
        function: str,
        summaries: dict[str, FunctionSummary],
        run: _FunctionRun,
    ) -> AbsVal:
        if expr is None:
            return AbsVal.bottom()
        if isinstance(expr, ast.Constant):
            if isinstance(expr.value, str):
                return AbsVal.string(expr.value)
            return AbsVal.bottom()
        if isinstance(expr, ast.Name):
            return self._eval_name(expr.id, state, function)
        if isinstance(expr, ast.Attribute):
            return self._eval_attribute(expr, state, function)
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
            left = self.eval_expr(expr.left, state, function, summaries, run)
            right = self.eval_expr(expr.right, state, function, summaries, run)
            if left.strings.is_top or right.strings.is_top:
                return AbsVal.top_string()
            if left.strings.values and right.strings.values:
                return AbsVal(strings=concat_strings(left.strings, right.strings))
            return AbsVal.top_string()
        if isinstance(expr, ast.JoinedStr):
            pieces: list[str] = []
            for part in expr.values:
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    pieces.append(part.value)
                else:
                    return AbsVal.top_string()
            return AbsVal.string("".join(pieces))
        if isinstance(expr, ast.Call):
            value, _continues = self.transfer_call(expr, state, None, function, summaries, run)
            return value
        if isinstance(expr, ast.Subscript):
            return AbsVal.bottom()
        if isinstance(expr, (ast.List, ast.Tuple, ast.Dict, ast.Set)):
            return AbsVal.bottom()
        return AbsVal.bottom()

    def _eval_name(self, name: str, state: State, function: str) -> AbsVal:
        if name in state.env:
            value = state.env[name]
            return self._with_named_units(value)
        mod = self.symbols.module_for_function(function)
        if mod:
            local_func = f"{mod.name}.{name}"
            if local_func in self.symbols.functions:
                return AbsVal.func(local_func)
            if name in mod.imports:
                kind, _, canonical = mod.imports[name].partition(":")
                if kind == "module":
                    return AbsVal.module(canonical).join(AbsVal.resource(Unit("module", canonical)))
                if kind == "func":
                    return AbsVal.func(canonical)
        if name == "open":
            return AbsVal.func("builtins.open")
        if name in self.stubs.output_apis or name in UNSUPPORTED_CALLS:
            return AbsVal.func(name)
        return AbsVal.bottom()

    def _eval_attribute(self, node: ast.Attribute, state: State, function: str) -> AbsVal:
        base = self.eval_expr(node.value, state, function, {}, _FunctionRun())
        result = AbsVal.bottom()
        if not base.modules.is_top:
            for module in base.modules.values:
                canonical = f"{module.name}.{node.attr}"
                result = result.join(AbsVal.func(canonical))
                result = result.join(AbsVal.resource(Unit("module", module.name)))
        if not base.objects.is_top:
            for obj in base.objects.values:
                result = result.join(AbsVal.func(f"{obj.name}.{node.attr}"))
        if isinstance(node.value, ast.Attribute):
            dotted = self._dotted_name(node)
            if dotted:
                result = result.join(AbsVal.func(dotted))
        if isinstance(node.value, ast.Name):
            mod = self.symbols.module_for_function(function)
            if mod and node.value.id in mod.imports:
                kind, _, canonical = mod.imports[node.value.id].partition(":")
                if kind == "module":
                    result = result.join(AbsVal.func(f"{canonical}.{node.attr}"))
                    result = result.join(AbsVal.resource(Unit("module", canonical)))
        return result

    def transfer_call(
        self,
        node: ast.Call,
        state: State,
        target: str | None,
        function: str,
        summaries: dict[str, FunctionSummary],
        run: _FunctionRun,
    ) -> tuple[AbsVal, bool]:
        del target
        for expr in list(node.args) + [kw.value for kw in node.keywords]:
            self._add_value_units(state, self.eval_expr(expr, state, function, summaries, run))

        callee_value = self.eval_expr(node.func, state, function, summaries, run)
        self._add_value_units(state, callee_value)
        callee_names = self._callee_names(callee_value)
        dotted = self._dotted_name(node.func)
        if dotted and dotted in UNSUPPORTED_CALLS:
            self._unsupported_call(state, node, function, UNSUPPORTED_CALLS[dotted], dotted)
            return AbsVal(funcs=FiniteSetOrTop.top()), True
        if not callee_names and dotted:
            callee_names = {dotted}
        if not callee_names or callee_value.funcs.is_top:
            self._unknown(state, node, function, "unresolved_call", self._safe_unparse(node.func))
            return AbsVal.bottom(), True

        callsite = self._callsite_id(function, node)
        self.call_graph.setdefault(callsite, set()).update(callee_names)
        combined_return = AbsVal.bottom()
        any_continue = False
        all_stopping = True

        for callee in sorted(callee_names):
            if callee in UNSUPPORTED_CALLS:
                self._unsupported_call(state, node, function, UNSUPPORTED_CALLS[callee], callee)
                combined_return = combined_return.join(AbsVal(funcs=FiniteSetOrTop.top()))
                any_continue = True
                all_stopping = False
                continue

            if callee in self.symbols.functions:
                summary = summaries.get(callee)
                state.units.add(Unit("func", callee))
                if summary:
                    state.units.update(summary.early_units)
                    state.unknowns = dedupe_unknowns([*state.unknowns, *summary.unknowns])
                    combined_return = combined_return.join(summary.return_value)
                    if summary.may_output:
                        run.may_output = True
                    if summary.may_return_without_output:
                        any_continue = True
                        all_stopping = False
                else:
                    any_continue = True
                    all_stopping = False
                continue

            value = self._apply_external_call(callee, node, state, function, summaries, run)
            combined_return = combined_return.join(value)
            action = self.stubs.classify_call(callee)
            if action and action.output:
                run.may_output = True
            else:
                any_continue = True
                all_stopping = False

        if all_stopping:
            run.record_state(state)
            return combined_return, False
        return combined_return, any_continue

    def _apply_external_call(
        self,
        callee: str,
        node: ast.Call,
        state: State,
        function: str,
        summaries: dict[str, FunctionSummary],
        run: _FunctionRun,
    ) -> AbsVal:
        del summaries, run
        state.units.add(Unit("external", callee))
        action = self.stubs.classify_call(callee)
        if action is None:
            return AbsVal.bottom()

        value = AbsVal.bottom()
        if action.kind in {"file", "model", "url"}:
            unit_kind = "url" if action.kind == "url" else action.kind
            arg_index = action.url_arg if action.url_arg is not None else action.path_arg
            names = self._strings_from_arg(node, arg_index, state, function)
            for name in names:
                state.units.add(Unit(unit_kind, name))
                value = value.join(AbsVal.resource(Unit(unit_kind, name)))
            if action.returns:
                value = value.join(self._return_object_or_resource(action.returns, callee))
        elif action.kind == "object_factory":
            ret_name = action.returns
            if action.returns_by_string and action.service_arg is not None:
                services = self._strings_from_arg(node, action.service_arg, state, function)
                ret_name = None
                for service in services:
                    mapped = action.returns_by_string.get(service)
                    if mapped:
                        value = value.join(AbsVal.object(mapped))
            if ret_name:
                value = value.join(AbsVal.object(ret_name))
        elif action.kind in {"s3_read", "s3_write_output"}:
            bucket = self._string_from_kw_or_arg(node, action.bucket_kw, action.bucket_arg, state, function)
            key = self._string_from_kw_or_arg(node, action.key_kw, action.key_arg, state, function)
            if bucket == "UNKNOWN" or key == "UNKNOWN":
                state.units.add(Unit("s3", "UNKNOWN"))
            else:
                state.units.add(Unit("s3", f"{bucket}/{key}"))
            value = value.join(AbsVal.object(action.returns or "object"))
        elif action.returns:
            value = value.join(self._return_object_or_resource(action.returns, callee))
        return value

    def _return_object_or_resource(self, returns: str, callee: str) -> AbsVal:
        if returns in {"file_handle", "image", "model", "object", "response"}:
            return AbsVal.object(f"{callee}:{returns}")
        return AbsVal.object(returns)

    def _strings_from_arg(self, node: ast.Call, index: int | None, state: State, function: str) -> list[str]:
        if index is None or index >= len(node.args):
            return ["UNKNOWN"]
        val = self.eval_expr(node.args[index], state, function, {}, _FunctionRun())
        if val.strings.is_top or not val.strings.values:
            return ["UNKNOWN"]
        return sorted(val.strings.values)

    def _string_from_kw(self, node: ast.Call, name: str | None, state: State, function: str) -> str:
        if not name:
            return "UNKNOWN"
        for kw in node.keywords:
            if kw.arg == name:
                val = self.eval_expr(kw.value, state, function, {}, _FunctionRun())
                if val.strings.is_top or not val.strings.values:
                    return "UNKNOWN"
                return sorted(val.strings.values)[0]
        return "UNKNOWN"

    def _string_from_kw_or_arg(
        self,
        node: ast.Call,
        kw_name: str | None,
        arg_index: int | None,
        state: State,
        function: str,
    ) -> str:
        if kw_name:
            value = self._string_from_kw(node, kw_name, state, function)
            if value != "UNKNOWN":
                return value
        values = self._strings_from_arg(node, arg_index, state, function)
        return values[0] if values else "UNKNOWN"

    def _callee_names(self, value: AbsVal) -> set[str]:
        names: set[str] = set()
        if not value.funcs.is_top:
            names.update(token.name for token in value.funcs.values)
        if not value.modules.is_top:
            names.update(module.name for module in value.modules.values)
        return names

    def _add_value_units(self, state: State, value: AbsVal) -> None:
        if not value.resources.is_top:
            state.units.update(value.resources.values)
        if not value.modules.is_top:
            state.units.update(Unit("module", module.name) for module in value.modules.values)

    def _with_named_units(self, value: AbsVal) -> AbsVal:
        extra = AbsVal.bottom()
        if not value.modules.is_top:
            for module in value.modules.values:
                extra = extra.join(AbsVal.resource(Unit("module", module.name)))
        return value.join(extra)

    def _unsupported_call(self, state: State, node: ast.AST, function: str, reason: str, detail: str) -> None:
        state.units.add(Unit("unknown", reason))
        self._unknown(state, node, function, reason, f"{detail} is unsupported")

    def _unknown(self, state: State, node: ast.AST, function: str, reason: str, detail: str) -> None:
        info = self.symbols.functions[function]
        unknown = UnknownReason(info.filename, getattr(node, "lineno", None), reason, detail)
        state.unknowns = dedupe_unknowns([*state.unknowns, unknown])
        state.units.add(Unit("unknown", reason))

    def _join_states(self, states: list[State]) -> list[State]:
        if not states:
            return []
        joined = states[0]
        for state in states[1:]:
            joined = joined.join(state)
        return [joined]

    def _callsite_id(self, function: str, node: ast.AST) -> str:
        info = self.symbols.functions[function]
        return f"{info.filename}:{getattr(node, 'lineno', 0)}:{getattr(node, 'col_offset', 0)}"

    def _dotted_name(self, node: ast.AST) -> str | None:
        parts: list[str] = []
        cur = node
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(cur.id)
            parts.reverse()
            return ".".join(parts)
        return None

    def _safe_unparse(self, node: ast.AST) -> str:
        try:
            return ast.unparse(node)
        except Exception:
            return type(node).__name__

    def _summary_key(self, summary: FunctionSummary) -> tuple[object, ...]:
        return (
            tuple(unit_strings(summary.early_units)),
            summary.may_output,
            summary.may_return_without_output,
            tuple(dedupe_unknowns(summary.unknowns)),
            self._absval_key(summary.return_value),
        )

    def _absval_key(self, value: AbsVal) -> tuple[object, ...]:
        return (
            value.funcs.is_top,
            tuple(sorted(tok.name for tok in value.funcs.values)),
            value.modules.is_top,
            tuple(sorted(tok.name for tok in value.modules.values)),
            value.strings.is_top,
            tuple(sorted(value.strings.values)),
            value.resources.is_top,
            tuple(unit_strings(value.resources.values)),
            value.objects.is_top,
            tuple(sorted(tok.name for tok in value.objects.values)),
        )

    def _sorted_call_graph_sets(self, graph: dict[str, set[str]]) -> dict[str, set[str]]:
        return {key: set(sorted(values)) for key, values in sorted(graph.items())}


def analyze_source(source: Path, entry: str, stubs: StubDB) -> AnalysisResult:
    return EarlyAnalyzer(source, stubs).analyze(entry)


def result_to_jsonable(result: AnalysisResult) -> dict[str, object]:
    return {
        "entry": result.entry,
        "source": result.source,
        "early_units": unit_strings(result.early_units),
        "resources": unit_strings(result.resources),
        "call_graph": {key: sorted(values) for key, values in sorted(result.call_graph.items())},
        "function_summaries": {
            name: {
                "early_units": unit_strings(summary.early_units),
                "may_output": summary.may_output,
                "may_return_without_output": summary.may_return_without_output,
            }
            for name, summary in sorted(result.function_summaries.items())
        },
        "unknowns": [
            {
                "file": unknown.file,
                "line": unknown.line,
                "reason": unknown.reason,
                "detail": unknown.detail,
            }
            for unknown in dedupe_unknowns(result.unknowns)
        ],
        "warnings": result.warnings,
    }


def units_from_jsonable(data: dict[str, object]) -> set[Unit]:
    raw = data.get("early_units") or []
    return {Unit.parse(str(item)) for item in raw}
