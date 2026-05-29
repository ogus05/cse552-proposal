# Workbench Snapshot-Model Comparison

The main metric is post-snapshot invoke-to-output latency. Handler import/setup and static prewarm happen before the modeled snapshot boundary. Static prewarm cost is reported separately as offline snapshot-preparation cost.

| Workload | Mode | Status | Baseline Post-Snapshot ms | Mode Post-Snapshot ms | Delta ms | Reduction % | Function Delta ms | Function Reduction % | Prewarm ms | Attempts | Success | Failed | Skipped | Unknowns | Trials |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| cpu-memory/image_processing | static-data | ok | 2340.261 | 2331.71 | 8.551 | 0.365 | 8.235 | 0.353 | 1.357 | 2 | 1 | 1 | 25 | 2 | 1 |
| cpu-memory/image_processing | static-full | ok | 2340.261 | 2340.818 | -0.557 | -0.024 | -0.76 | -0.033 | 1.747 | 18 | 17 | 1 | 9 | 2 | 1 |
| cpu-memory/model_serving/cnn_image_classification | static-data | ok | 201.796 | 199.885 | 1.911 | 0.947 | 1.321 | 0.684 | 2.546 | 2 | 2 | 0 | 51 | 21 | 1 |
| cpu-memory/model_serving/cnn_image_classification | static-full | ok | 201.796 | 199.391 | 2.405 | 1.192 | 1.844 | 0.955 | 6.105 | 50 | 48 | 2 | 3 | 21 | 1 |
| cpu-memory/model_training | static-data | ok | 4209.594 | 4263.887 | -54.293 | -1.29 | -54.558 | -1.339 | 3.199 | 2 | 2 | 0 | 19 | 7 | 1 |
| cpu-memory/model_training | static-full | ok | 4209.594 | 4206.341 | 3.253 | 0.077 | 3.191 | 0.078 | 3.581 | 16 | 16 | 0 | 5 | 7 | 1 |

## Mode Median Summary

| Mode | Median Post-Snapshot ms | Median Offline Prewarm ms | Successful Samples |
| --- | ---: | ---: | ---: |
| baseline | 2340.261 | 0.0 | 3 |
| static-data | 2331.71 | 2.546 | 3 |
| static-full | 2340.818 | 3.581 | 3 |
