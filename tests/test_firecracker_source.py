import os
from pathlib import Path

from firecracker_eval.src.fc_source import FirecrackerSource


def make_executable(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(path.stat().st_mode | 0o111)


def test_locate_binary_with_mocked_directory_tree(tmp_path):
    src = tmp_path / "firecracker"
    make_executable(src / "tools" / "devtool", "#!/bin/sh\nexit 0\n")
    binary = src / "build" / "cargo_target" / f"{os.uname().machine}-unknown-linux-musl" / "debug" / "firecracker"
    make_executable(binary, "#!/bin/sh\necho firecracker-test\n")
    fc = FirecrackerSource(src)
    fc.validate_source_tree()
    assert fc.locate_binary() == binary


def test_git_metadata_handles_missing_git_repo(tmp_path):
    src = tmp_path / "firecracker"
    make_executable(src / "tools" / "devtool", "#!/bin/sh\nexit 0\n")
    fc = FirecrackerSource(src)
    assert fc.git_commit() is None
    assert fc.git_describe() is None


def test_metadata_includes_expected_fields(tmp_path):
    src = tmp_path / "firecracker"
    make_executable(src / "tools" / "devtool", "#!/bin/sh\nexit 0\n")
    binary = tmp_path / "firecracker-bin"
    make_executable(binary, "#!/bin/sh\necho 'Firecracker v0.test'\n")
    metadata = FirecrackerSource(src, binary_path=binary).metadata()
    assert metadata["firecracker_source_dir"] == str(src)
    assert metadata["firecracker_binary"] == str(binary)
    assert metadata["firecracker_version"] == "Firecracker v0.test"
    assert len(metadata["firecracker_binary_sha256"]) == 64
