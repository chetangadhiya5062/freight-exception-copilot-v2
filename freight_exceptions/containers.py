"""ISO 6346 container number validation (owner code + category + serial + check digit)."""

from __future__ import annotations

import re

_LETTER_VALUES: dict[str, int] = {}
_v = 10
for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
    if _v % 11 == 0:  # values that are multiples of 11 are skipped
        _v += 1
    _LETTER_VALUES[_c] = _v
    _v += 1

_PATTERN = re.compile(r"^[A-Z]{3}[UJZ][0-9]{6}[0-9]$")


def check_digit(first10: str) -> int:
    total = 0
    for i, ch in enumerate(first10):
        value = _LETTER_VALUES[ch] if ch.isalpha() else int(ch)
        total += value * (2 ** i)
    return total % 11 % 10


def normalise(container_no: str) -> str:
    return re.sub(r"[\s\-]", "", container_no.upper())


def is_valid(container_no: str) -> bool:
    c = normalise(container_no)
    if not _PATTERN.match(c):
        return False
    return check_digit(c[:10]) == int(c[10])
