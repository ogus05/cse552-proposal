# Agent Implementation Task: Firecracker Source-Tree Based Secondary Evaluation

## Goal

Extend the existing `earlyws` project so the Firecracker secondary evaluation uses a Firecracker repository cloned directly inside the project workspace.

The goal is **not** to modify Firecracker's VMM internals. The goal is to build and run a locally cloned Firecracker binary, then use the existing static analyzer output as a logical prewarm manifest for a non-confidential Firecracker snapshot/restore proxy experiment.

The resulting evaluation should show:

1. `earlyws` predicts logical early working-set units from Python serverless handlers.
2. The predicted units can be converted into a guest-side prewarm manifest.
3. A locally built Firecracker binary can boot a microVM, create snapshots, restore snapshots, and measure whether static prewarm changes restore-time behavior.

Use this as a **secondary case study**, not as the main program-analysis result.

---

## High-level evaluation design

Implement this pipeline:

```text
earlyws analyze
  -> analysis JSON
  -> earlyws manifest
  -> prewarm_manifest.json
  -> boot Firecracker from local source-built binary
  -> wait until guest handler server is ready
  -> optional guest-side prewarm using manifest
  -> pause VM
  -> create full snapshot
  -> start a fresh Firecracker process from the same source-built binary
  -> load snapshot
  -> resume VM
  -> invoke handler
  -> collect latency and Firecracker process page-fault deltas
```

Modes:

```text
baseline_ready:
  Boot VM, wait until handler server is ready, snapshot immediately.

static_prewarm:
  Boot VM, wait until handler server is ready, send static prewarm manifest to guest,
  wait for prewarm completion, snapshot.

oracle_prewarm, optional:
  Use a manually written or dynamic-trace-derived manifest as an upper-bound comparison.
```

Do **not** claim that this implements page-level Firecracker preload. It is static-hint-guided pre-snapshot prewarming.

Do **not** claim confidential execution. This is a non-confidential Firecracker proxy experiment.

---

## Expected repository layout

Assume the user will clone Firecracker directly into the project tree.

Preferred layout:

```text
project-root/
  earlyws/
  benchmarks/
  expected/
  results/
  stubs.yaml
  pyproject.toml
  firecracker/                  # cloned upstream Firecracker repository; do not edit by default
  firecracker_eval/
    README.md
    config.example.yaml
    src/
      __init__.py
      fc_source.py
      api_client.py
      orchestrator.py
      metrics.py
      manifest.py
      guest_packaging.py
    guest/
      earlyws_guest_server.py
      earlyws_prewarm.py
      app_runner.py
    scripts/
      check_host_env.sh
      setup_tap.sh
      teardown_tap.sh
      build_firecracker.sh
      locate_firecracker_binary.sh
      prepare_workspace.sh
      mount_rootfs.sh
      unmount_rootfs.sh
      install_guest_payload.sh
      run_firecracker_eval.sh
    work/
      .gitkeep
```

Add the following to `.gitignore` unless the user explicitly wants to commit Firecracker itself:

```gitignore
/firecracker/
/firecracker_eval/work/
/results/firecracker_*.json
/results/firecracker_*.md
```

The evaluation code must accept both:

```text
--firecracker-src ./firecracker
--firecracker-bin ./firecracker/build/cargo_target/<toolchain>/debug/firecracker
```

If `--firecracker-bin` is omitted, locate the binary under the source tree.

---

## Firecracker source handling

### Implement `firecracker_eval/src/fc_source.py`

Create a small helper module with these responsibilities:

```python
@dataclass
class FirecrackerSource:
    source_dir: Path
    binary_path: Path | None = None
    jailer_path: Path | None = None
    build_profile: str = "debug"
    libc: str = "musl"  # support "musl" and "gnu" if possible
```

Required methods:

```python
validate_source_tree() -> None
```

Checks:

- `source_dir` exists.
- `source_dir/.git` exists, or at least `tools/devtool` exists.
- `tools/devtool` is executable.
- `src/firecracker/swagger/firecracker.yaml` exists if present in this Firecracker version; do not fail if absent, but warn.

```python
git_commit() -> str | None
```

Run:

```bash
git -C <source_dir> rev-parse HEAD
```

Return `None` if unavailable.

```python
git_describe() -> str | None
```

Run:

```bash
git -C <source_dir> describe --tags --always --dirty
```

Return `None` if unavailable.

```python
locate_binary() -> Path
```

Resolution order:

1. Use explicit `binary_path` if provided and executable.
2. Try:

