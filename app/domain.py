"""Small pure helpers: time, serial numbers and request fingerprints."""
from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any
from zoneinfo import ZoneInfo

UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
SERIAL_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # no I, L, O, U


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime(UTC_FORMAT)


@lru_cache(maxsize=None)
def _zone(name: str) -> ZoneInfo:
    return ZoneInfo(name)


def to_local(utc_timestamp: str, zone: str) -> datetime:
    parsed = datetime.strptime(utc_timestamp, UTC_FORMAT).replace(tzinfo=timezone.utc)
    return parsed.astimezone(_zone(zone))


def local_date(utc_timestamp: str, zone: str) -> str:
    return to_local(utc_timestamp, zone).strftime("%Y-%m-%d")


def local_datetime(utc_timestamp: str, zone: str) -> str:
    return to_local(utc_timestamp, zone).strftime("%Y-%m-%d %H:%M")


def new_serial(tenant_name: str, issued_local_date: str) -> str:
    code = "".join(secrets.choice(SERIAL_ALPHABET) for _ in range(10))
    return f"{tenant_name.upper()}-{issued_local_date[:4]}-{code}"


def fingerprint(payload: Any) -> str:
    """Hash of the whole JSON payload. Key order and whitespace do not matter."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()
