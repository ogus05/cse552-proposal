#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "install_guest_payload.sh must be run with sudo/root." >&2
  exit 1
fi

ROOTFS=""
APP=""
HANDLER="app.handler"
MOUNT_DIR="firecracker_eval/work/rootfs_mount"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --rootfs) ROOTFS="$2"; shift 2 ;;
    --app) APP="$2"; shift 2 ;;
    --handler) HANDLER="$2"; shift 2 ;;
    --mount-dir) MOUNT_DIR="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [[ -z "$ROOTFS" || -z "$APP" ]]; then
  echo "--rootfs and --app are required" >&2
  exit 2
fi

mkdir -p "$MOUNT_DIR"
mount -o loop "$ROOTFS" "$MOUNT_DIR"
cleanup() {
  sync || true
  umount "$MOUNT_DIR" || true
}
trap cleanup EXIT

mkdir -p "$MOUNT_DIR/srv/earlyws" "$MOUNT_DIR/srv/app"
cp -a firecracker_eval/guest/. "$MOUNT_DIR/srv/earlyws/"
cp -a "$APP"/. "$MOUNT_DIR/srv/app/"
cat > "$MOUNT_DIR/srv/earlyws/start_server.sh" <<EOF
#!/bin/sh
export PYTHONPATH=/srv/app:/srv/earlyws
export EARLYWS_HANDLER=$HANDLER
exec python3 /srv/earlyws/earlyws_guest_server.py --host 0.0.0.0 --port 8080
EOF
chmod +x "$MOUNT_DIR/srv/earlyws/start_server.sh"

if [[ -d "$MOUNT_DIR/etc/systemd/system" ]]; then
  cat > "$MOUNT_DIR/etc/systemd/system/earlyws.service" <<EOF
[Unit]
Description=earlyws guest server
After=network.target

[Service]
ExecStart=/srv/earlyws/start_server.sh
Restart=always

[Install]
WantedBy=multi-user.target
EOF
  ln -sf /etc/systemd/system/earlyws.service "$MOUNT_DIR/etc/systemd/system/multi-user.target.wants/earlyws.service" 2>/dev/null || true
else
  echo "No systemd directory detected. Configure the guest to run /srv/earlyws/start_server.sh at boot." >&2
fi
