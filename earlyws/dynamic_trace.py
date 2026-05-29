from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import FrameType
from typing import Any


class FirstOutput(Exception):
    pass


def trace_before_output(source: Path, entry: str, input_json: Path | None = None) -> dict[str, Any]:
    source = Path(source)
    module_name, _, func_name = entry.rpartition(".")
    if not module_name:
        module_name = source.stem
    spec = importlib.util.spec_from_file_location(module_name, source)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {source}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    sys.path.insert(0, str(source.parent))
    try:
        spec.loader.exec_module(module)
    finally:
        try:
            sys.path.remove(str(source.parent))
        except ValueError:
            pass
    handler = getattr(module, func_name)
    payload = json.loads(Path(input_json).read_text(encoding="utf-8")) if input_json else {}
    units: set[str] = set()
    root = source.parent.resolve()

    def profiler(frame: FrameType, event: str, arg: object) -> None:
        del arg
        if event != "call":
            return
        filename = Path(frame.f_code.co_filename).resolve()
        if root in filename.parents or filename == source.resolve():
            mod = Path(frame.f_code.co_filename).stem
            units.add(f"func:{mod}.{frame.f_code.co_name}")

    sys.setprofile(profiler)
    try:
        try:
            handler(payload, None)
        except TypeError:
            handler(payload)
    except FirstOutput:
        pass
    finally:
        sys.setprofile(None)

    return {"entry": entry, "input": str(input_json) if input_json else None, "dynamic_units_before_output": sorted(units)}
