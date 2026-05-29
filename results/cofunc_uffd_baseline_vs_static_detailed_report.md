# CoFunc UFFD Baseline vs Static Page Prewarm Detailed Report

이 문서는 CoFunc 함수들에 대해 `baseline_uffd_page_prewarm`와 `static_uffd_page_prewarm`를 비교한 그래프/수치/해석을 정리한 상세 보고서입니다.

핵심 목적은 다음 질문에 답하는 것입니다.

```text
정적 early-unit 분석으로 예측한 input-independent code/module working-set pages를
snapshot restore 이후 on-demand fault 전에 preload하면,
CoFunc 함수의 invoke latency와 UFFD on-demand faults가 줄어드는가?
```

## 1. Important Naming Clarification

`baseline_uffd_page_prewarm`라는 mode 이름에는 `page_prewarm`이 들어가지만, 실제 baseline은 static page를 prewarm하지 않습니다.

정확한 의미:

```text
baseline_uffd_page_prewarm
  = UFFD memory backend를 사용하는 restore baseline
  = static predicted page preload 없음
  = preloaded pages: 0
  = handler가 접근하는 page는 UFFD on-demand fault로 로드
```

더 정확한 이름은 다음에 가깝습니다.

```text
baseline_uffd_on_demand
```

반면 `static_uffd_page_prewarm`는 다음을 수행합니다.

```text
static_uffd_page_prewarm
  = snapshot 생성 전 guest 안에서 static manifest 기반 prewarm 수행
  = input-independent module/code bytes를 guest memory에 materialize
  = page manifest에 guest pages와 snapshot offsets 기록
  = restore 시 UFFD handler가 page manifest의 predicted pages를 preload
  = 나머지 page는 on-demand fault로 처리
```

따라서 비교는 다음 구조입니다.

| Mode | Static Predicted Page Preload | Input Data Preload | UFFD On-Demand Fault |
| --- | --- | --- | --- |
| `baseline_uffd_page_prewarm` | no | no | yes |
| `static_uffd_page_prewarm` | yes | no | yes, remaining pages only |

## 2. Experiment Scope

이번 비교는 CoFunc artifact의 Python 함수들을 대상으로 합니다.

사용한 결과 파일:

```text
results/firecracker_cofunc_duplicator_summary.json
results/firecracker_cofunc_fn_py_float_summary.json
results/firecracker_cofunc_fn_py_chameleon_summary.json
results/firecracker_cofunc_fn_py_face_detection_summary.json
results/firecracker_cofunc_fn_py_image_processing_summary.json
results/firecracker_cofunc_fn_py_pyaes_summary.json
```

비교 그래프는 위 JSON summary에서 다음 두 mode만 읽어 생성했습니다.

```text
baseline_uffd_page_prewarm
static_uffd_page_prewarm
```

`static_aggressive_uffd_page_prewarm`는 되돌렸고, 이 보고서의 비교 대상에서 제외했습니다.

## 3. Generated Graphs And Tables

생성 명령:

```bash
.venv/bin/python tools/render_cofunc_uffd_comparison.py \
  --results-dir results \
  --out-prefix results/cofunc_uffd_baseline_vs_static
```

생성된 파일:

```text
results/cofunc_uffd_baseline_vs_static.csv
results/cofunc_uffd_baseline_vs_static.md
results/cofunc_uffd_baseline_vs_static_invoke_latency_ms.png
results/cofunc_uffd_baseline_vs_static_on_demand_faults.png
results/cofunc_uffd_baseline_vs_static_reduction_pct.png
results/cofunc_uffd_baseline_vs_static_static_preloaded_pages.png
results/cofunc_uffd_baseline_vs_static_status.png
```

### Invoke Latency Graph

![CoFunc invoke latency](cofunc_uffd_baseline_vs_static_invoke_latency_ms.png)

이 그래프는 성공한 handler path에 대해서만 post-restore invoke-to-output latency를 비교합니다.

### UFFD On-Demand Fault Graph

