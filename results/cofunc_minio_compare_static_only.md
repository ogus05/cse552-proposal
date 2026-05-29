# CoFunc Real MinIO Snapshot-Prewarm Comparison

The main metric is `post_snapshot_invoke_ms`. Handler import and static prewarm happen before the modeled snapshot boundary. MinIO prewarm uses real `boto3.get_object` reads against local MinIO.

Resource key policy: `static-only`. `s3:UNKNOWN` units are skipped, so request/input bucket-key values are not used for prewarm.

## Comparisons

| Workload | Mode | Baseline ms | Mode ms | Delta ms | Reduction % | Baseline GETs | Mode GETs | GET Delta | Cache Hits | Cache Misses | Prewarm GETs | Prewarm Bytes | Invoke Cache Bytes | Invoke MinIO Bytes | Trials |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fn_py_duplicator | static_data_prewarm | 367.725316 | 363.05696 | 4.668356 | 1.269523 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 0.0 | 0.0 | 0.0 | 10485760.0 | 3 |
| fn_py_duplicator | static_full_prewarm | 367.725316 | 366.242822 | 1.482494 | 0.403153 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 0.0 | 0.0 | 0.0 | 10485760.0 | 3 |
| fn_py_face_detection | static_data_prewarm | 296.89848 | 305.976795 | -9.078315 | -3.057717 | 2.0 | 2.0 | 0.0 | 0.0 | 2.0 | 0.0 | 0.0 | 0.0 | 1216652.0 | 3 |
| fn_py_face_detection | static_full_prewarm | 296.89848 | 307.566292 | -10.667812 | -3.593084 | 2.0 | 2.0 | 0.0 | 0.0 | 2.0 | 0.0 | 0.0 | 0.0 | 1216652.0 | 3 |
| fn_py_image_processing | static_data_prewarm | 2923.28744 | 2927.358161 | -4.070721 | -0.139251 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 0.0 | 0.0 | 0.0 | 2853364.0 | 3 |
| fn_py_image_processing | static_full_prewarm | 2923.28744 | 2945.293381 | -22.005941 | -0.752781 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 0.0 | 0.0 | 0.0 | 2853364.0 | 3 |
| fn_py_thumbnailer | static_data_prewarm | 89.775401 | 91.215927 | -1.440526 | -1.604589 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 0.0 | 0.0 | 0.0 | 3578502.0 | 3 |
| fn_py_thumbnailer | static_full_prewarm | 89.775401 | 93.883376 | -4.107975 | -4.575836 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 0.0 | 0.0 | 0.0 | 3578502.0 | 3 |

## Mode Summary

| Workload | Mode | Status | Median post-snapshot ms | Median prewarm ms | Success | Trials | Error |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| fn_py_duplicator | baseline_ready | ok | 367.725316 | 0.001487 | 3 | 3 |  |
| fn_py_duplicator | static_data_prewarm | ok | 363.05696 | 0.010078 | 3 | 3 |  |
| fn_py_duplicator | static_full_prewarm | ok | 366.242822 | 0.233906 | 3 | 3 |  |
| fn_py_face_detection | baseline_ready | ok | 296.89848 | 0.002014 | 3 | 3 |  |
| fn_py_face_detection | static_data_prewarm | ok | 305.976795 | 0.022208 | 3 | 3 |  |
| fn_py_face_detection | static_full_prewarm | ok | 307.566292 | 1.758806 | 3 | 3 |  |
| fn_py_image_processing | baseline_ready | ok | 2923.28744 | 0.001591 | 3 | 3 |  |
| fn_py_image_processing | static_data_prewarm | ok | 2927.358161 | 0.018909 | 3 | 3 |  |
| fn_py_image_processing | static_full_prewarm | ok | 2945.293381 | 1.266601 | 3 | 3 |  |
| fn_py_thumbnailer | baseline_ready | ok | 89.775401 | 0.00153 | 3 | 3 |  |
| fn_py_thumbnailer | static_data_prewarm | ok | 91.215927 | 0.020047 | 3 | 3 |  |
| fn_py_thumbnailer | static_full_prewarm | ok | 93.883376 | 1.306668 | 3 | 3 |  |
