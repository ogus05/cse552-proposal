# Workbench Snapshot-Model Comparison

The main metric is post-snapshot invoke-to-output latency. Handler import/setup and static prewarm happen before the modeled snapshot boundary. Static prewarm cost is reported separately as offline snapshot-preparation cost.

| Workload | Mode | Status | Baseline Post-Snapshot ms | Mode Post-Snapshot ms | Delta ms | Reduction % | Prewarm ms | Attempts | Success | Failed | Skipped | Unknowns | Trials |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| cpu-memory/chameleon | static-data | ok | 49.856 | 50.25 | -0.394 | -0.79 | 0.241 | 0 | 0 | 0 | 10 | 2 | 1 |
| cpu-memory/chameleon | static-module | ok | 49.856 | 52.659 | -2.803 | -5.622 | 0.661 | 8 | 8 | 0 | 2 | 2 | 1 |
| cpu-memory/chameleon | static-full | ok | 49.856 | 51.923 | -2.067 | -4.146 | 0.669 | 8 | 8 | 0 | 2 | 2 | 1 |

## Mode Median Summary

| Mode | Median Post-Snapshot ms | Median Offline Prewarm ms | Successful Samples |
| --- | ---: | ---: | ---: |
| baseline | 49.856 | 0.0 | 1 |
| static-data | 50.25 | 0.241 | 1 |
| static-full | 51.923 | 0.669 | 1 |
| static-module | 52.659 | 0.661 | 1 |
