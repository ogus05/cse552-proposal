# CoFunc Real MinIO Snapshot-Prewarm Report

이 문서는 CoFunc artifact의 실제 Python/MinIO workload를 `earlyws` snapshot-prewarm 비교에 연결한 구현과 결과를 정리합니다.

## 구현 내용

추가한 runner:

```text
tools/compare_cofunc_minio.py
```

핵심 흐름:

1. `results/cofunc_summary.csv`에서 CoFunc Python handler 정보를 읽습니다.
2. 필요하면 Docker로 MinIO를 시작합니다.
3. 각 workload의 `prepare.py`를 실행해 실제 MinIO bucket/object를 채웁니다.
4. 각 trial은 fresh subprocess에서 실행합니다.
5. subprocess 안에서 handler module을 import하고 handler function을 resolve합니다.
6. 이 지점을 snapshot-ready baseline으로 간주합니다.
7. static-only mode에서는 `earlyws` 분석 결과에 concrete bucket/key가 있을 때만 real MinIO object를 prewarm합니다. `s3:UNKNOWN`은 request input-dependent이므로 skip합니다.
8. prewarm한 object bytes는 child process 안의 `EARLYWS_RESOURCE_CACHE[(bucket, key)]`에 저장합니다.
9. handler invocation 전에 boto3/minio read APIs를 patch해서 같은 `(bucket, key)` read가 있으면 MinIO에 다시 가지 않고 cache bytes를 반환합니다.
10. 그 뒤 handler를 한 번 invoke하고 `post_snapshot_invoke_ms`를 측정합니다.

메인 metric:

```text
post_snapshot_invoke_ms
```

`prewarm_ms`는 snapshot 준비 비용으로 따로 보고하며, 메인 latency에는 포함하지 않습니다.

## Resource Cache Semantics

처음 구현은 `static_data_prewarm`에서 `boto3.get_object(...).read()`를 호출하고 bytes를 버렸습니다. 그 경우 handler가 나중에 다시 `download_file`, `get_object`, `minio.get_object`, `minio.fget_object`를 호출하면 real MinIO request가 다시 발생합니다. 즉 application-level working set prewarm이 아니라 MinIO/host page cache warmup에 가까웠습니다.

현재 구현은 이를 고쳤습니다.

```text
EARLYWS_RESOURCE_CACHE[(bucket, key)] = bytes
```

Patch된 invoke-time read path:

- `boto3.s3.Client.get_object`
- `boto3.s3.Client.download_file`
- `minio.Minio.get_object`
- `minio.Minio.fget_object`
- CoFunc `storage.py` wrapper는 내부에서 `minio.Minio`를 쓰므로 같은 patch를 탑니다.

Patch하지 않는 write/output path:

- `upload_file`
- `put_object`
- `fput_object`
- `upload_stream`
- `requests.post`

추가 counter:

```text
prewarm_minio_gets
invoke_minio_gets
invoke_resource_cache_hits
invoke_resource_cache_misses
prewarm_bytes
invoke_bytes_from_cache
invoke_bytes_from_minio
```

해석 기준:

- application-level object-cache prewarm: `prewarm_minio_gets > 0`, `invoke_resource_cache_hits > 0`, `invoke_minio_gets` 감소
- local/MinIO cache warmup: prewarm read는 있었지만 invoke가 다시 real MinIO GET/download를 수행
- Firecracker page-level preload: 이 프로젝트에서는 구현하지 않았음

## Real MinIO Setup

실행된 MinIO 컨테이너:

```text
earlyws_minio
image: minio/minio
port: 127.0.0.1:9000
credentials: root/password
```

필요 Python package:

```text
boto3
minio
opencv-python-headless
```

## 실행 명령

Input-independent 주요 비교:

```bash
.venv/bin/python tools/compare_cofunc_minio.py \
  --summary results/cofunc_summary.csv \
  --workloads fn_py_duplicator,fn_py_image_processing,fn_py_thumbnailer,fn_py_face_detection \
  --modes baseline_ready,static_data_prewarm,static_full_prewarm \
  --trials 3 \
  --start-minio \
  --prepare \
  --timeout 180 \
  --seed 1210 \
  --resource-key-policy static-only \
  --out-prefix results/cofunc_minio_compare
```

