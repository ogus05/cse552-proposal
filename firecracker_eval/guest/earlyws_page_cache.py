from __future__ import annotations

import ctypes
import os
from pathlib import Path
from typing import Any


PAGE_SIZE = os.sysconf("SC_PAGE_SIZE")
_CACHED_BYTES: list[bytes] = []
_PAGE_RECORDS: list[dict[str, Any]] = []


def clear_page_cache() -> None:
    _CACHED_BYTES.clear()
    _PAGE_RECORDS.clear()


def materialize_bytes(unit: str, data: bytes, source: str = "") -> dict[str, Any]:
    """Keep bytes alive and record the pages containing the CPython bytes buffer."""
    stored = bytes(data)
    _CACHED_BYTES.append(stored)
    address = _bytes_data_address(stored)
    page_addrs = _virtual_pages(address, len(stored))
    pages = _resolve_pages(page_addrs)
    record = {
        "unit": unit,
        "source": source,
        "byte_length": len(stored),
        "buffer_address": address,
        "page_size": PAGE_SIZE,
        "page_count": len(pages),
        "pages": pages,
    }
    _PAGE_RECORDS.append(record)
    return record


def page_manifest() -> dict[str, Any]:
    page_count = sum(int(record.get("page_count", 0)) for record in _PAGE_RECORDS)
    byte_count = sum(int(record.get("byte_length", 0)) for record in _PAGE_RECORDS)
    resolved = sum(
        1
        for record in _PAGE_RECORDS
        for page in record.get("pages", [])
        if page.get("snapshot_offset") is not None
    )
    return {
        "schema_version": 1,
        "pid": os.getpid(),
        "page_size": PAGE_SIZE,
        "records": _PAGE_RECORDS,
        "totals": {
            "records": len(_PAGE_RECORDS),
            "bytes": byte_count,
            "pages": page_count,
            "pages_with_snapshot_offsets": resolved,
        },
        "notes": [
            "snapshot_offset is computed as guest_pfn * page_size when /proc/self/pagemap exposes PFNs.",
            "This records pages containing process-resident prewarm bytes; it is not a physical-page oracle.",
        ],
    }


def write_page_manifest(path: str | Path) -> None:
    import json

    Path(path).write_text(json.dumps(page_manifest(), indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _bytes_data_address(data: bytes) -> int:
    py_bytes_as_string = ctypes.pythonapi.PyBytes_AsString
    py_bytes_as_string.argtypes = [ctypes.py_object]
    py_bytes_as_string.restype = ctypes.c_void_p
    address = py_bytes_as_string(data)
    if not address:
        raise RuntimeError("PyBytes_AsString returned null")
    return int(address)


def _virtual_pages(address: int, length: int) -> list[int]:
    if length <= 0:
        length = 1
    start = address - (address % PAGE_SIZE)
    end = address + length
    end = end if end % PAGE_SIZE == 0 else end + (PAGE_SIZE - end % PAGE_SIZE)
    return list(range(start, end, PAGE_SIZE))


def _resolve_pages(page_addrs: list[int]) -> list[dict[str, Any]]:
    pagemap = Path(f"/proc/{os.getpid()}/pagemap")
    if not pagemap.exists():
        return [_page_record(addr, None, "pagemap_missing") for addr in page_addrs]
    try:
        with pagemap.open("rb", buffering=0) as handle:
            return [_resolve_page(handle, addr) for addr in page_addrs]
    except PermissionError:
        return [_page_record(addr, None, "pagemap_permission_denied") for addr in page_addrs]
    except OSError as exc:
        return [_page_record(addr, None, f"pagemap_error:{exc.errno}") for addr in page_addrs]


def _resolve_page(handle: Any, virtual_page: int) -> dict[str, Any]:
    index = (virtual_page // PAGE_SIZE) * 8
    handle.seek(index)
    raw = handle.read(8)
    if len(raw) != 8:
        return _page_record(virtual_page, None, "pagemap_short_read")
    entry = int.from_bytes(raw, "little")
    present = bool(entry & (1 << 63))
    pfn = entry & ((1 << 55) - 1)
    if not present:
        return _page_record(virtual_page, None, "not_present")
    if pfn == 0:
        return _page_record(virtual_page, None, "pfn_unavailable")
    return _page_record(virtual_page, pfn, "ok")


def _page_record(virtual_page: int, guest_pfn: int | None, status: str) -> dict[str, Any]:
    return {
        "virtual_address": virtual_page,
        "guest_pfn": guest_pfn,
        "snapshot_offset": guest_pfn * PAGE_SIZE if guest_pfn is not None else None,
        "status": status,
    }

