"""Sign a customer execution receipt with a caller-provided Ed25519 key.

This helper only seals an already-produced receipt.  It never runs OIDC,
database, backup, object-storage, or runtime probes and refuses to overwrite
the input/output artifact.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path

from scripts.customer_execution_receipt import sign_customer_execution_receipt, verify_customer_execution_receipt


def main() -> int:
    parser = argparse.ArgumentParser(description="为客户 execution receipt 添加 Ed25519 签名；不执行外部探针")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--signing-private-key", default=os.getenv("EVIDENCE_ED25519_PRIVATE_KEY"))
    parser.add_argument("--signing-key-id", default=os.getenv("EVIDENCE_SIGNING_KEY_ID"))
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    try:
        if not args.signing_private_key:
            raise ValueError("缺少 signing private key")
        if not args.signing_key_id:
            raise ValueError("缺少 signing key id")
        receipt = json.loads(args.input.read_text(encoding="utf-8"))
        signed = sign_customer_execution_receipt(
            receipt,
            signing_private_key=args.signing_private_key,
            signing_key_id=args.signing_key_id,
        )
        passed, failures = verify_customer_execution_receipt(signed, target=str(signed.get("target")), now=None)
        if not passed:
            raise ValueError("签名后的 receipt 校验失败：" + "; ".join(failures))
        if args.output.exists():
            raise ValueError("拒绝覆盖已有 signed customer execution receipt")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(signed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"status": "ready", "receipt_hash": signed["receipt_hash"], "signing_key_id": signed["signature"]["key_id"]}, ensure_ascii=False))
        return 0
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError, base64.binascii.Error) as exc:
        print(json.dumps({"status": "blocked", "failures": [str(exc)]}, ensure_ascii=False))
        return 1 if args.strict else 2


if __name__ == "__main__":
    raise SystemExit(main())
