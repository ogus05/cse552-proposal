# Implementation Details

이 문서는 현재 저장소에 구현된 내용을 파일/기능 단위로 정리한 구현 보고서입니다.

프로젝트는 두 부분으로 구성되어 있습니다.

1. `earlyws`: Python serverless handler를 정적으로 분석해서 첫 외부 출력 전까지 필요할 수 있는 logical early working-set unit을 예측합니다.
2. `firecracker_eval`: `earlyws`의 정적 분석 결과를 guest-side prewarm manifest로 변환하고, 로컬 Firecracker snapshot/restore proxy 실험에 연결합니다.

중요한 범위 제한:

- SEV-SNP, confidential execution, attestation, encrypted memory는 구현하지 않았습니다.
- Firecracker page-level preload도 구현하지 않았습니다.
- Firecracker 평가는 non-confidential local proxy experiment입니다.
- Firecracker는 secondary case study이고, main contribution은 static analysis입니다.

---

## 1. Project Setup

### `pyproject.toml`

역할:

- Python package metadata 정의
- Python 요구 버전: `>=3.10`
- dependency:
  - `pyyaml`
  - dev optional: `pytest`, `coverage`
  - proxy optional: `psutil`
- CLI entry point:

```toml
[project.scripts]
earlyws = "earlyws.cli:main"
```

처음 `AGENTS.md`에는 Python `>=3.11` 요구가 있었지만, 현재 환경이 Ubuntu 20.04이고 Python 3.10 기반이라 `AGENTS.md`와 `pyproject.toml`을 Python `>=3.10`으로 맞췄습니다.

### `.gitignore`

역할:

- virtualenv, pycache, pytest cache, egg-info 제외
- generated result JSON 제외
- Firecracker upstream clone 제외
- Firecracker work directory 제외

주요 항목:

```gitignore
.venv/
__pycache__/
.pytest_cache/
earlyws.egg-info/
results/*.json
/firecracker/
/firecracker_eval/work/
!/firecracker_eval/work/.gitkeep
/results/firecracker_*.json
/results/firecracker_*.md
```

---

## 2. Static Analyzer Package: `earlyws/`

### `earlyws/domains.py`

핵심 abstract domain과 result data structure를 구현했습니다.

주요 클래스:

- `Unit`
  - 분석 결과 unit
  - 예:
    - `func:app.handler`
    - `module:json`
    - `external:builtins.open`
    - `file:model.pkl`
    - `model:data/model.pkl`
    - `s3:bucket/key`
    - `unknown:eval`

- `FuncToken`
  - 함수 abstract token
  - 예: `FuncToken("direct_chain.load_model")`

- `ModuleToken`
  - module abstract token
  - 예: `ModuleToken("json")`

- `ObjectToken`
  - object abstract token
  - 예: `ObjectToken("boto3.s3.Client")`

- `FiniteSetOrTop`
  - finite set 또는 TOP을 표현하는 lattice helper
  - set 크기가 cap을 넘으면 TOP으로 승격
  - string/resource/function/module/object set에 재사용

- `AbsVal`
  - expression abstract value
  - 포함 필드:
    - `funcs`
    - `modules`
    - `strings`
    - `resources`
    - `objects`

- `UnknownReason`
  - unsupported behavior 기록
  - file, line, reason, detail 포함

- `FunctionSummary`
  - interprocedural summary
  - 포함 필드:
    - `early_units`
    - `may_output`
    - `may_return_without_output`
    - `unknowns`
    - `return_value`

구현한 domain behavior:

- finite set join
- TOP absorbing join
- cap overflow -> TOP
- string concatenation helper `concat_strings`
- stable sorted output helper `unit_strings`
- unknown deduplication

---

### `earlyws/ast_loader.py`

대상 Python 코드를 import하지 않고 AST로만 로드합니다.

구현 함수:

- `load_python_file(path: Path) -> ast.Module`
  - `ast.parse` 사용
  - target module import/execution 없음
  - syntax error에 file/line 포함

- `discover_python_files(source: Path) -> list[Path]`
  - source가 file이면 해당 `.py`만 반환
  - source가 directory이면 recursive discovery
  - 제외 디렉터리:
    - `.venv`
    - `venv`
    - `__pycache__`
    - `.git`
    - `site-packages`

정적 분석 경로에서 benchmark/user code를 실행하지 않는다는 요구사항을 이 파일에서 보장합니다.

---

### `earlyws/symbols.py`

프로젝트 내부 module/function/import symbol table을 구축합니다.

주요 dataclass:

- `FunctionInfo`
  - canonical function name
  - module name
  - filename
  - AST node
  - params
  - lineno

