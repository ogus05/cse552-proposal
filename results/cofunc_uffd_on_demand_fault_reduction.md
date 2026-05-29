# CoFunc UFFD On-Demand Fault Reduction

대상 workload:

```text
/home/ogus05/office/cofunc-artifact/testcases/testcases/fn_py_duplicator
entry: execute.handler
```

실험은 real MinIO를 host TAP IP에서 띄운 상태로 실행했습니다.

```text
endpoint_url: http://172.16.0.1:19000
input object: input/sample.txt
input size: 10 MiB
```

비교한 mode:

- `baseline_uffd_page_prewarm`: UFFD backend를 쓰지만 static page manifest는 비어 있습니다.
- `static_uffd_page_prewarm`: input-independent module/code page manifest를 이용해 UFFD handler가 predicted pages를 먼저 채웁니다.

실행 명령:

```bash
.venv/bin/earlyws firecracker-eval \
  --config firecracker_eval/config.cofunc_duplicator.yaml \
  --modes baseline_uffd_page_prewarm,static_uffd_page_prewarm \
  --trials 3 \
  --force-manifest
```

결과 파일:

```text
results/firecracker_cofunc_duplicator_summary.json
results/firecracker_cofunc_duplicator_summary.md
```

## 1. On-Demand Fault Reduction

Median over 3 trials:

| Metric | baseline UFFD | static UFFD | Delta | Reduction |
| --- | ---: | ---: | ---: | ---: |
| UFFD on-demand faults | 21920 | 15532 | 6388 | 29.14% |
| UFFD on-demand pages | 21920 | 15532 | 6388 | 29.14% |
| UFFD on-demand bytes | 89784320 | 63619072 | 26165248 | 29.14% |
| UFFD preloaded pages | 0 | 1326 | +1326 | n/a |
| UFFD preloaded bytes | 0 | 5431296 | +5431296 | n/a |

요약하면 static page manifest를 사용했을 때 restore 이후 on-demand로 처리된 UFFD page fault가 median 기준 약 6.4k개 줄었습니다.

```text
21920 faults -> 15532 faults
reduction: 6388 faults
reduction_pct: 29.14%
```

4 KiB page 기준 bytes 감소량은 다음과 같습니다.

```text
89784320 bytes -> 63619072 bytes
reduction: 26165248 bytes
```

## 2. Latency And Host Faults

Median over 3 trials:

| Metric | baseline UFFD | static UFFD | Delta | Reduction |
| --- | ---: | ---: | ---: | ---: |
| resume->output ms | 2506.067 | 1814.060 | 692.007 | 27.61% |
| invoke->output ms | 2065.491 | 1550.944 | 514.548 | 24.91% |
| Firecracker majflt delta | 3743 | 2030 | 1713 | 45.77% |
| Firecracker minflt delta | 9 | 4 | 5 | 55.56% |

이번 재실행에서는 static UFFD page prewarm이 on-demand fault뿐 아니라 post-restore latency도 줄였습니다.

## 3. Important Implementation Fix

이전 집계에는 UFFD stats를 snapshot load 직후에 읽는 문제가 있었습니다. 그 시점에는 handler 실행 중 발생한 on-demand fault가 아직 반영되지 않아서, summary의 `median_uffd_on_demand_faults`가 실제보다 작게 보일 수 있었습니다.

수정 내용:

- trial row를 만들 때 초기 UFFD stats를 기록합니다.
- Firecracker VM을 stop하고 UFFD handler를 stop한 뒤, 최종 `uffd-*.stats.json`을 다시 읽습니다.
- 같은 trial row의 UFFD fields를 최종 stats로 갱신합니다.
- summary에 `median_uffd_on_demand_faults`, `median_uffd_on_demand_pages`, `median_uffd_on_demand_bytes`를 포함합니다.
- Markdown summary에도 UFFD on-demand faults/bytes 컬럼을 추가했습니다.

검증:

```text
60 passed
```

## 4. Interpretation

이번 숫자는 다음 claim을 뒷받침합니다.

```text
Input-specific MinIO object data를 prewarm하지 않아도,
input-independent module/code page manifest를 UFFD preload에 사용하면
restore 이후 on-demand page fault 수가 줄어든다.
```

다만 이 결과는 local Firecracker/UFFD prototype 기준입니다.

- SEV-SNP 결과가 아닙니다.
- NPT fault를 production VMM 경로에서 직접 최적화한 결과가 아닙니다.
- input object data page를 미리 읽은 결과가 아닙니다.
- UFFD handler overhead가 아직 있으므로 production-grade latency claim은 아닙니다.
