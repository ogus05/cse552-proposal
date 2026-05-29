from __future__ import annotations

import importlib
import importlib.util
import sys
import time
from pathlib import Path
from typing import Any

try:
    from earlyws_page_cache import materialize_bytes
except ImportError:  # pragma: no cover - used when imported as a package in tests.
    from .earlyws_page_cache import materialize_bytes


def prewarm(manifest: dict[str, Any]) -> dict[str, Any]:
    start = time.perf_counter_ns()
    imported: list[str] = []
    files_read: list[dict[str, Any]] = []
    module_files_read: list[dict[str, Any]] = []
    module_files_skipped: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []
    before_modules = set(sys.modules)
    requested_modules: set[str] = set()

    for module in manifest.get("modules") or []:
        try:
            module_name = str(module)
            requested_modules.add(module_name)
            importlib.import_module(module_name)
            imported.append(module_name)
        except Exception as exc:
            module_files_skipped.append({"module": str(module), "reason": "import_error", "error": repr(exc)})

    module_names = _module_names_to_record(manifest, requested_modules, before_modules)
    max_module_files = _max_module_files(manifest)
    seen_paths: set[Path] = set()
    for module_name in module_names:
        if max_module_files is not None and len(module_files_read) >= max_module_files:
            module_files_skipped.append({"module": module_name, "reason": "max_module_code_files"})
            continue
        module = sys.modules.get(module_name)
        module_file = _module_file(module, module_name) if module is not None else None
        if module_file is None:
            module_files_skipped.append({"module": module_name, "reason": "no_file"})
            continue
        resolved = module_file.resolve()
        if resolved in seen_paths:
            module_files_skipped.append({"module": module_name, "reason": "duplicate_file"})
            continue
        try:
            total = _read_file(resolved, f"module_code:{module_name}")
            seen_paths.add(resolved)
            module_files_read.append({"module": module_name, "path": str(resolved), "bytes": total})
        except Exception as exc:
            errors.append({"unit": f"module_code:{module_name}", "error": repr(exc)})

    for key in ("files", "models"):
        for raw in manifest.get(key) or []:
            path = Path(str(raw))
            try:
                total = _read_file(path, f"{key}:{path}")
                files_read.append({"path": str(path), "bytes": total})
            except Exception as exc:
                errors.append({"unit": f"{key}:{path}", "error": repr(exc)})

    return {
        "ok": not errors,
        "imported": imported,
        "module_files_read": module_files_read,
        "module_files_skipped": module_files_skipped,
        "files_read": files_read,
        "errors": errors,
        "duration_ms": (time.perf_counter_ns() - start) / 1_000_000,
    }


def _module_names_to_record(manifest: dict[str, Any], requested_modules: set[str], before_modules: set[str]) -> list[str]:
    policy = str(manifest.get("module_code_policy") or "import_closure")
    names = set(requested_modules)
    if policy == "import_closure":
        names.update(set(sys.modules) - before_modules)
    elif policy != "explicit":
        names.update(set(sys.modules) - before_modules)
    return sorted(names)


def _max_module_files(manifest: dict[str, Any]) -> int | None:
    raw = manifest.get("max_module_code_files", 512)
    if raw is None:
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 512
    return value if value > 0 else None


def _module_file(module: Any, module_name: str) -> Path | None:
    raw = getattr(module, "__file__", None)
    if not raw:
        try:
            spec = importlib.util.find_spec(module_name)
        except (ImportError, AttributeError, ValueError):
            spec = None
        raw = getattr(spec, "origin", None) if spec else None
    if not raw or raw in {"built-in", "frozen"}:
        return None
    path = Path(str(raw))
    return path if path.exists() and path.is_file() else None

def _read_file(path: Path, unit: str) -> int:
    data = path.read_bytes()
    materialize_bytes(unit, data, source=str(path))
    return len(data)
