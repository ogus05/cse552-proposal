#!/usr/bin/env bash
set -euo pipefail

PROFILE="release"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --debug) PROFILE="debug"; shift ;;
    --release) PROFILE="release"; shift ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CRATE="$ROOT/firecracker_eval/uffd_handler"

if [[ "$PROFILE" == "release" ]]; then
  cargo build --manifest-path "$CRATE/Cargo.toml" --release
  BIN="$CRATE/target/release/earlyws-uffd-handler"
else
  cargo build --manifest-path "$CRATE/Cargo.toml"
  BIN="$CRATE/target/debug/earlyws-uffd-handler"
fi

echo "$BIN"

