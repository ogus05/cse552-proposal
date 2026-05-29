# CoFunc Real MinIO Snapshot-Prewarm Comparison

The main metric is `post_snapshot_invoke_ms`. Handler import and static prewarm happen before the modeled snapshot boundary. MinIO prewarm uses real `boto3.get_object` reads against local MinIO.

Resource key policy: `event-aware`. `s3:UNKNOWN` units may be concretized with `param.json` bucket/key hints, so this is not input-independent.

## Comparisons

| Workload | Mode | Baseline ms | Mode ms | Delta ms | Reduction % | Baseline GETs | Mode GETs | GET Delta | Cache Hits | Cache Misses | Prewarm GETs | Prewarm Bytes | Invoke Cache Bytes | Invoke MinIO Bytes | Trials |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fn_py_duplicator | static_data_prewarm | 362.77575 | 228.519815 | 134.255935 | 37.007968 | 1.0 | 0.0 | 1.0 | 1.0 | 0.0 | 1.0 | 10485760.0 | 10485760.0 | 0.0 | 3 |
| fn_py_duplicator | static_full_prewarm | 362.77575 | 236.760119 | 126.015631 | 34.736509 | 1.0 | 0.0 | 1.0 | 1.0 | 0.0 | 1.0 | 10485760.0 | 10485760.0 | 0.0 | 3 |
| fn_py_face_detection | static_data_prewarm | 302.229696 | 112.553533 | 189.676163 | 62.758943 | 2.0 | 0.0 | 2.0 | 2.0 | 0.0 | 2.0 | 1216652.0 | 1216652.0 | 0.0 | 3 |
| fn_py_face_detection | static_full_prewarm | 302.229696 | 111.865573 | 190.364123 | 62.986571 | 2.0 | 0.0 | 2.0 | 2.0 | 0.0 | 2.0 | 1216652.0 | 1216652.0 | 0.0 | 3 |
| fn_py_image_processing | static_data_prewarm | 2909.866229 | 2793.895224 | 115.971005 | 3.985441 | 1.0 | 0.0 | 1.0 | 1.0 | 0.0 | 1.0 | 2853364.0 | 2853364.0 | 0.0 | 3 |
| fn_py_image_processing | static_full_prewarm | 2909.866229 | 2786.583021 | 123.283208 | 4.236731 | 1.0 | 0.0 | 1.0 | 1.0 | 0.0 | 1.0 | 2853364.0 | 2853364.0 | 0.0 | 3 |
| fn_py_thumbnailer | static_data_prewarm | 93.20365 | 80.57249 | 12.63116 | 13.552216 | 1.0 | 0.0 | 1.0 | 1.0 | 0.0 | 1.0 | 3578502.0 | 3578502.0 | 0.0 | 3 |
| fn_py_thumbnailer | static_full_prewarm | 93.20365 | 81.463715 | 11.739935 | 12.596003 | 1.0 | 0.0 | 1.0 | 1.0 | 0.0 | 1.0 | 3578502.0 | 3578502.0 | 0.0 | 3 |

## Mode Summary

| Workload | Mode | Status | Median post-snapshot ms | Median prewarm ms | Success | Trials | Error |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| fn_py_duplicator | baseline_ready | ok | 362.77575 | 0.001432 | 3 | 3 |  |
| fn_py_duplicator | static_data_prewarm | ok | 228.519815 | 127.362537 | 3 | 3 |  |
| fn_py_duplicator | static_full_prewarm | ok | 236.760119 | 128.869967 | 3 | 3 |  |
| fn_py_face_detection | baseline_ready | ok | 302.229696 | 0.001839 | 3 | 3 |  |
| fn_py_face_detection | static_data_prewarm | ok | 112.553533 | 197.465234 | 3 | 3 |  |
| fn_py_face_detection | static_full_prewarm | ok | 111.865573 | 197.713393 | 3 | 3 |  |
| fn_py_image_processing | baseline_ready | ok | 2909.866229 | 0.001436 | 3 | 3 |  |
| fn_py_image_processing | static_data_prewarm | ok | 2793.895224 | 126.541923 | 3 | 3 |  |
| fn_py_image_processing | static_full_prewarm | ok | 2786.583021 | 126.899356 | 3 | 3 |  |
| fn_py_thumbnailer | baseline_ready | ok | 93.20365 | 0.001667 | 3 | 3 |  |
| fn_py_thumbnailer | static_data_prewarm | ok | 80.57249 | 130.229514 | 3 | 3 |  |
| fn_py_thumbnailer | static_full_prewarm | ok | 81.463715 | 137.765369 | 3 | 3 |  |
