from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .cfg import build_cfg
from .dynamic_trace import trace_before_output
from .early_analysis import EarlyAnalyzer, result_to_jsonable
from .eval import evaluate_results
from .preload_proxy import run_proxy
from .report import write_json
from .stubs import StubDB


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="earlyws")
    sub = parser.add_subparsers(dest="command", required=True)

    analyze = sub.add_parser("analyze")
    analyze.add_argument("--source", required=True)
    analyze.add_argument("--entry", required=True)
    analyze.add_argument("--stubs", default="stubs.yaml")
    analyze.add_argument("--out")
    analyze.add_argument("--output-api", action="append", default=[])
    analyze.add_argument("--debug-cfg", action="store_true")

    eval_cmd = sub.add_parser("eval")
    eval_cmd.add_argument("--results", required=True)
    eval_cmd.add_argument("--expected", required=True)
    eval_cmd.add_argument("--out")

    trace = sub.add_parser("trace")
    trace.add_argument("--source", required=True)
    trace.add_argument("--entry", required=True)
    trace.add_argument("--input-json")
    trace.add_argument("--out", required=True)

    preload = sub.add_parser("preload-proxy")
    preload.add_argument("--source", required=True)
    preload.add_argument("--entry", required=True)
    preload.add_argument("--hint")
    preload.add_argument("--mode", choices=["no_hint", "static_hint", "dynamic_oracle_hint"], default="no_hint")
    preload.add_argument("--runs", type=int, default=10)
    preload.add_argument("--out", required=True)

    manifest = sub.add_parser("manifest")
    manifest.add_argument("--analysis", required=True)
    manifest.add_argument("--app-root", required=True)
    manifest.add_argument("--out", required=True)

    fc_check = sub.add_parser("firecracker-check")
    fc_check.add_argument("--config", required=True)

    fc_eval = sub.add_parser("firecracker-eval")
    fc_eval.add_argument("--config", required=True)
    fc_eval.add_argument("--modes")
    fc_eval.add_argument("--trials", type=int)
    fc_eval.add_argument("--force-analysis", action="store_true")
    fc_eval.add_argument("--force-manifest", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "analyze":
            stubs = StubDB.load(Path(args.stubs), extra_output_apis=args.output_api)
            analyzer = EarlyAnalyzer(Path(args.source), stubs)
            result = analyzer.analyze(args.entry)
            data = result_to_jsonable(result)
            if args.debug_cfg:
                data["debug_cfg"] = {
                    name: build_cfg(name, info.node).to_jsonable()
                    for name, info in sorted(analyzer.symbols.functions.items())
                }
            if args.out:
                write_json(data, Path(args.out))
            else:
                print(json.dumps(data, indent=2, sort_keys=True))
            return 0
        if args.command == "eval":
            data = evaluate_results(Path(args.results), Path(args.expected), Path(args.out) if args.out else None)
            if not args.out:
                print(json.dumps(data, indent=2, sort_keys=True))
            return 0
        if args.command == "trace":
            data = trace_before_output(
                Path(args.source),
                args.entry,
                Path(args.input_json) if args.input_json else None,
            )
            write_json(data, Path(args.out))
            return 0
        if args.command == "preload-proxy":
            run_proxy(
                Path(args.source),
                args.entry,
                Path(args.hint) if args.hint else None,
                args.mode,
                args.runs,
                Path(args.out),
            )
            return 0
        if args.command == "manifest":
            from firecracker_eval.src.manifest import write_manifest

            data = write_manifest(Path(args.analysis), args.app_root, Path(args.out))
            print(json.dumps(data, indent=2, sort_keys=True))
            return 0
        if args.command == "firecracker-check":
            from firecracker_eval.src.orchestrator import firecracker_check

            ok, errors, warnings = firecracker_check(Path(args.config))
            for warning in warnings:
                print(f"warning: {warning}", file=sys.stderr)
            if errors:
                for error in errors:
                    print(f"error: {error}", file=sys.stderr)
                return 2
            print("Firecracker evaluation prerequisites look usable.")
            return 0
        if args.command == "firecracker-eval":
            from firecracker_eval.src.orchestrator import run_firecracker_eval

            modes = args.modes.split(",") if args.modes else None
            data = run_firecracker_eval(
                Path(args.config),
                modes=modes,
                trials=args.trials,
                force_analysis=args.force_analysis,
                force_manifest=args.force_manifest,
            )
            print(json.dumps(data, indent=2, sort_keys=True))
            return 0
    except Exception as exc:
        print(f"earlyws: error: {exc}", file=sys.stderr)
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
