# CoFunc Firecracker Page Prewarm Report

이 문서는 CoFunc `fn_py_duplicator` workload를 대상으로 한 최신 Firecracker snapshot/restore proxy 실험 결과입니다.

## 1. Workload

대상 함수:

```text
/home/ogus05/office/cofunc-artifact/testcases/testcases/fn_py_duplicator
entry: execute.handler
```

입력 object:

```text
bucket: input
key: sample.txt
size: 10 MiB
```

출력 object:

```text
bucket: output
key: sample.txt
```

MinIO는 Docker publish 포트가 아니라 host TAP IP에 직접 띄웠습니다.

```text
endpoint: http://172.16.0.1:19000
access key: root
secret key: password
```

이유:

```text
Firecracker guest -> 172.16.0.1 host TAP 연결은 가능했지만,
Docker-published 172.16.0.1:9000 MinIO 포트는 guest에서 timeout이 났습니다.
따라서 MinIO binary를 host process로 직접 실행해서 TAP IP에 bind했습니다.
```

## 2. Static Analysis Output

분석 결과:

```text
results/cofunc/fn_py_duplicator.json
```

early units:

```text
external:boto3.client
external:boto3.s3.Client.download_file
external:boto3.s3.Client.upload_file
func:execute.handler
module:boto3
s3:UNKNOWN
```

manifest:

```text
results/cofunc_fn_py_duplicator_manifest.json
```

manifest 내용:

```json
{
  "modules": ["boto3", "boto3.s3", "execute"],
  "s3": [],
  "unknown_units": ["s3:UNKNOWN"],
  "excluded_units": ["external:boto3.s3.Client.upload_file"]
}
```

중요한 점:

- `func:execute.handler`는 owner module `execute`로 변환됩니다.
- `external:boto3.client`는 module candidate `boto3`로 변환됩니다.
- `external:boto3.s3.Client.download_file`은 `boto3`, `boto3.s3` module candidate로 변환됩니다.
- `external:boto3.s3.Client.upload_file`은 write-side output/side-effect API라 prewarm에서 제외됩니다.
- `s3:UNKNOWN`은 아직 page manifest 대상으로 쓰이지 않습니다.

## 3. Module Code Page Recording

guest prewarm은 이제 module import만 하지 않고, import된 module의 origin file도 읽어서 page recorder에 넘깁니다.

구현 위치:

```text
firecracker_eval/guest/earlyws_prewarm.py
```

동작:

```text
1. manifest.modules의 각 module을 import합니다.
2. module.__file__ 또는 importlib spec origin으로 module code file을 찾습니다.
3. 해당 file bytes를 읽습니다.
4. materialize_bytes("module_code:<module>", bytes, source=<path>)를 호출합니다.
5. guest page recorder가 해당 bytes buffer의 guest virtual pages와 snapshot offset을 기록합니다.
```

CoFunc `fn_py_duplicator`에서 기록된 module code page manifest:

```text
records: 3
pages: 4
bytes for page preload: 16 KiB
```

구체적인 record:

| Unit | Source | File bytes | Pages |
| --- | --- | ---: | ---: |
| `module_code:boto3` | `/usr/lib/python3/dist-packages/boto3/__init__.py` | 3420 | 2 |
| `module_code:boto3.s3` | `/usr/lib/python3/dist-packages/boto3/s3/__init__.py` | 562 | 1 |
| `module_code:execute` | `/srv/app/execute.py` | 823 | 1 |

따라서 이전처럼 page가 하나만 생기는 상태가 아니라, static module hints에서 나온 module code pages까지 기록됩니다.

## 4. Firecracker Modes

실행한 mode:

```text
baseline_ready
static_prewarm
static_page_prewarm
static_uffd_page_prewarm
```

의미:

- `baseline_ready`: handler module import 후 바로 snapshot, 추가 prewarm 없음.
- `static_prewarm`: snapshot 전에 static manifest module을 import하고 module code bytes를 materialize합니다.
- `static_page_prewarm`: `static_prewarm` snapshot을 만든 뒤, restore 전에 File memory backend의 predicted snapshot offsets를 host에서 pre-read합니다.
- `static_uffd_page_prewarm`: UFFD memory backend로 snapshot을 load하고, predicted pages를 `UFFDIO_COPY`로 미리 채웁니다.

주의:

```text
이 실험은 non-confidential Firecracker proxy입니다.
SEV-SNP, confidential restore, NPT fault 직접 제어, Firecracker production preload는 아닙니다.
```

## 5. Commands

MinIO 직접 실행:

```bash
MINIO_ROOT_USER=root MINIO_ROOT_PASSWORD=password \
  firecracker_eval/work/minio/minio server \
  --address 172.16.0.1:19000 \
  --console-address 127.0.0.1:19011 \
  firecracker_eval/work/minio-data
```

CoFunc input upload:

```bash
.venv/bin/python - <<'PY'
from pathlib import Path
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

endpoint = "http://172.16.0.1:19000"
s3 = boto3.client(
    "s3",
    endpoint_url=endpoint,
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

Firecracker run:

```bash
.venv/bin/earlyws firecracker-eval \
  --config firecracker_eval/config.cofunc_duplicator.yaml \
  --modes baseline_ready,static_prewarm,static_page_prewarm,static_uffd_page_prewarm \
  --trials 3
```

## 6. Results

Result files:

```text
results/firecracker_cofunc_duplicator_summary.json
results/firecracker_cofunc_duplicator_summary.md
```

Median over 3 trials:

| Mode | Resume->output ms | Invoke->output ms | Minflt delta | Majflt delta | Page-preload pages | Page-preload ms | Success |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `baseline_ready` | 766.995 | 730.544 | 18388 | 1 | 0 | 0.000 | 1.0 |
| `static_prewarm` | 538.382 | 505.239 | 13746 | 1 | 0 | 0.000 | 1.0 |
| `static_page_prewarm` | 533.677 | 504.882 | 13792 | 1 | 4 | 0.112 | 1.0 |
| `static_uffd_page_prewarm` | 1763.410 | 1536.590 | 5 | 2031 | 4 | 72.534 | 1.0 |

Compared with `baseline_ready`:

| Mode | Invoke delta ms | Invoke reduction | Resume delta ms | Resume reduction | Minflt reduction |
| --- | ---: | ---: | ---: | ---: | ---: |
| `static_prewarm` | 225.305 | 30.84% | 228.613 | 29.81% | 25.25% |
| `static_page_prewarm` | 225.662 | 30.89% | 233.318 | 30.42% | 24.99% |
| `static_uffd_page_prewarm` | -806.046 | -110.34% | -996.415 | -129.91% | 99.97% |

## 7. Interpretation

What improved:

- CoFunc workload now runs against real MinIO on the host TAP network.
- Static module hints now produce module code page records.
- `static_prewarm` and `static_page_prewarm` both reduce post-restore invoke latency versus `baseline_ready` in this 3-trial run.
- File-backend page pre-read correctly reads the 4 predicted module-code pages.

What did not improve:

- `static_page_prewarm` is almost the same as `static_prewarm` because only 4 small module-code pages are being pre-read. The main improvement appears to come from pre-snapshot module/code state, not from host pre-reading many pages.
- `static_uffd_page_prewarm` reduces Firecracker process minor faults dramatically, but it is much slower because this prototype uses a user-space UFFD handler and pays high major-fault/copy overhead.

Important limitation:

```text
The current CoFunc page manifest records module code pages only.
It does not yet convert s3:UNKNOWN into input-object data pages.
Therefore the 10 MiB MinIO object is still fetched by the handler after restore.
```

The next meaningful improvement would be to make static/resource hints plus CoFunc event metadata produce guest-resident object buffers or local materialized files before snapshot, then record those object data pages too. That would test data working-set preload, not only module-code preload.

## 8. Latest Input-Independent Static Page Prediction Update

요청-specific bucket/key object data를 prewarm하지 않는 방향으로 수정했습니다.

새 정책:

```text
module_code_policy: import_closure
max_module_code_files: 512
```

의미:

1. `manifest.modules`에 있는 module을 import합니다.
2. `boto3.client`, `boto3.s3.Client.download_file` 같은 input-independent API code path에 필요한 owner modules를 manifest에 추가합니다.
3. 그 import 때문에 새로 올라온 `sys.modules` closure를 수집합니다.
4. 각 module의 `__file__` 또는 import spec origin을 찾습니다.
5. `.py`, native extension `.so` 등 module file bytes를 `materialize_bytes("module_code:<module>", ...)`로 기록합니다.
6. 실제 input object data는 사용하지 않습니다.
7. `s3:UNKNOWN`은 input-dependent라 page prediction에서 제외합니다.
8. `upload_file` 같은 write/output API도 제외합니다.

Host-local prediction artifact:

```text
results/cofunc_fn_py_duplicator_static_page_prediction.json
results/cofunc_fn_py_duplicator_static_page_prediction.md
```

Host-local prediction result for `fn_py_duplicator`:

| Metric | Value |
| --- | ---: |
| static module/API hints | 31 |
| module files read | 288 |
| module files skipped | 25 |
| page records | 288 |
| predicted pages | 1682 |
| predicted bytes | 5709843 |

이 결과는 기존 explicit module-only page manifest의 `3 records / 4 pages`보다 훨씬 넓습니다.

중요한 차이:

```text
이제 실제 input key가 가리키는 10 MiB MinIO object를 읽지 않고도,
요청 처리 시 올라올 가능성이 큰 boto3/botocore/s3transfer/stdlib/native-extension code pages를 정적으로 materialize합니다.
```

Firecracker에서 이 새 로직으로 다시 측정하려면 updated guest payload를 rootfs에 다시 설치해야 합니다.
현재 세션에서는 `sudo -n`이 비밀번호를 요구해서 rootfs 재설치를 직접 수행하지 못했습니다.

필요한 command:

```bash
sudo ./firecracker_eval/scripts/install_guest_payload.sh \
  --rootfs ./firecracker_eval/work/rootfs.ext4 \
  --app /home/ogus05/office/cofunc-artifact/testcases/testcases/fn_py_duplicator \
  --handler execute.handler