- `ModuleInfo`
  - module name
  - filename
  - AST module
  - module-local functions
  - import aliases

- `SymbolTable`
  - all modules
  - all functions

구현한 naming:

- single file `app.py` -> module `app`
- directory source에서 `pkg/app.py` -> module `pkg.app`
- `__init__.py` 처리

지원하는 import alias:

- `import json as js` -> `js = module:json`
- `import boto3` -> `boto3 = module:boto3`
- `from PIL import Image as Img` -> `Img = module:PIL.Image`
- `from utils import preprocess as pp`
  - project-local function이면 `func:utils.preprocess`
  - 아니면 module/external style로 보존

---

### `earlyws/stubs.py`

`stubs.yaml`을 읽어 외부 API semantics를 제공합니다.

주요 클래스:

- `StubAction`
  - API kind
  - output 여부
  - argument index
  - keyword argument
  - return object/resource 정보

- `StubDB`
  - `output_apis`
  - `resource_apis`
  - `classify_call(canonical_name)`
  - `is_output(canonical_name)`

지원하는 stub 종류:

- file resource:
  - `builtins.open`
  - `pathlib.Path.open`
  - `PIL.Image.open`

- model resource:
  - `torch.load`
  - `joblib.load`
  - `pickle.load`

- URL:
  - `requests.get`

- S3:
  - `boto3.client("s3")` -> object token `boto3.s3.Client`
  - `boto3.s3.Client.get_object` -> `s3:<bucket>/<key>`
  - `boto3.s3.Client.put_object` -> output boundary + S3 write unit

- output APIs:
  - `send_output`
  - `respond`
  - `flask.Response`
  - `requests.post`
  - `boto3.s3.Client.put_object`
  - `azure.functions.HttpResponse`

- chameleon support:
  - `chameleon.PageTemplate`
  - `chameleon.PageTemplate.render`

---

### `stubs.yaml`

외부 API 모델 정의 파일입니다.

예:

```yaml
resource_apis:
  builtins.open:
    kind: file
    path_arg: 0
    returns: file_handle
  torch.load:
    kind: model
    path_arg: 0
    returns: model
  boto3.client:
    kind: object_factory
    service_arg: 0
    returns_by_string:
      s3: boto3.s3.Client
```

이 파일을 수정하면 analyzer 코드를 바꾸지 않고 API semantics를 확장할 수 있습니다.

---

### `earlyws/cfa.py`

함수 값 흐름을 해결하기 위한 cubic-style set constraint solver를 구현했습니다.

지원 constraint:

- token inclusion:

```text
t in x
```

- inclusion edge:

```text
x subset y
```

- conditional inclusion:

```text
t in x => y subset z
```

주요 클래스:

- `ConstraintVar`
- `TokenConstraint`
- `EdgeConstraint`
- `ConditionalConstraint`
- `CFASolver`
- `CFAExtractor`
- `CFAResult`

solver behavior:

- token이 새로 들어오면 worklist에 추가
- edge가 새로 생기면 기존 token 즉시 전파
- conditional edge는 guard token이 이미 있으면 즉시 활성화
- guard token이 나중에 들어오면 그때 edge 활성화
- duplicate token/edge로 worklist가 폭발하지 않도록 set 사용

AST 기반 CFA extraction:

- function definition -> function token
- `f = foo`
- `f = module.func`
- `x = f(...)`
- direct call도 callee variable을 통해 표현
- call graph 생성

제한:

- full Python call/return semantics는 구현하지 않고, supported subset에 필요한 수준으로 callee resolution에 집중했습니다.

---

### `earlyws/cfg.py`

간단한 intraprocedural CFG builder입니다.

지원 node kind:

- `ENTRY`
- `EXIT`
- `STMT`
- `ASSIGN`
- `CALL`
- `RETURN`
- `IF`
- `LOOP`
- `IMPORT`
- `UNKNOWN`

구현:

- sequential statement edge
- `return` -> exit
- `if` true/false branch + join
- `for`/`while` loop approximation
- unsupported compound statement -> `UNKNOWN`

CLI `--debug-cfg`에서 JSONable CFG를 출력할 수 있습니다.

실제 early analysis는 structured AST transfer 중심으로 구현했지만, CFG는 debug/report/test용으로 유지합니다.

---

### `earlyws/early_analysis.py`

프로젝트 핵심 정적 분석기입니다.

주요 클래스:

- `State`
  - local env
  - accumulated units
  - unknowns

- `AnalysisResult`
  - entry
  - source
  - early units
  - resources
  - call graph
  - function summaries
  - unknowns
  - warnings

- `EarlyAnalyzer`
  - symbol table 생성
  - CFA 실행
  - module global environment 구성
  - function summary 계산
  - entry handler 분석

