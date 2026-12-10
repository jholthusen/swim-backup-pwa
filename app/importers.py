"""JSON and CSV swim meet importers.

Supports:
  - JSON meet objects (``{"meet_name": ..., "events": [...]}``) or arrays of events
  - Event-summary CSV files (one row per event)
  - Start-list / entry-level CSV exports (one row per swimmer/lane, e.g. German
    EasyWk / DSV semicolon-delimited exports with ``Wk;WkName;Lauf;Bahn;Gesamtlaenge;Datum``)
"""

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


def _parse_optional_int(
    value: Any,
    field_name: str,
    min_val: int,
    max_val: int,
    *,
    allow_zero_as_none: bool = False,
) -> int | None:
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
    if parsed == 0 and allow_zero_as_none:
        return None
    if parsed < min_val or parsed > max_val:
        raise ValueError(f"{field_name} ({parsed}) must be between {min_val} and {max_val}.")
    return parsed


def _normalize_headers(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        str(k).strip().lower().replace(" ", "_"): v
        for k, v in raw.items()
        if k is not None and str(k).strip() != ""
    }


def _extract_event_fields(
    lowered: dict[str, Any],
    index: int,
    *,
    is_startlist: bool = False,
) -> tuple[dict[str, Any], int | None]:
    raw_num = (
        lowered.get("event_number")
        or lowered.get("event_no")
        or lowered.get("event_id")
        or lowered.get("event")
        or lowered.get("number")
        or lowered.get("no")
        or lowered.get("wk")
        or lowered.get("wknr")
        or lowered.get("wk_nr")
        or lowered.get("wettkampf")
    )
    raw_name = (
        lowered.get("event_name")
        or lowered.get("wkname")
        or lowered.get("wk_name")
        or lowered.get("wettkampfname")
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
        or lowered.get("lauf")
        or lowered.get("heat")
    )
    raw_lanes_count = (
        lowered.get("lanes")
        or lowered.get("lane_count")
        or lowered.get("bahnen")
    )
    raw_entry_lane = lowered.get("bahn") or lowered.get("lane")
    raw_distance = (
        lowered.get("distance_m")
        or lowered.get("distance")
        or lowered.get("gesamtlaenge")
        or lowered.get("gesamtlänge")
        or lowered.get("gesamtstrecke")
        or lowered.get("distanz")
        or lowered.get("strecke")
    )

    event_number = _parse_optional_int(raw_num, f"row {index} event_number", 1, 9999)
    if event_number is None:
        raise ValueError(f"Row {index}: missing required 'event_number'.")

    event_name = str(raw_name).strip() if raw_name is not None else ""
    if not event_name:
        raise ValueError(f"Row {index} (Event {event_number}): missing required 'event_name'.")

    heats = (
        _parse_optional_int(
            raw_heats,
            f"Event {event_number} heats",
            1,
            200,
            allow_zero_as_none=is_startlist,
        )
        or 1
    )
    lanes = _parse_optional_int(raw_lanes_count, f"Event {event_number} lanes", 1, 12)
    entry_lane = _parse_optional_int(
        raw_entry_lane,
        f"Event {event_number} lane",
        1,
        12,
        allow_zero_as_none=True,
    )
    distance_m = _parse_optional_int(
        raw_distance,
        f"Event {event_number} distance_m",
        25,
        10000,
        allow_zero_as_none=is_startlist,
    )

    # Infer distance from event name (e.g. "Men 200m Freestyle", "4x50m Freistil") if missing
    if distance_m is None:
        distance_m = infer_distance_m(event_name)

    event_dict = {
        "event_number": event_number,
        "event_name": event_name,
        "heats": heats,
        "lanes": lanes,
        "distance_m": distance_m,
    }
    return event_dict, entry_lane


def _normalize_event_dict(raw: dict[str, Any], index: int) -> dict[str, Any]:
    event_dict, _ = _extract_event_fields(_normalize_headers(raw), index, is_startlist=False)
    return event_dict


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


