from __future__ import annotations

import io
import sys
from pathlib import Path


TOOLS = Path(__file__).resolve().parents[1] / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import compare_cofunc_minio as cofunc


class FakeS3Client:
    def __init__(self) -> None:
        self.get_calls = 0
        self.download_calls = 0

    def get_object(self, *args, **kwargs):
        self.get_calls += 1
        return {"Body": io.BytesIO(b"minio")}

    def download_file(self, bucket, key, filename, *args, **kwargs):
        self.download_calls += 1
        Path(filename).write_bytes(b"downloaded")


def reset_cache_state() -> None:
    cofunc.EARLYWS_RESOURCE_CACHE.clear()
    cofunc.earlyws_page_cache.clear_page_cache()
    for key in cofunc.EARLYWS_RESOURCE_COUNTERS:
        cofunc.EARLYWS_RESOURCE_COUNTERS[key] = 0
    cofunc.EARLYWS_PHASE = "invoke"


def test_static_only_does_not_use_event_keys_for_unknown_s3() -> None:
    event = {"input_bucket": "input", "object_key": "sample.txt"}

    assert cofunc.s3_pairs_from_unit_or_event("UNKNOWN", event, "static-only") == []
    assert cofunc.s3_pairs_from_unit_or_event("UNKNOWN", event, "sample-input") == [("input", "sample.txt")]
    assert cofunc.s3_pairs_from_unit_or_event("UNKNOWN", event, "event-aware") == [("input", "sample.txt")]


def test_sample_mismatch_rewrites_only_input_object_key() -> None:
    event = {
        "input_bucket": "input",
        "object_key": "sample.jpg",
        "model_bucket": "input",
        "model_object_key": "model.xml",
    }

    prewarm_event, mappings = cofunc.make_sample_mismatch_event(event)

    assert prewarm_event["object_key"] == "earlyws_fake__sample.jpg"
    assert prewarm_event["model_object_key"] == "model.xml"
    assert mappings == [("input", "sample.jpg", "earlyws_fake__sample.jpg")]
    assert cofunc.param_s3_pairs(prewarm_event) == [
        ("input", "earlyws_fake__sample.jpg"),
        ("input", "model.xml"),
    ]


def test_boto3_download_file_uses_resource_cache(tmp_path: Path) -> None:
    reset_cache_state()
    cofunc.cache_store("input", "sample.txt", b"cached")
    fake = FakeS3Client()
    proxy = cofunc.Boto3S3ResourceCacheProxy(fake)
    out = tmp_path / "sample.txt"

    proxy.download_file("input", "sample.txt", str(out))

    assert out.read_bytes() == b"cached"
    assert fake.download_calls == 0
    assert cofunc.EARLYWS_RESOURCE_COUNTERS["invoke_resource_cache_hits"] == 1
    assert cofunc.EARLYWS_RESOURCE_COUNTERS["invoke_minio_gets"] == 0
    assert cofunc.EARLYWS_RESOURCE_COUNTERS["invoke_bytes_from_cache"] == 6


def test_boto3_get_object_miss_records_minio_get_and_populates_cache() -> None:
    reset_cache_state()
    fake = FakeS3Client()
    proxy = cofunc.Boto3S3ResourceCacheProxy(fake)

    response = proxy.get_object(Bucket="input", Key="sample.txt")

    assert response["Body"].read() == b"minio"
    assert fake.get_calls == 1
    assert cofunc.EARLYWS_RESOURCE_CACHE[("input", "sample.txt")] == b"minio"
    assert cofunc.EARLYWS_RESOURCE_COUNTERS["invoke_resource_cache_misses"] == 1
    assert cofunc.EARLYWS_RESOURCE_COUNTERS["invoke_minio_gets"] == 1
    assert cofunc.EARLYWS_RESOURCE_COUNTERS["invoke_bytes_from_minio"] == 5


def test_prewarm_cache_store_records_resident_pages() -> None:
    reset_cache_state()
    cofunc.EARLYWS_PHASE = "prewarm"

    cofunc.cache_store("input", "sample.txt", b"x" * 8192)
    snapshot = cofunc.resource_counter_snapshot()

    assert snapshot["prewarm_page_records"] == 1
    assert snapshot["prewarm_page_count"] >= 2
    assert snapshot["prewarm_page_bytes"] == 8192
