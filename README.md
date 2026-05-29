# Static Early-Code Working-Set Hints

This repository implements a local static analyzer for a restricted subset of Python serverless handlers. It predicts code and resource units that may be needed before the first externally visible output.

The confidential-computing setting is the motivation only. This project does not implement SEV-SNP, Firecracker, encrypted memory, attestation, snapshot restore, kernel page-fault tracing, or page-table manipulation.

## Problem

Profiling-based working-set recording is hard to rely on in the motivating confidential restore setting because it depends on representative executions, may miss input-dependent paths, and can be awkward to collect inside protected runtime boundaries. This analyzer instead computes conservative early-code/resource hints statically for a small Python subset.

## Predicted Units

The analyzer emits units such as:

```text
func:app.handler
module:json
external:builtins.open
file:model.pkl
model:models/resnet.pkl
s3:bucket/key
unknown:eval
```

The early set is output-aware: paths stop at handler return or configured output APIs such as `send_output`, `respond`, `requests.post`, and `boto3.s3.Client.put_object`.

## Supported Subset

Supported features include module-level functions, imports and aliases, simple assignments, direct and indirect function calls, module function calls, `if`, simple loops, returns, constant strings, string concatenation, and resource APIs modeled by `stubs.yaml`.

Unsupported behavior such as `eval`, `exec`, dynamic import, reflection, complex object dispatch, classes, async, exceptions, generators, and unsupported assignments is reported as `unknown:<reason>` instead of crashing.

## Design

The implementation has two analysis layers:

1. A Python-aware control-flow-analysis solver over constraints of the forms `t in x`, `x subset y`, and conditional inclusion. This resolves simple function values and provides call graph information.
2. An output-aware forward may analysis that propagates abstract states through supported statements and stops paths after the first externally visible output.

Function summaries record early units, whether a function may output, whether it may return without output, unknowns, and a small return-value abstraction.

The abstract value domain tracks finite sets with top values for functions, modules, strings, resources, and object tokens. String constants and simple concatenations recover paths such as `models/resnet.pkl`. Stubs model common serverless APIs including `open`, `PIL.Image.open`, `torch.load`, `boto3.client`, and S3 object operations.

## Install

Python 3.10 or newer is required.

```bash
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install -U pip setuptools wheel
pip install -e '.[dev]'
```

## Run Tests

```bash
pytest -q
```

## Analyze A Benchmark

```bash
earlyws analyze \
  --source benchmarks/crafted/direct_chain.py \
  --entry direct_chain.handler \
  --stubs stubs.yaml \
  --out results/direct_chain.json
```

Example early units:

```json
[
  "external:builtins.open",
  "file:model.pkl",
  "func:direct_chain.handler",
  "func:direct_chain.load_model",
  "func:direct_chain.preprocess"
]
```

## Evaluate

Generate crafted results and score them:

```bash
for f in benchmarks/crafted/*.py; do
  b=$(basename "$f" .py)
  earlyws analyze --source "$f" --entry "$b.handler" --stubs stubs.yaml --out "results/$b.json"
done

earlyws eval --results results --expected expected/crafted --out results/eval_summary.json
```

## Simplified Workloads

The repository includes simplified local workloads for image loading, sentiment/model loading, ML inference, and S3 proxy behavior.

```bash
for d in benchmarks/simplified/*; do
  b=$(basename "$d")
  earlyws analyze --source "$d/app.py" --entry app.handler --stubs stubs.yaml --out "results/$b.json"
done

earlyws eval --results results --expected expected/simplified --out results/simplified_eval_summary.json
```

## Chameleon Workload

The checked-out `serverless-faas-workbench` chameleon benchmark can be analyzed as a real serverless handler example:

```bash
earlyws analyze \
  --source serverless-faas-workbench/aws/cpu-memory/chameleon/lambda_function.py \
  --entry lambda_function.lambda_handler \
  --stubs stubs.yaml \
  --out results/chameleon_aws.json
```

This benchmark is useful as a real handler shape, but it is mostly CPU/template rendering work and does not strongly demonstrate file/model/S3 working-set hints.

## Firecracker Secondary Case Study

The `firecracker_eval/` directory connects static `earlyws` output to a non-confidential Firecracker snapshot/restore proxy workflow. It builds/uses a locally cloned Firecracker source tree, exports a guest prewarm manifest, and provides host/guest orchestration helpers.

This is not SEV-SNP, confidential execution, or page-level Firecracker preloading. See [firecracker_eval/README.md](firecracker_eval/README.md).

```bash
earlyws manifest \
  --analysis results/ml_inference_stub.json \
  --app-root /srv/app \
  --out results/ml_inference_manifest.json

earlyws firecracker-check --config firecracker_eval/config.example.yaml
```

## Secondary Evaluation

The `trace` and `preload-proxy` commands are local proxy utilities only. They are not confidential snapshot restore experiments.

```bash
earlyws trace \
  --source benchmarks/simplified/ml_inference_stub/app.py \
  --entry app.handler \
  --input-json benchmarks/simplified/ml_inference_stub/input.json \
  --out results/ml_inference_trace.json

earlyws preload-proxy \
  --source benchmarks/simplified/ml_inference_stub/app.py \
  --entry app.handler \
  --hint results/ml_inference_stub.json \
  --mode static_hint \
  --runs 10 \
  --out results/ml_inference_preload_proxy.json
```

## Workbench Snapshot Proxy Experiment

The `serverless-faas-workbench` comparison scripts model a snapshot workflow, not request-time prewarming. In `baseline_ready`, each trial starts a fresh local subprocess, installs local cloud/library stubs, configures the workload path, imports the handler module, and resolves the handler function. That imported runtime-ready state is the modeled snapshot boundary.

Static modes use the same boundary, then consume static early-unit hints before the modeled snapshot is taken:

- `static_data_prewarm` reads safe local `file:` and `model:` resources.
- `static_module_prewarm` imports predicted owner modules for `module:`, `external:`, and `func:` units without calling functions.
- `static_full_prewarm` applies both data/resource and module/code prewarm.

The main metric is `post_snapshot_invoke_ms`, the time to invoke the handler once after the imported or imported-plus-prewarmed state has been established. `prewarm_ms` is reported separately as offline snapshot-preparation cost and is not included in the main latency reduction. `legacy_fresh_cold_ms = import_ms + first_invoke_ms` is kept only for backward compatibility and should not be used as the primary result.

Example commands:

```bash
python tools/analyze_workbench.py \
  --workbench serverless-faas-workbench \
  --out results/workbench

python tools/compare_workbench_baseline.py \
  --workbench serverless-faas-workbench \
  --summary results/workbench_unique_summary.csv \
  --modes baseline_ready,static_data_prewarm,static_module_prewarm,static_full_prewarm \
  --trials 10 \
  --randomize-order \
  --out results/workbench_compare
```

This is a local proxy experiment. It is not a real cloud latency measurement, SEV-SNP, confidential restore, Firecracker page-level preload, or physical-page prediction. It evaluates whether logical static early-unit hints can reduce post-snapshot handler execution cost in a controlled local setting.

## Limitations

The analyzer is conservative only for the documented subset. It does not model full Python semantics, arbitrary library internals, class dispatch, exceptions, comprehensions with calls, dynamic imports, or real physical pages. Unknown behavior is surfaced explicitly in the result JSON.
