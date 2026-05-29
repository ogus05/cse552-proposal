from __future__ import annotations

import ast
import argparse
import csv
import html
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from earlyws.early_analysis import analyze_source, result_to_jsonable
from earlyws.stubs import StubDB


PROVIDER_PRIORITY = {"aws": 0, "openwhisk": 1, "google": 2, "azure": 3}
ENTRY_NAMES = ("lambda_handler", "main", "function_handler")
HANDLER_FILENAMES = {"lambda_function.py", "function.py", "main.py", "__init__.py", "__main__.py"}
STORAGE_EQUIVALENTS = {
    "s3_download_upload": "object_storage_download_upload",
    "bucket_download_upload": "object_storage_download_upload",
    "blob_download_upload": "object_storage_download_upload",
}


@dataclass(frozen=True)
class Candidate:
    provider: str
    key: str
    source: Path
    handler_file: Path
    entry: str


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze unique serverless-faas-workbench handler representatives.")
    parser.add_argument("--workbench", type=Path, default=Path("serverless-faas-workbench"))
    parser.add_argument("--out", type=Path, default=Path("results/workbench"))
    parser.add_argument("--summary-prefix", type=Path, default=None)
    args = parser.parse_args()

    root = args.workbench
    out_dir = args.out
    summary_prefix = args.summary_prefix or (out_dir.parent / "workbench_unique_summary")
    out_dir.mkdir(parents=True, exist_ok=True)
    candidates = discover_candidates(root)
    selected = select_representatives(candidates)
    stubs = StubDB.load(Path("stubs.yaml"))

    rows: list[dict[str, Any]] = []
    for cand in selected:
        row = analyze_candidate(cand, stubs, out_dir)
        rows.append(row)

    rows.sort(key=lambda r: r["workload"])
    write_json(rows, summary_prefix.with_suffix(".json"))
    write_csv(rows, summary_prefix.with_suffix(".csv"))
    write_markdown(rows, summary_prefix.with_suffix(".md"))
    write_graphs(rows, summary_prefix.parent)
    print_summary(rows, len(candidates), summary_prefix)
    return 0


def discover_candidates(root: Path) -> list[Candidate]:
    candidates: list[Candidate] = []
    for path in sorted(root.rglob("*.py")):
        if ".git" in path.parts or path.name in {"ops.py", "setup.py", "squeezenet.py", "rnn.py", "torch.py"}:
            continue
        provider = relative_provider(path, root)
        if provider not in PROVIDER_PRIORITY:
            continue
        entry_func = find_entry_func(path)
        if entry_func is None:
            continue
        key = canonical_workload_key(path, root, provider)
        source = source_root_for(path)
        module = module_name_for_entry(path, source)
        candidates.append(Candidate(provider, key, source, path, f"{module}.{entry_func}"))
    return candidates


def relative_provider(path: Path, root: Path) -> str:
    return path.relative_to(root).parts[0]


