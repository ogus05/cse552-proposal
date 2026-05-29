from __future__ import annotations

import argparse
import json
import os
import resource
import socket
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

try:
    from app_runner import invoke
    from earlyws_page_cache import page_manifest
    from earlyws_prewarm import prewarm
except ImportError:  # pragma: no cover - used when imported as a package in tests.
    from .app_runner import invoke
    from .earlyws_page_cache import page_manifest
    from .earlyws_prewarm import prewarm


class Handler(BaseHTTPRequestHandler):
    server_version = "earlyws-guest/0.1"

    def do_GET(self) -> None:
        if self.path == "/ready":
            self._json({"ready": True, "handler": os.environ.get("EARLYWS_HANDLER", "app.handler")})
        elif self.path == "/metrics":
            usage = resource.getrusage(resource.RUSAGE_SELF)
            self._json(
                {
                    "ru_minflt": usage.ru_minflt,
                    "ru_majflt": usage.ru_majflt,
                    "ru_utime": usage.ru_utime,
                    "ru_stime": usage.ru_stime,
                }
            )
        elif self.path == "/page-manifest":
            self._json(page_manifest())
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        body = self._read_json()
        if self.path == "/prewarm":
            self._json(prewarm(body))
        elif self.path == "/invoke":
            self._json(invoke(body.get("event", {})))
        elif self.path == "/net-check":
            self._json(_net_check(body))
        else:
            self.send_error(404)

    def _read_json(self) -> dict[str, Any]:
        size = int(self.headers.get("Content-Length", "0"))
        if size <= 0:
            return {}
        return json.loads(self.rfile.read(size).decode("utf-8"))

    def _json(self, payload: dict[str, Any], status: int = 200) -> None:
        data = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.serve_forever()
    return 0


def _net_check(body: dict[str, Any]) -> dict[str, Any]:
    host = str(body.get("host", "172.16.0.1"))
    port = int(body.get("port", 9000))
    url = str(body.get("url", f"http://{host}:{port}/minio/health/ready"))
    result: dict[str, Any] = {"host": host, "port": port, "url": url}
    try:
        with socket.create_connection((host, port), timeout=3):
            result["tcp_ok"] = True
    except Exception as exc:
        result["tcp_ok"] = False
        result["tcp_error"] = repr(exc)
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            result["http_ok"] = True
            result["http_status"] = response.status
            result["http_body"] = response.read(128).decode("utf-8", errors="replace")
    except Exception as exc:
        result["http_ok"] = False
        result["http_error"] = repr(exc)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
