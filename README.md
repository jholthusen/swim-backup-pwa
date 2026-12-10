# Swim Backup Timer PWA

A lightweight, offline-capable Progressive Web App (PWA) for requesting and manually capturing backup times (and optional 100m split times) during a swim meet.

more detail on the software can be found in [Dev Readme](./README_dev.md)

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
  - Supports EasyAnzeige CSV export from EasyWk
- **Installable PWA:**
  - Web App Manifest (`/manifest.webmanifest`), root-scoped Service Worker (`/sw.js`), PNG/SVG icons, iOS `apple-touch-icon`, and Android install prompt.

## Quick Start

### Setup at the poolside
Note: This software is intended to be used to capture backup times at a swim event that run primarily on electronic timing (touchpads)

- existing Wifi router, ideally with LAN ports (e.g. Fritzbox)
- some client PCs for creating the meet protocol
- a mobile to capture backup times

### One-time setup to install the app on a Raspberry Pi
- Download the latest image from the [releases page](https://github.com/jholthusen/swim-backup-pwa/releases)
- Flash an SD card with the ISO
- On first boot, you will need to
  - have internet access 
  - provide keyboard layout
  - set the initial user and password
  - wait for a few minutes for all dependencies to load and the services to install

Once that's done, the system should be able to run headless, without a monitor. Maintenance can be done via SSH.Default hostname is `swimbackup` .