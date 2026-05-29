# CoFunc Real MinIO Snapshot-Prewarm Comparison

The main metric is `post_snapshot_invoke_ms`. Handler import and static prewarm happen before the modeled snapshot boundary. MinIO prewarm uses real `boto3.get_object` reads against local MinIO.

Resource key policy: `sample-mismatch`. `s3:UNKNOWN` units are concretized with fake input keys different from the invoke input; shared non-input artifacts may still hit.

## Comparisons

| Workload | Mode | Baseline ms | Mode ms | Delta ms | Reduction % | Baseline GETs | Mode GETs | GET Delta | Cache Hits | Cache Misses | Prewarm GETs | Prewarm Bytes | Invoke Cache Bytes | Invoke MinIO Bytes | Trials |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fn_py_duplicator | static_data_prewarm | 267.035407 | 264.180201 | 2.855206 | 1.069224 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 1.0 | 10485760.0 | 0.0 | 10485760.0 | 3 |
| fn_py_duplicator | static_full_prewarm | 267.035407 | 263.681312 | 3.354095 | 1.256049 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 1.0 | 10485760.0 | 0.0 | 10485760.0 | 3 |
| fn_py_face_detection | static_data_prewarm | 128.724641 | 120.598711 | 8.12593 | 6.312645 | 2.0 | 1.0 | 1.0 | 1.0 | 1.0 | 2.0 | 1216652.0 | 930127.0 | 286525.0 | 3 |
| fn_py_face_detection | static_full_prewarm | 128.724641 | 119.264595 | 9.460046 | 7.349056 | 2.0 | 1.0 | 1.0 | 1.0 | 1.0 | 2.0 | 1216652.0 | 930127.0 | 286525.0 | 3 |
| fn_py_image_processing | static_data_prewarm | 2835.904846 | 2832.12649 | 3.778356 | 0.133233 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 1.0 | 2853364.0 | 0.0 | 2853364.0 | 3 |
| fn_py_image_processing | static_full_prewarm | 2835.904846 | 2801.11888 | 34.785966 | 1.226627 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 1.0 | 2853364.0 | 0.0 | 2853364.0 | 3 |
| fn_py_thumbnailer | static_data_prewarm | 88.586305 | 90.567567 | -1.981262 | -2.236533 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 1.0 | 3578502.0 | 0.0 | 3578502.0 | 3 |
| fn_py_thumbnailer | static_full_prewarm | 88.586305 | 95.141441 | -6.555136 | -7.399717 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 1.0 | 3578502.0 | 0.0 | 3578502.0 | 3 |

## Mode Summary

| Workload | Mode | Status | Median post-snapshot ms | Median prewarm ms | Success | Trials | Error |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| fn_py_duplicator | baseline_ready | ok | 267.035407 | 0.003432 | 3 | 3 |  |
| fn_py_duplicator | static_data_prewarm | ok | 264.180201 | 53.78874 | 3 | 3 |  |
| fn_py_duplicator | static_full_prewarm | ok | 263.681312 | 55.604994 | 3 | 3 |  |
| fn_py_face_detection | baseline_ready | ok | 128.724641 | 0.002267 | 3 | 3 |  |
| fn_py_face_detection | static_data_prewarm | ok | 120.598711 | 26.065812 | 3 | 3 |  |
| fn_py_face_detection | static_full_prewarm | ok | 119.264595 | 28.275964 | 3 | 3 |  |
| fn_py_image_processing | baseline_ready | ok | 2835.904846 | 0.002607 | 3 | 3 |  |
| fn_py_image_processing | static_data_prewarm | ok | 2832.12649 | 24.587125 | 3 | 3 |  |
| fn_py_image_processing | static_full_prewarm | ok | 2801.11888 | 25.213891 | 3 | 3 |  |
| fn_py_thumbnailer | baseline_ready | ok | 88.586305 | 0.00358 | 3 | 3 |  |
| fn_py_thumbnailer | static_data_prewarm | ok | 90.567567 | 29.770465 | 3 | 3 |  |
| fn_py_thumbnailer | static_full_prewarm | ok | 95.141441 | 28.224517 | 3 | 3 |  |
