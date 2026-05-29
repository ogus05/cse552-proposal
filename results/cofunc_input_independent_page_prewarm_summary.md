# CoFunc Input-Independent Page Prewarm Summary

이 문서는 CoFunc workload를 기준으로, 실제 input 값에 따라 달라지는 data page를 제외하고 input-independent code/module page를 정적으로 예측해 Firecracker snapshot/restore proxy 실험에 연결한 내용을 정리합니다.

## 1. 목표

이전 접근은 실제 request event의 `bucket/key`를 이용해 MinIO object를 미리 읽는 방식까지 포함할 수 있었습니다. 하지만 그 방식은 input-specific data page를 미리 읽는 것이므로, 사용자가 요청한 모델과 맞지 않습니다.

이번 정리의 목표는 다음입니다.

```text
실제 input object data는 prewarm하지 않는다.
handler가 input을 받은 상황에서 실행될 때 올라올 가능성이 큰 code/module/library pages를 정적으로 예측한다.
그 page들을 snapshot 전 guest 상태에 만들고, page manifest로 기록한다.
```

즉, `input/sample.txt` 10 MiB 같은 object data는 working set hint 대상에서 제외하고, `boto3`, `botocore`, `s3transfer`, Python stdlib, native extension module code page를 중심으로 예측했습니다.

## 2. 구현 정리

### `firecracker_eval/src/manifest.py`

Static analysis result를 Firecracker guest prewarm manifest로 바꾸는 부분을 확장했습니다.

핵심 변경:

- `func:execute.handler`는 owner module인 `execute`로 변환합니다.
- `external:boto3.client`는 input-independent client setup에 필요한 module hint로 확장합니다.
- `external:boto3.s3.Client.download_file`은 S3 read path에 필요한 `boto3.s3`, `boto3.s3.transfer`, `s3transfer`, `botocore.*` module hint로 확장합니다.
- `external:boto3.s3.Client.upload_file`은 write/output side effect이므로 prewarm 대상에서 제외합니다.
- manifest에 다음 정책 필드를 추가했습니다.

```json
{
  "module_code_policy": "import_closure",
  "max_module_code_files": 512
}
```

현재 CoFunc `fn_py_duplicator` manifest의 static module/API hints는 31개입니다.

### `firecracker_eval/guest/earlyws_prewarm.py`

Guest prewarm 동작을 바꿨습니다.

기존:

```text
manifest.modules에 있는 module만 import하고, 그 module file만 page record로 남김
```

변경 후:

```text
1. prewarm 시작 전 sys.modules snapshot을 저장
2. manifest.modules를 import
3. import 후 새로 올라온 sys.modules closure를 수집
4. 각 module의 __file__ 또는 import spec origin을 찾음
5. .py 또는 .so 같은 module code file bytes를 읽음
6. materialize_bytes("module_code:<module>", bytes, source=<path>) 호출
7. guest page recorder가 해당 bytes buffer의 guest pages와 snapshot offset을 기록
```

중요한 제한:

- handler function은 호출하지 않습니다.
- local helper function도 호출하지 않습니다.
- MinIO object data는 읽지 않습니다.
- `s3:UNKNOWN`은 input-dependent라 prewarm하지 않습니다.
- output/write API는 prewarm하지 않습니다.

### Tests

관련 테스트를 추가/수정했습니다.

- `tests/test_firecracker_page_preload.py`
  - module code page recording
  - import closure module page recording
  - explicit-only policy regression
- `tests/test_manifest_export.py`
  - boto3/botocore/s3transfer module hint export
  - output API exclusion

전체 테스트 결과:

```text
60 passed
```

## 3. CoFunc Workload

대상:

```text
/home/ogus05/office/cofunc-artifact/testcases/testcases/fn_py_duplicator
entry: execute.handler
```

handler 동작:

```text
1. boto3 client 생성
2. input bucket/key에서 object download
3. 같은 file을 output bucket/key로 upload
```

실험 event:

```text
input_bucket: input
object_key: sample.txt
output_bucket: output
endpoint_url: http://172.16.0.1:19000
```

실제 object:

```text
input/sample.txt
size: 10 MiB
```

주의:

```text
이 object data는 prewarm하지 않았습니다.
handler 실행 중 실제 MinIO에서 읽습니다.
```

