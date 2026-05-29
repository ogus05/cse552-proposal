from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any


def preload_mem_file_pages(
    mem_file_path: Path,
    page_manifest: dict[str, Any],
    max_pages: int | None = None,
) -> dict[str, Any]:
    """Read predicted snapshot pages from mem_file into the host page cache."""
    start = time.perf_counter_ns()
    page_size = int(page_manifest.get("page_size") or os.sysconf("SC_PAGE_SIZE"))
    offsets = snapshot_offsets(page_manifest, page_size)
    if max_pages is not None:
        offsets = offsets[:max_pages]

    path = Path(mem_file_path)
    file_size = path.stat().st_size
    pages_read = 0
    bytes_read = 0
    out_of_range = 0

    fd = os.open(path, os.O_RDONLY)
    try:
        for offset in offsets:
            if offset < 0 or offset >= file_size:
                out_of_range += 1
                continue
            data = os.pread(fd, min(page_size, file_size - offset), offset)
            pages_read += 1
            bytes_read += len(data)
    finally:
        os.close(fd)

    return {
        "enabled": True,
        "requested_pages": len(offsets),
        "pages_read": pages_read,
        "bytes_read": bytes_read,
        "out_of_range_pages": out_of_range,
        "duration_ms": (time.perf_counter_ns() - start) / 1_000_000,
    }


def snapshot_offsets(page_manifest: dict[str, Any], page_size: int | None = None) -> list[int]:
    page_size = page_size or int(page_manifest.get("page_size") or os.sysconf("SC_PAGE_SIZE"))
    offsets: set[int] = set()
    for record in page_manifest.get("records") or []:
        for page in record.get("pages") or []:
            raw = page.get("snapshot_offset")
            if raw is None:
                continue
            try:
                offset = int(raw)
            except (TypeError, ValueError):
                continue
            offsets.add(offset - (offset % page_size))
    return sorted(offsets)

