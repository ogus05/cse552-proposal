#!/usr/bin/env bash
set -euo pipefail

ROOTFS="firecracker_eval/work/rootfs.ext4"
MOUNT_DIR="firecracker_eval/work/rootfs_mount"
RESIZE_TO=""
APT_PACKAGES=(
  python3-chameleon
  python3-pil
  python3-opencv
  python3-pyaes
)
SKIP_APT_UPDATE=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --rootfs) ROOTFS="$2"; shift 2 ;;
    --mount-dir) MOUNT_DIR="$2"; shift 2 ;;
    --resize-to) RESIZE_TO="$2"; shift 2 ;;
    --skip-apt-update) SKIP_APT_UPDATE=1; shift ;;
    --package) APT_PACKAGES+=("$2"); shift 2 ;;
    -h|--help)
      cat <<'EOF'
Usage:
  sudo ./firecracker_eval/scripts/install_cofunc_guest_deps.sh \
    --rootfs firecracker_eval/work/rootfs.ext4 \
    --resize-to 4G

Installs guest Python dependencies needed by the tested CoFunc workloads:
  python3-chameleon python3-pil python3-opencv python3-pyaes

Notes:
  - This modifies the ext4 rootfs in place.
  - --resize-to is recommended because python3-opencv can be large.
EOF
      exit 0
      ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [[ "${EUID}" -ne 0 ]]; then
  echo "install_cofunc_guest_deps.sh must be run with sudo/root." >&2
  exit 1
fi

if [[ ! -f "$ROOTFS" ]]; then
  echo "rootfs does not exist: $ROOTFS" >&2
  exit 2
fi

if [[ -n "$RESIZE_TO" ]]; then
  if findmnt -rn --source "$ROOTFS" >/dev/null 2>&1; then
    echo "cannot resize while rootfs is mounted: $ROOTFS" >&2
    exit 2
  fi
  echo "[resize] expanding $ROOTFS to $RESIZE_TO"
  truncate -s "$RESIZE_TO" "$ROOTFS"
  e2fsck -fy "$ROOTFS"
  resize2fs "$ROOTFS"
fi

mkdir -p "$MOUNT_DIR"
mount -o loop "$ROOTFS" "$MOUNT_DIR"

mounted=()
cleanup() {
  set +e
  for ((idx=${#mounted[@]}-1; idx>=0; idx--)); do
    umount "${mounted[$idx]}" 2>/dev/null || true
  done
  sync || true
  umount "$MOUNT_DIR" 2>/dev/null || true
}
trap cleanup EXIT

bind_mount() {
  local src="$1"
  local dst="$MOUNT_DIR$2"
  mkdir -p "$dst"
  mount --bind "$src" "$dst"
  mounted+=("$dst")
}

bind_mount /dev /dev
bind_mount /dev/pts /dev/pts
bind_mount /proc /proc
bind_mount /sys /sys
bind_mount /run /run

if [[ -f /etc/resolv.conf ]]; then
  cp /etc/resolv.conf "$MOUNT_DIR/etc/resolv.conf"
fi

mkdir -p "$MOUNT_DIR/tmp" "$MOUNT_DIR/var/tmp" "$MOUNT_DIR/var/cache/apt/archives/partial" "$MOUNT_DIR/var/lib/apt/lists/partial"
chmod 1777 "$MOUNT_DIR/tmp" "$MOUNT_DIR/var/tmp"
chmod 755 "$MOUNT_DIR/var/cache/apt/archives" "$MOUNT_DIR/var/cache/apt/archives/partial" "$MOUNT_DIR/var/lib/apt/lists" "$MOUNT_DIR/var/lib/apt/lists/partial"

echo "[guest] os-release"
chroot "$MOUNT_DIR" /bin/sh -c 'cat /etc/os-release | sed -n "1,4p"'
echo "[guest] filesystem/temp status"
chroot "$MOUNT_DIR" /bin/sh -c 'df -h / /tmp; ls -ld /tmp /var/tmp /var/cache/apt/archives/partial /var/lib/apt/lists/partial'

export DEBIAN_FRONTEND=noninteractive
if [[ "$SKIP_APT_UPDATE" -eq 0 ]]; then
  echo "[guest] apt-get update"
  chroot "$MOUNT_DIR" /usr/bin/env DEBIAN_FRONTEND=noninteractive apt-get update
fi

echo "[guest] apt-get install ${APT_PACKAGES[*]}"
chroot "$MOUNT_DIR" /usr/bin/env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${APT_PACKAGES[@]}"

echo "[guest] verifying imports"
chroot "$MOUNT_DIR" python3 - <<'PY'
import importlib

mods = ["chameleon", "PIL", "cv2", "pyaes"]
for name in mods:
    mod = importlib.import_module(name)
    print(f"{name}: {getattr(mod, '__file__', '<built-in>')}")
PY

echo "[done] CoFunc guest dependencies installed into $ROOTFS"
