"""FastAPI application entry point for Swim Backup Timer PWA."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from app.config import APP_TITLE, STATIC_DIR, resolve_ca_cert_path
from app.database import db
from app.routes import api, pages


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    db.init_db()
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title=APP_TITLE,
        version="1.0.0",
        lifespan=lifespan,
    )

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/manifest.webmanifest", include_in_schema=False)
    def web_manifest() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "manifest.webmanifest",
            media_type="application/manifest+json",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/sw.js", include_in_schema=False)
    def service_worker() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "sw.js",
            media_type="application/javascript",
            headers={
                "Cache-Control": "no-cache",
                "Service-Worker-Allowed": "/",
            },
        )

    @app.get("/ca.crt", include_in_schema=False)
    def download_local_ca() -> Response:
        """Serve Caddy's local root CA cert so mobile devices can trust local LAN HTTPS."""
        cert_path = resolve_ca_cert_path()
        if cert_path is None:
            raise HTTPException(
                status_code=404,
                detail="Local Caddy Root CA certificate not found on this host.",
            )
        return FileResponse(
            cert_path,
            media_type="application/x-x509-ca-cert",
            filename="swim-backup-local-ca.crt",
        )

    app.include_router(pages.router)
    app.include_router(api.router)
    return app


app = create_app()