def find_entry_func(path: Path) -> str | None:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError:
        return None
    funcs = {node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    for name in ENTRY_NAMES:
        if name in funcs:
            return name
    return None


def canonical_workload_key(path: Path, root: Path, provider: str) -> str:
    rel = path.relative_to(root)
    parts = list(rel.parts[1:])
    if path.name in HANDLER_FILENAMES:
        parts = parts[:-1]
    else:
        if len(parts) >= 2 and parts[-2] == path.stem:
            parts = parts[:-1]
        else:
            parts[-1] = path.stem
    normalized = [STORAGE_EQUIVALENTS.get(part, part) for part in parts]
    return "/".join(normalized)


def source_root_for(path: Path) -> Path:
    if path.name in HANDLER_FILENAMES:
        return path.parent
    return path.parent


def module_name_for_entry(path: Path, source: Path) -> str:
    rel = path.relative_to(source)
    parts = list(rel.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1] or ["__init__"]
    return ".".join(parts)


def select_representatives(candidates: list[Candidate]) -> list[Candidate]:
    grouped: dict[str, list[Candidate]] = {}
    for cand in candidates:
        grouped.setdefault(cand.key, []).append(cand)
    selected: list[Candidate] = []
    for group in grouped.values():
        selected.append(
            sorted(
                group,
                key=lambda c: (PROVIDER_PRIORITY[c.provider], len(str(c.source)), str(c.handler_file)),
            )[0]
        )
    return selected


def analyze_candidate(cand: Candidate, stubs: StubDB, out_dir: Path) -> dict[str, Any]:
    row: dict[str, Any] = {
        "workload": cand.key,
        "provider": cand.provider,
        "source": str(cand.source),
        "handler_file": str(cand.handler_file),
        "entry": cand.entry,
        "status": "ok",
    }
    try:
        result = analyze_source(cand.source, cand.entry, stubs)
        data = result_to_jsonable(result)
        result_name = safe_name(cand.key) + ".json"
        write_json(data, out_dir / result_name)
        units = [str(unit) for unit in result.early_units]
        row.update(count_units(units))
        row["resources_count"] = len(result.resources)
        row["unknown_count"] = len(result.unknowns) + sum(1 for unit in units if unit.startswith("unknown:"))
        row["result_json"] = str(out_dir / result_name)
    except Exception as exc:
        row.update(empty_counts())
        row["status"] = "error"
        row["error"] = str(exc)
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


def write_json(data: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_csv(rows: list[dict[str, Any]], path: Path) -> None:
    if not rows:
        return
    fields = [
        "workload",
        "provider",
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
        "unknown_count",
        "entry",
        "source",
        "result_json",
        "error",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def write_markdown(rows: list[dict[str, Any]], path: Path) -> None:
    lines = [
        "# Serverless FaaS Workbench Unique Function Analysis",
        "",
        "Provider duplicates are collapsed by workload. Representative selection priority: AWS, OpenWhisk, Google, Azure.",
        "",
        "| Workload | Provider | Status | Early Units | Resources | Unknowns | Files | Models | S3 | Modules | External |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in rows:
        lines.append(
            "| {workload} | {provider} | {status} | {early_units_count} | {resources_count} | {unknown_count} | {file_count} | {model_count} | {s3_count} | {module_count} | {external_count} |".format(
                **{k: html.escape(str(v)) for k, v in row.items()}
            )
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_graphs(rows: list[dict[str, Any]], out_dir: Path) -> None:
    ok_rows = [row for row in rows if row["status"] == "ok"]
    write_bar_svg(
        ok_rows,
        "early_units_count",
        "Early Working-Set Unit Count by Unique Workload",
        out_dir / "workbench_graph_early_units.svg",
        "#2f6fed",
    )
    write_bar_svg(
        ok_rows,
        "resources_count",
        "Resource Hint Count by Unique Workload",
        out_dir / "workbench_graph_resources.svg",
        "#1f9d75",
    )
    write_bar_svg(
        ok_rows,
        "unknown_count",
        "Unknown Count by Unique Workload",
        out_dir / "workbench_graph_unknowns.svg",
        "#c2410c",
    )
    write_stacked_svg(ok_rows, out_dir / "workbench_graph_unit_kinds.svg")
    write_dashboard(rows, out_dir / "workbench_dashboard.html")


def write_bar_svg(rows: list[dict[str, Any]], metric: str, title: str, path: Path, color: str) -> None:
    rows = sorted(rows, key=lambda row: (int(row[metric]), row["workload"]), reverse=True)
    width = 1180
    left = 360
    right = 60
    row_h = 28
    top = 70
    height = top + len(rows) * row_h + 40
    max_value = max([int(row[metric]) for row in rows] or [1])
    bar_w = width - left - right
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        "<style>text{font-family:Arial,sans-serif;font-size:12px}.title{font-size:20px;font-weight:700}.axis{fill:#475569}.label{fill:#0f172a}.value{font-weight:700}</style>",
        f'<text class="title" x="24" y="34">{escape(title)}</text>',
        f'<text class="axis" x="{left}" y="58">0</text>',
        f'<text class="axis" x="{left + bar_w - 20}" y="58">{max_value}</text>',
    ]
    for idx, row in enumerate(rows):
        y = top + idx * row_h
        value = int(row[metric])
        w = 0 if max_value == 0 else int(bar_w * value / max_value)
        label = compact_label(str(row["workload"]))
        parts.append(f'<text class="label" x="24" y="{y + 16}">{escape(label)}</text>')
        parts.append(f'<rect x="{left}" y="{y}" width="{bar_w}" height="18" rx="3" fill="#e2e8f0"/>')
        parts.append(f'<rect x="{left}" y="{y}" width="{w}" height="18" rx="3" fill="{color}"/>')
        parts.append(f'<text class="value" x="{left + w + 6}" y="{y + 14}">{value}</text>')
    parts.append("</svg>")
    path.write_text("\n".join(parts) + "\n", encoding="utf-8")


def write_stacked_svg(rows: list[dict[str, Any]], path: Path) -> None:
    rows = sorted(rows, key=lambda row: (int(row["early_units_count"]), row["workload"]), reverse=True)
    width = 1240
    left = 360
    right = 210
    row_h = 28
    top = 80
    height = top + len(rows) * row_h + 70
    keys = [
        ("func_count", "func", "#2563eb"),
        ("module_count", "module", "#7c3aed"),
        ("external_count", "external", "#0891b2"),
        ("file_count", "file", "#16a34a"),
        ("model_count", "model", "#ca8a04"),
        ("s3_count", "s3", "#ea580c"),
        ("url_count", "url", "#dc2626"),
        ("unknown_unit_count", "unknown", "#64748b"),
    ]
    max_value = max([int(row["early_units_count"]) for row in rows] or [1])
    bar_w = width - left - right
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        "<style>text{font-family:Arial,sans-serif;font-size:12px}.title{font-size:20px;font-weight:700}.label{fill:#0f172a}.legend{fill:#334155}.value{font-weight:700}</style>",
        '<text class="title" x="24" y="34">Unit Kind Composition by Unique Workload</text>',
    ]
    lx = left
    for _key, name, color in keys:
        parts.append(f'<rect x="{lx}" y="48" width="12" height="12" fill="{color}"/>')
        parts.append(f'<text class="legend" x="{lx + 17}" y="59">{name}</text>')
        lx += 82
    for idx, row in enumerate(rows):
        y = top + idx * row_h
        label = compact_label(str(row["workload"]))
        parts.append(f'<text class="label" x="24" y="{y + 16}">{escape(label)}</text>')
        x = left
        for key, _name, color in keys:
            value = int(row[key])
            w = 0 if max_value == 0 else int(bar_w * value / max_value)
            if w > 0:
                parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="18" fill="{color}"/>')
            x += w
        parts.append(f'<text class="value" x="{left + bar_w + 8}" y="{y + 14}">{int(row["early_units_count"])}</text>')
    parts.append("</svg>")
    path.write_text("\n".join(parts) + "\n", encoding="utf-8")


def write_dashboard(rows: list[dict[str, Any]], path: Path) -> None:
    cards = [
        ("Unique workloads", len(rows)),
        ("Analyzed OK", sum(1 for row in rows if row["status"] == "ok")),
        ("Total early units", sum(int(row["early_units_count"]) for row in rows)),
        ("Total resources", sum(int(row["resources_count"]) for row in rows)),
        ("Total unknowns", sum(int(row["unknown_count"]) for row in rows)),
    ]
    table_rows = "\n".join(
        "<tr>"
        + "".join(
            f"<td>{escape(str(row.get(field, '')))}</td>"
            for field in ["workload", "provider", "status", "early_units_count", "resources_count", "unknown_count", "file_count", "model_count", "s3_count"]
        )
        + "</tr>"
        for row in rows
    )
    card_html = "\n".join(f"<div class='card'><strong>{value}</strong><span>{escape(name)}</span></div>" for name, value in cards)
    path.write_text(
        f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>Serverless FaaS Workbench Analysis</title>
<style>
body{{font-family:Arial,sans-serif;margin:24px;color:#0f172a;background:#f8fafc}}
h1{{font-size:28px}}
.cards{{display:grid;grid-template-columns:repeat(5,1fr);gap:12px;margin:18px 0}}
.card{{background:white;border:1px solid #dbe3ef;border-radius:8px;padding:14px}}
.card strong{{display:block;font-size:24px}}
.card span{{color:#475569;font-size:13px}}
img{{display:block;max-width:100%;background:white;border:1px solid #dbe3ef;border-radius:8px;margin:18px 0}}
table{{border-collapse:collapse;width:100%;background:white}}
th,td{{border-bottom:1px solid #e2e8f0;padding:8px;text-align:left;font-size:13px}}
th{{background:#eaf0f7}}
</style>
</head>
<body>
<h1>Serverless FaaS Workbench Unique Function Analysis</h1>
<p>Duplicate provider implementations are collapsed by workload. Representative priority: AWS, OpenWhisk, Google, Azure.</p>
<div class="cards">{card_html}</div>
<img src="workbench_graph_early_units.svg" alt="Early units graph">
<img src="workbench_graph_resources.svg" alt="Resources graph">
<img src="workbench_graph_unknowns.svg" alt="Unknowns graph">
<img src="workbench_graph_unit_kinds.svg" alt="Unit kinds graph">
<h2>Summary Table</h2>
<table>
<thead><tr><th>Workload</th><th>Provider</th><th>Status</th><th>Early Units</th><th>Resources</th><th>Unknowns</th><th>Files</th><th>Models</th><th>S3</th></tr></thead>
<tbody>
{table_rows}
</tbody>
</table>
</body>
</html>
""",
        encoding="utf-8",
    )


def print_summary(rows: list[dict[str, Any]], candidate_count: int, summary_prefix: Path) -> None:
    ok = [row for row in rows if row["status"] == "ok"]
    print(f"Discovered handler candidates: {candidate_count}")
    print(f"Unique workloads analyzed: {len(rows)}")
    print(f"Successful analyses: {len(ok)}")
    print(f"Failed analyses: {len(rows) - len(ok)}")
    print("Outputs:")
    print(f"  {summary_prefix.with_suffix('.json')}")
    print(f"  {summary_prefix.with_suffix('.csv')}")
    print(f"  {summary_prefix.with_suffix('.md')}")
    print(f"  {summary_prefix.parent / 'workbench_dashboard.html'}")
    print(f"  {summary_prefix.parent / 'workbench_graph_early_units.svg'}")
    print(f"  {summary_prefix.parent / 'workbench_graph_resources.svg'}")
    print(f"  {summary_prefix.parent / 'workbench_graph_unknowns.svg'}")
    print(f"  {summary_prefix.parent / 'workbench_graph_unit_kinds.svg'}")


def safe_name(key: str) -> str:
    return key.replace("/", "__").replace(" ", "_")


def compact_label(label: str) -> str:
    return label if len(label) <= 54 else "..." + label[-51:]


def escape(text: str) -> str:
    return html.escape(text, quote=True)


if __name__ == "__main__":
    raise SystemExit(main())
