# Workbench Snapshot Prewarm Implementation And Results

이 문서는 `serverless-faas-workbench` local proxy experiment를 snapshot-included prewarming 모델로 바꾼 구현 내용과, 최신 실행 결과를 정리한 보고서입니다.

## 1. Measurement Model

이제 메인 비교는 request-time prewarming이 아니라 pre-snapshot prewarming을 모델링합니다.

각 trial의 공통 흐름은 다음과 같습니다.

1. fresh subprocess 시작
2. local runtime/cloud stubs 설치
3. workload source를 `sys.path`에 추가하고 working directory 설정
4. handler module import
5. handler function resolve
6. 여기까지를 snapshot-ready baseline state로 간주
7. static mode에서는 static early-unit hint를 이용해 prewarm 수행
8. prewarm이 끝난 상태를 snapshot에 포함된 상태로 간주
9. handler를 한 번 invoke하고 output/return까지의 시간 측정

따라서 메인 latency는 다음 필드입니다.

```text
post_snapshot_invoke_ms = first_invoke_ms
```

`import_ms`, `setup_ms`, `prewarm_ms`는 메인 latency에 포함하지 않습니다. `prewarm_ms`는 offline snapshot preparation cost로만 보고합니다.

호환용으로만 다음 필드를 유지합니다.

```text
legacy_fresh_cold_ms = import_ms + first_invoke_ms
```

이 값은 더 이상 main result가 아닙니다.

## 2. Implemented Modes

### `baseline_ready`

handler module을 import하고 handler function을 resolve한 뒤 바로 invoke합니다.

정적 prewarm은 수행하지 않습니다. 이 모드는 "runtime-ready snapshot은 있지만 추가 static prewarm은 없는 상태"를 나타냅니다.

### `static_data_prewarm`

handler import 이후, snapshot 전 단계에서 data/resource unit만 prewarm합니다.

대상:

- `file:<path>`
- `model:<path>`
- `s3:<bucket>/<key>`
- `s3:UNKNOWN` 중 workbench event로 local dataset path를 복원할 수 있는 경우

제외:

- `module:*`
- `func:*`
- `external:*`
- output/side-effect API

### `static_module_prewarm`

handler import 이후, code/module unit만 prewarm합니다.

대상:

- `module:m`
- `external:x.y.z`의 import 가능한 module prefix
- `func:m.f`의 owner module `m`

중요한 제한:

- handler function을 호출하지 않습니다.
- local helper function도 호출하지 않습니다.
- `func:m.f`는 `m`만 import하고 `f`는 call하지 않습니다.

### `static_full_prewarm`

`static_data_prewarm`과 `static_module_prewarm`을 모두 적용합니다.

## 3. Static Analyzer Changes

### `stubs.yaml`

S3 download/read와 upload/write semantics를 명확히 추가했습니다.

```yaml
boto3.s3.Client.download_file:
  kind: s3_read
  bucket_arg: 0
  key_arg: 1
  returns: object

boto3.s3.Client.upload_file:
  kind: s3_write_output
  bucket_arg: 1
  key_arg: 2
  output: true
```

`download_file`은 read-only resource access로 보고 prewarm 대상이 될 수 있습니다.

`upload_file`은 externally visible side effect이므로 output/side-effect API로 보고 prewarm에서 제외합니다.

### `earlyws/stubs.py`

`StubAction`에 positional S3 argument를 표현하기 위한 필드를 추가했습니다.

```python
bucket_arg: int | None
key_arg: int | None
```

기존 `bucket_kw`, `key_kw`는 `get_object(Bucket=..., Key=...)` 같은 keyword API용이고, 새 필드는 `download_file(bucket, key, filename)` 같은 positional API용입니다.

### `earlyws/early_analysis.py`

S3 stub 처리에서 keyword 또는 positional argument를 모두 읽도록 바꿨습니다.

예:

```python
s3.download_file("images", "image.jpg", "/tmp/image.jpg")
```

