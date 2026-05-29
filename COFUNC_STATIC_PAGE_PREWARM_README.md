# CoFunc Static Page Prewarm Method

이 문서는 CoFunc Python workload에서 사용한 **정적 계측 방식**을 설명합니다. 코드 위치나 함수별 구현 세부사항보다, 어떤 분석 모델로 working set을 예측했고 그것을 어떻게 snapshot/restore 실험에 연결했는지를 중심으로 정리합니다.

## 1. 목표

목표는 handler를 실제로 실행하지 않고, source code만 보고 restore 직후 필요할 가능성이 큰 **input-independent code/module working set**을 예측하는 것입니다.

여기서 예측 대상은 request input data가 아닙니다.

```text
예측하지 않는 것:
  MinIO object bytes
  request bucket/key에 따라 달라지는 file contents
  handler 실행 중 생성되는 output file contents

예측하는 것:
  handler module code
  import될 가능성이 큰 library modules
  boto3/botocore/s3transfer 같은 S3 client stack
  PIL, cv2, chameleon 같은 workload library code
  native extension module pages
```

즉, 이 방식은 "미래 request의 data를 맞히는 것"이 아니라, "그 request를 처리할 때 거의 필요해질 code/module page를 source-level static analysis로 미리 좁히는 것"입니다.

## 2. High-Level Flow

전체 흐름은 다음과 같습니다.

```text
source code
  -> static early-unit analysis
  -> input-independent unit filtering
  -> module/code prewarm manifest
  -> guest-side module materialization
  -> page manifest recording
  -> snapshot
  -> restore-time page preload
```

중요한 원칙은 두 가지입니다.

```text
1. 정적 분석 단계에서는 target handler를 import하거나 실행하지 않는다.
2. snapshot 전 prewarm 단계에서도 handler(event)를 호출하지 않는다.
```

handler는 restore 이후 `/invoke` 단계에서만 실행됩니다.

## 3. 계측 단위: Logical Early Units

정적 계측의 기본 단위는 physical page가 아닙니다. source code에서 직접 physical page를 알 수 없기 때문입니다.

대신 먼저 **logical early unit**을 수집합니다.

대표 unit 형태:

```text
func:<module>.<function>
module:<module>
external:<library-api>
file:<path or UNKNOWN>
model:<path or UNKNOWN>
s3:<bucket/key or UNKNOWN>
unknown:<reason>
```

예:

```text
func:execute.main
module:boto3
external:boto3.client
external:boto3.s3.Client.download_file
external:cv2.imread
external:PIL.Image.open
s3:UNKNOWN
file:UNKNOWN
```

이 단계는 "어떤 page가 필요하다"를 바로 말하지 않습니다. 대신 "첫 output 전에 어떤 code/resource action이 필요할 수 있다"를 source-level로 표현합니다.

## 4. Entry에서 First Output까지 분석

분석은 configured entry handler에서 시작합니다.

예:

```text
execute.main
execute.handler
```

그 뒤 statement를 앞에서부터 따라가며, 첫 externally visible output 전에 도달할 수 있는 unit을 모읍니다.

이 분석은 **forward may analysis**입니다.

```text
forward:
  entry에서 이후 statement 방향으로 진행

may:
  어느 한 path에서라도 첫 output 전에 실행될 수 있으면 포함

join:
  branch가 있으면 양쪽 결과를 union

loop:
  loop body는 may execute로 보고 포함
```

이 때문에 결과는 "반드시 실행되는 것"만 담는 게 아니라, "첫 output 전에 실행될 가능성이 있는 것"을 보수적으로 포함합니다.

## 5. Output-Aware 분석

일반적인 reachable-code 분석과 다른 점은 **output boundary**에서 path를 멈춘다는 것입니다.

output boundary:

```text
handler return
HTTP response construction
requests.post
S3 upload/write API
boto3 put_object/upload_file
send_output/respond 같은 명시적 output API
```

규칙:

```text
output API 자체는 early unit에 포함한다.
그 output 이후의 code는 first-output 이후이므로 early set에서 제외한다.
helper function return은 output으로 보지 않는다.
entry handler return만 externally visible output으로 본다.
```

이 모델 덕분에 "함수 전체 working set"이 아니라 "첫 output 전 working set"을 예측합니다.

## 6. Python 이름과 호출 해석