![CoFunc on-demand faults](cofunc_uffd_baseline_vs_static_on_demand_faults.png)

이 그래프는 UFFD handler가 restore 이후 demand fault로 처리한 page fault 수를 비교합니다.

### Reduction Graph

![CoFunc reduction percent](cofunc_uffd_baseline_vs_static_reduction_pct.png)

이 그래프는 baseline 대비 static mode의 latency reduction과 UFFD on-demand fault reduction을 백분율로 표시합니다.

### Static Preloaded Pages Graph

![CoFunc static preloaded pages](cofunc_uffd_baseline_vs_static_static_preloaded_pages.png)

이 그래프는 static mode가 실제로 preload한 predicted pages 수를 보여줍니다.

### Run Status Graph

![CoFunc run status](cofunc_uffd_baseline_vs_static_status.png)

이 그래프는 각 CoFunc function이 성능 비교에 포함 가능한 정상 handler path인지 표시합니다.

## 4. Measurement Fields

이번 비교에서 사용한 주요 metric은 다음입니다.

### `median_invoke_to_output_ms`

Restore 이후 guest `/ready` 확인 뒤 `/invoke`를 호출하고 handler output/return까지 걸린 시간입니다.

이 값이 이번 그래프의 main latency입니다.

```text
lower is better
```

### `median_resume_to_output_ms`

VM resume 시작부터 `/ready`, `/invoke`, output/return까지 포함한 시간입니다.

이 값은 보조 metric입니다. 메인 그래프에는 `invoke_to_output_ms`를 사용했습니다.

### `median_uffd_on_demand_faults`

UFFD restore 중 predicted preload로 처리되지 못하고 handler 실행 과정에서 demand fault로 처리된 page fault 수입니다.

이 값은 page preload가 실제 on-demand fault를 얼마나 줄였는지 보기 위한 핵심 metric입니다.

```text
lower is better
```

### `median_page_preload_pages_read`

`static_uffd_page_prewarm`에서 predicted page manifest를 통해 preload된 page 수입니다.

baseline은 static page preload가 없기 때문에 이 값이 0이어야 합니다.

### `success_rate`

각 mode trial 중 handler가 정상 output을 반환한 비율입니다.

성능 비교에는 다음 조건을 만족하는 workload만 포함했습니다.

```text
baseline success_rate > 0
static success_rate > 0
```

실패한 workload는 import failure path의 latency/fault 수치이므로 메인 성능 비교에서 제외했습니다.

## 5. Valid Workload Results

After installing the missing guest dependencies and rerunning the CoFunc payloads, all six tested handler paths completed successfully in both modes.

| Workload | Guest Memory MiB | Baseline Invoke ms | Static Invoke ms | Delta ms | Reduction % | Baseline Faults | Static Faults | Fault Delta | Fault Reduction % | Static Preloaded Pages |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `fn_py_chameleon` | 256 | 624.836 | 288.160 | 336.676 | 53.88 | 8332 | 5241 | 3091 | 37.10 | 418 |
| `fn_py_duplicator` | 256 | 2038.167 | 1539.478 | 498.688 | 24.47 | 21740 | 15607 | 6133 | 28.21 | 1323 |
| `fn_py_face_detection` | 256 | 5415.785 | 2998.771 | 2417.014 | 44.63 | 51795 | 29670 | 22125 | 42.72 | 6198 |
| `fn_py_float` | 256 | 117.099 | 69.507 | 47.592 | 40.64 | 6472 | 6138 | 334 | 5.16 | 1 |
| `fn_py_image_processing` | 512 | 8071.508 | 7707.857 | 363.651 | 4.51 | 60085 | 54069 | 6016 | 10.01 | 1484 |
| `fn_py_pyaes` | 256 | 199.076 | 91.733 | 107.343 | 53.92 | 3786 | 2623 | 1163 | 30.72 | 21 |

Important note for `fn_py_image_processing`:

```text
The first rerun at 256 MiB completed baseline trials but static UFFD trials were OOM-killed.
The workload was rerun with 512 MiB guest memory and then both modes succeeded.
```