분석 semantics:

1. Entry handler에서 시작합니다.
2. statement를 forward may 방식으로 분석합니다.
3. branch는 union join합니다.
4. loop body는 may execute로 보수적으로 포함합니다.
5. handler return은 외부 output boundary로 취급합니다.
6. helper return은 output이 아니라 caller로 돌아가는 것으로 취급합니다.
7. explicit output API call은 output boundary입니다.
8. output boundary 이후의 path는 successor로 전파하지 않습니다.

지원 expression:

- string constant
- name lookup
- module/function alias lookup
- attribute call
- string `+` concatenation
- simple f-string constant pieces
- call expression transfer
- object method resolution for stubbed objects

지원 call behavior:

- local function call:
  - callee function unit 추가
  - callee summary early units 추가
  - callee가 output할 수 있으면 `may_output`
  - callee가 output 없이 return 가능하면 caller 후속 statement 계속 분석
  - callee가 항상 output이면 후속 statement 중단

- external/stub call:
  - `external:<api>` unit 추가
  - resource unit 추가
  - object factory return 처리
  - output API면 path 중단

unsupported behavior:

- `eval`
- `exec`
- `__import__`
- `importlib.import_module`
- reflection calls
- unsupported assignment
- nested function
- unsupported statement

이 경우:

```text
unknown:<reason>
```

unit과 `UnknownReason`이 결과에 들어갑니다.

---

### `earlyws/eval.py`

분석 결과 JSON과 expected YAML을 비교합니다.

metric:

- TP
- FP
- FN
- precision
- recall
- F1
- unknown_count

지원:

- exact comparison
- expected label의 `allow_extra_prefixes`를 통한 relaxed comparison
- aggregate macro average
- JSON summary 출력
- Markdown summary 출력

---

### `earlyws/report.py`

작은 report utility입니다.

구현:

- stable JSON write
- JSON read
- Markdown table generation

---

### `earlyws/dynamic_trace.py`

선택 기능입니다.

trusted local benchmark를 실제 실행하면서 first output 전 함수 호출을 동적으로 기록합니다.

구현:

- `sys.setprofile`
- source directory 내부 함수 call 기록
- handler return까지 실행
- target source directory를 임시로 `sys.path`에 추가

주의:

- 정적 분석 경로에서는 사용하지 않습니다.
- trusted local benchmark에서만 실행해야 합니다.

---

### `earlyws/preload_proxy.py`

선택 기능입니다.

static hint JSON에 있는 unit을 이용해 local preloading proxy를 수행합니다.

구현:

- `file:<path>`와 `model:<path>`를 읽음
- `module:<module>`/`external:<module.func>`는 module origin 파일을 찾아 읽으려고 시도
- `s3:`/`url:`은 network를 수행하지 않고 skipped 처리
- time/fault proxy metric 출력

이 기능도 Firecracker와 별개인 local proxy입니다.

---

### `earlyws/cli.py`

전체 CLI entry point입니다.

구현된 command:

```text
earlyws analyze
earlyws eval
earlyws trace
earlyws preload-proxy
earlyws manifest
earlyws firecracker-check
earlyws firecracker-eval
```

기존 static analyzer command:

```bash
earlyws analyze \
  --source benchmarks/crafted/direct_chain.py \
  --entry direct_chain.handler \
  --stubs stubs.yaml \
  --out results/direct_chain.json
```

Firecracker manifest command:

```bash
earlyws manifest \
  --analysis results/ml_inference_static.json \
  --app-root /srv/app \
  --out results/ml_inference_manifest.json
```

Firecracker host check:

```bash
earlyws firecracker-check --config firecracker_eval/config.yaml
```

Firecracker proxy evaluation:

```bash
earlyws firecracker-eval \
  --config firecracker_eval/config.yaml \
  --modes baseline_ready,static_prewarm \
  --trials 3
```

---

## 3. Benchmarks And Expected Labels

### `benchmarks/crafted/`

12개 crafted benchmark를 구현했습니다.

| File | Purpose |
| --- | --- |
| `direct_chain.py` | direct function call chain |
| `branch_two_models.py` | branch may-analysis over two model files |
| `function_value.py` | function-valued variable and indirect call |
| `module_alias.py` | import alias and module function call |
| `output_boundary.py` | explicit output boundary excludes later code |
| `helper_return_not_output.py` | helper return does not stop caller |
| `helper_maybe_output.py` | callee may output but may return without output |
| `helper_always_output.py` | callee always outputs, post-call code excluded |
| `loop_call.py` | loop body may execute |
| `unknown_eval.py` | unsupported eval and unresolved call |
| `string_model_path.py` | string constant propagation to model path |
| `boto3_s3_stub.py` | boto3 object model and S3 resource |

