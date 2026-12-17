"""Verify that release JSON artifacts do not contain obvious host secrets or paths."""
from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path
import re
from typing import Any


SAFETY_VERSION = "release-artifact-safety-v1"
_SENSITIVE_KEY = re.compile(
    r"(?:access[_-]?token|refresh[_-]?token|client[_-]?secret|password|passwd|private[_-]?key|cookie|authorization|connection[_-]?string)",
    re.IGNORECASE,
)
_ABSOLUTE_PATH = re.compile(r"^(?:/|[A-Za-z]:[\\/])")
_UPLOAD_PATTERN = re.compile(r"[\x00-\x1f\x7f*?\[\]{}!()\\]")


def _load(path: Path, label: str) -> Any:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{label} artifact 不存在或不能是符号链接")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{label} artifact 无法读取：{type(exc).__name__}") from exc


def _walk(value: Any, *, label: str, location: str = "$", failures: list[str]) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            key_text = str(key)
            if _SENSITIVE_KEY.search(key_text):
                failures.append(f"{label}: 敏感字段键 {key_text!r} 位于 {location}")
            # Ed25519 public bytes/signatures can legitimately start with '/'
            # in base64. Only canonical, fixed-length public crypto fields are
            # exempt from the path heuristic, never arbitrary strings/keys.
            if value.get("algorithm") in ("ED25519-SHA256-CANONICAL-JSON", "ED25519") and key_text in {"public_key", "value"} and isinstance(child, str):
                try:
                    raw = base64.b64decode(child, validate=True)
                except ValueError:
                    raw = b""
                if len(raw) == (32 if key_text == "public_key" else 64) and base64.b64encode(raw).decode("ascii") == child:
                    continue
            _walk(child, label=label, location=f"{location}.{key_text}", failures=failures)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _walk(child, label=label, location=f"{location}[{index}]", failures=failures)
    elif isinstance(value, str) and _ABSOLUTE_PATH.match(value.strip()):
        failures.append(f"{label}: 发现绝对路径（位置 {location}）")


def verify_artifacts(artifacts: dict[str, Path]) -> dict[str, Any]:
    failures: list[str] = []
    for label, path in artifacts.items():
        try:
            payload = _load(path, label)
        except ValueError as exc:
            failures.append(str(exc))
            continue
        if not isinstance(payload, dict):
            failures.append(f"{label} artifact 必须是 JSON 对象")
            continue
        _walk(payload, label=label, failures=failures)
    result: dict[str, Any] = {
        "safety_version": SAFETY_VERSION,
        "status": "passed" if not failures else "blocked",
        "artifacts": sorted(artifacts),
        "failures": failures,
        "note": "仅检查发布 JSON 中的明显敏感字段键和绝对路径；不替代客户 DLP、KMS 或人工安全审计。",
    }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="检查发布 JSON artifact 是否包含明显敏感字段键或绝对路径")
    parser.add_argument("--artifact", action="append", default=[], metavar="KIND=PATH")
    parser.add_argument("--workspace-root", type=Path, help="上传目标必须是工作区内的单个普通文件路径")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    try:
        artifacts: dict[str, Path] = {}
        for spec in args.artifact:
            label, separator, raw_spec_path = spec.partition("=")
            label = label.strip()
            raw_path = raw_spec_path.strip()
            if not separator or not label or not raw_path or label in artifacts:
                raise ValueError("--artifact 必须使用唯一 KIND=PATH 格式")
            path = Path(raw_path)
            if args.workspace_root is not None:
                try:
                    within_workspace = path.resolve().is_relative_to(args.workspace_root.resolve())
                except (OSError, RuntimeError):
                    within_workspace = False
                if not within_workspace or _UPLOAD_PATTERN.search(raw_path) or raw_spec_path != raw_path:
                    raise ValueError("上传目标必须是工作区内的单个普通文件路径")
            artifacts[label] = path
        if not artifacts:
            raise ValueError("至少提供一个 --artifact")
        result = verify_artifacts(artifacts)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if not args.strict or result["status"] == "passed" else 1
    except ValueError as exc:
        print(json.dumps({"safety_version": SAFETY_VERSION, "status": "invalid", "failures": [str(exc)]}, ensure_ascii=False, indent=2))
        return 1 if args.strict else 2


if __name__ == "__main__":
    raise SystemExit(main())
