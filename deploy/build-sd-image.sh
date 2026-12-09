#!/usr/bin/env bash
# Build a ready-to-flash Raspberry Pi OS (Raspbian) SD card image with
# Swim Backup Timer PWA pre-installed.
#
# Run this script on a Linux host (Debian/Ubuntu, WSL2, or a Raspberry Pi)
# with root privileges.
#
# Dependencies:
#   Required: parted, e2fsprogs (e2fsck/resize2fs), util-linux (losetup/mount), rsync, xz-utils
#   For --mode chroot on x86_64 hosts: qemu-user-static (qemu-aarch64-static / qemu-arm-static)
#
# Usage:
#   sudo ./deploy/build-sd-image.sh \
#     --input 2025-05-13-raspios-bookworm-arm64-lite.img.xz \
#     --output ./dist/swim-backup-raspbian.img \
#     [--mode chroot|firstboot] \
#     [--expand-mb 1024] \
#     [--hostname swimbackup] \
#     [--lanes 8] \
#     [--http-only] \
#     [--enable-ssh] \
#     [--wifi-ssid "PoolWiFi" --wifi-pass "secret" --wifi-country DE] \
#     [--compress]

set -euo pipefail

INPUT_IMG=""
OUTPUT_IMG=""
MODE="chroot"
EXPAND_MB=1024
HOSTNAME_LABEL="swimbackup"
DEFAULT_LANES=8
HTTP_ONLY=0
ENABLE_SSH=0
WIFI_SSID=""
WIFI_PASS=""
WIFI_COUNTRY="DE"
COMPRESS_OUT=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --input)
      INPUT_IMG="$2"
      shift 2
      ;;
    --output)
      OUTPUT_IMG="$2"
      shift 2
      ;;
    --mode)
      MODE="$2"
      shift 2
      ;;
    --expand-mb)
      EXPAND_MB="$2"
      shift 2
      ;;
    --hostname)
      HOSTNAME_LABEL="$2"
      shift 2
      ;;
    --lanes)
      DEFAULT_LANES="$2"
      shift 2
      ;;
    --http-only)
      HTTP_ONLY=1
      shift
      ;;
    --enable-ssh)
      ENABLE_SSH=1
      shift
      ;;
    --wifi-ssid)
      WIFI_SSID="$2"
      shift 2
      ;;
    --wifi-pass)
      WIFI_PASS="$2"
      shift 2
      ;;
    --wifi-country)
      WIFI_COUNTRY="$2"
      shift 2
      ;;
    --compress)
      COMPRESS_OUT=1
      shift
      ;;
    -h|--help)
      sed -n '2,25p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run as root (sudo $0 ...)." >&2
  exit 1
fi

if [[ -z "${INPUT_IMG}" || ! -f "${INPUT_IMG}" ]]; then
  echo "ERROR: --input path to a vanilla Raspbian .img or .img.xz file is required." >&2
  exit 1
fi

if [[ "${MODE}" != "chroot" && "${MODE}" != "firstboot" ]]; then
  echo "ERROR: --mode must be 'chroot' or 'firstboot'." >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
OUTPUT_IMG="${OUTPUT_IMG:-${PROJECT_DIR}/dist/swim-backup-raspbian.img}"

for cmd in losetup parted e2fsck resize2fs rsync mount umount; do
  if ! command -v "${cmd}" >/dev/null 2>&1; then
    echo "ERROR: Required command '${cmd}' is not installed." >&2
    exit 1
  fi
done

mkdir -p "$(dirname "${OUTPUT_IMG}")"
WORK_DIR="$(mktemp -d /tmp/swim-pi-build.XXXXXX)"
MNT_ROOT="${WORK_DIR}/root"
LOOP_DEV=""
QEMU_COPIED=""
RESOLV_BACKUP=""

cleanup() {
  set +e
  if [[ -n "${RESOLV_BACKUP}" && -f "${RESOLV_BACKUP}" ]]; then
    mv -f "${RESOLV_BACKUP}" "${MNT_ROOT}/etc/resolv.conf" 2>/dev/null || true
  fi
  if [[ -n "${QEMU_COPIED}" && -f "${QEMU_COPIED}" ]]; then
    rm -f "${QEMU_COPIED}" 2>/dev/null || true
  fi
  for sub in dev/pts dev proc sys boot/firmware boot; do
    if mountpoint -q "${MNT_ROOT}/${sub}" 2>/dev/null; then
      umount -lf "${MNT_ROOT}/${sub}" 2>/dev/null || true
    fi
  done
  if mountpoint -q "${MNT_ROOT}" 2>/dev/null; then
    umount -lf "${MNT_ROOT}" 2>/dev/null || true
  fi
  if [[ -n "${LOOP_DEV}" ]]; then
    losetup -d "${LOOP_DEV}" 2>/dev/null || true
  fi
  rm -rf "${WORK_DIR}" 2>/dev/null || true
}
trap cleanup EXIT

