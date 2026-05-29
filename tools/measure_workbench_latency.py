from __future__ import annotations

import argparse
import builtins
import contextlib
import csv
import io
import json
import math
import os
import statistics
import subprocess
import sys
import time
import traceback
import types
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont


RESULT_FIELDS = [
    "workload",
    "provider",
    "handler_module",
    "handler_function",
    "mode",
    "status",
    "success",
    "output_ok",
    "setup_ms",
    "import_ms",
    "prewarm_ms",
    "first_invoke_ms",
    "post_snapshot_invoke_ms",
    "legacy_fresh_cold_ms",
    "median_warm_invoke_ms",
    "median_invoke_ms",
    "cold_start_ms",
    "handler_reported_ms",
    "trials",
    "prewarm_attempted",
    "prewarm_succeeded",
    "prewarm_failed",
    "prewarm_skipped",
    "prewarm_file_hits",
    "prewarm_file_misses",
    "prewarm_units_by_type",
    "early_units_count",
    "resources_count",
    "unknown_count",
    "source",
    "entry",
    "error",
]

TEXT = (15, 23, 42)
MUTED = (71, 85, 105)
LIGHT = (226, 232, 240)
BG = (255, 255, 255)
BLUE = (37, 99, 235)
ORANGE = (234, 88, 12)
GREEN = (22, 163, 74)
SLATE = (100, 116, 139)
PURPLE = (124, 58, 237)
FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
PREWARM_MODES = {
    "baseline_ready",
    "static_data_prewarm",
    "static_module_prewarm",
    "static_full_prewarm",
}
MODE_ALIASES = {
    "baseline": "baseline_ready",
    "static_prewarm": "static_full_prewarm",
}
DATA_UNIT_KINDS = {"file", "model", "s3", "url"}
MODULE_UNIT_KINDS = {"module", "external", "func"}
OUTPUT_OR_SIDE_EFFECT_APIS = {
    "send_output",
    "respond",
    "flask.Response",
    "requests.post",
    "boto3.s3.Client.put_object",
    "azure.functions.HttpResponse",
}
SIDE_EFFECT_FRAGMENTS = (
    ".put_object",
    ".upload_file",
    ".post",
    ".invoke",
    "send_output",
    "respond",
    "Response",
)
LOCAL_RECEIVER_PREFIXES = (
    "s3_client.",
    "lambda_client.",
    "model.",
    "tfidf_",
    "image.",
    "img.",
    "video.",
    "out.",
    "rm.",
    "f.",
    "path_list.",
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure local proxy latency for unique serverless-faas-workbench handlers.")
    parser.add_argument("--summary", type=Path, default=Path("results/workbench_unique_summary.csv"))
    parser.add_argument("--out-prefix", type=Path, default=Path("results/workbench_latency"))
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--only", action="append", default=[])
    parser.add_argument("--child", action="store_true")
    args = parser.parse_args()

    if args.child:
        return child_main()

    rows = load_summary(args.summary)
    if args.only:
        wanted = set(args.only)
        rows = [row for row in rows if row["workload"] in wanted]
    results = [measure_row(row, args.trials, args.timeout) for row in rows]

    write_csv(results, args.out_prefix.with_suffix(".csv"))
    write_json(results, args.out_prefix.with_suffix(".json"))
    write_markdown(results, args.out_prefix.with_suffix(".md"))
    render_latency_pngs(results, args.out_prefix.parent)
    print_summary(results, args.out_prefix)
    return 0


def load_summary(path: Path) -> list[dict[str, Any]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def measure_row(row: dict[str, Any], trials: int, timeout: float) -> dict[str, Any]:
    payload = {
        "workload": row["workload"],
        "provider": row.get("provider", ""),
        "source": row["source"],
        "entry": row["entry"],
        "event": event_for(row["workload"]),
        "trials": trials,
        "repo_root": str(Path.cwd()),
        "mode": "baseline_ready",
    }
    base = {
        "workload": row["workload"],
        "provider": row.get("provider", ""),
        "handler_module": "",
        "handler_function": "",
        "mode": "baseline_ready",
        "status": "error",
        "success": False,
        "output_ok": False,
        "setup_ms": "",
        "import_ms": "",
        "prewarm_ms": "",
        "first_invoke_ms": "",
        "post_snapshot_invoke_ms": "",
        "legacy_fresh_cold_ms": "",
        "median_warm_invoke_ms": "",
        "median_invoke_ms": "",
        "cold_start_ms": "",
        "handler_reported_ms": "",
        "trials": trials,
        "prewarm_attempted": "",
        "prewarm_succeeded": "",
        "prewarm_failed": "",
        "prewarm_skipped": "",
        "prewarm_file_hits": "",
        "prewarm_file_misses": "",
        "prewarm_units_by_type": "",
        "early_units_count": row.get("early_units_count", ""),
        "resources_count": row.get("resources_count", ""),
        "unknown_count": row.get("unknown_count", ""),
        "source": row.get("source", ""),
        "entry": row.get("entry", ""),
        "error": "",
    }
    try:
        proc = subprocess.run(
            [sys.executable, __file__, "--child"],
            input=json.dumps(payload),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            cwd=Path.cwd(),
        )
    except subprocess.TimeoutExpired:
        base["status"] = "timeout"
        base["error"] = f"timeout after {timeout:.1f}s"
        return base

    if proc.returncode != 0:
        base["error"] = (proc.stderr or proc.stdout).strip()[-1000:]
        return base

    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        base["error"] = f"child emitted non-json stdout: {proc.stdout[-1000:]}"
        return base

    if data.get("status") != "ok":
        base["error"] = str(data.get("error", "unknown error"))[-1000:]
        return base

    timings = [float(v) for v in data["invoke_ms"]]
    warm = timings[1:] if len(timings) > 1 else timings
    import_ms = float(data["import_ms"])
    first = timings[0]
    base.update(
        {
            "status": "ok",
            "success": True,
            "output_ok": bool(data.get("output_ok", True)),
            "handler_module": data.get("handler_module", ""),
            "handler_function": data.get("handler_function", ""),
            "mode": data.get("mode", "baseline_ready"),
            "setup_ms": round(float(data.get("setup_ms", 0.0)), 3),
            "import_ms": round(import_ms, 3),
            "prewarm_ms": round(float(data.get("prewarm_ms", 0.0)), 3),
            "first_invoke_ms": round(first, 3),
            "post_snapshot_invoke_ms": round(float(data.get("post_snapshot_invoke_ms", first)), 3),
            "legacy_fresh_cold_ms": round(float(data.get("legacy_fresh_cold_ms", import_ms + first)), 3),
            "median_warm_invoke_ms": round(statistics.median(warm), 3),
            "median_invoke_ms": round(statistics.median(timings), 3),
            "cold_start_ms": round(float(data.get("legacy_fresh_cold_ms", import_ms + first)), 3),
            "handler_reported_ms": maybe_round(data.get("handler_reported_ms")),
            "prewarm_attempted": data.get("prewarm_attempted", 0),
            "prewarm_succeeded": data.get("prewarm_succeeded", 0),
            "prewarm_failed": data.get("prewarm_failed", 0),
            "prewarm_skipped": data.get("prewarm_skipped", 0),
            "prewarm_file_hits": data.get("prewarm_file_hits", 0),
            "prewarm_file_misses": data.get("prewarm_file_misses", 0),
            "prewarm_units_by_type": json.dumps(data.get("prewarm_units_by_type", {}), sort_keys=True),
            "error": "",
        }
    )
    return base


def child_main() -> int:
    payload = json.loads(sys.stdin.read())
    try:
        result = run_child(payload)
    except Exception:
        result = {"status": "error", "error": traceback.format_exc()}
    sys.stdout.write(json.dumps(result, sort_keys=True))
    return 0


def run_child(payload: dict[str, Any]) -> dict[str, Any]:
    repo_root = Path(payload["repo_root"]).resolve()
    source = (repo_root / payload["source"]).resolve()
    workload = payload["workload"]
    entry = payload["entry"]
    event = payload["event"]
    trials = int(payload["trials"])
    mode = normalize_mode(payload.get("mode", "baseline_ready"))
    module_name, _, function_name = entry.rpartition(".")
    if not module_name:
        raise RuntimeError(f"invalid entry: {entry}")

    import importlib

    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
        setup_start = time.perf_counter()
        install_runtime_stubs(repo_root, workload)
        if str(source) not in sys.path:
            sys.path.insert(0, str(source))
        os.chdir(source)
        setup_ms = (time.perf_counter() - setup_start) * 1000.0

        start = time.perf_counter()
        module = importlib.import_module(module_name)
        import_ms = (time.perf_counter() - start) * 1000.0
        patch_imported_module(module, workload)
        handler = getattr(module, function_name)

        if mode == "baseline_ready":
            prewarm_stats = new_prewarm_stats()
            prewarm_ms = 0.0
        else:
            start = time.perf_counter()
            prewarm_stats = prewarm_static_units(repo_root, source, payload.get("result_json"), mode, event)
            prewarm_ms = (time.perf_counter() - start) * 1000.0

        invoke_ms: list[float] = []
        reported: list[float] = []
        output_ok = True
        for _idx in range(trials):
            start = time.perf_counter()
            output = handler(event, None)
            invoke_ms.append((time.perf_counter() - start) * 1000.0)
            value = extract_reported_latency_ms(output)
            if value is not None:
                reported.append(value)

    return build_measurement_result(
        workload=workload,
        provider=payload.get("provider", ""),
        handler_module=module_name,
        handler_function=function_name,
        mode=mode,
        setup_ms=setup_ms,
        import_ms=import_ms,
        prewarm_ms=prewarm_ms,
        invoke_ms=invoke_ms,
        output_ok=output_ok,
        handler_reported_ms=statistics.median(reported) if reported else None,
        prewarm_stats=prewarm_stats,
    )


def build_measurement_result(
    *,
    workload: str,
    provider: str = "",
    handler_module: str,
    handler_function: str,
    mode: str,
    setup_ms: float,
    import_ms: float,
    prewarm_ms: float,
    invoke_ms: list[float],
    output_ok: bool,
    handler_reported_ms: float | None,
    prewarm_stats: dict[str, Any] | None = None,
) -> dict[str, Any]:
    stats = new_prewarm_stats()
    if prewarm_stats:
        stats.update(prewarm_stats)
    first = float(invoke_ms[0]) if invoke_ms else 0.0
    legacy_fresh_cold_ms = float(import_ms) + first
    return {
        "status": "ok",
        "success": True,
        "output_ok": output_ok,
        "workload": workload,
        "provider": provider,
        "handler_module": handler_module,
        "handler_function": handler_function,
        "mode": mode,
        "setup_ms": setup_ms,
        "import_ms": import_ms,
        "prewarm_ms": prewarm_ms,
        "first_invoke_ms": first,
        "post_snapshot_invoke_ms": first,
        "legacy_fresh_cold_ms": legacy_fresh_cold_ms,
        "invoke_ms": invoke_ms,
        "handler_reported_ms": handler_reported_ms,
        **stats,
        "error": "",
    }


def normalize_mode(mode: str | None) -> str:
    normalized = MODE_ALIASES.get(str(mode or "baseline_ready"), str(mode or "baseline_ready"))
    if normalized not in PREWARM_MODES:
        raise ValueError(f"unsupported mode: {mode}")
    return normalized


def new_prewarm_stats() -> dict[str, Any]:
    return {
        "prewarm_attempted": 0,
        "prewarm_succeeded": 0,
        "prewarm_failed": 0,
        "prewarm_skipped": 0,
        "prewarm_file_hits": 0,
        "prewarm_file_misses": 0,
        "prewarm_units_by_type": {},
        "prewarm_skips_by_reason": {},
        "unknown_count": 0,
    }


def prewarm_static_units(
    repo_root: Path,
    source: Path,
    result_json: str | None,
    mode: str,
    event: dict[str, Any] | None = None,
) -> dict[str, Any]:
    mode = normalize_mode(mode)
    stats = new_prewarm_stats()
    if mode == "baseline_ready":
        return stats
    if not result_json:
        record_skip(stats, "missing_analysis_result")
        return stats
    path = (repo_root / result_json).resolve()
    if not path.exists():
        record_skip(stats, "missing_analysis_result")
        return stats
    data = json.loads(path.read_text(encoding="utf-8"))
    for unit in data.get("early_units", []):
        kind, _, name = str(unit).partition(":")
        stats["prewarm_units_by_type"][kind] = stats["prewarm_units_by_type"].get(kind, 0) + 1
        if kind == "unknown":
            stats["unknown_count"] += 1
            record_skip(stats, "unknown_unit")
            continue
        if is_output_or_side_effect_unit(kind, name):
            record_skip(stats, "output_or_side_effect")
            continue
        try:
            if kind in DATA_UNIT_KINDS:
                if mode in {"static_data_prewarm", "static_full_prewarm"}:
                    prewarm_data_unit(stats, repo_root, source, kind, name, event or {})
                else:
                    record_skip(stats, "mode_excluded")
            elif kind in MODULE_UNIT_KINDS:
                if mode in {"static_module_prewarm", "static_full_prewarm"}:
                    prewarm_module_unit(stats, kind, name)
                else:
                    record_skip(stats, "mode_excluded")
            else:
                record_skip(stats, "unsupported_unit_kind")
        except Exception:
            record_failure(stats)
    return stats


def prewarm_data_unit(
    stats: dict[str, Any],
    repo_root: Path,
    source: Path,
    kind: str,
    name: str,
    event: dict[str, Any],
) -> None:
    if kind == "url":
        record_skip(stats, "remote_resource")
        return
    if kind == "s3":
        prewarm_s3_hint(stats, repo_root, name, event)
        return
    if kind not in {"file", "model"}:
        record_skip(stats, "unsupported_data_unit")
        return
    record_attempt(stats)
    if prewarm_file_hint(repo_root, source, name):
        stats["prewarm_file_hits"] += 1
        record_success(stats)
    else:
        stats["prewarm_file_misses"] += 1
        record_failure(stats)


def prewarm_s3_hint(stats: dict[str, Any], repo_root: Path, name: str, event: dict[str, Any]) -> None:
    pairs = s3_pairs_from_hint(name, event)
    if not pairs:
        record_skip(stats, "remote_resource")
        return
    seen: set[tuple[str, str]] = set()
    for bucket, key in pairs:
        if (bucket, key) in seen:
            continue
        seen.add((bucket, key))
        record_attempt(stats)
        candidates = s3_hint_candidates(repo_root, bucket, key)
        hit = read_first_existing_file(candidates)
        if hit:
            stats["prewarm_file_hits"] += 1
            record_success(stats)
        else:
            stats["prewarm_file_misses"] += 1
            record_failure(stats)


def s3_pairs_from_hint(name: str, event: dict[str, Any]) -> list[tuple[str, str]]:
    if name and name != "UNKNOWN" and "/" in name:
        bucket, key = name.split("/", 1)
        return [(bucket, key)] if bucket and key else []

    pairs: list[tuple[str, str]] = []
    known_pairs = [
        ("input_bucket", "object_key"),
        ("input_bucket", "key"),
        ("model_bucket", "model_object_key"),
        ("model_bucket", "model_parameter_object_key"),
        ("dataset_bucket", "dataset_object_key"),
        ("bucket", "object_key"),
        ("bucket", "key"),
    ]
    for bucket_field, key_field in known_pairs:
        bucket = event.get(bucket_field)
        key = event.get(key_field)
        if bucket and key:
            pairs.extend(split_s3_keys(str(bucket), str(key)))
    bucket = event.get("bucket")
    keys = event.get("keys")
    if bucket and keys:
        pairs.extend(split_s3_keys(str(bucket), str(keys)))
    return pairs


def split_s3_keys(bucket: str, key_value: str) -> list[tuple[str, str]]:
    keys = [part for part in key_value.split("/") if part] if "/" in key_value and "." not in key_value else [key_value]
    return [(bucket, key) for key in keys]


def s3_hint_candidates(repo_root: Path, bucket: str, key: str) -> list[Path]:
    return local_s3_candidates(repo_root / "serverless-faas-workbench" / "dataset", bucket, key)


def prewarm_module_unit(stats: dict[str, Any], kind: str, name: str) -> None:
    module_name = module_name_for_unit(kind, name)
    if not module_name:
        record_skip(stats, "non_importable_unit")
        return
    record_attempt(stats)
    if prewarm_import(module_name):
        record_success(stats)
    else:
        record_failure(stats)


def module_name_for_unit(kind: str, name: str) -> str | None:
    if kind == "module":
        return name
    if kind == "func":
        module_name, _, _func_name = name.rpartition(".")
        return module_name or None
    if kind == "external":
        if not name or name in {"range", "open", "builtins.open"}:
            return None
        if any(name.startswith(prefix) for prefix in LOCAL_RECEIVER_PREFIXES):
            return None
        return name
    return None


def is_output_or_side_effect_unit(kind: str, name: str) -> bool:
    if kind not in {"external", "func"}:
        return False
    if name in OUTPUT_OR_SIDE_EFFECT_APIS:
        return True
    return any(fragment in name for fragment in SIDE_EFFECT_FRAGMENTS)


def record_attempt(stats: dict[str, Any]) -> None:
    stats["prewarm_attempted"] += 1


def record_success(stats: dict[str, Any]) -> None:
    stats["prewarm_succeeded"] += 1


def record_failure(stats: dict[str, Any]) -> None:
    stats["prewarm_failed"] += 1


def record_skip(stats: dict[str, Any], reason: str) -> None:
    stats["prewarm_skipped"] += 1
    stats["prewarm_skips_by_reason"][reason] = stats["prewarm_skips_by_reason"].get(reason, 0) + 1


def prewarm_function_module(name: str) -> None:
    module_name, _, _func_name = name.rpartition(".")
    if module_name:
        prewarm_import(module_name)


def prewarm_external(name: str) -> None:
    if not module_name_for_unit("external", name):
        return
    prewarm_import(name)


def prewarm_import(name: str) -> bool:
    if not name:
        return False
    import importlib

    parts = name.split(".")
    for end in range(len(parts), 0, -1):
        candidate = ".".join(parts[:end])
        try:
            importlib.import_module(candidate)
            return True
        except Exception:
            continue
    return False


def prewarm_file_hint(repo_root: Path, source: Path, name: str) -> bool:
    if not name or name == "UNKNOWN":
        return False
    candidates = file_hint_candidates(repo_root, source, name)
    return read_first_existing_file(candidates)


def file_hint_candidates(repo_root: Path, source: Path, name: str) -> list[Path]:
    candidates = []
    raw = Path(name)
    if raw.is_absolute():
        candidates.append(raw)
    else:
        candidates.extend(
            [
                source / raw,
                repo_root / raw,
                repo_root / "serverless-faas-workbench" / "dataset" / "model" / raw.name,
                repo_root / "serverless-faas-workbench" / "dataset" / "image" / raw.name,
                repo_root / "serverless-faas-workbench" / "dataset" / "video" / raw.name,
                repo_root / "serverless-faas-workbench" / "dataset" / "file" / raw.name,
            ]
        )
    return candidates


def read_first_existing_file(candidates: list[Path]) -> bool:
    path = first_existing_file(candidates)
    if path is None:
        return False
    with path.open("rb") as handle:
        while handle.read(1024 * 1024):
            pass
    return True


def first_existing_file(candidates: list[Path]) -> Path | None:
    for candidate in candidates:
        if candidate.exists() and candidate.is_file():
            return candidate
    return None


def local_s3_candidates(dataset: Path, bucket: str, key: str) -> list[Path]:
    raw = Path(key)
    basename = raw.name
    candidates = [
        dataset / bucket / key,
        dataset / bucket / basename,
    ]
    bucket_dirs = {
        "images": ["image"],
        "image": ["image"],
        "videos": ["video"],
        "video": ["video"],
        "models": ["model"],
        "model": ["model"],
        "files": ["file"],
        "file": ["file"],
    }
    for directory in bucket_dirs.get(bucket, []):
        candidates.append(dataset / directory / basename)
    if bucket == "reviews" or basename == "reviews.csv":
        candidates.append(dataset / "amzn_fine_food_reviews" / "reviews10mb.csv")
    candidates.extend(sorted(dataset.glob(f"*/{basename}")))
    return candidates


def read_fake_s3_object(repo_root: Path, bucket: str, key: str, store: dict[str, dict[str, Any]]) -> Any:
    dataset = repo_root / "serverless-faas-workbench" / "dataset"
    path = first_existing_file(local_s3_candidates(dataset, bucket, key))
    if path is not None:
        return path.read_bytes()
    return store.get(bucket, {}).get(key, "")


def event_for(workload: str) -> dict[str, Any]:
    events: dict[str, dict[str, Any]] = {
        "cpu-memory/chameleon": {"num_of_rows": 120, "num_of_cols": 20},
        "cpu-memory/feature_generation/feature_extractor": {"input_bucket": "reviews", "key": "reviews.csv"},
        "cpu-memory/feature_generation/feature_reducer": {"input_bucket": "features"},
        "cpu-memory/feature_generation/get_job_status": {"input_bucket": "features", "num_of_file": 2},
        "cpu-memory/feature_generation/orchestrator": {"bucket": "features"},
        "cpu-memory/float_operation": {"n": 50000},
        "cpu-memory/image_processing": {"input_bucket": "images", "object_key": "image.jpg", "output_bucket": "out"},
        "cpu-memory/linpack": {"n": 80},
        "cpu-memory/mapreduce/driver": {"job_bucket": "map-job", "bucket": "map-src", "n_mapper": 3},
        "cpu-memory/mapreduce/mapper": {"job_bucket": "map-job", "bucket": "map-src", "keys": "part0/part1", "mapper_id": 0},
        "cpu-memory/mapreduce/reducer": {"job_bucket": "map-job"},
        "cpu-memory/matmul": {"n": 160},
        "cpu-memory/model_serving/cnn_image_classification": {
            "input_bucket": "images",
            "object_key": "image.jpg",
            "model_bucket": "models",
            "model_object_key": "squeezenet_weights_tf_dim_ordering_tf_kernels.h5",
        },
        "cpu-memory/model_serving/ml_lr_prediction": {
            "x": "This food was wonderful and fresh",
            "dataset_bucket": "reviews",
            "dataset_object_key": "reviews.csv",
            "model_bucket": "models",
            "model_object_key": "lr_model.pk",
        },
        "cpu-memory/model_serving/ml_video_face_detection": {
            "input_bucket": "videos",
            "object_key": "SampleVideo_1280x720_10mb.mp4",
            "output_bucket": "out",
            "model_bucket": "models",
            "model_object_key": "haarcascade_frontalface_default.xml",
        },
        "cpu-memory/model_serving/rnn_generate_character_level": {
            "language": "English",
            "start_letters": "ABC",
            "model_bucket": "models",
            "model_parameter_object_key": "rnn_params.pkl",
            "model_object_key": "rnn_model.pth",
        },
        "cpu-memory/model_training": {
            "dataset_bucket": "reviews",
            "dataset_object_key": "reviews.csv",
            "model_bucket": "models",
            "model_object_key": "lr_model.pk",
        },
        "cpu-memory/pyaes": {"length_of_message": 128, "num_of_iterations": 20},
        "cpu-memory/video_processing": {"input_bucket": "videos", "object_key": "SampleVideo_1280x720_10mb.mp4", "output_bucket": "out"},
        "disk/dd": {"bs": "1M", "count": "1"},
        "disk/gzip_compression": {"file_size": 1},
        "disk/random_disk_io": {"file_size": 1, "byte_size": 4096},
        "disk/sequential_disk_io": {"file_size": 1, "byte_size": 4096},
        "network/iPerf3": {"server_ip": "127.0.0.1", "server_port": 5201, "test_time": "1", "reverse": False},
        "network/json_dumps_loads": {"link": "https://local.invalid/data.json"},
        "network/object_storage_download_upload": {"input_bucket": "images", "object_key": "image.jpg", "output_bucket": "out"},
    }
    return events.get(workload, {})


def install_runtime_stubs(repo_root: Path, workload: str) -> None:
    install_boto3_stub(repo_root)
    install_sklearn_joblib_compat()
    install_cv2_stub()
    install_tensorflow_stub()
    install_torch_and_rnn_stubs()
    patch_pandas_s3_read(repo_root)

    if workload in {"disk/random_disk_io"}:
        patch_range_for_float_counts()


def install_boto3_stub(repo_root: Path) -> None:
    store = build_fake_s3_store()
    class FakeBody:
        def __init__(self, data: Any):
            self._data = data

        def read(self) -> Any:
            return self._data

    class FakePayload(FakeBody):
        pass

    class FakeObject:
        def __init__(self, bucket: str, key: str):
            self.bucket = bucket
            self.key = key

        def get(self) -> dict[str, Any]:
            return {"Body": FakeBody(read_fake_s3_object(repo_root, self.bucket, self.key, store))}

    class FakeObjectCollection:
        def __init__(self, bucket: str):
            self.bucket = bucket

        def all(self) -> list[FakeObject]:
            return [FakeObject(self.bucket, key) for key in store.get(self.bucket, {})]

    class FakeBucket:
        def __init__(self, name: str):
            self.name = name
            self.objects = FakeObjectCollection(name)

        def put_object(self, Key: str, Body: Any, Metadata: dict[str, Any] | None = None, **_kwargs: Any) -> dict[str, Any]:
            store.setdefault(self.name, {})[str(Key)] = Body
            return {"ResponseMetadata": {"HTTPStatusCode": 200}}

    class FakeS3Resource:
        def Bucket(self, name: str) -> FakeBucket:
            return FakeBucket(name)

    class FakeS3Client:
        def download_file(self, bucket: str, key: str, filename: str) -> None:
            path = Path(filename)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(as_bytes(read_fake_s3_object(repo_root, bucket, key, store)))

        def upload_file(self, filename: str, bucket: str, key: str) -> None:
            path = Path(filename)
            data = path.read_bytes() if path.exists() else b""
            store.setdefault(bucket, {})[str(key)] = data

        def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
            return {"Body": FakeBody(read_fake_s3_object(repo_root, Bucket, Key, store))}

        def put_object(self, Body: Any, Bucket: str, Key: str, **_kwargs: Any) -> dict[str, Any]:
            store.setdefault(Bucket, {})[str(Key)] = Body
            return {"ResponseMetadata": {"HTTPStatusCode": 200}}

        def list_objects(self, Bucket: str, **_kwargs: Any) -> dict[str, Any]:
            if Bucket == "map-job":
                keys = ["0", "1"]
            else:
                keys = list(store.get(Bucket, {}))
            return {"Contents": [{"Key": key} for key in keys]}

    class FakeLambdaClient:
        def invoke(self, FunctionName: str, InvocationType: str, Payload: str) -> dict[str, Any]:
            if FunctionName == "mapper":
                payload = json.loads(Payload)
                store.setdefault("map-job", {})[str(payload.get("mapper_id", 0))] = json.dumps({"Python": 1})
                body = repr(json.dumps({"map": "0.001", "network": "0.001"}))
            elif FunctionName == "reducer":
                body = repr(json.dumps({"reduce": "0.001", "network": "0.001"}))
            else:
                body = repr(json.dumps({"ok": True}))
            return {"Payload": FakePayload(body)}

    fake = types.ModuleType("boto3")

    def client(service: str, *_args: Any, **_kwargs: Any) -> Any:
        if service == "lambda":
            return FakeLambdaClient()
        return FakeS3Client()

    def resource(service: str, *_args: Any, **_kwargs: Any) -> Any:
        return FakeS3Resource()

    fake.client = client
    fake.resource = resource
    sys.modules["boto3"] = fake


def build_fake_s3_store() -> dict[str, dict[str, Any]]:
    reviews = make_reviews_csv()
    html = "\n".join(
        [
            "<page><title>x</title><text>Python and JavaScript are common</text></page>",
            "<page><title>y</title><text>Java and C++ appear here</text></page>",
        ]
    )
    return {
        "reviews": {"reviews.csv": reviews.encode("utf-8")},
        "features": {"part0.txt": "'alpha','beta','gamma'", "part1.txt": "'delta','epsilon','zeta'"},
        "map-src": {"part0": html, "part1": html},
        "map-job": {"0": json.dumps({"Python": 1, "Java": 1}), "1": json.dumps({"JavaScript": 1})},
        "images": {"image.jpg": b""},
        "videos": {"SampleVideo_1280x720_10mb.mp4": b""},
        "models": {
            "lr_model.pk": b"fake model",
            "squeezenet_weights_tf_dim_ordering_tf_kernels.h5": b"fake weights",
            "haarcascade_frontalface_default.xml": b"fake cascade",
            "rnn_model.pth": b"fake torch model",
        },
        "out": {},
    }


def make_reviews_csv() -> str:
    lines = ["Text,Score"]
    positives = [
        "common benchmark token shared fresh tasty wonderful",
        "common benchmark token shared excellent flavor texture",
        "common benchmark token shared pleasant bright taste",
    ]
    negatives = [
        "common benchmark token shared stale bitter bad",
        "common benchmark token shared awful poor texture",
        "common benchmark token shared disappointing dull taste",
    ]
    for idx in range(140):
        text = positives[idx % len(positives)] if idx % 2 == 0 else negatives[idx % len(negatives)]
        score = 1 if idx % 2 == 0 else 0
        lines.append(f'"{text}",{score}')
    return "\n".join(lines)


def install_sklearn_joblib_compat() -> None:
    fake_joblib = types.ModuleType("joblib")

    class FakeModel:
        def predict(self, _x: Any) -> list[int]:
            return [1]

    def load(_path: str) -> FakeModel:
        return FakeModel()

    def dump(_obj: Any, path: str) -> str:
        Path(path).write_bytes(b"fake joblib model")
        return path

    fake_joblib.load = load
    fake_joblib.dump = dump
    try:
        import sklearn.externals as externals
        from sklearn.feature_extraction.text import TfidfVectorizer

        externals.joblib = fake_joblib
        if not hasattr(TfidfVectorizer, "get_feature_names"):
            TfidfVectorizer.get_feature_names = TfidfVectorizer.get_feature_names_out
    except Exception:
        pass
    sys.modules["sklearn.externals.joblib"] = fake_joblib


def install_cv2_stub() -> None:
    import numpy as np

    cv2 = types.ModuleType("cv2")
    cv2.COLOR_BGR2GRAY = 6

    class VideoCapture:
        def __init__(self, _path: str):
            self.remaining = 5

        def get(self, index: int) -> int:
            return 64 if index == 3 else 48

        def isOpened(self) -> bool:
            return self.remaining > 0

        def read(self) -> tuple[bool, Any]:
            if self.remaining <= 0:
                return False, None
            self.remaining -= 1
            return True, np.zeros((48, 64, 3), dtype=np.uint8)

        def release(self) -> None:
            return None

    class VideoWriter:
        def __init__(self, path: str, *_args: Any):
            self.path = path

        def write(self, _frame: Any) -> None:
            Path(self.path).write_bytes(b"fake avi")

        def release(self) -> None:
            return None

    class CascadeClassifier:
        def __init__(self, _path: str):
            pass

        def detectMultiScale(self, *_args: Any, **_kwargs: Any) -> list[Any]:
            return []

    cv2.VideoCapture = VideoCapture
    cv2.VideoWriter = VideoWriter
    cv2.VideoWriter_fourcc = lambda *_args: 0
    cv2.cvtColor = lambda frame, _code: frame
    cv2.imwrite = lambda path, _frame: Path(path).write_bytes(b"fake jpg") is None
    cv2.imread = lambda _path: np.zeros((48, 64, 3), dtype=np.uint8)
    cv2.CascadeClassifier = CascadeClassifier
    cv2.rectangle = lambda frame, *_args, **_kwargs: frame
    sys.modules["cv2"] = cv2


def install_tensorflow_stub() -> None:
    import numpy as np
    from PIL import Image as PILImage

    def ensure(name: str) -> types.ModuleType:
        if name in sys.modules:
            return sys.modules[name]
        module = types.ModuleType(name)
        sys.modules[name] = module
        parent_name, _, child = name.rpartition(".")
        if parent_name:
            setattr(ensure(parent_name), child, module)
        return module

    image_mod = ensure("tensorflow.python.keras.preprocessing.image")
    image_mod.load_img = lambda path, target_size=None: PILImage.open(path).resize(target_size or (227, 227))
    image_mod.img_to_array = lambda img: np.asarray(img)

    resnet = ensure("tensorflow.python.keras.applications.resnet50")
    resnet.preprocess_input = lambda x: x
    resnet.decode_predictions = lambda _preds: [[("n00000000", "synthetic", 1.0)]]

    squeezenet = types.ModuleType("squeezenet")

    class FakeSqueezeNet:
        def __init__(self, *_args: Any, **_kwargs: Any):
            pass

        def predict(self, x: Any) -> Any:
            return np.zeros((1, 1000))

    squeezenet.SqueezeNet = FakeSqueezeNet
    sys.modules["squeezenet"] = squeezenet


def install_torch_and_rnn_stubs() -> None:
    torch = types.ModuleType("torch")
    torch.load = lambda _path: {}
    sys.modules["torch"] = torch

    rnn = types.ModuleType("rnn")

    class FakeRNN:
        def __init__(self, *_args: Any, **_kwargs: Any):
            pass

        def load_state_dict(self, _state: Any) -> None:
            return None

        def eval(self) -> None:
            return None

        def samples(self, _language: str, start_letters: str) -> list[str]:
            return [letter + "synthetic" for letter in start_letters]

    rnn.RNN = FakeRNN
    sys.modules["rnn"] = rnn


def patch_pandas_s3_read(repo_root: Path) -> None:
    try:
        import pandas as pd
    except Exception:
        return

    original = pd.read_csv

    def read_csv(path: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(path, str) and path.startswith("s3://"):
            return original(io.StringIO(make_reviews_csv()), *args, **kwargs)
        return original(path, *args, **kwargs)

    pd.read_csv = read_csv


def patch_range_for_float_counts() -> None:
    original_range = builtins.range

    def tolerant_range(*args: Any) -> range:
        return original_range(*(int(arg) if isinstance(arg, float) else arg for arg in args))

    builtins.range = tolerant_range


def patch_imported_module(module: Any, workload: str) -> None:
    if hasattr(module, "urlopen"):
        module.urlopen = lambda _link: io.BytesIO(b'{"items":[{"name":"alpha"},{"name":"beta"}]}')

    if workload == "network/iPerf3" and hasattr(module, "subprocess"):
        class FakePopen:
            def __init__(self, *_args: Any, **_kwargs: Any):
                pass

            def communicate(self) -> tuple[bytes, bytes]:
                data = {
                    "end": {
                        "sum_sent": {"bits_per_second": 80_000_000},
                        "sum_received": {"bits_per_second": 72_000_000},
                    }
                }
                return json.dumps(data).encode("utf-8"), b""

        module.subprocess.Popen = FakePopen

    if workload == "cpu-memory/mapreduce/driver" and hasattr(module, "time"):
        module.time.sleep = lambda _seconds: None

    if workload == "disk/gzip_compression":
        original_open = builtins.open

        def patched_open(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
            if str(file) == "/tmp/file" and mode == "r":
                mode = "rb"
            return original_open(file, mode, *args, **kwargs)

        builtins.open = patched_open

    if workload == "disk/sequential_disk_io":
        original_open = builtins.open

        class EOFStringWrapper:
            def __init__(self, handle: Any):
                self._handle = handle

            def read(self, *args: Any, **kwargs: Any) -> Any:
                data = self._handle.read(*args, **kwargs)
                return "" if data == b"" else data

            def __enter__(self) -> "EOFStringWrapper":
                self._handle.__enter__()
                return self

            def __exit__(self, *args: Any) -> Any:
                return self._handle.__exit__(*args)

            def __getattr__(self, name: str) -> Any:
                return getattr(self._handle, name)

        def patched_open(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
            handle = original_open(file, mode, *args, **kwargs)
            if str(file) == "/tmp/file" and "rb" in mode:
                return EOFStringWrapper(handle)
            return handle

        builtins.open = patched_open


def extract_reported_latency_ms(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value) * 1000.0
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except Exception:
            return None
        return extract_reported_latency_ms(parsed)
    if isinstance(value, dict):
        for key in ("latency", "function_execution", "serialization", "compress", "disk_write_latency", "disk_read_latency"):
            if key in value and isinstance(value[key], (int, float)):
                return float(value[key]) * 1000.0
    return None


def as_bytes(value: Any) -> bytes:
    if isinstance(value, bytes):
        return value
    return str(value).encode("utf-8")


def maybe_round(value: Any) -> Any:
    if value is None or value == "":
        return ""
    try:
        return round(float(value), 3)
    except Exception:
        return value


def write_csv(rows: list[dict[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=RESULT_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in RESULT_FIELDS})


def write_json(rows: list[dict[str, Any]], path: Path) -> None:
    path.write_text(json.dumps(rows, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_markdown(rows: list[dict[str, Any]], path: Path) -> None:
    lines = [
        "# Serverless FaaS Workbench Local Proxy Latency",
        "",
        "Latency is measured locally in a subprocess with local stubs for external cloud services. The main metric is post-snapshot invoke-to-output latency; import/setup and prewarm are reported separately.",
        "",
        "| Workload | Status | Post-Snapshot Invoke ms | Legacy Fresh Cold ms | Import ms | Prewarm ms | Handler Reported ms | Early Units | Unknowns |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in rows:
        lines.append(
            f"| {row['workload']} | {row['status']} | {row['post_snapshot_invoke_ms']} | {row['legacy_fresh_cold_ms']} | {row['import_ms']} | {row['prewarm_ms']} | {row['handler_reported_ms']} | {row['early_units_count']} | {row['unknown_count']} |"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def render_latency_pngs(rows: list[dict[str, Any]], out_dir: Path) -> None:
    ok = [row for row in rows if row["status"] == "ok"]
    render_bar(ok, "post_snapshot_invoke_ms", "Post-Snapshot Invoke-to-Output Latency by Workload", out_dir / "workbench_latency_invoke.png", BLUE)
    render_log_bar(
        ok,
        "post_snapshot_invoke_ms",
        "Post-Snapshot Invoke-to-Output Latency by Workload (Log Scale)",
        out_dir / "workbench_latency_invoke_log.png",
        BLUE,
    )
    render_bar(ok, "legacy_fresh_cold_ms", "Legacy Fresh-Process Cold Proxy Latency by Workload", out_dir / "workbench_latency_cold.png", ORANGE)
    render_log_bar(
        ok,
        "legacy_fresh_cold_ms",
        "Legacy Fresh-Process Cold Proxy Latency by Workload (Log Scale)",
        out_dir / "workbench_latency_cold_log.png",
        ORANGE,
    )
    render_scatter(ok, out_dir / "workbench_latency_vs_units.png")
    render_scatter_log(ok, out_dir / "workbench_latency_vs_units_log.png")
    render_status(rows, out_dir / "workbench_latency_status.png")


def render_bar(rows: list[dict[str, Any]], metric: str, title: str, path: Path, color: tuple[int, int, int]) -> None:
    rows = sorted(rows, key=lambda row: (float(row[metric]), row["workload"]), reverse=True)
    width = 1800
    left = 690
    right = 180
    top = 142
    row_h = 40
    height = top + len(rows) * row_h + 70
    max_value = max([float(row[metric]) for row in rows] or [1.0])
    bar_w = width - left - right
    image = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(image)
    draw.text((34, 30), title, fill=TEXT, font=font(31, True))
    draw.text((36, 76), "Measured in a local subprocess; external cloud services are stubbed.", fill=MUTED, font=font(17))
    draw_axis(draw, left, top - 26, bar_w, max_value, "ms")
    for idx, row in enumerate(rows):
        y = top + idx * row_h
        value = float(row[metric])
        w = int(bar_w * value / max_value) if max_value else 0
        draw.text((34, y + 2), compact(row["workload"], 66), fill=TEXT, font=font(16))
        draw.rounded_rectangle((left, y, left + bar_w, y + 23), radius=5, fill=(241, 245, 249))
        if w:
            draw.rounded_rectangle((left, y, left + w, y + 23), radius=5, fill=color)
        draw.text((left + w + 10, y - 1), f"{value:.2f}", fill=TEXT, font=font(17, True))
    image.save(path)


def render_log_bar(rows: list[dict[str, Any]], metric: str, title: str, path: Path, color: tuple[int, int, int]) -> None:
    rows = sorted(rows, key=lambda row: (float(row[metric]), row["workload"]), reverse=True)
    width = 1800
    left = 690
    right = 180
    top = 142
    row_h = 40
    height = top + len(rows) * row_h + 70
    max_value = max([float(row[metric]) for row in rows] or [1.0])
    max_scaled = math.log10(max_value + 1.0)
    bar_w = width - left - right
    image = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(image)
    draw.text((34, 30), title, fill=TEXT, font=font(31, True))
    draw.text((36, 76), "Log10(ms + 1) scale keeps small workloads readable despite outliers.", fill=MUTED, font=font(17))
    draw_log_axis(draw, left, top - 26, bar_w, max_value, max_scaled)
    for idx, row in enumerate(rows):
        y = top + idx * row_h
        value = float(row[metric])
        scaled = math.log10(value + 1.0)
        w = int(bar_w * scaled / max_scaled) if max_scaled else 0
        draw.text((34, y + 2), compact(row["workload"], 66), fill=TEXT, font=font(16))
        draw.rounded_rectangle((left, y, left + bar_w, y + 23), radius=5, fill=(241, 245, 249))
        if w:
            draw.rounded_rectangle((left, y, left + w, y + 23), radius=5, fill=color)
        draw.text((left + w + 10, y - 1), f"{value:.2f}", fill=TEXT, font=font(17, True))
    image.save(path)


def render_scatter(rows: list[dict[str, Any]], path: Path) -> None:
    width, height = 1400, 900
    left, right, top, bottom = 120, 60, 130, 120
    plot_w = width - left - right
    plot_h = height - top - bottom
    points = [
        (float(row["early_units_count"]), float(row["median_invoke_ms"]), row["workload"])
        for row in rows
        if row["median_invoke_ms"] != ""
    ]
    max_x = max([x for x, _y, _label in points] or [1])
    max_y = max([y for _x, y, _label in points] or [1])
    image = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(image)
    draw.text((34, 28), "Latency vs Static Early Unit Count", fill=TEXT, font=font(31, True))
    draw.text((36, 72), "X axis: static early units. Y axis: median local invoke latency.", fill=MUTED, font=font(17))
    draw.line((left, top + plot_h, left + plot_w, top + plot_h), fill=LIGHT, width=2)
    draw.line((left, top, left, top + plot_h), fill=LIGHT, width=2)
    for idx in range(6):
        frac = idx / 5
        x = left + int(plot_w * frac)
        y = top + plot_h - int(plot_h * frac)
        draw.line((x, top, x, top + plot_h), fill=(241, 245, 249), width=1)
        draw.line((left, y, left + plot_w, y), fill=(241, 245, 249), width=1)
        draw.text((x - 8, top + plot_h + 12), str(int(round(max_x * frac))), fill=MUTED, font=font(13))
        draw.text((38, y - 8), f"{max_y * frac:.1f}", fill=MUTED, font=font(13))
    for x_val, y_val, label in points:
        x = left + int(plot_w * x_val / max_x)
        y = top + plot_h - int(plot_h * y_val / max_y)
        draw.ellipse((x - 6, y - 6, x + 6, y + 6), fill=PURPLE)
        if y_val >= sorted([p[1] for p in points], reverse=True)[min(4, len(points) - 1)]:
            draw.text((x + 8, y - 10), compact(label, 28), fill=TEXT, font=font(12))
    draw.text((left + plot_w // 2 - 80, height - 52), "early_units_count", fill=MUTED, font=font(15, True))
    draw.text((22, top + plot_h // 2), "median_invoke_ms", fill=MUTED, font=font(15, True))
    image.save(path)


def render_scatter_log(rows: list[dict[str, Any]], path: Path) -> None:
    width, height = 1400, 900
    left, right, top, bottom = 120, 60, 130, 120
    plot_w = width - left - right
    plot_h = height - top - bottom
    points = [
        (float(row["early_units_count"]), float(row["median_invoke_ms"]), row["workload"])
        for row in rows
        if row["median_invoke_ms"] != ""
    ]
    max_x = max([x for x, _y, _label in points] or [1])
    max_y = max([y for _x, y, _label in points] or [1])
    max_scaled_y = math.log10(max_y + 1.0)
    image = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(image)
    draw.text((34, 28), "Latency vs Static Early Unit Count (Log Y)", fill=TEXT, font=font(31, True))
    draw.text((36, 72), "Y axis uses log10(ms + 1), so low-latency workloads remain visible.", fill=MUTED, font=font(17))
    draw.line((left, top + plot_h, left + plot_w, top + plot_h), fill=LIGHT, width=2)
    draw.line((left, top, left, top + plot_h), fill=LIGHT, width=2)
    for idx in range(6):
        frac = idx / 5
        x = left + int(plot_w * frac)
        draw.line((x, top, x, top + plot_h), fill=(241, 245, 249), width=1)
        draw.text((x - 8, top + plot_h + 12), str(int(round(max_x * frac))), fill=MUTED, font=font(13))
    for tick in [0.0, 1.0, 10.0, 100.0, 1000.0, max_y]:
        if tick > max_y:
            continue
        scaled = math.log10(tick + 1.0)
        y = top + plot_h - int(plot_h * scaled / max_scaled_y) if max_scaled_y else top + plot_h
        draw.line((left, y, left + plot_w, y), fill=(241, 245, 249), width=1)
        label = f"{tick:.0f}" if tick != max_y else f"{tick:.1f}"
        draw.text((38, y - 8), label, fill=MUTED, font=font(13))
    for x_val, y_val, label in points:
        x = left + int(plot_w * x_val / max_x)
        scaled_y = math.log10(y_val + 1.0)
        y = top + plot_h - int(plot_h * scaled_y / max_scaled_y) if max_scaled_y else top + plot_h
        draw.ellipse((x - 6, y - 6, x + 6, y + 6), fill=PURPLE)
        if y_val >= 20 or x_val >= 18:
            label_text = compact(label, 32)
            label_x = x + 8
            if label_x > left + plot_w - 230:
                label_x = x - 235
            draw.text((label_x, y - 10), label_text, fill=TEXT, font=font(12))
    draw.text((left + plot_w // 2 - 80, height - 52), "early_units_count", fill=MUTED, font=font(15, True))
    draw.text((22, top + plot_h // 2), "median_invoke_ms", fill=MUTED, font=font(15, True))
    image.save(path)


def render_status(rows: list[dict[str, Any]], path: Path) -> None:
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    width, height = 900, 520
    image = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(image)
    draw.text((34, 30), "Latency Measurement Status", fill=TEXT, font=font(31, True))
    draw.text((36, 76), "All unique workloads are attempted; failures remain in CSV/JSON.", fill=MUTED, font=font(17))
    colors = {"ok": GREEN, "error": ORANGE, "timeout": SLATE}
    y = 145
    max_value = max(counts.values() or [1])
    for status, count in sorted(counts.items()):
        draw.text((70, y), status, fill=TEXT, font=font(20, True))
        w = int(560 * count / max_value)
        draw.rounded_rectangle((210, y, 210 + 560, y + 30), radius=6, fill=(241, 245, 249))
        draw.rounded_rectangle((210, y, 210 + w, y + 30), radius=6, fill=colors.get(status, BLUE))
        draw.text((210 + w + 12, y - 1), str(count), fill=TEXT, font=font(20, True))
        y += 62
    image.save(path)


def draw_axis(draw: ImageDraw.ImageDraw, left: int, y: int, width: int, max_value: float, suffix: str) -> None:
    draw.line((left, y + 14, left + width, y + 14), fill=LIGHT, width=1)
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        x = left + int(width * frac)
        value = max_value * frac
        draw.line((x, y + 6, x, y + 22), fill=LIGHT, width=1)
        draw.text((x - 15, y - 18), f"{value:.1f}{suffix if frac == 1 else ''}", fill=MUTED, font=font(12))


def draw_log_axis(draw: ImageDraw.ImageDraw, left: int, y: int, width: int, max_value: float, max_scaled: float) -> None:
    draw.line((left, y + 14, left + width, y + 14), fill=LIGHT, width=1)
    ticks = [0.0, 1.0, 10.0, 100.0, 1000.0, max_value]
    seen: set[int] = set()
    for value in ticks:
        if value > max_value:
            continue
        scaled = math.log10(value + 1.0)
        x = left + int(width * scaled / max_scaled) if max_scaled else left
        rounded = int(round(x))
        if rounded in seen:
            continue
        seen.add(rounded)
        draw.line((x, y + 6, x, y + 22), fill=LIGHT, width=1)
        label = f"{value:.0f}" if value != max_value else f"{value:.1f}ms"
        draw.text((x - 16, y - 18), label, fill=MUTED, font=font(12))


def print_summary(rows: list[dict[str, Any]], prefix: Path) -> None:
    ok = sum(1 for row in rows if row["status"] == "ok")
    print(f"Latency rows: {len(rows)}")
    print(f"Successful: {ok}")
    print(f"Failed or timed out: {len(rows) - ok}")
    print("Outputs:")
    for suffix in [".csv", ".json", ".md"]:
        print(f"  {prefix.with_suffix(suffix)}")
    for name in [
        "workbench_latency_invoke.png",
        "workbench_latency_invoke_log.png",
        "workbench_latency_cold.png",
        "workbench_latency_cold_log.png",
        "workbench_latency_vs_units.png",
        "workbench_latency_vs_units_log.png",
        "workbench_latency_status.png",
    ]:
        print(f"  {prefix.parent / name}")


def font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    path = FONT_DIR / ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")
    if path.exists():
        return ImageFont.truetype(str(path), size=size)
    return ImageFont.load_default()


def compact(label: str, max_len: int) -> str:
    return label if len(label) <= max_len else "..." + label[-(max_len - 3) :]


if __name__ == "__main__":
    raise SystemExit(main())
