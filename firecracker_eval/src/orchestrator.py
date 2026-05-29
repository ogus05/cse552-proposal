from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from earlyws import __version__ as earlyws_version
from earlyws.cli import main as earlyws_main

from .fc_source import FirecrackerSource
from .manifest import manifest_summary, write_manifest
from .metrics import read_proc_faults, summarize_trials
from .page_preload import preload_mem_file_pages


@dataclass
class FirecrackerProcess:
    binary: Path
    api_socket: Path
    log_path: Path
    enable_pci: bool = False
    proc: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        self.api_socket.parent.mkdir(parents=True, exist_ok=True)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        if self.api_socket.exists():
            self.api_socket.unlink()
        cmd = [str(self.binary), "--api-sock", str(self.api_socket)]
        if self.enable_pci:
            cmd.append("--enable-pci")
        log = self.log_path.open("ab")
        self.proc = subprocess.Popen(cmd, stdout=log, stderr=log)

    def wait_for_socket(self, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.api_socket.exists():
                return
            if self.proc and self.proc.poll() is not None:
                raise RuntimeError(f"Firecracker exited early with code {self.proc.returncode}; see {self.log_path}")
            time.sleep(0.05)
        raise TimeoutError(f"Firecracker API socket did not appear: {self.api_socket}")

    def pid(self) -> int:
        if not self.proc or self.proc.pid is None:
            raise RuntimeError("Firecracker process is not running")
        return self.proc.pid

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        if self.api_socket.exists():
            self.api_socket.unlink()


@dataclass
class UffdHandlerProcess:
    binary: Path
    sock: Path
    mem_file: Path
    page_manifest: Path
    stats_path: Path
    log_path: Path
    proc: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        self.sock.parent.mkdir(parents=True, exist_ok=True)
        self.stats_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        if self.sock.exists():
            self.sock.unlink()
        cmd = [
            str(self.binary),
            "--sock",
            str(self.sock),
            "--mem-file",
            str(self.mem_file),
            "--page-manifest",
            str(self.page_manifest),
            "--stats",
            str(self.stats_path),
        ]
        log = self.log_path.open("ab")
        env = os.environ.copy()
        env.setdefault("RUST_BACKTRACE", "1")
        self.proc = subprocess.Popen(cmd, stdout=log, stderr=log, env=env)

    def wait_for_socket(self, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.sock.exists():
                return
            if self.proc and self.proc.poll() is not None:
                raise RuntimeError(f"UFFD handler exited early with code {self.proc.returncode}")
            time.sleep(0.05)
        raise TimeoutError(f"UFFD handler socket did not appear: {self.sock}")

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=3)
        if self.sock.exists():
            self.sock.unlink()


def load_config(path: Path, project_root: Path | None = None) -> dict[str, Any]:
    project_root = project_root or Path.cwd()
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return _resolve_paths(raw, project_root.resolve())


def firecracker_check(config_path: Path) -> tuple[bool, list[str], list[str]]:
    config = load_config(config_path)
    errors: list[str] = []
    warnings: list[str] = []
    fc_cfg = config["firecracker"]
    vm_cfg = config["vm"]

    kvm = Path("/dev/kvm")
    if not kvm.exists():
        errors.append("/dev/kvm is missing")
    elif not os.access(kvm, os.R_OK | os.W_OK):
        errors.append("/dev/kvm exists but is not readable/writable by this user")

    try:
        source = FirecrackerSource(
            Path(fc_cfg["source_dir"]),
            Path(fc_cfg["binary_path"]) if fc_cfg.get("binary_path") else None,
        )
        source.validate_source_tree()
        source.locate_binary()
        source.version()
    except Exception as exc:
        errors.append(str(exc))

    kernel = Path(vm_cfg["kernel_image_path"])
    rootfs = Path(vm_cfg["rootfs_path"])
    if not kernel.exists():
        errors.append(f"kernel image missing: {kernel}")
    if not rootfs.exists():
        errors.append(f"rootfs missing: {rootfs}")
    elif rootfs.suffix not in {".ext4", ".img"}:
        warnings.append(f"rootfs extension does not look like ext4: {rootfs}")

    for tool in ["curl", "jq", "ip", "python3"]:
        if shutil.which(tool) is None:
            errors.append(f"required tool missing from PATH: {tool}")
    if shutil.which("iptables") is None and shutil.which("nft") is None:
        errors.append("required firewall tool missing from PATH: iptables or nft")

    tap_name = config["network"]["tap_name"]
    tap_path = Path(f"/sys/class/net/{tap_name}")
    if config["network"].get("enabled") and not tap_path.exists():
        errors.append(
            f"TAP device missing: {tap_name}. Run sudo ./firecracker_eval/scripts/setup_tap.sh "
            f"{tap_name} {config['network']['host_ip']} {config['network']['mask_short']}"
        )
    elif tap_path.exists():
        warnings.append(f"TAP/network interface already exists: {tap_name}")

    page_cfg = config.get("page_preload") or {}
    if page_cfg.get("uffd_modes"):
        userfaultfd_dev = Path("/dev/userfaultfd")
        unprivileged = _read_sysctl("vm.unprivileged_userfaultfd")
        if not userfaultfd_dev.exists() and unprivileged != "1" and os.geteuid() != 0:
            warnings.append(
                "UFFD modes are configured, but /dev/userfaultfd is missing and "
                "vm.unprivileged_userfaultfd is not 1. static_uffd_page_prewarm will likely require sudo/root "
                "or enabling unprivileged userfaultfd."
            )
    return not errors, errors, warnings


def _read_sysctl(name: str) -> str | None:
    result = subprocess.run(
        ["sysctl", "-n", name],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def run_firecracker_eval(config_path: Path, modes: list[str] | None = None, trials: int | None = None, force_analysis: bool = False, force_manifest: bool = False) -> dict[str, Any]:
    from .api_client import FirecrackerApiClient

    config = load_config(config_path)
    modes = modes or list(config["trials"]["modes"])
    trials = trials or int(config["trials"]["count"])
    fc_cfg = config["firecracker"]
    analysis_cfg = config["analysis"]
    metrics_cfg = config["metrics"]
    app_cfg = config["app"]

    source = FirecrackerSource(
        Path(fc_cfg["source_dir"]),
        Path(fc_cfg["binary_path"]) if fc_cfg.get("binary_path") else None,
    )
    source.validate_source_tree()
    binary = source.locate_binary()
    metadata = source.metadata()
    metadata.update(
        {
            "kernel_image_path": str(config["vm"]["kernel_image_path"]),
            "rootfs_path": str(config["vm"]["rootfs_path"]),
            "earlyws_version": earlyws_version,
        }
    )

    analysis_json = Path(analysis_cfg["analysis_json"])
    manifest_json = Path(analysis_cfg["manifest_json"])
    if force_analysis or not analysis_json.exists():
        rc = earlyws_main(
            [
                "analyze",
                "--source",
                str(analysis_cfg["source"]),
                "--entry",
                str(analysis_cfg["entry"]),
                "--stubs",
                str(analysis_cfg["stubs"]),
                "--out",
                str(analysis_json),
            ]
        )
        if rc != 0:
            raise RuntimeError("earlyws analyze failed")
    manifest = write_manifest(analysis_json, app_cfg["guest_app_root"], manifest_json) if force_manifest or not manifest_json.exists() else json.loads(manifest_json.read_text(encoding="utf-8"))

    result = {
        "metadata": metadata,
        "config": config,
        "analysis": {
            "analysis_json": str(analysis_json),
            "manifest_json": str(manifest_json),
            "manifest_summary": manifest_summary(manifest),
        },
        "modes": {},
    }

    for mode in modes:
        # The full run requires a prepared kernel/rootfs and host networking. Keep the
        # implementation explicit and fail early with actionable errors when absent.
        _require_vm_assets(config)
        mode_result = _run_mode(binary, config, mode, trials, FirecrackerApiClient, manifest)
        result["modes"][mode] = mode_result

    out_json = Path(metrics_cfg["result_json"])
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    _write_markdown_summary(result, Path(metrics_cfg["result_md"]))
    return result


def _run_mode(binary: Path, config: dict[str, Any], mode: str, trials: int, api_client_cls: type, manifest: dict[str, Any]) -> dict[str, Any]:
    work = Path(config["snapshots"]["base_dir"]) / mode
    work.mkdir(parents=True, exist_ok=True)
    snapshot_path = (work / "snapshot_file").resolve()
    mem_path = (work / "mem_file").resolve()
    trial_rows: list[dict[str, Any]] = []
    snapshot_info: dict[str, Any] = {
        "snapshot_path": str(snapshot_path),
        "mem_file_path": str(mem_path),
        "snapshot_create_ms": 0.0,
        "mem_file_bytes": 0,
    }

    try:
        snapshot_info = _create_snapshot(binary, config, mode, snapshot_path, mem_path, api_client_cls, manifest)
    except Exception as exc:
        return {
            "snapshot": snapshot_info,
            "trials": [{"output_ok": False, "error": f"snapshot setup failed: {exc}"}],
            "summary": summarize_trials([]),
        }

    for trial in range(trials):
        sock = Path(config["firecracker"]["api_socket_dir"]) / f"{mode}-restore-{trial}.sock"
        log = Path("firecracker_eval/work/logs") / f"{mode}-restore-{trial}.log"
        proc = FirecrackerProcess(binary, sock, log, bool(config["firecracker"].get("enable_pci", False)))
        uffd_proc: UffdHandlerProcess | None = None
        uffd_stats_path: Path | None = None
        row_index: int | None = None
        try:
            proc.start()
            proc.wait_for_socket(10)
            client = api_client_cls(sock)

            before_load = read_proc_faults(proc.pid())
            load_start = time.monotonic_ns()
            from .api_client import snapshot_load_payload

            mem_backend_type = "File"
            uffd_socket_path = None
            if _uses_uffd_backend(config, mode):
                uffd_socket_path = Path(config["firecracker"]["api_socket_dir"]) / f"{mode}-uffd-{trial}.sock"
                uffd_stats_path = work / f"uffd-{trial}.stats.json"
                uffd_proc = UffdHandlerProcess(
                    _uffd_handler_binary(config),
                    uffd_socket_path,
                    mem_path,
                    Path(str(snapshot_info.get("page_manifest_path", ""))),
                    uffd_stats_path,
                    work / f"uffd-{trial}.log",
                )
                uffd_proc.start()
                uffd_proc.wait_for_socket(5)
                mem_backend_type = "Uffd"

            client.put(
                "/snapshot/load",
                snapshot_load_payload(
                    snapshot_path,
                    mem_path,
                    resume_vm=False,
                    network_overrides=_network_overrides(config),
                    mem_backend_type=mem_backend_type,
                    uffd_socket_path=uffd_socket_path,
                ),
            )
            before_resume = read_proc_faults(proc.pid())
            load_ms = (time.monotonic_ns() - load_start) / 1_000_000
            if mem_backend_type == "Uffd":
                page_preload = _uffd_page_preload_stats(uffd_stats_path)
            else:
                page_preload = _preload_snapshot_pages_if_enabled(config, mode, mem_path, snapshot_info)

            resume_start = time.monotonic_ns()
            client.patch("/vm", {"state": "Resumed"})
            _wait_guest_ready(config)
            before_invoke = read_proc_faults(proc.pid())
            invoke_start = time.monotonic_ns()
            response = _guest_post(config, "/invoke", {"event": config["app"].get("invoke_event", {})})
            output_done = read_proc_faults(proc.pid())
            invoke_ms = (time.monotonic_ns() - invoke_start) / 1_000_000
            resume_ms = (time.monotonic_ns() - resume_start) / 1_000_000
            trial_row = {
                "snapshot_load_ms": load_ms,
                "resume_to_output_ms": resume_ms,
                "invoke_to_output_ms": invoke_ms,
                "firecracker_minflt_delta_load": before_resume.minflt - before_load.minflt,
                "firecracker_majflt_delta_load": before_resume.majflt - before_load.majflt,
                "firecracker_minflt_delta_resume_to_output": output_done.minflt - before_resume.minflt,
                "firecracker_majflt_delta_resume_to_output": output_done.majflt - before_resume.majflt,
                "firecracker_minflt_delta_invoke_to_output": output_done.minflt - before_invoke.minflt,
                "firecracker_majflt_delta_invoke_to_output": output_done.majflt - before_invoke.majflt,
                "output_ok": bool(response.get("ok", False)),
                "guest_response": response,
            }
            _update_page_preload_fields(trial_row, page_preload)
            trial_rows.append(trial_row)
            row_index = len(trial_rows) - 1
        except Exception as exc:
            trial_rows.append({"output_ok": False, "error": str(exc)})
        finally:
            proc.stop()
            if uffd_proc:
                uffd_proc.stop()
                if row_index is not None:
                    _update_page_preload_fields(trial_rows[row_index], _uffd_page_preload_stats(uffd_stats_path))

    return {
        "snapshot": snapshot_info,
        "trials": trial_rows,
        "summary": summarize_trials(trial_rows),
    }


def _create_snapshot(binary: Path, config: dict[str, Any], mode: str, snapshot_path: Path, mem_path: Path, api_client_cls: type, manifest: dict[str, Any]) -> dict[str, Any]:
    for path in [snapshot_path, mem_path]:
        if path.exists():
            path.unlink()
    sock = Path(config["firecracker"]["api_socket_dir"]) / f"{mode}-base.sock"
    log = Path("firecracker_eval/work/logs") / f"{mode}-base.log"
    proc = FirecrackerProcess(binary, sock, log, bool(config["firecracker"].get("enable_pci", False)))
    try:
        proc.start()
        proc.wait_for_socket(10)
        client = api_client_cls(sock)
        _configure_vm(client, config)
        start_ms = time.monotonic_ns()
        client.put("/actions", {"action_type": "InstanceStart"})
        _wait_guest_ready(config)
        prewarm_ms = 0.0
        if mode in {"static_prewarm", "static_page_prewarm", "static_uffd_page_prewarm"}:
            prewarm_start = time.monotonic_ns()
            response = _guest_post(config, "/prewarm", manifest)
            prewarm_ms = (time.monotonic_ns() - prewarm_start) / 1_000_000
            if not response.get("ok", False):
                # Prewarm is best-effort, but preserve the detailed guest response in logs.
                log.write_text(log.read_text(encoding="utf-8", errors="ignore") + f"\nprewarm response: {response}\n", encoding="utf-8")
        page_manifest = _guest_page_manifest(config)
        page_manifest_path = snapshot_path.parent / "page_manifest.json"
        page_manifest_path.write_text(json.dumps(page_manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        pause_start = time.monotonic_ns()
        client.patch("/vm", {"state": "Paused"})
        pause_ms = (time.monotonic_ns() - pause_start) / 1_000_000
        snapshot_start = time.monotonic_ns()
        client.put("/snapshot/create", {"snapshot_type": "Full", "snapshot_path": str(snapshot_path), "mem_file_path": str(mem_path)})
        snapshot_ms = (time.monotonic_ns() - snapshot_start) / 1_000_000
        return {
            "snapshot_path": str(snapshot_path),
            "mem_file_path": str(mem_path),
            "snapshot_create_ms": snapshot_ms,
            "mem_file_bytes": mem_path.stat().st_size if mem_path.exists() else 0,
            "instance_start_to_ready_ms": (pause_start - start_ms) / 1_000_000,
            "prewarm_ms": prewarm_ms,
            "pause_ms": pause_ms,
            "page_manifest_path": str(page_manifest_path),
            "page_manifest_records": page_manifest.get("totals", {}).get("records", 0),
            "page_manifest_pages": page_manifest.get("totals", {}).get("pages", 0),
            "page_manifest_pages_with_snapshot_offsets": page_manifest.get("totals", {}).get("pages_with_snapshot_offsets", 0),
        }
    finally:
        proc.stop()


def _configure_vm(client: Any, config: dict[str, Any]) -> None:
    fc_cfg = config["firecracker"]
    vm_cfg = config["vm"]
    net_cfg = config["network"]
    client.put("/logger", {"log_path": str(Path("firecracker_eval/work/logs/firecracker.log").resolve()), "level": fc_cfg.get("log_level", "Info")})
    client.put("/machine-config", {"vcpu_count": vm_cfg["vcpu_count"], "mem_size_mib": vm_cfg["mem_size_mib"]})
    client.put("/boot-source", {"kernel_image_path": str(vm_cfg["kernel_image_path"]), "boot_args": vm_cfg["boot_args"]})
    client.put("/drives/rootfs", {"drive_id": "rootfs", "path_on_host": str(vm_cfg["rootfs_path"]), "is_root_device": True, "is_read_only": False})
    if net_cfg.get("enabled"):
        client.put("/network-interfaces/eth0", {"iface_id": "eth0", "guest_mac": "AA:FC:00:00:00:01", "host_dev_name": net_cfg["tap_name"]})


def _guest_base(config: dict[str, Any]) -> str:
    net = config["network"]
    return f"http://{net['guest_ip']}:{net['guest_port']}"


def _wait_guest_ready(config: dict[str, Any]) -> dict[str, Any]:
    timeout = float(config["app"].get("timeout_sec", 30))
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            return _guest_get(config, "/ready")
        except Exception as exc:
            last_error = exc
            time.sleep(0.1)
    raise TimeoutError(f"guest /ready did not respond within {timeout}s: {last_error}")


def _guest_get(config: dict[str, Any], path: str) -> dict[str, Any]:
    with urllib.request.urlopen(_guest_base(config) + path, timeout=2) as response:
        return json.loads(response.read().decode("utf-8"))


def _guest_page_manifest(config: dict[str, Any]) -> dict[str, Any]:
    try:
        return _guest_get(config, "/page-manifest")
    except Exception as exc:
        return {
            "schema_version": 1,
            "records": [],
            "totals": {"records": 0, "bytes": 0, "pages": 0, "pages_with_snapshot_offsets": 0},
            "error": str(exc),
        }


def _guest_post(config: dict[str, Any], path: str, payload: dict[str, Any]) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        _guest_base(config) + path,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=float(config["app"].get("timeout_sec", 30))) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"guest POST {path} failed with HTTP {exc.code}: {body}") from exc


def _network_overrides(config: dict[str, Any]) -> list[dict[str, str]] | None:
    if not config["network"].get("enabled"):
        return None
    return [{"iface_id": "eth0", "host_dev_name": config["network"]["tap_name"]}]


def _preload_snapshot_pages_if_enabled(
    config: dict[str, Any],
    mode: str,
    mem_path: Path,
    snapshot_info: dict[str, Any],
) -> dict[str, Any]:
    page_cfg = config.get("page_preload") or {}
    enabled_modes = set(page_cfg.get("modes") or ["static_page_prewarm"])
    if not page_cfg.get("enabled", True):
        return {"enabled": False}
    if mode not in enabled_modes and not mode.endswith("_page_prewarm"):
        return {"enabled": False}
    manifest_path = snapshot_info.get("page_manifest_path")
    if not manifest_path:
        return {"enabled": False, "error": "missing page_manifest_path"}
    path = Path(manifest_path)
    if not path.exists():
        return {"enabled": False, "error": f"missing page manifest: {path}"}
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        max_pages = page_cfg.get("max_pages")
        return preload_mem_file_pages(mem_path, manifest, int(max_pages) if max_pages else None)
    except Exception as exc:
        return {"enabled": True, "error": str(exc), "requested_pages": 0, "pages_read": 0, "bytes_read": 0, "duration_ms": 0}


def _uses_uffd_backend(config: dict[str, Any], mode: str) -> bool:
    page_cfg = config.get("page_preload") or {}
    uffd_modes = set(page_cfg.get("uffd_modes") or ["static_uffd_page_prewarm"])
    return mode in uffd_modes or mode.endswith("_uffd_page_prewarm")


def _uffd_handler_binary(config: dict[str, Any]) -> Path:
    page_cfg = config.get("page_preload") or {}
    raw = page_cfg.get("uffd_handler_binary") or "firecracker_eval/uffd_handler/target/release/earlyws-uffd-handler"
    path = Path(raw)
    if not path.exists():
        raise FileNotFoundError(
            f"UFFD handler binary missing: {path}. Run ./firecracker_eval/scripts/build_uffd_handler.sh --release"
        )
    return path


def _uffd_page_preload_stats(stats_path: Path | None) -> dict[str, Any]:
    if stats_path is None:
        return {"enabled": True, "backend": "Uffd", "error": "missing UFFD stats path"}
    if not stats_path.exists():
        return {"enabled": True, "backend": "Uffd", "error": f"missing UFFD stats: {stats_path}"}
    try:
        stats = json.loads(stats_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"enabled": True, "backend": "Uffd", "error": str(exc)}
    return {
        "enabled": True,
        "backend": "Uffd",
        "requested_pages": stats.get("predicted_pages", 0),
        "pages_read": stats.get("preloaded_pages", 0),
        "bytes_read": stats.get("preloaded_bytes", 0),
        "duration_ms": stats.get("elapsed_ms", 0),
        "error": stats.get("error", ""),
        **stats,
    }


def _update_page_preload_fields(row: dict[str, Any], page_preload: dict[str, Any]) -> None:
    row.update(
        {
            "page_preload_enabled": page_preload.get("enabled", False),
            "page_preload_requested_pages": page_preload.get("requested_pages", 0),
            "page_preload_pages_read": page_preload.get("pages_read", 0),
            "page_preload_bytes_read": page_preload.get("bytes_read", 0),
            "page_preload_ms": page_preload.get("duration_ms", 0),
            "page_preload_error": page_preload.get("error", ""),
            "page_preload_backend": page_preload.get("backend", "File"),
            "uffd_predicted_pages": page_preload.get("predicted_pages", 0),
            "uffd_preloaded_pages": page_preload.get("preloaded_pages", 0),
            "uffd_preloaded_bytes": page_preload.get("preloaded_bytes", page_preload.get("bytes_read", 0)),
            "uffd_on_demand_faults": page_preload.get("on_demand_faults", 0),
            "uffd_on_demand_pages": page_preload.get("on_demand_pages", 0),
            "uffd_on_demand_bytes": page_preload.get("on_demand_bytes", 0),
        }
    )


def _resolve_paths(config: dict[str, Any], root: Path) -> dict[str, Any]:
    path_keys = {
        ("firecracker", "source_dir"),
        ("firecracker", "binary_path"),
        ("firecracker", "jailer_path"),
        ("firecracker", "api_socket_dir"),
        ("vm", "kernel_image_path"),
        ("vm", "rootfs_path"),
        ("analysis", "source"),
        ("analysis", "stubs"),
        ("analysis", "analysis_json"),
        ("analysis", "manifest_json"),
        ("snapshots", "base_dir"),
        ("page_preload", "uffd_handler_binary"),
        ("metrics", "result_json"),
        ("metrics", "result_md"),
    }
    resolved = json.loads(json.dumps(config))
    for section, key in path_keys:
        value = resolved.get(section, {}).get(key)
        if value is None:
            continue
        path = Path(value)
        resolved[section][key] = str(path if path.is_absolute() else root / path)
    return resolved


def _require_vm_assets(config: dict[str, Any]) -> None:
    missing = []
    for key in ["kernel_image_path", "rootfs_path"]:
        path = Path(config["vm"][key])
        if not path.exists():
            missing.append(str(path))
    if missing:
        raise FileNotFoundError("Firecracker VM assets are missing: " + ", ".join(missing))


def _write_markdown_summary(result: dict[str, Any], path: Path) -> None:
    rows = []
    for mode, mode_data in result["modes"].items():
        summary = mode_data.get("summary", {})
        rows.append(
            f"| {mode} | {summary.get('median_resume_to_output_ms', 0)} | {summary.get('median_invoke_to_output_ms', 0)} | {summary.get('median_minflt_delta', 0)} | {summary.get('median_majflt_delta', 0)} | {summary.get('median_page_preload_pages_read', 0)} | {summary.get('median_uffd_on_demand_faults', 0)} | {summary.get('median_uffd_on_demand_bytes', 0)} | {summary.get('median_page_preload_ms', 0)} | {summary.get('success_rate', 0)} |"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "# Firecracker Evaluation Summary\n\n"
        "This is a non-confidential Firecracker snapshot/restore proxy experiment.\n\n"
        "| mode | median resume->output ms | median invoke->output ms | median minflt delta | median majflt delta | median page-preload pages | median UFFD on-demand faults | median UFFD on-demand bytes | median page-preload ms | success rate |\n"
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
        + "\n".join(rows)
        + "\n",
        encoding="utf-8",
    )
