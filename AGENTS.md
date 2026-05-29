# Agent Implementation Instructions: Static Early-Code Working-Set Hints for Python Serverless Handlers

This file is intended to be pasted directly into a coding agent such as Codex, Claude Code, or another repository-building agent. It describes the implementation plan in enough detail that the agent can create the project from an empty working directory.

---

## 0. Project Goal

Build a local, non-security-environment implementation of a program analysis term project:

**Static Early-Code Working-Set Hints for Confidential Serverless Restore**

The implementation should analyze a restricted subset of Python serverless handlers and conservatively approximate the **early code/resource working set** that may be needed **before the first externally visible output**.

This project must not require SEV-SNP, CVM, Firecracker, snapshot restore, attestation, page-table manipulation, or any confidential-computing runtime. The security/confidential setting is only the motivation. The implementation should run locally as a normal Python static analyzer and, optionally, include a lightweight local secondary evaluation that approximates preloading using Python files/resource files and page-cache reads.

The main deliverable is a static analyzer, benchmark suite, tests, and evaluation scripts.

---

## 1. Non-goals and Scope Limits

### 1.1 Non-goals

Do **not** implement any of the following:

- SEV-SNP support.
- Firecracker integration.
- CVM snapshot or restore.
- Encrypted memory handling.
- Attestation.
- Physical-page prediction.
- Kernel-level or VMM-level page-fault recording.
- Full Python semantics.
- Whole standard-library analysis.

### 1.2 Supported Python subset

The static analyzer should target this restricted subset:

- Module-level function definitions.
- Basic nested function definitions if simple to support; otherwise report `unknown:nested_function`.
- Imports:
  - `import m`
  - `import m as a`
  - `from m import f`
  - `from m import f as g`
- Assignments:
  - `x = y`
  - `x = f`
  - `x = module.func`
  - `x = call(...)`
  - tuple/list unpacking may be unsupported initially; report unknown instead of crashing.
- Variables and attributes.
- Direct function calls.
- Module function calls.
- Function-value assignments and indirect calls.
- `if` statements.
- Simple `while` and `for` loops.
- `return` statements.
- Constant strings and simple string concatenation.
- Basic resource APIs through stubs.

### 1.3 Unsupported Python features

Unsupported features should never crash the analyzer. They should be reported as unknown units/warnings.

Treat the following as unsupported or conservatively unknown:

- `eval`
- `exec`
- `__import__`
- dynamic import through `importlib.import_module`
- reflection-heavy calls: `getattr`, `setattr`, `globals`, `locals`, `vars`
- monkey patching
- class inheritance and dynamic dispatch
- arbitrary object methods not covered by stubs
- decorators with runtime effects
- metaclasses
- async/await
- exceptions/try/finally, unless simple support is easy
- generators/yield
- comprehensions with calls inside, unless explicitly supported
- arbitrary library internals

Policy: when unsupported behavior is encountered, add an `unknown:<reason>` unit and continue conservatively where possible.

---

## 2. Conceptual Analysis Design

The analyzer should combine two layers:

### 2.1 Python-aware control-flow analysis layer

Use a set-constraint-based control-flow analysis to resolve possible callees when Python variables may hold function values.

Represent function names as abstract tokens:

```text
Token ::= func:<module>.<function>
        | external:<canonical-library-function>
        | module:<module-name>
        | unknown:<reason>
```

For each variable that may hold a function, create a constraint variable:

```text
[module.function:local_var]
[module:global_name]
```

Implement constraints of these forms:

```text
t ∈ x
x ⊆ y
t ∈ x => y ⊆ z
```

Examples:

```python
def foo(x):
    return x

f = foo
x = f(y)
```

should generate approximately:

```text
func:app.foo ∈ [app.foo]
[app.foo] ⊆ [app:f]
func:app.foo ∈ [app:f] => [app:y] ⊆ [app.foo:x]
func:app.foo ∈ [app:f] => [app.foo:RET] ⊆ [app:x]
```

For this project, return-value propagation is useful but not the primary goal. It should be implemented enough to support function-value returns and simple resource-handle returns.

### 2.2 Output-aware forward may reachability layer

Starting from the entry handler, compute the set of code/resource units that may be reached before the first output boundary.

This is a **forward may analysis**:

- Forward: information flows from entry to later statements.
- May: if a unit may be needed along any supported path before output, include it.
- Join: set union at branch merge points.

The domain-specific adaptation is that propagation should stop along paths that have already produced output.

The analysis should not simply compute all reachable code. It should compute only code/resources reachable before the **first externally visible output**.

---

## 3. Output Boundary Semantics

### 3.1 Handler return is output

For the entry handler only, `return expr` should be treated as an output boundary. The analysis should include units required to evaluate `expr`, then stop propagation.

Example:

```python
def handler(req):
    x = load_model()
    return x
    cleanup()
```

Expected:

```text
include: handler, load_model
exclude: cleanup
```

### 3.2 Helper return is not output

For non-entry helper functions, `return expr` is not externally visible output. It returns to the caller. Do not stop the caller simply because a helper returns.

Example:

```python
def helper():
    return 1

def handler(req):
    x = helper()
    y = late_work()
    return y
```

Expected:

```text
include: handler, helper, late_work
```

### 3.3 Explicit output APIs are output boundaries

Configured output API calls should be treated as output boundaries in any function.

Examples:

```python
send_output(x)
respond(x)
requests.post(url, data=x)
s3.put_object(...)
flask.Response(x)
```

