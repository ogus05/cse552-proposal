from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class ApiResponse:
    status_code: int
    body: str

    def json(self) -> Any:
        return json.loads(self.body) if self.body else None


class FirecrackerApiClient:
    def __init__(self, socket_path: Path) -> None:
        self.socket_path = Path(socket_path)

    def put(self, path: str, payload: dict[str, Any]) -> ApiResponse:
        return self._request("PUT", path, payload)

    def patch(self, path: str, payload: dict[str, Any]) -> ApiResponse:
        return self._request("PATCH", path, payload)

    def get(self, path: str) -> ApiResponse:
        return self._request("GET", path, None)

    def _request(self, method: str, path: str, payload: dict[str, Any] | None) -> ApiResponse:
        url = f"http://localhost{path}"
        cmd = [
            "curl",
            "--silent",
            "--show-error",
            "--unix-socket",
            str(self.socket_path),
            "-X",
            method,
            "-H",
            "Content-Type: application/json",
            "-w",
            "\n%{http_code}",
            url,
        ]
        if payload is not None:
            cmd.extend(["--data", json.dumps(payload)])
        proc = subprocess.run(cmd, text=True, capture_output=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"Firecracker API {method} {path} failed: {proc.stderr.strip()}")
        body, _, status = proc.stdout.rpartition("\n")
        code = int(status) if status.isdigit() else 0
        if code >= 400 or code == 0:
            raise RuntimeError(f"Firecracker API {method} {path} returned {code}: {body.strip()}")
        return ApiResponse(code, body.strip())


def snapshot_load_payload(
    snapshot_path: Path,
    mem_file_path: Path,
    resume_vm: bool = False,
    network_overrides: list[dict[str, str]] | None = None,
    mem_backend_type: str = "File",
    uffd_socket_path: Path | None = None,
) -> dict[str, Any]:
    if mem_backend_type == "File":
        mem_backend = {"backend_type": "File", "backend_path": str(Path(mem_file_path))}
    elif mem_backend_type == "Uffd":
        if uffd_socket_path is None:
            raise ValueError("uffd_socket_path is required when mem_backend_type='Uffd'")
        mem_backend = {"backend_type": "Uffd", "backend_path": str(Path(uffd_socket_path))}
    else:
        raise ValueError(f"unsupported Firecracker memory backend: {mem_backend_type}")
    payload: dict[str, Any] = {
        "snapshot_path": str(Path(snapshot_path)),
        "mem_backend": mem_backend,
        "resume_vm": resume_vm,
    }
    if network_overrides:
        payload["network_overrides"] = network_overrides
    return payload
