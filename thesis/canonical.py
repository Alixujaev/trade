"""thesis/canonical.py: canonical serialization and SHA-256 for thesis-contract objects.

Canonicalization rules (v1):
1. Output is UTF-8 JSON with sorted object keys, separators "," and ":", no whitespace, ensure_ascii=False.
2. Dataclasses become objects of their fields (field order is irrelevant because keys are sorted).
3. Enums become their value. Strings are Unicode NFC-normalized.
4. Every non-bool number is emitted as a float in Python's shortest round-trip repr (locale independent), so 100,
   100.0 and 1e2 serialize identically; -0.0 becomes 0.0; NaN and infinities are rejected (ValueError).
5. Booleans stay JSON booleans (never numbers). None becomes null.
6. datetimes must be timezone-aware and are emitted in UTC as "YYYY-MM-DDTHH:MM:SS.ffffffZ"; naive datetimes are
   rejected. dates are emitted as "YYYY-MM-DD".
7. Sequences keep their order (bars are chronological by contract), except Thesis.evidence, which is an unordered
   set of facts and is sorted by each item's canonical bytes.
8. Any other type is rejected (TypeError), so nothing is serialized through an implicit str().
"""

from __future__ import annotations

from dataclasses import fields, is_dataclass
from datetime import date, datetime, timezone
from enum import Enum
import hashlib
import json
import math
import unicodedata
from typing import Any

from thesis.model import Thesis

_UNORDERED = {(Thesis, "evidence")}


def _norm(obj: Any) -> Any:
    if obj is None or isinstance(obj, bool):
        return obj
    if isinstance(obj, Enum):
        return _norm(obj.value)
    if isinstance(obj, str):
        return unicodedata.normalize("NFC", obj)
    if isinstance(obj, (int, float)):
        f = float(obj)
        if not math.isfinite(f):
            raise ValueError(f"non-finite number cannot be serialized: {obj!r}")
        return 0.0 if f == 0.0 else f
    if isinstance(obj, datetime):
        if obj.tzinfo is None or obj.utcoffset() is None:
            raise ValueError(f"naive datetime cannot be serialized: {obj!r}")
        return obj.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    if isinstance(obj, date):
        return obj.isoformat()
    if is_dataclass(obj) and not isinstance(obj, type):
        out = {}
        for f in fields(obj):
            v = _norm(getattr(obj, f.name))
            if (type(obj), f.name) in _UNORDERED:
                v = sorted(v, key=_dumps)
            out[f.name] = v
        return out
    if isinstance(obj, dict):
        if not all(isinstance(k, str) for k in obj):
            raise TypeError("canonical objects must have string keys")
        return {unicodedata.normalize("NFC", k): _norm(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_norm(v) for v in obj]
    raise TypeError(f"type {type(obj).__name__} is not canonically serializable")


def _dumps(normed: Any) -> str:
    return json.dumps(normed, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def canonical_bytes(obj: Any) -> bytes:
    return _dumps(_norm(obj)).encode("utf-8")


def sha256_hex(obj: Any) -> str:
    return hashlib.sha256(canonical_bytes(obj)).hexdigest()


def thesis_sha256(thesis: Thesis) -> str:
    return sha256_hex(thesis)
