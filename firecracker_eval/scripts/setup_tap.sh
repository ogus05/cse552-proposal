#!/usr/bin/env bash
set -euo pipefail
if [[ "${EUID}" -ne 0 ]]; then
  echo "setup_tap.sh must be run with sudo/root." >&2
  exit 1
fi
TAP_DEV="${1:?tap name required}"
HOST_IP="${2:?host ip required}"
MASK_SHORT="${3:?mask required, e.g. /30}"
TAP_USER="${4:-${SUDO_USER:-$USER}}"
ip link del "$TAP_DEV" 2>/dev/null || true
ip tuntap add dev "$TAP_DEV" mode tap user "$TAP_USER"
ip addr add "${HOST_IP}${MASK_SHORT}" dev "$TAP_DEV"
ip link set dev "$TAP_DEV" up
