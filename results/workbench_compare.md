# Workbench Snapshot-Model Comparison

The main metric is post-snapshot invoke-to-output latency. Handler import/setup and static prewarm happen before the modeled snapshot boundary. Static prewarm cost is reported separately as offline snapshot-preparation cost.

| Workload | Mode | Status | Baseline Post-Snapshot ms | Mode Post-Snapshot ms | Delta ms | Reduction % | Function Delta ms | Function Reduction % | Prewarm ms | Attempts | Success | Failed | Skipped | Unknowns | Trials |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| cpu-memory/chameleon | static-data | ok | 50.68 | 50.259 | 0.421 | 0.831 | 0.403 | 0.802 | 0.248 | 0 | 0 | 0 | 30 | 2 | 3 |
| cpu-memory/chameleon | static-module | ok | 50.68 | 50.832 | -0.152 | -0.3 | -0.163 | -0.324 | 0.688 | 24 | 24 | 0 | 6 | 2 | 3 |
| cpu-memory/chameleon | static-full | ok | 50.68 | 51.132 | -0.452 | -0.892 | -0.469 | -0.933 | 0.685 | 24 | 24 | 0 | 6 | 2 | 3 |
| cpu-memory/feature_generation/feature_extractor | static-data | ok | 2.954 | 2.923 | 0.031 | 1.049 | 0.001 | 0.095 | 2.772 | 3 | 3 | 0 | 48 | 8 | 3 |
| cpu-memory/feature_generation/feature_extractor | static-module | ok | 2.954 | 2.855 | 0.099 | 3.351 | 0.014 | 1.335 | 1.5 | 39 | 15 | 24 | 12 | 8 | 3 |
| cpu-memory/feature_generation/feature_extractor | static-full | ok | 2.954 | 2.842 | 0.112 | 3.791 | 0.016 | 1.525 | 3.907 | 42 | 18 | 24 | 9 | 8 | 3 |
| cpu-memory/feature_generation/feature_reducer | static-data | ok | 1.898 | 1.896 | 0.002 | 0.105 | 0.0 | 0.0 | 0.282 | 0 | 0 | 0 | 51 | 6 | 3 |
| cpu-memory/feature_generation/feature_reducer | static-module | ok | 1.898 | 1.944 | -0.046 | -2.424 | 0.0 | 0.0 | 1.825 | 39 | 15 | 24 | 12 | 6 | 3 |
| cpu-memory/feature_generation/feature_reducer | static-full | ok | 1.898 | 1.916 | -0.018 | -0.948 | 0.0 | 0.0 | 1.777 | 39 | 15 | 24 | 12 | 6 | 3 |
| cpu-memory/feature_generation/get_job_status | static-data | ok | 0.018 | 0.021 | -0.003 | -16.667 |  |  | 0.237 | 0 | 0 | 0 | 24 | 2 | 3 |
| cpu-memory/feature_generation/get_job_status | static-module | ok | 0.018 | 0.018 | 0.0 | 0.0 |  |  | 1.058 | 21 | 3 | 18 | 3 | 2 | 3 |
| cpu-memory/feature_generation/get_job_status | static-full | ok | 0.018 | 0.022 | -0.004 | -22.222 |  |  | 1.072 | 21 | 3 | 18 | 3 | 2 | 3 |
| cpu-memory/feature_generation/orchestrator | static-data | ok | 2.291 | 2.455 | -0.164 | -7.158 |  |  | 0.264 | 0 | 0 | 0 | 42 | 2 | 3 |
| cpu-memory/feature_generation/orchestrator | static-module | ok | 2.291 | 2.249 | 0.042 | 1.833 |  |  | 1.749 | 39 | 15 | 24 | 3 | 2 | 3 |
| cpu-memory/feature_generation/orchestrator | static-full | ok | 2.291 | 2.44 | -0.149 | -6.504 |  |  | 1.739 | 39 | 15 | 24 | 3 | 2 | 3 |
| cpu-memory/float_operation | static-data | ok | 16.73 | 17.212 | -0.482 | -2.881 | -0.483 | -2.889 | 0.242 | 0 | 0 | 0 | 33 | 0 | 3 |
| cpu-memory/float_operation | static-module | ok | 16.73 | 18.621 | -1.891 | -11.303 | -1.886 | -11.281 | 0.708 | 30 | 24 | 6 | 3 | 0 | 3 |
| cpu-memory/float_operation | static-full | ok | 16.73 | 17.119 | -0.389 | -2.325 | -0.385 | -2.303 | 0.692 | 30 | 24 | 6 | 3 | 0 | 3 |
| cpu-memory/image_processing | static-data | ok | 2347.024 | 2333.809 | 13.215 | 0.563 | 12.874 | 0.55 | 1.344 | 6 | 3 | 3 | 75 | 2 | 3 |
| cpu-memory/image_processing | static-module | ok | 2347.024 | 2340.684 | 6.34 | 0.27 | 6.212 | 0.265 | 0.707 | 48 | 48 | 0 | 33 | 2 | 3 |
| cpu-memory/image_processing | static-full | ok | 2347.024 | 2333.991 | 13.033 | 0.555 | 12.717 | 0.543 | 1.726 | 54 | 51 | 3 | 27 | 2 | 3 |
| cpu-memory/linpack | static-data | ok | 0.487 | 0.497 | -0.01 | -2.053 | -0.001 | -0.452 | 0.246 | 0 | 0 | 0 | 36 | 0 | 3 |
| cpu-memory/linpack | static-module | ok | 0.487 | 0.496 | -0.009 | -1.848 | -0.001 | -0.452 | 1.138 | 36 | 24 | 12 | 0 | 0 | 3 |
| cpu-memory/linpack | static-full | ok | 0.487 | 0.506 | -0.019 | -3.901 | 0.006 | 2.715 | 1.14 | 36 | 24 | 12 | 0 | 0 | 3 |
| cpu-memory/mapreduce/driver | static-data | ok | 3.256 | 2.87 | 0.386 | 11.855 |  |  | 0.318 | 0 | 0 | 0 | 66 | 7 | 3 |
| cpu-memory/mapreduce/driver | static-module | ok | 3.256 | 2.974 | 0.282 | 8.661 |  |  | 1.922 | 54 | 30 | 24 | 12 | 7 | 3 |
| cpu-memory/mapreduce/driver | static-full | ok | 3.256 | 2.882 | 0.374 | 11.486 |  |  | 1.903 | 54 | 30 | 24 | 12 | 7 | 3 |
| cpu-memory/mapreduce/mapper | static-data | ok | 0.558 | 0.382 | 0.176 | 31.541 |  |  | 0.783 | 6 | 0 | 6 | 39 | 5 | 3 |
| cpu-memory/mapreduce/mapper | static-module | ok | 0.558 | 0.559 | -0.001 | -0.179 |  |  | 1.305 | 33 | 18 | 15 | 9 | 5 | 3 |
| cpu-memory/mapreduce/mapper | static-full | ok | 0.558 | 0.379 | 0.179 | 32.079 |  |  | 1.826 | 39 | 18 | 21 | 6 | 5 | 3 |
| cpu-memory/mapreduce/reducer | static-data | ok | 0.557 | 0.558 | -0.001 | -0.18 |  |  | 0.263 | 0 | 0 | 0 | 36 | 5 | 3 |
| cpu-memory/mapreduce/reducer | static-module | ok | 0.557 | 0.556 | 0.001 | 0.18 |  |  | 1.025 | 27 | 21 | 6 | 9 | 5 | 3 |
| cpu-memory/mapreduce/reducer | static-full | ok | 0.557 | 0.553 | 0.004 | 0.718 |  |  | 0.988 | 27 | 21 | 6 | 9 | 5 | 3 |
| cpu-memory/matmul | static-data | ok | 1.472 | 1.47 | 0.002 | 0.136 | -0.005 | -0.635 | 0.241 | 0 | 0 | 0 | 27 | 0 | 3 |
| cpu-memory/matmul | static-module | ok | 1.472 | 1.434 | 0.038 | 2.582 | 0.031 | 3.934 | 0.925 | 27 | 18 | 9 | 0 | 0 | 3 |
| cpu-memory/matmul | static-full | ok | 1.472 | 1.495 | -0.023 | -1.563 | -0.001 | -0.127 | 0.948 | 27 | 18 | 9 | 0 | 0 | 3 |
| cpu-memory/model_serving/cnn_image_classification | static-data | ok | 200.281 | 199.397 | 0.884 | 0.441 | 0.427 | 0.223 | 2.609 | 6 | 6 | 0 | 153 | 21 | 3 |
| cpu-memory/model_serving/cnn_image_classification | static-module | ok | 200.281 | 200.077 | 0.204 | 0.102 | 0.187 | 0.098 | 4.012 | 144 | 138 | 6 | 12 | 21 | 3 |
| cpu-memory/model_serving/cnn_image_classification | static-full | ok | 200.281 | 197.242 | 3.039 | 1.517 | 2.501 | 1.305 | 6.15 | 150 | 144 | 6 | 9 | 21 | 3 |
| cpu-memory/model_serving/ml_lr_prediction | static-data | ok | 8.157 | 8.144 | 0.013 | 0.159 | -0.059 | -0.938 | 2.984 | 6 | 6 | 0 | 45 | 9 | 3 |
| cpu-memory/model_serving/ml_lr_prediction | static-module | ok | 8.157 | 8.044 | 0.113 | 1.385 | 0.082 | 1.304 | 0.718 | 33 | 33 | 0 | 15 | 9 | 3 |
| cpu-memory/model_serving/ml_lr_prediction | static-full | ok | 8.157 | 8.286 | -0.129 | -1.581 | -0.134 | -2.13 | 3.399 | 39 | 39 | 0 | 12 | 9 | 3 |
| cpu-memory/model_serving/ml_video_face_detection | static-data | ok | 15.135 | 13.918 | 1.217 | 8.041 | 0.002 | 0.344 | 3.219 | 6 | 6 | 0 | 81 | 6 | 3 |
| cpu-memory/model_serving/ml_video_face_detection | static-module | ok | 15.135 | 14.882 | 0.253 | 1.672 | -0.035 | -6.024 | 1.244 | 54 | 42 | 12 | 30 | 6 | 3 |
| cpu-memory/model_serving/ml_video_face_detection | static-full | ok | 15.135 | 14.204 | 0.931 | 6.151 | -0.008 | -1.377 | 4.231 | 60 | 48 | 12 | 27 | 6 | 3 |
| cpu-memory/model_serving/rnn_generate_character_level | static-data | ok | 0.06 | 0.053 | 0.007 | 11.667 | 0.0 | 0.0 | 0.954 | 12 | 6 | 6 | 45 | 0 | 3 |
| cpu-memory/model_serving/rnn_generate_character_level | static-module | ok | 0.06 | 0.063 | -0.003 | -5.0 | 0.0 | 0.0 | 1.279 | 42 | 30 | 12 | 12 | 0 | 3 |
| cpu-memory/model_serving/rnn_generate_character_level | static-full | ok | 0.06 | 0.052 | 0.008 | 13.333 | 0.0 | 0.0 | 2.022 | 54 | 36 | 18 | 3 | 0 | 3 |
| cpu-memory/model_training | static-data | ok | 4186.818 | 4217.182 | -30.364 | -0.725 | -26.464 | -0.653 | 3.097 | 6 | 6 | 0 | 57 | 7 | 3 |
| cpu-memory/model_training | static-module | ok | 4186.818 | 4198.444 | -11.626 | -0.278 | -11.841 | -0.292 | 0.83 | 42 | 42 | 0 | 18 | 7 | 3 |
| cpu-memory/model_training | static-full | ok | 4186.818 | 4202.412 | -15.594 | -0.372 | -16.275 | -0.402 | 3.542 | 48 | 48 | 0 | 15 | 7 | 3 |
| cpu-memory/pyaes | static-data | ok | 23.539 | 23.361 | 0.178 | 0.756 | 0.179 | 0.763 | 0.247 | 0 | 0 | 0 | 33 | 2 | 3 |
| cpu-memory/pyaes | static-module | ok | 23.539 | 23.502 | 0.037 | 0.157 | 0.042 | 0.179 | 0.962 | 27 | 18 | 9 | 6 | 2 | 3 |
| cpu-memory/pyaes | static-full | ok | 23.539 | 23.244 | 0.295 | 1.253 | 0.3 | 1.279 | 0.943 | 27 | 18 | 9 | 6 | 2 | 3 |
| cpu-memory/video_processing | static-data | ok | 14.042 | 13.407 | 0.635 | 4.522 | -0.019 | -1.891 | 2.788 | 3 | 3 | 0 | 69 | 2 | 3 |
| cpu-memory/video_processing | static-module | ok | 14.042 | 14.068 | -0.026 | -0.185 | -0.016 | -1.592 | 0.84 | 45 | 42 | 3 | 27 | 2 | 3 |
| cpu-memory/video_processing | static-full | ok | 14.042 | 13.575 | 0.467 | 3.326 | -0.017 | -1.692 | 3.396 | 48 | 45 | 3 | 24 | 2 | 3 |
| disk/dd | static-data | ok | 10.68 | 13.276 | -2.596 | -24.307 |  |  | 0.321 | 3 | 3 | 0 | 24 | 2 | 3 |
| disk/dd | static-module | ok | 10.68 | 12.21 | -1.53 | -14.326 |  |  | 0.657 | 18 | 12 | 6 | 9 | 2 | 3 |
| disk/dd | static-full | ok | 10.68 | 12.818 | -2.138 | -20.019 |  |  | 0.754 | 21 | 15 | 6 | 6 | 2 | 3 |
| disk/gzip_compression | static-data | ok | 57.648 | 56.407 | 1.241 | 2.153 | 1.099 | 2.082 | 0.292 | 3 | 1 | 2 | 33 | 0 | 3 |
| disk/gzip_compression | static-module | ok | 57.648 | 57.391 | 0.257 | 0.446 | 0.14 | 0.265 | 0.831 | 30 | 24 | 6 | 6 | 0 | 3 |
| disk/gzip_compression | static-full | ok | 57.648 | 57.895 | -0.247 | -0.428 | -0.389 | -0.737 | 0.889 | 33 | 25 | 8 | 3 | 0 | 3 |
| disk/random_disk_io | static-data | ok | 14.844 | 15.662 | -0.818 | -5.511 | -0.248 | -5.817 | 0.325 | 3 | 0 | 3 | 63 | 0 | 3 |
| disk/random_disk_io | static-module | ok | 14.844 | 16.306 | -1.462 | -9.849 | -0.212 | -4.973 | 1.061 | 54 | 48 | 6 | 12 | 0 | 3 |
| disk/random_disk_io | static-full | ok | 14.844 | 10.969 | 3.875 | 26.105 | 0.069 | 1.619 | 1.142 | 57 | 49 | 8 | 9 | 0 | 3 |
| disk/sequential_disk_io | static-data | ok | 18.874 | 17.834 | 1.04 | 5.51 | 0.114 | 1.502 | 0.31 | 3 | 0 | 3 | 51 | 0 | 3 |
| disk/sequential_disk_io | static-module | ok | 18.874 | 18.845 | 0.029 | 0.154 | -0.177 | -2.333 | 0.93 | 45 | 39 | 6 | 9 | 0 | 3 |
| disk/sequential_disk_io | static-full | ok | 18.874 | 19.208 | -0.334 | -1.77 | 0.163 | 2.148 | 1.052 | 48 | 40 | 8 | 6 | 0 | 3 |
| network/iPerf3 | static-data | ok | 0.059 | 0.05 | 0.009 | 15.254 |  |  | 0.228 | 0 | 0 | 0 | 15 | 0 | 3 |
| network/iPerf3 | static-module | ok | 0.059 | 0.055 | 0.004 | 6.78 |  |  | 0.562 | 15 | 12 | 3 | 0 | 0 | 3 |
| network/iPerf3 | static-full | ok | 0.059 | 0.053 | 0.006 | 10.169 |  |  | 0.552 | 15 | 12 | 3 | 0 | 0 | 3 |
| network/json_dumps_loads | static-data | ok | 0.066 | 0.055 | 0.011 | 16.667 | 0.011 | 19.643 | 0.258 | 0 | 0 | 0 | 33 | 2 | 3 |
| network/json_dumps_loads | static-module | ok | 0.066 | 0.058 | 0.008 | 12.121 | 0.008 | 14.286 | 0.665 | 27 | 24 | 3 | 6 | 2 | 3 |
| network/json_dumps_loads | static-full | ok | 0.066 | 0.059 | 0.007 | 10.606 | 0.007 | 12.5 | 0.675 | 27 | 24 | 3 | 6 | 2 | 3 |
| network/object_storage_download_upload | static-data | ok | 3.533 | 2.983 | 0.55 | 15.568 |  |  | 1.226 | 3 | 3 | 0 | 15 | 0 | 3 |
| network/object_storage_download_upload | static-module | ok | 3.533 | 3.562 | -0.029 | -0.821 |  |  | 0.407 | 12 | 12 | 0 | 6 | 0 | 3 |
| network/object_storage_download_upload | static-full | ok | 3.533 | 2.983 | 0.55 | 15.568 |  |  | 1.423 | 15 | 15 | 0 | 3 | 0 | 3 |

## Mode Median Summary

| Mode | Median Post-Snapshot ms | Median Offline Prewarm ms | Successful Samples |
| --- | ---: | ---: | ---: |
| baseline | 5.845 | 0.0 | 78 |
| static-data | 5.564 | 0.314 | 78 |
| static-full | 5.635 | 1.282 | 78 |
| static-module | 5.803 | 0.946 | 78 |