Because this memory size differs from the other rows, `fn_py_image_processing` should be reported with that caveat.

## 6. Workload-Level Interpretation

### `fn_py_chameleon`

The static manifest predicts Chameleon/template and Python module code pages. Static UFFD preloaded 418 pages.

Observed result:

```text
invoke latency:
  baseline: 624.836 ms
  static:   288.160 ms
  delta:    336.676 ms
  reduction: 53.88%

UFFD on-demand faults:
  baseline: 8332
  static:   5241
  delta:    3091
  reduction: 37.10%
```

This is useful evidence that input-independent library/module page preload can reduce both invoke latency and demand faults for a template-heavy workload.

### `fn_py_duplicator`

This remains the cleanest storage-oriented result.

The important static hints are module/API hints around:

```text
execute
boto3
boto3.s3
boto3.s3.transfer
botocore.*
s3transfer.*
jmespath
```

The excluded output unit is:

```text
external:boto3.s3.Client.upload_file
```

The unknown unit is:

```text
s3:UNKNOWN
```

`s3:UNKNOWN` is intentionally not used to preload request input data. The input object is request-specific and should not be part of input-independent prewarm.

Observed result:

```text
invoke latency:
  baseline: 2038.167 ms
  static:   1539.478 ms
  delta:    498.688 ms
  reduction: 24.47%

UFFD on-demand faults:
  baseline: 21740
  static:   15607
  delta:    6133
  reduction: 28.21%

static predicted pages preloaded:
  1323 pages
```

For `fn_py_duplicator`, static input-independent module/code page prewarm reduced both post-restore invoke latency and UFFD on-demand faults without preloading the MinIO input object.

### `fn_py_face_detection`

This workload now succeeds after installing OpenCV in the guest rootfs.

Observed result:

```text
invoke latency:
  baseline: 5415.785 ms
  static:   2998.771 ms
  delta:    2417.014 ms
  reduction: 44.63%

UFFD on-demand faults:
  baseline: 51795
  static:   29670
  delta:    22125
  reduction: 42.72%

static predicted pages preloaded:
  6198 pages
```

This is the largest absolute improvement in the current table. It is also the largest static page preload set, which is consistent with OpenCV/native-extension-heavy code paths creating a much larger input-independent module working set.

### `fn_py_float`

`fn_py_float` shows latency reduction, but it remains weak evidence for page preload effectiveness.

Observed result:

```text
invoke latency:
  baseline: 117.099 ms
  static:    69.507 ms
  delta:     47.592 ms
  reduction: 40.64%

UFFD on-demand faults:
  baseline: 6472
  static:   6138
  delta:    334
  reduction: 5.16%

static predicted pages preloaded:
  1 page
```

Because only one static page was preloaded, this workload should not be used as primary evidence for a static working-set preload effect. The latency change may include UFFD/runtime noise or scheduler variation.

### `fn_py_image_processing`

This workload succeeds after installing Pillow, but static UFFD needed a larger guest memory setting.

Observed result at 512 MiB:

```text
invoke latency:
  baseline: 8071.508 ms
  static:   7707.857 ms
  delta:    363.651 ms
  reduction: 4.51%

UFFD on-demand faults:
  baseline: 60085
  static:   54069
  delta:    6016
  reduction: 10.01%

static predicted pages preloaded:
  1484 pages
```

The result shows a real on-demand fault reduction, but the latency improvement is modest relative to the long handler runtime. Report this as a positive but not dominant result, and keep the 512 MiB caveat attached.

### `fn_py_pyaes`

This workload now succeeds after installing `python3-pyaes`.

Observed result:

```text
invoke latency:
  baseline: 199.076 ms
  static:    91.733 ms
  delta:    107.343 ms
  reduction: 53.92%

UFFD on-demand faults:
  baseline: 3786
  static:   2623
  delta:    1163
  reduction: 30.72%

static predicted pages preloaded:
  21 pages
```

