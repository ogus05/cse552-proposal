# CoFunc Python Function Static Analysis

Source artifact: `/home/ogus05/office/cofunc-artifact`

This imports real Python function sources from `cofunc-artifact/testcases/testcases` into the `earlyws` static-analysis pipeline. It does not run the functions or require MinIO/Docker.

CoFunc runtime pattern observed:

- `testcases/environment/start_all.sh` starts MinIO on host networking with root/password.
- Function `prepare.py` files populate buckets before invocation.
- Python handlers use either `boto3.client('s3', endpoint_url=...)` or a local `storage.py` wrapper around `minio.Minio`.
- The analyzer models these read/write APIs through `stubs.yaml`; output/write APIs are output boundaries.

Analyzed OK: 24
Skipped: 2

| Workload | Status | Entry | Early Units | Resources | Static S3 | Param S3 | Param URL | Unknowns | Result |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| chain_py_finra/fn_py_finra_audit_fast | skipped | `` | 0 | 0 | 0 | 0 | 0 | 0 |  |
| chain_py_finra/fn_py_finra_audit_slow | skipped | `` | 0 | 0 | 0 | 0 | 0 | 0 |  |
| chain_py_finra/fn_py_finra_fetch_fast | ok | `execute.handler` | 10 | 1 | 0 | 0 | 0 | 0 | `results/cofunc/chain_py_finra__fn_py_finra_fetch_fast.json` |
| chain_py_finra/fn_py_finra_fetch_slow | ok | `execute.handler` | 24 | 3 | 1 | 0 | 0 | 0 | `results/cofunc/chain_py_finra__fn_py_finra_fetch_slow.json` |
| chain_py_map_reduce/fn_py_mapper | ok | `execute.handler` | 13 | 1 | 1 | 15 | 1 | 5 | `results/cofunc/chain_py_map_reduce__fn_py_mapper.json` |
| chain_py_map_reduce/fn_py_reducer | ok | `execute.handler` | 13 | 1 | 1 | 0 | 1 | 5 | `results/cofunc/chain_py_map_reduce__fn_py_reducer.json` |
| fn_py_bfs | ok | `execute.handler` | 4 | 0 | 0 | 0 | 0 | 0 | `results/cofunc/fn_py_bfs.json` |
| fn_py_chameleon | ok | `execute.main` | 8 | 0 | 0 | 0 | 0 | 5 | `results/cofunc/fn_py_chameleon.json` |
| fn_py_compression | ok | `execute.handler` | 18 | 1 | 1 | 1 | 0 | 9 | `results/cofunc/fn_py_compression.json` |
| fn_py_dna_visualisation | ok | `execute.handler` | 18 | 2 | 1 | 1 | 0 | 6 | `results/cofunc/fn_py_dna_visualisation.json` |
| fn_py_duplicator | ok | `execute.handler` | 6 | 1 | 1 | 1 | 1 | 0 | `results/cofunc/fn_py_duplicator.json` |
| fn_py_dynamic_html | ok | `execute.handler` | 15 | 1 | 0 | 0 | 0 | 0 | `results/cofunc/fn_py_dynamic_html.json` |
| fn_py_face_detection | ok | `execute.main` | 19 | 1 | 1 | 2 | 1 | 5 | `results/cofunc/fn_py_face_detection.json` |
| fn_py_float | ok | `execute.main` | 11 | 0 | 0 | 0 | 0 | 4 | `results/cofunc/fn_py_float.json` |
| fn_py_gzip | ok | `execute.handler` | 12 | 1 | 0 | 0 | 0 | 0 | `results/cofunc/fn_py_gzip.json` |
| fn_py_image_processing | ok | `execute.main` | 28 | 2 | 1 | 1 | 1 | 2 | `results/cofunc/fn_py_image_processing.json` |
| fn_py_json | ok | `execute.handler` | 9 | 0 | 0 | 0 | 1 | 2 | `results/cofunc/fn_py_json.json` |
| fn_py_linpack | ok | `execute.main` | 9 | 0 | 0 | 0 | 0 | 0 | `results/cofunc/fn_py_linpack.json` |
| fn_py_matmul | ok | `execute.main` | 6 | 0 | 0 | 0 | 0 | 0 | `results/cofunc/fn_py_matmul.json` |
| fn_py_mst | ok | `execute.handler` | 4 | 0 | 0 | 0 | 0 | 0 | `results/cofunc/fn_py_mst.json` |
| fn_py_pagerank | ok | `execute.handler` | 4 | 0 | 0 | 0 | 0 | 0 | `results/cofunc/fn_py_pagerank.json` |
| fn_py_pyaes | ok | `execute.main` | 8 | 0 | 0 | 0 | 0 | 2 | `results/cofunc/fn_py_pyaes.json` |
| fn_py_sentiment | ok | `execute.handler` | 6 | 0 | 0 | 0 | 0 | 6 | `results/cofunc/fn_py_sentiment.json` |
| fn_py_thumbnailer | ok | `execute.handler` | 17 | 2 | 1 | 1 | 0 | 6 | `results/cofunc/fn_py_thumbnailer.json` |
| fn_py_uploader | ok | `execute.handler` | 10 | 2 | 1 | 0 | 1 | 4 | `results/cofunc/fn_py_uploader.json` |
| fn_py_video_processing | ok | `execute.main` | 27 | 1 | 1 | 1 | 1 | 6 | `results/cofunc/fn_py_video_processing.json` |