Python은 import alias, function alias, method call이 많기 때문에 단순 text search로는 부족합니다.

정적 분석은 source를 실행하지 않고 다음을 해석합니다.

```text
import alias
from-import alias
module attribute call
local helper function call
function-valued variable
일부 object method call
```

예:

```text
from PIL import Image
Image.open(...)
  -> external:PIL.Image.open

import boto3
boto3.client("s3")
  -> external:boto3.client
  -> object token: boto3.s3.Client

s3_client.download_file(...)
  -> external:boto3.s3.Client.download_file
```

동적으로 확정할 수 없는 부분은 crash하지 않고 unknown으로 남깁니다.

예:

```text
unknown:unresolved_call
unknown:unsupported_assignment
unknown:unsupported_unpack
```

unknown은 precision limitation을 표시하는 것이고, handler를 실행해서 보정하지 않습니다.

## 7. External API Stub 모델

외부 library 내부까지 분석하지는 않습니다. 대신 API stub을 사용해 외부 호출의 의미를 줍니다.

예:

```text
boto3.client("s3")
  -> S3 client object 생성

S3 client download_file
  -> read-side S3 operation

S3 client upload_file
  -> output/write-side side effect

PIL.Image.open
  -> local file read

chameleon.PageTemplate / render
  -> template engine code path
```

이 stub 모델은 두 가지 역할을 합니다.

```text
1. logical early unit을 더 정확히 분류한다.
2. output/write API를 preload 대상에서 제외한다.
```

## 8. Input-Independent Filtering

정적 분석 결과 중 일부는 input-dependent입니다.

예:

```text
s3:UNKNOWN
file:UNKNOWN
```

CoFunc 함수에서는 bucket/key나 local temporary path가 event input에서 결정됩니다. 이런 data resource는 input-independent page prewarm 대상이 아닙니다.

따라서 manifest 변환 단계에서 다음은 제외합니다.

```text
request-specific S3 object
request-specific local file
output/write API
network write API
unknown concrete data path
```

대신 다음은 유지합니다.

```text
module:boto3
external:boto3.client
external:boto3.s3.Client.download_file
external:cv2.*
external:PIL.*
external:chameleon.*
func:execute.*
```

이 단계가 "input data prefetch"와 "input-independent code/module prewarm"을 구분하는 핵심입니다.

## 9. Logical Unit에서 Module-Code Hint로 변환

logical unit은 아직 page가 아닙니다. page를 만들기 위해 먼저 module-code hint로 변환합니다.

변환 예:

```text
func:execute.main
func:execute.handler
  -> execute

external:boto3.client
external:boto3.s3.Client.download_file
  -> boto3
  -> boto3.s3
  -> boto3.s3.transfer
  -> botocore.*
  -> s3transfer.*
  -> jmespath

external:cv2.imread
external:cv2.CascadeClassifier
  -> cv2

external:PIL.Image.open
external:image.filter
external:image.transpose
  -> PIL
  -> PIL.Image
  -> PIL.ImageFilter

external:chameleon.PageTemplate
external:chameleon.PageTemplate.render
  -> chameleon
  -> chameleon.PageTemplate
```

이 변환은 "이 API가 실행되면 어떤 package/module code가 필요할 가능성이 큰가"를 보수적으로 확장하는 단계입니다.

## 10. Guest-Side Materialization

정적 분석은 host에서 source를 보고 logical/module hint를 만듭니다. 하지만 page는 guest memory 안에서 생깁니다.

그래서 snapshot 전에 guest에서 다음을 수행합니다.

```text
1. manifest의 module hint를 import한다.
2. import 전후 sys.modules 차이를 이용해 import closure를 찾는다.
3. 각 module의 code file을 찾는다.
4. 해당 .py/.so file bytes를 읽는다.
5. 읽은 bytes를 guest process memory에 보존한다.
6. 그 memory buffer가 차지하는 guest pages를 page manifest로 기록한다.
```

이때 workload logic은 실행하지 않습니다.

```text
실행하지 않음:
  handler(event)
  template render
  S3 download
  S3 upload
  Image.open(input_path)
  cv2.imread(input_path)
```

실행하는 것은 import와 module-code materialization뿐입니다.

## 11. Page Manifest의 의미

page manifest는 정적 분석기가 직접 만든 physical page list가 아닙니다.

정확히는:

