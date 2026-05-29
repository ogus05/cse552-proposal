#!/usr/bin/env bash
set -euo pipefail
CONFIG="${1:-firecracker_eval/config.example.yaml}"
earlyws firecracker-check --config "$CONFIG"