이제 다음 unit을 생성합니다.

```text
external:boto3.s3.Client.download_file
s3:images/image.jpg
```

또한 module-level global assignment에서 object factory를 일부 해석하도록 보강했습니다.

예:

```python
s3_client = boto3.client("s3")
```

이제 `s3_client.download_file(...)`을 `boto3.s3.Client.download_file`로 resolve할 수 있습니다.

## 4. Measurement / Prewarm Implementation

### `tools/measure_workbench_latency.py`

child subprocess 실행 순서를 snapshot model에 맞게 바꿨습니다.

핵심 순서:

```text
install stubs
configure path/env
import handler module
resolve handler function
optional static prewarm
invoke handler once
```

출력 JSON에는 최소 다음 필드가 들어갑니다.

```text
workload
provider
handler_module
handler_function
mode
success
output_ok
setup_ms
import_ms
prewarm_ms
first_invoke_ms
post_snapshot_invoke_ms
legacy_fresh_cold_ms
prewarm_attempted
prewarm_succeeded
prewarm_failed
prewarm_skipped
prewarm_file_hits
prewarm_file_misses
prewarm_units_by_type
unknown_count
error
```

### Event-aware S3 prewarm

기존에는 `s3:UNKNOWN`을 remote resource로 skip했습니다. 지금은 workbench event를 이용해 local dataset path로 복원합니다.

예:

```json
{
  "input_bucket": "images",
  "object_key": "image.jpg",
  "model_bucket": "models",
  "model_object_key": "squeezenet_weights_tf_dim_ordering_tf_kernels.h5"
}
```

위 event와 `s3:UNKNOWN`이 만나면 다음 candidate resource를 prewarm합니다.

```text
images/image.jpg
models/squeezenet_weights_tf_dim_ordering_tf_kernels.h5
```

local file mapping:

```text
images/image.jpg -> serverless-faas-workbench/dataset/image/image.jpg
models/*.h5     -> serverless-faas-workbench/dataset/model/*.h5
videos/*.mp4    -> serverless-faas-workbench/dataset/video/*.mp4
reviews.csv     -> serverless-faas-workbench/dataset/amzn_fine_food_reviews/reviews10mb.csv
```

이 방식은 순수 static만은 아니고, deployment/event-aware resource mapping입니다. 하지만 handler logic은 호출하지 않고 read-only resource만 snapshot 전에 읽기 때문에 pre-snapshot prewarming 모델과는 잘 맞습니다.

### Fake S3 backing file change

기존 fake S3는 많은 값을 작은 in-memory synthetic data로 반환했습니다. 지금은 가능한 경우 실제 workbench dataset 파일을 읽습니다.

예:

- `image.jpg`: 약 1.6 MB
- `squeezenet_weights_tf_dim_ordering_tf_kernels.h5`: 약 4.9 MB
- `SampleVideo_1280x720_10mb.mp4`: 약 11 MB
- `reviews10mb.csv`: 약 10 MB

이렇게 해서 static prewarm과 handler execution이 같은 local backing file을 건드리게 했습니다.

## 5. Comparison Implementation

### `tools/compare_workbench_baseline.py`

비교 기준을 `cold_ms`에서 `post_snapshot_invoke_ms`로 변경했습니다.

계산식:

```text
delta_ms = baseline_ready.post_snapshot_invoke_ms - static_mode.post_snapshot_invoke_ms
reduction_pct = delta_ms / baseline_ready.post_snapshot_invoke_ms * 100
```

`prewarm_ms`는 별도 보고만 하고 위 계산에 넣지 않습니다.

지원 기능:

- `--trials N`
- `--randomize-order`
- `--seed`
- trial order metadata 기록
- `baseline_ready`, `static_data_prewarm`, `static_module_prewarm`, `static_full_prewarm` 비교
- handler가 내부 latency를 반환하는 경우 `handler_reported_ms` 기준 비교도 별도 산출

## 6. Generated Outputs

최신 결과 파일:

```text
results/workbench_compare.csv
results/workbench_compare.json
results/workbench_compare.md
```

주요 PNG:

```text
results/workbench_post_snapshot_invoke_ms.png
results/workbench_post_snapshot_invoke_ms_log.png
results/workbench_post_snapshot_invoke_delta_ms.png
results/workbench_post_snapshot_invoke_reduction_pct.png
results/workbench_offline_prewarm_cost_ms.png
results/workbench_prewarm_unit_counts.png
results/workbench_prewarm_success_stats.png
results/workbench_function_execution_ms.png
results/workbench_function_execution_ms_log.png
results/workbench_function_execution_delta_ms.png
results/workbench_function_execution_reduction_pct.png
```

## 7. Verification

실행한 테스트:

```bash
.venv/bin/pytest -q
```

결과:

```text
43 passed
```

실행한 workbench 분석:

```bash
.venv/bin/python tools/analyze_workbench.py \
  --workbench serverless-faas-workbench \
  --out results/workbench
```

결과:

```text
Discovered handler candidates: 73
Unique workloads analyzed: 26
Successful analyses: 26
Failed analyses: 0
```

실행한 비교:

```bash
.venv/bin/python tools/compare_workbench_baseline.py \
  --summary results/workbench_unique_summary.csv \
  --modes baseline_ready,static_data_prewarm,static_module_prewarm,static_full_prewarm \
  --trials 3 \
  --randomize-order \
  --seed 553 \
  --timeout 90 \
  --out-prefix results/workbench_compare
```

결과:

```text
Compared rows: 78
Successful comparisons: 78
Failed comparisons: 0
```

## 8. Static Analysis Result Changes

S3 read modeling 전에는 data prewarm hit이 거의 disk workload에만 있었습니다.

S3 read modeling 후, workbench summary에서 S3 resource가 잡히는 workload가 늘었습니다.

예:

```text
cpu-memory/image_processing
  external:boto3.s3.Client.download_file
  s3:UNKNOWN
  file:UNKNOWN

cpu-memory/model_serving/cnn_image_classification
  external:boto3.s3.Client.download_file
  s3:UNKNOWN

cpu-memory/model_training
  external:boto3.s3.Client.get_object
  s3:UNKNOWN
```

`s3:UNKNOWN`은 event-aware prewarm 단계에서 local dataset 후보로 확장됩니다.

## 9. Aggregate Results

### Post-snapshot invoke-to-output latency

| Mode | Workloads | Improved | Regressed | Median delta ms | Median reduction % | Mean delta ms | Sum delta ms | File hits | File misses |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `static_data_prewarm` | 26 | 18 | 8 | 0.012 | 0.6595 | -0.5546 | -14.420 | 46 | 23 |
| `static_module_prewarm` | 26 | 14 | 11 | 0.0025 | 0.128 | -0.3488 | -9.068 | 0 | 0 |
| `static_full_prewarm` | 26 | 14 | 12 | 0.005 | 0.6365 | 0.1302 | 3.384 | 48 | 21 |

해석:

- 중앙값 기준으로는 여전히 개선이 작습니다.
- `static_data_prewarm`은 26개 중 18개에서 개선되었지만, `model_training` regression이 커서 sum delta는 음수입니다.
- `static_full_prewarm`은 sum delta가 약간 양수입니다.
- S3/event-aware prewarm 후 file hit이 크게 늘었습니다.

### Offline prewarm cost

| Mode | Median prewarm ms | Mean prewarm ms | Max prewarm ms |
| --- | ---: | ---: | ---: |
| `static_data_prewarm` | 0.314 | 1.004 | 3.219 |
| `static_module_prewarm` | 0.946 | 1.136 | 4.012 |
| `static_full_prewarm` | 1.2825 | 1.868 | 6.150 |

해석:

- prewarm cost는 main latency 계산에서 제외됩니다.
- data prewarm은 보통 1 ms 안팎이지만, 실제 dataset file을 읽는 workload에서는 몇 ms까지 올라갑니다.