When an output API is called:

1. Include the function/API unit itself.
2. Include resource units required to evaluate its arguments.
3. Mark that path as output-terminated.
4. Do not propagate to subsequent statements along that path.

### 3.4 Functions may output or may return without output

Each function summary should include:

```python
Summary:
    early_units: set[Unit]
    may_output: bool
    may_return_without_output: bool
    unknowns: list[UnknownReason]
```

Call-site transfer rule:

```text
x = f(...):
    EarlySet += {func:f} ∪ Summary(f).early_units

    if Summary(f).may_return_without_output:
        continue to the after-call node
    else:
        stop propagation after this call
```

If `Summary(f).may_output == True`, this means at least one path inside `f` can produce output. If `Summary(f).may_return_without_output == True`, some path can return to the caller before output, so post-call code may still be pre-output and must be analyzed.

Example:

```python
def maybe_output(flag):
    if flag:
        send_output("done")
    else:
        return 0

def handler(req):
    maybe_output(req.flag)
    late_work()
    return late_work()
```

Expected:

```text
include: maybe_output, send_output, late_work
reason: maybe_output may return without output, so late_work may execute before first output
```

Example:

```python
def always_output():
    send_output("done")

def handler(req):
    always_output()
    late_work()
```

Expected:

```text
include: always_output, send_output
exclude: late_work
reason: always_output cannot return without output
```

---

## 4. Resource and String Domain

Implement a lightweight abstract value domain.

### 4.1 Abstract value

Use finite sets with top values:

```python
AbsVal:
    funcs: set[FuncToken] | TOP_FUNC
    modules: set[ModuleToken] | TOP_MODULE
    strings: set[str] | TOP_STR
    resources: set[ResourceToken] | TOP_RESOURCE
    objects: set[ObjectToken] | TOP_OBJECT
```

Use a small cap for finite string/resource sets, e.g. `MAX_SET_SIZE = 8`. If the cap is exceeded, promote to `TOP_STR` or the appropriate top value.

### 4.2 String expressions

Support:

```python
p = "model.pkl"
p = "models/" + name
p = prefix + "file.txt"
p = f"models/{name}.pkl"   # optional; if nonconstant part, TOP_STR
```

Rules:

- String literal: singleton set.
- Unknown variable: `TOP_STR` if used in string context.
- Concatenation of finite sets: pairwise concatenate, capped by `MAX_SET_SIZE`.
- Mixed known/unknown: `TOP_STR`.

### 4.3 Resource units

Use canonical resource unit strings:

```text
file:<path>
file:UNKNOWN
model:<path>
model:UNKNOWN
s3:<bucket>/<key>
s3:UNKNOWN
url:<url>
url:UNKNOWN
module:<module>
func:<module>.<function>
external:<canonical-api>
unknown:<reason>
```

Examples:

```python
p = "model.pkl"
model = torch.load(p)
```

Expected unit:

```text
model:model.pkl
external:torch.load
```

```python
f = open(path)
```

If `path` is known:

```text
file:<path>
external:builtins.open
```

If `path` is unknown:

```text
file:UNKNOWN
external:builtins.open
```

---

## 5. Repository Structure

Create this repository layout:

```text
.
├── pyproject.toml
├── README.md
├── stubs.yaml
├── earlyws/
│   ├── __init__.py
│   ├── cli.py
│   ├── ast_loader.py
│   ├── symbols.py
│   ├── cfg.py
│   ├── cfa.py
│   ├── domains.py
│   ├── stubs.py
│   ├── early_analysis.py
│   ├── report.py
│   ├── dynamic_trace.py
│   ├── preload_proxy.py
│   └── eval.py
├── benchmarks/
│   ├── crafted/
│   │   ├── direct_chain.py
│   │   ├── branch_two_models.py
│   │   ├── function_value.py
│   │   ├── module_alias.py
│   │   ├── output_boundary.py
│   │   ├── helper_return_not_output.py
│   │   ├── helper_maybe_output.py
│   │   ├── helper_always_output.py
│   │   ├── loop_call.py
│   │   ├── unknown_eval.py
│   │   ├── string_model_path.py
│   │   └── boto3_s3_stub.py
│   └── simplified/
│       ├── image_resize/
│       │   ├── app.py
│       │   └── data/input.jpg.placeholder
│       ├── sentiment_stub/
│       │   ├── app.py
│       │   └── data/model.pkl
│       ├── ml_inference_stub/
│       │   ├── app.py
│       │   └── data/model.pkl
│       └── storage_proxy_stub/
│           └── app.py
├── expected/
│   ├── crafted/
│   │   ├── direct_chain.yaml
│   │   ├── branch_two_models.yaml
│   │   ├── function_value.yaml
│   │   ├── module_alias.yaml
│   │   ├── output_boundary.yaml
│   │   ├── helper_return_not_output.yaml
│   │   ├── helper_maybe_output.yaml
│   │   ├── helper_always_output.yaml
│   │   ├── loop_call.yaml
│   │   ├── unknown_eval.yaml
│   │   ├── string_model_path.yaml
│   │   └── boto3_s3_stub.yaml
│   └── simplified/
│       ├── image_resize.yaml
│       ├── sentiment_stub.yaml
│       ├── ml_inference_stub.yaml
│       └── storage_proxy_stub.yaml
├── results/
│   └── .gitkeep
└── tests/
    ├── test_cubic_solver.py
    ├── test_symbol_table.py
    ├── test_string_domain.py
    ├── test_stub_semantics.py
    ├── test_output_boundary.py
    ├── test_function_summary.py
    ├── test_cli.py
    └── test_golden_benchmarks.py
```

