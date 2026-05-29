from firecracker_eval.src.manifest import analysis_to_manifest


def test_manifest_excludes_output_apis():
    manifest = analysis_to_manifest(
        {
            "early_units": [
                "module:json",
                "file:data/model.pkl",
                "external:send_output",
                "external:requests.post",
            ]
        },
        "/srv/app",
    )
    assert manifest["modules"] == ["json"]
    assert manifest["module_code_policy"] == "import_closure"
    assert manifest["files"] == ["/srv/app/data/model.pkl"]
    assert "external:send_output" in manifest["excluded_units"]
    assert "external:requests.post" in manifest["excluded_units"]


def test_manifest_maps_file_and_model_units_to_guest_paths():
    manifest = analysis_to_manifest(
        {"early_units": ["file:data/input.jpg", "model:models/resnet.pkl"]},
        "/srv/app",
    )
    assert manifest["files"] == ["/srv/app/data/input.jpg"]
    assert manifest["models"] == ["/srv/app/models/resnet.pkl"]


def test_manifest_preserves_unknown_units():
    manifest = analysis_to_manifest(
        {"early_units": ["file:UNKNOWN", "model:UNKNOWN", "unknown:eval"]},
        "/srv/app",
    )
    assert manifest["unknown_units"] == ["file:UNKNOWN", "model:UNKNOWN", "unknown:eval"]


def test_manifest_maps_function_and_external_units_to_modules():
    manifest = analysis_to_manifest(
        {
            "early_units": [
                "func:execute.handler",
                "external:boto3.client",
                "external:boto3.s3.Client.download_file",
                "external:boto3.s3.Client.upload_file",
            ]
        },
        "/srv/app",
    )

    assert "execute" in manifest["modules"]
    assert "boto3" in manifest["modules"]
    assert "boto3.s3" in manifest["modules"]
    assert "botocore.client" in manifest["modules"]
    assert "s3transfer.download" in manifest["modules"]
    assert "external:boto3.s3.Client.upload_file" in manifest["excluded_units"]