### Handler-reported function execution time

handler 내부가 execution latency를 반환하는 workload는 18개입니다.

| Mode | Workloads | Improved | Regressed | Median delta ms | Median reduction % | Mean delta ms | Sum delta ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `static_data_prewarm` | 18 | 9 | 7 | 0.0005 | 0.0475 | -0.6761 | -12.169 |
| `static_module_prewarm` | 18 | 8 | 8 | 0.0 | 0.0 | -0.4231 | -7.615 |
| `static_full_prewarm` | 18 | 8 | 8 | 0.0 | 0.0 | -0.1055 | -1.899 |

해석:

- 함수 내부 reported time 기준으로는 전체 median 개선이 거의 없습니다.
- 큰 개선은 일부 workload에 집중됩니다.
- 전체적으로는 noise와 workload 특성 영향이 큽니다.

## 10. Top Improvements

### Post-snapshot invoke-to-output 기준

| Rank | Mode | Workload | Baseline ms | Mode ms | Delta ms | Reduction % | Prewarm ms | File hits | File misses |
| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | `static_data_prewarm` | `cpu-memory/image_processing` | 2347.024 | 2333.809 | 13.215 | 0.563 | 1.344 | 3 | 3 |
| 2 | `static_full_prewarm` | `cpu-memory/image_processing` | 2347.024 | 2333.991 | 13.033 | 0.555 | 1.726 | 3 | 3 |
| 3 | `static_module_prewarm` | `cpu-memory/image_processing` | 2347.024 | 2340.684 | 6.340 | 0.270 | 0.707 | 0 | 0 |
| 4 | `static_full_prewarm` | `disk/random_disk_io` | 14.844 | 10.969 | 3.875 | 26.105 | 1.142 | 1 | 2 |
| 5 | `static_full_prewarm` | `cpu-memory/model_serving/cnn_image_classification` | 200.281 | 197.242 | 3.039 | 1.517 | 6.150 | 6 | 0 |
| 6 | `static_data_prewarm` | `disk/gzip_compression` | 57.648 | 56.407 | 1.241 | 2.153 | 0.292 | 1 | 2 |
| 7 | `static_data_prewarm` | `cpu-memory/model_serving/ml_video_face_detection` | 15.135 | 13.918 | 1.217 | 8.041 | 3.219 | 6 | 0 |
| 8 | `static_data_prewarm` | `disk/sequential_disk_io` | 18.874 | 17.834 | 1.040 | 5.510 | 0.310 | 0 | 3 |
| 9 | `static_full_prewarm` | `cpu-memory/model_serving/ml_video_face_detection` | 15.135 | 14.204 | 0.931 | 6.151 | 4.231 | 6 | 0 |
| 10 | `static_data_prewarm` | `cpu-memory/model_serving/cnn_image_classification` | 200.281 | 199.397 | 0.884 | 0.441 | 2.609 | 6 | 0 |
| 11 | `static_data_prewarm` | `cpu-memory/video_processing` | 14.042 | 13.407 | 0.635 | 4.522 | 2.788 | 3 | 0 |
| 12 | `static_data_prewarm` | `network/object_storage_download_upload` | 3.533 | 2.983 | 0.550 | 15.568 | 1.226 | 3 | 0 |

눈에 띄는 workload는 `image_processing`, `cnn_image_classification`, `ml_video_face_detection`, `video_processing`, `object_storage_download_upload`입니다.

이들은 S3/download 또는 image/model/video resource와 관련이 있어 data prewarm의 취지와 잘 맞습니다.

### Handler-reported function execution 기준

