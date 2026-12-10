# Raspberry Pi OS (Raspbian) SD Card Image Guide

This guide covers two ways to deploy **Swim Backup Timer PWA** on a Raspberry Pi:

**Pre-bake a ready-to-flash Raspbian SD card `.img`** using [`build-sd-image.sh`](build-sd-image.sh)

Both options deploy the exact same lightweight stack:
- **Reverse Proxy:** Caddy (`:80` + local HTTPS `:443` via `tls internal`)
- **Backend & API:** Python FastAPI + Uvicorn (`systemd` service `swim-backup.service`)
- **Frontend:** HTMX + Alpine.js (vendored locally in `/opt/swim-backup-pwa/app/static/vendor` so it works **100% offline** at swim meets with no internet)
- **Database:** SQLite in **WAL mode** (`/var/lib/swim-backup-pwa/swim_backup.db`)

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

### Build the Ready-to-Flash Image (Full Pre-Baked Chroot Mode) (not yet validated)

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
