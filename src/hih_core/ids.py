"""Random IDs for HIHs and lessons (common.schema.json: hihId, lessonId)."""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable, Iterable

from . import spec

# Crockford base32, lowercase: digits and letters without i, l, o, u.
ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"
LENGTH = 6


def _random_suffix() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(LENGTH))


def new_id(prefix: str, taken: Iterable[str] | Callable[[str], bool] = (), attempts: int = 100) -> str:
    """New ID `<prefix>-xxxxxx` that is not taken yet."""
    is_taken = taken if callable(taken) else set(taken).__contains__
    for _ in range(attempts):
        candidate = f"{prefix}-{_random_suffix()}"
        if not is_taken(candidate):
            return candidate
    raise RuntimeError(f"no free {prefix} ID found")


def new_hih_id(taken: Iterable[str] | Callable[[str], bool] = ()) -> str:
    return new_id("HIH", taken)


def new_lesson_id(taken: Iterable[str] | Callable[[str], bool] = ()) -> str:
    return new_id("LL", taken)


def is_hih_id(value: str) -> bool:
    return re.fullmatch(spec.pattern("hihId"), value) is not None


def is_adr_id(value: str) -> bool:
    return re.fullmatch(spec.pattern("adrId"), value) is not None


def is_lesson_id(value: str) -> bool:
    return re.fullmatch(spec.pattern("lessonId"), value) is not None
