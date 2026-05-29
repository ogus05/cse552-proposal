# Workbench Baseline vs Static Prewarm Local Proxy

Baseline is measured in a fresh subprocess without prewarm. Static prewarm imports/reads static early-unit hints before the measured cold path.

| Workload | Status | Baseline Cold ms | Static Cold ms | Delta ms | Reduction % | Static Prewarm Cost ms | Early Units | Unknowns |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| cpu-memory/chameleon | ok | 74.479 | 50.189 | 24.29 | 32.613 | 24.64 | 10 | 2 |
| cpu-memory/feature_generation/feature_extractor | ok | 3.215 | 2.737 | 0.478 | 14.872 | 2.362 | 16 | 8 |
| cpu-memory/feature_generation/feature_reducer | ok | 1.67 | 1.332 | 0.337 | 20.2 | 2.607 | 16 | 6 |
| cpu-memory/feature_generation/get_job_status | ok | 0.384 | 0.043 | 0.341 | 88.766 | 1.478 | 8 | 2 |
| cpu-memory/feature_generation/orchestrator | ok | 3.037 | 2.213 | 0.824 | 27.135 | 2.966 | 14 | 2 |
| cpu-memory/float_operation | ok | 18.167 | 17.146 | 1.021 | 5.62 | 0.963 | 11 | 0 |
| cpu-memory/image_processing | ok | 2338.237 | 2336.083 | 2.154 | 0.092 | 3.574 | 26 | 2 |
| cpu-memory/linpack | ok | 0.862 | 0.506 | 0.356 | 41.331 | 1.586 | 12 | 0 |
| cpu-memory/mapreduce/driver | ok | 3.629 | 2.944 | 0.686 | 18.893 | 3.494 | 22 | 7 |
| cpu-memory/mapreduce/mapper | ok | 0.467 | 0.101 | 0.367 | 78.464 | 1.751 | 13 | 5 |
| cpu-memory/mapreduce/reducer | ok | 0.453 | 0.087 | 0.366 | 80.785 | 1.346 | 11 | 5 |
| cpu-memory/matmul | ok | 1.751 | 1.451 | 0.299 | 17.092 | 1.461 | 9 | 0 |
| cpu-memory/model_serving/cnn_image_classification | ok | 195.555 | 194.618 | 0.937 | 0.479 | 4.113 | 51 | 21 |
| cpu-memory/model_serving/ml_lr_prediction | ok | 7.81 | 7.259 | 0.551 | 7.05 | 1.032 | 15 | 9 |
| cpu-memory/model_serving/ml_video_face_detection | ok | 1.33 | 0.991 | 0.34 | 25.54 | 3.116 | 27 | 6 |
| cpu-memory/model_serving/rnn_generate_character_level | ok | 0.431 | 0.073 | 0.358 | 83.158 | 1.707 | 17 | 0 |
| cpu-memory/model_training | ok | 62.381 | 9.228 | 53.153 | 85.206 | 54.132 | 19 | 7 |
| cpu-memory/pyaes | ok | 25.151 | 23.048 | 2.103 | 8.362 | 2.775 | 11 | 2 |
| cpu-memory/video_processing | ok | 1.633 | 1.259 | 0.374 | 22.906 | 2.571 | 23 | 2 |
| disk/dd | ok | 10.479 | 9.125 | 1.354 | 12.922 | 1.149 | 9 | 2 |
| disk/gzip_compression | ok | 57.306 | 57.793 | -0.488 | -0.851 | 1.789 | 12 | 0 |
| disk/random_disk_io | ok | 14.999 | 13.953 | 1.046 | 6.973 | 1.663 | 22 | 0 |
| disk/sequential_disk_io | ok | 16.362 | 15.047 | 1.315 | 8.039 | 1.524 | 18 | 0 |
| network/iPerf3 | ok | 0.294 | 0.059 | 0.235 | 80.038 | 0.931 | 5 | 0 |
| network/json_dumps_loads | ok | 6.264 | 0.071 | 6.193 | 98.871 | 7.09 | 11 | 2 |
| network/object_storage_download_upload | ok | 3.634 | 3.205 | 0.429 | 11.817 | 0.656 | 5 | 0 |
