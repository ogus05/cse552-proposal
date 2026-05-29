# CoFunc Real MinIO Snapshot-Prewarm Comparison

The main metric is `post_snapshot_invoke_ms`. Handler import and static prewarm happen before the modeled snapshot boundary. MinIO prewarm uses real `boto3.get_object` reads against local MinIO.

## Comparisons

| Workload | Mode | Baseline ms | Mode ms | Delta ms | Reduction % | Prewarm ms | S3 hits | S3 misses | Bytes read | Trials |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fn_py_duplicator | static_data_prewarm | 335.12361 | 255.680423 | 79.443187 | 23.705637 | 127.557002 | 1.0 | 0.0 | 10485760.0 | 1 |
| fn_py_duplicator | static_full_prewarm | 335.12361 | 249.843573 | 85.280037 | 25.447338 | 135.537642 | 1.0 | 0.0 | 10485760.0 | 1 |

## Mode Summary

| Workload | Mode | Status | Median post-snapshot ms | Median prewarm ms | Success | Trials | Error |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| fn_py_duplicator | baseline_ready | ok | 335.12361 | 0.001567 | 1 | 1 |  |
| fn_py_duplicator | static_data_prewarm | ok | 255.680423 | 127.557002 | 1 | 1 |  |
| fn_py_duplicator | static_full_prewarm | ok | 249.843573 | 135.537642 | 1 | 1 |  |
