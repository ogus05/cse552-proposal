from __future__ import annotations

import argparse
import csv
import json
import random
import statistics
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from measure_workbench_latency import (
    BG,
    BLUE,
    GREEN,
    LIGHT,
    MUTED,
    ORANGE,
    PURPLE,
    SLATE,
    TEXT,
    event_for,
    font,
    normalize_mode,
)


MEASURE_SCRIPT = Path(__file__).with_name("measure_workbench_latency.py")
DEFAULT_MODES = "baseline_ready,static_data_prewarm,static_module_prewarm,static_full_prewarm"
STATIC_MODES = {"static_data_prewarm", "static_module_prewarm", "static_full_prewarm"}
MODE_COLORS = {
    "baseline_ready": BLUE,
    "static_data_prewarm": GREEN,
    "static_module_prewarm": PURPLE,
    "static_full_prewarm": ORANGE,
}

COMPARISON_FIELDS = [
    "workload",
    "provider",
    "mode",
    "status",
    "baseline_post_snapshot_invoke_ms",
    "mode_post_snapshot_invoke_ms",
    "delta_ms",
    "reduction_pct",
    "baseline_handler_reported_ms",
    "mode_handler_reported_ms",
    "handler_delta_ms",
    "handler_reduction_pct",
    "baseline_prewarm_ms",
    "mode_prewarm_ms",
    "mode_prewarm_attempted",
    "mode_prewarm_succeeded",
    "mode_prewarm_failed",
    "mode_prewarm_skipped",
    "mode_prewarm_file_hits",
    "mode_prewarm_file_misses",
    "prewarm_units_by_type",
    "unknown_count",
    "trial_count",
    "source",
    "entry",
    "error",
]


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare workbench snapshot-ready baseline against static prewarm modes.")
    parser.add_argument("--workbench", type=Path, default=Path("serverless-faas-workbench"), help="Accepted for command compatibility; summary rows already contain workload paths.")
    parser.add_argument("--summary", type=Path, default=Path("results/workbench_unique_summary.csv"))
    parser.add_argument("--analysis-dir", type=Path, default=None)
    parser.add_argument("--out-prefix", "--out", dest="out_prefix", type=Path, default=Path("results/workbench_compare"))
    parser.add_argument("--modes", default=DEFAULT_MODES)
    parser.add_argument("--trials", type=int, default=None)
    parser.add_argument("--cold-runs", dest="legacy_cold_runs", type=int, default=None, help="Deprecated alias for --trials.")
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--seed", type=int, default=552)
    parser.add_argument("--randomize-order", dest="randomize_order", action="store_true", default=True)
    parser.add_argument("--no-randomize-order", dest="randomize_order", action="store_false")
    parser.add_argument("--only", action="append", default=[])
    args = parser.parse_args()

    trials = args.trials if args.trials is not None else (args.legacy_cold_runs if args.legacy_cold_runs is not None else 10)
    modes = parse_modes(args.modes)
    rows = load_summary(args.summary)
    if args.only:
        wanted = set(args.only)
        rows = [row for row in rows if row["workload"] in wanted]

    trial_plan = build_trial_plan(rows, modes, trials, args.randomize_order, args.seed)
    runs = [run_trial(item, args.timeout, args.analysis_dir) for item in trial_plan]
    mode_summaries = summarize_modes(rows, modes, runs)
    comparisons = build_comparisons(rows, modes, mode_summaries)

    output = {
        "metadata": {
            "summary": str(args.summary),
            "workbench": str(args.workbench),
            "analysis_dir": str(args.analysis_dir) if args.analysis_dir else "",
            "modes": modes,
            "trials": trials,
            "randomize_order": args.randomize_order,
            "seed": args.seed,
            "main_metric": "post_snapshot_invoke_ms",
            "legacy_metric": "legacy_fresh_cold_ms",
            "trial_order": [
                {"workload": item["row"]["workload"], "mode": item["mode"], "trial": item["trial"]}
                for item in trial_plan
            ],
        },
        "mode_summaries": mode_summaries,
        "comparisons": comparisons,
        "runs": runs,
    }

    write_csv(comparisons, args.out_prefix.with_suffix(".csv"))
    write_json(output, args.out_prefix.with_suffix(".json"))
    write_markdown(comparisons, mode_summaries, args.out_prefix.with_suffix(".md"))
    render_compare_pngs(mode_summaries, comparisons, args.out_prefix.parent, modes)
    print_summary(comparisons, mode_summaries, args.out_prefix)
    return 0


