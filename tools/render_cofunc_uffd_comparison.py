from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont


BASELINE = "baseline_uffd_page_prewarm"
STATIC = "static_uffd_page_prewarm"

BLUE = (37, 99, 235)
GREEN = (22, 163, 74)
RED = (220, 38, 38)
ORANGE = (234, 88, 12)
GRAY = (100, 116, 139)
LIGHT = (226, 232, 240)
DARK = (15, 23, 42)
MUTED = (71, 85, 105)
BG = (255, 255, 255)


def main() -> int:
    parser = argparse.ArgumentParser(description="Render CoFunc UFFD baseline-vs-static comparison PNGs.")
    parser.add_argument("--results-dir", type=Path, default=Path("results"))
    parser.add_argument("--out-prefix", type=Path, default=Path("results/cofunc_uffd_baseline_vs_static"))
    args = parser.parse_args()

    rows = load_rows(args.results_dir)
    ok_rows = [row for row in rows if row["both_success"]]

    args.out_prefix.parent.mkdir(parents=True, exist_ok=True)
    write_csv(rows, args.out_prefix.with_suffix(".csv"))
    write_markdown(rows, args.out_prefix.with_suffix(".md"))

    render_grouped_horizontal(
        ok_rows,
        "baseline_invoke_ms",
        "static_invoke_ms",
        "Post-restore invoke-to-output latency",
        "ms",
        args.out_prefix.parent / f"{args.out_prefix.name}_invoke_latency_ms.png",
        log_scale=False,
    )
    render_grouped_horizontal(
        ok_rows,
        "baseline_on_demand_faults",
        "static_on_demand_faults",
        "UFFD on-demand faults",
        "faults",
        args.out_prefix.parent / f"{args.out_prefix.name}_on_demand_faults.png",
        log_scale=False,
    )
    render_reduction(
        ok_rows,
        args.out_prefix.parent / f"{args.out_prefix.name}_reduction_pct.png",
    )
    render_static_pages(
        ok_rows,
        args.out_prefix.parent / f"{args.out_prefix.name}_static_preloaded_pages.png",
    )
    render_status(
        rows,
        args.out_prefix.parent / f"{args.out_prefix.name}_status.png",
    )

    print(args.out_prefix.with_suffix(".csv"))
    print(args.out_prefix.with_suffix(".md"))
    for suffix in [
        "_invoke_latency_ms.png",
        "_on_demand_faults.png",
        "_reduction_pct.png",
        "_static_preloaded_pages.png",
        "_status.png",
    ]:
        print(args.out_prefix.parent / f"{args.out_prefix.name}{suffix}")
    return 0


