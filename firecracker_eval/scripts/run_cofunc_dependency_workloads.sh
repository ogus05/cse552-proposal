#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$PROJECT_ROOT"

TRIALS=3
MODES="baseline_uffd_page_prewarm,static_uffd_page_prewarm"
WORKLOADS=(
  fn_py_chameleon
  fn_py_face_detection
  fn_py_image_processing
  fn_py_pyaes
)
COFUNC_ROOT="/home/ogus05/office/cofunc-artifact"
ROOTFS="firecracker_eval/work/rootfs.ext4"
MINIO_ADDR="172.16.0.1:19000"
MINIO_CONSOLE_ADDR="127.0.0.1:19011"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --trials) TRIALS="$2"; shift 2 ;;
    --modes) MODES="$2"; shift 2 ;;
    --workload) WORKLOADS+=("$2"); shift 2 ;;
    --cofunc-root) COFUNC_ROOT="$2"; shift 2 ;;
    --rootfs) ROOTFS="$2"; shift 2 ;;
    --minio-addr) MINIO_ADDR="$2"; shift 2 ;;
    --minio-console-addr) MINIO_CONSOLE_ADDR="$2"; shift 2 ;;
    -h|--help)
      cat <<'EOF'
Usage:
  ./firecracker_eval/scripts/run_cofunc_dependency_workloads.sh --trials 3

Runs the CoFunc workloads that previously failed due to missing guest Python
dependencies. The script:
  1. Uses non-interactive sudo for rootfs payload installation.
  2. Starts local MinIO on 172.16.0.1:19000 if needed.
  3. Uploads required input objects.
  4. For each workload, installs its payload into rootfs.ext4.
  5. Runs Firecracker eval for baseline_uffd_page_prewarm and static_uffd_page_prewarm.
  6. Re-renders CoFunc comparison CSV/MD/PNG outputs.
EOF
      exit 0
      ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [[ "${#WORKLOADS[@]}" -gt 4 ]]; then
  # If --workload is used, replace the default list with user-provided values.
  WORKLOADS=("${WORKLOADS[@]:4}")
fi

if [[ ! -x firecracker_eval/work/minio/minio ]]; then
  echo "missing MinIO binary: firecracker_eval/work/minio/minio" >&2
  exit 2
fi

mkdir -p firecracker_eval/work/minio-data firecracker_eval/work/logs
if ! curl -fsS "http://${MINIO_ADDR}/minio/health/ready" >/dev/null 2>&1; then
  echo "[minio] starting on ${MINIO_ADDR}"
  pkill -f "firecracker_eval/work/minio/minio server --address ${MINIO_ADDR}" 2>/dev/null || true
  setsid -f env MINIO_ROOT_USER=root MINIO_ROOT_PASSWORD=password \
    firecracker_eval/work/minio/minio server \
    --address "$MINIO_ADDR" \
    --console-address "$MINIO_CONSOLE_ADDR" \
    firecracker_eval/work/minio-data \
    > firecracker_eval/work/logs/minio-19000.log 2>&1 < /dev/null
fi

for _ in $(seq 1 30); do
  if curl -fsS "http://${MINIO_ADDR}/minio/health/ready" >/dev/null 2>&1; then
    echo "[minio] ready"
    break
  fi
  sleep 0.5
done
curl -fsS "http://${MINIO_ADDR}/minio/health/ready" >/dev/null

echo "[minio] uploading CoFunc input objects"
.venv/bin/python - <<'PY'
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

root = Path("/home/ogus05/office/cofunc-artifact/testcases/testcases")
s3 = boto3.client(
    "s3",
    endpoint_url="http://172.16.0.1:19000",
    aws_access_key_id="root",
    aws_secret_access_key="password",
    region_name="us-east-1",
    config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
)
for bucket in ("input", "output"):
    try:
        s3.create_bucket(Bucket=bucket)
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        if code not in {"BucketAlreadyOwnedByYou", "BucketAlreadyExists"}:
            raise

uploads = [
    (root / "fn_py_face_detection/sample-image.jpg", "input", "sample-image.jpg"),
    (root / "fn_py_face_detection/haarcascade_frontalface_default.xml", "input", "haarcascade_frontalface_default.xml"),
    (root / "fn_py_image_processing/animal-dog.jpg", "input", "animal-dog.jpg"),
]
for path, bucket, key in uploads:
    s3.upload_file(str(path), bucket, key)
    head = s3.head_object(Bucket=bucket, Key=key)
    print(f"{bucket}/{key}: {head['ContentLength']} bytes")
PY

for workload in "${WORKLOADS[@]}"; do
  app="${COFUNC_ROOT}/testcases/testcases/${workload}"
  config="firecracker_eval/config.cofunc_${workload}.yaml"
  if [[ ! -d "$app" ]]; then
    echo "missing workload directory: $app" >&2
    exit 2
  fi
  if [[ ! -f "$config" ]]; then
    echo "missing config: $config" >&2
    exit 2
  fi

  echo "[payload] installing ${workload}"
  sudo -n "$PROJECT_ROOT/firecracker_eval/scripts/install_guest_payload.sh" \
    --rootfs "$ROOTFS" \
    --app "$app" \
    --handler execute.main

  echo "[eval] running ${workload}"
  .venv/bin/earlyws firecracker-eval \
    --config "$config" \
    --modes "$MODES" \
    --trials "$TRIALS" \
    --force-manifest
done

echo "[plot] regenerating CoFunc comparison outputs"
.venv/bin/python tools/render_cofunc_uffd_comparison.py \
  --results-dir results \
  --out-prefix results/cofunc_uffd_baseline_vs_static

echo "[done] updated results/cofunc_uffd_baseline_vs_static.*"