---

## 6. Implementation Tasks in Detail

### Task 1: Create Python package and project metadata

Implement `pyproject.toml`.

Requirements:

- Python version: `>=3.10`.
- Dependencies:
  - `pyyaml`
  - `pytest`
  - `coverage` optional
  - `psutil` optional for secondary evaluation; avoid hard dependency if possible.
- Expose CLI command:

```toml
[project.scripts]
earlyws = "earlyws.cli:main"
```

Provide standard commands:

```bash
pip install -e .
pytest -q
```

---

### Task 2: Define core data structures in `earlyws/domains.py`

Implement immutable or mostly immutable dataclasses.

Required classes/enums:

```python
@dataclass(frozen=True)
class Unit:
    kind: str       # func, module, external, file, model, s3, url, unknown
    name: str

@dataclass(frozen=True)
class FuncToken:
    name: str       # canonical function name, e.g. app.handler

@dataclass(frozen=True)
class ModuleToken:
    name: str

@dataclass(frozen=True)
class ObjectToken:
    name: str       # e.g. s3-client, file-handle, unknown-object

@dataclass
class AbsVal:
    funcs: TokenSet[FuncToken]
    modules: TokenSet[ModuleToken]
    strings: StringSet
    resources: TokenSet[Unit]
    objects: TokenSet[ObjectToken]

@dataclass
class UnknownReason:
    file: str
    line: int | None
    reason: str
    detail: str

@dataclass
class FunctionSummary:
    function: str
    early_units: set[Unit]
    may_output: bool
    may_return_without_output: bool
    unknowns: list[UnknownReason]
```

Implement finite-set-with-top helpers:

```python
class FiniteSetOrTop[T]:
    is_top: bool
    values: frozenset[T]
    join(other) -> FiniteSetOrTop[T]
    add(value) -> FiniteSetOrTop[T]
```

Use cap-based promotion to top for strings and resources.

Acceptance criteria:

- Unit tests verify join behavior.
- `TOP` joined with anything is `TOP`.
- Finite sets merge by union until cap exceeded.

---

### Task 3: Implement AST loading in `earlyws/ast_loader.py`

Implement functions:

```python
def load_python_file(path: Path) -> ast.Module

def discover_python_files(source: Path) -> list[Path]
```

Requirements:

- If source is a file, parse exactly that file.
- If source is a directory, recursively parse `.py` files excluding:
  - `.venv`
  - `venv`
  - `__pycache__`
  - `.git`
  - `site-packages`
- Use `ast.parse` only. Do not import or execute the target module.
- Preserve filename in each parsed module.
- Return clear syntax errors with file and line information.

Acceptance criteria:

- Parsing malformed Python produces a useful error.
- Static analysis never imports user code.

---

### Task 4: Implement symbol table in `earlyws/symbols.py`

Build a canonical symbol table for modules, functions, imports, and aliases.

Canonical naming:

```text
<module_name>.<function_name>
```

Module name derivation:

- If source is a single file `app.py`, module name is `app`.
- If source is a directory, derive module names from relative paths, e.g. `pkg/app.py` -> `pkg.app`.

Symbol table should contain:

```python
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
    functions: dict[str, FunctionInfo]
    imports: dict[str, str]   # local alias -> canonical module/function
```

Import alias examples:

```python
import json
# local alias json -> module:json

import numpy as np
# local alias np -> module:numpy

from PIL import Image
# local alias Image -> module:PIL.Image or external:PIL.Image

from utils import preprocess as pp
# local alias pp -> func:utils.preprocess if found in project, otherwise external:utils.preprocess
```

Function definitions:

```python
def foo(...): ...
# foo -> func:current_module.foo
```

Global assignments may also create aliases:

```python
f = foo
```

These should be handled by CFA rather than only by symbol table.

Acceptance criteria:

- Correctly resolve `import m as a` and `from m import f as g`.
- Correctly identify locally defined functions.
- External imports should not crash; represent them as external/module tokens.

---

### Task 5: Implement stub loader in `earlyws/stubs.py`

Create `stubs.yaml` with API models.

Initial `stubs.yaml` should include:

```yaml
output_apis:
  - send_output
  - respond
  - flask.Response
  - requests.post
  - boto3.s3.Client.put_object

resource_apis:
  builtins.open:
    kind: file
    path_arg: 0
    returns: file_handle
  pathlib.Path.open:
    kind: file
    receiver_is_path: true
    returns: file_handle
  PIL.Image.open:
    kind: file
    path_arg: 0
    returns: image
  torch.load:
    kind: model
    path_arg: 0
    returns: model
  joblib.load:
    kind: model
    path_arg: 0
    returns: model
  pickle.load:
    kind: model
    path_arg: 0
    returns: object
  requests.get:
    kind: url
    url_arg: 0
    returns: response
  boto3.client:
    kind: object_factory
    service_arg: 0
    returns_by_string:
      s3: boto3.s3.Client
  boto3.s3.Client.get_object:
    kind: s3_read
    bucket_kw: Bucket
    key_kw: Key
    returns: object
  boto3.s3.Client.put_object:
    kind: s3_write_output
    bucket_kw: Bucket
    key_kw: Key
    output: true
```

Implement:

```python
class StubDB:
    def load(path: Path) -> StubDB
    def classify_call(canonical_name: str) -> StubAction | None
```