```text
정적 분석 -> module/code hint
guest prewarm -> 해당 code bytes를 guest memory에 materialize
page recorder -> materialized memory의 guest page와 snapshot offset 기록
```

따라서 page manifest는 "source-level static hints가 guest 안에서 만들어낸 concrete snapshot pages"입니다.

이 방식은 source code만으로 physical page를 직접 예측한다고 주장하지 않습니다.

## 12. Snapshot Boundary

snapshot은 다음 상태에서 찍습니다.

```text
guest server ready
static mode이면 module/code prewarm 완료
page manifest 기록 완료
handler는 아직 미실행
VM paused
```

즉, static mode에서는 prewarm으로 만들어진 module/code memory state가 snapshot에 포함됩니다.

baseline mode에서는 같은 snapshot boundary를 사용하지만 static module/code prewarm을 하지 않습니다.

## 13. Restore-Time 비교

비교는 두 mode를 중심으로 합니다.

```text
baseline_uffd_page_prewarm
  static predicted page preload 없음
  restore 후 필요한 pages는 UFFD on-demand fault로 로드

static_uffd_page_prewarm
  static hint에서 만들어진 page manifest를 사용
  restore 시 predicted pages를 먼저 preload
  나머지 pages만 UFFD on-demand fault로 로드
```

주요 metric:

```text
invoke-to-output latency
UFFD on-demand faults
static preloaded pages
success rate
```

prewarm 비용은 snapshot preparation cost로 보고, restore 후 invoke latency 계산에는 넣지 않습니다.

## 14. 네 개 CoFunc Workload에서의 계측 관점

중점 workload는 다음 네 개입니다.

```text
fn_py_chameleon
fn_py_duplicator
fn_py_face_detection
fn_py_image_processing
```

각 workload에서 정적 계측이 노린 대상은 다음입니다.

| Workload | 정적으로 계측한 early code/module 성격 | 제외한 input-dependent data |
| --- | --- | --- |
| `fn_py_chameleon` | template engine module, Chameleon import closure | event의 row/column 값으로 만들어지는 rendered table |
| `fn_py_duplicator` | boto3/botocore/s3transfer S3 client stack | MinIO `input/sample.txt` object bytes |
| `fn_py_face_detection` | boto3 stack, OpenCV `cv2` module/native code | input image object, cascade XML object bytes |
| `fn_py_image_processing` | boto3 stack, Pillow `PIL.Image` / `PIL.ImageFilter` code | input image object and generated output image bytes |

## 15. 결과 요약

3-trial median 기준 결과:

| Workload | Baseline invoke ms | Static invoke ms | Latency reduction | Fault reduction | Static preloaded pages |
| --- | ---: | ---: | ---: | ---: | ---: |
| `fn_py_chameleon` | 624.836 | 288.160 | 53.88% | 37.10% | 418 |
| `fn_py_duplicator` | 2038.167 | 1539.478 | 24.47% | 28.21% | 1323 |
| `fn_py_face_detection` | 5415.785 | 2998.771 | 44.63% | 42.72% | 6198 |
| `fn_py_image_processing` | 8071.508 | 7707.857 | 4.51% | 10.01% | 1484 |

`fn_py_image_processing`은 256 MiB guest memory에서 static UFFD trial이 OOM으로 실패했기 때문에, 최종 결과는 512 MiB로 재실행한 값입니다.

## 16. 정확한 Claim

이 실험에서 할 수 있는 정확한 주장은 다음입니다.

```text
정적 분석은 request input에 의존하지 않는 early code/module units를 예측한다.
guest prewarm은 그 units에 해당하는 module/code bytes를 snapshot 전에 materialize한다.
page recorder는 그 materialized memory의 snapshot pages를 기록한다.
restore-time UFFD preload는 기록된 predicted pages를 먼저 로드한다.
그 결과, 선택한 CoFunc Python workload에서 invoke latency와 on-demand faults가 감소했다.
```

하지 말아야 할 주장은 다음입니다.

```text
request-specific MinIO object data를 preload했다.
handler를 snapshot 전에 실행했다.
template render나 image processing을 snapshot 전에 실행했다.
source code만으로 exact physical pages를 직접 예측했다.
NPT fault를 직접 제어했다.
SEV-SNP/confidential restore를 구현했다.
production-grade Firecracker prefetch를 구현했다.
```