## 4. MinIO Setup

Docker-published MinIO `172.16.0.1:9000`은 Firecracker guest에서 timeout이 났습니다.

그래서 MinIO binary를 host TAP IP에 직접 띄웠습니다.

```bash
MINIO_ROOT_USER=root MINIO_ROOT_PASSWORD=password \
  firecracker_eval/work/minio/minio server \
  --address 172.16.0.1:19000 \
  --console-address 127.0.0.1:19011 \
  firecracker_eval/work/minio-data
```

input upload:

```bash
.venv/bin/python - <<'PY'
from pathlib import Path
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

s3 = boto3.client(
    "s3",
    endpoint_url="http://172.16.0.1:19000",
    aws_access_key_id="root",
    aws_secret_access_key="password",
    region_name="us-east-1",
    config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
)
for bucket in ("input", "output"):
    try:
        s3.create_bucket(Bucket=bucket)
    except ClientError:
        pass
s3.upload_file(
    "/home/ogus05/office/cofunc-artifact/testcases/testcases/fn_py_duplicator/sample.txt",
    "input",
    "sample.txt",
)
PY
```

## 5. Static Prediction Result

Host-local prediction artifact:

```text
results/cofunc_fn_py_duplicator_static_page_prediction.json
results/cofunc_fn_py_duplicator_static_page_prediction.md
```

Host-local result:

| Metric | Value |
| --- | ---: |
| static module/API hints | 31 |
| module files read | 288 |
| module files skipped | 25 |
| page records | 288 |
| predicted pages | 1682 |
| predicted bytes | 5709843 |

Firecracker guest run에서는 guest rootfs의 Python/package 환경 차이 때문에 약간 다른 page count가 나왔습니다.

Firecracker page manifest:

| Mode | Records | Pages | Pages With Snapshot Offsets |
| --- | ---: | ---: | ---: |
| `static_prewarm` | 278 | 1564 | 1564 |
| `static_page_prewarm` | 278 | 1562 | 1562 |
| `static_uffd_page_prewarm` | 278 | 1564 | 1564 |

`static_page_prewarm`은 중복 snapshot offset을 제거한 뒤 실제로 1326 pages, 약 5.43 MiB를 pre-read했습니다.

## 6. Firecracker Measurement

실행 명령:

```bash
.venv/bin/earlyws firecracker-eval \
  --config firecracker_eval/config.cofunc_duplicator.yaml \
  --modes baseline_ready,static_prewarm,static_page_prewarm,static_uffd_page_prewarm \
  --trials 3 \
  --force-manifest
```

결과 파일:

```text
results/firecracker_cofunc_duplicator_summary.json
results/firecracker_cofunc_duplicator_summary.md
```

Median over 3 trials:

| Mode | Resume->output ms | Invoke->output ms | Minflt delta | Majflt delta | Page-preload pages | Page-preload ms | Success |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `baseline_ready` | 799.871 | 761.610 | 18899 | 1 | 0 | 0.000 | 1.0 |
| `static_prewarm` | 534.511 | 504.993 | 13885 | 1 | 0 | 0.000 | 1.0 |
| `static_page_prewarm` | 535.269 | 506.095 | 13750 | 1 | 1326 | 3.599 | 1.0 |
| `static_uffd_page_prewarm` | 1782.848 | 1549.895 | 5 | 2030 | 1325 | 78.276 | 1.0 |

Baseline 대비:

| Mode | Invoke delta ms | Invoke reduction | Resume delta ms | Resume reduction | Minflt reduction |
| --- | ---: | ---: | ---: | ---: | ---: |
| `static_prewarm` | 256.617 | 33.69% | 265.360 | 33.18% | 26.53% |
| `static_page_prewarm` | 255.515 | 33.55% | 264.602 | 33.08% | 27.24% |
| `static_uffd_page_prewarm` | -788.285 | -103.50% | -982.978 | -122.89% | 99.97% |

## 7. Interpretation

가장 중요한 결과:

```text
input object data를 미리 읽지 않고도,
input-independent code/module working set prewarm으로
baseline_ready 대비 post-restore invoke latency가 약 33% 줄었습니다.
```

`static_prewarm`과 `static_page_prewarm`의 latency가 거의 같은 이유:

- 큰 개선은 snapshot 전에 boto3/botocore/s3transfer code/module state를 guest 안에 만들어 둔 효과로 보입니다.
- File-backend page pre-read는 그 snapshot pages를 host에서 미리 읽는 추가 단계입니다.
- 현재 실험에서는 page pre-read 자체가 `static_prewarm`보다 눈에 띄게 더 빠르게 만들지는 않았습니다.

UFFD 결과:

- UFFD mode는 predicted pages 1325개를 실제로 preloaded했습니다.
- Firecracker process minor fault delta는 18899에서 5 수준으로 줄었습니다.
- 하지만 user-space UFFD handler overhead와 major fault delta가 커서 latency는 악화됐습니다.

따라서 현재 claim은 다음처럼 정리해야 합니다.

```text
Static early-unit hints can identify input-independent code/module working-set pages.
For CoFunc fn_py_duplicator, pre-snapshot materialization of these pages reduced post-restore invoke latency in a local Firecracker proxy experiment.
The current File-backend page pre-read path confirms that predicted snapshot pages can be enumerated and read, but its incremental latency benefit over guest-side static prewarm is small in this workload.
The UFFD prototype demonstrates predicted-page preload mechanics but is not yet performance-optimized.
```

하지 말아야 할 claim:

- 실제 input object data pages를 preloaded했다.
- NPT fault를 직접 제어했다.
- SEV-SNP/confidential restore를 구현했다.
- production-grade Firecracker preload를 구현했다.
- 모든 CoFunc workload에서 일반적으로 33% 개선된다.

## 8. Current Status

Implemented:

- input-independent module/API hint expansion
- import-closure module code page recording
- output/write API exclusion
- real MinIO CoFunc run
- Firecracker File-backend page pre-read run
- Firecracker UFFD prototype run
- result/report files
- regression tests

Verified:

```text
60 passed
CoFunc fn_py_duplicator Firecracker 3-trial run succeeded for all modes
CoFunc baseline-vs-static UFFD comparison now includes six successful Python workloads
```

## 9. Latest UFFD On-Demand Fault Check

재설치 후 `baseline_uffd_page_prewarm`과 `static_uffd_page_prewarm`만 다시 3 trials로 실행했습니다.

실행 명령:

```bash
.venv/bin/earlyws firecracker-eval \
  --config firecracker_eval/config.cofunc_duplicator.yaml \
  --modes baseline_uffd_page_prewarm,static_uffd_page_prewarm \
  --trials 3 \
  --force-manifest
```

최신 결과:

| Metric | baseline UFFD | static UFFD | Delta | Reduction |
| --- | ---: | ---: | ---: | ---: |
| UFFD on-demand faults | 21920 | 15532 | 6388 | 29.14% |
| UFFD on-demand pages | 21920 | 15532 | 6388 | 29.14% |
| UFFD on-demand bytes | 89784320 | 63619072 | 26165248 | 29.14% |
| UFFD preloaded pages | 0 | 1326 | +1326 | n/a |
| UFFD preloaded bytes | 0 | 5431296 | +5431296 | n/a |
| invoke->output ms | 2065.491 | 1550.944 | 514.548 | 24.91% |
| resume->output ms | 2506.067 | 1814.060 | 692.007 | 27.61% |

즉, input-specific object data를 미리 읽지 않고도 input-independent code/module page manifest를 사용하면, UFFD on-demand fault가 median 기준 약 29.14% 줄었습니다.

자세한 별도 보고서:

```text
results/cofunc_uffd_on_demand_fault_reduction.md
```

## 10. Aggressive Preload Rollback

정적 범위 안에서 더 공격적인 preload를 시도했지만, 다른 CoFunc 함수들까지 확인한 결과 strong claim으로 쓸 만한 추가 효과가 없었습니다.

확인 내용:

- `fn_py_duplicator`: aggressive mode는 page manifest를 더 키웠지만, normal `static_uffd_page_prewarm` 대비 on-demand fault 추가 감소가 매우 작았습니다.
- `fn_py_float`: 정적 preload 대상이 사실상 `execute` module code 1 page뿐이라, aggressive/normal 차이는 의미 있는 preload 효과보다 run-to-run noise로 보는 편이 맞습니다.
- dependency 설치 후 `fn_py_chameleon`, `fn_py_face_detection`, `fn_py_image_processing`, `fn_py_pyaes`도 정상 handler path까지 실행했습니다. 최종 비교는 aggressive mode 없이 normal `static_uffd_page_prewarm`만 사용했습니다.

