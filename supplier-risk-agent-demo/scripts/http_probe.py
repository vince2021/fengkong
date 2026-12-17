"""Bounded response reading for customer HTTPS metadata probes."""
from __future__ import annotations

from typing import Any


def read_probe_response(response: Any) -> bytes:
    limit = 64 * 1024
    body = response.read(limit + 1)
    remaining = getattr(response, "length", None)
    if len(body) > limit or (remaining is not None and remaining != 0):
        raise ValueError("probe response incomplete or too large")
    return body
