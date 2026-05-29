from pathlib import Path

from earlyws.early_analysis import EarlyAnalyzer
from earlyws.stubs import StubDB


def analyzer(name: str) -> EarlyAnalyzer:
    return EarlyAnalyzer(Path(f"benchmarks/crafted/{name}.py"), StubDB.load(Path("stubs.yaml")))


def test_helper_always_outputs_summary():
    a = analyzer("helper_always_output")
    summaries = a.compute_summaries("helper_always_output.handler")
    summary = summaries["helper_always_output.always"]
    assert summary.may_output
    assert not summary.may_return_without_output


def test_helper_maybe_outputs_summary():
    a = analyzer("helper_maybe_output")
    summaries = a.compute_summaries("helper_maybe_output.handler")
    summary = summaries["helper_maybe_output.maybe"]
    assert summary.may_output
    assert summary.may_return_without_output


def test_helper_never_outputs_summary():
    a = analyzer("helper_return_not_output")
    summaries = a.compute_summaries("helper_return_not_output.handler")
    summary = summaries["helper_return_not_output.helper"]
    assert not summary.may_output
    assert summary.may_return_without_output
