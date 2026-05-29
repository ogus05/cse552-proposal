# Firecracker Secondary Evaluation

This is a non-confidential Firecracker proxy experiment. It does not implement SEV-SNP, attestation, encrypted memory, or confidential restore. It evaluates whether static logical working-set hints from `earlyws` can be converted into a guest-side prewarm manifest before taking a Firecracker snapshot.

There are two page-preload paths:

- `static_page_prewarm`: File-backend proxy. Guest prewarm keeps read bytes alive, records the guest pages that contain those bytes when `/proc/self/pagemap` exposes PFNs, and the host reads those snapshot `mem_file` offsets before VM resume. This warms the host page cache for predicted snapshot pages.
- `static_uffd_page_prewarm`: UFFD backend prototype. Firecracker loads the snapshot with `mem_backend.backend_type = "Uffd"` and a local handler copies predicted pages with `UFFDIO_COPY` before VM resume, then serves remaining faults on demand.

The main program-analysis result remains the static analyzer and precision/recall evaluation. This Firecracker path is a secondary case study.

## Clone Firecracker

The preferred layout is to clone Firecracker directly under the project root:

```bash
git clone https://github.com/firecracker-microvm/firecracker firecracker
cd firecracker
# Optional but recommended for reproducibility:
# git checkout <release-tag>
cd ..
```

This repository already expects:

```text
./firecracker
```

The evaluation code does not modify upstream Firecracker by default.

## Build Firecracker

Firecracker's `tools/devtool` uses Docker. If Docker is unavailable or your user cannot access it, this step will fail with a clear message.

```bash
./firecracker_eval/scripts/build_firecracker.sh --src ./firecracker
```

GNU libc build:

```bash
./firecracker_eval/scripts/build_firecracker.sh --src ./firecracker --libc gnu
```

The script locates the resulting `firecracker` and `jailer` binaries in the source tree. It does not copy binaries out unless `--copy-to` is supplied.

## Prepare Config

```bash
cp firecracker_eval/config.example.yaml firecracker_eval/config.yaml
```

Edit paths if needed. The default config assumes:

```text
firecracker_eval/work/vmlinux
firecracker_eval/work/rootfs.ext4
```

You must provide a Firecracker-compatible kernel image and ext4 rootfs.

## Check Host Environment

This command does not modify the host:

```bash
earlyws firecracker-check --config firecracker_eval/config.yaml
```

It checks `/dev/kvm`, the Firecracker source/binary, kernel/rootfs paths, and required host tools such as `curl`, `jq`, `ip`, and `iptables` or `nft`.

## Install Guest Payload

This mounts and modifies the rootfs, so it requires sudo:

```bash
sudo ./firecracker_eval/scripts/install_guest_payload.sh \
  --rootfs ./firecracker_eval/work/rootfs.ext4 \
  --app benchmarks/simplified/ml_inference_stub \
  --handler app.handler
```

The script installs:

```text
/srv/earlyws/earlyws_guest_server.py
/srv/earlyws/earlyws_prewarm.py
/srv/earlyws/app_runner.py
/srv/app/...
```

If the rootfs has systemd, it creates an `earlyws.service`. Otherwise it writes `/srv/earlyws/start_server.sh` and prints that you must wire it into the guest boot path.

## Setup TAP

This changes host networking and requires sudo:

```bash
sudo ./firecracker_eval/scripts/setup_tap.sh tap0 172.16.0.1 /30
```

Teardown:

```bash
sudo ./firecracker_eval/scripts/teardown_tap.sh tap0
```

## Run Analysis And Manifest Export

```bash
earlyws analyze \
  --entry app.handler \
  --source benchmarks/simplified/ml_inference_stub/app.py \
  --stubs stubs.yaml \
  --out results/ml_inference_static.json

earlyws manifest \
  --analysis results/ml_inference_static.json \
  --app-root /srv/app \
  --out results/ml_inference_manifest.json
```

The manifest includes safe modules and local file/model paths. It excludes output APIs and preserves unknown units separately.

## Run Firecracker Evaluation

Build the UFFD handler if using `static_uffd_page_prewarm`:

```bash
./firecracker_eval/scripts/build_uffd_handler.sh --release
```

```bash
earlyws firecracker-eval \
  --config firecracker_eval/config.yaml \
  --modes baseline_ready,static_prewarm \
  --trials 5
```

To exercise both page-level prototypes, include `static_page_prewarm` and `static_uffd_page_prewarm`:

```bash
earlyws firecracker-eval \
  --config firecracker_eval/config.yaml \
  --modes baseline_ready,static_prewarm,static_page_prewarm,static_uffd_page_prewarm \
  --trials 5
```

`static_page_prewarm` first performs the same guest-side static prewarm as `static_prewarm`, writes a guest page manifest beside the snapshot, then reads predicted `mem_file` page offsets before resume. If the guest kernel hides PFNs in `/proc/self/pagemap`, the manifest is still emitted but page offsets remain unresolved and the host preload reads zero pages.

`static_uffd_page_prewarm` uses the same page manifest but asks Firecracker to restore with the `Uffd` memory backend. The handler must remain alive for the whole restored VM lifetime, because any page not preloaded is still served on demand by the handler.

Expected outputs:

```text
results/firecracker_eval_summary.json
results/firecracker_eval_summary.md
```

Interpret baseline vs static prewarm as a local snapshot/restore proxy comparison, not as evidence of confidential restore behavior.
