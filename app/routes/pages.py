"""HTML page routes and HTMX partial fragments."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.config import (
    APP_TITLE,
    TEMPLATES_DIR,
    get_asset_version,
    has_local_vendor_assets,
    resolve_ca_cert_path,
)
from app.database import db
from app.i18n import (
    LANG_COOKIE,
    SUPPORTED_LANGS,
    detect_language,
    get_client_translations,
    get_translations,
)
from app.importers import parse_meet_file
from app.routes.api import validate_and_capture

router = APIRouter(tags=["pages"])
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def _lang_context(request: Request) -> dict[str, Any]:
    lang = detect_language(request)
    t = get_translations(lang)
    client_i18n = json.dumps(get_client_translations(lang)).replace("</", "<\\/")
    return {
        "lang": lang,
        "t": t,
        "i18n_json": client_i18n,
    }


def _base_context(request: Request, active_page: str) -> dict[str, Any]:
    meet = db.get_meet_info()
    counts = db.get_counts()
    ctx = _lang_context(request)
    ctx.update(
        {
            "request": request,
            "app_title": ctx["t"]["app_name"] if ctx["lang"] == "de" else APP_TITLE,
            "active_page": active_page,
            "meet": meet,
            "counts": counts,
            "use_local_vendor": has_local_vendor_assets(),
            "has_ca_cert": resolve_ca_cert_path() is not None,
            "asset_version": get_asset_version(),
        }
    )
    return ctx


def _maybe_set_lang_cookie(request: Request, response: HTMLResponse) -> HTMLResponse:
    query_lang = (request.query_params.get("lang") or "").strip().lower()
    if query_lang in SUPPORTED_LANGS:
        response.set_cookie(
            key=LANG_COOKIE,
            value=query_lang,
            max_age=365 * 24 * 3600,
            samesite="lax",
            path="/",
        )
    return response


def _parse_optional_lane(lane: str | None) -> int | None:
    if not lane or lane == "all":
        return None
    try:
        parsed = int(lane)
        return parsed if 1 <= parsed <= 12 else None
    except ValueError:
        return None


# ----------------------------------------------------------------------
# Language Switcher
# ----------------------------------------------------------------------


@router.get("/set-lang/{lang}", include_in_schema=False)
def set_language(request: Request, lang: str) -> RedirectResponse:
    chosen = lang.lower() if lang.lower() in SUPPORTED_LANGS else "en"
    referer = request.headers.get("referer", "")
    target = "/"
    if referer:
        parsed = urlparse(referer)
        if parsed.path.startswith("/") and not parsed.path.startswith("//"):
            target = parsed.path + (f"?{parsed.query}" if parsed.query else "")

    response = RedirectResponse(url=target, status_code=303)
    response.set_cookie(
        key=LANG_COOKIE,
        value=chosen,
        max_age=365 * 24 * 3600,
        samesite="lax",
        path="/",
    )
    return response


# ----------------------------------------------------------------------
# Full Pages
# ----------------------------------------------------------------------


@router.get("/", response_class=HTMLResponse)
def home_request_page(request: Request) -> HTMLResponse:
    ctx = _base_context(request, "request")
    events = db.list_events()
    ctx.update(
        {
            "events": events,
            "events_json": json.dumps(events).replace("</", "<\\/"),
            "requests_list": db.list_requests(limit=100),
            "status_filter": "all",
        }
    )
    resp = templates.TemplateResponse(request, "request.html", ctx)
    return _maybe_set_lang_cookie(request, resp)


@router.get("/request", response_class=HTMLResponse)
def request_page_alias() -> RedirectResponse:
    return RedirectResponse(url="/", status_code=302)


@router.get("/capture", response_class=HTMLResponse)
def capture_page(
    request: Request,
    lane: str | None = Query(default=None),
    status: str = Query(default="pending"),
) -> HTMLResponse:
    ctx = _base_context(request, "capture")
    lane_int = _parse_optional_lane(lane)
    status_val = status if status in {"pending", "captured", "all"} else "pending"
    ctx.update(
        {
            "selected_lane": lane_int,
            "status_filter": status_val,
            "requests_list": db.list_requests(status=status_val, lane=lane_int, limit=150),
        }
    )
    resp = templates.TemplateResponse(request, "capture.html", ctx)
    return _maybe_set_lang_cookie(request, resp)


@router.get("/meet", response_class=HTMLResponse)
def meet_page(request: Request) -> HTMLResponse:
    ctx = _base_context(request, "meet")
    ctx.update(
        {
            "events": db.list_events(),
            "journal_mode": db.get_journal_mode(),
        }
    )
    resp = templates.TemplateResponse(request, "meet.html", ctx)
    return _maybe_set_lang_cookie(request, resp)


# ----------------------------------------------------------------------
# HTMX Partials — Request Page
# ----------------------------------------------------------------------


@router.get("/partials/requests-table", response_class=HTMLResponse)
def partial_requests_table(
    request: Request,
    status: str = Query(default="all"),
) -> HTMLResponse:
    status_val = status if status in {"pending", "captured", "all"} else "all"
    ctx = {
        **_lang_context(request),
        "request": request,
        "requests_list": db.list_requests(status=status_val, limit=100),
        "counts": db.get_counts(),
        "status_filter": status_val,
    }
    return templates.TemplateResponse(request, "partials/requests_table.html", ctx)


@router.post("/htmx/requests", response_class=HTMLResponse)
async def htmx_create_request(request: Request) -> HTMLResponse:
    lang_ctx = _lang_context(request)
    t = lang_ctx["t"]
    form = await request.form()
    raw_event_num = str(form.get("event_number", "")).strip()
    raw_event_name = str(form.get("event_name", "")).strip()
    is_custom_event = str(form.get("custom_event", "0")).strip() == "1"
    raw_heat = str(form.get("heat_number", "1")).strip()
    notes = str(form.get("notes", "")).strip()

    raw_lanes = form.getlist("lanes")
    raw_splits = form.getlist("split_100m_lanes")

    error: str | None = None
    success_msg: str | None = None

    try:
        event_number = int(raw_event_num)
        if event_number < 1 or event_number > 9999:
            raise ValueError(t["err_event_num_range"])
        heat_number = int(raw_heat)
        if heat_number < 1 or heat_number > 200:
            raise ValueError(t["err_heat_num_range"])

        lanes = sorted({int(x) for x in raw_lanes if str(x).isdigit() and 1 <= int(x) <= 12})
        if not lanes:
            raise ValueError(t["err_select_lane"])

        split_lanes = sorted(
            {int(x) for x in raw_splits if str(x).isdigit() and int(x) in lanes}
        )

        created = db.create_backup_requests(
            event_number=event_number,
            heat_number=heat_number,
            lanes=lanes,
            split_100m_lanes=split_lanes,
            event_name=raw_event_name or None,
            notes=notes,
            is_custom_event=is_custom_event,
        )
        lane_str = ", ".join(str(x) for x in lanes)
        lane_prefix = t["lane_short"]
        split_note = (
            t["flash_split_note"].format(
                lanes=", ".join(f"{lane_prefix}{x}" for x in split_lanes)
            )
            if split_lanes
            else ""
        )
        ev_label = created[0]["event_name"]
        success_msg = t["flash_request_created"].format(
            event=event_number,
            name=ev_label,
            heat=heat_number,
            lanes=lane_str,
            split_note=split_note,
        )
    except ValueError as exc:
        msg = str(exc)
        if "200m" in msg:
            error = t["err_split_200m"]
        else:
            error = msg

    ctx = {
        **lang_ctx,
        "request": request,
        "requests_list": db.list_requests(limit=100),
        "counts": db.get_counts(),
        "status_filter": "all",
        "flash_error": error,
        "flash_success": success_msg,
    }
    response = templates.TemplateResponse(request, "partials/requests_table.html", ctx)
    if success_msg:
        response.headers["HX-Trigger"] = json.dumps(
            {"request-created": {"message": success_msg}}
        )
    return response


@router.delete("/htmx/requests/{request_id}", response_class=HTMLResponse)
def htmx_delete_request(
    request: Request,
    request_id: int,
    status: str = Query(default="all"),
) -> HTMLResponse:
    db.delete_request(request_id)
    status_val = status if status in {"pending", "captured", "all"} else "all"
    ctx = {
        **_lang_context(request),
        "request": request,
        "requests_list": db.list_requests(status=status_val, limit=100),
        "counts": db.get_counts(),
        "status_filter": status_val,
    }
    return templates.TemplateResponse(request, "partials/requests_table.html", ctx)


# ----------------------------------------------------------------------
# HTMX Partials — Capture Page
# ----------------------------------------------------------------------


@router.get("/partials/capture-list", response_class=HTMLResponse)
def partial_capture_list(
    request: Request,
    lane: str | None = Query(default=None),
    status: str = Query(default="pending"),
) -> HTMLResponse:
    lane_int = _parse_optional_lane(lane)
    status_val = status if status in {"pending", "captured", "all"} else "pending"
    ctx = {
        **_lang_context(request),
        "request": request,
        "selected_lane": lane_int,
        "status_filter": status_val,
        "counts": db.get_counts(),
        "requests_list": db.list_requests(status=status_val, lane=lane_int, limit=150),
    }
    return templates.TemplateResponse(request, "partials/capture_list.html", ctx)


@router.post("/htmx/capture/{request_id}", response_class=HTMLResponse)
def htmx_capture_time(
    request: Request,
    request_id: int,
    final_time: str = Form(default=""),
    split_100m: str = Form(default=""),
    result_code: str = Form(default="OK"),
    captured_by: str = Form(default=""),
) -> HTMLResponse:
    lang_ctx = _lang_context(request)
    t = lang_ctx["t"]
    error: str | None = None
    saved_item: dict[str, Any] | None = None
    try:
        saved_item = validate_and_capture(
            request_id=request_id,
            final_time=final_time,
            split_100m=split_100m,
            result_code=result_code,
            captured_by=captured_by,
        )
    except ValueError as exc:
        error = str(exc)
        saved_item = db.get_request(request_id)

    if saved_item is None:
        return HTMLResponse(
            f'<div class="alert alert-error">{t["err_request_missing"]}</div>',
            status_code=404,
        )

    ctx = {
        **lang_ctx,
        "request": request,
        "item": saved_item,
        "card_error": error,
        "card_saved": error is None,
        "submitted_final": final_time,
        "submitted_split": split_100m,
    }
    return templates.TemplateResponse(request, "partials/capture_card.html", ctx)


@router.post("/htmx/capture/{request_id}/reopen", response_class=HTMLResponse)
def htmx_reopen_capture(request: Request, request_id: int) -> HTMLResponse:
    lang_ctx = _lang_context(request)
    t = lang_ctx["t"]
    item = db.reopen_request(request_id)
    if item is None:
        return HTMLResponse(
            f'<div class="alert alert-error">{t["err_request_missing"]}</div>',
            status_code=404,
        )
    ctx = {
        **lang_ctx,
        "request": request,
        "item": item,
        "card_error": None,
        "card_saved": False,
        "submitted_final": item.get("final_time_display") or "",
        "submitted_split": item.get("split_100m_display") or "",
    }
    return templates.TemplateResponse(request, "partials/capture_card.html", ctx)


# ----------------------------------------------------------------------
# HTMX Partials — Meet Management Page
# ----------------------------------------------------------------------


@router.post("/htmx/meet/upload", response_class=HTMLResponse)
async def htmx_upload_meet(
    request: Request,
    file: UploadFile = File(...),
    replace_existing: str | None = Form(default=None),
) -> HTMLResponse:
    lang_ctx = _lang_context(request)
    t = lang_ctx["t"]
    flash_error: str | None = None
    flash_success: str | None = None

    raw_bytes = await file.read()
    if not raw_bytes:
        flash_error = t["err_select_file"]
    elif len(raw_bytes) > 5 * 1024 * 1024:
        flash_error = t["err_file_too_large"]
    else:
        try:
            imported = parse_meet_file(file.filename or "", raw_bytes)
            result = db.import_meet_data(
                events=imported.events,
                meet_name=imported.meet_name,
                meet_date=imported.meet_date,
                venue=imported.venue,
                default_lanes=imported.default_lanes,
                replace_existing=(replace_existing == "on" or replace_existing == "true"),
            )
            flash_success = t["flash_imported"].format(
                imported=result["imported_events"],
                meet=result["meet"]["name"],
                total=result["total_events"],
            )
        except ValueError as exc:
            flash_error = str(exc)

    ctx = {
        **lang_ctx,
        "request": request,
        "meet": db.get_meet_info(),
        "events": db.list_events(),
        "flash_error": flash_error,
        "flash_success": flash_success,
    }
    return templates.TemplateResponse(request, "partials/meet_content.html", ctx)


@router.post("/htmx/meet/info", response_class=HTMLResponse)
def htmx_update_meet_info(
    request: Request,
    name: str = Form(...),
    meet_date: str = Form(default=""),
    venue: str = Form(default=""),
    default_lanes: int = Form(default=8),
) -> HTMLResponse:
    lang_ctx = _lang_context(request)
    t = lang_ctx["t"]
    flash_error: str | None = None
    flash_success: str | None = None
    try:
        if not name.strip():
            raise ValueError(t["err_meet_name_empty"])
        if default_lanes < 1 or default_lanes > 12:
            raise ValueError(t["err_lanes_range"])
        db.update_meet_info(
            name=name,
            meet_date=meet_date,
            venue=venue,
            default_lanes=default_lanes,
        )
        flash_success = t["flash_meet_saved"]
    except ValueError as exc:
        flash_error = str(exc)

    ctx = {
        **lang_ctx,
        "request": request,
        "meet": db.get_meet_info(),
        "events": db.list_events(),
        "flash_error": flash_error,
        "flash_success": flash_success,
    }
    return templates.TemplateResponse(request, "partials/meet_content.html", ctx)


@router.post("/htmx/meet/events", response_class=HTMLResponse)
def htmx_add_event(
    request: Request,
    event_number: int = Form(...),
    event_name: str = Form(...),
    heats: int = Form(default=1),
    distance_m: str = Form(default=""),
) -> HTMLResponse:
    lang_ctx = _lang_context(request)
    t = lang_ctx["t"]
    flash_error: str | None = None
    flash_success: str | None = None
    try:
        if not event_name.strip():
            raise ValueError(t["err_event_name_required"])
        dist_int = int(distance_m.strip()) if distance_m.strip() else None
        db.upsert_event(
            event_number=event_number,
            event_name=event_name,
            heats=max(1, heats),
            distance_m=dist_int,
        )
        flash_success = t["flash_event_saved"].format(
            event=event_number,
            name=event_name.strip(),
        )
    except ValueError as exc:
        flash_error = str(exc)

    ctx = {
        **lang_ctx,
        "request": request,
        "meet": db.get_meet_info(),
        "events": db.list_events(),
        "flash_error": flash_error,
        "flash_success": flash_success,
    }
    return templates.TemplateResponse(request, "partials/meet_content.html", ctx)


@router.delete("/htmx/meet/events/{event_number}", response_class=HTMLResponse)
def htmx_delete_event(request: Request, event_number: int) -> HTMLResponse:
    lang_ctx = _lang_context(request)
    t = lang_ctx["t"]
    db.delete_event(event_number)
    ctx = {
        **lang_ctx,
        "request": request,
        "meet": db.get_meet_info(),
        "events": db.list_events(),
        "flash_success": t["flash_event_removed"].format(event=event_number),
    }
    return templates.TemplateResponse(request, "partials/meet_content.html", ctx)


@router.post("/htmx/meet/clear-requests", response_class=HTMLResponse)
def htmx_clear_requests(
    request: Request,
    scope: str = Form(default="captured"),
) -> HTMLResponse:
    lang_ctx = _lang_context(request)
    t = lang_ctx["t"]
    deleted = db.clear_requests(status=None if scope == "all" else scope)
    ctx = {
        **lang_ctx,
        "request": request,
        "meet": db.get_meet_info(),
        "events": db.list_events(),
        "flash_success": t["flash_cleared_requests"].format(count=deleted),
    }
    return templates.TemplateResponse(request, "partials/meet_content.html", ctx)
