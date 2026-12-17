"""Offline verification for the synthetic roadshow and pilot package."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import zipfile

MANIFEST = "evidence-manifest.json"
UAT = "pilot-business-uat.md"
RECEIPT_VERSION = "roadshow-package-download-v1"
MAX_BYTES = 32 * 1024 * 1024
DIGEST = re.compile(r"[0-9a-f]{64}")
FILENAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]*")


def verify_package(data: bytes, *, package_hash=None, manifest_hash=None, comparison_hash=None) -> dict:
    if len(data) > MAX_BYTES:
        raise ValueError("package_size_invalid")
    actual_package_hash = hashlib.sha256(data).hexdigest()
    if package_hash is not None and package_hash != actual_package_hash:
        raise ValueError("package_hash_mismatch")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        members = archive.infolist()
        names = {item.filename for item in members}
        if len(names) != len(members) or not all(FILENAME.fullmatch(name) for name in names) or not {MANIFEST, UAT} <= names:
            raise ValueError("package_file_set_invalid")
        if sum(item.file_size for item in members) > MAX_BYTES:
            raise ValueError("package_size_invalid")
        manifest = json.loads(archive.read(MANIFEST))
        if not isinstance(manifest, dict) or (
            manifest.get("schema_version"), manifest.get("data_classification"), manifest.get("evidence_level")
        ) != ("sales-demo-pilot-package-v1", "synthetic_demo", "non_supervised"):
            raise ValueError("package_manifest_scope_invalid")
        declared_hash = manifest.pop("manifest_hash", None)
        encoded = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        actual_manifest_hash = hashlib.sha256(encoded).hexdigest()
        if actual_manifest_hash != declared_hash or (manifest_hash is not None and actual_manifest_hash != manifest_hash):
            raise ValueError("package_manifest_hash_mismatch")
        linked = manifest.get("linked_evidence")
        comparison = linked.get("comparison_hash") if isinstance(linked, dict) else None
        if not isinstance(comparison, str) or not DIGEST.fullmatch(comparison):
            raise ValueError("package_comparison_hash_invalid")
        if comparison_hash is not None and comparison != comparison_hash:
            raise ValueError("package_comparison_hash_mismatch")
        files = manifest.get("files")
        if not isinstance(files, list) or not all(
            isinstance(entry, dict) and isinstance(entry.get("path"), str)
            and isinstance(entry.get("sha256"), str) and DIGEST.fullmatch(entry["sha256"])
            for entry in files
        ):
            raise ValueError("package_file_list_invalid")
        paths = {entry["path"] for entry in files}
        if len(paths) != len(files) or paths != names - {MANIFEST}:
            raise ValueError("package_file_set_invalid")
        for entry in files:
            if hashlib.sha256(archive.read(entry["path"])).hexdigest() != entry["sha256"]:
                raise ValueError("package_file_hash_mismatch")
        if archive.read(UAT).decode("utf-8").count("| 待填写 | 未执行 |") != 6:
            raise ValueError("package_uat_template_invalid")
    return {"status": "passed", "data_classification": "synthetic_demo", "file_count": len(files),
            "package_hash": actual_package_hash, "manifest_hash": actual_manifest_hash}


def read_receipt(path: Path) -> dict:
    try:
        with path.open("rb") as source:
            raw = source.read(4097)
        if len(raw) > 4096:
            raise ValueError
        receipt = json.loads(raw)
        if not isinstance(receipt, dict) or set(receipt) != {"schema_version", "filename", "package_hash", "manifest_hash"}:
            raise ValueError
        if receipt["schema_version"] != RECEIPT_VERSION or not isinstance(receipt["filename"], str):
            raise ValueError
        if not all(isinstance(receipt[key], str) and DIGEST.fullmatch(receipt[key])
                   for key in ("package_hash", "manifest_hash")):
            raise ValueError
    except (OSError, ValueError, RecursionError):
        raise ValueError("package_receipt_invalid") from None
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description="离线校验路演与试点资料包")
    parser.add_argument("archive", type=Path)
    for field in ("package", "manifest", "comparison"):
        parser.add_argument(f"--expected-{field}-hash")
    parser.add_argument("--download-receipt", type=Path, help="使用页面另存的下载摘要 JSON")
    args = parser.parse_args()
    try:
        package_hash, manifest_hash = args.expected_package_hash, args.expected_manifest_hash
        if args.download_receipt is not None:
            receipt = read_receipt(args.download_receipt)
            for supplied, field in ((package_hash, "package_hash"), (manifest_hash, "manifest_hash")):
                if supplied is not None and supplied != receipt[field]:
                    raise ValueError("package_receipt_hash_conflict")
            package_hash, manifest_hash = receipt["package_hash"], receipt["manifest_hash"]
        with args.archive.open("rb") as source:
            result = verify_package(source.read(MAX_BYTES + 1), package_hash=package_hash,
                                    manifest_hash=manifest_hash, comparison_hash=args.expected_comparison_hash)
    except (OSError, zipfile.BadZipFile, RuntimeError, UnicodeError, json.JSONDecodeError, RecursionError):
        result = {"status": "failed", "reason_code": "package_unreadable"}
    except ValueError as error:
        code = str(error)
        result = {"status": "failed", "reason_code": code if re.fullmatch(r"package_[a-z_]+", code) else "package_unreadable"}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
