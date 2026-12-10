# Swim Backup Timer PWA

A lightweight, offline-capable Progressive Web App (PWA) for requesting and manually capturing backup times (and optional 100m split times) during a swim meet.

## Architecture

- **Reverse Proxy:** Caddy (local HTTPS + HTTP, compression, PWA headers)
- **Backend & API:** Python (FastAPI + Uvicorn)
- **Frontend:** HTMX + Alpine.js (vendored locally on Raspberry Pi for 100% offline pool operation)
- **Database:** SQLite in **WAL mode** (`PRAGMA journal_mode=WAL`)


## Quick Start

### Option A: Local Docker (FastAPI + Caddy)

```bash
docker compose up --build
# Open http://localhost:8080
```

### Option B: Local Python (Development)

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
# Open http://localhost:8000
```

Run automated tests:

```bash
pytest -v
```

### Option C: Raspberry Pi OS (Raspbian) & SD Card Image Build

See **[deploy/RASPBIAN_INSTALL.md](deploy/RASPBIAN_INSTALL.md)** for full instructions on:
- Installing directly on a vanilla Raspbian image with [`deploy/install-raspbian.sh`](deploy/install-raspbian.sh)
- Generating a ready-to-flash Raspbian SD card `.img` with [`deploy/build-sd-image.sh`](deploy/build-sd-image.sh)
- Trusting Caddy's local HTTPS certificate on phones/tablets for Home Screen PWA installation