```text
<source_dir>/build/cargo_target/$(uname -m)-unknown-linux-musl/debug/firecracker
<source_dir>/build/cargo_target/$(uname -m)-unknown-linux-gnu/debug/firecracker
<source_dir>/build/cargo_target/$(uname -m)-unknown-linux-musl/release/firecracker
<source_dir>/build/cargo_target/$(uname -m)-unknown-linux-gnu/release/firecracker
```

3. Fallback to recursive search under `<source_dir>/build/cargo_target/**/firecracker`, excluding test files and directories.

Raise a clear error if not found.

```python
version() -> str
```

Run:

```bash
<firecracker-binary> --version
```

Return stdout/stderr trimmed.

```python
binary_sha256() -> str
```

Compute sha256 of the binary.

```python
metadata() -> dict
```

Return:

```json
{
  "firecracker_source_dir": "...",
  "firecracker_binary": "...",
  "firecracker_git_commit": "...",
  "firecracker_git_describe": "...",
  "firecracker_version": "...",
  "firecracker_binary_sha256": "..."
}
```

Store this metadata in every Firecracker evaluation result JSON.

---

## Build scripts

### `firecracker_eval/scripts/build_firecracker.sh`

Create a robust wrapper around the local source tree.

Interface:

```bash
./firecracker_eval/scripts/build_firecracker.sh \
  --src ./firecracker \
  [--libc musl|gnu] \
  [--release]
```

Behavior:

1. Validate that `<src>/tools/devtool` exists.
2. Check Docker availability:

```bash
docker info >/dev/null 2>&1
```

If it fails, print a clear message:

```text
Docker is required to build Firecracker with tools/devtool.
Start Docker or add the user to the docker group, then rerun.
```

3. Build commands:

Default musl debug:

```bash
cd "$SRC"
./tools/devtool build
```

GNU debug:

```bash
cd "$SRC"
./tools/devtool build -l gnu
```

If `./tools/devtool build` fails due to permissions, the script may suggest:

```bash
sudo ./tools/devtool build
```

but should not silently rerun under `sudo` unless explicitly configured with `--sudo`.

4. After build, locate `firecracker` and `jailer` binaries using `locate_firecracker_binary.sh`.
5. Print:

```text
Firecracker binary: <path>
Jailer binary: <path or missing>
Git commit: <commit>
Version: <version>
```

Do not copy the binary out of the source tree unless the user passes `--copy-to <path>`.

### `firecracker_eval/scripts/locate_firecracker_binary.sh`

Interface:

```bash
./firecracker_eval/scripts/locate_firecracker_binary.sh --src ./firecracker [--name firecracker|jailer]
```

Print exactly one path to stdout. Return nonzero if missing.

---

## Config file

Create `firecracker_eval/config.example.yaml`:

```yaml
firecracker:
  source_dir: "./firecracker"
  binary_path: null
  jailer_path: null
  api_socket_dir: "./firecracker_eval/work/sockets"
  log_level: "Info"
  use_jailer: false
  enable_pci: false

vm:
  kernel_image_path: "./firecracker_eval/work/vmlinux"
  rootfs_path: "./firecracker_eval/work/rootfs.ext4"
  vcpu_count: 1
  mem_size_mib: 256
  boot_args: "console=ttyS0 reboot=k panic=1 pci=off ip=172.16.0.2::172.16.0.1:255.255.255.252::eth0:off"

network:
  enabled: true
  tap_name: "tap0"
  host_ip: "172.16.0.1"
  guest_ip: "172.16.0.2"
  mask_short: "/30"
  guest_port: 8080

app:
  guest_app_root: "/srv/app"
  guest_earlyws_root: "/srv/earlyws"
  handler: "app.handler"
  invoke_event:
    input: "hello"
  timeout_sec: 30

analysis:
  source: "benchmarks/simplified/ml_inference_stub/app.py"
  entry: "app.handler"
  stubs: "stubs.yaml"
  analysis_json: "results/ml_inference_static.json"
  manifest_json: "results/ml_inference_manifest.json"

snapshots:
  base_dir: "./firecracker_eval/work/snapshots"

trials:
  count: 5
  modes:
    - baseline_ready
    - static_prewarm

metrics:
  collect_proc_faults: true
  collect_latency: true
  result_json: "results/firecracker_eval_summary.json"
  result_md: "results/firecracker_eval_summary.md"
```

All paths should be resolved relative to project root unless absolute.

---

## CLI integration

