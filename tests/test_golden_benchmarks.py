from pathlib import Path

import yaml

from earlyws.early_analysis import analyze_source
from earlyws.stubs import StubDB


def test_crafted_golden_benchmarks_have_full_recall():
    stubs = StubDB.load(Path("stubs.yaml"))
    precisions = []
    recalls = []
    for expected_file in sorted(Path("expected/crafted").glob("*.yaml")):
        label = yaml.safe_load(expected_file.read_text(encoding="utf-8"))
        benchmark = expected_file.stem
        source = Path("benchmarks/crafted") / f"{benchmark}.py"
        result = analyze_source(source, label["entry"], stubs)
        predicted = {str(unit) for unit in result.early_units}
        expected = set(label["expected"]["early_units"])
        tp = len(predicted & expected)
        fp = len(predicted - expected)
        fn = len(expected - predicted)
        precision = 1.0 if not predicted and not expected else tp / (tp + fp)
        recall = 1.0 if not expected else tp / (tp + fn)
        precisions.append(precision)
        recalls.append(recall)
        assert recall == 1.0, f"{benchmark} missed {expected - predicted}"
    assert sum(recalls) / len(recalls) >= 0.95
    assert sum(precisions) / len(precisions) >= 0.80
