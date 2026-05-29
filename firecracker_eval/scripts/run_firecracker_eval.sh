#!/usr/bin/env bash
set -euo pipefail
CONFIG="${1:-firecracker_eval/config.example.yaml}"
shift || true
earlyws firecracker-eval --config "$CONFIG" "$@"
