#!/usr/bin/env bash
# Install Swim Backup Timer PWA on a vanilla Raspberry Pi OS (Raspbian) system.
#
# Stack installed:
#   - Caddy reverse proxy (local HTTPS + HTTP, /ca.crt helper)
#   - Python 3 + FastAPI + Uvicorn (systemd service)
#   - SQLite in WAL mode (/var/lib/swim-backup-pwa/swim_backup.db)
#   - Vendored HTMX + Alpine.js for 100% offline swim-meet operation
#
# Usage:
#   sudo ./deploy/install-raspbian.sh [options]
#
# Options:
#   --hostname NAME    mDNS hostname (default: swimbackup -> swimbackup.local)
#   --http-only        Configure Caddy for HTTP (:80) only instead of local HTTPS
#   --app-dir DIR      Installation directory (default: /opt/swim-backup-pwa)
#   --data-dir DIR     SQLite database directory (default: /var/lib/swim-backup-pwa)
#   --lanes N          Default pool lane count (default: 8)
#   --in-chroot        Do not start live services (used by build-sd-image.sh)
#   -h, --help         Show this help text

set -euo pipefail

HOSTNAME_LABEL="swimbackup"
HTTP_ONLY=0
APP_DIR="/opt/swim-backup-pwa"
DATA_DIR="/var/lib/swim-backup-pwa"
DEFAULT_LANES="8"
IN_CHROOT=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --hostname)
      HOSTNAME_LABEL="$2"
      shift 2
      ;;
    --http-only)
      HTTP_ONLY=1
      shift
      ;;
    --app-dir)
      APP_DIR="$2"
      shift 2
      ;;
    --data-dir)
      DATA_DIR="$2"
      shift 2
      ;;
    --lanes)
      DEFAULT_LANES="$2"
      shift 2
      ;;
    --in-chroot)
      IN_CHROOT=1
      shift
      ;;
    -h|--help)
      sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run as root (e.g. sudo $0)" >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

echo "==> Configuring hostname (${HOSTNAME_LABEL}.local)..."
echo "${HOSTNAME_LABEL}" > /etc/hostname
if grep -qE '^127\.0\.1\.1' /etc/hosts; then
  sed -i "s/^127\.0\.1\.1.*/127.0.1.1\t${HOSTNAME_LABEL}/" /etc/hosts
else
  printf "127.0.1.1\t%s\n" "${HOSTNAME_LABEL}" >> /etc/hosts
fi
if [[ "${IN_CHROOT}" -eq 0 ]]; then
  hostnamectl set-hostname "${HOSTNAME_LABEL}" 2>/dev/null || hostname "${HOSTNAME_LABEL}" 2>/dev/null || true
fi

echo "==> Installing system dependencies..."
export DEBIAN_FRONTEND=noninteractive
# Retry apt-get update briefly on firstboot in case DHCP/DNS is still settling
for attempt in 1 2 3 4 5; do
  if apt-get update; then
    break
  fi
  if [[ "${attempt}" -eq 5 ]]; then
    echo "ERROR: apt-get update failed after ${attempt} attempts." >&2
    exit 1
  fi
  echo "apt-get update failed (attempt ${attempt}/5); retrying in 5s..."
  sleep 5
done

apt-get install -y --no-install-recommends \
  python3 \
  python3-venv \
  python3-pip \
  sqlite3 \
  curl \
  ca-certificates \
  avahi-daemon \
  rsync

if ! command -v caddy >/dev/null 2>&1; then
  echo "==> Installing Caddy..."
  if apt-cache show caddy >/dev/null 2>&1; then
    apt-get install -y --no-install-recommends caddy
  else
    # Fallback to official Caddy apt repository on older Raspbian releases
    apt-get install -y --no-install-recommends debian-keyring debian-archive-keyring apt-transport-https gpg
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' \
      | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' \
      | tee /etc/apt/sources.list.d/caddy-stable.list >/dev/null
    apt-get update
    apt-get install -y --no-install-recommends caddy
  fi
fi

echo "==> Creating service user and directories..."
if ! id -u swimbackup >/dev/null 2>&1; then
  useradd --system --no-create-home --shell /usr/sbin/nologin swimbackup
fi

mkdir -p "${APP_DIR}" "${DATA_DIR}" /etc/swim-backup-pwa
chmod 755 /etc/swim-backup-pwa

if [[ "$(realpath "${SRC_DIR}")" != "$(realpath "${APP_DIR}")" ]]; then
  echo "==> Copying application files to ${APP_DIR}..."
  rsync -a --delete \
    --exclude '.git' \
    --exclude '.venv' \
    --exclude '__pycache__' \
    --exclude 'data' \
    --exclude 'dist' \
    --exclude '.pytest_cache' \
    "${SRC_DIR}/" "${APP_DIR}/"
