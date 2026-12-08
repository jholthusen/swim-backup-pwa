"""Swim time parsing, validation, and formatting utilities.

Supports both raw numeric-keypad entry (e.g. ``2485`` -> ``24.85``,
``10452`` -> ``1:04.52``) and formatted swim times (e.g. ``1:04.52``,
``24.85``, ``1:04,52``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

FORMATTED_MIN_SEC_RE = re.compile(
    r"^(?P<minutes>\d{1,2}):(?P<seconds>\d{1,2})(?:[.,](?P<centis>\d{1,2}))?$"
)
FORMATTED_SEC_RE = re.compile(
    r"^(?P<seconds>\d{1,2})[.,](?P<centis>\d{1,2})$"
)
RAW_DIGITS_RE = re.compile(r"^\d{3,6}$")
RELAY_DISTANCE_RE = re.compile(r"\b(\d{1,2})\s*[x×]\s*(\d{2,4})\s*m\b", flags=re.IGNORECASE)
SINGLE_DISTANCE_RE = re.compile(r"\b(\d{2,4})\s*m\b", flags=re.IGNORECASE)
MIN_SPLIT_100M_DISTANCE_M = 200


def infer_distance_m(event_name: str | None) -> int | None:
    """Infer total race distance in meters from an event name (e.g. '200m', '4x100m')."""
    text = (event_name or "").strip()
    if not text:
        return None
    relay = RELAY_DISTANCE_RE.search(text)
    if relay:
        total = int(relay.group(1)) * int(relay.group(2))
        if 25 <= total <= 10000:
            return total
    single = SINGLE_DISTANCE_RE.search(text)
    if single:
        dist = int(single.group(1))
        if 25 <= dist <= 10000:
            return dist
    return None


def supports_100m_split(distance_m: int | None, event_name: str | None = None) -> bool:
    """Return True only for events of 200m or longer."""
    resolved = distance_m if distance_m is not None else infer_distance_m(event_name)
    return resolved is not None and resolved >= MIN_SPLIT_100M_DISTANCE_M


@dataclass(frozen=True)
class ParsedSwimTime:
    display: str
    centiseconds: int


def format_centiseconds(centiseconds: int) -> str:
    """Format an integer number of centiseconds as ``SS.cc`` or ``M:SS.cc``."""
    if centiseconds < 0:
        raise ValueError("Time cannot be negative.")
    total_seconds, cs = divmod(centiseconds, 100)
    minutes, seconds = divmod(total_seconds, 60)
    if minutes > 0:
        return f"{minutes}:{seconds:02d}.{cs:02d}"
    return f"{seconds}.{cs:02d}"


def _pad_centis(raw: str | None) -> int:
    if not raw:
        return 0
    if len(raw) == 1:
        return int(raw) * 10
    return int(raw)


def parse_swim_time(raw_value: str) -> ParsedSwimTime:
    """Parse a swim time string entered via numeric keyboard or standard notation.

    Examples:
        - ``"2485"`` -> ``ParsedSwimTime("24.85", 2485)``
        - ``"10452"`` -> ``ParsedSwimTime("1:04.52", 6452)``
        - ``"123456"`` -> ``ParsedSwimTime("12:34.56", 75456)``
        - ``"1:04.52"`` -> ``ParsedSwimTime("1:04.52", 6452)``
        - ``"24,85"`` -> ``ParsedSwimTime("24.85", 2485)``
    """
    if raw_value is None:
        raise ValueError("Time value is required.")

    cleaned = raw_value.strip().replace(" ", "")
    if not cleaned:
        raise ValueError("Time value is required.")

    # 1. Explicit M:SS.cc or M:SS format
    match = FORMATTED_MIN_SEC_RE.match(cleaned)
    if match:
        minutes = int(match.group("minutes"))
        seconds = int(match.group("seconds"))
        centis = _pad_centis(match.group("centis"))
        if seconds >= 60:
            raise ValueError(f"Seconds must be between 00 and 59 (got {seconds:02d}).")
        total_cs = (minutes * 60 + seconds) * 100 + centis
        if total_cs <= 0:
            raise ValueError("Time must be greater than 0.00.")
        return ParsedSwimTime(display=format_centiseconds(total_cs), centiseconds=total_cs)

    # 2. Explicit SS.cc or SS,cc format
    match = FORMATTED_SEC_RE.match(cleaned)
    if match:
        seconds = int(match.group("seconds"))
        centis = _pad_centis(match.group("centis"))
        if seconds >= 60:
            raise ValueError(f"Seconds must be between 00 and 59 (got {seconds:02d}).")
        total_cs = seconds * 100 + centis
        if total_cs <= 0:
            raise ValueError("Time must be greater than 0.00.")
        return ParsedSwimTime(display=format_centiseconds(total_cs), centiseconds=total_cs)

    # 3. Pure digits from mobile numeric keypad (right-aligned MMSScc)
    if RAW_DIGITS_RE.match(cleaned):
        padded = cleaned.zfill(6)
        minutes = int(padded[0:2])
        seconds = int(padded[2:4])
        centis = int(padded[4:6])
        if seconds >= 60:
            raise ValueError(f"Seconds must be between 00 and 59 (got {seconds:02d}).")
        total_cs = (minutes * 60 + seconds) * 100 + centis
        if total_cs <= 0:
            raise ValueError("Time must be greater than 0.00.")
        return ParsedSwimTime(display=format_centiseconds(total_cs), centiseconds=total_cs)

    raise ValueError(
        "Invalid time format. Type digits like 2485 (24.85) or 10452 (1:04.52)."
    )
