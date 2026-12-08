"""REST JSON API and CSV/JSON export endpoints."""

from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse, Response

from app.database import db
from app.importers import parse_meet_file
from app.models import (
    BackupRequestCreate,
    BackupTimeCapture,
    EventCreate,
    MeetInfoUpdate,
)
from app.time_utils import parse_swim_time

router = APIRouter(prefix="/api", tags=["api"])


def validate_and_capture(
    request_id: int,
    final_time: str,
    split_100m: str,
    result_code: str = "OK",
    captured_by: str = "",
) -> dict[str, Any]:
    """Validate capture input against the stored request and persist it."""
    existing = db.get_request(request_id)
    if existing is None:
        raise ValueError("Backup request not found.")

    code = (result_code or "OK").upper().strip()
    if code not in {"OK", "DNS", "DNF", "NT"}:
        raise ValueError("Result code must be OK, DNS, DNF, or NT.")

    if code != "OK":
        updated = db.capture_time(
            request_id=request_id,
            result_code=code,
            final_time_display=code,
            final_time_cs=None,
            split_100m_display=None,
            split_100m_cs=None,
            captured_by=captured_by,
        )
        assert updated is not None
        return updated

    parsed_final = parse_swim_time(final_time)

    parsed_split_display: str | None = None
    parsed_split_cs: int | None = None
    split_clean = (split_100m or "").strip()

    if existing["require_100m_split"] and not split_clean:
        raise ValueError("100m split time is required for this lane.")

    if split_clean:
        parsed_split = parse_swim_time(split_clean)
        if parsed_split.centiseconds > parsed_final.centiseconds:
            raise ValueError(
                f"100m split ({parsed_split.display}) cannot be slower than final time ({parsed_final.display})."
            )
        parsed_split_display = parsed_split.display
        parsed_split_cs = parsed_split.centiseconds

    updated = db.capture_time(
        request_id=request_id,
        result_code="OK",
        final_time_display=parsed_final.display,
        final_time_cs=parsed_final.centiseconds,
        split_100m_display=parsed_split_display,
        split_100m_cs=parsed_split_cs,
        captured_by=captured_by,
    )
    assert updated is not None
    return updated


@router.get("/health")
def health_check() -> dict[str, Any]:
    counts = db.get_counts()
    return {
        "status": "ok",
        "database": str(db.db_path),
        "journal_mode": db.get_journal_mode(),
        "counts": counts,
    }


@router.get("/meet")
def get_meet() -> dict[str, Any]:
    return {
        "meet": db.get_meet_info(),
        "events": db.list_events(),
    }


@router.put("/meet")
def update_meet(payload: MeetInfoUpdate) -> dict[str, Any]:
    meet = db.update_meet_info(
        name=payload.name,
        meet_date=payload.meet_date,
        venue=payload.venue,
        default_lanes=payload.default_lanes,
    )
    return {"meet": meet}


@router.post("/meet/upload")
async def upload_meet_file(
    file: UploadFile = File(...),
    replace_existing: bool = Form(default=True),
) -> dict[str, Any]:
    raw_bytes = await file.read()
    if len(raw_bytes) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File too large (max 5 MB).")
    try:
        imported = parse_meet_file(file.filename or "", raw_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    result = db.import_meet_data(
        events=imported.events,
        meet_name=imported.meet_name,
        meet_date=imported.meet_date,
        venue=imported.venue,
        default_lanes=imported.default_lanes,
        replace_existing=replace_existing,
    )
    return result


@router.get("/events")
def list_events() -> list[dict[str, Any]]:
    return db.list_events()


@router.post("/events")
def upsert_event(payload: EventCreate) -> dict[str, Any]:
    return db.upsert_event(
        event_number=payload.event_number,
        event_name=payload.event_name,
        heats=payload.heats,
        lanes=payload.lanes,
        distance_m=payload.distance_m,
    )


@router.delete("/events/{event_number}")
def delete_event(event_number: int) -> dict[str, Any]:
    deleted = db.delete_event(event_number)
    if not deleted:
        raise HTTPException(status_code=404, detail="Event not found.")
    return {"deleted": True, "event_number": event_number}


@router.get("/requests")
def list_requests(
    status: str | None = Query(default=None),
    lane: int | None = Query(default=None, ge=1, le=12),
    event_number: int | None = Query(default=None, ge=1),
    limit: int = Query(default=200, ge=1, le=1000),
) -> dict[str, Any]:
    return {
        "counts": db.get_counts(),
        "items": db.list_requests(
            status=status,
            lane=lane,
            event_number=event_number,
            limit=limit,
        ),
    }


@router.post("/requests", status_code=201)
def create_requests(payload: BackupRequestCreate) -> dict[str, Any]:
    try:
        created = db.create_backup_requests(
            event_number=payload.event_number,
            heat_number=payload.heat_number,
            lanes=payload.lanes,
            split_100m_lanes=payload.split_100m_lanes,
            event_name=payload.event_name,
            notes=payload.notes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"created": created, "count": len(created)}


@router.post("/requests/{request_id}/capture")
def capture_request(request_id: int, payload: BackupTimeCapture) -> dict[str, Any]:
    try:
        updated = validate_and_capture(
            request_id=request_id,
            final_time=payload.final_time,
            split_100m=payload.split_100m,
            result_code=payload.result_code,
            captured_by=payload.captured_by,
        )
    except ValueError as exc:
        status_code = 404 if "not found" in str(exc).lower() else 400
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return updated


@router.post("/requests/{request_id}/reopen")
def reopen_request(request_id: int) -> dict[str, Any]:
    updated = db.reopen_request(request_id)
    if updated is None:
        raise HTTPException(status_code=404, detail="Backup request not found.")
    return updated


@router.delete("/requests/{request_id}")
def delete_request(request_id: int) -> dict[str, Any]:
    deleted = db.delete_request(request_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Backup request not found.")
    return {"deleted": True, "id": request_id}


@router.get("/export.csv")
def export_csv(status: str | None = Query(default=None)) -> Response:
    rows = db.list_requests(status=status, limit=1000)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "id",
            "event_number",
            "event_name",
            "heat_number",
            "lane_number",
            "require_100m_split",
            "status",
            "result_code",
            "final_time",
            "final_time_cs",
            "split_100m",
            "split_100m_cs",
            "notes",
            "captured_by",
            "requested_at",
            "captured_at",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                r["id"],
                r["event_number"],
                r["event_name"],
                r["heat_number"],
                r["lane_number"],
                "yes" if r["require_100m_split"] else "no",
                r["status"],
                r["result_code"] or "",
                r["final_time_display"] or "",
                r["final_time_cs"] if r["final_time_cs"] is not None else "",
                r["split_100m_display"] or "",
                r["split_100m_cs"] if r["split_100m_cs"] is not None else "",
                r["notes"],
                r["captured_by"],
                r["requested_at"],
                r["captured_at"] or "",
            ]
        )

    return Response(
        content="\ufeff" + buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="swim-backup-times.csv"'},
    )