.venv/bin/earlyws firecracker-eval \
  --config firecracker_eval/config.cofunc_duplicator.yaml \
  --modes baseline_ready,static_prewarm,static_page_prewarm,static_uffd_page_prewarm \
  --trials 3 \
  --force-manifest
```

## 9. Firecracker Measurement After Import-Closure Page Prediction

Updated guest payload를 rootfs에 반영한 뒤 CoFunc `fn_py_duplicator`로 다시 측정했습니다.

실행 조건:

```text
workload: fn_py_duplicator
entry: execute.handler
MinIO endpoint: http://172.16.0.1:19000
input object: input/sample.txt, 10 MiB
trials: 3
manifest modules: 31
input object data prewarm: disabled
```

명령:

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

Compared with `baseline_ready`:

| Mode | Invoke delta ms | Invoke reduction | Resume delta ms | Resume reduction | Minflt reduction |
| --- | ---: | ---: | ---: | ---: | ---: |
| `static_prewarm` | 256.617 | 33.69% | 265.360 | 33.18% | 26.53% |
| `static_page_prewarm` | 255.515 | 33.55% | 264.602 | 33.08% | 27.24% |
| `static_uffd_page_prewarm` | -788.285 | -103.50% | -982.978 | -122.89% | 99.97% |

Page manifest after import-closure prediction:

```text
static_prewarm:
  records: 278
  pages: 1564

static_page_prewarm:
  records: 278
  pages: 1562
  unique snapshot pages pre-read: 1326
  bytes pre-read: 5431296

static_uffd_page_prewarm:
  records: 278
  pages: 1564
  UFFD preloaded pages: 1325
  UFFD on-demand faults: 3
```

해석:

- `baseline_ready` 대비 `static_prewarm`은 post-restore invoke latency를 약 33.7% 줄였습니다.
- `static_page_prewarm`도 비슷한 수준으로 줄었지만, `static_prewarm`보다 뚜렷하게 더 빠르지는 않았습니다. 현재 큰 이득은 host-side page pre-read 자체보다, snapshot 전에 boto3/botocore/s3transfer code state를 guest 안에 만들어 둔 효과에 가깝습니다.
- File-backend page preload는 1326개 snapshot page, 약 5.43 MiB를 restore 전에 읽었습니다. cost는 median 3.6 ms입니다.
- UFFD mode는 predicted pages 1325개를 실제로 preloaded하고 minor faults를 거의 제거했지만, user-space UFFD handler overhead와 major fault delta가 커서 latency는 크게 악화됐습니다.
- 이 실험은 여전히 actual `input/sample.txt` data pages를 prewarm하지 않습니다. 따라서 결과는 input-independent code/module working-set preload 효과를 보여줍니다.
