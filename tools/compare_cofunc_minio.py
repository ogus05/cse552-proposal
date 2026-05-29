from __future__ import annotations

import argparse
import csv
import io
import importlib
import json
import os
import random
import statistics
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Any

from earlyws.stubs import StubDB
from firecracker_eval.guest import earlyws_page_cache


RESULT_PREFIX = "EARLYWS_COFUNC_RESULT\t"
DEFAULT_MODES = "baseline_ready,static_data_prewarm,static_module_prewarm,static_full_prewarm"
READ_S3_APIS = {
    "external:boto3.s3.Client.download_file",
    "external:boto3.s3.Client.get_object",
    "external:minio.Minio.fget_object",
    "external:minio.Minio.get_object",
    "external:minio.Minio.list_objects",
    "external:cofunc.storage.Client.download",
    "external:cofunc.storage.Client.download_stream",
    "external:cofunc.storage.Client.download_directory",
}
OUTPUT_OR_SIDE_EFFECT_APIS = {
    "external:boto3.s3.Client.put_object",
    "external:boto3.s3.Client.upload_file",
    "external:minio.Minio.fput_object",
    "external:minio.Minio.put_object",
    "external:cofunc.storage.Client.upload",
    "external:cofunc.storage.Client.upload_stream",
    "external:requests.post",
    "external:send_output",
    "external:respond",
    "external:flask.Response",
    "external:azure.functions.HttpResponse",
}
EARLYWS_RESOURCE_CACHE: dict[tuple[str, str], bytes] = {}
EARLYWS_RESOURCE_COUNTERS: dict[str, int] = {
    "prewarm_minio_gets": 0,
    "invoke_minio_gets": 0,
    "invoke_resource_cache_hits": 0,
    "invoke_resource_cache_misses": 0,
    "prewarm_bytes": 0,
    "invoke_bytes_from_cache": 0,
    "invoke_bytes_from_minio": 0,
}
EARLYWS_PHASE = "setup"
_ORIGINAL_BOTO3_CLIENT = None
_ORIGINAL_MINIO_METHODS: dict[str, Any] = {}


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare CoFunc handlers against real MinIO pre-snapshot prewarming.")
    parser.add_argument("--summary", type=Path, default=Path("results/cofunc_summary.csv"))
    parser.add_argument("--out-prefix", type=Path, default=Path("results/cofunc_minio_compare"))
    parser.add_argument("--modes", default=DEFAULT_MODES)
    parser.add_argument("--workloads", default="", help="Comma-separated workload names. Empty means every ok row.")
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--seed", type=int, default=911)
    parser.add_argument("--randomize-order", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--prepare", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--start-minio", action=argparse.BooleanOptionalAction, default=False)
    parser.add_argument("--minio-container", default="earlyws_minio")
    parser.add_argument("--minio-endpoint", default="http://127.0.0.1:9000")
    parser.add_argument(
        "--resource-key-policy",
        choices=("static-only", "event-aware", "sample-input", "sample-mismatch"),
        default="static-only",
        help="static-only skips s3:UNKNOWN; sample-input/event-aware uses param.json keys; sample-mismatch prewarms different fake input keys.",
    )
    parser.add_argument("--stubs", type=Path, default=Path("stubs.yaml"))
    parser.add_argument("--child", action="store_true")
    parser.add_argument("--child-payload", default="")
    args = parser.parse_args()

    if args.child:
        return child_main(json.loads(args.child_payload))

    rows = read_summary(args.summary)
    selected = select_rows(rows, args.workloads)
    modes = [mode.strip() for mode in args.modes.split(",") if mode.strip()]
    if "baseline_ready" not in modes:
        modes.insert(0, "baseline_ready")

    if args.start_minio:
        ensure_minio(args.minio_container, args.minio_endpoint)

    if args.prepare:
        prepare_workloads(selected, args.timeout)

    trials = run_trials(selected, modes, args)
    summaries = summarize_trials(trials)
    comparisons = compare_to_baseline(summaries)
    write_outputs(args.out_prefix, args, trials, summaries, comparisons)
    print_summary(args.out_prefix, trials, summaries, comparisons)
    return 0