def load_rows(results_dir: Path) -> list[dict[str, Any]]:
    rows = []
    for path in sorted(results_dir.glob("firecracker_cofunc*_summary.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        modes = data.get("modes") or {}
        if BASELINE not in modes or STATIC not in modes:
            continue
        baseline = modes[BASELINE].get("summary", {})
        static = modes[STATIC].get("summary", {})
        workload = workload_name(path)
        row = {
            "workload": workload,
            "baseline_success_rate": float(baseline.get("success_rate") or 0),
            "static_success_rate": float(static.get("success_rate") or 0),
            "baseline_invoke_ms": float(baseline.get("median_invoke_to_output_ms") or 0),
            "static_invoke_ms": float(static.get("median_invoke_to_output_ms") or 0),
            "baseline_resume_ms": float(baseline.get("median_resume_to_output_ms") or 0),
            "static_resume_ms": float(static.get("median_resume_to_output_ms") or 0),
            "baseline_on_demand_faults": float(baseline.get("median_uffd_on_demand_faults") or 0),
            "static_on_demand_faults": float(static.get("median_uffd_on_demand_faults") or 0),
            "static_preloaded_pages": float(static.get("median_page_preload_pages_read") or 0),
            "failure": first_failure_reason(modes),
        }
        row["both_success"] = row["baseline_success_rate"] > 0 and row["static_success_rate"] > 0
        row["invoke_delta_ms"] = row["baseline_invoke_ms"] - row["static_invoke_ms"]
        row["invoke_reduction_pct"] = pct(row["invoke_delta_ms"], row["baseline_invoke_ms"])
        row["fault_delta"] = row["baseline_on_demand_faults"] - row["static_on_demand_faults"]
        row["fault_reduction_pct"] = pct(row["fault_delta"], row["baseline_on_demand_faults"])
        rows.append(row)
    return sorted(rows, key=lambda row: (not row["both_success"], row["workload"]))


def workload_name(path: Path) -> str:
    name = path.name.removeprefix("firecracker_cofunc_").removesuffix("_summary.json")
    if name == "duplicator":
        return "fn_py_duplicator"
    return name


def first_failure_reason(modes: dict[str, Any]) -> str:
    for mode in (BASELINE, STATIC):
        for trial in modes.get(mode, {}).get("trials", []):
            response = trial.get("guest_response") or {}
            if response.get("ok", True):
                continue
            tb = str(response.get("traceback") or "")
            if "ModuleNotFoundError" in tb or "ModuleNotFound" in tb:
                line = next((item.strip() for item in tb.splitlines() if "ModuleNotFound" in item), "")
                return line or "module import failed"
            return "handler failed"
    return ""


def pct(delta: float, baseline: float) -> float:
    return delta / baseline * 100 if baseline else 0.0


def write_csv(rows: list[dict[str, Any]], path: Path) -> None:
    fields = [
        "workload",
        "both_success",
        "baseline_success_rate",
        "static_success_rate",
        "baseline_invoke_ms",
        "static_invoke_ms",
        "invoke_delta_ms",
        "invoke_reduction_pct",
        "baseline_on_demand_faults",
        "static_on_demand_faults",
        "fault_delta",
        "fault_reduction_pct",
        "static_preloaded_pages",
        "failure",
    ]
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def write_markdown(rows: list[dict[str, Any]], path: Path) -> None:
    ok = [row for row in rows if row["both_success"]]
    lines = [
        "# CoFunc UFFD Baseline vs Static Prewarm",
        "",
        "비교 대상:",
        "",
        "- `baseline_uffd_page_prewarm`: UFFD on-demand baseline, preloaded pages 0",
        "- `static_uffd_page_prewarm`: static early-unit 기반 input-independent module/code pages preload",
        "",
        "성공한 handler path만 latency/fault 비교에 사용했습니다.",
        "",
        "| workload | baseline invoke ms | static invoke ms | invoke delta ms | invoke reduction % | baseline faults | static faults | fault reduction % | static preloaded pages |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in ok:
        lines.append(
            f"| `{row['workload']}` | {row['baseline_invoke_ms']:.3f} | {row['static_invoke_ms']:.3f} | "
            f"{row['invoke_delta_ms']:.3f} | {row['invoke_reduction_pct']:.2f} | "
            f"{row['baseline_on_demand_faults']:.0f} | {row['static_on_demand_faults']:.0f} | "
            f"{row['fault_reduction_pct']:.2f} | {row['static_preloaded_pages']:.0f} |"
        )
    failed = [row for row in rows if not row["both_success"]]
    if failed:
        lines.extend(
            [
                "",
                "## Failed/Invalid Handler Paths",
                "",
                "아래 함수들은 현재 guest rootfs dependency 부족 등으로 handler가 정상 완료되지 않아 성능 비교에서 제외했습니다.",
                "",
                "| workload | baseline success | static success | reason |",
                "| --- | ---: | ---: | --- |",
            ]
        )
        for row in failed:
            lines.append(
                f"| `{row['workload']}` | {row['baseline_success_rate']:.1f} | "
                f"{row['static_success_rate']:.1f} | `{row['failure']}` |"
            )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def render_grouped_horizontal(
    rows: list[dict[str, Any]],
    baseline_key: str,
    static_key: str,
    title: str,
    unit: str,
    out: Path,
    *,
    log_scale: bool,
) -> None:
    width = 1500
    row_h = 110
    top = 120
    left = 310
    right = 210
    bottom = 90
    height = max(420, top + bottom + row_h * max(1, len(rows)))
    image = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(image)
    title_font = font(32, True)
    label_font = font(19, True)
    small = font(17)
    draw.text((40, 36), title, fill=DARK, font=title_font)
    draw.text((40, 78), "baseline UFFD on-demand vs static UFFD page prewarm", fill=MUTED, font=small)
    if not rows:
        draw.text((40, 160), "No successful CoFunc handler paths available.", fill=RED, font=label_font)
        image.save(out)
        return

    max_value = max(max(row[baseline_key], row[static_key]) for row in rows)
    if log_scale:
        max_value = math.log10(max_value + 1)
    plot_w = width - left - right
    draw_legend(draw, width - right + 30, 42)
    for idx, row in enumerate(rows):
        y0 = top + idx * row_h
        draw.text((40, y0 + 30), row["workload"], fill=DARK, font=label_font)
        draw.line((left, y0 + row_h - 12, width - right, y0 + row_h - 12), fill=LIGHT, width=1)
        for bar_idx, (key, color, label) in enumerate(((baseline_key, BLUE, "baseline"), (static_key, GREEN, "static"))):
            raw = row[key]
            scaled = math.log10(raw + 1) if log_scale else raw
            bar_w = int(plot_w * scaled / max_value) if max_value else 0
            y = y0 + 22 + bar_idx * 36
            draw.rounded_rectangle((left, y, left + bar_w, y + 24), radius=5, fill=color)
            draw.text((left + bar_w + 10, y + 1), f"{raw:.1f} {unit}", fill=DARK, font=small)
            draw.text((left - 88, y + 1), label, fill=MUTED, font=small)
    draw.text((left, height - 50), f"lower is better; {unit}", fill=MUTED, font=small)
    image.save(out)


def render_reduction(rows: list[dict[str, Any]], out: Path) -> None:
    width = 1500
    row_h = 100
    top = 120
    left = 310
    right = 210
    bottom = 90
    height = max(420, top + bottom + row_h * max(1, len(rows)))
    image = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(image)
    draw.text((40, 36), "Reduction vs baseline", fill=DARK, font=font(32, True))
    draw.text((40, 78), "positive means static prewarm reduced invoke latency or UFFD faults", fill=MUTED, font=font(17))
    if not rows:
        draw.text((40, 160), "No successful CoFunc handler paths available.", fill=RED, font=font(19, True))
        image.save(out)
        return
    max_abs = max(1.0, *(abs(row["invoke_reduction_pct"]) for row in rows), *(abs(row["fault_reduction_pct"]) for row in rows))
    plot_w = width - left - right
    zero_x = left + plot_w // 2
    draw.line((zero_x, top - 10, zero_x, height - bottom + 10), fill=LIGHT, width=2)
    legend_x = width - right + 20
    draw.rectangle((legend_x, 48, legend_x + 22, 70), fill=ORANGE)
    draw.text((legend_x + 32, 45), "invoke latency", fill=MUTED, font=font(16))
    draw.rectangle((legend_x, 78, legend_x + 22, 100), fill=GREEN)
    draw.text((legend_x + 32, 75), "on-demand faults", fill=MUTED, font=font(16))
    for idx, row in enumerate(rows):
        y0 = top + idx * row_h
        draw.text((40, y0 + 28), row["workload"], fill=DARK, font=font(19, True))
        for bar_idx, (key, color) in enumerate((("invoke_reduction_pct", ORANGE), ("fault_reduction_pct", GREEN))):
            value = row[key]
            bar_w = int((plot_w / 2 - 10) * abs(value) / max_abs)
            y = y0 + 18 + bar_idx * 34
            if value >= 0:
                rect = (zero_x, y, zero_x + bar_w, y + 24)
                text_x = zero_x + bar_w + 10
            else:
                rect = (zero_x - bar_w, y, zero_x, y + 24)
                text_x = zero_x - bar_w - 95
            draw.rounded_rectangle(rect, radius=5, fill=color)
            draw.text((text_x, y + 1), f"{value:.1f}%", fill=DARK, font=font(16))
        draw.line((left, y0 + row_h - 12, width - right, y0 + row_h - 12), fill=LIGHT, width=1)
    image.save(out)


def render_static_pages(rows: list[dict[str, Any]], out: Path) -> None:
    render_single_horizontal(
        rows,
        "static_preloaded_pages",
        "Static predicted pages preloaded",
        "pages",
        out,
        GREEN,
    )


def render_single_horizontal(rows: list[dict[str, Any]], key: str, title: str, unit: str, out: Path, color: tuple[int, int, int]) -> None:
    width = 1300
    row_h = 90
    top = 120
    left = 300
    right = 190
    bottom = 80
    height = max(380, top + bottom + row_h * max(1, len(rows)))
    image = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(image)
    draw.text((40, 36), title, fill=DARK, font=font(32, True))
    draw.text((40, 78), "static_uffd_page_prewarm only", fill=MUTED, font=font(17))
    if not rows:
        draw.text((40, 160), "No successful CoFunc handler paths available.", fill=RED, font=font(19, True))
        image.save(out)
        return
    max_value = max(row[key] for row in rows) or 1
    plot_w = width - left - right
    for idx, row in enumerate(rows):
        y0 = top + idx * row_h
        draw.text((40, y0 + 22), row["workload"], fill=DARK, font=font(19, True))
        bar_w = int(plot_w * row[key] / max_value)
        draw.rounded_rectangle((left, y0 + 22, left + bar_w, y0 + 48), radius=5, fill=color)
        draw.text((left + bar_w + 10, y0 + 22), f"{row[key]:.0f} {unit}", fill=DARK, font=font(17))
        draw.line((left, y0 + row_h - 12, width - right, y0 + row_h - 12), fill=LIGHT, width=1)
    image.save(out)


def render_status(rows: list[dict[str, Any]], out: Path) -> None:
    width = 1400
    row_h = 74
    top = 120
    left = 360
    height = max(420, top + 100 + row_h * max(1, len(rows)))
    image = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(image)
    draw.text((40, 36), "CoFunc Firecracker run status", fill=DARK, font=font(32, True))
    draw.text((40, 78), "failed rows are excluded from latency/fault comparison", fill=MUTED, font=font(17))
    for idx, row in enumerate(rows):
        y = top + idx * row_h
        ok = row["both_success"]
        color = GREEN if ok else RED
        status = "valid comparison" if ok else "excluded"
        draw.text((40, y + 18), row["workload"], fill=DARK, font=font(19, True))
        draw.rounded_rectangle((left, y + 14, left + 190, y + 44), radius=6, fill=color)
        draw.text((left + 14, y + 18), status, fill=BG, font=font(16, True))
        reason = "" if ok else row["failure"]
        draw.text((left + 220, y + 18), reason[:100], fill=MUTED, font=font(16))
        draw.line((40, y + row_h - 8, width - 60, y + row_h - 8), fill=LIGHT, width=1)
    image.save(out)


def draw_legend(draw: ImageDraw.ImageDraw, x: int, y: int) -> None:
    draw.rectangle((x, y, x + 22, y + 22), fill=BLUE)
    draw.text((x + 32, y - 2), "baseline", fill=MUTED, font=font(16))
    draw.rectangle((x, y + 32, x + 22, y + 54), fill=GREEN)
    draw.text((x + 32, y + 30), "static", fill=MUTED, font=font(16))


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    ]
    for candidate in candidates:
        path = Path(candidate)
        if path.exists():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default()


if __name__ == "__main__":
    raise SystemExit(main())