### `expected/crafted/`

각 crafted benchmark의 expected early units를 YAML로 작성했습니다.

예:

```yaml
benchmark: direct_chain.py
entry: direct_chain.handler
expected:
  early_units:
    - func:direct_chain.handler
    - func:direct_chain.load_model
    - func:direct_chain.preprocess
    - external:builtins.open
    - file:model.pkl
```

### `benchmarks/simplified/`

4개 simplified workload를 구현했습니다.

| Directory | Purpose |
| --- | --- |
| `image_resize/` | image file loading through PIL stub |
| `sentiment_stub/` | file open + pickle load |
| `ml_inference_stub/` | torch.load model inference shape |
| `storage_proxy_stub/` | boto3 S3 get/put output boundary |

`ml_inference_stub`에는 local fake `torch.py`도 추가했습니다. Firecracker guest 내부에서 외부 dependency 없이 `torch.load` 형태를 실행하기 위한 것입니다.

---

## 4. Tests

총 33개 pytest가 통과합니다.

실행:

```bash
.venv/bin/pytest -q
```

결과:

```text
33 passed
```

테스트 파일:

- `tests/test_cubic_solver.py`
  - CFA solver token/edge/conditional propagation

- `tests/test_symbol_table.py`
  - function definition
  - import alias
  - local module import resolution

- `tests/test_string_domain.py`
  - string join
  - string concatenation
  - TOP join
  - cap overflow

- `tests/test_stub_semantics.py`
  - open file resource
  - torch model resource
  - send_output output boundary
  - boto3 S3 object model

- `tests/test_output_boundary.py`
  - handler output stops propagation
  - helper return does not stop caller
  - explicit output API stops path

- `tests/test_function_summary.py`
  - always-output helper
  - maybe-output helper
  - never-output helper

- `tests/test_cli.py`
  - analyze command writes JSON
  - invalid entry exits nonzero

- `tests/test_golden_benchmarks.py`
  - crafted benchmarks expected labels
  - recall threshold
  - precision threshold

Firecracker extension tests:

- `tests/test_firecracker_source.py`
  - mock binary lookup
  - missing git metadata handling
  - metadata fields

- `tests/test_manifest_export.py`
  - output API exclusion
  - file/model guest path mapping
  - unknown unit preservation

- `tests/test_proc_stat_parser.py`
  - `/proc/<pid>/stat` parsing when process name contains spaces/parentheses

- `tests/test_config_loading.py`
  - config loading
  - path resolution relative to project root

---

## 5. Static Analysis Results

Generated result files include:

- `results/direct_chain.json`
- `results/branch_two_models.json`
- `results/function_value.json`
- `results/module_alias.json`
- `results/output_boundary.json`
- `results/helper_return_not_output.json`
- `results/helper_maybe_output.json`
- `results/helper_always_output.json`
- `results/loop_call.json`
- `results/unknown_eval.json`
- `results/string_model_path.json`
- `results/boto3_s3_stub.json`
- `results/eval_summary.json`
- `results/simplified_eval_summary.json`

Crafted suite result:

```text
precision: 1.0
recall: 1.0
F1: 1.0
```

Simplified suite result:

```text
precision: 1.0
recall: 1.0
F1: 1.0
```

`unknown_eval` intentionally reports unsupported dynamic behavior:

```text
unknown:eval
unknown:unresolved_call
```

---

## 6. Chameleon Workload

The project also analyzes the local `serverless-faas-workbench` chameleon benchmark.

Analyzed file:

```text
serverless-faas-workbench/aws/cpu-memory/chameleon/lambda_function.py
```

Entry:

```text
lambda_function.lambda_handler
```

Result:

```text
results/chameleon_aws.json
```

Observed early units include:

```text
external:chameleon.PageTemplate
external:chameleon.PageTemplate.render
external:json.dumps
external:range
external:time.time
func:lambda_function.lambda_handler
module:chameleon.PageTemplate
module:json
module:time.time
unknown:unsupported_assignment
```

The `unknown:unsupported_assignment` comes from:

```python
data[str(i)] = i
```

This is subscript assignment, which is outside the currently supported subset. The analyzer reports it as unknown and continues.

---

## 7. Firecracker Evaluation Package: `firecracker_eval/`

The Firecracker extension connects static logical working-set hints to a locally built Firecracker binary.

It does not modify the Firecracker source tree.

It does not implement confidential execution.

It does not implement page-level preload.

It implements guest-side pre-snapshot prewarming.

---

### `firecracker_eval/config.example.yaml`

Example config for the Firecracker evaluation.

