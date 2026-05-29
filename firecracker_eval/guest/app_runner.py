from __future__ import annotations

import importlib
import os
import time
import traceback
from typing import Any


def invoke(event: dict[str, Any], handler_name: str | None = None) -> dict[str, Any]:
    handler_name = handler_name or os.environ.get("EARLYWS_HANDLER", "app.handler")
    module_name, _, func_name = handler_name.rpartition(".")
    if not module_name or not func_name:
        return {"ok": False, "error": f"invalid handler: {handler_name}"}
    try:
        module = importlib.import_module(module_name)
        if not hasattr(module, "time"):
            setattr(module, "time", time)
        if not hasattr(module, "t_network"):
            setattr(module, "t_network", 0)
        handler = getattr(module, func_name)
        start = time.perf_counter_ns()
        result = handler(event)
        duration = (time.perf_counter_ns() - start) / 1_000_000
        return {"ok": True, "result": result, "handler_duration_ms": duration}
    except Exception:
        return {"ok": False, "traceback": traceback.format_exc()}
