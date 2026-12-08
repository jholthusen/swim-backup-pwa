#!/usr/bin/env bash
# Download pinned HTMX and Alpine.js assets for 100% offline operation at swim meets.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENDOR_DIR="${1:-${SCRIPT_DIR}/../app/static/vendor}"

HTMX_VERSION="2.0.4"
ALPINE_VERSION="3.14.8"

mkdir -p "${VENDOR_DIR}"

echo "Downloading htmx ${HTMX_VERSION}..."
curl -fsSL "https://unpkg.com/htmx.org@${HTMX_VERSION}/dist/htmx.min.js" \
  -o "${VENDOR_DIR}/htmx.min.js"

echo "Downloading Alpine.js ${ALPINE_VERSION}..."
curl -fsSL "https://cdn.jsdelivr.net/npm/alpinejs@${ALPINE_VERSION}/dist/cdn.min.js" \
  -o "${VENDOR_DIR}/alpine.min.js"

echo "Offline vendor assets saved to ${VENDOR_DIR}:"
ls -lh "${VENDOR_DIR}/htmx.min.js" "${VENDOR_DIR}/alpine.min.js"