Important sections:

- `firecracker`
  - source tree
  - binary path
  - API socket dir
  - log level
  - PCI option

- `vm`
  - kernel image
  - rootfs
  - vCPU count
  - memory size
  - boot args

- `network`
  - TAP name
  - host IP
  - guest IP
  - guest HTTP port

- `app`
  - guest app root
  - guest earlyws root
  - handler name
  - invoke event
  - timeout

- `analysis`
  - source handler
  - entry
  - stubs
  - analysis JSON
  - manifest JSON

- `snapshots`
  - snapshot base directory

- `trials`
  - trial count
  - modes

- `metrics`
  - output JSON/Markdown

Important implementation note:

The API socket directory was changed to:

```yaml
api_socket_dir: /tmp/earlyws_fc_sockets
```

Reason:

Firecracker Unix socket paths have a length limit. The project path is long, so the original workspace socket path caused:

```text
path must be shorter than SUN_LEN
```

Using `/tmp/earlyws_fc_sockets` fixes that.

---

### `firecracker_eval/src/fc_source.py`

Firecracker source-tree helper.

Implemented:

- `FirecrackerSource`
  - `source_dir`
  - `binary_path`
  - `jailer_path`
  - `build_profile`
  - `libc`

Methods:

- `validate_source_tree()`
  - checks source dir exists
  - checks `.git` or `tools/devtool`
  - checks `tools/devtool` exists and is executable

- `git_commit()`
  - runs `git -C <source_dir> rev-parse HEAD`

- `git_describe()`
  - runs `git -C <source_dir> describe --tags --always --dirty`

- `locate_binary()`
  - uses explicit binary if supplied
  - checks common cargo target paths:
    - musl debug
    - gnu debug
    - musl release
    - gnu release
  - recursive fallback under `build/cargo_target`

- `locate_jailer()`
  - same logic for `jailer`

- `version()`
  - runs `<firecracker> --version`

- `binary_sha256()`
  - computes SHA-256 of binary

- `metadata()`
  - returns source dir, binary path, git commit, git describe, version, sha256

Actual detected Firecracker:

```text
firecracker/build/cargo_target/x86_64-unknown-linux-musl/debug/firecracker
```

Detected version:

```text
Firecracker v1.16.0-dev
```

---

### `firecracker_eval/src/manifest.py`

Converts `earlyws analyze` JSON into guest prewarm manifest.

Command:

```bash
earlyws manifest \
  --analysis results/ml_inference_static.json \
  --app-root /srv/app \
  --out results/ml_inference_manifest.json
```

Manifest schema:

```json
{
  "schema_version": 1,
  "modules": [],
  "files": [],
  "models": [],
  "urls": [],
  "s3": [],
  "excluded_units": [],
  "unknown_units": [],
  "notes": []
}
```

Rules:

- `module:<name>` -> `modules`
- `file:<relative>` -> `/srv/app/<relative>`
- `model:<relative>` -> `/srv/app/<relative>`
- `url:<url>` -> `urls`
- `s3:<bucket/key>` -> `s3`
- output APIs are excluded
- unknown path/resource stays in `unknown_units`

Output APIs excluded:

- `external:requests.post`
- `external:boto3.s3.Client.put_object`
- `external:send_output`
- `external:respond`
- `external:flask.Response`
- `external:azure.functions.HttpResponse`

Actual generated manifest for `ml_inference_stub`:

```json
{
  "modules": ["torch"],
  "models": ["/srv/app/data/model.pkl"],
  "files": [],
  "excluded_units": [],
  "unknown_units": []
}
```

---

### `firecracker_eval/src/metrics.py`

Host-side process fault and summary metric helpers.

Implemented:

- `parse_proc_stat(text)`
  - parses `/proc/<pid>/stat`
  - handles process names containing spaces or parentheses
  - extracts:
    - minflt: field 10
    - majflt: field 12

- `read_proc_faults(pid)`
  - reads `/proc/<pid>/stat`

- `summarize_trials(trials)`
  - median resume-to-output time
  - median invoke-to-output time
  - median minflt delta
  - median majflt delta
  - success rate

---

### `firecracker_eval/src/api_client.py`

Firecracker API client using `curl --unix-socket`.

Reason:

Avoids adding extra Python HTTP-over-Unix-socket dependencies.

Implemented methods:

- `put(path, payload)`
- `patch(path, payload)`
- `get(path)`

Supported Firecracker API operations used by orchestrator:

- `PUT /logger`
- `PUT /machine-config`
- `PUT /boot-source`
- `PUT /drives/rootfs`
- `PUT /network-interfaces/eth0`
- `PUT /actions`
- `PATCH /vm`
- `PUT /snapshot/create`
- `PUT /snapshot/load`

