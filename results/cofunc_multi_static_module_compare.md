# CoFunc Real MinIO Snapshot-Prewarm Comparison

The main metric is `post_snapshot_invoke_ms`. Handler import and static prewarm happen before the modeled snapshot boundary. MinIO prewarm uses real `boto3.get_object` reads against local MinIO.

Resource key policy: `static-only`. `s3:UNKNOWN` units are skipped, so request/input bucket-key values are not used for prewarm.

## Comparisons

| Workload | Mode | Baseline ms | Mode ms | Delta ms | Reduction % | Baseline GETs | Mode GETs | GET Delta | Cache Hits | Cache Misses | Prewarm GETs | Prewarm Bytes | Prewarm Pages | Offset Pages | Invoke Cache Bytes | Invoke MinIO Bytes | Trials |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fn_py_chameleon | static_module_prewarm | 102.14484 | 102.268438 | -0.123598 | -0.121003 | 0.0 | 0.0 | 0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 3 |
| fn_py_compression | static_module_prewarm |  |  |  |  |  |  | 0 |  |  |  |  |  |  |  |  | 3 |
| fn_py_duplicator | static_module_prewarm | 366.197232 | 365.777714 | 0.419518 | 0.114561 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 10485760.0 | 3 |
| fn_py_face_detection | static_module_prewarm | 303.21383 | 292.711513 | 10.502317 | 3.463667 | 2.0 | 2.0 | 0.0 | 0.0 | 2.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 1216652.0 | 3 |
| fn_py_gzip | static_module_prewarm | 8018.090594 | 7999.034025 | 19.056569 | 0.23767 | 0.0 | 0.0 | 0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 3 |
| fn_py_image_processing | static_module_prewarm | 2916.43965 | 2920.318592 | -3.878942 | -0.133003 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 2853364.0 | 3 |
| fn_py_json | static_module_prewarm |  |  |  |  |  |  | 0 |  |  |  |  |  |  |  |  | 3 |
| fn_py_pyaes | static_module_prewarm | 78.196077 | 78.840583 | -0.644506 | -0.824218 | 0.0 | 0.0 | 0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 3 |
| fn_py_thumbnailer | static_module_prewarm | 100.799149 | 102.192779 | -1.39363 | -1.382581 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 3578502.0 | 3 |
| fn_py_video_processing | static_module_prewarm | 25306.760811 | 25010.856448 | 295.904363 | 1.16927 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 10498677.0 | 3 |

## Mode Summary

| Workload | Mode | Status | Median post-snapshot ms | Median prewarm ms | Success | Trials | Error |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| fn_py_chameleon | baseline_ready | ok | 102.14484 | 0.001585 | 3 | 3 |  |
| fn_py_chameleon | static_module_prewarm | ok | 102.268438 | 0.30275 | 3 | 3 |  |
| fn_py_compression | baseline_ready | error |  |  | 0 | 3 | AttributeError: '_io.BytesIO' object has no attribute 'release_conn' |
| fn_py_compression | static_module_prewarm | error |  |  | 0 | 3 | AttributeError: '_io.BytesIO' object has no attribute 'release_conn' |
| fn_py_duplicator | baseline_ready | ok | 366.197232 | 0.001467 | 3 | 3 |  |
| fn_py_duplicator | static_module_prewarm | ok | 365.777714 | 0.223398 | 3 | 3 |  |
| fn_py_face_detection | baseline_ready | ok | 303.21383 | 0.001958 | 3 | 3 |  |
| fn_py_face_detection | static_module_prewarm | ok | 292.711513 | 1.217032 | 3 | 3 |  |
| fn_py_gzip | baseline_ready | ok | 8018.090594 | 0.001517 | 3 | 3 |  |
| fn_py_gzip | static_module_prewarm | ok | 7999.034025 | 0.514695 | 3 | 3 |  |
| fn_py_image_processing | baseline_ready | ok | 2916.43965 | 0.001669 | 3 | 3 |  |
| fn_py_image_processing | static_module_prewarm | ok | 2920.318592 | 1.250422 | 3 | 3 |  |
| fn_py_json | baseline_ready | error |  |  | 0 | 3 | URLError: <urlopen error [Errno 111] Connection refused> |
| fn_py_json | static_module_prewarm | error |  |  | 0 | 3 | URLError: <urlopen error [Errno 111] Connection refused> |
| fn_py_pyaes | baseline_ready | ok | 78.196077 | 0.001701 | 3 | 3 |  |
| fn_py_pyaes | static_module_prewarm | ok | 78.840583 | 0.5047 | 3 | 3 |  |
| fn_py_thumbnailer | baseline_ready | ok | 100.799149 | 0.001523 | 3 | 3 |  |
| fn_py_thumbnailer | static_module_prewarm | ok | 102.192779 | 1.288319 | 3 | 3 |  |
| fn_py_video_processing | baseline_ready | ok | 25306.760811 | 0.002005 | 3 | 3 |  |
| fn_py_video_processing | static_module_prewarm | ok | 25010.856448 | 3.043092 | 3 | 3 |  |
