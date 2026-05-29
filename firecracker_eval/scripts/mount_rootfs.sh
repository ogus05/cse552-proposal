#!/usr/bin/env bash
set -euo pipefail
if [[ "${EUID}" -ne 0 ]]; then
  echo "mount_rootfs.sh must be run with sudo/root." >&2
  exit 1
fi
ROOTFS="${1:?rootfs path required}"
MOUNT_DIR="${2:?mount dir required}"
mkdir -p "$MOUNT_DIR"
mount -o loop "$ROOTFS" "$MOUNT_DIR"
