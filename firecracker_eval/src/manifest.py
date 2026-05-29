from __future__ import annotations

import json
from pathlib import Path
from typing import Any


BUILTIN_EXTERNALS = {
    "bool",
    "bytes",
    "dict",
    "float",
    "int",
    "len",
    "list",
    "open",
    "print",
    "range",
    "set",
    "str",
    "tuple",
}

KNOWN_MODULE_ROOTS = {
    "base64",
    "boto3",
    "botocore",
    "chameleon",
    "cv2",
    "datetime",
    "gzip",
    "jmespath",
    "json",
    "minio",
    "numpy",
    "os",
    "PIL",
    "pickle",
    "requests",
    "s3transfer",
    "time",
    "torch",
    "urllib",
    "uuid",
}

OUTPUT_PREFIXES = (
    "external:requests.post",
    "external:boto3.s3.Client.put_object",
    "external:boto3.s3.Client.upload_file",
    "external:send_output",
    "external:respond",
    "external:flask.Response",
    "external:azure.functions.HttpResponse",
)

BOTO3_CLIENT_MODULES = {
    "boto3",
    "botocore",
    "botocore.auth",
    "botocore.awsrequest",
    "botocore.client",
    "botocore.config",
    "botocore.credentials",
    "botocore.endpoint",
    "botocore.hooks",
    "botocore.httpsession",
    "botocore.loaders",
    "botocore.model",
    "botocore.parsers",
    "botocore.regions",
    "botocore.response",
    "botocore.retryhandler",
    "botocore.serialize",
    "botocore.session",
    "botocore.signers",
    "botocore.utils",
    "botocore.validate",
    "jmespath",
}

BOTO3_S3_READ_MODULES = BOTO3_CLIENT_MODULES | {
    "boto3.s3",
    "boto3.s3.transfer",
    "s3transfer",
    "s3transfer.download",
    "s3transfer.futures",
    "s3transfer.manager",
    "s3transfer.tasks",
    "s3transfer.utils",
}


def analysis_to_manifest(analysis: dict[str, Any], app_root: str) -> dict[str, Any]:
    modules: set[str] = set()
    files: set[str] = set()
    models: set[str] = set()
    urls: set[str] = set()
    s3: set[str] = set()
    excluded: list[str] = []
    unknown: list[str] = []
    notes: list[str] = []
    root = app_root.rstrip("/")
    known_roots = set(KNOWN_MODULE_ROOTS)
    for unit in analysis.get("early_units") or []:
        kind, _, name = str(unit).partition(":")
        if kind == "module" and name and name != "UNKNOWN" and ":" not in name:
            known_roots.add(name.split(".", 1)[0])

    for unit in analysis.get("early_units") or []:
        text = str(unit)
        kind, _, name = text.partition(":")
        if not kind or not name:
            continue
        if text.startswith(OUTPUT_PREFIXES):
            excluded.append(text)
        elif kind == "module":
            if name and name != "UNKNOWN":
                modules.update(_module_unit_candidates(name))
            else:
                unknown.append(text)
        elif kind == "func":
            if name and name != "UNKNOWN" and "." in name:
                modules.add(name.rsplit(".", 1)[0])
            else:
                unknown.append(text)
        elif kind == "file":
            if name == "UNKNOWN":
                unknown.append(text)
            else:
                files.add(_guest_path(root, name))
        elif kind == "model":
            if name == "UNKNOWN":
                unknown.append(text)
            else:
                models.add(_guest_path(root, name))
        elif kind == "url":
            if name == "UNKNOWN":
                unknown.append(text)
            else:
                urls.add(name)
        elif kind == "s3":
            if name == "UNKNOWN":
                unknown.append(text)
            else:
                s3.add(name)
        elif kind == "unknown":
            unknown.append(text)
        elif kind == "external":
            if _looks_output_api(name):
                excluded.append(text)
            else:
                modules.update(_external_module_candidates(name, known_roots))

    return {
        "schema_version": 1,
        "module_code_policy": "import_closure",
        "max_module_code_files": 512,
        "modules": sorted(modules),
        "files": sorted(files),
        "models": sorted(models),
        "urls": sorted(urls),
        "s3": sorted(s3),
        "excluded_units": sorted(set(excluded)),
        "unknown_units": sorted(set(unknown)),
        "notes": notes,
    }


def write_manifest(analysis_path: Path, app_root: str, out: Path) -> dict[str, Any]:
    analysis = json.loads(Path(analysis_path).read_text(encoding="utf-8"))
    manifest = analysis_to_manifest(analysis, app_root)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def manifest_summary(manifest: dict[str, Any]) -> dict[str, int]:
    return {
        "modules": len(manifest.get("modules") or []),
        "files": len(manifest.get("files") or []),
        "models": len(manifest.get("models") or []),
        "urls": len(manifest.get("urls") or []),
        "s3": len(manifest.get("s3") or []),
        "excluded_units": len(manifest.get("excluded_units") or []),
        "unknown_units": len(manifest.get("unknown_units") or []),
    }


def _guest_path(app_root: str, name: str) -> str:
    path = Path(name)
    if path.is_absolute():
        return str(path)
    return f"{app_root}/{name}".replace("//", "/")


def _looks_output_api(name: str) -> bool:
    return name in {
        "requests.post",
        "boto3.s3.Client.put_object",
        "boto3.s3.Client.upload_file",
        "send_output",
        "respond",
        "flask.Response",
        "azure.functions.HttpResponse",
    } or name.endswith(".put_object") or name.endswith(".upload_file")


def _module_unit_candidates(name: str) -> set[str]:
    if not _valid_moduleish_name(name):
        return set()
    parts = name.split(".")
    candidates = {name}
    if len(parts) > 1:
        candidates.add(".".join(parts[:-1]))
    return candidates


def _external_module_candidates(name: str, known_roots: set[str] | None = None) -> set[str]:
    if name == "boto3.client":
        return set(BOTO3_CLIENT_MODULES)
    if name in {"boto3.s3.Client.download_file", "boto3.s3.Client.get_object"}:
        return set(BOTO3_S3_READ_MODULES)
    if not _valid_moduleish_name(name):
        return set()
    raw_parts = [part for part in name.split(".") if part]
    if not raw_parts or raw_parts[0] in BUILTIN_EXTERNALS:
        return set()
    parts: list[str] = []
    for part in raw_parts:
        if part[:1].isupper():
            break
        parts.append(part)
    if len(parts) > 1 and len(parts) == len(raw_parts):
        parts = parts[:-1]
    modules: set[str] = set()
    if not parts:
        return modules
    known_roots = known_roots or KNOWN_MODULE_ROOTS
    if parts[0] not in known_roots:
        return modules
    for index in range(1, len(parts) + 1):
        modules.add(".".join(parts[:index]))
    return modules


def _valid_moduleish_name(name: str) -> bool:
    if not name or ":" in name:
        return False
    parts = name.split(".")
    return all(part.isidentifier() for part in parts)