The static page count is small, but both latency and on-demand faults dropped. Treat this as supportive evidence, not as strong as `fn_py_face_detection` or `fn_py_duplicator`.

## 7. Graph Generation Implementation

The graph renderer is implemented in:

```text
tools/render_cofunc_uffd_comparison.py
```

It does the following:

1. Reads all `results/firecracker_cofunc*_summary.json` files.
2. Keeps only summaries containing both:

```text
baseline_uffd_page_prewarm
static_uffd_page_prewarm
```

3. Extracts per-workload median values:

```text
median_invoke_to_output_ms
median_resume_to_output_ms
median_uffd_on_demand_faults
median_uffd_on_demand_bytes
median_page_preload_pages_read
success_rate
```

4. Computes:

```text
invoke_delta_ms = baseline_invoke_ms - static_invoke_ms
invoke_reduction_pct = invoke_delta_ms / baseline_invoke_ms * 100

fault_delta = baseline_on_demand_faults - static_on_demand_faults
fault_reduction_pct = fault_delta / baseline_on_demand_faults * 100
```

5. Marks a workload as valid only if both modes have `success_rate > 0`.
6. Writes:

```text
results/cofunc_uffd_baseline_vs_static.csv
results/cofunc_uffd_baseline_vs_static.md
```

7. Renders PNG graphs using Pillow, not matplotlib:

```text
results/cofunc_uffd_baseline_vs_static_invoke_latency_ms.png
results/cofunc_uffd_baseline_vs_static_on_demand_faults.png
results/cofunc_uffd_baseline_vs_static_reduction_pct.png
results/cofunc_uffd_baseline_vs_static_static_preloaded_pages.png
results/cofunc_uffd_baseline_vs_static_status.png
```

## 8. Current Best Claim

The strongest defensible claim from the current data is:

```text
Across the six tested CoFunc Python workloads, static early-unit hints identified
input-independent module/code working-set pages. In the local Firecracker UFFD
proxy experiment, static page preloading reduced post-restore invoke-to-output
latency and UFFD on-demand faults for every successful workload compared with
the UFFD on-demand baseline.
```

The strongest individual workload evidence is:

| Workload | Why It Is Useful Evidence |
| --- | --- |
| `fn_py_face_detection` | Largest absolute latency and fault reduction; large native/library page set |
| `fn_py_duplicator` | Clean storage path; boto3/S3 code pages preloaded; input object not preloaded |
| `fn_py_chameleon` | Template/library-heavy path with clear latency and fault reduction |
| `fn_py_pyaes` | Smaller workload but both latency and on-demand faults reduced |

The claim is supported by:

- handler success rate 1.0 in both baseline and static modes for all six rows
- static preloaded pages ranging from 1 to 6198 pages
- UFFD on-demand faults reduced for all six rows
- invoke latency reduced for all six rows
- request input object data not preloaded
- output/write APIs excluded from prewarm

## 9. Claims To Avoid

Do not claim:

```text
All possible CoFunc workloads generally improve.
```

The current evidence covers six selected Python workloads with 3 trials each. It is not a complete CoFunc-wide proof.

Do not claim:

```text
The system preloads request input object data.
```

It does not. `s3:UNKNOWN` remains input-dependent and is not used for this page preload result.

Do not claim:

```text
This is Firecracker production-grade page prefetch.
```

This is a local Firecracker/UFFD prototype.

Do not claim:

```text
This is SEV-SNP or confidential restore.
```

It is not. Confidential execution remains motivation only.

Do not claim:

```text
The analyzer predicts exact physical pages.
```

The analyzer predicts logical early code/module units. Guest prewarm materializes those units, records resulting pages, and the UFFD prototype uses those recorded snapshot offsets.

## 10. Limitations

### Selected Workload Set

The current comparison includes six CoFunc Python workloads:

```text
fn_py_chameleon
fn_py_duplicator
fn_py_face_detection
fn_py_float
fn_py_image_processing
fn_py_pyaes
```