Extend the project CLI with the following commands or add a separate `python -m firecracker_eval...` CLI. Prefer subcommands under `earlyws` if the current CLI structure is clean.

### `earlyws manifest`

Convert analysis JSON into a safe guest prewarm manifest.

```bash
earlyws manifest \
  --analysis results/ml_inference_static.json \
  --app-root /srv/app \
  --out results/ml_inference_manifest.json
```

Manifest schema:

```json
{
  "schema_version": 1,
  "modules": ["json", "PIL.Image"],
  "files": ["/srv/app/data/model.pkl", "/srv/app/data/labels.txt"],
  "models": ["/srv/app/data/model.pkl"],
  "urls": [],
  "s3": [],
  "excluded_units": ["external:requests.post", "external:send_output"],
  "unknown_units": [],
  "notes": []
}
```

Rules:

- Include safe imports and local files.
- Exclude output APIs and side-effectful writes.
- Exclude `requests.post`, `boto3.put_object`, `send_output`, `respond`, `flask.Response`, and similar output boundaries from prewarming.
- For unknown path strings, keep them in `unknown_units`, not in `files`.
- Resolve benchmark-relative local paths to guest paths using `--app-root`.

### `earlyws firecracker-check`

```bash
earlyws firecracker-check --config firecracker_eval/config.yaml
```

Checks:

- `/dev/kvm` exists and is readable/writable.
- Firecracker source tree exists.
- Firecracker binary exists or can be located.
- `firecracker --version` runs.
- kernel image exists.
- rootfs exists and looks like ext4.
- `curl`, `jq`, `ip`, `iptables` or `nft`, `python3` are available.
- TAP device is absent or matches requested setup.

This command must not modify the host except for temporary files under `work/`.

### `earlyws firecracker-eval`

```bash
earlyws firecracker-eval \
  --config firecracker_eval/config.yaml \
  --modes baseline_ready,static_prewarm \
  --trials 5
```

High-level behavior:

1. Validate Firecracker source and binary.
2. Run `earlyws analyze` if the configured analysis JSON is missing or `--force-analysis` is provided.
3. Run `earlyws manifest` if manifest is missing or `--force-manifest` is provided.
4. For each mode:
   - Start a new Firecracker process with a unique API socket.
   - Configure logger, machine config, boot source, rootfs drive, network interface.
   - Start the VM.
   - Wait until guest server returns `/ready`.
   - For `static_prewarm`, POST manifest to `/prewarm` and wait for completion.
   - Pause VM.
   - Create a full snapshot.
   - Stop the Firecracker process.
   - For each trial, start a fresh Firecracker process, load snapshot before boot, resume, invoke handler, collect metrics, stop process.
5. Write JSON and Markdown summary.

---

## Firecracker API client

Implement `firecracker_eval/src/api_client.py`.

Use `curl --unix-socket` or Python HTTP-over-Unix-socket. If adding a new Python dependency is undesirable, using `subprocess.run(["curl", ...])` is acceptable.

Methods:

```python
put(path: str, payload: dict) -> ApiResponse
patch(path: str, payload: dict) -> ApiResponse
get(path: str) -> ApiResponse
```

Required API operations:

```text
PUT /logger
PUT /machine-config
PUT /boot-source
PUT /drives/rootfs
PUT /network-interfaces/eth0
PUT /actions {"action_type":"InstanceStart"}
PATCH /vm {"state":"Paused"}
PATCH /vm {"state":"Resumed"}
PUT /snapshot/create
PUT /snapshot/load
```

Use the locally cloned Firecracker repository's `src/firecracker/swagger/firecracker.yaml` as a reference if an API field mismatch occurs.

For full snapshot creation, send:

```json
{
  "snapshot_type": "Full",
  "snapshot_path": "/absolute/path/to/snapshot_file",
  "mem_file_path": "/absolute/path/to/mem_file"
}
```

For snapshot load, send a payload compatible with the checked-out Firecracker version. Implement this payload in a small function so it is easy to update if the local Firecracker version differs.

Start with the common `File` memory backend. Do not implement UFFD unless the basic `File` backend experiment already works.

---

## Firecracker process manager

Implement `firecracker_eval/src/orchestrator.py`.

Required behavior:

```python
class FirecrackerProcess:
    def __init__(self, binary: Path, api_socket: Path, log_path: Path, enable_pci: bool = False): ...
    def start(self) -> None: ...
    def wait_for_socket(self, timeout: float) -> None: ...
    def pid(self) -> int: ...
    def stop(self) -> None: ...
```