Support custom output boundaries via CLI:

```bash
earlyws analyze --output-api mypkg.emit --output-api app.send_output ...
```

Acceptance criteria:

- Stubs can identify `open("x")` as a file resource.
- Stubs can identify `send_output(...)` as an output boundary.
- Unknown external APIs are included as `external:<name>` but not treated as output unless configured.

---

### Task 6: Implement CFG builder in `earlyws/cfg.py`

Implement a simple intraprocedural CFG for each function.

Node kinds:

```python
class NodeKind(Enum):
    ENTRY
    EXIT
    STMT
    ASSIGN
    CALL
    RETURN
    IF
    LOOP
    IMPORT
    UNKNOWN
```

Data structure:

```python
@dataclass
class CFGNode:
    id: int
    kind: NodeKind
    ast_node: ast.AST | None
    label: str
    successors: list[int]

@dataclass
class CFG:
    function: str
    nodes: dict[int, CFGNode]
    entry: int
    exit: int
```

CFG construction rules:

- Function entry -> first statement.
- Sequential statement -> next statement.
- `return` -> exit.
- `if test: body else: orelse`:
  - Create condition node.
  - True edge to body entry.
  - False edge to orelse entry, or join if no else.
  - Body and else exits connect to join.
- `while`:
  - Create condition node.
  - True edge to body entry.
  - Body exit back to condition.
  - False edge to after-loop.
- `for`:
  - Approximate like loop with body may execute zero or more times.
- Unsupported compound statement:
  - Create UNKNOWN node.
  - Sequentially continue, unless it is definitely terminating.

Implementation shortcut allowed:

- If a fully explicit CFG is too much, implement a structured transfer over AST blocks with a worklist for loops. However, prefer CFG because the report/presentation can explain the analysis using CFG nodes.

Acceptance criteria:

- CFG generated for simple sequence, if, while, for, return.
- Golden tests can inspect successor structure.
- The analyzer can output a debug CFG in JSON if `--debug-cfg` is passed.

---

### Task 7: Implement cubic-style CFA solver in `earlyws/cfa.py`

Implement general solver for constraints:

```text
t ∈ x
x ⊆ y
t ∈ x => y ⊆ z
```

Data structures:

```python
@dataclass
class ConstraintVar:
    name: str
    sol: set[FuncToken]
    succ: set[str]
    cond: dict[FuncToken, set[tuple[str, str]]]

@dataclass
class CFASolver:
    vars: dict[str, ConstraintVar]
    worklist: deque[tuple[FuncToken, str]]
```

Methods:

```python
def add_token(token: FuncToken, var: str) -> None

def add_edge(src: str, dst: str) -> None

def add_cond(token: FuncToken, guard_var: str, src: str, dst: str) -> None

def propagate() -> None

def solve(constraints: list[Constraint]) -> dict[str, set[FuncToken]]
```

Important behavior:

- `add_token(t, x)` adds token only once and pushes `(t, x)` to worklist.
- `add_edge(x, y)` adds an inclusion edge only once and propagates all tokens currently in `x` to `y`.
- `add_cond(t, x, y, z)`:
  - If `t` already in solution of `x`, add edge `y -> z` immediately.
  - Otherwise store conditional edge under `x.cond[t]`.
- `propagate()` repeatedly handles worklist:
  - For `(t, x)`, activate all conditional constraints guarded by `t ∈ x`.
  - Propagate `t` to all successors.

Constraint generation from AST:

1. Function definition:

```text
func:m.f ∈ [m.f]
```

2. Assignment `x = y`:

```text
[m.scope:y] ⊆ [m.scope:x]
```

3. Assignment `x = module.func`:

If `module.func` resolves to local or external function token:

```text
func:module.func ∈ [m.scope:x]
```

4. Assignment `x = f` where `f` is a known local function:

```text
func:m.f ∈ [m.scope:x]
```

5. Function call `x = callee(arg1, ..., argn)`:

For each possible function token `f` in `[callee]`, create conditional constraints:

```text
f ∈ [callee] => [arg1] ⊆ [f:param1]
f ∈ [callee] => ...
f ∈ [callee] => [f:RET] ⊆ [x]
```

6. Direct call `x = known_func(...)` should still be represented through the same mechanism by adding `known_func` to the callee variable.

7. Calls without assignment should still generate call graph edges and argument propagation; use a dummy result variable if needed.

Call graph output:

```python
call_graph: dict[str, set[str]]
# key: callsite id, e.g. "app.py:12:4"
# value: possible callee canonical names
```

Acceptance criteria:

- Test example where `f = foo; f()` resolves to `foo`.
- Test branch where `f` can be `foo` or `bar` resolves to both.
- Test function returns a function and caller calls it.
- Solver test independent of AST.

---

### Task 8: Implement expression evaluator for abstract values

Create expression evaluation routines used by early analysis:

```python
def eval_expr(expr: ast.AST, state: State, symbols: SymbolTable, stubs: StubDB) -> AbsVal
```

Support:

- `ast.Constant` string/int/bool/None.
- `ast.Name` lookup in state, function table, imports.
- `ast.Attribute`, especially module attributes:
  - `json.loads`
  - `Image.open`
  - `requests.post`
  - `s3.get_object`
- `ast.BinOp` string concatenation with `+`.
- `ast.JoinedStr` optional.
- `ast.Call` delegated to call transfer.
- `ast.Subscript`: unknown unless simple dict constant support is implemented.

State:

