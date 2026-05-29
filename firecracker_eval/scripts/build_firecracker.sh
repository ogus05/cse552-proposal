#!/usr/bin/env bash
set -euo pipefail

SRC=""
LIBC="musl"
RELEASE=0
COPY_TO=""
USE_SUDO=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --src) SRC="$2"; shift 2 ;;
    --libc) LIBC="$2"; shift 2 ;;
    --release) RELEASE=1; shift ;;
    --copy-to) COPY_TO="$2"; shift 2 ;;
    --sudo) USE_SUDO=1; shift ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [[ -z "$SRC" ]]; then
  echo "--src is required" >&2
  exit 2
fi
if [[ ! -x "$SRC/tools/devtool" ]]; then
  echo "missing executable Firecracker devtool: $SRC/tools/devtool" >&2
  exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo "Docker is required to build Firecracker with tools/devtool." >&2
  echo "Start Docker or add the user to the docker group, then rerun." >&2
  exit 1
fi

build_cmd=("./tools/devtool" "build")
if [[ "$LIBC" == "gnu" ]]; then
  build_cmd+=("-l" "gnu")
elif [[ "$LIBC" != "musl" ]]; then
  echo "--libc must be musl or gnu" >&2
  exit 2
fi
if [[ "$RELEASE" -eq 1 ]]; then
  build_cmd+=("--release")
fi

pushd "$SRC" >/dev/null
if [[ "$USE_SUDO" -eq 1 ]]; then
  sudo "${build_cmd[@]}"
else
  if ! "${build_cmd[@]}"; then
    echo "Firecracker build failed. If this is a Docker permission issue, rerun with --sudo or fix Docker group membership." >&2
    exit 1
  fi
fi
popd >/dev/null

FC_BIN="$(./firecracker_eval/scripts/locate_firecracker_binary.sh --src "$SRC" --name firecracker)"
JAILER_BIN="$(./firecracker_eval/scripts/locate_firecracker_binary.sh --src "$SRC" --name jailer 2>/dev/null || true)"
if [[ -n "$COPY_TO" ]]; then
  mkdir -p "$(dirname "$COPY_TO")"
  cp "$FC_BIN" "$COPY_TO"
fi

echo "Firecracker binary: $FC_BIN"
echo "Jailer binary: ${JAILER_BIN:-missing}"
echo "Git commit: $(git -C "$SRC" rev-parse HEAD 2>/dev/null || true)"
echo "Version: $("$FC_BIN" --version 2>&1 | head -n 1)"
