# CoFunc Multi-Workload Results

이 문서는 CoFunc Python workload 여러 개를 실행한 local MinIO snapshot-proxy 결과와, 같은 workload들에 대한 input-independent static page prediction 결과를 정리합니다.

## Scope

- 실행 방식: local subprocess + real MinIO proxy
- 비교 mode: `baseline_ready` vs `static_module_prewarm`
- trials: 3 per mode per workload
- resource policy: `static-only`
- 실제 input object data prewarm: disabled
- Firecracker multi-workload run: workload마다 rootfs 앱 재설치가 필요하며 현재 세션의 `sudo -n`은 password를 요구해서 수행하지 않았습니다.

## Execution Summary

- selected workloads: `10`
- successful comparisons: `8`
- failed comparisons: `2`
- improved among successful: `4`
- regressed among successful: `4`

## Local MinIO Execution Results

| Workload | Status | Baseline ms | Static-module ms | Delta ms | Reduction % | Baseline GETs | Static GETs | Note |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `fn_py_chameleon` | ok | 102.14484 | 102.268438 | -0.123598 | -0.121003 | 0.0 | 0.0 | regressed/noise |
| `fn_py_compression` | error |  |  |  |  |  |  | failed; see summary CSV/JSON |
| `fn_py_duplicator` | ok | 366.197232 | 365.777714 | 0.419518 | 0.114561 | 1.0 | 1.0 | improved |
| `fn_py_face_detection` | ok | 303.21383 | 292.711513 | 10.502317 | 3.463667 | 2.0 | 2.0 | improved |
| `fn_py_gzip` | ok | 8018.090594 | 7999.034025 | 19.056569 | 0.23767 | 0.0 | 0.0 | improved |
| `fn_py_image_processing` | ok | 2916.43965 | 2920.318592 | -3.878942 | -0.133003 | 1.0 | 1.0 | regressed/noise |
| `fn_py_json` | error |  |  |  |  |  |  | failed; see summary CSV/JSON |
| `fn_py_pyaes` | ok | 78.196077 | 78.840583 | -0.644506 | -0.824218 | 0.0 | 0.0 | regressed/noise |
| `fn_py_thumbnailer` | ok | 100.799149 | 102.192779 | -1.39363 | -1.382581 | 1.0 | 1.0 | regressed/noise |
| `fn_py_video_processing` | ok | 25306.760811 | 25010.856448 | 295.904363 | 1.16927 | 1.0 | 1.0 | improved |

## Static Page Prediction Results

Input-dependent object data is excluded. These are module/API import-closure pages predicted without calling handlers.

| Workload | Status | Static modules | Module files | Predicted pages | Predicted bytes |
| --- | --- | ---: | ---: | ---: | ---: |
| `fn_py_chameleon` | ok | 4 | 95 | 553 | 1861726 |
| `fn_py_compression` | ok | 7 | 183 | 1245 | 4361921 |
| `fn_py_duplicator` | ok | 31 | 288 | 1676 | 5709843 |
| `fn_py_face_detection` | ok | 34 | 386 | 4868 | 18374962 |
| `fn_py_gzip` | ok | 4 | 4 | 32790 | 134285454 |
| `fn_py_image_processing` | ok | 36 | 299 | 2559 | 9250775 |
| `fn_py_json` | ok | 5 | 47 | 360 | 1279445 |
| `fn_py_pyaes` | ok | 2 | 11 | 49 | 156444 |
| `fn_py_thumbnailer` | ok | 6 | 192 | 2103 | 7830283 |
| `fn_py_video_processing` | ok | 34 | 386 | 4867 | 18375508 |

## Interpretation

- `static_module_prewarm` improved 4 of the 8 successful local execution comparisons.
- The largest local improvements were `fn_py_video_processing` (+295.9 ms, 1.17%), `fn_py_gzip` (+19.1 ms, 0.24%), and `fn_py_face_detection` (+10.5 ms, 3.46%).
- `fn_py_duplicator` changed only slightly in local subprocess mode (+0.42 ms, 0.11%), while Firecracker for the same function previously showed much larger benefit because snapshot/restore page state matters more there.
- MinIO GET counts did not decrease in this run because `static-only` intentionally skips `s3:UNKNOWN` and does not prewarm input-specific object data.
- Static page prediction succeeded for all 10 selected workloads and produced hundreds to thousands of candidate input-independent code/module pages for dependency-heavy functions.

## Failed Local Executions

- `fn_py_compression`: local wrapper compatibility issue, `BytesIO` lacks `release_conn` expected by that handler path.
- `fn_py_json`: handler attempted a URL connection that was refused in the local environment.

## Output Files

- `results/cofunc_multi_static_module_compare.json`
- `results/cofunc_multi_static_module_compare.csv`
- `results/cofunc_multi_static_module_compare.summary.csv`
- `results/cofunc_multi_static_module_compare.md`
- `results/cofunc_multi_static_page_prediction.json`
- `results/cofunc_multi_static_page_prediction.csv`
- `results/cofunc_multi_static_page_prediction.md`
