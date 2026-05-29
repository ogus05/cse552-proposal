from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class StubAction:
    name: str
    kind: str
    output: bool = False
    path_arg: int | None = None
    url_arg: int | None = None
    service_arg: int | None = None
    receiver_is_path: bool = False
    bucket_kw: str | None = None
    key_kw: str | None = None
    bucket_arg: int | None = None
    key_arg: int | None = None
    returns: str | None = None
    returns_by_string: dict[str, str] = field(default_factory=dict)


@dataclass
class StubDB:
    output_apis: set[str] = field(default_factory=set)
    resource_apis: dict[str, StubAction] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path | None = None, extra_output_apis: list[str] | None = None) -> "StubDB":
        data: dict[str, Any] = {}
        if path is not None and Path(path).exists():
            data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}

        output_apis = set(data.get("output_apis") or [])
        output_apis.update(extra_output_apis or [])
        resource_apis: dict[str, StubAction] = {}
        for name, raw in (data.get("resource_apis") or {}).items():
            raw = dict(raw or {})
            resource_apis[name] = StubAction(
                name=name,
                kind=raw.get("kind", "external_call"),
                output=bool(raw.get("output", False)) or name in output_apis,
                path_arg=raw.get("path_arg"),
                url_arg=raw.get("url_arg"),
                service_arg=raw.get("service_arg"),
                receiver_is_path=bool(raw.get("receiver_is_path", False)),
                bucket_kw=raw.get("bucket_kw"),
                key_kw=raw.get("key_kw"),
                bucket_arg=raw.get("bucket_arg"),
                key_arg=raw.get("key_arg"),
                returns=raw.get("returns"),
                returns_by_string=dict(raw.get("returns_by_string") or {}),
            )
        return cls(output_apis=output_apis, resource_apis=resource_apis)

    def classify_call(self, canonical_name: str) -> StubAction | None:
        if canonical_name in self.resource_apis:
            return self.resource_apis[canonical_name]
        if canonical_name in self.output_apis or canonical_name.split(".")[-1] in self.output_apis:
            return StubAction(canonical_name, "output", output=True)
        return None

    def is_output(self, canonical_name: str) -> bool:
        action = self.classify_call(canonical_name)
        return bool(action and action.output)