echo "==> Preparing base image: ${OUTPUT_IMG}"
if [[ "${INPUT_IMG}" == *.xz ]]; then
  command -v xz >/dev/null 2>&1 || { echo "ERROR: 'xz' is required to decompress .img.xz" >&2; exit 1; }
  xz -dc "${INPUT_IMG}" > "${OUTPUT_IMG}"
else
  cp --sparse=auto "${INPUT_IMG}" "${OUTPUT_IMG}"
fi

if [[ "${EXPAND_MB}" -gt 0 ]]; then
  echo "==> Expanding image by ${EXPAND_MB} MB for Python, Caddy, and dependencies..."
  truncate -s "+${EXPAND_MB}M" "${OUTPUT_IMG}"
  parted -s "${OUTPUT_IMG}" resizepart 2 100%
fi

echo "==> Attaching loop device..."
LOOP_DEV="$(losetup -Pf --show "${OUTPUT_IMG}")"
BOOT_PART="${LOOP_DEV}p1"
ROOT_PART="${LOOP_DEV}p2"

if [[ ! -b "${ROOT_PART}" ]]; then
  echo "ERROR: Expected partitions ${BOOT_PART} and ${ROOT_PART} not found." >&2
  exit 1
fi

if [[ "${EXPAND_MB}" -gt 0 ]]; then
  echo "==> Checking and expanding root ext4 filesystem..."
  e2fsck -f -y "${ROOT_PART}" || true
  resize2fs "${ROOT_PART}"
fi

echo "==> Mounting image partitions..."
mkdir -p "${MNT_ROOT}"
mount "${ROOT_PART}" "${MNT_ROOT}"

# Detect Bookworm (/boot/firmware) vs older Bullseye (/boot)
if [[ -d "${MNT_ROOT}/boot/firmware" ]]; then
  BOOT_MNT="${MNT_ROOT}/boot/firmware"
else
  BOOT_MNT="${MNT_ROOT}/boot"
fi
mount "${BOOT_PART}" "${BOOT_MNT}"

echo "==> Copying Swim Backup Timer PWA into /opt/swim-backup-pwa..."
mkdir -p "${MNT_ROOT}/opt/swim-backup-pwa"
rsync -a --delete \
  --exclude '.git' \
  --exclude '.venv' \
  --exclude '__pycache__' \
  --exclude 'data' \
  --exclude 'dist' \
  --exclude '.pytest_cache' \
  "${PROJECT_DIR}/" "${MNT_ROOT}/opt/swim-backup-pwa/"

chmod +x "${MNT_ROOT}/opt/swim-backup-pwa/deploy/install-raspbian.sh" \
         "${MNT_ROOT}/opt/swim-backup-pwa/scripts/download-vendor.sh"

if [[ "${ENABLE_SSH}" -eq 1 ]]; then
  echo "==> Enabling SSH on boot partition..."
  touch "${BOOT_MNT}/ssh"
fi

if [[ -n "${WIFI_SSID}" ]]; then
  echo "==> Writing Wi-Fi configuration (${WIFI_SSID})..."
  if [[ -d "${MNT_ROOT}/etc/NetworkManager/system-connections" ]]; then
    # Raspberry Pi OS Bookworm+ (NetworkManager)
    NM_FILE="${MNT_ROOT}/etc/NetworkManager/system-connections/swim-meet-wifi.nmconnection"
    cat <<EOF > "${NM_FILE}"
[connection]
id=swim-meet-wifi
type=wifi
autoconnect=true

[wifi]
mode=infrastructure
ssid=${WIFI_SSID}

[wifi-security]
key-mgmt=wpa-psk
psk=${WIFI_PASS}

[ipv4]
method=auto

[ipv6]
method=auto
EOF
    chown 0:0 "${NM_FILE}"
    chmod 600 "${NM_FILE}"
  else
    # Legacy wpa_supplicant (Bullseye)
    cat <<EOF > "${BOOT_MNT}/wpa_supplicant.conf"
country=${WIFI_COUNTRY}
ctrl_interface=DIR=/var/run/wpa_supplicant GROUP=netdev
update_config=1

network={
    ssid="${WIFI_SSID}"
    psk="${WIFI_PASS}"
}
EOF
  fi
fi

echo "==> Pre-configuring hostname (${HOSTNAME_LABEL}.local) in image..."
echo "${HOSTNAME_LABEL}" > "${MNT_ROOT}/etc/hostname"
if [[ -f "${MNT_ROOT}/etc/hosts" ]] && grep -qE '^127\.0\.1\.1' "${MNT_ROOT}/etc/hosts"; then
  sed -i "s/^127\.0\.1\.1.*/127.0.1.1\t${HOSTNAME_LABEL}/" "${MNT_ROOT}/etc/hosts"
else
  printf "127.0.1.1\t%s\n" "${HOSTNAME_LABEL}" >> "${MNT_ROOT}/etc/hosts"
fi