| Rank | Mode | Workload | Delta ms | Reduction % | Prewarm ms | File hits |
| ---: | --- | --- | ---: | ---: | ---: | ---: |
| 1 | `static_data_prewarm` | `cpu-memory/image_processing` | 12.874 | 0.550 | 1.344 | 3 |
| 2 | `static_full_prewarm` | `cpu-memory/image_processing` | 12.717 | 0.543 | 1.726 | 3 |
| 3 | `static_module_prewarm` | `cpu-memory/image_processing` | 6.212 | 0.265 | 0.707 | 0 |
| 4 | `static_full_prewarm` | `cpu-memory/model_serving/cnn_image_classification` | 2.501 | 1.305 | 6.150 | 6 |
| 5 | `static_data_prewarm` | `disk/gzip_compression` | 1.099 | 2.082 | 0.292 | 1 |
| 6 | `static_data_prewarm` | `cpu-memory/model_serving/cnn_image_classification` | 0.427 | 0.223 | 2.609 | 6 |

함수 내부 reported time에서도 `image_processing`과 `cnn_image_classification` 개선은 유지됩니다.

## 11. Regressions

상위 regression:

| Mode | Workload | Delta ms | Reduction % | Prewarm ms | File hits |
| --- | --- | ---: | ---: | ---: | ---: |
| `static_data_prewarm` | `cpu-memory/model_training` | -30.364 | -0.725 | 3.097 | 6 |
| `static_full_prewarm` | `cpu-memory/model_training` | -15.594 | -0.372 | 3.542 | 6 |
| `static_module_prewarm` | `cpu-memory/model_training` | -11.626 | -0.278 | 0.830 | 0 |
| `static_data_prewarm` | `disk/dd` | -2.596 | -24.307 | 0.321 | 3 |
| `static_full_prewarm` | `disk/dd` | -2.138 | -20.019 | 0.754 | 3 |

해석:

- `model_training`은 baseline 자체가 약 4.2초인 긴 CPU/data processing workload입니다. local proxy에서는 prewarm 효과보다 noise, CPU scheduling, pandas/sklearn workload 변동이 더 크게 보입니다.
- `disk/dd`는 절대 시간이 작아 percentage가 크게 흔들립니다.
- 3 trials만 사용했기 때문에 작은 ms 단위 결과는 noise에 민감합니다.

## 12. Overall Interpretation

이번 변경으로 static prewarm이 실제 read resource를 더 많이 건드리게 되었습니다.

가장 중요한 변화:

```text
static_data_prewarm file hits: 7 -> 46
```

즉, 구현상으로는 이제 prewarm이 제대로 data/resource path에 연결됩니다.

하지만 전체 성능 결론은 신중해야 합니다.

- 전체 median improvement는 여전히 작습니다.
- 일부 I/O/image/model/video workload에서는 눈에 띄는 개선이 있습니다.
- CPU-heavy workload에서는 거의 효과가 없거나 regression이 있습니다.
- local proxy라 OS page cache, scheduler, stub behavior에 영향을 많이 받습니다.

따라서 보고서에 쓸 수 있는 가장 정확한 claim은 다음 정도입니다.

```text
Static early-unit hints can be consumed before the modeled snapshot point to prewarm predicted local data/resource units. After adding event-aware S3 resource mapping, the proxy experiment shows measurable improvements for several image/model/video/storage workloads, but the aggregate median improvement remains small and workload-dependent.
```

하지 말아야 할 claim:

- 일반적으로 모든 function latency가 크게 줄었다.
- Firecracker page-level preload를 구현했다.
- confidential restore 성능을 입증했다.
- physical page working set을 정확히 예측했다.

## 13. Current Best Evidence

가장 설득력 있는 결과는 다음입니다.

```text
cpu-memory/image_processing:
  static_data_prewarm
  post-snapshot invoke delta: 13.215 ms
  handler-reported delta: 12.874 ms

cpu-memory/model_serving/cnn_image_classification:
  static_full_prewarm
  post-snapshot invoke delta: 3.039 ms
  handler-reported delta: 2.501 ms

cpu-memory/model_serving/ml_video_face_detection:
  static_data_prewarm
  post-snapshot invoke delta: 1.217 ms
```

이 세 workload는 static resource hints가 실제 local image/model/video data에 연결되므로, project story와 가장 잘 맞습니다.
