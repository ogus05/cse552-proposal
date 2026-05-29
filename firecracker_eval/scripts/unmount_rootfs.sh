#!/usr/bin/env bash
set -euo pipefail
if [[ "${EUID}" -ne 0 ]]; then
  echo "unmount_rootfs.sh must be run with sudo/root." >&2
  exit 1
fi
MOUNT_DIR="${1:?mount dir required}"
sync
umount "$MOUNT_DIR"
