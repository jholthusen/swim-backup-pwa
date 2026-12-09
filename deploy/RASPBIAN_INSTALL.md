# Raspberry Pi OS (Raspbian) Installation & SD Card Image Guide

This guide covers two ways to deploy **Swim Backup Timer PWA** on a Raspberry Pi:

1. **Install on a running vanilla Raspberry Pi OS (Raspbian)** using [`install-raspbian.sh`](install-raspbian.sh)
2. **Pre-bake a ready-to-flash Raspbian SD card `.img`** using [`build-sd-image.sh`](build-sd-image.sh)

Both options deploy the exact same lightweight stack:
- **Reverse Proxy:** Caddy (`:80` + local HTTPS `:443` via `tls internal`)
- **Backend & API:** Python FastAPI + Uvicorn (`systemd` service `swim-backup.service`)
- **Frontend:** HTMX + Alpine.js (vendored locally in `/opt/swim-backup-pwa/app/static/vendor` so it works **100% offline** at swim meets with no internet)
- **Database:** SQLite in **WAL mode** (`/var/lib/swim-backup-pwa/swim_backup.db`)

---

## Option 1: Install on a Vanilla Raspbian Image

### Prerequisites
- Any Raspberry Pi (Pi Zero 2 W, Pi 3, Pi 4, or Pi 5) running a fresh **Raspberry Pi OS Lite (64-bit or 32-bit, Bookworm/Trixie)**.
- Temporary internet connection during installation (to download apt packages, Python wheels, and vendor JS). Once installed, the app runs completely offline on local pool Wi-Fi.

### Step-by-Step Instructions

1. **Flash vanilla Raspberry Pi OS** using [Raspberry Pi Imager](https://www.raspberrypi.com/software/):
   - Choose **Raspberry Pi OS Lite (64-bit)** (recommended for Pi 3/4/5/Zero 2 W).
   - In Imager settings, enable **SSH**, set your user/password, and configure your Wi-Fi network.
2. **Boot the Raspberry Pi** and copy the project folder onto the Pi (e.g. via `scp` or `git clone`):
   ```bash
   scp -r swim-backup-pwa pi@raspberrypi.local:~/
   ```
3. **SSH into the Pi and run the installer**:
   ```bash
   ssh pi@raspberrypi.local
   cd ~/swim-backup-pwa
   chmod +x deploy/install-raspbian.sh
   sudo ./deploy/install-raspbian.sh --hostname swimbackup --lanes 8
   ```
   Useful installer flags:
   - `--hostname <name>`: Sets the mDNS hostname (default: `swimbackup`, reachable at `swimbackup.local`).
   - `--lanes <N>`: Default number of pool lanes (default: `8`; can be changed anytime in the web UI).
   - `--http-only`: Serve HTTP on port 80 only (skip local HTTPS configuration).
4. **Verify the installation**:
   ```bash
   curl http://127.0.0.1:8000/api/health
   # Expected: {"status":"ok","database":"/var/lib/swim-backup-pwa/swim_backup.db","journal_mode":"wal",...}
   sudo systemctl status swim-backup caddy
   ```

---

## Option 2: Build a Custom Raspbian SD Card Image (`.img`)

Use [`build-sd-image.sh`](build-sd-image.sh) on a **Linux host, WSL2 (Ubuntu/Debian), or another Raspberry Pi** to inject the app directly into a vanilla Raspberry Pi OS `.img` or `.img.xz` file.

### Prerequisites on the Build Host (Debian / Ubuntu / WSL2)

```bash
sudo apt-get update
sudo apt-get install -y parted e2fsprogs util-linux rsync xz-utils qemu-user-static binfmt-support
```

> **Note:** If you do not want to install QEMU (`qemu-user-static`), pass `--mode firstboot` — the script will inject the app and a one-shot systemd installer that automatically provisions the Pi on its first boot.

### Download a Vanilla Raspberry Pi OS Lite Image

Download the latest image from [raspberrypi.com/software/operating-systems](https://www.raspberrypi.com/software/operating-systems/), for example:
`2025-05-13-raspios-bookworm-arm64-lite.img.xz`

### Build the Ready-to-Flash Image (Full Pre-Baked Chroot Mode)

```bash
chmod +x deploy/build-sd-image.sh
sudo ./deploy/build-sd-image.sh \
  --input ~/Downloads/2025-05-13-raspios-bookworm-arm64-lite.img.xz \
  --output ./dist/swim-backup-raspbian.img \
  --mode chroot \
  --expand-mb 1024 \
  --hostname swimbackup \
  --lanes 8 \
  --enable-ssh \
  --wifi-ssid "PoolMeetWiFi" \
  --wifi-pass "YourPoolPassword" \
  --wifi-country DE \
  --compress
```

### Fast Zero-QEMU Alternative (First-Boot Mode)

```bash
sudo ./deploy/build-sd-image.sh \
  --input ~/Downloads/2025-05-13-raspios-bookworm-arm64-lite.img.xz \
  --output ./dist/swim-backup-raspbian-firstboot.img \
  --mode firstboot \
  --hostname swimbackup \
  --enable-ssh
  --compress
```

### Flash the Generated Image to an SD Card

- **Windows / macOS / Linux GUI:** Open **Raspberry Pi Imager** → *Choose OS* → *Use custom* → select `./dist/swim-backup-raspbian.img` (or `.img.xz`) → write to SD card.
- **Linux CLI:**
  ```bash
  sudo dd if=./dist/swim-backup-raspbian.img of=/dev/sdX bs=4M status=progress conv=fsync
  ```

---

## Adding the PWA to Smartphone & Tablet Home Screens

Mobile browsers require **HTTPS** to install a full standalone PWA with Service Worker caching over a local Wi-Fi network. Caddy automatically generates a local Root CA certificate on the Raspberry Pi.

1. Connect the phone/tablet to the same pool Wi-Fi network as the Raspberry Pi.
2. Open **`http://swimbackup.local/ca.crt`** in the phone browser to download Caddy's public local CA certificate:
   - **iOS / iPadOS:** Tap *Allow* → open **Settings → General → VPN & Device Management** → install the profile → then go to **Settings → General → About → Certificate Trust Settings** and enable full trust for the Caddy Local Authority certificate.
   - **Android:** Open **Settings → Security → Encryption & credentials → Install a certificate → CA certificate** and select the downloaded `.crt` file.
3. Open **`https://swimbackup.local`** in Safari (iOS) or Chrome (Android):
   - **iOS / iPadOS (Safari):** Tap **Share** → **Add to Home Screen**.
   - **Android (Chrome):** Tap the **Add to Home Screen** install banner (or menu `⋮` → *Install app*).

---

## Day-to-Day Operations & Backups

- **View live logs:**
  ```bash
  sudo journalctl -u swim-backup -f
  sudo journalctl -u caddy -f
  ```
- **Restart services:**
  ```bash
  sudo systemctl restart swim-backup caddy
  ```
- **Safe online SQLite WAL backup (while meet is running):**
  ```bash
  sqlite3 /var/lib/swim-backup-pwa/swim_backup.db ".backup '/tmp/meet-backup.db'"
  ```