따라서 aggressive 구현은 되돌렸습니다.

제거한 것:

- `static_aggressive_uffd_page_prewarm` 전용 manifest 변형
- package metadata glob 기반 `package_data` prewarm
- aggressive 결과 보고서
- aggressive regression tests

유지한 것:

- input-independent module/API hint expansion
- import-closure module code page recording
- `static_prewarm`, `static_page_prewarm`, `static_uffd_page_prewarm`
- UFFD final on-demand fault 통계 집계 보강

현재 사용할 핵심 비교는 다시 다음 두 mode입니다.

```text
baseline_uffd_page_prewarm
static_uffd_page_prewarm
```

## 11. CoFunc Baseline vs Static Graphs

CoFunc 함수별 비교 그래프를 별도로 생성했습니다.

생성 명령:

```bash
.venv/bin/python tools/render_cofunc_uffd_comparison.py \
  --results-dir results \
  --out-prefix results/cofunc_uffd_baseline_vs_static
```

생성 파일:

```text
results/cofunc_uffd_baseline_vs_static.csv
results/cofunc_uffd_baseline_vs_static.md
results/cofunc_uffd_baseline_vs_static_invoke_latency_ms.png
results/cofunc_uffd_baseline_vs_static_on_demand_faults.png
results/cofunc_uffd_baseline_vs_static_reduction_pct.png
results/cofunc_uffd_baseline_vs_static_static_preloaded_pages.png
results/cofunc_uffd_baseline_vs_static_status.png
results/cofunc_uffd_baseline_vs_static_detailed_report.md
```

성공한 handler path 기준:

| Workload | Invoke Reduction | UFFD On-Demand Fault Reduction | Static Preloaded Pages |
| --- | ---: | ---: | ---: |
| `fn_py_chameleon` | 53.88% | 37.10% | 418 |
| `fn_py_duplicator` | 24.47% | 28.21% | 1323 |
| `fn_py_face_detection` | 44.63% | 42.72% | 6198 |
| `fn_py_float` | 40.64% | 5.16% | 1 |
| `fn_py_image_processing` | 4.51% | 10.01% | 1484 |
| `fn_py_pyaes` | 53.92% | 30.72% | 21 |

주의:

- `fn_py_float`는 preloaded page가 1개뿐이라 큰 latency reduction을 static working-set 효과로 강하게 주장하기 어렵습니다.
- `fn_py_image_processing`은 256 MiB에서 static UFFD trial이 OOM-kill되어 512 MiB로 재실행한 결과입니다. 이 row는 메모리 설정 caveat를 함께 보고해야 합니다.

## 12. Guest Module Installation And Rerun

누락된 CoFunc dependency는 guest rootfs에 직접 설치했습니다.

추가한 helper:

```text
firecracker_eval/scripts/install_cofunc_guest_deps.sh
```

설치 대상:

```text
python3-chameleon
python3-pil
python3-opencv
python3-pyaes
```

설치 명령:

```bash
sudo ./firecracker_eval/scripts/install_cofunc_guest_deps.sh \
  --rootfs firecracker_eval/work/rootfs.ext4 \
  --resize-to 4G
```

주의:

```text
host .venv는 Python 3.10이고 guest rootfs는 Python 3.12입니다.
따라서 cv2/PIL 같은 native extension은 host에서 복사하지 말고 guest rootfs 안에 설치하는 편이 안전합니다.
```

설치 후, workload별 rootfs payload를 교체하고 Firecracker eval을 다시 실행했습니다.

dependency 설치 후 빠졌던 CoFunc workload를 한 번에 다시 돌리는 wrapper도 추가했습니다.

```bash
./firecracker_eval/scripts/run_cofunc_dependency_workloads.sh --trials 3
```

이 wrapper는 MinIO 준비, input object upload, workload별 rootfs payload install, Firecracker eval, 그래프 재생성을 순서대로 수행합니다.

최종적으로 `fn_py_chameleon`, `fn_py_face_detection`, `fn_py_image_processing`, `fn_py_pyaes`도 비교 그래프와 CSV에 포함됐습니다.
