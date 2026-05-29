from __future__ import annotations

import argparse
import csv
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont


BACKGROUND = (255, 255, 255)
TEXT = (15, 23, 42)
MUTED = (71, 85, 105)
LIGHT = (226, 232, 240)
CARD = (248, 250, 252)

BLUE = (37, 99, 235)
GREEN = (22, 163, 74)
ORANGE = (234, 88, 12)
PURPLE = (124, 58, 237)
CYAN = (8, 145, 178)
AMBER = (202, 138, 4)
RED = (220, 38, 38)
SLATE = (100, 116, 139)

FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
FONT_REGULAR = FONT_DIR / "DejaVuSans.ttf"
FONT_BOLD = FONT_DIR / "DejaVuSans-Bold.ttf"


Metric = str | Callable[[dict[str, Any]], int]


def main() -> int:
    parser = argparse.ArgumentParser(description="Render Serverless FaaS Workbench summary graphs as PNG files.")
    parser.add_argument("--csv", type=Path, default=Path("results/workbench_unique_summary.csv"))
    parser.add_argument("--out-dir", type=Path, default=Path("results"))
    args = parser.parse_args()

    rows = load_rows(args.csv)
    augment_unit_counts(rows)
    ok_rows = [row for row in rows if row.get("status") == "ok"]
    args.out_dir.mkdir(parents=True, exist_ok=True)

    outputs = [
        render_overview(ok_rows, args.out_dir / "workbench_overview.png"),
        render_bar_chart(
            ok_rows,
            "early_units_count",
            "Early Working-Set Units by Workload",
            "One representative per duplicate workload; larger bars mean more pre-output units.",
            args.out_dir / "workbench_early_units.png",
            BLUE,
        ),
        render_bar_chart(
            ok_rows,
            "unknown_count",
            "Unknowns Reported by Workload",
            "Unsupported or unresolved behavior reported conservatively by the analyzer.",
            args.out_dir / "workbench_unknowns.png",
            ORANGE,
        ),
        render_grouped_chart(
            ok_rows,
            args.out_dir / "workbench_resources_unknowns.png",
        ),
        render_stacked_chart(
            ok_rows,
            args.out_dir / "workbench_unit_kinds_stacked.png",
        ),
    ]

    for output in outputs:
        print(output)
    return 0


