"""Explicit local filesystem probe; never produces customer acceptance evidence."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import tempfile

from scripts.intake_customer_evidence import AtomicPublicationError, _publish_directory_exclusive


def inspect_publication(parent: Path) -> dict:
    result = {"probe": "atomic_publication", "status": "blocked", "release_authorized": False,
              "customer_environment_verified": False}
    try:
        if not parent.is_absolute() or parent.is_symlink() or not parent.is_dir():
            result["reason_code"] = "publication_parent_invalid"
            return result
        with tempfile.TemporaryDirectory(prefix=".publication-probe-", dir=parent) as temporary:
            root = Path(temporary)
            source, target = root / "source", root / "published"
            source.mkdir()
            (source / "marker").write_text("probe", encoding="ascii")
            _publish_directory_exclusive(source, target)
            if source.exists() or (target / "marker").read_text(encoding="ascii") != "probe":
                result["reason_code"] = "publication_integrity_failed"
                return result
            collision, occupied = root / "collision", root / "occupied"
            collision.mkdir()
            (collision / "marker").write_text("probe", encoding="ascii")
            occupied.mkdir()
            before = occupied.stat()
            try:
                _publish_directory_exclusive(collision, occupied)
            except AtomicPublicationError as error:
                if error.reason_code != "publication_target_exists":
                    raise
            else:
                result["reason_code"] = "publication_overwrite_not_blocked"
                return result
            after = occupied.stat()
            if (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino) or not (collision / "marker").is_file():
                result["reason_code"] = "publication_integrity_failed"
                return result
        result.update(status="configured", reason_code=None)
    except AtomicPublicationError as error:
        result["reason_code"] = error.reason_code
    except (OSError, ValueError):
        result["reason_code"] = "publication_probe_io_failed"
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="显式检查指定目录所在文件系统的原子排他发布能力，不生成客户验收证据")
    parser.add_argument("--parent", type=Path, required=True, help="可写的私有输出父目录绝对路径")
    args = parser.parse_args()
    result = inspect_publication(args.parent)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "configured" else 2


if __name__ == "__main__":
    raise SystemExit(main())