Start command:

```bash
<firecracker-binary> --api-sock <socket>
```

Optionally add `--enable-pci` if configured.

Do not use jailer initially. Keep the first implementation simple.

For process cleanup:

- Try graceful termination.
- Then kill if still running.
- Remove API socket.
- Preserve logs.

Every VM instance must use unique paths:

```text
work/sockets/<mode>-<trial>.sock
work/logs/<mode>-<trial>.log
work/snapshots/<mode>/snapshot_file
work/snapshots/<mode>/mem_file
```

Use absolute paths when sending paths to Firecracker.

---

## Guest payload

Create `firecracker_eval/guest/earlyws_guest_server.py`.

It should run inside the guest and expose a minimal HTTP server:

```text
GET  /ready
POST /prewarm
POST /invoke
GET  /metrics
```

Avoid Flask unless it is already installed in the rootfs. Prefer Python standard library `http.server`.

### `/ready`

Returns:

```json
{"ready": true, "handler": "app.handler"}
```

### `/prewarm`

Input: prewarm manifest JSON.

Behavior:

1. Import each module in `modules` using `importlib.import_module`.
2. For each path in `files` and `models`, open read-only and read all bytes or touch by page-sized chunks.
3. Do not perform network writes.
4. Do not call handler.
5. Do not call output APIs.
6. Return timing and counts.

Response:

```json
{
  "ok": true,
  "imported": ["json", "PIL.Image"],
  "files_read": [{"path":"/srv/app/data/model.pkl", "bytes":12345}],
  "errors": [],
  "duration_ms": 12.3
}
```

If a module/file fails, record it in `errors` but continue. The response should include enough detail for debugging.

### `/invoke`

Input:

```json
{"event": {...}}
```

Behavior:

1. Load the handler specified by environment variable `EARLYWS_HANDLER`, e.g., `app.handler`.
2. Call it with the event.
3. Measure time from immediately before handler call to immediately after handler return.
4. Return result and timing.

Response:

```json
{
  "ok": true,
  "result": ...,
  "handler_duration_ms": 1.23
}
```

If the handler raises, return `ok:false` and include traceback text.

### `/metrics`

Return guest-side `resource.getrusage(resource.RUSAGE_SELF)` fields if available:

```json
{
  "ru_minflt": 123,
  "ru_majflt": 0,
  "ru_utime": 0.1,
  "ru_stime": 0.02
}
```

Host-side Firecracker process page-fault deltas are still the primary proxy metric.

---

## Rootfs installation scripts

### `firecracker_eval/scripts/mount_rootfs.sh`

Mount rootfs on a loop device:

```bash
sudo mount -o loop "$ROOTFS" "$MOUNT_DIR"
```

Create mount dir if needed.

### `firecracker_eval/scripts/install_guest_payload.sh`

Interface:

```bash
sudo ./firecracker_eval/scripts/install_guest_payload.sh \
  --rootfs ./firecracker_eval/work/rootfs.ext4 \
  --app benchmarks/simplified/ml_inference_stub \
  --handler app.handler
```

Behavior:

1. Mount rootfs.
2. Create:

```text
/srv/earlyws
/srv/app
```

3. Copy guest server files to `/srv/earlyws`.
4. Copy benchmark application files to `/srv/app`.
5. Install or create a simple init script that starts:

```bash
PYTHONPATH=/srv/app EARLYWS_HANDLER=app.handler python3 /srv/earlyws/earlyws_guest_server.py --host 0.0.0.0 --port 8080
```

Implementation options:

- If rootfs uses systemd, add a systemd service.
- If rootfs uses a simple init script, append start command to `/etc/rc.local` or equivalent.
- If uncertain, write a script `/srv/earlyws/start_server.sh` and document that the user must configure it in the rootfs boot path.

Do not assume a specific distro if avoidable. Print clear instructions when automatic service installation is not possible.

4. Unmount rootfs safely.

### `firecracker_eval/scripts/unmount_rootfs.sh`

Unmount and sync.

---

## TAP network scripts

### `firecracker_eval/scripts/setup_tap.sh`

Interface:

```bash
sudo ./firecracker_eval/scripts/setup_tap.sh tap0 172.16.0.1 /30
```

Behavior:

```bash
ip link del "$TAP_DEV" 2>/dev/null || true
ip tuntap add dev "$TAP_DEV" mode tap
ip addr add "${HOST_IP}${MASK_SHORT}" dev "$TAP_DEV"
ip link set dev "$TAP_DEV" up
```