def load_rows(path: Path) -> list[dict[str, Any]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def augment_unit_counts(rows: list[dict[str, Any]]) -> None:
    for row in rows:
        counts = {
            "func": 0,
            "module": 0,
            "external": 0,
            "file": 0,
            "model": 0,
            "s3": 0,
            "url": 0,
            "unknown": 0,
        }
        result_path = Path(str(row.get("result_json", "")))
        if result_path.exists():
            data = json.loads(result_path.read_text(encoding="utf-8"))
            for unit in data.get("early_units", []):
                kind = str(unit).partition(":")[0]
                if kind in counts:
                    counts[kind] += 1
        row["_unit_counts"] = counts


def render_overview(rows: list[dict[str, Any]], path: Path) -> Path:
    width, height = 1600, 1180
    image = Image.new("RGB", (width, height), BACKGROUND)
    draw = ImageDraw.Draw(image)

    draw.text((48, 34), "Serverless FaaS Workbench Static Analysis", fill=TEXT, font=font(34, bold=True))
    draw.text(
        (48, 82),
        "Unique workload representatives from serverless-faas-workbench.",
        fill=MUTED,
        font=font(18),
    )

    cards = [
        ("Unique workloads", len(rows)),
        ("Analyzed OK", sum(1 for row in rows if row.get("status") == "ok")),
        ("Total early units", sum(metric_value(row, "early_units_count") for row in rows)),
        ("Total resources", sum(metric_value(row, "resources_count") for row in rows)),
        ("Total unknowns", sum(metric_value(row, "unknown_count") for row in rows)),
    ]
    card_w, card_h = 285, 110
    for idx, (label, value) in enumerate(cards):
        x = 48 + idx * (card_w + 18)
        draw.rounded_rectangle((x, 130, x + card_w, 130 + card_h), radius=12, fill=CARD, outline=LIGHT)
        draw.text((x + 22, 150), str(value), fill=TEXT, font=font(34, bold=True))
        draw.text((x + 22, 197), label, fill=MUTED, font=font(16))

    top_early = sorted(rows, key=lambda row: (metric_value(row, "early_units_count"), row["workload"]), reverse=True)[:9]
    top_unknowns = sorted(rows, key=lambda row: (metric_value(row, "unknown_count"), row["workload"]), reverse=True)[:9]
    draw_mini_bars(
        draw,
        top_early,
        "early_units_count",
        "Top Early Unit Counts",
        (48, 285, 770, 715),
        BLUE,
    )
    draw_mini_bars(
        draw,
        top_unknowns,
        "unknown_count",
        "Top Unknown Counts",
        (830, 285, 1552, 715),
        ORANGE,
    )
    draw_kind_totals(draw, rows, (48, 770, 1552, 1115))

    image.save(path)
    return path


def render_bar_chart(
    rows: list[dict[str, Any]],
    metric: Metric,
    title: str,
    subtitle: str,
    path: Path,
    color: tuple[int, int, int],
) -> Path:
    rows = sorted(rows, key=lambda row: (metric_value(row, metric), row["workload"]), reverse=True)
    width = 1700
    left = 660
    right = 145
    top = 132
    row_h = 38
    height = top + len(rows) * row_h + 70
    bar_w = width - left - right
    max_value = max([metric_value(row, metric) for row in rows] or [1])

    image = Image.new("RGB", (width, height), BACKGROUND)
    draw = ImageDraw.Draw(image)
    draw_chart_header(draw, title, subtitle)
    draw_axis(draw, left, top - 22, bar_w, max_value)

    for idx, row in enumerate(rows):
        y = top + idx * row_h
        value = metric_value(row, metric)
        width_px = int(bar_w * value / max_value) if max_value else 0
        draw.text((34, y + 2), compact_label(str(row["workload"]), 63), fill=TEXT, font=font(16))
        draw.rounded_rectangle((left, y, left + bar_w, y + 22), radius=5, fill=(241, 245, 249))
        if width_px:
            draw.rounded_rectangle((left, y, left + width_px, y + 22), radius=5, fill=color)
        draw.text((left + width_px + 10, y - 1), str(value), fill=TEXT, font=font(17, bold=True))

    image.save(path)
    return path


def render_grouped_chart(rows: list[dict[str, Any]], path: Path) -> Path:
    rows = sorted(
        rows,
        key=lambda row: (
            metric_value(row, "unknown_count"),
            metric_value(row, "resources_count"),
            row["workload"],
        ),
        reverse=True,
    )
    width = 1700
    left = 660
    right = 145
    top = 155
    row_h = 48
    height = top + len(rows) * row_h + 78
    bar_w = width - left - right
    max_value = max(
        [metric_value(row, "resources_count") for row in rows]
        + [metric_value(row, "unknown_count") for row in rows]
        + [1]
    )

    image = Image.new("RGB", (width, height), BACKGROUND)
    draw = ImageDraw.Draw(image)
    draw_chart_header(
        draw,
        "Resources and Unknowns by Workload",
        "Grouped bars make sparse resource hints and conservative unknowns visible together.",
    )
    draw_legend(draw, left, 98, [("resources", GREEN), ("unknowns", ORANGE)])
    draw_axis(draw, left, top - 22, bar_w, max_value)

    for idx, row in enumerate(rows):
        y = top + idx * row_h
        draw.text((34, y + 8), compact_label(str(row["workload"]), 63), fill=TEXT, font=font(16))
        draw_group_bar(draw, left, y + 1, bar_w, metric_value(row, "resources_count"), max_value, GREEN)
        draw_group_bar(draw, left, y + 22, bar_w, metric_value(row, "unknown_count"), max_value, ORANGE)

    image.save(path)
    return path


def render_stacked_chart(rows: list[dict[str, Any]], path: Path) -> Path:
    rows = sorted(rows, key=lambda row: (metric_value(row, "early_units_count"), row["workload"]), reverse=True)
    width = 1800
    left = 660
    right = 165
    top = 160
    row_h = 39
    height = top + len(rows) * row_h + 86
    bar_w = width - left - right
    keys = [
        ("func", BLUE),
        ("module", PURPLE),
        ("external", CYAN),
        ("file", GREEN),
        ("model", AMBER),
        ("s3", ORANGE),
        ("url", RED),
        ("unknown", SLATE),
    ]
    max_total = max([sum(unit_count(row, key) for key, _color in keys) for row in rows] or [1])

    image = Image.new("RGB", (width, height), BACKGROUND)
    draw = ImageDraw.Draw(image)
    draw_chart_header(
        draw,
        "Early Unit Kind Composition",
        "Stacked counts are computed from each per-workload analysis JSON.",
    )
    draw_legend(draw, left, 98, keys)
    draw_axis(draw, left, top - 22, bar_w, max_total)

    for idx, row in enumerate(rows):
        y = top + idx * row_h
        draw.text((34, y + 3), compact_label(str(row["workload"]), 63), fill=TEXT, font=font(16))
        x = left
        total = 0
        for key, color in keys:
            value = unit_count(row, key)
            total += value
            width_px = int(bar_w * value / max_total) if max_total else 0
            if width_px > 0:
                draw.rectangle((x, y, x + width_px, y + 23), fill=color)
            x += width_px
        draw.text((left + bar_w + 12, y - 1), str(total), fill=TEXT, font=font(17, bold=True))

    image.save(path)
    return path


def draw_mini_bars(
    draw: ImageDraw.ImageDraw,
    rows: list[dict[str, Any]],
    metric: Metric,
    title: str,
    box: tuple[int, int, int, int],
    color: tuple[int, int, int],
) -> None:
    x1, y1, x2, y2 = box
    draw.rounded_rectangle(box, radius=14, fill=CARD, outline=LIGHT)
    draw.text((x1 + 24, y1 + 20), title, fill=TEXT, font=font(23, bold=True))
    max_value = max([metric_value(row, metric) for row in rows] or [1])
    label_w = 405
    bar_w = x2 - x1 - label_w - 88
    start_y = y1 + 70
    row_h = 36
    for idx, row in enumerate(rows):
        y = start_y + idx * row_h
        value = metric_value(row, metric)
        width_px = int(bar_w * value / max_value) if max_value else 0
        draw.text((x1 + 24, y), compact_label(str(row["workload"]), 42), fill=TEXT, font=font(14))
        bx = x1 + label_w
        draw.rounded_rectangle((bx, y, bx + bar_w, y + 18), radius=4, fill=(241, 245, 249))
        if width_px:
            draw.rounded_rectangle((bx, y, bx + width_px, y + 18), radius=4, fill=color)
        draw.text((bx + width_px + 8, y - 2), str(value), fill=TEXT, font=font(14, bold=True))


def draw_kind_totals(draw: ImageDraw.ImageDraw, rows: list[dict[str, Any]], box: tuple[int, int, int, int]) -> None:
    x1, y1, x2, y2 = box
    draw.rounded_rectangle(box, radius=14, fill=CARD, outline=LIGHT)
    draw.text((x1 + 24, y1 + 22), "Total Early Units by Kind", fill=TEXT, font=font(24, bold=True))
    keys = [
        ("func", BLUE),
        ("module", PURPLE),
        ("external", CYAN),
        ("file", GREEN),
        ("model", AMBER),
        ("s3", ORANGE),
        ("url", RED),
        ("unknown", SLATE),
    ]
    totals = [(key, sum(unit_count(row, key) for row in rows), color) for key, color in keys]
    totals = [item for item in totals if item[1] > 0]
    max_value = max([value for _key, value, _color in totals] or [1])
    label_w = 170
    bar_w = x2 - x1 - label_w - 105
    start_y = y1 + 77
    row_h = 31
    for idx, (key, value, color) in enumerate(totals):
        y = start_y + idx * row_h
        width_px = int(bar_w * value / max_value) if max_value else 0
        draw.text((x1 + 28, y - 1), key, fill=TEXT, font=font(16, bold=True))
        bx = x1 + label_w
        draw.rounded_rectangle((bx, y, bx + bar_w, y + 18), radius=4, fill=(241, 245, 249))
        draw.rounded_rectangle((bx, y, bx + width_px, y + 18), radius=4, fill=color)
        draw.text((bx + width_px + 8, y - 2), str(value), fill=TEXT, font=font(15, bold=True))


def draw_chart_header(draw: ImageDraw.ImageDraw, title: str, subtitle: str) -> None:
    draw.text((34, 30), title, fill=TEXT, font=font(30, bold=True))
    draw.text((36, 74), subtitle, fill=MUTED, font=font(17))


def draw_axis(draw: ImageDraw.ImageDraw, left: int, y: int, width: int, max_value: int) -> None:
    draw.line((left, y + 10, left + width, y + 10), fill=LIGHT, width=1)
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        x = left + int(width * frac)
        value = int(round(max_value * frac))
        draw.line((x, y + 4, x, y + 16), fill=LIGHT, width=1)
        draw.text((x - 10, y - 19), str(value), fill=MUTED, font=font(12))


def draw_legend(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    items: list[tuple[str, tuple[int, int, int]]],
) -> None:
    cur_x = x
    for label, color in items:
        draw.rectangle((cur_x, y, cur_x + 15, y + 15), fill=color)
        draw.text((cur_x + 22, y - 2), label, fill=MUTED, font=font(14))
        cur_x += text_width(label, font(14)) + 58


def draw_group_bar(
    draw: ImageDraw.ImageDraw,
    left: int,
    y: int,
    bar_w: int,
    value: int,
    max_value: int,
    color: tuple[int, int, int],
) -> None:
    width_px = int(bar_w * value / max_value) if max_value else 0
    draw.rounded_rectangle((left, y, left + bar_w, y + 15), radius=4, fill=(241, 245, 249))
    if width_px:
        draw.rounded_rectangle((left, y, left + width_px, y + 15), radius=4, fill=color)
    draw.text((left + width_px + 8, y - 4), str(value), fill=TEXT, font=font(13, bold=True))


def metric_value(row: dict[str, Any], metric: Metric) -> int:
    if callable(metric):
        return metric(row)
    return as_int(row.get(metric, 0))


def unit_count(row: dict[str, Any], kind: str) -> int:
    counts = row.get("_unit_counts")
    if isinstance(counts, dict):
        return int(counts.get(kind, 0))
    return 0


def as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def compact_label(label: str, max_len: int) -> str:
    if len(label) <= max_len:
        return label
    return "..." + label[-(max_len - 3) :]


def text_width(text: str, image_font: ImageFont.ImageFont) -> int:
    left, _top, right, _bottom = image_font.getbbox(text)
    return right - left


def font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    path = FONT_BOLD if bold else FONT_REGULAR
    if path.exists():
        return ImageFont.truetype(str(path), size=size)
    return ImageFont.load_default()


if __name__ == "__main__":
    raise SystemExit(main())