@router.get("/export.json")
def export_json(status: str | None = Query(default=None)) -> JSONResponse:
    return JSONResponse(
        content={
            "meet": db.get_meet_info(),
            "requests": db.list_requests(status=status, limit=1000),
        },
        headers={"Content-Disposition": 'attachment; filename="swim-backup-times.json"'},
    )


@router.get("/sample-meet.json")
def sample_meet_json() -> JSONResponse:
    sample = {
        "meet_name": "Spring Invitational 2026",
        "meet_date": "2026-05-16",
        "venue": "City Aquatics Center (50m)",
        "default_lanes": 8,
        "events": [
            {"event_number": 1, "event_name": "Women 50m Freestyle", "heats": 6, "distance_m": 50},
            {"event_number": 2, "event_name": "Men 50m Freestyle", "heats": 7, "distance_m": 50},
            {"event_number": 3, "event_name": "Women 100m Backstroke", "heats": 4, "distance_m": 100},
            {"event_number": 4, "event_name": "Men 100m Backstroke", "heats": 4, "distance_m": 100},
            {"event_number": 5, "event_name": "Women 200m Freestyle", "heats": 5, "distance_m": 200},
            {"event_number": 6, "event_name": "Men 200m Freestyle", "heats": 5, "distance_m": 200},
            {"event_number": 7, "event_name": "Women 200m Individual Medley", "heats": 3, "distance_m": 200},
            {"event_number": 8, "event_name": "Men 400m Freestyle", "heats": 3, "distance_m": 400},
        ],
    }
    return JSONResponse(
        content=sample,
        headers={"Content-Disposition": 'attachment; filename="sample-meet.json"'},
    )


@router.get("/sample-meet.csv")
def sample_meet_csv() -> Response:
    csv_text = (
        "meet_name,meet_date,venue,default_lanes,event_number,event_name,heats,distance_m\n"
        "Spring Invitational 2026,2026-05-16,City Aquatics Center,8,1,Women 50m Freestyle,6,50\n"
        "Spring Invitational 2026,2026-05-16,City Aquatics Center,8,2,Men 50m Freestyle,7,50\n"
        "Spring Invitational 2026,2026-05-16,City Aquatics Center,8,3,Women 100m Backstroke,4,100\n"
        "Spring Invitational 2026,2026-05-16,City Aquatics Center,8,4,Men 100m Backstroke,4,100\n"
        "Spring Invitational 2026,2026-05-16,City Aquatics Center,8,5,Women 200m Freestyle,5,200\n"
        "Spring Invitational 2026,2026-05-16,City Aquatics Center,8,6,Men 200m Freestyle,5,200\n"
        "Spring Invitational 2026,2026-05-16,City Aquatics Center,8,7,Women 200m Individual Medley,3,200\n"
        "Spring Invitational 2026,2026-05-16,City Aquatics Center,8,8,Men 400m Freestyle,3,400\n"
    )
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="sample-meet.csv"'},
    )
