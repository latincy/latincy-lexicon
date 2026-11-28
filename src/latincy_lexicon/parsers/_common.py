"""Helpers shared by the Whitaker's Words parsers."""

from __future__ import annotations

from enum import Enum
from typing import TypeVar

from latincy_lexicon.enums import PartOfSpeech

E = TypeVar("E", bound=Enum)


def safe_enum(enum_cls: type[E], value: str, default: E | None = None) -> E | None:
    """``enum_cls(value.strip())``, or *default* if empty or not a member."""
    value = value.strip()
    if not value:
        return default
    try:
        return enum_cls(value)
    except ValueError:
        return default


def safe_pos(value: str) -> PartOfSpeech:
    """WW part-of-speech code → ``PartOfSpeech``; unknown → ``PartOfSpeech.X``."""
    return safe_enum(PartOfSpeech, value, PartOfSpeech.X)
