"""Strict JSON decoding shared by evidence and trust directory readers."""
import json
from typing import Any


def read_evidence_json(raw: str | bytes) -> Any:
    """Reject ambiguous objects before projection, hashing or signature verification."""
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise json.JSONDecodeError("duplicate evidence field", "", 0)
            result[key] = value
        return result

    return json.loads(raw, object_pairs_hook=unique)
