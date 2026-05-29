from __future__ import annotations

import argparse
import ast
import csv
import html
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from earlyws.early_analysis import analyze_source, result_to_jsonable
from earlyws.stubs import StubDB


ENTRY_PRIORITY = ("handler", "main", "lambda_handler")
HANDLER_FILENAMES = ("execute.py", "main.py")


@dataclass(frozen=True)
class CofuncCandidate:
    workload: str
    source: Path
    handler_file: Path
    entry: str
    param_json: Path | None
    prepare_py: Path | None
    prewarm_py: Path | None


@dataclass(frozen=True)
class SkippedFile:
    workload: str
    handler_file: Path
    reason: str


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze Python functions from cofunc-artifact testcases.")
    parser.add_argument("--cofunc-root", type=Path, default=Path("/home/ogus05/office/cofunc-artifact"))
    parser.add_argument("--out-dir", type=Path, default=Path("results/cofunc"))
    parser.add_argument("--summary-prefix", type=Path, default=Path("results/cofunc_summary"))
    parser.add_argument("--stubs", type=Path, default=Path("stubs.yaml"))
    args = parser.parse_args()

    testcases_root = args.cofunc_root / "testcases" / "testcases"
    candidates, skipped = discover_candidates(testcases_root)
    stubs = StubDB.load(args.stubs)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    rows = [analyze_candidate(candidate, stubs, args.out_dir) for candidate in candidates]
    rows.extend(skipped_row(item) for item in skipped)
    rows.sort(key=lambda row: row["workload"])

    write_json(rows, args.summary_prefix.with_suffix(".json"))
    write_csv(rows, args.summary_prefix.with_suffix(".csv"))
    write_markdown(rows, args.summary_prefix.with_suffix(".md"), args.cofunc_root)
    print_summary(rows, candidates, skipped, args.summary_prefix)
    return 0


def discover_candidates(testcases_root: Path) -> tuple[list[CofuncCandidate], list[SkippedFile]]:
    candidates: list[CofuncCandidate] = []
    skipped: list[SkippedFile] = []
    seen_workloads: set[str] = set()
    files = sorted(path for name in HANDLER_FILENAMES for path in testcases_root.rglob(name))
    for path in files:
        if should_skip_path(path):
            continue
        workload = path.parent.relative_to(testcases_root).as_posix()
        if workload in seen_workloads:
            continue
        funcs = module_functions(path)
        entry_func = next((name for name in ENTRY_PRIORITY if name in funcs), None)
        if entry_func is None:
            skipped.append(SkippedFile(workload, path, "no handler/main/lambda_handler function"))
            continue
        seen_workloads.add(workload)
        module = path.stem
        source = path.parent
        candidates.append(
            CofuncCandidate(
                workload=workload,
                source=source,
                handler_file=path,
                entry=f"{module}.{entry_func}",
                param_json=optional_file(source / "param.json"),
                prepare_py=optional_file(source / "prepare.py"),
                prewarm_py=optional_file(source / "prewarm.py"),
            )
        )
    return candidates, skipped


def should_skip_path(path: Path) -> bool:
    ignored_parts = {".git", ".fc-rootfs", ".fc-config", "__pycache__"}
    return any(part in ignored_parts for part in path.parts)