Optionally enable forwarding/NAT only if requested by config:

```bash
echo 1 > /proc/sys/net/ipv4/ip_forward
iptables -P FORWARD ACCEPT
iptables -t nat -A POSTROUTING -o "$HOST_IFACE" -j MASQUERADE
```

For this evaluation, outbound Internet from the guest is not required unless the benchmark explicitly needs it. Prefer local-only experiments.

### `firecracker_eval/scripts/teardown_tap.sh`

Remove TAP device and optionally remove NAT rule.

---

## Metrics

Implement `firecracker_eval/src/metrics.py`.

### Host process page faults

Read `/proc/<pid>/stat` before and after restore/invoke.

Fields of interest:

```text
minflt  = field 10
majflt  = field 12
```

Be careful: `/proc/<pid>/stat` contains the process name in parentheses, so parse by finding the last `)` first.

Metric points:

```text
before_load_snapshot
before_resume
before_invoke
output_done
after_stop
```

Recommended deltas:

```text
load_minflt_delta        = before_resume.minflt - before_load_snapshot.minflt
resume_to_output_minflt  = output_done.minflt - before_resume.minflt
invoke_to_output_minflt  = output_done.minflt - before_invoke.minflt
```

Same for `majflt`.

### Latency

Use `time.monotonic_ns()` on the host.

Record:

```text
process_start_ms
socket_ready_ms
configure_vm_ms
instance_start_ms
ready_wait_ms
prewarm_ms
pause_ms
snapshot_create_ms
load_snapshot_ms
resume_to_ready_or_output_ms
invoke_to_output_ms
```

For snapshot restore trial, main metrics:

```text
snapshot_load_ms
resume_to_output_ms
invoke_to_output_ms
firecracker_minflt_delta_resume_to_output
firecracker_majflt_delta_resume_to_output
output_ok
```

### Result JSON schema

```json
{
  "metadata": {
    "firecracker_source_dir": "...",
    "firecracker_binary": "...",
    "firecracker_git_commit": "...",
    "firecracker_git_describe": "...",
    "firecracker_version": "...",
    "firecracker_binary_sha256": "...",
    "kernel_image_path": "...",
    "rootfs_path": "...",
    "earlyws_version": "..."
  },
  "config": {...},
  "analysis": {
    "analysis_json": "...",
    "manifest_json": "...",
    "manifest_summary": {
      "modules": 3,
      "files": 2,
      "excluded_units": 4,
      "unknown_units": 0
    }
  },
  "modes": {
    "baseline_ready": {
      "snapshot": {
        "snapshot_path": "...",
        "mem_file_path": "...",
        "snapshot_create_ms": 123.4,
        "mem_file_bytes": 268435456
      },
      "trials": [...],
      "summary": {
        "median_resume_to_output_ms": 12.3,
        "median_invoke_to_output_ms": 5.6,
        "median_minflt_delta": 1234,
        "median_majflt_delta": 0,
        "success_rate": 1.0
      }
    },
    "static_prewarm": {...}
  }
}
```

Markdown summary should include:

```text
| mode | median resume->output ms | median invoke->output ms | median minflt delta | median majflt delta | success rate |
```

---

## Safety and correctness restrictions

1. Do not execute user benchmark code during static analysis. The existing analyzer must remain AST-based.
2. The guest server may execute the benchmark only inside the Firecracker guest.
3. Prewarm must not call output APIs.
4. Prewarm must not perform external network writes.
5. Prewarm should be best-effort: failures should be reported, not crash the whole experiment unless configured as fatal.
6. Use the same locally built Firecracker binary for snapshot creation and snapshot restore.
7. Store Firecracker git commit and binary sha256 in results.
8. Use full snapshots first. Do not implement diff snapshots until the basic full snapshot path works.
9. Use `File` memory backend first. Do not implement UFFD initially.
10. Do not modify upstream Firecracker source code unless explicitly asked. If any local patch is required, put it under `firecracker_eval/patches/` and document exactly why.

---

## Tests

Add tests that do not require `/dev/kvm` or an actual Firecracker run.

Required unit tests:

```text
tests/test_firecracker_source.py
  - locate binary with mocked directory tree
  - git metadata handles missing git repo
  - metadata includes expected fields

tests/test_manifest_export.py
  - excludes output APIs
  - maps file/model units to guest paths
  - preserves unknown units

tests/test_proc_stat_parser.py
  - parses /proc/<pid>/stat correctly when process name contains spaces or parentheses

tests/test_config_loading.py
  - loads config.example.yaml
  - resolves paths relative to project root
```