Snapshot load payload helper:

```python
snapshot_load_payload(
    snapshot_path,
    mem_file_path,
    resume_vm=False,
    network_overrides=[...]
)
```

Uses File memory backend:

```json
"mem_backend": {
  "backend_type": "File",
  "backend_path": "..."
}
```

No UFFD implementation.

---

### `firecracker_eval/src/orchestrator.py`

Firecracker process manager, config loader, host check, and evaluation runner.

Implemented:

#### `FirecrackerProcess`

Methods:

- `start()`
  - starts:

```bash
<firecracker-binary> --api-sock <socket>
```

  - optional `--enable-pci`
  - preserves logs

- `wait_for_socket(timeout)`
  - waits for API socket
  - detects early Firecracker process exit

- `pid()`
  - returns process PID

- `stop()`
  - terminate
  - kill fallback
  - socket cleanup

#### `load_config(path)`

- loads YAML
- resolves path fields relative to project root

#### `firecracker_check(config_path)`

Checks:

- `/dev/kvm` exists
- `/dev/kvm` readable/writable
- Firecracker source tree exists
- Firecracker binary locatable
- `firecracker --version` works
- kernel image exists
- rootfs exists
- required tools:
  - `curl`
  - `jq`
  - `ip`
  - `python3`
  - `iptables` or `nft`
- TAP exists if network is enabled

The check was improved after a real run showed TAP absence caused Firecracker network setup failure.

#### `run_firecracker_eval(...)`

High-level flow:

1. Load config.
2. Validate Firecracker source.
3. Locate Firecracker binary.
4. Record Firecracker metadata.
5. Run `earlyws analyze` if analysis JSON is missing or forced.
6. Run `earlyws manifest` if manifest is missing or forced.
7. For each mode:
   - create base VM
   - wait for guest `/ready`
   - optionally run `/prewarm`
   - pause VM
   - create full snapshot
   - stop base Firecracker
   - for each trial:
     - start fresh Firecracker
     - load snapshot
     - resume VM
     - wait for guest `/ready`
     - call guest `/invoke`
     - collect latency and page-fault deltas
     - stop Firecracker
8. Write JSON result.
9. Write Markdown summary.

Modes:

- `baseline_ready`
  - snapshot immediately after guest server ready

- `static_prewarm`
  - POST manifest to guest `/prewarm`
  - snapshot after prewarm completes

Important actual fixes made during testing:

1. TAP ownership:
   - Firecracker was running as user `ogus05`
   - TAP created by root without owner caused:

```text
Open tap device failed: Operation not permitted
```

   - `setup_tap.sh` was modified to create TAP with user ownership:

```bash
ip tuntap add dev "$TAP_DEV" mode tap user "$TAP_USER"
```

2. Unix socket path length:
   - original socket path under project root was too long
   - Firecracker failed with:

```text
path must be shorter than SUN_LEN
```

   - config was changed to use:

```text
/tmp/earlyws_fc_sockets
```

3. Orchestrator was upgraded from a placeholder snapshot API flow to real guest HTTP flow:
   - `/ready`
   - `/prewarm`
   - `/invoke`
   - snapshot load
   - resume
   - host fault deltas

---

## 8. Firecracker Guest Payload

### `firecracker_eval/guest/earlyws_guest_server.py`

Minimal guest HTTP server using Python standard library `http.server`.

No Flask dependency.

Endpoints:

```text
GET  /ready
POST /prewarm
POST /invoke
GET  /metrics
```

#### `/ready`

Returns:

```json
{
  "ready": true,
  "handler": "app.handler"
}
```

#### `/prewarm`

Calls `earlyws_prewarm.prewarm(manifest)`.

#### `/invoke`

Calls `app_runner.invoke(event)`.

#### `/metrics`

Returns guest-side `resource.getrusage` values:

- `ru_minflt`
- `ru_majflt`
- `ru_utime`
- `ru_stime`

---

### `firecracker_eval/guest/earlyws_prewarm.py`

Guest-side prewarm implementation.

Behavior:

1. Import each module in manifest `modules`.
2. Read every path in manifest `files`.
3. Read every path in manifest `models`.
4. Do not perform network writes.
5. Do not call handler.
6. Continue on errors and report them.

Response includes:

- `ok`
- `imported`
- `files_read`
- `errors`
- `duration_ms`

---

### `firecracker_eval/guest/app_runner.py`

Loads and invokes handler inside guest.

Handler name:

```text
EARLYWS_HANDLER
```

Default:

```text
app.handler
```

Behavior:

1. Import handler module.
2. Resolve handler function.
3. Call handler with event.
4. Measure handler duration.
5. Return result or traceback.