def module_functions(path: Path) -> set[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError:
        return set()
    return {node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}


def optional_file(path: Path) -> Path | None:
    return path if path.exists() else None


def analyze_candidate(cand: CofuncCandidate, stubs: StubDB, out_dir: Path) -> dict[str, Any]:
    row: dict[str, Any] = {
        "workload": cand.workload,
        "status": "ok",
        "source": str(cand.source),
        "handler_file": str(cand.handler_file),
        "entry": cand.entry,
        "param_json": str(cand.param_json or ""),
        "prepare_py": str(cand.prepare_py or ""),
        "prewarm_py": str(cand.prewarm_py or ""),
    }
    param_s3_hints, param_url_hints = param_resource_hints(cand.param_json)
    row["param_s3_hints"] = ", ".join(param_s3_hints)
    row["param_url_hints"] = ", ".join(param_url_hints)
    row["param_s3_hint_count"] = len(param_s3_hints)
    row["param_url_hint_count"] = len(param_url_hints)
    try:
        result = analyze_source(cand.source, cand.entry, stubs)
        data = result_to_jsonable(result)
        result_name = safe_name(cand.workload) + ".json"
        result_path = out_dir / result_name
        write_json(data, result_path)
        units = [str(unit) for unit in result.early_units]
        row.update(count_units(units))
        row["resources_count"] = len(result.resources)
        row["unknown_count"] = len(result.unknowns) + sum(1 for unit in units if unit.startswith("unknown:"))
        row["result_json"] = str(result_path)
        row["resource_units"] = ", ".join(unit for unit in sorted(units) if is_resource_unit(unit))
    except Exception as exc:
        row.update(empty_counts())
        row["status"] = "error"
        row["error"] = str(exc)
    return row


def skipped_row(item: SkippedFile) -> dict[str, Any]:
    row: dict[str, Any] = {
        "workload": item.workload,
        "status": "skipped",
        "handler_file": str(item.handler_file),
        "entry": "",
        "source": str(item.handler_file.parent),
        "error": item.reason,
    }
    row.update(empty_counts())
    return row


def count_units(units: list[str]) -> dict[str, int]:
    counts = empty_counts()
    counts["early_units_count"] = len(units)
    for unit in units:
        kind, _, _name = unit.partition(":")
        key = {
            "func": "func_count",
            "module": "module_count",
            "external": "external_count",
            "file": "file_count",
            "model": "model_count",
            "s3": "s3_count",
            "url": "url_count",
            "unknown": "unknown_unit_count",
        }.get(kind)
        if key:
            counts[key] += 1
    return counts


def empty_counts() -> dict[str, int]:
    return {
        "early_units_count": 0,
        "resources_count": 0,
        "func_count": 0,
        "module_count": 0,
        "external_count": 0,
        "file_count": 0,
        "model_count": 0,
        "s3_count": 0,
        "url_count": 0,
        "unknown_unit_count": 0,
        "unknown_count": 0,
    }


def is_resource_unit(unit: str) -> bool:
    return unit.startswith(("file:", "model:", "s3:", "url:"))


def param_resource_hints(path: Path | None) -> tuple[list[str], list[str]]:
    if path is None:
        return [], []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return [], []
    if not isinstance(raw, dict):
        return [], []

    s3_pairs: set[str] = set()
    urls: set[str] = set()

    def add_pair(bucket: Any, key: Any) -> None:
        if isinstance(bucket, str) and isinstance(key, str):
            s3_pairs.add(f"{bucket}/{key}")

    add_pair(raw.get("input_bucket"), raw.get("object_key"))
    add_pair(raw.get("model_bucket"), raw.get("model_object_key"))

    bucket_info = raw.get("bucket")
    object_info = raw.get("object")
    if isinstance(bucket_info, dict) and isinstance(object_info, dict):
        add_pair(bucket_info.get("input"), object_info.get("key"))

    bucket = raw.get("bucket")
    keys = raw.get("keys")
    if isinstance(bucket, str) and isinstance(keys, str):
        for key in keys.split("/"):
            if key:
                add_pair(bucket, key)

    collect_urls(raw, urls)
    return sorted(s3_pairs), sorted(urls)


def collect_urls(value: Any, urls: set[str]) -> None:
    if isinstance(value, dict):
        for item in value.values():
            collect_urls(item, urls)
    elif isinstance(value, list):
        for item in value:
            collect_urls(item, urls)
    elif isinstance(value, str) and value.startswith(("http://", "https://")):
        urls.add(value)


def write_json(data: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_csv(rows: list[dict[str, Any]], path: Path) -> None:
    fields = [
        "workload",
        "status",
        "early_units_count",
        "resources_count",
        "func_count",
        "module_count",
        "external_count",
        "file_count",
        "model_count",
        "s3_count",
        "url_count",
        "param_s3_hint_count",
        "param_url_hint_count",
        "unknown_count",
        "entry",
        "source",
        "handler_file",
        "param_json",
        "prepare_py",
        "prewarm_py",
        "result_json",
        "resource_units",
        "param_s3_hints",
        "param_url_hints",
        "error",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def write_markdown(rows: list[dict[str, Any]], path: Path, cofunc_root: Path) -> None:
    ok = [row for row in rows if row["status"] == "ok"]
    skipped = [row for row in rows if row["status"] == "skipped"]
    lines = [
        "# CoFunc Python Function Static Analysis",
        "",
        f"Source artifact: `{cofunc_root}`",
        "",
        "This imports real Python function sources from `cofunc-artifact/testcases/testcases` into the `earlyws` static-analysis pipeline. It does not run the functions or require MinIO/Docker.",
        "",
        "CoFunc runtime pattern observed:",
        "",
        "- `testcases/environment/start_all.sh` starts MinIO on host networking with root/password.",
        "- Function `prepare.py` files populate buckets before invocation.",
        "- Python handlers use either `boto3.client('s3', endpoint_url=...)` or a local `storage.py` wrapper around `minio.Minio`.",
        "- The analyzer models these read/write APIs through `stubs.yaml`; output/write APIs are output boundaries.",
        "",
        f"Analyzed OK: {len(ok)}",
        f"Skipped: {len(skipped)}",
        "",
        "| Workload | Status | Entry | Early Units | Resources | Static S3 | Param S3 | Param URL | Unknowns | Result |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in rows:
        result = row.get("result_json", "")
        result_cell = f"`{result}`" if result else ""
        lines.append(
            "| {workload} | {status} | `{entry}` | {early_units_count} | {resources_count} | {s3_count} | {param_s3_hint_count} | {param_url_hint_count} | {unknown_count} | {result} |".format(
                workload=escape(str(row.get("workload", ""))),
                status=escape(str(row.get("status", ""))),
                entry=escape(str(row.get("entry", ""))),
                early_units_count=row.get("early_units_count", 0),
                resources_count=row.get("resources_count", 0),
                s3_count=row.get("s3_count", 0),
                param_s3_hint_count=row.get("param_s3_hint_count", 0),
                param_url_hint_count=row.get("param_url_hint_count", 0),
                unknown_count=row.get("unknown_count", 0),
                result=result_cell,
            )
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def print_summary(
    rows: list[dict[str, Any]],
    candidates: list[CofuncCandidate],
    skipped: list[SkippedFile],
    summary_prefix: Path,
) -> None:
    ok = [row for row in rows if row["status"] == "ok"]
    errors = [row for row in rows if row["status"] == "error"]
    print(f"Discovered Python handler candidates: {len(candidates)}")
    print(f"Skipped handler files: {len(skipped)}")
    print(f"Successful analyses: {len(ok)}")
    print(f"Failed analyses: {len(errors)}")
    print("Outputs:")
    print(f"  {summary_prefix.with_suffix('.json')}")
    print(f"  {summary_prefix.with_suffix('.csv')}")
    print(f"  {summary_prefix.with_suffix('.md')}")


def safe_name(key: str) -> str:
    return key.replace("/", "__").replace(" ", "_")


def escape(text: str) -> str:
    return html.escape(text, quote=True)


if __name__ == "__main__":
    raise SystemExit(main())
