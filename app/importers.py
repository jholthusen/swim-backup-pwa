"""JSON and CSV swim meet importers."""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass
from typing import Any

from app.time_utils import infer_distance_m


@dataclass
class ImportedMeet:
    meet_name: str | None
    meet_date: str | None
    venue: str | None
    default_lanes: int | None
    events: list[dict[str, Any]]


def _parse_optional_int(value: Any, field_name: str, min_val: int, max_val: int) -> int | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    # Allow strings like "100m" or "200 m" for distance
    match = re.match(r"^(\d+)(?:\s*m)?$", text, flags=re.IGNORECASE)
    if not match:
        raise ValueError(f"Invalid integer for {field_name}: '{text}'.")
    parsed = int(match.group(1))
    if parsed < min_val or parsed > max_val:
        raise ValueError(f"{field_name} ({parsed}) must be between {min_val} and {max_val}.")
    return parsed


def _normalize_event_dict(raw: dict[str, Any], index: int) -> dict[str, Any]:
    lowered = {str(k).strip().lower().replace(" ", "_"): v for k, v in raw.items() if k is not None}

    raw_num = (
        lowered.get("event_number")
        or lowered.get("event_no")
        or lowered.get("event_id")
        or lowered.get("event")
        or lowered.get("number")
        or lowered.get("no")
        or lowered.get("wk")
        or lowered.get("wettkampf")
    )
    raw_name = (
        lowered.get("event_name")
        or lowered.get("name")
        or lowered.get("title")
        or lowered.get("description")
        or lowered.get("bezeichnung")
    )
    raw_heats = (
        lowered.get("heats")
        or lowered.get("heat_count")
        or lowered.get("num_heats")
        or lowered.get("laeufe")
        or lowered.get("läufe")
    )
    raw_lanes = (
        lowered.get("lanes")
        or lowered.get("lane_count")
        or lowered.get("bahnen")
    )
    raw_distance = (
        lowered.get("distance_m")
        or lowered.get("distance")
        or lowered.get("distanz")
        or lowered.get("strecke")
    )

    event_number = _parse_optional_int(raw_num, f"row {index} event_number", 1, 9999)
    if event_number is None:
        raise ValueError(f"Row {index}: missing required 'event_number'.")

    event_name = str(raw_name).strip() if raw_name is not None else ""
    if not event_name:
        raise ValueError(f"Row {index} (Event {event_number}): missing required 'event_name'.")

    heats = _parse_optional_int(raw_heats, f"Event {event_number} heats", 1, 200) or 1
    lanes = _parse_optional_int(raw_lanes, f"Event {event_number} lanes", 1, 12)
    distance_m = _parse_optional_int(raw_distance, f"Event {event_number} distance_m", 25, 10000)

    # Infer distance from event name (e.g. "Men 200m Freestyle", "4x100m Relay") if not explicitly supplied
    if distance_m is None:
        distance_m = infer_distance_m(event_name)

    return {
        "event_number": event_number,
        "event_name": event_name,
        "heats": heats,
        "lanes": lanes,
        "distance_m": distance_m,
    }


def parse_meet_json(content: str) -> ImportedMeet:
    """Parse a swim meet JSON payload (object with ``events`` or array of events)."""
    try:
        payload = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON file: {exc.msg} (line {exc.lineno}).") from exc

    meet_name: str | None = None
    meet_date: str | None = None
    venue: str | None = None
    default_lanes: int | None = None

    if isinstance(payload, list):
        raw_events = payload
    elif isinstance(payload, dict):
        meet_name = (
            str(payload.get("meet_name") or payload.get("name") or "").strip() or None
        )
        meet_date = (
            str(payload.get("meet_date") or payload.get("date") or "").strip()
            if ("meet_date" in payload or "date" in payload)
            else None
        )
        venue = (
            str(payload.get("venue") or payload.get("location") or "").strip()
            if ("venue" in payload or "location" in payload)
            else None
        )
        raw_default_lanes = payload.get("default_lanes") or payload.get("lanes")
        default_lanes = _parse_optional_int(raw_default_lanes, "default_lanes", 1, 12)
        raw_events = payload.get("events")
        if not isinstance(raw_events, list):
            raise ValueError("JSON object must contain an 'events' array.")
    else:
        raise ValueError("JSON root must be an object or an array of events.")

    if not raw_events:
        raise ValueError("Meet file contains no events.")

    events: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_events, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Event item #{idx} must be a JSON object.")
        events.append(_normalize_event_dict(item, idx))

    return ImportedMeet(
        meet_name=meet_name,
        meet_date=meet_date,
        venue=venue,
        default_lanes=default_lanes,
        events=events,
    )


def parse_meet_csv(content: str) -> ImportedMeet:
    """Parse a swim meet CSV file (supports comma or semicolon delimiters)."""
    # Strip UTF-8 BOM if present
    cleaned = content.lstrip("\ufeff").strip()
    if not cleaned:
        raise ValueError("CSV file is empty.")

    sample = cleaned[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        delimiter = dialect.delimiter
    except csv.Error:
        first_line = cleaned.splitlines()[0]
        delimiter = ";" if first_line.count(";") > first_line.count(",") else ","

    reader = csv.DictReader(io.StringIO(cleaned), delimiter=delimiter)
    if not reader.fieldnames:
        raise ValueError("CSV file is missing a header row.")

    events: list[dict[str, Any]] = []
    meet_name: str | None = None
    meet_date: str | None = None
    venue: str | None = None
    default_lanes: int | None = None

    for idx, row in enumerate(reader, start=2):
        # Skip completely blank rows
        if not any((v or "").strip() for v in row.values()):
            continue

        lowered = {str(k).strip().lower().replace(" ", "_"): (v or "").strip() for k, v in row.items() if k is not None}
        if meet_name is None and lowered.get("meet_name"):
            meet_name = lowered["meet_name"]
        if meet_date is None and (lowered.get("meet_date") or lowered.get("date")):
            meet_date = lowered.get("meet_date") or lowered.get("date")
        if venue is None and (lowered.get("venue") or lowered.get("location")):
            venue = lowered.get("venue") or lowered.get("location")
        if default_lanes is None and lowered.get("default_lanes"):
            default_lanes = _parse_optional_int(lowered["default_lanes"], "default_lanes", 1, 12)

        events.append(_normalize_event_dict(row, idx))

    if not events:
        raise ValueError("CSV file contains no event rows.")

    return ImportedMeet(
        meet_name=meet_name,
        meet_date=meet_date,
        venue=venue,
        default_lanes=default_lanes,
        events=events,
    )


def parse_meet_file(filename: str, raw_bytes: bytes) -> ImportedMeet:
    """Decode and parse an uploaded JSON or CSV swim meet file."""
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("latin-1")

    lower_name = (filename or "").lower()
    stripped = text.lstrip()

    if lower_name.endswith(".json") or stripped.startswith("{") or stripped.startswith("["):
        return parse_meet_json(text)
    if lower_name.endswith(".csv") or lower_name.endswith(".txt"):
        return parse_meet_csv(text)

    raise ValueError("Unsupported file type. Please upload a .json or .csv file.")