---

## 9. Firecracker Scripts

### `firecracker_eval/scripts/build_firecracker.sh`

Wrapper around local Firecracker source build.

Interface:

```bash
./firecracker_eval/scripts/build_firecracker.sh \
  --src ./firecracker \
  [--libc musl|gnu] \
  [--release]
```

Behavior:

- validates `tools/devtool`
- checks Docker availability
- runs:

```bash
./tools/devtool build
```

or:

```bash
./tools/devtool build -l gnu
```

- locates `firecracker`
- locates `jailer`
- prints git commit and version

Does not silently sudo.

---

### `firecracker_eval/scripts/locate_firecracker_binary.sh`

Finds Firecracker or jailer binary.

Example:

```bash
./firecracker_eval/scripts/locate_firecracker_binary.sh \
  --src ./firecracker \
  --name firecracker
```

Actual detected:

```text
./firecracker/build/cargo_target/x86_64-unknown-linux-musl/debug/firecracker
```

---

### `firecracker_eval/scripts/setup_tap.sh`

Creates TAP device.

Interface:

```bash
sudo ./firecracker_eval/scripts/setup_tap.sh tap0 172.16.0.1 /30
```

Implemented behavior:

```bash
ip link del "$TAP_DEV" 2>/dev/null || true
ip tuntap add dev "$TAP_DEV" mode tap user "$TAP_USER"
ip addr add "${HOST_IP}${MASK_SHORT}" dev "$TAP_DEV"
ip link set dev "$TAP_DEV" up
```

The `user "$TAP_USER"` part is important because Firecracker runs as `ogus05`.

---

### `firecracker_eval/scripts/teardown_tap.sh`

Removes TAP device.

Command:

```bash
sudo ./firecracker_eval/scripts/teardown_tap.sh tap0
```

---

### `firecracker_eval/scripts/mount_rootfs.sh`

Mounts rootfs loop device.

Command:

```bash
sudo ./firecracker_eval/scripts/mount_rootfs.sh rootfs.ext4 mount_dir
```

---

### `firecracker_eval/scripts/unmount_rootfs.sh`

Syncs and unmounts rootfs.

Command:

```bash
sudo ./firecracker_eval/scripts/unmount_rootfs.sh mount_dir
```

---

### `firecracker_eval/scripts/install_guest_payload.sh`

Installs guest server and app into rootfs.

Command used:

```bash
sudo ./firecracker_eval/scripts/install_guest_payload.sh \
  --rootfs ./firecracker_eval/work/rootfs.ext4 \
  --app benchmarks/simplified/ml_inference_stub \
  --handler app.handler
```

Installs:

```text
/srv/earlyws/earlyws_guest_server.py
/srv/earlyws/earlyws_prewarm.py
/srv/earlyws/app_runner.py
/srv/earlyws/start_server.sh
/srv/app/app.py
/srv/app/torch.py
/srv/app/data/model.pkl
```

If systemd is present, creates:

```text
/etc/systemd/system/earlyws.service
```

If not, it leaves `/srv/earlyws/start_server.sh` and asks user to wire it into boot.

In the tested rootfs, systemd service path was available and the guest server started successfully.

---

### `firecracker_eval/scripts/prepare_workspace.sh`

Creates work directories:

```text
firecracker_eval/work/sockets
firecracker_eval/work/logs
firecracker_eval/work/snapshots
```

---

### `firecracker_eval/scripts/run_firecracker_eval.sh`

Small wrapper:

```bash
earlyws firecracker-eval --config <config> ...
```

---

## 10. Firecracker Environment Actually Used

Firecracker source:

```text
./firecracker
```

Detected binary:

```text
./firecracker/build/cargo_target/x86_64-unknown-linux-musl/debug/firecracker
```

Detected jailer:

```text
./firecracker/build/cargo_target/x86_64-unknown-linux-musl/debug/jailer
```

KVM:

```text
/dev/kvm
```

Current user has KVM access.

TAP:

```text
tap0
172.16.0.1/30
```

Guest IP:

```text
172.16.0.2
```

Guest port:

```text
8080
```

Kernel:

```text
firecracker_eval/work/vmlinux
```

Rootfs:

```text
firecracker_eval/work/rootfs.ext4
```

API socket dir:

```text
/tmp/earlyws_fc_sockets
```

---

## 11. Firecracker Evaluation Results

Final command executed:

```bash
.venv/bin/earlyws firecracker-eval \
  --config firecracker_eval/config.yaml \
  --modes baseline_ready,static_prewarm \
  --trials 3
```

Output files:

```text
results/firecracker_eval_summary.json
results/firecracker_eval_summary.md
```