fi

echo "==> Setting up Python virtual environment..."
python3 -m venv "${APP_DIR}/.venv"
"${APP_DIR}/.venv/bin/pip" install --upgrade pip
"${APP_DIR}/.venv/bin/pip" install --no-cache-dir --prefer-binary -r "${APP_DIR}/requirements.txt"

echo "==> Downloading offline HTMX & Alpine.js vendor assets..."
chmod +x "${APP_DIR}/scripts/download-vendor.sh"
"${APP_DIR}/scripts/download-vendor.sh" "${APP_DIR}/app/static/vendor"

echo "==> Initializing SQLite database in WAL mode..."
(
  cd "${APP_DIR}"
  PYTHONPATH="${APP_DIR}" \
  SWIM_DB_PATH="${DATA_DIR}/swim_backup.db" \
  SWIM_DEFAULT_LANES="${DEFAULT_LANES}" \
  "${APP_DIR}/.venv/bin/python" -c "from app.database import db; mode = db.init_db(); print('SQLite journal_mode:', mode)"
)

chown -R swimbackup:swimbackup "${APP_DIR}" "${DATA_DIR}"
chmod 750 "${DATA_DIR}"

echo "==> Configuring systemd unit..."
sed \
  -e "s|/opt/swim-backup-pwa|${APP_DIR}|g" \
  -e "s|/var/lib/swim-backup-pwa|${DATA_DIR}|g" \
  -e "s|SWIM_DEFAULT_LANES=8|SWIM_DEFAULT_LANES=${DEFAULT_LANES}|g" \
  "${APP_DIR}/deploy/systemd/swim-backup.service" \
  > /etc/systemd/system/swim-backup.service

echo "==> Configuring Caddy reverse proxy..."
if [[ "${HTTP_ONLY}" -eq 1 ]]; then
  cp "${APP_DIR}/deploy/Caddyfile.http-only" /etc/caddy/Caddyfile
else
  sed "s|swimbackup\.local|${HOSTNAME_LABEL}.local|g" \
    "${APP_DIR}/deploy/Caddyfile" \
    > /etc/caddy/Caddyfile

  # Export ONLY the public Caddy local CA root certificate so /ca.crt works without exposing private keys.
  # Uses '+' (run as root) + ReadWritePaths so it succeeds under caddy.service's User=caddy and ProtectSystem=full,
  # and searches /var/lib/caddy to handle both Debian distro Caddy and official Caddy PKI paths.
  mkdir -p /etc/systemd/system/caddy.service.d
  cat <<'EOF' > /etc/systemd/system/caddy.service.d/export-root-ca.conf
[Service]
ReadWritePaths=/etc/swim-backup-pwa
ExecStartPost=+/bin/sh -c 'for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do CERT=$(find /var/lib/caddy -maxdepth 5 -path "*/pki/authorities/local/root.crt" 2>/dev/null | head -n 1); if [ -n "$CERT" ] && [ -f "$CERT" ]; then install -m 644 "$CERT" /etc/swim-backup-pwa/caddy-root.crt && exit 0; fi; sleep 1; done; exit 0'
EOF
fi

caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile

if [[ "${IN_CHROOT}" -eq 1 ]]; then
  echo "==> Enabling services for next boot (chroot mode)..."
  systemctl enable avahi-daemon.service || true
  systemctl enable swim-backup.service
  systemctl enable caddy.service
  echo "==> Chroot installation complete."
  exit 0
fi

echo "==> Reloading and starting services..."
systemctl daemon-reload
systemctl enable avahi-daemon.service
systemctl enable swim-backup.service
systemctl enable caddy.service
systemctl restart --no-block avahi-daemon.service
systemctl restart --no-block swim-backup.service
systemctl restart --no-block caddy.service

echo "==> Verifying health endpoint..."
HEALTH_OK=0
for attempt in $(seq 1 20); do
  if curl -fsS http://127.0.0.1:8000/api/health; then
    HEALTH_OK=1
    break
  fi
  sleep 1
done

if [[ "${HEALTH_OK}" -eq 1 ]]; then
  echo ""
  echo "============================================================"
  echo " Swim Backup Timer PWA installed successfully!"
  echo " URL (HTTP):  http://${HOSTNAME_LABEL}.local"
  if [[ "${HTTP_ONLY}" -eq 0 ]]; then
    echo " URL (HTTPS): https://${HOSTNAME_LABEL}.local"
    echo " CA Cert:     http://${HOSTNAME_LABEL}.local/ca.crt"
  fi
  echo " Database:    ${DATA_DIR}/swim_backup.db (SQLite WAL)"
  echo "============================================================"
else
  echo "WARNING: Service did not respond on 127.0.0.1:8000 after 20s. Check: journalctl -u swim-backup -n 50" >&2
  exit 1
fi