```python
@dataclass
class State:
    env: dict[str, AbsVal]
    units: set[Unit]
    unknowns: list[UnknownReason]
```

Join:

```python
join_state(a, b):
    env[var] = join(a.env[var], b.env[var])
    units = a.units ∪ b.units
    unknowns = a.unknowns + b.unknowns deduped
```

Acceptance criteria:

- Constant strings are propagated.
- Unknown strings become `TOP_STR`.
- Function names resolve to function tokens.
- Imported module aliases resolve.

---

### Task 9: Implement output-aware early analysis in `earlyws/early_analysis.py`

This is the core of the project.

#### 9.1 Analyze all functions to summaries

Implement:

```python
class EarlyAnalyzer:
    def analyze(entry: str) -> AnalysisResult
    def compute_summaries() -> dict[str, FunctionSummary]
    def analyze_function(function: str, current_summaries: dict[str, FunctionSummary]) -> FunctionSummary
```

You can compute summaries iteratively:

```python
summaries = initial_summaries(functions)
changed = True
while changed:
    changed = False
    for f in functions:
        new = analyze_function(f, summaries)
        joined = join_summary(summaries[f], new)
        if joined != summaries[f]:
            summaries[f] = joined
            changed = True
```

However, because `may_return_without_output` is not purely monotone in the same direction if initialized incorrectly, use this pragmatic policy:

- For non-recursive functions, analyze directly using existing callee summaries.
- Detect SCCs in the call graph.
- For recursive SCCs, initialize summaries conservatively:
  - `early_units` includes all functions in SCC.
  - `may_output = True` if any output API appears syntactically in SCC, otherwise False.
  - `may_return_without_output = True`.
  - include `unknown:recursive_summary` if precision is uncertain.
- Iterate until early unit sets stop growing.

This is acceptable for the term project because the benchmark suite can include one recursion case and report that recursion is conservative.

#### 9.2 Function summary rules

At function entry:

```text
units includes func:<function>
may_output = False
may_return_without_output = False initially
```

At ordinary statement:

- Evaluate RHS expressions.
- Update state env.
- Add units found from imports, calls, and resource APIs.

At `return`:

- Evaluate returned expression.
- If current function is the entry handler:
  - Treat as output boundary.
  - `may_output = True`.
  - Do not propagate past it.
- If current function is not the entry handler:
  - `may_return_without_output = True`.
  - Add returned expression abstract value to function RET if used.
  - Do not propagate past function exit.

At explicit output API:

- Evaluate arguments.
- Add API unit and resource units.
- `may_output = True`.
- Stop this path.

At helper call:

1. Resolve possible callees using CFA result plus direct symbol resolution.
2. For each possible callee:
   - Add `func:<callee>` or `external:<callee>`.
   - Add callee summary early units if local function.
   - Apply stub if external or configured API.
3. If any callee may return without output, propagate to successor.
4. If all possible callees definitely output and do not return without output, do not propagate to successor.
5. If callee is unknown, add `unknown:unresolved_call`, assume it may return without output, and continue.

At branch:

- Analyze both true and false successors.
- Join states by union.

At loop:

- Use worklist/fixed-point over CFG nodes.
- Since the state domains are finite-height due to caps and top values, the iteration should terminate.
- Treat loop body as may execute zero or more times.

#### 9.3 State lattice

The state can be described informally as:

```text
State = Env × P(Unit) × P(UnknownReason)
Env = Var -> AbsVal
AbsVal = finite-set-or-top product domain
Join = pointwise join for Env, union for Units/Unknowns
```

#### 9.4 Implementation detail: terminal output paths

Do not use a single global boolean `has_output`; that loses path sensitivity.

Instead, only put non-terminated states into successor nodes. When a path reaches output boundary, record units but do not enqueue successors.

For function summary, separately record:

- `may_output`: whether any path reached an output boundary.
- `may_return_without_output`: whether any path reached a non-entry return or function exit without output.

Acceptance criteria:

- `output_boundary.py`: code after handler output excluded.
- `helper_return_not_output.py`: code after helper return included.
- `helper_maybe_output.py`: post-call code included.
- `helper_always_output.py`: post-call code excluded.
- Loops terminate.
- Unknown calls do not crash.

---

## 10. CLI and Result Format

Implement CLI in `earlyws/cli.py`.

Commands:

```bash
earlyws analyze \
  --source benchmarks/crafted/direct_chain.py \
  --entry direct_chain.handler \
  --stubs stubs.yaml \
  --out results/direct_chain.json
```

```bash
earlyws eval \
  --results results/ \
  --expected expected/ \
  --out results/eval_summary.json
```

```bash
earlyws trace \
  --source benchmarks/simplified/ml_inference_stub/app.py \
  --entry app.handler \
  --input-json benchmarks/simplified/ml_inference_stub/input.json \
  --out results/ml_inference_trace.json
```

```bash
earlyws preload-proxy \
  --source benchmarks/simplified/ml_inference_stub/app.py \
  --entry app.handler \
  --hint results/ml_inference_static.json \
  --mode static_hint \
  --runs 10 \
  --out results/ml_inference_preload_proxy.json
```

The `trace` and `preload-proxy` commands are optional but strongly preferred for the secondary evaluation.

### 10.1 JSON analysis result schema

Output JSON should look like:

```json
{
  "entry": "app.handler",
  "source": "benchmarks/crafted/direct_chain.py",
  "early_units": [
    "func:app.handler",
    "func:app.load_model",
    "file:model.pkl"
  ],
  "resources": [
    "file:model.pkl"
  ],
  "call_graph": {
    "app.py:12:4": ["app.load_model"]
  },
  "function_summaries": {
    "app.handler": {
      "early_units": ["func:app.handler", "func:app.load_model"],
      "may_output": true,
      "may_return_without_output": false
    }
  },
  "unknowns": [
    {
      "file": "app.py",
      "line": 31,
      "reason": "dynamic_import",
      "detail": "importlib.import_module is unsupported"
    }
  ],
  "warnings": []
}
```

Acceptance criteria:

- JSON output is stable and sorted for reproducibility.
- CLI exits nonzero on invalid entry function.
- CLI can analyze every benchmark.

---

## 11. Benchmark Suite

Create crafted benchmarks that directly demonstrate analysis features.

### 11.1 `direct_chain.py`

Purpose: direct call chain.

```python
def load_model():
    return open("model.pkl")

def preprocess(x):
    return x

def handler(req):
    m = load_model()
    y = preprocess(req)
    return y
```

Expected early units:

```text
func:direct_chain.handler
func:direct_chain.load_model
func:direct_chain.preprocess
external:builtins.open
file:model.pkl
```

### 11.2 `branch_two_models.py`

Purpose: may analysis over input-dependent branch.

```python
def small():
    return open("small.pkl")

def large():
    return open("large.pkl")

def handler(req):
    if req.use_large:
        m = large()
    else:
        m = small()
    return m
```

Expected: include both models.

### 11.3 `function_value.py`

Purpose: indirect call through function-valued variable.

```python
def a(x):
    return x

def b(x):
    return x

def handler(req):
    if req.flag:
        f = a
    else:
        f = b
    y = f(req)
    return y
```

Expected: call graph at `f(req)` includes both `a` and `b`.

### 11.4 `module_alias.py`

Purpose: import alias and module function call.

```python
import json as js
from PIL import Image as Img

def handler(req):
    x = js.loads(req.body)
    img = Img.open("input.jpg")
    return x
```

Expected:

```text
module:json
external:json.loads
module:PIL.Image
external:PIL.Image.open
file:input.jpg
```

### 11.5 `output_boundary.py`

Purpose: exclude code after first output.

```python
def load():
    return open("early.txt")

def cleanup():
    return open("late.txt")

def handler(req):
    x = load()
    send_output(x)
    cleanup()
```

Expected: include `early.txt`, exclude `late.txt`.

### 11.6 `helper_return_not_output.py`

Purpose: helper return should not be treated as output.

```python
def helper():
    return open("helper.txt")

def late():
    return open("late.txt")

def handler(req):
    x = helper()
    y = late()
    return y
```

Expected: include both `helper.txt` and `late.txt`.

### 11.7 `helper_maybe_output.py`

Purpose: callee may output but may also return without output.

```python
def maybe(flag):
    if flag:
        send_output("done")
    else:
        return 0

def late():
    return open("late.txt")

def handler(req):
    maybe(req.flag)
    x = late()
    return x
```

Expected: include `late.txt`.

### 11.8 `helper_always_output.py`

Purpose: callee always outputs, so code after call is not early.

```python
def always():
    send_output("done")

def late():
    return open("late.txt")

def handler(req):
    always()
    late()
```

Expected: exclude `late.txt`.

### 11.9 `loop_call.py`

Purpose: loop body may execute; include body call.

```python
def step():
    return open("step.txt")

def handler(req):
    for x in req.items:
        step()
    return "ok"
```

Expected: include `step.txt`.

### 11.10 `unknown_eval.py`

Purpose: unsupported dynamic behavior.

```python
def handler(req):
    f = eval(req.name)
    x = f(req)
    return x
```

Expected: include `unknown:eval`, `unknown:unresolved_call`.

### 11.11 `string_model_path.py`

Purpose: string constant propagation.

```python
def handler(req):
    base = "models/"
    name = "resnet.pkl"
    path = base + name
    model = torch.load(path)
    return model
```

Expected: include `model:models/resnet.pkl` and `external:torch.load`.

### 11.12 `boto3_s3_stub.py`

Purpose: resource API stub.

```python
import boto3

def handler(req):
    s3 = boto3.client("s3")
    obj = s3.get_object(Bucket="mybucket", Key="input.txt")
    return obj
```

Expected:

```text
external:boto3.client
external:boto3.s3.Client.get_object
s3:mybucket/input.txt
```

---

## 12. Expected Label Files

Create YAML labels with this schema:

```yaml
benchmark: branch_two_models.py
entry: branch_two_models.handler
expected:
  early_units:
    - func:branch_two_models.handler
    - func:branch_two_models.small
    - func:branch_two_models.large
    - external:builtins.open
    - file:small.pkl
    - file:large.pkl
allow_extra_prefixes:
  - module:
  - external:
notes:
  - "Both model paths are expected because req.use_large is input-dependent."
```

For strict crafted tests, avoid too many `allow_extra_prefixes`. The precision/recall evaluation should support both exact and relaxed modes:

- Exact mode: every predicted unit not in expected is false positive.
- Relaxed mode: expected YAML can allow specified prefixes to avoid penalizing harmless module units.

---

## 13. Primary Evaluation

Implement `earlyws/eval.py`.

Metrics:

```text
TP = |predicted ∩ expected|
FP = |predicted - expected|
FN = |expected - predicted|
precision = TP / (TP + FP), defined as 1.0 if predicted is empty and expected is empty
recall = TP / (TP + FN), defined as 1.0 if expected is empty
F1 = 2PR / (P + R), defined as 0 if P+R=0
unknown_count = number of unknown units/reasons
```

Output per-benchmark and aggregate table:

```json
{
  "benchmarks": {
    "direct_chain": {
      "precision": 1.0,
      "recall": 1.0,
      "tp": 5,
      "fp": 0,
      "fn": 0,
      "unknown_count": 0
    }
  },
  "macro_avg": {
    "precision": 0.93,
    "recall": 0.98,
    "f1": 0.95
  }
}
```

Also generate a Markdown table:

```text
| Benchmark | Precision | Recall | F1 | Unknowns |
```

Acceptance criteria:

- `earlyws eval` works on all result JSON files.
- Evaluation can be run in CI or by `pytest`.

---

## 14. Secondary Evaluation: Local Proxy Only

Because this project will not run in a security/confidential environment, implement a lightweight secondary evaluation that approximates preload utility.

Two possible modes are acceptable. Implement at least one. Prefer implementing both if time permits.

### 14.1 Dynamic early trace comparison

Implement `earlyws/dynamic_trace.py`.

Goal: collect concrete functions/modules touched before first output for a given input.

Approach:

- Use `sys.setprofile` or `sys.settrace`.
- Monkeypatch configured output APIs such as `send_output` to raise a private `FirstOutput` exception.
- For handler return, wrap the handler invocation and stop when it returns.
- Record Python function calls whose file path is inside benchmark source directory.
- Record imported modules loaded before output if possible via `sys.modules` snapshot before/after.

Caution:

- This is dynamic evaluation and executes benchmark code. Only run on trusted local benchmarks.
- Do not use this in static analysis path.

Output:

```json
{
  "entry": "app.handler",
  "input": "input.json",
  "dynamic_units_before_output": [
    "func:app.handler",
    "func:app.load_model"
  ]
}
```

Compare dynamic trace to static predicted set:

```text
coverage_of_dynamic = |static ∩ dynamic| / |dynamic|
static_extra_ratio = |static - dynamic| / |static|
```

Interpretation:

- High dynamic coverage indicates static hints cover observed early behavior.
- Static extras are expected because static analysis is conservative and covers multiple paths.

### 14.2 Preload proxy experiment

Implement `earlyws/preload_proxy.py`.

Goal: approximate whether static hints can reduce early loading stalls without snapshot restore.

Modes:

```text
no_hint: run handler directly.
static_hint: before running handler, read files/modules predicted by static analysis.
dynamic_oracle_hint: optional; use dynamic trace from a previous run as an oracle hint.
```

Preload behavior:

- For `file:<path>` and `model:<path>`, open and read the file into memory before invocation.
- For `module:<module>` and `external:<module.func>`, try to resolve the module origin using `importlib.util.find_spec(module)` and read the `.py` or `.pyc` file if available. Do not import modules solely for preloading unless benchmark dependencies are safe.
- For `s3:` and `url:`, do not perform network. Treat as non-preloadable and report skipped.

Measurement:

- Use `time.perf_counter_ns()` for time-to-first-output.
- Use `resource.getrusage(resource.RUSAGE_SELF)` to collect:
  - `ru_minflt`
  - `ru_majflt`
- Run multiple times, e.g. 10 or 30.
- Report median and mean.

Output:

```json
{
  "benchmark": "ml_inference_stub",
  "mode": "static_hint",
  "runs": 10,
  "median_time_to_output_ms": 3.2,
  "mean_time_to_output_ms": 3.5,
  "median_minor_fault_delta": 14,
  "median_major_fault_delta": 0,
  "preloaded_files": ["models/resnet.pkl"],
  "skipped_units": ["s3:mybucket/input.txt"]
}
```

Important: Do not claim this is a real confidential snapshot restore evaluation. In README and report, call it a **local preload proxy**.

Acceptance criteria:

- Runs on simplified benchmarks without security environment.
- Produces a small table comparing `no_hint` and `static_hint`.
- Handles missing files gracefully.

---

## 15. Tests

Implement tests using `pytest`.

### 15.1 `test_cubic_solver.py`

Test cases:

1. Token propagation through edge.
2. Edge added after token.
3. Conditional edge active immediately when guard token exists.
4. Conditional edge stored first, then activated later.
5. No duplicate worklist explosion.

### 15.2 `test_symbol_table.py`

Test cases:

1. Direct function definition.
2. `import json as js`.
3. `from PIL import Image as Img`.
4. Local module import resolution.

### 15.3 `test_string_domain.py`

Test cases:

1. Literal string.
2. String concatenation.
3. Unknown string -> top.
4. Cap overflow -> top.

### 15.4 `test_stub_semantics.py`

Test cases:

1. `open("x.txt")` -> `file:x.txt`.
2. `torch.load("m.pkl")` -> `model:m.pkl`.
3. `send_output(x)` -> output boundary.
4. `boto3.client("s3").get_object(...)` if object modeling is implemented.

### 15.5 `test_output_boundary.py`

Test cases:

1. Handler return stops propagation.
2. Helper return does not stop caller.
3. Explicit output API stops current path.

### 15.6 `test_function_summary.py`

Test cases:

1. Helper always outputs -> no return without output.
2. Helper maybe outputs -> may return without output.
3. Helper never outputs -> may return without output.

### 15.7 `test_golden_benchmarks.py`

For each crafted benchmark:

