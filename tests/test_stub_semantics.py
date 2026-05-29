from pathlib import Path

from earlyws.early_analysis import analyze_source
from earlyws.stubs import StubDB


def analyze(path: str, entry: str):
    return analyze_source(Path(path), entry, StubDB.load(Path("stubs.yaml")))


def test_open_string_resource():
    result = analyze("benchmarks/crafted/direct_chain.py", "direct_chain.handler")
    assert "file:model.pkl" in {str(unit) for unit in result.early_units}
    assert "external:builtins.open" in {str(unit) for unit in result.early_units}


def test_torch_load_model_resource():
    result = analyze("benchmarks/crafted/string_model_path.py", "string_model_path.handler")
    assert "model:models/resnet.pkl" in {str(unit) for unit in result.early_units}
    assert "external:torch.load" in {str(unit) for unit in result.early_units}


def test_send_output_is_output_boundary():
    result = analyze("benchmarks/crafted/output_boundary.py", "output_boundary.handler")
    units = {str(unit) for unit in result.early_units}
    assert "external:send_output" in units
    assert "file:late.txt" not in units


def test_boto3_s3_object_model():
    result = analyze("benchmarks/crafted/boto3_s3_stub.py", "boto3_s3_stub.handler")
    units = {str(unit) for unit in result.early_units}
    assert "external:boto3.s3.Client.get_object" in units
    assert "s3:mybucket/input.txt" in units


def test_boto3_download_file_positional_args(tmp_path):
    app = tmp_path / "app.py"
    app.write_text(
        """
import boto3

s3 = boto3.client("s3")

def handler(req):
    s3.download_file("images", "image.jpg", "/tmp/image.jpg")
    return "ok"
""",
        encoding="utf-8",
    )

    result = analyze(str(app), "app.handler")
    units = {str(unit) for unit in result.early_units}
    assert "external:boto3.s3.Client.download_file" in units
    assert "s3:images/image.jpg" in units


def test_cofunc_storage_global_client_stub(tmp_path):
    app = tmp_path / "app.py"
    storage = tmp_path / "storage.py"
    app.write_text(
        """
import storage

client = storage.storage.get_instance()

def handler(event):
    data = client.download_stream("input", "image.jpg")
    client.upload_stream("output", "image.jpg", data)
""",
        encoding="utf-8",
    )
    storage.write_text(
        """
class storage:
    def get_instance():
        return storage()
""",
        encoding="utf-8",
    )

    result = analyze(str(tmp_path), "app.handler")
    units = {str(unit) for unit in result.early_units}
    assert "external:cofunc.storage.Client.download_stream" in units
    assert "s3:input/image.jpg" in units
    assert "external:cofunc.storage.Client.upload_stream" in units
