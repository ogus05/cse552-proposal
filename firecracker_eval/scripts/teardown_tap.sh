#!/usr/bin/env bash
set -euo pipefail
if [[ "${EUID}" -ne 0 ]]; then
  echo "teardown_tap.sh must be run with sudo/root." >&2
  exit 1
fi
TAP_DEV="${1:?tap name required}"
ip link del "$TAP_DEV" 2>/dev/null || true
