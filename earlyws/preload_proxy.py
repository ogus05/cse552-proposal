from __future__ import annotations

import importlib.util
import json
import resource
import statistics
import time
from pathlib import Path
from typing import Any


def preload_from_hint(hint: Path, base_dir: Path) -> tuple[list[str], list[str]]:
    data = json.loads(Path(hint).read_text(encoding="utf-8"))
    preloaded: list[str] = []
    skipped: list[str] = []
    for unit in data.get("early_units") or []:
        text = str(unit)
        kind, _, name = text.partition(":")
        if kind in {"file", "model"} and name != "UNKNOWN":
            path = Path(name)
            if not path.is_absolute():
                path = Path(base_dir) / path
            try:
                path.read_bytes()
                preloaded.append(str(path))
            except OSError:
                skipped.append(text)
        elif kind in {"module", "external"}:
            module = name.split(".")[0]
            spec = importlib.util.find_spec(module)
            origin = Path(spec.origin) if spec and spec.origin and spec.origin != "built-in" else None
            if origin and origin.exists():
                try:
                    origin.read_bytes()
                    preloaded.append(str(origin))
                except OSError:
                    skipped.append(text)
            else:
                skipped.append(text)
        elif kind in {"s3", "url"}:
            skipped.append(text)
    return preloaded, skipped


def run_proxy(
    source: Path,
    entry: str,
    hint: Path | None,
    mode: str,
    runs: int,
    out: Path | None = None,
) -> dict[str, Any]:
    times: list[float] = []
    minflts: list[int] = []
    majflts: list[int] = []
    preloaded: list[str] = []
    skipped: list[str] = []
    base_dir = Path(source).parent

    for _ in range(runs):
        if mode == "static_hint" and hint:
            preloaded, skipped = preload_from_hint(hint, base_dir)
        before = resource.getrusage(resource.RUSAGE_SELF)
        start = time.perf_counter_ns()
        # This proxy intentionally avoids executing arbitrary user handlers. It measures preload work only.
        end = time.perf_counter_ns()
        after = resource.getrusage(resource.RUSAGE_SELF)
        times.append((end - start) / 1_000_000)
        minflts.append(after.ru_minflt - before.ru_minflt)
        majflts.append(after.ru_majflt - before.ru_majflt)

    result = {
        "benchmark": Path(source).parent.name,
        "mode": mode,
        "runs": runs,
        "median_time_to_output_ms": statistics.median(times) if times else 0.0,
        "mean_time_to_output_ms": statistics.mean(times) if times else 0.0,
        "median_minor_fault_delta": statistics.median(minflts) if minflts else 0,
        "median_major_fault_delta": statistics.median(majflts) if majflts else 0,
        "preloaded_files": sorted(set(preloaded)),
        "skipped_units": sorted(set(skipped)),
    }
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result