- Run analyzer.
- Compare expected labels.
- Require recall 1.0 for expected units.
- Precision may be allowed below 1.0 for unknown or module extras, but exact crafted tests should aim for high precision.

Suggested threshold:

```text
crafted macro recall >= 0.95
crafted macro precision >= 0.80
```

Prefer exact expected labels so the analyzer can get close to 1.0/1.0 on crafted cases.

---

## 16. README Requirements

Write a README with these sections:

1. Problem statement.
2. Why profiling-based working-set recording is not ideal in the motivating confidential setting.
3. What the analyzer predicts.
4. Supported Python subset.
5. Analysis design:
   - Python-aware CFA.
   - Output-aware forward may reachability.
   - Function summaries.
   - String/resource domain.
   - Serverless API stubs.
6. Domain-specific modifications relative to generic control-flow/dataflow analysis.
7. How to run:

```bash
pip install -e .
pytest -q
earlyws analyze --source benchmarks/crafted/direct_chain.py --entry direct_chain.handler --out results/direct_chain.json
earlyws eval --results results --expected expected --out results/eval_summary.json
```

8. How to run secondary evaluation, if implemented.
9. Limitations.
10. Example output.

---

## 17. Report/Presentation Support Files

Create `results/summary.md` or generate it via CLI.

It should include:

### 17.1 Primary evaluation table

```text
| Benchmark | Precision | Recall | F1 | Unknowns | Notes |
```

### 17.2 Secondary evaluation table

```text
| Benchmark | Mode | Median TTF Output (ms) | Minor Faults | Major Faults |
```

### 17.3 Design summary

A concise text block:

```text
The implementation adapts lecture-style control-flow analysis by using Python functions and imported API functions as abstract tokens. It further adapts forward may dataflow analysis by making propagation output-boundary-aware: states that have already produced the first externally visible output are not propagated. Function summaries record early units, whether a callee may output, and whether it may return without output. A small string/resource domain recovers file/model/S3 hints from common serverless APIs.
```

This text can be reused in slides.

---

## 18. Acceptance Criteria

The final repository should satisfy all of the following:

1. `pip install -e .` succeeds.
2. `pytest -q` succeeds.
3. `earlyws analyze` works on every crafted benchmark.
4. `earlyws eval` reports precision/recall for every benchmark.
5. The analyzer reports:
   - early units,
   - resources,
   - call graph,
   - function summaries,
   - unknowns/warnings.
6. The analyzer does not execute target code during static analysis.
7. Unsupported Python features are reported as unknown instead of causing crashes.
8. The output-boundary behavior is demonstrated by tests:
   - handler return/output API stops propagation,
   - helper return does not stop caller,
   - maybe-output helper allows post-call code,
   - always-output helper excludes post-call code.
9. At least 10 crafted benchmarks and at least 3 simplified workloads exist.
10. README explains domain-specific adaptations.
11. If secondary evaluation is implemented, it is clearly labeled as local proxy evaluation, not real confidential snapshot restore.

---

## 19. Implementation Order

Follow this order strictly:

1. Create project skeleton and `pyproject.toml`.
2. Implement domain classes and unit tests.
3. Implement AST loader and symbol table.
4. Implement stub loader and basic stubs.
5. Implement cubic CFA solver and unit tests.
6. Implement simple CFG builder.
7. Implement abstract expression evaluator.
8. Implement early output-aware analysis for straight-line code.
9. Extend early analysis to `if`.
10. Extend early analysis to loops using worklist/fixed-point.
11. Add function summaries and interprocedural calls.
12. Add output-boundary handling.
13. Add string/resource domain integration.
14. Add benchmark files and expected labels.
15. Add CLI `analyze` and JSON output.
16. Add primary `eval` command.
17. Add golden benchmark tests.
18. Add optional dynamic trace.
19. Add optional preload proxy.
20. Write README and result summary.

Do not begin optional dynamic/preload work until the primary static analyzer and tests pass.

---

## 20. Practical Implementation Hints

### 20.1 Simpler alternative to full interprocedural CFA

If full call/return value propagation is too time-consuming, implement a simpler two-level solution:

1. CFA resolves possible callees only.
2. Early analysis uses these possible callees to add function summaries.
3. Return values are only modeled for simple string/resource handles.

This is acceptable if documented.

### 20.2 Object methods

For object methods such as:

```python
s3 = boto3.client("s3")
s3.get_object(Bucket="b", Key="k")
```

A practical object model is enough:

```text
boto3.client("s3") returns object token boto3.s3.Client
s3 variable stores object token boto3.s3.Client
s3.get_object resolves to boto3.s3.Client.get_object
```

No full object-oriented analysis is required.

### 20.3 Imports

Do not try to inspect arbitrary installed packages. Treat external imports as stubs or external function/module units.

### 20.4 Precision vs. recall

The primary objective is conservative recall for the supported subset. Prefer including an unknown or extra unit over missing an expected early unit. But avoid trivially returning every function/module, because precision matters for the evaluation.

### 20.5 Error handling

All errors should include:

- file path,
- line number if available,
- reason,
- detail.

---

## 21. Final Response Expected from the Coding Agent

When done, the coding agent should report:

1. Files created/modified.
2. How to install and run.
3. Test results.
4. Example analyzer output.
5. Primary evaluation table.
6. Whether secondary evaluation was implemented.
7. Known limitations.

The agent should not claim full soundness for all Python. It should state soundness/conservativeness only for the supported subset and explicitly report unsupported features as unknown.
