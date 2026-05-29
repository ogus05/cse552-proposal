#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="/home/ogus05/office/program_analysis/cse552-proposal"
cd "$PROJECT_ROOT"

echo "[1/7] Installing host packages"
sudo apt update
sudo apt install -y jq squashfs-tools e2fsprogs curl wget openssh-client

echo "[2/7] Creating config.yaml"
if [[ ! -f firecracker_eval/config.yaml ]]; then
  cp firecracker_eval/config.example.yaml firecracker_eval/config.yaml
fi

echo "[3/7] Checking Firecracker binary"
./firecracker_eval/scripts/locate_firecracker_binary.sh --src ./firecracker --name firecracker
./firecracker_eval/scripts/locate_firecracker_binary.sh --src ./firecracker --name jailer || true

echo "[4/7] Preparing kernel/rootfs"
mkdir -p firecracker_eval/work
cd firecracker_eval/work

if [[ ! -f vmlinux || ! -f rootfs.ext4 ]]; then
  ARCH="$(uname -m)"
  release_url="https://github.com/firecracker-microvm/firecracker/releases"
  latest_version=$(basename "$(curl -fsSLI -o /dev/null -w '%{url_effective}' ${release_url}/latest)")
  CI_VERSION=${latest_version%.*}

  latest_kernel_key=$(curl "http://spec.ccfc.min.s3.amazonaws.com/?prefix=firecracker-ci/$CI_VERSION/$ARCH/vmlinux-&list-type=2" \
    | grep -oP "(?<=<Key>)(firecracker-ci/$CI_VERSION/$ARCH/vmlinux-[0-9]+\.[0-9]+\.[0-9]{1,3})(?=</Key>)" \
    | sort -V | tail -1)

  wget -O vmlinux "https://s3.amazonaws.com/spec.ccfc.min/${latest_kernel_key}"

  latest_ubuntu_key=$(curl "http://spec.ccfc.min.s3.amazonaws.com/?prefix=firecracker-ci/$CI_VERSION/$ARCH/ubuntu-&list-type=2" \
    | grep -oP "(?<=<Key>)(firecracker-ci/$CI_VERSION/$ARCH/ubuntu-[0-9]+\.[0-9]+\.squashfs)(?=</Key>)" \
    | sort -V | tail -1)

  wget -O ubuntu.squashfs.upstream "https://s3.amazonaws.com/spec.ccfc.min/$latest_ubuntu_key"

  rm -rf squashfs-root
  unsquashfs ubuntu.squashfs.upstream

  sudo chown -R root:root squashfs-root
  truncate -s 1G rootfs.ext4
  sudo mkfs.ext4 -d squashfs-root -F rootfs.ext4
fi

cd "$PROJECT_ROOT"

echo "[5/7] Installing guest payload into rootfs"
sudo ./firecracker_eval/scripts/install_guest_payload.sh \
  --rootfs ./firecracker_eval/work/rootfs.ext4 \
  --app benchmarks/simplified/ml_inference_stub \
  --handler app.handler

echo "[6/7] Setting up TAP"
sudo ./firecracker_eval/scripts/setup_tap.sh tap0 172.16.0.1 /30

echo "[7/7] Generating static analysis and manifest"
source .venv/bin/activate

earlyws analyze \
  --source benchmarks/simplified/ml_inference_stub/app.py \
  --entry app.handler \
  --stubs stubs.yaml \
  --out results/ml_inference_static.json

earlyws manifest \
  --analysis results/ml_inference_static.json \
  --app-root /srv/app \
  --out results/ml_inference_manifest.json

echo "[final] Running firecracker-check"
earlyws firecracker-check --config firecracker_eval/config.yaml

echo "Bootstrap complete."
