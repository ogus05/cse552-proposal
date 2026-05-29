from pathlib import Path

from firecracker_eval.src.orchestrator import load_config


def test_loads_config_example_and_resolves_paths():
    root = Path.cwd().resolve()
    config = load_config(Path("firecracker_eval/config.example.yaml"), root)
    assert config["firecracker"]["source_dir"] == str(root / "firecracker")
    assert config["vm"]["kernel_image_path"] == str(root / "firecracker_eval/work/vmlinux")
    assert config["analysis"]["source"] == str(root / "benchmarks/simplified/ml_inference_stub/app.py")
    assert config["page_preload"]["uffd_handler_binary"] == str(
        root / "firecracker_eval/uffd_handler/target/release/earlyws-uffd-handler"
    )