Sample-input 보조 비교:

```bash
.venv/bin/python tools/compare_cofunc_minio.py \
  --summary results/cofunc_summary.csv \
  --workloads fn_py_duplicator,fn_py_image_processing,fn_py_thumbnailer,fn_py_face_detection \
  --modes baseline_ready,static_data_prewarm,static_full_prewarm \
  --trials 3 \
  --start-minio \
  --prepare \
  --timeout 180 \
  --seed 1210 \
  --resource-key-policy sample-input \
  --out-prefix results/cofunc_minio_compare_sample_input
```

Video smoke test:

```bash
.venv/bin/python tools/compare_cofunc_minio.py \
  --summary results/cofunc_summary.csv \
  --workloads fn_py_face_detection,fn_py_video_processing \
  --modes baseline_ready,static_data_prewarm,static_full_prewarm \
  --trials 1 \
  --start-minio \
  --prepare \
  --timeout 240 \
  --seed 1208 \
  --out-prefix results/cofunc_minio_cv_smoke
```

## 결과 파일

```text
results/cofunc_minio_compare.md
results/cofunc_minio_compare.csv
results/cofunc_minio_compare.summary.csv
results/cofunc_minio_compare.json

results/cofunc_minio_compare_static_only.md
results/cofunc_minio_compare_sample_input.md
results/cofunc_minio_compare_sample_mismatch.md
results/cofunc_minio_compare_event_aware.md

results/cofunc_minio_cv_smoke.md
results/cofunc_minio_cv_smoke.csv
results/cofunc_minio_cv_smoke.summary.csv
results/cofunc_minio_cv_smoke.json
```

## Input-Independent 3-Trial Results

이 결과가 strict한 static/input-independent 결과입니다. `s3:UNKNOWN`은 request input-dependent이므로 prewarm하지 않았습니다.

| Workload | Mode | Baseline ms | Mode ms | Delta ms | Reduction % | Baseline GETs | Mode GETs | GET Delta | Cache Hits | Prewarm GETs | Prewarm Bytes |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `fn_py_duplicator` | `static_data_prewarm` | 367.725 | 363.057 | 4.668 | 1.270 | 1 | 1 | 0 | 0 | 0 | 0 |
| `fn_py_duplicator` | `static_full_prewarm` | 367.725 | 366.243 | 1.482 | 0.403 | 1 | 1 | 0 | 0 | 0 | 0 |
| `fn_py_face_detection` | `static_data_prewarm` | 296.898 | 305.977 | -9.078 | -3.058 | 2 | 2 | 0 | 0 | 0 | 0 |
| `fn_py_face_detection` | `static_full_prewarm` | 296.898 | 307.566 | -10.668 | -3.593 | 2 | 2 | 0 | 0 | 0 | 0 |
| `fn_py_image_processing` | `static_data_prewarm` | 2923.287 | 2927.358 | -4.071 | -0.139 | 1 | 1 | 0 | 0 | 0 | 0 |
| `fn_py_image_processing` | `static_full_prewarm` | 2923.287 | 2945.293 | -22.006 | -0.753 | 1 | 1 | 0 | 0 | 0 | 0 |
| `fn_py_thumbnailer` | `static_data_prewarm` | 89.775 | 91.216 | -1.441 | -1.605 | 1 | 1 | 0 | 0 | 0 | 0 |
| `fn_py_thumbnailer` | `static_full_prewarm` | 89.775 | 93.883 | -4.108 | -4.576 | 1 | 1 | 0 | 0 | 0 | 0 |

해석:

- input-independent 조건에서는 큰 개선이 없습니다.
- 이 CoFunc subset의 S3 keys 대부분은 handler event에서 오기 때문에 정적 분석 결과가 `s3:UNKNOWN`입니다.
- strict mode에서는 이 object들을 미리 읽을 수 없으므로 `prewarm_minio_gets = 0`입니다.
- 따라서 `invoke_minio_gets`도 baseline 대비 줄지 않습니다.
- 남는 차이는 noise 또는 module import/cache 영향 수준입니다.

## Sample-Input 3-Trial Results

이 결과는 fake/sample input이 이미 한 번 관측되었거나 snapshot 준비 시점에 사용 가능하다고 가정합니다. handler를 prewarm 단계에서 실행하지는 않고, `param.json`의 bucket/key를 사용해 `s3:UNKNOWN`을 구체화합니다.

| Workload | Mode | Baseline ms | Mode ms | Delta ms | Reduction % | Baseline GETs | Mode GETs | GET Delta | Cache Hits | Prewarm GETs | Prewarm Bytes | Invoke Cache Bytes | Invoke MinIO Bytes |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `fn_py_duplicator` | `static_data_prewarm` | 362.809 | 234.615 | 128.194 | 35.334 | 1 | 0 | 1 | 1 | 1 | 10485760 | 10485760 | 0 |
| `fn_py_duplicator` | `static_full_prewarm` | 362.809 | 228.624 | 134.185 | 36.985 | 1 | 0 | 1 | 1 | 1 | 10485760 | 10485760 | 0 |
| `fn_py_face_detection` | `static_data_prewarm` | 302.091 | 106.287 | 195.805 | 64.816 | 2 | 0 | 2 | 2 | 2 | 1216652 | 1216652 | 0 |
| `fn_py_face_detection` | `static_full_prewarm` | 302.091 | 108.485 | 193.606 | 64.089 | 2 | 0 | 2 | 2 | 2 | 1216652 | 1216652 | 0 |
| `fn_py_image_processing` | `static_data_prewarm` | 2927.622 | 2809.050 | 118.572 | 4.050 | 1 | 0 | 1 | 1 | 1 | 2853364 | 2853364 | 0 |
| `fn_py_image_processing` | `static_full_prewarm` | 2927.622 | 2800.559 | 127.064 | 4.340 | 1 | 0 | 1 | 1 | 1 | 2853364 | 2853364 | 0 |
| `fn_py_thumbnailer` | `static_data_prewarm` | 93.563 | 79.372 | 14.191 | 15.167 | 1 | 0 | 1 | 1 | 1 | 3578502 | 3578502 | 0 |
| `fn_py_thumbnailer` | `static_full_prewarm` | 93.563 | 80.076 | 13.487 | 14.415 | 1 | 0 | 1 | 1 | 1 | 3578502 | 3578502 | 0 |

이 표는 `param.json`의 bucket/key를 사용해 `s3:UNKNOWN`을 구체화한 결과입니다. 따라서 input-independent result가 아니라 sample-input/event-aware 보조 결과로만 해석해야 합니다.

중요한 점은 이 결과가 이제 단순 MinIO cache warmup이 아니라 application-level object-cache hit을 검증한다는 것입니다. 각 static mode에서 `mode_invoke_minio_gets = 0`, `invoke_resource_cache_hits > 0`, `invoke_bytes_from_minio = 0`입니다.

## Sample-Mismatch 3-Trial Results

이 결과는 prewarm에 쓰는 fake input key를 실제 invoke input key와 다르게 만든 실험입니다.

예:

```text
sample.jpg -> earlyws_fake__sample.jpg
```

fake object는 MinIO에 별도 key로 준비하고, prewarm은 fake key를 읽습니다. 실제 handler invoke는 원래 key를 읽습니다.

