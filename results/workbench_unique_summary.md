# Serverless FaaS Workbench Unique Function Analysis

Provider duplicates are collapsed by workload. Representative selection priority: AWS, OpenWhisk, Google, Azure.

| Workload | Provider | Status | Early Units | Resources | Unknowns | Files | Models | S3 | Modules | External |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| cpu-memory/chameleon | aws | ok | 10 | 0 | 2 | 0 | 0 | 0 | 3 | 5 |
| cpu-memory/feature_generation/feature_extractor | aws | ok | 17 | 1 | 8 | 0 | 0 | 1 | 2 | 11 |
| cpu-memory/feature_generation/feature_reducer | aws | ok | 17 | 1 | 6 | 0 | 0 | 1 | 2 | 12 |
| cpu-memory/feature_generation/get_job_status | aws | ok | 8 | 0 | 2 | 0 | 0 | 0 | 0 | 6 |
| cpu-memory/feature_generation/orchestrator | aws | ok | 14 | 0 | 2 | 0 | 0 | 0 | 2 | 10 |
| cpu-memory/float_operation | aws | ok | 11 | 0 | 0 | 0 | 0 | 0 | 2 | 7 |
| cpu-memory/image_processing | aws | ok | 27 | 2 | 2 | 1 | 0 | 1 | 5 | 12 |
| cpu-memory/linpack | aws | ok | 12 | 0 | 0 | 0 | 0 | 0 | 3 | 7 |
| cpu-memory/mapreduce/driver | aws | ok | 22 | 0 | 7 | 0 | 0 | 0 | 4 | 14 |
| cpu-memory/mapreduce/mapper | aws | ok | 14 | 1 | 5 | 0 | 0 | 1 | 2 | 8 |
| cpu-memory/mapreduce/reducer | aws | ok | 12 | 1 | 5 | 0 | 0 | 1 | 2 | 6 |
| cpu-memory/matmul | aws | ok | 9 | 0 | 0 | 0 | 0 | 0 | 2 | 5 |
| cpu-memory/model_serving/cnn_image_classification | aws | ok | 52 | 1 | 21 | 0 | 0 | 1 | 20 | 26 |
| cpu-memory/model_serving/ml_lr_prediction | aws | ok | 16 | 1 | 9 | 0 | 0 | 1 | 4 | 8 |
| cpu-memory/model_serving/ml_video_face_detection | aws | ok | 28 | 1 | 6 | 0 | 0 | 1 | 3 | 20 |
| cpu-memory/model_serving/rnn_generate_character_level | aws | ok | 18 | 3 | 0 | 1 | 1 | 1 | 4 | 10 |
| cpu-memory/model_training | aws | ok | 20 | 1 | 7 | 0 | 0 | 1 | 6 | 10 |
| cpu-memory/pyaes | aws | ok | 11 | 0 | 2 | 0 | 0 | 0 | 2 | 6 |
| cpu-memory/video_processing | aws | ok | 24 | 1 | 2 | 0 | 0 | 1 | 3 | 17 |
| disk/dd | aws | ok | 9 | 1 | 2 | 1 | 0 | 0 | 1 | 5 |
| disk/gzip_compression | aws | ok | 12 | 1 | 0 | 1 | 0 | 0 | 3 | 7 |
| disk/random_disk_io | aws | ok | 22 | 1 | 0 | 1 | 0 | 0 | 4 | 16 |
| disk/sequential_disk_io | aws | ok | 18 | 1 | 0 | 1 | 0 | 0 | 3 | 13 |
| network/iPerf3 | aws | ok | 5 | 0 | 0 | 0 | 0 | 0 | 1 | 2 |
| network/json_dumps_loads | aws | ok | 11 | 0 | 2 | 0 | 0 | 0 | 3 | 6 |
| network/object_storage_download_upload | aws | ok | 6 | 1 | 0 | 0 | 0 | 1 | 1 | 3 |
