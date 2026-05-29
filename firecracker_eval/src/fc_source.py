from __future__ import annotations

import hashlib
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path


class FirecrackerSourceError(RuntimeError):
    pass


@dataclass
class FirecrackerSource:
    source_dir: Path
    binary_path: Path | None = None
    jailer_path: Path | None = None
    build_profile: str = "debug"
    libc: str = "musl"

    def __post_init__(self) -> None:
        self.source_dir = Path(self.source_dir)
        if self.binary_path is not None:
            self.binary_path = Path(self.binary_path)
        if self.jailer_path is not None:
            self.jailer_path = Path(self.jailer_path)

    def validate_source_tree(self) -> None:
        if not self.source_dir.exists():
            raise FirecrackerSourceError(f"Firecracker source directory does not exist: {self.source_dir}")
        devtool = self.source_dir / "tools" / "devtool"
        if not ((self.source_dir / ".git").exists() or devtool.exists()):
            raise FirecrackerSourceError(f"{self.source_dir} does not look like a Firecracker source tree")
        if not devtool.exists():
            raise FirecrackerSourceError(f"missing Firecracker devtool: {devtool}")
        if not os.access(devtool, os.X_OK):
            raise FirecrackerSourceError(f"Firecracker devtool is not executable: {devtool}")

    def git_commit(self) -> str | None:
        return self._git(["rev-parse", "HEAD"])

    def git_describe(self) -> str | None:
        return self._git(["describe", "--tags", "--always", "--dirty"])

    def locate_binary(self) -> Path:
        return self._locate_name("firecracker", self.binary_path)

    def locate_jailer(self) -> Path | None:
        try:
            return self._locate_name("jailer", self.jailer_path)
        except FirecrackerSourceError:
            return None

    def version(self) -> str:
        binary = self.locate_binary()
        proc = subprocess.run([str(binary), "--version"], text=True, capture_output=True, check=False)
        out = (proc.stdout or proc.stderr).strip()
        if proc.returncode != 0:
            raise FirecrackerSourceError(f"failed to run {binary} --version: {out}")
        return out

    def binary_sha256(self) -> str:
        binary = self.locate_binary()
        digest = hashlib.sha256()
        with binary.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def metadata(self) -> dict[str, str | None]:
        binary = self.locate_binary()
        return {
            "firecracker_source_dir": str(self.source_dir),
            "firecracker_binary": str(binary),
            "firecracker_git_commit": self.git_commit(),
            "firecracker_git_describe": self.git_describe(),
            "firecracker_version": self.version(),
            "firecracker_binary_sha256": self.binary_sha256(),
        }

    def _git(self, args: list[str]) -> str | None:
        proc = subprocess.run(["git", "-C", str(self.source_dir), *args], text=True, capture_output=True, check=False)
        if proc.returncode != 0:
            return None
        return proc.stdout.strip() or None

    def _locate_name(self, name: str, explicit: Path | None) -> Path:
        if explicit is not None:
            path = explicit
            if path.exists() and os.access(path, os.X_OK):
                return path
            raise FirecrackerSourceError(f"{name} binary is not executable or missing: {path}")

        machine = os.uname().machine
        candidates = [
            self.source_dir / "build" / "cargo_target" / f"{machine}-unknown-linux-musl" / "debug" / name,
            self.source_dir / "build" / "cargo_target" / f"{machine}-unknown-linux-gnu" / "debug" / name,
            self.source_dir / "build" / "cargo_target" / f"{machine}-unknown-linux-musl" / "release" / name,
            self.source_dir / "build" / "cargo_target" / f"{machine}-unknown-linux-gnu" / "release" / name,
        ]
        for path in candidates:
            if path.exists() and os.access(path, os.X_OK):
                return path

        cargo_target = self.source_dir / "build" / "cargo_target"
        if cargo_target.exists():
            for path in sorted(cargo_target.rglob(name)):
                lowered = str(path).lower()
                if "test" in lowered or not path.is_file():
                    continue
                if os.access(path, os.X_OK):
                    return path
        raise FirecrackerSourceError(f"could not locate executable {name} under {self.source_dir}")
