from __future__ import annotations

import json
import sys
from pathlib import Path


TOOLS = Path(__file__).resolve().parents[1] / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from compare_workbench_baseline import compute_comparison, summarize_mode
from measure_workbench_latency import build_measurement_result, prewarm_static_units, s3_pairs_from_hint


def write_result(path: Path, units: list[str]) -> None:
    path.write_text(json.dumps({"early_units": units}) + "\n", encoding="utf-8")


def test_post_snapshot_metric_excludes_import_and_prewarm() -> None:
    result = build_measurement_result(
        workload="w",
        provider="aws",
        handler_module="handler",
        handler_function="lambda_handler",
        mode="static_full_prewarm",
        setup_ms=11.0,
        import_ms=100.0,
        prewarm_ms=50.0,
        invoke_ms=[7.0],
        output_ok=True,
        handler_reported_ms=None,
    )

    assert result["post_snapshot_invoke_ms"] == 7.0
    assert result["post_snapshot_invoke_ms"] != 157.0


def test_legacy_fresh_cold_metric_is_import_plus_first_invoke() -> None:
    result = build_measurement_result(
        workload="w",
        provider="aws",
        handler_module="handler",
        handler_function="lambda_handler",
        mode="baseline_ready",
        setup_ms=3.0,
        import_ms=100.0,
        prewarm_ms=0.0,
        invoke_ms=[7.0],
        output_ok=True,
        handler_reported_ms=None,
    )

    assert result["legacy_fresh_cold_ms"] == 107.0


def test_static_data_prewarm_only_reads_file_and_model_units(tmp_path: Path) -> None:
    source = tmp_path / "src"
    source.mkdir()
    (source / "data.txt").write_text("data", encoding="utf-8")
    (source / "model.pkl").write_bytes(b"model")
    mod_name = "wb_data_mode_should_not_import"
    (source / f"{mod_name}.py").write_text("IMPORTED = True\n", encoding="utf-8")
    result_json = tmp_path / "analysis.json"
    write_result(
        result_json,
        [
            "file:data.txt",
            "model:model.pkl",
            f"module:{mod_name}",
            f"func:{mod_name}.dangerous",
            "external:json.dumps",
        ],
    )

    sys.modules.pop(mod_name, None)
    stats = prewarm_static_units(tmp_path, source, str(result_json), "static_data_prewarm")

    assert stats["prewarm_attempted"] == 2
    assert stats["prewarm_succeeded"] == 2
    assert stats["prewarm_file_hits"] == 2
    assert mod_name not in sys.modules


def test_static_module_prewarm_imports_owner_module_without_calling_functions(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "src"
    source.mkdir()
    marker = tmp_path / "called.txt"
    mod_name = "wb_module_mode_no_call"
    (source / f"{mod_name}.py").write_text(
        f"def dangerous():\n    open({str(marker)!r}, 'w').write('called')\n",
        encoding="utf-8",
    )
    result_json = tmp_path / "analysis.json"
    write_result(result_json, [f"func:{mod_name}.dangerous"])
    monkeypatch.syspath_prepend(str(source))
    sys.modules.pop(mod_name, None)

    stats = prewarm_static_units(tmp_path, source, str(result_json), "static_module_prewarm")

    assert stats["prewarm_attempted"] == 1
    assert stats["prewarm_succeeded"] == 1
    assert mod_name in sys.modules
    assert not marker.exists()
    sys.modules.pop(mod_name, None)


def test_output_and_side_effect_units_are_skipped(tmp_path: Path) -> None:
    source = tmp_path / "src"
    source.mkdir()
    result_json = tmp_path / "analysis.json"
    write_result(
        result_json,
        [
            "external:requests.post",
            "external:boto3.s3.Client.put_object",
            "external:json.dumps",
        ],
    )

    stats = prewarm_static_units(tmp_path, source, str(result_json), "static_full_prewarm")

    assert stats["prewarm_skips_by_reason"]["output_or_side_effect"] == 2
    assert stats["prewarm_attempted"] == 1
    assert stats["prewarm_succeeded"] == 1


def test_static_data_prewarm_resolves_s3_unknown_from_event(tmp_path: Path) -> None:
    dataset_image = tmp_path / "serverless-faas-workbench" / "dataset" / "image"
    dataset_image.mkdir(parents=True)
    (dataset_image / "image.jpg").write_bytes(b"image")
    source = tmp_path / "src"
    source.mkdir()
    result_json = tmp_path / "analysis.json"
    write_result(result_json, ["s3:UNKNOWN"])

    stats = prewarm_static_units(
        tmp_path,
        source,
        str(result_json),
        "static_data_prewarm",
        {"input_bucket": "images", "object_key": "image.jpg"},
    )

    assert stats["prewarm_attempted"] == 1
    assert stats["prewarm_succeeded"] == 1
    assert stats["prewarm_file_hits"] == 1


def test_s3_unknown_uses_multiple_workbench_event_resources() -> None:
    pairs = s3_pairs_from_hint(
        "UNKNOWN",
        {
            "input_bucket": "images",
            "object_key": "image.jpg",
            "model_bucket": "models",
            "model_object_key": "model.bin",
        },
    )

    assert ("images", "image.jpg") in pairs
    assert ("models", "model.bin") in pairs


def test_compare_uses_post_snapshot_metric_not_legacy_cold() -> None:
    row = {"workload": "w", "provider": "aws", "source": "src", "entry": "app.handler", "unknown_count": 0}
    baseline = {
        "status": "ok",
        "mode": "baseline_ready",
        "post_snapshot_invoke_ms": 10.0,
        "legacy_fresh_cold_ms": 1000.0,
        "prewarm_ms": 0.0,
    }
    candidate = {
        "status": "ok",
        "mode": "static_full_prewarm",
        "post_snapshot_invoke_ms": 7.0,
        "legacy_fresh_cold_ms": 1.0,
        "prewarm_ms": 99.0,
    }

    comparison = compute_comparison(row, baseline, candidate)

    assert comparison["delta_ms"] == 3.0
    assert comparison["reduction_pct"] == 30.0


def test_mode_summary_reports_prewarm_ms_separately() -> None:
    row = {
        "workload": "w",
        "provider": "aws",
        "source": "src",
        "entry": "app.handler",
        "early_units_count": 3,
        "resources_count": 1,
        "unknown_count": 0,
    }
    samples = [
        {
            "status": "ok",
            "setup_ms": 5.0,
            "import_ms": 100.0,
            "prewarm_ms": 40.0,
            "first_invoke_ms": 8.0,
            "post_snapshot_invoke_ms": 8.0,
            "legacy_fresh_cold_ms": 108.0,
            "prewarm_attempted": 1,
            "prewarm_succeeded": 1,
            "prewarm_failed": 0,
            "prewarm_skipped": 0,
            "prewarm_file_hits": 1,
            "prewarm_file_misses": 0,
        }
    ]

    summary = summarize_mode(row, "static_data_prewarm", samples, row)

    assert summary["post_snapshot_invoke_ms"] == 8.0
    assert summary["prewarm_ms"] == 40.0
    assert summary["legacy_fresh_cold_ms"] == 108.0