| Workload | Mode | Baseline GETs | Mode GETs | GET Delta | Cache Hits | Cache Misses | Invoke Cache Bytes | Invoke MinIO Bytes | Latency Delta ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `fn_py_duplicator` | `static_data_prewarm` | 1 | 1 | 0 | 0 | 1 | 0 | 10485760 | 2.855 |
| `fn_py_duplicator` | `static_full_prewarm` | 1 | 1 | 0 | 0 | 1 | 0 | 10485760 | 3.354 |
| `fn_py_face_detection` | `static_data_prewarm` | 2 | 1 | 1 | 1 | 1 | 930127 | 286525 | 8.126 |
| `fn_py_face_detection` | `static_full_prewarm` | 2 | 1 | 1 | 1 | 1 | 930127 | 286525 | 9.460 |
| `fn_py_image_processing` | `static_data_prewarm` | 1 | 1 | 0 | 0 | 1 | 0 | 2853364 | 3.778 |
| `fn_py_image_processing` | `static_full_prewarm` | 1 | 1 | 0 | 0 | 1 | 0 | 2853364 | 34.786 |
| `fn_py_thumbnailer` | `static_data_prewarm` | 1 | 1 | 0 | 0 | 1 | 0 | 3578502 | -1.981 |
| `fn_py_thumbnailer` | `static_full_prewarm` | 1 | 1 | 0 | 0 | 1 | 0 | 3578502 | -6.555 |

해석:

- fake input object가 실제 input object와 다르면 input object cache hit은 발생하지 않습니다.
- `fn_py_face_detection`만 GET이 `2 -> 1`로 줄어듭니다. 이유는 fake input과 실제 input이 같은 model artifact `haarcascade_frontalface_default.xml`을 공유하기 때문입니다.
- 이 결과는 “다른 fake input을 임시로 실행/가정해도 input-specific object는 prewarm되지 않고, 공유 artifact만 prewarm된다”는 점을 보여줍니다.

## Video Smoke Result

`fn_py_video_processing`은 한 trial 기준으로 성공했습니다.

| Workload | Mode | Baseline ms | Mode ms | Delta ms | Reduction % | Baseline GETs | Mode GETs | Cache Hits | Prewarm Bytes | Invoke Cache Bytes |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `fn_py_video_processing` | `static_data_prewarm` | 25485.106 | 24910.312 | 574.794 | 2.255 | 1 | 0 | 1 | 10498677 | 10498677 |
| `fn_py_video_processing` | `static_full_prewarm` | 25485.106 | 24792.826 | 692.280 | 2.716 | 1 | 0 | 1 | 10498677 | 10498677 |

## 해석

strict input-independent 결과만 보면, 현재 CoFunc subset에서는 성능 향상이 거의 없습니다.

- 함수가 실제 MinIO에서 object를 다운로드하는 것은 맞습니다.
- 하지만 다운로드할 object key가 대부분 request event에서 오기 때문에, static-only analyzer는 concrete object를 prewarm하지 않습니다.
- 따라서 `s3:UNKNOWN`을 skip하면 S3 hit이 0이고 큰 개선도 없습니다.

sample-input 결과에서는 `fn_py_face_detection`과 `fn_py_duplicator`가 크게 좋아졌습니다. 하지만 이 개선은 fake/sample input의 bucket/key를 사용했기 때문입니다.

프로젝트 claim을 input-independent working set으로 유지하려면, event-aware 결과를 main result로 쓰면 안 됩니다. 대신 다음 중 하나가 필요합니다.

- deployment/static config에서 알 수 있는 model artifact만 prewarm하도록 workload를 분리합니다.
- handler event에서 오는 user input object는 prewarm 대상에서 제외합니다.
- 결과 표를 `input-independent`, `sample-input`, `sample-mismatch`로 분리해서 보고합니다.

주의할 점:

- 이 결과는 local Docker MinIO 기반 proxy experiment입니다.
- 실제 cloud latency, Firecracker page preload, SEV-SNP/confidential restore 결과가 아닙니다.
- application-level object-cache 결과와 MinIO/host cache warmup 결과를 구분해야 합니다.
- Firecracker page-level preload는 구현하지 않았습니다.
- sample-input/event-aware 결과는 input-independent static working set 결과가 아닙니다.
- Trial 수는 3으로 작습니다. 논문/보고서용으로는 10회 이상 반복하는 편이 좋습니다.

## 검증

```text
44 passed
```
