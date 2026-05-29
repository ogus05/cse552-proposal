from __future__ import annotations

import statistics
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ProcFaults:
    minflt: int
    majflt: int


def parse_proc_stat(text: str) -> ProcFaults:
    close = text.rfind(")")
    if close < 0:
        raise ValueError("invalid proc stat: missing process name terminator")
    rest = text[close + 2 :].split()
    if len(rest) < 10:
        raise ValueError("invalid proc stat: too few fields")
    # proc stat fields after comm start at field 3. minflt is field 10, majflt field 12.
    minflt = int(rest[7])
    majflt = int(rest[9])
    return ProcFaults(minflt=minflt, majflt=majflt)


def read_proc_faults(pid: int) -> ProcFaults:
    return parse_proc_stat(Path(f"/proc/{pid}/stat").read_text(encoding="utf-8"))


def median(values: list[float | int]) -> float:
    return float(statistics.median(values)) if values else 0.0


def summarize_trials(trials: list[dict[str, object]]) -> dict[str, float]:
    successes = [trial for trial in trials if trial.get("output_ok")]
    return {
        "median_resume_to_output_ms": median([float(t.get("resume_to_output_ms", 0.0)) for t in trials]),
        "median_invoke_to_output_ms": median([float(t.get("invoke_to_output_ms", 0.0)) for t in trials]),
        "median_minflt_delta": median([int(t.get("firecracker_minflt_delta_resume_to_output", 0)) for t in trials]),
        "median_majflt_delta": median([int(t.get("firecracker_majflt_delta_resume_to_output", 0)) for t in trials]),
        "median_page_preload_ms": median([float(t.get("page_preload_ms", 0.0)) for t in trials]),
        "median_page_preload_pages_read": median([int(t.get("page_preload_pages_read", 0)) for t in trials]),
        "median_page_preload_bytes_read": median([int(t.get("page_preload_bytes_read", 0)) for t in trials]),
        "median_uffd_preloaded_pages": median([int(t.get("uffd_preloaded_pages", 0)) for t in trials]),
        "median_uffd_preloaded_bytes": median([int(t.get("uffd_preloaded_bytes", 0)) for t in trials]),
        "median_uffd_on_demand_faults": median([int(t.get("uffd_on_demand_faults", 0)) for t in trials]),
        "median_uffd_on_demand_pages": median([int(t.get("uffd_on_demand_pages", 0)) for t in trials]),
        "median_uffd_on_demand_bytes": median([int(t.get("uffd_on_demand_bytes", 0)) for t in trials]),
        "success_rate": len(successes) / len(trials) if trials else 0.0,
    }
