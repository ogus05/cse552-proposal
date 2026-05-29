from __future__ import annotations

import os
from pathlib import Path

import pytest

from firecracker_eval.guest import earlyws_page_cache
from firecracker_eval.guest.earlyws_prewarm import prewarm
from firecracker_eval.src.api_client import snapshot_load_payload
from firecracker_eval.src.orchestrator import _uffd_page_preload_stats, _uses_uffd_backend
from firecracker_eval.src.page_preload import preload_mem_file_pages, snapshot_offsets


def test_guest_prewarm_records_process_resident_pages(tmp_path: Path) -> None:
    earlyws_page_cache.clear_page_cache()
    data_path = tmp_path / "model.bin"
    data_path.write_bytes(b"a" * 9000)

    result = prewarm({"models": [str(data_path)]})
    manifest = earlyws_page_cache.page_manifest()

    assert result["ok"] is True
    assert manifest["totals"]["records"] == 1
    assert manifest["totals"]["bytes"] == 9000
    assert manifest["totals"]["pages"] >= 3
    assert manifest["records"][0]["unit"] == f"models:{data_path}"


def test_guest_prewarm_records_module_code_pages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    earlyws_page_cache.clear_page_cache()
    module_path = tmp_path / "sample_mod.py"
    module_path.write_text("VALUE = 'x' * 9000\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))

    result = prewarm({"modules": ["sample_mod"]})
    manifest = earlyws_page_cache.page_manifest()

    assert result["ok"] is True
    assert result["module_files_read"][0]["module"] == "sample_mod"
    assert manifest["totals"]["records"] == 1
    assert manifest["records"][0]["unit"] == "module_code:sample_mod"
    assert manifest["records"][0]["source"].endswith("sample_mod.py")


def test_guest_prewarm_records_import_closure_module_code_pages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    earlyws_page_cache.clear_page_cache()
    (tmp_path / "dep_mod.py").write_text("VALUE = 'd' * 9000\n", encoding="utf-8")
    (tmp_path / "root_mod.py").write_text("import dep_mod\nVALUE = dep_mod.VALUE\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))

    result = prewarm({"modules": ["root_mod"], "module_code_policy": "import_closure"})
    manifest = earlyws_page_cache.page_manifest()
    units = {record["unit"] for record in manifest["records"]}

    assert result["ok"] is True
    assert "module_code:root_mod" in units
    assert "module_code:dep_mod" in units


def test_guest_prewarm_can_limit_module_code_to_explicit_modules(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    earlyws_page_cache.clear_page_cache()
    (tmp_path / "explicit_dep.py").write_text("VALUE = 'd' * 9000\n", encoding="utf-8")
    (tmp_path / "explicit_root.py").write_text("import explicit_dep\nVALUE = explicit_dep.VALUE\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))

    result = prewarm({"modules": ["explicit_root"], "module_code_policy": "explicit"})
    manifest = earlyws_page_cache.page_manifest()
    units = {record["unit"] for record in manifest["records"]}

    assert result["ok"] is True
    assert "module_code:explicit_root" in units
    assert "module_code:explicit_dep" not in units


def test_snapshot_offsets_dedup_and_align() -> None:
    manifest = {
        "page_size": 4096,
        "records": [
            {
                "pages": [
                    {"snapshot_offset": 4100},
                    {"snapshot_offset": 8192},
                    {"snapshot_offset": 8193},
                    {"snapshot_offset": None},
                ]
            }
        ],
    }

    assert snapshot_offsets(manifest) == [4096, 8192]


def test_preload_mem_file_pages_reads_requested_offsets(tmp_path: Path) -> None:
    mem_file = tmp_path / "mem_file"
    mem_file.write_bytes(os.urandom(4096 * 4))
    manifest = {
        "page_size": 4096,
        "records": [
            {
                "pages": [
                    {"snapshot_offset": 0},
                    {"snapshot_offset": 4096},
                    {"snapshot_offset": 4096 * 99},
                ]
            }
        ],
    }

    result = preload_mem_file_pages(mem_file, manifest)

    assert result["enabled"] is True
    assert result["requested_pages"] == 3
    assert result["pages_read"] == 2
    assert result["bytes_read"] == 8192
    assert result["out_of_range_pages"] == 1


def test_snapshot_load_payload_supports_uffd_backend() -> None:
    payload = snapshot_load_payload(
        Path("snapshot"),
        Path("mem_file"),
        mem_backend_type="Uffd",
        uffd_socket_path=Path("/tmp/earlyws-uffd.sock"),
    )

    assert payload["mem_backend"] == {"backend_type": "Uffd", "backend_path": "/tmp/earlyws-uffd.sock"}


def test_snapshot_load_payload_rejects_uffd_without_socket() -> None:
    with pytest.raises(ValueError):
        snapshot_load_payload(Path("snapshot"), Path("mem_file"), mem_backend_type="Uffd")


def test_uses_uffd_backend_for_configured_mode() -> None:
    config = {"page_preload": {"uffd_modes": ["static_uffd_page_prewarm"]}}

    assert _uses_uffd_backend(config, "static_uffd_page_prewarm") is True
    assert _uses_uffd_backend(config, "static_page_prewarm") is False
    assert _uses_uffd_backend({"page_preload": {}}, "custom_uffd_page_prewarm") is True


def test_uffd_page_preload_stats_flattens_handler_stats(tmp_path: Path) -> None:
    stats_path = tmp_path / "uffd.stats.json"
    stats_path.write_text(
        """
        {
          "predicted_pages": 3,
          "preloaded_pages": 2,
          "preloaded_bytes": 8192,
          "on_demand_faults": 5,
          "on_demand_pages": 5,
          "elapsed_ms": 1.25,
          "error": ""
        }
        """,
        encoding="utf-8",
    )

    stats = _uffd_page_preload_stats(stats_path)

    assert stats["backend"] == "Uffd"
    assert stats["requested_pages"] == 3
    assert stats["pages_read"] == 2
    assert stats["bytes_read"] == 8192
    assert stats["on_demand_faults"] == 5
