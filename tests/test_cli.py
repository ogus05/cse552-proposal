import json
import subprocess
import sys


def test_cli_analyze_writes_json(tmp_path):
    out = tmp_path / "direct_chain.json"
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "earlyws.cli",
            "analyze",
            "--source",
            "benchmarks/crafted/direct_chain.py",
            "--entry",
            "direct_chain.handler",
            "--stubs",
            "stubs.yaml",
            "--out",
            str(out),
        ],
        check=True,
        text=True,
        capture_output=True,
    )
    assert completed.returncode == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert "file:model.pkl" in data["early_units"]


def test_cli_invalid_entry_exits_nonzero(tmp_path):
    out = tmp_path / "bad.json"
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "earlyws.cli",
            "analyze",
            "--source",
            "benchmarks/crafted/direct_chain.py",
            "--entry",
            "direct_chain.missing",
            "--out",
            str(out),
        ],
        text=True,
        capture_output=True,
    )
    assert completed.returncode != 0
    assert "entry function not found" in completed.stderr