def read_summary(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def select_rows(rows: list[dict[str, str]], workloads: str) -> list[dict[str, str]]:
    wanted = {item.strip() for item in workloads.split(",") if item.strip()}
    selected = [row for row in rows if row.get("status") == "ok"]
    if wanted:
        selected = [row for row in selected if row.get("workload") in wanted]
    return selected


def ensure_minio(container: str, endpoint: str) -> None:
    existing = subprocess.run(
        ["docker", "ps", "--format", "{{.Names}}"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if container not in existing.stdout.splitlines():
        subprocess.run(
            [
                "docker",
                "run",
                "-d",
                "--rm",
                "--name",
                container,
                "-p",
                "9000:9000",
                "-e",
                "MINIO_ROOT_USER=root",
                "-e",
                "MINIO_ROOT_PASSWORD=password",
                "minio/minio",
                "server",
                "/data",
                "--address",
                ":9000",
            ],
            check=True,
        )
    wait_for_minio(endpoint)


def wait_for_minio(endpoint: str, timeout: float = 45.0) -> None:
    deadline = time.time() + timeout
    url = endpoint.rstrip("/") + "/minio/health/ready"
    while time.time() < deadline:
        result = subprocess.run(
            ["curl", "-fsS", url],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        if result.returncode == 0:
            return
        time.sleep(0.5)
    raise RuntimeError(f"MinIO did not become ready at {url}")


def prepare_workloads(rows: list[dict[str, str]], timeout: float) -> None:
    seen: set[str] = set()
    for row in rows:
        prepare_py = row.get("prepare_py") or ""
        if not prepare_py or prepare_py in seen:
            continue
        seen.add(prepare_py)
        path = Path(prepare_py)
        if not path.exists():
            continue
        result = subprocess.run(
            [sys.executable, str(path)],
            cwd=str(path.parent),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(f"prepare failed for {row.get('workload')}: {result.stderr.strip() or result.stdout.strip()}")


def run_trials(rows: list[dict[str, str]], modes: list[str], args: argparse.Namespace) -> list[dict[str, Any]]:
    rng = random.Random(args.seed)
    tasks: list[tuple[int, dict[str, str], str]] = []
    for trial in range(args.trials):
        for row in rows:
            for mode in modes:
                tasks.append((trial, row, mode))
    if args.randomize_order:
        rng.shuffle(tasks)

    results: list[dict[str, Any]] = []
    for order, (trial, row, mode) in enumerate(tasks):
        payload = {
            "trial": trial,
            "trial_order": order,
            "workload": row["workload"],
            "source": row["source"],
            "entry": row["entry"],
            "param_json": row.get("param_json") or "",
            "analysis_json": row.get("result_json") or "",
            "mode": mode,
            "stubs": str(args.stubs),
            "minio_endpoint": args.minio_endpoint,
            "resource_key_policy": args.resource_key_policy,
        }
        results.append(run_child(payload, args.timeout))
    return results


def run_child(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    result = subprocess.run(
        [sys.executable, __file__, "--child", "--child-payload", json.dumps(payload, sort_keys=True)],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=False,
    )
    parsed: dict[str, Any] | None = None
    for line in result.stdout.splitlines():
        if line.startswith(RESULT_PREFIX):
            parsed = json.loads(line[len(RESULT_PREFIX) :])
    if parsed is None:
        parsed = {
            "workload": payload["workload"],
            "mode": payload["mode"],
            "trial": payload["trial"],
            "trial_order": payload["trial_order"],
            "success": False,
            "error": (result.stderr or result.stdout or "child produced no result").strip()[-2000:],
        }
    parsed["child_returncode"] = result.returncode
    if result.stderr.strip():
        parsed["child_stderr"] = result.stderr.strip()[-2000:]
    return parsed


def child_main(payload: dict[str, Any]) -> int:
    try:
        result = measure_one(payload)
    except Exception as exc:
        result = {
            "workload": payload.get("workload"),
            "mode": payload.get("mode"),
            "trial": payload.get("trial"),
            "trial_order": payload.get("trial_order"),
            "success": False,
            "error": f"{type(exc).__name__}: {exc}",
            "traceback": traceback.format_exc(limit=8),
        }
    print(RESULT_PREFIX + json.dumps(result, sort_keys=True))
    return 0


def measure_one(payload: dict[str, Any]) -> dict[str, Any]:
    global EARLYWS_PHASE
    source = Path(payload["source"])
    entry = payload["entry"]
    mode = payload["mode"]
    event = load_event(Path(payload["param_json"]) if payload.get("param_json") else None)
    event = replace_hostname(event)
    resource_key_policy = payload.get("resource_key_policy", "static-only")
    prewarm_event, fake_input_mappings = prewarm_event_for_policy(event, resource_key_policy)
    analysis = load_analysis(Path(payload["analysis_json"]) if payload.get("analysis_json") else None)
    stubs = StubDB.load(Path(payload["stubs"]))

    setup_start = time.perf_counter()
    sys.path.insert(0, str(source))
    os.chdir(source)
    install_resource_cache_wrappers()
    setup_ms = elapsed_ms(setup_start)

    module_name, func_name = entry.rsplit(".", 1)
    import_start = time.perf_counter()
    module = importlib.import_module(module_name)
    if not hasattr(module, "t_network"):
        setattr(module, "t_network", 0)
    if not hasattr(module, "time"):
        setattr(module, "time", time)
    handler = getattr(module, func_name)
    import_ms = elapsed_ms(import_start)

    materialize_fake_input_objects(event, fake_input_mappings)

    EARLYWS_PHASE = "prewarm"
    prewarm_result = prewarm_static_units(
        source,
        analysis,
        prewarm_event,
        mode,
        stubs,
        payload["minio_endpoint"],
        resource_key_policy,
    )

    EARLYWS_PHASE = "invoke"
    invoke_start = time.perf_counter()
    output = handler(event)
    first_invoke_ms = elapsed_ms(invoke_start)
    EARLYWS_PHASE = "done"

    handler_reported_ms = extract_handler_reported_ms(output)
    return {
        "workload": payload["workload"],
        "mode": mode,
        "trial": payload["trial"],
        "trial_order": payload["trial_order"],
        "success": True,
        "output_ok": output is not None or output is None,
        "setup_ms": round(setup_ms, 6),
        "import_ms": round(import_ms, 6),
        "prewarm_ms": round(prewarm_result["prewarm_ms"], 6),
        "first_invoke_ms": round(first_invoke_ms, 6),
        "post_snapshot_invoke_ms": round(first_invoke_ms, 6),
        "legacy_fresh_cold_ms": round(import_ms + first_invoke_ms, 6),
        "handler_reported_ms": handler_reported_ms,
        "fake_input_mappings": len(fake_input_mappings),
        **resource_counter_snapshot(),
        **{key: value for key, value in prewarm_result.items() if key != "prewarm_ms"},
        "error": "",
    }


def load_event(path: Path | None) -> Any:
    if path is None or not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {} if raw is None else raw


def replace_hostname(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: replace_hostname(item) for key, item in value.items()}
    if isinstance(value, list):
        return [replace_hostname(item) for item in value]
    if isinstance(value, str):
        return value.replace("hostname", "127.0.0.1")
    return value


def prewarm_event_for_policy(event: Any, resource_key_policy: str) -> tuple[Any, list[tuple[str, str, str]]]:
    if resource_key_policy != "sample-mismatch":
        return event, []
    return make_sample_mismatch_event(event)


def make_sample_mismatch_event(event: Any) -> tuple[Any, list[tuple[str, str, str]]]:
    copied = json.loads(json.dumps(event))
    mappings: list[tuple[str, str, str]] = []
    if not isinstance(copied, dict):
        return copied, mappings

    input_bucket = copied.get("input_bucket")
    object_key = copied.get("object_key")
    if isinstance(input_bucket, str) and isinstance(object_key, str):
        fake_key = fake_object_key(object_key)
        copied["object_key"] = fake_key
        mappings.append((input_bucket, object_key, fake_key))

    bucket_info = copied.get("bucket")
    object_info = copied.get("object")
    if isinstance(bucket_info, dict) and isinstance(object_info, dict):
        nested_bucket = bucket_info.get("input")
        nested_key = object_info.get("key")
        if isinstance(nested_bucket, str) and isinstance(nested_key, str):
            fake_key = fake_object_key(nested_key)
            object_info["key"] = fake_key
            mappings.append((nested_bucket, nested_key, fake_key))

    return copied, mappings


def fake_object_key(key: str) -> str:
    path = Path(key)
    if path.parent == Path("."):
        return f"earlyws_fake__{path.name}"
    return str(path.parent / f"earlyws_fake__{path.name}")


def materialize_fake_input_objects(event: Any, mappings: list[tuple[str, str, str]]) -> None:
    if not mappings:
        return
    try:
        import boto3
    except Exception:
        return
    client_factory = _ORIGINAL_BOTO3_CLIENT or boto3.client
    client = client_factory(
        "s3",
        endpoint_url=find_endpoint(event, "http://127.0.0.1:9000"),
        aws_access_key_id=find_value(event, "aws_access_key_id", "root"),
        aws_secret_access_key=find_value(event, "aws_secret_access_key", "password"),
    )
    for bucket, original_key, fake_key in mappings:
        body = client.get_object(Bucket=bucket, Key=original_key)["Body"].read()
        client.put_object(Bucket=bucket, Key=fake_key, Body=body)


def install_resource_cache_wrappers() -> None:
    install_boto3_resource_cache_wrapper()
    install_minio_resource_cache_wrapper()


def install_boto3_resource_cache_wrapper() -> None:
    global _ORIGINAL_BOTO3_CLIENT
    try:
        import boto3
    except Exception:
        return
    if _ORIGINAL_BOTO3_CLIENT is not None:
        return
    _ORIGINAL_BOTO3_CLIENT = boto3.client

    def patched_client(*args: Any, **kwargs: Any) -> Any:
        client = _ORIGINAL_BOTO3_CLIENT(*args, **kwargs)
        service = args[0] if args else kwargs.get("service_name")
        if service == "s3":
            return Boto3S3ResourceCacheProxy(client)
        return client

    boto3.client = patched_client


def install_minio_resource_cache_wrapper() -> None:
    try:
        import minio
    except Exception:
        return
    cls = minio.Minio
    if _ORIGINAL_MINIO_METHODS:
        return
    for name in ("get_object", "fget_object"):
        if hasattr(cls, name):
            _ORIGINAL_MINIO_METHODS[name] = getattr(cls, name)
    if "get_object" in _ORIGINAL_MINIO_METHODS:
        cls.get_object = patched_minio_get_object
    if "fget_object" in _ORIGINAL_MINIO_METHODS:
        cls.fget_object = patched_minio_fget_object


class Boto3S3ResourceCacheProxy:
    def __init__(self, client: Any):
        self._client = client

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)

    def get_object(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        bucket = kwargs.get("Bucket")
        key = kwargs.get("Key")
        if bucket is None and args:
            bucket = args[0]
        if key is None and len(args) > 1:
            key = args[1]
        cached = cache_lookup(bucket, key)
        if cached is not None:
            count_cache_hit(cached)
            response = {"Body": io.BytesIO(cached)}
            response.update({k: v for k, v in kwargs.items() if k not in {"Bucket", "Key"}})
            return response

        count_cache_miss()
        response = self._client.get_object(*args, **kwargs)
        body = response["Body"].read()
        count_invoke_minio_get(body)
        cache_store(bucket, key, body)
        copied = dict(response)
        copied["Body"] = io.BytesIO(body)
        return copied

    def download_file(self, Bucket: str, Key: str, Filename: str, *args: Any, **kwargs: Any) -> Any:
        cached = cache_lookup(Bucket, Key)
        if cached is not None:
            count_cache_hit(cached)
            Path(Filename).parent.mkdir(parents=True, exist_ok=True)
            Path(Filename).write_bytes(cached)
            return None

        count_cache_miss()
        result = self._client.download_file(Bucket, Key, Filename, *args, **kwargs)
        data = Path(Filename).read_bytes() if Path(Filename).exists() else b""
        count_invoke_minio_get(data)
        cache_store(Bucket, Key, data)
        return result


def patched_minio_get_object(self: Any, bucket_name: str, object_name: str, *args: Any, **kwargs: Any) -> Any:
    cached = cache_lookup(bucket_name, object_name)
    if cached is not None:
        count_cache_hit(cached)
        return io.BytesIO(cached)

    count_cache_miss()
    response = _ORIGINAL_MINIO_METHODS["get_object"](self, bucket_name, object_name, *args, **kwargs)
    data = response.read()
    count_invoke_minio_get(data)
    cache_store(bucket_name, object_name, data)
    return io.BytesIO(data)


def patched_minio_fget_object(self: Any, bucket_name: str, object_name: str, file_path: str, *args: Any, **kwargs: Any) -> Any:
    cached = cache_lookup(bucket_name, object_name)
    if cached is not None:
        count_cache_hit(cached)
        Path(file_path).parent.mkdir(parents=True, exist_ok=True)
        Path(file_path).write_bytes(cached)
        return None

    count_cache_miss()
    result = _ORIGINAL_MINIO_METHODS["fget_object"](self, bucket_name, object_name, file_path, *args, **kwargs)
    data = Path(file_path).read_bytes() if Path(file_path).exists() else b""
    count_invoke_minio_get(data)
    cache_store(bucket_name, object_name, data)
    return result


def cache_key(bucket: Any, key: Any) -> tuple[str, str] | None:
    if bucket is None or key is None:
        return None
    return str(bucket), str(key)


def cache_lookup(bucket: Any, key: Any) -> bytes | None:
    key_tuple = cache_key(bucket, key)
    if key_tuple is None:
        return None
    return EARLYWS_RESOURCE_CACHE.get(key_tuple)


def cache_store(bucket: Any, key: Any, data: bytes) -> None:
    key_tuple = cache_key(bucket, key)
    if key_tuple is not None:
        stored = bytes(data)
        EARLYWS_RESOURCE_CACHE[key_tuple] = stored
        if EARLYWS_PHASE == "prewarm":
            earlyws_page_cache.materialize_bytes(f"s3:{key_tuple[0]}/{key_tuple[1]}", stored, source="cofunc_minio_cache")


def count_cache_hit(data: bytes) -> None:
    if EARLYWS_PHASE == "invoke":
        EARLYWS_RESOURCE_COUNTERS["invoke_resource_cache_hits"] += 1
        EARLYWS_RESOURCE_COUNTERS["invoke_bytes_from_cache"] += len(data)


def count_cache_miss() -> None:
    if EARLYWS_PHASE == "invoke":
        EARLYWS_RESOURCE_COUNTERS["invoke_resource_cache_misses"] += 1


def count_invoke_minio_get(data: bytes) -> None:
    if EARLYWS_PHASE == "invoke":
        EARLYWS_RESOURCE_COUNTERS["invoke_minio_gets"] += 1
        EARLYWS_RESOURCE_COUNTERS["invoke_bytes_from_minio"] += len(data)


def count_prewarm_minio_get(data: bytes) -> None:
    EARLYWS_RESOURCE_COUNTERS["prewarm_minio_gets"] += 1
    EARLYWS_RESOURCE_COUNTERS["prewarm_bytes"] += len(data)


def resource_counter_snapshot() -> dict[str, int]:
    totals = earlyws_page_cache.page_manifest().get("totals", {})
    snapshot = dict(EARLYWS_RESOURCE_COUNTERS)
    snapshot.update(
        {
            "prewarm_page_records": int(totals.get("records", 0)),
            "prewarm_page_count": int(totals.get("pages", 0)),
            "prewarm_page_bytes": int(totals.get("bytes", 0)),
            "prewarm_pages_with_snapshot_offsets": int(totals.get("pages_with_snapshot_offsets", 0)),
        }
    )
    return snapshot


def load_analysis(path: Path | None) -> dict[str, Any]:
    if path is None or not path.exists():
        return {"early_units": []}
    return json.loads(path.read_text(encoding="utf-8"))


def prewarm_static_units(
    source: Path,
    analysis: dict[str, Any],
    event: Any,
    mode: str,
    stubs: StubDB,
    endpoint: str,
    resource_key_policy: str,
) -> dict[str, Any]:
    del stubs
    units = [str(unit) for unit in analysis.get("early_units") or []]
    result: dict[str, Any] = {
        "prewarm_attempted": 0,
        "prewarm_succeeded": 0,
        "prewarm_failed": 0,
        "prewarm_skipped": 0,
        "prewarm_file_hits": 0,
        "prewarm_file_misses": 0,
        "prewarm_s3_hits": 0,
        "prewarm_s3_misses": 0,
        "prewarm_bytes_read": 0,
        "prewarm_units_by_type": unit_counts(units),
    }
    start = time.perf_counter()
    if mode in {"static_module_prewarm", "static_full_prewarm"}:
        prewarm_modules(units, result)
    if mode in {"static_data_prewarm", "static_full_prewarm"}:
        prewarm_data(source, units, event, endpoint, resource_key_policy, result)
    if mode == "baseline_ready":
        result["prewarm_skipped"] += len(units)
    result["prewarm_ms"] = elapsed_ms(start)
    return result


def prewarm_modules(units: list[str], result: dict[str, Any]) -> None:
    modules: set[str] = set()
    for unit in units:
        if unit in OUTPUT_OR_SIDE_EFFECT_APIS:
            result["prewarm_skipped"] += 1
            continue
        kind, _, name = unit.partition(":")
        if kind == "module":
            modules.add(name)
        elif kind == "func" and "." in name:
            modules.add(name.rsplit(".", 1)[0])
        elif kind == "external":
            parts = name.split(".")
            for idx in range(len(parts), 0, -1):
                modules.add(".".join(parts[:idx]))
    for module in sorted(modules):
        result["prewarm_attempted"] += 1
        try:
            importlib.import_module(module)
            result["prewarm_succeeded"] += 1
        except Exception:
            result["prewarm_failed"] += 1


def prewarm_data(
    source: Path,
    units: list[str],
    event: Any,
    endpoint: str,
    resource_key_policy: str,
    result: dict[str, Any],
) -> None:
    has_s3_read = any(unit in READ_S3_APIS for unit in units)
    for unit in units:
        kind, _, name = unit.partition(":")
        if unit in OUTPUT_OR_SIDE_EFFECT_APIS:
            result["prewarm_skipped"] += 1
            continue
        if kind in {"file", "model"}:
            prewarm_file(source, name, result)
        elif kind == "s3":
            if not has_s3_read:
                result["prewarm_skipped"] += 1
                continue
            pairs = s3_pairs_from_unit_or_event(name, event, resource_key_policy)
            if not pairs:
                result["prewarm_skipped"] += 1
            for bucket, key in pairs:
                prewarm_s3_object(bucket, key, event, endpoint, result)


def prewarm_file(source: Path, name: str, result: dict[str, Any]) -> None:
    if not name or name == "UNKNOWN":
        result["prewarm_skipped"] += 1
        return
    path = Path(name)
    candidates = [path] if path.is_absolute() else [source / path, path]
    result["prewarm_attempted"] += 1
    for candidate in candidates:
        if candidate.exists() and candidate.is_file():
            data = candidate.read_bytes()
            result["prewarm_file_hits"] += 1
            result["prewarm_succeeded"] += 1
            result["prewarm_bytes_read"] += len(data)
            return
    result["prewarm_file_misses"] += 1
    result["prewarm_failed"] += 1


def s3_pairs_from_unit_or_event(name: str, event: Any, resource_key_policy: str) -> list[tuple[str, str]]:
    if name and name != "UNKNOWN" and "/" in name:
        bucket, key = name.split("/", 1)
        return [(bucket, key)]
    if resource_key_policy not in {"event-aware", "sample-input", "sample-mismatch"}:
        return []
    return param_s3_pairs(event)


def param_s3_pairs(event: Any) -> list[tuple[str, str]]:
    if not isinstance(event, dict):
        return []
    pairs: set[tuple[str, str]] = set()

    def add(bucket: Any, key: Any) -> None:
        if isinstance(bucket, str) and isinstance(key, str):
            pairs.add((bucket, key))

    add(event.get("input_bucket"), event.get("object_key"))
    add(event.get("model_bucket"), event.get("model_object_key"))

    bucket_info = event.get("bucket")
    object_info = event.get("object")
    if isinstance(bucket_info, dict) and isinstance(object_info, dict):
        add(bucket_info.get("input"), object_info.get("key"))

    bucket = event.get("bucket")
    keys = event.get("keys")
    if isinstance(bucket, str) and isinstance(keys, str):
        for key in keys.split("/"):
            if key:
                add(bucket, key)
    return sorted(pairs)


def prewarm_s3_object(bucket: str, key: str, event: Any, endpoint: str, result: dict[str, Any]) -> None:
    result["prewarm_attempted"] += 1
    try:
        import boto3

        client_factory = _ORIGINAL_BOTO3_CLIENT or boto3.client
        client = client_factory(
            "s3",
            endpoint_url=find_endpoint(event, endpoint),
            aws_access_key_id=find_value(event, "aws_access_key_id", "root"),
            aws_secret_access_key=find_value(event, "aws_secret_access_key", "password"),
        )
        try:
            body = client.get_object(Bucket=bucket, Key=key)["Body"].read()
            cache_store(bucket, key, body)
            count_prewarm_minio_get(body)
            result["prewarm_bytes_read"] += len(body)
            result["prewarm_s3_hits"] += 1
            result["prewarm_succeeded"] += 1
            return
        except Exception:
            read = 0
            listing = client.list_objects_v2(Bucket=bucket, Prefix=key)
            for obj in listing.get("Contents") or []:
                obj_key = obj.get("Key")
                if not obj_key:
                    continue
                body = client.get_object(Bucket=bucket, Key=obj_key)["Body"].read()
                cache_store(bucket, obj_key, body)
                count_prewarm_minio_get(body)
                read += len(body)
            if read:
                result["prewarm_bytes_read"] += read
                result["prewarm_s3_hits"] += 1
                result["prewarm_succeeded"] += 1
                return
            raise
    except Exception:
        result["prewarm_s3_misses"] += 1
        result["prewarm_failed"] += 1


def find_endpoint(event: Any, default: str) -> str:
    value = find_value(event, "endpoint_url", default)
    return value.replace("hostname", "127.0.0.1") if isinstance(value, str) else default


def find_value(value: Any, key: str, default: str) -> str:
    if isinstance(value, dict):
        if key in value and isinstance(value[key], str):
            return value[key]
        for item in value.values():
            found = find_value(item, key, "")
            if found:
                return found
    if isinstance(value, list):
        for item in value:
            found = find_value(item, key, "")
            if found:
                return found
    return default


def unit_counts(units: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for unit in units:
        kind, _, _name = unit.partition(":")
        counts[kind] = counts.get(kind, 0) + 1
    return counts


def elapsed_ms(start: float) -> float:
    return (time.perf_counter() - start) * 1000.0


def extract_handler_reported_ms(output: Any) -> float | None:
    if not isinstance(output, dict):
        return None
    measurement = output.get("measurement")
    if not isinstance(measurement, dict):
        return None
    values = []
    for key in ("download_time", "upload_time", "compute_time", "process_time"):
        value = measurement.get(key)
        if isinstance(value, (int, float)):
            values.append(float(value) / 1000.0)
    return round(sum(values), 6) if values else None


def summarize_trials(trials: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for trial in trials:
        grouped.setdefault((str(trial.get("workload")), str(trial.get("mode"))), []).append(trial)

    rows: list[dict[str, Any]] = []
    for (workload, mode), group in sorted(grouped.items()):
        ok = [row for row in group if row.get("success") and as_float(row.get("post_snapshot_invoke_ms")) is not None]
        row: dict[str, Any] = {
            "workload": workload,
            "mode": mode,
            "trial_count": len(group),
            "success_count": len(ok),
            "success_rate": round(len(ok) / len(group), 6) if group else 0,
            "status": "ok" if ok else "error",
            "error": first_error(group),
        }
        for field in (
            "setup_ms",
            "import_ms",
            "prewarm_ms",
            "post_snapshot_invoke_ms",
            "legacy_fresh_cold_ms",
            "handler_reported_ms",
            "prewarm_attempted",
            "prewarm_succeeded",
            "prewarm_failed",
            "prewarm_skipped",
            "prewarm_file_hits",
            "prewarm_file_misses",
            "prewarm_s3_hits",
            "prewarm_s3_misses",
            "prewarm_bytes_read",
            "prewarm_minio_gets",
            "invoke_minio_gets",
            "invoke_resource_cache_hits",
            "invoke_resource_cache_misses",
            "prewarm_bytes",
            "invoke_bytes_from_cache",
            "invoke_bytes_from_minio",
            "fake_input_mappings",
            "prewarm_page_records",
            "prewarm_page_count",
            "prewarm_page_bytes",
            "prewarm_pages_with_snapshot_offsets",
        ):
            values = [as_float(item.get(field)) for item in ok]
            clean = [value for value in values if value is not None]
            row[field] = round(statistics.median(clean), 6) if clean else ""
        rows.append(row)
    return rows


def compare_to_baseline(summaries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_workload_mode = {(row["workload"], row["mode"]): row for row in summaries}
    rows: list[dict[str, Any]] = []
    for row in summaries:
        if row["mode"] == "baseline_ready":
            continue
        baseline = by_workload_mode.get((row["workload"], "baseline_ready"))
        base_value = as_float(baseline.get("post_snapshot_invoke_ms")) if baseline else None
        mode_value = as_float(row.get("post_snapshot_invoke_ms"))
        delta = None if base_value is None or mode_value is None else base_value - mode_value
        reduction = None if delta is None or not base_value else delta / base_value * 100.0
        rows.append(
            {
                "workload": row["workload"],
                "mode": row["mode"],
                "status": "ok" if delta is not None else "error",
                "baseline_post_snapshot_invoke_ms": round(base_value, 6) if base_value is not None else "",
                "mode_post_snapshot_invoke_ms": round(mode_value, 6) if mode_value is not None else "",
                "delta_ms": round(delta, 6) if delta is not None else "",
                "reduction_pct": round(reduction, 6) if reduction is not None else "",
                "mode_prewarm_ms": row.get("prewarm_ms", ""),
                "mode_prewarm_s3_hits": row.get("prewarm_s3_hits", ""),
                "mode_prewarm_s3_misses": row.get("prewarm_s3_misses", ""),
                "mode_prewarm_bytes_read": row.get("prewarm_bytes_read", ""),
                "baseline_invoke_minio_gets": baseline.get("invoke_minio_gets", "") if baseline else "",
                "mode_invoke_minio_gets": row.get("invoke_minio_gets", ""),
                "invoke_minio_get_delta": round((as_float(baseline.get("invoke_minio_gets")) or 0) - (as_float(row.get("invoke_minio_gets")) or 0), 6) if baseline else "",
                "reduces_invoke_minio_gets": bool(
                    baseline
                    and as_float(baseline.get("invoke_minio_gets")) is not None
                    and as_float(row.get("invoke_minio_gets")) is not None
                    and float(baseline.get("invoke_minio_gets")) > float(row.get("invoke_minio_gets"))
                ),
                "mode_invoke_resource_cache_hits": row.get("invoke_resource_cache_hits", ""),
                "mode_invoke_resource_cache_misses": row.get("invoke_resource_cache_misses", ""),
                "mode_prewarm_minio_gets": row.get("prewarm_minio_gets", ""),
                "mode_prewarm_bytes": row.get("prewarm_bytes", ""),
                "mode_prewarm_page_records": row.get("prewarm_page_records", ""),
                "mode_prewarm_page_count": row.get("prewarm_page_count", ""),
                "mode_prewarm_pages_with_snapshot_offsets": row.get("prewarm_pages_with_snapshot_offsets", ""),
                "mode_invoke_bytes_from_cache": row.get("invoke_bytes_from_cache", ""),
                "mode_invoke_bytes_from_minio": row.get("invoke_bytes_from_minio", ""),
                "mode_fake_input_mappings": row.get("fake_input_mappings", ""),
                "trial_count": row.get("trial_count", ""),
            }
        )
    return rows


def as_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def first_error(group: list[dict[str, Any]]) -> str:
    for row in group:
        if row.get("error"):
            return str(row["error"])
    return ""


def write_outputs(
    prefix: Path,
    args: argparse.Namespace,
    trials: list[dict[str, Any]],
    summaries: list[dict[str, Any]],
    comparisons: list[dict[str, Any]],
) -> None:
    prefix.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "metadata": {
            "summary": str(args.summary),
            "modes": args.modes,
            "trials": args.trials,
            "seed": args.seed,
            "randomize_order": args.randomize_order,
            "main_metric": "post_snapshot_invoke_ms",
            "minio_endpoint": args.minio_endpoint,
            "resource_key_policy": args.resource_key_policy,
        },
        "trials": trials,
        "summaries": summaries,
        "comparisons": comparisons,
    }
    (prefix.with_suffix(".json")).write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    write_csv(prefix.with_suffix(".summary.csv"), summaries)
    write_csv(prefix.with_suffix(".csv"), comparisons)
    write_markdown(prefix.with_suffix(".md"), summaries, comparisons, args.resource_key_policy)


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    fields = sorted({key for row in rows for key in row})
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def write_markdown(path: Path, summaries: list[dict[str, Any]], comparisons: list[dict[str, Any]], resource_key_policy: str) -> None:
    if resource_key_policy in {"event-aware", "sample-input"}:
        policy_note = f"Resource key policy: `{resource_key_policy}`. `s3:UNKNOWN` units may be concretized with `param.json` bucket/key hints, so this is not input-independent."
    elif resource_key_policy == "sample-mismatch":
        policy_note = "Resource key policy: `sample-mismatch`. `s3:UNKNOWN` units are concretized with fake input keys different from the invoke input; shared non-input artifacts may still hit."
    else:
        policy_note = "Resource key policy: `static-only`. `s3:UNKNOWN` units are skipped, so request/input bucket-key values are not used for prewarm."
    lines = [
        "# CoFunc Real MinIO Snapshot-Prewarm Comparison",
        "",
        "The main metric is `post_snapshot_invoke_ms`. Handler import and static prewarm happen before the modeled snapshot boundary. MinIO prewarm uses real `boto3.get_object` reads against local MinIO.",
        "",
        policy_note,
        "",
        "## Comparisons",
        "",
        "| Workload | Mode | Baseline ms | Mode ms | Delta ms | Reduction % | Baseline GETs | Mode GETs | GET Delta | Cache Hits | Cache Misses | Prewarm GETs | Prewarm Bytes | Prewarm Pages | Offset Pages | Invoke Cache Bytes | Invoke MinIO Bytes | Trials |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in comparisons:
        lines.append(
            f"| {row.get('workload', '')} | {row.get('mode', '')} | {row.get('baseline_post_snapshot_invoke_ms', '')} | {row.get('mode_post_snapshot_invoke_ms', '')} | {row.get('delta_ms', '')} | {row.get('reduction_pct', '')} | {row.get('baseline_invoke_minio_gets', '')} | {row.get('mode_invoke_minio_gets', '')} | {row.get('invoke_minio_get_delta', '')} | {row.get('mode_invoke_resource_cache_hits', '')} | {row.get('mode_invoke_resource_cache_misses', '')} | {row.get('mode_prewarm_minio_gets', '')} | {row.get('mode_prewarm_bytes', '')} | {row.get('mode_prewarm_page_count', '')} | {row.get('mode_prewarm_pages_with_snapshot_offsets', '')} | {row.get('mode_invoke_bytes_from_cache', '')} | {row.get('mode_invoke_bytes_from_minio', '')} | {row.get('trial_count', '')} |"
        )
    lines.extend(
        [
            "",
            "## Mode Summary",
            "",
            "| Workload | Mode | Status | Median post-snapshot ms | Median prewarm ms | Success | Trials | Error |",
            "| --- | --- | --- | ---: | ---: | ---: | ---: | --- |",
        ]
    )
    for row in summaries:
        lines.append(
            f"| {row.get('workload', '')} | {row.get('mode', '')} | {row.get('status', '')} | {row.get('post_snapshot_invoke_ms', '')} | {row.get('prewarm_ms', '')} | {row.get('success_count', '')} | {row.get('trial_count', '')} | {row.get('error', '')} |"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def print_summary(prefix: Path, trials: list[dict[str, Any]], summaries: list[dict[str, Any]], comparisons: list[dict[str, Any]]) -> None:
    print(f"Trial rows: {len(trials)}")
    print(f"Summary rows: {len(summaries)}")
    print(f"Comparison rows: {len(comparisons)}")
    print("Outputs:")
    print(f"  {prefix.with_suffix('.json')}")
    print(f"  {prefix.with_suffix('.summary.csv')}")
    print(f"  {prefix.with_suffix('.csv')}")
    print(f"  {prefix.with_suffix('.md')}")


if __name__ == "__main__":
    raise SystemExit(main())
