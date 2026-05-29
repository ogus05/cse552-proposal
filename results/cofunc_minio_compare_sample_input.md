# CoFunc Real MinIO Snapshot-Prewarm Comparison

The main metric is `post_snapshot_invoke_ms`. Handler import and static prewarm happen before the modeled snapshot boundary. MinIO prewarm uses real `boto3.get_object` reads against local MinIO.

Resource key policy: `sample-input`. `s3:UNKNOWN` units may be concretized with `param.json` bucket/key hints, so this is not input-independent.

## Comparisons

| Workload | Mode | Baseline ms | Mode ms | Delta ms | Reduction % | Baseline GETs | Mode GETs | GET Delta | Cache Hits | Cache Misses | Prewarm GETs | Prewarm Bytes | Invoke Cache Bytes | Invoke MinIO Bytes | Trials |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fn_py_duplicator | static_data_prewarm | 362.809145 | 234.61539 | 128.193755 | 35.333661 | 1.0 | 0.0 | 1.0 | 1.0 | 0.0 | 1.0 | 10485760.0 | 10485760.0 | 0.0 | 3 |
| fn_py_duplicator | static_full_prewarm | 362.809145 | 228.623863 | 134.185282 | 36.985088 | 1.0 | 0.0 | 1.0 | 1.0 | 0.0 | 1.0 | 10485760.0 | 10485760.0 | 0.0 | 3 |
| fn_py_face_detection | static_data_prewarm | 302.09147 | 106.286728 | 195.804742 | 64.816376 | 2.0 | 0.0 | 2.0 | 2.0 | 0.0 | 2.0 | 1216652.0 | 1216652.0 | 0.0 | 3 |
| fn_py_face_detection | static_full_prewarm | 302.09147 | 108.485069 | 193.606401 | 64.088669 | 2.0 | 0.0 | 2.0 | 2.0 | 0.0 | 2.0 | 1216652.0 | 1216652.0 | 0.0 | 3 |
| fn_py_image_processing | static_data_prewarm | 2927.622384 | 2809.050152 | 118.572232 | 4.05012 | 1.0 | 0.0 | 1.0 | 1.0 | 0.0 | 1.0 | 2853364.0 | 2853364.0 | 0.0 | 3 |
| fn_py_image_processing | static_full_prewarm | 2927.622384 | 2800.558748 | 127.063636 | 4.340165 | 1.0 | 0.0 | 1.0 | 1.0 | 0.0 | 1.0 | 2853364.0 | 2853364.0 | 0.0 | 3 |
| fn_py_thumbnailer | static_data_prewarm | 93.562856 | 79.372208 | 14.190648 | 15.166968 | 1.0 | 0.0 | 1.0 | 1.0 | 0.0 | 1.0 | 3578502.0 | 3578502.0 | 0.0 | 3 |
| fn_py_thumbnailer | static_full_prewarm | 93.562856 | 80.075858 | 13.486998 | 14.414906 | 1.0 | 0.0 | 1.0 | 1.0 | 0.0 | 1.0 | 3578502.0 | 3578502.0 | 0.0 | 3 |

## Mode Summary

| Workload | Mode | Status | Median post-snapshot ms | Median prewarm ms | Success | Trials | Error |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| fn_py_duplicator | baseline_ready | ok | 362.809145 | 0.001467 | 3 | 3 |  |
| fn_py_duplicator | static_data_prewarm | ok | 234.61539 | 126.450351 | 3 | 3 |  |
| fn_py_duplicator | static_full_prewarm | ok | 228.623863 | 127.77063 | 3 | 3 |  |
| fn_py_face_detection | baseline_ready | ok | 302.09147 | 0.00236 | 3 | 3 |  |
| fn_py_face_detection | static_data_prewarm | ok | 106.286728 | 201.121971 | 3 | 3 |  |
| fn_py_face_detection | static_full_prewarm | ok | 108.485069 | 201.084921 | 3 | 3 |  |
| fn_py_image_processing | baseline_ready | ok | 2927.622384 | 0.00155 | 3 | 3 |  |
| fn_py_image_processing | static_data_prewarm | ok | 2809.050152 | 126.55224 | 3 | 3 |  |
| fn_py_image_processing | static_full_prewarm | ok | 2800.558748 | 129.572636 | 3 | 3 |  |
| fn_py_thumbnailer | baseline_ready | ok | 93.562856 | 0.001409 | 3 | 3 |  |
| fn_py_thumbnailer | static_data_prewarm | ok | 79.372208 | 129.254096 | 3 | 3 |  |
| fn_py_thumbnailer | static_full_prewarm | ok | 80.075858 | 134.440977 | 3 | 3 |  |
