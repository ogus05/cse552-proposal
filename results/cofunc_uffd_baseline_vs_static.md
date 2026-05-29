# CoFunc UFFD Baseline vs Static Prewarm

비교 대상:

- `baseline_uffd_page_prewarm`: UFFD on-demand baseline, preloaded pages 0
- `static_uffd_page_prewarm`: static early-unit 기반 input-independent module/code pages preload

성공한 handler path만 latency/fault 비교에 사용했습니다.

| workload | baseline invoke ms | static invoke ms | invoke delta ms | invoke reduction % | baseline faults | static faults | fault reduction % | static preloaded pages |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `fn_py_chameleon` | 624.836 | 288.160 | 336.676 | 53.88 | 8332 | 5241 | 37.10 | 418 |
| `fn_py_duplicator` | 2038.167 | 1539.478 | 498.688 | 24.47 | 21740 | 15607 | 28.21 | 1323 |
| `fn_py_face_detection` | 5415.785 | 2998.771 | 2417.014 | 44.63 | 51795 | 29670 | 42.72 | 6198 |
| `fn_py_float` | 117.099 | 69.507 | 47.592 | 40.64 | 6472 | 6138 | 5.16 | 1 |
| `fn_py_image_processing` | 8071.508 | 7707.857 | 363.651 | 4.51 | 60085 | 54069 | 10.01 | 1484 |
| `fn_py_pyaes` | 199.076 | 91.733 | 107.343 | 53.92 | 3786 | 2623 | 30.72 | 21 |
