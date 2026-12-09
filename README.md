# Swim Backup Timer PWA

A lightweight, offline-capable Progressive Web App (PWA) for requesting and manually capturing backup times (and optional 100m split times) during a swim meet.

## Architecture

- **Reverse Proxy:** Caddy (local HTTPS + HTTP, compression, PWA headers)
- **Backend & API:** Python (FastAPI + Uvicorn)
- **Frontend:** HTMX + Alpine.js (vendored locally on Raspberry Pi for 100% offline pool operation)
- **Database:** SQLite in **WAL mode** (`PRAGMA journal_mode=WAL`)

## Key Features

- **Request Backup Page (`/`):**
  - Identify requests by **Event** (number + name), **Heat**, and **multi-select Lanes**.
  - Per-lane **100m Split** checkboxes so specific lanes in a request can require a 100m split while others only require a final time.
  - Optional note & quick preset chips (e.g. *Touchpad failed*, *Missed 100m turn*).
  - Live auto-refreshing status log showing pending vs. captured times.
- **Capture Backup Times Page (`/capture`):**
  - Mobile-first numeric keypad entry (`inputmode="numeric"`): type raw digits (`2485` → `24.85`, `10452` → `1:04.52`, `123456` → `12:34.56`) with instant live formatting preview.
  - Lane filter pills (so deck timers can filter to their own lane) and quick `DNS` / `DNF` / `NT` status buttons without switching to a text keyboard.
  - Smart HTMX polling that pauses automatically while a timer is typing.
- **Meet Setup & Data Page (`/meet`):**
  - Upload swim meet schedule via **JSON** or **CSV** (comma or semicolon delimited, UTF-8 BOM supported), or download sample templates.
  - Add/edit/remove events manually and export captured backup times as **CSV** or **JSON**.
- **Installable PWA:**
  - Web App Manifest (`/manifest.webmanifest`), root-scoped Service Worker (`/sw.js`), PNG/SVG icons, iOS `apple-touch-icon`, and Android install prompt.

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