def _detect_csv_delimiter(cleaned: str) -> str:
    first_line = cleaned.splitlines()[0]
    counts = {
        ";": first_line.count(";"),
        ",": first_line.count(","),
        "\t": first_line.count("\t"),
    }
    best_delim, best_count = max(counts.items(), key=lambda item: item[1])
    if best_count > 0:
        return best_delim

    sample = cleaned[:4096]
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
    except csv.Error:
        return ","


def parse_meet_csv(content: str) -> ImportedMeet:
    """Parse an event-summary CSV or swimmer start-list CSV (e.g. EasyWk / DSV)."""
    # Strip UTF-8 BOM if present
    cleaned = content.lstrip("\ufeff").strip()
    if not cleaned:
        raise ValueError("CSV file is empty.")

    delimiter = _detect_csv_delimiter(cleaned)
    reader = csv.DictReader(io.StringIO(cleaned), delimiter=delimiter)
    if not reader.fieldnames:
        raise ValueError("CSV file is missing a header row.")

    header_keys = {
        str(h).strip().lower().replace(" ", "_")
        for h in reader.fieldnames
        if h is not None and str(h).strip() != ""
    }
    is_startlist = bool(header_keys & {"bahn", "lane", "lauf", "heat", "wkname"})

    events_by_num: dict[int, dict[str, Any]] = {}
    meet_name: str | None = None
    meet_date: str | None = None
    venue: str | None = None
    default_lanes: int | None = None
    max_entry_lane: int | None = None

    for idx, row in enumerate(reader, start=2):
        # Skip completely blank rows (ignoring DictReader overflow key None)
        if not any(
            (str(v).strip() if not isinstance(v, list) else "".join(v).strip())
            for k, v in row.items()
            if k is not None and v is not None
        ):
            continue

        lowered = {
            str(k).strip().lower().replace(" ", "_"): str(v).strip()
            for k, v in row.items()
            if k is not None and str(k).strip() != "" and v is not None
        }
        if meet_name is None and lowered.get("meet_name"):
            meet_name = lowered["meet_name"]
        if meet_date is None and (
            lowered.get("meet_date") or lowered.get("date") or lowered.get("datum")
        ):
            meet_date = (
                lowered.get("meet_date") or lowered.get("date") or lowered.get("datum")
            )
        if venue is None and (lowered.get("venue") or lowered.get("location")):
            venue = lowered.get("venue") or lowered.get("location")
        if default_lanes is None and lowered.get("default_lanes"):
            default_lanes = _parse_optional_int(
                lowered["default_lanes"], "default_lanes", 1, 12
            )

        ev, entry_lane = _extract_event_fields(lowered, idx, is_startlist=is_startlist)
        if entry_lane is not None:
            max_entry_lane = (
                entry_lane if max_entry_lane is None else max(max_entry_lane, entry_lane)
            )

        ev_num = ev["event_number"]
        existing = events_by_num.get(ev_num)
        if existing is None:
            events_by_num[ev_num] = ev
        else:
            existing["heats"] = max(existing["heats"], ev["heats"])
            if existing["distance_m"] is None and ev["distance_m"] is not None:
                existing["distance_m"] = ev["distance_m"]
            if existing["lanes"] is None and ev["lanes"] is not None:
                existing["lanes"] = ev["lanes"]

    if not events_by_num:
        raise ValueError("CSV file contains no event rows.")

    if default_lanes is None and max_entry_lane is not None:
        default_lanes = max_entry_lane

    events = [events_by_num[num] for num in sorted(events_by_num)]

    return ImportedMeet(
        meet_name=meet_name,
        meet_date=meet_date,
        venue=venue,
        default_lanes=default_lanes,
        events=events,
    )


def parse_meet_file(filename: str, raw_bytes: bytes) -> ImportedMeet:
    """Decode and parse an uploaded JSON or CSV swim meet file."""
    text: str | None = None
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw_bytes.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    assert text is not None

    lower_name = (filename or "").lower()
    stripped = text.lstrip()

    if lower_name.endswith(".json") or stripped.startswith("{") or stripped.startswith("["):
        return parse_meet_json(text)
    if lower_name.endswith(".csv") or lower_name.endswith(".txt"):
        return parse_meet_csv(text)

    raise ValueError("Unsupported file type. Please upload a .json or .csv file.")