Markdown summary:

```text
| mode | median resume->output ms | median invoke->output ms | median minflt delta | median majflt delta | success rate |
| --- | --- | --- | --- | --- | --- |
| baseline_ready | 82.074238 | 15.085453 | 3760.0 | 1.0 | 1.0 |
| static_prewarm | 50.426616 | 11.783554 | 2268.0 | 1.0 | 1.0 |
```

Interpretation:

- Static prewarm reduced median resume-to-output time in this run.
- Static prewarm reduced median invoke-to-output time in this run.
- Static prewarm reduced Firecracker process minor fault delta in this run.

Computed reductions:

```text
resume -> output:
  82.074238 ms -> 50.426616 ms
  about 31.65 ms decrease
  about 38.6% decrease

invoke -> output:
  15.085453 ms -> 11.783554 ms
  about 3.30 ms decrease
  about 21.9% decrease

minor faults:
  3760 -> 2268
  about 39.7% decrease
```

Careful claim:

Static logical early working-set hints can be converted into a guest-side prewarm manifest. In this local non-confidential Firecracker proxy experiment, prewarming before snapshot creation reduced restore-to-output time and minor fault deltas for the tested workload.

Claims not made:

- Not a confidential computing result.
- Not an SEV-SNP result.
- Not Firecracker page-level preload.
- Not a proof of general performance improvement.
- Trial count is small.

---

## 12. Commands Used For Verification

Static tests:

```bash
.venv/bin/pytest -q
```

Firecracker prerequisite check:

```bash
.venv/bin/earlyws firecracker-check --config firecracker_eval/config.yaml
```

Manifest generation:

```bash
.venv/bin/earlyws analyze \
  --source benchmarks/simplified/ml_inference_stub/app.py \
  --entry app.handler \
  --stubs stubs.yaml \
  --out results/ml_inference_static.json

.venv/bin/earlyws manifest \
  --analysis results/ml_inference_static.json \
  --app-root /srv/app \
  --out results/ml_inference_manifest.json
```

Firecracker eval:

```bash
.venv/bin/earlyws firecracker-eval \
  --config firecracker_eval/config.yaml \
  --modes baseline_ready,static_prewarm \
  --trials 3
```

TAP setup:

```bash
sudo ./firecracker_eval/scripts/setup_tap.sh tap0 172.16.0.1 /30
```

Rootfs payload install:

```bash
sudo ./firecracker_eval/scripts/install_guest_payload.sh \
  --rootfs ./firecracker_eval/work/rootfs.ext4 \
  --app benchmarks/simplified/ml_inference_stub \
  --handler app.handler
```

TAP teardown:

```bash
sudo ./firecracker_eval/scripts/teardown_tap.sh tap0
```

---

## 13. Known Limitations

### Static analyzer limitations

- Does not implement full Python semantics.
- Does not analyze arbitrary library internals.
- Does not support class dynamic dispatch.
- Does not support async/await.
- Does not support exceptions/finally semantics.
- Does not support monkey patching.
- Does not support dynamic import.
- Unsupported behavior is reported as `unknown:<reason>`.

### Firecracker evaluation limitations

- Non-confidential only.
- No SEV-SNP.
- No attestation.
- No encrypted memory.
- No page-level preload.
- Prewarm is guest-side logical prewarm before snapshot.
- Uses full snapshots.
- Uses File memory backend.
- Does not implement UFFD.
- Does not use jailer in the first working path.
- Does not configure NAT/internet for guest.
- Uses a small local benchmark.
- Reported numbers are preliminary and host-specific.

### Operational limitations

- TAP setup requires sudo.
- rootfs payload installation requires sudo.
- `firecracker_eval/work/squashfs-root` is an intermediate root-owned directory from rootfs preparation. It is ignored by git and can be removed with:

```bash
sudo rm -rf firecracker_eval/work/squashfs-root
```

---

## 14. Final Status

Implemented:

- Static analyzer
- Benchmarks
- Expected labels
- Evaluation metrics
- CLI
- Dynamic trace
- Local preload proxy
- Firecracker source helper
- Manifest export
- Firecracker host check
- Firecracker process manager
- Firecracker API client
- Guest prewarm server
- Guest handler invocation endpoint
- Snapshot create/restore proxy flow
- TAP/rootfs helper scripts
- Documentation
- Tests

Verified:

- `pytest` passes
- static analysis outputs expected results
- Firecracker check passes
- Firecracker boots guest
- guest `/ready` works
- full snapshot creation works
- snapshot restore works
- guest `/invoke` works after restore
- `baseline_ready` and `static_prewarm` both succeed
- static prewarm showed lower median resume-to-output time in the 3-trial run