Integration tests requiring `/dev/kvm` should be opt-in only:

```bash
EARLYWS_RUN_FIRECRACKER_TESTS=1 pytest tests/test_firecracker_integration.py
```

Skip by default if:

- `/dev/kvm` is unavailable,
- Firecracker binary is missing,
- kernel/rootfs is missing,
- not running with enough privileges for TAP.

---

## README update

Update `README.md` or add `firecracker_eval/README.md` with these sections:

1. Scope and limitation

```text
This is a non-confidential Firecracker proxy experiment. It does not implement SEV-SNP or Firecracker page-level preloading. It evaluates whether static logical working-set hints can be used to prewarm a microVM before taking a snapshot.
```

2. Clone Firecracker

```bash
git clone https://github.com/firecracker-microvm/firecracker firecracker
cd firecracker
# optional but recommended for reproducibility:
# git checkout <release-tag>
cd ..
```

3. Build Firecracker

```bash
./firecracker_eval/scripts/build_firecracker.sh --src ./firecracker
```

4. Check host environment

```bash
earlyws firecracker-check --config firecracker_eval/config.yaml
```

5. Prepare kernel/rootfs

Explain that the user must provide:

```text
firecracker_eval/work/vmlinux
firecracker_eval/work/rootfs.ext4
```

6. Install guest payload

```bash
sudo ./firecracker_eval/scripts/install_guest_payload.sh \
  --rootfs ./firecracker_eval/work/rootfs.ext4 \
  --app benchmarks/simplified/ml_inference_stub \
  --handler app.handler
```

7. Setup TAP

```bash
sudo ./firecracker_eval/scripts/setup_tap.sh tap0 172.16.0.1 /30
```

8. Run analysis + manifest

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

9. Run Firecracker evaluation

```bash
earlyws firecracker-eval \
  --config firecracker_eval/config.yaml \
  --modes baseline_ready,static_prewarm \
  --trials 5
```

10. Interpret results

Explain that the Firecracker experiment is a secondary case study. The main evaluation remains precision/recall of the static analysis.

---

## Final deliverables

The agent must produce:

```text
firecracker_eval/config.example.yaml
firecracker_eval/README.md
firecracker_eval/src/fc_source.py
firecracker_eval/src/api_client.py
firecracker_eval/src/orchestrator.py
firecracker_eval/src/metrics.py
firecracker_eval/src/manifest.py
firecracker_eval/guest/earlyws_guest_server.py
firecracker_eval/guest/earlyws_prewarm.py
firecracker_eval/scripts/build_firecracker.sh
firecracker_eval/scripts/locate_firecracker_binary.sh
firecracker_eval/scripts/check_host_env.sh
firecracker_eval/scripts/setup_tap.sh
firecracker_eval/scripts/teardown_tap.sh
firecracker_eval/scripts/install_guest_payload.sh
firecracker_eval/scripts/mount_rootfs.sh
firecracker_eval/scripts/unmount_rootfs.sh
CLI extensions:
  earlyws manifest
  earlyws firecracker-check
  earlyws firecracker-eval
Tests:
  tests/test_firecracker_source.py
  tests/test_manifest_export.py
  tests/test_proc_stat_parser.py
  tests/test_config_loading.py
```

The agent must not claim the experiment is confidential, page-level, or SEV-SNP-based.

The agent must keep the program-analysis contribution central: Firecracker is only a secondary evaluation path showing that static logical working-set hints can be connected to a real microVM snapshot/restore workflow.

---

## Acceptance checklist

Before considering the task complete, verify:

```bash
pytest
```

Then, if host prerequisites are available:

```bash
./firecracker_eval/scripts/build_firecracker.sh --src ./firecracker

earlyws firecracker-check --config firecracker_eval/config.yaml

earlyws manifest \
  --analysis results/ml_inference_static.json \
  --app-root /srv/app \
  --out results/ml_inference_manifest.json
```

Optional full run:

```bash
sudo ./firecracker_eval/scripts/setup_tap.sh tap0 172.16.0.1 /30

earlyws firecracker-eval \
  --config firecracker_eval/config.yaml \
  --modes baseline_ready,static_prewarm \
  --trials 3
```

Expected successful result:

```text
results/firecracker_eval_summary.json
results/firecracker_eval_summary.md
```

The Markdown summary should clearly show baseline vs static prewarm metrics.
