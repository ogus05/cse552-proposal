# CoFunc Real MinIO Snapshot-Prewarm Comparison

The main metric is `post_snapshot_invoke_ms`. Handler import and static prewarm happen before the modeled snapshot boundary. MinIO prewarm uses real `boto3.get_object` reads against local MinIO.

## Comparisons

| Workload | Mode | Baseline ms | Mode ms | Delta ms | Reduction % | Prewarm ms | S3 hits | S3 misses | Bytes read | Trials |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fn_py_face_detection | static_data_prewarm | 320.945556 | 129.046835 | 191.898721 | 59.791674 | 212.773409 | 2.0 | 0.0 | 1216652.0 | 1 |
| fn_py_face_detection | static_full_prewarm | 320.945556 | 121.457566 | 199.48799 | 62.156333 | 212.559981 | 2.0 | 0.0 | 1216652.0 | 1 |
| fn_py_video_processing | static_data_prewarm | 25010.011884 | 23807.887702 | 1202.124182 | 4.806572 | 201.630357 | 1.0 | 0.0 | 10498677.0 | 1 |
| fn_py_video_processing | static_full_prewarm | 25010.011884 | 23597.609976 | 1412.401908 | 5.647346 | 209.66043 | 1.0 | 0.0 | 10498677.0 | 1 |

## Mode Summary

| Workload | Mode | Status | Median post-snapshot ms | Median prewarm ms | Success | Trials | Error |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| fn_py_face_detection | baseline_ready | ok | 320.945556 | 0.00308 | 1 | 1 |  |
| fn_py_face_detection | static_data_prewarm | ok | 129.046835 | 212.773409 | 1 | 1 |  |
| fn_py_face_detection | static_full_prewarm | ok | 121.457566 | 212.559981 | 1 | 1 |  |
| fn_py_video_processing | baseline_ready | ok | 25010.011884 | 0.001813 | 1 | 1 |  |
| fn_py_video_processing | static_data_prewarm | ok | 23807.887702 | 201.630357 | 1 | 1 |  |
| fn_py_video_processing | static_full_prewarm | ok | 23597.609976 | 209.66043 | 1 | 1 |  |
