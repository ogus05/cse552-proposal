from __future__ import annotations

import argparse
import ast
import csv
import html
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# 업로드해주신 실제 earlyws 모듈을 import 합니다.
from earlyws.early_analysis import analyze_source, result_to_jsonable
from earlyws.stubs import StubDB

ENTRY_PRIORITY = ("handler", "main", "lambda_handler")

@dataclass(frozen=True)
class CraftedCandidate:
    workload: str
    source: Path
    handler_file: Path
    entry: str

@dataclass(frozen=True)
class SkippedFile:
    workload: str
    handler_file: Path
    reason: str

def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze Python functions from benchmarks/crafted.")
    parser.add_argument("--crafted-root", type=Path, default=Path("benchmarks/crafted"))
    parser.add_argument("--out-dir", type=Path, default=Path("results/crafted"))
    parser.add_argument("--summary-prefix", type=Path, default=Path("results/crafted_summary"))
    parser.add_argument("--stubs", type=Path, default=Path("stubs.yaml"))
    args = parser.parse_args()

    candidates, skipped = discover_candidates(args.crafted_root)
    
    # stubs.yaml 로드 (실제 StubDB 사용)
    stubs = StubDB.load(args.stubs)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    # 분석 수행
    rows = [analyze_candidate(candidate, stubs, args.out_dir) for candidate in candidates]
    rows.extend(skipped_row(item) for item in skipped)
    rows.sort(key=lambda row: row["workload"])

    # 결과 저장 (analyze_cofunc_functions.py 와 동일한 포맷)
    write_json(rows, args.summary_prefix.with_suffix(".json"))
    write_csv(rows, args.summary_prefix.with_suffix(".csv"))
    write_markdown(rows, args.summary_prefix.with_suffix(".md"), args.crafted_root)
    print_summary(rows, candidates, skipped, args.summary_prefix)
    
    return 0

def discover_candidates(crafted_root: Path) -> tuple[list[CraftedCandidate], list[SkippedFile]]:
    candidates: list[CraftedCandidate] = []
    skipped: list[SkippedFile] = []
    
    if not crafted_root.exists():
        print(f"[!] Directory not found: {crafted_root}")
        return candidates, skipped

    # crafted 디렉토리 내의 모든 .py 파일을 찾습니다.
    files = sorted(crafted_root.glob("*.py"))
    
    for path in files:
        workload = path.stem
        funcs = module_functions(path)
        
        # 엔트리 포인트(handler 등) 찾기
        entry_func = next((name for name in ENTRY_PRIORITY if name in funcs), None)
        if entry_func is None:
            skipped.append(SkippedFile(workload, path, "no handler/main/lambda_handler function"))
            continue
            
        candidates.append(
            CraftedCandidate(
                workload=workload,
                source=path, # 단일 파일이 source
                handler_file=path,
                entry=f"{workload}.{entry_func}"
            )
        )
    return candidates, skipped

def module_functions(path: Path) -> set[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError:
        return set()
    return {node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}

def analyze_candidate(cand: CraftedCandidate, stubs: StubDB, out_dir: Path) -> dict[str, Any]:
    row: dict[str, Any] = {
        "workload": cand.workload,
        "status": "ok",
        "source": str(cand.source),
        "handler_file": str(cand.handler_file),
        "entry": cand.entry,
    }
    
    try:
        # 실제 분석 코어 호출 (early_analysis.py)
        result = analyze_source(cand.source, cand.entry, stubs)
        data = result_to_jsonable(result)
        
        result_name = f"{cand.workload}.json"
        result_path = out_dir / result_name
        
        # 개별 JSON 결과 저장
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
        "source": str(item.handler_file),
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
        "early_units_count": 0, "resources_count": 0, "func_count": 0,
        "module_count": 0, "external_count": 0, "file_count": 0,
        "model_count": 0, "s3_count": 0, "url_count": 0,
        "unknown_unit_count": 0, "unknown_count": 0,
    }

def is_resource_unit(unit: str) -> bool:
    return unit.startswith(("file:", "model:", "s3:", "url:"))

def write_json(data: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")

def write_csv(rows: list[dict[str, Any]], path: Path) -> None:
    fields = [
        "workload", "status", "early_units_count", "resources_count", 
        "func_count", "module_count", "external_count", "file_count", 
        "model_count", "s3_count", "url_count", "unknown_count", 
        "entry", "source", "handler_file", "result_json", "resource_units", "error"
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})

def write_markdown(rows: list[dict[str, Any]], path: Path, crafted_root: Path) -> None:
    ok = [row for row in rows if row["status"] == "ok"]
    skipped = [row for row in rows if row["status"] == "skipped"]
    lines = [
        "# Crafted Benchmarks Static Analysis",
        "",
        f"Source directory: `{crafted_root}`",
        "",
        f"Analyzed OK: {len(ok)}",
        f"Skipped: {len(skipped)}",
        "",
        "| Workload | Status | Entry | Early Units | Resources | S3 | Unknowns | Result |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in rows:
        result = row.get("result_json", "")
        result_cell = f"`{result}`" if result else ""
        lines.append(
            "| {workload} | {status} | `{entry}` | {early_units_count} | {resources_count} | {s3_count} | {unknown_count} | {result} |".format(
                workload=escape(str(row.get("workload", ""))),
                status=escape(str(row.get("status", ""))),
                entry=escape(str(row.get("entry", ""))),
                early_units_count=row.get("early_units_count", 0),
                resources_count=row.get("resources_count", 0),
                s3_count=row.get("s3_count", 0),
                unknown_count=row.get("unknown_count", 0),
                result=result_cell,
            )
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

def print_summary(
    rows: list[dict[str, Any]], candidates: list[CraftedCandidate],
    skipped: list[SkippedFile], summary_prefix: Path
) -> None:
    ok = [row for row in rows if row["status"] == "ok"]
    errors = [row for row in rows if row["status"] == "error"]
    print(f"Discovered crafted candidates: {len(candidates)}")
    print(f"Skipped files: {len(skipped)}")
    print(f"Successful analyses: {len(ok)}")
    print(f"Failed analyses: {len(errors)}")
    print("Outputs:")
    print(f"  {summary_prefix.with_suffix('.json')}")
    print(f"  {summary_prefix.with_suffix('.csv')}")
    print(f"  {summary_prefix.with_suffix('.md')}")

def escape(text: str) -> str:
    return html.escape(text, quote=True)

if __name__ == "__main__":
    raise SystemExit(main())