def parse_modes(raw: str) -> list[str]:
    modes: list[str] = []
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        mode = normalize_mode(item)
        if mode not in modes:
            modes.append(mode)
    if "baseline_ready" not in modes:
        modes.insert(0, "baseline_ready")
    return modes


def load_summary(path: Path) -> list[dict[str, Any]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def build_trial_plan(
    rows: list[dict[str, Any]],
    modes: list[str],
    trials: int,
    randomize_order: bool,
    seed: int,
) -> list[dict[str, Any]]:
    plan = [
        {"row": row, "mode": mode, "trial": trial}
        for trial in range(1, trials + 1)
        for row in rows
        for mode in modes
    ]
    if randomize_order:
        rng = random.Random(seed)
        rng.shuffle(plan)
    return plan


def run_trial(item: dict[str, Any], timeout: float, analysis_dir: Path | None) -> dict[str, Any]:
    row = item["row"]
    mode = item["mode"]
    trial = item["trial"]
    payload = {
        "mode": mode,
        "workload": row["workload"],
        "provider": row.get("provider", ""),
        "source": row["source"],
        "entry": row["entry"],
        "event": event_for(row["workload"]),
        "trials": 1,
        "repo_root": str(Path.cwd()),
        "result_json": result_json_for(row, analysis_dir),
    }
    base = {
        "workload": row["workload"],
        "provider": row.get("provider", ""),
        "mode": mode,
        "trial": trial,
        "status": "error",
        "success": False,
        "error": "",
    }
    try:
        proc = subprocess.run(
            [sys.executable, str(MEASURE_SCRIPT), "--child"],
            input=json.dumps(payload),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            cwd=Path.cwd(),
        )
    except subprocess.TimeoutExpired:
        return {**base, "status": "timeout", "error": f"timeout after {timeout:.1f}s"}
    if proc.returncode != 0:
        return {**base, "error": (proc.stderr or proc.stdout).strip()[-1200:]}
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {**base, "error": f"child emitted non-json stdout: {proc.stdout[-1200:]}"}
    if data.get("status") != "ok":
        return {**base, "error": str(data.get("error", "unknown error"))[-1200:]}
    return {
        **base,
        **data,
        "trial": trial,
        "status": "ok",
        "success": True,
        "source": row.get("source", ""),
        "entry": row.get("entry", ""),
        "early_units_count": to_int(row.get("early_units_count")),
        "resources_count": to_int(row.get("resources_count")),
    }


def result_json_for(row: dict[str, Any], analysis_dir: Path | None) -> str:
    if row.get("result_json"):
        return str(row["result_json"])
    if analysis_dir:
        return str(analysis_dir / f"{row['workload'].replace('/', '__')}.json")
    return ""


def summarize_modes(rows: list[dict[str, Any]], modes: list[str], runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for run in runs:
        grouped[(run["workload"], run["mode"])].append(run)

    summaries: list[dict[str, Any]] = []
    by_workload = {row["workload"]: row for row in rows}
    for row in rows:
        for mode in modes:
            samples = grouped.get((row["workload"], mode), [])
            summaries.append(summarize_mode(row, mode, samples, by_workload[row["workload"]]))
    return summaries


def summarize_mode(row: dict[str, Any], mode: str, samples: list[dict[str, Any]], metadata: dict[str, Any]) -> dict[str, Any]:
    ok = [sample for sample in samples if sample.get("status") == "ok"]
    errors = [str(sample.get("error", "")) for sample in samples if sample.get("status") != "ok" and sample.get("error")]
    summary = {
        "workload": row["workload"],
        "provider": row.get("provider", ""),
        "mode": mode,
        "status": "ok" if ok else "error",
        "trial_count": len(ok),
        "attempted_trial_count": len(samples),
        "source": row.get("source", ""),
        "entry": row.get("entry", ""),
        "early_units_count": to_int(metadata.get("early_units_count")),
        "resources_count": to_int(metadata.get("resources_count")),
        "unknown_count": to_int(metadata.get("unknown_count")),
        "func_count": to_int(metadata.get("func_count")),
        "module_count": to_int(metadata.get("module_count")),
        "external_count": to_int(metadata.get("external_count")),
        "file_count": to_int(metadata.get("file_count")),
        "model_count": to_int(metadata.get("model_count")),
        "s3_count": to_int(metadata.get("s3_count")),
        "url_count": to_int(metadata.get("url_count")),
        "error": " | ".join(errors)[-1600:],
    }
    if not ok:
        return fill_numeric_summary(summary)

    for key in [
        "setup_ms",
        "import_ms",
        "prewarm_ms",
        "first_invoke_ms",
        "post_snapshot_invoke_ms",
        "legacy_fresh_cold_ms",
    ]:
        summary[key] = rounded(median_numeric(ok, key))
    handler_reported = median_optional_numeric(ok, "handler_reported_ms")
    summary["handler_reported_ms"] = rounded(handler_reported) if handler_reported is not None else ""
    for key in [
        "prewarm_attempted",
        "prewarm_succeeded",
        "prewarm_failed",
        "prewarm_skipped",
        "prewarm_file_hits",
        "prewarm_file_misses",
    ]:
        summary[key] = sum(to_int(sample.get(key)) for sample in ok)
    summary["prewarm_units_by_type"] = merge_unit_counts(ok)
    summary["output_ok_count"] = sum(1 for sample in ok if sample.get("output_ok", True))
    return summary


def fill_numeric_summary(summary: dict[str, Any]) -> dict[str, Any]:
    for key in [
        "setup_ms",
        "import_ms",
        "prewarm_ms",
        "first_invoke_ms",
        "post_snapshot_invoke_ms",
        "legacy_fresh_cold_ms",
        "prewarm_attempted",
        "prewarm_succeeded",
        "prewarm_failed",
        "prewarm_skipped",
        "prewarm_file_hits",
        "prewarm_file_misses",
        "output_ok_count",
    ]:
        summary.setdefault(key, "")
    summary.setdefault("prewarm_units_by_type", {})
    return summary


def build_comparisons(rows: list[dict[str, Any]], modes: list[str], mode_summaries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    summaries = {(row["workload"], row["mode"]): row for row in mode_summaries}
    comparisons: list[dict[str, Any]] = []
    for row in rows:
        baseline = summaries.get((row["workload"], "baseline_ready"))
        for mode in modes:
            if mode == "baseline_ready":
                continue
            candidate = summaries.get((row["workload"], mode))
            if not baseline or not candidate:
                continue
            comparisons.append(compute_comparison(row, baseline, candidate))
    return comparisons


def compute_comparison(row: dict[str, Any], baseline: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    base = {
        "workload": row["workload"],
        "provider": row.get("provider", ""),
        "mode": candidate.get("mode", ""),
        "status": "error",
        "source": row.get("source", ""),
        "entry": row.get("entry", ""),
        "unknown_count": row.get("unknown_count", ""),
        "trial_count": candidate.get("trial_count", 0),
        "error": "",
    }
    if baseline.get("status") != "ok" or candidate.get("status") != "ok":
        base["error"] = f"baseline={baseline.get('error', '')}; {candidate.get('mode', '')}={candidate.get('error', '')}"[-1600:]
        return fill_comparison(base)

    baseline_value = to_float(baseline.get("post_snapshot_invoke_ms"))
    candidate_value = to_float(candidate.get("post_snapshot_invoke_ms"))
    if baseline_value is None or candidate_value is None:
        base["error"] = "missing post_snapshot_invoke_ms"
        return fill_comparison(base)

    delta = baseline_value - candidate_value
    reduction = (delta / baseline_value * 100.0) if baseline_value and baseline_value > 0 else None
    base.update(
        {
            "status": "ok",
            "baseline_post_snapshot_invoke_ms": rounded(baseline_value),
            "mode_post_snapshot_invoke_ms": rounded(candidate_value),
            "delta_ms": rounded(delta),
            "reduction_pct": rounded(reduction) if reduction is not None else "",
            "baseline_prewarm_ms": rounded(to_float(baseline.get("prewarm_ms")) or 0.0),
            "mode_prewarm_ms": rounded(to_float(candidate.get("prewarm_ms")) or 0.0),
            "mode_prewarm_attempted": candidate.get("prewarm_attempted", 0),
            "mode_prewarm_succeeded": candidate.get("prewarm_succeeded", 0),
            "mode_prewarm_failed": candidate.get("prewarm_failed", 0),
            "mode_prewarm_skipped": candidate.get("prewarm_skipped", 0),
            "mode_prewarm_file_hits": candidate.get("prewarm_file_hits", 0),
            "mode_prewarm_file_misses": candidate.get("prewarm_file_misses", 0),
            "prewarm_units_by_type": json.dumps(candidate.get("prewarm_units_by_type", {}), sort_keys=True),
            "error": "",
        }
    )
    baseline_handler = to_float(baseline.get("handler_reported_ms"))
    candidate_handler = to_float(candidate.get("handler_reported_ms"))
    if baseline_handler is not None and candidate_handler is not None:
        handler_delta = baseline_handler - candidate_handler
        handler_reduction = (handler_delta / baseline_handler * 100.0) if baseline_handler and baseline_handler > 0 else None
        base.update(
            {
                "baseline_handler_reported_ms": rounded(baseline_handler),
                "mode_handler_reported_ms": rounded(candidate_handler),
                "handler_delta_ms": rounded(handler_delta),
                "handler_reduction_pct": rounded(handler_reduction) if handler_reduction is not None else "",
            }
        )
    return fill_comparison(base)


def fill_comparison(row: dict[str, Any]) -> dict[str, Any]:
    for field in COMPARISON_FIELDS:
        row.setdefault(field, "")
    return row


def render_compare_pngs(
    mode_summaries: list[dict[str, Any]],
    comparisons: list[dict[str, Any]],
    out_dir: Path,
    modes: list[str],
) -> None:
    ok_summaries = [row for row in mode_summaries if row["status"] == "ok"]
    ok_comparisons = [row for row in comparisons if row["status"] == "ok"]
    render_grouped_latency(ok_summaries, modes, out_dir / "workbench_post_snapshot_invoke_ms.png", log_scale=False)
    render_grouped_latency(ok_summaries, modes, out_dir / "workbench_post_snapshot_invoke_ms_log.png", log_scale=True)
    render_comparison_bar(ok_comparisons, "delta_ms", "Post-Snapshot Invoke Delta vs Baseline", "Delta ms", out_dir / "workbench_post_snapshot_invoke_delta_ms.png")
    render_comparison_bar(ok_comparisons, "reduction_pct", "Post-Snapshot Invoke Reduction vs Baseline", "Reduction %", out_dir / "workbench_post_snapshot_invoke_reduction_pct.png")
    render_prewarm_cost(ok_summaries, modes, out_dir / "workbench_offline_prewarm_cost_ms.png")
    render_unit_counts(ok_summaries, out_dir / "workbench_prewarm_unit_counts.png")
    render_success_stats(ok_summaries, modes, out_dir / "workbench_prewarm_success_stats.png")
    render_function_execution(ok_summaries, modes, out_dir / "workbench_function_execution_ms.png", log_scale=False)
    render_function_execution(ok_summaries, modes, out_dir / "workbench_function_execution_ms_log.png", log_scale=True)
    render_comparison_bar(
        [row for row in ok_comparisons if row.get("handler_delta_ms") not in ("", None)],
        "handler_delta_ms",
        "Handler-Reported Function Execution Delta vs Baseline",
        "Delta ms",
        out_dir / "workbench_function_execution_delta_ms.png",
    )
    render_comparison_bar(
        [row for row in ok_comparisons if row.get("handler_reduction_pct") not in ("", None)],
        "handler_reduction_pct",
        "Handler-Reported Function Execution Reduction vs Baseline",
        "Reduction %",
        out_dir / "workbench_function_execution_reduction_pct.png",
    )


def render_grouped_latency(rows: list[dict[str, Any]], modes: list[str], path: Path, log_scale: bool) -> None:
    by_workload: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in rows:
        by_workload[row["workload"]][row["mode"]] = row
    workloads = sorted(
        by_workload,
        key=lambda workload: to_float(by_workload[workload].get("baseline_ready", {}).get("post_snapshot_invoke_ms")) or 0.0,
        reverse=True,
    )
    width = 1980
    left = 690
    right = 170
    top = 170
    row_h = max(46, 18 + 12 * len(modes))
    height = top + len(workloads) * row_h + 80
    values = [
        to_float(by_workload[workload].get(mode, {}).get("post_snapshot_invoke_ms")) or 0.0
        for workload in workloads
        for mode in modes
    ]
    max_value = max(values + [1.0])
    max_scaled = scaled(max_value, log_scale)
    bar_w = width - left - right
    image = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(image)
    title = "Post-Snapshot Invoke-to-Output Latency (ms)"
    if log_scale:
        title += " - Log Scale"
    draw.text((34, 28), title, fill=TEXT, font=font(31, True))
    subtitle = "Import/setup and offline prewarm are outside the measured post-snapshot critical path."
    if log_scale:
        subtitle += " Axis uses log10(ms + 1)."
    draw.text((36, 74), subtitle, fill=MUTED, font=font(17))
    draw_latency_legend(draw, left, 112, modes)
    draw_axis(draw, left, top - 28, bar_w, max_value, max_scaled, log_scale, "ms")
    bar_h = 10
    gap = 4
    for idx, workload in enumerate(workloads):
        y = top + idx * row_h
        draw.text((34, y + 8), compact(workload, 66), fill=TEXT, font=font(16))
        for mode_idx, mode in enumerate(modes):
            row = by_workload[workload].get(mode)
            if not row:
                continue
            value = to_float(row.get("post_snapshot_invoke_ms")) or 0.0
            y_bar = y + mode_idx * (bar_h + gap)
            draw_bar(draw, left, y_bar, bar_w, value, max_scaled, log_scale, MODE_COLORS.get(mode, SLATE), bar_h)
            if mode_idx == 0:
                draw.text((left + bar_w + 12, y_bar - 3), f"{value:.2f}", fill=TEXT, font=font(13, True))
    image.save(path)


def render_function_execution(rows: list[dict[str, Any]], modes: list[str], path: Path, log_scale: bool) -> None:
    available = [row for row in rows if row.get("handler_reported_ms") not in ("", None)]
    by_workload: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in available:
        by_workload[row["workload"]][row["mode"]] = row
    workloads = sorted(
        by_workload,
        key=lambda workload: to_float(by_workload[workload].get("baseline_ready", {}).get("handler_reported_ms")) or 0.0,
        reverse=True,
    )
    width = 1980
    left = 690
    right = 170
    top = 170
    row_h = max(46, 18 + 12 * len(modes))
    height = top + len(workloads) * row_h + 80
    values = [
        to_float(by_workload[workload].get(mode, {}).get("handler_reported_ms")) or 0.0
        for workload in workloads
        for mode in modes
    ]
    max_value = max(values + [1.0])
    max_scaled = scaled(max_value, log_scale)
    bar_w = width - left - right
    image = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(image)
    title = "Handler-Reported Function Execution Time (ms)"
    if log_scale:
        title += " - Log Scale"
    draw.text((34, 28), title, fill=TEXT, font=font(31, True))
    subtitle = "Only workloads that return an internal function execution metric are included."
    if log_scale:
        subtitle += " Axis uses log10(ms + 1)."
    draw.text((36, 74), subtitle, fill=MUTED, font=font(17))
    draw_latency_legend(draw, left, 112, modes)
    draw_axis(draw, left, top - 28, bar_w, max_value, max_scaled, log_scale, "ms")
    bar_h = 10
    gap = 4
    for idx, workload in enumerate(workloads):
        y = top + idx * row_h
        draw.text((34, y + 8), compact(workload, 66), fill=TEXT, font=font(16))
        for mode_idx, mode in enumerate(modes):
            row = by_workload[workload].get(mode)
            if not row:
                continue
            value = to_float(row.get("handler_reported_ms")) or 0.0
            y_bar = y + mode_idx * (bar_h + gap)
            draw_bar(draw, left, y_bar, bar_w, value, max_scaled, log_scale, MODE_COLORS.get(mode, SLATE), bar_h)
            if mode_idx == 0:
                draw.text((left + bar_w + 12, y_bar - 3), f"{value:.2f}", fill=TEXT, font=font(13, True))
    image.save(path)


def render_comparison_bar(rows: list[dict[str, Any]], metric: str, title: str, unit: str, path: Path) -> None:
    rows = sorted(rows, key=lambda row: to_float(row.get(metric)) or 0.0, reverse=True)
    width = 1900
    left = 780
    right = 130
    top = 132
    row_h = 32
    height = top + len(rows) * row_h + 70
    values = [to_float(row.get(metric)) or 0.0 for row in rows]
    max_abs = max([abs(value) for value in values] or [1.0])
    bar_w = width - left - right
    zero_x = left + bar_w // 2
    image = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(image)
    draw.text((34, 30), title, fill=TEXT, font=font(31, True))
    draw.text((36, 76), "Positive means the static mode is faster than baseline_ready.", fill=MUTED, font=font(17))
    draw.line((zero_x, top - 10, zero_x, height - 52), fill=SLATE, width=2)
    for idx, row in enumerate(rows):
        y = top + idx * row_h
        value = to_float(row.get(metric)) or 0.0
        length = int((bar_w / 2) * abs(value) / max_abs) if max_abs else 0
        color = GREEN if value >= 0 else ORANGE
        label = f"{row['workload']} [{short_mode(row['mode'])}]"
        draw.text((34, y + 1), compact(label, 76), fill=TEXT, font=font(14))
        if value >= 0:
            draw.rounded_rectangle((zero_x, y, zero_x + length, y + 18), radius=4, fill=color)
            label_x = zero_x + length + 8
        else:
            draw.rounded_rectangle((zero_x - length, y, zero_x, y + 18), radius=4, fill=color)
            label_x = max(left, zero_x - length - 96)
        suffix = "%" if unit == "Reduction %" else ""
        draw.text((label_x, y - 2), f"{value:.2f}{suffix}", fill=TEXT, font=font(14, True))
    image.save(path)


def render_prewarm_cost(rows: list[dict[str, Any]], modes: list[str], path: Path) -> None:
    static_rows = [row for row in rows if row["mode"] in STATIC_MODES]
    render_simple_rows(
        static_rows,
        "prewarm_ms",
        "Offline Static Prewarm Cost (ms)",
        "Reported separately; excluded from post-snapshot invoke-to-output latency.",
        path,
    )


def render_unit_counts(rows: list[dict[str, Any]], path: Path) -> None:
    full_rows = [row for row in rows if row["mode"] == "static_full_prewarm"]
    full_rows = sorted(full_rows, key=lambda row: int(row.get("early_units_count") or 0), reverse=True)
    width = 1800
    left = 690
    right = 170
    top = 138
    row_h = 38
    height = top + len(full_rows) * row_h + 75
    max_value = max([int(row.get("early_units_count") or 0) for row in full_rows] or [1])
    bar_w = width - left - right
    image = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(image)
    draw.text((34, 30), "Static Early Unit Counts by Workload", fill=TEXT, font=font(31, True))
    draw.text((36, 76), "Stacked counts from static analysis: code/module units, data/resource units, and unknowns.", fill=MUTED, font=font(17))
    draw_stack_legend(draw, left, 108)
    for idx, row in enumerate(full_rows):
        y = top + idx * row_h
        code = int(row.get("func_count") or 0) + int(row.get("module_count") or 0) + int(row.get("external_count") or 0)
        data = int(row.get("file_count") or 0) + int(row.get("model_count") or 0) + int(row.get("s3_count") or 0) + int(row.get("url_count") or 0)
        unknown = int(row.get("unknown_count") or 0)
        draw.text((34, y + 1), compact(row["workload"], 66), fill=TEXT, font=font(15))
        x = left
        for value, color in [(code, BLUE), (data, GREEN), (unknown, ORANGE)]:
            w = int(bar_w * value / max_value) if max_value else 0
            if w:
                draw.rectangle((x, y, x + w, y + 20), fill=color)
            x += w
        total = code + data + unknown
        draw.text((left + bar_w + 10, y - 1), str(total), fill=TEXT, font=font(15, True))
    image.save(path)


def render_success_stats(rows: list[dict[str, Any]], modes: list[str], path: Path) -> None:
    aggregates: list[dict[str, Any]] = []
    for mode in modes:
        if mode == "baseline_ready":
            continue
        subset = [row for row in rows if row["mode"] == mode]
        aggregates.append(
            {
                "mode": mode,
                "prewarm_succeeded": sum(to_int(row.get("prewarm_succeeded")) for row in subset),
                "prewarm_failed": sum(to_int(row.get("prewarm_failed")) for row in subset),
                "prewarm_skipped": sum(to_int(row.get("prewarm_skipped")) for row in subset),
            }
        )
    width, height = 1100, 560
    left, right, top, bottom = 220, 90, 130, 90
    plot_w = width - left - right
    row_h = 78
    max_value = max(
        [
            row["prewarm_succeeded"] + row["prewarm_failed"] + row["prewarm_skipped"]
            for row in aggregates
        ]
        or [1]
    )
    image = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(image)
    draw.text((34, 30), "Prewarm Success / Failure / Skip Counts", fill=TEXT, font=font(31, True))
    draw.text((36, 76), "Aggregated across workloads and randomized trials.", fill=MUTED, font=font(17))
    draw_success_legend(draw, left, 106)
    for idx, row in enumerate(aggregates):
        y = top + idx * row_h
        draw.text((34, y + 8), short_mode(row["mode"]), fill=TEXT, font=font(17, True))
        x = left
        for key, color in [("prewarm_succeeded", GREEN), ("prewarm_failed", ORANGE), ("prewarm_skipped", SLATE)]:
            value = row[key]
            w = int(plot_w * value / max_value) if max_value else 0
            if w:
                draw.rectangle((x, y, x + w, y + 28), fill=color)
                draw.text((x + 6, y + 5), str(value), fill=BG, font=font(13, True))
            x += w
    image.save(path)


def render_simple_rows(rows: list[dict[str, Any]], metric: str, title: str, subtitle: str, path: Path) -> None:
    rows = sorted(rows, key=lambda row: to_float(row.get(metric)) or 0.0, reverse=True)
    width = 1900
    left = 760
    right = 170
    top = 132
    row_h = 32
    height = top + len(rows) * row_h + 70
    max_value = max([to_float(row.get(metric)) or 0.0 for row in rows] + [1.0])
    bar_w = width - left - right
    image = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(image)
    draw.text((34, 30), title, fill=TEXT, font=font(31, True))
    draw.text((36, 76), subtitle, fill=MUTED, font=font(17))
    for idx, row in enumerate(rows):
        y = top + idx * row_h
        value = to_float(row.get(metric)) or 0.0
        label = f"{row['workload']} [{short_mode(row['mode'])}]"
        draw.text((34, y + 1), compact(label, 76), fill=TEXT, font=font(14))
        draw.rounded_rectangle((left, y, left + bar_w, y + 18), radius=4, fill=(241, 245, 249))
        w = int(bar_w * value / max_value) if max_value else 0
        if w:
            draw.rounded_rectangle((left, y, left + w, y + 18), radius=4, fill=PURPLE)
        draw.text((left + w + 8, y - 2), f"{value:.2f}", fill=TEXT, font=font(14, True))
    image.save(path)


def draw_bar(
    draw: ImageDraw.ImageDraw,
    left: int,
    y: int,
    bar_w: int,
    value: float,
    max_scaled: float,
    log_scale: bool,
    color: tuple[int, int, int],
    height: int,
) -> None:
    w = int(bar_w * scaled(value, log_scale) / max_scaled) if max_scaled else 0
    draw.rounded_rectangle((left, y, left + bar_w, y + height), radius=3, fill=(241, 245, 249))
    if w:
        draw.rounded_rectangle((left, y, left + w, y + height), radius=3, fill=color)


def draw_axis(
    draw: ImageDraw.ImageDraw,
    left: int,
    y: int,
    width: int,
    max_value: float,
    max_scaled: float,
    log_scale: bool,
    unit: str,
) -> None:
    draw.line((left, y + 14, left + width, y + 14), fill=LIGHT, width=1)
    ticks = [0, 1, 10, 100, 1000, max_value] if log_scale else [max_value * f for f in (0, 0.25, 0.5, 0.75, 1)]
    seen: set[int] = set()
    for value in ticks:
        if value > max_value:
            continue
        x = left + int(width * scaled(value, log_scale) / max_scaled) if max_scaled else left
        if x in seen:
            continue
        seen.add(x)
        draw.line((x, y + 6, x, y + 22), fill=LIGHT, width=1)
        label = f"{value:.0f}" if value != max_value else f"{value:.1f}{unit}"
        draw.text((x - 16, y - 18), label, fill=MUTED, font=font(12))


def draw_latency_legend(draw: ImageDraw.ImageDraw, x: int, y: int, modes: list[str]) -> None:
    cursor = x
    for mode in modes:
        draw.rectangle((cursor, y, cursor + 16, y + 16), fill=MODE_COLORS.get(mode, SLATE))
        draw.text((cursor + 23, y - 2), short_mode(mode), fill=MUTED, font=font(14))
        cursor += 175


def draw_stack_legend(draw: ImageDraw.ImageDraw, x: int, y: int) -> None:
    items = [("code/module", BLUE), ("data/resource", GREEN), ("unknown", ORANGE)]
    cursor = x
    for label, color in items:
        draw.rectangle((cursor, y, cursor + 16, y + 16), fill=color)
        draw.text((cursor + 23, y - 2), label, fill=MUTED, font=font(14))
        cursor += 150


def draw_success_legend(draw: ImageDraw.ImageDraw, x: int, y: int) -> None:
    items = [("succeeded", GREEN), ("failed", ORANGE), ("skipped", SLATE)]
    cursor = x
    for label, color in items:
        draw.rectangle((cursor, y, cursor + 16, y + 16), fill=color)
        draw.text((cursor + 23, y - 2), label, fill=MUTED, font=font(14))
        cursor += 130


def write_csv(rows: list[dict[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COMPARISON_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in COMPARISON_FIELDS})


def write_json(data: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_markdown(comparisons: list[dict[str, Any]], mode_summaries: list[dict[str, Any]], path: Path) -> None:
    lines = [
        "# Workbench Snapshot-Model Comparison",
        "",
        "The main metric is post-snapshot invoke-to-output latency. Handler import/setup and static prewarm happen before the modeled snapshot boundary. Static prewarm cost is reported separately as offline snapshot-preparation cost.",
        "",
        "| Workload | Mode | Status | Baseline Post-Snapshot ms | Mode Post-Snapshot ms | Delta ms | Reduction % | Function Delta ms | Function Reduction % | Prewarm ms | Attempts | Success | Failed | Skipped | Unknowns | Trials |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in comparisons:
        lines.append(
            f"| {row['workload']} | {short_mode(row['mode'])} | {row['status']} | {row.get('baseline_post_snapshot_invoke_ms', '')} | {row.get('mode_post_snapshot_invoke_ms', '')} | {row.get('delta_ms', '')} | {row.get('reduction_pct', '')} | {row.get('handler_delta_ms', '')} | {row.get('handler_reduction_pct', '')} | {row.get('mode_prewarm_ms', '')} | {row.get('mode_prewarm_attempted', '')} | {row.get('mode_prewarm_succeeded', '')} | {row.get('mode_prewarm_failed', '')} | {row.get('mode_prewarm_skipped', '')} | {row.get('unknown_count', '')} | {row.get('trial_count', '')} |"
        )
    ok_modes = [row for row in mode_summaries if row["status"] == "ok"]
    if ok_modes:
        lines.extend(["", "## Mode Median Summary", ""])
        lines.append("| Mode | Median Post-Snapshot ms | Median Offline Prewarm ms | Successful Samples |")
        lines.append("| --- | ---: | ---: | ---: |")
        for mode in sorted({row["mode"] for row in ok_modes}):
            subset = [row for row in ok_modes if row["mode"] == mode]
            lines.append(
                f"| {short_mode(mode)} | {rounded(statistics.median(float(row['post_snapshot_invoke_ms']) for row in subset))} | {rounded(statistics.median(float(row['prewarm_ms']) for row in subset))} | {sum(int(row['trial_count']) for row in subset)} |"
            )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def print_summary(comparisons: list[dict[str, Any]], mode_summaries: list[dict[str, Any]], prefix: Path) -> None:
    ok = [row for row in comparisons if row["status"] == "ok"]
    print(f"Compared rows: {len(comparisons)}")
    print(f"Successful comparisons: {len(ok)}")
    print(f"Failed comparisons: {len(comparisons) - len(ok)}")
    for mode in sorted({row["mode"] for row in ok}):
        subset = [row for row in ok if row["mode"] == mode]
        median_delta = statistics.median(float(row["delta_ms"]) for row in subset) if subset else 0.0
        median_reduction = statistics.median(float(row["reduction_pct"]) for row in subset) if subset else 0.0
        print(f"{mode}: median delta {median_delta:.3f} ms, median reduction {median_reduction:.3f}%")
    print("Outputs:")
    for suffix in [".csv", ".json", ".md"]:
        print(f"  {prefix.with_suffix(suffix)}")
    for name in [
        "workbench_post_snapshot_invoke_ms.png",
        "workbench_post_snapshot_invoke_ms_log.png",
        "workbench_post_snapshot_invoke_delta_ms.png",
        "workbench_post_snapshot_invoke_reduction_pct.png",
        "workbench_offline_prewarm_cost_ms.png",
        "workbench_prewarm_unit_counts.png",
        "workbench_prewarm_success_stats.png",
        "workbench_function_execution_ms.png",
        "workbench_function_execution_ms_log.png",
        "workbench_function_execution_delta_ms.png",
        "workbench_function_execution_reduction_pct.png",
    ]:
        print(f"  {prefix.parent / name}")


def median_numeric(rows: list[dict[str, Any]], key: str) -> float:
    values = [to_float(row.get(key)) for row in rows]
    values = [value for value in values if value is not None]
    return float(statistics.median(values)) if values else 0.0


def median_optional_numeric(rows: list[dict[str, Any]], key: str) -> float | None:
    values = [to_float(row.get(key)) for row in rows]
    values = [value for value in values if value is not None]
    return float(statistics.median(values)) if values else None


def merge_unit_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    merged: dict[str, int] = {}
    for row in rows:
        counts = row.get("prewarm_units_by_type") or {}
        if isinstance(counts, str):
            try:
                counts = json.loads(counts)
            except Exception:
                counts = {}
        for key, value in counts.items():
            merged[key] = merged.get(key, 0) + to_int(value)
    return merged


def to_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except Exception:
        return None


def to_int(value: Any) -> int:
    try:
        return int(float(value))
    except Exception:
        return 0


def rounded(value: float) -> float:
    return round(float(value), 3)


def scaled(value: float, log_scale: bool) -> float:
    if log_scale:
        import math

        return math.log10(value + 1.0)
    return value


def compact(label: str, max_len: int) -> str:
    return label if len(label) <= max_len else "..." + label[-(max_len - 3) :]


def short_mode(mode: str) -> str:
    return {
        "baseline_ready": "baseline",
        "static_data_prewarm": "static-data",
        "static_module_prewarm": "static-module",
        "static_full_prewarm": "static-full",
    }.get(mode, mode)


if __name__ == "__main__":
    raise SystemExit(main())
