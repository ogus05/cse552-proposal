# Serverless FaaS Workbench Local Proxy Latency

Latency is measured locally in a subprocess with local stubs for external cloud services.

| Workload | Status | Cold Start Proxy ms | Median Invoke ms | Import ms | Handler Reported ms | Early Units | Unknowns |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| cpu-memory/chameleon | ok | 73.97 | 27.568 | 23.892 | 27.209 | 10 | 2 |
| cpu-memory/feature_generation/feature_extractor | ok | 3.304 | 2.04 | 0.475 | 0.912 | 16 | 8 |
| cpu-memory/feature_generation/feature_reducer | ok | 1.59 | 0.912 | 0.252 | 0.005 | 16 | 6 |
| cpu-memory/feature_generation/get_job_status | ok | 0.377 | 0.008 | 0.232 |  | 8 | 2 |
| cpu-memory/feature_generation/orchestrator | ok | 3.216 | 1.646 | 0.765 |  | 14 | 2 |
| cpu-memory/float_operation | ok | 17.755 | 17.784 | 0.227 | 17.78 | 11 | 0 |
| cpu-memory/image_processing | ok | 2350.872 | 2325.547 | 1.172 | 2320.707 | 26 | 2 |
| cpu-memory/linpack | ok | 0.869 | 0.251 | 0.371 | 0.113 | 12 | 0 |
| cpu-memory/mapreduce/driver | ok | 3.838 | 2.378 | 0.929 |  | 22 | 7 |
| cpu-memory/mapreduce/mapper | ok | 0.482 | 0.05 | 0.384 |  | 13 | 5 |
| cpu-memory/mapreduce/reducer | ok | 0.456 | 0.04 | 0.371 |  | 11 | 5 |
| cpu-memory/matmul | ok | 1.712 | 0.722 | 0.229 | 0.195 | 9 | 0 |
| cpu-memory/model_serving/cnn_image_classification | ok | 195.536 | 190.382 | 0.249 | 185.864 | 51 | 21 |
| cpu-memory/model_serving/ml_lr_prediction | ok | 7.719 | 5.542 | 0.466 | 4.385 | 15 | 9 |
| cpu-memory/model_serving/ml_video_face_detection | ok | 1.22 | 0.761 | 0.257 | 0.482 | 27 | 6 |
| cpu-memory/model_serving/rnn_generate_character_level | ok | 0.439 | 0.037 | 0.376 | 0.002 | 17 | 0 |
| cpu-memory/model_training | ok | 62.519 | 7.321 | 53.191 | 5.932 | 19 | 7 |
| cpu-memory/pyaes | ok | 25.269 | 23.131 | 1.698 | 23.053 | 11 | 2 |
| cpu-memory/video_processing | ok | 1.668 | 1.109 | 0.379 | 0.927 | 23 | 2 |
| disk/dd | ok | 9.459 | 9.224 | 0.235 |  | 9 | 2 |
| disk/gzip_compression | ok | 57.395 | 56.854 | 0.226 | 52.335 | 12 | 0 |
| disk/random_disk_io | ok | 12.101 | 12.32 | 0.243 | 4.341 | 22 | 0 |
| disk/sequential_disk_io | ok | 18.029 | 17.536 | 0.237 | 7.966 | 18 | 0 |
| network/iPerf3 | ok | 0.304 | 0.025 | 0.25 |  | 5 | 0 |
| network/json_dumps_loads | ok | 6.261 | 0.036 | 6.197 | 0.032 | 11 | 2 |
| network/object_storage_download_upload | ok | 3.65 | 3.914 | 0.242 |  | 5 | 0 |