INSTALL_ARGS=(
  --hostname "${HOSTNAME_LABEL}"
  --lanes "${DEFAULT_LANES}"
)
if [[ "${HTTP_ONLY}" -eq 1 ]]; then
  INSTALL_ARGS+=(--http-only)
fi

if [[ "${MODE}" == "chroot" ]]; then
  echo "==> Baking application inside ARM chroot..."
  HOST_ARCH="$(uname -m)"
  IMG_ARCH="armhf"
  if command -v file >/dev/null 2>&1; then
    if file "${MNT_ROOT}/bin/bash" 2>/dev/null | grep -qi "aarch64\|64-bit"; then
      IMG_ARCH="aarch64"
    fi
  else
    # ELF class byte at offset 4: 02 = 64-bit (aarch64), 01 = 32-bit (armhf)
    ELF_CLASS="$(od -An -t u1 -j 4 -N 1 "${MNT_ROOT}/bin/bash" 2>/dev/null | tr -d ' ')"
    if [[ "${ELF_CLASS}" == "2" ]]; then
      IMG_ARCH="aarch64"
    fi
  fi

  if [[ "${HOST_ARCH}" != "aarch64" && "${HOST_ARCH}" != arm* ]]; then
    if [[ "${IMG_ARCH}" == "aarch64" ]]; then
      QEMU_BIN="$(command -v qemu-aarch64-static || true)"
    else
      QEMU_BIN="$(command -v qemu-arm-static || true)"
    fi
    if [[ -z "${QEMU_BIN}" ]]; then
      echo "ERROR: Cross-building ${IMG_ARCH} image on ${HOST_ARCH} requires qemu-user-static." >&2
      echo "Install with: sudo apt-get install qemu-user-static binfmt-support" >&2
      echo "Or re-run with: --mode firstboot (no QEMU required)." >&2
      exit 1
    fi
    QEMU_COPIED="${MNT_ROOT}/usr/bin/$(basename "${QEMU_BIN}")"
    cp "${QEMU_BIN}" "${QEMU_COPIED}"
    chmod +x "${QEMU_COPIED}"
  fi

  mount --bind /dev "${MNT_ROOT}/dev"
  mount --bind /dev/pts "${MNT_ROOT}/dev/pts"
  mount -t proc proc "${MNT_ROOT}/proc"
  mount -t sysfs sysfs "${MNT_ROOT}/sys"

  if [[ -f "${MNT_ROOT}/etc/resolv.conf" || -L "${MNT_ROOT}/etc/resolv.conf" ]]; then
    RESOLV_BACKUP="${WORK_DIR}/resolv.conf.orig"
    mv "${MNT_ROOT}/etc/resolv.conf" "${RESOLV_BACKUP}"
  fi
  cp /etc/resolv.conf "${MNT_ROOT}/etc/resolv.conf"

  chroot "${MNT_ROOT}" /opt/swim-backup-pwa/deploy/install-raspbian.sh --in-chroot "${INSTALL_ARGS[@]}"
else
  echo "==> Configuring automatic first-boot provisioning service..."
  mkdir -p "${MNT_ROOT}/var/lib/swim-backup-pwa"
  cat <<EOF > "${MNT_ROOT}/etc/systemd/system/swim-backup-firstboot.service"
[Unit]
Description=First-boot installer for Swim Backup Timer PWA
After=network-online.target
Wants=network-online.target
ConditionPathExists=!/var/lib/swim-backup-pwa/.firstboot-done

[Service]
Type=oneshot
WorkingDirectory=/opt/swim-backup-pwa
TimeoutStartSec=900
ExecStart=/opt/swim-backup-pwa/deploy/install-raspbian.sh ${INSTALL_ARGS[*]}
ExecStartPost=/bin/touch /var/lib/swim-backup-pwa/.firstboot-done
RemainAfterExit=yes
StandardOutput=journal+console
StandardError=journal+console

[Install]
WantedBy=multi-user.target
EOF

  mkdir -p "${MNT_ROOT}/etc/systemd/system/multi-user.target.wants"
  ln -sf /etc/systemd/system/swim-backup-firstboot.service \
    "${MNT_ROOT}/etc/systemd/system/multi-user.target.wants/swim-backup-firstboot.service"
fi

echo "==> Syncing and unmounting image..."
sync
cleanup
trap - EXIT

if [[ "${COMPRESS_OUT}" -eq 1 ]]; then
  echo "==> Compressing output image with xz..."
  xz -T0 -6 -f "${OUTPUT_IMG}"
  FINAL_ARTIFACT="${OUTPUT_IMG}.xz"
else
  FINAL_ARTIFACT="${OUTPUT_IMG}"
fi

echo "============================================================"
echo " Custom Raspbian SD Card Image built successfully!"
echo " Output: ${FINAL_ARTIFACT}"
echo " Mode:   ${MODE}"
echo " Flash with Raspberry Pi Imager or:"
echo "   sudo dd if=${OUTPUT_IMG} of=/dev/sdX bs=4M status=progress conv=fsync"
echo "============================================================"
