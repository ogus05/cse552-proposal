#!/usr/bin/env bash
set -euo pipefail

SRC=""
NAME="firecracker"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --src) SRC="$2"; shift 2 ;;
    --name) NAME="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [[ -z "$SRC" ]]; then
  echo "--src is required" >&2
  exit 2
fi

ARCH="$(uname -m)"
for path in \
  "$SRC/build/cargo_target/${ARCH}-unknown-linux-musl/debug/$NAME" \
  "$SRC/build/cargo_target/${ARCH}-unknown-linux-gnu/debug/$NAME" \
  "$SRC/build/cargo_target/${ARCH}-unknown-linux-musl/release/$NAME" \
  "$SRC/build/cargo_target/${ARCH}-unknown-linux-gnu/release/$NAME"; do
  if [[ -x "$path" ]]; then
    printf '%s\n' "$path"
    exit 0
  fi
done

found="$(find "$SRC/build/cargo_target" -type f -name "$NAME" -perm -111 2>/dev/null | grep -v test | sort | head -n 1 || true)"
if [[ -n "$found" ]]; then
  printf '%s\n' "$found"
  exit 0
fi

echo "could not locate executable $NAME under $SRC" >&2
exit 1