This is broader than the first two-function result, but it is still not the entire CoFunc artifact.

### Guest Dependency State

The guest rootfs has now been extended with:

```text
python3-chameleon
python3-pil
python3-opencv
python3-pyaes
```

Those packages allow the previously failing handlers to complete. The dependency installation changes the guest environment and should be documented with the experiment.

### `fn_py_image_processing` Memory Setting

`fn_py_image_processing` static UFFD failed at 256 MiB because the guest Python process was OOM-killed. The reported successful result uses 512 MiB.

For fair cross-workload reporting, keep this memory note in any table or figure caption that includes image processing.

### UFFD Prototype Overhead

UFFD introduces user-space fault handling overhead. The experiment is useful for observing on-demand fault reduction, but the absolute latency includes prototype overhead.

### Input-Independent Only

The static page preload intentionally avoids request-specific input data.

This means large MinIO object contents are still loaded during handler execution.

### Trial Count

The Firecracker summaries here come from the existing measured runs. Some modes were run with small trial counts, so small differences should be interpreted cautiously.

## 11. Recommended Next Steps

To strengthen the result:

1. Rename modes in future output:

```text
baseline_uffd_page_prewarm -> baseline_uffd_on_demand
static_uffd_page_prewarm -> static_uffd_static_page_prewarm
```

2. Rerun each valid workload with more trials.

3. Keep graph generation based only on successful handler paths.

4. Continue reporting:

```text
preloaded pages
UFFD on-demand faults
invoke latency
success rate
failure reason
```

5. Keep input-specific MinIO object data out of the static page preload path.

## 12. Guest Dependency And Payload Automation

The missing modules can be installed directly into the Firecracker guest rootfs.

I added this helper script:

```text
firecracker_eval/scripts/install_cofunc_guest_deps.sh
```

It installs the packages needed by the failed CoFunc workloads:

```text
python3-chameleon
python3-pil
python3-opencv
python3-pyaes
```

Run:

```bash
sudo ./firecracker_eval/scripts/install_cofunc_guest_deps.sh \
  --rootfs firecracker_eval/work/rootfs.ext4 \
  --resize-to 4G
```

Why install inside the rootfs instead of copying from host `.venv`:

```text
host .venv: Python 3.10
guest rootfs: Ubuntu 24.04 / Python 3.12
```

Pure Python packages may sometimes be copied, but native extension packages such as `cv2` and `PIL` are ABI-sensitive. Installing inside the guest rootfs through apt is the safer path.

After installing dependencies, reinstall the target workload payload and rerun its Firecracker config. Example:

```bash
sudo ./firecracker_eval/scripts/install_guest_payload.sh \
  --rootfs ./firecracker_eval/work/rootfs.ext4 \
  --app /home/ogus05/office/cofunc-artifact/testcases/testcases/fn_py_image_processing \
  --handler execute.handler

.venv/bin/earlyws firecracker-eval \
  --config firecracker_eval/config.cofunc_fn_py_image_processing.yaml \
  --modes baseline_uffd_page_prewarm,static_uffd_page_prewarm \
  --trials 3 \
  --force-manifest
```

The successful rerun used the dependency workload wrapper:

```bash
./firecracker_eval/scripts/run_cofunc_dependency_workloads.sh --trials 3
```

The wrapper:

```text
1. starts MinIO on 172.16.0.1:19000 if needed,
2. uploads required CoFunc input objects,
3. installs each workload into the rootfs,
4. runs Firecracker eval for baseline_uffd_page_prewarm and static_uffd_page_prewarm,
5. regenerates the CoFunc comparison CSV/Markdown/PNG files.
```

Operational note:

```text
The helper modifies rootfs.ext4 in place and requires sudo.
The latest rerun used non-interactive sudo for install_guest_payload.sh after the sudoers rule was added.
```

## 13. Verification

After adding the graph renderer, guest dependency helper, rerun wrapper, and updated reports, the test suite was run:

```bash
.venv/bin/pytest -q
```

Result:

```text
60 passed
```
