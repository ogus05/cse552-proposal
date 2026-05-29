from pathlib import Path

from earlyws.early_analysis import analyze_source
from earlyws.stubs import StubDB


def run(name: str):
    return analyze_source(Path(f"benchmarks/crafted/{name}.py"), f"{name}.handler", StubDB.load(Path("stubs.yaml")))


def test_handler_output_stops_propagation():
    units = {str(unit) for unit in run("output_boundary").early_units}
    assert "file:early.txt" in units
    assert "file:late.txt" not in units


def test_helper_return_does_not_stop_caller():
    units = {str(unit) for unit in run("helper_return_not_output").early_units}
    assert "file:helper.txt" in units
    assert "file:late.txt" in units


def test_explicit_output_api_stops_current_path():
    units = {str(unit) for unit in run("helper_always_output").early_units}
    assert "external:send_output" in units
    assert "file:late.txt" not in units
