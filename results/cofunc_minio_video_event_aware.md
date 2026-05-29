# CoFunc Real MinIO Snapshot-Prewarm Comparison

The main metric is `post_snapshot_invoke_ms`. Handler import and static prewarm happen before the modeled snapshot boundary. MinIO prewarm uses real `boto3.get_object` reads against local MinIO.

Resource key policy: `event-aware`. `s3:UNKNOWN` units may be concretized with `param.json` bucket/key hints, so this is not input-independent.

## Comparisons

| Workload | Mode | Baseline ms | Mode ms | Delta ms | Reduction % | Baseline GETs | Mode GETs | GET Delta | Cache Hits | Cache Misses | Prewarm GETs | Prewarm Bytes | Invoke Cache Bytes | Invoke MinIO Bytes | Trials |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fn_py_video_processing | static_data_prewarm | 25485.105728 | 24910.311925 | 574.793803 | 2.255411 | 1.0 | 0.0 | 1.0 | 1.0 | 0.0 | 1.0 | 10498677.0 | 10498677.0 | 0.0 | 1 |
| fn_py_video_processing | static_full_prewarm | 25485.105728 | 24792.825728 | 692.28 | 2.71641 | 1.0 | 0.0 | 1.0 | 1.0 | 0.0 | 1.0 | 10498677.0 | 10498677.0 | 0.0 | 1 |

## Mode Summary

| Workload | Mode | Status | Median post-snapshot ms | Median prewarm ms | Success | Trials | Error |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| fn_py_video_processing | baseline_ready | ok | 25485.105728 | 0.001949 | 1 | 1 |  |
| fn_py_video_processing | static_data_prewarm | ok | 24910.311925 | 187.108508 | 1 | 1 |  |
| fn_py_video_processing | static_full_prewarm | ok | 24792.825728 | 190.826719 | 1 | 1 |  |
